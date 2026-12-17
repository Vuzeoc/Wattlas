"""Wattlas' egne sensorer (omskrivningen: det, der før var skabeloner i brugerens YAML). Genberegnes, når en kilde ændrer sig – som en skabelon."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import MATCH_ALL
from homeassistant.core import CoreState, Event, HomeAssistant, callback, valid_entity_id
from homeassistant.helpers import entity_platform, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.restore_state import RestoreEntity

import logging

from .indstilling import SENSORER_GEMT, gem_sensor, gemt_sensor, med_gamle
from . import anlaegstjek, beskeder, diagnose, emhass, fasevagt, haendelser, historik, storm, inddata, kanal_sensorer, kilder, maalekilde, maalinger, noedstop, okonomi, overblik, plan, prognoser, regler, selvtjek, strompris, styrekanal, kontrol
from .indstilling import tilfoej
from .const import DOMAIN
from .strompris import Beskrivelse, Laeser

_LOGGER = logging.getLogger(__name__)
SENSORER: tuple[Beskrivelse, ...] = strompris.SENSORER + okonomi.SENSORER + overblik.SENSORER + beskeder.SENSORER + noedstop.SENSORER + kilder.SENSORER + inddata.SENSORER + plan.SENSORER + fasevagt.SENSORER + regler.SENSORER + prognoser.SENSORER + diagnose.SENSORER + storm.SENSORER + historik.SENSORER + maalekilde.SENSORER + maalinger.SENSORER + styrekanal.SENSORER + kanal_sensorer.SENSORER + kontrol.SENSORER + selvtjek.SENSORER + anlaegstjek.SENSORER + haendelser.SENSORER  # alle (også binære)


async def async_setup_platform(hass, config, add, discovery_info=None) -> None:
    """Som indstillingerne: lever, så længe HA kører – styringen og nødstoppet (YAML) læser sensorerne (se indstilling.py)."""
    if discovery_info is not None:
        hass.data[emhass.PLATFORM] = entity_platform.async_get_current_platform()  # (den lette hjernes plan-sensorer tilføjes hertil)
        tilfoej(hass, "sensor", add, lav=lambda: _nye(hass))


def _nye(hass: HomeAssistant, domaene: str = "sensor", klasse=None) -> list:
    reg = er.async_get(hass)

    def optaget(b: Beskrivelse) -> bool:
        """Navnet bruges af en anden integration (typisk den gamle skabelon, som stadig kører indtil genstarten): så venter Wattlas' sensor
        – ellers fik den et andet navn ("_2"), og brugerens historik og automationer pegede på den forkerte."""
        e = reg.async_get(f"{b.domaene}.{b.noegle}")
        return e is not None and e.platform != DOMAIN
    mine = [b for b in SENSORER if b.domaene == domaene and (b.kun is None or b.kun(hass))]
    venter = [b.noegle for b in mine if optaget(b)]
    if venter:
        _LOGGER.warning("Wattlas: %s kommer først efter genstarten (de gamle skabeloner kører stadig)", ", ".join(venter))
    nye = [(storm.StormSensor if b.klasse == "storm" else historik.HistorikSensor if b.klasse == "historik"
             else BeregnetUdenAttributter if b.klasse == "uden_attributter" else klasse or (HaendelseSensor if b.haendelse else HuskendeSensor if b.husk else BeregnetSensor))(b)
           for b in mine if b.noegle not in venter]
    if domaene == "sensor":  # kanalens kWh-tællere (fase 7: før utility_meter/integration i kanalens YAML) – venter også, mens den gamle kører
        nye += [t for t in kanal_sensorer.taellere(hass) if not ((e := reg.async_get(t.entity_id)) is not None and e.platform != DOMAIN)]
        nye += okonomi.bs_taellere()  # 1.1.3: batteriets salg (egetforbruget af sol regnes uden det) – alle kanaler
        # SPF's målinger fra Solar Assistant (fase 7: før MQTT-sensorer i kanalens YAML) – venter også, mens den gamle kører
        from . import kanalstyring
        nye += [s for s in kanalstyring.sensorer(hass) if not ((e := reg.async_get(s.entity_id)) is not None and e.platform != DOMAIN)]
    return nye


_HA_EGNE = {"friendly_name", "icon", "device_class", "restored", "supported_features", "unit_of_measurement", "entity_picture", "assumed_state",
            "attribution", "state_class"}  # HA's egne egenskaber (sættes af entiteten selv) – gendannes ikke som data


class Beregnet:
    """Fælles for sensor og binary_sensor: beskrivelsen, samme entity_id som skabelonen, genberegning ved kildeændring (og hvert minut)."""
    _attr_should_poll = False

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id = b.noegle
        self._attr_name = b.navn
        self._attr_icon = b.ikon
        self._attr_device_class = b.device_class
        self.entity_id = f"{b.domaene}.{b.noegle}"  # samme entity_id som den gamle skabelon: historik, statistik og brugerens automationer bevares

    _lytter = None
    _kilder: tuple = ()

    @callback
    def _abonner(self) -> None:
        """Kilderne kan afhænge af en indstilling (fx hvilken temperatursensor der læses): som en skabelon følges de nye."""
        k = tuple(self._b.kilder(Laeser(self.hass))) if callable(self._b.kilder) else tuple(self._b.kilder)
        k = tuple(e for e in k if valid_entity_id(e))  # en indstilling kan stå tom eller på "unknown"
        if k == self._kilder and self._lytter:
            return
        if self._lytter:
            self._lytter()
        afmeld = [async_track_state_change_event(self.hass, med_gamle(k), self._aendret)]
        if koersler := {e for e in k if e.startswith("script.")}:  # (fase 8: kernens scripts er Python-kørsler – de melder sig med en hændelse)
            afmeld.append(self.hass.bus.async_listen("wattlas_koersel", self._aendret, event_filter=callback(lambda d: d.get("entity_id") in koersler)))
        self._kilder, self._lytter = k, lambda: [a() for a in afmeld]

    @callback
    def _stop(self) -> None:
        if self._lytter:
            self._lytter()
            self._lytter = None

    async def async_added_to_hass(self) -> None:
        self._abonner()
        self.async_on_remove(self._stop)
        if self._b.minut:
            self.async_on_remove(async_track_time_change(self.hass, self._aendret, second=self._b.hvert or 0))
        if self._b.kl:
            h, m, s = self._b.kl
            self.async_on_remove(async_track_time_change(self.hass, self._aendret, hour=h, minute=m, second=s))
        if not self._b.husk:
            self._beregn()
        elif self._b.start:  # som trigger-skabelonens start-udløser: når HA er startet (alt indlæst – fx batteriets kapacitet i regnskabet)
            self.async_on_remove(async_at_started(self.hass, self._ved_start))
        # (ellers står en husk-sensor med det gendannede til næste udløser – som trigger-skabelonen uden start-udløser)

    @callback
    def _ved_start(self, _hass) -> None:
        self._start_nu = True  # (L.start: som skabelonens trigger.platform == "homeassistant")
        try:
            self._aendret(None)
        finally:
            self._start_nu = False

    async def async_update(self) -> None:
        """homeassistant.update_entity genberegner (som for en skabelon)."""
        self._abonner()
        self._beregn()

    def _spor(self) -> tuple:
        # (en husk-sensor uden gemt tilstand har endnu ingen egenskaber)
        return (self._attr_available, getattr(self, "_attr_extra_state_attributes", None), getattr(self, "_attr_native_value", None),
                getattr(self, "_attr_is_on", None))

    @callback
    def _aendret(self, _ev: Event) -> None:
        if self._b.husk and self.hass.state is not CoreState.running:
            # som en trigger-skabelon: udløserne kobles først på, når HA er startet – ellers regnede fx målekilden under opstarten på de
            # gendannede egenskaber, mens kilderne endnu mangler (og nulstillede en kendt fortegnsfejl, før inverteren var indlæst)
            return
        foer = self._spor()
        self._abonner()
        self._beregn()
        if self._spor() != foer:  # som en skabelon: der skrives kun, når noget er ændret (ellers flytter last_reported sig ved hver kilde)
            self.async_write_ha_state()

    @callback
    def _beregn(self) -> None:
        L = Laeser(self.hass, getattr(self, "_attr_extra_state_attributes", None), getattr(self, "_attr_native_value", None))
        L.start = getattr(self, "_start_nu", False)
        try:
            v, attr, ok = self._b.beregn(L)
        except (TypeError, ValueError, ZeroDivisionError, KeyError, OverflowError, AttributeError):  # en uventet værdi i en kilde: som en skabelon, der fejler – utilgængelig
            if self._b.husk:  # … men en sensor, der husker data (historik, rekorder), beholder det gamle i stedet for at miste det
                _LOGGER.warning("Wattlas: %s kunne ikke regnes – det gamle står", self.entity_id)
                return
            v, attr, ok = None, {}, False
        self._attr_native_value, self._attr_extra_state_attributes, self._attr_available = v, attr, ok


class BeregnetSensor(Beregnet, SensorEntity):
    def __init__(self, b: Beskrivelse) -> None:
        super().__init__(b)
        # enhed og klasse som skabelonen: langtidsstatistikken fortsætter på samme entity_id
        self._attr_native_unit_of_measurement, self._attr_state_class = b.enhed, b.state_class


class BeregnetUdenAttributter(BeregnetSensor):
    """En sensor, hvis egenskaber er for store til databasen (fase 8: før recorder: exclude i emhass_husprognose.yaml). Tilstanden gemmes stadig."""
    _unrecorded_attributes = frozenset({MATCH_ALL})


async def _sidste(ent: RestoreEntity):
    """HA's gemte tilstand – eller Wattlas' eget lager, når den er tom (audit 7/12 fund 6: efter 7 dage uden Wattlas)."""
    s = await ent.async_get_last_state()
    if (s is None or s.state in ("unknown", "unavailable")) and ent.entity_id in SENSORER_GEMT:
        s = gemt_sensor(ent.hass, ent.entity_id)
    return s


class HuskendeSensor(BeregnetSensor, RestoreEntity):
    """Som en trigger-skabelon, der bygger videre på sin egen forrige værdi (`this`): tilstand og egenskaber gendannes ved opstart."""
    # store egenskaber ikke i databasen (gendannes fra HA's restore state, ikke databasen): målekildens målinger og meldetider (hvert 10. s),
    # dagsloggen (over databasens 16 KB efter ca. 4½ måned) og regnskabet (hvert 30. s) – audit 4/12 A4/D6
    _unrecorded_attributes = frozenset({"values", "raw_reported", "sample_time", "dage", "rekorder", "regnskab", "netmaaler", "net_inverter"})

    async def async_added_to_hass(self) -> None:
        if (s := await _sidste(self)) is not None and s.state not in ("unknown", "unavailable"):
            self._attr_native_value = s.state
            self._attr_extra_state_attributes = {k: v for k, v in s.attributes.items() if k not in _HA_EGNE}
        await super().async_added_to_hass()

    @callback
    def _async_write_ha_state(self) -> None:
        super()._async_write_ha_state()
        if self.entity_id in SENSORER_GEMT:
            gem_sensor(self.hass, self.entity_id)


class HaendelseSensor(SensorEntity, RestoreEntity):
    """Som en trigger-skabelon på en hændelse: tilstand og egenskaber kommer fra hændelsens data, og det sidste gendannes ved opstart (de
    gemmer data, som ikke kan regnes igen)."""
    _attr_should_poll = False

    def __init__(self, b: Beskrivelse) -> None:
        self._b = b
        self._attr_unique_id, self._attr_name, self._attr_icon = b.noegle, b.navn, b.ikon
        self.entity_id = f"sensor.{b.noegle}"

    async def async_added_to_hass(self) -> None:
        if (s := await _sidste(self)) is not None and s.state not in ("unknown", "unavailable"):
            self._attr_native_value = s.state
            self._attr_extra_state_attributes = {k: v for k, v in s.attributes.items() if k not in _HA_EGNE}
        self.async_on_remove(self.hass.bus.async_listen(self._b.haendelse, self._modtag))
        if self._b.kilder:  # også udløst af kilderne og ved start (som skygge-skabelonen): beregn(None, …)
            self.async_on_remove(async_track_state_change_event(self.hass, list(self._b.kilder), self._kilde))
            self.async_on_remove(async_at_started(self.hass, self._ved_start))  # (som skabelonens start-udløser: kilderne er indlæst)

    @callback
    def _ved_start(self, _hass) -> None:
        self._opdater(None)

    @callback
    def _async_write_ha_state(self) -> None:
        super()._async_write_ha_state()
        if self.entity_id in SENSORER_GEMT:
            gem_sensor(self.hass, self.entity_id)

    @callback
    def _modtag(self, ev: Event) -> None:
        self._opdater(ev.data)

    @callback
    def _kilde(self, _ev: Event) -> None:
        self._opdater(None)

    @callback
    def _opdater(self, data, skriv: bool = True) -> None:
        try:
            v, attr, _ = self._b.beregn(data, Laeser(self.hass, getattr(self, "_attr_extra_state_attributes", None)), getattr(self, "_attr_native_value", None))
        except (TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError):  # en hændelse, skabelonen ikke kunne regne på: intet ændres
            _LOGGER.warning("Wattlas: %s kunne ikke bruge hændelsen %s", self.entity_id, self._b.haendelse)
            return
        self._attr_native_value, self._attr_extra_state_attributes = v, attr
        if skriv:
            self.async_write_ha_state()
