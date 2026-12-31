"""Styrekanalerne med egen styring i Python (omskrivningen fase 7; før kanalens YAML: hjælpere, skabelon-mellemled og automationer).

Gælder kanalerne uden tidsprogrammer i inverteren (Growatt, SolaX …): Wattlas husker selv netladningen og de seks programmer (kanalens
hukommelse, hjaelpere.KANAL_HJAELPERE – integrationens egne entiteter, værdien flyttet fra de gamle input_*-hjælpere), og kanalens styring
oversætter det aktive program til inverterens fjernstyring hvert minut og ved hvert skift.

- Mellemleddene (de 21 entiteter, kernen skriver til – samme navne som Deye-familiens) læser og skriver hukommelsen; netladningens "fra"
  stopper også en igangværende ladning med det samme, og solsalget skriver eksportgrænsen (din egen huskes og sættes tilbage).
- Styringen (`Kanal.styr`) = kanalens automation: mode restart (en ny udløsning afbryder den gamle), variablerne regnes ved start, hvert
  `if` læser tilstanden, som den er nu. Kun Wattlas' egen fjernstyring slås fra, og et stoppet solsalg gives tilbage, når Wattlas ikke styrer.
- Nødstoppet (`Kanal.slip`): de kald, der slipper inverteren – med kanalens flag og din egen eksportgrænse skrevet ind i planen, så stubben
  kan give tilbage, også når resten af integrationen er død. Planen gemmes, så snart et flag skifter, og før den skrivning, flaget vogter.
Facit: tests/tvilling/kanaler_skriv/<kanal>.yaml; tvilling: tests/test_kanalstyring_py.py.
"""
from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import restore_state
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

from . import mellemled
from .const import DOMAIN
from .hjaelpere import GAMMEL, KANAL_HJAELPERE
from .indstilling import med_gamle
from .maalekilde import GROWATT_HVIL, _har
from .mellemled_entitet import FORSINKET_S, _ens, domaene as _dom, modsagt, ordre, seneste
from .strompris import Laeser, er_tal, periode, tal

_LOGGER = logging.getLogger(__name__)
STYRING, OVERTAGET = "switch.emhass_styring_aktiv", "switch.emhass_har_overtaget"
MAKS_LADE_W = "number.wattlas_maks_ladeeffekt_w"
SPAERRET = ("unknown", "unavailable")
V = 50  # kanalens faste beregningsspænding for højvoltbatterier (A × 50 = W)


def _floor(x: float) -> float:
    return float(math.floor(x))


class Kanal:
    """En kanal: navne (pladsholderen → brugerens prefix), hukommelse og de kanal-egne dele, underklasserne giver."""
    MAPPE = ""     # kanalens mappe (installer.KANALER)
    K = ""         # hukommelsens navn (wattlas_<K>_…)
    PLADS = ""     # pladsholderen i kanalens navne (min_growatt)
    PLADSER: tuple[str, ...] = ()  # (flere enheder: alle pladsholdere – ellers kun PLADS)
    STROEMGRAENSER = True  # Wattlas' strømgrænser (A) følger effekten (W ÷ 50) – kanalen regner med 50 V
    FLAG = ()      # hukommelsens flag, nødstoppets plan afhænger af (planen gemmes, når de skifter)
    SELV_TILBAGE = False  # inverteren går selv tilbage efter sin nedtælling: ved fjernelse er slukkede flag nok (kerne._tilbage)
    UDLOESERE = ()  # ud over netladning, netladestrøm, styring, overtaget og programmerne (pladsholder-navne)
    SKRIVER = ()   # inverterens entiteter, kanalen skriver til (pladsholder-navne – vagten mod anden styring)
    KILDER = ()    # inverterens entiteter, mellemleddenes tilgængelighed læser (pladsholder-navne)

    def __init__(self, hass: HomeAssistant) -> None:
        from .maalekilde import erstatninger, navn
        self.hass, self.L = hass, Laeser(hass)
        self.erst = erst = erstatninger(hass)
        self.N = lambda e: navn(erst, e)  # noqa: E731 (brugerens navne)

    # --- navne og læsning ---
    def h(self, n: str) -> str:
        """Hukommelsens entitet: wattlas_<K>_<n> (switch for flag/programmer, ellers number/text/date)."""
        return next(x.entity_id for x in KANAL_HJAELPERE[self.MAPPE] if x.noegle == f"wattlas_{self.K}_{n}")

    def st(self, e: str) -> str:
        return self.L.st(e)

    def i(self, e: str) -> str:
        """Inverterens tilstand (pladsholder-navn)."""
        return self.L.st(self.N(e))

    def til(self, n: str) -> bool:
        return self.st(self.h(n)) == "on"

    def husket_tal(self, e: str) -> str:
        """En indstilling – levende, ellers dens gemte tilstand (uden integrationen findes den ikke)."""
        if (s := self.hass.states.get(e)) is not None and not s.attributes.get("restored"):
            return s.state
        g = restore_state.async_get(self.hass).async_get_stored_state(e)
        return g.state.state if g is not None else "unknown"

    def husket(self, n: str) -> str:
        """Hukommelsen – også når integrationen ikke kører (stubbens plan uden gemt plan): den gemte tilstand, ellers den gamle hjælpers."""
        e = self.h(n)
        gl = GAMMEL[e.split(".")[0]] + e[e.index("."):]
        for x in (e, gl):  # (levende – den gamle kun før genstarten)
            if (s := self.hass.states.get(x)) is not None and not s.attributes.get("restored") and s.state not in SPAERRET:
                return s.state
        rs = restore_state.async_get(self.hass)
        gemt = [g.state for x in (e, gl) if (g := rs.async_get_stored_state(x)) is not None and g.state.state not in SPAERRET]
        return max(gemt, key=lambda s: s.last_changed).state if gemt else "unknown"  # (den nyeste, som indstillingernes _forrige)

    # --- skrivning ---
    async def kald(self, dom: str, tj: str, e: str, data: dict | None = None, fortsaet: bool = False, inverter: bool = True) -> None:
        """Et kald som i automationen (blocking; `fortsaet` = continue_on_error: kun Home Assistants egne fejl tåles)."""
        kaldet = self.hass.services.async_call(dom, tj, {"entity_id": self.N(e) if inverter else e, **(data or {})}, blocking=True)
        if inverter and (v := next((data[x] for x in ("value", "option") if x in (data or {})), None)) is not None:
            kaldet = ordre(self.hass, self.N(e), v, kaldet)  # (1.1.11: huskes, se anden)
        try:
            await kaldet
        except HomeAssistantError:
            if not fortsaet:
                raise
            _LOGGER.debug("Wattlas %s: %s.%s fejlede (fortsætter)", self.K, dom, tj, exc_info=True)

    def anden(self, e: str, v: Any) -> bool:
        """1.1.11: Wattlas' seneste ordre til entiteten var en anden end v – HA kan vise v fra før den (mellemled_entitet.modsagt). Bruges kun af Growatt."""
        return modsagt(self.hass, self.N(e), v)

    def sidst(self, e: str) -> Any:
        """1.1.11: Wattlas' seneste ordre til entiteten, mens den er frisk – ellers det, HA viser."""
        return seneste(self.hass, self.N(e), self.i(e))

    async def saet(self, n: str, til: bool) -> None:
        """Et flag i hukommelsen. Et af planens flag: nødstoppets plan gemmes, før kaldet efter det (det, flaget vogter) sendes."""
        await self.kald("switch", "turn_on" if til else "turn_off", self.h(n), inverter=False)
        if n in self.FLAG:
            from .noedstop_plan import gem
            await gem(self.hass)

    async def saet_tal(self, n: str, v: float) -> None:
        await self.kald("number", "set_value", self.h(n), {"value": v}, inverter=False)

    def styrer(self) -> bool:
        from .noedstop_plan import noedstop_aktiv
        # (bevidst forskel fra YAML: har stubbens nødstop overtaget, styrer kanalen ikke imod det)
        return self.st(STYRING) == "on" and self.st(OVERTAGET) == "on" and not noedstop_aktiv(self.hass)

    def program(self) -> tuple[int, float, float, bool]:
        """Det aktive program: (nummer, SOC-mål, effekt, netladning)."""
        p = periode(self.L.nu().hour)
        return p, tal(self.st(self.h(f"p{p}_soc")), 0), tal(self.st(self.h(f"p{p}_power")), 0), self.til(f"p{p}")

    def udloesere(self) -> list[str]:
        return [self.h("netladning"), self.h("netladestroem"), STYRING, OVERTAGET, *(self.h(f"p{i}") for i in range(1, 7)),
                *(self.N(e) for e in self.UDLOESERE)]

    def automationer(self) -> list[tuple[str, Any, list[str], int, str]]:
        """Kanalens automationer: (gammelt id, kørsel(start), udløsere, hvert n. minut, mode)."""
        return [(f"wattlas_{self.K}_styring", self.styr, self.udloesere(), 1, "restart")]

    def tilg_netladestroem(self) -> bool:
        return tal(self.st(MAKS_LADE_W), 0) > 0

    def netladning_til(self) -> bool:
        return self.til("netladning")

    async def saet_netladning(self, til: bool) -> None:
        await self.kald("switch", "turn_on" if til else "turn_off", self.h("netladning"), inverter=False)
        if not til:  # stoppes med det samme her (styringen gør det også)
            await self.stop_nu()

    async def saet_netladestroem(self, v: float) -> None:
        await self.saet_tal("netladestroem", v)

    def maks_netladestroem(self) -> float:
        """Kanalen regner med 50 V: maks. ladeeffekt ÷ 50."""
        return _floor(tal(self.st(MAKS_LADE_W), 0) / V)

    TRIN_NETLADESTROEM = 1

    def enhed(self, e: str) -> str | None:
        """Enheden bag en inverter-entitet (som skabelonernes device_id())."""
        from homeassistant.helpers import entity_registry as er
        r = er.async_get(self.hass).async_get(self.N(e))
        return r.device_id if r else None

    async def tjeneste(self, dom: str, tj: str, data: dict, fortsaet: bool = False) -> None:
        """Et kald uden entitet (fx huawei_solar.forcible_charge med enhedens id)."""
        try:
            await self.hass.services.async_call(dom, tj, data, blocking=True)
        except HomeAssistantError:
            if not fortsaet:
                raise
            _LOGGER.debug("Wattlas %s: %s.%s fejlede (fortsætter)", self.K, dom, tj, exc_info=True)

    # --- kanalens egne dele ---
    def tilg_netladning(self) -> bool:
        raise NotImplementedError

    async def stop_nu(self) -> None:
        """Netladningen slås fra: en igangværende ladning stoppes med det samme."""
        raise NotImplementedError

    def tilg_solsalg(self) -> bool:
        raise NotImplementedError

    def solsalg_til(self) -> bool:
        return not self.til("salg_stoppet")  # ("til", indtil Wattlas selv har stoppet salget)

    async def solsalg(self, til: bool) -> None:
        raise NotImplementedError

    async def styr(self, start: bool = False) -> None:
        raise NotImplementedError

    def slip(self) -> tuple[list, str, str]:
        """Nødstoppet: (kald, tjek, mildt tjek) – slipper Wattlas' egen fjernstyring og giver et stoppet solsalg tilbage."""
        raise NotImplementedError

    def saelg(self) -> bool:
        """1.1.3 salg fra batteriet: batterisalget har sat kanalens salgsvalg ("Sælg", mellemled.WORK_MODE) – kun kanaler med valget. Også
        batterisalgets flag (sat før valget, slukket først når ud er bekræftet): et valg sat i hånden sælger ikke med programmernes normale
        værdier (review 7/12 – ellers op til fuld afladning, til batterisalgets vagt mod en fremmed "Sælg" har sat programmerne til 0 W)."""
        return self.st(self.h("salg")) == "Sælg" and self.st("switch.wattlas_batterisalg_aktiv") == "on"

    def solsalg_foerst(self) -> bool:
        """1.1.17: reguleringen vil sælge solen nu og fylde batteriet senere (tidligtsalg.py)."""
        from . import tidligtsalg
        return tidligtsalg.aktiv(self.hass)

    def solsalg_slipper(self) -> bool:
        """1.1.17: lukkede inverteren ned for solen, mens batteriet ventede, ses der intet overskud – så køres frit lidt, til solen er tilbage."""
        from . import tidligtsalg
        return tidligtsalg.slipper(self.hass)

    def valgene(self, e: str) -> list[str]:
        s = self.hass.states.get(self.N(e))
        return (s.attributes.get("options") or []) if s is not None else []

    def salgstrin_w(self) -> float:
        """Trinnet (W), programmets effekt rundes ned til i et salg – 0: kanalen skriver effekten i W."""
        return 0

    def _salg_udloesere(self) -> list[str]:
        """Batterisalgets valg og programmernes effekt (salgets regulering – ned med det samme, ikke først næste minut): en ny kørsel afbryder en
        igangværende (mode restart), også et stop midt i en salgsordre."""
        return [self.h("salg"), *(self.h(f"p{i}_power") for i in range(1, 7)), "switch.wattlas_tidligt_solsalg_aktiv"]

    def salg_mulig(self) -> bool:
        """1.1.3: Wattlas kan have sat salgsvalget (batterisalg.i_plan – også det gemte, når resten er død): nødstoppets "slip" stopper salget
        (batterisalgets _plan_ok kræver det, før der sælges)."""
        from . import batterisalg
        return batterisalg.i_plan(self.hass) is not None

    def blind(self) -> str:
        """Nødstoppet: skabelon, der er sand, når "slip" sendes uden at kunne læse inverteren (stubben sender så højst et par gange og beder dig
        kontrollere den). "" = slip læser altid inverterens egne entiteter."""
        return ""


