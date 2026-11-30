"""Driftsbeskederne i Python (omskrivningen fase 5 – før: automationerne emhass_ui_problem_beskeder og emhass_ui_soc_afvigelse_besked i
emhass_overblik.yaml). En problem-sensor, der går til "on", giver en besked (script.emhass_ui_send_besked: logbog, notifikation og evt.
push); går den fra "on" til "off", kommer "Normal igen", når brugeren vil have det. SOC-afvigelsen har sin egen notifikation, der fjernes
igen. Teksterne er de samme som automationernes – tests/test_statusbeskeder.py."""
from __future__ import annotations

import asyncio

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .strompris import Laeser, som_skabelon
from .udloesere import efter_start

PROBLEMER = tuple(f"binary_sensor.emhass_ui_{n}" for n in ("planfejl", "spaerre", "datafejl", "netbelastning", "temperatur", "inverterfejl",
                                                           "lav_soc", "indstillingsfejl", "lader_ikke", "styrekanalfejl"))
SOC = "binary_sensor.emhass_ui_soc_afvigelse"


def _j(x) -> str:
    return "None" if x is None else str(x)  # (som Jinja skriver None)


async def problem(hass: HomeAssistant, eid: str, problem_: bool) -> None:
    """Automationen emhass_ui_problem_beskeder for én udløsning (problem eller "normal igen")."""
    L = Laeser(hass)
    if not problem_ and L.st("switch.emhass_ui_recovery") != "on":
        return
    navn = _j(L.attr(eid, "friendly_name"))
    tekst = (_j(L.attr(eid, "forklaring")) if problem_ else "Denne advarsel er ikke længere aktiv. Øvrige advarsler kan stadig være aktive.") + (
        f"\nBatteri: {L.st('sensor.emhass_m_battery_soc')} %.\nBatterieffekt: {L.st('sensor.emhass_m_battery_output_w_power')} W (+ afladning / − opladning)."
        f"\nNet: {L.st('sensor.emhass_m_grid_out_total_power')} W.\nTemperatur: {L.st('sensor.emhass_m_battery_temperature')} °C.\nPlan: {L.st('sensor.emhass_ui_drift')}.")
    await hass.services.async_call("script", "emhass_ui_send_besked", {
        "titel": som_skabelon(("Kontrollér: " if problem_ else "Normal igen: ") + navn), "besked": som_skabelon(tekst),
        "tag": som_skabelon(eid.replace("binary_sensor.", ""))}, blocking=True)


async def soc(hass: HomeAssistant) -> None:
    """Automationen emhass_ui_soc_afvigelse_besked."""
    L = Laeser(hass)
    if L.st(SOC) == "on":
        await hass.services.async_call("persistent_notification", "create", {
            "notification_id": "emhass_soc_afvigelse", "title": "EMHASS – batteriets SOC afviger fra energiberegningen",
            "message": som_skabelon(_j(L.attr(SOC, "forklaring")))}, blocking=True)
    elif L.st(SOC) == "off":
        await hass.services.async_call("persistent_notification", "dismiss", {"notification_id": "emhass_soc_afvigelse"}, blocking=True)


def opret(hass: HomeAssistant):
    """Lytter på problem-sensorerne (i rækkefølge, som mode: queued) og SOC-afvigelsen (den nyeste vinder, som mode: restart)."""
    laas, soc_opg = asyncio.Lock(), [None]

    async def koer(eid: str, p: bool) -> None:
        async with laas:
            await problem(hass, eid, p)

    @callback
    def skift(e: Event[EventStateChangedData]) -> None:
        gl, ny = e.data["old_state"], e.data["new_state"]
        g, n = gl.state if gl else None, ny.state if ny else None
        if g != n and (n == "on" or (g == "on" and n == "off")):
            hass.async_create_task(koer(e.data["entity_id"], n == "on"))

    @callback
    def soc_nu(_x=None) -> None:
        if soc_opg[0] is not None and not soc_opg[0].done():
            soc_opg[0].cancel()
        soc_opg[0] = hass.async_create_task(soc(hass))

    @callback
    def soc_skift(e: Event[EventStateChangedData]) -> None:
        gl, ny = e.data["old_state"], e.data["new_state"]
        if (ny.state if ny else None) in ("on", "off") and (gl.state if gl else None) != ny.state:
            soc_nu()

    def tilmeld() -> list:
        soc_nu()  # (udløseren "homeassistant start")
        return [async_track_state_change_event(hass, list(PROBLEMER), skift), async_track_state_change_event(hass, SOC, soc_skift)]
    return efter_start(hass, ("emhass_ui_problem_beskeder", "emhass_ui_soc_afvigelse_besked"), tilmeld)
