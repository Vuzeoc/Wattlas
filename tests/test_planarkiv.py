# Omskrivningen fase 3: EMHASS' planarkiv og seneste diagnose i Python (diagnose.py, sensor.HaendelseSensor) = trigger-skabelonen fra 0.9.0
# (tests/tvilling/emhass_diagnose.yaml): 1) på tilfældige hændelser, 2) hændelsen opdaterer sensoren, 3) det sidste gendannes efter en genstart.
# Kør: python tests/test_planarkiv.py
import asyncio, logging, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import diagnose as DG
from custom_components.wattlas.sensor import HaendelseSensor
from custom_components.wattlas.strompris import Laeser
from homeassistant import core
from homeassistant.helpers import entity_registry as er, restore_state as rs
from homeassistant.helpers import template as T
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.util import dt as dt_util

E = 'sensor.emhass_planarkiv'


async def main():
    hass = await ny_hass()
    blok = next(b for b in yaml.safe_load((REPO / 'tests/tvilling/emhass_diagnose.yaml').read_text(encoding='utf-8'))['template']
                if 'triggers' in b and b.get('sensor') and b['sensor'][0]['unique_id'] == 'emhass_planarkiv')
    s = blok['sensor'][0]
    b = DG.SENSORER[0]
    assert (b.navn, b.ikon, b.haendelse) == (s['name'], s.get('icon'), blok['triggers'][0]['event_type'])
    rnd = random.Random(23)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    vaerdi = lambda: vaelg({'pv': [1.5, 2], 'soc_init': 0.4, 'start_ts': 1764000000}, [[1764000000, 1200.5]], '15', '1.5', 'x', None, True, 0, [],  # noqa: E731
                           {'max_charge': '100', 'version': 'wattlas-0.1.0'}, ' 7 ', '[1, 2]')
    ens = 0
    for _ in range(3000):
        d = {k: vaerdi() for k in ('input', 'output', 'settings') if rnd.random() < .9}
        if rnd.random() < .9:
            d['time'] = vaelg(dt_util.now().isoformat(), '2030-01-15T12:00:00+01:00', 'x')
        v = {'trigger': {'event': {'data': d}}}
        tilstand, attr, ok = b.beregn(d)
        assert ok and tilstand == T.Template(s['state'], hass).async_render(v, parse_result=False), (d, tilstand)
        for a, sk in s['attributes'].items():
            assert attr[a] == T.Template(sk, hass).async_render(v), (d, a, attr[a], T.Template(sk, hass).async_render(v))
        ens += 1
    print(f'Planarkivet i Python = trigger-skabelonen fra 0.9.0 ({ens} sammenligninger): OK')

    # den seneste diagnose: øjebliksbillede + resumé foran de forrige (`this`), højst 8, gamle hele øjebliksbilleder ryddes væk
    alle = yaml.safe_load((REPO / 'tests/tvilling/emhass_diagnose.yaml').read_text(encoding='utf-8'))['template']
    blok = next(x for x in alle if 'triggers' in x and x.get('sensor') and x['sensor'][0]['unique_id'] == 'emhass_diagnose_seneste')
    g, b2 = blok['sensor'][0], DG.SENSORER[1]
    assert (b2.noegle, b2.navn, b2.ikon, b2.haendelse) == (g['unique_id'], g['name'], g.get('icon'), blok['triggers'][0]['event_type'])
    resume = lambda n: {'time': f'2030-01-2{n % 10}T10:00:00+01:00', 'cause': 'x', 'source': 'Deye', 'plan': 'Frisk', 'control': 'ok', 'alarms': []}  # noqa: E731
    for _ in range(2000):
        snap = {'time': vaelg(dt_util.now().isoformat(), '2030-01-15T12:00:00+01:00'), 'source': vaelg('Deye', 'Huawei', None), 'plan_mode': vaelg('Frisk', 'Ingen'),
                'control_channel': vaelg('ok', 'fejl', 1), 'alarms': vaelg([], ['Mangler plan'], ['a', 'b']), 'raw': vaelg({'x': 1.5}, [1, 2], '7')}
        d = {'snapshot': snap, 'cause': vaelg('planfejl', 'datafejl', 'manuel', 15)}
        forrige = vaelg({}, {'seneste_haendelser': None}, {'seneste_haendelser': [resume(k) for k in range(rnd.randint(0, 10))]},
                        {'seneste_haendelser': [resume(1), {'snapshot': {}, 'time': 'x'}, 'tekst', resume(2)]})
        v = {'trigger': {'event': {'data': d}}, 'this': core.State('sensor.emhass_diagnose_seneste', 'x', forrige)}
        tilstand, attr, ok = b2.beregn(d, Laeser(hass, forrige))
        assert ok and tilstand == T.Template(g['state'], hass).async_render(v, parse_result=False), (d, tilstand)
        for a, sk in g['attributes'].items():
            assert attr[a] == T.Template(sk, hass).async_render(v), (a, attr[a], T.Template(sk, hass).async_render(v))
        ens += 1
    print('Den seneste diagnose i Python = trigger-skabelonen fra 0.9.0 (2000 hændelser): OK')

    # gendannelse efter genstart (som skabelonen: den sidste plan står, til en ny kommer) – og hændelsen opdaterer sensoren
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', 'emhass_planarkiv', suggested_object_id='emhass_planarkiv')
    gemt = {'input': {'pv': [1.0]}, 'output': {'p_batt_forecast': [[1, 2]]}, 'settings': {'minimum_soc': 15}}
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(
        core.State(E, '2030-01-15T12:00:00+01:00', {**gemt, 'friendly_name': 'x', 'restored': True}), None, dt_util.utcnow(), post.id)
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities([HaendelseSensor(b)]); await hass.async_block_till_done()
    st = hass.states.get(E)
    assert st.state == '2030-01-15T12:00:00+01:00' and {k: st.attributes[k] for k in gemt} == gemt, ('den sidste plan gendannes', st)
    assert st.attributes['friendly_name'] == 'EMHASS planarkiv' and 'restored' not in st.attributes, st
    hass.bus.async_fire('emhass_plan_record', {'time': '2030-01-15T13:00:00+01:00', 'input': {'pv': [2.0]}, 'output': {}, 'settings': {}})
    await hass.async_block_till_done()
    st = hass.states.get(E)
    assert st.state == '2030-01-15T13:00:00+01:00' and st.attributes['input'] == {'pv': [2.0]}, ('hændelsen opdaterer', st)
    print('Planarkivet gendannes efter genstart og opdateres af hændelsen: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
