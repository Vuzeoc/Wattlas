"""Varmt vand på billig strøm (omskrivningen fase 8 – før: automationen wattlas_varmtvand i wattlas_varmtvand.yaml; tvilling:
tests/test_varmtvand_py.py mod tests/tvilling/wattlas_varmtvand.yaml).

I den billigste tredjedel af timerne, eller når solen sender over 1,5 kW ud på nettet, hæves varmtvandsbeholderens mål (højst til
beholderens eget maksimum og aldrig over 75 °C) og holdes mindst 30 min; bagefter sættes brugerens eget mål tilbage. Har beholderen intet mål,
startes dens boost i stedet (kontakt, valgliste eller knap) med 3 timers pause. Stop med det samme: slået fra, Wattlas styrer ikke, datafejl,
importloftet, en fase over fasegrænsen. Ændrer brugeren selv målet undervejs, er det det nye ønske.
Hukommelsen (brugerens mål, det satte mål, "før" boost, sidste boost) er integrationens egne entiteter (hjaelpere.py, værdien overtages fra de
gamle input_*-hjælpere); er resten af integrationen død, sætter stubbens nødstop varmtvandet tilbage (noedstop_plan.varmtvand).
"""
from __future__ import annotations

import asyncio
import logging
import re
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.util import dt as dt_util

from .batterisalg import saelger
from .noedstop_plan import noedstop_aktiv
from . import fasevagt, indstilling, tidligtsalg
from .prognoser import billig
from .strompris import Laeser, tal
from .udloesere import efter_start

_LOGGER = logging.getLogger(__name__)
VV, ENT, VALG, EKSTRA = "switch.wattlas_varmtvand", "text.wattlas_varmtvand_entitet", "text.wattlas_varmtvand_boost", "number.wattlas_varmtvand_ekstra"
GEMT, SAT, FOER, SLUT = ("number.wattlas_varmtvand_brugerens", "number.wattlas_varmtvand_sat", "text.wattlas_varmtvand_foer",
                         "datetime.wattlas_varmtvand_boost_slut")
# valgene (fase 8): hvordan det styres, og hvornår en opvarmning startes – standardværdierne er reglen fra før
STYRING, BILLIGST, PRIS_UNDER, SOL_W, FRA, TIL = ("select.wattlas_varmtvand_styring", "select.wattlas_varmtvand_billigst",
                                                  "number.wattlas_varmtvand_pris_under", "number.wattlas_varmtvand_sol_w",
                                                  "time.wattlas_varmtvand_fra", "time.wattlas_varmtvand_til")
KOEBSPRIS = "sensor.emhass_ui_koebspris"
SOL_FULDT, SOL_MIN, NET = "switch.wattlas_varmtvand_sol_fuldt", "number.wattlas_varmtvand_sol_min", "sensor.emhass_m_grid_out_total_power"
SOL_START = "wattlas_varmtvand_sol_start"  # hass.data: siden hvornår nettet uafbrudt har været under −soloverskud (genstart: forfra)
MAADER = {"maal": ("water_heater", "number"), "liste": ("select", "input_select"), "kontakt": ("switch", "input_boolean"), "knap": ("button",)}
_DEL = {"fjerdedel": 4, "halvdel": 2}
UDLOESERE = (VV, "sensor.wattlas_prisniveau", "binary_sensor.emhass_ui_datafejl", "switch.emhass_styring_aktiv", "switch.emhass_har_overtaget",
             STYRING, BILLIGST, PRIS_UNDER, SOL_W, FRA, TIL, KOEBSPRIS, SOL_FULDT, SOL_MIN)
GAMMEL = "wattlas_varmtvand"  # automationen, det afløser
VENT_S = 120
PLADS_STOP = "wattlas_varmtvand_plads_stop"  # hass.data: sidste stop for plads (fase/importloft)
TIK_S = 3 * VENT_S  # en kørsel, der hænger (en beholder, der aldrig svarer), opgives, så de næste kan køre
_GYLDIG = re.compile(r"(water_heater|number|select|input_select|switch|input_boolean|button)\.[a-z0-9_]+")


