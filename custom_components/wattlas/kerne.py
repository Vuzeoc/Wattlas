"""Wattlas – batteri- og solcellestyring med EMHASS: resten af integrationen (kernen), indlæst af stubben i __init__.py.

Al styring er integrationens egen (omskrivningen fase 1–8: ingen YAML i /config). Kernen sætter entiteterne, styringen og sidepanelerne op,
overfører indstillingerne fra opsætningen og rydder op efter ældre versioners pakker.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import logging
import re
import time as tid  # ikke "time": platformen time.py overskriver det navn i pakken, når HA indlæser den
from datetime import timedelta
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity import entity_sources
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.template import Template
from homeassistant.helpers.typing import ConfigType

from . import ai_overvaagning, anlaegstjek, benzin, diagnose, drift, emhass, forbrugere, fravaer, haendelser, inddata, indstilling, installer, lader, noedstop_plan, okonomi, overvaagning, sensor, statusbeskeder, tariffer, tjenester, vagt, varmtvand
from . import batterisalg, kanal_sensorer, kanalstyring, kontrol, ladestroem, mellemled, mellemled_entitet
from .hjaelpere import nyt
from .strompris import Laeser
from .config_flow import VERSION, laeg_paa_plads, pris_kilde, priser_fejl
from .config_flow import paa_disk as _paa_disk
from .const import aftryk, DOMAIN, FLYT_VED_STOP, GAMLE, GENSTART, GYLDIG, STANDARD, STYRING_FRA, TEKST

_LOGGER = logging.getLogger(__name__)
STYRING = "switch.emhass_styring_aktiv"
# 1.1.2: styringen slået fra efter en nedgradering – gemt reparation + linje i "Seneste beskeder", til brugeren selv slår styringen til (live 6/12:
# efter opdatering og genstart stod styringen bare slukket, uden forklaring)
STYRING_FRA_BESKED = ("Wattlas styrer ikke batteriet", "Wattlas slog styringen fra, fordi en ældre version blev installeret. Slå *Wattlas styrer batteriet* til igen, når du har den nyeste version.")
FULD = "switch.emhass_fuld_opladning"
VARMTVAND = "switch.wattlas_varmtvand"
VENT_S = 60  # så længe ventes der ved fjernelse på, at inverteren er sat til selvforbrug
LOFT_S = 240  # … men længere, så længe selvforbruget stadig skriver (træg inverter) eller kanalens egen tilbagelevering ikke er bekræftet
# platforme, Wattlas' YAML-pakker opretter entiteter med (deres registreringer bliver liggende, når filerne skifter)
HER = Path(__file__).parent
FORSOEGT = f"{DOMAIN}_forsoegt"  # hass.data: den version på disken, der er forsøgt lagt på plads før genstarten
TJEK_S = 15  # så tit ses der efter en nyere version på disken
RO_S = 20    # så længe skal integrationens filer have ligget urørt (Markedspladsen skriver dem én ad gangen)
RO_STOP_S = 5  # … ved nedlukning: Markedspladsen er færdig, når der genstartes. Skrives der stadig (genstart midt i hentningen), springes det over
YAML_PLATFORME = {"template", "integration", "utility_meter", "automation", "script", "input_boolean", "input_number",
                  "input_datetime", "input_text", "input_select", "mqtt"}


def _lever(hass: HomeAssistant, entity_id: str) -> bool:
    return (s := hass.states.get(entity_id)) is not None and not s.attributes.get("restored")


def _ryd_efterladte(hass: HomeAssistant, tekst: str, kendt: str) -> list[str]:
    """Rydder Wattlas-registreringer, som en tidligere styrekanal har efterladt (fx efter skift fra Huawei til Growatt).

    Kanalerne laver de samme entiteter på forskellige platforme (sensor.wattlas_total_koebt er en template-sensor hos
    Huawei og en integration-sensor hos Growatt). Den gamle registrering beholder navnet, og den nye får "_2" – så tæller
    kort og økonomi ikke længere. En registrering fjernes kun, hvis den ikke har en levende entitet, OG enten en levende
    "tvilling" med samme unique_id på en anden platform findes, eller dens unique_id ikke står i de installerede filer
    (så en midlertidig YAML-fejl aldrig fjerner noget). Tvillingen får derefter det oprindelige navn tilbage.
    Kun unique_id'er fra Wattlas' egne filer (`kendt`) røres – brugerens egne "emhass_…"-entiteter aldrig."""
    reg = er.async_get(hass)
    lever = lambda e: _lever(hass, e.entity_id)  # noqa: E731
    wattlas = [e for e in reg.entities.values()
               if e.platform in YAML_PLATFORME and str(e.unique_id).startswith(("wattlas_", "emhass_", "min_spf_", "min_sonnen_"))]
    står_i = lambda t, uid: re.search(rf"\b{re.escape(uid)}\b", t) is not None  # noqa: E731
    ryddet = []
    for e in wattlas:
        s = hass.states.get(e.entity_id)
        if s is None or not s.attributes.get("restored"):  # lever, eller er slået fra (så har den ingen tilstand) – rør den ikke
            continue
        if not står_i(kendt, str(e.unique_id)):  # ikke Wattlas' egen
            continue
        tvilling = next((t for t in wattlas if t.unique_id == e.unique_id and t.platform != e.platform and lever(t)), None)
        if tvilling is None and (not tekst or står_i(tekst, str(e.unique_id))):
            continue
        reg.async_remove(e.entity_id)
        ryddet.append(e.entity_id)
        if tvilling is not None and tvilling.entity_id == f"{e.entity_id}_2":
            reg.async_update_entity(tvilling.entity_id, new_entity_id=e.entity_id)
    return ryddet


def _ro() -> float:
    """Sekunder siden en af integrationens filer sidst blev ændret."""
    try:
        return tid.time() - max(max(s.st_mtime, s.st_ctime) for f in HER.rglob("*") if f.is_file() and "__pycache__" not in f.parts and (s := f.stat()))
    except OSError:  # en fil forsvandt undervejs: der skrives stadig
        return 0.0


def _ny_installer():
    """Den nye versions installer, læst fra disken (den i hukommelsen hører til den kørende version). Kun standardbiblioteket."""
    spec = importlib.util.spec_from_file_location("wattlas_installer_paa_disk", HER / "installer.py")
    ny = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ny)
    return ny


async def _forbered_opdatering(hass: HomeAssistant, entry: ConfigEntry, ro_s: float = RO_S) -> None:
    """Én genstart i stedet for to: er der hentet en nyere version (koden på disken er nyere end den, der kører), lægges dens
    filer på plads nu med dens egen installer og tjekkes. Efter genstarten passer kode og filer sammen, og der skal ikke
    genstartes igen. Køres hvert TJEK_S og igen, når Home Assistant lukker ned (genstartes der, før tjekket har nået det).
    Lykkes det ikke, sker opdateringen efter genstarten som før (to genstarter)."""
    version = await hass.async_add_executor_job(_paa_disk)
    if version == VERSION and hass.data.pop(kontrol.NEDGRADERET, None):  # (den kørende version er hentet igen: styringen må slås til)
        hass.data.pop(FORSOEGT, None)
        ir.async_delete_issue(hass, DOMAIN, "nedgradering")  # (audit 6/12: reparationen bad om netop det – den stod ellers til næste genstart)
    if version in (None, VERSION, entry.data.get("version"), hass.data.get(FORSOEGT)):
        return
    if installer._version(version) < installer._version(VERSION):  # nedgradering: straks (ingen ventetid – at give tilbage er altid sikkert)
        hass.data[FORSOEGT] = hass.data[kontrol.NEDGRADERET] = version
        await _nedgradering(hass, version)
        return
    if await hass.async_add_executor_job(_ro) < ro_s or hass.data.get(FORSOEGT) == version:  # igen efter ventetiden: tjek og nedlukning kan køre samtidig
        return
    hass.data[FORSOEGT] = version  # ét forsøg pr. version (intet await mellem tjek og mærke)
    try:
        ny = await hass.async_add_executor_job(_ny_installer)
        await laeg_paa_plads(hass, ny, entry.data, version)
    except Exception as e:  # installeren ruller selv tilbage ved fejl undervejs
        _LOGGER.warning("Wattlas: %s kunne ikke lægges på plads før genstarten (%s). Det sker efter genstarten i stedet.", version, e)
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, "version": version})
    hass.data[GENSTART] = True  # "Genindlæs" før genstarten må ikke rydde reparationen eller registreringerne med de nye filer
    _LOGGER.info("Wattlas %s er lagt på plads. Én genstart af Home Assistant fuldfører opdateringen.", version)
    ir.async_create_issue(hass, DOMAIN, "genstart", is_fixable=True, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="genstart")


async def _styring_fra(hass: HomeAssistant) -> None:
    """1.1.2, efter start: står reparationen om nedgraderingen (gemt) og styringen til, er den slået til igen (fx i den ældre version) – står
    styringen fra, kommer linjen i "Seneste beskeder" igen."""
    if (i := ir.async_get(hass).async_get_issue(DOMAIN, STYRING_FRA)) is None or not i.active:
        return
    if Laeser(hass).st(STYRING) == "on":
        ir.async_delete_issue(hass, DOMAIN, STYRING_FRA)
    elif not hass.data.get(kontrol.NEDGRADERET):
        from .tjenester import seneste
        await seneste(hass, *STYRING_FRA_BESKED)


async def _nedgradering(hass: HomeAssistant, version: str) -> None:
    """Der er hentet en ældre version: dens filer lægges ikke på plads, og inverteren gives tilbage nu – efter genstarten kører den ældre kode,
    som lægger sine pakker på plads med nye hjælpere og hverken kender Wattlas' overtagelse eller kan stoppe en netladning (fund 11)."""
    _LOGGER.error("Wattlas: der er hentet %s, som er ældre end den kørende %s. Styringen slås fra, og inverteren gives tilbage. Fjern Wattlas, "
                  "før Home Assistant genstartes, og tilføj den igen bagefter.", version, VERSION)
    var_til = hass.states.is_state(indstilling.eid(hass, STYRING), "on")  # (review 1.1.2 fund 7a: kun når Wattlas selv slår den fra, er der noget at forklare)
    ir.async_create_issue(hass, DOMAIN, "nedgradering", is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.ERROR,
                          # 1.x har ingen pakker: en tilbagerulning skal blot genstartes, og styringen slås til igen (audit 4/12 B7 – tilbageleveringen bliver)
                          translation_key="nedgradering_1x" if installer._version(version) >= installer._version("1.0.0") else "nedgradering",
                          translation_placeholders={"version": version, "koerende": VERSION})
    if var_til:
        ir.async_create_issue(hass, DOMAIN, STYRING_FRA, is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.WARNING,
                              translation_key=STYRING_FRA)
    if var_til and not hass.is_stopping:  # (under nedlukningen når beskeden ikke frem – linjen skrives igen efter starten, så længe reparationen står)
        hass.async_create_task(kontrol._job(kontrol._besked(hass, *STYRING_FRA_BESKED, "wattlas_styring_fra"), "beskeden om nedgraderingen"),
                               "wattlas_styring_fra")
    if hass.is_stopping:  # (genstartet før tjekket nåede det: kernens kørsler starter ikke under nedlukningen – nødstoppets plan kalder inverteren direkte)
        if (ns := hass.data.get(noedstop_plan.NS)) is not None and ns._overtaget():
            await ns._afspil("forbrugere", "varmtvand", "inverter", "slip")
        await indstilling.saet(hass, STYRING, False)  # (hentes denne version igen, styrer den ikke videre af sig selv)
        await lader.afslut(hass, fjern=True)  # (laderens luk() ved nedlukningen kan være kørt først: så gives en efterladt lader fri nu – audit B10)
        return
    await _giv_tilbage(hass)
    await lader.afslut(hass, fjern=True)  # også laderen: den ældre version starter i "fra" og giver aldrig brugerens strøm tilbage (audit B10)


