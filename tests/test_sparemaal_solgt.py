# 1.1.0: dagligt sparemål ud fra dagens plan (okonomi.plan_maal / sparemaal_i_dag, gemt pr. dag i dagsloggen) og solgt i kr.
# (regnskabets export_income, også efter en opdatering fra 1.0.0, hvis gemte regnskab ikke har feltet). Kortets valg af mål prøves med node.
# Kør: python tests/test_sparemaal_solgt.py
import json, pathlib, re, shutil, subprocess, sys, types
from datetime import timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import okonomi as OK  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402


class Tilstande:
    def __init__(self, d):
        self.d = {e: types.SimpleNamespace(state=str(v[0] if isinstance(v, tuple) else v), attributes=v[1] if isinstance(v, tuple) else {})
                  for e, v in d.items()}

    def get(self, e):
        return self.d.get(e)


def L(d, forrige=None):
    return Laeser(types.SimpleNamespace(states=Tilstande(d)), forrige)


nu = dt_util.now()
dag, i_morgen, i_gaar = nu.date().isoformat(), (nu.date() + timedelta(days=1)).isoformat(), (nu.date() - timedelta(days=1)).isoformat()
t0 = int(dt_util.start_of_local_day(nu.date()).timestamp())


def rows(n, trin=1800, last=2000, net=1000, koeb=2.0, salg=1.0):
    return [[t0 + i * trin, 0, last, net, koeb, salg] for i in range(n)]


# planmålet = forbrug til købspris − nettets pris (køb til købspris, salg til salgspris), trinnet fra tidsstemplerne
assert OK.plan_maal(rows(48)) == 48.0, OK.plan_maal(rows(48))                      # (2000×2 − 1000×2) W × ½ t = 1 kr. pr. halvtime
assert OK.plan_maal(rows(48, net=-1000)) == 120.0, OK.plan_maal(rows(48, net=-1000))  # salg: (4000 + 1000×1) × ½ t = 2,5 kr.
assert OK.plan_maal(rows(96, trin=900)) == 48.0                                      # kvarterer
assert OK.plan_maal(rows(46)) == 46.0                                                # 23-timersdøgn (sommertid)
assert OK.plan_maal(rows(40)) is None                                                # 20 t dækker ikke døgnet
assert OK.plan_maal(rows(48, net=2000)) == 1.0                                      # 0 kr. (fx lader til i morgen): mindst 1 kr., ikke det faste mål
for skidt in ([], [[1, 2]], [["x"] * 6] * 48, [[t0, 0, 1, 1, 1, 1]] * 48, rows(24, trin=7200)):
    assert OK.plan_maal(skidt) is None, skidt
print("Planmålet: samme regel som 'sparet', trin fra tidsstemplerne, kun et helt døgn: OK")

# i dag: `plan`, når dagsplanen gælder i dag – efter skiftet kl. 23:50 `forrige` (dagsloggen læser kl. 23:59:30)
D = OK.DAGSPLAN
assert OK.sparemaal_i_dag(L({D: (dag, {"plan": rows(48), "forrige": rows(48, net=-1000), "forrige_dag": i_gaar})}))[:1] == (48.0,)
assert OK.sparemaal_i_dag(L({D: (i_morgen, {"plan": rows(48, net=-1000), "forrige": rows(48), "forrige_dag": dag})}))[:1] == (48.0,)
for d in ({D: (i_morgen, {"plan": rows(48), "forrige": rows(48), "forrige_dag": i_gaar})}, {D: (dag, {"plan": rows(10)})}, {D: "unknown"}, {}):
    assert OK.sparemaal_i_dag(L(d))[::2] == (None, False), d
b = next(x for x in OK.SENSORER if x.noegle == "wattlas_sparemaal_i_dag")
assert D in b.kilder and OK.DAGSLOG in b.kilder and b.minut and b.enhed == "kr.", b
print("Sparemålet følger dagsplanen og skiftet kl. 23:50: OK")

# 1.1.2: inverterens eget forbrug (målt i dagsloggen) lægges på nettet – 2,4 kWh/døgn = 100 W ekstra køb à 2 kr. = 4,8 kr. mindre mål
assert OK.plan_maal(rows(48), tab_w=100) == 43.2, OK.plan_maal(rows(48), tab_w=100)
assert OK.plan_maal(rows(48, net=-1000), tab_w=100) == 117.6                         # under salg: 100 W mindre salg à 1 kr.


def dl(n, ind=82.6, ud=0.0, pv=4.0, afl=25.0, bat=25.0, last=81.6, d0=1, **ekstra):
    return [{"d": (nu.date() - timedelta(days=d0 + i)).isoformat(), "ind": ind, "ud": ud, "pv": pv, "afl": afl, "bat": bat, "last": last, **ekstra}
            for i in range(n)][::-1]


