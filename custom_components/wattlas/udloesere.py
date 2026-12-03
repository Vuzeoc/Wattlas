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


def efter_start(hass: HomeAssistant, gamle: Iterable[str], tilmeld: Callable[[], list[Callable[[], None]]],
                styrer: Callable[[], bool] | None = None, genlyt: str | None = None) -> Callable[[], None]:
    """`tilmeld()` køres, når HA er startet, og giver sine afmeldinger tilbage. `gamle`: de automationer (id), det afløser – kører en af dem
    stadig, prøves der igen, når automationerne genindlæses (eller ved næste start). `styrer`: kan de gamle automationer overhovedet styre (fx kun,
    mens de gamle scripts findes) – ellers tilmeldes der alligevel; `genlyt`: en hændelse mere, der tjekkes igen på."""
    gamle = tuple(gamle)
    afmeld: list[Callable[[], None]] = []
    tilmeldt, startet = [False], [False]

    @callback
    def start(_x=None) -> None:
        if tilmeldt[0] or not startet[0]:
            return
        reg = er.async_get(hass)
        for aid in (gamle if styrer is None or styrer() else ()):
            if ((eid := reg.async_get_entity_id("automation", "automation", aid)) and (s := hass.states.get(eid))
                    and not s.attributes.get("restored") and s.state != "unavailable"):
                _LOGGER.info("Wattlas: automationen %s kører stadig (genstart mangler) – den styrer, til HA er genstartet", aid)
                return
        tilmeldt[0] = True
        afmeld.extend(tilmeld())
    @callback
    def ved_start(_hass: HomeAssistant) -> None:
        startet[0] = True
        start()
    afmeld.append(async_at_started(hass, ved_start))
    if gamle:
        afmeld.append(hass.bus.async_listen("automation_reloaded", start))  # (før start: intet – startet er falsk)
        if genlyt:
            afmeld.append(hass.bus.async_listen(genlyt, start))

    @callback
    def stop() -> None:
        for a in afmeld:
            a()
    return stop
