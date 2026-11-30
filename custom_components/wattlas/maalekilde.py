"""Kanalernes målekilde (sensor.emhass_maalekilde) i Python (omskrivningen fase 7 – før: trigger-skabelonen i hver kanals
emhass_maalinger.yaml). Hvert 10. s og ved start vælges kilden, og målingerne lægges i egenskaben `values`, som de 14 målesensorer
(maalinger.py) læser. Første del: Deye-familien (Deye via Solarman, Deye ESPHome, Deye parallel og SunMate) – to kilder, Deyes egen
hjemmemåler først, når den har været frisk i 60 s, ellers reservekilden; en husforbrug under −200 W (omvendt strømtang) afviser kilden
efter 2 min. Facit: tests/tvilling/kanaler_fase7/<kanal>.yaml, tvilling: tests/test_maalekilde.py."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .kanaldata import ESPHOME, MAPPING, SOLARMAN
from .strompris import Beskrivelse, Laeser, er_tal, som_skabelon, tal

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
    from . import installer
    e = hass.config_entries.async_entries("wattlas")
    std = installer.KANALER.get(e[0].data.get("kanal"), (None, None))[1] if e else None
    return {std: e[0].data.get("prefix") or std, **(e[0].data.get("ekstra") or {})} if std else {}


def navn(erst: dict, e: str) -> str:
    """En pladsholders entitet (fx sensor.min_inverter_load_power) → brugerens (fx sensor.mit_anlaeg_load_power), som installeren gør i YAML."""
    from .installer import _erstat
    for p, ny in erst.items():
        e = _erstat(e, p, ny)
    return e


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


KANALER = {
    "deye_solarman": ToKilder("Solarman", "solarman", lambda k: "sensor.min_inverter_" + SOLARMAN[k], "sensor.min_inverter_device_state"),
    "deye_esphome": ToKilder("ESPHome", "solarman", lambda k: "sensor.min_inverter_" + ESPHOME[k], "sensor.min_inverter_running_status", _esphome),
    "deye_parallel": ToKilder("Solarman", "solarman", lambda k: "sensor.min_inverter_" + SOLARMAN[k], "sensor.min_inverter_device_state", _parallel,
                              lambda L, N: _har(L, N("sensor.min_slave_device_state")) and er_tal(L.st(N("sensor.min_slave_battery_power")))),
    "sunmate": ToKilder("SunMate", "sunmate", lambda k: "sensor.min_sunmate_" + k, "sensor.min_sunmate_inverter_status"),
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
            s = s and 0 <= t - st <= 90
            d = d and 0 <= t - dt <= 90
    d = d and _har(L, DEYE + "run_state") and 0 <= t - dh <= 90
    s = s and _har(L, N(kanal.status)) and kanal.ekstra_ok(L, N) and 0 <= t - sh <= 90
    forrige = L.forrige or {}
    gl = tal(forrige.get("deye_siden"), 0)
    siden = (gl if gl > 0 and gl <= t and not L.start else t) if d else 0
    valgt = "Deye" if d and (t - siden >= 60 or not s) else kanal.navn if s else "Ingen"
    lv = tal((vd if valgt == "Deye" else vs).get("load_w_totalpower"), 0) if valgt != "Ingen" else 0
    gl_fejl, gl_neg = tal(forrige.get("fortegn_fejl_siden"), 0), tal(forrige.get("fortegn_sidst"), 0)
    sidst = t if lv < -200 else gl_neg
    fejl_siden = (gl_fejl or t) if lv < -200 else (gl_fejl if gl_fejl and t - sidst < 900 else 0)
    if fejl_siden and t - fejl_siden >= 120:
        valgt = "Ingen"
    vaerdier = vd if valgt == "Deye" else vs if valgt == kanal.navn else {}
    tider = td if valgt == "Deye" else ts if valgt == kanal.navn else {}
    S = lambda x: som_skabelon(str(x))  # noqa: E731 (variablen sample og egenskaberne tolkes som skabelonresultater)
    return valgt, {"values": S(vaerdier), "raw_reported": S(tider), "fortegn_fejl_siden": S(fejl_siden), "fortegn_sidst": S(sidst), "deye_ok": d,
                   f"{kanal.attr}_ok": s, "deye_siden": S(siden), f"{kanal.attr}_heartbeat": S(sh), "sample_time": S(t)}, True


def _beregn(L: Laeser):
    from .maalinger import _mappe
    return to_kilder(L, KANALER[_mappe(L.hass)])


def _flyttet(hass) -> bool:
    from .maalinger import _mappe
    return _mappe(hass) in KANALER


SENSORER = (Beskrivelse("emhass_maalekilde", "EMHASS målekilde", None, _beregn, (), enhed=None, minut=True, hvert="/10", husk=True, start=True,
                        kun=_flyttet),)  # (de andre kanaler har stadig deres trigger-skabelon)
