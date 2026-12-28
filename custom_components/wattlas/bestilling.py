"""EMHASS-bestillingen i Python (omskrivningen fase 4 – før: variablerne i script.emhass_test_helios i emhass_forbindelse.yaml). Rene
beregninger, der giver det samme som skabelonerne på samme tilstand – tests/test_bestilling.py. Scriptet bruger dem først, når hele
bestillingen er flyttet; indtil da er de kun tvillinger."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import DOMAIN, FEJL_GRUND, HALVE_TIMER
from . import indstilling, ladekurve
from .batterisalg import tilladt
from .inddata import heltal
from .kilder import as_timestamp, rund
from .plan import kandidat
from .strompris import Laeser, er_tal, koeb, salg, tal, tarif, uden_sol

_LOGGER = logging.getLogger(__name__)
# (1.1.14) elbil uden afgangstid: så mange halve timer skal have en kendt pris, før en ladning lægges. Fra ca. kl. 06, til morgendagens priser kommer
# (ca. kl. 13), er der færre – den næste nat kendes ikke, og bilen ville få dagens dyrere timer. Er ladningen allerede lagt, gælder den (lagt)
UDEN_FRIST_MIN = 36
SPOT, SOL = "sensor.wattlas_spotpris", "text.wattlas_solprognose_entitet"
_T = {k: f"number.wattlas_{k}" for k in ("nettarif_lav", "nettarif_hoej", "nettarif_spids", "elafgift", "tillaeg", "salg_nettarif", "salg_gebyr")}


def _g(p: Any, k: str) -> Any:
    """Som skabelonernes `p.k`: en nøgle i en ordbog, ellers udefineret (None)."""
    return p.get(k) if isinstance(p, Mapping) else None


def _lokal(ts: float, fmt: str) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime(fmt)  # som timestamp_custom(fmt, true)


def prognose(L: Laeser, start_ts: float) -> dict:
    """Sol, købs- og salgspris pr. halve time fra nu: horisonten er alle kendte priser, men aldrig længere end solprognosen og højst 72
    halvtimer. En halvtime uden to solværdier eller uden pris er en fejl (`fejl`); vintertidens gentagne kl. 02 udfyldes med 0, når
    solprognosen er 0 lige før og efter. Som variablen `prognose` i script.emhass_test_helios. Uden solceller (valgt i opsætningen) er solen 0,
    og horisonten følger kun priserne."""
    ingen = uden_sol(L)
    pv = L.attr(L.st(SOL), "forecast") or []
    priser = (L.attr(SPOT, "raw_today") or []) + (L.attr(SPOT, "raw_tomorrow") or [])
    start = float(start_ts)
    pvt = [(as_timestamp(_g(p, "datetime"), 0), p) for p in pv]  # tidspunkterne tolkes én gang, ikke for hver halve time (audit 4/12 D5)
    prt = [(as_timestamp(_g(p, "hour"), 0), p) for p in priser]
    trin = min(3600, max(900, as_timestamp(_g(priser[1], "hour"), 0) - as_timestamp(_g(priser[0], "hour"), 0))) if len(priser) > 1 else 3600
    slut_pris = start
    for pt, p in prt:
        if pt > 0 and er_tal(_g(p, "price")):
            slut_pris = max(slut_pris, pt + trin)
    slut_sol = start
    for pt, p in pvt:
        if pt > 0 and er_tal(_g(p, "watts")):
            slut_sol = max(slut_sol, pt + 900)
    n = min(72, max(0, int(((slut_pris if ingen else min(slut_pris, slut_sol)) - start) / 1800)))
    T = {k: tal(L.st(e), 0) for k, e in _T.items()}
    ud: dict[str, list] = {"pv": [], "koeb": [], "salg": [], "fejl": []}
    for i in range(n):
        ts = start + i * 1800
        watts = [0.0, 0.0] if ingen else [float(_g(p, "watts")) for t, p in pvt if ts <= t < ts + 1800 and er_tal(_g(p, "watts"))]
        slot_priser, time_pt, time_pris = [], 0, None
        for pt, p in prt:
            if ts <= pt < ts + 1800 and er_tal(_g(p, "price")):
                slot_priser.append(float(_g(p, "price")))
            elif pt <= ts < pt + 3600 and pt > time_pt and er_tal(_g(p, "price")):
                time_pt, time_pris = pt, float(_g(p, "price"))
        if not slot_priser and time_pris is not None:
            slot_priser = [time_pris]
        # Helios kan udelade den gentagne nattetime ved vintertid: kun tomme intervaller i anden kl. 02-time, med 0 lige før og efter
        gentaget = (_lokal(ts, "%H") == "02" and _lokal(ts, "%Y-%m-%d %H:%M") == _lokal(ts - 3600, "%Y-%m-%d %H:%M")
                    and _lokal(ts, "%z") != _lokal(ts - 3600, "%z"))
        if not watts and gentaget:
            time_start = ts - int(_lokal(ts, "%M")) * 60
            foer = [tal(_g(p, "watts"), None) for t, p in pvt if t == time_start - 900]
            efter = [tal(_g(p, "watts"), None) for t, p in pvt if t == time_start + 3600 and t != time_start - 900]
            if foer == [0.0] and efter == [0.0]:
                watts = [0.0, 0.0]
        if len(watts) == 2 and slot_priser:
            h = int(_lokal(ts, "%H"))
            net = T["nettarif_" + tarif(h)]
            spot = sum(slot_priser) / len(slot_priser)
            ud["pv"].append(rund(sum(watts) / 2, 2))
            ud["koeb"].append(rund(koeb(spot, net, T["elafgift"], T["tillaeg"]), 6))
            ud["salg"].append(rund(salg(spot, T["salg_nettarif"], T["salg_gebyr"]), 6))
        else:
            ud["fejl"].append(_lokal(ts, "%d/%m %H:%M %z"))
    return {**ud, "intervaller": n}


def _raekker(raw: Any) -> dict[str, float]:
    """[[tidspunkt, værdi], …] (liste eller JSON-tekst) → {"tidspunkt": værdi} for rækker med to felter og et tal."""
    rows = (json.loads(raw) if isinstance(raw, str) else raw) or []
    return {str(heltal(r[0], 0)): float(r[1]) for r in rows if len(r) == 2 and er_tal(r[1])}


def hus(L: Laeser, prognose_: dict, start_ts: float, vejr: dict | None) -> dict:
    """Husets forbrug pr. halve time: gennemsnittet af samme klokkeslæt de sidste 7 døgn (lokal tid – over sommer-/vintertid er et døgn
    23 eller 25 timer), justeret for kulde (vejrudsigten mod ugens temperatur), i ferien halvtimens laveste. Efter en ferie bruges dagene
    uden for den og ellers langtidsstatistikken. Mangler historik, bruges det nuværende forbrug (eller 500 W). Som variablen `hus`."""
    kulde = tal(L.st("number.wattlas_kulde_w_pr_grad"), 0)
    Ld = _raekker(L.attr("sensor.emhass_husforbrug_historik", "data"))
    salg = {str(heltal(x, 0)) for x in L.attr("sensor.emhass_husforbrug_historik", "salg") or []}  # (1.1.0: halvtimer med salg fra batteriet – K7)
    Td = _raekker(L.attr("sensor.emhass_udetemperatur_historik", "data"))
    vejr_id = L.st("text.wattlas_vejr_entitet")
    fc = vejr[vejr_id]["forecast"] if isinstance(vejr, Mapping) and isinstance(vejr.get(vejr_id), Mapping) else []
    Fd = {str(int((ft // 3600) * 3600)): float(_g(f, "temperature")) for f in fc
          if (ft := as_timestamp(_g(f, "datetime"), 0)) > 0 and er_tal(_g(f, "temperature"))}
    nu_temp = L.st("sensor.wattlas_udetemperatur")
    fs = L.hass.states.get("binary_sensor.wattlas_ferie")
    fe = fs.attributes if fs is not None else {}
    ff, ft_, uf, ut = (tal(fe.get(k), 0) for k in ("fra_ts", "til_ts", "udeluk_fra", "udeluk_til"))
    vaek = fe.get("ingen_hjemme") == True  # noqa: E712  (som skabelonens `== true`)
    LLd = _raekker(L.attr("sensor.wattlas_husforbrug_lang", "data") if ut > uf and ut > L.nu().timestamp() - 9 * 86400 else None)
    liste: list = []
    fejl = ferie = 0
    juster = 0
    for i in range(heltal(prognose_["intervaller"], 0)):
        ts = int(float(start_ts) + i * 1800)
        lt = dt_util.as_local(dt_util.utc_from_timestamp(ts))
        a, t, u = [], [], []
        sprunget = False  # (en dag med salg fra batteriet i denne halvtime er sprunget over – B1)
        for k in range(1, 10):
            kt = int((lt - timedelta(days=k)).timestamp())
            sprunget = sprunget or str(kt) in salg
            if (key := str(kt)) in Ld and key not in salg:  # (som ferien: husets måling under salg fra batteriet er upålidelig)
                if k < 8:
                    a.append(Ld[key])
                if not uf <= kt < ut:
                    u.append(Ld[key])
            if k < 8 and (tkey := str((kt // 3600) * 3600)) in Td:
                t.append(Td[tkey])
        nylig = ut > uf and uf < ts - 86400 and ut > ts - 9 * 86400
        if nylig and len(u) < 3:
            for k in range(10, 61):
                if len(u) >= 7:
                    continue
                kt = int((lt - timedelta(days=k)).timestamp())
                if (key := str((kt // 3600) * 3600)) in LLd and not uf <= kt < ut:
                    u.append(LLd[key])
        # (B1 5/12: mangler der dage, fordi batteriet solgte i halvtimen (fx hver aften en uge i træk), så også dag 8–9, før reserven)
        v = u[:7] if nylig and len(u) >= 3 else a if len(a) >= 3 or not sprunget else u
        fer = vaek or ff <= ts < ft_
        if len(v) >= 3:
            base = sum(v) / len(v)
            fkey = str((ts // 3600) * 3600)
            tf = Fd[fkey] if fkey in Fd else (float(nu_temp) if er_tal(nu_temp) else None)
            t7 = sum(t) / len(t) if len(t) >= 3 else None
            adj = kulde * (t7 - tf) if (t7 is not None and tf is not None and min(t7, tf) < 15) else 0
            adj = max(-1500, min(3000, adj))
            juster += adj
            ferie += fer
            liste.append(max(150, rund((min(a + u) if fer else base) + adj, 0)))
        else:  # for lidt historik: den forrige halvtimes prognose, ellers det nuværende forbrug (uden elbil og forbrugere), ellers 500 W
            fejl += 1
            nu = L.st("sensor.emhass_m_load_w_totalpower")
            nu = max(0, float(nu) - tal(L.st("sensor.wattlas_elbil_effekt"), 0) - tal(L.st("sensor.wattlas_forbrugere_effekt"), 0)) if er_tal(nu) else nu
            if L.st("switch.wattlas_batterisalg_aktiv") == "on":  # (B1 5/12: husets måling under salg fra batteriet er upålidelig – ca. 50 W)
                nu = "unknown"
            ferie += fer
            liste.append(rund(max(150, min(a + u) if fer and a + u else (sum(v) / len(v)) if v else liste[-1] if sprunget and liste
                                  else (float(nu) if er_tal(nu) else 500)), 0))
    return {"ok": len(liste) == heltal(prognose_["intervaller"], 0), "liste": liste, "fejl": fejl, "kwh": rund(sum(liste) / 2000, 1),
            "kulde_kwh": rund(juster / 2000, 1), "vejr_timer": len(Fd), "ferie": ferie}


def _n(L: Laeser, navn: str, std: float | None) -> float | None:
    return tal(L.st(f"number.wattlas_{navn}"), std)


def _eksport(L: Laeser) -> float:
    """1.1.3: eksportloftet – aldrig over inverterens eget salgsloft, når det kan læses (batterisalg.eksportloft); ukendt = 0."""
    from .batterisalg import eksportloft
    return eksportloft(L, 0)


def maks_soc(L: Laeser) -> float:
    """Højeste batteriniveau i planen: brugerens (0 = 100 %), mindst reserven og 50 %. Som variablen `maks_soc`."""
    return max(50, _n(L, "reserve", 15), min(100, _n(L, "maks_soc", 0) or 100))


EFF = 0.95  # batteriets virkningsgrad hver vej (som battery_charge/discharge_efficiency nedenfor)


def soc_trin(L: Laeser, soc: float, start_ts: float) -> float:
    """1.1.4: EMHASS (og den lette hjerne) regner trin 0 som en hel halv time fra soc_init – række i er SOC ved trinnets SLUTNING. Midt i
    trinnet var række 0 derfor for høj (målt: 5 min før trinnets slutning planlagde den 30 min ladning mere og lagde intet i det næste).
    soc_init trækkes så meget tilbage, som planen for det igangværende trin (planvalgets række, kun for dette trin) flytter batteriet i den
    forløbne tid: række 0 bliver nuværende SOC + effekten i den tid, der er tilbage. Effekten er EMHASS' P_batt (+ = afladning)."""
    r = L.attr("sensor.emhass_planvalg", "row") or []
    gaaet_h, kap_wh = (L.nu().timestamp() - float(start_ts)) / 3600, _n(L, "batteri_kwh", 0) * 1000
    if not (isinstance(r, (list, tuple)) and len(r) == 4 and tal(r[0], -1) == float(start_ts) and er_tal(r[1]) and kap_wh > 0 and 0 < gaaet_h <= 0.5):
        return soc
    # shortcut: den gemte plans effekt er gættet på den nye plans – skifter planen midt i trinnet (fx fra hvile til ladning), er række 0 forkert
    # som før, til næste plan 5 min senere; ved bunden og toppen klipper basis soc_init (række 0 kan så stadig være skæv). Opgrader, hvis det ses i drift
    p = float(r[1])
    return soc + (p / EFF if p > 0 else p * EFF) * gaaet_h / kap_wh * 100


