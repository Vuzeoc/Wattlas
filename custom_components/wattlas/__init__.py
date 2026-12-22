"""Wattlas – batteri- og solcellestyring med EMHASS.

Denne fil er en lille *stub* (omskrivningen fase 8, wattlas-src/port/NOEDSTOP_PYTHON.md): den indlæser resten af integrationen (kerne.py)
og overlever, hvis den fejler – fx en importfejl efter en opdatering. Så afspiller den *nødstoppets plan*: de kald, den levende kode hvert
minut har gemt her (noedstop_plan.py), som giver inverteren, forbrugerne og varmtvandet tilbage – uden at kende kanalen. Den er også
reguleringsvagten: lever koden, men har reguleringen stået stille i 3 minutter, sættes inverteren i selvforbrug.
Kun stabile Home Assistant-API'er her – og intet fra resten af integrationen. Hold filen lille: fejler den, er der intet nødstop.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
import time as tid  # ikke "time": platformen time.py overskriver det navn i pakken
from datetime import timedelta

from homeassistant.components import persistent_notification as pn
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)
DOMAIN = "wattlas"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_KERNE = f"{DOMAIN}_kerne"  # hass.data: resten af integrationen, når den er indlæst og sat op
NS = f"{DOMAIN}_noedstop"   # hass.data: nødstoppet (kernen gemmer planen og melder hver regulering her)
OVERTAGET = ("switch.emhass_har_overtaget", "input_boolean.emhass_har_overtaget")  # (integrationens – og den gamle hjælper, før genstarten efter en opdatering)
KLAR = ("switch.emhass_opstart_klar", "input_boolean.emhass_opstart_klar")
KOERSLER = f"{DOMAIN}_koersler"  # hass.data: kernens kørsler (kontrol.py) efter deres gamle scriptnavn
VAGT_S = 180      # reguleringen har ikke gennemført en runde i 3 min (som YAML-vagten før)
STRENG_S = 600    # de første 10 min skal programmernes tal være landet i inverteren; derefter tåles en utilgængelig enhed
SEND_PAUSE_S = 5  # mellem to MQTT-ordrer (SPF via Solar Assistant: én ad gangen – som kanalens SEND_PAUSE; audit 3/12 A2)
BLIND_N = 3       # så mange gange sendes kanalens "slip" i blinde (inverteren kan ikke læses): hver ordre slider på dens hukommelse
OPSAETNING = f"{DOMAIN}_opsaetning"  # hass.data: kopi af opsætningens data – HA sletter opsætningen, FØR async_remove_entry kaldes
# selvforbrugets vent gennem mellemleddene (planen uden gemt plan): hovedkontakten fra, og intet program står på netladning
TJEK_MELLEMLED = ("{{ is_state('switch.wattlas_netladning', 'off') "
                  + "".join(f"and (states('switch.emhass_netladning_p{i}') != 'on') " for i in range(1, 7)) + "}}")
DOED = {  # første gang stubben ser, at resten er død – straks, også når tilbageleveringen ikke lykkes (audit 4/12 B1)
    True: "Wattlas' integration kunne ikke indlæses og styrer ikke. Nødstoppet giver inverteren tilbage – denne besked skiftes ud, når det er sket. "
          "Står den her stadig om 15 minutter, så sæt selv inverteren i selvforbrug i inverterens app.",
    False: "Wattlas' integration kunne ikke indlæses og kører ikke. Wattlas styrede ikke inverteren, så den er ikke rørt."}
DOED_SLUT = " Se Indstillinger → System → Logfiler, og genstart Home Assistant, når fejlen er rettet."
LADER = (" Styrede Wattlas din elbil-lader, stopper nødstoppet den. Tjek den i laderens app, og sæt selv strømmen op igen, når Wattlas kører igen"
         " (Wattlas giver den ikke fri af sig selv bagefter).")
GIVET = ("Wattlas' integration kunne ikke indlæses, mens den styrede. Inverteren er sat i selvforbrug og givet tilbage, de fleksible forbrugere er "
         "slukket, og varmtvandet er sat tilbage. Se Indstillinger → System → Logfiler, og genstart Home Assistant, når fejlen er rettet.")


def opsaetning(hass: HomeAssistant) -> dict | None:
    """Opsætningens data (alle opslag i kanal, mellemled, målekilde, Sonnen og nødstoppets plan). Under en fjernelse har HA allerede slettet
    opsætningen – så kopien, til indstilling.fjern rydder den: inverteren skal gives tilbage gennem kanalen."""
    e = hass.config_entries.async_entries(DOMAIN)
    return dict(e[0].data) if e else hass.data.get(OPSAETNING)


async def sonnen_kald(hass: HomeAssistant, metode: str, sti: str, data: str | None = None) -> None:
    """Et kald til SonnenBatterie's lokale API (driftstilstand, setpoints) med adresse og token fra opsætningen. Her i stubben, så nødstoppet
    kan give batteriet tilbage, også når resten er død (Sonnen har ingen nedtælling). En fejl (intet svar, status >= 400) rejses."""
    import aiohttp
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    s = (opsaetning(hass) or {}).get("sonnen") or {}
    if not (s.get("host") and s.get("token")):
        raise HomeAssistantError("Sonnen: adresse og token mangler i opsætningen")
    hoved = {"Auth-Token": s["token"], **({"Content-Type": "application/x-www-form-urlencoded"} if data is not None else {})}
    try:
        async with async_get_clientsession(hass, verify_ssl=False).request(metode, s["host"] + sti, headers=hoved, data=data,
                                                                           timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status >= 400:
                raise HomeAssistantError(f"Sonnen svarede {r.status}")
    except (aiohttp.ClientError, TimeoutError) as x:
        raise HomeAssistantError(f"Sonnen svarer ikke: {x}") from x


def _r(hass: HomeAssistant, x, tolk: bool = True):
    """En skabelon i en plan regnes ved afspilningen (tal og tekster uden {{ }} som de er). Tjenestekaldenes data tolkes ikke (tolk=False):
    et valg som "1.50" skal blive tekst – tjenesternes skemaer gør selv tal til tal."""
    if isinstance(x, str) and "{{" in x:
        return Template(x, hass).async_render(parse_result=tolk)
    if isinstance(x, dict):
        return {k: _r(hass, v, tolk) for k, v in x.items()}
    return x


class Noedstop:
    """Planen (noedstop_plan.lav): {"overtaget", "inverter": [kald], "forbrugere": [kald], "varmtvand": [kald], "slip": [kald], "tjek", "tjek_mild",
    "blind"}; et kald er [domæne, tjeneste, data(, hvis(, hvis første gang))]. "blind": skabelon, sand når "slip" sendes uden at kunne læse inverteren (fund 3/5)."""

    def __init__(self, hass: HomeAssistant, lager: Store, plan: dict) -> None:
        self.hass, self.lager, self.plan = hass, lager, plan
        self.doed = False            # resten kunne ikke indlæses / sættes op
        self.doed_t: float | None = None
        self.runde_t = tid.monotonic()
        self.vagt_udloest = False    # én gang pr. stop
        self._naaet: set[str] = set()  # kald, der er nået frem siden sidste gennemførte runde (til da gælder deres "hvis første gang")
        self._koerer = False         # (en afspilning, der venter på en inverter, der ikke svarer, må ikke få en ny oven i)
        self._opgivet = False        # "slip" kan ikke bekræftes (blindt): beskeden er vist, og resten afspilles ikke mere (til kernen kører igen)
        self._fejlet = False         # vagtens seneste afspilning nåede ikke helt igennem (beskeden om det er vist)
        self._meldt = False          # beskeden "kører ikke" er vist (én gang, til kernen kører igen)

    # --- kaldes af den levende kode ---
    async def gem(self, plan: dict) -> None:
        self.plan = plan
        # (1.1.5, fundet i VM: kanalens styring er "restart" – afbrydes den midt i gemningen, stod planen kun i hukommelsen, og næste gem så
        # ingen forskel: disken beholdt en plan uden kanalens stop. Gemningen gøres færdig, også når kalderen afbrydes)
        await asyncio.shield(self.lager.async_save(plan))

    def runde(self) -> None:
        self.runde_t, self.vagt_udloest = tid.monotonic(), False
        self._fejlet = False
        self._naaet.clear()

    # --- nødstoppet ---
    def _on(self, navne: tuple[str, ...]) -> bool:
        """Et driftsflag (integrationens, gammelt): den gamle hjælper, mens den lever (de gamle pakker kører før genstarten – den nye kan stå
        forældet), ellers integrationens."""
        ny, gl = navne
        s = self.hass.states.get(gl)
        if s is not None and not s.attributes.get("restored") and s.state != "unavailable":
            return s.state == "on"
        return self.hass.states.is_state(ny, "on")

    def _overtaget(self) -> bool:
        return bool(self.plan.get("overtaget")) or self._on(OVERTAGET)

    def _start_koerer(self) -> bool:
        """Kernens start kører (kontrol.py – eller det gamle script.emhass_start før genstarten): reguleringen kommer bagefter."""
        s = self.hass.states.get("script.emhass_start")
        if s is not None and not s.attributes.get("restored") and s.state != "unavailable":
            return s.state != "off"
        return bool(getattr((self.hass.data.get(KOERSLER) or {}).get("script.emhass_start"), "koerer", True))

    def _kan(self, kald: list) -> bool:
        """Planens ubetingede kald findes (en plan gemt af en ældre version kan nævne et script, der ikke findes mere). Et kald med "hvis" må
        mangle – det springes over, når resten ikke kører (fx selvforbruget for kanalerne med styring i Python: dem slipper "slip")."""
        return all(len(r) > 1 or d == "wattlas_sonnen" or self.hass.services.has_service(d, t) for d, t, *r in kald)

    async def _afspil(self, *dele: str, kun: set[str] | None = None) -> bool:
        """Sand, når intet kald fejlede. kun: kun kaldene til disse entiteter. Et "slip"-kald uden "hvis" (kan ikke læses tilbage – Huaweis
        salgsloft) sendes, til det er gået igennem én gang: ellers hvert minut uden ende (fund 16/17). Mærket huskes i planen, til resten kører
        igen og gemmer en ny."""
        ok, sendt, mqtt = True, list(self.plan.get("sendt") or []), False
        for d in dele:
            for domaene, tjeneste, data, *hvis in self.plan.get(d) or []:
                noegle = json.dumps([domaene, tjeneste, data], sort_keys=True)
                maerke = noegle if d == "slip" and not hvis else None
                if maerke in sendt or (kun is not None and data.get("entity_id") not in kun):
                    continue
                try:
                    if hvis and not _r(self.hass, hvis[0 if noegle in self._naaet else -1]):
                        continue
                    if domaene == "wattlas_sonnen":  # (batteriets API direkte – ingen tjeneste: tjeneste = metode, data = {sti, data})
                        await sonnen_kald(self.hass, tjeneste, data["sti"], data.get("data"))
                        continue
                    if domaene == "mqtt" and mqtt:  # (for tæt på hinanden kan en ordre gå tabt – den sidste er net-ladestrømmen)
                        await asyncio.sleep(SEND_PAUSE_S)
                    # (laderens OCPP-transaktion skal være et tal – resten tolkes ikke)
                    await self.hass.services.async_call(domaene, tjeneste, _r(self.hass, data, tolk=d == "lader"), blocking=True)
                    self._naaet.add(noegle)
                    mqtt = mqtt or domaene == "mqtt"
                    if maerke:
                        sendt.append(maerke)
                except Exception:  # noqa: BLE001 (et fejlende kald må ikke stoppe resten af tilbageleveringen)
                    ok = False
                    _LOGGER.exception("Wattlas-nødstop: %s.%s fejlede", domaene, tjeneste)
        if len(sendt) != len(self.plan.get("sendt") or []):
            await self.gem({**self.plan, "sendt": sendt})
        return ok

    def _mangler(self) -> list[str]:
        """Forbrugere og varmtvand, der ikke svarer (utilgængelige: deres kald er sprunget over)."""
        return sorted({e for d in ("forbrugere", "varmtvand") for k in self.plan.get(d) or [] if isinstance(e := k[2].get("entity_id"), str)
                       and ((s := self.hass.states.get(e)) is None or s.state in ("unavailable", "unknown"))})

    async def _venter(self) -> None:
        """Forbrugere og varmtvand, der ikke svarede, da inverteren blev givet tilbage (eller opgivet), afspilles – kun de og vogtet af deres
        "hvis" – til de har svaret én gang (fund 15: et stik, der først svarer efter opstarten, blev ellers stående tændt uden styring)."""
        if not (v := self.plan.get("venter")):
            return
        klar = [e for e in v if e not in self._mangler()]
        if not klar:
            return
        await self._afspil("forbrugere", "varmtvand", kun=set(klar))
        rest = [e for e in v if e not in klar]
        await self.gem({**self.plan, "venter": rest})
        if not rest and self.plan.get("overtaget") is False:  # (nu er det sandt)
            self._besked(GIVET)

    async def _slip(self) -> bool:
        """Kanalens egen tilbagelevering ("slip"). Kan inverteren ikke læses (planens "blind" – fx Sonnens og SPF's målinger er Wattlas' egne og
        findes ikke, når resten er død), sendes den i blinde: højst BLIND_N gange (kun gennemførte tæller, husket i planen, til resten kører
        igen). Det kan ikke bekræftes – efter loftet (eller STRENG_S) beder beskeden dig kontrollere inverteren (aldrig "givet tilbage"),
        og der opgives: sand."""
        if not self.plan.get("slip"):
            return False
        try:
            blind = bool(_r(self.hass, self.plan.get("blind") or "{{ false }}"))
        except Exception:  # noqa: BLE001 (kan det ikke regnes, er det blindt)
            blind = True
        if not blind:
            await self._afspil("slip")
            return False
        n = self.plan.get("blind_n", 0)
        if n < BLIND_N and await self._afspil("slip"):
            n += 1
            await self.gem({**self.plan, "blind_n": n})
        if n < BLIND_N and not (self.doed_t is not None and tid.monotonic() - self.doed_t > STRENG_S):
            return False
        if not self._opgivet:
            self._opgivet = True
            self._besked("Wattlas' integration kunne ikke indlæses, mens den styrede. Ordren om at give batteriet/inverteren tilbage er sendt, "
                         "men Wattlas kan ikke læse batteriet/inverteren og ved ikke, om den er udført. Kontrollér batteriet/inverteren i dens "
                         "egen app (selvforbrug, ingen ladning fra nettet). Se Indstillinger → System → Logfiler, og genstart Home Assistant, "
                         "når fejlen er rettet.")
        return True

    def _tjek(self) -> bool:
        mild = self.doed_t is not None and tid.monotonic() - self.doed_t > STRENG_S
        try:  # kan tjekket ikke regnes, er inverteren ikke bevisligt givet tilbage: prøv igen om et minut
            return bool(_r(self.hass, self.plan.get("tjek_mild" if mild else "tjek") or "{{ false }}"))
        except Exception:  # noqa: BLE001
            return False

    async def minut(self, _nu=None) -> None:
        if self._koerer:
            return
        self._koerer = True
        try:
            await self._minut()
        finally:
            self._koerer = False

    def _gammel_regulering(self) -> bool:
        """Den gamle YAML-regulering (før 0.10.0) kører stadig – første opstart efter en opdatering, før anden genstart: den melder ingen runder."""
        from homeassistant.helpers import entity_registry as er
        eid = er.async_get(self.hass).async_get_entity_id("automation", "automation", "emhass_reguler_periodisk")
        return eid is not None and (s := self.hass.states.get(eid)) is not None and not s.attributes.get("restored")

    async def _minut(self) -> None:
        if self.doed:
            if not self._meldt:
                self._meldt = True
                lader = LADER if (opsaetning(self.hass) or {}).get("lader") else ""
                self._besked(DOED[bool(self._overtaget())] + lader + DOED_SLUT)
            await self._afspil("lader")  # elbil-laderen stoppes, uanset inverteren (den styres for sig – audit 4/12 C5)
            if not self._overtaget():  # (planens husket "overtaget": hjælperen kan være væk, når resten ikke kører)
                # men kanalens egen tilbagelevering kan mangle (fx slået fra lige før, eller netladning uden overtagelse): "slip" er vogtet
                await self._slip()
                await self._venter()
                return
            self.doed_t = self.doed_t or tid.monotonic()
            if self._opgivet:  # (blindt sendt og beskeden vist: forbrugere og varmtvand må ikke slukkes/sættes tilbage hvert minut for evigt)
                await self._slip()  # (et fejlet kald prøves stadig, til loftet)
                await self._venter()  # (kun dem, der endnu ikke har svaret)
                return
            if not self.plan.get("inverter") or not self._kan(self.plan["inverter"]):  # ingen (brugbar) plan – fx resten fejlede allerede ved den første opstart efter opdateringen
                if egen := await self._egen_plan():  # (Deye-familien: mellemleddene er integrationens – scriptet kan ikke skrive gennem dem)
                    self.plan = {**self.plan, **egen}
                elif self.hass.services.has_service("script", "emhass_selvforbrug"):
                    self.plan = {**self.plan, "inverter": [["script", "emhass_selvforbrug", {}]], "tjek": TJEK_MELLEMLED, "tjek_mild": TJEK_MELLEMLED}
                elif not self.plan.get("slip"):  # (har den gemte plan kanalens egen tilbagelevering, afspilles den alligevel)
                    self._besked("Wattlas kunne ikke indlæses, mens den styrede, og ved ikke, hvordan inverteren gives tilbage. "
                                 "Sæt inverteren i selvforbrug i dens egen app, og se Indstillinger → System → Logfiler.")
                    return
            mangler = self._mangler()  # (før kaldene: et stik, der kommer op imens, blev sprunget over og skal med i "venter")
            await self._afspil("forbrugere", "varmtvand")
            ok = await self._afspil("inverter")
            if await self._slip():  # (kanalerne med styring i Python – direkte til inverteren; blindt kan tjekket ikke holde)
                await self.gem({**self.plan, "venter": mangler})  # (opgivet: de, der ikke har svaret, afspilles videre, til de svarer)
            # (1.1.10: fejlede et kald, er visningen ikke et bevis – næste minut igen)
            if ok and self._tjek():  # først nu slipper kanalernes egne automationer (de læser "har overtaget")
                for e in OVERTAGET:  # (den gamle hjælper, mens de gamle pakker kører; integrationens er utilgængelig, når den er død)
                    if (s := self.hass.states.get(e)) is not None and s.state == "on":
                        try:
                            await self.hass.services.async_call(e.split(".")[0], "turn_off", {"entity_id": e}, blocking=True)
                        except Exception:  # noqa: BLE001
                            _LOGGER.exception("Wattlas-nødstop: %s kunne ikke slås fra", e)
                venter = mangler  # (svarer en forbruger/varmtvandet ikke endnu, afspilles den, til den svarer – og først da står det i beskeden)
                await self.gem({**self.plan, "overtaget": False, "venter": venter})
                self._besked(GIVET if not venter else
                             "Wattlas' integration kunne ikke indlæses, mens den styrede. Inverteren er sat i selvforbrug og givet tilbage. Disse "
                             f"fleksible forbrugere/varmtvandet svarer ikke endnu og slukkes/sættes tilbage, så snart de svarer: {', '.join(venter)}. "
                             "Se Indstillinger → System → Logfiler, og genstart Home Assistant, når fejlen er rettet.")
        elif (self._on(OVERTAGET)  # (resten kører: dens egen hjælper gælder, ikke en ældre plan)
              and not self.vagt_udloest and tid.monotonic() - self.runde_t > VAGT_S and self._on(KLAR)
              and not self._start_koerer() and not self._gammel_regulering()):
            self.vagt_udloest = True
            # (1.1.9: Wattlas styrer stadig – selvforbrug som før, ikke dine huskede værdier: dem får du, når Wattlas giver inverteren tilbage)
            ok = await self._afspil("inverter_vagt" if self.plan.get("inverter_vagt") else "inverter")
            # (1.1.10: gik et kald ikke igennem, er inverteren måske ikke i selvforbrug – prøv igen næste minut, og sig det, som det er)
            gentaget, self._fejlet, self.vagt_udloest = self._fejlet, not ok, ok
            if gentaget and not ok:  # (beskeden står allerede)
                return
            sat = "inverteren er sat i selvforbrug" if ok else "inverteren svarede ikke på alt, og der prøves igen hvert minut. Kontrollér den i dens egen app"
            pn.async_create(self.hass, f"Wattlas har ikke kunnet regulere batteriet i 3 minutter, så {sat}. Reguleringen "
                                       "tager over igen, når den virker. Er Wattlas lige opdateret, så genstart Home Assistant – ellers se "
                                       "Indstillinger → System → Logfiler.", "Wattlas regulerer ikke", "wattlas_reguleringsvagt")
            if self.hass.services.has_service(DOMAIN, "besked"):  # og på telefonen (venter ikke: beskeden må ikke holde vagten)
                self.hass.async_create_task(self.hass.services.async_call(DOMAIN, "besked", {
                    "title": "Wattlas regulerer ikke", "message": f"Reguleringen har stået stille i 3 minutter: {sat}. "
                    "Se Overvågning i Wattlas Styring.", "data": {"tag": "wattlas_reguleringsvagt", "group": "emhass", "url": "/wattlas-styring#overvaagning"}},
                    blocking=False))

    async def _egen_plan(self) -> dict | None:
        """Ingen gemt plan: for kanaler, hvis mellemled eller styring er integrationens (fase 7), regnes planen her ud fra opsætningen
        (noedstop_plan.egen_plan). Kan modulerne ikke indlæses (de fejler måske sammen med resten), None – så selvforbrugs-scriptet som før."""
        try:
            np_ = await self.hass.async_add_import_executor_job(importlib.import_module, ".noedstop_plan", __package__)
            return np_.egen_plan(self.hass, opsaetning(self.hass) or {})
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Wattlas-nødstop: planen kunne ikke regnes uden resten af integrationen")
            return None

    def _besked(self, tekst: str) -> None:
        pn.async_create(self.hass, tekst, "Wattlas kører ikke", "wattlas_noedstop")

    def start(self) -> None:
        async def startet(_hass) -> None:
            self.runde_t = tid.monotonic()  # (vagten tæller fra HA er startet)
            await self.minut()
            async_track_time_interval(self.hass, self.minut, timedelta(minutes=1))
        async_at_started(self.hass, startet)


def _indlaes_kerne():
    return importlib.import_module(".kerne", __package__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    lager = Store(hass, 1, NS)
    try:
        plan = await lager.async_load() or {}
    except Exception:  # noqa: BLE001 (ødelagt fil = ingen plan)
        plan = {}
    ns = hass.data[NS] = Noedstop(hass, lager, plan)
    try:
        kerne = await hass.async_add_import_executor_job(_indlaes_kerne)
        if await kerne.async_setup(hass, config):
            hass.data[_KERNE] = kerne
        else:
            _LOGGER.error("Wattlas kunne ikke sættes op – nødstoppet giver inverteren tilbage")
            ns.doed = True
    except Exception:  # noqa: BLE001 (alt, der stopper resten, skal give inverteren tilbage – stubben bliver stående)
        _LOGGER.exception("Wattlas kunne ikke indlæses – nødstoppet giver inverteren tilbage")
        ns.doed = True
    ns.start()  # først nu: kører HA allerede, afspilles der straks – og det skal ske med ns.doed sat
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ns = hass.data[NS]
    if (kerne := hass.data.get(_KERNE)) is None:
        return True  # (resten kunne ikke indlæses: intet at sætte op – nødstoppet tager sig af inverteren)
    try:
        if await kerne.async_setup_entry(hass, entry):
            ns._naaet.clear()
            ns.doed, ns.doed_t, ns._opgivet, ns._meldt = False, None, False, False  # (fx "Genindlæs" efter en forbigående fejl: kernen kører igen)
            return True
        _LOGGER.error("Wattlas' opsætning fejlede – nødstoppet giver inverteren tilbage")
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas kunne ikke sættes op – nødstoppet giver inverteren tilbage")
    ns.doed = True  # (en halvt opsat kerne: reguleringen og forbrugerne holder sig væk, se noedstop_plan.noedstop_aktiv)
    if hass.is_running:  # (ellers gør start-udløseren det, når HA er startet)
        hass.async_create_task(ns.minut())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if (kerne := hass.data.get(_KERNE)) is None:
        # deaktiveret med død kerne: efter en genstart er der intet nødstop – står "overtaget", siges det (audit 4/12 B4)
        if getattr(entry, "disabled_by", None) is not None and (ns := hass.data.get(NS)) is not None and ns._overtaget():
            from homeassistant.helpers import issue_registry as ir
            ir.async_create_issue(hass, DOMAIN, "deaktiveret_tjek", is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.ERROR,
                                  translation_key="deaktiveret_tjek")
        return True
    return await kerne.async_unload_entry(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    from homeassistant.helpers import issue_registry as ir
    # (audit 6/12: fandtes den gemte "tjek inverteren" – deaktiveret, mens inverteren ikke svarede – og er der intet nødstop (en deaktiveret
    # opsætning sættes ikke op efter en genstart), har ingen talt med inverteren siden: kvitteringen må ikke sige "sat til selvforbrug")
    tjek = ir.async_get(hass).async_get_issue(DOMAIN, "deaktiveret_tjek") is not None
    ir.async_delete_issue(hass, DOMAIN, "deaktiveret_tjek")  # (gemt ved deaktiveringen – også når kun stubben kører efter en genstart; audit B4)
    hass.data[OPSAETNING] = dict(entry.data)  # (kernen rydder den efter tilbageleveringen; er den død, prøver nødstoppet videre med den)
    if (kerne := hass.data.get(_KERNE)) is not None:
        await kerne.async_remove_entry(hass, entry)
        return
    if (ns := hass.data.get(NS)) is not None:  # resten kører ikke: giv alt tilbage med planen, før Wattlas forsvinder
        await ns.minut()
    # samme kvittering og oprydning som kernens fjernelse (audit 4/12 B4) – installeren bruger kun standardbiblioteket
    backup = None
    try:
        inst = await hass.async_add_import_executor_job(importlib.import_module, ".installer", __package__)
        backup = await hass.async_add_executor_job(inst.afinstaller, hass.config.config_dir)
    except Exception:  # noqa: BLE001 (fjernelsen gennemføres alligevel)
        _LOGGER.exception("Wattlas: filer fra en ældre version kunne ikke flyttes")
    for i in ("genstart", "opdatering_fejlede", "noegle_mangler", "priser_dobbelt", "tarif_fejl", "anden_styring",
              "styring_fra_nedgradering"):  # (som kerne.async_remove_entry)
        ir.async_delete_issue(hass, DOMAIN, i)
    tilbage = not tjek if ns is None else not ns._overtaget()
    ir.async_create_issue(hass, DOMAIN, "fjernet", is_fixable=True, is_persistent=False, severity=ir.IssueSeverity.WARNING if tilbage else ir.IssueSeverity.ERROR,
                          translation_key="fjernet" if tilbage else "fjernet_tjek",
                          translation_placeholders={"backup": f"\n\nFiler fra en ældre version er flyttet til `{backup}`." if backup else ""})
    # indstillingernes lager (som indstilling.fjern; audit B2) – også uden NS, og den levende Store tømmes, så den ikke skriver filen igen
    if (lager := hass.data.get(f"{DOMAIN}_indstillinger_lager")) is not None:
        lager[1].clear()
        await lager[0].async_remove()
    else:
        await Store(hass, 1, f"{DOMAIN}_indstillinger_vaerdier").async_remove()
    try:
        for n in ("haendelser", "haendelser_ulaeselig", "overvaagning", "lader_fase", "ai"):  # 1.1.11: historikken (som haendelser.fjern – kernen er død, så ingen skriver den igen)
            await Store(hass, 1, f"{DOMAIN}_{n}").async_remove()
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Wattlas: historikken kunne ikke slettes")
