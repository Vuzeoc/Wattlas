# Omskrivningen fase 3: tidsreglerne og ferien i Python (regler.py) = skabelonerne fra 0.9.0 (tests/tvilling/wattlas_styring.yaml og
# wattlas_ferie.yaml) på tilfældige tilstande: regler over midnat, dage, tal og navne; personer hjemme/ude siden, ferieperioder og den
# huskede udelukkelse (skabelonens `this`). Kør: python tests/test_regler.py
import asyncio, random, time
from datetime import timedelta
from tvillingtest import REPO, beskrivelser, ny_hass, sammenlign, skabeloner
from custom_components.wattlas import regler as RG
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    alle = skabeloner('wattlas_styring', 'wattlas_ferie')
    beregnede = [b for b in RG.SENSORER if not b.haendelse]  # (reglernes lager prøves for sig nedenfor)
    beskrivelser(beregnede, alle)
    rnd = random.Random(17)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    # alle ugedage og tider (begge sider bruger dt_util.now): med det rigtige ur fangedes en fejl i "weekend" kun om lørdagen
    ur, forskyd = dt_util.now, [0.0]
    dt_util.now = lambda tz=None: ur(tz) + timedelta(seconds=forskyd[0])

    def kl():
        return vaelg(f'{rnd.randint(0, 23):02d}:{vaelg(0, 15, 30, 45):02d}', dt_util.now().strftime('%H:%M'), '00:00', '24:00', 7, None, '7:00')

    def regel():
        return vaelg({'aktiv': vaelg(True, True, False, 1, 'ja'), 'type': vaelg('lad', 'gem', 'brug', 'ingen_netladning', 'solsalg_stop', 'x'),
                      'dage': vaelg('alle', 'hverdage', 'fridage', 'weekend', 'x'), 'fra': kl(), 'til': kl(),
                      **({'soc': vaelg(50, '90', 150, 5, 'x', 80.6, None)} if rnd.random() < .8 else {}),
                      **({'navn': vaelg('Nat', '12', '1.5', 'True', '', 'Morgen lad', 7, None)} if rnd.random() < .8 else {})}, 'x', None, {'aktiv': True})

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        forskyd[0] = rnd.randint(0, 6) * 86400 + rnd.uniform(-43200, 43200)
        S(RG.REGLER, '1', {'regler': vaelg([regel() for _ in range(rnd.randint(0, 5))], None, 'x')})
        S(RG.ARBEJDSDAG, vaelg('on', 'off', 'unavailable'))
        t = time.time()
        for i in range(rnd.randint(0, 3)):
            S(f'person.p{i}', vaelg('home', 'not_home', 'arbejde', 'unknown', 'unavailable'), {}, timestamp=t - rnd.uniform(0, 3 * 86400))
        fra = t + rnd.uniform(-5, 5) * 86400
        til = fra + vaelg(rnd.uniform(0, 10), -1, 0) * 86400
        S(RG.FRA, 'x', {'timestamp': vaelg(fra, fra, None, 'x', 0)}); S(RG.TIL, 'x', {'timestamp': vaelg(til, til, None, 0)})
        S(RG.FERIE, vaelg('on', 'off')); S(RG.INGEN, vaelg('on', 'on', 'off'))
        S(RG.SIDEN, 'x', {'timestamp': vaelg(t - rnd.uniform(0, 3 * 86400), 0, None, t + 100)})
        S(RG.FERIE_EID, 'off', vaelg({}, {'udeluk_fra': fra - 86400, 'udeluk_til': t - rnd.uniform(0, 12) * 86400}, {'udeluk_fra': None, 'udeluk_til': None},
                                     {'udeluk_til': 'x'}))

    # skabelonens `this` er dens egen nuværende tilstand
    this = lambda b: {'this': hass.states.get(RG.FERIE_EID)} if b.noegle == 'wattlas_ferie' else {}  # noqa: E731
    ens, udfald = sammenlign(hass, alle, beregnede, RG.Laeser, tilfaeldig, 3000, this)
    assert ens > 5500 and len(udfald['wattlas_aktiv_regel']) >= 4 and {'True', 'False'} <= udfald['wattlas_ferie'], (ens, udfald)
    dt_util.now = ur
    print(f'Tidsreglerne og ferien i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')

    # efter en genstart husker ferien den sidste udelukkelse (skabelonen gendanner egenskaberne, før den regner – `this`)
    from datetime import timedelta as _td
    from homeassistant import core as _core
    from homeassistant.helpers import entity_registry as er, restore_state as rs
    from homeassistant.helpers.entity_platform import EntityPlatform
    from custom_components.wattlas.binary_sensor import BinaerSensor
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    t = time.time()
    S(RG.FRA, 'x', {'timestamp': t + 5 * 86400}); S(RG.TIL, 'x', {'timestamp': t + 9 * 86400}); S(RG.FERIE, 'off'); S(RG.INGEN, 'off')  # næste ferie er skrevet ind
    reg = er.async_get(hass)
    post = reg.async_get_or_create('binary_sensor', 'wattlas', 'wattlas_ferie', suggested_object_id='wattlas_ferie')
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(
        _core.State(RG.FERIE_EID, 'off', {'udeluk_fra': t - 5 * 86400, 'udeluk_til': t - 3 * 86400, 'friendly_name': 'x'}), None, dt_util.utcnow(), post.id)
    plat = EntityPlatform(hass=hass, logger=__import__('logging').getLogger('test'), domain='binary_sensor', platform_name='wattlas', platform=None,
                          scan_interval=_td(seconds=30), entity_namespace=None)
    await plat.async_add_entities([BinaerSensor(next(b for b in RG.SENSORER if b.noegle == 'wattlas_ferie'))]); await hass.async_block_till_done()
    a = hass.states.get(RG.FERIE_EID).attributes
    assert (a['udeluk_fra'], a['udeluk_til']) == (t - 5 * 86400, t - 3 * 86400), ('udelukkelsen huskes efter genstart', a)
    assert a['friendly_name'] == 'Wattlas ferie', a
    print('Ferien husker udelukkelsen efter en genstart (som skabelonen): OK')

    # reglernes lager (hændelsen wattlas_regler_gem fra kortet) = trigger-skabelonen fra 0.9.0, og reglerne overlever en genstart
    import yaml
    from homeassistant.helpers import template as T
    from custom_components.wattlas.sensor import HaendelseSensor
    tekst = (REPO / 'tests/tvilling/wattlas_styring.yaml').read_text(encoding='utf-8')
    blok = next(x for x in yaml.safe_load(tekst)['template'] if 'triggers' in x and x.get('sensor') and x['sensor'][0]['unique_id'] == 'wattlas_regler')
    g, b = blok['sensor'][0], next(x for x in RG.SENSORER if x.haendelse)
    assert (b.noegle, b.navn, b.ikon, b.haendelse) == (g['unique_id'], g['name'], g.get('icon'), blok['triggers'][0]['event_type'])
    for n in range(2000):
        d = vaelg({'regler': [regel() for _ in range(rnd.randint(0, 11))]}, {'regler': 'x'}, {'regler': None}, {}, {'regler': {'a': 1}}, {'regler': []})
        v = {'trigger': {'event': {'data': d}}}
        tilstand, attr, ok = b.beregn(d)
        assert ok and str(tilstand) == T.Template(g['state'], hass).async_render(v, parse_result=False), (d, tilstand)
        assert attr['regler'] == T.Template(g['attributes']['regler'], hass).async_render(v), (d, attr)
    print('Reglernes lager i Python = trigger-skabelonen fra 0.9.0 (2000 hændelser): OK')
    gemt = [{'aktiv': True, 'type': 'lad', 'dage': 'alle', 'fra': '01:00', 'til': '05:00', 'soc': 80, 'navn': 'Nat'}]
    post = reg.async_get_or_create('sensor', 'wattlas', 'wattlas_regler', suggested_object_id='wattlas_regler')
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(
        _core.State('sensor.wattlas_regler', '1', {'regler': gemt, 'friendly_name': 'x', 'icon': 'mdi:x'}), None, dt_util.utcnow(), post.id)
    p2 = EntityPlatform(hass=hass, logger=__import__('logging').getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                        scan_interval=_td(seconds=30), entity_namespace=None)
    await p2.async_add_entities([HaendelseSensor(b)]); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_regler')
    assert st.state == '1' and st.attributes['regler'] == gemt and st.attributes['icon'] == 'mdi:calendar-clock', ('reglerne overlever en genstart', st)
    hass.bus.async_fire('wattlas_regler_gem', {'regler': gemt * 10}); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_regler')
    assert st.state == '8' and len(st.attributes['regler']) == 8, ('kortet gemmer, højst 8', st)
    print('Reglerne overlever en genstart, og kortet gemmer nye (højst 8): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
