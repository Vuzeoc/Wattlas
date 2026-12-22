"""1.1.11: den varige historik over alt, Wattlas har sagt eller lagt mærke til (siden Anlægstjek). Den lytter og gemmer – intet i styringen kender den,
og en fejl her kan hverken stoppe en besked eller nå styringen (tests/test_haendelser.py holder øje med begge dele).
Kilder: Home Assistants beskeder med et id fra BESKEDER, signalet BESKED_SENDT fra wattlas.besked (dér kan id'et mangle), Wattlas' reparationer og
Anlægstjek. Den samme besked ad begge veje er én (120 s). Samme problem = samme hændelse. Den er overstået, når det, der udløste den, er væk i SLUT_S – ikke når en besked swipes væk.
Beskeder, der sendes, mens resten af Wattlas ikke kan indlæses (kun nødstoppet kører), kommer ikke med."""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import persistent_notification as pn
from homeassistant.core import Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from . import opsaetning
from .anlaegstjek import HAENDELSE as TJEK_KOERT
from .anlaegstjek import TJEK
from .const import ADV, ALVOR, BESKED_SENDT, DOMAIN, DRIFTSFEJL, HAENDELSER_LAGER, INFO, OBS
from .kontrol import FEJL as OPSTARTSFEJL
from .kontrol import STYRING
from .selvtjek import NORMALE_DAGE, SELVTJEK, TJEKSIDEN, VARSEL_DAGE, aaben
from .statusbeskeder import FORBINDELSE, PROBLEMER, SOC, staar_stadig
from .strompris import Beskrivelse, Laeser, tal

_LOGGER = logging.getLogger(__name__)
HISTORIK = f"{DOMAIN}_haendelser_historik"  # hass.data
AENDRET, SENSOR = f"{DOMAIN}_haendelser", "sensor.wattlas_haendelser"
MAANEDER = "number.wattlas_historik_maaneder"
GENAABN = timedelta(days=7)   # vender et problem tilbage inden for den tid, er det den samme hændelse
SLUT_S = 300                  # så længe skal årsagen være væk, før hændelsen er overstået (også værn mod blink lige efter en genstart)
PLAN_S = 1200                 # planens beskeder sendes igen ved hver plan (5 min), så længe de gælder: overstået, når der er lavet planer så længe uden
MAKS_BESKEDER, MAKS_PERIODER, MAKS_TEKST, MAKS_NOTE = 50, 100, 4000, 500

PLAN, REP, OV, AI = "plan", "rep_", "ov_", "ai_"  # (ov_: overvågningens egne, ai_: det, en AI har peget på, og Wattlas har regnet efter – de lukker dem selv)
# besked (tag/id) → (nøgle, område, alvor, hvad der viser, at den er overstået). En entitet: (navn, tilstanden, når alt er godt) · PLAN · None = en enkelt besked
_P = {f"binary_sensor.emhass_ui_{n}": (omr, alvor) for n, omr, alvor in (
    ("planfejl", "Plan og priser", DRIFTSFEJL), ("spaerre", "Styring", ADV), ("datafejl", "Målinger", DRIFTSFEJL), ("netbelastning", "Elnet", ADV),
    ("temperatur", "Batteri", ADV), ("inverterfejl", "Inverter", DRIFTSFEJL), ("lav_soc", "Batteri", ADV), ("indstillingsfejl", "Styring", ADV),
    ("lader_ikke", "Batteri", DRIFTSFEJL), ("styrekanalfejl", "Styring", DRIFTSFEJL), ("fase_advarsel", "Elnet", ADV), ("elmaaler_fejl", "Målinger", DRIFTSFEJL),
    ("ikke_givet_tilbage", "Inverter", DRIFTSFEJL), ("fase_frossen", "Målinger", DRIFTSFEJL), ("batterirum_kold", "Batteri", ADV), ("selvtjek", "Batteri", ADV),
    ("soc_afvigelse", "Batteri", ADV))}
