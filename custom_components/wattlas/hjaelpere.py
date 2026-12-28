"""Wattlas' indstillinger som integrationens egne entiteter (omskrivningen, fase 1: før var de input_*-hjælpere i brugerens YAML).

Kun data og navne – ingen Home Assistant-import, så byggeskriptet kan læse listen og tjekke den mod YAML'en, den erstatter.
Fase 8: også Wattlas' egne driftsflag (har overtaget, plan gyldig, kørte timer …) – DRIFT nedenfor; ingen af dem står længere i YAML.
"""
from __future__ import annotations

from dataclasses import dataclass

# integrationens domæne → det gamle hjælper-domæne (værdien flyttes derfra én gang)
GAMMEL = {"number": "input_number", "switch": "input_boolean", "text": "input_text", "time": "input_datetime", "select": "input_select",
          "datetime": "input_datetime", "date": "input_datetime"}


@dataclass(frozen=True)
class Hjaelper:
    domaene: str
    noegle: str
    navn: str
    ikon: str | None = None
    min: float = 0        # number: mindste værdi · text: mindste længde
    max: float = 100      # number: største værdi · text: største længde
    step: float = 1
    mode: str = "slider"  # number: slider/box (som input_number)
    enhed: str | None = None
    initial: bool | float | None = None  # switch/number: altid denne værdi ved start (som `initial:` på input_boolean/input_number) – gemmes ikke
    valg: tuple[str, ...] = ()   # select: valgmulighederne (den første er standard)
    ny: bool = False             # findes kun i integrationen (ingen gammel YAML-hjælper at flytte værdien fra)
    standard: float | None = None  # number/switch/time: værdien, når intet er gemt (ellers mindsteværdien/fra/00:00, som input_*). switch: 1 = til · time: timen

    @property
    def entity_id(self) -> str:
        return f"{self.domaene}.{self.noegle}"

    @property
    def gammel(self) -> str:
        return f"{GAMMEL[self.domaene]}.{self.noegle}"


def _forbruger(n: int) -> tuple[Hjaelper, ...]:
    f, t = f"wattlas_forbruger{n}_", "Wattlas · fleksibel forbruger" + ("" if n == 1 else f" {n}")
    return (
        Hjaelper("number", f + "effekt", t + " effekt", "mdi:flash", 0, 22000, 100, "box", "W"),
        Hjaelper("number", f + "timer", t + " timer pr. døgn", "mdi:timer-outline", 0, 24, 0.5, enhed="h"),
        Hjaelper("number", f + "faser", t + " antal faser", "mdi:sine-wave", 1, 3, 2),
        Hjaelper("switch", f + "aktiv", t + " styres", "mdi:power-socket-eu"),
        Hjaelper("time", f + "faerdig", t + " færdig kl."),
        Hjaelper("text", f + "navn", t + " navn", max=40),
        Hjaelper("text", f + "entitet", t + " kontakt (entity_id)", max=80),
    )


def _s(noegle, navn, ikon=None, initial=None):
    return Hjaelper("switch", noegle, navn, ikon, initial=initial)


def _n(noegle, navn, mn, mx, step, enhed=None, ikon=None, mode="box", standard=None):
    return Hjaelper("number", noegle, navn, ikon, mn, mx, step, mode, enhed, standard=standard)


def _t(noegle, navn, ikon=None, mx=255):
    return Hjaelper("text", noegle, navn, ikon, max=mx)


