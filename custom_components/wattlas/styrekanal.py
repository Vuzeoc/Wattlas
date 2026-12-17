"""Styrekanalen (binary_sensor.emhass_styrekanal_ok) i Python (omskrivningen fase 7 – før: en skabelon i hver kanals emhass_maalinger.yaml).
Tænd = Wattlas kan styre inverteren: kanalens skrive-entiteter findes (og har tal, hvor de skal), de seks programmer og deres netladnings-
kontakter findes, og kanalens målekilde er frisk. Et led i failsafe-kæden: alt, der starter eller genoptager styring, kræver "on" – er
integrationen død, er den utilgængelig, og intet startes (stop og nødstop læser den ikke). Facit: tests/tvilling/kanaler_fase7/<kanal>.yaml,
tvilling: tests/test_styrekanal.py. Som i maalekilde.py: er_tal() afviser sand/falsk (HA's is_number gør ikke) – bevidst, sikker retning."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .maalekilde import GROWATT_LOFT, MK, _har, erstatninger, growatt_uden_loft, navn
from .strompris import Beskrivelse, Laeser, er_tal, tal

LADEEFFEKT = "number.wattlas_maks_ladeeffekt_w"
WATTLAS_PROG = ("number.wattlas_program_{i}_soc", "number.wattlas_program_{i}_power", "switch.emhass_netladning_p{i}")
DEYE_PROG = ("number.min_inverter_program_{i}_soc", "number.min_inverter_program_{i}_power", "switch.emhass_netladning_p{i}")
PARALLEL = ("switch.min_inverter_battery_grid_charging", "select.min_inverter_time_of_use", "number.min_inverter_battery_grid_charging_current",
            *(f"select.min_inverter_program_{i}_charging" for i in range(1, 7)), *(f"number.min_inverter_program_{i}_soc" for i in range(1, 7)),
            *(f"number.min_inverter_program_{i}_power" for i in range(1, 7)))


@dataclass(frozen=True)
class Kanal:
    tal: tuple[str, ...] = ()  # skal være tal
    tal_max: tuple[str, ...] = ()  # skal være tal og have et tal i egenskaben max (Huawei: batteriets effekt-grænser)
    findes: tuple[str, ...] = ()  # skal findes og ikke være unavailable (solax_modbus' lokale tal er "unknown", til de er skrevet første gang)
    vaerdi: tuple[str, ...] = ()  # skal have en værdi (has_value)
    knapper: tuple[str, ...] = ()  # skal findes
    program: tuple[str, str, str] = WATTLAS_PROG  # programmets SOC og effekt (tal) og netladnings-kontakten (har en værdi), i = 1–6
    friskhed: str = "sample_time"  # målekildens egenskab med seneste tid (Deye-familien: reservekildens heartbeat)
    kilde_ok: str | None = None  # målekildens egenskab, der skal være sand
    alder_s: float = 90
    ekstra: Callable[[Laeser, Callable[[str], str]], bool] = field(default=lambda L, N: True)
    ekstra_kilder: tuple[str, ...] = ()  # (det, ekstra læser – så sensoren lytter på det)


def _deye_tou(L: Laeser, N) -> bool:
    return _har(L, N("select.min_inverter_time_of_use")) and L.st(N("select.min_inverter_time_of_use")) != "Disabled"


def _parallel(L: Laeser, N) -> bool:
    """Slaven skal følge masteren: en indstilling, der har været forskellig i over 3 min, betyder, at slaven ikke tager imod."""
    nu = L.nu()
    for e in PARALLEL:
        a, b = L.hass.states.get(N(e)), L.hass.states.get(N(e.replace(".min_inverter_", ".min_slave_")))
        if a is not None and b is not None and a.state != b.state and (nu - a.last_changed).total_seconds() > 180:
            return False
    return _deye_tou(L, N)


def _enhed(L: Laeser, e: str) -> bool:
    """Som skabelonens `device_id(e) is not none`: entiteten hører til en enhed (registret, eller en enhed med netop det navn)."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    if (r := er.async_get(L.hass).async_get(e)) is not None:
        return r.device_id is not None
    return any((d.name_by_user or d.name) == e for d in dr.async_get(L.hass).devices.values())


