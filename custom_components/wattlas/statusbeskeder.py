"""Driftsbeskederne i Python (omskrivningen fase 5 – før: automationerne emhass_ui_problem_beskeder og emhass_ui_soc_afvigelse_besked i
emhass_overblik.yaml). En problem-sensor, der går til "on", giver en besked (tjenester.send_besked: logbog, notifikation og evt.
push); går den fra "on" til "off", kommer "Normal igen", når brugeren vil have det. SOC-afvigelsen har sin egen notifikation, der fjernes
igen. Svarer inverteren ikke i 10 min, kommer en besked – og igen, når den er tilbage (automationen deye_forbindelse_tabt i
energi_okonomi.yaml). Teksterne er de samme som automationernes – tests/test_statusbeskeder.py og tests/test_forbindelse.py."""
from __future__ import annotations

import asyncio

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .selvtjek import IKKE_TJEKKET
from .strompris import Laeser, i_skygge, som_skabelon
from .tjenester import send_besked
from .udloesere import efter_start

PROBLEMER = tuple(f"binary_sensor.emhass_ui_{n}" for n in ("planfejl", "spaerre", "datafejl", "netbelastning", "temperatur", "inverterfejl",
                                                           "lav_soc", "indstillingsfejl", "lader_ikke", "styrekanalfejl",
                                                           "fase_advarsel", "elmaaler_fejl", "ikke_givet_tilbage", "fase_frossen", "batterirum_kold", "selvtjek"))  # (faseværnet: kun med elmåler)
TILBAGE = "binary_sensor.emhass_ui_ikke_givet_tilbage"
SOC = "binary_sensor.emhass_ui_soc_afvigelse"
KANALFEJL, SKYGGE = "binary_sensor.emhass_ui_styrekanalfejl", "switch.wattlas_skygge"


def _j(x) -> str:
    return "None" if x is None else str(x)  # (som Jinja skriver None)


def staar_stadig(L: Laeser, eid: str) -> bool:
    """Advarslen er gået fra, men det er ikke "Normal igen": inverteren er ikke givet tilbage (advarslen gik kun fra, fordi styringen blev slået fra – A5. Også
    før TILBAGE selv er slået til: de andre går fra efter 60 s, den til efter 120 s), eller selvtjekket kunne ikke tjekke (fx ferie)."""
    ikke_tilbage = eid != TILBAGE and (L.st(TILBAGE) == "on" or (L.st("switch.emhass_styring_aktiv") == "off" and L.st("switch.emhass_har_overtaget") == "on"))
    return ikke_tilbage or str(L.attr(eid, "forklaring") or "").startswith(IKKE_TJEKKET)


async def problem(hass: HomeAssistant, eid: str, problem_: bool) -> None:
    """Automationen emhass_ui_problem_beskeder for én udløsning (problem eller "normal igen")."""
    L = Laeser(hass)
    if eid == KANALFEJL and i_skygge(L):  # 1.1.11: i skygge skriver Wattlas intet – beskeden kommer, når skygge slås fra (opret)
        return
    if not problem_ and (L.st("switch.emhass_ui_recovery") != "on" or staar_stadig(L, eid)):
        return
    navn = _j(L.attr(eid, "friendly_name"))
    tekst = (_j(L.attr(eid, "forklaring")) if problem_ else "Denne advarsel er ikke længere aktiv. Øvrige advarsler kan stadig være aktive.") + (
        f"\nBatteri: {L.st('sensor.emhass_m_battery_soc')} %.\nBatterieffekt: {L.st('sensor.emhass_m_battery_output_w_power')} W (+ afladning / − opladning)."
        f"\nNet: {L.st('sensor.emhass_m_grid_out_total_power')} W.\nTemperatur: {L.st('sensor.emhass_m_battery_temperature')} °C.\nPlan: {L.st('sensor.emhass_ui_drift')}.")
    await send_besked(hass, som_skabelon(("Kontrollér: " if problem_ else "Normal igen: ") + navn), som_skabelon(tekst),
                      som_skabelon(eid.replace("binary_sensor.", "")))


