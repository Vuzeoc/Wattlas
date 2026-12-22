"""Overblikkets beskeds-sensorer (før: skabeloner i packages/wattlas/emhass_overblik.yaml, omskrivningen fase 3): periodens grænser, driften
og de binære problem-sensorer, som beskeds-automationerne læser (ingen styring). Rene beregninger som skabelonerne – tests/test_beskeder.py
sammenligner dem med 0.9.0's skabeloner; forsinkelsen (delay_on/delay_off) står i Beskrivelse og køres af binary_sensor.py som i HA."""
from __future__ import annotations

import math
import re

from .kilder import rund
from .reguler import HUS_INDE
from .strompris import Beskrivelse, Laeser, Resultat, er_tal, periode, som_skabelon, tal

STYRING, OVERTAGET, SKYGGE = "switch.emhass_styring_aktiv", "switch.emhass_har_overtaget", "switch.wattlas_skygge"
RESERVE = "number.wattlas_reserve"
PLAN_B, PLAN_NET, PLAN_SOC = "number.emhass_plan_batteri_w", "number.emhass_plan_net_w", "number.emhass_plan_soc"
SOC, BATT, FRISK, BRUGBAR = "sensor.emhass_m_battery_soc", "sensor.emhass_m_battery_output_w_power", "binary_sensor.emhass_ui_data_frisk", "binary_sensor.emhass_plan_brugbar"
START, HELIOS = "script.emhass_start", "script.emhass_test_helios"
KILDE, BESKED = "sensor.emhass_maalekilde", "binary_sensor.emhass_ui_beskeddata_ok"


def _program(felt: str):
    def beregn(L: Laeser) -> Resultat:
        v = L.st(f"number.wattlas_program_{periode(L.nu().hour)}_{felt}")
        return (v if er_tal(v) else None), {}, er_tal(v)  # skabelonen viser tilstanden ordret
    return beregn


def drift(L: Laeser) -> Resultat:
    on = lambda e: L.st(e) == "on"  # noqa: E731
    b = tal(L.st(PLAN_B), 0)
    v = ("Styring slukket" if not on(STYRING) else "Afventer automatisk genoptagelse" if not on("switch.emhass_opstart_klar")
         else "Starter styringen" if on(START) else "Opdaterer planen" if on(HELIOS)
         else "Styringens målekontrol afviser data" if not on(FRISK) else "Mangler inverterstyring" if not on("binary_sensor.emhass_styrekanal_ok")
         else "Ingen brugbar tidsplan" if not on(BRUGBAR) else "Kører gemt reserveplan" if on("binary_sensor.emhass_reserveplan_aktiv")
         else "Planen ønsker opladning" if b < -150 else "Planen ønsker afladning" if b > 150 else "Planen ønsker batteriro")
    return v, {}, True


def _forklaring(tekst: str):
    return {"forklaring": tekst}


def spaerre(L: Laeser) -> Resultat:
    m = L.attr("binary_sensor.wattlas_konfigureret", "mangler") or []  # | default([], true): tom/None → []
    mangler = ", ".join(str(x) for x in m)
    return (L.st(STYRING) == "on" and L.st(OVERTAGET) == "on" and L.st("binary_sensor.wattlas_konfigureret") == "off"), \
        _forklaring(f"Startspærren er faldet, så batteriet er sat i selvforbrug. Wattlas genoptager selv. Mangler: {mangler}".strip()), True  # (HA trimmer)


def ikke_givet_tilbage(L: Laeser) -> Resultat:
    """Styringen er slået fra, men inverteren er ikke givet tilbage ("har overtaget" står: den svarede ikke). Alle andre problem-sensorer kræver
    styringen "til" og går fra her – uden denne vidste brugeren intet (audit 3/12 A5). Ny i 1.0.0, ingen YAML-tvilling."""
    return (L.st(STYRING) == "off" and L.st(OVERTAGET) == "on"), _forklaring(
        "Inverteren er ikke givet tilbage endnu – den kan stå i Wattlas' sidste program (fx netladning). Styringen er slået fra, men inverteren "
        "tog ikke imod ordren om selvforbrug. Wattlas prøver igen hvert minut. Tjek forbindelsen til inverteren."), True