def basis(L: Laeser, prognose_: dict, soc: float, maks: float, charge_limit: float, discharge_limit: float,
          soc_init: float | None = None) -> dict:
    """EMHASS' faste felter (horisont, prognoser, batteri, net, slid) – EMHASS' egne standarder (90 %, 9 kW, ingen curtailment) sendes
    altid eksplicit. Som variablen `beregning_basis`. soc_init (1.1.4, soc_trin): startniveauet for trin 0 – klippet til [bund, højeste]
    (grænserne regnes stadig af den målte SOC)."""
    bund = max(5, min(_n(L, "reserve", 15), soc))
    # under gulvet (SOC < 5 %): planen bestilles fra gulvet – den kan så kun holde eller lade, og hver række består kontrollen (SOC ≥ 5). Før
    # kunne ingen plan godkendes, og Wattlas ladede ikke selv batteriet op igen (fund 26). Reguleringen skriver aldrig under 5 % (_kap).
    return {"prediction_horizon": heltal(prognose_["intervaller"], 0), "optimization_time_step": 30, "method_ts_round": "first",
            "weather_forecast_method": "list", "load_forecast_method": "naive", "load_cost_forecast_method": "list",
            "production_price_forecast_method": "list", "pv_power_forecast": prognose_["pv"], "load_cost_forecast": prognose_["koeb"],
            "prod_price_forecast": prognose_["salg"], "soc_init": max(min(soc if soc_init is None else soc_init, max(maks, soc)), bund) / 100, "battery_minimum_state_of_charge": bund / 100,
            "battery_maximum_state_of_charge": max(maks, soc) / 100, "maximum_power_to_grid": int(_eksport(L)),
            "compute_curtailment": max(prognose_["pv"]) > _eksport(L),
            "soc_final": max(min(_n(L, "slut_soc", 30), maks), bund) / 100, "battery_nominal_energy_capacity": int(_n(L, "batteri_kwh", 0) * 1000),
            "battery_charge_power_max": int(charge_limit), "battery_discharge_power_max": int(discharge_limit),
            "maximum_power_from_grid": int(max(1000, _n(L, "maks_netimport_w", 0))),  # (1.1.5: én importgrænse – før også min() med max_net_kw)
            # salg fra batteriet kun med indstillingen til og en kanal, der kan (1.1.0, batterisalg.py) – ellers som altid låst
            "number_of_deferrable_loads": 0, "set_use_battery": True, "set_nodischarge_to_grid": not tilladt(L), "continual_publish": False,
            "battery_charge_efficiency": EFF, "battery_discharge_efficiency": EFF, "weight_battery_discharge": max(0, min(1, _n(L, "slid", 0.25))),
            "weight_battery_charge": 0}