def _tekst(L: Laeser, e: str) -> str:
    s = L.st(e)
    return "" if s in ("unknown", "unavailable") else s


def _tid(s: str) -> int | None:
    try:
        t, m = (int(x) for x in s.split(":")[:2])
    except (ValueError, AttributeError):
        return None
    return t * 60 + m if 0 <= t < 24 and 0 <= m < 60 else None


def _ren(s: str) -> str:
    """Et valg uden bløde bindestreger (fx myUplinks "One-time in\u00adcrease"), til at sammenligne med."""
    return str(s).replace("\u00ad", "").strip()


@callback
def sol_spor(hass: HomeAssistant, *_a) -> None:
    """Siden hvornår nettet uafbrudt har været under −soloverskud: sættes ved første måling under, nulstilles ved en måling over eller en
    ukendt måling (lytter på nettets måling – ikke kun ved kørslerne)."""
    L = Laeser(hass)
    sol, net = tal(L.st(SOL_W), 1500), tal(L.st(NET))
    if sol > 0 and net is not None and net < -sol and not saelger(hass) and not tidligtsalg.aktiv(hass):  # (1.1.0: salg fra batteriet er ikke soloverskud)
        hass.data.setdefault(SOL_START, dt_util.now().timestamp())
    else:
        hass.data.pop(SOL_START, None)


def _sol_ok(L: Laeser) -> bool:
    """Soloverskuddets ekstra krav (standard: ingen): batteriet fuldt (som resten af Wattlas: emhass_batteri_fuldt, eller ved planens højeste
    niveau, når det er sat lavere) og overskuddet i mindst N min uafbrudt."""
    if L.st(SOL_FULDT) == "on":
        from .bestilling import maks_soc
        soc = tal(L.st("sensor.emhass_m_battery_soc"))
        if not (L.st("binary_sensor.emhass_batteri_fuldt") == "on" or soc is not None and soc >= maks_soc(L) - 1.5):
            return False
    n = tal(L.st(SOL_MIN), 0)
    if n > 0:
        start = L.hass.data.get(SOL_START)
        if start is None or dt_util.now().timestamp() - start < n * 60:
            return False
    return True


def krav(L: Laeser, net: float) -> bool:
    """Hvornår: opfyldt, når mindst ét af de valgte krav holder (ukendte priser/tider: ikke opfyldt). Standard = reglen fra før valgene:
    den billigste tredjedel af timerne (prisniveauet "billig") eller over 1,5 kW ud på nettet."""
    b = L.st(BILLIGST)
    if b not in _DEL and b != "fra" and L.st("sensor.wattlas_prisniveau") == "billig":  # (tredjedel – også en ukendt indstilling: standarden)
        return True
    if b in _DEL and billig(L, _DEL[b]):
        return True
    sol = tal(L.st(SOL_W), 1500)
    if sol > 0 and net < -sol and not saelger(L.hass) and not tidligtsalg.aktiv(L.hass) and _sol_ok(L):  # (1.1.0: eksport under salg er ikke sol; 1.1.17: solen sælges dyrt nu)
        return True
    graense, pris = tal(L.st(PRIS_UNDER), 0), tal(L.st(KOEBSPRIS))
    if graense > 0 and pris is not None and pris <= graense:
        return True
    fra, til, nu = _tid(L.st(FRA)), _tid(L.st(TIL)), dt_util.now()
    if fra is None or til is None or fra == til:
        return False
    m = nu.hour * 60 + nu.minute
    return fra <= m < til if fra < til else (m >= fra or m < til)


