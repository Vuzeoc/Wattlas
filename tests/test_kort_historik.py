# Audit 4/12 E1: kortets historik henter det hele igen, når appen har stået åben over et døgn uden at hente (bærbar i dvale fredag → mandag).
# Det byggede kort køres i node med en lille falsk browser. Kør: python tests/test_kort_historik.py
import os, pathlib, re, shutil, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
node = shutil.which('node')
os.environ['TZ'] = 'Europe/Copenhagen'  # kortet viser browserens egen tid (GitHub kører i UTC)
if not node:
    print('(node findes ikke – kortets historik ikke prøvet)')
    sys.exit(0)
DOM = r"""
export const reg = new Map();
class Shadow { constructor() { this._h = ''; } set innerHTML(v) { this._h = v; } get innerHTML() { return this._h; } addEventListener() {}
  querySelector(s) { return s === '.app' ? {clientWidth: 1200} : null; } }
globalThis.HTMLElement = class { constructor() { this.style = {}; } attachShadow() { return this.shadowRoot = new Shadow(); } get clientWidth() { return 1200; } dispatchEvent() {} };
globalThis.customElements = {get: n => reg.get(n), define(n, c) { reg.set(n, c); }, whenDefined: () => new Promise(() => {})};
globalThis.window = globalThis; globalThis.scrollTo = () => {};
globalThis.document = {scrollingElement: {scrollTop: 0}, createElement: t => new (reg.get(t))()};
globalThis.requestAnimationFrame = f => setTimeout(f, 0); globalThis.getComputedStyle = () => ({overflowY: 'visible'});
globalThis.location = {hash: ''}; globalThis.history = {replaceState() {}}; console.info = () => {};
"""
PROEVE = r"""
import './dom.mjs';
const Rigtig = Date; let falsk = new Rigtig(2030, 10, 22, 22, 50).getTime();  // fredag kl. 22:50
globalThis.Date = class extends Rigtig { constructor(...a) { a.length ? super(...a) : super(falsk); } static now() { return falsk; } };
await import('./kort.mjs');
const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const h = {states: {'date.solcelle_start_dato': {entity_id: 'date.solcelle_start_dato', state: '2030-11-20', attributes: {}}}, config: {time_zone: 'Europe/Copenhagen'},
  callService: async () => {}, callWS: async m => { if (m.type !== 'call_service') return {}; const nu = new Date(), dage = [];  // pv = timer af dagen, der er gået
    for (let d = new Date(m.service_data.start + 'T00:00'); ymd(d) <= ymd(nu); d.setDate(d.getDate() + 1))
      dage.push({d: ymd(d), pv: ymd(d) === ymd(nu) ? nu.getHours() + nu.getMinutes() / 60 : 24, b: 0, s: 0, ch: 0, dis: 0, bl: 0, bs: 0, bh: 0});
    return {response: {dage}}; }};
const vent = ms => new Promise(r => setTimeout(r, ms));
const kort = document.createElement('energi-app-card'); kort.setConfig({}); kort.hass = h; await vent(20);
falsk = new Rigtig(2030, 10, 22, 23, 0).getTime(); kort._dage = null; kort.hass = h; await vent(20);           // (10-minutters-uret)
falsk = new Rigtig(2030, 10, 25, 8, 0).getTime(); kort._dage = null; kort._last = 0; kort.hass = h; await vent(20);  // mandag, samme side
const m = Object.fromEntries(kort._dage.map(r => [r.d, r.pv]));
console.log(JSON.stringify([m['2030-11-22'], m['2030-11-23'], m['2030-11-24'], m['2030-11-25']]));
process.exit(0);
"""
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / 'dom.mjs').write_text(DOM, encoding='utf-8')
    (d / 'proeve.mjs').write_text(PROEVE, encoding='utf-8')
    shutil.copy(REPO / 'custom_components/wattlas/payload/www/energi-app-card.js', d / 'kort.mjs')
    p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=60)
assert p.returncode == 0, p.stderr[-2000:]
assert p.stdout.strip().splitlines()[-1] == '[24,24,24,8]', ('fredag hel, lørdag og søndag med, mandag 8 timer', p.stdout)
print('Kortets historik efter et døgn uden hentning (fredag → mandag): OK')

