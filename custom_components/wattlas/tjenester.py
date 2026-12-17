"""Wattlas' egne tjenester (omskrivningen fase 5½ – før: scripts i pakkerne). Hver er det gamle script trin for trin; facit er scriptene,
som de var (tests/tvilling/scripts_fase5.yaml), og tvillingtestene kører begge mod de samme falske tjenester. Tjenesterne registreres i
async_setup (lever, så længe HA kører, som scriptene) og før sensorerne: findes en Wattlas-sensor, findes tjenesterne også.
Fase 8: også script.wattlas_besked (wattlas.besked) og kernens scripts (kontrol.py) – wattlas.reguler og wattlas.planlaeg er kernens kørsler."""
from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import anlaegstjek, diagnose, historik, indstilling, kontrol
from .const import BESKED_SENDT, DOMAIN
from .strompris import Laeser, logbog, som_skabelon, tal

_LOGGER = logging.getLogger(__name__)
HANDLING = "text.wattlas_besked_handling"
SENESTE = "text.emhass_ui_seneste_besked"
MODTAGER_S = 60
_HANDLING_RE = re.compile(r"(notify|script)[.][a-z0-9_]+$")  # kun notify.… og script.… – en anden handling i feltet udføres ikke


def _laas(hass: HomeAssistant, navn: str) -> asyncio.Lock:
    """mode: queued – ét kald ad gangen, i rækkefølge."""
    return hass.data.setdefault(f"{DOMAIN}_laas_{navn}", asyncio.Lock())


def _s(x: Any) -> Any:
    """"{{ x }}" i scriptet: værdien skrives som tekst og tolkes igen som et skabelonresultat."""
    return som_skabelon(str(x))


async def besked(hass: HomeAssistant, title: Any = "Wattlas", message: Any = "", data: Any = None,  # (data=None sendes som None)
                 notification_id: Any = None) -> None:
    """script.wattlas_besked: altid en besked i Home Assistant, og desuden til handlingen i text.wattlas_besked_handling. Bevidst forskel:
    fejler handlingen (også en ukendt tjeneste), logges det, og kalderen fortsætter (scriptet stoppede ved en ukendt tjeneste)."""
    t, m = _s(title), _s(message)
    async with _laas(hass, "besked"):
        await hass.services.async_call("persistent_notification", "create", {"title": t, "message": m}  # (fast id = kun den nyeste står)
                                       | ({"notification_id": _s(notification_id)} if notification_id else {}), blocking=True)
        async_dispatcher_send(hass, BESKED_SENDT, notification_id or (data.get("tag") if isinstance(data, dict) else None), t, m)  # (kun et signal – se const.py)
        h = hass.states.get(HANDLING)
        if h is None or not _HANDLING_RE.match(h.state):
            return
        dom, tj = h.state.split(".", 1)
        try:  # (højst 60 s: en modtager, der hænger eller selv kalder wattlas.besked, må ikke låse alle senere beskeder)
            async with asyncio.timeout(MODTAGER_S):
                await hass.services.async_call(dom, tj, {"title": t, "message": m, "data": _s(data)}, blocking=True)
        except (HomeAssistantError, vol.Invalid, TimeoutError) as e:
            _LOGGER.warning("Wattlas: beskeden kunne ikke sendes til %s: %s", h.state, e or "svarede ikke inden for 60 s")


async def seneste(hass: HomeAssistant, titel: Any, tekst: Any) -> None:
    """Linjen i kortets "Seneste beskeder" (text.emhass_ui_seneste_besked + logbogen) – også for styringens egne beskeder (audit 5/12 C3)."""
    await indstilling.saet(hass, SENESTE, _s(f"{dt_util.now().strftime('%d/%m %H:%M')} · {titel} · {tekst}"[:255]))
    await logbog(hass, {"name": "EMHASS", "message": _s(f"{titel}: {tekst}"), "entity_id": indstilling.eid(hass, SENESTE)})


