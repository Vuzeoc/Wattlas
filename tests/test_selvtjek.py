# Dagligt selvtjek (1.1.11, selvtjek.py): fik batteriet den strøm, det plejer? Regel 1: i nat mod planen fra i går aftes. Regel 2: det sidste døgn
# mod de 14 foregående, når priserne gjorde det værd. Tallene er dem, udviklerens anlæg havde 8.–15/12 (nat 1: 26 planlagt/2 ladet; døgn 2: 39 mod 99 %).
# Kun en besked: ingen styring læser den. Kør: python tests/test_selvtjek.py
import asyncio, pathlib, sys, types
from datetime import datetime, timedelta, timezone

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import binary_sensor as BIN, kilder, selvtjek as S, sensor, statusbeskeder as SB  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402

TZ = dt_util.get_time_zone('Europe/Copenhagen')
NU = datetime(2030, 12, 13, 8, 15, tzinfo=TZ)
SLUT, MIDNAT = NU.replace(minute=0).timestamp(), NU.replace(hour=0, minute=0).timestamp()
E = 'binary_sensor.emhass_ui_selvtjek'


def plan(kwh=26.0, timer=3, skridt=1800):  # planen lader kl. 02–05 (nettets side = batteriet / 0,95), huset bruger 3 kW hele døgnet
    w = kwh / 0.95 / timer * 1000
    return [[int(MIDNAT + i * skridt), 0, 3000, 3000 + (w if 2 * 3600 <= i * skridt < (2 + timer) * 3600 else 0), 2.0, 1.0] for i in range(86400 // skridt)]


def raekker(doegn, pris=(1.7, 3.4), nat=None, timer=24, lavest=15.0):
    """doegn: højeste SOC pr. døgn, nyeste først (hvert døgn slutter kl. 08). nat: SOC siden midnat."""
    soc = [{'start': SLUT - 86400 * i - 3600 * (t + 1), 'max': (m if t == 12 else 15.0) if not (i == 0 and t < 8 and nat is not None) else nat, 'min': lavest}
           for i, m in enumerate(doegn) if m is not None for t in range(timer)]
    pr = [{'start': SLUT - 3600 * (t + 1), 'mean': (pris if t < 24 else (1.7, 3.4))[0 if t % 24 in (3, 4, 5, 6) else 1]} for t in range(24 * len(doegn))]
    return {S.SOC: soc, S.PRIS: pr}


def koer(rows, **d):
    st = {'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_skygge': 'off', 'binary_sensor.wattlas_ferie': 'off', 'number.wattlas_batteri_kwh': '30.7',
          'number.wattlas_slid': '0.1', S.LADET: '27', S.DAGSPLAN: '2030-12-13', 'datetime.wattlas_tilsidesaet_til': 'unknown',
          **{k.replace('__', '.', 1): v for k, v in d.items() if k not in ('p', 'pv', 'regler', 'side', 'foer', 'gaar')}}
    s = {e: types.SimpleNamespace(state=v, attributes={'plan': d.get('p', plan()), **d.get('gaar', {})} if e == S.DAGSPLAN else {}) for e, v in st.items() if v is not None}
    s['sensor.p_pv_forecast'] = types.SimpleNamespace(state='0', attributes={'forecasts': d.get('pv', [])})
    s['sensor.wattlas_regler'] = types.SimpleNamespace(state='1', attributes={'regler': d.get('regler', [])})
    s[E] = types.SimpleNamespace(state=d.get('foer', 'off'), attributes={})
    s[S.TJEKSIDEN] = types.SimpleNamespace(state='x', attributes=d.get('side', {}))
    L = Laeser(types.SimpleNamespace(states=s, data={}))
    L.nu = lambda: NU
    return S.selvtjek(L, rows)


GOD, NAT1 = [99] * 15, raekker([99] * 15, nat=29.0)
L_ = 'sensor__wattlas_i_dag_ladet'
# --- planens ladning fra nettet: halvtimer, kvarterer, kun før `til`. Solen tæller ikke: en skyet morgen er ikke en fejl
assert abs(S.planlagt_kwh(plan(), SLUT) - 26) < 0.01 and abs(S.planlagt_kwh(plan(skridt=900), SLUT) - 26) < 0.01
assert abs(S.planlagt_kwh(plan(), MIDNAT + 3 * 3600) - 26 / 3) < 0.01
assert S.planlagt_kwh([[0, 5000, 1000, 0], [3600, 0, 1000, 1000]], 7200) == 0  # (sol 5 kW, hus 1 kW, intet net)
assert abs(S.planlagt_kwh([[0, 5000, 1000, 2000], [3600, 0, 1000, 1000]], 7200) - 2 * 0.95) < 1e-6  # (sol og 2 kW fra nettet)
assert S.planlagt_kwh([[0, 0, 5000, 0], [3600, 0, 1000, -2000]], 7200) == 0 and S.planlagt_kwh(None, 1) == 0  # (afladning er ikke minus ladning)
# --- regel 1: natten, hvor det begyndte – døgnets højeste SOC er stadig 99 % fra formiddagen før
paa, e = koer(NAT1, **{L_: '2.0'})
assert paa and '2 kWh' in e['forklaring'] and '26 kWh' in e['forklaring'] and 'Wattlas ændrer intet' in e['forklaring'], e
assert (e['planlagt_kwh'], e['ladet_kwh'], e['hoejeste_soc'], e['normal_soc']) == (26.0, 2.0, 99, 99)
for ladet, ventet in (('12.9', True), ('13.1', False), ('19.6', False), ('27.9', False)):  # (normale døgn på anlægget: 19,6–28,3 af 25–26)
    assert koer(NAT1, **{L_: ladet})[0] is ventet, ladet
assert not koer(NAT1, **{L_: '2'}, p=plan(9.0))[0], 'mangler under en fjerdedel af batteriet (7,7 kWh): intet'
assert koer(NAT1, **{L_: '2'}, p=plan(9.8))[0]
for grund, d in (('tælleren mangler', {L_: 'unavailable'}), ('planen er fra en anden dag', {L_: '2', 'sensor__wattlas_dagsplan': '2030-12-12'}),
                 ('ukendt batteri', {L_: '2', 'number__wattlas_batteri_kwh': 'unknown'}),
                 ('ingen plan', {L_: '2', 'p': None})):
    assert not koer(NAT1, **d)[0], grund
# tidsregler: kun dem, der gjaldt i nat (udviklerens anlæg havde 4 regler 13/12: to afsluttede og en slukket – de må ikke stoppe tjekket)
R = {'navn': 'r', 'aktiv': True, 'type': 'ingen_netladning', 'dage': 'alle', 'fra': '02:00', 'til': '04:00', 'soc': 80}
for r, ventet in ((R, False), ({**R, 'aktiv': False}, True), ({**R, 'fra': '15:00', 'til': '17:00'}, True), ({**R, 'fra': '23:00', 'til': '00:30'}, False),
                  ({**R, 'dage': 'engang', 'start': MIDNAT - 86400, 'slut': MIDNAT - 3600}, True),
                  ({**R, 'dage': 'engang', 'start': SLUT - 1800, 'slut': SLUT + 3600}, False), ({**R, 'fra': '08:00', 'til': '09:00'}, True)):
    assert koer(NAT1, **{L_: '2', 'regler': [r]})[0] is ventet, r
assert not koer(raekker(GOD, nat=85.0), **{L_: '2'})[0], 'batteriet blev alligevel fyldt'
# en regel var måske grunden: det siges, i stedet for "den strøm, det plejer". Og en regel for hverdage tæller også lørdag morgen, hvor sensoren siger fridag
for dage_, dag_ in (('alle', 'on'), ('hverdage', 'off'), ('fridage', 'on')):
    paa, e = koer(NAT1, **{L_: '2', 'regler': [{**R, 'dage': dage_}], 'binary_sensor__wattlas_arbejdsdag': dag_})
    assert not paa and e['forklaring'].startswith(S.IKKE_TJEKKET) and 'tidsregler' in e['forklaring'], (dage_, e)
assert koer(raekker(GOD), **{L_: '20', 'regler': [R]})[1]['forklaring'].startswith('Batteriet fik'), 'alt er som det plejer: så er en regel ligegyldig'
assert koer(raekker(GOD))[1]['dag'] == '2030-12-13'
# en ny solprognose i nat: planen ladede mindre, fordi der nu ventes mere sol. Det er ikke en fejl – mindre sol ændrer intet
pv = lambda w: [{'date': datetime.fromtimestamp(t, TZ).isoformat(), 'p_pv_forecast': str(w if 10 <= (t - MIDNAT) / 3600 < 14 else 0)} for t, *_ in plan()]  # noqa: E731
assert abs(S.mere_sol(pv(5000), plan(), SLUT) - 20) < .01 and S.mere_sol(pv(0), [[t, 5000, *x] for t, _, *x in plan()], SLUT) == 0
assert S.mere_sol(pv(5000), plan(), MIDNAT + 12 * 3600) == 10 and S.mere_sol(None, plan(), SLUT) == S.mere_sol(pv(5000), [], SLUT) == 0
for w, ventet in ((0, True), (1500, True), (5000, False)):
    assert koer(NAT1, **{L_: '2', 'pv': pv(w)})[0] is ventet, w
# --- regel 2: planen er selv blevet for lav (4,8 planlagt, 2,9 ladet) – regel 1 ser intet
LAV = dict(p=plan(5.8), **{L_: '2.9'})
paa, e = koer(raekker([39, 39] + GOD[:13]), **LAV)
assert koer(raekker([39, 39] + GOD[:13]), **LAV, regler=[R])[1]['forklaring'].startswith(S.IKKE_TJEKKET)
assert paa and '39 %' in e['forklaring'] and '99 %' in e['forklaring'], e
paa, e = koer(raekker([39] + GOD[:14]), **LAV)  # én lav dag er for det meste vejret eller en plan, der med vilje ladede lidt: den siges på siden, ikke på telefonen
assert not paa and 'Sker det igen, får du en besked' in e['forklaring'] and '39 %' in e['forklaring'] and not e['forklaring'].startswith(S.IKKE_TJEKKET), e
assert koer(raekker([43, 39] + GOD[:13]), **LAV)[0] and koer(raekker([43, 99, 39] + GOD[:12]), **LAV)[0] and not koer(raekker([43, 99, 99, 39] + GOD[:11]), **LAV)[0], 'den næste lave dag – også med én god imellem, ikke med to'
assert koer(raekker([40] * 7 + GOD[:8]), **LAV)[0], 'advarslen står mindst en uge'
assert not koer(raekker([78, 78] + [95] * 13), **LAV)[0], '13/11: 78 % mod 95 % er normalt'
assert not koer(raekker([25, 25] + [50] * 13), **LAV)[0], 'under 30 procentpoint'
assert not koer(raekker([69, 69] + [100] * 13), **LAV)[0] and koer(raekker([59, 59] + [100] * 13), **LAV)[0]
assert not koer(raekker([39, 39] + GOD[:3]), **LAV)[0] and koer(raekker([39, 39] + GOD[:4]), **LAV)[0], 'kræver fire døgn at sammenligne med'
assert not koer(raekker([39, 39] + GOD[:13], timer=19), **LAV)[0], 'huller i målingen: intet'
assert not koer(raekker([39, 39] + GOD[:13], pris=(2.0, 2.2)), **LAV)[0], 'en grå uge uden prisforskel: batteriet skulle ikke lades'
assert not koer({**raekker([39, 39] + GOD[:13]), S.PRIS: []}, **LAV)[0] and not koer({}, **LAV)[0]
assert not koer(raekker([45, 45] + [100] * 13, lavest=31.0), **LAV)[0] and koer(raekker([45, 45] + [100] * 13, lavest=30.0), **LAV)[0], 'gråvejr om sommeren: aldrig nær reserven (20 %)'
for r, ventet in (({**R, 'fra': '00:00', 'til': '23:59'}, False), ({**R, 'fra': '15:00', 'til': '17:00'}, False), ({**R, 'aktiv': False}, True)):
    assert koer(raekker([39, 39] + GOD[:13]), **LAV, regler=[r])[0] is ventet, ('din egen regel i det sidste døgn', r)
assert not S.vaerd([1.0] * 19 + [], 0) and S.vaerd([1.0] * 12 + [2.0] * 12, 0.1) and not S.vaerd([1.0] * 12 + [2.0] * 12, 0.7)
# planen ville intet købe i de dyre timer: så var det lave niveau meningen (eller vejret), ikke en fejl
def forrige(koeb, dag='2030-12-12'):
    """Planen for en dag: kl. 17–23 er dyrest, og dér ville den købe så stor en del af forbruget."""
    t0 = int(datetime.fromisoformat(dag).replace(tzinfo=TZ).timestamp())
    return {'forrige_dag': dag, 'forrige': [[t0 + i * 1800, 0, 1000, 1000 * koeb if 34 <= i < 46 else 1000, 3.0 if 34 <= i < 46 else 1.5, 1.0] for i in range(48)]}


for gaar, ventet in ((forrige(0), True), (forrige(.24), True), (forrige(.26), False), (forrige(0, '2030-12-11'), False), ({'forrige_dag': '2030-12-12', 'forrige': None}, False), ({'forrige_dag': '2030-12-12', 'forrige': [r[:4] for r in forrige(0)['forrige']]}, False), ({}, False)):
    paa, e = koer(raekker([39] + GOD[:14]), **LAV, gaar=gaar)
    assert not paa and ('nok til de dyre timer' in e['forklaring']) is ventet, (gaar.get('forrige_dag'), e)
# --- er hændelsen i gang på siden Anlægstjek, måles der mod det normale fra før den (forløbene dag for dag: class Hus længere nede)
AABEN = {'fra': '2030-11-01', 'til': '2030-12-11', 'dage': 42, 'hoejest': 40, 'normalt': 99, 'kwh': 30.7, 'normale': 0, 'sidst': 39, 'bagud': False}
side = lambda **k: {'side': {'tidligere': [{**AABEN, **k}], 'set': '2030-12-11', 'kwh': 30.7, 'siden': ''}}  # noqa: E731
assert koer(raekker([39] * 15), **LAV, **side())[0] and not koer(raekker([92, 92] + [39] * 13), **LAV, **side())[0]
paa, e = koer(raekker([39] * 15), **LAV, **side(), regler=[{**R, 'fra': '15:00', 'til': '17:00'}])
assert not paa and 'tidsregler' in e['forklaring'], ('din egen regel i det sidste døgn kan være grunden, også mens hændelsen er i gang', e)
assert not koer(raekker([39] * 15, timer=19), **LAV, **side())[0], 'huller i det sidste døgn: ingen advarsel på et halvt døgn'
paa, e = koer(raekker([39] + GOD[:14]), **LAV, **side(dage=1), gaar=forrige(0))
assert not paa and 'Sker det igen' in e['forklaring'], ('er en hændelse i gang, forklares den næste lave dag ikke væk med planen', e)
paa, e = koer(raekker([39] * 15, pris=(2.0, 2.1)), **LAV, **side(), foer='on')  # … og en advarsel, der er slået til, står til den er overstået
assert paa and 'siden 1/11' in e['forklaring'] and '2 dage' in e['forklaring'] and not koer(raekker([39] * 15, pris=(2.0, 2.1)), **LAV, **side())[0], e
# et større batteri når ikke så højt på den samme strøm: hændelsens normale følger med, og det gamle batteris dage er ikke længere sammenligningen
assert S.haendelsens_normale(types.SimpleNamespace(st=lambda e: {'number.wattlas_batteri_kwh': '61.4'}.get(e, 'unknown')), AABEN) == 49.5
for s_, ventet in (({}, True), ({'kwh': 30.7}, True), ({'kwh': 27.0}, True), ({'kwh': 10.0}, False), ({'kwh': 60.0}, False), ({'siden': '2030-12-08'}, True), ({'siden': '2030-12-10'}, False)):
    assert koer(raekker([39, 39] + GOD[:13]), **LAV, side=s_)[0] is ventet, s_
# har du selv sat Højeste batteriniveau ned, er det det normale (0 = 100 %, under 50 regnes som 50)
for maks, ventet in (('0', True), ('100', True), ('80', True), ('60', False), ('30', False)):
    assert koer(raekker([40, 40] + GOD[:13]), **LAV, number__wattlas_maks_soc=maks)[0] is ventet, maks
assert koer(raekker([15, 15] + GOD[:13]), **LAV, number__wattlas_maks_soc='30')[0]  # (under 50 regnes som 50, som i planen)
# for få målinger til begge regler: det siges, ikke "det, det plejer"
for rows, x, tjekket in ((raekker(GOD), {}, True), (raekker(GOD), {'p': None}, True), (raekker([99, 99]), {}, True), (raekker([99, 99]), {'p': None}, False),
                         (raekker([99, 99]), {L_: 'unknown'}, False), ({**raekker([99, 99]), S.SOC: [x for x in raekker([99, 99])[S.SOC] if x['start'] < MIDNAT]}, {}, False), ({**raekker(GOD), S.PRIS: []}, {'p': None}, False), ({}, {'p': None}, False)):
    assert koer(rows, **x)[1]['forklaring'].startswith(S.IKKE_TJEKKET) is not tjekket, (x, koer(rows, **x))
# --- dit eget valg er ikke en fejl (begge regler)
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()  # noqa: E731
for rows, x in ((NAT1, {L_: '2'}), (raekker([39, 39] + GOD[:13]), LAV)):
    for d in ({'switch__emhass_styring_aktiv': 'off'}, {'switch__wattlas_skygge': 'on'}, {'binary_sensor__wattlas_ferie': 'on'},
              {'datetime__wattlas_tilsidesaet_til': iso(SLUT - 5 * 3600)}, {'datetime__wattlas_tilsidesaet_til': iso(SLUT + 3600)}):
        paa, e = koer(rows, **{**x, **d})
        assert not paa and 'Ikke tjekket' in e['forklaring'], d
    for t in (SLUT - 25 * 3600, SLUT + 400 * 86400):  # (udløbet for længst / en ugyldig tid langt ude: der tjekkes)
        assert koer(rows, **{**x, 'datetime__wattlas_tilsidesaet_til': iso(t)})[0]

# --- tidligere hændelser (siden Anlægstjek): regel 2 pr. kalenderdag. bagud: den første kørsel, der regner alle dagene på én gang
def bagud(dage, nu=datetime(2030, 12, 13, 10, 50, tzinfo=TZ), fri=(), eget=(), maks='0', regler=(), slid='0.1', pris=(1.7, 3.4), lavest=15.0, timer=24, uden_pris=(), huller=()):
    """dage: {dage siden: højeste SOC}. 0 = i dag (kun timerne indtil nu)."""
    rows = {S.SOC: [], S.PRIS: []}
    for n, m in dage.items():
        t0 = datetime.combine(nu.date() - timedelta(days=n), datetime.min.time(), TZ)
        for t in range(24 if n else nu.hour):
            s = (t0 + timedelta(hours=t)).timestamp()
            rows[S.SOC] += [{'start': s, 'max': m if t == 6 else 15.0, 'min': lavest}] if not n or t < (10 if n in huller else timer) else []
            rows[S.PRIS] += [] if n in uden_pris else [{'start': s, 'mean': pris[0] if t in (2, 3, 4, 5) else pris[1]}]
    s = {'number.wattlas_slid': types.SimpleNamespace(state=slid, attributes={}), 'number.wattlas_maks_soc': types.SimpleNamespace(state=maks, attributes={}),
         'sensor.wattlas_regler': types.SimpleNamespace(state='1', attributes={'regler': list(regler)})}
    L = Laeser(types.SimpleNamespace(states=s, data={})); L.nu = lambda: nu
    return [(x['fra'][5:], x['til'][5:], x['dage'], x['hoejest'], x['normalt'], x['normale']) for x in S.tidligere(L, {**rows, 'eget': eget}, {'fri': list(fri)})[0]['tidligere']]


B = {n: 92 for n in range(45)}
ANL = {**B, 1: 40, 2: 43, 3: 39}  # (udviklerens anlæg 13.–15/12, set den 16.)
kl = lambda t, m: datetime(2030, 12, 13, t, m, tzinfo=TZ)  # noqa: E731
assert bagud(B) == [] and bagud({}) == [] and bagud({1: 39}) == []
assert bagud(ANL) == bagud({**ANL, 0: 30}) == bagud({**ANL, 0: 30}, nu=kl(23, 50)) == [('12-10', '12-12', 3, 43, 92, 0)], bagud(ANL)  # dagen i dag er ikke slut: den bedømmes i morgen
assert bagud(ANL, nu=kl(8, 14))[0][:3] == ('12-10', '12-11', 2) and bagud(ANL, nu=kl(8, 15))[0][1] == '12-12'  # … og først efter selvtjekket, der ved, om du selv styrede
assert [bagud({**B, n: 39})[0][5] for n in (1, 2, 3, 9)] == [0, 1, 2, 2], 'overstået efter to normale dage'
assert bagud({**B, 2: 39, 4: 39}) == [('12-09', '12-11', 2, 39, 92, 1)] and bagud({**B, 2: 39, 5: 39}) == [('12-11', '12-11', 1, 39, 92, 1), ('12-08', '12-08', 1, 39, 92, 2)]
assert len(bagud({**B, 30: 39})) == 1 and bagud({**B, 31: 39}) == [], '30 dage'
assert bagud({**{n: 39 for n in range(1, 13)}, **{n: 92 for n in range(13, 45)}})[0] == ('12-01', '12-12', 12, 39, 92, 0), 'dårlige dage bliver ikke selv det normale'
lang = {**{n: 39 for n in range(25)}, **{n: 92 for n in range(25, 45)}}  # en fejl, der bliver ved, bliver stående – også når advarslen er holdt op efter 11 dage
assert bagud(lang) == [('11-19', '12-12', 24, 39, 92, 0)], bagud(lang)
assert bagud({**lang, 2: 92, 1: 92})[0][5] == 2, 'og når niveauet er tilbage, er den'
assert [len(bagud({**{n: 92 for n in range(k)}, 1: 39})) for k in (5, 6)] == [0, 1], 'kræver fire dage før'
for x in (dict(fri={'2030-12-10', '2030-12-11', '2030-12-12'}), dict(maks='50'), dict(pris=(2.0, 2.2)), dict(slid='1.4'), dict(lavest=31.0), dict(timer=19), dict(uden_pris=(1, 2, 3)),
          dict(regler=[{**R, 'fra': '00:00', 'til': '23:59'}])):
    assert bagud(ANL, **x) == [], x
assert bagud(ANL, fri={'2030-12-12', '2030-12-13'}) == [('12-10', '12-11', 2, 43, 92, 0)]  # (en fri dag tæller heller ikke som normal)
assert bagud({**{n: 45 for n in range(4, 20)}, **{n: 92 for n in range(20, 45)}, 1: 39, 2: 39, 3: 39}, uden_pris=range(4, 20)) == [('12-10', '12-12', 3, 39, 92, 0)]  # (16 dage uden priser flytter ikke det normale)
assert bagud({**{n: 62 for n in range(4, 20)}, **{n: 92 for n in range(20, 45)}, 1: 39, 2: 39, 3: 39}, uden_pris=range(4, 20)) == [('12-10', '12-12', 3, 39, 92, 0)]  # (… heller ikke, når de ikke er helt lave)
assert bagud(ANL, uden_pris=(0, 1)) == [('12-10', '12-11', 2, 43, 92, 0)]  # (uden pris: hverken dårlig eller normal)
assert bagud({n: (39 if n == 1 else 92) for n in range(45) if n not in (2, 3)}, timer=23)[0][:3] == ('12-12', '12-12', 1)
assert bagud({**B, 1: 39, 3: 39})[0][5] == 0 and bagud({**B, 2: 39, 4: 39})[0][5] == 1, 'en ny dårlig dag: de to normale dage tælles forfra'
assert len(bagud({**B, **{n: 39 for n in range(4, 14)}, 1: 39})) == 2, 'dagene i en hændelse er aldrig en del af det normale bagefter'
assert bagud({**B, 2: 39}, huller=(1,))[0][5] == 0, 'en dag med huller er heller ikke normal'
assert bagud({**{n: 62 for n in range(16)}, 1: 38, **{n: 99 for n in range(16, 45)}}) == [], 'kun de 14 dage før er det normale'


class Hus:
    """Dag for dag, som i virkeligheden: hver morgen ses kun de sidste 45 døgn, og det gemte fra dagen før går med. niv(dag) = højeste SOC (None: ingen måling)."""
    def __init__(self, niv, foerste='2030-01-01', **st):
        self.niv, self.d, self.gemt, self.eget, self.regler, self.paa = niv, datetime.fromisoformat(foerste).replace(tzinfo=TZ), {}, [], [], False
        self.flad, self.uden_pris, self.fuld, self.fald, self.bund, self.e, self.koeb = set(), set(), set(), set(), {}, {}, None  # dage uden prisforskel, uden priser, hvor batteriet bliver ved med at være næsten fuldt, og hvor det kun falder
        self.st = {'number.wattlas_batteri_kwh': '10', 'number.wattlas_reserve': '15', 'number.wattlas_slid': '0.1', 'number.wattlas_maks_soc': '0', **st}

    def dag(self, n):
        return self.d.date() + timedelta(days=n)

    def morgen(self, n, kl=(8, 20), selv=False, **gemt):
        nu, r = datetime.combine(self.dag(n), datetime.min.time(), TZ).replace(hour=kl[0], minute=kl[1]), {S.SOC: [], S.PRIS: []}
        t, i = (nu - timedelta(days=45)).timestamp() // 3600 * 3600, 0
        while t < nu.timestamp():
            da = datetime.fromtimestamp(t, TZ); x, v = da.date(), self.niv((da.date() - self.d.date()).days)
            if v is not None:
                r[S.SOC].append({'start': t, 'max': max(15.0, 92 - 4 * da.hour) if x in self.fald else v if da.hour in (4, 5, 6) or x in self.fuld else 16.0,
                                 'min': max(15.0, 88 - 4 * da.hour) if x in self.fald else v - 5 if x in self.fuld else self.bund.get(x, 15.0)})
            if x not in self.uden_pris:
                r[S.PRIS].append({'start': t, 'mean': 2.0 if x in self.flad else 1.7 if da.hour in (2, 3, 4, 5) else 3.4})
            t += 3600
        r['eget'] = [[max(a.timestamp(), nu.timestamp() - 11 * 86400), min(b.timestamp(), nu.timestamp())] for a, b in self.eget if b > nu - timedelta(days=11) and a < nu]  # (recorderen husker ikke længere)
        s = {e: types.SimpleNamespace(state=v, attributes={}) for e, v in {'switch.emhass_styring_aktiv': 'on', S.SELVTJEK: 'on' if self.paa else 'off', **self.st}.items()}
        s[S.TJEKSIDEN] = types.SimpleNamespace(state='x', attributes=self.gemt); s[S.SELVTJEK].attributes = self.e
        if self.koeb is not None:  # (så meget af forbruget i de dyre timer ville planen for i går købe)
            s[S.DAGSPLAN] = types.SimpleNamespace(state=self.dag(n).isoformat(), attributes=forrige(self.koeb, self.dag(n - 1).isoformat()))
        s['sensor.wattlas_regler'] = types.SimpleNamespace(state='1', attributes={'regler': self.regler})
        L = Laeser(types.SimpleNamespace(states=s, data={})); L.nu = lambda: nu
        if selv:  # (det daglige selvtjek kl. 08.15)
            self.paa, self.e = S.selvtjek(L, r); return
        g = {**self.gemt, **gemt}
        g |= {'siden': S.sammenlign_fra(L, g), 'kwh': float(self.st['number.wattlas_batteri_kwh'])}
        self.gemt = g | S.tidligere(L, r, g)[0]
        return self.gemt['tidligere']

    def koer(self, fra, til):
        self.log = []  # advarslen kl. 08.15, dag for dag
        for n in range(fra, til + 1):
            self.morgen(n, (8, 15), True); self.log.append(self.paa); ud = self.morgen(n)
        return ud

    def selvstyret(self, fra, til, kl0=0, kl1=0):
        a, b = (datetime.combine(self.dag(n), datetime.min.time(), TZ).replace(hour=k) for n, k in ((fra, kl0), (til, kl1)))
        self.eget.append((a, b))


kort = lambda ud: [(x['dage'], x['normale']) for x in ud]  # noqa: E731
# 60 (og 200) dage med samme fejl: hændelsen bliver stående med sin første dato og sit oprindelige normale – også når dagene før den ikke hentes mere
h = Hus(lambda n: 92 if n < 60 or n >= 260 else 39)
assert h.koer(50, 60) == [] and kort(h.koer(61, 120)) == [(60, 0)]
x = h.koer(121, 260)[0]
assert (x['fra'], x['til'], x['dage'], x['normalt'], x['sidst'], x['bagud']) == (h.dag(60).isoformat(), h.dag(259).isoformat(), 200, 92, 39, False), x
assert kort(h.koer(261, 261)) == [(200, 1)] and h.morgen(261) == h.morgen(261, (23, 0)) and kort(h.morgen(261)) == [(200, 1)]  # (Tjek nu igen: intet tælles to gange)
assert h.gemt['tidligere'][0]['sidst'] == 92 and kort(h.koer(262, 262)) == [(200, 2)] and h.koer(263, 291) == [] and h.koer(292, 320) == []  # overstået, og væk efter 30 dage
# advarslen kl. 08.15 følger hændelsen: til den anden morgen i træk, og fra, når den er overstået – ikke før
h = Hus(lambda n: 92 if n < 60 or n >= 120 else 39); h.flad.update(h.dag(n) for n in range(70, 80)); h.uden_pris.update(h.dag(n) for n in range(85, 88))
h.koer(50, 125); assert h.log == [False] * 11 + [True] * 61 + [False] * 4, h.log
# … også et tilbagefald lige efter en lang hændelse (for få gode dage til et nyt normalt)
h = Hus(lambda n: 92 if n < 60 or n in (110, 111) else 39); h.koer(50, 114); assert h.log == [False] * 11 + [True] * 51 + [False] + [True] * 2 and len(h.gemt['tidligere']) == 2, h.log
# planen dækkede selv de dyre timer: tre lave dage i træk er meningen, den fjerde ikke (batteriet tager måske ikke imod). Var planen for lav, siges det den anden morgen
for koeb, dage_, log in ((0, 3, [False] * 16), (0, 5, [False] * 14 + [True]), (.6, 3, [False] * 11 + [True] * 4 + [False])):
    h = Hus(lambda n, k=dage_: 39 if 60 <= n < 60 + k else 92); h.koeb = koeb; h.koer(50, 65); assert h.log[:len(log)] == log, (koeb, dage_, h.log)
# en lang ferie, en uge uden prisforskel eller uden målinger før en varig fejl: den ses alligevel
for navn, saet in (('ferie', lambda h: h.selvstyret(60, 81)), ('ingen prisforskel', lambda h: h.flad.update(h.dag(n) for n in range(59, 81))), ('ingen målinger', lambda h: None)):
    h = Hus(lambda n: 92 if n < 60 else 39 if n >= 81 else 45 if navn != 'ingen målinger' else None); saet(h)
    assert kort(h.koer(50, 90)) == [(9, 0)] and h.log == [False] * (33 if navn == 'ingen målinger' else 32) + [True] * (8 if navn == 'ingen målinger' else 9), (navn, h.log, h.gemt)
# din egen styring findes i recorderens historik, også når den er slut: stoppet med hånden kl. 07, og når Home Assistant var slukket kl. 08.15. Under en time tæller ikke
h = Hus(lambda n: 92 if n != 60 else 39); h.selvstyret(60, 60, 0, 7); assert h.koer(50, 70) == [] and not any(h.log) and h.gemt['fri'] == [h.dag(60).isoformat()]
h = Hus(lambda n: 92 if n != 60 else 39); h.selvstyret(59, 60, 22, 7); h.koer(50, 59); assert h.morgen(62) == [] and h.gemt['fri'] == [h.dag(n).isoformat() for n in (59, 60)]
h.koer(63, 104); assert h.gemt['fri'] == [h.dag(n).isoformat() for n in (59, 60)]; h.koer(105, 107); assert h.gemt['fri'] == [], h.gemt['fri']
h = Hus(lambda n: 92 if n != 60 else 39); h.eget = [(datetime.combine(h.dag(60), datetime.min.time(), TZ), datetime.combine(h.dag(60), datetime.min.time(), TZ) + timedelta(minutes=59))]
assert kort(h.koer(50, 61)) == [(1, 0)] and not any(h.log)  # (én dag: på siden, ingen besked)
h = Hus(lambda n: 92 if n < 60 else 39); h.koer(50, 60); h.morgen(60, (23, 55)); h.morgen(61, (0, 5)); assert h.gemt['set'] == h.dag(59).isoformat() and kort(h.morgen(61)) == [(1, 0)]  # (Tjek nu lige efter midnat)
TIL = lambda v, t: types.SimpleNamespace(state=v, last_updated=datetime.fromtimestamp(t, timezone.utc))  # noqa: E731
assert S.perioder({'switch.emhass_styring_aktiv': [TIL('on', 0), TIL('off', 10), TIL('unavailable', 20), TIL('off', 30)], S.SKYGGE_K: [TIL('off', 0), TIL('on', 5), TIL('off', 9)], 'x': [TIL('on', 1)]}, 50) == [[10, 20], [30, 50], [5, 9]]
assert S.egen_styring({'eget': [[0, 10], [1e6, 1e6 + 1800], [1e6 + 7200, 1e6 + 9000]]}, 1e6, 1e6 + 86400) and not S.egen_styring({'eget': [[0, 1e6], [1e6, 1e6 + 1800]]}, 1e6, 1e6 + 86400)  # (kun tiden den dag, lagt sammen)
# én ladning hen over midnat er ikke to normale dage
assert S._ladet_til([[15, 15]] * 22 + [[60, 15], [92, 60]]) == 92 and S._ladet_til([[92, 80]] + [[80 - 3 * i, 77 - 3 * i] for i in range(20)] + [[41, 18]]) == 41 and S._ladet_til([[90, 80]] * 24) == 0
# genstart (eller et par dage slukket) under en hændelse: det gemte er JSON, og de manglende dage bedømmes bagefter, hver én gang
import json  # noqa: E402
h = Hus(lambda n: 92 if n < 60 else 39)
h.koer(50, 65); h.gemt = json.loads(json.dumps(h.gemt)); assert kort(h.morgen(70)) == [(10, 0)]
assert kort(h.morgen(70, tidligere=None, set=None)) == [(10, 0)] and h.gemt['tidligere'][0]['bagud']  # (intet gemt: regnes bagud igen)
# dage uden målinger, med din egen styring eller regel, og et batteri, der kun falder: hverken dårlige eller normale. Advarslen står ikke, mens du selv styrer
for navn, saet in (('målinger', lambda h: setattr(h, 'niv', lambda n: 92 if n < 60 else 39 if n < 63 else None)), ('egen styring', lambda h: h.selvstyret(63, 130)),
                   ('regel', lambda h: h.regler.append({**R, 'fra': '00:00', 'til': '23:59', 'dage': 'engang', 'start': datetime.combine(h.dag(63), datetime.min.time(), TZ).timestamp(), 'slut': 2e9}))):
    h = Hus(lambda n: 92 if n < 60 or n >= 63 else 39); saet(h)
    assert kort(h.koer(55, 110)) == [(3, 0)], (navn, h.gemt)
    assert h.paa is (navn == 'målinger') and (h.paa or h.e['forklaring'].startswith(S.IKKE_TJEKKET)), (navn, h.e)
# det modsatte: er batteriet ladet op igen, er fejlen væk – også når priserne er flade eller mangler, og når et stort batteri kun svinger lidt. Ellers stod
# advarslen på et sundt batteri
for navn, saet in (('prisforskel', lambda h: h.flad.update(h.dag(n) for n in range(63, 130))), ('priser', lambda h: h.uden_pris.update(h.dag(n) for n in range(63, 130))),
                   ('stort batteri', lambda h: h.fuld.update(h.dag(n) for n in range(64, 130)))):
    h = Hus(lambda n: 92 if n < 60 or n >= 63 else 39); saet(h)
    assert kort(h.koer(55, 75)) == [(3, 2)] and h.log == [False] * 6 + [True] * 4 + [False] * 11, (navn, h.log, h.gemt)
# … men en dag, hvor det kun falder fra i går og ender ved reserven, viser ikke, at det bliver ladet
h = Hus(lambda n: 92 if n < 60 else 39); h.koer(55, 62); h.fald = {h.dag(n) for n in range(62, 80)}; assert kort(h.koer(63, 75)) == [(2, 0)], h.gemt
# en dag med din egen styring midt i en fejl, og bagefter dage uden grund til at lade: advarslen kommer tilbage, for hændelsen er ikke overstået
h = Hus(lambda n: 92 if n < 60 else 39); h.selvstyret(65, 66); h.flad.update(h.dag(n) for n in range(64, 80)); h.koer(55, 75)
assert h.log == [False] * 6 + [True] * 4 + [False, False] + [True] * 9 and kort(h.gemt['tidligere']) == [(4, 0)], (h.log, h.gemt)
h.niv = lambda n: 92 if n < 60 or n >= 76 else 39; h.koer(76, 80); assert h.log == [True, True, False, False, False] and h.e['varslet'] is False, h.log
# en lav dag, der ikke kom ned mod reserven, er hverken dårlig eller normal – og en lav dag uden grund til at lade flytter ikke det normale, mens hændelsen er i gang
h = Hus(lambda n: 92 if n < 60 else 39 if n < 63 else 54); h.bund = {h.dag(n): 30.0 for n in range(63, 70)}; assert kort(h.koer(55, 68)) == [(3, 0)]
h = Hus(lambda n: 92 if n < 60 else 39); h.flad.update(h.dag(n) for n in range(62, 76)); assert kort(h.koer(55, 80)) == [(6, 0)]
h = Hus(lambda n: 39 if 60 <= n < 65 else 92); h.uden_pris.update(h.dag(n) for n in (61, 62, 63))
assert kort(h.koer(55, 65)) == [(2, 0)]  # (tre dage uden priser midt i fejlen: den fortsætter)
h = Hus(lambda n: 92); h.flad.update(h.dag(n) for n in range(60, 90)); h.niv = lambda n: 92 if n < 60 else 25
assert h.koer(50, 90) == []  # 30 dage uden grund til at lade
# lave dage, der ikke kom ned mod reserven, er ikke en fejl – men de bliver heller aldrig det normale: en rigtig fejl bagefter ses stadig mod 92 %
h = Hus(lambda n: 92 if n < 60 else 50 if n < 75 else 39); h.bund = {h.dag(n): 45.0 for n in range(60, 75)}
assert kort(h.koer(50, 80)) == [(5, 0)] and h.gemt['tidligere'][0]['normalt'] == 92, h.gemt
assert kort(h.morgen(80, tidligere=None, set=None)) == [(5, 0)] and h.gemt['tidligere'][0]['normalt'] == 92  # (også regnet bagud)
# dage uden grund til at lade siger intet om det normale, heller ikke når batteriet var halvfuldt: fejlen bagefter måles mod 92 %
h = Hus(lambda n: 92 if n < 60 else 62 if n < 80 else 39); h.flad.update(h.dag(n) for n in range(60, 80))
assert kort(h.koer(50, 83)) == [(3, 0)] and h.gemt['tidligere'][0]['normalt'] == 92, h.gemt
# højeste batteriniveau sat ned midt i en lang fejl: fejlens dage bliver ikke det normale, så den næste fejl ses også
h = Hus(lambda n: 92 if n < 60 else 39 if n < 73 else 60 if n < 76 else 16); h.koer(50, 73); h.st['number.wattlas_maks_soc'] = '60'
assert kort(h.koer(74, 78)) == [(2, 0), (13, 2)], h.gemt
# ændrede indstillinger laver ikke om på dage, der er bedømt: reserven 10 → 40 %, slid ned, en ny fast regel
h = Hus(lambda n: 92 if n < 60 else 35, **{'number.wattlas_reserve': '4', 'number.wattlas_slid': '1.4'})
assert h.koer(50, 63) == []  # (det kunne ikke betale sig)
h.st |= {'number.wattlas_reserve': '40', 'number.wattlas_slid': '0'}
assert kort(h.morgen(64)) == [(1, 0)] and h.gemt['tidligere'][0]['fra'] == h.dag(63).isoformat()  # kun dagen i går
assert h.morgen(64, tidligere=None, set=None)[0]['bagud'] is True  # (den første kørsel kender ikke de gamle indstillinger: det siges)
h = Hus(lambda n: 92 if n < 60 else 39); foer = h.koer(50, 63); h.regler = [{**R, 'fra': '00:00', 'til': '23:59'}]
assert kort(h.koer(64, 70)) == kort(foer) == [(3, 0)]
# højeste batteriniveau sat til 70 % er ikke en fejl – heller ikke midt i en hændelse, der så kan blive overstået
h = Hus(lambda n: 92 if n < 60 else 70, **{'number.wattlas_maks_soc': '0'}); h.koer(50, 60); h.st['number.wattlas_maks_soc'] = '70'
assert h.koer(61, 90) == []
h = Hus(lambda n: 92 if n < 60 else 39 if n < 63 else 50); h.koer(50, 63); h.st['number.wattlas_maks_soc'] = '50'
assert kort(h.koer(64, 65)) == [(3, 2)]
# batteriet udvides fra 10 til 30 kWh: den samme strøm når ikke så højt. De nye dage er sammenligningen
h = Hus(lambda n: 92 if n < 60 else 31); h.koer(50, 60); h.st['number.wattlas_batteri_kwh'] = '30'
assert h.koer(61, 100) == [] and h.gemt['siden'] == h.dag(61).isoformat(), h.gemt
h.niv = lambda n: 92 if n < 60 else 80 if n < 101 else 20
assert kort(h.koer(101, 103)) == [(2, 0)] and h.gemt['tidligere'][0]['normalt'] == 80  # … og en rigtig fejl ses igen
h = Hus(lambda n: 92 if n < 60 else 39 if n < 63 else 45); h.koer(50, 63); h.st['number.wattlas_batteri_kwh'] = '30'
assert kort(h.koer(64, 65)) == [(3, 2)]  # (midt i en hændelse)
for kap in ('5', '10', '15', '30', '60'):  # hændelserne regnes i %, så batteriets størrelse er ligegyldig. Regel 1 regner i kWh: en fjerdedel af batteriet
    h = Hus(lambda n: 92 if n < 60 else 39, **{'number.wattlas_batteri_kwh': kap}); assert kort(h.koer(55, 63)) == [(3, 0)], kap
    k_ = float(kap)
    for ladet, ventet in ((0.1 * k_, True), (0.45 * k_, False), (0.8 * k_, False)):
        assert koer(NAT1, **{L_: str(ladet)}, p=plan(0.8 * k_), number__wattlas_batteri_kwh=kap)[0] is ventet, (kap, ladet)
# lige efter en hændelse er der for få gode dage: en ny fejl ses alligevel
h = Hus(lambda n: 92 if n < 60 or n in (80, 81) else 39); assert kort(h.koer(55, 84)) == [(2, 0), (20, 2)]
# "Det er mit eget valg": hændelsen er afsluttet, og det nye niveau bliver det normale – en ny, rigtig fejl ses igen
h = Hus(lambda n: 92 if n < 60 else 50 if n < 90 else 10, **{'number.wattlas_reserve': '5'}); h.niv = lambda n: 92 if n < 60 else 50 if n < 90 else 16
h.koer(50, 63); valg = [{**h.gemt['tidligere'][0], 'normale': 2, 'valgt': True}]
h.morgen(63, siden=h.dag(63).isoformat(), tidligere=valg); assert kort(h.koer(64, 90)) == [(3, 2)] and h.gemt['tidligere'][0]['valgt']
assert kort(h.koer(91, 92))[0] == (2, 0) and h.gemt['tidligere'][0]['normalt'] == 50, h.gemt
# sommer- og vintertid (Europe/Copenhagen: 31/3 har 23 timer, 27/10 har 25): hver dag er sin egen dato, og ingen tælles to gange
for skift in ('2030-03-31', '2030-10-27'):
    s0 = (datetime.fromisoformat(skift) - datetime(2030, 1, 1)).days; h = Hus(lambda n: 39 if s0 - 1 <= n <= s0 + 1 else 92)
    assert kort(h.koer(s0 - 5, s0 + 4)) == [(3, 2)] and (h.gemt['tidligere'][0]['fra'], h.gemt['tidligere'][0]['til']) == (h.dag(s0 - 1).isoformat(), h.dag(s0 + 1).isoformat()), h.gemt
assert not any('hændelse' in str(v) for v in koer(raekker(GOD))[1].values())  # (tænder aldrig advarslen)

# --- koblet på: beskeden, Wattlas-problem, kl. 08:15, og svaret står til næste dag (ingen forsinkelse, der kan give "Normal igen" efter 3 min)
assert E in SB.PROBLEMER and E in kilder.ALARMER
b = S.SENSORER[0]
assert b in sensor.SENSORER and (b.kl, b.husk, b.domaene, b.til_s, b.fra_s, b.minut) == ((8, 15, 0), True, 'binary_sensor', 0, 0, False)
for f in (REPO / 'custom_components' / 'wattlas').glob('*.py'):  # ingen styring læser den
    if f.name not in ('selvtjek.py', 'sensor.py', 'binary_sensor.py', 'kilder.py', 'statusbeskeder.py', 'anlaegstjek.py', 'haendelser.py', 'overvaagning.py'):
        assert 'selvtjek' not in f.read_text(encoding='utf8'), f.name


async def entiteten():
    import homeassistant.components.recorder as R
    import homeassistant.components.recorder.history as HI
    import homeassistant.components.recorder.statistics as ST
    kald, lav = [], BIN.SelvtjekSensor(b)

    class Rec:
        async def async_add_executor_job(self, f, *a):
            return f(*a)
    gl, hist = (R.get_instance, ST.statistics_during_period, S.selvtjek, HI.get_significant_states), []
    R.get_instance = lambda h: Rec()
    ST.statistics_during_period = lambda *a: kald.append(a) or {'x': 1}
    nu_ = dt_util.utcnow()
    HI.get_significant_states = lambda h, fra, til=None, entity_ids=None, filters=None, include_start_time_state=True, significant_changes_only=True, minimal_response=False, no_attributes=False: hist.append(
        (fra, entity_ids, significant_changes_only, include_start_time_state)) or {S.SKYGGE_K: [types.SimpleNamespace(state='on', last_updated=nu_)]}
    S.selvtjek = lambda L, rows: (rows['x'] == 1 and rows['eget'][0][0] == nu_.timestamp(), {'forklaring': 'f'})
    try:
        lav.hass = types.SimpleNamespace(config=types.SimpleNamespace(components=set()), is_stopping=False)
        await lav.async_update()
        assert lav.is_on is None and not kald, 'uden recorder: intet'
        lav.hass.config.components = {'recorder'}
        lav.hass.is_stopping = True
        await lav.async_update()
        assert not kald, 'under nedlukning: intet'
        lav.hass.is_stopping = False
        await lav.async_update()
        assert lav.is_on is True and lav.extra_state_attributes == {'forklaring': 'f'}
        assert kald[0][3] == {S.SOC, S.PRIS} and kald[0][4] == 'hour' and {'max', 'mean'} <= kald[0][6]
        assert dt_util.utcnow() - kald[0][1] > timedelta(days=45)
        assert set(hist[0][1]) == set(S.EGET) and hist[0][2:] == (False, True) and timedelta(days=10) < dt_util.utcnow() - hist[0][0] < timedelta(days=12), hist
        skrevet = []
        lav.async_schedule_update_ha_state = lambda f: skrevet.append(f)
        lav._aendret(None)
        assert skrevet == [True], 'kl. 08:15 hentes der på ny'
        # "Det er mit eget valg": slukket med det samme, uden "Normal igen" (teksten begynder med Ikke tjekket)
        lav.async_write_ha_state = lambda: skrevet.append(lav.is_on); lav._eget_valg()
        assert skrevet[1:] == [False] and lav.extra_state_attributes == {'forklaring': S.VALGT, 'varslet': False} and S.VALGT.startswith(S.IKKE_TJEKKET)
    finally:
        R.get_instance, ST.statistics_during_period, S.selvtjek, HI.get_significant_states = gl
asyncio.run(entiteten())
print('OK')
