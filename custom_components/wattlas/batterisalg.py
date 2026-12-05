"""Salg fra batteriet på Deye via Solarman (1.1.0, eksperimentel, standard fra). Kontrakten: wattlas-src/port/KONTRAKT_batterisalg_deye.md.

Målt i december 2026 på en rigtig Deye (nat, ingen sol): arbejdstilstanden "Export First" + det aktive programs SOC og effekt sælger fra batteriet
(effekten styrer salget; Solar sell og grid_max_export gør ikke), og "Zero Export To CT" stopper det inden for 60 s. Husets måling er
upålidelig under salget. IKKE målt (antaget): at Deye stopper ved programmets SOC (a), om effekten er eksport eller afladning (b), og
opførslen med sol (c). Derfor (invarianternes numre):
1. I Export First er alle seks programmer sikre: det aktive = planens mål og afladning, de andre effekt 0 og SOC ≥ nuværende.
2. Ind: programmerne skrives og læses tilbage før tilstanden. Ud: tilstanden skrives og læses tilbage før noget program – `ud()` kaldes
   først i reguleringen, selvforbruget, ved nedlukning og efter start; stubbens plan (noedstop_plan.deye) afspiller tilstanden først.
3. Brugerens egen tilstand huskes før første skrivning (aldrig "Export First"); "givet tilbage" kræver, at Wattlas ikke længere sælger (AKTIV fra).
4. Ind og ud bekræftes på målt effekt inden for TJEK_S – ellers ud, reparation og et nyt forsøg tidligst efter OPHOLD_S.
5. Ud med det samme ved alt andet end et planlagt salg med friske tal (`grund`): ukendt = ud.
6. Skrives kun ved ændring; et nyt salg tidligst OPHOLD_S efter det sidste stop (et stop er altid straks).
7. AKTIV står, til ud er bekræftet på målt effekt: soloverskuds-læserne (varmtvand, laderen) tolker ikke eksporten som sol (`saelger`).
8. Kun med indstillingen til og kun på kanaler, hvor arbejdstilstanden er målt (mellemled.WORK_MODE).
"""
from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import restore_state

from . import indstilling, mellemled
from .strompris import Laeser, tal

_LOGGER = logging.getLogger(__name__)
DOMAIN = "wattlas"
EF = "Export First"
STANDARD = "Zero Export To CT"  # brugerens tilstand, når den ikke kendes (egen_plan uden gemte tal; målt som udgangspunkt 4/12)
INDSTILLING = "switch.wattlas_batterisalg"            # brugerens valg (standard fra)
AKTIV = "switch.wattlas_batterisalg_aktiv"            # Wattlas kan have sat Export First – slukkes først, når ud er bekræftet på målt effekt
BRUGERENS = "text.wattlas_batterisalg_brugerens"      # brugerens egen arbejdstilstand (husket før første skrivning)
NET, BATT, PV, SOC = ("sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_battery_output_w_power", "sensor.emhass_solproduktion_samlet",
                      "sensor.emhass_m_battery_soc")
DATA = f"{DOMAIN}_batterisalg"  # hass.data: {"ind_t", "bekraeftet", "ud_t", "stop_t", "eff_t", "per", "genstart", "laas"}
IND, UD = "batterisalg_ind", "batterisalg_ud"  # reparationerne: Export First gav intet salg / salget stopper ikke
TJEK_S = 60      # ind og ud bekræftes på målt effekt inden for så mange sekunder (målt: < 30–60 s)
OPHOLD_S = 300   # mindst 5 min uden salg mellem to salg
MARGEN_W = 300   # eksport fra batteriet under dette tæller ikke som salg (målestøj, tab)
REGULER_S = 60   # effekten rettes efter den målte eksport højst hvert minut
VENT_S = 15      # tilstandens tilbagelæsning (Solarman: straks)
SPAERRET = ("", "unknown", "unavailable")


def entitet(hass: HomeAssistant) -> str | None:
    """Inverterens arbejdstilstand (select) – eller None: kanalen kan ikke sælge fra batteriet (inv. 8)."""
    from . import opsaetning
    d = opsaetning(hass)
    return mellemled.work_mode(d) if d else None