T = lambda log: OK.tab_kwh(L({OK.DAGSLOG: ("x", {"dage": log})}))  # noqa: E731
assert T(dl(7)) == 2.4, T(dl(7))                                       # 82,6 + 4 + 25 − 25 − 81,6 − planens 25 × (1/0,95 − 1) + 25 × 0,05
assert T(dl(2)) == 0.0 and T([]) == 0.0                                # for få dage
assert T(dl(7, last=80.0, ind=76.0)) == 0.0                           # forbruget regnet som resten: intet tab, aldrig negativt
assert T(dl(7, ind=200.0)) == 16.3                                     # højst 20 % af forbruget
gl = [{k: v for k, v in x.items() if k != "afl"} for x in dl(7, bat=30.0)]  # dage før 1.1.2: uden batteriet (ladet for begge)
assert T(gl) == 1.9, T(gl)
assert T(dl(3) + [dict(dl(1)[0], ind=110.0)] + dl(3)) == 2.4                  # én skæv dag rykker ikke medianen
assert T(dl(7) + [dict(dl(1, d0=0)[0], ind=0.0)]) == 2.4               # i dag tæller ikke med
assert T(dl(5) + [{"d": "x"}, {"d": "y", "ind": "nan?"}]) == 2.4       # ødelagte rækker springes over
assert T(dl(7, ind=70.0)) == 0.0                                       # negativt (fx lager fyldt op) giver 0, ikke et højere mål
assert T(dl(2) + [dict(dl(1, d0=0)[0], ind=0.0)]) == 0.0               # i dag tæller heller ikke som 3. dag
assert T(dl(4, ind=87.6, d0=5) + dl(4)) == 2.4                         # kun de sidste 7 dage (4 nye à 2,4 mod 3 gamle à 7,4)
assert T(dl(7, afl=27.0)) == 4.3                                       # afladet ≠ ladet: batteriets ændring tæller med
# audit 7/12 fund 4: 15 kWh ind og ud af batteriet, tomgang 1,5 kWh – planen har allerede 0,95 hver vej med, kun tomgangen er tabet
assert T(dl(7, ind=23.0, pv=0.0, afl=15.0, bat=15.0, last=20.0)) == 1.5, T(dl(7, ind=23.0, pv=0.0, afl=15.0, bat=15.0, last=20.0))
v = OK.sparemaal_i_dag(L({D: (dag, {"plan": rows(48)}), OK.DAGSLOG: ("x", {"dage": dl(7)})}))
assert v[0] == 43.2 and v[1]["inverter_tab_kwh"] == 2.4, v
assert "afl" in OK._I_DAG and OK._I_DAG["afl"] == "sensor.wattlas_i_dag_afladet"
print("Sparemålet trækker inverterens målte eget forbrug fra (median af 7 dage, højst 20 %): OK")

# solgt i kr.: 2 kW ud i 30 s til salgsprisen (spot 1,25 inkl. moms → 1 kr./kWh uden gebyrer) – også fra et gemt 1.0.0-regnskab uden feltet
GRUND = {**{e: 0 for e in OK._MAAL}, "sensor.emhass_m_battery_soc": 50, "binary_sensor.emhass_ui_netdata_ok": "on",
         "sensor.wattlas_spotpris": (1, {"raw_today": [{"hour": (nu - timedelta(minutes=5)).isoformat(), "price": 1.25}]}),
         **{e: 0 for e in OK._TARIF.values()}, "number.wattlas_batteri_kwh": 10}
gl_cur = {k: v for k, v in OK._NUL.items() if k != "export_income"}  # (1.0.0)


def regn(day, cur, g=-2000, sell=1.0):
    forrige = {"regnskab": {"t": nu.timestamp() - 30, "valid": True, "reserve_soc": 15, "grid_kwh": 0.0, "grid_cost": 0.0, "other_kwh": 0.0,
                            "sample": {"l": 0, "g": g, "pv": 2000, "b": 0, "buy": 2.0, "sell": sell}, "day": day, "day_start": t0, "current": cur}}
    return OK.regnskab(L(GRUND, forrige))[1]["regnskab"]


g = regn(dag, gl_cur)
assert abs(g["current"]["export_income"] - 2 * 30 / 3600) < 1e-4, g["current"]
assert abs(regn(dag, {**gl_cur, "export_income": 5.0})["current"]["export_income"] - (5.0 + 2 * 30 / 3600)) < 1e-4
assert regn(dag, {**gl_cur, "export_income": 5.0}, g=1500)["current"]["export_income"] == 5.0, "køb tæller ikke som salg"
assert regn(dag, gl_cur, sell=-0.5)["current"]["export_income"] < 0, "negativ salgspris: salget koster (ærligt tal)"
if nu.timestamp() - 30 > t0:  # (lige efter midnat ville prøven krydse midnat to gange)
    y = regn(i_gaar, {**gl_cur, "export_income": 5.5})
    assert y["yesterday"]["export_income"] == 5.5 and y["current"]["export_income"] >= 0, y
    assert "export_income" not in regn(i_gaar, gl_cur)["yesterday"] or regn(i_gaar, gl_cur)["yesterday"]["export_income"] == 0.0
