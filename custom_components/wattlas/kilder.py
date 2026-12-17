"""Wattlas' kilder som egne sensorer (før: skabeloner i wattlas_kilder.yaml, wattlas_indstillinger.yaml og wattlas_status.yaml, omskrivningen
fase 3): udetemperaturen, arbejdsdagen, spotprisen og Solcast-prognosen læser den entitet, brugeren har valgt i en indstilling (kilderne
følges derfor dynamisk), og "problem" samler alarmerne. Rene beregninger som 0.9.0's skabeloner – tests/test_kilder_sensorer.py."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta

from homeassistant.util import dt as dt_util

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, i_skygge, tal

UDE, VEJR, WORKDAY = "text.wattlas_udetemperatur_entitet", "text.wattlas_vejr_entitet", "text.wattlas_workday_entitet"
PRIS, SOLCAST, FORSIGTIG = "text.wattlas_pris_entitet", "text.wattlas_solcast_entiteter", "number.wattlas_sol_forsigtig"
ALARMER = tuple(f"binary_sensor.emhass_ui_{a}" for a in ("planfejl", "datafejl", "styrekanalfejl", "inverterfejl", "netbelastning", "temperatur",
                                                          "lav_soc", "indstillingsfejl", "lader_ikke", "soc_afvigelse",
                                                          "ikke_givet_tilbage", "fase_frossen", "batterirum_kold", "selvtjek"))  # (ikke i 0.9.0's skabelon: 1.0.0 audit 3/12 A5, 1.1.5, 1.1.7, 1.1.11)


def as_datetime(v):
    """Som skabelonernes as_datetime (None for en tekst, der ikke er et tidspunkt)."""
    if type(v) is datetime:
        return v
    if type(v) is date:
        return datetime.combine(v, time(0, 0, 0))
    try:
        return dt_util.utc_from_timestamp(float(v))
    except (ValueError, TypeError):
        try:
            return dt_util.parse_datetime(v, raise_on_error=True)
        except (ValueError, TypeError):
            if isinstance(v, str):
                return None
            raise


def as_timestamp(v, std):
    try:
        return dt_util.as_timestamp(v)
    except (ValueError, TypeError):
        return std


def rund(x: float, n: int):
    """Som skabelonernes round(n): 0 decimaler giver et heltal."""
    x = round(float(x), n)
    return int(x) if n == 0 else x


# --- udetemperatur (wattlas_indstillinger.yaml) ---
def udetemperatur(L: Laeser) -> Resultat:
    s, vejr = L.st(L.st(UDE)), L.attr(L.st(VEJR), "temperature")
    ok = er_tal(s) or er_tal(vejr)
    return ((float(s) if er_tal(s) else float(vejr)) if ok else None), {}, ok


# --- arbejdsdag ---
def _workday(L: Laeser) -> str:
    e = L.st(WORKDAY)
    return e if re.match(r"binary_sensor[.]", e) else "binary_sensor.workday_sensor"


def arbejdsdag(L: Laeser) -> Resultat:
    e = _workday(L)
    return L.st(e) == "on", {}, L.st(e) in ("on", "off")


# --- spotpris ---
def _pris(L: Laeser) -> list[str]:
    v = L.st(PRIS)
    return (v if v not in ("", "unknown", "unavailable") else "sensor.energi_data_service").split("|")


def _raekker(L: Laeser, k: list[str], felt: str):
    f = tal(k[1], 1) if len(k) > 1 else 1
    try:
        return [dict(hour=as_datetime(r.get("hour", r.get("start"))).isoformat(), price=rund(float(r.get("price", r.get("value"))) * f, 5))
                for r in (L.attr(k[0], felt) or []) if isinstance(r, Mapping) and er_tal(r.get("price", r.get("value")))]
    except (AttributeError, TypeError, ValueError):  # et tidspunkt, der ikke kan læses: som skabelonens egenskab ved en fejl
        return None


def spotpris(L: Laeser) -> Resultat:
    k = _pris(L)
    ok = er_tal(L.st(k[0])) and (len(k) == 1 or er_tal(k[1]))
    v = rund(float(L.st(k[0])) * (tal(k[1], 1) if len(k) > 1 else 1), 5) if ok else None
    return v, {"raw_today": _raekker(L, k, "raw_today"), "raw_tomorrow": _raekker(L, k, "raw_tomorrow")}, ok


# --- Solcast (forsigtig: en del af afstanden ned til den lave prognose trækkes fra) ---
def _solcast(L: Laeser) -> list[str]:
    return [x.strip() for x in L.st(SOLCAST).split(",") if x.strip() != ""]


def _gyldig(r) -> bool:
    return isinstance(r, Mapping) and er_tal(r.get("pv_estimate"))


def _lav(r) -> float:
    return float(r["pv_estimate10"]) if er_tal(r.get("pv_estimate10")) else float(r["pv_estimate"])


def solcast(L: Laeser) -> Resultat:
    e = _solcast(L)
    ok = len(e) > 0 and isinstance(L.attr(e[0], "detailedForecast"), list)
    t = L.nu().timestamp()
    w = 0
    for r in (L.attr(e[0], "detailedForecast") or []) if e else []:
        if not _gyldig(r):
            continue
        f = tal(L.st(FORSIGTIG), 0) / 100  # (nuværdien klipper ikke forsigtigheden – som skabelonen)
        s = as_timestamp(r.get("period_start"), 0)
        if s <= t < s + 1800:
            w = (float(r["pv_estimate"]) - f * max(0, float(r["pv_estimate"]) - _lav(r))) * 1000
    f = max(0, min(1, tal(L.st(FORSIGTIG), 0) / 100))
    raekker, sidst = [], 0
    try:
        for i in e:
            for r in L.attr(i, "detailedForecast") or []:
                if not (_gyldig(r) and as_timestamp(r.get("period_start"), 0) > sidst):
                    continue
                s = as_datetime(r.get("period_start"))
                v = rund((float(r["pv_estimate"]) - f * max(0, float(r["pv_estimate"]) - _lav(r))) * 1000, 0)
                raekker += [dict(datetime=s.isoformat(), watts=v), dict(datetime=(s + timedelta(minutes=15)).isoformat(), watts=v)]
                sidst = as_timestamp(s, 0)
    except (AttributeError, TypeError, ValueError):
        raekker = None
    return (rund(w, 0) if ok else None), {"forecast": raekker}, ok


def _solcast_kilder(L: Laeser) -> tuple[str, ...]:
    return (SOLCAST, FORSIGTIG, *_solcast(L))


# --- problem (wattlas_status.yaml) ---
def problem(L: Laeser) -> Resultat:
    paa = [s for e in reversed(ALARMER) if (s := L.hass.states.get(e)) is not None and s.state == "on"]  # som expand(): bagfra
    if i_skygge(L):  # 1.1.11: en styrekanal, der ikke er klar, er ventet, så længe Wattlas intet skriver (orange på Overvågning)
        paa = [s for s in paa if s.entity_id != "binary_sensor.emhass_ui_styrekanalfejl"]
    return len(paa) > 0, {"alarmer": [s.name for s in paa]}, True


SENSORER = (
    Beskrivelse("wattlas_udetemperatur", "Wattlas udetemperatur", None, udetemperatur, lambda L: (UDE, VEJR, L.st(UDE), L.st(VEJR)),
                enhed="°C", device_class="temperature", state_class="measurement"),
    Beskrivelse("wattlas_arbejdsdag", "Wattlas arbejdsdag", "mdi:briefcase-outline", arbejdsdag, lambda L: (WORKDAY, _workday(L)),
                enhed=None, domaene="binary_sensor"),
    Beskrivelse("wattlas_spotpris", "Wattlas spotpris", "mdi:cash", spotpris, lambda L: (PRIS, _pris(L)[0]), enhed="kr/kWh", state_class="measurement"),
    Beskrivelse("wattlas_solprognose_solcast", "Wattlas solprognose Solcast", "mdi:solar-power-variant", solcast, _solcast_kilder,
                enhed="W", device_class="power", minut=True, klasse="uden_attributter"),  # (listen er for stor til databasen – før recorder: exclude)
    Beskrivelse("wattlas_problem", "Wattlas problem", None, problem,
                (*ALARMER, "switch.wattlas_skygge", "switch.emhass_har_overtaget"), enhed=None, device_class="problem", domaene="binary_sensor"),
)
