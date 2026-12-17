// Wattlas' historik i 3D (Anlægstjek): timetal fra Home Assistants egen statistik som landskab eller døgnkurver (WebGL2) eller varmekort. Ingen biblioteker og intet
// udefra. Der tegnes kun, når noget ændrer sig, og grafikkortets hukommelse gives fri, når grafen ikke vises. Siden henter filen, når fanen åbnes.
const ENDELSE = new URL(import.meta.url).search.toLowerCase().replace(/[^a-z0-9]+/g, '-');
const DAG = ['søndag', 'mandag', 'tirsdag', 'onsdag', 'torsdag', 'fredag', 'lørdag'], MD = ['januar', 'februar', 'marts', 'april', 'maj', 'juni', 'juli', 'august', 'september', 'oktober', 'november', 'december'];
const nf = (v, d = 0) => Number(v).toLocaleString('da-DK', {minimumFractionDigits: d, maximumFractionDigits: d});
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const utc = d => new Date(d + 'T12:00Z'), plus = (d, n) => { const t = utc(d); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
const kort = d => `${Number(d.slice(8))}/${Number(d.slice(5, 7))}`, to = h => String(h).padStart(2, '0');
const AMBER = '#f59e0b', BAGUD_DAGE = 30, MAX_GEM = 3600e3, FEJL_GEM = 300e3;

// ---------- målingerne ----------
// farver: lav → høj. neg: farver til tal under 0 (solgt strøm, negativ pris). w: effekt i W; timens gennemsnit i kW er timens kWh
const PRIS = 'sensor.emhass_ui_koebspris';
export const MAAL = {
  soc: {navn: 'Batteri', titel: 'Batterihistorik', under: 'Batteriets ladeniveau time for time', id: 'sensor.emhass_m_battery_soc', tal: 'Batteriniveau', e: '%', dec: 0, maks: 100, farver: ['#1b2f8f', '#2459e6', '#12b5e5', '#2dd4bf', '#b5f7d8']},
  sol: {med: st => st('text.wattlas_solprognose_entitet')?.state !== 'ingen', navn: 'Sol', titel: 'Solproduktion', under: 'Solcellernes produktion time for time', id: 'sensor.emhass_solproduktion_samlet', tal: 'Produceret', e: 'kWh', dec: 1, w: 1, farver: ['#5a3308', '#b86a08', '#f5a70b', '#fcd34d', '#fef3c7']},
  hus: {navn: 'Husforbrug', titel: 'Husets forbrug', under: 'Husets forbrug time for time', id: 'sensor.emhass_m_load_w_totalpower', tal: 'Brugt', e: 'kWh', dec: 1, w: 1, farver: ['#0b3b57', '#0e6f94', '#16a3c9', '#5fd3ea', '#d2f6fd']},
  bil: {navn: 'Elbil', titel: 'Elbilens opladning', under: 'Strøm til bilen time for time', id: 'sensor.wattlas_elbil_effekt', tal: 'Ladet i bilen', e: 'kWh', dec: 1, w: 1, farver: ['#35207a', '#5f3dc4', '#8b6cf0', '#b7a3fb', '#ebe5ff'],
    med: st => st('text.wattlas_elbil_entitet')?.state.includes('.')},
  andre: {navn: 'Forbrugere', titel: 'Fleksible forbrugere', under: 'Strøm til det, Wattlas tænder for dig, time for time', id: 'sensor.wattlas_forbrugere_effekt', tal: 'Brugt', e: 'kWh', dec: 1, w: 1, farver: ['#2b4207', '#4d7c0f', '#84cc16', '#bef264', '#f0fcd4'],
    med: st => [1, 2, 3].some(i => st(`switch.wattlas_forbruger${i}_aktiv`)?.state === 'on')},
  net: {navn: 'Elnet', titel: 'Købt og solgt strøm', under: 'Strøm fra og til elnettet time for time', id: 'sensor.emhass_m_grid_out_total_power', tal: 'Købt', negTal: 'Solgt', e: 'kWh', dec: 1, w: 1, farver: ['#5b1240', '#a81e6a', '#e8489c', '#f78ac2', '#fde0ef'], neg: ['#064e3b', '#0b7a55', '#23b981', '#6ee7b7', '#d6fbe9']},
  pris: {navn: 'Elpris', titel: 'Elprisen', under: 'Din købspris med tariffer og afgifter time for time', id: PRIS, tal: 'Elpris', negTal: 'Elpris', e: 'kr./kWh', dec: 2, farver: ['#27276f', '#4743c9', '#757bf3', '#a9b4fc', '#e4e8ff'], neg: ['#064e3b', '#0b7a55', '#23b981', '#6ee7b7', '#d6fbe9']},
};
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
/** Farven ved andelen a (0–1) af skalaen. */
export const farve = (stop, a) => { const x = Math.max(0, Math.min(1, a)) * (stop.length - 1), i = Math.min(stop.length - 2, Math.floor(x)), p = rgb(stop[i]), q = rgb(stop[i + 1]); return p.map((v, k) => v + (q[k] - v) * (x - i)); };
const css = c => `rgb(${c.map(v => Math.round(v * 255)).join(',')})`;

/** Statistikkens rækker → [[dato, 24 × {v, lo, hi} | null (ingen måling) | undefined (ikke sket endnu, eller før den første måling)]], ældste først. `tid`: ms → 'ÅÅÅÅ-MM-DDTtt' i husets tid. */
export function dage(rk, m, tid, nu) {
  const d = {};
  for (const x of rk || []) {
    if (typeof x.mean !== 'number' || !isFinite(x.mean)) continue;
    const k = v => typeof v !== 'number' ? null : m.maks ? Math.max(0, Math.min(m.maks, v)) : m.w ? v / 1000 : v, t = tid(x.start), r = d[t.slice(0, 10)] ||= Array(24).fill(null), h = Number(t.slice(11, 13));
    const ny = {v: k(x.mean), lo: k(x.min) ?? k(x.mean), hi: k(x.max) ?? k(x.mean)}, g = r[h];
    r[h] = g ? {v: (g.v + ny.v) / 2, lo: Math.min(g.lo, ny.lo), hi: Math.max(g.hi, ny.hi)} : ny;  // (timen, der findes to gange ved vintertid)
  }
  const foerst = Object.keys(d).sort()[0]; if (!foerst) return [];
  const nuT = tid(nu - 2 * 3600e3), idag = tid(nu).slice(0, 10), ud = [], fh = d[foerst].findIndex(Boolean);
  for (let x = foerst; x <= idag; x = plus(x, 1)) {  // (en hel dag uden målinger er et hul, ikke en dag, der springes over)
    const r = d[x] || Array(24).fill(null);
    ud.push([x, r.map((v, h) => v || (x === foerst && h < fh || `${x}T${to(h)}` > nuT ? undefined : null))]);
  }
  return ud;  // (statistikken for en time kommer først lidt efter, den er slut: derfor 2 timers snor, før den kaldes et hul)
}
/** Hændelsen (Tidligere hændelser på Anlægstjek), dagen hører til – kun dem, Wattlas selv har regnet sig frem til. */
export const afvigelse = (d, haendelser) => (haendelser || []).find(x => d >= x.fra && d <= x.til);
/** Nøgletal for de viste dage: [[navn, tekst, ikon]]. */
export function nogletal(k, ds, haendelser) {
  const m = MAAL[k], alle = ds.flatMap(([d, r]) => r.map((x, h) => x && {...x, d, h})).filter(Boolean); if (!alle.length) return [];
  const t = v => `${nf(v, m.dec)} ${m.e}`, hoej = alle.reduce((a, x) => x.hi > a.hi ? x : a), lav = alle.reduce((a, x) => x.lo < a.lo ? x : a), snit = alle.reduce((a, x) => a + x.v, 0) / alle.length, naar = x => `${kort(x.d)} kl. ${to(x.h)}`;
  if (k === 'soc') { const n = ds.filter(([d]) => afvigelse(d, haendelser)).length;
    return [['Højeste niveau', t(hoej.hi), 'mdi:battery-high', naar(hoej)], ['Laveste niveau', t(lav.lo), 'mdi:battery-low', naar(lav)], ['Gennemsnit', t(snit), 'mdi:chart-line-variant', `${ds.length} dage`], ['Dage med afvigelser', String(n), n ? 'mdi:alert-outline' : 'mdi:check-circle-outline', n ? 'lavere opladning end normalt' : 'ingen i perioden']]; }
  if (k === 'pris') return [['Højeste pris', t(hoej.hi), 'mdi:arrow-up', naar(hoej)], ['Laveste pris', t(lav.lo), 'mdi:arrow-down', naar(lav)], ['Gennemsnit', t(snit), 'mdi:chart-line-variant', `${ds.length} dage`]];
  const sum = f => `${nf(alle.reduce((a, x) => a + f(x.v), 0))} kWh`, top = alle.reduce((a, x) => x.v > a.v ? x : a);
  if (k === 'net') return [['Købt', sum(v => Math.max(0, v)), 'mdi:transmission-tower-import', `${ds.length} dage`], ['Solgt', sum(v => Math.max(0, -v)), 'mdi:transmission-tower-export', `${ds.length} dage`], ['Mest købt på en time', t(Math.max(0, top.v)), 'mdi:arrow-up', naar(top)]];
  return [['I alt', sum(v => v), 'mdi:sigma', `${ds.length} dage`], ['Mest på en time', t(top.v), 'mdi:arrow-up', naar(top)], ['Pr. dag', t(alle.reduce((a, x) => a + x.v, 0) / alle.length * 24), 'mdi:chart-line-variant', 'i gennemsnit']];
}
/** Skalaens top: batteriet altid 100 %, ellers et rundt tal over det højeste. */
export const top = (m, ds) => { if (m.maks) return m.maks; const h = Math.max(0.1, ...ds.flatMap(([, r]) => r.map(x => x ? Math.abs(x.v) : 0))), p = 10 ** Math.floor(Math.log10(h)); return p * [1, 1.2, 1.6, 2, 2.4, 3.2, 4, 5, 6, 8, 10].find(x => x * p >= h * 0.999); };
/** Så mange decimaler, at fjerdedelene af skalaen står rigtigt. */
export const dec = t => [0, 1, 2].find(d => Math.abs(t / 4 * 10 ** d - Math.round(t / 4 * 10 ** d)) < 1e-6) ?? 3;
/** Linjerne i boksen for én time: [[navn, tekst]]. Kun målte tal; `priser` er timeprisen fra samme statistik. */
export function boks(k, ds, di, h, haendelser, priser) {
  const m = MAAL[k], [d, r] = ds[di], x = r[h], u = utc(d), ud = {dag: `${DAG[u.getUTCDay()]} ${u.getUTCDate()}. ${MD[u.getUTCMonth()]}`, tid: `Kl. ${to(h)}.00–${to((h + 1) % 24)}.00`, linjer: [], note: ''};
  if (!x) { ud.linjer.push([m.tal, 'Ingen måling']); return ud; }
  ud.linjer.push([x.v < 0 && m.negTal || m.tal, `${nf(k === 'pris' ? x.v : Math.abs(x.v), m.dec)} ${m.e}`]);
  if (k === 'soc') { const f = h ? r[h - 1] : ds[di - 1]?.[1][23]; if (f) { const n = Math.round(x.v) - Math.round(f.v); ud.linjer.push(['Ændring fra timen før', `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n)} procentpoint`]); } }
  const p = k !== 'pris' && priser?.[`${d}T${to(h)}`]; if (typeof p === 'number') ud.linjer.push(['Elpris', `${nf(p, 2)} kr./kWh`]);
  const a = k === 'soc' && afvigelse(d, haendelser); if (a) ud.note = `Lavere opladning end normalt. Højst ${nf(a.hoejest)} %, plejer ca. ${nf(a.normalt)} %.`;
  return ud;
}

// ---------- matematik ----------
const gange = (a, b) => { const o = new Float32Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) o[i * 4 + j] = a[j] * b[i * 4] + a[4 + j] * b[i * 4 + 1] + a[8 + j] * b[i * 4 + 2] + a[12 + j] * b[i * 4 + 3]; return o; };
const norm = v => { const l = Math.hypot(...v) || 1; return v.map(x => x / l); }, kryds = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], prik = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const se = (o, m) => { const f = norm(o.map((v, i) => v - m[i])), r = norm(kryds([0, 1, 0], f)), u = kryds(f, r); return new Float32Array([r[0], u[0], f[0], 0, r[1], u[1], f[1], 0, r[2], u[2], f[2], 0, -prik(r, o), -prik(u, o), -prik(f, o), 1]); };
const persp = (f, a, n, b) => { const t = 1 / Math.tan(f / 2); return new Float32Array([t / a, 0, 0, 0, 0, t, 0, 0, 0, 0, (b + n) / (n - b), -1, 0, 0, 2 * b * n / (n - b), 0]); };
const orto = (r, t, n, f) => new Float32Array([1 / r, 0, 0, 0, 0, 1 / t, 0, 0, 0, 0, -2 / (f - n), 0, 0, 0, -(f + n) / (f - n), 1]);

