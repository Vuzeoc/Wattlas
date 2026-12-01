"""Wattlas – batteri- og solcellestyring med EMHASS.

Denne fil er en lille *stub* (omskrivningen fase 8, wattlas-src/port/NOEDSTOP_PYTHON.md): den indlæser resten af integrationen (kerne.py)
og overlever, hvis den fejler – fx en importfejl efter en opdatering. Så står Wattlas' entiteter ikke, og nødstoppet giver inverteren
tilbage (indtil videre YAML-nødstoppet, wattlas_noedstop.yaml). Kun stabile Home Assistant-API'er her – og intet fra resten af integrationen.
"""
from __future__ import annotations

import importlib
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)
DOMAIN = "wattlas"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_KERNE = f"{DOMAIN}_kerne"  # hass.data: resten af integrationen, når den er indlæst og sat op


def _indlaes_kerne():
    return importlib.import_module(".kerne", __package__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    try:
        kerne = await hass.async_add_import_executor_job(_indlaes_kerne)
        if await kerne.async_setup(hass, config):
            hass.data[_KERNE] = kerne
            return True
        _LOGGER.error("Wattlas kunne ikke sættes op – nødstoppet giver inverteren tilbage")
    except Exception:  # noqa: BLE001 (alt, der stopper resten, skal give inverteren tilbage – stubben bliver stående)
        _LOGGER.exception("Wattlas kunne ikke indlæses – nødstoppet giver inverteren tilbage")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if (kerne := hass.data.get(_KERNE)) is None:
        return True  # (resten kunne ikke indlæses: intet at sætte op – nødstoppet tager sig af inverteren)
    try:
        if await kerne.async_setup_entry(hass, entry):
            return True
        _LOGGER.error("Wattlas' opsætning fejlede – nødstoppet giver inverteren tilbage")
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas kunne ikke sættes op – nødstoppet giver inverteren tilbage")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if (kerne := hass.data.get(_KERNE)) is None:
        return True
    return await kerne.async_unload_entry(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if (kerne := hass.data.get(_KERNE)) is not None:
        await kerne.async_remove_entry(hass, entry)
