# 1.1.3 (g): den første plan efter en genstart kom før husforbrugets historik (huset regnet fladt med det nuværende forbrug). Når historikken
# skifter fra tom/ikke hentet til data, regnes planen igen – højst én ekstra gang pr. start, først når start og en plan, der kører, er færdige,
# og kun når opstarten er klar (drift.genberegn). Kør: python tests/test_historik_plan.py
import asyncio

from tvillingtest import ny_hass
from custom_components.wattlas import drift, historik as H, kontrol as K


async def main():
    hass = await ny_hass()
    log = []

    async def genberegn(h):
        log.append(('plan', [K.koerer(h, n) for n in ('emhass_start', 'emhass_test_helios')]))
    drift.genberegn = genberegn
    data = [[1893456000, 864.0]]
    for noegle, foer, d in (('emhass_udetemperatur_historik', None, data), ('emhass_husforbrug_historik', 12, data),
                            ('emhass_husforbrug_historik', None, [])):
        assert not H.efter_hentning(hass, noegle, foer, d), (noegle, foer, d)
    await hass.async_block_till_done()
    assert log == [], 'anden historik, historik der allerede var der, eller stadig tom: ingen ekstra plan'
    # en plan kører (den flade): den ekstra venter, til den er færdig
    frigiv = asyncio.Event()

    async def plan(h, **_):
        await frigiv.wait()
    K._KOERSLER['emhass_test_helios'] = (plan, 'single', 1, True)
    hass.async_create_task(K.kald(hass, 'emhass_test_helios'))
    await asyncio.sleep(0)
    assert K.koerer(hass, 'emhass_test_helios')
    assert H.efter_hentning(hass, 'emhass_husforbrug_historik', 0, data), 'tom → data: ny plan'
    await asyncio.sleep(0.05)
    assert log == [], 'venter på planen, der kører'
    frigiv.set()
    await hass.async_block_till_done()
    assert log == [('plan', [False, False])], log
    assert not H.efter_hentning(hass, 'emhass_husforbrug_historik', None, data), 'højst én ekstra gang pr. start'
    await hass.async_block_till_done()
    assert len(log) == 1
    # nødstoppet aktivt (halvt opsat kerne) eller fjernet: ingen plan, ingen regulering (review 1.1.3 – som driftens udløsere)
    import types as _t
    from custom_components.wattlas import indstilling as I
    for spaer in ('noedstop', 'fjernet'):
        hass.data.pop(H.GENBEREGNET)
        if spaer == 'noedstop':
            hass.data['wattlas_noedstop'] = _t.SimpleNamespace(doed=True)
        else:
            hass.data.pop('wattlas_noedstop'); hass.data[I.FJERNET] = True
        assert H.efter_hentning(hass, 'emhass_husforbrug_historik', 0, data)
        await hass.async_block_till_done()
        assert len(log) == 1, (spaer, 'ingen plan imod nødstoppet / efter fjernelse')
    hass.data.pop(I.FJERNET)
    # hele vejen gennem sensoren (recorderens svar falsk): tom → data sætter planen i gang, i en ny start (nyt flag)
    import types
    import homeassistant.components.recorder as R
    hass.data.pop(H.GENBEREGNET)
    rows = {'svar': {}}

    async def job(_fn, *_a):
        return rows['svar']
    R.get_instance = lambda _h: types.SimpleNamespace(async_add_executor_job=job)
    hass.config.components.add('recorder')
    sensor = H.HistorikSensor(next(b for b in H.SENSORER if b.noegle == 'emhass_husforbrug_historik'))
    sensor.hass = hass
    await sensor.async_update()
    await hass.async_block_till_done()
    assert sensor.native_value == 0 and len(log) == 1, 'tom historik: ingen ekstra plan'
    t0 = 1893456000
    rows['svar'] = {H.LAST: [{'start': t0 + 300 * i, 'mean': 800.0} for i in range(6)]}
    await sensor.async_update()
    await hass.async_block_till_done()
    assert sensor.native_value == 1 and len(log) == 2, ('tom → data: ny plan', sensor.native_value, log)
    await sensor.async_update()
    await hass.async_block_till_done()
    assert len(log) == 2, 'højst én gang'
    print('1.1.3 (g): ny plan, når husforbrugets historik kommer efter den første plan (højst én gang, efter en kørende plan): OK')


asyncio.run(main())