def storm_ekstra(L: Laeser, hh: Any, soc: float, maks: float, charge_limit: float, basis_: dict, hus_: dict, prognose_: dict) -> dict:
    """Stormvarsel (ikke i hvad-hvis): planen holder mindst 80 % (højst brugerens højeste og det, batteriet står på) og fylder op så langt,
    laderen og importloftet kan nå over horisonten. Som variablen `storm_ekstra`."""
    s = L.hass.states.get("binary_sensor.wattlas_storm")
    if not (hh is None and s is not None and s.state == "on"):
        return {}
    r = max(5, min(max(_n(L, "reserve", 15), 80), tal(maks, 100), tal(soc, 15)))
    kap = _n(L, "batteri_kwh", 0) * 1000
    fart = min(tal(charge_limit, 0), tal(basis_["maximum_power_from_grid"], 0) - (max(tal(x, 0) for x in hus_["liste"]) if hus_["ok"] else 3000))
    naa = tal(soc, 0) + (max(0, fart) * 0.95 * heltal(prognose_["intervaller"], 0) / 2 / kap * 100 if kap > 0 else 0) - 5
    return {"battery_minimum_state_of_charge": r / 100, "soc_final": max(r, min(tal(maks, 100), naa)) / 100}


def _today_at(L: Laeser, tid: Any):
    """Som skabelonernes today_at(): i dag kl. tid (lokal); en ugyldig tid fejler (som skabelonen – scriptet stopper)."""
    if not tid:
        return dt_util.start_of_local_day(L.nu())
    t = dt_util.parse_time(str(tid))
    if t is None:
        raise ValueError(f"ugyldig tid {tid!r}")
    return datetime.combine(dt_util.start_of_local_day(L.nu()).date(), t, tzinfo=dt_util.get_default_time_zone())


def straek(i: int, wh: float, p_maks: float, imp: float, hus: list) -> tuple[int, int] | None:
    """Elbil uden afgangstid: (antal halve timer, effekt) for en ladning, der begynder i halve time i. Pladsen under importloftet regnes af husets
    forbrug i selve strækket – ikke af horisontens højeste: én spids på et andet tidspunkt holdt bilen ude af planen, og uden en frist er der ingen
    nødladning til at redde den (review 1.1.14). None = den kan ikke nås her."""
    top = 0.0
    for j in range(i, len(hus)):
        top = max(top, tal(hus[j], 0))
        if (ep := int(math.floor(min(p_maks, imp - top)))) < 1100:
            return None
        if (j - i + 1) * ep >= wh * 2:
            return j - i + 1, ep
    return None


def billigste(starter, wh: float, p_maks: float, imp: float, hus: list, pr: dict, mk: float | None = None) -> tuple[int, int, int] | None:
    """Elbil uden afgangstid (1.1.14): (begyndelse, antal halve timer, effekt) for det billigste stræk i de kendte priser. Ved samme pris (± 1 øre
    pr. kWh) det tidligste – ellers kunne et lige så billigt stræk længere fremme skubbe bilen foran sig ved hver ny plan. Strøm, solen dækker, koster
    det, den kunne sælges for. mk: en plug-in-hybrids grænse, som hele strækket skal holde. None = intet stræk."""
    r = {}
    for i in starter:
        if (b := straek(i, wh, p_maks, imp, hus)) is None or mk is not None and max(pr["koeb"][i:i + b[0]]) > mk:
            continue
        sol = [min(b[1], max(0.0, tal(s, 0) - tal(h, 0))) / b[1] for s, h in zip(pr["pv"][i:i + b[0]], hus[i:])]
        r[i] = (sum(s * v + (1 - s) * k for s, v, k in zip(sol, pr["salg"][i:], pr["koeb"][i:])) / b[0], *b)
    return next(((i, *b) for i, (p, *b) in r.items() if p <= min(x[0] for x in r.values()) + 0.01), None)


