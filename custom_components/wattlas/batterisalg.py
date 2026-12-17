"""Salg fra batteriet på Deye via Solarman (1.1.0), Deye via ESPHome og SunMate (1.1.1), Growatt og Growatt SPH (1.1.3: valget er kanalens eget,
kanalens styring oversætter – port/KANAL_GROWATT_SPH.md), SolaX, Sofar, Solis og Huawei/EMMA (1.1.5, samme mønster) – eksperimentel, standard fra. Kontrakten:
wattlas-src/port/KONTRAKT_batterisalg_deye.md. "Export First" herunder = kanalens salgsvalg (mellemled.WORK_MODE: ESPHome "Selling first" –
samme Deye-register, men ESPHome-skrivevejen er ikke målt; hvert salg bekræftes på målt eksport, som på Solarman).

Målt i december 2026 på en rigtig Deye (nat, ingen sol): arbejdstilstanden "Export First" + det aktive programs SOC og effekt sælger fra batteriet
(effekten styrer salget; Solar sell fra stoppede det ikke, og grid_max_export på 20 kW var ikke bindende ved 1,5–3 kW), og "Zero Export To CT"
stoppede det inden for 60 s. Husets måling viste ca. 50 W under salget (om det er husets eller nettets måling, der er forkert, er ikke afgjort).
1.1.3, målt på et rigtigt anlæg med husforbrug: Deye bruger programmets effekt i Export First som loft for batteriets AFLADNING (b) – eksporten
er effekten minus huset. Derfor starter effekten på planens eksport + husets målte forbrug (højst loftet) og rettes efter målingen, før salget
skal være bekræftet. Andre kanaler (Growatt/SPH: % af afladeeffekten) er ikke målt – koden er rigtig i begge tolkninger (eksport-loft: den
målte afladning trækkes ned i næste runde).
IKKE målt (antaget): at Deye stopper ved programmets SOC (a), opførslen med sol (c), at et program med
0 W ikke sælger i Export First, og at de andre tilstande end "Zero Export To CT" også stopper salget. Derfor (invarianternes numre):
1. I Export First er alle seks programmer sikre: det aktive = planens mål og effekt, de andre effekt 0 og SOC ≥ nuværende.
2. Ind: programmerne skrives og læses tilbage før tilstanden. Ud: tilstanden skrives og læses tilbage før noget program – `ud()` kaldes
   først i reguleringen, selvforbruget, ved nedlukning og efter start; stubbens plan (noedstop_plan.deye) afspiller tilstanden først.
3. Brugerens egen tilstand huskes før første skrivning (aldrig "Export First") og glemmes først, når salget bevisligt er givet tilbage (tilstanden
   læst tilbage, målt eksport ophørt og programmerne normale). Indtil da er Export First Wattlas' ansvar (`_vores`); bagefter er en Export First
   brugerens egen: Wattlas skriver hverken tilstanden eller sine normale programværdier – programmerne sættes sikre, og der kommer en reparation.
4. Ind og ud bekræftes på målt effekt (ind inden for BEKRAEFT_S, ud inden for TJEK_UD_S) – ellers ud, reparation og et nyt forsøg. Der sælges kun
   mindst MIN_W, så bekræftelsen kan skelne et salg fra målestøj (MARGEN_W).
5. Ud med det samme ved alt andet end et planlagt salg med friske tal (`grund`): ukendt = ud.
6. Skrives kun ved ændring; et nyt salg tidligst OPHOLD_S efter det sidste stop (et stop er altid straks); et mislykket forsøg giver hvile til
   næste halvtime, og efter FORSOEG i træk sælges der ikke resten af programperioden.
7. AKTIV står, til ud er bekræftet på målt effekt: soloverskuds-læserne (varmtvand, laderen) tolker ikke eksporten som sol (`saelger`).
8. Kun med indstillingen til og kun på kanaler med en arbejdstilstand (mellemled.WORK_MODE). På andre kanaler betyder flaget intet.
"""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import timedelta
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import restore_state

from . import indstilling, mellemled
from .noedstop_plan import SPAERRET
from .reguler import _kap
from .strompris import Laeser, er_tal, periode, tal

_LOGGER = logging.getLogger(__name__)
DOMAIN = "wattlas"
INDSTILLING = "switch.wattlas_batterisalg"            # brugerens valg (standard fra)
AKTIV = "switch.wattlas_batterisalg_aktiv"            # Wattlas kan have sat Export First – slukkes først, når ud er bekræftet på målt effekt
BRUGERENS = "text.wattlas_batterisalg_brugerens"      # brugerens egen arbejdstilstand (husket før første skrivning, glemt når givet tilbage)
NET, BATT, PV, SOC = ("sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_battery_output_w_power", "sensor.emhass_solproduktion_samlet",
                      "sensor.emhass_m_battery_soc")
MK = "sensor.emhass_maalekilde"  # net_inverter: inverterens eget nettal – kun når elmåleren bruges som netmåling
VED_SALG = "select.wattlas_lader_ved_salg"  # "bil" (standard): bilen går forud – salget holder pause · "vagt": laderens vagt venter under salg
BIL_W = 1000      # bilen "lader", når laderen måler mere end dette (samme tal som laderens vagt "uden for målingen")
DATA = f"{DOMAIN}_batterisalg"  # hass.data: ind_t, bekraeftet, ud_t, ud_n, stop_t, eff_t, per, genstart, fejl, spaerret_til, udsat_til, tilbage_igen, fremmed(_igen), laas
IND, UD, LOFT, FREMMED = "batterisalg_ind", "batterisalg_ud", "batterisalg_loft", "batterisalg_fremmed"  # reparationerne
SALGSLOFT = "batterisalg_salgsloft"  # 1.1.3 (e): inverterens eget salgsloft over hovedsikringen – kun en advarsel
TJEK_S = 60       # ud: så længe ventes der på den målte effekt efter start og i selvforbruget
BEKRAEFT_S = 90   # 1.1.3: ind bekræftes på målt effekt inden for så mange sekunder – effekten er rettet mindst én gang før (FOERSTE_S)
FOERSTE_S = 20    # 1.1.3: mens salget ikke er bekræftet, rettes effekten efter målingen allerede efter så mange sekunder (næste runde)
TJEK_UD_S = 120   # ud bekræftes inden for så mange sekunder (målt: < 30–60 s – det dobbelte; tilstanden skrives stadig straks)
UD_IGEN_S = (300, 900)  # derefter nyt forsøg på ud efter 5 og så hvert 15. min (skriver ikke hvert minut ved en frossen måling)
OPHOLD_S = 300    # mindst 5 min uden salg mellem to salg
MARGEN_W = 300    # eksport fra batteriet under dette tæller ikke som salg (målestøj, tab)
MIN_W = 2 * MARGEN_W  # mindste salg: under det kan ind (> MARGEN_W) og ud (≤ MARGEN_W) ikke skelnes på målt effekt
REGULER_S = 60    # effekten rettes efter den målte eksport højst hvert minut
VENT_S = 15       # tilstandens tilbagelæsning (Solarman: straks)
NED_S = 20        # 1.1.3 (f): skruet ned ved fasegrænsen/eksportloftet – er målingen ikke under grænsen inden da: stop (som før)
FASER = tuple(f"sensor.emhass_m_{x}_l{i}" for i in (1, 2, 3) for x in ("external_ct_w", "grid_current_v"))
FORSOEG = 3       # mislykkede forsøg i træk, før der ikke sælges resten af programperioden
MAAL = "batteriet er ved planens mål eller reserven"


