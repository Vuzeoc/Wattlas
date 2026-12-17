# 1.1.9 (HACS-review): Growatt GEN4 via solax_modbus (VPP).
# 1) Din egen "VPP Allow AC charging" (Disabled) sættes tilbage, når Wattlas slipper – også i nødstoppets plan. Står den på Enabled, rører
#    Wattlas den ikke; kan den ikke læses, lader Wattlas ikke fra nettet.
# 2) solax_modbus 2026.12.01 gav VPP-entiteterne nye nøgler: efter en opdatering hedder de nye fx ..._2, og de gamle står gendannede. Kanalen
#    finder de nye i samme forbindelse som batteriets SOC – og bruger de gamle, så længe de lever.
# Kør: python tests/test_growatt_119.py
import asyncio

from falsk_growatt import GW_P, koer, ny, program
from custom_components.wattlas import kanalstyring as KS, maalekilde as MK
from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er

AC = f'select.{GW_P}_vpp_allow_ac_charging'
FLAG = 'switch.wattlas_growatt_ac_sat'


async def ac_tilbage():
    hass, V = await ny('growatt')
    st = lambda e: hass.states.get(e).state  # noqa: E731
    program(V, soc=80, power=17000, net=True)
    V.S('number.wattlas_growatt_netladestroem', 48.0)

    async def lad(til):
        V.S('switch.wattlas_growatt_netladning', 'on' if til else 'off')
        V.S('switch.emhass_styring_aktiv', 'on' if til else 'off')
        V.S('switch.emhass_har_overtaget', 'on' if til else 'off')
        await hass.async_block_till_done()
        for _ in range(3):
            await koer(hass, V)
    # din egen Disabled: Wattlas husker den, slår den til for at lade – og sætter den tilbage, når styringen slås fra
    await lad(True)
    assert V.reg['vpp_allow_ac_charging'] == 'Enabled' and V.reg['vpp_power'] > 0 and st(FLAG) == 'on', (V.reg, st(FLAG))
    plan = KS.kanal(hass).slip()
    assert ['select', 'select_option', {'entity_id': AC, 'option': 'Disabled'}] in [k[:3] for k in plan[0]] and f"is_state('{AC}', 'Disabled')" in plan[1], plan
    V.f['afvis'] = ('vpp_allow_ac_charging',)  # (inverteren tager ikke imod: flaget bliver – der prøves igen)
    await lad(False)
    assert V.reg['vpp_allow_ac_charging'] == 'Enabled' and st(FLAG) == 'on', (V.reg, st(FLAG))
    V.f['afvis'] = ()
    for _ in range(2):
        await koer(hass, V)
    assert V.reg['vpp_allow_ac_charging'] == 'Disabled' and st(FLAG) == 'off', (V.reg, st(FLAG), V.log[-6:])
    assert not any(k[1] == 'select_option' and k[2]['entity_id'] == AC for k in KS.kanal(hass).slip()[0]), 'intet flag: intet at sætte tilbage'
    # din egen Enabled: aldrig rørt, intet flag
    V.reg['vpp_allow_ac_charging'] = 'Enabled'; V.vis()
    await lad(True); await lad(False)
    assert V.reg['vpp_allow_ac_charging'] == 'Enabled' and st(FLAG) == 'off', (V.reg, st(FLAG))
    # kan ikke læses: ingen netladning (og intet husket)
    V.reg['vpp_allow_ac_charging'] = 'Disabled'; V.vis()
    V.S(AC, 'unavailable'); await hass.async_block_till_done(); V.log.clear()
    V.S('switch.wattlas_growatt_netladning', 'on'); V.S('switch.emhass_styring_aktiv', 'on'); V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    for _ in range(2):
        hass.data['wattlas_kanalstyring']['wattlas_growatt_styring'](); await hass.async_block_till_done()
    assert not any(n in ('vpp_allow_ac_charging', 'vpp_ac_charge_max_power_2') or (n == 'vpp_power' and float(x) > 0) for s, n, x in V.log if s != 'w') \
        and st(FLAG) == 'off', (V.log, st(FLAG), st(AC), V.reg)
    await hass.async_stop(force=True)
    print('Growatt: din egen VPP Allow AC charging tilbage (styring fra og nødstoppets plan), Enabled urørt, ulæselig = ingen netladning: OK')


