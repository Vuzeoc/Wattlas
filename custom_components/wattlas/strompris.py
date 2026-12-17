"""Hvad strømmen reelt koster lige nu – for huset og for batteriet (før: packages/wattlas/emhass_strompris.yaml, omskrivningen fase 3).

Rene beregninger over Home Assistants tilstande (ingen skrivninger). Hver giver (tilstand, egenskaber, tilgængelig) præcis som den gamle
skabelon; tests/test_strompris.py sammenligner dem med skabelonerne fra 0.9.0 på tilfældige tilstande.
Batteri: det, der bruges nu, skal fyldes op igen ved næste planlagte opladning i planen. Netladning koster købsprisen, solladning solcellernes
slid (number.wattlas_solcelle_slid). Pris pr. kWh til huset = genopfyldningspris / (0,95 × 0,95) + slid (number.wattlas_slid).
Hus: blandingspris af net, batteri og sol efter, hvor husets forbrug kommer fra lige nu."""
from __future__ import annotations

import ast
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .const import INGEN_SOL
from .hjaelpere import DRIFT_GAMMEL


def periode(time: int) -> int:
    """Det aktive program efter klokken (1: 01–05, 2: 05–09, 3: 09–13, 4: 13–17, 5: 17–21, 6: 21–01) – inverterens seks programmer.
    Ét sted: reguleringen skriver, kanalen, alarmerne og overblikket læser samme program."""
    return 6 if time < 1 else 1 if time < 5 else 2 if time < 9 else 3 if time < 13 else 4 if time < 17 else 5 if time < 21 else 6


def tarif(time: int) -> str:
    """Nettariffens tidsrum for timen: "lav" kl. 0–6, "spids" kl. 17–21, ellers "hoej". Ét sted for plan, regnskab, købspris, billigste time,
    historik og hentningens tjek (tariffer.py afviser et netselskab med andre tidsrum)."""
    return "lav" if time < 6 else "spids" if 17 <= time < 21 else "hoej"


def koeb(spot: float, net: float, afgift: float, tillaeg: float) -> float:
    """Købspris: spot + (nettarif + elafgift) × 1,25 + tillæg. Ét sted for plan, regnskab, prisen nu, billigste time og prisniveau (audit 4/12 D2)."""
    return spot + (net + afgift) * 1.25 + tillaeg


def salg(spot: float, salg_net: float, gebyr: float) -> float:
    """Salgspris: spot uden moms − indfødningstarif × 1,25 − gebyr."""
    return spot / 1.25 - salg_net * 1.25 - gebyr


def tal(v: Any, std: float | None = None) -> float | None:
    """Som Jinjas `| float(std)`."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return std


def er_tal(v: Any) -> bool:
    """Som HA's `is_number`."""
    x = tal(v)
    return x is not None and math.isfinite(x) and not isinstance(v, bool)


_TAL_RE = re.compile(r"^[+-]?(?!0\d)\d*(?:\.\d*)?$", re.ASCII)


async def logbog(hass, data: dict) -> None:
    """logbook.log – kun når logbogen findes: den er ikke en fast del af HA, og uden den stoppede kaldet resten (fx beskeden; audit 4/12 B8)."""
    if hass.services.has_service("logbook", "log"):
        await hass.services.async_call("logbook", "log", data, blocking=True)

def som_skabelon(s: str) -> Any:
    """Som HA's tolkning af en skabelons resultat: tal, sand/falsk, None og lister bliver værdier, alt andet tekst (efter strip)."""
    s = s.strip()
    if _TAL_RE.match(s):
        try:
            return float(s) if "." in s else int(s)
        except ValueError:
            pass
    try:
        r = ast.literal_eval(s)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return s
    if not isinstance(r, (str, complex)) and (not isinstance(r, (int, float)) or isinstance(r, bool) or _TAL_RE.match(s)):
        return r
    return s


KOERSLER = "wattlas_koersler"  # hass.data: kernens kørsler (kontrol.py) efter deres gamle scriptnavn