# Audit 5/12 C1–C9 + fanerne: de byggede kort med en lidt større falsk browser (plan-host, confirm, logbog der fejler)
DOM2 = r"""
export const reg = new Map();
class FakeEl { constructor() { this.children = []; } appendChild(c) { this.children.push(c); } }
class Shadow { constructor() { this._h = ''; this._host = null; this._l = {}; } set innerHTML(v) { this._h = v; this._host = v.includes('class="plan-host"') ? new FakeEl() : null; }
  get innerHTML() { return this._h; } addEventListener(t, f) { this._l[t] = f; }
  querySelector(s) { return s === '.plan-host' ? this._host : s === '.app' ? {clientWidth: 1200} : null; } }
globalThis.HTMLElement = class { constructor() { this.style = {}; } attachShadow() { return this.shadowRoot = new Shadow(); } get clientWidth() { return 1200; }
  get offsetHeight() { return 100; } dispatchEvent() {} };
globalThis.customElements = {get: n => reg.get(n), define(n, c) { reg.set(n, c); }, whenDefined: async () => {}};
globalThis.window = globalThis; globalThis.scrollTo = () => {};
globalThis.document = {scrollingElement: {scrollTop: 0, scrollHeight: 0, clientHeight: 0}, createElement: t => new (reg.get(t))()};
globalThis.requestAnimationFrame = f => setTimeout(f, 0); globalThis.getComputedStyle = () => ({overflowY: 'visible'});
globalThis.location = {hash: ''}; globalThis.history = {replaceState() {}}; globalThis.confirm = () => true; console.info = () => {};
export const hass = (states, ekstra = {}) => ({states: Object.fromEntries(Object.entries(states).map(([k, v]) => [k, typeof v === 'object' && v !== null && 'state' in v
    ? {entity_id: k, attributes: {}, last_changed: new Date().toISOString(), ...v} : {entity_id: k, state: String(v), attributes: {}, last_changed: new Date().toISOString()}])),
  config: {time_zone: 'Europe/Copenhagen'}, callWS: async m => { if (m.type === 'logbook/get_events') throw new Error('ingen logbog'); return m.type === 'call_service' ? {response: {dage: []}} : {}; },
  callService: async () => {}, ...ekstra});
"""
PROEVE2 = r"""
import {reg, hass} from './dom.mjs';
await import('./plan.mjs'); await import('./kort.mjs');
const vent = ms => new Promise(r => setTimeout(r, ms)), ud = {};
const tekst = h => h.replace(/<style>.*?<\/style>/s, '').replace(/<svg.*?<\/svg>/gs, '[svg]').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
// ---- Planens logik
const Plan = reg.get('emhass-plan-card');
const plan = (slots, ekstra = {}) => { const t0 = Math.floor(Date.now() / 1800e3) * 1800e3, iso = i => new Date(t0 + i * 1800e3).toISOString();
  const l = (k, n) => slots.map((s, i) => ({date: iso(i), [n]: String(s[k])}));
  const h = hass({'sensor.p_batt_forecast': {state: '0', attributes: {battery_scheduled_power: l('b', 'p_batt_forecast')}},
    'sensor.p_load_forecast': {state: '0', attributes: {forecasts: l('l', 'p_load_forecast')}}, 'sensor.p_pv_forecast': {state: '0', attributes: {forecasts: l('pv', 'p_pv_forecast')}},
    'sensor.p_grid_forecast': {state: '0', attributes: {forecasts: l('g', 'p_grid_forecast')}}, 'sensor.soc_batt_forecast': {state: '0', attributes: {battery_scheduled_soc: l('soc', 'soc_batt_forecast')}},
    'sensor.unit_load_cost': {state: '0', attributes: {unit_load_cost_forecasts: l('buy', 'unit_load_cost')}}, 'sensor.unit_prod_price': {state: '0', attributes: {unit_prod_price_forecasts: l('sell', 'unit_prod_price')}},
    'sensor.emhass_planvalg': {state: 'Frisk', attributes: {generated: Date.now() / 1000 - 60, age_minutes: 1}}, 'sensor.optim_status': 'Optimal',
    'number.wattlas_reserve': 15, 'number.wattlas_slut_soc': 30, 'number.wattlas_slid': 0.25, 'number.wattlas_batteri_kwh': 30, 'number.wattlas_maks_netimport_w': 11000, ...ekstra});
  const k = new Plan(); k.setConfig({}); k.hass = h; plan.k = k; return k.shadowRoot.innerHTML; };
const hvile = [...Array(8)].map((_, i) => ({b: i < 4 ? 1000 : 0, g: 200, pv: 0, l: 1200, soc: 16 - i, buy: 2, sell: 0.5}));  // slutter på 9 %
ud.c1 = tekst(plan(hvile, {'number.wattlas_reserve': 5, 'number.wattlas_slut_soc': 8})).match(/(\d)\/(\d) tjek bestået/)?.slice(1).join('/');
ud.c1b = tekst(plan(hvile, {'number.wattlas_reserve': 5, 'number.wattlas_slut_soc': 50})).includes('mindst 50 %');
const salg = [...Array(4)].map((_, i) => ({b: -4000, g: 5000, pv: 0, l: 1000, soc: 30 + 10 * i, buy: 0.5, sell: 0.4}))
  .concat([...Array(4)].map((_, i) => ({b: 4000, g: -3000, pv: 0, l: 1000, soc: 70 - 10 * i, buy: 3, sell: 3})));
const ef = {'switch.wattlas_batterisalg': {state: 'on', attributes: {arbejdstilstand: 'select.inv_work_mode'}}, 'select.inv_work_mode': {state: 'Zero Export To CT', attributes: {options: ['Export First', 'Zero Export To CT']}}};
const hs = plan(salg, ef);
ud.c6 = [hs.includes('fill="undefined"'), hs.includes('Batteriet sælger</span>'), /Den sælges[^<]*kl\./.test(hs), tekst(hs).includes('Hver netopladning tjener sig hjem efter tab og slid gevinst')];
ud.c7ja = tekst(hs).includes('Salg fra batteri Ja');
ud.c7nej = tekst(plan(salg, {'switch.wattlas_batterisalg': 'on'})).includes('Salg fra batteri Nej');  // kontakten tændt, kanalen kan ikke
// 1.1.1 Deye via ESPHome: salgsvalget er "Selling first" (kontaktens egenskab salgsvalg) – uden egenskaben gælder "Export First"
const esp = {'switch.wattlas_batterisalg': {state: 'on', attributes: {arbejdstilstand: 'select.inv_limit_control_mode', salgsvalg: 'Selling first'}},
  'select.inv_limit_control_mode': {state: 'Zero export to CT', attributes: {options: ['Selling first', 'Zero export to load', 'Zero export to CT']}}};
ud.c7esp = [tekst(plan(salg, esp)).includes('Salg fra batteri Ja'),
  tekst(plan(salg, {...esp, 'switch.wattlas_batterisalg': {state: 'on', attributes: {arbejdstilstand: 'select.inv_limit_control_mode'}}})).includes('Salg fra batteri Nej')];
// 1.1.1 SunMate: arbejdstilstanden er et tal (number, salg = 0) – vises, når 0 ligger mellem min og max
const sm = {'switch.wattlas_batterisalg': {state: 'on', attributes: {arbejdstilstand: 'number.inv_workmode', salgsvalg: '0'}}, 'number.inv_workmode': {state: '2.0', attributes: {min: 0, max: 2, step: 1}}};
const smUden = {...sm, 'number.inv_workmode': {state: '2.0', attributes: {min: 1, max: 2, step: 1}}};
ud.c7sm = [tekst(plan(salg, sm)).includes('Salg fra batteri Ja'), tekst(plan(salg, smUden)).includes('Salg fra batteri Nej')];
const lille = [...Array(8)].map((_, i) => ({b: 500, g: -400, pv: 0, l: 100, soc: 60 - i, buy: 3, sell: 3}));  // under styringens 600 W
ud.b6 = plan(lille, ef).includes('Batteriet sælger</b>');
// 1.1.5: batteriet forsyner, men nettet dækker en del – top på søjlen (1.1.10: grå, lilla er opladning) + forklaring; en halvtime uden netdel får ingen top
const delt = [...Array(4)].map((_, i) => ({b: 2900, g: i ? 0 : 200, pv: 0, l: i ? 2900 : 3100, soc: 80 - 8 * i, buy: 4, sell: 1}));
const hd = plan(delt);
// (21/12) boksen over graferne: halvtimens tal og handling, uden huller
const tipp = plan.k.tip(plan.k._S[0], true).replace(/<[^>]+>/g, ' ');
ud.tip = ['Batteriet forsyner huset', 'aflader 2,9 kW', 'køber 0,2 kW · net-andel 6 %', 'Hus', '80 %'].filter(x => !tipp.includes(x)).concat(/NaN|undefined/.test(tipp) ? [tipp] : []);
ud.tipramme = [(hd.match(/class="gw"/g) || []).length, hd.includes('touch-action:pan-y')];
ud.netdel = [(hd.match(/elnettet 0,2 kW<\/title>/g) || []).length, tekst(hd).includes('Elnettet dækker en del af huset (0,1 kWh kl.'), (tekst(plan(hvile)).match(/Elnettet dækker en del/g) || []).length];
const dele = [...hd.matchAll(/y="([\d.]+)" width="[\d.]+" height="([\d.]+)" rx="2" fill="(#\w+)" opacity=".85"><title>[^<]*elnettet 0,2 kW<\/title>/g)].map(m => [+m[1], +m[2], m[3]]);
// 1.1.13: elbilens plan – halvtime 1, 2 og 5 à 3600 W (mangler 4 kWh); batteriet forsyner huset i 5, og bilens køb er ikke husets del fra elnettet
ud.svag = [-343, -4000].map(b => { const g = plan([...Array(4)].map(() => ({b, g: 1000 - b, pv: 0, l: 1000, soc: 50, buy: 2, sell: 0.5}))); return [(g.match(/opacity=".35"/g) || []).length, g.includes('svag = under 1 kW')]; });
{ const S = [...Array(8)].map((_, i) => ({b: i === 5 ? 1000 : 0, g: (i === 5 ? 0 : 1000) + ([1, 2, 5].includes(i) ? 3600 : 0), pv: 0, l: 1000, soc: 50, buy: 2, sell: 0.5})), t0 = Math.floor(Date.now() / 1800e3) * 1800e3;
  const hm = i => { const x = new Date(t0 + i * 1800e3); return String(x.getHours()).padStart(2, '0') + ':' + String(x.getMinutes()).padStart(2, '0'); };
  const ev = (til, min, rest) => ({'select.wattlas_lader_tilstand': til, 'time.wattlas_lader_klar': '06:00:00', 'sensor.wattlas_lader': {state: 'venter', attributes: {rest_kwh: rest}},
    'sensor.wattlas_lader_plan': {state: '0', last_updated: new Date(Date.now() - min * 6e4).toISOString(), attributes: {deferrables_schedule: S.map((s, i) => ({date: new Date(t0 + i * 1800e3).toISOString(), wattlas_lader_plan: [1, 2, 5].includes(i) ? '3600.0' : '0.0'}))}}});
  const g = plan(S, ev('klar', 1, 4)), x = tekst(g), n = h => (h.match(/elbilen lader: 3,6 kW<\/title>/g) || []).length;
  ud.bil = [n(g), x.includes(`${hm(1)}–${hm(3)}, ${hm(5)}–${hm(6)}`), x.includes('Får 4,0 kWh til gns. 2,00 kr. pr. kWh, i alt ca. 8 kr.'), x.includes('klar kl. 06:00') && tekst(plan(S, {...ev('klar', 1, 4), 'sensor.wattlas_lader': {state: 'venter', attributes: {rest_kwh: 4, klar: '09:00'}}})).includes('klar kl. 09:00') && (u => u.includes('Den har ingen afgangstid') && !u.includes('klar kl.'))(tekst(plan(S, {...ev('klar', 1, 4), 'switch.wattlas_lader_afgang': 'off'}))), (g.match(/til elbilen: 3,6 kW/g) || []).length, !x.includes('Elnettet dækker en del'),
    x.includes('uden batteri 19 kr.'), n(plan(S, ev('lad_nu', 1, 4))), n(plan(S, ev('klar', 60, 4))), /lbilen/.test(tekst(plan(S))), /NaN|undefined/.test(g), tekst(plan(S, ev('klar', 1, null))).includes('Får 5,4 kWh'),
    ['Lader fra solen', 'Lader fra elnettet'].map(n => tekst(plan(S.map((s, i) => i === 1 ? {...s, b: -3000, pv: 4000, g: 3600} : s), ev('klar', 1, 4))).includes(n + ' i ')).join()]; }  // batteriet tager solen, bilen nettet
ud.opt = ['Optimal', 'Optimal (Incumbent)', 'Optimal (Relaxed)', 'Infeasible'].map(s => +tekst(plan(hvile, {'sensor.optim_status': s})).match(/(\d)\/\d tjek bestået/)[1]);
ud.netfarve = [dele.map(d => d[2]), Math.abs(dele[1][0] + dele[1][1] - dele[0][0]) < 0.01, dele[1][1] >= 3 && dele[0][1] > dele[1][1], hd.includes('Batteri forsyner (grå top')];
// ---- app-kortet
const App = reg.get('energi-app-card');
const kort = async (st, tab, tabs) => { globalThis.location.hash = '#' + tab; const k = new App(); k.setConfig({tabs}); k.hass = hass(st); await vent(30); k._last = 0; k._render(); return k.shadowRoot.innerHTML; };
const E = ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol'], S = ['styring', 'regler', 'overvaagning', 'teknik'];
const g = {'binary_sensor.wattlas_konfigureret': 'on', 'binary_sensor.wattlas_forbindelse': 'on', 'switch.wattlas_avanceret': 'on', 'date.solcelle_start_dato': '2030-01-01',
  'number.wattlas_batteri_kwh': 30, 'number.wattlas_reserve': 15, 'sensor.wattlas_lader': {state: 'ok', attributes: {tid: new Date().toISOString()}}};
const fane = h => [...(h.match(/<nav>.*?<\/nav>/s) || [''])[0].matchAll(/data-v="(\w+)"/g)].map(m => m[1]);
const tek = async s => (await kort({...g, 'sensor.optim_status': s}, 'overvaagning', S)).includes('class="pill ok">● EMHASS: ');
ud.optChip = [await tek('Optimal'), await tek('Optimal (Incumbent)'), await tek('Optimal (Relaxed)')];
ud.faneE = fane(await kort(g, 'live', E)); ud.faneS = fane(await kort(g, 'styring', S));
const sty = await kort({...g, 'switch.emhass_styring_aktiv': 'off', 'switch.emhass_har_overtaget': 'on'}, 'styring', S);
ud.link = /href="\/wattlas-energi#plan"/.test(sty); ud.c5 = tekst(sty).includes('ikke givet tilbage endnu');
ud.c5ok = tekst(await kort({...g, 'switch.emhass_styring_aktiv': 'off', 'switch.emhass_har_overtaget': 'off'}, 'styring', S)).includes('kører selvforbrug');
// 1.1.11: en styrekanal, der ikke er klar, er gul i skygge og rød, når Wattlas styrer; andre advarsler er røde også i skygge
const raekke = async (sk, ov, a) => ((await kort({...g, 'binary_sensor.emhass_ui_styrekanalfejl': 'off', [a]: 'on', 'switch.wattlas_skygge': sk, 'switch.emhass_har_overtaget': ov}, 'overvaagning', S)).match(/<li class="(warn|bad)">/) || [])[1];
ud.gul = [await raekke('on', 'off', 'binary_sensor.emhass_ui_styrekanalfejl'), await raekke('off', 'on', 'binary_sensor.emhass_ui_styrekanalfejl'),
          await raekke('on', 'on', 'binary_sensor.emhass_ui_styrekanalfejl'), await raekke('on', 'off', 'binary_sensor.emhass_ui_datafejl')];
ud.c4 = tekst(await kort({...g, 'text.emhass_ui_seneste_besked': '05/12 03:10 · Wattlas kan ikke stoppe salget · prøver igen'}, 'overvaagning', S)).includes('Wattlas kan ikke stoppe salget');
const m = {'sensor.emhass_solproduktion_samlet': 0, 'sensor.emhass_m_load_w_totalpower': 50, 'sensor.emhass_m_grid_out_total_power': -2918, 'sensor.emhass_m_battery_output_w_power': 3106,
  'sensor.emhass_m_battery_soc': 62, 'switch.wattlas_batterisalg_aktiv': 'on', ...ef};
ud.c8 = /Batteri → elnet/.test(await kort({...g, ...m}, 'live', E));
// valgt 6/12 (audit B): valget "Ved salg fra batteriet" på lader-siden – kun når batterisalget er slået til, og inverteren kan sælge
{ const l = {...g, 'select.wattlas_lader_tilstand': 'lad_nu', 'select.wattlas_lader_ved_salg': {state: 'vagt', attributes: {options: ['bil', 'vagt']}}};
  const med = await kort({...l, ...ef}, 'lader', S), uden = await kort(l, 'lader', S), std = await kort({...l, ...ef, 'select.wattlas_lader_ved_salg': 'bil'}, 'lader', S);
  ud.vedSalg = [med.includes('data-set="sel|select.wattlas_lader_ved_salg"'), /<option value="vagt" selected>Vagten venter under salg/.test(med),
    /<option value="bil" selected>Bilen går forud/.test(std), tekst(std).includes('holder salget fra batteriet pause'), uden.includes('wattlas_lader_ved_salg')]; }
const tog = async x => tekst(await kort({...g, ...x}, 'styring', S));
// 1.1.5 skånsom ladning: vises i avanceret eller når den er sat (med seneste valg fra den gemte plan); uden entiteten (ældre integration) ikke
ud.sk = [(await tog({'number.wattlas_skaansom_ladeeffekt_w': '0'})).includes('Skånsom ladning'),
  (await tog({'switch.wattlas_avanceret': 'off', 'number.wattlas_skaansom_ladeeffekt_w': '0'})).includes('Skånsom ladning'),
  (await tog({'switch.wattlas_avanceret': 'off', 'number.wattlas_skaansom_ladeeffekt_w': '5000', 'sensor.emhass_gemt_plan': {state: 'x', attributes: {skaansom: 'brugt (+4,4 s)'}}})).includes('seneste plan: brugt (+4,4 s)'),
  (await tog({})).includes('Skånsom ladning')];
ud.k10 = [(await tog(ef)).includes('Må sælge fra batteriet (eksperimentel)'), (await tog(esp)).includes('Må sælge fra batteriet (eksperimentel)'),
  (await tog({...esp, 'switch.wattlas_batterisalg': {state: 'on', attributes: {arbejdstilstand: 'select.inv_limit_control_mode'}}})).includes('Må sælge fra batteriet (eksperimentel)')];
ud.k10sm = [(await tog(sm)).includes('Må sælge fra batteriet (eksperimentel)'), (await tog(smUden)).includes('Må sælge fra batteriet (eksperimentel)'),
  tekst(await kort({...g, ...m, ...sm, 'switch.emhass_styring_aktiv': 'on'}, 'styring', S)).includes('(arbejdstilstand 0 (Selling first))')];
// 1.1.1 engangsregel: fra/til som dato og tid (datetime-local) i stedet for dage og klokkeslæt; en udløbet vises som udløbet
const nuS = Date.now() / 1000, rg = r => ({'sensor.wattlas_regler': {state: '1', attributes: {regler: [r]}}});
const r1 = await kort({...g, ...rg({aktiv: true, type: 'lad', start: nuS + 3600, slut: nuS + 7200, soc: 80, navn: 'E'})}, 'regler', S);
const r2 = await kort({...g, ...rg({aktiv: true, type: 'lad', start: nuS - 7200, slut: nuS - 60, soc: 80, navn: 'E'})}, 'regler', S);
ud.r11 = [(r1.match(/type="datetime-local"/g) || []).length, r1.includes('data-r="0|dage"'), r1.includes('Udløbet'), r2.includes('Udløbet'), r1.includes('data-a="rny1"')];
ud.k10live = tekst(await kort({...g, ...m, ...esp, 'switch.emhass_styring_aktiv': 'on'}, 'styring', S)).includes('(Selling first)');
ud.c8note = tekst(await kort({...g, ...m, 'sensor.energi_dagslog': {state: 'x', attributes: {dage: []}}}, 'okonomi', E)).includes('batteriets salg');
// ---- Solprognose: historikken slutter i går (kl. 00–01) – de to sidste hele dage, ikke i forgårs + dagen før
const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, dag = n => { const d = new Date(); d.setDate(d.getDate() + n); return ymd(d); };
const rk = (d, pv) => ({d, pv, b: 1, s: 1, ch: 1, dis: 1, bl: 0, bs: 0, bh: 1});
globalThis.location.hash = '#sol'; const k9 = new App(); k9.setConfig({tabs: E}); k9.hass = hass({...g, 'text.wattlas_solprognose_entitet': 'sensor.sol_power_now', 'sensor.sol_power_now': {state: '0', attributes: {forecast: []}}},
  {callWS: async x => x.type === 'call_service' ? {response: {dage: [rk(dag(-3), 5), rk(dag(-2), 6), rk(dag(-1), 7)]}} : {}}); await vent(50); k9._last = 0; k9._render();
const n9 = k9.shadowRoot.innerHTML; ud.c9 = [n9.includes(`${Number(dag(-1).slice(8))}/${Number(dag(-1).slice(5, 7))}`), n9.includes(`${Number(dag(-3).slice(8))}/${Number(dag(-3).slice(5, 7))}`)];
// review 1.1.2 fund 5: efter tjenestens svar (op til ca. 15 s) slippes et felt ikke – brugeren kan være i gang med at skrive i et andet
{ let svar; const sluppet = [], felt = n => ({tagName: 'INPUT', blur() { sluppet.push(n); }});
  const k5 = new App(); k5.setConfig({tabs: S}); k5.hass = hass(g, {callService: () => new Promise(r => { svar = r; })}); await vent(10);
  k5.shadowRoot.activeElement = felt('klik'); const p = k5._tilsidesaet('brug'); k5.shadowRoot.activeElement = felt('skriver'); svar(); await p;
  ud.f5 = [sluppet, k5._frisk > Date.now()]; }
// Fable-review 6/12 (1.1.2): "Sælg batteriet" i appen – knappen og målet kun med indstillingen til og en inverter, der kan; målet aldrig under
// reserven (også i kaldet); en regel af typen vises med, hvorfor den ikke gælder
{ const til = {...ef, 'number.wattlas_reserve': 35}, fra = {...til, 'switch.wattlas_batterisalg': {state: 'off', attributes: {arbejdstilstand: 'select.inv_work_mode'}}};
  const s1 = await kort({...g, ...til}, 'styring', S), s0 = await kort({...g, ...fra}, 'styring', S);
  globalThis.location.hash = '#styring'; const kald = [], k = new App(); k.setConfig({tabs: S});
  k.hass = hass({...g, ...til}, {callService: async (d, t, x) => { kald.push([d, t, x]); }}); await vent(10);
  await k._tilsidesaet('saelg');
  const rs = r => ({'sensor.wattlas_regler': {state: '1', attributes: {regler: [r]}}}), sr = {aktiv: true, type: 'saelg', dage: 'alle', fra: '17:00', til: '20:00', soc: 40, navn: 'S'};
  ud.s112 = [s1.includes('data-a="ts" data-v="saelg"'), s0.includes('data-a="ts" data-v="saelg"'), tekst(s1).includes('Reserven (35 %)'), s1.includes('data-a="ssoc" data-v="30"'),
    s1.includes('data-a="ssoc" data-v="50"'), kald.filter(x => x[1] === 'tilsidesaet').map(x => [x[2].tilstand, x[2].soc]),
    tekst(await kort({...g, ...til, ...rs(sr)}, 'regler', S)).includes('aldrig under reserven (35 %)'), tekst(await kort({...g, ...fra, ...rs(sr)}, 'regler', S)).includes('Gælder ikke')]; }
// Fable-review 6/12: med en reserve under 20 % er bunden Wattlas' egne 20 % – den kaldes ikke "Reserven (20 %)"
{ const s15 = tekst(await kort({...g, ...ef}, 'styring', S)), r15 = tekst(await kort({...g, ...ef, 'sensor.wattlas_regler': {state: '1', attributes: {regler: [{aktiv: true, type: 'saelg', dage: 'alle', fra: '17:00', til: '20:00', soc: 40, navn: 'S'}]}}}, 'regler', S));
  ud.bund = [s15.includes("20 % (Wattlas' laveste)"), s15.includes('Reserven ('), r15.includes("aldrig under 20 % (Wattlas' laveste)"), r15.includes('reserven (')]; }
// 1.1.2: efter et klik på en kontakt vises hver opdatering i 5 s – også den anden (kontaktens egen kom tit efter en anden entitets og blev sprunget over)
{ const sw = on => ({...g, ...ef, 'switch.wattlas_batterisalg': {state: on ? 'on' : 'off', attributes: {arbejdstilstand: 'select.inv_work_mode'}}});
  const har = k => /class="sw on" data-a="tog" data-v="switch.wattlas_batterisalg"/.test(k.shadowRoot.innerHTML);
  globalThis.location.hash = '#styring'; const k = new App(); k.setConfig({tabs: S}); k.hass = hass(sw(true)); await vent(10); k._last = 0; k._render();
  const foer = har(k);
  k._klik({target: {closest: () => ({dataset: {a: 'tog', v: 'switch.wattlas_batterisalg'}})}});
  k.hass = hass({...sw(true), 'sensor.emhass_m_battery_soc': 61});  // (en anden entitet først)
  k.hass = hass(sw(false));                                         // (kontaktens egen ændring, inden for 5 s)
  ud.frisk = [foer, har(k)]; }
// Fable-review 6/12: stormbanneret lover ikke fuldt batteri, mens en manuel tilsidesættelse gælder (den går forud – 1.1.2 giver én besked)
{ const storm = {'binary_sensor.wattlas_storm': {state: 'on', attributes: {tekst: 'Storm'}}, 'switch.emhass_har_overtaget': 'on', 'switch.emhass_styring_aktiv': 'on'};
  const ovr = t => ({'binary_sensor.wattlas_tilsidesaettelse_aktiv': {state: 'on', attributes: {tilstand: t, til: new Date(Date.now() + 36e5).toISOString(), lad_til: 50}}});
  const fuld = 'batteriet fyldes og holdes over 80 %', b = async x => tekst(await kort({...g, ...storm, ...x}, 'styring', S));
  ud.storm = [(await b({})).includes(fuld), (await b(ovr('gem'))).includes(fuld), (await b(ovr('gem'))).includes('din manuelle tilsidesættelse går forud'),
    (await b({...ef, ...ovr('saelg')})).includes(fuld), (await b({...ovr('saelg')})).includes(fuld)]; }
// review 1.1.1 F1 (havde ingen test): engangsreglen gemmes med dage: 'engang' (en ældre version læser den så som "aldrig", ikke "altid"),
// og en udløbet sendes ikke med, når reglerne gemmes
{ globalThis.location.hash = '#regler'; const ws = [], k = new App(); k.setConfig({tabs: S});
  k.hass = hass({...g, ...rg({aktiv: true, type: 'lad', start: nuS - 7200, slut: nuS - 60, soc: 80, navn: 'Udløbet'})},
    {callWS: async m => { ws.push(m); return m.type === 'call_service' ? {response: {dage: []}} : {}; }}); await vent(10);
  k._klik({target: {closest: () => ({dataset: {a: 'rny1'}})}});
  const ny1 = {...k._reglerUdkast()[0]};
  k._klik({target: {closest: () => ({dataset: {a: 'rgem'}})}}); await vent(10);
  const gemt = ws.find(m => m.event_type === 'wattlas_regler_gem')?.event_data.regler || [];
  ud.eng = [ny1.dage, ny1.start > nuS && ny1.slut === ny1.start + 7200, ny1.aktiv, gemt.map(r => r.navn)]; }
// beslutning E (valgt efter Fable-reviewet): engangsreglens tider er husets tidszone (som ferien), ikke enhedens – her et hus i Bangkok
// (UTC+7, ingen sommertid); og i København timen op til skiftet til vintertid (findes to gange: den første, sommertid) og efter skiftet i marts
{ const bkk = st => ({...hass(st), config: {time_zone: 'Asia/Bangkok'}}), e0 = Date.UTC(2030, 5, 1, 11, 0) / 1000;  // = kl. 18:00 i Bangkok
  globalThis.location.hash = '#regler'; const k = new App(); k.setConfig({tabs: S});
  k.hass = bkk({...g, ...rg({aktiv: true, type: 'lad', start: e0, slut: e0 + 7200, soc: 80, navn: 'E'})}); await vent(10); k._last = 0; k._render();
  const h = k.shadowRoot.innerHTML, vist = h.includes('data-r="0|start" value="2030-06-01T18:00"') && h.includes('data-r="0|slut" value="2030-06-01T20:00"');
  k.shadowRoot._l.change({target: {dataset: {r: '0|slut'}, value: '2030-06-01T21:30'}});
  const skrevet = k._reglerUdkast()[0].slut;
  k.shadowRoot._l.change({target: {dataset: {r: '0|start'}, value: ''}});
  const kbh = new App(); kbh.setConfig({tabs: S}); kbh.hass = hass(g);
  ud.hustid = [vist, skrevet === Date.UTC(2030, 5, 1, 14, 30) / 1000, k._reglerUdkast()[0].start, kbh.fraHusTid('2030-10-27T01:30') === Date.UTC(2030, 9, 26, 23, 30) / 1000,
    kbh.husTid(Date.UTC(2030, 2, 31, 1, 30)), kbh.fraHusTid('2030-03-31T03:30') === Date.UTC(2030, 2, 31, 1, 30) / 1000, kbh.fraHusTid('pjat')]; }
// Fable-review 6/12: en engangsregel uden "fra" (feltet ryddet) gælder aldrig – kortet siger det
{ const r0 = await kort({...g, ...rg({aktiv: true, type: 'lad', start: 0, slut: nuS + 7200, soc: 80, navn: 'E'})}, 'regler', S);
  const r3 = await kort({...g, ...rg({aktiv: true, type: 'lad', start: nuS + 7200, slut: nuS + 3600, soc: 80, navn: 'E'})}, 'regler', S);  // (review 1.1.1 F3: "til" før "fra")
  ud.r0 = [r0.includes('reglen gælder ellers aldrig'), r1.includes('reglen gælder ellers aldrig'), r3.includes('reglen gælder ellers aldrig')]; }
// Audit 7/12 fund 2, 5, 7, 8, 11, 12, 13: regler (mål, kladden, gem), hvad-hvis, kontakter, rullelister, højeste batteriniveau
{ globalThis.alert = m => ud.alerts.push(m); ud.alerts = [];
  const RA = {aktiv: true, type: 'gem', dage: 'alle', fra: '16:00', til: '21:00', navn: 'A'}, RB = {aktiv: false, type: 'saelg', dage: 'alle', fra: '17:00', til: '20:00', soc: 40, navn: 'B'};
  const ws = [], mk = async (st, x = {}) => { globalThis.location.hash = '#regler'; const k = new App(); k.setConfig({tabs: S});
    k.hass = hass({...g, ...ef, ...st}, {callWS: async m => { ws.push(m); return m.type === 'call_service' ? {response: {dage: []}} : {}; }, ...x}); await vent(10); k._last = 0; k._render(); return k; };
  const gem = async k => { const n = ws.length; k._klik({target: {closest: () => ({dataset: {a: 'rgem'}})}}); await vent(10); return ws.slice(n).filter(m => m.event_type === 'wattlas_regler_gem').map(m => m.event_data.regler.map(r => r.navn + ':' + r.soc)); };
  // fund 2: målet klemmes ved indtastning – tomt felt = 80 (ikke 0, som styringen gjorde til 20), 5 → 20, 150 → 100
  let k = await mk(rg(RB));
  const vist = k.shadowRoot.innerHTML.includes('data-r="0|soc" value="40"');
  const soc = v => { k.shadowRoot._l.change({target: {dataset: {r: '0|soc'}, value: v}}); return k._reglerUdkast()[0].soc; };
  ud.f2 = [soc(''), soc('5'), soc('150'), soc('37'), vist];
  // fund 5a: en anden enhed har gemt imens – gem afvises med en besked, intet sendes
  k = await mk(rg(RB)); k._klik({target: {closest: () => ({dataset: {a: 'rny'}})}});
  k._hass = hass({...g, ...ef, 'sensor.wattlas_regler': {state: '2', attributes: {regler: [RB, RA]}}}, {callWS: async m => { ws.push(m); return {}; }});
  ud.f5a = [await gem(k), ud.alerts.length];
  // fund 5b: reglerne ikke indlæst (HA starter) – gem afvises; men en ny installation (sensoren findes, ingen regler endnu) kan gemme
  k = await mk({}); k._klik({target: {closest: () => ({dataset: {a: 'rny'}})}});
  const tom = await mk({'sensor.wattlas_regler': 'unknown'}); tom._klik({target: {closest: () => ({dataset: {a: 'rny'}})}});
  ud.f5b = [await gem(k), ud.alerts.length, await gem(tom)];
  // fund 5c: slet og kontakten rammer den viste række – også når en frisk kopi (anden enhed) er kommet uden ny tegning
  k = await mk({'sensor.wattlas_regler': {state: '2', attributes: {regler: [RA, RB]}}});
  k._hass = hass({...g, ...ef, 'sensor.wattlas_regler': {state: '1', attributes: {regler: [RB]}}});  // (A slettet et andet sted – ikke tegnet endnu)
  k._klik({target: {closest: () => ({dataset: {a: 'rtog', v: '1'}})}});
  ud.f5c = k._reglerUdkast().map(r => r.navn + ':' + r.aktiv);
  k = await mk({'sensor.wattlas_regler': {state: '2', attributes: {regler: [RA, RB]}}});
  k._hass = hass({...g, ...ef, 'sensor.wattlas_regler': {state: '1', attributes: {regler: [RB]}}});
  k._klik({target: {closest: () => ({dataset: {a: 'rdel', v: '0'}})}});
  ud.f5d = k._reglerUdkast().map(r => r.navn); }
// fund 7: "beregner" låser kun knappen i 3 minutter
{ const hh = min => ({'text.wattlas_hvadhvis_status': {state: 'beregner 12:00', last_changed: new Date(Date.now() - min * 60000).toISOString()}});
  const kn = h => /data-a="hhrun" disabled/.test(h);
  ud.f7 = [kn(await kort({...g, ...hh(1)}, 'styring', S)), kn(await kort({...g, ...hh(4)}, 'styring', S))]; }
// fund 8: Brug disse indstillinger sammenligner med Home Assistants tal nu – anden gang sendes også (reserven står på 30, afprøvet 20)
// 1.1.5: "Maks. fra elnettet" (kW) sættes i planens ene importgrænse (W); 0 kW (ingen ekstra grænse i hvad-hvis) sættes ikke
for (const [n, kw] of [['f8', 17], ['f8b', 11], ['f8c', 0]]) { const kald = [], k = new App(); globalThis.location.hash = '#styring'; k.setConfig({tabs: S});
  k.hass = hass({...g, 'number.wattlas_reserve': 30, 'number.wattlas_slut_soc': 30, 'number.wattlas_maks_netimport_w': 17000, 'number.wattlas_slid': 0.25},
    {callService: async (d, t, x) => { kald.push([t, x.entity_id, x.value]); }}); await vent(10); k._last = 0; k._render();
  k._hhKoert = true; k._hhKoertMed = {reserve: 20, slut_soc: 30, max_net_kw: kw, slid: 0.25};
  k._klik({target: {closest: () => ({dataset: {a: 'hhapply'}})}});
  ud[n] = kald; }
{ const m = async v => /Maks. køb fra elnettet.*?<em>([^<]*)<\/em>/s.exec(await kort({...g, 'number.wattlas_maks_netimport_w': v}, 'styring', S))?.[1].trim();
  ud.imp = [await m(17000), await m(11000)]; }
// 1.1.5: − på Maks. køb fra elnettet går aldrig under 1000 W (et påkrævet tal – 0 stoppede Wattlas); andre tal til deres mindste
{ const kald = [], k = new App(); globalThis.location.hash = '#styring'; k.setConfig({tabs: S});
  const tal = v => ({state: String(v), attributes: {min: 0, max: 100000}});
  k.hass = hass({...g, 'number.wattlas_maks_netimport_w': tal(1000), 'number.wattlas_skaansom_ladeeffekt_w': tal(300)},
    {callService: async (d, t, x) => { kald.push([x.entity_id, x.value]); }}); await vent(10);
  for (const v of ['number.wattlas_maks_netimport_w|-500', 'number.wattlas_skaansom_ladeeffekt_w|-500']) k._klik({target: {closest: () => ({dataset: {a: 'num', v}})}});
  ud.impmin = kald; }
// 1.1.5 review 1: + på Maks. køb fra elnettet går aldrig over importloftet (uden loft: op som før)
for (const [n, loft] of [['impmax', 17000], ['impmax0', 0]]) { const kald = [], k = new App(); globalThis.location.hash = '#styring'; k.setConfig({tabs: S});
  const tal = v => ({state: String(v), attributes: {min: 0, max: 100000}});
  k.hass = hass({...g, 'number.wattlas_maks_netimport_w': tal(17000), 'number.wattlas_import_graense_w': tal(loft)},
    {callService: async (d, t, x) => { kald.push([x.entity_id, x.value]); }}); await vent(10);
  k._klik({target: {closest: () => ({dataset: {a: 'num', v: 'number.wattlas_maks_netimport_w|500'}})}});
  ud[n] = kald; }
// fund 11: kontakterne sender tænd/sluk efter det, der blev spurgt om – ikke "skift"; fund 12: en rulleliste opdaterer straks
{ const kald = [], k = new App(); globalThis.location.hash = '#styring'; k.setConfig({tabs: S});
  k.hass = hass({...g, 'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_skygge': 'off'}, {callService: async (d, t, x) => { kald.push([d, t, x.entity_id || x.option]); }}); await vent(10);
  k._klik({target: {closest: () => ({dataset: {a: 'tog', v: 'switch.emhass_styring_aktiv'}})}});
  k._klik({target: {closest: () => ({dataset: {a: 'tog', v: 'switch.wattlas_skygge'}})}});
  k._frisk = 0; k.shadowRoot._l.change({target: {dataset: {set: 'sel|select.wattlas_lader_ved_salg'}, value: 'vagt'}});
  ud.f11 = [kald, k._frisk > Date.now()]; }
// fund 13: Højeste batteriniveau vises, som planen bruger det (0 = 100 %, under 50 = 50 %)
{ const m = async v => /Højeste batteriniveau.*?<em>([^<]*)<\/em>/s.exec(await kort({...g, 'number.wattlas_maks_soc': v}, 'styring', S))?.[1].trim();
  ud.f13 = [await m(0), await m(30), await m(90)]; }
// udeladt: "Mest sparet på en dag" uden dage viser "–", ikke minus en milliard kr.
{ globalThis.location.hash = '#historik'; const k = new App(); k.setConfig({tabs: E}); k.sparetDage = () => ({}); k.hass = hass(g); await vent(30); k._last = 0; k._render();
  ud.rek = /Mest sparet på en dag.*?<em>([^<]*)<\/em>/s.exec(k.shadowRoot.innerHTML)?.[1].trim(); }
// 1.1.3: "Sidste uge" øverst på Økonomi fra sensor.wattlas_ugerapport; ingen rapport (eller skæv) = intet kort; teksten escapes
{ const ur = a => ({'sensor.wattlas_ugerapport': {state: '2030-03-10', attributes: a}}), ok = {fra: '2030-03-04', til: '2030-03-10', tekst: 'Ugens energi: <b>12</b> kr.'};
  const h = await kort({...g, ...ur(ok)}, 'okonomi', E), h0 = await kort(g, 'okonomi', E), h1 = await kort({...g, ...ur({...ok, fra: 'x'})}, 'okonomi', E);
  const h2 = await kort({...g, ...ur({fra: ok.fra, til: ok.til})}, 'okonomi', E);  // (uden tekst)
  ud.uge = [h.includes('Sidste uge · 4/3–10/3'), h.includes('&lt;b&gt;12&lt;/b&gt;'), h.indexOf('Sidste uge') < h.indexOf('Sparet i dag'), h0.includes('Sidste uge'), h1.includes('Sidste uge'), h2.includes('Sidste uge')]; }
// 1.1.11: Anlægstjek hos alle; Spørg AI kun med en valgt AI; al tekst udefra escapes; det, der ikke kunne tjekkes, er aldrig "normalt"
{ const S2 = ['styring', 'regler', 'overvaagning', 'tjek'], valgt = v => ({'text.wattlas_ai_entitet': {state: v, attributes: {}}});
  const uge = {dage: 7, sparet: 140, koeb: 462, kr_kwh: 2, ind: 231, ud: 7, pv: 70, last: 280, bat: 140, afl: null};
  const tj = s => ['A', 'B'].map((n, i) => ({navn: n, status: s[i], hvorfor: s[i] === 'mangler' ? 'Ikke tjekket: <u>ferie</u>' : ''}));
  const a = {fra: '2030-03-04', til: '2030-03-10', u: uge, f: {...uge, dage: 0}, fund: [], tjek: tj(['ok', 'ok']), };
  const F = {id: 'reserve', titel: '<i>T</i>', tekst: 'X', goer: 'Y'};
  const side = (x, v = 'ai_task.min') => kort({...g, ...valgt(v), ...(x ? {'sensor.wattlas_anlaegstjek': {state: '2030-03-10T08:20:00+01:00', attributes: {...a, ...x}}} : {})}, 'tjek', S2);
  const ok = await side({}), fund = await side({fund: [F], tjek: tj(['fund', 'ok'])}), alvor = await side({fund: [F, {...F, id: 'selvtjek'}]}), mg = await side({tjek: tj(['ok', 'mangler'])}), intet = await side({tjek: tj(['mangler', 'mangler'])}), uakt = await side({tjek: [{navn: 'A', status: 'ok', hvorfor: ''}, {navn: 'B', status: 'uaktuelt', hvorfor: 'Ikke aktuelt: <u>lav</u>'}]});
  const uden = await side({}, ''), ny = await side(null, '');
  ud.tjek = [ok.includes('Alt ser normalt ud') && ok.includes('4/3–10/3') && ok.includes('140 kr.') && !/NaN|undefined|null/.test(ok), !ok.includes('data-a="spai"'),
    fund.includes('lagt mærke til én ting') && fund.includes('&lt;i&gt;T') && !fund.includes('Alt ser normalt') && !fund.includes('class="bad"'), alvor.includes('Batteriet får for lidt strøm') && alvor.includes('class="bad"'),
    mg.includes('i det, der kunne tjekkes') && !mg.includes('Alt ser normalt') && mg.includes('Ikke tjekket. &lt;u&gt;ferie'), intet.includes('ikke målinger nok endnu') && !intet.includes('Ingen afvigelser'),
    uden.includes('Alt ser normalt ud') && !uden.includes('data-a="spai"') && uden.includes('Konfigurer → AI'), uakt.includes('Alt ser normalt ud') && uakt.includes('Ikke aktuelt: &lt;u&gt;lav') && uakt.split('Ingen afvigelser').length === 2, ny.includes('Intet er tjekket endnu') && !ny.includes('Alt ser normalt')];
  // AI-kortet (ai_status): det, AI'en og udbyderen har skrevet, escapes; Wattlas' regnestykke står først; slået fra, fejl og "intet nyt" siges ligeud
  const O = {til: true, tit: 'daglig', ekstra: true, maks: 2, omfang: 'normal', ai: 'Min <u>AI</u>', i_gang: false, sidst: null, naeste: '2030-03-11T09:30:00+01:00', fejl: 0, i_dag: 1, maaned: 7, gemmes: true};
  const sv = {t: '2030-03-10T08:20:00+01:00', art: 'planlagt', ai: 'ai_task.min', fejl: '', forklaring: '', fund: [], forkastet: 0, spoerg: 'SENDT <b>1</b>'}, AF = {titel: 'T<i>', alvor: 'advarsel', hvorfor: 'H<i>', tekst: 'E<i>'};
  globalThis.location.hash = '#tjek'; const ws = [];
  const ai = async (o, v = 'ai_task.min', klar = 1) => { const k = new App(); k.setConfig({tabs: S2}); const h = hass({...g, ...valgt(v), 'sensor.wattlas_anlaegstjek': {state: 'x', attributes: a}}, {services: klar ? {wattlas: {ai_status: {}}} : {},
    callWS: async m => { if (m.service !== 'ai_status') return {}; ws.push(m.service_data.vis); if (!o) throw new Error('x'); return {response: m.service_data.vis ? {...o, tekst: 'NU <b>2</b>'} : o}; }}); k.hass = h; await vent(20); k._last = 0; k._render(); return [k, h, k.shadowRoot.innerHTML]; };
  const A = async o => (await ai(o))[2], i0_ = await A(O), f0 = await A({...O, sidst: {...sv, fund: [AF], forklaring: 'F<i>', forkastet: 2}}), t0 = await A({...O, sidst: sv}), e0 = await A({...O, fejl: 3, sidst: {...sv, fejl: 'E<b>'}});
  const n0 = ws.length, fra = await A({...O, til: false}), nej = await A(null), gem = await A({...O, gemmes: false, naeste: null}), gang = await A({...O, i_gang: true}), ikke = (await ai(O, ''))[2], gl = (await ai(O, 'ai_task.min', 0))[2];
  ud.ai = [i0_.includes('ikke spurgt endnu') && i0_.includes('Min &lt;u&gt;AI') && i0_.includes('Dagligt, og højst 2 ekstra') && i0_.includes('11/3 kl. 09.30') && i0_.includes('1 i dag, 7 denne måned') && i0_.includes('kan ikke ændre eller styre noget') && !/NaN|undefined|null/.test(i0_),
    f0.includes('T&lt;i&gt;') && f0.includes('H&lt;i&gt;') && f0.includes('ens gæt på årsagen: E&lt;i&gt;') && f0.includes('F&lt;i&gt;') && !/[THEF]<i>/.test(f0) && f0.indexOf('H&lt;i') < f0.indexOf('E&lt;i') && f0.includes('Advarsel: Wattlas har regnet det efter') && f0.includes('2 ting blev smidt væk'),
    t0.includes('Det betyder ikke, at alt er i orden') && !t0.includes('smidt væk'), e0.includes('E&lt;b&gt; 10/3 kl. 08.20') && e0.includes('3 gange i træk') && !e0.includes('alt er i orden'),
    n0 === 4, fra.includes('AI er slået fra') && !fra.includes('data-a="spai"'), nej.includes('Kunne ikke hentes'), gem.includes('Wattlas spørger kun, når du trykker') && !gem.includes('Næste gang'), gang.includes('data-a="spai" disabled'),
    !ikke.includes('data-a="spai"') && ikke.includes('Konfigurer → AI'), !gl.includes('data-a="spai"')];
  // knappen: låst, mens der spørges, ét kald, og åben igen bagefter – også hvis kaldet fejler. Teksten vises og skjules
  const [k, hs] = await ai({...O, sidst: sv}); let slut, n = 0; hs.callService = (d, s) => { if (s === 'spoerg_ai') n++; return new Promise((_, nej_) => { slut = nej_; }); };
  const tryk = (x, v) => k._klik({target: {closest: () => ({dataset: {a: x, v}})}}), html = () => { k._last = 0; k._render(); return k.shadowRoot.innerHTML; };
  tryk('spai'); tryk('spai'); const laast = html(); slut(new Error('x')); await vent(10); const fri = html(); tryk('aivis'); html(); await vent(10); const vist = html(); tryk('aivis'); html(); await vent(10);
  ud.spai = [n, laast.includes('data-a="spai" disabled'), !fri.includes('data-a="spai" disabled'), vist.includes('NU &lt;b&gt;2') && vist.includes('SENDT &lt;b&gt;1') && !vist.includes('<b>2</b>'), !html().includes('NU &lt;b'), ws.at(-1) === false];
  // en lavere opladning, der ikke er overstået, står øverst – også uden historikken
  const T = (fra, til, normale) => ({fra, til, dage: 3, hoejest: 43, normalt: 92.5, normale}), i0 = tekst(await side({tidligere: [T('2030-03-05', '2030-03-07', 1)]})), o0 = tekst(await side({tidligere: [T('2030-03-05', '2030-03-07', 2)]}));
  ud.tidl = [i0.includes('Lavere opladning end normalt 5/3–7/3') && !i0.includes('Alt ser normalt ud'), o0.includes('Alt ser normalt ud') && !o0.includes('Lavere opladning') && !o0.includes('Historik (')];
  for (const [n, med] of [[0, true], [2, false]]) ud.tidl.push((await side({fund: [{id: 'selvtjek', titel: 'T', tekst: 'X', goer: 'G'}], tidligere: [T('2030-03-05', '2030-03-07', n)]})).includes('Har du selv valgt det lavere niveau') === med);
  // historikken: hentes én gang pr. ændring, filtre, detaljer, valg; al tekst udefra escapes; en fejl siges
  { const d0 = n => new Date(Date.now() - n * 864e5).toISOString(), tom = {niveau: 'A', enhed: '', kilde: 'beregning', maalt: null, grundlag: '', goer: '', ai: null, aarsager: [], bekraeftet: true, laest: true, kendt: '', ignoreret: null, fejlagtig: null, beskeder: [], udeladt: 0};
    const H = [{...tom, id: 'a1', noegle: 'emhass_ui_selvtjek', titel: '<b>Lidt strøm</b>', omraade: 'Batteri', alvor: 'advarsel', niveau: 'B', status: 'aktiv', laest: false, perioder: [[d0(2), null]], maalt: {hvad: 'Højeste niveau', forventet: 92.5, maalt: 43, enhed: '%'}, grundlag: '<i>G</i>',
        kendt: '"><img src=x>', beskeder: [{t: d0(2), titel: 'Kontrollér: <u>x</u>', tekst: 'Linje 1\n<script>2', n: 3, sidst: d0(1)}]},
      {...tom, id: 'b2', noegle: 'rep_tarif', titel: 'Tarif', omraade: 'Plan og priser', alvor: 'fejl', status: 'overstaaet', afsluttet_af: 'dig', perioder: [[d0(60), d0(59)], [d0(41), d0(40)]]}, {...tom, id: 'c3', noegle: 'y', titel: 'Streng', omraade: 'Solceller', enhed: 'Inverter 2', alvor: 'observation', status: 'ignoreret', niveau: 'B', ignoreret: {t: d0(1), tekst: ''}, fejlagtig: {t: d0(1), tekst: 'skygge'}, perioder: [[d0(3), null]]},
      ...Array.from({length: 12}, (_, i) => ({...tom, id: 'z' + i, noegle: 'z', titel: 'Nummer ' + i, omraade: 'Rapport', alvor: 'information', status: 'overstaaet', perioder: [Array(2).fill(d0(100 + i))]}))];
    // øverst på siden: det, der er i gang i historikken, står aldrig bag et "Alt ser normalt ud"
    const top = async (l, x = {}) => { globalThis.location.hash = '#tjek'; const k = new App(); k.setConfig({tabs: S2}); k.hass = hass({...g, 'sensor.wattlas_anlaegstjek': {state: 'x', attributes: {...a, ...x}}, 'sensor.wattlas_haendelser': {state: '1', attributes: {t: 1, gemmes: true}}},
        {callWS: async m => { if (m.service === 'haendelser') { if (!l) throw new Error('x'); return {response: {haendelser: l}}; } return {}; }}); await vent(30); k._last = 0; k._render(); return /<li>.*?<b>(.*?)<\/b>/s.exec(k.shadowRoot.innerHTML)[1]; };
    const V = (alvor, x = {}) => ({...tom, id: 'v', noegle: 'ov_x', titel: 'Batteri 2 <i>', omraade: 'Batteri', alvor, status: 'aktiv', perioder: [[d0(2), null]], ...x}), LAV = {...V('advarsel'), noegle: 'emhass_ui_selvtjek'};
    ud.top = [await top([V('advarsel'), V('observation')]), await top([V('advarsel'), V('fejl')], {fund: [{id: 'r', titel: 'T', tekst: 'X', goer: 'Y'}]}), await top([V('observation')]), await top([V('observation')], {fund: [{id: 'r', titel: 'T', tekst: 'X', goer: 'Y'}]}), await top([V('information'), V('advarsel', {status: 'overstaaet'}), V('advarsel', {status: 'ignoreret'})]),
      await top(null), await top([LAV], {tidligere: [T('2030-03-05', '2030-03-07', 0)]}), await top([LAV])];
    const ws = [], ks = []; let svar = () => ({response: {haendelser: JSON.parse(JSON.stringify(H))}});
    const S = (t, x = {}) => hass({...g, 'sensor.wattlas_anlaegstjek': {state: '2030-03-10T08:20:00+01:00', attributes: {...a, tidligere: [T('2030-03-05', '2030-03-07', 0)]}}, 'sensor.wattlas_haendelser': {state: '1', attributes: {t, gemmes: true, ...x}}, 'number.wattlas_historik_maaneder': '24'},
      {callWS: async m => { if (m.type === 'call_service' && m.service === 'haendelser') { ws.push(m); return svar(); } return m.type === 'call_service' ? {response: {dage: []}} : {}; }, callService: async (...x) => { ks.push(x); }});
    globalThis.location.hash = '#tjek'; const x = new App(); x.setConfig({tabs: S2}); x.hass = S(1); await vent(30);
    const html = () => { x._last = 0; x._render(); return x.shadowRoot.innerHTML; }, his = () => { const h = html(); return h.slice(h.indexOf('class="his"'), h.indexOf('class="card graf"')); }, tryk = (k, v) => x._klik({target: {closest: () => ({dataset: {a: k, v}})}}), antal = h => (h.match(/data-a="his"/g) || []).length;
    const hl = his(); tryk('hislaest'); const h0 = his(), n0 = ws.length; html(); x.hass = S(1); await vent(10); const n1 = ws.length; x._last = 0; x.hass = S(2); await vent(10); const n2 = ws.length;
    ud.his = [n0 === 1 && n1 === 1 && n2 === 2 && ws[0].return_response === true, h0.includes('Historik (1 ulæst)') && antal(h0) === 10 && (h0.match(/>Besked · /g) || []).length === 7 && (h0.match(/mdi:check-circle/g) || []).length === 1 && h0.includes('Afsluttet af dig · Bekræftet') && h0.includes('Vis flere (5)') && h0.includes('24 måneder') && !/NaN|undefined|null/.test(h0), h0.includes('&lt;b&gt;Lidt strøm') && !h0.includes('<b>Lidt strøm</b>') && !h0.includes('Linje 1') && h0.includes('2 gange') && h0.includes('Inverter 2')];
    // læste er foldet væk, til man beder om dem (hl = før trykket); knappen siger, hvor mange der stadig er i gang
    ud.his.push(antal(hl) === 1 && hl.includes('Lidt strøm') && hl.includes('Vis læste (14)') && !hl.includes('Vis flere') && h0.includes('Skjul læste'));
    tryk('hismere'); ud.his.push(antal(his()) === 15);
    // den, man åbner, bliver stående, til den lukkes; den næste, man åbner, folder den væk
    { tryk('hislaest'); const ks0 = ks.length; tryk('his', 'a1'); const aaben = his(); tryk('his', 'a1'); const lukket = his(); x._hisF.alvor = 'fejl'; const fejl = his(); x._hisF.alvor = '';
      ud.his.push(antal(aaben) === 1 && aaben.includes('aria-expanded="true"><b>') && aaben.includes('Vis læste (14)'), antal(lukket) === 0 && lukket.includes('Alle hændelser her er læst') && lukket.includes('Vis læste (15, heraf 1 i gang)'), antal(fejl) === 0 && fejl.includes('Vis læste (1)'));
      x._his.find(h => h.id === 'a1').laest = false; ks.length = ks0; tryk('hislaest'); }
    tryk('his', 'a1'); const h1 = his(); ud.his.push(JSON.stringify(ks) === '[["wattlas","haendelse",{"handling":"laest","id":"a1"}]]', h1.includes('Linje 1\n&lt;script&gt;2') && h1.includes('(3 gange, senest') && h1.includes('Målt 43 %, forventet 92,5 %') && h1.includes('&lt;i&gt;G') && h1.includes('value="&quot;&gt;&lt;img src=x&gt;"') && !h1.includes('<img src=x') && !h1.includes('<script>2'),
      h1.includes('Det er mit eget valg') && h1.includes('data-v="ignorer|a1"') && h1.includes('data-v="fejlagtig|a1"') && h1.includes('aria-expanded="true"') && !h1.includes('ulæst)'));
    // "Det er mit eget valg" kun, når der er en hændelse, som ikke er overstået (ellers er der intet at afslutte)
    { const med = x._hass; x._hass = {...med, states: {...med.states, 'sensor.wattlas_anlaegstjek': {state: 'x', attributes: {...a, tidligere: [T('2030-03-05', '2030-03-07', 2)]}}}}; const hv = his(); x._hass = med; ud.his.push(hv.includes('data-v="ignorer|a1"') && !hv.includes('Det er mit eget valg')); }
    // tastaturet bliver på den samme knap, når siden tegnes om – og fokus tages ikke af den, der ikke har det her
    { const fok = [], el = (a, v) => ({tagName: 'BUTTON', dataset: {a, v}, focus: () => fok.push(a + v)}), qa = x.shadowRoot.querySelectorAll, om = () => { x._html = ''; html(); };
      x.shadowRoot.querySelectorAll = s => s.startsWith('[data-a]') ? [el('his', 'b2'), el('his', 'a1')] : qa.call(x.shadowRoot, s);
      x.shadowRoot.activeElement = el('his', 'a1'); om(); x.shadowRoot.activeElement = el('his', 'væk'); om(); x.shadowRoot.activeElement = null; om(); x.shadowRoot.querySelectorAll = qa; ud.his.push(fok.join() === 'hisa1'); }
    // grafen i fuld skærm: siden tegnes ikke om, men grafen får de nye tal
    { let n = 0; x._grafEl = {set hass(_) { n++; }, parentNode: null, el: {ramme: {classList: {contains: () => true}}}}; const q = x.shadowRoot.querySelector; x.shadowRoot.querySelector = s => s === '.graf-host' ? {replaceChildren() {}} : q.call(x.shadowRoot, s);
      x._html = 'før'; x._last = 0; x._render(); const i = x._html; x._grafEl = null; x.shadowRoot.querySelector = q; ud.his.push(i === 'før' && n === 1); html(); }
    tryk('hisret', 'ignorer|a1'); tryk('hisret', 'alle_laest|'); await vent(5); ud.his.push(JSON.stringify(ks.slice(1)) === '[["wattlas","haendelse",{"handling":"ignorer","id":"a1"}],["wattlas","haendelse",{"handling":"alle_laest"}]]');
    tryk('his', 'c3'); const h3 = his(); ud.his.push(h3.includes('data-v="ignorer_ikke|c3"') && h3.includes('data-v="fejlagtig_ikke|c3"') && h3.includes('value="skygge"') && !h3.includes('mit eget valg')); tryk('his', 'b2'); const h2 = his(); ud.his.push(!h2.includes('data-v="ignorer|') && h2.includes('data-v="fejlagtig|b2"')); const sik = x._his.find(h => h.id === 'b2'); sik.status = 'aktiv'; ud.his.push(!his().includes('data-v="ignorer|b2') && his().includes('data-v="fejlagtig|b2"')); sik.status = 'overstaaet'; tryk('his', 'b2');
    const F = (k, v) => { x._hisF = {status: 'alle', omr: '', alvor: '', dage: '', [k]: v}; return antal(his()); };
    ud.hisf = JSON.stringify([F('status', 'aktiv'), F('status', 'overstaaet'), F('status', 'ignoreret'), F('omr', 'Solceller'), F('omr', 'Inverter 2'), F('alvor', 'fejl'), F('dage', '30'), F('dage', '90'), F('dage', '')]); ud.his.push(ud.hisf === "[1,13,1,1,1,1,2,3,15]");
    x._hisF.omr = 'Findes ikke'; ud.his.push(his().includes('Ingen hændelser passer')); x._hisF.omr = '';
    tryk('hisst', 'aktiv'); ud.his.push(antal(his()) === 1 && his().includes('data-v="aktiv" class="on"'));
    // mens der skrives en årsag, tegnes siden ikke om
    x.shadowRoot.activeElement = {tagName: 'INPUT'}; const t0 = x._html; x._his = []; await x._hisHent(5); ud.his.push(x._html === t0); x.shadowRoot.activeElement = null;
    x.hass = S(6, {gemmes: false}); await vent(10); ud.his.push(his().includes('gemmes ikke, før Home Assistant er genstartet'));
    svar = () => { throw new Error('x'); }; x.hass = S(7); await vent(10); ud.his.push(his().includes('kunne ikke hentes')); svar = () => ({response: {haendelser: []}}); x.hass = S(8); await vent(10); x._hisF.status = 'alle'; ud.his.push(his().includes('ingen hændelser endnu')); }
  // hvad overvåges: hentes højst én gang i timen, det, der ikke kan regnes, står der med grunden, og tekst udefra escapes; "Det er med vilje" kun på en aktiv afvigelse med et normalt tal
  { const M = [{navn: 'Streng <b>1', entitet: 'sensor.a', grund: ''}, {navn: 'Streng 2', entitet: 'sensor.b', grund: 'Fravalgt <i>af dig.'}], R = [{navn: 'Faser', status: 'ok', tekst: ''}, {navn: 'Bilen', status: 'mangler', tekst: 'Mangler <u>ladninger'}, {navn: 'Streng 1: Leverer strøm', status: 'afvigelse', tekst: 'Streng <script>1'}];
    const hv = (id, x) => ({id, noegle: 'ov_s1_vaek', niveau: 'B', enhed: '', omraade: 'Solceller', kilde: 'statistik', titel: 'T' + id, alvor: 'advarsel', status: 'aktiv', maalt: {hvad: 'V', forventet: 600, maalt: 1, enhed: 'V', norm: 600}, grundlag: '', goer: '', ai: null, aarsager: [], bekraeftet: true, laest: true, kendt: '', ignoreret: null, fejlagtig: null, beskeder: [], udeladt: 0, perioder: [['2030-03-01T00:00:00+01:00', null]], ...x});
    let o = {maalinger: M, regler: R, fejltekster: 1, dage: 1042, regnet: null, maerker: [], gemmes: true}, n = 0; const hh = [hv('a'), hv('b', {status: 'overstaaet', afsluttet_af: 'maales_ikke', perioder: [['2030-03-01T00:00:00+01:00', '2030-03-02T00:00:00+01:00']]}), hv('c', {noegle: 'emhass_x'}), hv('d', {maalt: {hvad: 'V', norm: null}})];
    const S = (tj = {overvaagning: {}}) => ({...hass({...g, 'sensor.wattlas_anlaegstjek': {state: '2030-03-10T08:20:00+01:00', attributes: a}, 'sensor.wattlas_haendelser': {state: '1', attributes: {t: 1, gemmes: true}}}, {callWS: async m => { if (m.service === 'overvaagning') { n++; if (!o) throw new Error('x'); return {response: o}; } return m.service === 'haendelser' ? {response: {haendelser: hh}} : {response: {dage: []}}; }}), services: {wattlas: tj}});
    const ny = async tj => { globalThis.location.hash = '#tjek'; const x = new App(); x.setConfig({tabs: S2}); x.hass = S(tj); await vent(30); return x; }, html = x => { x._last = 0; x._render(); return x.shadowRoot.innerHTML; };
    const x = await ny(), h = html(x), del = h.slice(h.indexOf('Hvad overvåges'));
    ud.ov = [n === 1, h.includes('Streng 1: Leverer strøm') && h.includes('Streng &lt;script&gt;1') && !h.includes('Streng <script>1'), h.includes('Sammenlignet og normalt (1)') && h.includes('Kan ikke sammenlignes endnu (1)') && h.includes('Mangler &lt;u&gt;ladninger'), h.includes('Målinger, der læses (1)') && h.includes('Målinger, der ikke kan overvåges (1)') && h.includes('Streng &lt;b&gt;1') && h.includes('Fravalgt &lt;i&gt;af dig.'),
      del.includes('1.042 dage') && !del.includes('gemmes ikke') && !/NaN|undefined|null/.test(del.slice(0, 2500))];
    for (const [id, med] of [['a', true], ['b', false], ['c', false], ['d', false]]) { x._hisId = id; ud.ov.push(html(x).includes('data-v="med_vilje|' + id + '"') === med); } x._hisL = true; ud.ov.push(html(x).includes('Måles ikke mere'));
    x._ovT = Date.now() - 37e5; o = {...o, gemmes: false, regler: []}; html(x); await vent(10); ud.ov.push(n === 2 && html(x).includes('så de gemmes ikke, før') && html(x).includes('ved at lære'));
    x._ovT = 0; o = {...o, maalinger: []}; html(x); await vent(10); ud.ov.push(html(x).includes('ikke læst målingerne endnu') && Math.abs(Date.now() - x._ovT - 33e5) < 5e3); x._ovT = 0; o = null; html(x); await vent(10); ud.ov.push(html(x).includes('Kunne ikke hentes.'));
    const m = n; ud.ov.push(!html(await ny({})).includes('Hvad overvåges') && n === m); }
  // historikken i 3D: eget kort i fuld bredde under de andre, elementet genbruges, når siden tegnes om, og det får kun nye tilstande, når siden er åben
  { const x = new App(); x.setConfig({tabs: S2}); const hs3 = hass({...g, 'sensor.wattlas_anlaegstjek': {state: '2030-03-10T08:20:00+01:00', attributes: a}});
    x._tab = 'tjek'; x._hass = hs3; x._last = 0; x._render(); const h = x.shadowRoot.innerHTML, vaert = {replaceChildren(e) { this.e = e; e.parentNode = this; this.n = (this.n || 0) + 1; }}, v2 = {...vaert};
    const el = {set hass(v) { this.s = (this.s || 0) + 1; }}; x._grafEl = el; const q = v => { x.shadowRoot.querySelector = s => s === '.graf-host' ? v : null; }; q(vaert); x._graf(); x._graf(); q(v2); x._graf();
    const s0 = el.s; x._last = Date.now(); x._dage = []; x.hass = hs3; const s1 = el.s; x._tab = 'live'; x.hass = hs3;
    ud.graf = [h.lastIndexOf('graf-host') > h.lastIndexOf('class="grid g2"') && /<\/div><\/div><div class="stack">[\s\S]*<\/div><div class="card graf">/.test(h), vaert.n === 1 && v2.n === 1 && v2.e === el, s0 === 3 && s1 === 4 && el.s === 4]; } }
{ const M = await import('./wattlas-3d.js'), t0 = Date.parse('2030-03-10T09:20:00Z'), h0 = Date.parse('2030-03-10T09:00:00Z'), r = [], SOC = M.MAAL.soc;
  // husets døgn (København, også når browseren står i en anden tidszone): 2/3 er et hul, 10/3 kl. 8 mangler, 9 er lige slut, 7 er over 100 %
  const g = Object.create(M.Graf3d.prototype); g._hass = {config: {time_zone: 'Europe/Copenhagen'}, states: {}}; const tid = ms => g.tid(ms);
  for (let t = h0 - 30 * 864e5; t < h0; t += 36e5) { const s = tid(t); if (!s.startsWith('2030-03-02') && s !== '2030-03-10T08' && s !== '2030-03-10T09') r.push({start: t, mean: s === '2030-03-10T07' ? 130 : 50, min: 40, max: 60}); }
  const D = M.dage(r, SOC, tid, t0), d14 = D.slice(-14), sidst = D.at(-1)[1], H = [{fra: '2030-03-05', til: '2030-03-07', hoejest: 43, normalt: 92.5}], n = M.nogletal('soc', d14, H);
  const b = (di, h, k = 'soc', ds = d14, p) => M.boks(k, ds, di, h, H, p), net = M.dage([{start: h0 - 36e5 * 3, mean: -2500, min: -3000, max: -2000}, {start: h0 - 36e5 * 2, mean: 1000}, {start: h0 - 36e5 * 4, mean: null}], M.MAAL.net, tid, t0);
  ud.d3 = [d14.length === 14 && d14[0][0] === '2030-02-25' && d14[13][0] === '2030-03-10', sidst[7].v === 100 && sidst[0].v === 50 && sidst[8] === null, sidst.slice(9).every(v => v === undefined) && D[0][1][0] === undefined,
    d14[5][0] === '2030-03-02' && d14[5][1].every(v => v === null), d14.filter(([d]) => M.afvigelse(d, H)).map(([d]) => d).join() === '2030-03-05,2030-03-06,2030-03-07' && n[3][1] === '3' && M.nogletal('soc', d14, [])[3][1] === '0',
    b(5, 3).linjer.join() === 'Batteriniveau,Ingen måling' && b(6, 0).linjer.length === 1, b(8, 5).note.includes('Højst 43 %') && b(8, 5).dag === 'tirsdag 5. marts' && !b(7, 5).note && b(13, 7).linjer[1][1] === '+50 procentpoint',
    b(7, 5, 'soc', d14, {'2030-03-04T05': 0.871}).linjer.at(-1).join() === 'Elpris,0,87 kr./kWh' && !JSON.stringify(b(7, 5, 'soc', d14, {'2030-03-04T06': 1})).includes('Elpris'),
    M.boks('net', net, 0, 7, H).linjer[0].join() === 'Solgt,2,5 kWh' && M.boks('net', net, 0, 8, H).linjer[0].join() === 'Købt,1,0 kWh' && !M.boks('net', net, 0, 7, H).note && M.nogletal('net', net, H).slice(0, 2).map(x => x[1]).join() === '1 kWh,3 kWh',
    M.top(SOC, d14) === 100 && M.top(M.MAAL.net, net) === 3.2 && M.top(M.MAAL.pris, [['d', [{v: 10.3}]]]) === 12 && [12, 10, 5, 2.4, 1].map(M.dec).join() === '0,1,2,1,2', M.dage([], SOC, tid, t0).length === 0 && M.nogletal('soc', [], H).length === 0,
    [0, .25, 1].map(x => M.farve(SOC.farver, x).map(c => Math.round(c * 255)).join('.')).join() === '27.47.143,36.89.230,181.247.216' && M.farve(SOC.farver, 9).every(isFinite), !/NaN|undefined|Infinity/.test(JSON.stringify([n, b(0, 0), b(8, 5), M.nogletal('net', net, H)]))];
  // landskabet: præcis gennem målingerne, aldrig over eller under de fire omkring, intet hen over et hul, og en dag alene mellem to huller tegnes som et bånd
  const frø = x => { x = Math.sin(x * 127.1) * 43758.5453; return x - Math.floor(x); }, maalt = (i, h) => i === 3 || i === 5 && h > 9 && h < 14 ? null : frø(i * 24 + h), F = M.flade(8, maalt, 5, 5), f = (j, c) => F.Z[j * F.K + c]; let gennem = true, inden = true, huller = true;
  for (let i = 0; i < 8; i++) for (let h = 0; h < 24; h++) { const v = maalt(i, h), z = f(i * 5, h * 5); if (v === null ? !Number.isNaN(z) : Math.abs(z - v) > 1e-9) gennem = false; }
  for (let j = 0; j < F.J; j++) for (let c = 0; c < F.K; c++) { const i = Math.floor(j / 5), h = Math.floor(c / 5), om = [maalt(i, h), c % 5 ? maalt(i, h + 1) : maalt(i, h), j % 5 ? maalt(i + 1, h) : maalt(i, h), j % 5 && c % 5 ? maalt(i + 1, h + 1) : maalt(i, h)], z = f(j, c);
    if (om.includes(null) !== Number.isNaN(z)) huller = false; else if (!om.includes(null) && (z < Math.min(...om) - 1e-9 || z > Math.max(...om) + 1e-9)) inden = false; }
  const alene = M.net(3, (i, h) => i === 1 ? null : .5, 3, 2, false), land = M.net(3, () => .5, 3, 2, false), kurver = M.net(3, () => .5, 3, 2, true), slags = x => [...new Set(Array.from({length: x.V.length / 8}, (_, n) => x.V[n * 8 + 6]))].sort().join();
  ud.flade = [F.K === 116 && F.J === 36 && gennem, inden, huller, M.mellem(0, 1, 1, 0, .5) === 1 && M.mellem(null, 0, 1, null, .5) === .5, slags(land) === '0,1' && slags(kurver) === '2,3' && slags(alene) === '2,3' && alene.dage.map(d => d[1] > 0).join() === 'true,false,true',
    [alene, land, kurver].every(x => x.V.every(isFinite) && Math.max(...x.I) < x.V.length / 8 && x.dage.reduce((s, d) => s + d[1], x.fast) === x.I.length), M.net(30, () => .5, 5, 2, false).V.length / 8 < 65536 && M.net(30, () => .5, 5, 2, true).V.length / 8 < 65536 && M.net(14, () => .5, 5, 5, false).V.length / 8 < 65536];
  // henter højst én gang i timen, og efter en fejl igen om 5 min; prisen hentes med, og kun målinger, brugeren har sat op, kan vælges
  const gl = Date.now, ws = [], svar = [null, {[SOC.id]: r, 'sensor.emhass_ui_koebspris': [{start: h0 - 72e5, mean: 2}]}]; let ny = 0; Object.assign(g, {maal: 'soc', data: {}, hentet: {}, ny: () => { ny++; }}); g._hass.callWS = async m => { ws.push(m); const s = svar.shift(); if (!s) throw new Error('x'); return s; };
  Date.now = () => t0; await g.hent(); const fejl = g.fejl; await g.hent(); const n1 = ws.length; Date.now = () => t0 + 301e3; await g.hent(); const n2 = ws.length; Date.now = () => t0 + 302e3 + 3500e3; await g.hent(); Date.now = gl;
  ud.hent = [fejl === true && n1 === 1 && n2 === 2, ws.length === 2 && ws[1].period === 'hour' && ws[1].statistic_ids.length === 2, g.fejl === false && g.data.soc.length === 31 && g.priser['2030-03-10T08'] === 2 && ny === 2,
    !M.MAAL.bil.med(() => ({state: 'unknown'})) && M.MAAL.bil.med(() => ({state: 'sensor.x'})) && !M.MAAL.andre.med(() => ({state: 'off'})) && M.MAAL.andre.med(e => ({state: e.includes('3') ? 'on' : 'off'}))]; }
console.log(JSON.stringify(ud)); process.exit(0);
"""
import os  # noqa: E402
KORT = pathlib.Path(os.environ.get('WATTLAS_KORT') or REPO / 'custom_components/wattlas/payload/www')  # (WATTLAS_KORT: fx dist/ lige efter byg_kort)
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / 'dom.mjs').write_text(DOM2, encoding='utf-8')
    (d / 'proeve.mjs').write_text(PROEVE2, encoding='utf-8')
    shutil.copy(KORT / 'energi-app-card.js', d / 'kort.mjs')
    shutil.copy(KORT / 'emhass-plan-card.js', d / 'plan.mjs')
    shutil.copy(KORT / 'wattlas-3d.js', d / 'wattlas-3d.js'); (d / 'package.json').write_text('{"type": "module"}', encoding='utf-8')
    p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=60)
