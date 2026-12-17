# Anlægstjek (1.1.11, anlaegstjek.py): Wattlas regner seks ting hos alle. Her: fundene, det der ikke kunne regnes (aldrig vist som i orden), og at
# modulet intet ved om en AI (den har sin egen test: test_ai_overvaagning.py). Kør: python tests/test_anlaegstjek.py
import asyncio, pathlib, re, sys, types
from datetime import datetime, timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / 'tests'))
from homeassistant.core import callback  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import anlaegstjek as I, selvtjek as S_, indstilling, sensor  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402
from tvillingtest import ny_hass  # noqa: E402

TZ = dt_util.get_time_zone('Europe/Copenhagen')
NU = datetime(2030, 3, 10, 19, 31, tzinfo=TZ)  # en søndag
d = lambda n: (NU.date() - timedelta(days=n)).isoformat()  # noqa: E731
DAG = {'pv': 10.0, 'last': 40.0, 'ind': 33.0, 'ud': 1.0, 'bat': 20.0, 'afl': 19.0, 'sparet': 20.0, 'koeb': 66.0, 'salg': 1.0, 'maal': 25.0}
dage = lambda fra, til, **k: [{'d': d(n), **DAG, **k} for n in range(fra, til - 1, -1)]  # noqa: E731


def laes(st=None, attr=None):
    st = {'number.wattlas_batteri_kwh': '10', 'number.wattlas_reserve': '15', 'number.wattlas_slid': '0.1', **(st or {})}
    L = Laeser(types.SimpleNamespace(states={e: types.SimpleNamespace(state=v, attributes=(attr or {}).get(e, {})) for e, v in st.items()}, data={}))
    L.nu = lambda: NU
    return L


MIDNAT = NU.replace(hour=0, minute=0).timestamp()


def fund(uge=None, foer=None, rows=None, **k):
    return [x['id'] for x in I.find(dage(7, 1) if uge is None else uge, dage(35, 8) if foer is None else foer, rows or {}, laes(**k), MIDNAT)[0]]


# --- regnestykkerne: en almindelig uge giver intet, og hvert fund har sin grænse ---
assert fund() == []
assert fund(uge=dage(7, 4, pv=60.0)) == []  # for få dage: intet regnes
assert fund(uge=dage(7, 1, pv=30.0)) == ['maaling'] and fund(uge=dage(7, 1, pv=18.0)) == []
x = I.find(dage(7, 1, pv=30.0), [], {}, laes(), MIDNAT)[0][0]
assert 'for lidt i regnskabet' in x['tekst'] and '574 kWh' in x['tekst'] and '427 kWh' in x['tekst'], x['tekst']
assert 'for meget i regnskabet' in I.find(dage(7, 1, last=70.0), [], {}, laes(), MIDNAT)[0][0]['tekst']
uden_afl = [{k: v for k, v in x.items() if k != 'afl'} for x in dage(7, 1)]
assert fund(uge=uden_afl) == [] and I.summer(uden_afl, laes())['afl'] is None  # ukendt afladet er ikke 0
gemt_0 = I.raekker(dage(35, 1, afl=0.0), d(35), d(1))  # … og til og med 1.1.10 blev en ukendt tæller gemt som 0
assert fund(uge=gemt_0[-7:], foer=gemt_0[:-7]) == [] and 'afl' in I.raekker(dage(1, 1, afl=0.0, bat=0.0), d(1), d(1))[0]
intet = I.find(dage(7, 1, pv=0.0, ind=0.0, afl=0.0, bat=0.0, ud=0.0), [], {}, laes(), MIDNAT)[0][0]  # kun forbruget måles: ingen division med 0
assert intet['id'] == 'maaling' and 'giver 0 kWh' in intet['tekst'] and '(100 %)' in intet['tekst'], intet
assert fund(uge=dage(7, 1, afl=14.0), foer=dage(35, 8, afl=14.0)) == ['batteritab'] and fund(uge=dage(7, 1, afl=16.0), foer=dage(35, 8, afl=16.0)) == []
# fem gange batteriet, 10 % tab, og batteriet gik fra 10 til 100 %: det er ikke et tab på 26 %
assert fund(uge=dage(7, 1, bat=50 / 14, afl=36.9 / 14, ind=20.0, last=28.0), foer=dage(14, 8, bat=50 / 14, afl=36.9 / 14)) == []
assert fund(uge=dage(7, 1, last=55.0, ind=48.0)) == ['forbrug'] and fund(uge=dage(7, 1, last=50.0, ind=43.0)) == []
assert fund(uge=dage(7, 1, last=55.0, ind=48.0), foer=dage(16, 8)) == []  # for få dage at sammenligne med
SALG = dict(ud=8.0, pv=17.0, salg=4.0)
assert I.summer(dage(7, 1, ind=0.1, koeb=0.9), laes())['kr_kwh'] is None  # (0,7 kWh på en uge: prisen siger intet)
MAALER = {I.NET_IMPORT: 'sensor.elmaaler'}  # (kronerne er elmålerens, kWh inverterens: ingen pris pr. kWh)
assert I.summer(dage(7, 1), laes(MAALER))['kr_kwh'] is None and fund(uge=dage(7, 1, **SALG), st=MAALER) == []
assert fund(uge=dage(7, 1, **SALG)) == ['solsalg'] and fund(uge=dage(7, 1, **{**SALG, 'salg': 13.0})) == []
for e, v in (('switch.wattlas_forbruger2_aktiv', 'on'), ('switch.wattlas_varmtvand', 'on'), ('select.wattlas_lader_tilstand', 'sol'), ('switch.wattlas_batterisalg', 'on')):
    assert fund(uge=dage(7, 1, **SALG), st={e: v}) == [], e  # gør det allerede


