"""Styrekanalernes skrive-mellemled som data (omskrivningen fase 7): de 21 kontakter og tal, kernen skriver til (netladning pr. program,
netladning, solsalg, netladestrøm, programmernes SOC og effekt), og hvilke inverter-entiteter de skriver til.

Kun data og ingen Home Assistant-import (som kanaldata.py). Navnene har kanalens pladsholder (min_inverter, min_slave, min_sunmate);
`for_opsaetning` sætter brugerens prefix ind på samme måde som installeren gør i kanalfilerne. `skabeloner` giver præcis de skabeloner, kanalens
YAML har (test_mellemled tjekker det mod styrekanaler/*), så nødstoppets plan ikke længere skal læse den installerede kanal-YAML.
Kun de kanaler, hvis mellemled skriver direkte til inverterens egne entiteter (Deye-familien og SunMate); de øvrige har deres egne automationer.
"""
from __future__ import annotations

from typing import NamedTuple

PROGRAMMER = range(1, 7)
# kanalens mappe → (pladsholder, netladning pr. program: ("valg", navn) | ("kontakt", navn), netladning, solsalg, netladestrøm, SOC, effekt,
#                   slave-pladsholder (parallel: tilgængelig kun med begge; effekt og strøm deles), tallene tilgængelige som tal (SunMate), maks.-standard)
_KANALER = {
    "deye_solarman": ("min_inverter", ("valg", "select.{p}_program_{i}_charging"), "switch.{p}_battery_grid_charging", "switch.{p}_export_surplus",
                      "number.{p}_battery_grid_charging_current", "number.{p}_program_{i}_soc", "number.{p}_program_{i}_power", None, False, 100),
    "deye_parallel": ("min_inverter", ("valg", "select.{p}_program_{i}_charging"), "switch.{p}_battery_grid_charging", "switch.{p}_export_surplus",
                      "number.{p}_battery_grid_charging_current", "number.{p}_program_{i}_soc", "number.{p}_program_{i}_power", "min_slave", False, 100),
    "deye_esphome": ("min_inverter", ("kontakt", "switch.{p}_time_point_{i}_charge_enable"), "switch.{p}_grid_charge", "switch.{p}_solar_sell",
                     "number.{p}_maximum_battery_grid_charge_current", "number.{p}_time_point_{i}_capacity", "number.{p}_time_point_{i}_power", None, False, 100),
    "sunmate": ("min_sunmate", ("kontakt", "switch.{p}_charge_p{i}"), "switch.{p}_grid_charge", "switch.{p}_solar_sell",
                "number.{p}_battery_max_grid_charge", "number.{p}_timepoint_{i}_capacity", "number.{p}_timepoint_{i}_power", None, True, 0),
}
KANALER = tuple(_KANALER)
NAVNE = {**{f"emhass_netladning_p{i}": f"EMHASS netladning program {i}" for i in PROGRAMMER}, "wattlas_netladning": "Wattlas netladning",
         "wattlas_solsalg": "Wattlas solsalg", "wattlas_netladestroem": "Wattlas netladestrøm",
         **{f"wattlas_program_{i}_{x}": f"Wattlas program {i} {'SOC' if x == 'soc' else 'effekt'}" for i in PROGRAMMER for x in ("soc", "power")}}


def _tilg(navne: list[str], som_tal: bool) -> str:
    return "{{ " + (f"is_number(states('{navne[0]}'))" if som_tal else " and ".join(f"has_value('{n}')" for n in navne)) + " }}"


def _kontakt(art: str, e: str, slave: str | None) -> dict:
    navne = [e] + ([slave] if slave else [])
    if art == "valg":
        return {"state": f"{{{{ states('{e}') in ['Grid', 'Both'] }}}}", "availability": _tilg(navne, False),
                "turn_on": [{"action": "select.select_option", "target": {"entity_id": e}, "data": {"option": "Grid"}}],
                "turn_off": [{"action": "select.select_option", "target": {"entity_id": e}, "data": {"option": "Disabled"}}]}
    return {"state": f"{{{{ is_state('{e}', 'on') }}}}", "availability": _tilg(navne, False),
            "turn_on": [{"action": "switch.turn_on", "target": {"entity_id": e}}], "turn_off": [{"action": "switch.turn_off", "target": {"entity_id": e}}]}


def _tal(e: str, slave: str | None, delt: bool, som_tal: bool, maks_std: int, enhed: str) -> dict:
    """delt: parallel – inverterne deler (Wattlas ser summen: 2 × masterens; der skrives halvdelen, rundet ned, til masteren)."""
    navne = [e] + ([slave] if slave else [])
    return {"state": f"{{{{ {'2 * ' if delt else ''}states('{e}') | float(0) }}}}", "availability": _tilg(navne, som_tal),
            "min": f"{{{{ state_attr('{e}', 'min') | float(0) }}}}",
            "max": (f"{{{{ state_attr('{e}', 'max') | float(100) + state_attr('{slave}', 'max') | float(100) }}}}" if delt
                    else f"{{{{ state_attr('{e}', 'max') | float({maks_std}) }}}}"),
            "step": f"{{{{ {'2 * ' if delt else ''}state_attr('{e}', 'step') | float(1) }}}}",
            "set_value": [{"action": "number.set_value", "target": {"entity_id": e},
                           "data": {"value": "{{ ((value | float(0)) / 2) | round(0, 'floor') }}" if delt else "{{ value }}"}}],
            "unit_of_measurement": enhed}


