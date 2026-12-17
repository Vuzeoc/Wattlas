"""Fælles for Wattlas' indstillinger (number/switch/text/time/…) og beregnede sensorer: gendannelse, flytning fra de gamle hjælpere og levetid.

Indstillingerne lever, så længe Home Assistant kører – som YAML-hjælperne før dem – og ikke kun, mens opsætningen er indlæst:
styringen ligger stadig i YAML, og en "Genindlæs" eller en fejl i opsætningen må aldrig tage grænserne eller nødstoppets sensorer fra den. Ved fjernelse
(efter at inverteren er givet tilbage) fjernes de.
shortcut: oprettes via discovery i async_setup; skift til config entry-platforme, når styringen selv er flyttet til Python (fase 6).
"""
from __future__ import annotations

import logging
from collections.abc import Callable

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import discovery, restore_state
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .hjaelpere import DRIFT, GAMMEL, HJAELPERE, KANAL_HJAELPERE, Hjaelper

_LOGGER = logging.getLogger(__name__)
TILFOEJ = f"{DOMAIN}_indstillinger"   # hass.data: domæne → (add_entities, klasse)
FJERNET = f"{DOMAIN}_indstillinger_fjernet"
# Wattlas' eget lager med indstillingernes værdier: HA glemmer en gendannet tilstand 7 dage efter, at entiteten sidst fandtes (Wattlas deaktiveret
# eller ude af stand til at starte) – så var alle grænser, tariffer og den bogførte besparelse væk (audit 3/12 B2). Ryddes ved fjernelse.
LAGER_NOEGLE = f"{DOMAIN}_indstillinger_vaerdier"  # (stubben rydder samme fil, når resten er død ved fjernelsen)
LAGER = f"{DOMAIN}_indstillinger_lager"  # hass.data: (Store, {entity_id: [tilstand, last_changed]})
LAGER_S = 60  # samlede skrivninger (fx "ladet" under en ladning): højst én pr. minut
FRIST = f"{DOMAIN}_indstillinger_frist"  # hass.data: senest dér skrives lageret (loopets tid)
# planens tal skifter ved hver plan og regnes igen efter start (slid); en startværdi (initial) gælder alligevel ved hver start
_IKKE_GEMT = {h.entity_id for h in HJAELPERE if h.initial is not None} | {h.entity_id for h in DRIFT if h.noegle.startswith("emhass_plan_")}


class Indstilling(RestoreEntity):
    _attr_should_poll = False

    def __init__(self, h: Hjaelper) -> None:
        self._h = h
        self._attr_unique_id = h.noegle
        self._attr_name = h.navn
        self._attr_icon = h.ikon
        self.entity_id = h.entity_id

    async def _forrige(self) -> str | None:
        """Den nyeste værdi af Wattlas' egen fra sidste kørsel og den gamle input_*-hjælpers (opdatering fra 0.9.x – eller tilbage til 0.9.x
        og op igen, hvor den gamle er rettet siden). Lige gamle: Wattlas' egen."""
        k = [s for s in (await self.async_get_last_state(), _gemt(self.hass, self.entity_id), _gammel(self.hass, self._h))
             if s is not None and s.state not in ("unknown", "unavailable")]
        return max(k, key=lambda s: s.last_changed).state if k else None  # (lige gamle: den første – Wattlas' egen før den gamle hjælpers)

    @callback
    def _async_write_ha_state(self) -> None:
        super()._async_write_ha_state()
        if (lager := self.hass.data.get(LAGER)) is None or self._h.entity_id in _IKKE_GEMT:
            return
        s = self.hass.states.get(self.entity_id)
        if s is None or s.state in ("unknown", "unavailable"):  # (kun værdier: listen bliver aldrig mindre af en start, hvor noget mangler)
            return
        v = [s.state, s.last_changed.isoformat()]  # med det rigtige tidspunkt: den nyeste værdi skal stadig vinde
        if lager[1].get(self.entity_id) != v:
            lager[1][self.entity_id] = v
            _skriv_snart(self.hass, lager)

    async def _videre(self, vaerdi) -> None:
        """Vinduet før anden genstart efter en opdatering: de gamle pakker styrer og hører kun den gamle hjælper – en skrivning hertil (panelet,
        egne automationer, fjernelsen) sendes videre til den. Fejler den, rejses fejlen, og Wattlas' egen ændres ikke."""
        if eid(self.hass, self._h.entity_id) != self._h.entity_id:
            await saet(self.hass, self._h.entity_id, vaerdi)


