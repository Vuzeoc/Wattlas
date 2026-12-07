# Omskrivningen fase 5: ugerapporten i Python (okonomi.ugerapport) = automationen energi_ugerapport fra før flytningen
# (tests/tvilling/energi_okonomi.yaml). Samme frosne tid (alle ugedage), dagslog (dage i og uden for ugen, i dag, uafgjort dyreste dag),
# regnskab (også mangelfuldt) og tilbagebetaling køres gennem begge; beskeden (titel, tekst, data) skal være ens. Kør: python tests/test_ugerapport.py
import asyncio, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import okonomi as OK
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
AUT = next(a for a in yaml.load((REPO / 'tests/tvilling/energi_okonomi.yaml').read_text(encoding='utf-8'), L_)['automation'] if a['id'] == 'energi_ugerapport')


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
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
    gemt = []
    hass.bus.async_listen(OK.UGE_HAENDELSE, callback(lambda ev: gemt.append(dict(ev.data))))
    hass.services.async_register('script', 'wattlas_besked', lambda call: None); hass.services.async_register('wattlas', 'besked', lambda call: None)
    rnd = random.Random(11)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    base = ur().replace(year=2026, month=11, day=2, hour=18, minute=0, second=0, microsecond=0)  # fast start: tællingerne må ikke afhænge af dags dato
    dt_util.now = lambda tz=None: nu[0]
    n = {'sendt': 0, 'intet': 0, 'pct': 0}
    for runde in range(1500):
        nu[0] = base + timedelta(days=rnd.randint(0, 13), hours=rnd.randint(-3, 3))
        dage = [{'d': str(nu[0].date() - timedelta(days=k)), 'sparet': v(12.4, 0, -3.5, 7), 'koeb': v(4.5, 9.25, 9.25, 0, 30.5), 'pv': v(10.2, 0, 33.6)}
                for k in rnd.sample(range(0, 12), rnd.randint(0, 9))]
        S('sensor.energi_dagslog', '1', {'dage': dage} if rnd.random() < .9 else {})
        S(OK.REGNSKAB, 'ok', {'regnskab': v({'current': {'import_cost': v(3.75, '2.5', None, 'x')}}, {'current': {'import_cost': 6.5}}, {'current': {'import_cost': 1.25}}, {'current': None}, {}, None, 'x', {'current': 'x'})})
        S('sensor.solcelle_sparet_i_dag', v('5.5', '0', 'unknown')); S('sensor.wattlas_i_dag_produktion', v('20.5', 'unavailable'))
        S('sensor.solcelle_tilbagebetaling', v('2030-01-01', 'unknown', 'unavailable'), {'tjent_hjem_pct': v(41.5, 12, None, '30', True)})
        res = {}
        for vej in ('yaml', 'python'):
            kald.clear()
            if vej == 'yaml':
                await hass.services.async_call('automation', 'trigger', {'entity_id': aid, 'skip_condition': False}, blocking=True)
            else:
                gemt.clear()
                await OK.ugerapport(hass)
            await hass.async_block_till_done()
            res[vej] = [{**k, '_t': 'wattlas.besked'} if vej == 'yaml' and k['_t'] == 'script.wattlas_besked' else k for k in kald]  # (Python skal kalde tjenesten)
        # 1.1.3 (bevidst forskel): fast besked-id, og rapporten gemmes (hændelsen → sensor.wattlas_ugerapport) præcis når den sendes, med samme tekst
        assert all(k.pop('notification_id') == OK.UGE_ID for k in res['python']), res['python']
        assert [g['tekst'] for g in gemt] == [k['message'] for k in res['python']], (gemt, res['python'])
        assert res['yaml'] == res['python'], (runde, res)
        n['sendt' if res['yaml'] else 'intet'] += 1
        n['pct'] += bool(res['yaml']) and 'tjent hjem' in res['yaml'][0]['message']
    dt_util.now = ur
    # sensoren: hændelsen → tilstand = søndagens dato + felterne; en hændelse uden et felt ændrer intet; fast id → persistent_notification
    d = {'fra': '2030-03-04', 'til': '2030-03-10', 'tekst': 'x', 'pv_kwh': 1, 'sparet_kr': 2, 'koeb_kr': 3, 'dyreste_dag': 'mandag', 'dyreste_kr': 4}
    assert OK.ugerapport_gemt(d, None) == ('2030-03-10', d, True)
    try:
        OK.ugerapport_gemt({k: v for k, v in d.items() if k != 'tekst'}, None); raise AssertionError('manglende felt skal fejle (= intet ændres)')
    except KeyError:
        pass
    from custom_components.wattlas import indstilling, tjenester
    assert 'sensor.wattlas_ugerapport' in indstilling.SENSORER_GEMT  # (overlever 7 dage uden Wattlas, som dagsloggen)
    pn = []
    hass.services.async_register('persistent_notification', 'create', lambda call: pn.append(dict(call.data)))
    await tjenester.besked(hass, 'T', 'M', None, 'wattlas_ugerapport'); await tjenester.besked(hass, 'T', 'M')
    assert pn == [{'title': 'T', 'message': 'M', 'notification_id': 'wattlas_ugerapport'}, {'title': 'T', 'message': 'M'}], pn
    assert n['sendt'] > 100 and n['intet'] > 100 and n['pct'] > 30, n
    print(f'Ugerapporten i Python = automationen (1500 runder, {n}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