// ---------- fladen ----------
/** Mellem to målinger b og c (a og d er naboerne, null = ingen): går præcis gennem målingerne og aldrig over eller under dem (monoton kubisk). */
export const mellem = (a, b, c, d, t) => { const e = c - b, h = (x, y) => x * y <= 0 ? 0 : 2 * x * y / (x + y), m = a === null ? e : h(b - a, e), n = d === null ? e : h(e, d - c), q = t * t, k = q * t;
  return b * (2 * k - 3 * q + 1) + c * (3 * q - 2 * k) + m * (k - 2 * q + t) + n * (k - q); };
/** Fladens punkter: v(dag, time) = målingen eller null. s og q: trin mellem to timer og to dage. NaN, hvor en af målingerne omkring punktet mangler – der tegnes intet. */
export function flade(N, v, s, q) {
  const K = 23 * s + 1, J = (N - 1) * q + 1, Z = new Float64Array(J * K).fill(NaN), g = (f, i, n) => i < 0 || i >= n ? null : f(i), nan = x => x === null || Number.isNaN(x) ? null : x;
  const punkt = (f, i, n, t) => { const b = f(i); if (!t || b === null) return b ?? NaN; const c = g(f, i + 1, n); return c === null ? NaN : mellem(g(f, i - 1, n), b, c, g(f, i + 2, n), t); };
  for (let i = 0; i < N; i++) for (let c = 0; c < K; c++) Z[i * q * K + c] = punkt(h => v(i, h), Math.floor(c / s), 24, c % s / s);
  for (let c = 0; c < K; c++) for (let j = 0; j < J; j++) if (j % q) Z[j * K + c] = punkt(i => nan(Z[i * q * K + c]), Math.floor(j / q), N, j % q / q);
  return {K, J, Z};
}
/** Trekanterne til grafikkortet. Et punkt er 8 tal: time, dag, højde (0–1), hældning (time, dag), værdi med fortegn, hvad (0 flade, 1 kant, 2 slør, 3 bånd), andel af højden. */
export function net(N, v, s, q, kurver) {
  const V = [], fast = [], sloer = [], n = () => V.length / 8, {K, J, Z} = flade(N, v, s, q), h = (j, c) => Math.abs(Z[j * K + c]), ok = (j, c) => j >= 0 && c >= 0 && j < J - 1 && c < K - 1 && [0, 1, K, K + 1].every(x => !Number.isNaN(Z[j * K + c + x]));
  const haeld = (f, a, n, d) => { const x = f(a), y = a > 0 ? f(a - 1) : NaN, z = a < n - 1 ? f(a + 1) : NaN; return Number.isNaN(y) ? Number.isNaN(z) ? 0 : (z - x) * d : Number.isNaN(z) ? (x - y) * d : (z - y) * d / 2; };
  const ramt = new Set(), id = new Map(), p = (j, c) => { const k = j * K + c; if (!id.has(k)) { id.set(k, n()); V.push(c / s, j / q, h(j, c), haeld(x => h(j, x), c, K, s), haeld(x => h(x, c), j, J, q), Z[k], 0, 1); } return id.get(k); };
  if (!kurver) for (let j = 0; j < J - 1; j++) for (let c = 0; c < K - 1; c++) { if (!ok(j, c)) continue; ramt.add(Math.floor(j / q)).add(Math.floor(j / q) + 1);
    fast.push(p(j, c), p(j + 1, c), p(j, c + 1), p(j, c + 1), p(j + 1, c), p(j + 1, c + 1));
    for (const [dj, dc, a, b] of [[-1, 0, [j, c + 1], [j, c]], [1, 0, [j + 1, c], [j + 1, c + 1]], [0, -1, [j, c], [j + 1, c]], [0, 1, [j + 1, c + 1], [j, c + 1]]]) { if (ok(j + dj, c + dc)) continue;
      const o = n(); for (const [x, y] of [a, b]) for (const t of [0, 1]) V.push(y / s, x / q, h(x, y) * t, dc, dj, Z[x * K + y], 1, t); fast.push(o, o + 2, o + 1, o + 1, o + 2, o + 3); } }
  // døgnkurverne – og i landskabet en dag, der ingen nabodag har at hænge sammen med
  for (let i = 0; i < N; i++) { const fra = sloer.length; if (!ramt.has(i)) for (let c = 0; c < K; c++) { const j = i * q; if (Number.isNaN(Z[j * K + c])) continue; const o = n(), g = haeld(x => h(j, x), c, K, s);
      for (const b of [-.13, .13]) V.push(c / s, i + b, h(j, c), g, b * 5, Z[j * K + c], 3, 1); for (const t of [0, 1]) V.push(c / s, i, h(j, c) * t, 0, 1, Z[j * K + c], 2, t);
      if (c < K - 1 && !Number.isNaN(Z[j * K + c + 1])) { fast.push(o, o + 1, o + 4, o + 4, o + 1, o + 5); sloer.push(o + 2, o + 6, o + 3, o + 3, o + 6, o + 7); } }
    sloer[`d${i}`] = [fra, sloer.length - fra]; }
  return {V: new Float32Array(V), I: new Uint16Array([...fast, ...sloer]), fast: fast.length, dage: Array.from({length: N}, (_, i) => sloer[`d${i}`])};
}

// ---------- WebGL ----------
const HOEJ = 7.2, FOV = 0.5, LYS = norm([-0.62, 1, 0.3]);  // højeste top, synsvinkel, lysets retning
const VS = `#version 300 es
layout(location=0) in vec4 a; layout(location=1) in vec4 b; uniform mat4 M; uniform vec4 D; out vec3 W, N; out vec2 C; flat out float k; out float v, r, F;
void main(){ C=a.xy; v=b.y; k=b.z; r=b.w; W=vec3((a.x-11.5)*D.x,a.z*D.z+.05,(a.y-D.w)*D.y); F=abs(v)*D.z-a.z*D.z;
  N=k>.5&&k<2.5?vec3(a.w,0.,b.x):vec3(-a.w*D.z/D.x,1.,k>2.5?b.x:-b.x*D.z/D.y); gl_Position=M*vec4(W,1.); }`;
