# Omskrivningen fase 7: kanalernes kWh-tællere i Python (taellere.py) = HA's egne utility_meter (cycle: daily) og integration (left, k, round 2,
# max_sub_interval 1 min), som kanalernes YAML brugte. De kører side om side på samme kilder og samme falske ur (midnat, 1-min-trin, meldinger
# uden ændring, fald, unknown/unavailable/tekst): tilstand, tilgængelighed og egenskaber skal være ens. Desuden opdateringen midt i en periode
# (Wattlas' tæller overtager HA-tællerens gemte data) og en genstart af Wattlas' egen. Kør: python tests/test_taellere.py
import asyncio, json, random, time, types
from datetime import datetime, timedelta
import logging
from tvillingtest import ny_hass
from homeassistant.helpers import event as EV
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import JSONEncoder
from homeassistant.helpers.restore_state import RestoredExtraData, StoredState, async_get as restore_data
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from custom_components.wattlas import taellere as TA
from homeassistant.components.integration.sensor import IntegrationSensor
from homeassistant.components.utility_meter.const import DATA_TARIFF_SENSORS, DATA_UTILITY
from homeassistant.components.utility_meter.sensor import UtilityMeterSensor

NU = [datetime(2030, 3, 4, 21, 50, tzinfo=dt_util.UTC)]
dt_util.utcnow = lambda: NU[0]
dt_util.now = lambda tz=None: NU[0].astimezone(tz or dt_util.get_default_time_zone())
EV.time_tracker_utcnow = lambda: NU[0]
EV.time_tracker_timestamp = lambda: NU[0].timestamp()
EV.time = types.SimpleNamespace(time=lambda: NU[0].timestamp(), monotonic=time.monotonic)
KWH, W = 'sensor.kilde_kwh', 'sensor.kilde_w'
L0, F0 = [0.0], [NU[0]]  # løkkens ur = L0 + (falsk tid − F0)
SAMMEN = ('state', 'unit_of_measurement', 'device_class', 'state_class', 'status', 'last_period', 'last_valid_state', 'last_reset', 'next_reset',
          'icon', 'source')


async def gaa(hass, til):
    """Det falske ur frem til `til`. Løkkens ur følger det falske (se main), så timerne kører selv – i rækkefølge, med uret på deres tid."""
    loop = hass.loop
    for _ in range(100000):
        naeste = min((h.when() for h in loop._scheduled if not h.cancelled()), default=None)
        if naeste is None or (t := F0[0] + timedelta(seconds=naeste - L0[0])) > til:
            break
        NU[0] = max(NU[0], t + timedelta(microseconds=1))  # (datetime har µs: rundet ned var timeren endnu ikke forfalden)
        for _ in range(3):
            await asyncio.sleep(0)
        await hass.async_block_till_done()
    else:
        h = min((h for h in loop._scheduled if not h.cancelled()), key=lambda h: h.when())
        raise AssertionError(('uret løb fast', str(h)[:200], NU[0], til))
    NU[0] = til
    await asyncio.sleep(0)
    await hass.async_block_till_done()


def se(hass, e):
    s = hass.states.get(e)
    assert s is not None, (e, sorted(x for x in hass.states.async_entity_ids("sensor")))
    return {k: (s.state if k == 'state' else s.attributes.get(k)) for k in SAMMEN}


