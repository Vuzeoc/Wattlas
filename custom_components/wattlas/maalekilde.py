"""Kanalernes målekilde (sensor.emhass_maalekilde) i Python (omskrivningen fase 7 – før: trigger-skabelonen i hver kanals
emhass_maalinger.yaml). Hvert 10. s og ved start vælges kilden, og målingerne lægges i egenskaben `values`, som de 14 målesensorer
(maalinger.py) læser. Alle 12 kanaler: Deye-familien (Deye via Solarman, Deye ESPHome, Deye parallel og SunMate) har to kilder –
Deyes egen hjemmemåler først, når den har været frisk i 60 s, ellers reservekilden; en husforbrug under −200 W (omvendt strømtang) afviser
kilden efter 2 min (også Sonnen). De øvrige har én kilde med kanalens eget regnestykke/kommando-tjek (_en_kilde).
Bevidst forskel: er_tal() afviser sand/falsk, HA's is_number() gør ikke (True = 1) – et tal, der er en bool, er en fejl i kilden; det giver
her ingen kilde (mindre styring), i skabelonen en gyldig. Ret det ikke tilbage. Facit: tests/tvilling/kanaler_fase7/<kanal>.yaml, tvilling: tests/test_maalekilde.py."""
from __future__ import annotations

import logging
import math

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import kanaldata
from .kanaldata import ESPHOME, MAPPING, SOLARMAN
from .strompris import Beskrivelse, Laeser, er_tal, som_skabelon, tal

_LOGGER = logging.getLogger(__name__)
MK = "sensor.emhass_maalekilde"
DEYE = "sensor.deye_home_monitor_"  # Deyes hjemmemåler (kilden "Deye")
REQUIRED = ("load_w_totalpower", "grid_out_total_power", "external_ct_w_l1", "external_ct_w_l2", "external_ct_w_l3", "grid_current_v_l1",
            "grid_current_v_l2", "grid_current_v_l3", "battery_output_w_power", "battery_soc", "battery_voltage")
FAST = REQUIRED[:8]


def _har(L: Laeser, e: str) -> bool:
    """Som has_value()."""
    return L.hass.states.get(e) is not None and L.st(e) not in ("unknown", "unavailable")


def erstatninger(hass) -> dict:
    """Installerens navne-erstatninger for den installerede kanal (pladsholder → brugerens prefix, i samme rækkefølge som i filerne)."""
    from . import installer, opsaetning
    d = opsaetning(hass)
    std = installer.KANALER.get(d.get("kanal"), (None, None))[1] if d else None
    erst = {std: d.get("prefix") or std, **(d.get("ekstra") or {})} if std else {}
    if std == "min_growatt":
        erst[HELE] = _growatt_vpp(hass, erst)
    return erst


# 1.1.9: solax_modbus 2026.12.01 gav Growatts VPP-entiteter nye nøgler (unique_id = <forbindelse>_<nøgle>). Efter en opdatering får de nye et
# andet entity_id (fx _2) – de gamle står tilbage som gendannede; ved en ny installation hedder to af dem noget andet. Kanalens navn → ny nøgle.
GROWATT_VPP = {f"{dom}.min_growatt_{gl}": ny for dom, gl, ny in (
    ("number", "vpp_power", "vpp_power_vpp"), ("number", "vpp_time", "vpp_time_vpp"), ("select", "vpp_remote_control", "vpp_remote_control_vpp"),
    ("select", "vpp_status", "vpp_status_vpp"), ("select", "vpp_allow_ac_charging", "allow_ac_charging_vpp"),
    ("number", "vpp_ac_charge_max_power_2", "ac_charge_max_power_2_vpp"))}
# 1.1.11: … og de to, der er ens i begge versioner. En enhed, der i HA hedder noget andet end dine sensorer (fx med "Inverter" bagefter), giver dem
# et andet entity_id – nøglen er den samme
GROWATT_STYR = {**GROWATT_VPP, "number.min_growatt_grid_export_limit": None, "select.min_growatt_limit_grid_export": None}
HELE = "="  # (erstatningernes nøgle for hele navne – aldrig en pladsholder)
# 1.1.11: trefaset GEN3 med VPP (fx SPH 10000TL3 BH-UP): solax_modbus kalder nettets og husets samlede effekt noget andet end på GEN4
GROWATT_GEN3 = {f"sensor.min_growatt_{gl}": ny for gl, ny in (
    ("total_load_power", "total_house_load"), ("total_import_power", "ac_power_to_user_total"), ("total_export_power", "ac_power_to_grid_total"))}
GROWATT_LOFT = "number.min_growatt_vpp_ac_charge_max_power_2"
GROWATT_HVIL = 1  # % VPP Power, mens batteriet hviler (kanalstyring.Growatt) – en ladning er altid mindst 5 %


def _growatt_vpp(hass, erst: dict) -> dict:
    """De styrende entiteter, der ikke findes under kanalens navn: kanalens navn → det rigtige entity_id (fundet på solax_modbus' nøgle, den nye
    først, i samme forbindelse som batteriets SOC). Lever kanalens navn, bruges det."""
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    soc = reg.async_get(navn(erst, "sensor.min_growatt_battery_soc"))
    if soc is None or soc.config_entry_id is None:
        return {}
    poster = er.async_entries_for_config_entry(reg, soc.config_entry_id)
    ud = {}
    for gl, ny in GROWATT_STYR.items():
        if (s := hass.states.get(navn(erst, gl))) is not None and not s.attributes.get("restored"):
            continue
        dom, egen = gl.split(".min_growatt_")
        if (p := next((p for k in (ny, egen) for p in poster if p.domain == dom and p.unique_id.endswith(f"_{k}") and not p.disabled_by), None)) is not None:
            ud[gl] = p.entity_id
    sensor = lambda k: next((p for p in poster if p.domain == "sensor" and p.unique_id.endswith(f"_{k}")), None)  # noqa: E731
    if sensor("total_load_power") is None and all((p := sensor(k)) is not None and not p.disabled_by for k in GROWATT_GEN3.values()):
        ud |= {gl: sensor(k).entity_id for gl, k in GROWATT_GEN3.items()}
    return ud


