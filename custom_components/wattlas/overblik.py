"""Overblikkets sensorer (før: skabeloner i packages/wattlas/emhass_overblik.yaml, omskrivningen fase 3): planens alder, energi over
reserven, aktiv periode, faseestimater, planens batterieffekt – og købs-/salgsprisen, som reguleringen og solsalget læser.
Rene beregninger som skabelonerne; tests/test_overblik.py sammenligner dem med 0.9.0's skabeloner."""
from __future__ import annotations

from homeassistant.util import dt as dt_util

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, tal

PLAN_TID = "datetime.emhass_plan_tid"  # Wattlas' driftsflag (YAML) – flyttes med planen i fase 4


def _ts(v: str, std: float) -> float:
    """Som skabelonernes `as_timestamp(x, std)`."""
    try:
        return dt_util.as_timestamp(v)
    except (TypeError, ValueError, OSError):  # OSError: datoer før 1970 på nogle systemer
        return std


def plan_alder(L: Laeser) -> Resultat:
    t = _ts(L.st(PLAN_TID), 0)
    return (round((L.nu().timestamp() - t) / 60, 1) if t > 0 else None), {}, t > 0


def energi_over_reserve(L: Laeser) -> Resultat:
    ok = er_tal(L.st("sensor.emhass_m_battery_soc"))
    gulv = max(5, tal(L.st("number.wattlas_reserve"), 15))  # brugerens reserve; ukendt = 15 som før
    return (round(max(0, tal(L.st("sensor.emhass_m_battery_soc"), 0) - gulv) * tal(L.st("number.wattlas_batteri_kwh"), 0) / 100, 2) if ok else None), {}, ok


def aktiv_periode(L: Laeser) -> Resultat:
    h = L.nu().hour
    return (6 if h < 1 else 1 if h < 5 else 2 if h < 9 else 3 if h < 13 else 4 if h < 17 else 5 if h < 21 else 6), {}, True


def _fase(i: int):
    def beregn(L: Laeser) -> Resultat:
        w, v = f"sensor.emhass_m_external_ct_w_l{i}", f"sensor.emhass_m_grid_current_v_l{i}"
        ok = er_tal(L.st(w)) and tal(L.st(v), 0) > 0
        return (round(tal(L.st(w), 0) / tal(L.st(v), 1), 1) if ok else None), {}, ok
    return beregn


def plan_batteri_dc(L: Laeser) -> Resultat:
    ok = L.st("binary_sensor.emhass_plan_brugbar") == "on" and er_tal(L.st("number.emhass_plan_batteri_w"))
    b = tal(L.st("number.emhass_plan_batteri_w"), 0)
    return (round(b / 0.95 if b >= 0 else b * 0.95, 1) if ok else None), \
        {"forklaring": "Planens AC-effekt omregnet til estimeret batterieffekt med 95 % effektivitet, til sammenligning med rå DC-måling."}, ok


_SPOT = "sensor.wattlas_spotpris"


def koebspris(L: Laeser) -> Resultat:
    """Spotpris + (nettarif for timen + elafgift) × 1,25 + tillæg."""
    if not er_tal(L.st(_SPOT)):
        return None, {}, False
    h, n = L.nu().hour, lambda e: tal(L.st(f"number.wattlas_{e}"), 0)
    net = n("nettarif_lav") if h < 6 else n("nettarif_spids") if 17 <= h < 21 else n("nettarif_hoej")
    return round(tal(L.st(_SPOT), 0) + (net + n("elafgift")) * 1.25 + n("tillaeg"), 4), {}, True


def salgspris(L: Laeser) -> Resultat:
    """Spotpris uden moms − indfødningstarif × 1,25 − gebyr."""
    if not er_tal(L.st(_SPOT)):
        return None, {}, False
    n = lambda e: tal(L.st(f"number.wattlas_{e}"), 0)  # noqa: E731
    return round(tal(L.st(_SPOT), 0) / 1.25 - n("salg_nettarif") * 1.25 - n("salg_gebyr"), 4), {}, True


_TARIF = tuple(f"number.wattlas_{e}" for e in ("nettarif_lav", "nettarif_hoej", "nettarif_spids", "elafgift", "tillaeg"))
SENSORER = (
    Beskrivelse("emhass_ui_koebspris", "EMHASS beregnet købspris", None, koebspris, (_SPOT,) + _TARIF, minut=True,
                state_class="measurement"),  # (fase 8: før homeassistant: customize i energi_okonomi.yaml – statistikken fortsætter)
    Beskrivelse("emhass_ui_salgspris", "EMHASS foreløbig salgspris", None, salgspris,
                (_SPOT, "number.wattlas_salg_nettarif", "number.wattlas_salg_gebyr")),
    Beskrivelse("emhass_ui_plan_alder", "EMHASS planens alder", None, plan_alder, (PLAN_TID,), enhed="min", minut=True),
    Beskrivelse("emhass_ui_energi_til_raadighed", "EMHASS energi over reserve", None, energi_over_reserve,
                ("sensor.emhass_m_battery_soc", "number.wattlas_batteri_kwh", "number.wattlas_reserve"), enhed="kWh"),
    Beskrivelse("emhass_ui_aktiv_periode", "EMHASS aktiv periode", "mdi:clock-outline", aktiv_periode, (), enhed=None, minut=True),
    *(Beskrivelse(f"emhass_ui_fase_{i}", f"EMHASS fase {i} strømestimat", None, _fase(i),
                  (f"sensor.emhass_m_external_ct_w_l{i}", f"sensor.emhass_m_grid_current_v_l{i}"), enhed="A") for i in (1, 2, 3)),
    Beskrivelse("emhass_ui_plan_batteri_dc_w", "EMHASS plan batteri DC W", None, plan_batteri_dc,
                ("binary_sensor.emhass_plan_brugbar", "number.emhass_plan_batteri_w"), enhed="W", device_class="power", state_class="measurement"),
)
