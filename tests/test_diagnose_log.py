# Omskrivningen fase 5: diagnose-loggen i Python (diagnose.opret_log) = automationerne emhass_diagnose_capture og emhass_limit_audit fra før
# flytningen (tests/tvilling/emhass_diagnose.yaml). 1) To HA'er får samme opstart og samme forløb af kilde-skift (også egenskabs-skift, der ikke
# tæller, og forsvundne entiteter) og af batterigrænserne med faste kontekster; hvert kald (diagnosescriptet, systemloggen) skal være ens.
# 2) Fem-minutters-prøven: samme tilfældige tilstande gennem automationen (en udløser med prøvens id) og Python.
# Kør: python tests/test_diagnose_log.py
import asyncio, copy, random
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import diagnose as D


async def _gem(hass, aarsag):  # (gem selv = scriptet emhass_diagnose_log: tests/test_tjenester_diagnose.py)
    await hass.services.async_call('script', 'emhass_diagnose_log', {'cause': aarsag}, blocking=True)
D.gem = _gem
from custom_components.wattlas.hjaelpere import HJAELPERE
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_START, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import Context, callback
from homeassistant.setup import async_setup_component


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
tekst = (REPO / 'tests/tvilling/emhass_diagnose.yaml').read_text(encoding='utf-8')
for h in HJAELPERE:  # (indstillingernes nye navne, som i bygget)
    tekst = tekst.replace(h.gammel, h.entity_id)
AUT = yaml.load(tekst, L_)['automation']
KILDER = tuple(next(a for a in AUT if a['id'] == 'emhass_diagnose_capture')['triggers'][0]['entity_id'])  # (fra automationen, ikke koden)
GRAENSER = tuple(next(a for a in AUT if a['id'] == 'emhass_limit_audit')['triggers'][0]['entity_id'])
UDEN_PROEVE = [{k: v for k, v in a.items() if k != 'triggers'} | {'triggers': [t for t in a['triggers'] if t.get('id') != 'sample']} for a in copy.deepcopy(AUT)]


def spion(hass, log, i):
    @callback
    def spy(ev):
        d = ev.data
        if (d['domain'], d['service']) in (('script', 'emhass_diagnose_log'), ('system_log', 'write')):
            log.append((i[0], d['service'], sorted(d['service_data'].items())))
    for dom, tj in (('script', 'emhass_diagnose_log'), ('system_log', 'write')):
        hass.services.async_register(dom, tj, lambda call: None)
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)


async def skift(vej, seed):
    rnd = random.Random(seed)
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)
    S = hass.states.async_set
    log, i = [], [-1]
    spion(hass, log, i)
    alle = (*KILDER, *GRAENSER)
    for e in alle:
        if rnd.random() < .8:
            S(e, rnd.choice(('on', 'off', '10', 'Deye', 'unavailable')))
    if vej == 'yaml':
        assert await async_setup_component(hass, 'automation', {'automation': UDEN_PROEVE})
    else:
        D.async_track_time_change = lambda *a, **k: (lambda: None)  # (prøven hvert 5. min prøves for sig nedenfor)
        D.opret_log(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_START); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(core.CoreState.running)
    await hass.async_block_till_done()
    for n in range(30):
        i[0] = n
        e = rnd.choice(alle)
        if rnd.random() < .05:
            hass.states.async_remove(e)
        else:
            gl = hass.states.get(e)
            v = rnd.choice(('on', 'off', '10', '16.5', 'Deye', 'unavailable')) if rnd.random() < .7 else (gl.state if gl else 'on')
            S(e, v, {'x': n} if rnd.random() < .3 else {}, context=Context(id=f'k{seed}_{n}', user_id=rnd.choice((None, 'bruger1')),
                                                                         parent_id=rnd.choice((None, 'far'))))
        await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log


async def proeve():
    hass = await ny_hass()
    S = hass.states.async_set
    assert await async_setup_component(hass, 'automation', {'automation': [UDEN_PROEVE[0] | {'triggers': [{'trigger': 'event', 'event_type': 'wattlas_proeve', 'id': 'sample'}]}]})
    await hass.async_block_till_done()
    log, i = [], [0]
    spion(hass, log, i)
    rnd = random.Random(2)
    n = {'logget': 0, 'intet': 0}
    for runde in range(800):
        S('switch.emhass_styring_aktiv', rnd.choice(('on', 'on', 'off')))
        for e in KILDER:
            S(e, rnd.choice(('off', 'off', 'off', 'off', 'on', 'unavailable')) if e != 'binary_sensor.emhass_ui_data_frisk' else rnd.choice(('on', 'on', 'on', 'off')))
        res = {}
        for vej in ('yaml', 'python'):
            log.clear()
            if vej == 'yaml':
                hass.bus.async_fire('wattlas_proeve')  # (som prøvens tidsudløser, id "sample")
            else:
                await D.diagnose_proeve(hass)
            await hass.async_block_till_done()
            res[vej] = list(log)
        assert res['yaml'] == res['python'], (runde, res)
        n['logget' if res['yaml'] else 'intet'] += 1
    assert n['logget'] > 100 and n['intet'] > 100, n
    await hass.async_stop(force=True)
    return n


async def main():
    n = {'emhass_diagnose_log': 0, 'write': 0}
    for seed in range(120):
        y, p = await skift('yaml', seed), await skift('python', seed)
        assert y == p, (seed, [x for x in y if x not in p][:2], [x for x in p if x not in y][:2])
        for _i, tj, _d in y:
            n[tj] += 1
    assert all(v > 100 for v in n.values()), n
    print(f'Diagnose-loggen i Python = automationerne (120 forløb, kald {n}; prøven {await proeve()}): OK')


asyncio.run(main())
