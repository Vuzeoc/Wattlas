"""Styrekanalens egne sensorer for alle kanaler (omskrivningen fase 7 – før skabeloner i kanalens YAML): maks. lade-/afladestrøm,
tidsprogrammer aktive, inverter forbundet, PV-måling OK, samlet solproduktion og kWh-tællerne, som inverteren selv har. Samme unique_id og
entity_id som skabelonerne (kerne._fra_skabeloner flytter registreringen), så historik og langtidsstatistik fortsætter.

Hver sensor regnes præcis som skabelonen (tvilling: tests/test_kanal_sensorer.py mod tests/tvilling/kanaler_skriv). Navnene står med
pladsholderne (min_inverter, min_slave, min_sunmate) og erstattes ved hver læsning med opsætningens (som installeren gjorde i YAML).
Tællerne, HA lavede i kanalens YAML (utility_meter, integration – ESPHome og SunMate), er taellere.py's (TAELLERE herunder).
Bevidst forskel: ESPHome's samlede sol lytter på pv0–pv9 (skabelonen gennemløb alle sensorer, højst én gang i minuttet) – her straks.
Toppen er kun data (installer.entiteter_i_kanal og bygget læser den uden Home Assistant)."""
from __future__ import annotations

from functools import reduce
from operator import add

M, S, SM = "min_inverter", "min_slave", "min_sunmate"
UKENDT = ("unknown", "unavailable")
PV = tuple(f"sensor.{M}_pv{i}_power" for i in range(10))  # ESPHome: skabelonen tog alle sensor.<prefix>_pv[0-9]_power


def _har(L, e: str) -> bool:
    s = L.hass.states.get(e)
    return s is not None and s.state not in UKENDT


def _tal(v, std: float = 0) -> float:
    """Som `| float(std)`."""
    from .strompris import tal
    return tal(v, std)


def _er_tal(L, e: str) -> bool:
    from .strompris import er_tal
    return er_tal(L.st(e))


def _mangler(hass, e: str) -> bool:
    """En valgfri entitet mangler helt: ingen tilstand, og ikke aktiv i registret (B2 5/12: under opstart har en registreret entitet endnu
    ingen tilstand – så er summen utilgængelig, ikke uden den; ellers faldt en livstidstæller, og statistikken talte hele tælleren igen)."""
    from homeassistant.helpers import entity_registry as er
    return hass.states.get(e) is None and ((x := er.async_get(hass).async_get(e)) is None or x.disabled_by is not None)


def _sum(krav: tuple, valgfri: tuple = (), rund: int | None = None, som_tal: bool = False):
    """has_value (SunMate: is_number) på kravene, en valgfri må mangle helt (ikke være utilgængelig); summen af `| float(0)` i rækkefølge."""
    def beregn(L, N):
        k, o = [N(e) for e in krav], [N(e) for e in valgfri]
        ok = all(_er_tal(L, e) if som_tal else _har(L, e) for e in k) and all(_mangler(L.hass, e) or _har(L, e) for e in o)
        v = reduce(add, [_tal(L.st(e)) for e in k + o])  # (som skabelonens a + b: også −0,0 bevares)
        return (round(float(v), rund) if rund is not None else v), {}, ok  # (HA's round regner i float)
    return beregn, krav + valgfri


def _rund0(v) -> int:
    """HA's `| round(0)` giver et heltal (inf/nan: fejl → utilgængelig, som skabelonen)."""
    return int(round(float(v), 0))


def _inv2(hass) -> str | None:
    """Opsætningens inverter 2, når den er AC-koblet (dens effekt lægges til solproduktionen – før skrev installeren den i kanalens YAML)."""
    from . import opsaetning
    i = (opsaetning(hass) or {}).get("inverter2") or {}
    return i.get("effekt") if i.get("ac") and i.get("effekt") else None


def _sol(krav: str, dele: tuple, inv2: bool = False):
    """is_number(første) for tilgængelighed; [0, x] | max for hver del (og inverter 2 sidst), lagt sammen og rundet til heltal W."""
    def beregn(L, N):
        i = _inv2(L.hass) if inv2 else None
        v = reduce(add, [max(0, _tal(L.st(N(x)))) for x in dele])
        if i:  # (audit 6/12: opsætningen tager enhver effekt-sensor – en i kW, fx fra en sky-integration, blev lagt til som W)
            v += max(0, _tal(L.st(i))) * (1000 if L.attr(i, "unit_of_measurement") == "kW" else 1)
        return _rund0(v), {}, _er_tal(L, N(krav))
    return beregn, dele


