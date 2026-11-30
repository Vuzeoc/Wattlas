"""EMHASS-bestillingen i Python (omskrivningen fase 4 – før: variablerne i script.emhass_test_helios i emhass_forbindelse.yaml). Rene
beregninger, der giver det samme som skabelonerne på samme tilstand – tests/test_bestilling.py. Scriptet bruger dem først, når hele
bestillingen er flyttet; indtil da er de kun tvillinger."""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .inddata import heltal
from .kilder import as_timestamp, rund
from .strompris import Laeser, er_tal, tal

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
    solprognosen er 0 lige før og efter. Som variablen `prognose` i script.emhass_test_helios."""
    pv = L.attr(L.st(SOL), "forecast") or []
    priser = (L.attr(SPOT, "raw_today") or []) + (L.attr(SPOT, "raw_tomorrow") or [])
    start = float(start_ts)
    trin = min(3600, max(900, as_timestamp(_g(priser[1], "hour"), 0) - as_timestamp(_g(priser[0], "hour"), 0))) if len(priser) > 1 else 3600
    slut_pris = start
    for p in priser:
        pt = as_timestamp(_g(p, "hour"), 0)
        if pt > 0 and er_tal(_g(p, "price")):
            slut_pris = max(slut_pris, pt + trin)
    slut_sol = start
    for p in pv:
        pt = as_timestamp(_g(p, "datetime"), 0)
        if pt > 0 and er_tal(_g(p, "watts")):
            slut_sol = max(slut_sol, pt + 900)
    n = min(72, max(0, int((min(slut_pris, slut_sol) - start) / 1800)))
    T = {k: tal(L.st(e), 0) for k, e in _T.items()}
    ud: dict[str, list] = {"pv": [], "koeb": [], "salg": [], "fejl": []}
    for i in range(n):
        ts = start + i * 1800
        watts = [float(_g(p, "watts")) for p in pv if ts <= as_timestamp(_g(p, "datetime"), 0) < ts + 1800 and er_tal(_g(p, "watts"))]
        slot_priser, time_pt, time_pris = [], 0, None
        for p in priser:
            pt = as_timestamp(_g(p, "hour"), 0)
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
            foer = [tal(_g(p, "watts"), None) for p in pv if as_timestamp(_g(p, "datetime"), 0) == time_start - 900]
            efter = [tal(_g(p, "watts"), None) for p in pv if as_timestamp(_g(p, "datetime"), 0) == time_start + 3600
                     and as_timestamp(_g(p, "datetime"), 0) != time_start - 900]
            if foer == [0.0] and efter == [0.0]:
                watts = [0.0, 0.0]
        if len(watts) == 2 and slot_priser:
            h = int(_lokal(ts, "%H"))
            net = T["nettarif_lav"] if h < 6 else T["nettarif_spids"] if 17 <= h < 21 else T["nettarif_hoej"]
            spot = sum(slot_priser) / len(slot_priser)
            ud["pv"].append(rund(sum(watts) / 2, 2))
            ud["koeb"].append(rund(spot + (net + T["elafgift"]) * 1.25 + T["tillaeg"], 6))
            ud["salg"].append(rund(spot / 1.25 - T["salg_nettarif"] * 1.25 - T["salg_gebyr"], 6))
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
        for k in range(1, 10):
            kt = int((lt - timedelta(days=k)).timestamp())
            if (key := str(kt)) in Ld:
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
        v = u[:7] if nylig and len(u) >= 3 else a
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
        else:  # for lidt historik: det nuværende forbrug (uden elbil og forbrugere), ellers 500 W
            fejl += 1
            nu = L.st("sensor.emhass_m_load_w_totalpower")
            nu = max(0, float(nu) - tal(L.st("sensor.wattlas_elbil_effekt"), 0) - tal(L.st("sensor.wattlas_forbrugere_effekt"), 0)) if er_tal(nu) else nu
            ferie += fer
            liste.append(rund(max(150, min(a + u) if fer and a + u else (sum(v) / len(v)) if v else (float(nu) if er_tal(nu) else 500)), 0))
    return {"ok": len(liste) == heltal(prognose_["intervaller"], 0), "liste": liste, "fejl": fejl, "kwh": rund(sum(liste) / 2000, 1),
            "kulde_kwh": rund(juster / 2000, 1), "vejr_timer": len(Fd), "ferie": ferie}


def _n(L: Laeser, navn: str, std: float | None) -> float | None:
    return tal(L.st(f"number.wattlas_{navn}"), std)


def maks_soc(L: Laeser) -> float:
    """Højeste batteriniveau i planen: brugerens (0 = 100 %), mindst reserven og 50 %. Som variablen `maks_soc`."""
    return max(50, _n(L, "reserve", 15), min(100, _n(L, "maks_soc", 0) or 100))


def basis(L: Laeser, prognose_: dict, soc: float, maks: float, charge_limit: float, discharge_limit: float) -> dict:
    """EMHASS' faste felter (horisont, prognoser, batteri, net, slid) – EMHASS' egne standarder (90 %, 9 kW, ingen curtailment) sendes
    altid eksplicit. Som variablen `beregning_basis`."""
    bund = max(5, min(_n(L, "reserve", 15), soc))
    return {"prediction_horizon": heltal(prognose_["intervaller"], 0), "optimization_time_step": 30, "method_ts_round": "first",
            "weather_forecast_method": "list", "load_forecast_method": "naive", "load_cost_forecast_method": "list",
            "production_price_forecast_method": "list", "pv_power_forecast": prognose_["pv"], "load_cost_forecast": prognose_["koeb"],
            "prod_price_forecast": prognose_["salg"], "soc_init": soc / 100, "battery_minimum_state_of_charge": bund / 100,
            "battery_maximum_state_of_charge": max(maks, soc) / 100, "maximum_power_to_grid": int(_n(L, "maks_eksport_w", 0)),
            "compute_curtailment": max(prognose_["pv"]) > _n(L, "maks_eksport_w", 0),
            "soc_final": max(min(_n(L, "slut_soc", 30), maks), bund) / 100, "battery_nominal_energy_capacity": int(_n(L, "batteri_kwh", 0) * 1000),
            "battery_charge_power_max": int(charge_limit), "battery_discharge_power_max": int(discharge_limit),
            "maximum_power_from_grid": int(max(1000, min(_n(L, "maks_netimport_w", 0), _n(L, "max_net_kw", 0) * 1000 or 99999))),
            "number_of_deferrable_loads": 0, "set_use_battery": True, "set_nodischarge_to_grid": True, "continual_publish": False,
            "battery_charge_efficiency": 0.95, "battery_discharge_efficiency": 0.95, "weight_battery_discharge": max(0, min(1, _n(L, "slid", 0.25))),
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


def fb_ekstra(L: Laeser, hh: Any, prognose_: dict, hus_: dict, basis_: dict) -> dict:
    """De udskydelige laster i prioritetsorden: de fleksible forbrugere (timer klippet til fristen) og elbilen, når den skal være klar til
    et klokkeslæt (effekten under det, importloftet har plads til oven på husets højeste forbrug – en last, der ikke kan nås, gør hele
    planen uløselig). Som variablen `fb_ekstra`."""
    nu, n_int = L.nu(), heltal(prognose_["intervaller"], 0)
    laster = []
    for i in range(1, 4):
        f = f"wattlas_forbruger{i}"
        aktiv = L.st(f"switch.{f}_aktiv") == "on"
        med = aktiv if hh is None else (hh.get("forbruger", aktiv) and (aktiv or i == 1))
        P = tal(L.st(f"number.{f}_effekt"), 0)
        rest = rund(max(0, tal(L.st(f"number.{f}_timer"), 0) - tal(L.st(f"input_number.{f}_koert"), 0)) * 2, 0) / 2
        if med and P >= 100 and rest > 0:
            dl = _today_at(L, L.st(f"time.{f}_faerdig"))
            if dl <= nu:
                dl += timedelta(days=1)
            slut = max(1, min(int((dl.timestamp() - nu.timestamp()) / 1800), n_int))
            laster.append([P, min(rest, slut / 2), slut, "p_deferrable0" if i == 1 else f"{f}_plan", "Wattlas fleksibel forbruger" + ("" if i == 1 else f" {i}")])
    ev = L.hass.states.get("sensor.wattlas_lader")
    if (L.st("select.wattlas_lader_tilstand") == "klar" and ev is not None and (nu - ev.last_reported).total_seconds() < 300
            and ev.attributes.get("tilsluttet") != False and tal(ev.attributes.get("rest_kwh"), 0) > 0.1):  # noqa: E712
        hp = max(tal(x, 0) for x in hus_["liste"]) if hus_["ok"] else 3000
        ep = int(math.floor(min(tal(ev.attributes.get("p_maks_w"), 0), tal(basis_["maximum_power_from_grid"], 0) - hp)))
        ed = _today_at(L, ev.attributes.get("klar") or "07:00")
        if ed <= nu:
            ed += timedelta(days=1)
        es = max(1, min(int((ed.timestamp() - nu.timestamp()) / 1800), n_int))
        et = min(int(math.ceil(tal(ev.attributes.get("rest_kwh"), 0) * 2000 / ep)) / 2, es / 2) if ep >= 1300 else 0
        if et > 0:
            laster.append([ep, et, es, "wattlas_lader_plan", "Wattlas elbil"])
    n = len(laster)
    if not n:
        return {}
    return {"number_of_deferrable_loads": n, "nominal_power_of_deferrable_loads": [x[0] for x in laster], "minimum_power_of_deferrable_loads": [0] * n,
            "operating_hours_of_each_deferrable_load": [x[1] for x in laster], "start_timesteps_of_each_deferrable_load": [0] * n,
            "end_timesteps_of_each_deferrable_load": [x[2] for x in laster], "treat_deferrable_load_as_semi_cont": [True] * n,
            "set_deferrable_load_single_constant": [False] * n, "set_deferrable_startup_penalty": [0] * n, "set_deferrable_max_startups": [0] * n,
            "custom_deferrable_forecast_id": [{"entity_id": f"sensor.{x[3]}", "unit_of_measurement": "W", "friendly_name": x[4]} for x in laster]}


def hh_ekstra(L: Laeser, hh: Any, soc: float, maks: float) -> dict:
    """Hvad-hvis (et andet batteri, reserve, importloft, slid): felterne, der afviger fra den rigtige plan; resultatet publiceres som hh_*.
    Som variablen `hh_ekstra`."""
    if hh is None:
        return {}
    r = max(5, min(tal(hh.get("reserve", 15), 15), tal(soc, 15)))
    ka = _n(L, "batteri_kwh", 0)
    kn = tal(hh.get("batteri_kwh", ka), ka)
    f = ka / kn if kn >= 1 and ka > 0 else 1
    slut = max(min(tal(hh.get("slut_soc", 30), 30), maks), r)
    batt = ({"battery_charge_power_max": 0, "battery_discharge_power_max": 0, "soc_final": tal(soc, 15) / 100} if kn < 1
            else {"battery_nominal_energy_capacity": int(kn * 1000), "soc_init": min(tal(maks, 100), tal(soc, 15) * f) / 100,
                  "battery_minimum_state_of_charge": min(tal(maks, 100) - 5, r * f) / 100, "soc_final": min(tal(maks, 100), slut * f) / 100} if f != 1 else {})
    return {"battery_minimum_state_of_charge": r / 100, "soc_final": slut / 100,
            "maximum_power_from_grid": int(max(1000, min(_n(L, "maks_netimport_w", 0), tal(hh.get("max_net_kw", 0), 0) * 1000 or 99999))),
            "weight_battery_discharge": max(0, min(1, tal(hh.get("slid", 0.25), 0.25))), "publish_prefix": "hh_", **batt}


def uden_laveste(fb: dict) -> dict:
    """Uløselig plan: den laveste prioritet tages ud (elbilen beholdes til sidst, når den står sidst). Som scriptets genforsøg."""
    ids = [x["entity_id"] for x in fb["custom_deferrable_forecast_id"]]
    n = len(ids)
    if n <= 1:
        return {}
    r = n - 2 if ids[-1] == "sensor.wattlas_lader_plan" else n - 1
    return {"number_of_deferrable_loads": n - 1, **{k: v[:r] + v[r + 1:] for k, v in fb.items() if k != "number_of_deferrable_loads"}}


def resultater_ok(L: Laeser, publiceret_fra: float, status: Any, charge_limit: float, discharge_limit: float, start_ts: float) -> bool:
    """EMHASS' publicerede tal er nye (efter publiceringen), Optimal, tal, inden for grænserne og for den halvtime, planen blev bestilt
    i. Som variablen `resultater_ok`."""
    for e in ("sensor.optim_status", "sensor.p_batt_forecast", "sensor.soc_batt_forecast", "sensor.p_grid_forecast"):
        s = L.hass.states.get(e)
        if s is None or s.state in ("unknown", "unavailable") or s.last_reported.timestamp() < float(publiceret_fra):
            return False
    b, soc, g = (L.st(f"sensor.{x}") for x in ("p_batt_forecast", "soc_batt_forecast", "p_grid_forecast"))
    return (heltal(status, 0) == 200 and L.st("sensor.optim_status").lower() == "optimal" and er_tal(b) and er_tal(soc) and er_tal(g)
            and -charge_limit <= tal(b, 99999) <= discharge_limit and 5 <= tal(soc, -1) <= 100
            and -_n(L, "maks_eksport_w", 0) <= tal(g, 99999) <= _n(L, "maks_netimport_w", 0)
            and (L.nu().timestamp() // 1800) * 1800 == float(start_ts))


_UD = (("sensor.p_batt_forecast", "battery_scheduled_power", "p_batt_forecast"), ("sensor.p_grid_forecast", "forecasts", "p_grid_forecast"),
       ("sensor.p_load_forecast", "forecasts", "p_load_forecast"), ("sensor.p_pv_forecast", "forecasts", "p_pv_forecast"),
       ("sensor.soc_batt_forecast", "battery_scheduled_soc", "soc_batt_forecast"))


def plan_ud(L: Laeser) -> dict:
    """EMHASS' publicerede plan (højst 48 halvtimer) som [[tidspunkt, værdi], …] pr. serie – kandidaten til den gemte plan. Som
    `candidate_event.output`."""
    return {k: [[int(as_timestamp(_g(p, "date"), 0)), tal(_g(p, k) if isinstance(p, Mapping) else None, None)] for p in (L.attr(e, a) or [])[:48]]
            for e, a, k in _UD}