# visning, beskeder, ferie/storm, varmt vand, elbil og lader, kilder (læses ikke af startspærrens tal)
ANDRE: tuple[Hjaelper, ...] = (
    _s("emhass_fuld_opladning", "EMHASS fuld opladning hver 7. dag", "mdi:battery-charging-100"),
    _s("emhass_ui_push", "EMHASS telefonbeskeder", "mdi:cellphone-message", initial=True),
    _s("emhass_ui_recovery", "EMHASS besked når fejl er væk", initial=True),
    _s("wattlas_avanceret", "Wattlas · avanceret visning", "mdi:tune-vertical"),
    _s("wattlas_elbil_hold", "Wattlas · hold batteriet, mens elbilen lader", "mdi:car-electric"),
    _s("wattlas_ferie", "Wattlas · ferie", "mdi:palm-tree"),
    _s("wattlas_ingen_hjemme", "Wattlas · standby, når alle har været væk et døgn", "mdi:home-export-outline"),
    _s("wattlas_lader_tur", "Wattlas · elbil 100 % til næste tur", "mdi:road-variant"),
    _s("wattlas_storm", "Wattlas · stormvarsel", "mdi:weather-windy"),
    _s("wattlas_varmtvand", "Wattlas · varmt vand på billig strøm", "mdi:water-boiler"),
    # 1.1.11: til fra start (`standard`, ikke `initial`: slået fra skal den blive fra)
    Hjaelper("switch", "wattlas_ugeforslag", "Wattlas · forslag i ugerapporten", "mdi:lightbulb-on-outline", ny=True, standard=1),
    Hjaelper("number", "wattlas_historik_maaneder", "Wattlas · gem overståede hændelser i", "mdi:history", 12, 60, 1, "box", "mdr.", ny=True, standard=12),
    _n("solcelle_investering", "Solceller · samlet investering", 0, 1000000, 1, "kr.", "mdi:cash-multiple"),
    _n("wattlas_kulde_w_pr_grad", "Wattlas · ekstra husforbrug pr. grad koldere (valgfri)", 0, 500, 5, "W"),
    _n("wattlas_lader_kwh", "Wattlas · elbil-lader energi pr. opladning", 1, 150, 1, "kWh", "mdi:battery-charging-medium"),
    _n("wattlas_lader_maal", "Wattlas · elbil lad til", 50, 100, 5, "%", "mdi:battery-charging-high"),
    _n("wattlas_lader_maks_a", "Wattlas · elbil-lader højeste strøm", 6, 32, 1, "A", "mdi:current-ac"),
    _n("wattlas_lader_sol_maal", "Wattlas · elbil sol op til", 50, 100, 5, "%", "mdi:solar-power"),
    _n("wattlas_lader_tilskud_w", "Wattlas · elbil solladning tilskud", 0, 22000, 100, "W", "mdi:transmission-tower-import"),
    _n("wattlas_sol_forsigtig", "Wattlas · forsigtig solprognose", 0, 100, 10, "%", "mdi:weather-partly-cloudy", "slider"),
    _n("wattlas_varmtvand_ekstra", "Wattlas · varmt vand ekstra grader", 0, 10, 1, "°C", "mdi:thermometer-plus", "slider"),
    _t("wattlas_elbil_entitet", "Wattlas · elbil-laderens effekt (entity_id)"),
    _t("wattlas_varmtvand_entitet", "Wattlas · varmtvandsbeholder", "mdi:water-boiler"),
    _t("wattlas_varmtvand_boost", "Wattlas · varmt vand boost-valg", "mdi:water-boiler-alert"),
    _t("wattlas_pris_entitet", "Wattlas · spotpris-kilde"),
    _t("wattlas_solcast_entiteter", "Wattlas · Solcast-sensorer"),
    _t("wattlas_solprognose_entitet", "Wattlas · solprognose-sensor (med attribut forecast)"),
    _t("wattlas_udetemperatur_entitet", "Wattlas · udetemperatur-sensor (valgfri – ellers vejr-entitetens temperatur)"),
    # 1.1.7: temperaturen ved batteriet (fx en føler i rummet, hvor batteriet står) – kun til overvågning, styrer intet. Tom = fra
    Hjaelper("text", "wattlas_batteri_temperatur_entitet", "Wattlas · temperatur ved batteriet (valgfri – kun overvågning)", "mdi:thermometer",
             max=255, ny=True),
    # 1.1.11: den AI, brugeren selv har valgt (ai_task.…). Den læser kun tal og styrer intet (ai_overvaagning.py). Tom = fra
    Hjaelper("text", "wattlas_ai_entitet", "Wattlas · AI til Anlægstjek (valgfri – styrer intet)", "mdi:robot-outline", max=255, ny=True),
    _t("wattlas_vejr_entitet", "Wattlas · vejr-entitet (weather.…)"),
    *(Hjaelper("text", f"wattlas_elmaaler_l{i}", f"Wattlas · elmåler fase {i} (valgfri – strøm i A eller effekt i W)", "mdi:meter-electric",
               max=255, ny=True) for i in (1, 2, 3)),
    # 1.1.2 (eksperimentel): elmåleren som netmåling – fx en AMS-læser (Pow-K) på Kamstrup eller Aidon. Tom = fra (inverterens egen måling)
    Hjaelper("text", "wattlas_elmaaler_import", "Wattlas · elmåler køb fra nettet (valgfri – effekt i W)", "mdi:transmission-tower-import",
             max=255, ny=True),
    Hjaelper("text", "wattlas_elmaaler_eksport", "Wattlas · elmåler salg til nettet (valgfri – effekt i W)", "mdi:transmission-tower-export",
             max=255, ny=True),
    # varmtvandets hukommelse (fase 8: sættes kun af varmtvand.py; værdien overtages fra de gamle input_*-hjælpere, som ingen bygget YAML har)
    Hjaelper("number", "wattlas_varmtvand_brugerens", "Wattlas · varmt vand brugerens mål", None, 0, 100, 0.5, "box", "°C", ny=True),
    Hjaelper("number", "wattlas_varmtvand_sat", "Wattlas · varmt vand hævet til", None, 0, 100, 0.5, "box", "°C", ny=True),
    Hjaelper("text", "wattlas_varmtvand_foer", "Wattlas · varmt vand før boost", max=255, ny=True),
    Hjaelper("datetime", "wattlas_varmtvand_boost_slut", "Wattlas · varmt vand sidste boost", ny=True),
    # varmtvandets valg (fase 8): hvordan det styres, og hvornår en opvarmning startes. Standardværdierne = reglen fra før valgene
    Hjaelper("select", "wattlas_varmtvand_styring", "Wattlas · varmt vand styres ved", "mdi:water-boiler-auto",
             valg=("automatisk", "maal", "liste", "kontakt", "knap"), ny=True),
    Hjaelper("select", "wattlas_varmtvand_billigst", "Wattlas · varmt vand i de billigste timer", "mdi:cash-clock",
             valg=("tredjedel", "fjerdedel", "halvdel", "fra"), ny=True),
    Hjaelper("number", "wattlas_varmtvand_pris_under", "Wattlas · varmt vand under en købspris (0 = fra)", "mdi:cash-check", 0, 10, 0.01, "box",
             "kr./kWh", ny=True),
    Hjaelper("number", "wattlas_varmtvand_sol_w", "Wattlas · varmt vand ved soloverskud (0 = fra)", "mdi:solar-power", 0, 30000, 100, "box", "W",
             ny=True, standard=1500),
    # 1.1.0: soloverskuddet kun med fuldt batteri og først efter N min uafbrudt (standard = som før)
    Hjaelper("switch", "wattlas_varmtvand_sol_fuldt", "Wattlas · varmt vand ved soloverskud kun med fuldt batteri", "mdi:battery-check", ny=True),
    Hjaelper("number", "wattlas_varmtvand_sol_min", "Wattlas · varmt vand: soloverskud i mindst (0 = straks)", "mdi:timer-sand", 0, 120, 5, "box", "min",
             ny=True),
    Hjaelper("time", "wattlas_varmtvand_fra", "Wattlas · varmt vand i tidsrummet fra (= til: fra)", "mdi:clock-start", ny=True),
    Hjaelper("time", "wattlas_varmtvand_til", "Wattlas · varmt vand i tidsrummet til", "mdi:clock-end", ny=True),
    _t("wattlas_workday_entitet", "Wattlas · Workday-sensor"),
    _t("wattlas_besked_handling", "Wattlas · send også beskeder til (notify.mobile_app_… eller script.…)"),
    Hjaelper("time", "wattlas_lader_klar", "Wattlas · elbil-lader klar kl.", "mdi:clock-end"),
    # 1.1.14: afgangstiden kan slås fra (så lader bilen, når det er billigst – bestilling.billigste), og lørdag og søndag kan have deres egen
    Hjaelper("switch", "wattlas_lader_afgang", "Wattlas · elbil-lader klar til en bestemt tid", "mdi:clock-check-outline", ny=True, standard=1),
    Hjaelper("switch", "wattlas_lader_weekend", "Wattlas · elbil-lader egen tid i weekenden", "mdi:calendar-weekend", ny=True),
    # (21/12) OCPP: en tavs lader genindlæses selv (højst hver time, 3 gange i døgnet) – til fra start, så bilen lades
    Hjaelper("switch", "wattlas_lader_genindlaes", "Wattlas · elbil-lader genindlæs OCPP, når den er tavs", "mdi:restart", ny=True, standard=1),
    Hjaelper("switch", "wattlas_lader_faseskift", "Wattlas · elbil-lader én fase i solen (Easee, eksperimentel)", "mdi:sine-wave", ny=True),
    Hjaelper("time", "wattlas_lader_klar_weekend", "Wattlas · elbil-lader klar kl. i weekenden", "mdi:clock-end", ny=True, standard=9),
    # 1.1.0: salg fra batteriet i styringen (eksperimentel, Deye via Solarman; 1.1.1 også ESPHome og SunMate – batterisalg.py); standard fra
    Hjaelper("switch", "wattlas_batterisalg", "Wattlas · må sælge fra batteriet (eksperimentel)", "mdi:battery-arrow-down-outline", ny=True),
    # 1.1.17: solen sælges, mens prisen er høj, og fylder batteriet senere samme dag (tidligtsalg.py – Growatt, SolaX, Solis, Deye via Solarman); standard fra
    Hjaelper("switch", "wattlas_tidligt_solsalg", "Wattlas · sælg solen først, når prisen er høj (eksperimentel)", "mdi:solar-power-variant", ny=True),
    Hjaelper("select", "wattlas_lader_tilstand", "Wattlas · elbil-lader", "mdi:ev-station", valg=("fra", "stop", "lad_nu", "klar", "sol")),
    # 1.1.2 (valgt 6/12): bilen og salget fra batteriet. "bil" (standard): lader bilen over 1 kW, holder salget pause · "vagt": salget
    # fortsætter, og laderens vagt "uden for målingen" venter imens (husets måling viser ca. 50 W under et salg) – batterisalg.py, lader.py
    Hjaelper("select", "wattlas_lader_ved_salg", "Wattlas · elbil-lader ved salg fra batteriet", "mdi:car-electric", valg=("bil", "vagt"), ny=True),
    # 1.1.12: plug-in-hybrid – "Auto" lader kun, når strømmen er billigere end benzin (lader_logik.benzin_graense). Mindst 5: en pris, der
    # aldrig er sat, giver en lav grænse (lader mindre), aldrig en høj
    Hjaelper("number", "wattlas_lader_benzinpris", "Wattlas · benzinpris (plug-in-hybrid)", "mdi:gas-station", 5, 40, 0.01, "box", "kr./l", ny=True),
    # 1.1.5: skånsom ladning – planen lader højst med denne effekt, når det næsten ikke koster noget (bestilling.skaansom); 0 = fra (som før)
    Hjaelper("number", "wattlas_skaansom_ladeeffekt_w", "Wattlas · skånsom ladning (0 = fra)", "mdi:battery-heart-variant", 0, 50000, 500, "box", "W",
             ny=True),
)