def _sol_esphome(L, N):
    # [0, (alle sensor.<prefix>_pv[0-9]_power … | map('float', 0) | sum)] | max | round(0) – i navneorden, som states.sensor
    v = sum((_tal(L.st(e)) for e in sorted(N(p) for p in PV) if L.hass.states.get(e) is not None), 0)
    return _rund0(max(0, v)), {}, _er_tal(L, N(f"sensor.{M}_pv1_power"))


def _tidsprogram_valg(*valg: str):
    """Deyes valgmenu: alle skal have en værdi; aktiv = masterens står ikke på Disabled."""
    def beregn(L, N):
        return L.st(N(valg[0])) != "Disabled", {}, all(_har(L, N(e)) for e in valg)
    return beregn, valg


def _kontakt(e: str, styring: str | None = None):
    def beregn(L, N):
        ok = L.st(N(e)) == "on" and (styring is None or _tal(L.st(N(styring)), -1) == 2)
        return ok, {}, _har(L, N(e))
    return beregn, (e,) + ((styring,) if styring else ())




def _forbundet(*e: str):
    def beregn(L, N):
        return all(L.st(N(x)) == "on" for x in e), {}, True
    return beregn, e


def _frisk(e: str):
    """Status-sensoren findes, har en værdi og er meldt inden for 5 min (now() - last_reported)."""
    def beregn(L, N):
        s = L.hass.states.get(N(e))
        return s is not None and s.state not in UKENDT and (L.nu() - s.last_reported).total_seconds() < 300, {}, True
    return beregn, (e,)


def _hjerteslag(e: str, egenskab: str):
    """Status-sensoren har en værdi, og målekildens hjerteslag (den nyeste melding af reservekildens hurtige målinger) er højst 5 min gammelt.
    SunMate (ESPHome) melder kun ved ændring: en status, der altid er "Normal", meldes aldrig igen (issue #5) – målingerne gør."""
    MK = "sensor.emhass_maalekilde"

    def beregn(L, N):
        return _har(L, N(e)) and L.nu().timestamp() - _tal(L.attr(MK, egenskab), 0) < 300, {}, True
    return beregn, (e, MK)


def _pv_ok(krav: tuple, valgfri: str | None = None):
    def beregn(L, N):
        ok = all(_er_tal(L, N(e)) for e in krav) and (
            valgfri is None or _er_tal(L, N(valgfri)) or L.hass.states.get(N(valgfri)) is None)
        return ok, {}, True
    return beregn, krav + ((valgfri,) if valgfri else ())


def _egen_ladestroem(e: str):
    """1.1.17: mens Wattlas har sænket ladestrømmen (tidligt solsalg), er grænsen stadig din egen – ellers regnede planen med 10 A."""
    husket = "text.wattlas_ladestroem_brugerens"  # (= ladestroem.BRUGERENS: filens top læses uden Home Assistant)
    b, k = _sum((e,))

    def beregn(L, N):
        from .ladestroem import LAV_A
        v, a, ok = b(L, N)
        return (_tal(L.st(husket)) if v == LAV_A and _er_tal(L, husket) else v), a, ok
    return beregn, k + (husket,)


def _solarman(slave: bool):
    """Deye via Solarman (og to i parallel: slaven lægges til; tidsprogram og forbindelse kræver begge)."""
    s = (lambda e: (f"{e.split('.')[0]}.{S}_{e.split('.', 1)[1][len(M) + 1:]}",)) if slave else (lambda e: ())
    n = lambda k: f"number.{M}_{k}"  # noqa: E731
    sen = lambda k: f"sensor.{M}_{k}"  # noqa: E731

    def enkel(k):  # samme sensor hos master (+ slave)
        return _sum((sen(k),) + s(sen(k)))

    def kun_master(k):  # køb/salg/forbrug måles kun ved masterens CT'er (slaven er kun med i tilgængeligheden)
        b, k_ = _sum((sen(k),) + s(sen(k)))
        return (lambda L, N: (_tal(L.st(N(sen(k)))), {}, b(L, N)[2])), k_
    return {
        "wattlas_maks_ladestroem": (_sum((n("battery_max_charging_current"),) + s(n("battery_max_charging_current"))) if slave
                                    else _egen_ladestroem(n("battery_max_charging_current"))),
        "wattlas_maks_afladestroem": _sum((n("battery_max_discharging_current"),) + s(n("battery_max_discharging_current"))),
        "wattlas_tidsprogram_aktiv": _tidsprogram_valg(f"select.{M}_time_of_use", *s(f"select.{M}_time_of_use")),
        "wattlas_i_dag_produktion": _sum((sen("today_production"),) + s(sen("today_production")), (sen("microinverter_energy_today"),), 2),
        "wattlas_total_produktion": _sum((sen("total_production"),) + s(sen("total_production")), (sen("microinverter_energy"),), 2),
        "wattlas_i_dag_koebt": kun_master("today_energy_import"),
        "wattlas_i_dag_solgt": kun_master("today_energy_export"),
        "wattlas_i_dag_forbrug": kun_master("today_load_consumption"),
        "wattlas_i_dag_ladet": enkel("today_battery_charge"),
        "wattlas_total_koebt": kun_master("total_energy_import"),
        "wattlas_total_solgt": kun_master("total_energy_export"),
        "wattlas_total_forbrug": kun_master("total_load_consumption"),
        "wattlas_forbindelse": _forbundet(f"binary_sensor.{M}_connection", *s(f"binary_sensor.{M}_connection")),
        "wattlas_pv_maaling_ok": _pv_ok((sen("pv_power"),) + s(sen("pv_power")), sen("microinverter_power")),
        "wattlas_i_dag_afladet": enkel("today_battery_discharge"),
        "emhass_solproduktion_samlet": _sol(sen("pv_power"), (sen("pv_power"),) + s(sen("pv_power")) + (sen("microinverter_power"),), inv2=True),
    }


