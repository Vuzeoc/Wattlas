"""Kanalernes kWh-tællere, som HA's egne hjælpere lavede i kanalens YAML (omskrivningen fase 7): en dagstæller (som `utility_meter`, cycle:
daily) og en energitæller (som `integration`: venstre Riemann-sum af en effekt i W → kWh, 2 decimaler, højst 1 min mellem trin).

Samme unique_id og entity_id som før (kerne._fra_skabeloner flytter registreringen), og de gemte data læses og skrives i HA's eget format –
derfor fortsætter tælleren fra sit gemte tal ved opdateringen (langtidsstatistikken uden hop), og en nedgradering kan læse dem igen.
Tvilling mod HA's egne tællere: tests/test_taellere.py (samme kilder, samme ur, også genstart og opdatering midt i en periode).
Bevidst forskel: nan/uendelig er ugyldige. Mangler HA i flere døgn, nulstiller dagstælleren som HA én gang pr. overset midnat – det sidste døgns tal står i last_period."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, DecimalException, InvalidOperation
from typing import Any

from homeassistant.components.sensor import (DEVICE_CLASS_STATE_CLASSES, DEVICE_CLASS_UNITS, RestoreSensor, SensorDeviceClass,
                                             SensorExtraStoredData, SensorStateClass)
from homeassistant.core import CALLBACK_TYPE, Event, State, callback
from homeassistant.helpers.event import (async_call_later, async_track_point_in_time, async_track_state_change_event,
                                         async_track_state_report_event)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

UKENDT = ("unknown", "unavailable")
MAKS_TRIN = timedelta(minutes=1)  # (integration: max_sub_interval)


def _dec(s: State | str | None) -> Decimal | None:
    """Tilstanden (eller teksten) som Decimal, ellers None. Bevidst forskel fra HA's tællere: nan/uendelig er ugyldige (HA lagde uendelig til og
    fejlede på nan)."""
    t = s.state if isinstance(s, State) else s
    try:
        d = None if t is None or t in UKENDT else Decimal(t)
    except DecimalException:
        return None
    return d if d is not None and d.is_finite() else None


def _endelig(x: Any) -> Decimal | None:
    """Et gemt tal, hvis det er endeligt (HA's egen tæller kunne gemme NaN/uendelig – så ville tælleren stå fast)."""
    return x if x is None else _dec(str(x))


def _naeste_midnat(t: datetime) -> datetime:
    """Første lokale midnat efter t (som cron "0 0 * * *")."""
    return dt_util.start_of_local_day(dt_util.as_local(t).date() + timedelta(days=1))


@dataclass
class _DagData(SensorExtraStoredData):
    """Samme felter som utility_meter gemmer (så den gamle tæller kan læses – og læse tilbage)."""
    last_period: Decimal
    last_reset: datetime | None
    last_valid_state: Decimal | None
    status: str
    input_device_class: SensorDeviceClass | None

    def as_dict(self) -> dict[str, Any]:
        d = super().as_dict()
        d |= {"last_period": str(self.last_period), "last_valid_state": None if self.last_valid_state is None else str(self.last_valid_state),
              "status": self.status, "input_device_class": str(self.input_device_class)}
        if isinstance(self.last_reset, datetime):
            d["last_reset"] = self.last_reset.isoformat()
        return d


class DagsTaeller(RestoreSensor):
    """Kildens stigning siden lokal midnat. Et fald (kilden nulstillet) tælles ikke; kilden utilgængelig → tælleren utilgængelig."""
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"next_reset"})

    def __init__(self, uid: str, navn: str, kilde: str) -> None:
        self._attr_unique_id, self._attr_name, self.entity_id, self._kilde = uid, navn, f"sensor.{uid}", kilde
        self._attr_native_value: Decimal | int | None = None
        self._attr_native_unit_of_measurement = None
        self._sidste_periode, self._nulstillet, self._sidste_gyldige = Decimal(0), dt_util.utcnow(), None
        self._kilde_dc, self._naeste, self._samler = None, None, None

    @property
    def device_class(self) -> SensorDeviceClass | None:
        if self._kilde_dc is not None:
            return self._kilde_dc
        return SensorDeviceClass.ENERGY if self.native_unit_of_measurement in DEVICE_CLASS_UNITS[SensorDeviceClass.ENERGY] else None

    @property
    def state_class(self) -> SensorStateClass:
        if self._kilde_dc is not None and SensorStateClass.TOTAL_INCREASING not in DEVICE_CLASS_STATE_CLASSES.get(
                self._kilde_dc, {SensorStateClass.TOTAL_INCREASING}):
            return SensorStateClass.TOTAL
        return SensorStateClass.TOTAL_INCREASING

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        a = {"status": "collecting" if self._samler else "paused", "last_period": str(self._sidste_periode),
             "last_valid_state": str(self._sidste_gyldige)}
        if self._nulstillet:
            a["last_reset"] = self._nulstillet.isoformat()
        if self._naeste is not None:
            a["next_reset"] = self._naeste.isoformat()
        return a

    @property
    def extra_restore_state_data(self) -> _DagData:
        return _DagData(self.native_value, self.native_unit_of_measurement, self._sidste_periode, self._nulstillet, self._sidste_gyldige,
                        "collecting" if self._samler else "paused", self._kilde_dc)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (x := await self.async_get_last_extra_data()) is not None and (g := _laes_dag(x.as_dict())) is not None:
            (self._attr_native_value, self._attr_native_unit_of_measurement, self._sidste_periode, self._nulstillet, self._sidste_gyldige,
             _status, self._kilde_dc) = g
            if self._attr_native_value is not None and _endelig(self._attr_native_value) is None:  # NaN/uendelig gemt: den sidst viste værdi
                self._attr_native_value = _dec(await self.async_get_last_state())
            self._sidste_gyldige = _endelig(self._sidste_gyldige)
        # første nulstilling: midnat efter den sidste (er den gået, nulstilles straks – og igen for hver overset midnat)
        self._naeste = _naeste_midnat(self._nulstillet or dt_util.utcnow())
        self._planlaeg()
        self.async_on_remove(async_at_started(self.hass, self._begynd))

    @callback
    def _planlaeg(self) -> None:
        # én afmelding, der erstattes hver midnat (før lagde hver midnat en ny på listen – 365 om året; audit 4/12 A, udeladt)
        if getattr(self, "_af_midnat", None) is None:
            self.async_on_remove(lambda: self._af_midnat())
        else:
            self._af_midnat()
        self._af_midnat = async_track_point_in_time(self.hass, self._ved_midnat, self._naeste)
        if self.hass is not None and self.platform is not None:
            self.async_write_ha_state()

    @callback
    def _ved_midnat(self, _nu: datetime) -> None:
        self._nulstillet = dt_util.utcnow()
        self._sidste_periode = Decimal(self.native_value) if self.native_value else Decimal(0)
        self._attr_native_value = 0
        self.async_write_ha_state()
        self._naeste = _naeste_midnat(self._naeste)
        self._planlaeg()

    @callback
    def _begynd(self, _hass) -> None:
        self._samler = True
        self.async_on_remove(async_track_state_change_event(self.hass, [self._kilde], self._aflaes))

    @callback
    def _aflaes(self, ev: Event) -> None:
        if (k := self.hass.states.get(self._kilde)) is None or k.state == "unavailable":
            self._attr_available = False
            self.async_write_ha_state()
            return
        self._attr_available = True
        gl, ny = ev.data["old_state"], ev.data["new_state"]
        if ny is None or (ny_v := _dec(ny)) is None:
            return
        if self.native_value is None:  # første gyldige måling: tælleren begynder på 0 med kildens enhed
            self._kilde_dc = ny.attributes.get("device_class")
            self._attr_native_unit_of_measurement = ny.attributes.get("unit_of_measurement")
            self._attr_native_value = 0
            self.async_write_ha_state()
        if (gl_v := _dec(gl)) is not None and (trin := ny_v - gl_v) >= 0:  # (et fald = kilden er nulstillet: tælles ikke)
            self._attr_native_value += trin
        self._kilde_dc = ny.attributes.get("device_class")
        self._attr_native_unit_of_measurement = ny.attributes.get("unit_of_measurement")
        self._sidste_gyldige = ny_v
        self.async_write_ha_state()


