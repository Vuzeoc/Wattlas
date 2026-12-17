"""Styrekanalens skrive-mellemled som integrationens egne entiteter (omskrivningen fase 7; før skabelon-kontakter og -tal i kanalens YAML).

Kernen, reguleringen og nødstoppet skriver kun til disse 21 (netladning pr. program, netladning, solsalg, netladestrøm, programmernes SOC og
effekt); de skriver videre til inverterens egne entiteter (mellemled.py: hvilke, og hvordan). Som skabelonerne: tilstand og tilgængelighed følger
inverterens entitet (ingen gættet tilstand), min/maks/trin fra dens egenskaber. Navnene tages fra opsætningen ved hver læsning, så Konfigurer
(nyt prefix) slår igennem; lytningen følger med ved næste ændring af opsætningen. Kun for kanalerne i mellemled.KANALER – de øvrige har stadig
deres mellemled i YAML. Levetid som indstillingerne (indstilling.py): de findes, til inverteren er givet tilbage ved fjernelse.
"""
from __future__ import annotations

import math
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from . import mellemled
from .const import DOMAIN

SPAERRET = ("unknown", "unavailable")


# 1.1.10: inverterens integration kan læse langsomt (Solarman: indstillingerne hvert 300. s) og lægge en ældre læsning oven på en frisk skrivning –
# så viser HA i op til 5 min noget andet end det, inverteren står på (live 13/12, begge veje: "til" uden ladning og "fra" med). Wattlas husker derfor
# sin egen seneste ordre til hvert mellemled så længe: modsiger den visningen, skrives der (én gang – så er ordren den samme som ønsket).
FORSINKET_S = 600
# Den ældre læsning var i gang, da der blev skrevet, og lander lige efter (live: 0,8 s). Skifter visningen senere, er det dig, der har ændret den.
# shortcut: 60 s er skønnet ud fra to tilfælde på én Deye, hæv den, hvis en langsommere forbindelse stadig bytter værdierne om
LANDER_S = 60


def _frisk(hass: HomeAssistant, eid: str) -> tuple | None:
    """(ordren – None, hvis den fejlede eller ikke er færdig, visningerne før den) – når ordren er yngre end FORSINKET_S."""
    o = hass.data.get(f"{DOMAIN}_ordrer", {}).get(eid)
    return o[:2] if o and 0 <= dt_util.utcnow().timestamp() - o[2] < FORSINKET_S else None


def _ens(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) < 0.1
    except (TypeError, ValueError):
        return a == b


def modsagt(hass: HomeAssistant, eid: str, v: Any) -> bool:
    """Wattlas' seneste ordre til mellemleddet er frisk og en anden end v: inverteren står måske ikke på v, selv om HA viser det. (Dit eget
    ladevalg uden net, fx med generator, er også "fra".)"""
    o = _frisk(hass, eid)
    return o is not None and (o[0] in (None, "on", "Both") if v == "off" else not _ens(o[0], v))


def seneste(hass: HomeAssistant, eid: str, vist: str) -> Any:
    """Det, inverteren efter alt at dømme står på: Wattlas' seneste ordre, mens den er frisk, ellers det, HA viser."""
    o = _frisk(hass, eid)
    return o[0] if o and o[0] is not None else vist


def overskrevet(hass: HomeAssistant, eid: str, vist: str) -> Any:
    """Ordren, hvis HA viser det, der stod FØR den, og har gjort det siden (senest LANDER_S efter) – ellers None: så har brugeren selv ændret det."""
    o, s = _frisk(hass, eid), hass.states.get(eid)
    return (o[0] if o and s and o[0] is not None and not _ens(o[0], vist) and any(_ens(x, vist) for x in o[1])
            and s.last_changed.timestamp() - hass.data[f"{DOMAIN}_ordrer"][eid][2] < LANDER_S else None)


async def ordre(hass: HomeAssistant, eid: str, v: Any, kald) -> None:
    """Udfør kaldet, og husk v som den seneste ordre (fejler eller afbrydes det, er ordren ukendt: der skrives igen)."""
    alle, st, foer = hass.data.setdefault(f"{DOMAIN}_ordrer", {}), hass.states.get(eid), _frisk(hass, eid)
    set_ = list(dict.fromkeys([st.state if st else None, *((foer[0], *foer[1]) if foer else ())]))[:6]  # (flere ordrer i træk: alle de tidligere)
    alle[eid] = (None, set_, dt_util.utcnow().timestamp())
    await kald
    alle[eid] = (v, set_, dt_util.utcnow().timestamp())


def kanal_data(hass: HomeAssistant) -> dict | None:
    """Opsætningens data, hvis kanalens mellemled er integrationens (ellers None: de står i kanalens YAML)."""
    from . import opsaetning
    d = opsaetning(hass)
    return d if d and mellemled.for_opsaetning(d) is not None else None


def _f(x: Any, std: float) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return float(std)  # (som | float(std): altid et kommatal)


def _har(hass: HomeAssistant, e: str | None) -> bool:
    s = hass.states.get(e) if e else None
    return s is not None and s.state not in SPAERRET


def _er_tal(hass: HomeAssistant, e: str) -> bool:
    s = hass.states.get(e)
    try:
        return s is not None and math.isfinite(float(s.state))
    except ValueError:
        return False


def domaene(uid: str) -> str:
    return "switch" if uid.startswith("emhass_netladning") or uid in ("wattlas_netladning", "wattlas_solsalg") else "number"