async def soc(hass: HomeAssistant) -> None:
    """Automationen emhass_ui_soc_afvigelse_besked."""
    L = Laeser(hass)
    if L.st(SOC) == "on":
        await hass.services.async_call("persistent_notification", "create", {
            "notification_id": "emhass_soc_afvigelse", "title": "EMHASS – batteriets SOC afviger fra energiberegningen",
            "message": som_skabelon(_j(L.attr(SOC, "forklaring")))}, blocking=True)
    elif L.st(SOC) == "off":
        await hass.services.async_call("persistent_notification", "dismiss", {"notification_id": "emhass_soc_afvigelse"}, blocking=True)


FORBINDELSE, VENT_S, UDE = "binary_sensor.wattlas_forbindelse", 600, ("off", "unavailable")


async def forbindelse(hass: HomeAssistant, ned: bool, fra_aendret) -> None:
    """Automationen deye_forbindelse_tabt: "ned" efter 10 min uden svar; "op" kun efter et udfald på mindst 10 min (korte udfald ignoreres)."""
    s = (dt_util.now() - fra_aendret).total_seconds() if fra_aendret is not None else dt_util.now().timestamp()
    if not ned and s < 600:
        return
    await send_besked(
        hass, "Wattlas: inverteren svarer ikke" if ned else "Wattlas: inverteren er tilbage",
        ("Home Assistant har ikke haft forbindelse til inverteren i 10 min. Målinger, besparelsesregnskab og EMHASS-styring står stille. "
         "Tjek loggeren og wifi.") if ned else f"Forbindelsen til inverteren er tilbage efter {int(round(s / 60))} min.",
        "deye_forbindelse")


def opret_forbindelse(hass: HomeAssistant):
    """Som automationens to state-udløsere (ned: samme værdi i 10 min; op: fra off/unavailable til on), i rækkefølge (mode: queued)."""
    laas, venter = asyncio.Lock(), [None]

    async def koer(ned: bool, fra) -> None:
        async with laas:
            await forbindelse(hass, ned, fra)

    @callback
    def skift(e: Event[EventStateChangedData]) -> None:
        gl, ny = e.data["old_state"], e.data["new_state"]
        g, n = gl.state if gl else None, ny.state if ny else None
        if g == n:
            return
        if venter[0] is not None:  # (værdien skiftede: nedtællingen gælder ikke mere)
            venter[0]()
            venter[0] = None
        if n in UDE:
            fra = ny.last_changed

            @callback
            def ned(_t) -> None:
                venter[0] = None
                hass.async_create_task(koer(True, fra))
            venter[0] = async_call_later(hass, VENT_S, ned)
        if g in UDE and n == "on":
            hass.async_create_task(koer(False, gl.last_changed))

    def tilmeld() -> list:
        @callback
        def stop() -> None:
            if venter[0] is not None:
                venter[0]()
        return [async_track_state_change_event(hass, FORBINDELSE, skift), stop]
    return efter_start(hass, ("deye_forbindelse_tabt",), tilmeld)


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
    def skygge_fra(e: Event[EventStateChangedData]) -> None:
        """Skygge slås fra, mens styrekanalen ikke er klar: advarslen var tavs i skygge og skifter ikke igen – den sendes nu."""
        gl, ny, k = e.data["old_state"], e.data["new_state"], hass.states.get(KANALFEJL)
        if gl is not None and gl.state == "on" and ny is not None and ny.state == "off" and k is not None and k.state == "on":
            hass.async_create_task(koer(KANALFEJL, True))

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
        return [async_track_state_change_event(hass, list(PROBLEMER), skift), async_track_state_change_event(hass, SKYGGE, skygge_fra),
                async_track_state_change_event(hass, SOC, soc_skift)]
    return efter_start(hass, ("emhass_ui_problem_beskeder", "emhass_ui_soc_afvigelse_besked"), tilmeld)
