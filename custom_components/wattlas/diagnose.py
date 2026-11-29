"""EMHASS' planarkiv som egen sensor (før: trigger-skabelon på hændelsen emhass_plan_record i emhass_diagnose.yaml, omskrivningen fase 3).
Gemmer den seneste plans input, resultat og indstillinger til diagnose (historikken); intet i styringen læser den. Som skabelonen:
hændelsens værdier tolkes som et skabelonresultat (tal, lister, ordbøger), og den sidste gendannes ved opstart – tests/test_planarkiv.py."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .strompris import Beskrivelse, som_skabelon


def _som(d: Mapping, k: str) -> Any:
    return som_skabelon(str(d[k])) if k in d else ""  # en manglende nøgle giver tom tekst (Jinja's undefined)


def planarkiv(d: Mapping, *_):
    return (str(d["time"]) if "time" in d else ""), {k: _som(d, k) for k in ("input", "output", "settings")}, True


SENSORER = (Beskrivelse("emhass_planarkiv", "EMHASS planarkiv", None, planarkiv, (), enhed=None, haendelse="emhass_plan_record"),)
