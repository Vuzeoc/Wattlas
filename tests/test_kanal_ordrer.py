# Fable-review 3/12: kanalernes ordrer (kanalstyring.py) i en rigtig (minimal) Home Assistant med Wattlas' mellemled og drift.solsalg.
#  fund 18: fejler solsalgets skrivning, viser kontakten salg igen, så kernen prøver igen (Huawei, Sofar) – men en grænse, der allerede står
#           på 0 (kun knappen fejlede), huskes ikke som din
#  fund 19: Huaweis Charge from grid slås kun fra, når Wattlas har tændt den (i skygge / styringen fra er den din)
#  fund 20: stopper kernen netladningen, mens en ordre venter (kontakten tændes, ordren sendes), sendes ordren ikke – eller stoppes bagefter
# Kør: python tests/test_kanal_ordrer.py
import asyncio, logging, types
from datetime import timedelta
from tvillingtest import ny_hass
from custom_components.wattlas import drift as DR, indstilling, kanalstyring as KS
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import EntityPlatform

NET, SOC, LADE = 'switch.min_luna_charge_from_grid', 'sensor.min_luna_state_of_capacity', 'number.min_luna_maximum_charging_power'
FLAG, SALG = 'switch.wattlas_huawei_tvangsladning', 'switch.wattlas_huawei_salg_stoppet'
KS.Huawei.enhed = lambda self, e: 'batteri'  # (enhedens id: device_id())


async def opsaet(kanal):
    hass = await ny_hass()
    data = {'kanal': kanal}
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=data)]
    indstilling.kanal_mappe = lambda h: kanal
    plat = {}
    for dm in ('switch', 'number'):
        plat[dm] = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain=dm, platform_name='wattlas', platform=None,
                                  scan_interval=timedelta(seconds=30), entity_namespace=None)
        await plat[dm].async_add_entities(KS.lav(hass, dm))
    kald, fejl, imens, inv = [], set(), {}, {'lader': False}

    async def tjeneste(call):
        e = call.data.get('entity_id'); e = e[0] if isinstance(e, list) else e
        if e in plat.get(call.domain, types.SimpleNamespace(entities={})).entities:  # Wattlas' mellemled: deres egen handling
            ent = plat[call.domain].entities[e]
            await (ent.async_turn_on() if call.service == 'turn_on' else ent.async_turn_off())
            return
        if e.startswith(('switch.wattlas_', 'number.wattlas_')):  # hukommelsen: som integrationens indstillinger
            hass.states.async_set(e, {'turn_on': 'on', 'turn_off': 'off'}.get(call.service) or str(float(call.data['value'])))
            return
        kald.append((call.service, e, call.data.get('value')))
        if (call.service, e) in imens:
            await imens.pop((call.service, e))()
        if (call.service, e) in fejl:
            raise HomeAssistantError('inverteren svarer ikke')
        if call.service in ('turn_on', 'turn_off'):
            hass.states.async_set(e, 'on' if call.service == 'turn_on' else 'off')
        elif call.service == 'set_value':
            hass.states.async_set(e, str(float(call.data['value'])))

    async def huawei(call):
        kald.append((call.service, None, call.data.get('power')))
        if call.service in imens:
            await imens.pop(call.service)()
        if call.service in fejl:
            raise HomeAssistantError('Huawei Solar svarer ikke')
        inv['lader'] = {'forcible_charge': True, 'stop_forcible_charge': False}.get(call.service, inv['lader'])
    for dm, tj in (('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value'), ('button', 'press')):
        hass.services.async_register(dm, tj, tjeneste)
    for tj in ('forcible_charge', 'stop_forcible_charge', 'set_maximum_feed_grid_power'):
        hass.services.async_register('huawei_solar', tj, huawei)

    async def log(call):
        pass
    hass.services.async_register('system_log', 'write', log)
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', 'on'),
                 ('switch.emhass_opstart_klar', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'),
                 ('switch.wattlas_skygge', 'off'), ('sensor.emhass_ui_salgspris', '-0.12'), ('number.wattlas_maks_eksport_w', '5000')):
        hass.states.async_set(e, v)
    await hass.async_block_till_done()
    return hass, kald, fejl, imens, inv