assert p.returncode == 0, p.stderr[-2000:]
import json  # noqa: E402
ud = json.loads(p.stdout.strip().splitlines()[-1])
assert all(ud['tjek']) and len(ud['tjek']) == 9, ('1.1.11: Anlægstjek', ud['tjek'])
assert all(ud['ai']) and len(ud['ai']) == 11 and ud['spai'] == [1, True, True, True, True, True], ('1.1.11: AI-kortet', ud['ai'], ud['spai'])
assert all(ud['tidl']) and len(ud['tidl']) == 4, ('1.1.11: en lavere opladning, der ikke er overstået', ud['tidl'])
assert ud['top'] == ['Batteri 2 &lt;i&gt;', '2 advarsler er i gang', 'Wattlas holder øje med én ting', 'Wattlas har lagt mærke til én ting', 'Alt ser normalt ud', 'Ingen afvigelser i det, der kunne tjekkes',
                     'Lavere opladning end normalt 5/3–7/3', 'Batteri 2 &lt;i&gt;'], ('1.1.11: det øverste på Anlægstjek', ud['top'])
assert all(ud['his']) and len(ud['his']) == 25, ('1.1.11: historikken på Anlægstjek', ud['his'], ud['hisf'])
assert all(ud['ov']) and len(ud['ov']) == 14, ('1.1.11: Hvad overvåges', ud['ov'])
assert all(ud['graf']) and len(ud['graf']) == 3, ('1.1.11: grafens plads på Anlægstjek', ud['graf'])
assert all(ud['d3']) and len(ud['d3']) == 13, ('1.1.11: historikken i 3D: tal, huller, afvigelser og boks', ud['d3'])
assert all(ud['flade']) and len(ud['flade']) == 7, ('1.1.11: landskabet må ikke opfinde eller skjule målinger', ud['flade'])
assert all(ud['hent']) and len(ud['hent']) == 4, ('1.1.11: historikken hentes højst én gang i timen', ud['hent'])
assert ud['c1'] == '7/7' and ud['c1b'], ('C1: slut-SOC fra indstillingen, ikke altid 30 %', ud)
assert ud['c6'] == [False, True, True, True], ('C6: salgets farve, signatur og netladning, der sælges senere', ud['c6'])
assert ud['c7ja'] and ud['c7nej'] and not ud['b6'], ('C7/B6: "Ja" kun med Export First; salg under 600 W er ikke salg', ud)
assert ud['r11'] == [2, False, False, True, True], ('1.1.1: engangsregelens fra/til og udløbet', ud['r11'])
assert ud['tip'] == [] and ud['tipramme'] == [2, True], ('21/12: boksen over graferne', ud['tip'], ud['tipramme'])
assert ud['netdel'] == [2, True, 1], ('1.1.5: del fra elnettet i en halvtime, hvor batteriet forsyner', ud)
assert ud['svag'] == [[4, True], [0, False]], ('1.1.13: en lille opladning tegnes svagt', ud['svag'])
assert ud['bil'] == [3, True, True, True, 3, True, True, 0, 0, False, False, True, 'true,false'], ('1.1.13: elbilens plan i Planens logik', ud['bil'])
assert ud['opt'][0] == ud['opt'][1] == ud['opt'][2] + 1 == ud['opt'][3] + 1 and ud['optChip'] == [True, True, False], ('1.1.10: Optimal (Incumbent) er en brugbar plan', ud)
assert ud['netfarve'] == [['#34d399', '#64748b'], True, True, True], ('1.1.10: nettets andel er grå oven på batteriets grønne – ikke lilla som Lader fra net', ud)
assert ud['c7sm'] == [True, True] and ud['k10sm'] == [True, False, True], ('1.1.1: SunMate – tallet 0 mellem min og max', ud)
assert ud['c7esp'] == [True, True] and ud['k10'] == [True, True, False] and ud['k10live'], ('1.1.1: ESPHome – kanalens salgsvalg (Selling first)', ud)
assert ud['gul'] == ['warn', 'bad', 'bad', 'bad'], ('styrekanal i skygge', ud['gul'])
assert ud['faneE'] == ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol'] and ud['faneS'] == ['styring', 'lader', 'regler', 'overvaagning', 'teknik'], ('fanerne', ud)
assert ud['link'] and ud['c5'] and ud['c5ok'], ('Planens logik-linket og "ikke givet tilbage" på Styring', ud)
assert ud['c4'] and ud['c8'] and ud['c8note'] and ud['c9'] == [True, False], ('C4/C8/C9', ud)
assert ud['f5'] == [['klik'], True], ('review 1.1.2 fund 5: kun feltet ved klikket slippes, ikke et felt efter tjenestens svar', ud['f5'])
assert ud['s112'] == [True, False, True, False, True, [['saelg', 35]], True, True], ('1.1.2: Sælg batteriet kun med indstillingen, målet aldrig under reserven', ud['s112'])
assert ud['bund'] == [True, False, True, False], ('reserven under 20 %: bunden hedder ikke reserven', ud['bund'])
assert ud['frisk'] == [True, False], ('1.1.2: kontaktens egen opdatering vises inden for 5 s efter klikket', ud['frisk'])
assert ud['storm'] == [True, False, True, False, True], ('stormbanneret under en manuel tilsidesættelse', ud['storm'])
assert ud['eng'] == ['engang', True, False, ['Engangsregel']], ('review 1.1.1 F1: dage engang, og en udløbet gemmes ikke', ud['eng'])
assert ud['hustid'] == [True, True, 0, True, '2030-03-31T03:30', True, 0], ('beslutning E: engangsreglens tider i husets tidszone', ud['hustid'])
assert ud['r0'] == [True, False, True], ('engangsregel uden fra eller med til før fra: advarsel', ud['r0'])
assert ud['sk'] == [True, False, True, False], ('1.1.5: skånsom ladning i avanceret eller når sat, med seneste valg', ud['sk'])
assert ud['vedSalg'] == [True, True, True, True, False], ('valgt 6/12 B: valget ved salg fra batteriet vises kun med batterisalget til', ud['vedSalg'])
assert ud['f2'] == [80, 20, 100, 37, True], ('audit 7/12 fund 2: sælg-målet klemmes ved indtastning – tomt = 80', ud['f2'])
assert ud['f5a'] == [[], 1] and ud['f5b'][:2] == [[], 2] and ud['f5b'][2] == [['Ny regel:80']], ('audit 7/12 fund 5: gem kun oven på den liste, kladden blev lavet af', ud)
assert ud['f5c'] == ['A:true', 'B:true'] and ud['f5d'] == ['B'], ('audit 7/12 fund 5: kontakten og slet rammer den viste række', ud['f5c'], ud['f5d'])
assert ud['f7'] == [True, False], ('audit 7/12 fund 7: "beregner" låser kun knappen i 3 min', ud['f7'])
assert ud['f8'] == [['set_value', 'number.wattlas_reserve', 20]], ('audit 7/12 fund 8: mod HA\'s tal nu', ud['f8'])
assert ud['f8b'] == [['set_value', 'number.wattlas_reserve', 20], ['set_value', 'number.wattlas_maks_netimport_w', 11000]] and ud['f8c'] == ud['f8'], \
    ('1.1.5: hvad-hvis kW i den ene importgrænse (W), 0 sættes ikke', ud['f8b'], ud['f8c'])
