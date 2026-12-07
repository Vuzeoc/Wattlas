"""Navnene, kanalernes målekilde i Python (maalekilde.py) læser – kun data og ingen import, så installer.entiteter_i_kanal (opsætningens
tjek af, om inverteren har de entiteter, Wattlas bruger) også kan læse dem uden Home Assistant. Navnene har kanalens pladsholder
(min_inverter, min_sunmate, min_slave); installeren og maalekilde.navn() sætter brugerens prefix ind."""

# måling → Deyes hjemmemåler (sensor.deye_home_monitor_…, faste navne)
MAPPING = {"load_w_totalpower": "load_power", "grid_out_total_power": "grid_power", "battery_output_w_power": "battery_power",
           "battery_soc": "battery_state_of_charge", "battery_voltage": "battery_voltage", "inverter_status": "run_state",
           "battery_temperature": "battery_temperature", "inverter_temperature": "heatsink_temperature", "external_ct_w_l1": "external_ct_power_l1",
           "grid_current_v_l1": "grid_voltage_l1", "external_ct_w_l2": "external_ct_power_l2", "grid_current_v_l2": "grid_voltage_l2",
           "external_ct_w_l3": "external_ct_power_l3", "grid_current_v_l3": "grid_voltage_l3"}
SOLARMAN = {"load_w_totalpower": "load_power", "grid_out_total_power": "grid_power", "battery_output_w_power": "battery_power", "battery_soc": "battery",
             "battery_voltage": "battery_voltage", "inverter_status": "device_state", "battery_temperature": "battery_temperature",
             "inverter_temperature": "temperature", "external_ct_w_l1": "external_ct1_power", "grid_current_v_l1": "grid_l1_voltage",
             "external_ct_w_l2": "external_ct2_power", "grid_current_v_l2": "grid_l2_voltage", "external_ct_w_l3": "external_ct3_power",
             "grid_current_v_l3": "grid_l3_voltage"}
ESPHOME = {"load_w_totalpower": "load_totalpower", "grid_out_total_power": "total_grid_power", "battery_output_w_power": "battery_output_power",
            "battery_soc": "battery_capacity", "battery_voltage": "battery_voltage", "inverter_status": "running_status",
            "battery_temperature": "battery_temperature", "inverter_temperature": "heat_sink_temperature", "external_ct_w_l1": "external_ct_l1_power",
            "grid_current_v_l1": "grid_voltage_l1", "external_ct_w_l2": "external_ct_l2_power", "grid_current_v_l2": "grid_voltage_l2",
            "external_ct_w_l3": "external_ct_l3_power", "grid_current_v_l3": "grid_voltage_l3"}
LAESER = {  # kanalens mappe → de inverter-entiteter (med pladsholder), målekilden læser
    "deye_solarman": tuple("sensor.min_inverter_" + v for v in SOLARMAN.values()),
    "deye_esphome": tuple("sensor.min_inverter_" + v for v in ESPHOME.values()) + ("sensor.min_inverter_out_of_grid_total_power",),
    "deye_parallel": tuple("sensor.min_inverter_" + v for v in SOLARMAN.values()) + (
        "sensor.min_slave_battery_power", "sensor.min_slave_device_state", "sensor.min_slave_temperature"),
    "sunmate": tuple("sensor.min_sunmate_" + k for k in MAPPING),
    "sonnen": tuple("sensor.min_sonnen_" + k for k in ("status", "batteri_temperatur", "inverter_temperatur", "maaler_w_l1", "maaler_w_l2", "maaler_w_l3",
                                                      "maaler_v_l1", "maaler_v_l2", "maaler_v_l3")),
}  # (de øvrige sættes nedenfor: kilderne + det, der kun vises eller styres)
KILDER = {  # skal være tal og højst 90 s gamle (den ældste meldetid tæller; SPF: den nyeste ændring)
    "huawei": ("sensor.min_hmaaler_active_power", "sensor.min_luna_charge_discharge_power", "sensor.min_luna_state_of_capacity", "sensor.min_huawei_active_power",
               "sensor.min_hmaaler_phase_a_active_power", "sensor.min_hmaaler_phase_b_active_power", "sensor.min_hmaaler_phase_c_active_power",
               "sensor.min_hmaaler_phase_a_voltage", "sensor.min_hmaaler_phase_b_voltage", "sensor.min_hmaaler_phase_c_voltage"),
    "huawei_emma": ("sensor.min_emma_feed_in_power", "sensor.min_luna_charge_discharge_power", "sensor.min_luna_state_of_capacity", "sensor.min_emma_load_power",
                    "sensor.min_emma_pv_output_power", "sensor.min_hmaaler_phase_a_active_power", "sensor.min_hmaaler_phase_b_active_power",
                    "sensor.min_hmaaler_phase_c_active_power", "sensor.min_hmaaler_phase_a_voltage", "sensor.min_hmaaler_phase_b_voltage",
                    "sensor.min_hmaaler_phase_c_voltage"),
}
LAESER["huawei"] = KILDER["huawei"] + ("sensor.min_huawei_device_status", "sensor.min_huawei_internal_temperature", "sensor.min_huawei_input_power")
LAESER["huawei_emma"] = KILDER["huawei_emma"] + ("sensor.min_huawei_device_status", "sensor.min_huawei_internal_temperature")
KILDER["sofar"] = ("sensor.min_sofar_active_power_pcc_total", "sensor.min_sofar_active_power_load_sys", "sensor.min_sofar_battery_power_total", "sensor.min_sofar_battery_capacity_total",
    "sensor.min_sofar_pv_power_total", "sensor.min_sofar_active_power_pcc_l1", "sensor.min_sofar_active_power_pcc_l2", "sensor.min_sofar_active_power_pcc_l3",
    "sensor.min_sofar_voltage_l1", "sensor.min_sofar_voltage_l2", "sensor.min_sofar_voltage_l3")
