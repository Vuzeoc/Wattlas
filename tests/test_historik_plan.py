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
    print('1.1.3 (g): ny plan, når husforbrugets historik kommer efter den første plan (højst én gang, efter en kørende plan): OK')


asyncio.run(main())