async def send_besked(hass: HomeAssistant, titel: Any, tekst: Any, tag: Any) -> None:
    """script.emhass_ui_send_besked: seneste besked, logbog og notifikation – og til telefonen (wattlas.besked), når push er slået til."""
    async with _laas(hass, "send_besked"):
        await seneste(hass, titel, tekst)
        await hass.services.async_call("persistent_notification", "create", {"title": _s(titel), "message": _s(tekst), "notification_id": _s(tag)},
                                       blocking=True)
        if (s := hass.states.get("switch.emhass_ui_push")) is None or s.state != "on":
            return
        await hass.services.async_call(DOMAIN, "besked", {"title": _s(titel), "message": _s(tekst), "data": {
            "tag": _s(tag), "group": "emhass", "url": "/wattlas-styring/app#overvaagning"}}, blocking=True)


# --- styringens tjenester: hvad-hvis, tilsidesættelse og systemtest (før scripts i wattlas_styring.yaml og wattlas_systemtest.yaml) ---
HV_STATUS, HELIOS, HV_VENT_S = "text.wattlas_hvadhvis_status", "script.emhass_test_helios", 120  # (venter højst 2 min på planen)
TS, TS_TIL, TS_SOC = "select.wattlas_tilsidesaettelse", "datetime.wattlas_tilsidesaet_til", "number.wattlas_tilsidesaet_soc"
SOLSALG_TIL = "datetime.wattlas_solsalg_stop_til"
TILSTANDE = ("ingen", "lad", "ingen_netladning", "gem", "brug", "solsalg_stop", "solsalg_auto", "saelg")
SYSTEMTEST, BATT = "text.wattlas_systemtest", "sensor.emhass_m_battery_output_w_power"  # (batteri positiv = afladning)
AFBRUDT = "afbrudt (fx af en genstart) – tilsidesættelsen udløber af sig selv"
STOPPET = "afbrudt af en fejl – tilsidesættelsen er stoppet igen"


def _st(hass: HomeAssistant, e: str) -> str:
    return Laeser(hass).st(e)  # (driftsflagene: det gamle navn, mens de gamle pakker kører)


def _int(v: Any, std: int) -> int:
    """Jinjas `| int(std)` (HA: også uendelig giver std)."""
    from jinja2.filters import do_int
    try:
        return do_int(v, std)
    except OverflowError:
        return std


async def _vent(hass: HomeAssistant, e: str, ok, sek: float) -> bool:
    """wait_template på én entitet: sand med det samme, hvis betingelsen gælder, ellers ved den første ændring, der opfylder den – falsk,
    når tiden er gået (wait.completed)."""
    if ok(_st(hass, e)):
        return True
    f = hass.loop.create_future()

    @callback
    def skift(_ev) -> None:
        if not f.done() and ok(_st(hass, e)):
            f.set_result(True)
    afmeld = async_track_state_change_event(hass, indstilling.med_gamle([e]), skift)
    try:
        async with asyncio.timeout(sek):
            return await f
    except TimeoutError:
        return False
    finally:
        afmeld()


async def _tekst(hass: HomeAssistant, e: str, v: Any) -> None:
    await indstilling.saet(hass, e, _s(v))


async def hvadhvis(hass: HomeAssistant, d: dict) -> None:
    """script.wattlas_hvadhvis: en plan med andre indstillinger (sensor.hh_*), gennem planens eget script, når det ikke kører (højst 2 min)."""
    await _tekst(hass, HV_STATUS, f"beregner {dt_util.now():%H:%M}")
    if not await kontrol.vent_faerdig(hass, "emhass_test_helios", HV_VENT_S):
        return  # (continue_on_timeout: false – status bliver stående, som før)
    # (1.1.5 review 4: max_net_kw uden felt = 0 = planens ene importgrænse, som den rigtige plan – før 11 kW)
    hv = {k: _s(d.get(k, x)) for k, x in (("reserve", 15), ("slut_soc", 30), ("max_net_kw", 0), ("slid", 0.25), ("forbruger", False), ("batterisalg", False))}
    hv["batteri_kwh"] = _s(d["batteri_kwh"] if "batteri_kwh" in d else _st(hass, "number.wattlas_batteri_kwh"))
    await kontrol.kald(hass, "emhass_test_helios", hvadhvis=hv)