def _esphome():
    sen = lambda k: f"sensor.{M}_{k}"  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _sum((f"number.{M}_maximum_battery_charge_current",)),
        "wattlas_maks_afladestroem": _sum((f"number.{M}_maximum_battery_discharge_current",)),
        "wattlas_tidsprogram_aktiv": _kontakt(f"switch.{M}_time_of_use"),
        "wattlas_i_dag_produktion": _sum((sen("daily_production"),), rund=2),
        "wattlas_total_produktion": _sum((sen("total_pv_production"),), rund=2),
        "wattlas_i_dag_koebt": _sum((sen("daily_energy_bought"),)),
        "wattlas_i_dag_solgt": _sum((sen("daily_energy_sold"),)),
        "wattlas_total_koebt": _sum((sen("total_energy_bought"),)),
        "wattlas_total_solgt": _sum((sen("total_energy_sold"),)),
        "wattlas_total_forbrug": _sum((sen("total_consumption"),)),
        # (1.1.1: som SunMate – HA skriver ikke en uændret ESPHome-status igen uden force_update, så "Normal" så død ud efter 5 min)
        "wattlas_forbindelse": _hjerteslag(sen("running_status"), "solarman_heartbeat"),
        "wattlas_pv_maaling_ok": _pv_ok((sen("pv1_power"), sen("pv2_power"))),
        "emhass_solproduktion_samlet": (_sol_esphome, PV),
    }


def _sunmate():
    sen = lambda k: f"sensor.{SM}_{k}"  # noqa: E731
    tal_ = lambda k: _sum((sen(k),), som_tal=True)  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _sum((f"number.{SM}_battery_max_charge",)),
        "wattlas_maks_afladestroem": _sum((f"number.{SM}_battery_max_discharge",)),
        "emhass_solproduktion_samlet": _sol(sen("pv_totalpower"), (sen("pv_totalpower"), sen("generator_w_totalpower"))),
        "wattlas_i_dag_produktion": tal_("daily_production"),
        "wattlas_total_produktion": tal_("pv_total_production"),
        "wattlas_total_koebt": tal_("total_energy_bought"),
        "wattlas_total_solgt": tal_("total_energy_sold"),
        "wattlas_i_dag_ladet": tal_("daily_battery_charge"),
        "wattlas_i_dag_afladet": tal_("daily_battery_discharge"),
        "wattlas_tidsprogram_aktiv": _kontakt(f"switch.{SM}_timeofuse", f"number.{SM}_inverter_control_mode"),
        "wattlas_forbindelse": _hjerteslag(sen("inverter_status"), "sunmate_heartbeat"),
        "wattlas_pv_maaling_ok": _pv_ok((sen("pv_totalpower"),)),
    }


def _fra_effekt(indstilling: str):
    """Kanalen melder ingen maks. strøm: brugerens maks. effekt (W) ÷ 50 V, rundet ned (HA's round(0, 'floor') giver et heltal)."""
    def beregn(L, _N):
        import math
        w = _tal(L.st(indstilling))
        return int(math.floor(w / 50)), {}, w > 0
    return beregn, (indstilling,)


FINDES = object()  # (_alle: entiteten findes – states.x.y is not none)


def _alle(*krav: tuple):
    """Tidsprogram uden programmer: sand, når hver (entitet, krav) holder. Krav: None = har en værdi, FINDES = findes, en tuple = en af dem,
    en funktion = sand for tilstanden, ellers lig med. Altid tilgængelig."""
    def holder(L, e, x):
        if x is None:
            return _har(L, e)
        if x is FINDES:
            return L.hass.states.get(e) is not None
        return L.st(e) in x if isinstance(x, tuple) else x(L.st(e)) if callable(x) else L.st(e) == x

    def beregn(L, N):
        return all(holder(L, N(e), x) for e, x in krav), {}, True
    return beregn, tuple(e for e, _x in krav)


