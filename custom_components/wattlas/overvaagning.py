"""1.1.11: overvågningen af hele anlægget. Den læser målinger (maalere.py), regner på dem (afvigelser.py), skriver fund i historikken (haendelser.py) og sender én
besked. Den kan ikke styre noget: den kalder kun send_besked, og intet i styringen kender den (tests/test_overvaagning.py holder øje med begge dele).
- hver time, 7 minutter over: det, der kan ses direkte, på dagen i dag. Første gang efter kl. 8: hele dagen i går og resten af reglerne
- hvert minut: laderens meldinger samles pr. ladning, og inverterens egne fejltekster ses efter
En hændelse lukkes, når reglen har regnet efter og intet set (to dage i træk for det gradvise) – aldrig fordi den ikke kunne regne."""
from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import afvigelser, maalere, opsaetning, selvtjek
from .afvigelser import Fund, Ladning, Ramme
from .const import ADV, ALVOR, DOMAIN, DRIFTSFEJL, OBS, OVERVAAGNING_LAGER, TRIN
from .haendelser import HISTORIK, OV, Historik, aktiv
from .strompris import Laeser, som_skabelon, tal
from .tjenester import send_besked
from .udloesere import efter_start

_LOGGER = logging.getLogger(__name__)
VAGT = f"{DOMAIN}_overvaagning"  # hass.data
HENT_DAGE = 60                   # så langt tilbage hentes der første gang (Home Assistant gemmer timetallene)
KL = 8                           # hele dagen i går regnes fra denne time
MELDT = "inv_"                   # nøgler for inverterens egne fejltekster
MELDT_OBS, MELDT_ADV = timedelta(minutes=5), timedelta(minutes=60)  # (målt i 10 døgn: en sund inverter meldte "Problem" i 3–7 min næsten hver dag, én gang i 29)
UDEN_TAL = "Home Assistant har ingen timetal for den det seneste døgn."
TAELLER_MAKS = 50                # kWh på en time: mere er ikke et forbrug, men en tæller, der springer
IGEN_FEJL = timedelta(days=1)    # en bekræftet driftsfejl, der er meldt overstået og kommer igen: du tror, det er i orden
IGEN = timedelta(days=7)         # så længe mellem to beskeder om det samme, medmindre den bliver alvorligere
VARSEL_DAGE = 3                  # begynder noget samtidig med en ændring (opdatering, nye grænser), er det en observation så længe
REGLER = {"vaek": "Leverer strøm", "spaending": "Spænding", "ydelse": "Ydelse i forhold til de andre", "slid": "Langsomt fald", "andel": "Arbejder med", "frosset": "Målingen er levende",
          "skaev": "Afstand til de andre faser", "faser": "Netspændingen", "batteri_kapacitet": "Batteriets kapacitet", "batteri_slid": "Batteriets kapacitet, langsomt fald",
          "bil_effekt": "Bilens ladeeffekt", "bil_afbrudt": "Laderens uventede stop", "niveau_stille": "Batteriets niveau følger med", "varmepumpe": "Varmepumpens forbrug",
          "grundforbrug": "Husets grundforbrug", "inverter_tab": "Inverterens tab", "inverter_varme": "Inverterens temperatur", "sol_samlet": "Solen i forhold til prognosen",
          "plan_fulgt": "Batteriet følger planen"}


# --- historikken og reglerne ---
def _straks(k: str) -> bool:
    """Regler, hvor ét godt tilfælde er bevis nok for, at det er overstået."""
    return k.endswith("_vaek") or k in ("batteri_kapacitet", "bil_effekt", "bil_afbrudt")


def _slaegt(k: str) -> tuple[str, ...]:
    """De hændelser, hvis dage ikke må tælle som normale for reglen k: en streng, der er væk, gør også naboens andel forkert."""
    if k[0] == "s" and k[1:2].isdigit():
        return tuple(f"s{n}" for n in range(10)) if k.endswith(("_ydelse", "_slid")) else (k.rsplit("_", 1)[0] + "_",)
    return (*(f"b{n}" for n in range(10)), "batteri_kapacitet", k) if k[0] == "b" and k[1:2].isdigit() or k.startswith("batteri_") else (k,)


