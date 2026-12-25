"""Styringens inddata som egne sensorer (før: skabeloner i wattlas_elbil.yaml, wattlas_forbruger.yaml, wattlas_styring.yaml og
emhass_fuldladning.yaml, omskrivningen fase 3): elbilens og de fleksible forbrugeres effekt (husprognosen trækker dem fra), "kun fra
elnettet", en aktiv tilsidesættelse, stoppet solsalg og fuldt batteri. Rene beregninger som 0.9.0's skabeloner – tests/test_inddata.py.
Tilsidesættelsen og solsalgs-stoppet læser Wattlas' driftsflag, som stadig er YAML-hjælpere (de følger, når logikken, der skriver dem, flyttes)."""
from __future__ import annotations

from .kilder import as_timestamp, rund
from .strompris import som_skabelon, Beskrivelse, Laeser, Resultat, er_tal, tal

ELBIL, LOAD, HOLD = "text.wattlas_elbil_entitet", "sensor.emhass_m_load_w_totalpower", "switch.wattlas_elbil_hold"
EFFEKT = "sensor.wattlas_elbil_effekt"
TS, TS_TIL, TS_SOC = "select.wattlas_tilsidesaettelse", "datetime.wattlas_tilsidesaet_til", "number.wattlas_tilsidesaet_soc"
SALG_TIL, SOC = "datetime.wattlas_solsalg_stop_til", "sensor.emhass_m_battery_soc"
# En tilsidesættelse udløber altid, højst 24 timer efter at den er sat (tjenesten wattlas.tilsidesaet; SIKKERHED.md). Her håndhæves det også,
# når udløbet er sat direkte på entiteten (audit 6/12): ligger det længere ude, gælder tilsidesættelsen ikke (og drift.udloeb stopper den).
# 25 timer, fordi tjenestens 24 timer er 25 rigtige timer natten til vintertid.
TS_MAKS_S = 25 * 3600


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


def ts_gaelder(til, nu: float) -> bool:
    """Udløbet ligger i fremtiden – og højst TS_MAKS_S ude."""
    return 0 < as_timestamp(til, 0) - nu <= TS_MAKS_S


def tilsidesaettelse(L: Laeser) -> Resultat:
    return (L.st(TS) != "ingen" and ts_gaelder(L.st(TS_TIL), L.nu().timestamp())), \
        {"tilstand": L.st(TS), "til": L.st(TS_TIL), "lad_til": heltal(L.st(TS_SOC), 80)}, True


def solsalg_stoppet(L: Laeser) -> Resultat:
    return as_timestamp(L.st(SALG_TIL), 0) > L.nu().timestamp(), {}, True


def batteri_fuldt(L: Laeser) -> Resultat:
    return tal(L.st(SOC), 0) >= 98.5, {}, er_tal(L.st(SOC))


SKYGGE_K = "switch.wattlas_skygge"
_LADER_FELTER = ("benzin", "bil_km", "bil_soc", "bil_w_pr_a", "effekt_w", "fast_a", "fejl", "graense_a", "hold_kan", "klar", "maks_kr", "min_a", "noed", "ordre_a", "p_maks_w", "plads_a",
                 "rest_kwh", "skygge", "tilsluttet", "w_pr_a", "i_gang", "ny_venter", "plan", "skoen_faerdig", "faser_maalt", "plan_kwh", "gammel_maaling",  # (18/12: de syv sidste = hvorfor)
                 "frist", "stik_kendt", "tavs", "ocpp",  # (21/12: laderen svarer ikke – til kortet)
                 "faseskift_kan", "fase_en", "fase_brugers",  # (22/12: faseskift – fase_brugers huskes over en genstart)
                 "bil_fuld", "inde")  # (1.1.16: bilen holdt selv op nær målet; laderen bevist i husets måling – Growatts skøn)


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


SIDST_FULD, FULDT, VENT_FULD = "date.emhass_sidst_fuld", "binary_sensor.emhass_batteri_fuldt", 3600


async def sidst_fuld(hass, udloeser: str) -> None:
    """Automationen emhass_sidst_fuld_registrer (fase 5): datoen gemmes, når batteriet har stået fuldt i 1 time – og ved start, hvis der ingen
    gyldig dato er (første start = installationsdagen). Reguleringen læser den til fuldladningen (cellebalancering)."""
    from homeassistant.util import dt as dt_util

    from .kilder import as_datetime
    from . import indstilling
    s = hass.states.get(indstilling.eid(hass, SIDST_FULD))
    st = s.state if s else "unknown"
    if not (udloeser == "fuldt" or as_datetime(st) is None or st < "2000"):
        return
    await indstilling.saet(hass, SIDST_FULD, dt_util.now().date())
    await hass.services.async_call("system_log", "write", {"logger": "emhass.fuldt", "level": "info", "message": f"Batteri registreret som fuldt: {udloeser}"},
                                   blocking=True)


def opret_sidst_fuld(hass):
    """Som automationens udløsere: "fuldt" efter 1 time i træk på "on", og "start"; ét løb ad gangen (mode: single). Giver en afmelding tilbage."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_call_later, async_track_state_change_event

    from .udloesere import efter_start
    venter, koerer = [None], [False]

    async def koer(udloeser: str) -> None:
        if koerer[0]:
            return
        koerer[0] = True
        try:
            await sidst_fuld(hass, udloeser)
        finally:
            koerer[0] = False

    @callback
    def skift(e) -> None:
        g, n = (e.data["old_state"].state if e.data["old_state"] else None), (e.data["new_state"].state if e.data["new_state"] else None)
        if g == n:
            return
        if venter[0] is not None:  # (ikke "on" mere: timen gælder ikke)
            venter[0]()
            venter[0] = None
        if n == "on":
            @callback
            def fuldt(_t) -> None:
                venter[0] = None
                hass.async_create_task(koer("fuldt"))
            venter[0] = async_call_later(hass, VENT_FULD, fuldt)

    def tilmeld() -> list:
        hass.async_create_task(koer("start"))

        @callback
        def stop() -> None:
            if venter[0] is not None:
                venter[0]()
        return [async_track_state_change_event(hass, FULDT, skift), stop]
    return efter_start(hass, ("emhass_sidst_fuld_registrer",), tilmeld)