def navne(hass: HomeAssistant) -> mellemled.Arbejdstilstand | None:
    """Kanalens arbejdstilstand og navne (salgsvalget, standarden, …) – eller None: kanalen kan ikke sælge fra batteriet (inv. 8), eller
    opsætningen kendes ikke."""
    from . import opsaetning
    d = opsaetning(hass)
    return mellemled.work_mode(d) if d else None


def vagt_navne(hass: HomeAssistant) -> mellemled.Arbejdstilstand | None:
    """Navnene til fremmed-vagten og stubben. SunMate (number): at tallet 0 er salg, er ANTAGET – vagten gælder kun, når brugeren har slået
    salget til, eller Wattlas selv kan have sat salgsvalget; ellers ville et forkert gæt stoppe styringen hos alle SunMate-brugere (review
    1.1.1 F2). Begge dele læses også fra det gemte (_gemt_st, i_plan): med død kerne er Wattlas' egne entiteter utilgængelige, og stubbens
    plan fik ellers hverken tilstanden først eller salgsvagten (Fable-review 6/12)."""
    a = navne(hass)
    if a and a.entitet.startswith("number.") and _gemt_st(hass, INDSTILLING) != "on" and i_plan(hass) is None:
        return None
    return a


def _gemt_st(hass: HomeAssistant, e: str) -> str:
    """En af Wattlas' egne entiteter – eller dens gemte tilstand, når resten er død (HA's gendannelse, så Wattlas' eget lager); ellers ""."""
    if (s := hass.states.get(e)) is not None and s.state not in ("unknown", "unavailable"):  # ("" = glemt: en gyldig værdi)
        return s.state
    g = restore_state.async_get(hass).async_get_stored_state(e)
    if g is not None and g.state.state not in ("unknown", "unavailable"):
        return g.state.state
    g = indstilling._gemt(hass, e)
    return g.state if g is not None else ""


def entitet(hass: HomeAssistant) -> str | None:
    """Inverterens arbejdstilstand (select) – eller None."""
    return a.entitet if (a := navne(hass)) else None


def _ef(hass: HomeAssistant) -> str:
    """Kanalens salgsvalg ("Export First" på Solarman, "Selling first" på ESPHome) – "" når kanalen ikke kan (ingen tilstand er "")."""
    return a.salg if (a := navne(hass)) else ""


def _uden_tilstand(hass: HomeAssistant) -> bool:
    """Kanalen er kendt og har ingen arbejdstilstand: Wattlas kan ikke have sat Export First, så flaget betyder intet (S1/K1 5/12)."""
    from . import opsaetning
    d = opsaetning(hass)
    return d is not None and mellemled.work_mode(d) is None


def _norm(wm: str, x: str) -> str:
    """1.1.1 SunMate: arbejdstilstanden som tal (number) – vist som "0.0", sammenlignet som kanalens valg ("0"); et valg (select) uændret."""
    return f"{float(x):g}" if wm.startswith("number.") and er_tal(x) else x


def _st(hass: HomeAssistant, wm: str) -> str:
    return _norm(wm, Laeser(hass).st(wm))


def _har(s, x: str) -> bool:
    """Inverterens arbejdstilstand s har valget x (select: options; number: et helt tal mellem min og max)."""
    if s.entity_id.startswith("number."):
        return er_tal(x) and float(x) == int(float(x)) and tal(s.attributes.get("min"), 1e9) <= float(x) <= tal(s.attributes.get("max"), -1e9)
    return x in (s.attributes.get("options") or [])


def kan(hass: HomeAssistant) -> bool:
    """Kanalen kan sælge: arbejdstilstanden findes og har salgsvalget ("Export First"; SunMate: 0 mellem min og max)."""
    a = navne(hass)
    s = hass.states.get(a.entitet) if a else None
    return s is not None and _har(s, a.salg)


def tilladt(L: Laeser) -> bool:
    """Planen må sælge fra batteriet (set_nodischarge_to_grid: False): indstillingen er til, og kanalen kan (inv. 8)."""
    return L.st(INDSTILLING) == "on" and kan(L.hass)


def _vores(aktiv: str, tilstand: str, husket: str, ef: str) -> bool:
    """Wattlas' salg (ét sted for saelger og nødstoppets plan): flaget – eller Export First (ef: kanalens), mens brugerens tilstand er husket
    (den glemmes først, når salget er givet tilbage – så er en senere Export First brugerens egen)."""
    return aktiv == "on" or (bool(ef) and tilstand == ef and husket not in (*SPAERRET, ef))


def saelger(hass: HomeAssistant) -> bool:
    """Wattlas sælger (eller er ikke bekræftet ude): eksporten er så ikke soloverskud (inv. 7), og der må ikke skrives normale værdier i
    programmerne, før tilstanden er ude (inv. 1/2). På en kanal uden arbejdstilstand aldrig (S1)."""
    if _uden_tilstand(hass):
        return False
    wm, L = entitet(hass), Laeser(hass)
    return _vores(L.st(AKTIV), _norm(wm, L.st(wm)) if wm else "", L.st(BRUGERENS), _ef(hass))


def bil_forud(L: Laeser) -> bool:
    """Valgt 6/12 (audit B) – "Bilen går forud" (standard): lader bilen over 1 kW på den lader, Wattlas kender, holder salget fra batteriet
    pause. Under et salg viser husets måling kun ca. 50 W, så laderens vagt "uden for målingen" ellers stoppede bilen og kasserede prøven.
    Uden lader, med ukendt effekt eller med valget "Vagten venter under salg": aldrig (salget er som før)."""
    s = L.hass.data.get("wattlas_lader")  # (lader.NOEGLE – den kørende styring; lader.py importerer dette modul)
    if s is None or L.st(VED_SALG) == "vagt":
        return False
    w = s._effekt()
    return w is not None and w > BIL_W


def vagt_venter(hass: HomeAssistant) -> bool:
    """"Vagten venter under salg" (brugerens valg): mens et salg fra batteriet er bekræftet på målt eksport (til det er bekræftet stoppet),
    tæller laderens ur for "uden for målingen" ikke. Et salg, der ikke er bekræftet (endnu), venter den ikke på (valgt 6/12)."""
    return Laeser(hass).st(VED_SALG) == "vagt" and saelger(hass) and bool(_d(hass).get("bekraeftet"))


def _husket(L: Laeser) -> bool:
    return L.st(BRUGERENS) not in (*SPAERRET, _ef(L.hass))


def maal_soc(L: Laeser, v: dict) -> int:
    """Det aktive programs SOC: planens mål, mindst reserven – rundet OP til hele 5 % (sælger hellere for lidt end for meget)."""
    return int(_kap(max(tal(v["maal"], 100), tal(L.st("number.wattlas_reserve"), 100)), True))


def _net(L: Laeser, salg: bool) -> float | None:
    """Nettet (+ = køb). Bruges elmåleren som netmåling, står inverterens eget tal ved siden af: salg=True giver det største salg af de to
    (eksportloftet, stoppet bekræftet, effektens regulering), salg=False det mindste (ind bekræftet, import under salget) – en elmåler, der
    viser for lidt salg, gør aldrig salget mindre forsigtigt (review 7/12 fund 5). Uden elmåler: som før."""
    net, inv = tal(L.st(NET)), tal(L.attr(MK, "net_inverter"))
    if net is None or not er_tal(inv):
        return net
    return min(net, inv) if salg else max(net, inv)


def _eksport_fra_batteri(L: Laeser, salg: bool = True) -> float | None:
    """W ud på nettet ud over solen – højst det, batteriet afgiver (husets måling bruges ikke: upålidelig under salg). None = ukendt.
    salg: som _net."""
    net, b, pv = _net(L, salg), tal(L.st(BATT)), tal(L.st(PV))
    if net is None or b is None or pv is None or not all(map(math.isfinite, (net, b, pv))):
        return None
    return min(b, -net - max(0.0, pv))


