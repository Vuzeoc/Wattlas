"""Diagnosens to lagre som egne sensorer (før: trigger-skabeloner i emhass_diagnose.yaml, omskrivningen fase 3): planarkivet (den seneste
plans input, resultat og indstillinger) og den seneste diagnose (øjebliksbillede + de sidste 8 hændelser). Intet i styringen læser dem.
Som skabelonerne: hændelsens værdier tolkes som et skabelonresultat (tal, lister, ordbøger), og det sidste gendannes ved opstart –
tests/test_planarkiv.py."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import orjson

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from .strompris import Beskrivelse, Laeser, er_tal, som_skabelon, tal
from .udloesere import efter_start


def _som(d: Mapping, k: str) -> Any:
    return som_skabelon(str(d[k])) if k in d else ""  # en manglende nøgle giver tom tekst (Jinja's undefined)


def planarkiv(d: Mapping, *_):
    return (str(d["time"]) if "time" in d else ""), {k: _som(d, k) for k in ("input", "output", "settings")}, True


def diagnose_seneste(d: Mapping, L, *_):
    """Hændelsen emhass_diagnose_record (Wattlas' eget script): øjebliksbilledet og et resumé foran de forrige (højst 8; gamle poster med et
    helt øjebliksbillede ryddes væk). Mangler en nøgle, ændres intet (skabelonen ville have skrevet tomme felter)."""
    s = d["snapshot"]
    resume = {"time": s["time"], "cause": d["cause"], "source": s["source"], "plan": s["plan_mode"], "control": s["control_channel"], "alarms": s["alarms"]}
    gamle = [e for e in ((L.forrige or {}).get("seneste_haendelser", []) or []) if "snapshot" not in e]
    return str(s["time"]), {"aarsag": som_skabelon(str(d["cause"])), "snapshot": som_skabelon(str(s)),
                            "seneste_haendelser": som_skabelon(str(([resume] + gamle)[:8]))}, True


SENSORER = (Beskrivelse("emhass_planarkiv", "EMHASS planarkiv", None, planarkiv, (), enhed=None, haendelse="emhass_plan_record"),
            Beskrivelse("emhass_diagnose_seneste", "EMHASS diagnose seneste", None, diagnose_seneste, (), enhed=None, haendelse="emhass_diagnose_record"))


# --- diagnose-loggen (fase 5 – før: automationerne emhass_diagnose_capture og emhass_limit_audit; tests/test_diagnose_log.py) ---
KILDER = tuple(f"binary_sensor.emhass_ui_{n}" for n in ("data_frisk", "beskeddata_ok", "datafejl", "netbelastning", "planfejl", "spaerre", "temperatur",
                                                        "inverterfejl", "lav_soc", "indstillingsfejl", "lader_ikke", "soc_afvigelse")) + (
    "sensor.emhass_maalekilde", "sensor.emhass_planvalg", "binary_sensor.emhass_ui_styrekanalfejl")
GRAENSER = ("sensor.wattlas_maks_ladestroem", "sensor.wattlas_maks_afladestroem")
_FEJL = tuple(e for e in KILDER if e.startswith("binary_sensor.") and not e.endswith(("data_frisk", "beskeddata_ok")))


async def _log(hass: HomeAssistant, aarsag: str) -> None:
    await gem(hass, som_skabelon(aarsag))


# --- wattlas.diagnose (fase 5½ – før: script.emhass_diagnose_log; tests/test_tjenester_diagnose.py) ---
_P = "sensor.emhass_m_"
_KRAEVET = ("load_w_totalpower", "grid_out_total_power", "external_ct_w_l1", "external_ct_w_l2", "external_ct_w_l3")
_MAALT = _KRAEVET + ("battery_soc", "battery_voltage", "battery_output_w_power", "grid_current_v_l1", "grid_current_v_l2", "grid_current_v_l3",
                     "inverter_status", "battery_temperature", "inverter_temperature")
_ALARMER = ("planfejl", "datafejl", "netbelastning", "temperatur", "inverterfejl", "lav_soc", "indstillingsfejl", "lader_ikke", "soc_afvigelse",
            "styrekanalfejl")
_ESU = "sensor.emhass_ui_energi_uden_soc_aendring"


def oejebliksbillede(hass: HomeAssistant) -> dict:
    """Scriptets variabel `snapshot`: målingerne (værdi og alder), styringens grunde til at holde igen, faserne, alarmerne og planen."""
    L, ts = Laeser(hass), dt_util.now().timestamp()
    alder = lambda e, k: round(ts - getattr(e, k).timestamp(), 1) if e is not None else None  # noqa: E731
    grunde, maalt = [], {}
    for n in _MAALT:
        e, v = hass.states.get(_P + n), L.st(_P + n)
        maalt[n] = {"value": v, "reported_s": alder(e, "last_reported"), "changed_s": alder(e, "last_changed")}
        if n in _KRAEVET and not er_tal(v):
            grunde.append(f"{n}: ikke numerisk ({v})")
    if not er_tal(L.st(_P + "battery_output_w_power")):
        grunde.append("Batterieffekt ikke numerisk")
    if L.st("binary_sensor.emhass_ui_beskeddata_ok") != "on":
        grunde.append(f"beskeddata_ok={L.st('binary_sensor.emhass_ui_beskeddata_ok')}")
    for i in (1, 2, 3):
        if (v := tal(L.st(f"{_P}grid_current_v_l{i}"))) is None or not 210 <= v <= 250:
            grunde.append(f"L{i}: spænding uden for 210–250 V")
    raa = hjaelper = tal(L.st(_P + "battery_soc"))  # (scriptet læste den samme sensor to gange)
    if raa is None or not 0 <= raa <= 100:
        grunde.append("Original SOC uden for 0–100 %")
    if hjaelper is None or not 0 <= hjaelper <= 100:
        grunde.append("SOC-hjælper uden for 0–100 %")
    if raa is not None and hjaelper is not None and abs(raa - hjaelper) >= 0.1:
        grunde.append(f"SOC original/hjælper afviger: {raa} / {hjaelper}")
    if (v := tal(L.st(_P + "battery_voltage"))) is None or not 45 <= v <= 58:
        grunde.append(f"Batterispænding uden for 45–58 V: {v}")
    if L.st(_P + "inverter_status") != "Normal":
        grunde.append(f"Inverterstatus: {L.st(_P + 'inverter_status')}")
    faser = {}
    for i in (1, 2, 3):
        w, v = tal(L.st(f"{_P}external_ct_w_l{i}")), tal(L.st(f"{_P}grid_current_v_l{i}"))
        faser[f"L{i}"] = round(w / v, 2) if w is not None and v is not None and v > 0 else None
    return {"source": L.st("sensor.emhass_maalekilde"), "raw_reported": L.attr("sensor.emhass_maalekilde", "raw_reported"),
            "control_channel": L.st("binary_sensor.emhass_styrekanal_ok"), "plan_mode": L.st("sensor.emhass_planvalg"), "time": L.nu().isoformat(),
            "control": L.st("binary_sensor.emhass_ui_data_frisk"), "control_reasons": grunde, "readings": maalt, "soc_helper": L.st(_P + "battery_soc"),
            "watt_soc": {"energy_kwh": L.st(_ESU), "reported_s": alder(hass.states.get(_ESU), "last_reported"), "mistanke": L.attr(_ESU, "mistanke"),
                         "gyldig": L.attr(_ESU, "gyldig"), "anchor_soc": L.attr(_ESU, "soc"), "previous_watt": L.attr(_ESU, "watt"),
                         "sample_time": L.attr(_ESU, "tid")},
            "phases_w_div_v": faser, "alarms": {a: L.st(f"binary_sensor.emhass_ui_{a}") for a in _ALARMER},
            "active": L.st("switch.emhass_styring_aktiv"), "plan_fresh": L.st("binary_sensor.emhass_ui_plan_frisk"),
            "plan_battery_w": L.st("input_number.emhass_plan_batteri_w"), "grid_charge": L.st("switch.wattlas_netladning"),
            "period_soc": L.st("sensor.emhass_ui_periode_soc"), "period_power": L.st("sensor.emhass_ui_periode_effekt")}


async def gem(hass: HomeAssistant, aarsag: Any = "Manuel diagnose") -> None:
    """script.emhass_diagnose_log: øjebliksbilledet som hændelsen emhass_diagnose_record (sensoren diagnose_seneste) og en
    linje i loggen. Som i scriptet tolkes værdierne igen som et skabelonresultat, og loglinjen er HA's to_json (orjson, kompakt)."""
    snapshot, aarsag = som_skabelon(str(oejebliksbillede(hass))), som_skabelon(str(aarsag))  # (intet venter før hændelsen: ingen kø nødvendig)
    hass.bus.async_fire("emhass_diagnose_record", {"cause": som_skabelon(str(aarsag)), "snapshot": som_skabelon(str(snapshot))})
    linje = orjson.dumps({"cause": aarsag, "snapshot": snapshot}, option=orjson.OPT_PASSTHROUGH_DATACLASS | orjson.OPT_PASSTHROUGH_DATETIME
                         | orjson.OPT_NON_STR_KEYS).decode("utf-8")
    await hass.services.async_call("system_log", "write", {"level": "info", "logger": "emhass.diagnose",
                                                           "message": som_skabelon(f"EMHASS_DIAG {linje}")}, blocking=True)


