"""1.1.11: efterkontrollen af det, en AI peger på. Rene funktioner: en påstand ("streng 1's spænding er lavere kl. 11–14 den 3., 4. og 5.") og timetal ind, Wattlas' egen dom ud.
AI'en vælger kun, HVOR der skal regnes. Alle tal i dommen er Wattlas' egne, og den samme kontrol gælder alle målinger – der er ingen regel for en bestemt fejl.
En advarsel kræver alle fem:
1. målingen findes, og dagene har tal · 2. forskellen til lignende dage er mærkbar og klart uden for det almindelige udsving · 3. den gentager sig og bliver ved, eller to målinger af
samme del viser den på samme dag · 4. præcis den samme kontrol ville ikke have slået til på de almindelige dage før · 5. ingen kendt forklaring (ændringer i Wattlas, ferie, egen styring)
Det er aldrig et bevis på, hvad der er galt: kun på, at målingen har ændret sig."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from typing import Any

from .const import ADV, INFO, OBS

RETNING = {"lavere": -1, "højere": 1}
MINDST_LIGNENDE, MINDST_DAGE = 8, 3   # dage før at sammenligne med; dage, der viser afvigelsen
SIGMA = 3.0                           # så mange gange det almindelige udsving
SENESTE = 28                          # dage før, der sammenlignes med, når intet andet gør dagene ens
MANGE = 5                             # husets forbrug skifter med vanerne og solen med skyerne: de skal ses så mange dage. Kan de fleste dage ikke sammenlignes, gælder det alle målinger, og ingen må vise det modsatte
HOLDER = .75                          # så stor en del af dagene siden begyndelsen skal vise det
TILBAGE = 21                          # så mange dage før den udpegede dag ledes der efter begyndelsen
PLACEBO = .05                         # så ofte må den samme kontrol slå til på de almindelige dage før
STORT = .25                           # én dag er kun nok ved så stor en forskel, og når en målinger mere af samme del viser det
# Disse følger planen og priserne, ikke vejret: at de er anderledes end før, er ikke en afvigelse
STYRET = {"bat", "net", "soc", "bil", "andre"}


@dataclass(frozen=True)
class Paastand:
    rolle: str
    fra_kl: int            # timen, vinduet begynder (0–23)
    til_kl: int            # … og slutter (1–24, ikke med)
    retning: str           # "lavere" | "højere"
    dage: tuple[str, ...]  # ISO-datoer
    mod: str = ""          # målt i forhold til en anden måling
    uret: str = ""         # solens ting: den dag, klokkeslættene er læst på (sommer- eller vintertid). Tom = den sidste af dagene


@dataclass(frozen=True)
class Dom:
    alvor: str | None      # None = findes ikke (smides væk), INFO = kan ikke regnes efter, OBS, ADV
    hvorfor: str
    forventet: float | None = None
    maalt: float | None = None
    fra: str = ""
    dage: int = 0
    ens: int = 0           # lignende dage, der er sammenlignet med


def slags(rolle: str) -> str:
    """Hvad der måles: spænding, effekt, strøm, temperatur eller niveau."""
    if rolle in ("bat_t", "inv_t", "ude"):
        return "t"
    return rolle.rsplit("_", 1)[1][0] if "_" in rolle and rolle.rsplit("_", 1)[1][:1] in "vwa" else "soc" if rolle.endswith("soc") else "w"


def _streng(r: str) -> bool:
    return r[0] == "s" and r[1:2].isdigit()


def sammen(a: str, b: str) -> bool:
    """Må to målinger deles med hinanden? Kun to strenge, to batterier eller to faser med den samme slags tal. Alt andet giver tal uden mening."""
    art = lambda r: r[0] if r[:1] in ("s", "b", "l") and r[1:2].isdigit() else r  # noqa: E731
    return a != b and art(a) == art(b) and len(art(a)) == 1 and slags(a) == slags(b)


def _naboer(rolle: str, roller: Iterable[str]) -> list[str]:
    """De andre strenges effekt, helst på den samme inverter: de får det samme lys."""
    del_, paa = rolle.rsplit("_", 1)[0], lambda x: x.rsplit("_", 1)[0].partition("x")[2]
    n = sorted(r for r in roller if _streng(r) and r.endswith("_w") and r.rsplit("_", 1)[0] != del_)
    return [r for r in n if paa(r) == paa(rolle)] or n


def _kun_mod_nabo(rolle: str) -> bool:
    """En strengs effekt følger vejret, og alt ved et enkelt batteri følger planen: alene siger de intet."""
    return _streng(rolle) and slags(rolle) != "v" or rolle[0] == "b" and rolle[1:2].isdigit()


def med_nabo(H: Iterable[str], p: Paastand) -> Paastand:
    """Peges der på sådan en alene, måles den mod naboen: strengen i det samme lys, eller det andet batteris samme måling."""
    if p.mod or not _kun_mod_nabo(p.rolle):
        return p
    felt = p.rolle.split("_", 1)[1]
    naboer = _naboer(p.rolle, H) if _streng(p.rolle) else sorted(r for r in H if r.endswith("_" + felt))
    return replace(p, mod=next((n for n in naboer if sammen(p.rolle, n)), ""))


def _mindst(rolle: str, mod: str, normalt: float) -> float:
    """En mærkbar forskel: 4 % af en spænding, 5 grader, ellers 15 % (og mindst 100 W)."""
    s = slags(rolle)
    if mod:
        return (.04 if s == "v" and slags(mod) == "v" else .15) * abs(normalt)
    return {"v": .04 * abs(normalt), "t": 5.0}.get(s, max(.15 * abs(normalt), 100.0 if s == "w" else 0.0))


def vilkaar(rolle: str, mod: str, roller: Iterable[str]) -> list[str]:
    """Det, der skal være ens, for at to dage kan sammenlignes. Vælges af Wattlas, ikke af AI'en."""
    alle = set(roller)
    if _streng(rolle):  # (lyset er allerede ens: effekten deles med naboens, og kun timer med lys tæller)
        return [r for r in ("ude",) if r in alle and slags(rolle) == "v"]
    if rolle in ("inv_t", "bat_t", "tab"):
        return [r for r in ("gennem", "ude") if r == "gennem" or r in alle]
    return [r for r in ("ude",) if r in alle and r != rolle]


