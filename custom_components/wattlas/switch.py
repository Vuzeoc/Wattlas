"""Wattlas' til/fra-indstillinger (før input_boolean i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity

from . import kanalstyring, mellemled_entitet
from .indstilling import Indstilling, alle, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        # indstillingerne + styrekanalens mellemled (fase 7: Deye-familien og SunMate – de øvrige kanalers står i YAML)
        tilfoej(hass, "switch", add, lav=lambda: [Kontakt(h) for h in alle(hass) if h.domaene == "switch"] + mellemled_entitet.lav(hass, "switch") + kanalstyring.lav(hass, "switch"))


class Kontakt(Indstilling, SwitchEntity):
    _attr_is_on = False

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_id == "switch.wattlas_batterisalg":  # 1.1.0: kortet viser indstillingen kun, når arbejdstilstanden har salgsvalget (K10 5/12)
            from .batterisalg import navne
            a = navne(self.hass)  # (1.1.1: salgsvalget er kanalens – "Export First" på Solarman, "Selling first" på ESPHome, "0" på SunMate)
            return {"arbejdstilstand": a.entitet if a else None, "salgsvalg": a.salg if a else None}
        if self.entity_id == "switch.wattlas_tidligt_solsalg":  # 1.1.17: kortet viser den kun på en kanal, der kan
            from .tidligtsalg import kan
            return {"kan": kan(self.hass)}
        return None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # som input_boolean: en startværdi (`initial`) gælder ved hver start, ellers den gemte – og er intet gemt, `standard` (ellers fra)
        self._attr_is_on = self._h.initial if self._h.initial is not None else (await self._forrige() or ("on" if self._h.standard else "off")) == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._videre(True)
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._videre(False)
        self._attr_is_on = False
        self.async_write_ha_state()
