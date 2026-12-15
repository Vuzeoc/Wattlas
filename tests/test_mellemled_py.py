# Omskrivningen fase 7: styrekanalens skrive-mellemled som integrationens entiteter (mellemled_entitet.py) = skabelon-kontakterne og -tallene i
# kanalens YAML (tests/tvilling/kanaler_skriv). Skabelonerne kører side om side (navne med "_y"); samme tilfældige tilstande hos inverteren og
# samme handlinger: tilstand, tilgængelighed, min/maks/trin/enhed og hvert kald til inverteren skal være ens. Kør: python tests/test_mellemled_py.py
import asyncio, copy, logging, random, re
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import mellemled as M, mellemled_entitet as ME
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.setup import async_setup_component


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
KANAL = {'deye_solarman': 'deye', 'deye_parallel': 'deye_parallel', 'deye_esphome': 'deye_esphome', 'sunmate': 'sunmate'}


def dom(u):
    return 'switch' if u.startswith('emhass_netladning') or u in ('wattlas_netladning', 'wattlas_solsalg') else 'number'


async def kanal(mappe, runder):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8'), L_)
    blokke = copy.deepcopy([b for b in d['template'] if set(b) <= {'switch', 'number'}])
    for b in blokke:
        for k in ('switch', 'number'):
            for s in b.get(k) or []:
                s['unique_id'] += '_y'; s['default_entity_id'] += '_y'
    maal = sorted(set(re.findall(r"(?:select|switch|number)\.min_[a-z0-9_]+", str(blokke))))
    hass = await ny_hass()
    S = hass.states.async_set
    assert await async_setup_component(hass, 'template', {'template': blokke})
    data = {'kanal': KANAL[mappe], 'prefix': 'min_sunmate' if mappe == 'sunmate' else 'min_inverter',
            **({'ekstra': {'min_slave': 'min_slave'}} if mappe == 'deye_parallel' else {})}
    ME.kanal_data = lambda h: data
    for dm in ('switch', 'number'):
        plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain=dm, platform_name='wattlas', platform=None,
                              scan_interval=timedelta(seconds=30), entity_namespace=None)
        await plat.async_add_entities(ME.lav(hass, dm))
    await hass.async_block_till_done()
    kald, svarer = [], [True]

    async def tjeneste(call):  # mellemled (begge slags) → deres egen handling; inverterens entiteter → optages (og vises, hvis den svarer)
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        if not e.split('.', 1)[1].startswith('min_'):
            ent = hass.data[DATA_INSTANCES][call.domain].get_entity(e) or next(
                p.entities[e] for p in hass.data['entity_platform']['wattlas'] if e in p.entities)
            await {'turn_on': lambda: ent.async_turn_on(), 'turn_off': lambda: ent.async_turn_off(),
                   'set_value': lambda: ent.async_set_native_value(float(call.data['value']))}[call.service]()
            return
        kald.append((call.domain, call.service, e, {k: v for k, v in call.data.items() if k != 'entity_id'}))
        s = hass.states.get(e)
        if s is not None and svarer[0]:
            S(e, str({'turn_on': 'on', 'turn_off': 'off'}.get(call.service, call.data.get('option', call.data.get('value')))), s.attributes)
    for dm, tj in (('select', 'select_option'), ('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value')):
        hass.services.async_register(dm, tj, tjeneste)
    rnd = random.Random(17)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    n = {'ens': 0, 'utilgængelig': 0, 'handling': 0, 'allerede til': 0}

    def se(u, suf):
        s = hass.states.get(f'{dom(u)}.{u}{suf}')
        if s.state == 'unavailable':
            return ('unavailable',)
        return (s.state, *(round(float(s.attributes[k]), 6) for k in ('min', 'max', 'step') if k in s.attributes), s.attributes.get('unit_of_measurement'))
    for runde in range(runder):
        tilst = {}
        for e in maal:
            dm = e.split('.')[0]
            if rnd.random() < .1:
                tilst[e] = None
                continue
            v = (vaelg('Grid', 'Both', 'Disabled', 'Generator', 'unknown', 'unavailable') if dm == 'select' else
                 vaelg('on', 'off', 'unknown', 'unavailable') if dm == 'switch' else vaelg('3000', '0', '45.5', '8000', 'x', 'unknown', 'unavailable'))
            a = {} if dm != 'number' else {k: x for k, x in (('min', vaelg(0, 10, None)), ('max', vaelg(100, 8000, 12000, None)), ('step', vaelg(1, 5, 100, None)))
                                            if x is not None}
            tilst[e] = (v, a)

        async def gendan():
            for e, x in tilst.items():
                hass.states.async_remove(e)
                if x is not None:
                    S(e, x[0], x[1])
            await hass.async_block_till_done()
        await gendan()
        y, p = {u: se(u, '_y') for u in M.NAVNE}, {u: se(u, '') for u in M.NAVNE}
        assert y == p, (mappe, runde, {u: (y[u], p[u]) for u in M.NAVNE if y[u] != p[u]}, tilst)
        n['utilgængelig'] += sum(v == ('unavailable',) for v in y.values())
        # en handling på et tilfældigt mellemled – på skabelonen og på Python (fra samme tilstand)
        u = rnd.choice(list(M.NAVNE))
        tj, extra = (vaelg('turn_on', 'turn_off'), {}) if dom(u) == 'switch' else ('set_value', {'value': vaelg(0, 5, 45, 3000, 3001, 7999)})
        svarer[0] = rnd.random() < .8
        res = {}
        for suf in ('_y', ''):
            await gendan(); kald.clear()
            hass.data.pop('wattlas_ordrer', None)  # bevidst forskel (1.1.10): en frisk modsat ordre – test_forsinket
            try:
                await hass.services.async_call(dom(u), tj, {'entity_id': f'{dom(u)}.{u}{suf}', **extra}, blocking=True)
                r = 'ok'
            except Exception as e:  # noqa: BLE001 (fx en værdi uden for min/maks: afvises i begge)
                r = type(e).__name__
            await hass.async_block_till_done()
            res[suf] = (r, list(kald), {e: hass.states.get(e).state if hass.states.get(e) else None for e in maal})
        # bevidst forskel (audit 3/12 A4): "til" skrives kun, når inverterens egen entitet ikke allerede står der (reguleringen tænder hvert 30. s);
        # skabelonen skrev hver gang. Tilstanden bagefter er den samme – "fra" og tal er uændrede
        y = res['_y']
        if tj == 'turn_on' and y[1] and all((tilst.get(k[2]) or ('',))[0] == k[3].get('option', 'on') for k in y[1]):
            y = (y[0], [], y[2])
            n['allerede til'] += 1
        assert y == res[''], (mappe, runde, u, tj, extra, res, tilst)
        n['handling'] += bool(res[''][1]); n['ens'] += 1
    await hass.async_stop(force=True)
    assert n['handling'] > runder / 4 and n['utilgængelig'] > 0 and n['allerede til'] > 3, n
    print(f'{mappe}: mellemleddene i Python = skabelonerne ({runder} runder, {n}): OK')


async def main():
    for mappe in KANAL:
        await kanal(mappe, 300)


asyncio.run(main())
