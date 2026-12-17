"""1.1.11: dagligt selvtjek kl. 08:15 – "fik batteriet den strøm, det plejer?". De andre advarsler ser på øjeblikket og kan ikke se en plan, der selv
er for lav (live 13.–15/12: batteriet nåede 39 % i stedet for 99 %, og alt så rigtigt ud). To regler på tal, der allerede findes:
1) i nat mod planen fra i går aftes (sensor.wattlas_dagsplan) – fanger den første nat
2) det sidste døgn mod de 14 foregående – fanger, at planen selv er blevet for lav. Kun når priserne gjorde det værd at lade, og først den anden lave dag.
Prøvet på udviklerens data: fejlen 13.–15/12 meldes den anden morgen, og ingen af de 10 nætter (regel 1) og 18 morgener (regel 2) før gør. Det er kun en besked: intet i
styringen læser den. Rene funktioner – tests/test_selvtjek.py."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from functools import partial
from statistics import median

from homeassistant.helpers.dispatcher import async_dispatcher_send

from .inddata import SKYGGE_K, TS_MAKS_S, TS_TIL
from .kilder import as_timestamp
from .okonomi import DAGSPLAN, ETA
from .regler import REGLER, _regel
from .strompris import Beskrivelse, Laeser, er_tal, tal

SELVTJEK, IKKE_TJEKKET, TJEKSIDEN = "binary_sensor.emhass_ui_selvtjek", "Ikke tjekket", "sensor.wattlas_anlaegstjek"
SOC, PRIS, LADET = "sensor.emhass_m_battery_soc", "sensor.emhass_ui_koebspris", "sensor.wattlas_i_dag_ladet"
DAGE, HENT_DAGE = 14, 45  # regel 2's sammenligning: de sidste 14 gode dage, så langt tilbage der hentes. Varer en fejl længere, måles der mod det normale fra før den
MIN_DAGE = 4
NAER_RESERVE = 10   # procentpoint over reserven
TIDLIGERE_DAGE, NORMALE_DAGE = 30, 2  # siden Anlægstjek: så langt tilbage vises hændelser, og så mange normale dage, før en er overstået
EGET_S = 3600       # så længe skal du selv have styret på en dag, før den ikke tæller
LADET_STEG = 20     # procentpoint, batteriet skal stige på en dag, før den viser, at det bliver ladet (et batteri, der bare står fuldt, gør ikke)
DAEKKET = 0.25      # så stor en del af forbruget i de dyre timer må planen højst ville købe, før batteriet skulle have været ladet mere
STIME = 4           # så mange lave dage i træk er ikke længere meningen, uanset hvad planen sagde
VARSEL_DAGE = 2  # så mange lave dage i den samme hændelse, før der kommer en besked: én er for det meste vejret, eller at planen med vilje ladede lidt
VAERD_KR = 0.25     # kr./kWh, der skal være tilbage efter tab og slid, før "batteriet blev ikke ladet" er værd at melde
_NATURLIGT = ("Det kan have en naturlig grund, fx en strømafbrydelse, eller at du selv har ændret noget. Ellers: se Overvågning. Wattlas ændrer intet ud fra "
              "denne advarsel.")

SIGNAL = "wattlas_selvtjek_eget_valg"
HUSK = ("tidligere", "set", "fri", "kwh", "siden")  # det, sensoren Anlægstjek gemmer fra dag til dag
# dit eget valg i recorderens historik: {entitet: tilstanden, der betyder, at Wattlas ikke styrede efter planen}
EGET = {"switch.emhass_styring_aktiv": "off", SKYGGE_K: "on", "binary_sensor.wattlas_ferie": "on", "binary_sensor.wattlas_tilsidesaettelse_aktiv": "on"}
VALGT = f"{IKKE_TJEKKET}: du har sagt, at batteriets niveau er dit eget valg. Det bliver tjekket igen i morgen kl. 08.15."
EGET_VALG = f"{IKKE_TJEKKET}: styringen er fra, der er ferie, eller du har selv styret batteriet det sidste døgn."


def _tid(r) -> float:
    return r["start"].timestamp() if hasattr(r["start"], "timestamp") else float(r["start"])


def _loft(L: Laeser) -> float:
    """Har du selv sat højeste batteriniveau ned, er det det normale (0 = 100 %)."""
    maks = tal(L.st("number.wattlas_maks_soc"), 0)
    return max(50.0, maks) if maks > 0 else 100.0


def normalt_soc(L: Laeser, foer: list[float]) -> float | None:
    """Det højeste niveau, batteriet plejer at nå."""
    return min(median(foer), _loft(L)) if len(foer) >= MIN_DAGE else None


def aaben(ud: list[dict] | None) -> dict | None:
    """Den hændelse, der ikke er overstået (der er højst én)."""
    return next((x for x in ud or [] if x["normale"] < NORMALE_DAGE), None)


def haendelsens_normale(L: Laeser, x: Mapping) -> float:
    """Det normale fra før hændelsen. Er batteriet gjort større siden, når den samme strøm ikke så højt."""
    kap, foer = tal(L.st("number.wattlas_batteri_kwh"), 0), tal(x.get("kwh"), 0)
    return min(x["normalt"] * (min(1.0, foer / kap) if kap > 0 and foer > 0 else 1.0), _loft(L))


def sammenlign_fra(L: Laeser, gemt: Mapping | None = None) -> str:
    """ISO-dato: kun dage fra og med den er med i det normale ("" = alle). Den flyttes, når du siger, at et nyt niveau er dit eget valg, og når batteriets
    størrelse ændres mere end 20 %."""
    hent_ = gemt.get if gemt else lambda k: L.attr(TJEKSIDEN, k)
    kap, foer = tal(L.st("number.wattlas_batteri_kwh"), 0), tal(hent_("kwh"), 0)
    return L.nu().date().isoformat() if kap > 0 and foer > 0 and abs(kap - foer) > 0.2 * foer else hent_("siden") or ""


def eget_valg(hass) -> None:
    """Du har sagt, at det er dit eget valg: advarslen slukkes nu og ikke først i morgen kl. 08.15. ("Ikke tjekket" giver ingen besked om "normal igen")"""
    if (s := hass.states.get(SELVTJEK)) is not None and (s.state == "on" or s.attributes.get("varslet")):
        async_dispatcher_send(hass, SIGNAL)


def langt_under(hoejest: float, normalt: float) -> bool:
    return hoejest < 0.6 * normalt and normalt - hoejest >= 30


def manglede(L: Laeser, lavest: float, priser: list[float]) -> bool:
    """Batteriet kom også ned mod reserven (ellers manglede det ikke strøm), og det kunne betale sig at lade."""
    return lavest <= tal(L.st("number.wattlas_reserve"), 20) + NAER_RESERVE and vaerd(priser, tal(L.st("number.wattlas_slid"), 0))


def planen_daekkede(L: Laeser, iso: str) -> bool:
    """Ville planen den dag næsten intet købe i de dyreste 6 timer? Så skulle batteriet ikke lades mere, og et lavt niveau er meningen – eller også kom der mindre
    sol, eller huset brugte mere, end nogen vidste. Var planen selv for lav, købte den i de dyre timer (udviklerens anlæg 14. og 15/12: 64 og 52 % af forbruget).
    Kun dagen i går kan ses efter: ældre planer gemmes ikke."""
    plan = L.attr(DAGSPLAN, "forrige") if L.attr(DAGSPLAN, "forrige_dag") == iso else None
    if not plan or len(plan) < 2 or len(plan[0]) < 5:
        return False
    dyre = sorted(plan, key=lambda r: -float(r[4]))[:round(6 * 3600 / (plan[1][0] - plan[0][0]))]
    return sum(max(0.0, float(r[3])) for r in dyre) <= DAEKKET * sum(max(0.0, float(r[2])) for r in dyre)


def planlagt_kwh(plan, til: float) -> float:
    """Det, planen ville lade fra elnettet ind i batteriet (batteriets side) før `til`: rækkerne er [tid, sol W, forbrug W, net W, …]. Solen tæller ikke:
    en skyet morgen er ikke en fejl."""
    r = [[float(x) for x in row[:4]] for row in plan or []]
    ud = 0.0
    for i, (ts, sol, last, net) in enumerate(r):
        slut = r[i + 1][0] if i + 1 < len(r) else ts + (ts - r[i - 1][0] if i else 0)
        ud += max(0.0, min(net, net + sol - last)) * max(0.0, min(slut, til) - ts) / 3.6e6 * ETA
    return ud


def mere_sol(nu_: list | None, plan: list, fra: float) -> float:
    """Så mange kWh mere sol venter den nyeste plan resten af dagen end den fra i går aftes. Så er det rigtigt, at der blev ladet mindre i nat.
    `nu_`: p_pv_forecast som udgivet, `plan`: dagsplanens rækker."""
    ny = {int(as_timestamp(x.get("date"), 0)): tal(x.get("p_pv_forecast"), 0) for x in nu_ or []}
    return max(0.0, sum((ny[t] - float(sol)) * (plan[1][0] - plan[0][0]) for t, sol, *_ in plan if t >= fra and t in ny) / 3.6e6) if len(plan) > 1 else 0.0


def vaerd(priser: list[float], slid: float) -> bool:
    """Kunne det betale sig at lade i de billigste 3 timer til de dyreste 6?"""
    p = sorted(priser)
    return len(p) >= 20 and sum(p[-6:]) / 6 * ETA - sum(p[:3]) / 3 / ETA - slid >= VAERD_KR


def regel_gjaldt(L: Laeser, fra: datetime, til: datetime) -> bool:
    """Gjaldt en af dine tidsregler på noget tidspunkt (hvert kvarter) – planen kender dem ikke. En regel for hverdage eller fridage tæller med alle dage: sensoren
    ved kun, hvad det er i dag."""
    regler = [{**r, "dage": "alle"} if isinstance(r, Mapping) and r.get("dage") in ("hverdage", "fridage") else r for r in L.attr(REGLER, "regler") or []]
    while fra < til:
        da = Laeser(L.hass)
        da.nu, da.attr = (lambda t=fra: t), (lambda e, k: regler if e == REGLER else L.attr(e, k))
        if _regel(da)[0] != "ingen":
            return True
        fra += timedelta(minutes=15)
    return False


def perioder(historik: Mapping, nu: float) -> list[list[float]]:
    """[[fra, til]], hvor du selv styrede. `historik`: recorderens tilstande pr. entitet, ældste først. (last_changed er ikke nok: en genstart nulstiller den)"""
    return [[s.last_updated.timestamp(), n.last_updated.timestamp() if n else nu] for e, l in historik.items() for s, n in zip(l, [*l[1:], None]) if s.state == EGET.get(e)]


def egen_styring(rows: Mapping, fra: float, til: float) -> bool:
    return sum(max(0.0, min(b, til) - max(a, fra)) for a, b in rows.get("eget") or []) >= EGET_S


def selvtjek(L: Laeser, rows: dict) -> tuple[bool, dict]:
    """(advarsel, egenskaber). `rows`: se hent()."""
    nu = L.nu()
    time_, dag = nu.replace(minute=0, second=0, microsecond=0), nu.replace(hour=0, minute=0, second=0, microsecond=0)
    slut, midnat = time_.timestamp(), dag.timestamp()
    soc = [(_tid(r), float(r["max"])) for r in rows.get(SOC) or [] if er_tal(r.get("max"))]
    doegn = [v for t, v in soc if slut - 86400 <= t < slut]
    hoejest = max(doegn) if len(doegn) >= 20 else None
    ladet, kap = L.st(LADET), tal(L.st("number.wattlas_batteri_kwh"), 0)
    plan = planlagt_kwh(L.attr(DAGSPLAN, "plan"), slut) if L.st(DAGSPLAN) == nu.date().isoformat() and L.attr(DAGSPLAN, "plan") else None
    if plan is not None:
        plan = max(0.0, plan - ETA * mere_sol(L.attr("sensor.p_pv_forecast", "forecasts"), L.attr(DAGSPLAN, "plan"), slut))
    e = {"dag": nu.date().isoformat(), "planlagt_kwh": None if plan is None else round(plan, 1), "ladet_kwh": round(float(ladet), 1) if er_tal(ladet) else None,
         "hoejeste_soc": hoejest, "normal_soc": None, "varslet": L.st(SELVTJEK) == "on" or bool(L.attr(SELVTJEK, "varslet")), "forklaring": "Batteriet fik den strøm, det plejer."}
    # dit eget valg er ikke en fejl: styringen fra, skygge, ferie, eller en tilsidesættelse – nu eller i det sidste døgn
    if (L.st("switch.emhass_styring_aktiv") != "on" or L.st(SKYGGE_K) == "on" or L.st("binary_sensor.wattlas_ferie") == "on"
            or slut - 86400 < as_timestamp(L.st(TS_TIL), 0) <= slut + TS_MAKS_S or egen_styring(rows, slut - 86400, nu.timestamp())):
        return False, {**e, "forklaring": EGET_VALG}
    gemt, normalt = tidligere(L, rows)  # (dagen i går er slut: samme bedømmelse som siden Anlægstjek gemmer om fem minutter)
    haendelse = aaben(gemt["tidligere"])
    e["normal_soc"] = normalt
    # 1) i nat mod planen. Ikke når en regel gjaldt, og ikke når batteriet alligevel blev fyldt
    i_nat = [v for t, v in soc if midnat <= t < slut]
    i_nat_lidt = (plan is not None and er_tal(ladet) and kap > 0 and i_nat and max(i_nat) < 80 and float(ladet) < 0.5 * plan and plan - float(ladet) >= 0.25 * kap)
    if i_nat_lidt and not regel_gjaldt(L, dag, time_):
        return True, {**e, "forklaring": f"Batteriet har kun fået {float(ladet):.0f} kWh siden midnat. Planen fra i går aftes sagde {plan:.0f} kWh. "
                      + _NATURLIGT}
    # 2) det sidste døgn mod de foregående. Kun når batteriet manglede strøm, og ingen regel gjaldt
    lavest = min((float(r["min"]) for r in rows.get(SOC) or [] if er_tal(r.get("min")) and slut - 86400 <= _tid(r) < slut), default=100.0)
    priser = [float(r["mean"]) for r in rows.get(PRIS) or [] if er_tal(r.get("mean")) and slut - 86400 <= _tid(r) < slut]
    doegnet_lavt = hoejest is not None and normalt is not None and langt_under(hoejest, normalt) and manglede(L, lavest, priser)
    regel = regel_gjaldt(L, time_ - timedelta(days=1), time_)
    daekket = doegnet_lavt and haendelse is None and planen_daekkede(L, (nu - timedelta(days=1)).date().isoformat())
    foer = [v for t, v in soc if slut - 2 * 86400 <= t < slut - 86400]  # (48 timer i træk: den første af dem er måske ikke slut som kalenderdag)
    enkelt = doegnet_lavt and (haendelse is None or haendelse["dage"] < VARSEL_DAGE and not (len(foer) >= 20 and langt_under(max(foer), normalt)))
    if doegnet_lavt and not regel and not enkelt:  # (dækkede planen de dyre timer, er det altid den første lave dag)
        return True, {**e, "forklaring": f"Batteriet nåede højst {hoejest:.0f} % det sidste døgn. Det plejer at nå ca. {normalt:.0f} %, og der var forskel nok "
                      "på elpriserne til, at det kunne betale sig at lade. " + _NATURLIGT}
    # en advarsel, der er slået til, står, til hændelsen er overstået – ellers kom "Normal igen" på en dag, hvor der bare ikke var grund til at lade
    # ("varslet" huskes også gennem en dag, hvor du selv styrede: den slukker advarslen uden at hændelsen er overstået)
    e["varslet"] = e["varslet"] and haendelse is not None
    if regel and (i_nat_lidt or doegnet_lavt or e["varslet"]):  # (en regel kan være grunden: hverken en fejl eller i orden)
        return False, {**e, "forklaring": f"{IKKE_TJEKKET}: en af dine tidsregler gjaldt det sidste døgn."}
    if e["varslet"]:
        d = date.fromisoformat(haendelse["fra"])
        return True, {**e, "forklaring": f"Batteriet har fået for lidt strøm siden {d.day}/{d.month}. Advarslen står, til det er ladet normalt i {NORMALE_DAGE} dage. " + _NATURLIGT}
    if daekket:
        return False, {**e, "forklaring": f"Batteriet nåede højst {hoejest:.0f} % det sidste døgn. Planen regnede med, at det var nok til de dyre timer."}
    if enkelt:
        return False, {**e, "forklaring": f"Batteriet nåede højst {hoejest:.0f} % det sidste døgn. Det plejer at nå ca. {normalt:.0f} %. Det kan være vejret, eller at planen "
                       "ikke ville lade mere. Sker det igen, får du en besked."}
    if (plan is None or not er_tal(ladet) or not i_nat) and (hoejest is None or normalt is None or len(priser) < 20):
        return False, {**e, "forklaring": f"{IKKE_TJEKKET}: der er ikke målinger nok endnu."}
    return False, e


def _ladet_til(soc: list[list[float]]) -> float:
    """Det niveau, batteriet blev ladet op til den dag: [[højeste, laveste] pr. time], ældste først. 0, når det ikke steg LADET_STEG."""
    bund, op = 100.0, 0.0
    for hoejest, lavest in soc:
        op, bund = max(op, hoejest if hoejest - bund >= LADET_STEG else 0.0), min(bund, lavest)
    return op


def tidligere(L: Laeser, rows: dict, gemt: Mapping | None = None) -> tuple[dict, float | None]:
    """Regel 2 pr. kalenderdag: ({"tidligere": perioder, hvor batteriet fik for lidt strøm, nyeste først, "set", "fri"}, det normale niveau i morgen).
    Hver dag bedømmes én gang, morgenen efter, med de indstillinger, der gælder dér, og svaret gemmes (`gemt`: HUSK. "set" = den sidste bedømte dag,
    "fri" = dage, hvor du selv styrede). Derfor kan en senere ændring ikke lave om på gamle dage, og en hændelse, der ikke er overstået, forsvinder aldrig
    af sig selv. Dagene før den første kørsel regnes bagud (`bagud`): ingen ved, hvad der var sat, eller hvem der styrede.
    Overstået kræver NORMALE_DAGE dage, hvor batteriet blev ladet op til det normale, eller nåede det og aldrig kom ned mod reserven (et stort batteri svinger
    kun lidt). En dag uden målinger, med din egen styring, eller hvor batteriet blev lavt uden grund til at lade, tæller hverken til eller fra. Solen må gerne
    have ladet det: så fik det strøm nok.
    shortcut: en nat, kun regel 1 meldte, og hvor solen fyldte batteriet bagefter, er ikke med – gem selvtjekkets svar, hvis nogen savner den."""
    gemt = {k: L.attr(TJEKSIDEN, k) for k in HUSK} if gemt is None else gemt
    set_, kap, slid, siden = gemt.get("set") or "", tal(L.st("number.wattlas_batteri_kwh"), 0), tal(L.st("number.wattlas_slid"), 0), sammenlign_fra(L, gemt)
    ud, foerste, fri = [dict(x) for x in reversed(gemt.get("tidligere") or [])] if set_ else [], not set_, set(gemt.get("fri") or [])
    nu, dage, gode = L.nu(), {}, {}
    slut = (nu - timedelta(hours=8, minutes=15)).date()  # (først efter selvtjekket kl. 08.15: det ved, om du selv styrede)
    for e, felter in ((SOC, ("max", "min")), (PRIS, ("mean",))):
        for r in sorted(rows.get(e) or [], key=_tid):
            if all(er_tal(r.get(k)) for k in felter):
                dage.setdefault(datetime.fromtimestamp(_tid(r), nu.tzinfo).date(), {SOC: [], PRIS: []})[e].append([float(r[k]) for k in felter])

    def normal() -> float | None:
        # en hændelse, der ikke er overstået, måles mod det normale fra før den: en fejl, der bliver ved, bliver ellers selv det normale. Lige efter en lang
        # hændelse er der for få gode dage, så der gælder dens også
        x, n = aaben(ud), normalt_soc(L, list(gode.values())[-DAGE:])
        return haendelsens_normale(L, x) if x else haendelsens_normale(L, ud[-1]) if n is None and ud and ud[-1]["til"] >= siden else n
    for d in sorted(x for x in dage if x < slut):
        iso, soc, priser = d.isoformat(), dage[d][SOC], [p for p, in dage[d][PRIS]]
        ny, set_ = iso > set_, max(set_, iso)
        start = datetime(d.year, d.month, d.day, tzinfo=nu.tzinfo)
        if egen_styring(rows, start.timestamp(), (start + timedelta(days=1)).timestamp()):
            fri.add(iso)
        if len(soc) < 20 or iso in fri:
            continue
        vaerdt = vaerd(priser, slid)  # (kun en dag, hvor det kunne betale sig at lade, siger noget om det normale)
        hoejest, x = max(v for v, _ in soc), aaben(ud)
        if not ny:
            if vaerdt and iso >= siden and not any(y["fra"] <= iso <= y["til"] for y in ud) and not ((n := normal()) is not None and langt_under(hoejest, n)):
                gode[d] = hoejest
            continue
        normalt = normal()
        lav = normalt is not None and langt_under(hoejest, normalt)
        if lav and manglede(L, min(v for _, v in soc), priser) and not regel_gjaldt(L, start, start + timedelta(days=1)) and not (
                planen_daekkede(L, iso) and not all((y := dage.get(d - timedelta(days=k))) and y[SOC] and langt_under(max(v for v, _ in y[SOC]), normalt) for k in range(1, STIME))):
            if not x:
                x = {"fra": iso, "dage": 0, "hoejest": 0.0, "normalt": normalt, "kwh": kap, "bagud": foerste}
                ud.append(x)
            x |= {"til": iso, "dage": x["dage"] + 1, "hoejest": max(x["hoejest"], hoejest), "sidst": hoejest, "normale": 0}
            continue
        if vaerdt and iso >= siden and not lav:  # (en lav dag bliver aldrig en del af det normale)
            gode[d] = hoejest
        if x:
            x["sidst"] = hoejest
            fik_nok = not langt_under(_ladet_til(soc), normalt) or min(v for _, v in soc) > tal(L.st("number.wattlas_reserve"), 20) + NAER_RESERVE
            if not lav and fik_nok and not regel_gjaldt(L, start, start + timedelta(days=1)):
                x["normale"] += 1
    fra = (nu.date() - timedelta(days=TIDLIGERE_DAGE)).isoformat()
    return {"tidligere": [x for x in reversed(ud) if x["til"] >= fra or x["normale"] < NORMALE_DAGE], "set": set_,
            "fri": sorted(x for x in fri if x >= (nu.date() - timedelta(days=HENT_DAGE + 1)).isoformat())}, normal()


async def eget(hass, dage: int) -> dict:
    """Recorderens tilstande for EGET de seneste `dage` døgn (normalt gemmer den 10)."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.util import dt as dt_util
    return await get_instance(hass).async_add_executor_job(partial(get_significant_states, hass, dt_util.utcnow() - timedelta(days=dage), entity_ids=list(EGET),
                                                                   significant_changes_only=False, no_attributes=True))


