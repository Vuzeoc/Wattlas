"""Tidligt solsalg (1.1.17, eksperimentel, standard fra): solen sælges, mens prisen er høj, og batteriet fyldes af solen senere samme dag.

Planen (EMHASS og den lette hjerne) regner det allerede ud: halve timer med salg, hvor batteriet står stille. Men inverteren lader selv batteriet
af solen først. Her afgøres hver runde, om batteriet skal holdes stille nu; kanalens styring gør det med sin egen "hold batteriet" (kanalstyring).
Kanaler, hvor inverteren selv går tilbage til normal drift, når Wattlas tier (KANALER) – og Deye via Solarman, som ingen nedtælling har: der sænkes
batteriets ladestrøm i stedet, ikke til 0 (ladestroem.py).

Svigt: HA dør → inverterens nedtælling (Deye: batteriet lader langsomt, til HA kører igen) · reguleringen dør → aktiv() falder efter FRISK_S · ukendt tal → batteriet lader som normalt · ordren
virker ikke (batteriet lader eller aflader), eller solen falder (skygge, eller inverteren lukker ned for den) → resten af halvtimen lader batteriet · genstart → fra, til næste runde."""
from __future__ import annotations

import logging
import math

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import batterisalg, indstilling, ladestroem
from .noedstop_plan import noedstop_aktiv
from .strompris import Laeser, logbog, tal

_LOGGER = logging.getLogger(__name__)
INDSTILLING = "switch.wattlas_tidligt_solsalg"    # brugerens valg (standard fra)
AKTIV = "switch.wattlas_tidligt_solsalg_aktiv"    # batteriet holdes stille nu (udløser også kanalens styring ved skift)
KANALER = ("growatt", "solax", "solis")
DATA = "wattlas_tidligt_solsalg"  # hass.data: t, siden, slot, pv0, sol0, daarlig, fejl, laast_til, slip_til, skift
STILLE_W = 150        # planens "batteriet står stille" (samme tal som reguleringens)
MIN_GEVINST = 0.10    # kr./kWh: så meget mere skal salget give nu end der, hvor solen ellers fylder batteriet
SOL_MARGEN = 1.5      # solen skal efter prognosen række så mange gange til det, batteriet mangler senere
FRISK_S = 90          # reguleringen kører hvert 30. s
OVERSKUD_W = 200      # samme grænse som kanalernes
KONTROL_S = 180       # så længe har kanalen (hvert minut) og målingen til at følge med
SLIP_S = 180          # efter et mislykket forsøg køres der frit så længe (kanalen kører hvert minut)
DEYE_W = 1200         # Deye: batteriet lader stadig med ca. 500 W – under det er der for lidt at sælge til en skrivning i inverteren
DEYE_SKIFT = 6        # Deye: så mange gange i døgnet sænkes ladestrømmen (inverterens hukommelse slides)
FORSOEG = 3           # mislykkede i træk, før der holdes fri i et døgn


def kan(hass: HomeAssistant) -> bool:
    return indstilling.kanal_mappe(hass) in KANALER or ladestroem.entitet(hass) is not None


def halvtimer(plan: dict, salg: list) -> list[int]:
    """Planens halve timer (start-tidsstempel), hvor solen skal sælges, mens batteriet venter: planen sælger, batteriet står stille, solen fylder
    det senere samme dag, salget giver mindst MIN_GEVINST mere nu, og solen rækker SOL_MARGEN gange til det (en sky må ikke give et tomt batteri)."""
    b, g = plan["p_batt_forecast"], plan["p_grid_forecast"]
    n = min(len(b), len(g), len(salg))
    dag = [dt_util.as_local(dt_util.utc_from_timestamp(b[i][0])).date() for i in range(n)]
    ud = []
    for i in range(n):
        if abs(b[i][1]) > STILLE_W or g[i][1] >= -STILLE_W:
            continue
        senere = [j for j in range(i + 1, n) if dag[j] == dag[i]]
        lad = [(j, -b[j][1]) for j in senere if b[j][1] < -STILLE_W and g[j][1] <= STILLE_W]  # (lades der fra nettet, er prisen købsprisen)
        w = sum(x for _, x in lad)
        if w <= 0 or salg[i] - sum(salg[j] * x for j, x in lad) / w < MIN_GEVINST:
            continue
        # (planens egen balance: −(batteri + net) = solen minus alt, hvad planen vil bruge – også elbil og fleksible forbrugere)
        if sum(max(0.0, -(b[j][1] + g[j][1])) for j in senere) >= SOL_MARGEN * w:
            ud.append(int(b[i][0]))
    return ud


