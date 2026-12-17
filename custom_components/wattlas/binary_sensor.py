"""Wattlas' binære sensorer (før: binære skabeloner i brugerens YAML). Som HA's skabeloner: genberegnes ved hver ændring af en kilde,
delay_on/delay_off kræver tilstanden uafbrudt i den tid (en ændring tilbage afbryder), og den sidste tilstand gendannes ved opstart."""
from __future__ import annotations


from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from . import selvtjek
from .indstilling import tilfoej
from .sensor import _HA_EGNE, Beregnet, _nye
from .strompris import Laeser


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    if discovery_info is not None:
        tilfoej(hass, "binary_sensor", add, lav=lambda: _nye(hass, "binary_sensor", lambda b: (SelvtjekSensor if b.klasse == "selvtjek" else BinaerSensor)(b)))


class BinaerSensor(Beregnet, BinarySensorEntity, RestoreEntity):
    _forsinket = None
    _sidste: object = ()  # sidst beregnede resultat (() = endnu intet)

    def __init__(self, b) -> None:
        super().__init__(b)
        self._attr_is_on = None

    async def async_added_to_hass(self) -> None:
        if (s := await self.async_get_last_state()) is not None and s.state not in ("unknown", "unavailable"):
            self._attr_is_on = s.state == "on"  # som skabelonen: den sidste tilstand gælder, til en forsinkelse er gået
            # … og egenskaberne: skabelonen gendanner dem, før den regner, så en beregning, der læser sine egne forrige (ferien – `this`), ser dem
            self._attr_extra_state_attributes = {k: v for k, v in s.attributes.items() if k not in _HA_EGNE}
        self.async_on_remove(self._afbryd)
        await super().async_added_to_hass()

    @callback
    def _afbryd(self) -> None:
        if self._forsinket:
            self._forsinket()
            self._forsinket = None

    @callback
    def _beregn(self) -> None:
        try:
            v, attr, ok = self._b.beregn(Laeser(self.hass, getattr(self, "_attr_extra_state_attributes", None)))
        except (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError):  # som en skabelon, der fejler
            v, attr, ok = None, {}, False
        self._attr_extra_state_attributes, self._attr_available = attr, ok
        ny = None if v is None else bool(v)
        if ny == self._sidste:  # som skabelonen: kun et ændret resultat rører forsinkelsen – ellers slog en alarm med en kilde, der ændrer sig hele tiden, aldrig til
            return
        self._sidste = ny
        self._afbryd()
        if ny == self._attr_is_on:
            return
        forsinkelse = self._b.til_s if ny else self._b.fra_s
        if ny is None or not forsinkelse:
            self._attr_is_on = ny
            return

        @callback
        def saet(_nu) -> None:
            self._forsinket = None
            self._attr_is_on = ny
            self.async_write_ha_state()
        self._forsinket = async_call_later(self.hass, forsinkelse, saet)


class SelvtjekSensor(BinaerSensor):
    """1.1.11: regnes én gang i døgnet af recorderens statistik (selvtjek.py); svaret står til næste dag. Uden recorder røres intet."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, selvtjek.SIGNAL, self._eget_valg))

    @callback
    def _eget_valg(self) -> None:
        self._attr_is_on = False
        self._attr_extra_state_attributes = {**(self._attr_extra_state_attributes or {}), "varslet": False, "forklaring": selvtjek.VALGT}
        self.async_write_ha_state()

    @callback
    def _aendret(self, _ev) -> None:
        self.async_schedule_update_ha_state(True)

    async def async_update(self) -> None:
        if (rows := await selvtjek.hent(self.hass)) is None:
            return
        self._attr_is_on, self._attr_extra_state_attributes = selvtjek.selvtjek(Laeser(self.hass), rows)