async def nye_navne():
    hass, V = await ny('growatt')
    ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='solax_modbus', title='Growatt', data={}, options={}, source='user',
                                    unique_id='gw', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(ce)
    andet = config_entries.ConfigEntry(version=1, minor_version=1, domain='solax_modbus', title='Anden', data={}, options={}, source='user',
                                       unique_id='andet', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(andet)
    reg = er.async_get(hass)
    soc = hass.states.get(f'sensor.{GW_P}_battery_soc')  # (registreret under sit eget navn – som solax_modbus' egen sensor)
    hass.states.async_remove(soc.entity_id)
    assert reg.async_get_or_create('sensor', 'solax_modbus', 'Growatt_battery_soc', config_entry=ce, suggested_object_id=f'{GW_P}_battery_soc').entity_id == soc.entity_id
    hass.states.async_set(soc.entity_id, soc.state, soc.attributes)
    gl = list(MK.GROWATT_VPP)
    erst = lambda: MK.erstatninger(hass)  # noqa: E731
    # 2026.11.04: de gamle navne lever – de bruges
    assert all(MK.navn(erst(), e.replace('min_growatt', 'min_growatt')) == e.replace('min_growatt', GW_P) for e in gl), erst()
    # opdateret til 2026.12.01: de nye fik _2 (en anden forbindelses ens nøgle og en deaktiveret tæller ikke), de gamle er gendannede
    for e, ny_n in MK.GROWATT_VPP.items():
        dom = e.split('.')[0]
        reg.async_get_or_create(dom, 'solax_modbus', f'Anden_{ny_n}', config_entry=andet, suggested_object_id=f'anden_{ny_n}')
        reg.async_get_or_create(dom, 'solax_modbus', f'Growatt_{ny_n}', config_entry=ce, suggested_object_id=e.split('.')[1].replace('min_growatt', GW_P) + '_2')
    await hass.async_block_till_done()
    assert all(MK.navn(erst(), e) == e.replace('min_growatt', GW_P) for e in gl), 'de gamle lever endnu: de bruges'
    for e in gl:
        V.S(e.replace('min_growatt', GW_P), 'unavailable', {'restored': True})
    await hass.async_block_till_done()
    assert all(MK.navn(erst(), e) == e.replace('min_growatt', GW_P) + '_2' for e in gl), {e: MK.navn(erst(), e) for e in gl}
    assert MK.navn(erst(), f'sensor.min_growatt_battery_soc') == f'sensor.{GW_P}_battery_soc'  # (alt andet som før)
    # kanalen bruger de nye: styringen skriver til ..._2
    k = KS.kanal(hass)
    assert k.N(KS.Growatt.AC) == AC + '_2' and k.N(KS.Growatt.POWER) == f'number.{GW_P}_vpp_power_2', (k.N(KS.Growatt.AC), k.N(KS.Growatt.POWER))
    # batterisalget: nødstoppets plan skal stoppe fjernstyringen under det nye navn (ellers sælges der aldrig – review 1.1.9)
    from custom_components.wattlas import batterisalg as BS
    hass.data['wattlas_noedstop'].plan = {'slip': [['select', 'select_option', {'entity_id': f'select.{GW_P}_vpp_remote_control_2', 'option': 'Disabled'}]]}
    assert BS._plan_ok(hass, 'select.wattlas_growatt_salg')
    hass.data['wattlas_noedstop'].plan = {'slip': [['select', 'select_option', {'entity_id': f'select.{GW_P}_vpp_status_2', 'option': 'Disabled'}]]}
    assert not BS._plan_ok(hass, 'select.wattlas_growatt_salg')
    # ny installation med 2026.12.01: de gamle navne findes slet ikke
    for e in gl:
        hass.states.async_remove(e.replace('min_growatt', GW_P))
    assert all(MK.navn(erst(), e) == e.replace('min_growatt', GW_P) + '_2' for e in gl)
    # en deaktiveret ny entitet bruges ikke (navnet forbliver det gamle – kanalen ser den som manglende)
    reg.async_update_entity(AC + '_2', disabled_by=er.RegistryEntryDisabler.USER)
    assert MK.navn(erst(), 'select.min_growatt_vpp_allow_ac_charging') == AC
    # ingen SOC-registrering, eller SOC uden forbindelse (fx en YAML-sensor): som før – heller ikke et tilfældigt ens navn uden forbindelse
    reg.async_remove(f'sensor.{GW_P}_battery_soc')
    assert MK.navn(erst(), 'number.min_growatt_vpp_power') == f'number.{GW_P}_vpp_power'
    hass.states.async_remove(f'sensor.{GW_P}_battery_soc')
    reg.async_get_or_create('sensor', 'template', 'soc_yaml', suggested_object_id=f'{GW_P}_battery_soc')
    reg.async_get_or_create('number', 'template', 'x_vpp_power_vpp', suggested_object_id='fremmed_vpp_power')
    assert MK.navn(erst(), 'number.min_growatt_vpp_power') == f'number.{GW_P}_vpp_power', MK.erstatninger(hass)
    await hass.async_stop(force=True)
    print('Growatt: solax_modbus 2026.12.01s nye VPP-navne findes (opdateret og ny installation), de gamle bruges, mens de lever: OK')


async def andet_navn():
    """1.1.11: enheden hedder noget andet end sensorerne (fx "... Inverter") – de otte styrende entiteter har samme nøgle, men et andet entity_id."""
    for nye in (False, True):  # (solax_modbus 2026.11.04 og 2026.12.01)
        hass, V = await ny('growatt')
        ce = config_entries.ConfigEntry(version=1, minor_version=1, domain='solax_modbus', title='Growatt', data={}, options={}, source='user',
                                        unique_id='gw', discovery_keys={}, subentries_data=None)
        await hass.config_entries.async_add(ce)
        reg = er.async_get(hass)
        soc = hass.states.get(f'sensor.{GW_P}_battery_soc'); hass.states.async_remove(soc.entity_id)
        reg.async_get_or_create('sensor', 'solax_modbus', 'Growatt_battery_soc', config_entry=ce, suggested_object_id=f'{GW_P}_battery_soc')
        hass.states.async_set(soc.entity_id, soc.state, soc.attributes)
        rigtige = {}
        for e, ny_n in MK.GROWATT_STYR.items():
            dom, n = e.split('.min_growatt_')
            s = hass.states.get(f'{dom}.{GW_P}_{n}'); hass.states.async_remove(s.entity_id)
            # (en sensor med samme nøgle er ikke den, der skrives til)
            reg.async_get_or_create('sensor', 'solax_modbus', f'Growatt_{n}', config_entry=ce, suggested_object_id=f'{GW_P}_inverter_{n}')
            rigtige[e] = reg.async_get_or_create(dom, 'solax_modbus', f'Growatt_{ny_n if nye and ny_n else n}', config_entry=ce,
                                                 suggested_object_id=f'{GW_P}_inverter_{n}').entity_id
            hass.states.async_set(rigtige[e], s.state, s.attributes)
        assert len(rigtige) == 8 and all('_inverter_' in x for x in rigtige.values()), rigtige
        erst = MK.erstatninger(hass)
        assert {e: MK.navn(erst, e) for e in rigtige} == rigtige, (nye, {e: MK.navn(erst, e) for e in rigtige})
        # opsætningen melder dem ikke som manglende, og kanalen skriver til dem
        from custom_components.wattlas import installer
        liste = MK.growatt_navne(hass, GW_P, installer.entiteter_i_kanal('growatt', GW_P))
        assert set(rigtige.values()) <= set(liste) and not [e for e in liste if f'{GW_P}_vpp_' in e or f'{GW_P}_grid_export' in e or f'{GW_P}_limit_grid' in e], liste
        k = KS.kanal(hass)
        # … også en rigtig skrivning: solsalget stoppes på eksportgrænsen med det ekstra navn, og nødstoppet kender det samme navn
        kald = []
        for dom, tj in (('number', 'set_value'), ('select', 'select_option')):
            hass.services.async_register(dom, tj, lambda call: kald.append(call.data['entity_id']))
        for e in (k.POWER, k.EKSPORT):
            await k.kald('number', 'set_value', e, {'value': 0})
        await k.kald('select', 'select_option', k.FJERN, {'option': 'Disabled'})
        skrevet = [x for c in kald for x in ([c] if isinstance(c, str) else c)]
        assert skrevet == [f'number.{GW_P}_inverter_vpp_power', f'number.{GW_P}_inverter_grid_export_limit', f'select.{GW_P}_inverter_vpp_remote_control'], skrevet
        from custom_components.wattlas import styrekanal as SK
        klar = set(SK._kilder(KS.Laeser(hass)))  # (det, "styrekanalen er klar" ser på)
        assert f'select.{GW_P}_inverter_vpp_status' in klar and not [e for e in klar if f'{GW_P}_vpp_' in e], klar
        assert k.tilg_solsalg() and k.N(k.EKSPORT) == f'number.{GW_P}_inverter_grid_export_limit' and k.N(k.POWER) == f'number.{GW_P}_inverter_vpp_power'
        await hass.async_stop(force=True)
    print('Growatt: de styrende entiteter findes, også når de har et andet navn end sensorerne (begge udgaver af solax_modbus): OK')


async def main():
    await andet_navn()
    await ac_tilbage()
    await nye_navne()


if __name__ == '__main__':
    asyncio.run(main())
    print('OK')
