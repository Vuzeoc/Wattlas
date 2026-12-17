"""1.1.11: overvågningens regnestykker. Rene funktioner: timetal ind (doegn), afvigelser ud (alle). Ingen Home Assistant, ingen skrivning – en regel kan
ikke gøre andet end at svare. Hver regel giver en Fund, None (regnet efter, intet at se) eller en tekst (kan ikke regnes, og hvorfor).
- pludseligt: det første gyldige tilfælde er nok. Gradvist: flere dage mod det normale, og mod en fast reference fra de første gode dage
- en fejl bliver ikke det nye normale: står hændelsen åben, måles der mod tallet fra før den, og dens dage er aldrig med i det normale bagefter
- intet sammenlignes på tværs af vejr: lys med lys, temperatur med temperatur
Grænserne er prøvet på ét rigtigt anlæg i to måneder med indlagte fejl (PROEVE_PAA_MAALINGER.md) og på simulerede anlæg (tests/test_afvigelser.py)."""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from .const import ADV, DRIFTSFEJL, FEJL_GRUND, OBS

_LOGGER = logging.getLogger(__name__)
SMAA_DAGE = 14          # kendes færre gode dage end det, er en afvigelse fra det normale kun en observation
LYS = .05               # så stor en del af det højeste skal nabostrengen give, før der er lys nok til at sammenligne
MAALT = ("last", "net", "bat", "l1_v", "l2_v", "l3_v")  # de målinger, der holdes øje med, om de står stille
AARSAG_VAEK = ["En afbryder eller sikring, der er slået fra", "Et stik eller kabel, der er gået løst", "En fejl i inverterens indgang", "Sne, der dækker strengen"]
INTET_NYT = "Der er ingen ny måling at bedømme."  # (en åben hændelse må ikke lukke på en gammel måling)
V_MIN, V_MAX = 207, 253  # netspænding pr. fase (230 V ± 10 %)
TIMER_GEMT = 45         # dage, hvor strengenes timetal gemmes. Derefter kun dagens tal


@dataclass
class Fund:
    titel: str
    omraade: str
    hvad: str                        # det, der er målt
    forventet: float | None
    maalt: float
    enhed_maal: str
    grundlag: str
    fra: str                         # ISO-dato: den første dag i afvigelsen
    norm: Any = None                 # det normale, den måles mod, så længe den står åben
    alvor: str = ADV
    enhed: str = ""
    aarsager: list[str] = field(default_factory=list)
    goer: str = ""
    direkte: bool = False            # kan ses direkte: kræver ingen indlæring
    bekraeftet: bool = True


@dataclass
class Ramme:
    """Det, reglerne regner på. `dage`: [(ISO-dato, doegn())], ældste først. `aaben`/`sidste`: det normale fra en åben/tidligere hændelse om det samme.
    `fejl`: dage, der ikke må tælle som normale. `siden`: ISO-dato, brugeren har sagt, at det nye er med vilje (eller udstyret er ændret). `ref`: faste referencer."""
    dage: list[tuple[str, dict]]
    aaben: Callable[[str], Any] = lambda k: None
    sidste: Callable[[str], Any] = lambda k: None
    fejl: Callable[[str], set] = lambda k: set()
    siden: Mapping[str, str] = field(default_factory=dict)
    ref: dict[str, Any] = field(default_factory=dict)
    navne: Mapping[str, str] = field(default_factory=dict)
    ladninger: list[dict] = field(default_factory=list)
    kap_kwh: float = 0.0

    def gode(self, k: str, serie: list[tuple[str, Any]]) -> list[tuple[str, Any]]:
        fejl, siden = self.fejl(k), self.siden.get(k, "")
        return [x for x in serie if x[0] not in fejl and x[0] >= siden]


def dansk(x: float, n: int = 0) -> str:
    return f"{x:,.{n}f}".replace(",", "¤").replace(".", ",").replace("¤", ".")


def _dag(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day}/{d.month}"


# --- fra timetal til et døgn ---
def doegn(H: Mapping[str, Mapping[int, tuple]], start: datetime, slut: datetime) -> dict:
    """Døgnets tal. H: rolle → {timens start (Unix): (gennemsnit, laveste, højeste)}. En time, der mangler, er aldrig 0."""
    timer = range(int(start.timestamp()), int(slut.timestamp()), 3600)
    v = lambda r, t: (H.get(r) or {}).get(t, (None,))[0]  # noqa: E731
    r: dict[str, Any] = {}

    def kwh(rolle: str, fortegn: int = 1, mindst: int = 20) -> float | None:
        x = [w for t in timer if (w := v(rolle, t)) is not None]
        return round(sum(max(0.0, fortegn * w) for w in x) / 1000, 2) if len(x) >= mindst else None
    for k, rolle, f in (("hus", "last", 1), ("sol", "sol", 1), ("koeb", "net", 1), ("salg", "net", -1), ("ud", "bat", 1), ("ind", "bat", -1), ("bil", "bil", 1), ("vp", "vp", 1),
                        ("tab", "tab", 1)):
        if (x := kwh(rolle, f)) is not None:
            r[k] = x
    for k in ("ude", "bat_t", "inv_t"):
        if len(x := [w for t in timer if (w := v(k, t)) is not None]) >= 20:
            r[k] = round(sum(x) / len(x), 1)
    soc = [(H.get("soc") or {}).get(t) for t in timer]
    if x := [s for s in soc if s and s[1] is not None]:
        r["soc"] = [min(s[1] for s in x), max(s[2] for s in x)]
    for f in ("l1_v", "l2_v", "l3_v"):
        if x := [w for t in timer if (w := v(f, t)) is not None and w > 50]:  # (under 50 V er nettet væk: det har sin egen advarsel)
            r[f] = [round(sum(x) / len(x), 1), round(min(x), 1), round(max(x), 1), sum(not V_MIN <= w <= V_MAX for w in x)]
    # husets grundforbrug: den tredjelaveste time uden bil, forbrugere, varmepumpe og salg fra batteriet
    g = sorted(last - (v("bil", t) or 0) - (v("andre", t) or 0) - (v("vp", t) or 0) for t in timer
               if (last := v("last", t)) is not None and min(v("bat", t) or 0, -(v("net", t) or 0)) <= 300)
    if len(g) >= 16:  # (sælger batteriet hele aftenen, er der færre timer at tage af)
        r["grund"] = round(g[2])
    if "tab" in r or "inv_t" in r:
        r["gennem"] = round(sum(abs(v("bat", t) or 0) + max(0, v("sol", t) or 0) for t in timer) / 1000, 1)
    strenge = sorted({k.rsplit("_", 1)[0] for k in H if k[0] == "s" and k[1:2].isdigit()})

    def streng(s: str, t: int) -> list | None:
        w, volt, a = v(s + "_w", t), v(s + "_v", t), v(s + "_a", t)
        w = volt * a if w is None and volt is not None and a is not None else w
        return None if w is None else [round(w), None if volt is None else round(volt, 1)]
    st: dict[str, dict] = {s: {} for s in strenge}
    for t in timer:
        x = {s: y for s in strenge if (y := streng(s, t))}
        if any(y[0] > 10 for y in x.values()):  # (alle strenge i de samme timer: også den, der ikke giver noget)
            for s, y in x.items():
                st[s][str(datetime.fromtimestamp(t, start.tzinfo).hour)] = y
    if any(st.values()):
        r["s"] = {s: {"kwh": round(sum(y[0] for y in x.values()) / 1000, 2), "top": max(y[0] for y in x.values()), "t": x} for s, x in st.items() if x}
    b: dict[str, float] = {}
    for k in sorted({k.split("_")[0] for k in H if k[0] == "b" and k[1:2].isdigit()}):
        w = [abs(x) if (x := v(k + "_w", t)) is not None else abs(volt * a) if (volt := v(k + "_v", t)) is not None and (a := v(k + "_a", t)) is not None
             else i + u if (i := v(k + "_w_ind", t)) is not None and (u := v(k + "_w_ud", t)) is not None else None for t in timer]
        if len(w := [x for x in w if x is not None]) >= 20:
            b[k] = round(sum(w) / 1000, 2)
    if len(b) > 1:
        r["b"] = b
    if x := ture(H.get("soc") or {}, H.get("bat") or {}, timer):
        r["ture"] = x
    if x := stille(H, timer):
        r["stille"] = x
    r |= {"levende": x} if (x := [k for k in MAALT if any((y := (H.get(k) or {}).get(t)) and y[1] != y[2] for t in timer)]) else {}
    return r