_KR = ("kr./kWh", None, "box")
# batteri, net, grænser og tariffer (startspærren og reguleringen læser dem – de lever til efter tilbageleveringen, se indstilling.py)
GRAENSER: tuple[Hjaelper, ...] = (
    _n("wattlas_batteri_kwh", "Wattlas · batteriets kapacitet", 0, 500, 0.01, "kWh", "mdi:battery"),
    _n("wattlas_maks_ladeeffekt_w", "Wattlas · maks. ladeeffekt (batteri)", 0, 50000, 100, "W"),
    _n("wattlas_maks_afladeeffekt_w", "Wattlas · maks. afladeeffekt (batteri)", 0, 50000, 100, "W"),
    _n("wattlas_maks_ladestroem_a", "Wattlas · maks. ladestrøm (batteri, DC)", 0, 1000, 1, "A"),
    _n("wattlas_maks_afladestroem_a", "Wattlas · maks. afladestrøm (batteri, DC)", 0, 1000, 1, "A"),
    _n("wattlas_maks_netladestroem_a", "Wattlas · maks. netladestrøm (DC)", 0, 1000, 1, "A"),
    _n("wattlas_maks_netladeeffekt_w", "Wattlas · effekt ved tvungen netladning", 0, 50000, 100, "W"),
    _n("wattlas_fase_graense_a", "Wattlas · maks. strøm pr. fase (under hovedsikringen)", 0, 100, 1, "A"),
    _n("wattlas_sikring_a", "Wattlas · hovedsikring pr. fase (0 = ikke sat)", 0, 100, 1, "A", "mdi:fuse"),
    _n("wattlas_import_graense_w", "Wattlas · maks. samlet import fra nettet (netladning)", 0, 100000, 100, "W"),
    _n("wattlas_maks_netimport_w", "Wattlas · plan-grænse import fra nettet", 0, 100000, 100, "W"),
    _n("wattlas_maks_eksport_w", "Wattlas · plan-grænse eksport til nettet", 0, 100000, 100, "W"),
    _n("wattlas_maks_soc", "Wattlas · højeste batteriniveau i planen (0 = 100 %)", 0, 100, 5, "%", "mdi:battery-high", "slider"),
    # ny installation: 15 % som i 0.8.0 og vejledningen (mindsteværdien 5 er et valg efter databladet) – gemte tal røres ikke (fund 23/24/27)
    _n("wattlas_reserve", "Wattlas · reserve (laveste batteriniveau)", 5, 80, 5, "%", "mdi:battery-lock", "slider", standard=15),
    _n("wattlas_slut_soc", "Wattlas · batteriniveau ved planens slutning", 5, 100, 5, "%", "mdi:battery-clock", "slider", standard=15),
    _n("wattlas_slid", "Wattlas · batterislid pr. afladet kWh", 0, 1, 0.01, "kr.", "mdi:battery-sync", "slider"),
    _n("wattlas_solcelle_slid", "Wattlas · solcellernes slid pr. kWh", 0, 5, 0.01, "kr./kWh"),
    _n("wattlas_nettarif_lav", "Wattlas · nettarif lav (kl. 0–6)", 0, 10, 1e-06, *_KR),
    _n("wattlas_nettarif_hoej", "Wattlas · nettarif høj (kl. 6–17 og 21–24)", 0, 10, 1e-06, *_KR),
    _n("wattlas_nettarif_spids", "Wattlas · nettarif spids (kl. 17–21)", 0, 10, 1e-06, *_KR),
    _n("wattlas_elafgift", "Wattlas · elafgift + Energinet-tariffer", 0, 10, 1e-06, *_KR),
    _n("wattlas_tillaeg", "Wattlas · elselskabets tillæg (inkl. moms)", 0, 10, 1e-06, *_KR),
    _n("wattlas_salg_nettarif", "Wattlas · indfødningstarif ved salg", 0, 10, 1e-06, *_KR),
    _n("wattlas_salg_gebyr", "Wattlas · elselskabets gebyr ved salg", 0, 10, 1e-06, *_KR),
)