class _Eksport(Kanal):
    """Fælles for kanalerne, hvor solsalget er inverterens eksportgrænse (0 = intet salg; din egen huskes og sættes tilbage)."""
    EKSPORT = ""       # inverterens eksportgrænse (pladsholder-navn)
    EKSPORT_VALG = ""  # (valgfri) eksportbegrænsningen skal allerede være slået til her – Wattlas vælger ikke måler for dig
    EKSPORT_KNAP = ""  # (valgfri) knappen, der sender grænsen til inverteren

    def tilg_solsalg(self) -> bool:
        if not er_tal(self.i(self.EKSPORT)):
            return False
        return not self.EKSPORT_VALG or (_har(self.L, v := self.N(self.EKSPORT_VALG)) and self.st(v) != "Disabled")

    async def _eksport(self, v: float) -> None:
        await self.kald("number", "set_value", self.EKSPORT, {"value": v})
        if self.EKSPORT_KNAP:
            await self.kald("button", "press", self.EKSPORT_KNAP)

    async def solsalg(self, til: bool) -> None:
        if til:
            if self.til("salg_stoppet"):
                await self._eksport(tal(self.st(self.h("egen_eksportgraense")), 0))
                await self.saet("salg_stoppet", False)
        elif not self.til("salg_stoppet"):  # (eksportgrænsen gemmes i inverterens hukommelse – skrives kun, når den skifter)
            await self.saet_tal("egen_eksportgraense", tal(self.i(self.EKSPORT), 0))
            await self.saet("salg_stoppet", True)  # (før grænsen: dør integrationen imellem, giver nødstoppet din grænse tilbage)
            try:
                await self._eksport(0)
            except Exception:
                # (fejlede skrivningen, viser kontakten salg igen, så kernen prøver igen. Står grænsen allerede på 0 (fx kun knappen fejlede),
                # står flaget: ellers huskedes 0 som din grænse ved næste forsøg – tilbageleveringen sætter din tilbage)
                if tal(self.i(self.EKSPORT), 0) != 0:
                    await self.saet("salg_stoppet", False)
                raise

    def _slip_salg(self) -> tuple[list, str, str]:
        if self.husket("salg_stoppet") != "on":
            return [], "true", "true"
        e, v = self.N(self.EKSPORT), tal(self.husket("egen_eksportgraense"), 0)
        hvis = f"{{{{ is_number(states('{e}')) and states('{e}') | float(-1) != {v} }}}}"
        kald = [["number", "set_value", {"entity_id": e, "value": v}, hvis, f"{{{{ is_number(states('{e}')) }}}}"]]  # (1.1.11: første gang altid)
        if self.EKSPORT_KNAP:  # (efter tallet – kun, hvis det er ændret efter sidste tryk)
            k = self.N(self.EKSPORT_KNAP)
            kald.append(["button", "press", {"entity_id": k}, f"{{{{ states.{e} is not none and states('{k}') != 'unavailable' and "
                                                               f"as_timestamp(states('{k}'), 0) < as_timestamp(states.{e}.last_changed, 0) }}}}",
                         f"{{{{ is_number(states('{e}')) and states.{k} is not none and states('{k}') != 'unavailable' }}}}"])
        return kald, f"states('{e}') | float(-1) == {v}", f"(not is_number(states('{e}')) or states('{e}') | float(-1) == {v})"


class Growatt(_Eksport):
    """Growatt-hybrid via solax_modbus: VPP-fjernstyringen (Power % i 10 min ad gangen, fornyes hvert minut). 1.1.3 salg fra batteriet
    (eksperimentel): negativ VPP Power (afladning – Growatts VPP-protokol efter tredjeparts dokumentation, ikke solax_modbus' kode; ikke målt)."""
    MAPPE, K, PLADS = "growatt", "growatt", "min_growatt"
    FLAG = ("vpp_styret", "salg_stoppet", "ac_sat")
    FJERN = "select.min_growatt_vpp_remote_control"
    POWER = "number.min_growatt_vpp_power"
    AC = "select.min_growatt_vpp_allow_ac_charging"
    LOFT = "number.min_growatt_vpp_ac_charge_max_power_2"
    EKSPORT = "number.min_growatt_grid_export_limit"
    EKSPORT_VALG = "select.min_growatt_limit_grid_export"
    SKRIVER = (FJERN, POWER, EKSPORT, LOFT, "select.min_growatt_vpp_allow_ac_charging",
               "number.min_growatt_vpp_time")
    KILDER = (FJERN, EKSPORT, EKSPORT_VALG)
    GEN3_W = 10000.0  # (den største trefasede SPH)
    # 1.1.17 hvil: ved 0 % aflader inverteren 370–430 W og sælger det (målt hos en ejer af en MOD 10KTL3-XH). 1 % med lov til at lade fra nettet og et
    # loft på 0,2 kW holdt batteriet mellem −5 og +15 W i en uge (målt af en anden ejer, MOD 8KTL3-XH med APX) – 0,1 kW var for lidt.
    HVIL = GROWATT_HVIL
    HVIL_KW = 0.2  # shortcut: antaget nok til alle batteristørrelser. Ret, når der er målt på flere
    SOL_S = 300    # så længe skal overskuddet være væk, før batteriet hviler igen (skyer skiftede tilstanden hvert andet minut hos ejeren)
    SOL_NED_W = -1000  # … men mangler huset mere end det, hviler batteriet med det samme (ellers dækker batteriet en ovn eller en bil imod planen)

    def uden_loft(self) -> bool:
        from .maalekilde import growatt_uden_loft
        return growatt_uden_loft(self.hass, self.erst)

    def salgstrin_w(self) -> float:
        """5 % i W."""
        aflad = tal(self.st("number.wattlas_maks_afladeeffekt_w"), 0)
        if aflad > 0 and self.uden_loft():
            aflad = max(aflad, self.GEN3_W)  # 1.1.11 GEN3: som ved ladning (en prøve på en 10 kW SPH: −5 % ≈ 500 W) – aldrig mere end planlagt
        return aflad / 20

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.FJERN))

    def udloesere(self) -> list[str]:
        return [*super().udloesere(), *self._salg_udloesere()]

    async def stop_nu(self) -> None:
        p = tal(self.i(self.POWER), 0)  # (negativ = salg: afbrydes ikke af "netladning fra")
        # (1.1.17: et hvil er ikke en ladning og får lov at blive – medmindre Wattlas' seneste ordre var en ladning, eller den er ukendt)
        ny_ordre = self.anden(self.POWER, 0) and self.anden(self.POWER, self.HVIL)
        if self.til("vpp_styret") and (p > self.HVIL or (p >= 0 and tal(self.sidst(self.POWER), 0) >= 0 and ny_ordre)):
            await self.kald("number", "set_value", self.POWER, {"value": 0}, fortsaet=True)

    def beslut(self) -> dict:
        """Automationens variabler: tilstand (lad/gem/fri), VPP-procenten og loftet for ladning fra nettet."""
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_growatt_battery_soc"), -1)
        loft = tal(self.st(MAKS_LADE_W), 0)
        try:
            watt = int(min(tal(self.st(self.h("netladestroem")), 0) * V, loft))
        except (OverflowError, ValueError):  # (| int(0))
            watt = 0
        # VPP Power er en procentdel i trin á 5 %, rundet NED; "VPP AC Charge Max Power 2" er loftet for ladning fra nettet (højst 30 kW)
        # shortcut: uden det loft (GEN3) kan procenten være af inverterens mærkeeffekt, som ikke kendes: regnet af mindst 10 kW – en mindre
        # SPH lader derfor langsommere end bedt. Ret, når en rigtig GEN3 er målt
        hel = max(loft, self.GEN3_W) if self.uden_loft() else loft
        procent = int(min(100, _floor(watt / hel * 20) * 5 if loft > 0 else 0))
        kw = min(_floor(watt / 100) / 10, 30)
        styrer = self.styrer()
        overskud = tal(self.i("sensor.min_growatt_pv_power_total"), 0) - tal(self.i("sensor.min_growatt_total_load_power"), 0)
        # 1.1.17 dødzone: til "fri" med det samme ved overskud, tilbage til "gem" først, når det har været væk i SOL_S –
        # kun over programmets SOC: på reserven (eller planens mål) må skyer ikke tømme batteriet
        nu, spor = self.L.nu().timestamp(), f"{DOMAIN}_growatt_sol"
        sol = overskud >= 200 or (soc > maal and overskud > self.SOL_NED_W and 0 <= nu - self.hass.data.get(spor, 0) < self.SOL_S)
        # 1.1.3 salg: programmets effekt i % af din maks. afladeeffekt, trin á 5 % rundet ned (100 % = din maks. afladeeffekt er antaget)
        trin = self.salgstrin_w()
        salg = int(min(100, _floor(effekt / trin) * 5)) if trin > 0 else 0
        if styrer and self.saelg() and salg >= 5 and soc > maal:
            tilstand = "salg"  # (kun når Wattlas styrer: aldrig i skygge, med styringen fra eller imod nødstoppet)
        # (lad kræver kun hovedafbryderen – som YAML; bevidst forskel: ikke mens stubbens nødstop har overtaget)
        elif self.st(STYRING) == "on" and not _noedstop(self.hass) and self.til("netladning") and prog and procent >= 5 and kw >= 0.1 and 0 <= soc < maal:
            tilstand = "lad"
        elif styrer and overskud >= 200 and self.solsalg_foerst():  # 1.1.17: solen sælges, batteriet venter
            tilstand = "gem"
        elif styrer and (soc <= maal or effekt < 50) and not sol and not self.solsalg_slipper():
            tilstand = "gem"  # (hvil stopper også solladning – med soloverskud egen drift: overskuddet lades, intet aflades)
        else:
            tilstand = "fri"
            if overskud >= 200:
                self.hass.data[spor] = nu
        return {"tilstand": tilstand, "procent": -salg if tilstand == "salg" else procent, "kw": kw, "soc": soc, "styrer": styrer}

    async def _loft(self, kw: float) -> None:
        """Loftet for ladning fra nettet – dit eget huskes (også i nødstoppets plan) før den første skrivning."""
        if not er_tal(self.husket("eget_loft")) and er_tal(vist := self.i(self.LOFT)):
            from .noedstop_plan import gem
            await self.kald("text", "set_value", self.h("eget_loft"), {"value": vist}, inverter=False)
            await gem(self.hass)
        await self.kald("number", "set_value", self.LOFT, {"value": kw})

    async def _ac_til(self) -> None:
        if not self.til("ac_sat"):  # 1.1.9: din egen (Disabled) huskes før første skrivning
            await self.saet("ac_sat", True)
        await self.kald("select", "select_option", self.AC, {"option": "Enabled"})

    async def _hvil(self) -> bool:
        """Loftet og lov til at lade fra nettet, før batteriet hviler med 1 %. Falsk (hold med 0 %): loftet findes ikke, eller en skrivning fejlede
        (prøves igen efter FORSINKET_S). 1.1.18: det, HA viser bagefter, afgør det ikke. Hos en ejer læses loftet tilbage som 0, og så skiftede
        hvilet mellem 1 % og 0 % hvert 11. minut. Uden loftet er 1 % en lille ladning (målt 115–330 W) eller afladning (80 W, i korte minutter op til 500 W) – 0 % var 350–580 W."""
        nu, fejl = self.L.nu().timestamp(), f"{DOMAIN}_growatt_hvil_fejl"
        if self.uden_loft() or not er_tal(self.i(self.LOFT)) or 0 <= nu - self.hass.data.get(fejl, 0) < FORSINKET_S:
            return False
        try:
            if tal(self.i(self.POWER), 0) < 0:  # et salg stoppes, før loftet skrives
                await self.kald("number", "set_value", self.POWER, {"value": 0})
            if not _ens(self.i(self.LOFT), self.HVIL_KW) or self.anden(self.LOFT, self.HVIL_KW):  # (gemmes ikke i inverteren: må skrives hvert minut)
                await self._loft(self.HVIL_KW)
            if self.i(self.AC) != "Enabled" and self.sidst(self.AC) != "Enabled":
                await self._ac_til()
        except Exception as e:  # noqa: BLE001 – holdet på 0 % og nedtællingen må aldrig gå tabt for det
            self.hass.data[fejl] = nu
            _LOGGER.warning("Wattlas: batteriet hviler med VPP Power 0 %% – loftet eller Allow AC charging kunne ikke sættes: %s", e)
            return False
        return True

    async def styr(self, start: bool = False) -> None:
        b = self.beslut()
        tilstand, procent, kw, soc, styrer = b["tilstand"], b["procent"], b["kw"], b["soc"], b["styrer"]
        # solax_modbus skal være klar (ved opstart kan Wattlas komme før inverteren)
        if not (_har(self.L, self.N(self.FJERN)) and er_tal(self.i(self.POWER)) and soc >= 0):
            return
        if tilstand in ("lad", "gem", "salg"):
            ac = self.i(self.AC)
            ac_ok = ac in ("Enabled", "Disabled") or self.til("ac_sat")
            if tilstand == "lad" and not ac_ok:
                return  # 1.1.9: din egen kan ikke læses – ingen netladning (og intet skrevet)
            hvil = tilstand == "gem" and ac_ok and await self._hvil()
            if tilstand == "lad":
                if not self.uden_loft() and (abs(tal(self.i(self.LOFT), -1) - kw) >= 0.05 or self.anden(self.LOFT, kw)):
                    await self._loft(kw)
                if ac != "Enabled" and self.sidst(self.AC) != "Enabled":  # (gemmes i inverteren – kun ved skift, og højst hvert 10. minut)
                    await self._ac_til()
            ny = self.HVIL if hvil else 0 if tilstand == "gem" else procent  # (salg: negativ)
            if tal(self.i(self.POWER), -999) != ny or self.anden(self.POWER, ny):
                await self.kald("number", "set_value", self.POWER, {"value": ny})
            # nedtællingen fornyes hvert minut: går HA ned, holder inverteren selv op efter 10 min (0 = uendeligt – bruges aldrig)
            tid = ("number", "set_value", "number.min_growatt_vpp_time", {"value": 10})
            await self.kald(*tid)
            await self.saet("vpp_styret", True)
            if self.i(self.FJERN) != "Enabled" or self.anden(self.FJERN, "Enabled"):
                await self.kald("select", "select_option", self.FJERN, {"option": "Enabled"})
                await self.kald(*tid)  # 1.1.11: nogle starter først på en tid skrevet, mens fjernstyringen er slået til – ellers først næste minut
            return
        if self.til("vpp_styret"):  # kun Wattlas' egen fjernstyring slås fra – har du selv slået den til, røres den ikke
            fejl = None
            try:
                await self.kald("select", "select_option", self.FJERN, {"option": "Disabled"})
            except Exception as e:  # noqa: BLE001 – (ikke "finally": afbrydes kørslen af en nyere, må den gamle ikke skrive 0 oven i)
                fejl = e
            # 1.1.18: bagefter – 0 % med fjernstyringen til er Grid First, som aflader. Også når "fra" fejlede: så stopper en ladning
            await self.kald("number", "set_value", self.POWER, {"value": 0}, fortsaet=True)
            if fejl:
                raise fejl
            await self.saet("vpp_styret", False)
        if not styrer and self.til("salg_stoppet"):  # et stoppet solsalg må ikke blive stående: din egen eksportgrænse tilbage
            await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)
        if not styrer and not self.til("vpp_styret") and er_tal(eget := self.husket("eget_loft")) and er_tal(self.i(self.LOFT)):  # 1.1.17: dit eget loft
            if not _ens(self.i(self.LOFT), eget) or self.anden(self.LOFT, float(eget)):
                await self.kald("number", "set_value", self.LOFT, {"value": float(eget)}, fortsaet=True)
            if _ens(self.i(self.LOFT), eget) and not self.anden(self.LOFT, float(eget)):
                await self.kald("text", "set_value", self.h("eget_loft"), {"value": ""}, inverter=False)
        if not styrer and self.til("ac_sat") and not self.til("vpp_styret"):  # 1.1.9: din egen VPP Allow AC charging tilbage
            if self.i(self.AC) != "Disabled" or self.anden(self.AC, "Disabled"):
                await self.kald("select", "select_option", self.AC, {"option": "Disabled"})
            if self.i(self.AC) == "Disabled":
                await self.saet("ac_sat", False)

    def slip(self) -> tuple[list, str, str]:
        kald, tjek, mild = [], ["true"], ["true"]
        if self.husket("vpp_styret") == "on" or self.salg_mulig():  # (1.1.3: også før kanalens første salgsskrivning)
            f, p = self.N(self.FJERN), self.N(self.POWER)
            kald += [["number", "set_value", {"entity_id": p, "value": 0}, f"{{{{ is_number(states('{p}')) and states('{p}') | float(0) != 0 }}}}",
                      f"{{{{ is_number(states('{p}')) }}}}"],  # (1.1.11: første gang også, når HA viser 0 – visningen kan være ældre end ordren)
                     ["select", "select_option", {"entity_id": f, "option": "Disabled"}, f"{{{{ has_value('{f}') and not is_state('{f}', 'Disabled') }}}}",
                      f"{{{{ has_value('{f}') }}}}"]]
            tjek.append(f"is_state('{f}', 'Disabled')")
            mild.append(f"(not has_value('{f}') or is_state('{f}', 'Disabled'))")
        if er_tal(eget := self.husket("eget_loft")):  # 1.1.17: dit eget loft tilbage (ikke med i tjekket: det slipper intet)
            e = self.N(self.LOFT)
            kald.append(["number", "set_value", {"entity_id": e, "value": float(eget)},
                         f"{{{{ is_number(states('{e}')) and states('{e}') | float(-1) != {float(eget)} }}}}", f"{{{{ is_number(states('{e}')) }}}}"])
        if self.husket("ac_sat") == "on":  # 1.1.9: din egen VPP Allow AC charging tilbage (efter fjernstyringen – kaldene afspilles i rækkefølge)
            a = self.N(self.AC)
            kald.append(["select", "select_option", {"entity_id": a, "option": "Disabled"}, f"{{{{ has_value('{a}') and not is_state('{a}', 'Disabled') }}}}",
                         f"{{{{ has_value('{a}') }}}}"])
            tjek.append(f"is_state('{a}', 'Disabled')")
            mild.append(f"(not has_value('{a}') or is_state('{a}', 'Disabled'))")
        k, t, m = self._slip_salg()
        return kald + k, "{{ " + " and ".join(tjek + [t]) + " }}", "{{ " + " and ".join(mild + [m]) + " }}"


