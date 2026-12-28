// Wattlas – energi-app som "hjemmeside" i Home Assistant. Ét kort, egne SVG-grafer, ingen afhængigheder.
// Faner: Live · Økonomi · Historik · Elpris · Solprognose.
// Data: hass.states (live), wattlas.historik (daglig historik fra langtidsstatistikken), recorder-statistik (i dag),
// sensor.energi_dagslog (sparet kr. pr. dag).
// 1.1.11: navnet med versionen i. Et element kan kun registreres én gang pr. side: en åben app beholdt ellers det gamle kort efter en opdatering
const ENDELSE = new URL(import.meta.url).search.toLowerCase().replace(/[^a-z0-9]+/g, '-');
if (!customElements.get('emhass-plan-card' + ENDELSE)) import('./emhass-plan-card.js' + new URL(import.meta.url).search).catch(e => console.warn('Wattlas: planens logik kunne ikke hentes', e));
(() => {
  const VERSION = '3.0.5';
  // Wattlas HUD-palet (bevidst forskellig fra SunMate)
  const C = {sol: '#fbbf24', net: '#f472b6', hus: '#22d3ee', bat: '#34d399', ev: '#a78bfa', ok: '#4ade80', warn: '#fb923c', err: '#fb7185',
    goal: '#64748b', blue: '#818cf8', cyan: '#22d3ee', lav: '#4ade80', hoej: '#fb923c', spids: '#fb7185'};
  const SEED = {};
  let FOER_NOV = 0, FOER_DATO = null; // kort-konfiguration: startsaldo (kr. sparet før Wattlas) og startsaldo_dato
  let START = ymd0(new Date()); // sættes fra date.solcelle_start_dato
  const LOGO = new URL('./wattlas-logo.svg', import.meta.url).href;
  let T = {}; // tariffer fra Wattlas-indstillingerne
  function ymd0(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }
  const MAANED = ['januar', 'februar', 'marts', 'april', 'maj', 'juni', 'juli', 'august', 'september', 'oktober', 'november', 'december'];
  const MDK = ['jan', 'feb', 'mar', 'apr', 'maj', 'jun', 'jul', 'aug', 'sep', 'okt', 'nov', 'dec'];
  const UGEDAG = ['søn', 'man', 'tir', 'ons', 'tor', 'fre', 'lør'];

  const nf = (v, d = 0) => v === null || v === undefined || isNaN(v) ? '–' :
    Number(v).toLocaleString('da-DK', {minimumFractionDigits: d, maximumFractionDigits: d});
  const kr = (v, d = 0) => nf(v, d) + ' kr.';
  // laderens tilstand og valgene, som siden Elbil og boksen skriver dem
  const GRUND = {fra: 'Wattlas har sluppet laderen', stop: 'Stoppet', starter: 'Starter', lader: 'Lader', faserne: 'Lader – skruet ned, så faserne holder', 'lidt plads': 'Lader på laveste strøm – lidt plads på faserne',
    'ingen plads': 'Venter: for lidt plads på faserne', 'over sikring': 'Holder igen: en fase er over hovedsikringen', hviler: 'Holder en kort pause', 'skifter faser': 'Skifter mellem én og tre faser', venter: 'Venter på de billige timer', sol: 'Venter på sol',
    'færdig': 'Færdig', frakoblet: 'Ingen bil tilsluttet', 'status ukendt': 'Laderen svarer ikke lige nu', 'målinger mangler': 'Venter: husets målinger mangler', 'bilen tager ikke imod': 'Bilen tager ikke imod (fuld, eller dens egen tidsplan)',
    'effekten mangler': 'Stoppet: laderen melder ikke sin effekt. Prøver igen om lidt', 'uden for målingen': 'Stoppet: laderen ses ikke i husets måling', 'ikke prøvet': 'Stoppet: kør prøven under Konfigurer → Elbil-lader', 'grænser': 'Højeste strøm er ikke sat',
    'laderen melder fejl': 'Laderen melder selv en fejl', 'benzin er billigst': 'Venter: strømmen er dyrere end benzin lige nu', 'elprisen mangler': 'Venter: elprisen mangler'};
  const LADVALG = {klar: 'Auto', lad_nu: 'Lad nu', sol: 'Solladning', stop: 'Stop', fra: 'Slip laderen'};
  const kw = w => w >= 1000 ? nf(w / 1000, 1) + ' kW' : nf(w) + ' W';
  const dagLast = r => r.pv + r.b - r.s - r.ch + r.dis;  // dagens husforbrug ud fra tællerne
  const krt = v => (v >= 0 ? '+' : '−') + nf(Math.abs(v), 2) + ' kr/t'; // fortegn efter beløbet: negativ pris giver ikke "+-"
  const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const pd = s => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
  const addD = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
  const SOL_MD = [2.1, 4.1, 8.1, 11.9, 14.0, 14.1, 14.0, 11.9, 8.9, 6.0, 2.9, 2.0]; // % af årets solproduktion pr. måned (sum 100)
  // Mål pr. dag: investeringen tjent hjem på 15 år, fordelt efter årstid – halvt jævnt (batteri og priser sparer hele året), halvt efter solen.
  // shortcut: fast solfordeling for et sydvendt anlæg i Danmark (PVGIS-skøn); brug anlæggets egen historik, når der er et helt år
  const maalDag = (inv, d) => { const m = d.getMonth(); return Math.max(1, inv / 15 * (0.5 / 12 + 0.5 * SOL_MD[m] / 100) / new Date(d.getFullYear(), m + 1, 0).getDate()); };
  // din pris i dag: hver times købte kWh (kt[time]) × timens købspris, mod det enkle gennemsnit af timerne indtil nu (det, timingen gav)
  // kvarterpriser (og vintertidens dobbelte kl. 02): timens kWh deles ligeligt på timens priser – ellers taltes den én gang pr. pris (audit 4/12 E2)
  const dinPris = (pi, kt, nuH) => { const n = {}; pi.forEach(p => { n[p.h] = (n[p.h] || 0) + 1; });
    const kp = pi.filter(p => kt[p.h] > 0), kwh = kp.reduce((a, p) => a + kt[p.h] / n[p.h], 0), hidtil = pi.filter(p => p.h <= nuH);
    return {kwh, din: kwh > 0.05 ? kp.reduce((a, p) => a + kt[p.h] / n[p.h] * p.buy, 0) / kwh : null, gns: hidtil.length ? hidtil.reduce((a, p) => a + p.buy, 0) / hidtil.length : null}; };
  // varmt vand: mål (water_heater/number) eller boost (kontakt/valgliste/knap)
  const vvBoost = dom => ['select', 'input_select', 'switch', 'input_boolean', 'button'].includes(dom);
  const vvGyldig = e => /^(water_heater|number|select|input_select|switch|input_boolean|button)[.][a-z0-9_]+$/.test(e);
  // valglisten: alle water_heater + entiteter, hvis id eller navn ligner varmt vand, og den valgte (aldrig Wattlas' egne)
  // doms: kun de domæner, "Styres ved" tillader (ingen = alle)
  const vvKandidater = (states, valgt, doms) => { const ord = /vand|water|tank|dhw|boiler|beholder|elpatron|heater|varm/i;
    return Object.keys(states).filter(e => e === valgt || (vvGyldig(e) && !e.split('.')[1].startsWith('wattlas_') && (!doms || doms.includes(e.split('.')[0]))
      && (e.startsWith('water_heater.') || ord.test(e) || ord.test(states[e].attributes?.friendly_name || '')))).sort(); };
  // "Styres ved" (varmtvand.MAADER) og "Hvornår" i ord (standard = reglen fra før valgene: billigste tredjedel eller 1,5 kW sol)
  const VV_MAADER = {maal: ['water_heater', 'number'], liste: ['select', 'input_select'], kontakt: ['switch', 'input_boolean'], knap: ['button']};
  const VV_MAADE_TEKST = {automatisk: 'Automatisk (efter beholderen)', maal: 'Hæv måltemperaturen', liste: 'Vælg i en liste', kontakt: 'Tænd en kontakt', knap: 'Tryk på en knap'};
  const vvHvile = v => /^(off|fra|slukket|sluk|none|ingen)$/i.test((v || '').trim());  // et boost-valg, der er beholderens hvile (fx "Off")
  const vvKomma = (x, d) => x.toFixed(d).replace('.', ',');
  const vvHvornaar = (billigst, prisU, solW, fra, til) => { const d = [];
    if (billigst && billigst !== 'fra') d.push(`i den billigste ${billigst} af døgnets timer`);
    if (prisU > 0) d.push(`når købsprisen er højst ${vvKomma(prisU, 2)} kr./kWh`);
    if (solW > 0) d.push(`når solen sender over ${vvKomma(solW / 1000, 1)} kW ud på nettet`);
    if (fra && til && fra !== til) d.push(`mellem kl. ${fra} og ${til}`);
    return d.join(', eller '); };
  // elbil: ca. ladetid ved laderens fulde effekt (W), rundet op til 10 min. Kun et skøn: faserne og husets forbrug kan skrue strømmen ned
  // Solladning: ved hvor meget soloverskud laderen starter og når fuld strøm, når tilskuddet t (W) lægges oven i. pmin/pmax = laveste/fulde effekt (W)
  const solstart = (pmin, pmax, t) => { if (!(pmin > 0) || !(pmax >= pmin)) return ''; t = t > 0 ? t : 0; const kw = w => (Math.max(0, w - t) / 1000).toFixed(1).replace('.', ',') + ' kW';
    return pmax <= t ? 'lader med fuld strøm, også uden sol' : pmin <= t ? 'lader også uden sol · fuld strøm ved ' + kw(pmax) + ' overskud' : 'starter ved ca. ' + kw(pmin) + ' overskud · fuld strøm ved ' + kw(pmax); };
  const ladetid = (kwh, w) => { if (!(kwh > 0.05) || !(w >= 1000)) return ''; const m = Math.ceil(kwh * 6e4 / w / 10) * 10; return 'ca. ' + (m >= 60 ? Math.floor(m / 60) + ' t' + (m % 60 ? ' ' + m % 60 + ' min' : '') : m + ' min'); };
  // Plan mod virkelighed: planens halve timer og de målte timer lægges sammen pr. rigtig time (Unix-time), ikke pr. klokkeslæt –
  // så døgn med 23 og 25 timer (sommer-/vintertid) ikke lægger de to kl. 02 sammen. P: [tid, pv, last, net, køb, salg] (tid = Unix-sekunder,
  // ældre planer "HH:MM"), M: timestatistik, a–b: døgnet i ms. Giver de timer, der både er planlagt og målt, med x = timer efter midnat.
  const planMaal = (P, M, a, b) => {
    const T = {}, H = id => { const o = {}; (M[id] || []).forEach(r => { o[Math.floor(new Date(r.start).getTime() / 36e5)] = r.mean; }); return o; };
    const sol = H('sensor.emhass_solproduktion_samlet'), last = H('sensor.emhass_m_load_w_totalpower'), net = H('sensor.emhass_m_grid_out_total_power');
    P.forEach(([t, pv, l, g, kb, sg]) => {
      const ms = typeof t === 'number' ? t * 1000 : new Date(a).setHours(+t.slice(0, 2), +t.slice(3, 5)), k = Math.floor(ms / 36e5);
      if (!(ms >= a && ms < b)) return;
      const o = T[k] || (T[k] = {x: (k * 36e5 - a) / 36e5 + 0.5, pv: 0, l: 0, kr: 0, kb: 0, sg: 0, n: 0});
      o.pv += pv / 2000; o.l += l / 2000; o.kr += g > 0 ? g / 2000 * kb : g / 2000 * sg; o.kb += kb; o.sg += sg; o.n++;
    });
    return Object.keys(T).map(Number).filter(k => net[k] !== undefined && last[k] !== undefined).sort((x, y) => x - y)
      .map(k => ({...T[k], sol: Math.max(0, sol[k] || 0) / 1000, last: last[k] / 1000, net: net[k] / 1000}));
  };
  const monday = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const tarif = hr => hr < 6 ? 'lav' : (hr >= 17 && hr < 21 ? 'spids' : 'hoej');  // nettariffens tidsrum – ét sted i kortet
  const tv = k => T[k] || 0;
  const net = hr => tv(tarif(hr));
  const buy = (spot, hr) => spot + (net(hr) + tv('afgift')) * 1.25 + tv('tillaeg');
  const sell = spot => spot / 1.25 - tv('salg_net') * 1.25 - tv('salg_gebyr');


  // ---------- SVG-grafer ----------
  const niceMax = v => { if (v <= 0) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))); const n = v / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p; };

  function bars({labels, series, height = 240, stacked = false, unit = '', line = null, min = null, every = 1, fmt = v => nf(v, v < 10 ? 1 : 0), highlight = -1, W = 760}) {
    W = Math.round(W); const H = height;
    every = Math.max(every, Math.ceil(labels.length * 46 / W));
    const L = 46, R = 10, T = 14, B = 30;
    const n = labels.length || 1;
    const tot = i => stacked ? series.reduce((a, s) => a + Math.max(0, s.values[i] || 0), 0) : Math.max(...series.map(s => s.values[i] || 0));
    const neg = Math.min(0, ...series.flatMap(s => s.values.map(v => v || 0)));
    let mx = Math.max(...labels.map((_, i) => tot(i)), line ? Math.max(...line.values.filter(v => v != null)) : 0, 0.001);
    mx = niceMax(mx); const mn = min !== null ? min : (neg < 0 ? -niceMax(-neg) : 0);
    const y = v => T + (H - T - B) * (1 - (v - mn) / (mx - mn));
    const bw = (W - L - R) / n, gap = Math.min(10, bw * 0.25);
    let g = '';
    for (let k = 0; k <= 4; k++) { const v = mn + (mx - mn) * k / 4; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${L - 6}" y="${y(v) + 4}" class="ax" text-anchor="end">${nf(v, Math.abs(mx - mn) < 5 ? 1 : 0)}</text>`; }
    labels.forEach((lb, i) => {
      const x0 = L + i * bw + gap / 2, w = bw - gap;
      if (i === highlight) g += `<rect x="${L + i * bw}" y="${T}" width="${bw}" height="${H - T - B}" class="hl"/>`;
      if (stacked) {
        let acc = 0;
        series.forEach(s => { const v = Math.max(0, s.values[i] || 0); if (!v) return; const y1 = y(acc + v), y0 = y(acc); acc += v;
          g += `<rect x="${x0}" y="${y1}" width="${w}" height="${Math.max(0, y0 - y1)}" rx="2" fill="${s.color}"><title>${esc(lb)} · ${esc(s.name)}: ${fmt(v)} ${unit}</title></rect>`; });
      } else {
        const sw = w / series.length;
        series.forEach((s, j) => { const v = s.values[i]; if (v == null) return; const c = typeof s.color === 'function' ? s.color(v, i) : s.color;
          const ya = y(Math.max(v, 0)), yb = y(Math.min(v, 0));
          g += `<rect x="${x0 + j * sw + 1}" y="${ya}" width="${Math.max(1, sw - 2)}" height="${Math.max(1, yb - ya)}" rx="3" fill="${c}"><title>${esc(lb)} · ${esc(s.name)}: ${fmt(v)} ${unit}</title></rect>`; });
      }
      if (i % every === 0) g += `<text x="${L + i * bw + bw / 2}" y="${H - 10}" class="ax" text-anchor="middle">${esc(lb)}</text>`;
    });
    if (line) {
      const pts = line.values.map((v, i) => v == null ? null : `${L + i * bw + bw / 2},${y(v)}`).filter(Boolean);
      g += `<polyline points="${pts.join(' ')}" fill="none" stroke="${line.color}" stroke-width="2.5" stroke-dasharray="${line.dash || ''}"/>`;
    }
    if (mn < 0) g += `<line x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}" stroke="var(--secondary-text-color)" stroke-width="1"/>`;
    return `<svg viewBox="0 0 ${W} ${H}" class="chart">${g}</svg>`;
  }

  function lines({series, height = 260, xmin, xmax, xticks = [], unit = '', hlines = [], vlines = [], area = true, fmt = v => nf(v), top = null, W = 760}) {
    W = Math.round(W); const H = height;
    const L = 56, R = 26, T = 14, B = 30;
    const all = series.flatMap(s => s.pts.map(p => p[1])).concat(hlines.map(h => h.v));
    const mx = top ?? niceMax(Math.max(...all, 0.001)), mn = Math.min(0, ...all);
    const x = t => L + (W - L - R) * (t - xmin) / ((xmax - xmin) || 1), y = v => T + (H - T - B) * (1 - (v - mn) / (mx - mn));
    let g = '';
    for (let k = 0; k <= 4; k++) { const v = mn + (mx - mn) * k / 4; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${L - 6}" y="${y(v) + 4}" class="ax" text-anchor="end">${fmt(v)}</text>`; }
    xticks.forEach(([t, lb]) => { g += `<line x1="${x(t)}" x2="${x(t)}" y1="${T}" y2="${H - B}" class="grid"/><text x="${x(t)}" y="${H - 10}" class="ax" text-anchor="middle">${esc(lb)}</text>`; });
    vlines.forEach(v => { g += `<line x1="${x(v.x)}" x2="${x(v.x)}" y1="${T}" y2="${H - B}" stroke="${v.color}" stroke-dasharray="3 4" stroke-width="1.5"/><text x="${x(v.x) + 5}" y="${T + 12}" class="ax" fill="${v.color}" style="fill:${v.color}">${esc(v.label)}</text>`; });
    hlines.forEach(h => { g += `<line x1="${L}" x2="${W - R}" y1="${y(h.v)}" y2="${y(h.v)}" stroke="${h.color}" stroke-dasharray="4 4" stroke-width="1.5"/>
      <rect x="${W / 2 - 70}" y="${y(h.v) - 20}" width="140" height="16" rx="4" fill="#334155"/><text x="${W / 2}" y="${y(h.v) - 8}" text-anchor="middle" class="tag">${esc(h.label)}</text>`; });
    series.forEach(s => {
      if (!s.pts.length) return;
      const d = s.pts.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join('');
      if (area && (!s.dash || s.fill)) g += `<path d="${d}L${x(s.pts[s.pts.length - 1][0])},${y(mn)}L${x(s.pts[0][0])},${y(mn)}Z" fill="${s.color}" opacity="${s.fill || 0.14}"/>`;
      g += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="${s.w || 2.5}" stroke-dasharray="${s.dash || ''}" stroke-linejoin="round"/>`;
      (s.dots || []).forEach(p => { g += `<circle cx="${x(p[0])}" cy="${y(p[1])}" r="4" fill="${s.color}"><title>${esc(p[2] || '')}: ${fmt(p[1])} ${unit}</title></circle>`; });
    });
    return `<svg viewBox="0 0 ${W} ${H}" class="chart">${g}</svg>`;
  }

  const donut = (segs, label, sub) => {
    const tot = segs.reduce((a, s) => a + s.v, 0) || 1; let a0 = -Math.PI / 2, g = '';
    segs.forEach(s => { if (s.v <= 0) return; const a1 = a0 + 2 * Math.PI * s.v / tot - 0.0001, big = a1 - a0 > Math.PI ? 1 : 0;
      g += `<path d="M${60 + 50 * Math.cos(a0)},${60 + 50 * Math.sin(a0)} A50,50 0 ${big} 1 ${60 + 50 * Math.cos(a1)},${60 + 50 * Math.sin(a1)}" stroke="${s.c}" stroke-width="16" fill="none"><title>${esc(s.n)}: ${nf(100 * s.v / tot)} %</title></path>`; a0 = a1; });
    return `<svg viewBox="0 0 120 120" class="donut">${g}<text x="60" y="58" text-anchor="middle" class="dv">${esc(label)}</text><text x="60" y="76" text-anchor="middle" class="ds">${esc(sub || '')}</text></svg>`;
  };
  const ring = (pct, color, label, sub) => {
    const p = Math.max(0, Math.min(1, pct)), a = -Math.PI / 2 + 2 * Math.PI * p - 0.0001, big = p > 0.5 ? 1 : 0;
    return `<svg viewBox="0 0 120 120" class="donut"><circle cx="60" cy="60" r="50" stroke="var(--divider-color)" stroke-width="12" fill="none"/>
      ${p > 0 ? `<path d="M60,10 A50,50 0 ${big} 1 ${60 + 50 * Math.cos(a)},${60 + 50 * Math.sin(a)}" stroke="${color}" stroke-width="12" fill="none" stroke-linecap="round"/>` : ''}
      <text x="60" y="58" text-anchor="middle" class="dv">${esc(label)}</text><text x="60" y="76" text-anchor="middle" class="ds">${esc(sub || '')}</text></svg>`;
  };

  // ---------- Kortet ----------
  const FOKUS = ['a', 'v', 'his', 'hisn'];  // (det, der kender en knap igen, når siden er tegnet om)
  const GAMMEL = {'date.emhass_sidst_fuld': 'input_datetime.emhass_sidst_fuld', 'date.solcelle_sparet_bogfoert_dato': 'input_datetime.solcelle_sparet_bogfoert_dato', 'datetime.emhass_plan_tid': 'input_datetime.emhass_plan_tid', 'datetime.wattlas_alle_vaek_siden': 'input_datetime.wattlas_alle_vaek_siden', 'datetime.wattlas_solsalg_stop_til': 'input_datetime.wattlas_solsalg_stop_til', 'datetime.wattlas_tilsidesaet_til': 'input_datetime.wattlas_tilsidesaet_til', 'number.emhass_plan_batteri_w': 'input_number.emhass_plan_batteri_w', 'number.emhass_plan_net_w': 'input_number.emhass_plan_net_w', 'number.emhass_plan_soc': 'input_number.emhass_plan_soc', 'number.solcelle_sparet_bogfoert': 'input_number.solcelle_sparet_bogfoert', 'number.wattlas_forbruger1_koert': 'input_number.wattlas_forbruger1_koert', 'number.wattlas_forbruger1_reserve': 'input_number.wattlas_forbruger1_reserve', 'number.wattlas_forbruger2_koert': 'input_number.wattlas_forbruger2_koert', 'number.wattlas_forbruger2_reserve': 'input_number.wattlas_forbruger2_reserve', 'number.wattlas_forbruger3_koert': 'input_number.wattlas_forbruger3_koert', 'number.wattlas_forbruger3_reserve': 'input_number.wattlas_forbruger3_reserve', 'number.wattlas_lader_ladet': 'input_number.wattlas_lader_ladet', 'number.wattlas_lader_reserve': 'input_number.wattlas_lader_reserve', 'number.wattlas_tilsidesaet_soc': 'input_number.wattlas_tilsidesaet_soc', 'select.wattlas_tilsidesaettelse': 'input_select.wattlas_tilsidesaettelse', 'switch.emhass_har_overtaget': 'input_boolean.emhass_har_overtaget', 'switch.emhass_opstart_klar': 'input_boolean.emhass_opstart_klar', 'switch.emhass_opstartsfejl': 'input_boolean.emhass_opstartsfejl', 'switch.emhass_plan_gyldig': 'input_boolean.emhass_plan_gyldig', 'text.emhass_ui_seneste_besked': 'input_text.emhass_ui_seneste_besked', 'text.wattlas_hvadhvis_status': 'input_text.wattlas_hvadhvis_status', 'text.wattlas_systemtest': 'input_text.wattlas_systemtest', 'text.wattlas_tarif_hentet': 'input_text.wattlas_tarif_hentet'};  // hjaelpere.DRIFT: nyt → gammelt navn
class EnergiAppCard extends HTMLElement {
    constructor() {
      super(); this.attachShadow({mode: 'open'});
      this._tab = (location.hash || '').replace('#', '') || 'live';
      this._hist = 'maaneder'; this._ugeOffset = 0; this._maaned = null; this._prisMode = 'koeb'; this._valgtMaaned = null;
      this._dage = null; this._idag = null; this._sol = null; this._last = 0; this._loading = false; this._dur = '120'; this._tsoc = 80; this._ssoc = 30; this._log = null; this._hh = null;
      this.shadowRoot.addEventListener('click', e => this._klik(e));
      this.shadowRoot.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.closest('g[data-a]')) { e.preventDefault(); this._klik(e); } });
      this.shadowRoot.addEventListener('toggle', e => { const k = e.target.dataset?.ovd; if (k) this['_ovd' + k] = e.target.open; }, true);  // (Hvad overvåges: det åbnede bliver åbent)
      this.shadowRoot.addEventListener('change', e => { const el = e.target;
        if (el.dataset.r) { const [i, k] = el.dataset.r.split('|'); this._rDirty = true; const r = this._reglerUdkast()[Number(i)];  // (audit 7/12: kladden låses før opslaget – rækken er den viste)
          r[k] = k === 'soc' ? Math.max(20, Math.min(100, Math.round(Number(el.value)) || 80)) : k === 'start' || k === 'slut' ? this.fraHusTid(el.value) : el.value; this._last = 0; this._render(); return; }  // (målet som styringen: 20–100, tomt = 80)
        if (el.dataset.his) { this._hisF[el.dataset.his] = el.value; this._handling(); this._render(); return; }
        if (el.dataset.hisn) { this._hisRet(...el.dataset.hisn.split('|'), el.value.trim()); return; }
        if (!el.dataset.set) return;
        const [dom, id, f] = el.dataset.set.split('|');  // f: tallet gemmes i en anden enhed (bilens kW → W pr. A)
        if (dom === 'text') this._hass.callService(id.split('.')[0], 'set_value', {entity_id: id, value: id === 'text.wattlas_varmtvand_boost' ? el.value : el.value.trim()});  // et valg gemmes ordret
        if (dom === 'sel') { this._hass.callService('select', 'select_option', {entity_id: id, option: el.value}); this._handling(); }
        if (dom === 'num' && el.value.trim() !== '' && !isNaN(Number(el.value.replace(',', '.')))) this._hass.callService('number', 'set_value', {entity_id: id, value: f ? Math.round(Number(el.value.replace(',', '.')) * Number(f)) : Number(el.value.replace(',', '.'))});
        if (dom === 'time') this._hass.callService(...(id.startsWith('time.') ? ['time', 'set_value'] : ['input_datetime', 'set_datetime']), {entity_id: id, time: el.value + ':00'});
        if (dom === 'dt' && el.value) this._hass.callService(...(id.startsWith('datetime.') ? ['datetime', 'set_value'] : ['input_datetime', 'set_datetime']), {entity_id: id, datetime: el.value.replace('T', ' ').slice(0, 16) + ':00'}); });
    }
    setConfig(c) { this._cfg = c || {}; FOER_NOV = Number(this._cfg.startsaldo) || 0; FOER_DATO = this._cfg.startsaldo_dato || null; }
    getCardSize() { return 12; }
    getGridOptions() { return {columns: 'full', rows: 'auto'}; }
    set hass(h) {
      this._hass = h;
      const sd = h.states['date.solcelle_start_dato']?.state; if (/^\d{4}-\d\d-\d\d$/.test(sd || '')) START = sd;
      const tn = k => parseFloat(h.states['number.wattlas_' + k]?.state) || 0;
      T = {lav: tn('nettarif_lav'), hoej: tn('nettarif_hoej'), spids: tn('nettarif_spids'), afgift: tn('elafgift'), tillaeg: tn('tillaeg'), salg_net: tn('salg_nettarif'), salg_gebyr: tn('salg_gebyr')};
      if (this._planEl && this._tab === 'plan') this._planEl.hass = h;
      if (this._grafEl && this._tab === 'tjek') this._grafEl.hass = h;
      if (['INPUT', 'SELECT'].includes(this.shadowRoot.activeElement?.tagName)) return;
      if (!this._dage && !this._loading) this._hent();
      else if (!this._loading && !this._idagHenter && Date.now() - (this._idagT || 0) > 5 * 60000) this._hentIdag();
      const now = Date.now();
      // højst hvert 5. s – men lige efter en handling hver gang: den første opdatering efter et klik er tit en anden entitets (under confirm()
      // står de i kø), så kontaktens egen ændring kom inden for de 5 s og blev sprunget over (1.1.2: knappen så ud som før)
      if (now - this._last > 5000 || now < this._frisk) { this._last = now; this._render(); }
    }
    // efter en handling (kontakt, +/−, valg): vis hver opdatering i 5 s, og slip et felt, der har fokus (ellers springes alle opdateringer over)
    _handling() { this._frisk = Date.now() + 5000; this._last = 0; const f = this.shadowRoot.activeElement; if (f && ['INPUT', 'SELECT'].includes(f.tagName)) f.blur(); }
    // grafernes bredde i px, så teksten bliver læselig (svg skaleres ellers ned)
    w(kind) { const cw = this.shadowRoot.querySelector('.app')?.clientWidth || Math.min(this.clientWidth || 1200, 1560); // samme brudpunkter som @container app i CSS
      const v = kind === 'half' ? (cw < 800 ? cw - 64 : (cw - 40) / 2 - 40) : kind === 'main' ? (cw < 1100 ? cw - 64 : (cw - 40) * 2 / 3 - 40) : kind === 'side' ? (cw < 1100 ? cw - 64 : (cw - 40) / 3 - 40) : cw - 64;
      return Math.max(300, v); }
    st(id) {  // (driftsflagene: den gamle hjælper, mens en ældre versions pakker kører – til HA er genstartet efter opdateringen)
      const g = GAMMEL[id] && this._hass?.states[GAMMEL[id]];
      return g && !g.attributes?.restored ? g : this._hass?.states[id];
    }
    prog(k) { const e = this.st('text.wattlas_solprognose_entitet')?.state || ''; return k === 'power_now' ? e : /_power_now$/.test(e) ? e.replace(/_power_now$/, '_' + k) : ''; }
    n(id) { const s = this.st(id); const v = s ? parseFloat(s.state) : NaN; return isNaN(v) ? null : v; }
    a(id, k) { return this.st(id)?.attributes?.[k]; }

    async _historik(start) {  // dagene fra langtidsstatistikken (wattlas.historik)
      const r = await this._hass.callWS({type: 'call_service', domain: 'wattlas', service: 'historik', service_data: {start}, return_response: true});
      return (r && r.response && r.response.dage) || [];
    }
    async _hentIdag() {
      this._idagHenter = true;
      try { const m0 = new Date(); m0.setHours(0, 0, 0, 0);
        this._idag = await this._hass.callWS({type: 'recorder/statistics_during_period', start_time: m0.toISOString(),
          statistic_ids: ['sensor.emhass_solproduktion_samlet', 'sensor.emhass_m_load_w_totalpower', 'sensor.wattlas_i_dag_koebt'], period: '5minute', types: ['mean', 'change']});
      } catch (e) { /* prøver igen om 5 min */ }
      this._idagT = Date.now(); this._idagHenter = false; this._last = 0; this._render();
    }
    // historikken i 3D (Anlægstjek): egen fil, der først hentes her. Elementet genbruges, når siden tegnes om, så valg og kamera bliver stående
    _graf() {
      const host = this.shadowRoot.querySelector('.graf-host'); if (!host) return;
      if (this._grafEl) { if (this._grafEl.parentNode !== host) host.replaceChildren(this._grafEl); this._grafEl.hass = this._hass; return; }
      if (this._grafHenter) { if (this._grafHenter !== true) host.textContent = this._grafHenter; return; } this._grafHenter = true;
      import('./wattlas-3d.js' + new URL(import.meta.url).search).then(m => { this._grafEl = m.lav(); this._graf(); })
        .catch(e => { console.warn('Wattlas: grafen kunne ikke hentes', e); this._grafHenter = 'Grafen kunne ikke hentes. Genindlæs siden for at prøve igen.'; this._graf(); });
    }
    async _hent() {
      this._loading = true;
      try {
        const ig = ymd(addD(new Date(), -1)), fuld = !this._histR || this._histS !== START || ig < START || !(this._histD >= ig);
        const ny = await this._historik(fuld ? START : ig);
        this._histR = [...(fuld ? [] : this._histR.filter(r => r.d < ig)), ...ny]; this._histS = START; this._histD = ymd(new Date()); this._dage = this._histR;
        const nu = new Date(), m0 = new Date(nu); m0.setHours(0, 0, 0, 0);
        const st = await this._hass.callWS({type: 'recorder/statistics_during_period', start_time: m0.toISOString(),
          statistic_ids: ['sensor.emhass_solproduktion_samlet', 'sensor.emhass_m_load_w_totalpower', 'sensor.wattlas_i_dag_koebt'], period: '5minute', types: ['mean', 'change']});
        this._idag = st; this._idagT = Date.now(); this._fejl = null;
      } catch (e) { this._fejl = String(e?.message || e); this._dage = this._dage || []; }
      this._loading = false; this._last = 0; this._render();
      setTimeout(() => { this._dage = null; }, 10 * 60 * 1000); // genindlæs historik hvert 10. min.
    }

    // sparet kr. pr. dag (dagslog > startdata) + i dag live
    sparetDage() {
      const m = {...SEED};
      (this.a('sensor.energi_dagslog', 'dage') || []).forEach(r => { if (r && r.d && typeof r.sparet === 'number') m[r.d] = r.sparet; });
      const i = this.n('sensor.solcelle_sparet_i_dag'); if (i !== null) m[ymd(new Date())] = i;
      return m;
    }
    // mål pr. dag: planens forventede besparelse (i dag: sensor.wattlas_sparemaal_i_dag, før: gemt i dagsloggen); ellers det faste mål
    maal(d = new Date()) { const k = ymd(d), p = k === ymd(new Date()) ? this.n('sensor.wattlas_sparemaal_i_dag') : this.maalLog()[k];
      return p >= 1 ? p : maalDag(this.n('number.solcelle_investering') || 0, d); }
    maalLog() { const L = this.a('sensor.energi_dagslog', 'dage') || []; if (this._mlA !== L) { this._mlA = L; this._ml = {};
      L.forEach(r => { if (r && r.d && typeof r.maal === 'number') this._ml[r.d] = r.maal; }); } return this._ml; }
    maalSum(fra, n) { let s = 0; for (let k = 0; k < n; k++) s += this.maal(addD(fra, k)); return s; }

    _klik(e) {
      const t = e.target.closest('[data-a]'); if (!t) return;
      const a = t.dataset.a, v = t.dataset.v;
      if (a === 'boks') { this._boksAabn(v); return; }
      if (a === 'boksluk') { this._boksLuk(); return; }
      if (a === 'boksp') { this._boks.p = v; this._boksTegn(); this._boks.d.querySelector('.seg .on')?.focus(); return; }
      if (a === 'tab') { this._boksLuk(); this._tab = v; history.replaceState(null, '', '#' + v); }
      else if (a === 'hist') { this._hist = v; this._valgtMaaned = null; }
      else if (a === 'uge') this._ugeOffset += Number(v);
      else if (a === 'maaned') this._maaned = v;
      else if (a === 'pris') this._prisMode = v;
      else if (a === 'vmaaned') { this._valgtMaaned = v; this._hist = 'maaned'; }
      else if (a === 'info') { const ev = new Event('hass-more-info', {bubbles: true, composed: true}); ev.detail = {entityId: v}; this.dispatchEvent(ev); return; }
      else if (a === 'reload') { this._dage = null; this._hent(); return; }
      else if (a === 'tj') { this._hass.callService('wattlas', v, {}); return; }
      else if (a === 'spai') { if (this._aiV) return; this._aiV = true;  // svaret kan tage et par minutter; knappen er låst imens
        const slut = () => { this._aiV = false; this._aiT = 0; this._frisk = Date.now() + 5000; this._last = 0; this._render(); };
        Promise.resolve(this._hass.callService('wattlas', 'spoerg_ai', {})).then(slut, slut); }
      else if (a === 'aivis') { this._aiVis = !this._aiVis; this._aiT = 0; }
      else if (a === 'hisst') this._hisF.status = v;
      else if (a === 'hislaest') this._hisL = !this._hisL;
      else if (a === 'hismere') this._hisN = (this._hisN || 10) + 20;
      else if (a === 'hisret') { this._hisRet(...v.split('|')); return; }
      else if (a === 'his') { this._hisId = this._hisId === v ? null : v; const h = (this._his || []).find(x => x.id === v); if (this._hisId && h && !h.laest) { h.laest = true; this._hisRet('laest', v); } }  // (åbnet = læst)
      else if (a === 'dur') this._dur = v;
      else if (a === 'tsoc') this._tsoc = Number(v);
      else if (a === 'ssoc') this._ssoc = Number(v);
      else if (a === 'ts') { this._tilsidesaet(v); return; }
      else if (a === 'hhset') { const [k, d] = v.split('|'), lim = {reserve: [5, 80], slut_soc: [5, 100], max_net_kw: [0, Math.max(1, (this.n('number.wattlas_maks_netimport_w') || 50000) / 1000)], slid: [0, 1], batteri_kwh: [0, 100]}[k];
        this._hh[k] = Math.max(lim[0], Math.min(lim[1], Math.round((this._hh[k] + Number(d)) * 100) / 100)); this._hhKoert = false; }
      else if (a === 'hhfb') { this._hh.forbruger = !this._hh.forbruger; this._hhKoert = false; }
      else if (a === 'hhbs') { this._hh.batterisalg = !this._hh.batterisalg; this._hhKoert = false; }
      else if (a === 'rny' && this._reglerUdkast().length < 8) { this._reglerUdkast().push({navn: 'Ny regel', aktiv: false, type: 'gem', dage: 'hverdage', fra: '16:00', til: '21:00', soc: 80}); this._rDirty = true; }
      else if (a === 'rny1' && this._reglerUdkast().length < 8) { const t = Math.ceil(Date.now() / 900000) * 900;  // engangsregel (1.1.1): øverst – den første aktive gælder
        this._reglerUdkast().unshift({navn: 'Engangsregel', aktiv: false, type: 'lad', dage: 'engang', start: t, slut: t + 7200, soc: 80}); this._rDirty = true; }
      else if (a === 'rdel') { this._rDirty = true; this._reglerUdkast().splice(Number(v), 1); }
      else if (a === 'rtog') { this._rDirty = true; const r = this._reglerUdkast()[Number(v)]; r.aktiv = !r.aktiv; }
      else if (a === 'rgem') { const s = this.st('sensor.wattlas_regler');  // audit 7/12: hele listen erstattes – kun oven på den, kladden blev lavet af
        if (!s || s.state === 'unavailable' || JSON.stringify(s.attributes.regler || []) !== this._rGrund) {
          alert(!s || s.state === 'unavailable' ? 'Reglerne er ikke indlæst endnu – prøv igen om lidt.' : 'Reglerne er ændret et andet sted, siden du begyndte. Tryk Fortryd, og lav din ændring igen.'); return; }
        this._hass.callWS({type: 'fire_event', event_type: 'wattlas_regler_gem', event_data: {regler: this._reglerUdkast().filter(r => !(r.slut > 0 && r.slut * 1000 <= Date.now()))}})
        .then(() => { this._rDirty = false; this._last = 0; this._render(); }, e => alert('Reglerne blev ikke gemt: ' + (e?.message || e))); return; }
      else if (a === 'rfortryd') { this._rUdkast = null; this._rDirty = false; }
      else if (a === 'systest') { if (!confirm('Batteriet lader et par minutter fra elnettet og bruger sig derefter selv til huset (højst ca. 10 minutter). Start?')) return;
        this._hass.callService('wattlas', 'systemtest', {}); return; }
      else if (a === 'hhrun') { this._hass.callService('wattlas', 'hvadhvis', {...this._hh}); this._hhKoert = true; this._hhKoertMed = {...this._hh}; return; }
      else if (a === 'hhapply') { const B = this._hhKoertMed; if (!B || !this._hhKoert || !confirm('Brug disse indstillinger i den rigtige styring?')) return;
        // (1.1.5: "maks. fra elnettet" er planens importgrænse i W; 0 = ingen ekstra grænse i hvad-hvis – sættes ikke)
        [['reserve', 'wattlas_reserve', 1], ['slut_soc', 'wattlas_slut_soc', 1], ['max_net_kw', 'wattlas_maks_netimport_w', 1000], ['slid', 'wattlas_slid', 1]]
          .filter(([k, id, f]) => (k !== 'max_net_kw' || B[k] > 0) && B[k] * f !== this.n('number.' + id))  // (audit 7/12: mod HA's tal nu, ikke fanens første)
          .forEach(([k, id, f]) => this._hass.callService('number', 'set_value', {entity_id: 'number.' + id, value: B[k] * f})); return; }
      else if (a === 'lt') { this._hass.callService('select', 'select_option', {entity_id: 'select.wattlas_lader_tilstand', option: v}); this._handling(); return; }
      else if (a === 'ln') { const e = this.st('number.wattlas_lader_ladet')?.entity_id || 'number.wattlas_lader_ladet'; this._hass.callService(e.split('.')[0], 'set_value', {entity_id: e, value: 0}); this._handling(); return; }  // (den gamle hjælper, til HA er genstartet efter opdateringen)
      else if (a === 'num') { const [id, d, loft] = v.split('|'), s = this.st(id); if (!s) return;  // loft: fx laderens grænse fra opsætningen
        // (1.1.5: Maks. køb fra elnettet er planens importgrænse – et påkrævet tal: aldrig under 1000 W, som planen selv bruger; 0 stoppede Wattlas)
        const x = Math.max(id.endsWith('maks_netimport_w') ? 1000 : s.attributes.min, Math.min(s.attributes.max, loft ? Number(loft) : id.endsWith('maks_netimport_w') ? this.n('number.wattlas_import_graense_w') || Infinity : Infinity, Math.round((parseFloat(s.state) + Number(d)) * 100) / 100));
        this._hass.callService(id.split('.')[0], 'set_value', {entity_id: id, value: x}); this._handling(); return; }
      else if (a === 'tog') { const s = this.st(v); if (!s) return;
        if (v === 'switch.wattlas_skygge' && !confirm(s.state === 'on' ? 'Slå skygge fra? Wattlas begynder at styre inverteren.' : 'Slå skygge til? Wattlas giver inverteren tilbage (selvforbrug) og viser derefter kun, hvad den ville gøre.')) return;
        if (v === 'switch.wattlas_batterisalg' && s.state !== 'on' && !confirm(`Slå salg fra batteriet til? Det er eksperimentelt og kun prøvet på én Deye via Solarman – alle andre kanaler slet ikke på en rigtig inverter (meld tilbage). Wattlas sætter inverteren i ${this.bsNavn()}, når planen sælger, og tilbage bagefter. Dør Home Assistant midt i et salg, sælger Deye og SunMate videre, til du selv stopper dem – efter alt at dømme ned til programmets SOC, men det er ikke målt: i værste fald til inverterens egen bundgrænse (Battery → Low Batt; sæt den først). De andre stopper selv efter deres nedtælling (Huawei, Growatt, Sofar 10 min, Solis 5 min, SolaX ca. 20 s; SPH når tidsvinduet udløber).`)) return;
        if (v === 'switch.emhass_styring_aktiv' && !confirm(s.state === 'on' ? 'Stop Wattlas-styringen? Batteriet går i selvforbrug med din reserve.' : 'Start Wattlas-styringen? EMHASS overtager inverterens tidsprogrammer.')) return;
        this._hass.callService(v.split('.')[0], s.state === 'on' ? 'turn_off' : 'turn_on', {entity_id: v}); this._handling(); return; }  // (audit 7/12: ikke toggle – en anden enheds skift imens)
      this._last = 0; this._html = null; this._render();
      if (a === 'tab') window.scrollTo({top: 0}); // kun ved faneskift: tilbage til toppen (HA's topbjælke dækker ellers)
    }

    avanceret() { const s = this.st('switch.wattlas_avanceret'); return !s || s.state === 'on'; }
    // salg fra batteriet: kun når inverterens arbejdstilstand har salgsvalget (1.1.0 Deye via Solarman "Export First", 1.1.1 ESPHome "Selling first", SunMate tallet 0 mellem min og max – K10)
    bsValg() { return this.st('switch.wattlas_batterisalg')?.attributes?.salgsvalg || 'Export First'; }
    bsNavn() { const v = this.bsValg(); return /^\d+$/.test(v) ? `arbejdstilstand ${v} (Selling first)` : v; }  // (SunMate 1.1.1: tallet)
    bsKan() { const a = this.st('switch.wattlas_batterisalg')?.attributes?.arbejdstilstand, s = a && this.st(a)?.attributes, v = Number(this.bsValg());
      return !!s && (a.startsWith('number.') ? Number(s.min) <= v && v <= Number(s.max) : (s.options || []).includes(this.bsValg())); }
    // 1.1.2 "Sælg batteriet" (tilsidesættelse og regel) gælder kun med Må sælge fra batteriet til og en inverter, der kan
    bsOk() { return this.st('switch.wattlas_batterisalg')?.state === 'on' && this.bsKan(); }
    bsHvorfor() { return this.st('switch.wattlas_batterisalg')?.state !== 'on' ? '"Må sælge fra batteriet" er slået fra (Styring)' : 'inverteren kan ikke sælge fra batteriet'; }
    // engangsreglens tider er husets (hass.config.time_zone), som feriens – også når appen åbnes fra en anden tidszone. husTid: ms → 'ÅÅÅÅ-MM-DDTtt:mm'
    husTid(ms) { const dele = tz => Object.fromEntries(new Intl.DateTimeFormat('en-CA', {timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(new Date(ms)).map(x => [x.type, x.value]));
      let p; try { p = dele(this._hass?.config?.time_zone); } catch (e) { p = dele(undefined); }  // (en tidszone, browseren ikke kender: enhedens)
      return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`; }
    // … og tilbage: vægtiden læst som UTC minus husets forskydning på det tidspunkt (to gange: timen op til et sommertidsskift). Ugyldig = 0
    fraHusTid(s) { const m = /^\d{4}-\d\d-\d\dT\d\d:\d\d/.exec(s || ''), u = m ? Date.parse(m[0] + ':00Z') : NaN; if (isNaN(u)) return 0;  // (Date.parse alene gætter på en dato af næsten alt)
      let t = u; for (let i = 0; i < 2; i++) t = u - (Date.parse(this.husTid(t) + ':00Z') - t);
      return t / 1000; }
    bsBund() { const r = this.bsReserve(); return (this.n('number.wattlas_reserve') ?? 100) >= 20 ? `reserven (${r} %)` : `${r} % (Wattlas' laveste)`; }  // (målets bund som tekst: reserven er ikke 20 %, når den er lavere)
    // en manuel tilsidesættelse, der gælder, går forud for stormvarslet (en Sælg batteriet, der ikke kan gælde, gør ikke – reguler.beslut)
    ovGaelder() { const s = this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv'); return s?.state === 'on' && !(s.attributes?.tilstand === 'saelg' && !this.bsOk()); }
    // 1.1.11: "Jeg har ingen solceller" i opsætningen (const.INGEN_SOL) skjuler solen – medmindre inverteren alligevel måler sol
    harSol() { return this.st('text.wattlas_solprognose_entitet')?.state !== 'ingen' || this.n('sensor.emhass_solproduktion_samlet') > 100; }
    bsReserve() { const r = this.n('number.wattlas_reserve'); return Math.max(20, Math.min(100, Math.ceil((r ?? 100) / 5) * 5)); }  // (målet er mindst 20 % og aldrig under reserven)
    _render() {
      if (!this._hass) return;
      if (this._boks) { if (this._boks.d.matches(':modal')) return this._boksTegn(); this._boks = null; }  // (siden bagved tegnes ikke om, mens boksen er åben – ellers forsvandt den)
      // (grafen i fuld skærm: den følger selv med, men tegnes siden om, flyttes den, og så lukker browseren den)
      if (this._tab === 'tjek' && this._grafEl?.el?.ramme.classList.contains('fuld')) return this._graf();
      const ALLE = {live: ['mdi:flash', 'Live'], styring: ['mdi:tune-variant', 'Styring'], lader: ['mdi:ev-station', 'Elbil'], regler: ['mdi:calendar-clock', 'Regler'], plan: ['mdi:head-question-outline', 'Planens logik'],
        overvaagning: ['mdi:shield-check-outline', 'Overvågning'], tjek: ['mdi:clipboard-check-outline', 'Anlægstjek'], teknik: ['mdi:sine-wave', 'Teknik'], okonomi: ['mdi:piggy-bank', 'Økonomi'], historik: ['mdi:chart-areaspline', 'Historik'],
        elpris: ['mdi:currency-usd', 'Elpris'], sol: this.harSol() ? ['mdi:weather-sunny', 'Solprognose'] : ['mdi:scale-balance', 'Plan og målt']};
      const valgte = (this._cfg?.tabs || ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol']).filter(k => ALLE[k]);
      // elbilen vises kun, når en lader er valgt i opsætningen (styringen melder sig hvert minut)
      const lt = this.a('sensor.wattlas_lader', 'tid');
      if (lt && Date.now() - new Date(lt) < 6e5 && valgte.includes('styring') && !valgte.includes('lader')) valgte.splice(valgte.indexOf('styring') + 1, 0, 'lader');
      if (!this.avanceret() && !(this.a('sensor.wattlas_regler', 'regler') || []).some(r => r.aktiv) && valgte.includes('regler')) valgte.splice(valgte.indexOf('regler'), 1);
      if (!this.harSol() && !(this.avanceret() && this.st('sensor.wattlas_dagsplan')) && valgte.includes('sol')) valgte.splice(valgte.indexOf('sol'), 1);  // (uden sol er der kun Plan mod virkelighed)
      if (!valgte.includes(this._tab)) this._tab = valgte[0];
      const tabs = valgte.map(k => [k, ...ALLE[k]]);
      const andet = this._cfg?.link;
      let body = '';
      try {
        body = {live: () => this.live(), styring: () => this.styring(), lader: () => this.lader(), regler: () => this.regler(), plan: () => '<div class="plan-host"></div>',
          overvaagning: () => this.overvaagning(), tjek: () => this.tjek(), teknik: () => this.teknik(), okonomi: () => this.okonomi(), historik: () => this.historik(), elpris: () => this.elpris(),
          sol: () => this.solprognose()}[this._tab]?.() || this.live();
      } catch (e) { body = `<div class="card">Fejl i visningen: ${esc(e.message)}</div>`; console.error(e); }
      const offline = this.st('binary_sensor.wattlas_forbindelse')?.state !== 'on';
      const html = `<style>${CSS}</style><div class="app">
        <header><div class="brand"><img src="${LOGO}" alt=""><div><b>WATTLAS</b><span>${esc(this._cfg?.undertitel || 'Energi-intelligens')}</span></div>${andet ? `<a class="lnk swap" href="${esc(andet.url)}">${esc(andet.navn)} ›</a>` : ''}</div>
        <nav>${tabs.map(([k, i, n]) => `<button data-a="tab" data-v="${k}" class="${this._tab === k ? 'on' : ''}"><ha-icon icon="${i}"></ha-icon><span>${n}</span></button>`).join('')}</nav></header>
        ${offline ? `<div class="alert"><ha-icon icon="mdi:alert-circle"></ha-icon> Inverteren svarer ikke – tallene står stille.</div>` : ''}
        ${this.st('binary_sensor.wattlas_konfigureret')?.state !== 'on' ? `<div class="alert warn"><ha-icon icon="mdi:shield-lock"></ha-icon> Wattlas er ikke færdigindstillet – styringen er spærret. Mangler: ${esc((this.a('binary_sensor.wattlas_konfigureret', 'mangler') || ['binary_sensor.wattlas_konfigureret']).join(', '))}</div>` : ''}
        ${this._fejl ? `<div class="alert warn">Historik kunne ikke hentes: ${esc(this._fejl)} <button data-a="reload">Prøv igen</button></div>` : ''}
        <div class="page">${body}</div></div>`;
      if (html === this._html) return; // intet nyt at vise – lad siden være i fred
      this._html = html;
      const rul = this._rulleflade(), top = rul.scrollTop;
      this.style.minHeight = this.offsetHeight + 'px'; // højden må ikke falde sammen, mens indholdet skiftes
      const f = this.shadowRoot.activeElement, fi = f && f === this._grafEl && f.shadowRoot.activeElement, n = f?.dataset && FOKUS.map(k => f.dataset[k]);
      this.shadowRoot.innerHTML = html;
      if (rul.scrollTop !== top) rul.scrollTop = top;
      requestAnimationFrame(() => { this.style.minHeight = ''; if (rul.scrollTop !== top && top <= rul.scrollHeight - rul.clientHeight) rul.scrollTop = top; });
      if (this._tab === 'tjek') this._graf();
      // den, der bruger tastaturet, skal ikke begynde forfra på siden, hver gang den tegnes om
      if (f) (fi || [...this.shadowRoot.querySelectorAll('[data-a],[data-his],[data-hisn]')].find(x => FOKUS.every((k, i) => x.dataset[k] === n?.[i])))?.focus({preventScroll: true});
      const host = this.shadowRoot.querySelector('.plan-host');
      if (host && !customElements.get('emhass-plan-card' + ENDELSE)) { host.textContent = 'Henter planens logik …'; customElements.whenDefined('emhass-plan-card' + ENDELSE).then(() => { this._html = null; this._last = 0; this._render(); }); }
      else if (host) { if (!this._planEl) this._planEl = document.createElement('emhass-plan-card' + ENDELSE); try { this._planEl.setConfig({}); } catch (e) {}
        this._planEl.hass = this._hass; host.appendChild(this._planEl); }
    }

    // det element, siden ruller i (HA's visning eller selve dokumentet)
    _rulleflade() {
      for (let el = this.parentNode; el; el = el.parentNode || el.host) {
        if (el.nodeType === 1 && el.scrollHeight > el.clientHeight + 1 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) return el;
      }
      return document.scrollingElement || document.documentElement;
    }

    // ---------- komponenter ----------
    // hele dagens prognose fra kurven; produceret + rest ender altid på 100 % og bruges kun uden kurve
    dagPrognose(pvD) {
      const d = ymd(new Date()), fc = this.a(this.prog('power_now'), 'forecast') || [];
      const kwh = fc.filter(r => ymd(new Date(r.datetime)) === d).reduce((a, r) => a + (r.watts || 0) / 4000, 0);
      return kwh || pvD + (this.n(this.prog('energy_today_remaining')) || 0);
    }
    kpi(t, v, icon, color, {sub = '', bar = null, tab = null, info = null} = {}) {
      const act = tab ? `data-a="tab" data-v="${tab}"` : info ? `data-a="info" data-v="${info}"` : '';
      return `<div class="kpi ${act ? 'click' : ''}" ${act}><div class="kt"><div><div class="kv">${v}</div><div class="kl">${t}</div></div>
        <div class="ki" style="background:${color}22;color:${color}"><ha-icon icon="${icon}"></ha-icon></div></div>
        ${sub ? `<div class="ks">${sub}</div>` : ''}
        ${bar !== null ? `<div class="kb"><i style="width:${Math.max(2, Math.min(100, bar * 100))}%;background:${color}"></i></div>` : ''}</div>`;
    }
    card(title, inner, {icon = '', right = '', cls = ''} = {}) {
      return `<section class="card ${cls}"><div class="ch"><h3>${icon ? `<ha-icon icon="${icon}"></ha-icon>` : ''}${title}</h3><div class="cr">${right}</div></div>${inner}</section>`;
    }
    legend(items) { return `<div class="legend">${items.map(([n, c]) => `<span><i style="background:${c}"></i>${n}</span>`).join('')}</div>`; }
    seg(name, opts, cur) { return `<div class="seg">${opts.map(([v, l]) => `<button data-a="${name}" data-v="${v}" class="${cur === v ? 'on' : ''}">${l}</button>`).join('')}</div>`; }

    // ---------- LIVE ----------
    // anlæggene i energiflowet: [navn, W nu]
    anlaeg() { return (this._cfg?.pv_anlaeg || []).slice(0, 2).map(p => [p.navn, this.n(p.entitet)]); }
    // tallene lige nu og i dag: siden Live og boksen, der åbner fra en cirkel, viser de samme
    _tal() {
      const pv = Math.max(0, this.n('sensor.emhass_solproduktion_samlet') || 0), load = Math.max(0, this.n('sensor.emhass_m_load_w_totalpower') || 0);
      const grid = this.n('sensor.emhass_m_grid_out_total_power') || 0, bat = this.n('sensor.emhass_m_battery_output_w_power') || 0;
      const soc = this.n('sensor.emhass_m_battery_soc') || 0;
      const pvD = (this.n('sensor.wattlas_i_dag_produktion') || 0);
      const progn = this.dagPrognose(pvD);
      const ind = this.n('sensor.wattlas_i_dag_koebt') || 0, ud = this.n('sensor.wattlas_i_dag_solgt') || 0;
      const lastD = this.n('sensor.wattlas_i_dag_forbrug') || 0;
      const ch = this.n('sensor.wattlas_i_dag_ladet') || 0, dis = this.n('sensor.wattlas_i_dag_afladet') || 0;
      // hvem forsyner hvem lige nu
      const lad = Math.max(0, -bat), afl = Math.max(0, bat), udW = Math.max(0, -grid), indW = Math.max(0, grid);
      // køb højst det, nettet måler (resten er inverterens eget forbrug og tab); salget = nettets måling: batteriets del først, solen resten
      const solHus = Math.min(pv, load), solRest = pv - solHus, solBat = Math.min(solRest, lad);
      const husRest = load - solHus, batHus = Math.min(afl, husRest), batNet = Math.min(afl - batHus, udW), solNet = solRest - solBat > 30 ? udW - batNet : 0, netHus = Math.min(indW, Math.max(0, husRest - batHus)), netBat = Math.min(indW - netHus, Math.max(0, lad - solBat));
      // elbilen: kun når den er koblet på (eller trækker strøm). Den er en del af husets måling, så huset vises uden den
      const lad_ = this.st('sensor.wattlas_lader'), lx = lad_?.attributes || {}, frisk = lx.tid && Date.now() - new Date(lx.tid) < 6e5;
      const evW = Math.max(0, this.n('sensor.wattlas_elbil_effekt') || 0), ev = evW > 50 || (frisk && lx.tilsluttet === true), bilSoc = ev && frisk && lx.bil_soc != null ? parseFloat(lx.bil_soc) : NaN;
      const batTxt = bat > 30 ? 'aflader' : bat < -30 ? 'lader' : 'hviler';
      // detaljer som på Wattlas Styring: priser, faser, strenge, batteriets tilstand
      const koeb = this.n('sensor.emhass_ui_koebspris'), salg = this.n('sensor.emhass_ui_salgspris');
      const husK = this.n('sensor.hus_strompris_kontant'), husS = this.n('sensor.hus_strompris_nu');
      const ph = [1, 2, 3].map(i => this.n('sensor.emhass_m_external_ct_w_l' + i));
      const bV = !['Huawei', 'Growatt', 'SolaX', 'Sofar', 'Solis'].includes(this.st('sensor.emhass_maalekilde')?.state) ? this.n('sensor.emhass_m_battery_voltage') : null,  // (Huawei: kanalens beregningsspænding, ikke batteriets)
        bT = this.n('sensor.emhass_m_battery_temperature'), rT = this.n(this.st('text.wattlas_batteri_temperatur_entitet')?.state || ''), bK = this.n('sensor.emhass_ui_energi_til_raadighed');
      const invT = this.n('sensor.emhass_m_inverter_temperature'), batPris = this.n('sensor.batteri_brugspris');
      let eta = '';
      if (bat < -100 && soc < 100) { const m = ((100 - soc) / 100 * (this.n('number.wattlas_batteri_kwh') || 0)) / (lad / 1000 * 0.95) * 60, d = new Date(Date.now() + m * 6e4);
        eta = `fuld kl. ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')} (${m >= 60 ? Math.floor(m / 60) + ' t ' : ''}${Math.round(m % 60)} min)`; }
      else if (bat > 100 && bK) { const m = bK / (afl / 1000 / 0.95) * 60, d = new Date(Date.now() + m * 6e4);
        eta = `reserve nås kl. ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; }
      const fraNet = Math.min(lastD, Math.max(0, ind - ch)), fraBat = Math.max(0, Math.min(this.harSol() ? dis : Infinity, lastD - fraNet)), fraSol = Math.max(0, lastD - fraNet - fraBat);
      return {pv, load, grid, bat, soc, pvD, progn, ind, ud, lastD, ch, dis, afl, udW, indW, solHus, solBat, solNet, batHus, batNet, netHus, netBat, frisk, evW, ev, bilSoc, batTxt, koeb, salg, husK, husS, ph, bV, bT, rT, bK, invT, batPris, eta, fraNet, fraBat, fraSol};
    }
    live() {
      const {pv, load, grid, bat, soc, pvD, progn, ind, ud, lastD, ch, dis, afl, udW, indW, solHus, solBat, solNet, batHus, batNet, netHus, netBat, frisk, evW, ev, bilSoc, batTxt, koeb, salg, husK, husS, ph, bV, bT, rT, bK, invT, batPris, eta, fraNet, fraBat, fraSol} = this._tal();
      const sparet = this.n('sensor.solcelle_sparet_i_dag'), maal = this.maal();
      const sol = this.harSol(), F = [
        ...(sol ? [['M330,118 C420,120 480,150 514,236', solHus, C.sol, 'Sol → hus', 497, 201],
          ['M330,118 L330,352', solBat, C.sol, 'Sol → batteri', 352, 318],
          ['M330,118 C240,120 180,150 146,236', solNet, C.sol, 'Sol → elnet', 163, 201]] : []),
        ['M146,250 L494,250', netHus, C.net, 'Elnet → hus', 400, 240],
        ['M150,290 Q190,372 288,398', netBat, C.net, 'Elnet → batteri', 190, 370],
        ['M372,398 Q470,372 512,296', batHus, C.bat, 'Batteri → hus', 488, 331],
        ['M288,398 Q190,372 150,290', batNet, C.bat, 'Batteri → elnet', 190, 370]];  // (salg fra batteriet – audit 5/12 C8)
      if (ev) F.push(['M560,332 L560,372', evW, C.ev, 'Hus → elbil', 610, 350]);
      let flows = '', labels = '';
      F.forEach(([d, w, c, n, lx, ly], k) => {
        flows += `<path d="${d}" class="fb"/>`;
        if (w < 30) return;
        const sw = Math.min(9, 2.5 + w / 1400), dur = Math.max(0.9, 3.2 - w / 4000).toFixed(2);
        flows += `<path d="${d}" class="fa" stroke="${c}" stroke-width="${sw}" style="filter:drop-shadow(0 0 6px ${c})"/>`;
        for (let q = 0; q < 3; q++) flows += `<circle r="${Math.min(5.5, 2.5 + sw / 3)}" fill="#fff" opacity=".9"><animateMotion dur="${dur}s" begin="-${(q * dur / 3).toFixed(2)}s" repeatCount="indefinite" path="${d}"/></circle>`;
        labels += `<g class="fl"><rect x="${lx - 40}" y="${ly - 12}" width="80" height="22" rx="11" fill="#0a1426" stroke="${c}" stroke-opacity=".6"/><text x="${lx}" y="${ly + 4}" text-anchor="middle" fill="${c}">${kw(w)}</text></g>`;
      });
      const knap = (k, navn) => `<g class="kn" data-a="boks" data-v="${k}" role="button" tabindex="0" aria-label="${navn} – vis mere">`;
      const node = (k, x, y, c, icon, val, lab, sub, extra = '') => `${knap(k, lab)}
        <circle cx="${x}" cy="${y}" r="58" fill="none" stroke="${c}" stroke-opacity=".18" stroke-width="1" stroke-dasharray="3 6" class="spin"/>
        <circle cx="${x}" cy="${y}" r="48" fill="url(#nodebg)" stroke="${c}" stroke-width="2.5" style="filter:drop-shadow(0 0 10px ${c}88)"/>${extra}
        <foreignObject x="${x - 15}" y="${y - 34}" width="30" height="30"><ha-icon icon="${icon}" style="color:${c};--mdc-icon-size:28px"></ha-icon></foreignObject>
        <text x="${x}" y="${y + 14}" text-anchor="middle" class="nv" fill="#fff">${val}</text>
        <text x="${x}" y="${y + 30}" text-anchor="middle" class="nk" fill="${c}">${lab}</text>
        <text x="${x}" y="${y + 74}" text-anchor="middle" class="ns">${sub}</text></g>`;
      const a = -Math.PI / 2 + 2 * Math.PI * Math.min(1, soc / 100) - 0.001;
      const socArc = `<path d="M330,350 A50,50 0 ${soc > 50 ? 1 : 0} 1 ${330 + 50 * Math.cos(a)},${400 + 50 * Math.sin(a)}" fill="none" stroke="${C.bat}" stroke-width="5" stroke-linecap="round"/>`;
      const tx = (x, y, s, c, cls = 'ex', anc = 'middle') => `<text x="${x}" y="${y}" text-anchor="${anc}" class="${cls}" fill="${c}">${s}</text>`;
      const bx = ev ? 262 : 404, ba = ev ? 'end' : 'start';  // bilen står, hvor batteriets tal ellers er
      const extras =
        // kroner i timen ved den effekt, nettet måler nu (salg +, køb −); priserne pr. kWh nedenunder
        tx(12, 150, udW > 30 && salg !== null ? krt(udW / 1000 * salg) : indW > 30 && koeb !== null ? krt(-indW / 1000 * koeb) : koeb !== null ? `${nf(koeb, 2)} kr/kWh` : '', C.net, 'exb', 'start') +
        tx(12, 164, [koeb !== null ? `køb ${nf(koeb, 2)}` : '', salg !== null ? `salg ${nf(salg, 2)} kr/kWh` : ''].filter(Boolean).join(' · '), C.net, 'ex', 'start') +
        tx(100, 342, ph.every(v => v !== null) ? ph.map((v, i) => `L${i + 1} ${nf(v / 1000, 1)}`).join(' · ') + ' kW' : '', 'var(--secondary-text-color)') +
        // husets forbrug i kroner i timen = det, strømmen faktisk koster (sol = 0 kr; ikke den salgspris, den kunne have givet)
        tx(648, 150, husK != null ? `${nf(load / 1000 * husK, 2)} kr/t` : '', C.hus, 'exb', 'end') +
        tx(648, 164, husK !== null ? `${nf(husK, 2)} kr/kWh${husS !== null ? ` · med slid ${nf(husS, 2)}` : ''}` : '', C.hus, 'ex', 'end') +
        this.anlaeg().map(([n, v], k) => tx(398, 52 + 16 * k, v !== null ? `${esc(n)}: ${kw(Math.max(0, v))}` : '', C.sol, 'ex', 'start')).join('') +
        tx(bx, 410, bK !== null ? `${nf(bK, 1)} kWh over reserven` : '', C.bat, 'exb', ba) +
        tx(bx, 426, [bV !== null ? nf(bV, 1) + ' V' : '', bT !== null ? nf(bT, 1) + ' °C' : '', rT !== null ? 'rum ' + nf(rT, 1) + ' °C' : '', batPris !== null ? nf(batPris, 2) + ' kr/kWh' : ''].filter(Boolean).join(' · '), 'var(--secondary-text-color)', 'ex', ba) +
        tx(bx, 442, eta, C.bat, 'ex', ba) +
        tx(330, 290, invT !== null ? `inverter ${nf(invT, 0)} °C` : '', 'var(--secondary-text-color)');
      const svg = `<svg viewBox="0 ${sol ? 0 : 130} 660 ${(ev ? 510 : 490) - (sol ? 0 : 130)}" class="flow"><defs><radialGradient id="nodebg"><stop offset="0" stop-color="#16294a"/><stop offset="1" stop-color="#0a1426"/></radialGradient></defs>
        ${flows}
        ${knap('inv', 'Inverter')}<circle cx="330" cy="250" r="26" fill="#0a1426" stroke="${C.cyan}" stroke-width="1.5" style="filter:drop-shadow(0 0 8px ${C.cyan})"/>
        <image href="${LOGO}" x="308" y="228" width="44" height="44"/></g>
        ${sol ? node('sol', 330, 70, C.sol, 'mdi:white-balance-sunny', kw(pv), 'SOL', `${nf(pvD, 1)} kWh i dag · prognose ${nf(progn, 0)} kWh`) : ''}
        ${node('net', 100, 250, C.net, 'mdi:transmission-tower', kw(Math.abs(grid)), grid < -30 ? 'SÆLGER' : 'KØBER', `${nf(ind, 1)} kWh købt · ${nf(ud, 1)} solgt`)}
        ${node('hus', 560, 250, C.hus, 'mdi:home-lightning-bolt', kw(Math.max(0, load - evW)), 'HUS', `${nf(lastD, 1)} kWh i dag`)}
        ${node('bat', 330, 400, C.bat, 'mdi:battery-charging-high', nf(soc) + ' %', 'BATTERI', `${batTxt} ${kw(Math.abs(bat))} · ${nf(ch, 1)} ladet / ${nf(dis, 1)} afladet`, socArc)}
        ${ev ? node('ev', 560, 420, C.ev, 'mdi:car-electric', kw(evW), 'ELBIL', isNaN(bilSoc) ? (frisk ? `${nf(this.n('number.wattlas_lader_ladet') || 0, 1)} kWh ladet` : '') : `${nf(bilSoc)} % · mål ${nf(this.n('number.wattlas_lader_maal') || 0)} %`) : ''}
        ${extras}${labels}</svg>`;
      const tot = lastD || 1, autark = load > 0 ? 100 * (solHus + batHus) / load : 0;
      const priser = this.priserIdag(), nuP = priser.filter(p => p.t <= new Date()).pop();  // den seneste, der er startet (også kvarterpriser)
      const billig = priser.length ? priser.reduce((x, y) => y.buy < x.buy ? y : x) : null, dyr = priser.length ? priser.reduce((x, y) => y.buy > x.buy ? y : x) : null;
      const gns = priser.length ? priser.reduce((x, y) => x + y.buy, 0) / priser.length : null;
      const ser = this._idag || {};
      const pts = k => { const m = {}; (ser[k] || []).forEach(r => { const d = new Date(r.start), q = d.getHours() + Math.floor(d.getMinutes() / 15) / 4; (m[q] = m[q] || []).push((r.mean || 0) / 1000); });
        return Object.keys(m).map(Number).sort((x, y) => x - y).map(q => [q + 0.125, m[q].reduce((x, y) => x + y, 0) / m[q].length]); };
      const dagChart = lines({series: [...(sol ? [{pts: pts('sensor.emhass_solproduktion_samlet'), color: C.sol}] : []), {pts: pts('sensor.emhass_m_load_w_totalpower'), color: C.hus}],
        xmin: 0, xmax: 24, xticks: [0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => [h, String(h).padStart(2, '0')]), unit: 'kW', fmt: v => nf(v, 1), height: 200, W: this.w('side')});
      const ov = this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv')?.state === 'on';
      const flowList = F.filter(f => f[1] >= 30).map(f => `<li><i style="background:${f[2]}"></i>${f[3]}<b>${kw(f[1])}</b></li>`).join('') || '<li>Ingen strøm flyder lige nu</li>';
      return `${ov ? this.ovBanner() : ''}${this.bilBanner()}${this.ferieBanner()}<div class="grid g21">
        ${this.card('Energi lige nu', svg + (frisk ? this.ladKnap() : '') + `<div class="flowfoot"><ul class="fl2">${flowList}</ul><div class="aut"><b>${nf(autark)} %</b><span>${sol ? 'autarki lige nu' : 'fra batteriet lige nu'}</span></div></div><p class="note">Tryk på en cirkel for at se mere.</p>`,
          {icon: 'mdi:flash', right: `<span class="pill ${this.st('binary_sensor.wattlas_forbindelse')?.state === 'on' ? 'ok' : 'err'}">● Inverter ${this.st('binary_sensor.wattlas_forbindelse')?.state === 'on' ? 'online' : 'offline'}</span>`})}
        <div class="stack">
          <div class="grid g2s">
            ${this.card('Sparet i dag', `<div class="center">${ring(sparet !== null ? sparet / maal : 0, sparet !== null && sparet >= maal ? C.ok : C.warn, sparet !== null ? kr(sparet) : '–', `mål ${kr(maal)}`)}</div>`, {icon: 'mdi:piggy-bank-outline', right: `<button class="lnk" data-a="tab" data-v="okonomi">Økonomi ›</button>`})}
            ${this.card('Strømbalance i dag', `<div class="center">${donut([...(sol ? [{v: fraSol, c: C.sol, n: 'Sol'}] : []), {v: fraNet, c: C.net, n: 'Elnet'}, {v: fraBat, c: C.bat, n: 'Batteri'}], nf(100 * (sol ? fraSol : fraBat) / tot) + ' %', sol ? 'fra solen' : 'fra batteriet')}</div>
              ${this.legend([...(sol ? [[`Sol ${nf(100 * fraSol / tot)} %`, C.sol]] : []), [`Elnet ${nf(100 * fraNet / tot)} %`, C.net], [`Batteri ${nf(100 * fraBat / tot)} %`, C.bat]])}`, {icon: 'mdi:chart-donut'})}
          </div>
          ${this.card('Strømpris i dag', `<div class="prices">
              <div data-a="tab" data-v="elpris" class="click"><span>Billigste</span><b style="color:${C.ok}">${billig ? nf(billig.buy, 2) : '–'}</b><small>kl. ${billig ? String(billig.h).padStart(2, '0') : '–'}</small></div>
              <div data-a="tab" data-v="elpris" class="click"><span>Nu</span><b>${nuP ? nf(nuP.buy, 2) : '–'}</b><small>kr./kWh</small></div>
              <div data-a="tab" data-v="elpris" class="click"><span>Gennemsnit</span><b style="color:${C.warn}">${gns !== null ? nf(gns, 2) : '–'}</b><small>inkl. tariffer</small></div>
              <div data-a="tab" data-v="elpris" class="click"><span>Dyreste</span><b style="color:${C.err}">${dyr ? nf(dyr.buy, 2) : '–'}</b><small>kl. ${dyr ? String(dyr.h).padStart(2, '0') : '–'}</small></div></div>`, {icon: 'mdi:currency-usd'})}
          ${this.card('Fremad', `<div class="set"><div><b>Batteriet</b><span>${esc(this.st('sensor.wattlas_batteri_raekker_til')?.attributes?.tekst || 'Ingen gyldig plan')}</span></div></div>
              <div class="set"><div><b>Billigste time</b><span>${(() => { const b = this.st('sensor.wattlas_billigste_time'); const d = b && new Date(b.state);
                return d && !isNaN(d) ? `kl. ${String(d.getHours()).padStart(2, '0')}–${String((d.getHours() + 1) % 24).padStart(2, '0')}${d.getDate() !== new Date().getDate() ? ' i morgen' : ''} · ${nf(b.attributes.pris, 2)} kr./kWh – til opvasker, vaskemaskine o.l.` : '–'; })()}</span></div></div>`, {icon: 'mdi:battery-clock'})}
          ${this.card('I dag time for time', dagChart + this.legend([...(sol ? [['Produktion', C.sol]] : []), ['Husforbrug', C.hus]]), {icon: 'mdi:chart-line'})}
        </div></div>`;
    }

    // ---------- BOKSEN (tryk på en cirkel på Live) ----------
    // <dialog>: browseren klarer selv Esc, fokus og den mørke baggrund
    _boksAabn(k) {
      const d = document.createElement('dialog'); d.className = 'boks';
      this._boks = {k, p: 'dag', d};
      d.addEventListener('close', () => { if (this._boks?.d === d) this._boksLuk(); });
      d.addEventListener('click', e => { if (e.target === d) this._boksLuk(); });  // (trykket uden for indholdet)
      this.shadowRoot.querySelector('.app').appendChild(d); d.showModal(); this._boksTegn();
    }
    _boksLuk() { const b = this._boks; if (!b) return; this._boks = null; b.d.close(); b.d.remove(); this._last = 0; this._render();
      this.shadowRoot.querySelector(`.kn[data-v="${b.k}"]`)?.focus({preventScroll: true}); }
    // målingerne til grafen: det seneste døgn (5 min) eller timer. Hentes højst hvert 5. min
    _boksData(id, p) {
      const S = this._boksS = this._boksS || {}, n = id + p, g = S[n];
      if (!g?.henter && !(g && Date.now() - g.t < 3e5)) {
        S[n] = {...g, henter: true};
        this._hass.callWS({type: 'recorder/statistics_during_period', start_time: new Date(Date.now() - {dag: 1, uge: 7, maaned: 30, aar: 366}[p] * 864e5).toISOString(), statistic_ids: [id],
          period: p === 'dag' ? '5minute' : 'hour', types: ['mean']})
          .then(r => { S[n] = {t: Date.now(), pts: (r?.[id] || []).filter(x => x.mean != null).map(x => [(new Date(x.start).getTime() + new Date(x.end).getTime()) / 2, x.mean])}; },
            () => { S[n] = {t: Date.now(), pts: g?.pts, fejl: !g?.pts}; }).then(() => { if (this._boks) this._render(); });
      }
      return S[n];
    }
    _boksInfo(k) {
      const x = this._tal(), v = (s, t) => s === null || s === undefined || isNaN(s) ? null : t, kwh = s => v(s, nf(s, 1) + ' kWh'), pris = s => v(s, nf(s, 2) + ' kr./kWh'), gr = s => v(s, nf(s, 1) + ' °C');
      const dele = L => L.filter(([, w]) => w >= 30).map(([n, w]) => `${n} ${kw(w)}`).join(' · ') || 'ingenting lige nu', harSol = this.harSol(), husW = Math.max(0, x.load - x.evW);
      const res = this.n('number.wattlas_reserve'), fg = this.n('number.wattlas_fase_graense_a'), st = e => this.st(e)?.state, online = st('binary_sensor.wattlas_forbindelse') === 'on';
      return {
        sol: () => ({navn: 'Sol', ikon: 'mdi:white-balance-sunny', c: C.sol, stort: kw(x.pv), under: x.pv > 30 ? 'Producerer' : 'Ingen sol lige nu', id: 'sensor.emhass_solproduktion_samlet',
          dage: [['Produceret', C.sol, r => r.pv]],
          fakta: [['Går til', dele([['hus', x.solHus], ['batteri', x.solBat], ['elnet', x.solNet]])], ...this.anlaeg().map(([n, w]) => [esc(n), v(w, kw(Math.max(0, w)))]), ['Produceret i dag', kwh(x.pvD)],
            ['Prognose for i dag', kwh(x.progn)], ['Prognose for i morgen', kwh(this.n(this.prog('energy_day_2')))]]}),
        net: () => ({navn: 'Elnet', ikon: 'mdi:transmission-tower', c: C.net, stort: kw(Math.abs(x.grid)), under: x.grid > 30 ? 'Køber' : x.grid < -30 ? 'Sælger' : 'Næsten ingen strøm til eller fra nettet',
          id: 'sensor.emhass_m_grid_out_total_power', graf: 'over 0 = køb, under 0 = salg', dage: [['Købt', C.err, r => r.b], ['Solgt', C.bat, r => r.s]],
          fakta: [['Købspris nu', pris(x.koeb)], ['Salgspris nu', pris(x.salg)], ['Købt i dag', kwh(x.ind)], ['Solgt i dag', kwh(x.ud)], ...x.ph.map((w, i) => [`Fase L${i + 1}`, v(w, nf(w / 1000, 1) + ' kW')]),
            ['Grænse pr. fase', v(fg, `${nf(fg)} A (ca. ${nf(fg * 0.23, 1)} kW)`)]]}),
        hus: () => ({navn: 'Hus', ikon: 'mdi:home-lightning-bolt', c: C.hus, stort: kw(husW), under: x.husK !== null ? `${nf(x.load / 1000 * x.husK, 2)} kr. i timen${x.evW > 50 ? ' med elbilen' : ''}` : 'Bruger',
          id: 'sensor.emhass_m_load_w_totalpower', graf: x.ev ? 'med elbilen' : '', dage: [['Forbrug', C.hus, dagLast]],
          fakta: [['Kommer fra', dele([['sol', x.solHus], ['batteri', x.batHus], ['elnet', x.netHus]])], ['Pris', pris(x.husK)], ['Pris med slid på batteriet', pris(x.husS)], ['Brugt i dag', kwh(x.lastD)],
            ...(harSol ? [['– fra solen', kwh(x.fraSol)]] : []), ['– fra batteriet', kwh(x.fraBat)], ['– fra elnettet', kwh(x.fraNet)]]}),
        bat: () => ({navn: 'Batteri', c: C.bat, ikon: 'mdi:battery-charging-high', stort: nf(x.soc) + ' %', under: Math.abs(x.bat) > 30 ? `${x.batTxt[0].toUpperCase() + x.batTxt.slice(1)} ${kw(Math.abs(x.bat))}` : 'Hviler',
          id: 'sensor.emhass_m_battery_soc', enhed: '%', top: 100, dage: [['Opladet', C.warn, r => r.ch], ['Afladet', C.net, r => r.dis]],
          billede: `<svg viewBox="0 0 132 64" class="batb" aria-hidden="true"><rect x="2" y="2" width="118" height="60" rx="13" fill="rgba(255,255,255,.04)" stroke="${C.bat}" stroke-width="2.5"/><rect x="123" y="21" width="7" height="22" rx="3" fill="${C.bat}"/>
            <rect x="8" y="8" width="${(106 * Math.max(0, Math.min(100, x.soc)) / 100).toFixed(1)}" height="48" rx="8" fill="${C.bat}" opacity=".8"/>${res !== null ? `<line x1="${8 + 1.06 * res}" x2="${8 + 1.06 * res}" y1="8" y2="56" stroke="#fff" stroke-width="1.5" stroke-dasharray="3 3"/>` : ''}</svg>`,
          fakta: [['Over reserven', kwh(x.bK)], ['Reserve', v(res, nf(res) + ' %')], ['Tid', x.eta || null], ['Opladet i dag', kwh(x.ch)], ['Afladet i dag', kwh(x.dis)], ['Strømmen i batteriet', pris(x.batPris)],
            ['Temperatur', gr(x.bT)], ['Temperatur i rummet', gr(x.rT)], ['Spænding', v(x.bV, nf(x.bV, 1) + ' V')]]}),
        ev: () => { const l = x.frisk ? this.st('sensor.wattlas_lader') : null, y = l?.attributes || {}, til = l ? st('select.wattlas_lader_tilstand') : null, plan = til === 'klar' ? this.laderPlan() : null;  // (uden frisk lader: kun den målte effekt)
          return {navn: 'Elbil', ikon: 'mdi:car-electric', c: C.ev, stort: kw(x.evW), under: esc(GRUND[l?.state] || (x.evW > 50 ? 'Lader' : 'Lader ikke')), id: 'sensor.wattlas_elbil_effekt', ladet: true, dage: [['Ladet', C.ev, r => r.kwh]],
            fakta: [['Koster lige nu', x.evW > 50 && x.husK !== null ? nf(x.evW / 1000 * x.husK, 2) + ' kr. i timen' : null], ['Valgt', LADVALG[til] || null], ['Bilens batteri', v(x.bilSoc, nf(x.bilSoc) + ' %')],
              ['Lad til', v(x.bilSoc, (st('switch.wattlas_lader_tur') === 'on' ? 100 : nf(this.n('number.wattlas_lader_maal'))) + ' %')], ['Mangler', l && !isNaN(x.bilSoc) ? kwh(y.rest_kwh) : null],
              ['Klar kl.', til === 'klar' && st('switch.wattlas_lader_afgang') !== 'off' ? esc((y.klar || st('time.wattlas_lader_klar') || '–').slice(0, 5)) : null], ['Lader under', til === 'klar' && y.maks_kr != null && !isNaN(parseFloat(y.maks_kr)) ? nf(parseFloat(y.maks_kr), 2) + ' kr./kWh (benzin)' : null], ['Planlagt', plan && plan.tid],
              ['Strøm', v(y.ordre_a, nf(y.ordre_a) + ' A')], ['Ladet siden tilslutning', l ? kwh(this.n('number.wattlas_lader_ladet')) : null]],
            link: this.shadowRoot.querySelector('nav [data-v="lader"]') ? ['lader', 'Åbn Elbil'] : null}; },
        inv: () => ({navn: 'Inverter', ikon: 'mdi:sine-wave', c: C.cyan, stort: gr(x.invT) || '–', under: online ? 'Online' : 'Offline', id: 'sensor.emhass_m_inverter_temperature', enhed: '°C',
          fakta: [['Status', esc(st('sensor.emhass_m_inverter_status') || '') || null], ['Wattlas styrer', st('switch.wattlas_skygge') === 'on' ? 'nej (skygge)' : st('switch.emhass_styring_aktiv') === 'on' ? 'ja' : 'nej'],
            ['Batteriets spænding', v(x.bV, nf(x.bV, 1) + ' V')]]}),
      }[k]();
    }
    _boksTegn() {
      const {k, p, d} = this._boks, i = this._boksInfo(k), W = Math.max(280, (d.clientWidth || 560) - 40), kWt = !i.enhed, e = i.enhed || 'kW';
      let graf = '', tal = [], S, dage = this._dage;
      if (p === 'dag' || p === 'uge' || i.ladet) S = this._boksData(i.id, p);
      if (i.ladet && p !== 'dag') dage = S.pts?.map(([t, w]) => ({d: ymd(new Date(t)), kwh: w / 1000}));  // (bilen: en times middeleffekt = kWh i timen)
      if (p === 'dag' || p === 'uge') {
        const nu = Date.now(), fra = nu - (p === 'dag' ? 864e5 : 7 * 864e5), pts = (S.pts || []).map(([t, v]) => [t, kWt ? v / 1000 : v]);
        if (!pts.length) graf = `<div class="loading">${S.pts ? 'Ingen målinger endnu' : S.fejl ? 'Målingerne kunne ikke hentes' : 'Henter målinger …'}</div>`;
        else { const xt = [], m = new Date(fra); m.setMinutes(0, 0, 0);
          if (p === 'dag') for (m.setHours(m.getHours() + 1); m < nu; m.setHours(m.getHours() + 1)) { if (m.getHours() % 6 === 0) xt.push([m.getTime(), String(m.getHours()).padStart(2, '0')]); }
          else for (m.setHours(24); m < nu; m.setDate(m.getDate() + 1)) xt.push([m.getTime(), UGEDAG[m.getDay()]]);
          const V = pts.map(q => q[1]), f = s => nf(s, kWt ? 1 : 0) + ' ' + e;
          graf = lines({series: [{pts, color: i.c}], xmin: fra, xmax: nu, xticks: xt, unit: e, fmt: s => Number(s).toLocaleString('da-DK', {maximumFractionDigits: 2}), top: i.top ?? (kWt && Math.max(...V) < 1 ? 1 : null), height: 190, W});
          tal = [['Højeste', f(Math.max(...V))], ['Laveste', f(Math.min(...V))], ['Gennemsnit', f(V.reduce((a, b) => a + b, 0) / V.length)], ...(i.ladet ? [['Ladet i alt', nf(V.reduce((a, b) => a + b, 0) / (p === 'dag' ? 12 : 1), 1) + ' kWh']] : [])]; }
      } else if (!dage) graf = `<div class="loading">${S?.fejl ? 'Målingerne kunne ikke hentes' : 'Henter historik …'}</div>`;
      else {  // måned: 30 dage · år: 12 måneder (de samme tal som siden Historik)
        const nu = new Date(), fra = p === 'maaned' ? ymd(addD(nu, -29)) : ymd(new Date(nu.getFullYear(), nu.getMonth() - 11, 1)), G = new Map();
        dage.filter(r => r.d >= fra).forEach(r => { const n = p === 'maaned' ? r.d : r.d.slice(0, 7); G.set(n, [...(G.get(n) || []), r]); });
        const sum = f => [...G.values()].map(R => R.reduce((a, r) => a + (f(r) || 0), 0)), series = i.dage.map(([name, color, f]) => ({name, color, values: sum(f)}));
        const labels = [...G.keys()].map(n => p === 'maaned' ? `${Number(n.slice(8))}/${Number(n.slice(5, 7))}` : MDK[Number(n.slice(5)) - 1]);
        graf = labels.length ? bars({labels, series, unit: 'kWh', height: 190, W}) + (series.length > 1 ? this.legend(i.dage.map(([n, c]) => [n, c])) : '') : '<div class="loading">Ingen målinger endnu</div>';
        tal = labels.length ? series.map(s => [s.name + ' i alt', nf(s.values.reduce((a, b) => a + b, 0)) + ' kWh']) : [];
      }
      const liste = L => `<dl>${L.filter(([, s]) => s !== null).map(([n, s]) => `<div><dt>${n}</dt><dd>${s}</dd></div>`).join('')}</dl>`;
      const titel = {dag: 'Seneste døgn', uge: 'Seneste 7 dage', maaned: 'Seneste 30 dage', aar: 'Seneste 12 måneder'}[p] + ' · ' + (p === 'dag' || p === 'uge' ? e + (i.graf ? ' · ' + i.graf : '') : 'kWh');
      const html = `<div class="bk" style="--c:${i.c}"><div class="bh"><span class="ki sm" style="background:${i.c}22;color:${i.c}"><ha-icon icon="${i.ikon}"></ha-icon></span><h3>${i.navn}</h3><button class="bx" data-a="boksluk" aria-label="Luk"><ha-icon icon="mdi:close"></ha-icon></button></div>
        <div class="bn">${i.billede || ''}<div><small>Lige nu</small><b>${i.stort}</b><span>${i.under}</span></div></div>
        ${this.st('binary_sensor.wattlas_forbindelse')?.state === 'on' ? '' : '<div class="alert">Inverteren svarer ikke – tallene står stille.</div>'}${this.seg('boksp', [['dag', 'Døgn'], ['uge', 'Uge'], ...(i.dage ? [['maaned', 'Måned'], ['aar', 'År']] : [])], p)}
        <div class="bg"><p>${titel}</p>${graf}</div>${tal.length ? liste(tal) : ''}${liste(i.fakta)}${i.link ? `<button class="lnk" data-a="tab" data-v="${i.link[0]}">${i.link[1]} ›</button>` : ''}</div>`;
      if (html === this._boks.html) return;
      this._boks.html = html;
      const top = d.scrollTop, f = this.shadowRoot.activeElement, n = f && d.contains(f) ? [f.dataset.a, f.dataset.v] : null;  // (rulning og fokus bliver, hvor de er)
      d.setAttribute('aria-label', i.navn); d.innerHTML = html; d.scrollTop = top;
      if (n) [...d.querySelectorAll('[data-a]')].find(q => q.dataset.a === n[0] && q.dataset.v === n[1])?.focus({preventScroll: true});
    }

    planKr(pre, slid) {
      const m = new Map(), put = (id, attr, key, f) => (this.a(id, attr) || []).forEach(r => { const tt = new Date(r.date).getTime(), x = parseFloat(r[key.startsWith(pre) ? key : pre + key]); if (isNaN(x)) return; const o = m.get(tt) || {t: tt}; o[f] = x; m.set(tt, o); });
      put(`sensor.${pre}p_batt_forecast`, 'battery_scheduled_power', 'p_batt_forecast', 'b'); put(`sensor.${pre}p_grid_forecast`, 'forecasts', 'p_grid_forecast', 'g');
      put(`sensor.${pre}soc_batt_forecast`, 'battery_scheduled_soc', 'soc_batt_forecast', 'soc'); put(`sensor.${pre}unit_load_cost`, 'unit_load_cost_forecasts', 'unit_load_cost', 'buy');
      put(`sensor.${pre}unit_prod_price`, 'unit_prod_price_forecasts', 'unit_prod_price', 'sell'); put(`sensor.${pre}p_deferrable0`, 'deferrables_schedule', `${pre}p_deferrable0`, 'fb');
      const S = [...m.values()].filter(s => s.b !== undefined).sort((x, y) => x.t - y.t); if (!S.length) return null;
      const k = w => w / 2000, r = {S, kr: 0, imp: 0, exp: 0, cyk: 0, fbT: [], socMin: 100, socSlut: S[S.length - 1].soc};
      S.forEach(s => { const g = s.g || 0, b = s.b || 0; r.kr += (g > 0 ? k(g) * (s.buy || 0) : -k(-g) * (s.sell || 0)) + Math.max(0, k(b)) * slid; r.imp += Math.max(0, k(g)); r.exp += Math.max(0, k(-g));
        r.cyk += Math.max(0, k(b)); r.socMin = Math.min(r.socMin, s.soc ?? 100); if ((s.fb || 0) > 50) r.fbT.push(s.t); });
      return r;
    }
    prisStribe() {
      const pr = [...this.priserIdag().map(p => ({...p, d: 0})), ...this.priserIdag('raw_tomorrow').map(p => ({...p, d: 1}))];
      if (!pr.length) return '';
      const sorted = pr.map(p => p.buy).sort((x, y) => x - y), lo = sorted[Math.floor(pr.length / 3)], hi = sorted[Math.floor(2 * pr.length / 3)];
      const hl = pr.reduce((a, p, k) => p.d === 0 && p.t <= new Date() ? k : a, -1);  // den seneste, der er startet (husets tid, kvarterpriser – audit 4/12 E5)
      return bars({labels: pr.map(p => String(p.h).padStart(2, '0')), series: [{name: 'Købspris', values: pr.map(p => p.buy), color: v => v <= lo ? C.lav : v <= hi ? C.hoej : C.spids}],
        unit: 'kr./kWh', fmt: v => nf(v, 2), highlight: hl, height: 170, W: this.w('full'), every: 2})
        + `<div class="legend"><span><i style="background:${C.lav}"></i>billigste tredjedel</span><span><i style="background:${C.hoej}"></i>mellem</span><span><i style="background:${C.spids}"></i>dyreste</span>${pr.some(p => p.d) ? '<span>· i morgen fra midten</span>' : '<span>· morgendagens priser kommer ca. kl. 13</span>'}</div>`;
    }
    hvadHvis() {
      if (!this.avanceret()) return '';
      const v = id => parseFloat(this.st(id)?.state);
      const slid = Number.isFinite(v('number.wattlas_slid')) ? v('number.wattlas_slid') : 0.25;  // 0 er et gyldigt valg (som i den rigtige plan)
      if (!this._hh) { this._hh = {reserve: v('number.wattlas_reserve') || 15, slut_soc: v('number.wattlas_slut_soc') || 30,
        max_net_kw: (v('number.wattlas_maks_netimport_w') || 0) / 1000, slid, forbruger: false, batterisalg: false, batteri_kwh: v('number.wattlas_batteri_kwh') || 0}; }
      const hs = this.st('text.wattlas_hvadhvis_status'), H = this._hh, status = (hs?.state || '').replace(/^(unknown|unavailable)$/, '');
      const koerer = status.startsWith('beregner') && Date.now() - new Date(hs.last_changed) < 180000;  // (audit 7/12: en plan, der stoppede tidligt, eller en genstart, låser ikke knappen)
      const base = this.planKr('', slid), alt = this.planKr('hh_', H.slid);
      const frisk = alt && status.startsWith('ok') && this._hhKoert;
      // andet batteri: procenter kan ikke sammenlignes, så batteriet vises i kWh
      const ka = v('number.wattlas_batteri_kwh') || 0, kn = this._hhKoertMed?.batteri_kwh ?? ka, andet = Math.abs(kn - ka) > 0.01, bs = !!this._hhKoertMed?.batterisalg;
      const fA = andet ? ka / 100 : 1, fH = andet ? kn / 100 : 1, eh = andet ? 'kWh' : '%', dek = andet ? 1 : 0;
      const row = (k, t, u, step, dec) => `<div class="set"><div><b>${t}</b></div><div class="stp"><button data-a="hhset" data-v="${k}|-${step}">−</button><em>${k === 'max_net_kw' && !H[k] ? 'ingen grænse' : nf(H[k], dec) + ' ' + u}</em><button data-a="hhset" data-v="${k}|${step}">+</button></div></div>`;
      let res = `<p class="note">Vælg ændringer og tryk "Beregn". EMHASS laver en ekstra plan ved siden af den rigtige – styringen ændres ikke.</p>`;
      if (koerer) res = `<div class="loading">Beregner alternativ plan …</div>`;
      else if (frisk && !base) res = `<p class="note">Hvad-hvis er beregnet, men der er ingen nuværende plan at sammenligne med lige nu. Prøv igen, når planen er frisk.</p>`;
      else if (frisk && base) {
        // strømmen tilbage ved planens slut skulle ellers købes igen: værd mindst planens billigste købspris efter tab – ellers ser en plan,
        // der tømmer batteriet (fx med salg fra batteriet), billigere ud, end den er
        const p0 = Math.min(...[...base.S, ...alt.S].map(s => s.buy ?? Infinity)), pris0 = Number.isFinite(p0) ? Math.max(0, p0) : 0;  // samme pris til begge
        const rest = (r, kwh, sl) => r.socSlut / 100 * kwh * 0.95 * Math.max(0, pris0 - sl), rB = rest(base, ka, slid), rA = rest(alt, kn < 1 ? ka : kn, H.slid);
        const d = (alt.kr - rA) - (base.kr - rB), col = d <= 0 ? C.ok : C.err;
        const t0 = base.S[0].t, t1 = base.S[base.S.length - 1].t;
        const ch = lines({series: [{pts: base.S.map(s => [s.t, s.soc * fA]), color: C.cyan}, {pts: alt.S.map(s => [s.t, s.soc * fH]), color: C.blue, dash: '6 4'}], xmin: t0, xmax: t1,
          xticks: [0, 0.25, 0.5, 0.75, 1].map(f => { const tt = t0 + (t1 - t0) * f, dd = new Date(tt); return [tt, String(dd.getHours()).padStart(2, '0') + ':00']; }), unit: eh, fmt: x => nf(x, dek), height: 200, W: this.w('half'), area: false});
        const doegn = Math.max(1, (t1 - t0) / 864e5 + 1 / 48);
        res = `<div class="cmp"><div><span>Nuværende plan</span><b>${kr(base.kr, 0)}</b></div><div><span>Hvad-hvis</span><b>${kr(alt.kr, 0)}</b></div>
          <div style="border-color:${col}"><span>Forskel</span><b style="color:${col}">${d > 0 ? '+' : ''}${kr(d, 0)}</b></div></div>
          <table class="tbl"><tbody><tr><td>Køb fra elnettet</td><td>${nf(base.imp, 1)} kWh</td><td>${nf(alt.imp, 1)} kWh</td></tr>
          <tr><td>Solgt til elnettet</td><td>${nf(base.exp, 1)} kWh</td><td>${nf(alt.exp, 1)} kWh</td></tr>
          <tr><td>Batteri afladet</td><td>${nf(base.cyk, 1)} kWh</td><td>${nf(alt.cyk, 1)} kWh</td></tr>
          <tr><td>Strøm tilbage ved slut</td><td>${nf(base.socSlut / 100 * ka, 1)} kWh · ${kr(rB, 0)}</td><td>${nf(alt.socSlut / 100 * (kn < 1 ? ka : kn), 1)} kWh · ${kr(rA, 0)}</td></tr>
          <tr><td>Laveste batteriniveau</td><td>${nf(base.socMin * fA, dek)} ${eh}</td><td>${nf(alt.socMin * fH, dek)} ${eh}</td></tr>
          ${andet ? `<tr><td>Batteri</td><td>${nf(ka, 1)} kWh</td><td>${kn < 1 ? 'intet' : nf(kn, 1) + ' kWh'}</td></tr>` : ''}${andet || bs ? `<tr><td>Forskel pr. døgn</td><td></td><td>${kr(d / doegn, 0)}</td></tr>` : ''}
          ${H.forbruger ? `<tr><td>Forbruger kører</td><td>–</td><td>${alt.fbT.length ? alt.fbT.map(tt => { const dd = new Date(tt); return String(dd.getHours()).padStart(2, '0') + ':' + String(dd.getMinutes()).padStart(2, '0'); }).join(', ') : 'ikke planlagt'}</td></tr>` : ''}</tbody></table>
          ${ch}${this.legend([['Batteriniveau nu', C.cyan], ['Hvad-hvis', C.blue]])}
          <p class="note">Regning for hele planens horisont: køb − salg + slid. Forskellen regner også strømmen, der er tilbage ved planens slut, som værd den billigste købspris efter tab. ${d < -1 ? 'Ændringen sparer penge.' : d > 1 ? (bs && !andet ? 'Salg fra batteriet betaler sig ikke med disse priser – strømmen er mere værd i huset.' : 'Ændringen koster penge – til gengæld får du det, du bad om (fx mere reserve).') : 'Næsten ingen forskel.'}</p>
          ${andet ? `<p class="note">Andet batteri: samme strøm i batteriet nu og samme reserve i kWh – kun pladsen er ændret. Regnet på de næste ${nf(doegn * 24)} timers priser${this.harSol() ? ' og sol' : ''}, så sommer og vinter giver helt andre tal; prisen for batteriet er ikke med. Batteristørrelsen ændres ikke i styringen.</p>` : ''}
          ${bs ? `<p class="note">Salg fra batteriet er kun regnet her: planen må sælge strøm fra batteriet til nettet, når salgsprisen efter tab (ca. 10 %) og slid er højere end det, strømmen er værd i huset senere. Styringen sælger kun fra batteriet, hvis du slår <i>Må sælge fra batteriet</i> til under Indstillinger til optimeringen (eksperimentel, kun Deye via Solarman, Deye via ESPHome og SunMate). Prøv også med et større batteri eller om sommeren – svaret afhænger af huset.</p>` : ''}
          <button class="act" data-a="hhapply">Brug disse indstillinger${andet || bs ? ' (ikke ' + [andet ? 'batteriet' : '', bs ? 'batterisalget' : ''].filter(Boolean).join(' og ') + ')' : ''}</button>`;
      }
      return this.card('Hvad-hvis', `<div class="g2i"><div>${row('reserve', 'Reserve', '%', 5, 0)}${row('slut_soc', 'Batteri ved slut', '%', 5, 0)}${row('max_net_kw', 'Maks. fra elnettet', 'kW', 0.5, 1)}${row('slid', 'Batterislid', 'kr.', 0.05, 2)}${row('batteri_kwh', 'Batteri (0 = intet)', 'kWh', 2.5, 1)}
          <div class="set"><div><b>Med fleksibel forbruger</b><span>${esc((this.st('text.wattlas_forbruger1_navn')?.state || '').replace(/^unknown$/, '') || 'Forbruger 1')} · ${nf(v('number.wattlas_forbruger1_effekt'))} W i ${nf(v('number.wattlas_forbruger1_timer'), 1)} t</span></div><button class="sw ${H.forbruger ? 'on' : ''}" data-a="hhfb"><i></i></button></div>
          ${this.st('switch.wattlas_batterisalg')?.state === 'on' && this.bsKan() ? '<div class="set"><div><b>Må sælge fra batteriet</b><span>er slået til i styringen – den nuværende plan må allerede sælge</span></div></div>' : `<div class="set"><div><b>Må sælge fra batteriet</b><span>kun i beregningen</span></div><button class="sw ${H.batterisalg ? 'on' : ''}" data-a="hhbs"><i></i></button></div>`}
          <button class="act" data-a="hhrun" ${koerer ? 'disabled' : ''}>${koerer ? 'Beregner …' : 'Beregn'}</button></div><div>${res}</div></div>`, {icon: 'mdi:flask-outline', right: `<span class="muted">${esc(status)}</span>`});
    }
    forbruger(n = 1) {  // 1-3; nummeret er prioriteten
      const F = `wattlas_forbruger${n}_`, pid = n === 1 ? 'p_deferrable0' : `wattlas_forbruger${n}_plan`;
      const v = id => { const s = this.st(id)?.state; return ['unknown', 'unavailable'].includes(s) ? '' : s; }, on = v(`switch.${F}aktiv`) === 'on', ent = v(`text.${F}entitet`) || '';
      const gyldig = /^(switch|light|input_boolean)\.[a-z0-9_]+$/.test(ent), es = gyldig ? this.st(ent) : null;
      const plan = (this.a('sensor.' + pid, 'deferrables_schedule') || []).filter(r => parseFloat(r[pid]) > 50).map(r => new Date(r.date)).filter(d => d > Date.now() - 18e5);
      const kl = d => String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
      const tid = (v(`time.${F}faerdig`) || '07:00:00').slice(0, 5);
      if (!this.avanceret() && !on) return n === 1 ? '<div></div>' : '';
      if (n > 1 && !on && !v(`text.wattlas_forbruger${n - 1}_entitet`)) return '';  // vises, når den forrige har en kontakt
      return this.card('Fleksibel forbruger' + (n > 1 ? ' ' + n : ''), `<p class="note" style="margin:0 0 8px">${n > 1 ? `<b>Prioritet ${n}:</b> har en forbruger med lavere nummer brug for pladsen på faserne, venter denne – og er der for lidt plads, slukkes den først. ` : ''}Wattlas lægger fx varmtvandsbeholder, pool eller affugter i de bedste timer (elbilen har sin egen fane)${this.harSol() ? ' (sol og pris)' : ''}. EMHASS planlægger kørslen sammen med batteriet, og en kontakt i HA tændes og slukkes efter planen. Uden frisk plan er kontakten slukket.</p>
        <div class="set"><div><b>Navn</b></div><input class="inp" data-set="text|text.${F}navn" value="${esc(v(`text.${F}navn`) || '')}" placeholder="fx Varmtvandsbeholder"></div>
        <div class="set"><div><b>Kontakt</b><span>${gyldig ? (es ? `nu: ${esc(es.state)}` : '<b style="color:#fb7185">findes ikke</b>') : 'switch.…, light.… eller input_boolean.…'}</span></div><input class="inp" data-set="text|text.${F}entitet" value="${esc(ent)}" placeholder="switch.varmtvand" ${on && es?.state === 'on' ? 'disabled title="låst, mens den kører – ellers ville den gamle kontakt blive stående tændt"' : ''}></div>
        ${'' /* effekt og timer */}<div class="set"><div><b>Effekt</b><span>det, den bruger, når den kører (typeskilt), fx varmtvand 3000 W. Planen regner med præcis den effekt. Under 100 W planlægges den ikke</span></div><div class="stp"><button data-a="num" data-v="number.${F}effekt|-100">−</button><em>${nf(parseFloat(v(`number.${F}effekt`)))} W</em><button data-a="num" data-v="number.${F}effekt|100">+</button></div></div>
        <div class="set"><div><b>Faser</b><span>3 for fx en 11 kW-lader. Er du i tvivl, så 1 – så holdes der mest plads. Forbrugeren tændes kun, når fasegrænsen og importloftet har plads${(parseFloat(v(`number.${F}faser`)) || 1) < 3 && parseFloat(v(`number.${F}effekt`)) > (parseFloat(v('number.wattlas_fase_graense_a')) || 0) * 230 ? ' · <b style="color:#fb7185">effekten er større end fasegrænsen – den tændes ikke. Sæt Faser til 3, hvis den er trefaset</b>' : ''}</span></div><div class="stp"><button data-a="num" data-v="number.${F}faser|-2">−</button><em>${nf(parseFloat(v(`number.${F}faser`)) || 1)}</em><button data-a="num" data-v="number.${F}faser|2">+</button></div></div>
        <div class="set"><div><b>Timer pr. døgn</b><span>inden færdig-tidspunktet · kørt ${nf(parseFloat(v(`number.${F}koert`)), 1)} t i denne periode</span></div><div class="stp"><button data-a="num" data-v="number.${F}timer|-0.5">−</button><em>${nf(parseFloat(v(`number.${F}timer`)), 1)} t</em><button data-a="num" data-v="number.${F}timer|0.5">+</button></div></div>
        <div class="set"><div><b>Skal være færdig kl.</b><span>ny periode starter her</span></div><input class="inp" type="time" data-set="time|time.${F}faerdig" value="${tid}"></div>
        <div class="set"><div><b>Wattlas styrer forbrugeren</b><span>${on ? (plan.length ? 'planlagt: ' + plan.map(kl).join(', ') : 'ingen kørsel i planen lige nu') : (n === 1 ? 'slået fra – prøv den i hvad-hvis først' : 'slået fra')}</span></div><button class="sw ${on ? 'on' : ''}" data-a="tog" data-v="switch.${F}aktiv" ${gyldig && es ? '' : 'disabled'}><i></i></button></div>`, {icon: 'mdi:power-socket-eu'});
    }

    // ---------- ELBIL (laderen; lader.py styrer, kortet viser og sætter hjælperne) ----------
    // de halve timer, planen lader bilen i: ['23:00', …]
    laderPlan() { const l = this.st('sensor.wattlas_lader_plan');  // {tid: '02:00–05:30', kwh, kr} eller null
      if (Date.now() - new Date(l?.last_updated) > 27e5) return null;  // (planen rykker hver halve time: ældre = bilen er ikke med i den længere, fx når ingen timer er billigere end benzin)
      const R = (l?.attributes?.deferrables_schedule || []).map(r => [new Date(r.date).getTime(), parseFloat(r.wattlas_lader_plan ?? r.p_deferrable1 ?? r.p_deferrable0)]).filter(([d, w]) => w > 50 && d > Date.now() - 18e5);
      if (!R.length) return null;
      const P = new Map((this.a('sensor.unit_load_cost', 'unit_load_cost_forecasts') || []).map(r => [new Date(r.date).getTime(), parseFloat(r.unit_load_cost)])), W = R.reduce((a, [, w]) => a + w, 0);
      const hm = d => { const x = new Date(d); return String(x.getHours()).padStart(2, '0') + ':' + String(x.getMinutes()).padStart(2, '0'); }, T = [];
      R.forEach(([d]) => { if (T.length && T[T.length - 1][1] === d) T[T.length - 1][1] = d + 18e5; else T.push([d, d + 18e5]); });
      const kwh = Math.min(W / 2000, parseFloat(this.a('sensor.wattlas_lader', 'rest_kwh')) || Infinity), kr = kwh * R.reduce((a, [d, w]) => a + w * (P.get(d) ?? NaN), 0) / W;  // højst det, bilen mangler: den sidste halve time fyldes sjældent helt ud
      return {tid: T.map(x => x.map(hm).join('–')).join(', '), kwh, kr: isNaN(kr) ? null : kr}; }
    // knappen under elbilen på Live. Den følger det valgte, ikke effekten: "Lad nu" er ca. et halvt minut om at starte, og laderen går selv tilbage til Auto bagefter
    ladKnap() {
      const l = this.st('sensor.wattlas_lader'), x = l?.attributes || {}, s = this.st('select.wattlas_lader_tilstand'), nu = s?.state === 'lad_nu';
      if (x.tilsluttet !== true || x.skygge || !['klar', 'lad_nu', 'sol', 'stop'].includes(s?.state)) return '';
      const gammel = l.state !== 'lader' && new Date(s.last_changed) > new Date(x.tid);  // laderen har ikke set valget endnu
      return `<div class="ladk"><span><b>${LADVALG[s.state]}</b> · ${gammel ? 'et øjeblik …' : esc(GRUND[l.state] || l.state)}</span>
        <button class="act" data-a="lt" data-v="${nu ? 'klar' : 'lad_nu'}" aria-label="${nu ? 'Stop Lad nu, tilbage til Auto' : 'Lad elbilen nu'}"><ha-icon icon="${nu ? 'mdi:stop' : 'mdi:flash'}"></ha-icon> ${nu ? 'Stop' : 'Lad nu'}</button></div>`; }
    lader() {
      const st = this.st('sensor.wattlas_lader'), x = st?.attributes || {}, til = this.st('select.wattlas_lader_tilstand')?.state || 'fra';
      const tal = id => { const n = parseFloat(this.st(id)?.state); return isNaN(n) ? 0 : n; };
      const VALG = [['klar', 'mdi:refresh-auto'], ['lad_nu', 'mdi:flash'], ['sol', 'mdi:weather-sunny'], ['stop', 'mdi:stop'], ['fra', 'mdi:hand-back-right-off']].filter(([k]) => k !== 'sol' || this.harSol() || this.st('select.wattlas_lader_tilstand')?.state === 'sol');
      const FORKLAR = {lad_nu: 'Lader med fuld strøm med det samme. Skrues kun ned, når faserne kræver det. Går selv tilbage til Auto, når bilen er fuld, eller stikket tages ud.', klar: 'Wattlas vælger selv de billigste timer og er færdig til tiden. Nås det ikke ellers, lades der uanset prisen.' + (this.harSol() ? ' Imellem tager den gratis sol.' : ''),
        sol: 'Lader med strøm, huset ikke selv bruger – plus det tilskud fra nettet eller husbatteriet, du vælger. 0 W = kun sol.', stop: 'Stopper ladningen og holder laderen stoppet – også hvis den startes et andet sted.', fra: 'Wattlas slipper laderen og sender intet. En ladning, der er i gang, kører videre – vil du stoppe den, så vælg Stop. Brug laderens eller bilens egen app.'};
      const plan = this.laderPlan(), maksKr = x.maks_kr == null || isNaN(parseFloat(x.maks_kr)) ? null : parseFloat(x.maks_kr);  // plug-in-hybrid: over denne pris er benzin billigst
      if (maksKr !== null) FORKLAR.klar = 'Wattlas vælger selv de billigste timer før fristen, men kun når strømmen er billigere end benzin. Når den ikke at blive fuld, kører du resten på benzin.' + (this.harSol() ? ' Imellem tager den gratis sol.' : '');
      const prisNu = parseFloat(this.st('sensor.emhass_ui_koebspris')?.state);
      const tid = (this.st('time.wattlas_lader_klar')?.state || '07:00:00').slice(0, 5), kw = Number(x.effekt_w) > 50 ? nf(x.effekt_w / 1000, 1) + ' kW' : '0 kW';
      const afg = this.st('switch.wattlas_lader_afgang'), ingen = afg?.state === 'off';  // slået fra: ingen frist, billigst muligt
      if (ingen) FORKLAR.klar = `Wattlas lader i de billigste timer, den kender prisen på${maksKr === null ? '' : ', og kun når strømmen er billigere end benzin'}. Bilen er ikke lovet klar til en bestemt tid.${this.harSol() ? ' Imellem tager den gratis sol.' : ''}`;
      // uden afgangstid og uden plan: sig hvorfor – der er ingen frist, der starter bilen alligevel (36 = UDEN_FRIST_MIN i bestilling.py)
      const hvorfor = this.st('switch.emhass_styring_aktiv')?.state === 'off' ? 'Wattlas’ styring er slået fra, så der regnes ingen plan, og bilen lader ikke af sig selv. Tryk Lad nu, hvis du skal bruge den'
        : (this.st('sensor.unit_load_cost')?.attributes.unit_load_cost_forecasts || []).filter(f => new Date(f.date) > Date.now() - 18e5).length < 36 ? 'venter på morgendagens priser (ca. kl. 13). Tryk Lad nu, hvis du skal bruge bilen før'
        : maksKr !== null ? 'ingen timer, hvor strømmen er billigere end benzin, eller planen er ikke regnet endnu' : 'planen regnes hvert 5. minut. Kommer bilen ikke med, så tryk Lad nu';
      const we = !ingen && this.st('switch.wattlas_lader_weekend')?.state === 'on', fr = new Date(x.frist || NaN);  // egen tid lørdag og søndag
      const frist = isNaN(fr) ? '' : `${fr.toLocaleDateString('da-DK', {weekday: 'long'})} kl. ${esc(x.klar || '')}`;
      const trin = (id, d, vis, loft = '') => `<div class="stp"><button data-a="num" data-v="number.${id}|-${d}|${loft}">−</button><em>${vis}</em><button data-a="num" data-v="number.${id}|${d}|${loft}">+</button></div>`;
      const bilSoc = x.tilsluttet === true && x.bil_soc != null && !isNaN(parseFloat(x.bil_soc)) ? parseFloat(x.bil_soc) : null;
      const bil = x.tilsluttet === false ? 'ingen bil' : x.tilsluttet === true ? 'bil tilsluttet' : 'ukendt';
      // ladetiden ved fuld strøm; kWh regnes her (ikke fra sensoren), så skønnet følger med med det samme, når der trykkes +/−
      // effekten regnes her ud fra ampere, så skønnene følger +/− med det samme (sensoren melder først ved laderens næste beregning)
      const wA = Number(x.w_pr_a), minA = Number(x.min_a), gA = Number(x.graense_a) || 32;  // W pr. ampere (faser × V), laveste strøm, opsætningens grænse
      const maksA = x.fast_a ? minA : Math.min(tal('number.wattlas_lader_maks_a'), gA);
      const wB = Number(x.bil_w_pr_a), gemt = tal('number.wattlas_lader_bil_w_pr_a'), pw = wA > 0 ? maksA * wA : Number(x.p_maks_w), pb = wB > 0 ? maksA * wB : pw;  // (wB: bilen bruger kun én af laderens faser – målt)
      const lt = kwh => { const s = ladetid(kwh, pb); return s ? ` · ${(s + ' ved ' + nf(pb / 1000, 1) + ' kW').replace(/ /g, ' ')}` : ''; };  // knækker ikke midt i skønnet
      const mangler = Math.max(0, tal('number.wattlas_lader_kwh') - tal('number.wattlas_lader_ladet')), tilskud = tal('number.wattlas_lader_tilskud_w');
      const tilskudNu = maksKr !== null && !(prisNu <= maksKr) ? 0 : tilskud;  // (som laderen: en plug-in-hybrid får ikke tilskud i dyre timer)
      return this.card('Elbil', `<div class="cmp"><div><span>Lige nu</span><b>${kw}</b></div><div><span>Ladet</span><b>${nf(tal('number.wattlas_lader_ladet'), 1)} kWh</b></div><div><span>Strøm</span><b>${x.ordre_a == null ? '–' : nf(x.ordre_a) + ' A'}</b></div></div>
        <p class="note" style="margin:10px 0"><b>${esc(GRUND[st?.state] || st?.state || '–')}</b> · ${bil}${x.skygge ? ' · skygge: vises kun' : ''}${x.noed ? ' · lader nu for at nå det til tiden' : ''}</p>
        ${x.tavs ? `<p class="note" style="margin:0 0 10px;color:${C.err}"><ha-icon icon="mdi:lan-disconnect" style="--mdc-icon-size:16px"></ha-icon> <b>Laderen svarer ikke</b> · ${x.tavs === 'bilen sat i' ? 'bilen siger, den er sat i, men laderen siger nej' : 'intet fra laderen i over 15 min'}${x.ocpp && this.st('switch.wattlas_lader_genindlaes')?.state === 'on' ? ' · Wattlas genindlæser OCPP' : ''}</p>` : ''}
        <div class="seg" style="flex-wrap:wrap">${VALG.map(([k, i]) => `<button class="${til === k ? 'on' : ''}" data-a="lt" data-v="${k}"><ha-icon icon="${i}"></ha-icon> ${LADVALG[k]}</button>`).join('')}</div>
        ${st?.state === 'laderen melder fejl' ? '<p class="note" style="color:#fb7185">Wattlas lader ikke, før fejlen er væk. Se på laderen og i dens app – er dens STOP-knap trykket ind, skal den nulstilles på selve laderen. Kommer fejlen af sig selv, så få laderen set efter.</p>' : ''}
        <p class="note">${FORKLAR[til] || ''}</p>
        ${maksKr !== null && this.st('number.wattlas_lader_benzinpris') ? `<div class="set"><div><b>Benzinpris</b><span>strøm under ${nf(maksKr, 2)} kr./kWh er billigere end benzin${isNaN(prisNu) ? '' : ` · lige nu ${nf(prisNu, 2)}`}${til === 'lad_nu' ? ' · Lad nu lader uanset prisen' : ''}${x.benzin === 'ok' ? ' · hentes selv hos OK (Blyfri 95, listepris)' : x.benzin ? ' · kunne ikke hentes: den seneste pris bruges' : ''}</span></div>${x.benzin ? `<div class="stp"><em>${nf(tal('number.wattlas_lader_benzinpris'), 2)} kr./l</em></div>` : trin('wattlas_lader_benzinpris', 0.1, nf(tal('number.wattlas_lader_benzinpris'), 2) + ' kr./l')}</div>` : ''}
        ${til === 'sol' && this.st('number.wattlas_lader_tilskud_w') ? `<div class="set"><div><b>Tilskud fra net/batteri</b><span>${[solstart(minA * wA, pw, tilskudNu), tilskud > 0 && !tilskudNu ? (isNaN(prisNu) ? 'bruges ikke lige nu: elprisen mangler' : 'bruges ikke lige nu: strømmen er dyrere end benzin') : tilskud > 0 ? 'fra ' + (x.hold_kan !== false && this.st('switch.wattlas_elbil_hold')?.state === 'on' ? 'nettet (Kun fra elnettet)' : 'nettet eller husbatteriet') : '0 = kun sol'].filter(Boolean).join(' · ')}</span></div>${trin('wattlas_lader_tilskud_w', 500, nf(tilskud / 1000, 1) + ' kW')}</div>` : ''}
        ${bilSoc !== null ? `<div class="set"><div><b>Bilen: ${nf(bilSoc)} %${x.bil_km != null && !isNaN(x.bil_km) ? ` · ${nf(x.bil_km)} km` : ''}</b><span>${x.bil_fuld ? 'bilen holdt selv op: regnes som fuld · Lad nu prøver igen' : `lad til · mangler ${nf(x.rest_kwh || 0, 1)} kWh${lt(Number(x.rest_kwh))}`}</span></div>${this.st('switch.wattlas_lader_tur')?.state === 'on' ? '<em>100 %</em>' : trin('wattlas_lader_maal', 5, nf(tal('number.wattlas_lader_maal')) + ' %')}</div>
        ${til === 'klar' && this.avanceret() && this.harSol() && this.st('number.wattlas_lader_sol_maal') ? `<div class="set"><div><b>Sol op til</b><span>gratis sol, der ellers ville blive solgt – aldrig under "lad til"</span></div>${trin('wattlas_lader_sol_maal', 5, nf(Math.max(tal('number.wattlas_lader_sol_maal'), tal('number.wattlas_lader_maal'))) + ' %')}</div>` : ''}
        ${til === 'klar' && (this.avanceret() || this.st('switch.wattlas_lader_tur')?.state === 'on') && this.st('switch.wattlas_lader_tur') ? `<div class="set"><div><b>100 % til næste tur</b><span>slår fra af sig selv, når bilen er fuld eller kobles fra</span></div><button class="sw ${this.st('switch.wattlas_lader_tur')?.state === 'on' ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_lader_tur"><i></i></button></div>` : ''}` : ''}
        ${til === 'klar' ? `<div class="set"><div><b>${ingen ? 'Ingen afgangstid' : we ? 'Klar kl. (mandag–fredag)' : 'Klar kl.'}</b><span>${we && frist ? `næste gang: ${frist} · ` : ''}${plan ? `planlagt: ${plan.tid} · ${nf(plan.kwh, plan.kwh < 10 ? 1 : 0)} kWh${plan.kr === null ? '' : ` · ca. ${nf(plan.kr)} kr.`}` : 'ingen timer i planen lige nu'}${ingen ? ' · ' + (plan ? 'lader, når det er billigst' : hvorfor) : ''}</span></div><div style="display:flex;flex:none;align-items:center;gap:10px">${ingen ? '' : `<input class="inp" type="time" style="width:auto;min-width:0" data-set="time|time.wattlas_lader_klar" value="${tid}">`}${afg ? `<button class="sw ${ingen ? '' : 'on'}" aria-label="Klar til en bestemt tid" data-a="tog" data-v="switch.wattlas_lader_afgang"><i></i></button>` : ''}</div></div>${!ingen && this.st('switch.wattlas_lader_weekend') ? `
        <div class="set"><div><b>${we ? 'Klar kl. (lørdag–søndag)' : 'Egen tid i weekenden'}</b><span>${we ? 'slå fra for samme tid alle dage' : 'en anden tid lørdag og søndag'}</span></div><div style="display:flex;flex:none;align-items:center;gap:10px">${we ? `<input class="inp" type="time" aria-label="Klar kl. lørdag og søndag" style="width:auto;min-width:0" data-set="time|time.wattlas_lader_klar_weekend" value="${(this.st('time.wattlas_lader_klar_weekend')?.state || '09:00').slice(0, 5)}">` : ''}<button class="sw ${we ? 'on' : ''}" aria-label="Egen tid i weekenden" data-a="tog" data-v="switch.wattlas_lader_weekend"><i></i></button></div></div>` : ''}${bilSoc !== null ? '' : `
        <div class="set"><div><b>Energi</b><span>så meget skal bilen have · mangler ${nf(mangler, 1)} kWh${lt(mangler)}</span></div>${trin('wattlas_lader_kwh', 5, nf(tal('number.wattlas_lader_kwh')) + ' kWh')}</div>`}` : ''}
        ${x.fast_a ? '' : `<div class="set"><div><b>Laderens maks</b><span>gælder alle biler · højst ${nf(gA)} A (opsætningen)</span></div>${trin('wattlas_lader_maks_a', 1, nf(maksA) + ' A', gA)}</div>`}
        ${x.fast_a || !(wA > 345 || gemt > 0) || !this.st('number.wattlas_lader_bil_w_pr_a') ? '' : `<div class="set"><div><b>Forventet ladeeffekt</b><span>kW, din bil tager ved ${nf(gA)} A · kun til ladetid og plan, aldrig en grænse · ${gemt > 0 ? 'Wattlas retter selv tallet, når bilen lader' : '0 = som laderen, til Wattlas har målt bilen'}</span></div><input class="inp" type="number" min="0" max="${Math.ceil(gA * 0.69)}" step="0.1" data-set="num|number.wattlas_lader_bil_w_pr_a|${1000 / gA}" value="${Math.round(gemt * gA / 100) / 10}"></div>`}
        ${x.hold_kan === false ? '' : `<div class="set"><div><b>Kun fra elnettet</b><span>husbatteriet lader ikke bilen. Ville planen bruge batteriet til huset, dækker det stadig husets eget forbrug (på Deye og Huawei), og kun bilens strøm købes. Batteriet må stadig lades</span></div><button class="sw ${this.st('switch.wattlas_elbil_hold')?.state === 'on' ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_elbil_hold"><i></i></button></div>`}
        ${this.bsOk() && this.st('select.wattlas_lader_ved_salg') ? `<div class="set"><div><b>Ved salg fra batteriet</b><span>${this.st('select.wattlas_lader_ved_salg').state === 'vagt' ? 'salget fortsætter, mens bilen lader – vagten "laderen ses ikke i husets måling" venter imens (husets måling er upålidelig under et salg)' : 'lader bilen over 1 kW, holder salget fra batteriet pause, til den er færdig'}</span></div><select class="inp" data-set="sel|select.wattlas_lader_ved_salg">${[['bil', 'Bilen går forud'], ['vagt', 'Vagten venter under salg']].map(([k, n]) => `<option value="${k}" ${k === this.st('select.wattlas_lader_ved_salg').state ? 'selected' : ''}>${n}</option>`).join('')}</select></div>` : ''}
        ${x.faseskift_kan && this.st('switch.wattlas_lader_faseskift') ? `<div class="set"><div><b>Én fase i solen (eksperimentel)</b><span>er der sol til 1,4–4,1 kW, sætter Wattlas laderen på én fase, så en trefaset bil kan lade på solen. Dit eget fasevalg kommer tilbage, når solen rækker, ved planen, Lad nu og når stikket tages ud. Kræver, at Easees sensor «Phase mode» er slået til (gerne også «Current»)${x.fase_en ? ' · <b>står på én fase nu</b>' : ''}</span></div><button class="sw ${this.st('switch.wattlas_lader_faseskift').state === 'on' ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_lader_faseskift"><i></i></button></div>` : ''}
        ${x.ocpp && this.st('switch.wattlas_lader_genindlaes') ? `<div class="set"><div><b>Genindlæs laderen, når den er tavs</b><span>melder laderen intet i 15 min, genindlæser Wattlas OCPP (højst én gang i timen, 3 gange i døgnet). Du får besked, hvis det ikke hjælper</span></div><button class="sw ${this.st('switch.wattlas_lader_genindlaes').state === 'on' ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_lader_genindlaes"><i></i></button></div>` : ''}
        <div class="set"><div><b>Ladet siden tilslutning</b><span>nulstilles af sig selv, når stikket tages ud</span></div><button class="act" data-a="ln">Nulstil</button></div>`, {icon: 'mdi:ev-station'});
    }

    // ---------- REGLER (tidsstyrede begrænsninger) ----------
    _reglerUdkast() { if (!this._rDirty) this._rUdkast = null;
      if (!this._rUdkast) { this._rGrund = JSON.stringify(this.a('sensor.wattlas_regler', 'regler') || []); this._rUdkast = JSON.parse(this._rGrund); }  // (_rGrund: gem kun oven på den)
      return this._rUdkast; }
    regler() {
      const R = this._reglerUdkast(), aktiv = this.st('sensor.wattlas_aktiv_regel'), ov = this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv')?.state === 'on';
      const TYPER = [['gem', 'Gem batteriet (ingen afladning)'], ['ingen_netladning', 'Ingen netopladning'], ['lad', 'Lad fra elnettet til …'], ['brug', 'Brug batteriet til huset'], ...(this.harSol() || R.some(r => r.type === 'solsalg_stop') ? [['solsalg_stop', 'Stop solsalg']] : []),
        ...(this.bsOk() || R.some(r => r.type === 'saelg') ? [['saelg', 'Sælg batteriet ned til …']] : [])];
      const DAGE = [['alle', 'Alle dage'], ['hverdage', 'Hverdage (arbejdsdage)'], ['fridage', 'Fridage/helligdage'], ['weekend', 'Weekend']];
      const dtl = t => t > 0 ? this.husTid(t * 1000) : '';  // (epoch s → datetime-local i husets tid)
      const sel = (i, k, opts, val) => `<select class="inp" data-r="${i}|${k}">${opts.map(([v, l]) => `<option value="${v}" ${v === val ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
      const rows = R.map((r, i) => `<div class="regel ${r.aktiv ? 'on' : ''}">
          <button class="sw ${r.aktiv ? 'on' : ''}" data-a="rtog" data-v="${i}"><i></i></button>
          <input class="inp nm" data-r="${i}|navn" value="${esc(r.navn || '')}">
          ${sel(i, 'type', TYPER, r.type)}${'start' in r || 'slut' in r
            ? `<span class="muted">fra</span><input class="inp" type="datetime-local" data-r="${i}|start" value="${dtl(r.start)}"><span class="muted">til</span><input class="inp" type="datetime-local" data-r="${i}|slut" value="${dtl(r.slut)}">${r.slut * 1000 <= Date.now() ? '<span class="muted">Udløbet – gælder ikke mere</span>' : !(r.start > 0 && r.start < r.slut) ? '<span class="muted" style="color:var(--warn,#f59e0b)">"Til" skal ligge efter "fra" – reglen gælder ellers aldrig</span>' : ''}`
            : `${sel(i, 'dage', DAGE, r.dage)}
          <span class="muted">fra</span><input class="inp tm" type="time" data-r="${i}|fra" value="${esc(r.fra)}"><span class="muted">til</span><input class="inp tm" type="time" data-r="${i}|til" value="${esc(r.til)}">`}
          ${r.type === 'lad' || r.type === 'saelg' ? `<input class="inp tm" type="number" min="20" max="100" step="5" data-r="${i}|soc" value="${esc(r.soc || 80)}"><span class="muted">%</span>` : ''}
          ${r.type === 'saelg' ? `<span class="muted">${this.bsOk() ? `aldrig under ${this.bsBund()} · kun ved positiv salgspris` : `<span style="color:var(--warn,#f59e0b)">Gælder ikke: ${esc(this.bsHvorfor())}</span>`}</span>` : ''}
          <button class="lnk del" data-a="rdel" data-v="${i}">Slet</button></div>`).join('') || '<p class="note">Ingen regler endnu.</p>';
      const nu = aktiv && aktiv.state !== 'ingen' ? `<div class="ovb" style="border-color:${C.cyan};background:rgba(34,211,238,.1)"><ha-icon icon="mdi:calendar-check" style="color:${C.cyan}"></ha-icon><div><b>Regel aktiv nu: ${esc(aktiv.attributes.navn || aktiv.state)}</b><span>${ov ? 'En manuel tilsidesættelse har forrang lige nu.' : 'Styringen følger reglen i dette tidsrum i stedet for planen.'}</span></div></div>` : '';
      return nu + this.card('Regler', `<p class="note" style="margin:0 0 12px">Faste regler for bestemte tidsrum, fx "hverdage 16–21: gem batteriet" – eller en engangsregel fra en dato og tid til en anden (fx "lad fra elnettet i dag 18–20"), som udløber af sig selv og fjernes, næste gang reglerne gemmes. Rækkefølge: manuel tilsidesættelse → første aktive regel → planen.
          Reglerne ændrer kun hvad styringen udfører – EMHASS kender dem ikke, så planen kan vise noget andet i de tidsrum. Sikkerhedsgrænserne gælder stadig.</p>
          <div class="regler">${rows}</div>
          <div class="toolbar" style="margin-top:12px"><button class="act" data-a="rny" ${R.length >= 8 ? 'disabled title="højst 8 regler"' : ''}>+ Ny regel</button><button class="act" data-a="rny1" ${R.length >= 8 ? 'disabled title="højst 8 regler"' : ''} title="Gælder kun fra en dato og tid til en anden – derefter aldrig mere">+ Engangsregel</button>
          ${this._rDirty ? `<button class="act" data-a="rgem">Gem regler</button><button class="lnk" data-a="rfortryd">Fortryd</button><span class="muted">Ikke gemt endnu</span>` : '<span class="muted">Alt er gemt</span>'}</div>`,
        {icon: 'mdi:calendar-clock'}) + this.card('Elpris i dag og i morgen', this.prisStribe(), {icon: 'mdi:currency-usd'});
    }

    // ---------- OVERVÅGNING ----------
    overvaagning() {
      const s = id => this.st(id), on = id => s(id)?.state === 'on';
      const SB = 'text.emhass_ui_seneste_besked', sb = s(SB)?.state;  // hver besked skrives her ("dd/mm HH:MM · titel · tekst") – logbogen husker dem
      if (this._bkK !== sb) {  // ny besked: hent efter 10 s – databasen gemmer først logbogen inden for 5 s (recorderens commit_interval)
        const ny = this._bkK !== undefined; this._bkK = sb;
        setTimeout(() => this._logbog('_bk', [SB, 'input_text.emhass_ui_seneste_besked'], e => (e.state || '').includes(' · '), 15), ny ? 10000 : 0); }
      // uden logbog (eller uden recorder for entiteten): i det mindste den seneste besked fra entiteten selv (audit 5/12 C4)
      const bk = (this._bk?.length ? this._bk : (sb || '').includes(' · ') ? [{state: sb, when: new Date(s(SB).last_changed) / 1000}] : []).map(e => { const [, titel, ...r] = e.state.split(' · '), d = new Date(e.when * 1000), godt = titel.startsWith('Normal igen');
        return `<li><span>${d.getDate()}/${d.getMonth() + 1} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}</span><div><b style="color:${godt ? C.ok : C.warn}">${esc(titel)}</b><br><small>${esc(r.join(' · ').split('\n')[0])}</small></div></li>`; }).join('')
        || '<li><span></span>Ingen beskeder de sidste 7 dage</li>';
      const ALARM = [['planfejl', 'Mangler aktuel plan'], ['datafejl', 'Mangler friske målinger'], ['styrekanalfejl', 'Styrekanal til inverteren'], ['inverterfejl', 'Inverterstatus'],
        ['netbelastning', 'Høj netbelastning'], ['temperatur', 'Batteritemperatur'], ['lav_soc', 'Batteri under reserve'], ['indstillingsfejl', 'Periode følger ikke planen'],
        ['lader_ikke', 'Netopladning uden ladeeffekt'], ['soc_afvigelse', 'SOC-afvigelse'], ['ikke_givet_tilbage', 'Inverteren ikke givet tilbage'], ['fase_frossen', 'Fasemålingen står stille'], ['selvtjek', 'Batteriet får for lidt strøm']];
      const fv = [1, 2, 3].some(i => (s('text.wattlas_elmaaler_l' + i)?.state || '').includes('.'));  // faseværnet: kun med en valgt elmåler
      if (fv) ALARM.push(['fase_advarsel', 'Faser tæt på grænsen (elmåler)']);
      if (fv || (s('text.wattlas_elmaaler_import')?.state || '').includes('.')) ALARM.push(['elmaaler_fejl', 'Elmåleren svarer ikke']);  // (+ netmålingen)
      if ((s('text.wattlas_batteri_temperatur_entitet')?.state || '').includes('.')) ALARM.push(['batterirum_kold', 'Koldt ved batteriet']);  // 1.1.7: kun med en valgt føler
      const skygge = on('switch.wattlas_skygge') && !on('switch.emhass_har_overtaget');  // i skygge skriver Wattlas intet: en styrekanal, der ikke er klar, er orange
      const al = ALARM.map(([k, n]) => { const e = s('binary_sensor.emhass_ui_' + k), a = e?.state === 'on', gul = a && skygge && k === 'styrekanalfejl';
        return `<li class="${gul ? 'warn' : a ? 'bad' : ''}"><ha-icon icon="${gul ? 'mdi:alert' : a ? 'mdi:alert-circle' : 'mdi:check-circle'}" style="color:${gul ? C.warn : a ? C.err : C.ok}"></ha-icon><div><b>${n}</b>${a ? `<span>${esc(e.attributes.forklaring || '')}</span>` : ''}</div></li>`; }).join('');
      const nAl = ALARM.filter(([k]) => on('binary_sensor.emhass_ui_' + k)).length;
      const chip = (ok, t) => `<span class="pill ${ok ? 'ok' : 'err'}">● ${esc(t)}</span>`;  // teksten kan rumme en entitets tilstand
      const forb = `<div class="chips">${chip(['Deye', 'Solarman', 'SunMate', 'Huawei', 'Growatt', 'ESPHome', 'Sonnen', 'SolaX', 'Sofar', 'Solis', 'SPF'].includes(s('sensor.emhass_maalekilde')?.state), 'Måling: ' + (s('sensor.emhass_maalekilde')?.state || '–') + (s('sensor.emhass_maalekilde')?.attributes?.netmaaler === 'elmåler' ? ' + elmåler' : ''))}${chip(on('binary_sensor.emhass_ui_data_frisk'), 'Målekontrol')}
        ${chip(on('binary_sensor.emhass_styrekanal_ok'), 'Inverterstyring')}${chip(['Frisk', 'Reserve'].includes(s('sensor.emhass_planvalg')?.state), 'Plan: ' + (s('sensor.emhass_planvalg')?.state || '–'))}
        ${chip(['Optimal', 'Optimal (Incumbent)'].includes(s('sensor.optim_status')?.state), 'EMHASS: ' + (s('sensor.optim_status')?.state || '–'))}${chip(on('binary_sensor.wattlas_forbindelse'), 'Inverterforbindelse')}
        ${chip(on('switch.emhass_har_overtaget'), 'Har overtaget')}${chip(on('switch.emhass_opstart_klar'), 'Opstart klar')}</div>`;
      const tog = (id, t, d) => `<div class="set"><div><b>${t}</b><span>${d}</span></div><button class="sw ${on(id) ? 'on' : ''}" data-a="tog" data-v="${id}"><i></i></button></div>`;
      const tj = (tjeneste, t) => `<button class="act" data-a="tj" data-v="${tjeneste}">${t}</button>`;  // Wattlas' egne tjenester (wattlas.…)
      const per = `<table class="tbl"><tbody>
        <tr><td>Drift</td><td>${esc(s('sensor.emhass_ui_drift')?.state || '–')}</td></tr>
        <tr><td>Aktiv periode</td><td>${esc(s('sensor.emhass_ui_aktiv_periode')?.state || '–')} · effekt ${esc(s('sensor.emhass_ui_periode_effekt')?.state || '–')} W · SOC ${esc(s('sensor.emhass_ui_periode_soc')?.state || '–')} %</td></tr>
        <tr><td>Fasestrøm (estimat)</td><td>${[1, 2, 3].map(i => esc(s('sensor.emhass_ui_fase_' + i)?.state || '–')).join(' · ')} A (regulerer ved ${nf(this.n('number.wattlas_fase_graense_a'))} A${this.n('number.wattlas_sikring_a') > 0 ? `, sikring ${nf(this.n('number.wattlas_sikring_a'))} A` : ''})</td></tr>
        <tr><td>Afladegrænse</td><td>${nf(this.n('sensor.emhass_ui_afladegraense_w'))} W</td></tr>
        <tr><td>Netopladning</td><td>${esc(s('switch.wattlas_netladning')?.state || '–')} · ${esc(s('number.wattlas_netladestroem')?.state || '–')} A</td></tr>
        <tr><td>Seneste diagnose</td><td>${esc(s('sensor.emhass_diagnose_seneste')?.state || '–')}</td></tr></tbody></table>`;
      return `<div class="grid g2"><div class="stack">${this.card(`Advarsler · ${nAl ? nAl + ' aktive' : 'alt OK'}`, `<ul class="alarm">${al}</ul>`, {icon: 'mdi:shield-alert-outline'})}
        ${this.card('Seneste beskeder', `<ul class="logl">${bk}</ul>`, {icon: 'mdi:message-text-clock-outline'})}</div>
        <div class="stack">${this.card('Forbindelser og plan', forb, {icon: 'mdi:lan-connect'})}
        ${this.card('Beskeder til telefonen', tog('switch.emhass_ui_push', 'Push til mobilen', 'Advarsler sendes som push-besked til mobilen') + tog('switch.emhass_ui_recovery', 'Besked når det er normalt igen', '') +
          `<div class="set"><div><b>Send også til</b><span>notify.mobile_app_… eller dit eget script.…</span></div><input class="inp" data-set="text|text.wattlas_besked_handling" value="${esc((s('text.wattlas_besked_handling')?.state || '').replace(/^(unknown|unavailable)$/, ''))}" placeholder="notify.mobile_app_din_telefon"></div>` +
          tog('switch.wattlas_ugeforslag', 'Forslag i ugerapporten', 'Højst ét om søndagen, og kun når Wattlas har regnet sig frem til noget, du kan gøre') +
          `<div class="toolbar">${tj('testbesked', 'Send testbesked')}${tj('diagnose', 'Gem diagnose nu')}${tj('planlaeg', 'Beregn ny plan nu')}</div>`, {icon: 'mdi:cellphone-message'})}
        ${this.systemtest()}${this.card('Teknik i styringen', per, {icon: 'mdi:cog-outline'})}</div></div>`;
    }

    // ---------- Anlægstjek (1.1.11). Al tekst udefra gennem esc ----------
    // ---------- HISTORIKKEN (1.1.11): alt, Wattlas har sagt eller lagt mærke til. Hentes igen, når sensoren siger, at der er noget nyt ----------
    async _hisHent(t) {
      this._hisT = t;
      try {
        const r = await this._hass.callWS({type: 'call_service', domain: 'wattlas', service: 'haendelser', service_data: {}, return_response: true});
        this._his = r?.response?.haendelser || []; this._hisFejl = false;
      } catch (e) { this._hisFejl = true; }
      this._last = 0;
      if (!['INPUT', 'SELECT'].includes(this.shadowRoot.activeElement?.tagName)) this._render();
    }
    async _hisRet(handling, id, tekst) {
      const d = {handling, ...(id ? {id} : {}), ...(tekst === undefined ? {} : {tekst})};
      try { await this._hass.callService('wattlas', 'haendelse', d); this._handling(); } catch (e) { alert('Kunne ikke gemmes: ' + (e.message || e)); }
    }
    aiKort() {  // 1.1.11: den valgfri AI. Svaret er regnet efter af Wattlas; AI'ens gæt på årsagen er et valg fra en liste
      const p = (x, s = '') => `<p class="note" style="margin:0 0 8px${s}">${x}</p>`, kort = x => this.card('Spørg AI', x, {icon: 'mdi:robot-outline'});
      if (!this._hass.services?.wattlas?.ai_status) return '';
      if (!(Date.now() - this._aiT < 6e5)) {
        this._aiT = Date.now();
        this._hass.callWS({type: 'call_service', domain: 'wattlas', service: 'ai_status', service_data: {vis: !!this._aiVis}, return_response: true}).then(r => { this._ai = r?.response; }, () => { this._ai = null; })
          .then(() => { this._last = 0; if (!['INPUT', 'SELECT'].includes(this.shadowRoot.activeElement?.tagName)) this._render(); });
      }
      const o = this._ai;
      if (!o) return kort(p(o === null ? 'Kunne ikke hentes. Prøv igen om lidt.' : 'Henter …'));
      if (!o.til) return kort(p('AI er slået fra. Wattlas overvåger anlægget uden. Du kan slå den til under Wattlas → Konfigurer → AI.'));
      const kl = s => { const d = new Date(s); return isNaN(d) ? '–' : `${d.getDate()}/${d.getMonth() + 1} kl. ${String(d.getHours()).padStart(2, '0')}.${String(d.getMinutes()).padStart(2, '0')}`; };
      const A = {information: 'Kan ikke regnes efter', observation: 'Under observation', advarsel: 'Advarsel: Wattlas har regnet det efter'}, s = o.sidst;
      const svar = !s ? p('AI\'en er ikke spurgt endnu.') : s.fejl ? p(`${esc(s.fejl)}${s.t ? ` ${kl(s.t)}.` : ''}${o.fejl > 1 ? ` Det er ${nf(o.fejl)} gange i træk, så der går længere tid, før Wattlas selv spørger igen.` : ''}`)
        : `${s.fund.length ? `<ul class="alarm">${s.fund.map(f => `<li><ha-icon icon="mdi:${f.alvor === 'advarsel' ? 'alert' : 'eye-outline'}" style="color:${f.alvor === 'advarsel' ? C.warn : C.hus}"></ha-icon><div><b>${esc(f.titel)}</b><span>${A[f.alvor] || ''}. ${esc(f.hvorfor)}</span>${f.tekst ? `<span>AI'ens gæt på årsagen: ${esc(f.tekst)}</span>` : ''}</div></li>`).join('')}</ul>`
          : p('AI\'en pegede ikke på noget nyt, der holdt, da Wattlas regnede efter. Det betyder ikke, at alt er i orden.')}${s.forklaring ? p(`AI'ens gæt på årsagen til det, Wattlas allerede har meldt: ${esc(s.forklaring)}`) : ''}${
          s.forkastet ? p(`${nf(s.forkastet)} ting blev smidt væk, fordi Wattlas ikke kunne bekræfte det i målingerne.`) : ''}`;
      const T = {manuel: 'Kun når du trykker', ugentlig: 'Ugentligt', daglig: 'Dagligt', to_daglige: 'To gange dagligt'}, art = {tryk: 'du trykkede', planlagt: 'planlagt', ekstra: 'ekstra, efter en advarsel'};
      const rk = [['AI', esc(o.ai)], ['Spørges', `${T[o.tit] || esc(o.tit)}${o.ekstra ? `, og højst ${nf(o.maks)} ekstra i døgnet ved nye advarsler` : ''}`], s && ['Senest', `${kl(s.t)} (${art[s.art] || ''})`], o.naeste && ['Næste gang', kl(o.naeste)],
        ['Kald', `${nf(o.i_dag)} i dag, ${nf(o.maaned)} denne måned`]].filter(Boolean);
      const sendes = this._aiVis ? `${p(o.tekst ? 'Det ville blive sendt nu (Home Assistant lægger selv en kort indledning og felterne til svaret til):' : 'Henter …', ';margin-top:10px')}${o.tekst ? `<pre style="white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px;margin:0">${esc(o.tekst)}</pre>` : ''}${s?.spoerg ? `<details><summary>Det, der blev sendt ${kl(s.t)}</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px;margin:0">${esc(s.spoerg)}</pre></details>` : ''}` : '';
      return kort(`${svar}<table class="tbl tk"><tbody>${rk.map(([n, v]) => `<tr><td>${n}</td><td>${v}</td></tr>`).join('')}</tbody></table>${o.gemmes ? '' : p('<b>Antallet af kald kunne ikke læses, da Home Assistant startede. Wattlas spørger kun, når du trykker, indtil Home Assistant er genstartet.</b>')}
        ${p('AI\'en kan tage fejl og overse noget. Den kan ikke ændre eller styre noget. Den vælger kun fra lister, og det er Wattlas, der skriver teksterne her. Det, AI\'en skriver med egne ord, vises ikke.', ';margin-top:8px')}
        <div class="toolbar"><button class="act" data-a="spai" ${this._aiV || o.i_gang ? 'disabled' : ''}>${this._aiV || o.i_gang ? "Spørger AI'en …" : 'Spørg AI nu'}</button><button class="act" data-a="aivis">${this._aiVis ? 'Skjul teksten' : 'Vis det, der sendes'}</button></div>${sendes}`);
    }
    overvaages() {  // 1.1.11: hvad overvåges, og hvad kan ikke overvåges og hvorfor. Hentes én gang i timen, mens siden er åben (efter 5 minutter, når der ikke kom noget)
      if (!this._hass.services?.wattlas?.overvaagning) return '';
      if (!(Date.now() - this._ovT < 36e5)) {
        this._ovT = Date.now();
        this._hass.callWS({type: 'call_service', domain: 'wattlas', service: 'overvaagning', service_data: {}, return_response: true}).then(r => { this._ov = r?.response; }, () => { this._ov = null; }).then(() => { if (!this._ov?.maalinger.length) this._ovT -= 33e5; })
          .then(() => { this._last = 0; if (!['INPUT', 'SELECT'].includes(this.shadowRoot.activeElement?.tagName)) this._render(); });
      }
      const o = this._ov, note = x => `<p class="note" style="margin:0 0 8px">${x}</p>`, kort = x => this.card('Hvad overvåges', x, {icon: 'mdi:shield-search'});
      if (!o) return kort(note(o === null ? 'Kunne ikke hentes. Prøv igen om lidt.' : 'Henter …'));
      if (!o.maalinger.length) return kort(note('Wattlas har ikke læst målingerne endnu. Det sker et par minutter efter, at Home Assistant er startet.'));
      const med = o.maalinger.filter(m => !m.grund), uden = o.maalinger.filter(m => m.grund), af = o.regler.filter(r => r.status === 'afvigelse'), mgl = o.regler.filter(r => r.status === 'mangler'), ok = o.regler.filter(r => r.status === 'ok');
      const li = l => `<ul class="alarm">${l.map(([i, c, n, t]) => `<li><ha-icon icon="mdi:${i}" style="color:${c}"></ha-icon><div><b>${esc(n)}</b>${t ? `<span>${esc(t)}</span>` : ''}</div></li>`).join('')}</ul>`;
      const del = (k, n, l) => l.length ? `<details ${this['_ovd' + k] ? 'open' : ''} data-ovd="${k}"><summary>${n} (${nf(l.length)})</summary>${li(l)}</details>` : '';
      return kort(`${af.length ? li(af.map(r => ['alert', C.warn, r.navn, r.tekst])) : note(ok.length ? 'Ingen af Wattlas\' faste regler viser en afvigelse lige nu.' : 'Wattlas er ved at lære, hvad der er normalt hos dig.')}
        ${del('ok', 'Sammenlignet og normalt', ok.map(r => ['check-circle', C.ok, r.navn, '']))}${del('mgl', 'Kan ikke sammenlignes endnu', mgl.map(r => ['help-circle-outline', 'var(--secondary-text-color)', r.navn, r.tekst]))}
        ${del('med', 'Målinger, der læses', med.map(m => ['gauge', 'var(--secondary-text-color)', m.navn, m.entitet]))}${del('uden', 'Målinger, der ikke kan overvåges', uden.map(m => ['gauge-empty', 'var(--secondary-text-color)', m.navn, m.grund]))}
        <p class="note" style="margin:8px 0 0">Wattlas har ${nf(o.dage)} dage at sammenligne med. En fejl, der ses direkte, fx en streng uden spænding, meldes med det samme. Det gradvise kræver flere uger. ${
          o.gemmes ? '' : '<b>Tallene kunne ikke læses, da Home Assistant startede, så de gemmes ikke, før Home Assistant er genstartet.</b> '}Vælg varmepumpe, ekstra enheder og fravalg under Wattlas → Konfigurer → Overvågning.</p>`);
    }
    haendelser(aaben) {
      const st = this.st('sensor.wattlas_haendelser'), note = x => `<p class="note" style="margin:0">${x}</p>`, kort = (n, x) => `<div class="his">${this.card(n, x, {icon: 'mdi:history'})}</div>`;
      if (!st) return '';
      if (this._hisT !== st.attributes.t) this._hisHent(st.attributes.t);
      if (this._hisFejl) return kort('Historik', note('Historikken kunne ikke hentes. Wattlas prøver igen, når der sker noget nyt.'));
      if (!this._his) return kort('Historik', note('Henter …'));
      const kl = s => { const d = new Date(s); return isNaN(d) ? '' : `${d.getDate()}/${d.getMonth() + 1}${d.getFullYear() === new Date().getFullYear() ? '' : ' ' + d.getFullYear()} kl. ${String(d.getHours()).padStart(2, '0')}.${String(d.getMinutes()).padStart(2, '0')}`; };
      const A = {information: ['information', C.hus, 'Information'], observation: ['eye-outline', C.hus, 'Under observation'], advarsel: ['alert', C.warn, 'Advarsel'], fejl: ['alert-circle', C.err, 'Bekræftet driftsfejl']};
      const S = {aktiv: 'Aktiv', overstaaet: 'Overstået', ignoreret: 'Ignoreret'}, K = {beregning: 'Målt direkte', statistik: 'Sammenlignet med det normale', ai: 'Fundet af AI'};
      const f = this._hisF = this._hisF || {status: 'alle', omr: '', alvor: '', dage: ''}, omr = [...new Set(this._his.flatMap(h => [h.omraade, h.enhed]).filter(Boolean))].sort();
      const siden = f.dage ? Date.now() - Number(f.dage) * 864e5 : 0, slut = h => h.perioder[h.perioder.length - 1][1];
      const alle = this._his.filter(h => (f.status === 'alle' || h.status === f.status) && (!f.omr || f.omr === h.omraade || f.omr === h.enhed) && (!f.alvor || f.alvor === h.alvor) && (!slut(h) || new Date(slut(h)) >= siden));
      const gemt = alle.filter(h => h.laest && h.id !== this._hisId), l = this._hisL ? alle : alle.filter(h => !gemt.includes(h)), igang = gemt.filter(h => h.status === 'aktiv').length;  // (læste er foldet væk; den åbne bliver stående, til den lukkes)
      const valg = (k, o) => `<select class="inp" data-his="${k}" aria-label="${o[0][1]}">${o.map(([v, n]) => `<option value="${esc(v)}" ${f[k] === v ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
      const ulaest = this._his.filter(h => !h.laest).length, vis = this._hisN || 10, knap = (h, id, n) => `<button class="act" data-a="hisret" data-v="${h}|${esc(id)}">${n}</button>`;
      const tal = x => typeof x === 'number' ? nf(x, Number.isInteger(x) ? 0 : 1) : esc(x ?? '–');
      const mere = h => { const m = h.maalt, felt = (handling, v, t) => `<input class="inp" maxlength="500" placeholder="${t}" aria-label="${t}" data-hisn="${handling}|${esc(h.id)}" value="${esc(v || '')}">`;
        const sendt = h.beskeder.map(b => `<details><summary>${kl(b.t)} · ${esc(b.titel)}${b.n > 1 ? ` (${nf(b.n)} gange, senest ${kl(b.sidst)})` : ''}</summary><pre>${esc(b.tekst)}</pre></details>`).join('');
        const rk = [m && [esc(m.hvad), `Målt ${tal(m.maalt)} ${esc(m.enhed || '')}, forventet ${tal(m.forventet)} ${esc(m.enhed || '')}`], h.grundlag && ['Grundlag', esc(h.grundlag)], h.goer && ['Det kan du gøre', esc(h.goer)],
          ['Set', h.perioder.slice(-5).map(([a, b]) => b === a ? kl(a) : b ? `${kl(a)} til ${kl(b)}` : `siden ${kl(a)}`).join('<br>') + (h.perioder.length > 5 ? `<br>${nf(h.perioder.length)} gange i alt, første gang ${kl(h.perioder[0][0])}` : '')],
          ['Fundet ved', `${K[h.kilde] || esc(h.kilde)}${h.bekraeftet ? '' : '. Ikke bekræftet af en beregning'}`], h.aarsager.length && ['Mulige årsager', h.aarsager.map(esc).join('<br>')], h.ai?.tekst && ['AI\'ens gæt på årsagen', esc(h.ai.tekst)],
          ['Sendte beskeder', sendt ? sendt + (h.udeladt ? `<span>${nf(h.udeladt)} ældre beskeder er ikke gemt.</span>` : '') : 'Ingen'],
          ['Kendt årsag', felt('aarsag', h.kendt, 'Skriv årsagen, hvis du kender den')], h.fejlagtig && ['Markeret som fejlagtig', felt('fejlagtig', h.fejlagtig.tekst, 'Hvorfor? (valgfrit)')]].filter(Boolean);
        return `<table class="tbl tk"><tbody>${rk.map(([n, v]) => `<tr><td>${n}</td><td>${v}</td></tr>`).join('')}</tbody></table><div class="toolbar">${h.status !== 'overstaaet' && (h.noegle.startsWith('ai_') || h.noegle.startsWith('ov_') && h.maalt?.norm != null) ? knap('med_vilje', h.id, 'Det er med vilje') : ''}${h.status === 'aktiv' && h.noegle === 'emhass_ui_selvtjek' && aaben ? '<button class="act" data-a="tj" data-v="nyt_niveau">Det er mit eget valg</button>' : ''}${
          h.niveau === 'A' || (!h.ignoreret && h.status === 'overstaaet') ? '' : h.ignoreret ? knap('ignorer_ikke', h.id, 'Ignorér ikke mere') : knap('ignorer', h.id, 'Ignorér')}${h.fejlagtig ? knap('fejlagtig_ikke', h.id, 'Den var rigtig nok') : knap('fejlagtig', h.id, 'Markér som fejlagtig')}${h.laest ? knap('ulaest', h.id, 'Markér som ulæst') : ''}</div>`; };
      const rk = l.slice(0, vis).map(h => { const [i, c, n] = A[h.alvor] || A.information, aab = this._hisId === h.id, p = h.perioder[h.perioder.length - 1], en = p[0] === p[1], ok = h.status === 'overstaaet' && !en;  // (en enkelt besked, fx ugerapporten, er ikke noget, der er løst)
        return `<li class="${h.laest ? '' : 'ny'}"><ha-icon icon="mdi:${ok ? 'check-circle' : i}" style="color:${ok ? C.ok : h.status === 'ignoreret' ? 'var(--secondary-text-color)' : c}"></ha-icon><div>
          <button class="hisk" data-a="his" data-v="${esc(h.id)}" aria-expanded="${aab}"><b>${esc(h.titel)}</b><span>${en ? 'Besked' : ok && h.afsluttet_af === 'dig' ? 'Afsluttet af dig' : ok && h.afsluttet_af === 'maales_ikke' ? 'Måles ikke mere' : S[h.status] || ''} · ${n} · ${esc(h.enhed || h.omraade)} · ${p[1] ? kl(p[1]) : 'siden ' + kl(p[0])}${h.perioder.length > 1 ? ` · ${nf(h.perioder.length)} gange` : ''}${h.fejlagtig ? ' · Fejlagtig' : ''}${h.laest ? '' : ' · Ulæst'}</span></button>${aab ? mere(h) : ''}</div></li>`; }).join('');
      return kort(`Historik${ulaest ? ` (${nf(ulaest)} ulæst${ulaest === 1 ? '' : 'e'})` : ''}`, `<div class="toolbar">${this.seg('hisst', [['alle', 'Alle'], ['aktiv', 'Aktive'], ['overstaaet', 'Overståede'], ['ignoreret', 'Ignorerede']], f.status)}
        ${valg('omr', [['', 'Hele anlægget'], ...omr.map(x => [x, x])])}${valg('alvor', [['', 'Al alvor'], ...Object.entries(A).map(([k, x]) => [k, x[2]])])}${valg('dage', [['', 'Hele tiden'], ['7', 'Sidste 7 dage'], ['30', 'Sidste 30 dage'], ['90', 'Sidste 90 dage'], ['365', 'Sidste år']])}</div>
        ${rk ? `<ul class="alarm">${rk}</ul>` : note(gemt.length ? 'Alle hændelser her er læst.' : this._his.length ? 'Ingen hændelser passer til dit valg.' : 'Der er ingen hændelser endnu.')}
        <div class="toolbar" style="margin-top:10px">${l.length > vis ? `<button class="act" data-a="hismere">Vis flere (${nf(l.length - vis)})</button>` : ''}${gemt.length ? `<button class="act" data-a="hislaest" aria-expanded="${!!this._hisL}">${this._hisL ? 'Skjul læste' : `Vis læste (${nf(gemt.length)}${igang ? `, heraf ${nf(igang)} i gang` : ''})`}</button>` : ''}${ulaest ? knap('alle_laest', '', 'Markér alle som læst') : ''}</div>
        ${note(`En hændelse er læst, når du har åbnet den. Aktive bliver i historikken, til de er løst. Overståede gemmes i ${nf(this.n('number.wattlas_historik_maaneder') || 12)} måneder. At ignorere eller markere en hændelse ændrer intet i styringen, og sikkerhedsbeskeder bliver ved med at komme.${st.attributes.gemmes === false ? ' <b>Historikken kunne ikke læses, da Home Assistant startede, så nye hændelser gemmes ikke, før Home Assistant er genstartet.</b>' : ''}`)}`);
    }
    tjek() {  // 1.1.11: Wattlas' seks tjek (hos alle) og – kun med en valgt AI – AI'ens kort (aiKort)
      const st = this.st('sensor.wattlas_anlaegstjek'), a = st?.attributes || {}, u = a.u, f = a.f, fund = a.fund || [], tj = a.tjek || [];
      const ai = this.st('text.wattlas_ai_entitet')?.state || '';
      const dm = s => { const d = pd(s || ''); return isNaN(d) ? '' : `${d.getDate()}/${d.getMonth() + 1}`; };
      const kl = s => { const d = new Date(s); return isNaN(d) ? '' : `${d.getDate()}/${d.getMonth() + 1} kl. ${String(d.getHours()).padStart(2, '0')}.${String(d.getMinutes()).padStart(2, '0')}`; };
      const p = (x, s = '') => `<p class="note" style="margin:0${s}">${x}</p>`, ikon = (i, c) => `<ha-icon icon="mdi:${i}" style="color:${c}"></ha-icon>`;
      // en lavere opladning, der ikke er overstået, nævnes også øverst – aldrig bag et "alt ser normalt ud" (resten: haendelser)
      const td = a.tidligere || [], per = x => x.fra === x.til ? dm(x.til) : `${dm(x.fra)}–${dm(x.til)}`, aaben = td.find(x => x.normale < 2);
      // … og det samme gælder alt andet, der er i gang i historikken. Er den ikke hentet, siges der kun noget om tjekkene
      const igang = (this._his || []).filter(h => h.status === 'aktiv' && h.alvor !== 'information' && !(aaben && h.noegle === 'emhass_ui_selvtjek')), slem = igang.filter(h => h.alvor !== 'observation');
      const alvor = fund.some(x => x.id === 'selvtjek'), mg = tj.some(x => x.status === 'mangler') || (this.st('sensor.wattlas_haendelser') && (!this._his || this._hisFejl));
      const top = alvor ? ['alert-circle', C.err, 'Batteriet får for lidt strøm']
        : slem.length ? [...(slem.some(h => h.alvor === 'fejl') ? ['alert-circle', C.err] : ['alert', C.warn]), slem.length === 1 ? esc(slem[0].titel) : `${slem.length} advarsler er i gang`] : fund.length ? ['information', C.hus, fund.length === 1 ? 'Wattlas har lagt mærke til én ting' : `Wattlas har lagt mærke til ${fund.length} ting`]
        : aaben ? ['progress-check', C.hus, `Lavere opladning end normalt ${per(aaben)}`] : igang.length ? ['eye-outline', C.hus, `Wattlas holder øje med ${igang.length === 1 ? 'én' : igang.length} ting`] : !tj.some(x => x.status === 'ok') ? ['help-circle-outline', 'var(--secondary-text-color)', 'Der er ikke målinger nok endnu'] : mg ? ['check-circle', C.ok, 'Ingen afvigelser i det, der kunne tjekkes'] : ['check-circle', C.ok, 'Alt ser normalt ud'];
      const I = {ok: ['check-circle', C.ok, 'Ingen afvigelser'], fund: ['information', C.hus, 'Se nedenfor'], mangler: ['help-circle-outline', 'var(--secondary-text-color)', ''], uaktuelt: ['minus-circle-outline', 'var(--secondary-text-color)', '']};
      const knap = `<div class="toolbar"><button class="act" data-a="tj" data-v="anlaegstjek">Tjek nu</button></div>`;
      const status = this.card('Anlægstjek', u ? `<ul class="alarm"><li>${ikon(top[0], top[1])}<div><b>${top[2]}</b><span>Senest tjekket ${kl(st.state)}</span></div></li>${tj.map(x => {
        const [i, c, tx] = I[x.status] || I.mangler; return `<li>${ikon(i, c)}<div><b>${esc(x.navn)}</b><span>${x.status === 'mangler' ? 'Ikke tjekket. ' + esc(x.hvorfor.replace(/^Ikke tjekket: (.)/, (_, b) => b.toUpperCase())) : x.status === 'uaktuelt' ? esc(x.hvorfor) : tx}</span></div></li>`; }).join('')}</ul>${knap}`
        : p('Intet er tjekket endnu. Wattlas tjekker hver morgen kl. 08.20.') + knap, {icon: 'mdi:clipboard-check-outline'});
      const liste = fund.length ? this.card('Det har Wattlas lagt mærke til', `<ul class="alarm">${fund.map(x => `<li class="${x.id === 'selvtjek' ? 'bad' : ''}">${x.id === 'selvtjek' ? ikon('alert-circle', C.err) : ikon('information', C.hus)}<div><b>${esc(x.titel)}</b>
        <span>${esc(x.tekst)}</span><span><b>Det kan du gøre:</b> ${esc(x.goer)}${x.id === 'selvtjek' && aaben ? ' Har du selv valgt det lavere niveau, så tryk <i>Det er mit eget valg</i> under Historik.' : ''}</span></div></li>`).join('')}</ul>`, {icon: 'mdi:calculator-variant-outline'}) : '';
      const foer = this.haendelser(aaben);
      const spoerg = ai.startsWith('ai_task.') ? this.aiKort() : '';
      const om = this.card('Sådan virker det', p(`Wattlas regner selv på dit anlæg. Siden ændrer intet. Historik samler alt, Wattlas har meldt eller lagt mærke til. Fejl, du skal gøre noget ved, kommer som Wattlas' almindelige advarsler.${
        ai.startsWith('ai_task.') ? '' : '<br><br>Du kan også lade en AI læse målingerne og pege på noget, Wattlas ikke har en regel for. Det er valgfrit. Vælg den under Wattlas → Konfigurer → AI.'}`), {icon: 'mdi:information-outline'});
      const graf = '<div class="card graf"><div class="graf-host note">Henter grafen …</div></div>';
      if (!u) return `<div class="grid g2"><div class="stack">${status}</div><div class="stack">${spoerg}${om}</div></div><div class="stack">${foer}${this.overvaages()}</div>${graf}`;
      const v = (s, k, e, dec) => s && s.dage && typeof s[k] === 'number' ? `${nf(s[k], dec)} ${e}` : '–';
      const rk = [['Sparet', 'sparet', 'kr.', 0], ['Betalt for strøm', 'koeb', 'kr.', 0], ['Pris pr. købt kWh', 'kr_kwh', 'kr.', 2], ['Købt', 'ind', 'kWh', 0], ['Solgt', 'ud', 'kWh', 0], ...(this.harSol() || u.pv > 1 ? [['Sol', 'pv', 'kWh', 0]] : []),
        ['Husets forbrug', 'last', 'kWh', 0], ...[['Heraf elbil', 'bil'], ['Heraf fleksible forbrugere', 'andre']].filter(([, k]) => k in u).map(x => [...x, 'kWh', 0]), ['Ladet i batteriet', 'bat', 'kWh', 0], ['Brugt fra batteriet', 'afl', 'kWh', 0]];
      const tal = `<table class="tbl"><thead><tr><th></th><th>${dm(a.fra)}–${dm(a.til)}</th><th>Ugen før</th></tr></thead><tbody>${rk.map(([n, k, e, d]) =>
        `<tr><td>${n}</td><td>${v(u, k, e, d)}</td><td>${v(f, k, e, d)}</td></tr>`).join('')}</tbody></table>${u.dage < 7 || (f && f.dage < 7) ? `<p class="note">Målte dage: ${nf(u.dage)} og ${nf(f?.dage || 0)} af 7.</p>` : ''}`;
      return `<div class="grid g2"><div class="stack">${status}${liste}</div><div class="stack">${spoerg}${this.card('Ugens tal', tal, {icon: 'mdi:table'})}${om}</div></div><div class="stack">${foer}${this.overvaages()}</div>${graf}`;
    }

    // ---------- TEKNIK, SonnenBatterie: batteriets egne tal (idé: hornbech, PR #3) ----------
    teknikSonnen() {
      const st = this.st('sensor.min_sonnen_status'), a = (st && st.attributes) || {}, kf = this.st('sensor.min_sonnen_konfiguration');
      const tal = (x, dec = 0, u = '') => { const v = parseFloat(x); return isNaN(v) ? '–' : `${nf(v, dec)}<small> ${u}</small>`; };
      const ent = (e, dec = 0) => { const s = this.st(e); return s ? tal(s.state, dec, esc(s.attributes.unit_of_measurement || '')) : '–'; };
      const MODE = {1: 'manuel – Wattlas lader fra nettet', 2: 'selvforbrug', 6: 'backup', 10: 'tidsplan'};
      const mode = x => { const m = parseInt(x, 10); return isNaN(m) ? '–' : `${m} · ${esc(MODE[m] || 'anden')}`; };
      const vok = e => { const x = parseFloat(this.st(e)?.state); return isNaN(x) ? '' : x < 207 || x > 253 ? 'bad' : x < 216 || x > 244 ? 'warn' : 'ok'; };
      const kv = rows => `<table class="tbl tk"><tbody>${rows.map(([l, v]) => `<tr><td>${l}</td><td>${v}</td></tr>`).join('')}</tbody></table>`;
      const pac = parseFloat(a.Pac_total_W), net = parseFloat(a.GridFeedIn_W);
      const fase = `<table class="tbl tk"><thead><tr><th>Huset (bag batteriet)</th><th>L1</th><th>L2</th><th>L3</th></tr></thead><tbody>
        <tr><td>Spænding</td>${[1, 2, 3].map(i => `<td class="${vok('sensor.min_sonnen_maaler_v_l' + i)}">${ent('sensor.min_sonnen_maaler_v_l' + i, 1)}</td>`).join('')}</tr>
        <tr><td>Effekt</td>${[1, 2, 3].map(i => `<td>${ent('sensor.min_sonnen_maaler_w_l' + i)}</td>`).join('')}</tr></tbody></table>
        <p class="note">Batteriets egen forbrugsmåler: husets forbrug pr. fase uden batteriets eget træk. Spænding: grøn 216–244 V, orange inden for ±10 %, rød udenfor.</p>`;
      const husket = (this.st('number.wattlas_sonnen_egen_driftstilstand') || this.st('input_number.wattlas_sonnen_egen_driftstilstand'))?.state,  // (fase 7: integrationens – før genstarten den gamle hjælper)
        overtaget = (this.st('switch.wattlas_sonnen_fjern_styret') || this.st('input_boolean.wattlas_sonnen_fjern_styret'))?.state === 'on';
      return `<div class="grid g2">
        ${this.card('SonnenBatterie', kv([['Ladeniveau', tal(a.USOC, 0, '%')], ['Batterispænding', tal(a.Ubat, 1, 'V')],
          ['Batteri', isNaN(pac) ? '–' : `${tal(Math.abs(pac), 0, 'W')} ${pac < 0 ? 'lader' : pac > 0 ? 'aflader' : 'hviler'}`],
          ['Temperatur (batteri / inverter)', `${ent('sensor.min_sonnen_batteri_temperatur', 1)} / ${ent('sensor.min_sonnen_inverter_temperatur', 1)}`],
          ['Sol / huset', `${tal(a.Production_W, 0, 'W')} / ${tal(a.Consumption_W, 0, 'W')}`],
          ['Nettet', isNaN(net) ? '–' : `${tal(Math.abs(net), 0, 'W')} ${net < 0 ? 'købt' : net > 0 ? 'solgt' : ''}`],
          ['Netspænding', tal(a.Uac, 1, 'V')], ['Systemstatus', esc(a.SystemStatus ?? '–')]]), {icon: 'mdi:home-battery'})}
        ${this.card('Driftstilstand', kv([['Nu', mode(a.OperatingMode)], ['Din egen (husket)', overtaget ? mode(husket) : 'Wattlas har ikke overtaget'],
          ['Batteriets egen buffer (EM_USOC)', tal(kf?.attributes?.EM_USOC, 0, '%')], ['Wattlas\' reserve', tal(this.n('number.wattlas_reserve'), 0, '%')],
          ['Inverterens maks. effekt', kf ? tal(kf.state, 0, 'W') : '–'],
          ['Maks. lade-/afladestrøm', `${ent('sensor.wattlas_maks_ladestroem')} / ${ent('sensor.wattlas_maks_afladestroem')}`],
          ['Netladning', `${esc(this.st('switch.wattlas_netladning')?.state || '–')} · ${ent('number.wattlas_netladestroem')}`]])
          + `<p class="note">Står batteriets egen buffer over Wattlas' reserve, holder batteriet selv igen dér.</p>`, {icon: 'mdi:state-machine'})}
        </div>${this.card('Husets faser', fase, {icon: 'mdi:home-lightning-bolt'})}`;
    }

    // ---------- TEKNIK (til nørden og elektrikeren) ----------
    teknik() {
      if (this.st('sensor.min_sonnen_status')) return this.teknikSonnen();  // Sonnen har ingen af Deyes entiteter
      const d = (n, pre = this._cfg?.inverter_prefix || 'min_inverter_') => { for (const dom of ['sensor', 'number', 'select', 'switch', 'binary_sensor']) { const e = this.st(`${dom}.${pre}${n}`); if (e) return e; } return null; };
      const val = (n, dec = 1, pre) => { const e = d(n, pre); if (!e) return '–'; const x = parseFloat(e.state); const u = e.attributes.unit_of_measurement || '';
        return isNaN(x) ? esc(e.state) : `${nf(x, Math.abs(x) >= 100 ? 0 : dec)}<small> ${esc(u)}</small>`; };
      const vok = n => { const x = parseFloat(d(n)?.state); return isNaN(x) ? '' : x < 207 || x > 253 ? 'bad' : x < 216 || x > 244 ? 'warn' : 'ok'; };
      const fase = (titel, rows) => `<table class="tbl tk"><thead><tr><th>${titel}</th><th>L1</th><th>L2</th><th>L3</th><th>Σ / øvrigt</th></tr></thead><tbody>${rows.map(([l, f, sum]) =>
        `<tr><td>${l}</td>${[1, 2, 3].map(i => `<td class="${l === 'Spænding' ? vok(f(i)) : ''}">${val(f(i))}</td>`).join('')}<td>${sum ? val(sum) : ''}</td></tr>`).join('')}</tbody></table>`;
      const pv = [1, 2].map(i => { const P = parseFloat(d(`pv${i}_power`)?.state), U = parseFloat(d(`pv${i}_voltage`)?.state), I = parseFloat(d(`pv${i}_current`)?.state);
        return `<div class="mppt"><div class="mh">MPPT ${i}</div><div class="mv">${val(`pv${i}_power`, 0)}</div><div class="ms"><span>${val(`pv${i}_voltage`)}</span><span>${val(`pv${i}_current`, 2)}</span></div>
          <div class="note">U × I = ${isNaN(U * I) ? '–' : nf(U * I)} W</div></div>`; }).join('');
      const kv = rows => `<table class="tbl tk"><tbody>${rows.map(([l, n, dec]) => `<tr><td>${l}</td><td>${typeof n === 'function' ? n() : val(n, dec)}</td></tr>`).join('')}</tbody></table>`;
      const I2 = this._cfg?.inverter2_prefix, R = (this._cfg?.inverter2_relae || '').split('.')[1] || '', v2 = (n, dec = 1) => val(n, dec, I2),
        rel = id => R ? this.st('switch.' + R + id) || this.st('binary_sensor.' + R + id) : null;
      const pv2 = [1, 2].map(i => `<div class="mppt"><div class="mh">MPPT ${i}</div><div class="mv">${v2(`pv${i}_power`, 0)}</div><div class="ms"><span>${v2(`pv${i}_voltage`)}</span><span>${v2(`pv${i}_current`, 2)}</span></div></div>`).join('');
      const fejl = ['overheating', 'overpowering', 'overvoltage', 'overcurrent'].filter(k => rel('_' + k)?.state === 'on');
      const c2 = d('connection', I2)?.state, a2 = d('output_ac_power', I2)?.state;
      const vaek2 = c2 ? c2 !== 'on' : (!a2 || ['unavailable', 'unknown'].includes(a2));
      const solNu = parseFloat(d('pv_power')?.state) || 0; // producerer hovedinverteren, er det ikke nat
      const relae2 = rel('') ? `<p class="note">Relæ: ${esc(rel('').state)}${fejl.length ? ` · <b style="color:${C.err}">${fejl.join(', ')}</b>` : ''}</p>` : '';
      const ukendt2 = c2 === undefined && a2 === undefined;  // ingen af inverterens egne entiteter findes: forkert valgt, ikke "svarer ikke"
      const inv2 = ukendt2 ? `<div class="sover"><ha-icon icon="mdi:help-circle-outline"></ha-icon><div><b>Ingen målinger fundet</b><span>Wattlas kan ikke finde inverter 2's egne målinger. Vælg en af dens sensorer under Konfigurer → Inverter 2.</span></div></div>${relae2}`
        : vaek2 ? (solNu > 300
        ? `<div class="sover warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><div><b>Svarer ikke</b><span>Der er sol på hovedanlægget (${nf(solNu / 1000, 1)} kW), men inverter 2 svarer ikke. Tjek forbindelsen eller relæet.</span></div></div>${relae2}`
        : `<div class="sover"><ha-icon icon="mdi:weather-night"></ha-icon><div><b>Sover – for lidt lys</b><span>Inverteren slukker sig selv, når solen ikke giver nok strøm, og vågner igen af sig selv.</span></div></div>${relae2}`)
        : `<div class="mppts">${pv2}<div class="mppt"><div class="mh">AC ud</div><div class="mv">${v2('output_ac_power', 0)}</div><div class="ms"><span>i dag ${v2('today_production')}</span></div></div></div>
        <table class="tbl tk"><thead><tr><th>Net</th><th>L1</th><th>L2</th><th>L3</th><th>Øvrigt</th></tr></thead><tbody>
        <tr><td>Spænding</td>${[1, 2, 3].map(i => `<td>${v2(`grid_l${i}_voltage`)}</td>`).join('')}<td>${v2('grid_frequency', 2)}</td></tr>
        <tr><td>Strøm</td>${[1, 2, 3].map(i => `<td>${v2(`grid_l${i}_current`, 2)}</td>`).join('')}<td>${v2('output_apparent_power', 0)}</td></tr>
        <tr><td>Linjespænding</td><td>${v2('grid_l12_voltage')}</td><td>${v2('grid_l23_voltage')}</td><td>${v2('grid_l31_voltage')}</td><td>L1-L2 · L2-L3 · L3-L1</td></tr></tbody></table>
        ${kv([['Model / status', () => `${esc(d('device', I2)?.state || '–')} · ${esc(d('device_state', I2)?.state || '–')}`], ['DC-indgang / AC-udgang', () => `${v2('input_power', 0)} / ${v2('output_ac_power', 0)}`],
          ['Temperatur (inverter / DC)', () => `${v2('temperature')} / ${v2('dc_temperature')}`], ['Alarm / fejl', () => `${esc(d('device_alarm', I2)?.state || '–')} / ${esc(d('device_fault', I2)?.state || '–')}`],
          ['Produceret i dag / i alt', () => `${v2('today_production')} / ${v2('total_production', 0)}`], ['Forbindelse', () => esc(d('connection', I2)?.state || '–')],
          ['Relæ (tænd/sluk)', () => !R ? '–' : `${esc(rel('')?.state || '–')} · ${val('effekt', 0, R + '_')}${fejl.length ? ` · <b style="color:${C.err}">${fejl.join(', ')}</b>` : ' · ingen beskyttelsesfejl'}`]])}
        <p class="note">Sidder inverter 2 på hybrid-inverterens GEN-port, måles den også som "mikroinverter" – tallene kan afvige ved lav effekt.</p>`;
      const prog = `<table class="tbl tk"><thead><tr><th>Program</th><th>Effekt</th><th>SOC</th><th>Spænding</th><th>Netladning</th></tr></thead><tbody>${[1, 2, 3, 4, 5, 6].map(i =>
        `<tr><td>${i}</td><td>${val(`program_${i}_power`, 0)}</td><td>${val(`program_${i}_soc`, 0)}</td><td>${val(`program_${i}_voltage`)}</td><td>${esc(d(`program_${i}_charging`)?.state || '–')}</td></tr>`).join('')}</tbody></table>`;
      return `<div class="grid g2">
        ${this.card(`Inverter 1 · ${esc(this._cfg?.inverter_navn || 'hybrid-inverter')} – strenge`, `<div class="mppts">${pv}<div class="mppt"><div class="mh">GEN-port / mikroinverter</div><div class="mv">${val('microinverter_power', 0)}</div>
          <div class="ms"><span>i dag ${val('microinverter_energy_today')}</span></div></div></div>
        <table class="tbl tk"><thead><tr><th>Udgang</th><th>L1</th><th>L2</th><th>L3</th><th>Øvrigt</th></tr></thead><tbody>
        <tr><td>Spænding</td>${[1, 2, 3].map(i => `<td class="${vok(`output_l${i}_voltage`)}">${val(`output_l${i}_voltage`)}</td>`).join('')}<td>${val('output_frequency', 2)}</td></tr>
        <tr><td>Strøm</td>${[1, 2, 3].map(i => `<td>${val(`output_l${i}_current`, 2)}</td>`).join('')}<td></td></tr>
        <tr><td>Effekt</td>${[1, 2, 3].map(i => `<td>${val(`output_l${i}_power`, 0)}</td>`).join('')}<td>${val('power', 0)}</td></tr></tbody></table>
        ${kv([['Model / status', () => `${esc(d('device')?.state || '–')} · ${esc(d('device_state')?.state || '–')}`], ['DC-indgang (PV) / AC-udgang', () => `${val('pv_power', 0)} / ${val('power', 0)}`],
          ['Temperatur (AC / DC)', () => `${val('temperature')} / ${val('dc_temperature')}`], ['Alarm / fejl', () => `${esc(d('device_alarm')?.state || '–')} / ${esc(d('device_fault')?.state || '–')}`],
          ['Relæ', 'device_relay'], ['Tab nu / i dag', () => `${val('power_losses', 0)} / ${val('today_losses')}`],
          ['Produceret i dag / i alt', () => `${val('today_production')} / ${val('total_production', 0)}`], ['Forbindelse', () => `${esc(d('connection')?.state || '–')} · opdateres hvert ${val('update_interval', 1)}`],
          ['Arbejdstilstand', () => `${esc(d('work_mode')?.state || '–')} · ${esc(d('energy_pattern')?.state || '–')}`]])}`, {icon: 'mdi:solar-panel'})}
        ${I2 ? this.card(`Inverter 2 · ${esc(this._cfg?.inverter2_navn || 'streng-inverter')}`, inv2, {icon: 'mdi:solar-panel-large'}) : ''}
        </div>
        ${this.card('Elnet (eksterne CT – målerpunktet)', fase('Net', [['Spænding', i => `grid_l${i}_voltage`, 'grid_frequency'], ['Strøm', i => `external_ct${i}_current`], ['Effekt', i => `external_ct${i}_power`, 'external_power']])
          + `<p class="note">Spænding: grøn 216–244 V, orange ellers inden for ±10 % (207–253 V), rød udenfor.</p>`, {icon: 'mdi:transmission-tower'})}
        ${this.card('Interne CT', fase('Intern CT', [['Strøm', i => `internal_ct${i}_current`], ['Effekt', i => `internal_ct${i}_power`, 'internal_power']]), {icon: 'mdi:sine-wave'})}
        ${this.card('Husets last', fase('Last', [['Spænding', i => `load_l${i}_voltage`, 'load_frequency'], ['Effekt', i => `load_l${i}_power`, 'load_power'], ['UPS-last', i => `load_ups_l${i}_power`, 'load_ups_power'], ['Mikroinverter', i => `microinverter_l${i}_power`, 'microinverter_power']]), {icon: 'mdi:home-lightning-bolt'})}
        <div class="grid g2">
        ${this.card('Batteri', kv([['Ladeniveau', 'battery', 0], ['Tilstand', 'battery_state'], ['Spænding', 'battery_voltage', 2], ['Strøm', 'battery_current', 1], ['Effekt', 'battery_power', 0],
          ['Temperatur', 'battery_temperature'], ['Sundhed (SOH)', 'battery_soh'], ['Kapacitet', 'battery_capacity'], ['Cykler i dag / i alt', () => `${val('today_battery_life_cycles', 2)} / ${val('total_battery_life_cycles', 0)}`],
          ['Ladet / afladet i dag', () => `${val('today_battery_charge')} / ${val('today_battery_discharge')}`], ['BMS', 'battery_bms_type'], ['Alarm / fejl', () => `${esc(d('battery_alarm')?.state || '–')} / ${esc(d('battery_fault')?.state || '–')}`]]), {icon: 'mdi:battery-high'})}
        ${this.card('Indstillinger (kun aflæsning)', kv([['Maks. lade-/afladestrøm', () => `${val('battery_max_charging_current', 0)} / ${val('battery_max_discharging_current', 0)}`],
          ['Netladestrøm', 'battery_grid_charging_current', 0], ['Shutdown / restart / lav SOC', () => `${val('battery_shutdown_soc', 0)} / ${val('battery_restart_soc', 0)} / ${val('battery_low_soc', 0)}`],
          ['Shutdown / lav spænding', () => `${val('battery_shutdown_voltage')} / ${val('battery_low_voltage')}`], ['Float / absorption', () => `${val('battery_float')} / ${val('battery_absorption')}`],
          ['Nulexport-effekt', 'zero_export_power', 0], ['Maks. import / eksport', () => `${val('grid_max_import_power', 0)} / ${val('grid_max_export_power', 0)}`],
          ['Peak shaving net', () => `${esc(d('grid_peak_shaving')?.state || '–')} · ${val('grid_peak_shaving', 0)}`], ['Netbeskyttelse høj spænding / frekvens', () => `${val('grid_voltage_protection_high')} · ${val('grid_frequency_protection_low')}–${val('grid_frequency_protection_high')}`]]), {icon: 'mdi:tune'})}
        </div>
        ${this.card('Tidsprogrammer i inverteren (Wattlas skriver dem løbende)', prog, {icon: 'mdi:timetable'})}`;
    }

    // ---------- STYRING (tilsidesættelser + indstillinger) ----------
    ovBanner() {
      const s = this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv'), m = s?.attributes?.tilstand, til = new Date(s?.attributes?.til || 0);
      const min = Math.max(0, Math.round((til - Date.now()) / 60000));
      const navn = esc({lad: `Lader fra elnettet til ${s?.attributes?.lad_til} %`, ingen_netladning: 'Ingen netopladning', gem: 'Batteriet gemmes (ingen afladning)', brug: 'Batteriet forsyner huset', saelg: `Sælg fra batteriet ned til ${Math.max(s?.attributes?.lad_til, this.bsReserve())} %`}[m] || m || '');
      return `<div class="ovb"><ha-icon icon="mdi:hand-back-right"></ha-icon><div><b>Manuel tilsidesættelse: ${navn}</b><span>Udløber kl. ${String(til.getHours()).padStart(2, '0')}:${String(til.getMinutes()).padStart(2, '0')} (om ${min >= 60 ? Math.floor(min / 60) + ' t ' : ''}${min % 60} min) – derefter følger Wattlas planen igen.${m === 'saelg' ? (this.bsOk() ? ' Der sælges kun, når salgsprisen er positiv – alle grænser gælder.' : ` <b>Gælder ikke: ${this.bsHvorfor()}</b> – Wattlas følger planen.`) : ''}</span></div><button data-a="ts" data-v="ingen">Stop nu</button></div>`;
    }
    bilBanner() {
      const w = Number(this.st('sensor.wattlas_elbil_effekt')?.state), kw = w > 0 ? ` (${nf(w / 1000, 1)} kW)` : '';
      const on = e => this.st(e)?.state === 'on', brug = (on('binary_sensor.wattlas_tilsidesaettelse_aktiv') ? this.st('select.wattlas_tilsidesaettelse') : this.st('sensor.wattlas_aktiv_regel'))?.state === 'brug';
      return !on('binary_sensor.wattlas_elbil_hold') || !on('switch.emhass_har_overtaget') || !on('switch.emhass_plan_gyldig') || brug ? '' : `<div class="ovb"><ha-icon icon="mdi:car-electric"></ha-icon><div><b>Elbilen lader${kw}: batteriet lader ikke bilen</b><span>Bilens strøm købes fra nettet. Batteriet må stadig lades. Holdet slippes 5 min. efter, at bilen er færdig.</span></div></div>`;
    }
    ferieBanner() {
      const fe = this.st('binary_sensor.wattlas_ferie'), st = this.st('binary_sensor.wattlas_storm');
      // husets tid, også når appen ses fra en anden tidszone (fx på ferie)
      const kl = ts => { const d = new Date(ts); if (isNaN(d)) return '';
        const f = Object.fromEntries(new Intl.DateTimeFormat('da-DK', {timeZone: this._hass?.config?.time_zone, day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(d).map(x => [x.type, x.value]));
        return `${f.day}/${f.month} kl. ${f.hour}:${f.minute}`; };
      let h = '';
      if (st?.state === 'on') h += `<div class="ovb"><ha-icon icon="mdi:weather-windy"></ha-icon><div><b>${this.st('switch.emhass_har_overtaget')?.state !== 'on' ? 'Stormvarsel – Wattlas styrer ikke batteriet lige nu' : this.ovGaelder() ? 'Stormvarsel – din manuelle tilsidesættelse går forud (stop den, hvis batteriet skal fyldes)' : 'Stormvarsel: batteriet fyldes og holdes over 80 %'}</b><span>${esc(st.attributes.tekst || '')}${st.attributes.til ? ' · til ' + kl(st.attributes.til) : ''}</span></div></div>`;
      if (fe?.state === 'on') h += `<div class="ovb" style="border-color:${C.cyan};background:rgba(34,211,238,.1)"><ha-icon icon="mdi:palm-tree" style="color:${C.cyan}"></ha-icon><div><b>${fe.attributes.ingen_hjemme ? 'Ingen hjemme' : 'Ferie'}: planen regner kun med husets standby-forbrug</b><span>${fe.attributes.til_ts && !fe.attributes.ingen_hjemme ? 'Normalt forbrug igen fra ' + kl(fe.attributes.til_ts * 1000) + ' – så batteriet er klar, når I kommer hjem' : 'Normalt igen, så snart den første kommer hjem'}</span></div></div>`;
      return h;
    }
    ferieStorm() {
      const s = id => this.st(id), on = id => s(id)?.state === 'on';
      if (!s('switch.wattlas_ferie') || !s('switch.wattlas_storm')) return '<div></div>';
      if (!this.avanceret() && !['switch.wattlas_ferie', 'switch.wattlas_ingen_hjemme', 'switch.wattlas_storm'].some(on) && !(parseFloat(s('number.wattlas_sol_forsigtig')?.state) > 0)) return '<div></div>';
      const dt = id => { const v = s(id)?.state || '', d = /T.*([+-]\d\d:\d\d|Z)$/.test(v) ? new Date(v) : null;  // datetime-entitet: UTC → lokal tid
        // husets tid, som banneret – HA læser det gemte tal som husets tid, også når appen ses fra en anden tidszone (audit 4/12 E5)
        return d && !isNaN(d) ? d.toLocaleString('sv-SE', {timeZone: this._hass?.config?.time_zone}).slice(0, 16).replace(' ', 'T') : v.slice(0, 16).replace(' ', 'T'); };
      const tog = (id, t, d) => `<div class="set"><div><b>${t}</b><span>${d}</span></div><button class="sw ${on(id) ? 'on' : ''}" data-a="tog" data-v="${id}"><i></i></button></div>`;
      const fra = new Date(dt('datetime.wattlas_ferie_fra')), til = new Date(dt('datetime.wattlas_ferie_til')), st = s('binary_sensor.wattlas_storm');
      const solcast = (s('text.wattlas_solcast_entiteter')?.state || '').replace(/^(unknown|unavailable)$/, '').trim(), fv = parseFloat(s('number.wattlas_sol_forsigtig')?.state) || 0;
      return this.card('Ferie og storm', `
        ${tog('switch.wattlas_ferie', 'Ferie', 'I perioden regner planen kun med det, huset bruger af sig selv (køleskab, standby, varmepumpe). Fra hjemkomsten regnes der normalt igen, så batteriet er klar, når I kommer hjem')}
        ${on('switch.wattlas_ferie') ? `<div class="set"><div><b>Fra</b></div><input class="inp" type="datetime-local" data-set="dt|datetime.wattlas_ferie_fra" value="${dt('datetime.wattlas_ferie_fra')}"></div>
        <div class="set"><div><b>Hjem igen</b>${fra >= til ? '<span style="color:#fb7185">skal være efter Fra – ellers regnes der normalt</span>' : ''}</div><input class="inp" type="datetime-local" data-set="dt|datetime.wattlas_ferie_til" value="${dt('datetime.wattlas_ferie_til')}"></div>` : ''}
        ${tog('switch.wattlas_ingen_hjemme', 'Når alle er væk et døgn', 'Regn med standby, når alle personer i Home Assistant har været væk i 24 timer – til den første kommer hjem')}
        ${tog('switch.wattlas_storm', 'Stormvarsel', `Ved et orange eller rødt varsel om storm eller torden (Meteoalarm) eller vindstød over 25 m/s i vejrudsigten fyldes batteriet i de billigste timer og holdes over 80 %${st?.state === 'on' ? ' · <b>aktiv nu</b>: ' + esc(st.attributes.tekst || '') : ''}`)}
        ${solcast ? `<div class="set"><div><b>Forsigtig solprognose</b><span>regn med mindre sol, når Solcast er usikker (0 % = Solcasts eget bud)</span></div><div class="stp"><button data-a="num" data-v="number.wattlas_sol_forsigtig|-10">−</button><em>${nf(fv)} %</em><button data-a="num" data-v="number.wattlas_sol_forsigtig|10">+</button></div></div>` : ''}`, {icon: 'mdi:palm-tree'});
    }
    async _tilsidesaet(v) {
      const nu = new Date(), midnat = Math.max(15, Math.round((new Date(nu.getFullYear(), nu.getMonth(), nu.getDate() + 1) - nu) / 60000));
      const minutter = this._dur === 'midnat' ? midnat : Number(this._dur);
      const ssoc = Math.max(this._ssoc, this.bsReserve());
      const tekst = {lad: `Lad batteriet fra elnettet til ${this._tsoc} % de næste ${minutter} min?`, brug: `Lad batteriet forsyne huset de næste ${minutter} min, uanset planen?`,
        saelg: `Sælg strøm fra batteriet til elnettet ned til ${ssoc} % de næste ${minutter} min? Der sælges kun, når salgsprisen er positiv, med højst afladegrænsen – og alle Wattlas' grænser gælder stadig.`}[v];
      if (tekst && !confirm(tekst)) return;
      this._handling();  // (tjenesten svarer først efter reguleringen, et par sekunder – tilstanden skifter før)
      // efter svaret (op til ca. 15 s) kun vinduet igen – intet felt slippes: brugeren kan være i gang med at skrive i et andet (review 1.1.2 fund 5)
      try { await this._hass.callService('wattlas', 'tilsidesaet', {tilstand: v, minutter, soc: v === 'saelg' ? ssoc : this._tsoc}); this._log = null; this._frisk = Date.now() + 5000; this._last = 0; }
      catch (e) { alert('Kunne ikke sætte tilsidesættelse: ' + (e.message || e)); }
    }
    async _logbog(felt, ids, vaelg, n) {  // logbogens seneste 7 dage, nyeste først (uden logbog: tom liste)
      this[felt] = [];
      try {
        const r = await this._hass.callWS({type: 'logbook/get_events', start_time: new Date(Date.now() - 7 * 864e5).toISOString(), entity_ids: ids});
        this[felt] = (r || []).filter(vaelg).reverse().slice(0, n);
      } catch (e) { this[felt] = []; }
      this._last = 0; this._render();
    }
    styring() {
      if (this._log === null) this._logbog('_log', ['select.wattlas_tilsidesaettelse', 'input_select.wattlas_tilsidesaettelse'], e => e.message, 8);
      const on = this.st('switch.emhass_styring_aktiv')?.state === 'on', mode = this.st('sensor.emhass_planvalg')?.state;
      const skygge = this.st('switch.wattlas_skygge')?.state === 'on', ville = this.st('sensor.wattlas_skygge')?.state;
      const pb = this.n('number.emhass_plan_batteri_w') || 0, pn = this.n('number.emhass_plan_net_w') || 0, ps = this.n('number.emhass_plan_soc');
      const handling = !on ? (this.st('switch.emhass_har_overtaget')?.state === 'on' || this.st('switch.wattlas_batterisalg_aktiv')?.state === 'on'
        ? 'Styringen er slukket – inverteren er ikke givet tilbage endnu (se Overvågning)' : 'Styringen er slukket – inverteren kører selvforbrug') : this.st('switch.wattlas_batterisalg_aktiv')?.state === 'on' ? `Sælger fra batteriet til elnettet (${esc(this.bsNavn())}) mod ${nf(ps)} %` : pb < -150 ? (pn > 150 ? 'Lader batteriet fra elnettet' : this.harSol() ? 'Lader batteriet fra solen' : 'Lader batteriet') + ` mod ${nf(ps)} %` : pb > 150 ? `Batteriet forsyner huset (${nf(pb / 1000, 1)} kW)` : 'Batteriet hviler';
      const ov = this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv')?.state === 'on', aktivMode = ov ? this.st('binary_sensor.wattlas_tilsidesaettelse_aktiv').attributes.tilstand : 'ingen';
      const salgStop = this.st('binary_sensor.wattlas_solsalg_stoppet')?.state === 'on';
      const knap = (k, ic, c, t, d) => `<div class="ovc ${aktivMode === k ? 'on' : ''}" style="--c:${c}"><div class="ovh"><ha-icon icon="${ic}"></ha-icon><b>${t}</b></div><p>${d}</p>
        <button data-a="ts" data-v="${aktivMode === k ? 'ingen' : k}">${aktivMode === k ? 'Stop' : 'Start'}</button></div>`;
      const num = (id, t, u, step, d) => { const s = this.st(id); let v = s ? parseFloat(s.state) : null;
        if (id === 'number.wattlas_maks_soc' && v !== null) v = v === 0 ? 100 : Math.max(50, v);  // (audit 7/12: som planen bruger den – bestilling.maks_soc)
        return `<div class="set"><div><b>${t}</b><span>${d}</span></div><div class="stp"><button data-a="num" data-v="${id}|-${step}">−</button><em>${v === null ? '–' : id.endsWith('maks_netimport_w') ? nf(v / 1000, 1) + ' kW · ' + nf(v / 690) + ' A' : nf(v, step < 1 ? 2 : (step < 1 ? 1 : 0)) + ' ' + u}</em><button data-a="num" data-v="${id}|${step}">+</button></div></div>`; };
      const tog = (id, t, d) => { const s = this.st(id)?.state === 'on'; return `<div class="set"><div><b>${t}</b><span>${d}</span></div><button class="sw ${s ? 'on' : ''}" data-a="tog" data-v="${id}"><i></i></button></div>`; };
      const log = (this._log || []).map(e => { const d = new Date(e.when * 1000); return `<li><span>${String(d.getDate())}/${d.getMonth() + 1} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}</span>${esc(e.message)}</li>`; }).join('') || '<li><span></span>Ingen tilsidesættelser de sidste 7 dage</li>';
      return `<div class="hero ${on ? '' : 'off'}"><img src="${LOGO}" alt=""><div><small>${on && skygge ? 'WATTLAS I SKYGGE – STYRER IKKE INVERTEREN' : `WATTLAS STYRER ${on ? '' : 'IKKE'}`}</small><h2>${on && skygge ? 'Planen: ' + handling.charAt(0).toLowerCase() + handling.slice(1) : handling}</h2>
          ${on && skygge ? `<span><ha-icon icon="mdi:ghost-outline" style="--mdc-icon-size:16px"></ha-icon> ${esc(ville || '–')}</span><br>` : ''}
          <span>Plan: ${esc(mode || '–')} · EMHASS genberegner hvert 5. min · regulerer hvert 30. sek.</span></div>
          <div class="hbtn"><button class="lnk" data-a="tog" data-v="switch.wattlas_skygge" title="Skygge: Wattlas viser, hvad den ville gøre, men styrer ikke inverteren"><ha-icon icon="mdi:ghost${skygge ? '' : '-off-outline'}" style="--mdc-icon-size:16px"></ha-icon> Skygge ${skygge ? 'til' : 'fra'}</button>
          ${(this._cfg?.tabs || []).includes('plan') ? '<button class="lnk" data-a="tab" data-v="plan">Planens logik ›</button>' : '<a class="lnk" href="/wattlas-energi#plan">Planens logik ›</a>'}</div></div>
        ${ov ? this.ovBanner() : ''}${this.bilBanner()}${this.ferieBanner()}
        ${this.card('Elpris i dag og i morgen', this.prisStribe(), {icon: 'mdi:currency-usd', right: `<button class="lnk" data-a="tab" data-v="elpris">Elpris ›</button>`})}
        ${this.card('Manuel tilsidesættelse', `<p class="note" style="margin:0 0 12px">Tilsidesætter planen i en periode og udløber altid af sig selv. Sikkerhedsgrænserne (sikring, faser, spænding, reserve) gælder stadig.</p>
          <div class="toolbar"><span class="muted">Varighed</span>${this.seg('dur', [['30', '30 min'], ['60', '1 time'], ['120', '2 timer'], ['240', '4 timer'], ['midnat', 'Til midnat']], this._dur)}
          <span class="muted">Lad til</span>${this.seg('tsoc', [['60', '60 %'], ['80', '80 %'], ['100', '100 %']], String(this._tsoc))}
          ${this.bsOk() ? `<span class="muted">Sælg ned til</span>${this.seg('ssoc', [...[['50', '50 %'], ['30', '30 %']].filter(([x]) => Number(x) > this.bsReserve()), [String(this.bsReserve()), this.bsBund().replace(/^r/, 'R')]], String(Math.max(this._ssoc, this.bsReserve())))}` : ''}</div>
          <div class="ovg">
            ${knap('lad', 'mdi:transmission-tower-import', C.net, 'Lad nu', `Køb strøm og lad batteriet til ${this._tsoc} % – fx før en storm eller et varslet strømsvigt.`)}
            ${knap('ingen_netladning', 'mdi:cancel', C.warn, 'Ingen netopladning', `${this.harSol() ? 'Batteriet må kun lades af solen. ' : ''}Planens netopladning springes over.`)}
            ${knap('gem', 'mdi:battery-lock', C.bat, 'Gem batteriet', 'Batteriet aflader ikke – strømmen gemmes til senere. Huset bruger nettet.')}
            ${knap('brug', 'mdi:home-lightning-bolt', C.hus, 'Brug batteriet', 'Batteriet forsyner huset nu, ned til reserven – uanset hvad planen siger.')}
            ${this.bsOk() || aktivMode === 'saelg' ? knap('saelg', 'mdi:battery-arrow-down', C.ok, 'Sælg batteriet', this.bsOk() ? `Sælg strøm fra batteriet til elnettet ned til ${Math.max(this._ssoc, this.bsReserve())} % (eksperimentel) – kun når salgsprisen er positiv, med højst afladegrænsen.` : `Gælder ikke: ${esc(this.bsHvorfor())}.`) : ''}
            ${this.harSol() || salgStop ? `<div class="ovc ${salgStop ? 'on' : ''}" style="--c:${C.sol}"><div class="ovh"><ha-icon icon="mdi:solar-power-variant-outline"></ha-icon><b>Stop solsalg</b></div><p>Overskudssol sælges ikke til nettet${salgStop ? ' (aktiv)' : ''}. Ellers sælges kun ved positiv salgspris.</p>
              <button data-a="ts" data-v="${salgStop ? 'solsalg_auto' : 'solsalg_stop'}">${salgStop ? 'Automatisk igen' : 'Start'}</button></div>` : ''}
          </div>`, {icon: 'mdi:hand-back-right'})}
        <div class="grid g2">${this.card('Indstillinger til optimeringen', `<p class="note" style="margin:0 0 8px">Sendes til EMHASS ved hver beregning, så planen tager højde for dem – reglerne kæmper ikke mod planen.</p>
            ${num('number.wattlas_reserve', 'Reserve', '%', 5, 'Laveste batteriniveau i planen (fx højere om vinteren eller ved stormvarsel)')}
            ${this.avanceret() ? num('number.wattlas_slut_soc', 'Batteri ved planens slutning', '%', 5, 'Hvor meget der skal være tilbage, når horisonten slutter') : ''}
            ${num('number.wattlas_maks_soc', 'Højeste batteriniveau', '%', 5, `Så højt lader planen fra nettet. ${this.harSol() ? 'Solen kan stadig fylde batteriet, og den' : 'Den'} ugentlige fuldladning går til 100 %`)}
            ${num('number.wattlas_maks_netimport_w', 'Maks. køb fra elnettet', 'W', 500, 'Højeste import, planen må bruge – under importloftet fra opsætningen')}
            ${this.st('number.wattlas_skaansom_ladeeffekt_w') && (this.avanceret() || this.n('number.wattlas_skaansom_ladeeffekt_w') > 0) ? num('number.wattlas_skaansom_ladeeffekt_w', 'Skånsom ladning', 'W', 500, `Netladningen fordeles med højst denne effekt, når batteriet alligevel er lige så fuldt, når strømmen skal bruges, og det koster højst 1 kr. mere over planen – ellers fuld kraft.${this.harSol() ? ' Solen lader som før.' : ''} 0 = fra${this.a('sensor.emhass_gemt_plan', 'skaansom') ? ' · seneste plan: ' + esc(this.a('sensor.emhass_gemt_plan', 'skaansom')) : ''}`) : ''}
            ${this.avanceret() ? num('number.wattlas_slid', 'Batterislid', 'kr./kWh', 0.01, 'Pris pr. afladet kWh – højere = færre små runder') : ''}
            ${tog('switch.emhass_fuld_opladning', 'Ugentlig fuldladning', 'Lad til 100 % mindst én gang om ugen (cellebalancering)')}
            ${this.st('switch.wattlas_batterisalg') && this.bsKan() && (this.avanceret() || this.st('switch.wattlas_batterisalg').state === 'on') ? tog('switch.wattlas_batterisalg', 'Må sælge fra batteriet (eksperimentel)', `Kun prøvet på én Deye via Solarman – de andre kanaler (Deye via ESPHome, SunMate, Growatt, SPH, SolaX, Sofar, Solis, Huawei) er ikke prøvet på en rigtig inverter – meld tilbage. Planen må sælge strøm fra batteriet, når salgsprisen efter tab og slid betaler sig – Wattlas sætter så inverteren i ${esc(this.bsNavn())} og tilbage bagefter. Dør Home Assistant midt i et salg, sælger Deye og SunMate videre – efter alt at dømme ned til programmets SOC, men det er ikke målt; i værste fald til inverterens egen Low Batt-grænse (sæt den først). De andre stopper selv efter deres nedtælling`) : ''}
            ${this.harSol() && this.a('switch.wattlas_tidligt_solsalg', 'kan') && (this.avanceret() || this.st('switch.wattlas_tidligt_solsalg').state === 'on') ? tog('switch.wattlas_tidligt_solsalg', 'Sælg solen først, når prisen er høj (eksperimentel)', `Er salgsprisen højere nu end senere på dagen, sælges solen, og batteriet fyldes af solen senere samme dag – kun når prognosen giver mindst halvanden gang den sol, batteriet mangler. Kommer solen ikke, er batteriet mindre fyldt om aftenen. På Deye sænkes batteriets ladestrøm til 10 A imens; dør Home Assistant, bliver den stående, til den kører igen. Ikke prøvet på en rigtig inverter – meld tilbage${this.tidligtTxt()}`) : ''}
            ${(this.st('text.wattlas_elbil_entitet')?.state || '').startsWith('sensor.') && !(Date.now() - new Date(this.a('sensor.wattlas_lader', 'tid') || 0) < 6e5) && this.st('switch.wattlas_elbil_hold') ? tog('switch.wattlas_elbil_hold', 'Elbil: kun fra elnettet', `Husbatteriet aflader ikke, mens bilen lader – bilen får strøm fra nettet${this.harSol() ? ' og solen' : ''}, og huset køber fra nettet imens, også i dyre timer. Batteriet må stadig lades`) : ''}
            ${tog('switch.emhass_styring_aktiv', 'Wattlas styrer batteriet', 'Slå fra = inverteren kører selvforbrug med din reserve')}
            ${tog('switch.wattlas_skygge', 'Skygge (vis kun)', 'Wattlas planlægger og viser, hvad den ville gøre, men skriver intet til inverteren – til nye anlæg eller ved siden af din nuværende styring')}
            ${this.st('switch.wattlas_avanceret') ? tog('switch.wattlas_avanceret', 'Avanceret', 'Vis de ekstra muligheder: regler, hvad-hvis, fleksibel forbruger, ferie og storm, batterislid. Det, der er slået til, vises altid') : ''}`, {icon: 'mdi:tune-variant'})}
          ${this.card('Seneste tilsidesættelser', `<ul class="logl">${log}</ul>`, {icon: 'mdi:history'})}</div>
        ${this.hvadHvis()}
        <div class="grid g2">${this.forbruger()}${this.forbruger(2)}${this.forbruger(3)}${this.ferieStorm()}${this.varmtvand()}</div>`;
    }

    tidligtTxt() {  // de halve timer, planen vil sælge solen i, samlet i stræk
      const tz = this._hass?.config?.time_zone, kl = t => new Date(t * 1000).toLocaleTimeString('da-DK', {hour: '2-digit', minute: '2-digit', timeZone: tz}).replace('.', ':');
      if (this.st('switch.wattlas_tidligt_solsalg')?.state !== 'on') return '';
      const st = []; (this.a('sensor.emhass_gemt_plan', 'tidligt_solsalg') || []).filter(t => (t + 1800) * 1000 > Date.now())
        .forEach(t => { const l = st[st.length - 1]; if (l && l[1] === t) l[1] = t + 1800; else st.push([t, t + 1800]); });
      return `. ${this.st('switch.wattlas_tidligt_solsalg_aktiv')?.state === 'on' ? 'Solen sælges nu, batteriet venter. ' : ''}Seneste plan: ${st.length ? 'kl. ' + st.map(([a, b]) => `${kl(a)}–${kl(b)}`).join(', ') : 'ikke lige nu'}`;
    }

    priserIdag(dag = 'raw_today') {
      // husets tidszone, ikke browserens: nettariffens spidslast er kl. 17–21 i Danmark, også når appen ses fra udlandet
      const tz = this._hass?.config?.time_zone, time = d => Number(d.toLocaleString('en-GB', {hour: '2-digit', hour12: false, timeZone: tz})) % 24;
      return (this.a('sensor.wattlas_spotpris', dag) || []).map(r => { const d = new Date(r.hour); const p = Number(r.price), h = time(d);
        return {h, t: d, spot: p, buy: buy(p, h), sell: sell(p)}; }).filter(r => !isNaN(r.spot));
    }

    // ---------- ØKONOMI ----------
    // 1.1.3: søndagens ugerapport (sensor.wattlas_ugerapport) øverst på Økonomi – også når beskeden er swipet væk. Ingen rapport endnu: intet
    sidsteUge() {
      const r = this.st('sensor.wattlas_ugerapport')?.attributes, dmy = s => { const d = pd(s); return `${d.getDate()}/${d.getMonth() + 1}`; };
      if (!r || typeof r.tekst !== 'string' || !/^\d{4}-\d\d-\d\d$/.test(r.fra || '') || !/^\d{4}-\d\d-\d\d$/.test(r.til || '')) return '';
      return this.card(`Sidste uge · ${dmy(r.fra)}–${dmy(r.til)}`, `<div class="muted">${esc(r.tekst)}</div>`, {icon: 'mdi:calendar-week'});
    }

    okonomi() {
      const S = this.sparetDage(), maal = this.maal(), nu = new Date(), idag = ymd(nu);
      const inv = this.n('number.solcelle_investering') || 0, total = this.n('sensor.solcelle_sparet_i_alt') || 0;
      const sum = (fra, til) => Object.entries(S).filter(([d]) => d >= fra && d <= til).reduce((a, [, v]) => a + v, 0);
      const man = monday(nu), uge = sum(ymd(man), idag), mFra = ymd(new Date(nu.getFullYear(), nu.getMonth(), 1)), md = sum(mFra, idag);
      const dageIUge = (nu.getDay() + 6) % 7 + 1, dageIMd = nu.getDate();
      const dag0 = pd(START), dageAlt = Math.max(1, Math.round((nu - dag0) / 864e5));
      const aarFra = `${nu.getFullYear()}-01-01`, iAar = START >= aarFra ? total : sum(aarFra, idag);
      const dageAar = START >= aarFra ? dageAlt : Math.max(1, Math.round((nu - pd(aarFra)) / 864e5));
      // ingen investering sat (0): ingen procenter eller tilbagebetaling, ikke "1 kr." og titusinder af procent
      const harInv = inv > 1, rate = total / dageAlt, rest = Math.max(0, inv - total), aar = harInv && rate > 0 ? rest / rate / 365 : null;
      // salg: kWh pr. dag (dagsloggens 'ud') og kr. (dagsloggens 'salg' – fra 1.1.0); i dag fra sensorerne
      const DL = (this.a('sensor.energi_dagslog', 'dage') || []).filter(r => r && r.d && r.d < idag);
      const sKr = this.n('sensor.wattlas_i_dag_solgt_kr'), sKwh = this.n('sensor.wattlas_i_dag_solgt');
      const salg = (fra, k, nu0) => DL.filter(r => r.d >= fra && typeof r[k] === 'number').reduce((a, r) => a + r[k], 0) + (nu0 || 0);
      const s1 = DL.find(r => typeof r.salg === 'number')?.d, sFra = s1 ?? (sKr !== null ? idag : undefined), sKrMd = salg(mFra, 'salg', sKr), sKwhMd = salg(mFra, 'ud', sKwh);
      // gennemsnit kun over hele dage med kr. (opdateringsdagen har kr. for en del af dagen, men kWh for hele): fra dagen efter den første
      const hele = DL.filter(r => s1 && r.d > s1 && r.d >= mFra && typeof r.salg === 'number'), medIdag = !!s1 && sKr !== null;
      const kwhKr = hele.reduce((a, r) => a + (r.ud || 0), 0) + (medIdag ? sKwh || 0 : 0), krGns = hele.reduce((a, r) => a + r.salg, 0) + (medIdag ? sKr : 0);
      const ege = this.n('sensor.egetforbrug_i_dag'), egeAlt = this.n('sensor.egetforbrug_i_alt'), totKwh = this.n('sensor.wattlas_total_solgt');
      const sub = (kwh, fra) => `${nf(kwh, 1)} kWh${fra && sFra && sFra > fra ? ` · kr. fra ${pdFmt(pd(sFra))}` : ''}`;
      const i = S[idag], mUge = this.maalSum(man, dageIUge), mMd = this.maalSum(pd(mFra), dageIMd), mAar = this.maalSum(addD(nu, 1 - dageAar), dageAar);
      let h = this.sidsteUge() + `<div class="grid kpis">
        ${this.kpi('Sparet i dag', i !== undefined ? kr(i) : '–', 'mdi:calendar-today', i >= maal ? C.ok : C.err, {bar: (i || 0) / maal, sub: `mål ${kr(maal)}`})}
        ${this.kpi('Sparet denne uge', kr(uge), 'mdi:chart-line', uge >= mUge ? C.ok : C.err, {bar: uge / mUge, sub: `mål ${kr(mUge)}`})}
        ${this.kpi('Sparet denne måned', kr(md), 'mdi:trending-up', md >= mMd ? C.ok : C.err, {bar: md / mMd, sub: `mål ${kr(mMd)}`})}
        ${this.kpi('Sparet i år', kr(iAar), 'mdi:rocket-launch', C.ok, {bar: iAar / mAar, sub: START >= aarFra ? 'anlægget startede ' + pdFmt(pd(START)) : 'siden 1. januar'})}
        ${this.kpi('Samlede besparelser', kr(total), 'mdi:piggy-bank', C.warn, {bar: harInv ? total / inv : 0, sub: harInv ? `${nf(100 * total / inv, 1)} % af investeringen` : 'investeringen er ikke sat'})}
        ${this.kpi('Samlet investering', harInv ? kr(inv) : 'ikke sat', 'mdi:briefcase', C.blue, {info: 'number.solcelle_investering', sub: 'tryk for at rette'})}
        ${this.kpi('Tjent hjem', harInv ? nf(100 * total / inv, 1) + ' %' : '–', 'mdi:calendar-check', C.goal, {bar: harInv ? total / inv : 0, sub: aar !== null ? `${nf(aar, 1)} år tilbage · ${pdFmt(addD(nu, rest / rate))}` : ''})}
      </div>
      <div class="grid kpis">
        ${this.kpi('Solgt i dag', sKr !== null ? kr(sKr) : '–', 'mdi:arrow-up-circle', C.bat, {sub: `${nf(sKwh || 0, 1)} kWh`})}
        ${this.kpi('Solgt denne uge', kr(salg(ymd(man), 'salg', sKr)), 'mdi:chart-line', C.bat, {sub: sub(salg(ymd(man), 'ud', sKwh), ymd(man))})}
        ${this.kpi('Solgt denne måned', kr(sKrMd), 'mdi:trending-up', C.bat, {sub: sub(sKwhMd, mFra)})}
        ${this.kpi('Solgt i år', kr(salg(aarFra, 'salg', sKr)), 'mdi:rocket-launch', C.bat, {sub: sub(salg(aarFra, 'ud', sKwh), aarFra)})}
        ${this.kpi('Solgt i alt', totKwh !== null ? nf(totKwh, 0) + ' kWh' : '–', 'mdi:transmission-tower-export', C.bat, {sub: sFra ? `${kr(salg('', 'salg', sKr))} siden ${pdFmt(pd(sFra))}` : 'kr. tælles fra 1.1.0'})}
        ${this.kpi('Gns. salgspris', kwhKr > 0.05 ? nf(krGns / kwhKr, 2) + ' kr/kWh' : '–', 'mdi:cash', C.bat, {sub: 'denne måned'})}
        ${!this.harSol() ? '' : this.kpi('Egetforbrug af sol', ege !== null ? nf(ege) + ' %' : '–', 'mdi:solar-power-variant', C.sol, {bar: (ege || 0) / 100, sub: egeAlt !== null ? `i alt ${nf(egeAlt)} %` : 'brugt i huset, ikke solgt'})}
      </div>`;
      // Overblik mål: akkumuleret faktisk + prognose til 2041 + investering
      const sorted = Object.entries(S).sort(), pts = [[dag0.getTime(), 0]].concat(FOER_NOV && FOER_DATO ? [[pd(FOER_DATO).getTime(), FOER_NOV]] : []);
      // grøn starter dér, hvor resten af "samlet" kommer fra (dage ud over dagsloggens 400, et startbeløb) – så den ender på det samlede beløb (audit 4/12 E10)
      let acc = Math.max(FOER_NOV, total - sorted.reduce((a, [, v]) => a + v, 0)); sorted.forEach(([d, v]) => { acc += v; pts.push([pd(d).getTime() + 864e5, acc]); });
      const y0 = dag0.getFullYear(), slut = new Date(y0 + 15, 11, 31), progn = [[nu.getTime(), total]];
      for (let y = nu.getFullYear() + 1; y <= y0 + 15; y++) { const t = new Date(y, 0, 1); progn.push([t.getTime(), total + rate * (t - nu) / 864e5]); }
      const dots = progn.slice(1).map(p => [p[0], p[1], String(new Date(p[0]).getFullYear())]);
      const xt = []; for (let y = y0; y <= y0 + 15; y++) xt.push([new Date(y, 0, 1).getTime(), String(y)]);
      const over = lines({series: [{pts, color: C.ok}, {pts: progn, color: C.warn, dash: '6 5', dots}], xmin: new Date(y0, 0, 1).getTime(), xmax: slut.getTime(),
        xticks: xt.filter((_, k) => k % 2 === 0), hlines: [{v: inv, color: C.goal, label: 'Samlet investering'}], unit: 'kr.', fmt: v => v >= 1000 ? nf(v / 1000) + 'k' : nf(v), W: this.w('main')});
      h += `<div class="grid g21">${this.card('Overblik mål', over + this.legend([['Faktiske besparelser', C.ok], ['Prognose (gns. siden start)', C.warn]]), {icon: 'mdi:flag-checkered'})}`;
      // Uge
      const m0 = addD(man, 7 * this._ugeOffset), ugeDage = [...Array(7)].map((_, k) => addD(m0, k));
      const uv = ugeDage.map(d => { const v = S[ymd(d)]; return v === undefined ? null : v; });
      const ugeNr = isoUge(m0);
      h += this.card(`Uge ${ugeNr}`, bars({labels: ugeDage.map(d => UGEDAG[d.getDay()]), series: [
          {name: 'Faktisk', color: (v, k) => v >= this.maal(ugeDage[k]) ? C.ok : v >= 0 ? C.warn : C.err, values: uv}, {name: 'Mål', color: '#64748b', values: ugeDage.map(d => ymd(d) > idag ? null : this.maal(d))}], unit: 'kr.', W: this.w('side'), height: 260})
        + this.legend([['Faktisk', C.ok], ['Mål', '#64748b']]),
        {icon: 'mdi:calendar-week', right: `<button class="lnk" data-a="uge" data-v="-1">‹</button><button class="lnk" data-a="uge" data-v="1" ${this._ugeOffset >= 0 ? 'disabled' : ''}>›</button>`}) + '</div>';
      // Salg de sidste 30 dage: kWh og kr. pr. dag (kr. fra 1.1.0)
      const nD = this.w('main') < 500 ? 14 : 30, d30 = [...Array(nD)].map((_, k) => addD(nu, k - nD + 1)), DLm = Object.fromEntries(DL.map(r => [r.d, r]));  // (telefon: 14 dage, ellers bliver søjlerne 1 px)
      const v30 = (k, nu0) => d30.map(d => { const x = ymd(d) === idag ? nu0 : DLm[ymd(d)]?.[k]; return typeof x === 'number' ? x : null; });
      h += this.card(`Salg de sidste ${nD} dage`, bars({labels: d30.map(d => String(d.getDate())), series: [{name: 'kWh solgt', color: C.sol, values: v30('ud', sKwh)},
          {name: 'kr. solgt', color: C.ok, values: v30('salg', sKr)}], W: this.w('main'), height: 220, every: 2})
        + this.legend([['kWh', C.sol], ['kr.', C.ok]]) + `<p class="note">${this.st('switch.wattlas_batterisalg')?.state === 'on' && this.bsKan() ? !this.harSol() ? 'Solgt er batteriets salg.' : 'Solgt er overskudssol og batteriets salg (Egetforbrug af sol regner batteriets salg med som solgt sol).' : this.harSol() ? 'Kun overskudssol sælges.' : 'Batteriet sælger ikke til elnettet.'} Kroner tælles fra ${sFra ? pdFmt(pd(sFra)) : 'opdateringen til 1.1.0'}; kWh fra dagsloggen.</p>`, {icon: 'mdi:transmission-tower-export'});
      // Resultater pr. dag + årsstatus
      const mk = this._maaned || idag.slice(0, 7), [yy, mm] = mk.split('-').map(Number);
      const dimd = new Date(yy, mm, 0).getDate(), rows = [];
      for (let d = dimd; d >= 1; d--) { const k = `${mk}-${String(d).padStart(2, '0')}`; if (k > idag) continue; const v = S[k]; if (v === undefined) continue;
        const md0 = this.maal(pd(k)), p = v / md0, c = p >= 1 ? C.ok : p >= 0.8 ? C.warn : C.err;
        rows.push(`<tr><td>${UGEDAG[pd(k).getDay()]}. ${d}. ${MDK[mm - 1]} ${yy}</td><td>${kr(md0, 2)}</td><td><span class="cell" style="background:${c}">${kr(v, 2)}</span></td><td>${nf(p * 100, 1)} %</td></tr>`); }
      const mOpts = [...Array(12)].map((_, k) => ymd(new Date(nu.getFullYear(), nu.getMonth() - 11 + k, 1)).slice(0, 7)).filter(x => x >= START.slice(0, 7))
        .filter((x, k, a) => a.indexOf(x) === k).map(x => [x, MAANED[Number(x.slice(5)) - 1] + ' ' + x.slice(0, 4)]);
      const res = `<table class="tbl"><thead><tr><th>Dato</th><th>Mål</th><th>Faktisk</th><th>Faktisk %</th></tr></thead><tbody>${rows.join('') || '<tr><td colspan="4">Ingen dage endnu</td></tr>'}</tbody></table>`;
      const maaneder = [];
      for (let k = 0; k < 12; k++) { const d = new Date(nu.getFullYear(), k, 1), key = ymd(d).slice(0, 7);
        if (key < START.slice(0, 7) || key > idag.slice(0, 7)) continue;
        const dd = new Date(nu.getFullYear(), k + 1, 0).getDate();
        const v = sum(key + '-01', key + '-31');
        maaneder.push({lb: MDK[k], v, maal: this.maalSum(key === START.slice(0, 7) ? pd(START) : d, (key === idag.slice(0, 7) ? nu.getDate() : dd) - (key === START.slice(0, 7) ? pd(START).getDate() - 1 : 0))}); }
      const efter = maaneder;
      const aarLabels = efter.map(x => x.lb);
      const aarF = efter.map(x => x.v), aarM = efter.map(x => x.maal);
      h += `<div class="grid g21">${this.card('Resultater', res, {icon: 'mdi:table', right: `<div class="seg">${mOpts.map(([v, l]) => `<button data-a="maaned" data-v="${v}" class="${mk === v ? 'on' : ''}">${l}</button>`).join('')}</div>`})}
        ${this.card('År status ' + nu.getFullYear(), bars({labels: aarLabels, series: [{name: 'Faktisk', color: C.ok, values: aarF}, {name: 'Mål', color: '#64748b', values: aarM}], unit: 'kr.', height: 280, W: this.w('side')})
          + this.legend([['Faktisk', C.ok], ['Mål', '#64748b']]) + `<p class="note">${FOER_NOV ? `Startsaldo før Wattlas: ${kr(FOER_NOV)} (indgår i totalen). ` : ''}Mål = planens forventede besparelse for dagen (priser${this.harSol() ? ', sol' : ''} og forbrug – planen fra kl. 23:50 aftenen før; i dag ${kr(maal, 2)}). Netstrøm, der ligger i batteriet hen over midnat, er ikke med i målet (i "sparet" er den). Uden plan for hele døgnet: investeringen tjent hjem på 15 år, fordelt efter årstid.</p>`, {icon: 'mdi:chart-bar'})}</div>`;
      return h;
    }

    // ---------- HISTORIK ----------
    historik() {
      const D = this._dage;
      if (!D) return this.card('Historik', '<div class="loading">Henter historik fra databasen …</div>');
      const nu = new Date(), idag = ymd(nu);
      const sel = this._hist;
      let rows = D, titel = 'siden ' + pdFmt(pd(START));
      if (sel === '30') { rows = D.filter(r => r.d >= ymd(addD(nu, -29))); titel = 'seneste 30 dage'; }
      if (sel === 'aar') { rows = D.filter(r => r.d >= `${nu.getFullYear()}-01-01`); titel = 'i år'; }
      if (sel === 'maaned' && this._valgtMaaned) { rows = D.filter(r => r.d.startsWith(this._valgtMaaned)); titel = MAANED[Number(this._valgtMaaned.slice(5)) - 1] + ' ' + this._valgtMaaned.slice(0, 4); }
      const S = k => rows.reduce((a, r) => a + (r[k] || 0), 0);
      const last = dagLast, sol = this.harSol() || S('pv') > 1;  // (solceller, der er taget ned: de gamle måneder vises stadig)
      const prod = S('pv'), forb = rows.reduce((a, r) => a + last(r), 0), solgt = S('s'), koebt = S('b');
      let h = `<div class="toolbar">${this.seg('hist', [['maaneder', 'Måneder'], ['30', '30 dage'], ['aar', 'I år']], sel)}<span class="muted">Viser ${titel}</span></div>
        <div class="grid kpis4">
        ${sol ? this.kpi('Produceret', nf(prod) + ' kWh', 'mdi:white-balance-sunny', C.sol) : this.kpi('Brugt fra batteriet', nf(S('dis')) + ' kWh', 'mdi:battery-arrow-down', C.warn)}
        ${this.kpi('Forbrug', nf(forb) + ' kWh', 'mdi:home', C.hus)}
        ${this.kpi('Solgt', nf(solgt) + ' kWh', 'mdi:arrow-up-circle', C.bat)}
        ${this.kpi('Købt', nf(koebt) + ' kWh', 'mdi:arrow-down-circle', C.err)}</div>`;
      // grafer: pr. måned eller pr. dag
      let labels, grp;
      if (sel === 'maaneder') {
        const ms = [...new Set(D.map(r => r.d.slice(0, 7)))];
        grp = ms.map(m => { const rr = D.filter(r => r.d.startsWith(m)); const f = k => rr.reduce((a, r) => a + (r[k] || 0), 0);
          return {pv: f('pv'), last: rr.reduce((a, r) => a + last(r), 0), s: f('s'), b: f('b'), ch: f('ch'), dis: f('dis')}; });
        labels = ms.map(m => MDK[Number(m.slice(5)) - 1]);
      } else { grp = rows.map(r => ({pv: r.pv, last: last(r), s: r.s, b: r.b, ch: r.ch, dis: r.dis})); labels = rows.map(r => `${Number(r.d.slice(8))}/${Number(r.d.slice(5, 7))}`); }
      const ev = Math.max(1, Math.ceil(labels.length / 12));
      const g = (t, i, a, b, ca, cb, na, nb) => this.card(t, bars({labels, series: [...(a ? [{name: na, color: ca, values: grp.map(x => x[a])}] : []), {name: nb, color: cb, values: grp.map(x => x[b])}], unit: 'kWh', every: ev, W: this.w('half')})
        + this.legend([...(a ? [[na, ca]] : []), [nb, cb]]), {icon: i});
      h += `<div class="grid g2">${g(sol ? 'Produktion og forbrug' : 'Forbrug', 'mdi:chart-bar', sol && 'pv', 'last', C.sol, C.hus, 'Produceret', 'Forbrug')}
        ${g('Solgt og købt', 'mdi:swap-vertical', 's', 'b', C.bat, C.err, 'Solgt', 'Købt')}
        ${g('Batteri', 'mdi:battery-charging', 'ch', 'dis', C.warn, C.net, 'Opladning', 'Afladning')}`;
      // indsigter
      const alle = D, pAll = alle.reduce((a, r) => a + r.pv, 0), lAll = alle.reduce((a, r) => a + last(r), 0);
      const fulde = [...new Set(alle.map(r => r.d.slice(0, 7)))].filter(m => m > START.slice(0, 7) && m < idag.slice(0, 7));
      const gnsM = fulde.length ? fulde.reduce((a, m) => a + alle.filter(r => r.d.startsWith(m)).reduce((x, r) => x + r.pv, 0), 0) / fulde.length : null;
      const selvf = 1 - alle.reduce((a, r) => a + r.b, 0) / (lAll || 1), eget = 1 - alle.reduce((a, r) => a + r.s, 0) / (pAll || 1);
      h += this.card('Indsigter', `<ul class="ins">
        ${!sol ? '' : `<li><ha-icon icon="mdi:lightbulb-on-outline" style="color:${C.sol}"></ha-icon><div><b>Samlet produktion</b><span>${nf(pAll)} kWh produceret siden ${pdFmt(pd(START))}.</span></div></li>
        <li><ha-icon icon="mdi:calendar-month" style="color:${C.blue}"></ha-icon><div><b>Gennemsnit pr. måned</b><span>${gnsM !== null ? nf(gnsM) + ' kWh i en typisk hel måned.' : 'Kommer efter første hele måned.'}</span></div></li>
        <li><ha-icon icon="mdi:shield-check" style="color:${C.ok}"></ha-icon><div><b>Selvforsyning</b><span>${nf(selvf * 100)} % af forbruget blev dækket uden køb fra elnettet.</span></div></li>
        <li><ha-icon icon="mdi:recycle" style="color:${C.hus}"></ha-icon><div><b>Egetforbrug</b><span>I brugte selv ${nf(eget * 100)} % af jeres egen produktion.</span></div></li>`}
        <li><ha-icon icon="mdi:battery-heart-variant" style="color:${C.bat}"></ha-icon><div><b>Batteriet</b><span>${nf(alle.reduce((a, r) => a + r.dis, 0))} kWh leveret til huset siden start.</span></div></li></ul>`, {icon: 'mdi:lightbulb-outline'}) + '</div>';
      // rekorder + placeringer + måneder
      const ok = alle.filter(r => r.s <= r.pv + r.dis + 0.5 && r.ch <= r.pv + r.b + 0.5); // datafejl i importeret historik (fx 10/7) tæller ikke
      const top = (k, f = r => r[k]) => ok.reduce((a, r) => f(r) > f(a) ? r : a, ok[0] || {});
      const Sd = this.sparetDage(), spMax = Object.entries(Sd).reduce((a, b) => a[1] === null || b[1] > a[1] ? b : a, ['', null]);  // (uden dage: "–", ikke minus en milliard kr.)
      const fd = d => d ? `${Number(d.slice(8))}. ${MDK[Number(d.slice(5, 7)) - 1]}. ${d.slice(0, 4)}` : '–';
      const rek = [['mdi:arrow-up-circle', C.bat, 'Mest solgt på en dag', top('s'), 's', 'kWh'], ['mdi:arrow-down-circle', C.err, 'Mest købt på en dag', top('b'), 'b', 'kWh'],
        ['mdi:home', C.hus, 'Højeste forbrug på en dag', top('x', last), null, 'kWh'], ['mdi:battery-charging', C.warn, 'Største batteridag (ladet)', top('ch'), 'ch', 'kWh'],
        ['mdi:white-balance-sunny', C.sol, 'Mest produceret på en dag', top('pv'), 'pv', 'kWh']].slice(0, sol ? 5 : 4);
      const rekHtml = `<ul class="rek">${rek.map(([ic, c, t, r, k, u]) => `<li><div class="ki sm" style="background:${c}22;color:${c}"><ha-icon icon="${ic}"></ha-icon></div><div><b>${t}</b><span>${fd(r.d)}</span></div><em>${nf(k ? r[k] : last(r), 1)} ${u}</em></li>`).join('')}
        <li><div class="ki sm" style="background:${C.ok}22;color:${C.ok}"><ha-icon icon="mdi:piggy-bank"></ha-icon></div><div><b>Mest sparet på en dag</b><span>${fd(spMax[0])}</span></div><em>${spMax[1] === null ? '–' : kr(spMax[1], 2)}</em></li></ul>`;
      const mList = [...new Set(alle.map(r => r.d.slice(0, 7)))].map(m => { const rr = alle.filter(r => r.d.startsWith(m)); return {m, n: rr.length, pv: rr.reduce((a, r) => a + (sol ? r.pv : last(r)), 0)}; });  // (uden sol: husets forbrug)
      const hele = mList.filter(x => x.m < idag.slice(0, 7));
      const top3 = [...hele].sort((a, b) => b.pv - a.pv).slice(0, 3), top5 = [...ok].sort((a, b) => b.pv - a.pv).slice(0, 5), lav = [...hele].filter(x => x.m > START.slice(0, 7)).sort((a, b) => a.pv - b.pv)[0];
      const mNavn = m => MAANED[Number(m.slice(5)) - 1] + ' ' + m.slice(0, 4);
      const plc = `<div class="sub">Top 3 måneder – produktion</div><ol class="plc">${top3.map((x, k) => `<li data-a="vmaaned" data-v="${x.m}" class="click"><span class="rank r${k}">${k + 1}</span>${mNavn(x.m)}<em>${nf(x.pv, 1)} kWh</em></li>`).join('')}</ol>
        <div class="sub">Top 5 dage – produktion</div><ol class="plc">${top5.map((r, k) => `<li><span class="rank r${k}">${k + 1}</span>${fd(r.d)}<em>${nf(r.pv, 1)} kWh</em></li>`).join('')}</ol>
        ${lav ? `<div class="sub">Laveste måned</div><ol class="plc"><li data-a="vmaaned" data-v="${lav.m}" class="click"><span class="rank">↓</span>${mNavn(lav.m)}<em>${nf(lav.pv, 1)} kWh</em></li></ol>` : ''}`;
      const ml = `<ul class="ml">${[...mList].reverse().map(x => `<li data-a="vmaaned" data-v="${x.m}" class="click ${this._valgtMaaned === x.m ? 'on' : ''}"><span>${mNavn(x.m)}</span><span class="muted">${x.n} dage</span><b>${nf(x.pv, 1)} kWh</b><ha-icon icon="mdi:chevron-right"></ha-icon></li>`).join('')}</ul>`;
      h += `<div class="grid g3">${this.card('Rekorder', rekHtml, {icon: 'mdi:trophy-outline'})}${sol ? this.card('Placeringer', plc, {icon: 'mdi:podium'}) : ''}${this.card(sol ? 'Måneder' : 'Måneder – forbrug', ml + '<p class="note">Tryk på en måned for at se den dag for dag.</p>', {icon: 'mdi:calendar-month-outline'})}</div>`;
      return h;
    }

    // ---------- ELPRIS ----------
    elpris() {
      const mode = this._prisMode, tz = this._hass?.config?.time_zone;
      const nuH = Number(new Date().toLocaleString('en-GB', {hour: '2-digit', hour12: false, timeZone: tz})) % 24;  // husets time, som priserIdag (audit 4/12 E5)
      const liste = (pr, idag) => {
        if (!pr.length) return '<p class="note">Morgendagens priser er endnu ikke tilgængelige (kommer ca. kl. 13).</p>';
        const vals = pr.map(p => mode === 'koeb' ? p.buy : p.sell), mx = Math.max(...vals);
        const sortv = [...vals].sort((a, b) => a - b), lo = sortv[Math.floor(vals.length / 3)], hi = sortv[Math.floor(2 * vals.length / 3)];
        return `<div class="plist">${pr.map((p, k) => { const v = vals[k]; const c = mode === 'koeb' ? (v <= lo ? C.ok : v <= hi ? C.warn : C.err) : (v >= hi ? C.ok : v >= lo ? C.warn : C.err);
          return `<div class="prow ${idag && p === now ? 'now' : ''}"><span>${String(p.h).padStart(2, '0')}${pr.length > 25 ? ':' + String(p.t.getUTCMinutes()).padStart(2, '0') : ''}</span><b>${nf(v, 2)} kr.</b><div class="pb"><i style="width:${Math.max(3, 100 * v / mx)}%;background:${c}"></i></div><small class="t ${tarif(p.h)}">${{lav: 'lav', hoej: 'høj', spids: 'spids'}[tarif(p.h)]}</small></div>`; }).join('')}</div>`;
      };
      const pi = this.priserIdag(), pm = this.priserIdag('raw_tomorrow');
      const v = pi.map(p => mode === 'koeb' ? p.buy : p.sell), now = pi.filter(p => p.t <= new Date()).pop();  // den seneste, der er startet – som Live
      const mn = pi.length ? pi[v.indexOf(Math.min(...v))] : null, mx = pi.length ? pi[v.indexOf(Math.max(...v))] : null;
      const val = p => p ? nf(mode === 'koeb' ? p.buy : p.sell, 2) : '–';
      const head = `<div class="prices big"><div><span>Laveste · kl. ${mn ? String(mn.h).padStart(2, '0') : '–'}</span><b style="color:${mode === 'koeb' ? C.ok : C.err}">${val(mn)}</b></div>
        <div><span>Lige nu</span><b>${val(now)}</b></div><div><span>Højeste · kl. ${mx ? String(mx.h).padStart(2, '0') : '–'}</span><b style="color:${mode === 'koeb' ? C.err : C.ok}">${val(mx)}</b></div></div>`;
      const D = this._dage || [], sidste = D.slice(-30);
      const forbrug = bars({labels: sidste.map(r => `${Number(r.d.slice(8))}/${Number(r.d.slice(5, 7))}`), stacked: true, unit: 'kWh', every: 3, series: [
        {name: 'Lav tarif (00-06)', color: C.lav, values: sidste.map(r => r.bl)}, {name: 'Høj tarif', color: C.hoej, values: sidste.map(r => r.bh)},
        {name: 'Spidslast (17-21)', color: C.spids, values: sidste.map(r => r.bs)}], height: 280, W: this.w('half')});
      const ind = this.n('sensor.wattlas_i_dag_koebt');
      const kt = {};
      ((this._idag || {})['sensor.wattlas_i_dag_koebt'] || []).forEach(r => {
        const h = Number(new Date(r.start).toLocaleString('en-GB', {hour: '2-digit', hour12: false, timeZone: tz})) % 24; kt[h] = (kt[h] || 0) + Math.max(0, r.change || 0); });
      const {kwh, din, gns: gnsH} = dinPris(pi, kt, nuH);
      const dinLinje = mode === 'koeb' && din !== null && gnsH ? `<div class="prices big"><div><span>Din pris i dag</span><b style="color:${din <= gnsH ? C.ok : C.err}">${nf(din, 2)}</b><small>for ${nf(kwh, 1)} kWh købt</small></div>
        <div><span>Gennemsnit indtil nu</span><b>${nf(gnsH, 2)}</b><small>timerne <span style="white-space:nowrap">00–${String(nuH).padStart(2, '0')}</span></small></div>
        <div><span>${din <= gnsH ? 'Sparet ved timing' : 'Dyrere end gennemsnit'}</span><b style="color:${din <= gnsH ? C.ok : C.err}">${nf(100 * Math.abs(gnsH - din) / gnsH, 0)} %</b><small>${kr(Math.abs(gnsH - din) * kwh, 2)} i dag</small></div></div>` : '';
      return `<div class="toolbar">${this.seg('pris', [['koeb', 'Købspris'], ['salg', 'Salgspris']], mode)}<span class="muted">kr./kWh ${mode === 'koeb' ? 'inkl. tariffer, afgifter og moms' : 'efter fradrag'}</span></div>
        <div class="grid g2">${this.card('Strømpris i dag', head + dinLinje + liste(pi, true), {icon: 'mdi:currency-usd'})}
        <div class="stack">${this.card('I morgen', liste(pm, false), {icon: 'mdi:calendar-arrow-right'})}
        ${this.card('Købt strøm pr. tarif', forbrug + this.legend([['Lav', C.lav], ['Høj', C.hoej], ['Spidslast', C.spids]]), {icon: 'mdi:transmission-tower-import', right: `<span class="muted">købt i dag <b>${nf(ind, 1)} kWh</b></span>`})}</div></div>`;
    }

    // ---------- SOLPROGNOSE ----------
    solprognose() {
      if (!this.harSol()) return this.planVirkelighed();
      const fc = this.a(this.prog('power_now'), 'forecast') || [];
      const nu = new Date(), idag = ymd(nu);
      const perDag = {}; fc.forEach(r => { const d = new Date(r.datetime), k = ymd(d); perDag[k] = (perDag[k] || 0) + (r.watts || 0) / 4000; });
      const pvD = (this.n('sensor.wattlas_i_dag_produktion') || 0);
      const progn = this.dagPrognose(pvD);
      const imorgen = perDag[ymd(addD(nu, 1))] ?? this.n(this.prog('energy_day_2')); // energy_day_1 er i dag
      const uge = Object.entries(perDag).filter(([d]) => d > idag).reduce((a, [, v]) => a + v, 0) + progn;
      let h = `<div class="grid kpis4">${this.kpi('Dagens prognose', nf(progn, 1) + ' kWh', 'mdi:weather-partly-cloudy', C.sol, {bar: pvD / (progn || 1), sub: `${nf(100 * pvD / (progn || 1))} % nået`})}
        ${this.kpi('Produceret i dag', nf(pvD, 1) + ' kWh', 'mdi:solar-power', C.ok)}
        ${this.kpi('Prognose i morgen', nf(imorgen, 1) + ' kWh', 'mdi:calendar-arrow-right', C.blue)}
        ${this.kpi('Kommende dage', nf(uge, 1) + ' kWh', 'mdi:calendar-week', C.net, {sub: `${Object.keys(perDag).filter(d => d >= idag).length} dage i prognosen`})}</div>`;
      const fcI = fc.filter(r => ymd(new Date(r.datetime)) === idag).map(r => { const d = new Date(r.datetime); return [d.getHours() + d.getMinutes() / 60, (r.watts || 0) / 1000]; });
      const akt = ((this._idag || {})['sensor.emhass_solproduktion_samlet'] || []).map(r => { const d = new Date(r.start); return [d.getHours() + d.getMinutes() / 60, (r.mean || 0) / 1000]; });
      const nuT = nu.getHours() + nu.getMinutes() / 60;
      const fcSaaLangt = fcI.filter(p => p[0] <= nuT).reduce((a, p) => a + p[1] * 0.25, 0); // 15-min-værdier i kW
      const rest = this.n(this.prog('energy_today_remaining')) ?? fcI.filter(p => p[0] > nuT).reduce((a, p) => a + p[1] * 0.25, 0), afv = fcSaaLangt > 0.2 ? (pvD - fcSaaLangt) / fcSaaLangt * 100 : null;
      const ch = lines({series: [{pts: fcI, color: '#a78bfa', dash: '7 5', fill: 0.10, w: 2.5}, {pts: akt, color: C.sol, fill: 0.35, w: 3}], xmin: 4, xmax: 20, vlines: [{x: nuT, label: 'nu', color: '#e2e8f0'}],
        xticks: [4, 6, 8, 10, 12, 14, 16, 18, 20].map(x => [x, String(x).padStart(2, '0') + ':00']), unit: 'kW', fmt: v => nf(v, 1), W: this.w('main')});
      const D = this._dage || [], hist = D.filter(r => r.d < idag).slice(-2);  // (de sidste to hele dage – også før dagens række findes, kl. 00–01; audit 5/12 C9)
      const days = hist.map(r => ({d: r.d, v: r.pv, fakt: true})).concat(Object.entries(perDag).filter(([d]) => d >= idag).map(([d, v]) => ({d, v: d === idag ? pvD + rest : v})));
      const mxv = Math.max(...days.map(x => x.v), 1);
      const nd = `<div class="hbars">${days.map(x => `<div class="hb"><span>${x.d === idag ? 'I dag' : UGEDAG[pd(x.d).getDay()] + '. ' + Number(x.d.slice(8)) + '/' + Number(x.d.slice(5, 7))}</span>${x.d === idag  // i dag: produceret indtil nu (faktisk) + prognosen for resten af dagen
          ? `<div style="display:flex">${pvD >= 0.05 || rest < 0.05 ? `<i style="width:${100 * pvD / mxv}%;background:${C.ok}">${nf(pvD, 1)}</i>` : ''}${rest >= 0.05 ? `<i style="width:${100 * rest / mxv}%;background:${C.sol}">${nf(rest, 1)}</i>` : ''}</div>`  // (tom del vises ikke: padding gør en 0-bredde synlig)
          : `<div><i style="width:${100 * x.v / mxv}%;background:${x.fakt ? C.ok : C.sol}">${nf(x.v, 1)}</i></div>`}</div>`).join('')}</div>`
        + this.legend([['Faktisk', C.ok], ['Prognose', C.sol]]);
      const forkl = `<p class="note"><b style="color:${C.sol}">Gul flade</b> = målt produktion (begge invertere, 5-min-gennemsnit) – den slutter ved "nu", fordi resten af dagen ikke er sket endnu.
        <b style="color:#a78bfa">Violet stiplet</b> = prognosen for hele dagen.<br>Indtil nu: <b>${nf(pvD, 1)} kWh</b> produceret mod <b>${nf(fcSaaLangt, 1)} kWh</b> forventet${afv !== null ? ` (<b style="color:${afv >= 0 ? C.ok : C.warn}">${afv >= 0 ? '+' : ''}${nf(afv)} %</b>)` : ''} · resten af dagen ca. <b>${nf(rest, 1)} kWh</b>.</p>`;
      h += `<div class="grid g21">${this.card('Solproduktion i dag', ch + this.legend([['Målt produktion', C.sol], ['Prognose', '#a78bfa']]) + forkl, {icon: 'mdi:chart-bell-curve'})}${this.card('Næste dage', nd, {icon: 'mdi:calendar-range'})}</div>`;
      return h + this.planVirkelighed();
    }

    // plan mod virkelighed: planen fra kl. 23:50 aftenen før (sensor.wattlas_dagsplan) mod de målte timer i går
    async _hentPv(dag) {
      this._pvHenter = true;
      try { const a = pd(dag), b = addD(a, 1);
        this._pvM = await this._hass.callWS({type: 'recorder/statistics_during_period', start_time: a.toISOString(), end_time: b.toISOString(),
          statistic_ids: ['sensor.emhass_solproduktion_samlet', 'sensor.emhass_m_load_w_totalpower', 'sensor.emhass_m_grid_out_total_power'], period: 'hour', types: ['mean']});
        this._pvDag = dag;
      } catch (e) { this._pvFejlT = Date.now(); /* prøver igen om et minut */ }
      this._pvHenter = false; this._last = 0; this._render();
    }
    systemtest() {
      const t = this.st('text.wattlas_systemtest');
      if (!t || !this.avanceret()) return '';
      // kører = teksten undervejs (en afbrudt test skrives om af integrationen ved start: tjenester.AFBRUDT)
      const raa = (t.state || '').replace(/^(unknown|unavailable)$/, ''), koerer = /^(Lader fra|Bruger batteriet)/.test(raa), tekst = raa;
      return this.card('Test dit system (eksperimentel)', `<p class="note" style="margin:0 0 8px">Wattlas beder batteriet lade fra elnettet i op til 4 minutter og derefter aflade til huset i op til 4 minutter – gennem den almindelige styring, så alle grænser gælder. Svaret bygger på den målte batterieffekt. Kræver, at Wattlas styrer (ikke skyggedrift), at batteriet står mellem 20 og 85 %, og at ingen tilsidesættelse er i gang.</p>
        <p class="note"><b>Seneste:</b> ${esc(tekst || 'ikke kørt endnu')}</p>
        <button class="act" data-a="systest" ${koerer ? 'disabled' : ''}>${koerer ? 'Tester …' : 'Test dit system'}</button>`, {icon: 'mdi:clipboard-check-outline'});
    }
    varmtvand() {
      const st = id => { const x = this.st(id)?.state; return ['unknown', 'unavailable', undefined].includes(x) ? '' : x; };
      const on = st('switch.wattlas_varmtvand') === 'on', ent = st('text.wattlas_varmtvand_entitet'), gemt = parseFloat(st('number.wattlas_varmtvand_brugerens')) || 0;
      const foer = st('text.wattlas_varmtvand_foer'), valg = st('text.wattlas_varmtvand_boost'), laast = gemt || foer;
      if (!this.st('switch.wattlas_varmtvand') || (!this.avanceret() && !on && !laast)) return '';
      const maade = st('select.wattlas_varmtvand_styring') || 'automatisk', billigst = st('select.wattlas_varmtvand_billigst') || 'tredjedel';
      const prisU = parseFloat(st('number.wattlas_varmtvand_pris_under')) || 0, solTal = parseFloat(st('number.wattlas_varmtvand_sol_w')), solW = !this.harSol() ? 0 : isNaN(solTal) ? 1500 : solTal;
      const fra = st('time.wattlas_varmtvand_fra').slice(0, 5), til = st('time.wattlas_varmtvand_til').slice(0, 5), hvornaar = vvHvornaar(billigst, prisU, solW, fra, til);
      const dom = ent.split('.')[0], boost = vvBoost(dom), es = vvGyldig(ent) ? this.st(ent) : null, passer = !ent || !VV_MAADER[maade] || VV_MAADER[maade].includes(dom);
      const maal = es && !boost ? parseFloat(dom === 'water_heater' ? es.attributes.temperature : es.state) : NaN, ekstra = parseFloat(st('number.wattlas_varmtvand_ekstra')) || 0;
      const opts = dom === 'select' || dom === 'input_select' ? (es?.attributes.options || []) : null, hvile = opts && vvHvile(valg);
      const klar = es && passer && hvornaar && (!opts || (opts.includes(valg) && !hvile));
      const navn = e => esc(this.st(e)?.attributes.friendly_name || e);
      const muligt = vvKandidater(this._hass?.states || {}, ent, VV_MAADER[maade]);
      const kører = es && (opts ? es.state === valg : ['switch', 'input_boolean'].includes(dom) && es.state === 'on');  // står allerede på boost (ikke Wattlas')
      const status = !passer ? '<b style="color:#fb7185">beholderen passer ikke til "Styres ved" – Wattlas starter intet</b>'
        : !hvornaar && !laast ? '<b style="color:#fb7185">intet krav under "Hvornår" – Wattlas starter aldrig</b>'
        : gemt ? `hævet fra ${nf(gemt, 1)} til ${nf(maal, 1)} °C` : foer ? `boost i gang · før: ${esc(foer === 'tryk' ? 'knap trykket' : foer)}` : !on ? 'slået fra'
        : kører ? 'står allerede på boost – Wattlas starter først, når den er tilbage' : boost ? `venter på billig strøm${solW ? ' eller sol' : ''}` : `venter på billig strøm${solW ? ' eller sol' : ''} · mål nu ${isNaN(maal) ? '–' : nf(maal, 1) + ' °C'}`;
      const nuTekst = !ent ? (muligt.length ? 'beholder (mål), kontakt, boost-valg eller knap' : '<b style="color:#fb7185">ingen fundet</b>')
        : !es ? '<b style="color:#fb7185">findes ikke</b>' : boost ? `nu: ${esc(es.state)}` : `nu: ${isNaN(maal) ? esc(es.state) : nf(maal, 1) + ' °C'}`;
      return this.card('Varmt vand på billig strøm', `<p class="note" style="margin:0 0 8px">${hvornaar ? hvornaar[0].toUpperCase() + hvornaar.slice(1) : 'Når du har valgt mindst ét krav under Hvornår'}, hæves beholderens mål, eller Wattlas starter dens boost (tænder en kontakt, vælger fx en engangsopvarmning eller trykker på en knap). Bagefter sættes alt tilbage. Ændrer du selv noget imens, gælder dit. Aldrig over beholderens maksimum eller 75 °C, højst én opvarmning pr. 3 timer, og kun når Wattlas styrer (ikke i skyggedrift).</p>
        <div class="set"><div><b>Styres ved</b><span>${laast ? 'låst, mens Wattlas har beholderen' : 'hvordan Wattlas opvarmer'}</span></div><select class="inp" data-set="sel|select.wattlas_varmtvand_styring" ${laast ? 'disabled' : ''}>${Object.entries(VV_MAADE_TEKST).map(([k, t]) => `<option value="${k}" ${k === maade ? 'selected' : ''}>${t}</option>`).join('')}</select></div>
        <div class="set"><div><b>Beholder</b><span>${nuTekst}${laast ? ' · låst, mens Wattlas har den' : ''}</span></div><input class="inp" list="vv-liste" data-set="text|text.wattlas_varmtvand_entitet" value="${esc(ent)}" placeholder="vælg eller skriv" ${laast ? 'disabled' : ''}><datalist id="vv-liste">${muligt.map(e => `<option value="${esc(e)}" label="${navn(e)}"></option>`).join('')}</datalist></div>
        ${opts ? `<div class="set"><div><b>Boost-valg</b><span>det, Wattlas vælger, når strømmen er billig</span></div><select class="inp" data-set="text|text.wattlas_varmtvand_boost" ${laast ? 'disabled' : ''}><option value="">– vælg –</option>${opts.map(o => `<option value="${esc(o)}" ${o.replace(/\u00ad/g, '') === String(valg || '').replace(/\u00ad/g, '') ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select></div>${hvile ? '<p class="note" style="color:#fb7185;margin:0 0 8px">Boost-valget ligner beholderens hvile (fx "Off") – vælg det, beholderen skal skifte til for at varme.</p>' : ''}` : ''}
        ${boost ? '' : `<div class="set"><div><b>Ekstra grader</b></div><div class="stp"><button data-a="num" data-v="number.wattlas_varmtvand_ekstra|-1">−</button><em>${nf(ekstra)} °C</em><button data-a="num" data-v="number.wattlas_varmtvand_ekstra|1">+</button></div></div>`}
        <p class="note" style="margin:10px 0 4px"><b>Hvornår</b> – mindst ét krav skal holde</p>
        <div class="set"><div><b>Billigste timer</b><span>af alle kendte priser i dag og i morgen</span></div><select class="inp" data-set="sel|select.wattlas_varmtvand_billigst">${[['tredjedel', 'tredjedel (standard)'], ['fjerdedel', 'fjerdedel'], ['halvdel', 'halvdel'], ['fra', 'fra']].map(([k, t]) => `<option value="${k}" ${k === billigst ? 'selected' : ''}>${t}</option>`).join('')}</select></div>
        <div class="set"><div><b>Under en købspris</b><span>kr./kWh inkl. tariffer · 0 = fra</span></div><input class="inp" type="number" min="0" max="10" step="0.01" data-set="num|number.wattlas_varmtvand_pris_under" value="${prisU}"></div>
        ${!this.harSol() ? '' : `<div class="set"><div><b>Soloverskud</b><span>W ud på nettet · 0 = fra</span></div><input class="inp" type="number" min="0" max="30000" step="100" data-set="num|number.wattlas_varmtvand_sol_w" value="${solW}"></div>`}
        ${solW > 0 ? `<div class="set"><div><b>– kun med fuldt batteri</b><span>soloverskuddet tæller kun, når husbatteriet er ladet helt op</span></div><button class="sw ${this.st('switch.wattlas_varmtvand_sol_fuldt')?.state === 'on' ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_varmtvand_sol_fuldt"><i></i></button></div>
        <div class="set"><div><b>– i mindst</b><span>minutter uafbrudt over grænsen · 0 = straks</span></div><input class="inp" type="number" min="0" max="120" step="5" data-set="num|number.wattlas_varmtvand_sol_min" value="${parseFloat(st('number.wattlas_varmtvand_sol_min')) || 0}"></div>` : ''}
        <div class="set"><div><b>Tidsrum</b><span>fx 10–16 · ens = fra</span></div><div><input class="inp" type="time" data-set="time|time.wattlas_varmtvand_fra" value="${fra || '00:00'}" style="width:auto"> – <input class="inp" type="time" data-set="time|time.wattlas_varmtvand_til" value="${til || '00:00'}" style="width:auto"></div></div>
        <div class="set"><div><b>${boost ? 'Wattlas starter boost' : 'Wattlas hæver målet'}</b><span>${status}</span></div><button class="sw ${on ? 'on' : ''}" data-a="tog" data-v="switch.wattlas_varmtvand" ${klar || on ? '' : 'disabled'}><i></i></button></div>`, {icon: 'mdi:water-boiler'});
    }
    planVirkelighed() {
      const s = this.st('sensor.wattlas_dagsplan');
      if (!this.avanceret() || !s) return '';
      const ig = ymd(addD(new Date(), -1)), P = s.state === ig ? s.attributes.plan : s.attributes.forrige_dag === ig ? s.attributes.forrige : null;
      const sol = this.harSol(), kort = b => this.card('Plan mod virkelighed – i går', b, {icon: 'mdi:scale-balance'});
      if (!Array.isArray(P) || !P.length) return kort(`<p class="note">Planen gemmes hver aften kl. 23:50. Dagen efter ser du her, hvor godt ${sol ? 'sol, forbrug' : 'forbrug'} og regning ramte.</p>`);
      if (this._pvDag !== ig) { if (!this._pvHenter && Date.now() - (this._pvFejlT || 0) > 6e4) this._hentPv(ig); return kort('<div class="loading">Henter målingerne for i går …</div>'); }
      // planen er i halve timer (W), målingerne i hele timer (gennemsnit W): lagt sammen pr. rigtig time, så sommertidsdøgn passer
      const a = pd(ig).getTime(), b = addD(pd(ig), 1).getTime(), R = planMaal(P, this._pvM || {}, a, b), xmax = (b - a) / 36e5;
      if (R.length < 12) return kort('<p class="note">For få målte timer i går til at sammenligne (Home Assistant har været slukket, eller målingerne mangler).</p>');
      const sum = f => R.reduce((s, o) => s + f(o), 0);
      const pS = sum(o => o.pv), mS = sum(o => o.sol), pL = sum(o => o.l), mL = sum(o => o.last);
      const pK = sum(o => o.kr), mK = sum(o => o.net > 0 ? o.net * o.kb / o.n : o.net * o.sg / o.n);
      const afv = (m, p) => p > 0.5 ? `${m >= p ? '+' : ''}${nf((m - p) / p * 100)} % mod planen` : '';
      const kl = x => String(new Date(a + x * 36e5).getHours()).padStart(2, '0') + ':00';
      const ch = lines({series: [...(sol ? [{pts: R.map(o => [o.x, o.pv]), color: C.sol, dash: '6 4'}, {pts: R.map(o => [o.x, o.sol]), color: C.sol}] : []),
          {pts: R.map(o => [o.x, o.l]), color: C.blue, dash: '6 4'}, {pts: R.map(o => [o.x, o.last]), color: C.blue}],
        xmin: 0, xmax, xticks: [...[0, 4, 8, 12, 16, 20].map(x => [x, kl(x)]), [xmax, '24:00']], unit: 'kWh', fmt: v => nf(v, 1), height: 190, W: this.w('main'), area: false});
      return kort(`<div class="grid kpis4">${sol ? this.kpi('Sol', nf(mS, 1) + ' kWh', 'mdi:solar-power', C.sol, {sub: `plan ${nf(pS, 1)} kWh · ${afv(mS, pS)}`}) : ''}
          ${this.kpi('Forbrug', nf(mL, 1) + ' kWh', 'mdi:home-lightning-bolt-outline', C.blue, {sub: `plan ${nf(pL, 1)} kWh · ${afv(mL, pL)}`})}
          ${this.kpi('Regning (net)', kr(mK, 0), 'mdi:cash', mK <= pK + 1 ? C.ok : C.warn, {sub: `plan ${kr(pK, 0)}`})}
          ${this.kpi('Timer sammenlignet', String(R.length), 'mdi:clock-outline', C.net)}</div>
        ${ch}${this.legend([...(sol ? [['Sol målt', C.sol]] : []), ['Forbrug målt', C.blue]])}
        <p class="note">Stiplet = planen fra kl. 23:50 aftenen før, fuld streg = målt. Forbruget er hele huset inkl. fleksibel forbruger og elbil (som planen). Regningen er køb minus salg til planens priser – uden abonnement og slid.${sol ? ' Rammer solen ofte ved siden af, er det prognosen, ikke styringen.' : ''}</p>`);
    }

  }
  const pdFmt = d => `${d.getDate()}. ${MDK[d.getMonth()]}. ${d.getFullYear()}`;
  const isoUge = d => { const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())); const dn = t.getUTCDay() || 7; t.setUTCDate(t.getUTCDate() + 4 - dn);
    const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 1)); return Math.ceil(((t - y0) / 864e5 + 1) / 7); };

  const CSS = `
  :host{display:block;min-height:100vh;background:radial-gradient(1200px 600px at 10% -10%,rgba(34,211,238,.13),transparent 60%),radial-gradient(900px 500px at 110% 10%,rgba(167,139,250,.14),transparent 60%),
      repeating-linear-gradient(0deg,rgba(125,211,252,.035) 0 1px,transparent 1px 42px),repeating-linear-gradient(90deg,rgba(125,211,252,.035) 0 1px,transparent 1px 42px),#060c19}
  .app{container:app/inline-size;--r:18px;--card-background-color:rgba(12,24,46,.72);--secondary-background-color:rgba(34,211,238,.06);--divider-color:rgba(125,211,252,.14);
    --primary-text-color:#e6f3ff;--secondary-text-color:#8ba6c4;--bg2:rgba(34,211,238,.07);color:#e6f3ff;
    font-family:var(--ha-font-family-body,Roboto,sans-serif);max-width:1560px;margin:0 auto;padding:10px 14px 48px;min-height:100vh}
  header{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;padding:8px 4px 18px;position:sticky;top:0;z-index:5;background:linear-gradient(#060c19 70%,transparent)}
  .brand{display:flex;align-items:center;gap:12px}.brand img{width:46px;height:46px;filter:drop-shadow(0 0 8px rgba(34,211,238,.6))}
  .brand b{display:block;font-size:21px;letter-spacing:.32em;font-weight:700;background:linear-gradient(90deg,#22d3ee,#a78bfa);-webkit-background-clip:text;background-clip:text;color:transparent}
  .brand span{color:var(--secondary-text-color);font-size:11px;letter-spacing:.18em;text-transform:uppercase}
  nav{display:flex;gap:4px;flex-wrap:wrap;background:rgba(10,20,40,.8);padding:5px;border-radius:14px;border:1px solid var(--divider-color);box-shadow:0 0 24px rgba(34,211,238,.08)}
  nav button,.seg button,.lnk,.alert button,.ovb button,.ovc button,.stp button,.sw{border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;border-radius:10px}
  nav button{display:flex;align-items:center;gap:6px;padding:8px 14px;font-size:13px;font-weight:600;letter-spacing:.04em;color:#a9c3df;transition:.2s}
  nav button ha-icon{--mdc-icon-size:18px}nav button:hover{background:rgba(34,211,238,.08);color:#fff}
  nav button.on{background:linear-gradient(135deg,rgba(34,211,238,.25),rgba(167,139,250,.25));color:#fff;box-shadow:inset 0 0 0 1px rgba(34,211,238,.5),0 0 16px rgba(34,211,238,.25)}
  .alert{background:rgba(251,113,133,.12);color:${C.err};border:1px solid rgba(251,113,133,.4);padding:10px 14px;border-radius:12px;margin-bottom:12px;display:flex;gap:8px;align-items:center}
  .alert.warn{background:rgba(251,146,60,.12);color:${C.warn};border-color:rgba(251,146,60,.4)}
  .grid{display:grid;gap:16px;margin-bottom:16px}.g2{grid-template-columns:repeat(2,minmax(0,1fr))}.g21{grid-template-columns:minmax(0,2fr) minmax(0,1fr)}
  .g3{grid-template-columns:repeat(3,minmax(0,1fr))}.g2s{grid-template-columns:1fr 1fr;margin:0}.stack{display:flex;flex-direction:column;gap:16px}
  .kpis{grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}.kpis4{grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
  .card,.kpi{position:relative;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:var(--r);backdrop-filter:blur(6px);
    box-shadow:inset 0 1px 0 rgba(255,255,255,.04),0 10px 30px rgba(0,0,0,.25)}
  .card::before,.kpi::before{content:'';position:absolute;inset:-1px;border-radius:inherit;pointer-events:none;padding:1px;
    background:linear-gradient(135deg,rgba(34,211,238,.55),transparent 28%,transparent 72%,rgba(167,139,250,.5));-webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask-composite:exclude}
  .card{padding:16px 18px;min-width:0}
  .ch{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;flex-wrap:wrap}
  .ch h3{margin:0;font-size:12px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;display:flex;align-items:center;gap:8px;color:#bfe9f5}
  .ch h3 ha-icon{--mdc-icon-size:18px;color:${C.cyan};filter:drop-shadow(0 0 4px ${C.cyan})}.cr{display:flex;gap:6px;align-items:center}
  .kpi{padding:16px 18px 0;display:flex;flex-direction:column;justify-content:space-between;min-height:118px;overflow:hidden;transition:transform .15s}
  .kpi.click{cursor:pointer}.kpi.click:hover,.click:hover{transform:translateY(-2px)}
  .kt{display:flex;justify-content:space-between;gap:8px}.kv{font-size:25px;font-weight:700;letter-spacing:-.3px;color:#fff;text-shadow:0 0 14px rgba(34,211,238,.35)}
  .kl{color:var(--secondary-text-color);font-size:12px;margin-top:4px;letter-spacing:.05em}
  .ki{width:44px;height:44px;border-radius:12px;display:grid;place-items:center;flex:none;box-shadow:inset 0 0 0 1px currentColor}.ki.sm{width:36px;height:36px;border-radius:10px}
  .ks{color:var(--secondary-text-color);font-size:12px;margin:8px 0 10px}.kb{height:4px;background:rgba(255,255,255,.06);margin:0 -18px}.kb i{display:block;height:100%;box-shadow:0 0 10px currentColor}
  .kpi:not(:has(.kb)){padding-bottom:16px}
  .chart{width:100%;height:auto;display:block}.chart .grid{stroke:var(--divider-color);stroke-width:1}
  .chart .ax{fill:var(--secondary-text-color);font-size:12px}.chart .tag{fill:#fff;font-size:11px}.chart .hl{fill:rgba(34,211,238,.08)}
  .legend{display:flex;gap:16px;justify-content:center;flex-wrap:wrap;font-size:12px;margin-top:8px;color:var(--secondary-text-color)}
  .legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;box-shadow:0 0 6px currentColor}
  .donut{width:170px;height:170px}.donut .dv{font-size:17px;font-weight:700;fill:#fff}.donut .ds{font-size:9px;fill:var(--secondary-text-color)}
  .center{display:flex;justify-content:center}
  .flow{width:100%;max-width:860px;display:block;margin:0 auto}.flow .nv{font-size:17px;font-weight:700}.flow .nk{font-size:10px;font-weight:700;letter-spacing:.14em}
  .flow .ns{fill:var(--secondary-text-color);font-size:11px}.ns,.ex,.exb{paint-order:stroke;stroke:#0b1526;stroke-width:4px;stroke-linejoin:round}.flow .ex{font-size:11px}.flow .exb{font-size:13px;font-weight:700}.flow .fb{fill:none;stroke:rgba(125,211,252,.10);stroke-width:2;stroke-dasharray:2 6}
  .flow .fa{fill:none;stroke-linecap:round;opacity:.9}.flow .fl text{font-size:12px;font-weight:700}
  .flow .spin{transform-box:fill-box;transform-origin:center;animation:spin 18s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}
  .kn{cursor:pointer;outline:none}.kn:hover circle:not(.spin),.kn:focus-visible circle:not(.spin){stroke-width:4;fill:#14305a}
  .boks{width:min(580px,calc(100vw - 24px));max-height:min(88vh,860px);overflow:auto;overscroll-behavior:contain;box-sizing:border-box;padding:0;border:1px solid rgba(34,211,238,.4);border-radius:22px;background:#0d1b34;color:#e6f3ff;box-shadow:0 20px 70px rgba(0,0,0,.6)}
  .boks::backdrop{background:rgba(3,8,18,.66);backdrop-filter:blur(3px)}
  .bk{padding:18px 20px 20px}.bh{display:flex;align-items:center;gap:10px}.bh h3{margin:0;flex:1;font-size:16px}
  .bx{width:40px;height:40px;border:0;border-radius:50%;background:rgba(255,255,255,.1);color:inherit;cursor:pointer}.bx:hover{background:rgba(255,255,255,.2)}
  .bn{display:flex;align-items:center;gap:20px;margin:14px 0 16px}.batb{width:150px;flex:none}.bn small{display:block;font-size:11px;letter-spacing:.08em;color:var(--secondary-text-color)}
  .bn b{display:block;font-size:34px;line-height:1.15;color:var(--c)}.bn span{font-size:14px;font-weight:600}
  .bk .seg{display:flex}.bk .seg button{flex:1;padding:9px 6px}.bg{margin:12px 0;padding:10px 8px 4px;border-radius:14px;background:rgba(255,255,255,.03);border:1px solid var(--divider-color)}.bg p{margin:0 0 4px 6px;font-size:12px;color:var(--secondary-text-color)}
  .bk dl{display:grid;grid-template-columns:1fr 1fr;gap:0 24px;margin:0;padding:8px 0;border-top:1px solid var(--divider-color)}.bk dl div{display:flex;justify-content:space-between;gap:10px;padding:5px 0;font-size:13px}
  .bk dt{color:var(--secondary-text-color)}.bk dd{margin:0;font-weight:700;text-align:right}
  @media (max-width:600px){.boks{width:100vw;max-width:100vw;margin:auto 0 0;max-height:90vh;border-radius:22px 22px 0 0}.bk dl{grid-template-columns:1fr}}
  .ladk{display:flex;justify-content:flex-end;align-items:center;gap:12px;max-width:860px;margin:8px auto;padding:0 8px;box-sizing:border-box;font-size:12px;color:var(--secondary-text-color);text-align:right}.ladk .act{margin:0;flex:none;min-height:44px;display:inline-flex;align-items:center;gap:6px;--mdc-icon-size:18px}
  .flowfoot{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:6px;flex-wrap:wrap}
  .fl2{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}.fl2 li{display:flex;align-items:center;gap:6px;background:rgba(34,211,238,.06);border:1px solid var(--divider-color);border-radius:20px;padding:4px 10px;font-size:12px}
  .fl2 i{width:8px;height:8px;border-radius:50%;box-shadow:0 0 6px currentColor}.fl2 b{margin-left:4px}
  .aut{text-align:right}.aut b{display:block;font-size:22px;color:${C.cyan};text-shadow:0 0 12px ${C.cyan}}.aut span{font-size:11px;color:var(--secondary-text-color);letter-spacing:.1em;text-transform:uppercase}
  .pill{font-size:11px;padding:3px 10px;border-radius:20px;font-weight:700;letter-spacing:.06em}.pill.ok{background:rgba(74,222,128,.12);color:${C.ok}}.pill.err{background:rgba(251,113,133,.14);color:${C.err}}
  .lnk{color:${C.cyan};font-weight:700;padding:5px 10px;text-decoration:none;font-size:13px}.lnk:hover{background:rgba(34,211,238,.1)}.lnk[disabled]{opacity:.3;pointer-events:none}
  .prices{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.prices.big{grid-template-columns:repeat(3,1fr);margin-bottom:12px}
  .prices>div{background:rgba(34,211,238,.05);border:1px solid var(--divider-color);border-radius:12px;padding:10px;text-align:center}.prices span{display:block;font-size:11px;color:var(--secondary-text-color);letter-spacing:.06em}
  .prices b{display:block;font-size:22px;margin:4px 0;text-shadow:0 0 12px currentColor}.prices small{color:var(--secondary-text-color);font-size:11px}
  .toolbar{display:flex;align-items:center;gap:12px;margin-bottom:14px;flex-wrap:wrap}.muted{color:var(--secondary-text-color);font-size:12px;letter-spacing:.04em}
  .seg{display:inline-flex;background:rgba(10,20,40,.7);border:1px solid var(--divider-color);border-radius:12px;padding:3px;flex-wrap:wrap}
  .seg button{padding:6px 12px;font-size:12px;font-weight:600;color:#a9c3df}.seg button.on{background:linear-gradient(135deg,rgba(34,211,238,.3),rgba(167,139,250,.3));color:#fff}
  .tbl{width:100%;border-collapse:collapse;font-size:13px}.tbl th{text-align:left;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--secondary-text-color);font-weight:700;padding:8px;border-bottom:1px solid var(--divider-color);background:rgba(34,211,238,.05)}
  .tbl td{padding:8px;border-bottom:1px solid var(--divider-color)}.cell{display:inline-block;color:#06101f;font-weight:700;padding:4px 10px;border-radius:8px;min-width:90px}
  .note{color:var(--secondary-text-color);font-size:12px;line-height:1.55;margin:10px 0 0}
.sover{display:flex;gap:14px;align-items:center;padding:14px;border-radius:14px;background:rgba(148,163,184,.08)}
.sover ha-icon{--mdc-icon-size:30px;color:#a78bfa;flex:none}.sover.warn ha-icon{color:${C.warn}}
.sover b{display:block;margin-bottom:3px}.sover span{color:var(--secondary-text-color);font-size:13px;line-height:1.5}
  .ins,.rek,.plc,.ml,.logl{list-style:none;margin:0;padding:0}
  .ins li{display:flex;gap:12px;padding:10px 0;border-bottom:1px solid var(--divider-color)}.ins li:last-child{border:0}.ins b{display:block;font-size:14px}.ins span{color:var(--secondary-text-color);font-size:13px}
  .rek li{display:flex;align-items:center;gap:12px;padding:9px 0;border-bottom:1px solid var(--divider-color)}.rek li>div:nth-child(2){flex:1}.rek b{display:block;font-size:14px}.rek span{font-size:12px;color:var(--secondary-text-color)}.rek em{font-style:normal;font-weight:700}
  .sub{font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:${C.cyan};margin:10px 0 4px}
  .plc li{display:flex;align-items:center;gap:10px;padding:8px 4px;border-radius:8px}.plc li em{margin-left:auto;font-style:normal;font-weight:700}
  .rank{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;font-size:12px;font-weight:700;background:rgba(255,255,255,.08)}.rank.r0{background:#fbbf24;color:#3b2500}.rank.r1{background:#cbd5e1;color:#1e293b}.rank.r2{background:#fb923c;color:#3b1500}
  .ml li{display:grid;grid-template-columns:1fr auto auto 20px;gap:12px;align-items:center;padding:11px 6px;border-bottom:1px solid var(--divider-color);border-radius:8px}.ml li.on,.ml li:hover,.plc li.click:hover{background:rgba(34,211,238,.07)}
  .click{cursor:pointer}
  .plist{display:flex;flex-direction:column;gap:2px}.prow{display:grid;grid-template-columns:28px 74px 1fr 44px;gap:10px;align-items:center;padding:5px 8px;border-radius:8px;font-size:13px}
  .prow.now{background:rgba(34,211,238,.1);outline:1px solid ${C.cyan};box-shadow:0 0 12px rgba(34,211,238,.25)}.pb{height:8px;background:rgba(255,255,255,.06);border-radius:4px;overflow:hidden}.pb i{display:block;height:100%;border-radius:4px}
  .t{font-size:10px;text-align:center;border-radius:6px;padding:1px 4px}.t.lav{background:rgba(74,222,128,.14);color:${C.lav}}.t.hoej{background:rgba(251,146,60,.14);color:${C.hoej}}.t.spids{background:rgba(251,113,133,.14);color:${C.spids}}
  .hbars{display:flex;flex-direction:column;gap:8px}.hb{display:grid;grid-template-columns:90px 1fr;gap:10px;align-items:center;font-size:13px}
  .hb>div{background:rgba(255,255,255,.05);border-radius:6px;overflow:hidden}.hb i{display:block;color:#06101f;font-style:normal;font-weight:700;font-size:12px;padding:5px 8px;border-radius:6px;white-space:nowrap}
  .isodato{display:flex;gap:12px;align-items:center;background:rgba(34,211,238,.06);border:1px solid var(--divider-color);border-radius:12px;padding:12px}.isodato ha-icon{--mdc-icon-size:30px;color:${C.cyan}}.isodato b{display:block}.isodato span{font-size:12px;color:var(--secondary-text-color)}
  .loading{padding:40px;text-align:center;color:var(--secondary-text-color)}
  .hero{display:flex;align-items:center;gap:18px;padding:18px 20px;border-radius:var(--r);margin-bottom:16px;border:1px solid rgba(34,211,238,.35);
    background:linear-gradient(120deg,rgba(34,211,238,.14),rgba(167,139,250,.12));box-shadow:0 0 30px rgba(34,211,238,.12)}
  .hero.off{border-color:rgba(251,113,133,.4);background:linear-gradient(120deg,rgba(251,113,133,.12),rgba(30,41,59,.4))}
  .hero img{width:64px;height:64px;filter:drop-shadow(0 0 12px rgba(34,211,238,.7));animation:pulse 3s ease-in-out infinite}@keyframes pulse{50%{filter:drop-shadow(0 0 22px rgba(167,139,250,.9))}}
  .hero>div{flex:1}.hero small{font-size:11px;letter-spacing:.24em;color:${C.cyan}}.hero h2{margin:4px 0;font-size:22px;color:#fff}.hero span{font-size:12px;color:var(--secondary-text-color)}
  .hero>div.hbtn{flex:0 0 auto;display:flex;flex-direction:column;align-items:flex-end;gap:6px}.hbtn .lnk{white-space:nowrap}
  .ovb{display:flex;align-items:center;gap:12px;padding:12px 16px;border-radius:14px;margin-bottom:16px;background:rgba(251,146,60,.12);border:1px solid rgba(251,146,60,.5);box-shadow:0 0 20px rgba(251,146,60,.15)}
  .ovb ha-icon{color:${C.warn};--mdc-icon-size:26px}.ovb div{flex:1}.ovb b{display:block}.ovb span{font-size:12px;color:var(--secondary-text-color)}
  .ovb button,.ovc button{padding:8px 16px;font-weight:700;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.18)}
  .ovg{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
  .ovc{display:flex;flex-direction:column;gap:8px;padding:14px;border-radius:14px;background:rgba(255,255,255,.03);border:1px solid var(--divider-color);transition:.2s}
  .ovc:hover{border-color:var(--c);box-shadow:0 0 18px color-mix(in srgb,var(--c) 30%,transparent)}
  .ovc.on{border-color:var(--c);background:color-mix(in srgb,var(--c) 14%,transparent);box-shadow:0 0 22px color-mix(in srgb,var(--c) 35%,transparent)}
  .ovh{display:flex;align-items:center;gap:8px}.ovh ha-icon{color:var(--c);filter:drop-shadow(0 0 5px var(--c))}.ovc p{margin:0;font-size:12px;color:var(--secondary-text-color);line-height:1.5;flex:1}
  .ovc button{align-self:flex-start;color:var(--c);border-color:var(--c)}.ovc.on button{background:var(--c);color:#06101f}
  .set{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:11px 0;border-bottom:1px solid var(--divider-color)}.set:last-child{border:0}
  .set b{display:block;font-size:14px}.set span{font-size:12px;color:var(--secondary-text-color)}
  .stp{display:flex;align-items:center;gap:6px;flex:none}.stp button{width:32px;height:32px;font-size:18px;background:rgba(34,211,238,.1);border:1px solid var(--divider-color)}.stp em{font-style:normal;font-weight:700;min-width:86px;text-align:center;color:#fff}
  .sw{width:46px;height:26px;border-radius:13px;background:rgba(255,255,255,.12);position:relative;flex:none}.sw i{position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#cbd5e1;transition:.2s}
  .sw.on{background:rgba(34,211,238,.45);box-shadow:0 0 12px rgba(34,211,238,.4)}.sw.on i{left:23px;background:#fff}
  .logl li{display:flex;gap:12px;padding:8px 0;border-bottom:1px solid var(--divider-color);font-size:13px}.logl li span{color:var(--secondary-text-color);min-width:82px;font-size:12px}
  .g2i{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);gap:22px}
  .act{margin-top:12px;border:1px solid ${C.cyan};background:linear-gradient(135deg,rgba(34,211,238,.25),rgba(167,139,250,.25));color:#fff;font:inherit;font-weight:700;padding:9px 18px;border-radius:10px;cursor:pointer;box-shadow:0 0 14px rgba(34,211,238,.25)}
  .act[disabled]{opacity:.5;cursor:default}
  .cmp{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px}.cmp>div{border:1px solid var(--divider-color);border-radius:12px;padding:10px;text-align:center;background:rgba(34,211,238,.04)}
  .cmp span{display:block;font-size:11px;color:var(--secondary-text-color);letter-spacing:.06em}.cmp b{font-size:20px}
  .inp{background:rgba(10,20,40,.8);border:1px solid var(--divider-color);color:#fff;border-radius:8px;padding:7px 10px;font:inherit;min-width:190px}
  .inp:focus{outline:1px solid ${C.cyan}}.sw[disabled]{opacity:.35;cursor:default}
  .brand .swap{margin-left:14px;border:1px solid var(--divider-color);border-radius:20px}
  .regler{display:flex;flex-direction:column;gap:8px}.regel{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px;border:1px solid var(--divider-color);border-radius:12px;background:rgba(255,255,255,.02)}
  .regel.on{border-color:rgba(34,211,238,.5);background:rgba(34,211,238,.06)}.regel .nm{min-width:150px;flex:1}.regel .tm{min-width:0;width:100px}.regel .del{color:${C.err}}
  select.inp{min-width:0}.chips{display:flex;flex-wrap:wrap;gap:6px}
  .alarm{list-style:none;margin:0;padding:0}.alarm li{display:flex;gap:10px;padding:8px 0;border-bottom:1px solid var(--divider-color)}.alarm li.bad b{color:${C.err}}.alarm li.warn b{color:${C.warn}}.alarm span{display:block;font-size:12px;color:var(--secondary-text-color)}
  .tk td:first-child{color:var(--secondary-text-color)}.tk td{font-variant-numeric:tabular-nums}.tk small{color:var(--secondary-text-color)}
  .tk td.ok{color:${C.ok}}.tk td.warn{color:${C.warn}}.tk td.bad{color:${C.err};font-weight:700}
  .mppts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:10px}
  .mppt{border:1px solid var(--divider-color);border-radius:12px;padding:12px;background:rgba(251,191,36,.05)}.mh{font-size:11px;letter-spacing:.14em;color:${C.sol};font-weight:700}
  .mv{font-size:24px;font-weight:700;color:#fff;text-shadow:0 0 12px rgba(251,191,36,.4)}.ms{display:flex;gap:12px;font-size:13px}
  .his{margin-top:16px}.his .alarm li>div{flex:1;min-width:0}.his .tbl{margin-top:8px}.his .tk td:first-child{width:140px;vertical-align:top}.his td .inp{width:100%;box-sizing:border-box}
  .hisk{display:block;width:100%;text-align:left;border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;padding:0}.his li:not(.ny) .hisk b{font-weight:500}
  .his .act{padding:7px 14px;font-size:13px;margin-top:0}.his .alarm .toolbar{margin:12px 0 8px;gap:8px}
  @container app (max-width:600px){.his .tk td{display:block;width:auto!important;border:0;padding:2px 0}.his .tk td:last-child{border-bottom:1px solid var(--divider-color);padding-bottom:8px;margin-bottom:6px}}
  .his summary{cursor:pointer}.his pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;font-size:12px;margin:4px 0 8px 16px;color:var(--secondary-text-color)}
  .plan-host{min-height:200px}.graf{margin-top:16px}
  @container app (max-width:1100px){.g2i{grid-template-columns:1fr}.g21,.g3{grid-template-columns:1fr}}
  @container app (max-width:800px){.g2{grid-template-columns:1fr}nav button span{display:none}nav button{padding:9px 12px}.prices{grid-template-columns:repeat(2,1fr)}header{position:static}.hero{flex-wrap:wrap}}
  @container app (max-width:480px){.fl2{display:none}.aut{text-align:left}.aut b{font-size:15px;display:inline;margin-right:6px}.aut span{font-size:10px}.flowfoot{margin-top:0}.card:has(.flow){padding:12px 4px}.flow{margin:0 -6px;width:calc(100% + 12px);max-width:none}.cmp b{font-size:16px}.inp{min-width:0;width:150px}.kpis,.kpis4{grid-template-columns:1fr 1fr;gap:10px}.kpi{padding:12px 12px 0;min-height:96px}.kpi .ki{width:34px;height:34px}.kb{margin:0 -12px}.ks{margin:6px 0 8px}.g2s{grid-template-columns:1fr}.app{padding:4px 6px 30px}.kv{font-size:20px}.prow{grid-template-columns:24px 64px 1fr 40px}.brand b{font-size:17px}}`;

  if (!customElements.get('energi-app-card')) customElements.define('energi-app-card', EnergiAppCard);
  if (!customElements.get('energi-app-card' + ENDELSE)) customElements.define('energi-app-card' + ENDELSE, class extends EnergiAppCard {});
  window.customCards = window.customCards || [];
  window.customCards.push({type: 'energi-app-card', name: 'Wattlas', description: 'Wattlas energi-app'});
  console.info('%c ENERGI-APP ' + VERSION, 'background:#3b82f6;color:#fff;padding:2px 6px;border-radius:4px');
})();