# hovedafbryderen, skygge, ferie og anlæggets startdato
STYRING: tuple[Hjaelper, ...] = (
    _s("emhass_styring_aktiv", "EMHASS styring aktiv", "mdi:solar-power"),
    _s("wattlas_skygge", "Wattlas skygge (vis kun, styr ikke)", "mdi:ghost-outline"),
    Hjaelper("datetime", "wattlas_ferie_fra", "Wattlas · ferie fra"),
    Hjaelper("datetime", "wattlas_ferie_til", "Wattlas · hjem igen"),
    Hjaelper("date", "solcelle_start_dato", "Solceller · anlægget startede"),
)



def _fb(n: int) -> tuple[Hjaelper, ...]:
    t = "Wattlas · fleksibel forbruger" + ("" if n == 1 else f" {n}")
    return (Hjaelper("number", f"wattlas_forbruger{n}_reserve", f"{t} venter på plads", None, 0, 100000, 1, "box", "W", initial=0.0),
            Hjaelper("number", f"wattlas_forbruger{n}_koert", f"{t} kørt i perioden", "mdi:timer-check-outline", 0, 24, 0.01, "box", "h"))


# Wattlas' driftsflag og egne tal (fase 8 – før input_* i pakkerne): sættes af integrationen selv, ikke af brugeren. Samme navne i integrationens
# domæner; værdien flyttes én gang. "initial" som før: opstart klar, opstartsfejl og plan gyldig er altid "off" efter en genstart, "har overtaget"
# huskes (oprydningen giver inverteren tilbage efter en genstart).
DRIFT: tuple[Hjaelper, ...] = (
    _s("emhass_opstart_klar", "EMHASS opstart klar", initial=False),
    _s("emhass_opstartsfejl", "EMHASS opstartsfejl", initial=False),
    _s("emhass_plan_gyldig", "EMHASS plan gyldig", initial=False),
    _s("emhass_har_overtaget", "EMHASS har overtaget"),
    Hjaelper("datetime", "emhass_plan_tid", "EMHASS seneste godkendte plan"),
    Hjaelper("number", "emhass_plan_batteri_w", "EMHASS plan batterieffekt", None, -50000, 50000, 0.01, enhed="W"),
    Hjaelper("number", "emhass_plan_soc", "EMHASS plan SOC", None, 0, 100, 0.01, enhed="%"),
    Hjaelper("number", "emhass_plan_net_w", "EMHASS plan neteffekt", None, -50000, 50000, 0.01, enhed="W"),
    Hjaelper("date", "emhass_sidst_fuld", "EMHASS batteri sidst fuldt i 1 time", "mdi:battery-check"),
    _t("emhass_ui_seneste_besked", "EMHASS seneste besked"),
    _n("solcelle_sparet_bogfoert", "Solceller · sparet i alt (bogført)", -1000000, 1000000, 0.01, "kr.", "mdi:piggy-bank", standard=0),  # (ikke −1.000.000 kr. – fund 25)
    Hjaelper("date", "solcelle_sparet_bogfoert_dato", "Solceller · bogført til og med"),
    Hjaelper("datetime", "wattlas_alle_vaek_siden", "Wattlas · alle væk siden"),
    *_fb(1), *_fb(2), *_fb(3),
    _n("wattlas_lader_ladet", "Wattlas · elbil-lader ladet", 0, 500, 0.01, "kWh", "mdi:counter"),
    # 1.1.13: en bil, der kun bruger én af laderens tre faser – målt ved ladningen (lader._maal_bil). Kun til ladetiden og planen. 0 = som laderen
    Hjaelper("number", "wattlas_lader_bil_w_pr_a", "Wattlas · elbil-lader, forventet ladeeffekt pr. ampere", None, 0, 1000, 1, "box", "W", ny=True, standard=0),
    Hjaelper("number", "wattlas_lader_reserve", "Wattlas · elbil-lader venter på plads", None, 0, 100000, 1, "box", "W", initial=0.0),
    Hjaelper("select", "wattlas_tilsidesaettelse", "Wattlas · tilsidesættelse", "mdi:hand-back-right", valg=("ingen", "lad", "ingen_netladning", "gem", "brug", "saelg")),
    _n("wattlas_tilsidesaet_soc", "Wattlas · lad til", 20, 100, 5, "%", "mdi:battery-arrow-up", "slider"),
    _t("wattlas_hvadhvis_status", "Wattlas · hvad-hvis status", mx=60),
    Hjaelper("datetime", "wattlas_tilsidesaet_til", "Wattlas · tilsidesættelse udløber"),
    Hjaelper("datetime", "wattlas_solsalg_stop_til", "Wattlas · solsalg stoppet til"),
    _t("wattlas_systemtest", "Wattlas · systemtest", "mdi:clipboard-check-outline"),
    _t("wattlas_tarif_hentet", "Wattlas · nettariffer hentet", mx=40),
    # 1.1.0 batterisalg.py: Wattlas kan have sat salgsvalget (Export First) (slukkes først, når ud er bekræftet på målt effekt) og din egen arbejdstilstand
    Hjaelper("switch", "wattlas_batterisalg_aktiv", "Wattlas · sælger fra batteriet", "mdi:battery-arrow-down", ny=True),
    Hjaelper("switch", "wattlas_tidligt_solsalg_aktiv", "Wattlas · sælger solen, batteriet venter", "mdi:solar-power-variant", ny=True),
    Hjaelper("text", "wattlas_batterisalg_brugerens", "Wattlas · din egen arbejdstilstand (husket)", max=40, ny=True),
    Hjaelper("text", "wattlas_ladestroem_brugerens", "Wattlas · din egen ladestrøm (husket)", max=20, ny=True),  # 1.1.17 ladestroem.py
    # 1.1.9 (Deye-familien og SunMate): dine egne værdier i inverteren, husket ved overtagelsen og sat tilbage ved tilbageleveringen (noedstop_plan.ORDEN)
    Hjaelper("text", "wattlas_inverter_brugerens", "Wattlas · dine egne indstillinger i inverteren (husket)", max=255, ny=True),
)
DRIFT_GAMMEL = {h.entity_id: h.gammel for h in DRIFT}  # (nyt → gammelt: Laeser.st læser det gamle, mens de gamle pakker kører – se indstilling.eid)

