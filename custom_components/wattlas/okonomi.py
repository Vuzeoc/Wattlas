"""Solcelle-økonomi: sparet, tilbagebetaling, selvforsyning og egetforbrug (før: skabelonerne i packages/wattlas/energi_okonomi.yaml,
omskrivningen fase 3). Rene beregninger som skabelonerne – tests/test_okonomi.py sammenligner dem med 0.9.0's skabeloner.
Bogføringen kører her (bogfoer, fase 5 – tests/test_bogfoering.py); dens to hjælpere og de andre automationer ligger stadig i YAML."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from collections.abc import Mapping

from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .kilder import as_timestamp, rund
from .strompris import Beskrivelse, Laeser, Resultat, er_tal, koeb, salg, tal, tarif, uden_sol

REGNSKAB = "sensor.emhass_besparelse_regnskab"
BOGFOERT, BOGFOERT_DATO = "number.solcelle_sparet_bogfoert", "date.solcelle_sparet_bogfoert_dato"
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


DAGSPLAN = "sensor.wattlas_dagsplan"
SPAREMAAL = "sensor.wattlas_sparemaal_i_dag"
DAGSLOG = "sensor.energi_dagslog"


def plan_maal(rows, tab_w: float = 0.0) -> float | None:
    """Dagens forventede besparelse ud fra planen (rækker [ts, sol W, forbrug W, net W, købspris, salgspris]) – samme regel som "sparet":
    hvad forbruget havde kostet uden anlæg minus nettets pris (køb til købspris, salg til salgspris). Batteriets lager ved døgnets start og
    slut tælles ikke med (regnskabet gør). `tab_w`: inverterens eget forbrug (målt, se `tab_kwh`) lægges jævnt på nettet – planen kender det
    ikke, men det købes. None, hvis planen ikke dækker døgnet (mindst 22 timer – 23/25-timersdøgn); mindst 1 kr."""
    try:
        r = [[float(x) for x in row[:6]] for row in rows]
    except (TypeError, ValueError, IndexError):
        return None
    if len(r) < 2:
        return None
    s = timer = 0.0
    for i, (ts, _pv, last, net, koeb, salg) in enumerate(r):
        h = ((r[i + 1][0] if i + 1 < len(r) else ts + ts - r[i - 1][0]) - ts) / 3600  # (trinnet fra tidsstemplerne: kvarter eller halvtime)
        if not 0 < h <= 1:
            return None
        timer += h
        net += tab_w
        s += (last * koeb - net * (koeb if net >= 0 else salg)) * h / 1000
    return round(max(1.0, s), 2) if timer >= 22 else None  # (forventer planen under 1 kr. – fx en dag, der lader til i morgen – er målet 1 kr.)


def sparemaal_i_dag(L: Laeser) -> Resultat:
    """Planen for i dag: `plan`, når dagsplanen gælder i dag, ellers `forrige` (efter skiftet kl. 23:50 – dagsloggen læser kl. 23:59:30)."""
    dag = L.nu().date().isoformat()
    rows = L.attr(DAGSPLAN, "plan") if L.st(DAGSPLAN) == dag else L.attr(DAGSPLAN, "forrige") if L.attr(DAGSPLAN, "forrige_dag") == dag else None
    tab = tab_kwh(L)
    v = plan_maal(rows, tab * 1000 / 24) if rows else None
    return v, {"inverter_tab_kwh": tab}, v is not None


ETA = 0.95  # planens virkningsgrad gennem batteriet hver vej (bestilling.py: EMHASS, lethjerne.py)


def tab_kwh(L: Laeser) -> float:
    """Inverterens eget forbrug pr. døgn (tomgang + omformning), målt: medianen af de sidste 7 dage i dagsloggen af
    købt − solgt + sol + afladet − ladet − forbrug (dage før 1.1.2 uden "afl": uden batteriet – medianen tager en dag med stor lagerændring),
    minus den del af batteriets omformningstab, planen selv regner med (ETA hver vej – audit 7/12 fund 4: ellers trukket fra to gange).
    0 ved færre end 3 dage, og når kanalen selv regner forbruget som resten (så er forskellen 0). Højst 20 % af forbruget (en fejl i en tæller
    må ikke gøre målet urimeligt lavt)."""
    dag, t = L.nu().date().isoformat(), []
    for x in (L.attr(DAGSLOG, "dage") or [])[-8:]:
        try:
            if x["d"] != dag and float(x["last"]) > 0:
                ladet, afladet = float(x["bat"]), float(x.get("afl", x["bat"]))
                t.append((float(x["ind"]) - float(x["ud"]) + float(x["pv"]) + afladet - ladet - float(x["last"])
                          - (ladet * (1 / ETA - 1) + afladet * (1 - ETA)), float(x["last"])))
        except (KeyError, TypeError, ValueError):
            continue
    t = t[-7:]
    if len(t) < 3:
        return 0.0
    m, last = sorted(v for v, _ in t)[len(t) // 2], sorted(l for _, l in t)[len(t) // 2]
    return rund(min(max(0.0, m), 0.2 * last), 1)


def solgt_i_dag_kr(L: Laeser) -> Resultat:
    g = L.attr(REGNSKAB, "regnskab")
    ok = isinstance(g, dict) and g.get("day") == str(L.nu().date()) and isinstance(g.get("current"), dict)
    return (round(tal(g["current"].get("export_income", 0), 0), 2) if ok else None), {}, ok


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


def _andel(L: Laeser, del_: str, hel: str, min_hel: float, klip: bool, minus: str | None = None) -> Resultat:
    """100 × (1 − del/hel) afrundet; tilgængelig, når helheden er over min_hel og delen er et tal. minus (1.1.3): trækkes fra delen, når den
    er et tal (ellers som før)."""
    if not (tal(L.st(hel), 0) > min_hel and er_tal(L.st(del_))):
        return None, {}, False
    d = float(L.st(del_))
    if minus and er_tal(L.st(minus)):
        d = max(0.0, d - float(L.st(minus)))
    v = 100 * (1 - d / float(L.st(hel)))
    return round(max(0, v) if klip else v, 0), {}, True


def selvforsyning_i_dag(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_i_dag_koebt", "sensor.wattlas_i_dag_forbrug", 0, True)


def selvforsyning_i_alt(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_total_koebt", "sensor.wattlas_total_forbrug", 0, True)


# 1.1.3: batteriets salg er ikke solstrøm sendt ud – egetforbruget af sol regnes uden det (før: 0 % efter et salg på 10 kWh mod 2 kWh sol)
BS_W, BS_TOTAL, BS_I_DAG = "sensor.wattlas_batterisalg_effekt", "sensor.wattlas_total_batterisalg", "sensor.wattlas_i_dag_batterisalg"


def bs_taellere() -> list:
    """Tællerne (taellere.py – gemt som kanalernes): energi i alt fra effekten, dagstæller fra totalen. Alle kanaler (sensor.py)."""
    from .taellere import DagsTaeller, EnergiTaeller
    return [EnergiTaeller(BS_TOTAL.split(".")[1], "Wattlas batterisalg i alt", BS_W), DagsTaeller(BS_I_DAG.split(".")[1], "Wattlas batterisalg i dag", BS_TOTAL)]


def batterisalg_effekt(L: Laeser) -> Resultat:
    """Batteriets del af eksporten (W): min(eksport, batteriets afladning), kun mens Wattlas sælger fra batteriet (switch.wattlas_batterisalg_aktiv
    on) – ellers 0. Ukendt måling under salget = ukendt (tælleren tæller ikke)."""
    from .batterisalg import AKTIV, BATT, NET
    if L.st(AKTIV) != "on":
        return 0, {}, True
    n, b = tal(L.st(NET)), tal(L.st(BATT))
    if n is None or b is None or not (math.isfinite(n) and math.isfinite(b)):
        return None, {}, True
    return round(max(0.0, min(-n, b)), 0), {}, True


def egetforbrug_i_dag(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_i_dag_solgt", "sensor.wattlas_i_dag_produktion", 0.5, True, BS_I_DAG)


def egetforbrug_i_alt(L: Laeser) -> Resultat:
    return _andel(L, "sensor.wattlas_total_solgt", "sensor.wattlas_total_produktion", 0, False, BS_TOTAL)


_MAAL = ("sensor.emhass_m_load_w_totalpower", "sensor.emhass_m_grid_out_total_power", "sensor.emhass_solproduktion_samlet",
         "sensor.emhass_m_battery_output_w_power", "sensor.emhass_m_battery_soc")
_NUL = {"import_cost": 0.0, "import_coverage": 0.0, "base": 0.0, "actual": 0.0, "solar": 0.0, "coverage": 0.0, "arb": 0.0, "arb_buy": 0.0, "arb_avoid": 0.0,
        "kwh": 0.0, "export_income": 0.0}
_TARIF = {k: f"number.wattlas_{k}" for k in ("nettarif_lav", "nettarif_hoej", "nettarif_spids", "elafgift", "tillaeg", "salg_nettarif", "salg_gebyr", "batteri_kwh")}


def regnskab(L: Laeser) -> Resultat:
    """Hvert 30. s: hvad strømmen havde kostet uden anlæg (base), hvad den kostede (actual), solens andel og batteriets arbitrage – med en
    pulje for netstrøm i batteriet (kWh og pris), så strøm købt i går og brugt i dag tælles rigtigt. Et datahul (> 90 s) tilpasser puljerne
    til batteriets niveau i stedet for at nulstille. Ved midnat flyttes dagen til `yesterday`. Som trigger-skabelonen i emhass_besparelse.yaml
    (husk-sensor: bygger på sin egen forrige værdi; fejler noget, står det gamle)."""
    nu = L.nu()
    t, day, midnight = nu.timestamp(), nu.strftime("%Y-%m-%d"), dt_util.start_of_local_day(nu.date()).timestamp()
    yesterday = str(nu.date() - timedelta(days=1))
    old = (L.forrige or {}).get("regnskab", {})
    ok = all(er_tal(L.st(e)) for e in _MAAL) and L.st("binary_sensor.emhass_ui_netdata_ok") == "on"
    priser = [(rt, float(r["price"])) for r in (L.attr("sensor.wattlas_spotpris", "raw_today") or []) + (L.attr("sensor.wattlas_spotpris", "raw_tomorrow") or [])
              if (rt := as_timestamp(r.get("hour"), 0)) <= t < rt + 3600 and er_tal(r.get("price"))]
    ok = ok and bool(priser)
    l, g, pv, b, soc = (tal(L.st(e), 0) for e in _MAAL)
    if er_tal(inv := L.attr("sensor.emhass_maalekilde", "net_inverter")):  # audit 7/12 fund 3: elmåleren som netmåling – det køb, inverterens
        l += max(0.0, g - float(inv))  # strømtang ikke ser (fx en lader foran den), er også husets forbrug, ellers trækkes det fra "sparet"
    ok = ok and not (l < 0 or pv < 0 or not 0 <= soc <= 100)
    spot = sorted(priser, key=lambda x: x[0])[-1][1] if priser else 0
    T = {k: tal(L.st(e), 0) for k, e in _TARIF.items()}
    net = T["nettarif_" + tarif(nu.hour)]
    buy = koeb(spot, net, T["elafgift"], T["tillaeg"])
    sell = salg(spot, T["salg_nettarif"], T["salg_gebyr"])
    dt = t - old.get("t", t)
    valid = ok and old.get("valid", False) and 0 < dt <= 90
    kap = T["batteri_kwh"]
    cur, prev, d, start = old.get("current", _NUL), old.get("yesterday", {}), old.get("day", day), old.get("day_start", midnight)
    # gulvet = brugerens reserve (ned til 5 %); ukendt = det sidst brugte (ellers 15 som før)
    gulv = max(5, tal(L.st("number.wattlas_reserve"), old.get("reserve_soc", 15)))
    q, cost, other = old.get("grid_kwh", 0.0), old.get("grid_cost", 0.0), old.get("other_kwh", max(0, (soc - gulv) * kap / 100))
    gl = old.get("reserve_soc", 20)
    if valid and "other_kwh" in old and gl > gulv:  # reserven sænket: båndet mellem nyt og gammelt gulv kommer med (som sol/ukendt)
        other = other + max(0, min(soc, gl) - gulv) * kap / 100
    elif valid and "other_kwh" in old and gl < gulv and q + other > 0:  # hævet: båndet under det nye gulv tages forholdsmæssigt ud
        f = max(0.0, q + other - max(0, min(soc, gulv) - gl) * kap / 100) / (q + other)
        q, cost, other = q * f, cost * f, other * f
    if not valid and ok:  # datahul: puljerne følger batteriets niveau (forholdsmæssigt ned, eller op som sol/ukendt)
        e, tot = max(0, (soc - gulv) * kap / 100), q + other
        if tot > e and tot > 0:
            f = e / tot
            q, cost, other = q * f, cost * f, other * f
        else:
            other = other + e - tot
    prior = old.get("sample", {})
    dele = ([{"day": d, "seconds": dt}] if d == day else
            [{"day": d, "seconds": max(0, midnight - old.get("t", t))}, {"day": day, "seconds": max(0, t - midnight)}])
    for del_ in dele:
        if del_["day"] != d:  # midnat: dagen flyttes til `yesterday` (kun hvis det var i går), ny dag med batteriets netstrøm som start
            prev = ({"date": d, "import_cost": cur.get("import_cost", 0), "import_coverage": cur.get("import_coverage", 0), "base": cur["base"],
                     "actual": cur["actual"], "solar": cur["solar"], "coverage": cur["coverage"], "day_seconds": midnight - start, "arb": cur["arb"],
                     "arb_buy": cur["arb_buy"], "arb_avoid": cur["arb_avoid"], "kwh": cur["kwh"], "stock_start": cur.get("stock_start", 0.0),
                     "stock_end": cost, "export_income": cur.get("export_income", 0.0)} if d == yesterday else {})
            cur, d, start = dict(_NUL, stock_start=cost), day, midnight
        if valid and del_["seconds"] > 0:
            h = del_["seconds"] / 3600
            pl, pg, pp, pb, cb, cs = prior["l"], prior["g"], prior["pv"], prior["b"], prior["buy"], prior["sell"]
            base = pl * h / 1000 * cb
            actual = pg * h / 1000 * (cb if pg >= 0 else cs)
            uden_batt = pl - pp
            solar = uden_batt * h / 1000 * (cb if uden_batt >= 0 else cs)
            betalt = undgaaet = kwh = 0.0
            if pb < -100:  # lader: netstrøm i batteriet går i puljen med sin pris
                dc = -pb * h / 1000
                grid_ac = max(0, pg - max(0, pl - pp))
                grid_dc = min(dc, grid_ac * h / 1000 * 0.95)
                q, cost, other = q + grid_dc, cost + grid_dc / 0.95 * cb, other + dc - grid_dc
            elif pb > 100 and q + other > 0:  # aflader: puljens netstrøm bruges i huset (arbitrage)
                total = q + other
                take = min(pb * h / 1000, total)
                grid_take = take * q / total
                home_fraction = min(1, max(0, pl - pp) / (pb * 0.95))
                consumed_cost = cost * grid_take / q if q > 0 else 0
                betalt, kwh = consumed_cost * home_fraction, grid_take * 0.95 * home_fraction
                undgaaet = kwh * cb
                q, cost, other = max(0, q - grid_take), cost - consumed_cost, max(0, other - (take - grid_take))
            cur = {"import_cost": cur.get("import_cost", 0) + max(0, pg) * h / 1000 * cb, "import_coverage": cur.get("import_coverage", 0) + del_["seconds"],
                   "base": cur["base"] + base, "actual": cur["actual"] + actual, "solar": cur["solar"] + solar, "coverage": cur["coverage"] + del_["seconds"],
                   "arb": cur["arb"] + undgaaet - betalt, "arb_buy": cur["arb_buy"] + betalt, "arb_avoid": cur["arb_avoid"] + undgaaet, "kwh": cur["kwh"] + kwh,
                   "stock_start": cur.get("stock_start", 0.0),
                   "export_income": cur.get("export_income", 0.0) + max(0, -pg) * h / 1000 * cs}  # (solgt i kr.; ny i 1.1.0 – .get: gemt 1.0.0-regnskab)
    return nu.isoformat(), {"regnskab": {"schema_version": 2, "reserve_soc": gulv, "day": day, "day_start": start, "t": t, "valid": ok,
                                         "sample": {"l": l, "g": g, "pv": pv, "b": b, "buy": buy, "sell": sell}, "current": cur, "yesterday": prev,
                                         "grid_kwh": q, "grid_cost": cost, "other_kwh": other}}, True


_I_DAG = {k: f"sensor.wattlas_i_dag_{v}" for k, v in (("pv", "produktion"), ("last", "forbrug"), ("ind", "koebt"), ("ud", "solgt"), ("bat", "ladet"),
                                                           ("afl", "afladet"))}  # (afl: fra 1.1.2 – inverterens tab)


def dagslog(L: Laeser) -> Resultat:
    """Kl. 23:59:30: dagens tal (sparet, købt, sol, forbrug, net, batteri) føjes til de sidste 400 dage, og rekorderne opdateres. Som
    trigger-skabelonen i energi_okonomi.yaml; fejler noget, står den gamle historik (sensor.HuskendeSensor) – skabelonen kunne miste den."""
    g, dag, gl = L.attr(REGNSKAB, "regnskab"), L.nu().date().isoformat(), L.forrige or {}
    ok = isinstance(g, Mapping) and g.get("day") == dag and isinstance(g.get("current"), Mapping)
    c = g["current"] if ok else {}
    sparet = c["base"] - c["actual"] + tal(g.get("grid_cost", 0), 0) - tal(c.get("stock_start", 0), 0) if ok else 0
    e = {"d": dag, "sparet": rund(sparet, 2) if ok else 0, "koeb": rund(tal(c.get("import_cost", 0), 0), 2) if ok else 0,
         **{k: rund(tal(L.st(eid), 0), 1) for k, eid in _I_DAG.items()}}
    if not er_tal(L.st(_I_DAG["afl"])):
        del e["afl"]  # (1.1.11: ukendt er ikke 0 – Anlægstjek regner tabet af den)
    if ok:
        e["salg"] = rund(tal(c.get("export_income", 0), 0), 2)  # (kr. solgt – fra 1.1.0)
    if er_tal(L.st(SPAREMAAL)):
        e["maal"] = rund(float(L.st(SPAREMAAL)), 2)  # (dagens planmål gemmes, så ugen og tabellen viser det bagefter)
    dage = [x for x in (gl.get("dage") or []) if not (isinstance(x, Mapping) and x.get("d") == dag)] + [e]
    r = gl.get("rekorder") or {}
    for k, v in (("produktion", tal(L.st(_I_DAG["pv"]), 0)), ("solgt", tal(L.st(_I_DAG["ud"]), 0)), ("koebt", tal(L.st(_I_DAG["ind"]), 0)),
                 ("forbrug", tal(L.st(_I_DAG["last"]), 0)), ("batteri", tal(L.st(_I_DAG["bat"]), 0)), ("sparet", sparet)):
        if v > (r.get(k) or {}).get("v", -999999):
            r = {**r, k: {"v": rund(v, 2), "d": dag}}
    return dag, {"dage": dage[-400:], "rekorder": r}, True


_KR = {"enhed": "kr.", "device_class": "monetary"}
_PCT = {"enhed": "%"}
SENSORER = (
    Beskrivelse("emhass_besparelse_regnskab", "EMHASS besparelse regnskab", "mdi:cash-clock", regnskab, (), enhed=None, minut=True, hvert="/30",
                husk=True, start=True),
    Beskrivelse("energi_dagslog", "Energi dagslog", "mdi:notebook-outline", dagslog, (), enhed=None, husk=True, kl=(23, 59, 30)),
    Beskrivelse("solcelle_sparet_i_dag", "Solceller sparet i dag", "mdi:piggy-bank-outline", sparet_i_dag, (REGNSKAB,), **_KR, minut=True),
    Beskrivelse("solcelle_sparet_i_alt", "Solceller sparet i alt", "mdi:piggy-bank", sparet_i_alt, (REGNSKAB, BOGFOERT, BOGFOERT_DATO),
                **_KR, state_class="total", minut=True),
    Beskrivelse("wattlas_sparemaal_i_dag", "Wattlas sparemål i dag", "mdi:target", sparemaal_i_dag, (DAGSPLAN, DAGSLOG), **_KR, minut=True),
    Beskrivelse("wattlas_i_dag_solgt_kr", "Wattlas solgt i dag kr.", "mdi:cash-plus", solgt_i_dag_kr, (REGNSKAB,), **_KR, minut=True),
    Beskrivelse("solcelle_tilbagebetaling", "Solceller tilbagebetaling", "mdi:calendar-check", tilbagebetaling,
                ("sensor.solcelle_sparet_i_alt", INVESTERING, START, "sensor.energi_dagslog"), enhed=None, device_class="date", minut=True),
    Beskrivelse("selvforsyning_i_dag", "Selvforsyning i dag", "mdi:home-lightning-bolt", selvforsyning_i_dag,
                ("sensor.wattlas_i_dag_koebt", "sensor.wattlas_i_dag_forbrug"), **_PCT, state_class="measurement"),
    Beskrivelse("selvforsyning_i_alt", "Selvforsyning i alt", "mdi:home-lightning-bolt-outline", selvforsyning_i_alt,
                ("sensor.wattlas_total_koebt", "sensor.wattlas_total_forbrug"), **_PCT),
    Beskrivelse("egetforbrug_i_dag", "Egetforbrug af solstrøm i dag", "mdi:solar-power-variant", egetforbrug_i_dag,
                ("sensor.wattlas_i_dag_solgt", "sensor.wattlas_i_dag_produktion", BS_I_DAG), **_PCT, state_class="measurement"),
    Beskrivelse("egetforbrug_i_alt", "Egetforbrug af solstrøm i alt", "mdi:solar-power", egetforbrug_i_alt,
                ("sensor.wattlas_total_solgt", "sensor.wattlas_total_produktion", BS_TOTAL), **_PCT),
    Beskrivelse("wattlas_batterisalg_effekt", "Wattlas batterisalg effekt", "mdi:battery-arrow-up", batterisalg_effekt,
                ("switch.wattlas_batterisalg_aktiv", "sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_battery_output_w_power"),
                enhed="W", device_class="power", state_class="measurement"),
)


def _tal_ja(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


async def bogfoer(hass) -> None:
    """Automationen solcelle_bogfoer_sparet (fase 5): gårsdagens besparelse lægges til den bogførte total – én gang pr. dag (datovagt).
    Mangler et tal, skrives intet (som automationen, der fejlede)."""
    L = Laeser(hass)
    g = L.attr(REGNSKAB, "regnskab")
    if g is not None and not isinstance(g, Mapping):
        return
    y = (g or {}).get("yesterday") or {}
    d = y.get("date", "") if isinstance(y, Mapping) else None
    if not (isinstance(d, str) and d == str(L.nu().date() - timedelta(days=1)) and d > L.st(BOGFOERT_DATO)
            and _tal_ja(y.get("coverage", 0)) and y.get("coverage", 0) > 0):
        return
    if not (er_tal(L.st(BOGFOERT)) and _tal_ja(y.get("base")) and _tal_ja(y.get("actual"))):
        return
    ny = round(float(L.st(BOGFOERT)) + y["base"] - y["actual"] + tal(y.get("stock_end", 0), 0) - tal(y.get("stock_start", 0), 0), 2)
    from . import indstilling
    await indstilling.saet(hass, BOGFOERT, ny)
    await indstilling.saet(hass, BOGFOERT_DATO, d)


def opret_bogfoering(hass):
    """Hver time kl. xx:05 (også 00:05) og ved start, som automationen (mode: single). Giver en afmelding tilbage."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_time_change

    from .udloesere import efter_start
    koerer = [False]

    async def koer() -> None:
        if koerer[0]:
            return
        koerer[0] = True
        try:
            await bogfoer(hass)
        finally:
            koerer[0] = False

    @callback
    def tik(_nu=None) -> None:
        hass.async_create_task(koer())

    def tilmeld() -> list:
        tik()  # (udløseren "homeassistant start")
        return [async_track_time_change(hass, tik, minute=5, second=0)]
    return efter_start(hass, ("solcelle_bogfoer_sparet",), tilmeld)