def rows(dage_paa_bunden, soc=40.0):
    r = {I.SOC: [], I.PRIS: []}
    for i in range(7):
        for t in range(24):
            s = MIDNAT - 86400 * (i + 1) + 3600 * t
            m = 4.0 if 16 <= t < 22 else 1.0; r[I.PRIS].append({'start': s, 'mean': m, 'min': m, 'max': m})
            r[I.SOC].append({'start': s, 'mean': soc if i < dage_paa_bunden and t >= 19 else 80.0, 'max': 90.0, 'min': 30.0})
    return r


assert fund(rows=rows(4), st={'number.wattlas_reserve': '40'}) == ['reserve'] and fund(rows=rows(3), st={'number.wattlas_reserve': '40'}) == []
assert fund(rows=rows(7, 20.0), st={'number.wattlas_reserve': '20'}) == []  # reserven er allerede lav
assert '2,0 kWh mere' in I.find(dage(7, 1), [], rows(7), laes({'number.wattlas_reserve': '40'}), MIDNAT)[0][0]['tekst']
S_ON = dict(st={'binary_sensor.emhass_ui_selvtjek': 'on'}, attr={'binary_sensor.emhass_ui_selvtjek': {'forklaring': 'F'}})
assert fund(**S_ON) == ['selvtjek']
assert I.raekker([{'d': d(1)}, {'d': d(2), **DAG, 'pv': 'x'}, 'x', {'d': d(3), **DAG}, {'d': d(9), **DAG}], d(7), d(1)) == [{'d': d(3), **DAG}]

# --- målehuller: prisen pr. købt kWh må ligge mellem dagens laveste og højeste timepris (udviklerens 2/12: 7,2 kWh for 166,65 kr., timepriser 1,67–4,46)
HUL = {**DAG, 'ind': 7.2, 'koeb': 166.65}
ugen = lambda x: [*dage(7, 4), {'d': d(3), **x}, *dage(2, 1)]  # noqa: E731
TZ_ = NU.tzinfo
for x, ventet in ((HUL, True), (DAG, False), ({**DAG, 'ind': 33.0, 'koeb': 136.0}, False), ({**DAG, 'ind': 33.0, 'koeb': 138.5}, True),  # (højst 4 kr.: 132,4 + 5)
                  ({**DAG, 'ind': 33.0, 'koeb': 28.5}, False), ({**DAG, 'ind': 33.0, 'koeb': 27.0}, True), ({**DAG, 'ind': 0.0, 'koeb': 4.0}, False), ({**DAG, 'ind': 0.0, 'koeb': 9.0}, True)):
    n, h = I.maalehuller(ugen(x), rows(0), TZ_)
    assert n == 7 and [y['d'] for y, _ in h] == ([d(3)] if ventet else []), (x, h)