const FS = `#version 300 es
precision highp float; precision highp sampler2DShadow;
in vec3 W, N; in vec2 C; flat in float k; in float v, r, F; uniform vec3 K, L, V, P[10]; uniform vec4 D; uniform mat4 S; uniform sampler2DShadow T; uniform float U; uniform int A; out vec4 o;
vec3 pal(float a){ int i=a<0.?5:0; float x=clamp(abs(a),0.,1.)*4., f=min(floor(x),3.); i+=int(f); return pow(mix(P[i],P[i+1],x-f),vec3(2.2)); }
float sk(vec3 w){ vec4 q=S*vec4(w,1.); vec3 c=q.xyz*.5+.5; c.z-=.0035; float s=0.; for(int i=-2;i<3;i++)for(int j=-2;j<3;j++) s+=texture(T,c+vec3(vec2(i,j)*U*1.5,0.)); return s/25.; }
float px(float x, float m){ return abs(x-m)/max(fwidth(x),1e-5); }
void main(){ float dg=floor(C.y+.5), va=V.z>0.?1.-smoothstep(.35,1.2,abs(C.y-V.y)):1., daemp=V.z>.75?mix(.42,1.,va):1.; bool adv=((A>>int(dg))&1)==1;
  vec3 g=normalize(K-W), n=normalize(N); if(dot(n,g)<0.&&k>.5) n=-n;
  if(k>1.5&&k<2.5){ float foran=V.z>.75&&(C.y-V.y)*sign(K.z)>.5?.18:1.; vec3 c=pal(v*r); float e=abs(dot(n,g)), a=(.10+.42*r*r)*foran*daemp; c=c*(.55+.5*r)+vec3(.10,.55,.75)*pow(r,10.)*.35; if(adv){ float q=1.-smoothstep(.0,.16,r); c=mix(c,vec3(.95,.38,.02),q*.9); a=max(a,q*.8*foran*daemp); }
    a*=mix(.5,1.,e); o=vec4(pow(c,vec3(1./2.2))*a,a); return; }
  vec3 b=pal(v), h=normalize(L+g); float s=mix(1.,sk(W+n*.14),.85), d=max(dot(n,L),0.)*s, f=max(dot(n,g),0.), fr=pow(1.-f,3.);
  vec3 c=b*(mix(.11,.22,n.y*.5+.5)+.70*d+.12*f); c=max(mix(vec3(dot(c,vec3(.21,.72,.07))),c,1.18),0.); c+=(vec3(.02,.22,.30)+.75*b)*pow(max(dot(n,h),0.),36.)*.42*s+vec3(.10,.55,.75)*fr*.22; float a=.9;
  if(k>.5&&k<1.5){ c=pal(v*r)*(.12+.46*r)*(.75+.5*max(dot(n,L),0.)); c+=b*.8*(1.-smoothstep(0.,2.,abs(F)/max(fwidth(F),1e-5))); a=mix(.78,.96,r); }
  else if(k<.5){ vec2 w=fwidth(C), l=abs(fract(C-.5)-.5)/max(w,vec2(1e-5)), tyk=smoothstep(vec2(.55),vec2(.12),w); float t=abs(fract(C.x/6.-.5)-.5)*6./max(w.x,1e-5);
    float q=max((1.-smoothstep(.2,1.5,l.x))*tyk.x*.26,(1.-smoothstep(.2,1.5,l.y))*tyk.y*.42); q=max(q,(1.-smoothstep(.4,1.8,t))*.4); c+=(vec3(.08,.66,.90)*.75+b*.5)*q*(.5+.5*s); }
  else { c*=1.15; c+=b*.22; if(V.z>.75&&(C.y-V.y)*sign(K.z)>.6) daemp*=.5; }
  if(adv&&k<.5){ float q=px(C.y,dg); c=mix(c,vec3(1.,.40,.02),(1.-smoothstep(.8,2.4,q))*.95)+vec3(.9,.30,.01)*exp(-q*.22)*.16; }
  c*=daemp; if(V.z>0.&&k<.5){ float q=px(C.y,V.y), m=px(C.x,V.x); c+=vec3(.75,.95,1.)*((1.-smoothstep(.8,2.6,q))*.85+exp(-q*.16)*.12+(1.-smoothstep(.4,1.8,m))*.30)*V.z; }
  o=vec4(pow(c,vec3(1./2.2))*a,a); }`;
const VP = `#version 300 es
layout(location=0) in vec2 a; layout(location=1) in vec3 q; layout(location=2) in vec3 u; layout(location=3) in vec3 w; layout(location=4) in vec2 t;
uniform mat4 M; out vec3 W; out vec2 X, Z; flat out vec2 Y; void main(){ W=q+u*a.x+w*a.y; X=a; Z=vec2(length(u),length(w)); Y=t; gl_Position=M*vec4(W,1.); }`;
const FP = `#version 300 es
precision highp float; precision highp sampler2DShadow; in vec3 W; in vec2 X, Z; flat in vec2 Y; uniform mat4 S; uniform sampler2DShadow T; uniform float U; uniform vec4 D; uniform vec2 G; out vec4 o;
float li(float x){ float w=fwidth(x); return 1.-smoothstep(0.,1.15,abs(fract(x-.5)-.5)/max(w,1e-4)); }
float sk(vec3 w){ vec4 q=S*vec4(w,1.); vec3 c=q.xyz*.5+.5; c.z-=.002; float s=0.; for(int i=-2;i<3;i++)for(int j=-2;j<3;j++) s+=texture(T,c+vec3(vec2(i,j)*U*2.4,0.)); return s/25.; }
void main(){ vec3 c=vec3(0.); float a=0.; vec2 k=min(X,1.-X)*Z;
  if(Y.x<.5){ vec2 e=smoothstep(vec2(0.),vec2(2.2),k); float i=e.x*e.y, g=0.;
    if(abs(W.x)<=G.x+.01&&abs(W.z)<=G.y+.01) g=max(li((W.x/D.x+11.5)/3.)*.34,li(W.z/D.y+D.w)*.15);
    float s=(1.-sk(W+vec3(0.,.02,0.)))*.6; vec3 b=vec3(.035,.085,.16); a=.55*i; c=b*a; c*=1.-s; a=a+(1.-a)*s*i; c+=vec3(.22,.72,.90)*g*i; a=min(1.,a+g*i*.6); }
  else if(Y.x<1.5){ float g=li(X.y*4.)*.36, e=1.-smoothstep(0.,.05,k.x); vec3 b=vec3(.05,.13,.24); a=.20*(1.-X.y*.7); c=b*a+vec3(.22,.72,.90)*(g+.22*e)*(1.-.35*X.y); a=min(1.,a+g*.5); }
  else if(Y.x<2.5){ float r=min(k.x,k.y), d=step(.5,fract((W.x+W.z)*2.6)), q=1.-smoothstep(.035,.07,r); a=max(q*.55,d*.20); c=vec3(.55,.66,.80)*a; }
  else { float r=min(k.x,k.y), q=1.-smoothstep(.04,.10,r); a=(.20+.65*q)*Y.y; c=vec3(.98,.62,.10)*a; }
  o=vec4(c,a); }`;

/** Alt, der taler med grafikkortet. Kaster en fejl, hvis WebGL2 ikke findes – så vises varmekortet. */
class Scene {
  constructor(canvas, lille) {
    const gl = this.gl = canvas.getContext('webgl2', {alpha: true, antialias: true, powerPreference: 'low-power', failIfMajorPerformanceCaveat: false}); if (!gl) throw new Error('WebGL2 findes ikke');
    const prog = (v, f) => { const p = gl.createProgram(); for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); gl.deleteShader(x); }
      gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(gl.getProgramInfoLog(p)); const u = {}; for (const k of ['M', 'D', 'K', 'L', 'V', 'P', 'S', 'T', 'U', 'A', 'G']) u[k] = gl.getUniformLocation(p, k); return {p, u}; };
    this.s = prog(VS, FS); this.d = prog(VS, '#version 300 es\nprecision lowp float; out vec4 o; void main(){ o=vec4(1.); }'); this.f = prog(VP, FP);
    const buf = (t, data) => { const b = gl.createBuffer(); gl.bindBuffer(t, b); if (data) gl.bufferData(t, data, gl.STATIC_DRAW); return b; }, led = (l, n, st, o, inst) => { gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, gl.FLOAT, false, st * 4, o * 4); if (inst) gl.vertexAttribDivisor(l, 1); };
    this.va = gl.createVertexArray(); gl.bindVertexArray(this.va); this.vb = buf(gl.ARRAY_BUFFER); led(0, 4, 8, 0); led(1, 4, 8, 4); this.eb = buf(gl.ELEMENT_ARRAY_BUFFER);
    this.vp = gl.createVertexArray(); gl.bindVertexArray(this.vp); buf(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1])); led(0, 2, 2, 0); this.pb = buf(gl.ARRAY_BUFFER); led(1, 3, 11, 0, 1); led(2, 3, 11, 3, 1); led(3, 3, 11, 6, 1); led(4, 2, 11, 9, 1); gl.bindVertexArray(null);
    const z = this.z = lille ? 1024 : 2048; this.t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, this.t); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, z, z);
    for (const [k, x] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL]]) gl.texParameteri(gl.TEXTURE_2D, k, x);
    this.fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, this.fb); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, this.t, 0); gl.drawBuffers([gl.NONE]); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  /** Nye tal: trekanterne fra net(). */
  form(m) { const gl = this.gl; this.m = m; gl.bindVertexArray(this.va); gl.bindBuffer(gl.ARRAY_BUFFER, this.vb); gl.bufferData(gl.ARRAY_BUFFER, m.V, gl.DYNAMIC_DRAW); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.I, gl.DYNAMIC_DRAW); gl.bindVertexArray(null); }
  /** D: bredde pr. time, pr. dag, højde og midterste dag; plader: 11 tal pr. flade (gulv, vægge, huller, afvigelser); valg: time, dag, styrke; afv: dagene med afvigelser som bit. */
  tegn({M, oeje, plader, D, bred, dyb, farver, valg, afv, nySkygge}) {
    const gl = this.gl, c = gl.canvas, m = this.m, r = Math.hypot(bred, dyb) + 1.5, S = this.S = nySkygge || !this.S ? gange(orto(r, r * 0.9, 1, 70), se(LYS.map(v => v * 34), [0, D[2] * 0.3, 0])) : this.S;
    gl.enable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(true); gl.depthFunc(gl.LEQUAL); gl.bindBuffer(gl.ARRAY_BUFFER, this.pb); gl.bufferData(gl.ARRAY_BUFFER, plader, gl.DYNAMIC_DRAW);
    const faste = (p, x) => { gl.useProgram(p.p); gl.uniformMatrix4fv(p.u.M, false, x); gl.uniform4fv(p.u.D, D); gl.bindVertexArray(this.va); gl.drawElements(gl.TRIANGLES, m.fast, gl.UNSIGNED_SHORT, 0); }; gl.activeTexture(gl.TEXTURE0);
    if (nySkygge) { gl.bindTexture(gl.TEXTURE_2D, null); gl.bindFramebuffer(gl.FRAMEBUFFER, this.fb); gl.viewport(0, 0, this.z, this.z); gl.clear(gl.DEPTH_BUFFER_BIT); faste(this.d, S); gl.bindFramebuffer(gl.FRAMEBUFFER, null); }
    gl.viewport(0, 0, c.width, c.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.bindTexture(gl.TEXTURE_2D, this.t);
    for (const p of [this.f, this.s]) { gl.useProgram(p.p); gl.uniformMatrix4fv(p.u.S, false, S); gl.uniform1i(p.u.T, 0); gl.uniform1f(p.u.U, 1 / this.z); gl.uniform4fv(p.u.D, D); }
    gl.useProgram(this.f.p); gl.uniformMatrix4fv(this.f.u.M, false, M); gl.uniform2f(this.f.u.G, bred, dyb); gl.depthMask(false); gl.bindVertexArray(this.vp); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, plader.length / 11); gl.depthMask(true);
    const u = this.s.u; gl.useProgram(this.s.p); gl.uniform3fv(u.K, oeje); gl.uniform3fv(u.L, LYS); gl.uniform3fv(u.V, valg); gl.uniform3fv(u.P, farver); gl.uniform1i(u.A, afv);
    gl.colorMask(false, false, false, false); faste(this.d, M); gl.colorMask(true, true, true, true); faste(this.s, M);  // (dybden først: ellers skinner en bakke igennem den foran)
    gl.depthMask(false); for (const i of m.dage.map((_, i) => i).sort((a, b) => Math.abs((b - D[3]) * D[1] - oeje[2]) - Math.abs((a - D[3]) * D[1] - oeje[2]))) if (m.dage[i][1]) gl.drawElements(gl.TRIANGLES, m.dage[i][1], gl.UNSIGNED_SHORT, (m.fast + m.dage[i][0]) * 2);
    gl.depthMask(true); gl.bindVertexArray(null);
  }
  luk() { this.gl.getExtension('WEBGL_lose_context')?.loseContext(); this.gl.canvas.width = this.gl.canvas.height = 1; }  // (frigiver alt på én gang)
}

