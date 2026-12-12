# 1.1.6's _udgiv fra custom_components/wattlas/emhass.py (6f989e9), uændret – tvillingen i test_plansensorer.py
def _udgiv(hass: HomeAssistant, plan: dict, pre: str, egne: list, antal: int) -> None:
    """Samme sensorer som EMHASS' publish-data (målt på EMHASS 0.19): tilstand = det igangværende trin, listen i en attribut med datoer."""
    t0, dt = plan["start_ts"], plan["trin_s"]
    datoer = [dt_util.as_local(dt_util.utc_from_timestamp(t0 + i * dt)).isoformat() for i in range(len(plan["p_batt"]))]

    def saet(navn: str, vaerdier: list, liste: str, venlig: str, enhed: str, klasse: str) -> None:
        nøgle = pre + navn
        hass.states.async_set(f"sensor.{nøgle}", f"{float(vaerdier[0]):.2f}", {
            "device_class": klasse, "unit_of_measurement": enhed, "friendly_name": venlig,
            liste: [{"date": d, nøgle: str(round(float(v), 4))} for d, v in zip(datoer, vaerdier)], "state_class": "measurement"})
    saet("p_pv_forecast", plan["p_pv"], "forecasts", "PV Power Forecast", "W", "power")
    saet("p_load_forecast", plan["p_load"], "forecasts", "Load Power Forecast", "W", "power")
    saet("p_batt_forecast", plan["p_batt"], "battery_scheduled_power", "Battery Power Forecast", "W", "power")
    saet("soc_batt_forecast", plan["soc"], "battery_scheduled_soc", "Battery SOC Forecast", "%", "battery")
    saet("p_grid_forecast", plan["p_grid"], "forecasts", "Grid Power Forecast", "W", "power")
    saet("unit_load_cost", plan["koeb"], "unit_load_cost_forecasts", "Unit Load Cost", "kr/kWh", "monetary")
    saet("unit_prod_price", plan["salg"], "unit_prod_price_forecasts", "Unit Prod Price", "kr/kWh", "monetary")
    for k, rk in enumerate(plan["laster"][:antal]):
        e = (egne[k] or {}) if k < len(egne) else {}
        navn = str(e.get("entity_id") or f"sensor.p_deferrable{k}").split(".", 1)[-1]
        saet(navn, rk, "deferrables_schedule", e.get("friendly_name") or f"Deferrable Load {k}", "W", "power")
    hass.states.async_set(f"sensor.{pre}total_cost_fun_value", f"{plan['total']:.2f}", {
        "device_class": "monetary", "unit_of_measurement": "kr", "friendly_name": "Total cost function value", "state_class": "measurement"})
    hass.states.async_set(f"sensor.{pre}optim_status", "Optimal", {"friendly_name": "EMHASS optimization status"})
