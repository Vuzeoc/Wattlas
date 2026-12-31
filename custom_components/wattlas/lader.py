"""Styring af en elbil-lader gennem den integration, brugeren allerede har i Home Assistant.

Laderen kendes kun ved sine roller (status, effekt, til/fra, strøm); en oversætter pr. slags gør resten. Beslutningen og vagterne er rene tal i
lader_logik.py. Wattlas tror ikke på svaret fra en lader, kun på den effekt, den måler."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timedelta
from math import isfinite
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import lader_logik as logik
from .const import DOMAIN, FEJL_GRUND
from . import indstilling
from . import batterisalg, benzin, fasevagt, faseskift, kontrol, tjenester
from .strompris import Laeser

_LOGGER = logging.getLogger(__name__)
TRIN_S = 10
KALD_S = 20          # så længe må ét kald til laderen tage
IKKE_LADER_S = 180   # tager bilen ikke imod i så lang tid, holdes pause (fuld, sover eller venter på sin egen tidsplan)
PROEV_IGEN_S = 1800
AFVIST_N = 3  # (1.1.16) starter i træk, laderen ikke tog imod, før der holdes pause som "bilen tager ikke imod"
MAALER_S = 100       # så længe ventes der på en måling, der er nyere end ordren
SVAR_S = 8           # bilens reaktionstid
BIL_S = 30           # så længe skal strømmen have stået stille, før det tæller, hvad bilen tager
UDENFOR_S = 60       # så længe må laderen trække, uden at husets måling viser det
REGULER_S = 30       # "Bilen går forud": reguleringen sættes højst så ofte i gang (som dens eget ur – +10 A pr. kørsel)
LANGSOM_S = 900      # sky-ladere hæves højst hvert kvarter (sænkes altid straks)
PLAN_S = 720         # planens højeste alder
GENDAN_S = 900  # (18/12) en igangværende ladning gendannes efter en genstart, når den sidste melding er højst 15 min gammel
SKOEN_EKSTRA = 0.15  # (18/12) skønnet stopper ikke en bil, der tager strøm – men kun til det ladede er mere end skønnet + 15 % af bilens batteri
FASE_S = 120         # laderens egen måling pr. fase må højst være så gammel (OCPP melder typisk hvert 30.–60. s)
GAMMEL_S = 180       # (18/12) OCPP: effekten uændret i så lang tid = måske holdt op med at melde (set efter en genforbindelse: 12 min uden måling)
TAVS_S = 900         # (21/12) så længe uden livstegn = laderen svarer ikke (set live: OCPP stod på "Available" i 14 t uden ét heartbeat, ingen bilplan)
GENINDLAES_S, GENINDLAES_DOEGN = 3600, 3  # OCPP genindlæses højst én gang i timen og tre gange i døgnet; derefter kun besked
GENINDLAES = "switch.wattlas_lader_genindlaes"
FASESKIFT = "switch.wattlas_lader_faseskift"  # (1.1.15) én fase i solen – eksperimentel, fra som standard, kun Easee
BLINK_S = 15         # (20/12) OCPP: så længe skal "Available" have stået, før stikket regnes som taget ud (set ved genforbindelser: 2–8 s, mens bilen sad i)
AFGANG = "switch.wattlas_lader_afgang"  # slået fra: ingen frist, bilen lader, når det er billigst
WEEKEND, KLAR_WEEKEND = "switch.wattlas_lader_weekend", "time.wattlas_lader_klar_weekend"  # egen afgangstid lørdag og søndag
TUR = "switch.wattlas_lader_tur"  # "100 % til næste tur"
SKYGGE = "switch.wattlas_skygge"
TILSKUD, TILSKUD_MAKS_W = "number.wattlas_lader_tilskud_w", 22000.0  # Solladning: så meget må komme fra net/batteri (hjælperens max)
PROBLEMER = ("lader_stopper_ikke", "lader_over_graense", "lader_udenfor", "lader_svarer_ikke", "lader_ikke_proevet", "lader_tavs")
FRI = {"disconnected", "not_connected", "no_ev_connected", "unplugged", "available", "idle", "charger_free", "a_not_connected", "free", "ready", "locked", "a", "1"}  # Wallbox: Ready/Locked uden bil ("Locked, car connected" med)
MAAL_V = 230.0
FASER_L, FASER_T = ("L1", "L2", "L3"), ("state_inCurrentT2", "state_inCurrentT3", "state_inCurrentT4", "state_inCurrentT5")  # OCPP pr. fase, Easees klemmer
SOL_RO_S = 60        # (20/12) OCPP, solens overskud og det, bilen tager: så længe er bilen højst om at følge en ordre (målt 10–35 s før den tager strøm, så op i effekt)
SOL_FRISK_S = 120    # … og så gammelt må laderens tal højst være (den melder ca. hvert minut)
SOL_HUS_S = 30       # … og så længe kan husets måling være bagud efter en ordre
I_GANG = {"charging", "suspendedev", "suspendedevse"}
HVILER = {"available", "preparing", "finishing"}
FEJL = {"faulted", "error", "fault"}  # laderen melder selv en fejl (OCPP: Faulted, Wallbox: Error, Peblar: fault)
BENZIN_GRUND, PRIS_GRUND = "benzin er billigst", "elprisen mangler"
UDE_S = 180          # så længe skal bilens placering sige "ikke hjemme", før den tror på det (et hop i GPS'en nulstiller ellers det ladede)
VAEK_S = 300         # (1.1.18) så længe skal laderen have tiet, da bilen blev taget ud, før Wattlas tror mere på bilen end på laderen
SAMTIDIG_S = 1800     # (1.1.18) så langt må bilens eget "sat i" og laderens være fra hinanden (bilens tal er ofte forsinket), ellers sidder bilen et andet sted
BENZIN, KOEB, SALG = "number.wattlas_lader_benzinpris", "sensor.emhass_ui_koebspris", "sensor.emhass_ui_salgspris"
BIL_W = "number.wattlas_lader_bil_w_pr_a"
NOEGLE = f"{DOMAIN}_lader"  # hass.data: den kørende styring
FASE_LAGER = f"{DOMAIN}_lader_fase"  # (1.1.15) brugerens eget Easee-fasevalg, mens laderen står på én fase – gemt straks, så det overlever et strømsvigt
EGEN = f"{DOMAIN}_lader_efterladt"  # hass.data: laderen, en lukket styring efterlod (opsætning, egen strøm, stoppet?) – til den næste eller til fjernelse
# hass.data: laderen, prøven efterlod på 0 A ({"d", "egen", "efterladt"}): overtages kun af en styring af samme lader – aldrig givet fri af sig selv
# efter en afvist prøve (audit B3); "efterladt" (godkendt og gemt): "Slip laderen" giver den fri
PROEVE = f"{DOMAIN}_lader_proeve"


def _tal(s) -> float | None:
    try:
        v = float(s.state)
    except (AttributeError, TypeError, ValueError):
        return None
    return v if isfinite(v) else None


def kun_strom(d: dict) -> bool:
    """Laderen stoppes kun med 0 A (OCPP, Easee, et tal uden kontakt): giver Wattlas den strømmen tilbage, kan den starte igen uden fasevagt."""
    return d.get("slags") in ("ocpp", "easee") or d.get("slags") == "entiteter" and not (d.get("til_fra") or d.get("stop"))


class Entiteter:
    """Lader med almindelige entiteter: kontakt, knapper eller valg til start/stop, og evt. et tal til strømmen."""

    def __init__(self, hass: HomeAssistant, d: dict) -> None:
        self.hass, self.d, self.egen = hass, d, None  # egen = brugerens egen strøm, før Wattlas ændrede den

    async def _kald(self, domain: str, service: str, data: dict) -> None:
        if isinstance(e := data.get("entity_id"), str) and ((st := self.hass.states.get(e)) is None or st.state == "unavailable"):
            raise HomeAssistantError(f"{e} er ikke tilgængelig")  # HA springer den over uden fejl: kaldet ville tælle som udført (en knap står på "unknown")
        await asyncio.wait_for(self.hass.services.async_call(domain, service, data, blocking=True), KALD_S)

    async def _kontakt(self, til: bool) -> None:
        d = self.d
        if e := d.get("til_fra"):
            if e.startswith("select."):
                await self._kald("select", "select_option", {"entity_id": e, "option": d["til_valg" if til else "fra_valg"]})
            else:
                await self._kald("homeassistant", "turn_on" if til != bool(d.get("omvendt")) else "turn_off", {"entity_id": e})
        elif knap := d.get("start" if til else "stop"):
            await self._kald("button", "press", {"entity_id": knap})

    async def graense(self, a: int) -> None:
        if not (e := self.d.get("strom")):
            return
        nu = _tal(self.hass.states.get(e))
        if self.egen is None and nu:
            self.egen = nu  # shortcut: kun i hukommelsen; efter en genstart kendes brugerens egen strøm ikke
        await self._kald("number", "set_value", {"entity_id": e, "value": a})

    def _kan_stoppe(self) -> bool:
        return self.d.get("slags") in ("ocpp", "easee") or any(self.d.get(k) for k in ("til_fra", "stop", "strom"))  # (Easee arver lad(): stopper selv)

    async def lad(self, a: int, start: bool) -> None:
        if not self._kan_stoppe():  # (en ældre opsætning med kun en start-knap): aldrig start en lader, Wattlas ikke kan stoppe igen
            raise HomeAssistantError("laderen kan ikke stoppes: ingen kontakt, stop-knap eller strøm-tal")
        await self.graense(a)  # strømmen først, så den aldrig starter for højt
        if start:
            await self._kontakt(True)

    async def stop(self) -> None:
        if not any(self.d.get(k) for k in ("til_fra", "stop")):
            if not self._kan_stoppe():  # graense() uden tal sender intet: et tomt stop må aldrig tælle som udført
                raise HomeAssistantError("laderen kan ikke stoppes: ingen kontakt, stop-knap eller strøm-tal")
            await self.graense(0)  # opsætningen tillader det kun, når tallet kan sættes til 0
            return
        try:
            await self._kontakt(False)
        finally:  # accepteret er ikke udført: også strømmen ned til tallets laveste, så en lader, der ikke adlyder stop, ikke kører på fuld strøm
            if (e := self.d.get("strom")) and (s := self.hass.states.get(e)) is not None:
                await self.graense(int(max(0.0, float(s.attributes.get("min") or 0))))

    def ny_ladning(self) -> bool:
        """Har laderen selv begyndt en ladning, der ikke har fået Wattlas' grænse? (kun OCPP: grænsen gælder kun for én transaktion)"""
        return False

    async def slip(self) -> None:
        if self.egen is not None and self.d.get("strom"):
            await self._kald("number", "set_value", {"entity_id": self.d["strom"], "value": self.egen})
            self.egen = None


class Ocpp(Entiteter):
    """OCPP 1.6-J gennem HA's OCPP-integration. Strømmen og stoppet sendes som en profil for den igangværende transaktion (hele tal): mange ladere
    ignorerer en grænse i startbeskeden og kan ikke de faste grænser. Integrationens egen stop-kontakt (RemoteStop) bruges aldrig: den kan lade bilen
    fortsætte på 6 A, mens HA viser 0 W. Stop = 0 A på transaktionen."""

    def __init__(self, hass: HomeAssistant, d: dict) -> None:
        super().__init__(hass, d)
        self.tx = 0  # HA glemmer nummeret, når en transaktion meldes slut – laderen kan stadig lade på det

    def _status(self) -> str:
        s = self.hass.states.get(self.d.get("status") or "")
        return s.state.lower() if s else "charging"  # ingen status: nummeret alene afgør det

    def _transaktion(self) -> int:
        if nu := int(_tal(self.hass.states.get(self.d["transaktion"])) or 0):
            self.tx = nu
        return nu

    async def graense(self, a: int) -> None:
        self._transaktion()
        if not self.tx:
            raise HomeAssistantError("ingen transaktion")
        await self._kald("ocpp", "set_charge_rate", {"devid": self.d["devid"], "conn_id": 1, "custom_profile": {  # hele tal: 8.0 afvises af nogle
            "chargingProfileId": 1, "stackLevel": 0, "chargingProfilePurpose": "TxProfile", "chargingProfileKind": "Relative", "transactionId": self.tx,
            "chargingSchedule": {"chargingRateUnit": "A", "chargingSchedulePeriod": [{"startPeriod": 0, "limit": int(a)}]}}})

    async def lad(self, a: int, start: bool) -> None:
        foer = self._transaktion() or self.tx
        # i gang (eller kun pauset af en grænse på 0 A): så er grænsen nok. HA kan vise et gammelt nummer, derfor ses der også på status
        if start and not (self._transaktion() and self._status() in I_GANG):
            await self._kontakt(True)
            for _ in range(KALD_S * 4):  # grænsen skal være der, før bilen når op i strøm
                if (nu := self._transaktion()) and (nu != foer or self._status() in I_GANG):
                    break
                await asyncio.sleep(.25)
            else:
                raise HomeAssistantError("ingen ny transaktion")
        await self.graense(a)

    def ny_ladning(self) -> bool:
        nu = int(_tal(self.hass.states.get(self.d["transaktion"])) or 0)
        return bool(nu) and nu != self.tx and bool(self.d.get("status")) and self._status() in I_GANG  # (uden status: et gammelt nummer ved start er ikke en ny ladning)

    async def stop(self) -> None:
        nu = self._transaktion()
        if self.tx:
            try:
                await self.graense(0)
            except HomeAssistantError as e:
                # (20/12) er ladningen slut (stikket ude, eller bilen er færdig), afviser laderen en grænse på den gamle transaktion. Det er ikke et
                # stop, der mangler: ellers sendes det igen hvert 10. sekund. Nummeret huskes – begynder den at lade igen, sendes stop på det
                s = self.hass.states.get(self.d.get("status") or "")
                if nu or "rejected" not in f"{e} {e.translation_placeholders}".lower() or s is None or s.state.lower() not in HVILER or (dt_util.utcnow() - s.last_changed).total_seconds() < BLINK_S or ((w := self.hass.states.get(self.d["effekt"])) is not None and w.last_changed > s.last_changed):
                    raise  # (Fable-review 1.1.15 #3: effekten har ændret sig efter status – så lader bilen stadig)
        elif self.d.get("status") and self._status() == "charging":  # lader uden kendt transaktion (fx efter en genstart): ikke "stoppet" – prøv igen
            raise HomeAssistantError("ingen transaktion at stoppe")

    async def slip(self) -> None:
        if self._transaktion():  # en 0 A-grænse gælder resten af transaktionen: giv laderen dens strøm tilbage
            await self.graense(int(self.d.get("maks_a") or 16))