def _overtag_emhass(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Fra 0.4.1 og ældre: EMHASS' adresse og nøgle flyttes fra hjælperne til integrationens opsætning, mens de gamle pakker endnu
    kører. Så længe de gør, er hjælperne det rigtige (0.4.1's Konfigurer skrev kun dér) – men ikke den værdi, hjælperen havde, da brugeren
    sidst tastede i Wattlas' Konfigurer (1.1.7: Konfigurer skriver ikke i hjælperne, nøglen hører ikke hjemme i en tilstand; 1.1.8:
    fingeraftryk i stedet for tid – last_changed er starttiden efter en genstart). Navnene fjernes fra "overfoert", så en nedgradering
    lægger dem tilbage."""
    tastet = entry.data.get("forbindelse_aftryk") or {}
    ny = {k: s.state for k, e in GAMLE.items() if (s := hass.states.get(e)) and _lever(hass, e) and GYLDIG[k].fullmatch(s.state)
          and tastet.get(k) != aftryk(s.state)}
    if not ny:
        return
    ny = {**entry.data, **ny}
    if isinstance(ny.get("overfoert"), list):
        ny["overfoert"] = [k for k in ny["overfoert"] if k not in GAMLE]
    hass.config_entries.async_update_entry(entry, data=ny)


def _fra_skabeloner(hass: HomeAssistant) -> None:
    """Sensorer, der er flyttet fra YAML-skabeloner (eller SQL) til integrationen: den gamle registrering (platform template/sql, samme unique_id) fjernes,
    så Wattlas' egen sensor får samme entity_id – historik, statistik og brugerens automationer bevares. En skabelon, der stadig kører
    (gamle pakker i hukommelsen før genstarten), røres ikke."""
    reg = er.async_get(hass)
    flyttede = [(b.domaene, b.noegle) for b in sensor.SENSORER if b.kun is None or b.kun(hass)]  # (kun det, der er flyttet for den installerede kanal – ellers mistede en kørende skabelon sin registrering)
    if mellemled_entitet.kanal_data(hass) is not None or kanalstyring.kanal(hass) is not None:  # (fase 7: styrekanalens mellemled er integrationens)
        flyttede += [(mellemled_entitet.domaene(u), u) for u in mellemled.NAVNE]
    gamle = {(dom, noegle): [(dom, "template", noegle), (dom, "sql", noegle)] for dom, noegle in flyttede}  # (husprognosens historik var SQL)
    for platform, uid in kanalstyring.gamle_maalinger(hass):  # fase 7: SPF's MQTT-sensorer (samme unique_id) – også de, der stadig står i YAML
        if not sensor.kanal_sensorer.i_yaml(hass, uid):
            flyttede.append(("sensor", uid))
            gamle[("sensor", uid)] = [("sensor", platform, uid)]
    for platform, gl, ny in sensor.kanal_sensorer.gamle_taellere(hass):  # fase 7: kanalens tællere (utility_meter: "<navn>_single_tariff")
        if sensor.kanal_sensorer.i_yaml(hass, ny):  # (står stadig i de installerede pakker: kører – røres ikke)
            continue
        flyttede.append(("sensor", ny))
        gamle[("sensor", ny)] = [("sensor", platform, gl)]
    for dom, noegle in flyttede:
        eid, gl_uid = next(((e, u) for d, p, u in gamle[(dom, noegle)] if (e := reg.async_get_entity_id(d, p, u))), (None, None))
        if eid and ((s := hass.states.get(eid)) is None or s.attributes.get("restored")):
            if eid in entity_sources(hass):  # skabelonen (MQTT-sensoren …) er indlæst alligevel – røres ikke
                continue
            # (YAML-MQTT-sensorer hører til MQTT-opsætningen – fund 9: Wattlas' egne har ingen; uden None afviser HA flytningen)
            fri = {"new_config_entry_id": None, "new_config_subentry_id": None, "new_device_id": None} if reg.async_get(eid).config_entry_id else {}
            try:  # samme registrering flyttes til Wattlas: den gemte tilstand (fx datafejl, tællerens sum) og brugerens navn/område følger med
                if reg.async_get_entity_id(dom, DOMAIN, noegle) is None:
                    reg.async_update_entity_platform(eid, DOMAIN, **({"new_unique_id": noegle} if gl_uid != noegle else {}), **fri)
                    continue
            except ValueError:  # kan den ikke flyttes, fjernes den – ellers får Wattlas' sensor aldrig navnet (fund 9)
                _LOGGER.warning("Wattlas: %s kunne ikke flyttes og fjernes (historikken følger ikke med)", eid, exc_info=True)
            reg.async_remove(eid)
        # fik Wattlas' sensor et andet navn (fx "_2", fordi skabelonen stadig kørte), får den sit rigtige tilbage, når det er ledigt – kun et
        # "_<tal>"-navn: et navn, brugeren selv har givet den, røres ikke
        if (egen := reg.async_get_entity_id(dom, DOMAIN, noegle)) and re.fullmatch(rf"{re.escape(rigtig := f'{dom}.{noegle}')}_\d+", egen) \
                and reg.async_get(rigtig) is None and hass.states.async_available(rigtig):
            reg.async_update_entity(egen, new_entity_id=rigtig)


FLYTTEDE_AUTOMATIONER = (*(f"wattlas_forbruger{n}_{h}" for n in (1, 2, 3) for h in ("styring", "nulstil")), "wattlas_alle_vaek", "emhass_ui_problem_beskeder",
                         "emhass_ui_soc_afvigelse_besked", "solcelle_bogfoer_sparet",
                         "deye_forbindelse_tabt", "energi_ugerapport", "wattlas_tarif_paamindelse",
                         "emhass_sidst_fuld_registrer", "emhass_diagnose_capture", "emhass_limit_audit",  # fase 5: nu i Python (forbrugere, fravaer, statusbeskeder, okonomi)
                         *drift.GAMLE,  # fase 6: driftens udløsere (drift.py)
                         "wattlas_noedstop_uden_integration", "wattlas_reguleringsvagt",  # fase 8: stubbens nødstop og reguleringsvagt (__init__.py)
                         varmtvand.GAMMEL,  # fase 8: varmt vand (varmtvand.py)
                         *(a for g in kanalstyring.GAMLE.values() for a in g),  # fase 7: styrekanalernes automationer (kanalstyring.py)
                         *kontrol.GAMLE)  # fase 8: hovedafbryderen, oprydningen og skygge-skiftet (kontrol.py)
# fase 8: YAML-nødstoppets spejl og reguleringens mærke (wattlas_noedstop.yaml) – nu stubbens plan og vagt
FLYTTET_ANDET = (("sensor", "template", "wattlas_styrede_kontakter"), ("input_boolean", "input_boolean", "wattlas_reguleret"))
FLYTTEDE_SCRIPTS = ("emhass_ui_send_besked", "emhass_ui_test_besked", "emhass_diagnose_log", "wattlas_hvadhvis", "wattlas_tilsidesaet",
                    "wattlas_systemtest",  # fase 5½: nu Wattlas' tjenester (tjenester.py)
                    *kontrol.SCRIPTS, "wattlas_besked")  # fase 8: kernens scripts (kontrol.py) og beskeden (wattlas.besked)


@callback
def _fjern_automationer(hass: HomeAssistant) -> None:
    """Automationer og scripts, der er flyttet ind i integrationen: den gamle registrering (ellers en utilgængelig automation efter opdateringen)
    fjernes – kun når den ikke er indlæst (efter start, så HA har indlæst brugerens automationer)."""
    reg = er.async_get(hass)
    for dom, n in (*(("automation", a) for a in FLYTTEDE_AUTOMATIONER), *(("script", s) for s in FLYTTEDE_SCRIPTS)):
        if (eid := reg.async_get_entity_id(dom, dom, n)) and ((s := hass.states.get(eid)) is None or s.attributes.get("restored")):
            reg.async_remove(eid)
    for dom, platform, n in FLYTTET_ANDET:
        if (eid := reg.async_get_entity_id(dom, platform, n)) and ((s := hass.states.get(eid)) is None or s.attributes.get("restored")):
            reg.async_remove(eid)


KORT_STI = "/wattlas_static"          # app-kortene leveres fra integrationens egen mappe (payload/www) – ikke kopieret til /config/www
KORT_V = VERSION + "-" + hashlib.sha256(b"".join(f.read_bytes() for f in sorted((HER / "payload" / "www").glob("*.js")))).hexdigest()[:8]  # (nyt indhold = ny adresse)
KORT_URL = f"{DOMAIN}_kort_url"        # hass.data: den indlæste adresse (fjernes igen ved unload, så en genindlæsning ikke dobbelt-indlæser)
KORT_STIER = f"{DOMAIN}_kort_stier"    # hass.data: stien er registreret (kan kun ske én gang pr. HA-kørsel)


PANELER = {"wattlas-energi": ("Wattlas", "mdi:solar-power-variant"), "wattlas-styring": ("Wattlas Styring", "mdi:tune-variant")}


async def _paneler(hass: HomeAssistant, d: dict) -> None:
    """Wattlas' to sidepaneler (integrationens egne – ingen dashboards i brugerens YAML). Genindlæses opsætningen, registreres de igen."""
    if "frontend" not in hass.config.components:  # (frontenden findes altid i en rigtig HA, ikke i alle testene)
        return
    for sti, kort in installer.kort_config(d).items():
        titel, ikon = PANELER[sti]
        frontend.async_remove_panel(hass, sti, warn_if_unknown=False)
        try:
            await panel_custom.async_register_panel(hass, frontend_url_path=sti, webcomponent_name="wattlas-panel" + re.sub(r"[^a-z0-9]+", "-", f"?v={KORT_V}"), sidebar_title=titel, sidebar_icon=ikon,
                                                    module_url=f"{KORT_STI}/wattlas-panel.js?v={KORT_V}", config={"kort": kort})
        except ValueError as e:  # fx et dashboard fra en ældre version med samme adresse, til HA er genstartet
            _LOGGER.warning("Wattlas: panelet %s kunne ikke oprettes endnu (%s) – det kommer efter næste genstart", sti, e)


async def _kort(hass: HomeAssistant) -> None:
    """Kortene (energi-app-card + emhass-plan-card, som den henter selv) fra integrationens mappe, indlæst som modul i frontenden."""
    if not hass.data.get(KORT_STIER) and getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths([StaticPathConfig(KORT_STI, str(HER / "payload" / "www"), cache_headers=False)])
        hass.data[KORT_STIER] = True
    url = f"{KORT_STI}/energi-app-card.js?v={KORT_V}"  # versionen i adressen: en opdatering henter det nye kort
    if hass.data.get(KORT_URL) != url and "frontend" in hass.config.components:  # (frontenden findes altid i en rigtig HA, ikke i testene)
        add_extra_js_url(hass, url)
        hass.data[KORT_URL] = url


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    # de installerede pakker ved opstarten: står en YAML-tæller der endnu (opdatering fra før 0.10.0: første opstart med de gamle pakker),
    # kører den – også selv om den ikke er tilføjet endnu (så vidste _fra_skabeloner det ikke ud fra tilstanden)
    try:
        hass.data[kanal_sensorer.INSTALLERET] = await hass.async_add_executor_job(installer.installeret_tekst, hass.config.config_dir)
    except (OSError, UnicodeDecodeError) as e:  # (må aldrig vælte opsætningen: uden teksten flyttes tællerne som før – efter tilstanden)
        _LOGGER.warning("Wattlas: de installerede pakker kunne ikke læses (%s)", e)
    _fra_skabeloner(hass)  # de flyttede skabeloners registreringer, før sensorerne oprettes (samme entity_id)
    async_at_started(hass, _fjern_automationer)
    try:
        await haendelser.opret(hass)  # 1.1.11: historikken – før den første besked. Den lytter kun: kan den ikke sættes op, kører resten uden
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas: historikken kunne ikke sættes op")
    tjenester.opret(hass)  # det, der før var scripts (fase 5½) – før sensorerne: findes en Wattlas-sensor, findes tjenesterne også
    await indstilling.opret(hass, config)  # indstillinger og sensorer: lever, så længe HA kører (se indstilling.py)
    # det, der før var automationer (fase 5), lever som dem, så længe HA kører – uafhængigt af en genindlæsning eller deaktivering af opsætningen
    forbrugere.opret(hass)  # de fleksible forbrugere hvert 30. s (nødstoppet slukker dem, hvis integrationen ikke kører)
    forbrugere.opret_perioder(hass)  # ny periode: de kørte timer nulstilles ved færdig-tidspunktet (fase 5)
    fravaer.opret(hass)  # "alle væk siden" (fase 5; før automationen wattlas_alle_vaek)
    varmtvand.opret(hass)  # varmt vand på billig strøm (fase 8; før automationen wattlas_varmtvand)
    statusbeskeder.opret(hass)  # driftsbeskederne (fase 5; før automationer i emhass_overblik.yaml)
    statusbeskeder.opret_forbindelse(hass)  # "inverteren svarer ikke" (fase 5; før en automation)
    okonomi.opret_bogfoering(hass)  # gårsdagens besparelse bogføres (fase 5; før en automation)
    okonomi.opret_ugerapport(hass)  # søndagens energirapport (fase 5; før en automation)
    anlaegstjek.opret(hass)  # 1.1.11: siden Anlægstjek (læser tal og skriver på siden – styrer intet)
    try:
        await overvaagning.opret(hass)  # 1.1.11: overvågningen af hele anlægget (læser målinger, skriver i historikken, sender en besked – styrer intet)
        await ai_overvaagning.opret(hass)  # 1.1.11: den valgfri AI (fra, til brugeren vælger en)
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas: overvågningen kunne ikke sættes op")
    tariffer.opret_paamindelse(hass)  # påmindelsen på tariffernes skiftedage (fase 5; før en automation)
    inddata.opret_sidst_fuld(hass)  # "batteriet sidst fuldt" til fuldladningen (fase 5; før en automation)
    diagnose.opret_log(hass)  # diagnose-loggen og batterigrænsernes log (fase 5; før automationer)
    kontrol.opret(hass)  # kernens styring: hovedafbryder, start, genoptag, selvforbrug, oprydning, skygge-skift (fase 8; før scripts og automationer)
    drift.opret(hass)  # regulering hvert 30. s, genberegning, genoptagelse, solsalg, tilsidesættelsens udløb (fase 6; før automationer)
    noedstop_plan.opret(hass)  # nødstoppets plan hos stubben hvert minut (fase 8; før YAML-nødstoppet)
    ladestroem.opret(hass)  # 1.1.17: Deyes ladestrøm tilbage, når solen ikke sælges mere (også efter en genstart)
    batterisalg.opret(hass)  # 1.1.0: solgte Wattlas fra batteriet før genstarten, sættes tilstanden tilbage efter start, før der sælges igen
    kanalstyring.opret(hass)  # styrekanalerne uden tidsprogrammer i inverteren (fase 7; før kanalens automationer)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    indstilling.genopret(hass)
    hass.data.pop(kontrol.DEAKTIVERET, None)  # (aktiveret igen: styringen må slås til, og "tjek inverteren" efter deaktiveringen gælder ikke mere)
    ir.async_delete_issue(hass, DOMAIN, "deaktiveret_tjek")
    mellemled_entitet.ny_opsaetning(hass)  # (Konfigurer/genindlæs: mellemleddene lytter på opsætningens navne)
    entry.async_on_unload(entry.add_update_listener(mellemled_entitet.opdateret))
    _overtag_emhass(hass, entry)  # før de nye filer lægges på plads: efter næste genstart findes hjælperne ikke mere
    emhass.opret(hass)
    if entry.data.get("hjerne") != "let":  # (EMHASS udgiver selv planens sensorer under de samme navne)
        emhass.fjern(hass)
    await _kort(hass)
    await _paneler(hass, entry.data)
    d = entry.data
    # ny version fra markedspladsen: læg de nye filer på plads. Kun når koden, der kører, er den på disken – er der hentet en
    # endnu nyere, som først indlæses ved genstart, er dens filer allerede lagt på plads (eller bliver det efter genstarten).
    if d.get("version") != VERSION and await hass.async_add_executor_job(_paa_disk) in (VERSION, None):
        if await hass.async_add_executor_job(installer.installeret_tekst, hass.config.config_dir):
            # en ældre versions pakker kører fra hukommelsen til genstarten og styrer. De flyttes først ved nedlukningen: genindlæses YAML
            # (scripts, automationer, hjælpere, skabeloner) i mellemtiden, indlæses de samme pakker – ellers styrede ingen (fund 8, 29, 41).
            # En nedlukning, der ikke når det (strømsvigt), gentager blot vinduet ved næste start.
            hass.data[GENSTART] = hass.data[FLYT_VED_STOP] = True
            ir.async_create_issue(hass, DOMAIN, "genstart", is_fixable=True, is_persistent=True,
                                  severity=ir.IssueSeverity.WARNING, translation_key="genstart")

            async def flyt(_e) -> None:
                if await hass.async_add_executor_job(_paa_disk) in (VERSION, None):  # (er en anden version hentet siden, flytter den selv – en ældre har brug for pakkerne)
                    await _opdater(hass, entry, ved_stop=True)
            entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, flyt))
        else:
            await _opdater(hass, entry)

    async def overfoer(_hass: HomeAssistant) -> None:
        """Sætter indstillingerne fra opsætningen i hjælperne – hver indstilling én gang, og kun hvis den står tom (0/tekst mangler).
        Efter en ny opsætning ("ny") vinder det, brugeren lige har tastet, også over en gammel værdi (fjern + tilføj)."""
        _overtag_emhass(hass, entry)  # hjælperne kan være kommet til, efter integrationen blev indlæst
        s = hass.states.get("binary_sensor.wattlas_konfigureret")
        if s is None or s.state in ("unavailable", "unknown"):
            return  # pakkerne er ikke indlæst endnu (genstart mangler); efter en afinstallation står den som "unavailable"
        if hass.data.get(GENSTART):
            return  # sensoren kommer fra de gamle pakker i hukommelsen (opdatering, eller fjernet og tilføjet uden genstart)
        ir.async_delete_issue(hass, DOMAIN, "genstart")
        if b := await hass.async_add_executor_job(installer.ryd_www, hass.config.config_dir):
            _LOGGER.info("Wattlas: kortene fra en ældre version (www/wattlas) er flyttet til %s – de leveres nu af integrationen", b)
        await _packages_linje(hass)
        tekst = await hass.async_add_executor_job(installer.installeret_tekst, hass.config.config_dir)
        kendt = await hass.async_add_executor_job(installer.kendt_tekst)
        if ryddet := _ryd_efterladte(hass, tekst, kendt):
            _LOGGER.info("Wattlas: fjernede %d efterladte registreringer fra en tidligere styrekanal: %s", len(ryddet), ", ".join(ryddet))
        if ryddet := indstilling.ryd_gamle(hass):
            _LOGGER.info("Wattlas: fjernede %d gamle hjælpere – indstillingerne er nu integrationens egne: %s", len(ryddet), ", ".join(ryddet))
        reg = er.async_get(hass)
        for gl in GAMLE.values():  # de gamle hjælpere; en levende (brugerens egen) røres ikke
            if (e := reg.async_get(gl)) and e.platform == "input_text" and not _lever(hass, gl):
                reg.async_remove(gl)
        if entry.data.get("hjerne") == "let" or all(entry.data.get(k) for k in GAMLE):  # den lette hjerne bruger ingen EMHASS-nøgle
            ir.async_delete_issue(hass, DOMAIN, "noegle_mangler")
        else:
            ir.async_create_issue(hass, DOMAIN, "noegle_mangler", is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.ERROR, translation_key="noegle_mangler")
        if priser_fejl(hass, pris_kilde(hass, entry.data)):  # (den pris, Wattlas bruger – med en egen faktor)
            ir.async_create_issue(hass, DOMAIN, "priser_dobbelt", is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key="priser_dobbelt")
        else:
            ir.async_delete_issue(hass, DOMAIN, "priser_dobbelt")
        d = entry.data  # frisk: opdateringen ovenfor kan have skrevet en ny version
        foer, ny = d.get("overfoert"), bool(d.get("ny"))
        sat = set(foer) if isinstance(foer, list) else set()  # navne, der er overført – så et 0, brugeren selv sætter, får lov at stå
        for k, v in {**STANDARD, **(d.get("tal") or {})}.items():  # en ny standardværdi i en senere version når også ældre opsætninger
            s = hass.states.get(nyt(f"input_number.wattlas_{k}"))
            if k in sat or s is None:
                continue
            if v is not None and (_tal(s.state) == 0 or ny and k in (d.get("tal") or {}) and _tal(s.state) != _tal(str(v))):
                await hass.services.async_call(s.domain, "set_value", {"entity_id": s.entity_id, "value": v}, blocking=True)
            sat.add(k)
        for k, h in TEKST.items():
            s = hass.states.get(nyt(f"input_text.wattlas_{h}"))
            if k in sat or s is None:
                continue
            if d.get(k) and (s.state in ("", "unknown", "unavailable") or ny and s.state != d[k]):
                await hass.services.async_call(s.domain, "set_value", {"entity_id": s.entity_id, "value": d[k]}, blocking=True)
            sat.add(k)
        if "fuld_opladning" not in sat and hass.states.get(FULD) is not None:  # ugentlig fuldladning: til fra start, derefter huskes brugerens valg
            await hass.services.async_call("switch", "turn_on", {"entity_id": FULD}, blocking=True)
            sat.add("fuld_opladning")
        # 1.1.3: en ny opsætning med en kanal, der starter i skygge (SPH), slår skygge til én gang – ikke ved hver start (du slår den selv fra)
        if ny and installer.KANALER.get(d.get("kanal"), (None,))[0] in kanalstyring.SKYGGE_FOERST and hass.states.get(kontrol.SKYGGE) is not None:
            await hass.services.async_call("switch", "turn_on", {"entity_id": kontrol.SKYGGE}, blocking=True)
        if sorted(sat) != foer or ny:
            hass.config_entries.async_update_entry(entry, data={**{k: v for k, v in entry.data.items() if k != "ny"}, "overfoert": sorted(sat)})

    entry.async_on_unload(async_at_started(hass, overfoer))

    entry.async_on_unload(async_at_started(hass, _styring_fra))

    async def tjek(_nu) -> None:
        await _forbered_opdatering(hass, entry)
    entry.async_on_unload(async_track_time_interval(hass, tjek, timedelta(seconds=TJEK_S)))

    async def ved_stop(_e) -> None:  # genstartes der lige efter hentningen, nås det her i stedet: én genstart
        await _forbered_opdatering(hass, entry, RO_STOP_S)
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, ved_stop))

    async def tarif(_nu) -> None:
        await tariffer.opdater(hass, entry)
    entry.async_on_unload(async_at_started(hass, tarif))
    # shortcut: ny dato ses op til en time efter midnat; et fast klokkeslæt ville få alle installationer til at kalde Energinet samtidig
    entry.async_on_unload(async_track_time_interval(hass, tarif, timedelta(hours=1)))
    async def benzinpris(_nu) -> None:  # 1.1.13: kun for en plug-in-hybrid (benzin.til)
        await benzin.opdater(hass, entry)
    entry.async_on_unload(async_at_started(hass, benzinpris))
    entry.async_on_unload(async_track_time_interval(hass, benzinpris, timedelta(hours=1)))
    # vagt mod anden styring: ved start og hver time (automationer kan være genindlæst)
    entry.async_on_unload(async_at_started(hass, vagt.tjek))
    async def vagt_tjek(_nu) -> None:
        await vagt.tjek(hass)
    entry.async_on_unload(async_track_time_interval(hass, vagt_tjek, timedelta(hours=1)))
    await lader.aktiver(hass, entry)
    return True


