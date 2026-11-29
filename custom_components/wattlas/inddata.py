"""Styringens inddata som egne sensorer (før: skabeloner i wattlas_elbil.yaml, wattlas_forbruger.yaml, wattlas_styring.yaml og
emhass_fuldladning.yaml, omskrivningen fase 3): elbilens og de fleksible forbrugeres effekt (husprognosen trækker dem fra), "kun fra
elnettet", en aktiv tilsidesættelse, stoppet solsalg og fuldt batteri. Rene beregninger som 0.9.0's skabeloner – tests/test_inddata.py.
Tilsidesættelsen og solsalgs-stoppet læser Wattlas' driftsflag, som stadig er YAML-hjælpere (de følger, når logikken, der skriver dem, flyttes)."""
from __future__ import annotations

from .kilder import as_timestamp, rund
from .strompris import som_skabelon, Beskrivelse, Laeser, Resultat, er_tal, tal

ELBIL, LOAD, HOLD = "text.wattlas_elbil_entitet", "sensor.emhass_m_load_w_totalpower", "switch.wattlas_elbil_hold"
EFFEKT = "sensor.wattlas_elbil_effekt"
TS, TS_TIL, TS_SOC = "input_select.wattlas_tilsidesaettelse", "input_datetime.wattlas_tilsidesaet_til", "input_number.wattlas_tilsidesaet_soc"
SALG_TIL, SOC = "input_datetime.wattlas_solsalg_stop_til", "sensor.emhass_m_battery_soc"


def heltal(v, std):
    """Som skabelonernes | int(std)."""
    try:
        return int(v, 10) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError, OverflowError):
            return std


def elbil_effekt(L: Laeser) -> Resultat:
    e = L.st(ELBIL)
    enhed = L.attr(e, "unit_of_measurement")
    ok = e.startswith("sensor.") and er_tal(L.st(e)) and enhed in ("W", "kW") and er_tal(L.st(LOAD))
    p = abs(tal(L.st(e), 0) * (1000 if enhed == "kW" else 1))
    return ((rund(p, 0) if p > 0 and tal(L.st(LOAD), 0) >= p / 2 else 0) if ok else None), {}, ok  # (en strømtang kan sidde omvendt)


def elbil_hold(L: Laeser) -> Resultat:
    return L.st(HOLD) == "on" and tal(L.st(EFFEKT), 0) > 500, {}, True


def _forbruger(i: int) -> tuple[str, str, str]:
    return f"number.wattlas_forbruger{i}_effekt", f"switch.wattlas_forbruger{i}_aktiv", f"text.wattlas_forbruger{i}_entitet"


def forbrugere_effekt(L: Laeser) -> Resultat:
    """De tændte forbrugere, som målingen kan rumme (en tændt termostat, der holder pause, tælles ikke med)."""
    hus = tal(L.st(LOAD), 0) - tal(L.st(EFFEKT), 0)
    p = 0
    for i in (1, 2, 3):
        eff, aktiv, ent = _forbruger(i)
        pi = tal(L.st(eff), 0)
        if L.st(aktiv) == "on" and L.st(L.st(ent)) == "on" and hus - p >= pi:
            p += pi
    return rund(p, 0), {}, er_tal(L.st(LOAD))


def _forbrugere_kilder(L: Laeser) -> tuple[str, ...]:
    return (LOAD, EFFEKT) + tuple(x for i in (1, 2, 3) for x in (*_forbruger(i), L.st(_forbruger(i)[2])))


def tilsidesaettelse(L: Laeser) -> Resultat:
    return (L.st(TS) != "ingen" and as_timestamp(L.st(TS_TIL), 0) > L.nu().timestamp()), \
        {"tilstand": L.st(TS), "til": L.st(TS_TIL), "lad_til": heltal(L.st(TS_SOC), 80)}, True


def solsalg_stoppet(L: Laeser) -> Resultat:
    return as_timestamp(L.st(SALG_TIL), 0) > L.nu().timestamp(), {}, True


def batteri_fuldt(L: Laeser) -> Resultat:
    return tal(L.st(SOC), 0) >= 98.5, {}, er_tal(L.st(SOC))


