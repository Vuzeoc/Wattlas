"""SonnenBatterie: målinger og kommandoer gennem batteriets lokale API v2 (omskrivningen fase 7 – før REST-sensorer og rest_command i kanalens
YAML). Adresse og token står i opsætningen (entry.data["sonnen"]); de skrives ikke længere i nogen fil.

- Målingerne er de samme sensorer som før (samme entity_id og unique_id – prefixet er altid min_sonnen): status (husets forbrug med batteriets
  øvrige tal som egenskaber), elmålerens forbrug og spænding pr. fase, batteriets og inverterens temperatur og konfigurationen. Hver læses
  med sin egen takt (5–300 s, som før); svarer batteriet ikke, er sensoren utilgængelig – og meldt (last_reported) ved hver læsning.
- Kommandoerne (driftstilstand, ladnings- og afladnings-setpoint) bruger stubbens `sonnen_kald` (__init__.py), så nødstoppet kan give batteriet
  tilbage, også når resten af integrationen er død.
Facit: tests/tvilling/kanaler_skriv/sonnen.yaml og styrekanaler/sonnen/emhass_maalinger.yaml (0.10.0); tvilling: tests/test_sonnen_py.py.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .strompris import er_tal

_LOGGER = logging.getLogger(__name__)
TIMEOUT_S = 8


def _forbrug(felt: str):
    """Elmålerens forbrugsretning (direction = consumption): feltet – eller "unavailable", når batteriet ingen sådan måler har."""
    def v(d: Any):
        m = [x for x in d if isinstance(x, dict) and x.get("direction") == "consumption"] if isinstance(d, list) else []
        return m[0].get(felt) if m else "unavailable"
    return v


def _temperatur(felt: str):
    def v(d: Any):
        t = d.get(felt) if isinstance(d, dict) else None
        return t if er_tal(t) and float(t) > -50 else "unavailable"
    return v


# (sti, sekunder, [(navn, værdi(json), enhed, device_class, egenskaber)])
MAALINGER = (
    ("/api/v2/status", 5, [("status", lambda d: d.get("Consumption_W"), "W", "power",
                            ("Production_W", "Consumption_W", "Pac_total_W", "GridFeedIn_W", "USOC", "Uac", "Ubat", "OperatingMode", "SystemStatus"))]),
    ("/api/v2/powermeter", 15, [*((f"maaler_w_l{i}", _forbrug(f"w_l{i}"), "W", "power", ()) for i in (1, 2, 3)),
                                *((f"maaler_v_l{i}", _forbrug(f"v_l{i}_n"), "V", "voltage", ()) for i in (1, 2, 3))]),
    ("/api/v2/battery", 60, [("batteri_temperatur", _temperatur("maximumcelltemperature"), "°C", "temperature", ())]),
    ("/api/v2/inverter", 15, [("inverter_temperatur", _temperatur("tmax"), "°C", "temperature", ())]),
    ("/api/v2/configurations", 300, [("konfiguration", lambda d: d.get("IC_InverterMaxPower_w"), None, None,
                                      ("EM_OperatingMode", "EM_USOC", "EM_ToU_Schedule"))]),
)


class SonnenMaaling(SensorEntity):
    """En af batteriets målinger (før en REST-sensor): tilstanden er JSON-feltet, egenskaberne de valgte felter (som json_attributes)."""
    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, navn: str, vaerdi, enhed: str | None, klasse: str | None, egenskaber: tuple) -> None:
        self._attr_unique_id = f"min_sonnen_{navn}"
        self.entity_id = f"sensor.min_sonnen_{navn}"
        self._attr_name = f"min_sonnen {navn.replace('_', ' ')}"
        self._vaerdi, self._egenskaber = vaerdi, egenskaber
        self._attr_native_unit_of_measurement, self._attr_device_class = enhed, klasse
        self._attr_state_class = SensorStateClass.MEASUREMENT if enhed else None
        self._attr_available = False
        self._laes: tuple | None = None
        self._tabt = 0  # tabte svar i træk

    async def async_added_to_hass(self) -> None:
        if self._laes is None:
            return
        sti, sek, grp = self._laes

        async def laes(_nu=None) -> None:
            data = await hent(self.hass, sti)
            for x in grp:
                x.opdater(data)
        self.hass.async_create_task(laes(), f"wattlas_sonnen{sti}")
        self.async_on_remove(async_track_time_interval(self.hass, laes, timedelta(seconds=sek)))

    def opdater(self, data: Any) -> None:
        """Et svar (None = batteriet svarede ikke): tilstand og egenskaber skrives – også uændrede, så meldetiden følger læsningen."""
        if data is None:
            self._tabt += 1
            # konfigurationen (hvert 5. min, ændres aldrig) beholder sit tal ved ét tabt svar – ellers var maks. ladestrømmen ukendt, og netladningen
            # stoppede i ca. 10 min (audit 4/12 A6). Statussen (hvert 5. s) viser stadig, om batteriet svarer
            if not (self._attr_unique_id == "min_sonnen_konfiguration" and self._tabt == 1):
                self._attr_available = False
        else:
            self._tabt = 0
            v = self._vaerdi(data) if isinstance(data, (dict, list)) else None
            self._attr_available = v != "unavailable"
            self._attr_native_value = None if v in (None, "unavailable") else (float(v) if self._attr_native_unit_of_measurement and er_tal(v) else v)
            self._attr_extra_state_attributes = {k: data.get(k) for k in self._egenskaber if k in data} if isinstance(data, dict) else {}
        if self.hass is not None:
            self.async_write_ha_state()


def sensorer(hass: HomeAssistant) -> list:
    """Batteriets målinger (kun når Sonnen er kanalen). Den første i hver gruppe læser for hele gruppen."""
    from .indstilling import kanal_mappe
    if kanal_mappe(hass) != "sonnen":
        return []
    ud = []
    for sti, sek, maal in MAALINGER:
        grp = [SonnenMaaling(*m) for m in maal]
        grp[0]._laes = (sti, sek, grp)
        ud += grp
    return ud


async def hent(hass: HomeAssistant, sti: str) -> Any:
    """GET mod batteriet (None ved fejl – som REST-sensoren, der så er utilgængelig)."""
    import aiohttp
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    s = _forbindelse(hass)
    if s is None:
        return None
    try:
        async with async_get_clientsession(hass, verify_ssl=False).get(s["host"] + sti, headers={"Auth-Token": s["token"]},
                                                                       timeout=aiohttp.ClientTimeout(total=TIMEOUT_S)) as r:
            return await r.json(content_type=None) if r.status == 200 else None
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None


def _forbindelse(hass: HomeAssistant) -> dict | None:
    from . import opsaetning
    s = (opsaetning(hass) or {}).get("sonnen") or {}
    return s if s.get("host") and s.get("token") else None