def growatt_uden_loft(hass, erst: dict) -> bool:
    """1.1.11: en trefaset GEN3, hvor solax_modbus ikke har "VPP AC Charge Max Power 2" (findes den, kræves og bruges den som på GEN4)."""
    if "sensor.min_growatt_total_load_power" not in (erst.get(HELE) or {}):
        return False
    return (s := hass.states.get(navn(erst, GROWATT_LOFT))) is None or bool(s.attributes.get("restored"))


def growatt_navne(hass, prefix: str, alle: list[str]) -> list[str]:
    """Opsætningens liste (installer.entiteter_i_kanal) med de navne, inverteren faktisk har – uden loftet, når GEN3 ikke har det."""
    erst = {"min_growatt": prefix}
    hele = _growatt_vpp(hass, erst)
    ny = {navn(erst, gl): e for gl, e in hele.items()}
    erst[HELE] = hele
    return [ny.get(e, e) for e in alle if not (e == navn({"min_growatt": prefix}, GROWATT_LOFT) and growatt_uden_loft(hass, erst))]


def navn(erst: dict, e: str) -> str:
    """En pladsholders entitet (fx sensor.min_inverter_load_power) → brugerens (fx sensor.mit_anlaeg_load_power), som installeren gør i YAML."""
    from .installer import _erstat
    if (hel := (erst.get(HELE) or {}).get(e)) is not None:
        return hel
    for p, ny in erst.items():
        if p != HELE:
            e = _erstat(e, p, ny)
    return e


def _husk_s(L: Laeser, e: str):
    """Kanalens hukommelse (fase 7: integrationens entitet) – eller den gamle input_*-hjælper, mens de gamle pakker endnu kører (før genstarten)."""
    from .hjaelpere import GAMMEL
    s = L.hass.states.get(e)
    return s if s is not None and not s.attributes.get("restored") else L.hass.states.get(GAMMEL[e.split(".")[0]] + e[e.index("."):])


def _husk(L: Laeser, e: str) -> str:
    return s.state if (s := _husk_s(L, e)) is not None else "unknown"


def _rapport(L: Laeser, e: str) -> float:
    return s.last_reported.timestamp() if (s := L.hass.states.get(e)) is not None else 0


@dataclass(frozen=True)
class ToKilder:
    """En kanal i Deye-familien: reservekildens navn, sensorer, status og eventuelle omregninger."""
    navn: str  # reservekilden ("Solarman", "ESPHome", "SunMate")
    attr: str  # egenskabernes navn for reservekilden ("solarman" → solarman_ok, solarman_heartbeat)
    sensor: Callable[[str], str]  # målingens navn → reservekildens sensor
    status: str
    vaerdi: Callable[[Laeser, str, str, Callable[[str], str]], Any] = field(default=lambda L, k, si, N: L.st(si))
    ekstra_ok: Callable[[Laeser, Callable[[str], str]], bool] = field(default=lambda L, N: True)
    # reservekilden melder kun ved ændring (ESPHome i SunMate Pulse, issue #5; Deye via ESPHome uden force_update): en flad måling (CT ~0 W, stabil spænding) meldes aldrig igen.
    # Så gælder kun hjerteslaget (den nyeste melding af de hurtige målinger ≤ 90 s): stopper enheden, står de alle stille; mister den
    # forbindelsen, er de utilgængelige. En enkelt måling, der fryser, mens de andre melder, ses ikke – som SPF's "nyeste ændring"
    puls: bool = False
    # husforbrug under −200 W (omvendt strømtang): så mange målinger i træk, før 2-minutters-uret starter (se _fortegn)
    neg_i_traek: int = 1


def _fortegn(forrige: dict, t: float, neg: bool, i_traek: int = 1) -> tuple[float, float]:
    """(fortegn_fejl_siden, fortegn_sidst): et husforbrug under −200 W (omvendt strømtang) starter 2-minutters-uret, og kilden holdes ude, til
    der har været 15 min uden en negativ måling. i_traek = 2 (valgt 6/12 efter auditten, for Deye parallel og Sonnen): uret starter først ved
    den ANDEN negative måling i træk – én skæv måling (master og slave læses hver for sig) gav ellers 13 min uden målekilde. Det er ca. 10 s
    langsommere mod en rigtig omvendt strømtang. Et ur, der allerede går, forlænges stadig af hver negativ måling."""
    gl_fejl, gl_neg = tal(forrige.get("fortegn_fejl_siden"), 0), tal(forrige.get("fortegn_sidst"), 0)
    forrige_neg = gl_neg > 0 and abs(gl_neg - tal(forrige.get("sample_time"), 0)) < 1  # (den forrige måling var også negativ)
    start = neg and (i_traek < 2 or forrige_neg)
    sidst = t if neg else gl_neg
    return ((gl_fejl or t) if start else (gl_fejl if gl_fejl and t - sidst < 900 else 0)), sidst


SONNEN_NEG_I_TRAEK = 2  # (Sonnen: som Deye parallel – valgt 6/12)


def _esphome(L: Laeser, k: str, si: str, N) -> Any:
    v = L.st(si)
    if k == "inverter_status":
        return v.capitalize()
    if k == "load_w_totalpower" and er_tal(v):
        return tal(v, 0) + tal(L.st(N("sensor.min_inverter_out_of_grid_total_power")), 0)
    return v


def _parallel(L: Laeser, k: str, si: str, N) -> Any:
    v = L.st(si)
    if k == "battery_output_w_power" and er_tal(v):
        return float(v) + tal(L.st(N("sensor.min_slave_battery_power")), 0)
    if k == "load_w_totalpower":
        return (tal(L.st(N("sensor.min_inverter_grid_power")), 0) + tal(L.st("sensor.emhass_solproduktion_samlet"), 0)
                + tal(L.st(N("sensor.min_inverter_battery_power")), 0) + tal(L.st(N("sensor.min_slave_battery_power")), 0))
    if k == "inverter_status" and L.st(N("sensor.min_slave_device_state")) != "Normal":
        return "Slave: " + L.st(N("sensor.min_slave_device_state"))
    if k == "inverter_temperature" and er_tal(v):
        return max(float(v), tal(L.st(N("sensor.min_slave_temperature")), 0))
    return v