assert ud['imp'] == ['17,0 kW · 25 A', '11,0 kW · 16 A'], ('1.1.5: Maks. køb fra elnettet = planens importgrænse', ud['imp'])
assert ud['impmax'] in ([], [['number.wattlas_maks_netimport_w', 17000]]) and ud['impmax0'] == [['number.wattlas_maks_netimport_w', 17500]], ('1.1.5 review 1: aldrig over importloftet', ud['impmax'], ud['impmax0'])
assert ud['impmin'] == [['number.wattlas_maks_netimport_w', 1000], ['number.wattlas_skaansom_ladeeffekt_w', 0]], ('1.1.5: importgrænsen aldrig under 1000 W', ud['impmin'])
assert ud['f11'] == [[['switch', 'turn_off', 'switch.emhass_styring_aktiv'], ['switch', 'turn_on', 'switch.wattlas_skygge'],
                      ['select', 'select_option', 'select.wattlas_lader_ved_salg']], True], ('audit 7/12 fund 11/12: tænd/sluk, ikke skift; rullelisten straks', ud['f11'])
assert ud['f13'] == ['100 %', '50 %', '90 %'] and ud['rek'] == '–', ('audit 7/12 fund 13 + rekorden uden dage', ud['f13'], ud['rek'])
assert ud['uge'] == [True, True, True, False, False, False], ('1.1.3: Sidste uge øverst på Økonomi', ud['uge'])
print('Kortene efter audit 5/12 (slut-SOC, salgets farve og regel, faner, Styring, beskeder uden logbog, Batteri → elnet, solprognosens dage): OK')