class Easee(Entiteter):
    """Kun den dynamiske grænse (flygtig): de andre gemmes i laderens flash og slides. Undtagen fasevalget, når brugeren har slået faseskift til
    (faseskift.py: højst seks skrivninger i døgnet)."""
    a: int | None = None  # den seneste grænse, der kom igennem
    VALG = {"single": "1_phase", "auto": "auto_phase", "three": "3_phase"}  # easee_hass: sensorens tilstand → tjenestens valg

    # brugerens eget fasevalg, mens Wattlas har sat laderen på én fase (gives tilbage). Gemmes straks i Wattlas' eget lager med laderens enhed
    # (FASE_LAGER): efter en genstart eller et strømsvigt står laderen stadig på én fase
    brugers: str | None = None

    def _enhedens(self, noegle: str):
        """Easee-integrationens entitet på laderens enhed (fx 'phase_mode', 'current'). Begge er slået fra som standard i integrationen."""
        reg = er.async_get(self.hass)
        for x in er.async_entries_for_device(reg, self.d.get("enhed") or "", include_disabled_entities=False):
            if x.platform == "easee" and x.translation_key == noegle:
                return self.hass.states.get(x.entity_id)
        return None

    def kan_skifte(self) -> bool:
        """Fasevalget kan læses (så det kan gives tilbage), og brugeren har ikke selv låst laderen til én fase."""
        s = self._enhedens("phase_mode")
        return bool(self.brugers) or s is not None and s.state in ("auto", "three")

    async def faser(self, en: bool) -> None:
        """Én fase, eller brugerens eget valg tilbage."""
        if en:
            if self.brugers is None:
                s = self._enhedens("phase_mode")
                if (v := self.VALG.get(getattr(s, "state", ""))) not in ("auto_phase", "3_phase"):
                    raise HomeAssistantError("Easee: fasevalget kan ikke læses – skifter ikke")
                await _gem_fase(self.hass, self.d.get("enhed"), v)  # før kaldet: kom det halvt igennem, gives det tilbage – også efter et strømsvigt
                self.brugers = v
            await self._kald("easee", "set_charger_phase_mode", {"device_id": self.d["enhed"], "phase_mode": "1_phase"})
        elif self.brugers:
            await self._kald("easee", "set_charger_phase_mode", {"device_id": self.d["enhed"], "phase_mode": self.brugers})
            self.brugers = None
            await _gem_fase(self.hass, self.d.get("enhed"), None)

    async def graense(self, a: int, stod_der: bool = False) -> None:
        try:
            await self._kald("easee", "set_charger_dynamic_limit", {"device_id": self.d["enhed"], "current": int(a)})
        except AttributeError as e:
            # easee_hass (2026.11) fejler sådan og sender intet, når HA allerede viser tallet (en lader, der ikke findes, giver 'NoneType'). HA's tal
            # kan være gammelt, så det er kun i orden ved start, stop, slip og en gentagelse (vagten ser på den målte effekt, om den virkede). En
            # ændring, der ikke blev sendt, er en fejl: _udfoer stopper så laderen
            if not stod_der or "'bool' object has no attribute 'set_dynamic_charger_current'" not in str(e):
                raise

    async def lad(self, a: int, start: bool) -> None:
        # pause er en grænse på 0 A, så et tal over 0 starter igen. Aldrig "resume": den nulstiller grænsen, og bilen ville lade på fuld strøm
        await self.graense(a, start or a == self.a)
        self.a = a

    async def stop(self) -> None:
        try:
            await self._kald("easee", "action_command", {"device_id": self.d["enhed"], "action_command": "pause"})
        finally:  # også 0 A, hvis "pause" accepteres uden at blive udført
            await self.graense(0, True)

    async def slip(self) -> None:
        await self.faser(False)  # brugerens fasevalg først: ellers kunne den starte på én fase med laderens fulde strøm
        await self.graense(32, True)  # tjenestens højeste: laderens egne faste grænser gælder så igen


SLAGS = {"entiteter": Entiteter, "ocpp": Ocpp, "easee": Easee}


