"""Reguleringens beslutning i Python (omskrivningen fase 6 – før: variabel-trinene i script.emhass_reguler, emhass_forbindelse.yaml).
Hvert 30. s: hvilken række i den gemte plan gælder nu, fuldladning, tilsidesættelse/tidsregel, storm og elbil – og så ladebudgettet
(importloft, fasegrænse, batteriets egen grænse, plads til forbrugere og lader), ladestrømmen (op højst +10 A, ned med det samme) og om
netladningen må slås til. Som scriptets variabler tolkes hvert trin som et skabelonresultat. Skriver intet – tests/test_reguler.py
sammenligner med scriptets egne trin. Ikke koblet på endnu: scriptet styrer stadig."""
from __future__ import annotations

import logging
import math
from typing import Any

from .kilder import as_datetime, as_timestamp
from .fasevagt import STOP as FASEVAERN
from .strompris import Laeser, er_tal, som_skabelon, tal

_LOGGER = logging.getLogger(__name__)


def _v(x: Any) -> Any:
    """Som et scripts variabel: resultatet skrives som tekst og tolkes igen (tal, sand/falsk, ordbøger)."""
    return som_skabelon(x if isinstance(x, str) else str(x))


def _ceil5(x: float) -> float:
    return math.ceil(x / 5) / 1 * 5  # (Jinjas round(0, 'ceil') giver et kommatal)


def _alder(L: Laeser, e: str) -> float | None:
    s = L.hass.states.get(e)
    return (L.nu() - s.last_changed).total_seconds() if s is not None else None


