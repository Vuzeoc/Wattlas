# Omskrivningen fase 5: "batteriet sidst fuldt i 1 time" i Python (inddata.opret_sidst_fuld) = automationen emhass_sidst_fuld_registrer fra
# før flytningen (tests/tvilling/emhass_fuldladning.yaml). Timen er i begge forkortet til 0,15 s. To HA'er får samme opstart (gemt dato:
# gyldig, tom, ugyldig, før år 2000) og samme forløb af "fuldt" (on/off/unavailable/væk, korte og lange pauser – en kort pause kun lige før et
# ægte skift); hver skrivning (dato) og hver logbesked skal være ens og i samme rækkefølge. Kør: python tests/test_fuldladning.py
import asyncio, copy, random
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import inddata as ID
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_START, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.setup import async_setup_component

PK = yaml.safe_load((REPO / 'tests/tvilling/emhass_fuldladning.yaml').read_text(encoding='utf-8'))
AUT = copy.deepcopy(PK['automation'][0])
KORT = 0.15
AUT['triggers'][0]['for'] = {'seconds': KORT}
ID.VENT_FULD = KORT
E = 'binary_sensor.emhass_batteri_fuldt'


def forloeb(seed):
    rnd = random.Random(seed)
    seq = [(rnd.choice(('on', 'on', 'off', 'unavailable', 'unknown', None)), rnd.random() < .2) for _ in range(12)]
    return rnd.choice(('2030-01-05', '', 'unknown', '1999-12-31', 'x')), [
        (v, attr, (.02 if rnd.random() < .5 and i + 1 < len(seq) and seq[i + 1][0] != v else .4)) for i, (v, attr) in enumerate(seq)]


async def koer(vej, gemt, seq):
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)
    log = []
    i = [-1]

    @callback
    def spy(ev):
        d = ev.data
        if d['domain'] in ('input_datetime', 'system_log'):
            sd = dict(d['service_data']); e = sd.get('entity_id'); sd['entity_id'] = e[0] if isinstance(e, list) else e
            log.append((i[0], d['domain'], sorted(sd.items())))
    for dom, tj in (('input_datetime', 'set_datetime'), ('system_log', 'write')):
        hass.services.async_register(dom, tj, lambda call: None)
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.states.async_set('input_datetime.emhass_sidst_fuld', gemt)  # (facit læser den gamle hjælper; Python gennem aliaset)
    hass.states.async_set(E, 'off')
    if vej == 'yaml':
        assert await async_setup_component(hass, 'automation', {'automation': [AUT]})
    else:
        ID.opret_sidst_fuld(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_START); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(core.CoreState.running)
    await hass.async_block_till_done()
    for n, (v, attr, pause) in enumerate(seq):
        i[0] = n
        if v is None:
            hass.states.async_remove(E)
        else:
            gl = hass.states.get(E)
            hass.states.async_set(E, v, {'x': n} if attr else (gl.attributes if gl else {}))
        await hass.async_block_till_done()
        await asyncio.sleep(pause)
        await hass.async_block_till_done()
    await asyncio.sleep(KORT + .2); await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log


async def main():
    n = {'fuldt': 0, 'start': 0}
    for seed in range(25):
        gemt, seq = forloeb(seed)
        y, p = await koer('yaml', gemt, seq), await koer('python', gemt, seq)
        assert y == p, (seed, gemt, seq, y, p)
        for _i, dom, d in y:
            if dom == 'system_log':
                n['fuldt' if dict(d)['message'].endswith('fuldt') else 'start'] += 1
    assert n['fuldt'] > 10 and n['start'] > 5, n
    print(f'Batteriet sidst fuldt i Python = automationen (25 forløb, {n}): OK')


asyncio.run(main())
