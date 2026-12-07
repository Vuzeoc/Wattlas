"""Husprognosens historik som egne sensorer (før: SQL-sensorer i emhass_husprognose.yaml, omskrivningen fase 3): husets forbrug uden
elbilen og de fleksible forbrugere pr. halve time de sidste 10 døgn (5-minutters statistik), udetemperaturen time for time (10 døgn) og
husets forbrug time for time i 61 døgn (efter en lang ferie). Læses med recorderens statistik-API i stedet for SQL mod databasen; regnes
som SQL'en (SQLite: ROUND rundes væk fra nul) – tests/test_historik.py. Tilstand = antal rækker, `data` = [[tidspunkt, værdi], …]
(husprognosen i emhass_test_helios læser begge former). `data` gemmes ikke i databasen igen."""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from datetime import datetime, timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .strompris import Beskrivelse, tarif

LAST, ELBIL, FORBRUGERE, UDE = ("sensor.emhass_m_load_w_totalpower", "sensor.wattlas_elbil_effekt", "sensor.wattlas_forbrugere_effekt",
                                "sensor.wattlas_udetemperatur")


def _rund(x: float, n: int = 0) -> float:
    """Som SQLite's ROUND: halve rundes væk fra nul (Python runder til lige). Med decimaler rundes det præcise binære tal (6.85 er
    6.8499… og bliver 6.8) – uden decimaler som SQLite's (int)(x + 0.5)."""
    if n == 0:
        return math.copysign(math.floor(abs(x) + 0.5), x)
    return float(Decimal(x).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP))


def _start(r) -> float:
    s = r["start"]
    return s if isinstance(s, (int, float)) else s.timestamp()


def _netto(rows: dict) -> list[tuple[float, float]]:
    """(tidspunkt, husets forbrug uden elbil og forbrugere) – som SQL'ens MAX(last − elbil − forbrugere, MIN(last, 0)) med LEFT JOIN."""
    ev = {_start(r): r.get("mean") for r in rows.get(ELBIL, [])}
    fb = {_start(r): r.get("mean") for r in rows.get(FORBRUGERE, [])}
    return [(t, max(r["mean"] - (ev.get(t) or 0) - (fb.get(t) or 0), min(r["mean"], 0)))
            for r in rows.get(LAST, []) if r.get("mean") is not None for t in (_start(r),)]


def husforbrug(rows: dict) -> list:
    halve: dict[int, list[float]] = {}
    for t, m in _netto(rows):
        halve.setdefault(int(t / 1800) * 1800, []).append(m)
    return [[s, _rund(sum(v) / len(v))] for s, v in sorted(halve.items())]


NET, BATT = "sensor.emhass_m_grid_out_total_power", "sensor.emhass_m_battery_output_w_power"


def salg(rows: dict) -> list[int]:
    """1.1.0 (K7 5/12): halvtimerne, hvor batteriet solgte til nettet (en 5-minutters middelværdi med både afladning og eksport over 300 W –
    det sker ikke i selvforbrug). Husets måling viste ca. 50 W under salget, så husprognosen springer dem over (bestilling.hus)."""
    net = {_start(r): r.get("mean") for r in rows.get(NET, [])}
    return sorted({int(t / 1800) * 1800 for r in rows.get(BATT, []) if r.get("mean") is not None
                   and (n := net.get(t := _start(r))) is not None and min(r["mean"], -n) > 300})


def salg_serier(hass, noegle: str) -> tuple:
    """B3 5/12: net og batteri hentes kun til husprognosen og kun på en kanal med arbejdstilstand (den eneste, der kan sælge fra batteriet) –
    de andre læser ikke de to ekstra serier, og et sky/sol-skift med fuldt batteri tæller ikke som salg dér."""
    from .batterisalg import entitet
    return (NET, BATT) if noegle == "emhass_husforbrug_historik" and entitet(hass) is not None else ()


def husforbrug_lang(rows: dict) -> list:
    return [[int(t), _rund(m)] for t, m in _netto(rows)]


def udetemperatur(rows: dict) -> list:
    return [[int(_start(r)), _rund(r["mean"], 1)] for r in rows.get(UDE, []) if r.get("mean") is not None]