def serie(H: Mapping[str, Mapping[int, tuple]], p: Paastand, start: Any) -> dict[str, tuple[float, list[float | None]]]:
    """Dag → (målingens tal i vinduet, vilkårenes tal). En dag med under to tredjedele af timerne er ikke med. `start(date)` = døgnets begyndelse."""
    X, M = H.get(p.rolle) or {}, H.get(p.mod) or {}
    if not X:
        return {}
    v, tz = vilkaar(p.rolle, p.mod, H), start(date(2020, 1, 1)).tzinfo
    naboer = _naboer(p.rolle, H) if _streng(p.rolle) else []
    lys = H.get(naboer[0] if naboer else p.rolle.rsplit("_", 1)[0] + "_w") or {} if _streng(p.rolle) else {}
    top = lambda x: sorted(abs(y[0]) for y in x.values())[int(.95 * len(x))] if x else 0.0  # noqa: E731
    moerkt, gulv = .1 * top(lys), .1 * top(M)
    fra_ = [H[r] for r in ("bil", "andre", "vp") if r in H] if p.rolle == "last" else []  # (husets eget forbrug: bil, forbrugere og varmepumpe trækkes fra)
    # Solen kender ikke sommertid: strengene følges på det samme ur hele vejen. Husets ting følger uret på væggen, og de to døgn om året, hvor det stilles, er ikke med
    ur = timezone(start(date.fromisoformat(p.uret or max(p.dage))).utcoffset()) if _streng(p.rolle) else None
    ud, d, sidste = {}, datetime.fromtimestamp(min(X), tz).date(), datetime.fromtimestamp(max(X), tz).date()
    slut = max(max(x) for x in H.values() if x)
    while d <= sidste:
        t0, d1 = int((datetime.combine(d, time(), ur) if ur else start(d)).timestamp()), d + timedelta(days=1)
        if not ur and start(d1).timestamp() - t0 != 86400:
            d = d1
            continue
        timer = [t0 + 3600 * k for k in range(p.fra_kl, p.til_kl)]
        if timer[-1] - (3600 if ur else 0) > slut:  # (et tidsrum, der ikke er slut endnu, ligner ikke de andre dage; med et fast ur kan den sidste time ligge efter midnat)
            break
        brug = [t for t in timer if t in X and (not _streng(p.rolle) or lys.get(t, (0,))[0] > moerkt) and (not p.mod or t in M and abs(M[t][0]) > gulv)]
        if len(brug) >= max(1, (1 if _streng(p.rolle) else 2) * len(timer) / 3):
            def vil(r: str) -> float | None:
                if r == "gennem":
                    y = [abs((H.get("bat") or {}).get(t, (0,))[0]) + max(0, (H.get("sol") or {}).get(t, (0,))[0]) for t in range(t0, timer[-1] + 1, 3600)]
                else:
                    y = [z[0] for t in timer if (z := (H.get(r) or {}).get(t))]
                return sum(y) / len(y) if y else None
            x = [X[t][0] / M[t][0] if p.mod else X[t][0] - sum((f.get(t) or (0,))[0] for f in fra_) for t in brug]
            ud[d.isoformat()] = (median(x), [vil(r) for r in v])
        d = d1
    return ud


