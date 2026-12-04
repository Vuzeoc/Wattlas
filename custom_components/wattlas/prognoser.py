"""Overblikkets to prognoser og prisniveauet som egne sensorer (før: trigger-skabeloner i wattlas_prognoser.yaml og wattlas_status.yaml, omskrivningen fase 3 – første trigger-
skabelon): hvor længe batteriet rækker (ud fra den godkendte plan) og den billigste hele time fremover. Begge styrer intet; appen og
brugerens egne automationer læser dem. Skabelonerne regnede hvert minut og ved ændringer i deres kilder – det gør sensorerne også (via
alle kilderne, så de kan være op til et minut hurtigere). Rene beregninger som 0.9.0 – tests/test_prognoser.py."""
from __future__ import annotations

from collections.abc import Mapping

from datetime import timedelta

from homeassistant.util import dt as dt_util

from .kilder import as_timestamp, rund
from .strompris import Beskrivelse, Laeser, Resultat, er_tal, koeb, tal, tarif

PLAN, RESERVE, MAKS, STORM, OVERTAGET = ("sensor.emhass_gemt_plan", "number.wattlas_reserve", "number.wattlas_maks_soc", "binary_sensor.wattlas_storm",
                                         "switch.emhass_har_overtaget")
SPOT = "sensor.wattlas_spotpris"
LAV, HOEJ, SPIDS, AFGIFT, TILLAEG = ("number.wattlas_nettarif_lav", "number.wattlas_nettarif_hoej", "number.wattlas_nettarif_spids",
                                     "number.wattlas_elafgift", "number.wattlas_tillaeg")


def _lokal(ts: float):
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _kl(ts: float) -> str:
    return _lokal(ts).strftime("%H:%M")  # som timestamp_custom('%H:%M')


def _plan(L: Laeser) -> dict:
    t = L.nu().timestamp()
    gyldig = L.attr(PLAN, "schema") == 1 and 0 <= t - as_timestamp(L.st(PLAN), 0) < 7200
    res = max(5, tal(L.st(RESERVE), 15))
    bund = max(res, min(80, max(tal(L.st(MAKS), 0) or 100, res))) if L.st(STORM) == "on" and L.st(OVERTAGET) == "on" else res
    tom = kl = fuld = slut = None
    laveste = 101
    for r in (L.attr(PLAN, "rows") or []) if gyldig else []:
        if not (len(r) == 4 and er_tal(r[0]) and er_tal(r[3]) and float(r[0]) + 1800 > t):
            continue
        s, soc = float(r[0]) + 1800, float(r[3])
        if tom is None and soc <= bund + 1:
            tom = s
        if soc < laveste:
            laveste, kl = soc, s
        if fuld is None and soc >= 99:
            fuld = s
        slut = s
    return {"tom": tom, "soc": laveste if kl is not None else None, "kl": kl, "fuld": fuld, "slut": slut}


def batteri_raekker_til(L: Laeser) -> Resultat:
    p = _plan(L)
    if p["slut"] is None:
        return None, {"hele_planen": p["tom"] is None, "laveste_soc": None, "laveste_kl": None, "fuldt_kl": None, "tekst": "Ingen gyldig plan"}, False
    soc = int(rund(p["soc"], 0)) if p["soc"] is not None else None
    tekst = (f"Rækker til kl. {_kl(p['tom'])} – derefter bruger huset nettet" if p["tom"] is not None else
             f"Rækker hele planen (til kl. {_kl(p['slut'])}) – laveste {soc} % kl. {_kl(p['kl'])}")
    return _lokal(p["tom"] if p["tom"] is not None else p["slut"]), {
        "hele_planen": p["tom"] is None, "laveste_soc": soc, "laveste_kl": _kl(p["kl"]) if p["kl"] is not None else None,
        "fuldt_kl": _kl(p["fuld"]) if p["fuld"] is not None else None, "tekst": tekst}, True