async def tilsidesaet(hass: HomeAssistant, tilstand: str, minutter: Any = 120, soc: Any = 80) -> None:
    """script.wattlas_tilsidesaet (mode: queued): start eller stop en tilsidesættelse (udløber altid, højst 24 t) – og regulér straks."""
    async with _laas(hass, "tilsidesaet"):
        til = _s((dt_util.now() + timedelta(minutes=max(15, min(1440, _int(minutter, 120))))).isoformat())
        if tilstand == "solsalg_stop":
            await indstilling.saet(hass, SOLSALG_TIL, dt_util.parse_datetime(til))
        elif tilstand == "solsalg_auto":
            await indstilling.saet(hass, SOLSALG_TIL, 0)
        else:
            await indstilling.saet(hass, TS_SOC, max(20, min(100, int(round(_int(soc, 80) / 5)) * 5)))
            # rækkefølge: stop = vælg "ingen" før tiden nulstilles; start = tiden sættes før tilstanden (ellers udløber den straks)
            if tilstand == "ingen":
                await indstilling.saet(hass, TS, "ingen")
                await indstilling.saet(hass, TS_TIL, 0)
            else:
                await indstilling.saet(hass, TS_TIL, dt_util.parse_datetime(til))
                await indstilling.saet(hass, TS, tilstand)
        tekst = {"ingen": "tilsidesættelse stoppet – følger planen igen", "lad": f"lad fra elnettet til {soc} %", "ingen_netladning": "ingen netopladning",
                 "gem": "gem batteriet (ingen afladning)", "brug": "brug batteriet til huset", "solsalg_stop": "solsalg stoppet",
                 "saelg": f"sælg fra batteriet ned til {max(20, min(100, int(round(_int(soc, 80) / 5)) * 5))} %",
                 "solsalg_auto": "solsalg automatisk igen"}[tilstand]
        if tilstand not in ("ingen", "solsalg_auto"):
            tekst += f" til {dt_util.as_local(dt_util.parse_datetime(til)):%d/%m %H:%M}"
        await logbog(hass, {"name": "Wattlas", "entity_id": indstilling.eid(hass, TS), "message": _s(tekst)})
        try:  # reguler straks i stedet for at vente op til 30 sek. (bevidst forskel: findes scriptet ikke, logges det blot)
            await kontrol.kald(hass, "emhass_reguler")
        except HomeAssistantError as e:
            _LOGGER.warning("Wattlas: reguleringen efter tilsidesættelsen fejlede: %s", e)