async def solsalg(hass):
    """Kernens solsalg (drift.solsalg, hvert 30. s og ved hvert skift) – som drift.opret: en fejl logges, næste udløsning prøver igen."""
    try:
        await DR.solsalg(hass)
    except HomeAssistantError:
        pass
    await hass.async_block_till_done()


async def huawei_solsalg():
    hass, kald, fejl, imens, inv = await opsaet('huawei')
    S = hass.states.async_set
    S('sensor.min_huawei_input_power', '1200'); S(SALG, 'off'); await hass.async_block_till_done()
    assert hass.states.get('switch.wattlas_solsalg').state == 'on'
    fejl.add('set_maximum_feed_grid_power')
    # (drift.opret's rigtige udløsere – kun skiftene, ikke uret: at kontakten viser salg igen, må ikke give en løkke af forsøg)
    ur, DR.async_track_time_change = DR.async_track_time_change, lambda *a, **k: (lambda: None)
    try:
        afmeld = DR.opret(hass)
    finally:
        DR.async_track_time_change = ur
    await hass.async_block_till_done()
    S('sensor.emhass_ui_salgspris', '-0.13'); await hass.async_block_till_done()
    afmeld()
    assert kald == [('set_maximum_feed_grid_power', None, 0)] and hass.states.get(SALG).state == 'off', ('ét forsøg pr. udløsning', kald)
    assert hass.states.get('switch.wattlas_solsalg').state == 'on', 'fejlet: kontakten viser salg – kernen prøver igen'
    fejl.clear(); await solsalg(hass)
    assert kald == [('set_maximum_feed_grid_power', None, 0)] * 2 and hass.states.get(SALG).state == 'on', kald
    kald.clear(); await solsalg(hass)
    assert kald == [], ('stoppet: intet mere', kald)
    await hass.async_stop(force=True)
    print('Fund 18 (Huawei): fejlet salgsloft prøves igen næste gang: OK')


async def sofar_solsalg():
    E, VALG, KNAP = 'number.min_sofar_feedin_maximum_power', 'select.min_sofar_feedin_limitation_mode', 'button.min_sofar_feedin_update'
    EGEN, STOP = 'number.wattlas_sofar_egen_eksportgraense', 'switch.wattlas_sofar_salg_stoppet'
    for hvad in ('tallet', 'knappen'):
        hass, kald, fejl, imens, inv = await opsaet('sofar')
        S = hass.states.async_set
        S(E, '4000.0', {'min': 0, 'max': 20000}); S(VALG, 'Enabled'); S(KNAP, 'unknown'); S(STOP, 'off'); S(EGEN, '0.0')
        await hass.async_block_till_done()
        fejl.add(('set_value', E) if hvad == 'tallet' else ('press', KNAP))
        await solsalg(hass)
        if hvad == 'tallet':  # intet skrevet: kontakten viser salg, og næste forsøg husker stadig din grænse
            assert hass.states.get(STOP).state == 'off' and hass.states.get('switch.wattlas_solsalg').state == 'on', kald
            fejl.clear(); await solsalg(hass)
            assert hass.states.get(STOP).state == 'on' and kald[-2:] == [('set_value', E, 0), ('press', KNAP, None)], kald
        else:  # tallet står på 0 (kun knappen fejlede): flaget står – ellers huskedes 0 som din grænse
            assert hass.states.get(STOP).state == 'on' and hass.states.get(E).state == '0.0', kald
            fejl.clear(); await solsalg(hass)
        assert hass.states.get(EGEN).state == '4000.0', (hvad, 'din grænse huskes', hass.states.get(EGEN).state)
        await hass.async_stop(force=True)
    print('Fund 18 (Sofar): fejlet eksportgrænse prøves igen; står den allerede på 0, huskes 0 ikke som din: OK')