def _fra_max(e: str):
    """Batteriets maks. effekt er egenskaben "max" på dets effekt-indstilling (W) ÷ 50 V, rundet ned; tilgængelig, når den er et tal."""
    def beregn(L, N):
        import math
        from .strompris import er_tal
        a = L.attr(N(e), "max")
        return int(math.floor(_tal(a) / 50)), {}, er_tal(a)
    return beregn, (e,)


def _forskel(a: str, b: str):
    """[0, a − b] | max | round(0) – begge skal være tal."""
    def beregn(L, N):
        return _rund0(max(0, _tal(L.st(N(a))) - _tal(L.st(N(b))))), {}, _er_tal(L, N(a)) and _er_tal(L, N(b))
    return beregn, (a, b)


def _huawei(emma: bool):
    H, B, HM, E = "min_huawei", "min_luna", "min_hmaaler", "min_emma"
    sen = lambda p, k: f"sensor.{p}_{k}"  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _fra_max(f"number.{B}_maximum_charging_power"),
        "wattlas_maks_afladestroem": _fra_max(f"number.{B}_maximum_discharging_power"),
        "emhass_solproduktion_samlet": _effekt(sen(H, "input_power")),
        "wattlas_huawei_husforbrug": (_effekt(sen(E, "load_power")) if emma else
                                      _forskel(sen(H, "active_power"), sen(HM, "active_power"))),
        "wattlas_i_dag_ladet": _sum((sen(B, "day_charge"),)),
        "wattlas_i_dag_afladet": _sum((sen(B, "day_discharge"),)),
        "wattlas_total_koebt": _sum((sen(E, "total_supply_from_grid") if emma else sen(HM, "consumption"),)),
        "wattlas_total_solgt": _sum((sen(E, "total_feed_in_to_grid") if emma else sen(HM, "exported"),)),
        "wattlas_tidsprogram_aktiv": _alle((f"number.{B}_maximum_discharging_power", None), (f"switch.{B}_charge_from_grid", None),
                                           (f"select.{E}_ess_control_mode", ("maximum_self_consumption", "third_party_dispatch")) if emma else
                                           (f"select.{B}_working_mode", "maximise_self_consumption")),
        "wattlas_forbindelse": _frisk(sen(H, "device_status")),
        "wattlas_pv_maaling_ok": _pv_ok((sen(H, "input_power"),)),
    }


def _effekt(e: str, faktor: float = 1, vend: bool = False):
    """[0, (−)x · faktor] | max | round(0) – fx kW → W, og købet som det negative af nettets effekt. Tilgængelig, når x er et tal."""
    def beregn(L, N):
        x = _tal(L.st(N(e)))
        x = -x if vend else x
        return _rund0(max(0, x * faktor)), {}, _er_tal(L, N(e))
    return beregn, (e,)


def _to(e1: str, e2: str):
    """[0, x1 + x2] | max | round(0) (Solis' husforbrug: hus + bypass). Tilgængelig, når x1 er et tal."""
    def beregn(L, N):
        return _rund0(max(0, _tal(L.st(N(e1))) + _tal(L.st(N(e2))))), {}, _er_tal(L, N(e1))
    return beregn, (e1, e2)


def _modbus(navn: str, pv: str, pv_kw: bool, netto: str, net_kw: bool, ladet: str, afladet: str, status: str, tidsprogram: tuple, husforbrug: str | None):
    """Sofar, SolaX og Solis (solax_modbus): samme sensorer med kanalens navne; *_kw = den effekt er i kW (× 1000; husforbruget som solen)."""
    P = f"min_{navn}"
    sen = lambda k: f"sensor.{P}_{k}"  # noqa: E731
    k, kn = (1000 if pv_kw else 1), (1000 if net_kw else 1)
    d = {
        "wattlas_maks_ladestroem": _fra_effekt("number.wattlas_maks_ladeeffekt_w"),
        "wattlas_maks_afladestroem": _fra_effekt("number.wattlas_maks_afladeeffekt_w"),
        "emhass_solproduktion_samlet": _effekt(sen(pv), k),
        f"wattlas_{navn}_netkoeb": _effekt(sen(netto), kn, vend=True),
        f"wattlas_{navn}_solgt": _effekt(sen(netto), kn),
        "wattlas_i_dag_ladet": _sum((sen(ladet),), som_tal=True),
        "wattlas_i_dag_afladet": _sum((sen(afladet),), som_tal=True),
        "wattlas_tidsprogram_aktiv": _alle(*((x.format(P=P), krav) for x, krav in tidsprogram)),
        "wattlas_forbindelse": _frisk(sen(status)),
        "wattlas_pv_maaling_ok": _pv_ok((sen(pv),)),
    }
    if husforbrug:
        d[f"wattlas_{navn}_husforbrug"] = _effekt(sen(husforbrug), k)
    return d


