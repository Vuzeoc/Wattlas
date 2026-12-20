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
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import lader_logik as logik
from .const import DOMAIN, FEJL_GRUND
from . import indstilling
from . import batterisalg, benzin, fasevagt, kontrol
from .strompris import Laeser

_LOGGER = logging.getLogger(__name__)
TRIN_S = 10
KALD_S = 20          # så længe må ét kald til laderen tage
IKKE_LADER_S = 180   # tager bilen ikke imod i så lang tid, holdes pause (fuld, sover eller venter på sin egen tidsplan)
PROEV_IGEN_S = 1800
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
BLINK_S = 15         # (20/12) OCPP: så længe skal "Available" have stået, før stikket regnes som taget ud (set ved genforbindelser: 2–8 s, mens bilen sad i)
AFGANG = "switch.wattlas_lader_afgang"  # slået fra: ingen frist, bilen lader, når det er billigst
WEEKEND, KLAR_WEEKEND = "switch.wattlas_lader_weekend", "time.wattlas_lader_klar_weekend"  # egen afgangstid lørdag og søndag
TUR = "switch.wattlas_lader_tur"  # "100 % til næste tur"
SKYGGE = "switch.wattlas_skygge"
TILSKUD, TILSKUD_MAKS_W = "number.wattlas_lader_tilskud_w", 22000.0  # Solladning: så meget må komme fra net/batteri (hjælperens max)
PROBLEMER = ("lader_stopper_ikke", "lader_over_graense", "lader_udenfor", "lader_svarer_ikke", "lader_ikke_proevet")
FRI = {"disconnected", "not_connected", "no_ev_connected", "unplugged", "available", "idle", "charger_free", "a_not_connected", "free", "ready", "locked", "a", "1"}  # Wallbox: Ready/Locked uden bil ("Locked, car connected" med)
MAAL_V = 230.0
I_GANG = {"charging", "suspendedev", "suspendedevse"}
HVILER = {"available", "preparing", "finishing"}
FEJL = {"faulted", "error", "fault"}  # laderen melder selv en fejl (OCPP: Faulted, Wallbox: Error, Peblar: fault)
BENZIN_GRUND, PRIS_GRUND = "benzin er billigst", "elprisen mangler"
UDE_S = 180          # så længe skal bilens placering sige "ikke hjemme", før den tror på det (et hop i GPS'en nulstiller ellers det ladede)
BENZIN, KOEB, SALG = "number.wattlas_lader_benzinpris", "sensor.emhass_ui_koebspris", "sensor.emhass_ui_salgspris"
BIL_W = "number.wattlas_lader_bil_w_pr_a"
NOEGLE = f"{DOMAIN}_lader"  # hass.data: den kørende styring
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

    async def stop(self) -> None:
        self._transaktion()
        if self.tx:
            await self.graense(0)
        elif self.d.get("status") and self._status() == "charging":  # lader uden kendt transaktion (fx efter en genstart): ikke "stoppet" – prøv igen
            raise HomeAssistantError("ingen transaktion at stoppe")

    async def slip(self) -> None:
        if self._transaktion():  # en 0 A-grænse gælder resten af transaktionen: giv laderen dens strøm tilbage
            await self.graense(int(self.d.get("maks_a") or 16))


