"""Stormvarslet som egen binær sensor (før: trigger-skabelon i wattlas_storm.yaml, omskrivningen fase 3): Meteoalarm (orange/rødt, vind,
storm, torden, start inden for 36 timer) og vejrudsigtens vindstød (≥ 25 m/s inden for 36 timer). En fundet storm holdes til sit eget slut
(højst 3 døgn). Planen lader batteriet op før stormen og holder 80 %. Regnes hvert 15. min, når kontakten skifter, og ved start – med
vejrudsigten hentet som i skabelonen (weather.get_forecasts). Som 0.9.0 – tests/test_ferie_storm.py."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import Event, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources
from homeassistant.util import dt as dt_util

from .kilder import as_timestamp, rund
from .strompris import Beskrivelse, Laeser, er_tal, tal

STORM_K, VEJR, EID = "switch.wattlas_storm", "text.wattlas_vejr_entitet", "binary_sensor.wattlas_storm"
_ENHED = {"m/s": 1, "km/h": 1 / 3.6, "mph": 0.44704, "kn": 0.514444, "ft/s": 0.3048}


def _integration_entities(hass, navn: str) -> list[str]:
    """Som skabelonernes integration_entities(): først en opsætning med den titel, ellers alle entiteter fra integrationen."""
    reg = er.async_get(hass)
    ud = [e.entity_id for entry in hass.config_entries.async_entries() if entry.title == navn for e in er.async_entries_for_config_entry(reg, entry.entry_id)]
    return ud or [e for e, info in entity_sources(hass).items() if info["domain"] == navn]


def storm(L: Laeser, vejr: dict | None, gl: dict | None) -> dict[str, Any]:
    """{fra, til, kilde, tekst} (fra/til som Unix-sekunder eller None) – som skabelonens variabel `storm`. vejr = svaret fra
    weather.get_forecasts (eller None); gl = sensorens egne forrige egenskaber (skabelonens states.binary_sensor.wattlas_storm)."""
    t = L.nu().timestamp()
    fra = til = None
    kilde = tekst = ""
    vejr_id = L.st(VEJR)
    if L.st(STORM_K) == "on":
        for e in _integration_entities(L.hass, "meteoalarm"):
            if L.st(e) != "on":
                continue
            a = L.hass.states.get(e).attributes
            niveau = f"{a.get('awareness_level', '')} {a.get('severity', '')}".lower()
            slags = f"{a.get('awareness_type', '')} {a.get('event', '')}".lower()
            start, slut = as_timestamp(a.get("onset") or a.get("effective"), 0), as_timestamp(a.get("expires"), 0)
            if (any(x in niveau for x in ("orange", "red", "severe", "extreme")) and any(x in slags for x in ("wind", "thunder", "storm", "vind", "torden"))
                    and slut > t and (start == 0 or start - t <= 36 * 3600)):
                fra, til = min(fra or 9e12, max(start, t)), max(til or 0, min(slut, t + 3 * 86400))
                kilde, tekst = "varsel", a.get("headline") or a.get("event") or "Varsel om storm"
        f = _ENHED.get(L.attr(vejr_id, "wind_speed_unit"))  # vindstød i vejrets egen enhed – kendes enheden ikke, bruges den ikke
        fc = vejr[vejr_id]["forecast"] if isinstance(vejr, dict) and isinstance(vejr.get(vejr_id), dict) and f is not None else []
        for x in fc:
            if not (er_tal(x.get("wind_gust_speed")) and float(x["wind_gust_speed"]) * f >= 25):
                continue
            xt = as_timestamp(x["datetime"], 0)
            if 0 < xt - t <= 36 * 3600 or 0 <= t - xt < 3600:
                fra, til = min(fra or 9e12, max(xt, t)), max(til or 0, xt + 3600)
                if kilde == "":
                    kilde, tekst = "vejrudsigt", f"Vindstød på {int(rund(float(x['wind_gust_speed']) * f, 0))} m/s i vejrudsigten"
        # en fundet storm holdes til sit eget slut (højst 3 døgn), selv om vindstødene dykker – også efter en genstart (gendannet)
        if til is None and gl is not None and tal(gl.get("til_ts"), 0) > t:
            fra, til = tal(gl.get("fra_ts"), t), float(gl.get("til_ts"))
            kilde, tekst = gl.get("kilde") or "", gl.get("tekst") or ""
    return {"fra": fra, "til": til, "kilde": kilde, "tekst": tekst}


def _tid(ts):
    return None if ts is None else str(dt_util.as_local(dt_util.utc_from_timestamp(ts)))  # som `| as_datetime | as_local`


class StormSensor(BinarySensorEntity, RestoreEntity):
    """Skal hente vejrudsigten (en tjeneste) – derfor sin egen klasse og ikke en almindelig Beregnet."""
    _attr_should_poll = False

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id, self._attr_name, self._attr_icon = b.noegle, b.navn, b.ikon
        self.entity_id = f"binary_sensor.{b.noegle}"

    async def async_added_to_hass(self) -> None:
        if (s := await self.async_get_last_state()) is not None and s.state in ("on", "off"):
            self._attr_is_on = s.state == "on"
            self._attr_extra_state_attributes = {k: s.attributes.get(k) for k in ("kilde", "tekst", "fra", "til", "fra_ts", "til_ts")}
        self.async_on_remove(async_track_time_change(self.hass, self._tik, minute="/15", second=0))
        self.async_on_remove(async_track_state_change_event(self.hass, [STORM_K], self._tik))
        self.async_on_remove(async_at_started(self.hass, self._tik))  # (som skabelonens start-udløser: kontakten og vejret er indlæst)

    @callback
    def _tik(self, _x=None) -> None:
        self.hass.async_create_task(self._opdater())

    async def _opdater(self) -> None:
        L = Laeser(self.hass)
        vejr = None
        if L.st(STORM_K) == "on" and L.st(VEJR).startswith("weather."):
            try:
                vejr = await self.hass.services.async_call("weather", "get_forecasts", {"entity_id": L.st(VEJR), "type": "hourly"},
                                                           blocking=True, return_response=True)
            except Exception:  # noqa: BLE001  (som continue_on_error: uden udsigt regnes kun varsler og en fundet storm)
                vejr = None
        try:
            s = storm(L, vejr, getattr(self, "_attr_extra_state_attributes", None))
        except (TypeError, ValueError, KeyError, AttributeError):
            return  # (et vejr- eller varselssvar, der ikke kan læses: den gamle tilstand står)
        self._attr_is_on = s["til"] is not None
        self._attr_extra_state_attributes = {"kilde": s["kilde"], "tekst": s["tekst"], "fra": _tid(s["fra"]), "til": _tid(s["til"]),
                                             "fra_ts": s["fra"], "til_ts": s["til"]}
        self.async_write_ha_state()


SENSORER = (Beskrivelse("wattlas_storm", "Wattlas storm", "mdi:weather-windy", storm, (STORM_K,), enhed=None, domaene="binary_sensor", klasse="storm"),)