def _slave_ok(L: Laeser, N) -> bool:
    return _har(L, N("sensor.min_slave_device_state")) and er_tal(L.st(N("sensor.min_slave_battery_power")))


def _slave_frisk(L: Laeser, N) -> bool:
    """Deye parallel: slavens batterieffekt lægges til masterens – den skal også være meldt inden for 90 s (audit 6/12: en slave, hvis
    Solarman hænger, stod ellers med sit sidste tal, og reguleringen troede, batteriet allerede ladede så meget mere fra nettet)."""
    return _slave_ok(L, N) and 0 <= L.nu().timestamp() - _rapport(L, N("sensor.min_slave_battery_power")) <= 90


KANALER = {
    "deye_solarman": ToKilder("Solarman", "solarman", lambda k: "sensor.min_inverter_" + SOLARMAN[k], "sensor.min_inverter_device_state"),
    # (5/12, valgt bevidst: HA's ESPHome-integration skriver en uændret måling kun med force_update – en flad CT/spænding blev > 90 s gammel, og
    # målekilden skiftede ESPHome ↔ Ingen. Samme hjerteslag som SunMate; docs anbefaler force_update på de hurtige målinger)
    "deye_esphome": ToKilder("ESPHome", "solarman", lambda k: "sensor.min_inverter_" + ESPHOME[k], "sensor.min_inverter_running_status", _esphome,
                             puls=True),
    "deye_parallel": ToKilder("Solarman", "solarman", lambda k: "sensor.min_inverter_" + SOLARMAN[k], "sensor.min_inverter_device_state", _parallel, _slave_frisk,
                              neg_i_traek=2),
    "sunmate": ToKilder("SunMate", "sunmate", lambda k: "sensor.min_sunmate_" + k, "sensor.min_sunmate_inverter_status", puls=True),
}


def to_kilder(L: Laeser, kanal: ToKilder):
    """Trigger-skabelonens `sample` og sensorens tilstand/egenskaber for en kanal i Deye-familien."""
    erst = erstatninger(L.hass)
    N = lambda e: navn(erst, e)  # noqa: E731 (brugerens navne)
    t = L.nu().timestamp()
    d = s = True
    dh = sh = 0
    vd, vs, td, ts = {}, {}, {}, {}
    for k, suf in MAPPING.items():
        di, si = DEYE + suf, N(kanal.sensor(k))
        dt, st = _rapport(L, di), _rapport(L, si)
        vd[k], vs[k], td[k], ts[k] = L.st(di), kanal.vaerdi(L, k, si, N), dt, st
        if k in REQUIRED:
            d = d and er_tal(L.st(di))
            s = s and er_tal(L.st(si))
        if k in FAST:
            if er_tal(L.st(di)):
                dh = max(dh, dt)
            if er_tal(L.st(si)):
                sh = max(sh, st)
            s = s and (kanal.puls or 0 <= t - st <= 90)
            d = d and 0 <= t - dt <= 90
    d = d and _har(L, DEYE + "run_state") and 0 <= t - dh <= 90
    s = s and _har(L, N(kanal.status)) and kanal.ekstra_ok(L, N) and 0 <= t - sh <= 90
    forrige = L.forrige or {}
    gl = tal(forrige.get("deye_siden"), 0)
    siden = (gl if gl > 0 and gl <= t and not L.start else t) if d else 0
    valgt = "Deye" if d and (t - siden >= 60 or not s) else kanal.navn if s else "Ingen"
    lv = tal((vd if valgt == "Deye" else vs).get("load_w_totalpower"), 0) if valgt != "Ingen" else 0
    fejl_siden, sidst = _fortegn(forrige, t, lv < -200, kanal.neg_i_traek)
    if fejl_siden and t - fejl_siden >= 120:
        valgt = "Ingen"
    vaerdier = vd if valgt == "Deye" else vs if valgt == kanal.navn else {}
    tider = td if valgt == "Deye" else ts if valgt == kanal.navn else {}
    S = lambda x: som_skabelon(str(x))  # noqa: E731 (variablen sample og egenskaberne tolkes som skabelonresultater)
    return valgt, {"values": S(vaerdier), "raw_reported": S(tider), "fortegn_fejl_siden": S(fejl_siden), "fortegn_sidst": S(sidst), "deye_ok": d,
                   f"{kanal.attr}_ok": s, "deye_siden": S(siden), f"{kanal.attr}_heartbeat": S(sh), "sample_time": S(t)}, True


_NORMAL = ("Standby: no irradiation", "Shutdown: ESS end-of-discharge")


def _r(x) -> int:
    """Som HA's `| round(0)`."""
    return int(round(float(x), 0))


def _en_kilde(L: Laeser, N, t: float, kilde: str, status: str, kilder, m: dict, balance_ok: bool, ekstra: dict | None = None,
              spaerre: bool = False, nyest: bool = False):
    """Fælles for kanalerne med én kilde: status har en værdi, alle kilder er tal, og den ældste meldetid er højst 90 s gammel (SPF: den nyeste
    ændring – Solar Assistant gentager de sidste værdier, når kablet trækkes). Et regnestykke/kommando-tjek, der ikke passer, tåles i 2 min
    (enhederne læses ikke samtidig); SolaX, Solis og Growatt spærres derefter i 1 time (kommando-fejlene ses kun, mens der lades)."""
    ok, tid = _har(L, N(status)), (0 if nyest else t)
    for e in kilder:
        if (s := L.hass.states.get(N(e))) is None or not er_tal(s.state):
            ok = False
        else:
            tid = max(tid, s.last_changed.timestamp()) if nyest else min(tid, s.last_reported.timestamp())
    forrige = L.forrige or {}
    fejl_siden = 0 if balance_ok else (tal(forrige.get("balance_fejl_siden"), 0) or t)
    a = dict(ekstra or {})
    if spaerre:  # shortcut: fast 1 time, ingen nulstilling (som skabelonen) – ret ved behov
        a["spaerret_til"] = t + 3600 if not balance_ok and t - fejl_siden >= 120 else tal(forrige.get("spaerret_til"), 0)
    ok = ok and (balance_ok or t - fejl_siden < 120) and t >= a.get("spaerret_til", 0) and 0 <= t - tid <= 90
    S = lambda x: som_skabelon(str(x))  # noqa: E731 (egenskaberne tolkes som skabelonresultater)
    return kilde if ok else "Ingen", {"values": S(m if ok else {}), "raw_reported": S({k: tid for k in m} if ok else {}), f"{kilde.lower()}_ok": ok,
                                      "balance_ok": balance_ok, "balance_fejl_siden": S(fejl_siden), "sample_time": S(t),
                                      **{k: S(v) for k, v in a.items()}}, True


