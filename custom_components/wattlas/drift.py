"""Driftens udløsere i Python (omskrivningen fase 6 – før: automationer i emhass_forbindelse.yaml og wattlas_styring.yaml): reguleringen hvert
30. s, genberegningen hvert 5. min, den automatiske genoptagelse, solsalget efter salgsprisen og tilsidesættelsens udløb. De kalder de samme
"scripts" som før (emhass_reguler, emhass_test_helios, emhass_genoptag – fase 8: kontrol.py, eller de gamle YAML-scripts, mens de kører).
Er integrationen død, giver stubbens nødstop inverteren tilbage. Facit: tests/tvilling/drift_fase6.yaml, tvilling: tests/test_drift.py."""
from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceNotFound
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from . import indstilling, kontrol
from .inddata import ts_gaelder
from .kilder import as_timestamp
from .noedstop_plan import noedstop_aktiv
from .mellemled_entitet import modsagt
from .strompris import Laeser, er_tal, logbog, som_skabelon, tal
from .udloesere import efter_start

_LOGGER = logging.getLogger(__name__)
GAMLE = ("emhass_reguler_periodisk", "emhass_genberegn", "emhass_automatisk_genoptagelse", "emhass_solsalg_efter_netto_salgspris",
         "wattlas_tilsidesaettelse_udloeb")
SOLSALG, TS, TS_TIL = "switch.wattlas_solsalg", "select.wattlas_tilsidesaettelse", "datetime.wattlas_tilsidesaet_til"
SOLSALG_KILDER = ("sensor.emhass_ui_salgspris", "switch.emhass_styring_aktiv", "switch.emhass_har_overtaget", "switch.emhass_opstart_klar",
                  "binary_sensor.emhass_styrekanal_ok", SOLSALG, "binary_sensor.wattlas_solsalg_stoppet", "sensor.wattlas_aktiv_regel")


def _klar(L: Laeser) -> bool:
    """Reguleringens og genberegningens betingelser: opstarten er klar, styringen er slået til, og start-scriptet kører ikke."""
    return L.st("switch.emhass_opstart_klar") == "on" and L.st("switch.emhass_styring_aktiv") == "on" and L.st("script.emhass_start") == "off"


async def reguler(hass: HomeAssistant) -> None:
    """emhass_reguler_periodisk (hvert 30. s)."""
    if _klar(Laeser(hass)) and not noedstop_aktiv(hass):  # (også her: en halvt opsat kerne skriver ikke imod nødstoppet)
        await kontrol.kald(hass, "emhass_reguler")


async def genberegn(hass: HomeAssistant) -> None:
    """emhass_genberegn (hvert 5. min): ny plan (en fejl i planen stopper ikke reguleringen), så regulering. Bevidst forskel: også en
    skabelon- eller betingelsesfejl i planen lader reguleringen køre videre (scriptets continue_on_error stoppede dér) – den sikre vej."""
    if not _klar(Laeser(hass)):
        return
    try:
        await kontrol.kald(hass, "emhass_test_helios")
    except ServiceNotFound:
        raise  # (scriptets continue_on_error tog heller ikke en manglende tjeneste)
    except HomeAssistantError as e:
        _LOGGER.warning("Wattlas: genberegningen fejlede (reguleringen kører videre): %s", e)
    await kontrol.kald(hass, "emhass_reguler")


async def genoptag(hass: HomeAssistant) -> None:
    """emhass_automatisk_genoptagelse (hvert minut og ved start): genoptag, mens styringen er slået til, og opstarten ikke er klar. Bevidst
    forskel (fund 22/36): også når opstarten er klar, men Wattlas hverken har overtaget eller er i skygge – fx efter nødstoppet og en vellykket
    "Genindlæs", eller "har overtaget" slukket udefra. Ellers styrede intet (reguleringen kræver det ene af de to) – uden besked."""
    L = Laeser(hass)
    if hass.data.get(kontrol.DEAKTIVERET) or hass.data.get(kontrol.NEDGRADERET):  # (deaktiveret/ældre version hentet: overtager ikke – audit B5, 4/12 B3)
        return
    if L.st("switch.emhass_styring_aktiv") == "on" and L.st("script.emhass_genoptag") == "off" and (
            L.st("switch.emhass_opstart_klar") == "off" or (L.st("switch.emhass_har_overtaget") == "off" and L.st("switch.wattlas_skygge") == "off")):
        await kontrol.kald(hass, "emhass_genoptag")