async def systemtest(hass: HomeAssistant, vent_s: Any = 240) -> None:
    """script.wattlas_systemtest (eksperimentel): lad et par minutter fra nettet og brug så batteriet til huset – gennem den almindelige
    tilsidesættelse, så alle grænser gælder, og den udløber af sig selv. Svaret bygger på den målte batterieffekt."""
    soc, reserve, p0 = _s(tal(_st(hass, "sensor.emhass_m_battery_soc"), -1)), _s(tal(_st(hass, "number.wattlas_reserve"), 15)), _s(tal(_st(hass, BATT), 0))
    if not (_st(hass, "switch.emhass_styring_aktiv") == "on" and _st(hass, "switch.emhass_har_overtaget") == "on"):
        grund = "Wattlas styrer ikke batteriet (skyggedrift eller slået fra)"
    elif _st(hass, "binary_sensor.wattlas_tilsidesaettelse_aktiv") == "on":
        grund = "en tilsidesættelse er i gang – stop den først"
    elif _st(hass, "binary_sensor.emhass_ui_data_frisk") != "on" or _st(hass, "binary_sensor.emhass_styrekanal_ok") != "on":
        grund = "målinger eller styrekanal er ikke klar"
    elif not 20 <= soc <= 85 or soc < reserve + 10:
        grund = (f"batteriet skal stå mellem 20 og 85 % og mindst 10 % over reserven ({int(round(reserve))} %) – det står på "
                 f"{int(round(soc))} %")
    elif tal(_st(hass, "sensor.wattlas_elbil_effekt"), 0) > 100:
        grund = "elbilen lader – prøv igen bagefter"
    else:
        grund = ""
    if grund:
        await _tekst(hass, SYSTEMTEST, f"Ikke startet: {grund}"[:255])
        return
    batt = lambda: tal(_st(hass, BATT), 0)  # noqa: E731
    sek = float(vent_s)
    await _tekst(hass, SYSTEMTEST, f"Lader fra elnettet … ({dt_util.now():%H:%M})")
    try:
        await tilsidesaet(hass, "lad", 15, min(100, math.ceil(soc / 5) * 5 + 10))
        lad_ok = await _vent(hass, BATT, lambda _s_: batt() < -300, sek) and p0 > -300
        lad_w = int(round(batt()))
        await _tekst(hass, SYSTEMTEST, f"Bruger batteriet til huset … ({dt_util.now():%H:%M})")
        await tilsidesaet(hass, "brug", 15)
        brug_ok = await _vent(hass, BATT, lambda _s_: batt() > 300, sek)
        brug_w, hus_w = int(round(batt())), int(round(tal(_st(hass, "sensor.emhass_m_load_w_totalpower"), 0)))
    except BaseException:  # bevidst forskel: fejl eller afbrudt undervejs – stop tilsidesættelsen nu (scriptet ventede på udløbet) og vis det
        try:
            await tilsidesaet(hass, "ingen")
            await _tekst(hass, SYSTEMTEST, STOPPET)
        except Exception:  # noqa: BLE001 (den oprindelige fejl sendes videre; tilsidesættelsen udløber stadig af sig selv)
            _LOGGER.exception("Wattlas: systemtesten kunne ikke stoppe tilsidesættelsen – den udløber af sig selv")
        raise
    await tilsidesaet(hass, "ingen")
    lad = "Lader: OK" if lad_ok else "Lader: uafgjort – solen ladede allerede" if p0 <= -300 else f"Lader: NEJ ({lad_w} W efter 4 min)"
    brug = "Aflader: OK" if brug_ok else f"Aflader: uafgjort – huset brugte kun {hus_w} W" if hus_w < 400 else f"Aflader: NEJ ({brug_w} W efter 4 min)"
    await _tekst(hass, SYSTEMTEST, (f"{dt_util.now():%d/%m %H:%M} · {lad} · {brug}" + ("" if lad_ok and brug_ok else " · se Overvågning og styrekanalens log"))[:255])


def _enkelt(hass: HomeAssistant, navn: str, f, stille: bool = False):
    """mode: single – et kald, mens den kører, ignoreres (som scriptet: en advarsel i loggen, undtagen max_exceeded: silent)."""
    async def koer(call: ServiceCall) -> None:
        if hass.data.get(k := f"{DOMAIN}_koerer_{navn}"):
            if not stille:
                _LOGGER.warning("Wattlas: %s kører allerede", navn)
            return
        hass.data[k] = True
        try:
            await f(call)
        finally:
            hass.data[k] = False
    return koer