// ---------- elementet ----------
const blid = t => 1 - (1 - t) ** 3, RO = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const START = {az: -0.5, el: 0.52, zoom: 1, sx: 0, sy: 0};
const ikon = (i, s = '') => `<ha-icon icon="${i}"${s}></ha-icon>`;
export class Graf3d extends (globalThis.HTMLElement || Object) {
  constructor() {
    super(); this.maal = 'soc'; this.periode = 14; this.visning = 'land'; this.kam = {...START}; this.data = {}; this.hentet = {}; this.haendelser = []; this.valgt = null; this.peg = null; this.billeder = 0; this.v = 1;
    if (!globalThis.document) return;
    const r = this.attachShadow({mode: 'open'}); r.innerHTML = `<style>${CSS}</style><div class="ramme" popover="auto">
      <div class="top"><div class="ti"><h3></h3><p></p></div><div class="knap"><div class="seg pe" role="group" aria-label="Periode"></div><div class="seg vi" role="group" aria-label="Visning"></div>
        <button class="ik" data-k="nul" title="Nulstil kamera" aria-label="Nulstil kamera">${ikon('mdi:restore')}</button><button class="ik" data-k="fuld" title="Fuldskærm" aria-label="Fuldskærm">${ikon('mdi:fullscreen')}</button></div></div>
      <div class="seg ma" role="group" aria-label="Måling"></div><div class="tal"></div>
      <div class="scene"><div class="led"></div><svg class="linje"><path/></svg><div class="prik" hidden><i></i></div><div class="kort"></div><div class="boks" role="status" hidden></div><button class="faerdig" data-k="faerdig" hidden>Færdig</button><div class="besked">Henter målinger …</div></div>
      <div class="bund"><div class="skala"></div><div class="tegn"></div><p class="tip"></p></div></div>`;
    const q = s => r.querySelector(s); this.el = {ramme: q('.ramme'), scene: q('.scene'), led: q('.led'), kort: q('.kort'), boks: q('.boks'), prik: q('.prik'), linje: q('.linje path'), besked: q('.besked'), faerdig: q('.faerdig')};
    this.el.scene.tabIndex = 0; r.addEventListener('click', e => { const k = e.target.closest('button')?.dataset; if (k?.k) this.knap(k.k, k.v); });
    this.styring(); this.el.ramme.addEventListener('toggle', e => { if (e.newState === 'closed') this.fuldUd(); });
    document.addEventListener('fullscreenchange', this._fs = () => { if (!document.fullscreenElement) this.fuldUd(); });
    this.ro = new ResizeObserver(() => this.tegn()); this.io = new IntersectionObserver(x => { this.synlig = x.at(-1).isIntersecting; if (this.synlig) { this.hent(); this.tegn(); } }, {rootMargin: '150px'});
  }
  // siden tegner sig selv om hele tiden og flytter elementet: først når det har været væk i 2 sekunder, gives grafikkortets hukommelse fri
  connectedCallback() { clearTimeout(this._luk); this.ro.observe(this.el.scene); this.io.observe(this); document.addEventListener('fullscreenchange', this._fs); this.tegn(); }
  disconnectedCallback() { this.fuldUd(); this.ro.disconnect(); this.io.disconnect(); document.removeEventListener('fullscreenchange', this._fs); clearTimeout(this._luk); this._luk = setTimeout(() => this.isConnected || this.luk(), 2000); }
  luk() { cancelAnimationFrame(this._raf); clearTimeout(this._ro); this._raf = 0; this.synlig = false; this.aktiv(false); this.gl3?.luk(); this.gl3 = null; this.canvas?.remove(); this.canvas = null; }

