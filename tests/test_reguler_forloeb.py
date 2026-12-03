# Omskrivningen fase 6: reguleringen i Python (reguler.koer) = script.emhass_reguler fra før flytningen (tests/tvilling/emhass_forbindelse_fase5.yaml)
# over forløb. To HA'er får samme tilfældige forløb af målinger, plan og grænser (30 s pr. tik, frosset ur); det, reguleringen selv skriver
# (ladestrømmen, netladnings-kontakterne, planens tal, programmerne), skrives af falske skrivere i hver HA for sig og føder næste tik – så
# rampen (+10 A op, ned med det samme), pausen efter netladning og tilbageleveringen prøves over tid. Skriveren er indimellem "døv" (strømmen
# bliver ikke sat). Hvert kald (skrivere, kontakter, hjælpere, skygge-hændelse) skal være ens, tik for tik. Kør: python tests/test_reguler_forloeb.py
import asyncio, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import reguler as RG, tjenester as TJ
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
SEQ = yaml.load((REPO / 'tests/tvilling/emhass_forbindelse_fase5.yaml').read_text(encoding='utf-8'), L_)['script']['emhass_reguler']['sequence']


def vindue(hass):
    """Fase 8: reguleringens skrivere er kernens kørsler (kontrol.py) – her de falske "scripts", så loggen er den samme som scriptets. Planens
    flag og tal står under de gamle navne (som i vinduet før genstarten efter en opdatering): Python skriver dem dér (indstilling.eid)."""
    from custom_components.wattlas import kontrol as K
    for n, mode in (('emhass_skriv_tal', 'queued'), ('emhass_netopladning_fra', 'queued'), ('emhass_selvforbrug', 'single')):
        K._KOERSLER[n] = ((lambda n_: lambda h, **d: h.services.async_call('script', n_, d, blocking=True))(n), mode, 30, False)
    hass.data.pop('wattlas_koersler', None)
    for e, x in (('input_boolean.emhass_plan_gyldig', 'off'), ('input_number.emhass_plan_batteri_w', '0'), ('input_number.emhass_plan_net_w', '0'),
                 ('input_number.emhass_plan_soc', '0')):
        if hass.states.get(e) is None:
            hass.states.async_set(e, x)

SKREVNE = ('number.wattlas_netladestroem', 'switch.wattlas_netladning', *(f'switch.emhass_netladning_p{i}' for i in range(1, 7)))


