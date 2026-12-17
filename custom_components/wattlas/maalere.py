"""1.1.11: hvilke målinger kan overvåges på netop dette anlæg? Kun opslag og kun læsning – intet i styringen kender modulet.
Wattlas' egne målinger (sensor.emhass_m_…) er ens hos alle. Solcellernes strenge, batterierne hver for sig og inverterens fejltekster findes på de enheder,
opsætningen allerede peger på, og på dem, brugeren selv har valgt under Konfigurer → Overvågning. Aldrig i resten af Home Assistant.
En måling bruges kun, når navnet har en kendt form OG Home Assistant gemmer timetal for den. Ellers står den som "kan ikke overvåges" med grunden.
Navnene er læst i integrationernes kode (wattlas-src: DATA_PR_KANAL.md) – tests/test_maalere.py prøver dem alle."""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import opsaetning
from .const import DOMAIN
from .indstilling import kanal_mappe
from .kanaldata import LAESER
from .maalekilde import erstatninger, navn

M = "sensor.emhass_m_"
# rolle → (entitet, navn på siden). "Batterispænding" er med vilje ikke med: på syv kanaler er den et fast tal (50 V) og ikke en måling
FAELLES = {
    "last": (M + "load_w_totalpower", "Husets forbrug"), "net": (M + "grid_out_total_power", "Elnettet, køb og salg"), "bat": (M + "battery_output_w_power", "Batteriets effekt"),
    "soc": (M + "battery_soc", "Batteriets niveau"), "bat_t": (M + "battery_temperature", "Batteriets temperatur"), "inv_t": (M + "inverter_temperature", "Inverterens temperatur"),
    "l1_v": (M + "grid_current_v_l1", "Spænding på fase 1"), "l2_v": (M + "grid_current_v_l2", "Spænding på fase 2"), "l3_v": (M + "grid_current_v_l3", "Spænding på fase 3"),
    "sol": ("sensor.emhass_solproduktion_samlet", "Solcellerne i alt"), "ude": ("sensor.wattlas_udetemperatur", "Udetemperatur"),
    "bil": ("sensor.wattlas_elbil_effekt", "Elbilens ladning"), "andre": ("sensor.wattlas_forbrugere_effekt", "Fleksible forbrugere")}
ENHEDER = {"power": "W", "energy": "kWh", "voltage": "V", "electric_current": "A", "temperature": "°C"}
MED_FLERE_ENHEDER = ("solarman", "huawei_solar", "solax_modbus")  # én forbindelse = ét anlæg: også dens andre enheder (fx batteri 2) er med

_ORD = r"(?:power|voltage|current|effekt|spaending|strom|input|string|mppt)_"
STRENG = re.compile(rf"(?<![a-z0-9])(?:pv_string|pv|string|mppt)_?(?:{_ORD})?0?(\d{{1,2}})(?!\d)(?!_\d)")
BATTERI = re.compile(r"(?<![a-z0-9])(?:(?:battery|batteri|bms|storage_unit)_(\d{1,2})_(?!\d)|(?:battery|batteri)_(?:power|voltage|capacity|current|soc)_(\d{1,2})(?![\d_]))")
IKKE_BATTERI = re.compile(r"(?<![a-z0-9])(?:cell|mos|max|maximum|min|minimum|limit|rated|module|pack|imbalance|soh|health|readback)(?![a-z0-9])")
_BAAND = re.compile(r"(?<![a-z0-9])(?:i[2-9]|pm)_")  # (SolaX i parallel: en anden inverters tal læst gennem den første, og summen af dem)
FEJLTEKST = re.compile(r"(?:(?:device|battery(?:_\d{1,2})?)_(?:alarm|fault)|inverter_(?:fault|warning)_text|(?:inverter|charger|manager)_errors|alarms?|fault_\d{1,2})"
                       r"(?:_(?:binary_)?sensor)?$")
INGEN_FEJL = {"", "ok", "normal", "none", "no error", "no fault", "0", "0.0", "off", "unknown", "unavailable"}