HJAELPERE: tuple[Hjaelper, ...] = _forbruger(1) + _forbruger(2) + _forbruger(3) + ANDRE + GRAENSER + STYRING + DRIFT

def _kanal(k: str, navn: str, kontakter: tuple, tal: tuple, andre: tuple = (), stroem_max: float = 1000, pnavn: str = "") -> tuple[Hjaelper, ...]:
    """En styrekanals hukommelse (fase 7: før input_*-hjælpere i kanalens YAML): netladning, de seks programmer og kanalens egne flag.
    Navnene er de gamle med integrationens domæne (input_boolean.wattlas_growatt_p1 → switch.wattlas_growatt_p1); værdien flyttes én gang."""
    f, t, pt = f"wattlas_{k}_", f"Wattlas {navn}", f"Wattlas {pnavn or navn}"  # (pnavn: programmernes navne, hvis kanalen stavede dem anderledes)
    return (*(Hjaelper("switch", f + n, f"{t} {tekst}") for n, tekst in (("netladning", "netladning (husket)"), *kontakter) if n),
            Hjaelper("number", f + "netladestroem", f"{t} netladestrøm (husket)", None, 0, stroem_max, 1, "box", "A"),
            *(Hjaelper("number", f + n, f"{t} {tekst}", None, mn, mx, st, "box", enh) for n, tekst, mn, mx, st, enh in tal),
            *andre,
            *(Hjaelper("switch", f"{f}p{i}", f"{pt} netladning program {i} (husket)") for i in range(1, 7)),
            *(h for i in range(1, 7) for h in (Hjaelper("number", f"{f}p{i}_soc", f"{pt} program {i} SOC (husket)", None, 0, 100, 1, "box", "%"),
                                               Hjaelper("number", f"{f}p{i}_power", f"{pt} program {i} effekt (husket)", None, 0, 50000, 10, "box", "W"))))