async def _vent(hass: HomeAssistant, ent: str, betingelse, vent_s: float) -> bool:
    """Som et scripts wait_template på beholderen: sand med det samme eller ved første skift, hvor den holder; falsk efter vent_s."""
    if betingelse():
        return True
    faerdig = asyncio.Event()

    @callback
    def skift(_e) -> None:
        if betingelse():
            faerdig.set()
    afmeld = async_track_state_change_event(hass, [ent], skift)
    try:
        await asyncio.wait_for(faerdig.wait(), vent_s)
        return True
    except TimeoutError:
        return False
    finally:
        afmeld()


async def trin(hass: HomeAssistant, vent_s: float = VENT_S) -> None:
    """Én kørsel af automationen (variablerne regnes én gang ved starten, så første passende gren)."""
    L = Laeser(hass)
    kald = hass.services.async_call
    sol_spor(hass)
    ent = _tekst(L, ENT)
    if not _GYLDIG.fullmatch(ent):
        _LOGGER.debug("Wattlas varmt vand: intet gøres – entiteten %r er ikke gyldig (tom eller forkert domæne)", ent)
        return
    if not (L.st(VV) == "on" or tal(L.st(GEMT), 0) > 0 or _tekst(L, FOER) != ""):
        _LOGGER.debug("Wattlas varmt vand: intet gøres – slået fra (%s=%s), og intet at sætte tilbage", VV, L.st(VV))
        return
    dom = ent.split(".")[0]
    kontakt, valgliste = dom in ("switch", "input_boolean"), dom in ("select", "input_select")
    boost = kontakt or valgliste or dom == "button"
    st, valg, foer = L.st(ent), _tekst(L, VALG), _tekst(L, FOER)
    if valgliste:  # det valg, der står i listen (uden bløde bindestreger i sammenligningen) – det er det, der sendes og sammenlignes med
        valg = next((o for o in (L.attr(ent, "options") or []) if _ren(o) == _ren(valg)), valg)
    svarer = st != "unavailable" and (dom == "button" or st != "unknown")
    nu_ts = dt_util.now().timestamp()
    siden_b = nu_ts - (tal(L.attr(SLUT, "timestamp")) or 0)
    paa = st == "on" if kontakt else (st == valg if valgliste else False)
    vh = ent.startswith("water_heater.")
    nu = tal(L.attr(ent, "temperature") if vh else st)
    m = tal(L.attr(ent, "max_temp" if vh else "max"))
    maks = min(m, 75) if m is not None else None
    gemt = tal(L.st(GEMT), 0)
    g_st = hass.states.get(GEMT)
    siden = nu_ts - (g_st.last_changed.timestamp() if g_st is not None else 0)
    ekstra = tal(L.st(EKSTRA), 0)
    graense, net = tal(L.st("number.wattlas_import_graense_w"), 0), tal(L.st("sensor.emhass_m_grid_out_total_power"), 0)
    g = tal(L.st("number.wattlas_fase_graense_a"), 0)
    fase_plads = not any(g > 0 and tal(L.st(f"sensor.emhass_m_external_ct_w_l{i}"), 0) > g * tal(L.st(f"sensor.emhass_m_grid_current_v_l{i}"), 230)
                         for i in (1, 2, 3)) and not fasevagt.frossen(L)  # 1.1.5: fasemålingen står stille = ingen plads
    # nødstoppet aktivt (en halvt opsat kerne): intet hæves/startes – men stop og tilbagestilling kører (nødstoppet afspiller kun, til
    # inverteren er givet tilbage; en beholder, der ikke svarede i det minut, sættes så tilbage her – som automationen gjorde)
    maade = L.st(STYRING)
    passer = maade not in MAADER or dom in MAADER[maade]  # (automatisk: efter entiteten; et valg, entiteten ikke passer til: intet startes)
    plads = (graense <= 0 or net < graense) and fase_plads
    # stoppet for plads inden for en halv time: ikke hæve/starte igen endnu – netladningen fylder faserne op til grænsen, så én måling lidt over
    # gav op/ned flere gange i timen (audit 4/12 C7; før 10 min). Selve stoppet er uændret (straks)
    plads_hvile = nu_ts - hass.data.get(PLADS_STOP, 0) < 1800
    maa = (not noedstop_aktiv(hass) and passer and L.st(VV) == "on" and (boost or ekstra > 0 and maks is not None) and L.st("binary_sensor.emhass_ui_datafejl") != "on"
           and L.st("switch.emhass_styring_aktiv") == "on" and L.st("switch.emhass_har_overtaget") == "on" and plads)
    oensket = maa and (krav(L, net) or (gemt > 0 and siden < 1800) or (foer != "" and siden_b < 1800))
    hoej = min(nu + ekstra, maks) if maks is not None and nu is not None else None
    # en valgliste, Wattlas har sat (før står), og som melder "unknown" (myUplink, hver gang forbindelsen kommer tilbage): tilbagestillingen må
    # stadig sendes – ellers blev fx "Luxury" hængende. Start kræver stadig en læsbar tilstand
    ukendt_tilbage = valgliste and foer != "" and st == "unknown"
    if not (svarer if boost else nu is not None) and not ukendt_tilbage:  # beholderen svarer ikke: intet ændres
        _LOGGER.debug("Wattlas varmt vand: intet gøres – beholderen %s svarer ikke (tilstand=%r, mål=%r)", ent, st, nu)
        return

    def maal() -> float | None:
        return tal(L.attr(ent, "temperature") if vh else L.st(ent))

    async def slut(ts: float) -> None:
        await kald("datetime", "set_value", {"entity_id": SLUT, "datetime": dt_util.as_local(dt_util.utc_from_timestamp(ts))}, blocking=True)

    async def saet(e: str, v) -> None:
        await kald(e.split(".")[0], "set_value", {"entity_id": e, "value": v}, blocking=True)

    async def beholder(v: float) -> None:
        await kald("water_heater" if vh else "number", "set_temperature" if vh else "set_value",
                   {"entity_id": ent, "temperature" if vh else "value": v}, blocking=True)

    opts = L.attr(ent, "options") or []
    _LOGGER.debug("Wattlas varmt vand: må=%s ønsket=%s krav=%s nødstop=%s passer=%s plads=%s før=%r på=%s siden_boost=%.0f s hvile=%s valg=%r "
                  "tilstand=%r svarer=%s", maa, oensket, krav(L, net), noedstop_aktiv(hass), passer, plads, foer, paa, siden_b, plads_hvile, valg, st,
                  svarer)
    if not plads and (gemt > 0 or foer != ""):  # (et stop for plads: hvilen gælder fra nu)
        hass.data[PLADS_STOP] = nu_ts
    if boost and oensket and foer == "" and not paa and siden_b > (600 if kontakt else 10800) and not plads_hvile and (not valgliste or valg in opts):
        # (højst VENT_S på kaldet: hænger det, ville TIK_S afbryde kørslen, før "før" er skrevet – en boost, Wattlas ikke kendte. En fejl fra
        # udstyret stopper kørslen som før: intet skrives, næste kørsel prøver igen)
        try:
            await asyncio.wait_for(kald(dom, "turn_on" if kontakt else "select_option" if valgliste else "press",
                                        {"entity_id": ent} | ({"option": valg} if valgliste else {}), blocking=True), vent_s)
        except TimeoutError:
            pass
        if dom != "button":
            await _vent(hass, ent, lambda: L.st(ent) == ("on" if kontakt else valg), vent_s)
        await slut(dt_util.now().timestamp())
        await saet(FOER, st if valgliste or kontakt else "tryk")
    elif boost and foer != "" and not oensket:
        if kontakt:
            await kald(dom, "turn_off", {"entity_id": ent}, blocking=True)
        # (ikke over et valg, brugeren selv har sat imens. Står den allerede på valget fra før, sendes det alligevel – én gang: visningen kan være en
        # ældre læsning end boosten; 1.1.10)
        if valgliste and (paa or st in ("unknown", foer)) and foer in opts:
            await kald(dom, "select_option", {"entity_id": ent, "option": foer}, blocking=True)

        def af() -> bool:
            s = L.st(ent)
            return not (s == "on") if kontakt else not valgliste or (s != valg and s != "unknown")  # (stadig ukendt: "før" står, prøv igen)
        if not await _vent(hass, ent, af, vent_s):  # ikke slukket/sat tilbage: "før" står, så næste kørsel prøver igen
            _LOGGER.debug("Wattlas varmt vand: boosten på %s er ikke stoppet/sat tilbage inden for %s s – prøves igen", ent, vent_s)
            return
        await slut(dt_util.now().timestamp() - (10200 if valgliste and (paa or st == "unknown") else 0))  # (A9 5/12: også tilbage fra "unknown")
        await saet(FOER, "")
    elif boost and foer != "" and siden_b > 1800 and (dom == "button" or not paa) and not ukendt_tilbage:  # færdig af sig selv: 3 timers pause
        await slut(dt_util.now().timestamp() + (10200 if kontakt else 0))
        await saet(FOER, "")
    elif not boost and oensket and gemt == 0 and nu > 0 and nu < maks - 0.4 and siden > 600 and not plads_hvile:  # hæv: brugerens mål gemmes først
        await saet(GEMT, nu)
        await saet(SAT, hoej)
        await beholder(hoej)
        if await _vent(hass, ent, lambda: abs((maal() if maal() is not None else nu) - nu) > 0.4, vent_s):
            m_ = maal()
            await saet(SAT, m_ if m_ is not None else hoej)
    elif not boost and gemt > 0 and abs(nu - tal(L.st(SAT), 0)) > 0.4 and abs(nu - gemt) > 0.4:  # brugeren har selv ændret målet
        await saet(GEMT, 0)
    elif not boost and gemt > 0 and not oensket:  # sæt tilbage
        await beholder(gemt)
        if not await _vent(hass, ent, lambda: abs((maal() if maal() is not None else nu) - gemt) <= 0.4, vent_s):
            _LOGGER.debug("Wattlas varmt vand: %s viste ikke brugerens mål %s inden for %s s – prøves igen", ent, gemt, vent_s)
            return
        await saet(GEMT, 0)
    else:
        _LOGGER.debug("Wattlas varmt vand: ingen handling (ingen gren passer)")