@dataclass(frozen=True)
class Maaling:
    rolle: str          # fx "s1_v" (streng 1, spænding), "b2_w" (batteri 2, effekt), "soc"
    entitet: str
    navn: str
    grund: str = ""     # hvorfor den ikke kan overvåges ("" = den kan)


def _ren(x: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(x or "").lower())


def _nummer(moenster: re.Pattern, fast: str, navne: Iterable[str]) -> tuple[int, str] | None:
    """Tallet i navnet, og navnet derfra. Integrationens eget id går forud: et entity_id kan have fået "_2", fordi navnet var optaget, og er så ikke nummer 2."""
    for n in navne:
        if _BAAND.search(n):
            return None
        if m := moenster.search(n):
            return int(next(g for g in m.groups() if g)), n[m.start():]
        if re.search(rf"(?<![a-z0-9]){fast}", n):
            return None
    return None


def rolle(uid: str, objekt: str, klasse: str | None) -> tuple[str, int, str] | None:
    """(slags, nummer, felt) for en sensor fra inverterens enhed: ("s", 1, "v") = streng 1's spænding, ("b", 2, "w") = batteri 2's effekt."""
    navne = (_ren(uid), _ren(objekt))
    felt = {"voltage": "v", "power": "w", "current": "a"}.get(klasse or "")
    if felt and (x := _nummer(STRENG, "(?:pv|string|mppt)", navne)):
        return "s", x[0], felt
    if klasse == "battery":
        felt = "soc"
    if felt and (x := _nummer(BATTERI, "(?:battery|batteri|bms|storage)", navne)) and not IKKE_BATTERI.search(x[1]):
        ret = {"charge": "_ind", "discharge": "_ud"}.get((re.fullmatch(r"bms_\d+_(charge|discharge)_power", x[1]) or [0, ""])[1], "")  # (Growatt: to tal)
        return "b", x[0], felt + ret
    return None


def _enheder(hass: HomeAssistant, d: Mapping) -> list[str]:
    """Enhederne bag opsætningens inverter-entiteter, inverter 2 og brugerens egne valg – den første er hovedinverteren."""
    reg, dev, erst = er.async_get(hass), dr.async_get(hass), erstatninger(hass)
    egne = [navn(erst, e) for e in LAESER.get(kanal_mappe(hass) or "", ())] + [(d.get("inverter2") or {}).get("egen") or ""]
    ud: dict[str, None] = {}
    for e in egne:
        if (p := reg.async_get(e)) is not None and p.device_id and p.platform != DOMAIN:
            ud.setdefault(p.device_id)
    for i in list(ud):
        if (x := dev.async_get(i)) and (c := hass.config_entries.async_get_entry(x.config_entry_id)) and c.domain in MED_FLERE_ENHEDER:
            for y in dr.async_entries_for_config_entry(dev, c.entry_id):
                ud.setdefault(y.id)
    for i in (d.get("overvaag") or {}).get("enheder") or []:
        if dev.async_get(i) is not None:
            ud.setdefault(i)
    return list(ud)


def _klasse(p: er.RegistryEntry) -> str | None:
    return p.device_class or p.original_device_class


