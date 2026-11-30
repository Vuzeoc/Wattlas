# Omskrivningen fase 5: "alle væk siden" i Python (fravaer.py) = automationen wattlas_alle_vaek fra før flytningen (tests/tvilling/wattlas_ferie.yaml).
# To HA'er får samme opstart og samme tilfældige forløb af personer, der kommer, går, bliver ukendte eller forsvinder; hver skrivning til
# input_datetime.wattlas_alle_vaek_siden (nu eller 0) skal være ens, skridt for skridt. Kør: python tests/test_fravaer.py
import asyncio, random
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import fravaer
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_START, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.helpers.template import render_info
from homeassistant.setup import async_setup_component

render_info.DOMAIN_STATES_RATE_LIMIT = 0  # (HA genberegner skabeloner over hele domænet højst 1 gang/s; testens skift kommer hurtigere – Python reagerer straks)

PK = yaml.safe_load((REPO / 'tests/tvilling/wattlas_ferie.yaml').read_text(encoding='utf-8'))
PERSONER = ('person.a', 'person.b', 'person.c')


async def koer(vej, seed):
    rnd = random.Random(seed)
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)
    S = hass.states.async_set
    for p in PERSONER[:rnd.randint(0, 3)]:
        S(p, rnd.choice(('home', 'not_home', 'unknown', 'Arbejde')))
    assert await async_setup_component(hass, 'input_datetime', {'input_datetime': PK['input_datetime']})
    if rnd.random() < .5:
        await hass.services.async_call('input_datetime', 'set_datetime', {'entity_id': fravaer.SIDEN, 'timestamp': 1.9e9}, blocking=True)
    log = []

    @callback
    def spy(ev):
        if ev.data['domain'] == 'input_datetime':
            log.append((len(skridt), 0 if ev.data['service_data']['timestamp'] == 0 else 'nu'))
    skridt = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    if vej == 'yaml':
        assert await async_setup_component(hass, 'automation', {'automation': PK['automation']})
    else:
        fravaer.opret(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_START); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(core.CoreState.running)
    await hass.async_block_till_done()
    for _ in range(40):
        p = rnd.choice(PERSONER)
        if rnd.random() < .1:
            hass.states.async_remove(p)
        else:
            S(p, rnd.choice(('home', 'home', 'not_home', 'not_home', 'unknown', 'unavailable', 'Arbejde')), {'x': rnd.random()} if rnd.random() < .2 else {})
        skridt.append(p)
        await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log


async def main():
    n = {'nu': 0, 0: 0}
    for seed in range(150):
        y, p = await koer('yaml', seed), await koer('python', seed)
        assert y == p, (seed, y, p)
        for _s, v in y:
            n[v] += 1
    assert n['nu'] > 50 and n[0] > 50, n
    print(f'Alle væk siden i Python = automationen (150 forløb, skrivninger {n}): OK')


asyncio.run(main())
