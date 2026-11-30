"""Husprognosens historik som egne sensorer (før: SQL-sensorer i emhass_husprognose.yaml, omskrivningen fase 3): husets forbrug uden
elbilen og de fleksible forbrugere pr. halve time de sidste 10 døgn (5-minutters statistik), udetemperaturen time for time (10 døgn) og
husets forbrug time for time i 61 døgn (efter en lang ferie). Læses med recorderens statistik-API i stedet for SQL mod databasen; regnes
som SQL'en (SQLite: ROUND rundes væk fra nul) – tests/test_historik.py. Tilstand = antal rækker, `data` = [[tidspunkt, værdi], …]
(husprognosen i emhass_test_helios læser begge former). `data` gemmes ikke i databasen igen."""
from __future__ import annotations

import math
from datetime import timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .strompris import Beskrivelse

LAST, ELBIL, FORBRUGERE, UDE = ("sensor.emhass_m_load_w_totalpower", "sensor.wattlas_elbil_effekt", "sensor.wattlas_forbrugere_effekt",
                                "sensor.wattlas_udetemperatur")


def _rund(x: float, n: int = 0) -> float:
    """Som SQLite's ROUND: halve rundes væk fra nul (Python runder til lige)."""
    f = 10 ** n
    return math.copysign(math.floor(abs(x) * f + 0.5), x) / f


def _start(r) -> float:
    s = r["start"]
    return s if isinstance(s, (int, float)) else s.timestamp()


def _netto(rows: dict) -> list[tuple[float, float]]:
    """(tidspunkt, husets forbrug uden elbil og forbrugere) – som SQL'ens MAX(last − elbil − forbrugere, MIN(last, 0)) med LEFT JOIN."""
    ev = {_start(r): r.get("mean") for r in rows.get(ELBIL, [])}
    fb = {_start(r): r.get("mean") for r in rows.get(FORBRUGERE, [])}
    return [(t, max(r["mean"] - (ev.get(t) or 0) - (fb.get(t) or 0), min(r["mean"], 0)))
            for r in rows.get(LAST, []) if r.get("mean") is not None for t in (_start(r),)]


def husforbrug(rows: dict) -> list:
    halve: dict[int, list[float]] = {}
    for t, m in _netto(rows):
        halve.setdefault(int(t / 1800) * 1800, []).append(m)
    return [[s, _rund(sum(v) / len(v))] for s, v in sorted(halve.items())]


def husforbrug_lang(rows: dict) -> list:
    return [[int(t), _rund(m)] for t, m in _netto(rows)]


def udetemperatur(rows: dict) -> list:
    return [[int(_start(r)), _rund(r["mean"], 1)] for r in rows.get(UDE, []) if r.get("mean") is not None]


class HistorikSensor(SensorEntity):
    """Hentes hvert 30. s (som SQL-sensoren). Uden recorder (fx i tests) røres intet."""
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"data"})

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id, self._attr_name, self._attr_icon = b.noegle, b.navn, b.ikon
        self.entity_id = f"sensor.{b.noegle}"
        self._attr_extra_state_attributes = {}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_at_started(self.hass, self._ved_start))  # straks efter start (ellers først efter 30 s)

    @callback
    def _ved_start(self, _hass) -> None:
        self.async_schedule_update_ha_state(True)

    async def async_update(self) -> None:
        if "recorder" not in self.hass.config.components:
            return
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period
        dage, periode, ider = _HENT[self._b.noegle]
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, dt_util.utcnow() - timedelta(days=dage), None, set(ider), periode, None, {"mean"})
        data = self._b.beregn(rows)
        self._attr_native_value, self._attr_extra_state_attributes = len(data), {"data": data}


_HENT = {"emhass_husforbrug_historik": (10, "5minute", (LAST, ELBIL, FORBRUGERE)), "emhass_udetemperatur_historik": (10, "hour", (UDE,)),
         "wattlas_husforbrug_lang": (61, "hour", (LAST, ELBIL, FORBRUGERE))}
_H = {"enhed": None, "klasse": "historik"}
SENSORER = (
    Beskrivelse("emhass_husforbrug_historik", "EMHASS husforbrug historik", None, husforbrug, (), **_H),
    Beskrivelse("emhass_udetemperatur_historik", "EMHASS udetemperatur historik", None, udetemperatur, (), **_H),
    Beskrivelse("wattlas_husforbrug_lang", "Wattlas husforbrug lang", None, husforbrug_lang, (), **_H),
)