  /** Kaldes af siden ved hver opdatering. Henter højst én gang i timen, og kun når grafen kan ses. */
  set hass(h) {
    this._hass = h; const s = JSON.stringify((h.states['sensor.wattlas_anlaegstjek']?.attributes?.tidligere || []).map(x => [x.fra, x.til, x.hoejest, x.normalt]));
    if (s !== this._hs) { this._hs = s; this.haendelser = JSON.parse(s).map(([fra, til, hoejest, normalt]) => ({fra, til, hoejest, normalt})); this.ny(); }
    if (this.synlig) this.hent();
  }
  tid(ms) {
    if (!this._f || this._tz !== this._hass.config?.time_zone) this._f = new Intl.DateTimeFormat('sv-SE', {timeZone: this._tz = this._hass.config?.time_zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23'});
    const p = Object.fromEntries(this._f.formatToParts(new Date(ms)).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}T${p.hour}`;
  }
  async hent() {
    const k = this.maal, ids = [MAAL[k].id, PRIS].filter((x, i, a) => a.indexOf(x) === i && Date.now() >= (this.hentet[x] || 0)); if (!this._hass || !ids.length) return;
    for (const x of ids) this.hentet[x] = Date.now() + MAX_GEM;
    try {
      const r = await this._hass.callWS({type: 'recorder/statistics_during_period', start_time: new Date(Date.now() - BAGUD_DAGE * 864e5).toISOString(), statistic_ids: ids, period: 'hour', types: ['mean', 'min', 'max']}) || {};
      for (const n in MAAL) if (ids.includes(MAAL[n].id)) this.data[n] = dage(r[MAAL[n].id], MAAL[n], x => this.tid(x), Date.now());
      if (ids.includes(PRIS)) this.priser = Object.fromEntries((r[PRIS] || []).filter(x => typeof x.mean === 'number').map(x => [this.tid(x.start), x.mean]));
      this.fejl = false;
    } catch (e) { for (const x of ids) this.hentet[x] = Date.now() + FEJL_GEM; this.fejl = !this.data[k]?.length; }
    if (k === this.maal) this.ny();
  }
  get ds() { return (this.data[this.maal] || []).slice(-this.periode); }

  knap(k, v) {
    if (k === 'periode') { this.periode = Number(v); this.valgt = this.peg = null; this.ny(true); }
    else if (k === 'maal') { this.maal = v; this.valgt = this.peg = null; this.ny(true); this.hent(); }
    else if (k === 'vis') this.skift(v);
    else if (k === 'nul') this.glid({...START}, 450);
    else if (k === 'fuld') this.el.ramme.classList.contains('fuld') ? this.fuldUd() : this.fuldInd();
    else if (k === 'faerdig') this.aktiv(false);
  }
  fuldInd() { const r = this.el.ramme; r.classList.add('fuld');  // (ellers popover: øverste lag, også i apps, der ikke kan fuldskærm)
    const pop = () => { try { r.showPopover(); } catch (e) { /* gammel browser: fylder kun kortet */ } };
    if (document.fullscreenEnabled && r.requestFullscreen) r.requestFullscreen().catch(pop); else pop(); this.ny(); }
  fuldUd() { const r = this.el.ramme; if (!r.classList.contains('fuld')) return; r.classList.remove('fuld'); if (this.shadowRoot.fullscreenElement) document.exitFullscreen(); try { r.hidePopover(); } catch (e) { /* var ikke åben */ } this.ny(); }
  /** Landskab, kurver og varmekort. Mod varmekortet løftes kameraet op over fladen, mens den synker sammen, og felterne tones frem. */
  skift(v) {
    if (v === this.visning) return; const s = this.el.scene, varm = v === 'varme', foer = this.visning; this.visning = v; this.aktiv(false); this.tip(); this.ny();
    if (RO() || !this.gl3) { s.classList.toggle('varm', varm); this.flad = varm ? 1 : 0; this.tegn(); return; }
    if (!varm) s.classList.remove('varm'); if (varm !== (foer === 'varme')) this.animer('flad', varm ? 1 : 0, 420, () => s.classList.toggle('varm', this.visning === 'varme'));
    else { this.canvas.animate([{opacity: .15}, {opacity: 1}], {duration: 320, easing: 'ease-out'}); this.tegn(); }
  }
  animer(k, til, ms, slut) { this.an ||= {}; this.an[k] = {fra: this[k] ?? 0, til, t: performance.now(), ms, slut}; this.tegn(); }
  glid(til, ms) { if (RO()) { this.kam = til; this.tegn(); return; } this.kam.az = Math.atan2(Math.sin(this.kam.az), Math.cos(this.kam.az)); this._fra = {...this.kam}; this._til = til; this.gl = 0; this.animer('gl', 1, ms); }

  /** Nye tal eller et nyt valg: knapper, nøgletal, varmekort og fladens højder. `glid`: fladen glider til de nye højder (aldrig ved en almindelig opdatering). */
  ny(glid) {
    if (!globalThis.document || !this._hass) return; const m = MAAL[this.maal], ds = this.ds, r = this.shadowRoot, q = s => r.querySelector(s), st = e => this._hass.states[e], alle = this.data[this.maal] || [];
    const fk = r.activeElement?.dataset;
    const seg = (s, k, l, v) => { q(s).innerHTML = l.map(([a, t, i, av]) => `<button data-k="${k}" data-v="${a}" title="${t}" aria-label="${t}" class="${String(a) === String(v) ? 'on' : ''}" aria-pressed="${String(a) === String(v)}"${av ? ' disabled' : ''}>${i ? ikon(i) : ''}<span>${t}</span></button>`).join(''); };
    q('h3').innerHTML = `${ikon('mdi:cube-scan')}${m.titel} ${this.visning === 'varme' ? 'som varmekort' : 'i 3D'}`; q('.ti p').textContent = m.under;
    seg('.pe', 'periode', [[7, '7 dage'], [14, '14 dage', '', alle.length && alle.length <= 7], [30, '30 dage', '', alle.length && alle.length <= 14]], alle.length && alle.length <= 7 ? 7 : alle.length && alle.length <= 14 ? Math.min(14, this.periode) : this.periode);
    seg('.vi', 'vis', this.ingenGl ? [['varme', 'Varmekort', 'mdi:grid']] : [['land', '3D-landskab', 'mdi:terrain'], ['kurver', 'Døgnkurver', 'mdi:chart-multiline'], ['varme', 'Varmekort', 'mdi:grid']], this.visning);
    seg('.ma', 'maal', Object.entries(MAAL).filter(([, x]) => st(x.id) && (!x.med || x.med(st))).map(([k, x]) => [k, x.navn]), this.maal);
    if (fk?.v) q(`[data-k="${fk.k}"][data-v="${fk.v}"]`)?.focus({preventScroll: true});  // (knapperne er lavet om: tastaturets plads bliver)
    q('[data-k=nul]').hidden = this.visning === 'varme'; q('[data-k=fuld]').innerHTML = ikon(this.el.ramme.classList.contains('fuld') ? 'mdi:fullscreen-exit' : 'mdi:fullscreen');
    const t = this.hoejest = top(m, ds), afv = this.maal === 'soc' && ds.some(([d]) => afvigelse(d, this.haendelser)), hul = ds.some(([, r]) => r.includes(null));
    q('.tal').innerHTML = nogletal(this.maal, ds, this.haendelser).map(([n, v, i, u]) => `<div class="nt${n.startsWith('Dage') && v !== '0' ? ' adv' : ''}">${ikon(i)}<div><b>${v}</b><span>${n}</span><em>${u}</em></div></div>`).join('');
    const skala = (f, a, b) => `<div class="sk"><i style="background:linear-gradient(90deg,${f.join(',')})"></i><div>${[0, .25, .5, .75, 1].map(x => `<span>${a}${nf(t * x, dec(t))}${m.maks ? ' %' : ''}</span>`).join('')}</div>${b ? `<em>${b}</em>` : ''}</div>`;
    const neg = m.neg && ds.some(([, r]) => r.some(x => x?.v < 0)); q('.skala').innerHTML = !ds.length ? '' : (neg ? skala(m.neg, this.maal === 'pris' ? '−' : '', this.maal === 'pris' ? 'kr./kWh under 0' : 'Solgt, kWh') : '') + skala(m.farver, '', m.maks ? '' : this.maal === 'net' ? 'Købt, kWh' : m.e);
    q('.tegn').innerHTML = (afv ? '<span><i class="a"></i>Dag med lavere opladning end normalt</span>' : '') + (hul ? '<span><i class="h"></i>Ingen måling</span>' : '');
    this.el.besked.textContent = ds.length ? '' : this.fejl ? 'Målingerne kunne ikke hentes. Wattlas prøver igen om 5 minutter.' : this.data[this.maal] ? 'Der er ingen målinger endnu.' : 'Henter målinger …'; this.el.besked.hidden = !!ds.length;
    this.el.scene.setAttribute('aria-label', `${m.titel} time for time. Højest pr. dag: ${ds.map(([d, r]) => `${kort(d)} ${r.some(Boolean) ? `${nf(Math.max(...r.filter(Boolean).map(x => Math.abs(x.v))), m.dec)} ${m.e}` : 'ingen målinger'}`).join(', ')}. Brug piletasterne for at se en time.`);
    this.varmekort(ds, m, t);
    // målingernes højde (med fortegn, 1 = skalaens top); de gamle huskes, så fladen kan glide til de nye
    const z = ds.length, foer = new Map((this.mk || []).filter(x => x && !x.tom).map(x => [x.k, this.hoejde(x)])); this.celle = z > 20 ? .86 : z > 9 ? 1.2 : 1.9;
    this.mk = ds.flatMap(([d, r], i) => r.map((x, h) => x === undefined ? null : {k: `${d}T${h}`, i, h, tom: !x, til: x ? x.v / t : 0})); for (const x of this.mk) if (x) x.fra = foer.get(x.k) ?? 0;
    this.afv = this.maal === 'soc' ? ds.reduce((a, [d], i) => afvigelse(d, this.haendelser) ? a | 1 << i : a, 0) : 0; this.farver = [...m.farver, ...(m.neg || m.farver)].flatMap(rgb);
    const foerste = !this._vist && ds.length; if (foerste) this._vist = true;
    if ((foerste || glid) && !RO()) { this.v = 0; this.animer('v', 1, foerste ? 900 : 520); } else if (!this.an?.v) this.v = 1;
    const v = this.valgt, i = v && ds.findIndex(([d]) => d === v.d);  // (ved midnat rykker dagene en plads: den valgte dag følger med)
    this.nyForm = true; this.vaelg(v && i >= 0 ? {i, h: v.h} : null, true); this.tegn();
  }
  /** Målingens højde lige nu: en blød bølge fra det ene hjørne til det andet. */
  hoejde(x) { const d = (x.h / 23 + x.i / Math.max(1, this.ds.length - 1)) / 2 * .45, t = blid(Math.max(0, Math.min(1, ((this.v ?? 1) - d) / .55))); return x.fra + (x.til - x.fra) * t; }
  /** Stedet i rummet for en time på en dag. */
  sted(i, h, y) { const [dx, ce, H, n] = this.D; return [(h - 11.5) * dx, y * H + .05, (i - n) * ce]; }
  maalt(i, h) { const x = this.mk[i * 24 + h]; return x && !x.tom ? x : null; }

  varmekort(ds, m, t) {
    const l = this.lille; this.el.kort.style.setProperty('--n', ds.length || 1);
    this.el.kort.innerHTML = ds.map(([d, r], i) => { const a = this.maal === 'soc' && afvigelse(d, this.haendelser), u = DAG[utc(d).getUTCDay()].slice(0, 3);
      return `<span class="d${a ? ' adv' : ''}">${a ? ikon('mdi:information-outline') : ''}${l ? '' : `<small>${u}</small> `}${kort(d)}</span><div class="r${a ? ' adv' : ''}">${r.map((x, h) => `<i data-i="${i}" data-h="${h}" class="${x === undefined ? 'u' : x ? '' : 'h'}"${x ? ` style="background:${css(farve(x.v < 0 && m.neg || m.farver, Math.abs(x.v) / t))}"` : ''}></i>`).join('')}</div>`; }).join('')
      + `<span></span><div class="t">${[...Array(24).keys()].map(h => `<span>${h % (l ? 6 : 3) ? '' : l ? to(h) : to(h) + '.00'}</span>`).join('')}</div>`;
  }

  // ---------- valg og boks ----------
  vaelg(v, stille) {
    const ds = this.ds; if (v && (!ds[v.i] || ds[v.i][1][v.h] === undefined)) v = null; this.valgt = v && {i: v.i, h: v.h, d: ds[v.i][0]}; if (!stille && v) this.peg = null; this.boks(); this.tegn();
  }
  boks() {
    const v = this.valgt || this.peg, b = this.el.boks, ds = this.ds; this.shadowRoot.querySelectorAll('.kort .v').forEach(x => x.classList.remove('v'));
    if (!v || !ds[v.i]) { b.hidden = true; this.placer(); return; }
    const x = boks(this.maal, ds, v.i, v.h, this.haendelser, this.priser), [n, t] = x.linjer[0]; this.shadowRoot.querySelector(`.kort i[data-i="${v.i}"][data-h="${v.h}"]`)?.classList.add('v');
    b.innerHTML = `<b>${esc(x.dag)}</b><span>${x.tid}</span><div class="st"><em>${esc(n)}</em><strong>${esc(t)}</strong></div>${x.linjer.slice(1).map(([a, c]) => `<div><em>${esc(a)}</em><strong>${esc(c)}</strong></div>`).join('')}${x.note ? `<p>${ikon('mdi:information-outline')}${esc(x.note)}</p>` : ''}`;
    b.hidden = false; b.classList.toggle('fast', !!this.valgt); this.placer();
  }
  /** Boksen holdes inden for scenen og ved siden af timen – på en smal skærm øverst, over landskabet. */
  placer() {
    const v = this.valgt || this.peg, b = this.el.boks, s = this.el.scene, p = this.el.prik; p.hidden = true; this.el.linje.removeAttribute('d'); if (!v || b.hidden) return; let x, y;
    if (this.visning !== 'varme' && this.P) { const m = this.maalt(v.i, v.h); [x, y] = this.P(this.sted(v.i, v.h, m ? Math.abs(this.hoejde(m)) : 0)); const f = this.P(this.sted(v.i, v.h, 0)); p.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`; p.style.height = `${Math.max(0, f[1] - y).toFixed(1)}px`; p.hidden = false; this.el.linje.setAttribute('d', this.dagslinje(v.i)); }
    else { const c = this.shadowRoot.querySelector('.kort .v')?.getBoundingClientRect(), o = s.getBoundingClientRect(); if (!c) return; x = c.x - o.x + c.width / 2; y = c.y - o.y; }
    const W = s.clientWidth, H = s.clientHeight, w = b.offsetWidth, h = b.offsetHeight, hoejre = x + 22 + w < W - 8;
    let l = hoejre ? x + 22 : x - 22 - w, o = y - h * .6; if (l < 8) { l = Math.max(8, Math.min(W - w - 8, x - w / 2)); o = this.visning !== 'varme' ? 8 : y - h - 18 > 8 ? y - h - 18 : y + 26; }
    b.style.transform = `translate(${Math.round(l)}px,${Math.round(Math.max(8, Math.min(H - h - 8, o)))}px)`;
  }

  /** Den valgte dags kurve oven på billedet, så den også kan følges bag en bakke. */
  dagslinje(i) { const {Z} = flade(1, (_, h) => { const x = this.maalt(i, h); return x && Math.abs(this.hoejde(x)); }, 4, 1); let ny = true;
    return [...Z].map((y, c) => { if (Number.isNaN(y)) { ny = true; return ''; } const q = this.P(this.sted(i, c / 4, y)).map(x => x.toFixed(1)).join(), s = (ny ? 'M' : 'L') + q; ny = false; return s; }).join(''); }

  // ---------- mus, fingre og taster ----------
  aktiv(til) { if (this._aktiv === til) return; this._aktiv = til; this.el.scene.classList.toggle('aktiv', til); this.el.faerdig.hidden = !(til && this._finger); this.tip(); }
  tip() { const f = matchMedia('(pointer: coarse)').matches; this.shadowRoot.querySelector('.tip').textContent = (this.visning === 'land' ? 'Fladen går præcis gennem hver times måling og er kun trukket op imellem dem. ' : '') + (this.visning === 'varme' ? `${f ? 'Tryk på' : 'Peg på'} et felt for at se timen.` : f ? this._aktiv ? 'Træk for at dreje. Knib med to fingre for at zoome. Tryk Færdig for at rulle på siden igen.' : 'Tryk på grafen for at se en time og slå drejning til.' : 'Træk for at dreje. Klik på en time for at fastholde den. Efter et klik kan du zoome med hjulet.'); }
  styring() {
    const s = this.el.scene, p = new Map(); let start = null, afst = 0, flyt = 0;
    const pt = e => { const r = s.getBoundingClientRect(); return [e.clientX - r.x, e.clientY - r.y]; }, ui = e => e.target.closest('button,.boks');
    s.addEventListener('pointerdown', e => { if (ui(e) || e.button) return; this._finger = e.pointerType !== 'mouse'; p.set(e.pointerId, pt(e)); flyt = 0; start = {...this.kam, p: pt(e)}; delete this.an?.gl; if (p.size === 2) { const [a, b] = [...p.values()]; afst = Math.hypot(a[0] - b[0], a[1] - b[1]); start.zoom = this.kam.zoom; } });
    s.addEventListener('pointermove', e => {
      const q = pt(e);
      if (!p.has(e.pointerId)) { if (e.pointerType === 'mouse' && !this.valgt) this.pegPaa(ui(e) ? null : this.find(q, e)); return; }
      p.set(e.pointerId, q); flyt = Math.max(flyt, Math.hypot(q[0] - start.p[0], q[1] - start.p[1])); if (this.visning === 'varme' || flyt < 5) return;
      if (p.size === 2) { const [a, b] = [...p.values()]; this.zoom(start.zoom * Math.hypot(a[0] - b[0], a[1] - b[1]) / (afst || 1), [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); return; }
      if (!s.hasPointerCapture(e.pointerId)) s.setPointerCapture(e.pointerId);
      this.kam.az = start.az - (q[0] - start.p[0]) * .0075; if (!this._finger || this._aktiv) this.kam.el = Math.max(.14, Math.min(1.35, start.el + (q[1] - start.p[1]) * .006)); this.tegn();
    });
    const op = e => { if (!p.delete(e.pointerId)) return; if (p.size) { start = {...this.kam, p: [...p.values()][0]}; return; }
      if (e.type === 'pointerup' && flyt < 6) { const f = this.find(pt(e), e), v = this.valgt; this.aktiv(this.visning !== 'varme'); this.peg = null; this.vaelg(f && v && f.i === v.i && f.h === v.h ? null : f); } };
    s.addEventListener('pointerup', op); s.addEventListener('pointercancel', op);
    s.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse' && !p.size) { this.pegPaa(null); this.aktiv(false); } });
    s.addEventListener('wheel', e => { if (!this._aktiv || this.visning === 'varme') return; e.preventDefault(); this.zoom(this.kam.zoom * Math.exp(-e.deltaY * (e.deltaMode ? .04 : .0014)), pt(e)); }, {passive: false});
    s.addEventListener('keydown', e => { const f = {ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0]}[e.key], ds = this.ds; if (e.key === 'Escape' && this.valgt) { e.stopPropagation(); this.vaelg(null); return; } if (e.key === '+' || e.key === '-') { this.zoom(this.kam.zoom * (e.key === '+' ? 1.15 : 1 / 1.15)); return; } if (!f || !ds.length) return; e.preventDefault();
      const v = this.valgt || {i: ds.length - 1, h: -1}; if (!this.valgt) { const h = ds.at(-1)[1].findLastIndex(Boolean); this.vaelg({i: v.i, h: Math.max(0, h)}); return; } const n = {i: Math.max(0, Math.min(ds.length - 1, v.i + f[0])), h: Math.max(0, Math.min(23, v.h + f[1]))}; if (ds[n.i][1][n.h] !== undefined) this.vaelg(n); });
  }
  pegPaa(f) { if (f?.i === this.peg?.i && f?.h === this.peg?.h) return; this.peg = f; if (!this.valgt) { this.boks(); this.tegn(); } }
  zoom(z, [x, y] = [this.el.scene.clientWidth / 2, this.el.scene.clientHeight / 2]) {  // punktet under markøren bliver stående
    z = Math.max(.8, Math.min(5, z)); const k = z / this.kam.zoom, nx = x / this.el.scene.clientWidth * 2 - 1, ny = 1 - y / this.el.scene.clientHeight * 2; let {sx, sy} = this.kam; sx = nx - (nx - sx) * k; sy = ny - (ny - sy) * k; const g = Math.max(0, z - 1);
    Object.assign(this.kam, {zoom: z, sx: Math.max(-g, Math.min(g, sx)), sy: Math.max(-g, Math.min(g, sy))}); this.tegn();
  }
  /** Timen under markøren: i landskabet det sted, en stråle først rammer; ved kurverne den nærmeste kurve, ellers det forreste slør. */
  find([x, y], e) {
    if (this.visning === 'varme') { const i = this.shadowRoot.elementFromPoint?.(e.clientX, e.clientY)?.closest?.('.kort i:not(.u)'); return i ? {i: Number(i.dataset.i), h: Number(i.dataset.h)} : null; }
    if (!this.straale || !this.mk?.length) return null; const N = this.ds.length, [dx, ce, H, n] = this.D, [o, d] = this.straale(x, y), hoej = (i, h) => { const m = this.maalt(i, h); return m ? Math.abs(this.hoejde(m)) * H : null; };
    const felt = (i, h) => { i = Math.round(i); h = Math.round(h); return i >= 0 && h >= 0 && i < N && h < 24 && this.mk[i * 24 + h] ? {i, h} : null; };
    if (this.visning === 'kurver' || N < 2) {
      let b = null, naer = 16; for (const m of this.mk) { if (!m || m.tom) continue; const [a, c] = this.P(this.sted(m.i, m.h, Math.abs(this.hoejde(m)))), l = Math.hypot(a - x, c - y); if (l < naer) { naer = l; b = {i: m.i, h: m.h}; } } if (b) return b;
      for (const i of [...Array(N).keys()].sort((a, b) => (b - a) * Math.sign(o[2]))) { const t = ((i - n) * ce - o[2]) / d[2], h = (o[0] + d[0] * t) / dx + 11.5, a = hoej(i, Math.floor(h)), c = hoej(i, Math.ceil(h)), yy = o[1] + d[1] * t; if (a !== null && c !== null && yy >= 0 && yy <= a + (c - a) * (h % 1)) return felt(i, h); }
    } else for (let t = (H + .2 - o[1]) / d[1], s = .12; t < 400; t += s) { const q = o.map((v, k) => v + d[k] * t), h = q[0] / dx + 11.5, i = q[2] / ce + n; if (q[1] <= 0) break; if (h < 0 || i < 0 || h > 23 || i > N - 1) continue;
      const a = Math.min(22, Math.floor(h)), b = Math.min(N - 2, Math.floor(i)), c = [hoej(b, a), hoej(b, a + 1), hoej(b + 1, a), hoej(b + 1, a + 1)], u = h - a, w = i - b; if (c.includes(null)) continue; if (q[1] <= (c[0] * (1 - u) + c[1] * u) * (1 - w) + (c[2] * (1 - u) + c[3] * u) * w) return felt(i, h); }
    const t = -o[1] / d[1]; return t > 0 ? felt((o[2] + d[2] * t) / ce + n, (o[0] + d[0] * t) / dx + 11.5) : null;
  }

  // ---------- tegning ----------
  tegn() { if (!this._raf && this.isConnected && this.synlig) this._raf = requestAnimationFrame(t => { this._raf = 0; this.billede(t); }); }
  billede(nu) {
    const s = this.el.scene, W = s.clientWidth, H = s.clientHeight; if (!W || !H) return; const lille = W < 560;
    if (lille !== this.lille) { this.lille = lille; this.varmekort(this.ds, MAAL[this.maal], this.hoejest || 100); this.tip(); }
    let mere = false; for (const [k, a] of Object.entries(this.an || {})) { const t = Math.max(0, Math.min(1, (nu - a.t) / a.ms)); this[k] = a.fra + (a.til - a.fra) * (k === 'v' ? t : blid(t)); if (k === 'v') this.nyForm = true; else if (k === 'flad') this.nySkygge = true; if (t < 1) mere = true; else { delete this.an[k]; a.slut?.(); } }
    if (this._til) { const g = this.gl; for (const k in this._til) this.kam[k] = this._fra[k] + (this._til[k] - this._fra[k]) * g; if (g >= 1 || !this.an?.gl) this._til = null; }
    if (!this.mk?.length || this.visning === 'varme' && !this.an?.flad) { if (this.visning === 'varme') this.placer(); return; }
    if (!this.gl3 && !this.ingenGl) try { const c = this.canvas = document.createElement('canvas'); this.nyForm = true; this.gl3 = new Scene(c, lille || navigator.hardwareConcurrency <= 4); s.prepend(c); c.addEventListener('webglcontextlost', e => { e.preventDefault(); if (this.canvas === c) { this.gl3 = null; c.remove(); this.canvas = null; this.nyForm = true; if ((this._tabt = (this._tabt || 0) + 1) < 4) setTimeout(() => this.tegn(), 400); else this.uden(); } }); this.nySkygge = true; } catch (e) { console.warn('Wattlas: 3D kan ikke vises her –', e.message); this.uden(); return; }
    if (!this.gl3) return;
    // en langsom enhed: grovere, mens noget bevæger sig, og skarpt igen, så snart det står stille
    const spring = nu - (this._foer || 0); this._foer = nu; if (spring < 400) { this._ms = (this._ms ?? 16) * .7 + spring * .3; if (this._ms > 38) { this.fin = Math.max(.45, (this.fin || 1) * .85); this._ms = 25; } }
    const skarp = this._skarp; this._skarp = false; clearTimeout(this._ro); if ((this.fin || 1) < 1 && !skarp) this._ro = setTimeout(() => { this._skarp = true; this._foer = 0; this.tegn(); }, 220);
    const pr = Math.min(devicePixelRatio || 1, 2, Math.sqrt(3.2e6 / (W * H))) * (skarp ? 1 : this.fin || 1), c = this.canvas, cw = Math.round(W * pr), ch = Math.round(H * pr); if (c.width !== cw || c.height !== ch) { c.width = cw; c.height = ch; }
    const N = this.ds.length, ce = this.celle, dx1 = Math.max(1, Math.min(2, W / H * .8)), fl = this.flad || 0, HO = HOEJ * (lille ? Math.max(1, Math.min(2.3, H / W * 1.6)) : 1), hh = HO * (1 - fl * .985), BR = 11.5 * dx1 + .35, D = (N - 1) * ce / 2 + (this.visning === 'kurver' || N < 2 ? .8 : .35);  // (timerne trækkes ud på en bred skærm)
    this.D = [dx1, ce, hh, (N - 1) / 2];
    if (this.nyForm) { this.gl3.form(net(N, (i, h) => { const x = this.maalt(i, h); return x && this.hoejde(x); }, lille ? 3 : 5, N > 20 ? 2 : 5, this.visning === 'kurver')); this.nyForm = false; this.nySkygge = true; }
    if (this._bred !== dx1 + hh) { this._bred = dx1 + hh; this.nySkygge = true; }
    // kameraet: afstanden og midten findes, så hele scenen med akser fylder pladsen fra enhver vinkel
    const el = this.kam.el + (1.5 - this.kam.el) * fl, az = this.kam.az * (1 - fl), m0 = [0, HO * .42 * (1 - fl), 0], r = [Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)];
    const hj = []; for (const x of [-BR, BR]) for (const z of [-D, D]) for (const y of [0, HO * (1 - fl)]) hj.push([x, y, z]);
    const ind = lille ? [44, 14, 14, 26] : [64, 64, 14, 34], pj = persp(FOV, W / H, 1, 400), bo = a => { const M = gange(pj, se(r.map((v, i) => m0[i] + v * a), m0)), q = hj.map(p => this.kast(M, p)); return [M, Math.min(...q.map(x => x[0])), Math.max(...q.map(x => x[0])), Math.min(...q.map(x => x[1])), Math.max(...q.map(x => x[1]))]; };
    const bx = 2 - 2 * (ind[0] + ind[1]) / W, by = 2 - 2 * (ind[2] + ind[3]) / H; let lo = 18, hi = 260; for (let i = 0; i < 16; i++) { const a = (lo + hi) / 2, [, x0, x1, y0, y1] = bo(a); if (x1 - x0 > bx || y1 - y0 > by) lo = a; else hi = a; }
    const [M0, x0, x1, y0, y1] = bo(hi), Z = this.kam.zoom, dx = -(x0 + x1) / 2 + (ind[0] - ind[1]) / W, dy = lille && fl < 1 ? -1 + 2 * ind[3] / H - y0 : -(y0 + y1) / 2 + (ind[3] - ind[2]) / H;  // (smal skærm: nederst, så boksen har plads over)
    const M = gange(new Float32Array([Z, 0, 0, 0, 0, Z, 0, 0, 0, 0, 1, 0, dx * Z + this.kam.sx, dy * Z + this.kam.sy, 0, 1]), M0), oeje = r.map((v, i) => m0[i] + v * hi);
    this.P = p => { const [x, y] = this.kast(M, p); return [(x + 1) / 2 * W, (1 - y) / 2 * H]; };
    const fr = norm(r), hr = norm(kryds([0, 1, 0], fr)), op = kryds(fr, hr), tf = Math.tan(FOV / 2); this.straale = (x, y) => { const a = ((x / W * 2 - 1 - this.kam.sx) / Z - dx) * tf * W / H, b = ((1 - y / H * 2 - this.kam.sy) / Z - dy) * tf; return [oeje, norm(fr.map((v, i) => -v + hr[i] * a + op[i] * b))]; };
    // gulv, de to bageste vægge, huller og dage med afvigelser
    const v = this.valgt || this.peg, fx = r[0] >= 0 ? 1 : -1, fz = r[2] >= 0 ? 1 : -1, G = 2.4, pl = [[-BR - G, -.01, -D - G, 2 * (BR + G), 0, 0, 0, 0, 2 * (D + G), 0, 1]], Zi = i => (i - (N - 1) / 2) * ce;
    if (fl < .9) pl.push([-fx * BR, 0, -D, 0, 0, 2 * D, 0, hh, 0, 1, 1], [-BR, 0, -fz * D, 2 * BR, 0, 0, 0, hh, 0, 1, 1]);
    for (const x of this.mk) if (x?.tom) pl.push([(x.h - 11.93) * dx1, .012, Zi(x.i) - ce * .42, .86 * dx1, 0, 0, 0, 0, ce * .84, 2, 1]);
    for (let i = 0; i < N; i++) if (this.afv >> i & 1) pl.push([-BR - .55, .006, Zi(i) - ce * .42, 2 * BR + 1.1, 0, 0, 0, 0, ce * .84, 3, 1]);
    this.gl3.tegn({M, oeje, plader: new Float32Array(pl.flat()), D: this.D, bred: BR, dyb: D, farver: this.farver, afv: this.afv, valg: v && this.maalt(v.i, v.h) ? [v.h, v.i, this.valgt ? 1 : .6] : [0, 0, 0], nySkygge: this.nySkygge}); this.nySkygge = false; this.billeder++;
    this.akser(fx, fz, BR, D, hh, W, H, lille, fl); this.placer(); if (mere) this.tegn();
  }
  kast(M, [x, y, z]) { const w = M[3] * x + M[7] * y + M[11] * z + M[15]; return [(M[0] * x + M[4] * y + M[8] * z + M[12]) / w, (M[1] * x + M[5] * y + M[9] * z + M[13]) / w]; }
  uden() { this.ingenGl = true; this.visning = 'varme'; this.flad = 1; this.el.scene.classList.add('varm'); this.tip(); this.ny(); }