def _valgt(L: Laeser) -> dict:
    t = L.nu().timestamp()
    ct = as_timestamp(L.st("sensor.emhass_gemt_plan"), 0)
    age, slot = t - ct, (t // 1800) * 1800
    rows = []
    if L.attr("sensor.emhass_gemt_plan", "schema") == 1 and 0 <= age < 7200:
        for r in L.attr("sensor.emhass_gemt_plan", "rows") or []:
            if (isinstance(r, (list, tuple)) and len(r) == 4 and tal(r[0], -1) == slot and er_tal(r[1]) and er_tal(r[2]) and er_tal(r[3])
                    and -tal(L.st("number.wattlas_maks_ladeeffekt_w"), 0) <= float(r[1]) <= tal(L.st("number.wattlas_maks_afladeeffekt_w"), 0)
                    and -tal(L.st("number.wattlas_maks_eksport_w"), 0) <= float(r[2]) <= tal(L.st("number.wattlas_maks_netimport_w"), 0)
                    and 5 <= float(r[3]) <= 100):
                rows.append(r)
    valid = len(rows) == 1
    return {"mode": ("Frisk" if age < 720 and ct // 1800 == t // 1800 else "Reserve") if valid else "Ingen", "valid": valid,
            "row": rows[0] if valid else [], "created": ct, "age": age}


def beslut(L: Laeser) -> dict | None:
    """Scriptets variabler (trin 0–12 og 18), eller None, når scriptet stopper ved sine første betingelser."""
    st, nu = L.st, L.nu()
    if not (st("binary_sensor.wattlas_konfigureret") == "on" or st("input_boolean.emhass_har_overtaget") == "on"):
        return None
    if st("switch.emhass_styring_aktiv") != "on" or not (st("input_boolean.emhass_har_overtaget") == "on" or st("switch.wattlas_skygge") == "on"):
        return None
    v: dict[str, Any] = {}
    v["selected"] = sel = _v(_valgt(L))
    t = nu.timestamp()
    v["plan_alder"] = _v(t - as_timestamp(st("input_datetime.emhass_plan_tid"), 0))
    h = nu.hour
    v["periode"] = 6 if h < 1 else 1 if h < 5 else 2 if h < 9 else 3 if h < 13 else 4 if h < 17 else 5 if h < 21 else 6
    v["soc"] = soc = _v(tal(st("sensor.emhass_m_battery_soc"), -1))
    p_batt = _v(sel["row"][1] if sel["valid"] else 0)
    p_net = _v(sel["row"][2] if sel["valid"] else 0)
    maal = _v(sel["row"][3] if sel["valid"] else 15)
    v["drift_ok"] = (st("binary_sensor.wattlas_konfigureret") == "on" and sel["valid"] and st("binary_sensor.emhass_ui_data_frisk") == "on"
                     and st("binary_sensor.emhass_styrekanal_ok") == "on" and 0 <= soc <= 100)
    # fuldladning (cellebalancering)
    s = as_datetime(st("input_datetime.emhass_sidst_fuld"))
    v["fuld_kraevet"] = fk = st("switch.emhass_fuld_opladning") == "on" and s is not None and s.year > 2000 and (nu.date() - s.date()).days >= 7
    netlad_w = tal(st("number.wattlas_maks_netladeeffekt_w"), 0)
    v["fuld_minutter"] = fm = _v(max(100 - soc, 0) * tal(st("number.wattlas_batteri_kwh"), 0) / 100 / 0.95 / max(netlad_w / 1000, 1) * 60)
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
    ts = _v(st("input_select.wattlas_tilsidesaettelse") if tilsid else regel if regel in ("lad", "ingen_netladning", "gem", "brug") else "ingen")
    ts_soc = _v(tal(st("input_number.wattlas_tilsidesaet_soc"), 80) if tilsid else max(20, min(100, tal(L.attr("sensor.wattlas_aktiv_regel", "soc"), 80))))
    # stormvarsel
    sv = L.hass.states.get("binary_sensor.wattlas_storm")
    net_nede = all(tal(st(f"sensor.emhass_m_grid_current_v_l{i}"), 230) < 100 for i in (1, 2, 3))
    if sv is not None and sv.state == "on" and not net_nede and not tilsid:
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
    ts = _v("lad" if storm["lad"] else "gem" if storm["paa"] and soc <= storm["r"] and ts in ("ingen", "brug") else "ingen" if storm["paa"] and ts == "brug" else ts)
    ts_soc = _v(storm["r"] if storm["lad"] else ts_soc)
    if ts == "lad":
        nb = p_batt if soc >= ts_soc else -netlad_w
    elif ts == "ingen_netladning":
        nb = 0 if tal(p_batt, 0) < -150 and tal(p_net, 0) > 150 else p_batt
    elif ts == "gem":
        nb = min(tal(p_batt, 0), 0)
    elif ts == "brug":
        nb = min(tal(st("number.wattlas_maks_afladeeffekt_w"), 0) - 500, tal(st("sensor.emhass_ui_afladegraense_w"), 0)) if soc > 20 else 0
    else:
        nb = p_batt
    p_net = _v(netlad_w if ts == "lad" and soc < ts_soc else p_net)
    maal = _v((ts_soc if soc < ts_soc else maal) if ts == "lad" else min(100, max(tal(maal, 15), _ceil5(soc))) if ts == "gem"
              else max(5, tal(st("number.wattlas_reserve"), 15)) if ts == "brug" else maal)
    p_batt = _v(nb)
    v["ts"], v["ts_soc"] = ts, ts_soc
    # elbilen lader: ingen afladning
    v["elbil"] = elbil = ts != "brug" and st("binary_sensor.wattlas_elbil_hold") == "on"
    if elbil:
        p_batt = _v(0 if tal(p_net, 0) > 150 and soc >= _ceil5(tal(maal, 15)) else min(tal(p_batt, 0), 0))
        maal = _v(min(100, max(tal(maal, 15), _ceil5(soc))))
    v["p_batt"], v["p_net"], v["maal"] = p_batt, p_net, maal
    # trin 18: fasevagt, ladebudget, ladestrøm og netladning
    ok = st("binary_sensor.emhass_ui_data_frisk") == "on"
    for i in (1, 2, 3):
        ps, vs = L.hass.states.get(f"sensor.emhass_m_external_ct_w_l{i}"), L.hass.states.get(f"sensor.emhass_m_grid_current_v_l{i}")
        if ps is None or vs is None or not er_tal(ps.state) or not er_tal(vs.state) or not 210 <= float(vs.state) <= 250:
            ok = False
    v["fase_ok"] = ok
    b, load, pv = tal(st("sensor.emhass_m_battery_output_w_power"), 0), tal(st("sensor.emhass_m_load_w_totalpower"), 0), tal(st("sensor.emhass_solproduktion_samlet"), 0)
    surplus = max(0, pv - load)
    netlad_on = st("switch.wattlas_netladning") == "on"
    existing = max(0, -b / 0.95 - surplus) if netlad_on else 0
    desired = max(0, -p_batt - surplus)
    reserve = 0
    for i in (1, 2, 3):
        if reserve == 0 and (a := _alder(L, f"input_number.wattlas_forbruger{i}_reserve")) is not None and a < 300 \
                and st(st(f"text.wattlas_forbruger{i}_entitet")) == "off":
            reserve = tal(st(f"input_number.wattlas_forbruger{i}_reserve"), 0)
    if (a := _alder(L, "input_number.wattlas_lader_reserve")) is not None and a < 300:
        reserve += tal(st("input_number.wattlas_lader_reserve"), 0)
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
    v["ladeamp"] = la = _v(current if current > 0 and ny > 0 and 0 <= ny - current < 10 else ny)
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
        await kald("input_boolean", "turn_off", {"entity_id": "input_boolean.emhass_plan_gyldig"}, blocking=True)
        await kald("script", "emhass_selvforbrug", {}, blocking=True)
        raise
    if v is None:
        return "betingelse"

    async def skriv(entitet: str, vaerdi: Any) -> None:
        await kald("script", "emhass_skriv_tal", {"entitet": entitet, "vaerdi": _v(vaerdi)}, blocking=True)
    if not v["drift_ok"]:
        await kald("input_boolean", "turn_off", {"entity_id": "input_boolean.emhass_plan_gyldig"}, blocking=True)
        await kald("script", "emhass_selvforbrug", {}, blocking=True)
        return "Ingen brugbar tidsplan, målinger eller styrekanal. Selvforbrug forsøgt."
    await kald("input_boolean", "turn_on", {"entity_id": "input_boolean.emhass_plan_gyldig"}, blocking=True)
    for e, x in (("input_number.emhass_plan_batteri_w", v["p_batt"]), ("input_number.emhass_plan_net_w", v["p_net"]), ("input_number.emhass_plan_soc", v["maal"])):
        await kald("input_number", "set_value", {"entity_id": e, "value": x}, blocking=True)
    periode, soc, maal, p_batt = v["periode"], v["soc"], v["maal"], v["p_batt"]
    if v["netladning"]:
        try:
            await skriv("number.wattlas_netladestroem", int(float(v["ladeamp"])))
            await skriv(f"number.wattlas_program_{periode}_soc", _kap(maal, True))
            if L.st("switch.wattlas_skygge") == "on" and L.st("input_boolean.emhass_har_overtaget") != "on":
                if (L.attr("sensor.wattlas_skygge", "ville") or {}).get("switch.wattlas_netladning") != "on":
                    hass.bus.async_fire("wattlas_skygge", {"entitet": "switch.wattlas_netladning", "vaerdi": "on"})
                return "Skygge – netladningen slås ikke til."
            for i in range(1, 7):
                if i != int(periode) and L.st(f"switch.emhass_netladning_p{i}") != "off":
                    await kald("switch", "turn_off", {"entity_id": f"switch.emhass_netladning_p{i}"}, blocking=True)
            if not tal(L.st("number.wattlas_netladestroem"), 9999) <= tal(v["ladeamp"], 0) + 0.5:
                await kald("script", "emhass_netopladning_fra", {}, blocking=True)
                return "Ladestrømmen blev ikke sat – netladningen slås ikke til (prøves igen næste runde)."
            if L.st("switch.emhass_styring_aktiv") != "on":
                return "betingelse"
            await kald("switch", "turn_on", {"entity_id": ["switch.wattlas_netladning", f"switch.emhass_netladning_p{periode}"]}, blocking=True)
            return None
        except Exception:  # bevidst forskel (scriptet stoppede blot): fejler en skrivning undervejs, slås netladningen fra, før fejlen sendes videre
            try:
                await kald("script", "emhass_netopladning_fra", {}, blocking=True)
            except Exception:  # noqa: BLE001 (den oprindelige fejl er den vigtige; nødstop/vagt tager over)
                _LOGGER.exception("Wattlas: netladningen kunne ikke slås fra efter en fejl")
            raise
    await kald("script", "emhass_netopladning_fra", {}, blocking=True)
    await skriv(f"number.wattlas_program_{periode}_soc", 100 if soc >= 99 and p_batt <= 150 else _kap(maal, False))
    cap = math.floor(tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) / 500) / 1 * 500  # hele 500 W: Deyes tidsplan skrives ikke om for småting
    kap = _kap(maal, False)
    if p_batt > 150 and v["p_net"] is not None and abs(v["p_net"]) <= 50:
        effekt = cap
    elif kap >= 100 or soc <= kap or (soc >= 99 and p_batt <= 150):
        effekt = cap  # batteriet kan ikke aflade under kapaciteten alligevel; 0 W her får Deye til at lukke for solen
    else:
        effekt = min(cap, max(0, math.floor(p_batt / 100) / 1 * 100))
    await skriv(f"number.wattlas_program_{periode}_power", effekt)
    return None