def _hus(L: Laeser, mindst: bool) -> float | None:
    """1.1.3: husets forbrug fra balancen (batteri + net + sol, ≥ 0) – husets egen måling er upålidelig under salg, balancen gælder både før
    og under salget. mindst: med elmåleren det nettal, der giver det mindste hus (effekten), ellers det største (grund). None = ukendt."""
    net, b, pv = _net(L, mindst), tal(L.st(BATT)), tal(L.st(PV))
    if net is None or b is None or pv is None or not all(map(math.isfinite, (net, b, pv))):
        return None
    return max(0.0, b + net + max(0.0, pv))


def _plads(maks: float, pv: float) -> float:
    """Audit 7/12 fund 1: plads til salget under eksportloftet – den målte sol kommer oven i programmets effekt. Op til MARGEN_W luft (højst
    solen selv), så en sol, der stiger mellem to runder, ikke når over loftet; uden sol hele loftet."""
    sol = max(0.0, pv)
    return maks - sol - min(sol, MARGEN_W)


def _loft(L: Laeser, v: dict, nu: float) -> float:
    """Det højeste, programmets effekt må være: planens afladning, afladeeffekten og pladsen under eksportloftet (ukendt sol = 0) – og ikke op
    over en nedskruning i denne halvtime (1.1.3 f)."""
    pv = tal(L.st(PV))
    if pv is None or not math.isfinite(pv):
        return 0.0
    loft = min(tal(v["p_batt"], 0), tal(L.st("number.wattlas_maks_afladeeffekt_w"), 0), _plads(eksportloft(L, 0), pv))
    return min(loft, d["ned_loft"]) if nu < (d := _d(L.hass)).get("ned_til", 0) else loft


def _i_trin(hass: HomeAssistant, w: float) -> float:
    """w rundet ned til kanalens trin (Growatt: procent af afladeeffekten) – det, inverteren faktisk får besked på."""
    from .kanalstyring import kanal
    trin = k.salgstrin_w() if (k := kanal(hass)) is not None else 0
    return math.floor(w / trin) * trin if trin > 0 else w


def inverter_salgsloft(hass: HomeAssistant) -> float | None:
    """1.1.3: inverterens eget loft for salget i alt (W; Deye Solarman: Max Sell Power) – None: kanalen har intet kendt, eller det kan ikke
    læses. Dør HA midt i et salg, er det det eneste loft for solens eksport."""
    a = navne(hass)
    x = tal(Laeser(hass).st(a.salgsloft)) if a is not None and a.salgsloft else None
    return x if x is not None and math.isfinite(x) and x >= 0 else None


def eksportloft(L: Laeser, std: float | None = None) -> float | None:
    """1.1.3: Wattlas' eksportloft (number.wattlas_maks_eksport_w; ukendt = std) – aldrig højere end inverterens salgsloft, når det kan læses.
    Bruges i planen (bestilling, let hjerne, planens tjek), reguleringen og batterisalget."""
    eget, inv = tal(L.st("number.wattlas_maks_eksport_w"), std), inverter_salgsloft(L.hass)
    return eget if eget is None or inv is None else min(eget, inv)


def _overskud(L: Laeser) -> tuple[float, str]:
    """1.1.3 (f): hvor meget et igangværende salg skal skrues ned (W) – og hvorfor: den målte eksport over eksportloftet, eller en fase, der
    eksporterer over fasegrænsen ((|p| − g·u) × 3: en trefaset inverter fordeler ligeligt; enfaset/ukendt fordeling er × 3 stadig det
    forsigtige), + MARGEN_W. (0, "") = intet over. Ukendte tal giver intet her – grund() stopper ved dem."""
    maks, net, g = eksportloft(L), _net(L, True), tal(L.st("number.wattlas_fase_graense_a"))
    ned, hvorfor = 0.0, ""
    if maks is not None and net is not None and -net > maks:
        ned, hvorfor = -net - maks + MARGEN_W, "eksportloftet"
    for i in (1, 2, 3):
        p, u = tal(L.st(f"sensor.emhass_m_external_ct_w_l{i}")), tal(L.st(f"sensor.emhass_m_grid_current_v_l{i}"))
        if g is not None and p is not None and u is not None and p < 0 and -p > g * u and (x := (-p - g * u) * 3 + MARGEN_W) > ned:
            ned, hvorfor = x, "fasegrænsen"
    return (ned, hvorfor) if math.isfinite(ned) else (0.0, "")


def _fase_plads(L: Laeser) -> float:
    """1.1.3 (f): hvor meget mere salget højst må give, før den værste fase når fasegrænsen (minus MARGEN_W) – × 1, fordelingen kendes ikke
    (enfaset er værst). Så skrues der ikke op over grænsen igen efter en nedskruning (ellers op og ned hvert minut). Ukendt = 0."""
    g, x = tal(L.st("number.wattlas_fase_graense_a")), math.inf
    for i in (1, 2, 3):
        p, u = tal(L.st(f"sensor.emhass_m_external_ct_w_l{i}")), tal(L.st(f"sensor.emhass_m_grid_current_v_l{i}"))
        if g is None or p is None or u is None:
            return 0.0
        x = min(x, g * u - abs(p) - MARGEN_W)  # (abs: også en kanal, der melder fasen positiv – SPH: værste fase)
    return max(0.0, x) if math.isfinite(x) else 0.0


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
    if v.get("ts") not in ("ingen", "saelg") or (v.get("storm") or {}).get("paa") or v.get("elbil") or v.get("fuld_aktiv") or v.get("fuld_hvile"):
        return "tilsidesat (regel, storm, elbil eller fuldladning)"
    if bil_forud(L):  # (også planens eget salg, og et salg, der kører: ud ved næste runde – laderen sætter den i gang straks)
        return "elbilen lader (bilen går forud)"
    pris = tal(st("sensor.emhass_ui_salgspris"))
    if pris is None or not pris > 0:
        return "salgsprisen er ikke positiv"
    if st("binary_sensor.wattlas_solsalg_stoppet") != "off" or st("sensor.wattlas_aktiv_regel") == "solsalg_stop":
        return "solsalget er stoppet"
    soc, net, pv = tal(st(SOC)), _net(L, True), tal(st(PV))
    if soc is None or _eksport_fra_batteri(L) is None:
        return "måling mangler"
    if not soc > maal_soc(L, v) + (1 if saelger(L.hass) else 2):  # (A5 5/12: ind først 2 % over – ellers ind/ud hvert minut ved 1 % udsving)
        return MAAL
    pb, pn = tal(v.get("p_batt")), tal(v.get("p_net"))
    # S3 5/12: mindst MIN_W eksport ud over solen (og afladning, nedenfor) – et mindre salg kan ikke bekræftes på målt effekt (hverken ind eller ud)
    if pb is None or pn is None or not -pn >= max(0.0, pv) + MIN_W:
        return "planen sælger ikke (nok) fra batteriet nu"
    maks = eksportloft(L)
    inde = saelger(L.hass)
    if maks is None or not maks > 0 or (-net > maks and not inde):  # (1.1.3 f: under et salg skrues der ned – nederst)
        return "eksportloftet"
    afl = tal(st("number.wattlas_maks_afladeeffekt_w"), 0)
    if not min(pb, maks, afl) >= MIN_W:
        return f"afladeeffekten er under {MIN_W} W"
    if not _plads(maks, pv) >= MIN_W:  # audit 7/12 fund 1: ingen plads til MIN_W under eksportloftet, når solen er trukket fra
        return "eksportloftet"
    # A2 5/12: læser Deye effekten som eksport, dækker batteriet huset oveni. Står effekten allerede på MIN_W (effekt() sætter den ned efter den
    # målte afladning), og aflader batteriet stadig over planens afladning eller afladeeffekten: ud
    b = tal(st(BATT))
    if not saelger(L.hass) and b is not None and b > min(pb, afl) - MIN_W:  # (huset alene bruger næsten hele grænsen: intet salg på MIN_W)
        return "batteriets afladning er over grænsen"
    if saelger(L.hass) and b is not None and b > min(pb, afl) + MARGEN_W and tal(st(f"number.wattlas_program_{v.get('periode')}_power"), 0) <= MIN_W:
        return "batteriets afladning er over grænsen"
    # 1.1.3: Deye bruger effekten som afladningsloft (målt) – står huset for mere end planens afladning minus MIN_W, kan salget ikke lykkes:
    # intet forsøg (og ingen reparation), næste runde igen. Ukendt = intet salg
    hus = _hus(L, False)
    if hus is None or hus + MIN_W > min(pb, afl):
        return "huset bruger planens afladning"
    # 1.1.11: det samme, når eksportloftet (eller kanalens trin) holder effekten nede: huset tager sin del først, så der blev købt i stedet for
    # solgt, til forsøget blev opgivet. Kun før start – et salg, der kører, skrues ned (nederst)
    if not inde and hus + MIN_W > _i_trin(L.hass, _loft(L, v, L.nu().timestamp())):
        return "eksportloftet kan ikke bære både huset og et salg"
    if _net(L, False) > MARGEN_W and saelger(L.hass) and _d(L.hass).get("bekraeftet"):  # (før salget kan huset købe – det er ikke salgets import; VM 5/12)
        return "salget giver import"
    from .fasevagt import frossen
    if frossen(L):  # 1.1.5: fasemålingen står stille = ukendt
        return "fasemålingen står stille"
    g, sikring = tal(st("number.wattlas_fase_graense_a")), tal(st("number.wattlas_sikring_a"), 0)
    for i in (1, 2, 3):
        p, u = tal(st(f"sensor.emhass_m_external_ct_w_l{i}")), tal(st(f"sensor.emhass_m_grid_current_v_l{i}"))
        # (nan: "not <=" – S12 5/12; abs: også eksporten – den er negativ, review 1.1.2 fund 4: enfaset 8 kW sælger ellers 26 A på én fase)
        if g is None or not g > 0 or p is None or u is None or not math.isfinite(p) or not math.isfinite(u):
            return "fasegrænsen"
        if sikring > 0 and abs(p) > sikring * u:  # 1.1.3: over hovedsikringen – straks stop (også under et salg)
            return "hovedsikringen"
        # købssiden hjælper et mindre salg ikke på; før salget starter, startes der ikke over grænsen (begge som før)
        if abs(p) > g * u and (p > 0 or not inde):
            return "fasegrænsen"
    # 1.1.3 (f): under et salg skrues effekten ned (effekt()) i stedet for at stoppe – stop kun, når den allerede står på MIN_W
    ned, hvorfor = _overskud(L)
    if ned > 0 and tal(st(f"number.wattlas_program_{v.get('periode')}_power"), 0) <= MIN_W:
        return hvorfor
    return None