  /** Aksernes tekster ligger som almindelig tekst oven på billedet. En tekst, der ville røre en anden, springes over. */
  akser(fx, fz, BR, D, hh, W, H, lille, fl) {
    const ds = this.ds, m = MAAL[this.maal], t = this.hoejest, ud = [], P = this.P, idag = this.tid(Date.now()).slice(0, 10), ce = this.celle;
    const trin = (f, n, br, muligt) => muligt.find(s => [0, n - s].every(i => { const a = f(Math.max(0, i)), b = f(Math.max(0, i) + s); return Math.abs(a[0] - b[0]) >= br || Math.abs(a[1] - b[1]) >= 16; })) || muligt.at(-1);  // (også i den fjerneste ende)
    if (fl < .3) { // højden: langs det hjørne, der står yderst til venstre
      const a = P([fx * BR, 0, -fz * D]), b = P([-fx * BR, 0, fz * D]), [x, z] = a[0] < b[0] ? [fx * BR, -fz * D] : [-fx * BR, fz * D];
      for (const q of [1, 0, .5, .25, .75]) { const [px, py] = P([x, hh * q, z]); ud.push([px - 8, py, 'e', m.maks ? `${nf(t * q)} %` : nf(t * q, dec(t)), 'p']); }
      if (!m.maks) { const [px, py] = P([x, hh, z]); ud.push([px - 8, py - 17, 'e', m.e, 'p']); } }
    const Zi = i => (i - (ds.length - 1) / 2) * ce, dP = i => P([fx * (BR + .6), 0, Zi(i)]), hP = h => P([(h - 11.5) * this.D[0], 0, fz * (D + .6)]), dh = dP(0)[0] > P([0, 0, Zi(0)])[0] ? 's' : 'e';
    const sd = ds.length > 1 ? trin(dP, ds.length - 1, lille ? 34 : 70, [1, 2, 3, 4, 5, 7, 10]) : 1, n = ds.length - 1, dato = d => lille ? kort(d) : d === idag ? 'I dag' : `${DAG[utc(d).getUTCDay()].slice(0, 3)}. ${kort(d)}`;
    for (const adv of [1, 0]) ds.forEach(([d], i) => { const a = this.maal === 'soc' && !!afvigelse(d, this.haendelser); if (a !== !!adv || !a && (n - i) % sd) return; const [x, y] = dP(i); ud.push([x, y, dh, `${a ? ikon('mdi:information-outline') : ''}${dato(d)}`, a ? 'd adv' : 'd']); });
    const sh = trin(hP, 23, lille ? 20 : 44, [1, 2, 3, 6, 12]); for (let h = 0; h < 24; h += sh) { const [x, y] = hP(h); ud.push([x, y + 4, Math.abs(hP(1)[1] - hP(0)[1]) > Math.abs(hP(1)[0] - hP(0)[0]) ? dh === 's' ? 'e' : 's' : 'm', lille ? to(h) : `${to(h)}.00`, 't']); }
    const led = this.el.led, kas = []; while (led.children.length < ud.length) led.append(document.createElement('span'));
    [...led.children].forEach((e, i) => { const u = ud[i]; if (!u) { e.style.display = 'none'; return; } const [x, y, an, tx, kl] = u; if (e._t !== tx + kl) { e.innerHTML = tx; e.className = kl; e._t = tx + kl; e.style.display = ''; e._b = e.offsetWidth; } else if (!e._b) { e.style.display = ''; e._b = e.offsetWidth; }
      const b = e._b, l = an === 's' ? x : an === 'e' ? x - b : x - b / 2, k = [l - 3, y - 7, l + b + 3, y + 7], ok = l > 1 && l + b < W - 1 && y > 6 && y < H - 4 && !kas.some(q => k[0] < q[2] && k[2] > q[0] && k[1] < q[3] && k[3] > q[1]);
      e.style.display = ''; e.style.visibility = ok ? 'visible' : 'hidden'; if (ok) { kas.push(k); e.style.transform = `translate(${l.toFixed(1)}px,${(y - 8).toFixed(1)}px)`; } });
    led.style.opacity = 1 - fl;
  }
}