async def diagnose_proeve(hass: HomeAssistant) -> None:
    """Fem-minutters-prøven: kun mens Wattlas styrer og noget er galt (data ikke friske eller en alarm)."""
    L = Laeser(hass)
    if L.st("switch.emhass_styring_aktiv") == "on" and (L.st(KILDER[0]) != "on" or any(L.st(e) == "on" for e in _FEJL)):
        await _log(hass, "Fem-minutters prøve under fejl")


def _graense(e) -> str:
    """Som skabelonens dict(...) | to_json (kompakt, uden ASCII-omskrivning)."""
    import json
    gl, ny = e.data["old_state"], e.data["new_state"]
    return json.dumps({"entity": e.data["entity_id"], "old": gl.state if gl else None, "new": ny.state if ny else None,
                       "context": ny.context.id if ny else None, "user": ny.context.user_id if ny else None,
                       "parent": ny.context.parent_id if ny else None}, ensure_ascii=False, separators=(",", ":"))


def opret_log(hass: HomeAssistant):
    """Skift i kilderne og batterigrænserne logges i rækkefølge (mode: queued), og prøven hvert 5. min (kl. xx:x0:15 og xx:x5:15)."""
    import asyncio
    laas = asyncio.Lock()

    async def koer(job) -> None:
        async with laas:
            await job

    @callback
    def kilde(e) -> None:
        gl, ny = e.data["old_state"], e.data["new_state"]
        g, n = gl.state if gl else None, ny.state if ny else None
        if g != n:
            hass.async_create_task(koer(_log(hass, f"{e.data['entity_id']}: {g if gl else 'ingen'} -> {n if ny else 'ingen'}")))

    @callback
    def graense(e) -> None:
        hass.async_create_task(koer(hass.services.async_call("system_log", "write", {
            "level": "warning", "logger": "emhass.limit_audit", "message": som_skabelon(_graense(e))}, blocking=True)))

    @callback
    def proeve(_nu) -> None:
        hass.async_create_task(koer(diagnose_proeve(hass)))

    def tilmeld() -> list:
        return [async_track_state_change_event(hass, KILDER, kilde), async_track_state_change_event(hass, GRAENSER, graense),
                async_track_time_change(hass, proeve, minute=list(range(0, 60, 5)), second=15)]
    return efter_start(hass, ("emhass_diagnose_capture", "emhass_limit_audit"), tilmeld)
