# Omskrivningen fase 3: overblikkets beskeds-sensorer og nødstop-kæden i Python (beskeder.py, noedstop.py + binary_sensor.py) = skabelonerne fra 0.9.0
# (tests/tvilling/emhass_overblik.yaml): 1) beregningen på tilfældige tilstande, 2) forsinkelse og gendannelse mod HA's egen skabelon-binærsensor.
# Kør: python tests/test_beskeder.py
import asyncio, dataclasses, pathlib, random, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import template as T
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import beskeder as BS, noedstop as NS  # noqa: E402
NET = 'binary_sensor.emhass_ui_netdata_ok'
from custom_components.wattlas.binary_sensor import BinaerSensor  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


async def ny_hass():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    return hass


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/emhass_overblik.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:
        tekst = tekst.replace(h.gammel, h.entity_id)
    alle = {s['unique_id']: (k, s) for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor')
            for s in (b.get(k) or [])}
    NYE = ('emhass_ui_ikke_givet_tilbage', 'emhass_ui_batterirum_kold')  # ny i 1.0.0 (audit 3/12 A5), 1.1.7 (test_batterirum) – ingen skabelon i 0.9.0: nye() nedenfor
    ALLE = tuple(b for b in BS.SENSORER + NS.SENSORER if not b.husk and b.noegle not in NYE)  # (energien uden SOC-ændring er en trigger-skabelon: energi() nedenfor)
    for b in ALLE:
        k, g = alle[b.noegle]
        sek = lambda d: (d or {}).get('seconds', 0) + 60 * (d or {}).get('minutes', 0)  # noqa: E731
        assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.til_s, b.fra_s) == (
            k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), sek(g.get('delay_on')), sek(g.get('delay_off'))), b.noegle
        assert b.minut == ('now()' in g['state']), b.noegle
        kilder = set(re.findall(r"(?:binary_sensor|input_boolean|input_number|sensor|number|switch|script)\.\w+(?!\w|' ~)", g['state'] + g.get('availability', '')))
        kilder = {x for x in kilder if not x.endswith(('_p', '_program_'))}  # sammensatte navne dækkes af b.kilder (alle perioder)
        assert kilder <= set(b.kilder), (b.noegle, kilder - set(b.kilder))
    rnd = random.Random(3)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    TAL = lambda *x: str(vaelg(*x, 'unknown', 'unavailable'))  # noqa: E731

    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    ur, uret = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: uret[0]  # (hele døgnet: det aktive program for hver time – audit 3/12 C5)

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        uret[0] = ur() + timedelta(hours=rnd.randint(0, 23), minutes=rnd.randint(0, 59))
        for e in (BS.STYRING, BS.OVERTAGET, BS.SKYGGE, BS.FRISK, BS.BRUGBAR, BS.START, BS.HELIOS, 'binary_sensor.wattlas_konfigureret',
                  'switch.emhass_opstart_klar', 'binary_sensor.emhass_styrekanal_ok', 'binary_sensor.emhass_reserveplan_aktiv',
                  'switch.wattlas_netladning', 'binary_sensor.emhass_ui_netdata_ok', *(f'switch.emhass_netladning_p{i}' for i in range(1, 7))):
            S(e, vaelg('on', 'off', 'on', 'unavailable'))
        S('binary_sensor.wattlas_konfigureret', vaelg('on', 'off'), {'mangler': vaelg(None, [], ['number.wattlas_slid', 'text.wattlas_vejr_entitet'])})
        S(BS.PLAN_B, TAL(rnd.uniform(-6000, 6000), 0, 160, -600)); S(BS.PLAN_NET, TAL(rnd.uniform(-100, 100), 0, 40)); S(BS.PLAN_SOC, TAL(rnd.uniform(0, 100), 100))
        S(BS.SOC, TAL(rnd.uniform(0, 100), 10, 50)); S(BS.BATT, TAL(rnd.uniform(-6000, 6000), -50, -400))
        S('sensor.emhass_ui_afladegraense_w', TAL(rnd.uniform(0, 12000), 5000)); S('sensor.emhass_ui_periode_soc', TAL(rnd.uniform(0, 100), 60))
        for i in range(1, 7):
            S(f'number.wattlas_program_{i}_power', TAL(round(rnd.uniform(0, 12000), -2), 5000)); S(f'number.wattlas_program_{i}_soc', TAL(rnd.randint(5, 100)))
        S('sensor.emhass_solproduktion_samlet', TAL(rnd.uniform(0, 9000))); S('sensor.emhass_m_load_w_totalpower', TAL(rnd.uniform(0, 9000)))
        for i in (1, 2, 3):
            S(f'sensor.emhass_ui_fase_{i}', TAL(rnd.uniform(0, 40), 26))
        S('number.wattlas_sikring_a', TAL(0, 25, 35)); S('number.wattlas_fase_graense_a', TAL(16, 20))
        S('sensor.emhass_m_battery_temperature', TAL(rnd.uniform(-5, 50), 46, 4))
        if rnd.random() > .1:
            S('sensor.emhass_m_inverter_status', vaelg('Normal', 'normal', 'Fault', 'Standby', 'unknown', 'unavailable'))
        S('sensor.emhass_ui_energi_uden_soc_aendring', vaelg('1.23', '0', '12', 'unknown', '2.5'), {'mistanke': vaelg(True, False, None, 'true')})
        # nødstop-kæden: målesættet er oftest godt, så hver enkelt kontrol også afgør resultatet
        for e in (NS.BESKED, NS.KLAR):
            S(e, vaelg('on', 'on', 'off', 'unavailable'))
        S(NS.PLANVALG, vaelg('Frisk', 'Frisk', 'Reserve', 'Ingen', 'unknown'))
        for e in NS._MAAL[1:]:
            if rnd.random() > .05:
                S(e, vaelg(*[str(round(rnd.uniform(-5000, 5000)))] * 8, 'unknown', 'unavailable', 'nan'))
        for e in NS._FASE_V:
            S(e, vaelg(*[str(rnd.uniform(205, 250))] * 10, str(rnd.uniform(190, 265)), '200', '255', 'unavailable', 'x'))
        if rnd.random() < .3:
            S(BS.SOC, vaelg('-1', '0', '100', '100.5', 'nan', 'inf', 'unknown'))
        S(NS.V, vaelg(*[str(rnd.uniform(46, 57))] * 6, str(rnd.uniform(40, 62)), '45', '58', '0', 'unavailable'))
        if rnd.random() > .3:
            S(BS.BATT, TAL(rnd.uniform(-6000, 6000)))
        if rnd.random() < .15:
            S(NS.STATUS, 'Normal')
        nu = uret[0].timestamp()
        S(NS.KILDE, vaelg(*NS.KANALER[:4], 'SPF', 'Andet', 'unknown'), {'sample_time': vaelg(*[nu - rnd.uniform(-3, 40)] * 4, None, 'x', str(nu - 3))})
        for e in ('sensor.wattlas_maks_afladestroem', 'sensor.wattlas_maks_ladestroem', 'number.wattlas_maks_afladestroem_a', 'number.wattlas_maks_ladestroem_a'):
            S(e, TAL(round(rnd.uniform(0, 250), 1), 0, 100, -5))
        for e in ('number.wattlas_maks_afladeeffekt_w', 'number.wattlas_maks_ladeeffekt_w'):
            S(e, TAL(round(rnd.uniform(0, 15000)), 5000, 0, 99999))
        if rnd.random() < .5:  # et godt målesæt, hvor højst én måling er dårlig: så afgør hver enkelt kontrol udfaldet
            godt = {NS.BESKED: 'on', NET: 'on', BS.SOC: '50', NS.V: '52', NS.STATUS: 'Normal', **{e: '100' for e in NS._MAAL + (BS.BATT,)},
                    **{e: '230' for e in NS._FASE_V}}
            for e, s in godt.items():
                S(e, s)
            if rnd.random() < .7:
                S(rnd.choice(list(godt)), vaelg('off', 'unknown', 'unavailable', 'nan', '-1', '101', '44.9', '58.1', '199', '256', 'normal', 'Fault'))

    ens, udfald = 0, {}
    for runde in range(1500):
        tilfaeldig()
        L = BS.Laeser(hass)
        for b in ALLE:
            k, g = alle[b.noegle]
            ok_gl = T.Template(g['availability'], hass).async_render() if 'availability' in g else True
            v, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            v_gl = T.Template(g['state'], hass).async_render()
            if k == 'binary_sensor':
                assert bool(v) == T.result_as_boolean(v_gl), (runde, b.noegle, v, v_gl)
            else:
                assert str(v) == str(v_gl), (runde, b.noegle, v, v_gl)
            for a, skabelon in (g.get('attributes') or {}).items():
                a_gl = T.Template(skabelon, hass).async_render() if '{' in skabelon else skabelon
                if isinstance(a_gl, str):  # (audit 6/12, bevidst forskel i teksten: forklaringen nævner grænsen, koden bruger – 200–255 V)
                    a_gl = a_gl.replace('210–250 V', '200–255 V')
                assert attr.get(a) == a_gl, (runde, b.noegle, a, attr.get(a), a_gl)
            ens += 1
            udfald.setdefault(b.noegle, {}).setdefault(bool(v), 0); udfald[b.noegle][bool(v)] += 1
    dt_util.now = ur
    assert ens > 7000, ens
    for b in NS.SENSORER:  # hver nødstop-sensor er både sand og falsk (eller > 0 og 0) i mindst 30 runder – ellers prøves kontrollerne ikke
        assert min(udfald[b.noegle].values(), default=0) >= 30 and len(udfald[b.noegle]) == 2, (b.noegle, udfald[b.noegle])
    print(f'Beskeds-sensorerne og nødstop-kæden i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)

    # 2) forsinkelse og gendannelse: Wattlas' binære sensor mod HA's skabelon-binærsensor med samme (korte) forsinkelser og samme forløb
    hass = await ny_hass()
    S = hass.states.async_set
    b = dataclasses.replace(next(x for x in BS.SENSORER if x.noegle == 'emhass_ui_lav_soc'), til_s=0.6, fra_s=0.1)
    _, g = alle['emhass_ui_lav_soc']
    skabelon = {**g, 'unique_id': 'tvilling', 'default_entity_id': 'binary_sensor.tvilling', 'delay_on': {'milliseconds': 600}, 'delay_off': {'milliseconds': 100}}
    S(BS.STYRING, 'on'); S(BS.SOC, '50')
    _, gf = alle['emhass_ui_data_frisk']; _, gd = alle['emhass_ui_datafejl']
    tf = {**gf, 'unique_id': 'tv_frisk', 'default_entity_id': 'binary_sensor.tv_frisk'}
    td = {**gd, 'unique_id': 'tv_datafejl', 'default_entity_id': 'binary_sensor.tv_datafejl', 'delay_on': {'milliseconds': 300}, 'delay_off': {'milliseconds': 700},
          'state': gd['state'].replace(NS.FRISK, 'binary_sensor.tv_frisk'), 'attributes': {}}
    assert await async_setup_component(hass, 'template', {'template': [{'binary_sensor': [skabelon, tf, td]}]})  # tf/td: del 3
    komp = EntityComponent(__import__('logging').getLogger('test'), 'binary_sensor', hass)
    mig = BinaerSensor(b)
    # del 3's kæde oprettes samtidig med skabelonerne, så begge starter ens (en falsk første tilstand venter delay_off, også i HA)
    frisk = BinaerSensor(next(x for x in NS.SENSORER if x.noegle == 'emhass_ui_data_frisk'))
    fejl = BinaerSensor(dataclasses.replace(next(x for x in NS.SENSORER if x.noegle == 'emhass_ui_datafejl'), til_s=0.3, fra_s=0.7))
    await komp.async_add_entities([mig, frisk, fejl]); await hass.async_block_till_done()

    async def vent(s):
        await asyncio.sleep(s); await hass.async_block_till_done()

    def par():
        return hass.states.get('binary_sensor.tvilling').state, hass.states.get('binary_sensor.emhass_ui_lav_soc').state
    # delay_on og delay_off er meget forskellige, så en ombytning ses; et kort blip afbryder forsinkelsen
    # en kilde, der ændrer sig uden at ændre resultatet (SOC 10 → 11 → 12), genstarter ikke forsinkelsen
    forloeb = [('50', 0.1), ('10', 0.3), ('50', 0.2), ('10', 0.8), ('50', 0.05), ('10', 0.1), ('50', 0.3), ('10', 0.8), ('50', 0.3),
               ('10', 0.2), ('11', 0.2), ('12', 0.3), ('50', 0.05), ('51', 0.04), ('52', 0.2)]
    for soc, s in forloeb:
        S(BS.SOC, soc); await vent(s)
        assert par()[0] == par()[1], (soc, par())
    # en kildeændring, der ikke ændrer noget, skriver ikke (som skabelonen): last_reported står stille
    foer = hass.states.get('binary_sensor.emhass_ui_lav_soc').last_reported
    S(BS.SOC, '10.0'); await vent(0.05)
    assert hass.states.get('binary_sensor.emhass_ui_lav_soc').last_reported == foer, 'uændret: ingen skrivning'
    S(BS.SOC, 'unavailable'); await vent(0.1)
    assert hass.states.get('binary_sensor.emhass_ui_lav_soc').state == 'unavailable' == hass.states.get('binary_sensor.tvilling').state
    print('Forsinkelse (delay_on/delay_off) og utilgængelig som HA\'s skabelon: OK')

    # gendannelse ved opstart (som skabelonen): sidste tilstand 'on' bliver stående, til delay_off er gået – selv om betingelsen er falsk
    from homeassistant.helpers import restore_state
    from homeassistant.util import dt as dt_util
    b2 = dataclasses.replace(b, noegle='tvilling_gendan')
    restore_state.async_get(hass).last_states_by_entity_id['binary_sensor.tvilling_gendan'] = restore_state.StoredState(
        core.State('binary_sensor.tvilling_gendan', 'on'), None, dt_util.utcnow())
    S(BS.SOC, '50')
    g2 = BinaerSensor(b2)
    await komp.async_add_entities([g2]); await hass.async_block_till_done()
    assert hass.states.get('binary_sensor.tvilling_gendan').state == 'on', 'den gendannede tilstand gælder under forsinkelsen'
    await vent(0.4)
    assert hass.states.get('binary_sensor.tvilling_gendan').state == 'off'
    # … også første gang efter opdateringen: skabelonens tilstand er gemt under dens registrering, som flyttes til Wattlas (__init__._fra_skabeloner)
    from datetime import timedelta
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.entity_platform import EntityPlatform
    from custom_components.wattlas.kerne import _fra_skabeloner
    reg = er.async_get(hass)
    E = 'binary_sensor.emhass_ui_planfejl'
    gl = reg.async_get_or_create('binary_sensor', 'template', 'emhass_ui_planfejl', suggested_object_id='emhass_ui_planfejl')
    restore_state.async_get(hass).last_states_by_entity_registry_id[gl.id] = restore_state.StoredState(core.State(E, 'on'), None, dt_util.utcnow(), gl.id)
    S(E, 'unavailable', {'restored': True})  # sådan står den efter genstarten
    _fra_skabeloner(hass)
    hass.states.async_remove(E)
    S(BS.STYRING, 'off')  # betingelsen er falsk: kun den gendannede tilstand kan give 'on'
    plat = EntityPlatform(hass=hass, logger=__import__('logging').getLogger('test'), domain='binary_sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)  # som i HA: platformen hedder wattlas
    await plat.async_add_entities([BinaerSensor(next(x for x in NS.SENSORER if x.noegle == 'emhass_ui_planfejl'))]); await hass.async_block_till_done()
    assert reg.async_get(E).id == gl.id and hass.states.get(E).state == 'on', ('planfejl gendannes efter flytningen', reg.async_get(E), hass.states.get(E))
    await plat.async_reset(); S(BS.STYRING, 'on')
    print('Gendannelse ved opstart (også første gang efter flytningen): OK')

    # 3) nødstop-kæden samlet: friske målinger → datafejl (med forsinkelse) i Python mod de samme to skabeloner fra 0.9.0
    godt = {NS.BESKED: 'on', BS.STYRING: 'on', NS.SOC: '50', NS.V: '52', NS.STATUS: 'Normal', **{e: '100' for e in NS._MAAL}, **{e: '230' for e in NS._FASE_V}}
    for e, s in godt.items():
        S(e, s)
    await vent(1)

    def kaede():
        return tuple(hass.states.get(e).state for e in ('binary_sensor.tv_frisk', NS.FRISK, 'binary_sensor.tv_datafejl', 'binary_sensor.emhass_ui_datafejl'))
    forloeb = [(NS.STATUS, 'Fault', 0.1), (NS.STATUS, 'Normal', 0.1), (NS.STATUS, 'Fault', 0.5), (NS.V, '40', 0.2), (NS.STATUS, 'Normal', 0.2),
               (NS.V, '52', 0.4), ('sensor.emhass_m_grid_current_v_l2', '260', 0.4), ('sensor.emhass_m_grid_current_v_l2', '231', 0.9),
               (NS.BESKED, 'off', 0.5), (NS.BESKED, 'on', 0.2), (BS.STYRING, 'off', 0.1), (BS.STYRING, 'on', 0.5)]
    set_ = set()
    for e, s, t in forloeb:
        S(e, s); await vent(t)
        k = kaede()
        assert k[0] == k[1] and k[2] == k[3], (e, s, k)
        set_.add(k)
    assert {('on', 'on', 'off', 'off'), ('off', 'off', 'on', 'on'), ('off', 'off', 'off', 'off')} <= set_, set_
    print('Nødstop-kæden (friske målinger → datafejl med forsinkelse) som skabelonerne: OK')
    await hass.async_stop(force=True)



async def energi():
    """Energien uden SOC-ændring (trigger-skabelon med `this`): 1) tvilling med tilfældige forrige værdier og fast ur, 2) et forløb, hvor
    energien lægges sammen hvert 30. s og nulstilles ved ændret SOC, og mistanken bliver stående, 3) gendannelse efter genstart."""
    import logging
    from datetime import timedelta
    from homeassistant.helpers import entity_registry as er, restore_state as rs
    from homeassistant.helpers.entity_platform import EntityPlatform
    from homeassistant.util import dt as dt_util
    from custom_components.wattlas.sensor import HuskendeSensor
    from custom_components.wattlas.strompris import Laeser
    hass = await ny_hass()
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/emhass_overblik.yaml').read_text(encoding='utf-8')
    blok = next(x for x in yaml.safe_load(tekst)['template'] if 'triggers' in x and x['sensor'][0]['unique_id'] == 'emhass_ui_energi_uden_soc_aendring')
    g, b = blok['sensor'][0], next(x for x in BS.SENSORER if x.husk)
    assert (b.noegle, b.navn, b.enhed, b.hvert) == (g['unique_id'], g['name'], g['unit_of_measurement'], blok['triggers'][0]['seconds'])
    assert set(b.kilder) == set(blok['triggers'][1]['entity_id']), 'samme udløsere som skabelonen'
    rnd = random.Random(31)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens = 0
    for _ in range(4000):
        t = nu[0].timestamp()
        S(BS.SOC, str(vaelg(50, 50, 50, 20, 95, 'unknown', 'x', 50.5))); S(BS.BATT, str(vaelg(3000, -2500, 50, 0, 'unavailable', 8000)))
        S(BS.BESKED, vaelg('on', 'on', 'off')); S(BS.KILDE, vaelg('Deye', 'Deye', 'Huawei', '123'))
        forrige = vaelg({}, {'soc': vaelg(50.0, 20.0, 95.0, None), 'tid': t - vaelg(30, 30, 0, -5, 61, 59.5), 'watt': vaelg(3000.0, -2500.0, 50.0, 0, 'x'),
                             'gyldig': vaelg(True, True, False), 'mistanke': vaelg(False, False, True), 'kilde': vaelg('Deye', 'Deye', 'Huawei', 123)})
        tidl = vaelg('unknown', '0', '0.5', '0.95', '-1.2', '2.4', 'x')
        v = {'this': core.State('sensor.emhass_ui_energi_uden_soc_aendring', tidl, forrige)}
        tilstand, attr, ok = b.beregn(Laeser(hass, forrige, None if tidl == 'unknown' else tidl))
        assert ok and float(tilstand) == float(T.Template(g['state'], hass).async_render(v, parse_result=False).strip()), (forrige, tidl, tilstand)
        for a_, sk in g['attributes'].items():
            assert attr[a_] == T.Template(sk, hass).async_render(v), (a_, attr[a_], T.Template(sk, hass).async_render(v), forrige)
        ens += 1
    print(f'Energien uden SOC-ændring i Python = trigger-skabelonen fra 0.9.0 ({ens} sammenligninger): OK')
    # forløb: 3 kW afladning i 30-sekunders skridt uden SOC-ændring → energien vokser, mistanken slår til og bliver; ny SOC nulstiller
    S(BS.SOC, '50'); S(BS.BATT, '3000'); S(BS.BESKED, 'on'); S(BS.KILDE, 'Deye')
    tilstand, attr = None, {}
    for k in range(50):
        nu[0] = nu[0] + timedelta(seconds=30)
        tilstand, attr, _ = b.beregn(Laeser(hass, attr, tilstand))
    assert abs(float(tilstand) - 49 * 3000 * 30 / 3600000) < 1e-6 and attr['mistanke'] is True, ('49 skridt à 30 s med 3 kW', tilstand, attr)
    S(BS.BATT, '0'); nu[0] = nu[0] + timedelta(seconds=30); tilstand, attr, _ = b.beregn(Laeser(hass, attr, tilstand))
    assert attr['mistanke'] is True, 'mistanken bliver stående, til SOC ændrer sig'
    S(BS.SOC, '49'); nu[0] = nu[0] + timedelta(seconds=30); tilstand, attr, _ = b.beregn(Laeser(hass, attr, tilstand))
    assert tilstand == 0 and attr['mistanke'] is False, ('ny SOC nulstiller', tilstand, attr)
    print('Energien lægges sammen, mistanken står til SOC ændrer sig, og ny SOC nulstiller: OK')
    dt_util.now = ur
    # gendannelse: efter en genstart står den gemte værdi, til næste udløser regner videre fra den
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', b.noegle, suggested_object_id=b.noegle)
    gemt = {'soc': 50.0, 'tid': dt_util.now().timestamp() - 20, 'watt': 3000.0, 'gyldig': True, 'mistanke': False, 'kilde': 'Deye'}
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(core.State(f'sensor.{b.noegle}', '0.7', {**gemt, 'friendly_name': 'x'}),
                                                                                   None, dt_util.utcnow(), post.id)
    S(BS.SOC, '50'); S(BS.BATT, '3000')
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities([HuskendeSensor(b)]); await hass.async_block_till_done()
    st = hass.states.get(f'sensor.{b.noegle}')
    assert st.state == '0.7' and st.attributes['tid'] == gemt['tid'] and st.attributes['unit_of_measurement'] == 'kWh', ('gendannet, ikke regnet', st)
    S(BS.BATT, '2900'); await hass.async_block_till_done()  # en udløser: regner videre fra den gendannede værdi
    st = hass.states.get(f'sensor.{b.noegle}')
    assert 0.7 < float(st.state) < 0.8, ('regner videre fra 0,7 kWh', st.state)
    print('Energien uden SOC-ændring gendannes efter genstart og regner videre: OK')
    await hass.async_stop(force=True)


async def nye():
    """Audit 3/12 A5: styringen slået fra, men inverteren ikke givet tilbage ("har overtaget" står) – en problem-sensor efter 2 min. Alle
    andre kræver styringen "til" og går fra her."""
    hass = await ny_hass()
    b = next(x for x in BS.SENSORER if x.noegle == 'emhass_ui_ikke_givet_tilbage')
    assert (b.domaene, b.device_class, b.til_s, set(b.kilder)) == ('binary_sensor', 'problem', 120, {BS.STYRING, BS.OVERTAGET}), b
    for sty in ('on', 'off', 'unavailable', None):
        for ov in ('on', 'off', 'unavailable', None):
            for e, v in ((BS.STYRING, sty), (BS.OVERTAGET, ov)):
                hass.states.async_remove(e) if v is None else hass.states.async_set(e, v)
            v, attr, ok = b.beregn(BS.Laeser(hass))
            assert ok and v == (sty == 'off' and ov == 'on') and 'prøver igen hvert minut' in attr['forklaring'], (sty, ov, v)
    await hass.async_stop(force=True)
    print('Ny problem-sensor: styringen fra, men inverteren ikke givet tilbage: OK')


asyncio.run(main())
asyncio.run(energi())
asyncio.run(nye())