def _indstilling(e: str):
    """Brugerens egen indstilling som den er (float); tilgængelig, når den er over 0."""
    def beregn(L, N):
        v = _tal(L.st(N(e)))
        return v, {}, v > 0
    return beregn, (e,)


def _nul(krav: str):
    """Altid 0 (off-grid sælger ikke); tilgængelig, når målingen er et tal."""
    def beregn(L, N):
        return 0, {}, _er_tal(L, N(krav))
    return beregn, (krav,)


def _nyeste(*maal: str):
    """Forbundet: den nyeste af målingerne (de, der findes og er tal) er ændret inden for 5 min (as_timestamp(last_changed))."""
    def beregn(L, N):
        nyest = 0
        for e in maal:
            s = L.hass.states.get(N(e))
            if s is not None and _er_tal(L, N(e)):
                nyest = max(nyest, s.last_changed.timestamp())
        return L.nu().timestamp() - nyest < 300, {}, True
    return beregn, maal


def _spf():
    P = "min_spf"
    sen = lambda k: f"sensor.{P}_{k}"  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _indstilling("number.wattlas_maks_ladestroem_a"),
        "wattlas_maks_afladestroem": _indstilling("number.wattlas_maks_afladestroem_a"),
        "emhass_solproduktion_samlet": _effekt(sen("sol")),
        "wattlas_spf_netkoeb": _effekt(sen("net")),
        "wattlas_spf_solgt": _nul(sen("net")),
        "wattlas_spf_lader_med": _effekt(sen("batteri")),
        "wattlas_spf_aflader_med": _effekt(sen("batteri"), vend=True),
        "wattlas_tidsprogram_aktiv": _alle((sen("output"), None), (sen("lader"), None)),
        "wattlas_forbindelse": _nyeste(*(sen(k) for k in ("forbrug", "net", "batteri", "netspaending", "batterispaending"))),
        "wattlas_pv_maaling_ok": _pv_ok((sen("sol"),)),
    }


def _growatt():
    G = "min_growatt"
    sen = lambda k: f"sensor.{G}_{k}"  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _fra_effekt("number.wattlas_maks_ladeeffekt_w"),
        "wattlas_maks_afladestroem": _fra_effekt("number.wattlas_maks_afladeeffekt_w"),
        "emhass_solproduktion_samlet": _effekt(sen("pv_power_total")),
        "wattlas_i_dag_ladet": _sum((sen("today_s_battery_input_energy"),), som_tal=True),
        "wattlas_i_dag_afladet": _sum((sen("today_s_battery_output_energy"),), som_tal=True),
        "wattlas_tidsprogram_aktiv": _alle((f"select.{G}_vpp_status", "Enabled"), (f"select.{G}_vpp_remote_control", None)),
        "wattlas_forbindelse": _frisk(sen("machine_status")),
        "wattlas_pv_maaling_ok": _pv_ok((sen("pv_power_total"),)),
    }


def _sph():
    """1.1.3 Growatt SPH (GEN3): som Growatt; "tidsprogrammer aktive" = Wattlas' to vinduer kan læses (Battery/Grid First 1)."""
    G = "min_sph"
    sen = lambda k: f"sensor.{G}_{k}"  # noqa: E731
    return {
        "wattlas_maks_ladestroem": _fra_effekt("number.wattlas_maks_ladeeffekt_w"),
        "wattlas_maks_afladestroem": _fra_effekt("number.wattlas_maks_afladeeffekt_w"),
        "emhass_solproduktion_samlet": _effekt(sen("pv_power_total")),
        "wattlas_i_dag_ladet": _sum((sen("today_s_battery_input_energy"),), som_tal=True),
        "wattlas_i_dag_afladet": _sum((sen("today_s_battery_output_energy"),), som_tal=True),
        "wattlas_tidsprogram_aktiv": _alle((f"select.{G}_battery_first_time_1", None), (f"select.{G}_grid_first_time_1", None)),
        "wattlas_forbindelse": _frisk(sen("machine_status")),
        "wattlas_pv_maaling_ok": _pv_ok((sen("pv_power_total"),)),
    }