def aktiv(hass: HomeAssistant) -> bool:
    """Til kanalen: skal batteriet holdes stille, selvom der er soloverskud? Kun mens reguleringen siger det hver runde."""
    L = Laeser(hass)
    return L.st(AKTIV) == "on" and 0 <= L.nu().timestamp() - hass.data.get(DATA, {}).get("t", 0) <= FRISK_S


def slipper(hass: HomeAssistant) -> bool:
    """Til kanalen: et forsøg virkede ikke – kør frit, til solen er tilbage (ellers holdt dens egen "hold batteriet" fast i en sol, der er lukket ned)."""
    return Laeser(hass).nu().timestamp() < hass.data.get(DATA, {}).get("slip_til", 0)


def grund(L: Laeser, v: dict | None) -> str | None:
    """None = solen skal sælges nu, mens batteriet venter; ellers hvorfor ikke."""
    st = L.st
    if st(INDSTILLING) != "on" or not kan(L.hass):
        return "slået fra"
    if v is None or noedstop_aktiv(L.hass) or st("switch.wattlas_skygge") != "off" or st("switch.emhass_styring_aktiv") != "on" \
            or st("switch.emhass_har_overtaget") != "on":
        return "Wattlas styrer ikke"
    sel = v.get("selected") or {}
    if not v.get("drift_ok") or not sel.get("valid") or not tal(sel.get("age"), 1e9) < 720:
        return "plan, målinger eller styrekanal ikke friske"
    if v["ts"] != "ingen" or v["storm"]["paa"] or v["elbil"] or v["fuld_aktiv"] or v["fuld_hvile"] or v["netladning"] or batterisalg.saelger(L.hass):
        return "tilsidesat (regel, storm, elbil, fuldladning eller salg fra batteriet)"
    if sel["row"][0] not in (L.attr("sensor.emhass_gemt_plan", "tidligt_solsalg") or []) or abs(v["p_batt"]) > STILLE_W or v["p_net"] >= -STILLE_W:
        return "ikke i planen nu"
    # (solsalgs-kontakten er utilgængelig, når din inverter ikke har en eksportgrænse slået til: så løber solen frit ud – kun "off" er stoppet)
    if not tal(st("sensor.emhass_ui_salgspris"), 0) > 0 or st("switch.wattlas_solsalg") == "off" or st("binary_sensor.wattlas_solsalg_stoppet") != "off" \
            or st("sensor.wattlas_aktiv_regel") == "solsalg_stop":
        return "solsalget er stoppet"
    if ladestroem.entitet(L.hass):
        if st("switch.wattlas_solsalg") != "on":  # (Deye: kontakten findes altid – ukendt er ikke til)
            return "solsalget er stoppet"
        if not 45 <= tal(st("sensor.emhass_m_battery_voltage"), 0) <= 58:
            return "batteriets spænding er ukendt eller ikke 48 V"
    if not tal(st("number.wattlas_reserve"), 100) < v["soc"] < 99:
        return "batteriet er under reserven eller fuldt"
    tal_ = [tal(st(e)) for e in (batterisalg.PV, "sensor.emhass_m_load_w_totalpower", batterisalg.BATT)]
    if st("binary_sensor.wattlas_pv_maaling_ok") != "on" or any(x is None or not math.isfinite(x) for x in tal_):
        return "måling mangler"
    return None


