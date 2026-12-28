"""Kernens styring i Python (omskrivningen fase 8 – før: scripts og automationer i emhass_forbindelse.yaml og wattlas_skygge.yaml): skriv et tal
til inverteren, slå netladningen fra, tilbage til selvforbrug, start og genoptag – og hovedafbryderen, oprydningen efter en genstart og skiftet
mellem skygge og styring. Hvert stykke er det gamle script trin for trin; facit er YAML'en, som den var (tests/tvilling/fase8), og
tests/test_kontrol_py.py kører begge side om side.

Kørslerne opfører sig som scripts (Koersel): "single" springer et kald over, mens den kører; "queued" kører ét ad gangen; stop() er
script.turn_off (kalderen fortsætter, som når et kaldt script stoppes), og en afbrudt kalder stopper kørslen.
Første opstart efter en opdatering (de gamle pakker kører stadig, til HA er genstartet): kalds() bruger det gamle YAML-script, mens det
findes, og hovedafbryderen, oprydningen og skygge-skiftet tilmeldes først, når de gamle automationer er væk – én ejer pr. skrivning.
Stop og tilbagelevering er stadig vogtet som før: startspærren ELLER "har overtaget" (ikke spærren alene). Er resten af integrationen død,
giver stubbens nødstop inverteren tilbage (__init__.py) – det afhænger ikke af noget her.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, EVENT_SERVICE_REMOVED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

from . import indstilling
from .const import PAAKRAEVET, STYRING_FRA
from .mellemled_entitet import modsagt, ordre
from .strompris import KOERSLER, Beskrivelse, Laeser, Resultat, er_tal, logbog, tal, uden_sol
from .udloesere import efter_start

_LOGGER = logging.getLogger(__name__)
KONFIG, STYRING, SKYGGE = "binary_sensor.wattlas_konfigureret", "switch.emhass_styring_aktiv", "switch.wattlas_skygge"
OVERTAGET, KLAR, FEJL, GYLDIG = "switch.emhass_har_overtaget", "switch.emhass_opstart_klar", "switch.emhass_opstartsfejl", "switch.emhass_plan_gyldig"
NETLADNING = "switch.wattlas_netladning"
PROGRAMMER = tuple(f"switch.emhass_netladning_p{i}" for i in range(1, 7))
FRISK, KANAL, BRUGBAR = "binary_sensor.emhass_ui_data_frisk", "binary_sensor.emhass_styrekanal_ok", "binary_sensor.emhass_plan_brugbar"
GAMLE = ("emhass_hovedafbryder", "emhass_oprydning_efter_genstart", "wattlas_skygge_skift")  # de afløste automationer
SCRIPTS = ("emhass_skriv_tal", "emhass_netopladning_fra", "emhass_selvforbrug", "emhass_start", "emhass_genoptag", "emhass_reguler",
           "emhass_test_helios")  # de afløste scripts (samme navne i hass.data[KOERSLER] og for Laeser: "script.<navn>" = kørslens on/off)
NEDGRADERET = "wattlas_nedgraderet"  # hass.data: en ældre version er hentet – styringen må ikke slås til, til den kørende ligger på disken igen (audit 4/12 B3)
DEAKTIVERET = "wattlas_deaktiveret"  # hass.data: opsætningen er deaktiveret – styringen må ikke slås til (kun fra), til den er aktiveret (kerne.py)
HAENDELSE = "wattlas_koersel"  # en kørsel er startet eller slut (sensorer, der læste scriptets tilstand, regnes igen)
VENT_S, START_VENT_S, SKYGGE_VENT_S = 15, 180, 120
OPSTARTSFEJL = ("EMHASS afventer automatisk genoptagelse", "Friske målinger, inverterkontakt eller en ny godkendt plan mangler. Netopladning er "
                "forsøgt stoppet og selvforbrug forsøgt valgt. Kontrollér faktisk drift. Der prøves automatisk igen.",
                "Friske målinger, opsætningen eller en ny godkendt plan mangler. Skygge: Wattlas styrer ikke inverteren og har intet skrevet til "
                "den. Der prøves automatisk igen.")  # 1.1.6: [2] i skygge (beskeden sagde "netopladning forsøgt stoppet", selv om intet skrives)


# ---------------- startspærren (før: skabelonen binary_sensor.wattlas_konfigureret i wattlas_indstillinger.yaml) ----------------
SPAERRE_TAL = tuple(PAAKRAEVET)


def _workday(L: Laeser) -> str:
    wd = L.st("text.wattlas_workday_entitet")
    return wd if wd.startswith("binary_sensor.") else "binary_sensor.workday_sensor"


def konfigureret(L: Laeser) -> Resultat:
    """Startspærren: alle grænser og tariffer er sat (over 0), og solprognose (eller valget "ingen solceller"), vejr, spotpris og Workday findes. Egenskaben "mangler" er listen."""
    m = [f"number.wattlas_{k}" for k in SPAERRE_TAL if not tal(L.st(f"number.wattlas_{k}"), 0) > 0]
    if not uden_sol(L) and L.attr(L.st("text.wattlas_solprognose_entitet"), "forecast") is None:
        m.append("text.wattlas_solprognose_entitet")
    if not L.st("text.wattlas_vejr_entitet").startswith("weather."):
        m.append("text.wattlas_vejr_entitet")
    if L.st("sensor.wattlas_spotpris") in ("unknown", "unavailable"):
        m.append("sensor.wattlas_spotpris (spotpriser fra Energi Data Service eller Nordpool)")
    if L.hass.states.get(wd := _workday(L)) is None:
        m.append(f"{wd} (integrationen Workday)")
    return not m, {"mangler": m}, True


def _spaerre_kilder(L: Laeser) -> tuple[str, ...]:
    return (*(f"number.wattlas_{k}" for k in SPAERRE_TAL), "text.wattlas_solprognose_entitet", L.st("text.wattlas_solprognose_entitet"),
            "text.wattlas_vejr_entitet", "sensor.wattlas_spotpris", "text.wattlas_workday_entitet", _workday(L))


SENSORER = (Beskrivelse("wattlas_konfigureret", "Wattlas konfigureret", "mdi:shield-check", konfigureret, _spaerre_kilder, enhed=None,
                        domaene="binary_sensor"),)


class Koersel:
    """Et script i Python: mode single (stille: ingen advarsel) eller queued (højst `maks` i kø), stop() = script.turn_off."""

    def __init__(self, hass: HomeAssistant, navn: str, f: Callable[..., Awaitable[Any]], mode: str = "single", maks: int = 10,
                 stille: bool = False) -> None:
        self.hass, self.navn, self.f, self.mode, self.maks, self.stille = hass, navn, f, mode, maks, stille
        self.loeb: list[asyncio.Task] = []
        self._laas = asyncio.Lock()

    @property
    def koerer(self) -> bool:
        return bool(self.loeb)

    async def __call__(self, **data: Any) -> Any:
        if self.hass.is_stopping:  # (som HA: ingen nye scripts under nedlukningen)
            return None
        if self.loeb and (self.mode == "single" or len(self.loeb) >= self.maks):
            if not self.stille:
                _LOGGER.warning("Wattlas: %s kører allerede", self.navn)
            return None
        t = self.hass.async_create_task(self._koer(data), f"wattlas_{self.navn}", eager_start=False)
        self.loeb.append(t)
        t.add_done_callback(self._slut)  # (også en opgave, der afbrydes, før den når at starte)
        self._skift()
        try:
            return await asyncio.shield(t)
        except asyncio.CancelledError:
            if t.cancelled() and not ((c := asyncio.current_task()) is not None and c.cancelling()):
                return None  # stoppet (script.turn_off): kalderen fortsætter
            t.cancel()  # kalderen er afbrudt: kørslen stoppes også (som HA)
            with contextlib.suppress(BaseException):
                await t
            raise

    async def _koer(self, data: dict) -> Any:
        if self.mode == "queued":
            async with self._laas:
                return await self.f(self.hass, **data)
        return await self.f(self.hass, **data)

    def _slut(self, t: asyncio.Task) -> None:
        if t in self.loeb:
            self.loeb.remove(t)
            self._skift()

    def _skift(self) -> None:
        self.hass.bus.async_fire(HAENDELSE, {"entity_id": f"script.{self.navn}", "koerer": self.koerer})

    async def stop(self) -> None:
        loeb = list(self.loeb)
        for t in loeb:
            t.cancel()
        if loeb:
            await asyncio.gather(*loeb, return_exceptions=True)


def _L(hass: HomeAssistant) -> Laeser:
    return Laeser(hass)


def _on(hass: HomeAssistant, e: str) -> bool:
    return _L(hass).st(e) == "on"


def _vogtet(hass: HomeAssistant) -> bool:
    """Stop, skriv og genoptag: startspærren er oppe ELLER Wattlas har overtaget (stop må aldrig afhænge af spærren alene)."""
    return _on(hass, KONFIG) or _on(hass, OVERTAGET)


def _skygge(hass: HomeAssistant) -> bool:
    """Skygge: planlæg og vis, men skriv intet til inverteren (når Wattlas ikke har overtaget)."""
    return _on(hass, SKYGGE) and not _on(hass, OVERTAGET)


def _kanal_ok(hass: HomeAssistant) -> bool:
    """Styrekanalen er klar – i skygge kræves den ikke (1.1.6: planen laves og vises, før fx Growatts VPP er slået til; intet skrives). Overtager
    Wattlas (skygge slået fra), kræves den igen: start() sætter "har overtaget" før tjekket, så _skygge() er falsk."""
    return _on(hass, KANAL) or _skygge(hass)


def _netladning_fra(hass: HomeAssistant) -> bool:
    return all(_L(hass).st(e) == "off" and not modsagt(hass, e, "off") for e in (NETLADNING, *PROGRAMMER))


def _givet_tilbage(hass: HomeAssistant) -> bool:
    """Inverteren er bevisligt givet tilbage ("har overtaget" må slukkes): netladningen er fra, og selvforbruget er færdigt – ikke sprunget
    over, fordi et andet stadig skriver programmerne (single), eller fordi HA lukker ned (fund 21) – og Wattlas sælger ikke fra batteriet
    (arbejdstilstanden er brugerens igen, bekræftet på målt effekt; 1.1.0) – og har ikke programmerne på 0 W for en anden Export First (A3 5/12:
    "har overtaget" står så, og oprydningen giver dem selvforbrugets værdier, når tilstanden er ude – også efter en genstart)."""
    from .batterisalg import fremmed_aktiv, saelger
    from .ladestroem import tilbage
    return (tilbage(hass) and _netladning_tilbage(hass) and not koerer(hass, "emhass_selvforbrug") and not hass.is_stopping and not saelger(hass)
            and not fremmed_aktiv(hass))


def _brugerens(hass: HomeAssistant) -> dict | None:
    """1.1.9: dine egne værdier i inverteren (Deye-familien og SunMate), husket ved overtagelsen – None for de andre kanaler og uden husket."""
    from . import noedstop_plan
    return noedstop_plan.husket(hass) if _husker(hass) else None


def _tilbage_nu(hass: HomeAssistant) -> dict | None:
    """Selvforbruget er en tilbagelevering (styringen er slået fra, eller skygge): dine egne værdier – ellers None (selvforbrugets værdier)."""
    return _brugerens(hass) if not _on(hass, STYRING) or _on(hass, SKYGGE) else None


def _netladning_tilbage(hass: HomeAssistant) -> bool:
    """Netladningens led står, som de skal efter en tilbagelevering: som du havde dem (husket) – ellers fra."""
    if (b := _tilbage_nu(hass)) is None:
        return _netladning_fra(hass)
    return _som_husket(hass, b)


def _som_husket(hass: HomeAssistant, b: dict) -> bool:
    """Alt står, som du havde det (læst tilbage): netladningens led, solsalget og tallene – ellers er inverteren ikke givet tilbage endnu, og
    hukommelsen glemmes ikke (oprydningen prøver igen; review 1.1.9)."""
    from .noedstop_plan import KONTAKTER, ORDEN
    L = _L(hass)
    return all(_led_som(hass, k, b[k]) if k in KONTAKTER else abs(tal(L.st(f"number.{k}"), -99999) - b[k]) < 0.1
               and not modsagt(hass, f"number.{k}", b[k]) for k in ORDEN)


def _led_som(hass: HomeAssistant, u: str, v: str) -> bool:
    """Et led står som husket: til/fra gennem mellemleddet – Deyes eget ladevalg (fx med generator) direkte i inverteren."""
    if modsagt(hass, f"switch.{u}", v):  # (1.1.10: en ældre læsning er ikke et bevis)
        return False
    if v in ("on", "off"):
        return _L(hass).st(f"switch.{u}") == v
    from . import mellemled, opsaetning
    return _L(hass).st(mellemled.spec(opsaetning(hass))[u]["e"]) == v


async def _slip(hass: HomeAssistant) -> None:
    """"Har overtaget" slukkes (inverteren er bevisligt givet tilbage) – og de huskede værdier glemmes."""
    await indstilling.saet(hass, OVERTAGET, False)
    from .noedstop_plan import BRUGERENS
    if _L(hass).st(BRUGERENS) not in ("", "unknown", "unavailable"):
        await _coe(indstilling.saet(hass, BRUGERENS, ""))


async def vent(hass: HomeAssistant, entiteter, ok: Callable[[], bool], sek: float) -> bool:
    """wait_template: sand med det samme, hvis betingelsen gælder, ellers ved den første ændring af en af entiteterne, der opfylder den –
    falsk, når tiden er gået (wait.completed)."""
    if ok():
        return True
    f = hass.loop.create_future()

    @callback
    def skift(_ev: Event) -> None:
        if not f.done() and ok():
            f.set_result(True)
    afmeld = async_track_state_change_event(hass, indstilling.med_gamle(entiteter), skift)
    try:
        async with asyncio.timeout(sek):
            return await f
    except TimeoutError:
        return False
    finally:
        afmeld()


async def _coe(aw: Awaitable) -> None:
    """continue_on_error: en fejl fra en tjeneste (HomeAssistantError) logges, og der fortsættes."""
    try:
        await aw
    except HomeAssistantError as e:
        _LOGGER.warning("Wattlas: %s", e)


def _skygge_meld(hass: HomeAssistant, entitet: str, vaerdi: Any) -> None:
    """Skygge: det, Wattlas ville have skrevet, meldes som hændelse (sensor.wattlas_skygge) – kun når det er nyt."""
    if (_L(hass).attr("sensor.wattlas_skygge", "ville") or {}).get(entitet) != vaerdi:
        hass.bus.async_fire("wattlas_skygge", {"entitet": entitet, "vaerdi": vaerdi})


# ---------------- scriptene ----------------

async def skriv_tal(hass: HomeAssistant, entitet: str, vaerdi: Any) -> None:
    """emhass_skriv_tal (queued, højst 30): skriv kun et ændret tal, og vent (højst 15 s) på, at inverteren viser det."""
    if not _vogtet(hass):
        return
    L = _L(hass)
    # (scriptets "stop … error: true": kørslen afbrydes, men kalderen fortsætter – HA sluger et afbrudt scripts fejl hos kalderen, så fx
    # selvforbruget skriver de andre programmer, selv om ét mangler)
    if not er_tal(L.st(entitet)):
        _LOGGER.warning("Wattlas: %s – styringsentiteten mangler", entitet)
        return
    if not er_tal(vaerdi) or float(vaerdi) < tal(L.attr(entitet, "min"), -999999) or float(vaerdi) > tal(L.attr(entitet, "max"), 999999):
        _LOGGER.warning("Wattlas: %s = %s er uden for entitetens gyldige område", entitet, vaerdi)
        return
    v = float(vaerdi)
    if _skygge(hass):
        _skygge_meld(hass, entitet, v)
        return  # (Skygge – skriver ikke til inverteren.)
    if abs(float(L.st(entitet)) - v) > 0.1 or modsagt(hass, entitet, v):
        await hass.services.async_call("number", "set_value", {"entity_id": [entitet], "value": v}, blocking=True)
        if not await vent(hass, [entitet], lambda: abs(tal(_L(hass).st(entitet), -99999) - v) < 0.1, VENT_S):
            _LOGGER.debug("Wattlas: %s viste ikke %s inden for 15 s", entitet, v)  # (continue_on_timeout: false – scriptet stoppede stille)


async def netopladning_fra(hass: HomeAssistant) -> None:
    """emhass_netopladning_fra (queued): hovedkontakten og de seks programmers netladning fra."""
    if not _vogtet(hass):
        return
    if _skygge(hass):
        _skygge_meld(hass, NETLADNING, "off")
        return  # (Skygge – netladningen slås ikke fra.)
    for e in (NETLADNING, *PROGRAMMER):
        if _L(hass).st(e) != "off" or modsagt(hass, e, "off"):  # (1.1.10: HA kan vise "fra" i op til 5 min, mens inverteren lader)
            await _coe(hass.services.async_call("switch", "turn_off", {"entity_id": [e]}, blocking=True))


async def normale(hass: HomeAssistant, reserve_gemt: Any = None, aflad_gemt: Any = None, undtagen: int | None = None) -> bool:
    """Selvforbrugets værdier i programmerne: reserven og afladegrænsen (eller den huskede – nødstoppets plan). Sand = de står (læst tilbage).
    Ét sted for selvforbruget og batterisalgets "ude" (K16 5/12). En fejl stopper ikke rækken; den første sendes videre bagefter.
    undtagen: et program, der ikke skrives (det aktive, som reguleringen skriver lige bagefter)."""
    from .noedstop_plan import aflad, min_soc
    L = _L(hass)
    reserve = tal(L.st("number.wattlas_reserve"), tal(15 if reserve_gemt is None else reserve_gemt, 15))
    storm = L.st("binary_sensor.wattlas_storm") == "on" and L.st(STYRING) == "on"
    soc = min_soc(reserve, storm)
    x = (tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) or tal(L.st("sensor.emhass_ui_plan_afladegraense_w"), 0)
         or tal(0 if aflad_gemt is None else aflad_gemt, 0))
    aflad_w = aflad(x)
    fejl: Exception | None = None
    for i in (i for i in range(1, 7) if i != undtagen):
        for e, v in ((f"number.wattlas_program_{i}_soc", soc), (f"number.wattlas_program_{i}_power", aflad_w)):
            if v > 0 or e.endswith("_soc"):  # (0 W skrives aldrig: Deye lukker så for solen ved fuldt batteri)
                try:
                    await kald(hass, "emhass_skriv_tal", entitet=e, vaerdi=v)
                except Exception as f:  # noqa: BLE001
                    fejl = fejl or f
    if fejl is not None:
        raise fejl
    L = _L(hass)
    return all(tal(L.st(f"number.wattlas_program_{i}_soc"), -1) == soc and (tal(L.st(f"number.wattlas_program_{i}_power"), 0) == aflad_w
               if aflad_w > 0 else tal(L.st(f"number.wattlas_program_{i}_power"), 0) > 0) for i in range(1, 7) if i != undtagen)


async def selvforbrug(hass: HomeAssistant, reserve_gemt: Any = None, aflad_gemt: Any = None) -> None:
    """emhass_selvforbrug (single): netladningen fra, og alle seks programmer på reserven (og afladegrænsen) – så kører inverteren selv.
    1.1.0: Wattlas' eget salg fra batteriet stoppes først – også i skygge (det eneste, der så skrives); står inverteren i brugerens egen
    Export First, skrives programmerne sikre (0 W), ikke reserven og afladegrænsen."""
    from . import batterisalg, ladestroem, tidligtsalg
    if _on(hass, tidligtsalg.AKTIV):  # 1.1.17: solen sælges ikke mere (kortet læser flaget; reguleringen kører måske ikke igen)
        await indstilling.saet(hass, tidligtsalg.AKTIV, False)
    skygge = _skygge(hass)
    if skygge and not batterisalg.saelger(hass):
        await ladestroem.saet(hass, False)  # (som salget: også i skygge)
        return
    await kald(hass, "emhass_netopladning_fra")  # (S7 5/12: altid sikkert, og før salget stoppes)
    await ladestroem.saet(hass, False)  # 1.1.17: Deyes ladestrøm, hvis Wattlas har sænket den
    if not await batterisalg.ud(hass, batterisalg.TJEK_S):
        return  # (står inverteren stadig i Export First, må reserven og afladegrænsen ikke i programmerne – de er sat sikre)
    if skygge:
        return
    if not await vent(hass, [NETLADNING, *PROGRAMMER], lambda: _L(hass).st(NETLADNING) == "off"
                      and all(_L(hass).st(p) in ("off", "unavailable", "unknown") for p in PROGRAMMER), VENT_S):
        return  # (continue_on_timeout: false)
    if await batterisalg.fremmed(hass):
        return
    if (b := _tilbage_nu(hass)) is not None:  # 1.1.9: dine egne værdier tilbage
        if await _egne(hass, b):
            await batterisalg._glem(hass)
        return
    if await normale(hass, reserve_gemt, aflad_gemt):
        await batterisalg._glem(hass)
    L = _L(hass)
    if (L.st("switch.wattlas_solsalg") == "off" or modsagt(hass, "switch.wattlas_solsalg", "on")) and L.st(STYRING) == "off":
        await _coe(hass.services.async_call("switch", "turn_on", {"entity_id": ["switch.wattlas_solsalg"]}, blocking=True))


async def _egne(hass: HomeAssistant, b: dict) -> bool:
    """Dine egne værdier tilbage (netladningen er allerede fra, salget ude): tallene, solsalget, til sidst de netladnings-led, du selv havde
    tændt. Sand = alt står, som du havde det (læst tilbage). En fejl stopper ikke rækken; den første sendes videre bagefter."""
    from .noedstop_plan import KONTAKTER, NETLADNING as LED, ORDEN
    fejl: Exception | None = None
    for k in ORDEN[len(KONTAKTER):]:
        try:
            await kald(hass, "emhass_skriv_tal", entitet=f"number.{k}", vaerdi=b[k])
        except Exception as f:  # noqa: BLE001
            fejl = fejl or f
    for k in ("wattlas_solsalg", *LED):  # (netladningens led sidst – de er slukket nu)
        if _led_som(hass, k, b[k]):
            continue
        if b[k] in ("on", "off"):
            await _coe(hass.services.async_call("switch", "turn_on" if b[k] == "on" else "turn_off", {"entity_id": [f"switch.{k}"]}, blocking=True))
        else:  # (Deyes egen ladning – mellemleddet kan kun Grid/Disabled)
            from . import mellemled, opsaetning
            await _coe(ordre(hass, f"switch.{k}", b[k], hass.services.async_call(
                "select", "select_option", {"entity_id": mellemled.spec(opsaetning(hass))[k]["e"], "option": b[k]}, blocking=True)))
    if fejl is not None:
        raise fejl
    return _som_husket(hass, b)


async def start(hass: HomeAssistant) -> None:
    """emhass_start (single): overtag (ikke i skygge), og regulér med planen – eller selvforbrug, ny plan, regulering."""
    if not _on(hass, KONFIG):
        return
    if not _on(hass, SKYGGE):
        if not _on(hass, OVERTAGET) and _brugerens(hass) is None and not await _husk(hass):
            return  # (dine egne værdier kan ikke læses: Wattlas overtager ikke – genoptag melder opstartsfejl; normalt husket i genoptag)
        await indstilling.saet(hass, OVERTAGET, True)
    if not (_on(hass, FRISK) and _kanal_ok(hass)):
        return
    if _on(hass, BRUGBAR):
        await kald(hass, "emhass_reguler")
        saet_i_gang(hass, "emhass_test_helios")  # (script.turn_on: startes, der ventes ikke)
    else:
        await kald(hass, "emhass_selvforbrug")
        await _coe(kald(hass, "emhass_test_helios"))
        await kald(hass, "emhass_reguler")


async def _husk(hass: HomeAssistant) -> bool:
    """1.1.9 (Deye-familien og SunMate): dine egne værdier i inverteren huskes før overtagelsen – sand, når de står i hukommelsen (læst
    tilbage). De andre kanaler husker selv (kanalstyring.py): altid sand."""
    from . import noedstop_plan
    if not _husker(hass):
        return True
    if (tekst := _laest(hass)) is None:
        _LOGGER.warning("Wattlas: inverterens egne værdier kan ikke læses – overtager ikke")
        return False
    await indstilling.saet(hass, noedstop_plan.BRUGERENS, tekst)
    return _L(hass).st(noedstop_plan.BRUGERENS) == tekst


def _husker(hass: HomeAssistant) -> bool:
    """Kanalen er Deye-familien eller SunMate: dine egne værdier huskes her (de andre kanaler husker selv, kanalstyring.py)."""
    from . import mellemled
    return indstilling.kanal_mappe(hass) in mellemled.KANALER


def _laest(hass: HomeAssistant) -> str | None:
    """Inverterens værdier nu (mellemleddene) som den huskede tekst – None, hvis én ikke kan læses."""
    from . import mellemled, noedstop_plan, opsaetning
    return noedstop_plan.som_tekst(_L(hass), mellemled.spec(opsaetning(hass)))


async def _opstartsfejl(hass: HomeAssistant) -> None:
    if not (_husker(hass) and not _on(hass, OVERTAGET)):  # (1.1.9: har Wattlas ikke overtaget en Deye/SunMate, er den din – intet skrives)
        await _coe(kald(hass, "emhass_netopladning_fra"))
        await _coe(kald(hass, "emhass_selvforbrug"))
    if _L(hass).st(FEJL) == "off":
        skygge = _skygge(hass)
        await indstilling.saet(hass, FEJL, True)
        await hass.services.async_call("persistent_notification", "create", {"notification_id": "emhass_opstartsfejl", "title": OPSTARTSFEJL[0],
                                                                           "message": OPSTARTSFEJL[2 if skygge else 1]}, blocking=True)
        await _coe(_besked(hass, "EMHASS kan ikke genoptage endnu", "Kontrollér målingerne og EMHASS. Skygge: intet er skrevet til inverteren. "
                           "Automatisk genoptagelse forsøges igen." if skygge else "Kontrollér forbindelsen til inverteren og EMHASS. Netopladning er "
                           "forsøgt stoppet. Automatisk genoptagelse forsøges igen.", "emhass_opstart"))


async def _besked(hass: HomeAssistant, titel: str, tekst: str, tag: str, url: str = "/wattlas-styring/app#overvaagning") -> None:
    from .tjenester import besked, seneste
    try:  # (audit 5/12 C3: også i kortets "Seneste beskeder" – en fejl dér må aldrig stoppe beskeden eller det, der kaldte)
        await seneste(hass, titel, tekst)
    except Exception as e:  # noqa: BLE001
        _LOGGER.warning("Wattlas: seneste besked kunne ikke skrives: %r", e)
    await besked(hass, titel, tekst, {"tag": tag, "group": "emhass", "url": url})


def _programmer_klar(hass: HomeAssistant) -> bool:
    L = _L(hass)
    ok = L.st(FRISK) == "on" and L.st(KONFIG) == "on"
    for i in range(1, 7):
        if (not er_tal(L.st(f"number.wattlas_program_{i}_soc")) or not er_tal(L.st(f"number.wattlas_program_{i}_power"))
                or L.st(f"switch.emhass_netladning_p{i}") in ("unknown", "unavailable")):
            ok = False
    return ok and L.st(NETLADNING) not in ("unknown", "unavailable") and L.st("binary_sensor.wattlas_tidsprogram_aktiv") == "on"


async def genoptag(hass: HomeAssistant) -> None:
    """emhass_genoptag (single, stille): netladningen fra, vent på målinger og inverter (højst 3 min), start – og meld opstartsfejl."""
    if not _vogtet(hass) or not _on(hass, STYRING):
        return
    await indstilling.saet(hass, KLAR, False)
    if not _on(hass, OVERTAGET) and not _on(hass, SKYGGE) and _husker(hass):
        # 1.1.9 (Deye-familien og SunMate): dine egne værdier huskes, FØR Wattlas skriver noget – og "har overtaget" sættes straks, så de
        # ikke huskes igen oven på Wattlas' egne (en opstartsfejl bagefter skriver selvforbruget; tilbageleveringen giver dine tilbage)
        from .noedstop_plan import ORDEN, _eid
        await vent(hass, [_eid(k) for k in ORDEN], lambda: _laest(hass) is not None, START_VENT_S)
        if not await _husk(hass):
            await _opstartsfejl(hass)
            return
        await indstilling.saet(hass, OVERTAGET, True)
    await _coe(kald(hass, "emhass_netopladning_fra"))
    await vent(hass, [NETLADNING], lambda: _L(hass).st(NETLADNING) not in ("unknown", "unavailable"), START_VENT_S)
    await _coe(kald(hass, "emhass_netopladning_fra"))
    if _on(hass, SKYGGE) and _on(hass, OVERTAGET):
        await _coe(kald(hass, "emhass_selvforbrug"))
        if not _givet_tilbage(hass):
            return  # (Skygge – inverteren er ikke givet tilbage endnu; Wattlas skriver ikke videre – prøves igen.)
        await _slip(hass)
    # (1.1.6: i skygge skrives intet – inverterens programmer behøver ikke være klar, kun målinger og opsætning)
    faerdig = await vent(hass, [FRISK, KONFIG, NETLADNING, "binary_sensor.wattlas_tidsprogram_aktiv", *PROGRAMMER, SKYGGE, OVERTAGET,
                                *(f"number.wattlas_program_{i}_{x}" for i in range(1, 7) for x in ("soc", "power"))],
                         lambda: _programmer_klar(hass) or (_skygge(hass) and _on(hass, FRISK) and _on(hass, KONFIG)), START_VENT_S)
    if not _on(hass, STYRING):
        return
    if not faerdig:
        await _opstartsfejl(hass)
        return  # (Afventer data. Nyt forsøg ved næste minuttjek.)
    await _coe(kald(hass, "emhass_start"))
    if not _on(hass, STYRING):
        return
    if _on(hass, BRUGBAR) and _on(hass, FRISK) and _kanal_ok(hass) and (_on(hass, OVERTAGET) or _on(hass, SKYGGE)):
        await indstilling.saet(hass, KLAR, True)
        fejl = _on(hass, FEJL)
        await indstilling.saet(hass, FEJL, False)  # (før beskeden: historikken skal kunne se, at den er god)
        if fejl:
            await hass.services.async_call("persistent_notification", "dismiss", {"notification_id": "emhass_opstartsfejl"}, blocking=True)
            reserve = _L(hass).st("sensor.emhass_planvalg") == "Reserve"
            await _coe(_besked(hass, "EMHASS er genoptaget", "Forbindelsen er godkendt. Styringen er genoptaget med "
                               + ("den gemte reserveplan." if reserve else "en frisk plan."), "emhass_opstart"))
    else:
        await _opstartsfejl(hass)


async def _reguler(hass: HomeAssistant) -> None:
    """emhass_reguler (single): én reguleringsrunde (wattlas.reguler)."""
    from . import reguler
    if getattr(hass.data.get("wattlas_noedstop"), "doed", False):  # (en halvt opsat kerne skriver ikke imod nødstoppet)
        return
    if stop := await reguler.koer(hass):
        _LOGGER.debug("Wattlas: reguleringen stoppede: %s", stop)
    if (ns := hass.data.get("wattlas_noedstop")) is not None:  # en gennemført runde: stubbens reguleringsvagt
        ns.runde()


async def _planlaeg(hass: HomeAssistant, hvadhvis: Any = None) -> None:
    """emhass_test_helios (single, stille): beregn og publicér planen (wattlas.planlaeg)."""
    from .bestilling import Stop, planlaeg
    try:
        await planlaeg(hass, hvadhvis if isinstance(hvadhvis, dict) else None)
    except Stop as e:
        _LOGGER.warning("Wattlas: ingen ny plan – %s", e)


_KOERSLER: dict[str, tuple[Callable, str, int, bool]] = {
    "emhass_skriv_tal": (skriv_tal, "queued", 30, False), "emhass_netopladning_fra": (netopladning_fra, "queued", 10, False),
    "emhass_selvforbrug": (selvforbrug, "single", 1, False), "emhass_start": (start, "single", 1, False),
    "emhass_genoptag": (genoptag, "single", 1, True), "emhass_reguler": (_reguler, "single", 1, True),
    "emhass_test_helios": (_planlaeg, "single", 1, True),
}


def koersel(hass: HomeAssistant, navn: str) -> Koersel:
    k = hass.data.setdefault(KOERSLER, {})
    if (j := k.get(f"script.{navn}")) is None:
        f, mode, maks, stille = _KOERSLER[navn]
        j = k[f"script.{navn}"] = Koersel(hass, navn, f, mode, maks, stille)
    return j


def _yaml(hass: HomeAssistant, navn: str) -> bool:
    """Det gamle YAML-script kører stadig (første opstart efter en opdatering, før genstarten)."""
    s = hass.states.get(f"script.{navn}")
    return s is not None and not s.attributes.get("restored") and s.state != "unavailable" and hass.services.has_service("script", navn)


async def kald(hass: HomeAssistant, navn: str, **data: Any) -> Any:
    """Kald kernens "script": det gamle YAML-script, mens det findes, ellers Python-kørslen. Venter, som et script-kald."""
    if _yaml(hass, navn):
        return await hass.services.async_call("script", navn, data, blocking=True)
    return await koersel(hass, navn)(**data)


def saet_i_gang(hass: HomeAssistant, navn: str) -> None:
    """script.turn_on: start kørslen uden at vente på den."""
    if _yaml(hass, navn):
        hass.async_create_task(hass.services.async_call("script", "turn_on", {"entity_id": f"script.{navn}"}, blocking=False))
        return
    j = koersel(hass, navn)
    if not j.koerer:  # (en fejl i kørslen logges – ellers "Task exception was never retrieved", fx når EMHASS ikke svarer; 5/12)
        hass.async_create_task(_job(j(), navn), f"wattlas_{navn}_start")


async def stop(hass: HomeAssistant, *navne: str) -> None:
    """script.turn_off: stopper kørslerne (og et gammelt YAML-script, der kører)."""
    yaml_ = [f"script.{n}" for n in navne if _yaml(hass, n)]
    if yaml_:
        await _coe(hass.services.async_call("script", "turn_off", {"entity_id": yaml_}, blocking=True))
    await asyncio.gather(*(koersel(hass, n).stop() for n in navne))


def koerer(hass: HomeAssistant, navn: str) -> bool:
    return _L(hass).st(f"script.{navn}") == "on"


async def vent_faerdig(hass: HomeAssistant, navn: str, sek: float) -> bool:
    """Vent (højst sek), til kørslen (eller det gamle script) ikke kører."""
    if not koerer(hass, navn):
        return True
    f = hass.loop.create_future()

    @callback
    def skift(_ev: Event | None = None) -> None:
        if not f.done() and not koerer(hass, navn):
            f.set_result(True)
    afmeld = [hass.bus.async_listen(HAENDELSE, skift), async_track_state_change_event(hass, f"script.{navn}", skift)]
    try:
        async with asyncio.timeout(sek):
            return await f
    except TimeoutError:
        return False
    finally:
        for a in afmeld:
            a()


# ---------------- automationerne ----------------

async def hovedafbryder(hass: HomeAssistant, til: bool) -> None:
    """emhass_hovedafbryder (restart): slået til = genoptag; slået fra = stop alt, og giv inverteren tilbage (har den overtaget)."""
    if til:
        await kald(hass, "emhass_genoptag")
        return
    await stop(hass, "emhass_genoptag", "emhass_test_helios", "emhass_start", "emhass_reguler", "emhass_skriv_tal")
    await indstilling.saet(hass, KLAR, False)
    await indstilling.saet(hass, GYLDIG, False)
    if _on(hass, OVERTAGET):
        await kald(hass, "emhass_selvforbrug")
        if _givet_tilbage(hass):
            await _slip(hass)


async def oprydning(hass: HomeAssistant) -> None:
    """emhass_oprydning_efter_genstart (single; ved start og hvert minut): styringen er slået fra, men Wattlas har stadig overtaget (fx en
    genstart midt i et stop) – giv inverteren tilbage."""
    from . import batterisalg
    # (S2 5/12: også et salg, der ikke er bekræftet ude; A3 5/12: og programmer på 0 W for en anden Export First – også når "har overtaget" er
    # slukket af andet, fx stubbens nødstop)
    if _on(hass, STYRING) or not (_on(hass, OVERTAGET) or batterisalg.saelger(hass) or batterisalg.fremmed_aktiv(hass)):
        return
    await kald(hass, "emhass_selvforbrug")
    if _givet_tilbage(hass) and not _on(hass, STYRING):  # (slået til undervejs: flaget tilhører nu starten)
        await _slip(hass)
        from . import kanalstyring
        if hass.data.get(DEAKTIVERET) and kanalstyring.kanal(hass) is None:  # samme bevis som _giv_tilbage (kanalerne i Python: deres eget tjek)
            from homeassistant.helpers import issue_registry as ir
            ir.async_delete_issue(hass, "wattlas", "deaktiveret_tjek")  # oprydningen lykkedes senere: "tjek inverteren" passer ikke mere (audit 4/12 B6)


async def skygge_skift(hass: HomeAssistant) -> None:
    """wattlas_skygge_skift (queued, højst 3): skift mellem skygge og styring – styringen fra (inverteren gives tilbage), så til igen."""
    if not _vogtet(hass) or not _on(hass, STYRING):
        return
    await hass.services.async_call("switch", "turn_off", {"entity_id": [STYRING]}, blocking=True)
    if not await vent(hass, [OVERTAGET], lambda: _L(hass).st(OVERTAGET) == "off", SKYGGE_VENT_S):
        await _coe(_besked(hass, "Wattlas er stoppet", f"Skiftet til {'skygge' if _on(hass, SKYGGE) else 'styring'} kunne ikke gennemføres, fordi "
                           "inverteren ikke blev sat tilbage til selvforbrug. Styringen er slået fra – kontrollér inverteren, og slå den til igen.",
                           "wattlas_skygge", "/wattlas-styring/app#styring"))
        return  # (Inverteren blev ikke givet tilbage – styringen bliver slået fra.)
    await hass.services.async_call("switch", "turn_on", {"entity_id": [STYRING]}, blocking=True)
    await logbog(hass, {"name": "Wattlas", "entity_id": SKYGGE, "message": (
        "skygge: planlægger og viser, men styrer ikke inverteren" if _on(hass, SKYGGE) else "styrer inverteren igen")})


def opret(hass: HomeAssistant) -> Callable[[], None]:
    """Kørslerne findes straks (tjenester og nødstop kan kalde dem); automationernes udløsere tilmeldes, når HA er startet og de gamle
    automationer ikke kører mere. Lever, så længe HA kører – også under en fjernelse (kerne._giv_tilbage slår styringen fra og venter på
    hovedafbryderen)."""
    for n in SCRIPTS:
        koersel(hass, n)
    hoved: list[asyncio.Task] = []
    skygge = Koersel(hass, "wattlas_skygge_skift", lambda h: skygge_skift(h), "queued", 3, True)
    ryd = Koersel(hass, "emhass_oprydning_efter_genstart", lambda h: oprydning(h), "single", 1, True)

    def fjernet() -> bool:  # (integrationen er fjernet: entiteterne er væk, og intet må styres, til HA er genstartet eller den er tilføjet igen)
        return bool(hass.data.get(indstilling.FJERNET))

    @callback
    def styring(ev: Event) -> None:
        gl, ny = ev.data.get("old_state"), ev.data.get("new_state")
        if gl is None or ny is None or {gl.state, ny.state} != {"on", "off"} or fjernet():
            return  # (kun fra off til on og fra on til off – ikke fra unavailable)
        if ny.state == "on" and hass.data.get(DEAKTIVERET):
            # deaktiveret: ingen overtagelse (planen fornyes ikke, og efter en genstart er der intet nødstop) – kontakten sættes tilbage på "fra",
            # ellers stoppede oprydningen, og kanalernes styring tog inverteren igen. "Fra" og oprydningen virker (audit B5)
            _LOGGER.warning("Wattlas er deaktiveret: styringen overtager ikke inverteren. Aktivér Wattlas igen under Enheder og tjenester")
            hass.async_create_task(_job(indstilling.saet(hass, STYRING, False), "hovedafbryderen"), "wattlas_deaktiveret")
            return
        if ny.state == "on" and hass.data.get(NEDGRADERET):  # (samme spærre: den ældre version kan ikke overtage efter genstarten)
            _LOGGER.warning("Wattlas: en ældre version (%s) er hentet: styringen overtager ikke inverteren. Hent den kørende version igen, "
                            "eller fjern Wattlas før genstarten", hass.data[NEDGRADERET])
            hass.async_create_task(_job(indstilling.saet(hass, STYRING, False), "hovedafbryderen"), "wattlas_nedgraderet")
            return
        if ny.state == "on":  # 1.1.2: brugeren har selv slået styringen til igen – beskeden om nedgraderingen er besvaret
            from homeassistant.helpers import issue_registry as ir
            ir.async_delete_issue(hass, "wattlas", STYRING_FRA)
        afbrudte = list(hoved)
        for t in afbrudte:  # mode: restart – den nye venter, til de afbrudte er stoppet (deres kørsler med)
            t.cancel()
        t = hass.async_create_task(_job(hovedafbryder(hass, ny.state == "on"), "hovedafbryderen", afbrudte), "wattlas_hovedafbryder")
        hoved.append(t)
        t.add_done_callback(lambda x: hoved.remove(x) if x in hoved else None)

    @callback
    def skift(ev: Event) -> None:
        gl, ny = ev.data.get("old_state"), ev.data.get("new_state")
        if gl is None or ny is None or gl.state not in ("on", "off") or ny.state not in ("on", "off") or gl.state == ny.state or fjernet():
            return
        hass.async_create_task(_job(skygge(), "skygge-skiftet"), "wattlas_skygge_skift")

    @callback
    def oprydning_nu(*_a) -> None:
        if not ryd.koerer and not hass.is_stopping and not fjernet():
            hass.async_create_task(_job(ryd(), "oprydningen"), "wattlas_oprydning")

    def tilmeld() -> list:
        oprydning_nu()  # (som automationens "homeassistant start")
        return [async_track_state_change_event(hass, indstilling.med_gamle([STYRING]), styring),
                async_track_state_change_event(hass, indstilling.med_gamle([SKYGGE]), skift),
                async_track_time_change(hass, oprydning_nu, second=0)]

    async def ved_stop(_ev: Event) -> None:  # (HA stopper scripts og automationer ved nedlukningen – kørslerne ligeså)
        for t in hoved:
            t.cancel()
        await asyncio.gather(stop(hass, *SCRIPTS), skygge.stop(), ryd.stop(), return_exceptions=True)
        from . import batterisalg, ladestroem
        try:  # 1.1.17: Deyes ladestrøm tilbage (bedste forsøg – efter start prøves igen)
            await asyncio.wait_for(ladestroem.saet(hass, False), 10)
        except TimeoutError:
            _LOGGER.warning("Wattlas: batteriets ladestrøm kunne ikke sættes tilbage før nedlukningen")
        try:  # 1.1.0: salget stoppes før genstarten (tilstanden; programmerne og bekræftelsen efter start)
            await asyncio.wait_for(batterisalg.ud(hass, nedlukning=True), 10)
        except Exception as e:  # noqa: BLE001 (inverterens integration kan selv være ved at lukke – efter start prøves igen)
            _LOGGER.warning("Wattlas: salget fra batteriet kunne ikke stoppes før nedlukningen: %s", e)
        if _on(hass, OVERTAGET):  # (audit 4/12 A2/B2) netladningen fra før genstarten – direkte, kørslerne nægter under nedlukningen.
            try:  # bedste forsøg: genoptagelsen slår den alligevel fra efter genstarten, så det koster intet
                await asyncio.wait_for(netopladning_fra(hass), 10)
            except Exception as e:  # noqa: BLE001 (inverterens integration kan selv være ved at lukke)
                _LOGGER.warning("Wattlas: netladningen kunne ikke slås fra før nedlukningen: %s", e)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, ved_stop)
    # (de gamle automationer styrer kun, så længe de gamle scripts findes – genindlæses scripts før genstarten, tager Python over)
    return efter_start(hass, GAMLE, tilmeld, styrer=lambda: _yaml(hass, "emhass_selvforbrug"), genlyt=EVENT_SERVICE_REMOVED)


async def _job(aw: Awaitable, navn: str, foer: list | None = None) -> None:
    if foer:
        await asyncio.gather(*foer, return_exceptions=True)
    try:
        await aw
    except HomeAssistantError as e:
        _LOGGER.warning("Wattlas: %s fejlede: %s", navn, e)
    except Exception:  # noqa: BLE001 (en opgave, ingen venter på: fejlen logges med spor i stedet for at gå tabt)
        _LOGGER.exception("Wattlas: %s fejlede", navn)
