"""Wattlas' tidspunkter (før input_datetime med dato og tid i brugerens YAML). Se indstilling.py."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.util import dt as dt_util

from .indstilling import Indstilling, tilfoej


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "datetime", add, Tidspunkt)


class Tidspunkt(Indstilling, DateTimeEntity):
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        v = await self._forrige()
        d = dt_util.parse_datetime(v) if v else None  # input_datetime: "ÅÅÅÅ-MM-DD TT:MM:SS" (lokal tid), egen: ISO med tidszone
        if d is not None and d.tzinfo is None:
            d = d.replace(tzinfo=dt_util.get_default_time_zone())
        # som input_datetime: i dag kl. 00:00, når intet er gemt
        self._attr_native_value = d or dt_util.start_of_local_day()

    @property
    def extra_state_attributes(self) -> dict:
        # som input_datetime: skabelonerne læser state_attr(…, 'timestamp')
        return {"timestamp": self.native_value.timestamp()} if self.native_value else {}

    async def async_set_value(self, value: datetime) -> None:
        await self._videre(value)  # (vinduet før anden genstart: også til den gamle hjælper – audit B8)
        self._attr_native_value = value
        self.async_write_ha_state()