class GrowattSph(_Eksport):
    """1.1.3 Growatt SPH (enfaset hybrid, GEN3) via solax_modbus – eksperimentel. Designnote: wattlas-src/port/KANAL_GROWATT_SPH.md.
    SPH har ingen nedtælling: Wattlas bruger tidsvinduerne Battery First 1 (lad: med ladning fra nettet; gem: uden) og Grid First 1 (salg fra
    batteriet), som korte vinduer, der selv udløber (start = 5 min før nu rundet ned til halve timer, slut = nu + VINDUE_MIN, fornyet med FORNY_MIN tilbage).
    Registrene gemmes i inverterens hukommelse: der skrives kun ved forskel, raterne i trin á TRIN %, op højst hvert OP_S, mellem gem og fri højst
    hvert SKIFT_S, og højst SKRIV_DOEGN skrivninger pr. døgn – derefter fri (vinduerne fra) til midnat. Et stop skrives altid. Dine egne fem værdier
    (raterne, stop-SOC'erne og ladning fra nettet) huskes ved overtagelsen og gives tilbage, når Wattlas slipper ("slip")."""
    MAPPE, K, PLADS = "growatt_sph", "sph", "min_sph"
    FLAG = ("styret", "salg_stoppet")
    BF, GF, AC = "select.min_sph_battery_first_time_1", "select.min_sph_grid_first_time_1", "select.min_sph_battery_first_charge_from_grid"
    BF_RATE, BF_SOC = "number.min_sph_battery_first_charge_rate", "number.min_sph_battery_first_maximum_soc"
    GF_RATE, GF_SOC = "number.min_sph_grid_first_discharge_rate", "number.min_sph_grid_first_battery_minimum_soc"
    EGNE = (("egen_bf_rate", BF_RATE), ("egen_bf_soc", BF_SOC), ("egen_gf_rate", GF_RATE), ("egen_gf_soc", GF_SOC))
    EKSPORT = "number.min_sph_grid_export_limit"
    EKSPORT_VALG = "select.min_sph_limit_grid_export"
    TIDER = ("time.min_sph_battery_first_time_1_begin", "time.min_sph_battery_first_time_1_end", "time.min_sph_grid_first_time_1_begin",
             "time.min_sph_grid_first_time_1_end")  # (skrevet ud: opsætningens tjek finder navnene i teksten)
    SKRIVER = (BF, GF, AC, BF_RATE, BF_SOC, GF_RATE, GF_SOC, EKSPORT, *TIDER)
    KILDER = (BF, GF, AC, EKSPORT, EKSPORT_VALG, "sensor.min_sph_grid_voltage", "sensor.min_sph_total_house_load", "number.wattlas_fase_graense_a")
    VINDUE_MIN, FORNY_MIN = 90, 30
    TRIN, OP_S, SKIFT_S, SKRIV_DOEGN = 10, 180, 600, 40  # (op hvert 3. min som SPF: kernen hæver netladestrømmen 10 A pr. 30 s)

    def automationer(self) -> list[tuple[str, Any, list[str], int, str]]:
        return [("wattlas_sph_styring", self.styr, self.udloesere(), 1, "restart"),
                ("wattlas_sph_skrivninger_nulstil", self.nulstil, [], 0, "queued")]

    def udloesere(self) -> list[str]:
        return [*super().udloesere(), *self._salg_udloesere()]

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.BF)) and _har(self.L, self.N(self.AC))

    def salgstrin_w(self) -> float:
        """TRIN % i W."""
        return tal(self.st("number.wattlas_maks_afladeeffekt_w"), 0) * self.TRIN / 100

    def maks_netladestroem(self) -> float:
        """Enfaset: højst pladsen på én fase (fasegrænse × netspænding − husets forbrug) med 10 % ladetab, ÷ 50 V – og højst din ladeeffekt."""
        plads = tal(self.st("number.wattlas_fase_graense_a"), 0) * tal(self.i("sensor.min_sph_grid_voltage"), 0) - tal(
            self.i("sensor.min_sph_total_house_load"), 999999)
        return _floor(min(tal(self.st(MAKS_LADE_W), 0), max(0.0, plads) * 0.9) / V)

    # --- skrivninger (talte) ---
    def _budget(self) -> bool:
        return tal(self.st(self.h("skrivninger")), 0) < self.SKRIV_DOEGN

    async def _skriv(self, dom: str, tj: str, e: str, data: dict) -> None:
        await self.saet_tal("skrivninger", tal(self.st(self.h("skrivninger")), 0) + 1)  # (talt før: en fejlet skrivning tæller også)
        await self.kald(dom, tj, e, data)

    async def _valg(self, e: str, v: str) -> None:
        if self.i(e) != v or self.anden(e, v):
            await self._skriv("select", "select_option", e, {"option": v})
            if e == self.BF:  # (Wattlas' eget skift – ikke entitetens last_changed, som en genstart nulstiller: VM 7/12)
                self.hass.data[f"{DOMAIN}_sph_skift"] = self.L.nu().timestamp()

    async def _tal(self, e: str, v: float) -> None:
        if tal(self.i(e), -1) != v or self.anden(e, v):
            await self._skriv("number", "set_value", e, {"value": v})

    def _siden(self, e: str) -> float:
        """Sekunder siden inverterens entitet sidst skiftede (stor, når den ikke findes)."""
        s = self.hass.states.get(self.N(e))
        return (self.L.nu() - s.last_changed).total_seconds() if s is not None else 1e9

    async def _rate(self, e: str, v: int) -> None:
        """Ned med det samme, op højst hvert OP_S (hvert trin er en skrivning til inverterens hukommelse)."""
        nu = max(tal(self.i(e), -1), tal(self.sidst(e), -1))  # (HA kan vise en lavere rate end den, inverteren står på)
        if v <= nu or self._siden(e) >= self.OP_S:  # (ens: _tal skriver kun, hvis den seneste ordre var en anden)
            await self._tal(e, v)

    @staticmethod
    def _min(s: str) -> int | None:
        """"HH:MM(:SS)" → minutter efter midnat (ellers None)."""
        try:
            h, m = (int(x) for x in s.split(":")[:2])
        except (ValueError, AttributeError):
            return None
        return h * 60 + m if 0 <= h < 24 and 0 <= m < 60 else None

    def _vindue(self, m: str) -> tuple[bool, list[tuple[str, int]]]:
        """Vindue 1 for m (battery/grid): (skal laves forfra, [(tidens entitet, minutter)]). Det skal dække nu og højst slutte VINDUE_MIN frem
        (også efter midnat: gårsdagens vindue dækker ikke nu, eller slutter for langt fremme)."""
        nu = self.L.nu()
        n = nu.hour * 60 + nu.minute
        b, s = (self._min(self.i(f"time.min_sph_{m}_first_time_1_{x}")) for x in ("begin", "end"))
        slut = min(n + self.VINDUE_MIN, 23 * 60 + 59)
        if b is None or s is None or not b <= n <= s or s > n + self.VINDUE_MIN:
            b = max(0, n - 5)  # (start lidt før: inverterens ur må gå op til 5 min efter – styrekanal.SPH_UR_S)
            return True, [(f"time.min_sph_{m}_first_time_1_begin", b - b % 30), (f"time.min_sph_{m}_first_time_1_end", slut)]
        if s - n < self.FORNY_MIN and s != slut:
            return False, [(f"time.min_sph_{m}_first_time_1_end", slut)]
        return False, []

    async def _aaben(self, m: str, valg: str) -> None:
        """Vinduet m sættes/fornyes og slås til. Laves det forfra, mens det står til, slås det fra først (ellers dækker det et øjeblik hele døgnet)."""
        forfra, tider = self._vindue(m)
        if forfra and self.i(valg) == "Enabled":
            await self._valg(valg, "Disabled")
        for e, x in tider:
            if self._min(self.i(e)) != x:
                await self._skriv("time", "set_value", e, {"time": f"{x // 60:02d}:{x % 60:02d}:00"})
        await self._valg(valg, "Enabled")

    def _nu(self) -> str:
        """Det, inverteren gør nu (af Wattlas' vinduer): lad, gem, salg eller fri. Den seneste ordre gælder over en gammel visning (1.1.11)."""
        if self.sidst(self.GF) == "Enabled":
            return "salg"
        if self.sidst(self.BF) == "Enabled":
            return "lad" if self.sidst(self.AC) == "Enabled" else "gem"
        return "fri"

    async def stop_nu(self) -> None:
        """Netladningen slås fra: ladning fra nettet stoppes med det samme (batteriet holdes så, til styringen bestemmer andet)."""
        til = lambda e: self.i(e) == "Enabled" or self.anden(e, "Disabled")  # noqa: E731 (1.1.11: eller Wattlas har lige slået den til)
        if self.til("styret") and til(self.BF) and til(self.AC):
            await self._skriv("select", "select_option", self.AC, {"option": "Disabled"})

    def beslut(self) -> dict:
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_sph_battery_soc"), -1)
        styrer = self.styrer()
        overskud = tal(self.i("sensor.min_sph_pv_power_total"), 0) - tal(self.i("sensor.min_sph_total_house_load"), 0)
        lade, trin = tal(self.st(MAKS_LADE_W), 0), self.salgstrin_w()
        try:  # (i % af din maks. effekt – at 100 % i SPH er den, er antaget – i hele TRIN rundet ned)
            # (enfaset: højst pladsen på én fase lige nu – også når husets forbrug stiger, efter strømmen blev bestilt; som SPF)
            stroem = min(tal(self.st(self.h("netladestroem")), 0), self.maks_netladestroem())
            lad = int(min(100, _floor(min(stroem * V, lade) / lade * 100 / self.TRIN) * self.TRIN)) if lade > 0 else 0
            salg = int(min(100, _floor(effekt / trin) * self.TRIN)) if trin > 0 else 0
        except (OverflowError, ValueError):
            lad = salg = 0
        if not styrer:
            oensket = "slip"
        elif not 0 <= soc <= 100:
            oensket = "fri"  # (ukendt SOC: intet startes – et stop må ikke afhænge af målingen)
        elif self.saelg() and salg >= self.TRIN and soc > maal:
            oensket = "salg"
        elif self.til("netladning") and prog and lad >= self.TRIN and soc < maal:
            oensket = "lad"
        elif (soc <= maal or effekt < 50) and overskud < 200:
            oensket = "gem"
        else:
            oensket = "fri"
        nu = self._nu()
        if oensket != "slip" and not self._budget():
            oensket = "fri"  # (døgnets skrivninger er brugt: intet startes eller fornyes før midnat – vinduerne slås fra)
        elif {oensket, nu} == {"gem", "fri"} and self.L.nu().timestamp() - self.hass.data.get(f"{DOMAIN}_sph_skift", 0) < self.SKIFT_S:
            oensket = nu  # (højst hvert SKIFT_S mellem gem og fri – sol og sky skifter ofte)
        return {"tilstand": oensket, "lad": lad, "salg": salg, "maal": int(min(100, max(0, maal))), "styrer": styrer}

    async def styr(self, start: bool = False) -> None:
        b = self.beslut()
        tilstand = b["tilstand"]
        if not (_har(self.L, self.N(self.BF)) and _har(self.L, self.N(self.GF))):
            return  # (solax_modbus ikke klar – vinduerne udløber selv)
        if tilstand in ("lad", "gem", "salg") and not self.til("styret"):
            # dine egne værdier huskes, før Wattlas ændrer noget første gang (og flaget før den første skrivning – nødstoppets plan gemmes)
            egne = [tal(self.i(e), -1) for _k, e in self.EGNE]
            if not (all(0 <= x <= 100 for x in egne) and self.i(self.AC) in ("Enabled", "Disabled")):
                return
            for (k, _e), x in zip(self.EGNE, egne):
                await self.saet_tal(k, x)
            await self.saet_tal("egen_ac", 1 if self.i(self.AC) == "Enabled" else 0)
            await self.saet("styret", True)
        if tilstand == "lad":
            await self._valg(self.GF, "Disabled")
            await self._rate(self.BF_RATE, b["lad"])  # (raten og stop-SOC før ladningen slås til: aldrig en gammel, højere rate)
            await self._tal(self.BF_SOC, b["maal"])
            await self._valg(self.AC, "Enabled")
            await self._aaben("battery", self.BF)
        elif tilstand == "gem":
            await self._valg(self.GF, "Disabled")
            await self._valg(self.AC, "Disabled")  # (før vinduet: Battery First uden ladning fra nettet aflader ikke batteriet – antaget)
            # (viser HA "fra" lige efter Wattlas' egen ordre, er visningen bagud, eller registret tager ikke imod: nyt forsøg højst hvert SKIFT_S, ellers er døgnets skrivninger brugt på 40 min)
            if self.i(self.BF) == "Enabled" or self.anden(self.BF, "Enabled") or self.L.nu().timestamp() - self.hass.data.get(f"{DOMAIN}_sph_skift", 0) >= self.SKIFT_S:
                await self._aaben("battery", self.BF)
        elif tilstand == "salg":
            await self._valg(self.BF, "Disabled")
            await self._rate(self.GF_RATE, b["salg"])
            await self._tal(self.GF_SOC, b["maal"])  # (inverterens eget stop: planens mål, aldrig under reserven – batterisalget sætter det)
            await self._aaben("grid", self.GF)
        else:  # fri og slip: kun Wattlas' egne vinduer fra (de er kun Wattlas', når flaget står – ellers dine)
            if self.til("styret"):
                await self._valg(self.BF, "Disabled")
                await self._valg(self.GF, "Disabled")
            if tilstand == "slip":
                if self.til("styret"):
                    for k, e in self.EGNE:
                        await self._tal(e, tal(self.st(self.h(k)), 0))
                    await self._valg(self.AC, "Enabled" if tal(self.st(self.h("egen_ac")), 0) == 1 else "Disabled")
                    if self._givet_tilbage():
                        await self.saet("styret", False)
                if self.til("salg_stoppet"):  # et stoppet solsalg må ikke blive stående: din egen eksportgrænse tilbage
                    await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)

    def _givet_tilbage(self) -> bool:
        L = Laeser(self.hass)
        st = lambda e: L.st(self.N(e))  # noqa: E731
        return (st(self.BF) == "Disabled" and st(self.GF) == "Disabled" and all(tal(st(e), -1) == tal(self.st(self.h(k)), 0) for k, e in self.EGNE)
                and st(self.AC) == ("Enabled" if tal(self.st(self.h("egen_ac")), 0) == 1 else "Disabled"))

    async def nulstil(self, start: bool = False) -> None:
        """Dagens skrivninger nulstilles ved midnat (og ved start, hvis HA var slukket ved midnat) – som SPF."""
        idag = self.L.nu().date()
        if self.st(self.h("skrivninger_dato")) != str(idag):
            await self.saet_tal("skrivninger", 0)
            await self.kald("date", "set_value", self.h("skrivninger_dato"), {"date": idag}, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        """Wattlas' vinduer fra og dine egne fem værdier tilbage (kun mens Wattlas har overtaget – og vinduerne også, mens Wattlas kan have sat
        salgsvalget); eksportgrænsen tilbage. Vinduerne udløber også selv inden for VINDUE_MIN."""
        kald, tjek, mild = [], ["true"], ["true"]
        styret = self.husket("styret") == "on"
        if styret or self.salg_mulig():
            for e in (self.N(self.BF), self.N(self.GF)):
                kald.append(["select", "select_option", {"entity_id": e, "option": "Disabled"}, f"{{{{ has_value('{e}') and not is_state('{e}', 'Disabled') }}}}",
                             f"{{{{ has_value('{e}') }}}}"])  # (1.1.11: første gang også, når HA viser "fra" – ellers stod vinduet i op til VINDUE_MIN)
                tjek.append(f"is_state('{e}', 'Disabled')")
                mild.append(f"(not has_value('{e}') or is_state('{e}', 'Disabled'))")
        if styret:
            for k, e_ in self.EGNE:
                e, v = self.N(e_), tal(self.husket(k), 0)
                kald.append(["number", "set_value", {"entity_id": e, "value": v}, f"{{{{ is_number(states('{e}')) and states('{e}') | float(-1) != {v} }}}}",
                             f"{{{{ is_number(states('{e}')) }}}}"])
                tjek.append(f"states('{e}') | float(-1) == {v}")
                mild.append(f"(not is_number(states('{e}')) or states('{e}') | float(-1) == {v})")
            a, v = self.N(self.AC), "Enabled" if tal(self.husket("egen_ac"), 0) == 1 else "Disabled"
            kald.append(["select", "select_option", {"entity_id": a, "option": v}, f"{{{{ has_value('{a}') and not is_state('{a}', '{v}') }}}}",
                         f"{{{{ has_value('{a}') }}}}"])
            tjek.append(f"is_state('{a}', '{v}')")
            mild.append(f"(not has_value('{a}') or is_state('{a}', '{v}'))")
        k, t, m = self._slip_salg()
        return kald + k, "{{ " + " and ".join(tjek + [t]) + " }}", "{{ " + " and ".join(mild + [m]) + " }}"


def _noedstop(hass: HomeAssistant) -> bool:
    from .noedstop_plan import noedstop_aktiv
    return noedstop_aktiv(hass)


class SolaX(_Eksport):
    """SolaX X3-Hybrid G4 via solax_modbus: "Remotecontrol (mode 1)" med autorepeat i 10 min, fornyet hvert minut. 1.1.5 salg fra batteriet
    (eksperimentel): "Enabled Battery Control" med negativ effekt = batteriets afladning (solax_modbus regner inverterens effekt = mål − sol og
    klemmer selv eksporten ved Export Control User Limit og afladningen ved Selfuse Discharge Min SOC – står i koden, ikke målt)."""
    MAPPE, K, PLADS = "solax", "solax", "min_solax"
    FLAG = ("fjern_styret", "salg_stoppet")
    VALG = "select.min_solax_remotecontrol_power_control_mode_1"
    EFFEKT = "number.min_solax_remotecontrol_active_power_mode_1"
    GENTAG = "number.min_solax_remotecontrol_autorepeat_duration_mode_1_9"
    UDLOES = "button.min_solax_remotecontrol_trigger_mode_1_7"
    # 1.1.5: så længe SolaX selv holder hver kommando (solax_modbus: lokalt tal, standard 20 s, op til 8 t) – under salg altid 20 s, så et salg
    # stopper kort efter, at HA er død (din egen værdi gælder for netladningen som før)
    VARIGHED, VARIGHED_S = "number.min_solax_remotecontrol_duration_mode_1_8", 20
    EKSPORT = "number.min_solax_export_control_user_limit"
    SKRIVER = (VALG, EFFEKT, GENTAG, UDLOES, EKSPORT, VARIGHED)
    KILDER = (VALG, EKSPORT)

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.VALG))

    def udloesere(self) -> list[str]:
        return [*super().udloesere(), *self._salg_udloesere()]

    async def stop_nu(self) -> None:
        if self.til("fjern_styret") and self.i(self.VALG) == "Enabled Power Control":
            await self.kald("select", "select_option", self.VALG, {"option": "Disabled"}, fortsaet=True)
            await self.kald("button", "press", self.UDLOES, fortsaet=True)

    def beslut(self) -> dict:
        """Automationens variabler: tilstand (lad/gem/fri), effekten fra nettet og fjernstyringens valg."""
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_solax_battery_capacity"), -1)
        loft = min(tal(self.st(MAKS_LADE_W), 0), 30000)  # (solax_modbus tager højst 30000 W)
        watt = _floor(min(tal(self.st(self.h("netladestroem")), 0) * V, loft) / 100) * 100  # (hele 100 W, aldrig over loftet)
        styrer = self.styrer()
        overskud = tal(self.i("sensor.min_solax_pv_power_total"), 0) - tal(self.i("sensor.min_solax_house_load"), 0)
        # 1.1.5 salg: programmets effekt = batteriets afladning (hele 100 W, højst din maks. afladeeffekt og 30000 W)
        salg = _floor(min(effekt, tal(self.st("number.wattlas_maks_afladeeffekt_w"), 0), 30000) / 100) * 100
        if styrer and self.saelg() and salg >= 100 and soc > maal and er_tal(self.i(self.VARIGHED)):  # (uden varigheden: intet salg)
            tilstand = "salg"  # (kun når Wattlas styrer: aldrig i skygge, med styringen fra eller imod nødstoppet)
        elif styrer and self.til("netladning") and prog and watt >= 100 and 0 <= soc < maal:
            tilstand = "lad"
        elif styrer and overskud >= 200 and self.solsalg_foerst() and "Enabled Feedin Priority" in self.valgene(self.VALG) and er_tal(
                self.i(self.VARIGHED)):  # 1.1.17: solen sælges, batteriet venter
            tilstand = "solsalg"
        elif styrer and (soc <= maal or effekt < 50) and overskud < 200 and not self.solsalg_slipper():
            tilstand = "gem"
        else:
            tilstand = "fri"
        valg = {"lad": "Enabled Power Control", "salg": "Enabled Battery Control",
                "solsalg": "Enabled Feedin Priority"}.get(tilstand, "Enabled No Discharge")
        return {"tilstand": tilstand, "watt": -salg if tilstand == "salg" else watt, "valg": valg, "soc": soc, "styrer": styrer}

    async def styr(self, start: bool = False) -> None:
        b = self.beslut()
        tilstand, watt, valg, soc, styrer = b["tilstand"], b["watt"], b["valg"], b["soc"], b["styrer"]
        if not (_har(self.L, self.N(self.VALG)) and self.hass.states.get(self.N(self.EFFEKT)) is not None
                and self.hass.states.get(self.N(self.UDLOES)) is not None and soc >= 0):
            return
        if tilstand in ("lad", "gem", "salg", "solsalg"):
            if tilstand in ("lad", "salg") and abs(tal(self.i(self.EFFEKT), -1) - watt) >= 1:
                await self.kald("number", "set_value", self.EFFEKT, {"value": watt})
            if tilstand in ("salg", "solsalg") and tal(self.i(self.VARIGHED), -1) != self.VARIGHED_S:  # (din egen kan være timer: så holdt ordren, når HA dør)
                await self.kald("number", "set_value", self.VARIGHED, {"value": self.VARIGHED_S})
            if self.i(self.VALG) != valg:
                await self.kald("select", "select_option", self.VALG, {"option": valg})
            # gentagelsen fornyes hvert minut i 10 min ad gangen; går HA ned, holder den op, og SolaX går tilbage til egen drift
            if tal(self.i(self.GENTAG), 0) != 600:
                await self.kald("number", "set_value", self.GENTAG, {"value": 600})
            await self.saet("fjern_styret", True)
            await self.kald("button", "press", self.UDLOES)
            return
        if self.til("fjern_styret"):
            await self.kald("select", "select_option", self.VALG, {"option": "Disabled"}, fortsaet=True)
            await self.kald("number", "set_value", self.GENTAG, {"value": 0}, fortsaet=True)
            await self.kald("button", "press", self.UDLOES)
            await self.saet("fjern_styret", False)
        if not styrer and self.til("salg_stoppet"):
            await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        kald, tjek, mild = [], ["true"], ["true"]
        if self.husket("fjern_styret") == "on" or self.salg_mulig():  # (1.1.5: også før kanalens første salgsskrivning)
            v, g, u = self.N(self.VALG), self.N(self.GENTAG), self.N(self.UDLOES)
            kald += [["select", "select_option", {"entity_id": v, "option": "Disabled"}, f"{{{{ has_value('{v}') and not is_state('{v}', 'Disabled') }}}}"],
                     ["number", "set_value", {"entity_id": g, "value": 0}, f"{{{{ is_number(states('{g}')) and states('{g}') | float(0) != 0 }}}}"],
                     # (knappen sender valget – kun, hvis det er ændret efter sidste tryk: ellers et nyt tryk hvert minut)
                     ["button", "press", {"entity_id": u}, f"{{{{ states('{u}') != 'unavailable' and as_timestamp(states('{u}'), 0) < "
                      f"[as_timestamp(states.{v}.last_changed, 0) if states.{v} else 0, as_timestamp(states.{g}.last_changed, 0) if states.{g} else 0] | max }}}}"]]
            tjek.append(f"is_state('{v}', 'Disabled')")
            mild.append(f"(not has_value('{v}') or is_state('{v}', 'Disabled'))")
        k, t, m = self._slip_salg()
        return kald + k, "{{ " + " and ".join(tjek + [t]) + " }}", "{{ " + " and ".join(mild + [m]) + " }}"