def programmer(L: Laeser, per: int, soc_maal: int, effekt: int) -> dict[str, float]:
    """De værdier, der skal stå i Export First (inv. 1) – de andre fem først (sikre), så det aktive. Uændrede tal skrives ikke (skriv_tal)."""
    soc = tal(L.st(SOC), 100)
    ud: dict[str, float] = {}
    for i in range(1, 7):
        if i != per:
            ud[f"number.wattlas_program_{i}_power"] = 0
            if not tal(L.st(f"number.wattlas_program_{i}_soc"), -1) >= soc:
                ud[f"number.wattlas_program_{i}_soc"] = int(_kap(soc, True))
    ud[f"number.wattlas_program_{per}_soc"] = soc_maal
    ud[f"number.wattlas_program_{per}_power"] = effekt
    return ud


def sikre(L: Laeser, per: int, soc_maal: int, effekt: int) -> bool:
    """Alle seks programmer er sikre i Export First (læst tilbage): de andre effekt 0 og SOC ≥ nuværende, det aktive (per) = mål og effekt."""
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


def effekt(L: Laeser, v: dict, forrige: float | None, eff_t: float, nu: float, bekraeftet: bool = True) -> int:
    """Det aktive programs effekt: først planens eksport + husets målte forbrug (1.1.3: Deye læser effekten som afladningsloft – målt; K13 5/12:
    højst planens afladning, afladeeffekten og eksportloftet minus solen), så rettet efter den målte eksport mod planens – så den er rigtig,
    både hvis inverteren læser den som eksport og som afladning (b). Hele 100 W, mindst MIN_W; højst hvert REGULER_S – mens salget ikke er
    bekræftet, allerede efter FOERSTE_S (så er effekten rettet, før bekræftelsen kan fejle)."""
    afl = min(tal(v["p_batt"], 0), tal(L.st("number.wattlas_maks_afladeeffekt_w"), 0))  # batteriets grænse: planens afladning og afladeeffekten
    pv = tal(L.st(PV))  # (audit 7/12 fund 1: ukendt sol = intet over MIN_W)
    maks = eksportloft(L, 0)
    loft = _loft(L, v, nu)
    oensket = min(-tal(v["p_net"], 0), maks)

    def hel(x: float) -> int:
        return int(max(MIN_W, math.floor(min(loft, x) / 100) * 100))
    # A2 5/12: den MÅLTE afladning holdes under afl, uanset om inverteren læser effekten som eksport (huset kommer oveni) eller som afladning –
    # over grænsen: ned med det samme (ikke først efter REGULER_S); op højst med den luft, batteriet har tilbage. 1.1.3: ind (og et programskift
    # midt i et salg) med planens eksport + huset (balancen), højst loftet – læser en inverter effekten som eksport, kan afladningen den første
    # runde være højst huset over afl; næste runde trækker den ned (svigt-tabellen i KONTRAKT_batterisalg_deye.md)
    b = tal(L.st(BATT))
    luft = afl - b if b is not None and math.isfinite(b) else 0.0
    if forrige is None:
        sol = max(0.0, pv) if pv is not None and math.isfinite(pv) else 0.0  # (ukendt sol: loftet er 0 – kun MIN_W)
        return hel(oensket - sol + (_hus(L, True) or 0.0))  # (planens eksport ud over solen + huset = batteriets afladning)
    # 1.1.3 (f): over fasegrænsen eller eksportloftet under salget – ned med det samme med overskuddet (grund stopper først ved MIN_W)
    ned = min(luft if luft < -MARGEN_W else 0.0, -_overskud(L)[0])
    if ned < 0:
        return hel(forrige + ned)
    maalt = -tal(_net(L, True), 0)
    if nu - eff_t < (REGULER_S if bekraeftet else FOERSTE_S) or abs(oensket - maalt) < MARGEN_W:
        return int(min(forrige, hel(loft)))  # (aldrig over loftet – fx en lavere plan)
    return hel(min(forrige + oensket - maalt, forrige + max(0.0, luft), forrige + _fase_plads(L)))


