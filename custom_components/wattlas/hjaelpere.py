"""Wattlas' indstillinger som integrationens egne entiteter (omskrivningen, fase 1: før var de input_*-hjælpere i brugerens YAML).

Kun data og navne – ingen Home Assistant-import, så byggeskriptet kan læse listen og tjekke den mod YAML'en, den erstatter.
Wattlas' egne driftsflag (har overtaget, plan gyldig, kørte timer …) bliver i YAML, til den logik, der skriver dem, er flyttet.
"""
from __future__ import annotations

from dataclasses import dataclass

# integrationens domæne → det gamle hjælper-domæne (værdien flyttes derfra én gang)
GAMMEL = {"number": "input_number", "switch": "input_boolean", "text": "input_text", "time": "input_datetime"}


@dataclass(frozen=True)
class Hjaelper:
    domaene: str
    noegle: str
    navn: str
    ikon: str | None = None
    min: float = 0        # number: mindste værdi · text: mindste længde
    max: float = 100      # number: største værdi · text: største længde
    step: float = 1
    mode: str = "slider"  # number: slider/box (som input_number)
    enhed: str | None = None

    @property
    def entity_id(self) -> str:
        return f"{self.domaene}.{self.noegle}"

    @property
    def gammel(self) -> str:
        return f"{GAMMEL[self.domaene]}.{self.noegle}"


def _forbruger(n: int) -> tuple[Hjaelper, ...]:
    f, t = f"wattlas_forbruger{n}_", "Wattlas · fleksibel forbruger" + ("" if n == 1 else f" {n}")
    return (
        Hjaelper("number", f + "effekt", t + " effekt", "mdi:flash", 0, 22000, 100, "box", "W"),
        Hjaelper("number", f + "timer", t + " timer pr. døgn", "mdi:timer-outline", 0, 24, 0.5, enhed="h"),
        Hjaelper("number", f + "faser", t + " antal faser", "mdi:sine-wave", 1, 3, 2),
        Hjaelper("switch", f + "aktiv", t + " styres", "mdi:power-socket-eu"),
        Hjaelper("time", f + "faerdig", t + " færdig kl."),
        Hjaelper("text", f + "navn", t + " navn", max=40),
        Hjaelper("text", f + "entitet", t + " kontakt (entity_id)", max=80),
    )


HJAELPERE: tuple[Hjaelper, ...] = _forbruger(1) + _forbruger(2) + _forbruger(3)
