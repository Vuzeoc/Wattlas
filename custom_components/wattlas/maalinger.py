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

FORKLARING = {  # styrekanalfejlens forklaring pr. kanal (ordret fra kanalernes skabeloner)
    'deye_esphome': 'Deye-styrekanalen eller driftsindstillingerne er ikke klar. Deye kan levere målinger, men kan ikke overtage skriveadgangen. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'deye_parallel': 'Deye-styrekanalen eller driftsindstillingerne er ikke klar. Deye kan levere målinger, men kan ikke overtage skriveadgangen. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'deye_solarman': 'Deye-styrekanalen eller driftsindstillingerne er ikke klar. Deye kan levere målinger, men kan ikke overtage skriveadgangen. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'growatt': 'Growatt-styrekanalen er ikke klar – målinger mangler eller er gamle, VPP Status står ikke på "Enabled", VPP-indstillingerne findes ikke i solax_modbus, eller batteriet gjorde det modsatte af, hvad Wattlas bad om. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'growatt_spf': 'SPF-styrekanalen er ikke klar – der kommer ingen målinger fra Solar Assistant over MQTT, regnestykket mellem sol, batteri, net og forbrug passer ikke, eller Solar Assistant tog ikke imod en indstilling (er "Allow setting changes" slået til under MQTT Broker? Se sensor.min_spf_svar). Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'huawei': 'Huawei-styrekanalen er ikke klar – målinger, skriveadgang (Huawei Solar med elevate permissions), batteriets indstillinger mangler, eller batteriets Working Mode er ikke "Maximise self consumption". Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'huawei_emma': "Huawei-styrekanalen er ikke klar – målinger, skriveadgang (Huawei Solar med elevate permissions), batteriets indstillinger mangler, EMMA's ESS Control Mode er forkert, eller regnestykket mellem sol, batteri, salg og husforbrug passer ikke (fortegn). Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.",
    'sofar': 'Sofar-styrekanalen er ikke klar – målinger mangler eller er gamle, regnestykket mellem sol, batteri, net og husforbrug passer ikke (fortegn), eller "Energy Storage Mode" og Passive-entiteterne mangler i solax_modbus. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'solax': 'SolaX-styrekanalen er ikke klar – målinger mangler eller er gamle, fjernstyringen (Remotecontrol, mode 1) findes ikke i solax_modbus (kræver en G4 eller nyere), eller batteriet gjorde det modsatte af, hvad Wattlas bad om. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'solis': 'Solis-styrekanalen er ikke klar – målinger mangler eller er gamle, regnestykket mellem sol, batteri, net og husforbrug passer ikke (fortegn), Remote Dispatch findes ikke (kræver plugin "Solis FB00" og "Remote Dispatch Function Version" 1 eller mere), eller batteriet gjorde det modsatte af, hvad Wattlas bad om. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
    'sonnen': 'Sonnen-styrekanalen er ikke klar. Kontrollér at batteriet svarer, at "JSON API for Writing" er slået til i Software-Integration, og at tokenet virker. Netopladning er forsøgt stoppet; faktisk batteridrift skal kontrolleres i batteriets eget dashboard.',
    'sunmate': 'SunMate-styrekanalen eller driftsindstillingerne er ikke klar. Deye kan levere målinger, men kan ikke overtage skriveadgangen. Netopladning er forsøgt stoppet; faktisk inverterdrift skal kontrolleres.',
}


def styrekanalfejl(L: Laeser) -> Resultat:
    """Styringen er slået til, men styrekanalen er ikke klar (efter 120 s; væk igen efter 30 s)."""
    return (L.st("switch.emhass_styring_aktiv") == "on" and L.st("binary_sensor.emhass_styrekanal_ok") != "on"), {
        "forklaring": FORKLARING.get(_mappe(L.hass), "")}, True


SENSORER += (Beskrivelse("emhass_ui_styrekanalfejl", "EMHASS mangler inverterstyring", None, styrekanalfejl,
                         ("switch.emhass_styring_aktiv", "binary_sensor.emhass_styrekanal_ok"), enhed=None, device_class="problem",
                         domaene="binary_sensor", til_s=120, fra_s=30),)