class _Mellemled:
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid: str) -> None:
        self._uid = uid
        self._attr_unique_id = uid
        self._attr_name = mellemled.NAVNE[uid]
        self.entity_id = f"{domaene(uid)}.{uid}"
        self._afmeld = None

    def _spec(self) -> dict | None:
        d = kanal_data(self.hass)
        return mellemled.spec(d)[self._uid] if d else None

    def _lyt(self) -> None:
        if self._afmeld:
            self._afmeld()
        s = self._spec()
        navne = [n for n in ((s or {}).get("e"), (s or {}).get("slave")) if n]

        @callback
        def skift(_e: Event) -> None:
            self.async_write_ha_state()
        self._afmeld = async_track_state_change_event(self.hass, navne, skift) if navne else None

    async def async_added_to_hass(self) -> None:
        self._lyt()
        alle = self.hass.data.setdefault(f"{DOMAIN}_mellemled", set())
        alle.add(self)
        self.async_on_remove(lambda: (alle.discard(self), self._afmeld and self._afmeld()))

    @property
    def available(self) -> bool:
        s = self._spec()
        if s is None:
            return False
        if s.get("som_tal"):
            return _er_tal(self.hass, s["e"])
        return _har(self.hass, s["e"]) and (s["slave"] is None or _har(self.hass, s["slave"]))

    async def _kald(self, dom: str, tj: str, data: dict) -> None:
        s = self._spec()
        if s is None:
            raise HomeAssistantError("Wattlas' styrekanal er ikke sat op")
        await self.hass.services.async_call(dom, tj, {"entity_id": s["e"]} | data, blocking=True)


class MellemKontakt(_Mellemled, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        s = self._spec()
        if s is None:
            return None
        st = self.hass.states.get(s["e"])
        st = st.state if st else "unknown"
        return st in ("Grid", "Both") if s["art"] == "valg" else st == "on"

    async def _saet(self, til: bool) -> None:
        s = self._spec() or {}
        # "til" kun ved ændring: står inverterens EGEN entitet allerede der, skrives intet (reguleringen tænder hvert 30. s – audit 3/12 A4).
        # Inverterens tilstand, ikke en husket: genstarter den på "fra", sendes ordren igen. "Fra" sendes altid
        # – og 1.1.10: ikke, når Wattlas' egen seneste ordre var "fra" (så er visningen en ældre læsning)
        v = "on" if til else "off"
        if (til and (st := self.hass.states.get(s.get("e") or "")) is not None and st.state == ("Grid" if s.get("art") == "valg" else "on")
                and not modsagt(self.hass, self.entity_id, v)):
            return
        if s.get("art") == "valg":  # Deyes valgmenu pr. program: til = Grid, fra = Disabled
            kald = self._kald("select", "select_option", {"option": "Grid" if til else "Disabled"})
        else:
            kald = self._kald("switch", "turn_on" if til else "turn_off", {})
        await ordre(self.hass, self.entity_id, v, kald)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._saet(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._saet(False)


class MellemTal(_Mellemled, NumberEntity):
    _attr_mode = NumberMode.AUTO

    def _a(self, e: str, navn: str, std: float) -> float:
        s = self.hass.states.get(e)
        return _f(s.attributes.get(navn) if s else None, std)

    @property
    def native_value(self) -> float | None:
        s = self._spec()
        if s is None:
            return None
        st = self.hass.states.get(s["e"])
        return (2 if s["delt"] else 1) * _f(st.state if st else None, 0)

    @property
    def native_min_value(self) -> float:
        s = self._spec()
        return self._a(s["e"], "min", 0) if s else 0

    @property
    def native_max_value(self) -> float:
        s = self._spec()
        if s is None:
            return 100
        return self._a(s["e"], "max", 100) + self._a(s["slave"], "max", 100) if s["delt"] else self._a(s["e"], "max", s["maks_std"])

    @property
    def native_step(self) -> float:
        s = self._spec()
        return (2 if s and s["delt"] else 1) * (self._a(s["e"], "step", 1) if s else 1)

    @property
    def native_unit_of_measurement(self) -> str | None:
        s = self._spec()
        return s["enhed"] if s else None

    async def async_set_native_value(self, value: float) -> None:
        delt = (self._spec() or {}).get("delt")  # parallel: halvdelen til masteren, rundet ned
        await ordre(self.hass, self.entity_id, value, self._kald("number", "set_value", {"value": math.floor(value / 2) if delt else value}))


def lav(hass: HomeAssistant, dom: str) -> list:
    """Platformens mellemled (tom, når kanalens mellemled står i YAML)."""
    if kanal_data(hass) is None:
        return []
    return [(MellemKontakt if dom == "switch" else MellemTal)(u) for u in mellemled.NAVNE if domaene(u) == dom]


@callback
def ny_opsaetning(hass: HomeAssistant) -> None:
    """Opsætningen er ændret (Konfigurer: nyt prefix): mellemleddene lytter på de nye navne og skriver deres tilstand."""
    for e in hass.data.get(f"{DOMAIN}_mellemled", []):
        if e.hass is not None:
            e._lyt()
            e.async_write_ha_state()


async def opdateret(hass: HomeAssistant, _entry) -> None:
    """Opsætningens lytter: data ændret (Konfigurer)."""
    ny_opsaetning(hass)
