"""Reguleringens beslutning i Python (omskrivningen fase 6 – før: variabel-trinene i script.emhass_reguler, emhass_forbindelse.yaml).
Hvert 30. s: hvilken række i den gemte plan gælder nu, fuldladning, tilsidesættelse/tidsregel, storm og elbil – og så ladebudgettet
(importloft, fasegrænse, batteriets egen grænse, plads til forbrugere og lader), ladestrømmen (op højst +10 A, ned med det samme) og om
netladningen må slås til. Som scriptets variabler tolkes hvert trin som et skabelonresultat. Skriver intet – tests/test_reguler.py
sammenligner med scriptets egne trin. Koblet på siden fase 6: kontrol._reguler (emhass_reguler, hvert 30. s fra drift.py) kalder koer()."""
from __future__ import annotations

import logging
import math
from typing import Any

from homeassistant.util import dt as dt_util

from . import indstilling, kontrol
from .kilder import as_datetime, as_timestamp
from .fasevagt import STOP as FASEVAERN, frossen
from .mellemled_entitet import modsagt
from .strompris import Laeser, er_tal, periode, som_skabelon, tal

_LOGGER = logging.getLogger(__name__)

# kanaler, hvor programmets effekt er et afladeloft (ikke kun en tærskel): her kan batteriet dække huset, mens bilen lader (18/12)
AFLADELOFT = ("deye_solarman", "deye_parallel", "deye_esphome", "huawei", "huawei_emma")
HUS_INDE = "wattlas_elbil_hus_inde"  # hass.data: forrige runde dækkede batteriet huset, mens bilen ladede (hysterese ind 1000 W / ud 500 W)


def _v(x: Any) -> Any:
    """Som et scripts variabel: resultatet skrives som tekst og tolkes igen (tal, sand/falsk, ordbøger)."""
    return som_skabelon(x if isinstance(x, str) else str(x))


def _ceil5(x: float) -> float:
    return math.ceil(x / 5) / 1 * 5  # (Jinjas round(0, 'ceil') giver et kommatal)


def _alder(L: Laeser, e: str) -> float | None:
    s = L._s(e)  # (et driftsflag: det gamle navn, mens de gamle pakker kører)
    return (L.nu() - s.last_changed).total_seconds() if s is not None else None


