# Omskrivningen fase 3: planen i Python (plan.py) = skabelonerne fra 0.9.0 (tests/tvilling/emhass_reserveplan.yaml) på tilfældige
# tilstande: 1) en brugbar plan og reserveplanen, 2) planvalget (rækken for den aktuelle halvtime), 3) den gemte plan (en ny gemmes kun, når
# hele planen er gyldig; ellers beholdes den gamle), 4) den gemte plan overlever en genstart og afviser en dårlig plan. Kør: python tests/test_plan.py
import asyncio, logging, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, beskrivelser, ny_hass, sammenlign, skabeloner
from custom_components.wattlas import plan as PL
from custom_components.wattlas.sensor import HaendelseSensor
from homeassistant import core
from homeassistant.helpers import entity_registry as er, restore_state as rs
from homeassistant.helpers import template as T
from homeassistant.helpers.entity_platform import EntityPlatform
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    alle = skabeloner('emhass_reserveplan')
    gamle = [b for b in PL.SENSORER if b.noegle in alle]  # (gemt plan og planvalg er trigger-skabeloner – prøves nedenfor)
    beskrivelser(gamle, alle)
    rnd = random.Random(11)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        t = dt_util.now().timestamp()
        slot = (t // 1800) * 1800
        raekke = vaelg([slot, -1000, 0, 50], [slot, -1000, 0, 50], [slot - 1800, 1, 2, 3], [slot, 1, 2], [str(int(slot)), 1, 2, 3], [None, 1, 2, 3],
                       {'a': 1, 'b': 2, 'c': 3, 'd': 4}, 'abcd', None, [slot + 0.0, 'x', 'y', 'z'])
        S(PL.PLANVALG, vaelg('Frisk', 'Reserve', 'Frisk', 'Ingen', 'unknown'),
          {'row': raekke, 'generated': vaelg(t - rnd.uniform(-60, 8000), t - 100, str(t - 50), None, 'x', t - 7199, t - 7201)})
        for e in (PL.BRUGBAR, PL.STYRING, PL.KLAR, PL.FRISK, PL.KANAL):
            S(e, vaelg('on', 'on', 'on', 'off', 'unavailable'))

    ens, udfald = sammenlign(hass, alle, gamle, PL.Laeser, tilfaeldig, 2000)
    assert ens > 3500 and all({'True', 'False'} <= udfald[b.noegle] for b in gamle), (ens, udfald)
    print(f'Planens gyldighed i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')

    # trigger-skabelonerne: samme ur på begge sider (begge bruger dt_util.now), tilfældige planer, grænser og forrige tilstand
    from custom_components.wattlas.hjaelpere import HJAELPERE
    tekst = (REPO / 'tests/tvilling/emhass_reserveplan.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:  # 0.9.0's navne → integrationens egne
        tekst = tekst.replace(h.gammel, h.entity_id)
    blokke = {x['sensor'][0]['unique_id']: x for x in yaml.safe_load(tekst)['template'] if 'triggers' in x}
    gemt, valg = (next(b for b in PL.SENSORER if b.noegle == n) for n in ('emhass_gemt_plan', 'emhass_planvalg'))
    for b, blok in ((gemt, blokke['emhass_gemt_plan']), (valg, blokke['emhass_planvalg'])):
        g = blok['sensor'][0]
        assert (b.navn, g.get('icon'), g.get('unit_of_measurement')) == (g['name'], b.ikon, b.enhed), b.noegle
    assert gemt.haendelse == blokke['emhass_gemt_plan']['triggers'][0]['event_type']
    assert valg.minut and valg.hvert == blokke['emhass_planvalg']['triggers'][0]['seconds'] == '/10', 'planvalget regnes hvert 10. sekund'
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]

    def graenser():
        for e, v in ((PL.LADE, vaelg(5000, 8000, 0, 'unknown')), (PL.AFLAD, vaelg(6000, 9000, 0, 'unknown')), (PL.EKSPORT, vaelg(8000, 3000, 'x')),
                     (PL.IMPORT, vaelg(11000, 4000, 'unavailable'))):
            S(e, str(v))

    def plan(start, n):
        if rnd.random() < .5:  # en ren plan (gyldig, når grænserne er kendte og store nok)
            r = lambda f: [[start + i * 1800, f()] for i in range(n)]  # noqa: E731
            return {'p_batt_forecast': r(lambda: round(rnd.uniform(-4000, 5000), 1)), 'p_grid_forecast': r(lambda: round(rnd.uniform(-2500, 3500), 1)),
                    'soc_batt_forecast': r(lambda: round(rnd.uniform(5, 100), 1))}
        tal = lambda lo, hi: vaelg(round(rnd.uniform(lo, hi), 1), rnd.randint(lo, hi), str(rnd.randint(lo, hi)), 'x', None, True)  # noqa: E731
        ts = lambda i: vaelg(start + i * 1800, start + i * 1800, start + i * 1800, start + i * 1800 + 1, str(start + i * 1800))  # noqa: E731
        par = lambda i, v: vaelg([ts(i), v], [ts(i), v], [ts(i), v], [ts(i), v], [ts(i)], 'ab', [ts(i), v, 1])  # noqa: E731
        b = [par(i, vaelg(rnd.uniform(-5000, 6000), 0, tal(-9000, 9000))) for i in range(n)]
        g = [par(i, vaelg(rnd.uniform(-3000, 4000), tal(-9000, 12000))) for i in range(n + vaelg(0, 0, 0, 1))]
        s = [par(i, vaelg(rnd.uniform(5, 100), 50, tal(0, 120))) for i in range(n + vaelg(0, 0, 0, -1))]
        return {'p_batt_forecast': b, 'p_grid_forecast': g, 'soc_batt_forecast': s}

    def render(skabelon, v, parse=True):
        return T.Template(skabelon, hass).async_render(v, parse_result=parse)

    ens, udfald = 0, {}
    for runde in range(3000):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = ur() + timedelta(seconds=rnd.uniform(-86400, 86400))
        t = nu[0].timestamp()
        slot = (t // 1800) * 1800
        graenser()
        # --- den gemte plan: en hændelse mod den forrige tilstand (`this`) ---
        start = vaelg(slot, slot, slot, slot + 1800, slot + 900)
        d = {'time': dt_util.as_local(dt_util.utc_from_timestamp(t - vaelg(1, 5, 30, 59, 61, -5, 3000, 800, 1200, 1700))).isoformat(),
             'input': vaelg({'start_ts': start}, {'start_ts': str(start)}, {}), 'output': plan(start, vaelg(4, 8, 48, 3, 49, rnd.randint(4, 12)))}
        forrige = vaelg({}, {'schema': 1, 'rows': [[int(slot), 100.0, 0.0, 50.0]], 'seneste_afvisning': '2026-11-29T10:00:00+01:00'}, {'schema': 0})
        this = core.State('sensor.emhass_gemt_plan', vaelg('unknown', '2026-11-29T10:00:00+01:00'), forrige)
        v = {'trigger': {'event': {'data': d}}, 'this': this}
        blok = blokke['emhass_gemt_plan']
        v['candidate'] = render(blok['actions'][0]['variables']['candidate'], v)
        tilstand, attr, _ = gemt.beregn(d, PL.Laeser(hass, forrige), None if this.state == 'unknown' else this.state)
        g = blok['sensor'][0]
        assert str(tilstand if tilstand is not None else 'unknown') == render(g['state'], v, False), (runde, d, tilstand, v['candidate'])
        for a, sk in g['attributes'].items():
            assert attr[a] == (render(sk, v) if isinstance(sk, str) else sk), (runde, a, attr[a], render(sk, v) if isinstance(sk, str) else sk)
        udfald.setdefault('gemt', set()).add(v['candidate']['ok'])
        # --- planvalget: den gemte plan som tilstand ---
        if v['candidate']['ok'] or rnd.random() < .5:
            S(PL.GEMT, d['time'], {'schema': vaelg(1, 1, 1, 0, None), 'rows': vaelg(attr['rows'], attr['rows'], [[slot, 100, 0, 50], [slot, 100, 0, 50]], [[slot, 100, 0, 3]], [[slot, 100, 0, 50]], None, 'x')})
        else:
            S(PL.GEMT, vaelg('unknown', 'x', this.state), forrige)
        blok = blokke['emhass_planvalg']
        v = {'selected': render(blok['actions'][0]['variables']['selected'], {})}
        tilstand, attr, ok = valg.beregn(PL.Laeser(hass))
        g = blok['sensor'][0]
        assert ok and tilstand == render(g["state"], v, False), (runde, tilstand, v, hass.states.get(PL.GEMT).attributes)
        for a, sk in g['attributes'].items():
            assert attr[a] == render(sk, v), (runde, a, attr[a], render(sk, v))
        udfald.setdefault('valg', set()).add(tilstand)
        ens += 1
    dt_util.now = ur
    assert udfald == {'gemt': {True, False}, 'valg': {'Frisk', 'Reserve', 'Ingen'}}, udfald
    print(f'Den gemte plan og planvalget i Python = trigger-skabelonerne fra 0.9.0 ({ens} runder): OK')

    # den gemte plan overlever en genstart, en dårlig plan afvises (den gamle står), en god gemmes
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    S(PL.LADE, '8000'); S(PL.AFLAD, '9000'); S(PL.EKSPORT, '8000'); S(PL.IMPORT, '11000')
    slot = int(dt_util.now().timestamp() // 1800 * 1800)
    gammel = [[slot, 500.0, 0.0, 60.0]]
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', 'emhass_gemt_plan', suggested_object_id='emhass_gemt_plan')
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(core.State(PL.GEMT, '2026-11-29T10:00:00+01:00', {
        'schema': 1, 'rows': gammel, 'seneste_afvisning': '', 'maks_alder_timer': 2, 'friendly_name': 'x'}), None, dt_util.utcnow(), post.id)
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities([HaendelseSensor(gemt)]); await hass.async_block_till_done()
    st = hass.states.get(PL.GEMT)
    assert st.state == '2026-11-29T10:00:00+01:00' and st.attributes['rows'] == gammel and st.attributes['schema'] == 1, ('gendannet', st)
    par = lambda v: [[slot + i * 1800, v] for i in range(8)]  # noqa: E731
    nu_ = dt_util.now().isoformat()
    hass.bus.async_fire('emhass_plan_record', {'time': nu_, 'input': {'start_ts': slot}, 'output': {'p_batt_forecast': par(99999), 'p_grid_forecast': par(0),
                                                                                                    'soc_batt_forecast': par(50)}})
    await hass.async_block_till_done()
    st = hass.states.get(PL.GEMT)
    assert st.state == '2026-11-29T10:00:00+01:00' and st.attributes['rows'] == gammel and st.attributes['seneste_afvisning'], ('afvist: den gamle står', st)
    hass.bus.async_fire('emhass_plan_record', {'time': nu_, 'output': None})  # en hændelse, skabelonen ikke kunne regne på: intet ændres
    await hass.async_block_till_done()
    assert hass.states.get(PL.GEMT).attributes['rows'] == gammel
    hass.bus.async_fire('emhass_plan_record', {'time': nu_, 'input': {'start_ts': slot}, 'output': {'p_batt_forecast': par(1000), 'p_grid_forecast': par(0),
                                                                                                    'soc_batt_forecast': par(50)}})
    await hass.async_block_till_done()
    st = hass.states.get(PL.GEMT)
    assert st.state == nu_ and len(st.attributes['rows']) == 8 and st.attributes['rows'][0] == [slot, 1000.0, 0.0, 50.0], ('ny plan gemt', st)
    print('Den gemte plan overlever en genstart, afviser en dårlig plan og gemmer en god: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