def _kommandofejl(chg: float, dis: float, pv: float, load: float, imp: float, bedt: float) -> bool:
    """Mens Wattlas beder inverteren om at lade: aflader den i stedet, lades der tydeligt fra nettet, uden at elmåleren viser køb (måleren
    mangler eller sidder forkert), eller lades der mere fra nettet end bedt om (kernens fasegrænse regner med det, den bad om)."""
    fra_net = chg - max(0, pv - load)
    return dis > 300 or (fra_net > 1000 and imp < 200) or fra_net > bedt * 1.25 + 300


def _navne(L: Laeser, prefix: str):
    erst = erstatninger(L.hass)
    N = lambda e: navn(erst, e)  # noqa: E731 (brugerens navne)
    st = lambda e: L.st(N(prefix + e))  # noqa: E731
    return N, st, lambda e: tal(st(e), 0), L.nu().timestamp()


def huawei(L: Laeser, emma: bool):
    """Huawei (og Huawei med EMMA): målinger fra Huawei Solar – inverter, LUNA-batterier og elmåler, alle med kanalens fortegn vendt
    til kernens (net positiv = køb, batteri positiv = afladning); batterispændingen er kanalens faste 50 V. Regnestykket fanger et forkert fortegn."""
    N, st, _, t = _navne(L, "")
    status = st("sensor.min_huawei_device_status")
    normal = status.startswith(("On-grid", "Grid Connection", "Grid scheduling")) or status in _NORMAL
    bt = [float(x) for x in (L.st("sensor.battery_1_bms_temperature"), L.st("sensor.battery_2_bms_temperature")) if er_tal(x)]
    fase = lambda x: tal(st(f"sensor.min_hmaaler_phase_{x}_active_power"), 0)  # noqa: E731
    m = {"load_w_totalpower": L.st("sensor.wattlas_huawei_husforbrug"),
         "grid_out_total_power": tal(st("sensor.min_emma_feed_in_power"), 0) if emma else -tal(st("sensor.min_hmaaler_active_power"), 0),
         "battery_output_w_power": -tal(st("sensor.min_luna_charge_discharge_power"), 0), "battery_soc": st("sensor.min_luna_state_of_capacity"),
         "battery_voltage": 50, "inverter_status": "Normal" if normal else status, "battery_temperature": max(bt) if bt else "unavailable",
         "inverter_temperature": st("sensor.min_huawei_internal_temperature"),
         "external_ct_w_l1": fase("a") if emma else -fase("a"), "external_ct_w_l2": fase("b") if emma else -fase("b"),
         "external_ct_w_l3": fase("c") if emma else -fase("c"), "grid_current_v_l1": st("sensor.min_hmaaler_phase_a_voltage"),
         "grid_current_v_l2": st("sensor.min_hmaaler_phase_b_voltage"), "grid_current_v_l3": st("sensor.min_hmaaler_phase_c_voltage")}
    b = tal(st("sensor.min_luna_charge_discharge_power"), 0)
    if emma:
        f, pv, hus = tal(st("sensor.min_emma_feed_in_power"), 0), tal(st("sensor.min_emma_pv_output_power"), 0), tal(st("sensor.min_emma_load_power"), 0)
        balance_ok = abs(f + pv - b - hus) <= 300 + 0.15 * (pv + hus) and abs(fase("a") + fase("b") + fase("c") - f) <= 300 + 0.1 * abs(f)
    else:
        pv, ac = tal(st("sensor.min_huawei_input_power"), 0), tal(st("sensor.min_huawei_active_power"), 0)
        balance_ok = abs(pv - b - ac) <= 300 + 0.1 * (pv + abs(b))
    return _en_kilde(L, N, t, "Huawei", "sensor.min_huawei_device_status", kanaldata.KILDER["huawei_emma" if emma else "huawei"], m, balance_ok)


def _ct_kw(f, stamme: str) -> tuple[list[float], dict]:
    """Elmålerens tre faser i kW, positiv ved salg → (faserne, kernens W positiv ved køb)."""
    faser = [f(f"{stamme}{i}") for i in (1, 2, 3)]
    return faser, {f"external_ct_w_l{i + 1}": _r(-x * 1000) for i, x in enumerate(faser)}


def sofar(L: Laeser):
    """Sofar (kW, net positiv ved salg): regnestykket og fasernes sum mod nettet (batteriet meldes kun i hele 100 W – rummelige grænser)."""
    N, st, f, t = _navne(L, "sensor.min_sofar_")
    status = st("system_state")
    net, load, ladning, pv = -f("active_power_pcc_total") * 1000, f("active_power_load_sys") * 1000, f("battery_power_total") * 1000, f("pv_power_total") * 1000
    faser, ct = _ct_kw(f, "active_power_pcc_l")
    m = {"load_w_totalpower": _r(load), "grid_out_total_power": _r(net), "battery_output_w_power": -_r(ladning), "battery_soc": st("battery_capacity_total"),
         "battery_voltage": 50, "inverter_status": "Normal" if status in ("Grid-connected", "Self-Charging") else status,
         "battery_temperature": st("battery_temperature_1"), "inverter_temperature": st("inverter_temperature_1"), **ct,
         **{f"grid_current_v_l{i}": st(f"voltage_l{i}") for i in (1, 2, 3)}}
    afvig, fase_afvig = abs(pv - ladning + net - load), abs(sum(faser) * 1000 + net)
    balance_ok = afvig <= max(600, load * 0.15) and fase_afvig <= 500
    return _en_kilde(L, N, t, "Sofar", "sensor.min_sofar_system_state", kanaldata.KILDER["sofar"], m, balance_ok,
                     {"afvigelse_w": _r(afvig), "fase_afvigelse_w": _r(fase_afvig)})


