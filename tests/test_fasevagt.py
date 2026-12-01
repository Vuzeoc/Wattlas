# Omskrivningen fase 3: forbrugernes fasevagter i Python (fasevagt.py) = skabelonerne fra 0.9.0 (tests/tvilling/wattlas_forbruger.yaml og de
# byggede wattlas_forbruger2/3.yaml) på tilfældige tilstande – også tæt på grænserne – og forsinkelsen (1 min/10 min) mod HA's egen skabelon.
# Kør: python tests/test_fasevagt.py
import asyncio, dataclasses, logging, random
from tvillingtest import beskrivelser, ny_hass, sammenlign, skabeloner
from custom_components.wattlas import fasevagt as FV
from custom_components.wattlas.binary_sensor import BinaerSensor
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component


FORB = tuple(b for b in FV.SENSORER if 'forbruger' in b.noegle)  # (faseværnet fra elmåleren har ingen YAML-tvilling: test_elmaaler)

async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    alle = skabeloner('wattlas_forbruger', 'wattlas_forbruger2', 'wattlas_forbruger3')
    beskrivelser(FORB, alle)
    rnd = random.Random(13)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    TAL = lambda *x: str(vaelg(*x, 'unknown', 'unavailable'))  # noqa: E731

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        g = vaelg(16, 20, 25, 0)
        S(FV.FASE, TAL(g, g, '16.0')); S(FV.SIKRING, TAL(0, 25, 35, g, g + 1))
        S(FV.IMPORT, TAL(11000, 0, 15000)); S(FV.NET, TAL(round(rnd.uniform(0, 20000)), 11000, 11001))
        S(FV.FRISK, vaelg('on', 'on', 'off', 'unavailable'))
        for i in range(3):
            v = vaelg(230, 230, 240, 'unavailable')
            S(FV.V[i], str(v))
            S(FV.CT[i], TAL(round(rnd.uniform(0, 10000)), 16 * 230, 16 * 230 + 1, 25 * 230 + 1, 35 * 240))
        for n in (1, 2, 3):
            S(f'switch.wattlas_forbruger{n}_aktiv', vaelg('on', 'on', 'off', 'unavailable'))
            S(f'text.wattlas_forbruger{n}_entitet', vaelg(f'switch.f{n}', f'switch.f{n}', 'unknown', ''))
            S(f'switch.f{n}', vaelg('on', 'on', 'off'))

    ens, udfald = sammenlign(hass, alle, FORB, FV.Laeser, tilfaeldig, 2500)
    assert ens > 12000 and all({'True', 'False'} <= udfald[b.noegle] for b in FORB), (ens, {k: x for k, x in udfald.items()})
    print(f'Forbrugernes fasevagter i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)

    # forsinkelsen (her 0,4 s) som HA's skabelon: et kort fald under grænsen afbryder, en fase, der svinger over grænsen, gør ikke
    hass = await ny_hass()
    S = hass.states.async_set
    logging.getLogger('homeassistant.helpers.template').setLevel(logging.ERROR)
    b = dataclasses.replace(next(x for x in FV.SENSORER if x.noegle == 'wattlas_forbruger2_overbelaster'), til_s=0.4)
    _, g = alle['wattlas_forbruger2_overbelaster']
    for e, s in {FV.FASE: '16', FV.SIKRING: '25', FV.IMPORT: '11000', FV.NET: '0', FV.FRISK: 'on', 'switch.wattlas_forbruger2_aktiv': 'on',
                 'text.wattlas_forbruger2_entitet': 'switch.f2', 'switch.f2': 'on', **{x: '230' for x in FV.V}, **{x: '1000' for x in FV.CT}}.items():
        S(e, s)
    assert await async_setup_component(hass, 'template', {'template': [{'binary_sensor': [{**g, 'unique_id': 'tv', 'default_entity_id': 'binary_sensor.tv',
                                                                                          'delay_on': {'milliseconds': 400}}]}]})
    komp = EntityComponent(logging.getLogger('test'), 'binary_sensor', hass)
    await komp.async_add_entities([BinaerSensor(b)]); await hass.async_block_till_done()
    par = lambda: (hass.states.get('binary_sensor.tv').state, hass.states.get('binary_sensor.wattlas_forbruger2_overbelaster').state)  # noqa: E731
    over = str(25 * 230 + 100)
    for ct, s in ((over, 0.2), ('1000', 0.1), (over, 0.2), (str(25 * 230 + 300), 0.15), (str(25 * 230 + 50), 0.2), ('1000', 0.1), ('1000', 0.2)):
        S(FV.CT[1], ct); await asyncio.sleep(s); await hass.async_block_till_done()
        assert par()[0] == par()[1], (ct, par())
    assert par() == ('off', 'off')
    print('Fasevagternes forsinkelse som HA\'s skabelon: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