def _spec(mappe: str) -> dict | None:
    """{unique_id: {art: valg|kontakt|tal, e, slave, delt, som_tal, maks_std, enhed}} med kanalens pladsholdere."""
    if mappe not in _KANALER:
        return None
    p, (art, prog), net, sol, stroem, soc, eff, slave_p, som_tal, maks_std = _KANALER[mappe]

    def n(skabelon: str, i: int = 0) -> str:
        return skabelon.format(p=p, i=i)

    def k(art_: str, e: str) -> dict:  # (slaven: samme navn med slavens pladsholder)
        return {"art": art_, "e": e, "slave": e.replace(f"{p}_", f"{slave_p}_", 1) if slave_p else None}

    def t(e: str, delt: bool, enhed: str) -> dict:
        return k("tal", e) | {"delt": delt, "som_tal": som_tal, "maks_std": maks_std, "enhed": enhed}
    ud = {f"emhass_netladning_p{i}": k(art, n(prog, i)) for i in PROGRAMMER}
    ud["wattlas_netladning"], ud["wattlas_solsalg"] = k("kontakt", n(net)), k("kontakt", n(sol))
    ud["wattlas_netladestroem"] = t(n(stroem), bool(slave_p), "A")
    for i in PROGRAMMER:
        ud[f"wattlas_program_{i}_soc"] = t(n(soc, i), False, "%")
        ud[f"wattlas_program_{i}_power"] = t(n(eff, i), bool(slave_p), "W")
    return ud


def skabeloner(mappe: str) -> dict | None:
    """{unique_id: {state, availability, turn_on/turn_off | min, max, step, set_value, unit_of_measurement}} med kanalens pladsholdere –
    præcis som kanalens YAML (nødstoppets plan bruger dem)."""
    sp = _spec(mappe)
    if sp is None:
        return None
    return {u: _tal(x["e"], x["slave"], x["delt"], x["som_tal"], x["maks_std"], x["enhed"]) if x["art"] == "tal" else _kontakt(x["art"], x["e"], x["slave"])
            for u, x in sp.items()}


def _navngiv(x, erstat: list):
    if isinstance(x, str):
        for f in erstat:
            x = f(x)
        return x
    if isinstance(x, dict):
        return {k: _navngiv(v, erstat) for k, v in x.items()}
    if isinstance(x, list):
        return [_navngiv(v, erstat) for v in x]
    return x


_GEMT: dict = {}  # (hvad, kanal, prefix, ekstra) → navnene: hvert mellemled spørger ved hver læsning (audit 4/12 A5 – 21 × 2 opbygninger pr. skrivning)


def _med_navne(data: dict, hvad):
    noegle = (hvad.__name__, data.get("kanal"), data.get("prefix"), tuple(sorted((data.get("ekstra") or {}).items())))
    if noegle not in _GEMT:  # (et nyt prefix eller nye ekstra navne = ny nøgle: intet bliver forældet)
        _GEMT[noegle] = _byg(data, hvad)
    return _GEMT[noegle]


def _byg(data: dict, hvad):
    try:
        from . import installer
    except ImportError:
        import installer
    kanal = installer.KANALER.get(data.get("kanal"))
    if kanal is None or (ud := hvad(kanal[0])) is None:
        return None
    erstat = {kanal[1]: data.get("prefix") or kanal[1], **(data.get("ekstra") or {})}
    return _navngiv(ud, [lambda t, p=p, ny=ny: installer._erstat(t, p, ny) for p, ny in erstat.items()])


class Arbejdstilstand(NamedTuple):
    """Salg fra batteriet: inverterens arbejdstilstand (select – eller number, SunMate 1.1.1) og kanalens navne for den."""
    entitet: str   # valget (select) eller tallet (number: Deyes register 142 som tal; valgene er så tallene som tekst, "0", "2")
    salg: str      # valget, der sælger fra batteriet
    standard: str  # brugerens tilstand, når den ikke kendes
    batt: str      # batteriets effekt (+ = afladning) og nettets (+ = køb) – kanalens egne sensorer: stubbens tjek virker uden kernen
    net: str
    vent_s: float  # tilbagelæsningen af valget højst (ESPHome viser først valget efter næste aflæsning)
    stop: str = ""  # 1.1.3 kanaler med styring i Python: valget er Wattlas' eget, og nødstoppets "slip" stopper salget med et kald til denne
    salgsloft: str = ""  # 1.1.3 inverterens eget loft for salget i alt (W) – kun hvor navnet kendes (Deye Solarman: Max Sell Power); "" = intet