class HistorikSensor(SensorEntity):
    """Hentes ved start og hvert 5. minut kl. xx:x0:05 – lige før genberegningen (xx:x0:10, drift.py) og recorderens 5-minutters statistik
    (xx:x0:10), så planen ser de samme rækker som før hvert 30. s (SQL-sensoren). Uden recorder (fx i tests) røres intet."""
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"data", "salg"})

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id, self._attr_name, self._attr_icon = b.noegle, b.navn, b.ikon
        self.entity_id = f"sensor.{b.noegle}"
        self._attr_extra_state_attributes = {}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_at_started(self.hass, self._hent))  # straks efter start
        self.async_on_remove(async_track_time_change(self.hass, self._hent, minute=list(range(0, 60, 5)), second=5))

    @callback
    def _hent(self, _x) -> None:
        # (review 7/12: uden recorder skrev opdateringen sin egen tomme tilstand oven i den gamle hvert 5. minut – i testene en plantet
        # historik, så test_ferie_storm fejlede, når den krydsede xx:x0:05/xx:x5:05)
        if "recorder" in self.hass.config.components:
            self.async_schedule_update_ha_state(True)

    async def async_update(self) -> None:
        # (VM 7/12: en hentning kl. xx:x0:05 midt i en nedlukning fejlede – recorderens udfører var lukket. Under nedlukning: intet)
        if "recorder" not in self.hass.config.components or self.hass.is_stopping:
            return
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period
        dage, periode, ider = _HENT[self._b.noegle]
        ekstra = salg_serier(self.hass, self._b.noegle)
        rows = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, dt_util.utcnow() - timedelta(days=dage), None, {*ider, *ekstra}, periode, None, {"mean"})
        data = self._b.beregn(rows)
        efter_hentning(self.hass, self._b.noegle, self._attr_native_value, data)
        self._attr_native_value, self._attr_extra_state_attributes = len(data), {"data": data, **({"salg": salg(rows)} if ekstra else {})}


GENBEREGNET = "wattlas_historik_genberegnet"  # hass.data: den ekstra plan er sat i gang (højst én pr. start)


def efter_hentning(hass, noegle: str, foer, data: list) -> bool:
    """1.1.3 (g): den første plan efter en genstart kan komme, før husforbrugets historik er hentet – så regnes huset fladt (det nuværende
    forbrug). Skifter historikken fra tom (eller ikke hentet) til data, regnes planen igen – højst én ekstra gang pr. start. Sand = sat i gang."""
    if noegle != "emhass_husforbrug_historik" or foer or not data or hass.data.get(GENBEREGNET):
        return False
    hass.data[GENBEREGNET] = True
    from . import kontrol  # (_job: en fejl logges – ikke "Task exception was never retrieved")
    hass.async_create_task(kontrol._job(_ny_plan(hass), "den ekstra plan efter historikken"), "wattlas_historik_plan")
    return True


async def _ny_plan(hass) -> None:
    """Efter starten og en plan, der kører: genberegningen (kun når opstarten er klar – ellers regnes den første plan med historikken)."""
    from . import drift, indstilling, kontrol
    from .noedstop_plan import noedstop_aktiv
    for navn in ("emhass_start", "emhass_test_helios"):
        await kontrol.vent_faerdig(hass, navn, 120)
    # (review 1.1.3: samme vagt som driftens udløsere – HA lukker, en halvt opsat kerne (nødstoppet) eller fjernet: ingen plan og ingen regulering)
    if not (hass.is_stopping or noedstop_aktiv(hass) or hass.data.get(indstilling.FJERNET)):
        await drift.genberegn(hass)


_HENT = {"emhass_husforbrug_historik": (10, "5minute", (LAST, ELBIL, FORBRUGERE)), "emhass_udetemperatur_historik": (10, "hour", (UDE,)),
         "wattlas_husforbrug_lang": (61, "hour", (LAST, ELBIL, FORBRUGERE))}