def haendelsens_dage(h: Mapping, i_dag: date) -> set[str]:
    ud: set[str] = set()
    for fra, til in h["perioder"]:
        a, b = date.fromisoformat(fra[:10]), date.fromisoformat(til[:10]) if til else i_dag
        ud |= {(a + timedelta(days=n)).isoformat() for n in range((b - a).days + 1)}
    return ud


def ramme(data: Mapping, h: Historik, dage: list[tuple[str, dict]], i_dag: date, navne: Mapping[str, str] = {}, ladninger: Iterable[dict] = (), kap_kwh: float = 0.0) -> Ramme:
    """Det, reglerne må vide om fortiden. Fejlagtige hændelser tæller ikke; "med vilje" begynder forfra fra den dag, ændringen skete."""
    rigtige = [x for x in h.liste if x["noegle"].startswith(OV) and not x["fejlagtig"]]
    norm = lambda x: (x["maalt"] or {}).get("norm")  # noqa: E731

    def aaben(k: str) -> Any:
        x = h.nyeste(OV + k)
        return norm(x) if x and aktiv(x) and not x["fejlagtig"] else None

    def sidste(k: str) -> Any:
        x = next((x for x in reversed(rigtige) if x["noegle"] == OV + k), None)
        return norm(x) if x and not x.get("siden") else None
    i_slaegt = lambda k: [x for x in rigtige if x["noegle"].removeprefix(OV).startswith(_slaegt(k))]  # noqa: E731

    class _Siden(dict):
        def get(self, k: str, std: Any = None) -> Any:
            return max((x["siden"] for x in i_slaegt(k) if x.get("siden")), default=std)
    siden = _Siden()
    ref = data.setdefault("ref", {})
    for k in list(ref):  # (en reference fra før den dag, du sagde, at det nye er med vilje, er målt på det gamle)
        if ref[k][1] <= max((x["perioder"][-1][1][:10] for x in i_slaegt(k) if x.get("siden") and x["perioder"][-1][1]), default=""):
            del ref[k]
    r = Ramme(dage, aaben, sidste, lambda k: set().union(*(haendelsens_dage(x, i_dag) for x in i_slaegt(k) if not x.get("siden"))), siden, {k: v for k, (v, _d) in ref.items()}, navne,
              list(ladninger), kap_kwh)
    return r


def samtidige(data: Mapping, start: date) -> dict[str, list[str]]:
    """Ændringer, der kan forklare noget, der begyndte den dag (reglerne ser på op til 7 dage)."""
    return {d: t for d, t in data.get("maerker", {}).items() if -1 <= (date.fromisoformat(d) - start).days <= 7}


def vaerre(f: Any, foer: Mapping | None) -> bool:
    """Er afvigelsen halvanden gang så stor, som da den blev ignoreret – både i tal og i forhold til det ventede (som følger vejret)?"""
    if not foer or f.forventet is None or foer.get("forventet") is None:
        return False
    a, b = abs(f.maalt - f.forventet), abs(foer["maalt"] - foer["forventet"])
    return a > 1.5 * b and a / max(1, abs(f.forventet)) > 1.5 * b / max(1, abs(foer["forventet"]))