def find(hass: HomeAssistant) -> list[Maaling]:
    """Alle målinger, der har en rolle – også dem, der ikke kan bruges, med grunden. Om Home Assistant gemmer timetal, ses i hent()."""
    d = opsaetning(hass)
    if d is None:
        return []
    ud = [Maaling(r, e, n) for r, (e, n) in FAELLES.items()]
    valg = d.get("overvaag") or {}
    if vp := valg.get("varmepumpe"):
        ud.append(Maaling("vp", vp, "Varmepumpens elmåler"))
    reg, dev = er.async_get(hass), dr.async_get(hass)
    inv2 = reg.async_get((d.get("inverter2") or {}).get("egen") or "")
    fundet: dict[str, tuple[Maaling, int]] = {}
    foerst: dict[str, str] = {}  # slags → den første enhed, der har den: dens numre står uden enhedens navn
    for i in _enheder(hass, d):
        for p in er.async_entries_for_device(reg, i, include_disabled_entities=True):
            if p.domain != "sensor" or p.platform == DOMAIN:
                continue
            if _ren(p.unique_id).endswith(("power_losses", "power_losses_sensor")):
                r, navn_ = "tab", "Inverterens tab"
            elif (x := rolle(p.unique_id, p.entity_id.split(".")[1], _klasse(p))) is None:
                continue
            else:
                slags, n, felt = x
                foerst.setdefault(slags, i)
                egen = foerst[slags] == i
                hvor = "" if egen else f" på {d['inverter2']['navn']}" if inv2 is not None and inv2.device_id == i else f" på {(y := dev.async_get(i)) and (y.name_by_user or y.name) or 'en anden enhed'}"
                r = f"{slags}{n}{'' if egen else 'x' + i[:6]}_{felt}"
                navn_ = {"s": "Streng", "b": "Batteri"}[slags] + f" {n}{hvor}, " + {"v": "spænding", "w": "effekt", "a": "strøm", "soc": "niveau", "w_ind": "ladning", "w_ud": "afladning"}[felt]
            m = Maaling(r, p.entity_id, navn_, "Slået fra i Home Assistant. Slå den til på enhedens side, hvis den skal med." if p.disabled_by else "")
            vaegt = (bool(p.disabled_by), len(p.unique_id))  # (findes den to gange, fx med "_vpp", bruges den, der er slået til, og så den korteste)
            if r not in fundet or vaegt < fundet[r][1]:
                fundet[r] = (m, vaegt)
    ud += [m for _, (m, _v) in sorted(fundet.items(), key=lambda x: [int(y) if y.isdigit() else y for y in re.split(r"(\d+)", x[0])])]
    fra = set(valg.get("fravalgt") or ())
    return [Maaling(m.rolle, m.entitet, m.navn, "Fravalgt af dig.") if m.entitet in fra else m for m in ud]


def fejltekster(hass: HomeAssistant) -> list[str]:
    """Inverterens og batteriernes egne alarm- og fejltekster."""
    if (d := opsaetning(hass)) is None:
        return []
    reg, fra = er.async_get(hass), set((d.get("overvaag") or {}).get("fravalgt") or ())
    return sorted({p.entity_id for i in _enheder(hass, d) for p in er.async_entries_for_device(reg, i)
                   if p.domain in ("sensor", "binary_sensor") and p.platform != DOMAIN and p.entity_id not in fra
                   and any(FEJLTEKST.search(x) for x in (_ren(p.unique_id), p.entity_id.split(".")[1]))})


def fejl_nu(s: Any) -> str:
    """Den fejl, en fejltekst viser lige nu ("" = ingen eller ukendt). Navnet oversættes ikke: det er det, inverterens manual bruger."""
    if s is None or s.state.strip().lower() in INGEN_FEJL:
        return ""
    if isinstance(a := s.attributes.get("active_errors"), list):
        return ", ".join(str(x) for x in a)
    return "fejl" if s.state == "on" else s.state


async def hent(hass: HomeAssistant, entiteter: Iterable[str], fra: datetime, til: datetime | None = None) -> dict[str, list]:
    """Home Assistants timetal (gennemsnit, laveste, højeste; tællere: ændring) – de slettes ikke efter 10 dage. {} = ingen recorder."""
    if "recorder" not in hass.config.components or hass.is_stopping:
        return {}
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    return await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, fra, til, set(entiteter), "hour", ENHEDER, {"mean", "min", "max", "change"})


async def har_timetal(hass: HomeAssistant, entiteter: Iterable[str], nu: datetime) -> set[str]:
    """Dem, Home Assistant har gemt timetal for det seneste døgn."""
    return {e for e, r in (await hent(hass, entiteter, nu - timedelta(days=1))).items() if r}
