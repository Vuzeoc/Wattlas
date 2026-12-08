# Omskrivningen fase 5½: wattlas.tilsidesaet, wattlas.hvadhvis og wattlas.systemtest (tjenester.py) = scriptene fra før flytningen
# (tests/tvilling/scripts_fase5.yaml). To HA'er får samme tilfældige kald, tilstande og frosne ur; hvert kald videre (hjælperne,
# logbogen, reguleringen, planens script, systemtestens tekst) skal være ens og komme i samme rækkefølge – også når kaldene overlapper
# (tilsidesættelsen: queued; hvad-hvis og systemtest: single), når planen allerede regner (hvad-hvis venter, højst 2 min), og når
# batteriet svarer straks, sent eller aldrig (systemtesten venter på den målte effekt). Bevidst forskel: en ukendt tilstand afvises
# straks (scriptet loggede "til …" og regulerede). Kør: python tests/test_tjenester_styring.py
import asyncio, random
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import tjenester as TJ
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

SCRIPTS = yaml.safe_load((REPO / 'tests/tvilling/scripts_fase5.yaml').read_text(encoding='utf-8'))['script']
SCRIPTS['wattlas_hvadhvis']['sequence'][1]['timeout'] = '00:00:01'  # (2 min er for længe i en test – Python: HV_VENT_S)
HOP = {('script', 'wattlas_tilsidesaet'), ('wattlas', 'tilsidesaet'), ('script', 'wattlas_hvadhvis'), ('wattlas', 'hvadhvis'),
       ('script', 'wattlas_systemtest'), ('wattlas', 'systemtest')}  # (testens egne kald og systemtestens kald af tilsidesættelsen)
FALSKE = (('input_number', 'set_value'), ('input_select', 'select_option'), ('input_datetime', 'set_datetime'), ('logbook', 'log'),
          ('script', 'emhass_reguler'), ('script', 'emhass_test_helios'), ('input_text', 'set_value'))


from custom_components.wattlas.hjaelpere import DRIFT_GAMMEL  # noqa: E402
# (fase 8: tilsidesættelsens, hvad-hvis' og systemtestens hjælpere er integrationens – facit skriver de gamle; Python gennem aliaset, som før
# genstarten efter en opdatering: de gamle findes her i begge HA'er)
G = {n: DRIFT_GAMMEL[n] for n in (TJ.TS, TJ.TS_TIL, TJ.TS_SOC, TJ.SOLSALG_TIL, TJ.HV_STATUS, TJ.SYSTEMTEST)}


def gamle(hass):
    for g in G.values():
        hass.states.async_set(g, 'ingen' if g.startswith('input_select') else '')
    hass.states.async_set('script.emhass_reguler', 'off')  # (det gamle script findes: kontrol.kald bruger det)