_UGEDAGE = ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag")


async def ugerapport(hass) -> None:
    """Automationen energi_ugerapport (fase 5): søndag kl. 19.30 en opsummering af de sidste 7 dage (inkl. i dag). Mangler et tal i regnskabet
    eller dagsloggen, sendes intet (som automationen, der fejlede)."""
    L = Laeser(hass)
    nu = L.nu()
    if nu.weekday() != 6:
        return
    try:
        fra, dag = str(nu.date() - timedelta(days=6)), str(nu.date())
        log = [x for x in (L.attr("sensor.energi_dagslog", "dage") or []) if x["d"] >= fra and x["d"] != dag]
        g = L.attr(REGNSKAB, "regnskab") or {}
        c = g.get("current") or {}
        uge = log + [{"d": dag, "sparet": tal(L.st("sensor.solcelle_sparet_i_dag"), 0), "koeb": tal(c.get("import_cost", 0), 0),
                      "pv": tal(L.st("sensor.wattlas_i_dag_produktion"), 0)}]
        dyr = sorted(uge, key=lambda x: x["koeb"], reverse=True)[0]
        dd = _UGEDAGE[datetime.strptime(dyr["d"], "%Y-%m-%d").weekday()]
        pv, sparet, koeb = (int(round(sum(x[k] for x in uge))) for k in ("pv", "sparet", "koeb"))
        tekst = (f"Ugens energi: {f'batteriet sparede {sparet} kr. ' if uden_sol(L) and not pv else f'solcellerne producerede {pv} kWh og sparede {sparet} kr. '}"
                 f"Strømkøbet var {koeb} kr., dyreste dag {dd} med {int(round(dyr['koeb']))} kr.")
    except (KeyError, TypeError, ValueError, AttributeError):
        return
    pct = L.attr("sensor.solcelle_tilbagebetaling", "tjent_hjem_pct")
    if L.st("sensor.solcelle_tilbagebetaling") not in ("unknown", "unavailable") and isinstance(pct, (int, float)):
        tekst += f" Anlægget er {int(round(pct))} procent tjent hjem."
    from .anlaegstjek import ugens_forslag
    tekst += await ugens_forslag(hass)  # 1.1.11: højst ét, og kun med switch.wattlas_ugeforslag til
    # 1.1.3: gemt som sensor.wattlas_ugerapport ("Sidste uge" på Økonomi) – også når beskeden ikke kan sendes eller er swipet væk
    hass.bus.async_fire(UGE_HAENDELSE, {"fra": fra, "til": dag, "tekst": tekst, "pv_kwh": pv, "sparet_kr": sparet, "koeb_kr": koeb,
                                        "dyreste_dag": dd, "dyreste_kr": int(round(dyr["koeb"]))})
    await hass.services.async_call(DOMAIN, "besked", {"title": "⚡ Wattlas · ugens energi", "message": tekst, "notification_id": UGE_ID,
                                                                "data": {"tag": "energi_uge", "group": "energi", "url": "/wattlas-energi/app#okonomi"}},
                                   blocking=True)


