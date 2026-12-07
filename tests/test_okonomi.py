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
    NYE_110 = {'wattlas_sparemaal_i_dag', 'wattlas_i_dag_solgt_kr', 'wattlas_batterisalg_effekt'}  # (nye i 1.1.0/1.1.3, ingen YAML-tvilling – egetforbrug())
    BER = [b for b in OK.SENSORER if not b.husk and not b.haendelse and b.noegle not in NYE_110]  # (1.1.3: ugerapporten er en hændelses-sensor – test_ugerapport)  # (dagsloggen og regnskabet er trigger-skabeloner: dagslog() og regnskab() nedenfor)
    assert set(gammel) == {b.noegle for b in BER}, 'hver gammel skabelon har sin Python-tvilling'
    for b in BER:  # samme enhed og klasser: historik og langtidsstatistik fortsætter på samme entity_id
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
        for b in BER:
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



async def dagslog():
    """Dagsloggen (trigger-skabelon kl. 23:59:30 med `this`): 1) tvilling med tilfældige regnskaber, forrige dage og rekorder, 2) gendannelse
    efter genstart, 3) et regnskab, der ikke kan regnes på, lader historikken stå (skabelonen kunne miste den)."""
    import logging, random
    from homeassistant.helpers import entity_registry as er, restore_state as rs
    from homeassistant.helpers.entity_platform import EntityPlatform
    from custom_components.wattlas.sensor import HuskendeSensor
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    blok = next(x for x in yaml.safe_load((REPO / 'tests/tvilling/energi_okonomi.yaml').read_text(encoding='utf-8'))['template']
                if 'triggers' in x and x['sensor'][0]['unique_id'] == 'energi_dagslog')
    g, b = blok['sensor'][0], next(x for x in OK.SENSORER if x.noegle == 'energi_dagslog')
    kl = blok['triggers'][0]['at']
    assert (b.noegle, b.navn, b.ikon, b.kl, b.kilder) == (g['unique_id'], g['name'], g['icon'], tuple(int(x) for x in kl.split(':')), ()), b
    rnd = random.Random(41)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens = 0
    for _ in range(3000):
        nu[0] = ur() + timedelta(days=rnd.randint(-40, 40))
        dag = nu[0].date().isoformat()
        cur = vaelg({'base': rnd.uniform(0, 200), 'actual': rnd.uniform(0, 150), 'import_cost': vaelg(rnd.uniform(0, 80), '12.5', 'x'), 'stock_start': vaelg(3.2, '1', None)},
                    {'base': 50, 'actual': 20}, 'x')
        S(OK.REGNSKAB, 'x', {'regnskab': vaelg({'day': vaelg(dag, dag, '2026-01-01'), 'current': cur, 'grid_cost': vaelg(4.1, '2', None)}, None, 'x')})
        for eid in OK._I_DAG.values():
            S(eid, str(vaelg(round(rnd.uniform(0, 60), 3), 0, 'unknown', 'x')))
        gamle = [{'d': (nu[0] - timedelta(days=k)).date().isoformat(), 'sparet': rnd.uniform(-5, 90), 'koeb': 1.0, 'pv': 2.0, 'last': 3.0, 'ind': 4.0, 'ud': 5.0, 'bat': 6.0}
                 for k in range(vaelg(0, 3, 401, 1))] + vaelg([], ['tekst'], [{'x': 1}])
        forrige = vaelg({}, {'dage': None}, {'dage': gamle, 'rekorder': vaelg({}, {'produktion': {'v': 30.5, 'd': '2030-06-01'}, 'sparet': {'v': 150.0, 'd': '2030-07-01'}})})
        v = {'this': core.State('sensor.energi_dagslog', 'x', forrige)}
        try:
            tilstand, attr, ok = b.beregn(OK.Laeser(hass, forrige, 'x'))
        except (TypeError, ValueError, KeyError, AttributeError):
            tilstand = None
        try:
            gl_t = Template(g['state'], hass).async_render(v, parse_result=False)
            gl_a = {a: Template(sk, hass).async_render(v) for a, sk in g['attributes'].items()}
        except TemplateError:
            assert tilstand is None, ('skabelonen fejler – Python skal også', forrige)
            continue
        if isinstance(attr, dict) and isinstance(attr.get('dage'), list):  # bevidst forskel (1.1.0): dagens post har også 'salg' (kr.) og 'maal' (planmål); (1.1.2) 'afl' (afladet – inverterens tab)
            attr = {**attr, 'dage': [{k: v for k, v in x.items() if k not in ('salg', 'maal', 'afl')} if isinstance(x, dict) else x for x in attr['dage']]}
        assert tilstand == gl_t and attr == gl_a, (tilstand, gl_t, attr, gl_a)
        ens += 1
    dt_util.now = ur
    assert ens > 1500, ens
    print(f'Dagsloggen i Python = trigger-skabelonen fra 0.9.0 ({ens} sammenligninger): OK')
    # gendannelse og fejlsikring
    post = er.async_get(hass).async_get_or_create('sensor', 'wattlas', 'energi_dagslog', suggested_object_id='energi_dagslog')
    gemt = {'dage': [{'d': '2030-01-01', 'sparet': 100.22, 'koeb': 1.0, 'pv': 2.0, 'last': 3.0, 'ind': 4.0, 'ud': 5.0, 'bat': 6.0}], 'rekorder': {'sparet': {'v': 160.46, 'd': '2030-01-05'}}}
    rs.async_get(hass).last_states_by_entity_registry_id[post.id] = rs.StoredState(core.State('sensor.energi_dagslog', '2030-01-01', {**gemt, 'icon': 'mdi:x'}),
                                                                                   None, dt_util.utcnow(), post.id)
    plat = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)
    s = HuskendeSensor(b)
    await plat.async_add_entities([s]); await hass.async_block_till_done()
    st = hass.states.get('sensor.energi_dagslog')
    assert st.state == '2030-01-01' and st.attributes['dage'] == gemt['dage'] and st.attributes['rekorder'] == gemt['rekorder'], ('gendannet, ikke regnet', st)
    S(OK.REGNSKAB, 'x', {'regnskab': {'day': dt_util.now().date().isoformat(), 'current': {'base': 'x', 'actual': 1}}})  # kan ikke regnes
    s._aendret(None); await hass.async_block_till_done()
    assert hass.states.get('sensor.energi_dagslog').attributes['dage'] == gemt['dage'], 'historikken står, når dagen ikke kan regnes'
    S(OK.REGNSKAB, 'x', {'regnskab': {'day': dt_util.now().date().isoformat(), 'current': {'base': 80, 'actual': 30}}})
    s._aendret(None); await hass.async_block_till_done()
    st = hass.states.get('sensor.energi_dagslog')
    assert len(st.attributes['dage']) == 2 and st.attributes['dage'][-1]['sparet'] == 50 and st.attributes['dage'][0] == gemt['dage'][0], st.attributes['dage']
    S(OK._I_DAG['pv'], '30')
    _, attr, _ = b.beregn(OK.Laeser(hass, {'rekorder': {'produktion': {'v': 30.0, 'd': '2030-06-01'}}}))
    assert attr['rekorder']['produktion'] == {'v': 30.0, 'd': '2030-06-01'}, ('en lige så god dag slår ikke rekorden', attr['rekorder'])
    print('Dagsloggen gendannes, beholder historikken ved fejl og føjer dagen til: OK')
    await hass.async_stop(force=True)


