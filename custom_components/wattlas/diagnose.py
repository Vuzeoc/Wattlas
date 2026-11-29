"""Diagnosens to lagre som egne sensorer (før: trigger-skabeloner i emhass_diagnose.yaml, omskrivningen fase 3): planarkivet (den seneste
plans input, resultat og indstillinger) og den seneste diagnose (øjebliksbillede + de sidste 8 hændelser). Intet i styringen læser dem.
Som skabelonerne: hændelsens værdier tolkes som et skabelonresultat (tal, lister, ordbøger), og det sidste gendannes ved opstart –
tests/test_planarkiv.py."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .strompris import Beskrivelse, som_skabelon


def _som(d: Mapping, k: str) -> Any:
    return som_skabelon(str(d[k])) if k in d else ""  # en manglende nøgle giver tom tekst (Jinja's undefined)


def planarkiv(d: Mapping, *_):
    return (str(d["time"]) if "time" in d else ""), {k: _som(d, k) for k in ("input", "output", "settings")}, True


def diagnose_seneste(d: Mapping, L, *_):
    """Hændelsen emhass_diagnose_record (Wattlas' eget script): øjebliksbilledet og et resumé foran de forrige (højst 8; gamle poster med et
    helt øjebliksbillede ryddes væk). Mangler en nøgle, ændres intet (skabelonen ville have skrevet tomme felter)."""
    s = d["snapshot"]
    resume = {"time": s["time"], "cause": d["cause"], "source": s["source"], "plan": s["plan_mode"], "control": s["control_channel"], "alarms": s["alarms"]}
    gamle = [e for e in ((L.forrige or {}).get("seneste_haendelser", []) or []) if "snapshot" not in e]
    return str(s["time"]), {"aarsag": som_skabelon(str(d["cause"])), "snapshot": som_skabelon(str(s)),
                            "seneste_haendelser": som_skabelon(str(([resume] + gamle)[:8]))}, True


SENSORER = (Beskrivelse("emhass_planarkiv", "EMHASS planarkiv", None, planarkiv, (), enhed=None, haendelse="emhass_plan_record"),
            Beskrivelse("emhass_diagnose_seneste", "EMHASS diagnose seneste", None, diagnose_seneste, (), enhed=None, haendelse="emhass_diagnose_record"))