def lagt(L: Laeser, nu) -> int | None:
    """Elbil uden afgangstid: hvor mange halve timer til den ladning, den seneste plan lagde (0 = nu). Uden den blev en ladning midt på dagen, lagt
    aftenen før, taget ud igen om formiddagen – og kl. 13 kunne den næste middag være billigere, dag efter dag. En plan ældre end to timer tæller ikke: den er fra en
    tidligere tilslutning (sensoren udgives kun, når bilen er med i planen)."""
    s = L.hass.states.get("sensor.wattlas_lader_plan")
    if s is None or (nu - s.last_reported).total_seconds() > 7200:
        return None
    start = nu.timestamp() // 1800 * 1800
    t = [as_timestamp(x["date"], 0) for x in (s.attributes.get("deferrables_schedule") or []) if tal(x.get("wattlas_lader_plan"), 0) > 50]
    return min((int((x - start) / 1800) for x in t if x >= start), default=None)


def fb_ekstra(L: Laeser, hh: Any, prognose_: dict, hus_: dict, basis_: dict) -> dict:
    """De udskydelige laster i prioritetsorden: de fleksible forbrugere (timer klippet til fristen) og elbilen, når den skal være klar til
    et klokkeslæt (effekten under det, importloftet har plads til oven på husets højeste forbrug – en last, der ikke kan nås, gør hele
    planen uløselig). Som variablen `fb_ekstra`."""
    nu, n_int = L.nu(), heltal(prognose_["intervaller"], 0)
    laster, ef, billige, blok = [], 0, None, True  # ef: elbilens første halve time; blok: bilen i ét stræk
    for i in range(1, 4):
        f = f"wattlas_forbruger{i}"
        aktiv = L.st(f"switch.{f}_aktiv") == "on"
        med = aktiv if hh is None else (hh.get("forbruger", aktiv) and (aktiv or i == 1))
        P = tal(L.st(f"number.{f}_effekt"), 0)
        rest = rund(max(0, tal(L.st(f"number.{f}_timer"), 0) - tal(L.st(f"number.{f}_koert"), 0)) * 2, 0) / 2
        if med and P >= 100 and rest > 0:
            dl = _today_at(L, L.st(f"time.{f}_faerdig"))
            if dl <= nu:
                dl += timedelta(days=1)
            slut = max(1, min(int((dl.timestamp() - nu.timestamp()) / 1800), n_int))
            laster.append([P, min(rest, slut / 2), slut, "p_deferrable0" if i == 1 else f"{f}_plan", "Wattlas fleksibel forbruger" + ("" if i == 1 else f" {i}")])
    ev = L.hass.states.get("sensor.wattlas_lader")
    plan_kwh = (ev.attributes.get("plan_kwh", ev.attributes.get("rest_kwh")) if ev is not None else None)  # (Fable-audit 1.1.13 #11: under skønnet resten af det)
    if (L.st("select.wattlas_lader_tilstand") == "klar" and ev is not None and (nu - ev.last_reported).total_seconds() < 300
            and ev.state != FEJL_GRUND and ev.attributes.get("tilsluttet") != False and tal(plan_kwh, 0) > 0.1):  # noqa: E712
        hp = max(tal(x, 0) for x in hus_["liste"]) if hus_["ok"] else 3000
        ep = int(math.floor(min(tal(ev.attributes.get("p_maks_w"), 0), tal(basis_["maximum_power_from_grid"], 0) - hp)))
        # (1.1.14) laderens egen frist med dato: med en weekendtid er "klar kl. 09:00" fredag formiddag først i morgen
        ed = dt_util.parse_datetime(str(ev.attributes.get("frist")))
        if ed is None or ed <= nu:
            ed = _today_at(L, ev.attributes.get("klar") or "07:00")
            if ed <= nu:
                ed += timedelta(days=1)
        es = max(1, min(int((ed.timestamp() - nu.timestamp()) / 1800), n_int))
        if uden_frist := ev.attributes.get("frist") is False:  # (1.1.14) ingen afgangstid: hele den kendte horisont
            es = max(1, n_int)
        et = min(int(math.ceil(tal(plan_kwh, 0) * 2000 / ep)) / 2, es / 2) if ep >= 1100 else 0  # (6 A på én fase ved 205 V er 1230 W)
        if er_tal(mk := ev.attributes.get("maks_kr")):  # plug-in-hybrid: kun de halve timer, hvor strøm er billigere end benzin – laderen afviser resten
            billige = [i for i, kr in enumerate(prognose_["koeb"][:es]) if kr <= float(mk)]
            if et := min(et, len(billige) / 2):
                # EMHASS kender kun ét vindue. Ligger de billigste halve timer i ét billigt stykke, er det vinduet (så kan bilen ikke havne i dyre
                # timer imellem) – ellers fra den første til den sidste billige. Den lette hjerne får selve listen (HALVE_TIMER)
                bedst = sorted(billige, key=lambda i: (prognose_["koeb"][i], i))[:int(et * 2)]
                ef, sidst = min(bedst), max(bedst)
                if all(i in billige for i in range(ef, sidst)):
                    while ef - 1 in billige:
                        ef -= 1
                    while sidst + 1 in billige:
                        sidst += 1
                else:
                    ef, sidst = billige[0], billige[-1]
                    blok = False  # (Fable-review 1.1.13 #7) billige timer i flere stykker: ingen tvungen blok hen over de dyre, som laderen springer over
                es = sidst + 1
        i_gang, hybrid = ev.attributes.get("i_gang") is True, er_tal(mk)
        if uden_frist and not i_gang and n_int < UDEN_FRIST_MIN and (foer := lagt(L, nu)) is None:
            et = 0
        elif uden_frist and not (i_gang and hybrid):
            hus = hus_["liste"] if hus_["ok"] and len(hus_["liste"]) == n_int else [hp] * n_int
            # i gang: fra nu · om formiddagen: dér, hvor den er lagt (eller lige før, når den ellers ikke når det) · ellers frit
            starter = [range(1)] if i_gang else [range(n_int)] if n_int >= UDEN_FRIST_MIN else [range(j, j + 1) for j in range(min(foer, n_int - 1), -1, -1)]
            # er der ikke plads til det hele i ét stræk, lægges en del: er bilen først i gang, lader den selv videre til målet
            dele = (1,) if hybrid and ep >= 1100 else (1, .5, .25)
            if b := next((b for d in dele for x in starter if (b := billigste(x, tal(plan_kwh, 0) * 1000 * d, tal(ev.attributes.get("p_maks_w"), 0),
                                                                            tal(basis_["maximum_power_from_grid"], 0), hus, prognose_, float(mk) if hybrid else None))), None):
                ef, n, ep = b
                et, es, blok = n / 2, ef + n, True
                # er der ikke plads til bilen og en fleksibel forbruger på samme tid, må planen flytte bilen senere – ellers røg forbrugeren ud
                if not i_gang and sum(x[0] for x in laster if x[2] > ef) + ep + max(tal(h, 0) for h in hus[ef:es]) > tal(basis_["maximum_power_from_grid"], 0):
                    es = n_int
        # (18/12) bilen lader allerede: planen regner med den fra nu, i ét stræk. En plug-in-hybrid kun, når de billige halve timer hænger sammen
        # fra nu og rækker til hele ladningen (Fable-audit 1.1.13 #5) – ellers bestemmer de billige halve timer som før
        n_et = int(math.ceil(et * 2))
        if et > 0 and ev.attributes.get("i_gang") is True and (not er_tal(mk) or billige is not None and all(i in billige for i in range(n_et))):
            ef, es = 0, max(1, min(es, n_et))
        if et > 0:
            laster.append([ep, et, es, "wattlas_lader_plan", "Wattlas elbil"])
    n = len(laster)
    if not n:
        return {}
    # (18/12) elbilen i ét stræk (single_constant): ingen planlagte pauser midt i ladningen
    return {"number_of_deferrable_loads": n, "nominal_power_of_deferrable_loads": [x[0] for x in laster], "minimum_power_of_deferrable_loads": [0] * n,
            "operating_hours_of_each_deferrable_load": [x[1] for x in laster], "start_timesteps_of_each_deferrable_load": [ef if x[3] == "wattlas_lader_plan" else 0 for x in laster],
            "end_timesteps_of_each_deferrable_load": [x[2] for x in laster], "treat_deferrable_load_as_semi_cont": [True] * n,
            "set_deferrable_load_single_constant": [x[3] == "wattlas_lader_plan" and blok for x in laster], "set_deferrable_startup_penalty": [0] * n, "set_deferrable_max_startups": [0] * n,
            "custom_deferrable_forecast_id": [{"entity_id": f"sensor.{x[3]}", "unit_of_measurement": "W", "friendly_name": x[4]} for x in laster],
            **({HALVE_TIMER: [billige if x[3] == "wattlas_lader_plan" else None for x in laster]} if billige else {})}


