"""1.1.11: Anlægstjek. Wattlas regner hver morgen seks ting efter (find) og viser dem på siden Anlægstjek – hos alle, uden AI.
- et fund er et regnestykke med det, brugeren selv kan gøre. Det, der ikke kunne regnes, står som "ikke tjekket", aldrig som i orden
- siden sender ingen beskeder. Det, brugeren skal reagere på, har sin egen advarsel (fx selvtjek.py)."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date, datetime, timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .fasevagt import NET_IMPORT, valgt as maaler_valgt
from .historik import ELBIL, FORBRUGERE
from .okonomi import _I_DAG, DAGSLOG, ETA
from .selvtjek import HUSK, IKKE_TJEKKET, NORMALE_DAGE, PRIS, SELVTJEK, SOC, TJEKSIDEN as SENSOR, _tid, aaben, eget_valg, hent, sammenlign_fra, tidligere
from .strompris import Beskrivelse, Laeser, er_tal, tal, uden_sol

_LOGGER = logging.getLogger(__name__)
FORSLAG_TIL = "switch.wattlas_ugeforslag"  # et forslag i søndagens ugerapport (til fra start)
HAENDELSE = "wattlas_anlaegstjek"
DELE = {"bil": (ELBIL, "elbil"), "andre": (FORBRUGERE, "fleksible forbrugere")}  # en del af husets forbrug; kun med, når de er sat op
FELTER = ("pv", "last", "ind", "ud", "bat", "afl")      # dagsloggens kWh: sol, forbrug, købt, solgt, ladet, afladet
FORSLAG_DAGE = 28                       # samme forslag kommer højst i ugerapporten så tit
MIN_KOEBT = 10                          # kWh på en uge, før en pris pr. kWh siger noget (dagstallene er afrundet)
FORSLAG = ("reserve", "solsalg", "batteritab")  # det, brugeren selv kan ændre i Wattlas
MIN_DAGE = 5                            # … ud af 7, før en uge regnes
HUL_KR = 5                              # kr. uden for det, dagens timepriser kan give, før der mangler målinger (dagstallene er afrundet)
TJEK = (("selvtjek", "Opladning"), ("maaling", "Målinger"), ("batteritab", "Tab i batteriet"), ("reserve", "Batteriet i de dyre timer"),
        ("solsalg", "Salg af sol"), ("forbrug", "Husets forbrug"))
UAKTUELT = "Ikke aktuelt: "  # tjekket giver ikke mening på anlægget, som det er sat op: hverken en mangel eller "ingen afvigelser"


def _k(x: float, dec: int = 1) -> str:
    return f"{x:.{dec}f}".replace(".", ",")


def raekker(dage, fra: str, til: str) -> list[dict]:
    """Dagsloggens dage fra og med `fra` til og med `til`. En dag uden forbrug er en dag uden måling, og 0 afladet på en dag med ladning er en
    tæller, der mangler (til og med 1.1.10 blev en ukendt tæller gemt som 0)."""
    return [{k: v for k, v in x.items() if k != "afl" or v or tal(x.get("bat"), 0) < 1} for x in dage or [] if isinstance(x, Mapping) and isinstance(x.get("d"), str) and fra <= x["d"] <= til
            and all(er_tal(x.get(k, 0)) for k in (*FELTER, "sparet", "koeb")) and tal(x.get("last"), 0) > 0]


def summer(rk: list[dict], L: Laeser) -> dict:
    """Ugens tal. Prisen er det betalte pr. købt kWh (med elmåleren som netmåling er det to forskellige målere: ingen pris)."""
    s = {k: round(sum(float(x.get(k) or 0) for x in rk), 1) for k in (*FELTER, "sparet", "koeb")}
    if not all("afl" in x for x in rk):  # (afladet findes først i dagsloggen fra 1.1.2: en halv sum ligner et stort tab)
        s["afl"] = None
    maal = [float(x["maal"]) for x in rk if er_tal(x.get("maal"))]
    return {"dage": len(rk), **s, "maal": round(sum(maal), 1) if rk and len(maal) == len(rk) else None,
            "kr_kwh": round(s["koeb"] / s["ind"], 2) if s["ind"] >= MIN_KOEBT and maaler_valgt(L, NET_IMPORT) is None else None,
            **{k: round(sum(x[k] for x in rk), 1) if all(k in x for x in rk) else None for k in DELE if any(k in x for x in rk)}}


def dele(rk: list[dict], rows: Mapping, L: Laeser) -> None:
    """Elbilens og de fleksible forbrugeres kWh pr. dag ind i `rk`: timernes gennemsnit i W lagt sammen. Mangler der over 4 timer, er dagen ikke målt."""
    for x in rk:
        start = datetime.fromisoformat(x["d"]).replace(tzinfo=L.nu().tzinfo)
        t0, t1 = start.timestamp(), min((start + timedelta(days=1)).timestamp(), L.nu().timestamp())
        for k, (e, _) in DELE.items():
            h = [float(r["mean"]) for r in rows.get(e) or [] if t0 <= _tid(r) < t1 and er_tal(r.get("mean"))]
            if h and len(h) >= (t1 - t0) / 3600 - 4:
                x[k] = round(sum(h) / 1000, 1)


def sat_op(L: Laeser) -> list[str]:
    """Målingerne for det, brugeren har sat op: elbilens måler og mindst én fleksibel forbruger, der er slået til."""
    return [e for e, til in ((ELBIL, "." in L.st("text.wattlas_elbil_entitet")),
                             (FORBRUGERE, any(L.st(f"switch.wattlas_forbruger{i}_aktiv") == "on" for i in (1, 2, 3)))) if til]


def _ved_reserven(rows: Mapping, reserve: float, start: float) -> tuple[int, list[list[float]]]:
    """De sidste 7 døgn før `start`: hvor mange der er målt, og timepriserne i dem, hvor batteriet stod på reserven i mindst 2 af de 6 dyreste timer."""
    soc = {_tid(r): float(r["mean"]) for r in rows.get(SOC) or [] if er_tal(r.get("mean"))}
    n, ud = 0, []
    for i in range(7):
        p = [(float(r["mean"]), _tid(r)) for r in rows.get(PRIS) or [] if er_tal(r.get("mean")) and start - 86400 * (i + 1) <= _tid(r) < start - 86400 * i]
        if len(p) < 20 or sum(t in soc for _, t in p) < 20:
            continue
        n += 1
        if sum(soc.get(t, 100) <= reserve + 2 for _, t in sorted(p)[-6:]) >= 2:
            ud.append(sorted(x for x, _ in p))
    return n, ud


def maalehuller(uge: list[dict], rows: Mapping, tz) -> tuple[int, list[tuple[dict, float]]]:
    """Hvor mange dage der har timepriser, og dem, hvor det betalte ikke kan passe med den købte strøm: [(dagen, kr. pr. kWh)]. Prisen pr. kWh må ligge
    mellem dagens laveste og højeste pris. Udviklerens 23 dage med priser: kun den ene med et hul gjorde ikke (7 kWh for 167 kr.)."""
    n, ud = 0, []
    for x in uge:
        start = datetime.fromisoformat(x["d"]).replace(tzinfo=tz)
        fra, til = start.timestamp(), (start + timedelta(days=1)).timestamp()
        p = [r for r in rows.get(PRIS) or [] if er_tal(r.get("min")) and er_tal(r.get("max")) and fra <= _tid(r) < til]
        if len(p) < 20:
            continue
        lav, hoej = min(float(r["min"]) for r in p), max(float(r["max"]) for r in p)  # (ikke timens gennemsnit: prisen kan skifte hvert kvarter)
        n, kwh, kr = n + 1, float(x["ind"] or 0), float(x["koeb"] or 0)
        if kr > hoej * (kwh + 0.1) + HUL_KR or kr < lav * (kwh - 0.1) - HUL_KR:
            ud.append((x, kr / kwh if kwh else 0.0))
    return n, ud


def har_sol(L: Laeser, u: Mapping) -> bool:
    """Solen nævnes ikke, når brugeren har valgt "ingen solceller" – medmindre inverteren alligevel har målt sol i ugen."""
    return not uden_sol(L) or (u["pv"] or 0) > 1


def find(uge: list[dict], foer: list[dict], rows: Mapping, L: Laeser, midnat: float) -> tuple[list[dict], dict[str, str]]:
    """(fund, mangler). Fund: afvigelser og forslag – hver med sit regnestykke og det, brugeren selv kan gøre i Wattlas. Mangler: {tjek: hvorfor det ikke
    kunne regnes}. `foer`: de op til 28 dage før ugen."""
    ud, mangler, u, kap = [], {}, summer(uge, L), tal(L.st("number.wattlas_batteri_kwh"), 0)

    def fund(id_, titel, tekst, goer):
        ud.append({"id": id_, "titel": titel, "tekst": tekst, "goer": goer})
    st, forklaring = L.st(SELVTJEK), str(L.attr(SELVTJEK, "forklaring") or "")
    if st == "on":
        fund("selvtjek", "Batteriet får for lidt strøm", forklaring, "Se Overvågning i Wattlas Styring. Står der andre advarsler, så begynd med dem.")
    elif st != "off" or not forklaring or forklaring.startswith(IKKE_TJEKKET):
        mangler["selvtjek"] = forklaring or "Regnes hver morgen kl. 08.15."
    elif str(L.attr(SELVTJEK, "dag") or "") < (L.nu() - timedelta(hours=8, minutes=16)).date().isoformat():  # (HA var slukket, eller målingerne kunne ikke hentes)
        mangler["selvtjek"] = f"{IKKE_TJEKKET} i dag. Det regnes hver morgen kl. 08.15."
    if len(uge) < MIN_DAGE:
        return ud, mangler | {k: f"Der skal mindst {MIN_DAGE} hele dage med målinger til. Der er {len(uge)}." for k, _ in TJEK[1:]}
    n, i_alt = len(uge), u["ind"] + u["pv"] + (u["afl"] or 0)
    rest = i_alt - u["ud"] - u["bat"] - u["last"]
    if u["afl"] is not None and abs(rest) > 0.15 * i_alt and abs(rest) > 6 * n:
        fund("maaling", "Målingerne passer ikke sammen",
             f"{'Købt, sol og afladet' if har_sol(L, u) else 'Købt og afladet'} giver {_k(i_alt, 0)} kWh. Solgt, ladet og forbrug giver {_k(i_alt - rest, 0)} kWh. Der er altså {_k(abs(rest), 0)} kWh "
             f"({_k(100 * abs(rest) / max(i_alt, i_alt - rest), 0)} %) {'for lidt' if rest > 0 else 'for meget'} i regnskabet. Tab i inverteren er typisk under 10 %.",
             "Sammenlign dagens tal under Historik med inverterens egen app."
             + (" Har du en ekstra inverter direkte i eltavlen, er dens sol ikke med i tallene her, og så kan de ikke passe." if har_sol(L, u) else ""))
    prisdage, huller = maalehuller(uge, rows, L.nu().tzinfo) if maaler_valgt(L, NET_IMPORT) is None else (n, [])  # (elmåleren: kr. og kWh er to målere)
    if huller:  # (ét fund, også når det er flere dage: siden skal ikke gentage sig selv)
        (x, pris), navne = huller[0], [f"{d.day}/{d.month}" for d in (date.fromisoformat(x["d"]) for x, _ in huller)]
        dage = navne[0] if len(navne) == 1 else f"{', '.join(navne[:-1])} og {navne[-1]}"
        fund("hul", f"Der mangler målinger fra {dage}" if len(navne) < 3 else f"Det betalte passer ikke med elprisen på {len(navne)} dage",
             f"{navne[0]} er der betalt {_k(float(x['koeb']), 0)} kr. for {_k(float(x['ind']), 0)} kWh{f', altså {_k(pris)} kr. pr. kWh' if pris else ''}. Det passer ikke med elprisen "
             f"den dag, så noget af dagen er ikke målt.{f' Det samme gælder {dage[len(navne[0]):].removeprefix(",").removeprefix(" og").strip()}.' if len(navne) > 1 else ''} "
             "Forbrug og besparelse er derfor heller ikke rigtige.",
             "Ingenting, hvis det kun er en enkelt dag. Det kan være en genstart eller en afbrydelse. Sker det ofte, så tjek forbindelsen til inverteren." if len(navne) < 3
             else "Tjek forbindelsen til inverteren, og at elpris og tariffer er sat rigtigt under Konfigurer.")
    if u["afl"] is None:
        mangler["maaling"] = "Afladningen er ikke målt alle dagene."
    elif prisdage < MIN_DAGE:
        mangler["maaling"] = "Der mangler timepriser til at regne på."
    b = [x for x in [*foer[-7:], *uge] if "afl" in x]
    ladet, afladet = (sum(float(x[k] or 0) for x in b) for k in ("bat", "afl"))
    if kap <= 0 or ladet < 5 * kap:
        mangler["batteritab"] = "Batteriet er ikke ladet nok til at regne på." if len(b) >= n else "Afladningen er ikke målt længe nok endnu."
    elif afladet + kap < 0.75 * ladet:  # (+ kap: batteriet kan være fyldt mere til sidst end til at begynde med)
        fund("batteritab", "Meget strøm går tabt i batteriet",
             f"De sidste {len(b)} dage fik batteriet {_k(ladet, 0)} kWh og gav {_k(afladet, 0)} kWh tilbage. Det er et tab på {_k(100 - 100 * afladet / ladet, 0)} %. "
             "Wattlas regner med ca. 10 %.",
             "Sæt Batterislid op i Wattlas Styring (avanceret visning), så der kun lades, når prisforskellen kan dække tabet.")
    reserve = tal(L.st("number.wattlas_reserve"), 0)
    maalt, d = _ved_reserven(rows, reserve, midnat)
    if reserve >= 25 and (kap <= 0 or maalt < 4):
        mangler["reserve"] = "Der mangler timetal for batteriet eller prisen."
    elif reserve < 25:
        mangler["reserve"] = UAKTUELT + "reserven er allerede lav."
    elif len(d) >= 4:
        kwh = (reserve - 20) / 100 * kap
        kr = sum(max(0.0, sum(p[-6:]) / 6 * ETA - sum(p[:3]) / 3 / ETA - tal(L.st("number.wattlas_slid"), 0)) * kwh for p in d)
        fund("reserve", "Batteriet er tomt i de dyre timer",
             f"{len(d)} af de sidste 7 dage stod batteriet på reserven ({_k(reserve, 0)} %) i mindst 2 af dagens 6 dyreste timer. Med en reserve på 20 % var der "
             f"{_k(kwh)} kWh mere at bruge af. Det svarer til op til ca. {_k(kr, 0)} kr. på en uge som den sidste.",
             "Sæt Reserve ned i Wattlas Styring – medmindre du holder den høj på grund af strømafbrydelser.")
    andre = any(L.st(f"switch.wattlas_forbruger{i}_aktiv") == "on" for i in (1, 2, 3)) or L.st("switch.wattlas_varmtvand") == "on" or L.st(
        "select.wattlas_lader_tilstand") in ("sol", "klar")
    salg = [x for x in uge if er_tal(x.get("salg"))]
    if har_sol(L, u) and not andre and L.st("switch.wattlas_batterisalg") != "on" and u["ud"] >= 20:
        faaet = sum(float(x["salg"]) for x in salg) / u["ud"]
        if len(salg) < n or not u["kr_kwh"]:
            mangler["solsalg"] = "Der mangler tal for køb eller salg."
        elif faaet < 0.7 * u["kr_kwh"]:
            fund("solsalg", "Du sælger sol billigere, end du køber strøm",
                 f"Du solgte {_k(u['ud'], 0)} kWh til {_k(faaet, 2)} kr. og købte {_k(u['ind'], 0)} kWh til {_k(u['kr_kwh'], 2)} kr. pr. kWh.",
                 "Har du noget, der kan vente på solen, så lad Wattlas tænde det: Fleksibel forbruger eller Varmt vand i Wattlas Styring (avanceret visning) eller elbilens Solladning.")
    elif har_sol(L, u):
        mangler["solsalg"] = UAKTUELT + ("du har allerede noget, der kan bruge solen." if u["ud"] >= 20 else "du solgte næsten ingen strøm.")
    if len(foer) < 10:
        mangler["forbrug"] = f"Der skal mindst 10 dage før ugen til. Der er {len(foer)}."
    else:
        nu_, foer_ = u["last"] / n, sum(float(x["last"]) for x in foer) / len(foer)
        if nu_ > 1.3 * foer_ and nu_ - foer_ >= 5:
            fund("forbrug", "Huset bruger mere strøm end før",
                 f"Huset brugte {_k(nu_, 0)} kWh om dagen mod {_k(foer_, 0)} kWh de {len(foer)} dage før.",
                 "Koldt vejr, elbil og gæster kan forklare det. Ellers kig efter noget, der står tændt. Wattlas lægger selv planen efter det nye forbrug.")
    return ud, mangler


def status(fund: list[dict], mangler: Mapping, sol: bool = True) -> list[dict]:
    """Én linje pr. tjek: fund, mangler eller uaktuelt (med hvorfor) eller ok. Et fund vinder: det er regnet, selv om resten af tjekket ikke kunne."""
    har = {"maaling" if x["id"] == "hul" else x["id"] for x in fund}
    return [{"navn": navn, "status": "fund" if k in har else "uaktuelt" if mangler.get(k, "").startswith(UAKTUELT) else "mangler" if k in mangler else "ok", "hvorfor": "" if k in har else mangler.get(k, "")}
            for k, navn in TJEK if sol or k != "solsalg"]


def _i_dag(L: Laeser) -> dict:
    """Dagen til nu, som en række i dagsloggen (søndag aften, hvor dagsloggen endnu ikke har den)."""
    c = (L.attr("sensor.emhass_besparelse_regnskab", "regnskab") or {}).get("current") or {}
    return {"d": L.nu().date().isoformat(), "sparet": round(tal(L.st("sensor.solcelle_sparet_i_dag"), 0), 2), "koeb": round(tal(c.get("import_cost"), 0), 2),
            "salg": round(tal(c.get("export_income"), 0), 2), **{k: round(tal(L.st(e), 0), 1) for k, e in _I_DAG.items()}}


async def regn(hass: HomeAssistant, med_i_dag: bool = False, nyt: bool = False) -> dict:
    """Ugens tal, afvigelser og forslag. `nyt`: du har sagt, at batteriets lavere niveau er dit eget valg."""
    L = Laeser(hass)
    nu, dage = L.nu(), L.attr(DAGSLOG, "dage")
    i_dag, d = nu.date(), lambda n: (nu.date() - timedelta(days=n)).isoformat()  # noqa: E731
    f = 0 if med_i_dag else 1
    uge = raekker(dage, d(f + 6), d(1)) + (raekker([_i_dag(L)], d(0), d(0)) if med_i_dag else [])
    foer = raekker(dage, d(f + 34), d(f + 7))
    rows = await hent(hass, sat_op(L)) or {}
    dele([*foer, *uge], rows, L)
    midnat = nu.replace(hour=0, minute=0, second=0, microsecond=0)
    for x in uge:
        start = datetime.fromisoformat(x["d"]).replace(tzinfo=nu.tzinfo)
        t0, t1 = start.timestamp(), (start + timedelta(days=1)).timestamp()
        h = [r for r in rows.get(SOC) or [] if t0 <= float(r["start"]) < t1 and er_tal(r.get("max")) and er_tal(r.get("min"))]
        if h:
            x |= {"soc_hoej": round(max(r["max"] for r in h)), "soc_lav": round(min(r["min"] for r in h))}
    u, g = summer(uge, L), summer([x for x in foer if x["d"] >= d(f + 13)], L)
    fund, mangler = find(uge, foer, rows, L, midnat.timestamp())
    kap = tal(L.st("number.wattlas_batteri_kwh"), 0)
    gemt_ = {k: L.attr(SENSOR, k) for k in HUSK}
    nyt = nyt and aaben(gemt_["tidligere"]) is not None  # (er ingen i gang, er der intet at afslutte – og sammenligningen skal ikke begynde forfra)
    gemt_ |= {"siden": i_dag.isoformat() if nyt else sammenlign_fra(L, gemt_), "kwh": kap or gemt_["kwh"]}
    if nyt:
        gemt_["tidligere"] = [{**x, "normale": NORMALE_DAGE, "valgt": True} if x["normale"] < NORMALE_DAGE else x for x in gemt_["tidligere"] or []]
    gemt_ |= tidligere(L, rows, gemt_)[0]
    return {"d": i_dag.isoformat(), "uge": med_i_dag, **gemt_, "fra": d(f + 6), "til": d(f), "u": u, "f": g, "fund": fund, "tjek": status(fund, mangler, har_sol(L, u))}


def naevnte(hass: HomeAssistant) -> dict:
    """Forslagene, ugerapporten har nævnt inden for FORSLAG_DAGE: {id: dato}."""
    s, graense = hass.states.get(SENSOR), (dt_util.now().date() - timedelta(days=FORSLAG_DAGE)).isoformat()
    return {k: v for k, v in (s and s.attributes.get("naevnt") or {}).items() if v > graense}


def naeste(hass: HomeAssistant, fund: list[dict]) -> dict | None:
    """Det første forslag, der ikke er nævnt for nylig. Ingen, når forslag er slået fra."""
    if not hass.states.is_state(FORSLAG_TIL, "on"):
        return None
    return next((x for x in fund if x["id"] in FORSLAG and x["id"] not in naevnte(hass)), None)


async def koer(hass: HomeAssistant, uge: bool = False, nyt: bool = False) -> None:
    """Wattlas' tjek: hver morgen, søndag aften (`uge`: med dagen i dag, som ugerapporten), og når brugeren trykker."""
    if nyt:
        eget_valg(hass)
    r = await regn(hass, uge, nyt)
    x = naeste(hass, r["fund"]) if uge else None  # (det, ugerapporten lige har nævnt: ugens_forslag, et minut før)
    hass.bus.async_fire(HAENDELSE, {**r, "naevnt": naevnte(hass) | ({x["id"]: r["d"]} if x else {})})


