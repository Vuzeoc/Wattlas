"""Opsætning af Wattlas: tjek forudsætninger, vælg inverter, udfyld indstillinger, installér."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import selector as sel
from homeassistant.helpers.check_config import async_check_ha_config_file
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import benzin, indstilling, installer, lader, lader_find, maalekilde, tariffer
from .hjaelpere import nyt
from .const import AI_ENTITET as AI
from .const import aftryk, DOMAIN, EMHASS_SLUG, FLYT_VED_STOP, GAMLE, GENSTART, INGEN_SOL, LINK, NAVN_RE, PAAKRAEVET, STANDARD, TAL, TEKST, TRIN

VERSION = json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))["version"]
SUFFIX = {"deye": ("sensor", "_pv_power"), "sunmate": ("number", "_timepoint_1_power"), "huawei": ("sensor", "_input_power"),
          "growatt": ("sensor", "_battery_soc"), "growatt_sph": ("sensor", "_battery_soc"), "solax": ("sensor", "_battery_capacity"), "sofar": ("sensor", "_battery_capacity_total"),
          "solis": ("sensor", "_remote_dispatch_function_version"),
          "deye_esphome": ("sensor", "_pv1_power"), "deye_parallel": ("sensor", "_pv_power")}
# Huawei (LUNA2000) og Growatt (ARK/APX) er højvoltbatterier; kernen regner i A ved et lavvoltbatteri. Kanalerne bruger derfor
# en fast beregningsspænding, og A-indstillingerne udregnes fra W. Samme tal står i styrekanalerne (styrekanaler/huawei, growatt).
HUAWEI_V = 50
# kanaler, der selv laver inverterens entiteter (findes først efter installationen, ingen inverter-entitet at vælge)
EGNE = ("sonnen", "spf")
HOEJVOLT = ("huawei", "huawei_emma", "growatt", "growatt_sph", "solax", "sofar", "solis")  # (SPH: 48 V-batteri, men kanalen regner også med 50 V)
SA_VENT_S = 30  # så længe ventes der på Solar Assistants emner
A_FRA_W = {"maks_ladestroem_a": "maks_ladeeffekt_w", "maks_afladestroem_a": "maks_afladeeffekt_w",
           "maks_netladestroem_a": "maks_netladeeffekt_w"}


def _emhass(hass) -> tuple[str | None, str | None]:
    """(tilstand, adresse) for EMHASS-app'en. tilstand None = ikke HA OS/Supervised, så vi kan ikke se apps."""
    try:
        from homeassistant.components.hassio import get_addons_list
        apps = get_addons_list(hass)
    except Exception:  # ikke HA OS, eller Supervisor ikke klar
        return None, None
    for a in apps:
        if a.get("slug") == EMHASS_SLUG or str(a.get("slug", "")).endswith("_emhass"):
            return a.get("state") or "installed", f"http://{a['slug'].replace('_', '-')}:5000"
    return "mangler", None


def _database(hass) -> str | None:
    """Recorderens databasetype ("sqlite", "mysql", "postgresql"), eller None hvis den ikke kendes."""
    try:
        from homeassistant.components.recorder import get_instance
        return str(get_instance(hass).dialect_name or "") or None
    except Exception:  # recorderen er ikke sat op (endnu) eller slået fra
        return None


def pris_entitet(d) -> str:
    """Den prissensor, opsætningen bruger (uden Nordpool-faktoren), ellers Energi Data Service."""
    return (d.get("pris") or "").split("|")[0] or "sensor.energi_data_service"


def pris_kilde(hass, d) -> str:
    """Den pris, Wattlas bruger nu (med faktor): indstillingen – Konfigurer og panelet retter den – ellers opsætningens (første start, før
    indstillingen er sat). Fund 28: opstartens tjek og diagnostikken så før kun opsætningens."""
    s = hass.states.get(nyt("input_text.wattlas_pris_entitet"))
    return s.state if s is not None and s.state not in ("", "unknown", "unavailable") else d.get("pris") or pris_entitet(d)


def priser_fejl(hass, pris: str = "sensor.energi_data_service") -> bool:
    """Energi Data Service giver noget andet end ren spotpris inkl. moms i kr./kWh: så ville Wattlas lægge tarifferne på to gange og regne
    forkert salgspris – eller (moms slået fra, issue #6) regne med en spotpris ca. 20 % for lav. Moms ses kun i dens opsætning (`vat`);
    en egen faktor i Wattlas' pris (`sensor…|1.25`, Nordpool i MWh/Wh: `|0.001`) tæller som rettet – for moms, enhed og øre, ikke for tarifferne."""
    entity_id, _, faktor = pris.partition("|")
    s = hass.states.get(entity_id)
    if s is None:
        return False
    if s.attributes.get("tariffs") or (faktor in ("", "1") and (s.attributes.get("use_cent") or s.attributes.get("unit", "kWh") != "kWh")):
        return True
    reg = er.async_get(hass).async_get(entity_id)
    eds = hass.config_entries.async_get_entry(reg.config_entry_id) if reg and reg.config_entry_id else None
    return bool(eds and eds.domain == "energidataservice" and eds.options.get("vat") is False and faktor in ("", "1"))


# kendte ladere: integrationens navn i Home Assistant → navn. Kun for at foreslå laderens effekt-sensor; alle andre vælges selv
LADERE = {**lader_find.MAERKER, "keba": "Keba", "tesla_wall_connector": "Tesla Wall Connector", "besen": "Besen"}
ELBIL, ELBIL_HOLD = "text.wattlas_elbil_entitet", "switch.wattlas_elbil_hold"
LADER_SELV = "Du kan give den fri ved at sætte strømmen op igen i laderens egen app – eller tag stikket ud, og sæt det i igen."
LADER_FRI = {
    "ok": "Laderen er givet fri og bruger sin egen strøm igen. Wattlas passer ikke på faserne. Starter bilen ikke, så tag stikket ud, og sæt det i igen.",
    "effekt": "Laderen er **ikke** givet fri: den trækker strøm, eller Wattlas kan ikke måle den lige nu. Stop den i laderens app, eller tag stikket ud.",
    "ukendt": "Laderen er **ikke** givet fri: Wattlas kender ikke strømmen fra før prøven. " + LADER_SELV,
    "fejl": "Laderen tog ikke imod og er **ikke** givet fri. " + LADER_SELV,
    "igen": "Laderen har ikke taget imod endnu. Den står på *Slip laderen*, og Wattlas prøver igen hvert halve minut. " + LADER_SELV}
LADER_FEJL = {"maalinger": "Wattlas kan ikke se husets faser lige nu. Prøv igen, når Wattlas har friske målinger.",
              "plads": "Der er for lidt plads på faserne til en sikker prøve. Prøv igen, når der bruges mindre strøm (fx når varmepumpen holder pause, og batteriet ikke lader).",
              "frakoblet": "Laderen melder, at bilen ikke er tilsluttet. Sæt stikket i bilen, og prøv igen.",
              "effekt": "Laderens effekt kan ikke læses lige nu.", "effekt_ingen": "Laderen melder ikke sin effekt, mens den lader, så Wattlas kan ikke se, om den adlyder. Bruger du OCPP: genindlæs integrationen, eller vælg målingerne selv (Power.Active.Import).",
              "laderfejl": "Laderen melder selv en fejl. Se på laderen og i dens app – er dens STOP-knap trykket ind, skal den nulstilles på laderen. Kommer fejlen af sig selv, så få laderen set efter.",
              "lader_allerede": "Bilen lader allerede. Stop den i laderens app, og prøv igen."}
LADER_TILSTAND, LADER_MAKS, LADER_MAAL = "select.wattlas_lader_tilstand", "number.wattlas_lader_maks_a", "number.wattlas_lader_maal"
LADER_SOL = "number.wattlas_lader_sol_maal"
BIL_HA = ("bil_soc", "bil_kwh", "bil_stik", "bil_hjem", "bil_km")  # det, der følger med bilens batteri-sensor


def _fundne_ladere(hass) -> list[tuple[str, str]]:
    """(entitet, navn) for kendte laderes samlede effekt."""
    fundet = []
    for e in er.async_get(hass).entities.values():
        if e.domain == "sensor" and e.platform in LADERE and not e.disabled and (s := hass.states.get(e.entity_id)) is not None:
            if s.attributes.get("device_class") == "power" and not re.search(r"phase|fase|_l[123]\b|import|export|equali[sz]er|offered", f"{e.entity_id} {e.unique_id}"):
                fundet.append((e.entity_id, f"{LADERE[e.platform]}: {s.attributes.get('friendly_name') or e.entity_id} (`{e.entity_id}`)"))
    return sorted(fundet)


def _elbil_fejl(hass, entity_id: str, d) -> bool:
    """Kan sensoren ikke bruges som laderens effekt? Husets forbrug (Wattlas' egne, EMHASS' prognoser og inverterens) ville holde batteriet hele tiden."""
    s = hass.states.get(entity_id)
    prefixer = tuple(f"sensor.{p.partition('|')[0]}_" for p in (d.get("prefix"), *(d.get("ekstra") or {}).values()) if p)
    if entity_id.startswith(("sensor.wattlas_", "sensor.emhass_", "sensor.p_", "sensor.hh_", "sensor.skaansom_", *prefixer)):
        return True
    reg = er.async_get(hass)
    e = reg.async_get(entity_id)
    if e and e.device_id and any(x.device_id == e.device_id for x in reg.entities.values() if x.entity_id.startswith(prefixer)):
        return True  # inverterens egen sensor, omdøbt
    if s is None or s.attributes.get("unit_of_measurement") not in ("W", "kW"):
        return True
    try:
        float(s.state)
    except ValueError:
        return s.state not in ("unknown", "unavailable")  # laderen er offline lige nu
    return False


def _platform_entitet(hass, domæne: str, platform: str) -> str | None:
    """Første entitet i domænet fra integrationen `platform`, fx Workday's binary_sensor."""
    for e in er.async_get(hass).entities.values():
        if e.domain == domæne and e.platform == platform and not e.disabled:
            s = hass.states.get(e.entity_id)
            if platform != "energidataservice" or (s and "raw_today" in s.attributes):
                return e.entity_id
    return None


def _faktor_med_moms(pris: str) -> bool:
    """Indeholder Nordpool-faktoren de 25 % moms, Wattlas selv lagde på? (så står fluebenet, når Konfigurer åbnes igen)"""
    try:
        f = float(pris.split("|")[1])
    except (IndexError, ValueError):
        return False
    return any(abs(f - e * c * 1.25) < 1e-9 * max(1, f) for e in NORDPOOL_ENHED.values() for c in (1, 0.01))


def _nordpool(hass) -> str | None:
    """Første Nordpool-sensor (HACS), hvis Energi Data Service ikke findes – så er den foreslået i opsætningen."""
    if hass.states.get("sensor.energi_data_service") is not None:
        return None
    return next((e.entity_id for e in er.async_get(hass).entities.values() if e.platform == "nordpool" and e.domain == "sensor" and not e.disabled), None)