class Sofar(_Eksport):
    """Sofar HYD via solax_modbus: Passive Mode med 10 minutters timeout ("Return to Previous Mode"); tre tal sendes med en knap hvert minut.
    1.1.5 salg fra batteriet (eksperimentel): batteriets mindste og største effekt begge = −programmets effekt (batteriet aflader netop dén –
    nettets mål, hvis fortegn ikke er kendt, kan så ikke flytte det); positiv = ladning er antaget, som for netladningen."""
    MAPPE, K, PLADS = "sofar", "sofar", "min_sofar"
    FLAG = ("fjern_styret", "salg_stoppet")
    # (fjernelsen venter ikke på, at Passive Mode er forladt: Wattlas skifter aldrig selv tilbage, Sofars timeout gør det inden for 10 min –
    #  længere end loftet. Flagene slukkes først, når "fri" er sendt og eksportgrænsen skrevet. Stubbens tjek i slip() forbliver strengt)
    SELV_TILBAGE = True
    TILSTAND = "select.min_sofar_energy_storage_mode"
    MAKS, MINDST, NET = "number.min_sofar_passive_maximum_battery_power", "number.min_sofar_passive_minimum_battery_power", "number.min_sofar_passive_desired_grid_power"
    SEND, TIMEOUT_KNAP = "button.min_sofar_passive_update_battery_charge_discharge", "button.min_sofar_passive_update_timeout"
    EKSPORT, EKSPORT_VALG, EKSPORT_KNAP = "number.min_sofar_feedin_maximum_power", "select.min_sofar_feedin_limitation_mode", "button.min_sofar_feedin_update"
    SKRIVER = (TILSTAND, MAKS, MINDST, NET, SEND, TIMEOUT_KNAP, "select.min_sofar_passive_timeout", "select.min_sofar_passive_timeout_action",
               EKSPORT, EKSPORT_KNAP)
    KILDER = (TILSTAND, EKSPORT, EKSPORT_VALG)

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.TILSTAND))

    def udloesere(self) -> list[str]:
        return [*super().udloesere(), *self._salg_udloesere()]

    async def stop_nu(self) -> None:
        if self.til("fjern_styret") and tal(self.i(self.MINDST), 0) > 0:
            await self.kald("number", "set_value", self.MINDST, {"value": 0}, fortsaet=True)
            await self.kald("button", "press", self.SEND, fortsaet=True)

    def _graenser(self, styrer: bool = False) -> tuple[float, float]:
        """(loft, aflad): maks. lade- og afladeeffekt, højst 20000 W (solax_modbus). Mangler grænserne (integrationen død), bruges loftet,
        når Wattlas ikke styrer, så "fri" (din egen drift tilbage) altid kan sendes; mens Wattlas styrer, kræves de (0 = intet sendes)."""
        std = 0 if styrer else 20000
        return min(tal(self.st(MAKS_LADE_W), std), 20000), min(tal(self.st("number.wattlas_maks_afladeeffekt_w"), std), 20000)

    def beslut(self) -> dict:
        """Automationens variabler: tilstand (lad/gem/fri) og de tre tal [net-mål, mindste, største batterieffekt]."""
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_sofar_battery_capacity_total"), -1)
        styrer = self.styrer()
        loft, aflad = self._graenser(styrer)
        watt = _floor(min(tal(self.st(self.h("netladestroem")), 0) * V, loft) / 100) * 100
        salg = _floor(min(effekt, aflad) / 100) * 100  # 1.1.5: programmets effekt = batteriets afladning (hele 100 W, højst aflad ≤ 20000)
        if styrer and self.saelg() and salg >= 100 and soc > maal:
            tilstand = "salg"  # (kun når Wattlas styrer: aldrig i skygge, med styringen fra eller imod nødstoppet)
        elif styrer and self.til("netladning") and prog and watt >= 100 and 0 <= soc < maal:
            tilstand = "lad"
        elif styrer and (soc <= maal or effekt < 50):
            tilstand = "gem"
        else:
            tilstand = "fri"
        # [net-mål, mindste, største batterieffekt] (W, positiv = ladning)
        tal_ = ([0, watt, loft] if tilstand == "lad" else [0, 0, loft] if tilstand == "gem" else [0, -salg, -salg] if tilstand == "salg"
                else [0, -aflad, loft])
        return {"tilstand": tilstand, "tal": tal_, "soc": soc, "styrer": styrer, "loft": loft, "aflad": aflad}

    async def styr(self, start: bool = False) -> None:
        from .kilder import as_timestamp
        b = self.beslut()
        tilstand, tal_, soc, styrer, loft, aflad = b["tilstand"], b["tal"], b["soc"], b["styrer"], b["loft"], b["aflad"]
        if not (_har(self.L, self.N(self.TILSTAND)) and loft > 0 and aflad > 0 and soc >= 0
                and self.hass.states.get(self.N(self.SEND)) is not None and self.hass.states.get(self.N(self.TIMEOUT_KNAP)) is not None):
            return
        overtag = styrer and self.i(self.TILSTAND) != "Passive Mode"
        sendes = tal_ if styrer else [0, -aflad, loft]
        if styrer or self.til("fjern_styret"):
            if styrer:  # flaget først: afbrydes kørslen midt i, giver den næste inverteren tilbage
                await self.saet("fjern_styret", True)
            # tallene sættes altid lige før knappen (største først, så mindste aldrig er over største)
            await self.kald("number", "set_value", self.MAKS, {"value": sendes[2]})
            await self.kald("number", "set_value", self.MINDST, {"value": sendes[1]})
            await self.kald("number", "set_value", self.NET, {"value": sendes[0]})
            # timeouten: ved hver overtagelse, efter at flaget skiftede (en afbrudt kørsel sender den igen), ellers én gang i timen
            tryk = as_timestamp(self.i(self.TIMEOUT_KNAP), 0)
            flag = self.hass.states.get(self.h("fjern_styret"))
            if styrer and (overtag or tryk < (flag.last_changed.timestamp() if flag else 0) or self.L.nu().timestamp() - tryk > 3600):
                await self.kald("select", "select_option", "select.min_sofar_passive_timeout", {"option": "10 Minutes"})
                await self.kald("select", "select_option", "select.min_sofar_passive_timeout_action", {"option": "Return to Previous Mode"})
                await self.kald("button", "press", self.TIMEOUT_KNAP)
            await self.kald("button", "press", self.SEND)
            if overtag:  # først nu: så kører inverteren aldrig på gamle Passive-tal eller uden timeout
                await self.kald("select", "select_option", self.TILSTAND, {"option": "Passive Mode"})
            if not styrer:
                await self.saet("fjern_styret", False)
        if not styrer and self.til("salg_stoppet"):
            await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        """"Fri" sendes én gang (som når styringen slippes), og Sofars egen timeout går tilbage til den tidligere tilstand inden for 10 min.
        Tallene sendes kun, så længe de ikke står der: en ny afsendelse ville forny Passive-timeouten."""
        kald, tjek, mild = [], ["true"], ["true"]
        if self.husket("fjern_styret") == "on" or self.salg_mulig():  # (1.1.5: også før kanalens første salgsskrivning)
            loft, aflad = self._graenser()
            ts, mk, mn, net, s = (self.N(x) for x in (self.TILSTAND, self.MAKS, self.MINDST, self.NET, self.SEND))
            # (1.1.5: også det største – et salg med hele afladeeffekten har allerede det mindste = −aflad, men det største = −aflad)
            ikke_sendt = f"{{{{ states('{mn}') | float(0) != {-aflad} or states('{mk}') | float(0) != {loft} }}}}"
            # (knappen kun, hvis tallene er sat efter sidste tryk: hvert minut ville den forny timeouten)
            sat = f"[as_timestamp(states.{mn}.last_changed, 0) if states.{mn} else 0, as_timestamp(states.{mk}.last_changed, 0) if states.{mk} else 0] | max"
            kald += [["number", "set_value", {"entity_id": mk, "value": loft}, ikke_sendt],
                     ["number", "set_value", {"entity_id": net, "value": 0}, ikke_sendt],
                     ["number", "set_value", {"entity_id": mn, "value": -aflad}, ikke_sendt],
                     ["button", "press", {"entity_id": s}, f"{{{{ states.{mn} is not none and as_timestamp(states('{s}'), 0) < {sat} }}}}"]]
            tjek.append(f"not is_state('{ts}', 'Passive Mode')")
            mild.append(f"(not has_value('{ts}') or not is_state('{ts}', 'Passive Mode'))")
        k, t, m = self._slip_salg()
        return kald + k, "{{ " + " and ".join(tjek + [t]) + " }}", "{{ " + " and ".join(mild + [m]) + " }}"