async def ugens_forslag(hass: HomeAssistant) -> str:
    """Én linje til søndagens ugerapport: et forslag, brugeren selv kan udføre (regnet, aldrig AI'ens). Tom uden et nyt forslag, når forslag er
    slået fra, og hvis det fejler."""
    try:
        x = naeste(hass, (await regn(hass, True))["fund"])
    except Exception:  # noqa: BLE001 (rapporten skal ud, også når tallene til forslaget mangler)
        _LOGGER.exception("Wattlas: ugens forslag kunne ikke regnes")
        return ""
    return f" Forslag: {x['titel']}. {x['goer']}" if x else ""


def gemt(d: Mapping, L, forrige=None):
    """sensor.wattlas_anlaegstjek: tilstand = hvornår; egenskaber = ugens tal, fund og status pr. tjek."""
    return dt_util.now().isoformat(timespec="seconds"), {k: d[k] for k in ("fra", "til", "u", "f", "fund", "tjek", "naevnt", *HUSK)}, True


SENSORER = (Beskrivelse("wattlas_anlaegstjek", "Wattlas anlægstjek", "mdi:clipboard-check-outline", gemt, (), enhed=None, haendelse=HAENDELSE),)


def opret(hass: HomeAssistant):
    """Wattlas' eget tjek: kl. 08.20, efter selvtjekket 08.15, og søndag 19.31, lige efter ugerapporten. Giver en afmelding tilbage."""
    from homeassistant.helpers.event import async_track_time_change

    from .udloesere import efter_start

    @callback
    def morgen(_nu) -> None:
        hass.async_create_task(koer(hass))

    @callback
    def aften(nu) -> None:
        if nu.weekday() == 6:
            hass.async_create_task(koer(hass, True))
    return efter_start(hass, (), lambda: [async_track_time_change(hass, morgen, hour=8, minute=20, second=0),
                                          async_track_time_change(hass, aften, hour=19, minute=31, second=0)])
