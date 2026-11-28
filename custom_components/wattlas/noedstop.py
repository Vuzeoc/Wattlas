"""Nødstop-kæden (før: skabeloner i packages/wattlas/emhass_overblik.yaml, omskrivningen fase 3): friske målinger, plan i aktuel halvtime,
data-/planfejl og batteriets grænser, som reguleringen, selvforbruget, forbrugerne og varmtvandet (YAML) læser. Rene beregninger som 0.9.0's
skabeloner (tests/test_beskeder.py sammenligner dem). Fejlretningen er den samme: mangler noget, er målingerne ikke friske, og grænsen er 0 W."""
from __future__ import annotations

import math

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, tal

STYRING, KLAR, BRUGBAR = "switch.emhass_styring_aktiv", "input_boolean.emhass_opstart_klar", "binary_sensor.emhass_plan_brugbar"
FRISK, BESKED, NET = "binary_sensor.emhass_ui_data_frisk", "binary_sensor.emhass_ui_beskeddata_ok", "binary_sensor.emhass_ui_netdata_ok"
SOC, V, BATT, STATUS = "sensor.emhass_m_battery_soc", "sensor.emhass_m_battery_voltage", "sensor.emhass_m_battery_output_w_power", "sensor.emhass_m_inverter_status"
KILDE, PLANVALG = "sensor.emhass_maalekilde", "sensor.emhass_planvalg"
_MAAL = ("sensor.emhass_m_load_w_totalpower", "sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_external_ct_w_l1",
         "sensor.emhass_m_external_ct_w_l2", "sensor.emhass_m_external_ct_w_l3")
_FASE_V = tuple(f"sensor.emhass_m_grid_current_v_l{i}" for i in (1, 2, 3))
KANALER = ("Deye", "Solarman", "SunMate", "Huawei", "Growatt", "ESPHome", "Sonnen", "SolaX", "Sofar", "Solis", "SPF")


def _floor(x: float) -> int:
    return int(math.floor(x))  # som Jinjas round(0, 'floor')


def _graense(effekt: str, amp: str, maaling: str, faktor: float, v: float | None = None) -> Resultat:
    """min(effektloft, ⌊min(brugerens A, aflæst A) · V · faktor⌋), 0 når den aflæste grænse mangler (eller spændingen er uden for 45–58 V)."""
    def beregn(L: Laeser) -> Resultat:
        a = tal(L.st(maaling), 0)
        spaending = tal(L.st(V), 0) if v is None else v
        ok = a > 0 and (v is not None or 45 <= spaending <= 58)
        return (min(tal(L.st(effekt), 0), _floor(min(tal(L.st(amp), 0), a) * spaending * faktor)) if ok else 0), {}, True
    return beregn


_aflad_maalt = _graense("number.wattlas_maks_afladeeffekt_w", "number.wattlas_maks_afladestroem_a", "sensor.wattlas_maks_afladestroem", 0.95)


def afladegraense(L: Laeser) -> Resultat:
    v, _, ok = _aflad_maalt(L)
    return v, {"stroemgraense_a": min(tal(L.st("number.wattlas_maks_afladestroem_a"), 0), tal(L.st("sensor.wattlas_maks_afladestroem"), 0)),
               "forklaring": "AC-loft fra den aflæste afladegrænse, højst wattlas_maks_afladestroem_a, aktuel batterispænding og 95 % effektivitet. "
                             "Ingen ændring af inverterens installerede amperegrænse."}, ok


def plan_ladegraense(L: Laeser) -> Resultat:
    v, _, ok = _graense("number.wattlas_maks_ladeeffekt_w", "number.wattlas_maks_ladestroem_a", "sensor.wattlas_maks_ladestroem", 1, 45)(L)
    return v, {"forklaring": "Samlet modelgrænse ved 45 V og aflæst maksimum, højst wattlas_maks_ladestroem_a. Netopladning begrænses separat af "
                             "pladsen på hver fase."}, ok


plan_afladegraense = _graense("number.wattlas_maks_afladeeffekt_w", "number.wattlas_maks_afladestroem_a", "sensor.wattlas_maks_afladestroem", 0.95, 45)