def kan(hass: HomeAssistant) -> bool:
    """Kanalen kan sælge: arbejdstilstanden findes og har "Export First"."""
    e = entitet(hass)
    s = hass.states.get(e) if e else None
    return s is not None and EF in (s.attributes.get("options") or [])


def tilladt(L: Laeser) -> bool:
    """Planen må sælge fra batteriet (set_nodischarge_to_grid: False): indstillingen er til, og kanalen kan (inv. 8)."""
    return L.st(INDSTILLING) == "on" and kan(L.hass)


def saelger(hass: HomeAssistant) -> bool:
    """Wattlas sælger (eller er ikke bekræftet ude): flaget – eller, hvis flaget er tabt eller slået fra udefra, inverteren står i Export First,
    og brugerens egen tilstand er husket (så er Export First Wattlas'). Eksporten er så ikke soloverskud (inv. 7), og der må ikke skrives
    standardværdier i programmerne, før tilstanden er ude (inv. 1/2)."""
    if hass.states.is_state(AKTIV, "on"):
        return True
    wm = entitet(hass)
    b = hass.states.get(BRUGERENS)
    return bool(wm) and hass.states.is_state(wm, EF) and b is not None and b.state not in (*SPAERRET, EF)


def _ceil5(x: float) -> int:
    return int(min(100, max(5, math.ceil(x / 5) * 5)))


def maal_soc(L: Laeser, v: dict) -> int:
    """Det aktive programs SOC: planens mål, mindst reserven – rundet OP til hele 5 % (sælger hellere for lidt end for meget)."""
    return _ceil5(max(tal(v["maal"], 100), tal(L.st("number.wattlas_reserve"), 100)))


def _eksport_fra_batteri(L: Laeser) -> float | None:
    """W ud på nettet ud over solen – højst det, batteriet afgiver (husets måling bruges ikke: upålidelig under salg). None = ukendt."""
    net, b, pv = tal(L.st(NET)), tal(L.st(BATT)), tal(L.st(PV))
    if net is None or b is None or pv is None or not all(map(math.isfinite, (net, b, pv))):
        return None
    return min(b, -net - max(0.0, pv))


def grund(L: Laeser, v: dict) -> str | None:
    """None = planen sælger fra batteriet nu, og alt er kendt og inden for grænserne; ellers hvorfor ikke (= straks ud, inv. 5 og 8)."""
    from .noedstop_plan import noedstop_aktiv
    st = L.st
    if st(INDSTILLING) != "on":
        return "slået fra"
    if not kan(L.hass):
        return "kanalen kan ikke"
    if noedstop_aktiv(L.hass) or st("switch.wattlas_skygge") != "off" or st("switch.emhass_styring_aktiv") != "on" \
            or st("switch.emhass_har_overtaget") != "on":
        return "Wattlas styrer ikke"
    # planen frisk = under 12 min gammel (som "Frisk") – også lige efter et halvtimeskift, hvor den endnu hedder "Reserve", til den næste er
    # regnet (ellers stoppede hvert salg ved hver halve time og hvilede 5 min; VM 5/12). En ældre reserveplan sælger ikke
    sel = v.get("selected") or {}
    if not v.get("drift_ok") or sel.get("mode") not in ("Frisk", "Reserve") or not tal(sel.get("age"), 1e9) < 720:
        return "plan, målinger eller styrekanal ikke friske"
    if v.get("ts") != "ingen" or (v.get("storm") or {}).get("paa") or v.get("elbil") or v.get("fuld_aktiv") or v.get("fuld_hvile"):
        return "tilsidesat (regel, storm, elbil eller fuldladning)"
    pris = tal(st("sensor.emhass_ui_salgspris"))
    if pris is None or not pris > 0:
        return "salgsprisen er ikke positiv"
    if st("binary_sensor.wattlas_solsalg_stoppet") != "off" or st("sensor.wattlas_aktiv_regel") == "solsalg_stop":
        return "solsalget er stoppet"
    soc, net, pv = tal(st(SOC)), tal(st(NET)), tal(st(PV))
    if soc is None or net is None or pv is None or _eksport_fra_batteri(L) is None:
        return "måling mangler"
    if not soc > maal_soc(L, v) + 1:
        return "batteriet er ved planens mål eller reserven"
    pb, pn = tal(v.get("p_batt")), tal(v.get("p_net"))
    if pb is None or pn is None or not (pb > 150 and -pn > max(0.0, pv) + 150):  # (afladning, og eksport ud over solen)
        return "planen sælger ikke fra batteriet nu"
    maks = tal(st("number.wattlas_maks_eksport_w"))
    if maks is None or not maks > 0 or -net > maks:
        return "eksportloftet"
    if not min(pb, maks, tal(st("number.wattlas_maks_afladeeffekt_w"), 0)) >= 100:
        return "afladeeffekten er under 100 W"
    if net > MARGEN_W and saelger(L.hass) and _d(L.hass).get("bekraeftet"):  # (før salget kan huset købe – det er ikke salgets import; VM 5/12)
        return "salget giver import"
    g = tal(st("number.wattlas_fase_graense_a"))
    for i in (1, 2, 3):
        p, u = tal(st(f"sensor.emhass_m_external_ct_w_l{i}")), tal(st(f"sensor.emhass_m_grid_current_v_l{i}"))
        if g is None or not g > 0 or p is None or u is None or p > g * u:
            return "fasegrænsen"
    return None