async def hent(hass, ekstra=()) -> dict | None:
    """Recorderens timestatistik for SOC (max, mean, min) og købspris de sidste HENT_DAGE døgn, og "eget": hvornår du selv styrede (så langt tilbage recorderen
    gemmer tilstande, normalt 10 døgn). Også til Anlægstjek, med `ekstra` målinger. None = ingen recorder.
    shortcut: er de fire entiteter i EGET holdt ude af recorderen, ses din egen styring ikke – gem perioderne selv, hvis nogen gør det."""
    if "recorder" not in hass.config.components or hass.is_stopping:
        return None
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.util import dt as dt_util
    nu, koer = dt_util.utcnow(), get_instance(hass).async_add_executor_job
    rows = await koer(statistics_during_period, hass, nu - timedelta(days=HENT_DAGE, hours=1), None, {SOC, PRIS, *ekstra}, "hour", None, {"max", "mean", "min"})
    return {**rows, "eget": perioder(await eget(hass, 11), nu.timestamp())}


SENSORER = (Beskrivelse("emhass_ui_selvtjek", "Batteriet får for lidt strøm", None, lambda L: (None, {}, True), (), enhed=None, device_class="problem",
                        domaene="binary_sensor", husk=True, kl=(8, 15, 0), klasse="selvtjek"),)