def _sonnen():
    """SonnenBatterie: alt læses af statussensorens og konfigurationens egenskaber (batteriets API)."""
    st, kf = "sensor.min_sonnen_status", "sensor.min_sonnen_konfiguration"

    def a(L, N, e, navn, std=0):
        return _tal(L.attr(N(e), navn), std)

    def er(L, N, e, navn):
        from .strompris import er_tal
        return er_tal(L.attr(N(e), navn))

    def maks(L, N):  # konfigurationens tilstand (IC_InverterMaxPower_w – ikke en egenskab; PR #3) ÷ batteriets spænding
        return _rund0(_tal(L.st(N(kf))) / a(L, N, st, "Ubat", 1)), {}, a(L, N, st, "Ubat") > 0 and _er_tal(L, N(kf))

    def effekt(navn, vend=False):
        def beregn(L, N):
            x = a(L, N, st, navn)
            return _rund0(max(0, -x if vend else x)), {}, er(L, N, st, navn)
        return beregn, (st,)

    def tidsprogram(L, N):
        return L.st("binary_sensor.wattlas_forbindelse") == "on" and er(L, N, st, "OperatingMode"), {}, True
    return {
        "wattlas_maks_ladestroem": (maks, (st, kf)), "wattlas_maks_afladestroem": (maks, (st, kf)),
        "emhass_solproduktion_samlet": effekt("Production_W"),
        "min_sonnen_netkoeb": effekt("GridFeedIn_W", vend=True), "min_sonnen_solgt": effekt("GridFeedIn_W"),
        "min_sonnen_ladet": effekt("Pac_total_W", vend=True), "min_sonnen_afladet": effekt("Pac_total_W"),
        "wattlas_tidsprogram_aktiv": (tidsprogram, ("binary_sensor.wattlas_forbindelse", st)),
        "wattlas_forbindelse": _frisk(st),
        "wattlas_pv_maaling_ok": (lambda L, N: (er(L, N, st, "Production_W"), {}, True), (st,)),
    }


INV2 = ("deye_solarman", "deye_parallel")  # kanalerne, hvor en AC-koblet inverter 2 lægges til solproduktionen (de andre afviser den)
SPEC = {"deye_solarman": _solarman(False), "deye_parallel": _solarman(True), "deye_esphome": _esphome(), "sunmate": _sunmate(), "growatt": _growatt(), "growatt_sph": _sph(), "huawei": _huawei(False),
        "huawei_emma": _huawei(True), "growatt_spf": _spf(), "sonnen": _sonnen(),
        "sofar": _modbus("sofar", "pv_power_total", True, "active_power_pcc_total", True, "battery_input_energy_today", "battery_output_energy_today",
                         "system_state", (("select.{P}_energy_storage_mode", None), ("button.{P}_passive_update_battery_charge_discharge", FINDES)),
                         "active_power_load_sys"),
        "solax": _modbus("solax", "pv_power_total", False, "grid_feed_in_power", False, "battery_input_energy_today", "battery_output_energy_today",
                         "run_mode", (("select.{P}_remotecontrol_power_control_mode_1", None), ("button.{P}_remotecontrol_trigger_mode_1_7", FINDES)),
                         None),
        "solis": _modbus("solis", "pv_total_power", False, "meter_active_power_total", True, "battery_charge_today", "battery_discharge_today",
                         "inverter_status", (("button.{P}_apply_remote_dispatch", FINDES),
                                             ("sensor.{P}_remote_dispatch_function_version", lambda s: _tal(s) >= 1)), None)
        | {"wattlas_solis_husforbrug": _to("sensor.min_solis_house_load", "sensor.min_solis_bypass_load")}}  # (fase 7: styringen er også Python nu)