def hh_ekstra(L: Laeser, hh: Any, soc: float, maks: float, soc_init: float | None = None) -> dict:
    """Hvad-hvis (et andet batteri, reserve, importloft, slid): felterne, der afviger fra den rigtige plan; resultatet publiceres som hh_*.
    Som variablen `hh_ekstra`. soc_init (1.1.4): som i basis – midt i trinnet (soc_trin), omregnet til det andet batteri."""
    if hh is None:
        return {}
    r = max(5, min(tal(hh.get("reserve", 15), 15), tal(soc, 15)))
    ka = _n(L, "batteri_kwh", 0)
    kn = tal(hh.get("batteri_kwh", ka), ka)
    f = ka / kn if kn >= 1 and ka > 0 else 1
    slut = max(min(tal(hh.get("slut_soc", 30), 30), maks), r)
    s = max(tal(soc, 15), r)  # under 5 %: fra gulvet som den rigtige plan (ellers kan EMHASS ikke løse den – audit 3/12 C8)
    batt = ({"battery_charge_power_max": 0, "battery_discharge_power_max": 0, "soc_final": s / 100} if kn < 1
            else {"battery_nominal_energy_capacity": int(kn * 1000), "soc_init": min(tal(maks, 100), max(tal(soc if soc_init is None else soc_init, 15), r) * f) / 100,
                  "battery_minimum_state_of_charge": min(tal(maks, 100) - 5, r * f) / 100, "soc_final": min(tal(maks, 100), slut * f) / 100} if f != 1 else {})
    return {"battery_minimum_state_of_charge": r / 100, "soc_final": slut / 100,
            "maximum_power_from_grid": int(max(1000, min(_n(L, "maks_netimport_w", 0), tal(hh.get("max_net_kw", 0), 0) * 1000 or 99999))),
            "weight_battery_discharge": max(0, min(1, tal(hh.get("slid", 0.25), 0.25))), "publish_prefix": "hh_", **batt,
            **({"set_nodischarge_to_grid": False} if hh.get("batterisalg") in (True, "True", "true", "on") else {})}  # (1.1.0: regnes, styres ikke)


def uden_laveste(fb: dict) -> dict:
    """Uløselig plan: den laveste prioritet tages ud (elbilen beholdes til sidst, når den står sidst). Som scriptets genforsøg."""
    ids = [x["entity_id"] for x in fb["custom_deferrable_forecast_id"]]
    n = len(ids)
    if n <= 1:
        return {}
    r = n - 2 if ids[-1] == "sensor.wattlas_lader_plan" else n - 1
    return {"number_of_deferrable_loads": n - 1, **{k: v[:r] + v[r + 1:] for k, v in fb.items() if k != "number_of_deferrable_loads"}}