async def _packages_linje(hass: HomeAssistant) -> None:
    """1.1.7 (HACS-review 10/12): Wattlas retter ikke i configuration.yaml. Står den gamle packages-linje, som en ældre version lagde, tilbage
    uden at blive brugt, viser en reparation linjen – brugeren fjerner den selv. Væk igen, når linjen er fjernet (tjekkes ved hver start)."""
    try:
        nr = await hass.async_add_executor_job(installer.packages_linje, hass.config.config_dir)
    except (OSError, ValueError):  # (en configuration.yaml, der ikke kan læses: ingen reparation – resten af starten skal med)
        nr = None
    if nr is None:
        ir.async_delete_issue(hass, DOMAIN, "packages_linje")
        return
    ir.async_create_issue(hass, DOMAIN, "packages_linje", is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.WARNING,
                          translation_key="packages_linje", translation_placeholders={"linje": str(nr), "tekst": installer.PACKAGES_LINJE})


async def _opdater(hass: HomeAssistant, entry: ConfigEntry, ved_stop: bool = False) -> None:
    """De nye filer på plads (en ældre versions pakker til backup), og versionen gemmes – først efter et vellykket flyt. Passer den nye version
    ikke til denne HA, lægges den gamle tilbage og kører videre; ved nedlukningen gemmes fejlen, så den ses efter genstarten."""
    try:
        kvit = await laeg_paa_plads(hass, installer, entry.data, VERSION)
    except Exception as e:  # filerne er rullet tilbage; den gamle version kører videre
        _LOGGER.error("Wattlas: opdatering til %s fejlede: %s", VERSION, e)
        # ved opstart ikke gemt: forsøget gentages ved næste genstart og opretter den igen, hvis det stadig fejler
        ir.async_create_issue(hass, DOMAIN, "opdatering_fejlede", is_fixable=False, is_persistent=ved_stop,
                              severity=ir.IssueSeverity.ERROR, translation_key="opdatering_fejlede",
                              translation_placeholders={"version": VERSION, "fejl": str(e)[:300]})
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, "version": VERSION})
    ir.async_delete_issue(hass, DOMAIN, "opdatering_fejlede")
    if not ved_stop and kvit["flyttet"]:  # (D6 5/12: intet flyttet = den nye kører allerede alene)
        hass.data[GENSTART] = True
        ir.async_create_issue(hass, DOMAIN, "genstart", is_fixable=True, is_persistent=True,
                              severity=ir.IssueSeverity.WARNING, translation_key="genstart")