class Styring:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.d, self.entry = hass, entry.data["lader"], entry
        self.hold_kan = entry.data.get("kanal") != "sonnen"  # Sonnen kan ikke holde batteriet
        self.lader = SLAGS[self.d["slags"]](hass, self.d)
        self.husk, self.vagt, self.laas = logik.Husk(), logik.Vagt(), asyncio.Lock()
        self.sendt: int | None = None       # det, laderen sidst fik besked om (None = Wattlas styrer den ikke)
        self.fejl, self.tom, self.pause, self.udenfor, self.uden_effekt = 0, None, None, None, None
        self.rest, self.foer, self.tilstand, self.meldt = 0.0, None, None, None
        self.har_ladet = False  # bilen har taget strøm, siden tilstanden blev valgt
        self.reguler_t = -REGULER_S  # sidst "Bilen går forud" satte reguleringen i gang
        self.tilsluttet_foer: bool | None = None
        self.af: list = []
        self.soc: tuple = (None, 0.0)  # bilens seneste procent og det, der var ladet, da den kom
        self.ude: float | None = None  # siden hvornår bilens placering har sagt "ikke hjemme"
        self.sat_i = None  # (1.1.18) laderens status (hvornår den kom), da din egen bil sidst sad i laderen hjemme
        self.fri_stik = None  # … og bilens eget stik (hvornår det skiftede), mens laderen var fri: står det stadig på "sat i", er bilens tal gamle
        self.fri = None  # … og hvornår laderen sidst var fri (None = ikke set, siden Home Assistant startede)
        self.vaek = None  # … og da bilen selv sagde "taget ud", uden at laderen meldte noget: bilen er kørt, til laderen melder nyt, eller bilen er hjemme igen
        self.priser: dict = {}  # den seneste kendte pris og hvornår
        self.pause_grund = ""
        self.lukket = False
        self.efterladt = False  # lukket med laderen stoppet, men ikke givet tilbage
        self.skylder_stop = False  # en ordre fejlede: stop skal sendes, til det kommer igennem
        self.sendt_nu, self.sendt_tid = -1e9, dt_util.utcnow()
        self.frist = None  # den seneste "klar kl."
        self.skygge = False  # det seneste trin var i skygge (intet sendt – husk.sat er kun det, Wattlas ville)
        self.bil_top = (0, 0, 0.0)  # ladningens højeste måling: (faser, A, W pr. A)
        self.en_fase_n = 0  # målinger i træk, hvor bilen lader på én fase (trefaset lader); fra 3 huskes det, til bilen kobles fra
        self.haevet = False  # den seneste ordre var en hævning (eller start): pladsen holdes, til laderen har målt (Fable-review 1.1.13 #2)
        self.ordre_w = None  # effekten, da den seneste ordre blev sendt: en OCPP-lader skal have målt noget andet, før bilen læres
        self.sidst_w = None  # den seneste effekt, der kunne læses
        self.udenfor_tid = None  # (væguret, da uret 'uden for målingen' startede)
        self.bil_tager: tuple | None = None  # (W pr. bestilt A, faser), da laderen sidst meldte noget, der passer til ordren (OCPP, kun til solen)
        self.foer_a = 0  # strømmen før den seneste ordre
        self.saenket_fra_w = None  # effekten, da den seneste ordre var en sænkning (None = ikke sænket)
        self.ny_venter = False  # fristen er passeret under en ladning i ét stræk: nulstil, når den er slut
        self.gendan = True  # første rigtige valg efter start: en igangværende ladning kan gendannes
        self.gammel_logget = False
        self.stik_kendt = False  # Wattlas kan se, om stikket er ude: en kendt slags status, eller den har vist det mindst én gang (huskes i meldingen)
        self.gendan_s0 = None  # meldingen fra før starten (None = ikke læst endnu, False = fandtes ikke)
        self.i_gang = False  # Auto har startet bilen: den lader videre til målet (natten 18/12: tre stop på ny plan, nød-grænsen og fristen)
        self.tog = False  # (1.1.16) bilen har taget strøm, siden Wattlas sidst gav den strøm (nulstilles, når Wattlas har sendt 0 A)
        self.holdt_op: str | None = None  # (1.1.16) bilen holdt op i dette trin: "tog" (efter at have taget strøm), "intet" (tog ingen) eller "afvist" (laderen startede ikke)
        self.naer = False  # (1.1.16) bilen holdt selv op nær målet én gang: får ét forsøg mere efter pausen, før den regnes som fuld (en pause er ikke fuld)
        self.fuld: tuple | None = None  # (1.1.16) bilen holdt op nær målet to gange: færdig (bilens procent og målet dengang). Til den tager strøm igen, kobles fra, målet hæves eller den melder langt under målet
        self.afvist = 0  # (1.1.16) starter i træk, laderen ikke tog imod (natten 24/12: 72 på seks timer). Efter AFVIST_N holdes pause som "bilen tager ikke imod"
        self.bil_maal: float | None = None  # målet i procent, når bilens procent kendes
        self.fase_e: str | None = None  # laderens egen strømmåling pr. fase (L1/L2/L3), fundet på laderens enhed
        self.hb: str | None | bool = None  # OCPP: laderens heartbeat-sensor (False = findes ikke)
        self.hb_sidst, self.hb_int = None, None  # heartbeatets seneste værdi + hvornår, og det målte interval (s)
        self.tavs_meldt = False  # beskeden om en tavs lader er sendt (én pr. gang)
        self.tavs_hb = None  # heartbeatets værdi, da laderen gik tavs: kun en ny værdi beviser, at den svarer igen
        self.tavs_grund: str | None = None
        self.tavs_st = None  # laderens status, da den gik tavs
        self.tavs_fra = 0.0  # hvornår den gik tavs (monotonic)
        self.genindlaest: list[float] = []  # hvornår OCPP sidst blev genindlæst
        self.fs = faseskift.Husk()  # (1.1.15) faseskift (laderen på én fase fra før en genstart: læses i første trin)

    # --- aflæsning ---
    def _v(self, e: str, std: float | None = None) -> float | None:
        v = _tal(self.hass.states.get(indstilling.eid(self.hass, e)))  # (driftsflagene: det gamle navn, mens de gamle pakker kører)
        return std if v is None else v

    def _ny_maaling(self, nu: float) -> bool:
        """Er laderens måling kommet efter den seneste ordre? Nogle melder kun hvert minut, og en gammel måling må ikke udløse vagten. Melder den
        slet ikke (kun ved ændring, og intet ændrer sig), bruges den alligevel efter MAALER_S."""
        if nu - self.sendt_nu >= MAALER_S:
            return True
        s = self.hass.states.get(self.d["effekt"])
        return s is not None and (s.last_reported - self.sendt_tid).total_seconds() >= SVAR_S

    def _maalt_efter_ordre(self, effekt) -> bool:
        """Har laderen meldt sin effekt efter den seneste ordre (+ bilens reaktionstid)? Uden MAALER_S-reserven i _ny_maaling. OCPP: et andet tal end
        ved ordren, ikke kun en melding – en genforbindelse skriver det gamle tal igen (20/12), og 1,7 kW fra 8 A ville ved 16 A ligne en bil, der
        tager det halve. Trækker bilen det samme før og efter ordren, læres den først, når tallet rører sig."""
        s, ocpp = self.hass.states.get(self.d["effekt"]), self.d["slags"] == "ocpp"
        if s is None or self.sendt_tid is None or ocpp and effekt == self.ordre_w:
            return False
        return ((s.last_changed if ocpp else s.last_reported) - self.sendt_tid).total_seconds() >= SVAR_S

    def _fulgt_med(self) -> bool:
        """OCPP: er laderens tal meldt, efter at bilen har haft tid til at følge ordren? Et tal midt i, at strømmen stiger, er for lavt (20/12).
        HA skriver det kun, når laderen melder. Andre ladere: som før."""
        s = self.hass.states.get(self.d["effekt"])
        return self.d["slags"] != "ocpp" or s is not None and self.sendt_tid is not None and (s.last_reported - self.sendt_tid).total_seconds() >= SOL_RO_S

    def _blink(self) -> bool:
        """OCPP: en genforbindelse melder "Available" i et par sekunder, mens bilen sidder i og lader (set live 18/12). Indtil det har stået i
        BLINK_S, er det ikke til at vide, om stikket er taget ud: ellers nulstilles det ladede, og "Lad nu" går til "Auto"."""
        s = self.hass.states.get(self.d.get("status") or "")
        return (self.d["slags"] == "ocpp" and self.tilsluttet_foer is not False and s is not None and s.state.lower() == "available"
                and (dt_util.utcnow() - s.last_changed).total_seconds() < BLINK_S)

    def _maaling_gammel(self) -> bool:
        """OCPP: effekten har ikke ændret sig i GAMMEL_S (set live 18/12: efter en genforbindelse kom det gamle tal igen, og så intet i 12 min, mens
        bilen ladede videre). Ændring, ikke melding: en ny genforbindelse skriver det gamle tal igen (ny last_reported, samme last_changed). En bil, der
        lader helt jævnt, ser også gammel ud – så holdes ordren kun, når ingen fase er over (ingen forskel, når bilen tager det bestilte)."""
        s = self.hass.states.get(self.d["effekt"])
        return self.d["slags"] == "ocpp" and s is not None and (dt_util.utcnow() - s.last_changed).total_seconds() > GAMMEL_S

    def _effekt(self) -> float | None:
        s = self.hass.states.get(self.d["effekt"])
        v = _tal(s)
        # OCPP: effekten meldes kun under ladning, og HA viser den sidste værdi videre bagefter. Siger laderen selv, at den ikke lader, er det 0 W
        st = self.hass.states.get(self.d.get("status") or "")
        if self._blink():
            return None  # ukendt: ordren holdes (0 W ville ligne, at huset bruger bilens strøm, og ordren faldt)
        if self.d["slags"] == "ocpp" and st is not None and st.state.lower() in HVILER:
            return 0.0
        # (1.1.12) … og ved fejl, når tallet ikke har rørt sig siden fejlen. Trækker den stadig, ændrer målingen sig, og så gælder den
        if self.d["slags"] == "ocpp" and v is not None and self.melder_fejl() and s.last_updated <= st.last_changed:
            return 0.0
        if v is None:
            return None
        return abs(v) * (1000 if s.attributes.get("unit_of_measurement") == "kW" else 1)  # abs: en omvendt strømtang må ikke ligne "står stille"

    def _tilsluttet(self) -> bool | None:
        if not (e := self.d.get("status")):
            return True  # ingen status: laderen finder selv ud af det
        s = self.hass.states.get(e)
        if s is None or s.state in ("unknown", "unavailable", ""):
            return None
        if self._blink():
            return self.tilsluttet_foer  # (None efter en genstart: ukendt)
        ja = s.state == "on" if e.startswith("binary_sensor.") else s.state.strip().lower().replace(" ", "_") not in FRI
        if not ja:
            self.sat_i, self.vaek, self.fri = None, None, dt_util.utcnow()
            self.fri_stik = getattr(self.hass.states.get(self.d.get("bil_stik") or ""), "last_changed", None)
        return ja and not self._koert(s)

    def _koert(self, s) -> bool:
        """(1.1.18) Laderen siger "sat i", men din bil er kørt. Set 28/12: laderen blev på "Finishing" i otte timer, efter at bilen var taget ud, så
        planen regnede med en tom bil, og Wattlas prøvede at starte den igen og igen. Kun med bilens eget stik (bil_stik), og kun når bilen sad i
        her, og laderen har tiet siden: melder den noget nyt, kan det være en anden bil. I tvivl gælder laderen – en bil må ikke stå uden strøm.
        shortcut: huskes ikke over en genstart (så gælder laderen igen); gem den i meldingen som stik_kendt, hvis det bliver et problem."""
        stik = self.hass.states.get(self.d.get("bil_stik") or "")
        if stik is None:
            return False
        hjem = getattr(self.hass.states.get(self.d.get("bil_hjem") or ""), "state", "unknown")
        if stik.state == "on" and hjem in ("home", "unknown", "unavailable"):
            if hjem == "home" and stik.last_changed != self.fri_stik and (  # (uden placering kan stikket sidde på arbejdet; hjemme kan det sidde i et andet stik)
                    self.sat_i or self.fri is None or abs((stik.last_changed - self.fri).total_seconds()) < SAMTIDIG_S):
                self.sat_i = s.last_changed
            self.vaek = None
        elif (stik.state == "off" and hjem not in ("home", "unknown", "unavailable") and self.sat_i == s.last_changed and (stik.last_changed - s.last_changed).total_seconds() >= VAEK_S
                and (w := self._effekt()) is not None and w <= logik.TOMGANG_W):
            self.vaek = s.last_changed
        elif self.vaek and (self._effekt() or 0) > logik.TOMGANG_W:
            self.sat_i = self.vaek = None  # laderen giver strøm: der sidder en bil i
        return self.vaek == s.last_changed

    def _faser_maalt(self, effekt) -> int | None:
        """Antal faser, laderen selv måler strøm på (over 1 A), mens bilen lader. None = laderen melder ikke pr. fase, eller målingen er gammel.
        Findes på laderens enhed: en strømmåling med egenskaberne L1, L2 og L3 (OCPP's MeterValues pr. fase), eller Easees "Strøm" med strømmen i
        laderens fire klemmer (1.1.15: T2–T5 – faserne og nul; en enfaset bil viser strøm i to af dem: fasen og nul, eller to faser i et IT-net)."""
        if effekt is None or effekt <= logik.TOMGANG_W:
            return None
        if self.fase_e is None:
            reg, e = er.async_get(self.hass), None
            if (eff := reg.async_get(self.d["effekt"])) is not None and eff.device_id:
                # (Fable-audit 1.1.13 #10) OCPP har flere strømmålinger; den, laderen trækker (Current Import), foretrækkes
                for x in sorted(er.async_entries_for_device(reg, eff.device_id), key=lambda x: not x.entity_id.endswith("current_import")):
                    s = self.hass.states.get(x.entity_id)
                    if s is not None and s.attributes.get("unit_of_measurement") == "A" and (all(k in s.attributes for k in FASER_L)
                                                                                             or all(k in s.attributes for k in FASER_T)):
                        e = x.entity_id
                        break
            self.fase_e = e  # (kun et fund huskes: findes målingen endnu ikke, ledes der igen)
        s = self.hass.states.get(self.fase_e) if self.fase_e else None
        if s is None or (dt_util.utcnow() - s.last_reported).total_seconds() > FASE_S:
            return None
        klemmer = all(k in s.attributes for k in FASER_T)
        try:
            a = [float(s.attributes[k]) for k in (FASER_T if klemmer else FASER_L)]
        except (KeyError, TypeError, ValueError):
            return None
        if not all(isfinite(x) and x >= 0 for x in a):
            return None
        n = sum(x > 1 for x in a)
        if klemmer:  # (nul-lederen bærer en enfaset bils strøm igen: kun den største tæller da)
            n = 3 if n >= 3 else 1 if n == 2 else 0
            a = sorted(a)[-3:] if n == 3 else [max(a)]
        # kun en måling, der passer med laderens effekt (±25 %): en lader, der kun melder L1, eller et forkert tal må ikke give en trefaset bil én fases plads
        if abs(sum(a) * MAAL_V - effekt) > 0.25 * effekt:
            return None
        return n if n in (1, 3) else None

    def melder_fejl(self) -> bool:
        s = self.hass.states.get(self.d.get("status") or "")
        return s is not None and s.state.strip().lower() in FEJL

    def _tavs(self, tilsluttet) -> str | None:
        """(21/12) Svarer laderen ikke? Grunden i ord, ellers None. Kun en besked (og for OCPP en genindlæsning): ordren røres ikke herfra.
        OCPP: intet heartbeat, ingen ny status og ingen ny effekt i TAVS_S (eller 3 × det målte interval). Alle: status eller effekt utilgængelig
        i TAVS_S. Og med bilens eget stik: bilen siger "sat i" og er hjemme, mens laderen i TAVS_S har sagt "intet stik"."""
        tid, st, eff = dt_util.utcnow(), self.hass.states.get(self.d.get("status") or ""), self.hass.states.get(self.d["effekt"])
        gl = lambda t: t is not None and (tid - t).total_seconds() > TAVS_S  # noqa: E731
        if any(s is not None and s.state == "unavailable" and gl(s.last_changed) for s in (st, eff)):  # (ikke "unknown": en hvilende lader kan stå sådan)
            return "utilgængelig"
        if self.d["slags"] == "ocpp":
            if self.hb is None:  # HA's OCPP har en heartbeat-sensor på laderens enhed (stikkets tal kan ligge på en underenhed: så dens overordnede)
                reg = er.async_get(self.hass)
                dev = getattr(reg.async_get(self.d["effekt"]), "device_id", None)
                devs = [dev, getattr(dr.async_get(self.hass).async_get(dev or ""), "via_device_id", None)]
                self.hb = next((x.entity_id for d in devs if d for x in er.async_entries_for_device(reg, d) if x.entity_id.endswith("_heartbeat")), False)
            hb = self.hass.states.get(self.hb) if self.hb else None
            if hb is not None and hb.state not in ("unavailable", "unknown"):
                if self.hb_sidst is None or hb.state != self.hb_sidst[0]:  # en ny værdi (en genindlæsning skriver den gamle igen: tæller ikke)
                    if self.hb_sidst is not None:
                        self.hb_int = (hb.last_changed - self.hb_sidst[1]).total_seconds()
                    self.hb_sidst = (hb.state, hb.last_changed)
                # først når intervallet er set: en lader med et langt interval må ikke ligne en tavs
                liv = max(t for t in (hb.last_changed, st and st.last_changed, eff and eff.last_reported) if t is not None)
                if self.hb_int and (tid - liv).total_seconds() > max(TAVS_S, 3 * self.hb_int):
                    return "intet livstegn"
        stik, hjem = (self.hass.states.get(self.d.get(k) or "") for k in ("bil_stik", "bil_hjem"))
        bil_i = stik is not None and stik.state == "on" and (hjem is None or hjem.state == "home")
        if tilsluttet is False and bil_i and gl(stik.last_changed) and st is not None and gl(st.last_changed):
            return "bilen sat i"
        # tavs før: en genindlæsning skriver de gamle værdier igen (nyt last_changed) – det må ikke ligne, at laderen svarer. Svaret er pr. grund:
        # et nyt heartbeat eller en ny status · ingen rolle utilgængelig · en ny status eller en bil, der ikke længere er sat i hjemme
        g, ny_st = self.tavs_grund, st is not None and st.state not in ("unavailable", "unknown") and st.state != self.tavs_st  # (en genindlæsning viser kort "unavailable")
        if g is not None and not {"intet livstegn": ny_st or self.hb_sidst is not None and self.hb_sidst[0] != self.tavs_hb,
                                  "utilgængelig": all(s is None or s.state != "unavailable" for s in (st, eff)),
                                  "bilen sat i": ny_st or not bil_i}.get(g, True):
            return g
        return None

    async def _vagt_tavs(self, nu: float, grund: str | None) -> None:
        """Laderen er tavs: OCPP genindlæses (højst hver time, 3 gange i døgnet), ellers – eller når det ikke hjalp – får brugeren besked. Svarer
        den igen, fjernes reparationen, og en sendt besked følges af "svarer igen". Aldrig i skygge eller "fra": så er laderen brugerens."""
        if grund is not None and self.tavs_grund is None:
            self.tavs_hb = self.hb_sidst[0] if self.hb_sidst else None
            self.tavs_st = getattr(self.hass.states.get(self.d.get("status") or ""), "state", None)
            self.tavs_fra = nu
        self.tavs_grund = grund
        if grund is None:
            if self.tavs_meldt:
                self.tavs_meldt = False
                ir.async_delete_issue(self.hass, DOMAIN, "lader_tavs")
                self.hass.async_create_task(tjenester.send_besked(self.hass, "Elbil-laderen svarer igen", "Wattlas styrer den igen.", "wattlas_lader_tavs"))
            return
        self.genindlaest = [t for t in self.genindlaest if nu - t < 86400]
        if (self.d["slags"] == "ocpp" and not self.skygge and self.tilstand != "fra" and self.hass.states.is_state(GENINDLAES, "on")
                and len(self.genindlaest) < GENINDLAES_DOEGN and (not self.genindlaest or nu - self.genindlaest[-1] >= GENINDLAES_S)
                and (r := er.async_get(self.hass).async_get(self.d["effekt"])) is not None and r.config_entry_id):
            self.genindlaest.append(nu)
            _LOGGER.warning("Wattlas: elbil-laderen svarer ikke (%s) – OCPP genindlæses", grund)
            self.hass.async_create_task(self.hass.config_entries.async_reload(r.config_entry_id))
            return  # (beskeden kommer, hvis den stadig er tavs, når der ikke må genindlæses igen)
        if not self.tavs_meldt and (not self.genindlaest or nu - self.genindlaest[-1] >= TAVS_S):  # (efter en genindlæsning: 15 min til at komme igen)
            self.tavs_meldt = True
            ir.async_create_issue(self.hass, DOMAIN, "lader_tavs", is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.WARNING,
                                  translation_key="lader_tavs")
            tekst = {"bilen sat i": "Bilen siger, den er sat i, men laderen siger, at der ikke er noget stik."}.get(
                grund, "Laderen har ikke meldt noget i over 15 minutter.") + " Wattlas kan ikke styre den, før den svarer igen."
            if any(t >= self.tavs_fra for t in self.genindlaest):  # (kun i denne tavshed: en tidligere genindlæsning kan have hjulpet)
                tekst += " Wattlas har genindlæst laderens integration uden held."
            self.hass.async_create_task(tjenester.send_besked(self.hass, "Elbil-laderen svarer ikke", tekst, "wattlas_lader_tavs"))

    def _plads(self, egen: float, antal: int, egen_l: float = 0.0) -> tuple[float | None, bool, float]:
        """(plads pr. fase, over hovedsikringen, spænding). egen: laderens strøm i husets måling (CT'en); egen_l: laderens egen måling."""
        if not self.hass.states.is_state("binary_sensor.emhass_ui_data_frisk", "on") or fasevagt.frossen(Laeser(self.hass)):  # (1.1.5: står stille)
            return None, False, MAAL_V
        w, v = [self._v(e) for e in fasevagt.CT], [self._v(e) for e in fasevagt.V]
        g, loft = self._v("number.wattlas_fase_graense_a"), self._v("number.wattlas_import_graense_w")
        rum = logik.plads(w, v, g, self._v("sensor.emhass_m_grid_out_total_power"), loft, egen, antal)
        if rum is None:
            return None, False, MAAL_V
        sikring = max(self._v("number.wattlas_sikring_a", 0), g)
        over = any(p > sikring * u for p, u in zip(w, v))
        if m := fasevagt.maaler_a(Laeser(self.hass)):  # elmåleren ved hovedsikringen ser også laderen – den kan kun give mindre plads (aldrig mere)
            rum = min(rum, min(g - a for a in m.values()) + egen_l / (antal * max(v)))
            over = over or any(a > sikring for a in m.values())
        return rum, over, max(v)

    def _plan(self) -> bool:
        s = self.hass.states.get("sensor.wattlas_lader_plan")
        return (_tal(s) or 0) > 50 and (dt_util.utcnow() - s.last_reported).total_seconds() < PLAN_S \
            and not self.hass.states.is_state("binary_sensor.emhass_ui_planfejl", "on")

    def _pris(self, e: str, nu: float) -> float | None:
        """Prisen lige nu. Et kort udfald (som husets målinger: højst to minutter) bruger den seneste: ellers stopper og starter bilen."""
        if (v := self._v(e)) is not None:
            self.priser[e] = (v, nu)
        v, t = self.priser.get(e, (None, nu))
        return v if nu - t < logik.VENT_DATA_S else None

    def _bil(self, tilsluttet, ladet: float) -> tuple[float | None, float | None, float | None]:
        """(bilens procent, kWh der mangler til målet, kWh der mangler til solens grænse). Kun når bilen er i HA og sidder i laderen – ellers
        None, og så gælder det valgte antal kWh (og solen lader, til bilen selv stopper)."""
        d = self.d
        v = self._v(d.get("bil_soc") or "")
        # en gæst i laderen er ikke brugerens bil. Stikket alene er ikke nok (1.1.12): det er også "on", når bilen lader på arbejdet
        stik, hjem = (getattr(self.hass.states.get(d[k]), "state", "unknown") if d.get(k) else skal for k, skal in (("bil_stik", "on"), ("bil_hjem", "home")))
        self.ude = None if hjem in ("home", "unknown", "unavailable") else monotonic() if self.ude is None else self.ude
        # bevisligt ude: stikket er taget ud, eller placeringen har sagt det i UDE_S
        if tilsluttet is False or stik not in ("on", "unknown", "unavailable") or self.ude is not None and monotonic() - self.ude >= UDE_S or not d.get("bil_kwh"):
            self.soc, self.fuld, self.naer = (None, 0.0), None, False  # (1.1.16: også bilens eget stik og placeringen slipper "fuld")
            return None, None, None
        if tilsluttet and stik == "on" and hjem == "home" and v is not None and 0 <= v <= 100 and self.soc[0] != v:
            self.soc = (v, ladet)
        if (v := self.soc[0]) is None:  # (et udfald: den seneste procent + det ladede gælder. Uden den ville en færdig bil lade igen efter kWh)
            return None, None, None
        # "100 % til næste tur" løfter målet, til bilen kobles fra. Solen må lade op til sin egen grænse, dog aldrig under målet
        maal = 100.0 if self.hass.states.is_state(indstilling.eid(self.hass, TUR), "on") else self._v("number.wattlas_lader_maal", 80.0)
        sol = max(maal, self._v("number.wattlas_lader_sol_maal", 100.0))
        self.bil_maal = maal
        kwh, siden = float(d["bil_kwh"]), ladet - self.soc[1]
        return v, logik.bil_rest(v, maal, kwh, siden), logik.bil_rest(v, sol, kwh, siden)

    def _bil_sol(self, effekt, antal: int, antal_e: int, volt: float, egen: float, hus: float) -> tuple[float, int]:
        """(bilens effekt i husets forbrug, faserne) til solens overskud. Husets måling viser bilens strøm med det samme, en OCPP-lader først ved næste
        melding (ca. hvert minut) – eller slet ikke efter en genforbindelse. Med det gamle tal svingede ordren op og ned (20/12). Er laderens tal fra før
        ordren eller gammelt, regnes der med det, bilen sidst tog pr. bestilt ampere i denne ladning (ellers fuld strøm på alle faser). Samme tal som
        ved ordren er heller ikke en måling: en genforbindelse skriver det gamle igen. Kun til solen: pladsen på faserne og vagten bruger det aldrig.
        *Forventet ladeeffekt* bruges ikke her (Fable-review/-audit 1.1.15): det er W pr. A ved fuld ordre og passer ikke på en bil med egen grænse."""
        s = self.hass.states.get(self.d["effekt"])
        if self.d["slags"] != "ocpp" or not self.sendt or not self.d.get("inde") or s is None:
            return egen, antal_e
        if effekt is not None and effekt != self.ordre_w and self._fulgt_med() and (dt_util.utcnow() - s.last_reported).total_seconds() < SOL_FRISK_S:
            effekt = min(effekt, self.sendt * antal_e * volt)  # (Fable-audit 1.1.15 #3) et genskrevet tal fra før en sænkning er mere, end ordren kan give
            if effekt > logik.TOMGANG_W:
                self.bil_tager = (effekt / self.sendt, antal_e)
            return min(egen, effekt), antal_e
        w, faser = self.bil_tager or (antal * volt, antal)
        # lige efter en sænkning viser huset stadig den gamle strøm: ellers ligner det mindre sol, og der sænkes for langt. (En hævning kræver VENT_OP_S)
        a = max(self.foer_a, self.sendt) if monotonic() - self.sendt_nu < SOL_HUS_S else self.sendt
        return min(w * a, hus), faser  # aldrig mere end hele husets forbrug: så er bilen holdt op

    async def _maal_bil(self, nu: float, antal: int, effekt, ny_ladning: bool, soc) -> float | None:
        """Den forventede ladeeffekt pr. ampere (W), på en trefaset lader: skrevet af brugeren eller målt, og husket til næste ladning. None = som laderen.
        Kun til ladetiden og planen – strømmen, pladsen på faserne og vagten bruger det aldrig, så en gæst får altid laderens fulde strøm."""
        if ny_ladning:
            self.bil_top = (0, 0, 0.0)
        if antal == 1 or self.d.get("bil_soc") and soc is None:  # … en gæst: din bils tal bruges og ændres ikke
            return None
        husket = self._v(BIL_W, 0.0)
        # (Fable-audit 1.1.13 #2) kun en måling, laderen har meldt efter ordren – ikke MAALER_S-reserven i _ny_maaling – og efter en sænkning
        # først, når effekten er faldet: en lader, der følger langsomt, melder ellers den gamle effekt / den nye ordre = for høj effekt pr. A. (#7) Grænsen er 1100 W (som planen), ikke
        # 75 % af én fase pr. A: en enfaset 16 A-bil på en 32 A-lader tager ca. 115 W pr. bestilt A
        if (self.sendt and effekt and effekt >= 1100 and nu - self.sendt_nu >= BIL_S and self._maalt_efter_ordre(effekt) and self._fulgt_med() and (soc is None or soc < 90)
                and (self.saenket_fra_w is None or effekt < 0.9 * self.saenket_fra_w)):
            w = effekt / self.sendt
            # det højeste gælder: mod fuldt batteri tager bilen mindre
            self.bil_top = max(self.bil_top, (round(w / MAAL_V), self.sendt, w))
            ny = min(round(self.bil_top[2]), antal * MAAL_V)  # (#1) aldrig over laderens egen strøm pr. A – og indstillingens grænse (1000)
            if abs(ny - husket) > 0.05 * husket:
                try:
                    await indstilling.saet(self.hass, BIL_W, ny)
                    husket = ny
                except Exception as e:  # noqa: BLE001 – (#1) et tal, der ikke kan gemmes, må aldrig standse ordren, vagten eller Stop
                    _LOGGER.warning("Wattlas: forventet ladeeffekt %s W pr. A kunne ikke gemmes: %s", ny, e)
        return min(husket, antal * MAAL_V) or None

    def _timer(self) -> tuple[float, str, bool]:
        """Timer til "klar kl.", klokkeslættet, og om fristen lige er passeret (så begynder en ny periode)."""
        s = self.hass.states.get(indstilling.eid(self.hass, "time.wattlas_lader_klar"))
        t = dt_util.parse_time(s.state) if s else None
        if t is None:
            return 24.0, "", False
        w = self.hass.states.get(KLAR_WEEKEND) if getattr(self.hass.states.get(WEEKEND), "state", "") == "on" else None
        tw = (dt_util.parse_time(w.state) if w else None) or t  # (kan weekendens tid ikke læses, gælder den almindelige)
        nu = dt_util.now()

        def frist(dage: int, fra=nu):
            d = fra.date() + timedelta(days=dage)
            k = tw if d.weekday() >= 5 else t
            return datetime(d.year, d.month, d.day, k.hour, k.minute, tzinfo=nu.tzinfo)
        dl = frist(0) if frist(0) > nu else frist(1)
        if self.frist is None:  # efter en genstart: sidste melding før den seneste frist = HA var nede, da fristen passerede
            s0 = self.hass.states.get("sensor.wattlas_lader")
            sidst = dt_util.parse_datetime(str(s0.attributes.get("tid"))) if s0 is not None else None
            passeret = sidst is not None and sidst < frist(-1, dl)
        else:
            passeret = nu >= self.frist
        self.frist = dl
        return (dl.timestamp() - nu.timestamp()) / 3600, dl.strftime("%H:%M"), passeret  # timestamp: rigtige timer, også ved sommertid

    # --- kørsel ---
    async def trin(self, _nu=None) -> None:
        if self.laas.locked() or self.lukket:  # en langsom lader: ét kald ad gangen. Lukket: aldrig igen
            return
        from .noedstop_plan import noedstop_aktiv
        if noedstop_aktiv(self.hass):  # en halvt opsat kerne: nødstoppet har stoppet laderen – den startes ikke igen imod det (audit 4/12 C5)
            return
        async with self.laas:
            try:
                await self._trin()
            except Exception:  # en fejl her må ikke stoppe vagten næste gang
                _LOGGER.exception("Wattlas: elbil-lader")

    async def _trin(self) -> None:
        nu = monotonic()
        # (indstilling.eid: i vinduet før anden genstart efter en opdatering gælder den gamle hjælper – kortet og egne automationer skriver den; audit B6)
        sel = self.hass.states.get(indstilling.eid(self.hass, "select.wattlas_lader_tilstand"))
        tilstand = getattr(sel, "state", "fra")
        if tilstand != self.tilstand:
            self.pause = self.tom = None
            # efter en genstart: en igangværende ladning i Auto fortsætter (den sidste melding før genstarten). Ellers starter et skift forfra
            # (Fable-audit 1.1.13 #9) meldingen fra før genstarten huskes første gang: mangler valget i første trin, har Wattlas' egen melding
            # ellers overskrevet den, når valget kommer
            if self.gendan_s0 is None:
                self.gendan_s0 = self.hass.states.get("sensor.wattlas_lader") or False
                self.stik_kendt = bool(self.gendan_s0) and self.gendan_s0.attributes.get("stik_kendt") is True
                if isinstance(self.lader, Easee) and (b := await _husket_fase(self.hass, self.d.get("enhed"))):
                    self.lader.brugers, self.fs.en = b, True  # (1.1.15) laderen står stadig på én fase fra før genstarten
            s0 = (self.gendan_s0 or None) if self.gendan else None
            t0 = dt_util.parse_datetime(str(s0.attributes.get("tid"))) if s0 is not None else None
            self.i_gang = (tilstand == "klar" and s0 is not None and s0.attributes.get("i_gang") is True and t0 is not None
                           and (dt_util.utcnow() - t0).total_seconds() <= GENDAN_S)
            self.ny_venter = self.ny_venter or (self.i_gang and s0.attributes.get("ny_venter") is True)  # (Fable-review 1.1.13 #8)
            self.gendan = self.gendan and (sel is None or sel.state in ("unknown", "unavailable"))  # (valget er ikke gendannet endnu)
            self.tilstand, self.har_ladet = tilstand, False
            if tilstand == "lad_nu":
                self.sat_i = self.vaek = None  # brugerens eget valg: laderens ord gælder (en gæst)
        effekt, tilsluttet = self._effekt(), self._tilsluttet()
        tavs = None
        try:  # vagten mod en tavs lader melder kun: en fejl i den må aldrig standse ordren, strømvagten eller Stop nedenfor
            tavs = self._tavs(tilsluttet)
            await self._vagt_tavs(nu, tavs)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Wattlas: vagten mod en tavs elbil-lader")
        self.sidst_w = self.sidst_w if effekt is None else effekt
        # (Fable-audit 1.1.16 #5) kun en måling efter ordren: et gammelt tal fra før starten er ikke "bilen tog strøm"
        self.tog = bool(self.sendt) and (self.tog or (effekt is not None and effekt > logik.TOMGANG_W and self._ny_maaling(nu)))
        antal = 3 if int(self.d.get("faser") or 3) == 3 else 1
        egen_v = self._v("sensor.wattlas_elbil_effekt")  # None: målingen mangler (så tælles "uden for målingen" ikke)
        # laderens egen strøm ligger kun i husets måling, når prøven har vist det (husets forbrug fulgte laderen) – ellers 0 (og ingen start)
        egen = max(0.0, egen_v or 0.0) if self.d.get("inde") else 0.0
        if effekt is not None:
            egen = min(egen, effekt)  # en hængende værdi (fx OCPP efter ladningen) må ikke give plads
        egen_l = effekt or 0.0  # det, laderen selv måler (til elmåleren ved hovedsikringen, der ser den, uanset hvor CT'en sidder)
        # en enfaset bil på en trefaset lader: hele dens strøm ligger på én fase. "Mindste plads + hele bilens strøm" er sikkert, uanset hvilken
        # fase den sidder på – men kun når målingen lige nu passer med den bestilte strøm på én fase (±2 A), så en trefaset bil højst får for
        # meget plads i én måling (op går langsomt). Før: en tredjedel af bilens strøm – kun ca. 60 % af pladsen (audit 4/12 C3)
        # … og faserne viser det: én fase bærer mindst 60 % af bilens effekt mere end den laveste. Uden det kunne en trefaset bil, der trækker
        # en tredjedel af det bestilte (fx ved fuldt batteri), ligne en enfaset – og vagten ville så stoppe den, når den tog fuld strøm igen
        ct = [self._v(e) for e in fasevagt.CT]
        skaev = None not in ct and effekt is not None and max(ct) - min(ct) >= 0.6 * effekt
        # (18/12) laderens egen måling pr. fase er beviset, når den findes: en inverter, der udligner netfaserne under netladning (målt på Deye),
        # gør husets faser ens, så skævheden aldrig ses – så stod bilen fast på ca. 0,6 × den ønskede strøm (bilens plads mod batteriets reserve)
        maalt = self._faser_maalt(effekt)
        en = (antal == 3 and bool(self.sendt) and effekt is not None and effekt > logik.TOMGANG_W
              and (maalt == 1 or (maalt is None and abs(effekt / MAAL_V - self.sendt) <= logik.AFVIG_A and skaev)))
        # audit 5/12 A4: husets egen skævhed kan ligne en enfaset bil (en trefaset, der trækker en tredjedel). Låsen slippes kun på CT-bevis:
        # bilen lader (over tomgang), og faserne er ikke skæve nok til, at hele dens strøm ligger på én – det kan en enfaset bil ikke vise
        # (dens egen strøm holder skævheden). Og pladsen regner først med én fase, når den er set 3 gange i træk (før: hver enkelt måling)
        slip = maalt == 3 or maalt is None and effekt is not None and effekt > logik.TOMGANG_W and None not in ct and not skaev
        self.en_fase_n = 0 if tilsluttet is False or slip or self.fs.en else self.en_fase_n + 1 if en else self.en_fase_n if self.en_fase_n >= 3 else 0
        faser = 1 if self.en_fase_n >= 3 or self.fs.en and not self.fs.laast else antal  # (1.1.15: Wattlas har sat laderen på én fase; uvist = alle faser)
        if self.sendt is not None:  # højst det, Wattlas har bedt om: en gammel måling fra før en sænkning ville ellers give plads, der ikke findes
            egen_l = min(egen_l, self.sendt * faser * MAAL_V)  # (Fable-review 1.1.13 #1: med de faser, pladsen regnes med – før altid opsætningens)
        rum, over, volt = self._plads(min(egen, egen_l), faser, egen_l)
        # (Fable-review 1.1.13 #2) efter en hævning er laderens egen måling (OCPP: ca. hvert minut) gammel, mens husets fase allerede bærer den nye
        # strøm – så regnes pladsen for lille, og ordren faldt igen (set live 18/12: 16 → 14 A). Indtil laderen har målt efter hævningen (højst
        # MAALER_S) holdes ordren – men kun så længe ingen fase eller importen er målt over grænsen lige nu. Den hæver aldrig
        # … og (18/12) når laderen er holdt op med at melde (OCPP efter en genforbindelse): det gamle tal er for lavt, og bilens egen strøm blev
        # regnet som husets – ordren gik op og ned mellem 9 og 16 A. Så holdes ordren, så længe ingen fase og importen er over grænsen; ned straks, når de er
        gammel = bool(self.sendt) and self._maaling_gammel()
        if gammel and not self.gammel_logget and nu - self.sendt_nu > GAMMEL_S:
            _LOGGER.info("Wattlas: laderens effekt har ikke ændret sig i %d s – ordren sænkes kun, hvis en fase eller importen er over grænsen", GAMMEL_S)
        self.gammel_logget = gammel and (self.gammel_logget or nu - self.sendt_nu > GAMMEL_S)
        if (rum is not None and self.sendt and rum < self.sendt and (self.haevet and not self._ny_maaling(nu) or gammel)
                and (fri := self._plads(0.0, faser)[0]) is not None and fri >= 0):
            rum = float(self.sendt)
        timer, klar, ny_periode = self._timer()
        # (1.1.14) uden afgangstid: ingen nødladning, og det ladede nulstilles kun, når stikket tages ud. Er det aldrig set (ingen status, eller en
        # tekst, Wattlas måske ikke kender), hvert døgn som før – ellers lader bilen kun én gang. OCPP, Easee og en binary_sensor er kendte
        self.stik_kendt = self.stik_kendt or (tilsluttet is False and self.vaek is None) or bool(e := self.d.get("status")) and (self.d["slags"] != "entiteter" or e.startswith("binary_sensor."))
        if uden_frist := self.hass.states.is_state(AFGANG, "off"):
            timer, klar, ny_periode = math.inf, "", ny_periode and not self.stik_kendt
            self.ny_venter = self.ny_venter and not self.stik_kendt  # (slået fra midt i en ladning, efter at fristen passerede)
        stik_taget_ud = tilsluttet is False and self.tilsluttet_foer is True  # (før _tael, der husker den nye)
        if stik_taget_ud:
            self.fs.ny_ladning()
        self.har_ladet = self.har_ladet or bool(self.sendt and effekt is not None and effekt > logik.TOMGANG_W)
        # (18/12) passerer fristen midt i en ladning, Auto har startet, nulstilles det ladede og bilens procent først, når ladningen er slut –
        # ellers starter målet forfra, og bilen lader det hele igen
        self.ny_venter = self.ny_venter or ny_periode
        ladet = await self._tael(nu, effekt, tilsluttet, self.ny_venter and not self.i_gang)
        if not self.i_gang:
            self.ny_venter = False
        graense = int(self.d.get("maks_a") or 32)
        maks = min(int(self._v("number.wattlas_lader_maks_a", 0)), graense)  # aldrig over opsætningens (laderens) grænse
        if self._v("number.wattlas_lader_maks_a", 0) > graense:  # appens + når op til hjælperens 32: vis den grænse, der gælder
            await self.hass.services.async_call("number", "set_value", {"entity_id": "number.wattlas_lader_maks_a", "value": graense}, blocking=True)
        mini = max(6, int(self.d.get("min_a") or 6))
        fast = self.d["slags"] == "entiteter" and not self.d.get("strom")
        if fast:  # kan ikke skrues ned: den trækker sin egen strøm, fuld eller ingenting
            mini = maks = int(self.d.get("maks_a") or maks)
        kwh = self._v("number.wattlas_lader_kwh", 0.0)
        soc, rest, rest_sol = self._bil(tilsluttet, ladet)
        rest = max(0.0, kwh - ladet) if rest is None else rest
        # (1.1.16) bilen holdt selv op nær målet (natten 24/12: fuld kl. 04:45, men skønnet manglede 1,9 kWh – så prøvede Wattlas at starte hvert 5. min
        # i seks timer): færdig, til den tager strøm igen, kobles fra eller selv melder en ny procent langt under målet
        if tilsluttet is False or (bool(self.sendt) and effekt is not None and effekt > logik.TOMGANG_W):
            self.fuld, self.naer = None, False
        if self.fuld is not None and self.bil_maal is not None and ((soc is not None and soc != self.fuld[0] and soc < self.bil_maal - 100 * SKOEN_EKSTRA)
                                                                     or self.fuld[1] is None or self.bil_maal > self.fuld[1]):
            self.fuld = None
        if self.fuld is not None:
            rest = rest_sol = 0.0
        # "100 % til næste tur" slår fra af sig selv: bilen er kørt (laderen eller bilens eget stik siger det), eller den er fuld
        stik_ud = bool(self.d.get("bil_stik")) and self.hass.states.is_state(self.d["bil_stik"], "off")
        if self.hass.states.is_state(indstilling.eid(self.hass, TUR), "on") and (tilsluttet is False or stik_ud or (soc is not None and soc >= 99)):
            await self.hass.services.async_call("switch", "turn_off", {"entity_id": TUR})  # (går videre til den gamle hjælper i vinduet)
        # lader bilen kun på én fase (mange biler), regnes tiden ud fra det målte, ikke fra opsætningens faser
        antal_e = 1 if self.fs.en and not self.fs.laast or antal == 3 and self.sendt and effekt is not None and logik.TOMGANG_W < effekt < 1.5 * self.sendt * volt else antal
        bil_w = await self._maal_bil(nu, antal, effekt, tilsluttet is False or ny_periode, soc)
        if bil_w and maks * bil_w < 1100:  # (Fable-review 1.1.13 #6) et halvt skrevet tal (fx 0,1 kW) må ikke gøre det nødvendigt at starte nu – samme grænse som planen
            bil_w = None
        faerdig, noed = logik.noedvendig(rest, maks, *((1, bil_w) if bil_w else (antal_e, volt)), timer) if maks > 0 else (False, False)
        # (18/12) et skøn på fuld (bilens sidste procent + det ladede siden, mål 100 %) stopper ikke en bil, der stadig tager strøm: målt procent
        # ≥ målet, eller bilen holder selv op ("bilen tager ikke imod"). Under 100 % stopper bilen ikke selv, så dér gælder skønnet som før. Uden bilens procent er det ladede (kWh) selve målet og gælder som før
        tager = bool(self.sendt) and effekt is not None and effekt > logik.TOMGANG_W
        skoen = (faerdig and soc is not None and tager and self.bil_maal is not None and self.bil_maal >= 100 and soc < self.bil_maal
                 and ladet - self.soc[1] <= ((self.bil_maal - soc) / 100 / logik.TAB + SKOEN_EKSTRA) * float(self.d["bil_kwh"]))
        faerdig = faerdig and not skoen
        # (Fable-audit 1.1.13 #11) lader bilen videre på skønnet, får planen resten af skønnet – højst en times ladning, for bilen holder selv op, og
        # planen regnes igen hvert 5. min. Ellers var bilen ude af planen. Kun til planen: "mangler" (rest_kwh) viser stadig bilens egen rest
        plan_kwh = (min(max(rest, ((self.bil_maal - soc) / 100 / logik.TAB + SKOEN_EKSTRA) * float(self.d["bil_kwh"]) - (ladet - self.soc[1])),
                        maks * (bil_w or antal_e * volt) / 1000) if skoen else rest)
        # plug-in-hybrid (1.1.12): er strømmen dyrere end benzin – eller kendes prisen ikke – lades der ikke fra nettet, heller ikke for at nå
        # fristen (bilen kører resten på benzin). Kun et nej: alle grænser og vagter er de samme, og "Lad nu" er brugerens eget valg
        maks_kr = logik.benzin_graense(self._v(BENZIN), self.d.get("bil_benzin"), self.d.get("bil_el"))
        dyr, sol_dyr = (maks_kr is not None and ((kr := self._pris(e, nu)) is None or kr > maks_kr) for e in (KOEB, SALG))
        # solens overskud pr. fase, bilen lader på (antal_e: tre, til en enfaset bil er målt): det, huset ikke selv bruger, og som planen ikke lader husbatteriet med (planens tal, ikke det målte – bilen ændrer det målte)
        styrer = all(Laeser(self.hass).st(e) == "on" for e in ("switch.emhass_styring_aktiv", "switch.emhass_har_overtaget", "switch.emhass_plan_gyldig"))
        batt = max(0.0, -self._v("number.emhass_plan_batteri_w", 0.0)) if styrer else 0.0  # en gammel planværdi tæller ikke
        # Solladning: brugerens tilskud fra net/batteri lægges oven i (0 = kun sol). Ikke i "Auto", hvor solen skal være gratis
        tilskud = min(max(0.0, self._v(TILSKUD, 0.0)), TILSKUD_MAKS_W) if tilstand == "sol" and not dyr else 0.0
        hus = self._v("sensor.emhass_m_load_w_totalpower", 1e9)
        egen_sol, antal_sol = self._bil_sol(effekt, antal, antal_e, volt, egen, hus)
        sol = (self._v("sensor.emhass_solproduktion_samlet", 0.0) - hus + egen_sol - batt + tilskud) / (antal_sol * volt)
        if self.sendt and self.d["slags"] == "ocpp" and effekt is not None and effekt <= logik.TOMGANG_W:
            sol = min(sol, float(self.sendt))  # (Fable-review 1.1.15 #2) laderen har ikke set bilen trække endnu: skønnet holder ordren, det hæver den ikke
        if batterisalg.saelger(self.hass):  # 1.1.0: under salg fra batteriet er husets måling upålidelig (målt 46–69 W) – intet soloverskud
            sol = 0.0
        if tilstand == "klar" and sol_dyr:  # solen sælges for mere, end benzinen koster
            sol = 0.0
        sol_w = sol * antal_sol * volt  # (faseskift: overskuddet i W, uanset faser)
        ind = logik.Ind(nu=nu, tilstand=tilstand, tilsluttet=tilsluttet, maks_a=maks, min_a=mini, plads_a=rum, over_sikring=over,
                        plan=self._plan() and not dyr, noed=noed and not dyr, faerdig=faerdig, i_gang=self.i_gang and not dyr, sol_a=sol, sol_faerdig=rest_sol is not None and rest_sol <= 0.05, vent_op_s=LANGSOM_S if self.d.get("langsom") else logik.VENT_OP_S)
        if effekt is None and self.sendt and rum is not None and rum < 0 and self._blink():
            ind.plads_a = self.sendt + rum  # (genforbindelse: ordren holdes, men en fase eller import over grænsen sænker den straks. rum = det, der er over)
        elif effekt is None:
            ind.plads_a = None
        if not self.hass.states.is_state("binary_sensor.wattlas_konfigureret", "on"):
            ind.plads_a = None  # ingen måling af laderen, eller Wattlas er ikke klar: ingen start, og stop efter to minutter
        ordre, grund = logik.beslut(ind, self.husk)
        ordre, grund = self._undtagelser(nu, ordre, grund, effekt, egen_v, tilsluttet)
        # (1.1.16) holdt bilen selv op efter at have taget strøm, og mangler skønnet højst det, skønnet kan tage fejl (SKOEN_EKSTRA af batteriet), får den
        # ét forsøg mere efter pausen (en pause fra laderen, solen eller bilens app ligner fuld). Tager den heller ikke strøm dér, er den færdig.
        # Stopper den langt fra målet, kan den holde pause (egen tidsplan): så prøves der igen som før
        if self.holdt_op:
            slags, self.holdt_op = self.holdt_op, None
            if soc is not None and self.d.get("bil_kwh") and rest <= SKOEN_EKSTRA * float(self.d["bil_kwh"]):
                if slags == "tog":
                    self.naer = True
                elif self.naer:
                    self.fuld = (soc, self.bil_maal)
        # Auto har startet bilen (plan eller nød): den lader i ét stræk til målet. Slutter ved målet, et andet valg, stikket ud, prisreglen og når
        # bilen selv holder op – ikke ved en ny plan, nød-grænsen eller fristen. Fasevagt og plads gælder som altid (skruer ned/pauser)
        skygge = self.skygge = self.hass.states.is_state(indstilling.eid(self.hass, SKYGGE), "on")
        if (tilstand != "klar" or tilsluttet is False or dyr or faerdig or skygge or self.melder_fejl()
                or grund in ("bilen tager ikke imod", FEJL_GRUND)):
            self.i_gang = False
        elif ordre and (ind.plan or ind.noed):
            self.i_gang = True
        if self.melder_fejl():  # (bilen regnes ikke som kørt: det ladede, målet og fasen huskes, til fejlen er væk)
            if ordre is not None:  # (hvilen regnes fra, da fejlen gik væk: den kan komme og gå, og et stop kan være afvist imens)
                self._nulstil(nu)
                ordre = 0
            grund = FEJL_GRUND
        elif dyr and tilstand == "klar" and grund == "venter":
            grund = PRIS_GRUND if self._pris(KOEB, nu) is None else BENZIN_GRUND
        # (1.1.15) faseskift: laderen står på 0 A, mens fasevalget skrives, og et minut efter. "Fra" og skygge med laderen på én fase: først
        # brugerens fasevalg tilbage, på 0 A og med bilen målt stille som ved et skift (review 1.1.15 #1) – så gives laderen fri (slip)
        tilbage = (ordre is None or skygge) and self.fs.en and isinstance(self.lader, Easee)
        fgrund = await self._faseskift(nu, ind, effekt, maalt, sol_w, volt, tilbage) if tilbage or ordre is not None and not skygge else None
        if tilbage and self.fs.en:
            fgrund = fgrund or "skifter faser"  # (står stadig på én fase, fx efter et kald, der fejlede: 0 A til fasevalget er tilbage)
        if fgrund:
            if ordre:
                self._nulstil(nu)  # (så hviler den bagefter, som efter et stop)
            ordre, grund = 0, fgrund
        await self._udfoer(nu, ordre if fgrund else None if skygge else ordre, effekt, 1 if self.fs.en and not self.fs.laast else antal, volt)  # skygge: laderen slippes (som "fra") og vises kun
        # (valgt 6/12, audit C: kan laderens effekt ikke læses, og er ordren 0 A, lades bilen ikke – så viger husbatteriets netladning heller ikke
        # for den; før holdt en lader, der var offline, 3 × 16 A × 230 V reserveret. Fasegrænsen og importloftet måles stadig i reguleringen)
        uden_maaling = effekt is None and not ordre
        await self._reserve(0 if skygge or ordre is None or uden_maaling or grund in ("bilen tager ikke imod", "effekten mangler", "hviler", "over grænsen", "ikke prøvet", FEJL_GRUND) else logik._oensket(ind), ordre or 0)
        self._meld({"grund": grund, "ordre_a": ordre, "effekt_w": None if effekt is None else round(effekt), "plads_a": None if rum is None else round(rum, 1),
                    "tilsluttet": tilsluttet, "rest_kwh": round(rest, 1), "plan_kwh": round(plan_kwh, 1), "bil_soc": soc, "bil_km": self._v(self.d.get("bil_km") or "") if soc is not None else None, "klar": klar, "frist": False if uden_frist else self.frist and self.frist.isoformat(), "benzin": benzin.status(self.hass, self.d), "p_maks_w": round(maks * (bil_w or antal_e * volt)), "bil_w_pr_a": bil_w, "min_a": mini, "graense_a": graense, "w_pr_a": round(antal_e * volt), "noed": ind.noed and tilstand == "klar", "maks_kr": maks_kr,
                    "skygge": skygge, "fejl": self.fejl, "fast_a": fast, "hold_kan": self.hold_kan,
                    "i_gang": self.i_gang, "ny_venter": self.ny_venter, "stik_kendt": self.stik_kendt, "plan": ind.plan, "skoen_faerdig": skoen, "bil_fuld": self.fuld is not None, "faser_maalt": maalt, "inde": bool(self.d.get("inde")), "gammel_maaling": gammel, "tavs": tavs, "ocpp": self.d["slags"] == "ocpp",
                    "faseskift_kan": isinstance(self.lader, Easee), "fase_en": self.fs.en, "fase_brugers": getattr(self.lader, "brugers", None)})
        # "Lad nu" gælder kun denne ladning: ellers lader bilen også næste gang med det samme, uanset prisen. Fuld = den har ladet og tager ikke
        # mere (målt – bilens egen procent kan være fra før turen). Sidst: kan valget ikke skrives, er ordre, vagt og reserve allerede udført
        # … og har brugeren valgt noget andet, mens laderen svarede, gælder det
        if (tilstand == "lad_nu" and (stik_taget_ud or (grund == "bilen tager ikke imod" and self.har_ladet))
                and self.hass.states.is_state(indstilling.eid(self.hass, "select.wattlas_lader_tilstand"), "lad_nu")):
            await indstilling.saet(self.hass, "select.wattlas_lader_tilstand", "klar")

    def _undtagelser(self, nu: float, ordre, grund, effekt, egen, tilsluttet):
        """Laderen trækker uden for husets måling, eller bilen tager ikke imod."""
        if ordre is None:
            self.udenfor = self.tom = self.pause = None
            return ordre, grund
        # (valgt 6/12, audit B) "Vagten venter under salg": mens Wattlas sælger fra batteriet, viser husets måling kun ca. 50 W – uret tæller
        # ikke og begynder forfra, når salget er bekræftet stoppet. Kun dette ur: fase-, sikrings- og importvagterne er uændrede
        ude = effekt is not None and effekt > 1000 and egen is not None and egen <= 0
        if ude and batterisalg.vagt_venter(self.hass):
            self.udenfor = None
        elif ude:
            if batterisalg.saelger(self.hass) and batterisalg.bil_forud(Laeser(self.hass)) and nu - self.reguler_t >= REGULER_S:
                # "Bilen går forud" (standard): salget skal ud nu, ikke først ved næste regulering – ellers kan uret nå at løbe ud imens.
                # Igen hvert 30. s, til salget er ude (review 7/12: en kørende regulering startes ikke igen, så ét forsøg kunne vente en hel
                # runde) – ikke oftere: reguleringen hæver netladestrømmen højst 10 A pr. kørsel
                self.reguler_t = nu
                kontrol.saet_i_gang(self.hass, "emhass_reguler")
            if self.udenfor is None:
                self.udenfor, self.udenfor_tid = nu, dt_util.utcnow()
            if nu - self.udenfor >= UDENFOR_S:  # faserne passes ikke: strømmen ses ikke i husets måling
                self._problem("lader_udenfor")
                self._nulstil(nu)
                s = self.hass.states.get(self.d["effekt"])
                if self.d["slags"] == "ocpp" and (s is None or s.last_reported <= self.udenfor_tid):
                    # (Fable-audit 1.1.15 #2) OCPP har ikke meldt, siden uret startede: tallet kan være fra før bilen holdt op. Stop og pause som før, men prøvens bevis bliver
                    self.pause, self.pause_grund = nu, "uden for målingen"
                    return 0, "uden for målingen"
                # prøvens bevis holder ikke (fx en anden last fulgte laderen under prøven): uden ny prøve lades der ikke – også gemt, så en
                # genstart eller Genindlæs ikke giver det gamle bevis tilbage (audit 4/12 C2)
                self.d = {**self.d, "inde": False, "proevet": False}
                if (e := self.hass.config_entries.async_get_entry(getattr(self.entry, "entry_id", ""))) and _samme(e.data.get("lader") or {}, self.d):
                    self.hass.config_entries.async_update_entry(e, data={**e.data, "lader": {**e.data["lader"], "inde": False, "proevet": False}})
                self.pause, self.pause_grund = nu, "uden for målingen"  # prøv først igen om en halv time
                return 0, "uden for målingen"
        else:  # (reparationen bliver stående: et højt husforbrug alene beviser ikke, at laderen er tilbage i målingen)
            self.udenfor = None
        if tilsluttet is False:
            self.pause, self.afvist = None, 0
        self.uden_effekt = (self.uden_effekt or nu) if effekt is None else None
        if effekt is None and self.sendt and ordre == 0 and nu - self.uden_effekt >= logik.VENT_DATA_S:  # ikke et kort udfald
            self.pause, self.pause_grund = nu, "effekten mangler"
        if ordre and effekt is not None and effekt < logik.TOMGANG_W and self.sendt:
            self.tom = nu if self.tom is None else self.tom
            if nu - self.tom >= IKKE_LADER_S:
                self.pause, self.tom, self.pause_grund = nu, None, "bilen tager ikke imod"
                # (Fable-audit 1.1.16 #3) siger laderen selv, at det er den, der holder igen (laststyring, egen tidsplan), er det ikke bilen
                st = self.hass.states.get(self.d.get("status") or "")
                evse = st is not None and st.state.strip().lower().replace(" ", "_") == "suspendedevse"
                self.holdt_op = None if evse else "tog" if self.tog else "intet"
        else:
            self.tom = None
        if self.pause is not None:
            # "over grænsen" udløber ikke: kun ny tilstand, bilen koblet fra eller en ny prøve starter igen (audit 4/12 C1)
            udloebet = nu - self.pause >= PROEV_IGEN_S and self.pause_grund != "over grænsen"
            if not udloebet and (ordre or grund == "hviler"):
                if ordre:
                    self._nulstil(nu)
                return 0, self.pause_grund
            if udloebet:
                self.pause = None
        if ordre and not self.d.get("inde"):  # placeringen er ikke bevist: uden laderens egen strøm i pladsen ville den starte og stoppe i ring
            self._problem("lader_ikke_proevet")
            self.husk.sat = 0  # (ingen hvile: grunden skal blive stående, til prøven er kørt)
            return 0, "ikke prøvet"
        return ordre, grund

    async def _faseskift(self, nu: float, ind, effekt, maalt, sol_w: float, volt: float, tilbage: bool = False) -> str | None:
        """(1.1.15) Én fase i solen: kun Easee, kun når brugeren har slået det til, kun en bil set på tre faser. Svarer med en grund, når laderen
        skal stå på 0 A lige nu (et skift er i gang, eller lige sket). Wattlas tror ikke på svaret: bilen skal stå stille (målt) før skiftet,
        og efter skiftet viser effekten, om den lader på én fase. Gør den ikke det, går laderen tilbage til brugerens valg (faseskift.Husk.laast)."""
        fs, lader = self.fs, self.lader
        if not isinstance(lader, Easee):
            return None
        maalt_efter = bool(self.sendt) and effekt is not None and effekt > logik.TOMGANG_W and nu >= fs.ro_til and self._ny_maaling(nu)
        if maalt_efter and not fs.en:
            # (mere end én fase kan bære ved den bestilte strøm). Efter en sænkning kun et tal, der er faldet tydeligt (som læringen): Easees sky kan
            # melde det gamle, og 16 A på én fase ligner tre faser ved 6 A – en enfaset bil må aldrig skifte
            if maalt == 3 or effekt >= 1.5 * self.sendt * MAAL_V and (self.saenket_fra_w is None or effekt < 0.9 * self.saenket_fra_w):
                fs.bil3 = True
            elif maalt == 1 and fs.bil3:  # tilbage på tre faser, men bilen tager kun én (nogle tager dem først igen i en ny ladning)
                fs.bil3, fs.laast = False, True
        elif maalt_efter and not fs.laast and (maalt == 3 or effekt > 1.5 * self.sendt * MAAL_V):
            _LOGGER.warning("Wattlas: Easee lader stadig på flere faser efter skiftet til én – tilbage til dit eget fasevalg, ingen flere skift i denne ladning")
            fs.laast = True
        if fs.skifter is None and nu >= max(fs.ro_til, fs.vent_til):
            tilladt = not tilbage and self.hass.states.is_state(FASESKIFT, "on") and ind.tilsluttet is True and lader.kan_skifte()
            kun_sol = ind.tilstand == "sol" or ind.tilstand == "klar" and not (ind.plan or ind.noed or ind.i_gang)
            if (maal := faseskift.oensket(nu, fs, tilladt=tilladt, kun_sol=kun_sol, sol_w=sol_w, min_a=ind.min_a, volt=volt)) is not None:
                fs.skifter, fs.skift_fra = maal, nu
                _LOGGER.info("Wattlas: Easee skifter til %s (sol %d W)", "én fase" if maal == 1 else "dit eget fasevalg", sol_w)
        if fs.skifter is not None:
            # først 0 A, og bilen skal beviseligt stå stille: målt efter stoppet (ikke et tal fra før, fx lige efter en start)
            if effekt is None or effekt >= logik.TOMGANG_W or self.sendt != 0 or not self._ny_maaling(nu):
                if nu - fs.skift_fra < faseskift.STILLE_S:
                    return "skifter faser"
                _LOGGER.warning("Wattlas: Easee stod ikke stille på 0 A – fasevalget er ikke skiftet")
                fs.skifter, fs.vent_til, fs.laast = None, nu + faseskift.IGEN_S, True  # (vagten tager sig af stoppet)
                return None
            en, fs.skifter = fs.skifter == 1, None
            fs.dag.append(nu)  # (før kaldet: et kald, der fejler, kan være udført i Easees sky – det slider også; review 1.1.15 #4)
            fs.n += en
            if await self._proev(lader.faser(en)):
                fs.en, fs.sidst, fs.ro_til, fs.fejl = en, nu, nu + faseskift.RO_S, 0
                self.en_fase_n, self.bil_tager = 0, None  # (andre faser: det målte fra før gælder ikke)
            else:
                # prøves igen efter 5 min, efter tre fejl i træk efter en time. Et skift ned, der fejlede, kan være udført: laderen regnes som på
                # én fase, og dit fasevalg gives tilbage med det samme (review 1.1.15 #2)
                fs.fejl += 1
                fs.vent_til, fs.laast = nu + faseskift.IGEN_S * (12 if fs.fejl >= 3 else 1), True
                if en:
                    fs.en, fs.vent_til = True, nu
            return "skifter faser"
        return "skifter faser" if nu < fs.ro_til else None

    def _nulstil(self, nu: float) -> None:
        self.husk.sat, self.husk.stoppet = 0, nu

    async def _udfoer(self, nu: float, ordre: int | None, effekt, antal: int, volt: float) -> None:
        if ordre is None:
            # kun når laderen tog imod: ellers prøves der igen hvert trin, og "svarer ikke" kommer efter tre (audit 4/12 C4)
            # (et fasevalg, Wattlas har sat, er givet tilbage forinden: _trin holder 0 A, til fs.en er falsk)
            if self.sendt is not None and await self._proev(self.lader.slip()):
                self.sendt = None
                self.vagt = logik.Vagt()
            if self.sendt is None:  # (Fable-audit 1.1.15 #1) laderen er givet fri: et skyldt stop må ikke sendes senere (fx ved lukning)
                self.skylder_stop = False
            return
        # er bilen set på én fase (3 målinger i træk, til den kobles fra), regner vagten med én fase: ellers så 16 A på én fase ud som 5,3 A
        # (audit 4/12 C8). Før det er set, opdager fasevagten (CT'en) en fuld fase
        antal = 1 if self.en_fase_n >= 3 else antal
        besked = logik.vagt(nu, self.sendt or 0, effekt, antal, volt, self.vagt) if self.sendt is not None and self._ny_maaling(nu) else None
        s = self.hass.states.get(self.d["effekt"])
        # (Fable-audit 1.1.15 #4) samme OCPP-tal som ved ordren er heller ikke en måling (som _maalt_efter_ordre): en genforbindelse skriver det gamle igen
        if besked == "nødstop" and (self._maaling_gammel() and s.last_changed <= self.sendt_tid or self.d["slags"] == "ocpp" and effekt == self.ordre_w):
            # tallet har ikke rørt sig siden ordren (OCPP, en genforbindelse skriver det gamle igen): det beviser ikke, at laderen tog for meget.
            # Stop alligevel, men prøv igen senere
            self._nulstil(nu)
            self.pause, self.pause_grund = nu, "effekten mangler"
            ordre = 0
        elif besked == "nødstop":
            self._problem("lader_over_graense")
            self._nulstil(nu)
            self.pause, self.pause_grund = nu, "over grænsen"  # ikke start igen efter hvilen: den adlød ikke grænsen
            ordre = 0
        elif besked == "stopper ikke":
            self._problem("lader_stopper_ikke")
        # (20/12) laderen er selv begyndt en ny ladning (stikket ud og i, et kort): grænsen fulgte den gamle. Sendes nu, ikke først når vagten har målt
        # den (op til et par minutter på fuld strøm). Et stop, der ikke kommer igennem, sendes igen
        if ny := self.lader.ny_ladning():
            self.bil_tager = None  # (Fable-review 1.1.15 #5) måske en anden bil eller andre faser
        if ny and ordre == 0:
            self.skylder_stop = True
        if ordre == self.sendt and besked is None and not ny and not (ordre == 0 and self.skylder_stop):
            return
        if ordre == 0 and self.sendt is None and effekt is not None and effekt < logik.TOMGANG_W:
            self.sendt = 0  # står beviseligt stille: ingen grund til at skrive (ukendt effekt = stop sendes)
            return
        start = ordre > 0 and not self.sendt
        self.sendt_nu, self.sendt_tid = nu, dt_util.utcnow()
        if ok := await self._proev(self.lader.lad(ordre, start) if ordre else self.lader.stop()):
            # (sidst_w: en ordre under en genforbindelse, hvor effekten ikke kan læses – ellers læres bilen af det gamle tal bagefter)
            self.haevet, self.ordre_w, self.foer_a = ordre > (self.sendt or 0), self.sidst_w, self.sendt or 0
            # (Fable-audit 1.1.13 #2) en sænkning: effekten før ordren huskes – bilen læres først, når den målte effekt er faldet
            self.saenket_fra_w = self.sidst_w if self.sendt and ordre < self.sendt and self.sidst_w else None
            self.sendt, self.skylder_stop = ordre, False
        elif ordre:
            self._nulstil(nu)  # kunne ikke sættes: så regnes den som stoppet, og vagten holder øje med det målte
            # ukendt, om laderen fik ordren (fx en sænkning under et udfald): en sænkning stoppes med det samme, og ellers – eller lykkes det
            # ikke – sendes stop igen hvert trin, til det kommer igennem. Ellers kunne den køre videre på den gamle strøm
            saenk = bool(self.sendt) and ordre < self.sendt
            self.skylder_stop = not (saenk and await self._proev(self.lader.stop()))
            self.sendt = 0
        if start:
            # (1.1.16) afviser laderen start efter start (natten 24/12: bilen var fuld, laderen ville ikke begynde en ny ladning), holdes pause som
            # "bilen tager ikke imod" – ikke kun den korte hvile. Én afvisning kan være forbindelsen: først efter AFVIST_N i træk. Kun når laderen
            # ellers svarer (kaldet før gik igennem, fx stoppet): er dens integration nede, fejler alt, og så gælder "svarer ikke" og ingen pause
            self.afvist = 0 if ok else self.afvist + (self.fejl == 1)
            if self.afvist >= AFVIST_N:
                self.afvist, self.pause, self.pause_grund, self.holdt_op = 0, nu, "bilen tager ikke imod", "afvist"

    async def _proev(self, kald) -> bool:
        try:
            await asyncio.wait_for(kald, 3 * KALD_S)
        except Exception as e:  # noqa: BLE001 – fx integrationens egen fejlklasse eller et sky-udfald: tælles, så brugeren får besked
            self.fejl += 1
            if self.fejl in (1, 3) or self.fejl % 360 == 0:  # ikke hvert 10. sekund, mens laderens integration er nede (audit B9) – forsøgene røres ikke
                _LOGGER.warning("Wattlas: laderen tog ikke imod (%s: %s) – %d gange i træk", type(e).__name__, str(e)[:200], self.fejl)
            if self.fejl >= 3:
                self._problem("lader_svarer_ikke")
            return False
        self.fejl = 0
        ir.async_delete_issue(self.hass, DOMAIN, "lader_svarer_ikke")
        return True

    async def _tael(self, nu: float, effekt, tilsluttet, ny_periode: bool = False) -> float:
        """Energi siden bilen blev tilsluttet, eller siden sidste "klar kl." (hjælperen, så den overlever en genstart)."""
        e = "number.wattlas_lader_ladet"
        ladet = self._v(e, 0.0)
        ud = tilsluttet is False and self.tilsluttet_foer is not False
        if ny_periode or ud:
            # (1.1.16) en ny frist med bilen i laderen: bilens sidste procent og det ladede siden huskes. Før kom den sidste procent igen som ny, og
            # det ladede var væk – med bilens tal hængende siden kl. 00:10 (24/12) manglede der pludselig 17,7 kWh til en fuld bil
            # Kan Wattlas ikke se stikket, kan bilen have været væk: så begyndes der forfra som før
            self.rest, self.soc = 0.0, (None, 0.0) if ud or self.soc[0] is None or not self.stik_kendt else (self.soc[0], self.soc[1] - ladet)
            if not self.stik_kendt:
                self.fuld, self.naer = None, False
            self.afvist = 0
            self.bil_tager = None if tilsluttet is False else self.bil_tager
            if ladet:
                await indstilling.saet(self.hass, e, 0)
                ladet = 0.0
        if tilsluttet and self.tilsluttet_foer is False and kun_strom(self.d) and self.d["slags"] != "ocpp" and self.sendt == 0:
            self.skylder_stop = True  # Easee (og måske andre) glemmer 0 A, når stikket tages ud: send stop igen, så bilen ikke selv går i gang. OCPP: ny_ladning
        if tilsluttet is not None:
            self.tilsluttet_foer = tilsluttet
        if self.foer is not None and effekt is not None and effekt > 0:
            self.rest += effekt * min(nu - self.foer, 60) / 3.6e6
        self.foer = nu
        if self.rest >= .05:
            ladet = min(500.0, ladet + self.rest)
            self.rest = 0.0
            await indstilling.saet(self.hass, e, round(ladet, 2))
        return ladet + self.rest

    async def _reserve(self, vil: int, ordre: int) -> None:
        """Netladning af batteriet viger for bilen (emhass_reguler læser reserven, højst i fem minutter)."""
        e = "number.wattlas_lader_reserve"
        w = round(3 * max(0, vil - ordre) * MAAL_V) if vil and self.hass.states.is_state("switch.wattlas_netladning", "on") else 0
        # skrives igen hvert trin, mens den er over 0: reguleringen bruger den kun i 5 min efter sidste melding, og en sky-lader hæves først efter
        # 15 min med plads – ellers tog netladningen pladsen tilbage undervejs (audit 4/12 C6)
        if (nu := self._v(e)) is not None and (nu != w or w > 0):
            await indstilling.saet(self.hass, e, w)

    def _problem(self, navn: str) -> None:
        ir.async_create_issue(self.hass, DOMAIN, navn, is_fixable=False, is_persistent=False, severity=ir.IssueSeverity.ERROR, translation_key=navn)

    def _meld(self, d: dict) -> None:
        minut = int(monotonic() // 60)
        if self.meldt != (noegle := (d["grund"], d["ordre_a"], d["tilsluttet"], d["bil_w_pr_a"], d.get("i_gang"), d.get("ny_venter"), d.get("fase_brugers"), d.get("inde"), minut)):
            self.meldt = noegle
            self.hass.bus.async_fire("wattlas_lader", d)

    async def luk(self, _ev=None, fjern: bool = False) -> None:
        """Home Assistant lukker, eller Wattlas fjernes: en bil må ikke lade uden fasevagt. Når HA lukker, når det ikke altid frem (OCPP lukker
        forbindelsen først – set i test-VM'en). Laderens egen maksstrøm er bagstopper.
        Anden gang (fx først nedlukningen, så en nedgradering, der ses under den): kun en efterladt lader gives fri, og kun med fjern (audit B10)."""
        if self.lukket:
            async with self.laas:  # (efter den første: så vides det, om den efterlod laderen)
                if fjern and self.efterladt:
                    self.efterladt = not await self._proev(self.lader.slip())
            return
        stille = self.sendt == 0 and (w := self._effekt()) is not None and w < logik.TOMGANG_W  # stoppet og bekræftet før luk
        self.lukket = True
        async with self.laas:
            # også et trin, der blev afbrudt midt i en start, og et stop, der mangler. Skygge: intet sendt, intet at stoppe (laderen er brugerens)
            if self.sendt or self.husk.sat and not self.skygge or self.skylder_stop:
                await self._proev(self.lader.stop())
            # HA lukker eller Wattlas genindlæses: en lader, der kun stoppes med 0 A, ville starte på brugerens strøm uden fasevagt. Kun når
            # Wattlas fjernes, gives den tilbage – ellers overtager den næste styring den stoppede lader (aktiver)
            styrer = self.sendt is not None or self.fs.en  # (1.1.15: også laderen på én fase)
            slip = styrer and (fjern or not kun_strom(self.d) and stille)
            self.efterladt = styrer and not slip
            # shortcut: ved fjernelse skrives fasevalget lige efter stoppet, uden at vente på, at bilen står stille (fjernelsen kan ikke vente)
            if slip and not await self._proev(self.lader.slip()) and fjern:
                await _ikke_fri(self.hass)
            self.sendt = None


def _samme(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("slags", "strom", "til_fra", "stop", "devid", "enhed", "transaktion"))


async def _ikke_fri(hass: HomeAssistant) -> None:
    """Laderen kunne ikke få sin egen strøm tilbage, og ingen styring prøver igen (deaktiveret, fjernet): brugeren får besked (audit 4/12 C4)."""
    try:
        await hass.services.async_call("persistent_notification", "create", {
            "notification_id": "wattlas_lader", "title": "Giv elbil-laderen fri",
            "message": "Wattlas kunne ikke give elbil-laderen dens egen strøm tilbage. Sæt selv strømmen op i laderens app – ellers lader bilen ikke. "
                       "Har du en Easee, så tjek også fasevalget: står det på 1-faset, og har du ikke selv valgt det, så sæt det tilbage til dit eget."},
            blocking=True)
    except Exception as e:  # noqa: BLE001 – fjernelsen skal gennemføres alligevel
        _LOGGER.warning("Wattlas: beskeden om elbil-laderen kunne ikke vises: %s", e)


def _fase_lager(hass: HomeAssistant) -> Store:
    return hass.data.setdefault(FASE_LAGER, Store(hass, 1, FASE_LAGER))


async def _gem_fase(hass: HomeAssistant, enhed, v: str | None) -> None:
    """(1.1.15) Gemmes straks (ikke forsinket): et strømsvigt lige efter skiftet må ikke glemme det. Højst et par gange i døgnet."""
    await _fase_lager(hass).async_save({"enhed": enhed, "brugers": v})


async def _husket_fase(hass: HomeAssistant, enhed) -> str | None:
    """(1.1.15) Brugerens eget fasevalg for netop denne Easee (review 1.1.15 #5: en anden lader får det ikke), mens den står på én fase."""
    try:
        g = await _fase_lager(hass).async_load() or {}
    except Exception as e:  # noqa: BLE001 – et ulæseligt lager standser ikke styringen
        _LOGGER.warning("Wattlas: det huskede fasevalg kunne ikke læses: %s", e)
        return None
    b = g.get("brugers") if g.get("enhed") == enhed and enhed else None
    return b if b in ("auto_phase", "3_phase") else None


async def _slip(hass: HomeAssistant, gl: dict) -> bool:
    try:
        lader = SLAGS[gl["d"]["slags"]](hass, gl["d"])
        lader.egen = gl.get("egen")
        if isinstance(lader, Easee):  # (1.1.15) et fasevalg, Wattlas har sat, gives også tilbage
            lader.brugers = await _husket_fase(hass, lader.d.get("enhed"))
        await lader.slip()
        return True
    except Exception as e:  # noqa: BLE001 – fjernelsen/skiftet skal gennemføres alligevel
        _LOGGER.warning("Wattlas: laderen kunne ikke gives tilbage: %s", e)
        await _ikke_fri(hass)
        return False


async def giv_fri(hass: HomeAssistant, entry: ConfigEntry, d: dict, egen) -> str:
    """1.1.11: brugeren giver selv laderen fri efter en afvist prøve (sker aldrig af sig selv). Er den samme lader gemt fra før, går
    styringen i "Slip laderen" og slipper den selv – ellers stoppede den den igen. Svaret er en af teksterne i config_flow.LADER_FRI."""
    s = hass.data.get(NOEGLE)
    s = s if s and _samme(s.d, d) else None
    if (m := s) is None:
        m = Styring(hass, type("E", (), {"data": {**entry.data, "lader": d}})())
        m.tilsluttet_foer = False  # (kun en aflæsning: laderens "Available" gælder med det samme)
    w = m._effekt()
    if w is None or w >= logik.TOMGANG_W:
        return "effekt"  # trækker den stadig strøm (eller kan det ikke ses), holder den laveste strøm måske igen: den skrues ikke op
    if d["slags"] == "entiteter" and (s.lader.egen if s else egen) is None:
        return "ukendt"  # strømmen fra før kendes ikke: slip() ville intet sende
    if s is None:
        if not await _slip(hass, {"d": d, "egen": egen}):
            return "fejl"
        hass.data.pop(PROEVE, None)
        return "ok"
    await indstilling.saet(hass, "select.wattlas_lader_tilstand", "fra")
    async with s.laas:  # (et trin i gang: vent på det)
        s.sendt = 0  # prøven stoppede den
    await s.trin()
    return "ok" if s.sendt is None else "igen"


async def aktiver(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """(Gen)starter styringen efter opsætningen. En lader, den gamle styring efterlod stoppet (genindlæsning, gemte indstillinger), overtages:
    den nye ved, at den står på 0 A, og slipper den i "fra". Er det en anden lader (eller ingen), gives den gamle tilbage først."""
    await afslut(hass)
    ny = entry.data.get("lader") or {}
    gl = hass.data.pop(EGEN, None)
    if gl and (ny.get("slags") not in SLAGS or not _samme(gl["d"], ny)):
        await _slip(hass, gl)
        gl = None
    if ny.get("slags") not in SLAGS:
        return
    s = Styring(hass, entry)
    if gl:
        s.lader.egen = gl.get("egen")
        if gl.get("efterladt"):
            s.sendt = 0
    if (p := hass.data.get(PROEVE)) and _samme(p["d"], ny):
        del hass.data[PROEVE]
        if s.lader.egen is None:
            s.lader.egen = p.get("egen")
        if p.get("efterladt"):
            s.sendt = 0
    s.af = [async_track_time_interval(hass, s.trin, timedelta(seconds=TRIN_S), cancel_on_shutdown=True), hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, s.luk)]  # (ikke _once: afslut fjerner den også efter nedlukningen)
    hass.data[NOEGLE] = s


def ny_bil(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Bilen er valgt eller ændret (Konfigurer → Bilen): styringen fortsætter med samme lader – en ladning, der er i gang, afbrydes ikke."""
    if s := hass.data.get(NOEGLE):
        if s.d.get("bil_soc") != entry.data["lader"].get("bil_soc"):  # en anden bil. Ellers huskes det ladede (bilens procent kan være timer gammel)
            s.soc = (None, 0.0)
        s.d = dict(entry.data["lader"])


async def afslut(hass: HomeAssistant, fjern: bool = False) -> None:
    """Styringen lukkes. fjern (Wattlas deaktiveres – ingen næste styring overtager): stop, og giv laderen brugerens strøm tilbage – men kun
    det, Wattlas holder (sendt, eller en lader, en tidligere styring efterlod). I skygge og "fra" sendes intet."""
    for p in PROBLEMER:
        ir.async_delete_issue(hass, DOMAIN, p)
    if s := hass.data.pop(NOEGLE, None):
        for af in s.af:
            af()
        await s.luk(fjern=fjern)
        if not fjern and (s.efterladt or s.lader.egen is not None):
            hass.data[EGEN] = {"d": s.d, "egen": s.lader.egen, "efterladt": s.efterladt}
    if fjern and (gl := hass.data.pop(EGEN, None)):
        await _slip(hass, gl)


async def slip_ved_fjernelse(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Wattlas fjernes (styringen er allerede lukket ved unload): laderen får sin egen strøm tilbage."""
    p = hass.data.pop(PROEVE, None)  # (en prøve, hvis lader aldrig blev gemt: Wattlas sendte selv de 0 A, så også i skygge – review 4/12)
    gl = hass.data.pop(EGEN, None) or p
    if gl is None and not hass.states.is_state(indstilling.eid(hass, SKYGGE), "on"):  # skygge: Wattlas har intet sendt – en fremmed grænse røres ikke (audit B11)
        gl = {"d": entry.data.get("lader") or {}}  # (ellers: faldbakken – fx en lader, prøven efterlod på 0 A)
    if gl and gl["d"].get("slags") in SLAGS:
        await _slip(hass, gl)
    try:  # (1.1.15) det huskede fasevalg: Wattlas er væk (fejlede tilbageleveringen, har brugeren fået besked)
        await _fase_lager(hass).async_remove()
    except Exception as e:  # noqa: BLE001 – fjernelsen gennemføres alligevel
        _LOGGER.warning("Wattlas: det huskede fasevalg kunne ikke slettes: %s", e)
