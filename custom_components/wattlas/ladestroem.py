"""Deyes ladestrøm sænket og sat tilbage (1.1.17, tidligt solsalg – eksperimentel): Deye har ingen "hold batteriet" og ingen nedtælling. Mens solen
sælges, sænkes batteriets højeste ladestrøm til LAV_A i stedet for 0: dør Home Assistant imens, lader batteriet stadig – bare langsomt.

Dit eget tal huskes (BRUGERENS, også på disken og i nødstoppets plan), FØR der skrives. Så længe det er husket, og solen ikke sælges, skrives det
tilbage: straks af tidligtsalg.afgoer, selvforbruget og nedlukningen, ellers af uret her (styringen fra, død regulering, genstart) – og af stubbens
nødstop, når integrationen er død. Det glemmes først, når inverteren viser det BEKRAEFT_S efter skrivningen (Solarman kan vise en ældre læsning).
Har du selv ændret tallet imens, gælder dit."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from . import indstilling, mellemled
from .mellemled_entitet import _ens, modsagt, ordre, overskrevet
from .strompris import Laeser, er_tal, tal

_LOGGER = logging.getLogger(__name__)
BRUGERENS = "text.wattlas_ladestroem_brugerens"  # dit eget tal (husket før første skrivning, glemt når det er sat tilbage)
LAV_A = 10          # ca. 500 W ved 45–58 V (tidligtsalg kræver den spænding: et højvoltbatteri lader med flere kW ved 10 A)
BEKRAEFT_S = 330    # Solarman læser først indstillingerne efter 300 s – til da viser HA bare det, Wattlas selv skrev
IGEN_S = 60         # samme tal skrives højst så tit
UR_S = 30
DATA = "wattlas_ladestroem"  # hass.data: laas, skrevet (tal, tid), tilbage_t


def entitet(hass: HomeAssistant) -> str | None:
    """Inverterens højeste ladestrøm – None: kanalen kan ikke."""
    from . import opsaetning
    d = opsaetning(hass)
    return mellemled.ladestroem(d) if d else None


def husket(hass: HomeAssistant) -> float | None:
    """Dit eget tal, mens Wattlas kan have sænket det (også det gemte, når integrationen er død – nødstoppets plan)."""
    from .batterisalg import _gemt_st
    b = _gemt_st(hass, BRUGERENS)
    return float(b) if er_tal(b) and float(b) > LAV_A else None


def i_plan(hass: HomeAssistant) -> tuple[str, float] | None:
    """Til nødstoppets plan: (entitet, dit eget tal)."""
    e, b = entitet(hass), husket(hass)
    return (e, b) if e and b is not None else None


def tilbage(hass: HomeAssistant) -> bool:
    """Ladestrømmen er bevisligt din igen: skrevet tilbage og vist af inverteren (eller aldrig sænket)."""
    if (p := i_plan(hass)) is None:
        return True
    return "tilbage_t" in hass.data.get(DATA, {}) and _ens(Laeser(hass).st(p[0]), p[1])


async def saet(hass: HomeAssistant, lav: bool) -> bool:
    """Sænk (lav) eller sæt tilbage. Sand = ordren er givet/tallet står. Fejler det, er det husket, og uret prøver igen."""
    d = hass.data.setdefault(DATA, {})
    async with d.setdefault("laas", asyncio.Lock()):
        try:
            return await _saet(hass, d, lav)
        except Exception as e:  # noqa: BLE001 (fx en timeout fra Solarman)
            _LOGGER.warning("Wattlas: batteriets ladestrøm kunne ikke %s: %s", "sænkes" if lav else "sættes tilbage – prøves igen", e)
            return False


async def _saet(hass: HomeAssistant, d: dict, lav: bool) -> bool:
    e, b, L = entitet(hass), husket(hass), Laeser(hass)
    if b is None and not lav:
        return True
    if e is None or not er_tal(L.st(e)):
        return False
    nu, vist = L.nu().timestamp(), L.st(e)
    v = float(vist if (o := overskrevet(hass, e, vist)) is None else o)  # (en ældre læsning er ikke din ændring)
    if b is not None and not _ens(v, LAV_A) and not _ens(v, b):  # du har selv ændret tallet: det er dit nu
        await _glem(hass, d)
        return not lav

    async def skriv(x: float) -> None:
        if (s := d.get("skrevet")) is None or s[0] != x or nu - s[1] >= IGEN_S:
            d["skrevet"] = (x, nu)
            await ordre(hass, e, x, hass.services.async_call("number", "set_value", {"entity_id": e, "value": x}, blocking=True))
    if lav:
        if b is None and not (v > LAV_A >= tal(L.attr(e, "min"), 0) and await _husk(hass, e, v)):
            return False
        d.pop("tilbage_t", None)
        if b is not None and _ens(v, b) and (s := d.get("skrevet")) and s[0] == LAV_A and nu - s[1] >= IGEN_S:
            return False  # du har selv sat dit tal tilbage – eller inverteren tog ikke imod: holdet slutter
        if not _ens(v, LAV_A) or modsagt(hass, e, LAV_A):
            await skriv(LAV_A)
        return True
    if "tilbage_t" not in d or not _ens(v, b) or modsagt(hass, e, b):  # (første gang altid: HA kan vise dit tal fra før)
        d.pop("tilbage_t", None)
        await skriv(b)
        if modsagt(hass, e, b):  # (skrivningen fejlede lige før og prøves først igen om lidt: det viste tal beviser intet)
            return False
        d["tilbage_t"] = nu
    if not (ok := _ens(Laeser(hass).st(e), b)):
        d["tilbage_t"] = nu
    elif nu - d["tilbage_t"] >= BEKRAEFT_S:
        await _glem(hass, d)
    return ok


async def _husk(hass: HomeAssistant, e: str, v: float) -> bool:
    """Husket, læst tilbage, på disken og i nødstoppets plan – ellers sænkes intet."""
    from . import noedstop_plan
    await indstilling.saet(hass, BRUGERENS, f"{v:g}")
    if (lager := hass.data.get(indstilling.LAGER)) is not None:
        await lager[0].async_save(lager[1])
    await noedstop_plan.gem(hass)
    plan = getattr(hass.data.get(noedstop_plan.NS), "plan", None) or {}
    if any(k[2].get("entity_id") == e and k[2].get("value") == v for k in plan.get("inverter") or []):
        return True
    _LOGGER.warning("Wattlas: din egen ladestrøm (%s A) kunne ikke huskes – den sænkes ikke", v)
    await indstilling.saet(hass, BRUGERENS, "")
    return False


async def _glem(hass: HomeAssistant, d: dict) -> None:
    await indstilling.saet(hass, BRUGERENS, "")
    d.pop("tilbage_t", None)
    d.pop("skrevet", None)


def opret(hass: HomeAssistant) -> None:
    """Uret: husket, men solen sælges ikke (reguleringen siger det ikke mere) → dit tal tilbage. Lever, så længe Home Assistant kører."""
    async def ur(_nu=None) -> None:
        from . import tidligtsalg
        from .noedstop_plan import noedstop_aktiv
        if (husket(hass) is not None and not tidligtsalg.aktiv(hass) and not noedstop_aktiv(hass)
                and not hass.data.get(indstilling.FJERNET)):
            await saet(hass, False)
    async_track_time_interval(hass, ur, timedelta(seconds=UR_S))