def _laes_dag(d: dict) -> tuple | None:
    """utility_meter's gemte data (samme felter som _DagData)."""
    e = SensorExtraStoredData.from_dict(d)
    if e is None:
        return None
    try:
        dc = d.get("input_device_class")
        return (e.native_value, e.native_unit_of_measurement, Decimal(d["last_period"]), dt_util.parse_datetime(d["last_reset"]),
                Decimal(d["last_valid_state"]) if d.get("last_valid_state") else None, d["status"],
                SensorDeviceClass(dc) if dc in {c.value for c in SensorDeviceClass} else None)
    except (KeyError, InvalidOperation, TypeError):
        return None


@dataclass
class _EnergiData(SensorExtraStoredData):
    """Samme felter som integration gemmer."""
    source_entity: str | None
    last_valid_state: Decimal | None

    def as_dict(self) -> dict[str, Any]:
        return super().as_dict() | {"source_entity": self.source_entity,
                                    "last_valid_state": None if self.last_valid_state is None else str(self.last_valid_state)}


class EnergiTaeller(RestoreSensor):
    """Venstre Riemann-sum af en effekt (W) i kWh: hver måling tæller, indtil den næste kommer (eller højst 1 min, så tæller den igen).
    En utilgængelig kilde giver en utilgængelig tæller, og tiden før en ugyldig måling tælles ikke."""
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, uid: str, navn: str, kilde: str) -> None:
        self._attr_unique_id, self._attr_name, self.entity_id, self._kilde = uid, navn, f"sensor.{uid}", kilde
        self._sum: Decimal | None = None
        self._sidste_gyldige: Decimal | None = None
        self._enhed: str | None = None
        self._attr_device_class = None
        self._attr_icon = "mdi:chart-histogram"
        self._sidst_talt = dt_util.utcnow()
        self._efter_tid = False  # sidste trin kom fra uret (ikke fra en måling)
        self._ur: CALLBACK_TYPE = lambda: None

    @property
    def native_value(self) -> Decimal | None:
        return round(self._sum, 2) if isinstance(self._sum, Decimal) else self._sum

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._enhed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"source": self._kilde}

    @property
    def extra_restore_state_data(self) -> _EnergiData:
        return _EnergiData(self.native_value, self.native_unit_of_measurement, self._kilde, self._sidste_gyldige)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (x := await self.async_get_last_extra_data()) is not None and (g := _laes_energi(x.as_dict())) is not None:
            vaerdi, self._enhed, self._sidste_gyldige = g
            self._sum = Decimal(str(vaerdi)) if vaerdi else self._sidste_gyldige  # (som HA: fra det rundede tal)
            if _endelig(self._sum) is None:  # NaN/uendelig gemt: fra den sidst viste værdi (ikke 0 – en total, der falder, ses som negativ energi)
                self._sum = _dec(await self.async_get_last_state())
            self._sidste_gyldige = _endelig(self._sidste_gyldige)
        self._uret(self.hass.states.get(self._kilde))
        self.async_on_remove(lambda: self._ur())
        if (s := self.hass.states.get(self._kilde)) is not None and s.state != "unavailable":
            self._fra_kilde(s)
        self.async_on_remove(async_track_state_change_event(
            self.hass, self._kilde, callback(lambda ev: self._maaling(None, None, ev.data["old_state"], ev.data["new_state"]))))
        self.async_on_remove(async_track_state_report_event(
            self.hass, self._kilde, callback(lambda ev: self._maaling(ev.data["old_last_reported"], ev.data["last_reported"], None, ev.data["new_state"]))))

    def _fra_kilde(self, s: State) -> None:
        """Enhed og klasse fra kilden: W → kWh, effekt → energi."""
        u = s.attributes.get("unit_of_measurement")
        self._enhed = None if u is None else "k" + (u[:-2] if u.endswith("/h") else f"{u}h")
        dc = s.attributes.get("device_class")
        self._attr_device_class = SensorDeviceClass.ENERGY if (dc == SensorDeviceClass.POWER and self._enhed is not None and self._enhed in
                                                               DEVICE_CLASS_UNITS[SensorDeviceClass.ENERGY]) else None
        self._attr_icon = None if self._attr_device_class else "mdi:chart-histogram"

    def _laeg_til(self, w: Decimal, sek: Decimal) -> None:
        kwh = w * sek / Decimal(3600 * 1000)
        self._sum = self._sum + kwh if isinstance(self._sum, Decimal) else kwh
        self._sidste_gyldige = self._sum

    @callback
    def _maaling(self, gl_tid: datetime | None, ny_tid: datetime | None, gl: State | None, ny: State | None) -> None:
        self._ur()
        try:
            self._tael(gl_tid, ny_tid, gl, ny)
            self._efter_tid, self._sidst_talt = False, dt_util.utcnow()
        finally:
            self._uret(ny)  # (står målingen stille, tæller uret med den efter højst 1 min)

    def _tael(self, gl_tid, ny_tid, gl, ny) -> None:
        if ny is None:
            return
        if ny.state == "unavailable":
            self._attr_available = False
            self.async_write_ha_state()
            return
        if gl is not None:  # en ændring: fra den gamle målings sidste melding til den nye
            ny_tid, gl_tilstand, gl_tid = ny.last_updated, gl.state, gl.last_reported
        else:  # samme måling meldt igen
            gl_tilstand = ny.state
        self._attr_available = True
        self._fra_kilde(ny)
        if gl_tid is None and gl is None:
            self.async_write_ha_state()
            return
        if (w := _dec(gl_tilstand)) is None:  # venstre sum: den gamle måling skal være et tal
            self.async_write_ha_state()
            return
        self._laeg_til(w, Decimal(((ny_tid - self._sidst_talt) if self._efter_tid else (ny_tid - gl_tid)).total_seconds()))
        self.async_write_ha_state()

    @callback
    def _uret(self, s: State | None) -> None:
        if s is None or (w := _dec(s)) is None:
            return

        @callback
        def tik(nu: datetime) -> None:
            self._fra_kilde(s)
            self._laeg_til(w, Decimal((nu - self._sidst_talt).total_seconds()))
            self.async_write_ha_state()
            self._sidst_talt, self._efter_tid = dt_util.utcnow(), True
            self._uret(s)
        self._ur = async_call_later(self.hass, MAKS_TRIN, tik)


def _laes_energi(d: dict) -> tuple | None:
    e = SensorExtraStoredData.from_dict(d)
    if e is None:
        return None
    try:
        sidste = Decimal(str(d.get("last_valid_state"))) if d.get("last_valid_state") else None
    except InvalidOperation:
        return None
    return None if sidste is None else (e.native_value, e.native_unit_of_measurement, sidste)


KLASSER: dict[str, Callable[[str, str, str], RestoreSensor]] = {"dag": DagsTaeller, "energi": EnergiTaeller}