async def afgoer(hass: HomeAssistant, v: dict | None) -> None:
    """Hver runde (reguler.koer): flaget til kanalen – og kontrollen på målt effekt (accepteret er ikke udført)."""
    L, d = Laeser(hass), hass.data.setdefault(DATA, {})
    if L.st(INDSTILLING) == "off":
        d.clear()  # (fra og til starter forfra – også efter et døgns fri)
    nu, hvorfor = L.nu().timestamp(), grund(L, v)
    # Deye: batteriet får stadig den sænkede ladestrøm
    deye, i_dag = ladestroem.entitet(hass) is not None, L.nu().date()
    rest = ladestroem.LAV_A * tal(L.st("sensor.emhass_m_battery_voltage"), 0) * 1.1 if deye else 0
    mindst = DEYE_W if deye else OVERSKUD_W
    if hvorfor is None and deye and "siden" in d and nu - d.get("t", nu) > FRISK_S:
        hvorfor = "reguleringen stod stille"  # (uret har givet ladestrømmen tilbage: et nyt hold tælles med i døgnets)
    if hvorfor is None and nu < d.get("laast_til", 0):
        hvorfor = "venter efter et forsøg"
    if hvorfor is None:
        slot = v["selected"]["row"][0]
        pv, hus, b = (tal(L.st(e), 0) for e in (batterisalg.PV, "sensor.emhass_m_load_w_totalpower", batterisalg.BATT))
        sol = pv - hus
        if sol >= 0.95 * (batterisalg.eksportloft(L, 0) or 0):  # resten af solen kan ikke sælges: batteriet tager den
            hvorfor, d["laast_til"] = "eksportloftet er nået", slot + 1800
        elif "siden" not in d:
            if sol < mindst:
                hvorfor = "intet soloverskud"
            elif deye and (n := d.get("skift", (i_dag, 0))) >= (i_dag, DEYE_SKIFT):
                hvorfor = "ladestrømmen er sænket nok gange i dag"
            else:
                if deye:
                    d["skift"] = (i_dag, n[1] + 1 if n[0] == i_dag else 1)
                d.update(siden=nu, slot=slot, pv0=pv, sol0=sol, daarlig=0)
        else:
            faldet = pv < d["pv0"] - 0.7 * d["sol0"]  # en sky – eller inverteren lukker ned for solen (husets eget forbrug tæller ikke)
            if sol < mindst and not faldet:
                d.update(siden=nu, daarlig=0)  # huset bruger solen lige nu: kanalen kører som normalt, og kontrollen begynder forfra
            elif nu - d["siden"] >= KONTROL_S:
                if faldet or max(b, -b - rest) > max(500.0, 0.3 * sol):  # (batteriet lader – eller aflader – selvom det skulle stå stille)
                    d["daarlig"] += 1
                else:
                    d.update(daarlig=0, fejl=0)
                    if slot != d["slot"]:
                        d.update(slot=slot, pv0=pv, sol0=sol)
            if d["daarlig"] >= 2:
                d["fejl"] = d.get("fejl", 0) + 1
                hvorfor, d["laast_til"], d["slip_til"] = "virkede ikke", slot + 1800, nu + SLIP_S
                if d["fejl"] >= FORSOEG:
                    d.update(laast_til=nu + 86400, fejl=0)
                    tekst = "tidligt solsalg holder fri i et døgn: batteriet blev ikke holdt stille, eller solen faldt, tre gange i træk"
                    _LOGGER.warning("Wattlas: %s", tekst)
                    await logbog(hass, {"name": "Wattlas", "entity_id": INDSTILLING, "message": tekst})

    async def flag(til: bool) -> None:
        if (Laeser(hass).st(AKTIV) == "on") != til and L.st(AKTIV) in ("on", "off"):
            await indstilling.saet(hass, AKTIV, til)
    if hvorfor is None:
        d["t"] = nu
        await flag(True)  # (før ladestrømmen: dens ur sætter den ellers tilbage)
        if deye and not (aktiv(hass) and await ladestroem.saet(hass, True)):
            hvorfor = "ladestrømmen kunne ikke sænkes, eller du har selv ændret den"
    if hvorfor is not None:
        if deye and "siden" in d:  # (tidligst igen næste halve time: få skrivninger)
            d["laast_til"] = max(d.get("laast_til", 0), (nu // 1800 + 1) * 1800)
        for k in ("t", "siden", "slot", "pv0", "sol0", "daarlig"):
            d.pop(k, None)
        await flag(False)
        if deye:
            await ladestroem.saet(hass, False)
