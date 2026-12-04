# Elbil-lader: findes den af sig selv, hele opsætningen i Konfigurer, prøven med målt effekt, og planens anden last i EMHASS-kaldet.
# Kør: python tests/test_lader_flow.py   (kræver: pip install homeassistant)
import asyncio
from datetime import timedelta

from test_flow import REPO, ny_hass
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
import indstillinger  # noqa: E402


def lader(hass, platform, entiteter, navn='Min lader'):
    """En enhed i registreret med de entiteter, den rigtige integration laver."""
    from homeassistant.config_entries import ConfigEntry
    entry = ConfigEntry(domain=platform, title=platform, data={}, options={}, version=1, minor_version=1, source='user', unique_id=navn, discovery_keys={}, subentries_data=None)
    hass.config_entries._entries[entry.entry_id] = entry
    enhed = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(platform, navn)}, name=navn)
    for dom, noegle, tilstand, attr in entiteter:
        e = er.async_get(hass).async_get_or_create(dom, platform, f'{navn}_{noegle}', suggested_object_id=f'{navn}_{noegle}', device_id=enhed.id, config_entry=entry)
        hass.states.async_set(e.entity_id, tilstand, attr)
    return enhed.id


W, A = {'unit_of_measurement': 'W', 'device_class': 'power'}, {'unit_of_measurement': 'A', 'min': 6, 'max': 16, 'step': 1}