assert I.maalehuller(ugen(HUL), {}, TZ_) == (0, [])  # ingen priser: intet regnes
negativ = {I.PRIS: [{**r, **{k: r[k] - 2 for k in ('mean', 'min', 'max')}} for r in rows(0)[I.PRIS]]}  # (timepriser −1 til 2 kr.)
assert I.maalehuller(ugen({**DAG, 'koeb': -20.0}), negativ, TZ_)[1] == [] and len(I.maalehuller(ugen({**DAG, 'koeb': -60.0}), negativ, TZ_)[1]) == 1
kvarter = {I.PRIS: [{**r, 'min': r['min'] - 0.4, 'max': r['max'] + 0.4} for r in rows(0)[I.PRIS]]}  # (kvarterpriser: 33 kWh købt i de billigste kvarterer er ikke et hul)
for kr in (22.0, 145.0):
    assert I.maalehuller(ugen({**DAG, 'ind': 33.0, 'koeb': kr}), kvarter, TZ_)[1] == [] and I.maalehuller(ugen({**DAG, 'ind': 33.0, 'koeb': kr}), rows(0), TZ_)[1]
h = I.find(ugen(HUL), dage(35, 8), rows(0), laes(), MIDNAT)[0]
assert [x['id'] for x in h] == ['hul'] and h[0]['titel'] == 'Der mangler målinger fra 7/3' and '167 kr. for 7 kWh, altså 23,1 kr. pr. kWh' in h[0]['tekst'], h
to, fem = ([*dage(7, 6), *({'d': d(n), **HUL} for n in range(5, 5 - k, -1)), *dage(5 - k, 1)] for k in (2, 5))
for x, titel, samme in ((to, 'Der mangler målinger fra 5/3 og 6/3', 'Det samme gælder 6/3.'), (fem, 'Det betalte passer ikke med elprisen på 5 dage', 'Det samme gælder 6/3, 7/3, 8/3 og 9/3.')):
    f_ = [y for y in I.find(x, dage(35, 8), rows(0), laes(), MIDNAT)[0] if y['id'] == 'hul']
    assert len(f_) == 1 and f_[0]['titel'] == titel and f_[0]['tekst'].startswith('5/3 er der betalt') and samme in f_[0]['tekst'], f_  # (ét fund, ikke ét pr. dag)
assert 'Det samme' not in h[0]['tekst'] and 'hul' not in I.FORSLAG and fund(uge=ugen(HUL), rows=rows(0), st=MAALER) == []  # (elmåleren: kr. og kWh kommer fra to målere)
assert 'kr. pr. kWh' not in I.find(ugen({**DAG, 'ind': 0.0, 'koeb': 9.0}), [], rows(0), laes(), MIDNAT)[0][0]['tekst']

# --- status pr. tjek: det, der ikke kunne regnes, er aldrig "ok"
S_OFF = dict(st={I.SELVTJEK: 'off'}, attr={I.SELVTJEK: {'forklaring': 'Batteriet fik den strøm, det plejer.', 'dag': d(0)}})


def status(uge=None, foer=None, r=None, **k):
    return {x['navn']: (x['status'], x['hvorfor']) for x in I.status(*I.find(dage(7, 1) if uge is None else uge, dage(35, 8) if foer is None else foer, rows(0) if r is None else r, laes(**k), MIDNAT))}