class Solis(_Eksport):
    """Solis via solax_modbus: Remote Dispatch (Prepare, 2 s, Apply; fornyes hvert minut, udløber selv efter 5 min). 1.1.5 salg fra batteriet
    (eksperimentel): "Battery Charge" med negativ Dispatch Power = batteriets afladning (solax_modbus' kode; set virke af en tredjepart på én
    enfaset S5-EH1P6K-L – ikke af os), Dispatch SOC Minimum = programmets mål (inverterens eget stop – antaget), ladning fra nettet Disallow."""
    MAPPE, K, PLADS = "solis", "solis", "min_solis"
    FLAG = ("fjern_styret", "salg_stoppet")
    VALG, EFFEKT = "select.min_solis_dispatch_control_mode", "number.min_solis_dispatch_power"
    PREP, APPLY, SLUK = "button.min_solis_prepare_remote_dispatch", "button.min_solis_apply_remote_dispatch", "button.min_solis_disable_remote_dispatch"
    EKSPORT, EKSPORT_VALG = "number.min_solis_backflow_power", "select.min_solis_backflow_power_switch"
    SKRIVER = (VALG, EFFEKT, PREP, APPLY, SLUK, EKSPORT, "number.min_solis_dispatch_failsafe_interval", "select.min_solis_dispatch_grid_charging",
               "number.min_solis_dispatch_soc_minimum", "number.min_solis_dispatch_soc_maximum")
    KILDER = (APPLY, EKSPORT, EKSPORT_VALG)
    PAUSE = 2  # Solis skal have tid til at slå Remote Dispatch til, før kommandoen sendes (målt i solax_modbus)

    def tilg_netladning(self) -> bool:
        return self.hass.states.get(self.N(self.APPLY)) is not None

    def udloesere(self) -> list[str]:
        return [*super().udloesere(), *self._salg_udloesere()]

    async def stop_nu(self) -> None:
        # (1.1.5: salget er også "Battery Charge" – netladningens "fra" stopper det ikke; kanalens styring gør, når salgsvalget er væk)
        if self.til("fjern_styret") and self.i(self.VALG) == "Battery Charge" and not self.saelg():
            await self.kald("button", "press", self.SLUK, fortsaet=True)
            await self.saet("fjern_styret", False)

    def tilg_solsalg(self) -> bool:  # (kun når "Backflow Power Switch" allerede står på "On …")
        return er_tal(self.i(self.EKSPORT)) and self.i(self.EKSPORT_VALG).startswith("On")

    async def styr(self, start: bool = False) -> None:
        from .kilder import as_timestamp
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_solis_battery_soc"), -1)
        loft = min(tal(self.st(MAKS_LADE_W), 0), 24000)  # (solax_modbus tager højst 24000 W)
        watt = _floor(min(tal(self.st(self.h("netladestroem")), 0) * V, loft) / 100) * 100
        styrer = self.styrer()
        overskud = tal(self.i("sensor.min_solis_pv_total_power"), 0) - tal(self.st("sensor.wattlas_solis_husforbrug"), 0)
        # 1.1.5 salg: programmets effekt = batteriets afladning (hele 100 W, højst din maks. afladeeffekt og 24000 W)
        salg = _floor(min(effekt, tal(self.st("number.wattlas_maks_afladeeffekt_w"), 0), 24000) / 100) * 100
        if styrer and self.saelg() and salg >= 100 and soc > maal:
            tilstand = "salg"  # (kun når Wattlas styrer: aldrig i skygge, med styringen fra eller imod nødstoppet)
        elif styrer and self.til("netladning") and prog and watt >= 100 and 0 <= soc < maal:
            tilstand = "lad"
        elif styrer and overskud >= 200 and self.solsalg_foerst():  # 1.1.17: solen sælges, batteriet venter
            tilstand = "gem"
        elif styrer and (soc <= maal or effekt < 50) and overskud < 200 and not self.solsalg_slipper():
            tilstand = "gem"
        else:
            tilstand = "fri"
        valg = "Battery Charge" if tilstand in ("lad", "salg") else "Battery Hold"
        har = lambda e: self.hass.states.get(self.N(e)) is not None  # noqa: E731
        if not (har(self.APPLY) and har(self.PREP) and har(self.VALG) and soc >= 0
                and tal(self.i("sensor.min_solis_remote_dispatch_function_version"), 0) >= 1):
            return
        if tilstand in ("lad", "gem", "salg"):
            # tallene ligger kun i Home Assistant, til "Apply" sender dem
            if tal(self.i("number.min_solis_dispatch_failsafe_interval"), 0) != 5:
                await self.kald("number", "set_value", "number.min_solis_dispatch_failsafe_interval", {"value": 5})
            if self.i(self.VALG) != valg:
                await self.kald("select", "select_option", self.VALG, {"option": valg})
            w = watt if tilstand == "lad" else -salg if tilstand == "salg" else 0
            if abs(tal(self.i(self.EFFEKT), -1) - w) >= 1:
                await self.kald("number", "set_value", self.EFFEKT, {"value": w})
            net = "Disallow" if tilstand == "salg" else "Allow"  # (salg: aldrig ladning fra nettet i samme ordre)
            if self.i("select.min_solis_dispatch_grid_charging") != net:
                await self.kald("select", "select_option", "select.min_solis_dispatch_grid_charging", {"option": net})
            bund = int(min(100, max(0, maal))) if tilstand == "salg" else 0
            if tal(self.i("number.min_solis_dispatch_soc_minimum"), -1) != bund:
                await self.kald("number", "set_value", "number.min_solis_dispatch_soc_minimum", {"value": bund})
            if tal(self.i("number.min_solis_dispatch_soc_maximum"), -1) != 100:
                await self.kald("number", "set_value", "number.min_solis_dispatch_soc_maximum", {"value": 100})
            await self.saet("fjern_styret", True)
            # Prepare, medmindre den allerede er trykket efter sidste Disable og fulgt af en Apply – og hvert 10. minut, ved HA-start,
            # og når målingerne modsiger ordren (inverteren er genstartet og har glemt den)
            d, pr, a = (as_timestamp(self.i(x), 0) for x in (self.SLUK, self.PREP, self.APPLY))
            if (not d < pr < a or self.L.nu().minute % 10 == 0 or start
                    or self.L.attr("sensor.emhass_maalekilde", "balance_ok") is False):
                await self.kald("button", "press", self.PREP)
                await asyncio.sleep(self.PAUSE)
            await self.kald("button", "press", self.APPLY)
            return
        if self.til("fjern_styret"):  # kun Wattlas' egen Remote Dispatch slås fra – har du selv slået den til, røres den ikke
            await self.kald("button", "press", self.SLUK)
            await self.saet("fjern_styret", False)
        if not styrer and self.til("salg_stoppet"):
            await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        """Remote Dispatch slås fra (ellers udløber den selv efter 5 min) – kun hvis Disable ikke allerede er trykket efter sidste Apply."""
        kald, tjek, mild = [], ["true"], ["true"]
        if self.husket("fjern_styret") == "on" or self.salg_mulig():  # (1.1.5: også før kanalens første salgsskrivning)
            s, a = self.N(self.SLUK), self.N(self.APPLY)
            sendt = f"as_timestamp(states('{s}'), 0) > as_timestamp(states('{a}'), 0)"
            kald.append(["button", "press", {"entity_id": s}, f"{{{{ states('{s}') != 'unavailable' and not ({sendt}) }}}}"])
            tjek.append(sendt)
            mild.append(f"({sendt} or not has_value('{a}'))")
        k, t, m = self._slip_salg()
        return kald + k, "{{ " + " and ".join(tjek + [t]) + " }}", "{{ " + " and ".join(mild + [m]) + " }}"


