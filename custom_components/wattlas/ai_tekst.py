"""1.1.11: det, en AI får at læse, og det, den må svare. Rene funktioner: timetal ind, tekst og felter ud.
Teksten har kun tal og Wattlas' egne navne for målingerne ("Streng 1, spænding") – ingen entitetsnavne, enhedsnavne, adresser eller brugerens egne noter.
Svaret er valg fra lister (måling, dag, klokkeslæt, retning, mulig årsag), som ai_kontrol.py kan regne efter. Intet af det, AI'en selv skriver, bliver vist eller brugt."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from .afvigelser import dansk
from .ai_kontrol import RETNING, STYRET, Dom, Paastand, sammen, slags

FUND = 3          # så mange fund må et svar have
SENESTE = 10      # de dage, der ses på; resten er det normale
DAGE = {"normal": 28, "udvidet": 42}
BLOK = {"normal": 3, "udvidet": 1}  # timer pr. tal i døgnforløbet
INTET, UDEN = "ingen", "ikke i forhold til noget"
GENNEMGANG = "gennemgang"  # (den skriver sin vurdering, før den vælger. Wattlas bruger ikke teksten)
NAVNE = {"last": "Husets forbrug", "net": "Elnettet (køb er plus, salg er minus)", "bat": "Batteriet (afladning er plus, ladning er minus)", "soc": "Batteriets niveau",
         "bat_t": "Batteriets temperatur", "inv_t": "Inverterens temperatur", "l1_v": "Fase 1, spænding", "l2_v": "Fase 2, spænding", "l3_v": "Fase 3, spænding", "sol": "Solcellerne i alt",
         "ude": "Udetemperatur", "bil": "Elbilens ladning", "andre": "Fleksible forbrugere", "vp": "Varmepumpen", "tab": "Inverterens tab"}
UVIST = "ved ikke"
AARSAGER = ("skygge på panelerne", "sne eller snavs på panelerne", "en løs forbindelse eller en sikring", "et apparat, der bruger mere end før", "en ny vane i huset", "vejret", "en indstilling, der er ændret",
            "en måler, der viser forkert", "batteriets alder eller temperatur", "et filter eller en udedel, der trænger til rengøring", "for lidt køling", "spændingen ude på elnettet", "et stort forbrug på den samme fase")
_FELT = {"v": "spænding", "w": "effekt", "a": "strøm", "soc": "niveau", "w_ind": "ladning", "w_ud": "afladning"}
ENHED = {"v": "V", "w": "W", "a": "A", "t": "°C", "soc": "%"}


def navne(roller: Iterable[str]) -> dict[str, str]:
    """Rolle → Wattlas' eget navn. En anden inverters strenge får et bogstav: enhedens navn er brugerens."""
    andre = sorted({x for r in roller if r[0] in "sb" and r[1:2].isdigit() and (x := r.split("_", 1)[0].partition("x")[2])})
    ud = {}
    for r in sorted(roller):
        if r in NAVNE:
            ud[r] = NAVNE[r]
        elif r[0] in "sb" and r[1:2].isdigit():
            del_, felt = r.split("_", 1)
            nr, _, x = del_[1:].partition("x")
            ud[r] = f"{'Streng' if r[0] == 's' else 'Batteri'} {nr}{f' på inverter {chr(66 + andre.index(x))}' if x else ''}, {_FELT.get(felt, felt)}"
    return ud


def _tal(x: float | None, s: str) -> str:
    return "-" if x is None else str(round(x, 2) if s == "V" and abs(x) < 10 else round(x))