_H = {"enhed": None, "klasse": "historik"}
SENSORER = (
    Beskrivelse("emhass_husforbrug_historik", "EMHASS husforbrug historik", None, husforbrug, (), **_H),
    Beskrivelse("emhass_udetemperatur_historik", "EMHASS udetemperatur historik", None, udetemperatur, (), **_H),
    Beskrivelse("wattlas_husforbrug_lang", "Wattlas husforbrug lang", None, husforbrug_lang, (), **_H),
)


# --- kortets daglige historik (tjenesten wattlas.historik – før sql.query med SQL i kortet; tests/test_historik_dage.py) ---
# produktion fra livstidstælleren: Deyes dagstal er PV + GEN, og de to nulstilles ikke samtidig ved midnat – summen faldt, og statistikken talte
# GEN-delen to gange (målt på live 4/12: +0,4–0,9 kWh hver nat). Alle kanaler har wattlas_total_produktion
PRODUKTION, KOEBT, SOLGT, LADET, AFLADET = ("sensor.wattlas_total_produktion", "sensor.wattlas_total_koebt", "sensor.wattlas_total_solgt",
                                            "sensor.wattlas_i_dag_ladet", "sensor.wattlas_i_dag_afladet")
PRISER = ("sensor.energi_data_service", "sensor.wattlas_spotpris")
DAGE_IDER = (PRODUKTION, KOEBT, SOLGT, LADET, AFLADET, *PRISER)
_FELT = {PRODUKTION: "pv", KOEBT: "b", SOLGT: "s", LADET: "ch", AFLADET: "dis"}


def _fra(start: str) -> datetime:
    """Vinduets start som SQL'ens strftime('%s', start, '-1 day'): døgnet før startdatoen, kl. 0 UTC."""
    return datetime.fromisoformat(start).replace(tzinfo=dt_util.UTC) - timedelta(days=1)


def dage(rows: dict, start: str) -> list[dict]:
    """Som kortets SQL: pr. time hver tællers stigning siden dens forrige time i vinduet (negativ eller ukendt = 0), lagt sammen pr. lokal
    dag fra `start`; købet også delt i lav (kl. 0–6), spids (17–21) og høj (resten). En time med kun en pris giver en dag med nuller."""
    fra = _fra(start).timestamp()
    timer: dict[float, dict[str, float]] = {}
    for e in DAGE_IDER:
        sidst = None  # (den forrige times sum i vinduet – ingen for den første)
        for r in sorted((r for r in rows.get(e, []) if _start(r) >= fra), key=_start):
            t, s = _start(r), r.get("sum")
            h = timer.setdefault(t, {})
            if e in _FELT and s is not None and sidst is not None:
                # shortcut (B5 5/12): over 1000 kWh på én time er et tællerspring (kanalskift, ny inverter) – intet hus når det, heller ikke når
                # HA henter flere døgns produktion ind på én gang efter et udfald. Hæv loftet, hvis Wattlas en dag styrer meget større anlæg
                h[_FELT[e]] = max(0, s - sidst) if s - sidst <= 1000 else 0
            sidst = s
    ud: dict[str, dict[str, list[float]]] = {}
    for t in sorted(timer):
        lokal = dt_util.as_local(dt_util.utc_from_timestamp(t))
        if (d := lokal.date().isoformat()) < start:
            continue
        h, dag = timer[t], ud.setdefault(d, {k: [] for k in ("pv", "b", "s", "ch", "dis", "bl", "bs", "bh")})
        for k in ("pv", "b", "s", "ch", "dis"):
            dag[k].append(h.get(k, 0))
        dag[{"lav": "bl", "spids": "bs", "hoej": "bh"}[tarif(lokal.hour)]].append(h.get("b", 0))
    return [{"d": d, **{k: _rund(sum(v), 1) for k, v in x.items()}} for d, x in sorted(ud.items())]  # (sum() lægger sammen som SQLite's SUM)


async def hent_dage(hass, start: str) -> list[dict]:
    """Recorderens timestatistik for Wattlas' tællere og priserne fra døgnet før `start` (som SQL'en, men i alle databaser)."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period
    rows = await get_instance(hass).async_add_executor_job(statistics_during_period, hass, _fra(start), None, set(DAGE_IDER), "hour", None, {"sum"})
    return dage(rows, start)