_tag = lambda e: e.split(".", 1)[1]  # noqa: E731
BESKEDER: dict[str, tuple[str, str, str, Any]] = {
    **{_tag(e): (_tag(e), *_P[e], (e, "off")) for e in (*PROBLEMER, SOC)},
    "emhass_soc_afvigelse": (_tag(SOC), *_P[SOC], (SOC, "off")),
    "deye_forbindelse": ("deye_forbindelse", "Inverter", DRIFTSFEJL, (FORBINDELSE, "on")),
    "emhass_opstart": ("emhass_opstart", "Styring", DRIFTSFEJL, (OPSTARTSFEJL, "off")),
    "emhass_opstartsfejl": ("emhass_opstart", "Styring", DRIFTSFEJL, (OPSTARTSFEJL, "off")),
    "emhass_planfejl": ("emhass_planfejl", "Plan og priser", INFO, PLAN),  # (bliver det ved, kommer advarslen emhass_ui_planfejl)
    "wattlas_forbruger_udeladt": ("wattlas_forbruger_udeladt", "Fleksible forbrugere", INFO, PLAN),
    "wattlas_storm_droppet": ("wattlas_storm_droppet", "Plan og priser", INFO, PLAN),
    "wattlas_batterisalg": (REP + "batterisalg_ud", "Batteri", DRIFTSFEJL, REP),
    "wattlas_styring_fra": (REP + "styring_fra_nedgradering", "Styring", ADV, REP),
    "wattlas_skygge": ("wattlas_skygge", "Styring", ADV, (STYRING, "on")),
    "wattlas_storm_tilsidesat": ("wattlas_storm_tilsidesat", "Styring", INFO, None),
    "wattlas_tarif": ("wattlas_tarif", "Plan og priser", INFO, None),
    "wattlas_ugerapport": ("wattlas_ugerapport", "Rapport", INFO, None),
    "emhass_ui_test": ("emhass_ui_test", "Rapport", INFO, None),
    "wattlas_lader": ("wattlas_lader", "Elbil og lader", ADV, None),
    "wattlas_varmtvand": ("wattlas_varmtvand", "Varmt vand", ADV, None),
    "wattlas_noedstop": ("wattlas_noedstop", "Styring", DRIFTSFEJL, None),
    "wattlas_reguleringsvagt": ("wattlas_reguleringsvagt", "Styring", DRIFTSFEJL, None),
}
REPARATIONER = {
    "deaktiveret_tjek": ("Inverter", DRIFTSFEJL), "priser_dobbelt": ("Plan og priser", ADV), "anden_styring": ("Styring", ADV),
    "batterisalg_ind": ("Batteri", ADV), "batterisalg_ud": ("Batteri", DRIFTSFEJL), "batterisalg_loft": ("Batteri", ADV), "batterisalg_salgsloft": ("Batteri", ADV),
    "batterisalg_fremmed": ("Inverter", DRIFTSFEJL), "lader_stopper_ikke": ("Elbil og lader", DRIFTSFEJL), "lader_over_graense": ("Elbil og lader", DRIFTSFEJL),
    "lader_udenfor": ("Elbil og lader", ADV), "lader_ikke_proevet": ("Elbil og lader", ADV), "lader_svarer_ikke": ("Elbil og lader", DRIFTSFEJL),
    "lader_tavs": ("Elbil og lader", DRIFTSFEJL),
    "tarif_fejl": ("Plan og priser", ADV), "noegle_mangler": ("Plan og priser", DRIFTSFEJL), "opdatering_fejlede": ("Styring", DRIFTSFEJL),
    "nedgradering": ("Styring", ADV), "styring_fra_nedgradering": ("Styring", ADV), "packages_linje": ("Styring", INFO)}
UDEN = ("genstart", "fjernet", "fjernet_tjek")  # (trin i en opdatering eller fjernelse, ikke hændelser på anlægget)
FUND = {"maaling": ("Målinger", OBS), "hul": ("Målinger", OBS), "batteritab": ("Batteri", OBS), "reserve": ("Batteri", INFO), "solsalg": ("Solceller", INFO),
        "forbrug": ("Husets forbrug", INFO)}


def _tid(x: Any) -> datetime | None:
    d = dt_util.parse_datetime(x) if isinstance(x, str) else None
    return d if d is not None and d.tzinfo is not None else None


_iso = lambda t: dt_util.as_local(t).isoformat(timespec="seconds")  # noqa: E731


def aktiv(h: Mapping) -> bool:
    return h["perioder"][-1][1] is None


