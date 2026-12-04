# Audit 4/12 A2/B2: en planlagt nedlukning (genstart, opdatering) slår netladningen fra, når Wattlas har overtaget – og rører intet, når
# Wattlas ikke har. Kør: python tests/test_nedlukning.py
import asyncio
from tvillingtest import ny_hass
from custom_components.wattlas import kontrol as K
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState

PROG = [f'switch.emhass_netladning_p{i}' for i in range(1, 7)]


async def nedluk(overtaget: str) -> list:
    hass = await ny_hass()
    kald = []

    async def tjeneste(call):
        kald.append(call.data['entity_id'])
        for e in call.data['entity_id']:
            hass.states.async_set(e, 'off' if call.service == 'turn_off' else 'on')
    for tj in ('turn_on', 'turn_off'):
        hass.services.async_register('switch', tj, tjeneste)
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', overtaget),
                 ('switch.wattlas_skygge', 'off'), ('switch.wattlas_netladning', 'on'), *((p, 'on' if p.endswith('p1') else 'off') for p in PROG)):
        hass.states.async_set(e, v)
    K.opret(hass)
    await hass.async_block_till_done()
    kald.clear()
    hass.set_state(CoreState.stopping)  # det samme, som HA selv gør ved en genstart
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    ud = [kald, hass.states.get('switch.wattlas_netladning').state, hass.states.get(PROG[0]).state]
    await hass.async_stop(force=True)
    return ud


async def main():
    kald, net, p1 = await nedluk('on')
    assert net == 'off' and p1 == 'off', (kald, net, p1)
    kald, net, p1 = await nedluk('off')
    assert kald == [] and net == 'on', 'ikke overtaget: intet skrives'
    print('Nedlukning: netladningen slås fra, når Wattlas har overtaget – ellers intet: OK')

asyncio.run(main())