def opret(hass: HomeAssistant):
    """Som automationen: hvert 5. min, ved start og ved hvert skift i udløserne; mode queued, højst 3 (resten droppes stille). Giver en afmelding."""
    laas, koe = asyncio.Lock(), [0]

    async def koer() -> None:
        _LOGGER.debug("Wattlas varmt vand: kørsel udløst (i kø: %s)", koe[0])
        if koe[0] >= 3:
            _LOGGER.debug("Wattlas varmt vand: kørslen droppes – allerede 3 i kø")
            return
        koe[0] += 1
        try:
            async with laas, asyncio.timeout(TIK_S):
                await trin(hass)
        except Exception:  # noqa: BLE001 (en fejl i én kørsel må ikke stoppe de næste – som en automation)
            _LOGGER.exception("Wattlas: varmt vand fejlede")
        finally:
            koe[0] -= 1

    @callback
    def udloes(*_a) -> None:
        if not hass.is_stopping:
            hass.async_create_task(koer(), "wattlas_varmtvand")

    @callback
    def spor(_e) -> None:  # (en lambda ville køre i en tråd uden for HA's løkke)
        sol_spor(hass)

    def tilmeld() -> list:
        udloes()  # (HA er startet: som automationens "homeassistant start")
        return [async_track_time_change(hass, udloes, minute=list(range(0, 60, 5)), second=0),
                async_track_state_change_event(hass, indstilling.med_gamle(UDLOESERE), udloes),
                async_track_state_change_event(hass, [NET, *indstilling.med_gamle([SOL_W])], spor)]
    return efter_start(hass, (GAMMEL,), tilmeld)