async def koer(vej, seed):
    rnd, rsvar = random.Random(seed), random.Random(seed + 500)
    hass = await ny_hass()
    TJ.HV_VENT_S = 1
    if vej == 'yaml':
        assert await async_setup_component(hass, 'script', {'script': {k: SCRIPTS[k] for k in ('wattlas_tilsidesaet', 'wattlas_hvadhvis', 'wattlas_systemtest')}})
    else:
        TJ.opret(hass)
    gamle(hass)
    log = []
    S = hass.states.async_set

    async def falsk(call):
        await asyncio.sleep(0)  # (en rigtig tjeneste venter: ellers kører HA kaldene færdige med det samme, og kø/rækkefølge prøves ikke)
        d = call.data
        if (call.domain, call.service) == ('input_select', 'select_option'):
            S(G[TJ.TS], d['option'])
        elif (call.domain, call.service) == ('input_text', 'set_value'):
            S(d['entity_id'][0] if isinstance(d['entity_id'], list) else d['entity_id'], d['value'])
        elif (call.domain, call.service) == ('script', 'emhass_reguler'):  # (batteriet svarer på tilsidesættelsen: straks, sent eller aldrig)
            ts = hass.states.get(G[TJ.TS]).state if hass.states.get(G[TJ.TS]) else 'ingen'
            w = {'lad': rsvar.choice((-2500, -2500, 0, -200)), 'brug': rsvar.choice((1200, 1200, 50)), 'ingen': 0}.get(ts)
            if w is not None:
                forsink = rsvar.choice((0, 0, .15, 3))
                hass.loop.call_later(forsink, lambda: S(TJ.BATT, str(w)))
        elif (call.domain, call.service) == ('script', 'emhass_test_helios'):
            await asyncio.sleep(0)
    for d, t in FALSKE:
        hass.services.async_register(d, t, falsk)

    @callback
    def spy(ev):
        k = (ev.data['domain'], ev.data['service'])
        if k not in HOP:
            d = dict(ev.data['service_data'])
            if isinstance(d.get('entity_id'), list) and len(d['entity_id']) == 1:  # (scriptets target: giver en liste)
                d['entity_id'] = d['entity_id'][0]
            log.append((*k, repr(sorted(d.items()))))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    v = lambda *x: rnd.choice(x)  # noqa: E731
    tj = lambda navn: ('script', f'wattlas_{navn}') if vej == 'yaml' else ('wattlas', navn)  # noqa: E731
    runder = []
    for n in range(30):
        nu[0] = nu[0] + timedelta(minutes=rnd.randint(1, 3000))
        hvad = v('tilsidesaet', 'tilsidesaet', 'hvadhvis', 'systemtest')
        if hvad == 'tilsidesaet':
            for _ in range(v(1, 1, 3)):  # (queued: i rækkefølge)
                d = {'tilstand': v(*(t for t in TJ.TILSTANDE if t != 'saelg'))}  # (1.1.2 "saelg" fandtes ikke i scriptet – test_batterisalg_deye)
                if rnd.random() < .8:
                    d['minutter'] = v(120, 5, 15, 30.7, '45', 'x', None, 2000, 1440, '90.9')
                if rnd.random() < .8:
                    d['soc'] = v(80, 83, 82.5, '77', 12, 101, 'x', None, 62.5, 67.5)
                await hass.services.async_call(*tj('tilsidesaet'), d, blocking=False, context=core.Context())
        elif hvad == 'hvadhvis':
            S(TJ.HELIOS, v('off', 'off', 'on'))
            if rnd.random() < .7:
                S('number.wattlas_batteri_kwh', v('30', '15.5', 'unknown'))
            else:
                hass.states.async_remove('number.wattlas_batteri_kwh')
            d = {k: v(x, '7', None, 0) for k, x in (('reserve', 25), ('slut_soc', 40), ('max_net_kw', 9.5), ('slid', 0.1), ('forbruger', True), ('batteri_kwh', 7.5))
                 if rnd.random() < .6}
            for _ in range(v(1, 1, 2)):  # (single: det andet ignoreres)
                await hass.services.async_call(*tj('hvadhvis'), d, blocking=False, context=core.Context())
            if hass.states.get(TJ.HELIOS).state == 'on' and rnd.random() < .6:
                await asyncio.sleep(.2); S(TJ.HELIOS, 'off')  # (planen bliver færdig – ellers giver hvad-hvis op efter tiden)
        else:
            god = rnd.random() < .6
            for e, x in (('switch.emhass_styring_aktiv', 'on'), ('input_boolean.emhass_har_overtaget', 'on'), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'),
                         ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on')):
                S(e, x if god or rnd.random() < .8 else v('off', 'on', 'unavailable'))
            S('sensor.emhass_m_battery_soc', v('52', '52', '40.5', '85', '19.9', '90', 'unavailable') if not god else v('52', '40.5', '33', '85'))
            S('number.wattlas_reserve', v('15', '20', '50', 'x'))
            S('sensor.wattlas_elbil_effekt', v('0', '0', '0', '7000', 'unknown'))
            S('sensor.emhass_m_load_w_totalpower', v('900', '200', '399.6', 'unknown'))
            S(TJ.BATT, v('0', '0', '-2000', '-300', '400', 'unknown'))
            if god and rnd.random() < .25:  # (alt klar, men en tilsidesættelse er i gang)
                S('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'on')
            for _ in range(v(1, 1, 2)):  # (single, max_exceeded: silent)
                await hass.services.async_call(*tj('systemtest'), {'vent_s': v(.4, .4, .25)}, blocking=False, context=core.Context())
        await hass.async_block_till_done()
        await asyncio.sleep({'hvadhvis': 1.3, 'systemtest': 1.0}.get(hvad, 0))  # (alle ventetider udløbet)
        await hass.async_block_till_done()
        runder.append((hvad, list(log))); log.clear()
    dt_util.now = ur
    await hass.async_stop(force=True)
    return runder


async def main():
    n = {'tilsidesættelser': 0, 'regulering': 0, 'hvadhvis': 0, 'hvadhvis opgivet': 0, 'ikke startet': 0, 'lader ok': 0, 'lader nej': 0,
         'aflader ok': 0, 'aflader uafgjort': 0}
    for seed in range(8):
        y, p = await koer('yaml', seed), await koer('python', seed)  # (efter hinanden: uret er fælles)
        # bevidst forskel (1.1.0): hvad-hvis sender også 'batterisalg' (standard False – salg fra batteriet kun i beregningen); scriptet kendte det ikke
        p = [(h, [tuple(x.replace(", 'batterisalg': False", '') if isinstance(x, str) else x for x in e) for e in L]) for h, L in p]
        # bevidst forskel (1.1.5): uden felt er max_net_kw 0 (= planens ene importgrænse), ikke scriptets 11 kW (11 sendes aldrig i testen)
        y = [(h, [tuple(x.replace("'max_net_kw': 11,", "'max_net_kw': 0,") if isinstance(x, str) else x for x in e) for e in L]) for h, L in y]
        for i, (a, b) in enumerate(zip(y, p)):
            assert a == b, (seed, i, next(((c, d) for c, d in zip(a[1], b[1]) if c != d), (len(a[1]), len(b[1]))))
        assert len(y) == len(p)
        for hvad, k in y:
            t = ' '.join(x[2] for x in k)
            n['tilsidesættelser'] += sum(x[:2] == ('input_select', 'select_option') for x in k)
            n['regulering'] += sum(x[:2] == ('script', 'emhass_reguler') for x in k)
            n['hvadhvis'] += sum(x[:2] == ('script', 'emhass_test_helios') for x in k)
            n['hvadhvis opgivet'] += hvad == 'hvadhvis' and not any(x[:2] == ('script', 'emhass_test_helios') for x in k)
            n['ikke startet'] += 'Ikke startet' in t
            n['lader ok'] += 'Lader: OK' in t; n['lader nej'] += 'Lader: NEJ' in t
            n['aflader ok'] += 'Aflader: OK' in t; n['aflader uafgjort'] += 'Aflader: uafgjort' in t
    assert all(x > 2 for x in n.values()), n
    print(f'Tilsidesættelse, hvad-hvis og systemtest i Python = scriptene (8 × 30 kald, {n}): OK')
    # bevidst forskel: en ukendt tilstand afvises straks, intet skrives
    hass = await ny_hass()
    TJ.opret(hass)
    kald = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, lambda ev: kald.append(ev.data['domain']) if ev.data['domain'] != 'wattlas' else None)
    for d in ({'tilstand': 'x'}, {}):
        try:
            await hass.services.async_call('wattlas', 'tilsidesaet', d, blocking=True)
            raise AssertionError(('ikke afvist', d))
        except Exception as e:  # noqa: BLE001
            assert 'ikke afvist' not in str(e), e
    await hass.async_block_till_done()
    assert not kald, kald
    # en systemtest, der var i gang, da HA stoppede, vises som afbrudt efter start
    for tekst, afbrudt in (('Lader fra elnettet … (10:00)', True), ('Bruger batteriet til huset … (10:02)', True), ('04/03 10:05 · Lader: OK · Aflader: OK', False)):
        hass2 = await ny_hass()
        assert await async_setup_component(hass2, 'input_text', {'input_text': {'wattlas_systemtest': {'max': 255}}})
        hass2.states.async_set(G[TJ.SYSTEMTEST], tekst)
        hass2.set_state(core.CoreState.starting)
        TJ.opret(hass2)
        hass2.set_state(core.CoreState.running)
        hass2.bus.async_fire('homeassistant_started')
        await hass2.async_block_till_done()
        assert (hass2.states.get(G[TJ.SYSTEMTEST]).state == TJ.AFBRUDT) is afbrudt, (tekst, hass2.states.get(G[TJ.SYSTEMTEST]).state)
        await hass2.async_stop(force=True)
    await hass.async_stop(force=True)
    print('Ukendt tilstand afvist, afbrudt systemtest vist efter start: OK')
    # bevidst forskel: fejler reguleringen eller afbrydes testen undervejs, stoppes tilsidesættelsen straks (scriptet ventede på udløbet)
    import voluptuous as vol
    for hvordan in ('fejl', 'afbrudt'):
        hass = await ny_hass()
        TJ.opret(hass)
        valg = []

        async def reguler(_call, h=hass, hv=hvordan):
            if hv == 'fejl' and valg[-1] == 'brug':
                raise vol.Invalid('inverteren svarer ikke')
        hass.services.async_register('script', 'emhass_reguler', reguler)
        gamle(hass)
        for d, t in FALSKE:
            if (d, t) != ('script', 'emhass_reguler'):
                hass.services.async_register(d, t, lambda call: valg.append(call.data['option']) if call.service == 'select_option' else
                                             hass.states.async_set(G[TJ.SYSTEMTEST], call.data['value']) if call.service == 'set_value' and 'systemtest' in str(call.data['entity_id']) else None)
        for e, x in (('switch.emhass_styring_aktiv', 'on'), ('input_boolean.emhass_har_overtaget', 'on'), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'),
                     ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('sensor.emhass_m_battery_soc', '52'), (TJ.BATT, '0')):
            hass.states.async_set(e, x)
        if hvordan == 'afbrudt':  # (fx HA, der lukker, mens testen venter på batteriet)
            t = hass.async_create_task(TJ.systemtest(hass, 5))
            await asyncio.sleep(.5)
            assert valg == ['lad'], valg
            t.cancel()
        else:
            t = hass.async_create_task(hass.services.async_call('wattlas', 'systemtest', {'vent_s': .1}, blocking=True))
        try:
            await t
        except BaseException:  # noqa: BLE001
            pass
        await hass.async_block_till_done()
        assert valg[-1] == 'ingen' and hass.states.get(G[TJ.SYSTEMTEST]).state == TJ.STOPPET, (hvordan, valg, hass.states.get(G[TJ.SYSTEMTEST]).state)
        assert not hass.data.get('wattlas_koerer_systemtest'), 'kan køres igen'
        await hass.async_stop(force=True)
    print('Systemtesten stopper tilsidesættelsen ved fejl og afbrydelse: OK')


asyncio.run(main())