def netbelastning(L: Laeser) -> Resultat:
    b, pv, load = tal(L.st(BATT), 0), tal(L.st("sensor.emhass_solproduktion_samlet"), 0), tal(L.st("sensor.emhass_m_load_w_totalpower"), 0)
    fase = max(tal(L.st(f"sensor.emhass_ui_fase_{i}"), 0) for i in (1, 2, 3))
    graense = tal(L.st("number.wattlas_sikring_a"), 0) or tal(L.st("number.wattlas_fase_graense_a"), 0) * 1.25
    v = L.st(STYRING) == "on" and L.st("switch.wattlas_netladning") == "on" and -b / 0.95 - max(0, pv - load) > 500 and fase > graense
    return v, _forklaring("Netopladning fortsætter over 500 W i fem minutter samtidig med en fase over hovedsikringen (eller fasegrænsen + 25 %, "
                          "hvis den ikke er sat). Reguleringen bør have reduceret opladningen. W/V er et estimat, ikke målt RMS-strøm."), \
        L.st("binary_sensor.emhass_ui_netdata_ok") == "on"


def temperatur(L: Laeser) -> Resultat:
    t = tal(L.st("sensor.emhass_m_battery_temperature"), 20)
    return (t >= 45 or (t < 5 and tal(L.st(BATT), 0) < -300)), \
        _forklaring("Rapporteret batteritemperatur er mindst 45 °C, eller batteriet oplader under 5 °C. Det er valgte advarselstærskler. "
                    "Kontrollér begge batterier og BMS; én fælles sensor dækker ikke nødvendigvis begge."), er_tal(L.st("sensor.emhass_m_battery_temperature"))


BATTRUM = "text.wattlas_batteri_temperatur_entitet"  # 1.1.7: valgfri føler ved batteriet (tom = fra)


def batterirum_kold(L: Laeser) -> Resultat:
    """Kun overvågning (styrer intet): føleren ved batteriet under 5 °C. Utilgængelig, når ingen føler er valgt, eller den ikke melder et tal."""
    t = L.st(L.st(BATTRUM))  # (ingen føler valgt: "" eller "unknown" → findes ikke → "unknown")
    return tal(t, 99) < 5, _forklaring("Temperaturen ved batteriet er under 5 °C. Batteriets BMS kan så skrue ned for eller stoppe opladningen, "
                                       "og planen når måske ikke sit mål. Wattlas ændrer intet – det er kun en advarsel."), er_tal(t)


def inverterfejl(L: Laeser) -> Resultat:
    s = L.st("sensor.emhass_m_inverter_status")
    return s.lower() != "normal", _forklaring("Inverterens rapporterede status har været forskellig fra Normal i to minutter. Se den konkrete status "
                                              "og inverterens fejllog."), (L.hass.states.get("sensor.emhass_m_inverter_status") is not None
                                                                          and s not in ("unknown", "unavailable"))


def lav_soc(L: Laeser) -> Resultat:
    r = max(5, tal(L.st(RESERVE), 15))  # brugerens reserve (ned til 5 %); ukendt = 15 som før (1 % under = advarsel)
    return (L.st(STYRING) == "on" and tal(L.st(SOC), 100) < r - 1), \
        _forklaring(f"Batteriet er under {r - 1:g} %, selv om styringens reserve er {r:g} %. Kontrollér SOC-grænser og anden styring."), er_tal(L.st(SOC))


def _koerer(L: Laeser) -> bool:
    return L.st(STYRING) == "on" and not (L.st(START) == "on" or L.st(HELIOS) == "on") and L.st(BRUGBAR) == "on" and L.st(FRISK) == "on"


