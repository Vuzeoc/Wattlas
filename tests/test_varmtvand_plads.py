# Audit 4/12 C7: varmt vand under netladning (faserne fyldt til grænsen). Én måling lidt over fasegrænsen stopper straks (uændret) – men
# målet hæves først igen en halv time efter et stop for plads (før 10 min: op og ned tre gange på 45 min). Kør: python tests/test_varmtvand_plads.py
import asyncio, logging
from test_flow import ny_hass  # noqa: E402
import indstillinger  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402


async def main():
    logging.disable(logging.CRITICAL)
    hass, _ = await ny_hass('')
    await indstillinger.opret(hass)
    await hass.async_block_till_done()
    from custom_components.wattlas import varmtvand as VV, lader_logik as LL
    S, kald = hass.states.async_set, []

    async def beholder(call):
        s = hass.states.get('water_heater.vv')
        kald.append(call.data['temperature'])
        S('water_heater.vv', s.state, {**s.attributes, 'temperature': call.data['temperature']})
    hass.services.async_register('water_heater', 'set_temperature', beholder)
    S('water_heater.vv', 'eco', {'temperature': 50, 'max_temp': 65})
    for dom, tj, d in (('text', 'set_value', {'entity_id': VV.ENT, 'value': 'water_heater.vv'}), ('switch', 'turn_on', {'entity_id': VV.VV}),
                       ('number', 'set_value', {'entity_id': VV.EKSTRA, 'value': 10})):
        await hass.services.async_call(dom, tj, d, blocking=True)
    for e, v in (('sensor.wattlas_prisniveau', 'billig'), ('binary_sensor.emhass_ui_datafejl', 'off'), ('switch.emhass_styring_aktiv', 'on'),
                 ('switch.emhass_har_overtaget', 'on'), ('number.wattlas_import_graense_w', 11000), ('sensor.emhass_m_grid_out_total_power', 9000),
                 ('number.wattlas_fase_graense_a', 20)):
        S(e, v)
    ur, t0 = dt_util.now, dt_util.now()
    nu = [t0]
    dt_util.now = lambda tz=None: nu[0]
    gemt_ts = [t0.timestamp() - 2000]

    async def koer(minut, l1_w):
        nu[0] = t0 + __import__('datetime').timedelta(minutes=minut)
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', l1_w if i == 1 else 3000); S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
        g = hass.states.get(VV.GEMT)   # hukommelsens "senest ændret" skal følge prøvens ur, ikke det rigtige
        hass.states.async_remove(VV.GEMT); S(VV.GEMT, g.state, g.attributes, timestamp=gemt_ts[0])
        foer, n = g.state, len(kald)
        await VV.trin(hass, vent_s=.05)
        await hass.async_block_till_done()
        if hass.states.get(VV.GEMT).state != foer:
            gemt_ts[0] = nu[0].timestamp()
    assert VV.krav(VV.Laeser(hass), 9000)
    for minut, w in ((0, 4590), (5, 4620), (10, 4580), (15, 4590), (20, 4585), (25, 4610), (30, 4590), (35, 4590), (40, 4595), (45, 4605)):
        await koer(minut, w)
    assert kald == [60.0, 50.0, 60.0, 50.0], ('hævet, stoppet straks for plads, først hævet igen efter en halv time', kald)
    assert hass.states.get('water_heater.vv').attributes['temperature'] == 50.0
    # audit 5/12 D8: nødstoppet aktivt (halvt opsat kerne) – varmtvandet hæves ikke imod det, selv med plads og billig strøm
    import types
    hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=True)
    n = len(kald)
    await koer(120, 3000)
    assert kald[n:] == [], ('ikke imod nødstoppet', kald[n:])
    del hass.data['wattlas_noedstop']
    await koer(125, 3000)
    assert kald[n:] == [60.0], ('uden nødstop: hævet som før', kald[n:])
    # 1.1.5: fasemålingen står stille (alle tre uændret i 15 min, mens netladningen kører) = ingen plads: stoppet – og hævet igen efter
    # hvilen, når tallene ændrer sig
    S('switch.wattlas_netladning', 'on')
    nu[0] = t0 + __import__('datetime').timedelta(minutes=200)
    for i in (1, 2, 3):
        hass.states.async_remove(f'sensor.emhass_m_external_ct_w_l{i}')
        S(f'sensor.emhass_m_external_ct_w_l{i}', 3000, timestamp=nu[0].timestamp() - 900)
    n = len(kald)
    await VV.trin(hass, vent_s=.05); await hass.async_block_till_done()
    assert kald[n:] == [50.0], ('stille fasemåling: stoppet', kald[n:])
    nu[0] = t0 + __import__('datetime').timedelta(minutes=240)
    S('sensor.emhass_m_external_ct_w_l1', 3001, timestamp=nu[0].timestamp())  # (prøvens ur: ændret lige nu)
    await VV.trin(hass, vent_s=.05); await hass.async_block_till_done()
    assert kald[n:] == [50.0, 60.0], ('ændret (og hvilen gået): hævet igen', kald[n:])
    dt_util.now = ur
    print('Varmt vand: stop for plads med det samme, hævet igen tidligst efter 30 min: OK')
    await hass.async_stop(force=True)

asyncio.run(main())