const CSS = `
:host{display:block;container:graf/inline-size;color:var(--primary-text-color,#e6f3ff);font-family:inherit}
*{box-sizing:border-box}button{font:inherit;color:inherit;border:0;background:none;cursor:pointer}button:disabled{opacity:.35;cursor:default}button:focus-visible,.scene:focus-visible{outline:2px solid #22d3ee;outline-offset:2px}[hidden]{display:none!important}
.ramme{display:flex;flex-direction:column;gap:12px;position:relative;inset:auto;width:auto;height:auto;margin:0;padding:0;border:0;background:none;color:inherit;overflow:visible}
.ramme.fuld{position:fixed;inset:0;width:100%;height:100%;max-width:none;max-height:none;padding:max(16px,env(safe-area-inset-top)) max(20px,env(safe-area-inset-right)) max(14px,env(safe-area-inset-bottom)) max(20px,env(safe-area-inset-left));background:radial-gradient(1100px 620px at 50% 38%,#0d2342,#060c19 72%);overflow:auto}
.ramme::backdrop{background:#060c19}.ramme.fuld .scene{flex:1;height:auto;min-height:240px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:12px 20px;flex-wrap:wrap}h3{margin:0;font-size:15px;font-weight:700;letter-spacing:.04em;display:flex;align-items:center;gap:8px;color:#e6f6fb}h3 ha-icon{--mdc-icon-size:20px;color:#22d3ee;filter:drop-shadow(0 0 5px #22d3ee88)}
.ti p{margin:3px 0 0 28px;font-size:13px;color:var(--secondary-text-color,#8ba6c4)}.knap{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.seg{display:flex;gap:3px;padding:3px;border-radius:12px;background:rgba(6,14,30,.65);border:1px solid rgba(125,211,252,.14)}.seg button{padding:7px 12px;border-radius:9px;font-size:13px;font-weight:600;color:#a9c3df;display:flex;gap:6px;align-items:center;white-space:nowrap;transition:background .2s,color .2s}.seg ha-icon{--mdc-icon-size:17px}
.seg button:hover:not(:disabled){color:#fff;background:rgba(34,211,238,.08)}.seg button.on{color:#fff;background:linear-gradient(135deg,rgba(34,211,238,.26),rgba(129,140,248,.22));box-shadow:inset 0 0 0 1px rgba(34,211,238,.45)}
.ma{align-self:flex-start;max-width:100%;overflow-x:auto;scrollbar-width:none}.ma::-webkit-scrollbar{display:none}.ik{width:38px;height:38px;border-radius:12px;background:rgba(6,14,30,.65);border:1px solid rgba(125,211,252,.14);display:grid;place-items:center;color:#a9c3df}.ik:hover{color:#fff;border-color:rgba(34,211,238,.45)}.ik ha-icon{--mdc-icon-size:20px}
.tal{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.nt{display:flex;gap:11px;align-items:center;padding:10px 13px;border-radius:13px;background:linear-gradient(160deg,rgba(34,211,238,.07),rgba(10,20,40,.25));border:1px solid rgba(125,211,252,.11);min-width:0}
.nt>ha-icon{--mdc-icon-size:21px;color:#5fd3ea;flex:none}.nt b{display:block;font-size:19px;line-height:1.15;color:#fff;font-variant-numeric:tabular-nums;white-space:nowrap}.nt span{display:block;font-size:12px;color:#bcd3ea}.nt em{font-style:normal;font-size:11px;color:#7f9aba}.nt.adv>ha-icon{color:${AMBER}}.nt.adv{border-color:rgba(245,158,11,.35)}
.scene{position:relative;height:clamp(400px,42cqw,620px);border-radius:16px;overflow:hidden;cursor:grab;touch-action:pan-y;user-select:none;-webkit-user-select:none;background:radial-gradient(75% 70% at 50% 46%,rgba(20,62,110,.55),rgba(8,18,38,.35) 62%,rgba(4,9,20,.5));box-shadow:inset 0 0 0 1px rgba(125,211,252,.1),inset 0 -60px 90px -50px rgba(0,0,0,.6);transition:box-shadow .25s}
.scene:active{cursor:grabbing}.scene.aktiv{touch-action:none;box-shadow:inset 0 0 0 1px rgba(34,211,238,.42),inset 0 -60px 90px -50px rgba(0,0,0,.6)}.scene canvas{position:absolute;inset:0;width:100%;height:100%;display:block;transition:opacity .22s}.scene.varm canvas,.scene.varm .led{opacity:0!important}.scene.varm{cursor:default;touch-action:pan-y}
.led{position:absolute;inset:0;pointer-events:none}.led span{position:absolute;left:0;top:0;font-size:12px;line-height:16px;white-space:nowrap;color:#a9c3df;text-shadow:0 0 5px #050b18,0 0 3px #050b18;font-variant-numeric:tabular-nums}.led .p{color:#8fb4cf}.led .adv{color:#fbbf24;font-weight:600}.led ha-icon{--mdc-icon-size:13px;vertical-align:-2px;margin-right:3px}
.besked{position:absolute;inset:0;display:grid;place-items:center;text-align:center;padding:20px;color:#8ba6c4;pointer-events:none}
.kort{position:absolute;inset:16px 18px 10px 14px;display:grid;grid-template-columns:auto 1fr;grid-template-rows:repeat(var(--n),minmax(0,1fr)) 22px;gap:3px 10px;opacity:0;visibility:hidden;transition:opacity .28s,visibility .28s}.varm .kort{opacity:1;visibility:visible}
.kort .d{align-self:center;justify-self:end;font-size:12px;line-height:1;color:#a9c3df;white-space:nowrap;font-variant-numeric:tabular-nums}.kort small{font-size:11px;color:#7f9aba}.kort .adv.d,.kort .adv small{color:#fbbf24}.kort .d ha-icon{--mdc-icon-size:13px;vertical-align:-2px;margin-right:3px}
.kort .r,.kort .t{display:grid;grid-template-columns:repeat(24,minmax(0,1fr));gap:3px;min-height:0}.kort .r.adv{border-radius:7px;box-shadow:0 0 0 1.5px ${AMBER},0 0 12px rgba(245,158,11,.22)}.kort i{border-radius:5px;cursor:pointer;box-shadow:inset 0 1px 0 rgba(255,255,255,.16);min-height:0;transition:filter .15s}.kort i:hover{filter:brightness(1.18)}
.kort i.h{box-shadow:inset 0 0 0 1px rgba(148,170,200,.35);background:repeating-linear-gradient(135deg,rgba(148,170,200,.22) 0 2px,transparent 2px 6px)}.kort i.u{visibility:hidden}.kort i.v{outline:2px solid #fff;outline-offset:1px;z-index:1;box-shadow:0 0 14px rgba(255,255,255,.5)}.kort .t span{font-size:11px;color:#8fb4cf;padding-top:5px;white-space:nowrap;font-variant-numeric:tabular-nums}
.linje{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1}.linje path{fill:none;stroke:#dff8ff;stroke-width:2;stroke-linejoin:round;stroke-linecap:round;filter:drop-shadow(0 0 4px rgba(34,211,238,.9))}.varm .linje{display:none}
.prik{position:absolute;left:0;top:0;width:0;pointer-events:none;z-index:2;border-left:1.5px solid rgba(190,240,255,.55)}.prik i{position:absolute;left:-7px;top:-6px;width:12px;height:12px;border-radius:50%;background:#fff;box-shadow:0 0 0 3px rgba(34,211,238,.55),0 0 16px 5px rgba(34,211,238,.6)}
.boks{position:absolute;left:0;top:0;width:max-content;min-width:196px;max-width:min(268px,calc(100% - 16px));padding:11px 14px 12px;border-radius:14px;font-size:13px;background:linear-gradient(165deg,rgba(16,34,64,.86),rgba(6,13,28,.9));backdrop-filter:blur(12px) saturate(1.3);-webkit-backdrop-filter:blur(12px) saturate(1.3);border:1px solid rgba(125,211,252,.24);box-shadow:0 14px 38px rgba(0,0,0,.5),inset 0 1px 0 rgba(255,255,255,.07);pointer-events:none;z-index:3}
.boks.fast{border-color:rgba(34,211,238,.55)}.boks b{display:block;font-size:14px;color:#fff}.boks b::first-letter{text-transform:uppercase}.boks>span{color:#9fb9d4;font-size:12px}.boks div{display:flex;justify-content:space-between;gap:16px;margin-top:4px}.boks em{font-style:normal;color:#a9c3df}.boks strong{font-weight:600;color:#eef8ff;font-variant-numeric:tabular-nums;white-space:nowrap}
.boks .st{margin-top:8px;padding-top:8px;border-top:1px solid rgba(125,211,252,.15);align-items:baseline}.boks .st strong{font-size:18px;font-weight:700}.boks p{margin:9px 0 0;padding:7px 9px;border-radius:9px;background:rgba(245,158,11,.13);color:#fcd58a;font-size:12px;line-height:1.35}.boks p ha-icon{--mdc-icon-size:14px;vertical-align:-2px;margin-right:4px}
.faerdig{position:absolute;right:10px;top:10px;padding:8px 14px;border-radius:11px;background:rgba(8,20,42,.85);border:1px solid rgba(34,211,238,.5);font-size:13px;font-weight:600;color:#e6f6fb;z-index:4}
.bund{display:grid;grid-template-columns:minmax(0,auto) 1fr;gap:8px 26px;align-items:start}.skala{display:flex;gap:22px;flex-wrap:wrap}.sk{width:min(300px,72cqw)}.sk i{display:block;height:8px;border-radius:5px;box-shadow:inset 0 0 0 1px rgba(255,255,255,.1)}.sk div{display:flex;justify-content:space-between;font-size:11px;color:#9fb9d4;margin-top:4px;font-variant-numeric:tabular-nums}.sk em{font-style:normal;font-size:11px;color:#7f9aba}
.tegn{display:flex;gap:6px 18px;flex-wrap:wrap;font-size:12px;color:#a9c3df;justify-self:end}.tegn span{display:flex;align-items:center;gap:7px}.tegn i{width:16px;height:10px;border-radius:3px}.tegn .a{box-shadow:0 0 0 1.5px ${AMBER};background:rgba(245,158,11,.2)}.tegn .h{box-shadow:inset 0 0 0 1px rgba(148,170,200,.5);background:repeating-linear-gradient(135deg,rgba(148,170,200,.35) 0 2px,transparent 2px 5px)}
.tip{grid-column:1/-1;margin:0;font-size:12px;color:#7f9aba}
@container graf (max-width:640px){.scene{height:clamp(300px,104cqw,390px)}.seg button{padding:8px 10px;font-size:12.5px}.vi button span{display:none}.vi button{padding:8px 11px}.top{position:relative}.ti{padding-right:88px}.knap{width:100%;justify-content:space-between;gap:6px}.ik{position:absolute;top:0;right:0}.ik[data-k=nul]{right:44px}.tal{grid-template-columns:1fr 1fr;gap:8px}.nt{padding:9px 10px;gap:8px}.nt b{font-size:17px}.nt em{display:none}.ti p{margin-left:0}.bund{grid-template-columns:1fr}.tegn{justify-self:start}.kort{inset:10px 10px 8px 8px;gap:2px 6px}.kort .r,.kort .t{gap:1.5px}.kort i{border-radius:3px}.kort .d{font-size:11px}.led span{font-size:11px}.boks{font-size:12.5px;min-width:210px;max-width:calc(100% - 16px);padding:9px 12px 10px}.boks b{display:inline-block}.boks>span{float:right;margin-left:14px;line-height:19px}}
@container graf (max-width:350px){.seg button{padding:8px 7px}.vi button{padding:8px}.nt{padding:9px 8px;gap:7px}.nt span{font-size:11.5px;letter-spacing:-.01em}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}`;

const NAVN = 'wattlas-graf3d' + ENDELSE;
if (globalThis.customElements && !customElements.get(NAVN)) customElements.define(NAVN, Graf3d);
export const lav = () => document.createElement(NAVN);
