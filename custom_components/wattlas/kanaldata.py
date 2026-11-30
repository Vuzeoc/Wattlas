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
    "huawei": None, "huawei_emma": None,  # (sættes nedenfor: kilderne + det, der kun vises)
}
HUAWEI_KILDER = {  # skal være tal og højst 90 s gamle (den ældste tæller)
    "huawei": ("sensor.min_hmaaler_active_power", "sensor.min_luna_charge_discharge_power", "sensor.min_luna_state_of_capacity", "sensor.min_huawei_active_power",
               "sensor.min_hmaaler_phase_a_active_power", "sensor.min_hmaaler_phase_b_active_power", "sensor.min_hmaaler_phase_c_active_power",
               "sensor.min_hmaaler_phase_a_voltage", "sensor.min_hmaaler_phase_b_voltage", "sensor.min_hmaaler_phase_c_voltage"),
    "huawei_emma": ("sensor.min_emma_feed_in_power", "sensor.min_luna_charge_discharge_power", "sensor.min_luna_state_of_capacity", "sensor.min_emma_load_power",
                    "sensor.min_emma_pv_output_power", "sensor.min_hmaaler_phase_a_active_power", "sensor.min_hmaaler_phase_b_active_power",
                    "sensor.min_hmaaler_phase_c_active_power", "sensor.min_hmaaler_phase_a_voltage", "sensor.min_hmaaler_phase_b_voltage",
                    "sensor.min_hmaaler_phase_c_voltage"),
}
LAESER["huawei"] = HUAWEI_KILDER["huawei"] + ("sensor.min_huawei_device_status", "sensor.min_huawei_internal_temperature", "sensor.min_huawei_input_power")
LAESER["huawei_emma"] = HUAWEI_KILDER["huawei_emma"] + ("sensor.min_huawei_device_status", "sensor.min_huawei_internal_temperature")