async def main():
    hass, cfg = await ny_hass('')
    import custom_components.wattlas.lader_find as F
    import custom_components.wattlas.lader as M
    S = hass.states.async_set
    v2c = lader(hass, 'v2c', [('sensor', 'charge_power', '0', W), ('sensor', 'house_power', '500', W), ('number', 'intensity', '16', A), ('number', 'min_current', '6', A),
                              ('switch', 'paused', 'on', {}), ('switch', 'locked', 'off', {}), ('binary_sensor', 'connected', 'on', {'device_class': 'plug'})], 'v2c')
    goe = lader(hass, 'goecharger_api2', [('sensor', 'nrg_11', '0', {**W, 'x': 1}), ('sensor', 'charging_power', '0', W), ('number', 'amp', '16', A), ('select', 'frc', '0', {'options': ['0', '1', '2']}),
                                          ('sensor', 'car_status', '2', {})], 'goe')
    zap = lader(hass, 'zaptec', [('sensor', 'total_charge_power', '0', W), ('sensor', 'charger_operation_mode', 'connected_requesting', {}), ('number', 'available_current', '20', A),
                                 ('number', 'charger_max_current', '16', A), ('number', 'charger_min_current', '6', A), ('switch', 'charger_operation_mode', 'off', {}),
                                 ('switch', 'permanent_cable_lock', 'off', {})], 'zap')
    eas = lader(hass, 'easee', [('sensor', 'power', '0', {**W, 'unit_of_measurement': 'kW'}), ('sensor', 'easee_status', 'awaiting_start', {}), ('switch', 'smart_charging', 'off', {})], 'eas')
    ocp = lader(hass, 'ocpp', [('sensor', 'power_active_import', '0', W), ('sensor', 'power_offered', '0', W), ('sensor', 'transaction_id', '0', {}), ('sensor', 'status_connector', 'Preparing', {}),
                               ('switch', 'charge_control', 'off', {}), ('number', 'maximum_current', '16', A)], 'ocp')
    tes = lader(hass, 'wallbox', [('sensor', 'charging_power', '0', W)], 'kunlaes')  # kan ikke styres
    d = {k: v for k, (_, v) in F.fundne(hass).items()}
    assert set(d) == {v2c, goe, zap, eas, ocp} and tes not in d, d
    assert d[v2c]['effekt'] == 'sensor.v2c_charge_power' and d[v2c]['strom'] == 'number.v2c_intensity' and d[v2c]['til_fra'] == 'switch.v2c_paused' and d[v2c]['omvendt'], d[v2c]
    assert d[v2c]['status'] == 'binary_sensor.v2c_connected'
    assert d[goe]['til_fra'] == 'select.goe_frc' and (d[goe]['til_valg'], d[goe]['fra_valg']) == ('2', '1') and d[goe]['strom'] == 'number.goe_amp' and not d[goe].get('omvendt')
    assert d[zap]['strom'] == 'number.zap_charger_max_current' and d[zap]['til_fra'] == 'switch.zap_charger_operation_mode' and d[zap]['langsom'] and d[zap]['status'] == 'sensor.zap_charger_operation_mode', d[zap]
    assert d[eas]['slags'] == 'easee' and d[eas]['enhed'] == eas and not d[eas].get('til_fra'), d[eas]
    assert d[ocp]['slags'] == 'ocpp' and d[ocp]['devid'] == 'ocp' and d[ocp]['transaktion'] == 'sensor.ocp_transaction_id' and not d[ocp].get('strom') and d[ocp]['effekt'] == 'sensor.ocp_power_active_import', d[ocp]
    assert F.kan(hass, d[eas]) == (True, True) and F.kan(hass, {'slags': 'entiteter', 'til_fra': 'switch.x'}) == (True, False) and F.kan(hass, {'slags': 'entiteter', 'start': 'button.x'}) == (False, False)
    S('number.kun6', 6, {'unit_of_measurement': 'A', 'min': 6, 'max': 16}); S('number.kun0', 6, {'unit_of_measurement': 'A', 'min': 0, 'max': 16})
    assert F.kan(hass, {'slags': 'entiteter', 'strom': 'number.kun6'}) == (False, True) and F.kan(hass, {'slags': 'entiteter', 'strom': 'number.kun0'}) == (True, True), 'et strøm-tal stopper kun, hvis det kan sættes til 0'
    fup = lader(hass, 'alfen_wallbox', [('sensor', 'power_phase_l1', '0', W), ('sensor', 'power_offered', '0', W), ('number', 'min_current', '6', A), ('number', 'circuit_fuse_current', '6', A),
                                        ('switch', 'charge_lock', 'on', {}), ('switch', 'smart_charging_schedule', 'on', {}), ('button', 'restart', 'x', {}), ('sensor', 'wifi_status', 'connected', {})], 'fup')
    assert fup not in F.fundne(hass) and {'effekt', 'strom', 'til_fra', 'start', 'stop', 'status'}.isdisjoint(F.fra_enhed(hass, fup)), F.fra_enhed(hass, fup)
    print('Ladere findes og rollerne gættes (V2C, go-e, Zaptec, Easee, OCPP): OK')

    # --- prøven: en lader, der adlyder – og fire, der ikke gør ---
    await indstillinger.opret(hass)  # Wattlas' indstillinger og driftsflag (fase 8: også "ladet" og "venter på plads") er integrationens egne entiteter
    await hass.async_block_till_done()
    fys = {}

    def verden():
        w = fys['a'] * (230 if fys.get('f1') else 690) if fys['til'] else 0  # f1: bilen lader kun på én fase
        S('sensor.v2c_charge_power', w, W)
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', fys['hus'] + w / 3); S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
        S('sensor.emhass_m_grid_out_total_power', 3 * fys['hus'] + w)
        # husets forbrug: med laderen, når den sidder bag målingen (ude: før CT'en). Et husbatteri, der dækker bilen, ændrer ikke forbruget
        S('sensor.emhass_m_load_w_totalpower', 3 * fys['hus'] + fys.get('anden', 0) + (0 if fys.get('ude') else w))

    async def tj(call):
        if call.domain == 'number':
            if fys['lyd_a']:
                fys['a'] = call.data['value']
            if fys.get('kun_tal'):  # en lader uden kontakt: lader, når tallet er over 0
                fys['til'] = call.data['value'] > 0
            S('number.v2c_intensity', call.data['value'], A)
        else:
            til = call.service == 'turn_off'  # pause-kontakt
            if til and fys['lyd_start'] or not til and fys['lyd_stop']:
                fys['til'] = til
        verden()
    for dom, t in (('number', 'set_value'), ('homeassistant', 'turn_on'), ('homeassistant', 'turn_off')):
        hass.services.async_register(dom, t, indstillinger.omslut(hass, tj))
    S('number.wattlas_fase_graense_a', 23); S('number.wattlas_sikring_a', 25); S('number.wattlas_import_graense_w', 30000)
    S('binary_sensor.emhass_ui_data_frisk', 'on')

    async def sov(_s):
        verden()
        await asyncio.sleep(0)

    async def proev(**k):
        fys.update({'a': 16, 'til': False, 'lyd_a': True, 'lyd_start': True, 'lyd_stop': True, 'hus': 300, 'f1': False, 'ude': False, 'anden': 0, **k}); S('number.v2c_intensity', 16, A)
        S('binary_sensor.v2c_connected', 'on', {'device_class': 'plug'}); verden()
        return await F.proev(hass, {**d[v2c], 'faser': 3}, sov)
    assert await proev() == {'start': True, 'strom': True, 'stop': True, 'inde': True} and not fys['til'], fys
    assert fys['a'] == 16, ('prøven giver brugerens strøm tilbage', fys)
    assert await proev(f1=True) == {'start': True, 'strom': True, 'stop': True, 'inde': True}, 'enfaset bil på trefaset lader: målingen passer på én fase'
    # Fable-review 3/12 fund 1: laderen før CT'en – husets forbrug følger den ikke, så dens strøm må aldrig regnes med i pladsen
    assert await proev(ude=True) == {'start': True, 'strom': True, 'stop': True, 'inde': False} and not fys['til'], 'uden for målingen'
    ægte_sov = sov

    async def sov(_s):  # en anden last (fx varmepumpen) tænder samtidig med laderen og bliver ved: forbruget falder ikke ved stop
        fys['anden'] = 4140 if fys['til'] else fys['anden']
        await ægte_sov(_s)
    assert (await proev(ude=True))['inde'] is False, 'kun stigningen ved start: ikke bevist'

    async def sov(_s):  # … og omvendt: en anden last kører før prøven og slukker, når laderen stopper – kun faldet passer
        fys['startet'] = fys.get('startet') or fys['til']
        fys['anden'] = 0 if fys['startet'] and not fys['til'] else 4140
        await ægte_sov(_s)
    assert (await proev(ude=True, startet=False, anden=4140))['inde'] is False, 'kun faldet ved stop: ikke bevist'

    async def sov(_s):  # kendt grænse: en last, der tænder og slukker præcis med laderen, ligner laderen – driften trækker så beviset tilbage
        fys['anden'] = 4140 if fys['til'] else 0
        await ægte_sov(_s)
    assert (await proev(ude=True))['inde'] is True, 'en last, der følger laderen på begge kanter, kan ikke skilles fra den'
    sov = ægte_sov
    # 6: kun en lader, der stoppes med en kontakt eller knap, får strømmen tilbage efter prøven – OCPP og Easee bliver på 0 A
    assert not F.kun_strom({'slags': 'entiteter', 'til_fra': 'switch.x', 'strom': 'number.x'}) and F.kun_strom({'slags': 'entiteter', 'strom': 'number.x'})
    assert F.kun_strom({'slags': 'ocpp', 'til_fra': 'switch.charge_control'}) and F.kun_strom({'slags': 'easee'})
    assert await proev(lyd_a=False) == {'start': True, 'strom': False, 'stop': True, 'inde': True} and not fys['til']
    # audit 3/12 B3: et strøm-tal uden kontakt stoppes med 0 A og bliver der – prøven siger det og husker brugerens strøm fra før (16 A)
    fys.update({'a': 16, 'til': False, 'lyd_a': True, 'lyd_start': True, 'lyd_stop': True, 'hus': 300, 'f1': False, 'ude': False, 'anden': 0, 'kun_tal': True})
    S('number.v2c_intensity', 16, A); verden()
    kun_tal = {k: x for k, x in d[v2c].items() if k not in ('til_fra', 'omvendt')}
    r = await F.proev(hass, {**kun_tal, 'faser': 3}, sov)
    assert r == {'start': True, 'strom': True, 'stop': True, 'inde': True, 'nul_a': True, 'egen': 16} and fys['a'] == 0, (r, fys)
    fys['kun_tal'] = False
    assert (await proev(lyd_stop=False))['stop'] is False
    assert await proev(lyd_start=False) == {'start': False, 'strom': False, 'stop': False, 'inde': False}
    assert await proev(hus=3400) == {'fejl': 'plads'} and (await proev(hus=2500))['stop'] and await proev(til=True) == {'fejl': 'lader_allerede'}
    S('binary_sensor.emhass_ui_data_frisk', 'off')
    assert await proev() == {'fejl': 'maalinger'}
    S('binary_sensor.emhass_ui_data_frisk', 'on')
    ægte_w, F.Styring._effekt = F.Styring._effekt, (lambda self: None if fys['til'] else 0.0)
    r = await proev()
    assert r['fejl'] == 'effekt_ingen' and not r['stop'] and not fys['til'], ('lader, men melder ingen effekt: stoppes igen', r)
    F.Styring._effekt = ægte_w
    S('binary_sensor.emhass_ui_data_frisk', 'on')
    fys.update(til=False, hus=300); verden(); S('binary_sensor.v2c_connected', 'off')
    assert await F.proev(hass, {**d[v2c], 'faser': 3}, sov) == {'fejl': 'frakoblet'}
    S('binary_sensor.v2c_connected', 'on', {'device_class': 'plug'}); fys.update(til=False, hus=2500); verden()
    assert await F.proev(hass, {**{k: x for k, x in d[v2c].items() if k != 'strom'}, 'faser': 3}, sov) == {'fejl': 'plads'}, 'kan kun tændes: der skal være plads til det hele'
    print('Prøven (adlyder, strøm, stop, start, plads, målinger, frakoblet): OK')

    # --- opsætningen ---
    from homeassistant.config_entries import ConfigEntry
    from custom_components.wattlas.config_flow import WattlasOptionsFlow
    entry = ConfigEntry(domain='wattlas', title='Wattlas', data={'kanal': 'deye', 'prefix': 'min_inverter'}, options={}, version=1, minor_version=1, source='user', unique_id='w',
                        discovery_keys={}, subentries_data=None)
    hass.config_entries._entries[entry.entry_id] = entry

    def flow():
        o = WattlasOptionsFlow(); o.hass, o.handler, o.flow_id, o.context = hass, entry.entry_id, 'x', {}
        return o
    o = flow(); r = await o.async_step_lader()
    assert r['step_id'] == 'lader' and [x['value'] for x in r['data_schema'].schema['lader'].config['options']][-2:] == ['anden', 'ingen'], r
    r = await o.async_step_lader({'lader': v2c})
    assert r['step_id'] == 'lader_ok' and r['description_placeholders'] == {'effekt': '✓', 'status': '✓', 'til': '✓', 'strom': '✓'}, r
    r = await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False})
    assert r['step_id'] == 'lader_proev'
    # bilen: ét felt – stikket og rækkevidden findes på bilens enhed
    bil = lader(hass, 'bilmaerke', [('sensor', 'battery_level', '61', {'unit_of_measurement': '%', 'device_class': 'battery'}), ('sensor', 'range', '240', {'unit_of_measurement': 'km'}),
                                    ('sensor', 'odometer', '24000', {'unit_of_measurement': 'km'}), ('binary_sensor', 'charging', 'off', {}), ('binary_sensor', 'plugged_in', 'on', {'device_class': 'plug'})], 'bil')
    assert F.bil_fra(hass, 'sensor.bil_battery_level') == {'bil_soc': 'sensor.bil_battery_level', 'bil_stik': 'binary_sensor.bil_plugged_in', 'bil_km': 'sensor.bil_range'}, F.bil_fra(hass, 'sensor.bil_battery_level')
    assert F.bil_fra(hass, 'sensor.ukendt') == {'bil_soc': 'sensor.ukendt'}
    r = await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False, 'bil_soc': 'sensor.bil_battery_level'})
    assert r['errors'] == {'bil_kwh': 'bil_kwh'}, r
    r = await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False, 'bil_soc': 'sensor.bil_battery_level', 'bil_kwh': 60})
    assert r['step_id'] == 'lader_proev' and o._lader['bil_kwh'] == 60 and o._lader['bil_stik'] == 'binary_sensor.bil_plugged_in'
    r = await o.async_step_lader_proev({'proev': False})
    assert entry.data['lader']['bil_km'] == 'sensor.bil_range' and hass.states.get('number.wattlas_lader_maal').state == '80.0'
    o = flow(); await o.async_step_lader({'lader': v2c})
    await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False})
    assert 'bil_soc' not in o._lader, 'ryddet igen'
    ægte = F.proev
    for svar, gemt in (({'start': True, 'strom': True, 'stop': True, 'inde': True}, True), ({'start': True, 'strom': False, 'stop': True, 'inde': True}, 'kun til/fra'),
                       ({'start': True, 'strom': True, 'stop': False, 'inde': True}, False), ({'fejl': 'plads'}, False),
                       ({'start': True, 'strom': True, 'stop': True, 'inde': False}, False)):  # fund 1: ses ikke i husets måling
        async def falsk(*_):
            await asyncio.sleep(.03)
            return svar
        F.proev = falsk
        hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'lader'})
        o = flow(); await o.async_step_lader({'lader': v2c}); await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False})
        r = await o.async_step_lader_proev({'proev': True})
        assert r['type'] == 'progress', r
        await asyncio.sleep(.05)
        r = await o.async_step_lader_koer()
        assert r['type'] == 'progress_done', r
        r = await o.async_step_lader_resultat()
        if gemt:
            r = await o.async_step_lader_resultat({})
        assert r['type'] == ('create_entry' if gemt else 'abort'), (svar, r)
        k = entry.data.get('lader')
        # kun tænd/sluk: pladsen kræves til det, laderens eget tal står på (16 A), ikke kun til brugerens Højeste strøm (15 A)
        assert (k is None) if not gemt else (k['proevet'] and k['inde'] is True and k['maks_a'] == (16 if gemt == 'kun til/fra' else 15) and (k.get('strom') is None) == (gemt == 'kun til/fra')), (svar, k)
        if svar.get('inde') is False:
            assert 'ses ikke i husets måling' in r['description_placeholders']['svar'], r
        assert (M.NOEGLE in hass.data) == bool(gemt)
    # audit 4/12 C2: en ny prøve af den gemte lader, der kører og afvises, tager beviset fra den gemte – før styringen startes igen;
    # en prøve, der aldrig kørte (fx for lidt plads), rører den ikke
    for svar, inde in (({'start': True, 'strom': True, 'stop': True, 'inde': False}, False), ({'fejl': 'plads'}, True)):
        F.proev = lambda *_a, svar=svar: asyncio.sleep(.03, svar)
        o = flow(); await o.async_step_lader({'lader': v2c}); await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False})
        hass.config_entries.async_update_entry(entry, data={**entry.data, 'lader': {**o._lader, 'proevet': True, 'inde': True}})
        await o.async_step_lader_proev({'proev': True}); await asyncio.sleep(.05); await o.async_step_lader_koer()
        k = entry.data['lader']
        assert k['inde'] is inde and k['proevet'] is inde, (svar, k)
        assert hass.data[M.NOEGLE].d['inde'] is inde, 'styringen startet med den rettede opsætning'
    # audit 3/12 B3: teksten – står laderen på 0 A efter prøven, siges det (og brugerens strøm fra før), ikke "Intet er ændret"; en afvist prøve
    # gives aldrig fri af sig selv, en godkendt og gemt overtages, så "Slip laderen" giver den fri
    for svar, ventet in (({'start': True, 'strom': True, 'stop': True, 'inde': False, 'nul_a': True, 'egen': 16}, 'stoppet på 0 A efter prøven (før prøven: 16 A)'),
                         ({'start': True, 'strom': True, 'stop': True, 'inde': False}, 'Intet er ændret'), ({'fejl': 'plads'}, 'Intet er ændret'),
                         ({'start': True, 'strom': True, 'stop': True, 'inde': True, 'nul_a': True, 'egen': 16}, None)):
        async def falsk(*_):
            await asyncio.sleep(.03)
            return svar
        F.proev = falsk
        hass.data.pop(M.PROEVE, None)
        hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'lader'})
        o = flow(); await o.async_step_lader({'lader': v2c}); await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False})
        await o.async_step_lader_proev({'proev': True}); await asyncio.sleep(.05); await o.async_step_lader_koer()
        r = await o.async_step_lader_resultat()
        if ventet:
            assert r['type'] == 'abort' and ventet in r['description_placeholders']['efter'], (svar, r)
            assert not (hass.data.get(M.PROEVE) or {}).get('efterladt'), 'afvist: aldrig givet fri af sig selv'
            assert (M.PROEVE in hass.data) == bool(svar.get('nul_a')) and not (M.NOEGLE in hass.data and hass.data[M.NOEGLE].sendt is not None), 'afvist: ikke givet fri'
        else:
            assert 'stoppet på 0 A' in r['description_placeholders']['raad'] and 'Slip laderen' in r['description_placeholders']['raad'], r
            r = await o.async_step_lader_resultat({})
            s = hass.data[M.NOEGLE]
            assert r['type'] == 'create_entry' and s.sendt == 0 and s.lader.egen == 16 and M.PROEVE not in hass.data, ('godkendt: overtaget', s.sendt, s.lader.egen)
    hass.data.pop(M.PROEVE, None)
    # fund 12: kun en start-knap + et strøm-tal, der kan sættes til 0 – strømmen bekræftes ikke: uden tallet kan laderen ikke stoppes, så den gemmes ikke
    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'lader'})
    S('button.kun_start', 'unknown')
    o = flow(); o._lader = {'slags': 'entiteter', 'effekt': 'sensor.v2c_charge_power', 'start': 'button.kun_start', 'strom': 'number.kun0', 'faser': 3, 'maks_a': 16}
    o._svar = {'start': True, 'strom': False, 'stop': True, 'inde': True}
    r = await o.async_step_lader_resultat({})
    assert r['type'] == 'abort' and 'lader' not in entry.data, ('kun start-knap uden tal: afvist', r, entry.data.get('lader'))
    F.proev = ægte
    o = flow(); await o.async_step_lader({'lader': v2c}); await o.async_step_lader_ok({'faser': '1', 'maks_a': 10, 'ret': False}); r = await o.async_step_lader_proev({'proev': False})
    assert r['type'] == 'create_entry' and entry.data['lader']['proevet'] is False and entry.data['lader']['faser'] == 1 and 'inde' not in entry.data['lader']
    assert hass.states.get('number.wattlas_lader_maks_a').state == '10.0' and hass.states.get('text.wattlas_elbil_entitet').state == 'sensor.v2c_charge_power'
    assert hass.states.get('select.wattlas_lader_tilstand').state == 'fra', 'styres ikke, før brugeren vælger det'
    # ikke på listen: selv vælge, og fejlene
    o = flow(); r = await o.async_step_lader({'lader': 'anden'})
    assert r['step_id'] == 'lader_enhed' and list(r['data_schema'].schema) == ['enhed'], 'enheden vælges i sit eget trin'
    assert r['data_schema'].schema['enhed'].config['entity'] == [{'domain': ['sensor'], 'device_class': ['power']}], 'kun enheder, der måler effekt'
    r = await o.async_step_lader_enhed({})
    assert r['step_id'] == 'lader_roller'
    r = await o.async_step_lader_roller({'effekt': 'sensor.v2c_charge_power'})
    assert r['errors'] == {'base': 'lader_ingen_styring'}, r
    r = await o.async_step_lader_roller({'effekt': 'sensor.v2c_charge_power', 'strom': 'number.kun6'})
    assert r['errors'] == {'base': 'lader_ingen_styring'}, ('kan ikke stoppes', r)
    r = await o.async_step_lader_roller({'effekt': 'sensor.emhass_ui_fase_1', 'til_fra': 'switch.v2c_paused'})
    assert r['errors'] == {'effekt': 'elbil_sensor'}
    S('select.underlig', 'x', {'options': ['x', 'y']})
    r = await o.async_step_lader_roller({'effekt': 'sensor.v2c_charge_power', 'til_fra': 'select.underlig'})
    assert r['errors'] == {'til_fra': 'lader_valg'}
    r = await o.async_step_lader_roller({'effekt': 'sensor.v2c_charge_power', 'til_fra': 'select.goe_frc'})
    assert r['step_id'] == 'lader_ok' and o._lader['til_valg'] == '2' and r['description_placeholders']['strom'] == '–'
    o = flow(); o._lader = {**d[ocp], 'til_fra': 'switch.ocp_charge_control'}
    r = await o.async_step_lader_roller({'effekt': 'sensor.ocp_power_active_import'})
    assert r['step_id'] == 'lader_ok' and o._lader.get('til_fra') == 'switch.ocp_charge_control' and o._lader['devid'] == 'ocp', ('OCPP: Ret beholder start-kontakten', o._lader)
    r = await flow().async_step_lader({'lader': 'ingen'})
    assert r['type'] == 'create_entry' and 'lader' not in entry.data and M.NOEGLE not in hass.data
    # elbil-trinnet: med en valgt lader er målingen laderens, og der er intet at vælge (kontakten ligger på fanen Elbil)
    o = flow(); await o.async_step_lader({'lader': v2c}); await o.async_step_lader_ok({'faser': '3', 'maks_a': 15, 'ret': False}); await o.async_step_lader_proev({'proev': False})
    r = await flow().async_step_elbil()
    assert r['type'] == 'abort' and r['reason'] == 'lader_styret', r
    assert hass.states.get('text.wattlas_elbil_entitet').state == 'sensor.v2c_charge_power'
    print('Opsætningen (på listen, ikke på listen, prøve, uden prøve, fjern): OK')

    # --- planens anden last ---
    y = load_yaml(str(REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml'))  # (Python = den, test_bestilling)

    def find(o, key):
        if isinstance(o, dict):
            if key in o:
                return o[key]
            o = list(o.values())
        for v in o if isinstance(o, list) else []:
            if (r := find(v, key)) is not None:
                return r
        return None
    skabelon = find(y, 'fb_ekstra')

    def last(hus=(1500, 2500), net=11000, interval=48):
        return Template(skabelon, hass).async_render({'hh': None, 'hus': {'ok': True, 'liste': list(hus)}, 'prognose': {'intervaller': interval}, 'beregning_basis': {'maximum_power_from_grid': net}}, parse_result=True)
    S('switch.wattlas_forbruger1_aktiv', 'off'); S('time.wattlas_forbruger1_faerdig', '06:00:00')
    assert last() == {}
    om = (dt_util.now() + timedelta(hours=8)).strftime('%H:%M')
    ev = {'tilsluttet': True, 'rest_kwh': 20, 'p_maks_w': 11040, 'klar': om}
    S('sensor.wattlas_lader', 'venter', ev)
    assert last() == {}, 'kun i tilstanden klar'
    S('select.wattlas_lader_tilstand', 'klar')
    x = last()
    assert x['number_of_deferrable_loads'] == 1 and x['nominal_power_of_deferrable_loads'] == [8500], x  # 11 kW loft − husets højeste 2,5 kW
    assert x['operating_hours_of_each_deferrable_load'] == [2.5] and 15 <= x['end_timesteps_of_each_deferrable_load'][0] <= 16 and x['custom_deferrable_forecast_id'][0]['entity_id'] == 'sensor.wattlas_lader_plan', x
    S('sensor.wattlas_lader', 'venter', {**ev, 'rest_kwh': 200})
    assert last()['operating_hours_of_each_deferrable_load'][0] <= 8, 'klippet til vinduet, så planen kan løses'
    for k in ({'tilsluttet': False}, {'rest_kwh': 0}, {'p_maks_w': 0}):
        S('sensor.wattlas_lader', 'venter', {**ev, **k})
        assert last() == {}, k
    S('sensor.wattlas_lader', 'venter', ev)
    assert last(net=3000) == {}, 'ingen plads under importloftet: bilen udelades'
    S('switch.wattlas_forbruger1_aktiv', 'on'); S('number.wattlas_forbruger1_effekt', 2000); S('number.wattlas_forbruger1_timer', 2); S('number.wattlas_forbruger1_koert', 0)
    x = last()
    assert x['number_of_deferrable_loads'] == 2 and x['nominal_power_of_deferrable_loads'] == [2000, 8500] and [c['entity_id'] for c in x['custom_deferrable_forecast_id']] == ['sensor.p_deferrable0', 'sensor.wattlas_lader_plan']
    assert all(len(v) == 2 for v in x.values() if isinstance(v, list)), x
    S('select.wattlas_lader_tilstand', 'fra')
    x = last()
    assert x['number_of_deferrable_loads'] == 1 and x['nominal_power_of_deferrable_loads'] == [2000], 'forbrugeren alene er som før'
    print('Planens laster (ingen, bil, begge, klippet, uden plads): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