def resultater_ok(L: Laeser, publiceret_fra: float, status: Any, charge_limit: float, discharge_limit: float, start_ts: float, pre: str = "") -> bool:
    """EMHASS' publicerede tal er nye (efter publiceringen), Optimal, tal, inden for grænserne og for den halvtime, planen blev bestilt
    i. Som variablen `resultater_ok`. 1.1.10: også "Optimal (Incumbent)" – EMHASS nåede tidsgrænsen, men planen overholder alle begrænsninger (den er
    bare ikke bevist billigst). "Optimal (Relaxed)" godtages ikke: dér er begrænsninger droppet. pre: publiceringens præfiks (1.1.5: den skånsomme plan)."""
    for e in ("optim_status", "p_batt_forecast", "soc_batt_forecast", "p_grid_forecast"):
        s = L.hass.states.get(f"sensor.{pre}{e}")
        if s is None or s.state in ("unknown", "unavailable") or s.last_reported.timestamp() < float(publiceret_fra):
            return False
    b, soc, g = (L.st(f"sensor.{pre}{x}") for x in ("p_batt_forecast", "soc_batt_forecast", "p_grid_forecast"))
    return (heltal(status, 0) == 200 and L.st(f"sensor.{pre}optim_status").lower() in ("optimal", "optimal (incumbent)") and er_tal(b) and er_tal(soc) and er_tal(g)
            and -charge_limit <= tal(b, 99999) <= discharge_limit and 5 <= tal(soc, -1) <= 100
            and -_eksport(L) <= tal(g, 99999) <= _n(L, "maks_netimport_w", 0)
            and (L.nu().timestamp() // 1800) * 1800 == float(start_ts))


_UD = (("sensor.p_batt_forecast", "battery_scheduled_power", "p_batt_forecast"), ("sensor.p_grid_forecast", "forecasts", "p_grid_forecast"),
       ("sensor.p_load_forecast", "forecasts", "p_load_forecast"), ("sensor.p_pv_forecast", "forecasts", "p_pv_forecast"),
       ("sensor.soc_batt_forecast", "battery_scheduled_soc", "soc_batt_forecast"))


def plan_ud(L: Laeser, pre: str = "") -> dict:
    """EMHASS' publicerede plan (højst 48 halvtimer) som [[tidspunkt, værdi], …] pr. serie – kandidaten til den gemte plan. Som
    `candidate_event.output`. pre: publiceringens præfiks (EMHASS sætter det foran både sensoren og rækkens nøgle)."""
    return {k: [[int(as_timestamp(_g(p, "date"), 0)), tal(_g(p, pre + k) if isinstance(p, Mapping) else None, None)]
                for p in (L.attr(f"sensor.{pre}{k}", a) or [])[:48]] for _, a, k in _UD}


# ---------------- 1.1.5 skånsom ladning: et planvalg, reguleringens grænser er uændrede ----------------
SKAANSOM = "number.wattlas_skaansom_ladeeffekt_w"
SKAANSOM_PRE = "skaansom_"  # den bløde plan publiceres kun til sammenligningen (sensor.skaansom_*); valgt → publiceres igen uden præfiks
# shortcut: fast loft (kr. over planens horisont, ikke pr. døgn og ikke et valg) – gør det til en indstilling, hvis brugerne beder om det
SKAANSOM_KR = 1.0
SKAANSOM_SOC = 0.5  # procentpoint: EMHASS' afrunding og den lette hjernes SOC-gitter (det følger ladeeffekten) må ikke afgøre valget
_HUSK = f"{DOMAIN}_skaansom"  # hass.data: en afvist blød plan beregnes ikke igen i samme halvtime (samme grænser) – Yellow regner ikke dobbelt


def skaansom_bandt(H: dict, graense: float) -> bool:
    """(a) Lader den hårde plan fra nettet hårdere end den bløde grænse? Kun da kan planerne være forskellige på en måde, der betyder noget:
    reguleringen styrer kun netladningens effekt efter planen – solen lader, som inverteren selv vil (EMHASS har kun én ladegrænse)."""
    return any(-tal(b[1], 0) > graense + 50 and tal(g[1], 0) > 150 for b, g in zip(H["p_batt_forecast"], H["p_grid_forecast"]))


def skaansom_grund(H: dict, S: dict, koeb_: list, salg_: list, slid: float) -> str:
    """Den bløde plan S mod den hårde H (begge plan_ud, godkendt af kandidat): "" = brug den bløde, ellers grunden til den hårde.
    (b) højst SKAANSOM_KR dyrere (net + slid) · (c) aldrig mindre i batteriet før et trin, hvor den hårde aflader/sælger, samme højeste og
    samme slut-SOC (± SKAANSOM_SOC). Række i er SOC ved trinnets SLUTNING – før trin i er række i−1 (trin 0: begge fra soc_init)."""
    hb, hg, hs = ([tal(x[1], 0) for x in H[k]] for k in ("p_batt_forecast", "p_grid_forecast", "soc_batt_forecast"))
    sb, sg, ss = ([tal(x[1], 0) for x in S[k]] for k in ("p_batt_forecast", "p_grid_forecast", "soc_batt_forecast"))
    if [x[0] for x in H["soc_batt_forecast"]] != [x[0] for x in S["soc_batt_forecast"]] or not hs:
        return "planerne dækker ikke de samme halve timer"
    for i in range(1, len(hs)):
        if hb[i] > 50 and ss[i - 1] < hs[i - 1] - SKAANSOM_SOC:
            return f"mindre i batteriet før afladningen kl. {_lokal(H['soc_batt_forecast'][i][0], '%H:%M')}"
    if max(ss) < max(hs) - SKAANSOM_SOC:
        return "når ikke samme højeste batteriniveau"
    if ss[-1] < hs[-1] - SKAANSOM_SOC:
        return "mindre i batteriet ved planens slutning"

    def kr(b: list, g: list) -> float:
        return sum((max(gi, 0) * k - max(-gi, 0) * s + slid * max(bi, 0)) / 2000 for bi, gi, k, s in zip(b, g, koeb_, salg_))
    ekstra = kr(sb, sg) - kr(hb, hg)
    return f"{ekstra:.2f}".replace(".", ",") + " kr. dyrere" if ekstra > SKAANSOM_KR else ""


def _sek(t0: float) -> str:
    return f"{time.monotonic() - t0:.1f}".replace(".", ",")  # den ekstra beregningstid (på en Yellow kan den kun ses her)


async def skaansom(hass: HomeAssistant, L: Laeser, emhass, bestilt: dict, H: dict, start_ts: float, p: dict, publ: dict, laster: dict,
                   cl: float, dl: float) -> tuple[dict, str]:
    """Den hårde plan H er publiceret og godkendt. Er den bløde grænse sat og bandt den, regnes planen én gang til med ladeeffekten = grænsen
    og bruges kun, hvis den er gyldig og skaansom_grund siger ja (så publiceres den igen uden præfiks). Alt andet – fejl, timeout, ugyldig,
    forældet – giver H (aldrig ingen plan). Returnerer (planen, teksten til planens egenskab `skaansom`)."""
    g = tal(L.st(SKAANSOM), 0)
    noegle = (start_ts, g, cl)
    husk = hass.data.get(_HUSK)
    if husk and husk[0] == noegle:
        return H, husk[1]
    if not skaansom_bandt(H, g):
        return H, "ikke nødvendig"
    t0, grund = time.monotonic(), ""
    try:
        bloed = {**bestilt, "battery_charge_power_max": int(g)}
        if ladekurve.FELT in bestilt:  # (ladekurvens brøker er af ladeeffekten: regnet igen for den bløde – ellers to gange)
            bloed = {k: v for k, v in bloed.items() if k != ladekurve.FELT} | ladekurve.felt(L, g)
        svar = await emhass("naive-mpc-optim", bloed)
        if _status(svar) != 200:
            grund = f"blød beregning fejlede ({_status(svar)})"
        else:
            fra = L.nu().timestamp()
            pub = await emhass("publish-data", {**publ, "publish_prefix": SKAANSOM_PRE, "number_of_deferrable_loads": 0, **laster})
            await asyncio.sleep(2)
            S = plan_ud(L, SKAANSOM_PRE)
            if not (resultater_ok(L, fra, _status(pub), cl, dl, start_ts, SKAANSOM_PRE)
                    and kandidat({"input": {"start_ts": start_ts}, "output": S, "time": L.nu().isoformat()}, L)[0]):
                grund = "blød plan ugyldig eller forældet"
            elif not (grund := skaansom_grund(H, S, p["koeb"], p["salg"], max(0, min(1, _n(L, "slid", 0.25))))):
                fra = L.nu().timestamp()
                pub = await emhass("publish-data", {**publ, "number_of_deferrable_loads": 0, **laster})
                await asyncio.sleep(2)
                # (EMHASS udgiver sin seneste beregning = den bløde; er det noget andet, står den hårde stadig som den gemte plan)
                if resultater_ok(L, fra, _status(pub), cl, dl, start_ts) and plan_ud(L) == S:
                    return S, f"brugt (+{_sek(t0)} s)"
                grund = "blød plan kunne ikke udgives"
    except Exception as e:  # noqa: BLE001 – den hårde plan er godkendt: en fejl i forsøget må ikke koste planen (fx timeout 120 s)
        grund = f"blød beregning fejlede ({type(e).__name__})"
        _LOGGER.warning("Wattlas: skånsom ladning – den bløde plan fejlede, den hårde bruges: %s", e)
    tekst = f"hård: {grund} (+{_sek(t0)} s)"
    hass.data[_HUSK] = (noegle, tekst)
    return H, tekst


# ---------------- forløbet (før: script.emhass_test_helios; scriptet kalder nu wattlas.planlaeg) ----------------
class Stop(HomeAssistantError):
    """Planen blev ikke lavet (scriptets `stop … error: true`): den seneste godkendte plan bevares. Som i scriptet når den ikke den, der
    kaldte (tjenesten logger den og slutter roligt – en automation, der bestiller en plan, kører videre)."""


def _besked(hass: HomeAssistant, tekst: str, titel: str, nid: str) -> None:
    persistent_notification.async_create(hass, tekst.strip(), titel, nid)  # (en skabelons resultat trimmes)


def _status(svar: Any) -> int:
    return heltal(svar.get("status") if isinstance(svar, Mapping) else None, 0)


async def planlaeg(hass: HomeAssistant, hvadhvis: Any = None) -> None:
    """Bestil en plan hos EMHASS (eller den lette hjerne), prøv igen uden stormtillæg og uden den laveste prioritet, publicér, kontrollér og
    gem den – præcis som script.emhass_test_helios i 0.9.0 (tests/test_planlaeg.py kører begge mod de samme falske tjenester)."""
    L = Laeser(hass)
    if L.st("binary_sensor.wattlas_konfigureret") != "on":
        return  # (scriptets første betingelse: ingen plan, ingen fejl)
    soc = tal(L.st("sensor.emhass_m_battery_soc"), -1)
    start_ts = (L.nu().timestamp() // 1800) * 1800
    cl, dl = tal(L.st("sensor.emhass_ui_plan_ladegraense_w"), 0), tal(L.st("sensor.emhass_ui_plan_afladegraense_w"), 0)
    if not 0 <= soc <= 100:
        raise Stop("SOC mangler eller er uden for 0–100 procent.")
    if cl <= 0 or dl <= 0:
        raise Stop("Inverterens lade- eller afladegrænse mangler. Ingen ny plan.")
    p = prognose(L, start_ts)
    if p["intervaller"] < 4 or p["fejl"] or len(p["pv"]) != p["intervaller"]:
        _besked(hass, f"Ingen ny plan. {p['intervaller']} halvtimer med prisdækning (mindst 4 kræves). Manglende eller tvetydige "
                                             f"data: {', '.join(p['fejl'])}", "EMHASS – prognosedata mangler", "emhass_planfejl")
        raise Stop(f"Mindst to timers sammenhængende, komplette {'prisdata' if uden_sol(L) else 'pris- og solprognosedata'} kræves.")
    try:
        vejr = await hass.services.async_call("weather", "get_forecasts", {"type": "hourly"}, target={"entity_id": L.st("text.wattlas_vejr_entitet")},
                                              blocking=True, return_response=True)
    except Exception:  # noqa: BLE001  (continue_on_error: uden vejrudsigt regnes uden kuldejustering fra udsigten)
        vejr = None
    maks = maks_soc(L)
    h = hus(L, p, start_ts, vejr)
    st = soc_trin(L, soc, start_ts)
    b = basis(L, p, soc, maks, cl, dl, st)
    hh = hvadhvis if isinstance(hvadhvis, Mapping) else None
    fb, udeladt = fb_ekstra(L, hh, p, h, b), False
    hhx = hh_ekstra(L, hh, soc, maks, st)
    se = storm_ekstra(L, hh, soc, maks, cl, b, h, p)
    # 1.1.5 batteriets ladekurve (ladekurve.py): {} uden kurve – og i hvad-hvis med et andet batteri (kurven er dette batteris)
    dk = ladekurve.felt(L, cl) if not {"battery_nominal_energy_capacity", "battery_charge_power_max"} & hhx.keys() else {}

    async def emhass(handling: str, data: dict) -> Any:
        return await hass.services.async_call(DOMAIN, "emhass", {"handling": handling, "data": data}, blocking=True, return_response=True)

    def bestilling(se_: dict) -> dict:
        bb = {**b, "load_forecast_method": "list", "load_power_forecast": h["liste"]} if h["ok"] else b
        return {**bb, **dk, **fb, **se_, **hhx}

    svar = await emhass("naive-mpc-optim", bestilling(se))
    if _status(svar) != 200 and dk:  # (1.1.5: uløselig med ladekurven, eller en EMHASS før 0.20 afviser feltet) – så som før, uden den
        dk = {}
        svar = await emhass("naive-mpc-optim", bestilling(se))
    if _status(svar) != 200 and se:  # stormen: først med målet = bunden
        se = {**se, "soc_final": se["battery_minimum_state_of_charge"]}
        svar = await emhass("naive-mpc-optim", bestilling(se))
    for k in range(1, 5):  # uløselig med de udskydelige laster: den laveste prioritet ud (højst 4 gange)
        if not (_status(svar) != 200 and fb):
            break
        fb, udeladt = uden_laveste(fb), True
        svar = await emhass("naive-mpc-optim", bestilling(se))
    if udeladt and hh is None and _status(svar) == 200:
        _besked(hass, "Planen kunne ikke regnes med alle fleksible forbrugere (fx for lidt plads under importloftet, eller for få "
                                             "timer til fristen). " + ("Planen er regnet uden dem." if not fb else "Den laveste prioritet er taget ud."),
                                             "Wattlas – fleksible forbrugere", "wattlas_forbruger_udeladt")
    if _status(svar) != 200 and se:  # til sidst uden stormen (reguleringen holder stadig 80 % og lader op)
        se = {}
        svar = await emhass("naive-mpc-optim", bestilling(se))
        if _status(svar) == 200 and hh is None:
            _besked(hass, "Planen kunne ikke regnes med stormvarslet, så den er regnet uden. Reguleringen holder stadig batteriet på "
                                                 "80 % og lader op før stormen.", "Wattlas – stormvarsel", "wattlas_storm_droppet")
    if (_status(svar) == 200 and se) or L.st("binary_sensor.wattlas_storm") != "on":
        persistent_notification.async_dismiss(hass, "wattlas_storm_droppet")
    publ = {"method_ts_round": "first", "continual_publish": False, "set_use_battery": True}
    laster = {"number_of_deferrable_loads": fb["number_of_deferrable_loads"], "custom_deferrable_forecast_id": fb["custom_deferrable_forecast_id"]} if fb else {}
    if hh is not None:  # hvad-hvis: kun status og hh_-sensorerne – den rigtige plan røres ikke
        st = svar.get("status") if isinstance(svar, Mapping) else None
        tekst = "ok (uden forbruger) " if _status(svar) == 200 and udeladt else "ok " if _status(svar) == 200 else f"fejl {st} "
        await indstilling.saet(hass, "text.wattlas_hvadhvis_status", tekst + L.nu().strftime("%H:%M"))
        if _status(svar) == 200:
            await emhass("publish-data", {**publ, "publish_prefix": "hh_", "number_of_deferrable_loads": 0, **laster})
        return
    if _status(svar) != 200:
        st, indhold = (svar.get("status"), svar.get("content")) if isinstance(svar, Mapping) else (None, None)
        _besked(hass, f"HTTP {st}: {str(indhold)[:1500]}", "EMHASS – beregning fejlede", "emhass_planfejl")
        raise Stop("EMHASS returnerede en fejl. Seneste godkendte tidsplan bevares.")
    publiceret_fra = L.nu().timestamp()
    publicering = await emhass("publish-data", {**publ, "number_of_deferrable_loads": 0, **laster})
    await asyncio.sleep(2)
    if not resultater_ok(L, publiceret_fra, publicering.get("status") if isinstance(publicering, Mapping) else None, cl, dl, start_ts):
        raise Stop("Publicerede data er manglende, forældede eller ikke Optimal. Kør igen.")
    ud = plan_ud(L)
    if not kandidat({"input": {"start_ts": start_ts}, "output": ud, "time": L.nu().isoformat()}, L)[0]:
        raise Stop("Den publicerede tidsplan er ufuldstændig eller ugyldig. Den gemte plan bevares.")
    sk = {}
    if tal(L.st(SKAANSOM), 0) > 0:  # 1.1.5 (0 = fra: intet ekstra kald, ingen ny nøgle i hændelsen – som før)
        ud, sk["skaansom"] = await skaansom(hass, L, emhass, bestilling(se), ud, start_ts, p, publ, laster, cl, dl)
    else:  # slået fra: den lette hjernes skaansom_-sensorer væk (EMHASS' egne røres ikke – de er ikke i registret under Wattlas)
        from .emhass import fjern
        fjern(hass, SKAANSOM_PRE)
    for e, kilde in (("number.emhass_plan_batteri_w", "p_batt_forecast"), ("number.emhass_plan_soc", "soc_batt_forecast"),
                     ("number.emhass_plan_net_w", "p_grid_forecast")):
        # (1.1.5: med skånsom ladning fra planen, der gemmes – kunne den bløde ikke udgives igen, viser sensorerne måske en anden)
        await indstilling.saet(hass, e, float(ud[kilde][0][1]) if sk else float(L.st(f"sensor.{kilde}")))
    await indstilling.saet(hass, "datetime.emhass_plan_tid", L.nu().timestamp())
    await indstilling.saet(hass, "switch.emhass_plan_gyldig", True)
    persistent_notification.async_dismiss(hass, "emhass_planfejl")
    if not udeladt:  # alle fleksible forbrugere er med igen: beskeden passer ikke mere (audit 4/12 D3)
        persistent_notification.async_dismiss(hass, "wattlas_forbruger_udeladt")
    from . import tidligtsalg
    tidligt = {}
    if L.st(tidligtsalg.INDSTILLING) == "on" and tidligtsalg.kan(hass):
        try:
            tidligt = {"tidligt_solsalg": tidligtsalg.halvtimer(ud, p["salg"]) if h["ok"] else []}  # (uden husprognose: ingen)
        except Exception:  # noqa: BLE001 – planen må aldrig gå tabt for det
            _LOGGER.exception("Wattlas: tidligt solsalg kunne ikke regnes")
            tidligt = {"tidligt_solsalg": []}
    hass.bus.async_fire("emhass_plan_record", {
        "input": {"pv": p["pv"], "buy": p["koeb"], "sell": p["salg"], "soc_init": soc / 100, "charge_limit": cl, "discharge_limit": dl, "start_ts": start_ts},
        "output": ud,
        "settings": {"max_charge": L.st("sensor.wattlas_maks_ladestroem"), "max_discharge": L.st("sensor.wattlas_maks_afladestroem"),  # (tekst, som i skabelonens dict)
                     "grid_charge": L.st("number.wattlas_netladestroem"), "minimum_soc": max(5, _n(L, "reserve", 15)), "capacity_wh": int(_n(L, "batteri_kwh", 0) * 1000),
                     "efficiency": 0.95, "grid_limit_w": _n(L, "maks_netimport_w", 0), "phase_estimate_limit_a": _n(L, "fase_graense_a", 0),
                     "version": "wattlas-0.1.0"},
        "time": L.nu().isoformat(), **sk, **tidligt, **({"ladekurve": dk[ladekurve.FELT]} if dk else {})})
    for _ in range(60):  # den gemte plan har taget den (og den er brugbar) – ellers en fejl, som scriptets wait_template
        if as_timestamp(L.st("sensor.emhass_gemt_plan"), 0) >= publiceret_fra and L.st("binary_sensor.emhass_plan_brugbar") == "on":
            return
        await asyncio.sleep(0.25)
    raise Stop("Den gemte plan blev ikke opdateret inden for 15 s.")