def _prognose_fejl(hass, entity_id: str) -> str | None:
    s = hass.states.get(entity_id)
    fc = s.attributes.get("forecast") if s else None
    if not isinstance(fc, list) or len(fc) < 8 or not all(isinstance(r, dict) and "datetime" in r and "watts" in r for r in fc[:8]):
        return "prognose_format"
    try:
        t = [datetime.fromisoformat(str(r["datetime"])) for r in fc[:2]]
    except ValueError:
        return "prognose_format"
    return None if (t[1] - t[0]).total_seconds() == 900 else "prognose_kvarter"


SOLCAST = "sensor.wattlas_solprognose_solcast"
NORDPOOL_ENHED = {"kWh": 1, "MWh": 0.001, "Wh": 1000}


def _kilde_filter(hass, slags: str, valgt: str | None = None) -> dict:
    """Kun sensorer, der kan bruges som solprognose (Helios' forecast, Solcasts detailedForecast) eller spotpris (raw_today), plus det valgte.
    Findes ingen, vises alle sensorer som før – så ingen låses ude."""
    nøgler = ("forecast", "detailedForecast") if slags == "sol" else ("raw_today",)
    ok = {s.entity_id for s in hass.states.async_all("sensor")
          if not s.entity_id.startswith("sensor.wattlas_") and any(isinstance(s.attributes.get(k), list) for k in nøgler)}
    if ok and valgt and hass.states.get(valgt) is not None:
        ok.add(valgt)
    return {"include_entities": sorted(ok)} if ok else {}


def _kilder(hass, ui: dict) -> dict[str, str]:
    """Priser og solprognose fra andre kilder (Nordpool, Solcast) oversættes til det, resten af Wattlas læser. Retter ui; giver fejlene."""
    fejl: dict[str, str] = {}
    if (w := ui.get("workday")) and not (w.startswith("binary_sensor.") and hass.states.get(w) is not None):
        fejl["workday"] = "workday"
    ui["pris"] = ""
    if not ui.get("priser") and hass.states.get("sensor.energi_data_service") is None:
        ui["priser"] = _platform_entitet(hass, "sensor", "energidataservice")  # (audit 7/12 fund 10: integrationens navn, som l. 90)
    if p := ui.get("priser"):
        s = hass.states.get(p)
        r = (s.attributes.get("raw_today") or [None])[0] if s else None
        if not isinstance(r, dict):
            fejl["priser"] = "priser_format"
        elif "value" in r and "start" in r:  # Nordpool (HACS): priser i den valgte enhed, evt. i øre og uden moms
            enhed = NORDPOOL_ENHED.get(str(s.attributes.get("unit") or "kWh"))
            try:
                tillaeg = float(s.attributes.get("additional_costs_current_hour") or 0)
            except (TypeError, ValueError):
                tillaeg = 1.0
            if enhed is None or s.attributes.get("currency") not in (None, "DKK"):  # euro læst som kroner ville give 7,5 gange for lave priser
                fejl["priser"] = "priser_format"
            elif tillaeg:  # tariffer lagt på i Nordpool: Wattlas lægger dem selv på og ville tælle dem to gange
                fejl["priser"] = "priser_tillaeg"
            else:
                f = enhed * (0.01 if s.attributes.get("price_in_cents") else 1) * (1.25 if ui.get("priser_uden_moms") else 1)
                ui["pris"] = f"{p}|{f:g}"
        elif "hour" in r and "price" in r:
            if priser_fejl(hass, p):
                fejl["priser"] = "priser_tillaeg"
            ui["pris"] = p
        else:
            fejl["priser"] = "priser_format"
    ui["solcast"] = ""
    if ui.pop("ingen_sol", False):  # et bevidst valg – et tomt felt er stadig en fejl
        ui["solprognose"] = INGEN_SOL
        return fejl
    e = ui.get("solprognose") or ""
    s = hass.states.get(e)
    if not e:
        fejl["solprognose"] = "sol_mangler"
    elif s is not None and isinstance(s.attributes.get("detailedForecast"), list):
        d = s.attributes["detailedForecast"]
        try:
            ok = len(d) >= 4 and all(isinstance(x, dict) and "pv_estimate" in x for x in d[:4]) and \
                (datetime.fromisoformat(str(d[1]["period_start"])) - datetime.fromisoformat(str(d[0]["period_start"]))).total_seconds() == 1800
        except (KeyError, ValueError, TypeError):
            ok = False
        if not ok:
            fejl["solprognose"] = "prognose_format"
        else:  # i dag, i morgen og dag 3 fra samme Solcast-opsætning
            reg = er.async_get(hass)
            me = reg.async_get(e)
            dage = {x.translation_key: x.entity_id for x in reg.entities.values() if me and x.config_entry_id == me.config_entry_id and x.domain == "sensor"}
            # Solcasts egne nøgler (BJReplay/ha-solcast-solar); i dag først, også hvis brugeren valgte i morgen
            ui["solcast"] = ",".join(dict.fromkeys(x for x in (dage.get("total_kwh_forecast_today", e), dage.get("total_kwh_forecast_tomorrow"), dage.get("total_kwh_forecast_d3")) if x))
            ui["solprognose"] = SOLCAST
    elif e == SOLCAST:  # Wattlas' egen Solcast-sensor: de valgte dage beholdes
        ui["solcast"] = getattr(hass.states.get("text.wattlas_solcast_entiteter"), "state", "")
        if ui["solcast"] in ("", "unknown", "unavailable"):
            fejl["solprognose"] = "prognose_format"
    elif (f := _prognose_fejl(hass, e)):
        fejl["solprognose"] = f
    return fejl


def _forbindelse_fejl(hass, ui: dict, kraev_noegle: bool, emhass: bool = True) -> dict[str, str]:
    fejl = _kilder(hass, ui)
    if not emhass:  # den lette hjerne: ingen EMHASS-adresse eller -nøgle
        return fejl
    if not re.match(r"https?://", ui.get("emhass_adresse") or ""):
        fejl["emhass_adresse"] = "adresse"
    noegle = ui.get("emhass_noegle") or ""
    if (kraev_noegle or noegle) and (len(noegle) < 8 or not noegle.isprintable()):  # linjeskift mv. kan ikke stå i en HTTP-header
        fejl["emhass_noegle"] = "noegle"
    return fejl


def _tal_felter(d, trin: str) -> list[str]:
    """Indstillingerne i trinnet. Højvolt: A-grænserne udregnes fra W (se HUAWEI_V) og spørges ikke om – det gør hentede tariffer heller ikke."""
    return [k for k in TRIN[trin] if not (d.get("kanal") in HOEJVOLT and k in A_FRA_W) and not (d.get("netselskab") and k in tariffer.FELTER)]


def _pris_tekst(d, tal: dict) -> dict[str, str]:
    if not (gln := d.get("netselskab")):
        return {"tariffer": "Tallene står på din elregning eller netselskabets hjemmeside. Sommer- og vintertarif retter du selv senere."}
    return {"tariffer": f"Nettarif, elafgift og Energinets tariffer hentes hver dag fra Energinet ({tariffer.SELSKABER.get(gln, (gln,))[0]}). "
                        f"Lige nu {tariffer.vis({k: tal.get(k) or 0.0 for k in tariffer.FELTER})}."}


def _netselskab_skema(valgt: str | None) -> vol.Schema:
    valg = [sel.SelectOptionDict(value=tariffer.MANUEL, label="Jeg taster selv tallene"),
            *(sel.SelectOptionDict(value=g, label=s[0]) for g, s in tariffer.SELSKABER.items())]
    return vol.Schema({vol.Required("netselskab", default=valgt if valgt in tariffer.SELSKABER else tariffer.MANUEL):
                       sel.SelectSelector(sel.SelectSelectorConfig(options=valg, mode=sel.SelectSelectorMode.DROPDOWN))})


async def _netselskab_forslag(hass, ekstra: list) -> tuple[str | None, Any, str]:
    """1.1.5: (forslag, Energinets svar, tekst) – netselskabet, hvis dets Nettarif C passer time for time med tariffer, Home Assistant
    allerede kender (Energi Data Service med tariffer, ekstra: fx brugerens egne tal). Ingen tariffer, intet svar eller ikke entydigt: intet
    forslag (som før) – og så hentes intet."""
    profiler = [p for p in (*ekstra, *(tariffer.profil_eds(hass.states.get(e.entity_id)) for e in er.async_get(hass).entities.values()
                                      if e.domain == "sensor" and e.platform == "energidataservice")) if p]
    if not profiler:
        return None, None, ""
    try:
        data = await tariffer.liste(hass, list(tariffer.SELSKABER))
    except tariffer.TarifFejl:
        return None, None, ""
    if (gln := tariffer.foreslaa(data, profiler, dt_util.now().date().isoformat())) is None:
        return None, data, ""
    return gln, data, (f"**Forslag: {tariffer.SELSKABER[gln][0]}** – dets *Nettarif C* passer time for time med de tariffer, Home Assistant "
                       "allerede kender. Tjek det på din elregning.")


def _tal_skema(felter: list[str], std: dict) -> vol.Schema:
    skema = {}
    for k in felter:
        h = TAL[k]
        trin_ = h.get("step", 1)
        s = sel.NumberSelector(sel.NumberSelectorConfig(min=h.get("min", 0), max=h.get("max", 100000), step="any" if trin_ < 0.001 else trin_,
                                                        unit_of_measurement=h.get("unit_of_measurement"), mode=sel.NumberSelectorMode.BOX))
        d = {"default": std[k]} if std.get(k) is not None else {}
        skema[vol.Required(k, **d) if k in PAAKRAEVET else vol.Optional(k, **d)] = s
    return vol.Schema(skema)


MAALER_FELTER = ("elmaaler_l1", "elmaaler_l2", "elmaaler_l3", "elmaaler_import", "elmaaler_eksport")  # (de to sidste: netmålingen, kun W/kW)


def _tekst(hass, e: str) -> str | None:
    s = hass.states.get(e)
    return s.state if s is not None and s.state not in ("", "unknown", "unavailable") else None


def _maaler_fejl(hass, valg: dict[str, str]) -> dict[str, str]:
    """Elmåleren: hver valgt sensor skal findes og måle strøm (A) eller effekt (W/kW) – netmålingen (køb/salg) kun effekt."""
    fejl = {k: "net_enhed" if k in ("elmaaler_import", "elmaaler_eksport") else "maaler_enhed" for k, e in valg.items() if e and (
        (s := hass.states.get(e)) is None or s.attributes.get("unit_of_measurement") not in (
            ("W", "kW") if k in ("elmaaler_import", "elmaaler_eksport") else ("A", "W", "kW")))}
    if valg.get("elmaaler_eksport") and not valg.get("elmaaler_import"):  # (review 7/12: netmålingen kræver køb – salget alene gjorde intet)
        fejl.setdefault("elmaaler_import", "net_enhed")
    if valg.get("elmaaler_eksport") and valg.get("elmaaler_eksport") == valg.get("elmaaler_import"):  # (audit 7/12: samme sensor = net 0)
        fejl.setdefault("elmaaler_eksport", "net_enhed")
    return fejl


