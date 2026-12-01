"""De fleksible forbrugeres styring i Python (omskrivningen fase 5 – før: automationerne wattlas_forbrugerN_styring i
wattlas_forbruger*.yaml). Hvert 30. sekund pr. forbruger, i samme rækkefølge som automationen: tænd efter planen, når der er plads på
hver fase og under importloftet (også med de andre tændte forbrugere, målingerne endnu ikke viser), sluk ved for lidt plads, datafejl
eller ingen plan, hold plads til netladningen, og tæl de kørte timer. Fasevagten er et værn oven på apparatets egen sikring.
Er integrationen død, slukker stubbens nødstop (__init__.py, noedstop_plan.py) forbrugerne. Som automationen – tests/test_forbrugere_py.py."""
from __future__ import annotations

import asyncio
import logging
import re

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change

from .kilder import rund
from .noedstop_plan import noedstop_aktiv
from .strompris import Laeser, tal
from .udloesere import efter_start

_GYLDIG = re.compile(r"^(switch|light|input_boolean)[.][a-z0-9_]+$")
_LAAS: dict[int, asyncio.Lock] = {}
_LOGGER = logging.getLogger(__name__)
TIK_S = 25  # højst så længe pr. tik (det næste kommer efter 30 s)


def _plan_eid(j: int) -> str:
    return "sensor.p_deferrable0" if j == 1 else f"sensor.wattlas_forbruger{j}_plan"


def _alder(L: Laeser, e: str, felt: str = "last_changed") -> float | None:
    s = L.hass.states.get(e)
    return (L.nu() - getattr(s, felt)).total_seconds() if s is not None else None