# 1.1.11: en app, der stod åben under opdateringen, har det gamle kort og det gamle panel registreret. Det nye panel skal vise det nye kort (ny fane) alligevel
PROEVE3 = r"""
import {reg, hass} from './dom.mjs';
const gammel = class extends HTMLElement { setConfig() {} }; for (const n of ['energi-app-card', 'emhass-plan-card', 'wattlas-panel']) customElements.define(n, gammel);
const indhold = new (class { children = []; textContent = ''; appendChild(c) { this.children.push(c); } })();
const lavet = []; globalThis.document = {scrollingElement: {scrollTop: 0, scrollHeight: 0, clientHeight: 0}, createElement: t => { lavet.push(t); return new (reg.get(t))(); }};
await import('./wattlas-panel.js?v=9.9.9-ab12');
const P = reg.get('wattlas-panel-v-9-9-9-ab12'), p = new P();
p.attachShadow = function () { return {set innerHTML(v) {}, querySelector: s => s === '.indhold' ? indhold : {prepend() {}, textContent: ''}}; };
location.hash = '#tjek'; p.hass = hass({'binary_sensor.wattlas_forbindelse': 'on', 'binary_sensor.wattlas_konfigureret': 'on'});
p.panel = {title: 'Wattlas Styring', config: {kort: {tabs: ['styring', 'tjek']}}};
await new Promise(r => setTimeout(r, 200));
const k3 = new (reg.get('energi-app-card-v-9-9-9-ab12'))(); k3.shadowRoot.querySelector = s => s === '.graf-host' ? {replaceChildren() {}} : null; k3._graf(); await new Promise(r => setTimeout(r, 200));
console.log(JSON.stringify([[...reg.keys()].filter(x => x.startsWith('wattlas-graf3d')), lavet, indhold.children.length, /data-v="tjek"/.test(indhold.children[0]?.shadowRoot.innerHTML || ''), reg.get('energi-app-card') === gammel])); process.exit(0);
"""
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / 'package.json').write_text('{"type": "module"}', encoding='utf-8')
    (d / 'dom.mjs').write_text(DOM2, encoding='utf-8')
    (d / 'proeve.mjs').write_text(PROEVE3, encoding='utf-8')
    for f in KORT.glob('*.js'): shutil.copy(f, d / f.name)
    p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=60)