SKYGGE_K = "switch.wattlas_skygge"
_LADER_FELTER = ("bil_km", "bil_soc", "effekt_w", "fast_a", "fejl", "graense_a", "hold_kan", "klar", "min_a", "noed", "ordre_a", "p_maks_w", "plads_a",
                 "rest_kwh", "skygge", "tilsluttet", "w_pr_a")


def lader(d, L: Laeser, *_) -> Resultat:
    """Laderens seneste melding (hændelsen wattlas_lader fra lader.py): grund, ordre, plads … til appen og planen. Laderen læser selv `tid`
    efter en genstart (gendannet). Som trigger-skabelonen i wattlas_lader.yaml: hver værdi tolkes som et skabelonresultat, en manglende
    er tom tekst."""
    som = lambda k: som_skabelon(str(d[k])) if k in d else ""  # noqa: E731
    return (str(d["grund"]) if "grund" in d else ""), {**{k: som(k) for k in _LADER_FELTER}, "tid": L.nu().isoformat()}, True


def skygge(d, L: Laeser, _tilstand) -> Resultat:
    """Skyggetilstand: Wattlas skriver intet, men melder, hvad det ville have skrevet (hændelsen wattlas_skygge → `ville`). Styringens
    scripts læser `ville`, så samme ønske ikke meldes igen. Slås skyggen fra, tømmes listen. Som trigger-skabelonen i wattlas_skygge.yaml
    (udløst af hændelsen, af kontakten og ved start – d er None uden hændelse); teksten uden skabelonens dobbelte mellemrum."""
    til, gl = L.st(SKYGGE_K) == "on", L.forrige or {}
    ny = [(d["entitet"], d["vaerdi"])] if d is not None else []
    ville = dict(list((gl.get("ville") or {}).items()) + ny) if til else {}
    n, a = ville.get("switch.wattlas_netladning"), ville.get("number.wattlas_netladestroem")
    t = ("Slået fra" if not til else f"Ville lade fra nettet{f' med ca. {int(a)} A' if isinstance(a, (int, float)) else ''}" if n == "on"
         else "Ville ikke lade fra nettet" if n == "off" else "Venter på første beslutning")
    return t + (" · ville stoppe solsalget" if ville.get("switch.wattlas_solsalg") == "off" else ""), {
        "ville": ville, "tid": L.nu().isoformat() if d is not None else gl.get("tid")}, True


_W = {"enhed": "W", "device_class": "power", "state_class": "measurement"}
_BIN = {"domaene": "binary_sensor", "enhed": None}
SENSORER = (
    Beskrivelse("wattlas_lader", "Wattlas lader", "mdi:ev-station", lader, (), enhed=None, haendelse="wattlas_lader"),
    Beskrivelse("wattlas_skygge", "Wattlas skygge", "mdi:ghost-outline", skygge, (SKYGGE_K,), enhed=None, haendelse="wattlas_skygge"),
    Beskrivelse("wattlas_elbil_effekt", "Wattlas elbil effekt", "mdi:car-electric", elbil_effekt, lambda L: (ELBIL, LOAD, L.st(ELBIL)), **_W),
    Beskrivelse("wattlas_elbil_hold", "Wattlas elbil hold", "mdi:battery-lock", elbil_hold, (HOLD, EFFEKT), **_BIN, til_s=15, fra_s=300),
    Beskrivelse("wattlas_forbrugere_effekt", "Wattlas forbrugere effekt", "mdi:power-plug", forbrugere_effekt, _forbrugere_kilder, **_W),
    Beskrivelse("wattlas_tilsidesaettelse_aktiv", "Wattlas tilsidesættelse aktiv", "mdi:hand-back-right", tilsidesaettelse, (TS, TS_TIL, TS_SOC),
                **_BIN, minut=True),
    Beskrivelse("wattlas_solsalg_stoppet", "Wattlas solsalg stoppet", "mdi:solar-power-variant-outline", solsalg_stoppet, (SALG_TIL,),
                **_BIN, minut=True),
    Beskrivelse("emhass_batteri_fuldt", "EMHASS batteri fuldt", "mdi:battery", batteri_fuldt, (SOC,), **_BIN),
)
