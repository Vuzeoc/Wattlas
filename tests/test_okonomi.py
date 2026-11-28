# Omskrivningen fase 3: solcelle-økonomien i Python (okonomi.py) giver det samme som skabelonerne fra 0.9.0 (tests/tvilling/energi_okonomi.yaml)
# – tilstand, egenskaber og tilgængelighed – på tilfældige tilstande, og har samme enhed og klasser (langtidsstatistikken fortsætter).
# Kør: python tests/test_okonomi.py
import asyncio, pathlib, random, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import timedelta
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import okonomi as OK  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/energi_okonomi.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:  # den gamle skabelon med de nye navne (omskrivningen fase 1) – ellers uændret
        tekst = tekst.replace(h.gammel, h.entity_id)
    gammel = {s['unique_id']: s for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for s in b['sensor']}
    assert set(gammel) == {b.noegle for b in OK.SENSORER}, 'hver gammel skabelon har sin Python-tvilling'
    for b in OK.SENSORER:  # samme enhed og klasser: historik og langtidsstatistik fortsætter på samme entity_id
        g = gammel[b.noegle]
        assert (b.navn, b.ikon, b.enhed, b.device_class, b.state_class) == (g['name'], g['icon'], g.get('unit_of_measurement'), g.get('device_class'),
                                                                           g.get('state_class')), b.noegle
        assert b.minut == ('now()' in g['state'] or 'now()' in g.get('availability', '')), (b.noegle, 'now() kræver genberegning hvert minut')
    rnd = random.Random(11)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    i_dag = dt_util.now().date()

    def dato(dage):
        return str(i_dag + timedelta(days=dage))

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        if rnd.random() > .1:
            c = {'base': round(rnd.uniform(0, 60), 2), 'actual': round(rnd.uniform(0, 60), 2)}
            if rnd.random() > .3:
                c['stock_start'] = vaelg(round(rnd.uniform(0, 20), 2), 'x')
            y = {'date': dato(vaelg(-1, -2, 0)), 'coverage': vaelg(0, 0.5, 1), 'base': round(rnd.uniform(0, 60), 2), 'actual': round(rnd.uniform(0, 60), 2),
                 'stock_end': round(rnd.uniform(0, 20), 2)}
            g = {'day': vaelg(dato(0), dato(-1)), 'current': vaelg(c, c, None), 'yesterday': vaelg(y, y, None)}
            if rnd.random() > .3:
                g['grid_cost'] = vaelg(round(rnd.uniform(-5, 5), 2), 'tekst')
            S(OK.REGNSKAB, '1', {'regnskab': g})
        else:
            S(OK.REGNSKAB, '1', {'regnskab': vaelg(None, 'tekst', [1])})
        S(OK.BOGFOERT, vaelg(round(rnd.uniform(-500, 20000), 2), 'unknown', 0))
        S(OK.BOGFOERT_DATO, vaelg(dato(-1), dato(-2), dato(0), '1970-01-01'))
        S('sensor.solcelle_sparet_i_alt', vaelg(round(rnd.uniform(-100, 200000), 2), 'unavailable', 0))
        S(OK.INVESTERING, vaelg(round(rnd.uniform(0, 200000), 0), 0, 'unknown'))
        S(OK.START, vaelg(dato(-rnd.randint(0, 900)), dato(0), 'unknown'))
        if rnd.random() > .2:
            S('sensor.energi_dagslog', '1', {'dage': [{'d': dato(-i), 'sparet': round(rnd.uniform(-5, 40), 2)} for i in range(rnd.randint(0, 40))]})
        for e in ('i_dag_koebt', 'i_dag_forbrug', 'total_koebt', 'total_forbrug', 'i_dag_solgt', 'i_dag_produktion', 'total_solgt', 'total_produktion'):
            if rnd.random() > .05:
                S(f'sensor.wattlas_{e}', str(vaelg(round(rnd.uniform(0, 50), 2), 0, 0.3, 'unknown', 'unavailable')))

    ens = fejlede = 0
    for runde in range(600):
        tilfaeldig()
        L = OK.Laeser(hass)
        for b in OK.SENSORER:
            g = gammel[b.noegle]
            ok_gl = Template(g['availability'], hass).async_render() if 'availability' in g else True
            try:
                v, attr, ok = b.beregn(L)
            except (TypeError, ValueError, KeyError, ZeroDivisionError, OverflowError):  # som sensoren: en fejl = utilgængelig
                v, attr, ok = None, {}, False
            try:
                v_gl = Template(g['state'], hass).async_render() if ok_gl else None
            except TemplateError:  # skabelonen fejlede (fx et felt, der mangler i regnskabet) = utilgængelig – Python skal også give det
                assert not ok, (runde, b.noegle, 'skabelonen fejlede, Python ikke', v)
                fejlede += 1
                continue
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            assert (v is None and v_gl in (None, 'None')) or str(v) == str(v_gl) or v == v_gl, (runde, b.noegle, v, v_gl)
            for k, skabelon in (g.get('attributes') or {}).items():
                a_gl = Template(skabelon, hass).async_render() if '{' in str(skabelon) else skabelon
                assert attr.get(k) == a_gl or (attr.get(k) is None and a_gl in (None, 'None')), (runde, b.noegle, k, attr.get(k), a_gl)
            ens += 1
    assert ens > 1000 and fejlede < ens / 5, (ens, fejlede)
    print(f'Økonomien i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger, {fejlede} hvor begge fejlede): OK')

    # ny installation: næsten intet sparet endnu – tilbagebetalingen ligger efter år 9999. Skabelonen fejler (= utilgængelig);
    # sensoren skal også bare blive utilgængelig, ikke fejle i loggen hvert minut
    from custom_components.wattlas.sensor import BeregnetSensor
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    S('sensor.solcelle_sparet_i_alt', '0.01'); S(OK.INVESTERING, '150000'); S(OK.START, str(i_dag))
    tb = next(b for b in OK.SENSORER if b.noegle == 'solcelle_tilbagebetaling')
    try:
        Template(gammel[tb.noegle]['state'], hass).async_render()
        raise AssertionError('skabelonen skulle fejle')
    except TemplateError:
        pass
    s = BeregnetSensor(tb); s.hass = hass
    s._beregn()
    assert s.available is False and s.native_value is None, (s.available, s.native_value)
    print('Tilbagebetaling langt ude i fremtiden: utilgængelig, ingen fejl: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
