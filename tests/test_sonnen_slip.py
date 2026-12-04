# Audit 4/12 A1: Sonnen – slås styringen fra inden for statussens 5 s efter en netladnings-start, skal batteriet alligevel have din egen
# driftstilstand tilbage (kanalens slip sender den altid). Kør: python tests/test_sonnen_slip.py
import asyncio, logging, types
from datetime import timedelta
from tvillingtest import ny_hass
import custom_components.wattlas as STUB
from custom_components.wattlas import indstilling, kanalstyring as KS, kontrol as K
from homeassistant.helpers.entity_platform import EntityPlatform

STATUS = 'sensor.min_sonnen_status'


async def main():
    hass = await ny_hass()
    data = {'kanal': 'sonnen', 'sonnen': {'host': 'http://x', 'token': 't'}}
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=data)]
    indstilling.kanal_mappe = lambda h: 'sonnen'
    batteri = {'mode': 2, 'lad': 0}   # batteriets rigtige tilstand
    http = []

    async def sonnen_kald(h, metode, sti, d=None):
        http.append((metode, sti, d))
        if 'configurations' in sti:
            batteri['mode'] = int(d.split('=')[1])
        elif '/charge/' in sti:
            batteri['lad'] = int(sti.rsplit('/', 1)[1])
    STUB.sonnen_kald = sonnen_kald

    def poll():  # statussensoren læser batteriet (hvert 5. s i drift)
        hass.states.async_set(STATUS, '500', {'OperatingMode': batteri['mode'], 'Ubat': 52.0})
    plat = {}
    for dm in ('switch', 'number'):
        plat[dm] = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain=dm, platform_name='wattlas', platform=None,
                                  scan_interval=timedelta(seconds=30), entity_namespace=None)
        await plat[dm].async_add_entities(KS.lav(hass, dm))

    async def tjeneste(call):
        for e in ([call.data['entity_id']] if isinstance(call.data['entity_id'], str) else call.data['entity_id']):
            ent = plat.get(call.domain, types.SimpleNamespace(entities={})).entities.get(e)
            if ent is not None:  # Wattlas' mellemled
                if not ent.available:
                    continue  # (som HA: en utilgængelig entitet springes over)
                if call.service == 'set_value':
                    await ent.async_set_native_value(call.data['value'])
                else:
                    await (ent.async_turn_on() if call.service == 'turn_on' else ent.async_turn_off())
                ent.async_write_ha_state()
            else:  # hukommelsen og driftsflagene
                hass.states.async_set(e, {'turn_on': 'on', 'turn_off': 'off'}.get(call.service) or str(float(call.data['value'])))
    for dm, tj in (('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value')):
        hass.services.async_register(dm, tj, tjeneste)
    S = hass.states.async_set
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', 'on'),
                 ('switch.wattlas_skygge', 'off'), ('switch.wattlas_sonnen_fjern_styret', 'on'), ('number.wattlas_sonnen_egen_driftstilstand', '2'),
                 ('number.wattlas_sonnen_netladestroem', '40'), ('number.wattlas_fase_graense_a', '25'), ('number.wattlas_reserve', '15'),
                 *((f'switch.wattlas_sonnen_p{i}', 'off') for i in range(1, 7)),
                 *((f'number.wattlas_sonnen_p{i}_{x}', '15' if x == 'soc' else '3000') for i in range(1, 7) for x in ('soc', 'power')),
                 *((f'sensor.min_sonnen_maaler_{x}_l{i}', '230' if x == 'v' else '500') for x in ('v', 'w') for i in (1, 2, 3))):
        S(e, v)
    poll()
    await hass.async_block_till_done()
    assert hass.states.get('switch.wattlas_netladning').state == 'off'

    # t = 0: reguleringen tænder netladningen (reguler.koer linje 220)
    await hass.services.async_call('switch', 'turn_on', {'entity_id': ['switch.wattlas_netladning', 'switch.emhass_netladning_p1']}, blocking=True)
    assert batteri == {'mode': 1, 'lad': 2080}, batteri

    # t = 2 s (statussensoren er ikke læst igen endnu): brugeren slår styringen fra -> hovedafbryderen
    http.clear()
    S('switch.emhass_styring_aktiv', 'off')
    await K.hovedafbryder(hass, False)
    await hass.async_block_till_done()
    k = KS.kanal(hass)
    await k.styr()  # kanalens styring (udløst af styringens kontakt)

    # t = 5 s og frem: status læses, styringen og oprydningen kører hvert minut
    poll(); await hass.async_block_till_done()
    for _ in range(3):
        await KS.kanal(hass).styr(); await K.oprydning(hass); await hass.async_block_till_done()
    assert batteri['mode'] == 2, (batteri, http)  # (setpointet betyder intet uden for manual mode 1)
    assert hass.states.get('switch.emhass_har_overtaget').state == 'off' and hass.states.get('switch.wattlas_sonnen_fjern_styret').state == 'off'
    print('Sonnen: stop inden for statussens 5 s efter en netladnings-start giver alligevel din egen driftstilstand tilbage: OK')
    await hass.async_stop(force=True)

asyncio.run(main())
