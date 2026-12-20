# Omskrivningen fase 1: Wattlas' indstillinger er integrationens egne entiteter (number/switch/text/time) i stedet for input_*-hjælpere i YAML.
# Prøver: standardværdier som input_*, flytning af værdien fra den gamle hjælper (levende eller gemt fra sidste kørsel), egen gemt værdi vinder,
# de gamle registreringer ryddes kun, når hjælperen er væk, og fjernelse/tilføjelse uden genstart. Kør: python tests/test_indstillinger.py
import asyncio, logging, sys, tempfile, types
from datetime import timedelta
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import restore_state
from homeassistant.util import dt as dt_util

import indstillinger  # noqa: E402
from custom_components.wattlas import indstilling as I  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


FEJL = []  # fejl i loggen (fx en entitet oprettet to gange)
logging.getLogger('homeassistant').addHandler(type('H', (logging.Handler,), {'emit': lambda s, r: FEJL.append(r.getMessage()) if r.levelno >= logging.ERROR else None})())


async def ny_hass(gemt=(), levende=(), cfg=None):
    hass = core.HomeAssistant(cfg or tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    data = restore_state.async_get(hass)
    t0 = dt_util.utcnow()
    for e, v, *alder in gemt:  # som gemt ved sidste nedlukning (alder: sekunder siden værdien sidst blev ændret)
        sidst = t0 - timedelta(seconds=alder[0] if alder else 0)
        data.last_states_by_entity_id[e] = restore_state.StoredState(core.State(e, v, last_changed=sidst, last_updated=sidst), None, t0)
    for e, v, *attr in levende:
        hass.states.async_set(e, v, attr[0] if attr else {})
    await indstillinger.opret(hass)
    return hass


def st(hass, e):
    return hass.states.get(e).state


async def main():
    assert {h.domaene for h in HJAELPERE} == {'number', 'switch', 'text', 'time', 'select', 'datetime', 'date'} and len({h.entity_id for h in HJAELPERE}) == len(HJAELPERE)

    # 1) ny installation: som input_* uden startværdi
    hass = await ny_hass()
    assert all(hass.states.get(h.entity_id) for h in HJAELPERE), 'alle indstillinger findes'
    assert (st(hass, 'number.wattlas_forbruger1_effekt'), st(hass, 'number.wattlas_forbruger1_faser'), st(hass, 'switch.wattlas_forbruger1_aktiv'),
            st(hass, 'text.wattlas_forbruger1_navn'), st(hass, 'time.wattlas_forbruger1_faerdig')) == ('0.0', '1.0', 'off', 'unknown', '00:00:00'), [st(hass, h.entity_id) for h in HJAELPERE[:7]]
    assert (st(hass, 'switch.wattlas_lader_afgang'), st(hass, 'switch.wattlas_lader_weekend'), st(hass, 'time.wattlas_lader_klar_weekend')) == ('on', 'off', '09:00:00'), 'afgangstid: til som før; weekendtid: fra, og kl. 09 som forslag'
    a = hass.states.get('number.wattlas_forbruger1_effekt').attributes
    assert (a['min'], a['max'], a['step'], a['mode'], a['unit_of_measurement']) == (0, 22000, 100, 'box', 'W'), a
    assert hass.states.get('text.wattlas_forbruger1_entitet').attributes['max'] == 80
    reg = er.async_get(hass)
    assert reg.async_get('number.wattlas_forbruger1_effekt').platform == 'wattlas' and reg.async_get('number.wattlas_forbruger1_effekt').unique_id == 'wattlas_forbruger1_effekt'
    await hass.async_stop(force=True)
    assert st(hass, 'select.wattlas_lader_tilstand') == 'fra' and hass.states.get('select.wattlas_lader_tilstand').attributes['options'] == ['fra', 'stop', 'lad_nu', 'klar', 'sol']
    assert st(hass, 'switch.wattlas_ugeforslag') == 'on', '1.1.11: til fra start'
    assert st(hass, 'switch.emhass_ui_push') == 'on' and st(hass, 'switch.emhass_fuld_opladning') == 'off', 'startværdi (initial) som input_boolean'
    from custom_components.wattlas import kerne as W  # platformen time.py må ikke skygge for standardbibliotekets time i pakken (én genstart ved opdatering)
    assert isinstance(W._ro(), float), W._ro
    fra = hass.states.get('datetime.wattlas_ferie_fra')
    assert dt_util.parse_datetime(fra.state) == dt_util.start_of_local_day() and fra.attributes['timestamp'] == dt_util.start_of_local_day().timestamp(), fra
    assert st(hass, 'date.solcelle_start_dato') == dt_util.now().date().isoformat(), 'som input_datetime: i dag, når intet er gemt'
    # fund 23–25/27: reserve og slut-SOC starter på 15 % som i 0.8.0 (ikke mindsteværdien 5), og den bogførte besparelse på 0 kr. (ikke −1.000.000)
    assert (st(hass, 'number.wattlas_reserve'), st(hass, 'number.wattlas_slut_soc'), st(hass, 'number.solcelle_sparet_bogfoert')) == ('15.0', '15.0', '0.0'),         (st(hass, 'number.wattlas_reserve'), st(hass, 'number.wattlas_slut_soc'), st(hass, 'number.solcelle_sparet_bogfoert'))
    print('Ny installation (som input_*): OK')

    # 2) opdatering fra 0.9.x med én genstart: de gamle hjælpere findes ikke mere, men deres værdier er gemt fra sidste kørsel
    hass = await ny_hass(gemt=[('input_number.wattlas_forbruger1_effekt', '2500'), ('input_boolean.wattlas_forbruger1_aktiv', 'on'),
                               ('input_text.wattlas_forbruger1_entitet', 'switch.vand'), ('input_datetime.wattlas_forbruger1_faerdig', '06:30:00'),
                               ('input_number.wattlas_forbruger1_timer', '99'),          # uden for grænsen: mindsteværdien, som input_number
                               ('input_text.wattlas_forbruger1_navn', 'x' * 41),        # for lang: ingen værdi, som input_text
                               ('input_number.wattlas_forbruger2_effekt', 'unknown'), ('input_number.wattlas_forbruger3_effekt', '1500'),
                               ('text.wattlas_forbruger3_navn', 'unknown'), ('input_text.wattlas_forbruger3_navn', 'Pool'),  # egen "unknown" tæller ikke
                               ('input_select.wattlas_lader_tilstand', 'klar'), ('input_boolean.emhass_ui_push', 'off'),   # initial vinder over den gemte
                               ('input_boolean.emhass_fuld_opladning', 'on'), ('input_datetime.wattlas_lader_klar', '07:30:00'),
                               ('input_datetime.wattlas_ferie_fra', '2030-12-20 08:00:00'), ('input_datetime.solcelle_start_dato', '2025-07-09'),
                               ('input_number.wattlas_reserve', '5'), ('input_number.wattlas_slut_soc', '20'),          # 0.9.0: reserven kunne sættes ned til 5
                               ('input_number.solcelle_sparet_bogfoert', '-250.5')],
                         levende=[('input_number.wattlas_forbruger3_effekt', 'unavailable', {'restored': True})])  # død registrering: den gemte værdi gælder
    assert st(hass, 'number.wattlas_forbruger3_effekt') == '1500.0' and st(hass, 'text.wattlas_forbruger3_navn') == 'Pool'
    assert (st(hass, 'select.wattlas_lader_tilstand'), st(hass, 'switch.emhass_ui_push'), st(hass, 'switch.emhass_fuld_opladning'),
            st(hass, 'time.wattlas_lader_klar')) == ('klar', 'on', 'on', '07:30:00')
    fra = hass.states.get('datetime.wattlas_ferie_fra')  # input_datetime gemte lokal tid uden zone; datetime-entiteten viser UTC + timestamp
    ventet = dt_util.parse_datetime('2030-12-20 08:00:00').replace(tzinfo=dt_util.get_default_time_zone())
    assert dt_util.parse_datetime(fra.state) == ventet and fra.attributes['timestamp'] == ventet.timestamp(), fra
    assert st(hass, 'date.solcelle_start_dato') == '2025-07-09'
    assert (st(hass, 'number.wattlas_reserve'), st(hass, 'number.wattlas_slut_soc'), st(hass, 'number.solcelle_sparet_bogfoert')) == ('5.0', '20.0', '-250.5'),         'en opdatering beholder de gemte tal (standarden gælder kun en ny installation)'
    assert (st(hass, 'number.wattlas_forbruger1_effekt'), st(hass, 'switch.wattlas_forbruger1_aktiv'), st(hass, 'text.wattlas_forbruger1_entitet'),
            st(hass, 'time.wattlas_forbruger1_faerdig')) == ('2500.0', 'on', 'switch.vand', '06:30:00')
    assert (st(hass, 'number.wattlas_forbruger1_timer'), st(hass, 'text.wattlas_forbruger1_navn'), st(hass, 'number.wattlas_forbruger2_effekt')) == ('0.0', 'unknown', '0.0')
    await hass.async_stop(force=True)
    print('Opdatering med én genstart (værdierne fra sidste kørsel): OK')

    # 3) to genstarter: de gamle pakker kører stadig – den levende gamle hjælper giver værdien, og eid() peger på den, til den er væk
    hass = await ny_hass(levende=[('input_number.wattlas_forbruger1_effekt', '1800'), ('input_boolean.wattlas_forbruger2_aktiv', 'on')],
                         gemt=[('input_number.wattlas_forbruger1_effekt', '500'), ('input_select.wattlas_lader_tilstand', 'ugyldig')])
    assert st(hass, 'select.wattlas_lader_tilstand') == 'fra', 'et ukendt valg giver det første, som input_select'
    assert st(hass, 'number.wattlas_forbruger1_effekt') == '1800.0' and st(hass, 'switch.wattlas_forbruger2_aktiv') == 'on'
    assert I.eid(hass, 'switch.wattlas_forbruger2_aktiv') == 'input_boolean.wattlas_forbruger2_aktiv', 'den gamle styrer, til genstarten'
    assert I.eid(hass, 'switch.wattlas_forbruger3_aktiv') == 'switch.wattlas_forbruger3_aktiv'
    hass.states.async_set('input_boolean.wattlas_forbruger2_aktiv', 'unavailable', {'restored': True})
    assert I.eid(hass, 'switch.wattlas_forbruger2_aktiv') == 'switch.wattlas_forbruger2_aktiv', 'en gendannet (død) registrering tæller ikke'
    await hass.async_stop(force=True)
    print('Opdatering med to genstarter (de gamle pakker kører endnu): OK')

    # 4) Wattlas' egen gemte værdi vinder over den gamle hjælpers (efter første genstart med den nye version)
    hass = await ny_hass(gemt=[('number.wattlas_forbruger1_effekt', '3000'), ('input_number.wattlas_forbruger1_effekt', '2500'),
                               ('switch.wattlas_forbruger1_aktiv', 'off'), ('input_boolean.wattlas_forbruger1_aktiv', 'on')])
    assert st(hass, 'number.wattlas_forbruger1_effekt') == '3000.0' and st(hass, 'switch.wattlas_forbruger1_aktiv') == 'off'
    await hass.async_stop(force=True)
    # … også fra 0.10.0 (egne gemte tal): reserve 5, slut-SOC 15 og en bogført besparelse på 0 eller under 0 bliver stående
    for b in ('0', '-1000000', '1234.56'):
        hass = await ny_hass(gemt=[('number.wattlas_reserve', '5'), ('number.wattlas_slut_soc', '15'), ('number.solcelle_sparet_bogfoert', b)])
        assert (st(hass, 'number.wattlas_reserve'), st(hass, 'number.wattlas_slut_soc'), st(hass, 'number.solcelle_sparet_bogfoert')) == ('5.0', '15.0', str(float(b))), b
        await hass.async_stop(force=True)
    # … men tilbage til 0.9.x og op igen: den gamle hjælper er rettet senere end Wattlas' egen – den nyeste vinder
    hass = await ny_hass(gemt=[('number.wattlas_forbruger1_effekt', '3000', 3600), ('input_number.wattlas_forbruger1_effekt', '2500', 60)])
    assert st(hass, 'number.wattlas_forbruger1_effekt') == '2500.0', 'den nyeste værdi vinder'
    # tjenesterne virker som på input_*
    for dom, svc, e, data, ventet in (('number', 'set_value', 'number.wattlas_forbruger1_timer', {'value': 2.5}, '2.5'),
                                      ('switch', 'toggle', 'switch.wattlas_forbruger1_aktiv', {}, 'on'),
                                      ('text', 'set_value', 'text.wattlas_forbruger1_navn', {'value': 'Pool'}, 'Pool'),
                                      ('time', 'set_value', 'time.wattlas_forbruger1_faerdig', {'time': '05:45:00'}, '05:45:00')):
        await hass.services.async_call(dom, svc, {'entity_id': e, **data}, blocking=True)
        assert st(hass, e) == ventet, (e, st(hass, e))
    try:
        await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_forbruger1_faser', 'value': 5}, blocking=True)
    except ServiceValidationError:
        pass
    else:
        raise AssertionError('uden for grænsen skal afvises')

    # 5) de gamle registreringer: fjernes kun, når hjælperen ikke lever
    reg = er.async_get(hass)
    reg.async_get_or_create('input_number', 'input_number', 'wattlas_forbruger1_effekt', suggested_object_id='wattlas_forbruger1_effekt')
    reg.async_get_or_create('input_boolean', 'input_boolean', 'wattlas_forbruger1_aktiv', suggested_object_id='wattlas_forbruger1_aktiv')
    hass.states.async_set('input_boolean.wattlas_forbruger1_aktiv', 'on')  # lever (gamle pakker): røres ikke
    assert I.ryd_gamle(hass) == ['input_number.wattlas_forbruger1_effekt']
    assert reg.async_get('input_number.wattlas_forbruger1_effekt') is None and reg.async_get('input_boolean.wattlas_forbruger1_aktiv') is not None
    print('Egen værdi vinder, tjenester, oprydning af de gamle registreringer: OK')

    # 6) fjernelse: indstillingerne og deres registreringer forsvinder; tilføjet igen uden genstart: tilbage med de sidste værdier
    I.fjern(hass)
    await hass.async_block_till_done()
    assert not any(hass.states.get(h.entity_id) for h in HJAELPERE) and not any(reg.async_get(h.entity_id) for h in HJAELPERE)
    I.genopret(hass)
    await hass.async_block_till_done()
    assert st(hass, 'number.wattlas_forbruger1_timer') == '2.5' and st(hass, 'text.wattlas_forbruger1_navn') == 'Pool'
    I.genopret(hass)  # kun én gang
    await hass.async_block_till_done()
    await indstillinger.opret(hass)  # opret igen (fx når en platform sætter integrationen op): intet dobbelt
    assert len([e for e in hass.states.async_entity_ids('number') if e.startswith('number.wattlas_forbruger')]) == 15  # (3 × effekt, timer, faser + fase 8: venter på plads, kørt)
    assert not FEJL, FEJL
    await hass.async_stop(force=True)
    print('Fjernelse og tilføjelse uden genstart: OK')

    # 7) audit 3/12 B2: Wattlas' eget lager. HA glemmer en gendannet tilstand 7 dage efter, at entiteten sidst fandtes (Wattlas deaktiveret
    # eller kunne ikke starte) – her: core.restore_state slettet før næste start. Grænser, tekster og valg kommer så fra lageret
    import os
    cfg = tempfile.mkdtemp()
    fil = os.path.join(cfg, '.storage', 'wattlas_indstillinger_vaerdier')
    glem = lambda: os.path.exists(p := os.path.join(cfg, '.storage', 'core.restore_state')) and os.remove(p)  # noqa: E731
    hass = await ny_hass(cfg=cfg)
    for dom, svc, e, data in (('number', 'set_value', 'number.wattlas_fase_graense_a', {'value': 21}), ('text', 'set_value', 'text.wattlas_forbruger1_navn', {'value': 'Pool'}),
                              ('switch', 'turn_on', 'switch.wattlas_forbruger1_aktiv', {}), ('number', 'set_value', 'number.solcelle_sparet_bogfoert', {'value': 1234.56}),
                              ('number', 'set_value', 'number.emhass_plan_batteri_w', {'value': 3000})):  # (planens tal: gemmes ikke – skifter ved hver plan)
        await hass.services.async_call(dom, svc, {'entity_id': e, **data}, blocking=True)
    await hass.async_stop()
    glem()
    hass = await ny_hass(cfg=cfg)
    assert (st(hass, 'number.wattlas_fase_graense_a'), st(hass, 'text.wattlas_forbruger1_navn'), st(hass, 'switch.wattlas_forbruger1_aktiv'),
            st(hass, 'number.solcelle_sparet_bogfoert'), st(hass, 'number.emhass_plan_batteri_w')) == ('21.0', 'Pool', 'on', '1234.56', '-50000.0'),         [st(hass, e) for e in ('number.wattlas_fase_graense_a', 'text.wattlas_forbruger1_navn', 'switch.wattlas_forbruger1_aktiv', 'number.solcelle_sparet_bogfoert', 'number.emhass_plan_batteri_w')]
    await hass.async_stop()
    # den nyeste værdi vinder stadig: lageret (ændret før) mod den gamle hjælper (rettet bagefter, tilbage på 0.9.x) – og mod en ældre gendannet tilstand
    glem()
    hass = await ny_hass(cfg=cfg, gemt=[('input_number.wattlas_fase_graense_a', '18', 0), ('text.wattlas_forbruger1_navn', 'Gammel', 30 * 86400)])
    assert (st(hass, 'number.wattlas_fase_graense_a'), st(hass, 'text.wattlas_forbruger1_navn')) == ('18.0', 'Pool'),         (st(hass, 'number.wattlas_fase_graense_a'), st(hass, 'text.wattlas_forbruger1_navn'))
    assert st(hass, 'switch.wattlas_ugeforslag') == 'on', 'opdatering fra en version uden den'
    await hass.async_block_till_done()
    # 1.1.11: slået fra bliver den fra ved næste start (ikke `initial`) – og til igen bliver til
    for tj, v in (('turn_off', 'off'), ('turn_on', 'on')):
        await hass.services.async_call('switch', tj, {'entity_id': 'switch.wattlas_ugeforslag'}, blocking=True)
        await hass.async_stop(); hass = await ny_hass(cfg=cfg)
        assert st(hass, 'switch.wattlas_ugeforslag') == v, (tj, st(hass, 'switch.wattlas_ugeforslag'))
    await hass.async_block_till_done()
    # fjernelse: lageret ryddes – en ny installation får standarderne, ikke de gamle grænser
    I.fjern(hass)
    assert not hass.data[I.LAGER][1], 'lageret tømt ved fjernelse'
    await hass.async_block_till_done()
    assert not os.path.exists(fil), 'lageret slettet ved fjernelse'
    await hass.async_stop()
    glem()
    assert not os.path.exists(fil), 'heller ikke skrevet igen ved nedlukningen'
    hass = await ny_hass(cfg=cfg)
    assert (st(hass, 'number.wattlas_fase_graense_a'), st(hass, 'text.wattlas_forbruger1_navn'), st(hass, 'number.solcelle_sparet_bogfoert')) == ('0.0', 'unknown', '0.0'),         (st(hass, 'number.wattlas_fase_graense_a'), st(hass, 'text.wattlas_forbruger1_navn'))
    await hass.async_stop()
    assert not FEJL, FEJL
    print("Eget lager (efter HA's 7 dage), nyeste vinder, ryddet ved fjernelse: OK")

    # 8) audit 6/12 fund 6: lageret skrives senest LAGER_S efter den første ændring, der ikke er gemt – også mens en tæller skifter oftere end
    # det (laderens "ladet", forbrugerens "kørt" hvert 30. s). Før udskød hver ændring skrivningen: en ændret grænse eller et slukket flag blev
    # ikke gemt i timevis. Og stadig samlede skrivninger: ikke én pr. ændring
    import json, time
    cfg = tempfile.mkdtemp()
    fil = os.path.join(cfg, '.storage', 'wattlas_indstillinger_vaerdier')
    gl_s, I.LAGER_S = I.LAGER_S, 1.5
    hass = await ny_hass(cfg=cfg)
    await asyncio.sleep(2.0)  # (opstartens egne værdier er skrevet)
    await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_fase_graense_a', 'value': 19}, blocking=True)
    skrevet, t0 = set(), time.monotonic()
    for i in range(1, 41):  # ca. 6 s = 4 × LAGER_S, en ændring hvert 0,15 s (tiderne måles: testen må ikke afhænge af, hvor travl maskinen er)
        await asyncio.sleep(0.15)
        await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_forbruger1_koert', 'value': i / 100}, blocking=True)
        if os.path.exists(fil):
            skrevet.add(os.stat(fil).st_mtime_ns)
            if time.monotonic() - t0 > 2 * I.LAGER_S:  # (efter to frister står grænsen i filen)
                assert json.load(open(fil, encoding='utf-8'))['data']['number.wattlas_fase_graense_a'][0] == '19.0', i
    forloeb = time.monotonic() - t0
    assert os.path.exists(fil) and len(skrevet) >= 2, ('lageret skal skrives, selv om en tæller skifter oftere end LAGER_S', len(skrevet))
    assert len(skrevet) <= forloeb / I.LAGER_S + 2, ('samlede skrivninger: ca. én pr. LAGER_S, ikke én pr. ændring', len(skrevet), forloeb)
    I.LAGER_S = gl_s
    await hass.async_stop()
    assert not FEJL, FEJL
    print('Eget lager: skrives senest LAGER_S efter en ændring, også mens en tæller skifter: OK')

    # 9) audit 7/12 fund 6: dagsloggen (400 dages "sparet" og rekorderne), reglerne og regnskabets puljer kan ikke regnes igen – de kommer også
    # fra lageret efter HA's 7 dage. Regnskabet (hvert 30. s) sætter højst en skrivning i gang hvert 15. min
    from homeassistant.helpers.entity_platform import async_get_platforms
    cfg = tempfile.mkdtemp()
    hass = await ny_hass(cfg=cfg)
    ent = lambda e: next(p.entities[e] for p in async_get_platforms(hass, 'wattlas') if e in p.entities)  # noqa: E731
    R = [{'aktiv': True, 'type': 'gem', 'dage': 'alle', 'fra': '16:00', 'til': '21:00', 'navn': 'Aften'}]
    hass.bus.async_fire('wattlas_regler_gem', {'regler': R})
    for e, v, a in (('sensor.energi_dagslog', '2030-01-01', {'dage': [{'d': '2030-01-01', 'sparet': 12.5}], 'rekorder': {'sparet': {'v': 12.5, 'd': '2030-01-01'}}}),
                    ('sensor.emhass_besparelse_regnskab', '2030-01-01T12:00:00+01:00', {'regnskab': {'grid_kwh': 3.5, 'grid_cost': 4.2}})):
        x = ent(e); x._attr_native_value, x._attr_extra_state_attributes = v, a; x.async_write_ha_state()
    await hass.async_block_till_done()
    t = dict(hass.data[I.SENSOR_T])
    x = ent('sensor.emhass_besparelse_regnskab'); x._attr_extra_state_attributes = {'regnskab': {'grid_kwh': 3.6, 'grid_cost': 4.3}}; x.async_write_ha_state()
    assert hass.data[I.SENSOR_T] == t and hass.data[I.LAGER][1]['sensor.emhass_besparelse_regnskab']['egenskaber']['regnskab']['grid_kwh'] == 3.6, \
        'regnskabet: det nyeste i hukommelsen, men ingen ny skrivning før 15 min'
    assert set(t) == {'sensor.energi_dagslog', 'sensor.wattlas_regler', 'sensor.emhass_besparelse_regnskab'}, t
    await hass.async_stop()
    glem()
    hass = await ny_hass(cfg=cfg)
    s = lambda e: hass.states.get(e)  # noqa: E731
    assert s('sensor.wattlas_regler').attributes.get('regler') == R, s('sensor.wattlas_regler')
    assert s('sensor.energi_dagslog').state == '2030-01-01' and s('sensor.energi_dagslog').attributes['dage'][0]['sparet'] == 12.5, s('sensor.energi_dagslog')
    assert s('sensor.energi_dagslog').attributes['rekorder']['sparet']['v'] == 12.5
    assert s('sensor.emhass_besparelse_regnskab').attributes['regnskab']['grid_kwh'] == 3.6, s('sensor.emhass_besparelse_regnskab')
    I.fjern(hass)  # fjernelse: også de gemte sensorer ryddes
    assert not hass.data[I.LAGER][1]
    await hass.async_stop(force=True)
    assert not FEJL, FEJL
    print("Eget lager: dagsloggen, reglerne og regnskabet efter HA's 7 dage (audit 7/12 fund 6): OK")

    # 10) 1.1.5: én importgrænse – "maks. køb fra elnettet" (number.wattlas_max_net_kw, kW) lægges sammen med planens importgrænse
    # (number.wattlas_maks_netimport_w) ved første start: den laveste (sikker retning), 0 kW = ingen ekstra grænse; én gang; registreringen ryddes
    assert 'number.wattlas_max_net_kw' not in {h.entity_id for h in HJAELPERE}
    N = 'number.wattlas_max_net_kw'
    tilfaelde = [([(N, '11', 10)], '11000.0'), ([(N, '0')], '17000.0'), ([(N, '20')], '17000.0'), ([], '17000.0'), ([(N, 'unknown')], '17000.0'),
                 ([('input_number.wattlas_max_net_kw', '9', 99), (N, '12', 5)], '12000.0'),  # den nyeste
                 ([('input_number.wattlas_max_net_kw', '9', 5), (N, '12', 99)], '9000.0'),
                 ([(N, '0.5')], '1000.0')]  # (aldrig under 1000 W, som planen selv bruger)
    for gl, ventet in tilfaelde:
        hass = await ny_hass(gemt=[('number.wattlas_maks_netimport_w', '17000'), *gl])
        assert st(hass, 'number.wattlas_maks_netimport_w') == ventet and hass.states.get('number.wattlas_max_net_kw') is None, (gl, st(hass, 'number.wattlas_maks_netimport_w'))
        lager = hass.data[I.LAGER][1]
        assert lager.get(I.FLETTET_MAERKE) is True and 'number.wattlas_max_net_kw' not in lager, gl
        assert I.flet_importgraense(hass, 17000.0) == 17000.0, 'kun én gang: en senere hævet grænse sænkes ikke igen'
        await hass.async_stop(force=True)
    # Wattlas' eget lager (også efter HA's 7 dage) – og uden lageret: intet
    hass = await ny_hass(gemt=[('number.wattlas_maks_netimport_w', '17000')])
    lager = hass.data[I.LAGER][1]
    lager.pop(I.FLETTET_MAERKE); lager['number.wattlas_max_net_kw'] = ['8', dt_util.utcnow().isoformat()]
    assert I.flet_importgraense(hass, 17000.0) == 8000.0 and 'number.wattlas_max_net_kw' not in lager and lager[I.FLETTET_MAERKE]
    lager.pop(I.FLETTET_MAERKE); lager['number.wattlas_max_net_kw'] = ['0.5', dt_util.utcnow().isoformat()]
    assert I.flet_importgraense(hass, 800.0) == 800.0, 'gulvet på 1000 W hæver aldrig en lavere grænse'
    gemt_lager = hass.data.pop(I.LAGER)
    assert I.flet_importgraense(hass, 17000.0) == 17000.0
    hass.data[I.LAGER] = gemt_lager
    # registreringerne (integrationens og 0.9.x' input_number) ryddes, når de ikke lever
    reg = er.async_get(hass)
    reg.async_get_or_create('number', 'wattlas', 'wattlas_max_net_kw', suggested_object_id='wattlas_max_net_kw')
    reg.async_get_or_create('input_number', 'input_number', 'wattlas_max_net_kw', suggested_object_id='wattlas_max_net_kw')
    assert sorted(I.ryd_gamle(hass)) == ['input_number.wattlas_max_net_kw', 'number.wattlas_max_net_kw'], 'ryddet'
    assert I.ryd_gamle(hass) == [], 'kun én gang'
    await hass.async_stop(force=True)
    assert not FEJL, FEJL
    print('1.1.5 én importgrænse: den laveste af de to, 0 = ingen ekstra grænse, én gang, registreringerne ryddet: OK')


asyncio.run(main())
