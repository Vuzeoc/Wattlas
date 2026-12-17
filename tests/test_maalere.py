# Overvågningens målinger (1.1.11, maalere.py): strenge, batterier og fejltekster findes på alle mærkers egne navne – og kun på anlæggets egne enheder.
# Navnene er afskrevet fra integrationernes kode i december 2026. Kør: python tests/test_maalere.py
import ast, asyncio, pathlib, sys
from datetime import datetime, timezone
from types import SimpleNamespace

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402
from homeassistant import config_entries  # noqa: E402
from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: E402
from custom_components.wattlas import OPSAETNING, maalere as M  # noqa: E402
from custom_components.wattlas.installer import KANALER  # noqa: E402
V, W, A, P = 'voltage', 'power', 'current', 'battery'

# (integrationens eget id, klasse) → rolle. None = må aldrig blive til en streng eller et batteri
NAVNE = {
    # Deye (ha-solarman): <opsætning>_<navn>_sensor
    ('01ab2c_pv1_power_sensor', W): ('s', 1, 'w'), ('01ab2c_pv8_voltage_sensor', V): ('s', 8, 'v'), ('01ab2c_pv2_current_sensor', A): ('s', 2, 'a'),
    ('01ab2c_battery_1_voltage_sensor', V): ('b', 1, 'v'), ('01ab2c_battery_12_current_sensor', A): ('b', 12, 'a'), ('01ab2c_battery_2_sensor', P): ('b', 2, 'soc'),
    ('01ab2c_pv_power_sensor', W): None, ('01ab2c_battery_power_sensor', W): None, ('01ab2c_battery_sensor', P): None, ('01ab2c_battery_1_imbalance_sensor', V): None,
    ('01ab2c_battery_1_max_cell_voltage_sensor', V): None, ('01ab2c_battery_2_soh_sensor', P): None, ('01ab2c_generator_min_pv_power_sensor', W): None,
    ('01ab2c_battery_max_charging_current_sensor', A): None, ('01ab2c_battery_bms_voltage_sensor', V): None, ('01ab2c_today_pv1_production_sensor', 'energy'): None,
    # Deye (ESPHome): strengene tæller fra nul
    ('deye-pv0_power', W): ('s', 0, 'w'), ('deye-pv1_voltage', V): ('s', 1, 'v'), ('deye-pv_total_power', W): None,
    # Huawei/EMMA: <serienummer>_<register>
    ('HV12345_pv_01_voltage', V): ('s', 1, 'v'), ('HV12345_pv_24_current', A): ('s', 24, 'a'), ('HV12345_storage_unit_1_state_of_capacity', P): ('b', 1, 'soc'),
    ('HV12345_storage_unit_2_charge_discharge_power', W): ('b', 2, 'w'), ('HV12345_storage_unit_1_bus_voltage', V): ('b', 1, 'v'),
    ('HV12345_storage_state_of_capacity', P): None, ('HV12345_max_pv_voltage', V): None, ('HV12345_storage_unit_2_battery_pack_1_voltage', V): None,
    ('HV12345_storage_unit_1_rated_charge_power', W): None, ('HV12345_storage_charge_discharge_power', W): None,
    # Growatt, SolaX, Sofar, Solis (solax_modbus): <navn>_<nøgle>
    ('Growatt_pv_power_1', W): ('s', 1, 'w'), ('Growatt_pv_voltage_2_vpp', V): ('s', 2, 'v'), ('Sofar_pv_current_10', A): ('s', 10, 'a'),
    ('Growatt_bms_2_charge_power', W): ('b', 2, 'w_ind'), ('Growatt_bms_2_discharge_power', W): ('b', 2, 'w_ud'), ('Growatt_bms_1_soc', P): ('b', 1, 'soc'),
    ('SolaX_battery_2_power_charge', W): ('b', 2, 'w'), ('Sofar_battery_power_2', W): ('b', 2, 'w'), ('Sofar_battery_capacity_1', P): ('b', 1, 'soc'),
    ('Growatt_pv_power_total', W): None, ('Growatt_total_pv_power', W): None, ('Growatt_bms_1_soh', P): None, ('Growatt_bms_1_module_2_soc', P): None,
    ('Growatt_battery_voltage_bms1_vpp', V): None, ('Sofar_battery_power_total', W): None, ('SolaX_pm_i2_pv_power_1', W): None, ('SolaX_pm_pv_power_1', W): None,
    ('SolaX_dual_battery_1_charge_max_current_readback', A): None, ('SolaX_remotecontrol_mode8_pv_power_limit_readback', W): None, ('SolaX_battery_power_charge', W): None,
    ('Sofar_battery_state_of_health_1', None): None, ('SolaX_pv_charger_current_1', A): None}