def _tal_fejl(felter: list[str], ui: dict) -> dict[str, str]:
    fejl = {k: "over_nul" for k in felter if k in PAAKRAEVET and not (ui.get(k) or 0) > 0}
    if 0 < (ui.get("sikring_a") or 0) < (ui.get("fase_graense_a") or 0):
        fejl["sikring_a"] = "sikring_lav"
    return fejl


def _med_a(kanal, tal: dict) -> dict:
    """Højvolt: A-grænserne følger W-indstillingerne (W ÷ HUAWEI_V)."""
    if kanal in HOEJVOLT:
        tal = {**tal, **{a: round(tal[w] / HUAWEI_V) for a, w in A_FRA_W.items() if (tal.get(w) or 0) > 0}}
    return tal


async def _sa_svarer(hass) -> str | None:
    """Kommer Solar Assistants emner over MQTT? None = ja, ellers fejlkoden (venter højst SA_VENT_S)."""
    if not hass.services.has_service("mqtt", "publish"):
        return "mqtt_mangler"
    from homeassistant.components import mqtt
    set_ = {e: asyncio.Event() for e in ("total/battery_state_of_charge", "inverter_1/output_source_priority")}
    af = []
    try:
        for emne, e in set_.items():
            @callback  # i HA's egen tråd: asyncio.Event må ikke sættes fra en anden
            def kom(_besked, e=e) -> None:
                e.set()
            af.append(await mqtt.async_subscribe(hass, f"solar_assistant/{emne}/state", kom))
        async with asyncio.timeout(SA_VENT_S):
            await asyncio.gather(*(e.wait() for e in set_.values()))
    except (TimeoutError, HomeAssistantError):
        return "sa_svarer_ikke"
    finally:
        for a in af:
            a()
    return None


