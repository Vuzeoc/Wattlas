# Omskrivningen fase 3: styringens inddata i Python (inddata.py) = skabelonerne fra 0.9.0 (tests/tvilling/wattlas_elbil.yaml,
# wattlas_forbruger.yaml, wattlas_styring.yaml, emhass_fuldladning.yaml): 1) beregningen på tilfældige tilstande, 2) "kun fra elnettet"s
# forsinkelse (15 s/5 min) mod HA's egen skabelon. Kør: python tests/test_inddata.py
import asyncio, dataclasses, logging, pathlib, random, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import timedelta
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import template as T
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import inddata as ID  # noqa: E402
BER = [b for b in ID.SENSORER if not b.haendelse]  # (skyggen er en trigger-skabelon: skygge() nedenfor)
from custom_components.wattlas.binary_sensor import BinaerSensor  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


async def ny_hass():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    return hass


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    alle = {}
    for f in ('wattlas_elbil', 'wattlas_forbruger', 'wattlas_styring', 'emhass_fuldladning'):
        tekst = (REPO / f'tests/tvilling/{f}.yaml').read_text(encoding='utf-8')
        for h in HJAELPERE:
            tekst = tekst.replace(h.gammel, h.entity_id)
        for gl, ny in (('input_number', 'number'), ('input_boolean', 'switch'), ('input_text', 'text')):  # sammensatte navne (forbruger ~ i ~)
            tekst = tekst.replace(f"'{gl}.wattlas_forbruger' ~", f"'{ny}.wattlas_forbruger' ~")
        alle |= {s['unique_id']: (k, s) for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor')
                 for s in (b.get(k) or [])}
    sek = lambda d: (d or {}).get('seconds', 0) + 60 * (d or {}).get('minutes', 0)  # noqa: E731
    for b in BER:
        k, g = alle[b.noegle]
        assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.state_class, b.til_s, b.fra_s) == (
            k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), g.get('state_class'),
            sek(g.get('delay_on')), sek(g.get('delay_off'))), b.noegle
        assert b.minut == ('now()' in g['state']), b.noegle
    rnd = random.Random(7)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    TAL = lambda *x: str(vaelg(*x, 'unknown', 'unavailable'))  # noqa: E731

    def tid():
        t = dt_util.now() + timedelta(minutes=rnd.randint(-120, 120))
        return vaelg(t.strftime('%Y-%m-%d %H:%M:%S'), t.isoformat(), 'unknown', '', 'x')

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        S(ID.ELBIL, vaelg('sensor.bil', 'sensor.bil', 'sensor.bil_kw', '', 'unknown', 'switch.bil'))
        S('sensor.bil', TAL(round(rnd.uniform(-11000, 11000)), 0, 300), vaelg({'unit_of_measurement': 'W'}, {'unit_of_measurement': 'W'}, {}, {'unit_of_measurement': 'A'}))
        S('sensor.bil_kw', TAL(round(rnd.uniform(-11, 11), 2), 0), {'unit_of_measurement': vaelg('kW', 'W')})
        S('switch.bil', 'on')
        S(ID.LOAD, TAL(round(rnd.uniform(0, 15000)), 200))
        S(ID.HOLD, vaelg('on', 'off', 'unavailable'))
        S(ID.EFFEKT, TAL(round(rnd.uniform(0, 11000)), 500, 501))
        for i in (1, 2, 3):
            eff, aktiv, ent = ID._forbruger(i)
            S(eff, TAL(round(rnd.uniform(0, 4000)), 1500)); S(aktiv, vaelg('on', 'on', 'off', 'unavailable'))
            S(ent, vaelg(f'switch.f{i}', f'switch.f{i}', 'unknown', '')); S(f'switch.f{i}', vaelg('on', 'on', 'off'))
        S(ID.TS, vaelg('ingen', 'lad', 'brug', 'gem', 'unknown')); S(ID.TS_TIL, tid()); S(ID.TS_SOC, TAL(80, 75.0, '90.5', 'x', 'inf'))
        S(ID.SALG_TIL, tid())
        S(ID.SOC, TAL(round(rnd.uniform(90, 100), 1), 98.5, 98.4))

    ens, udfald = 0, {}
    for runde in range(1500):
        tilfaeldig()
        L = ID.Laeser(hass)
        for b in BER:
            k, g = alle[b.noegle]
            ok_gl = T.Template(g['availability'], hass).async_render() if 'availability' in g else True
            v, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            v_gl = T.Template(g['state'], hass).async_render()
            if k == 'binary_sensor':
                assert bool(v) == T.result_as_boolean(v_gl), (runde, b.noegle, v, v_gl)
            else:
                assert str(v) == str(v_gl), (runde, b.noegle, v, v_gl)
            for a, skabelon in (g.get('attributes') or {}).items():
                a_gl = T.Template(skabelon, hass).async_render() if '{' in skabelon else skabelon
                assert attr.get(a) == a_gl, (runde, b.noegle, a, attr.get(a), a_gl)
            kilder = set(b.kilder(L) if callable(b.kilder) else b.kilder)
            faste = {x for x in re.findall(r"(?:binary_sensor|sensor|number|text|switch|input_select|input_datetime|input_number)\.\w+(?!\w|' ~)",
                                           g['state'] + g.get('availability', '')) if not x.endswith('_')}
            assert faste <= kilder, (b.noegle, faste - kilder)
            ens += 1
            udfald.setdefault(b.noegle, set()).add(str(v))
    assert ens > 6000, ens
    # audit 6/12 fund 5: en tilsidesættelse rækker højst 24 timer frem – også når udløbet sættes direkte på entiteten (ikke kun i tjenesten).
    # Tjenestens 24 timer er 25 rigtige timer natten til vintertid: de skal stadig gælde
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    L, kbh = ID.Laeser(hass), ZoneInfo('Europe/Copenhagen')
    S(ID.TS_SOC, '80')

    def gaelder(nu, til, valg='lad'):
        L.nu = lambda: nu
        S(ID.TS, valg); S(ID.TS_TIL, til.isoformat())
        return ID.tilsidesaettelse(L)[0]
    nu0 = datetime(2030, 3, 4, 10, 0, tzinfo=kbh)
    assert gaelder(nu0, nu0 + timedelta(hours=2)) is True and gaelder(nu0, nu0 + timedelta(hours=24)) is True
    assert gaelder(nu0, nu0 + timedelta(hours=2), 'ingen') is False and gaelder(nu0, nu0 - timedelta(minutes=1)) is False
    for timer in (25.1, 48, 24 * 30):
        assert gaelder(nu0, nu0 + timedelta(hours=timer)) is False, ('en tilsidesættelse må ikke gælde i dagevis', timer)
    vinter = datetime(2030, 10, 26, 12, 0, tzinfo=kbh)  # (natten efter stilles uret en time tilbage)
    til = vinter + timedelta(minutes=1440)  # som tjenesten wattlas.tilsidesaet regner det
    assert til.timestamp() - vinter.timestamp() == 25 * 3600 and gaelder(vinter, til) is True, 'tjenestens 24 timer natten til vintertid'
    assert ID.ts_gaelder('unknown', nu0.timestamp()) is False and ID.ts_gaelder('', nu0.timestamp()) is False
    assert all(len(udfald[b.noegle]) >= 2 for b in BER), {k: len(x) for k, x in udfald.items()}
    print(f'Styringens inddata i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)

    # 2) "kun fra elnettet": forsinkelsen (her 0,3 s/0,7 s i stedet for 15 s/5 min) som HA's skabelon – også med en effekt, der ændrer sig hele tiden
    hass = await ny_hass()
    S = hass.states.async_set
    logging.getLogger('homeassistant.helpers.template').setLevel(logging.ERROR)
    b = dataclasses.replace(next(x for x in ID.SENSORER if x.noegle == 'wattlas_elbil_hold'), til_s=0.3, fra_s=0.7)
    _, g = alle['wattlas_elbil_hold']
    S(ID.HOLD, 'on'); S(ID.EFFEKT, '0')
    assert await async_setup_component(hass, 'template', {'template': [{'binary_sensor': [{**g, 'unique_id': 'tv', 'default_entity_id': 'binary_sensor.tv',
                                                                                          'delay_on': {'milliseconds': 300}, 'delay_off': {'milliseconds': 700}}]}]})
    komp = EntityComponent(logging.getLogger('test'), 'binary_sensor', hass)
    await komp.async_add_entities([BinaerSensor(b)]); await hass.async_block_till_done()
    par = lambda: (hass.states.get('binary_sensor.tv').state, hass.states.get('binary_sensor.wattlas_elbil_hold').state)  # noqa: E731
    for w, s in (('3000', 0.1), ('3100', 0.1), ('3200', 0.2), ('3300', 0.2), ('0', 0.2), ('3400', 0.1), ('0', 0.5), ('100', 0.4)):
        S(ID.EFFEKT, w); await asyncio.sleep(s); await hass.async_block_till_done()
        assert par()[0] == par()[1], (w, par())
    print('"Kun fra elnettet": forsinkelse som HA\'s skabelon (også med skiftende effekt): OK')
    await hass.async_stop(force=True)



async def skygge():
    """Skyggens log (trigger-skabelon: hændelsen wattlas_skygge, kontakten og start, med `this`) = 0.9.0, og som entitet: hændelsen
    meldes, kontakten fra tømmer listen, og det sidste gendannes efter genstart."""
    import logging, random
    from datetime import timedelta
    import yaml
    from homeassistant import core
    from homeassistant.helpers import entity_registry as er, restore_state as rs
    from homeassistant.helpers import template as T
    from homeassistant.helpers.entity_platform import EntityPlatform
    from homeassistant.util import dt as dt_util
    from custom_components.wattlas.sensor import HaendelseSensor
    hass = await ny_hass()
    S = hass.states.async_set
    blok = next(x for x in yaml.safe_load((REPO / 'tests/tvilling/wattlas_skygge.yaml').read_text(encoding='utf-8'))['template'] if 'triggers' in x)
    g, b = blok['sensor'][0], next(x for x in ID.SENSORER if x.haendelse == 'wattlas_skygge')
    tr = blok['triggers']
    assert (b.noegle, b.navn, b.ikon, b.haendelse) == (g['unique_id'], g['name'], g['icon'], tr[0]['event_type'])
    assert tr[1]['entity_id'].replace('input_boolean.', 'switch.') == b.kilder[0] and tr[2]['event'] == 'start'
    tekst = lambda x: x.replace('input_boolean.wattlas_skygge', 'switch.wattlas_skygge')  # noqa: E731  (fase 1: kontakten er integrationens)
    rnd = random.Random(47)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    E = ('switch.wattlas_netladning', 'number.wattlas_netladestroem', 'switch.wattlas_solsalg', 'number.wattlas_program_1_soc')
    for _ in range(3000):
        S('switch.wattlas_skygge', vaelg('on', 'on', 'off', 'unavailable'))
        haendelse = rnd.random() < .6
        d = {'entitet': vaelg(*E), 'vaerdi': vaelg('on', 'off', 10.0, 16, 7.9, True, '12')} if haendelse else None
        forrige = vaelg({}, {'ville': None, 'tid': None}, {'ville': {vaelg(*E): vaelg('on', 'off', 10.0, 16) for _ in range(rnd.randint(0, 4))}, 'tid': '2030-01-15T10:00:00+01:00'})
        v = {'this': core.State('sensor.wattlas_skygge', 'x', forrige), 'trigger': {'platform': 'event', 'event': {'data': d}} if haendelse else {'platform': vaelg('state', 'homeassistant')}}
        tilstand, attr, ok = b.beregn(d, ID.Laeser(hass, forrige), 'x')
        varer = {k: T.Template(tekst(x), hass).async_render(v) for k, x in blok['actions'][0]['variables'].items()}
        gl_t = T.Template(tekst(g['state']), hass).async_render({**v, **varer}, parse_result=False)
        assert ok and tilstand == ' '.join(gl_t.split()), (d, forrige, tilstand, gl_t)  # (skabelonen gav to mellemrum foran '· ville stoppe')
        for a, sk in g['attributes'].items():
            assert attr[a] == T.Template(tekst(sk), hass).async_render({**v, **varer}), (a, attr[a], d, forrige)
    dt_util.now = ur
    print('Skyggens log i Python = trigger-skabelonen fra 0.9.0 (3000 runder): OK')
    # som entitet: gendannet, hændelsen meldes, kontakten fra tømmer
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', 'wattlas_skygge', suggested_object_id='wattlas_skygge')
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(core.State('sensor.wattlas_skygge', 'Ville lade fra nettet med ca. 10 A', {
        'ville': {'switch.wattlas_netladning': 'on', 'number.wattlas_netladestroem': 10.0}, 'tid': '2030-01-15T10:00:00+01:00'}), None, dt_util.utcnow(), post.id)
    S('switch.wattlas_skygge', 'on')
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities([HaendelseSensor(b)]); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_skygge')
    assert st.state == 'Ville lade fra nettet med ca. 10 A' and st.attributes['ville']['number.wattlas_netladestroem'] == 10.0, ('gendannet og regnet ved start', st)
    hass.bus.async_fire('wattlas_skygge', {'entitet': 'switch.wattlas_solsalg', 'vaerdi': 'off'}); await hass.async_block_till_done()
    assert hass.states.get('sensor.wattlas_skygge').state == 'Ville lade fra nettet med ca. 10 A · ville stoppe solsalget'
    S('switch.wattlas_skygge', 'off'); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_skygge')
    assert st.state == 'Slået fra' and st.attributes['ville'] == {}, ('kontakten fra tømmer listen', st)
    print('Skyggens log: gendannet, hændelsen meldes, kontakten fra tømmer: OK')
    await hass.async_stop(force=True)



async def lader():
    """Laderens seneste melding (trigger-skabelon på hændelsen wattlas_lader) = 0.9.0, og `tid` gendannes (laderen læser den efter genstart)."""
    import logging, random
    from datetime import timedelta
    import yaml
    from homeassistant import core
    from homeassistant.helpers import entity_registry as er, restore_state as rs
    from homeassistant.helpers import template as T
    from homeassistant.helpers.entity_platform import EntityPlatform
    from homeassistant.util import dt as dt_util
    from custom_components.wattlas.sensor import HaendelseSensor
    hass = await ny_hass()
    blok = next(x for x in yaml.safe_load((REPO / 'tests/tvilling/wattlas_lader.yaml').read_text(encoding='utf-8'))['template'] if 'triggers' in x)
    g, b = blok['sensor'][0], next(x for x in ID.SENSORER if x.haendelse == 'wattlas_lader')
    assert (b.noegle, b.navn, b.ikon) == (g['unique_id'], g['name'], g['icon']) and set(ID._LADER_FELTER) | {'tid'} == set(g['attributes']) | {'benzin', 'maks_kr', 'bil_w_pr_a', 'i_gang', 'ny_venter', 'plan', 'skoen_faerdig', 'faser_maalt', 'plan_kwh', 'gammel_maaling', 'frist', 'stik_kendt', 'tavs', 'ocpp', 'faseskift_kan', 'fase_en', 'fase_brugers', 'bil_fuld', 'inde'}  # (nye i 1.1.12–1.1.16)
    rnd = random.Random(61)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    for _ in range(2000):
        nu[0] = ur()
        d = {k: vaelg(6, 0, 16.0, True, False, None, 'stop', '12', 'x', [1, 2]) for k in ID._LADER_FELTER if rnd.random() < .9}
        if rnd.random() < .9:
            d['grund'] = vaelg('klar', 'sol', 'stop', 'nødstop', 7)
        v = {'trigger': {'event': {'data': d}}}
        tilstand, attr, ok = b.beregn(d, ID.Laeser(hass))
        assert ok and tilstand == T.Template(g['state'], hass).async_render(v, parse_result=False), (d, tilstand)
        for a_, sk in g['attributes'].items():
            assert attr[a_] == T.Template(sk, hass).async_render(v), (a_, attr[a_], T.Template(sk, hass).async_render(v))
    dt_util.now = ur
    print('Laderens melding i Python = trigger-skabelonen fra 0.9.0 (2000 hændelser): OK')
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', 'wattlas_lader', suggested_object_id='wattlas_lader')
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(core.State('sensor.wattlas_lader', 'klar', {
        'tid': '2030-01-15T23:00:00+01:00', 'ordre_a': 6, 'tilsluttet': True}), None, dt_util.utcnow(), post.id)
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    await plat.async_add_entities([HaendelseSensor(b)]); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_lader')
    assert st.state == 'klar' and st.attributes['tid'] == '2030-01-15T23:00:00+01:00' and st.attributes['ordre_a'] == 6, ('gendannet', st)
    hass.bus.async_fire('wattlas_lader', {'grund': 'sol', 'ordre_a': 8, 'tilsluttet': True}); await hass.async_block_till_done()
    st = hass.states.get('sensor.wattlas_lader')
    assert st.state == 'sol' and st.attributes['ordre_a'] == 8 and st.attributes['tid'] != '2030-01-15T23:00:00+01:00', st
    print('Laderens melding gendannes (tid til laderen efter genstart) og opdateres af hændelsen: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
asyncio.run(skygge())
asyncio.run(lader())
