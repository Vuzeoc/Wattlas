"""Wattlas' valglister (før input_select i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity

from .hjaelpere import Hjaelper
from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "select", add, Valg)


class Valg(Indstilling, SelectEntity):
    def __init__(self, h: Hjaelper) -> None:
        super().__init__(h)
        self._attr_options = list(h.valg)
        self._attr_current_option = h.valg[0]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (v := await self._forrige()) in self._attr_options:  # som input_select: ellers den første
            self._attr_current_option = v

    async def async_select_option(self, option: str) -> None:
        await self._videre(option)
        self._attr_current_option = option
        self.async_write_ha_state()
