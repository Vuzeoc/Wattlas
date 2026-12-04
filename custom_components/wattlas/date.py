"""Wattlas' datoer (før input_datetime med kun dato i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.util import dt as dt_util

from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "date", add, Dato)


class Dato(Indstilling, DateEntity):
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        v = await self._forrige()
        # som input_datetime: i dag, når intet er gemt
        self._attr_native_value = (dt_util.parse_date(v[:10]) if v else None) or dt_util.now().date()

    async def async_set_value(self, value: date) -> None:
        await self._videre(value)  # (vinduet før anden genstart: også til den gamle hjælper – audit B8)
        self._attr_native_value = value
        self.async_write_ha_state()