# navn, enhed, device_class, state_class (som skabelonerne – ens i alle kanaler)
_E = ("kWh", "energy", "total_increasing")
META = {"wattlas_maks_ladestroem": ("Wattlas maks. ladestrøm", "A", None, None),
        "wattlas_maks_afladestroem": ("Wattlas maks. afladestrøm", "A", None, None),
        "wattlas_tidsprogram_aktiv": ("Wattlas tidsprogrammer aktive", None, None, None),
        "wattlas_i_dag_produktion": ("Wattlas produktion i dag", *_E), "wattlas_total_produktion": ("Wattlas produktion i alt", *_E),
        "wattlas_i_dag_koebt": ("Wattlas købt i dag", *_E), "wattlas_i_dag_solgt": ("Wattlas solgt i dag", *_E),
        "wattlas_i_dag_forbrug": ("Wattlas forbrug i dag", *_E), "wattlas_i_dag_ladet": ("Wattlas batteri ladet i dag", *_E),
        "wattlas_total_koebt": ("Wattlas købt i alt", *_E), "wattlas_total_solgt": ("Wattlas solgt i alt", *_E),
        "wattlas_total_forbrug": ("Wattlas forbrug i alt", *_E),
        "wattlas_forbindelse": ("Wattlas inverter forbundet", None, "connectivity", None),
        "wattlas_pv_maaling_ok": ("Wattlas PV-måling OK", None, None, None),
        "wattlas_i_dag_afladet": ("Wattlas batteri afladet i dag", *_E),
        "emhass_solproduktion_samlet": ("EMHASS Solproduktion samlet", "W", "power", "measurement"),
        "wattlas_huawei_husforbrug": ("Wattlas husforbrug", "W", "power", "measurement"),
        **{f"wattlas_{k}_{x}": (f"Wattlas {n} {t}", "W", "power", "measurement") for k, n in (("sofar", "Sofar"), ("solax", "SolaX"), ("solis", "Solis"))
           for x, t in (("netkoeb", "netkøb"), ("solgt", "solgt"))},
        "wattlas_sofar_husforbrug": ("Wattlas Sofar husforbrug", "W", "power", "measurement"),
        "wattlas_solis_husforbrug": ("Wattlas Solis husforbrug", "W", "power", "measurement"),
        "wattlas_spf_netkoeb": ("Wattlas SPF netkøb", "W", "power", "measurement"), "wattlas_spf_solgt": ("Wattlas SPF solgt", "W", "power", "measurement"),
        "wattlas_spf_lader_med": ("Wattlas SPF lader med", "W", "power", "measurement"),
        "wattlas_spf_aflader_med": ("Wattlas SPF aflader med", "W", "power", "measurement"),
        "wattlas_total_ladet": ("Wattlas batteri ladet i alt", *_E), "wattlas_total_afladet": ("Wattlas batteri afladet i alt", *_E),
        **{f"min_sonnen_{k}": (f"min_sonnen {n}", "W", "power", "measurement") for k, n in (("netkoeb", "netkøb"), ("solgt", "solgt"), ("ladet", "ladet"),
                                                                                               ("afladet", "afladet"))}}
# HA's tællere i kanalens YAML (taellere.py): dagstæller (utility_meter, cycle: daily) eller energi (integration: W → kWh)
TAELLERE = {"deye_esphome": {"wattlas_i_dag_forbrug": ("dag", "sensor.wattlas_total_forbrug"),
                             "wattlas_i_dag_ladet": ("dag", f"sensor.{M}_total_charge_of_the_battery"),
                             "wattlas_i_dag_afladet": ("dag", f"sensor.{M}_total_discharge_of_the_battery")},
            "sunmate": {"wattlas_total_forbrug": ("energi", "sensor.emhass_m_load_w_totalpower"),
                        "wattlas_i_dag_koebt": ("dag", "sensor.wattlas_total_koebt"), "wattlas_i_dag_solgt": ("dag", "sensor.wattlas_total_solgt"),
                        "wattlas_i_dag_forbrug": ("dag", "sensor.wattlas_total_forbrug")},
            "growatt": {"wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"),
                        "wattlas_total_forbrug": ("energi", "sensor.min_growatt_total_load_power"),
                        "wattlas_total_koebt": ("energi", "sensor.min_growatt_total_import_power"),
                        "wattlas_total_solgt": ("energi", "sensor.min_growatt_total_export_power"),
                        **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt")}},
            **{m: {"wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"),
                   "wattlas_total_forbrug": ("energi", "sensor.wattlas_huawei_husforbrug"),
                   **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt")}}
               for m in ("huawei", "huawei_emma")},
            **{m: {"wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"),
                   "wattlas_total_forbrug": ("energi", forbrug),
                   "wattlas_total_koebt": ("energi", f"sensor.wattlas_{m}_netkoeb"), "wattlas_total_solgt": ("energi", f"sensor.wattlas_{m}_solgt"),
                   **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt")}}
               for m, forbrug in (("sofar", "sensor.wattlas_sofar_husforbrug"), ("solax", "sensor.min_solax_house_load"),
                                  ("solis", "sensor.wattlas_solis_husforbrug"))}}
TAELLERE["growatt_sph"] = {
    "wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"), "wattlas_total_forbrug": ("energi", "sensor.min_sph_total_house_load"),
    "wattlas_total_koebt": ("energi", "sensor.min_sph_ac_power_to_user_total"), "wattlas_total_solgt": ("energi", "sensor.min_sph_ac_power_to_grid_total"),
    **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt")}}
TAELLERE["growatt_spf"] = {
    "wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"), "wattlas_total_forbrug": ("energi", "sensor.min_spf_forbrug"),
    "wattlas_total_koebt": ("energi", "sensor.wattlas_spf_netkoeb"), "wattlas_total_solgt": ("energi", "sensor.wattlas_spf_solgt"),
    "wattlas_total_ladet": ("energi", "sensor.wattlas_spf_lader_med"), "wattlas_total_afladet": ("energi", "sensor.wattlas_spf_aflader_med"),
    **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt", "ladet", "afladet")}}