mangler = lambda **k: sorted(n for n, (s, h) in status(**k).items() if s == 'mangler' and h)  # noqa: E731
assert [s for s, _ in status(**S_OFF).values()] == ['ok', 'ok', 'ok', 'uaktuelt', 'uaktuelt', 'ok'], status(**S_OFF)
# … og det, der ikke er aktuelt på anlægget, er hverken "ingen afvigelser" eller en mangel, og der står hvorfor
assert status(**S_OFF)['Batteriet i de dyre timer'][1] == 'Ikke aktuelt: reserven er allerede lav.' and status(**S_OFF)['Salg af sol'][1] == 'Ikke aktuelt: du solgte næsten ingen strøm.'
assert status(uge=dage(7, 1, **SALG), st={**S_OFF['st'], 'switch.wattlas_varmtvand': 'on'}, attr=S_OFF['attr'])['Salg af sol'] == ('uaktuelt', 'Ikke aktuelt: du har allerede noget, der kan bruge solen.')
assert status(uge=dage(7, 1, **{**SALG, 'salg': 13.0}), r=rows(3), st={**S_OFF['st'], 'number.wattlas_reserve': '40'}, attr=S_OFF['attr'])['Salg af sol'][0] == 'ok'
# et svar fra i går er ikke et tjek i dag (HA var slukket kl. 08.15, eller målingerne kunne ikke hentes)
assert status(st=S_OFF['st'], attr={I.SELVTJEK: {**S_OFF['attr'][I.SELVTJEK], 'dag': d(1)}})['Opladning'] == ('mangler', 'Ikke tjekket i dag. Det regnes hver morgen kl. 08.15.')
assert mangler() == ['Opladning'] and mangler(st={I.SELVTJEK: 'unavailable'}) == ['Opladning']
assert mangler(st={I.SELVTJEK: 'off'}, attr={I.SELVTJEK: {'forklaring': 'Ikke tjekket: ferie'}}) == ['Opladning']
assert status(st=S_OFF['st'], attr={I.SELVTJEK: {'forklaring': 'Ikke tjekket: ferie', 'dag': d(0)}})['Opladning'] == ('mangler', 'Ikke tjekket: ferie')  # (med selvtjekkets egen grund)
assert mangler(st={I.SELVTJEK: 'unknown'}, attr=S_OFF['attr']) == ['Opladning']
assert len(mangler(uge=dage(4, 1), **S_OFF)) == 5 and len(mangler(uge=dage(4, 1))) == 6
assert mangler(r={}, **S_OFF) == ['Målinger'] and mangler(uge=uden_afl, **S_OFF) == ['Målinger']
assert mangler(foer=dage(16, 8), **S_OFF) == ['Husets forbrug'] and mangler(uge=dage(7, 1, bat=2.0, afl=1.9, ind=15.0), foer=dage(35, 8, bat=2.0, afl=1.9), **S_OFF) == ['Tab i batteriet']
assert mangler(r={}, st={**S_OFF['st'], 'number.wattlas_reserve': '40'}, attr=S_OFF['attr']) == ['Batteriet i de dyre timer', 'Målinger']
uden_soc = {I.PRIS: rows(0)[I.PRIS]}
assert mangler(r=uden_soc, st={**S_OFF['st'], 'number.wattlas_reserve': '40'}, attr=S_OFF['attr']) == ['Batteriet i de dyre timer']
uden_salg = [{k: v for k, v in x.items() if k != 'salg'} for x in dage(7, 1, **SALG)]
assert mangler(uge=uden_salg, **S_OFF) == ['Salg af sol']
assert status(uge=ugen(HUL), **S_OFF)['Målinger'] == ('fund', '') and status(**S_ON)['Opladning'] == ('fund', '')

# elbil og fleksible forbrugere: kun når de er sat op, kWh = timernes gennemsnit, og en dag med huller er ikke målt (aldrig 0)
u = I.summer(dage(7, 1), laes())
assert I.sat_op(laes()) == [] and I.sat_op(laes({'text.wattlas_elbil_entitet': 'sensor.x'})) == [I.ELBIL] and I.sat_op(laes({'switch.wattlas_forbruger3_aktiv': 'on'})) == [I.FORBRUGERE]
del_ = dage(7, 1); tr = [{'start': MIDNAT - 3600 * n, 'mean': 500.0} for n in range(1, 7 * 24 + 1) if not 24 < n <= 29]  # (i forgårs mangler de 5 sidste timer)
I.dele(del_, {I.ELBIL: tr}, laes()); assert [x.get('bil') for x in del_] == [12.0] * 5 + [None, 12.0] and not any('andre' in x for x in del_), del_
ud_, hel = I.summer(del_, laes()), I.summer(del_[:5], laes()); assert ud_['bil'] is None and hel['bil'] == 60.0 and 'andre' not in hel and 'bil' not in u

# --- ingen styring læser Anlægstjek, og modulet kan intet gøre: ingen tjeneste, ingen besked, ingen AI ---
CC = REPO / 'custom_components' / 'wattlas'
for p in CC.glob('*.py'):
    t = p.read_text(encoding='utf8')
    if p.name not in ('anlaegstjek.py', 'hjaelpere.py', 'indstilling.py', 'selvtjek.py'):
        assert 'sensor.wattlas_anlaegstjek' not in t, p.name  # (selvtjekket, en besked, læser hændelserne)
    if p.name not in ('anlaegstjek.py', 'config_flow.py', 'kerne.py', 'okonomi.py', 'sensor.py', 'tjenester.py'):
        assert not re.search(r'import .*anlaegstjek|anlaegstjek\.(?!py)', t), p.name
kode = (CC / 'anlaegstjek.py').read_text(encoding='utf8')
assert not re.search(r'async_call\(|async_set\(|send_besked|ai_task|wattlas_ai|import .*\bai_', kode)
assert sensor.SENSORER and I.SENSOR in indstilling.SENSORER_GEMT


