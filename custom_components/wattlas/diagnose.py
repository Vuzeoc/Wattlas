"""Diagnosens to lagre som egne sensorer (før: trigger-skabeloner i emhass_diagnose.yaml, omskrivningen fase 3): planarkivet (den seneste
plans input, resultat og indstillinger) og den seneste diagnose (øjebliksbillede + de sidste 8 hændelser). Intet i styringen læser dem.
Som skabelonerne: hændelsens værdier tolkes som et skabelonresultat (tal, lister, ordbøger), og det sidste gendannes ved opstart –
tests/test_planarkiv.py."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

from .strompris import Beskrivelse, Laeser, som_skabelon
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
    await hass.services.async_call("script", "emhass_diagnose_log", {"cause": som_skabelon(aarsag)}, blocking=True)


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