for (uid, klasse), facit in NAVNE.items():
    assert M.rolle(uid, 'noget_andet', klasse) == facit, (uid, M.rolle(uid, 'noget_andet', klasse), facit)
# id'et går forud for navnet: "PV Power", der i Home Assistant fik _2 (navnet var optaget), er ikke streng 2
assert M.rolle('01ab2c_pv_power_sensor', 'inverter_pv_power_2', W) is None
assert M.rolle('0x4711', 'inverter_pv2_power', W) == ('s', 2, 'w'), 'siger id\'et intet, bruges navnet'

FEJL = {'01ab_device_alarm_sensor': 1, '01ab_device_fault_sensor': 1, '01ab_battery_fault_binary_sensor': 1, '01ab_battery_3_alarm_sensor': 1, 'HV1_alarms': 1,
        'Growatt_inverter_fault_text': 1, 'Growatt_inverter_warning_text': 1, 'SolaX_inverter_errors': 1, 'Sofar_fault_12': 1, '01ab_device_state_sensor': 0,
        'SolaX_grid_fault_counter': 0, '01ab_alarm_volume_sensor': 0, 'Sofar_fault_1_time': 0}
for uid, ja in FEJL.items():
    assert bool(M.FEJLTEKST.search(M._ren(uid))) == bool(ja), uid
S = lambda s, **a: SimpleNamespace(state=s, attributes=a)  # noqa: E731
assert [M.fejl_nu(x) for x in (None, S('OK'), S('Normal'), S('None'), S('No error'), S('off'), S('unavailable'), S('0'), S(' '))] == [''] * 9
assert M.fejl_nu(S('[Major] 2001: High String Input Voltage')) == '[Major] 2001: High String Input Voltage' and M.fejl_nu(S('on')) == 'fejl'
assert M.fejl_nu(S('2 active faults', active_errors=['Grid Lost', 'Fan Fault'])) == 'Grid Lost, Fan Fault' and M.fejl_nu(S('1 active fault', active_errors=[])) == ''


def entry(hass, domaene, navn):
    ce = config_entries.ConfigEntry(version=1, minor_version=1, domain=domaene, title=navn, data={}, options={}, source='user', unique_id=navn, discovery_keys={}, subentries_data=())
    hass.config_entries._entries[ce.entry_id] = ce
    return ce


