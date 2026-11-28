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
    for b in ID.SENSORER:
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
        for b in ID.SENSORER:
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
    assert all(len(udfald[b.noegle]) >= 2 for b in ID.SENSORER), {k: len(x) for k, x in udfald.items()}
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


asyncio.run(main())