def solax(L: Laeser):
    """SolaX (W, net positiv ved salg): kommando-tjekket, mens fjernstyringen lader."""
    N, st, f, t = _navne(L, "sensor.min_solax_")
    status = st("run_mode")
    net, load, ladning, pv = -f("grid_feed_in_power"), f("house_load"), f("battery_power_charge"), f("pv_power_total")
    m = {"load_w_totalpower": load, "grid_out_total_power": net, "battery_output_w_power": -ladning, "battery_soc": st("battery_capacity"),
         "battery_voltage": 50, "inverter_status": "Normal" if status in ("Normal Mode", "Normal (R)", "Idle Mode") else status,
         "battery_temperature": st("battery_temperature"), "inverter_temperature": st("inverter_temperature"),
         **{f"external_ct_w_l{i}": -f(f"measured_power_l{i}") for i in (1, 2, 3)}, **{f"grid_current_v_l{i}": st(f"grid_voltage_l{i}") for i in (1, 2, 3)}}
    bedt = tal(L.st(N("number.min_solax_remotecontrol_active_power_mode_1")), 0)
    lader = (_husk(L, "switch.wattlas_solax_fjern_styret") == "on"
             and L.st(N("select.min_solax_remotecontrol_power_control_mode_1")) == "Enabled Power Control" and bedt > 0)
    balance_ok = not (lader and _kommandofejl(max(0, ladning), max(0, -ladning), pv, load, max(0, net), bedt))
    return _en_kilde(L, N, t, "SolaX", "sensor.min_solax_run_mode", kanaldata.KILDER["solax"], m, balance_ok, spaerre=True)


def solis(L: Laeser):
    """Solis (måler i kW, net positiv ved salg; batteriet som forskellen mellem ind og ud): regnestykket, fasernes sum og kommando-tjekket."""
    N, st, f, t = _navne(L, "sensor.min_solis_")
    status = st("inverter_status")
    net, load = -f("meter_active_power_total") * 1000, f("house_load") + f("bypass_load")
    ladning, pv = f("battery_input_energy") - f("battery_output_energy"), f("pv_total_power")
    faser, ct = _ct_kw(f, "meter_active_power_l")
    m = {"load_w_totalpower": _r(load), "grid_out_total_power": _r(net), "battery_output_w_power": -ladning, "battery_soc": st("battery_soc"),
         "battery_voltage": 50, "inverter_status": "Normal" if status in ("Normal Running", "Generating") else status,
         "battery_temperature": "unavailable", "inverter_temperature": st("inverter_temperature"), **ct,
         **{f"grid_current_v_l{i}": st(f"meter_ac_voltage_l{i}") for i in (1, 2, 3)}}
    bedt = tal(L.st(N("number.min_solis_dispatch_power")), 0)
    lader = (_husk(L, "switch.wattlas_solis_fjern_styret") == "on" and L.st(N("select.min_solis_dispatch_control_mode")) == "Battery Charge"
             and bedt > 0)
    afvig, fase_afvig = abs(pv - ladning + net - load), abs(sum(faser) * 1000 + net)
    balance_ok = (afvig <= max(600, load * 0.15) and fase_afvig <= 500
                  and not (lader and _kommandofejl(max(0, ladning), max(0, -ladning), pv, load, max(0, net), bedt)))
    return _en_kilde(L, N, t, "Solis", "sensor.min_solis_inverter_status", kanaldata.KILDER["solis"], m, balance_ok,
                     {"afvigelse_w": _r(afvig), "fase_afvigelse_w": _r(fase_afvig)}, spaerre=True)


BIL3_S = 120  # (1.1.16) laderens melding om tre faser må højst være så gammel (laderen melder mindst hvert minut, mens den kører)


def bil_trefaset_w(L: Laeser, load: float) -> float:
    """(1.1.16) Elbilens effekt, når laderen selv har målt, at bilen lader på tre faser (lader._faser_maalt: laderens strøm pr. fase, frisk og i
    overensstemmelse med dens effekt) – ellers 0. Højst den mindste af bilens måling, laderens egen effekt og husets forbrug: en hængende
    værdi må ikke give plads, der ikke findes. Gammel, manglende eller én fase = 0 = den værste fase som før.
    Laderen melder typisk hvert minut: holder bilen op, er dens tal gammelt, mens huset allerede viser faldet (Fable-review 1.1.16 #2). Derfor
    trækkes et fald i husets forbrug, siden laderens tal sidst ændrede sig, fra – det kan være bilen. Fra tallet *før* det seneste: meldingen
    kommer igen hvert minut med laderens sidste tal, og det kan være fra før bilen holdt op (Fable-audit 1.1.16 #2)."""
    s = L.hass.states.get("sensor.wattlas_lader")
    # (Fable-audit 1.1.16 #1) kun en lader, der er bevist inde i husets måling: ellers er bilen ikke med i Growatts forbrug og må ikke trækkes fra
    if s is None or s.attributes.get("faser_maalt") != 3 or s.attributes.get("inde") is not True:
        return 0.0
    from homeassistant.util import dt as dt_util
    tid = dt_util.parse_datetime(str(s.attributes.get("tid")))  # (laderens melding skrives med L.nu() – inddata.lader)
    if tid is None or tid.tzinfo is None or not 0 <= (L.nu() - tid).total_seconds() <= BIL3_S:
        return 0.0
    bil, egen = L.st("sensor.wattlas_elbil_effekt"), s.attributes.get("effekt_w")
    if not (er_tal(bil) and er_tal(egen) and math.isfinite(load)):
        return 0.0
    w = min(float(bil), float(egen), load)
    h = L.hass.data.setdefault("wattlas_bil3", {})
    if h.get("tal") != egen:
        h.update(tal=egen, top=max(h.get("ny", load), load), ny=load)
    h["top"], h["ny"] = max(h["top"], load), max(h["ny"], load)
    w -= h["top"] - load
    return w if math.isfinite(w) and w > 0 else 0.0