KILDER["solax"] = ("sensor.min_solax_grid_feed_in_power", "sensor.min_solax_house_load", "sensor.min_solax_battery_power_charge", "sensor.min_solax_battery_capacity",
    "sensor.min_solax_pv_power_total", "sensor.min_solax_measured_power_l1", "sensor.min_solax_measured_power_l2", "sensor.min_solax_measured_power_l3",
    "sensor.min_solax_grid_voltage_l1", "sensor.min_solax_grid_voltage_l2", "sensor.min_solax_grid_voltage_l3")
KILDER["solis"] = ("sensor.min_solis_meter_active_power_total", "sensor.min_solis_house_load", "sensor.min_solis_battery_input_energy", "sensor.min_solis_battery_output_energy",
    "sensor.min_solis_battery_soc", "sensor.min_solis_pv_total_power", "sensor.min_solis_meter_active_power_l1", "sensor.min_solis_meter_active_power_l2",
    "sensor.min_solis_meter_active_power_l3", "sensor.min_solis_meter_ac_voltage_l1", "sensor.min_solis_meter_ac_voltage_l2", "sensor.min_solis_meter_ac_voltage_l3")
KILDER["growatt"] = ("sensor.min_growatt_total_import_power", "sensor.min_growatt_total_export_power", "sensor.min_growatt_total_load_power", "sensor.min_growatt_battery_charge_power",
    "sensor.min_growatt_battery_discharge_power", "sensor.min_growatt_battery_soc", "sensor.min_growatt_pv_power_total", "sensor.min_growatt_grid_voltage_l1",
    "sensor.min_growatt_grid_voltage_l2", "sensor.min_growatt_grid_voltage_l3")
# 1.1.3 Growatt SPH (enfaset GEN3 via solax_modbus): køb og salg hver for sig (AC Power to User/Grid Total), én netspænding
KILDER["growatt_sph"] = ("sensor.min_sph_ac_power_to_user_total", "sensor.min_sph_ac_power_to_grid_total", "sensor.min_sph_total_house_load",
    "sensor.min_sph_battery_charge_power", "sensor.min_sph_battery_discharge_power", "sensor.min_sph_battery_soc", "sensor.min_sph_pv_power_total",
    "sensor.min_sph_grid_voltage")
KILDER["growatt_spf"] = ("sensor.min_spf_net", "sensor.min_spf_forbrug", "sensor.min_spf_batteri", "sensor.min_spf_soc",
    "sensor.min_spf_sol", "sensor.min_spf_netspaending", "sensor.min_spf_batterispaending")
LAESER["sofar"] = KILDER["sofar"] + ("sensor.min_sofar_system_state", "sensor.min_sofar_battery_temperature_1", "sensor.min_sofar_inverter_temperature_1")
LAESER["solax"] = KILDER["solax"] + ("sensor.min_solax_run_mode", "sensor.min_solax_battery_temperature", "sensor.min_solax_inverter_temperature", "select.min_solax_remotecontrol_power_control_mode_1", "number.min_solax_remotecontrol_active_power_mode_1")
LAESER["solis"] = KILDER["solis"] + ("sensor.min_solis_inverter_status", "sensor.min_solis_bypass_load", "sensor.min_solis_inverter_temperature", "select.min_solis_dispatch_control_mode", "number.min_solis_dispatch_power")
LAESER["growatt"] = KILDER["growatt"] + ("sensor.min_growatt_machine_status", "sensor.min_growatt_inverter_temperature", "number.min_growatt_vpp_power")
LAESER["growatt_sph"] = KILDER["growatt_sph"] + ("sensor.min_sph_machine_status", "sensor.min_sph_inverter_temperature", "sensor.min_sph_battery_temperature",
    "sensor.min_sph_output_power", "sensor.min_sph_rtc")
LAESER["growatt_spf"] = KILDER["growatt_spf"] + ("sensor.min_spf_tilstand", "sensor.min_spf_temperatur", "sensor.min_spf_output", "sensor.min_spf_lader", "sensor.min_spf_netstroem")