def _huawei(select: str, gyldige: tuple[str, ...]):
    """Batteriets/EMMA's driftstilstand er en, Wattlas kan styre i, og batteri og inverter er enheder i registret."""
    return lambda L, N: (L.st(N(select)) in gyldige and _enhed(L, N("sensor.min_luna_state_of_capacity"))
                         and _enhed(L, N("sensor.min_huawei_input_power")))


_LADER = lambda L, N: tal(L.st(LADEEFFEKT), 0) > 0  # noqa: E731 (opsætningens ladeeffekt er sat)
SPH_UR_S = 300  # 1.1.3 SPH: tidsvinduerne er inverterens eneste nedtælling – dens ur må højst gå så meget forkert
SPH_VINDUER = tuple(f"select.min_sph_{m}_first_time_{i}" for m in ("battery", "grid") for i in range(2, 7))


def sph_ur(L: Laeser, N) -> bool:
    """Inverterens ur (sensoren "RTC", lokal tid uden tidszone) passer med Home Assistants inden for SPH_UR_S. Ukendt = ikke klar."""
    from homeassistant.util import dt as dt_util
    try:
        ur = dt_util.parse_datetime(L.st(N("sensor.min_sph_rtc")))
    except ValueError:
        ur = None
    if ur is None:
        return False
    if ur.tzinfo is None:
        ur = ur.replace(tzinfo=dt_util.get_default_time_zone())
    return abs((ur - L.nu()).total_seconds()) <= SPH_UR_S


def _sph(L: Laeser, N) -> bool:
    """SPH: uret passer, dine egne vinduer 2–6 er slået fra (de, solax_modbus kan læse), og vindue 1 er Wattlas' (slået fra, før Wattlas
    har overtaget – ellers er det dit)."""
    from .maalekilde import _husk
    egne = all(L.st(N(e)) in ("Disabled", "unknown", "unavailable") for e in SPH_VINDUER)
    vindue1 = _husk(L, "switch.wattlas_sph_styret") == "on" or all(
        L.st(N(f"select.min_sph_{m}_first_time_1")) == "Disabled" for m in ("battery", "grid"))
    return sph_ur(L, N) and egne and vindue1 and _LADER(L, N)
_HUAWEI = dict(tal_max=("number.min_luna_maximum_charging_power", "number.min_luna_maximum_discharging_power"),
               vaerdi=("sensor.min_huawei_device_status", "switch.min_luna_charge_from_grid"), kilde_ok="huawei_ok")

