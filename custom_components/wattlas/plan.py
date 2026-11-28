"""Planens gyldighed som egne sensorer (før: skabeloner i emhass_reserveplan.yaml, omskrivningen fase 3): en brugbar tidsplan (frisk eller
gemt reserve, der dækker den aktuelle halvtime og højst er to timer gammel) og "reserveplanen kører". Reguleringen, planfejlen og driften
læser dem. Planvalget selv (sensor.emhass_planvalg) er stadig en YAML-skabelon (fase 4). Rene beregninger som 0.9.0 – tests/test_plan.py."""
from __future__ import annotations

from .strompris import Beskrivelse, Laeser, Resultat, tal

PLANVALG, BRUGBAR = "sensor.emhass_planvalg", "binary_sensor.emhass_plan_brugbar"
STYRING, KLAR, FRISK, KANAL = "switch.emhass_styring_aktiv", "input_boolean.emhass_opstart_klar", "binary_sensor.emhass_ui_data_frisk", "binary_sensor.emhass_styrekanal_ok"


def plan_brugbar(L: Laeser) -> Resultat:
    r = L.attr(PLANVALG, "row") or []
    t = L.nu().timestamp()
    # (en række, der ikke er en liste, fejler som i skabelonen: sensoren bliver utilgængelig, og planen er ikke brugbar)
    return (L.st(PLANVALG) in ("Frisk", "Reserve") and len(r) == 4 and tal(r[0], -1) == (t // 1800) * 1800
            and 0 <= t - tal(L.attr(PLANVALG, "generated"), 0) < 7200), {}, True


def reserveplan_aktiv(L: Laeser) -> Resultat:
    return (L.st(PLANVALG) == "Reserve" and all(L.st(e) == "on" for e in (BRUGBAR, STYRING, KLAR, FRISK, KANAL))), {}, True


_BIN = {"domaene": "binary_sensor", "enhed": None}
SENSORER = (
    Beskrivelse("emhass_plan_brugbar", "EMHASS brugbar tidsplan", None, plan_brugbar, (PLANVALG,), **_BIN, minut=True),
    Beskrivelse("emhass_reserveplan_aktiv", "EMHASS reserveplan aktiv", None, reserveplan_aktiv, (PLANVALG, BRUGBAR, STYRING, KLAR, FRISK, KANAL), **_BIN),
)