class Laeser:
    """Læser tilstande som skabelonerne: `states()` giver 'unknown' for en entitet, der ikke findes."""

    def __init__(self, hass, forrige: dict | None = None, tilstand: Any = None) -> None:
        self.hass = hass
        self.forrige = forrige  # sensorens egne egenskaber fra sidst (skabelonens `this.attributes`; også de gendannede ved opstart)
        self.tilstand = tilstand  # og dens tilstand (`this.state`)
        self.start = False  # udløst af HA's start (skabelonens trigger.platform == "homeassistant")

    def st(self, e: str) -> str:
        return s.state if (s := self._s(e)) is not None else "unknown"

    def _s(self, e: str):
        """Tilstanden – for et driftsflag den gamle hjælpers, mens de gamle pakker kører (indstilling.eid), og for kernens scripts (fase 8:
        kontrol.py) Python-kørslens "on"/"off", når scriptet ikke findes som YAML mere."""
        s = self.hass.states.get(e)
        if (g := DRIFT_GAMMEL.get(e)) is not None and (o := self.hass.states.get(g)) is not None and not o.attributes.get("restored"):
            return o
        if e.startswith("script.") and (s is None or s.attributes.get("restored")) and (j := (self.hass.data.get(KOERSLER) or {}).get(e)) is not None:
            from homeassistant.core import State
            return State(e, "on" if j.koerer else "off")
        return s

    def nu(self):
        """Som skabelonernes `now()` (lokal tid)."""
        from homeassistant.util import dt as dt_util
        return dt_util.now()

    def attr(self, e: str, navn: str) -> Any:
        s = self._s(e)
        return s.attributes.get(navn) if s is not None else None


def i_skygge(L: Laeser) -> bool:
    """Skygge: Wattlas planlægger og viser, men skriver intet til inverteren (kontrol._skygge for en Laeser)."""
    return L.st("switch.wattlas_skygge") == "on" and L.st("switch.emhass_har_overtaget") != "on"


def uden_sol(L: Laeser) -> bool:
    """Brugeren har valgt "Jeg har ingen solceller". Gælder kun prognosen, startspærren og visningen – aldrig målingerne og deres vagter."""
    return L.st("text.wattlas_solprognose_entitet") == INGEN_SOL


Resultat = tuple[Any, dict[str, Any], bool]  # tilstand, egenskaber, tilgængelig


def _plan(L: Laeser) -> tuple[list, list, list, list]:
    return ([x if isinstance(x, dict) else {} for x in (L.attr("sensor.p_batt_forecast", "battery_scheduled_power") or [])],
            [x if isinstance(x, dict) else {} for x in (L.attr("sensor.p_grid_forecast", "forecasts") or [])],
            [x if isinstance(x, dict) else {} for x in (L.attr("sensor.unit_load_cost", "unit_load_cost_forecasts") or [])],
            [x if isinstance(x, dict) else {} for x in (L.attr("sensor.unit_prod_price", "unit_prod_price_forecasts") or [])])


def _slid(L: Laeser) -> float:
    return tal(L.st("number.wattlas_slid"), 0.25)


def batteri_brugspris(L: Laeser) -> Resultat:
    b, g, k, s = _plan(L)
    sol = tal(L.st("number.wattlas_solcelle_slid"), 0.10)
    e = cost = 0.0
    started = done = False
    for i in range(len(b)):
        d = b[i].get("date")
        if not done and i < len(g) and i < len(k) and i < len(s) and g[i].get("date") == d and k[i].get("date") == d and s[i].get("date") == d:
            pb = tal(b[i].get("p_batt_forecast"), 0)
            if pb < -150:
                kwh = -pb / 2000
                fra_net = min(kwh, max(tal(g[i].get("p_grid_forecast"), 0), 0) / 2000)
                cost += fra_net * tal(k[i].get("unit_load_cost"), 0) + (kwh - fra_net) * sol
                e += kwh
                started = True
            elif pb > 150 and started:
                done = True
    vaerdi = round(cost / e / 0.9025 + _slid(L), 2) if e > 0.2 else None
    # genopfyldningen (egenskab): samme løkke, kun mod nettets plan
    e2 = net = 0.0
    start = slut = None
    started = done = False
    for i in range(len(b)):
        if not done and i < len(g) and g[i].get("date") == b[i].get("date"):
            pb = tal(b[i].get("p_batt_forecast"), 0)
            if pb < -150:
                kwh = -pb / 2000
                net += min(kwh, max(tal(g[i].get("p_grid_forecast"), 0), 0) / 2000)
                e2 += kwh
                if not started:
                    start = b[i].get("date")
                slut, started = b[i].get("date"), True
            elif pb > 150 and started:
                done = True
    attr = {"genopfyldning": {"kwh": round(e2, 1), "net_andel": round(net / e2 * 100, 0) if e2 > 0 else 0, "start": start, "slut": slut},
            "slid_kr_pr_kwh": _slid(L)}
    return vaerdi, attr, len(b) > 0 and L.st("binary_sensor.emhass_ui_plan_frisk") == "on"