def doem(data: dict, h: Historik, svar: Mapping[str, Fund | None | str], nu: datetime, hel: bool) -> list[tuple[dict, bool]]:
    """Reglernes svar → historikken. Giver de hændelser, der skal sendes en besked om: (hændelsen, er den overstået?)."""
    ud, i_dag, ok = [], dt_util.as_local(nu).date(), data.setdefault("ok", {})
    for k, f in svar.items():
        h_ = h.nyeste(OV + k)
        if isinstance(f, Fund):
            ok.pop(k, None)
            alvor, grundlag = f.alvor, f.grundlag
            start = date.fromisoformat(h_["perioder"][-1][0][:10] if h_ and aktiv(h_) else f.fra)
            samtidig = samtidige(data, start)
            if samtidig and not f.direkte:
                grundlag += f" Samtidig kom der {', '.join([t for l in samtidig.values() for t in l][:3])}."
                if i_dag - date.fromisoformat(max(samtidig)) <= timedelta(days=VARSEL_DAGE):
                    alvor = min(alvor, OBS, key=ALVOR.index)
            h_ = h.meld(OV + k, nu, begyndte=nu if f.fra >= i_dag.isoformat() else dt_util.start_of_local_day(date.fromisoformat(f.fra)), niveau="B",
                        kilde="beregning" if f.direkte else "statistik", omraade=f.omraade, enhed=f.enhed, alvor=alvor, titel=f.titel, grundlag=grundlag, goer=f.goer, aarsager=f.aarsager,
                        bekraeftet=f.bekraeftet, maalt={"hvad": f.hvad, "forventet": f.forventet, "maalt": f.maalt, "enhed": f.enhed_maal, "norm": f.norm})
            if frem := bool(g := h_["ignoreret"]) and vaerre(f, g.get("foer")):
                h_ |= {"ignoreret": None, "laest": False}  # (blevet klart værre, end da den blev ignoreret)
            if skal_sendes(h_, nu, frem):
                ud.append((h_, False))
        elif f is None and h_ is not None and aktiv(h_) and (hel or _straks(k)):
            if (dag := i_dag.isoformat()) not in (gode := ok.setdefault(k, [])):  # (nye valg i Konfigurer regner den samme dag om: den tæller én gang)
                gode.append(dag)
            # (er den kommet igen inden for få dage, skal den holde sig væk i to dage: ellers gav en streng, der falder ud hver eftermiddag, to beskeder om dagen)
            if _straks(k) and len(h_["perioder"]) == 1 or len(gode) >= 2:
                ok.pop(k)
                h.afslut(h_, nu)
                if normal_igen(h_):
                    ud.append((h_, True))
    if hel:
        for h_ in h.liste:  # målingen er fravalgt eller findes ikke mere: den kan aldrig blive bedømt igen
            if aktiv(h_) and h_["noegle"].startswith(OV) and h_["noegle"].removeprefix(OV) not in svar:
                h.afslut(h_, nu, "maales_ikke")
    return ud


def regn(data: dict, h: Historik, dagen: dict, i_dag: date, roller: set[str], hel: bool, **faste: Any) -> dict[str, Fund | None | str]:
    """Alle regler på de hele dage (én gang i døgnet) og de direkte på dagen i dag."""
    dage, svar = sorted(data["dage"].items()), {}
    if hel and dage:
        R = ramme(data, h, dage, i_dag, **faste)
        svar = afvigelser.alle(R, roller)
        data["ref"] |= {k: [v, i_dag.isoformat()] for k, v in R.ref.items() if data["ref"].get(k, [None])[0] != v}
    nu = afvigelser.alle(ramme(data, h, [*dage, (i_dag.isoformat(), dagen)], i_dag, **faste), roller, kun_direkte=True)
    # dagen i dag går forud for i går, når den kunne regnes (strengen er tilbage) – men netspændingen er først god efter en hel dag
    return svar | {k: v for k, v in nu.items() if isinstance(v, Fund) or k not in svar or v is None and _straks(k)}


def skal_sendes(h: Mapping, nu: datetime, frem: bool = False) -> bool:
    """`frem`: den var ignoreret og er lige kommet frem igen."""
    if ALVOR.index(h["alvor"]) < ALVOR.index(ADV) or h["ignoreret"] or h["fejlagtig"]:
        return False
    b = [x for x in h["beskeder"] if x.get("alvor")]
    if frem or not b or ALVOR.index(b[-1]["alvor"]) < ALVOR.index(h["alvor"]):
        return True
    sidst = b[-1].get("sidst") or b[-1]["t"]  # (er teksten præcis den samme, tæller historikken op i stedet for at skrive en linje mere)
    frist = IGEN_FEJL if h["alvor"] == DRIFTSFEJL and not h["beskeder"][-1].get("alvor") else IGEN
    return nu - dt_util.parse_datetime(sidst) > frist and h["perioder"][-1][0] > sidst


def normal_igen(h: Mapping) -> bool:
    """Skal brugeren have at vide, at den er overstået? Kun når den sidste besked var selve advarslen, og brugeren ikke har sagt, at den ikke gælder."""
    return bool(h["beskeder"] and h["beskeder"][-1].get("alvor")) and not h["ignoreret"] and not h["fejlagtig"]


