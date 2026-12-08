"""Wattlas' tal-indstillinger (før input_number i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode

from . import kanalstyring, mellemled_entitet
from .hjaelpere import Hjaelper
from .indstilling import Indstilling, alle, flet_importgraense, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        # indstillingerne + styrekanalens mellemled (fase 7)
        tilfoej(hass, "number", add, lav=lambda: [Tal(h) for h in alle(hass) if h.domaene == "number"] + mellemled_entitet.lav(hass, "number") + kanalstyring.lav(hass, "number"))


class Tal(Indstilling, NumberEntity):
    def __init__(self, h: Hjaelper) -> None:
        super().__init__(h)
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = h.min, h.max, h.step
        self._attr_mode = NumberMode(h.mode)
        self._attr_native_unit_of_measurement = h.enhed

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        try:
            v = float(await self._forrige())
        except (TypeError, ValueError):
            v = None
        # som input_number: en gemt værdi uden for grænserne (eller ingen) giver mindsteværdien – eller indstillingens standard
        self._attr_native_value = v if v is not None and self._h.min <= v <= self._h.max else float(self._h.min if self._h.standard is None else self._h.standard)
        if self.entity_id == "number.wattlas_maks_netimport_w":  # 1.1.5: én importgrænse (indstilling.flet_importgraense)
            self._attr_native_value = float(flet_importgraense(self.hass, self._attr_native_value))
        if self._h.initial is not None:  # som input_number med `initial:` – altid denne værdi efter en genstart (fx "venter på plads" = 0)
            self._attr_native_value = float(self._h.initial)

    async def async_set_native_value(self, value: float) -> None:
        await self._videre(value)
        self._attr_native_value = float(value)
        self.async_write_ha_state()
