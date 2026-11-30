# Omskrivningen fase 3: Wattlas' sensorer under en rigtig opstart (HA "starter", integrationen tilføjer sensorerne, så "startet"):
# en fundet storm holdes (gendannet), skyggens liste bevares, og en sensor, der husker data, regner også på en helt ny installation
# uden gemt tilstand. Fund fra review 30/11. Kør: python tests/test_opstart.py
import asyncio, pathlib, shutil, time
from tvillingtest import REPO, ny_hass
from homeassistant import core
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.helpers import entity_registry as er, restore_state as rs
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)  # som ved en rigtig opstart: integrationen indlæses, før HA er startet
    cc = pathlib.Path(hass.config.config_dir) / 'custom_components'
    shutil.copytree(REPO / 'custom_components', cc, dirs_exist_ok=True)
    hass.config.components.add('repairs')
    reg, R = er.async_get(hass), rs.async_get(hass)

    def gem(dom, uid, state, attrs):
        e = reg.async_get_or_create(dom, 'wattlas', uid, suggested_object_id=uid)
        R.last_states_by_entity_registry_id[e.id] = rs.StoredState(core.State(e.entity_id, state, attrs), None, dt_util.utcnow(), e.id)
    til = time.time() + 6 * 3600
    gem('switch', 'wattlas_storm', 'on', {})
    gem('switch', 'wattlas_skygge', 'on', {})
    gem('binary_sensor', 'wattlas_storm', 'on', {'kilde': 'varsel', 'tekst': 'Orange', 'fra_ts': time.time(), 'til_ts': til, 'fra': 'x', 'til': 'y'})
    ville = {'switch.wattlas_netladning': 'on', 'number.wattlas_netladestroem': 10.0}
    gem('sensor', 'wattlas_skygge', 'Ville lade fra nettet med ca. 10 A', {'ville': ville, 'tid': 'T'})
    # (energien uden SOC-ændring, dagsloggen og dagsplanen har ingen gemt tilstand: en ny installation)
    from custom_components.wattlas import indstilling
    await indstilling.opret(hass, {})
    await hass.async_block_till_done()
    hass.set_state(core.CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await asyncio.sleep(0.2); await hass.async_block_till_done()

    s = hass.states.get('binary_sensor.wattlas_storm')
    assert s.state == 'on' and s.attributes['til_ts'] == til, ('en fundet storm holdes efter genstart (planens 80 %)', s)
    s = hass.states.get('sensor.wattlas_skygge')
    assert s.attributes['ville'] == ville and s.state.startswith('Ville lade fra nettet'), ('skyggens liste bevares (ingen dobbelte meldinger)', s)
    print('Opstart: stormen holdes, skyggens liste bevares: OK')

    E = 'sensor.emhass_ui_energi_uden_soc_aendring'
    S = hass.states.async_set
    S('binary_sensor.emhass_ui_beskeddata_ok', 'on'); S('sensor.emhass_maalekilde', 'Deye')
    S('sensor.emhass_m_battery_soc', '50'); S('sensor.emhass_m_battery_output_w_power', '3000')
    await hass.async_block_till_done()
    s = hass.states.get(E)
    assert s.state not in ('unknown', 'unavailable') and s.attributes.get('soc') == 50.0, ('ny installation: energien regner ved første udløser', s)
    print('Ny installation uden gemt tilstand: husk-sensoren regner ved første udløser: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