# 1.1.0 salg fra batteriet (eksperimentel): arbejdstilstanden er målt på en rigtig Deye via Solarman (december 2026). 1.1.1: Deye via ESPHome
# (klatremis) – samme Deye-register (142), men ESPHome-skrivevejen er IKKE målt; klatremis læser registrene hvert 15. s, og valget vises først
# efter næste aflæsning (det er ikke optimistisk). 1.1.1: SunMate Pulse (ESPHome) – number "pulse_workmode", ANTAGET register 142 som tal
# (0 = Selling first, 1 = Zero export to load, 2 = Zero export to CT; ikke målt), og ANTAGET samme forsinkede visning som ESPHome. Parallel kan ikke
WORK_MODE = {"deye_solarman": Arbejdstilstand("select.min_inverter_work_mode", "Export First", "Zero Export To CT",
                                              "sensor.min_inverter_battery_power", "sensor.min_inverter_grid_power", 15,
                                              salgsloft="number.min_inverter_grid_max_export_power"),
             "deye_esphome": Arbejdstilstand("select.min_inverter_limit_control_mode", "Selling first", "Zero export to CT",
                                             "sensor.min_inverter_battery_output_power", "sensor.min_inverter_total_grid_power", 45),
             "sunmate": Arbejdstilstand("number.min_sunmate_workmode", "0", "2", "sensor.min_sunmate_battery_output_w_power",
                                        "sensor.min_sunmate_grid_out_total_power", 45),
             # 1.1.3 (eksperimentel, ikke målt): Growatt (VPP) og Growatt SPH har ingen arbejdstilstand – valget er kanalens hukommelse
             # (hjaelpere._salg), og kanalens styring (kanalstyring.py) oversætter "Sælg" til inverteren: negativ VPP Power / Grid First 1.
             # Stubbens tjek bruger kanalens "slip" (ingen batt/net her)
             "growatt": Arbejdstilstand("select.wattlas_growatt_salg", "Sælg", "Normal", "", "", 2, "select.min_growatt_vpp_remote_control"),
             "growatt_sph": Arbejdstilstand("select.wattlas_sph_salg", "Sælg", "Normal", "", "", 2, "select.min_sph_grid_first_time_1"),
             # 1.1.5 (eksperimentel, ikke målt): SolaX (Enabled Battery Control), Sofar (Passive, batteriet låst på −effekten), Solis (Battery
             # Charge, negativ effekt) og Huawei/EMMA (tvungen afladning) – samme mønster som Growatt; stop = det kald i kanalens "slip", der
             # stopper salget (Huawei: tjenesten, den har ingen entitet). Inverterens eksportgrænse er her Wattlas' solsalg (0 = stoppet), ikke et
             # selvstændigt salgsloft – den er ikke med i eksportloftet (en lav grænse fanges af bekræftelsen på målt eksport)
             "solax": Arbejdstilstand("select.wattlas_solax_salg", "Sælg", "Normal", "", "", 2, "select.min_solax_remotecontrol_power_control_mode_1"),
             "sofar": Arbejdstilstand("select.wattlas_sofar_salg", "Sælg", "Normal", "", "", 2, "number.min_sofar_passive_minimum_battery_power"),
             "solis": Arbejdstilstand("select.wattlas_solis_salg", "Sælg", "Normal", "", "", 2, "button.min_solis_disable_remote_dispatch"),
             **{m: Arbejdstilstand("select.wattlas_huawei_salg", "Sælg", "Normal", "", "", 2, "huawei_solar.stop_forcible_charge")
                for m in ("huawei", "huawei_emma")}}


def work_mode(data: dict) -> Arbejdstilstand | None:
    """Inverterens arbejdstilstand med brugerens navne – eller None: kanalen kan ikke sælge fra batteriet."""
    try:
        from . import installer
    except ImportError:
        import installer
    kanal = installer.KANALER.get(data.get("kanal"))
    if kanal is None or (a := WORK_MODE.get(kanal[0])) is None:
        return None
    p = data.get("prefix") or kanal[1]
    return a._replace(**{k: installer._erstat(getattr(a, k), kanal[1], p) for k in ("entitet", "batt", "net", "stop", "salgsloft")})


# 1.1.17 tidligt solsalg: batteriets højeste ladestrøm (sænkes, mens solen sælges – ladestroem.py). Kun hvor inverterens entitet er kendt fra en rigtig
# Deye; ESPHome, parallel og SunMate er ikke med
LADESTROEM = {"deye_solarman": "number.min_inverter_battery_max_charging_current"}


def ladestroem(data: dict) -> str | None:
    """Entiteten med brugerens navn – eller None: kanalen kan ikke."""
    try:
        from . import installer
    except ImportError:
        import installer
    kanal = installer.KANALER.get(data.get("kanal"))
    if kanal is None or (e := LADESTROEM.get(kanal[0])) is None:
        return None
    return installer._erstat(e, kanal[1], data.get("prefix") or kanal[1])


def for_opsaetning(data: dict) -> dict | None:
    """Skabelonerne med brugerens navne (opsætningens kanal, prefix og ekstra prefixer) – som installeren skriver dem i kanalfilerne."""
    return _med_navne(data, skabeloner)


def spec(data: dict) -> dict | None:
    """Mellemleddene med brugerens navne som data (integrationens entiteter, mellemled_entitet.py)."""
    return _med_navne(data, _spec)