def _skriv_snart(hass: HomeAssistant, lager: tuple) -> None:
    """En frist, ikke en ny udsættelse (audit 6/12): hver ændring udskød den ventende skrivning, så en tæller, der skifter oftere end LAGER_S
    (laderens "ladet", forbrugerens "kørt"), holdt lageret uskrevet i timevis. Senest LAGER_S efter den første ikke-gemte."""
    nu = hass.loop.time()
    if not nu < hass.data.get(FRIST, 0):
        hass.data[FRIST] = nu + LAGER_S
    lager[0].async_delay_save(lambda: lager[1], hass.data[FRIST] - nu)


# Audit 7/12 fund 6: sensorer med data, der ikke kan regnes igen (dagsloggen med 400 dage og rekorderne, reglerne, regnskabets puljer), gemmes
# også i lageret – HA glemmer dem 7 dage efter, at entiteten sidst fandtes. Tallet: højst så ofte (s) sætter sensoren en skrivning i gang
# (regnskabet skifter hvert 30. s – ellers en skrivning af hele lageret hvert minut; det nyeste står i hukommelsen og kommer med næste gang)
SENSORER_GEMT = {"sensor.energi_dagslog": 0, "sensor.wattlas_regler": 0, "sensor.emhass_besparelse_regnskab": 900,
                 "sensor.wattlas_ugerapport": 0, "sensor.wattlas_anlaegstjek": 0}
SENSOR_T = f"{DOMAIN}_sensorer_gemt_t"  # hass.data: entity_id → loopets tid for sidste skrivning, sensoren satte i gang


def gem_sensor(hass: HomeAssistant, e: str) -> None:
    """Sensorens tilstand og egenskaber i lageret (kun en kendt tilstand – en start, hvor noget mangler, sletter intet)."""
    if (lager := hass.data.get(LAGER)) is None or (s := hass.states.get(e)) is None or s.state in ("unknown", "unavailable"):
        return
    v = {"tilstand": s.state, "egenskaber": dict(s.attributes)}
    if lager[1].get(e) == v:
        return
    lager[1][e] = v
    t, nu = hass.data.setdefault(SENSOR_T, {}), hass.loop.time()
    if not nu - t.get(e, -1e12) < SENSORER_GEMT.get(e, 0):
        t[e] = nu
        _skriv_snart(hass, lager)


def gemt_sensor(hass: HomeAssistant, e: str) -> State | None:
    """Sensorens tilstand fra lageret – når HA's egen gendannelse er tom."""
    if (lager := hass.data.get(LAGER)) is None or not isinstance(v := lager[1].get(e), dict) or not isinstance(v.get("egenskaber"), dict):
        return None
    return State(e, str(v.get("tilstand")), v["egenskaber"])


def _gemt(hass: HomeAssistant, e: str) -> State | None:
    """Værdien fra Wattlas' eget lager (også efter HA's 7 dage)."""
    if (lager := hass.data.get(LAGER)) is None or not isinstance(v := lager[1].get(e), list) or len(v) != 2:
        return None
    t = dt_util.parse_datetime(str(v[1]))
    return State(e, str(v[0]), last_changed=t, last_updated=t) if t is not None else None


def _gammel(hass: HomeAssistant, h: Hjaelper) -> State | None:
    """Den gamle hjælper: levende (de gamle pakker kører endnu, før genstarten), ellers dens gemte tilstand fra sidste kørsel."""
    if (s := hass.states.get(h.gammel)) is not None and not s.attributes.get("restored"):
        return s
    gemt = restore_state.async_get(hass).async_get_stored_state(h.gammel)
    return gemt.state if gemt else None


