"""Tidsreglerne og ferien som egne sensorer (før: skabeloner i wattlas_styring.yaml og wattlas_ferie.yaml, omskrivningen fase 3): den regel,
der gælder lige nu (reguleringen og solsalget læser den), og "ferie/ingen hjemme" (standby, og ferie-dagene udelukkes af husprognosen i
9 dage). Rene beregninger som 0.9.0's skabeloner – tests/test_regler.py. Reglerne selv (sensor.wattlas_regler) er en trigger-skabelon (YAML).
Ferien husker den sidste udelukkelse i sine egenskaber som skabelonen (`this`) – også efter en genstart (binary_sensor.py gendanner dem)."""
from __future__ import annotations

import time
from collections.abc import Mapping

from .inddata import heltal
from .strompris import Beskrivelse, Laeser, Resultat, som_skabelon, tal

REGLER, ARBEJDSDAG = "sensor.wattlas_regler", "binary_sensor.wattlas_arbejdsdag"
SOC, RESERVE = "sensor.emhass_m_battery_soc", "number.wattlas_reserve"
TYPER = ("lad", "ingen_netladning", "gem", "brug", "solsalg_stop", "saelg")
FERIE_EID = "binary_sensor.wattlas_ferie"
FRA, TIL, FERIE, INGEN, SIDEN = ("datetime.wattlas_ferie_fra", "datetime.wattlas_ferie_til", "switch.wattlas_ferie", "switch.wattlas_ingen_hjemme",
                                 "datetime.wattlas_alle_vaek_siden")


def _regel(L: Laeser) -> tuple[str, int, str]:
    from . import batterisalg  # (her: batterisalg indlæser reguler)
    nu = L.nu()
    hhmm = nu.strftime("%H:%M")
    t, soc, navn = "ingen", 80, ""
    holder = None  # en sælg-regel i sit tidsrum, men under sit mål: gælder kun, hvis ingen senere regel gør – og holder så batteriet (reguler.beslut)
    for r in L.attr(REGLER, "regler") or []:
        if t != "ingen" or not isinstance(r, Mapping) or not r.get("aktiv") or r.get("type") not in TYPER:
            continue
        rsoc = max(20, min(100, heltal(r.get("soc", 80), 80)))
        # 1.1.2 "sælg batteriet": kun med *Må sælge fra batteriet* til og en kanal, der kan – ellers som slået fra, så den næste regel gælder
        if r["type"] == "saelg" and not batterisalg.tilladt(L):
            continue
        if r["type"] == "saelg" and not 20 <= heltal(r.get("soc", 80), 0) <= 100:  # audit 7/12 fund 2: et mål uden for 20–100 gælder ikke (klemt
            continue  # til 20 solgte det MEST – en tom celle i appen gav 0); "lad" klemmes stadig (20 er dér det forsigtige)
        if "start" in r or "slut" in r:  # 1.1.1 engangsregel: kun fra start til slut (epoch s) – ugyldig/mangler = aldrig (ikke "altid")
            start, slut = tal(r.get("start"), 0), tal(r.get("slut"), 0)
            dag_ok = tid_ok = 0 < start < slut < float("inf") and start <= nu.timestamp() < slut
        else:
            d = r.get("dage", "alle")
            dag_ok = (d == "alle" or (d == "hverdage" and L.st(ARBEJDSDAG) == "on") or (d == "fridage" and L.st(ARBEJDSDAG) == "off")
                      or (d == "weekend" and nu.weekday() >= 5))
            fra, til = str(r.get("fra", "00:00")), str(r.get("til", "00:00"))
            tid_ok = (fra <= hhmm < til) if fra < til else (hhmm >= fra or hhmm < til)
        if dag_ok and tid_ok:
            # … og under sit mål eller reserven (ukendt = under) gælder den næste regel (review 1.1.2 fund 3: før gjaldt planen, og appen viste
            # "Regel aktiv: Sælg"). Findes der ingen, gælder reglen selv og holder batteriet, til dens tidsrum slutter (valgt efter
            # Fable-reviewet: planen kunne ellers lade fra nettet under målet og slippe igen ved målet)
            if r["type"] == "saelg" and not tal(L.st(SOC), -1) >= max(rsoc, tal(L.st(RESERVE), 100)):
                holder = holder or (r["type"], rsoc, str(r.get("navn", "")))
            else:
                t, soc, navn = r["type"], rsoc, str(r.get("navn", ""))
    return (t, soc, navn) if t != "ingen" or holder is None else holder