KANALER = {
    "deye_solarman": Kanal(tal=("number.min_inverter_battery_max_charging_current", "number.min_inverter_battery_max_discharging_current",
                                "number.min_inverter_battery_grid_charging_current"), program=DEYE_PROG, friskhed="solarman_heartbeat",
                           vaerdi=("sensor.min_inverter_device_state", "switch.min_inverter_battery_grid_charging"), ekstra=_deye_tou,
                           ekstra_kilder=("select.min_inverter_time_of_use",)),
    "deye_esphome": Kanal(tal=("number.min_inverter_maximum_battery_charge_current", "number.min_inverter_maximum_battery_discharge_current",
                               "number.min_inverter_maximum_battery_grid_charge_current"),
                          program=("number.min_inverter_time_point_{i}_capacity", "number.min_inverter_time_point_{i}_power", "switch.emhass_netladning_p{i}"),
                          friskhed="solarman_heartbeat", vaerdi=("sensor.min_inverter_running_status", "switch.min_inverter_grid_charge"),
                          ekstra=lambda L, N: L.st(N("switch.min_inverter_time_of_use")) == "on", ekstra_kilder=("switch.min_inverter_time_of_use",)),
    "deye_parallel": Kanal(tal=("number.min_inverter_battery_max_charging_current", "number.min_inverter_battery_max_discharging_current",
                                "number.min_inverter_battery_grid_charging_current"), program=DEYE_PROG, friskhed="solarman_heartbeat",
                           vaerdi=("sensor.min_inverter_device_state", "switch.min_inverter_battery_grid_charging", "switch.min_slave_battery_grid_charging"),
                           ekstra=_parallel, ekstra_kilder=PARALLEL + tuple(e.replace(".min_inverter_", ".min_slave_") for e in PARALLEL)),
    "sunmate": Kanal(tal=tuple("number.min_sunmate_" + k for k in ("battery_max_charge", "battery_max_discharge", "battery_max_grid_charge", "inverter_control_mode")),
                     program=("number.min_sunmate_timepoint_{i}_capacity", "number.min_sunmate_timepoint_{i}_power", "switch.min_sunmate_charge_p{i}"),
                     friskhed="sunmate_heartbeat", vaerdi=("sensor.min_sunmate_inverter_status", "switch.min_sunmate_grid_charge"),
                     ekstra=lambda L, N: L.st(N("switch.min_sunmate_timeofuse")) == "on" and tal(L.st(N("number.min_sunmate_inverter_control_mode")), -1) == 2,
                     ekstra_kilder=("switch.min_sunmate_timeofuse",)),
    "huawei": Kanal(**_HUAWEI, ekstra=_huawei("select.min_luna_working_mode", ("maximise_self_consumption",)),
                    ekstra_kilder=("select.min_luna_working_mode",)),
    "huawei_emma": Kanal(**_HUAWEI, ekstra=_huawei("select.min_emma_ess_control_mode", ("maximum_self_consumption", "third_party_dispatch")),
                         ekstra_kilder=("select.min_emma_ess_control_mode",)),
    "sofar": Kanal(findes=("number.min_sofar_passive_minimum_battery_power", "number.min_sofar_passive_maximum_battery_power",
                           "number.min_sofar_passive_desired_grid_power", "select.min_sofar_passive_timeout", "select.min_sofar_passive_timeout_action"),
                   kilde_ok="sofar_ok", vaerdi=("select.min_sofar_energy_storage_mode",),
                   knapper=("button.min_sofar_passive_update_timeout", "button.min_sofar_passive_update_battery_charge_discharge"),
                   ekstra=_LADER, ekstra_kilder=(LADEEFFEKT,)),
    "solax": Kanal(findes=("number.min_solax_remotecontrol_active_power_mode_1", "number.min_solax_remotecontrol_autorepeat_duration_mode_1_9"),
                   kilde_ok="solax_ok", vaerdi=("select.min_solax_remotecontrol_power_control_mode_1",),
                   knapper=("button.min_solax_remotecontrol_trigger_mode_1_7",), ekstra=_LADER, ekstra_kilder=(LADEEFFEKT,)),
    "solis": Kanal(findes=("number.min_solis_dispatch_power", "number.min_solis_dispatch_failsafe_interval", "select.min_solis_dispatch_control_mode",
                           "select.min_solis_dispatch_grid_charging"), kilde_ok="solis_ok",
                   knapper=("button.min_solis_prepare_remote_dispatch", "button.min_solis_apply_remote_dispatch", "button.min_solis_disable_remote_dispatch"),
                   ekstra=lambda L, N: tal(L.st(N("sensor.min_solis_remote_dispatch_function_version")), 0) >= 1 and _LADER(L, N),
                   ekstra_kilder=("sensor.min_solis_remote_dispatch_function_version", LADEEFFEKT)),
    "growatt": Kanal(tal=("number.min_growatt_vpp_power", "number.min_growatt_vpp_time", "number.min_growatt_vpp_ac_charge_max_power_2"),
                     kilde_ok="growatt_ok", vaerdi=("select.min_growatt_vpp_remote_control", "select.min_growatt_vpp_allow_ac_charging"),
                     ekstra=lambda L, N: L.st(N("select.min_growatt_vpp_status")) == "Enabled" and _LADER(L, N),
                     ekstra_kilder=("select.min_growatt_vpp_status", LADEEFFEKT)),
    "growatt_sph": Kanal(tal=tuple(f"number.min_sph_{k}" for k in ("battery_first_charge_rate", "battery_first_maximum_soc", "grid_first_discharge_rate",
                                                                   "grid_first_battery_minimum_soc")),
                         findes=tuple(f"time.min_sph_{m}_first_time_1_{x}" for m in ("battery", "grid") for x in ("begin", "end")),
                         vaerdi=("select.min_sph_battery_first_time_1", "select.min_sph_grid_first_time_1", "select.min_sph_battery_first_charge_from_grid"),
                         kilde_ok="growatt_ok", ekstra=_sph,
                         ekstra_kilder=("sensor.min_sph_rtc", *SPH_VINDUER, "switch.wattlas_sph_styret", LADEEFFEKT)),
    "growatt_spf": Kanal(vaerdi=("sensor.min_spf_output", "sensor.min_spf_lader", "sensor.min_spf_netstroem"), kilde_ok="spf_ok"),
    "sonnen": Kanal(tal=(*(f"sensor.min_sonnen_maaler_{x}_l{i}" for x in ("w", "v") for i in (1, 2, 3)), "number.wattlas_netladestroem"),
                    vaerdi=("sensor.min_sonnen_status", "switch.wattlas_netladning"), kilde_ok="sonnen_ok", alder_s=25,
                    ekstra=lambda L, N: er_tal(L.attr(N("sensor.min_sonnen_status"), "OperatingMode"))),
}


