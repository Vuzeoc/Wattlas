"""Fælles for Wattlas' indstillinger (number/switch/text/time/…) og beregnede sensorer: gendannelse, flytning fra de gamle hjælpere og levetid.

Indstillingerne lever, så længe Home Assistant kører – som YAML-hjælperne før dem – og ikke kun, mens opsætningen er indlæst:
styringen ligger stadig i YAML, og en "Genindlæs" eller en fejl i opsætningen må aldrig tage grænserne eller nødstoppets sensorer fra den. Ved fjernelse
(efter at inverteren er givet tilbage) fjernes de.
shortcut: oprettes via discovery i async_setup; skift til config entry-platforme, når styringen selv er flyttet til Python (fase 6).
"""
from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import discovery, restore_state
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .hjaelpere import GAMMEL, HJAELPERE, KANAL_HJAELPERE, Hjaelper

TILFOEJ = f"{DOMAIN}_indstillinger"   # hass.data: domæne → (add_entities, klasse)
FJERNET = f"{DOMAIN}_indstillinger_fjernet"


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
        k = [s for s in (await self.async_get_last_state(), _gammel(self.hass, self._h)) if s is not None and s.state not in ("unknown", "unavailable")]
        return max(k, key=lambda s: s.last_changed).state if k else None

    async def _videre(self, vaerdi) -> None:
        """Vinduet før anden genstart efter en opdatering: de gamle pakker styrer og hører kun den gamle hjælper – en skrivning hertil (panelet,
        egne automationer, fjernelsen) sendes videre til den. Fejler den, rejses fejlen, og Wattlas' egen ændres ikke."""
        if eid(self.hass, self._h.entity_id) != self._h.entity_id:
            await saet(self.hass, self._h.entity_id, vaerdi)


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
    med tidszone eller et tidsstempel) og dato (date eller "ÅÅÅÅ-MM-DD")."""
    from datetime import date, datetime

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
    elif dom == "date" or (dom == "input_datetime" and _GAMMEL_AF.get(nyt) == e and nyt.startswith("date.")):
        d = vaerdi if isinstance(vaerdi, date) and not isinstance(vaerdi, datetime) else dt_util.parse_date(str(vaerdi)[:10])
        await kald(dom, "set_value" if dom == "date" else "set_datetime", {"entity_id": [e], "date": d if dom == "date" else d.isoformat()}, blocking=True)
    elif dom in ("datetime", "input_datetime"):
        t = vaerdi if isinstance(vaerdi, datetime) else dt_util.utc_from_timestamp(float(vaerdi))
        if dom == "datetime":
            await kald(dom, "set_value", {"entity_id": [e], "datetime": t}, blocking=True)
        else:
            # (den gamle hjælper: som før – et tidspunkt som tekst, et tal som tidsstempel)
            await kald(dom, "set_datetime", {"entity_id": [e], **({"datetime": vaerdi.isoformat()} if isinstance(vaerdi, datetime) else {"timestamp": vaerdi if isinstance(vaerdi, (int, float)) else float(vaerdi)})}, blocking=True)
    else:
        raise ValueError(f"Wattlas: {e} kan ikke skrives")


async def opret(hass: HomeAssistant, config: ConfigType) -> None:
    if hass.data.get(TILFOEJ) is not None:  # én gang pr. kørsel (platformene kan sætte integrationen op igen undervejs)
        return
    hass.data[TILFOEJ] = {}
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
    for dom, noegle in [(h.domaene, h.noegle) for h in HJAELPERE] + kanaler + [(b.domaene, b.noegle) for b in SENSORER] + [(domaene(u), u) for u in NAVNE]:
        if e := reg.async_get_entity_id(dom, DOMAIN, noegle):
            reg.async_remove(e)
    hass.data[FJERNET] = True
    from . import OPSAETNING
    hass.data.pop(OPSAETNING, None)  # (kopien fra fjernelsen: uden den styrer kanalen ikke videre)


def ryd_gamle(hass: HomeAssistant) -> list[str]:
    """De gamle hjælperes registreringer (YAML-hjælpere med samme nøgle), når de ikke længere findes – værdien er flyttet ved opstart."""
    reg, ryddet = er.async_get(hass), []
    for h in HJAELPERE + tuple(h for hs in KANAL_HJAELPERE.values() for h in hs):
        gl = GAMMEL[h.domaene]
        if (e := reg.async_get_entity_id(gl, gl, h.noegle)) and ((s := hass.states.get(e)) is None or s.attributes.get("restored")):
            reg.async_remove(e)
            ryddet.append(e)
    return ryddet