async def main():
    hass = await ny_hass()
    S, nu = hass.states.async_set, [NU]
    dt_util.now = lambda tz=None: nu[0]
    I.hent = lambda h, *_: asyncio.sleep(0, {})  # (ingen recorder)
    kald, gemt = [], []
    hass.services.async_register('wattlas', 'besked', lambda c: kald.append(dict(c.data)))
    hass.services.async_register('persistent_notification', 'create', lambda c: kald.append(dict(c.data)))
    for dom, tj in (('text', 'set_value'), ('logbook', 'log')):
        hass.services.async_register(dom, tj, lambda c: None)
    b = I.SENSORER[0]

    @callback
    def modtag(ev):
        gemt.append(dict(ev.data))
        v, a, _ = b.beregn(ev.data, types.SimpleNamespace(forrige=dict(hass.states.get(I.SENSOR).attributes) if hass.states.get(I.SENSOR) else None))
        S(I.SENSOR, v, a)
    hass.bus.async_listen(I.HAENDELSE, modtag)
    S('number.wattlas_batteri_kwh', '10'); S('number.wattlas_reserve', '15'); S(I.DAGSLOG, '1', {'dage': dage(35, 1)})

    async def koer(**k):
        kald.clear(); gemt.clear()
        await I.koer(hass, **k); await hass.async_block_till_done()
    attr = lambda: hass.states.get(I.SENSOR).attributes  # noqa: E731

    # tjekket står der, sender intet, og egenskaberne kan gemmes af recorderen (højst 16 kB)
    await koer(); a = attr()
    assert not kald and len(gemt) == 1 and len(a['tjek']) == 6 and a['u']['dage'] == 7 and (a['fra'], a['til']) == (d(7), d(1)) and len(str(dict(a))) < 12000, len(str(dict(a)))
    assert not {'svar', 'spoerg'} & set(a) and await I.ugens_forslag(hass) == ''
    # et fund står på siden. Siden sender aldrig en besked, og en måling, der ikke passer, er ikke et forslag
    S(I.FORSLAG_TIL, 'on')
    S(I.DAGSLOG, '1', {'dage': dage(35, 8) + dage(7, 1, pv=30.0)})
    await koer()
    assert not kald and [x['id'] for x in gemt[0]['fund']] == ['maaling'] and attr()['naevnt'] == {} and await I.ugens_forslag(hass) == '', kald
    S(I.DAGSLOG, '1', {'dage': []}); await koer(); assert attr()['u']['dage'] == 0 and not attr()['fund']  # (ingen dage)
    # søndag aften: med dagen i dag (fra tællerne)
    nu[0] = NU
    S(I.DAGSLOG, '1', {'dage': dage(35, 1)})
    for k, e in I._I_DAG.items():
        S(e, str(DAG[k]))
    await koer(uge=True)
    assert gemt[0]['uge'] and gemt[0]['til'] == d(0) and gemt[0]['u']['dage'] == 7, gemt
    # forslaget huskes. Slået fra (eller kontakten mangler): intet forslag, og intet huskes
    S(I.DAGSLOG, '1', {'dage': dage(70, 1, **SALG)}); S('sensor.wattlas_i_dag_solgt', '8'); S('sensor.wattlas_i_dag_produktion', '17')
    for v in ('off', 'unavailable', None):
        S(I.FORSLAG_TIL, v) if v else hass.states.async_remove(I.FORSLAG_TIL)
        assert await I.ugens_forslag(hass) == ''
        await koer(uge=True); assert [x['id'] for x in gemt[0]['fund']] == ['solsalg'] and attr()['naevnt'] == {}, v
    S(I.FORSLAG_TIL, 'on')
    # forslaget i ugerapporten: det samme højst hver 28. dag – husket af kørslen lige efter rapporten, ikke af den daglige
    S(I.DAGSLOG, '1', {'dage': dage(70, 1, **SALG)}); S('sensor.wattlas_i_dag_solgt', '8'); S('sensor.wattlas_i_dag_produktion', '17')
    F = ' Forslag: Du sælger sol billigere, end du køber strøm. Har du'
    await koer(); assert (await I.ugens_forslag(hass)).startswith(F)
    for n, med in ((0, True), (7, False), (21, False), (28, True)):
        nu[0] = NU + timedelta(days=n)
        S(I.DAGSLOG, '1', {'dage': [{'d': (nu[0].date() - timedelta(days=k)).isoformat(), **DAG, **SALG} for k in range(70, 0, -1)]})
        assert (await I.ugens_forslag(hass)).startswith(F) == med, n
        await koer(uge=True); assert not kald
    nu[0] = NU
    org_h = I.hent
    # hele vejen: en fejl, der varer i 60 dage, står der stadig, med tal i sensoren – og "Det er mit eget valg" afslutter den
    def timetal(h, ekstra=(), dage=45):
        r = {I.SOC: [], I.PRIS: []}
        for n in range(dage, 0, -1):
            t0 = datetime.combine(nu[0].date() - timedelta(days=n), datetime.min.time(), TZ); lavt = t0.date() >= NU.date()
            for t in range(24):
                s = (t0 + timedelta(hours=t)).timestamp(); pr = 1.7 if 2 <= t < 6 else 3.4
                r[I.SOC].append({'start': s, 'max': (39.0 if lavt else 92.0) if t == 6 else 15.0, 'min': 15.0, 'mean': 20.0}); r[I.PRIS].append({'start': s, 'mean': pr, 'min': pr, 'max': pr})
        return asyncio.sleep(0, r)
    I.hent = timetal; hass.states.async_remove(I.SENSOR); S(I.SELVTJEK, 'on', {'forklaring': 'F.'}); S(I.DAGSLOG, '1', {'dage': []})
    for n in range(0, 61):
        nu[0] = NU + timedelta(days=n); await koer()
    x = attr()['tidligere']; assert [(y['fra'], y['dage'], y['normalt'], y['normale'], y['bagud']) for y in x] == [(d(0), 60, 92.0, 0, False)], x
    assert attr()['set'] == (nu[0].date() - timedelta(days=1)).isoformat() and attr()['kwh'] == 10 and attr()['siden'] == ''
    await koer(); assert attr()['tidligere'] == x
    # "Det er mit eget valg", også når sammenligningen allerede er flyttet i dag, fx af et nyt batteri
    S(I.DAGSLOG, '1', {'dage': [{'d': (nu[0].date() - timedelta(days=k)).isoformat(), **DAG} for k in range(35, 0, -1)]}); foer = dict(attr())
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    slukket = []; async_dispatcher_connect(hass, S_.SIGNAL, callback(lambda: slukket.append(1)))
    for siden in ('', nu[0].date().isoformat()):
        S(I.SENSOR, 'x', {**foer, 'siden': siden}); await koer(nyt=True); await koer()
        assert attr()['tidligere'] == [{**x[0], 'normale': 2, 'valgt': True}] and attr()['siden'] == nu[0].date().isoformat(), (siden, attr())
    assert len(slukket) == 2, 'advarslen slukkes med det samme'
    # uden en hændelse i gang: sammenligningen begynder ikke forfra, og er advarslen ikke tændt, slukkes intet
    S(I.SENSOR, 'x', {**attr(), 'siden': '2030-01-01'}); S(I.SELVTJEK, 'off', {'forklaring': 'ok'}); await koer(nyt=True); assert attr()['siden'] == '2030-01-01' and len(slukket) == 2, attr()['siden']
    S('number.wattlas_batteri_kwh', 'unavailable'); await koer(); assert attr()['kwh'] == 10; S('number.wattlas_batteri_kwh', '10')  # (ukendt et øjeblik: ikke et nyt batteri)
    nu[0] = NU; I.hent = org_h; hass.states.async_remove(I.SENSOR); S(I.SELVTJEK, 'off', {'forklaring': 'ok'}); S(I.DAGSLOG, '1', {'dage': dage(70, 1, **SALG)})
    # kl. 08.20 hver dag og kl. 19.31 kun om søndagen (NU), den sidste med dagen i dag
    from homeassistant.helpers import event
    tider, kaldt, org, org_koer = [], [], event.async_track_time_change, I.koer

    async def husk(h, uge=False):
        kaldt.append(uge)
    event.async_track_time_change, I.koer = lambda h, f, **t: tider.append((t, f)) or (lambda: None), husk
    I.opret(hass); await hass.async_block_till_done()
    assert [t for t, _ in tider] == [{'hour': 8, 'minute': 20, 'second': 0}, {'hour': 19, 'minute': 31, 'second': 0}], tider
    for (_, f), nu_ in ((tider[0], NU), (tider[1], NU), (tider[1], NU + timedelta(days=1))):
        f(nu_)
    await hass.async_block_till_done()
    assert kaldt == [False, True], kaldt
    event.async_track_time_change, I.koer = org, org_koer
    # ugerapporten: kan forslaget ikke regnes, kommer rapporten stadig
    I.regn = None; assert await I.ugens_forslag(hass) == ''
    await hass.async_stop(force=True)
asyncio.run(main())
print('OK')