def programmer(L: Laeser, per: int, soc_maal: int, effekt: int) -> dict[str, float]:
    """De værdier, der skal stå i Export First (inv. 1) – de andre fem først (sikre), så det aktive. Uændrede tal skrives ikke (skriv_tal)."""
    soc = tal(L.st(SOC), 100)
    ud: dict[str, float] = {}
    for i in range(1, 7):
        if i != per:
            ud[f"number.wattlas_program_{i}_power"] = 0
            if not tal(L.st(f"number.wattlas_program_{i}_soc"), -1) >= soc:
                ud[f"number.wattlas_program_{i}_soc"] = _ceil5(soc)
    ud[f"number.wattlas_program_{per}_soc"] = soc_maal
    ud[f"number.wattlas_program_{per}_power"] = effekt
    return ud


def sikre(L: Laeser, per: int | None, soc_maal: int | None = None, effekt: int | None = None) -> bool:
    """Alle seks programmer er sikre i Export First (læst tilbage): de andre effekt 0 og SOC ≥ nuværende, det aktive (per) = mål og effekt.
    per None: alle seks effekt 0."""
    soc = tal(L.st(SOC))
    if soc is None:
        return False
    for i in range(1, 7):
        s, w = tal(L.st(f"number.wattlas_program_{i}_soc")), tal(L.st(f"number.wattlas_program_{i}_power"))
        if s is None or w is None:
            return False
        if i == per:
            if abs(s - soc_maal) > 0.5 or abs(w - effekt) > 0.5:
                return False
        elif w != 0 or s < soc:
            return False
    return True


def effekt(L: Laeser, v: dict, forrige: float | None, eff_t: float, nu: float) -> int:
    """Det aktive programs effekt: planens afladning (højst afladeeffekten og eksportloftet), rettet efter den målte eksport mod planens –
    så den er rigtig, både hvis Deye læser den som eksport og som afladning (b). Hele 100 W; højst hvert REGULER_S."""
    loft = min(tal(v["p_batt"], 0), tal(L.st("number.wattlas_maks_afladeeffekt_w"), 0), tal(L.st("number.wattlas_maks_eksport_w"), 0))
    if forrige is None:
        return int(max(100, math.floor(loft / 100) * 100))
    maalt = -tal(L.st(NET), 0)
    oensket = min(-tal(v["p_net"], 0), tal(L.st("number.wattlas_maks_eksport_w"), 0))
    if nu - eff_t < REGULER_S or abs(oensket - maalt) < MARGEN_W:
        return int(min(forrige, max(100, math.floor(loft / 100) * 100)))  # (aldrig over loftet – fx en lavere plan)
    return int(max(100, math.floor(min(loft, forrige + oensket - maalt) / 100) * 100))


def _d(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DATA, {})


def _laas(hass: HomeAssistant) -> asyncio.Lock:
    return _d(hass).setdefault("laas", asyncio.Lock())