def besked(h: Mapping, slut: bool) -> tuple[str, str]:
    if slut:
        return f"Normal igen: {h['titel']}", "Afvigelsen er ikke længere målt. Den ligger i historikken under Anlægstjek."
    m, t = h["maalt"] or {}, lambda x: afvigelser.dansk(x, 0 if float(x).is_integer() else 1)
    tal_ = f"{m['hvad']}: {t(m['maalt'])} {m['enhed']}" + (f" (normalt {t(m['forventet'])})" if m.get("forventet") is not None else "") + ".\n" if m else ""
    return f"Kontrollér: {h['titel']}", f"{tal_}{h['grundlag']}\n{h['goer']}\nWattlas har kun målt det og har ikke ændret noget. Se mere under Anlægstjek."


# --- dagens tal ---
def tabel(rows: Mapping[str, list], roller: Mapping[str, str]) -> dict[str, dict[int, tuple]]:
    """Home Assistants rækker → rolle → {time: (gennemsnit, laveste, højeste)}. En kWh-tæller bliver til timens gennemsnit i W. Springer den (nulstillet, ny måler),
    er timen ikke målt."""
    ud: dict[str, dict[int, tuple]] = {}
    for r, e in roller.items():
        x = {int(y["start"]): ((y["mean"], y.get("min"), y.get("max")) if y.get("mean") is not None else (y["change"] * 1000, None, None))
             for y in rows.get(e) or [] if y.get("mean") is not None or y.get("change") is not None and -1 <= y["change"] <= TAELLER_MAKS}
        if x:
            ud[r] = x
    return ud


def dagsplanens(L: Laeser, dag: str) -> dict[str, float]:
    """Det, planen ventede af dagen (skrevet kl. 23:50 aftenen før)."""
    rows = L.attr("sensor.wattlas_dagsplan", "forrige") if L.attr("sensor.wattlas_dagsplan", "forrige_dag") == dag else None
    try:
        r = [(x[0], float(x[1]), float(x[2]), float(x[3])) for x in rows or []]
        h = [(b[0] - a[0]) / 3600 for a, b in zip(r, r[1:])]
    except (TypeError, ValueError, IndexError):
        return {}
    if len(r) < 2 or not all(0 < x <= 1 for x in h) or sum(h) < 20:
        return {}
    h.append(h[-1])
    return {"prog_sol": round(sum(x[1] * t for x, t in zip(r, h)) / 1000, 1), "prog_hus": round(sum(x[2] * t for x, t in zip(r, h)) / 1000, 1),
            "prog_bat": round(sum(abs(x[2] - x[1] - x[3]) * t for x, t in zip(r, h)) / 1000, 1)}


