# Audit 4/12 E1: kortets historik henter det hele igen, når appen har stået åben over et døgn uden at hente (bærbar i dvale fredag → mandag).
# Det byggede kort køres i node med en lille falsk browser. Kør: python tests/test_kort_historik.py
import pathlib, shutil, subprocess, sys, tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
node = shutil.which('node')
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
  const k = new Plan(); k.setConfig({}); k.hass = h; return k.shadowRoot.innerHTML; };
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
ud.netdel = [(hd.match(/elnettet 0,2 kW<\/title>/g) || []).length, tekst(hd).includes('Elnettet dækker en del af huset (0,1 kWh kl.'), (tekst(plan(hvile)).match(/Elnettet dækker en del/g) || []).length];
const dele = [...hd.matchAll(/y="([\d.]+)" width="[\d.]+" height="([\d.]+)" rx="2" fill="(#\w+)" opacity=".85"><title>[^<]*elnettet 0,2 kW<\/title>/g)].map(m => [+m[1], +m[2], m[3]]);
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
    p = subprocess.run([node, str(d / 'proeve.mjs')], capture_output=True, text=True, encoding='utf-8', timeout=60)
assert p.returncode == 0, p.stderr[-2000:]
import json  # noqa: E402
ud = json.loads(p.stdout.strip().splitlines()[-1])
assert ud['c1'] == '7/7' and ud['c1b'], ('C1: slut-SOC fra indstillingen, ikke altid 30 %', ud)
assert ud['c6'] == [False, True, True, True], ('C6: salgets farve, signatur og netladning, der sælges senere', ud['c6'])
assert ud['c7ja'] and ud['c7nej'] and not ud['b6'], ('C7/B6: "Ja" kun med Export First; salg under 600 W er ikke salg', ud)
assert ud['r11'] == [2, False, False, True, True], ('1.1.1: engangsregelens fra/til og udløbet', ud['r11'])
assert ud['netdel'] == [2, True, 1], ('1.1.5: del fra elnettet i en halvtime, hvor batteriet forsyner', ud)
assert ud['opt'][0] == ud['opt'][1] == ud['opt'][2] + 1 == ud['opt'][3] + 1 and ud['optChip'] == [True, True, False], ('1.1.10: Optimal (Incumbent) er en brugbar plan', ud)
assert ud['netfarve'] == [['#34d399', '#64748b'], True, True, True], ('1.1.10: nettets andel er grå oven på batteriets grønne – ikke lilla som Lader fra net', ud)
assert ud['c7sm'] == [True, True] and ud['k10sm'] == [True, False, True], ('1.1.1: SunMate – tallet 0 mellem min og max', ud)
assert ud['c7esp'] == [True, True] and ud['k10'] == [True, True, False] and ud['k10live'], ('1.1.1: ESPHome – kanalens salgsvalg (Selling first)', ud)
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