def indstillingsfejl(L: Laeser) -> Resultat:
    """Samme afrunding og regel som "EMHASS – reguler aktiv periode": effektgrænsen afviger fra det forventede."""
    b, g = tal(L.st(PLAN_B), 0), tal(L.st(PLAN_NET))
    cap = math.floor(tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) / 500) * 500
    soc = tal(L.st(SOC), -1)
    kap = min(100, max(5, math.floor(tal(L.st(PLAN_SOC), 15) / 5) * 5))
    forventet = cap if (b > 150 and g is not None and abs(g) <= 50) or kap >= 100 or soc <= kap else min(cap, max(0, math.floor(b / 100) * 100))
    # (1.1.0: under salg fra batteriet retter salget selv effekten efter den målte eksport – den afviger med vilje fra planens afladning; K3 5/12)
    p = tal(L.st(f"number.wattlas_program_{periode(L.nu().hour)}_power"), -99999)
    if L.hass.data.get(HUS_INDE):
        # (20/12) bilen lader, og reguleringen holder med vilje batteriet på husets eget forbrug (elbil_hus_w): lavere end planen er ikke en fejl.
        # Mere end planens afladning er (så lader batteriet bilen) – Fable-review/-audit 1.1.15: kontrollen må ikke være helt slukket
        forventet = min(cap, math.floor(b / 500) * 500)
        afviger = p > forventet + 100
    else:
        afviger = abs(p - forventet) > 100
    v = _koerer(L) and L.st("switch.wattlas_batterisalg_aktiv") != "on" and b > 150 and afviger
    return v, _forklaring("Effektgrænsen afviger fra den forventede regulering i mindst to minutter. Ved afladning og cirka nul netmål bruges loftet "
                          "beregnet ud fra aflæst strømgrænse, højst wattlas_maks_afladestroem_a, og aktuel spænding, ellers planlagt effekt begrænset "
                          "af samme loft. SOC-mål og mindst 15 % reserve gælder."), True


def lader_ikke(L: Laeser) -> Resultat:
    v = (_koerer(L) and L.st("switch.wattlas_netladning") == "on" and L.st(f"switch.emhass_netladning_p{periode(L.nu().hour)}") == "on"
         and L.st(SKYGGE) != "on" and tal(L.st(PLAN_B), 0) < -500
         and tal(L.st(SOC), 100) + 2 < tal(L.st("sensor.emhass_ui_periode_soc"), 0) and tal(L.st(BATT), -99999) > -100)
    return v, _forklaring("Netopladning er tilladt i den aktive periode, men batteriet tager ikke imod strøm trods afstand til SOC-målet. "
                          "Kontrollér BMS, inverter og ladeindstillinger."), True


def _som_skabelon(s: str):
    """En skabelons egenskab: et tal bliver et tal (som HA's resultat-tolkning), ellers teksten."""
    if re.fullmatch(r"-?(0|[1-9]\d*)", s):
        return int(s)
    if re.fullmatch(r"-?(0|[1-9]\d*)\.\d+", s):
        return float(s)
    return s


def energi_uden_soc(L: Laeser) -> Resultat:
    """Batteriets nettoenergi siden SOC sidst ændrede sig (integreret hvert 30. s og ved ændringer, kun med gyldige data og over 100 W);
    nulstilles ved ændret SOC eller målekilde. Mistanken bliver stående, til SOC ændrer sig. Som trigger-skabelonen i emhass_overblik.yaml."""
    soc, gl, t = tal(L.st(SOC), None), L.forrige or {}, L.nu().timestamp()
    dt, w, frisk = t - tal(gl.get("tid", 0), 0), tal(gl.get("watt", 0), 0), L.st(BESKED) == "on"
    energi = tal(L.tilstand, 0) + (w * dt / 3600000 if frisk and gl.get("gyldig", False) and 0 < dt <= 60 and abs(w) > 100 else 0)
    nulstil = soc is not None and (gl.get("soc") is None or soc != gl.get("soc") or gl.get("kilde") != L.st(KILDE))
    graense = 2.5 if soc is not None and (soc <= 25 or soc >= 90) else 1.0  # LiFePO4 holder SOC stille i bunden og toppen
    return (0 if nulstil else rund(energi, 6)), {
        "soc": soc if soc is not None else gl.get("soc"), "tid": t, "watt": tal(L.st(BATT), 0), "gyldig": frisk,
        "mistanke": False if nulstil else (gl.get("mistanke", False) or abs(energi) >= graense), "kilde": som_skabelon(L.st(KILDE))}, True


def soc_afvigelse(L: Laeser) -> Resultat:
    e = "sensor.emhass_ui_energi_uden_soc_aendring"
    return (L.st(STYRING) == "on" and L.attr(e, "mistanke") is True), {
        "forklaring": "Beregnet nettoenergi overstiger 1,0 kWh (2,5 kWh når SOC er højst 25 eller mindst 90 %) uden ændring i rapporteret SOC. "
                      "Deye-historikken viser, at dette kan forekomme i kildedataene. Advarslen dokumenterer en afvigelse; den beviser ikke "
                      "forbindelsesfejl og stopper ikke styringen. Nulstilles ved ændret SOC.",
        "energi_kwh": _som_skabelon(L.st(e))}, True