def _tal(v: str) -> float:
    try:
        return float(v)
    except ValueError:
        return 0.0


async def _forbrugere_fra(hass: HomeAssistant) -> None:
    """De fleksible forbrugere, Wattlas styrer, slukkes: deres automationer forsvinder ved genstarten, og en tændt kontakt blev ellers stående."""
    for _dom, _tj, data, _hvis in noedstop_plan.forbrugere(hass):  # (samme regel som nødstoppets plan – ét sted; audit 4/12 C9)
        ent = data["entity_id"]
        if not hass.states.is_state(ent, "on"):
            continue
        try:
            await hass.services.async_call("homeassistant", "turn_off", {"entity_id": ent}, blocking=True)
        except Exception as e:  # noqa: BLE001 – fjernelsen skal gennemføres alligevel
            _LOGGER.warning("Wattlas: kunne ikke slukke den fleksible forbruger %s: %s", ent, e)


async def _varmtvand_tilbage(hass: HomeAssistant) -> None:
    """Har Wattlas hævet varmtvandsbeholderens mål, sættes brugerens eget tilbage (automationen forsvinder ved genstarten)."""
    if hass.states.get(indstilling.eid(hass, VARMTVAND)) is not None:
        await indstilling.saet(hass, VARMTVAND, False)
    g_e, f_e = indstilling.eid(hass, "number.wattlas_varmtvand_brugerens"), indstilling.eid(hass, "text.wattlas_varmtvand_foer")  # (gamle i vinduet før anden genstart)
    gemt = _tal(s.state) if (s := hass.states.get(g_e)) else 0.0
    ent = s.state if (s := hass.states.get("text.wattlas_varmtvand_entitet")) else ""
    foer = s.state if (s := hass.states.get(f_e)) and s.state not in ("unknown", "unavailable") else ""
    if foer and re.fullmatch(r"(switch|input_boolean|select|input_select)\.[a-z0-9_]+", ent):
        await _boost_tilbage(hass, ent, foer, f_e)
        return
    if gemt <= 0 or not re.fullmatch(r"(water_heater|number)\.[a-z0-9_]+", ent):
        return
    vh = ent.startswith("water_heater.")
    st = hass.states.get(ent)
    try:
        if st is None or st.state in ("unavailable", "unknown"):  # HA springer en utilgængelig entitet over uden fejl
            raise RuntimeError("beholderen svarer ikke")
        await hass.services.async_call("water_heater" if vh else "number", "set_temperature" if vh else "set_value",
                                       {"entity_id": ent, "temperature" if vh else "value": gemt}, blocking=True)
        await hass.services.async_call(g_e.split(".")[0], "set_value", {"entity_id": g_e, "value": 0}, blocking=True)
    except Exception as e:  # noqa: BLE001 – fjernelsen skal gennemføres alligevel; brugeren får besked
        _LOGGER.warning("Wattlas: kunne ikke sætte varmtvandsbeholderens mål tilbage til %s: %s", gemt, e)
        await hass.services.async_call("persistent_notification", "create", {
            "notification_id": "wattlas_varmtvand", "title": "Sæt varmtvandsbeholderen tilbage",
            "message": f"Wattlas havde hævet målet på `{ent}` og kunne ikke sætte det tilbage ({e}). Sæt det selv til {gemt:g} °C."}, blocking=True)


