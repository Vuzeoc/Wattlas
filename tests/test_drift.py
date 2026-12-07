# Omskrivningen fase 6: driftens udløsere i Python (drift.py) = automationerne fra før flytningen (tests/tvilling/drift_fase6.yaml):
# reguleringen hvert 30. s, genberegningen, den automatiske genoptagelse, solsalget og tilsidesættelsens udløb. 1) Betingelser og handlinger:
# samme tilfældige tilstande (også ukendte, skygge, en plan der fejler, frosset ur) gennem automationen (automation.trigger) og Python – hvert
# kald og hver skygge-hændelse skal være ens. 2) Udløserne: tidspunkter og entiteter som automationernes (læst fra facit), start, og kun ét
# løb ad gangen. Kør: python tests/test_drift.py
import asyncio, random
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import drift as DR
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

AUT = {a['id']: a for a in yaml.safe_load((REPO / 'tests/tvilling/drift_fase6.yaml').read_text(encoding='utf-8'))['automation']}
PY = {'emhass_reguler_periodisk': DR.reguler, 'emhass_genberegn': DR.genberegn, 'emhass_automatisk_genoptagelse': DR.genoptag,
      'emhass_solsalg_efter_netto_salgspris': DR.solsalg, 'wattlas_tilsidesaettelse_udloeb': DR.udloeb}
assert set(AUT) == set(PY) == set(DR.GAMLE)
FALSKE = (('script', 'emhass_reguler'), ('script', 'emhass_test_helios'), ('script', 'emhass_genoptag'), ('system_log', 'write'),
          ('switch', 'turn_on'), ('switch', 'turn_off'), ('input_select', 'select_option'), ('logbook', 'log'))


from custom_components.wattlas.hjaelpere import DRIFT_GAMMEL  # noqa: E402
from custom_components.wattlas.indstilling import med_gamle  # noqa: E402
TS_G, TS_TIL_G = DRIFT_GAMMEL[DR.TS], DRIFT_GAMMEL[DR.TS_TIL]  # (fase 8: tilsidesættelsen er integrationens – facit læser de gamle navne)