assert p.returncode == 0, p.stderr[-2000:]
assert json.loads(p.stdout.strip().splitlines()[-1]) == [['wattlas-graf3d-v-9-9-9-ab12'], ['energi-app-card-v-9-9-9-ab12', 'wattlas-graf3d-v-9-9-9-ab12'], 1, True, True], ('åben app efter en opdatering: det nye kort', p.stdout, p.stderr[-1500:])
print('Åben app efter en opdatering får det nye kort: OK')

# 1.1.11: boksen, der åbner fra en cirkel på Live – tallene er entiteternes, det ukendte udelades, grafen hentes én gang, og den bliver åben, mens tallene skifter
PROEVE4 = r"""
import {reg, hass} from './dom.mjs';
await import('./kort.mjs');
const vent = ms => new Promise(r => setTimeout(r, ms)), ud = {}, kald = [], nu = Date.now(); let svar = 'ok';
class Dialog { on = {}; open = false; fjernet = false; innerHTML = ''; dataset = {}; clientWidth = 600; scrollTop = 0; addEventListener(t, f) { this.on[t] = f; } showModal() { this.open = true; }
  matches(s) { return s === ':modal' && this.open; } close() { this.open = false; this.on.close?.(); } remove() { this.fjernet = true; } contains() { return false; } setAttribute() {} querySelector() { return null; } querySelectorAll() { return []; } }
globalThis.document.createElement = t => t === 'dialog' ? new Dialog() : new (reg.get(t))();
const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`, dag = n => ymd(new Date(nu - n * 864e5));
const ST = {'binary_sensor.wattlas_konfigureret': 'on', 'binary_sensor.wattlas_forbindelse': 'on', 'date.solcelle_start_dato': '2020-01-01', 'sensor.emhass_solproduktion_samlet': 3000, 'sensor.emhass_m_load_w_totalpower': 5000,
  'sensor.emhass_m_grid_out_total_power': 4000, 'sensor.emhass_m_battery_output_w_power': -2000, 'sensor.emhass_m_battery_soc': 81, 'sensor.emhass_ui_energi_til_raadighed': 7.4, 'number.wattlas_reserve': 20, 'number.wattlas_batteri_kwh': 10,
  'sensor.wattlas_i_dag_ladet': 2.8, 'sensor.wattlas_i_dag_afladet': 9.7, 'sensor.wattlas_i_dag_koebt': 12, 'sensor.wattlas_i_dag_forbrug': 20, 'sensor.emhass_m_battery_voltage': 50, 'sensor.emhass_maalekilde': 'Growatt',
  'sensor.emhass_ui_koebspris': 2.5, 'sensor.hus_strompris_kontant': 2, 'number.wattlas_fase_graense_a': 20, 'sensor.emhass_m_external_ct_w_l1': 1500, 'sensor.wattlas_elbil_effekt': 1000, 'sensor.emhass_m_inverter_temperature': 49,
  'sensor.emhass_m_inverter_status': '<b>x</b>', 'switch.wattlas_skygge': 'off', 'switch.emhass_styring_aktiv': 'on', 'number.wattlas_lader_maal': 80,
  'sensor.wattlas_lader': {state: 'faserne', attributes: {tid: new Date().toISOString(), tilsluttet: true, bil_soc: 55, rest_kwh: 17.5, ordre_a: 6}}, 'select.wattlas_lader_tilstand': 'klar', 'time.wattlas_lader_klar': '06:30:00',
  'number.wattlas_lader_ladet': 11.4, 'number.wattlas_lader_maks_a': 16, 'number.wattlas_lader_bil_w_pr_a': 0, 'sensor.wattlas_lader_plan': {state: 'x', attributes: {deferrables_schedule: [0, 2000, 2000].map((w, i) => ({date: new Date(new Date(nu + 864e5).setHours(1, 30 * i, 0, 0)).toISOString(), wattlas_lader_plan: w}))}}};
const dage = [...Array(70)].map((_, i) => ({d: dag(69 - i), pv: 10, b: 5, s: 1, ch: 4, dis: 3, bl: 0, bs: 0, bh: 0}));
const h = {...hass(ST), callWS: async m => { if (m.type === 'call_service') return {response: {dage}}; kald.push([m.statistic_ids[0], m.period, Math.round((nu - new Date(m.start_time)) / 864e5)]);
  if (svar === 'fejl') throw new Error('x'); return {[m.statistic_ids[0]]: [1000, 4000, null, 2500].map((v, i) => ({start: nu - 4e6 + i * 3e5, end: nu - 4e6 + (i + 1) * 3e5, mean: v}))}; }};
const k = new (reg.get('energi-app-card'))(); k.setConfig({tabs: ['live'], pv_anlaeg: [{navn: '<i>tag</i>', entitet: 'sensor.emhass_solproduktion_samlet'}]});
const S = k.shadowRoot, q0 = S.querySelector.bind(S); let app = []; S.querySelector = s => s === '.app' ? {clientWidth: 1200, appendChild: d => app.push(d)} : q0(s);
k.hass = h; await vent(30); kald.length = 0;
const tryk = (a, v, d = {}) => S._l.click({target: {closest: () => ({dataset: {a, v, ...d}})}}), t = () => app.at(-1).innerHTML.replace(/<svg.*?<\/svg>/gs, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
ud.knapper = [...S.innerHTML.matchAll(/data-a="boks" data-v="(\w+)" role="button" tabindex="0"/g)].map(m => m[1]);
for (const v of ['sol', 'net', 'hus', 'bat', 'ev', 'inv']) { tryk('boks', v); await vent(5); ud[v] = t(); tryk('boksluk'); }
ud.kald = kald.slice(); kald.length = 0; tryk('boks', 'ev'); ud.bil = []; for (const p of ['maaned', 'aar']) { tryk('boksp', p); await vent(5); ud.bil.push(t().match(/Ladet i alt (\S+ kWh)/)?.[1]); } tryk('boksluk'); ud.bil.push(kald.slice());
{ const s = h.states; k.hass = {...h, states: {...s, 'sensor.wattlas_lader': {state: 'lader', attributes: {tid: new Date(nu - 9e5).toISOString(), tilsluttet: true, bil_soc: 55}}}}; tryk('boks', 'ev'); ud.gammel = t().split('Koster')[1]; tryk('boksluk'); k.hass = h; }
ud.raa = /<i>tag|<b>x/.test(app.map(d => d.innerHTML).join('')); ud.skaev = app.some(d => /NaN|undefined|null/.test(d.innerHTML)); ud.lukket = app.every(d => d.fjernet && !d.open) && k._boks === null; kald.length = 0;
// åben boks: siden bagved røres ikke, tallet i boksen følger med, grafen hentes ikke igen; en uge er timer
tryk('boks', 'bat'); await vent(5); const side = S.innerHTML; k.hass = {...h, states: {...h.states, 'sensor.emhass_m_battery_soc': {state: '82', attributes: {}}}}; k._last = 0; k.hass = k._hass; await vent(5);
ud.aaben = [S.innerHTML === side, app.at(-1).open, t().includes('82 %'), kald.length]; tryk('boksp', 'uge'); await vent(5); ud.uge = kald.slice(); tryk('boksp', 'maaned'); ud.maaned = t().match(/Opladet i alt (\S+) kWh Afladet i alt (\S+) kWh/)?.slice(1);
app.at(-1).on.click({target: app.at(-1)}); ud.udenfor = [k._boks === null, S.innerHTML !== side];
// efter 5 min hentes grafen igen; fejler det, bliver de gamle målinger stående. Fejler det første gang, står det der
kald.length = 0; svar = 'fejl'; k._boksS['sensor.emhass_m_battery_socdag'].t -= 301e3; tryk('boks', 'bat'); await vent(5); ud.igen = [kald.length, t().includes('Højeste')]; tryk('boksluk');
k._boksS = {}; tryk('boks', 'bat'); await vent(5); ud.fejl = t().includes('Målingerne kunne ikke hentes'); tryk('boksluk');
// offline siges i boksen; kendes målingerne ikke, står linjerne der ikke
k.hass = {...h, states: {...h.states, 'binary_sensor.wattlas_forbindelse': {state: 'off', attributes: {}}, 'number.wattlas_reserve': {state: 'unknown', attributes: {}}, 'sensor.emhass_ui_energi_til_raadighed': {state: 'unavailable', attributes: {}}}};
tryk('boks', 'bat'); ud.offline = [t().includes('Inverteren svarer ikke'), /Over reserven|Reserve /.test(t())];
// plug-in-hybrid og laderens egen fejl (1.1.12)
tryk('boksluk'); { const s = h.states, lad = (state, a = {}) => ({state, attributes: {tid: new Date().toISOString(), tilsluttet: true, rest_kwh: 10, ordre_a: 0, p_maks_w: 11040, ...a}}), side = (l, til = 'klar') => { const k2 = new (reg.get('energi-app-card'))(); k2.setConfig({tabs: ['lader']});
  k2.shadowRoot.querySelector = () => null; k2.hass = {...h, states: {...s, 'sensor.wattlas_lader': l, 'select.wattlas_lader_tilstand': {state: til, attributes: {}}, 'number.wattlas_lader_benzinpris': {state: '13', attributes: {min: 5, max: 40, step: 0.05}}}}; return k2.shadowRoot.innerHTML.replace(/<style>.*?<\/style>/gs, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' '); };
  ud.enfase = side(lad('venter', {w_pr_a: 690, bil_w_pr_a: 206, graense_a: 16, min_a: 6, bil_soc: 50})); ud.trefase = side(lad('venter', {w_pr_a: 690, bil_w_pr_a: null, graense_a: 16, min_a: 6, bil_soc: 50}));
  { const felt = (w, wA) => { const k3 = new (reg.get('energi-app-card'))(), g = []; k3.setConfig({tabs: ['lader']}); k3.shadowRoot.querySelector = () => null;
      k3.hass = {...h, callService: (...a) => g.push(a), states: {...s, 'sensor.wattlas_lader': lad('venter', {w_pr_a: wA, graense_a: 16, min_a: 6, bil_w_pr_a: w || null}), 'number.wattlas_lader_bil_w_pr_a': {state: String(w), attributes: {}}}};
      const m = k3.shadowRoot.innerHTML.match(/data-set="(num\|number\.wattlas_lader_bil_w_pr_a\|[\d.]+)" value="([\d.]+)"/); return [m, k3, g]; };
    const [m, k3, g] = felt(206, 690); k3.shadowRoot._l.change({target: {dataset: {set: m[1]}, value: '3.3'}}); ud.gem = g; ud.felt = [m[2], felt(0, 690)[0][2], !!felt(0, 230)[0], k3.shadowRoot.innerHTML.includes('Wattlas retter selv tallet, når bilen lader')]; }
  // 1.1.14: afgangstid til/fra og weekendtid
  { const r = (afg, we) => { s['switch.wattlas_lader_afgang'] = {state: afg, attributes: {}}; s['switch.wattlas_lader_weekend'] = {state: we, attributes: {}}; s['time.wattlas_lader_klar_weekend'] = {state: '09:00:00', attributes: {}};
      const k5 = new (reg.get('energi-app-card'))(); k5.setConfig({tabs: ['lader']}); k5.shadowRoot.querySelector = () => null; k5.hass = {...h, states: {...s, 'sensor.wattlas_lader': lad('venter', {klar: afg === 'off' ? '' : '09:00', frist: afg === 'off' ? false : null}), 'select.wattlas_lader_tilstand': {state: 'klar', attributes: {}}}};
      const x = k5.shadowRoot.innerHTML; return ['time.wattlas_lader_klar"', 'time.wattlas_lader_klar_weekend"', 'switch.wattlas_lader_afgang"', 'switch.wattlas_lader_weekend"', 'ikke lovet klar', 'mandag–fredag', 'undefined'].map(y => x.includes(y)); };
    const uden = (sty, n) => { s['switch.wattlas_lader_afgang'] = {state: 'off', attributes: {}}; const gl = [s['switch.emhass_styring_aktiv'], s['sensor.unit_load_cost'], s['sensor.wattlas_lader_plan']];
      s['switch.emhass_styring_aktiv'] = {state: sty, attributes: {}}; s['sensor.unit_load_cost'] = {state: '0', attributes: {unit_load_cost_forecasts: [...Array(n)].map((_, i) => ({date: new Date(Date.now() + (i + 1) * 18e5).toISOString(), unit_load_cost: '2'}))}}; s['sensor.wattlas_lader_plan'] = {state: '0', attributes: {deferrables_schedule: []}};
      const x = side(lad('venter', {klar: '', frist: false})); ['switch.emhass_styring_aktiv', 'sensor.unit_load_cost', 'sensor.wattlas_lader_plan'].forEach((e, i) => gl[i] ? s[e] = gl[i] : delete s[e]);
      return ['lader ikke af sig selv', 'venter på morgendagens priser', 'Kommer bilen ikke med'].map(y => x.includes(y)); };
    ud.afgang = [r('on', 'off'), r('on', 'on'), r('off', 'on')]; ud.hvorfor = [uden('off', 60), uden('on', 20), uden('on', 60)]; for (const e of ['switch.wattlas_lader_afgang', 'switch.wattlas_lader_weekend', 'time.wattlas_lader_klar_weekend']) delete s[e]; }
  ud.hybrid = side(lad('benzin er billigst', {maks_kr: 3.28})); ud.hybridNu = side(lad('lader', {maks_kr: 3.28}), 'lad_nu'); ud.benzinOk = side(lad('venter', {maks_kr: 3.28, benzin: 'ok'})); ud.benzinGl = side(lad('venter', {maks_kr: 3.28, benzin: 'gammel'})); ud.ikkeHybrid = side(lad('venter', {maks_kr: null})); ud.prisVaek = side(lad('elprisen mangler', {maks_kr: 3.28}));
  s['number.wattlas_lader_tilskud_w'] = {state: '3000', attributes: {}}; ud.tilskud = [1, 3.28].map(m => side(lad('venter', {maks_kr: m, w_pr_a: 690, min_a: 6, graense_a: 16}), 'sol')); delete s['number.wattlas_lader_tilskud_w']; ud.laderfejl = side(lad('laderen melder fejl'));
  k.hass = {...h, states: {...s, 'sensor.wattlas_lader': lad('benzin er billigst', {maks_kr: 3.28})}}; tryk('boks', 'ev'); ud.evHybrid = t(); tryk('boksluk');
  // 1.1.13: planen som tidsrum, kWh (højst det, bilen mangler) og pris – uden pris, når en halvtime mangler den
  { const d = i => new Date(new Date(nu + 864e5).setHours(2, 30 * i, 0, 0)).toISOString(), P = [0, 1, 2, 5].map(i => ({date: d(i), wattlas_lader_plan: '3600.0'})), pr = n => ({state: '0', attributes: {unit_load_cost_forecasts: [...Array(n)].map((_, i) => ({date: d(i), unit_load_cost: i === 5 ? '4' : '2'}))}});
    const v = (rest, n) => { s['sensor.wattlas_lader_plan'] = {state: 'x', attributes: {deferrables_schedule: P}}; s['sensor.unit_load_cost'] = pr(n); return side(lad('venter', {rest_kwh: rest})).match(/planlagt: .*? kWh( · ca\. \S+ kr\.)?/)?.[0]; };
    const gl = s['sensor.wattlas_lader_plan']; ud.tidsrum = [v(40, 6), v(4, 6), v(40, 5)]; s['sensor.wattlas_lader_plan'] = {...gl, attributes: {deferrables_schedule: []}}; ud.tidsrum.push(side(lad('venter')).includes('ingen timer i planen lige nu')); s['sensor.wattlas_lader_plan'] = gl; delete s['sensor.unit_load_cost']; }
  // Lad nu/Stop under elbilen på Live: følger det valgte, ikke effekten; kun når laderen er frisk, bilen sat til, og Wattlas styrer den
  { const NU = Date.now(), knap = (til, l, a = {}, skift = 60, tid = 5) => { const k4 = new (reg.get('energi-app-card'))(), g = []; k4.setConfig({tabs: ['live']}); k4.shadowRoot.querySelector = () => null;
      k4.hass = {...h, callService: (...x) => g.push(x), states: {...s, 'sensor.wattlas_lader': lad(l, {tid: new Date(NU - tid * 1e3).toISOString(), ...a}), 'select.wattlas_lader_tilstand': {state: til, attributes: {}, last_changed: new Date(NU - skift * 1e3).toISOString()}}};
      const m = k4.shadowRoot.innerHTML.match(/<div class="ladk">.*?data-a="(\w+)" data-v="(\w+)".*?<\/div>/s); if (!m) return null;
      k4.shadowRoot._l.click({target: {closest: () => ({dataset: {a: m[1], v: m[2]}})}}); return [m[0].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim(), g]; };
    ud.ladknap = [knap('klar', 'venter'), knap('lad_nu', 'lader'), knap('klar', 'lader'), knap('stop', 'stop'), knap('lad_nu', 'venter', {}, 2), knap('lad_nu', 'lader', {}, 2), knap('lad_nu', 'ingen plads')];
    ud.ladvaek = [knap('fra', 'fra'), knap('klar', 'venter', {tilsluttet: false}), knap('klar', 'status ukendt', {tilsluttet: null}), knap('klar', 'venter', {skygge: true}), knap('klar', 'venter', {}, 60, 900)]; }
  ud.plan = [10, 60].map(m => { k.hass = {...h, states: {...s, 'sensor.wattlas_lader_plan': {...s['sensor.wattlas_lader_plan'], last_updated: new Date(nu - m * 6e4).toISOString()}}}; tryk('boks', 'ev'); const p = t().includes('Planlagt 01:30'); tryk('boksluk'); return p; }); k.hass = h; }
console.log(JSON.stringify(ud)); process.exit(0);
"""
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / 'dom.mjs').write_text(DOM2, encoding='utf-8')
    (d / 'proeve.mjs').write_text(PROEVE4, encoding='utf-8')
    shutil.copy(KORT / 'energi-app-card.js', d / 'kort.mjs')
    p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=60)