async def trin(hass: HomeAssistant, nr: int) -> None:
    """Ét tik for forbruger nr (automationen wattlas_forbrugerN_styring)."""
    if noedstop_aktiv(hass):  # (en halvt opsat kerne: nødstoppet har slukket forbrugerne – de tændes ikke igen)
        return
    L = Laeser(hass)
    f = f"wattlas_forbruger{nr}"
    res_e, koert_e = f"input_number.{f}_reserve", f"input_number.{f}_koert"
    if not (L.st(f"switch.{f}_aktiv") == "on" or tal(L.st(res_e), 0) > 0):
        return
    ent = L.st(f"text.{f}_entitet")
    if not _GYLDIG.match(ent):
        return
    aktiv, koerer = L.st(f"switch.{f}_aktiv") == "on", L.st(ent) == "on"
    # andre tændte forbrugere, målingerne endnu ikke viser (tændt inden for 2 min, eller tændt uden at trække strøm): deres effekt lægges oveni
    w = fdel = 0
    synlig = tal(L.st("sensor.wattlas_forbrugere_effekt"), 0)
    for j in (x for x in (1, 2, 3) if x != nr):
        e, p = L.st(f"text.wattlas_forbruger{j}_entitet"), tal(L.st(f"number.wattlas_forbruger{j}_effekt"), 0)
        if L.st(e) == "on" and _alder(L, e) >= 120 and synlig >= p:
            synlig -= p
        elif L.st(e) == "on":
            w += p
            fdel += p / (3 if tal(L.st(f"number.wattlas_forbruger{j}_faser"), 1) >= 3 else 1)
    # en forbruger med højere prioritet venter på plads – eller dens plan er lige kommet, og den har ikke haft sit tik
    hoejere_venter = False
    for j in range(1, nr):
        r, pl = hass.states.get(f"input_number.wattlas_forbruger{j}_reserve"), hass.states.get(_plan_eid(j))
        if r is not None and tal(r.state, 0) > 0 and _alder(L, r.entity_id) < 300:
            hoejere_venter = True
        if (L.st(f"switch.wattlas_forbruger{j}_aktiv") == "on" and L.st(L.st(f"text.wattlas_forbruger{j}_entitet")) == "off"
                and pl is not None and tal(pl.state, 0) > 50 and _alder(L, pl.entity_id) < 40):
            hoejere_venter = True
    # over reguleringsgrænsen slukkes laveste prioritet først: denne venter, mens en lavere kører eller lige er slukket
    lavere_koerer = False
    for j in range(nr + 1, 4):
        e = L.st(f"text.wattlas_forbruger{j}_entitet")
        if L.st(f"switch.wattlas_forbruger{j}_aktiv") == "on" and (L.st(e) == "on" or L.st(e) == "off" and _alder(L, e) < 120):
            lavere_koerer = True
    tilbage = tal(L.st(f"number.{f}_timer"), 0) - tal(L.st(koert_e), 0)
    plan = hass.states.get(_plan_eid(nr))
    oensket = (aktiv and L.st("switch.emhass_styring_aktiv") == "on" and L.st("input_boolean.emhass_har_overtaget") == "on"
               and L.st("binary_sensor.emhass_ui_planfejl") != "on" and plan is not None and _alder(L, plan.entity_id, "last_reported") < 720
               and tal(plan.state, 0) > 50 and tilbage > 0)
    P = tal(L.st(f"number.{f}_effekt"), 0)
    p_fase = P / (3 if tal(L.st(f"number.{f}_faser"), 1) >= 3 else 1)  # kun Faser = 3 deles: en enfaset last belaster én fase

    def plads(lader: float = 0) -> bool:
        """Plads på den værste fase (forbrugerens faser kendes ikke) og under importloftet."""
        ok = tal(L.st("sensor.emhass_m_grid_out_total_power"), 99999) - lader + P + w <= tal(L.st("number.wattlas_import_graense_w"), 0)
        for i in (1, 2, 3):
            if not (tal(L.st(f"sensor.emhass_m_external_ct_w_l{i}"), 99999) - lader / 3 + p_fase + fdel
                    <= tal(L.st("number.wattlas_fase_graense_a"), 0) * tal(L.st(f"sensor.emhass_m_grid_current_v_l{i}"), 0)):
                ok = False  # (vendt: et tal, der ikke kan sammenlignes – nan – giver ingen plads; test_fuzz_forbruger)
        return ok
    plads_nu = L.st("binary_sensor.emhass_ui_data_frisk") == "on" and plads()
    hvilet = hass.states.get(ent) is not None and _alder(L, ent) >= 600  # 10 min pause efter hver slukning
    if oensket and not koerer and plads_nu and hvilet and not hoejere_venter:
        await hass.services.async_call("homeassistant", "turn_on", {"entity_id": ent}, blocking=True)
    over = hass.states.get(f"binary_sensor.{f}_over_regulering")
    if aktiv and koerer and (not oensket or L.st("binary_sensor.emhass_ui_datafejl") == "on" or L.st(f"binary_sensor.{f}_overbelaster") == "on"
                             or L.st(f"binary_sensor.{f}_over_regulering") == "on" and not (lavere_koerer and _alder(L, over.entity_id) < 600)):
        await hass.services.async_call("homeassistant", "turn_off", {"entity_id": ent}, blocking=True)
        if "on" in (L.st(f"binary_sensor.{f}_overbelaster"), L.st(f"binary_sensor.{f}_over_regulering")):
            await hass.services.async_call("logbook", "log", {"name": "Wattlas", "entity_id": f"switch.{f}_aktiv", "message": (
                f"fleksibel forbruger{'' if nr == 1 else f' {nr}'} slukket – der var for lidt plads på faserne eller under importloftet")}, blocking=True)
    # mangler der plads, viger netladningen – men kun, hvis det er nok (reguleringen læser reserven, højst i 5 min.)
    overskud = max(0, tal(L.st("sensor.emhass_solproduktion_samlet"), 0) - tal(L.st("sensor.emhass_m_load_w_totalpower"), 0))
    lader = max(0, -tal(L.st("sensor.emhass_m_battery_output_w_power"), 0) / 0.95 - overskud) if L.st("switch.wattlas_netladning") == "on" else 0
    reserve = rund(3 * p_fase, 0) if oensket and not koerer and hvilet and plads(lader) and not hoejere_venter else 0
    if tal(L.st(res_e), 0) != float(reserve):
        await hass.services.async_call("input_number", "set_value", {"entity_id": res_e, "value": reserve}, blocking=True)
    if aktiv and L.st(ent) == "on":
        await hass.services.async_call("input_number", "set_value", {"entity_id": koert_e, "value": rund(min(24, tal(L.st(koert_e), 0) + 1 / 120), 4)},
                                       blocking=True)


_SEKUNDER = {1: (0, 30), 2: (10, 40), 3: (20, 50)}  # forskudt som automationerne: højst én start pr. tik, så målingerne når at vise den forrige