def ture(S: Mapping[int, tuple], B: Mapping[int, tuple], timer: range) -> list[list]:
    """Batteriets ture (opladning 1, afladning −1) på mindst 30 procentpoint, der sluttede i døgnet: [retning, procentpoint, kWh]. Begyndelsen må ligge døgnet før."""
    if not timer:
        return []
    ud, tur = [], None
    for t in range(timer[0] - 86400, timer[-1] + 3601, 3600):
        s, w = S.get(t), (B.get(t) or (None,))[0]
        hul = s is None or s[1] is None or w is None
        vej = 0 if hul else 1 if w < -300 else -1 if w > 300 else 0
        if tur and (vej != tur[0] or hul):
            if not hul and abs(tur[3] - tur[1]) >= 30 and timer[0] < t <= timer[-1] + 3600:
                ud.append([tur[0], round(abs(tur[3] - tur[1]), 1), round(tur[2], 2)])
            tur = None
        if vej:
            lav, hoej = s[1], s[2]
            tur = tur or [vej, lav if vej == 1 else hoej, 0.0, 0.0]
            tur[2] += abs(w) / 1000
            tur[3] = hoej if vej == 1 else lav
    return ud


def stille(H: Mapping[str, Mapping[int, tuple]], timer: range) -> dict[str, int]:
    """Det længste antal timer i træk, en måling stod helt stille, mens en af de andre flyttede sig mindst 500 W."""
    ud, W = {}, ("last", "net", "bat", "sol")
    for r in MAALT:
        n = 0
        for t in timer:
            x = (H.get(r) or {}).get(t)
            andre = any((y := (H.get(k) or {}).get(t)) and y[1] is not None and y[2] - y[1] > 500 for k in W if k != r)
            n = n + 1 if x and x[1] is not None and x[1] == x[2] and abs(x[0]) > 5 and andre else 0
            ud[r] = max(ud.get(r, 0), n)
    return {k: n for k, n in ud.items() if n >= 2}


class Ladning:
    """Én opladning af bilen, samlet af laderens melding (wattlas_lader) hvert minut. shortcut: en genstart midt i en ladning begynder en ny."""

    def __init__(self) -> None:
        self.r: list[tuple[datetime, int, float, float | None]] = []
        self.fejl, self.i_fejl = 0, False  # laderens egne fejl midt i ladningen (Wattlas beder selv om 0 A imens, så de ses ikke på ordren)

    def tag(self, d: Mapping, nu: datetime) -> dict | None:
        """En melding. Giver ladningens tal, når den er slut."""
        foer, self.i_fejl = self.i_fejl, d.get("grund") == FEJL_GRUND
        self.fejl += self.i_fejl and not foer and bool(self.r) and self.r[-1][2] > 500
        w = d.get("effekt_w")
        if w is None or not self.r and (w <= 500 or d.get("tilsluttet") is False):
            return None
        if not self.r or nu - self.r[-1][0] >= timedelta(seconds=45):
            self.r.append((nu, int(d.get("ordre_a") or 0), w, d.get("bil_soc")))
        if d.get("tilsluttet") is False or len(self.r) >= 4000 or nu - max((x[0] for x in self.r if x[2] > 500), default=nu) > timedelta(hours=3):
            ud, self.r, self.fejl = self.nu(), [], 0
            return ud
        return None

    def nu(self) -> dict | None:
        """Tallene indtil nu: effekten pr. ordre, et fald ved uændret ordre (før, efter) og uventede stop."""
        if len(self.r) < 10:
            return None
        stykker: list[list] = []
        for x in self.r:  # stykker med den samme ordre
            if not stykker or stykker[-1][-1][1] != x[1]:
                stykker.append([])
            stykker[-1].append(x)
        pr: dict[str, list[float]] = {}
        fald, afbrud = None, self.fejl
        for st in stykker:
            if st[0][1] < 6:
                continue
            lader_ = [(n, x[2]) for n, x in enumerate(st[3:]) if x[2] > 500 and (x[3] is None or x[3] < 80)]  # (de første minutter skruer laderen op; over 80 % skruer bilen selv ned)
            w = [x for _, x in lader_]
            if len(w) >= 10:
                pr.setdefault(str(st[0][1]), []).extend(w)
            for i in range(10, len(w) - 29):
                foer, efter = median(w[i - 10:i]), w[i:i + 30]
                # (en pause imellem: ladningen var slut, og bilen varmer fx kabinen op bagefter)
                if lader_[i + 29][0] - lader_[i - 10][0] == 39 and max(efter) < .75 * foer and max(efter) <= 1.1 * min(efter):
                    fald = [foer, median(efter)]
                    break
            for i in range(5, len(st) - 1):  # 5 minutter med strøm, mindst 2 uden, og så igen mindst halvt så meget (mindre er bilens eget, fx kabinevarme)
                foer = min(x[2] for x in st[i - 5:i])
                if foer > 500 and st[i][2] < 100 and st[i + 1][2] < 100 and any(min(x[2] for x in st[j:j + 5]) > max(500, foer / 2) for j in range(i + 2, len(st) - 4)):
                    afbrud += 1
        return {"fra": self.r[0][0].isoformat(timespec="seconds"), "til": self.r[-1][0].isoformat(timespec="seconds"), "w": {a: round(median(x)) for a, x in pr.items()},
                "fald": fald, "afbrud": afbrud, "soc": self.r[0][3] is not None}


# --- fælles regning ---
def under(R: Ramme, k: str, serie: list[tuple[str, float]], graense: float, n: int, vindue: int = 28, mindst: int = 8) -> tuple[float, list, int] | None | str:
    """De n nyeste af `serie` ligger alle under graense × det normale (medianen af de op til `vindue` gode før dem): (det normale, dem, antal gode før).
    Står hændelsen åben, er én nok, og den lukkes først halvvejs tilbage."""
    if not serie:
        return "Der er ingen målinger endnu."
    if (norm := R.aaben(k)) is not None:
        if serie[-1][0] != R.dage[-1][0]:
            return INTET_NYT
        return (norm, serie[-1:], len(serie)) if serie[-1][1] < (1 + graense) / 2 * norm else None
    nye, foer = serie[-n:], R.gode(k, serie[:-n])[-vindue:]
    if len(nye) < n or len(foer) < mindst and R.sidste(k) is None:
        return f"Mangler sammenligning: {len(foer)} af {mindst} dage."
    norm = median(x for _, x in foer) if len(foer) >= mindst else R.sidste(k)
    return (norm, nye, len(foer)) if all(x < graense * norm for _, x in nye) else None


def linje(x: list[float], y: list[float]) -> tuple[float, float]:
    mx, my = sum(x) / len(x), sum(y) / len(y)
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / (sum((a - mx) ** 2 for a in x) or 1)
    return my - b * mx, b