_PROG = tuple(f"number.wattlas_program_{i}_{f}" for i in range(1, 7) for f in ("power", "soc"))
_KOER = (STYRING, START, HELIOS, BRUGBAR, FRISK)
_B = {"domaene": "binary_sensor", "enhed": None, "device_class": "problem"}
SENSORER = (
    Beskrivelse("emhass_ui_periode_effekt", "EMHASS periodens effektgrænse", None, _program("power"), _PROG, enhed="W", minut=True),
    Beskrivelse("emhass_ui_periode_soc", "EMHASS periodens SOC-grænse", None, _program("soc"), _PROG, enhed="%", minut=True),
    Beskrivelse("emhass_ui_drift", "EMHASS drift", "mdi:state-machine", drift,
                (STYRING, "switch.emhass_opstart_klar", START, HELIOS, FRISK, "binary_sensor.emhass_styrekanal_ok", BRUGBAR,
                 "binary_sensor.emhass_reserveplan_aktiv", PLAN_B), enhed=None),
    Beskrivelse("emhass_ui_spaerre", "EMHASS mangler noget påkrævet", None, spaerre, (STYRING, OVERTAGET, "binary_sensor.wattlas_konfigureret"),
                **_B, til_s=120, fra_s=60),
    Beskrivelse("emhass_ui_ikke_givet_tilbage", "Wattlas inverteren er ikke givet tilbage", None, ikke_givet_tilbage, (STYRING, OVERTAGET),
                **_B, til_s=120, fra_s=60),
    Beskrivelse("emhass_ui_netbelastning", "EMHASS høj netbelastning", None, netbelastning,
                (BATT, "sensor.emhass_solproduktion_samlet", "sensor.emhass_m_load_w_totalpower", STYRING, "switch.wattlas_netladning",
                 "sensor.emhass_ui_fase_1", "sensor.emhass_ui_fase_2", "sensor.emhass_ui_fase_3", "number.wattlas_sikring_a",
                 "number.wattlas_fase_graense_a", "binary_sensor.emhass_ui_netdata_ok"), **_B, til_s=300, fra_s=60),
    Beskrivelse("emhass_ui_temperatur", "EMHASS kontrollér batteritemperatur", None, temperatur, ("sensor.emhass_m_battery_temperature", BATT),
                **_B, til_s=120, fra_s=60),
    Beskrivelse("emhass_ui_batterirum_kold", "Wattlas koldt ved batteriet", None, batterirum_kold, lambda L: (BATTRUM, L.st(BATTRUM)),
                **_B, til_s=1800, fra_s=600),
    Beskrivelse("emhass_ui_inverterfejl", "EMHASS kontrollér inverterstatus", None, inverterfejl, ("sensor.emhass_m_inverter_status",),
                **_B, til_s=120, fra_s=60),
    Beskrivelse("emhass_ui_lav_soc", "EMHASS batteri under reserve", None, lav_soc, (STYRING, SOC, RESERVE), **_B, til_s=120, fra_s=60),
    Beskrivelse("emhass_ui_indstillingsfejl", "EMHASS periode følger ikke planen", None, indstillingsfejl,
                _KOER + (PLAN_B, PLAN_NET, PLAN_SOC, "sensor.emhass_ui_afladegraense_w", SOC, "switch.wattlas_batterisalg_aktiv") + _PROG, **_B, til_s=120, fra_s=60, minut=True),
    Beskrivelse("emhass_ui_lader_ikke", "EMHASS netopladning uden ladeeffekt", None, lader_ikke,
                _KOER + ("switch.wattlas_netladning", SKYGGE, PLAN_B, SOC, "sensor.emhass_ui_periode_soc", BATT)
                + tuple(f"switch.emhass_netladning_p{i}" for i in range(1, 7)), **_B, til_s=180, fra_s=60, minut=True),
    Beskrivelse("emhass_ui_energi_uden_soc_aendring", "EMHASS energi uden SOC ændring", None, energi_uden_soc, (BATT, SOC, BESKED), enhed="kWh",
                minut=True, hvert="/30", husk=True),
    Beskrivelse("emhass_ui_soc_afvigelse", "EMHASS batteri SOC afvigelse", None, soc_afvigelse, (STYRING, "sensor.emhass_ui_energi_uden_soc_aendring"),
                **_B, til_s=300),
)
