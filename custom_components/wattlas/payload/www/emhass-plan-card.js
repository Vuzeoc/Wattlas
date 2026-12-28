// EMHASS-planens logik – hvad planen bygger på, hvorfor den gør som den gør, og automatiske tjek.
// Læser kun: sensor.p_batt/p_load/p_pv/p_grid_forecast, soc_batt_forecast, unit_load_cost, unit_prod_price, planvalg.
// Parametrene nedenfor er de samme, som Wattlas sender til EMHASS (integrationens bestilling.py).
const ENDELSE = new URL(import.meta.url).search.toLowerCase().replace(/[^a-z0-9]+/g, '-');  // (som i energi-app-card.js)
(() => {
  const VERSION = '1.3.0';
  // Tab er faste; batteri, reserve, slut-SOC, slid og net-loft læses fra Wattlas-indstillingerne (wattlas_styring.yaml)
  const P = {cap: 0, minSoc: 15, slutSoc: 30, eff: 0.95, slid: 0.25, maxNet: 0};
  const C = {sol: '#ffb547', net: '#a78bfa', hus: '#38bdf8', bat: '#34d399', ok: '#22c55e', warn: '#f59e0b', err: '#ef4444', mut: '#64748b', blue: '#3b82f6', salg: '#f472b6', ev: 'var(--primary-text-color)'};
  const navn = {netlad: 'Lader fra elnettet', sollad: 'Lader fra solen', aflad: 'Batteriet forsyner huset', bsalg: 'Batteriet sælger', hvile: 'Batteriet hviler'};
  const farve = {netlad: C.net, sollad: C.sol, aflad: C.bat, bsalg: C.salg, hvile: C.mut};
  const nf = (v, d = 0) => v === null || v === undefined || isNaN(v) ? '–' : Number(v).toLocaleString('da-DK', {minimumFractionDigits: d, maximumFractionDigits: d});
  const kr = (v, d = 2) => nf(v, d) + ' kr.';
  const hm = t => { const d = new Date(t); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  const dag = t => { const d = new Date(t), n = new Date(); const dd = Math.round((new Date(d.toDateString()) - new Date(n.toDateString())) / 864e5);
    return dd === 0 ? 'i dag' : dd === 1 ? 'i morgen' : ['søn', 'man', 'tir', 'ons', 'tor', 'fre', 'lør'][d.getDay()]; };
  // halve timer i træk samles: [02:00, 02:30, 04:00] → "02:00–03:00, 04:00–04:30"
  const perioder = T => { const r = []; T.forEach(t => { if (r.length && r[r.length - 1][1] === t) r[r.length - 1][1] = t + 18e5; else r.push([t, t + 18e5]); }); return r.map(([a, b]) => hm(a) + '–' + hm(b)).join(', '); };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const avg = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : null;
  const RT = P.eff * P.eff; // tab ind og ud

  class EmhassPlanCard extends HTMLElement {
    constructor() { super(); this.attachShadow({mode: 'open'}); this._last = 0; this._open = false;
      this.shadowRoot.addEventListener('click', e => { const t = e.target.closest('[data-a]'); if (t && t.dataset.a === 'tabel') { this._open = !this._open; this._last = 0; this._render(); } });
      // markør + boks i graferne. Mus: følger musen. Finger: tryk eller vandret træk; boksen bliver stående, til man trykker ved siden af eller ruller.
      const R = this.shadowRoot, luk = () => this._hov && this._vis(null);
      const peg = e => { const svg = e.target.closest('svg.chart'); if (!svg) return;
        // x → halvtime: linjen i hver graf har ét punkt pr. halvtime midt i søjlen (de to grafer har ikke samme højre margen)
        const r = svg.getBoundingClientRect(), p = svg.querySelector('polyline').points, n = p.numberOfItems, x0 = p.getItem(0).x;
        const i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width * svg.viewBox.baseVal.width - x0) / ((p.getItem(n - 1).x - x0) / (n - 1) || 1))));
        const t = this._S[i]?.t, g = svg.dataset.g; if (t !== this._hov?.t || g !== this._hov?.g) this._vis({g, t}); };
      R.addEventListener('pointermove', peg); R.addEventListener('pointerup', peg);  // (ikke pointerdown: en finger, der vil rulle siden, skal ikke åbne boksen)
      R.addEventListener('pointerdown', e => e.target.closest('svg.chart') || luk());
      R.addEventListener('pointerout', e => e.pointerType === 'mouse' && !e.relatedTarget?.closest?.('svg.chart') && luk());
      R.addEventListener('pointercancel', luk);  // browseren har taget fingeren til lodret rul
      R.addEventListener('keydown', e => { const g = e.target.dataset?.g, S = this._S || [], d = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (!g || !S.length) return;
        if (e.key === 'Escape') return luk(); if (!d) return; e.preventDefault();
        this._vis({g, t: S[Math.max(0, Math.min(S.length - 1, S.findIndex(s => s.t === this._hov?.t) + d))].t}); }); }
    setConfig(c) { this._cfg = c || {}; }
    getCardSize() { return 14; }
    getGridOptions() { return {columns: 'full', rows: 'auto'}; }
    set hass(h) { this._hass = h; if (Date.now() - this._last > 10000) { this._last = Date.now(); this._render(); } }
    a(id, k) { return this._hass.states[id]?.attributes?.[k]; }
    n(id) { const v = parseFloat(this._hass.states[id]?.state); return isNaN(v) ? null : v; }
    w(f) { const cw = this.clientWidth || 1100; return Math.max(320, f === 'half' && cw >= 900 ? (cw - 40) / 2 - 40 : cw - 64); }

    params() { const v = (id, d) => { const x = parseFloat(this._hass.states[id]?.state); return isNaN(x) ? d : x; };
      P.minSoc = Math.max(5, v('number.wattlas_reserve', 15)); P.slutSoc = Math.max(P.minSoc, v('number.wattlas_slut_soc', 30));  // samme bund som planen (bestilling: max(5, reserve)) – audit 4/12 E3
      P.slid = v('number.wattlas_slid', 0.25); P.cap = v('number.wattlas_batteri_kwh', 0);
      P.maxNet = v('number.wattlas_maks_netimport_w', 0); }
    slots() {
      const m = new Map(), put = (id, attr, key, f) => (this.a(id, attr) || []).forEach(r => {
        const t = new Date(r.date).getTime(), v = parseFloat(r[key]); if (isNaN(t) || isNaN(v)) return;
        const o = m.get(t) || {t}; o[f] = v; m.set(t, o); });
      put('sensor.p_batt_forecast', 'battery_scheduled_power', 'p_batt_forecast', 'b');
      put('sensor.p_load_forecast', 'forecasts', 'p_load_forecast', 'l');
      put('sensor.p_pv_forecast', 'forecasts', 'p_pv_forecast', 'pv');
      put('sensor.p_grid_forecast', 'forecasts', 'p_grid_forecast', 'g');
      put('sensor.soc_batt_forecast', 'battery_scheduled_soc', 'soc_batt_forecast', 'soc');
      put('sensor.unit_load_cost', 'unit_load_cost_forecasts', 'unit_load_cost', 'buy');
      put('sensor.unit_prod_price', 'unit_prod_price_forecasts', 'unit_prod_price', 'sell');
      const now = Date.now(), ev = this._hass.states['sensor.wattlas_lader_plan'];
      // elbilen (1.1.13): som fanen Elbil – kun i Auto, og en plan, der ikke er fornyet i 45 min, gælder ikke længere
      if (this._hass.states['select.wattlas_lader_tilstand']?.state === 'klar' && now - new Date(ev?.last_updated) < 27e5) (ev.attributes.deferrables_schedule || []).forEach(r => {
        const o = m.get(new Date(r.date).getTime()), v = parseFloat(r.wattlas_lader_plan ?? r.p_deferrable1 ?? r.p_deferrable0); if (o && v > 50) o.ev = v; });
      return [...m.values()].filter(s => s.t + 1800e3 > now && s.b !== undefined).sort((a, b) => a.t - b.t).map(s => {
        const b = s.b || 0, g = s.g || 0, gh = g - (s.ev || 0);  // gh: uden elbilens køb
        // batteriet sælger (1.1.0): afladning, der går ud på nettet ud over solens overskud – kun med styringens regel (batterisalg.grund: mindst
        // 600 W afladning og eksport ud over solen), ellers sker salget ikke (audit 5/12 B6/C7)
        s.bs = b >= 600 && -g >= Math.max(0, s.pv || 0) + 600 ? Math.max(0, Math.min(b, -g - Math.max(0, (s.pv || 0) - (s.l || 0)))) : 0;
        s.akt = b < -150 ? (gh > 150 && gh > (s.l || 0) + 150 ? 'netlad' : 'sollad') : s.bs > 150 ? 'bsalg' : b > 150 ? 'aflad' : 'hvile';
        // batteriet forsyner, men nettet dækker en del af huset (batteriet rækker ikke til hele den dyre periode, eller afladningsgrænsen)
        s.netdel = s.akt === 'aflad' && gh > 150 ? gh / (gh + b) : 0;
        if (g < -150) s.salg = true;
        return s; });
    }

    _render() {
      if (!this._hass) return;
      let body;
      try { body = this.side(); } catch (e) { body = `<div class="card">Fejl: ${esc(e.message)}</div>`; console.error(e); }
      const rul = this.shadowRoot.querySelector('.scroll')?.scrollTop || 0;  // tabellen beholder sin plads, når siden tegnes om (audit 4/12 E11)
      const fok = this.shadowRoot.activeElement?.dataset?.g;  // grafen beholder tastaturfokus
      this.shadowRoot.innerHTML = `<style>${CSS}</style><div class="app">${body}</div>`;
      const sc = this.shadowRoot.querySelector('.scroll'); if (sc) sc.scrollTop = rul;
      if (fok) this.shadowRoot.querySelector(`svg[data-g="${fok}"]`)?.focus({preventScroll: true});
      if (this._hov) this._vis(this._hov);  // markør og boks følger med, når siden tegnes om (hvert 10. s)
    }

    side() {
      this.params(); const S = this._S = this.slots();
      if (!S.length) return `<div class="card">Der er ingen aktuel plan fra EMHASS lige nu.</div>`;
      const h = 0.5, kwh = w => w * h / 1000;
      const gen = this.a('sensor.emhass_planvalg', 'generated'), alder = this.a('sensor.emhass_planvalg', 'age_minutes');
      const status = this._hass.states['sensor.optim_status']?.state, mode = this._hass.states['sensor.emhass_planvalg']?.state;
      const sum = f => S.reduce((a, s) => a + f(s), 0);
      const pvK = sum(s => kwh(s.pv || 0)), lK = sum(s => kwh(s.l || 0));
      const impK = sum(s => kwh(Math.max(0, s.g || 0))), expK = sum(s => kwh(Math.max(0, -(s.g || 0))));
      const impKr = sum(s => kwh(Math.max(0, s.g || 0)) * (s.buy || 0)), expKr = sum(s => kwh(Math.max(0, -(s.g || 0))) * (s.sell || 0));
      const disK = sum(s => kwh(Math.max(0, s.b || 0))), chK = sum(s => kwh(Math.max(0, -(s.b || 0))));
      const udenKr = sum(s => { const r = (s.l || 0) + (s.ev || 0) - (s.pv || 0); return r > 0 ? kwh(r) * (s.buy || 0) : -kwh(-r) * (s.sell || 0); });
      const medKr = impKr - expKr + disK * P.slid;
      const socs = S.map(s => s.soc).filter(v => v !== undefined), socMin = Math.min(...socs), socSlut = socs[socs.length - 1];
      const buys = S.map(s => s.buy).filter(v => v !== undefined);
      const t0 = S[0].t, t1 = S[S.length - 1].t + 1800e3;

      // ---- segmenter (sammenhængende halvtimer med samme handling)
      const seg = []; S.forEach(s => { const l = seg[seg.length - 1]; if (l && l.akt === s.akt) l.s.push(s); else seg.push({akt: s.akt, s: [s]}); });
      const ikon = {netlad: 'mdi:transmission-tower-import', sollad: 'mdi:solar-power-variant', aflad: 'mdi:home-lightning-bolt', bsalg: 'mdi:battery-arrow-down-outline', hvile: 'mdi:pause-circle-outline'};
      const sol = this._hass.states['text.wattlas_solprognose_entitet']?.state !== 'ingen' || pvK > 0;  // 1.1.11: "Jeg har ingen solceller"
      // batteriets pris pr. kWh leveret: senest netladede strøm (eller 0 hvis sol) / tab + slid
      const netLad = seg.filter(x => x.akt === 'netlad');
      const ladePris = x => avg(x.s.map(s => s.buy));
      const brugt = y => y.akt === 'aflad' || y.akt === 'bsalg', vaerd = y => avg(y.s.map(s => y.akt === 'bsalg' ? s.sell : s.buy));  // (salg: salgsprisen – audit 5/12 C6)
      const forklar = (x, i) => {
        const p = avg(x.s.map(s => s.buy)), e = x.s.reduce((a, s) => a + kwh(Math.abs(s.b || 0)), 0);
        const senere = seg.slice(i + 1).filter(brugt), tidl = seg.slice(0, i).filter(y => y.akt === 'netlad');
        if (x.akt === 'netlad') {
          const brug = senere[0], bp = brug ? vaerd(brug) : null, kost = p / RT + P.slid;
          return `Køber ${nf(e, 1)} kWh til gns. <b>${kr(p)}</b>. Efter tab ind og ud (×${nf(1 / RT, 2)}) og slid (${kr(P.slid)}) koster strømmen <b>${kr(kost)}</b> pr. kWh, når den bruges.` +
            (bp !== null ? ` Den ${brug.akt === 'bsalg' ? 'sælges' : 'bruges'} ${dag(brug.s[0].t)} kl. ${hm(brug.s[0].t)}–${hm(brug.s[brug.s.length - 1].t + 1800e3)}, hvor strømmen ${brug.akt === 'bsalg' ? 'sælges til' : 'koster'} gns. <b>${kr(bp)}</b> → <b style="color:${bp - kost > 0 ? C.ok : C.err}">${bp - kost > 0 ? 'gevinst' : 'tab'} ${kr(Math.abs(bp - kost))} pr. kWh</b>.`
              : ` Strømmen gemmes til efter planens horisont (eller til slut-SOC på ${P.slutSoc} %).`);
        }
        if (x.akt === 'sollad') return `Overskudssol (${nf(e, 1)} kWh) gemmes i batteriet i stedet for at sælges til gns. ${kr(avg(x.s.map(s => s.sell)))}. Den er mere værd senere, hvor strømmen koster ${kr(Math.max(...S.map(s => s.buy || 0)))} på det dyreste.`;
        if (x.akt === 'bsalg') {
          const sp = avg(x.s.map(s => s.sell)), k = x.s.reduce((a, s) => a + kwh(s.bs), 0);
          return `Sælger ${nf(k, 1)} kWh fra batteriet til elnettet til gns. <b>${kr(sp)}</b> – efter afladningens tab og slid <b>${kr(sp * P.eff - P.slid)}</b> pr. kWh. ` +
            `Det betaler sig, fordi batteriet kan fyldes igen billigere (${sol ? 'sol eller ' : ''}billig netstrøm), før strømmen skal bruges i huset. Wattlas sætter inverteren i salgstilstand imens (Export First; på ESPHome Selling first – kun salg på mindst 600 W ud over solen – mindre kan ikke måles sikkert).`;
        }
        if (x.akt === 'aflad') {
          const kilde = tidl.length ? ladePris(tidl[tidl.length - 1]) / RT + P.slid : null;
          const delt = x.s.filter(s => s.netdel), netK = delt.reduce((a, s) => a + kwh(s.g - (s.ev || 0)), 0);
          return `Strømmen koster gns. <b>${kr(p)}</b> fra elnettet. Batteriet leverer ${nf(e, 1)} kWh i stedet` +
            (kilde !== null ? ` til ca. <b>${kr(kilde)}</b> pr. kWh (netladet strøm inkl. tab og slid) → sparer <b style="color:${C.ok}">${kr(p - kilde)}</b> pr. kWh.` : ` – strømmen i batteriet er allerede betalt${sol ? ' (eller sol)' : ''}, så kun slid på ${kr(P.slid)} tæller.`) +
            (delt.length ? ` Elnettet dækker en del af huset (${nf(netK, 1)} kWh kl. ${delt.map(s => hm(s.t)).join(', ')}): batteriet rækker ikke til hele perioden (eller må ikke aflade mere), så strømmen købes, hvor den er billigst.` : '');
        }
        const næste = senere[0];
        return `Prisen (gns. ${kr(p)}) er ikke høj nok til, at det betaler sig at bruge batteriet nu` + (næste ? ` – strømmen gemmes til ${dag(næste.s[0].t)} kl. ${hm(næste.s[0].t)}, hvor den er dyrere.` : '.');
      };
      // elbilen: højst det, den mangler (den sidste halve time fyldes sjældent helt ud)
      const evS = S.filter(s => s.ev), evW = evS.reduce((a, s) => a + s.ev, 0), evK = Math.min(kwh(evW), parseFloat(this.a('sensor.wattlas_lader', 'rest_kwh')) || Infinity), evP = evS.reduce((a, s) => a + s.ev * (s.buy || 0), 0) / evW;
      const evHtml = evS.length ? `<li><div class="si" style="background:var(--secondary-background-color);color:${C.ev}"><ha-icon icon="mdi:car-electric"></ha-icon></div>
        <div><div class="sh"><b>Elbilen lader</b><span>${dag(evS[0].t)} ${perioder(evS.map(s => s.t))}</span></div>
        <p>Får ${nf(evK, 1)} kWh til gns. <b>${kr(evP)}</b> pr. kWh, i alt ca. <b>${kr(evK * evP, 0)}</b> ${this._hass.states['switch.wattlas_lader_afgang']?.state === 'off' ? 'Den har ingen afgangstid og lader, når det er billigst.' : `Den skal være klar kl. ${esc((this.a('sensor.wattlas_lader', 'klar') || this._hass.states['time.wattlas_lader_klar']?.state || '').slice(0, 5))}.`} Er der ikke plads på faserne til både bil og batteri, går bilen forud, og batteriet får mindre end planlagt.</p></div></li>` : '';
      const segHtml = evHtml + seg.map((x, i) => `<li><div class="si" style="background:${farve[x.akt]}22;color:${farve[x.akt]}"><ha-icon icon="${ikon[x.akt]}"></ha-icon></div>
        <div><div class="sh"><b>${navn[x.akt]}</b><span>${dag(x.s[0].t)} ${hm(x.s[0].t)}–${hm(x.s[x.s.length - 1].t + 1800e3)} · SOC ${nf(x.s[0].soc)} → ${nf(x.s[x.s.length - 1].soc)} %</span></div>
        <p>${forklar(x, i)}</p></div></li>`).join('');

      // ---- tjek
      const tjek = [];
      tjek.push([socMin >= P.minSoc - 0.5, `Batteriet går aldrig under reserven på ${P.minSoc} %`, `laveste niveau i planen: ${nf(socMin)} %`]);
      tjek.push([socSlut >= P.slutSoc - 0.5, `Planen slutter med mindst ${P.slutSoc} % i batteriet`, `slutter på ${nf(socSlut)} % kl. ${hm(t1)}`]);
      const maxG = Math.max(...S.map(s => s.g || 0));
      tjek.push([maxG <= P.maxNet + 50, `Køb fra elnettet holder sig under ${nf(P.maxNet / 1000, 0)} kW (sikringerne)`, `højeste: ${nf(maxG / 1000, 1)} kW`]);
      const betaler = netLad.map(x => { const i = seg.indexOf(x), brug = seg.slice(i + 1).find(brugt); return brug ? vaerd(brug) - (ladePris(x) / RT + P.slid) : null; }).filter(v => v !== null);
      tjek.push([betaler.every(v => v > 0), 'Hver netopladning tjener sig hjem efter tab og slid', betaler.length ? `gevinst ${betaler.map(v => kr(v)).join(', ')} pr. kWh` : 'ingen netopladning med senere forbrug i planen']);
      // billigste timer valgt: ladetimer vs. de billigste timer før første afladning
      let billig = true, billigTxt = 'ingen netopladning';
      if (netLad.length) {
        const forsteAflad = S.find(s => s.akt === 'aflad' && s.t > netLad[0].s[0].t), vindue = S.filter(s => !forsteAflad || s.t < forsteAflad.t);
        // alle netladninger før næste forbrug tælles med; lille tolerance, da EMHASS spreder ladningen under netgrænsen
        const lad = vindue.filter(s => s.akt === 'netlad' && s.t >= netLad[0].s[0].t), n = lad.length;
        const graense = [...vindue.map(s => s.buy)].sort((a, b) => a - b)[n - 1], dyrest = Math.max(...lad.map(s => s.buy));
        billig = dyrest <= graense + Math.max(0.10, graense * 0.05);
        billigTxt = `${n} ladehalvtime${n === 1 ? '' : 'r'} koster op til ${kr(dyrest)} – de ${n} billigste halvtime${n === 1 ? '' : 'r'} før næste forbrug koster op til ${kr(graense)}` + (billig && dyrest > graense + 0.005 ? ' (inden for 10 øre/5 % – fx pga. grænsen for køb fra nettet)' : '');
      }
      tjek.push([billig, 'Netopladningen ligger i de billigste timer', billigTxt]);
      const valgt = this._hass.states['switch.wattlas_tidligt_solsalg']?.state === 'on' && this.a('switch.wattlas_tidligt_solsalg', 'kan') && this.a('sensor.emhass_gemt_plan', 'tidligt_solsalg') || [];  // (1.1.17: her venter batteriet med vilje)
      const foerFuldt = S.filter(s => s.salg && (s.soc || 0) < 97 && s.akt !== 'sollad' && s.akt !== 'bsalg'), solSalg = foerFuldt.filter(s => !valgt.includes(new Date(s.t) / 1000)), venter = foerFuldt.length - solSalg.length;  // (planlagt salg fra batteriet er ikke solsalg)
      if (sol) tjek.push([solSalg.length === 0, venter ? 'Solstrøm sælges først, når batteriet er fuldt – eller prisen er høj' : 'Solstrøm sælges først, når batteriet er fuldt', solSalg.length ? `${solSalg.length} halvtimer sælger, mens batteriet ikke lader` : venter ? `${venter} halvtimer venter batteriet, mens prisen er høj` : 'intet salg før batteriet er fuldt']);
      tjek.push([(alder ?? 99) < 12 && ['Optimal', 'Optimal (Incumbent)'].includes(status), 'Planen er frisk og beregnet', `${esc(status || '?')} · ${nf(alder, 0)} min gammel · ${esc(mode || '')}`]);
      const okN = tjek.filter(x => x[0]).length;

      // ---- grafer
      const W = this.w('full');
      const effekt = this.effektGraf(S, W), pris = this.prisGraf(S, W);
      const top = `<div class="hero"><div><h2>Wattlas · planens logik</h2><p>EMHASS har beregnet de næste <b>${S.length / 2} timer</b> (${dag(t0)} ${hm(t0)} → ${dag(t1)} ${hm(t1)}). Beregnet kl. ${gen ? hm(gen * 1000) : '–'} · ${nf(alder, 0)} min siden · status <b>${esc(status || '?')}</b>.</p></div>
        <div class="score ${okN === tjek.length ? 'ok' : 'warn'}"><b>${okN}/${tjek.length}</b><span>tjek bestået</span></div></div>`;
      const kpi = (t, v, sub, c, i) => `<div class="kpi"><div class="ki" style="background:${c}22;color:${c}"><ha-icon icon="${i}"></ha-icon></div><div><div class="kv">${v}</div><div class="kl">${t}</div><div class="ks">${sub}</div></div></div>`;
      const kpis = `<div class="kpis">
        ${kpi('Forventet regning', kr(medKr, 0), `uden batteri ${kr(udenKr, 0)} → sparer ${kr(udenKr - medKr, 0)}`, C.ok, 'mdi:cash-check')}
        ${kpi('Køb fra elnettet', nf(impK, 1) + ' kWh', `${kr(impKr, 0)} · gns. ${kr(impK ? impKr / impK : null)}`, C.net, 'mdi:transmission-tower-import')}
        ${sol ? kpi('Sol i perioden', nf(pvK, 1) + ' kWh', `husforbrug ${nf(lK, 1)} kWh`, C.sol, 'mdi:white-balance-sunny') : kpi('Husforbrug', nf(lK, 1) + ' kWh', 'i perioden', C.sol, 'mdi:home-lightning-bolt')}
        ${kpi('Batteri', `${nf(chK, 1)} / ${nf(disK, 1)} kWh`, `lades / aflades · slid ${kr(disK * P.slid, 0)}`, C.bat, 'mdi:battery-sync')}
        ${kpi('Batteriniveau', `${nf(S[0].soc)} → ${nf(socSlut)} %`, `laveste ${nf(socMin)} %`, C.hus, 'mdi:battery-heart-variant')}
        ${kpi('Elpris i perioden', `${nf(Math.min(...buys), 2)}–${nf(Math.max(...buys), 2)}`, `kr./kWh · spænd ${kr(Math.max(...buys) - Math.min(...buys))}`, C.warn, 'mdi:currency-usd')}</div>`;
      const grundlag = `<table class="tbl kv2"><tbody>
        <tr><td>Hvad EMHASS minimerer</td><td>Samlet pris = køb fra nettet − salg + slid på batteriet (${kr(P.slid)} pr. afladet kWh), over hele horisonten</td></tr>
        <tr><td>Batteri</td><td>${nf(P.cap, 2)} kWh · må ikke under ${P.minSoc} % · skal slutte på mindst ${P.slutSoc} %</td></tr>
        <tr><td>Tab</td><td>${nf(P.eff * 100)} % ind og ${nf(P.eff * 100)} % ud → ${nf(RT * 100, 1)} % kommer tilbage</td></tr>
        <tr><td>Maks. effekt</td><td>lade ${nf(this.n('sensor.emhass_ui_plan_ladegraense_w') / 1000, 1)} kW · aflade ${nf(this.n('sensor.emhass_ui_afladegraense_w') / 1000, 1)} kW · fra nettet ${nf(P.maxNet / 1000, 0)} kW</td></tr>
        <tr><td>Salg fra batteri</td><td>${this._hass.states['switch.wattlas_batterisalg']?.state === 'on' && ((w, v) => w?.startsWith('number.') ? Number(this.a(w, 'min')) <= Number(v) && Number(v) <= Number(this.a(w, 'max')) : (this.a(w, 'options') || []).includes(v))(this.a('switch.wattlas_batterisalg', 'arbejdstilstand'), this.a('switch.wattlas_batterisalg', 'salgsvalg') || 'Export First') ? `Ja (eksperimentel) – planen sælger ${nf(sum(s => kwh(s.bs)), 1)} kWh fra batteriet i perioden, når salgsprisen efter tab og slid betaler sig.` : (() => { const e = P.eff, hus = buys.map(b => b * e - P.slid), sl = Math.max(...S.map(s => s.sell || 0)) * e - P.slid; return `Nej – kun overskudssol sælges. Efter afladningens tab og slid er en kWh fra batteriet værd ${nf(Math.min(...hus), 2)}–${nf(Math.max(...hus), 2)} kr. i huset og højst ${nf(sl, 2)} kr. solgt. ${sl > Math.min(...hus) ? 'I timer med høj salgspris kan salg betale sig, når batteriet har mere, end huset bruger, før det fyldes igen – prøv Hvad-hvis.' : 'Strømmen er mest værd i huset.'}`; })()}</td></tr>
        <tr><td>Solprognose</td><td>${sol ? `Solprognose (Wattlas-indstilling) – ${nf(pvK, 1)} kWh i perioden` : 'Ingen solceller (valgt i opsætningen)'}</td></tr>
        <tr><td>Husprognose</td><td>Sidste 8 døgn halvtime for halvtime, justeret for udetemperatur – ${nf(lK, 1)} kWh</td></tr>
        <tr><td>Priser</td><td>Spotpris + nettarif (lav/høj/spids) + elafgift + moms (køb) · spot − gebyrer (salg)</td></tr>
        <tr><td>Genberegning</td><td>Hvert 5. minut med friske målinger · styringen følger planen hvert 30. sekund</td></tr></tbody></table>`;
      const rows = S.map(s => `<tr><td>${dag(s.t)} ${hm(s.t)}</td><td>${nf(s.buy, 2)}</td><td>${nf(s.sell, 2)}</td>${sol ? `<td>${nf((s.pv || 0) / 1000, 1)}</td>` : ''}<td>${nf((s.l || 0) / 1000, 1)}</td>${evS.length ? `<td>${nf((s.ev || 0) / 1000, 1)}</td>` : ''}
        <td style="color:${(s.b || 0) < -150 ? C.net : (s.b || 0) > 150 ? C.bat : 'inherit'}">${nf(-(s.b || 0) / 1000, 1)}</td><td>${nf((s.g || 0) / 1000, 1)}</td><td>${nf(s.soc)} %</td>
        <td><span class="tag" style="background:${farve[s.akt]}33;color:${farve[s.akt]}">${navn[s.akt].replace('Batteriet ', '')}</span></td></tr>`).join('');
      const tabel = `<button class="lnk" data-a="tabel">${this._open ? 'Skjul' : 'Vis'} alle ${S.length} halvtimer ›</button>${this._open ? `<div class="scroll"><table class="tbl"><thead><tr><th>Tid</th><th>Køb kr.</th><th>Salg kr.</th>${sol ? '<th>Sol kW</th>' : ''}<th>Hus kW</th>${evS.length ? '<th>Elbil kW</th>' : ''}<th>Batteri ind kW</th><th>Net kW</th><th>SOC</th><th>Handling</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}`;
      const card = (t, i, inner, x = '') => `<section class="card ${x}"><h3><ha-icon icon="${i}"></ha-icon>${t}</h3>${inner}</section>`;
      return top + kpis +
        card('Pris og batteriniveau', 'mdi:chart-bar', pris + this.legend([[S.some(s => s.akt === 'netlad' && s.b > -1000) ? 'Lader fra net (lys = under 1 kW)' : 'Lader fra net', C.net], ...(sol ? [['Lader fra sol', C.sol]] : []), ['Batteri forsyner (grå top = del fra elnettet)', C.bat], ['Batteriet sælger', C.salg], ['Hviler', C.mut], ...(evS.length ? [['Elbilen lader (stribe under søjlerne)', C.ev]] : []), ['Batteriniveau (højre akse)', C.hus]])) +
        card('Energi pr. halvtime', 'mdi:chart-timeline-variant', effekt + this.legend([...(sol ? [['Sol', C.sol]] : []), ['Fra elnettet', C.net], ['Fra batteriet', C.bat], ...(evS.length ? [['Til elbilen', C.ev]] : []), ['Ind i batteriet', '#7c3aed'], ['Solgt', C.salg], ['Husforbrug', C.hus]])) +
        `<div class="g2">${card('Hvorfor gør planen sådan?', 'mdi:head-question-outline', `<ul class="seg">${segHtml}</ul>`)}
        <div class="stack">${card('Tjek – er planen fornuftig?', 'mdi:clipboard-check-outline', `<ul class="chk">${tjek.map(([ok, t, d]) => `<li><ha-icon icon="${ok ? 'mdi:check-circle' : 'mdi:alert-circle'}" style="color:${ok ? C.ok : C.warn}"></ha-icon><div><b>${t}</b><span>${d}</span></div></li>`).join('')}</ul>`)}
        ${card('Det regner EMHASS ud fra', 'mdi:calculator-variant-outline', grundlag)}</div></div>` +
        card('Halvtime for halvtime', 'mdi:table', tabel);
    }

    // h = {g: 'pris'|'effekt', t: halvtimens start} eller null. Husker tiden, ikke nummeret: første halvtime falder ud af planen hver halve time.
    _vis(h) {
      const S = this._S || [], i = h ? S.findIndex(s => s.t === h.t) : -1, s = S[i];
      this._hov = s ? h : null;
      this.shadowRoot.querySelectorAll('.gw').forEach(w => { const svg = w.querySelector('svg'), mk = svg.querySelector('.mk'), tip = w.querySelector('.tip');
        mk.setAttribute('visibility', s ? 'visible' : 'hidden'); tip.hidden = !s || svg.dataset.g !== h.g; if (!s) return;
        const p = svg.querySelector('polyline').points.getItem(i), pct = p.x / svg.viewBox.baseVal.width * 100, c = mk.querySelector('circle');
        mk.setAttribute('transform', `translate(${p.x})`); c.setAttribute('cy', p.y); c.setAttribute('r', svg.dataset.g === 'pris' && s.soc === undefined ? 0 : 5);
        if (tip.hidden) return;
        // boksen står på den side af markøren, hvor der er plads (i %, så bredden ikke skal måles); på smal skærm ligger den over grafen (CSS)
        tip.innerHTML = this.tip(s, h.g === 'effekt'); tip.style.left = pct > 50 ? 'auto' : `calc(${pct}% + 14px)`; tip.style.right = pct > 50 ? `calc(${100 - pct}% + 14px)` : 'auto';
        tip.classList.remove('ned'); tip.classList.toggle('ned', tip.getBoundingClientRect().top < 60); });  // smal skærm uden plads over grafen (HA's toplinje er 56 px): under grafen
    }

    // boksens indhold: faste rækker i hele planen, så den ikke skifter højde, mens man trækker. mere = også sol og hus (energigrafen). Kun tal og faste ord (intet at esc'e).
    tip(s, mere) {
      const S = this._S, b = s.b || 0, g = s.g || 0, kw = w => nf(Math.abs(w) / 1000, 1) + ' kW', r = (k, v) => `<span>${k}</span><span>${v}</span>`;
      return `<b>${dag(s.t)} ${hm(s.t)}–${hm(s.t + 18e5)}</b><div class="ta"><i style="background:${farve[s.akt]}"></i>${navn[s.akt]}</div><div class="tr">` +
        r('Købspris', `<b>${kr(s.buy)}</b>`) + r('Salgspris', kr(s.sell)) +
        r('Batteri', `<b>${nf(s.soc)} %</b>` + (b < -150 ? ` · lader ${kw(b)}` : b > 150 ? ` · aflader ${kw(b)}` : '')) +  // (150 W: samme grænse som handlingen)
        (S.some(x => x.ev) ? r('Elbil', s.ev ? `lader ${kw(s.ev)}` : 'lader ikke') : '') +
        r('Elnet', (g >= 50 ? `køber ${kw(g)}` : g <= -50 ? `sælger ${kw(g)}` : '–') + (s.netdel ? ` · net-andel ${nf(s.netdel * 100)} %` : '')) +
        (mere ? (S.some(x => x.pv > 0) ? r('Sol', kw(s.pv || 0)) : '') + r('Hus', kw(s.l || 0)) : '') + '</div>';
    }

    // fælles ramme om en graf: markør (lodret linje + prik), et gennemsigtigt felt øverst, der fanger mus og finger (og holder søjlernes <title> nede), og boksen
    ramme(g, W, H, T, B, tekst, indhold) {
      return `<div class="gw"><svg viewBox="0 0 ${W} ${H}" class="chart" data-g="${g}" tabindex="0" aria-label="${tekst}. Piletasterne flytter markøren.">${indhold}<g class="mk" visibility="hidden"><line y1="${T}" y2="${H - B}"/><circle r="5"/></g><rect width="${W}" height="${H}" fill="transparent"/></svg><div class="tip" role="status" hidden></div></div>`;
    }

    legend(items) { return `<div class="legend">${items.map(([n, c]) => `<span><i style="background:${c}"></i>${n}</span>`).join('')}</div>`; }

    // søjlens højde er prisen, ikke mængden: en opladning under 1 kW tegnes svagt, så den ikke ligner en rigtig ladetime (1.1.13)
    // søjler = købspris farvet efter handling, linje = SOC (højre akse 0-100 %)
    prisGraf(S, W) {
      const H = 280, L = 46, R = 44, T = 14, B = 30, n = S.length, bw = (W - L - R) / n;
      const mx = Math.ceil(Math.max(...S.map(s => s.buy || 0)) * 2) / 2 || 1;
      const y = v => T + (H - T - B) * (1 - v / mx), ys = v => T + (H - T - B) * (1 - v / 100);
      const svag = s => s.akt === 'netlad' && s.b > -1000;
      let g = '';
      for (let k = 0; k <= 4; k++) { const v = mx * k / 4; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="gl"/><text x="${L - 6}" y="${y(v) + 4}" class="ax" text-anchor="end">${nf(v, 1)}</text><text x="${W - R + 6}" y="${y(v) + 4}" class="ax">${nf(k * 25)}%</text>`; }
      g += `<line x1="${L}" x2="${W - R}" y1="${ys(P.minSoc)}" y2="${ys(P.minSoc)}" stroke="${C.err}" stroke-dasharray="3 4" stroke-width="1"/>`;
      const every = Math.max(1, Math.ceil(n * 44 / W));
      S.forEach((s, i) => { const x = L + i * bw, v = s.buy || 0;
        // nettets andel som grå top på søjlen (mindst 3 px, så en lille andel kan ses) – lilla er kun opladning (1.1.10)
        const del = s.netdel ? ` · batteri ${nf((s.b || 0) / 1000, 1)} kW + elnettet ${nf((s.g || 0) / 1000, 1)} kW` : '', hb = H - B - y(v), nh = s.netdel ? Math.min(hb, Math.max(3, hb * s.netdel)) : 0;
        g += `<rect x="${x + 1}" y="${y(v) + nh}" width="${Math.max(1, bw - 2)}" height="${hb - nh}" rx="2" fill="${farve[s.akt]}" opacity="${svag(s) ? '.35' : '.85'}"><title>${dag(s.t)} ${hm(s.t)}: køb ${kr(v)}, salg ${kr(s.sell)} · SOC ${nf(s.soc)} %${del}</title></rect>`;
        if (s.netdel) g += `<rect x="${x + 1}" y="${y(v)}" width="${Math.max(1, bw - 2)}" height="${nh}" rx="2" fill="${C.mut}" opacity=".85"><title>${dag(s.t)} ${hm(s.t)}${del}</title></rect>`;
        if (s.ev) g += `<rect x="${x}" y="${H - B + 2}" width="${bw}" height="5" fill="${C.ev}"><title>${hm(s.t)} elbilen lader: ${nf(s.ev / 1000, 1)} kW</title></rect>`;
        if (i % every === 0) g += `<text x="${x + bw / 2}" y="${H - 10}" class="ax" text-anchor="middle">${hm(s.t)}</text>`;
        if (i && new Date(s.t).getHours() === 0 && new Date(s.t).getMinutes() === 0) g += `<line x1="${x}" x2="${x}" y1="${T}" y2="${H - B}" stroke="var(--secondary-text-color)" stroke-dasharray="2 3"/><text x="${x + 4}" y="${T + 10}" class="ax">${dag(s.t)}</text>`; });
      g += `<polyline points="${S.map((s, i) => `${L + i * bw + bw / 2},${ys(s.soc || 0)}`).join(' ')}" fill="none" stroke="${C.hus}" stroke-width="3" stroke-linejoin="round"/>`;
      const nuX = L + (Date.now() - S[0].t) / 1800e3 * bw;
      if (nuX >= L && nuX <= W - R) g += `<line x1="${nuX}" x2="${nuX}" y1="${T}" y2="${H - B}" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 3" opacity=".8"/><text x="${nuX + 4}" y="${H - B - 6}" class="ax" fill="#fff">nu</text>`;
      g += `<text x="${L}" y="${T - 2}" class="ax">kr./kWh</text>`;
      return this.ramme('pris', W, H, T, B, 'Pris og batteriniveau pr. halve time', g);
    }

    // over nul: hvor strømmen kommer fra (sol, net, batteri). under nul: hvor den går hen ud over huset (batteri ind, salg)
    effektGraf(S, W) {
      const H = 300, L = 46, R = 14, T = 14, B = 30, n = S.length, bw = (W - L - R) / n;
      const op = S.map(s => [Math.min(s.pv || 0, (s.l || 0) + Math.max(0, -(s.b || 0)) + Math.max(0, -(s.g || 0))), Math.max(0, s.g || 0), Math.max(0, s.b || 0)]);
      op.forEach((o, i) => { let r = S[i].ev || 0; o[3] = 0; for (const k of [1, 0, 2]) { const v = Math.min(r, Math.max(0, o[k])); o[k] -= v; o[3] += v; r -= v; } });  // elbilens del af det, der kommer ind: først fra nettet
      const ned = S.map(s => [Math.max(0, -(s.b || 0)), Math.max(0, -(s.g || 0))]);
      const top = Math.max(...op.map(a => a[0] + a[1] + a[2] + a[3]), ...S.map(s => s.l || 0), 1) / 1000, bund = Math.max(...ned.map(a => a[0] + a[1]), 0) / 1000;
      const mx = Math.ceil(top / 2) * 2, mn = -Math.ceil(bund / 2) * 2;
      const y = v => T + (H - T - B) * (1 - (v - mn) / ((mx - mn) || 1));
      let g = '';
      for (let k = 0; k <= 5; k++) { const v = mn + (mx - mn) * k / 5; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="gl"/><text x="${L - 6}" y="${y(v) + 4}" class="ax" text-anchor="end">${nf(v, 0)}</text>`; }
      const every = Math.max(1, Math.ceil(n * 44 / W));
      S.forEach((s, i) => { const x = L + i * bw + 1, w = Math.max(1, bw - 2);
        let acc = 0; [[op[i][0], C.sol, 'sol'], [op[i][1], C.net, 'fra nettet'], [op[i][2], C.bat, 'fra batteriet'], [op[i][3], C.ev, 'til elbilen']].forEach(([v, c, nm]) => { v /= 1000; if (v <= 0) return;
          g += `<rect x="${x}" y="${y(acc + v)}" width="${w}" height="${y(acc) - y(acc + v)}" fill="${c}"><title>${hm(s.t)} ${nm}: ${nf(v, 1)} kW</title></rect>`; acc += v; });
        acc = 0; [[ned[i][0], '#7c3aed', 'ind i batteriet'], [ned[i][1], C.salg, 'solgt']].forEach(([v, c, nm]) => { v /= 1000; if (v <= 0) return;
          g += `<rect x="${x}" y="${y(-acc)}" width="${w}" height="${y(-acc - v) - y(-acc)}" fill="${c}"><title>${hm(s.t)} ${nm}: ${nf(v, 1)} kW</title></rect>`; acc += v; });
        if (i % every === 0) g += `<text x="${x + bw / 2}" y="${H - 10}" class="ax" text-anchor="middle">${hm(s.t)}</text>`; });
      g += `<line x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}" stroke="var(--secondary-text-color)"/>`;
      g += `<polyline points="${S.map((s, i) => `${L + i * bw + bw / 2},${y((s.l || 0) / 1000)}`).join(' ')}" fill="none" stroke="${C.hus}" stroke-width="2.5" stroke-dasharray="5 3"/>`;
      const nuX = L + (Date.now() - S[0].t) / 1800e3 * bw;
      if (nuX >= L && nuX <= W - R) g += `<line x1="${nuX}" x2="${nuX}" y1="${T}" y2="${H - B}" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 3" opacity=".8"/><text x="${nuX + 4}" y="${H - B - 6}" class="ax" fill="#fff">nu</text>`;
      g += `<text x="${L}" y="${T - 2}" class="ax">kW</text>`;
      return this.ramme('effekt', W, H, T, B, 'Energi pr. halve time', g);
    }
  }

  const CSS = `
  :host{display:block}.app{container:pl/inline-size;font-family:var(--ha-font-family-body,Roboto,sans-serif);color:var(--primary-text-color);max-width:1500px;margin:0 auto;padding:8px 12px 40px}
  .hero{display:flex;justify-content:space-between;align-items:center;gap:16px;margin:4px 0 16px}.hero h2{margin:0 0 4px;font-size:24px}.hero p{margin:0;color:var(--secondary-text-color);font-size:14px}
  .score{border-radius:16px;padding:10px 18px;text-align:center;flex:none}.score b{display:block;font-size:26px}.score span{font-size:12px}
  .score.ok{background:#22c55e22;color:${C.ok}}.score.warn{background:#f59e0b22;color:${C.warn}}
  .kpis{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));margin-bottom:16px}
  .kpi{display:flex;gap:12px;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:16px;padding:14px}
  .ki{width:42px;height:42px;border-radius:12px;display:grid;place-items:center;flex:none}.kv{font-size:20px;font-weight:700}.kl{font-size:13px;color:var(--secondary-text-color)}.ks{font-size:12px;color:var(--secondary-text-color);margin-top:4px}
  .card{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:16px;padding:16px 18px;margin-bottom:16px;min-width:0}
  .card h3{margin:0 0 12px;font-size:16px;display:flex;gap:8px;align-items:center}.card h3 ha-icon{--mdc-icon-size:20px;color:var(--secondary-text-color)}
  .g2{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:16px}.stack{display:flex;flex-direction:column}
  .chart{width:100%;height:auto;display:block}.gl{stroke:var(--divider-color)}.ax{fill:var(--secondary-text-color);font-size:12px}
  .gw{position:relative}.chart{touch-action:pan-y;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
  .mk{pointer-events:none}.mk line{stroke:var(--primary-text-color);opacity:.7}.mk circle{fill:var(--card-background-color);stroke:${C.hus};stroke-width:3}
  .tip{position:absolute;top:10px;z-index:1;pointer-events:none;white-space:nowrap;font-size:13px;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:12px;padding:10px 12px;box-shadow:0 6px 18px #0006}
  .ta{display:flex;align-items:center;gap:6px;margin:3px 0 8px}.ta i{width:10px;height:10px;border-radius:3px}
  .tr{display:grid;grid-template-columns:auto auto;gap:3px 14px}.tr span:nth-child(odd){color:var(--secondary-text-color)}.tr span:nth-child(even){text-align:right}
  .legend{display:flex;gap:16px;flex-wrap:wrap;justify-content:center;font-size:13px;color:var(--secondary-text-color);margin-top:6px}.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px}
  ul{list-style:none;margin:0;padding:0}
  .seg li{display:flex;gap:12px;padding:12px 0;border-bottom:1px solid var(--divider-color)}.seg li:last-child{border:0}
  .si{width:38px;height:38px;border-radius:10px;display:grid;place-items:center;flex:none}.sh b{display:block}.sh span{font-size:12px;color:var(--secondary-text-color)}
  .seg p{margin:6px 0 0;font-size:13px;line-height:1.55;color:var(--secondary-text-color)}.seg p b{color:var(--primary-text-color)}
  .chk li{display:flex;gap:10px;padding:9px 0;border-bottom:1px solid var(--divider-color)}.chk li:last-child{border:0}.chk b{display:block;font-size:14px}.chk span{font-size:12px;color:var(--secondary-text-color)}
  .tbl{width:100%;border-collapse:collapse;font-size:13px}.tbl th{text-align:left;font-size:12px;color:var(--secondary-text-color);padding:7px;background:var(--secondary-background-color);position:sticky;top:0}
  .tbl td{padding:7px;border-bottom:1px solid var(--divider-color)}.kv2 td:first-child{color:var(--secondary-text-color);width:34%;vertical-align:top}
  .tag{font-size:11px;padding:2px 8px;border-radius:8px;white-space:nowrap}.scroll{max-height:520px;overflow:auto;margin-top:10px}
  .lnk{border:0;background:var(--secondary-background-color);color:${C.blue};font:inherit;font-weight:600;padding:8px 14px;border-radius:10px;cursor:pointer}
  @container pl (max-width:900px){.g2{grid-template-columns:1fr}.hero{flex-direction:column;align-items:flex-start}}
  @container pl (max-width:600px){.tip{top:auto;bottom:calc(100% + 6px);left:0!important;right:auto!important}.tip.ned{top:calc(100% + 6px);bottom:auto}}`;

  if (!customElements.get('emhass-plan-card')) customElements.define('emhass-plan-card', EmhassPlanCard);
  if (!customElements.get('emhass-plan-card' + ENDELSE)) customElements.define('emhass-plan-card' + ENDELSE, class extends EmhassPlanCard {});
  window.customCards = window.customCards || [];
  window.customCards.push({type: 'emhass-plan-card', name: 'EMHASS planens logik', description: 'Forklarer EMHASS-planen'});
  console.info('%c EMHASS-PLAN ' + VERSION, 'background:#34d399;color:#000;padding:2px 6px;border-radius:4px');
})();
