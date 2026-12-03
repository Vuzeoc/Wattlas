# Omskrivningen fase 5: påmindelsen om nettarifferne i Python (tariffer.paamindelse) = automationen wattlas_tarif_paamindelse fra før
# flytningen (tests/tvilling/wattlas_indstillinger.yaml). Samme frosne tid (skiftedage og andre dage) og tidspunkt for den sidste hentning
# (også tom/ugyldig) køres gennem begge; beskeden skal være ens. Kør: python tests/test_tarif_paamindelse.py
import asyncio, random
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import tariffer as TF
HENTET_G = 'input_text.wattlas_tarif_hentet'  # (fase 8: facit læser den gamle hjælper – Python gennem aliaset)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
AUT = next(a for a in yaml.load((REPO / 'tests/tvilling/wattlas_indstillinger.yaml').read_text(encoding='utf-8'), L_)['automation']
           if a['id'] == 'wattlas_tarif_paamindelse')


async def main():
    hass = await ny_hass()
    assert await async_setup_component(hass, 'automation', {'automation': [{k: v for k, v in AUT.items() if k != 'triggers'}
                                                                           | {'triggers': [{'trigger': 'event', 'event_type': 'wattlas_test_aldrig'}]}]})
    await hass.async_block_till_done()
    aid = next(e for e in hass.states.async_entity_ids('automation'))
    kald = []

    @callback
    def spy(ev):
        if ev.data['domain'] in ('script', 'wattlas'):  # (YAML: script.wattlas_besked, Python: wattlas.besked)
            kald.append({**ev.data['service_data'], '_t': f"{ev.data['domain']}.{ev.data['service']}"})
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.services.async_register('script', 'wattlas_besked', lambda call: None); hass.services.async_register('wattlas', 'besked', lambda call: None)
    rnd = random.Random(3)
    ur = dt_util.now
    nu = [ur()]
    dt_util.now = lambda tz=None: nu[0]
    n = {'sendt': 0, 'intet': 0}
    for runde in range(600):
        m, d = rnd.choice(((1, 1), (4, 1), (10, 1), (4, 2), (7, 1), (10, 31)))
        nu[0] = datetime(2030, m, d, 9, 0, tzinfo=dt_util.get_default_time_zone())
        hentet = rnd.choice((None, 1, 2, 3.5, 10))
        hass.states.async_set(HENTET_G, rnd.choice(('', 'unknown', 'x')) if hentet is None else (nu[0] - timedelta(days=hentet)).isoformat())
        res = {}
        for vej in ('yaml', 'python'):
            kald.clear()
            if vej == 'yaml':
                await hass.services.async_call('automation', 'trigger', {'entity_id': aid, 'skip_condition': False}, blocking=True)
            else:
                await TF.paamindelse(hass)
            await hass.async_block_till_done()
            res[vej] = [{**k, '_t': 'wattlas.besked'} if vej == 'yaml' and k['_t'] == 'script.wattlas_besked' else k for k in kald]  # (Python skal kalde tjenesten)
        assert res['yaml'] == res['python'], (runde, nu[0], hass.states.get(HENTET_G).state, res)
        n['sendt' if res['yaml'] else 'intet'] += 1
    dt_util.now = ur
    assert n['sendt'] > 50 and n['intet'] > 50, n
    print(f'Påmindelsen om nettarifferne i Python = automationen (600 runder, {n}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