def data_frisk(L: Laeser) -> Resultat:
    soc = tal(L.st(SOC), -1)
    return (L.st(BESKED) == "on" and all(er_tal(L.st(e)) for e in _MAAL) and all(200 <= tal(L.st(e), 0) <= 255 for e in _FASE_V)
            and 0 <= soc <= 100 and abs(soc - soc) < 0.1  # (SOC-hjælperen var den samme måling; en NaN fejler som i skabelonen)
            and 45 <= tal(L.st(V), 0) <= 58 and L.st(STATUS) == "Normal"), \
        {"forklaring": "Samlet målesæt fra styrekanalens målekilde. Rå kildetidsstempler kontrolleres før valg. SOC 0–100 %, batteri 45–58 V, "
                       "faser 210–250 V og Normal status kræves. Styrekanalen kontrolleres separat."}, True


def plan_frisk(L: Laeser) -> Resultat:
    return L.st(PLANVALG) == "Frisk" and L.st(BRUGBAR) == "on", {}, True


def planfejl(L: Laeser) -> Resultat:
    return L.st(STYRING) == "on" and L.st(KLAR) == "on" and L.st(BRUGBAR) != "on", \
        {"forklaring": "Ingen frisk eller brugbar gemt plan i tre minutter. Reserveplan må højst være to timer gammel og skal dække den aktuelle "
                       "halvtime. Se EMHASS-log og beregningsscriptets spor."}, True


def datafejl(L: Laeser) -> Resultat:
    frisk = L.st(FRISK) == "on"
    return L.st(STYRING) == "on" and not frisk, {"forklaring": (
        "Ingen aktuel datafejl. Afventer fem sammenhængende minutter med godkendte målinger før OK." if frisk else
        "Målekontrollen afviser data: Kontrollér fælles datalivstegn inden for 90 sekunder, numeriske målinger, SOC 0–100 %, SOC-hjælper, "
        "batterispænding 45–58 V, fasespændinger 210–250 V og Normal inverterstatus. Netopladning stoppes af styringen.")}, True


def netdata_ok(L: Laeser) -> Resultat:
    return L.st(KILDE) in KANALER and 0 <= L.nu().timestamp() - tal(L.attr(KILDE, "sample_time"), 0) <= 25, {}, True


def beskeddata_ok(L: Laeser) -> Resultat:
    return (L.st(NET) == "on" and all(er_tal(L.st(e)) for e in (SOC, V, BATT)) and 0 <= tal(L.st(SOC), -1) <= 100
            and tal(L.st(V), 0) > 0), {}, True


_W = {"enhed": "W", "device_class": "power", "state_class": "measurement"}
_BIN = {"domaene": "binary_sensor", "enhed": None}
SENSORER = (
    Beskrivelse("emhass_ui_afladegraense_w", "EMHASS afladegrænse W", None, afladegraense,
                (V, "sensor.wattlas_maks_afladestroem", "number.wattlas_maks_afladeeffekt_w", "number.wattlas_maks_afladestroem_a"), enhed="W"),
    Beskrivelse("emhass_ui_plan_ladegraense_w", "EMHASS plan ladegrænse W", None, plan_ladegraense,
                ("sensor.wattlas_maks_ladestroem", "number.wattlas_maks_ladeeffekt_w", "number.wattlas_maks_ladestroem_a"), **_W),
    Beskrivelse("emhass_ui_plan_afladegraense_w", "EMHASS plan afladegrænse W", None, plan_afladegraense,
                ("sensor.wattlas_maks_afladestroem", "number.wattlas_maks_afladeeffekt_w", "number.wattlas_maks_afladestroem_a"), **_W),
    Beskrivelse("emhass_ui_data_frisk", "EMHASS friske driftsmålinger", None, data_frisk, (BESKED, SOC, V, STATUS) + _MAAL + _FASE_V, **_BIN),
    Beskrivelse("emhass_ui_plan_frisk", "EMHASS plan i aktuel halvtime", None, plan_frisk, (PLANVALG, BRUGBAR), **_BIN),
    Beskrivelse("emhass_ui_planfejl", "EMHASS mangler en aktuel plan", None, planfejl, (STYRING, KLAR, BRUGBAR), **_BIN,
                device_class="problem", til_s=180, fra_s=60),
    Beskrivelse("emhass_ui_datafejl", "EMHASS mangler friske målinger", None, datafejl, (STYRING, FRISK), **_BIN,
                device_class="problem", til_s=120, fra_s=300),
    Beskrivelse("emhass_ui_netdata_ok", "EMHASS netdata til overvågning", None, netdata_ok, (KILDE,), **_BIN, minut=True),
    Beskrivelse("emhass_ui_beskeddata_ok", "EMHASS målinger til beskedkontrol", None, beskeddata_ok, (NET, SOC, V, BATT), **_BIN),
)