async def anlaeg():
    hass = await ny_hass()
    assert M.find(hass) == [] and M.fejltekster(hass) == [], 'uden opsætning: intet'
    reg, dev = er.async_get(hass), dr.async_get(hass)
    sol, mqtt = entry(hass, 'solarman', 'Deye'), entry(hass, 'mqtt', 'MQTT')
    enhed = lambda ce, i, n: dev.async_get_or_create(config_entry_id=ce.entry_id, identifiers={(ce.domain, i)}, name=n)  # noqa: E731
    inv, pakke, fremmed, inv2, bms = enhed(sol, 'a', 'Deye'), enhed(sol, 'b', 'Batteri'), enhed(mqtt, 'x', 'Nabo'), enhed(mqtt, 'y', 'SolaX Mini'), enhed(mqtt, 'z', 'JK')

    def sensor(ce, e, uid, klasse=None, objekt=None, dom='sensor', fra=None):
        return reg.async_get_or_create(dom, ce.domain, uid, suggested_object_id=objekt or uid, config_entry=ce, device_id=e.id, original_device_class=klasse, disabled_by=fra).entity_id
    sensor(sol, inv, '01_battery_power_sensor', W, 'inverter_battery_power')  # (en af kanalens egne)
    for n in (1, 2):
        sensor(sol, inv, f'01_pv{n}_power_sensor', W, f'inverter_pv{n}_power'); sensor(sol, inv, f'01_pv{n}_voltage_sensor', V, f'inverter_pv{n}_voltage')
    sensor(sol, inv, '01_power_losses_sensor', W, 'inverter_power_losses'); sensor(sol, inv, '01_device_alarm_sensor', None, 'inverter_device_alarm')
    sensor(sol, pakke, '01_battery_1_voltage_sensor', V); sensor(sol, pakke, '01_battery_2_voltage_sensor', V, fra=er.RegistryEntryDisabler.INTEGRATION)
    sensor(mqtt, fremmed, 'x_pv1_power', W, 'nabo_pv1_power'); sensor(mqtt, fremmed, 'x_alarms', None, 'nabo_alarms')
    ac = sensor(mqtt, inv2, 'y_ac', W, 'mini_ac'); sensor(mqtt, inv2, 'y_pv_power_1', W, 'mini_pv_power_1'); sensor(mqtt, bms, 'z_battery_1_power', W, 'jk_battery_1_power')
    hass.data[OPSAETNING] = d = {'kanal': 'deye', 'prefix': 'inverter', 'inverter2': {'navn': 'Den lille', 'ac': '', 'egen': ac}}
    f = {m.rolle: m for m in M.find(hass)}
    i2 = 's1x' + inv2.id[:6] + '_w'
    assert set(f) - set(M.FAELLES) == {'s1_w', 's1_v', 's2_w', 's2_v', 'tab', 'b1_v', 'b2_v', i2}, set(f) - set(M.FAELLES)
    assert f['s1_w'] == M.Maaling('s1_w', 'sensor.inverter_pv1_power', 'Streng 1, effekt') and f[i2].navn == 'Streng 1 på Den lille, effekt'
    assert f['b2_v'].grund.startswith('Slået fra') and not f['b1_v'].grund, 'en slået fra-måling vises med grunden'
    assert not any('nabo' in m.entitet for m in f.values()), 'aldrig en enhed, opsætningen ikke peger på – heller ikke på den samme MQTT-forbindelse'
    assert M.fejltekster(hass) == ['sensor.inverter_device_alarm']
    assert not any('voltage' in e and 'battery' in e for e, _ in M.FAELLES.values()), 'batterispændingen er et fast tal på syv kanaler'
    # brugerens valg: en ekstra enhed, varmepumpens måler og et fravalg
    d['overvaag'] = {'enheder': [bms.id, 'findes_ikke'], 'varmepumpe': 'sensor.vp', 'fravalgt': ['sensor.inverter_pv2_power', 'sensor.inverter_device_alarm']}
    f = {m.rolle: m for m in M.find(hass)}
    assert f['vp'].entitet == 'sensor.vp' and f['s2_w'].grund == 'Fravalgt af dig.' and M.fejltekster(hass) == [] and f[f'b1x{bms.id[:6]}_w'].navn == 'Batteri 1 på JK, effekt'
    # en måling findes to gange: den, der er slået til, vinder
    sensor(sol, inv, '01_pv1_power', W, 'a_pv1_power', fra=er.RegistryEntryDisabler.USER)
    assert {m.rolle: m for m in M.find(hass)}['s1_w'].entitet == 'sensor.inverter_pv1_power'
    for kanal in KANALER:  # alle kanaler kan slås op, også uden enheder
        hass.data[OPSAETNING] = {'kanal': kanal, 'prefix': 'noget'}
        assert {m.rolle for m in M.find(hass)} == set(M.FAELLES), kanal
    assert await M.hent(hass, ['sensor.x'], datetime(2030, 1, 1, tzinfo=timezone.utc)) == {}, 'uden recorder: tomt, ingen fejl'
    await hass.async_stop(force=True)


asyncio.run(anlaeg())
# modulet kan ikke gøre noget: intet tjenestekald, ingen hændelse, ingen skrivning
kilde = (REPO / 'custom_components/wattlas/maalere.py').read_text(encoding='utf8')
assert not {n.attr for n in ast.walk(ast.parse(kilde)) if isinstance(n, ast.Attribute)} & {'services', 'async_call', 'bus', 'async_fire', 'async_set', 'async_update_entity', 'async_remove'}
print('PASS test_maalere:', len(NAVNE), 'navne')
