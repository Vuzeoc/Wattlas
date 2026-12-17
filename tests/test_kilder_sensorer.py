# Omskrivningen fase 3: kilde-sensorerne i Python (kilder.py) = skabelonerne fra 0.9.0 (tests/tvilling/wattlas_kilder.yaml,
# wattlas_indstillinger.yaml, wattlas_status.yaml): 1) beregningen på tilfældige tilstande, 2) en ny kilde i indstillingen følges.
# Kør: python tests/test_kilder_sensorer.py
import asyncio, logging, pathlib, random, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import timedelta
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import template as T
from homeassistant.util import dt as dt_util

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import kilder as KI  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402
NY_ALARM = 'binary_sensor.emhass_ui_ikke_givet_tilbage'
NYE = (NY_ALARM, 'binary_sensor.emhass_ui_fase_frossen', 'binary_sensor.emhass_ui_batterirum_kold',
       'binary_sensor.emhass_ui_selvtjek')  # (1.1.5: fasemålingen står stille, 1.1.7: koldt ved batteriet, 1.1.11: selvtjek)


def render(skabelon, hass):
    try:
        return T.Template(skabelon, hass).async_render()
    except TemplateError:
        return None  # en egenskab, der fejler, bliver None (som HA's skabelon-entitet)


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    logging.getLogger('homeassistant.helpers.template').setLevel(logging.ERROR)
    S = hass.states.async_set
    alle = {}
    for f in ('wattlas_kilder', 'wattlas_indstillinger', 'wattlas_status'):
        tekst = (REPO / f'tests/tvilling/{f}.yaml').read_text(encoding='utf-8')
        for h in HJAELPERE:
            tekst = tekst.replace(h.gammel, h.entity_id)
        alle |= {s['unique_id']: (k, s) for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor')
                 for s in (b.get(k) or [])}
    for b in KI.SENSORER:
        k, g = alle[b.noegle]
        assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.state_class) == (
            k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), g.get('state_class')), b.noegle
        assert b.minut == ('now()' in g['state']), b.noegle
    rnd = random.Random(5)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    TAL = lambda *x: str(vaelg(*x, 'unknown', 'unavailable'))  # noqa: E731
    nu = dt_util.now()

    def tid():
        t = nu.replace(minute=0, second=0, microsecond=0) + timedelta(hours=rnd.randint(-3, 30))
        return vaelg(t, t.isoformat(), dt_util.as_utc(t).isoformat(), t.timestamp(), str(t.timestamp()), 'ikke et tidspunkt', None, t.date())

    def raekker(felt_t, felt_p):
        if rnd.random() < .1:
            return vaelg(None, 'x', {'a': 1})
        return [vaelg({felt_t: tid(), felt_p: vaelg(round(rnd.uniform(-0.5, 4), 4), '1.2', None, 'x')}, {felt_t: tid()}, 'ikke en række', {'start': tid(), 'value': 1.5})
                for _ in range(rnd.randint(0, 6))]

    def solcast_raekker():
        if rnd.random() < .1:
            return vaelg(None, 'x', {'a': 1})
        start = nu.replace(minute=0 if nu.minute < 30 else 30, second=0, microsecond=0) - timedelta(hours=1)
        ud = []
        for i in range(rnd.randint(0, 8)):
            s = start + timedelta(minutes=30 * vaelg(i, i, i, i - 1, i + 3))
            ud.append(vaelg({'period_start': vaelg(s, s.isoformat()), 'pv_estimate': vaelg(round(rnd.uniform(0, 6), 3), '2', None),
                             **({'pv_estimate10': vaelg(round(rnd.uniform(0, 3), 3), 'x', None)} if rnd.random() < .8 else {})},
                            {'period_start': 'ikke et tidspunkt', 'pv_estimate': 1.0}, 'x'))
        return ud

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        S(KI.UDE, vaelg('sensor.ude', 'sensor.ude', '', 'unknown', 'sensor.findes_ikke'))
        S('sensor.ude', TAL(round(rnd.uniform(-20, 35), 1), 'abc'))
        S(KI.VEJR, vaelg('weather.test', 'weather.test', '', 'unknown'))
        S('weather.test', 'sunny', {'temperature': vaelg(5.5, '7', None, 'x', -3)} if rnd.random() < .9 else {})
        S(KI.WORKDAY, vaelg('binary_sensor.wd', 'binary_sensor.wd', 'sensor.x', '', 'unknown'))
        for e in ('binary_sensor.wd', 'binary_sensor.workday_sensor'):
            if rnd.random() < .9:
                S(e, vaelg('on', 'off', 'unavailable'))
        S(KI.PRIS, vaelg('', 'sensor.nordpool', 'sensor.nordpool|0.001', 'sensor.nordpool|abc', 'unknown', 'sensor.nordpool|2'))
        for e in ('sensor.energi_data_service', 'sensor.nordpool'):
            S(e, TAL(round(rnd.uniform(-0.5, 4), 4), 1), {'raw_today': raekker('hour', vaelg('price', 'value')), 'raw_tomorrow': raekker('start', 'price')})
        S(KI.SOLCAST, vaelg('sensor.sc1', 'sensor.sc1, sensor.sc2', '', ' , sensor.sc2', 'unknown', 'sensor.sc1,sensor.sc2'))
        for e in ('sensor.sc1', 'sensor.sc2'):
            S(e, '1', {'detailedForecast': solcast_raekker()})
        S(KI.FORSIGTIG, TAL(rnd.randint(0, 150), 30))
        for e in KI.ALARMER:
            if e in NYE:  # bevidst forskel (audit 3/12 A5): ny i 1.0.0, ikke i 0.9.0's skabelon – prøves for sig efter tvillingen
                continue
            if rnd.random() < .85:
                S(e, vaelg('off', 'off', 'on', 'unavailable'), vaelg({}, {'friendly_name': e.split('.')[1].replace('_', ' ').title()}))

    ens, udfald = 0, {}
    for runde in range(1500):
        tilfaeldig()
        L = KI.Laeser(hass)
        for b in KI.SENSORER:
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
                a_gl = render(skabelon, hass) if '{' in skabelon else skabelon
                assert attr.get(a) == a_gl, (runde, b.noegle, a, attr.get(a), a_gl)
            # hver kilde, skabelonen læser, skal udløse genberegning (de dynamiske ud fra indstillingen)
            kilder = set(b.kilder(L) if callable(b.kilder) else b.kilder)
            faste = set(re.findall(r"(?:binary_sensor|sensor|number|text|weather)\.\w+(?!\w|' ~)", g['state'] + g.get('availability', '')))
            faste = {x for x in faste if not x.endswith('_')}  # præfikser (regex_replace) dækkes af den fulde liste
            assert faste - {'binary_sensor.workday_sensor', 'sensor.energi_data_service'} <= kilder, (b.noegle, faste - kilder)
            ens += 1
            udfald.setdefault(b.noegle, set()).add(str(v)[:12])
    assert ens > 4000, ens
    assert all(len(udfald[b.noegle]) >= 2 for b in KI.SENSORER), {k: len(x) for k, x in udfald.items()}
    print(f'Kilde-sensorerne i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    # … og den nye advarsel "inverteren er ikke givet tilbage" tænder også Wattlas problem (audit 3/12 A5)
    problem = next(b for b in KI.SENSORER if b.noegle == 'wattlas_problem')
    for e in KI.ALARMER:
        S(e, 'off')
    assert problem.beregn(KI.Laeser(hass))[0] is False
    S(NY_ALARM, 'on', {'friendly_name': 'Wattlas inverteren er ikke givet tilbage'})
    v, attr, _ = problem.beregn(KI.Laeser(hass))
    assert v is True and attr['alarmer'] == ['Wattlas inverteren er ikke givet tilbage'], (v, attr)
    S(NY_ALARM, 'off'); S(NYE[1], 'on', {'friendly_name': 'Wattlas fasemåling står stille'})
    v, attr, _ = problem.beregn(KI.Laeser(hass))
    assert v is True and attr['alarmer'] == ['Wattlas fasemåling står stille'], (v, attr)
    # 1.1.11: en styrekanal, der ikke er klar, tæller ikke i skygge – men igen, når Wattlas styrer, og andre advarsler tæller altid
    KF, SK = 'binary_sensor.emhass_ui_styrekanalfejl', 'switch.wattlas_skygge'
    S(NYE[1], 'off'); S(KF, 'on', {'friendly_name': 'Styrekanal'}); S('switch.emhass_har_overtaget', 'off')
    for sk, ekstra, navne in (('on', 'off', []), ('off', 'off', ['Styrekanal']), ('on', 'on', ['Ikke tilbage'])):
        S(SK, sk); S(NY_ALARM, ekstra, {'friendly_name': 'Ikke tilbage'})
        v, attr, _ = problem.beregn(KI.Laeser(hass))
        assert (v, attr['alarmer']) == (bool(navne), navne), (sk, v, attr)
    kilder = problem.kilder(KI.Laeser(hass)) if callable(problem.kilder) else problem.kilder
    assert {SK, 'switch.emhass_har_overtaget'} <= set(kilder), 'genberegnes, når skygge skiftes'
    S(SK, 'off'); S(KF, 'off'); S(NY_ALARM, 'off')
    print('Wattlas problem med "ikke givet tilbage" (ny i 1.0.0) og "fasemåling står stille" (1.1.5): OK')

    # 2) en ny kilde i indstillingen følges (som en skabelon): sensoren genberegnes ved ændringer i den nye kilde, ikke i den gamle
    from homeassistant.helpers.entity_component import EntityComponent
    from custom_components.wattlas.sensor import BeregnetSensor
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    S(KI.UDE, 'sensor.a'); S('sensor.a', '5'); S('sensor.b', '9')
    komp = EntityComponent(logging.getLogger('test'), 'sensor', hass)
    s = BeregnetSensor(next(x for x in KI.SENSORER if x.noegle == 'wattlas_udetemperatur'))
    await komp.async_add_entities([s]); await hass.async_block_till_done()
    U = lambda: hass.states.get('sensor.wattlas_udetemperatur').state  # noqa: E731
    assert U() == '5.0', U()
    S('sensor.a', '6'); await hass.async_block_till_done(); assert U() == '6.0', U()
    S(KI.UDE, 'sensor.b'); await hass.async_block_till_done(); assert U() == '9.0', U()
    S('sensor.b', '10'); await hass.async_block_till_done(); assert U() == '10.0', ('den nye kilde følges', U())
    S('sensor.a', '1'); await hass.async_block_till_done(); assert U() == '10.0', ('den gamle følges ikke', U())
    print('En ny kilde i indstillingen følges: OK')

    # homeassistant.update_entity genberegner (som for en skabelon) – også uden en ændring i kilderne
    from homeassistant.setup import async_setup_component
    import dataclasses
    assert await async_setup_component(hass, 'homeassistant', {})
    x = [1]
    t2 = BeregnetSensor(dataclasses.replace(KI.SENSORER[0], noegle='tvilling_opdater', beregn=lambda L: (x[0], {}, True), kilder=()))
    await komp.async_add_entities([t2]); await hass.async_block_till_done()
    x[0] = 2
    await hass.services.async_call('homeassistant', 'update_entity', {'entity_id': 'sensor.tvilling_opdater'}, blocking=True); await hass.async_block_till_done()
    assert hass.states.get('sensor.tvilling_opdater').state == '2', hass.states.get('sensor.tvilling_opdater')
    print('homeassistant.update_entity genberegner: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