def _hus(L: Laeser) -> tuple[float, float, float, float]:
    """(forbrug, fra nettet, fra batteriet, fra solen) i W."""
    l = tal(L.st("sensor.emhass_m_load_w_totalpower"), 0)
    g = tal(L.st("sensor.emhass_m_grid_out_total_power"), 0)
    bt = tal(L.st("sensor.emhass_m_battery_output_w_power"), 0)
    fb = min(max(bt, 0), l)
    fg = min(max(g, 0), l - fb)
    return l, fg, fb, max(l - fb - fg, 0)


def _hus_tilgaengelig(L: Laeser) -> bool:
    return tal(L.st("sensor.emhass_m_load_w_totalpower"), 0) > 50 and er_tal(L.st("sensor.emhass_ui_koebspris"))


def hus_strompris_nu(L: Laeser) -> Resultat:
    l, fg, fb, fs = _hus(L)
    buy = tal(L.st("sensor.emhass_ui_koebspris"), 0)
    bp = tal(L.st("sensor.batteri_pris_med_slid"), buy)  # batteriet regnes med det, strømmen i det faktisk kostede + slid
    sol = tal(L.st("number.wattlas_solcelle_slid"), 0.10)  # egen solstrøm regnes som slid, ikke salgspris
    ok = _hus_tilgaengelig(L)
    return (round((fg * buy + fb * bp + fs * sol) / l, 2) if ok else None), {"fra_net_w": round(fg, 0), "fra_batteri_w": round(fb, 0)}, ok


def _regnskab(L: Laeser) -> tuple[dict | None, float]:
    r = L.attr("sensor.emhass_besparelse_regnskab", "regnskab")
    if not isinstance(r, dict):
        return None, 0
    return r, tal(r.get("grid_kwh"), 0) + tal(r.get("other_kwh"), 0)


def batteri_kontantpris(L: Laeser) -> Resultat:
    """"Kontant" (som elregningen, sol = 0 kr, intet slid): netstrøm med købsprisen inkl. 5 % ladetab, 5 % afladetab ved brug."""
    r, tot = _regnskab(L)
    bp = L.st("sensor.batteri_brugspris")
    if r is None:
        return None, {"fra_net_procent": 0}, False
    if tot > 0.05:
        v = round(tal(r.get("grid_cost"), 0) / (tot * 0.95), 2)
    else:  # puljen er tom (batteriet brugt): genopfyldningsprisen uden slid i stedet for 0 kr
        v = round((tal(bp) - _slid(L)) * 0.9025 / 0.95, 2) if er_tal(bp) else 0
    return v, {"fra_net_procent": round(tal(r.get("grid_kwh"), 0) / tot * 100, 0) if tot > 0.05 else 0}, True


def batteri_pris_med_slid(L: Laeser) -> Resultat:
    r, tot = _regnskab(L)
    if r is None:
        return None, {}, False
    sol = tal(L.st("number.wattlas_solcelle_slid"), 0.10)
    bp = L.st("sensor.batteri_brugspris")
    if tot > 0.05:
        v = round((tal(r.get("grid_cost"), 0) + tal(r.get("other_kwh"), 0) * sol) / (tot * 0.95) + _slid(L), 2)
    else:  # puljen er tom: genopfyldningsprisen (sensor.batteri_brugspris) i stedet for ren solpris
        v = round(tal(bp), 2) if er_tal(bp) else round(sol / 0.95 + _slid(L), 2)
    return v, {}, True