assert p.returncode == 0, p.stderr[-2000:]
b = json.loads(p.stdout.strip().splitlines()[-1])
assert b['knapper'] == ['inv', 'sol', 'net', 'hus', 'bat', 'ev'], ('cirklerne er knapper', b['knapper'])
for k, med in {'sol': ['Lige nu 3,0 kW Producerer'], 'net': ['4,0 kW Køber', 'Købspris nu 2,50 kr./kWh', 'Købt i dag 12,0 kWh', 'Fase L1 1,5 kW', 'Grænse pr. fase 20 A (ca. 4,6 kW)'],
               'hus': ['4,0 kW 10,00 kr. i timen med elbilen', 'Brugt i dag 20,0 kWh', '– fra elnettet 9,2 kWh'], 'ev': ['1,0 kW Lader – skruet ned, så faserne holder', 'Ladet i alt 0,6 kWh', 'Koster lige nu 2,00 kr. i timen', 'Valgt Auto', 'Bilens batteri 55 %', 'Lad til 80 %',
                                                                                              'Mangler 17,5 kWh', 'Klar kl. 06:30', 'Planlagt 01:30–02:30', 'Strøm 6 A', 'Ladet siden tilslutning 11,4 kWh'],
               'bat': ['81 % Lader 2,0 kW', 'Højeste 4.000 % Laveste 1.000 % Gennemsnit 2.500 %', 'Over reserven 7,4 kWh', 'Reserve 20 %', 'Tid fuld kl.', 'Opladet i dag 2,8 kWh', 'Afladet i dag 9,7 kWh'],
               'inv': ['49,0 °C Online', 'Wattlas styrer ja']}.items():
    assert all(x in b[k] for x in med), ('boksens tal', k, b[k])