async def _boost_tilbage(hass: HomeAssistant, ent: str, foer: str, f_e: str) -> None:
    """Boost i gang: kontakten slukkes, valglisten sættes tilbage – men kun hvis den stadig står på Wattlas' valg
    (eller viser valget fra før: visningen kan være ældre end boosten; 1.1.10)."""
    dom = ent.split(".", 1)[0]
    st = hass.states.get(ent)
    valg = s.state if (s := hass.states.get("text.wattlas_varmtvand_boost")) else ""
    try:
        if st is None or st.state in ("unavailable", "unknown"):
            raise RuntimeError("den svarer ikke")
        if dom in ("switch", "input_boolean"):  # også en, der endnu ikke viser "on"
            await hass.services.async_call(dom, "turn_off", {"entity_id": ent}, blocking=True)
        # (uden bløde bindestreger, som varmtvand.py og nødstoppets plan – audit 6/12: valget kan være gemt uden, mens beholderen melder det
        # med; så blev boosten stående, og hukommelsen blev ryddet uden besked)
        elif dom in ("select", "input_select") and varmtvand._ren(st.state) in (varmtvand._ren(valg), varmtvand._ren(foer)) and foer in (st.attributes.get("options") or []):
            await hass.services.async_call(dom, "select_option", {"entity_id": ent, "option": foer}, blocking=True)
        await hass.services.async_call(f_e.split(".")[0], "set_value", {"entity_id": f_e, "value": ""}, blocking=True)
    except Exception as e:  # noqa: BLE001 – fjernelsen skal gennemføres alligevel; brugeren får besked
        _LOGGER.warning("Wattlas: kunne ikke stoppe varmtvands-boost på %s: %s", ent, e)
        await hass.services.async_call("persistent_notification", "create", {
            "notification_id": "wattlas_varmtvand", "title": "Stop varmtvands-boost",
            "message": f"Wattlas havde startet en boost på `{ent}` og kunne ikke stoppe den ({e}). Sæt den selv tilbage til {foer}."}, blocking=True)