async def regnskab():
    """Besparelsesregnskabet (trigger-skabelon hvert 30. s og ved start, med `this`) = 0.9.0: forløb i 30-sekunders skridt med tilfældige
    målinger, priser og tariffer, datahuller, ugyldige målinger og midnat – hvert skridt bygger på det forrige, som i drift."""
    import random
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/emhass_besparelse.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:
        tekst = tekst.replace(h.gammel, h.entity_id)
    blok = next(x for x in yaml.safe_load(tekst)['template'] if 'triggers' in x and x['sensor'][0]['unique_id'] == 'emhass_besparelse_regnskab')
    g, b = blok['sensor'][0], next(x for x in OK.SENSORER if x.noegle == 'emhass_besparelse_regnskab')
    assert (b.navn, b.ikon, b.husk, b.start, b.hvert) == (g['name'], g['icon'], True, True, blok['triggers'][0]['seconds'])
    rnd = random.Random(53)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    for k, v in (('nettarif_lav', 0.12), ('nettarif_hoej', 0.36), ('nettarif_spids', 0.9), ('elafgift', 0.76), ('tillaeg', 0.05), ('salg_nettarif', 0.01),
                 ('salg_gebyr', 0.02), ('batteri_kwh', 20)):
        S(f'number.wattlas_{k}', str(v))
    ens, daekning = 0, {'gyldig': 0, 'pulje': 0, 'arbitrage': 0, 'i_gaar': 0}
    for forloeb in range(12):
        nu[0] = ur().replace(hour=vaelg(23, 23, 12, 5, 16), minute=vaelg(40, 50, 58), second=0, microsecond=0) + timedelta(days=rnd.randint(-120, 120))
        forrige, tilstand = vaelg({}, {}, {'regnskab': None}), None
        soc = rnd.uniform(20, 90)
        for skridt in range(120):
            nu[0] = nu[0] + timedelta(seconds=vaelg(30, 30, 30, 30, 30, 31, 29, 120, 3600, 86400 * 2) if skridt else 0)
            t = nu[0].timestamp()
            fra = dt_util.start_of_local_day(nu[0].date()).timestamp()
            S('sensor.wattlas_spotpris', '1', {'raw_today': [{'hour': dt_util.utc_from_timestamp(fra + 3600 * i).isoformat(), 'price': round(rnd.uniform(-0.3, 3), 3) if rnd.random() > .02 else 'x'}
                                                            for i in range(24) if rnd.random() > .03], 'raw_tomorrow': vaelg([], None)})
            pb = vaelg(rnd.uniform(-6000, -150), rnd.uniform(150, 6000), rnd.uniform(-90, 90))
            soc = min(100, max(0, soc - pb / 20000 * 0.5))
            stoej = rnd.random() < .06  # af og til en ugyldig måling (negativ last/sol, SOC over 100, utilgængelig, tekst)
            for e, v in zip(OK._MAAL, (rnd.uniform(200, 4000), rnd.uniform(-5000, 8000), vaelg(rnd.uniform(0, 9000), 0), pb, round(soc, 1))):
                S(e, str(round(v, 1)))
            if stoej:
                S(vaelg(*OK._MAAL), vaelg('-5', '120', 'unavailable', 'x'))
            S('binary_sensor.emhass_ui_netdata_ok', 'on' if rnd.random() > .03 else 'off')
            v = {'this': core.State('sensor.emhass_besparelse_regnskab', tilstand or 'unknown', forrige)}
            try:
                gl = Template(g['attributes']['regnskab'], hass).async_render(v)
            except TemplateError:  # (et ødelagt gammelt regnskab: skabelonen fejler – Python skal også, og i drift står det gamle)
                try:
                    b.beregn(OK.Laeser(hass, forrige, tilstand))
                    raise AssertionError(('skabelonen fejlede, Python ikke', forrige))
                except (TypeError, ValueError, KeyError, AttributeError):
                    forrige, tilstand = {}, None
                    continue
            ny_t, attr, ok = b.beregn(OK.Laeser(hass, forrige, tilstand))
            assert ok and ny_t == Template(g['state'], hass).async_render(v, parse_result=False), (ny_t,)
            # bevidst forskel (1.1.0): dagen og i går har også 'export_income' (solgt i kr.) – skabelonen fra 0.9.0 havde det ikke
            uden = lambda r: {**r, **{k: {x: y for x, y in r[k].items() if x != 'export_income'} for k in ('current', 'yesterday') if isinstance(r.get(k), dict)}}  # noqa: E731
            py, gl = uden(attr['regnskab']), uden(gl)  # (skabelonen fører feltet videre fra forrige tilstand, når den bygger på Pythons)
            assert py == gl, (forloeb, skridt, {k: (py.get(k), gl.get(k)) for k in gl if py.get(k) != gl.get(k)})
            r = attr['regnskab']
            daekning['gyldig'] += r['valid'] and forrige.get('regnskab', {}).get('valid', False) if isinstance(forrige.get('regnskab'), dict) else 0
            daekning['pulje'] += r['grid_kwh'] > 0.01
            daekning['arbitrage'] += r['current']['arb_avoid'] > 0
            daekning['i_gaar'] += bool(r['yesterday'])
            forrige, tilstand = attr, ny_t
            ens += 1
    dt_util.now = ur
    assert all(x > 20 for x in daekning.values()), ('alle veje gennem regnskabet prøvet', daekning)
    print(f'Besparelsesregnskabet i Python = trigger-skabelonen fra 0.9.0 ({ens} skridt i 12 forløb, {daekning}): OK')
    await hass.async_stop(force=True)