class Easee(Entiteter):
    """Kun den dynamiske grænse (flygtig): de andre gemmes i laderens flash og slides."""
    a: int | None = None  # den seneste grænse, der kom igennem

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
        self.saenket_fra_w = None  # effekten, da den seneste ordre var en sænkning (None = ikke sænket)
        self.ny_venter = False  # fristen er passeret under en ladning i ét stræk: nulstil, når den er slut
        self.gendan = True  # første rigtige valg efter start: en igangværende ladning kan gendannes
        self.gammel_logget = False
        self.stik_kendt = False  # Wattlas kan se, om stikket er ude: en kendt slags status, eller den har vist det mindst én gang (huskes i meldingen)
        self.gendan_s0 = None  # meldingen fra før starten (None = ikke læst endnu, False = fandtes ikke)
        self.i_gang = False  # Auto har startet bilen: den lader videre til målet (natten 18/12: tre stop på ny plan, nød-grænsen og fristen)
        self.bil_maal: float | None = None  # målet i procent, når bilens procent kendes
        self.fase_e: str | None = None  # laderens egen strømmåling pr. fase (L1/L2/L3), fundet på laderens enhed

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
        if e.startswith("binary_sensor."):
            return s.state == "on"
        if self._blink():
            return self.tilsluttet_foer  # (None efter en genstart: ukendt)
        return s.state.strip().lower().replace(" ", "_") not in FRI

    def _faser_maalt(self, effekt) -> int | None:
        """Antal faser, laderen selv måler strøm på (over 1 A), mens bilen lader. None = laderen melder ikke pr. fase, eller målingen er gammel.
        Findes på laderens enhed: en strømmåling med egenskaberne L1, L2 og L3 (OCPP's MeterValues pr. fase)."""
        if effekt is None or effekt <= logik.TOMGANG_W:
            return None
        if self.fase_e is None:
            reg, e = er.async_get(self.hass), None
            if (eff := reg.async_get(self.d["effekt"])) is not None and eff.device_id:
                # (Fable-audit 1.1.13 #10) OCPP har flere strømmålinger; den, laderen trækker (Current Import), foretrækkes
                for x in sorted(er.async_entries_for_device(reg, eff.device_id), key=lambda x: not x.entity_id.endswith("current_import")):
                    s = self.hass.states.get(x.entity_id)
                    if s is not None and s.attributes.get("unit_of_measurement") == "A" and all(k in s.attributes for k in ("L1", "L2", "L3")):
                        e = x.entity_id
                        break
            self.fase_e = e  # (kun et fund huskes: findes målingen endnu ikke, ledes der igen)
        s = self.hass.states.get(self.fase_e) if self.fase_e else None
        if s is None or (dt_util.utcnow() - s.last_reported).total_seconds() > FASE_S:
            return None
        try:
            a = [float(s.attributes[k]) for k in ("L1", "L2", "L3")]
        except (KeyError, TypeError, ValueError):
            return None
        # kun en måling, der passer med laderens effekt (±25 %): en lader, der kun melder L1, eller et forkert tal må ikke give en trefaset bil én fases plads
        if not all(isfinite(x) and x >= 0 for x in a) or abs(sum(a) * MAAL_V - effekt) > 0.25 * effekt:
            return None
        n = sum(x > 1 for x in a)
        return n if n in (1, 3) else None

    def melder_fejl(self) -> bool:
        s = self.hass.states.get(self.d.get("status") or "")
        return s is not None and s.state.strip().lower() in FEJL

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
            self.soc = (None, 0.0)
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
        if (self.sendt and effekt and effekt >= 1100 and nu - self.sendt_nu >= BIL_S and self._maalt_efter_ordre(effekt) and (soc is None or soc < 90)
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
            s0 = (self.gendan_s0 or None) if self.gendan else None
            t0 = dt_util.parse_datetime(str(s0.attributes.get("tid"))) if s0 is not None else None
            self.i_gang = (tilstand == "klar" and s0 is not None and s0.attributes.get("i_gang") is True and t0 is not None
                           and (dt_util.utcnow() - t0).total_seconds() <= GENDAN_S)
            self.ny_venter = self.ny_venter or (self.i_gang and s0.attributes.get("ny_venter") is True)  # (Fable-review 1.1.13 #8)
            self.gendan = self.gendan and (sel is None or sel.state in ("unknown", "unavailable"))  # (valget er ikke gendannet endnu)
            self.tilstand, self.har_ladet = tilstand, False
        effekt, tilsluttet = self._effekt(), self._tilsluttet()
        self.sidst_w = self.sidst_w if effekt is None else effekt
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
        self.en_fase_n = 0 if tilsluttet is False or slip else self.en_fase_n + 1 if en else self.en_fase_n if self.en_fase_n >= 3 else 0
        faser = 1 if self.en_fase_n >= 3 else antal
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
        self.stik_kendt = self.stik_kendt or tilsluttet is False or bool(e := self.d.get("status")) and (self.d["slags"] != "entiteter" or e.startswith("binary_sensor."))
        if uden_frist := self.hass.states.is_state(AFGANG, "off"):
            timer, klar, ny_periode = math.inf, "", ny_periode and not self.stik_kendt
            self.ny_venter = self.ny_venter and not self.stik_kendt  # (slået fra midt i en ladning, efter at fristen passerede)
        stik_taget_ud = tilsluttet is False and self.tilsluttet_foer is True  # (før _tael, der husker den nye)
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
        # "100 % til næste tur" slår fra af sig selv: bilen er kørt (laderen eller bilens eget stik siger det), eller den er fuld
        stik_ud = bool(self.d.get("bil_stik")) and self.hass.states.is_state(self.d["bil_stik"], "off")
        if self.hass.states.is_state(indstilling.eid(self.hass, TUR), "on") and (tilsluttet is False or stik_ud or (soc is not None and soc >= 99)):
            await self.hass.services.async_call("switch", "turn_off", {"entity_id": TUR})  # (går videre til den gamle hjælper i vinduet)
        # lader bilen kun på én fase (mange biler), regnes tiden ud fra det målte, ikke fra opsætningens faser
        antal_e = 1 if antal == 3 and self.sendt and effekt is not None and logik.TOMGANG_W < effekt < 1.5 * self.sendt * volt else antal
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
        sol = (self._v("sensor.emhass_solproduktion_samlet", 0.0) - self._v("sensor.emhass_m_load_w_totalpower", 1e9) + egen - batt + tilskud) / (antal_e * volt)
        if batterisalg.saelger(self.hass):  # 1.1.0: under salg fra batteriet er husets måling upålidelig (målt 46–69 W) – intet soloverskud
            sol = 0.0
        if tilstand == "klar" and sol_dyr:  # solen sælges for mere, end benzinen koster
            sol = 0.0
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
        await self._udfoer(nu, None if skygge else ordre, effekt, antal, volt)  # skygge: laderen slippes (som "fra") og vises kun
        # (valgt 6/12, audit C: kan laderens effekt ikke læses, og er ordren 0 A, lades bilen ikke – så viger husbatteriets netladning heller ikke
        # for den; før holdt en lader, der var offline, 3 × 16 A × 230 V reserveret. Fasegrænsen og importloftet måles stadig i reguleringen)
        uden_maaling = effekt is None and not ordre
        await self._reserve(0 if skygge or ordre is None or uden_maaling or grund in ("bilen tager ikke imod", "effekten mangler", "hviler", "over grænsen", "ikke prøvet", FEJL_GRUND) else logik._oensket(ind), ordre or 0)
        self._meld({"grund": grund, "ordre_a": ordre, "effekt_w": None if effekt is None else round(effekt), "plads_a": None if rum is None else round(rum, 1),
                    "tilsluttet": tilsluttet, "rest_kwh": round(rest, 1), "plan_kwh": round(plan_kwh, 1), "bil_soc": soc, "bil_km": self._v(self.d.get("bil_km") or "") if soc is not None else None, "klar": klar, "frist": False if uden_frist else self.frist and self.frist.isoformat(), "benzin": benzin.status(self.hass, self.d), "p_maks_w": round(maks * (bil_w or antal_e * volt)), "bil_w_pr_a": bil_w, "min_a": mini, "graense_a": graense, "w_pr_a": round(antal_e * volt), "noed": ind.noed and tilstand == "klar", "maks_kr": maks_kr,
                    "skygge": skygge, "fejl": self.fejl, "fast_a": fast, "hold_kan": self.hold_kan,
                    "i_gang": self.i_gang, "ny_venter": self.ny_venter, "stik_kendt": self.stik_kendt, "plan": ind.plan, "skoen_faerdig": skoen, "faser_maalt": maalt, "gammel_maaling": gammel})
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
            self.udenfor = nu if self.udenfor is None else self.udenfor
            if nu - self.udenfor >= UDENFOR_S:  # faserne passes ikke: strømmen ses ikke i husets måling
                self._problem("lader_udenfor")
                self._nulstil(nu)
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
            self.pause = None
        self.uden_effekt = (self.uden_effekt or nu) if effekt is None else None
        if effekt is None and self.sendt and ordre == 0 and nu - self.uden_effekt >= logik.VENT_DATA_S:  # ikke et kort udfald
            self.pause, self.pause_grund = nu, "effekten mangler"
        if ordre and effekt is not None and effekt < logik.TOMGANG_W and self.sendt:
            self.tom = nu if self.tom is None else self.tom
            if nu - self.tom >= IKKE_LADER_S:
                self.pause, self.tom, self.pause_grund = nu, None, "bilen tager ikke imod"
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

    def _nulstil(self, nu: float) -> None:
        self.husk.sat, self.husk.stoppet = 0, nu

    async def _udfoer(self, nu: float, ordre: int | None, effekt, antal: int, volt: float) -> None:
        if ordre is None:
            # kun når laderen tog imod: ellers prøves der igen hvert trin, og "svarer ikke" kommer efter tre (audit 4/12 C4)
            if self.sendt is not None and await self._proev(self.lader.slip()):
                self.sendt = None
                self.vagt = logik.Vagt()
            return
        # er bilen set på én fase (3 målinger i træk, til den kobles fra), regner vagten med én fase: ellers så 16 A på én fase ud som 5,3 A
        # (audit 4/12 C8). Før det er set, opdager fasevagten (CT'en) en fuld fase
        antal = 1 if self.en_fase_n >= 3 else antal
        besked = logik.vagt(nu, self.sendt or 0, effekt, antal, volt, self.vagt) if self.sendt is not None and self._ny_maaling(nu) else None
        s = self.hass.states.get(self.d["effekt"])
        if besked == "nødstop" and self._maaling_gammel() and s.last_changed <= self.sendt_tid:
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
        if ordre == self.sendt and besked is None and not (ordre == 0 and self.skylder_stop):
            return
        if ordre == 0 and self.sendt is None and effekt is not None and effekt < logik.TOMGANG_W:
            self.sendt = 0  # står beviseligt stille: ingen grund til at skrive (ukendt effekt = stop sendes)
            return
        start = ordre > 0 and not self.sendt
        self.sendt_nu, self.sendt_tid = nu, dt_util.utcnow()
        if await self._proev(self.lader.lad(ordre, start) if ordre else self.lader.stop()):
            # (sidst_w: en ordre under en genforbindelse, hvor effekten ikke kan læses – ellers læres bilen af det gamle tal bagefter)
            self.haevet, self.ordre_w = ordre > (self.sendt or 0), self.sidst_w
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
        if ny_periode or tilsluttet is False and self.tilsluttet_foer is not False:
            self.rest, self.soc = 0.0, (None, 0.0)
            if ladet:
                await indstilling.saet(self.hass, e, 0)
                ladet = 0.0
        if tilsluttet and self.tilsluttet_foer is False and self.d["slags"] == "easee" and self.sendt == 0:
            self.skylder_stop = True  # Easee glemmer grænsen på 0 A, når stikket tages ud: send stop igen, så bilen ikke selv går i gang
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
        if self.meldt != (noegle := (d["grund"], d["ordre_a"], d["tilsluttet"], d["bil_w_pr_a"], d.get("i_gang"), d.get("ny_venter"), minut)):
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
            slip = self.sendt is not None and (fjern or not kun_strom(self.d) and stille)
            self.efterladt = self.sendt is not None and not slip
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
            "message": "Wattlas kunne ikke give elbil-laderen dens egen strøm tilbage. Sæt selv strømmen op i laderens app – ellers lader bilen ikke."},
            blocking=True)
    except Exception as e:  # noqa: BLE001 – fjernelsen skal gennemføres alligevel
        _LOGGER.warning("Wattlas: beskeden om elbil-laderen kunne ikke vises: %s", e)


async def _slip(hass: HomeAssistant, gl: dict) -> bool:
    try:
        lader = SLAGS[gl["d"]["slags"]](hass, gl["d"])
        lader.egen = gl.get("egen")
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