class Huawei(Kanal):
    """Huawei SUN2000 + LUNA2000 via Huawei Solar: tvungen netladning i 10 min ad gangen (fornyes hvert 5. min) og batteriets højeste
    afladeeffekt efter det aktive program (din egen huskes og sættes tilbage). Solsalg = inverterens salgsloft. 1.1.5 salg fra batteriet
    (eksperimentel): tvungen afladning (huawei_solar.forcible_discharge) med programmets effekt i 10 min ad gangen, fornyet hvert 5. min og ved
    hver ændring – dør HA, stopper batteriet selv inden for 10 min (antaget som for den tvungne ladning). Effekten er batteriets afladning
    (eksporten = effekten − huset); afladeeffekten følger programmet (afladegraense), så den ikke klemmer salget."""
    MAPPE, K, PLADS = "huawei", "huawei", "min_huawei"
    PLADSER = ("min_huawei", "min_luna", "min_hmaaler", "min_emma")  # (inverter, batterier, elmåler, EMMA)
    FLAG = ("tvangsladning", "afladegraense_sat", "salg_stoppet", "tvangsafladning")
    SOC, NET = "sensor.min_luna_state_of_capacity", "switch.min_luna_charge_from_grid"
    LADE, AFLADE = "number.min_luna_maximum_charging_power", "number.min_luna_maximum_discharging_power"
    SALG_ENHED, SALG_TILG = "sensor.min_huawei_input_power", "sensor.min_huawei_input_power"
    SKRIVER = (NET, AFLADE, SOC, "sensor.min_huawei_input_power")  # (tjenesterne skriver til enhederne bag SOC og indgangseffekten)
    KILDER = (NET, LADE, SALG_TILG)

    def automationer(self) -> list[tuple[str, Any, list[str], int, str]]:
        return [("wattlas_huawei_netladning", self.netladning,
                 [self.h("netladning"), self.h("netladestroem"), *(self.h(f"p{i}") for i in range(1, 7)), *self._salg_udloesere(),
                  STYRING, OVERTAGET], 5, "queued"),  # (1.1.5: et salg stopper straks, når Wattlas slipper)
                ("wattlas_huawei_afladegraense", self.afladegraense, [STYRING, OVERTAGET], 1, "queued")]

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.NET))

    async def stop_nu(self) -> None:
        if self.til("tvangsafladning"):  # (1.1.5: netladningens "fra" stopper ikke et salg – netladningens styring gør, når salget er slut)
            return
        try:
            await self._stop(self.enhed(self.SOC), self.st(self.h("tvangsladning")) != "off")
        except HomeAssistantError:  # (ladningen er stoppet; fejlede Charge from grid, står flaget, og styringens næste kørsel slår den fra)
            _LOGGER.warning("Wattlas huawei: Charge from grid kunne ikke slås fra – prøves igen", exc_info=True)

    async def _stop(self, batteri: str | None, kontakt: bool) -> None:
        """Den tvungne ladning stoppes, og Charge from grid slås fra, når Wattlas selv har tændt den (kontakt: "tvangsladning" stod til – den
        tændes kun under det flag). Flaget til sidst: stoppet her, så sender styringen ikke en stop-kommando mere; fejler kontakten, står det."""
        try:
            await self.tjeneste("huawei_solar", "stop_forcible_charge", {"device_id": batteri})
            stoppet = True
        except HomeAssistantError:
            _LOGGER.warning("Wattlas huawei: stop_forcible_charge fejlede – prøves igen", exc_info=True)
            stoppet = False
        if kontakt and self.i(self.NET) == "on":
            await self.kald("switch", "turn_off", self.NET)
        await self.saet("tvangsladning", False)
        # (1.1.5: stop_forcible_charge stopper også en tvungen afladning – flaget står, til stoppet er gået igennem: næste kørsel prøver igen)
        if stoppet and self.til("tvangsafladning"):
            await self.saet("tvangsafladning", False)

    def tilg_solsalg(self) -> bool:
        return _har(self.L, self.N(self.SALG_TILG))

    async def solsalg(self, til: bool) -> None:
        w = 0
        if til:
            try:
                w = int(tal(self.st("number.wattlas_maks_eksport_w"), 0))
            except (OverflowError, ValueError):  # (| int(0))
                w = 0
        if not til:
            await self.saet("salg_stoppet", True)  # (før loftet: dør integrationen imellem, giver nødstoppet salget tilbage)
        try:
            await self.tjeneste("huawei_solar", "set_maximum_feed_grid_power", {"device_id": self.enhed(self.SALG_ENHED), "power": w})
        except Exception:
            if not til:  # (fejlede loftet, viser kontakten salg igen, så kernen prøver igen)
                await self.saet("salg_stoppet", False)
            raise
        if til:
            await self.saet("salg_stoppet", False)

    def tilg_netladestroem(self) -> bool:
        return er_tal(self.L.attr(self.N(self.LADE), "max"))

    def maks_netladestroem(self) -> float:
        return _floor(tal(self.L.attr(self.N(self.LADE), "max"), 0) / V)

    def _lad(self) -> tuple[bool, int]:
        """(lad, watt): kernen beder om netladning i det aktive program, og batteriet er under programmets SOC."""
        p, maal, _effekt, prog = self.program()
        soc = tal(self.i(self.SOC), 101)
        try:
            watt = int(min(tal(self.st(self.h("netladestroem")), 0) * V, tal(self.L.attr(self.N(self.LADE), "max"), 0)))
        except (OverflowError, ValueError):
            watt = 0
        # (bevidst forskel fra YAML: ikke mens stubbens nødstop har overtaget)
        return self.st(STYRING) == "on" and not _noedstop(self.hass) and self.til("netladning") and prog and watt >= 100 and soc < maal, watt

    def _salg(self) -> int:
        """1.1.5 salg fra batteriet: effekten (W, hele 10 W, højst batteriets maks. afladeeffekt) – 0 = intet salg. Kun når Wattlas styrer,
        batterisalgets valg og flag står, og batteriet er over programmets SOC-mål."""
        _p, maal, effekt, _prog = self.program()
        soc = tal(self.i(self.SOC), -1)
        try:
            w = int(_floor(min(effekt, tal(self.L.attr(self.N(self.AFLADE), "max"), 0)) / 10) * 10)
        except (OverflowError, ValueError):
            w = 0
        return w if self.styrer() and self.saelg() and w >= 100 and soc > maal else 0

    async def netladning(self, start: bool = False) -> None:
        """Lader fra nettet i 10 min ad gangen, mens kernen beder om det, og kun op til det aktive programs SOC (mode queued, hvert 5. min).
        1.1.5: sælger fra batteriet på samme måde (tvungen afladning i 10 min ad gangen) – kun én tvungen ordre ad gangen."""
        lad, watt = self._lad()
        batteri = self.enhed(self.SOC)
        if not (_har(self.L, self.N(self.NET)) and batteri not in (None, "None", "")):
            return
        if not lad and self._salg():
            if self.st(self.h("tvangsladning")) != "off":  # (netladningen stoppes først)
                await self._stop(batteri, True)
            # (før ordren: dør integrationen imellem, stopper nødstoppet afladningen)
            await self.saet("tvangsafladning", True)
            if not (w := self._salg()):  # gentjek efter hver ventetid (som ladningen)
                await self._stop(batteri, False)
                return
            await self.tjeneste("huawei_solar", "forcible_discharge", {"device_id": batteri, "duration": 10, "power": w})
            if not self._salg():
                await self._stop(batteri, False)
            return
        if lad:
            if self.til("tvangsafladning"):  # (1.1.5: et salg stoppes, før der lades)
                await self._stop(batteri, False)
            # (før kontakten og ordren: dør integrationen imellem, stopper nødstoppet ladningen og slår kontakten fra)
            await self.saet("tvangsladning", True)
            if self.i(self.NET) != "on":
                await self.kald("switch", "turn_on", self.NET)
            # gentjek efter hver ventetid (fund 20): kernen kan have stoppet netladningen imens (stop_nu venter ikke på køen) – så stoppes der
            # efter den sidste ordre, også hvis stop_nu allerede har slukket flaget
            if not self._lad()[0]:
                await self._stop(batteri, True)
                return
            await self.tjeneste("huawei_solar", "forcible_charge", {"device_id": batteri, "duration": 10, "power": watt})
            if not self._lad()[0]:
                await self._stop(batteri, True)
            return
        # kun hvis Wattlas selv har startet en ladning – hver kommando er flere skrivninger. Charge from grid røres ellers ikke (bevidst forskel
        # fra YAML, fund 19: i skygge, med styringen fra og uden Wattlas' ladning er den din)
        if self.st(self.h("tvangsladning")) != "off" or self.til("tvangsafladning"):
            await self._stop(batteri, True)

    def _aflad(self) -> tuple[float, float, float, int]:
        """(soc, loft, nu, ønsket afladeeffekt): 0 W ved/under programmets SOC (gem batteriet), ellers programmets effekt, højst loftet."""
        p = periode(self.L.nu().hour)
        soc = tal(self.i(self.SOC), -1)
        bund = tal(self.st(self.h(f"p{p}_soc")), 15)
        loft = tal(self.L.attr(self.N(self.AFLADE), "max"), 0)
        nu = tal(self.i(self.AFLADE), -1)
        try:
            oensket = 0 if soc <= bund else int(round(min(tal(self.st(self.h(f"p{p}_power")), 0), loft), -1))
        except (OverflowError, ValueError):
            oensket = 0
        return soc, loft, nu, oensket

    async def afladegraense(self, start: bool = False) -> None:
        """Mens Wattlas styrer: batteriets højeste afladeeffekt efter det aktive program (din egen huskes første gang). Uden for styringen gives
        dine egne indstillinger tilbage (afladeeffekt og salg). Mode queued, hvert minut."""
        soc, loft, nu, oensket = self._aflad()
        if not (soc >= 0 and loft > 0 and nu >= 0):
            return
        if self.styrer():
            if not self.til("afladegraense_sat"):  # din egen indstilling huskes, før Wattlas ændrer den første gang
                await self.saet_tal("egen_afladeeffekt", nu)
                await self.saet("afladegraense_sat", True)
            if abs(nu - oensket) > 50:
                await self.kald("number", "set_value", self.AFLADE, {"value": oensket})
            return
        if self.til("afladegraense_sat"):  # Wattlas styrer ikke længere: din egen indstilling tilbage, én gang
            await self.kald("number", "set_value", self.AFLADE, {"value": min(tal(self.st(self.h("egen_afladeeffekt")), 0), loft)})
            await self.saet("afladegraense_sat", False)
        if self.til("salg_stoppet"):  # stoppede Wattlas solsalget, må det ikke blive stående: salg tilbage til den tilladte eksport
            await self.kald("switch", "turn_on", "switch.wattlas_solsalg", fortsaet=True, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        """Wattlas' netladning stoppes (kun mens "lad fra nettet" står til – ellers en stop-kommando hvert minut), din egen afladeeffekt og dit
        salg tilbage. Den tvungne ladning stopper også selv inden for 10 min. Charge from grid kun, når Wattlas har tændt den (fund 19)."""
        kald, tjek, mild = [], ["true"], ["true"]
        n = self.N(self.NET)
        if self.husket("tvangsladning") != "off":
            kald.append(["huawei_solar", "stop_forcible_charge", {"device_id": self.enhed(self.SOC)}, f"{{{{ is_state('{n}', 'on') }}}}"])
            kald.append(["switch", "turn_off", {"entity_id": n}, f"{{{{ is_state('{n}', 'on') }}}}"])
            tjek.append(f"not is_state('{n}', 'on')")
        if self.husket("tvangsafladning") == "on" or self.salg_mulig():
            # 1.1.5 salget: den tvungne afladning kan ikke læses tilbage – intet "hvis": stubben sender stoppet, til det er gået igennem én gang
            # (som salgsloftet). Batteriet stopper også selv inden for 10 min
            kald.append(["huawei_solar", "stop_forcible_charge", {"device_id": self.enhed(self.SOC)}])
        if self.husket("afladegraense_sat") == "on":
            a = self.N(self.AFLADE)
            v = min(tal(self.husket("egen_afladeeffekt"), 0), tal(self.L.attr(a, "max"), 0) or tal(self.husket("egen_afladeeffekt"), 0))
            kald.append(["number", "set_value", {"entity_id": a, "value": v}, f"{{{{ is_number(states('{a}')) and states('{a}') | float(-1) != {v} }}}}"])
            tjek.append(f"states('{a}') | float(-1) == {v}")
            mild.append(f"(not is_number(states('{a}')) or states('{a}') | float(-1) == {v})")
        # (salgsloftet kan ikke læses tilbage, så det har intet "hvis": stubben sender det én gang, til det er gået igennem (fund 16/17) – og
        # kun, når den tilladte eksport kendes; uden integrationen findes indstillingen ikke, og 0 W ville stoppe salget i stedet for at give det tilbage)
        if self.husket("salg_stoppet") == "on" and er_tal(m := self.husket_tal("number.wattlas_maks_eksport_w")):
            kald.append(["huawei_solar", "set_maximum_feed_grid_power", {"device_id": self.enhed(self.SALG_ENHED), "power": int(float(m))}])
        return kald, "{{ " + " and ".join(tjek) + " }}", "{{ " + " and ".join(mild) + " }}"


class HuaweiEmma(Huawei):
    """Huawei med EMMA: som Huawei, men salgsloftet sættes i EMMA'en (findes kun, hvis den kan begrænse salget)."""
    MAPPE = "huawei_emma"
    SALG_ENHED, SALG_TILG = "sensor.min_emma_feed_in_power", "number.min_emma_maximum_feed_grid_power"
    SKRIVER = (Huawei.NET, Huawei.AFLADE, Huawei.SOC, "sensor.min_emma_feed_in_power")
    KILDER = (Huawei.NET, Huawei.LADE, SALG_TILG)


SPF_MAALINGER = (  # (navn, Solar Assistants emne, enhed, device_class) – før MQTT-sensorer i kanalens YAML
    ("soc", "total/battery_state_of_charge", "%", "battery"), ("batteri", "total/battery_power", "W", "power"),
    ("sol", "inverter_1/pv_power", "W", "power"), ("forbrug", "inverter_1/load_power", "W", "power"), ("net", "inverter_1/grid_power", "W", "power"),
    ("netspaending", "inverter_1/grid_voltage", "V", "voltage"), ("batterispaending", "inverter_1/battery_voltage", "V", "voltage"),
    ("temperatur", "inverter_1/temperature", "°C", "temperature"), ("tilstand", "inverter_1/device_mode", None, None),
    ("output", "inverter_1/output_source_priority", None, None), ("lader", "inverter_1/charger_source_priority", None, None),
    ("netstroem", "inverter_1/max_grid_charge_current", "A", "current"), ("svar", "set/response_message", None, None))


class Spf(Kanal):
    """Growatt SPF (off-grid) via Solar Assistants MQTT: output- og ladeprioritet og net-ladestrømmen – kun når de er anderledes end
    inverterens egne, og sjældent (de gemmes i inverterens hukommelse). Ingen nedtælling i inverteren."""
    MAPPE, K, PLADS = "growatt_spf", "spf", "min_spf"
    FLAG = ("styret",)
    TRIN_NETLADESTROEM = 10
    STROEMGRAENSER = False  # (48 V-batteri: grænserne er brugerens egne)
    OUTPUT, LADER, STROEM = "sensor.min_spf_output", "sensor.min_spf_lader", "sensor.min_spf_netstroem"
    SKRIVER = ()  # (skriver med mqtt.publish – ingen enhed at følge)
    KILDER = (LADER, STROEM, "sensor.min_spf_batterispaending", "sensor.min_spf_netspaending", "sensor.min_spf_forbrug", "number.wattlas_fase_graense_a")
    PAUSE, SEND_PAUSE = 2, 5  # samler flere udløsere til én ordre · Solar Assistant skriver én ad gangen

    def automationer(self) -> list[tuple[str, Any, list[str], int, str]]:
        return [("wattlas_spf_styring", self.styr, self.udloesere(), 1, "restart"),
                ("wattlas_spf_skrivninger_nulstil", self.nulstil, [], 0, "queued")]

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.N(self.LADER))

    async def stop_nu(self) -> None:
        """(styringen stopper laderen med det samme – også når målingerne mangler – ikke også her: hver skrivning slider på inverteren).
        Undtagen når Home Assistant lukker ned (audit 6/12): da kører styringen ikke, og SPF har ingen nedtælling – laderen slås fra her,
        én skrivning; tilstanden er så "gem", og styringen tager over igen efter starten."""
        if self.hass.is_stopping and self.til("styret") and self.st(self.h("tilstand_nu")) == "lad":
            await self.tjeneste("mqtt", "publish", {"topic": "solar_assistant/inverter_1/charger_source_priority/set", "payload": "Solar only"})
            await self.saet_tal("skrivninger", tal(self.st(self.h("skrivninger")), 0) + 1)
            await self.kald("text", "set_value", self.h("tilstand_nu"), {"value": "gem"}, inverter=False)

    def tilg_solsalg(self) -> bool:
        return True

    def solsalg_til(self) -> bool:
        return self.til("solsalg")  # (off-grid sælger ikke – kontakten huskes kun)

    async def solsalg(self, til: bool) -> None:
        await self.saet("solsalg", til)

    def tilg_netladestroem(self) -> bool:
        return _har(self.L, self.N(self.STROEM))

    def maks_netladestroem(self) -> float:
        """Enfaset: plads på net-indgangen (fasegrænse × V − forbruget, som nettet også skal forsyne) med 10 % ladetab, i hele 10 A, højst 100 A."""
        vb = tal(self.i("sensor.min_spf_batterispaending"), 0)
        plads = tal(self.st("number.wattlas_fase_graense_a"), 0) * tal(self.i("sensor.min_spf_netspaending"), 0) - tal(self.i("sensor.min_spf_forbrug"), 999999)
        return min(100, _floor(max(0, plads) * 0.9 / vb / 10) * 10) if vb > 0 else 0

    def _sidst(self, n: str, felt: str = "last_changed") -> float:
        """Sekunder siden hukommelsens tilstand skiftede (eller sidst blev meldt)."""
        s = self.hass.states.get(self.h(n))
        return (self.L.nu() - getattr(s, felt)).total_seconds() if s is not None else 0

    async def styr(self, start: bool = False) -> None:
        p, maal, effekt, prog = self.program()
        soc = tal(self.i("sensor.min_spf_soc"), -1)
        styrer = self.styrer()
        overskud = tal(self.i("sensor.min_spf_sol"), 0) - tal(self.i("sensor.min_spf_forbrug"), 0)
        # hele 10 A, aldrig over det, net-indgangen har plads til (netladestrømmens maks.)
        ampere = _floor(min(tal(self.st(self.h("netladestroem")), 0), tal(self.L.attr("number.wattlas_netladestroem", "max"), 0)) / 10) * 10
        nu_output, nu_lader = self.i(self.OUTPUT), self.i(self.LADER)
        try:
            nu_stroem = int(tal(self.i(self.STROEM), -1))
        except (OverflowError, ValueError):
            nu_stroem = -1  # (audit 7/12 fund 9: "nan"/"inf" er ukendt – ikke 0 A, som tændte laderen på en strøm, ingen kender)
        sidst, siden = self.st(self.h("tilstand_nu")), self._sidst("tilstand_nu")
        budget = tal(self.st(self.h("skrivninger")), 0) < 40
        if not styrer:
            oensket = "slip"
        elif self.til("netladning") and prog and ampere >= 10 and 0 <= soc < maal:
            oensket = "lad"
        elif (soc <= maal or effekt < 50) and overskud < 200:
            oensket = "gem"
        else:
            oensket = "fri"
        # strømmen hæves højst hvert 3. minut, der skiftes højst hvert 10. minut mellem gem og fri, og efter 40 skrivninger på et døgn startes
        # ingen ny netladning før midnat. Ned og stop er altid tilladt.
        if oensket in ("slip", sidst):
            tilstand = oensket
        elif oensket == "lad":
            tilstand = "lad" if budget else (sidst if sidst in ("gem", "fri") else "fri")
        elif sidst in ("gem", "fri") and (siden < 600 or not budget):
            tilstand = sidst
        else:
            tilstand = oensket
        output = self.st(self.h("egen_output")) if tilstand == "slip" else "Solar/Battery/Utility" if tilstand == "fri" else "Utility first"
        lader = self.st(self.h("egen_lader")) if tilstand == "slip" else "Solar and utility simultaneously" if tilstand == "lad" else "Solar only"
        if tilstand == "slip":
            try:
                stroem = int(tal(self.st(self.h("egen_stroem")), 0))
            except (OverflowError, ValueError):
                stroem = 0
        elif tilstand != "lad":
            stroem = nu_stroem
        elif ampere > nu_stroem and sidst == "lad" and (not budget or self._sidst("sat_stroem", "last_reported") < 170):
            stroem = nu_stroem
        else:
            stroem = int(ampere)
        # Solar Assistants indstillinger skal kunne læses (dine egne huskes, før Wattlas ændrer dem)
        if not (_har(self.L, self.N(self.OUTPUT)) and _har(self.L, self.N(self.LADER)) and nu_stroem >= 0 and soc >= 0
                and (styrer or self.til("styret"))):
            # men et stop må ikke afhænge af målingerne (fund 6 – SPF har ingen nedtælling): står Wattlas' netladning, slås laderen fra.
            # Én skrivning: tilstanden er så "gem" (samme output; strømmen røres ikke) – fejler den, prøves der igen næste gang
            if self.til("styret") and sidst == "lad":
                await asyncio.sleep(self.PAUSE)
                await self.tjeneste("mqtt", "publish", {"topic": "solar_assistant/inverter_1/charger_source_priority/set", "payload": "Solar only"})
                await self.saet_tal("skrivninger", tal(self.st(self.h("skrivninger")), 0) + 1)
                await self.kald("text", "set_value", self.h("tilstand_nu"), {"value": "gem"}, inverter=False)
            return
        await asyncio.sleep(self.PAUSE)  # flere udløsere lige efter hinanden samles til én ordre (en ny afbryder denne)
        if styrer and not self.til("styret"):
            await self.kald("text", "set_value", self.h("egen_output"), {"value": nu_output}, inverter=False)
            await self.kald("text", "set_value", self.h("egen_lader"), {"value": nu_lader}, inverter=False)
            await self.saet_tal("egen_stroem", nu_stroem)
            await self.saet("styret", True)
        await self.kald("text", "set_value", self.h("tilstand_nu"), {"value": tilstand}, inverter=False)
        await self.kald("text", "set_value", self.h("oensket"), {"value": f"{output}|{lader}"}, inverter=False)
        # netladning: strømmen først, så den aldrig starter på en gammel højere. Ellers: laderen først, så ladningen stopper straks
        s = ("max_grid_charge_current", str(stroem), str(nu_stroem))
        lo = [("charger_source_priority", lader, nu_lader), ("output_source_priority", output, nu_output)]
        ordrer = [x for x in ([s, *lo] if tilstand == "lad" else [*lo, s]) if x[1] not in ("", "unknown", "unavailable")]
        # tages en ordre ikke imod, gentages den i 5 minutter og derefter hvert 10. minut
        sendes = self._sidst("oensket") < 300 or self.L.nu().minute % 10 == 0
        for emne, ny, nu_ in ordrer:
            # (audit 6/12: Solar Assistant kan tabe strøm-ordren stille – laderen tændes først i den kørsel, hvor inverteren selv melder den
            # bedte strøm eller en lavere; ellers startede ladningen på inverterens egen, højere strøm)
            if tilstand == "lad" and emne == "charger_source_priority" and nu_stroem > stroem:
                continue
            if ny != nu_ and (sendes or (tilstand == "lad" and emne == "max_grid_charge_current")):
                await self.tjeneste("mqtt", "publish", {"topic": f"solar_assistant/inverter_1/{emne}/set", "payload": ny})
                await self.saet_tal("skrivninger", tal(self.st(self.h("skrivninger")), 0) + 1)
                if emne == "max_grid_charge_current":
                    await self.saet_tal("sat_stroem", tal(ny, 0))
                await asyncio.sleep(self.SEND_PAUSE)
        # givet tilbage, når inverteren selv melder dine egne værdier
        if tilstand == "slip" and output == nu_output and lader == nu_lader and stroem == nu_stroem:
            await self.saet("styret", False)

    async def nulstil(self, start: bool = False) -> None:
        """Dagens skrivninger nulstilles ved midnat (og ved start, hvis HA var slukket ved midnat)."""
        idag = self.L.nu().date()
        if self.st(self.h("skrivninger_dato")) != str(idag):
            await self.saet_tal("skrivninger", 0)
            await self.kald("date", "set_value", self.h("skrivninger_dato"), {"date": idag}, inverter=False)

    def slip(self) -> tuple[list, str, str]:
        """Dine egne tre værdier sendes tilbage (kun dem, inverteren ikke allerede melder) – SPF har ingen nedtælling."""
        if self.husket("styret") != "on":
            return [], "{{ true }}", "{{ true }}"
        try:
            egen_s = str(int(tal(self.husket("egen_stroem"), 0)))
        except (OverflowError, ValueError):
            egen_s = "0"
        kald, tjek, mild = [], [], []
        for emne, sensor, v in (("charger_source_priority", self.N(self.LADER), self.husket("egen_lader")),
                                ("output_source_priority", self.N(self.OUTPUT), self.husket("egen_output")),
                                ("max_grid_charge_current", self.N(self.STROEM), egen_s)):
            if v in ("", "unknown", "unavailable"):
                continue
            ens = (f"(states('{sensor}') | float(-1) | int) == {int(v)}" if emne == "max_grid_charge_current" else f"states('{sensor}') == {v!r}")
            # (målingerne er Wattlas' egne: findes de ikke – resten er død – sendes der i blinde; fund 3/5)
            kald.append(["mqtt", "publish", {"topic": f"solar_assistant/inverter_1/{emne}/set", "payload": v}, f"{{{{ not has_value('{sensor}') or not ({ens}) }}}}"])
            tjek.append(ens)
        tjek_ = "{{ " + " and ".join(tjek or ["true"]) + " }}"
        return kald, tjek_, tjek_  # (også mildt: intet læst er ikke givet tilbage)

    def blind(self) -> str:
        return "{{ not (" + " and ".join(f"has_value('{self.N(e)}')" for e in (self.LADER, self.OUTPUT, self.STROEM)) + ") }}"