def over_linje(R: Ramme, k: str, serie: list[tuple[str, tuple[float, float]]], graense: float, mindst_mere: float, n: int, margen: float) -> tuple | None | str:
    """Summen af de n nyeste dages y er mere end graense × det, samme x plejer at give (en ret linje gennem de op til 42 gode dage før), og mindst `mindst_mere`
    pr. dag og mere end dobbelt så meget, som dagene plejer at ligge ved siden af linjen: (linjen, dagene, forventet pr. dag, målt pr. dag, gode dage).
    x længere end `margen` uden for det, der er set før, kan ikke sammenlignes. Er hændelsen åben, strækkes linjen længere:
    ellers kunne en fejl, der blev rettet i koldere vejr, aldrig lukkes."""
    norm, halv = R.aaben(k), 1
    if norm is not None:
        if serie[-1][0] != R.dage[-1][0]:
            return INTET_NYT
        halv, margen = 2, 5 * margen
    nye, foer = serie[-n:], R.gode(k, serie[:-n])[-42:]
    if len(nye) < n or norm is None and len(foer) < SMAA_DAGE:
        return f"Mangler sammenligning: {len(foer)} af {SMAA_DAGE} dage."
    if norm is None:
        x = [v[1] for _, v in foer]
        a, b = linje(x, [v[0] for _, v in foer])
        norm = [a, b, min(x), max(x), (sum((v[0] - a - b * v[1]) ** 2 for _, v in foer) / len(foer)) ** .5]
    if any(not norm[2] - margen <= v[1] <= norm[3] + margen for _, v in nye):
        return "Vejret eller brugen ligger uden for det, anlægget har været ude for før."
    vent, maalt = sum(norm[0] + norm[1] * v[1] for _, v in nye) / n, sum(v[0] for _, v in nye) / n
    return (norm, nye, vent, maalt, len(foer)) if maalt > vent * (1 + (graense - 1) / halv) and maalt - vent > max(mindst_mere, 2 * norm[4]) / halv else None


def mod_aeldste(R: Ramme, k: str, serie: list[tuple[str, tuple[float, float]]], graense: float, mindst_mere: float) -> tuple | None | str:
    """De 7 nyeste dages y mod de 10 ældste gode dage ved den samme udetemperatur (± 2 °C): (den første dag med for meget, forventet pr. dag, målt pr. dag, gode dage). De ældste, fordi noget,
    der vokser lidt hver uge, ellers selv bliver det normale. Det skal være mere end graense ×, mindst `mindst_mere` og mere end tre gange det almindelige udsving."""
    aaben = R.aaben(k) is not None
    if aaben and serie[-1][0] != R.dage[-1][0]:
        return INTET_NYT
    nye, foer, par = serie[-7:], R.gode(k, serie[:-7]), []
    for d, (y, t) in nye:
        ens = [v[0] for _, v in foer if abs(v[1] - t) <= 2][:10]
        if len(ens) == 10:
            par.append((y, m := median(ens), median(abs(v - m) for v in ens), d))
        elif aaben and len(foer) >= 10:  # (rettet i koldere vejr, end Wattlas har set før: en ret linje gennem de gode dage, ellers kunne den ikke lukkes)
            a, b = linje([v[1] for _, v in foer], [v[0] for _, v in foer])
            par.append((y, a + b * t, 0, d))
    if len(par) < 5:
        return f"Mangler sammenligning: kun {len(par)} af de seneste 7 dage har 10 ældre dage med samme udetemperatur."
    maalt, vent, udsving = (sum(x[n] for x in par) / len(par) for n in range(3))
    halv = 2 if aaben else 1
    if maalt <= vent * (1 + (graense - 1) / halv) or maalt - vent <= max(mindst_mere, 3 * 1.4826 * udsving) / halv:
        return None
    return next(d for y, m, _, d in par if y - m >= (maalt - vent) / 2), vent, maalt, len(foer)


def _regn(f: Callable, *a: Any) -> Fund | None | str:
    """Kan én regel ikke tåle en skæv måling, skal de andre stadig regnes – og en åben hændelse må ikke lukke af den grund."""
    try:
        return f(*a)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Wattlas: reglen %s kunne ikke regnes", f.__name__, exc_info=True)
        return "Reglen kunne ikke regnes på målingerne. Se Home Assistants log."


def _alvor(antal: int, alvor: str = ADV) -> str:
    return alvor if antal >= SMAA_DAGE else OBS


# --- solcellernes strenge ---
def _timer(R: Ramme, s: str) -> list[tuple[str, dict]]:
    return [(d, x["t"]) for d, r in R.dage if (x := (r.get("s") or {}).get(s)) and "t" in x]


def _top(R: Ramme, s: str) -> float:
    w = sorted(y[0] for _, t in _timer(R, s) for y in t.values())
    return w[int(.98 * len(w))] if w else 0.0


def i_brug(R: Ramme, s: str) -> bool:
    """Har strengen nogensinde givet noget? En indgang uden solceller er ikke en fejl."""
    top = lambda k: max((r["s"][k]["top"] for _, r in R.dage if k in (r.get("s") or {})), default=0)  # noqa: E731
    return top(s) > max(50, .03 * max((top(k) for k in {k for _, r in R.dage for k in r.get("s") or {}}), default=0))


def _lys(R: Ramme, s: str, naboer: list[str]) -> dict[tuple[str, str], float]:
    """(dag, time) → hvor meget nabostrengene giver af deres højeste (medianen). Uden naboer: strengens egen."""
    ud: dict[tuple[str, str], list[float]] = {}
    for k in naboer or [s]:
        top = _top(R, k) or 1
        for d, t in _timer(R, k):
            for h, y in t.items():
                ud.setdefault((d, h), []).append(y[0] / top)
    return {k: median(x) for k, x in ud.items()}