def aktiv_regel(L: Laeser) -> Resultat:
    t, soc, navn = _regel(L)
    return t, {"soc": soc, "navn": som_skabelon(navn)}, True


def _personer(L: Laeser) -> list:
    return [s for s in L.hass.states.async_all("person") if s.state not in ("unknown", "unavailable")]


def _vaek(L: Laeser, t: float, uden: float) -> bool:
    p = _personer(L)
    lc = max(s.last_changed for s in p).timestamp() if p else uden
    hs = tal(L.attr(SIDEN, "timestamp"), 0)
    return (L.st(INGEN) == "on" and len(p) > 0 and not any(s.state == "home" for s in p)
            and t - (hs if 0 < hs <= lc else lc) >= 86400)


def ferie(L: Laeser) -> Resultat:
    t = L.nu().timestamp()
    fra, til = tal(L.attr(FRA, "timestamp"), 0), tal(L.attr(TIL, "timestamp"), 0)
    paa = L.st(FERIE) == "on"
    periode = paa and 0 < fra < til
    gl = L.forrige if L.forrige is not None else (s.attributes if (s := L.hass.states.get(FERIE_EID)) is not None else {})  # = `this.attributes`
    if 0 < fra < til and fra < t and (paa or til <= t):
        udeluk = (fra, til)
    elif tal(gl.get("udeluk_til"), 0) > t - 9 * 86400:
        udeluk = (gl.get("udeluk_fra"), gl.get("udeluk_til"))
    else:
        udeluk = (None, None)
    return (_vaek(L, t, t) or (paa and 0 < fra <= t < til)), {
        "fra_ts": fra if periode else None, "til_ts": til if periode else None, "ingen_hjemme": _vaek(L, t, 0),
        "udeluk_fra": udeluk[0], "udeluk_til": udeluk[1]}, True


def _ferie_kilder(L: Laeser) -> tuple[str, ...]:
    return (FRA, TIL, FERIE, INGEN, SIDEN, *L.hass.states.async_entity_ids("person"))



def regler_gemt(d: Mapping, *_) -> Resultat:
    """Reglerne, kortet gemmer (hændelsen wattlas_regler_gem): højst 8; andet end en liste giver ingen regler. Gendannes ved opstart.
    1.1.1: en udløbet engangsregel (slut passeret) fjernes, når reglerne gemmes – den gælder alligevel aldrig mere (_regel)."""
    r = d.get("regler")
    nu = time.time()
    liste = [x for x in r if not (isinstance(x, Mapping) and 0 < tal(x.get("slut"), 0) <= nu)][:8] if isinstance(r, list) else []
    return len(liste), {"regler": som_skabelon(str(liste))}, True


SENSORER = (
    Beskrivelse("wattlas_regler", "Wattlas regler", "mdi:calendar-clock", regler_gemt, (), enhed=None, haendelse="wattlas_regler_gem"),
    Beskrivelse("wattlas_aktiv_regel", "Wattlas aktiv regel", "mdi:calendar-check", aktiv_regel, (REGLER, ARBEJDSDAG, SOC, RESERVE), enhed=None, minut=True),
    Beskrivelse("wattlas_ferie", "Wattlas ferie", "mdi:palm-tree", ferie, _ferie_kilder, enhed=None, domaene="binary_sensor", minut=True),
)
