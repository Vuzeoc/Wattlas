"""1.1.11: overvågningens regler på fem slags anlæg med opdigtede målinger, dag for dag og time for time gennem den samme kode som i drift:
normale uger må ikke give en eneste advarsel, og indlagte fejl skal findes – også dem, der kommer i ugen efter installationen."""
import math
import os
import random
import sys
from datetime import date, datetime, timedelta
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
import tvillingtest  # noqa: E402,F401
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import afvigelser as A, haendelser as H, overvaagning as O  # noqa: E402

TZ = dt_util.get_time_zone('Europe/Copenhagen')
FRA = date(2030, 9, 1)
DAGE = 50


def anlaeg(slags, frost=0, fejl=None, sidste=DAGE):
    """Timetal: rolle → {time: (gennemsnit, laveste, højeste)}. `fejl(dag nr., time, værdier)` ændrer dem."""
    R = random.Random(f'{slags}{frost}')
    X, ladn = {}, []
    soc, kap = 50.0, {'to_batterier': 20.0, 'uden_sol': 15.0}.get(slags, 30.0)

    def saet(rolle, t, v, bredde=0.0):
        X.setdefault(rolle, {})[t] = (v, v - bredde, v + bredde)
    tid = dt_util.start_of_local_day(FRA)
    for dag in range(sidste):
        start = dt_util.start_of_local_day(FRA + timedelta(days=dag))
        timer = int((dt_util.start_of_local_day(FRA + timedelta(days=dag + 1)) - start).total_seconds() // 3600)
        sky, kold = R.choice([1, .9, .8, .5, .3, .12]), 12 - dag * .16 - frost + R.gauss(0, 2)
        lader_bil = R.random() < .6
        for n in range(timer):
            t = int(start.timestamp()) + 3600 * n
            kl = datetime.fromtimestamp(t, TZ).hour
            v = {'kl': kl, 'kap': kap}
            s_kl = (t // 3600 + 2) % 24  # (solen kender ikke vintertid)
            hoejde = max(0.0, math.sin(math.pi * (s_kl - 5.5) / 14)) if 6 <= s_kl <= 19 else 0.0
            lys = sky * hoejde * R.uniform(.9, 1.05)
            v['s1_w'] = 5000 * lys
            v['s2_w'] = 4000 * sky * max(0.0, math.sin(math.pi * (s_kl - 7.5) / 13)) * R.uniform(.9, 1.05) if 8 <= s_kl <= 20 else 0.0
            v['s1_v'], v['s2_v'] = [(u * (1 + .02 * R.gauss(0, 1)) if lys > .01 else 8.0) for u in (580, 410)]
            v['ude'] = kold + 4 * hoejde
            v['vp'] = max(150, 1500 - 70 * v['ude'] + R.gauss(0, 120))
            grund = 320 + R.uniform(0, 60) + (700 * R.random() if kl in (7, 8, 17, 18, 19, 20) else 0)
            v['bil'] = 7300 * R.uniform(.98, 1.01) if lader_bil and kl in (1, 2, 3) else 0.0
            # batteriet: lader om natten (uden sol) eller af solen, aflader om aftenen
            v['bat'] = -4200.0 if (slags == 'uden_sol' or sky < .5) and 2 <= kl <= 5 and soc < 88 else -min(5000, .7 * (v['s1_w'] + v['s2_w'])) if hoejde > .25 and soc < 95 else (3200.0 if kl < 20 else 1200.0) if kl >= 17 and soc > 18 else 0.0
            v['l'] = [230 + R.gauss(0, 1.5) + x for x in (0, 1, -1)]
            v['inv_t'], v['andel'], v['gain'] = None, .5, 1.0
            if fejl:
                fejl(dag, kl, v)
            foer = soc
            soc = min(100.0, max(5.0, soc - v['bat'] / 10 / v['kap'] * (.96 if v['bat'] < 0 else 1.04)))
            if abs(v['bat']) > 300 and abs(soc - foer) < .01:
                v['bat'] = 0.0
            last = grund + v.get('ekstra', 0) + v['vp'] + v['bil']
            sol = 0 if slags == 'uden_sol' else v['s1_w'] + (v['s2_w'] if slags != 'en_streng' else 0)
            saet('last', t, last, 80)
            saet('net', t, last - sol - v['bat'], 80)
            saet('bat', t, v['bat'], 30)
            X.setdefault('soc', {})[t] = (soc if 'fast_soc' not in v else 50.0, min(foer, soc) if 'fast_soc' not in v else 50.0, max(foer, soc) if 'fast_soc' not in v else 50.0)
            saet('ude', t, v['ude'])
            if slags != 'uden_sol':
                saet('sol', t, sol, 50 if sol else 0)
                for s in ('s1', 's2')[:1 if slags == 'en_streng' else 2]:
                    saet(s + '_w', t, v[s + '_w'])
                    if slags != 'kun_effekt':
                        saet(s + '_v', t, v[s + '_v'])
            if slags in ('fuldt', 'kun_effekt'):
                saet('vp', t, v['vp'])
                saet('bil', t, v['bil'])
            if slags == 'to_batterier':
                saet('b1_w', t, v['bat'] * v['andel'])
                saet('b2_w', t, v['bat'] * (1 - v['andel']))
            for i, u in enumerate(v['l']):
                saet(f'l{i + 1}_v', t, u, 1)
        if lader_bil:
            w = 7300.0
            x = {'fra': (start + timedelta(hours=1)).isoformat(), 'til': (start + timedelta(hours=4)).isoformat(), 'w': {'11': w * R.uniform(.98, 1.01)}, 'fald': None, 'afbrud': 0, 'soc': False}
            if fejl:
                fejl(dag, 'bil', x)
            ladn.append(x)
    return X, ladn, kap


def koer(X, ladn, kap, sidste=DAGE, data=None, hist=None, roller=None, fra=0, vis=None):
    """Motoren som i drift: kl. 8 hele dagen i går, og det direkte hver time (her kl. 8, 11, 14, 17, 22)."""
    data, hist, beskeder = data or {'dage': {}}, hist or H.Historik(), []
    roller = (roller or set(X)) | ({'lader'} if ladn else set())
    navne = {r.rsplit('_', 1)[0]: {'s': 'Streng', 'b': 'Batteri'}[r[0]] + ' ' + r[1] for r in roller if r[0] in 'sb' and r[1].isdigit()}
    for n in range(fra, sidste):
        i_dag = FRA + timedelta(days=n)
        start = dt_util.start_of_local_day(i_dag)
        if n:
            i_gaar = i_dag - timedelta(days=1)
            if r := A.doegn(X, dt_util.start_of_local_day(i_gaar), start):
                data['dage'][i_gaar.isoformat()] = r
        for kl in (8, 11, 14, 17, 22):
            nu = start.replace(hour=kl, minute=7)
            kendt = [x for x in ladn if x['til'] < nu.isoformat()]
            svar = O.regn(data, hist, A.doegn(X, start, nu), i_dag, roller, kl == 8, navne=navne, ladninger=kendt, kap_kwh=kap)
            for h, slut in O.doem(data, hist, svar, nu, kl == 8):
                titel, tekst = O.besked(h, slut)
                hist.besked(h, nu, titel, tekst)
                if not slut:
                    h['beskeder'][-1]['alvor'] = h['alvor']
                beskeder.append((n, titel, tekst, h['noegle']))
            if vis:
                vis(n, kl, svar, hist)
        data['dage'] = A.beskaer(data['dage'], i_dag)
    return beskeder, hist, data


def fundet(slags, fejl, noegle, dag, inden, navn, alvor=None, **k):
    X, L, kap = anlaeg(slags, fejl=fejl)
    b, hist, data = koer(X, L, kap, **k)
    h = hist.nyeste('ov_' + noegle)
    assert h, (navn, 'ikke fundet', [x['noegle'] for x in hist.liste], b)
    foerst = date.fromisoformat(h['perioder'][0][0][:10])
    set_ = next((n for n, *_ in b), None)
    if alvor is None or alvor in ('advarsel', 'fejl'):
        assert set_ is not None and dag <= set_ <= dag + inden, (navn, 'besked på dag', set_, b)
    assert alvor is None or h['alvor'] == alvor, (navn, h['alvor'])
    assert abs((foerst - FRA).days - dag) <= inden, (navn, foerst)
    andre = [x[1] for x in b if x[3] != h['noegle']]
    assert not andre, (navn, 'også andre beskeder', andre)
    assert h['niveau'] == 'B' and h['grundlag'] and h['goer'] and h['aarsager'], navn
    return b, hist, data, h


def normale():
    for slags in ('fuldt', 'en_streng', 'uden_sol', 'to_batterier', 'kun_effekt'):
        for frost in (0, 12):
            set_ = {}

            def vis(n, kl, svar, _h):
                for k, v in svar.items():
                    set_.setdefault(k, set()).add('fund' if isinstance(v, A.Fund) else 'ok' if v is None else 'kan ikke')
            b, hist, data = koer(*anlaeg(slags, frost), vis=vis)
            assert not b and not hist.liste, (slags, frost, b, [(h['titel'], h['perioder'], h['grundlag']) for h in hist.liste])
            virker = {k for k, v in set_.items() if 'ok' in v}
            skal = {'fuldt': {'s1_vaek', 's2_vaek', 's1_spaending', 'varmepumpe', 'batteri_kapacitet', 'batteri_slid', 'grundforbrug', 'faser', 'fase1_skaev', 'bil_effekt', 'last_frosset'},
                    'uden_sol': {'batteri_kapacitet', 'faser', 'grundforbrug'}, 'to_batterier': {'b1_andel', 'b2_andel', 's1_vaek'}, 'kun_effekt': {'s1_vaek', 's2_vaek', 'varmepumpe'},
                    'en_streng': {'batteri_kapacitet'}}[slags]
            assert skal <= virker, (slags, 'regler, der aldrig kunne regne', skal - virker, {k: set_.get(k) for k in skal - virker})
            assert all(isinstance(x, str) and x.endswith('.') for x in O.regn(data, hist, {}, FRA + timedelta(days=DAGE), {'soc'}, True).values() if x is not None and not isinstance(x, A.Fund))


def fra(dag, **ret):
    """Fejlen begynder den dag (kl. 0)."""
    def f(n, kl, v):
        if n >= dag and kl != 'bil':
            for k, g in ret.items():
                v[k] = g(v[k]) if callable(g) else g
    return f


def fejl():
    nul = {'s2_w': 0.0, 's2_v': 1.0}
    b, hist, *_ , h = fundet('fuldt', fra(30, **nul), 's2_vaek', 30, 1, 'streng 2 væk', 'fejl')
    assert hist.nyeste('ov_s2_vaek')['perioder'][-1][1] is None and len(b) == 1, ('én besked, og den står til den er løst', b)
    assert 'Streng 2' in b[0][1] and 'Wattlas har kun målt det og har ikke ændret noget' in b[0][2], b
    # i den første uge – de 14 dages læring må ikke spærre for en tydelig fejl
    fundet('fuldt', fra(5, **nul), 's2_vaek', 5, 2, 'streng 2 væk efter 5 dage', 'fejl')
    fundet('kun_effekt', fra(30, s1_w=0.0), 's1_vaek', 30, 3, 'streng 1 væk, kun effekt', 'fejl')
    fundet('fuldt', fra(30, s1_v=lambda x: x * .8), 's1_spaending', 30, 7, 'spændingen 20 % lavere', 'advarsel')
    # halvdelen af batteriet
    b, *_ = fundet('fuldt', fra(30, kap=15.0), 'batteri_kapacitet', 30, 3, 'halvt batteri')
    assert b[0][1] == 'Kontrollér: Batteriets kapacitet skal undersøges' and 'kun set én gang' in b[0][2], ('allerede ved den første tur', b)
    fundet('uden_sol', fra(8, kap=7.5), 'batteri_kapacitet', 8, 3, 'halvt batteri efter 8 dage, uden sol')
    fundet('to_batterier', fra(30, andel=1.0), 'b2_andel', 30, 2, 'batteri 2 arbejder ikke', 'advarsel')
    fundet('fuldt', fra(30, vp=lambda x: x * 1.5), 'varmepumpe', 30, 6, 'varmepumpen +50 %', 'advarsel')
    fundet('fuldt', fra(30, ekstra=500), 'grundforbrug', 30, 10, 'grundforbrug +500 W', 'advarsel')
    fundet('uden_sol', lambda n, kl, v: v.update(l=[v['l'][0], 258.0, v['l'][2]]) if n == 30 and kl in (10, 11, 12) else None, 'faser', 30, 1, 'fase 2 over 253 V', 'advarsel')
    # én fase flytter sig: én hændelse, ikke tre – heller ikke, når den kommer tilbage efter 15 dage
    for x, i in ((14, 1), (-14, 0)):
        _, hist, _ = koer(*anlaeg('uden_sol', fejl=lambda n, kl, v: v['l'].__setitem__(i, v['l'][i] + x) if 25 <= n < 40 and kl != 'bil' else None))
        skaev = [h for h in hist.liste if h['noegle'].endswith('_skaev')]
        assert [h['noegle'] for h in skaev] == [f'ov_fase{i + 1}_skaev'] and len(skaev[0]['perioder']) == 1 and skaev[0]['perioder'][0][1], (x, [(h['noegle'], h['perioder']) for h in hist.liste])


def bil():
    def lad(dag, **ret):
        return lambda n, kl, v: v.update(ret) if n >= dag and kl == 'bil' else None
    fundet('fuldt', lad(30, w={'11': 2400.0}), 'bil_effekt', 30, 6, 'bilen lader på én fase', 'advarsel')
    X, L, kap = anlaeg('fuldt')
    for n_, alvor in (([0, 3], 'advarsel'), ([2, 2], 'observation'), ([1, 1], None), ([0, 2], None)):  # (én pause i hver ladning er bilen selv)
        b, hist, _ = koer(X, [*L[:-2], *({**x, 'afbrud': n} for x, n in zip(L[-2:], n_))], kap)
        h = hist.nyeste('ov_bil_afbrudt')
        assert (h and h['alvor']) == alvor and len(b) == (alvor == 'advarsel'), (n_, h, b)
    ny = [{**x, 'w': {'6': 4000.0}} if x['fra'] >= (FRA + timedelta(days=30)).isoformat() else x for x in L]
    assert not koer(X, ny, kap)[0], 'en anden strøm er ikke langsommere'
    f = [*L[:-1], {**L[-1], 'fald': [7300.0, 2400.0]}]
    b, hist, _ = koer(X, f, kap)
    assert not b and hist.nyeste('ov_bil_effekt')['alvor'] == 'observation', 'uden bilens niveau kan den have været fuld: kun en observation'
    f = [*L[:-1], {**L[-1], 'fald': [7300.0, 2400.0], 'soc': True}]
    assert len(koer(X, f, kap)[0]) == 1


def ladning():
    t0 = datetime(2030, 5, 1, 22, 0, tzinfo=TZ)

    def en(stykker, soc=None):
        L, ud, n = A.Ladning(), [], 0
        for minutter, ordre, w in stykker:
            for _ in range(minutter):
                ud.append(L.tag({'ordre_a': ordre, 'effekt_w': w, 'tilsluttet': True, 'bil_soc': soc}, t0 + timedelta(minutes=n)))
                n += 1
        assert not any(ud)
        return L.tag({'ordre_a': 0, 'effekt_w': 0, 'tilsluttet': False}, t0 + timedelta(minutes=n)), L
    x, L = en([(60, 16, 11000.0)])
    assert x['w'] == {'16': 11000} and x['fald'] is None and x['afbrud'] == 0 and not x['soc'] and not L.r, x
    assert en([(60, 16, 11000.0), (40, 8, 5500.0)])[0]['w'] == {'16': 11000, '8': 5500}, 'Wattlas skruede selv ned: ikke et fald'
    assert en([(60, 16, 11000.0), (40, 8, 5500.0)])[0]['fald'] is None
    assert en([(60, 16, 11000.0), (40, 16, 3700.0)])[0]['fald'] == [11000.0, 3700.0]
    assert en([(60, 16, 11000.0), (40, 16, 3700.0)], soc=90)[0]['fald'] is None, 'over 80 % skruer bilen selv ned'
    assert en([(20, 16, 11000.0), (5, 16, 0.0), (20, 16, 11000.0)])[0]['afbrud'] == 1
    assert en([(20, 16, 11000.0), (5, 0, 0.0), (20, 16, 11000.0)])[0]['afbrud'] == 0, 'stoppet af Wattlas'
    assert en([(20, 16, 11000.0), (60, 0, 0.0), (20, 16, 11000.0)], soc=60)[0]['afbrud'] == 0, 'venter på prisen (plug-in-hybrid): ikke et udfald'
    assert en([(5, 16, 11000.0)])[0] is None, 'for kort'
    # 1.1.12: laderens egne fejl midt i ladningen tælles, selv om Wattlas selv beder om 0 A imens. Uden for ladningen tælles de ikke
    L, n = A.Ladning(), 0
    for grund, minutter, w in (('lader', 20, 11000.0), (A.FEJL_GRUND, 2, 11000.0), ('lader', 10, 11000.0), (A.FEJL_GRUND, 3, 0.0), ('hviler', 5, 0.0), (A.FEJL_GRUND, 1, 0.0), ('lader', 20, 11000.0)):
        for _ in range(minutter):
            L.tag({'grund': grund, 'ordre_a': 16 if w else 0, 'effekt_w': w, 'tilsluttet': True}, t0 + timedelta(minutes=n)); n += 1
    assert L.nu()['afbrud'] == 2 and L.tag({'ordre_a': 0, 'effekt_w': 0, 'tilsluttet': False}, t0 + timedelta(minutes=n))['afbrud'] == 2 and L.fejl == 0, L.fejl
    L = A.Ladning()
    assert L.tag({'effekt_w': None}, t0) is None and L.tag({'effekt_w': 0, 'tilsluttet': True}, t0) is None and not L.r
    for n in range(30):
        L.tag({'ordre_a': 16, 'effekt_w': 11000, 'tilsluttet': True}, t0 + timedelta(minutes=n))
        L.tag({'ordre_a': 16, 'effekt_w': 11000, 'tilsluttet': True}, t0 + timedelta(minutes=n, seconds=20))  # (laderen melder også ved ændring)
    assert len(L.r) == 30
    assert L.tag({'ordre_a': 16, 'effekt_w': 0, 'tilsluttet': True}, t0 + timedelta(hours=4)), 'færdig, men stikket sidder i'


def gradvist_bliver_ikke_normalt():
    """En fejl, der står i ugevis, bliver aldrig det normale, og den lukkes, når den er væk."""
    X, L, kap = anlaeg('fuldt', fejl=lambda n, kl, v: kl != 'bil' and 20 <= n < 45 and v.update(vp=v['vp'] * 1.5))
    b, hist, data = koer(X, L, kap)
    h = hist.nyeste('ov_varmepumpe')
    assert [x[1].split(':')[0] for x in b] == ['Kontrollér', 'Normal igen'], b
    assert len(h['perioder']) == 1 and h['perioder'][0][1] and b[1][0] >= 45, (h['perioder'], b)
    # batteriet taber langsomt: −1 procentpoint hver anden dag
    X, L, kap = anlaeg('fuldt', fejl=lambda n, kl, v: kl != 'bil' and n > 20 and v.update(kap=30 * (1 - .01 * (n - 20))), sidste=DAGE)
    b, hist, _ = koer(X, L, kap)
    assert hist.nyeste('ov_batteri_slid') or hist.nyeste('ov_batteri_kapacitet'), 'langsomt fald i kapaciteten'
    # et større batteri er ikke en fejl – men falder det bagefter, ses det mod det nye
    for stort, faldet, dag in ((30.0, 24.0, 38), (20.0, 15.5, 34)):  # (30 kWh: kun få store ture, og aldrig en afladning på 30 procentpoint før faldet)
        X, L, kap = anlaeg('uden_sol', fejl=lambda n, kl, v: kl != 'bil' and n >= 18 and v.update(kap=stort if n < dag else faldet))
        b, hist, data = koer(X, L, kap)
        ref = data['ref']['batteri_slid'][0]
        assert ref['fra'] < (FRA + timedelta(days=dag)).isoformat() and ref['1'] > 1.1 * faldet / .95 and ref['-1'] > 1.1 * faldet * .95, ('referencen er fra før faldet', stort, data['ref'])
        assert [x['noegle'] for x in hist.liste] == ['ov_batteri_slid'] and hist.liste[0]['perioder'][0][0][:10] >= (FRA + timedelta(days=dag)).isoformat(), (stort, [(x['noegle'], x['perioder']) for x in hist.liste])
    # åben hændelse: reglen kan ikke regne (ingen sol) → den bliver stående
    X, L, kap = anlaeg('fuldt', fejl=fra(30, s2_w=0.0, s2_v=1.0))
    for r in ('s1_w', 's2_w', 's1_v', 's2_v', 'sol'):
        X[r] = {t: v for t, v in X[r].items() if t < dt_util.start_of_local_day(FRA + timedelta(days=35)).timestamp()}
    _, hist, _ = koer(X, L, kap)
    assert H.aktiv(hist.nyeste('ov_s2_vaek')), 'uden målinger er den ikke overstået'
    # målingen er fravalgt: den lukkes, og der står hvorfor
    _, hist, _ = koer(X, L, kap, hist=hist, data=None, roller={r for r in X if r[:2] != 's2'}, fra=35)
    assert hist.nyeste('ov_s2_vaek')['afsluttet_af'] == 'maales_ikke'


def aabne_lukker_kun_paa_en_maaling():
    """Reviewet 17/12: en åben hændelse må kun lukke på en ny måling, en observation bliver ikke en advarsel dagen efter, og én skæv måling må ikke standse de andre regler."""
    def lav(n, kl, v):  # spændingen er 20 % lav fra dag 30. Dag 37 er god, dag 38 er helt mørk
        if kl != 'bil' and n >= 30 and n != 37:
            v['s1_v'] *= .8
        if kl != 'bil' and n == 38:
            v.update(s1_w=0.0, s2_w=0.0, s1_v=8.0, s2_v=8.0)
    svar = {}
    b, hist, _ = koer(*anlaeg('fuldt', fejl=lav), vis=lambda n, kl, s, _h: kl == 8 and svar.update({n: s.get('s1_spaending')}))
    assert svar[38] is None and svar[39] == A.INTET_NYT and H.aktiv(hist.nyeste('ov_s1_spaending')) and len(b) == 1, (svar[38], svar[39], b)
    # nyt anlæg: færre end 14 dage er en observation – også dagen efter, hvor hændelsen står åben
    alvor = {}
    koer(*anlaeg('fuldt', fejl=fra(8, s1_v=lambda x: x * .8), sidste=20), sidste=20, vis=lambda n, kl, _s, h: kl == 8 and (x := h.nyeste('ov_s1_spaending')) and alvor.update({n: x['alvor']}))
    assert len(alvor) > 5 and all((a == 'advarsel') == (n >= A.SMAA_DAGE) for n, a in alvor.items()), alvor
    # 0 V, mens strengen giver effekt (dag 20): ingen regel må fejle af det
    X, L, kap = anlaeg('fuldt')
    a, b_ = (dt_util.start_of_local_day(FRA + timedelta(days=n)).timestamp() for n in (20, 21))
    X['s2_v'] = {t: ((0.0, 0.0, 0.0) if a <= t < b_ else v) for t, v in X['s2_v'].items()}
    gl, fejlet = A._LOGGER.warning, []
    A._LOGGER.warning = lambda *x, **_k: fejlet.append(x)
    try:
        svar = {}
        koer(X, L, kap, vis=lambda n, kl, s, _h: svar.update(s))
        assert not fejlet and isinstance(svar['s1_spaending'], (A.Fund, type(None))), (fejlet, svar['s1_spaending'])
        # … og fejler en alligevel, bliver de andre regnet, og den svarer med en tekst (None ville lukke en åben hændelse)
        gl_ = A.varmepumpe
        A.varmepumpe = lambda R: 1 / 0
        try:
            _, _, d = koer(X, L, kap, sidste=20)
            s = O.regn(d, H.Historik(), {}, FRA + timedelta(days=20), set(X), True)
        finally:
            A.varmepumpe = gl_
        assert s['varmepumpe'].startswith('Reglen kunne ikke regnes') and s['fase1_skaev'] is None and fejlet, s
    finally:
        A._LOGGER.warning = gl
    R = lambda r, **k: A.Ramme([('2030-01-01', r)], kap_kwh=30.0, **k)  # noqa: E731
    assert isinstance(A.niveau_stille(R({'soc': [50, 50], 'ind': .5, 'ud': .1})), str) and A.niveau_stille(R({'soc': [40, 50], 'ind': .5, 'ud': .1})) is None
    assert isinstance(A.niveau_stille(R({'soc': [50, 50], 'ind': 12.0, 'ud': .1})), A.Fund)
    f = lambda **r: A.frosset(R(r), 'net', 'Elnettet')  # noqa: E731
    assert isinstance(f(), str) and isinstance(f(levende=['last']), str) and f(levende=['net']) is None and isinstance(f(stille={'net': 13}), A.Fund)
    # ferie, ingen sol, en måling uden nye dage: står hændelsen åben, er det ikke overstået
    dage, aaben = [(f'2030-01-{n:02}', {}) for n in range(1, 31)], lambda norm: {'aaben': lambda k: norm}  # noqa: E731
    gl_dage = [(d, (10.0, 5.0)) for d, _ in dage[:-1]]
    assert A.over_linje(A.Ramme(dage, **aaben([10.0, 0.0, 0.0, 9.0, .1])), 'x', gl_dage, 1.15, 2, 3, 1) == A.INTET_NYT
    assert A.over_linje(A.Ramme(dage, **aaben([10.0, 0.0, 0.0, 9.0, .1])), 'x', [*gl_dage, (dage[-1][0], (10.0, 5.0))], 1.15, 2, 3, 1) is None
    # rettet i koldere vejr, end anlægget havde været ude for før fejlen (9 + margenen 1): hændelsen kan lukkes – men ikke hvor langt ude som helst
    for x, ventet in ((13.0, None), (15.0, str)):
        s = A.over_linje(A.Ramme(dage, **aaben([10.0, 0.0, 0.0, 9.0, .1])), 'x', [(d, (10.0, x)) for d, _ in dage], 1.15, 2, 3, 1)
        assert s is None if ventet is None else isinstance(s, ventet), (x, s)
    volt = {'l1_v': [230.0, 229, 231, 0], 'l2_v': [230.0, 229, 231, 0], 'l3_v': [230.0, 229, 231, 0]}
    assert A.fase_skaev(A.Ramme([*[(d, volt) for d, _ in dage[:-1]], dage[-1]], **aaben(0.0)), 'l1_v') == A.INTET_NYT
    assert A.fase_skaev(A.Ramme([(d, volt) for d, _ in dage], **aaben(0.0)), 'l1_v') is None
    sol = {'sol': 10.0, 'prog_sol': 10.0}
    assert A.sol_samlet(A.Ramme([*[(d, sol) for d, _ in dage[:-1]], dage[-1]], **aaben(1.0))) == A.INTET_NYT and A.sol_samlet(A.Ramme([(d, sol) for d, _ in dage], **aaben(1.0))) is None
    for regel in (A.streng_ydelse, A.streng_slid):
        _, _, d = koer(*anlaeg('fuldt', sidste=45), sidste=45)
        x = sorted(d['dage'].items())
        t = lambda x: regel(A.Ramme(x, aaben=lambda k: 1.0, ref={'s1_slid': 1.0}), 's1', ['s2'], 'Streng 1')  # noqa: E731
        assert t([*x, ('2031-01-01', {})]) == A.INTET_NYT and t(x) != A.INTET_NYT, (regel, t(x))
    # varmepumpens hændelse må ikke lukke, når de gode dage før den er blevet ældre end 400 dage og er slettet
    vp = [(f'2030-01-{n:02}', {'vp': 20.0, 'ude': 5.0}) for n in range(1, 31)]
    assert isinstance(A.varmepumpe(A.Ramme(vp, aaben=lambda k: 10.0, fejl=lambda k: {d for d, _ in vp})), str)
    # laderen er fjernet: dens hændelser lukkes som enhver anden måling, der er væk
    X, L, kap = anlaeg('fuldt', sidste=30)
    _, hist, d = koer(X, [{**x, 'afbrud': 3} for x in L], kap, sidste=30)
    assert H.aktiv(hist.nyeste('ov_bil_afbrudt'))
    _, hist, d = koer(X, [], kap, sidste=32, hist=hist, data=d, fra=30)
    assert hist.nyeste('ov_bil_afbrudt')['afsluttet_af'] == 'maales_ikke'


def batteriet_med_vilje():
    """Et modul taget ud af batteriet, og brugeren siger "det er med vilje": der kommer ikke en ny advarsel – heller ikke, når overvågningen først blev installeret bagefter."""
    for foerste in (0, 60):
        X, L, kap = anlaeg('uden_sol', fejl=lambda n, kl, v: kl != 'bil' and v.update(kap=20.0 if n < 34 else 15.5), sidste=90)
        data = {'dage': {}}
        for n in range(foerste - 1):
            d = FRA + timedelta(days=n)
            data['dage'][d.isoformat()] = A.doegn(X, dt_util.start_of_local_day(d), dt_util.start_of_local_day(d + timedelta(days=1)))
        _, hist, data = koer(X, L, kap, sidste=62, data=data, fra=foerste)
        h = hist.nyeste('ov_batteri_slid')
        assert h and H.aktiv(h), foerste
        hist.valg(h['id'], 'med_vilje', 'taget et modul ud', dt_util.start_of_local_day(FRA + timedelta(days=62)).replace(hour=10))
        set_ = {}
        b, hist, data = koer(X, L, kap, sidste=90, hist=hist, data=data, fra=62, vis=lambda n, kl, s, _h: kl == 8 and set_.update({n: s.get('batteri_slid')}))
        assert not b and not [x for x in hist.liste if H.aktiv(x)], (foerste, b, [(x['noegle'], x['perioder']) for x in hist.liste])
        assert set_[89] is None and data['ref']['batteri_slid'][0]['1'] < 18, ('målt mod det nye', foerste, set_[89], data['ref'])


def valgene():
    X, L, kap = anlaeg('fuldt', fejl=lambda n, kl, v: kl != 'bil' and n >= 25 and v.update(vp=v['vp'] * 1.5))
    b, hist, data = koer(X, L, kap, sidste=34)
    h, nu = hist.nyeste('ov_varmepumpe'), dt_util.start_of_local_day(FRA + timedelta(days=34))
    assert h['perioder'][0][0][:10] in ('2030-09-25', '2030-09-26'), ('begyndte, da forbruget steg', h['perioder'])
    import copy
    # ignoreret: ingen ny besked, og den står som ignoreret – men klart værre får den frem igen
    h1 = copy.deepcopy(hist)
    h1.valg(h['id'], 'ignorer', '', nu)
    b1, h1, _ = koer(X, L, kap, hist=h1, data=copy.deepcopy(data), fra=34)
    assert not b1 and H.status(h1.nyeste('ov_varmepumpe')) == 'ignoreret'
    X2 = {**X, 'vp': {t: tuple(x * (1.6 if t >= nu.timestamp() else 1) for x in v) for t, v in X['vp'].items()}}
    X2['last'] = {t: tuple(x + X2['vp'][t][0] - X['vp'][t][0] for x in v) for t, v in X['last'].items()}
    h2 = copy.deepcopy(hist)
    h2.valg(h['id'], 'ignorer', '', nu)
    koer(X2, L, kap, hist=h2, data=copy.deepcopy(data), fra=34)
    assert not h2.nyeste('ov_varmepumpe')['ignoreret'], 'klart værre end da den blev ignoreret'
    # med vilje: det nye er det normale fra den dag, ændringen begyndte
    h3, d3 = copy.deepcopy(hist), copy.deepcopy(data)
    h3.valg(h['id'], 'med_vilje', 'ny varmepumpe', nu)
    v = h3.nyeste('ov_varmepumpe')
    assert not H.aktiv(v) and v['afsluttet_af'] == 'dig' and v['kendt'] == 'ny varmepumpe'
    b3, h3, _ = koer(X, L, kap, hist=h3, data=d3, fra=34)
    assert not b3 and not H.aktiv(h3.nyeste('ov_varmepumpe')), b3
    R = O.ramme(d3, h3, sorted(d3['dage'].items()), FRA + timedelta(days=DAGE))
    assert R.siden.get('varmepumpe') == v['perioder'][0][0][:10] and R.aaben('varmepumpe') is None and R.sidste('varmepumpe') is None and not R.fejl('varmepumpe')
    try:
        h3.meld('emhass_ui_planfejl', nu)
        h3.valg(h3.nyeste('emhass_ui_planfejl')['id'], 'med_vilje', '', nu)
        raise AssertionError('med vilje må kun bruges på overvågningens egne')
    except ValueError:
        pass
    # fejlagtig: dagene tæller igen som normale, og der kommer ikke en ny besked om den samme hændelse
    h4 = copy.deepcopy(hist)
    h4.valg(h['id'], 'fejlagtig', 'måleren var forkert', nu)
    R = O.ramme(copy.deepcopy(data), h4, sorted(data['dage'].items()), FRA + timedelta(days=34))
    assert not R.fejl('varmepumpe') and R.aaben('varmepumpe') is None and not O.skal_sendes(h4.nyeste('ov_varmepumpe'), nu)
    assert not O.doem(copy.deepcopy(data) | {'ok': {'varmepumpe': ['x']}}, h4, {'varmepumpe': None}, nu, True) and not H.aktiv(h4.nyeste('ov_varmepumpe')), 'og ingen "Normal igen"'


def maerker():
    """Begynder det samtidig med en ny version eller nye grænser, siges det, og det er en observation de første dage."""
    X, L, kap = anlaeg('fuldt', fejl=fra(30, vp=lambda x: x * 1.5))
    b, hist, _ = koer(X, L, kap, data={'dage': {}, 'maerker': {(FRA + timedelta(days=30)).isoformat(): ['ændrede grænser i Wattlas']}})
    h = hist.nyeste('ov_varmepumpe')
    assert 'Samtidig kom der ændrede grænser i Wattlas' in h['grundlag'] and len(b) == 1 and b[0][0] >= 30 + O.VARSEL_DAGE, (b, h['grundlag'])
    X, L, kap = anlaeg('fuldt', fejl=fra(30, s2_w=0.0, s2_v=1.0))
    b, *_ = koer(X, L, kap, data={'dage': {}, 'maerker': {(FRA + timedelta(days=30)).isoformat(): ['en ny version af Wattlas (9.9.9)']}})
    assert b and b[0][0] <= 31, 'en direkte fejl venter ikke'
    f = A.Fund('Streng 1 skal undersøges', 'Solceller', 'Ydelse', 400.0, 320.0, 'W', 'målt', (FRA + timedelta(days=3)).isoformat())
    data, hist = {'dage': {}, 'maerker': {(FRA + timedelta(days=3)).isoformat(): ['ændrede grænser i Wattlas']}}, H.Historik()
    for n, alvor in ((4, 'observation'), (3 + O.VARSEL_DAGE, 'observation'), (4 + O.VARSEL_DAGE, 'advarsel')):
        ud = O.doem(data, hist, {'s1_ydelse': f}, dt_util.start_of_local_day(FRA + timedelta(days=n)).replace(hour=8), True)
        assert f.alvor == 'advarsel' and hist.nyeste('ov_s1_ydelse')['alvor'] == alvor and bool(ud) is (alvor == 'advarsel'), (n, hist.liste, ud)


def dommen():
    """Fra reglens svar til historikken: den begynder, da fejlen begyndte, og er først overstået efter to almindelige dage i træk."""
    f = A.Fund('Streng 1 skal undersøges', 'Solceller', 'Spænding', 400.0, 320.0, 'V', 'målt', (FRA + timedelta(days=3)).isoformat())
    data, hist = {'dage': {}}, H.Historik()
    dag = lambda n, svar: O.doem(data, hist, {'s1_spaending': svar}, dt_util.start_of_local_day(FRA + timedelta(days=n)).replace(hour=8), True)  # noqa: E731
    dag(8, f)
    h = hist.nyeste('ov_s1_spaending')
    assert dt_util.as_local(dt_util.parse_datetime(h['perioder'][0][0])).date() == FRA + timedelta(days=3), h['perioder']
    dag(9, None); dag(10, f); dag(11, None); dag(12, 'kan ikke regnes')
    assert h['perioder'][-1][1] is None and len(h['perioder']) == 1, ('én almindelig dag er ikke nok', h['perioder'])
    dag(11, None); assert h['perioder'][-1][1] is None, 'den samme dag regnet om er ikke to dage'
    dag(13, None)
    assert h['perioder'][-1][1], ('to almindelige dage', h['perioder'])


def ydelsen():
    """Reglen om strengens ydelse på tal, der kan regnes i hovedet: forholdet til naboen dag for dag."""
    def svar(*forhold):
        dage = [(f'2030-{5 + n // 30:02}-{n % 30 + 1:02}', {'s': {s: {'top': 1000.0, 't': {h: (1000.0 * x, 500.0) for h in range(10, 15)}} for s, x in (('s1', f), ('s2', 1.0))}}) for n, f in enumerate(forhold)]
        return A.streng_ydelse(A.Ramme(dage), 's1', ['s2'], 'Streng 1')
    assert isinstance(svar(*[1.0] * 28, *[.6] * 5), A.Fund) and svar(*[1.0] * 28, *[.9] * 5) is None
    assert svar(*[1.0] * 28, *[.6] * 4, 1.0) is None, 'alle fem dage skal vise det'
    assert svar(*[1.0] * 18, *[.7] * 10, *[.65] * 5) is None, 'solens vej har flyttet sig: de sidste ti dage før var næsten lige så lave'
    # en streng i skygge, mens naboen har sol: de timer siger intet om dens spænding
    skygge = {'s': {'s1': {'top': 1000.0, 't': {h: (50.0, 200.0) if h < 13 else (1000.0, 500.0) for h in range(10, 16)}}, 's2': {'top': 1000.0, 't': {h: (1000.0, 500.0) for h in range(10, 16)}}}}
    R = A.Ramme([('2030-05-01', skygge)])
    assert A._dagsspaending(R, 's1', A._lys(R, 's1', ['s2'])) == [('2030-05-01', 500.0)]
    # én regel, der ikke kan regnes, tager ikke de andre med sig
    X, _, kap = anlaeg('fuldt', sidste=20)
    _, _, d = koer(X, [], kap, sidste=20)
    gemt = A.streng_ydelse
    try:
        A.streng_ydelse = lambda *_a: {}['findes ikke']
        ud = A.alle(A.Ramme(sorted(d['dage'].items())), set(X))
    finally:
        A.streng_ydelse = gemt
    assert 'kunne ikke regnes' in ud['s1_ydelse'] and {'s1_vaek', 's1_spaending', 'faser', 'batteri_kapacitet', 'varmepumpe'} <= set(ud) and 'kunne ikke regnes' not in str(ud['varmepumpe']), ud


def renheden():
    """Reglerne må ikke kunne gøre noget: modulet henter intet fra Home Assistant og kun tal fra const."""
    import ast
    import pathlib
    s = (pathlib.Path(A.__file__)).read_text(encoding='utf-8')
    moduler = {(x.module if isinstance(x, ast.ImportFrom) else n.name) for x in ast.walk(ast.parse(s)) if isinstance(x, (ast.Import, ast.ImportFrom)) for n in x.names}
    assert moduler <= {'__future__', 'collections.abc', 'dataclasses', 'datetime', 'statistics', 'typing', 'logging', 'const'}, moduler
    # en stigning skal både være stor i forhold til det normale, større end et fast tal og større end det almindelige udsving
    serie = lambda n, mere: [(f'd{i:02}', (40 + i % 3 * .1 + (mere if i >= 30 else 0), i % 5)) for i in range(30 + n)]  # noqa: E731
    svar = lambda mere, mindst=2: A.over_linje(A.Ramme([]), 'x', serie(3, mere), 1.15, mindst, 3, 1)  # noqa: E731
    assert svar(4.0) is None and isinstance(svar(8.0), tuple) and svar(8.0, 10) is None, '10 % er ikke nok, 20 % er'
    sommertid = A.doegn({'last': {int(dt_util.start_of_local_day(date(2030, 10, 27)).timestamp()) + 3600 * n: (1000.0, 900.0, 1100.0) for n in range(25)}},
                        dt_util.start_of_local_day(date(2030, 10, 27)), dt_util.start_of_local_day(date(2030, 10, 28)))
    assert sommertid['hus'] == 25.0, sommertid
    assert A.doegn({}, dt_util.start_of_local_day(FRA), dt_util.start_of_local_day(FRA)) == {} and A.ture({}, {}, range(0)) == []


def audit2():
    """Auditen 17/12 (simulerede huse): ét tilfælde pr. fund."""
    R_ = lambda dage, **k: A.Ramme([(f'2030-{5 + n // 30:02}-{n % 30 + 1:02}', d) for n, d in enumerate(dage)], **k)  # noqa: E731
    # 1: 0 W med normal spænding er en streng, der ikke leverer. Og den er først overstået, når den giver strøm igen i to timer
    b, hist, *_ = fundet('fuldt', fra(30, s2_w=0.0), 's2_vaek', 30, 1, 'streng 2: spænding, men ingen strøm', 'fejl')
    assert 'Dens spænding er, som den plejer' in b[0][2], b
    dag = lambda w1, v1: {'s': {'s1': {'top': 1000.0, 't': {h: (w1(h), v1) for h in range(10, 16)}}, 's2': {'top': 1000.0, 't': {h: (1000.0, 500.0) for h in range(10, 16)}}}}  # noqa: E731
    gode = [dag(lambda h: 1000.0, 500.0)] * 20
    v = lambda d, **k: A.streng_vaek(R_([*gode, d], **k), 's1', ['s2'], 'Streng 1')  # noqa: E731
    f = v(dag(lambda h: 0.0, 500.0)); assert f.norm == {'w': 1000.0} and f.hvad == 'Effekt' and f.alvor == 'fejl', f
    assert v(dag(lambda h: 0.0, 1.0)).norm == {'v': 500.0} and v(gode[0]) is None
    aaben = {'aaben': lambda k: {'w': 1000.0}}
    assert v(dag(lambda h: 1000.0 if h == 12 else 0.0, 500.0), **aaben) == A.INTET_NYT and v(dag(lambda h: 1000.0 if h in (12, 13) else 0.0, 500.0), **aaben) is None
    # 2 og 12: batteriets kapacitet. En gammel god tur lukker ikke en ny dag, og er den seneste tur god, er den ikke for lille
    tur = lambda x: {'ture': [(1, x)]}  # noqa: E731
    gl, A._kapacitet = A._kapacitet, lambda R: [(d, 1, r['ture'][0][1]) for d, r in R.dage if r.get('ture')]
    try:
        k = lambda *x, **y: A.kapacitet(R_([*[tur(10.0)] * 10, *x], **y))  # noqa: E731
        assert k({}, aaben=lambda k: {'1': 10.0}) == A.INTET_NYT and k(tur(9.9), aaben=lambda k: {'1': 10.0}) is None
        assert isinstance(k(tur(5.0)), A.Fund) and isinstance(k(tur(7.0), tur(7.0), tur(7.0)), A.Fund) and k(tur(7.0), tur(7.0), tur(10.0)) is None
    finally:
        A._kapacitet = gl
    # 4: bilen varmer kabinen op efter ladningen: hverken et fald eller et afbrud
    t0 = datetime(2030, 5, 1, 22, 0, tzinfo=TZ)

    def lad(stykker):
        L, n = A.Ladning(), 0
        for minutter, w in stykker:
            for _ in range(minutter):
                L.tag({'ordre_a': 16, 'effekt_w': w, 'tilsluttet': True, 'bil_soc': 70}, t0 + timedelta(minutes=n)); n += 1
        return L.nu()
    x = lad([(60, 11000.0), (60, 0.0), (45, 2500.0)]); assert x['fald'] is None and x['afbrud'] == 0, x
    x = lad([(60, 11000.0), (5, 0.0), (45, 11000.0)]); assert x['afbrud'] == 1, x
    assert lad([(60, 11000.0), (45, 2500.0)])['fald'] == [11000.0, 2500.0]
    # … og den kan lukkes, når den næste ladning er god, også uden at det normale kendes
    lad_ = lambda **k: {'fra': '2030-05-09T22:00:00', 'w': {'16': 11000.0}, 'fald': None, 'afbrud': 0, 'soc': True, **k}  # noqa: E731
    assert A.bil_langsom(R_([{}], ladninger=[lad_()], fejl=lambda k: {'2030-05-01'})) is None and isinstance(A.bil_langsom(R_([{}], ladninger=[lad_()])), str)
    # 5 og 6: ens strenge måles også mod de første 30 dage. Vender de forskelligt, er en forskel en observation
    lys = lambda n: (1.0, .3)[n % 2] * (1 - n * 37 % 101 / 1000)  # noqa: E731
    s_ = lambda n, f: {'s': {'s1': {'top': 1000.0, 't': {h: (1000.0 * lys(n) * f, 500.0) for h in range(8, 18)}}, 's2': {'top': 1000.0, 't': {h: (1000.0 * lys(n), 500.0) for h in range(8, 18)}}}}  # noqa: E731
    y, slid = (lambda dage, g=g: g(R_([s_(n, f) for n, f in enumerate(dage)]), 's1', ['s2'], 'Streng 1') for g in (A.streng_ydelse, A.streng_slid))
    langsomt = [1 - .002 * max(0, n - 30) for n in range(120)]
    assert y([1.0] * 28 + [.7] * 5).alvor == 'advarsel' and y([1.0 if n % 2 else .8 for n in range(28)] + [.4] * 5).alvor == 'observation' and y(langsomt) is None
    f = slid(langsomt); assert f.alvor == 'observation' and f.norm == 1.0 and 'lidt efter lidt' in f.titel and '2030-07' < f.fra < '2030-09', f
    assert slid([1 - .003 * max(0, n - 30) for n in range(120)]).alvor == 'advarsel' and slid([1.0] * 120) is None
    f = slid([(1.0 if n % 2 else .75) * x for n, x in enumerate(langsomt)]); assert not isinstance(f, A.Fund), ('vender forskelligt: årstiden kan forklare det', f)
    lukket = A.streng_slid(R_([s_(n, 1.0) for n in range(60)], aaben=lambda k: 1.0, ref={'s1_slid_w': 1.0, 's1_lys': .0}), 's1', ['s2'], 'Streng 1'); assert lukket is None, lukket
    # (spændingen er i orden igen; ydelsen har aldrig haft noget at sammenligne med og må ikke holde hændelsen åben. Har den haft det, venter vi på en måling)
    with mock.patch.multiple(A, _slid_spaending=lambda *a: None, _slid_ydelse=lambda *a: 'For få dage.'):
        for ref, ventet in (({'s1_slid': 1.0}, None), ({'s1_slid': 1.0, 's1_slid_w': 1.0}, 'For få dage.')):
            assert A.streng_slid(R_([s_(0, 1.0)], aaben=lambda k: 1.0, ref=ref), 's1', ['s2'], 'Streng 1') == ventet, ref
    # 8 og 9: mod de ældste dage ved samme udetemperatur. Det langsomme ses, og den første dag er den, hvor det steg
    vp = lambda f, n=90, t=5.0, **k: A.varmepumpe(R_([{'vp': 20.0 * f(i), 'ude': t} for i in range(n)], **k))  # noqa: E731
    assert vp(lambda i: 1.0) is None and vp(lambda i: 1 if i < 87 else 1.2) is None and isinstance(vp(lambda i: 1 + .004 * i), A.Fund)
    f = vp(lambda i: 1 if i < 85 else 1.5); assert f.fra == '2030-07-26' and (f.forventet, f.norm) == (20.0, 20.0), f
    assert isinstance(vp(lambda i: 1.5, 12), str), 'ingen ældre dage at sammenligne med'
    kold = [{'vp': 40.0 if i > 80 else 20.0, 'ude': -10.0 if i > 80 else 5.0} for i in range(90)]
    assert isinstance(A.varmepumpe(R_(kold)), str), 'en kulde, der ikke er set før, er ikke en fejl'
    blandet = [{'vp': 30.0 - i % 10, 'ude': float(i % 10)} for i in range(80)]
    assert A.varmepumpe(R_([*blandet, *[{'vp': 36.0, 'ude': -6.0}] * 7], aaben=lambda k: 20.0)) is None, 'rettet i koldere vejr: kan lukkes'
    assert A.varmepumpe(R_([*blandet, {}], aaben=lambda k: 20.0)) == A.INTET_NYT
    g = lambda ekstra: A.grundforbrug(R_([{'grund': 300.0 + (ekstra if i > 82 else 0), 'ude': 5.0} for i in range(90)]))  # noqa: E731
    assert g(140) is None and isinstance(g(160), A.Fund)
    # 16: batteriet er blevet koldere igen. Inverteren er ikke blevet varmere
    iv = lambda bat, inv: A.inverter_varme(R_([{'inv_t': inv(i), 'bat_t': bat(i), 'gennem': 20.0 + i % 5} for i in range(60)]))  # noqa: E731
    assert iv(lambda i: 30.0 if i < 57 else 18.0, lambda i: 40.0) is None and isinstance(iv(lambda i: 25.0, lambda i: 40.0 if i < 57 else 52.0), A.Fund)
    # 19: hændelsen begynder den dag, spændingen var halvvejs nede, ikke den første dag i vinduet
    volt = lambda n: {'s': {s: {'top': 1000.0, 't': {h: (1000.0, u) for h in range(8, 18)}} for s, u in (('s1', 500.0 if n < 80 else 460.0), ('s2', 500.0))}}  # noqa: E731
    f = A.streng_slid(R_([volt(n) for n in range(89)]), 's1', ['s2'], 'Streng 1'); assert f.fra == '2030-07-21', f
    # 14: ignoreret og blevet klart værre: én besked. 15: en driftsfejl, der kommer igen efter "Normal igen", siges efter et døgn, ikke syv
    nu = dt_util.start_of_local_day(FRA + timedelta(days=40))
    t = lambda d: H._iso(nu - timedelta(days=d))  # noqa: E731
    h = {'alvor': 'fejl', 'ignoreret': None, 'fejlagtig': False, 'beskeder': [{'t': t(3), 'alvor': 'fejl'}, {'t': t(2)}], 'perioder': [[t(5), t(2)], [t(0), None]]}
    assert O.skal_sendes(h, nu) and not O.skal_sendes({**h, 'alvor': 'advarsel', 'beskeder': [{'t': t(3), 'alvor': 'advarsel'}, {'t': t(2)}]}, nu) and not O.skal_sendes({**h, 'beskeder': h['beskeder'][:1]}, nu)
    g = {**h, 'alvor': 'advarsel', 'beskeder': [{'t': t(3), 'alvor': 'advarsel'}], 'perioder': [[t(5), None]]}
    assert O.skal_sendes(g, nu, True) and not O.skal_sendes(g, nu) and not O.skal_sendes({**g, 'alvor': 'observation'}, nu, True)
    # … og en, der falder ud og kommer igen hver dag, giver ikke to beskeder om dagen
    data, hist, f = {'dage': {}}, H.Historik(), A.Fund('Streng 1 leverer ikke strøm', 'Solceller', 'Effekt', 1.0, .0, 'W', 'målt', '2030-09-01', alvor='fejl', direkte=True)
    sendt = [(n, slut) for n in range(10) for kl, svar in ((11, f), (15, None)) for _, slut in _send(data, hist, svar, dt_util.start_of_local_day(FRA + timedelta(days=n)).replace(hour=kl))]
    assert sendt[:2] == [(0, False), (0, True)] and len(sendt) <= 4, sendt
    # 13: en tæller, der springer, er ikke et forbrug
    tab = O.tabel({'x': [{'start': 0, 'change': 1.5}, {'start': 3600, 'change': 900.0}, {'start': 7200, 'change': -30.0}]}, {'vp': 'x'}); assert set(tab['vp']) == {0}, tab


def _send(data, hist, svar, nu):
    ud = O.doem(data, hist, {'s1_vaek': svar}, nu, False)
    for h, slut in ud:
        hist.besked(h, nu, 'x', 'x')
        if not slut:
            h['beskeder'][-1]['alvor'] = h['alvor']
    return ud


if __name__ == '__main__':
    gammel = dt_util.get_default_time_zone()
    dt_util.set_default_time_zone(TZ)
    valgt = sys.argv[1:]
    for f in (renheden, ydelsen, dommen, ladning, normale, fejl, bil, gradvist_bliver_ikke_normalt, aabne_lukker_kun_paa_en_maaling, batteriet_med_vilje, valgene, maerker, audit2):
        if not valgt or f.__name__ in valgt:
            f()
            print('OK:', f.__name__, flush=True)
    dt_util.set_default_time_zone(gammel)