def forloeb(X: Mapping[int, tuple], dage: list[date], start: Any, blok: int) -> dict[date, list[float | None]]:
    """Dag → gennemsnittet i hver blok af `blok` timer."""
    ud = {}
    for d in dage:
        r = [[] for _ in range(0, 24, blok)]
        for t in range(int(start(d).timestamp()), int(start(d + timedelta(days=1)).timestamp()), 3600):  # (døgnet er 23 eller 25 timer, når uret stilles)
            if t in X:
                r[datetime.fromtimestamp(t, start(d).tzinfo).hour // blok].append(X[t][0])
        r = [sum(x) / len(x) if x else None for x in r]
        if any(x is not None for x in r):
            ud[d] = r
    return ud


def maalinger(H: Mapping[str, Mapping[int, tuple]], dage: list[date], start: Any, blok: int) -> str:
    """Hver måling: hvad der er normalt på den tid af døgnet, og de seneste dage."""
    n, ud = navne(H), []
    for r, navn in n.items():
        F = forloeb(H[r], dage, start, blok)
        nye = [d for d in dage[-SENESTE:] if d in F]
        foer = [F[d] for d in dage[:-SENESTE] if d in F]
        if not nye or not any(x for y in F.values() for x in y):  # (intet målt, eller kun nul: der er ikke noget at sammenligne)
            continue
        e = ENHED[slags(r)]
        ud.append(f"{navn} ({e})")
        if len(foer) >= 5:
            for tekst, f in (("plejer", median), ("laveste før", min), ("højeste før", max)):
                ud.append(f"{tekst}: " + " ".join(_tal(f(x) if (x := [y[k] for y in foer if y[k] is not None]) else None, e) for k in range(24 // blok)))
        ud += [f"{d.day}/{d.month}: " + " ".join(_tal(x, e) for x in F[d]) for d in nye]
    return "\n".join(ud)


def saetning(p: Paastand, d: Dom, navn: Mapping[str, str]) -> str:
    """Wattlas' egne tal for en forskel, på almindeligt dansk."""
    e = "" if p.mod else f" {ENHED[slags(p.rolle)]}"
    t = lambda x: dansk(x, 2 if p.mod or abs(x) < 10 else 0)  # noqa: E731
    f = date.fromisoformat(d.fra)
    return (f"{navn[p.rolle]}{f' i forhold til {navn[p.mod]}' if p.mod else ''} er {p.retning} {'hele døgnet' if (p.fra_kl, p.til_kl) == (0, 24) else f'kl. {p.fra_kl}-{p.til_kl}'} siden {f.day}/{f.month}: "
            f"{t(d.maalt)}{e} mod {t(d.forventet)}{e} på lignende dage ({d.dage} {'dag' if d.dage == 1 else 'dage'})")


def titel(p: Paastand, navn: Mapping[str, str]) -> str:
    tid = "" if (p.fra_kl, p.til_kl) == (0, 24) else f" kl. {p.fra_kl}-{p.til_kl}"
    return f"{navn[p.rolle]} er {p.retning} end før{tid}" + (f" i forhold til {navn[p.mod]}" if p.mod else "")


def bud(x: Any) -> str:
    """AI'ens gæt på årsagen. Kun en af Wattlas' egne formuleringer: så kan der ikke stå, at noget er defekt eller i orden, eller et tal, ingen har målt."""
    return x if isinstance(x, str) and x in AARSAGER else ""


def opgave(H: Mapping[str, Mapping[int, tuple]], sidste: date, start: Any, omfang: str = "normal", kendt: Iterable[str] = (), aendret: Iterable[str] = (),
           stoerste: Iterable[tuple[Paastand, Dom]] = ()) -> str:
    """Hele teksten til AI'en. `kendt`: det, Wattlas selv har fundet. `aendret`: ændringer, der kan forklare noget (dato og hvad). `stoerste`: ai_kontrol.stoerste."""
    n = navne(H)
    blok = BLOK[omfang]
    dage = [sidste - timedelta(days=i) for i in range(DAGE[omfang] - 1, -1, -1)]
    tider = " ".join(f"{k:02d}-{k + blok:02d}" for k in range(0, 24, blok)) if blok > 1 else "00 01 02 … 23 (hver time)"
    punkter = lambda x, tom: "\n".join(f"- {y}" for y in x) or f"- {tom}"  # noqa: E731
    return f"""Du leder efter tegn på fejl i målingerne fra et hus med et batteri, der styres efter strømprisen. Programmet Wattlas har målt alle tallene. Du styrer intet, og dit svar bliver regnet efter.

Sådan læses tallene:
- Hver linje er et døgn, delt op i tidsrum: {tider}
- "plejer" er det midterste af dagene før. "laveste før" og "højeste før" er det yderste, der er set på den tid af døgnet. "-" betyder ikke målt, og det er ikke en fejl.
- Batteri, elnet, elbil og fleksible forbrugere følger strømprisen og er forskellige fra dag til dag. Det er ikke en afvigelse.
- Solcellerne følger vejret. Sammenlign strengene med hinanden, ikke med en solskinsdag.
- Varmepumpen bruger mere, når det er koldt. Se på udetemperaturen.

Målingerne:
{maalinger(H, dage, start, blok)}

De største forskelle, Wattlas har regnet ud. Nogle kan være fejl, andre er bare brug eller vejr. Se efter i målingerne, om de hænger sammen, og om der er andet:
{punkter((saetning(p, d, n) for p, d in stoerste), "ingen")}

Det har Wattlas allerede meldt (nævn det ikke igen):
{punkter(kendt, "intet")}

Ændringer, der er kendt:
{punkter(aendret, "ingen")}

Find højst {FUND} målinger, der har ændret sig og bliver ved med at være anderledes end før, uden at vejret, brugen eller en kendt ændring kan forklare det. En enkelt skæv dag er som regel ikke nok.
Du behøver ikke være sikker: Wattlas regner hvert valg efter og smider det væk, hvis tallene ikke holder. Er der intet, der bliver ved, vælger du "{INTET}"."""


def felter(H: Mapping[str, Mapping[int, tuple]], sidste: date, meldt: bool = False) -> dict[str, dict]:
    """Svarets felter. Alt, Wattlas regner videre på, er et valg fra en liste. `meldt`: Wattlas har selv meldt noget, som AI'en må forklare."""
    n = [v for r, v in navne(H).items() if r not in STYRET]
    dage = [f"{d.day}/{d.month}" for i in range(SENESTE) for d in [sidste - timedelta(days=i)]]
    valg = lambda x: {"select": {"options": x}}  # noqa: E731
    tal = lambda a, b: {"number": {"min": a, "max": b, "mode": "box"}}  # noqa: E731
    ud: dict[str, dict] = {GENNEMGANG: {"description": "Din vurdering af hver af de største forskelle med tal fra målingerne: de seneste dage mod plejer, om det bliver ved, og hvad der kan forklare det",
                                        "selector": {"text": {"multiline": True}}, "required": True}}
    if meldt:
        ud["forklaring"] = {"description": "Den mest sandsynlige årsag til den vigtigste afvigelse, Wattlas allerede har meldt", "selector": valg([UVIST, *AARSAGER]), "required": True}
    for i in range(1, FUND + 1):
        nr = {1: "Det tydeligste fund", 2: "Det næste fund", 3: "Det tredje fund"}[i]
        ud |= {f"maaling_{i}": {"description": f"{nr}: målingen, der er anderledes, eller {INTET}", "selector": valg([INTET, *n])},
               f"mod_{i}": {"description": f"En anden streng, fase eller et andet batteri, den er anderledes i forhold til, eller {UDEN}", "selector": valg([UDEN, *n])},
               f"retning_{i}": {"description": "Er den lavere eller højere end før?", "selector": valg(list(RETNING))},
               f"fra_kl_{i}": {"description": "Timen på døgnet, afvigelsen begynder (0-23)", "selector": tal(0, 23)},
               f"til_kl_{i}": {"description": "Timen på døgnet, den slutter (1-24)", "selector": tal(1, 24)},
               f"fra_dag_{i}": {"description": "Den første dag, den ses", "selector": valg(dage)},
               f"forklaring_{i}": {"description": "Den mest sandsynlige årsag", "selector": valg([UVIST, *AARSAGER])}}
    return {k: {"required": k.endswith("_1"), **v} for k, v in ud.items()}


def laes(svar: Any, H: Mapping[str, Mapping[int, tuple]], sidste: date) -> list[tuple[Paastand, str]]:
    """Svaret → påstande, der kan regnes efter, og AI'ens gæt på årsagen. Alt, der ikke er et af de tilbudte valg, smides væk."""
    if not isinstance(svar, Mapping):
        return []
    rolle = {v: r for r, v in navne(H).items() if r not in STYRET}
    dage = {f"{d.day}/{d.month}": d for i in range(SENESTE) for d in [sidste - timedelta(days=i)]}
    ud: list[tuple[Paastand, str]] = []
    for i in range(1, FUND + 1):
        x = {k: svar.get(f"{k}_{i}") for k in ("maaling", "mod", "retning", "fra_kl", "til_kl", "fra_dag", "forklaring")}
        try:
            r, d, a, b = rolle[x["maaling"]], dage[x["fra_dag"]], int(float(x["fra_kl"])), int(float(x["til_kl"]))
            if x["retning"] not in RETNING or not 0 <= a < b <= 24 or r in {p.rolle for p, _ in ud}:
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        m = rolle.get(x["mod"]) if isinstance(x["mod"], str) else None
        alle = tuple((d + timedelta(days=n)).isoformat() for n in range((sidste - d).days + 1))
        ud.append((Paastand(r, a, b, x["retning"], alle, m if m and sammen(r, m) else ""), bud(x["forklaring"])))
    return ud