class Sonnen(Kanal):
    """SonnenBatterie via det lokale API v2 (adresse og token i opsætningen). Netladning = manual mode (1) med et ladnings-setpoint i W; ellers
    selvforbrug (2). Når Wattlas overtager, huskes batteriets egen driftstilstand og gives tilbage, når Wattlas slipper. Ingen nedtælling: går
    HA ned under netladning, lader batteriet videre – derfor giver stubbens nødstop det direkte tilbage (sonnen_kald)."""
    MAPPE, K, PLADS = "sonnen", "sonnen", "min_sonnen"
    FLAG = ("fjern_styret",)
    STROEMGRAENSER = False  # (batteriets egen spænding: grænserne er brugerens)
    STATUS = "sensor.min_sonnen_status"
    KILDER = (STATUS, "number.wattlas_fase_graense_a", *(f"sensor.min_sonnen_maaler_{x}_l{i}" for x in ("v", "w") for i in (1, 2, 3)))

    def automationer(self) -> list[tuple[str, Any, list[str], int, str]]:
        return [("wattlas_sonnen_styring", self.styr, [STYRING, OVERTAGET], 1, "queued3")]

    async def http(self, metode: str, sti: str, data: str | None = None) -> None:
        from . import sonnen_kald
        await sonnen_kald(self.hass, metode, sti, data)

    async def mode(self, m: int) -> None:
        await self.http("PUT", "/api/v2/configurations", f"EM_OperatingMode={m}")

    async def lad(self, watt: float) -> None:
        await self.http("POST", f"/api/v2/setpoint/charge/{int(watt)}")

    async def aflad(self, watt: float) -> None:
        await self.http("POST", f"/api/v2/setpoint/discharge/{int(watt)}")

    def _attr(self, navn: str, std: float) -> float:
        return tal(self.L.attr(self.STATUS, navn), std)

    def driftstilstand(self) -> int:
        try:
            return int(tal(self.L.attr(self.STATUS, "OperatingMode"), -1))
        except (OverflowError, ValueError):
            return -1

    def tilg_netladning(self) -> bool:
        return _har(self.L, self.STATUS)

    def netladning_til(self) -> bool:
        return self.driftstilstand() == 1

    def _watt(self, a: float) -> float:
        return round(a * self._attr("Ubat", 0))

    async def saet_netladning(self, til: bool) -> None:
        if til:
            # (audit 6/12: flaget før den første skrivning – uden det er nødstoppets "slip" tom, og Sonnen har ingen nedtælling; fejlede
            # overtagelsens kald, blev manual mode desuden husket som din egen. Reguleringen slår fra og prøver igen næste runde)
            if not self.til("fjern_styret"):
                raise HomeAssistantError("Sonnen: Wattlas har ikke overtaget batteriet endnu – netladningen startes ikke")
            if self.driftstilstand() != 1:  # (kun ved ændring – batteriets egen driftstilstand: genstartet det, sendes den igen; audit A4)
                await self.mode(1)
            await self.lad(self._watt(tal(self.st(self.h("netladestroem")), 0)))
            return
        try:
            await self.lad(0)
            await self.aflad(0)
        finally:  # (audit 6/12: også når et setpoint-kald fejler – ved nedlukning prøves der kun én gang; fejlen sendes videre)
            await self.mode(2)

    async def stop_nu(self) -> None:
        """(netladningens "fra" stopper selv: setpointene ryddes, og batteriet går i selvforbrug)"""

    def tilg_solsalg(self) -> bool:
        return True

    def solsalg_til(self) -> bool:
        return self.til("solsalg")  # (Sonnen kan ikke styre salget – kontakten huskes kun)

    async def solsalg(self, til: bool) -> None:
        await self.saet("solsalg", til)

    def tilg_netladestroem(self) -> bool:
        return _har(self.L, self.STATUS)

    def maks_netladestroem(self) -> float:
        """Den værste fase: (fasegrænse × V − husets forbrug) med 5 % ladetab, i A ved batteriets spænding – højst 400 A."""
        v = self._attr("Ubat", 0)
        plads = min(tal(self.st("number.wattlas_fase_graense_a"), 0) * tal(self.st(f"sensor.min_sonnen_maaler_v_l{i}"), 0)
                    - tal(self.st(f"sensor.min_sonnen_maaler_w_l{i}"), 999999) for i in (1, 2, 3))
        return min(400, _floor(max(0, min(plads, 999999)) * 0.95 / v)) if v > 0 else 0

    async def saet_netladestroem(self, v: float) -> None:
        await self.saet_tal("netladestroem", v)
        if self.driftstilstand() == 1:
            await self.lad(self._watt(v))

    async def styr(self, start: bool = False) -> None:
        """Overtagelse: din egen driftstilstand huskes, og batteriet sættes i selvforbrug. Slippes styringen (slået fra, eller "har overtaget"
        slukket – også af nødstoppet): setpointene ryddes, og din egen tilstand kommer tilbage. En utilgængelig styring slipper ikke.
        Fejler et kald, prøves der igen hvert minut (flaget sættes først, når batteriet har fået ordren)."""
        tilstand = self.driftstilstand()
        try:
            husket = int(tal(self.st(self.h("egen_driftstilstand")), 0))
        except (OverflowError, ValueError):
            husket = 0
        tilbage = husket if husket in (1, 2, 6, 10) else 2  # ukendt eller ugyldig = selvforbrug (1.1.9: også din manuelle, 1)
        styring, overtaget = self.st(STYRING), self.st(OVERTAGET)
        if tilstand < 0:  # batteriet svarer ikke
            return
        flag = self.st(self.h("fjern_styret"))
        if styring == "on" and overtaget == "on" and flag == "off":
            # 1.1.9: din egen tilstand præcis – også manuel (1): Wattlas' egen netladning (1) findes kun med flaget. Statussen læses kun
            # hvert 5. s: lige efter, at Wattlas slap, kan den stadig vise Wattlas' netladning – så ventes der på en status læst bagefter (review)
            f, s_ = self.hass.states.get(self.h("fjern_styret")), self.hass.states.get(self.N(self.STATUS))
            if tilstand == 1 and f is not None and s_ is not None and (s_.last_reported - f.last_changed).total_seconds() < 10:
                return
            await self.saet_tal("egen_driftstilstand", tilstand)
            if tilstand not in (1, 2):
                await self.mode(2)
            await self.saet("fjern_styret", True)
        elif (overtaget == "off" or styring == "off") and flag == "on":
            try:
                if tilstand == 1:
                    await self.lad(0)
                    await self.aflad(0)
            finally:  # altid: statussen læses kun hvert 5. s, så "2" kan være fra før en netladnings-start (audit 4/12 A1) – og også når
                await self.mode(tilbage)  # et setpoint-kald fejler (audit 6/12); flaget står så stadig, og der prøves igen næste minut
            await self.saet("fjern_styret", False)

    def slip(self) -> tuple[list, str, str]:
        """Setpointene ryddes, og din egen driftstilstand kommer tilbage – direkte til batteriets API (stubbens sonnen_kald)."""
        if self.husket("fjern_styret") != "on":
            return [], "{{ true }}", "{{ true }}"
        try:
            husket = int(tal(self.husket("egen_driftstilstand"), 0))
        except (OverflowError, ValueError):
            husket = 0
        tilbage = husket if husket in (1, 2, 6, 10) else 2
        # (statussen er Wattlas' egen: findes den ikke – resten er død – er tilstanden −1, og der sendes i blinde; fund 3/5)
        mode = f"(state_attr('{self.STATUS}', 'OperatingMode') | int(-1))"
        tjek = f"{{{{ {mode} == {tilbage} }}}}"
        return ([["wattlas_sonnen", "POST", {"sti": "/api/v2/setpoint/charge/0"}, f"{{{{ {mode} in [1, -1] }}}}"],
                 ["wattlas_sonnen", "POST", {"sti": "/api/v2/setpoint/discharge/0"}, f"{{{{ {mode} in [1, -1] }}}}"],
                 ["wattlas_sonnen", "PUT", {"sti": "/api/v2/configurations", "data": f"EM_OperatingMode={tilbage}"}, f"{{{{ {mode} != {tilbage} }}}}"]],
                tjek, tjek)  # (også mildt: intet læst er ikke givet tilbage)

    def blind(self) -> str:
        return f"{{{{ (state_attr('{self.STATUS}', 'OperatingMode') | int(-1)) < 0 }}}}"


