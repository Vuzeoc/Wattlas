"""Kald til EMHASS – eller til Wattlas' lette hjerne (lethjerne.py), når den er valgt i opsætningen.

API-nøglen ligger kun i integrationens opsætning (entry.data) – aldrig i en tilstand, en pakke eller loggen. Den lette hjerne tager den samme
bestilling og udgiver de samme sensorer (samme navne og form som EMHASS' publish-data), så resten af Wattlas – kontrollen af planen,
reguleringen, grænserne, kortet og hvad-hvis – er uændret."""
from __future__ import annotations

import logging

import aiohttp
import voluptuous as vol

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from . import lethjerne
from .const import DOMAIN, HALVE_TIMER

_LOGGER = logging.getLogger(__name__)
TIMEOUT_S = {"naive-mpc-optim": 120, "publish-data": 60}  # de eneste kald, tjenesten kan lave
LET = f"{DOMAIN}_let_plan"  # hass.data: den lette hjernes seneste plan (publish-data udgiver den, som EMHASS udgiver sin seneste)
PLATFORM = f"{DOMAIN}_let_platform"  # hass.data: sensor-platformen (sensor.py), plan-sensorerne tilføjes til
SENSORER = f"{DOMAIN}_let_sensorer"  # hass.data: entity_id → PlanSensor
UID = "let_"  # unique_id-præfiks for plan-sensorerne


async def _kald(call: ServiceCall) -> dict:
    """Samme svar som rest_command: status og content – også ved 401 og andre fejlkoder."""
    hass = call.hass
    d = next((e.data for e in hass.config_entries.async_entries(DOMAIN)), {})
    if d.get("hjerne") == "let":
        return await _let(hass, call.data["handling"], call.data["data"])
    # begge fra opsætningen: en adresse i en hjælper kunne enhver bruger rette og få nøglen sendt til sin egen server
    noegle, adresse = d.get("emhass_noegle"), (d.get("emhass_adresse") or "").strip().rstrip("/")
    if not noegle or not adresse:
        raise HomeAssistantError("Wattlas: EMHASS-nøglen eller -adressen mangler (Enheder og tjenester → Wattlas → Konfigurer)")
    handling = call.data["handling"]
    for forsoeg in (1, 2):
        try:
            async with async_get_clientsession(hass).post(f"{adresse}/action/{handling}", json={k: v for k, v in call.data["data"].items() if k != HALVE_TIMER},
                                                          headers={"Authorization": f"Bearer {noegle}"},
                                                          timeout=aiohttp.ClientTimeout(total=TIMEOUT_S[handling])) as r:
                return {"status": r.status, "content": await r.text(errors="replace")}
        except aiohttp.ServerDisconnectedError as e:
            # (1.1.5, målt i VM'en med EMHASS 0.20: et kald 2 s efter det forrige fik en genbrugt forbindelse, EMHASS havde lukket – kaldet
            # nåede aldrig frem. Begge handlinger kan gentages uden skade: én gang til på en ny forbindelse)
            if forsoeg == 2:
                raise HomeAssistantError(f"Wattlas: EMHASS svarede ikke ({type(e).__name__})") from None
        except (TimeoutError, aiohttp.ClientError, ValueError) as e:  # kun fejlens type: teksten kan rumme kaldets indhold
            raise HomeAssistantError(f"Wattlas: EMHASS svarede ikke ({type(e).__name__})") from None


def _tal(hass: HomeAssistant, e: str) -> float | None:
    try:
        return float(hass.states.get(e).state)
    except (AttributeError, TypeError, ValueError):
        return None