def _lignende(S: Mapping[str, tuple], dag: str, foer: list[str]) -> tuple[float, float, int] | None:
    """(det normale, det almindelige udsving, antal dage) for en dag: de dage før, der ligner mest, og hvis vilkår ligger på begge sider af dagens."""
    v = S[dag][1]
    if None in v:
        return None
    D = [d for d in foer if None not in S[d][1]]
    if not v:  # (intet vilkår gør dagene ens: så er det de seneste, der ligner. Solens vej flytter sig hen over året, mest mellem strenge, der vender forskelligt)
        D = D[-SENESTE:]
    if len(D) < MINDST_LIGNENDE:
        return None
    for i, x in enumerate(v):  # uden for det, der er set før, kan intet siges
        y = [S[d][1][i] for d in D]
        bred = max(y) - min(y)
        if not min(y) - .05 * bred <= x <= max(y) + .05 * bred:
            return None
    bredde = [(max(y) - min(y)) or 1.0 for y in zip(*(S[d][1] for d in D))]
    afstand = lambda d: sum(((S[d][1][i] - v[i]) / b) ** 2 for i, b in enumerate(bredde))  # noqa: E731
    naer = [d for d in sorted(D, key=afstand) if afstand(d) <= .0225 * max(1, len(v))]  # (højst ca. 15 % af det, der er set, fra hinanden)
    naer = naer[:max(MINDST_LIGNENDE, 2 * len(D) // 3)]
    if len(naer) < MINDST_LIGNENDE:
        return None
    m = median(S[d][0] for d in naer)
    return m, 1.4826 * median(abs(S[d][0] - m) for d in naer), len(naer)


def _afviger(S: Mapping[str, tuple], dag: str, foer: list[str], p: Paastand) -> tuple[bool, float, float, int] | None:
    """(viser dagen det?, det normale, målt, lignende dage) – None = kan ikke sammenlignes."""
    if (x := _lignende(S, dag, foer)) is None:
        return None
    m, udsving, n = x
    # en streng skal også være klart anderledes end de allersidste dage før: solen står lidt anderledes for hver dag, og den forskel er ikke en afvigelse
    normer = (m, median(S[d][0] for d in foer[-10:])) if _streng(p.rolle) else (m,)
    return all((S[dag][0] - y) * RETNING[p.retning] > max(_mindst(p.rolle, p.mod, y), SIGMA * udsving) for y in normer), m, S[dag][0], n


def _stykke(S: Mapping[str, tuple], dage: list[str], foer: list[str], p: Paastand) -> tuple[list, list]:
    svar = [(d, x) for d in dage if (x := _afviger(S, d, foer, p)) is not None]
    return [(d, x) for d, x in svar if x[0]], svar


def _begyndt(S: Mapping[str, tuple], dag: str, ikke: set[str], p: Paastand) -> str:
    """Den første dag i den række af afvigende dage, `dag` ligger i. Den, der peger, ved det sjældent, og en dag for sent får fejlens egne dage til at tælle som almindelige.
    To almindelige dage i træk er enden."""
    ud, rolige = dag, 0
    for d in [x for x in S if x < dag and x not in ikke][:-TILBAGE - 1:-1]:
        x = _afviger(S, d, [y for y in S if y < d and y not in ikke], p)
        if x is None:
            continue
        ud, rolige = (d, 0) if x[0] else (ud, rolige + 1)
        if rolige == 2:
            break
    return ud


def doem(H: Mapping[str, Mapping[int, tuple]], p: Paastand, start: Any, ikke: Iterable[str] = (), samtidig: str = "", fra: str = "") -> Dom:
    """Wattlas' dom over påstanden. `ikke`: dage, der ikke må tælle (ferie, egen styring, kendte hændelser). `samtidig`: en kendt ændring på det tidspunkt.
    `fra`: den dag, en tidligere dom fandt, at det begyndte – så er sammenligningen den samme hver dag, og en fejl bliver ikke det nye normale."""
    if p.rolle not in H or p.mod and p.mod not in H or p.retning not in RETNING or not 0 <= p.fra_kl < p.til_kl <= 24 or p.mod == p.rolle:
        return Dom(None, "Målingen findes ikke.")
    if p.rolle in STYRET or p.mod in STYRET:
        return Dom(INFO, "Den måling følger priserne og planen, så et andet tal end før er ikke i sig selv en afvigelse.")
    if p.mod and not sammen(p.rolle, p.mod):
        return Dom(None, "De to målinger kan ikke deles med hinanden.")
    p = med_nabo(H, p)
    if p.rolle == "sol" or _kun_mod_nabo(p.rolle) and not p.mod:
        return Dom(INFO, "Batteriet følger priserne og planen, og der er ikke et andet at sammenligne med." if p.rolle[0] == "b" else
                   "Solcellernes effekt følger vejret, og der er ingen anden streng at sammenligne med.")
    S, ikke = serie(H, p, start), set(ikke)
    paa = sorted(d for d in set(p.dage) if d in S and d not in ikke)
    if not paa:
        return Dom(None, "Der er ingen målinger de dage.")
    begyndt = fra or _begyndt(S, paa[0], ikke, p)
    foer = [d for d in S if d < begyndt and d not in ikke]
    siden = [d for d in S if d >= begyndt and d not in ikke]
    viser, kan = _stykke(S, siden, foer, p)
    if not kan:
        return Dom(INFO, f"Der er ikke nok lignende dage før til at regne det efter (der skal mindst {MINDST_LIGNENDE} til).")
    x = viser or kan
    norm, maalt, ens = median(y[1] for _, y in x), median(y[2] for _, y in x), min(y[3] for _, y in x)
    ud = lambda alvor, hvorfor: Dom(alvor, hvorfor, norm, maalt, viser[0][0] if viser else begyndt, len(viser), ens)  # noqa: E731
    if not viser or not fra and not {d for d, _ in viser} & set(paa):
        return ud(None, "Dagene er ikke anderledes end lignende dage før.")
    if samtidig:
        return ud(OBS, f"Det begyndte samtidig med {samtidig}.")
    if slags(p.rolle) == "t" and p.retning == "lavere":
        return ud(OBS, "En lavere temperatur er ikke i sig selv et tegn på en fejl.")
    # ville den samme kontrol have slået til på de almindelige dage før? (dem, der ligger før og efter, er sammenligningen. Et udsving under halvt så stort er ikke det samme)
    svar = [x[0] and abs(x[2] - x[1]) >= abs(maalt - norm) / 2 for d in foer if (x := _afviger(S, d, [y for y in foer if y != d], p)) is not None]
    if len(svar) < MINDST_LIGNENDE:
        return ud(OBS, "Der er ikke nok almindelige dage til at se, om det også sker, når intet er galt.")
    if sum(svar) > PLACEBO * len(svar):
        return ud(None, f"Det samme ses på {sum(svar)} af {len(svar)} almindelige dage, så det er et almindeligt udsving.")
    if _streng(p.rolle) and (p.fra_kl, p.til_kl) != (0, 24) and not 10 <= p.fra_kl < p.til_kl <= 15:
        return ud(OBS, "Om morgenen og om aftenen skifter forholdet mellem strenge med årstiden, når de vender forskelligt.")
    if 2 * len(kan) < len(siden) and not len(viser) == len(kan) >= MANGE:  # (tre af fire kan være tilfældigt, når de ni andre dage ikke kan siges noget om)
        return ud(OBS, f"Kun {len(kan)} af {len(siden)} dage siden da kan sammenlignes med lignende dage før.")
    if len(viser) >= (mindst := MANGE if p.rolle in ("last", "inv_t") or _streng(p.rolle) else MINDST_DAGE) and len(viser) >= HOLDER * len(kan) and kan[-1][1][0]:
        return ud(ADV, f"Set på {len(viser)} af {len(kan)} dage, der kan sammenlignes, og på {sum(svar)} af {len(svar)} almindelige dage før.")
    yderst = all((maalt - S[d][0]) * RETNING[p.retning] > 0 for d in foer)  # (længere ude end nogen almindelig dag før)
    if len(viser) == len(kan) and yderst and abs(maalt - norm) > STORT * abs(norm) and _makker(H, p, start, viser, foer):
        return ud(ADV, f"Stor forskel, og en anden måling af den samme del viser det samme. Set på {sum(svar)} af {len(svar)} almindelige dage før.")
    return ud(OBS, f"Set på {len(viser)} af {len(kan)} dage, der kan sammenlignes. Der skal mindst {mindst} til, og det skal blive ved.")


def _makker(H: Mapping, p: Paastand, start: Any, viser: list, foer: list[str]) -> bool:
    """Er en anden måling af den samme del (strengens effekt og spænding), anderledes i samme retning på de samme dage?"""
    del_ = p.rolle.rsplit("_", 1)[0]
    for r in sorted(H):
        if r not in (p.rolle, p.mod) and r.rsplit("_", 1)[0] == del_ and r[0] in "sb" and r[1:2].isdigit():
            q = med_nabo(H, replace(p, rolle=r, mod=""))
            if _kun_mod_nabo(r) and not q.mod:
                continue
            S = serie(H, q, start)
            v, kan = _stykke(S, [d for d, _ in viser if d in S], [d for d in foer if d in S], q)
            if kan and len(v) == len(kan):
                return True
    return False


def ses(H: Mapping[str, Mapping[int, tuple]], p: Paastand, start: Any, ikke: Iterable[str], fra: str) -> bool | None:
    """Viser påstandens dag (den første i `dage`) stadig afvigelsen fra det normale før `fra`? None = den dag kan ikke regnes."""
    S, ikke = serie(H, p, start), set(ikke)
    if not S or (dag := p.dage[0]) not in S or dag in ikke:
        return None
    x = _afviger(S, dag, [d for d in S if d < fra and d not in ikke], p)
    return None if x is None else x[0]


TIDSRUM = ((0, 24), (0, 6), (6, 10), (10, 15), (15, 20), (17, 21), (20, 24))


def stoerste(H: Mapping[str, Mapping[int, tuple]], sidste: date, start: Any, ikke: Mapping[str, set[str]] = {}, spring: Iterable[str] = (), antal: int = 6) -> list[tuple[Paastand, Dom]]:
    """De tydeligste forskelle, den samme kontrol selv kan finde: hver måling i faste tidsrum, højst én pr. måling. `spring`: dem, der allerede er meldt.
    AI'en får dem at læse: uden dem overså den tre af fire indlagte fejl, med dem ingen."""
    dage = tuple((sidste - timedelta(days=i)).isoformat() for i in range(4))
    ud = []
    for r in H:
        if r in STYRET or r == "ude" or r in spring:
            continue
        x = [(p, d) for a, b in TIDSRUM for ret in (("lavere",) if _streng(r) else RETNING) if (d := doem(H, p := med_nabo(H, Paastand(r, a, b, ret, dage)), start, ikke.get(r, ()))).alvor in (OBS, ADV)]
        if x:
            ud.append(max(x, key=lambda y: (y[1].alvor == ADV, y[1].dage, abs(y[1].maalt - y[1].forventet) / (abs(y[1].forventet) or 1))))
    return sorted(ud, key=lambda y: (y[1].alvor == ADV, y[1].dage), reverse=True)[:antal]