def growatt(L: Laeser):
    """Growatt (W, køb og salg hver for sig; faserne kendes ikke – den samme skønnede strøm på alle tre): kommando-tjekket under VPP-ladning."""
    N, st, f, t = _navne(L, "sensor.min_growatt_")
    status = st("machine_status")
    imp, exp, load = f("total_import_power"), f("total_export_power"), f("total_load_power")
    chg, dis, pv = f("battery_charge_power"), f("battery_discharge_power"), f("pv_power_total")
    # den værste fase: hele huset på én fase, inverteren ligeligt på tre. (1.1.16) En bil, laderen har målt på tre faser, ligger ligeligt på
    # tre i stedet for på én (set hos en bruger: en bil på 10,7 kW gav et skøn på ca. 12 kW pr. fase, så batteriet ikke kunne lade samtidig ved 25 A)
    fase = _r((2 * load + imp - exp - 2 * bil_trefaset_w(L, load)) / 3)
    m = {"load_w_totalpower": load, "grid_out_total_power": imp - exp, "battery_output_w_power": dis - chg, "battery_soc": st("battery_soc"),
         "battery_voltage": 50, "inverter_status": "Normal" if status in ("Normal", "Standby", *SPH_NORMAL) else status, "battery_temperature": "unavailable",
         "inverter_temperature": st("inverter_temperature"), "external_ct_w_l1": fase, "external_ct_w_l2": fase, "external_ct_w_l3": fase,
         **{f"grid_current_v_l{i}": st(f"grid_voltage_l{i}") for i in (1, 2, 3)}}
    lader = _husk(L, "switch.wattlas_growatt_vpp_styret") == "on" and tal(L.st(N("number.min_growatt_vpp_power")), 0) > GROWATT_HVIL
    bedt = tal(_husk(L, "number.wattlas_growatt_netladestroem"), 0) * 50
    balance_ok = not (lader and _kommandofejl(chg, dis, pv, load, imp, bedt))
    return _en_kilde(L, N, t, "Growatt", "sensor.min_growatt_machine_status", kanaldata.KILDER["growatt"], m, balance_ok, spaerre=True)


SPH_NORMAL = ("Normal Mode", "PV Bat Online", "Bat Online")  # (solax_modbus' "Machine Status" for GEN3)


def sph(L: Laeser):
    """1.1.3 Growatt SPH (enfaset, W, køb og salg hver for sig – kilden hedder "Growatt"). Enfaset: hvordan husets forbrug fordeler sig på faserne,
    kendes ikke – alle tre faser får den værste fase, der kan opstå (hele nettet, hele huset eller hele inverterens AC-effekt på én fase), og den
    ene netspænding. Kommando-tjekket, mens Wattlas lader i Battery First med ladning fra nettet (som Growatt)."""
    N, st, f, t = _navne(L, "sensor.min_sph_")
    status = st("machine_status")
    imp, exp, load = f("ac_power_to_user_total"), f("ac_power_to_grid_total"), f("total_house_load")
    chg, dis, pv = f("battery_charge_power"), f("battery_discharge_power"), f("pv_power_total")
    fase = _r(max(abs(imp - exp), load, abs(f("output_power"))))
    m = {"load_w_totalpower": load, "grid_out_total_power": imp - exp, "battery_output_w_power": dis - chg, "battery_soc": st("battery_soc"),
         "battery_voltage": 50, "inverter_status": "Normal" if status in SPH_NORMAL else status, "battery_temperature": st("battery_temperature"),
         "inverter_temperature": st("inverter_temperature"), **{f"external_ct_w_l{i}": fase for i in (1, 2, 3)},
         **{f"grid_current_v_l{i}": st("grid_voltage") for i in (1, 2, 3)}}
    lader = (_husk(L, "switch.wattlas_sph_styret") == "on" and L.st(N("select.min_sph_battery_first_time_1")) == "Enabled"
             and L.st(N("select.min_sph_battery_first_charge_from_grid")) == "Enabled")
    bedt = tal(_husk(L, "number.wattlas_sph_netladestroem"), 0) * 50
    balance_ok = not (lader and _kommandofejl(chg, dis, pv, load, imp, bedt))
    return _en_kilde(L, N, t, "Growatt", "sensor.min_sph_machine_status", kanaldata.KILDER["growatt_sph"], m, balance_ok, spaerre=True)


def spf(L: Laeser):
    """Growatt SPF via Solar Assistant (W, kernens fortegn; én fase): regnestykket, og at inverteren tog imod ordren (output/lader og
    net-indgangens strøm) – ellers bruges målingerne ikke."""
    N, st, f, t = _navne(L, "sensor.min_spf_")
    status = st("tilstand")
    net, load, ladning, pv, v = f("net"), f("forbrug"), f("batteri"), f("sol"), st("netspaending")
    m = {"load_w_totalpower": _r(load), "grid_out_total_power": _r(net), "battery_output_w_power": -_r(ladning), "battery_soc": st("soc"),
         "battery_voltage": st("batterispaending"), "inverter_status": status if "fault" in status.lower() or "fejl" in status.lower() else "Normal",
         "battery_temperature": "unavailable", "inverter_temperature": st("temperatur"), "external_ct_w_l1": _r(net), "external_ct_w_l2": 0,
         "external_ct_w_l3": 0, "grid_current_v_l1": v, "grid_current_v_l2": v, "grid_current_v_l3": v}
    afvig = abs(pv + net - ladning - load)
    o, sat = _husk_s(L, "text.wattlas_spf_oensket"), _husk_s(L, "number.wattlas_spf_sat_stroem")
    styret = _husk(L, "switch.wattlas_spf_styret") == "on"
    taget = (not styret or o is None or "|" not in o.state or t - o.last_changed.timestamp() < 180
             or o.state == st("output") + "|" + st("lader"))
    lader = styret and _husk(L, "text.wattlas_spf_tilstand_nu") == "lad" and st("lader") == "Solar and utility simultaneously"
    # en lavere strøm, inverteren ikke tager imod, ville sætte net-indgangens grænse ud af kraft
    taget = taget and not (lader and sat is not None and t - sat.last_changed.timestamp() > 180 and f("netstroem") > tal(sat.state, 0))
    balance_ok = taget and afvig <= max(600, 0.25 * max(load, abs(ladning))) and not (lader and ladning < -300)
    return _en_kilde(L, N, t, "SPF", "sensor.min_spf_tilstand", kanaldata.KILDER["growatt_spf"], m, balance_ok,
                     {"afvigelse_w": _r(afvig), "ordre_taget": taget}, nyest=True)