def _salg(k: str, navn: str) -> Hjaelper:
    """1.1.3 (1.1.5 også SolaX, Sofar, Solis, Huawei/EMMA): salg fra batteriet på en kanal uden arbejdstilstand – Wattlas' eget valg (mellemled.WORK_MODE): batterisalget skriver det, kanalens
    styring oversætter "Sælg" til inverteren."""
    return Hjaelper("select", f"wattlas_{k}_salg", f"Wattlas {navn} salg fra batteriet (styres af Wattlas)", "mdi:battery-arrow-down",
                    valg=("Normal", "Sælg"), ny=True)


_FJERN = (("fjern_styret", "har slået fjernstyring til"), ("salg_stoppet", "har stoppet solsalget"))
# kanalens mappe → dens hukommelse (oprettes kun for den installerede kanal)
KANAL_HJAELPERE: dict[str, tuple[Hjaelper, ...]] = {
    "growatt": _kanal("growatt", "Growatt", (("vpp_styret", "har slået fjernstyring til"), ("salg_stoppet", "har stoppet solsalget")),
                      (("egen_eksportgraense", "– din egen eksportgrænse (husket)", -100, 100, 0.1, "%"),),
                      (_salg("growatt", "Growatt"),  # 1.1.9: Wattlas slog din VPP Allow AC charging til (den var Disabled – inverteren husker
                       # den): sat tilbage til Disabled, når Wattlas slipper
                       Hjaelper("switch", "wattlas_growatt_ac_sat", "Wattlas Growatt har slået VPP Allow AC charging til", ny=True),
                       Hjaelper("text", "wattlas_growatt_eget_loft", "Wattlas Growatt – dit eget loft for ladning fra nettet, kW (husket)", max=10, ny=True))),
    # 1.1.3 Growatt SPH (enfaset, GEN3): tidsvinduerne Battery/Grid First 1 – dine egne fem værdier huskes, skrivningerne tælles (flash)
    "growatt_sph": _kanal("sph", "SPH", (("styret", "har overtaget indstillingerne"), ("salg_stoppet", "har stoppet solsalget")),
                          (("egen_eksportgraense", "– din egen eksportgrænse (husket)", -100, 100, 0.1, "%"),
                           *((f"egen_{k}", f"– din egen {n} (husket)", 0, 100, 1, "%") for k, n in (
                               ("bf_rate", "Battery First Charge Rate"), ("bf_soc", "Battery First Maximum SOC"),
                               ("gf_rate", "Grid First Discharge Rate"), ("gf_soc", "Grid First Battery Minimum SOC"))),
                           ("egen_ac", "– din egen Battery First Charge From Grid (1 = Enabled, husket)", 0, 1, 1, None),
                           ("skrivninger", "skrivninger i dag", 0, 100000, 1, None)),
                          (Hjaelper("date", "wattlas_sph_skrivninger_dato", "Wattlas SPH skrivninger nulstillet"), _salg("sph", "SPH")),
                          stroem_max=200),
    "solax": _kanal("solax", "SolaX", _FJERN, (("egen_eksportgraense", "– din egen eksportgrænse (husket)", 0, 60000, 10, "W"),),
                    (_salg("solax", "SolaX"),), pnavn="Solax"),
    "solis": _kanal("solis", "Solis", (("fjern_styret", "har slået Remote Dispatch til"), _FJERN[1]), (("egen_eksportgraense", "– din egen eksportgrænse (husket)", 0, 9900, 100, "W"),),
                    (_salg("solis", "Solis"),)),
    **{m: _kanal("huawei", "Huawei", (("salg_stoppet", "har stoppet solsalget"), ("tvangsladning", "har startet tvungen ladning"),
                                    ("afladegraense_sat", "har ændret batteriets afladeeffekt")),
                 (("egen_afladeeffekt", "– din egen afladeeffekt (husket)", 0, 50000, 1, "W"),),
                 (_salg("huawei", "Huawei"),  # 1.1.5: salget er en tvungen afladning
                  Hjaelper("switch", "wattlas_huawei_tvangsafladning", "Wattlas Huawei har startet tvungen afladning", ny=True)))
       for m in ("huawei", "huawei_emma")},
    "growatt_spf": _kanal("spf", "SPF", (("styret", "har overtaget indstillingerne"), ("solsalg", "solsalg (husket – off-grid sælger ikke)")),
                          (("egen_stroem", "– din egen netladestrøm (husket)", 0, 200, 1, "A"), ("skrivninger", "skrivninger i dag", 0, 100000, 1, None),
                           ("sat_stroem", "sidst sendte netladestrøm", 0, 200, 1, "A")),
                          (Hjaelper("text", "wattlas_spf_tilstand_nu", "Wattlas SPF tilstand (lad, gem, fri eller slip)", max=10),
                           Hjaelper("text", "wattlas_spf_oensket", "Wattlas SPF ønskede indstillinger", max=120),
                           Hjaelper("text", "wattlas_spf_egen_output", "Wattlas SPF – din egen output source priority (husket)", max=60),
                           Hjaelper("text", "wattlas_spf_egen_lader", "Wattlas SPF – din egen charger source priority (husket)", max=60),
                           Hjaelper("date", "wattlas_spf_skrivninger_dato", "Wattlas SPF skrivninger nulstillet")),
                          stroem_max=100, pnavn="Spf"),
    "sonnen": tuple(h for h in _kanal("sonnen", "Sonnen", (("solsalg", "solsalg (husket – Sonnen kan ikke styre det)"), ("fjern_styret", "– overtaget af Wattlas")),
                                     (("egen_driftstilstand", "– din egen driftstilstand (husket)", 0, 10, 1, None),), stroem_max=400)
                    if h.noegle != "wattlas_sonnen_netladning"),  # (netladningen er batteriets driftstilstand, ikke husket)
    "sofar": _kanal("sofar", "Sofar", (("fjern_styret", "har sendt egne Passive-tal"), _FJERN[1]), (("egen_eksportgraense", "– din egen eksportgrænse (husket)", 0, 20000, 1, "W"),),
                    (_salg("sofar", "Sofar"),)),
}
_NYT = {h.gammel: h.entity_id for h in HJAELPERE}


def nyt(gammelt: str) -> str:
    """Det gamle hjælpernavn → Wattlas' egen entitet, hvis den er flyttet (ellers uændret)."""
    return _NYT.get(gammelt, gammelt)