def status(h: Mapping) -> str:
    """Sikkerheden (niveau A) kan ikke ignoreres væk: den står som aktiv, så længe den er det."""
    return "overstaaet" if not aktiv(h) else "ignoreret" if h["niveau"] != "A" and (h["ignoreret"] or h["fejlagtig"]) else "aktiv"


TOM = {"niveau": "A", "omraade": "", "enhed": "", "titel": "", "kilde": "beregning", "alvor": INFO, "sidst": "", "maalt": None, "grundlag": "", "goer": "", "ai": None,
       "aarsager": [], "bekraeftet": True, "laest": False, "kendt": "", "ignoreret": None, "fejlagtig": None, "beskeder": [], "udeladt": 0, "afsluttet_af": ""}


def _ny(**felter: Any) -> dict:
    return {**{k: v.copy() if isinstance(v, list) else v for k, v in TOM.items()}, **felter}


def _gyldig(h: Any) -> bool:
    return (isinstance(h, dict) and all(isinstance(h.get(k), str) and h[k] for k in ("id", "noegle")) and isinstance(p := h.get("perioder"), list) and bool(p)
            and all(isinstance(x, list) and len(x) == 2 and _tid(x[0]) is not None and (x[1] is None or _tid(x[1]) is not None) for x in p)
            and all(isinstance(h.get(k, v), dict | None if v is None else type(v)) for k, v in TOM.items()) and isinstance(h.get("fra", []), list)
            and h.get("alvor", INFO) in ALVOR and all(isinstance(b, dict) and _tid(b.get("t")) is not None and all(isinstance(b.get(k), str) for k in ("titel", "tekst"))
                                                      for b in h.get("beskeder", [])))


class Historik:
    """Hændelserne, ældste først. Rene funktioner på en liste – tiden kommer udefra."""

    def __init__(self, gemt: Any = None) -> None:
        liste = gemt.get("liste") if isinstance(gemt, Mapping) else None
        self.liste: list[dict] = [_ny(**h) for h in liste or [] if _gyldig(h)] if isinstance(liste, list) else []
        self.hel = gemt is None or isinstance(liste, list) and len(self.liste) == len(liste)  # (falsk: noget i filen kunne ikke læses)

    def nyeste(self, noegle: str) -> dict | None:
        return next((h for h in reversed(self.liste) if h["noegle"] == noegle), None)

    def meld(self, noegle: str, nu: datetime, engangs: bool = False, begyndte: datetime | None = None, **felter: Any) -> dict:
        """Problemet findes nu: den samme hændelse, når den er i gang eller sluttede for under 7 dage siden, ellers en ny. Alvoren kan kun stige undervejs.
        `begyndte`: overvågningen ser først et problem, når det har stået på et stykke tid."""
        h, begyndte = self.nyeste(noegle), min(begyndte or nu, nu)
        if h is not None and not engangs and aktiv(h):
            felter["alvor"] = max(felter.get("alvor", INFO), h["alvor"], key=ALVOR.index)
            h["laest"] = h["laest"] and felter["alvor"] == h["alvor"]
        elif h is not None and not engangs and not h.get("siden") and nu - _tid(h["perioder"][-1][1]) <= GENAABN:  # (efter "med vilje" er det en ny ting)
            h["perioder"].append([_iso(max(begyndte, _tid(h["perioder"][-1][1]))), None])
            del h["perioder"][1:-(MAKS_PERIODER - 1)]  # (den første bliver: "set første gang")
            h["laest"], h["afsluttet_af"] = False, ""
        else:
            h = _ny(id=uuid4().hex[:12], noegle=noegle, perioder=[[_iso(begyndte), _iso(nu) if engangs else None]])
            self.liste.append(h)
        h.update(felter, sidst=_iso(nu))
        return h

    def besked(self, h: dict, nu: datetime, titel: str, tekst: str) -> None:
        """Den oprindelige tekst. Sendes præcis den samme igen, tælles der op (planens beskeder kommer hvert 5. minut)."""
        b, ny = h["beskeder"], {"t": _iso(nu), "titel": titel[:MAKS_TEKST], "tekst": tekst[:MAKS_TEKST]}
        if b and (b[-1]["titel"], b[-1]["tekst"]) == (ny["titel"], ny["tekst"]):
            if nu - _tid(b[-1].get("sidst") or b[-1]["t"]) > timedelta(seconds=120):  # (den kommer ad to veje: én besked)
                b[-1] |= {"n": b[-1].get("n", 1) + 1, "sidst": ny["t"]}
            return
        b.append(ny)
        if len(b) > MAKS_BESKEDER:
            del b[1]
            h["udeladt"] += 1

    def afslut(self, h: dict, nu: datetime, af: str = "") -> None:
        if aktiv(h):
            h["perioder"][-1][1] = h["sidst"] = _iso(nu)
            h["afsluttet_af"] = af

    def ryd(self, nu: datetime, maaneder: float) -> int:
        """Kun overståede hændelser kan blive for gamle."""
        foer, graense = len(self.liste), nu - timedelta(days=max(12.0, maaneder) * 30.44)
        self.liste = [h for h in self.liste if aktiv(h) or _tid(h["perioder"][-1][1]) >= graense]
        return foer - len(self.liste)

    def valg(self, id_: str, handling: str, tekst: str, nu: datetime) -> None:
        """Brugerens valg om én hændelse. ValueError = kan ikke lade sig gøre."""
        if handling == "alle_laest":
            for h in self.liste:
                h["laest"] = True
            return
        if (h := next((x for x in self.liste if x["id"] == id_), None)) is None:
            raise ValueError("Hændelsen findes ikke.")
        if handling == "ignorer" and h["niveau"] == "A":
            raise ValueError("En sikkerhedsbesked kan ikke ignoreres. Den forsvinder, når årsagen er væk.")
        maerke = {"t": _iso(nu), "tekst": tekst[:MAKS_NOTE].strip()}
        if handling == "med_vilje":  # (det nye bliver det normale fra den dag, det begyndte: overvaagning.py læser `siden`)
            if not h["noegle"].startswith((OV, AI)):
                raise ValueError("Det kan kun siges om en afvigelse fra det normale.")
            if h["noegle"].startswith(OV) and (h["maalt"] or {}).get("norm") is None:  # (fx netspændingen: der er ikke et normalt at flytte)
                raise ValueError("Den bliver ikke målt mod det normale her. Ignorér den, eller markér den som fejlagtig.")
            h |= {"kendt": maerke["tekst"] or "Ændret med vilje", "siden": h["perioder"][-1][0][:10], "laest": True}
            self.afslut(h, nu, "dig")
            return
        h |= {"laest": {"laest": True}, "ulaest": {"laest": False}, "aarsag": {"kendt": maerke["tekst"]}, "ignorer": {"ignoreret": maerke | {"foer": h["maalt"]}},
              "ignorer_ikke": {"ignoreret": None}, "fejlagtig": {"fejlagtig": maerke}, "fejlagtig_ikke": {"fejlagtig": None}}[handling]