def opret(hass: HomeAssistant):
    """Hver forbruger hvert 30. sekund, forskudt (som automationerne), hver for sig (mode: single) – fra HA er startet. Giver en afmelding tilbage."""
    def tilmeld() -> list:
        afmeld = []
        for nr, sek in _SEKUNDER.items():
            @callback
            def tik(_nu, nr: int = nr) -> None:
                laas = _LAAS.setdefault(nr, asyncio.Lock())
                if not laas.locked():
                    hass.async_create_task(_koer(hass, nr, laas))
            afmeld.append(async_track_time_change(hass, tik, second=list(sek)))
        return afmeld
    return efter_start(hass, (f"wattlas_forbruger{n}_styring" for n in _SEKUNDER), tilmeld)


async def _koer(hass: HomeAssistant, nr: int, laas: asyncio.Lock) -> None:
    async with laas:
        try:  # (en enhed, der aldrig svarer, må ikke låse forbrugeren for altid – næste tik prøver igen)
            async with asyncio.timeout(TIK_S):
                await trin(hass, nr)
        except TimeoutError:
            _LOGGER.warning("Wattlas: forbruger %s svarede ikke inden for %s s – prøver igen ved næste tik", nr, TIK_S)


# --- ny periode (fase 5 – før: automationerne wattlas_forbrugerN_nulstil; tests/test_forbrugere_periode.py) ---
def _seneste_faerdig(faerdig: str):
    """Det seneste færdig-tidspunkt, der er passeret (som skabelonens today_at, i går hvis det ikke er nået i dag); None uden gyldigt tidspunkt."""
    from datetime import datetime, timedelta

    from homeassistant.util import dt as dt_util
    t = dt_util.parse_time(faerdig) if isinstance(faerdig, str) and faerdig else None
    if t is None:
        return None
    dag = dt_util.start_of_local_day()
    f = datetime.combine(dag, t, dag.tzinfo)
    return f if f <= dt_util.now() else f - timedelta(days=1)


def _ny_periode(faerdig: str, sidst) -> bool:
    """Automationens betingelse: er det seneste færdig-tidspunkt passeret siden sidste nulstilling?"""
    f = _seneste_faerdig(faerdig)
    return f is not None and (sidst is None or sidst < f)


async def nulstil(hass: HomeAssistant, nr: int, sidst: dict) -> bool:
    """Ny periode for forbruger nr: de kørte timer sættes til 0 én gang pr. periode. `sidst` = tidspunktet for den sidste nulstilling pr. forbruger."""
    from homeassistant.util import dt as dt_util
    faerdig = Laeser(hass).st(f"time.wattlas_forbruger{nr}_faerdig")
    if sidst.get(str(nr)) is None:  # (første gang efter flytningen: automationens hukommelse er væk – regn med, at den nåede den seneste)
        if (f := _seneste_faerdig(faerdig)) is not None:  # (uden gyldigt tidspunkt huskes intet: ellers nulstilledes midt i perioden)
            sidst[str(nr)] = f
        return False
    if not _ny_periode(faerdig, sidst[str(nr)]):
        return False
    nu = dt_util.now()
    await hass.services.async_call("input_number", "set_value", {"entity_id": f"input_number.wattlas_forbruger{nr}_koert", "value": 0}, blocking=True)
    sidst[str(nr)] = nu
    return True


def opret_perioder(hass: HomeAssistant):
    """Hvert minut og ved start (automationen: når færdig-tidspunktet nås, ved start og hvert 5. min). Hukommelsen gemmes i HA's lager."""
    from homeassistant.helpers.storage import Store
    from homeassistant.util import dt as dt_util
    lager: Store = Store(hass, 1, "wattlas.forbrugere_periode")
    sidst: dict = {}
    laas, indlaest = asyncio.Lock(), [False]

    async def koer() -> None:
        async with laas:
            if not indlaest[0]:
                gemt = await lager.async_load() or {}
                sidst.update({k: dt_util.parse_datetime(v) if isinstance(v, str) else None for k, v in gemt.items()})
                indlaest[0] = True
            foer = dict(sidst)
            for nr in _SEKUNDER:
                await nulstil(hass, nr, sidst)
            if sidst != foer:
                await lager.async_save({k: v.isoformat() for k, v in sidst.items() if v is not None})

    @callback
    def tik(_nu=None) -> None:
        hass.async_create_task(koer())

    def tilmeld() -> list:
        tik()
        return [async_track_time_change(hass, tik, second=0)]
    return efter_start(hass, (f"wattlas_forbruger{n}_nulstil" for n in _SEKUNDER), tilmeld)
