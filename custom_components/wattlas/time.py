"""Wattlas' klokkeslæt-indstillinger (før input_datetime med kun tid i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.util import dt as dt_util

from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "time", add, Klokkeslaet)


class Klokkeslaet(Indstilling, TimeEntity):
    def __init__(self, h) -> None:
        super().__init__(h)
        self._attr_native_value = time(int(h.standard or 0))  # som input_datetime: 00:00:00, når intet er gemt

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (v := await self._forrige()) is not None and (t := dt_util.parse_time(v)) is not None:
            self._attr_native_value = t

    async def async_set_value(self, value: time) -> None:
        await self._videre(value)  # (vinduet før anden genstart: også til den gamle hjælper – audit B8)
        self._attr_native_value = value
        self.async_write_ha_state()