def streng_vaek(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    k, T = f"{s}_vaek", _timer(R, s)
    if not naboer:
        return "Kræver mindst to strenge."
    if not T or T[-1][0] != R.dage[-1][0]:
        return "Strengen melder ingen tal i dag."
    lys, (dag, nu) = _lys(R, s, naboer), T[-1]
    foer, gl, gulv, normal_v = R.gode(k, T[:-1]), R.aaben(k) or {}, .02 * _top(R, s) + 5, False  # (gl: {"v": normal spænding, "w": normal effekt} – de to må ikke forveksles)
    spaending = [y[1] for d, t in foer for h, y in t.items() if y[0] > 0 and y[1] is not None and lys.get((d, h), 0) > LYS][-200:]
    if any(y[1] is not None for y in nu.values()):
        norm = gl.get("v") or (median(spaending) if len(spaending) >= 5 else (R.sidste(k) or {}).get("v"))
        if norm is None:
            return "Mangler sammenligning: strengens normale spænding kendes ikke endnu."
        sol = [y for h, y in nu.items() if y[1] is not None and lys.get((dag, h), 0) > LYS]
        lav = [y for y in sol if y[1] < .5 * norm]
        if len(lav) >= 2:
            m, uden = median(y[1] for y in lav), all(y[0] <= gulv for y in lav)
            return Fund(f"{navn} leverer ikke strøm" if uden else f"{navn} har under halv spænding", "Solceller", "Spænding", round(norm), round(m), "V",
                        f"I {len(lav)} timer med sol den {_dag(dag)} var spændingen under det halve af det normale, mens de andre strenge gav strøm.", dag, {**gl, "v": norm},
                        DRIFTSFEJL if uden else ADV, navn, AARSAG_VAEK,
                        "Se efter, om strengens afbryder er slået til. Arbejde på solcellernes kabler er for en elektriker: der er høj spænding, så længe solen skinner.", True)
        # spændingen er, som den plejer. Giver den også strøm? (åben: først overstået, når den har givet strøm igen i to timer med lys)
        if sum(y[0] > gulv for y in sol if y not in lav) >= (2 if gl else 1):
            return None
        normal_v = bool(sol) and not lav
    # effekten: giver den intet i de timer, hvor den plejer?
    plejer: dict[str, list] = {}
    for _, t in foer[-14:]:
        for h, y in t.items():
            plejer.setdefault(h, []).append(y[0])
    top = max((x["top"] for d, r in R.dage if (x := (r.get("s") or {}).get(s)) and d not in R.fejl(k)), default=0)
    sol = [(y[0], median(p)) for h, y in nu.items() if lys.get((dag, h), 0) > .15 and len(p := plejer.get(h, [])) >= 5 and (gl or median(p) > .1 * top)]
    if len(sol) < 3:
        return "Ikke lys nok til at sammenligne i dag."
    if giver := sum(w > .02 * top for w, _ in sol):
        return None if giver >= (2 if gl else 1) else INTET_NYT
    plejer_w = gl.get("w") or median(p for _, p in sol)
    return Fund(f"{navn} leverer ikke strøm", "Solceller", "Effekt", round(plejer_w), round(median(w for w, _ in sol)), "W",
                f"I {len(sol)} timer med sol den {_dag(dag)} gav strengen intet, mens de andre strenge gav strøm." + (" Dens spænding er, som den plejer." if normal_v else ""), dag,
                {**gl, "w": plejer_w}, DRIFTSFEJL, navn, AARSAG_VAEK,
                "Se efter, om strengens afbryder er slået til.", True)


def _dagsspaending(R: Ramme, s: str, lys: Mapping) -> list[tuple[str, float]]:
    """Kun timer, hvor strengen selv har lys: i skygge falder spændingen, og det sker mere om vinteren. (0 V, mens strengen giver effekt, er ikke en spænding – den melder streng_vaek)"""
    gulv = .1 * _top(R, s)
    return [(d, m) for d, t in _timer(R, s) if len(x := [y[1] for h, y in t.items() if y[1] is not None and y[0] > gulv and lys.get((d, h), 0) > LYS]) >= 3 and (m := median(x)) > 0]


def streng_spaending(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    """Spændingen er varigt lavere. Varme sænker alle strenge, så nabostrengen må ikke være faldet tilsvarende; uden nabo skal faldet være dobbelt så stort."""
    k, lys = f"{s}_spaending", _lys(R, s, naboer)
    if not (serie := _dagsspaending(R, s, lys)):
        return "Inverteren melder ikke spænding for strengen."
    x = under(R, k, serie, .94 if naboer else .88, 3)
    if not isinstance(x, tuple):
        return x
    norm, nye, antal = x
    m = median(v for _, v in nye)
    for n in naboer:
        andre = dict(_dagsspaending(R, n, _lys(R, n, [s])))
        foer = [v for d, v in andre.items() if d < nye[0][0]][-28:]
        nu = [andre[d] for d, _ in nye if d in andre]
        if foer and nu and m / norm > .95 * median(nu) / median(foer):
            return None
    return Fund(f"{navn} har lavere spænding end normalt", "Solceller", "Spænding", round(norm), round(m), "V",
                f"{len(nye)} soldage i træk, sammenlignet med strengens egne dage før." + (" De andre strenge er ikke faldet tilsvarende." if naboer else ""), nye[0][0], norm,
                _alvor(antal), navn, ["Et eller flere paneler, der er gået ud", "En bypass-diode i et panel", "Varig skygge eller snavs på en del af strengen"],
                "Se panelerne efter for skygge, snavs og skader. Bliver det ved, så få en elektriker til at måle strengen.")


def _ydelser(R: Ramme, s: str, naboer: list[str]) -> list[tuple[str, float, float]]:
    """(dag, strengens kWh delt med naboernes i de samme timer, naboernes lys) for de dage, hvor naboerne fik en halv time ved fuld sol eller mere."""
    andre, top, ud = [dict(_timer(R, n)) for n in naboer], sum(_top(R, n) for n in naboer), []
    for d, t in _timer(R, s):
        x = [(y[0], sum(a[d][h][0] for a in andre)) for h, y in t.items() if y[0] > 0 and all(h in a.get(d, {}) for a in andre)]  # (0 W: streng_vaek melder det)
        if (o := sum(b for _, b in x)) > top / 2:
            ud.append((d, sum(a for a, _ in x) / o, o))
    return ud


def _lysfoelsom(R: Ramme, s: str, gode: list[tuple[str, float, float]]) -> float | None:
    """Så meget ændrer forholdet til naboerne sig mellem klare og grå dage (det højeste, der er set). Er det ens, vender strengene ens, og så kan vejret og årstiden ikke
    forklare en forskel. None = der er endnu ikke set både klare og grå dage."""
    x, n = sorted(gode, key=lambda y: -y[2]), len(gode) // 3
    if n >= 4 and (klar := median(y[2] for y in x[:n])) >= 2 * median(y[2] for y in x[-n:]) and klar > 0:
        R.ref[f"{s}_lys"] = max(R.ref.get(f"{s}_lys", 0), round(abs(median(y[1] for y in x[:n]) / median(y[1] for y in x[-n:]) - 1), 3))
    return R.ref.get(f"{s}_lys")


def streng_ydelse(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    """Strengen giver mindre i forhold til naboerne, fem soldage i træk: dagens kWh delt med naboernes i de samme timer. Strenge, der vender forskelligt, svinger mere
    indbyrdes, og solens vej ændrer forholdet hen over året: derfor skal forskellen være klart større end udsvinget og også ses mod de allersidste dage før."""
    if not naboer:
        return "Kræver mindst to strenge."
    k, dage = f"{s}_ydelse", _ydelser(R, s, naboer)
    serie = [(d, v) for d, v, _ in dage]
    lys = _lysfoelsom(R, s, R.gode(k, dage[:-5]))
    if len(serie) < 5:
        return "Ikke lys nok til at sammenligne endnu."
    nye, aaben = serie[-5:], R.aaben(k)
    nu = median(v for _, v in nye)
    if aaben is not None:
        if serie[-1][0] != R.dage[-1][0]:
            return INTET_NYT
        norm, graense = aaben, .9 * aaben
    else:
        foer = [v for _, v in R.gode(k, serie[:-5])[-28:]]
        if len(foer) < SMAA_DAGE:
            return f"Mangler sammenligning: {len(foer)} af {SMAA_DAGE} soldage."
        norm = median(foer)
        graense = min(.8 * norm, norm - 3 * 1.4826 * median(abs(v - norm) for v in foer), .8 * median(foer[-10:]))
        if any(v >= graense for _, v in nye):
            return None
    if nu >= graense:
        return None
    sikker = lys is not None and lys <= .15
    return Fund(f"{navn} giver mindre end normalt", "Solceller", "Ydelse i forhold til de andre strenge", 100, round(100 * nu / norm), "%",
                "De seneste 5 dage med sol, sammenlignet med de op til 28 soldage før." + ("" if sikker else " Strengene vender forskelligt, så det kan også være vejret eller årstiden."),
                nye[0][0], norm, ADV if sikker else OBS, navn,
                ["Snavs, sne eller ny skygge på strengen", "Paneler, der er gået ud", "Et dårligt stik"], "Se panelerne efter for skygge, snavs og skader.")


def streng_slid(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    """Det langsomme, i spændingen og i ydelsen. Er hændelsen åben, skal begge være i orden igen."""
    if not naboer:
        return "Kræver mindst to strenge."
    k = f"{s}_slid"
    svar = {k: _slid_spaending(R, s, naboer, navn), f"{k}_w": _slid_ydelse(R, s, naboer, navn)}
    if f := next((x for x in svar.values() if isinstance(x, Fund)), None):
        return f
    if R.aaben(k) is not None:  # (den uden en reference har aldrig kunnet regnes og kan ikke holde den åben)
        return next((x for r, x in svar.items() if x is not None and r in R.ref), None)
    return None if None in svar.values() else svar[k]


def _slid_ydelse(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    """Strengens ydelse i forhold til naboernes mod den faste reference fra de første 30 gode dage. Kun når strengene vender ens: ellers flytter årstiden forholdet."""
    k, ref = f"{s}_slid", f"{s}_slid_w"
    dage = _ydelser(R, s, naboer)
    gode = R.gode(k, dage)
    if (lys := _lysfoelsom(R, s, gode)) is None or lys > .05:
        return "Strengene vender forskelligt." if lys else "Der er endnu ikke set både klare og grå dage."
    if ref not in R.ref:
        if len(gode) < 30:
            return f"Mangler sammenligning: {len(gode)} af 30 dage."
        R.ref[ref] = median(v for _, v, _ in gode[:30])
    if len(dage) < 14:
        return "Ikke lys nok til at sammenligne endnu."
    if R.aaben(k) is not None and dage[-1][0] != R.dage[-1][0]:
        return INTET_NYT
    nye, nu = dage[-14:], median(v for _, v, _ in dage[-14:])
    if nu > (.93 if R.aaben(k) is not None else .9) * R.ref[ref]:
        return None
    return Fund(f"{navn} giver lidt efter lidt mindre", "Solceller", "Ydelse i forhold til de andre strenge", 100, round(100 * nu / R.ref[ref]), "%",
                "De seneste 14 dage med sol, sammenlignet med de første 30 gode dage, Wattlas målte.", next(d for d, v, _ in nye if v <= (nu + R.ref[ref]) / 2), R.ref[ref],
                ADV if nu <= .8 * R.ref[ref] and R.aaben(f"{s}_ydelse") is None else OBS, navn,  # (er det sket på én gang, har streng_ydelse allerede sagt det)
                ["Snavs på panelerne", "Ny skygge, fx et træ", "Slid på panelerne"], "Se panelerne efter for skygge, snavs og skader.")


def _slid_spaending(R: Ramme, s: str, naboer: list[str], navn: str) -> Fund | None | str:
    """Det langsomme: strengens spænding i forhold til naboens mod den faste reference fra de første 30 dage (temperaturen går ud, når to strenge deles)."""
    k = f"{s}_slid"
    lys = _lys(R, s, naboer)
    andre = [dict(_dagsspaending(R, n, lys)) for n in naboer]
    serie = [(d, v / median(a[d] for a in andre if d in a)) for d, v in _dagsspaending(R, s, lys) if any(d in a for a in andre)]
    gode = R.gode(k, serie)
    if k not in R.ref:
        if len(gode) < 30:
            return f"Mangler sammenligning: {len(gode)} af 30 dage."
        R.ref[k] = median(v for _, v in gode[:30])
    if len(serie) < 14:
        return "Ikke lys nok til at sammenligne endnu."
    if R.aaben(k) is not None and serie[-1][0] != R.dage[-1][0]:
        return INTET_NYT
    nu = median(v for _, v in serie[-14:])
    if nu > (.96 if R.aaben(k) is not None else .94) * R.ref[k]:
        return None
    return Fund(f"{navn} er faldet i forhold til de andre", "Solceller", "Spænding i forhold til de andre strenge", 100, round(100 * nu / R.ref[k]), "%",
                "De seneste 14 dage med sol, sammenlignet med de første 30 gode dage, Wattlas målte.",
                next(d for d, v in serie[-14:] if v <= (nu + R.ref[k]) / 2), R.ref[k], OBS, navn,
                ["Langsomt slid på panelerne", "Paneler, der er gået ud"], "Hold øje med den. Falder den mere, så få strengen målt.")


# --- batteri ---
def _kapacitet(R: Ramme) -> list[tuple[str, int, float]]:
    """(dag, retning, kWh pr. 100 %) pr. tur."""
    return [(d, vej, 100 * kwh / pct) for d, r in R.dage for vej, pct, kwh in r.get("ture") or []]


def kapacitet(R: Ramme) -> Fund | None | str:
    """Pludseligt: den første tur på mindst 30 procentpoint under 65 % er nok. Næste tur bekræfter eller lukker den."""
    k, T = "batteri_kapacitet", _kapacitet(R)
    if not T:
        return "Batteriet har ikke haft en op- eller afladning på mindst 30 procentpoint endnu."
    norm = R.aaben(k)
    if norm is None:
        gode = R.gode(k, [(d, (vej, x)) for d, vej, x in T if d < T[-1][0]] + [(d, (vej, x)) for d, vej, x in T[:-1] if d == T[-1][0]])[-40:]
        norm = {str(v): median(x) if len(x := [y for _, (z, y) in gode if z == v][-20:]) >= 4 else None for v in (1, -1)}
        norm = {v: x for v, x in norm.items() if x} or R.sidste(k)
        if not norm:
            return "Mangler sammenligning: batteriets normale ture kendes ikke endnu."
    del_ = [(d, x / norm[str(v)]) for d, v, x in T if str(v) in norm]
    if not del_ or del_[-1][0] != R.dage[-1][0] and R.aaben(k) is None:
        return None if del_ else "Mangler sammenligning: batteriets normale ture kendes ikke endnu."
    if R.aaben(k) is not None and del_[-1][0] != R.dage[-1][0]:  # (kl. 00.07 er gårsdagens tur ikke med endnu: en ældre god tur må ikke lukke den)
        return INTET_NYT
    nye = del_[-3:]
    sidst, m3 = nye[-1][1], median(x for _, x in nye)
    if R.aaben(k) is not None:
        if sidst > .85:
            return None
        lave = [x for x in del_ if x[1] <= .85]
    elif sidst < .65:
        lave = nye[-1:]
        if len(nye) > 1 and nye[-2][1] < .65:
            lave = nye[-2:]
    elif len(nye) == 3 and m3 < .75 and sidst <= .85:  # (er den seneste god, er den tilbage)
        lave = nye
    else:
        return None
    kap = max(norm.values())
    to = len([x for x in del_[-3:] if x[1] < .75]) >= 2
    return Fund("Batteriet rummer mindre end normalt" if to else "Batteriets kapacitet skal undersøges", "Batteri", "Kapacitet", round(kap, 1), round(kap * lave[-1][1], 1), "kWh",
                f"Regnet ud fra batteriets effekt og niveau ved den seneste op- eller afladning ({_dag(lave[-1][0])}), sammenlignet med de seneste ture før."
                + ("" if to else " Det er kun set én gang. Den næste store op- eller afladning viser, om det bliver ved."), lave[0][0], norm, ADV, "Batteri",
                ["Et af flere batterier er faldet ud", "Batteriets måling af niveauet er sprunget", "Batteriet er slidt"],
                "Har du flere batterier, så se efter, om de alle er tændt og forbundet.", True, to)


def kapacitet_langsom(R: Ramme) -> Fund | None | str:
    k = "batteri_slid"
    gode = R.gode("batteri_kapacitet", [(d, (str(vej), x)) for d, vej, x in _kapacitet(R) if d >= R.siden.get(k, "")])  # (dage med dens egen hændelse skal med: ellers lukker den sig selv)
    if k not in R.ref:  # op og ned hver for sig: tabet gør, at de aldrig giver det samme tal
        pr = {v: [x for _, (w, x) in gode if w == v][:10] for v in ("1", "-1")}
        if not all(len(x) == 10 for x in pr.values()) and len(gode) < 30:
            return f"Mangler sammenligning: {len(gode)} af 30 ture på mindst 30 procentpoint."
        R.ref[k] = {v: median(x) for v, x in pr.items() if len(x) == 10} | {"fra": ""}
    nye = [(d, x / R.ref[k][v]) for d, (v, x) in gode if v in R.ref[k] and d >= R.ref[k]["fra"]][-10:]
    if len(nye) >= 5 and min(x for _, x in nye[-5:]) > 1.15:  # et større batteri: referencen løftes én gang med det samme forhold, og kun turene fra da af tæller
        gange = median(x for _, x in nye[-5:])  # (ikke lært om: de næste ture kan allerede være fra et batteri, der er faldet ud igen)
        R.ref[k] = {v: x * gange for v, x in R.ref[k].items() if v != "fra"} | {"fra": nye[-5][0]}
        return None
    if len(nye) < 10:
        return "Mangler sammenligning: 10 ture på mindst 30 procentpoint."
    m, fuld = median(x for _, x in nye), max(x for v, x in R.ref[k].items() if v != "fra")
    if m > (.95 if R.aaben(k) is not None else .92):
        return None
    meget = m < .85
    return Fund("Batteriets kapacitet er faldet", "Batteri", "Kapacitet", round(fuld, 1), round(m * fuld, 1), "kWh",
                "Midt i de 10 seneste ture på mindst 30 procentpoint, sammenlignet med de første, Wattlas målte. Kulde kan også give et lille fald.", next(d for d, x in nye if x <= (1 + m) / 2), fuld,
                ADV if meget else OBS, "Batteri", (["Ét af flere batterier er faldet ud"] if meget else []) + ["Almindeligt slid", "Koldt batteri"],
                "Har du flere batterier, så se efter, om de alle er tændt. Ellers hold øje med den, og sammenlign med batteriets garanti.")


def batterier(R: Ramme, b: str, navn: str) -> Fund | None | str:
    """Ét af flere batterier arbejder mindre end det plejer i forhold til de andre."""
    serie = [(d, x[b] / sum(x.values())) for d, r in R.dage if b in (x := r.get("b") or {}) and sum(x.values()) > max(2, .3 * R.kap_kwh)]
    if not serie:
        return "Ingen dag, hvor batterierne har arbejdet nok til at sammenligne."
    k = f"{b}_andel"
    norm = R.aaben(k)
    foer = [v for _, v in R.gode(k, serie[:-1])[-28:]]
    if norm is None and len(foer) >= 5 and serie[-1][1] < .05 * median(foer) and serie[-1][0] == R.dage[-1][0]:  # (slet ikke med: én dag er nok)
        x: Any = (median(foer), serie[-1:], SMAA_DAGE)
    else:
        x = under(R, k, serie, .6, 3)
    if not isinstance(x, tuple):
        return x
    norm, nye, antal = x
    m = median(v for _, v in nye)
    return Fund(f"{navn} arbejder ikke med" if m < .05 * norm else f"{navn} arbejder mindre end normalt", "Batteri", "Andel af arbejdet", round(100 * norm), round(100 * m), "%",
                f"{len(nye)} {'dag' if len(nye) == 1 else 'dage'}, sammenlignet med batteriets egen andel før.", nye[0][0], norm, _alvor(antal), navn,
                ["Batteriet er slukket eller har tabt forbindelsen", "Batteriet er koldere eller har et andet niveau end de andre"], "Se efter, om batteriet er tændt og uden fejl på displayet.",
                m < .05 * norm)


def niveau_stille(R: Ramme) -> Fund | None | str:
    """Batteriets niveau står stille, mens der går energi ind eller ud."""
    dag, r = R.dage[-1]
    if "soc" not in r or "ind" not in r or R.kap_kwh <= 0:
        return "Kræver batteriets niveau, effekt og størrelse."
    flyttet = max(r["ind"], r["ud"])
    if r["soc"][1] - r["soc"][0] >= 1:
        return None
    if flyttet < .25 * R.kap_kwh:
        return "Batteriet arbejdede for lidt til, at det kunne ses."
    return Fund("Batteriets niveau står stille", "Målinger", "Ændring i niveau", round(100 * min(1, flyttet / R.kap_kwh)), round(r["soc"][1] - r["soc"][0], 1), "procentpoint",
                f"Den {_dag(dag)} gik der {dansk(flyttet, 1)} kWh ind eller ud af batteriet, men niveauet ændrede sig ikke.", dag, None, ADV, "Batteri",
                ["Forbindelsen mellem batteri og inverter", "Integrationen i Home Assistant viser et gammelt tal"], "Genindlæs inverterens integration, og se efter fejl på batteriets display.", True)


# --- elnet og målinger ---
def faser(R: Ramme) -> Fund | None | str:
    dag, r = R.dage[-1]
    x = {f: r[f] for f in ("l1_v", "l2_v", "l3_v") if f in r}
    if not x:
        return "Inverteren melder ikke spænding pr. fase."
    if not (ude := {f: y for f, y in x.items() if y[3] >= 2}):
        return None
    f, y = max(ude.items(), key=lambda z: z[1][3])
    v = y[1] if 230 - y[1] > y[2] - 230 else y[2]
    navne = " og ".join(f"fase {k[1]}" for k in ude)
    return Fund(f"Netspændingen er uden for det tilladte på {navne}", "Elnet", "Timens gennemsnit", 230, round(v), "V",
                f"{y[3]} timer den {_dag(dag)} lå uden for {V_MIN}–{V_MAX} V.", dag, None, ADV, navne.capitalize(),
                ["En løs forbindelse i tavlen eller i stikledningen", "Elnettet i området", "Stor belastning eller meget solstrøm på én fase"],
                "Bliver det ved, så kontakt en elektriker eller dit netselskab. En løs nulleder kan være farlig.", True)


def fase_skaev(R: Ramme, f: str) -> Fund | None | str:
    """Fasens afstand til de to andre har flyttet sig."""
    k = f"fase{f[1]}_skaev"
    faser = ("l1_v", "l2_v", "l3_v")
    alle = {g: [(d, r[g][0] - sum(r[h][0] for h in faser if h != g) / 2) for d, r in R.dage if all(h in r for h in faser)] for g in faser}
    serie = alle[f]
    if not serie:
        return "Kræver spænding på tre faser."
    foer_ = {g: [v for _, v in R.gode(k, x[:-3])[-28:]] for g, x in alle.items()}
    norm, foer = R.aaben(k), foer_[f]
    if norm is None and len(foer) < SMAA_DAGE:
        return f"Mangler sammenligning: {len(foer)} af {SMAA_DAGE} dage."
    norm = median(foer) if norm is None else norm
    if R.aaben(k) is not None and serie[-1][0] != R.dage[-1][0]:
        return INTET_NYT
    nye = serie[-3:]
    if len(nye) < 3 or any(abs(v - norm) < (3 if R.aaben(k) is not None else 6) for _, v in nye):
        return None
    if R.aaben(k) is None:  # (flytter én fase sig, ændrer de to andres afstand sig halvt så meget: kun den, der har flyttet sig mest, meldes)
        flyt = {g: abs(median(v for _, v in x[-3:]) - median(foer_[g])) for g, x in alle.items()}
        if flyt[f] < max(flyt.values()):
            return None
    return Fund(f"Spændingen på fase {f[1]} har flyttet sig i forhold til de andre", "Elnet", "Forskel til de to andre faser", round(norm, 1), round(median(v for _, v in nye), 1), "V",
                "3 dage i træk, sammenlignet med de seneste uger.", nye[0][0], norm, OBS, f"Fase {f[1]}", ["Et stort forbrug er flyttet til en anden fase", "En løs forbindelse"],
                "Har du ikke selv ændret noget, så hold øje med den.")


def frosset(R: Ramme, rolle: str, navn: str) -> Fund | None | str:
    dag, r = R.dage[-1]
    n, foer = (r.get("stille") or {}).get(rolle, 0), [(x.get("stille") or {}).get(rolle, 0) for d, x in R.gode(f"{rolle}_frosset", R.dage[:-1])]
    if n < (4 if len(foer) >= SMAA_DAGE else 12) or n <= 2 * max(foer, default=0):  # (på en stille dag flytter intet sig: så kan ingen se, om den er levende)
        return None if rolle in r.get("levende", ()) else "Målingen ændrede sig ikke nok til, at det kunne ses."
    return Fund(f"{navn} står stille", "Målinger", "Timer uden ændring", None, n, "timer", f"Den {_dag(dag)} viste målingen præcis det samme i {n} timer, mens de andre målinger ændrede sig.", dag, None,
                ADV, navn, ["Integrationen i Home Assistant viser et gammelt tal", "Forbindelsen til inverteren"], "Genindlæs inverterens integration.", True)


# --- forbrug ---
def varmepumpe(R: Ramme) -> Fund | None | str:
    if not any("vp" in r for _, r in R.dage):
        return "Vælg varmepumpens elmåler under Konfigurer → Overvågning."
    serie = [(d, (r["vp"], r["ude"])) for d, r in R.dage if "vp" in r and "ude" in r and not r.get("ferie")]
    if not serie:
        return "Kræver en udetemperatur."
    if not isinstance(x := mod_aeldste(R, "varmepumpe", serie, 1.25, 2), tuple):
        return x
    fra, vent, maalt, antal = x
    return Fund("Varmepumpen bruger mere end normalt", "Varmepumpe", "Forbrug pr. dag", round(vent, 1), round(maalt, 1), "kWh",
                "De seneste 7 dage i gennemsnit, sammenlignet med de ældste dage med samme udetemperatur, Wattlas har målt.", fra, vent, _alvor(antal), "Varmepumpe",
                ["Højere rumtemperatur eller mere varmt vand", "Elpatronen hjælper til", "Filter, luftstrøm eller is på udedelen"],
                "Se efter, om noget er stillet om, og om udedelen og filtrene er rene.")


def grundforbrug(R: Ramme) -> Fund | None | str:
    serie = [(d, (r["grund"], r["ude"])) for d, r in R.dage if "grund" in r and "ude" in r and not r.get("ferie")]
    if not serie:
        return "Kræver en udetemperatur: de fleste huse bruger mere, når det er koldt."
    if not isinstance(x := mod_aeldste(R, "grundforbrug", serie, 1.25, 150), tuple):
        return x
    fra, vent, maalt, antal = x
    return Fund("Husets grundforbrug er steget", "Husets forbrug", "Forbrug i de roligste timer", round(vent), round(maalt), "W",
                "De seneste 7 dage i gennemsnit, uden elbil, fleksible forbrugere og salg, sammenlignet med de ældste dage med samme udetemperatur, Wattlas har målt.", fra, vent, _alvor(antal), "Huset",
                ["Et apparat, der står tændt", "En pumpe, et køleskab eller en varmekilde, der kører hele tiden"],
                f"{dansk((maalt - vent) * 24 * .365)} kWh om året, hvis det bliver ved. Sluk apparater ét ad gangen, og se på husets forbrug.")


def inverter_tab(R: Ramme) -> Fund | None | str:
    serie = [(d, (r["tab"], r["gennem"])) for d, r in R.dage if "tab" in r]
    if not serie:
        return "Inverteren melder ikke sit tab."
    if not isinstance(x := over_linje(R, "inverter_tab", serie, 1.15, .3, 3, 15), tuple):
        return x
    norm, nye, vent, maalt, antal = x
    return Fund("Inverteren taber mere strøm end normalt", "Inverter", "Tab pr. dag", round(vent, 1), round(maalt, 1), "kWh",
                f"De seneste 3 dage, sammenlignet med {antal} dage, hvor den flyttede lige så meget strøm.", nye[0][0], norm, _alvor(antal if antal >= 30 else 0), "Inverter",
                ["Varme omgivelser eller støv i køleribberne", "En anden driftsform end før"], "Se efter, om der er luft omkring inverteren.")


def inverter_varme(R: Ramme) -> Fund | None | str:
    """Temperaturen over rummets (batteriets, når den kendes) ved samme arbejde. 8 grader mere end ventet."""
    rum = any("bat_t" in r for _, r in R.dage)
    serie = [(d, (100 + r["inv_t"] - (r["bat_t"] if rum else 0), r["gennem"])) for d, r in R.dage if "inv_t" in r and "gennem" in r and (not rum or "bat_t" in r)]
    if not serie:
        return "Kræver inverterens temperatur."
    if not isinstance(x := over_linje(R, "inverter_varme", serie, 1.0, 8, 3, 15), tuple):
        return x
    norm, nye, vent, maalt, antal = x
    if rum and R.aaben("inverter_varme") is None:  # (er det batteriet, der er blevet koldere, er inverteren ikke blevet varmere)
        t, foer = dict(R.dage), [(d, r["inv_t"]) for d, r in R.dage if "inv_t" in r and d < nye[0][0]]
        if not foer or median(t[d]["inv_t"] for d, _ in nye) - median(v for _, v in R.gode("inverter_varme", foer)[-28:] or foer[-28:]) < 4:
            return None
    grund = 100 if not rum else 100 - dict(R.dage)[nye[-1][0]]["bat_t"]
    return Fund("Inverteren er varmere end normalt", "Inverter", "Gennemsnit over døgnet", round(vent - grund), round(maalt - grund), "°C",
                f"De seneste 3 dage, sammenlignet med {antal} dage, hvor den flyttede lige så meget strøm" + (" (målt over batteriets temperatur)." if rum else "."), nye[0][0], norm, OBS,
                "Inverter", ["Varme omgivelser", "Støv i køleribberne eller en blæser, der ikke kører"], "Se efter, om der er luft omkring inverteren, og om blæseren kører.")


# --- sol og plan mod virkelighed (kun observationer: prognosen og planen kan også tage fejl) ---
def sol_samlet(R: Ramme) -> Fund | None | str:
    D = [(d, r) for d, r in R.dage if "sol" in r and r.get("prog_sol", 0) > 2]
    k = "sol_samlet"
    if len(D) < 21:
        return f"Mangler sammenligning: {len(D)} af 21 dage med solprognose."
    if R.aaben(k) is not None and D[-1][0] != R.dage[-1][0]:
        return INTET_NYT
    del_ = lambda x: sum(r["sol"] for _, r in x) / sum(r["prog_sol"] for _, r in x)  # noqa: E731
    nye, foer = D[-7:], R.gode(k, D[:-7])[-28:]
    norm = R.aaben(k) or (del_(foer) if len(foer) >= 14 else None)
    if not norm or (nu := del_(nye)) > (.8 if R.aaben(k) is not None else .7) * norm:
        return None if norm else "Mangler sammenligning: 14 dage med solprognose."
    return Fund("Solcellerne giver mindre, end prognosen plejer at ramme", "Solceller", "Målt i forhold til prognosen", round(100 * norm), round(100 * nu), "%",
                "De seneste 7 dage med sol, sammenlignet med prognosens træfsikkerhed de 28 dage før.", nye[0][0], norm, OBS, "Solceller",
                ["Skyer, prognosen ikke så", "Sne eller snavs på panelerne", "Salget var begrænset, så solcellerne blev skruet ned"], "Se panelerne efter, hvis vejret har været godt.")


def plan_fulgt(R: Ramme) -> Fund | None | str:
    """Batteriet flytter meget mindre, end planen lagde op til."""
    k = "plan_fulgt"
    serie = [(d, (r["ind"] + r["ud"]) / r["prog_bat"]) for d, r in R.dage if "ind" in r and r.get("prog_bat", 0) > max(2, .3 * R.kap_kwh) and not r.get("eget")]
    x = under(R, k, serie, .6, 3, mindst=SMAA_DAGE)
    if not isinstance(x, tuple):
        return x
    norm, nye, _ = x
    return Fund("Batteriet følger planen dårligere end før", "Styring", "Batteriets arbejde i forhold til planen", round(100 * norm), round(100 * median(v for _, v in nye)), "%",
                "3 dage i træk, sammenlignet med de seneste uger.", nye[0][0], norm, OBS, "Batteri", ["Planen er lavet om i løbet af dagen", "En grænse, der er sat ned", "Forkerte prognoser"],
                "Se Plan mod virkelighed under Solprognose.")


# --- elbilens ladning ---
def _bil_forhold(x: dict, norm: Mapping[str, float]) -> float | None:
    """Ladningens effekt i forhold til det normale ved de samme ordrer: {ordre i ampere: effekt}."""
    y = [w / norm[a] for a, w in x["w"].items() if a in norm]
    return median(y) if y else None


def bil_langsom(R: Ramme) -> Fund | None | str:
    k, L = "bil_effekt", [x for x in R.ladninger if x.get("w")]
    if not L:
        return "Kræver, at Wattlas styrer laderen, og mindst én ladning på 10 minutter med samme strøm."
    sidst, dag = L[-1], lambda x: x["fra"][:10]
    if f := sidst.get("fald"):
        return Fund("Bilens ladning faldt undervejs", "Elbil og lader", "Ladeeffekt", round(f[0] / 1000, 1), round(f[1] / 1000, 1), "kW",
                    f"Den {_dag(sidst['fra'])}: laderen havde den samme ordre hele tiden, og ingen af Wattlas' grænser holdt den nede."
                    + ("" if sidst.get("soc") else " Wattlas kender ikke bilens batteriniveau, så bilen kan have været næsten fuld."), dag(sidst), R.aaben(k), ADV if sidst.get("soc") else OBS,
                    "Elbil-lader", ["En fase er faldet ud (sikring, lader eller bil)", "Bilen har selv sat effekten ned, fx på grund af varme eller kulde"],
                    "Se laderens faser efter, og prøv en ladning til.", True)
    if (norm := R.aaben(k)) is None:
        foer: dict[str, list[float]] = {}
        for _, x in R.gode(k, [(dag(x), x) for x in L[:-2]])[-20:]:
            for a, w in x["w"].items():
                foer.setdefault(a, []).append(w)
        norm = {a: median(w) for a, w in foer.items() if len(w) >= 3} or R.sidste(k)
        if not norm:  # (en åben hændelse om et fald er overstået, når en færdig ladning ikke viser det, også når det normale ikke kendes)
            return None if R.dage[-1][0] in R.fejl(k) else f"Mangler sammenligning: {max(0, len(L) - 2)} af 3 ladninger med samme strøm."
    nye = [(x, d) for x in L[-(1 if R.aaben(k) is not None else 2):] if (d := _bil_forhold(x, norm)) is not None]
    if not nye:
        return "Den seneste ladning havde en anden strøm end de før."
    if any(d > (.85 if R.aaben(k) is not None else .75) for _, d in nye) or R.aaben(k) is None and len(nye) < 2:
        return None
    x, d = nye[-1]
    a = max((a for a in x["w"] if a in norm), key=int)
    return Fund("Bilen lader langsommere end normalt", "Elbil og lader", f"Effekt, når Wattlas giver lov til {a} A", round(norm[a] / 1000, 1), round(x["w"][a] / 1000, 1), "kW",
                "2 ladninger i træk, sammenlignet med ladningerne før ved den samme strøm. Wattlas' egne grænser er regnet fra.", dag(nye[0][0]), norm, ADV, "Elbil-lader",
                ["En fase er faldet ud (sikring, lader eller bil)", "En grænse i bilen eller laderen er sat ned", "En anden bil"], "Se efter i bilen og i laderens app, om effekten er sat ned.")


def bil_afbrudt(R: Ramme) -> Fund | None | str:
    if not R.ladninger:
        return "Kræver, at Wattlas styrer laderen, og mindst én ladning."
    n = [x.get("afbrud", 0) for x in R.ladninger[-2:]]
    if not (n[-1] >= 3 or len(n) == 2 and min(n) >= 2):  # (én pause er bilens egen)
        return None
    sidst = R.ladninger[-1]
    return Fund("Laderen afbryder ladningen", "Elbil og lader", "Uventede stop", 0, n[-1], "gange", "Ladningen stoppede og begyndte igen, uden at Wattlas havde bedt om det, mens bilen manglede strøm.",
                (R.ladninger[-2] if n[-1] < 3 else sidst)["fra"][:10], None, ADV if n[-1] >= 3 else OBS, "Elbil-lader",  # (en bil kan selv holde en kort pause)
                ["Bilen holder selv pause", "Laderens egen sikring eller fejlstrømsafbryder", "Varme i laderen eller stikket", "Dårlig forbindelse til laderen"], "Se laderens app efter for fejl, og mærk efter, om stikket er varmt.", True)


def alle(R: Ramme, roller: set[str], kun_direkte: bool = False) -> dict[str, Fund | None | str]:
    """Alle regler, der passer til anlæggets målinger: nøgle → svar. `kun_direkte`: dagen i dag, hver time."""
    if not R.dage:
        return {}
    ud: dict[str, Fund | None | str] = {}
    navn = lambda k: R.navne.get(k, k)  # noqa: E731
    strenge = sorted({r.rsplit("_", 1)[0] for r in roller if r[0] == "s" and r[1:2].isdigit()})
    brugt = [s for s in strenge if i_brug(R, s)]
    for s in brugt:
        paa = lambda x: x.partition("x")[2]  # noqa: E731  (enheden: s1 og s2 er på hovedinverteren, s1x12ab34 på en anden)
        naboer = [x for x in brugt if x != s and paa(x) == paa(s)] or [x for x in brugt if x != s]
        ud[f"{s}_vaek"] = _regn(streng_vaek, R, s, naboer, navn(s))
        if not kun_direkte:
            ud |= {f"{s}_{k}": _regn(f, R, s, naboer, navn(s)) for k, f in (("spaending", streng_spaending), ("ydelse", streng_ydelse), ("slid", streng_slid))}
    ud["faser"] = _regn(faser, R)
    if "soc" in roller:
        ud["batteri_kapacitet"] = _regn(kapacitet, R)
    if "lader" in roller:  # (en lader, Wattlas styrer)
        ud |= {"bil_effekt": _regn(bil_langsom, R), "bil_afbrudt": _regn(bil_afbrudt, R)}
    if kun_direkte:
        return ud
    ud |= {k: _regn(f, R) for k, f in (("batteri_slid", kapacitet_langsom), ("niveau_stille", niveau_stille), ("varmepumpe", varmepumpe), ("grundforbrug", grundforbrug),
                                       ("inverter_tab", inverter_tab), ("inverter_varme", inverter_varme), ("sol_samlet", sol_samlet), ("plan_fulgt", plan_fulgt))}
    ud |= {f"{b}_andel": _regn(batterier, R, b, navn(b)) for b in sorted({b for _, r in R.dage for b in r.get("b") or {}})}
    ud |= {f"fase{f[1]}_skaev": _regn(fase_skaev, R, f) for f in MAALT[3:] if f in roller}
    ud |= {f"{r}_frosset": _regn(frosset, R, r, navn(r)) for r in MAALT if r in roller}
    return ud


def beskaer(dage: dict[str, dict], i_dag: date) -> dict[str, dict]:
    """Højst 400 dage, og strengenes timetal kun i TIMER_GEMT."""
    fra, timer = (i_dag - timedelta(days=400)).isoformat(), (i_dag - timedelta(days=TIMER_GEMT)).isoformat()
    for d, r in dage.items():
        if d < timer:
            for x in (r.get("s") or {}).values():
                x.pop("t", None)
    return {d: r for d, r in sorted(dage.items()) if d >= fra}
