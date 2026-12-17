"""1.1.11: den valgfri AI. Det eneste sted i Wattlas, der spørger en AI – knappen, den planlagte og den ekstra analyse går alle herigennem. Fra, til brugeren vælger den.
Wattlas sender timetal (ai_tekst.py), AI'en peger på noget, og Wattlas regner efter (ai_kontrol.py). Det, der ikke holder, bliver smidt væk. Resten står i historikken,
og Wattlas regner selv videre på det hver dag uden at spørge igen.
Modulet kan ikke styre noget: det kalder kun ai_task.generate_data, som ikke har et felt til værktøjer, og intet i styringen kender det (tests/test_ai_overvaagning.py)."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import ai_kontrol, ai_tekst, maalere, opsaetning
from .ai_kontrol import Dom, Paastand
from .const import ADV, AI_ENTITET as AI, AI_LAGER, ALVOR, DOMAIN, INFO, OBS
from .haendelser import AI as NOEGLE, OV, aktiv
from .overvaagning import KL, MELDT, REGLER, VAGT, VARSEL_DAGE, haendelsens_dage, normal_igen, samtidige, skal_sendes, tabel, vaerre
from .udloesere import efter_start

_LOGGER = logging.getLogger(__name__)
AI_VAGT, KOERER = f"{DOMAIN}_ai", f"{DOMAIN}_ai_koerer"  # hass.data
TIT = {"fra": 0, "manuel": 0, "ugentlig": 1, "daglig": 7, "to_daglige": 14}  # analyser om ugen
STANDARD = {"tit": "manuel", "ekstra": False, "maks": 1, "omfang": "normal"}
VENT_S = 180                       # en lokal model kan være længe om at svare
MIN_DAGE = 14                      # så mange dage med timetal, før der er noget at sammenligne med
HENT_DAGE = 60
MED_I_DAG = 20                     # fra denne time er dagen i dag med (ellers har den anden af to daglige analyser de samme tal som den første)
PAUSE, MAKS_PAUSE = timedelta(hours=11), timedelta(days=6, hours=23)  # efter en fejl, fordoblet for hver fejl i træk (lidt under 12 timer og en uge: næste planlagte tid skal kunne nås)
NORMALE = 2                        # så mange dage i træk uden afvigelsen, før den er overstået
AFBRUDT = "Afbrudt, før svaret kom."
INFO_IGEN = timedelta(days=30)     # så tit højst står det samme ubekræftede fund i historikken
# målingen → de af Wattlas' egne regler, der handler om det samme
REGEL = {"vp": ("varmepumpe",), "last": ("grundforbrug",), "tab": ("inverter_tab",), "inv_t": ("inverter_varme",), "sol": ("sol_samlet",),
         **{f"l{n}_v": (f"fase{n}_", "faser") for n in (1, 2, 3)}}
OMRAADE = {"s": "Solceller", "b": "Batteri", "l": "Elnet"}


# --- hvornår ---
def _tider(tit: str, dag: date, spred: int, tz: Any) -> list[datetime]:
    """De planlagte tider på en dag. `spred` (0–179 minutter fra kl. 9) er forskellig fra anlæg til anlæg, så de ikke alle spørger på samme tid."""
    n = TIT[tit]
    if not n or n == 1 and dag.weekday() != spred % 7:
        return []
    return [datetime.combine(dag, time(h + spred // 60, spred % 60), tz) for h in ((9, 21) if n == 14 else (9,))]


def sidste_tid(tit: str, nu: datetime, spred: int) -> datetime | None:
    return max((t for i in range(8) for t in _tider(tit, nu.date() - timedelta(days=i), spred, nu.tzinfo) if t <= nu), default=None)


def naeste_tid(tit: str, nu: datetime, spred: int, tidligst: datetime | None = None) -> datetime | None:
    fra = max(nu, tidligst or nu)
    return min((t for i in range(16) for t in _tider(tit, nu.date() + timedelta(days=i), spred, nu.tzinfo) if t > nu and t >= fra), default=None)


def skal(d: Mapping, valg: Mapping, nu: datetime, nye: set[str], spred: int) -> str:
    """"planlagt", "ekstra" eller "" (nej). Har Home Assistant været slukket i en uge, er det stadig kun én analyse."""
    tidligst = datetime.fromisoformat(d["tidligst"]) if d.get("tidligst") else nu
    if valg["tit"] == "fra" or nu < tidligst:
        return ""
    t = sidste_tid(valg["tit"], nu, spred)
    if t is not None and t > datetime.fromisoformat(d["tid"]) and (not d.get("tidligst") or t >= tidligst):  # (en tid, der faldt i pausen, er sprunget over)
        return "planlagt"
    i_dag, n = d.get("ekstra") or ["", 0]
    return "ekstra" if valg["ekstra"] and nye - set(d.get("set") or []) and (n if i_dag == nu.date().isoformat() else 0) < valg["maks"] else ""


def taeller(d: dict, nu: datetime, art: str) -> None:
    """Et kald mere. Skrives, før der spørges."""
    i_dag = nu.date().isoformat()
    d["kald"] = {k: v for k, v in d.get("kald", {}).items() if k[:7] == i_dag[:7]}
    d["kald"][i_dag] = d["kald"].get(i_dag, 0) + 1
    if art == "ekstra":
        a, n = d.get("ekstra") or ["", 0]
        d["ekstra"] = [i_dag, n + 1 if a == i_dag else 1]


# --- hvad Wattlas allerede ved ---
def _samme(h: Mapping, rolle: str) -> bool:
    """Handler hændelsen om den måling?"""
    k = h["noegle"]
    if not k.startswith(OV):
        return k == NOEGLE + rolle
    del_ = rolle.split("_", 1)[0]
    egne = (f"{del_}_", "batteri_") if rolle[0] == "b" and rolle[1:2].isdigit() else REGEL.get(rolle, (f"{del_}_",) if rolle[1:2].isdigit() else ())
    return bool(egne) and k.removeprefix(OV).startswith(egne)


def kendt(h: Mapping, navn: Mapping[str, str]) -> str:
    """En hændelse som tekst til AI'en. Kun Wattlas' egne ord: ikke enhedernes navne og ikke det, brugeren selv har skrevet."""
    k = h["noegle"]
    siden = dt_util.as_local(datetime.fromisoformat(h["perioder"][-1][0]))
    if k.startswith(MELDT):
        tekst = "Udstyret viser selv en fejltekst"
    elif k.startswith(OV):
        del_, _, regel = k.removeprefix(OV).rpartition("_")
        hvad = next((n.split(", ")[0] for r, n in navn.items() if r.startswith(del_ + "_")), f"Fase {del_[-1]}" if del_.startswith("fase") else "") if del_ else ""
        tekst = REGLER.get(k.removeprefix(OV)) or f"{hvad or h['omraade']}: {REGLER.get(regel, 'afviger fra det normale')}"
    elif k.startswith("tjek_"):
        tekst = f"{h['titel']}: {h['grundlag']}"
    else:
        tekst = h["titel"]
    return f"{tekst} (siden {siden.day}/{siden.month})"


def valgt(hass: HomeAssistant) -> str | None:
    s = hass.states.get(AI)
    return s.state if s is not None and s.state.startswith("ai_task.") else None


class AiVagt:
    def __init__(self, hass: HomeAssistant, lager: Store | None, data: Any) -> None:
        self.hass, self.lager = hass, lager
        self.d: dict = data if isinstance(data, dict) else {}
        for k, std in (("aabne", {}), ("kald", {}), ("set", []), ("fejl", 0)):
            if not isinstance(self.d.get(k), type(std)):
                self.d[k] = std
        if not isinstance(t := self.d.get("tid"), str) or dt_util.parse_datetime(t) is None:
            self.forfra()

    # --- valgene ---
    @property
    def valg(self) -> dict:
        x, e = {**STANDARD, **((opsaetning(self.hass) or {}).get("ai") or {})}, next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
        return x if valgt(self.hass) and x["tit"] in TIT and not (e and e.disabled_by) else {**x, "tit": "fra"}  # (deaktiveret: urene lever til næste genstart)

    @property
    def spred(self) -> int:
        e = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
        return int(hashlib.sha256((e.entry_id if e else "").encode()).hexdigest(), 16) % 180

    @callback
    def forfra(self) -> None:
        """Nye valg: en tid, der allerede er passeret, gælder ikke, og en pause efter fejl hørte til det forrige valg."""
        self.d |= {"tid": dt_util.now().isoformat(), "fejl": 0, "tidligst": None}

    async def gem(self) -> None:
        if self.lager is not None and opsaetning(self.hass) is not None:  # (fjernet imens: filen må ikke komme igen)
            await self.lager.async_save(self.d)

    # --- hver 10. minut ---
    async def se_efter(self, _nu: Any = None) -> None:
        """En fejl her må aldrig nå andet end loggen."""
        v = self.hass.data.get(VAGT)
        if v is None or v.i_gang or v.historik is None or self.hass.is_stopping or opsaetning(self.hass) is None or self.hass.data.get(KOERER):
            return
        try:
            nu = dt_util.now()
            if datetime.fromisoformat(self.d["tid"]) > nu or (t := self.d.get("tidligst")) and datetime.fromisoformat(t) > nu + MAKS_PAUSE:  # (uret har stået frem: ellers ventes der, til den tid kommer)
                self.forfra()
            if self.d["aabne"] and nu.hour >= KL and self.d.get("regnet") != nu.date().isoformat():
                await self.regn_videre(nu)
            # (kan tælleren ikke gemmes, spørges der kun, når brugeren trykker)
            if self.lager is not None and (art := skal(self.d, self.valg, nu, self.nye(), self.spred)):
                await self.spoerg(art)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Wattlas: AI-delen af overvågningen fejlede. Resten af Wattlas mærker det ikke")

    def nye(self) -> set[str]:
        """De væsentlige afvigelser, der er i gang (Wattlas' egne, aldrig AI'ens). Bliver den alvorligere, er den ny."""
        return {f"{h['id']}:{h['alvor']}" for h in self.meldt() if h["kilde"] != "ai" and not h["ignoreret"] and not h["fejlagtig"] and ALVOR.index(h["alvor"]) >= ALVOR.index(ADV)}

    def meldt(self) -> list[dict]:
        """Alle afvigelser, der er i gang."""
        return [h for h in self.hass.data[VAGT].historik.h.liste if aktiv(h) and h["niveau"] == "B"]

    # --- tallene ---
    async def timer(self, nu: datetime, fra: date | None = None) -> dict[str, dict[int, tuple]]:
        """`fra`: den dag, det ældste åbne fund begyndte. Det normale før den skal stadig med om et halvt år."""
        # shortcut: et fund, der står åbent i et år, henter et år (ca. 40 MB med 30 målinger, mens der regnes). Bliver det for meget på en lille maskine, så gem dagstal
        roller, slut = self.hass.data[VAGT].data.get("roller") or {}, dt_util.as_timestamp(nu) - 3600
        rows = await maalere.hent(self.hass, roller.values(), dt_util.start_of_local_day(min(fra or nu.date(), nu.date()) - timedelta(days=HENT_DAGE)))
        # (har brugeren sagt, at en ændring er med vilje, begynder sammenligningen dér)
        siden = {r: max((dt_util.start_of_local_day(date.fromisoformat(h["siden"])).timestamp() for h in self.hass.data[VAGT].historik.h.liste if h.get("siden") and _samme(h, r)), default=0)
                 for r in roller}

        def skaer() -> dict[str, dict[int, tuple]]:  # (i en tråd: det kan være 300.000 rækker. Timen, der er i gang, er ikke målt færdig)
            H = {r: {t: x for t, x in y.items() if siden[r] <= t <= slut} for r, y in tabel(rows, roller).items()}
            return {r: y for r, y in H.items() if y}
        return await self.hass.async_add_executor_job(skaer)

    def ikke(self, rolle: str) -> set[str]:
        """Dage, der ikke må tælle som normale: ferie, egen styring og overståede afvigelser i den samme måling."""
        v, i_dag = self.hass.data[VAGT], dt_util.now().date()
        ud = {d for d, x in v.data["dage"].items() if x.get("ferie") or x.get("eget")}
        return ud.union(*(haendelsens_dage(h, i_dag) for h in v.historik.h.liste if not aktiv(h) and h["alvor"] != INFO and not h["fejlagtig"] and not h.get("siden") and _samme(h, rolle)))

    def _doem(self, H: Mapping, p: Paastand, i_dag: date, ikke: set[str], fra: str = "") -> Dom:
        dom = ai_kontrol.doem(H, p, dt_util.start_of_local_day, ikke, fra=fra)
        if dom.alvor == ADV and (m := samtidige(self.hass.data[VAGT].data, date.fromisoformat(dom.fra))) and i_dag - date.fromisoformat(max(m)) <= timedelta(days=VARSEL_DAGE):
            return ai_kontrol.doem(H, p, dt_util.start_of_local_day, ikke, ", ".join([t for x in m.values() for t in x][:3]), fra)
        return dom

    def _forbered(self, H: dict, nu: datetime, omfang: str, ikke: Mapping[str, set[str]]) -> tuple[str, str, date]:
        """(teksten, aftrykket af tallene, den sidste dag)."""
        v, sidste = self.hass.data[VAGT], nu.date() if nu.hour >= MED_I_DAG else nu.date() - timedelta(days=1)
        navn, i_gang = ai_tekst.navne(H), self.meldt()
        meldt = {r for r in H if any(_samme(h, r) for h in i_gang)}
        stoerste = ai_kontrol.stoerste(H, sidste, dt_util.start_of_local_day, ikke, meldt)
        graense = (nu.date() - timedelta(days=ai_tekst.DAGE[omfang])).isoformat()
        ur = {d.isoformat(): ["uret blev stillet en time, så solen ses på et andet klokkeslæt"] for i in range(ai_tekst.DAGE[omfang]) for d in [sidste - timedelta(days=i)]
              if dt_util.start_of_local_day(d).utcoffset() != dt_util.start_of_local_day(d + timedelta(days=1)).utcoffset()}
        m = v.data.get("maerker", {})
        aendret = [f"{int(d[8:])}/{int(d[5:7])}: {', '.join([*m.get(d, []), *ur.get(d, [])])}" for d in sorted({*m, *ur}) if d >= graense]
        tekst = ai_tekst.opgave(H, sidste, dt_util.start_of_local_day, omfang, [kendt(h, navn) for h in i_gang], aendret, stoerste)
        return tekst, hashlib.sha256(repr(sorted((r, sorted(x.items())) for r, x in H.items())).encode()).hexdigest(), sidste

    async def forbered(self, nu: datetime) -> tuple[dict, str, str, date] | None:
        H = await self.timer(nu)
        if len({dt_util.as_local(dt_util.utc_from_timestamp(t)).date() for r in ("last", "net", "bat") for t in H.get(r, ())}) < MIN_DAGE:
            return None
        ikke = {r: self.ikke(r) for r in H}
        return H, *(await self.hass.async_add_executor_job(self._forbered, H, nu, self.valg["omfang"], ikke))

    # --- analysen ---
    async def spoerg(self, art: str) -> None:
        """Én analyse. `art`: tryk, planlagt eller ekstra. Kun én ad gangen."""
        ai = valgt(self.hass)
        if self.hass.data.get(KOERER) or ai is None or self.valg["tit"] == "fra" or (v := self.hass.data.get(VAGT)) is None or v.historik is None:
            return
        self.hass.data[KOERER] = True
        try:
            await self._spoerg(art, ai, dt_util.now())
        finally:
            self.hass.data[KOERER] = False

    async def _spoerg(self, art: str, ai: str, nu: datetime) -> None:
        d, ud = self.d, {"t": nu.isoformat(timespec="seconds"), "art": art, "ai": ai, "fejl": "", "forklaring": "", "fund": [], "forkastet": 0, "spoerg": ""}
        if art == "planlagt":
            d["tid"] = nu.isoformat()
        liste = self.hass.data[VAGT].historik.h.liste
        foer, d["set"] = d["set"], sorted(x for x in {*d["set"], *self.nye()} if x.rsplit(":", 1)[0] in {h["id"] for h in liste})  # (er afvigelsen med i denne analyse, udløser den ikke en ekstra)
        gaelder = lambda: opsaetning(self.hass) is not None and valgt(self.hass) == ai and self.valg["tit"] != "fra"  # noqa: E731 (fjernet, slået fra eller en anden AI valgt, mens den svarede)
        if (x := await self.forbered(nu)) is None:
            d["sidst"] = ud | {"fejl": f"Der skal mindst {MIN_DAGE} dage med timetal til."}
            return await self.gem()
        H, tekst, aftryk, sidste = x
        if art != "tryk" and aftryk == d.get("aftryk"):
            return await self.gem()  # (ingen nye tal)
        try:
            if (s := self.hass.states.get(ai)) is None or s.state == "unavailable":
                raise RuntimeError("findes ikke eller er utilgængelig")
            taeller(d, nu, art)
            ud["spoerg"] = tekst
            d["sidst"] = ud | {"fejl": AFBRUDT}
            await self.gem()  # (før der spørges: en genstart midt i det må ikke give et kald mere)
            if art != "tryk" and ((await self.lager.async_load() or {}).get("kald") or {}) != d["kald"]:  # (Home Assistant skriver kun en skrivefejl i loggen, fx når disken er fuld)
                ud |= {"fejl": "Antallet af kald kunne ikke gemmes på disken. Wattlas spørger ikke selv, før det kan.", "spoerg": ""}
                d["kald"][nu.date().isoformat()] -= 1
                raise RuntimeError("antallet af kald kunne ikke gemmes, så der blev ikke spurgt")
            async with asyncio.timeout(VENT_S):
                svar = (await self.hass.services.async_call("ai_task", "generate_data", {"entity_id": ai, "task_name": "Wattlas anlægstjek", "instructions": tekst,
                                                            "structure": ai_tekst.felter(H, sidste, bool(self.meldt()))}, blocking=True, return_response=True))["data"]
            if not isinstance(svar, Mapping) or "maaling_1" not in svar:
                raise ValueError("svaret mangler felter")
        except Exception as e:  # noqa: BLE001 (en AI-integration kan fejle på alle måder – siden skal vise det, og intet andet må mærke det)
            _LOGGER.warning("Wattlas: analysen med %s lykkedes ikke: %s", ai, str(e) or type(e).__name__)
            if not gaelder():
                return
            d["set"] = foer  # (den afvigelse, der skulle ses på, er ikke blevet det)
            d["fejl"] += 1
            d["tidligst"] = (nu + min(PAUSE * 2 ** min(d["fejl"] - 1, 10), MAKS_PAUSE)).isoformat()
            d["sidst"] = ud | {"fejl": ud["fejl"] or "AI'en svarede ikke brugbart."}
            return await self.gem()
        if not gaelder():
            return
        d |= {"fejl": 0, "tidligst": None, "aftryk": aftryk}
        fund = [(ai_kontrol.med_nabo(H, p), ord_) for p, ord_ in ai_tekst.laes(svar, H, sidste)]  # (titel, tal og dom skal handle om det samme)
        domme = await self.hass.async_add_executor_job(lambda: [self._doem(H, p, nu.date(), i) for (p, _), i in zip(fund, [self.ikke(p.rolle) for p, _ in fund])])
        navn = ai_tekst.navne(H)
        for (p, ord_), dom in zip(fund, domme):
            if any(aktiv(h) and _samme(h, p.rolle) for h in self.hass.data[VAGT].historik.h.liste):
                continue  # (allerede meldt: hverken nyt eller smidt væk)
            ud["forkastet"] += dom.alvor is None
            if dom.alvor is not None:
                ud["fund"].append({"titel": ai_tekst.titel(p, navn), "alvor": dom.alvor, "hvorfor": dom.hvorfor, "tekst": ord_})
                await self._meld(p, dom, navn, nu, {"tekst": ord_, "ai": ai, "t": ud["t"]})
        d["sidst"] = ud | {"forklaring": ai_tekst.bud(svar.get("forklaring"))}
        await self.gem()
        self.hass.data[VAGT].historik.aendret()

    async def _meld(self, p: Paastand, dom: Dom, navn: Mapping[str, str], nu: datetime, ai: dict) -> None:
        """Et fund i historikken. Titel og tal er Wattlas' egne; AI'ens gæt på årsagen står for sig selv."""
        v, k = self.hass.data[VAGT], NOEGLE + p.rolle
        o = v.historik.h
        felter = {"niveau": "B", "kilde": "ai", "omraade": OMRAADE.get(p.rolle[0], "Anlægget") if p.rolle[1:2].isdigit() else "Anlægget", "enhed": navn[p.rolle].split(", ")[0], "alvor": dom.alvor,
                  "titel": ai_tekst.titel(p, navn), "bekraeftet": False, "ai": ai}
        if dom.alvor == INFO:
            if (h := o.nyeste(k)) is None or nu - datetime.fromisoformat(h["sidst"]) > INFO_IGEN:
                o.meld(k, nu, engangs=True, **felter, grundlag=f"AI'en pegede på det, men Wattlas kan ikke regne det efter. {dom.hvorfor}")
            return
        m = samtidige(v.data, date.fromisoformat(dom.fra))
        foer = (x["grundlag"], x["maalt"]) if (x := o.nyeste(k)) is not None and aktiv(x) and ALVOR.index(dom.alvor) < ALVOR.index(x["alvor"]) else None
        h = o.meld(k, nu, begyndte=dt_util.start_of_local_day(date.fromisoformat(dom.fra)), **felter,
                   grundlag=f"{ai_tekst.saetning(p, dom, navn)}. {dom.hvorfor}" + (f" Samtidig kom der {', '.join([t for x in m.values() for t in x][:3])}." if m and dom.alvor == ADV else ""),
                   goer="Se efter, om noget er ændret hos dig: skygge, brug, vejr eller indstillinger. Bliver det ved, så vis tallene til din installatør.",
                   maalt={"hvad": navn[p.rolle], "forventet": dom.forventet, "maalt": dom.maalt, "enhed": "" if p.mod else ai_tekst.ENHED[ai_kontrol.slags(p.rolle)]})
        h["bekraeftet"] = h["alvor"] == ADV  # (alvoren falder ikke, så længe hændelsen er i gang)
        if foer:  # (… og så skal grundlaget heller ikke sige, at der mangler dage)
            h["grundlag"], h["maalt"] = foer
        if (g := h["ignoreret"]) and vaerre(dom, g.get("foer")):
            h |= {"ignoreret": None, "laest": False}
        self.d["aabne"][k] = {"rolle": p.rolle, "fra_kl": p.fra_kl, "til_kl": p.til_kl, "retning": p.retning, "mod": p.mod, "uret": p.uret or max(p.dage), "fra": dom.fra, "ok": 0}
        if skal_sendes(h, nu):
            await v.send(h, False, nu)

    async def regn_videre(self, nu: datetime) -> None:
        """Hver dag: de åbne fund regnes igen på den nye dag, med den samme sammenligning som før. Der spørges ikke."""
        v, i_gaar, aabne = self.hass.data[VAGT], nu.date() - timedelta(days=1), self.d["aabne"]
        o = v.historik.h
        for k in list(aabne):  # (afsluttet af brugeren, markeret som fejlagtig, eller Wattlas' egen regel har meldt det samme siden)
            h = o.nyeste(k)
            if h is None or not aktiv(h) or h["fejlagtig"] or any(aktiv(x) and x["noegle"] != k and _samme(x, aabne[k]["rolle"]) for x in o.liste):
                if h is not None:
                    o.afslut(h, nu)
                del aabne[k]
            elif (roller := v.data.get("roller")) and not {aabne[k]["rolle"], aabne[k]["mod"] or aabne[k]["rolle"]} <= set(roller):  # (fravalgt eller fjernet – ikke bare uden tal i dag)
                o.afslut(h, nu, "maales_ikke")
                del aabne[k]
        self.d["regnet"] = nu.date().isoformat()
        if not aabne or not (H := await self.timer(nu, date.fromisoformat(min(x["fra"] for x in aabne.values())))):
            await self.gem()
            return v.historik.aendret()
        navn = ai_tekst.navne(H)
        for k, x in list(aabne.items()):
            h, ikke = o.nyeste(k), self.ikke(x["rolle"])
            p = Paastand(x["rolle"], x["fra_kl"], x["til_kl"], x["retning"], (i_gaar.isoformat(),), x["mod"], x.get("uret") or x["fra"])
            svar = await self.hass.async_add_executor_job(ai_kontrol.ses, H, p, dt_util.start_of_local_day, ikke, x["fra"])
            if svar is None:
                continue  # (kan ikke regnes den dag: det er ikke overstået)
            if svar:
                dom = await self.hass.async_add_executor_job(self._doem, H, p, nu.date(), ikke, x["fra"])
                x["ok"] = 0
                if dom.alvor in (OBS, ADV):
                    await self._meld(p, dom, navn, nu, h["ai"])
                    aabne[k]["fra"] = x["fra"]  # (sammenligningen må ikke rykke sig: fejlen skal ikke blive det nye normale)
                continue
            x["ok"] += 1
            if x["ok"] >= NORMALE:
                del aabne[k]
                o.afslut(h, nu)
                if normal_igen(h):
                    await v.send(h, True, nu)
        await self.gem()
        v.historik.aendret()

    # --- siden ---
    async def side(self, vis: bool) -> dict:
        """Til siden Anlægstjek. `vis`: lav også den tekst, der ville blive sendt nu."""
        nu, d, valg, ai = dt_util.now(), self.d, self.valg, valgt(self.hass)
        kald, i_dag, i_gang = d["kald"], nu.date().isoformat(), bool(self.hass.data.get(KOERER))
        naeste = naeste_tid(valg["tit"], nu, self.spred, dt_util.parse_datetime(d.get("tidligst") or "")) if ai and self.lager else None
        ud = {"til": valg["tit"] != "fra", **{k: valg[k] for k in STANDARD}, "ai": (s.attributes.get("friendly_name") or ai) if ai and (s := self.hass.states.get(ai)) else ai or "",
              "i_gang": i_gang, "sidst": s | {"fejl": "Venter på svar."} if i_gang and (s := d.get("sidst")) and s["fejl"] == AFBRUDT else d.get("sidst"), "naeste": naeste and naeste.isoformat(timespec="minutes"), "fejl": d["fejl"], "i_dag": kald.get(i_dag, 0),
              "maaned": sum(n for k, n in kald.items() if k[:7] == i_dag[:7]), "gemmes": self.lager is not None}
        if vis and ai and self.hass.data.get(VAGT) is not None:
            x = await self.forbered(nu)
            ud["tekst"] = x[1] if x else f"Der skal mindst {MIN_DAGE} dage med timetal til, før der er noget at sende."
        return ud


@callback
def forfra(hass: HomeAssistant) -> None:
    """Valgene i Konfigurer er ændret."""
    if (a := hass.data.get(AI_VAGT)) is not None:
        a.forfra()
        hass.async_create_task(a.gem(), "wattlas_ai_valg")


async def opret(hass: HomeAssistant) -> CALLBACK_TYPE:
    lager: Store | None = Store(hass, 1, AI_LAGER)
    try:
        data = await lager.async_load()
    except Exception:  # noqa: BLE001 (som overvaagning.opret: filen overskrives ikke, og uden en tæller spørges der kun på tryk)
        _LOGGER.exception("Wattlas: AI-delens tal kunne ikke læses. Den spørger kun, når du trykker, indtil Home Assistant er genstartet")
        lager = data = None
    a = hass.data[AI_VAGT] = AiVagt(hass, lager, data)

    async def _side(call: ServiceCall) -> dict:
        return await a.side(call.data["vis"])

    async def _spoerg(_call: ServiceCall) -> None:  # knappen på siden Anlægstjek
        await a.spoerg("tryk")
    hass.services.async_register(DOMAIN, "spoerg_ai", _spoerg)
    hass.services.async_register(DOMAIN, "ai_status", _side, schema=vol.Schema({vol.Optional("vis", default=False): bool}), supports_response=SupportsResponse.ONLY)
    return efter_start(hass, (), lambda: [async_track_time_interval(hass, a.se_efter, timedelta(minutes=10), cancel_on_shutdown=True)])


async def fjern(hass: HomeAssistant) -> None:
    a = hass.data.get(AI_VAGT)
    if a is not None:
        a.__init__(hass, a.lager, None)  # (tilføjes Wattlas igen uden en genstart, begynder den forfra)
    await (a and a.lager or Store(hass, 1, AI_LAGER)).async_remove()