def ok(L: Laeser, k: Kanal) -> bool:
    erst = erstatninger(L.hass)
    N = lambda e: navn(erst, e)  # noqa: E731 (brugerens navne)
    st = lambda e: L.st(N(e))  # noqa: E731
    klar = (all(er_tal(st(e)) or (e == GROWATT_LOFT and growatt_uden_loft(L.hass, erst)) for e in k.tal)
            and all((s := L.hass.states.get(N(e))) is not None and s.state != "unavailable" for e in k.findes)
            and all(_har(L, N(e)) for e in k.vaerdi) and all(L.hass.states.get(N(e)) is not None for e in k.knapper)
            and all(er_tal(st(k.program[0].format(i=i))) and er_tal(st(k.program[1].format(i=i))) and _har(L, N(k.program[2].format(i=i)))
                    for i in range(1, 7)))
    klar = klar and all(er_tal(st(e)) and er_tal(L.attr(N(e), "max")) for e in k.tal_max)
    return bool(klar and (k.kilde_ok is None or L.attr(MK, k.kilde_ok) == True)  # noqa: E712 (som is_state_attr: True == 1)
                and 0 <= L.nu().timestamp() - tal(L.attr(MK, k.friskhed), 0) <= k.alder_s and k.ekstra(L, N))


def _kanal(L: Laeser) -> Kanal | None:
    from .maalinger import _mappe
    return KANALER.get(_mappe(L.hass))


def _beregn(L: Laeser):
    k = _kanal(L)
    return (ok(L, k) if k else False), {}, True


def _kilder(L: Laeser) -> tuple[str, ...]:
    """Alt, skabelonen læste (med brugerens navne) – så sensoren regner igen ved hver ændring, som skabelonen."""
    if (k := _kanal(L)) is None:
        return (MK,)
    erst = erstatninger(L.hass)
    prog = tuple(p.format(i=i) for p in k.program for i in range(1, 7))
    return (MK, *(navn(erst, e) for e in (*k.tal, *k.tal_max, *k.findes, *k.vaerdi, *k.knapper, *prog, *k.ekstra_kilder)))


def _kendt(hass) -> bool:
    from .maalinger import _mappe
    return _mappe(hass) in KANALER


SENSORER = (Beskrivelse("emhass_styrekanal_ok", "EMHASS styrekanal", None, _beregn, _kilder, enhed=None, domaene="binary_sensor",
                        minut=True, kun=_kendt),)  # (minut: friskheden og Deye-parallels 3 min bruger now())