def _valgt(L: Laeser) -> dict:
    from . import batterisalg  # (1.1.3: eksportloftet aldrig over inverterens salgsloft)
    t = L.nu().timestamp()
    ct = as_timestamp(L.st("sensor.emhass_gemt_plan"), 0)
    age, slot = t - ct, (t // 1800) * 1800
    rows = []
    if L.attr("sensor.emhass_gemt_plan", "schema") == 1 and 0 <= age < 7200:
        for r in L.attr("sensor.emhass_gemt_plan", "rows") or []:
            if (isinstance(r, (list, tuple)) and len(r) == 4 and tal(r[0], -1) == slot and er_tal(r[1]) and er_tal(r[2]) and er_tal(r[3])
                    and -tal(L.st("number.wattlas_maks_ladeeffekt_w"), 0) <= float(r[1]) <= tal(L.st("number.wattlas_maks_afladeeffekt_w"), 0)
                    and -batterisalg.eksportloft(L, 0) <= float(r[2]) <= tal(L.st("number.wattlas_maks_netimport_w"), 0)
                    and 5 <= float(r[3]) <= 100):
                rows.append(r)
    valid = len(rows) == 1
    return {"mode": ("Frisk" if age < 720 and ct // 1800 == t // 1800 else "Reserve") if valid else "Ingen", "valid": valid,
            "row": rows[0] if valid else [], "created": ct, "age": age}


def beslut(L: Laeser) -> dict | None:
    """Scriptets variabler (trin 0–12 og 18), eller None, når scriptet stopper ved sine første betingelser."""
    st, nu = L.st, L.nu()
    hus_inde = L.hass.data.pop(HUS_INDE, False)  # (Fable-review 1.1.15 #4a) en runde, der stopper tidligt, efterlader ikke flaget – beskeden bruger det
    if not (st("binary_sensor.wattlas_konfigureret") == "on" or st("switch.emhass_har_overtaget") == "on"):
        return None
    if st("switch.emhass_styring_aktiv") != "on" or not (st("switch.emhass_har_overtaget") == "on" or st("switch.wattlas_skygge") == "on"):
        return None
    v: dict[str, Any] = {}
    v["selected"] = sel = _v(_valgt(L))
    t = nu.timestamp()
    v["plan_alder"] = _v(t - as_timestamp(st("datetime.emhass_plan_tid"), 0))
    h = nu.hour
    v["periode"] = periode(h)
    v["soc"] = soc = _v(tal(st("sensor.emhass_m_battery_soc"), -1))
    p_batt = _v(sel["row"][1] if sel["valid"] else 0)
    p_net = _v(sel["row"][2] if sel["valid"] else 0)
    maal = _v(sel["row"][3] if sel["valid"] else 15)
    v["drift_ok"] = (st("binary_sensor.wattlas_konfigureret") == "on" and sel["valid"] and st("binary_sensor.emhass_ui_data_frisk") == "on"
                     and st("binary_sensor.emhass_styrekanal_ok") == "on" and 0 <= soc <= 100)
    # fuldladning (cellebalancering)
    s = as_datetime(st("date.emhass_sidst_fuld"))
    v["fuld_kraevet"] = fk = st("switch.emhass_fuld_opladning") == "on" and s is not None and s.year > 2000 and (nu.date() - s.date()).days >= 7
    netlad_w = tal(st("number.wattlas_maks_netladeeffekt_w"), 0)
    fm = max(100 - soc, 0) * tal(st("number.wattlas_batteri_kwh"), 0) / 100 / 0.95 / max(netlad_w / 1000, 1) * 60
    from . import ladekurve
    if k := ladekurve.kurve(L.hass, t):  # 1.1.5: langs batteriets lærte ladekurve (toppen er langsommere) – uden kurve som før
        fm = ladekurve.minutter(k, soc, tal(st("number.wattlas_batteri_kwh"), 0), netlad_w)
    v["fuld_minutter"] = fm = _v(fm)
    v["fuld_aktiv"] = fa = fk and sel["valid"] and h < 6 and (h * 60 + nu.minute) >= 300 - tal(fm, 0)
    f = L.hass.states.get("binary_sensor.emhass_batteri_fuldt")
    v["fuld_hvile"] = fh = (fk and f is not None and f.state == "on" and (nu - f.last_changed).total_seconds() < 3600
                            and tal(st("sensor.emhass_ui_koebspris"), 9) < 4)
    p_batt = _v((0 if soc >= 100 else -netlad_w) if fa else (0 if fh and tal(p_batt, 0) > 150 else p_batt))
    p_net = _v(netlad_w if fa and soc < 100 else p_net)
    maal = _v(100 if fa or fh else maal)
    # tilsidesættelse > tidsregel > planen
    tilsid = st("binary_sensor.wattlas_tilsidesaettelse_aktiv") == "on"
    regel = st("sensor.wattlas_aktiv_regel")
    from . import batterisalg

    def valg(tilsid: bool) -> tuple[Any, Any]:
        return (_v(st("select.wattlas_tilsidesaettelse") if tilsid else regel if regel in ("lad", "ingen_netladning", "gem", "brug", "saelg") else "ingen"),
                _v(tal(st("number.wattlas_tilsidesaet_soc"), 80) if tilsid else max(20, min(100, tal(L.attr("sensor.wattlas_aktiv_regel", "soc"), 80)))))

    # "Bilen går forud" (valgt 6/12, standard): lader bilen over 1 kW, holder salget pause – en sælg-tilsidesættelse eller -regel gælder
    # så ikke (planen og de andre regler gælder; den holder heller ikke batteriet), til bilen er færdig
    bil = batterisalg.bil_forud(L)

    def saelg_ok(ts_soc: Any) -> bool:  # 1.1.2 "sælg batteriet": kun med *Må sælge fra batteriet* til og en kanal, der kan, ikke under fuldladningen
        # og ikke under målet (ellers holdt programmets SOC batteriet over det nuværende)
        return batterisalg.tilladt(L) and not fa and not fh and not bil and soc >= max(ts_soc, tal(st("number.wattlas_reserve"), 100))
    ts, ts_soc = valg(tilsid)
    hold = False
    if ts == "saelg" and tilsid and not saelg_ok(ts_soc):
        if batterisalg.tilladt(L) and not fa and not fh and not bil:  # kun under målet/reserven: tilsidesætter stadig og holder batteriet som "gem", men
            ts, hold = "gem", True                        # uden netladning, til den udløber (ellers ladede stormen til målet og slap igen)
        else:  # review 1.1.2 fund 1: en manuel sælg, der ikke kan gælde, tilsidesætter intet – reglerne og stormvarslet gælder
            tilsid = False
            ts, ts_soc = valg(False)
    regel_hold = False
    if ts == "saelg" and not saelg_ok(ts_soc):  # en sælg-regel, der ikke gælder: planen – men er den kun under sit mål/reserven (regler._regel
        # melder den så kun, når ingen anden regel gælder), holder den batteriet som den manuelle, til dens tidsrum slutter (valgt efter
        # Fable-reviewet: ellers lod planen fra nettet under målet og slap ved målet). Afgøres efter stormvarslet – det går forud for en regel
        regel_hold = batterisalg.tilladt(L) and not fa and not fh and not bil
        ts = "ingen"
    # stormvarsel
    sv = L.hass.states.get("binary_sensor.wattlas_storm")
    net_nede = all(tal(st(f"sensor.emhass_m_grid_current_v_l{i}"), 230) < 100 for i in (1, 2, 3))
    storm_ville = sv is not None and sv.state == "on" and not net_nede
    v["storm_tilsidesat"] = storm_ville and tilsid  # (valgt i review 1.1.2 fund 2: den manuelle vinder – koer() giver én besked)
    if storm_ville and not tilsid:
        res = tal(st("number.wattlas_reserve"), 15)
        r = min(max(res, 80), max(tal(st("number.wattlas_maks_soc"), 0) or 100, res))
        hus = tal(st("sensor.emhass_m_load_w_totalpower"), 0)
        eff = min(netlad_w, (tal(st("number.wattlas_import_graense_w"), 0) or 99999) - hus,
                  (3 * tal(st("number.wattlas_fase_graense_a"), 0) * 230 or 99999) - hus) * 0.8
        timer = (r - soc) / 100 * tal(st("number.wattlas_batteri_kwh"), 0) * 1000 / (eff * 0.95) if eff > 0 and soc < r else 0
        storm = {"paa": True, "r": r, "lad": soc < r and (eff <= 0 or st("switch.wattlas_netladning") == "on"
                                                          or as_timestamp(sv.attributes.get("fra"), 0) - t <= (timer + 1) * 3600)}
    else:
        storm = {"paa": False, "r": 0, "lad": False}
    v["storm"] = storm = _v(storm)
    if regel_hold and not storm["paa"]:
        ts, hold = "gem", True
    ts = _v("lad" if storm["lad"] else "gem" if storm["paa"] and soc <= storm["r"] and ts in ("ingen", "brug", "saelg") else "ingen" if storm["paa"] and ts in ("brug", "saelg") else ts)
    ts_soc = _v(storm["r"] if storm["lad"] else ts_soc)
    if ts == "lad":
        nb = p_batt if soc >= ts_soc else -netlad_w
    elif ts == "ingen_netladning":
        nb = 0 if tal(p_batt, 0) < -150 and tal(p_net, 0) > 150 else p_batt
    elif ts == "gem":
        nb = 0 if hold else min(tal(p_batt, 0), 0)
    elif ts == "brug":
        nb = min(tal(st("number.wattlas_maks_afladeeffekt_w"), 0) - 500, tal(st("sensor.emhass_ui_afladegraense_w"), 0)) if soc > 20 else 0
    elif ts == "saelg":  # planen "sælger" med afladegrænsen (ukendt = 0 = intet salg); batterisalg.grund afgør, om der faktisk sælges
        nb = min(tal(st("number.wattlas_maks_afladeeffekt_w"), 0), tal(st("sensor.emhass_ui_afladegraense_w"), 0))
        nb = max(0, nb) if math.isfinite(nb) else 0
    else:
        nb = p_batt
    if ts == "saelg":  # eksport = batteriets afladning + solen, højst eksportloftet (ukendt = 0 = intet salg)
        ud = min(nb + max(0, tal(st("sensor.emhass_solproduktion_samlet"), 0)), batterisalg.eksportloft(L, 0))
        p_net = -max(0, ud) if math.isfinite(ud) else 0
    p_net = _v(netlad_w if ts == "lad" and soc < ts_soc else p_net)
    maal = _v((ts_soc if soc < ts_soc else maal) if ts == "lad" else min(100, max(tal(maal, 15), _ceil5(soc))) if ts == "gem"
              else max(5, tal(st("number.wattlas_reserve"), 15)) if ts == "brug"
              else max(ts_soc, tal(st("number.wattlas_reserve"), 100)) if ts == "saelg" else maal)  # (ned til det valgte mål, aldrig under reserven)
    p_batt = _v(nb)
    v["ts"], v["ts_soc"] = ts, ts_soc
    # elbilen lader: bilen kun fra elnettet. (18/12) Ville planen bruge batteriet til huset, gør den det stadig – men højst husets eget
    # forbrug uden bilen (hele 500 W ned, så rest og udsving købes), så kun bilens strøm købes. Ukendt bil- eller husmåling: ingen afladning som før
    v["elbil"] = elbil = ts != "brug" and st("binary_sensor.wattlas_elbil_hold") == "on"
    v["elbil_hus_w"] = None
    if elbil:
        last, bil = st("sensor.emhass_m_load_w_totalpower"), st("sensor.wattlas_elbil_effekt")
        hus_w = math.floor(max(0.0, float(last) - float(bil)) / 500) * 500 if er_tal(last) and er_tal(bil) else 0
        # kun hvor programmets effekt er et afladeloft (Deye målt 7/12, Huawei: kanalstyring._aflad). Andre kanaler holder kun batteriet, når
        # effekten er < 50 W eller SOC ≤ målet – ellers kører inverteren frit og lader også bilen (Fable-review 1.1.13 #3). Ind ved 1000 W, ud
        # under 500 W, så Deyes program ikke skrives om, hver gang huset krydser 500 W (#5)
        loft_kanal = indstilling.kanal_mappe(L.hass) in AFLADELOFT
        ind_w = 500 if hus_inde else 1000  # (Fable-audit 1.1.13 #3: planens tal overskrives af hver ny plan – eget flag)
        if loft_kanal and tal(p_batt, 0) > 150 and ts in ("ingen", "ingen_netladning") and min(tal(p_batt, 0), hus_w) >= ind_w:  # (også når planen køber bilen fra nettet; aldrig 0 W: så lukker Deye for solen)
            p_batt = _v(min(tal(p_batt, 0), hus_w))
            v["elbil_hus_w"] = hus_w
        else:
            p_batt = _v(0 if tal(p_net, 0) > 150 and soc >= _ceil5(tal(maal, 15)) else min(tal(p_batt, 0), 0))
            maal = _v(min(100, max(tal(maal, 15), _ceil5(soc))))
    v["p_batt"], v["p_net"], v["maal"] = p_batt, p_net, maal
    L.hass.data[HUS_INDE] = v.get("elbil_hus_w") is not None
    # trin 18: fasevagt, ladebudget, ladestrøm og netladning
    ok = st("binary_sensor.emhass_ui_data_frisk") == "on"
    for i in (1, 2, 3):
        ps, vs = L.hass.states.get(f"sensor.emhass_m_external_ct_w_l{i}"), L.hass.states.get(f"sensor.emhass_m_grid_current_v_l{i}")
        if ps is None or vs is None or not er_tal(ps.state) or not er_tal(vs.state) or not 210 <= float(vs.state) <= 250:
            ok = False
    if frossen(L):  # 1.1.5: alle tre faser står stille, mens Wattlas styrer = ukendt (fasevagt.frossen)
        ok = False
    v["fase_ok"] = ok
    b, load, pv = tal(st("sensor.emhass_m_battery_output_w_power"), 0), tal(st("sensor.emhass_m_load_w_totalpower"), 0), tal(st("sensor.emhass_solproduktion_samlet"), 0)
    surplus = max(0, pv - load)
    netlad_on = st("switch.wattlas_netladning") == "on"
    existing = max(0, -b / 0.95 - surplus) if netlad_on else 0
    desired = max(0, -p_batt - surplus)
    reserve = 0
    for i in (1, 2, 3):
        if reserve == 0 and (a := _alder(L, f"number.wattlas_forbruger{i}_reserve")) is not None and a < 300 \
                and st(st(f"text.wattlas_forbruger{i}_entitet")) == "off":
            reserve = tal(st(f"number.wattlas_forbruger{i}_reserve"), 0)
    # laderens reserve: alder fra sidste melding (laderen melder den igen hvert trin, mens den er over 0 – audit 4/12 C6). De 300 s er stadig
    # sikringen mod en lader-styring, der er død
    if (s_ := L._s("number.wattlas_lader_reserve")) is not None and (L.nu() - s_.last_reported).total_seconds() < 300:
        reserve += tal(st("number.wattlas_lader_reserve"), 0)
    vb = tal(st("sensor.emhass_m_battery_voltage"), 0)
    hardware = max(0, min(tal(st("number.wattlas_maks_ladestroem_a"), 0), tal(st("sensor.wattlas_maks_ladestroem"), 0)) * vb / 0.95 - surplus)
    budget = tal(st("number.wattlas_import_graense_w"), 0) - tal(st("sensor.emhass_m_grid_out_total_power"), 99999) + existing - reserve
    for i in (1, 2, 3):
        p, vv = tal(st(f"sensor.emhass_m_external_ct_w_l{i}"), 99999), tal(st(f"sensor.emhass_m_grid_current_v_l{i}"), 0)
        budget = min(budget, 3 * (tal(st("number.wattlas_fase_graense_a"), 0) * vv - p) + existing - reserve)
    v["ladebudget_w"] = lb = _v(max(0, min(budget, desired, hardware)))
    current = tal(st("number.wattlas_netladestroem"), 0) if netlad_on else 0
    installed = tal(st("sensor.wattlas_maks_ladestroem"), 0)
    register_max, step = tal(L.attr("number.wattlas_netladestroem", "max"), 160), tal(L.attr("number.wattlas_netladestroem", "step"), 1)
    maks_a = tal(st("number.wattlas_maks_netladestroem_a"), 0)
    # et uendeligt tal eller nan i et af lofterne (fx en inverter, der melder inf): 0 A i stedet for en undtagelse, der stoppede reguleringen
    # (skabelonen fejlede også – bevidst forskel, sikker retning; test_fuzz_reguler)
    endelige = all(math.isfinite(x) for x in (maks_a, installed, register_max, current))  # (nan efter første led i min() ignoreres stille)
    target = min(maks_a, installed, register_max, current + 10,
                 math.floor(float(lb) * 0.95 / vb) / 1) if 45 <= vb <= 58 and endelige else 0
    ny = (math.floor(target / step) / 1 * step) if step > 0 else 0
    if current > 0 and ny > 0 and 0 <= ny - current < 10:
        la = current
    elif 0 < ny < current:  # ned med det samme – men til hele 5 A, så små udsving ikke skriver hver runde (målt: op til 157 skrivninger/døgn; audit 4/12 A3)
        la = math.floor(math.floor(ny / 5) * 5 / step) * step if step > 0 else 0  # (altid ≤ det beregnede)
    else:
        la = ny
    v["ladeamp"] = la = _v(la)
    nl = L.hass.states.get("switch.wattlas_netladning")
    v["netladning"] = (st("binary_sensor.wattlas_pv_maaling_ok") == "on" and p_batt < -150 and p_net > 150 and ok and float(la) >= 5
                       and (fa or ts == "lad" or st("switch.wattlas_netladning") != "off" or (nu - nl.last_changed).total_seconds() >= 600)
                       and 45 <= vb <= 58 and soc < min(100, _ceil5(maal))
                       # faseværnet fra elmåleren (valgfrit): over sikringen i 1 min / over fasegrænsen i 10 min – ingen netladning
                       and all(st(e) != "on" for e in FASEVAERN))
    v["fuld_kraevet"], v["fuld_aktiv"], v["fuld_hvile"] = _v(fk), _v(fa), _v(fh)
    return v


def _kap(maal: float, op: bool) -> Any:
    """Programmets SOC i hele 5 %: [100, [5, (maal / 5) | round(0, 'ceil'/'floor') * 5] | max] | min."""
    return min(100, max(5, (math.ceil(maal / 5) if op else math.floor(maal / 5)) / 1 * 5))


NAVNE = {"lad": "lad fra elnettet", "ingen_netladning": "ingen netopladning", "gem": "gem batteriet", "brug": "brug batteriet", "saelg": "sælg batteriet"}
STORM_BESKED = "wattlas_storm_besked"  # hass.data: (varslet, tilsidesættelsen) der sidst er givet besked om


def _storm_besked(hass, L: Laeser) -> None:
    """Valgt i review 1.1.2 fund 2: en manuel tilsidesættelse går forud for stormvarslet, men brugeren får besked (Seneste
    beskeder, notifikation og evt. push – tjenester.send_besked) – én gang pr. varsel og tilsidesættelse (en ny tilsidesættelse = ny besked)."""
    sv = hass.states.get("binary_sensor.wattlas_storm")
    ts, til = L.st("select.wattlas_tilsidesaettelse"), L.st("datetime.wattlas_tilsidesaet_til")
    noegle = (sv.last_changed.isoformat() if sv is not None else None, ts, til)
    if sv is None or hass.data.get(STORM_BESKED) == noegle:
        return
    hass.data[STORM_BESKED] = noegle

    def kl(x: Any) -> str | None:
        d = as_datetime(x) if x not in (None, "unknown", "unavailable") else None
        return f"{dt_util.as_local(d):%d/%m %H:%M}" if d is not None else None
    fra = kl(sv.attributes.get("fra"))
    tekst = (f"Stormvarsel{' fra ' + fra if fra else ''}, men din tilsidesættelse ({NAVNE.get(ts, ts)}) gælder til {kl(til) or 'den udløber'}. "
             "Stop den, hvis batteriet skal lades fuldt.")
    from . import tjenester
    hass.async_create_task(kontrol._job(tjenester.send_besked(hass, "Stormvarsel – din tilsidesættelse gælder", tekst, "wattlas_storm_tilsidesat"),
                                        "stormbeskeden"), "wattlas_storm_besked")


async def koer(hass, vente: dict | None = None) -> str | None:
    """Scriptets handlinger (trin 13–19): plan gyldig/ugyldig, planens tal, og så netladning eller program-SOC og -effekt – gennem de samme
    YAML-skrivere (emhass_skriv_tal, emhass_selvforbrug, emhass_netopladning_fra), som nødstoppet også bruger. Giver scriptets stop-tekst."""
    L = Laeser(hass)
    kald = hass.services.async_call
    try:
        v = vente if vente is not None else beslut(L)
    except (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError, AttributeError):
        # en værdi, beregningen ikke kan bruge: selvforbrug straks (ikke først når reguleringsvagten griber ind efter 3 min), og fejlen sendes
        # videre, så runden ikke tæller som gennemført – vagten giver så også besked (test_fuzz_reguler)
        _LOGGER.warning("Wattlas: reguleringen kunne ikke regnes – selvforbrug")
        await indstilling.saet(hass, "switch.emhass_plan_gyldig", False)
        await kontrol.kald(hass, "emhass_selvforbrug")
        raise
    from . import ladestroem, tidligtsalg
    try:  # 1.1.17: skal solen sælges, mens batteriet venter? (kanalens styring gør det; en fejl må aldrig stoppe reguleringen – flaget udløber)
        await tidligtsalg.afgoer(hass, v)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas: tidligt solsalg kunne ikke afgøres")
    if v is None:
        return "betingelse"
    try:  # 1.1.5: batteriets ladekurve læres af målingen (læser kun, skriver intet til udstyret – en fejl må aldrig stoppe reguleringen)
        from . import ladekurve
        ladekurve.laer(hass, L)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Wattlas: ladekurven kunne ikke læres", exc_info=True)
    if v.get("storm_tilsidesat"):
        _storm_besked(hass, L)

    async def skriv(entitet: str, vaerdi: Any) -> None:
        await kontrol.kald(hass, "emhass_skriv_tal", entitet=entitet, vaerdi=_v(vaerdi))
    if not v["drift_ok"]:
        await indstilling.saet(hass, "switch.emhass_plan_gyldig", False)
        await kontrol.kald(hass, "emhass_selvforbrug")
        return "Ingen brugbar tidsplan, målinger eller styrekanal. Selvforbrug forsøgt."
    await indstilling.saet(hass, "switch.emhass_plan_gyldig", True)
    for e, x in (("number.emhass_plan_batteri_w", v["p_batt"]), ("number.emhass_plan_net_w", v["p_net"]), ("number.emhass_plan_soc", v["maal"])):
        await indstilling.saet(hass, e, x)
    per, soc, maal, p_batt = v["periode"], v["soc"], v["maal"], v["p_batt"]
    # 1.1.0 salg fra batteriet (Deye via Solarman, 1.1.1 ESPHome): sælger planen nu, styrer batterisalget programmerne; ellers er tilstanden bragt ud og læst
    # tilbage, før noget program skrives herunder (står den stadig i Export First, er programmerne sat sikre og intet skrives)
    from . import batterisalg
    if await batterisalg.styr(hass, v):
        return None
    if v["netladning"]:
        try:
            await skriv("number.wattlas_netladestroem", int(float(v["ladeamp"])))
            await skriv(f"number.wattlas_program_{per}_soc", _kap(maal, True))
            if L.st("switch.wattlas_skygge") == "on" and L.st("switch.emhass_har_overtaget") != "on":
                if (L.attr("sensor.wattlas_skygge", "ville") or {}).get("switch.wattlas_netladning") != "on":
                    hass.bus.async_fire("wattlas_skygge", {"entitet": "switch.wattlas_netladning", "vaerdi": "on"})
                return "Skygge – netladningen slås ikke til."
            for i in range(1, 7):
                if i != int(per) and (L.st(e := f"switch.emhass_netladning_p{i}") != "off" or modsagt(hass, e, "off")):
                    await kald("switch", "turn_off", {"entity_id": f"switch.emhass_netladning_p{i}"}, blocking=True)
            if not tal(L.st("number.wattlas_netladestroem"), 9999) <= tal(v["ladeamp"], 0) + 0.5:
                await kontrol.kald(hass, "emhass_netopladning_fra")
                return "Ladestrømmen blev ikke sat – netladningen slås ikke til (prøves igen næste runde)."
            if L.st("switch.emhass_styring_aktiv") != "on":
                return "betingelse"
            await kald("switch", "turn_on", {"entity_id": ["switch.wattlas_netladning", f"switch.emhass_netladning_p{per}"]}, blocking=True)
            return None
        except Exception:  # bevidst forskel (scriptet stoppede blot): fejler en skrivning undervejs, slås netladningen fra, før fejlen sendes videre
            try:
                await kontrol.kald(hass, "emhass_netopladning_fra")
            except Exception:  # noqa: BLE001 (den oprindelige fejl er den vigtige; nødstop/vagt tager over)
                _LOGGER.exception("Wattlas: netladningen kunne ikke slås fra efter en fejl")
            raise
    await kontrol.kald(hass, "emhass_netopladning_fra")
    cap = math.floor(tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) / 500) / 1 * 500  # hele 500 W: Deyes tidsplan skrives ikke om for småting
    if v.get("elbil_hus_w"):
        # (18/12) bilen lader: batteriet dækker højst huset – Deye bruger effekten som afladningsloft (målt 7/12). Effekten skrives FØR SOC-bunden,
        # så bunden aldrig sænkes, mens loftet stadig er hele afladegrænsen. Ned straks, op først ved 1000 W mere (Deyes tidsplan skrives sjældnere)
        ny = min(cap, math.floor(p_batt / 500) * 500)
        nu_w = tal(L.st(f"number.wattlas_program_{per}_power"), -1)
        await skriv(f"number.wattlas_program_{per}_power", nu_w if 500 <= nu_w <= ny < nu_w + 1000 else ny)
        await skriv(f"number.wattlas_program_{per}_soc", _kap(maal, False))
        return None
    await skriv(f"number.wattlas_program_{per}_soc", 100 if soc >= 99 and p_batt <= 150 else _kap(maal, False))
    kap = _kap(maal, False)
    if p_batt > 150 and v["p_net"] is not None and abs(v["p_net"]) <= 50:
        effekt = cap
    elif kap >= 100 or soc <= kap or (soc >= 99 and p_batt <= 150) or (tidligtsalg.aktiv(hass) and ladestroem.entitet(hass)):
        effekt = cap  # batteriet kan ikke aflade under kapaciteten alligevel; 0 W her får Deye til at lukke for solen
    else:
        effekt = min(cap, max(0, math.floor(p_batt / 100) / 1 * 100))
    await skriv(f"number.wattlas_program_{per}_power", effekt)
    return None