def _billigst(L: Laeser) -> tuple:
    fra = ((L.nu().timestamp() - 60) // 3600 + 1) * 3600  # fra næste hele time (den lige startede holdes 1 min, så en tidspunkt-udløser når at køre)
    t, n = {}, {}
    for p in (L.attr(SPOT, "raw_today") or []) + (L.attr(SPOT, "raw_tomorrow") or []):
        if isinstance(p, Mapping) and er_tal(p.get("price")) and as_timestamp(p.get("hour"), 0) >= fra:
            h = str(int((as_timestamp(p.get("hour"), 0) // 3600) * 3600))
            t[h] = t.get(h, 0) + float(p["price"])
            n[h] = n.get(h, 0) + 1
    fuld = 4 if n and max(n.values()) == 4 else 1  # kvarterpriser: kun timer med alle fire kvarterer
    start = pris = None
    for h, s in t.items():
        if n[h] != fuld:
            continue
        p = koeb(s / fuld, _net(L, int(h)), tal(L.st(AFGIFT), 0), tal(L.st(TILLAEG), 0))
        if pris is None or p < pris:
            start, pris = int(h), p
    return start, pris


def billigste_time(L: Laeser) -> Resultat:
    start, pris = _billigst(L)
    return (_lokal(start) if start is not None else None), {
        "pris": rund(pris, 2) if pris is not None else None, "slut": str(_lokal(start + 3600)) if start is not None else None}, start is not None


def _net(L: Laeser, ts: float) -> float:
    time_ = int(_lokal(ts).strftime("%H"))
    return tal(L.st({"lav": LAV, "spids": SPIDS, "hoej": HOEJ}[tarif(time_)]), 0)


def priser(L: Laeser) -> tuple[list[float], tuple[float, float] | None]:
    """Alle kendte købspriser i dag og i morgen (sorteret) og timens (start, pris) – None, når den ikke kendes."""
    t = L.nu().timestamp()
    alle, nu = [], None
    for p in (L.attr(SPOT, "raw_today") or []) + (L.attr(SPOT, "raw_tomorrow") or []):
        if not (isinstance(p, Mapping) and er_tal(p.get("price")) and as_timestamp(p.get("hour"), 0) > 0):
            continue
        s = as_timestamp(p.get("hour"), 0)
        pris = koeb(float(p["price"]), _net(L, s), tal(L.st(AFGIFT), 0), tal(L.st(TILLAEG), 0))
        alle.append(pris)
        if s <= t and (nu is None or s >= nu[0]):
            nu = (s, pris)
    return sorted(alle), (nu if nu is not None and t - nu[0] < 3600 else None)


def billig(L: Laeser, del_: int) -> bool:
    """Timen er blandt de billigste 1/del_ af de kendte priser (del_ = 3: som prisniveauet "billig"). Ukendt eller (næsten) ens priser: nej."""
    srt, nu = priser(L)
    n = len(srt)
    return n >= 3 and nu is not None and srt[int(2 * n / 3)] - srt[int(n / 3)] >= 0.005 and nu[1] <= srt[int(n / del_)]


def prisniveau(L: Laeser) -> Resultat:
    """Billig/normal/dyr: timens købspris mod tredjedelene af alle kendte priser i dag og i morgen (som skabelonen i wattlas_status.yaml)."""
    srt, nu = priser(L)
    n = len(srt)
    if not (n >= 3 and nu is not None):
        return None, {"pris": None, "billig_til": None, "dyr_over": None}, False
    lav, hoej = srt[int(n / 3)], srt[int(2 * n / 3)]
    niveau = "normal" if hoej - lav < 0.005 else "billig" if nu[1] <= lav else "normal" if nu[1] <= hoej else "dyr"  # (næsten) ens priser: normal
    return niveau, {"pris": rund(nu[1], 2), "billig_til": rund(lav, 2), "dyr_over": rund(hoej, 2)}, True


_PV = "sensor.p_pv_forecast"
_SERIER = (("L", "sensor.p_load_forecast", "forecasts", "p_load_forecast"), ("D0", "sensor.p_deferrable0", "deferrables_schedule", "p_deferrable0"),
           ("D1", "sensor.wattlas_lader_plan", "deferrables_schedule", "wattlas_lader_plan"),
           ("D2", "sensor.wattlas_forbruger2_plan", "deferrables_schedule", "wattlas_forbruger2_plan"),
           ("D3", "sensor.wattlas_forbruger3_plan", "deferrables_schedule", "wattlas_forbruger3_plan"), ("G", "sensor.p_grid_forecast", "forecasts", "p_grid_forecast"),
           ("K", "sensor.unit_load_cost", "unit_load_cost_forecasts", "unit_load_cost"), ("S", "sensor.unit_prod_price", "unit_prod_price_forecasts", "unit_prod_price"))


def _serie(L: Laeser, eid: str, attr: str, noegle: str) -> dict:
    """En EMHASS-serie som {tidspunkt: værdi} – kun fra samme publicering som solprognosen (en udeladt last står ellers på sin gamle plan)."""
    s, pv = L.hass.states.get(eid), L.hass.states.get(_PV)
    # lasterne skal være fra præcis samme udgivelse (en udgivelse tager under 60 s): en last, den nyeste plan har taget ud, gav ellers et for højt
    # sparemål (audit 4/12 D1). De andre serier må aldrig mangle – læst som 0 gav de et forkert mål hele dagen – så de har 12 min
    if s is None or pv is None or abs(pv.last_reported.timestamp() - s.last_reported.timestamp()) >= (60 if attr == "deferrables_schedule" else 720):
        return {}
    return {str(x["date"]): x.get(noegle) for x in (s.attributes.get(attr) or [])}  # (et manglende felt tæller som 0, som skabelonen)


def dagsplan(L: Laeser) -> Resultat:
    """Kl. 23:50: morgendagens plan pr. kvarter/halvtime (sol, last inkl. udskydelige laster, net, købs- og salgspris; tid som Unix-sekunder,
    for ved vintertid findes kl. 02 to gange), og dagens plan flyttes til `forrige` – kortet *Plan mod virkelighed* sammenligner. Som
    trigger-skabelonen i wattlas_dagsplan.yaml."""
    d = (L.nu() + timedelta(days=1)).date().isoformat()
    S = {n: _serie(L, *x) for n, *x in _SERIER}
    v = lambda n, t: tal(S[n].get(t, 0), 0)  # noqa: E731
    plan = [[int(as_timestamp(x["date"], None)), rund(tal(x.get("p_pv_forecast"), 0), 0), rund(v("L", t) + v("D0", t) + v("D1", t) + v("D2", t) + v("D3", t), 0),
             rund(v("G", t), 0), rund(v("K", t), 3), rund(v("S", t), 3)]
            for x in (L.attr(_PV, "forecasts") or []) if (t := str(x["date"]))[:10] == d]
    return d, {"forrige_dag": L.tilstand if L.tilstand not in (None, "unknown", "unavailable") else None, "forrige": (L.forrige or {}).get("plan"), "plan": plan}, True


SENSORER = (
    Beskrivelse("wattlas_batteri_raekker_til", "Wattlas batteriet rækker til", "mdi:battery-clock", batteri_raekker_til,
                (PLAN, RESERVE, MAKS, STORM, OVERTAGET), enhed=None, device_class="timestamp", minut=True),
    Beskrivelse("wattlas_billigste_time", "Wattlas billigste time", "mdi:clock-check-outline", billigste_time, (SPOT, LAV, HOEJ, SPIDS, AFGIFT, TILLAEG),
                enhed=None, device_class="timestamp", minut=True),
    Beskrivelse("wattlas_dagsplan", "Wattlas dagsplan", "mdi:calendar-check-outline", dagsplan, (), enhed=None, husk=True, kl=(23, 50, 0)),
    Beskrivelse("wattlas_prisniveau", "Wattlas prisniveau", "mdi:cash-clock", prisniveau, (SPOT, LAV, HOEJ, SPIDS, AFGIFT, TILLAEG),
                enhed=None, minut=True),
)
