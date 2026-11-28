"""Wattlas' til/fra-indstillinger (før input_boolean i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity

from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "switch", add, Kontakt)


class Kontakt(Indstilling, SwitchEntity):
    _attr_is_on = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._attr_is_on = await self._forrige() == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()
