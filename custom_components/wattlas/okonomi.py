"""Solcelle-økonomi: sparet, tilbagebetaling, selvforsyning og egetforbrug (før: skabelonerne i packages/wattlas/energi_okonomi.yaml,
omskrivningen fase 3). Rene beregninger som skabelonerne – tests/test_okonomi.py sammenligner dem med 0.9.0's skabeloner.
Bogføringen (input_number.solcelle_sparet_bogfoert + dato), dagsloggen og automationerne ligger stadig i YAML."""
from __future__ import annotations

from datetime import datetime, timedelta

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, tal

REGNSKAB = "sensor.emhass_besparelse_regnskab"
BOGFOERT, BOGFOERT_DATO = "input_number.solcelle_sparet_bogfoert", "input_datetime.solcelle_sparet_bogfoert_dato"
INVESTERING, START = "number.solcelle_investering", "date.solcelle_start_dato"


def _i_dag(c: dict, g: dict) -> float:
    """Dagens besparelse som i skabelonen: base - actual + nettets omkostning - lager ved start (felterne skal findes, ellers fejl)."""
    return c["base"] - c["actual"] + tal(g.get("grid_cost", 0), 0) - tal(c.get("stock_start", 0), 0)


def sparet_i_dag(L: Laeser) -> Resultat:
    g = L.attr(REGNSKAB, "regnskab")
    ok = isinstance(g, dict) and g.get("day") == str(L.nu().date()) and isinstance(g.get("current"), dict)
    return (round(_i_dag(g["current"], g), 2) if ok else None), {}, ok


def sparet_i_alt(L: Laeser) -> Resultat:
    if not er_tal(L.st(BOGFOERT)):
        return None, {}, False
    g, t, bdato = L.attr(REGNSKAB, "regnskab"), float(L.st(BOGFOERT)), L.st(BOGFOERT_DATO)
    if isinstance(g, dict):
        y = g.get("yesterday") or {}
        if y.get("date", "") > bdato and y.get("coverage", 0) > 0:
            t += y["base"] - y["actual"] + tal(y.get("stock_end", 0), 0) - tal(y.get("stock_start", 0), 0)
        if g.get("day") == str(L.nu().date()) and g.get("day", "") > bdato and isinstance(g.get("current"), dict):
            t += _i_dag(g["current"], g)
    return round(t, 2), {}, True


def _dage(L: Laeser) -> int:
    return max(1, (L.nu().date() - datetime.strptime(L.st(START), "%Y-%m-%d").date()).days)


def tilbagebetaling(L: Laeser) -> Resultat:
    if not (er_tal(L.st("sensor.solcelle_sparet_i_alt")) and tal(L.st(INVESTERING), 0) > 0 and L.st(START) not in ("unknown", "unavailable")):
        return None, {}, False
    tot, inv, dage = float(L.st("sensor.solcelle_sparet_i_alt")), float(L.st(INVESTERING)), _dage(L)
    rate, nu = tot / dage, L.nu()
    v = nu.date() if tot >= inv else (nu + timedelta(days=int((inv - tot) / rate))).date() if rate > 0 else None
    sparet = tal(L.st("sensor.solcelle_sparet_i_alt"), 0)
    log = (L.attr("sensor.energi_dagslog", "dage") or [])[-30:]
    return v, {
        "tjent_hjem_pct": round(100 * sparet / inv, 1),
        "mangler_kr": round(max(0, inv - sparet), 0),
        "kr_pr_dag": round(sparet / dage, 1),
        "kr_pr_dag_30": round(sum(x["sparet"] for x in log) / len(log), 1) if len(log) >= 7 else None,
        "roi_pct": round(100 * 365 * sparet / dage / inv, 1),
        "grundlag": "Gennemsnit pr. dag siden anlægget startede (inkl. sommeren) – vintertempoet er lavere.",
    }, True


def _andel(L: Laeser, del_: str, hel: str, min_hel: float, klip: bool) -> Resultat:
    """100 × (1 − del/hel) afrundet; tilgængelig, når helheden er over min_hel og delen er et tal."""
    if not (tal(L.st(hel), 0) > min_hel and er_tal(L.st(del_))):
        return None, {}, False
    v = 100 * (1 - float(L.st(del_)) / float(L.st(hel)))
    return round(max(0, v) if klip else v, 0), {}, True


def selvforsyning_i_dag(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_i_dag_koebt", "sensor.wattlas_i_dag_forbrug", 0, True)


def selvforsyning_i_alt(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_total_koebt", "sensor.wattlas_total_forbrug", 0, True)


def egetforbrug_i_dag(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_i_dag_solgt", "sensor.wattlas_i_dag_produktion", 0.5, True)


def egetforbrug_i_alt(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_total_solgt", "sensor.wattlas_total_produktion", 0, False)


_KR = {"enhed": "kr.", "device_class": "monetary"}
_PCT = {"enhed": "%"}
SENSORER = (
    Beskrivelse("solcelle_sparet_i_dag", "Solceller sparet i dag", "mdi:piggy-bank-outline", sparet_i_dag, (REGNSKAB,), **_KR, minut=True),
    Beskrivelse("solcelle_sparet_i_alt", "Solceller sparet i alt", "mdi:piggy-bank", sparet_i_alt, (REGNSKAB, BOGFOERT, BOGFOERT_DATO),
                **_KR, state_class="total", minut=True),
    Beskrivelse("solcelle_tilbagebetaling", "Solceller tilbagebetaling", "mdi:calendar-check", tilbagebetaling,
                ("sensor.solcelle_sparet_i_alt", INVESTERING, START, "sensor.energi_dagslog"), enhed=None, device_class="date", minut=True),
    Beskrivelse("selvforsyning_i_dag", "Selvforsyning i dag", "mdi:home-lightning-bolt", selvforsyning_i_dag,
                ("sensor.wattlas_i_dag_koebt", "sensor.wattlas_i_dag_forbrug"), **_PCT, state_class="measurement"),
    Beskrivelse("selvforsyning_i_alt", "Selvforsyning i alt", "mdi:home-lightning-bolt-outline", selvforsyning_i_alt,
                ("sensor.wattlas_total_koebt", "sensor.wattlas_total_forbrug"), **_PCT),
    Beskrivelse("egetforbrug_i_dag", "Egetforbrug af solstrøm i dag", "mdi:solar-power-variant", egetforbrug_i_dag,
                ("sensor.wattlas_i_dag_solgt", "sensor.wattlas_i_dag_produktion"), **_PCT, state_class="measurement"),
    Beskrivelse("egetforbrug_i_alt", "Egetforbrug af solstrøm i alt", "mdi:solar-power", egetforbrug_i_alt,
                ("sensor.wattlas_total_solgt", "sensor.wattlas_total_produktion"), **_PCT),
)