async def solsalg(hass: HomeAssistant) -> None:
    """emhass_solsalg_efter_netto_salgspris: solsalg kun ved positiv salgspris (og ikke stoppet af brugeren eller en regel). I skygge skrives
    intet – det meldes som en skygge-hændelse."""
    L = Laeser(hass)
    st = L.st
    if not ((st("binary_sensor.wattlas_konfigureret") == "on" or st("switch.emhass_har_overtaget") == "on") and st("switch.emhass_styring_aktiv") == "on"
            and (st("switch.emhass_har_overtaget") == "on" or st("switch.wattlas_skygge") == "on") and st("switch.emhass_opstart_klar") == "on"
            and st("binary_sensor.emhass_styrekanal_ok") == "on" and st(SOLSALG) in ("on", "off")):
        return
    pris = som_skabelon(st("sensor.emhass_ui_salgspris"))
    tilladt = (er_tal(pris) and tal(pris, 0) > 0 and st("binary_sensor.wattlas_solsalg_stoppet") != "on" and st("sensor.wattlas_aktiv_regel") != "solsalg_stop")
    oensket = "on" if tilladt else "off"
    if st(SOLSALG) == oensket and not modsagt(hass, SOLSALG, oensket):
        return
    if st("switch.wattlas_skygge") == "on" and st("switch.emhass_har_overtaget") != "on":
        if (L.attr("sensor.wattlas_skygge", "ville") or {}).get(SOLSALG) != oensket:
            hass.bus.async_fire("wattlas_skygge", {"entitet": SOLSALG, "vaerdi": oensket})
        return  # (Skygge – solsalget styres ikke)
    await hass.services.async_call("system_log", "write", {"level": "info", "logger": "emhass.solsalg",
                                                           "message": som_skabelon(f"EMHASS anmoder om Solar sell={oensket}; salgspris={pris} DKK/kWh.")}, blocking=True)
    await hass.services.async_call("switch", "turn_on" if tilladt else "turn_off", {"entity_id": [SOLSALG]}, blocking=True)  # (target: som en liste)


def _udloebet(L: Laeser) -> bool:
    # (ukendt: intet at sætte tilbage. Audit 6/12: også et udløb mere end 24 timer ude – sat direkte på entiteten – er "udløbet")
    return L.st(TS) not in ("ingen", "unknown", "unavailable") and not ts_gaelder(L.st(TS_TIL), dt_util.now().timestamp())


async def udloeb(hass: HomeAssistant) -> None:
    """wattlas_tilsidesaettelse_udloeb: tilsidesættelsen tilbage til "ingen", når tiden er gået (også efter genstart). Bevidst forskel:
    lykkedes det ikke, prøves der igen næste minut (skabelon-udløseren fyrede kun ved skiftet)."""
    L = Laeser(hass)
    if not _udloebet(L):
        return
    for_langt = as_timestamp(L.st(TS_TIL), 0) > dt_util.now().timestamp()
    await indstilling.saet(hass, TS, "ingen")
    await logbog(hass, {"name": "Wattlas", "entity_id": indstilling.eid(hass, TS), "message": (
        "tilsidesættelsen rækker mere end 24 timer frem og er stoppet – følger planen igen" if for_langt
        else "tilsidesættelse udløbet – følger planen igen")})


def opret(hass: HomeAssistant):
    """Udløserne som automationernes (time_pattern, tilstandsskift, HA-start), hver med mode single: kører den, springes udløsningen over."""
    koerer: set[str] = set()

    def enkelt(navn, f):
        @callback
        def udloes(*_a) -> None:
            # (HA lukker / en halvt opsat kerne: ingen skrivninger imod nødstoppet / fjernet: entiteterne er væk til genstarten)
            if navn in koerer or hass.is_stopping or noedstop_aktiv(hass) or hass.data.get(indstilling.FJERNET):
                return
            koerer.add(navn)

            async def job() -> None:
                try:
                    await f(hass)
                except HomeAssistantError as e:
                    _LOGGER.warning("Wattlas: %s fejlede: %s", navn, e)
                finally:
                    koerer.discard(navn)
            hass.async_create_task(job(), f"wattlas_{navn}")
        return udloes

    def tilmeld() -> list:
        r, g, o, s, u = (enkelt("reguler", reguler), enkelt("genberegn", genberegn), enkelt("genoptag", genoptag), enkelt("solsalg", solsalg),
                         enkelt("udloeb", udloeb))
        o(); u()  # (HA er startet: som automationernes "homeassistant start")
        return [async_track_time_change(hass, r, second=[0, 30]),
                async_track_time_change(hass, g, minute=list(range(0, 60, 5)), second=10),
                async_track_time_change(hass, o, second=20),
                async_track_time_change(hass, s, second=[0, 30]), async_track_state_change_event(hass, indstilling.med_gamle(SOLSALG_KILDER), s),
                async_track_time_change(hass, u, second=0), async_track_state_change_event(hass, indstilling.med_gamle((TS, TS_TIL)), u)]
    return efter_start(hass, GAMLE, tilmeld)