async def egetforbrug():
    """1.1.3: batteriets salg (kun mens Wattlas sælger fra batteriet) trækkes fra "solgt" i egetforbruget af sol – uden salg præcis som før."""
    from tvillingtest import ny_hass
    from custom_components.wattlas.strompris import Laeser
    hass = await ny_hass()
    S = hass.states.async_set
    L = Laeser(hass)
    S('switch.wattlas_batterisalg_aktiv', 'off'); S('sensor.emhass_m_grid_out_total_power', -5000); S('sensor.emhass_m_battery_output_w_power', 4000)
    assert OK.batterisalg_effekt(L)[0] == 0, 'intet salg fra batteriet: 0 W (solens eksport tæller ikke)'
    S('switch.wattlas_batterisalg_aktiv', 'on')
    assert OK.batterisalg_effekt(L)[0] == 4000, 'batteriets del = min(eksport, afladning)'
    S('sensor.emhass_m_grid_out_total_power', -1500)
    assert OK.batterisalg_effekt(L)[0] == 1500
    S('sensor.emhass_m_grid_out_total_power', 800)
    assert OK.batterisalg_effekt(L)[0] == 0, 'køb: 0'
    for x in ('unknown', 'nan'):
        S('sensor.emhass_m_grid_out_total_power', x)
        assert OK.batterisalg_effekt(L)[0] is None, (x, 'ukendt under salget: tælleren tæller ikke')
    # egetforbruget: 10,4 kWh solgt, 1,9 kWh sol – 10 kWh fra batteriet
    S('sensor.wattlas_i_dag_solgt', 10.4); S('sensor.wattlas_i_dag_produktion', 1.9); S('sensor.wattlas_total_solgt', 110.4); S('sensor.wattlas_total_produktion', 201.9)
    uden = (OK.egetforbrug_i_dag(L)[0], OK.egetforbrug_i_alt(L)[0])
    assert uden == (0, 45), ('uden tælleren (ikke oprettet endnu): præcis som før', uden)
    S(OK.BS_I_DAG, 0); S(OK.BS_TOTAL, 0)
    assert (OK.egetforbrug_i_dag(L)[0], OK.egetforbrug_i_alt(L)[0]) == uden, 'intet salg: præcis som før'
    S(OK.BS_I_DAG, 10.0); S(OK.BS_TOTAL, 10.0)
    assert (OK.egetforbrug_i_dag(L)[0], OK.egetforbrug_i_alt(L)[0]) == (79, 50), (OK.egetforbrug_i_dag(L), OK.egetforbrug_i_alt(L))
    S(OK.BS_I_DAG, 12.0)
    assert OK.egetforbrug_i_dag(L)[0] == 100, 'aldrig negativt solgt'
    S(OK.BS_I_DAG, 'unavailable')
    assert OK.egetforbrug_i_dag(L)[0] == 0, 'tælleren utilgængelig: som før'
    assert {OK.BS_I_DAG, OK.BS_TOTAL} <= {k for b in OK.SENSORER if b.noegle.startswith('egetforbrug') for k in b.kilder}, 'genberegnes ved tællerne'
    print('1.1.3 egetforbrug af sol uden batteriets salg (med og uden salg, ukendt = som før): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
asyncio.run(dagslog())
asyncio.run(regnskab())
asyncio.run(egetforbrug())