UGE_HAENDELSE, UGE_ID = "wattlas_ugerapport", "wattlas_ugerapport"  # (fast id: kun den nyeste rapport står i Home Assistants beskeder)
_UGE_FELTER = ("fra", "til", "tekst", "pv_kwh", "sparet_kr", "koeb_kr", "dyreste_dag", "dyreste_kr")


def ugerapport_gemt(d: Mapping | None, L, forrige=None):
    """sensor.wattlas_ugerapport: den seneste søndagsrapport (tilstand = søndagens dato). Hændelsen uden et felt ændrer intet."""
    if d is None:
        return forrige, dict(L.forrige or {}), True
    return str(d["til"]), {k: d[k] for k in _UGE_FELTER}, True


SENSORER += (Beskrivelse("wattlas_ugerapport", "Wattlas ugerapport", "mdi:calendar-week", ugerapport_gemt, (), enhed=None, haendelse=UGE_HAENDELSE),)


def opret_ugerapport(hass):
    """Kl. 19.30 hver dag (rapporten selv tjekker søndag), som automationen. Giver en afmelding tilbage."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_time_change

    from .udloesere import efter_start

    @callback
    def tik(_nu) -> None:
        hass.async_create_task(ugerapport(hass))
    return efter_start(hass, ("energi_ugerapport",), lambda: [async_track_time_change(hass, tik, hour=19, minute=30, second=0)])