async def betingelser():
    hass = await ny_hass()
    assert await async_setup_component(hass, 'automation', {'automation': [{k: v for k, v in a.items() if k != 'triggers'}
                                                                           | {'triggers': [{'trigger': 'event', 'event_type': 'wattlas_test_aldrig'}]}
                                                                           for a in AUT.values()]})
    await hass.async_block_till_done()
    aid = {hass.states.get(e).attributes['id']: e for e in hass.states.async_entity_ids('automation')}
    kald, fejl = [], [False]

    async def falsk(call):
        if (call.domain, call.service) == ('script', 'emhass_test_helios') and fejl[0]:
            raise HomeAssistantError('EMHASS svarer ikke')
    for d, t in FALSKE:
        hass.services.async_register(d, t, falsk)

    @callback
    def spy(ev):
        if ev.event_type == 'wattlas_skygge':
            kald.append(('skygge', repr(sorted(ev.data.items()))))
        elif ev.data['domain'] != 'automation':
            kald.append((ev.data['domain'], ev.data['service'], repr(sorted(dict(ev.data['service_data']).items()))))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.bus.async_listen('wattlas_skygge', spy)
    rnd = random.Random(17)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    n = {k: 0 for k in AUT} | {'skygge': 0, 'intet': 0, 'helios fejlede': 0, 'stille død tilstand genoptaget': 0}
    for runde in range(2500):
        nu[0] += timedelta(seconds=rnd.randint(1, 4000))
        S = hass.states.async_set
        for e, x in (('input_boolean.emhass_opstart_klar', v('on', 'on', 'off')), ('switch.emhass_styring_aktiv', v('on', 'on', 'on', 'off')),
                     ('script.emhass_start', v('off', 'off', 'on')), ('script.emhass_genoptag', v('off', 'off', 'on')),
                     ('binary_sensor.wattlas_konfigureret', v('on', 'on', 'off')), ('input_boolean.emhass_har_overtaget', v('on', 'on', 'off')),
                     ('switch.wattlas_skygge', v('off', 'off', 'on')), ('binary_sensor.emhass_styrekanal_ok', v('on', 'on', 'off')),
                     (DR.SOLSALG, v('on', 'off', 'unavailable')), ('sensor.emhass_ui_salgspris', v('0.85', '1.250', '-0.12', '0', '0.0', 'unknown', 'x', '1e-3')),
                     ('binary_sensor.wattlas_solsalg_stoppet', v('off', 'off', 'on')), ('sensor.wattlas_aktiv_regel', v('ingen', 'ingen', 'solsalg_stop', 'lad')),
                     (TS_G, v('ingen', 'lad', 'brug', 'gem')),
                     (TS_TIL_G, v((nu[0] - timedelta(minutes=rnd.randint(-90, 90))).strftime('%Y-%m-%d %H:%M:%S'), 'unknown', '2030-01-01 00:00:00'))):
            if rnd.random() < .97 or e in (TS_G, TS_TIL_G):  # (de gamle hjælpere forsvinder ikke midt i vinduet – begge sider kalder så noget, der ikke findes)
                S(e, x)
            else:
                hass.states.async_remove(e)
        S('script.emhass_reguler', 'off'); S('script.emhass_test_helios', 'off')  # (facit kalder scriptene: Python bruger dem, mens de findes – kontrol.kald)
        S('sensor.wattlas_skygge', 'ok', {'ville': v({}, {DR.SOLSALG: 'on'}, {DR.SOLSALG: 'off'})})
        fejl[0] = rnd.random() < .2
        navn = rnd.choice(list(AUT))
        if navn == 'emhass_solsalg_efter_netto_salgspris' and rnd.random() < .3:  # (skygge: alt klar, men Wattlas har ikke overtaget)
            for e, x in (('switch.wattlas_skygge', 'on'), ('input_boolean.emhass_har_overtaget', 'off'), ('binary_sensor.wattlas_konfigureret', 'on'),
                         ('switch.emhass_styring_aktiv', 'on'), ('input_boolean.emhass_opstart_klar', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on')):
                S(e, x)
        res = {}
        for vej in ('yaml', 'python'):
            kald.clear()
            try:
                if vej == 'yaml':
                    await hass.services.async_call('automation', 'trigger', {'entity_id': aid[navn], 'skip_condition': False}, blocking=True)
                else:
                    await PY[navn](hass)
            except HomeAssistantError:
                pass
            await hass.async_block_till_done()
            res[vej] = list(kald)
        s_ = lambda e: getattr(hass.states.get(e), 'state', None)  # noqa: E731
        if (navn == 'emhass_automatisk_genoptagelse' and s_('switch.emhass_styring_aktiv') == 'on' and s_('script.emhass_genoptag') == 'off'
                and s_('input_boolean.emhass_opstart_klar') != 'off' and s_('input_boolean.emhass_har_overtaget') == 'off' and s_('switch.wattlas_skygge') == 'off'):
            # bevidst forskel (fund 22/36): styring til + opstart klar + "har overtaget" fra uden skygge (fx efter nødstop + vellykket Genindlæs,
            # eller flaget slukket udefra) styrede aldrig igen – nu genoptages der (gennem genoptag: netladning fra, data, start)
            assert res['yaml'] == [] and res['python'] == [('script', 'emhass_genoptag', '[]')], (runde, res)
            n['stille død tilstand genoptaget'] += 1
            continue
        assert res['yaml'] == res['python'], (runde, navn, res)
        k = res['yaml']
        n[navn] += bool(k); n['intet'] += not k; n['skygge'] += any(x[0] == 'skygge' for x in k)
        n['helios fejlede'] += fejl[0] and navn == 'emhass_genberegn' and any(x[1] == 'emhass_reguler' for x in k)
    # audit 6/12 fund 5: et udløb mere end 24 timer ude (sat direkte på entiteten) er også "udløbet": tilsidesættelsen stoppes med en linje i
    # logbogen; inden for 24 timer (25 rigtige natten til vintertid) røres den ikke
    S(TS_G, 'lad')
    for timer, stoppes in ((2, False), (24, False), (25.1, True), (24 * 30, True), (-1, True)):
        S(TS_TIL_G, (nu[0] + timedelta(hours=timer)).isoformat())  # (med tidszone: en tekst uden læses i maskinens tidszone – UTC på GitHub)
        assert DR._udloebet(DR.Laeser(hass)) is stoppes, (timer, stoppes)
    kald.clear(); await DR.udloeb(hass); await hass.async_block_till_done()
    assert [k[:2] for k in kald] == [('input_select', 'select_option'), ('logbook', 'log')] and 'ingen' in kald[0][2], kald
    S(TS_G, 'lad'); S(TS_TIL_G, (nu[0] + timedelta(days=30)).isoformat())
    kald.clear(); await DR.udloeb(hass); await hass.async_block_till_done()
    assert [k[:2] for k in kald] == [('input_select', 'select_option'), ('logbook', 'log')] and 'mere end 24 timer' in kald[1][2], kald
    dt_util.now = ur
    assert all(x > 10 for x in n.values()), n
    print(f'Driftens udløsere i Python = automationerne (2500 runder, {n}): OK')
    await hass.async_stop(force=True)


async def udloesere():
    tid = [t for a in AUT.values() for t in a['triggers'] if t['trigger'] == 'time_pattern']
    assert {(a['id'], t.get('minutes'), t.get('seconds')) for a in AUT.values() for t in a['triggers'] if t['trigger'] == 'time_pattern'} == {
        ('emhass_reguler_periodisk', None, '/30'), ('emhass_genberegn', '/5', '10'), ('emhass_automatisk_genoptagelse', '/1', '20'),
        ('emhass_solsalg_efter_netto_salgspris', None, '/30')}, tid
    assert next(t for t in AUT['emhass_solsalg_efter_netto_salgspris']['triggers'] if t['trigger'] == 'state')['entity_id'] == [DRIFT_GAMMEL.get(e, e) for e in DR.SOLSALG_KILDER]
    assert {a['id'] for a in AUT.values() for t in a['triggers'] if t.get('event') == 'start'} == {'emhass_automatisk_genoptagelse', 'wattlas_tilsidesaettelse_udloeb'}
    skab = next(t for t in AUT['wattlas_tilsidesaettelse_udloeb']['triggers'] if t['trigger'] == 'template')['value_template']
    assert TS_G in skab and TS_TIL_G in skab and 'now()' in skab  # (genberegnes hvert minut og ved skift i de to)
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)
    tider, skift = [], []
    gl_t, gl_s = DR.async_track_time_change, DR.async_track_state_change_event
    DR.async_track_time_change = lambda h, f, **k: (tider.append((f, k)), lambda: None)[1]
    DR.async_track_state_change_event = lambda h, e, f: (skift.append((f, tuple(e))), lambda: None)[1]
    kald = []

    async def langsom(call):
        kald.append(call.service); await asyncio.sleep(.3)
    for d, t in FALSKE:
        hass.services.async_register(d, t, langsom)
    for e, x in (('switch.emhass_styring_aktiv', 'on'), ('input_boolean.emhass_opstart_klar', 'off'), ('script.emhass_genoptag', 'off'), (TS_G, 'lad'),
                 (TS_TIL_G, '2001-01-01 00:00:00')):
        hass.states.async_set(e, x)
    DR.opret(hass)
    await hass.async_block_till_done()
    assert not kald, 'intet før HA er startet'
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED); hass.set_state(core.CoreState.running)
    await hass.async_block_till_done()
    assert sorted(kald) == ['emhass_genoptag', 'log', 'select_option'], ('ved start: genoptagelse og udløb (med logbogen)', kald)
    navne = {f: k for f, k in tider}
    assert sorted(map(str, navne.values())) == sorted(map(str, ({'second': [0, 30]}, {'minute': list(range(0, 60, 5)), 'second': 10}, {'second': 20},
                                                                  {'second': [0, 30]}, {'second': 0}))), navne
    assert sorted(e for _f, e in skift) == sorted((tuple(med_gamle(DR.SOLSALG_KILDER)), tuple(med_gamle((DR.TS, DR.TS_TIL))))), skift
    # kun ét løb ad gangen (mode: single): en udløsning, mens den kører, springes over
    g = next(f for f, k in tider if k == {'second': 20})
    kald.clear(); hass.states.async_set('input_boolean.emhass_opstart_klar', 'off')
    g(); g(); await asyncio.sleep(.05); g()
    await hass.async_block_till_done()
    assert kald == ['emhass_genoptag'], kald
    g(); await hass.async_block_till_done()
    assert kald == ['emhass_genoptag'] * 2, ('efter løbet kan den udløses igen', kald)
    # HA lukker: intet nyt løb (ingen nye skrivninger under nedlukningen – som automationerne)
    hass.set_state(core.CoreState.stopping)
    kald.clear(); g(); await hass.async_block_till_done()
    assert kald == [], ('intet nyt løb, mens HA lukker', kald)
    hass.set_state(core.CoreState.running)
    # audit 5/12 D3: en halvt opsat kerne (stubbens nødstop har givet inverteren tilbage): intet nyt løb imod nødstoppet
    import types
    hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=True)
    kald.clear(); g(); await hass.async_block_till_done()
    assert kald == [], ('intet løb imod nødstoppet', kald)
    del hass.data['wattlas_noedstop']
    DR.async_track_time_change, DR.async_track_state_change_event = gl_t, gl_s
    await hass.async_stop(force=True)
    print('Udløsere som automationernes (tider, entiteter, start) og ét løb ad gangen: OK')


async def main():
    await betingelser()
    await udloesere()


asyncio.run(main())
