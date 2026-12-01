"""Nødstoppets plan (omskrivningen fase 8, wattlas-src/port/NOEDSTOP_PYTHON.md): de kald, der giver inverteren, forbrugerne og varmtvandet
tilbage, udregnet af den levende kode hvert minut og gemt hos stubben (__init__.py), så den kan afspille dem uden at kende kanalen – også når
resten af integrationen ikke kan indlæses.

Deye-familien får de direkte kald til inverteren, som `emhass_selvforbrug` ender med gennem kanalens mellemled (bevist ens på 300 tilfældige
udgangspunkter, port/prototype_noedstop/test_plan_tvilling.py). De andre kanaler bruger indtil videre selvforbrugs-scriptet (deres mellemled
er YAML til fase 7, og deres egne automationer slipper inverteren, når Wattlas ikke styrer).
Et kald er [domæne, tjeneste, data(, hvis)]: tekster i data og hvis er skabeloner, der regnes ved afspilningen.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import timedelta

import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.template import Template

from . import indstilling, installer
from .strompris import Laeser, er_tal, tal

_LOGGER = logging.getLogger(__name__)
NS = "wattlas_noedstop"  # hass.data: stubbens nødstop
DEYE = {"deye_solarman", "deye_parallel", "deye_esphome"}
NETLADNING = ["wattlas_netladning"] + [f"emhass_netladning_p{i}" for i in range(1, 7)]
OVERTAGET = "input_boolean.emhass_har_overtaget"
SPAERRET = ("", "unknown", "unavailable")
# selvforbrugets vent gennem mellemleddene: hovedkontakten fra, og intet program står på netladning (også stubbens plan uden gemt plan)
TJEK_MELLEMLED = ("{{ is_state('switch.wattlas_netladning', 'off') "
                  + "".join(f"and (states('switch.emhass_netladning_p{i}') != 'on') " for i in range(1, 7)) + "}}")


def noedstop_aktiv(hass: HomeAssistant) -> bool:
    """Stubbens nødstop har givet inverteren tilbage, fordi resten ikke kunne sættes op: reguleringen og forbrugerne må ikke skrive imod det."""
    return bool(getattr(hass.data.get(NS), "doed", False))


def min_soc(reserve: float | None, storm: bool) -> int:
    """= selvforbrugets min_soc: [[5, reserve, 80 ved storm] | max, 100] | min | int."""
    return int(min(max(5, 15 if reserve is None else reserve, 80 if storm else 0), 100))


def aflad(x: float) -> int:
    """= selvforbrugets aflad_w: hele 500 W fra 500 W, ellers hele 100 W. 0 = skriv ingen effekt."""
    return int(math.floor(x / 500) * 500 if x >= 500 else math.floor(x / 100) * 100)


def _indre(skabelon: str) -> str:
    return skabelon.strip().removeprefix("{{").removesuffix("}}").strip()


def _kald(hass, handlinger: list, value=None, hvis: str | None = None) -> list:
    ud = []
    for h in handlinger:
        domaene, tjeneste = h["action"].split(".", 1)
        data = {k: Template(v, hass).async_render({"value": value}) if isinstance(v, str) else v for k, v in (h.get("data") or {}).items()}
        ud.append([domaene, tjeneste, {"entity_id": h["target"]["entity_id"]} | data] + ([hvis] if hvis else []))
    return ud


def deye(hass, proxier: dict, reserve: float | None, aflad_w: float, storm: bool = False, maks_w: float | None = None) -> tuple[list, str, str]:
    """Netladning fra (et led, der ikke står "fra" – også et utilgængeligt) og alle seks programmer på reserven og afladegrænsen.
    Tjekket: netladningen fra, og (de første minutter) at programmernes tal er landet i inverteren – ellers prøves der igen."""
    kald = [k for u in NETLADNING
            for k in _kald(hass, proxier[u]["turn_off"], hvis=f"{{{{ not ({_indre(proxier[u]['availability'])}) or ({_indre(proxier[u]['state'])}) }}}}")]
    soc, w = min_soc(reserve, storm), aflad(aflad_w)
    if maks_w is not None:
        w = min(w, int(maks_w))
    for i in range(1, 7):
        kald += _kald(hass, proxier[f"wattlas_program_{i}_soc"]["set_value"], soc)
        if w > 0:  # 0 W må aldrig skrives (Deye lukker så for solen ved fuldt batteri)
            kald += _kald(hass, proxier[f"wattlas_program_{i}_power"]["set_value"], w)
    hoved = proxier["wattlas_netladning"]
    led = [f"({_indre(hoved['availability'])}) and not ({_indre(hoved['state'])})"]
    led += [f"(not ({_indre(proxier[u]['availability'])}) or not ({_indre(proxier[u]['state'])}))" for u in NETLADNING[1:]]
    tal_ = [(k[2]["entity_id"], float(k[2]["value"])) for k in kald if k[1] == "set_value"]
    streng = " and ".join(led + [f"states('{e}') | float(-1) == {v}" for e, v in tal_])
    mild = " and ".join(led + [f"(not has_value('{e}') or states('{e}') | float(-1) == {v})" for e, v in tal_])
    return kald, "{{ " + streng + " }}", "{{ " + mild + " }}"


def forbrugere(hass) -> list:
    """De fleksible forbrugere, Wattlas styrer, slukkes (kun en, der er tændt)."""
    ud = []
    for i in range(1, 4):
        e = (s.state if (s := hass.states.get(indstilling.eid(hass, f"text.wattlas_forbruger{i}_entitet"))) else "")
        if hass.states.is_state(indstilling.eid(hass, f"switch.wattlas_forbruger{i}_aktiv"), "on") and re.fullmatch(r"(switch|light|input_boolean)\.[a-z0-9_]+", e):
            ud.append(["homeassistant", "turn_off", {"entity_id": e}, f"{{{{ is_state('{e}', 'on') }}}}"])
    return ud


def varmtvand(hass) -> list:
    """Varmtvandet tilbage (som kerne._varmtvand_tilbage): brugerens mål, eller en boost stoppes/valget sættes tilbage. Værdierne læses ved
    afspilningen (de huskes i varmtvandets egne hjælpere)."""
    ent = (s.state if (s := hass.states.get("text.wattlas_varmtvand_entitet")) else "")
    gemt, foer = "input_number.wattlas_varmtvand_brugerens", "input_text.wattlas_varmtvand_foer"
    klar = f"states('{ent}') not in ['unavailable', 'unknown']"
    boost = f"states('{foer}') not in ['', 'unknown', 'unavailable']"
    dom = ent.split(".", 1)[0] if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", ent) else ""
    if dom in ("water_heater", "number"):
        hvis = f"{{{{ states('{gemt}') | float(0) > 0 and {klar} }}}}"
        felt = "temperature" if dom == "water_heater" else "value"
        # brugerens mål nulstilles først, når beholderen viser det (en fejlet tilbagestilling prøves så igen næste minut)
        nu_ = f"state_attr('{ent}', 'temperature')" if dom == "water_heater" else f"states('{ent}')"
        return [[dom, "set_temperature" if dom == "water_heater" else "set_value", {"entity_id": ent, felt: f"{{{{ states('{gemt}') | float }}}}"}, hvis],
                ["input_number", "set_value", {"entity_id": gemt, "value": 0},
                 f"{{{{ states('{gemt}') | float(0) > 0 and {nu_} | float(-1) == states('{gemt}') | float(0) }}}}"]]
    if dom in ("switch", "input_boolean"):
        return [[dom, "turn_off", {"entity_id": ent}, f"{{{{ {boost} and {klar} }}}}"],
                ["input_text", "set_value", {"entity_id": foer, "value": ""}, f"{{{{ {boost} and is_state('{ent}', 'off') }}}}"]]
    if dom in ("select", "input_select"):
        valg = (s.state if (s := hass.states.get("text.wattlas_varmtvand_boost")) else "")
        hvis = f"{{{{ {boost} and is_state('{ent}', {valg!r}) and states('{foer}') in (state_attr('{ent}', 'options') or []) }}}}"
        return [[dom, "select_option", {"entity_id": ent, "option": f"{{{{ states('{foer}') }}}}"}, hvis],
                ["input_text", "set_value", {"entity_id": foer, "value": ""}, f"{{{{ {boost} and {klar} and not is_state('{ent}', {valg!r}) }}}}"]]
    return []


def laes_proxier(config_dir: str) -> dict | None:
    """Kanalens mellemled fra den installerede styrekanal (brugerens navne): {unique_id: konfiguration} for skabelon-kontakter og -tal."""
    from pathlib import Path
    if not (pkg := installer.packages_mappe(config_dir)):
        return None
    sti = Path(config_dir) / pkg / "wattlas_kanal"
    L = type("L", (yaml.SafeLoader,), {})
    L.add_multi_constructor("!", lambda l, s, n: None)
    ud = {}
    for f in sorted(sti.glob("*.yaml")):
        d = yaml.load(f.read_text(encoding="utf-8"), L) or {}
        for b in d.get("template") or []:
            for k in ("switch", "number"):
                for s in b.get(k) or []:
                    if isinstance(s, dict) and s.get("unique_id"):
                        ud[s["unique_id"]] = s
    return ud or None


def lav(hass: HomeAssistant, kanal: str | None, proxier: dict | None, forrige_aflad: float = 0) -> dict:
    """forrige_aflad: den sidste afladegrænse over 0 (fra den gemte plan) – står sensorerne på 0 lige efter start, skrives den i stedet for 0 W."""
    L = Laeser(hass)
    reserve = tal(L.st("number.wattlas_reserve"), 15) if er_tal(L.st("number.wattlas_reserve")) else None
    aflad_w = tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) or tal(L.st("sensor.emhass_ui_plan_afladegraense_w"), 0) or forrige_aflad
    storm = L.st("binary_sensor.wattlas_storm") == "on" and L.st("switch.emhass_styring_aktiv") == "on"
    m = hass.states.get("number.wattlas_program_1_power")
    maks = m.attributes.get("max") if m is not None and m.state not in SPAERRET else None
    behov = {*NETLADNING, *(f"wattlas_program_{i}_{x}" for i in range(1, 7) for x in ("soc", "power"))}
    if kanal in DEYE and proxier and behov <= set(proxier):
        inv, tjek, mild = deye(hass, proxier, reserve, aflad_w, storm, maks)
    else:  # (kanalens egne automationer slipper inverteren; selvforbruget gennem mellemleddene med den huskede reserve og afladegrænse)
        inv = [["script", "emhass_selvforbrug", {k: v for k, v in (("reserve_gemt", reserve), ("aflad_gemt", aflad_w)) if v}]]
        tjek = mild = TJEK_MELLEMLED
    return {"overtaget": L.st(OVERTAGET) == "on", "kanal": kanal, "aflad_w": aflad_w, "inverter": inv, "forbrugere": forbrugere(hass),
            "varmtvand": varmtvand(hass), "tjek": tjek, "tjek_mild": mild}


def opret(hass: HomeAssistant) -> None:
    """Planen udregnes hvert minut og gemmes hos stubben, når den er ændret (og straks, når HA er startet). Kanalens mellemled læses hver
    gang (få små filer; et kanalskift før genstarten må ikke give en plan for den gamle kanal)."""
    from homeassistant.helpers.start import async_at_started

    async def gem(_nu=None) -> None:
        ns = hass.data.get(NS)
        if ns is None or getattr(ns, "doed", False):
            return
        e = hass.config_entries.async_entries("wattlas")
        kanal = installer.KANALER.get(e[0].data.get("kanal"), (None,))[0] if e else None
        try:
            proxier = await hass.async_add_executor_job(laes_proxier, hass.config.config_dir) if kanal in DEYE else None
            plan = lav(hass, kanal, proxier, (ns.plan or {}).get("aflad_w") or 0)
        except Exception:  # noqa: BLE001 (den gemte plan står; næste minut prøves igen)
            _LOGGER.exception("Wattlas: nødstoppets plan kunne ikke udregnes")
            return
        if plan != ns.plan:
            await ns.gem(plan)

    async_track_time_interval(hass, gem, timedelta(minutes=1))
    async_at_started(hass, gem)
