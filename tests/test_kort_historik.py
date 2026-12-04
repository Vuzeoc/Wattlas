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