assert 'Højeste 4,0 kW Laveste 1,0 kW Gennemsnit 2,5 kW' in b['net'] and 'Spænding' not in b['bat'], ('W vises i kW; højvolts beregningsspænding vises ikke', b)
assert b['bil'] == ['8 kWh', '8 kWh', [['sensor.wattlas_elbil_effekt', 'hour', 30], ['sensor.wattlas_elbil_effekt', 'hour', 366]]], ('bilens måned og år: timerne lagt sammen', b['bil'])
assert all(x in b['hybrid'] for x in ('Venter: strømmen er dyrere end benzin lige nu', 'Benzinpris', '3,28 kr./kWh', 'lige nu 2,50', '13,00 kr./l', 'kører du resten på benzin')), b['hybrid']
assert b['hvorfor'] == [[True, False, False], [False, True, False], [False, False, True]], ('uden plan: sig hvorfor', b['hvorfor'])
assert b['afgang'] == [[True, False, True, True, False, False, False], [True, True, True, True, False, True, False],
                       [False, False, True, False, True, False, False]], ('afgangstid: én, to eller ingen', b['afgang'])
assert '− 13,00 kr./l +' in b['hybrid'] and 'hentes selv' not in b['hybrid'], ('taster selv', b['hybrid'])
assert 'hentes selv hos OK (Blyfri 95, listepris)' in b['benzinOk'] and 'den seneste pris bruges' in b['benzinGl'], (b['benzinOk'], b['benzinGl'])
assert all('13,00 kr./l' in b[k] and '13,00 kr./l +' not in b[k] for k in ('benzinOk', 'benzinGl')), 'hentes prisen, kan den ikke rettes på kortet'
assert 'Lad nu lader uanset prisen' in b['hybridNu'] and 'Lad nu lader uanset prisen' not in b['hybrid'] and not re.search('enzin', b['ikkeHybrid']), ('kun en hybrid ser benzinprisen', b['ikkeHybrid'])
assert all(x in b['enfase'] for x in ('Auto Lad nu', 'Laderens maks gælder alle biler · højst 16 A (opsætningen)', 'Forventet ladeeffekt kW, din bil tager ved 16 A', 'ved 3,3 kW')), b['enfase']
assert '0 = som laderen, til Wattlas har målt bilen' in b['trefase'] and 'ved 11,0 kW' in b['trefase'], b['trefase']
assert b['felt'] == ['3.3', '0', False, True] and b['gem'] == [['number', 'set_value', {'entity_id': 'number.wattlas_lader_bil_w_pr_a', 'value': 206}]], ('kW på kortet gemmes som W pr. A', b['felt'], b['gem'])
assert 'Venter: elprisen mangler' in b['prisVaek'], b['prisVaek']
assert 'bruges ikke lige nu: strømmen er dyrere end benzin' in b['tilskud'][0] and 'bruges ikke lige nu' not in b['tilskud'][1] and 'nettet eller husbatteriet' in b['tilskud'][1], b['tilskud']
assert 'Laderen melder selv en fejl' in b['laderfejl'] and 'Wattlas lader ikke, før fejlen er væk' in b['laderfejl'] and 'Wattlas lader ikke, før' not in b['hybrid'], b['laderfejl']
NU_, AUTO_ = [['select', 'select_option', {'entity_id': 'select.wattlas_lader_tilstand', 'option': 'lad_nu'}]], [['select', 'select_option', {'entity_id': 'select.wattlas_lader_tilstand', 'option': 'klar'}]]
assert b['ladknap'] == [['Auto · Venter på de billige timer Lad nu', NU_], ['Lad nu · Lader Stop', AUTO_], ['Auto · Lader Lad nu', NU_], ['Stop · Stoppet Lad nu', NU_], ['Lad nu · et øjeblik … Stop', AUTO_],
                        ['Lad nu · Lader Stop', AUTO_], ['Lad nu · Venter: for lidt plads på faserne Stop', AUTO_]], ('Lad nu/Stop på Live', b['ladknap'])
assert b['ladvaek'] == [None] * 5, ('ingen knap: sluppet, ingen bil, ukendt, skygge, gammel melding', b['ladvaek'])
assert b['tidsrum'] == ['planlagt: 02:00–03:30, 04:30–05:00 · 7,2 kWh · ca. 18 kr.', 'planlagt: 02:00–03:30, 04:30–05:00 · 4,0 kWh · ca. 10 kr.', 'planlagt: 02:00–03:30, 04:30–05:00 · 7,2 kWh', True], ('1.1.13: elbilens plan som tidsrum', b['tidsrum'])
assert b['plan'] == [True, False], ('en plan, bilen ikke længere er med i, vises ikke', b['plan'])
assert 'Lader under 3,28 kr./kWh (benzin)' in b['evHybrid'] and 'Lader under' not in b['ev'], b['evHybrid']
assert b['gammel'].strip() == 'lige nu 2,00 kr. i timen', ('en gammel melding fra laderen: kun den målte effekt', b['gammel'])
assert not b['raa'] and not b['skaev'] and b['lukket'], ('navne skrives som tekst; intet NaN; boksen fjernes igen', b)
assert b['kald'] == [[e, '5minute', 1] for e in ('sensor.emhass_solproduktion_samlet', 'sensor.emhass_m_grid_out_total_power', 'sensor.emhass_m_load_w_totalpower', 'sensor.emhass_m_battery_soc',
                                                 'sensor.wattlas_elbil_effekt', 'sensor.emhass_m_inverter_temperature')], ('hver måling hentes én gang', b['kald'])
assert b['aaben'] == [True, True, True, 0] and b['uge'] == [['sensor.emhass_m_battery_soc', 'hour', 7]] and b['maaned'] == ['120', '90'], ('åben boks: siden røres ikke, tallet følger med, ingen ny hentning; måned = 30 dage', b)
assert b['udenfor'] == [True, True] and b['igen'] == [1, True] and b['fejl'] and b['offline'] == [True, False], ('luk, genhentning, fejl og offline', b)
print('Boksen fra en cirkel på Live (tal, graf, åben mens tallene skifter, fejl, offline): OK')