async def _let(hass: HomeAssistant, handling: str, data: dict) -> dict:
    """Den lette hjerne. Svarer som EMHASS: 200 og en tekst – eller en fejlkode (400: kan ikke løses; 500: uventet), som Wattlas håndterer
    præcis som en fejl fra EMHASS (den seneste godkendte plan bruges, ellers selvforbrug)."""
    if handling == "naive-mpc-optim":
        trin = float(data.get("optimization_time_step") or 30) * 60
        start = (dt_util.utcnow().timestamp() // trin) * trin  # som EMHASS (method_ts_round: first): begyndelsen af det igangværende trin
        # ny installation uden forbrugshistorik: husets forbrug nu – uden elbilen og de kørende fleksible forbrugere (de planlægges for sig)
        last = max(300.0, (_tal(hass, "sensor.emhass_m_load_w_totalpower") or 1000.0) - (_tal(hass, "sensor.wattlas_elbil_effekt") or 0.0)
                   - (_tal(hass, "sensor.wattlas_forbrugere_effekt") or 0.0))
        try:
            plan = await hass.async_add_executor_job(lethjerne.optimer, dict(data), start, last)  # aldrig i event-loopen
        except lethjerne.PlanFejl as e:
            return {"status": 400, "content": f"Wattlas' lette hjerne: {e}"}
        except Exception as e:  # noqa: BLE001 – en fejl her må ikke stoppe styringen; Wattlas falder tilbage som ved en EMHASS-fejl
            _LOGGER.exception("Wattlas' lette hjerne fejlede")
            return {"status": 500, "content": f"Wattlas' lette hjerne fejlede ({type(e).__name__})"}
        hass.data[LET] = plan
        return {"status": 200, "content": "Wattlas' lette hjerne >> naive-mpc-optim executed"}
    plan = hass.data.get(LET)
    if plan is None:
        return {"status": 400, "content": "Wattlas' lette hjerne: ingen plan at udgive"}
    try:
        await _udgiv(hass, plan, data.get("publish_prefix") or "", data.get("custom_deferrable_forecast_id") or [],
                     int(data.get("number_of_deferrable_loads") or 0))
    except HomeAssistantError as e:  # (som en fejl fra EMHASS: planen godkendes ikke)
        return {"status": 500, "content": f"Wattlas' lette hjerne: {e}"}
    return {"status": 200, "content": "Wattlas' lette hjerne >> publish-data executed"}


class PlanSensor(SensorEntity):
    """En af den lette hjernes plan-sensorer (HACS-review 10/12: rigtige entiteter i stedet for hass.states.async_set). Samme navn, tilstand og
    egenskaber som EMHASS' publish-data. Skrives ved hver udgivelse, også uændret (resultater_ok kræver last_reported efter udgivelsen).
    Ingen gendannelse: før den første udgivelse efter en genstart er der ingen plan – en gammel plan må ikke se frisk ud."""
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, eid: str) -> None:
        self.entity_id = eid
        self._attr_unique_id = UID + eid.split(".", 1)[1]

    async def async_will_remove_from_hass(self) -> None:  # (fjernet, fx af brugeren: næste udgivelse opretter den igen)
        if (ents := self.hass.data.get(SENSORER, {})).get(self.entity_id) is self:
            ents.pop(self.entity_id)

    def saet(self, tilstand: str, attr: dict) -> None:
        a = dict(attr)
        self._attr_name = a.pop("friendly_name", None)
        # monetary tillader kun state_class total: HA advarer ellers. Uden klassen (som wattlas_spotpris) fortsætter statistikken med samme enhed
        self._attr_device_class = None if (k := a.pop("device_class", None)) == "monetary" else k
        self._attr_native_unit_of_measurement = a.pop("unit_of_measurement", None)
        self._attr_state_class = a.pop("state_class", None)
        self._attr_native_value = tilstand
        self._attr_extra_state_attributes = a