def _issue(hass: HomeAssistant, noegle: str, til: bool = True) -> None:
    if til:
        ir.async_create_issue(hass, DOMAIN, noegle, is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.ERROR, translation_key=noegle)
    else:
        ir.async_delete_issue(hass, DOMAIN, noegle)


async def _skriv(hass: HomeAssistant, vaerdier: dict[str, float]) -> None:
    from . import kontrol
    for e, x in vaerdier.items():
        await kontrol.kald(hass, "emhass_skriv_tal", entitet=e, vaerdi=x)


async def _tilstand(hass: HomeAssistant, wm: str, valg: str) -> bool:
    """Arbejdstilstanden skrives (kun ved ændring) og læses tilbage (højst VENT_S)."""
    from . import kontrol
    if hass.states.is_state(wm, valg):
        return True
    try:
        await hass.services.async_call("select", "select_option", {"entity_id": wm, "option": valg}, blocking=True)
    except HomeAssistantError as e:
        _LOGGER.warning("Wattlas batterisalg: %s kunne ikke sættes til %s: %s", wm, valg, e)
        return False
    return await kontrol.vent(hass, [wm], lambda: hass.states.is_state(wm, valg), VENT_S)


async def _alle_sikre(hass: HomeAssistant) -> None:
    """Tilstanden kunne ikke bringes ud: ingen standardværdier – alle seks programmer effekt 0 og SOC ≥ nuværende (inv. 1)."""
    L = Laeser(hass)
    soc = tal(L.st(SOC), 100)
    await _skriv(hass, {**{f"number.wattlas_program_{i}_power": 0 for i in range(1, 7)},
                        **{f"number.wattlas_program_{i}_soc": _ceil5(soc) for i in range(1, 7)
                           if not tal(L.st(f"number.wattlas_program_{i}_soc"), -1) >= soc}})


async def _normale(hass: HomeAssistant) -> None:
    """Ude: de fem andre programmer har stadig salgets 0 W (lukker for solen ved fuldt batteri, hvis HA dør) – alle seks får selvforbrugets
    værdier (reserven og afladegrænsen, som kontrol.selvforbrug), og reguleringen skriver det aktive bagefter."""
    from .noedstop_plan import aflad, min_soc
    L = Laeser(hass)
    w = aflad(tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) or tal(L.st("sensor.emhass_ui_plan_afladegraense_w"), 0))
    soc = min_soc(tal(L.st("number.wattlas_reserve"), 15), L.st("binary_sensor.wattlas_storm") == "on")
    await _skriv(hass, {f"number.wattlas_program_{i}_{x}": y for i in range(1, 7) for x, y in (("soc", soc), ("power", w)) if x == "soc" or w > 0})


def _brugerens(hass: HomeAssistant, wm: str) -> str:
    """Brugerens huskede tilstand – en, inverteren har, og aldrig "Export First"; ellers standarden."""
    b = Laeser(hass).st(BRUGERENS)
    opts = (s.attributes.get("options") or []) if (s := hass.states.get(wm)) else []
    return b if b not in (*SPAERRET, EF) and (not opts or b in opts) else STANDARD


async def ud(hass: HomeAssistant, vent_s: float = 0, nedlukning: bool = False) -> bool:
    """Ud af salget (inv. 2): tilstanden tilbage til brugerens og læst tilbage FØR noget program skrives. Sand = programmerne må skrives
    normalt (Wattlas sælger ikke – AKTIV fra). Falsk: ikke bekræftet ude endnu (vent_s: så længe ventes der på den målte effekt); efter
    TJEK_S uden bekræftelse: reparation, nyt forsøg og alle programmer sikre."""
    if not saelger(hass):
        return True
    async with _laas(hass):
        return await _ud(hass, vent_s, nedlukning)


