"""De fleksible forbrugeres fasevagter som egne sensorer (før: skabeloner i wattlas_forbruger.yaml og de byggede wattlas_forbruger2/3.yaml,
omskrivningen fase 3). Forbrugerens automation (YAML) slukker på dem: "overbelaster" efter 1 minut over hovedsikringen (eller importloftet
skaleret op til den), "over reguleringsgrænsen" efter 10 minutter over fasegrænsen/importloftet, når hovedsikringen er sat højere.
Rene beregninger som 0.9.0's skabeloner – tests/test_fasevagt.py. Mangler en måling, regnes faserne med 230 V og tallene med 0 som i 0.9.0."""
from __future__ import annotations

from .strompris import Beskrivelse, Laeser, Resultat, tal

FASE, SIKRING, IMPORT = "number.wattlas_fase_graense_a", "number.wattlas_sikring_a", "number.wattlas_import_graense_w"
NET, FRISK = "sensor.emhass_m_grid_out_total_power", "binary_sensor.emhass_ui_data_frisk"
CT = tuple(f"sensor.emhass_m_external_ct_w_l{i}" for i in (1, 2, 3))
V = tuple(f"sensor.emhass_m_grid_current_v_l{i}" for i in (1, 2, 3))


def _kører(L: Laeser, n: int) -> bool:
    return (L.st(f"switch.wattlas_forbruger{n}_aktiv") == "on" and L.st(FRISK) == "on"
            and L.st(L.st(f"text.wattlas_forbruger{n}_entitet")) == "on")


def _over(L: Laeser, graense_a: float, import_faktor: float) -> bool:
    # vendt ("ikke under grænsen"): et tal, der ikke kan sammenlignes (nan), tæller som over – vagten slår til (ens for alle almindelige tal)
    return not tal(L.st(NET), 0) <= tal(L.st(IMPORT), 0) * import_faktor or any(
        not tal(L.st(CT[i]), 0) <= graense_a * tal(L.st(V[i]), 230) for i in range(3))


def overbelaster(n: int):
    def beregn(L: Laeser) -> Resultat:
        g = tal(L.st(FASE), 0)
        sik = max(tal(L.st(SIKRING), 0), g)
        return _kører(L, n) and _over(L, sik, sik / g if g > 0 else 1), {}, True
    return beregn


def over_regulering(n: int):
    def beregn(L: Laeser) -> Resultat:
        g = tal(L.st(FASE), 0)
        return tal(L.st(SIKRING), 0) > g and _kører(L, n) and _over(L, g, 1), {}, True
    return beregn


def _kilder(n: int):
    return lambda L: (FASE, SIKRING, IMPORT, NET, FRISK, *CT, *V, f"switch.wattlas_forbruger{n}_aktiv", f"text.wattlas_forbruger{n}_entitet",
                      L.st(f"text.wattlas_forbruger{n}_entitet"))


_B = {"domaene": "binary_sensor", "enhed": None, "device_class": "problem"}
SENSORER = tuple(x for n in (1, 2, 3) for x in (
    Beskrivelse(f"wattlas_forbruger{n}_overbelaster", f"Wattlas forbruger{'' if n == 1 else f' {n}'} overbelaster", None, overbelaster(n),
                _kilder(n), **_B, til_s=60),
    Beskrivelse(f"wattlas_forbruger{n}_over_regulering", f"Wattlas forbruger{'' if n == 1 else f' {n}'} over reguleringsgrænsen", None,
                over_regulering(n), _kilder(n), **_B, til_s=600),
))