async def main():
    hass = await ny_hass()
    L0[0] = hass.loop.time()
    hass.loop.time = lambda: L0[0] + (NU[0] - F0[0]).total_seconds()
    S = lambda e, v, a: hass.states.async_set(e, v, a, timestamp=NU[0].timestamp())  # noqa: E731
    akwh, aw = {'unit_of_measurement': 'kWh', 'device_class': 'energy', 'state_class': 'total_increasing'}, {'unit_of_measurement': 'W', 'device_class': 'power'}
    S(KWH, '100.0', akwh); S(W, '500', aw)  # (sensor-platformen først: utility_meter sætter 'sensor' op uden YAML)
    assert await async_setup_component(hass, 'sensor', {'sensor': [{'platform': 'integration', 'source': W, 'name': 'energi_y', 'unique_id': 'energi_y',
                                                                    'unit_prefix': 'k', 'round': 2, 'method': 'left', 'max_sub_interval': {'minutes': 1}}]})
    assert await async_setup_component(hass, 'utility_meter', {'utility_meter': {'dag_y': {'source': KWH, 'cycle': 'daily', 'unique_id': 'dag_y'}}})
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    mine = {'dag': TA.DagsTaeller('dag', 'Dag', KWH), 'energi': TA.EnergiTaeller('energi', 'Energi', W)}
    await plat.async_add_entities(list(mine.values()))
    await hass.async_block_till_done()
    rnd = random.Random(11)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    kwh = [100.0]
    midnat = set()
    n = {'midnat': 0, 'utilgængelig': 0, 'overtaget': 0, 'genstartet': 0, 'ens': 0}
    par = [('sensor.dag_y', 'sensor.dag'), ('sensor.energi_y', 'sensor.energi')]

    def gem(eid):
        """Det, HA gemmer ved nedlukning (som i filen: JSON)."""
        x = hass.data['entity_components']['sensor'].get_entity(eid)
        return StoredState(hass.states.get(eid), RestoredExtraData(json.loads(json.dumps(x.extra_restore_state_data.as_dict(), cls=JSONEncoder))), NU[0])

    async def start(ny, gemt):
        """`ny` tilføjes med `gemt` som sin gemte tilstand (HA slår den op under registreringens id)."""
        reg = er.async_get(hass)
        p = {'wattlas': plat}.get(ny.platform_name_test) or ny.platform_test
        ent = reg.async_get_or_create('sensor', p.platform_name, ny.unique_id, suggested_object_id=ny.unique_id)
        restore_data(hass).last_states_by_entity_registry_id[ent.id] = gemt
        await p.async_add_entities([ny])
        await hass.async_block_till_done()

    async def genstart(runde, opdatering, nede_s):
        """HA genstartes (nede i `nede_s` – også hen over midnat): begge tællere gemmer og starter igen. Ved opdateringen starter Wattlas' med
        HA-tællerens data (ny entitet)."""
        gemt = []
        for y, e in par:
            py = hass.data['entity_components']['sensor'].get_entity(y).platform
            gemt.append((gem(y), gem(e), py))
            await py.async_remove_entity(y)
            await plat.async_remove_entity(e)
        await gaa(hass, NU[0] + timedelta(seconds=nede_s))
        for i, ((y, e), (gy, ge, py)) in enumerate(zip(list(par), gemt)):
            dag = y == 'sensor.dag_y'
            ny_y = (UtilityMeterSensor(cron_pattern=None, delta_values=False, meter_offset=timedelta(0), meter_type='daily', name='dag_y', net_consumption=False,
                                       parent_meter='dag_y', periodically_resetting=True, source_entity=KWH, tariff_entity=None, tariff=None, unique_id='dag_y_single_tariff',
                                       sensor_always_available=False, suggested_entity_id=y) if dag else
                    IntegrationSensor(integration_method='left', name='energi_y', round_digits=2, source_entity=W, unique_id='energi_y', device_class=None,
                                      unit_prefix='k', unit_time='h', max_sub_interval=timedelta(minutes=1)))
            if dag:
                hass.data[DATA_UTILITY]['dag_y'][DATA_TARIFF_SENSORS] = [ny_y]
            ny_y.platform_name_test, ny_y.platform_test = None, py
            await start(ny_y, gy)
            uid = f"{'dag' if dag else 'energi'}_{runde}" if opdatering else e.split('.')[1]
            ny_e = (TA.DagsTaeller if dag else TA.EnergiTaeller)(uid, 'x', KWH if dag else W)
            ny_e.platform_name_test = 'wattlas'
            await start(ny_e, gy if opdatering else ge)
            par[i] = (y, ny_e.entity_id)
        await gaa(hass, NU[0] + timedelta(milliseconds=1))  # (oversete midnatter indhentes straks – timere, ikke opgaver: uret skal køre dem)

    for runde in range(2500):
        await gaa(hass, NU[0] + timedelta(seconds=v(1, 5, 10, 30, 59, 61, 90, 300, 3000, 7 * 3600)))
        r = rnd.random()
        if r < .55:  # kWh-kilden: stiger, står stille (meldes igen), falder (nulstillet), ukendt, utilgængelig, tekst
            x = v('op', 'op', 'op', 'samme', 'ned', 'unknown', 'unavailable', 'x', '')  # (nan/inf: bevidst forskel, se taellere._dec)
            if x == 'op':
                kwh[0] = round(kwh[0] + rnd.uniform(0, 3), v(1, 2, 3))
            elif x == 'ned':
                kwh[0] = round(rnd.uniform(0, 5), 2)
            S(KWH, str(kwh[0]) if x in ('op', 'samme', 'ned') else x, akwh)
        else:  # W-kilden
            S(W, v(str(rnd.randint(0, 9000)), str(round(rnd.uniform(-500, 8000), 1)), hass.states.get(W).state, 'unknown', 'unavailable', 'x', '0'), aw)
        await hass.async_block_till_done()
        if runde in (700, 1600):  # opdateringen midt i perioden: Wattlas' tæller starter med HA-tællerens gemte data
            await genstart(runde, True, v(5, 600, 30 * 3600))
            n['overtaget'] += 1
        elif runde % 300 == 150:  # en almindelig genstart: hver gemmer og gendanner sig selv
            await genstart(runde, False, v(5, 600, 3 * 3600, 30 * 3600, 3 * 86400))  # (også flere oversete midnatter)
            n['genstartet'] += 1
        for y, e in par:
            a, b = se(hass, y), se(hass, e)
            for x in (a, b):  # (indhentede midnatter efter en genstart: HA's opgave og Wattlas' timer kører med få ms imellem)
                x['last_reset'] = x['last_reset'] and round(datetime.fromisoformat(x['last_reset']).timestamp(), 1)
            assert a == b, (runde, NU[0], y, e, {k: (a[k], b[k]) for k in a if a[k] != b[k]})
            n['utilgængelig'] += a['state'] == 'unavailable'
            n['ens'] += 1
        midnat.add(hass.states.get(par[0][0]).attributes.get('last_reset'))
        n['midnat'] = len(midnat)
    assert n['utilgængelig'] and n['overtaget'] == 2 and n['genstartet'] >= 5 and n['midnat'] > 20, n
    # audit 4/12 (A, udeladt): midnatstimeren afmeldes og erstattes – listen af afmeldinger vokser ikke hver nat
    ent = plat.entities[par[0][1]]
    foer = len(ent._on_remove or [])
    for _ in range(30):
        ent._ved_midnat(NU[0])
    assert len(ent._on_remove or []) == foer, (foer, len(ent._on_remove or []))
    # HA's egen tæller kunne gemme NaN (integration med en "nan"-kilde): Wattlas' fortsætter fra den sidst viste værdi – ikke fra NaN (stod fast) og
    # ikke fra 0 (en total, der falder, ses som negativ energi)
    from homeassistant.core import State
    for kl, eid, kilde in ((TA.EnergiTaeller, 'sensor.nan_energi', W), (TA.DagsTaeller, 'sensor.nan_dag', KWH)):
        gemt_nan = {'native_value': {'__type': "<class 'decimal.Decimal'>", 'decimal_str': 'NaN'}, 'native_unit_of_measurement': 'kWh',
                    'last_valid_state': 'NaN', 'source_entity': kilde, 'last_period': '0', 'last_reset': NU[0].isoformat(), 'status': 'collecting',
                    'input_device_class': 'energy'}
        ny = kl(eid.split('.')[1], 'x', kilde)
        ny.platform_name_test = 'wattlas'
        await start(ny, StoredState(State(eid, '123.45'), RestoredExtraData(gemt_nan), NU[0]))
        assert hass.states.get(eid).state == '123.45', (eid, hass.states.get(eid))
    S(W, '1000', aw); S(KWH, str(kwh[0] + 50), akwh)
    await gaa(hass, NU[0] + timedelta(seconds=5))
    S(KWH, str(kwh[0] + 52), akwh)
    await gaa(hass, NU[0] + timedelta(seconds=3600))
    S(W, '0', aw)
    await gaa(hass, NU[0] + timedelta(seconds=5))
    assert hass.states.get('sensor.nan_energi').state == '124.45' and abs(float(hass.states.get('sensor.nan_dag').state) - 175.45) < 1e-6, (
        hass.states.get('sensor.nan_energi'), hass.states.get('sensor.nan_dag'))
    kwh[0] += 52
    # nan/uendelig er ugyldige for Wattlas' tællere (bevidst forskel: HA lagde uendelig til og fejlede på nan) – summen står
    for kilde, x in ((KWH, 'nan'), (KWH, 'inf'), (KWH, str(kwh[0] + 1)), (W, 'inf'), (W, '-inf'), (W, 'nan'), (W, '1000')):
        foer = {e: hass.states.get(e).state for _y, e in par}
        S(kilde, x, akwh if kilde == KWH else aw)
        await gaa(hass, NU[0] + timedelta(seconds=30))
        for _y, e in par:
            nu = hass.states.get(e).state
            assert nu not in ('nan', 'NaN', 'inf', 'Infinity') and (nu == foer[e] or x not in ('nan', 'inf', '-inf') or e.startswith('sensor.dag') and kilde == W), (e, x, foer[e], nu)
    # … og bagefter tæller de videre som før (en nan/uendelig må ikke have sat sig fast i summen)
    S(KWH, str(kwh[0] + 1), akwh); S(W, '1000', aw)
    await gaa(hass, NU[0] + timedelta(seconds=5))
    foer = {e: float(hass.states.get(e).state) for _y, e in par}
    S(KWH, str(kwh[0] + 6), akwh); S(W, '2000', aw)
    await gaa(hass, NU[0] + timedelta(seconds=600))
    S(W, '0', aw)
    await gaa(hass, NU[0] + timedelta(seconds=5))
    efter = {e: float(hass.states.get(e).state) for _y, e in par}
    d = [efter[e] - foer[e] for _y, e in par]  # (tilstanden er rundet til 2 decimaler: ±0,01)
    assert abs(d[0] - 5) < 1e-9 and abs(d[1] - (2000 * 600 + 1000 * 5) / 3.6e6) <= 0.011, (foer, efter)
    print(f'Tællerne i Python = HA\'s utility_meter og integration ({n}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