def overstaaet(hass: HomeAssistant, L: Laeser, h: Mapping, slut: Any) -> bool:
    """Er det, der udløste hændelsen, væk lige nu? En måling, der ikke svarer, er ikke et ja."""
    if h["noegle"].startswith(REP):
        i = ir.async_get(hass).async_get_issue(DOMAIN, h["noegle"].removeprefix(REP))
        return i is None or not i.active
    if slut == PLAN:
        return tal(L.attr("datetime.emhass_plan_tid", "timestamp"), 0) >= _tid(h["sidst"]).timestamp() + PLAN_S
    if not isinstance(slut, tuple):  # (Anlægstjekkets fund afsluttes af tjekket selv)
        return False
    e, godt = slut
    return (L.st(e) == godt and not (e.startswith("binary_sensor.emhass_ui_") and staar_stadig(L, e))
            and not (e == SELVTJEK and aaben(L.attr(TJEKSIDEN, "tidligere")) is not None))


_SLUT = {noegle: slut for noegle, _, _, slut in BESKEDER.values()}
_SLAGS = {_tag(SELVTJEK): {"niveau": "B", "kilde": "statistik"}}  # (selvtjekket sammenligner med de seneste uger; resten er direkte målinger og regler)


class Overvaager:
    """Historikken koblet på Home Assistant."""

    def __init__(self, hass: HomeAssistant, lager: Store | None, gemt: Any) -> None:
        self.hass, self.lager, self.h, self.vaek = hass, lager, Historik(gemt), {}

    @callback
    def aendret(self) -> None:
        if self.lager is not None and opsaetning(self.hass) is not None:  # (fjernet imens: filen må ikke komme igen)
            self.lager.async_delay_save(lambda: {"liste": self.h.liste}, 10)
        self.hass.bus.async_fire(AENDRET, self.kort())

    def kort(self) -> dict:
        nu = [h for h in reversed(self.h.liste) if status(h) == "aktiv"]
        return {"aktive": len(nu), "liste": [{"id": h["id"], "titel": h["titel"][:120], "alvor": h["alvor"], "omraade": h["omraade"], "fra": h["perioder"][-1][0]}
                                             for h in sorted(nu, key=lambda h: -ALVOR.index(h["alvor"]))[:15]],
                "ulaeste": sum(not h["laest"] for h in self.h.liste), "i_alt": len(self.h.liste), "gemmes": self.lager is not None, "t": dt_util.utcnow().timestamp()}

    @callback
    def besked(self, tag: Any, titel: Any, tekst: Any) -> None:
        if (slags := BESKEDER.get(str(tag))) is None:  # (brugerens egen brug af wattlas.besked)
            return
        noegle, omraade, alvor, slut = slags
        nu, titel, tekst = dt_util.utcnow(), str(titel or ""), str(tekst or "")
        navn = titel.removeprefix("Kontrollér: ").removeprefix("Normal igen: ")
        h = self.h.nyeste(noegle)
        igen = slut not in (None, PLAN) and overstaaet(self.hass, Laeser(self.hass), {"noegle": noegle, "sidst": _iso(nu)}, slut)  # "Normal igen"
        if slut is None:
            if h is None or nu - _tid(h["sidst"]) > timedelta(seconds=120):  # (den samme besked kan komme ad begge veje)
                h = self.h.meld(noegle, nu, engangs=True, omraade=omraade, alvor=alvor, titel=titel)
        elif not igen:
            h = self.h.meld(noegle, nu, omraade=omraade, alvor=alvor, titel=navn, **_SLAGS.get(noegle, {}))
        elif h is None or not aktiv(h) and nu - _tid(h["perioder"][-1][1]) > GENAABN:  # (så kort, at den var væk, før beskeden blev sendt)
            h = self.h.meld(noegle, nu, omraade=omraade, alvor=alvor, titel=navn, **_SLAGS.get(noegle, {}))
        self.h.besked(h, nu, titel, tekst)
        self.aendret()

    @callback
    def direkte(self, slags: pn.UpdateType, beskeder: Mapping[str, Mapping]) -> None:
        if slags in (pn.UpdateType.ADDED, pn.UpdateType.UPDATED):
            for i, b in beskeder.items():
                self.besked(i, b.get("title"), b.get("message"))

    async def reparation(self, id_: str) -> None:
        """En af Wattlas' reparationer er kommet. Teksten er den, brugeren ser (på Home Assistants sprog)."""
        i = ir.async_get(self.hass).async_get_issue(DOMAIN, id_)
        if i is None or not i.active or id_ not in REPARATIONER:
            return
        k = f"component.{DOMAIN}.issues.{i.translation_key}."
        try:
            t = await async_get_translations(self.hass, self.hass.config.language, "issues", {DOMAIN})
        except Exception:  # noqa: BLE001 (hændelsen skal med, også når teksten ikke kan hentes)
            t = {}
        titel, tekst = t.get(k + "title", id_), t.get(k + "description", "")
        for n, v in (i.translation_placeholders or {}).items():
            titel, tekst = titel.replace(f"{{{n}}}", str(v)), tekst.replace(f"{{{n}}}", str(v))
        nu, (omraade, alvor), h = dt_util.utcnow(), REPARATIONER[id_], self.h.nyeste(REP + id_)
        if h and aktiv(h) and any((b["titel"], b["tekst"]) == (titel, tekst) for b in h["beskeder"]):  # (fx ignoreret i Home Assistant: ikke en ny besked)
            return
        self.h.besked(self.h.meld(REP + id_, nu, omraade=omraade, alvor=alvor, titel=titel), nu, titel, tekst)
        self.aendret()

    @callback
    def reparationer(self, ev: Event) -> None:
        if ev.data.get("domain") == DOMAIN and ev.data.get("action") != "remove":
            self.hass.async_create_task(self.reparation(ev.data["issue_id"]), "wattlas_haendelse_reparation")

    @callback
    def tjek(self, d: Mapping, nu: datetime | None = None) -> None:
        """Anlægstjekkets fund og selvtjekkets hændelser (`tidligere`: selvtjekket regner stadig på sin egen hukommelse – her står en kopi, der ikke glemmes)."""
        nu, fund = nu or dt_util.utcnow(), {x["id"]: x for x in d.get("fund") or [] if x["id"] in FUND}
        for id_, x in fund.items():
            omraade, alvor = FUND[id_]
            self.h.meld(f"tjek_{id_}", nu, niveau="B", kilde="statistik", omraade=omraade, alvor=alvor, titel=x["titel"], grundlag=x["tekst"], goer=x["goer"])
        regnet = {x["navn"] for x in d.get("tjek") or [] if x["status"] != "mangler"}
        navne = dict(TJEK)
        for id_ in FUND:
            h = self.h.nyeste(f"tjek_{id_}")
            if h and aktiv(h) and id_ not in fund and navne["maaling" if id_ == "hul" else id_] in regnet:  # (kunne det ikke regnes, er det ikke overstået)
                self.h.afslut(h, nu)
        for x in reversed(d.get("tidligere") or []):
            self._selvtjek(x, nu)
        self.h.ryd(nu, tal(Laeser(self.hass).st(MAANEDER), 12))
        self.aendret()

    def _selvtjek(self, x: Mapping, nu: datetime) -> None:
        tz, noegle = dt_util.get_default_time_zone(), _tag(SELVTJEK)
        fra = datetime.fromisoformat(x["fra"]).replace(tzinfo=tz)
        slut = datetime.fromisoformat(x["til"]).replace(tzinfo=tz) + timedelta(days=1)
        h = next((y for y in self.h.liste if y["noegle"] == noegle and x["fra"] in y.get("fra", [])), None)
        if h is None and x["normale"] < NORMALE_DAGE and (n := self.h.nyeste(noegle)) and aktiv(n):  # beskeden kom kl. 08.15, fem minutter før tjekket
            h = n
            h["perioder"][-1][0] = min(h["perioder"][-1][0], _iso(fra), key=_tid)
            h["fra"] = [*h.get("fra", []), x["fra"]]
        if h is None:
            h = _ny(id=uuid4().hex[:12], noegle=noegle, omraade=_P[SELVTJEK][0], alvor=OBS, titel="Batteriet får for lidt strøm", fra=[x["fra"]], perioder=[[_iso(fra), None]],
                    **_SLAGS[noegle])
            self.h.liste.append(h)
            self.h.liste.sort(key=lambda y: _tid(y["perioder"][0][0]))
        if x["fra"] != h["fra"][-1] or not aktiv(h):
            return
        if x["dage"] >= VARSEL_DAGE:
            h["alvor"] = ADV
        h |= {"sidst": _iso(min(slut, nu)), "maalt": {"hvad": "Batteriets højeste niveau", "forventet": x["normalt"], "maalt": x["hoejest"], "enhed": "%"},
              "grundlag": f"{x['dage']} {'dag' if x['dage'] == 1 else 'dage'}, hvor batteriet manglede strøm, sammenlignet med de 14 gode dage før."
                          + (" Regnet bagud med dine indstillinger, som de er nu. Wattlas ved ikke, hvordan batteriet blev styret dengang." if x.get("bagud") else "")
                          + (f" Den er overstået efter 2 dage med normal ladning ({x['normale']} indtil nu)." if x["normale"] < NORMALE_DAGE else ""),
              "aarsager": ["En strømafbrydelse", "Noget, du selv har ændret", "En fejl ved inverteren eller batteriet"]}
        if x["normale"] >= NORMALE_DAGE and (x.get("valgt") or not h["beskeder"]):  # (har den sendt en besked, slutter den sammen med advarslen: afstem)
            self.h.afslut(h, nu if x.get("valgt") else min(slut, nu), "dig" if x.get("valgt") else "")

    @callback
    def afstem(self, _nu: Any = None) -> None:
        """Hvert minut: er årsagen væk – også efter en genstart, og når "Normal igen" er slået fra?"""
        L, nu, slut = Laeser(self.hass), dt_util.utcnow(), False
        for h in self.h.liste:
            if not aktiv(h) or not overstaaet(self.hass, L, h, _SLUT.get(h["noegle"])):
                self.vaek.pop(h["id"], None)
            elif nu - (siden := self.vaek.setdefault(h["id"], nu)) >= timedelta(seconds=SLUT_S):
                self.h.afslut(h, siden)
                slut = True
        if slut:
            self.aendret()


