"""Benzinprisen til en plug-in-hybrid, hentet hver time hos OK (kan slås fra – så taster brugeren den selv).

Kilde: OK's åbne liste over priserne på deres tankstationer. Benzinselskaberne skal vise dem (prismærkningsbekendtgørelsens § 16 a, fra 2026).
Der sendes intet om huset eller bilen. Mislykkes det, eller ser svaret forkert ud, bliver den seneste pris stående.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from statistics import median
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from . import indstilling
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
URL = "https://mobility-prices.ok.dk/api/v1/fuel-prices"
VARE, MINDST = "Blyfri 95", 50  # så mange stationer skal have prisen (OK har ca. 690)
SPAEND = (8, 25)  # kr./l – uden for det er svaret forkert
PRIS = "number.wattlas_lader_benzinpris"
HENTET = f"{DOMAIN}_benzin_hentet"  # hass.data: den seneste vellykkede hentning
GAMMEL = timedelta(hours=24)


def til(lader: dict) -> bool:
    """Bilen er en plug-in-hybrid, og brugeren har ikke valgt at taste prisen selv."""
    return bool(lader.get("bil_benzin")) and lader.get("bil_benzin_auto") is not False


def status(hass: HomeAssistant, lader: dict) -> str | None:
    """Til kortet: None = brugeren taster selv, "ok" = hentet inden for et døgn, ellers "gammel"."""
    if not til(lader):
        return None
    t = hass.data.get(HENTET)
    return "ok" if t and dt_util.utcnow() - t < GAMMEL else "gammel"


def pris(data: Any) -> float:
    """Den midterste pris på Blyfri 95 (OK har normalt samme pris overalt). ValueError, når svaret ikke kan passe."""
    p = [float(v["price"]) for s in data["items"] for v in s["prices"] if v["product_name"] == VARE]
    if len(p) < MINDST or not all(SPAEND[0] <= x <= SPAEND[1] for x in p):
        raise ValueError("for få priser, eller en urimelig pris")
    return round(median(p), 2)


async def hent(hass: HomeAssistant) -> float | None:
    """Prisen lige nu, eller None, når den ikke kan hentes."""
    try:
        async with async_get_clientsession(hass).get(URL, timeout=aiohttp.ClientTimeout(total=10)) as r:
            r.raise_for_status()
            return pris(await r.json(content_type=None))
    except (TimeoutError, aiohttp.ClientError, AttributeError, KeyError, TypeError, ValueError) as e:
        _LOGGER.info("Wattlas: benzinprisen blev ikke hentet: %s", type(e).__name__)
        return None


async def opdater(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Ved start, hver time, og når bilen er ændret i Konfigurer."""
    if not til(entry.data.get("lader") or {}) or hass.states.get(PRIS) is None:
        return
    p = await hent(hass)
    if p is None or not til(entry.data.get("lader") or {}) or hass.config_entries.async_get_entry(entry.entry_id) is not entry:
        return  # (slået fra, eller Wattlas er fjernet, mens der blev hentet)
    hass.data[HENTET] = dt_util.utcnow()
    if (s := hass.states.get(PRIS)) is None or s.state != str(p):
        await indstilling.saet(hass, PRIS, p)