async def _ud(hass: HomeAssistant, vent_s: float, nedlukning: bool) -> bool:
    from . import kontrol
    L, d, nu = Laeser(hass), _d(hass), Laeser(hass).nu().timestamp()
    if not saelger(hass):
        return True
    wm = entitet(hass)
    if wm is None:
        _LOGGER.warning("Wattlas batterisalg: arbejdstilstanden kendes ikke (kanalen skiftet?) – sæt selv inverteren tilbage")
        _issue(hass, UD)
        return False
    bruger = _brugerens(hass, wm)
    if L.st(wm) != bruger and L.st(wm) not in (*SPAERRET, EF):
        await indstilling.saet(hass, BRUGERENS, L.st(wm))  # brugeren har selv valgt en anden tilstand imens: det er den nye
    elif not await _tilstand(hass, wm, bruger):
        _LOGGER.warning("Wattlas batterisalg: %s viser stadig %r – programmerne sættes sikre", wm, L.st(wm))
        _issue(hass, UD)
        if not nedlukning:
            await _alle_sikre(hass)
        return False
    if nedlukning:
        return False  # (ude ifølge inverteren – bekræftes på målt effekt efter start; AKTIV står)
    d.setdefault("ud_t", nu)
    d["stop_t"] = nu
    d.pop("ind_t", None)

    def ophoert() -> bool:
        x = _eksport_fra_batteri(Laeser(hass))
        return x is not None and x <= MARGEN_W
    if (await kontrol.vent(hass, [NET, BATT, PV], ophoert, vent_s)) if vent_s > 0 else ophoert():
        d.pop("ud_t", None)
        d.pop("genstart", None)
        await indstilling.saet(hass, AKTIV, False)
        _issue(hass, UD, False)
        _LOGGER.info("Wattlas batterisalg: ude (%s), bekræftet på målt effekt", bruger)
        await _normale(hass)
        return True
    if Laeser(hass).nu().timestamp() - d["ud_t"] > TJEK_S:  # accepteret ≠ udført: tilstanden siger ude, men batteriet sælger stadig
        _LOGGER.warning("Wattlas batterisalg: %s viser %s, men batteriet sælger stadig – nyt forsøg, programmerne sikre", wm, L.st(wm))
        _issue(hass, UD)
        d["ud_t"] = Laeser(hass).nu().timestamp()
        try:
            await hass.services.async_call("select", "select_option", {"entity_id": wm, "option": bruger}, blocking=True)
        except HomeAssistantError as e:
            _LOGGER.warning("Wattlas batterisalg: %s kunne ikke sættes til %s: %s", wm, bruger, e)
        await _alle_sikre(hass)
    return False


async def styr(hass: HomeAssistant, v: dict) -> bool:
    """Reguleringens runde (efter planens tal, før programmerne): sand = batterisalget har styret programmerne (reguleringen skriver dem ikke)."""
    if (wm := entitet(hass)) is None:
        return not await ud(hass)  # (kanalen kan ikke sælge: intet at gøre – medmindre et salg står fra før et kanalskift)
    L, d = Laeser(hass), _d(hass)
    if not saelger(hass):
        d.pop("genstart", None)  # (solgte ikke før genstarten – eller er ude nu)
    g = grund(L, v)
    if g is None and saelger(hass) and (d.get("genstart") or L.st(wm) != EF or L.st(AKTIV) != "on"):
        g = "genstart – ud før noget andet" if d.get("genstart") else "ude af Export First (stop i gang, eller du har selv skiftet)"
    if g is None and not saelger(hass) and L.nu().timestamp() - d.get("stop_t", 0) < OPHOLD_S:
        g = "hvile efter sidste salg"
    if g is not None:
        if saelger(hass):
            _LOGGER.info("Wattlas batterisalg: stop – %s", g)
        return not await ud(hass)
    async with _laas(hass):
        return await _ind(hass, L, v)