def _d(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(DATA, {})


def _laas(hass: HomeAssistant) -> asyncio.Lock:
    return _d(hass).setdefault("laas", asyncio.Lock())


def _issue(hass: HomeAssistant, noegle: str, til: bool = True, tal_: dict[str, str] | None = None) -> bool:
    """Reparationen til/fra; sand = den er ny. tal_: tallene i teksten."""
    if not til:
        ir.async_delete_issue(hass, DOMAIN, noegle)
        return False
    ny = ir.async_get(hass).async_get_issue(DOMAIN, noegle) is None
    ir.async_create_issue(hass, DOMAIN, noegle, is_fixable=False, is_persistent=noegle == FREMMED,  # (FREMMED: mærket for A3 – også efter genstart)
                          severity=ir.IssueSeverity.ERROR, translation_key=noegle, translation_placeholders=tal_)
    return ny


def _salgsloft_vagt(hass: HomeAssistant) -> None:
    """1.1.3 (e): dør HA midt i et salg, er inverterens eget salgsloft det eneste loft for eksporten. Står salget fra batteriet til, og er
    inverterens salgsloft (kun hvor kanalen kender det) over hovedsikringen (3 faser × A × 230 V; 0 = ikke sat = intet tjek): en reparation.
    Wattlas ændrer ikke inverterens indstilling."""
    L, a = Laeser(hass), navne(hass)
    inv, sikring = inverter_salgsloft(hass), tal(L.st("number.wattlas_sikring_a"), 0)
    graense = 3 * sikring * 230
    if L.st(INDSTILLING) == "on" and a is not None and inv is not None and sikring > 0 and inv > graense:
        _issue(hass, SALGSLOFT, tal_={"entitet": a.salgsloft, "loft": f"{inv:.0f}", "sikring": f"{sikring:g}", "graense": f"{graense:.0f}"})
    else:
        _issue(hass, SALGSLOFT, False)


async def _skriv(hass: HomeAssistant, vaerdier: dict[str, float]) -> None:
    """Værdierne skrives én ad gangen; en fejl stopper ikke rækken (S4/S8 5/12) – tilbagelæsningen bagefter afgør, om de står."""
    from . import kontrol
    for e, x in vaerdier.items():
        try:
            await kontrol.kald(hass, "emhass_skriv_tal", entitet=e, vaerdi=x)
        except Exception as fejl:  # noqa: BLE001
            _LOGGER.warning("Wattlas batterisalg: %s kunne ikke skrives: %r", e, fejl)


async def _tilstand(hass: HomeAssistant, wm: str, valg: str, tving: bool = False) -> bool:
    """Arbejdstilstanden skrives (kun ved ændring – tving: også når HA allerede viser den) og læses tilbage (højst kanalens vent_s – Solarman
    VENT_S). Enhver fejl (også en timeout fra Solarman, S4 5/12) = ikke sat."""
    from . import kontrol
    if not tving and _st(hass, wm) == valg:
        return True
    try:
        if wm.startswith("number."):  # (SunMate 1.1.1: tallet)
            await hass.services.async_call("number", "set_value", {"entity_id": wm, "value": float(valg)}, blocking=True)
        else:
            await hass.services.async_call("select", "select_option", {"entity_id": wm, "option": valg}, blocking=True)
    except Exception as e:  # noqa: BLE001
        _LOGGER.warning("Wattlas batterisalg: %s kunne ikke sættes til %s: %r", wm, valg, e)
        return False
    return await kontrol.vent(hass, [wm], lambda: _st(hass, wm) == valg, a.vent_s if (a := navne(hass)) else VENT_S)


async def _alle_sikre(hass: HomeAssistant) -> None:
    """Tilstanden kunne ikke bringes ud (eller står i brugerens egen Export First): ingen normale værdier – alle seks programmer effekt 0 og
    SOC ≥ nuværende (inv. 1)."""
    L = Laeser(hass)
    soc = tal(L.st(SOC), 100)
    await _skriv(hass, {**{f"number.wattlas_program_{i}_power": 0 for i in range(1, 7)},
                        **{f"number.wattlas_program_{i}_soc": int(_kap(soc, True)) for i in range(1, 7)
                           if not tal(L.st(f"number.wattlas_program_{i}_soc"), -1) >= soc}})


async def fremmed(hass: HomeAssistant, per: int | None = None) -> bool:
    """_fremmed under batterisalgets lås (reguleringen, selvforbruget og lytteren på arbejdstilstanden skriver aldrig samtidig)."""
    async with _laas(hass):
        return await _fremmed(hass, per)


def fremmed_aktiv(hass: HomeAssistant) -> bool:
    """A3 5/12: Wattlas har sat programmerne til 0 W for en Export First, der ikke er Wattlas' – inverteren er ikke givet tilbage, før de har
    selvforbrugets værdier igen (_fremmed gør det, når tilstanden er ude). Reparationen er gemt: mærket overlever en genstart."""
    return (bool(_d(hass).get("fremmed")) or ir.async_get(hass).async_get_issue(DOMAIN, FREMMED) is not None) and entitet(hass) is not None


async def _fremmed(hass: HomeAssistant, per: int | None = None) -> bool:
    """Inverteren står i Export First, som ikke er Wattlas' salg (brugerens egen, eller en anden styring): Wattlas skriver hverken tilstanden eller
    sine normale programværdier (15 % / 17 000 W ville sælge batteriet) – programmerne sættes sikre, og der kommer en reparation. Sand = så
    er det sket (gælder også med indstillingen fra). Er den ude af Export First igen, får programmerne selvforbrugets værdier (per: det aktive
    springes over – reguleringen skriver det)."""
    from . import kontrol
    wm = a.entitet if (a := vagt_navne(hass)) else None
    if wm is None or _st(hass, wm) != _ef(hass) or saelger(hass):
        kendt = wm is not None and Laeser(hass).st(wm) not in SPAERRET  # (kendt og ude – ikke blot utilgængelig: så står mærket)
        if wm is None or kendt or saelger(hass):
            var = _d(hass).pop("fremmed", None) or ir.async_get(hass).async_get_issue(DOMAIN, FREMMED) is not None  # (reparationen er gemt)
            _issue(hass, FREMMED, False)
            if kendt and var:
                await _tilbage(hass, per)
        return False
    if kontrol._skygge(hass):  # A8 5/12: i skygge skriver Wattlas intet – ingen reparation om 0 W, intet mærke
        _issue(hass, FREMMED, False)
        return True
    d, nu = _d(hass), Laeser(hass).nu().timestamp()
    d["fremmed"] = True
    if _issue(hass, FREMMED):
        _LOGGER.warning("Wattlas: %s står i %s (ikke Wattlas' salg) – Wattlas styrer ikke programmerne, de sættes til 0 W", wm, _ef(hass))
    if nu >= d.get("fremmed_igen", 0):  # (S10: et program, der ikke tager imod 0 W, skrives igen efter OPHOLD_S, ikke hver runde)
        await _alle_sikre(hass)
        L = Laeser(hass)
        sat = all(tal(L.st(f"number.wattlas_program_{i}_power"), 1) == 0 for i in range(1, 7))
        d["fremmed_igen"] = 0 if sat else nu + OPHOLD_S
    return True


async def _glem(hass: HomeAssistant) -> None:
    """Givet tilbage er bekræftet: brugerens tilstand glemmes – en senere Export First er så brugerens egen (S6/K2 5/12)."""
    if not saelger(hass) and Laeser(hass).st(BRUGERENS) not in SPAERRET:
        await indstilling.saet(hass, BRUGERENS, "")


async def _tilbage(hass: HomeAssistant, per: int | None = None) -> None:
    """Ude (tilstanden er brugerens): de andre programmer har stadig salgets 0 W (lukker for solen ved fuldt batteri, hvis HA dør) – de får
    selvforbrugets værdier (K5 5/12: også nødstoppets huskede afladegrænse), læst tilbage. Først så glemmes brugerens tilstand. per: det aktive
    program springes over (reguleringen skriver det lige bagefter – K15)."""
    from . import kontrol
    wm = entitet(hass)
    if wm is None or saelger(hass) or _st(hass, wm) in (*SPAERRET, _ef(hass)):
        return
    d, nu = _d(hass), Laeser(hass).nu().timestamp()
    d.pop("udsat_til", None)
    if nu < d.get("tilbage_igen", 0):  # (S10: et program, der ikke tager imod, skrives ikke hver runde – nyt forsøg efter OPHOLD_S)
        return
    try:
        ok = await kontrol.normale(hass, aflad_gemt=(getattr(hass.data.get("wattlas_noedstop"), "plan", None) or {}).get("aflad_w"), undtagen=per)
    except Exception as e:  # noqa: BLE001 (prøves igen: brugerens tilstand står stadig)
        _LOGGER.warning("Wattlas batterisalg: programmerne kunne ikke sættes tilbage: %r", e)
        ok = False
    if ok or kontrol._skygge(hass):  # (i skygge skriver Wattlas ikke programmerne – tilstanden og målingen er beviset)
        d.pop("tilbage_igen", None)
        await _glem(hass)
    else:
        d["tilbage_igen"] = nu + OPHOLD_S


def _brugerens(hass: HomeAssistant, wm: str) -> str:
    """Brugerens huskede tilstand – en, inverteren har, og aldrig "Export First"; ellers kanalens standard (Zero Export To CT)."""
    b, a = Laeser(hass).st(BRUGERENS), navne(hass)
    s = hass.states.get(wm)
    return b if b not in (*SPAERRET, a.salg) and (s is None or not (s.attributes.get("options") or wm.startswith("number.")) or _har(s, b)) else a.standard


def _besked_ud(hass: HomeAssistant, sikre: bool) -> None:
    """S9 5/12: første gang salget ikke kan stoppes – også på telefonen (venter ikke på beskeden). sikre: programmerne sættes til 0 W nu (A6)."""
    from . import kontrol
    hass.async_create_task(kontrol._job(kontrol._besked(
        hass, "Wattlas kan ikke stoppe salget fra batteriet", f"Inverteren står stadig i {_ef(hass)}, eller batteriet sælger stadig. "
        + ("Alle seks programmer er sat til 0 W. " if sikre else "") + "Sæt selv arbejdstilstanden tilbage i inverterens app. Wattlas prøver igen.",
        "wattlas_batterisalg"), "beskeden om batterisalget"), "wattlas_batterisalg_besked")


async def ud(hass: HomeAssistant, vent_s: float = 0, nedlukning: bool = False, per: int | None = None, udsat_til: float | None = None) -> bool:
    """Ud af salget (inv. 2): tilstanden tilbage til brugerens og læst tilbage FØR noget program skrives. Sand = programmerne må skrives
    normalt (Wattlas sælger ikke – AKTIV fra). Falsk: ikke bekræftet ude endnu (vent_s: så længe ventes der på den målte effekt); efter
    TJEK_UD_S uden bekræftelse: reparation, nyt forsøg og alle programmer sikre. udsat_til (K15): planen sælger igen fra næste halvtime – de
    andre programmer beholder 0 W til da, og der hviles ikke."""
    if _uden_tilstand(hass):  # S1 5/12: en kanal uden arbejdstilstand kan ikke have sat Export First – flaget ryddes, intet spærres
        if Laeser(hass).st(AKTIV) == "on":
            _LOGGER.warning("Wattlas batterisalg: kanalen har ingen arbejdstilstand – flaget 'sælger fra batteriet' ryddes")
            await indstilling.saet(hass, AKTIV, False)
        return True
    if not saelger(hass):
        return True
    async with _laas(hass):
        return await _ud(hass, vent_s, nedlukning, per, udsat_til)


async def _ud(hass: HomeAssistant, vent_s: float = 0, nedlukning: bool = False, per: int | None = None, udsat_til: float | None = None) -> bool:
    from . import kontrol
    L, d, nu = Laeser(hass), _d(hass), Laeser(hass).nu().timestamp()
    if not saelger(hass):
        return True
    wm = entitet(hass)
    if wm is None:  # (opsætningen kendes ikke – fx midt i en fjernelse: intet at skrive til)
        _LOGGER.warning("Wattlas batterisalg: arbejdstilstanden kendes ikke – sæt selv inverteren tilbage")
        _issue(hass, UD)
        return False
    bruger = _brugerens(hass, wm)
    if _norm(wm, L.st(wm)) != bruger and _norm(wm, L.st(wm)) not in (*SPAERRET, _ef(hass)):
        await indstilling.saet(hass, BRUGERENS, _norm(wm, L.st(wm)))  # brugeren har selv valgt en anden tilstand imens: det er den nye
    # S2 5/12: første gang i en udgang skrives tilstanden, også når HA allerede viser brugerens (en afbrudt skrivning af Export First kan være
    # nået frem, uden at HA ved det)
    elif not await _tilstand(hass, wm, bruger, tving="ud_t" not in d):
        if Laeser(hass).st(wm) in SPAERRET and nu - d.setdefault("ud_ukendt_t", nu) <= TJEK_UD_S:
            return False  # A6 5/12: valget er ukendt (fx Solarman ikke klar efter start) – ikke bekræftet endnu, ingen reparation før TJEK_UD_S
        _LOGGER.warning("Wattlas batterisalg: %s viser stadig %r – programmerne sættes sikre", wm, L.st(wm))
        if _issue(hass, UD):
            _besked_ud(hass, sikre=not nedlukning)
        if not nedlukning:
            await _alle_sikre(hass)
        return False
    d.pop("ud_ukendt_t", None)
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
        d.pop("ud_n", None)
        await indstilling.saet(hass, AKTIV, False)
        _issue(hass, UD, False)
        _LOGGER.info("Wattlas batterisalg: ude (%s), bekræftet på målt effekt", bruger)
        if udsat_til is not None:  # K15: næste halvtime sælger igen – de andre programmer står sikkert til da
            d["udsat_til"] = udsat_til
        else:
            await _tilbage(hass, per)
        return True
    n = d.get("ud_n", 0)
    if Laeser(hass).nu().timestamp() - d["ud_t"] > (TJEK_UD_S, *UD_IGEN_S)[min(n, len(UD_IGEN_S))]:
        # accepteret ≠ udført: tilstanden siger ude, men batteriet sælger stadig – nyt forsøg, længere imellem (S10 5/12)
        _LOGGER.warning("Wattlas batterisalg: %s viser %s, men batteriet sælger stadig – nyt forsøg, programmerne sikre", wm, L.st(wm))
        if _issue(hass, UD):
            _besked_ud(hass, sikre=True)
        if n == 0:
            d["fejl"] = d.get("fejl", 0) + 1
        d["ud_t"], d["ud_n"] = Laeser(hass).nu().timestamp(), n + 1
        await _tilstand(hass, wm, bruger, tving=True)
        await _alle_sikre(hass)
    return False


def _naeste_saelger(L: Laeser, v: dict) -> float | None:
    """K15 5/12: sælger planens næste halvtime også fra batteriet (mod et lavere mål)? Så sættes de andre programmer ikke tilbage imellem, og der
    hviles ikke – højst til lidt efter halvtimeskiftet (tidspunktet)."""
    if L.attr("sensor.emhass_gemt_plan", "schema") != 1:
        return None
    slot = (L.nu().timestamp() // 1800 + 1) * 1800
    for r in L.attr("sensor.emhass_gemt_plan", "rows") or []:
        if isinstance(r, (list, tuple)) and len(r) == 4 and tal(r[0], -1) == slot and all(er_tal(x) for x in r[1:]):
            if float(r[1]) >= MIN_W and -float(r[2]) >= MIN_W and maal_soc(L, {"maal": r[3]}) < maal_soc(L, v):
                return slot + 60
    return None


async def styr(hass: HomeAssistant, v: dict) -> bool:
    """Reguleringens runde (efter planens tal, før programmerne): sand = batterisalget har styret programmerne (reguleringen skriver dem ikke) –
    så er netladningen også slået fra (S1/S7 5/12: den står aldrig til, mens batterisalget har runden)."""
    from . import kontrol
    if await _styr(hass, v):
        await kontrol.kald(hass, "emhass_netopladning_fra")
        return True
    return False


async def _styr(hass: HomeAssistant, v: dict) -> bool:
    L, d, nu = Laeser(hass), _d(hass), Laeser(hass).nu().timestamp()
    per = int(v["periode"])
    _salgsloft_vagt(hass)
    if (wm := entitet(hass)) is None:
        return not await ud(hass)  # (kanalen kan ikke sælge: flaget ryddes; opsætningen ukendt: intet at gøre)
    if L.st(INDSTILLING) != "on":  # (slået fra: forsøgene tælles forfra, og et mislykket forsøgs reparationer forsvinder – K4 5/12)
        for k in ("fejl", "spaerret_til"):
            d.pop(k, None)
        _issue(hass, IND, False)
        _issue(hass, LOFT, False)
    if not saelger(hass):
        d.pop("genstart", None)  # (solgte ikke før genstarten – eller er ude nu)
        if await fremmed(hass, per):
            return True
        if _husket(L) and nu >= d.get("udsat_til", 0):  # (et salg eller forsøg er ude, men programmerne er ikke bekræftet normale endnu)
            async with _laas(hass):
                await _tilbage(hass, per)
    g = grund(L, v)
    if g is None and saelger(hass) and (d.get("genstart") or _norm(wm, L.st(wm)) != _ef(hass) or L.st(AKTIV) != "on"):
        g = "genstart – ud før noget andet" if d.get("genstart") else "ude af Export First (stop i gang, eller du har selv skiftet)"
    if g is None and not saelger(hass):
        if nu < d.get("spaerret_til", 0):
            g = "et forsøg mislykkedes – venter"
        elif nu - d.get("stop_t", 0) < OPHOLD_S and not nu < d.get("udsat_til", 0):
            g = "hvile efter sidste salg"
    if g is not None and g != d.get("grund") and L.st(INDSTILLING) == "on":  # (fejlfinding: hvorfor der ikke sælges – kun ved skift)
        _LOGGER.debug("Wattlas batterisalg: intet salg – %s", g)
    d["grund"] = g
    if g is not None:
        if saelger(hass):
            _LOGGER.info("Wattlas batterisalg: stop – %s", g)
            # review 1.1.2 fund 4: salget selv kan give eksporten over fasegrænsen (enfaset) – intet nyt forsøg i samme halvtime. Audit 7/12
            # fund 1 (bælte og seler): også ved eksportloftet – en sky-kant (sol 2 → 5 kW) gav ellers et forsøg over loftet hvert 5. min
            if g in ("fasegrænsen", "eksportloftet", "hovedsikringen"):
                _spaer(d, nu)
        return not await ud(hass, per=per, udsat_til=_naeste_saelger(L, v) if g == MAAL else None)
    async with _laas(hass):
        try:
            styret = await _ind(hass, L, v)
        except Exception:  # S4 5/12: en fejl midt i ind (ikke en afbrydelse) går den samme vej som et mislykket forsøg – ud, eller programmerne tilbage
            _LOGGER.exception("Wattlas batterisalg: fejl under ind – ud")
            return not await _mislykket(hass, per)
    if (hvorfor := d.pop("ned", None)) is not None:  # 1.1.3 (f): skruet ned – hjalp det ikke inden for NED_S, stoppes (uden låsen: et stop venter ikke)
        from . import kontrol
        if not await kontrol.vent(hass, [NET, MK, *FASER], lambda: _overskud(Laeser(hass))[0] <= 0, NED_S) and saelger(hass):
            _LOGGER.info("Wattlas batterisalg: stop – %s (skruet ned, men stadig over efter %s s)", hvorfor, NED_S)
            _spaer(d, Laeser(hass).nu().timestamp())
            return not await ud(hass, per=per)
    return styret


def _spaer(d: dict, nu: float) -> None:
    """Review 1.1.2 fund 4 + audit 7/12 fund 1: et stop ved fasegrænsen, eksportloftet eller hovedsikringen – intet nyt forsøg i samme halvtime."""
    d["spaerret_til"] = max(d.get("spaerret_til", 0), (nu // 1800 + 1) * 1800)


async def _mislykket(hass: HomeAssistant, per: int) -> bool:
    """Et forsøg gav ikke et bekræftet salg: ud (eller programmerne tilbage), og intet nyt forsøg i samme halvtime (K11); efter FORSOEG i træk
    intet salg resten af programperioden + reparation (S10 5/12). Sand = ude."""
    d, L = _d(hass), Laeser(hass)
    nu = L.nu()
    d["fejl"] = d.get("fejl", 0) + 1
    d["stop_t"] = t = nu.timestamp()
    d["spaerret_til"] = (t // 1800 + 1) * 1800
    if d["fejl"] >= FORSOEG:
        slut = next(h for h in (1, 5, 9, 13, 17, 21, 25) if h > nu.hour)  # (programmernes skift, strompris.periode)
        d["spaerret_til"] = max(d["spaerret_til"], (nu.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=slut)).timestamp())
        if _issue(hass, LOFT):
            _LOGGER.warning("Wattlas batterisalg: %s mislykkede forsøg i træk – intet salg resten af programperioden", d["fejl"])
    if saelger(hass):
        return await _ud(hass, 0, False, per)
    await _tilbage(hass, per)
    return True


def _plan_ok(hass: HomeAssistant, wm: str) -> bool:
    """S11 5/12: nødstoppets gemte plan sætter tilstanden tilbage FØRST (ellers ingen Export First). 1.1.3 kanaler med styring i Python
    (Growatt, SPH; 1.1.5 SolaX, Sofar, Solis, Huawei): valget er Wattlas' eget (findes ikke, når resten er død) – kanalens "slip" i planen skal
    have stop-kaldet (entiteten – eller tjenesten, Huawei: "huawei_solar.stop_forcible_charge")."""
    plan = getattr(hass.data.get("wattlas_noedstop"), "plan", None) or {}
    if (a := navne(hass)) is not None and a.stop:
        stop = {a.stop}  # 1.1.9: også navnet efter solax_modbus 2026.12.01 (Growatt – kanalens slip bruger det; maalekilde.navn)
        from . import maalekilde
        if (w := mellemled.WORK_MODE.get(indstilling.kanal_mappe(hass))) is not None and w.stop:
            stop.add(maalekilde.navn(maalekilde.erstatninger(hass), w.stop))
        return any(isinstance(k, list) and len(k) > 2 and stop & {(k[2] or {}).get("entity_id"), f"{k[0]}.{k[1]}"} for k in plan.get("slip") or [])
    inv = plan.get("inverter") or []
    return bool(inv) and list(inv[0][:2]) in (["select", "select_option"], ["number", "set_value"]) and (inv[0][2] or {}).get("entity_id") == wm


async def _ind(hass: HomeAssistant, L: Laeser, v: dict) -> bool:
    from . import kontrol, noedstop_plan
    wm, d, nu = entitet(hass), _d(hass), L.nu().timestamp()
    per, smaal = int(v["periode"]), maal_soc(L, v)
    ef = _ef(hass)
    inde = saelger(hass) and _norm(wm, L.st(wm)) == ef
    if inde and not d.get("bekraeftet"):  # inv. 4: ind bekræftes på målt eksport fra batteriet
        x, w = _eksport_fra_batteri(L, False), tal(L.st(f"number.wattlas_program_{per}_power"), 0)
        if x is not None and x > MARGEN_W and x >= min(500, w / 2):
            d["bekraeftet"] = True
            d.pop("fejl", None)
            _issue(hass, IND, False)
            _issue(hass, LOFT, False)
            _LOGGER.info("Wattlas batterisalg: sælger %.0f W fra batteriet (bekræftet)", x)
        elif nu - d.get("ind_t", nu) > BEKRAEFT_S:
            _LOGGER.warning("Wattlas batterisalg: %s gav intet salg inden for %s s – ud", ef, BEKRAEFT_S)
            _issue(hass, IND)
            return not await _mislykket(hass, per)
        elif "ind_t" not in d:
            d["ind_t"] = nu  # (efter en genstart: tælles fra nu)
    if not saelger(hass):  # inv. 3: brugerens egen tilstand huskes før første skrivning – aldrig Wattlas' Export First
        nu_tilstand = _norm(wm, L.st(wm))
        if nu_tilstand in SPAERRET:
            return False
        if nu_tilstand == ef:
            return await _fremmed(hass)  # (låsen holdes allerede)
        await kontrol.kald(hass, "emhass_netopladning_fra")  # S7 5/12: aldrig Export First med netladning til
        if not kontrol._netladning_fra(hass):
            _LOGGER.warning("Wattlas batterisalg: netladningen kunne ikke slås fra – ingen Export First")
            return False
        if L.st(BRUGERENS) != nu_tilstand:
            await indstilling.saet(hass, BRUGERENS, nu_tilstand)
        if Laeser(hass).st(BRUGERENS) != nu_tilstand:  # S5 5/12: den huskede tilstand er beviset bag Export First – læst tilbage
            _LOGGER.warning("Wattlas batterisalg: %s kan ikke huskes – ingen Export First", BRUGERENS)
            _issue(hass, IND)
            return not await _mislykket(hass, per)
    forrige = tal(L.st(f"number.wattlas_program_{per}_power")) if inde and d.get("per") == per else None
    w = effekt(L, v, forrige, d.get("eff_t", 0), nu, bool(d.get("bekraeftet")))
    if inde and forrige is not None and w < forrige and (o := _overskud(L))[0] > 0:
        # 1.1.3 (f): _styr ser efter, at det hjalp – og effekten skrues ikke op over det nedskruede resten af halvtimen (bælte og seler som
        # spærringen: en sky-kant gav ellers en runde over loftet ved hvert solspring)
        d.update(ned=o[1], ned_loft=w, ned_til=(nu // 1800 + 1) * 1800)
    oensket = programmer(L, per, smaal, w)
    await _skriv(hass, oensket)
    if forrige is None or w != forrige:
        d["eff_t"], d["per"] = nu, per
    L = Laeser(hass)
    if not sikre(L, per, smaal, w):  # inv. 2: programmerne er ikke læst tilbage – ingen Export First (eller ud igen)
        _LOGGER.warning("Wattlas batterisalg: programmerne er ikke læst tilbage – %s", "ud" if inde else "ingen Export First")
        return not await _mislykket(hass, per)
    if inde:
        return True
    await indstilling.saet(hass, AKTIV, True)  # flaget før skrivningen – gemt på disken nu (ikke om et minut) – og nødstoppets plan med tilstanden først
    if (lager := hass.data.get(indstilling.LAGER)) is not None:
        await lager[0].async_save(lager[1])
    if not hass.states.is_state(AKTIV, "on"):  # S5 5/12: flaget læst tilbage
        _LOGGER.warning("Wattlas batterisalg: %s kan ikke sættes – ingen Export First", AKTIV)
        _issue(hass, IND)
        return not await _mislykket(hass, per)
    await noedstop_plan.gem(hass)
    if not _plan_ok(hass, wm):
        _LOGGER.warning("Wattlas batterisalg: nødstoppets plan er ikke gemt med tilstanden først – ingen Export First")
        _issue(hass, IND)
        return not await _mislykket(hass, per)
    d.update(ind_t=nu, bekraeftet=False)
    d.pop("ud_t", None)
    if not await _tilstand(hass, wm, ef):
        _LOGGER.warning("Wattlas batterisalg: %s tog ikke imod %s", wm, ef)
        _issue(hass, IND)
        return not await _mislykket(hass, per)
    _LOGGER.info("Wattlas batterisalg: %s – program %s til %s %% med %s W", ef, per, smaal, w)
    return True


def i_plan(hass: HomeAssistant) -> tuple[str, str] | None:
    """Til nødstoppets plan: (arbejdstilstand, brugerens) når Wattlas kan have sat Export First (_vores – også den gemte, når resten er død)."""
    a = navne(hass)
    if a is None:
        return None
    wm = a.entitet
    b = _gemt_st(hass, BRUGERENS)
    if not _vores(_gemt_st(hass, AKTIV), _norm(wm, s.state) if (s := hass.states.get(wm)) else "", b, a.salg):
        return None
    # F4 (review 1.1.1): kun en husket værdi, inverteren har nu (kanalskift midt i et salg) – ellers kanalens standard
    s = hass.states.get(wm)
    gyldig = (er_tal(b) and (s is None or tal(s.attributes.get("min"), float(b)) <= float(b) <= tal(s.attributes.get("max"), float(b)))
              if wm.startswith("number.") else (s is None or b in (s.attributes.get("options") or [b])))
    return wm, (b if b not in (*SPAERRET, a.salg) and gyldig else a.standard)


def opret(hass: HomeAssistant) -> None:
    """Efter start: ud før noget andet, hvis Wattlas solgte før genstarten (AKTIV huskes) – og hvile, før der sælges igen."""
    from homeassistant.helpers.start import async_at_started
    _d(hass).update(stop_t=Laeser(hass).nu().timestamp(), genstart=True)

    async def startet(_hass: Any) -> None:
        if saelger(hass):
            _LOGGER.warning("Wattlas batterisalg: solgte før genstarten – tilstanden sættes tilbage")
            await ud(hass, TJEK_S)
    async_at_started(hass, startet)
    from . import kontrol

    @callback
    def valg(d) -> bool:  # (arbejdstilstanden slås op ved hver ændring: navnet kan skifte, når opsætningen ændres)
        return d.get("entity_id", "").startswith(("select.", "number."))

    @callback
    def skiftet(ev: Event) -> None:
        """Ekstra 2 (5/12): brugerens egen Export First – programmerne 0 W med det samme, ikke først ved næste regulering (op til 30 s med
        programmernes værdier, fx 17 kW)."""
        ny = ev.data.get("new_state")
        if ny is not None and _norm(ny.entity_id, ny.state) == _ef(hass) and ev.data.get("entity_id") == entitet(hass):
            hass.async_create_task(kontrol._job(_straks(hass), "batterisalget (en anden Export First)"), "wattlas_batterisalg_fremmed")
    hass.bus.async_listen(EVENT_STATE_CHANGED, skiftet, event_filter=valg)


async def _straks(hass: HomeAssistant) -> None:
    """Samme regler som reguleringens runde: kun når Wattlas styrer og har overtaget (ikke i skygge, ikke imod nødstoppet, ikke fjernet eller
    deaktiveret, kun mens HA kører – ikke under start og nedlukning) – og efter en runde, der er i gang (den kan skrive det aktive program
    efter os). _fremmed under låsen."""
    from . import kontrol
    from .noedstop_plan import noedstop_aktiv

    def maa() -> bool:
        return (hass.is_running and not saelger(hass) and not hass.data.get(indstilling.FJERNET) and not hass.data.get(kontrol.DEAKTIVERET)
                and not noedstop_aktiv(hass) and kontrol._on(hass, kontrol.STYRING) and kontrol._on(hass, kontrol.OVERTAGET)
                and not kontrol._skygge(hass) and bool(wm := entitet(hass)) and _st(hass, wm) == _ef(hass))
    if not maa():
        return
    await kontrol.vent_faerdig(hass, "emhass_reguler", 60)
    if maa():
        await fremmed(hass)
