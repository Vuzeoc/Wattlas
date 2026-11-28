"""Wattlas' egne sensorer (omskrivningen: det, der før var skabeloner i brugerens YAML). Genberegnes, når en kilde ændrer sig – som en skabelon."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import Event, HomeAssistant, callback, valid_entity_id
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

import logging

from . import beskeder, fasevagt, inddata, kilder, noedstop, okonomi, overblik, plan, prognoser, regler, strompris
from .indstilling import tilfoej
from .const import DOMAIN
from .strompris import Beskrivelse, Laeser

_LOGGER = logging.getLogger(__name__)
SENSORER: tuple[Beskrivelse, ...] = strompris.SENSORER + okonomi.SENSORER + overblik.SENSORER + beskeder.SENSORER + noedstop.SENSORER + kilder.SENSORER + inddata.SENSORER + plan.SENSORER + fasevagt.SENSORER + regler.SENSORER + prognoser.SENSORER  # alle (også binære)


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    """Som indstillingerne: lever, så længe HA kører – styringen og nødstoppet (YAML) læser sensorerne (se indstilling.py)."""
    if discovery_info is not None:
        tilfoej(hass, "sensor", add, lav=lambda: _nye(hass))


def _nye(hass: HomeAssistant, domaene: str = "sensor", klasse=None) -> list:
    reg = er.async_get(hass)

    def optaget(b: Beskrivelse) -> bool:
        """Navnet bruges af en anden integration (typisk den gamle skabelon, som stadig kører indtil genstarten): så venter Wattlas' sensor
        – ellers fik den et andet navn ("_2"), og brugerens historik og automationer pegede på den forkerte."""
        e = reg.async_get(f"{b.domaene}.{b.noegle}")
        return e is not None and e.platform != DOMAIN
    mine = [b for b in SENSORER if b.domaene == domaene]
    venter = [b.noegle for b in mine if optaget(b)]
    if venter:
        _LOGGER.warning("Wattlas: %s kommer først efter genstarten (de gamle skabeloner kører stadig)", ", ".join(venter))
    return [(klasse or BeregnetSensor)(b) for b in mine if b.noegle not in venter]


class Beregnet:
    """Fælles for sensor og binary_sensor: beskrivelsen, samme entity_id som skabelonen, genberegning ved kildeændring (og hvert minut)."""
    _attr_should_poll = False

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id = b.noegle
        self._attr_name = b.navn
        self._attr_icon = b.ikon
        self._attr_device_class = b.device_class
        self.entity_id = f"{b.domaene}.{b.noegle}"  # samme entity_id som den gamle skabelon: historik, statistik og brugerens automationer bevares

    _lytter = None
    _kilder: tuple = ()

    @callback
    def _abonner(self) -> None:
        """Kilderne kan afhænge af en indstilling (fx hvilken temperatursensor der læses): som en skabelon følges de nye."""
        k = tuple(self._b.kilder(Laeser(self.hass))) if callable(self._b.kilder) else tuple(self._b.kilder)
        k = tuple(e for e in k if valid_entity_id(e))  # en indstilling kan stå tom eller på "unknown"
        if k == self._kilder and self._lytter:
            return
        if self._lytter:
            self._lytter()
        self._kilder, self._lytter = k, async_track_state_change_event(self.hass, list(k), self._aendret)

    @callback
    def _stop(self) -> None:
        if self._lytter:
            self._lytter()
            self._lytter = None

    async def async_added_to_hass(self) -> None:
        self._abonner()
        self.async_on_remove(self._stop)
        if self._b.minut:
            self.async_on_remove(async_track_time_change(self.hass, self._aendret, second=0))
        self._beregn()

    async def async_update(self) -> None:
        """homeassistant.update_entity genberegner (som for en skabelon)."""
        self._abonner()
        self._beregn()

    def _spor(self) -> tuple:
        return (self._attr_available, self._attr_extra_state_attributes, getattr(self, "_attr_native_value", None), getattr(self, "_attr_is_on", None))

    @callback
    def _aendret(self, _ev: Event) -> None:
        foer = self._spor()
        self._abonner()
        self._beregn()
        if self._spor() != foer:  # som en skabelon: der skrives kun, når noget er ændret (ellers flytter last_reported sig ved hver kilde)
            self.async_write_ha_state()

    @callback
    def _beregn(self) -> None:
        try:
            v, attr, ok = self._b.beregn(Laeser(self.hass, getattr(self, "_attr_extra_state_attributes", None)))
        except (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError):  # en uventet værdi i en kilde: som en skabelon, der fejler – utilgængelig
            v, attr, ok = None, {}, False
        self._attr_native_value, self._attr_extra_state_attributes, self._attr_available = v, attr, ok


class BeregnetSensor(Beregnet, SensorEntity):
    def __init__(self, b: Beskrivelse) -> None:
        super().__init__(b)
        # enhed og klasse som skabelonen: langtidsstatistikken fortsætter på samme entity_id
        self._attr_native_unit_of_measurement, self._attr_state_class = b.enhed, b.state_class
