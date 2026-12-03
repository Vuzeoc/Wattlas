# Omskrivningen fase 5: bogføringen af gårsdagens besparelse i Python (okonomi.bogfoer) = automationen solcelle_bogfoer_sparet fra før
# flytningen (tests/tvilling/energi_okonomi.yaml). Samme tilfældige regnskab (også mangelfuldt: tekst i stedet for tal, manglende felter,
# forkert dato), bogført total og dato køres gennem begge; skrivningerne (ny total og dato) skal være ens. Kør: python tests/test_bogfoering.py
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
PK = yaml.load((REPO / 'tests/tvilling/energi_okonomi.yaml').read_text(encoding='utf-8'), L_)
AUT = next(a for a in PK['automation'] if a['id'] == 'solcelle_bogfoer_sparet')


from custom_components.wattlas.hjaelpere import DRIFT_GAMMEL  # noqa: E402
G_BOG, G_DATO = DRIFT_GAMMEL[OK.BOGFOERT], DRIFT_GAMMEL[OK.BOGFOERT_DATO]  # (fase 8: facit læser de gamle hjælpere – Python gennem aliaset)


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
        if ev.data['domain'] in ('input_number', 'input_datetime'):
            d = dict(ev.data['service_data']); e = d['entity_id']; d['entity_id'] = e[0] if isinstance(e, list) else e  # (YAML giver en liste)
            kald.append((ev.data['service'], sorted(d.items())))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    for dom, tj in (('input_number', 'set_value'), ('input_datetime', 'set_datetime')):
        hass.services.async_register(dom, tj, lambda call: None)
    rnd = random.Random(5)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    n = {'bogført': 0, 'intet': 0}
    for runde in range(3000):
        nu[0] = ur() + timedelta(hours=rnd.randint(0, 48))
        i_gaar = str(nu[0].date() - timedelta(days=1))
        y = {}
        for k, val in (('date', v(i_gaar, i_gaar, i_gaar, str(nu[0].date()), '2001-01-01', 7)), ('coverage', v(1, 0.5, 0, '1', None)),
                       ('base', v(40.25, 12, '3', None)), ('actual', v(10.5, 0, -3.125, None)), ('stock_end', v(2.5, '1.5', None, 'x')),
                       ('stock_start', v(1, None, 'y'))):
            if rnd.random() < .85:
                y[k] = val
        god = rnd.random() < .4
        if god:  # gyldige runder (så bogføringen og beløbet prøves)
            y = {'date': i_gaar, 'coverage': v(1, 0.5), 'base': v(40.25, 12, 3.335), 'actual': v(10.5, 0, -3.125)} | (
                {'stock_end': v(2.5, '1.5', None), 'stock_start': v(1, None)} if rnd.random() < .7 else {})
        regnskab = v({'yesterday': y}, {'yesterday': y, 'day': i_gaar}, {'yesterday': None}, {}, [], 'x', None)
        regnskab = {'yesterday': y} if god else regnskab
        S(OK.REGNSKAB, 'ok', {'regnskab': regnskab} if regnskab is not None else {})
        S(G_BOG, v('1234.5', '0', '-20.75', '99.995', 'unknown', 'unavailable'))
        S(G_DATO, v('2001-01-01', str(nu[0].date() - timedelta(days=2))) if god else v('2001-01-01', str(nu[0].date() - timedelta(days=2)), i_gaar, 'unknown', '2099-01-01'))
        res = {}
        for vej in ('yaml', 'python'):
            kald.clear()
            if vej == 'yaml':
                await hass.services.async_call('automation', 'trigger', {'entity_id': aid, 'skip_condition': False}, blocking=True)
            else:
                await OK.bogfoer(hass)
            await hass.async_block_till_done()
            res[vej] = list(kald)
        assert res['yaml'] == res['python'], (runde, res, regnskab, hass.states.get(G_BOG).state, hass.states.get(G_DATO).state)
        n['bogført' if res['yaml'] else 'intet'] += 1
    dt_util.now = ur
    assert n['bogført'] > 300 and n['intet'] > 100, n
    print(f'Bogføringen i Python = automationen (3000 runder, {n}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