def opret(hass: HomeAssistant) -> None:
    """Tjenesterne (async def: en lambda ville blive kørt i en tråd). single = _enkelt, queued = en lås i funktionen."""
    async def _besked(call: ServiceCall) -> None:
        d = call.data
        await besked(hass, d.get("title", "Wattlas"), d.get("message", ""), d.get("data", {}), d.get("notification_id"))

    async def _testbesked(_call: ServiceCall) -> None:
        await send_besked(hass, "Solcellestyring – test", "Test af beskeder fra Home Assistant. Ingen inverterindstillinger er ændret.",
                          "emhass_ui_test")

    async def _diagnose(call: ServiceCall) -> None:
        await diagnose.gem(hass, *([call.data["cause"]] if "cause" in call.data else []))

    async def _anlaegstjek(_call: ServiceCall) -> None:  # 1.1.11: knappen "Tjek nu"
        await anlaegstjek.koer(hass)

    async def _nyt_niveau(_call: ServiceCall) -> None:  # … "Det er mit eget valg": hændelsen afsluttes, og der sammenlignes fra i dag
        await anlaegstjek.koer(hass, nyt=True)

    async def _hvadhvis(call: ServiceCall) -> None:
        await hvadhvis(hass, dict(call.data))

    async def _tilsidesaet(call: ServiceCall) -> None:
        await tilsidesaet(hass, call.data["tilstand"], call.data.get("minutter", 120), call.data.get("soc", 80))

    async def _reguler(_call: ServiceCall) -> None:  # kernens reguleringskørsel (single; også det gamle script.emhass_reguler kalder den før genstarten)
        await kontrol.koersel(hass, "emhass_reguler")()

    async def _selvforbrug(call: ServiceCall) -> None:  # tilbage til selvforbrug (nødstoppets plan for kanalerne uden direkte kald, mens kernen lever)
        await kontrol.kald(hass, "emhass_selvforbrug", **{k: call.data[k] for k in ("reserve_gemt", "aflad_gemt") if k in call.data})

    async def _historik(call: ServiceCall) -> dict:  # kortets daglige historik (før sql.query, som krævede HA's SQL-integration)
        return {"dage": await historik.hent_dage(hass, call.data["start"].isoformat())}

    async def _systemtest(call: ServiceCall) -> None:  # (vent_s kun i testene)
        await systemtest(hass, call.data.get("vent_s", 240))

    hass.services.async_register(DOMAIN, "besked", _besked)  # (intet skema: scriptet tog alt og skrev det som tekst)
    hass.services.async_register(DOMAIN, "testbesked", _enkelt(hass, "testbesked", _testbesked))
    hass.services.async_register(DOMAIN, "diagnose", _diagnose)
    hass.services.async_register(DOMAIN, "anlaegstjek", _anlaegstjek)
    hass.services.async_register(DOMAIN, "nyt_niveau", _nyt_niveau)
    hass.services.async_register(DOMAIN, "hvadhvis", _enkelt(hass, "hvadhvis", _hvadhvis))
    hass.services.async_register(DOMAIN, "tilsidesaet", _tilsidesaet,  # (en ukendt tilstand: intet sker – scriptet fejlede først i logbogen)
                                 schema=vol.Schema({vol.Required("tilstand"): vol.In(TILSTANDE)}, extra=vol.ALLOW_EXTRA))
    hass.services.async_register(DOMAIN, "reguler", _reguler)  # (kørslen er single: ét løb ad gangen)
    hass.services.async_register(DOMAIN, "selvforbrug", _selvforbrug, schema=vol.Schema(
        {vol.Optional("reserve_gemt"): vol.Coerce(float), vol.Optional("aflad_gemt"): vol.Coerce(float)}))
    hass.services.async_register(DOMAIN, "historik", _historik, schema=vol.Schema({vol.Required("start"): cv.date}),
                                 supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "systemtest", _enkelt(hass, "systemtest", _systemtest, stille=True),
                                 schema=vol.Schema({vol.Optional("vent_s"): vol.All(vol.Coerce(float), vol.Range(min=0, max=600))}))

    @callback
    def afbrudt(_hass: HomeAssistant) -> None:
        """En systemtest, der var i gang, da HA stoppede, er afbrudt (tilsidesættelsen udløber af sig selv) – før viste kortet det."""
        if not hass.data.get(f"{DOMAIN}_koerer_systemtest") and _st(hass, SYSTEMTEST).startswith(("Lader fra", "Bruger batteriet")):
            hass.async_create_task(_tekst(hass, SYSTEMTEST, AFBRUDT))
    async_at_started(hass, afbrudt)
