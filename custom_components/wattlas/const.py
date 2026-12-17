"""Konstanter for Wattlas-integrationen."""
from __future__ import annotations

import hashlib
import re


from .hjaelpere import HJAELPERE

DOMAIN = "wattlas"
GENSTART = "wattlas_genstart_mangler"  # hass.data: nye filer ligger på disken, men HA kører stadig de gamle (væk ved genstart)
FLYT_VED_STOP = "wattlas_flyt_ved_stop"  # hass.data: en ældre versions pakker kører og flyttes først ved nedlukningen (kerne.py)
EMHASS_SLUG = "5b918bf2_emhass"
# 1.1.2: reparationen "styringen slået fra efter en nedgradering" (kerne.py opretter, kontrol.py fjerner, når brugeren slår styringen til)
STYRING_FRA = "styring_fra_nedgradering"
FEJL_GRUND = "laderen melder fejl"  # sensor.wattlas_lader, når laderen selv melder en fejl (lader, bestilling, afvigelser)
HALVE_TIMER = "wattlas_halve_timer"  # kun til den lette hjerne: de tilladte halve timer pr. last. EMHASS kender den ikke og får den ikke

# Knapper til det, der mangler (my.home-assistant.io åbner den rigtige side i brugerens egen HA)
LINK = {
    "emhass": "https://my.home-assistant.io/redirect/supervisor_addon/?addon=5b918bf2_emhass&repository_url=https%3A%2F%2Fgithub.com%2Fdavidusb-geek%2Femhass-add-on",
    "workday": "https://my.home-assistant.io/redirect/config_flow_start/?domain=workday",
}

# Hvilke indstillinger der vises i hvilket trin (samme navne som input_number.wattlas_…)
TRIN = {
    "batteri": ["batteri_kwh", "maks_ladeeffekt_w", "maks_afladeeffekt_w", "maks_ladestroem_a", "maks_afladestroem_a",
                "maks_netladestroem_a", "maks_netladeeffekt_w"],
    "elnet": ["sikring_a", "fase_graense_a", "import_graense_w", "maks_netimport_w", "maks_eksport_w"],
    "priser": ["nettarif_lav", "nettarif_hoej", "nettarif_spids", "elafgift", "tillaeg", "salg_nettarif", "salg_gebyr",
               "solcelle_slid", "slid", "kulde_w_pr_grad"],
}
# 1.1.11: valgt i opsætningen i stedet for en solprognose ("Jeg har ingen solceller"). Et tomt felt eller en død sensor spærrer stadig (kontrol.py)
INGEN_SOL = "ingen"
# opsætningens tekstfelter → input_text.wattlas_<navn>
TEKST = {"solprognose": "solprognose_entitet", "vejr": "vejr_entitet", "udetemperatur": "udetemperatur_entitet", "pris": "pris_entitet", "solcast": "solcast_entiteter", "workday": "workday_entitet",
         "batteritemperatur": "batteri_temperatur_entitet"}  # 1.1.7: valgfri føler ved batteriet (kun overvågning)
# til og med 0.4.1 lå EMHASS' adresse og nøgle i hjælpere: nøglen kunne læses, og adressen (hvor nøglen sendes hen) rettes, af alle
GAMLE = {"emhass_adresse": "input_text.wattlas_emhass_adresse", "emhass_noegle": "input_text.wattlas_emhass_noegle"}


def aftryk(vaerdi: str) -> str:
    """Fingeraftryk af en gammel hjælpers værdi (aldrig værdien selv i opsætningen – den kan være en nøgle)."""
    return hashlib.sha256(vaerdi.encode()).hexdigest()


AI_ENTITET = "text.wattlas_ai_entitet"  # 1.1.11: den valgte ai_task.… (tom = fra)
BESKED_SENDT = f"{DOMAIN}_besked_sendt"  # 1.1.11: signal (tag, titel, tekst) – historikken lytter, afsenderen kender den ikke (haendelser.py)
HAENDELSER_LAGER, OVERVAAGNING_LAGER, AI_LAGER = f"{DOMAIN}_haendelser", f"{DOMAIN}_overvaagning", f"{DOMAIN}_ai"
INFO, OBS, ADV, DRIFTSFEJL = ALVOR = ("information", "observation", "advarsel", "fejl")  # 1.1.11: en hændelses alvor, stigende
GYLDIG = {"emhass_adresse": re.compile(r"https?://.+"), "emhass_noegle": re.compile(r"(?!unavailable$).{8,}")}
STANDARD = {"slid": 0.25, "maks_soc": 100, "varmtvand_ekstra": 10}  # slid: forudfyldt i opsætningen: uden en slidpris regner planen batteriet som gratis at bruge
NAVN_RE = r"[A-Za-z0-9 ._æøåÆØÅ-]*"  # navnet skrives ind i dashboardets YAML

# startspærrens påkrævede tal (kontrol.konfigureret – før skabelonen i wattlas_indstillinger.yaml): skal være over 0, før Wattlas må styre
PAAKRAEVET = ["batteri_kwh", "maks_ladeeffekt_w", "maks_afladeeffekt_w", "maks_ladestroem_a", "maks_afladestroem_a", "maks_netladestroem_a",
              "maks_netladeeffekt_w", "fase_graense_a", "import_graense_w", "maks_netimport_w", "maks_eksport_w", "nettarif_lav", "nettarif_hoej",
              "nettarif_spids", "elafgift"]


def _laes_indstillinger() -> dict:
    """Tallenes grænser (opsætningen bruger dem): integrationens egne entiteter (omskrivningen fase 1)."""
    return {h.noegle.removeprefix("wattlas_"): {"min": h.min, "max": h.max, "step": h.step, **({"unit_of_measurement": h.enhed} if h.enhed else {})}
            for h in HJAELPERE if h.domaene == "number" and h.noegle.startswith("wattlas_")}


TAL = _laes_indstillinger()
assert set(PAAKRAEVET) <= {k for v in TRIN.values() for k in v}, "et påkrævet tal mangler i opsætningen"