def hus_strompris_kontant(L: Laeser) -> Resultat:
    l, fg, fb, _fs = _hus(L)
    buy = tal(L.st("sensor.emhass_ui_koebspris"), 0)
    bk = tal(L.st("sensor.batteri_kontantpris"), 0)
    g = tal(L.st("sensor.emhass_m_grid_out_total_power"), 0)
    s = L.st("sensor.emhass_ui_salgspris")
    ok = _hus_tilgaengelig(L)
    return (round((fg * buy + fb * bk) / l, 2) if ok else None), \
        {"eksport_w": round(max(-g, 0), 0), "tjener_pr_kwh": round(tal(s, 0), 2) if g < -50 and er_tal(s) else None}, ok


@dataclass(frozen=True)
class Beskrivelse:
    noegle: str        # unique_id og objekt-id (samme som den gamle skabelon: entity_id og historik bevares)
    navn: str
    ikon: str
    beregn: Callable[[Laeser], Resultat]
    kilder: tuple[str, ...] | Callable[[Laeser], tuple[str, ...]]  # en funktion, når kilderne står i en indstilling
    enhed: str | None = "DKK/kWh"
    device_class: str | None = None
    state_class: str | None = None
    minut: bool = False  # bruger now(): genberegnes også hvert minut, som en skabelon
    domaene: str = "sensor"  # eller binary_sensor (binary_sensor.py)
    til_s: float = 0  # binary_sensor: delay_on – sand så længe uden afbrydelse, før den slår til
    fra_s: float = 0  # binary_sensor: delay_off
    hvert: str | None = None  # med minut: sekundmønster (fx "/10" = hvert 10. sekund) i stedet for hvert minut
    kl: tuple[int, int, int] | None = None  # regnes på et tidspunkt hver dag (trigger: time at), fx (23, 59, 30)
    husk: bool = False
    klasse: str | None = None  # en særlig entitetsklasse ("storm": henter vejrudsigten) i stedet for Beregnet
    start: bool = False  # husk-sensor, der også regner ved opstart (skabelonens homeassistant start-udløser)  # trigger-skabelon med `this`: tilstand og egenskaber gendannes, og der regnes først ved næste udløser
    haendelse: str | None = None  # en hændelse (trigger: event): beregn(hændelsens data) i stedet for kilder; det sidste gendannes ved opstart
    kun: Callable[[Any], bool] | None = None  # oprettes kun, når kun(hass) er sand (fx kun for de kanaler, der er flyttet til Python)


_PLAN = ("sensor.p_batt_forecast", "sensor.p_grid_forecast", "sensor.unit_load_cost", "sensor.unit_prod_price", "binary_sensor.emhass_ui_plan_frisk",
         "number.wattlas_solcelle_slid", "number.wattlas_slid")
_HUS = ("sensor.emhass_m_load_w_totalpower", "sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_battery_output_w_power", "sensor.emhass_ui_koebspris")
_REGNSKAB = ("sensor.emhass_besparelse_regnskab", "sensor.batteri_brugspris", "number.wattlas_slid", "number.wattlas_solcelle_slid")

SENSORER = (
    Beskrivelse("batteri_brugspris", "Pris for at bruge batteriet", "mdi:battery-sync", batteri_brugspris, _PLAN),
    Beskrivelse("hus_strompris_nu", "Husets strømpris med slid", "mdi:home-lightning-bolt", hus_strompris_nu,
                _HUS + ("sensor.batteri_pris_med_slid", "number.wattlas_solcelle_slid")),
    Beskrivelse("batteri_kontantpris", "Batteri kontantpris", "mdi:battery-heart-variant", batteri_kontantpris, _REGNSKAB),
    Beskrivelse("batteri_pris_med_slid", "Batteri pris med slid", "mdi:battery-sync", batteri_pris_med_slid, _REGNSKAB),
    Beskrivelse("hus_strompris_kontant", "Husets strømpris kontant", "mdi:home-currency-usd", hus_strompris_kontant,
                _HUS + ("sensor.batteri_kontantpris", "sensor.emhass_ui_salgspris")),
)
