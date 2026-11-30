"""Udløsere for det, der før var automationer (omskrivningen fase 5): som en automations udløsere tilmeldes de først, når HA er startet –
så gendannelsen under opstarten (fx en problem-sensor, der kommer tilbage som "on") ikke tæller som et skift. Kører den gamle automation
stadig (de nye filer er lagt på plads, men HA er ikke genstartet endnu), tilmeldes intet: ellers styrede begge."""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started

_LOGGER = logging.getLogger(__name__)


def efter_start(hass: HomeAssistant, gamle: Iterable[str], tilmeld: Callable[[], list[Callable[[], None]]]) -> Callable[[], None]:
    """`tilmeld()` køres, når HA er startet, og giver sine afmeldinger tilbage. `gamle`: de automationer (id), det afløser."""
    afmeld: list[Callable[[], None]] = []

    @callback
    def start(_hass: HomeAssistant) -> None:
        reg = er.async_get(hass)
        for aid in gamle:
            if (eid := reg.async_get_entity_id("automation", "automation", aid)) and (s := hass.states.get(eid)) and not s.attributes.get("restored"):
                _LOGGER.info("Wattlas: automationen %s kører stadig (genstart mangler) – den styrer, til HA er genstartet", aid)
                return
        afmeld.extend(tilmeld())
    afmeld.append(async_at_started(hass, start))

    @callback
    def stop() -> None:
        for a in afmeld:
            a()
    return stop
