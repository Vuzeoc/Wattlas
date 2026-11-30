"""Kanalernes 14 målinger som egne sensorer (omskrivningen fase 7 – før: skabeloner i hver kanals emhass_maalinger.yaml, ens på nær
kildernes navne). De læser målekilden (sensor.emhass_maalekilde – kanalens trigger-skabelon, stadig YAML: hver kanal har sit eget
fortegn, sin reserve og sit regnestykke-tjek) og er kun tilgængelige, når kilden er den installerede kanals måling, prøven højst er 25 s gammel, og
værdien er et tal. Tvilling mod alle 12 kanaler: tests/test_maalinger.py."""
from __future__ import annotations

from .strompris import Beskrivelse, Laeser, Resultat, er_tal, som_skabelon, tal

MK = "sensor.emhass_maalekilde"
KILDER = {"deye_solarman": ("Deye", "Solarman"), "deye_parallel": ("Deye", "Solarman"), "deye_esphome": ("Deye", "ESPHome"), "sunmate": ("Deye", "SunMate"),
          "growatt": ("Growatt",), "growatt_spf": ("SPF",), "huawei": ("Huawei",), "huawei_emma": ("Huawei",), "sofar": ("Sofar",), "solax": ("SolaX",),
          "solis": ("Solis",), "sonnen": ("Sonnen",)}  # kanalens mappe → målekildens navne, når den har en måling ("Ingen" = ingen)


def _mappe(hass) -> str | None:
    """Den installerede kanals mappe (opsætningens "kanal") – uden opsætning ingen målekilde."""
    from . import installer
    e = hass.config_entries.async_entries("wattlas")
    return installer.KANALER.get(e[0].data.get("kanal"), (None,))[0] if e else None


MAAL = (("load_w_totalpower", "W", "power"), ("grid_out_total_power", "W", "power"), ("battery_output_w_power", "W", "power"),
        ("battery_soc", "%", "battery"), ("battery_voltage", "V", "voltage"), ("inverter_status", None, None),
        ("battery_temperature", "°C", "temperature"), ("inverter_temperature", "°C", "temperature"),
        ("external_ct_w_l1", "W", "power"), ("grid_current_v_l1", "V", "voltage"), ("external_ct_w_l2", "W", "power"),
        ("grid_current_v_l2", "V", "voltage"), ("external_ct_w_l3", "W", "power"), ("grid_current_v_l3", "V", "voltage"))


def _maaling(k: str):
    def beregn(L: Laeser) -> Resultat:
        kilde = L.st(MK)
        v = (L.attr(MK, "values") or {}).get(k, "unavailable")
        ok = kilde in KILDER.get(_mappe(L.hass), ()) and 0 <= L.nu().timestamp() - tal(L.attr(MK, "sample_time"), 0) <= 25 and (
            v not in ("unknown", "unavailable") if k == "inverter_status" else er_tal(v))
        if k == "inverter_status" and str(v).lower() == "normal":
            v = "Normal"
        return som_skabelon(str(v)), {"kilde": som_skabelon(kilde), "raw_reported": som_skabelon(str((L.attr(MK, "raw_reported") or {}).get(k, 0)))}, ok
    return beregn


SENSORER = tuple(Beskrivelse(f"emhass_m_{k}", f"EMHASS måling {k}", None, _maaling(k), (MK,), enhed=e, device_class=d,
                             state_class="measurement" if e else None, minut=True)  # (tilgængeligheden bruger now())
                 for k, e, d in MAAL)