async def _hent(hass: HomeAssistant) -> Overvaager:
    """Lageret. Kan filen ikke læses, overskrives den aldrig: ødelagt JSON lægger Home Assistant selv til side, noget uventet i filen gemmes i en kopi, og ved
    enhver anden fejl (fx en fil fra en nyere version) kører historikken uden at gemme."""
    lager = Store(hass, 1, HAENDELSER_LAGER)
    try:
        gemt = await lager.async_load()
        o = Overvaager(hass, lager, gemt)
        if not o.h.hel:
            _LOGGER.error("Wattlas: noget i historikken kunne ikke læses. Den oprindelige er gemt som %s_ulaeselig", HAENDELSER_LAGER)
            await Store(hass, 1, f"{HAENDELSER_LAGER}_ulaeselig").async_save(gemt)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas: historikken kunne ikke læses. Den bliver ikke gemt, før Home Assistant er genstartet")
        o = Overvaager(hass, None, None)
    return o


HANDLINGER = ("laest", "ulaest", "alle_laest", "aarsag", "ignorer", "ignorer_ikke", "fejlagtig", "fejlagtig_ikke", "med_vilje")


async def opret(hass: HomeAssistant) -> Callable[[], None]:
    """Fejler noget her, kører resten af Wattlas videre uden historik (kerne.py venter kun på, at filen er læst)."""
    o = hass.data[HISTORIK] = await _hent(hass)

    async def _haendelser(_call: ServiceCall) -> dict:
        return {"haendelser": [{**h, "status": status(h)} for h in reversed(o.h.liste)]}

    async def _haendelse(call: ServiceCall) -> None:
        try:
            o.h.valg(call.data.get("id", ""), call.data["handling"], call.data.get("tekst", ""), dt_util.utcnow())
        except ValueError as e:
            raise ServiceValidationError(str(e)) from e
        o.aendret()
    hass.services.async_register(DOMAIN, "haendelser", _haendelser, schema=vol.Schema({}), supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "haendelse", _haendelse, schema=vol.Schema({
        vol.Required("handling"): vol.In(HANDLINGER), vol.Optional("id"): cv.string, vol.Optional("tekst"): cv.string}))

    @callback
    def startet(_hass: HomeAssistant) -> None:
        for (dom, id_) in list(ir.async_get(hass).issues):  # (kom, før der blev lyttet)
            if dom == DOMAIN and ((h := o.h.nyeste(REP + id_)) is None or not aktiv(h)):
                hass.async_create_task(o.reparation(id_), "wattlas_haendelse_reparation")
        if (s := hass.states.get(TJEKSIDEN)) is not None:
            o.tjek(s.attributes, _tid(s.state))
        o.aendret()
    af = [async_dispatcher_connect(hass, BESKED_SENDT, o.besked), pn.async_register_callback(hass, o.direkte),
          hass.bus.async_listen(ir.EVENT_REPAIRS_ISSUE_REGISTRY_UPDATED, o.reparationer), hass.bus.async_listen(TJEK_KOERT, callback(lambda ev: o.tjek(ev.data))),
          async_track_time_interval(hass, o.afstem, timedelta(minutes=1), cancel_on_shutdown=True), async_at_started(hass, startet)]
    return lambda: [f() for f in af] and None


async def fjern(hass: HomeAssistant) -> None:
    """Wattlas er fjernet: historikken med."""
    o = hass.data.get(HISTORIK)
    if o is not None:
        o.h.liste.clear()
    await (o and o.lager or Store(hass, 1, HAENDELSER_LAGER)).async_remove()  # (den levende: den kan have en skrivning på vej)
    await Store(hass, 1, f"{HAENDELSER_LAGER}_ulaeselig").async_remove()


def gemt_sensor(d: Mapping, _L, _forrige=None):
    return d["aktive"], {k: v for k, v in d.items() if k != "aktive"}, True


SENSORER = (Beskrivelse("wattlas_haendelser", "Wattlas aktive hændelser", "mdi:history", gemt_sensor, (), enhed=None, haendelse=AENDRET),)