def kanal_mappe(hass: HomeAssistant) -> str | None:
    """Den installerede styrekanals mappe (opsætningens kanal)."""
    from . import opsaetning
    from .installer import KANALER
    d = opsaetning(hass)
    return KANALER.get(d.get("kanal"), (None,))[0] if d else None


def gammel_kanal(hass: HomeAssistant) -> bool:
    """De installerede pakker har stadig kanalens egen YAML (styring/hukommelse) – første opstart efter en opdatering fra før fase 7: den gamle
    styrer, til HA er genstartet, og Python opretter intet for kanalen (ellers fandtes hukommelsen to gange, og den ene stod stille)."""
    from .kanal_sensorer import INSTALLERET
    m = kanal_mappe(hass)
    return bool(m and m in KANAL_HJAELPERE and any(f"{h.gammel.split('.')[0]}:" in (t := hass.data.get(INSTALLERET) or "")
                                                   and f"  {h.noegle}:" in t for h in KANAL_HJAELPERE[m][:1]))


def alle(hass: HomeAssistant) -> tuple[Hjaelper, ...]:
    """Indstillingerne + den installerede styrekanals hukommelse (fase 7: kanalerne med egen styring, kanalstyring.py)."""
    return HJAELPERE + (() if gammel_kanal(hass) else KANAL_HJAELPERE.get(kanal_mappe(hass), ()))


_GAMMEL_AF = {h.entity_id: h.gammel for h in HJAELPERE}


def eid(hass: HomeAssistant, nyt: str) -> str:
    """Det navn, der gælder nu: den gamle hjælper, så længe den lever (gamle pakker i hukommelsen indtil genstarten), ellers Wattlas' egen."""
    if (g := _GAMMEL_AF.get(nyt)) is not None and (s := hass.states.get(g)) is not None and not s.attributes.get("restored"):
        return g
    return nyt


def med_gamle(entiteter) -> list[str]:
    """Til at lytte: navnene + de gamle navne på driftsflagene (fase 8) – mens de gamle pakker kører (første opstart efter en opdatering),
    er det dem, der skifter."""
    from .hjaelpere import DRIFT_GAMMEL
    ud = list(entiteter)
    return ud + [g for e in ud if (g := DRIFT_GAMMEL.get(e)) is not None and g not in ud]


async def saet(hass: HomeAssistant, nyt: str, vaerdi) -> None:
    """Skriver en indstilling eller et driftsflag under det navn, der gælder nu (eid): til/fra (bool), tal, tekst, valg, tidspunkt (datetime
    med tidszone eller et tidsstempel), dato (date eller "ÅÅÅÅ-MM-DD") og klokkeslæt (time eller "TT:MM:SS")."""
    from datetime import date, datetime, time

    from homeassistant.util import dt as dt_util
    e = eid(hass, nyt)
    dom = e.split(".", 1)[0]
    kald = hass.services.async_call
    if dom in ("switch", "input_boolean"):
        await kald(dom, "turn_on" if vaerdi else "turn_off", {"entity_id": [e]}, blocking=True)
    elif dom in ("number", "input_number", "text", "input_text"):
        await kald(dom, "set_value", {"entity_id": [e], "value": vaerdi}, blocking=True)
    elif dom in ("select", "input_select"):
        await kald(dom, "select_option", {"entity_id": [e], "option": vaerdi}, blocking=True)
    elif dom == "time" or (dom == "input_datetime" and _GAMMEL_AF.get(nyt) == e and nyt.startswith("time.")):  # klokkeslæt (før datetime: samme gamle domæne)
        t = vaerdi if isinstance(vaerdi, time) else dt_util.parse_time(str(vaerdi))
        await kald(dom, "set_value" if dom == "time" else "set_datetime", {"entity_id": [e], "time": t if dom == "time" else t.isoformat()}, blocking=True)
    elif dom == "date" or (dom == "input_datetime" and _GAMMEL_AF.get(nyt) == e and nyt.startswith("date.")):
        d = vaerdi if isinstance(vaerdi, date) and not isinstance(vaerdi, datetime) else dt_util.parse_date(str(vaerdi)[:10])
        await kald(dom, "set_value" if dom == "date" else "set_datetime", {"entity_id": [e], "date": d if dom == "date" else d.isoformat()}, blocking=True)
    elif dom in ("datetime", "input_datetime"):
        t = vaerdi if isinstance(vaerdi, datetime) else dt_util.utc_from_timestamp(float(vaerdi))
        if dom == "datetime":
            await kald(dom, "set_value", {"entity_id": [e], "datetime": t}, blocking=True)
        else:
            # (den gamle hjælper: et tidspunkt som tekst i lokal tid – input_datetime tager klokken fra teksten og ser bort fra zonen, så et tidspunkt
            # i UTC fra datetime-entiteten blev forskudt; audit B8 – et tal som tidsstempel)
            lokal = dt_util.as_local(vaerdi) if isinstance(vaerdi, datetime) and vaerdi.tzinfo else vaerdi
            await kald(dom, "set_datetime", {"entity_id": [e], **({"datetime": lokal.isoformat()} if isinstance(vaerdi, datetime) else {"timestamp": vaerdi if isinstance(vaerdi, (int, float)) else float(vaerdi)})}, blocking=True)
    else:
        raise ValueError(f"Wattlas: {e} kan ikke skrives")


