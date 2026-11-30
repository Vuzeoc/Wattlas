# Omskrivningen fase 5: "inverteren svarer ikke" i Python (statusbeskeder.opret_forbindelse) = automationen deye_forbindelse_tabt fra før
# flytningen (tests/tvilling/energi_okonomi.yaml). De 10 min er i begge forkortet til 0,15 s; udfaldets længde ("op" kun efter >= 10 min)
# styres med tidsstempler. To HA'er får samme forløb (on/off/unavailable/væk, korte og lange pauser – en kort pause kun lige før et ægte
# skift, så nedtællingen aldrig rammes på kanten); hvert kald af beskedscriptet skal være ens og i samme rækkefølge.
# Kør: python tests/test_forbindelse.py
import asyncio, copy, random, time
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import statusbeskeder as SB


async def _send(hass, titel, besked, tag):  # (send_besked selv = scriptet emhass_ui_send_besked: tests/test_tjenester.py)
    await hass.services.async_call('script', 'emhass_ui_send_besked', {'titel': titel, 'besked': besked, 'tag': tag}, blocking=True)
SB.send_besked = _send
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
AUT = copy.deepcopy(next(a for a in yaml.load((REPO / 'tests/tvilling/energi_okonomi.yaml').read_text(encoding='utf-8'), L_)['automation']
                         if a['id'] == 'deye_forbindelse_tabt'))
KORT = 0.15
AUT['triggers'][0]['for'] = {'seconds': KORT}
SB.VENT_S = KORT
E = SB.FORBINDELSE


def forloeb(seed):
    rnd = random.Random(seed)
    seq = []
    for _ in range(14):
        seq.append((rnd.choice(('on', 'on', 'off', 'unavailable', 'unknown', None)), rnd.choice((0, 0, 700, 1500)), rnd.random() < .2))
    return [(v, siden, attr, (.02 if rnd.random() < .5 and i + 1 < len(seq) and seq[i + 1][0] != v else .4)) for i, (v, siden, attr) in enumerate(seq)]


async def koer(vej, seq):
    hass = await ny_hass()
    log = []

    @callback
    def spy(ev):
        if ev.data['domain'] == 'script':
            log.append((i[0], sorted(ev.data['service_data'].items())))
    hass.services.async_register('script', 'emhass_ui_send_besked', lambda call: None)
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.states.async_set(E, 'on')
    if vej == 'yaml':
        assert await async_setup_component(hass, 'automation', {'automation': [AUT]})
    else:
        SB.opret_forbindelse(hass)
    await hass.async_block_till_done()
    i = [0]
    for n, (v, siden, attr, pause) in enumerate(seq):
        i[0] = n
        if v is None:
            hass.states.async_remove(E)
        else:
            gl = hass.states.get(E)
            hass.states.async_set(E, v, {'x': n} if attr else (gl.attributes if gl else {}), timestamp=time.time() - siden if siden else None)
        await hass.async_block_till_done()
        await asyncio.sleep(pause)
        await hass.async_block_till_done()
    await asyncio.sleep(KORT + .2); await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log


async def main():
    n = {'ned': 0, 'op': 0}
    for seed in range(25):
        seq = forloeb(seed)
        y, p = await koer('yaml', seq), await koer('python', seq)
        assert y == p, (seed, seq, y, p)
        for _i, d in y:
            n['ned' if 'svarer ikke' in dict(d)['titel'] else 'op'] += 1
    assert n['ned'] > 15 and n['op'] > 15, n
    print(f'Inverteren svarer ikke i Python = automationen (25 forløb, {n}): OK')


asyncio.run(main())