def _tilbage(hass: HomeAssistant, k: kanalstyring.Kanal, tjek: str) -> bool:
    """Kanalen med styring i Python har givet tilbage: ingen af dens flag står, og inverteren viser det (nødstoppets tjek). Går inverteren selv
    tilbage efter sin nedtælling (SELV_TILBAGE, Sofar), er de slukkede flag beviset: ordren er afleveret (audit 3/12 A1)."""
    try:
        return not any(k.til(f) for f in k.FLAG) and (k.SELV_TILBAGE or bool(Template(tjek, hass).async_render()))
    except Exception:  # noqa: BLE001 (kan tjekket ikke regnes, er inverteren ikke bevisligt givet tilbage)
        return False


async def _giv_tilbage(hass: HomeAssistant) -> bool:
    """Styringen fra og vent på, at inverteren er givet tilbage, forbrugerne slukket og varmtvandet tilbage. Sand, når inverteren bevisligt er
    givet tilbage: "har overtaget" slukket – og for kanalerne med styring i Python også deres egne flag og inverterens tilstand."""
    k = kanalstyring.kanal(hass)
    try:
        tjek = k.slip()[1] if k else None  # (før styringen slås fra: flagene siger, hvad der skal gives tilbage)
    except Exception:  # noqa: BLE001 (fjernelsen skal gennemføres – uden tjek er inverteren ikke bevisligt givet tilbage)
        _LOGGER.exception("Wattlas: kanalens tilbagelevering kunne ikke regnes")
        tjek = "{{ false }}"
    t0 = tid.monotonic()

    def overtaget() -> bool:
        return Laeser(hass).st("switch.emhass_har_overtaget") == "on"
    # (indstilling.eid/saet: i vinduet før anden genstart efter en opdatering er det den gamle hjælper, de gamle pakker styrer efter – fund 7/10)
    if hass.states.is_state(indstilling.eid(hass, STYRING), "on"):
        await indstilling.saet(hass, STYRING, False)
    # hovedafbryderen sætter inverteren til selvforbrug; vent på den, så en genstart ikke afbryder skrivningen – højst VENT_S, og altid (højst
    # LOFT_S), mens selvforbruget stadig skriver: ellers fjernes entiteterne midt i det (oprydningen kan slukke "har overtaget", før skrivningen
    # er færdig). Også når brugeren selv slog styringen fra lige før ("sluk, og slet så" – audit 3/12 B1); intet overtaget = ingen ventetid
    # (kontrol.koerer: Python-kørslen – eller det gamle YAML-script, mens det findes)
    # (A7 5/12: også – højst LOFT_S – mens salget fra batteriet ikke er bekræftet ude: måleprøven gav ca. 74 s, oprydningen prøver hvert minut)
    while (kontrol.koerer(hass, "emhass_selvforbrug") or (overtaget() and tid.monotonic() - t0 < VENT_S)
           or batterisalg.saelger(hass) or not ladestroem.tilbage(hass)) and tid.monotonic() - t0 < LOFT_S:
        await asyncio.sleep(1)
    # stadig "overtaget": inverteren svarede ikke (fx offline), så den står i det sidste program
    selvforbrug = not overtaget() and ladestroem.tilbage(hass)
    if selvforbrug and k is not None:  # "har overtaget" er her kun hukommelsen: vent på kanalens egen tilbagelevering (fx SPF: flere ordrer)
        while not _tilbage(hass, k, tjek) and tid.monotonic() - t0 < LOFT_S:
            await asyncio.sleep(1)
        selvforbrug = _tilbage(hass, k, tjek)
    await _forbrugere_fra(hass)
    await _varmtvand_tilbage(hass)
    return selvforbrug


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    deaktiveret = getattr(entry, "disabled_by", None) is not None
    if deaktiveret:  # deaktiveret: Wattlas sættes ikke op igen (heller ikke stubbens nødstop efter en genstart) – giv tilbage nu
        hass.data[kontrol.DEAKTIVERET] = True  # (styringen kan ikke slås til igen, før Wattlas er aktiveret – "fra" virker stadig; audit B5)
        if not await _giv_tilbage(hass):  # gemt: efter en genstart indlæses Wattlas ikke, og inverteren kan stå i det sidste program (audit B4)
            ir.async_create_issue(hass, DOMAIN, "deaktiveret_tjek", is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.ERROR,
                                  translation_key="deaktiveret_tjek")
    if url := hass.data.pop(KORT_URL, None):
        remove_extra_js_url(hass, url)
    if "frontend" in hass.config.components:
        for sti in PANELER:
            frontend.async_remove_panel(hass, sti, warn_if_unknown=False)
    await lader.afslut(hass, fjern=deaktiveret)  # deaktiveret: også laderen tilbage (som ved fjernelse) – ingen næste styring overtager den
    hass.services.async_remove(DOMAIN, "emhass")
    return True  # (indstillinger og sensorer følger ikke opsætningen – se indstilling.py)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Slår styringen fra og flytter Wattlas' filer til en backup-mappe. Resten forsvinder ved næste genstart."""
    selvforbrug = await _giv_tilbage(hass)
    await lader.slip_ved_fjernelse(hass, entry)
    indstilling.fjern(hass)  # først nu: ovenfor læses og skrives de stadig
    for m in (haendelser, overvaagning, ai_overvaagning):
        try:
            await m.fjern(hass)
        except Exception:  # noqa: BLE001 (de andre slettes, og fjernelsen gennemføres alligevel)
            _LOGGER.exception("Wattlas: historikken kunne ikke slettes")
    try:
        backup = await hass.async_add_executor_job(installer.afinstaller, hass.config.config_dir)
    except Exception:  # noqa: BLE001 (audit 6/12, som stubben: fx en configuration.yaml, der ikke kan læses – kvitteringen og oprydningen skal med)
        _LOGGER.exception("Wattlas: filer fra en ældre version kunne ikke flyttes")
        backup = None
    for i in ("genstart", "opdatering_fejlede", "noegle_mangler", "priser_dobbelt", "tarif_fejl", vagt.ISSUE, batterisalg.FREMMED, STYRING_FRA):
        ir.async_delete_issue(hass, DOMAIN, i)
    # (fase 8: der ligger normalt intet i /config – men Wattlas' baggrundsopgaver stopper først helt ved en genstart, så der bedes altid om den)
    _LOGGER.warning("Wattlas er fjernet%s. Genstart Home Assistant.", f" – filer fra en ældre version ligger i {backup}" if backup else "")
    ir.async_create_issue(hass, DOMAIN, "fjernet", is_fixable=True, is_persistent=False,  # ikke gemt: væk efter genstarten
                          severity=ir.IssueSeverity.WARNING if selvforbrug else ir.IssueSeverity.ERROR,
                          translation_key="fjernet" if selvforbrug else "fjernet_tjek",
                          translation_placeholders={"backup": f"\n\nFiler fra en ældre version er flyttet til `{backup}`." if backup else ""})
