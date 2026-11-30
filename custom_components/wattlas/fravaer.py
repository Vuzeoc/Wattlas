"""Hvornår den sidste gik (omskrivningen fase 5 – før: automationen wattlas_alle_vaek i wattlas_ferie.yaml). Personernes last_changed
nulstilles ved hver genstart, så "ingen hjemme i et døgn" (regler.py) regnes fra input_datetime.wattlas_alle_vaek_siden: sættes, når den
sidste kendte person går, og nulstilles, når nogen kommer hjem (og ved start, hvis nogen er hjemme). Som skabelon-udløserne: kun ved
skift fra falsk til sand. tests/test_fravaer.py."""
from __future__ import annotations

import asyncio

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .udloesere import efter_start

SIDEN = "input_datetime.wattlas_alle_vaek_siden"


def _tilstand(hass: HomeAssistant) -> tuple[bool, bool]:
    """(alle væk, nogen hjemme) – som automationens to skabeloner."""
    p = hass.states.async_all("person")
    hjemme = any(s.state == "home" for s in p)
    return any(s.state not in ("unknown", "unavailable") for s in p) and not hjemme, hjemme


async def trin(hass: HomeAssistant, udloeser: str) -> None:
    """Automationens handlinger for udløseren "vaek" eller "hjemme"."""
    if udloeser == "vaek" and ((s := hass.states.get(SIDEN)) is None or (s.attributes.get("timestamp") or 0) <= 0):
        await hass.services.async_call("input_datetime", "set_datetime", {"entity_id": SIDEN, "timestamp": dt_util.now().timestamp()}, blocking=True)
    elif _tilstand(hass)[1]:
        await hass.services.async_call("input_datetime", "set_datetime", {"entity_id": SIDEN, "timestamp": 0}, blocking=True)


def opret(hass: HomeAssistant):
    """Lytter på personerne fra HA er startet (i rækkefølge, som mode: queued). Giver en afmelding tilbage."""
    laas = asyncio.Lock()

    async def koer(udloeser: str) -> None:
        async with laas:
            await trin(hass, udloeser)

    def tilmeld() -> list:
        forrige = list(_tilstand(hass))

        @callback
        def skift(_e: Event) -> None:
            nu = _tilstand(hass)
            for i, navn in enumerate(("vaek", "hjemme")):
                if nu[i] and not forrige[i]:
                    hass.async_create_task(koer(navn))
                forrige[i] = nu[i]

        @callback
        def person(d) -> bool:
            return d["entity_id"].startswith("person.")
        hass.async_create_task(koer("hjemme"))  # (udløseren "homeassistant start")
        return [hass.bus.async_listen(EVENT_STATE_CHANGED, skift, event_filter=person)]
    return efter_start(hass, ("wattlas_alle_vaek",), tilmeld)