KANALER: dict[str, type[Kanal]] = {k.MAPPE: k for k in (Growatt, GrowattSph, SolaX, Sofar, Solis, Huawei, HuaweiEmma, Spf, Sonnen)}
# de afløste automationer (id) pr. kanal – kører en af dem stadig (nye filer, men ingen genstart endnu), styrer Python ikke
GAMLE = {"huawei": ("wattlas_huawei_netladning", "wattlas_huawei_afladegraense", "wattlas_huawei_stroemgraenser"),
         **{m: (f"wattlas_{k.K}_styring", f"wattlas_{k.K}_stroemgraenser") for m, k in KANALER.items() if not m.startswith("huawei") and m not in ("growatt_spf", "sonnen")}}
GAMLE["huawei_emma"] = GAMLE["huawei"]
GAMLE["growatt_spf"] = ("wattlas_spf_styring", "wattlas_spf_skrivninger_nulstil")
GAMLE["sonnen"] = ("wattlas_sonnen_styring",)
GAMLE["growatt_sph"] = ()  # (1.1.3: har aldrig haft YAML)
SKYGGE_FOERST = ("growatt_sph",)  # 1.1.3: en ny opsætning med disse kanaler starter i skygge (kerne.overfoer) – intet skrives, før du slår den fra


def kanal(hass: HomeAssistant) -> Kanal | None:
    """Den installerede kanal, hvis dens styring er i Python (ellers None – også mens den gamle kanal-YAML endnu er installeret)."""
    from .indstilling import gammel_kanal, kanal_mappe
    k = KANALER.get(kanal_mappe(hass))
    return k(hass) if k and not gammel_kanal(hass) else None


# ---------------- mellemleddene ----------------
class _Led:
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, uid: str) -> None:
        self._uid = uid
        self._attr_unique_id = uid
        self._attr_name = mellemled.NAVNE[uid]
        self.entity_id = f"{_dom(uid)}.{uid}"

    @property
    def k(self) -> Kanal | None:
        return kanal(self.hass)

    async def async_added_to_hass(self) -> None:
        k = self.k
        if k is None:
            return
        lyt = [*(x.entity_id for x in KANAL_HJAELPERE[k.MAPPE]), MAKS_LADE_W, *(k.N(e) for e in k.KILDER)]

        @callback
        def skift(_e: Event) -> None:
            self.async_write_ha_state()
        self.async_on_remove(async_track_state_change_event(self.hass, med_gamle(lyt), skift))

    def _prog(self) -> str | None:
        return self._uid.removeprefix("emhass_netladning_") if self._uid.startswith("emhass_netladning_") else None


class KanalKontakt(_Led, SwitchEntity):
    @property
    def available(self) -> bool:
        k = self.k
        if k is None:
            return False
        if self._uid == "wattlas_netladning":
            return k.tilg_netladning()
        if self._uid == "wattlas_solsalg":
            return k.tilg_solsalg()
        return True

    @property
    def is_on(self) -> bool | None:
        k = self.k
        if k is None:
            return None
        if self._uid == "wattlas_solsalg":
            return k.solsalg_til()
        return k.netladning_til() if self._uid == "wattlas_netladning" else k.til(self._prog())

    async def _saet(self, til: bool) -> None:
        k = self.k
        if k is None:
            raise HomeAssistantError("Wattlas' styrekanal er ikke sat op")
        if self._uid == "wattlas_solsalg":
            await k.solsalg(til)
            return
        if self._uid == "wattlas_netladning":
            await k.saet_netladning(til)
            return
        await k.kald("switch", "turn_on" if til else "turn_off", k.h(self._prog()), inverter=False)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._saet(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._saet(False)


class KanalTal(_Led, NumberEntity):
    _attr_mode = NumberMode.AUTO

    def _hk(self) -> str:
        if self._uid == "wattlas_netladestroem":
            return "netladestroem"
        i, x = self._uid.removeprefix("wattlas_program_").split("_", 1)
        return f"p{i}_{x}"

    @property
    def available(self) -> bool:
        k = self.k
        return k is not None and (self._uid != "wattlas_netladestroem" or k.tilg_netladestroem())

    @property
    def native_value(self) -> float | None:
        k = self.k
        return tal(k.st(k.h(self._hk())), 0) if k else None

    @property
    def native_min_value(self) -> float:
        return 0

    @property
    def native_max_value(self) -> float:
        k = self.k
        if self._uid == "wattlas_netladestroem":
            return k.maks_netladestroem() if k else 0
        return 100 if self._uid.endswith("_soc") else 50000

    @property
    def native_step(self) -> float:
        k = self.k
        return 10 if self._uid.endswith("_power") else k.TRIN_NETLADESTROEM if k and self._uid == "wattlas_netladestroem" else 1

    @property
    def native_unit_of_measurement(self) -> str | None:
        return "A" if self._uid == "wattlas_netladestroem" else "%" if self._uid.endswith("_soc") else "W"

    async def async_set_native_value(self, value: float) -> None:
        k = self.k
        if k is None:
            raise HomeAssistantError("Wattlas' styrekanal er ikke sat op")
        if self._uid == "wattlas_netladestroem":
            await k.saet_netladestroem(value)
            return
        await k.saet_tal(self._hk(), value)


def lav(hass: HomeAssistant, dom: str) -> list:
    """Platformens mellemled for en kanal med styring i Python (ellers tom)."""
    if kanal(hass) is None:
        return []
    return [(KanalKontakt if dom == "switch" else KanalTal)(u) for u in mellemled.NAVNE if _dom(u) == dom]


# ---------------- styringen ----------------
KOERERE = f"{DOMAIN}_kanalstyring"  # hass.data: automationens id → dens udløsning (en kørsel som i automationen, mode restart/queued)
STROEMGRAENSER = (("number.wattlas_maks_ladestroem_a", MAKS_LADE_W), ("number.wattlas_maks_afladestroem_a", "number.wattlas_maks_afladeeffekt_w"),
                  ("number.wattlas_maks_netladestroem_a", "number.wattlas_maks_netladeeffekt_w"))


async def stroemgraenser(hass: HomeAssistant) -> None:
    """Kanalen regner batteriet med 50 V: Wattlas' strømgrænser (A) følger effekt-indstillingerne (W ÷ 50)."""
    L = Laeser(hass)
    for a, w in STROEMGRAENSER:
        ww = tal(L.st(w), 0)
        if ww > 0 and abs(tal(L.st(a), 0) - round(ww / V)) >= 1:
            await hass.services.async_call("number", "set_value", {"entity_id": a, "value": round(ww / V)}, blocking=True)


def opret(hass: HomeAssistant) -> CALLBACK_TYPE:
    """Kanalens automationer (Kanal.automationer): hvert n. minut, ved start og ved hvert skift i udløserne; mode restart (en ny udløsning
    afbryder den gamle) eller queued (højst 5 i kø, resten droppes – som automationen). Strømgrænserne ved hvert skift i effekt-indstillingerne
    og ved start (queued). Kører en af de gamle automationer stadig (genstart mangler), styrer de – ikke Python."""
    from .indstilling import kanal_mappe
    from .udloesere import efter_start
    graense = asyncio.Lock()

    def koerer(navn: str, mode: str):
        opgave: list[asyncio.Task | None] = [None]
        laas, koe = asyncio.Lock(), [0]

        async def koer(start: bool) -> None:
            try:
                if (k := kanal(hass)) is not None:
                    await next(f for n, f, *_ in k.automationer() if n == navn)(start)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 (som en automation: fejlen logges, næste udløsning kører igen)
                _LOGGER.exception("Wattlas: kanalens styring (%s) fejlede", navn)

        async def i_koe(start: bool) -> None:
            if koe[0] >= (3 if mode == "queued3" else 5):
                return
            koe[0] += 1
            try:
                async with laas:
                    await koer(start)
            finally:
                koe[0] -= 1

        @callback
        def udloes(*_a, start: bool = False) -> None:
            if hass.is_stopping:
                return
            if mode.startswith("queued"):
                hass.async_create_task(i_koe(start), f"wattlas_{navn}")
                return
            if opgave[0] is not None and not opgave[0].done():  # mode restart: en ny ordre afbryder den gamle
                opgave[0].cancel()
            opgave[0] = hass.async_create_task(koer(start), f"wattlas_{navn}")
        return udloes

    async def graenser() -> None:
        async with graense:
            try:
                await stroemgraenser(hass)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Wattlas: kanalens strømgrænser fejlede")

    @callback
    def udloes_graenser(*_a) -> None:
        if not hass.is_stopping:
            hass.async_create_task(graenser(), "wattlas_stroemgraenser")

    def tilmeld() -> list:
        k = kanal(hass)
        if k is None:
            return []
        afmeld = [async_track_state_change_event(hass, [w for _, w in STROEMGRAENSER], udloes_graenser)]
        for navn, _f, udloesere, minutter, mode in k.automationer():
            u = hass.data.setdefault(KOERERE, {})[navn] = koerer(navn, mode)  # (også som en automations "Kør" – testene bruger den)
            u(start=True)  # (som automationens "homeassistant start")
            afmeld += [async_track_state_change_event(hass, med_gamle(udloesere), u) if udloesere else (lambda: None),
                       async_track_time_change(hass, u, hour=0, minute=0, second=0) if minutter == 0 else
                       async_track_time_change(hass, u, minute=None if minutter == 1 else list(range(0, 60, minutter)), second=0)]
        if k.STROEMGRAENSER:
            udloes_graenser()
        else:
            afmeld.pop(0)()
        return afmeld
    return efter_start(hass, GAMLE.get(kanal_mappe(hass), ()), tilmeld)


# ---------------- SPF: Solar Assistants målinger (MQTT) ----------------
from homeassistant.components.sensor import SensorEntity, SensorStateClass  # noqa: E402


class SpfMaaling(SensorEntity):
    """En af Solar Assistants målinger (før en MQTT-sensor i kanalens YAML): samme entity_id og unique_id (brugerens prefix), tilstanden er
    emnets seneste besked (tal for målinger med enhed), utilgængelig, mens MQTT ikke er forbundet."""
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, eid: str, emne: str, enhed: str | None, klasse: str | None) -> None:
        self.entity_id, self._emne = eid, f"solar_assistant/{emne}/state"
        self._attr_unique_id = eid.split(".", 1)[1]
        self._attr_name = self._attr_unique_id.replace("_", " ")
        self._attr_native_unit_of_measurement, self._attr_device_class = enhed, klasse
        self._attr_state_class = SensorStateClass.MEASUREMENT if enhed else None
        self._attr_native_value = None
        self._forbundet = False

    @property
    def available(self) -> bool:
        return self._forbundet

    async def async_added_to_hass(self) -> None:
        from homeassistant.components import mqtt
        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            return  # (MQTT er ikke sat op: utilgængelig, som MQTT-sensoren)

        @callback
        def forbindelse(tilsluttet: bool) -> None:
            self._forbundet = tilsluttet
            self.async_write_ha_state()

        @callback
        def besked(msg) -> None:
            v = msg.payload if isinstance(msg.payload, str) else msg.payload.decode("utf-8", "replace")
            if self._attr_native_unit_of_measurement:  # (en måling: tal – ellers ukendt)
                self._attr_native_value = float(v) if er_tal(v) else None
            else:
                self._attr_native_value = v[:250] or None
            self.async_write_ha_state()
        self._forbundet = mqtt.is_connected(self.hass)
        self.async_on_remove(mqtt.async_subscribe_connection_status(self.hass, forbindelse))
        self.async_on_remove(await mqtt.async_subscribe(self.hass, self._emne, besked))
        self.async_write_ha_state()


def sensorer(hass: HomeAssistant) -> list:
    """Kanalens målinger, der før var YAML: SPF's (MQTT) og Sonnens (REST, sonnen.py)."""
    if isinstance(k := kanal(hass), Sonnen):
        from . import sonnen
        return sonnen.sensorer(hass)
    if not isinstance(k, Spf):
        return []
    return [SpfMaaling(k.N(f"sensor.min_spf_{n}"), emne, enhed, klasse) for n, emne, enhed, klasse in SPF_MAALINGER]


def gamle_maalinger(hass: HomeAssistant) -> list[tuple[str, str]]:
    """(gammel platform, unique_id) for målinger, der før var YAML (SPF's MQTT- og Sonnens REST-sensorer) – registreringen flyttes til Wattlas."""
    return [("rest" if isinstance(kanal(hass), Sonnen) else "mqtt", s.unique_id) for s in sensorer(hass)]