async def _sonnen_svarer(hass, host: str, token: str) -> str | None:
    """Læser batteriets status med tokenet. None = svarer; ellers en fejlkode."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    try:
        async with async_get_clientsession(hass).get(f"{host}/api/v2/status", headers={"Auth-Token": token},
                                                     timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status in (401, 403):
                return "sonnen_afvist"
            data = await r.json(content_type=None) if r.status == 200 else None
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return "sonnen_svarer_ikke"
    return None if isinstance(data, dict) and "USOC" in data else "sonnen_svarer_ikke"


async def _sonnen_fejl(hass, host: str, token: str) -> dict[str, str]:
    """Fejl ved Sonnen-batteriets adresse og token (tegn, der må stå i YAML, og at batteriet svarer)."""
    if not installer.SONNEN_HOST_RE.fullmatch(host):
        return {"sonnen_host": "sonnen_adresse"}
    if not installer.SONNEN_TOKEN_RE.fullmatch(token):
        return {"sonnen_token": "sonnen_token"}
    f = await _sonnen_svarer(hass, host, token)
    return {"base": f} if f else {}


def _inverter2(u: dict, hovedprefix: str) -> tuple[dict | None, dict[str, str]]:
    """Inverter 2 fra formularen (opsætning og Konfigurer). Teknik finder dens målinger ud fra navnet på en af dens egne sensorer:
    den valgte (inverter2_egen), ellers effekt-sensoren – men ikke, hvis den hører til hovedinverteren (fx Deyes GEN-port-måling)."""
    ac = u.get("inverter2_tilslutning") == "ac"
    eff, egen = u.get("inverter2_effekt") or "", u.get("inverter2_egen") or ""
    if ac and not eff:
        return None, {"inverter2_effekt": "mangler_effekt"}
    if not re.fullmatch(NAVN_RE, u.get("inverter2_navn") or ""):
        return None, {"inverter2_navn": "navn_tegn"}
    kilde = egen or ("" if eff.startswith(f"sensor.{hovedprefix}_") else eff)
    return {"navn": u.get("inverter2_navn") or "Inverter 2", "ac": ac, "effekt": eff, "relae": u.get("inverter2_relae") or "", "egen": egen,
            "prefix": re.sub(r"_(output_ac_power|ac_power|power)$", "", kilde.split(".", 1)[-1]) if kilde else ""}, {}


def _inverter2_skema(g: dict) -> vol.Schema:
    """g: den gemte inverter 2 (tom ved opsætning). Valgfrie entiteter som forslag, så de kan ryddes igen."""
    forslag = lambda v: {"suggested_value": v} if v else {}  # noqa: E731
    return vol.Schema({
        vol.Optional("inverter2_navn", description=forslag(g.get("navn"))): sel.TextSelector(),
        vol.Required("inverter2_tilslutning", default="ac" if g.get("ac") else "gen"): sel.SelectSelector(sel.SelectSelectorConfig(
            options=["gen", "ac"], translation_key="tilslutning", mode=sel.SelectSelectorMode.LIST)),
        vol.Optional("inverter2_effekt", description=forslag(g.get("effekt"))): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="power")),
        vol.Optional("inverter2_egen", description=forslag(g.get("egen"))): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor")),
        vol.Optional("inverter2_relae", description=forslag(g.get("relae"))): sel.EntitySelector(sel.EntitySelectorConfig(domain="switch")),
    })


def _hjerne_vaelger():
    """EMHASS (den fulde optimering, kræver EMHASS-app'en og en større maskine) eller Wattlas' lette hjerne (ingen app, kører på alt)."""
    return sel.SelectSelector(sel.SelectSelectorConfig(options=["emhass", "let"], translation_key="hjerne", mode=sel.SelectSelectorMode.LIST))


def _maskine(config_dir: str) -> tuple[float | None, float | None]:
    """(RAM i GB, fri plads i GB) – None, hvor det ikke kan ses (fx uden /proc). EMHASS bruger ca. 0,5 GB RAM (målt på en Yellow)."""
    ram = fri = None
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            ram = next((int(l.split()[1]) / 1024 ** 2 for l in f if l.startswith("MemTotal:")), None)
    except (OSError, ValueError):
        pass
    try:
        fri = shutil.disk_usage(config_dir).free / 1024 ** 3
    except OSError:
        pass
    return ram, fri


def paa_disk() -> str | None:
    """Versionen i manifestet på disken (en nyere kan være hentet, men endnu ikke indlæst)."""
    try:
        return json.loads((Path(__file__).parent / "manifest.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


class TjekFejl(Exception):
    """Home Assistants konfigurationstjek fejlede (filerne er rullet tilbage)."""


async def laeg_paa_plads(hass, inst, d: dict, version: str) -> dict:
    """De samme fire trin alle steder: installerens opdater → HA's konfigurationstjek → tilbagerulning ved ENHVER fejl (også når tjekket
    selv fejler) → token skjules i backuppen. inst er installer-modulet (den kørende eller den nyere på disken). Returnerer kvitteringen."""
    kvit = await hass.async_add_executor_job(inst.opdater, hass.config.config_dir, dict(d), version)
    try:
        res = await async_check_ha_config_file(hass)
        if res.errors:
            raise TjekFejl("; ".join(str(e.message) for e in res.errors[:3]))
    except Exception:
        await hass.async_add_executor_job(inst.rul_tilbage, kvit)
        raise
    await hass.async_add_executor_job(inst.skjul_token, kvit["backup"])
    return kvit


async def _laeg_filer(hass, d: dict) -> str | None:
    """Lægger Wattlas' filer på plads for opsætningen d og tjekker konfigurationen (rulles tilbage ved fejl).
    Returnerer en fejltekst – eller None: filerne ligger der, og Home Assistant skal genstartes (reparationen oprettes)."""
    if hass.data.get(FLYT_VED_STOP):  # (en ældre versions pakker styrer til genstarten og flyttes først dér – kerne.py)
        return "En ældre versions pakker kører stadig. Genstart Home Assistant først, og prøv så igen."
    if (ny := await hass.async_add_executor_job(paa_disk)) not in (VERSION, None):  # den nye version lægger selv sine filer ved genstarten
        return f"Wattlas {ny} er hentet, men ikke indlæst endnu. Genstart Home Assistant først, og prøv så igen."
    try:
        await laeg_paa_plads(hass, installer, d, VERSION)
    except installer.InstallFejl as e:
        return str(e)
    except TjekFejl as e:
        return "Home Assistants konfigurationstjek fejlede, alt er rullet tilbage: " + str(e)
    except Exception as e:  # noqa: BLE001 – fx at selve tjekket ikke kunne køre: filerne er rullet tilbage
        return f"Filerne kunne ikke lægges på plads, alt er rullet tilbage: {e}"
    hass.data[GENSTART] = True
    ir.async_create_issue(hass, DOMAIN, "genstart", is_fixable=True, is_persistent=True,
                          severity=ir.IssueSeverity.WARNING, translation_key="genstart")
    return None


class WattlasConfigFlow(ConfigFlow, domain=DOMAIN):
    """Forløbet i Indstillinger → Enheder og tjenester → Tilføj integration → Wattlas."""

    VERSION = 1

    def __init__(self) -> None:
        self.d: dict[str, Any] = {}
        self._profil = self._forslag = self._liste = None  # 1.1.5: netselskabet foreslås (tariffer fra prisen, Energinets svar)

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return WattlasOptionsFlow()

    # 1 – styrekanal
    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        pkg = await self.hass.async_add_executor_job(installer.packages_mappe, self.hass.config.config_dir)
        anden = await self.hass.async_add_executor_job(installer.anden_styring, self.hass.config.config_dir, pkg)
        if anden:
            return self.async_abort(reason="anden_styring", description_placeholders={"sti": anden})
        # Opdateret uden genstart: HA kører den nye kode med de gamle tekster (rå feltnavne på skærmen). Teksten her er derfor
        # en, der også fandtes i den gamle version.
        if str((await async_get_integration(self.hass, DOMAIN)).version) != VERSION:
            return self.async_abort(reason="install_fejl", description_placeholders={
                "fejl": f"Wattlas er lige blevet opdateret til {VERSION}. Genstart Home Assistant, og sæt Wattlas op bagefter."})
        if user_input is not None:
            self.d["kanal"] = user_input["kanal"]
            self.d["hjerne"] = user_input.get("hjerne") or "emhass"
            if self.d["kanal"] in EGNE:
                return await getattr(self, f"async_step_{self.d['kanal']}")()
            return await self.async_step_inverter()
        return self.async_show_form(step_id="user", data_schema=vol.Schema({
            vol.Required("kanal", default="deye"): sel.SelectSelector(sel.SelectSelectorConfig(
                options=["deye", "deye_parallel", "deye_esphome", "sunmate", "huawei", "growatt", "growatt_sph", "solax", "sofar", "solis", "spf", "sonnen"], translation_key="kanal", mode=sel.SelectSelectorMode.LIST)),
            vol.Required("hjerne", default="emhass"): _hjerne_vaelger()}))

    # 2 – vælg inverteren (de fleste har kun én)
    async def async_step_inverter(self, user_input=None) -> ConfigFlowResult:
        dom, suf = SUFFIX[self.d["kanal"]]
        fejl: dict[str, str] = {}
        if user_input is not None:
            e = user_input["inverter"]
            if not e.endswith(suf):
                fejl["inverter"] = "forkert_entitet"
            elif user_input.get("inverter2") and self.d["kanal"] != "deye":
                fejl["inverter2"] = "kun_deye"
            else:
                self.d["prefix"] = e.split(".", 1)[1][: -len(suf)]
                self.d["inverter2"] = None
                if self.d["kanal"] == "huawei":
                    return await self.async_step_huawei()
                if self.d["kanal"] == "deye_parallel":
                    return await self.async_step_slave()
                return await (self.async_step_inverter2() if user_input.get("inverter2") else self.async_step_tjek())
        return self.async_show_form(step_id="inverter", errors=fejl, data_schema=vol.Schema({
            vol.Required("inverter"): sel.EntitySelector(sel.EntitySelectorConfig(domain=dom)),
            vol.Optional("inverter2", default=False): sel.BooleanSelector(),
        }), description_placeholders={"suffix": suf})

    # 2 (Sonnen) – batteriet har ingen HA-integration: kanalen læser og styrer det selv via det lokale API v2 (fw 1.40+)
    async def async_step_sonnen(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            host = user_input["sonnen_host"].strip().rstrip("/")
            token = user_input["sonnen_token"].strip()
            fejl = await _sonnen_fejl(self.hass, host, token)
            if not fejl:
                self.d.update(prefix="min_sonnen", inverter2=None, sonnen={"host": host, "token": token})
                return await self.async_step_tjek()
        return self.async_show_form(step_id="sonnen", errors=fejl, data_schema=vol.Schema({
            vol.Required("sonnen_host", default=(user_input or {}).get("sonnen_host", "http://")): sel.TextSelector(),
            vol.Required("sonnen_token"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))}))

    # 2 (SPF) – kanalen laver selv sensorerne af Solar Assistants MQTT-emner; her tjekkes kun, at emnerne kommer
    async def async_step_spf(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            if f := await _sa_svarer(self.hass):
                fejl["base"] = f
            else:
                self.d.update(prefix="min_spf", inverter2=None)
                return await self.async_step_tjek()
        return self.async_show_form(step_id="spf", errors=fejl, data_schema=vol.Schema({}))

    # 2a – kun Deye i parallel: slaven er sin egen enhed i ha-solarman (sin egen logger); masteren er den, CT'erne sidder på
    async def async_step_slave(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            e = user_input["slave"]
            prefix = e.split(".", 1)[1][: -len("_pv_power")] if e.endswith("_pv_power") else ""
            if not prefix:
                fejl["slave"] = "forkert_entitet"
            elif prefix == self.d["prefix"]:
                fejl["slave"] = "samme_inverter"
            else:
                self.d["ekstra"] = {"min_slave": prefix}
                return await self.async_step_tjek()
        return self.async_show_form(step_id="slave", errors=fejl, data_schema=vol.Schema({
            vol.Required("slave"): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor"))}))

    # 2a – kun Huawei: batteriet og elmåleren er egne enheder i Huawei Solar-integrationen. Elmåleren sidder enten på
    # inverteren ("Power meter", vælg dens Active power) eller på en EMMA (vælg EMMA's Feed in power – den er slået til som
    # standard; målerens fasetal er det ikke, dem melder tjekket bagefter). En ekstern måler på EMMA hedder som den
    # indbyggede + "_2", som Wattlas så bruger på alle målerens sensorer.
    async def async_step_huawei(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            bat, maaler, emma = user_input["batteri"], user_input["maaler"], user_input.get("elmaaler") == "emma"
            mb = re.fullmatch(r"sensor\.([a-z0-9_]+)_state_of_capacity", bat)
            mm = re.fullmatch(r"sensor\.([a-z0-9_]+)_feed_in_power" if emma else r"sensor\.([a-z0-9_]+)_active_power", maaler)
            if not mb:
                fejl["batteri"] = "forkert_entitet"
            if not mm:
                fejl["maaler"] = "forkert_emma" if emma else "forkert_maaler"
            if not fejl:
                self.d["ekstra"] = {"min_luna": mb.group(1), "min_hmaaler": mm.group(1)}
                if emma:
                    self.d["kanal"] = "huawei_emma"
                    self.d["ekstra"]["min_emma"] = mm.group(1)
                    if user_input.get("ekstern_maaler"):
                        self.d["ekstra"]["min_hmaaler"] += "|_2"
                return await self.async_step_tjek()
        har = lambda e: (s := self.hass.states.get(e)) is not None and s.state not in ("unknown", "unavailable")  # noqa: E731
        std_emma = not har("sensor.power_meter_active_power") and har("sensor.emma_feed_in_power")
        std = {"batteri": "sensor.batteries_state_of_capacity",
               "maaler": "sensor.emma_feed_in_power" if std_emma else "sensor.power_meter_active_power"}
        skema = {vol.Required("elmaaler", default="emma" if std_emma else "huawei"): sel.SelectSelector(sel.SelectSelectorConfig(
            options=["huawei", "emma"], translation_key="elmaaler", mode=sel.SelectSelectorMode.LIST))}
        for felt in ("batteri", "maaler"):
            skema[vol.Required(felt, **({"default": std[felt]} if self.hass.states.get(std[felt]) else {}))] = sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor"))
        skema[vol.Optional("ekstern_maaler", default=False)] = sel.BooleanSelector()
        return self.async_show_form(step_id="huawei", errors=fejl, data_schema=vol.Schema(skema))

    # 2b – kun hvis der også er en inverter uden batteri
    async def async_step_inverter2(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            inv2, fejl = _inverter2(user_input, self.d["prefix"])
            if inv2:
                self.d["inverter2"] = inv2
                return await self.async_step_tjek()
        return self.async_show_form(step_id="inverter2", errors=fejl, data_schema=_inverter2_skema({}))

    # 3 – tjek forudsætninger
    async def async_step_tjek(self, user_input=None) -> ConfigFlowResult:
        hass = self.hass
        blok, adv = [], []
        let = self.d.get("hjerne") == "let"
        tilstand, adresse = (None, None) if let else _emhass(hass)
        self.d["emhass_adresse"] = adresse
        if let:
            info_let = ["ℹ️ Wattlas' **lette hjerne** laver planen – EMHASS-app'en skal ikke installeres."]
        elif tilstand == "mangler":  # EMHASS kan køre på en anden maskine (små maskiner): så skrives dens adresse i næste trin
            adv.append(f"⚠️ **EMHASS-app'en** er ikke installeret her – [installér den her]({LINK['emhass']}) og start den. "
                       "Kører EMHASS på en anden maskine, så sæt kryds nedenfor og skriv dens adresse i næste trin.")
        elif tilstand not in (None, "started"):
            blok.append(f"❌ **EMHASS-app'en** er installeret, men kører ikke – [åbn den]({LINK['emhass']}) og tryk Start.")
        elif tilstand is None:
            adv.append("⚠️ Kan ikke se apps på denne installation – sørg selv for, at EMHASS kører.")
        ram, fri = await hass.async_add_executor_job(_maskine, hass.config.config_dir)
        if ram is not None and ram < 3.5 and not let:
            adv.append(f"⚠️ Maskinen har kun {ram:.1f} GB RAM. EMHASS bruger ca. 0,5 GB og kan gøre Home Assistant langsom eller få den til "
                       "at genstarte. Anbefalet er mindst 4 GB – vælg i stedet Wattlas' lette hjerne (gå et trin tilbage), eller kør EMHASS på en "
                       "anden maskine (se INSTALLATION.md).")
        if fri is not None and fri < 3:
            adv.append(f"⚠️ Der er kun {fri:.1f} GB fri plads. EMHASS-app'en og Home Assistants historik skal have plads – ryd op først.")
        info = info_let if let else []
        for ønsket, platform, navn, link, hjælp in [
                ("sensor.energi_data_service", "energidataservice", "Energi Data Service", None, "Indstillinger → Markedsplads → søg *Energi Data Service* (eller *Nordpool*) → Installér, genstart og tilføj den med priser inkl. moms."),
                ("binary_sensor.workday_sensor", "workday", "Workday", LINK["workday"], "vælg Danmark.")]:
            if hass.states.get(ønsket) is not None:
                continue
            if platform == "energidataservice" and (np := _nordpool(hass)):
                info.append(f"ℹ️ Priserne kommer fra **Nordpool** (`{np}`). Vælg den i næste trin.")
                continue
            fundet = _platform_entitet(hass, ønsket.split(".")[0], platform)
            if fundet:  # findes under et andet navn (fx binary_sensor.workday_sensor_dk): Wattlas bruger den – omdøber den ikke
                self.d["workday" if platform == "workday" else "priser"] = fundet
                info.append(f"ℹ️ **{navn}** findes som `{fundet}` – Wattlas bruger den (vælges i næste trin).")
            else:
                blok.append(f"❌ **{navn}** mangler – " + (f"[tilføj den]({link}), {hjælp}" if link else hjælp))
        if priser_fejl(hass, self.d.get("priser") or "sensor.energi_data_service"):
            blok.append("❌ **Energi Data Service** skal give ren spotpris **inkl. moms** pr. kWh: slå *moms* til, *tariffer* og *vis i øre* fra, og vælg *kWh*, i dens indstillinger. Wattlas lægger selv tarifferne på.")
        alle = await hass.async_add_executor_job(installer.entiteter_i_kanal, self.d["kanal"], self.d["prefix"], self.d.get("ekstra"))
        if self.d["kanal"] == "growatt":
            alle = maalekilde.growatt_navne(hass, self.d["prefix"], alle)
        mangler = [e for e in alle if hass.states.get(e) is None and not e.endswith("_microinverter_power")] if self.d["kanal"] not in EGNE else []
        if mangler:
            vis = ", ".join(f"`{e}`" for e in mangler[:8]) + (f" og {len(mangler) - 8} til" if len(mangler) > 8 else "")
            adv.append(f"⚠️ Inverteren mangler {len(mangler)} entiteter, som Wattlas bruger: {vis}. "
                       "Har din inverter-integration slået nogle fra, så slå dem til. Ellers kan dele af styringen mangle.")
        prognoser = [s.entity_id for s in hass.states.async_all("sensor") if isinstance(s.attributes.get("forecast"), list) or isinstance(s.attributes.get("detailedForecast"), list)]
        if not prognoser:
            adv.append("⚠️ Ingen solprognose fundet – *Helios Forecast* eller *Solcast* fra Markedspladsen (se SOLPROGNOSE.md). "
                       "Har du ingen solceller, så sæt kryds her og vælg *Jeg har ingen solceller* i næste trin.")
        if not hass.states.async_all("weather"):
            adv.append("⚠️ Ingen vejr-entitet fundet – tilføj fx Met.no.")
        if _database(hass) not in (None, "sqlite"):
            adv.append("⚠️ Home Assistant bruger ikke standarddatabasen (SQLite). Husprognosen og appens daghistorik henter data med "
                       "SQL, der kun virker med SQLite – de dele mangler. Resten af Wattlas virker.")
        if user_input is not None and not blok and (not adv or user_input.get("forstaaet")):
            return await self.async_step_forbindelser()
        if blok or adv:
            liste = "\n\n".join(blok + adv + info)
            if blok:
                liste += "\n\nNår alt med ❌ er klaret, så tryk **Send** for at tjekke igen."
        else:
            liste = "✅ Alt det nødvendige er på plads.\n\n" + "\n\n".join(info)
        schema = vol.Schema({vol.Optional("forstaaet", default=False): sel.BooleanSelector()} if adv and not blok else {})
        fejl = {}
        if user_input is not None:
            fejl = {"base": "mangler"} if blok else {"forstaaet": "bekraeft"}
        return self.async_show_form(step_id="tjek", data_schema=schema, errors=fejl, description_placeholders={"liste": liste})

    # 4 – forbindelser og prognoser
    async def async_step_forbindelser(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            fejl = _forbindelse_fejl(self.hass, user_input, kraev_noegle=True, emhass=self.d.get("hjerne") != "let")
            # 1.1.5: afvises Energi Data Service, fordi tarifferne er slået til, huskes de til forslaget om netselskab (de er væk, når brugeren
            # har slået dem fra)
            self._profil = tariffer.profil_eds(self.hass.states.get(user_input.get("priser") or "")) or self._profil
            if not fejl:
                self.d.update(user_input)
                return await self.async_step_batteri()
        return self.async_show_form(step_id="forbindelser", errors=fejl, data_schema=vol.Schema({
            **({} if self.d.get("hjerne") == "let" else {
                vol.Required("emhass_adresse", default=self.d.get("emhass_adresse") or "http://homeassistant.local:5000"): sel.TextSelector(),
                vol.Required("emhass_noegle"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))}),
            vol.Required("ingen_sol", default=False): sel.BooleanSelector(),
            vol.Optional("solprognose"): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", **_kilde_filter(self.hass, "sol", self.d.get("solprognose")))),
            vol.Optional("priser", description={"suggested_value": self.d.get("priser") or _nordpool(self.hass)}): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor", **_kilde_filter(self.hass, "pris", self.d.get("priser")))),
            vol.Required("priser_uden_moms", default=False): sel.BooleanSelector(),
            vol.Required("vejr"): sel.EntitySelector(sel.EntitySelectorConfig(domain="weather")),
            vol.Optional("workday", description={"suggested_value": self.d.get("workday")}): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="binary_sensor", integration="workday")),
            vol.Optional("udetemperatur"): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="temperature")),
            vol.Optional("batteritemperatur"): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="temperature")),
        }))

    async def _tal_trin(self, trin: str, user_input, naeste) -> ConfigFlowResult:
        felter = _tal_felter(self.d, trin)
        fejl = {}
        if user_input is not None:
            fejl = _tal_fejl(felter, user_input)
            if not fejl:
                self.d["tal"] = _med_a(self.d.get("kanal"), {**self.d.get("tal", {}), **{k: v for k, v in user_input.items() if v is not None}})
                return await naeste()
        return self.async_show_form(step_id=trin, data_schema=_tal_skema(felter, STANDARD), errors=fejl, description_placeholders=_pris_tekst(self.d, self.d.get("tal", {})))

    async def async_step_batteri(self, user_input=None) -> ConfigFlowResult:
        return await self._tal_trin("batteri", user_input, self.async_step_elnet)

    async def async_step_elnet(self, user_input=None) -> ConfigFlowResult:
        return await self._tal_trin("elnet", user_input, self.async_step_netselskab)

    async def async_step_netselskab(self, user_input=None) -> ConfigFlowResult:
        fejl, grund = {}, ""
        if user_input is not None:
            if (gln := user_input["netselskab"]) == tariffer.MANUEL:
                return await self.async_step_priser()
            try:
                self.d["tal"] = {**self.d.get("tal", {}), **await tariffer.hent(self.hass, gln, self._liste)}
                self.d["netselskab"] = gln
                return await self.async_step_priser()
            except tariffer.TarifFejl as e:
                fejl, grund = {"base": "tarif"}, str(e)
        else:
            self._forslag, self._liste, grund = await _netselskab_forslag(self.hass, [self._profil] if self._profil else [])
        return self.async_show_form(step_id="netselskab", errors=fejl, data_schema=_netselskab_skema((user_input or {}).get("netselskab") or self._forslag),
                                    description_placeholders={"grund": grund})

    async def async_step_priser(self, user_input=None) -> ConfigFlowResult:
        return await self._tal_trin("priser", user_input, self.async_step_installer)

    # 5 – installér, tjek konfigurationen, rul tilbage ved fejl
    async def async_step_installer(self, user_input=None) -> ConfigFlowResult:
        hass = self.hass
        if fejl := await _laeg_filer(hass, self.d):
            return self.async_abort(reason="install_fejl", description_placeholders={"fejl": fejl})
        data = dict(self.d)
        data["version"] = VERSION
        data["ny"] = True  # opsætningens tal og tekster skrives i hjælperne, også over gamle værdier (fjernes efter overførslen)
        return self.async_create_entry(title="Wattlas", data=data)


def _gamle_aftryk(hass: HomeAssistant) -> dict[str, str]:
    """Aftryk af de gamle hjælperes værdier (0.4.1 og ældre), når brugeren taster i Konfigurer: de overtages ikke igen, før de ændres."""
    return {k: aftryk(s.state) for k, e in GAMLE.items() if (s := hass.states.get(e))}


class WattlasOptionsFlow(OptionsFlow):
    """Konfigurer: ret opsætningens tal og forbindelser – udfyldt med de nuværende værdier, gemt med det samme.
    Inverteren (styrekanalen) skiftes ved at fjerne Wattlas og tilføje den igen."""

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["hjerne", "forbindelser", "batteri", "elnet", "netselskab", "priser", "elbil", "lader", "bil", "overvaagning", "ai"]
                                    + (["sonnen"] if self.config_entry.data.get("kanal") == "sonnen" else [])
                                    + (["inverter2"] if self.config_entry.data.get("inverter2") else []))

    async def async_step_inverter2(self, user_input=None) -> ConfigFlowResult:
        """Inverter 2: navn, effekt, dens egen sensor (til Teknik) og relæ. Filerne skrives igen, og HA skal genstartes."""
        d = self.config_entry.data
        fejl: dict[str, str] = {}
        if user_input is not None:
            inv2, fejl = _inverter2(user_input, d.get("prefix") or "")
            if inv2:
                ny = {**d, "inverter2": inv2}
                if tekst := await _laeg_filer(self.hass, ny):
                    return self.async_abort(reason="install_fejl", description_placeholders={"fejl": tekst})
                self.hass.config_entries.async_update_entry(self.config_entry, data=ny)
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="inverter2", errors=fejl, data_schema=_inverter2_skema(d.get("inverter2") or {}))

    async def async_step_overvaagning(self, user_input=None) -> ConfigFlowResult:
        """1.1.11: hvad overvågningen må læse ud over det, den selv finder. Den ændrer intet i styringen (overvaagning.py)."""
        from . import maalere, overvaagning
        valgt = self.config_entry.data.get("overvaag") or {}
        if user_input is not None:
            ny = {k: v for k, v in user_input.items() if v}
            self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, "overvaag": ny})
            overvaagning.forfra(self.hass)
            return self.async_create_entry(data={})
        fundne = sorted({m.entitet for m in maalere.find(self.hass)} | set(maalere.fejltekster(self.hass)) | set(valgt.get("fravalgt") or ()))
        felt = lambda k: vol.Optional(k, description={"suggested_value": valgt.get(k)})  # noqa: E731
        return self.async_show_form(step_id="overvaagning", data_schema=vol.Schema({
            felt("varmepumpe"): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class=["power", "energy"])),
            felt("enheder"): sel.DeviceSelector(sel.DeviceSelectorConfig(multiple=True)),
            felt("fravalgt"): sel.EntitySelector(sel.EntitySelectorConfig(include_entities=fundne, multiple=True))}))

    async def async_step_ai(self, user_input=None) -> ConfigFlowResult:
        """1.1.11: hvilken AI overvågningen må spørge, og hvor tit. Tom = fra. Den styrer intet – se ai_overvaagning.py."""
        from . import ai_overvaagning
        valgt = {**ai_overvaagning.STANDARD, **(self.config_entry.data.get("ai") or {})}
        if user_input is not None:
            await self.hass.services.async_call("text", "set_value", {"entity_id": AI, "value": user_input.get("ai") or ""}, blocking=True)
            self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, "ai": {k: user_input[k] for k in valgt} | {"maks": int(user_input["maks"])}})
            ai_overvaagning.forfra(self.hass)
            return self.async_create_entry(data={})
        liste = lambda n, x: sel.SelectSelector(sel.SelectSelectorConfig(options=list(x), translation_key=n, mode=sel.SelectSelectorMode.LIST))  # noqa: E731
        # kun AI'er, der kan svare med tekst. HA henter ai_task-modulet for at kende navnet: gør det kun, når den kører (ellers er der ingen AI at vælge)
        kan = {"supported_features": ["ai_task.AITaskEntityFeature.GENERATE_DATA"]} if "ai_task" in self.hass.config.components else {}
        return self.async_show_form(step_id="ai", data_schema=vol.Schema({
            vol.Optional("ai", description={"suggested_value": _tekst(self.hass, AI)}): sel.EntitySelector(
                sel.EntitySelectorConfig(filter=[sel.EntityFilterSelectorConfig(domain="ai_task", **kan)])),
            vol.Required("tit", default=valgt["tit"]): liste("ai_tit", ai_overvaagning.TIT),
            vol.Required("ekstra", default=valgt["ekstra"]): sel.BooleanSelector(),
            vol.Required("maks", default=valgt["maks"]): sel.NumberSelector(sel.NumberSelectorConfig(min=1, max=10, step=1, mode="box")),
            vol.Required("omfang", default=valgt["omfang"]): liste("ai_omfang", ai_overvaagning.ai_tekst.DAGE)}))

    async def async_step_hjerne(self, user_input=None) -> ConfigFlowResult:
        """Skift mellem EMHASS og den lette hjerne. Ingen filer skrives om: tjenesten wattlas.emhass ser valget ved næste plan (højst 5 min)."""
        d = self.config_entry.data
        fejl: dict[str, str] = {}
        if user_input is not None:
            hjerne = user_input["hjerne"]
            ny = {**d, "hjerne": hjerne}
            if hjerne == "emhass":
                fejl = _forbindelse_fejl(self.hass, {**user_input, "solprognose": None}, kraev_noegle=not d.get("emhass_noegle"))
                fejl = {k: v for k, v in fejl.items() if k in ("emhass_adresse", "emhass_noegle")}
                ny |= {k: user_input[k] for k in GAMLE if user_input.get(k)} | {"forbindelse_aftryk": _gamle_aftryk(self.hass)}
            if not fejl:
                self.hass.config_entries.async_update_entry(self.config_entry, data=ny)
                if hjerne != "let":  # (1.1.7: EMHASS udgiver selv planens sensorer under de samme navne – den lette hjernes fjernes nu)
                    from .emhass import fjern
                    fjern(self.hass)
                from . import historik, kontrol  # ny plan med den valgte hjerne nu – ikke først om op til 5 min (forbrugere og lader venter på den)
                self.hass.async_create_task(kontrol._job(historik._ny_plan(self.hass), "planen efter skift af hjerne"), "wattlas_hjerne_plan")
                if hjerne == "let" or ny.get("emhass_noegle"):
                    ir.async_delete_issue(self.hass, DOMAIN, "noegle_mangler")
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="hjerne", errors=fejl, data_schema=vol.Schema({
            vol.Required("hjerne", default=d.get("hjerne") or "emhass"): _hjerne_vaelger(),
            vol.Optional("emhass_adresse", description={"suggested_value": d.get("emhass_adresse") or "http://homeassistant.local:5000"}): sel.TextSelector(),
            vol.Optional("emhass_noegle"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD)),
        }))

    async def async_step_sonnen(self, user_input=None) -> ConfigFlowResult:
        """Sonnen: ny adresse (fx ny IP fra routeren) eller nyt token. Kanalens filer skrives igen, og HA skal genstartes."""
        d = self.config_entry.data
        gammel = d.get("sonnen") or {}
        fejl: dict[str, str] = {}
        if user_input is not None:
            host = user_input["sonnen_host"].strip().rstrip("/")
            token = (user_input.get("sonnen_token") or "").strip() or gammel.get("token", "")  # tom = behold det nuværende
            fejl = await _sonnen_fejl(self.hass, host, token)
            if not fejl:
                ny = {**d, "sonnen": {"host": host, "token": token}}
                if tekst := await _laeg_filer(self.hass, ny):
                    return self.async_abort(reason="install_fejl", description_placeholders={"fejl": tekst})
                self.hass.config_entries.async_update_entry(self.config_entry, data=ny)
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="sonnen", errors=fejl, data_schema=vol.Schema({
            vol.Required("sonnen_host", default=(user_input or {}).get("sonnen_host") or gammel.get("host", "http://")): sel.TextSelector(),
            vol.Optional("sonnen_token"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))}))

    def _hjaelper(self, dom: str, navn: str):
        s = self.hass.states.get(nyt(f"{dom}.wattlas_{navn}"))
        if s is None or s.state in ("unknown", "unavailable", ""):
            return None
        if dom == "input_text":
            return s.state
        try:
            return float(s.state)
        except ValueError:
            return None

    def _tariffer(self) -> dict[str, float]:
        return {k: self._hjaelper("input_number", k) or 0.0 for k in tariffer.FELTER}

    async def async_step_forbindelser(self, user_input=None) -> ConfigFlowResult:
        fejl: dict[str, str] = {}
        if user_input is not None:
            fejl = _forbindelse_fejl(self.hass, user_input, kraev_noegle=False, emhass=self.config_entry.data.get("hjerne") != "let")
            if not fejl:
                for k, h in TEKST.items():
                    await self.hass.services.async_call((e := nyt(f"input_text.wattlas_{h}")).split(".")[0], "set_value",
                                                        {"entity_id": e, "value": user_input.get(k) or ""}, blocking=True)
                ny = {k: user_input[k] for k in GAMLE if user_input.get(k)}  # tom = behold den nuværende nøgle
                if ny:  # (de gamle hjælpere skrives ikke: aftrykket holder deres nuværende værdi fra at overskrive det tastede, se kerne._overtag_emhass)
                    ny["forbindelse_aftryk"] = _gamle_aftryk(self.hass)
                kilder = {k: user_input.get(k) or "" for k in TEKST}  # også i opsætningen (fund 28: tjek, diagnostik og overførsel læser dem)
                self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, **kilder, **ny})
                if self.config_entry.data.get("emhass_noegle"):
                    ir.async_delete_issue(self.hass, DOMAIN, "noegle_mangler")
                # (1.1.7, HACS-review: intet skrives i de gamle hjælpere – nøglen hører ikke hjemme i en tilstand; opsætningen er nok)
                return self.async_create_entry(data={})
        nu = {**{k: self._hjaelper("input_text", h) for k, h in TEKST.items()}, "emhass_adresse": self.config_entry.data.get("emhass_adresse")}
        if ingen := nu.get("solprognose") == INGEN_SOL:
            nu["solprognose"] = None
        elif nu.get("solprognose") == SOLCAST and nu.get("solcast"):
            nu["solprognose"] = nu["solcast"].split(",")[0]  # vis den Solcast-sensor, brugeren valgte
        moms = _faktor_med_moms(nu.get("pris") or "")
        d = lambda k: {"default": nu[k]} if nu.get(k) else {}  # noqa: E731
        return self.async_show_form(step_id="forbindelser", errors=fejl, data_schema=vol.Schema({
            **({} if self.config_entry.data.get("hjerne") == "let" else {
                vol.Required("emhass_adresse", **d("emhass_adresse")): sel.TextSelector(),
                vol.Optional("emhass_noegle"): sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))}),
            vol.Required("ingen_sol", default=ingen): sel.BooleanSelector(),
            vol.Optional("solprognose", description={"suggested_value": nu.get("solprognose") or None}): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", **_kilde_filter(self.hass, "sol", nu.get("solprognose")))),
            vol.Optional("priser", description={"suggested_value": (nu.get("pris") or "").split("|")[0] or None}): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="sensor", **_kilde_filter(self.hass, "pris", (nu.get("pris") or "").split("|")[0] or None))),
            vol.Required("priser_uden_moms", default=moms): sel.BooleanSelector(),
            vol.Required("vejr", **d("vejr")): sel.EntitySelector(sel.EntitySelectorConfig(domain="weather")),
            vol.Optional("workday", description={"suggested_value": nu.get("workday") or None}): sel.EntitySelector(
                sel.EntitySelectorConfig(domain="binary_sensor", integration="workday")),
            vol.Optional("udetemperatur", **d("udetemperatur")): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="temperature")),
            vol.Optional("batteritemperatur", **d("batteritemperatur")): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="temperature")),
        }))

    async def _tal(self, trin: str, user_input) -> ConfigFlowResult:
        kanal = self.config_entry.data.get("kanal")
        felter = _tal_felter(self.config_entry.data, trin)
        fejl: dict[str, str] = {}
        maaler = trin == "elnet"  # + den valgfri elmåler pr. fase (faseværnet)
        if user_input is not None:
            valg = {k: user_input.pop(k, None) or "" for k in MAALER_FELTER} if maaler else {}
            fejl = _tal_fejl(felter, user_input) | _maaler_fejl(self.hass, valg)
            if not fejl:
                for k, e in valg.items():
                    await self.hass.services.async_call("text", "set_value", {"entity_id": f"text.wattlas_{k}", "value": e}, blocking=True)
                tal = _med_a(kanal, {**(self.config_entry.data.get("tal") or {}), **{k: v for k, v in user_input.items() if v is not None}})
                for k in set(felter) | ({a for a, w in A_FRA_W.items() if w in felter} if kanal in HOEJVOLT else set()):
                    if tal.get(k) is not None:
                        await self.hass.services.async_call((e := nyt(f"input_number.wattlas_{k}")).split(".")[0], "set_value",
                                                            {"entity_id": e, "value": tal[k]}, blocking=True)
                # gemmes også i opsætningen, så en geninstallation (fjern + tilføj) husker dem
                self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, "tal": tal})
                return self.async_create_entry(data={})
        nu = {k: self._hjaelper("input_number", k) for k in felter}
        skema = _tal_skema(felter, nu)
        if maaler:
            skema = skema.extend({vol.Optional(k, description={"suggested_value": _tekst(self.hass, f"text.wattlas_{k}")}):
                                  sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor")) for k in MAALER_FELTER})
        return self.async_show_form(step_id=trin, data_schema=skema, errors=fejl,
                                    description_placeholders=_pris_tekst(self.config_entry.data, self._tariffer()))

    async def async_step_netselskab(self, user_input=None) -> ConfigFlowResult:
        d = self.config_entry.data
        fejl, grund = {}, ""
        if user_input is not None:
            if (gln := user_input["netselskab"]) == tariffer.MANUEL:
                ir.async_delete_issue(self.hass, DOMAIN, "tarif_fejl")
                if self.hass.states.get(indstilling.eid(self.hass, tariffer.HENTET)):  # så minder Wattlas om nettarifferne igen
                    await indstilling.saet(self.hass, tariffer.HENTET, "")
                self.hass.config_entries.async_update_entry(self.config_entry, data={k: v for k, v in self.config_entry.data.items() if k != "netselskab"})
                return self.async_create_entry(data={})
            try:
                self._valgt = gln, await tariffer.hent(self.hass, gln, getattr(self, "_liste", None))
                return await self.async_step_netselskab_vis()
            except tariffer.TarifFejl as e:
                fejl, grund = {"base": "tarif"}, str(e)
        forslag = None
        if user_input is None and not d.get("netselskab"):  # 1.1.5: kun et forslag (forvalgt) til den, der taster selv – intet ændres stille
            p = tariffer.profil_tastet(self._tariffer())
            forslag, self._liste, grund = await _netselskab_forslag(self.hass, [p] if p else [])
        return self.async_show_form(step_id="netselskab", errors=fejl, description_placeholders={"grund": grund},
                                    data_schema=_netselskab_skema((user_input or d).get("netselskab") or forslag))

    async def async_step_elbil(self, user_input=None) -> ConfigFlowResult:
        """Laderens måling, når Wattlas ikke selv styrer laderen. "Kun fra elnettet" (holdet) slås til og fra i appen."""
        nu, til = self.hass.states.get(ELBIL), self.hass.states.get(ELBIL_HOLD)
        if nu is None or til is None:
            return self.async_abort(reason="genstart_foerst")
        if (self.config_entry.data.get("lader") or {}).get("effekt"):
            return self.async_abort(reason="lader_styret")  # styret lader: målingen er dens, og kontakten ligger på fanen Elbil
        fejl = {}
        kan = self.config_entry.data.get("kanal") != "sonnen"  # Sonnen kan ikke holdes; prognosen uden bilen virker stadig
        valgt = nu.state if nu.state.startswith("sensor.") else None
        if user_input is not None:
            lader = user_input.get("elbil_sensor") or ""
            if lader and _elbil_fejl(self.hass, lader, self.config_entry.data):
                fejl = {"elbil_sensor": "elbil_sensor"}
            else:
                await self.hass.services.async_call("text", "set_value", {"entity_id": ELBIL, "value": lader}, blocking=True)
                # en ny lader: "Kun fra elnettet" slås til (som før); bagefter bestemmer brugeren i appen. Ryddet (eller Sonnen) = slået fra
                if not lader or not kan or not valgt:
                    await self.hass.services.async_call("switch", "turn_on" if lader and kan else "turn_off", {"entity_id": ELBIL_HOLD}, blocking=True)
                return self.async_create_entry(data={})
        fundet = _fundne_ladere(self.hass)
        foreslag = (user_input or {}).get("elbil_sensor") or valgt or (fundet[0][0] if len(fundet) == 1 else None)
        # kendte ladere: kun dem (og det valgte). Ellers alle effekter undtagen husets egne (inverter, Wattlas, EMHASS), der aldrig er bilen
        if fundet:
            filt = {"include_entities": sorted({e for e, _ in fundet} | ({valgt} if valgt else set()))}
        else:
            filt = {"exclude_entities": sorted(s.entity_id for s in self.hass.states.async_all("sensor")
                                               if s.attributes.get("device_class") == "power" and _elbil_fejl(self.hass, s.entity_id, self.config_entry.data))}
        return self.async_show_form(step_id="elbil", errors=fejl, data_schema=vol.Schema({
            vol.Optional("elbil_sensor", description={"suggested_value": foreslag}): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="power", **filt)),
        }), description_placeholders={"fundet": "; ".join(n for _, n in fundet) or "Ingen kendt lader fundet"})

    # --- elbil-laderen: vælg den på listen → se, hvad Wattlas fandt → prøv den ---
    async def async_step_lader(self, user_input=None) -> ConfigFlowResult:
        if self.hass.states.get(LADER_TILSTAND) is None:
            return self.async_abort(reason="genstart_foerst")
        fundet = lader_find.fundne(self.hass)
        if user_input is not None:
            valg = user_input["lader"]
            if valg == "ingen":
                return await self._gem_lader(None)
            if valg == "anden":
                return await self.async_step_lader_enhed()
            self._lader = self._med_bil(fundet[valg][1])
            return await self.async_step_lader_ok()
        valg = [sel.SelectOptionDict(value=k, label=n) for k, (n, _) in sorted(fundet.items(), key=lambda x: x[1][0])]
        valg += [sel.SelectOptionDict(value="anden", label="Min lader er ikke på listen"), sel.SelectOptionDict(value="ingen", label="Wattlas skal ikke styre en lader")]
        return self.async_show_form(step_id="lader", data_schema=vol.Schema({
            vol.Required("lader", default=next(iter(fundet), "anden")): sel.SelectSelector(sel.SelectSelectorConfig(options=valg, mode=sel.SelectSelectorMode.LIST))}))

    def _med_bil(self, d: dict) -> dict:
        """Den valgte lader med den bil, der allerede er valgt: den skal ikke vælges igen, fordi laderen prøves igen."""
        return {**d, **{k: v for k, v in (self.config_entry.data.get("lader") or {}).items() if k.startswith("bil_")}}

    async def async_step_lader_enhed(self, user_input=None) -> ConfigFlowResult:
        """Laderen er ikke på listen: vælg dens enhed (eller ingen, så peges der på hver ting for sig)."""
        if user_input is not None:
            self._lader = self._med_bil(lader_find.fra_enhed(self.hass, user_input["enhed"]) if user_input.get("enhed") else {"slags": "entiteter"})
            return await self.async_step_lader_roller()
        # kun enheder med en effektmåler: en lader skal kunne vise, hvad den trækker (ellers står tv, router og kort også på listen)
        return self.async_show_form(step_id="lader_enhed", data_schema=vol.Schema({
            vol.Optional("enhed"): sel.DeviceSelector(sel.DeviceSelectorConfig(entity=sel.EntityFilterSelectorConfig(domain="sensor", device_class="power")))}))

    async def async_step_lader_ok(self, user_input=None) -> ConfigFlowResult:
        d, fejl = self._lader, {}
        til, strom = lader_find.kan(self.hass, d)
        if user_input is not None:
            d["faser"], d["maks_a"] = int(user_input["faser"]), int(user_input["maks_a"])
            fejl = self._vaelg_bil(d, user_input)
            if not fejl:
                return await (self.async_step_lader_roller() if user_input.get("ret") else self.async_step_lader_proev())
        s = self.hass.states.get(d.get("strom", ""))
        loft = int(min(32, max(6, float((s and s.attributes.get("max")) or (32 if d.get("slags") in ("easee", "ocpp") else 16)))))
        ja = lambda x: "✓" if x else "–"  # noqa: E731
        return self.async_show_form(step_id="lader_ok", errors=fejl, data_schema=vol.Schema({
            vol.Required("faser", default=str(d.get("faser") or 3)): sel.SelectSelector(sel.SelectSelectorConfig(options=["3", "1"], translation_key="faser")),
            vol.Required("maks_a", default=d.get("maks_a") or min(16, loft)): sel.NumberSelector(sel.NumberSelectorConfig(min=6, max=loft, step=1, unit_of_measurement="A", mode=sel.NumberSelectorMode.BOX)),
            **self._bil_felter(d),
            vol.Required("ret", default=False): sel.BooleanSelector()}),
            description_placeholders={"effekt": ja(d.get("effekt")), "status": ja(d.get("status")), "til": ja(til), "strom": ja(strom)})

    def _vaelg_bil(self, d: dict, svar: dict) -> dict:
        """Bilens batteri og størrelse ind i d. Er det en anden bil (eller ingen), findes resten på den nye bils enhed. Giver fejlene."""
        soc = svar.get("bil_soc")
        if soc != d.get("bil_soc"):
            for k in (*BIL_HA, *(("bil_el", "bil_benzin") if soc and d.get("bil_soc") else ())):  # (en anden bil: heller ikke den gamles forbrug)
                d.pop(k, None)
            if soc:
                d.update(lader_find.bil_fra(self.hass, soc))
        if soc:
            d["bil_kwh"] = float(svar.get("bil_kwh") or 0)
            return {} if 5 <= d["bil_kwh"] <= 250 else {"bil_kwh": "bil_kwh"}
        return {}

    # --- bilen (1.1.12): kan vælges og ændres uden at prøve laderen igen ---
    async def async_step_bil(self, user_input=None) -> ConfigFlowResult:
        gemt = self.config_entry.data.get("lader") or {}
        if not gemt.get("effekt"):
            return self.async_abort(reason="bil_uden_lader")
        if self.hass.states.get(lader.BENZIN) is None:
            return self.async_abort(reason="genstart_foerst")
        d, fejl = dict(gemt), {}
        if user_input is not None:
            fejl = self._vaelg_bil(d, user_input)
            if not user_input["hybrid"]:
                for k in ("bil_el", "bil_benzin", "bil_benzin_auto"):
                    d.pop(k, None)
            if not fejl:
                self._lader, self._hybrid = d, user_input["hybrid"]
                return await (self.async_step_bil_ok() if d.get("bil_soc") or self._hybrid else self._gem_bil(d))
        return self.async_show_form(step_id="bil", errors=fejl, data_schema=vol.Schema({
            **self._bil_felter(d), vol.Required("hybrid", default=user_input["hybrid"] if user_input else bool(d.get("bil_el"))): sel.BooleanSelector()}))

    async def async_step_bil_ok(self, user_input=None) -> ConfigFlowResult:
        """Det, Wattlas fandt om bilen, og – for en plug-in-hybrid – tallene, der afgør, hvornår benzin er billigst."""
        d, felter = self._lader, {}
        if user_input is not None:
            ha = {k: user_input.get(k) for k in ("bil_stik", "bil_hjem", "bil_km")} if d.get("bil_soc") else {}
            tal = {k: float(user_input[k]) for k in ("bil_el", "bil_benzin")} if self._hybrid else {}
            ny = {k: v for k, v in {**d, **ha, **tal}.items() if v is not None}
            if self._hybrid:
                ny.pop("bil_benzin_auto", None)
                if not user_input["benzin_auto"]:  # (til, medmindre den er slået fra)
                    ny["bil_benzin_auto"] = False
                await self.hass.services.async_call("number", "set_value", {"entity_id": lader.BENZIN, "value": user_input["benzinpris"]}, blocking=True)
            return await self._gem_bil(ny)
        if d.get("bil_soc"):
            valg = lambda k, dom, **x: {vol.Optional(k, description={"suggested_value": d.get(k)}): sel.EntitySelector(sel.EntitySelectorConfig(domain=dom, **x))}  # noqa: E731
            felter |= valg("bil_stik", "binary_sensor") | valg("bil_hjem", "device_tracker") | valg("bil_km", "sensor", device_class="distance")
        if self._hybrid:
            foer = bool((self.config_entry.data.get("lader") or {}).get("bil_el"))  # (aldrig sat: talfeltets mindste er ikke et forslag)
            pris = s.state if foer and (s := self.hass.states.get(lader.BENZIN)) else await benzin.hent(self.hass)
            tal = lambda k, v, lo, hi, trin, enhed: {vol.Required(k, description={"suggested_value": v}): sel.NumberSelector(sel.NumberSelectorConfig(  # noqa: E731
                min=lo, max=hi, step=trin, unit_of_measurement=enhed, mode=sel.NumberSelectorMode.BOX))}
            felter |= (tal("bil_el", d.get("bil_el") or lader_find.bil_el(self.hass, d.get("bil_soc") or ""), 5, 60, 0.1, "kWh/100 km")
                       | tal("bil_benzin", d.get("bil_benzin"), 1, 30, 0.1, "l/100 km") | {vol.Required("benzin_auto", default=d.get("bil_benzin_auto") is not False): sel.BooleanSelector()} | tal("benzinpris", pris, 5, 40, 0.01, "kr./l"))
        return self.async_show_form(step_id="bil_ok", data_schema=vol.Schema(felter))

    async def _gem_bil(self, d: dict) -> ConfigFlowResult:
        nu = self.config_entry.data.get("lader") or {}
        ny = not nu.get("bil_soc")
        # kun bilens felter: styringen kan have taget prøvens bevis tilbage, mens vinduet var åbent
        d = {k: v for k, v in nu.items() if not k.startswith("bil_")} | {k: v for k, v in d.items() if k.startswith("bil_")}
        self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, "lader": d})
        lader.ny_bil(self.hass, self.config_entry)
        self.hass.async_create_task(benzin.opdater(self.hass, self.config_entry))
        if ny:  # (ellers kan 50 % være brugerens eget valg)
            await self._bil_maal(d, True)
        return self.async_create_entry(data={})

    async def _bil_maal(self, d: dict, ny: bool) -> None:
        """Gode startværdier for "lad til" og "sol op til", når de aldrig er sat."""
        maal, sol = self.hass.states.get(LADER_MAAL), self.hass.states.get(LADER_SOL)
        if d.get("bil_soc") and maal is not None and maal.state in ("50", "50.0"):  # aldrig sat: 80 % er et godt sted at begynde
            await self.hass.services.async_call("number", "set_value", {"entity_id": LADER_MAAL, "value": 80}, blocking=True)
        if d.get("bil_soc") and ny and sol is not None and sol.state in ("50", "50.0"):  # ny bil eller lader: gratis sol må fylde bilen
            await self.hass.services.async_call("number", "set_value", {"entity_id": LADER_SOL, "value": 100}, blocking=True)

    @staticmethod
    def _bil_felter(d: dict) -> dict:
        return {vol.Optional("bil_soc", description={"suggested_value": d.get("bil_soc")}): sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor", device_class="battery")),
                vol.Optional("bil_kwh", description={"suggested_value": d.get("bil_kwh")}): sel.NumberSelector(sel.NumberSelectorConfig(min=5, max=250, step=1, unit_of_measurement="kWh", mode=sel.NumberSelectorMode.BOX))}

    async def async_step_lader_roller(self, user_input=None) -> ConfigFlowResult:
        d, fejl = self._lader, {}
        if user_input is not None:
            vist = ("effekt", "status") + (("til_fra", "strom", "start", "stop", "omvendt", "til_valg", "fra_valg") if d.get("slags") == "entiteter" else ())
            ny = {**{k: v for k, v in d.items() if k not in vist}, **user_input}
            if _elbil_fejl(self.hass, ny["effekt"], self.config_entry.data):
                fejl["effekt"] = "elbil_sensor"
            elif not lader_find.kan(self.hass, ny)[0]:
                fejl["base"] = "lader_ingen_styring"
            elif (ny.get("til_fra") or "").startswith("select."):
                muligt = getattr(self.hass.states.get(ny["til_fra"]), "attributes", {}).get("options") or []
                par = next(((t, f) for t, f in lader_find.VALG if t in muligt and f in muligt), None)
                if par is None:
                    fejl["til_fra"] = "lader_valg"
                else:
                    ny["til_valg"], ny["fra_valg"] = par
            if not fejl:
                self._lader = ny
                return await self.async_step_lader_ok()
            d = ny
        felt = lambda k, dom, **x: (vol.Required(k) if k == "effekt" and not d.get(k) else (vol.Required if k == "effekt" else vol.Optional)(k, description={"suggested_value": d.get(k)}),  # noqa: E731
                                    sel.EntitySelector(sel.EntitySelectorConfig(domain=dom, **x)))
        felter = [felt("effekt", "sensor", device_class="power"), felt("status", ["sensor", "binary_sensor"])]
        if d.get("slags") == "entiteter":
            felter += [felt("til_fra", ["switch", "input_boolean", "select"]), (vol.Optional("omvendt", default=bool(d.get("omvendt"))), sel.BooleanSelector()),
                       felt("strom", "number"), felt("start", "button"), felt("stop", "button")]
        return self.async_show_form(step_id="lader_roller", errors=fejl, data_schema=vol.Schema(dict(felter)))

    async def async_step_lader_proev(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            if user_input["proev"]:
                return await self.async_step_lader_koer()
            return await self._gem_lader({**self._lader, "proevet": False})
        return self.async_show_form(step_id="lader_proev", data_schema=vol.Schema({vol.Required("proev", default=True): sel.BooleanSelector()}))

    async def async_step_lader_koer(self, user_input=None) -> ConfigFlowResult:
        if getattr(self, "_opgave", None) is None:
            async def koer() -> dict:
                await lader.afslut(self.hass)  # kun én styrer laderen ad gangen
                try:
                    r = await lader_find.proev(self.hass, self._lader)
                    if r.get("nul_a") or r.get("uvis"):  # står (måske) på 0 A: brugerens strøm huskes til en styring af samme lader – ikke givet fri (audit B3)
                        self.hass.data[lader.PROEVE] = {"d": dict(self._lader), "egen": r.get("egen")}
                    gemt = self.config_entry.data.get("lader") or {}
                    if not r.get("fejl") and not (r.get("start") and r.get("stop") and r.get("inde")) and gemt and lader._samme(gemt, self._lader):
                        # prøven kørte og blev afvist: den gemte lader mister sit bevis, før styringen startes igen (audit 4/12 C2)
                        self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, "lader": {**gemt, "inde": False, "proevet": False}})
                    return r
                finally:
                    await lader.aktiver(self.hass, self.config_entry)
            self._opgave = self.hass.async_create_task(koer())
        if not self._opgave.done():
            return self.async_show_progress(step_id="lader_koer", progress_action="lader_proev", progress_task=self._opgave)
        return self.async_show_progress_done(next_step_id="lader_resultat")

    async def async_step_lader_resultat(self, user_input=None) -> ConfigFlowResult:
        r, self._opgave = (self._opgave.result(), None) if getattr(self, "_opgave", None) else (self._svar, None)
        self._svar = r
        # en lader, der kun stoppes med 0 A, står stoppet efter prøven: sig det, og hvordan den gives fri (audit B3)
        foer = f" (før prøven: {r['egen']:g} A)" if r.get("egen") else ""
        nul = f"Laderen står stoppet på 0 A efter prøven{foer}. " if r.get("nul_a") else ""
        if r.get("fejl"):
            tekst = LADER_FEJL.get(r["fejl"], f"Laderen tog ikke imod: {r['fejl']}")
            kan = False
        else:
            styrer_strom = lader_find.kan(self.hass, self._lader)[1]
            d = self._lader  # kunne strømmen ikke bekræftes, skal laderen kunne startes og stoppes uden tallet (Easee, OCPP og et tal alene kan ikke)
            uden_tal = d["slags"] == "entiteter" and (d.get("til_fra") or d.get("start") and d.get("stop"))
            # inde: husets forbrug fulgte laderen op og ned (den sidder bag Wattlas' måler)
            kan = r["start"] and r["stop"] and r.get("inde") and (r["strom"] or not styrer_strom or uden_tal)
            ja = lambda x: "✓ virker" if x else "✗ virker ikke"  # noqa: E731
            tekst = f"Start: {ja(r['start'])} · Strøm: {ja(r['strom']) if styrer_strom else 'kan laderen ikke'} · Stop: {ja(r['stop'])}"
            if r["start"] and r["stop"] and not r.get("inde"):
                tekst += ("\n\nLaderen ses ikke i husets måling: husets forbrug fulgte ikke laderen op og ned. Laderen skal sidde bag den måler, "
                          "Wattlas bruger – ellers kan Wattlas ikke passe på faserne. Tændte eller slukkede noget andet samtidig, så prøv igen.")
        if kan and user_input is None:
            raad = (nul + "Tryk *Send* for at gemme – så giver *Slip laderen* den fri igen. Lukker du uden at gemme, bliver den stående på 0 A.") if nul else "Tryk *Send* for at gemme."
            return self.async_show_form(step_id="lader_resultat", data_schema=vol.Schema({}), description_placeholders={"svar": tekst, "raad": raad})
        if kan:
            d = {**self._lader, "proevet": True, "inde": True}  # (kun prøven beviser placeringen – uden prøve lader Wattlas ikke)
            if lader_find.kan(self.hass, d)[1] and not r["strom"]:  # strømmen kunne ikke bekræftes: kun tænd/sluk
                nu = getattr(self.hass.states.get(d.pop("strom", None) or ""), "state", None)
                try:
                    d["maks_a"] = max(int(d.get("maks_a") or 16), int(float(nu)))
                except (TypeError, ValueError):
                    pass
            if nul:  # godkendt og gemt: "Slip laderen" (tilstanden efter opsætningen) giver den brugerens strøm tilbage
                self.hass.data[lader.PROEVE] = {"d": d, "egen": r.get("egen"), "efterladt": True}
            return await self._gem_lader(d)
        if r.get("uvis"):
            nul = ("Wattlas kunne ikke se, at laderen stoppede. **Se i laderens app, om bilen stadig lader, og stop den dér – eller tag stikket ud.** "
                   f"Er den stoppet, står laderen på {'0 A' if lader.kun_strom(self._lader) else 'sin laveste strøm'}{foer}. ")
        return await self._lader_afvist(tekst, nul)

    async def _lader_afvist(self, tekst: str, nul: str) -> ConfigFlowResult:
        """Prøven gik ikke godt nok, og laderen gemmes ikke. Står den på 0 A, kan brugeren give den fri her: uden en gemt lader findes *Slip laderen* ikke."""
        if nul and lader._samme(self.config_entry.data.get("lader") or {}, self._lader):
            nul += "Laderen er gemt fra før: giver du den fri, skifter Wattlas til *Slip laderen*. "
        self._tekst = {"svar": tekst, "efter": nul or "Intet er ændret."}
        if not nul or not (self._lader.get("strom") or lader.kun_strom(self._lader)):  # (kun en kontakt: ingen strøm at give tilbage)
            return self.async_abort(reason="lader_ikke_styret", description_placeholders=self._tekst)
        return await self.async_step_lader_afvist()

    async def async_step_lader_afvist(self, user_input=None) -> ConfigFlowResult:  # (menuens eget trin: HA kræver det og henter det igen, når vinduet åbnes)
        return self.async_show_menu(step_id="lader_afvist", menu_options=["lader_fri", "lader_staa"], description_placeholders=self._tekst)

    async def async_step_lader_fri(self, user_input=None) -> ConfigFlowResult:
        svar = await lader.giv_fri(self.hass, self.config_entry, self._lader, self._svar.get("egen"))
        return self.async_abort(reason="lader_ikke_styret", description_placeholders={**self._tekst, "efter": LADER_FRI[svar]})

    async def async_step_lader_staa(self, user_input=None) -> ConfigFlowResult:
        return self.async_abort(reason="lader_ikke_styret", description_placeholders={**self._tekst, "efter": self._tekst["efter"] + LADER_SELV})

    async def _gem_lader(self, d: dict | None) -> ConfigFlowResult:
        data = {k: v for k, v in self.config_entry.data.items() if k != "lader"}
        if d:
            data["lader"] = d
            await self.hass.services.async_call("number", "set_value", {"entity_id": LADER_MAKS, "value": d.get("maks_a") or 16}, blocking=True)
            await self.hass.services.async_call("text", "set_value", {"entity_id": ELBIL, "value": d["effekt"]}, blocking=True)
            await self._bil_maal(d, not self.config_entry.data.get("lader"))
        await self.hass.services.async_call("select", "select_option", {"entity_id": LADER_TILSTAND, "option": "fra"}, blocking=True)
        self.hass.config_entries.async_update_entry(self.config_entry, data=data)
        await lader.aktiver(self.hass, self.config_entry)
        return self.async_create_entry(data={})

    async def async_step_netselskab_vis(self, user_input=None) -> ConfigFlowResult:
        """Vis de nye tal, før de gemmes."""
        gln, ny = self._valgt
        if user_input is None:
            return self.async_show_form(step_id="netselskab_vis", data_schema=vol.Schema({}), description_placeholders={
                "navn": tariffer.SELSKABER[gln][0], "nu": tariffer.vis(self._tariffer()), "ny": tariffer.vis(ny)})
        await tariffer.anvend(self.hass, ny)
        self.hass.data.pop(tariffer.SIDST, None)  # vinduet kan have stået åbent over midnat: hent igen i næste time
        d = self.config_entry.data
        ir.async_delete_issue(self.hass, DOMAIN, "tarif_fejl")
        self.hass.config_entries.async_update_entry(self.config_entry, data={**d, "netselskab": gln, "tal": {**(d.get("tal") or {}), **ny}})
        return self.async_create_entry(data={})

    async def async_step_batteri(self, user_input=None) -> ConfigFlowResult:
        return await self._tal("batteri", user_input)

    async def async_step_elnet(self, user_input=None) -> ConfigFlowResult:
        return await self._tal("elnet", user_input)

    async def async_step_priser(self, user_input=None) -> ConfigFlowResult:
        return await self._tal("priser", user_input)