async def _ind(hass: HomeAssistant, L: Laeser, v: dict) -> bool:
    from . import noedstop_plan
    wm, d, nu = entitet(hass), _d(hass), L.nu().timestamp()
    per, smaal = int(v["periode"]), maal_soc(L, v)
    inde = saelger(hass) and L.st(wm) == EF
    if inde and not d.get("bekraeftet"):  # inv. 4: ind bekræftes på målt eksport fra batteriet
        x, w = _eksport_fra_batteri(L), tal(L.st(f"number.wattlas_program_{per}_power"), 0)
        if x is not None and x >= min(500, w / 2):
            d["bekraeftet"] = True
            _issue(hass, IND, False)
            _LOGGER.info("Wattlas batterisalg: sælger %.0f W fra batteriet (bekræftet)", x)
        elif nu - d.get("ind_t", nu) > TJEK_S:
            _LOGGER.warning("Wattlas batterisalg: Export First gav intet salg inden for %s s – ud, nyt forsøg om %s min", TJEK_S, OPHOLD_S // 60)
            _issue(hass, IND)
            return not await _ud(hass, 0, False)
        elif "ind_t" not in d:
            d["ind_t"] = nu  # (efter en genstart: tælles fra nu)
    if not saelger(hass):  # inv. 3: brugerens egen tilstand huskes før første skrivning – aldrig Wattlas' Export First
        nu_tilstand = L.st(wm)
        if nu_tilstand in SPAERRET:
            return False
        if nu_tilstand == EF:
            _LOGGER.info("Wattlas batterisalg: inverteren står allerede i Export First (din egen indstilling) – Wattlas sælger ikke")
            return False
        if L.st(BRUGERENS) != nu_tilstand:
            await indstilling.saet(hass, BRUGERENS, nu_tilstand)
    forrige = tal(L.st(f"number.wattlas_program_{per}_power")) if inde and d.get("per") == per else None
    w = effekt(L, v, forrige, d.get("eff_t", 0), nu)
    oensket = programmer(L, per, smaal, w)
    await _skriv(hass, oensket)
    if forrige is None or w != forrige:
        d["eff_t"], d["per"] = nu, per
    L = Laeser(hass)
    if not sikre(L, per, smaal, w):  # inv. 2: programmerne er ikke læst tilbage – ingen Export First (eller ud igen)
        _LOGGER.warning("Wattlas batterisalg: programmerne er ikke læst tilbage – %s", "ud" if inde else "ingen Export First")
        if saelger(hass):
            return not await _ud(hass, 0, False)
        d["stop_t"] = nu  # (ingen Export First: reguleringen skriver det aktive program som normalt – nyt forsøg efter hvilen)
        return False
    if inde:
        return True
    await indstilling.saet(hass, AKTIV, True)  # flaget før skrivningen – gemt på disken nu (ikke om et minut) – og nødstoppets plan med tilstanden først
    if (lager := hass.data.get(indstilling.LAGER)) is not None:
        await lager[0].async_save(lager[1])
    await noedstop_plan.gem(hass)
    d.update(ind_t=nu, bekraeftet=False)
    d.pop("ud_t", None)
    if not await _tilstand(hass, wm, EF):
        _LOGGER.warning("Wattlas batterisalg: %s tog ikke imod Export First", wm)
        _issue(hass, IND)
        return not await _ud(hass, 0, False)
    _LOGGER.info("Wattlas batterisalg: Export First – program %s til %s %% med %s W", per, smaal, w)
    return True


def i_plan(hass: HomeAssistant) -> tuple[str, str] | None:
    """Til nødstoppets plan: (arbejdstilstand, brugerens) når Wattlas kan have sat Export First (AKTIV – også den gemte, når resten er død)."""
    wm = entitet(hass)
    if wm is None:
        return None

    def st(e: str) -> str:
        if (s := hass.states.get(e)) is not None and s.state not in SPAERRET:
            return s.state
        g = restore_state.async_get(hass).async_get_stored_state(e)
        if g is not None and g.state.state not in SPAERRET:
            return g.state.state
        g = indstilling._gemt(hass, e)
        return g.state if g is not None else ""
    b = st(BRUGERENS)
    if st(AKTIV) != "on" and not (hass.states.is_state(wm, EF) and b not in (*SPAERRET, EF)):  # (som saelger: flaget, eller EF + husket)
        return None
    return wm, (b if b not in (*SPAERRET, EF) else STANDARD)


def opret(hass: HomeAssistant) -> None:
    """Efter start: ud før noget andet, hvis Wattlas solgte før genstarten (AKTIV huskes) – og hvile, før der sælges igen."""
    from homeassistant.helpers.start import async_at_started
    _d(hass).update(stop_t=Laeser(hass).nu().timestamp(), genstart=True)

    async def startet(_hass: Any) -> None:
        if saelger(hass):
            _LOGGER.warning("Wattlas batterisalg: solgte før genstarten – tilstanden sættes tilbage")
            await ud(hass, TJEK_S)
    async_at_started(hass, startet)
