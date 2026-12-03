"""Wattlas' tekst-indstillinger (før input_text i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from homeassistant.components.text import TextEntity

from .hjaelpere import Hjaelper
from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "text", add, Tekst)


class Tekst(Indstilling, TextEntity):
    def __init__(self, h: Hjaelper) -> None:
        super().__init__(h)
        self._attr_native_min, self._attr_native_max = int(h.min), int(h.max)
        self._attr_native_value = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        v = await self._forrige()
        if v is not None and self._h.min <= len(v) <= self._h.max:  # som input_text: ellers ingen værdi ("unknown")
            self._attr_native_value = v

    async def async_set_value(self, value: str) -> None:
        await self._videre(value)
        self._attr_native_value = value
        self.async_write_ha_state()