class Vagt:
    def __init__(self, hass: HomeAssistant, lager: Store | None, data: Any) -> None:
        self.hass, self.lager = hass, lager
        self.data: dict = data if isinstance(data, dict) and isinstance(data.get("dage"), dict) else {"dage": {}}
        self.ladning, self.meldt, self.maalinger = Ladning(), {}, []
        self.i_gang = False

    @property
    def historik(self) -> Any:
        return self.hass.data.get(HISTORIK)

    @callback
    def gem(self) -> None:
        if self.lager is not None and opsaetning(self.hass) is not None:  # (fjernet imens: filen må ikke komme igen)
            self.lager.async_delay_save(lambda: self.data, 30)

    async def time(self, _nu: Any = None) -> None:
        """Hver time. En fejl her må aldrig nå andet end loggen."""
        if self.i_gang or self.hass.is_stopping or self.historik is None or opsaetning(self.hass) is None:
            return
        self.i_gang = True
        try:
            await self._time(dt_util.now())
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Wattlas: overvågningen kunne ikke regne. Den prøver igen om en time")
        finally:
            self.i_gang = False

    async def _time(self, nu: datetime) -> None:
        d, i_dag, i_gaar = self.data, nu.date(), nu.date() - timedelta(days=1)
        hel = nu.hour >= KL and d.get("regnet") != i_gaar.isoformat() or not d["dage"]
        if hel or not self.maalinger:
            alle = maalere.find(self.hass)
            med = await maalere.har_timetal(self.hass, {m.entitet for m in alle}, nu)
            self.maalinger = [m if m.grund or m.entitet in med else maalere.Maaling(m.rolle, m.entitet, m.navn, UDEN_TAL) for m in alle]
        # (en måling, der lige er holdt op med at melde, beholder sine regler: de svarer "kan ikke regnes", så en åben hændelse om den bliver stående)
        roller = {m.rolle: m.entitet for m in self.maalinger if not m.grund or m.grund == UDEN_TAL and d.get("roller", {}).get(m.rolle) == m.entitet}
        if not roller:
            return
        nye = {r for r, e in roller.items() if d.get("roller", {}).get(r) != e}
        if hel:
            sidst = max(d["dage"], default="")
            fra = i_dag - timedelta(days=HENT_DAGE) if nye or not sidst else min(i_gaar, max(date.fromisoformat(sidst) + timedelta(days=1), i_dag - timedelta(days=HENT_DAGE)))
            await self._maerker(i_gaar, nye, set(d.get("roller", {})) - set(roller))
            H = tabel(await maalere.hent(self.hass, roller.values(), dt_util.start_of_local_day(fra - timedelta(days=1))), roller)
            await self.hass.async_add_executor_job(self._dage, H, fra, i_dag)
            await self._vilkaar(fra, i_gaar)
            d |= {"roller": roller, "regnet": i_gaar.isoformat(), "dage": afvigelser.beskaer(d["dage"], i_dag)}
        else:
            H = tabel(await maalere.hent(self.hass, roller.values(), dt_util.start_of_local_day(i_gaar)), roller)
        dagen = await self.hass.async_add_executor_job(afvigelser.doegn, H, dt_util.start_of_local_day(i_dag), nu)
        svar = await self.hass.async_add_executor_job(self._regn, dagen, i_dag, roller, hel)
        o = self.historik
        foer = {h["id"]: h["sidst"] for h in o.h.liste}
        for h, slut in doem(d, o.h, svar, nu, hel):
            await self.send(h, slut, nu)
        nyt = {k: ["afvigelse", v.titel] if isinstance(v, Fund) else ["mangler", v] if v else ["ok", ""] for k, v in svar.items()}
        d["svar"] = nyt if hel else d.get("svar", {}) | nyt  # (gemmes: de daglige regler regnes først igen i morgen, og siden skal også passe efter en genstart)
        if hel:
            self.gem()
        if hel or foer != {h["id"]: h["sidst"] for h in o.h.liste}:  # (ellers blev hele historikken skrevet 24 gange i døgnet uden grund)
            o.aendret()

    def _dage(self, H: Mapping, fra: date, til: date) -> None:
        for n in range((til - fra).days):
            dag = fra + timedelta(days=n)
            r = afvigelser.doegn(H, dt_util.start_of_local_day(dag), dt_util.start_of_local_day(dag + timedelta(days=1)))
            if r:
                self.data["dage"][dag.isoformat()] = {**self.data["dage"].get(dag.isoformat(), {}), **r}

    def _regn(self, dagen: dict, i_dag: date, roller: Mapping[str, str], hel: bool) -> dict[str, Fund | None | str]:
        d, h = self.data, self.historik.h
        navne = {m.rolle.rsplit("_", 1)[0] if m.rolle[0] in "sb" and m.rolle[1:2].isdigit() else m.rolle: m.navn.split(", ")[0] for m in self.maalinger}
        navne |= {r: n for r, (_e, n) in maalere.FAELLES.items()}
        lader = {"lader"} if (opsaetning(self.hass) or {}).get("lader") else set()  # (fjernes laderen, lukkes dens hændelser som enhver anden måling, der er væk)
        # (en ladning i gang kan vise en fejl, men ikke at den er overstået: den kan komme senere i ladningen)
        return regn(d, h, dagen, i_dag, set(roller) | lader, hel, navne=navne, ladninger=[*d.get("ladninger", []), *([x] if (x := self.ladning.nu()) and (x["fald"] or x["afbrud"]) else [])],
                    kap_kwh=tal(Laeser(self.hass).st("number.wattlas_batteri_kwh"), 0))

    async def _maerker(self, dag: date, nye: set[str], vaek: set[str]) -> None:
        """Det, der kan forklare en ændring i tallene, gemmes med datoen."""
        d, L = self.data, Laeser(self.hass)
        nu = {"version": str((await async_get_integration(self.hass, DOMAIN)).version),
              "graenser": {k: L.st(f"number.wattlas_{k}") for t in ("batteri", "elnet") for k in TRIN[t]}}
        foer, tekster = d.get("vilkaar"), []
        if foer:
            if nu["version"] != foer["version"]:
                tekster.append(f"en ny version af Wattlas ({nu['version']})")
            if any(v != foer["graenser"].get(k) and v not in ("unknown", "unavailable") for k, v in nu["graenser"].items()):
                tekster.append("ændrede grænser i Wattlas")
            if d.get("roller") and (nye or vaek):
                tekster.append("nye eller fjernede målinger")
        d["vilkaar"] = nu
        if tekster:
            m = d.setdefault("maerker", {}).setdefault(dag.isoformat(), [])
            m += [t for t in tekster if t not in m]  # (fejler resten, prøves der igen om en time)

    async def _vilkaar(self, fra: date, til: date) -> None:
        """Ferie, egen styring og planens tal for de nye dage."""
        dage = self.data["dage"]
        if (x := dage.get(til.isoformat())) is not None:
            x |= dagsplanens(Laeser(self.hass), til.isoformat())
        if "recorder" not in self.hass.config.components:
            return
        hist = await selvtjek.eget(self.hass, min(11, (dt_util.now().date() - fra).days + 1))
        slut = dt_util.utcnow().timestamp()
        for navn, e in (("ferie", ["binary_sensor.wattlas_ferie"]), ("eget", list(selvtjek.EGET))):
            p = {"eget": selvtjek.perioder({k: v for k, v in hist.items() if k in e}, slut)}
            for n in range((til - fra).days + 1):
                dag = fra + timedelta(days=n)
                if (x := dage.get(dag.isoformat())) is not None and selvtjek.egen_styring(p, dt_util.start_of_local_day(dag).timestamp(), dt_util.start_of_local_day(dag + timedelta(days=1)).timestamp()):
                    x[navn] = 1

    async def send(self, h: dict, slut: bool, nu: datetime) -> None:
        if slut and Laeser(self.hass).st("switch.emhass_ui_recovery") != "on":
            return
        titel, tekst = besked(h, slut)
        self.historik.h.besked(h, nu, titel, tekst)
        if not slut:
            h["beskeder"][-1]["alvor"] = h["alvor"]
        try:
            await send_besked(self.hass, som_skabelon(titel), som_skabelon(tekst), f"wattlas_{h['noegle']}")
        except Exception:  # noqa: BLE001 (den står i historikken, og de næste skal også sendes)
            _LOGGER.exception("Wattlas: beskeden om %s kunne ikke sendes", h["titel"])

    @callback
    def lader(self, ev: Event) -> None:
        if ev.data.get("skygge"):
            return
        if x := self.ladning.tag(ev.data, dt_util.now()):
            self.data["ladninger"] = [*self.data.get("ladninger", []), x][-60:]
            self.gem()

    async def minut(self, _nu: Any = None) -> None:
        """Inverterens og batteriernes egne fejltekster."""
        if (o := self.historik) is None or self.hass.is_stopping:
            return
        nu, aendret, alle = dt_util.now(), False, maalere.fejltekster(self.hass)
        for h in o.h.liste:
            if aktiv(h) and h["noegle"].startswith(MELDT) and h["noegle"].removeprefix(MELDT) not in alle:
                o.h.afslut(h, nu, "maales_ikke")
                aendret = True
        for e in alle:
            s, h = self.hass.states.get(e), o.h.nyeste(MELDT + e)
            if s is None or s.state in ("unknown", "unavailable"):
                self.meldt.pop(e, None)  # (en inverter, der slukker om natten med en fejl på skærmen, har ikke haft den hele natten)
                continue
            tekst = maalere.fejl_nu(s)
            foer, siden = self.meldt.get(e, (None, nu))
            if bool(foer) != bool(tekst) or foer is None:
                siden = nu
            self.meldt[e] = (tekst, siden)
            if not tekst:
                if h is not None and aktiv(h) and nu - siden >= MELDT_OBS:
                    o.h.afslut(h, siden)
                    aendret = True
                continue
            if nu - siden < MELDT_OBS:
                continue
            alvor = ADV if nu - siden >= MELDT_ADV else OBS
            navn = str(s.attributes.get("friendly_name") or e)
            titel = f"{navn}: {tekst}"[:200]
            if h is not None and aktiv(h) and ALVOR.index(h["alvor"]) >= ALVOR.index(alvor) and h["titel"] == titel:  # (højere: uret begyndte forfra ved en genstart)
                continue
            h = o.h.meld(MELDT + e, nu, begyndte=siden, niveau="B", kilde="beregning", omraade="Inverter", enhed=navn, alvor=alvor, titel=titel,
                         grundlag="Teksten er udstyrets egen. Wattlas skriver den kun ned, når den har stået i 5 minutter, og siger til, når den har stået i en time.",
                         goer="Slå teksten op i udstyrets manual, eller spørg din installatør.")
            aendret = True
            if skal_sendes(h, nu) and not self.hass.states.is_state("binary_sensor.emhass_ui_inverterfejl", "on"):  # (den har sin egen besked)
                await self.send(h, False, nu)
        if aendret:
            o.aendret()

    def side(self) -> dict:
        """Til siden Hvad overvåges."""
        navne = {m.rolle.rsplit("_", 1)[0]: m.navn.split(", ")[0] for m in self.maalinger if m.rolle[0] in "sb" and m.rolle[1:2].isdigit()} | {r: n for r, (_e, n) in maalere.FAELLES.items()}

        def regel(k: str) -> str:
            if k in REGLER:
                return REGLER[k]
            del_, _, r = k.rpartition("_")
            return f"{navne.get(del_) or (f'Fase {del_[-1]}' if del_.startswith('fase') else del_)}: {REGLER.get(r, r)}"
        return {"maalinger": [{"navn": m.navn, "entitet": m.entitet, "grund": m.grund} for m in self.maalinger],
                "regler": [{"navn": regel(k), "status": s, "tekst": t} for k, (s, t) in self.data.get("svar", {}).items()],
                "fejltekster": len(maalere.fejltekster(self.hass)), "dage": len(self.data["dage"]), "regnet": self.data.get("regnet"),
                "maerker": [[k, v] for k, v in sorted(self.data.get("maerker", {}).items())][-10:], "gemmes": self.lager is not None}