def tilstande(rnd, nu, n):
    """Tik n's input (ens i begge HA'er): det, reguleringen ikke selv skriver."""
    v = lambda *x: rnd.choice(x)  # noqa: E731
    t = nu.timestamp()
    slot = (t // 1800) * 1800
    pb, pn, ps = v(-4000, -3000, -2500, -2000, 0, 1500, 3000), v(-3000, 0, 30, 4000, 6000, 6000), v(15, 50, 80, 95, 100)
    d = {'binary_sensor.wattlas_konfigureret': ('on', {}), 'input_boolean.emhass_har_overtaget': (v('on', 'on', 'on', 'off'), {}),
         'switch.emhass_styring_aktiv': (v('on', 'on', 'on', 'on', 'off'), {}), 'switch.wattlas_skygge': (v('off', 'off', 'on'), {}),
         'sensor.emhass_gemt_plan': (dt_util.utc_from_timestamp(t - v(5, 300, 900)).isoformat(), {'schema': 1, 'rows': [[slot, pb, pn, ps]]}),
         'binary_sensor.emhass_ui_data_frisk': (v('on', 'on', 'on', 'off'), {}), 'binary_sensor.emhass_styrekanal_ok': ('on', {}),
         'binary_sensor.wattlas_pv_maaling_ok': (v('on', 'on', 'off'), {}), 'sensor.emhass_m_battery_soc': (v(20, 30, 49.5, 80, 98, 99, 100), {}),
         'sensor.emhass_m_battery_voltage': (v(52.5, 51, 52, 52, 44), {}), 'sensor.emhass_solproduktion_samlet': (v(0, 0, 0, 3000), {}),
         'sensor.emhass_m_load_w_totalpower': (v(500, 2500), {}), 'sensor.emhass_m_battery_output_w_power': (v(-4000, -2000, 0, 2500), {}),
         'sensor.emhass_m_grid_out_total_power': (v(500, 2000, 9500, 10800), {}), 'sensor.emhass_ui_afladegraense_w': (v(5000, 2700, 1200), {}),
         'number.wattlas_import_graense_w': ('11000', {}), 'number.wattlas_fase_graense_a': ('25', {}), 'number.wattlas_maks_netladeeffekt_w': ('5000', {}),
         'number.wattlas_maks_ladeeffekt_w': ('10000', {}), 'number.wattlas_maks_afladeeffekt_w': ('10000', {}), 'number.wattlas_maks_eksport_w': ('10000', {}),
         'number.wattlas_maks_netimport_w': ('11000', {}), 'number.wattlas_maks_ladestroem_a': ('100', {}), 'sensor.wattlas_maks_ladestroem': ('100', {}),
         'number.wattlas_maks_netladestroem_a': (v(60, 100), {}), 'number.wattlas_reserve': ('15', {}), 'number.wattlas_batteri_kwh': ('30', {}),
         'sensor.wattlas_aktiv_regel': (v('ingen', 'ingen', 'lad', 'gem', 'brug'), {'soc': 90}), 'binary_sensor.wattlas_elbil_hold': (v('off', 'off', 'on'), {}),
         'sensor.wattlas_skygge': ('ok', {'ville': v({}, {'switch.wattlas_netladning': 'on'})})}
    for i in (1, 2, 3):
        d[f'sensor.emhass_m_grid_current_v_l{i}'] = (v(230, 231.5), {})
        d[f'sensor.emhass_m_external_ct_w_l{i}'] = (v(800, 1500, 4500), {})
    return d


RUNDER: list = []  # stubbens reguleringsvagt: en melding pr. gennemført runde (fase 8; før YAML-mærket wattlas_reguleret)


async def koer(vej, seed):
    rnd = random.Random(seed)
    hass = await ny_hass()
    ur, nu = dt_util.now, [ur_start := dt_util.now().replace(hour=rnd.randint(0, 23), minute=0, second=10, microsecond=0)]
    dt_util.now = lambda tz=None: nu[0]
    S = lambda e, x, a=None: hass.states.async_set(e, str(x), a or {}, timestamp=nu[0].timestamp())  # noqa: E731
    doev, afbryd, log, tik = [False], [False], [], [0]

    async def skriv_tal(call):
        if afbryd[0]:  # (brugeren slår hovedafbryderen fra midt i et løb)
            S('switch.emhass_styring_aktiv', 'off')
        if not doev[0]:
            gl = hass.states.get(call.data['entitet'])
            S(call.data['entitet'], call.data['vaerdi'], dict(gl.attributes) if gl else {})

    async def netlad_fra(call):
        for e in SKREVNE[1:]:
            if hass.states.get(e) is None or hass.states.get(e).state != 'off':
                S(e, 'off')

    async def kontakt(call):
        e = call.data['entity_id']
        for x in (e if isinstance(e, list) else [e]):
            S(x, 'on' if call.service == 'turn_on' else 'off')

    async def tal_(call):
        e = call.data['entity_id']; S(e[0] if isinstance(e, list) else e, call.data['value'])
    for dom, tj, f in (('script', 'emhass_skriv_tal', skriv_tal), ('script', 'emhass_netopladning_fra', netlad_fra), ('script', 'emhass_selvforbrug', netlad_fra),
                       ('switch', 'turn_on', kontakt), ('switch', 'turn_off', kontakt), ('input_boolean', 'turn_on', kontakt), ('input_boolean', 'turn_off', kontakt),
                       ('input_number', 'set_value', tal_)):
        hass.services.async_register(dom, tj, f)

    @callback
    def spy(ev):
        d = dict(ev.data.get('service_data') or ev.data)
        if 'entity_id' in d:
            e = d['entity_id']; d['entity_id'] = sorted(e) if isinstance(e, list) and len(e) > 1 else (e[0] if isinstance(e, list) else e)
        log.append((tik[0], ev.event_type, ev.data.get('domain'), ev.data.get('service'), sorted(d.items()) if ev.event_type == 'wattlas_skygge' else sorted(
            (k, w) for k, w in d.items())))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.bus.async_listen('wattlas_skygge', spy)
    S('number.wattlas_netladestroem', 60 if seed % 5 == 1 else rnd.choice((0, 0, 60)), {'max': 160, 'step': 1}); S('switch.wattlas_netladning', 'off')  # (en rest i registeret)
    for i in range(1, 7):
        S(f'switch.emhass_netladning_p{i}', rnd.choice(('off', 'off', 'on')))  # (en anden periodes kontakt kan stå tændt)
    script = Script(hass, cv.SCRIPT_SCHEMA(SEQ), 'test', 'wattlas') if vej == 'yaml' else None
    if vej != 'yaml':
        vindue(hass)
    if vej == 'indpakning':  # (fase 8: tjenesten wattlas.reguler = kernens reguleringskørsel)
        TJ.opret(hass)
        RUNDER.clear(); hass.data['wattlas_noedstop'] = type('NS', (), {'runde': lambda self: RUNDER.append(1)})()  # (fase 8: stubbens vagt)
    nu[0] = ur_start - timedelta(minutes=15)  # (netladningen har været slukket et kvarter: pausen er overstået)
    S('switch.wattlas_netladning', 'off')
    for n in range(30):
        tik[0] = n
        nu[0] = ur_start + timedelta(seconds=30 * n)
        for e, (x, a) in tilstande(rnd, nu[0], n).items():
            S(e, x, a)
        if seed % 4 == 0:  # (hvert fjerde forløb i skygge: Wattlas regner, men skriver intet til inverteren)
            S('input_boolean.emhass_har_overtaget', 'off'); S('switch.wattlas_skygge', 'on')
            if n % 3:
                S('sensor.wattlas_skygge', 'ok', {'ville': {}})
        doev[0] = rnd.random() < .15 or seed % 5 == 1  # (hvert femte forløb: en skriver, der ikke sætter strømmen)
        afbryd[0] = rnd.random() < .08
        if vej == 'yaml':
            await script.async_run(context=core.Context())
        elif vej == 'indpakning':
            await hass.services.async_call('wattlas', 'reguler', {}, blocking=True)
        else:
            await RG.koer(hass)
        await hass.async_block_till_done()
    dt_util.now = ur
    await hass.async_stop(force=True)
    return log


async def main():
    n = {'netladning til': 0, 'strøm skrevet': 0, 'tilbage': 0, 'program': 0, 'selvforbrug': 0, 'skygge': 0}
    for seed in range(60):
        y, p = await koer('yaml', seed), await koer('python', seed)
        assert y == p, (seed, next(((a, b) for a, b in zip(y, p) if a != b), (len(y), len(p))))
        for _t, typ, dom, tj, d in y:
            d = dict(d)
            n['netladning til'] += tj == 'turn_on' and 'switch.wattlas_netladning' in str(d.get('entity_id'))
            n['strøm skrevet'] += tj == 'emhass_skriv_tal' and d.get('entitet') == 'number.wattlas_netladestroem'
            n['tilbage'] += tj == 'emhass_netopladning_fra'
            n['program'] += tj == 'emhass_skriv_tal' and str(d.get('entitet', '')).endswith('_power')
            n['selvforbrug'] += tj == 'emhass_selvforbrug'
            n['skygge'] += typ == 'wattlas_skygge'
    assert all(x > (5 if k == 'skygge' else 10) for k, x in n.items()), n
    print(f'Reguleringen i Python = scriptet over forløb (60 × 30 tik, {n}): OK')
    for seed in range(0, 60, 5):  # tjenesten wattlas.reguler (kernens kørsel) = det gamle script
        y, i = await koer('yaml', seed), await koer('indpakning', seed)
        eget = lambda x: x[3] == 'reguler' or 'wattlas_reguleret' in str(x[4])  # noqa: E731 (indpakningens egne kald: tjenesten og mærket for en gennemført runde)
        assert [x for x in y if not eget(x)] == [x for x in i if not eget(x)], (seed, next(((a, b) for a, b in zip(y, i) if a != b), None))
        assert len(RUNDER) == 30 and not any('wattlas_reguleret' in str(x[4]) for x in i), ('vagten meldt efter hver runde', len(RUNDER))
    print('wattlas.reguler (kernens kørsel) = det gamle script: OK')
    await stop_og_doed()
    await fejl_under_netladning()


async def fejl_under_netladning():
    """Bevidst forskel: fejler en skrivning midt i netladningen (fx inverterens integration), slås netladningen fra, før fejlen sendes videre
    – scriptet stoppede blot, og en for høj ladestrøm kunne blive stående."""
    from homeassistant.exceptions import HomeAssistantError
    hass = await ny_hass()
    kald = []

    async def falsk(call):
        kald.append((call.domain, call.service))
        if call.service == 'emhass_skriv_tal' and call.data['entitet'] == 'number.wattlas_program_1_soc':
            raise HomeAssistantError('inverteren svarer ikke')
    for dom, tj in (('script', 'emhass_skriv_tal'), ('script', 'emhass_netopladning_fra'), ('switch', 'turn_on'), ('switch', 'turn_off'),
                    ('input_boolean', 'turn_on'), ('input_boolean', 'turn_off'), ('input_number', 'set_value')):
        hass.services.async_register(dom, tj, falsk)
    vindue(hass)
    v = {'drift_ok': True, 'p_batt': -3000, 'p_net': 3000, 'maal': 80, 'periode': 1, 'soc': 50, 'netladning': True, 'ladeamp': 40}
    try:
        await RG.koer(hass, v)
        raise AssertionError('fejlen skulle sendes videre')
    except HomeAssistantError:
        pass
    assert kald[-2:] == [('script', 'emhass_skriv_tal'), ('script', 'emhass_netopladning_fra')], kald
    assert ('switch', 'turn_on') not in kald, kald
    await hass.async_stop(force=True)
    print('En fejl midt i netladningen slår netladningen fra: OK')


async def stop_og_doed():
    """Hovedafbryderen (kontrol.stop = script.turn_off) stopper et løb midt i; kørslen kører kun ét løb ad gangen; og er integrationen død
    (en halvt opsat kerne), skrives intet (nødstoppet tager over)."""
    from custom_components.wattlas import kontrol as K
    for doed in (False, True):
        hass = await ny_hass()
        TJ.opret(hass)
        if doed:
            hass.data['wattlas_noedstop'] = type('NS', (), {'doed': True, 'runde': lambda self: None})()
        skrevet, kald = [], []

        async def skriv_tal(call, s=skrevet):
            s.append(call.data['entitet']); await asyncio.sleep(.3)  # (inverteren svarer langsomt)
        for dom, tj, f in (('script', 'emhass_skriv_tal', skriv_tal), ('script', 'emhass_netopladning_fra', None), ('script', 'emhass_selvforbrug', None),
                           ('switch', 'turn_on', None), ('switch', 'turn_off', None), ('input_boolean', 'turn_on', None), ('input_boolean', 'turn_off', None),
                           ('input_number', 'set_value', None)):
            async def falsk(call, _f=f, k=kald):
                k.append((call.domain, call.service))
                if _f:
                    await _f(call)
            hass.services.async_register(dom, tj, falsk)
        vindue(hass)
        ur = dt_util.now
        nu = ur().replace(second=10, microsecond=0)
        dt_util.now = lambda tz=None: nu
        for e, (x, a) in tilstande(random.Random(3), nu, 0).items():
            hass.states.async_set(e, x, a, timestamp=nu.timestamp())
        for e, x in (('input_boolean.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('switch.wattlas_skygge', 'off'),
                     ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on')):
            hass.states.async_set(e, x, timestamp=nu.timestamp())
        hass.states.async_set('number.wattlas_netladestroem', '0', {'max': 160, 'step': 1}); hass.states.async_set('switch.wattlas_netladning', 'off')
        t = hass.async_create_task(K.kald(hass, 'emhass_reguler'))
        await asyncio.sleep(.1)
        if doed:
            await t
            assert not kald and not skrevet, (kald, skrevet)
        else:
            assert skrevet, ('reguleringen skriver', kald)
            await K.kald(hass, 'emhass_reguler')  # (single: et andet kald imens ignoreres)
            foer = list(kald)
            await K.stop(hass, 'emhass_reguler')
            await asyncio.sleep(1)
            await hass.async_block_till_done()
            assert kald == foer and len(skrevet) == 1, ('intet efter stop', foer, kald, skrevet)
            assert not K.koerer(hass, 'emhass_reguler')
            try:
                await t
            except BaseException:  # noqa: BLE001 (det stoppede løb)
                pass
        dt_util.now = ur
        await hass.async_stop(force=True)
    print('Hovedafbryderen stopper et løb midt i, ét løb ad gangen, intet skrives uden integrationen: OK')


asyncio.run(main())
