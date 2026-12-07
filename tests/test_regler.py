# Omskrivningen fase 3: tidsreglerne og ferien i Python (regler.py) = skabelonerne fra 0.9.0 (tests/tvilling/wattlas_styring.yaml og
# wattlas_ferie.yaml) på tilfældige tilstande: regler over midnat, dage, tal og navne; personer hjemme/ude siden, ferieperioder og den
# huskede udelukkelse (skabelonens `this`). Kør: python tests/test_regler.py
import asyncio, random, time
from datetime import datetime, timedelta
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

    # 1.1.1 engangsregel: kun fra start til slut (epoch s, slut ikke med), derefter aldrig; ugyldig = aldrig (aldrig "altid" via standardværdierne)
    t0 = 1_900_000_000.0  # (en tirsdag)
    ur = dt_util.now
    fast = [t0]
    dt_util.now = lambda tz=None: datetime.fromtimestamp(fast[0], dt_util.get_default_time_zone())
    gentag = {'aktiv': True, 'type': 'gem', 'dage': 'alle', 'fra': '00:00', 'til': '00:00', 'navn': 'Altid gem'}
    en = {'aktiv': True, 'type': 'lad', 'start': t0 + 3 * 3600, 'slut': t0 + 5 * 3600, 'soc': 90, 'navn': 'Lad om 3 t i 2 t'}

    def aktiv(regler, dt=0.0):
        fast[0] = t0 + dt
        S(RG.REGLER, '1', {'regler': regler})
        t, a, _ = RG.aktiv_regel(RG.Laeser(hass))
        return t, a['soc'] if t != 'ingen' else None
    assert aktiv([en]) == ('ingen', None) and aktiv([en], 3 * 3600 - 1) == ('ingen', None), 'før start'
    assert aktiv([en], 3 * 3600) == ('lad', 90) and aktiv([en], 5 * 3600 - 1) == ('lad', 90), 'inden for'
    assert aktiv([en], 5 * 3600) == ('ingen', None) and aktiv([en], 30 * 86400) == ('ingen', None), 'ved og efter slut: aldrig mere'
    assert aktiv([en, gentag], 4 * 3600)[0] == 'lad' and aktiv([en, gentag], 6 * 3600)[0] == 'gem', 'først øverst; bagefter den faste regel'
    assert aktiv([{**en, 'aktiv': False}], 4 * 3600)[0] == 'ingen', 'slået fra'
    flere = {**en, 'slut': t0 + 3 * 86400}
    assert aktiv([flere], 2 * 86400)[0] == 'lad', 'over flere døgn (dage/fra/til gælder ikke)'
    for daarlig in ({'slut': None}, {'slut': 'x'}, {'start': None}, {'slut': en['start']}, {'slut': en['start'] - 1}, {'start': 0},
                    {'slut': float('inf')}, {'slut': float('nan')}):
        r = {**en, **daarlig}
        assert all(aktiv([r], dt)[0] == 'ingen' for dt in (0, 4 * 3600, 2 * 86400, 30 * 86400)), ('ugyldig engangsregel = aldrig', daarlig)
    r = {k: v for k, v in en.items() if k != 'slut'}
    assert all(aktiv([r], dt)[0] == 'ingen' for dt in (0, 4 * 3600, 30 * 86400)), 'uden slut = aldrig'
    # 1.1.2 "sælg batteriet": gælder kun med *Må sælge fra batteriet* til og en kanal, der kan – ellers som slået fra (den næste regel gælder)
    from custom_components.wattlas import batterisalg as BSALG
    saelg, tilladt = {**en, 'type': 'saelg', 'soc': 40}, BSALG.tilladt
    try:
        BSALG.tilladt = lambda L: True
        S('sensor.emhass_m_battery_soc', '45'); S('number.wattlas_reserve', '15')
        assert aktiv([saelg, gentag], 4 * 3600) == ('saelg', 40), 'sælg batteriet: tilladt'
        BSALG.tilladt = lambda L: False
        assert aktiv([saelg, gentag], 4 * 3600)[0] == 'gem' and aktiv([saelg], 4 * 3600)[0] == 'ingen', 'ikke tilladt: som slået fra'
        # review 1.1.2 fund 3: under sit mål eller reserven (ukendt = ikke ved målet) gælder den næste regel. Valgt efter Fable-reviewet
        # (beslutning A): findes der ingen anden regel, gælder reglen selv og holder batteriet (reguler.beslut) til sit tidsrum slutter –
        # før gjaldt planen, som kunne lade fra nettet under målet og slippe igen ved målet
        BSALG.tilladt = lambda L: True
        senere = {**en, 'type': 'saelg', 'soc': 60, 'navn': 'Senere sælg', 'start': en['start'] + 3600}
        for soc, res in (('35', '15'), ('45', '50'), ('unknown', '15'), ('45', 'unknown')):
            S('sensor.emhass_m_battery_soc', soc); S('number.wattlas_reserve', res)
            assert aktiv([saelg, gentag], 4 * 3600)[0] == 'gem', ('under målet: den næste regel', soc, res)
            assert aktiv([saelg], 4 * 3600) == ('saelg', 40), ('under målet uden anden regel: reglen selv (holder batteriet)', soc, res)
            assert aktiv([saelg, senere], 4 * 3600 + 1800) == ('saelg', 40), ('to sælg-regler under målet: den første holder', soc, res)
            assert aktiv([saelg], 3 * 3600 - 1)[0] == 'ingen' and aktiv([saelg], 5 * 3600)[0] == 'ingen', ('… kun i reglens tidsrum', soc, res)
        BSALG.tilladt = lambda L: False
        assert aktiv([saelg], 4 * 3600)[0] == 'ingen', 'ikke tilladt og under målet: holder ikke'
        BSALG.tilladt = lambda L: True
        S('sensor.emhass_m_battery_soc', '40'); S('number.wattlas_reserve', '15')
        assert aktiv([saelg, gentag], 4 * 3600)[0] == 'saelg', 'ved målet: reglen gælder'
        # audit 7/12 fund 2: et sælg-mål uden for 20–100 (tomt felt = 0, 5, 150, tekst) gælder ikke – klemt til 20 solgte det mest;
        # "lad" klemmes stadig (20 er dér det forsigtige), og et manglende mål er 80 som før
        S('sensor.emhass_m_battery_soc', '90')
        for x in (0, 5, 19, 101, 150, 'x', None):
            assert aktiv([{**saelg, 'soc': x}, gentag], 4 * 3600)[0] == 'gem', ('sælg-mål uden for 20–100: gælder ikke', x)
        assert aktiv([{**saelg, 'soc': 20}], 4 * 3600) == ('saelg', 20), 'mål 20 gælder'
        assert aktiv([{k: v for k, v in saelg.items() if k != 'soc'}], 4 * 3600) == ('saelg', 80), 'uden mål: 80'
        assert aktiv([{**en, 'soc': 0}], 4 * 3600) == ('lad', 20), 'lad-reglen klemmes stadig'
        kilder = next(b for b in RG.SENSORER if b.noegle == 'wattlas_aktiv_regel').kilder
        assert {'sensor.emhass_m_battery_soc', 'number.wattlas_reserve'} <= set(kilder), ('SOC og reserve genberegner reglen straks', kilder)
    finally:
        BSALG.tilladt = tilladt
    print('Regel "sælg batteriet": kun med indstillingen og en kanal, der kan: OK')
    dt_util.now = ur
    import time as _t
    udl, kom = {**en, 'start': _t.time() - 7200, 'slut': _t.time() - 60}, {**en, 'start': _t.time() + 3600, 'slut': _t.time() + 7200}
    hass.bus.async_fire('wattlas_regler_gem', {'regler': [udl, kom, gentag]}); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_regler')
    assert st.state == '2' and st.attributes['regler'] == [kom, gentag], ('den udløbne engangsregel fjernes, når reglerne gemmes', st)
    print('Engangsregel (fra/til dato og tid): kun i tidsrummet, aldrig bagefter, ugyldig = aldrig, fjernes ved næste gem: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