def sonnen(L: Laeser):
    """Sonnen (batteriets eget API, læst af kanalens REST-sensor): tallene som batteriet melder dem; en husforbrug under −200 W (omvendt
    måler) afviser kilden efter 2 min – som Deye-familien."""
    N, st, _, t = _navne(L, "sensor.min_sonnen_")
    e = N("sensor.min_sonnen_status")
    s, a = L.hass.states.get(e), (lambda x: L.attr(e, x))
    status = a("SystemStatus")
    m = {"load_w_totalpower": L.st(e), "grid_out_total_power": -tal(a("GridFeedIn_W"), 0), "battery_output_w_power": a("Pac_total_W"),
         "battery_soc": a("USOC"), "battery_voltage": a("Ubat"), "inverter_status": "Normal" if status == "OnGrid" else status,
         "battery_temperature": st("batteri_temperatur"), "inverter_temperature": st("inverter_temperatur"),
         **{f"external_ct_w_l{i}": st(f"maaler_w_l{i}") for i in (1, 2, 3)}, **{f"grid_current_v_l{i}": st(f"maaler_v_l{i}") for i in (1, 2, 3)}}
    ok = _har(L, e) and all(er_tal(a(x)) for x in ("GridFeedIn_W", "Pac_total_W", "USOC", "Ubat")) and all(
        er_tal(m[k]) for k in ("external_ct_w_l1", "external_ct_w_l2", "external_ct_w_l3", "grid_current_v_l1", "grid_current_v_l2", "grid_current_v_l3"))
    rapp = s.last_reported.timestamp() if s is not None and s.last_reported is not None else 0
    forrige = L.forrige or {}
    fejl_siden, sidst = _fortegn(forrige, t, tal(m["load_w_totalpower"], 0) < -200, SONNEN_NEG_I_TRAEK)
    ok = ok and 0 <= t - rapp <= 90 and not (fejl_siden and t - fejl_siden >= 120)
    S = lambda x: som_skabelon(str(x))  # noqa: E731
    return "Sonnen" if ok else "Ingen", {"values": S(m if ok else {}), "raw_reported": S({k: rapp for k in m} if ok else {}), "sonnen_ok": ok,
                                         "fortegn_fejl_siden": S(fejl_siden), "fortegn_sidst": S(sidst), "sample_time": S(t)}, True


BEREGN = {**{k: (lambda L, c=c: to_kilder(L, c)) for k, c in KANALER.items()}, "huawei": lambda L: huawei(L, False), "huawei_emma": lambda L: huawei(L, True),
          "sofar": sofar, "solax": solax, "solis": solis, "growatt": growatt, "growatt_sph": sph, "growatt_spf": spf, "sonnen": sonnen}
FLYTTET = ("deye_solarman", "deye_esphome", "deye_parallel", "sunmate", "huawei", "huawei_emma", "sofar", "solax", "solis", "growatt", "growatt_spf",
           "sonnen", "growatt_sph")  # (bygget fjerner trigger-skabelonen fra netop disse)
assert set(FLYTTET) == set(BEREGN)


# ---- Elmåleren som netmåling (1.1.2, eksperimentel – fx en AMS-læser/Pow-K på Kamstrup eller Aidon over MQTT) ----
# Kun nettet (`grid_out_total_power`: importloft, salgets bekræftelse, økonomi) – fasetal, husforbrug og kanalens egne tjek (regnestykke,
# omvendt strømtang) er stadig inverterens. Køb og salg som to sensorer ≥ 0 i W/kW (AMS-læseren opretter salgs-sensoren først ved første
# salg). Ukendt, gammel eller uenig = inverterens egen måling, som uden elmåler – så den kan aldrig give mindre styring end i dag.
NET_ALDER_S = 90   # nyeste ændring af køb/salg – et tal, der står stille i 90 s, er frosset (AMS-læseren melder hvert 2,5.–10. s)
NET_TOL_W = 300    # + 10 % af inverterens tal: viser elmåleren mere køb, eller højst så meget mindre, bruges den


def _effekt(L: Laeser, e: str | None) -> tuple[float | None, float]:
    """(W, seneste ændring) for en valgt sensor – W eller kW, et endeligt tal ≥ 0; ellers (None, 0)."""
    s = L.hass.states.get(e) if e else None
    if s is None or not er_tal(s.state) or (enhed := s.attributes.get("unit_of_measurement")) not in ("W", "kW"):
        return None, 0
    x = float(s.state) * (1000 if enhed == "kW" else 1)
    return (x, s.last_changed.timestamp()) if x >= 0 else (None, 0)


def netmaaler(L: Laeser, t: float, net_inv: float) -> tuple[float | None, str]:
    """(net i W, positiv = køb, eller None; status): "elmåler" = bruges; "ukendt" = køb 0 og salget ukendt (normalt – inverterens tal bruges);
    "fejl" = gammel, ikke et tal ≥ 0, ukendt enhed, eller viser tydeligt mindre køb end inverteren (byttet om?) – inverterens tal bruges, og
    `emhass_ui_elmaaler_fejl` melder det efter 2 min."""
    from .fasevagt import NET_EKSPORT, NET_IMPORT, valgt
    imp, ti = _effekt(L, valgt(L, NET_IMPORT))
    eks, te = _effekt(L, valgt(L, NET_EKSPORT))
    if imp is None:
        return None, "fejl"
    if imp == 0 and eks is None:
        return None, "ukendt"  # (før alderen: køb står på 0 i timevis, mens batteriet dækker huset – VM 7/12)
    frisk = lambda tx: 0 <= t - tx <= NET_ALDER_S  # noqa: E731
    if imp == 0 and eks == 0:
        if not frisk(max(ti, te)):
            return None, "ukendt"  # 0 og 0 uden ændring: inverterens tal, ingen besked
    # hvert ben over 0 skal selv være ændret inden for 90 s (review 7/12: et hængende emne blev holdt "frisk" af det andet ben); et ben på 0
    # må stå stille – køb står på 0, mens der sælges. En måler, der ikke udligner faserne, melder begge ben: begge skal være friske
    elif not all(frisk(tx) for x, tx in ((imp, ti), (eks or 0, te)) if x > 0):
        return None, "fejl"
    net = imp - (eks or 0)
    if net < net_inv - NET_TOL_W - 0.1 * abs(net_inv):  # mindre køb end inverteren: det forsigtige tal (aldrig mere plads, end tolerancen giver)
        return None, "fejl"
    return net, "elmåler"


