# Omskrivningen fase 3: overblikkets visnings-sensorer i Python (overblik.py) = skabelonerne fra 0.9.0 (tests/tvilling/emhass_overblik.yaml)
# på tilfældige tilstande – tilstand, egenskaber, tilgængelighed, enhed og klasser. Kør: python tests/test_overblik.py
import asyncio, pathlib, random, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import timedelta
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import overblik as OB  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/emhass_overblik.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:
        tekst = tekst.replace(h.gammel, h.entity_id)
    alle = {s['unique_id']: s for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for s in b.get('sensor', [])}
    gammel = {b.noegle: alle[b.noegle] for b in OB.SENSORER}
    for b in OB.SENSORER:
        g = gammel[b.noegle]
        # (bevidst: købsprisens state_class kom før fra homeassistant: customize i energi_okonomi.yaml – fase 8 sætter den i sensoren)
        assert (b.navn, b.ikon, b.enhed, b.device_class, b.state_class) == (g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'),
                                                                           'measurement' if b.noegle == 'emhass_ui_koebspris' else g.get('state_class')), b.noegle
        assert b.minut == ('now()' in g['state']), (b.noegle, 'now() kræver genberegning hvert minut')
        kilder = set(re.findall(r"(?:sensor|number|binary_sensor|input_number|input_datetime)\.\w+", g['state'] + g.get('availability', '')))
        assert kilder <= set(b.kilder), (b.noegle, 'skabelonens kilder skal udløse genberegning', kilder - set(b.kilder))
    rnd = random.Random(5)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, uret = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: uret[0]  # (hele døgnet: aktivt program og nettarif for hver time – audit 3/12 C5/C6)

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        uret[0] = ur() + timedelta(hours=rnd.randint(0, 23), minutes=rnd.randint(0, 59))
        nu = uret[0]
        t = nu - timedelta(minutes=rnd.uniform(0, 300))
        S(OB.PLAN_TID, vaelg(t.strftime('%Y-%m-%d %H:%M:%S'), 'unknown', '1971-01-01 00:00:00', 'x'))
        S('sensor.emhass_m_battery_soc', str(vaelg(rnd.uniform(0, 100), 10, 'unknown', 'unavailable')))
        S('number.wattlas_batteri_kwh', str(vaelg(rnd.uniform(0, 40), 0, 'unknown')))
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', str(vaelg(rnd.uniform(-3000, 9000), 0, 'unknown')))
            S(f'sensor.emhass_m_grid_current_v_l{i}', str(vaelg(rnd.uniform(200, 250), 0, 'unavailable')))
        S('binary_sensor.emhass_plan_brugbar', vaelg('on', 'off', 'unavailable'))
        S('number.emhass_plan_batteri_w', str(vaelg(rnd.uniform(-8000, 8000), 0, 'unknown')))
        S('sensor.wattlas_spotpris', str(vaelg(round(rnd.uniform(-0.5, 4), 4), 0, 'unknown', 'unavailable')))
        for e in ('nettarif_lav', 'nettarif_hoej', 'nettarif_spids', 'elafgift', 'tillaeg', 'salg_nettarif', 'salg_gebyr'):
            if rnd.random() > .05:
                S(f'number.wattlas_{e}', str(vaelg(round(rnd.uniform(0, 1.5), 6), 0, 'unknown')))

    ens = 0
    for runde in range(500):
        tilfaeldig()
        L = OB.Laeser(hass)
        for b in OB.SENSORER:
            g = gammel[b.noegle]
            ok_gl = Template(g['availability'], hass).async_render() if 'availability' in g else True
            v, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            v_gl = Template(g['state'], hass).async_render()
            if b.minut and isinstance(v, float):  # skabelonen og Python læser uret med et øjebliks mellemrum
                assert abs(v - float(v_gl)) <= 0.1, (runde, b.noegle, v, v_gl)
            else:
                assert str(v) == str(v_gl) or v == v_gl, (runde, b.noegle, v, v_gl)
            for k, a in (g.get('attributes') or {}).items():
                assert attr.get(k) == (Template(a, hass).async_render() if '{' in a else a), (runde, b.noegle, k)
            ens += 1
    dt_util.now = ur
    assert ens > 1000, ens
    print(f'Overblikkets visnings-sensorer i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