def _plan_tilstande(plan: dict, pre: str, egne: list, antal: int) -> dict[str, tuple[str, dict]]:
    """Samme sensorer som EMHASS' publish-data (målt på EMHASS 0.19): tilstand = det igangværende trin, listen i en attribut med datoer."""
    t0, dt = plan["start_ts"], plan["trin_s"]
    datoer = [dt_util.as_local(dt_util.utc_from_timestamp(t0 + i * dt)).isoformat() for i in range(len(plan["p_batt"]))]
    ud: dict[str, tuple[str, dict]] = {}

    def saet(navn: str, vaerdier: list, liste: str, venlig: str, enhed: str, klasse: str) -> None:
        nøgle = pre + navn
        ud[f"sensor.{nøgle}"] = (f"{float(vaerdier[0]):.2f}", {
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
    ud[f"sensor.{pre}total_cost_fun_value"] = (f"{plan['total']:.2f}", {
        "device_class": "monetary", "unit_of_measurement": "kr", "friendly_name": "Total cost function value", "state_class": "measurement"})
    ud[f"sensor.{pre}optim_status"] = ("Optimal", {"friendly_name": "EMHASS optimization status"})
    return ud


async def _udgiv(hass: HomeAssistant, plan: dict, pre: str, egne: list, antal: int) -> None:
    """Planen i plan-sensorerne. Nye sensorer tilføjes (og findes, når kaldet er færdigt); de øvrige skrives med det samme."""
    ud = _plan_tilstande(plan, pre, egne, antal)
    if (platform := hass.data.get(PLATFORM)) is None:
        raise HomeAssistantError("sensorerne er ikke klar endnu")
    ents: dict[str, PlanSensor] = hass.data.setdefault(SENSORER, {})
    reg, nye = er.async_get(hass), {}
    for eid, (tilstand, attr) in ud.items():
        if (e := ents.get(eid)) is None:
            e = ents[eid] = nye[eid] = PlanSensor(eid)
            if reg.async_get(eid) is None and hass.states.get(eid) is not None:  # (EMHASS' tilstand fra før skiftet til den lette hjerne: ellers fik sensoren "_2")
                hass.states.async_remove(eid)
        e.saet(tilstand, attr)
    if nye:
        kendte = {eid for eid, e in nye.items() if reg.async_get_entity_id("sensor", DOMAIN, e.unique_id)}
        await platform.async_add_entities(list(nye.values()))
        # navnet optaget af en anden integration ("_2"), eller brugeren har omdøbt/deaktiveret sensoren: ingen plan under et andet navn
        if forkerte := [eid for eid, e in nye.items() if e.entity_id != eid or e.hass is None]:
            for eid in forkerte:
                ents.pop(eid)
                if eid not in kendte and reg.async_get(nye[eid].entity_id):  # (kun den, der lige blev oprettet – brugerens valg bevares)
                    reg.async_remove(nye[eid].entity_id)
            raise HomeAssistantError("optaget, omdøbt eller deaktiveret: " + ", ".join(forkerte))
    for eid in ud:
        if eid not in nye:
            ents[eid].async_write_ha_state()
    if not pre:  # udskydelige laster, der ikke er med mere (forbruger fjernet, lader fra): væk – ellers står de "utilgængelige" efter hver genstart
        uids = {UID + eid.split(".", 1)[1] for eid in ud}
        for e in [e for e in _egne(reg) if e.unique_id not in uids and not e.unique_id[len(UID):].startswith(("hh_", "skaansom_"))]:
            if (s := hass.states.get(e.entity_id)) is None or s.attributes.get("restored"):  # (kun ikke udgivet siden starten: en last, planen
                reg.async_remove(e.entity_id)  # lige nu har taget ud – uløseligt, genforsøg – beholdes, ellers blev den slettet og oprettet hver 5. min)


def _egne(reg: er.EntityRegistry, pre: str = "") -> list[er.RegistryEntry]:
    return [e for e in reg.entities.values() if e.platform == DOMAIN and e.domain == "sensor" and (e.unique_id or "").startswith(UID + pre)]


@callback
def fjern(hass: HomeAssistant, pre: str | None = None) -> None:
    """Plan-sensorerne og deres registreringer væk: skift til EMHASS (den udgiver selv de samme navne), eller Wattlas fjernes.
    pre: kun den udgivelses (skånsom ladning slået fra)."""
    if pre is None:
        hass.data.pop(SENSORER, None)
    reg = er.async_get(hass)
    for e in _egne(reg, pre or ""):
        reg.async_remove(e.entity_id)


def opret(hass: HomeAssistant) -> None:
    hass.services.async_register(DOMAIN, "emhass", _kald, supports_response=SupportsResponse.OPTIONAL,
                                 schema=vol.Schema({vol.Required("handling"): vol.In(TIMEOUT_S), vol.Required("data"): dict}))
    from . import kontrol  # (fase 8: planens kørsel – single, som script.emhass_test_helios, der før kaldte tjenesten)

    async def planlaeg(call) -> None:
        await kontrol.koersel(hass, "emhass_test_helios")(hvadhvis=call.data.get("hvadhvis"))
    hass.services.async_register(DOMAIN, "planlaeg", planlaeg, schema=vol.Schema({vol.Optional("hvadhvis"): vol.Any(None, dict)}))