async def huawei_netladning():
    hass, kald, fejl, imens, inv = await opsaet('huawei')
    S = hass.states.async_set

    def grund(styring='on', flag='off', net='on'):
        S('switch.emhass_styring_aktiv', styring); S(FLAG, flag); S(NET, net); S(SOC, '50'); S(LADE, '5000', {'max': 5000})
        S('switch.wattlas_huawei_netladning', 'on'); S('number.wattlas_huawei_netladestroem', '40')
        for i in range(1, 7):
            S(f'switch.wattlas_huawei_p{i}', 'on'); S(f'number.wattlas_huawei_p{i}_soc', '80')
        kald.clear(); inv['lader'] = False
    k = lambda: KS.kanal(hass)  # noqa: E731
    # fund 19: i skygge / med styringen fra (kernen beder ikke om netladning) – dit Charge from grid (Wattlas' flag fra) røres ikke
    for styring in ('off', 'on'):
        grund(styring=styring)
        S('switch.wattlas_huawei_netladning', 'off')
        await k().netladning(); await hass.async_block_till_done()
        assert kald == [] and hass.states.get(NET).state == 'on', (styring, kald)
    # ... heller ikke, når kernen slår netladningen fra uden at Wattlas har ladet
    grund()
    await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_netladning'}, blocking=True)
    assert hass.states.get(NET).state == 'on' and ('turn_off', NET, None) not in kald, kald
    # Wattlas lader: flaget sættes FØR kontakten tændes (dør integrationen imellem, ved nødstoppet, at kontakten er Wattlas')
    grund(net='off')
    async def tjek_flag():
        assert hass.states.get(FLAG).state == 'on', 'flaget før kontakten'
    imens[('turn_on', NET)] = tjek_flag
    await k().netladning()
    assert kald == [('turn_on', NET, None), ('forcible_charge', None, 2000)] and inv['lader'] and not imens, kald
    # ... og kernens stop slår så også kontakten fra (Wattlas tændte den)
    await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_netladning'}, blocking=True)
    assert not inv['lader'] and hass.states.get(NET).state == 'off' and hass.states.get(FLAG).state == 'off', kald
    # ... fejler Charge from grid ved kernens stop: stoppet går igennem (ingen fejl til kernen), flaget står, og styringens næste kørsel slår den fra
    grund(net='off')
    await k().netladning()
    fejl.add(('turn_off', NET))
    await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_netladning'}, blocking=True)
    assert not inv['lader'] and hass.states.get(NET).state == 'on' and hass.states.get(FLAG).state == 'on', kald
    fejl.clear(); await k().netladning()
    assert hass.states.get(NET).state == 'off' and hass.states.get(FLAG).state == 'off', kald
    # ... også fra styringens egen kørsel (5. min), når kernen ikke beder om mere
    grund(flag='on'); S('switch.wattlas_huawei_netladning', 'off')
    await k().netladning()
    assert kald == [('stop_forcible_charge', None, None), ('turn_off', NET, None)] and hass.states.get(FLAG).state == 'off', kald
    # ... en ukendt hukommelse (fx lige efter en opdatering) regnes som Wattlas' – fejl giver mindre strøm
    grund(flag='unknown'); S('switch.wattlas_huawei_netladning', 'off')
    await k().netladning()
    assert ('turn_off', NET, None) in kald, kald
    print("Fund 19: Charge from grid slås kun fra, når Wattlas har tændt den: OK")

    # fund 20: kernen stopper netladningen, mens kontakten tændes (stop_nu venter ikke på køen) – ordren må ikke sendes bagefter
    async def kernen_stopper():
        await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_netladning'}, blocking=True)
    grund(net='off')
    imens[('turn_on', NET)] = kernen_stopper
    await k().netladning(); await hass.async_block_till_done()
    assert ('forcible_charge', None, 2000) not in kald and not inv['lader'], ('stoppet før ordren: ingen ordre', kald)
    assert hass.states.get(NET).state == 'off' and hass.states.get(FLAG).state == 'off', kald
    # ... og mens ordren er på vej: der stoppes efter den, og kontakten slås fra
    grund(net='off')
    imens['forcible_charge'] = kernen_stopper
    await k().netladning(); await hass.async_block_till_done()
    i = kald.index(('forcible_charge', None, 2000))
    assert ('stop_forcible_charge', None, None) in kald[i + 1:] and not inv['lader'], ('stoppet under ordren: stop efter den', kald)
    assert hass.states.get(NET).state == 'off' and hass.states.get(FLAG).state == 'off', kald
    await hass.async_stop(force=True)
    print('Fund 20: et stop under en ventende ordre gentjekkes – ingen ladning bagefter: OK')


async def main():
    await huawei_solsalg()
    await sofar_solsalg()
    await huawei_netladning()


asyncio.run(main())
