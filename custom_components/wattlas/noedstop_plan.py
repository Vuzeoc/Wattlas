"""Nødstoppets plan (omskrivningen fase 8, wattlas-src/port/NOEDSTOP_PYTHON.md): de kald, der giver inverteren, forbrugerne og varmtvandet
tilbage, udregnet af den levende kode hvert minut og gemt hos stubben (__init__.py), så den kan afspille dem uden at kende kanalen – også når
resten af integrationen ikke kan indlæses.

Deye-familien får de direkte kald til inverteren, som `emhass_selvforbrug` ender med gennem kanalens mellemled (bevist ens på 300 tilfældige
udgangspunkter, port/prototype_noedstop/test_plan_tvilling.py). De andre kanaler får selvforbruget gennem kernen (wattlas.selvforbrug, kontrol.py – kaldet springes over,
når integrationen er død), og deres egen styring slipper inverteren, når Wattlas ikke styrer. Kanalerne med styring i Python
(kanalstyring.py) får desuden "slip": de direkte kald, der slipper inverteren, når integrationen er død.
Et kald er [domæne, tjeneste, data(, hvis)]: tekster i data og hvis er skabeloner, der regnes ved afspilningen.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import timedelta

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.template import Template

from . import TJEK_MELLEMLED, indstilling, installer, mellemled  # (TJEK_MELLEMLED: stubbens – samme tjek i planen og uden plan)
from .hjaelpere import GAMMEL
from .strompris import Laeser, er_tal, tal

_LOGGER = logging.getLogger(__name__)
NS = "wattlas_noedstop"  # hass.data: stubbens nødstop
DEYE = set(mellemled.KANALER)  # (kanalerne, hvis mellemled er integrationens: Deye-familien og SunMate – direkte kald, ikke selvforbrugs-scriptet gennem døde mellemled)
NETLADNING = ["wattlas_netladning"] + [f"emhass_netladning_p{i}" for i in range(1, 7)]
OVERTAGET = "switch.emhass_har_overtaget"
SPAERRET = ("", "unknown", "unavailable")
VV_GEMT, VV_FOER = "number.wattlas_varmtvand_brugerens", "text.wattlas_varmtvand_foer"  # (som varmtvand.GEMT/FOER)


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


def deye(hass, proxier: dict, reserve: float | None, aflad_w: float, storm: bool = False, maks_w: float | None = None,
         salg: tuple[str, str] | None = None, at: mellemled.Arbejdstilstand | None = None) -> tuple[list, str, str]:
    """Netladning fra (et led, der ikke står "fra" – også et utilgængeligt) og alle seks programmer på reserven og afladegrænsen.
    Tjekket: netladningen fra, og (de første minutter) at programmernes tal er landet i inverteren – ellers prøves der igen.
    at (1.1.0 Deye via Solarman, 1.1.1 ESPHome: arbejdstilstanden, mellemled.WORK_MODE): reserven og afladegrænsen skrives aldrig, mens den
    står i salgsvalget ("Export First"/"Selling first" – de solgte fra batteriet) – så får alle seks effekt 0 i stedet (også brugerens egen
    Export First og en død kerne uden gemt plan; S13 5/12).
    salg (batterisalg.i_plan): (arbejdstilstand, brugerens) – tilstanden sættes tilbage FØRST, og programmerne skrives kun, når den læses
    tilbage som andet end salgsvalget, OG batteriet målt ikke sælger mere (kanalens egne tal – virker uden kernen); tjekket kræver
    brugerens tilstand. SunMate (1.1.1): arbejdstilstanden er et tal (number) – sammenlignes og skrives som tal."""
    kald, ude, ef = [], "", ""

    def er(e: str, x: str) -> str:
        return f"(states('{e}') | float(-1) == {float(x)})" if e.startswith("number.") else f"is_state('{e}', {x!r})"
    if at:
        ef = er(at.entitet, at.salg)
        ude = f"not {ef}"
    if salg and at:
        wm, bruger = salg
        kald = [["number", "set_value", {"entity_id": wm, "value": float(bruger)}, f"{{{{ not {er(wm, bruger)} }}}}"] if wm.startswith("number.")
                else ["select", "select_option", {"entity_id": wm, "option": bruger}, f"{{{{ not is_state('{wm}', {bruger!r}) }}}}"]]
        ude = (f"has_value('{wm}') and {ude} and [states('{at.batt}') | float(0), -(states('{at.net}') | float(0))]"
               f" | min <= 300")  # (batterisalg.MARGEN_W)
    kald += [k for u in NETLADNING
             for k in _kald(hass, proxier[u]["turn_off"], hvis=f"{{{{ not ({_indre(proxier[u]['availability'])}) or ({_indre(proxier[u]['state'])}) }}}}")]
    soc, w = min_soc(reserve, storm), aflad(aflad_w)
    if maks_w is not None:
        w = min(w, int(maks_w))
    def tal(u: str, v) -> list:  # kun når tallet ikke allerede står – planen afspilles hvert minut, til tjekket holder (audit 4/12 B5)
        p = proxier[u]
        return _kald(hass, p["set_value"], v, hvis=f"{{{{ ({_indre(p['state'])}) | float(-1) != {v}{' and ' + ude if ude else ''} }}}}")
    for i in range(1, 7):
        kald += tal(f"wattlas_program_{i}_soc", soc)
        if w > 0:  # 0 W må aldrig skrives (Deye lukker så for solen ved fuldt batteri)
            kald += tal(f"wattlas_program_{i}_power", w)
    # solsalget tilbage, som selvforbruget gør, når styringen ikke er "til" (Wattlas slår det fra ved negativ pris; ellers stod det slukket – audit 3/12 A3)
    sol = proxier["wattlas_solsalg"]
    kald += _kald(hass, sol["turn_on"], hvis=f"{{{{ ({_indre(sol['availability'])}) and not ({_indre(sol['state'])}) "
                                            "and not is_state('switch.emhass_styring_aktiv', 'on') }}")
    hoved = proxier["wattlas_netladning"]
    led = [f"({_indre(hoved['availability'])}) and not ({_indre(hoved['state'])})"]
    led += [f"(not ({_indre(proxier[u]['availability'])}) or not ({_indre(proxier[u]['state'])}))" for u in NETLADNING[1:]]
    tal_ = [(k[2]["entity_id"], float(k[2]["value"])) for k in kald if k[1] == "set_value" and not (salg and k[2]["entity_id"] == salg[0])]
    if ef:  # i Export First: effekt 0 i alle seks (inv. 1) – kun mens den står dér, og kun hvor det ikke allerede står (ikke med i tjekket)
        for i in range(1, 7):
            p_ = proxier[f"wattlas_program_{i}_power"]
            kald += _kald(hass, p_["set_value"], 0, hvis=f"{{{{ {ef} and ({_indre(p_['state'])}) | float(-1) != 0 }}}}")
    if salg:  # (også i det milde tjek: et utilgængeligt valg er ikke bevis for, at salget er stoppet)
        led = [er(*salg)] + led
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


def lader(hass) -> list:
    """Elbil-laderen stoppes, når Wattlas styrer den (som lader.stop: kontakt/knap/valg og strømmen ned, kun et tal: 0 A, OCPP: 0 A på
    transaktionen, Easee: pause og 0 A) – så den ikke lader uden fasevagt, mens resten er død (audit 4/12 C5). Kun mens laderen bruger strøm
    (eller dens effekt er ukendt): et bekræftet stop sendes ikke igen hvert minut."""
    s = hass.data.get("wattlas_lader")  # (lader.NOEGLE – den kørende styring)
    if s is None or getattr(s, "sendt", None) is None or getattr(s, "skygge", False):
        return []
    d = s.d
    eff = d.get("effekt") or ""
    # som lader._effekt (audit 5/12 A1): enheden læses, når planen afspilles (OCPP melder i kW), og fortegnet tæller ikke (omvendt strømtang)
    hvis = (f"not is_number(states('{eff}')) or (states('{eff}') | float | abs) * (1000 if state_attr('{eff}', 'unit_of_measurement') == 'kW' "
            f"else 1) > 300")
    ud: list = []
    if d.get("slags") == "ocpp" and d.get("transaktion") and d.get("devid"):
        tx = d["transaktion"]
        return [["ocpp", "set_charge_rate", {"devid": d["devid"], "conn_id": 1, "custom_profile": {
            "chargingProfileId": 1, "stackLevel": 0, "chargingProfilePurpose": "TxProfile", "chargingProfileKind": "Relative",
            "transactionId": f"{{{{ states('{tx}') | int(0) }}}}",
            "chargingSchedule": {"chargingRateUnit": "A", "chargingSchedulePeriod": [{"startPeriod": 0, "limit": 0}]}}},
                 f"{{{{ ({hvis}) and states('{tx}') | int(0) > 0 }}}}"]]
    if d.get("slags") == "easee" and d.get("enhed"):
        return [["easee", "action_command", {"device_id": d["enhed"], "action_command": "pause"}, f"{{{{ {hvis} }}}}"],
                ["easee", "set_charger_dynamic_limit", {"device_id": d["enhed"], "current": 0}, f"{{{{ {hvis} }}}}"]]
    if e := d.get("til_fra"):
        if e.startswith("select."):
            ud.append(["select", "select_option", {"entity_id": e, "option": d.get("fra_valg")}, f"{{{{ {hvis} }}}}"])
        else:
            ud.append(["homeassistant", "turn_on" if d.get("omvendt") else "turn_off", {"entity_id": e}, f"{{{{ {hvis} }}}}"])
    elif knap := d.get("stop"):
        ud.append(["button", "press", {"entity_id": knap}, f"{{{{ {hvis} }}}}"])
    if strom := d.get("strom"):  # kun et tal: 0 A (opsætningen tillader det kun, når det kan); ellers strømmen ned til tallets laveste
        st = hass.states.get(strom)
        lav = 0 if not ud else int(max(0.0, tal(st.attributes.get("min") if st else 0, 0)))
        ud.append(["number", "set_value", {"entity_id": strom, "value": lav}, f"{{{{ {hvis} }}}}"])
    return ud


def varmtvand(hass) -> list:
    """Varmtvandet tilbage (som kerne._varmtvand_tilbage): brugerens mål, eller en boost stoppes/valget sættes tilbage. Værdierne skrives ind i
    planen: varmtvandets hukommelse er integrationens egne entiteter (varmtvand.py), som er utilgængelige, når resten ikke kører – derfor
    nulstilles den heller ikke her. Kører resten igen, rydder varmtvand.py den (målet er allerede tilbage, så det er uden virkning)."""
    L = Laeser(hass)
    ent, valg = L.st("text.wattlas_varmtvand_entitet"), L.st("text.wattlas_varmtvand_boost")
    # (indstilling.eid: i vinduet før anden genstart styrer den gamle automation stadig og skriver i de gamle input_*-hjælpere)
    gemt, foer = tal(L.st(indstilling.eid(hass, VV_GEMT)), 0), L.st(indstilling.eid(hass, VV_FOER))
    foer = "" if foer in SPAERRET else foer
    klar = f"states('{ent}') not in ['unavailable', 'unknown']"
    dom = ent.split(".", 1)[0] if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", ent) else ""
    if dom in ("water_heater", "number") and gemt > 0:
        # kun når beholderen ikke allerede viser brugerens mål (ellers et nyt kald hvert minut; en fejlet tilbagestilling prøves så igen)
        nu_ = f"state_attr('{ent}', 'temperature')" if dom == "water_heater" else f"states('{ent}')"
        return [[dom, "set_temperature" if dom == "water_heater" else "set_value", {"entity_id": ent, "temperature" if dom == "water_heater" else "value": gemt},
                 f"{{{{ {klar} and ({nu_} | float(-999) - {gemt}) | abs > 0.4 }}}}"]]
    if dom in ("switch", "input_boolean") and foer:  # (også en, der endnu ikke viser "on")
        return [[dom, "turn_off", {"entity_id": ent}, f"{{{{ {klar} }}}}"]]
    if dom in ("select", "input_select") and foer:  # kun hvis den stadig står på Wattlas' valg – eller er "unknown" (myUplink efter et udfald)
        b = chr(0xAD)  # (blød bindestreg: valget sammenlignes uden, som varmtvand.py)
        return [[dom, "select_option", {"entity_id": ent, "option": foer},
                 f"{{{{ (states('{ent}') | replace('{b}', '')) in [{valg.replace(b, '')!r}, 'unknown'] and {foer!r} in (state_attr('{ent}', 'options') or []) }}}}"]]
    return []


def lav(hass: HomeAssistant, kanal: str | None, proxier: dict | None, forrige_aflad: float = 0) -> dict:
    """forrige_aflad: den sidste afladegrænse over 0 (fra den gemte plan) – står sensorerne på 0 lige efter start, skrives den i stedet for 0 W."""
    L = Laeser(hass)
    reserve = tal(L.st("number.wattlas_reserve"), 15) if er_tal(L.st("number.wattlas_reserve")) else None
    # (rundet som i kaldene: grænsen følger batterispændingen, og planen gemmes ved hver ændring – ellers en skrivning til disken næsten hvert minut; A7)
    aflad_w = aflad(tal(L.st("sensor.emhass_ui_afladegraense_w"), 0) or tal(L.st("sensor.emhass_ui_plan_afladegraense_w"), 0) or forrige_aflad)
    storm = L.st("binary_sensor.wattlas_storm") == "on" and L.st("switch.emhass_styring_aktiv") == "on"
    m = hass.states.get("number.wattlas_program_1_power")
    maks = m.attributes.get("max") if m is not None and m.state not in SPAERRET else None
    behov = {*NETLADNING, *(f"wattlas_program_{i}_{x}" for i in range(1, 7) for x in ("soc", "power"))}
    slip: list = []
    blind = ""
    if kanal in DEYE and proxier and behov <= set(proxier):
        from . import batterisalg
        inv, tjek, mild = deye(hass, proxier, reserve, aflad_w, storm, maks, batterisalg.i_plan(hass), batterisalg.vagt_navne(hass))
    else:  # (selvforbruget gennem mellemleddene med den huskede reserve og afladegrænse – lever integrationen, slipper kanalen så selv)
        inv = [["wattlas", "selvforbrug", {k: v for k, v in (("reserve_gemt", reserve), ("aflad_gemt", aflad_w)) if v}]]  # (fase 8: kontrol.py)
        tjek = mild = TJEK_MELLEMLED
        from . import kanalstyring  # (først her: en fejl i kanalstyringen må ikke tage Deye-familiens plan med sig)
        if (ks := kanalstyring.KANALER.get(kanal)) is not None:
            # kanalens styring er Python (fase 7): er integrationen død, gør scriptet intet – stubben slipper inverteren direkte ("slip")
            ks = ks(hass)
            inv[0].append(f"{{{{ has_value('{kanalstyring.KANAL_HJAELPERE[kanal][0].entity_id}') }}}}")  # (findes kun, mens integrationen lever)
            slip, tjek, mild = ks.slip()
            blind = ks.blind()
    return {"overtaget": L.st(OVERTAGET) == "on", "kanal": kanal, "aflad_w": aflad_w, "inverter": inv, "forbrugere": forbrugere(hass),
            "varmtvand": varmtvand(hass), "lader": lader(hass), "slip": slip, "tjek": tjek, "tjek_mild": mild, "blind": blind}


def egen_plan(hass: HomeAssistant, data: dict) -> dict | None:
    """Stubben har ingen gemt plan (integrationen døde allerede ved den første opstart efter opdateringen): for kanalerne, hvis mellemled eller
    styring er integrationens, regnes planen ud fra opsætningen (og kanalens gemte hukommelse). Ellers None (selvforbrugs-scriptet som før)."""
    kanal = installer.KANALER.get(data.get("kanal"), (None,))[0]
    proxier = mellemled.for_opsaetning(data) if kanal in DEYE else None
    from .hjaelpere import KANAL_HJAELPERE  # (kun data)
    if not proxier and kanal not in KANAL_HJAELPERE:
        return None
    plan = lav(hass, kanal, proxier)
    return {k: plan[k] for k in ("inverter", "slip", "tjek", "tjek_mild", "blind")}


async def gem(hass: HomeAssistant, _nu=None) -> None:
    """Planen udregnes og gemmes hos stubben, hvis den er ændret. Inverterens navne tages fra opsætningen hver gang (mellemled.py – et
    kanalskift før genstarten må ikke give en plan for den gamle kanal). Kaldes også, når et af kanalens flag skifter (kanalstyring.py)."""
    ns = hass.data.get(NS)
    # kun mens HA kører: under opstarten mangler entiteter endnu (fx stormen → for lav reserve i planen), og under nedlukningen
    # forsvinder de (fx varmtvandets hukommelse → intet at sætte tilbage) – så står den sidste hele plan
    if ns is None or getattr(ns, "doed", False) or hass.state is not CoreState.running:
        return
    from . import opsaetning
    d = opsaetning(hass)  # (også under en fjernelse: kanalens plan, ikke en uden kanal)
    kanal = installer.KANALER.get(d.get("kanal"), (None,))[0] if d else None
    try:
        proxier = mellemled.for_opsaetning(d) if d and kanal in DEYE else None  # (samme navne som kanalens mellemled)
        plan = lav(hass, kanal, proxier, (ns.plan or {}).get("aflad_w") or 0)
    except Exception:  # noqa: BLE001 (den gemte plan står; næste minut prøves igen)
        _LOGGER.exception("Wattlas: nødstoppets plan kunne ikke udregnes")
        return
    if plan != ns.plan:
        await ns.gem(plan)


def opret(hass: HomeAssistant) -> None:
    """Planen udregnes hvert minut og gemmes hos stubben, når den er ændret (og straks, når HA er startet)."""
    from functools import partial

    from homeassistant.helpers.start import async_at_started
    g = partial(gem, hass)
    async_track_time_interval(hass, g, timedelta(minutes=1))
    async_at_started(hass, g)
    # varmtvandets værdier står i planen: straks, når det hæves/en boost startes (ikke først om et minut)
    # … og "har overtaget": stubben går efter planens, når resten er død – ellers op til et minut gammel efter en overtagelse (audit 3/12 A6)
    # … og batterisalget (1.1.0): tilstanden skal i planen, så snart Wattlas kan have sat salgsvalget (gemmes også før skrivningen)
    async_track_state_change_event(hass, [*indstilling.med_gamle([OVERTAGET]), "switch.wattlas_batterisalg_aktiv", "text.wattlas_batterisalg_brugerens", VV_GEMT, VV_FOER, *(GAMMEL[e.split(".")[0]] + e[e.index("."):] for e in (VV_GEMT, VV_FOER)),
                                          "text.wattlas_varmtvand_entitet", "text.wattlas_varmtvand_boost"], g)