@callback
def forfra(hass: HomeAssistant) -> None:
    """Valgene i Konfigurer er ændret: målingerne findes igen, og i går regnes om med det samme."""
    if (v := hass.data.get(VAGT)) is not None:
        v.maalinger = []
        v.data.pop("regnet", None)
        hass.async_create_task(v.time(), "wattlas_overvaagning")


async def opret(hass: HomeAssistant) -> CALLBACK_TYPE:
    """Fejler noget her, kører resten af Wattlas videre uden overvågning (kerne.py)."""
    lager: Store | None = Store(hass, 1, OVERVAAGNING_LAGER)
    try:
        data = await lager.async_load()
    except Exception:  # noqa: BLE001 (fx en fil fra en nyere version: den overskrives aldrig)
        _LOGGER.exception("Wattlas: overvågningens tal kunne ikke læses. De bliver ikke gemt, før Home Assistant er genstartet")
        lager = data = None
    v = hass.data[VAGT] = Vagt(hass, lager, data)

    async def _side(_call: ServiceCall) -> dict:
        return v.side()
    hass.services.async_register(DOMAIN, "overvaagning", _side, schema=vol.Schema({}), supports_response=SupportsResponse.ONLY)
    return efter_start(hass, (), lambda: [async_call_later(hass, 120, v.time), async_track_time_change(hass, v.time, minute=7, second=0),
                                          async_track_time_interval(hass, v.minut, timedelta(minutes=1), cancel_on_shutdown=True), hass.bus.async_listen("wattlas_lader", v.lader)])


async def fjern(hass: HomeAssistant) -> None:
    v = hass.data.get(VAGT)
    if v is not None:
        v.data.clear()
        v.data["dage"] = {}
    await (v and v.lager or Store(hass, 1, OVERVAAGNING_LAGER)).async_remove()