async def opret(hass: HomeAssistant, config: ConfigType) -> None:
    if hass.data.get(TILFOEJ) is not None:  # én gang pr. kørsel (platformene kan sætte integrationen op igen undervejs)
        return
    hass.data[TILFOEJ] = {}
    lager = Store(hass, 1, LAGER_NOEGLE)
    try:  # før platformene: ellers skrev standardværdierne oven i det gemte
        gemt = await lager.async_load()
    except Exception:  # noqa: BLE001 (ødelagt fil = intet gemt – HA's egen gendannelse gælder stadig)
        gemt = None
    hass.data[LAGER] = (lager, gemt if isinstance(gemt, dict) else {})
    for domaene in sorted({h.domaene for h in HJAELPERE + tuple(h for hs in KANAL_HJAELPERE.values() for h in hs)} | {"sensor", "binary_sensor"}):
        await discovery.async_load_platform(hass, domaene, DOMAIN, {}, config)


def tilfoej(hass: HomeAssistant, domaene: str, add: Callable, klasse: type[Indstilling] | None = None, lav: Callable[[], list] | None = None) -> None:
    """Opretter platformens entiteter – indstillingerne fra listen, eller det, `lav` giver (sensorerne) – og husker hvordan (genopret)."""
    lav = lav or (lambda: [klasse(h) for h in alle(hass) if h.domaene == domaene])
    hass.data.setdefault(TILFOEJ, {})[domaene] = (add, lav)
    add(lav())


def genopret(hass: HomeAssistant) -> None:
    """Fjernet og tilføjet igen uden genstart: indstillingerne oprettes igen (med de sidste værdier)."""
    if hass.data.pop(FJERNET, False):
        for add, lav in hass.data.get(TILFOEJ, {}).values():
            add(lav())


