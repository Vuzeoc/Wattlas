# 1.1.11: Wattlas uden solceller. "Jeg har ingen solceller" i opsætningen gemmes som const.INGEN_SOL i feltet for solprognosen. Kun det bevidste valg
# tæller: et tomt felt, en død sensor eller en prognose uden tal stopper stadig planen. Her: startspærren, prognosen (= en solprognose på 0 W hele vejen),
# hele planen, opsætning og Konfigurer, Anlægstjek, ugerapporten og kortene. Kør: python tests/test_uden_sol.py
import asyncio, json, pathlib, random, re, shutil, subprocess, sys, tempfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import test_flow as F  # (først: lægger de to Linux-moduler på plads i Windows)
import test_planlaeg as P
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import anlaegstjek as I, bestilling as BE, const, kontrol as K, okonomi as OK
from custom_components.wattlas.strompris import Laeser
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

SOL, INGEN = 'text.wattlas_solprognose_entitet', const.INGEN_SOL
Z = ZoneInfo('Europe/Copenhagen')
utc = lambda t: dt_util.utc_from_timestamp(t).isoformat()  # noqa: E731


async def prognose():
    """Uden sol = en solprognose på 0 W, der rækker længere end priserne. Alt andet end det bevidste valg er stadig "ingen plan"."""
    hass = await ny_hass(); S = hass.states.async_set; rnd = random.Random(5)
    for t, v in (('nettarif_lav', .1), ('nettarif_hoej', .3), ('nettarif_spids', .9), ('elafgift', .8)):
        S(f'number.wattlas_{t}', str(v))
    for nu in (datetime(2030, 1, 10, 13, 10, tzinfo=Z), datetime(2030, 6, 10, 23, 40, tzinfo=Z), datetime(2026, 10, 25, 0, 0, tzinfo=Z), datetime(2026, 3, 29, 0, 30, tzinfo=Z)):
        start = nu.timestamp() // 1800 * 1800
        for trin, timer in ((3600, 35), (900, 12), (3600, 60)):
            S('sensor.wattlas_spotpris', '1', {'raw_today': [{'hour': utc(start // 3600 * 3600 + trin * k), 'price': round(rnd.uniform(-.5, 4), 3)} for k in range(int(timer * 3600 / trin))]})
            S('sensor.nul', '0', {'forecast': [{'datetime': utc(start // 3600 * 3600 + 900 * k), 'watts': 0} for k in range(4 * 80)]})
            S(SOL, 'sensor.nul'); nul = BE.prognose(BE.Laeser(hass), start)
            S(SOL, INGEN); uden = BE.prognose(BE.Laeser(hass), start)
            halve = int((start // 3600 * 3600 + timer * 3600 - start) / 1800)
            assert uden == nul and uden['pv'] == [0.0] * min(72, halve) and not uden['fejl'] and uden['intervaller'] == min(72, halve), (nu, trin, timer, uden)
        for daarlig in ('', 'unknown', 'unavailable', 'Ingen', 'ingen ', 'sensor.ingen', 'sensor.findes_ikke'):
            S(SOL, daarlig); assert BE.prognose(BE.Laeser(hass), start)['intervaller'] == 0, daarlig
        S('sensor.nul', 'unavailable'); S(SOL, 'sensor.nul'); assert BE.prognose(BE.Laeser(hass), start)['intervaller'] == 0
        # en pris, der mangler midt i, er stadig en fejl uden sol
        S(SOL, INGEN); S('sensor.wattlas_spotpris', '1', {'raw_today': [{'hour': utc(start // 3600 * 3600 + 3600 * k), 'price': 1} for k in range(12) if k not in (5, 6)]})
        assert BE.prognose(BE.Laeser(hass), start)['fejl'], 'hul i priserne'
    await hass.async_stop(force=True)
    print('Prognosen uden sol = 0 W hele vejen, kun ved det bevidste valg: OK')


async def spaerre():
    hass = await ny_hass(); S = hass.states.async_set
    for k in K.SPAERRE_TAL:
        S(f'number.wattlas_{k}', '10')
    S('text.wattlas_vejr_entitet', 'weather.test'); S('sensor.wattlas_spotpris', '1.2'); S('text.wattlas_workday_entitet', 'binary_sensor.a'); S('binary_sensor.a', 'on')
    S('sensor.sol', '1', {'forecast': []}); S('sensor.uden', '1')
    for sol, ok in ((INGEN, True), ('sensor.sol', True), ('', False), ('unknown', False), ('unavailable', False), ('sensor.uden', False), ('sensor.vaek', False), ('INGEN', False)):
        S(SOL, sol); v, a, _ = K.konfigureret(Laeser(hass))
        assert v is ok and a['mangler'] == ([] if ok else [SOL]), (sol, v, a)
    S(SOL, INGEN); S('sensor.wattlas_spotpris', 'unavailable'); assert not K.konfigureret(Laeser(hass))[0]  # (resten af spærren gælder stadig)
    await hass.async_stop(force=True)
    print('Startspærren uden sol: OK')


async def plan():
    """Hele bestillingen: præcis de samme kald til EMHASS og den lette hjerne som med en solprognose på 0 W – kun solprognosen er skiftet ud."""
    ur, utc_ur = dt_util.now, dt_util.utcnow; fast = ur(); dt_util.now = lambda tz=None: fast.astimezone(tz) if tz else fast; dt_util.utcnow = lambda: fast.astimezone(dt_util.UTC)  # (begge ure: skifter halvtimen undervejs, passer planen ellers ikke)
    ny, res = P.ny, {}
    try:
        for let in (False, True):
            for valg in ('nul', INGEN, 'unknown'):
                async def med(sc, rnd, valg=valg):
                    hass, log, h = await ny(sc, rnd); S = hass.states.async_set
                    fra = fast.timestamp() // 1800 * 1800 - 3600
                    S('sensor.helios', 'unavailable'); S('sensor.nul', '0', {'forecast': [{'datetime': utc(fra + 900 * k), 'watts': 0} for k in range(4 * 60)]})
                    S(SOL, 'sensor.nul' if valg == 'nul' else valg); await hass.async_block_till_done()
                    return hass, log, h
                P.ny = med
                res[let, valg] = await P.koer({'let': let, 'svar': lambda d: 200}, True, 7)
            nul, uden, tom = (res[let, v] for v in ('nul', INGEN, 'unknown'))
            assert uden['kald'] and uden['kald'] == nul['kald'] and uden['tal'] == nul['tal'] and len(uden['hændelser']) == 1, (let, uden['tal'], nul['tal'])
            pv = json.loads(uden['kald'][0][1])['pv_power_forecast']
            assert pv and set(pv) == {0.0}, pv
            assert not tom['kald'] and not tom['hændelser'], tom
    finally:
        P.ny = ny; dt_util.now, dt_util.utcnow = ur, utc_ur
    print('Planen uden sol (EMHASS og den lette hjerne) = en solprognose på 0 W, og uden valg ingen plan: OK')


async def opsaetning():
    hass, _ = await F.ny_hass('default_config:\n'); hass.states.async_set('sensor.min_inverter_pv_power', '0')
    hass.states.async_set('sensor.euro', '1', {'raw_today': [{'start': '2030-01-01T00:00:00+01:00', 'end': '2030-01-01T01:00:00+01:00', 'value': 1}], 'currency': 'EUR', 'unit': 'kWh'})
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'deye', 'hjerne': 'let'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.min_inverter_pv_power', 'inverter2': False})
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    assert r['step_id'] == 'forbindelser', r
    r = await fm.async_configure(r['flow_id'], {'vejr': 'weather.test'})  # hverken prognose eller valg
    assert r['errors'] == {'solprognose': 'sol_mangler'}, r
    r = await fm.async_configure(r['flow_id'], {'ingen_sol': True, 'vejr': 'weather.test', 'priser': 'sensor.euro'})  # resten af trinnet tjekkes stadig
    assert r['step_id'] == 'forbindelser' and r['errors'] == {'priser': 'priser_format'}, r
    r = await fm.async_configure(r['flow_id'], {'ingen_sol': True, 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        assert r.get('step_id') == t, r
        r = await fm.async_configure(r['flow_id'], F.TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    hass.states.async_set('binary_sensor.wattlas_konfigureret', 'off'); entry = await F.genindlaes(hass, genstart=True)  # (valget når indstillingen efter genstarten)
    assert entry.data['solprognose'] == INGEN and 'ingen_sol' not in entry.data and hass.states.get(SOL).state == INGEN, (entry.data, hass.states.get(SOL))
    # Konfigurer: valget vises, en solprognose kan vælges senere (og kræves, når krydset fjernes), og tilbage igen
    om = hass.config_entries.options
    async def skift(ud):
        r = await om.async_configure((await om.async_init(entry.entry_id))['flow_id'], {'next_step_id': 'forbindelser'})
        felter = {str(k): k for k in r['data_schema'].schema}
        vist = felter['ingen_sol'].default(), (felter['solprognose'].description or {}).get('suggested_value')
        r = await om.async_configure(r['flow_id'], {'vejr': 'weather.test', **ud}); await hass.async_block_till_done()
        return vist, r, hass.config_entries.async_entries('wattlas')[0].data['solprognose'], hass.states.get(SOL).state
    vist, r, gemt, st = await skift({'ingen_sol': False})
    assert vist == (True, None) and r['errors'] == {'solprognose': 'sol_mangler'} and gemt == st == INGEN, (vist, r, gemt, st)
    vist, r, gemt, st = await skift({'ingen_sol': False, 'solprognose': 'sensor.helios_power_now'})
    assert r['type'] == 'create_entry' and gemt == st == 'sensor.helios_power_now', (r, gemt, st)
    vist, r, gemt, st = await skift({'ingen_sol': True, 'solprognose': 'sensor.helios_power_now'})  # (krydset vinder over et felt, der stadig er udfyldt)
    assert vist == (False, 'sensor.helios_power_now') and r['type'] == 'create_entry' and gemt == st == INGEN, (vist, r, gemt, st)
    await hass.async_stop(force=True)
    for f in ('strings.json', 'translations/da.json', 'translations/en.json'):
        d = json.loads((REPO / 'custom_components/wattlas' / f).read_text(encoding='utf-8'))
        for del_ in ('config', 'options'):
            assert d[del_]['step']['forbindelser']['data']['ingen_sol'] and d[del_]['error']['sol_mangler'], (f, del_)
    print('Opsætning og Konfigurer: uden solceller, med sol senere og tilbage: OK')


async def tjek_og_rapport():
    hass = await ny_hass(); S = hass.states.async_set
    nu = datetime(2030, 3, 10, 19, 31, tzinfo=Z); ur = dt_util.now; dt_util.now = lambda tz=None: nu.astimezone(tz) if tz else nu
    try:
        d = lambda n: (nu.date() - timedelta(days=n)).isoformat()  # noqa: E731
        dag = {'pv': 0.0, 'last': 30.0, 'ind': 31.0, 'ud': 0.0, 'bat': 20.0, 'afl': 19.0, 'sparet': 20.0, 'koeb': 62.0, 'salg': 0.0, 'maal': 25.0}
        uge = lambda **k: [{'d': d(n), **dag, **k} for n in range(7, 0, -1)]  # noqa: E731
        S('number.wattlas_batteri_kwh', '10')
        for valg, pv, sol in ((INGEN, 0.0, False), (INGEN, 10.0, True), ('sensor.helios', 0.0, True)):  # (måler inverteren alligevel sol, vises den)
            S(SOL, valg); L = Laeser(hass); x = uge(pv=pv, last=30.0 + pv); u = I.summer(x, L); assert I.har_sol(L, u) is sol, (valg, pv)
            assert ('Salg af sol' in [r['navn'] for r in I.status([], {}, sol)]) is sol
        S(SOL, INGEN); L = Laeser(hass); skaev = I.find(uge(last=60.0), [], {}, L, nu.replace(hour=0, minute=0).timestamp())[0]
        assert [f['id'] for f in skaev] == ['maaling'] and 'Købt og afladet giver' in skaev[0]['tekst'] and not re.search('[Ss]ol(?!gt)', json.dumps(skaev, ensure_ascii=False)), skaev  # (målingerne tjekkes stadig)
        # ugerapporten
        kald = []; hass.bus.async_listen(OK.UGE_HAENDELSE, callback(lambda e: kald.append(e.data['tekst'])))
        async def besked(call): pass
        hass.services.async_register('wattlas', 'besked', besked)
        S(OK.REGNSKAB, 'ok', {'regnskab': {'current': {'import_cost': 5}}}); S('sensor.solcelle_sparet_i_dag', '5')
        for valg, pv, start in ((INGEN, 0, 'Ugens energi: batteriet sparede 25 kr.'), (INGEN, 9, 'Ugens energi: solcellerne producerede 9 kWh'), ('sensor.helios', 0, 'Ugens energi: solcellerne producerede 0 kWh')):
            S(SOL, valg); S('sensor.wattlas_i_dag_produktion', str(pv)); S('sensor.energi_dagslog', '1', {'dage': [{'d': d(1), 'sparet': 20, 'koeb': 9, 'pv': 0}]})
            kald.clear(); await OK.ugerapport(hass); await hass.async_block_till_done()
            assert len(kald) == 1 and kald[0].startswith(start), (valg, pv, kald)
    finally:
        dt_util.now = ur
    await hass.async_stop(force=True)
    print('Anlægstjek, AI-teksten og ugerapporten uden sol: OK')


PROEVE = r"""
import {reg, hass} from './dom.mjs'; await import('./plan.mjs'); await import('./kort.mjs'); const G = await import('./wattlas-3d.js');
const vent = ms => new Promise(r => setTimeout(r, ms)), tekst = h => h.replace(/<style>.*?<\/style>/s, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const t0 = Math.floor(Date.now() / 18e5) * 18e5, iso = i => new Date(t0 + i * 18e5).toISOString(), r = (n, f) => [...Array(12)].map((_, i) => ({date: iso(i), [n]: String(f(i))}));
const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, ig = ymd(new Date(Date.now() - 864e5));
const st = (sol, pv, ekstra = {}) => ({'text.wattlas_solprognose_entitet': sol, 'sensor.emhass_solproduktion_samlet': pv, 'binary_sensor.wattlas_konfigureret': 'on', 'binary_sensor.wattlas_forbindelse': 'on',
  'switch.wattlas_avanceret': 'on', 'date.solcelle_start_dato': '2030-01-01', 'number.wattlas_batteri_kwh': 30, 'number.wattlas_reserve': 15, 'number.wattlas_slut_soc': 30, 'sensor.emhass_m_load_w_totalpower': 900,
  'sensor.emhass_m_battery_power': 900, 'sensor.wattlas_lader': {state: 'ok', attributes: {tid: new Date().toISOString()}}, 'select.wattlas_lader_tilstand': 'klar', 'number.wattlas_skaansom_ladeeffekt_w': 0, 'number.wattlas_lader_sol_maal': 80, 'switch.wattlas_varmtvand': 'on',
  'sensor.p_batt_forecast': {state: '0', attributes: {battery_scheduled_power: r('p_batt_forecast', i => i < 4 ? -3000 : 900)}}, 'sensor.p_load_forecast': {state: '0', attributes: {forecasts: r('p_load_forecast', () => 900)}},
  'sensor.p_pv_forecast': {state: '0', attributes: {forecasts: r('p_pv_forecast', () => +pv)}}, 'sensor.p_grid_forecast': {state: '0', attributes: {forecasts: r('p_grid_forecast', i => i < 4 ? 3900 : 0)}},
  'sensor.soc_batt_forecast': {state: '0', attributes: {battery_scheduled_soc: r('soc_batt_forecast', i => 40 + i)}}, 'sensor.unit_load_cost': {state: '0', attributes: {unit_load_cost_forecasts: r('unit_load_cost', () => 2)}},
  'sensor.unit_prod_price': {state: '0', attributes: {unit_prod_price_forecasts: r('unit_prod_price', () => 1)}}, 'sensor.emhass_planvalg': {state: 'Frisk', attributes: {generated: Date.now() / 1000 - 60, age_minutes: 1}}, 'sensor.optim_status': 'Optimal',
  'sensor.wattlas_dagsplan': {state: ig, attributes: {plan: []}}, 'sensor.wattlas_anlaegstjek': {state: '2030-03-10T08:20:00+01:00', attributes: {fra: '2030-03-04', til: '2030-03-10', f: {dage: 0}, fund: [{id: 'maaling', titel: 'T', tekst: 'X', goer: 'Y'}], tjek: [], spoerg: '', svar: null,
    u: {dage: 7, sparet: 140, koeb: 462, kr_kwh: 2, ind: 231, ud: 0, pv: 0, last: 210, bat: 140, afl: 130}}}, ...ekstra});
const App = reg.get('energi-app-card'), Plan = reg.get('emhass-plan-card'), T = ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol', 'styring', 'lader', 'regler', 'overvaagning', 'tjek', 'teknik'];
const dage = pv => [...Array(40)].map((_, i) => ({d: ymd(new Date(Date.now() - (40 - i) * 864e5)), pv, b: 30, s: 0, ch: 20, dis: 19, bl: 10, bs: 0, bh: 20}));
const kort = async (tab, s, pv = 0) => { globalThis.location.hash = '#' + tab; const k = new App(); k.setConfig({tabs: T}); k.hass = hass(s, {callWS: async m => m.type === 'call_service' ? {response: {dage: dage(pv)}} : {}}); await vent(25); k._last = 0; k._render(); return k.shadowRoot.innerHTML; };
const plan = s => { const k = new Plan(); k.setConfig({}); k.hass = hass(s); return k.shadowRoot.innerHTML; };
const fane = h => [...(h.match(/<nav>.*?<\/nav>/s) || [''])[0].matchAll(/data-v="(\w+)"/g)].map(m => m[1]);
const ud = {sol: {}, uden: {}, maalt: {}, skaev: []};
for (const t of T) for (const [navn, s] of [['sol', st('sensor.helios', 0)], ['uden', st('ingen', 0)], ['maalt', st('ingen', 900)]]) { const h = await kort(t, s);
  ud[navn][t] = [...tekst(h).matchAll(/.{0,25}(?:\b[Ss]ol|SOL|[Pp]roduktion|[Pp]roducere|[Ee]genproduk|[Ss]olar).{0,25}/g)].map(m => m[0]); if (/NaN|undefined|\[object/.test(h)) ud.skaev.push([navn, t, /.{30}(NaN|undefined|\[object).{20}/.exec(h)?.[0]]); if (t === 'live') ud[navn].faner = fane(h); }
for (const [navn, s] of [['sol', st('sensor.helios', 0)], ['uden', st('ingen', 0)], ['maalt', st('ingen', 900)]]) { const h = plan(s); ud[navn].planlogik = [...tekst(h).matchAll(/.{0,25}(?:\b[Ss]ol|Helios).{0,25}/g)].map(m => m[0]); ud[navn].bestaaet = tekst(h).match(/(\d)\/(\d) tjek/)?.slice(1).join('/'); if (/NaN|undefined/.test(h)) ud.skaev.push([navn, 'planlogik']); }
ud.gamle = /Mest produceret|Placeringer/.test(tekst(await kort('historik', st('ingen', 0), 12)));  // (solceller, der er taget ned: historikken bliver)
ud.valgt = [await kort('lader', st('ingen', 0, {'select.wattlas_lader_tilstand': 'sol'})), await kort('lader', st('ingen', 0))].map(h => h.includes('data-v="sol"') && /data-a="lt"[^>]*data-v="sol"/.test(h));
ud.regel = (await kort('regler', st('ingen', 0, {'sensor.wattlas_regler': {state: '1', attributes: {regler: [{navn: 'X', type: 'solsalg_stop', aktiv: true, fra: '08:00', til: '09:00', dage: 'alle'}]}}}))).includes('Stop solsalg');
const bil = {'text.wattlas_elbil_entitet': 'sensor.bil', 'switch.wattlas_elbil_hold': 'on', 'sensor.wattlas_lader': {state: 'unknown', attributes: {}}};
const aflad = {'sensor.p_batt_forecast': {state: '0', attributes: {battery_scheduled_power: r('p_batt_forecast', i => i < 4 ? 5000 : 900)}}, 'sensor.p_grid_forecast': {state: '0', attributes: {forecasts: r('p_grid_forecast', i => i < 4 ? -4100 : 0)}}};
ud.tekster = []; for (const [i, v] of ['ingen', 'sensor.helios'].entries()) { const s = tekst(await kort('styring', st(v, 0, bil))), p = tekst(plan(st(v, 0, aflad)));
  ud.tekster[i] = [/Elbil: kun fra elnettet/.test(s) && /Skånsom ladning/.test(s) && /fyldes igen billigere/.test(p) && /allerede betalt/.test(p), /fra nettet og solen/.test(s), /Solen lader som før/.test(s), /\(sol eller billig/.test(p), /betalt \(eller sol\)/.test(p)]; }
ud.enkel = fane(await kort('live', st('ingen', 0, {'switch.wattlas_avanceret': 'off'})));
ud.graf = ['ingen', 'sensor.helios'].map(v => G.MAAL.sol.med(() => ({state: v}))); ud.graf.push(G.MAAL.sol.med(() => undefined));
console.log(JSON.stringify(ud)); process.exit(0);
"""


def kortene():
    node = shutil.which('node')
    if not node:
        print('(node findes ikke – kortene uden sol ikke prøvet)'); return
    kilde = (REPO / 'tests/test_kort_historik.py').read_text(encoding='utf-8')
    www = REPO / 'custom_components/wattlas/payload/www'
    for f in ('energi-app-card.js', 'emhass-plan-card.js', 'wattlas-3d.js'):
        assert f"text.wattlas_solprognose_entitet')?.state !== '{INGEN}'" in (www / f).read_text(encoding='utf-8').replace("['text.wattlas_solprognose_entitet']", "text.wattlas_solprognose_entitet')"), f
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        for navn, t in (('dom.mjs', kilde.split('DOM2 = r"""')[1].split('"""')[0]), ('proeve.mjs', PROEVE), ('package.json', '{"type": "module"}')):
            (d / navn).write_text(t, encoding='utf-8')
        for fra, til in (('energi-app-card.js', 'kort.mjs'), ('emhass-plan-card.js', 'plan.mjs'), ('wattlas-3d.js', 'wattlas-3d.js')):
            shutil.copy(www / fra, d / til)
        p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=90)
    assert p.returncode == 0, p.stderr[-2000:]
    ud = json.loads(p.stdout.strip().splitlines()[-1])
    if '--vis' in sys.argv:
        print(json.dumps(ud, ensure_ascii=False, indent=1))
    assert not ud['skaev'], ud['skaev']
    alle = ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol', 'styring', 'lader', 'regler', 'overvaagning', 'tjek', 'teknik']
    # uden sol står der intet om sol noget sted (Solgt er ikke sol; Teknik viser inverterens rå tal; tabellen i Planens logik siger valget) – med sol står det hele der
    # stadig, og måler inverteren sol alligevel, kommer det hele frem igen
    ord_ = lambda x, f: [m for m in ud[x][f] if re.search(r'[Ss]ol(?!gt)|SOL|rodu[ck]', m)]  # noqa: E731
    assert {f: ord_('uden', f) for f in alle if f != 'teknik' and ord_('uden', f)} == {}, {f: ord_('uden', f) for f in alle}
    assert all('Ingen solceller' in m for m in ord_('uden', 'planlogik')) and ord_('uden', 'planlogik'), ud['uden']['planlogik']
    for x in ('sol', 'maalt'):
        mangler = [f for f in ('live', 'okonomi', 'historik', 'sol', 'styring', 'lader', 'tjek', 'planlogik') if len(ord_(x, f)) < 2 + (f in ('historik', 'styring'))]
        assert not mangler and ud[x]['faner'] == ud['uden']['faner'] == alle, (x, mangler, ud[x]['faner'])
    n, i = (tuple(map(int, ud[x]['bestaaet'].split('/'))) for x in ('sol', 'uden'))
    assert i == (n[0] - 1, n[1] - 1), ('Planens logik: kun tjekket af solsalg er væk', n, i)
    assert ud['gamle'] and ud['valgt'] == [True, False] and ud['regel'], ('det, der er valgt eller målt før, skjules ikke', ud['gamle'], ud['valgt'], ud['regel'])
    assert 'sol' not in ud['enkel'] and 'live' in ud['enkel'], ('uden sol og uden avanceret er fanen tom – den vises ikke', ud['enkel'])
    assert ud['tekster'] == [[True, False, False, False, False], [True] * 5], ud['tekster']
    assert ud['graf'] == [False, True, True], ud['graf']
    print('Kortene uden sol: OK')


async def main():
    if '--kort' not in sys.argv:
        await prognose(); await spaerre(); await plan(); await opsaetning(); await tjek_og_rapport()
    kortene()


if __name__ == '__main__':
    asyncio.run(main())