TAELLERE["sonnen"] = {  # (Sonnen har ingen tællere i API'et)
    "wattlas_total_produktion": ("energi", "sensor.emhass_solproduktion_samlet"), "wattlas_total_koebt": ("energi", "sensor.min_sonnen_netkoeb"),
    "wattlas_total_solgt": ("energi", "sensor.min_sonnen_solgt"), "wattlas_total_forbrug": ("energi", "sensor.min_sonnen_status"),
    "wattlas_total_ladet": ("energi", "sensor.min_sonnen_ladet"), "wattlas_total_afladet": ("energi", "sensor.min_sonnen_afladet"),
    **{f"wattlas_i_dag_{k}": ("dag", f"sensor.wattlas_total_{k}") for k in ("produktion", "forbrug", "koebt", "solgt", "ladet", "afladet")}}
BLIVER: dict = {}  # skabeloner, der bevidst bliver i kanalens YAML (fase 7: ingen – Solis' husforbrug fulgte med styringen til Python)
GAMMEL = {"dag": ("utility_meter", "{}_single_tariff"), "energi": ("integration", "{}")}  # (platform, unique_id) i HA's register for YAML-tælleren
BINAERE = ("wattlas_tidsprogram_aktiv", "wattlas_forbindelse", "wattlas_pv_maaling_ok")
FRISK = ("wattlas_forbindelse",)  # bruger now() hos de fleste kanaler (last_reported/last_changed): genberegnes også hvert minut


def navne(mappe: str) -> list[str]:
    """Inverterens navne (med pladsholderne), kanalens sensorer læser – til opsætningens tjek (ikke pv0–pv9: dem søgte skabelonen)."""
    return sorted({e for uid, (_f, k) in SPEC.get(mappe, {}).items() for e in k if ".min_" in e and not (mappe == "deye_esphome" and uid == "emhass_solproduktion_samlet")}
                  | {k for _a, k in TAELLERE.get(mappe, {}).values() if ".min_" in k})  # (pladsholderne begynder alle med "min_")


INSTALLERET = "wattlas_installeret_ved_start"  # hass.data: de installerede pakkers tekst ved opstarten (kerne.async_setup)


def i_yaml(hass, uid: str) -> bool:
    """Står tælleren stadig i de installerede pakker (de gamle, før genstarten efter en opdatering)? Så kører den dér."""
    import re
    return re.search(rf"\bunique_id: {uid}\s*[,}}\n]", (hass.data.get(INSTALLERET) or "") + "\n") is not None  # (også på én linje: SPF)


def taellere(hass) -> list:
    """Den installerede kanals tællere som entiteter (taellere.py) – ikke dem, der stadig står i YAML (de venter til genstarten)."""
    from .taellere import KLASSER
    N = _navngiver(hass)
    return [KLASSER[art](uid, META[uid][0], N(kilde)) for uid, (art, kilde) in TAELLERE.get(_mappe(hass), {}).items() if not i_yaml(hass, uid)]


def gamle_taellere(hass) -> list[tuple[str, str, str]]:
    """(platform, unique_id, nyt unique_id) for den installerede kanals tællere i HA's register (YAML-tællerne, der flyttes til Wattlas)."""
    return [(GAMMEL[art][0], GAMMEL[art][1].format(uid), uid) for uid, (art, _k) in TAELLERE.get(_mappe(hass), {}).items()]


def _mappe(hass) -> str | None:
    from . import maalinger
    return maalinger._mappe(hass)


def _navngiver(hass):
    from . import maalekilde
    erst = maalekilde.erstatninger(hass)
    return lambda e: maalekilde.navn(erst, e)


def _beskrivelser():
    from .strompris import Beskrivelse

    def beskriv(uid):
        navn, enhed, dc, sc = META[uid]

        def beregn(L):
            return SPEC[_mappe(L.hass)][uid][0](L, _navngiver(L.hass))

        def kilder(L):
            N, m = _navngiver(L.hass), _mappe(L.hass)
            i = _inv2(L.hass) if uid == "emhass_solproduktion_samlet" and m in INV2 else None
            return tuple(N(e) for e in SPEC.get(m, {}).get(uid, (None, ()))[1]) + ((i,) if i else ())
        return Beskrivelse(uid, navn, None, beregn, kilder, enhed=enhed, device_class=dc, state_class=sc, minut=uid in FRISK,
                           domaene="binary_sensor" if uid in BINAERE else "sensor", kun=lambda h: uid in SPEC.get(_mappe(h), {}))
    return tuple(beskriv(u) for u in META)


try:
    SENSORER = _beskrivelser()
except ImportError:  # (indlæst uden pakken: kun data)
    SENSORER = ()