def fjern(hass: HomeAssistant) -> None:
    """Integrationen er fjernet (inverteren er givet tilbage): indstillingerne, sensorerne og deres registreringer fjernes."""
    from .sensor import SENSORER  # (sensor.py bruger dette modul)
    reg = er.async_get(hass)
    from .mellemled import NAVNE
    from .mellemled_entitet import domaene
    from .kanalstyring import SPF_MAALINGER
    from .sonnen import MAALINGER
    kanaler = [(h.domaene, h.noegle) for hs in KANAL_HJAELPERE.values() for h in hs] + [("sensor", f"min_spf_{m[0]}") for m in SPF_MAALINGER]
    kanaler += [("sensor", f"min_sonnen_{m[0]}") for _sti, _s, maal in MAALINGER for m in maal]
    from .okonomi import BS_I_DAG, BS_TOTAL
    kanaler += [("sensor", e.split(".")[1]) for e in (BS_TOTAL, BS_I_DAG)]  # (1.1.3: batterisalgets tællere)
    for dom, noegle in [(h.domaene, h.noegle) for h in HJAELPERE] + kanaler + [(b.domaene, b.noegle) for b in SENSORER] + [(domaene(u), u) for u in NAVNE]:
        if e := reg.async_get_entity_id(dom, DOMAIN, noegle):
            reg.async_remove(e)
    from .emhass import fjern as fjern_plan
    fjern_plan(hass)  # (den lette hjernes plan-sensorer)
    hass.data[FJERNET] = True
    if (lager := hass.data.get(LAGER)) is not None:  # en ny installation skal starte med standarderne, ikke med de gamle grænser
        lager[1].clear()
        hass.async_create_task(lager[0].async_remove(), "wattlas_ryd_indstillinger")
    from . import OPSAETNING
    hass.data.pop(OPSAETNING, None)  # (kopien fra fjernelsen: uden den styrer kanalen ikke videre)


# 1.1.5: én importgrænse – "maks. køb fra elnettet" (kW) er lagt sammen med planens importgrænse (number.wattlas_maks_netimport_w)
FLETTET = Hjaelper("number", "wattlas_max_net_kw", "")
FLETTET_MAERKE = "wattlas_importgraense_flettet"  # i lageret: sammenlægningen er sket (HA husker den gamles tilstand i 7 dage endnu)


def flet_importgraense(hass: HomeAssistant, v: float) -> float:
    """Ved gendannelsen af number.wattlas_maks_netimport_w – før første plan: den laveste af de to (sikker retning). Den gamle læses som
    værdierne ellers (Wattlas' lager, HA's gemte tilstand, den endnu ældre input_number – den nyeste); 0 kW var "ingen ekstra grænse". Én gang."""
    if (lager := hass.data.get(LAGER)) is None or lager[1].get(FLETTET_MAERKE):
        return v
    gemt = restore_state.async_get(hass).async_get_stored_state(FLETTET.entity_id)
    k = []
    for s in (_gemt(hass, FLETTET.entity_id), gemt.state if gemt else None, _gammel(hass, FLETTET)):
        try:
            k.append((s.last_changed, float(s.state)))
        except (AttributeError, TypeError, ValueError):
            pass
    kw = max(k)[1] if k else 0.0
    lager[1].pop(FLETTET.entity_id, None)
    lager[1][FLETTET_MAERKE] = True
    _skriv_snart(hass, lager)
    if 0 < kw * 1000 < v:  # (aldrig under 1000 W, som planen selv bruger – men heller aldrig højere end før)
        ny = min(v, max(1000.0, kw * 1000))
        _LOGGER.warning("Wattlas: planens importgrænse er nu én – %s W (før %s W og maks. køb fra elnettet %s kW)", ny, v, kw)
        return ny
    return v


def ryd_gamle(hass: HomeAssistant) -> list[str]:
    """De gamle hjælperes registreringer (YAML-hjælpere med samme nøgle), når de ikke længere findes – værdien er flyttet ved opstart."""
    reg, ryddet = er.async_get(hass), []
    for h in HJAELPERE + tuple(h for hs in KANAL_HJAELPERE.values() for h in hs):
        gl = GAMMEL[h.domaene]
        if (e := reg.async_get_entity_id(gl, gl, h.noegle)) and ((s := hass.states.get(e)) is None or s.attributes.get("restored")):
            reg.async_remove(e)
            ryddet.append(e)
    for dom, platform in (("number", DOMAIN), ("input_number", "input_number")):  # 1.1.5: lagt sammen med maks_netimport_w (flet_importgraense)
        if (e := reg.async_get_entity_id(dom, platform, FLETTET.noegle)) and ((s := hass.states.get(e)) is None or s.attributes.get("restored")):
            reg.async_remove(e)
            ryddet.append(e)
    return ryddet