assert OK.solgt_i_dag_kr(L({OK.REGNSKAB: ("x", {"regnskab": {"day": dag, "current": {"export_income": 3.456}}})}))[:1] == (3.46,)
assert OK.solgt_i_dag_kr(L({OK.REGNSKAB: ("x", {"regnskab": {"day": dag, "current": dict(gl_cur)}})}))[:1] == (0.0,)
assert OK.solgt_i_dag_kr(L({OK.REGNSKAB: ("x", {"regnskab": {"day": i_gaar, "current": {"export_income": 3.0}}})}))[::2] == (None, False)
print("Solgt i kr. i regnskabet (også fra 1.0.0's gemte regnskab) og i sensoren: OK")

# dagsloggen gemmer dagens mål og salg; uden planmål intet 'maal', uden feltet salg 0
e = OK.dagslog(L({OK.REGNSKAB: ("x", {"regnskab": {"day": dag, "current": {"base": 50, "actual": 20, "export_income": 7.25}}}), OK.SPAREMAAL: 48.0}))[1]["dage"][-1]
assert (e["maal"], e["salg"], e["sparet"]) == (48.0, 7.25, 30), e
e = OK.dagslog(L({OK.REGNSKAB: ("x", {"regnskab": {"day": dag, "current": {"base": 50, "actual": 20}}}), OK.SPAREMAAL: "unknown"}))[1]["dage"][-1]
assert "maal" not in e and e["salg"] == 0, e
e = OK.dagslog(L({OK.SPAREMAAL: 12.5}))[1]["dage"][-1]
assert e["maal"] == 12.5 and "salg" not in e, e
print("Dagsloggen gemmer dagens mål og salg: OK")

# kortet: i dag sensoren, før dagsloggen, ellers det faste mål (≥ 1 kr., ellers faldbak)
node = shutil.which("node")
if node:
    kort = (REPO / "custom_components/wattlas/payload/www/energi-app-card.js").read_text(encoding="utf-8")
    fy = re.search(r"\n  const ymd = .*?\n", kort)
    fm = re.search(r"\n    // mål pr\. dag.*?return this\._ml; \}\n", kort, re.S)
    assert fy and fm, "ymd/maal findes ikke i kortet"
    js = fy.group(0) + "const maalDag = () => -1;\nconst K = {N: {}, A: [], n(id) { return id in this.N ? this.N[id] : null; }, a() { return this.A; }," + fm.group(0).replace("\n    maalLog()", ",\n    maalLog()") + """};
const i = new Date(), g = new Date(i.getTime() - 864e5), f = new Date(i.getTime() - 2 * 864e5), ud = [];
K.N = {'sensor.wattlas_sparemaal_i_dag': 216.5}; K.A = [{d: ymd(g), maal: 203.7}, {d: ymd(f), maal: 0.4}, {d: ymd(i), maal: 9}];
ud.push(K.maal(i), K.maal(g), K.maal(f), K.maal(new Date(i.getTime() - 9 * 864e5)));
K.N = {}; K.A = [{d: ymd(g)}]; ud.push(K.maal(i), K.maal(g));
console.log(JSON.stringify(ud));"""
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [216.5, 203.7, -1, -1, -1, -1], p.stdout
    print("Kortet: i dag sensoren, før dagsloggen, ellers det faste mål: OK")
else:
    print("(node findes ikke – kortets mål ikke prøvet)")

# audit 4/12 D1: dagsplanen tager kun en last fra samme udgivelse som solprognosen (60 s) – en last, den nyeste plan har taget ud, gav et for
# højt mål. De andre serier må stadig være op til 12 min gamle (en manglende serie læses som 0)
from datetime import datetime as _dt, timezone as _tz  # noqa: E402
from custom_components.wattlas import prognoser as PG  # noqa: E402


def _st(t, attr):
    return types.SimpleNamespace(state='x', attributes=attr, last_reported=_dt.fromtimestamp(t, _tz.utc))


for alder, last_med, net_med in ((30, True, True), (300, False, True), (800, False, False)):
    T = {PG._PV: _st(10_000, {}), 'sensor.p_deferrable0': _st(10_000 - alder, {'deferrables_schedule': [{'date': 'x', 'p_deferrable0': 2000}]}),
         'sensor.p_grid_forecast': _st(10_000 - alder, {'forecasts': [{'date': 'x', 'p_grid_forecast': 500}]})}
    Lx = Laeser(types.SimpleNamespace(states=types.SimpleNamespace(get=T.get)))
    assert bool(PG._serie(Lx, 'sensor.p_deferrable0', 'deferrables_schedule', 'p_deferrable0')) is last_med, alder
    assert bool(PG._serie(Lx, 'sensor.p_grid_forecast', 'forecasts', 'p_grid_forecast')) is net_med, alder
print('Dagsplanen: lasterne kun fra samme udgivelse (60 s), de andre serier op til 12 min: OK')