# ---- 1.1.4: nettets total = summen af faserne (docs/STYREKANALER.md, "Nettets total") ----
# Hvor fasetallene er rigtige målinger ved netforbindelsen, er nettet deres sum. Målt på en Deye: i Export First melder grid_power den INTERNE
# strømtang (inverterens egen udveksling), ikke de eksterne ved netforbindelsen – salget så ca. 1,4 kW for stort ud og huset ca. 1,4 kW for
# lille. Ikke her: Growatt (ét skøn på alle tre), Growatt SPH (værste fase på alle tre), SPF (kun L1 = nettet) og Sonnen (husets forbrug pr. fase).
FASESUM = frozenset({"deye_solarman", "deye_parallel", "deye_esphome", "sunmate", "huawei", "huawei_emma", "sofar", "solax", "solis"})
FASE_TOL_W = NET_TOL_W  # melder kanalen køb, og viser faserne mere end 300 W + 10 % mindre (en strømtang mangler?), gælder totalen


def fasesum(v: dict) -> dict:
    """Målingerne med nettet = summen af de tre faser og huset rettet med samme forskel (huset = kanalens + Σ − kanalens net, så balancen
    hus = batteri + net + sol består) – eller uændret: en fase er ikke et tal, alle tre er 0 (ingen strømtænger), totalen er ikke et tal,
    eller kanalen melder køb, og faserne viser tydeligt mindre (importloftet må aldrig få mere plads, end tolerancen giver). Melder kanalen
    salg, gælder faserne også med mere salg (en AC-koblet inverter 2 på nettets side sælger med – det er netforbindelsens tal)."""
    f, net = [v.get(f"external_ct_w_l{i}") for i in (1, 2, 3)], v.get("grid_out_total_power")
    if not (all(map(er_tal, f)) and er_tal(net)) or all(float(x) == 0 for x in f):
        return v
    s, net = sum(map(float, f)), float(net)
    if not math.isfinite(s) or (net > 0 and s < net - FASE_TOL_W - 0.1 * net):
        return v
    ud = {**v, "grid_out_total_power": _r(s)}
    if er_tal(load := v.get("load_w_totalpower")):
        hus = float(load) + s - net
        ud["load_w_totalpower"] = _r(max(0.0, hus) if float(load) >= 0 else hus)  # (en forskel må ikke gøre et husforbrug ≥ 0 negativt)
    return ud


def _beregn(L: Laeser):
    from .fasevagt import NET_IMPORT, valgt
    from .maalinger import _mappe
    try:
        mappe = _mappe(L.hass)
        kilde, attr, ok = BEREGN[mappe](L)
        v = attr.get("values")
        if not isinstance(v, dict):
            # et tal, der ikke er endeligt (fx en hjælpesensor, der melder 1e400), gør målingerne til tekst (som_skabelon kan ikke læse inf/nan),
            # som i skabelonen – her ingen kilde ad samme vej som andre fejl (bevidst forskel, sikker retning; test_fuzz_kanal)
            raise ValueError("et tal i målingerne er ikke endeligt")
        if kilde != "Ingen" and mappe in FASESUM and (ny := fasesum(v)) is not v:
            attr["net_kanal"] = _r(float(v["grid_out_total_power"]))  # (kanalens eget tal ved siden af)
            attr["values"] = v = ny
        if kilde != "Ingen" and valgt(L, NET_IMPORT) is not None:  # (fra = præcis som før: ingen ny egenskab)
            net, attr["netmaaler"] = netmaaler(L, L.nu().timestamp(), tal(v.get("grid_out_total_power"), 0))
            if net is not None:
                attr["values"] = {**v, "grid_out_total_power": _r(net)}
                # audit 7/12: inverterens eget tal ved siden af – salget fra batteriet bruger det største salg af de to, regnskabet forskellen
                attr["net_inverter"] = _r(tal(v.get("grid_out_total_power"), 0))
        return kilde, attr, ok
    except (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError, AttributeError) as e:
        # En uventet værdi (fx "nan" i en kilde): ingen kilde – målingerne bliver utilgængelige, og styrekanalen er ikke klar. Skabelonen lod
        # den gamle kilde stå (scriptet stoppede); fejl skal give mindre styring. Fejl- og spærretider beholdes, så en kendt fejl ikke glemmes.
        _LOGGER.warning("Wattlas: målekilden kunne ikke regnes (%s) – ingen kilde", e)
        f = dict(L.forrige or {})
        f.pop("netmaaler", None)  # (ingen kilde: elmålerens status gælder ikke – den gamle må ikke give en besked)
        f.pop("net_inverter", None)
        f.pop("net_kanal", None)
        return "Ingen", {**f, **{k: False for k in f if k.endswith("_ok")}, **{k: 0 for k in f if k.endswith("_heartbeat")},
                         **({"deye_siden": 0} if "deye_siden" in f else {}), "values": {}, "raw_reported": {}, "sample_time": L.nu().timestamp()}, True


def _flyttet(hass) -> bool:
    from .maalinger import _mappe
    return _mappe(hass) in BEREGN


SENSORER = (Beskrivelse("emhass_maalekilde", "EMHASS målekilde", None, _beregn, (), enhed=None, minut=True, hvert="/10", husk=True, start=True,
                        kun=_flyttet),)  # (kun for en kendt kanal)
