"""1.1.11: Wattlas' efterkontrol af det, en AI peger på (ai_kontrol.py), og det, den får at læse og må svare (ai_tekst.py).
Opdigtede påstande på normale anlæg må aldrig blive til en advarsel, indlagte fejl skal kunne bekræftes, og et svar uden for de tilbudte valg skal smides væk."""
import ast
import pathlib
import random
import re
import sys
from datetime import date, timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / 'tests')]
import test_afvigelser as TA  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import ai_kontrol as K, ai_tekst as X  # noqa: E402
from custom_components.wattlas.ai_kontrol import Dom, Paastand  # noqa: E402

START = dt_util.start_of_local_day
dag = lambda n: TA.FRA + timedelta(days=n)  # noqa: E731
iso = lambda n: dag(n).isoformat()  # noqa: E731
dage = lambda a, b: tuple(iso(n) for n in range(a, b + 1))  # noqa: E731


def aendr(H, rolle, fra, til, kl, f):
    """Den samme måling, ændret på dagene fra-til (begge med) i timerne kl = (a, b)."""
    ud = {r: dict(x) for r, x in H.items()}
    a, b = START(dag(fra)).timestamp(), START(dag(til + 1)).timestamp()
    for t, v in ud[rolle].items():
        if a <= t < b and kl[0] <= dt_util.as_local(dt_util.utc_from_timestamp(t)).hour < kl[1]:
            ud[rolle][t] = tuple(f(x) for x in v)
    return ud


def klip(H, n):
    """Til og med dag n."""
    slut = START(dag(n + 1)).timestamp()
    return {r: y for r, x in H.items() if (y := {t: v for t, v in x.items() if t < slut})}


def jaevnt(dag_, kl, v):
    """Uden efterårets fald i temperaturen: ellers er de sidste dage koldere end alt, der er set, og så kan Wattlas med vilje intet sige."""
    if kl != 'bil':
        v['ude'] += .16 * dag_
        v['vp'] = max(150, v['vp'] - 70 * .16 * dag_)


ANLAEG = {s: TA.anlaeg(s, fejl=jaevnt)[0] for s in ('fuldt', 'en_streng', 'uden_sol', 'to_batterier', 'kun_effekt')}


def normale():
    """Ingen af Wattlas' egne forskelle og ingen opdigtet påstand bliver til en advarsel på et anlæg uden fejl."""
    R = random.Random(5)
    n = 0
    for s in ANLAEG:
        for frost in (2.3, 4.1):
            H = TA.anlaeg(s, frost=frost)[0]
            for sidste in range(16, 49):
                x = [(p, d) for p, d in K.stoerste(klip(H, sidste), dag(sidste), START) if d.alvor == 'advarsel']
                assert not x, (s, frost, sidste, x)
            for _ in range(60):
                a = R.randrange(0, 22)
                p = Paastand(R.choice(sorted(H)), a, R.randrange(a + 2, 25), R.choice(sorted(K.RETNING)), dage(R.randrange(35, 48), 48), R.choice(['', *sorted(H)]))
                d = K.doem(klip(H, 48), p, START)
                assert d.alvor != 'advarsel', (s, frost, p, d)
                n += d.alvor is None
    assert n > 200, n


FEJL = (('fuldt', 's1_w', (11, 14), lambda x: x * .6, Paastand('s1_w', 11, 14, 'lavere', dage(44, 48))), ('fuldt', 's1_v', (11, 14), lambda x: x * .9, Paastand('s1_v', 11, 14, 'lavere', dage(44, 48))),
        ('fuldt', 'vp', (0, 6), lambda x: x * 1.9, Paastand('vp', 0, 6, 'højere', dage(44, 48))), ('en_streng', 's1_v', (10, 15), lambda x: x * .88, Paastand('s1_v', 10, 15, 'lavere', dage(44, 48))),
        ('uden_sol', 'l2_v', (17, 21), lambda x: x + 12, Paastand('l2_v', 17, 21, 'højere', dage(44, 48))), ('to_batterier', 'l3_v', (0, 24), lambda x: x - 14, Paastand('l3_v', 0, 24, 'lavere', dage(44, 48))),
        ('fuldt', 'last', (0, 6), lambda x: x + 900, Paastand('last', 0, 6, 'højere', dage(44, 48))))


def fejlene():
    for slags, rolle, kl, f, p in FEJL:
        H = klip(aendr(ANLAEG[slags], rolle, 44, 48, kl, f), 48)
        d = K.doem(H, p, START)
        assert d.alvor == 'advarsel' and d.fra == iso(44) and d.dage >= 3 and d.ens >= 8, (slags, rolle, d)
        assert (d.maalt < d.forventet) == (p.retning == 'lavere') and re.search(r'\d+ af \d+', d.hvorfor), d
        modsat = K.doem(H, Paastand(p.rolle, p.fra_kl, p.til_kl, {'lavere': 'højere', 'højere': 'lavere'}[p.retning], p.dage), START)
        assert modsat.alvor is None, (rolle, modsat)
        # den, der peger, tager fejl af dagen: Wattlas finder selv begyndelsen, så fejlens egne dage ikke tæller som det normale
        assert K.doem(H, Paastand(p.rolle, p.fra_kl, p.til_kl, p.retning, dage(47, 48)), START).fra == iso(44), rolle
        # … og Wattlas' egen liste har den med, øverst
        l = K.stoerste(H, dag(48), START)
        assert any(q.rolle == rolle and e.alvor == 'advarsel' for q, e in l) and len(l) <= 6 and len({q.rolle for q, _ in l}) == len(l), (rolle, l)
        assert not any(q.rolle == rolle for q, _ in K.stoerste(H, dag(48), START, {}, {rolle})), 'det, der allerede er meldt, er ikke med'
        # den samme forskel på dage med en kendt forklaring (ferie, egen styring) tæller ikke
        assert K.doem(H, p, START, set(p.dage)).alvor is None
        assert K.doem(H, p, START, samtidig='en ny version').alvor == 'observation'


def reglerne():
    H = ANLAEG['fuldt']
    a = lambda *x, **k: K.doem(klip(H, 48), Paastand(*x), START, **k)  # noqa: E731
    D = dage(44, 48)
    assert a('findes_ikke', 0, 6, 'lavere', D).alvor is None and a('vp', 0, 6, 'skæv', D).alvor is None
    assert a('vp', 6, 6, 'lavere', D).alvor is None and a('vp', 0, 25, 'lavere', D).alvor is None and a('vp', 0, 6, 'lavere', D, 'vp').alvor is None
    assert a('vp', 0, 6, 'lavere', ('2031-01-01',)).alvor is None
    for r in ('bat', 'net', 'soc', 'bil'):
        assert a(r, 0, 6, 'højere', D).alvor == 'information', r  # (følger prisen)
    assert K.doem(klip(ANLAEG['uden_sol'], 48), Paastand('bil', 0, 6, 'højere', D), START).alvor is None, 'en måling, anlægget ikke har'
    assert a('vp', 0, 6, 'højere', D, 'last') == Dom(None, 'De to målinger kan ikke deles med hinanden.') and a('vp', 0, 6, 'højere', D, 'bat').alvor == 'information'
    assert K.doem(klip(ANLAEG['en_streng'], 48), Paastand('s1_w', 11, 14, 'lavere', D), START).alvor == 'information', 'én streng kan ikke skilles fra vejret'
    assert K.doem(klip(H, 6), Paastand('vp', 0, 6, 'højere', dage(5, 6)), START).alvor == 'information', 'for få dage før'
    # én skæv dag er højst en observation, og en afvigelse, der er holdt op, er ikke en advarsel
    vp = lambda a_, b: klip(aendr(H, 'vp', a_, b, (0, 6), lambda x: x * 1.9), 48)  # noqa: E731
    assert K.doem(vp(48, 48), Paastand('vp', 0, 6, 'højere', dage(48, 48)), START).alvor == 'observation'
    assert K.doem(vp(42, 44), Paastand('vp', 0, 6, 'højere', dage(42, 44)), START).alvor == 'observation'
    d = K.doem(vp(36, 47), Paastand('vp', 0, 6, 'højere', dage(44, 47)), START); assert d.alvor == 'observation' and d.dage >= 8, ('den sidste dag er normal', d)
    # to målinger af den samme streng er nok til en stor forskel på én dag
    to = klip(aendr(aendr(H, 's1_w', 48, 48, (9, 16), lambda x: x * .4), 's1_v', 48, 48, (9, 16), lambda x: x * .4), 48)
    d = K.doem(to, Paastand('s1_w', 10, 15, 'lavere', dage(48, 48)), START)
    assert d.alvor == 'advarsel' and 'en anden måling af den samme del' in d.hvorfor and not re.search(r's1_', d.hvorfor), d
    # en temperatur, der er lavere, er ikke i sig selv en fejl – en højere kan være det
    t = {**H, 'bat_t': {t: (25 + n % 5 * .2,) * 3 for n, t in enumerate(sorted(H['last']))}}
    for ret, plus, alvor in (('lavere', -9, 'observation'), ('højere', 9, 'advarsel'), ('højere', 4, None)):
        assert K.doem(klip(aendr(t, 'bat_t', 38, 48, (0, 24), lambda x: x + plus), 48), Paastand('bat_t', 0, 24, ret, dage(38, 48)), START).alvor == alvor, (ret, plus)
    # en elbil uden egen måling lader nogle nætter: det samme ses på de almindelige dage, så det er ikke en afvigelse
    d = K.doem(klip(aendr(ANLAEG['uden_sol'], 'last', 44, 48, (0, 6), lambda x: x + 900), 48), Paastand('last', 0, 6, 'højere', D), START); assert d.alvor is None and 'almindeligt udsving' in d.hvorfor, d
    # små udsving på almindelige dage skjuler ikke en stor ændring – men er de mindst halvt så store, er det det samme
    def smaa(plus):
        x = klip(aendr(TA.anlaeg('uden_sol', sidste=48, fejl=jaevnt)[0], 'last', 38, 48, (10, 15), lambda y: y + 1600), 48)
        for n in range(4, 38, 5):
            x = aendr(x, 'last', n, n, (10, 15), lambda y: y + plus)
        return K.doem(x, Paastand('last', 10, 15, 'højere', D), START)
    assert smaa(700).alvor == 'advarsel' and smaa(1000).alvor is None, (smaa(700), smaa(1000))
    # et tidsrum, der ikke er slut endnu, regnes ikke med
    halv = START(dag(48)).timestamp() + 4 * 3600
    assert iso(48) not in K.serie({r: {t: v for t, v in x.items() if t < halv} for r, x in H.items()}, Paastand('vp', 0, 6, 'højere', D), START)
    # husets ting: de to døgn om året, hvor uret stilles, kan ikke sammenlignes
    assert {'2030-10-26', '2030-10-28'} <= set(x := K.serie(klip(TA.anlaeg('uden_sol', sidste=58)[0], 57), Paastand('last', 0, 24, 'højere', D), START)) and '2030-10-27' not in x
    t0, t1 = (int(START(date(2030, *x)).timestamp()) for x in ((3, 20), (4, 1)))
    assert list(K.serie({'last': {t: (500.0,) * 3 for t in range(t0, t1, 3600)}}, Paastand('last', 0, 24, 'højere', D), START))[-1] == '2030-03-30'
    # solcellerne i alt følger vejret, også når der kun er den ene måling
    for s in ANLAEG:
        if 'sol' in ANLAEG[s]:
            assert K.doem(klip(aendr(ANLAEG[s], 'sol', 44, 48, (0, 24), lambda x: x * .3), 48), Paastand('sol', 9, 16, 'lavere', D), START).alvor == 'information', s
    # peges der på en streng alene, måles den mod naboen – med den samme titel og de samme tal
    p = K.med_nabo(H, Paastand('s1_w', 11, 14, 'lavere', D)); assert p.mod == 's2_w' and K.doem(klip(H, 48), p, START) == a('s1_w', 11, 14, 'lavere', D)
    assert K.med_nabo(H, Paastand('s1_v', 11, 14, 'lavere', D)).mod == K.med_nabo(H, Paastand('vp', 11, 14, 'lavere', D)).mod == K.med_nabo(ANLAEG['en_streng'], Paastand('s1_w', 11, 14, 'lavere', D)).mod == ''
    # kan under halvdelen af dagene sammenlignes, er det højst en observation (her: de fleste dage er koldere end noget, der er set før)
    kold = {**H, 'ude': {t: ((v[0] - 40,) * 3 if START(dag(41)).timestamp() <= t < START(dag(47)).timestamp() else v) for t, v in H['ude'].items()}}
    d = K.doem(klip(aendr(kold, 'vp', 40, 48, (0, 6), lambda x: x * 1.9), 48), Paastand('vp', 0, 6, 'højere', D), START)
    assert d.alvor == 'observation' and 'kan sammenlignes med lignende dage' in d.hvorfor, d
    to = klip(aendr(aendr(H, 'vp', 44, 48, (0, 6), lambda x: x * 1.9), 'last', 44, 48, (10, 15), lambda x: x + 900), 48)
    assert len(K.stoerste(to, dag(48), START)) >= 2 and len(K.stoerste(to, dag(48), START, antal=1)) == 1
    assert K.sammen('s1_w', 's2x1_w') and not K.sammen('s1_w', 's1_v') and not K.sammen('s1_w', 'b1_w') and not K.sammen('vp', 'last') and not K.sammen('s1_w', 's1_w')


def bliver_ikke_normalt():
    """Den samme fejl i 50 dage: med begyndelsen husket er den ikke blevet det normale, og den første dag uden den ses."""
    H = TA.anlaeg('uden_sol', sidste=110, fejl=jaevnt)[0]
    Y = aendr(H, 'l2_v', 44, 98, (17, 21), lambda x: x + 12)
    for n, svar in ((48, True), (70, True), (98, True), (99, False), (108, False)):
        p = Paastand('l2_v', 17, 21, 'højere', (iso(n),))
        assert K.ses(klip(Y, n), p, START, (), iso(44)) is svar, n
        if svar:
            d = K.doem(klip(Y, n), p, START, fra=iso(44)); assert d.alvor == 'advarsel' and d.fra == iso(44), (n, d)
    p = Paastand('l2_v', 17, 21, 'højere', (iso(70),))
    assert K.ses(klip(Y, 69), p, START, (), iso(44)) is None and K.ses(klip(Y, 70), p, START, {iso(70)}, iso(44)) is None and K.ses(klip(Y, 70), p, START, (), iso(3)) is None


def teksten():
    roller = ['s1_w', 's2_w', 's1xny_w', 's2xny_v', 'b1_w', 'last', 'vp', 'l1_v', 'bat']
    n = X.navne(roller)
    assert n['s1_w'] == 'Streng 1, effekt' and n['s1xny_w'] == 'Streng 1 på inverter B, effekt' and n['b1_w'] == 'Batteri 1, effekt' and 'ny' not in ' '.join(n.values()).split()
    H = klip(aendr(ANLAEG['fuldt'], 's1_w', 44, 48, (11, 14), lambda x: x * .6), 48)
    st = K.stoerste(H, dag(48), START)
    for omfang, tal, maks in (('normal', 8, 20000), ('udvidet', 24, 40000)):
        t = X.opgave(H, dag(48), START, omfang, ['KENDT'], ['ÆNDRET'], st)
        assert len(t) < maks and '- KENDT' in t and '- ÆNDRET' in t and X.saetning(*st[0], X.navne(H)) in t, len(t)
        assert not re.search(r'sensor\.|number\.|https?:|\x40|s1_|\bNone\b|\bnan\b', t), t[:200]
        linje = next(x for x in t.split('\n') if x.startswith('18/10: ')); assert len(linje.split(': ')[1].split()) == tal, linje
        assert 'Du styrer intet' in t and t.count('19/10: ') >= 8 and '20/10: ' not in t
    tom = X.opgave(H, dag(48), START); assert '- ingen' in tom and '- intet' in tom
    p, d = Paastand('s1_w', 11, 14, 'lavere', dage(44, 48), 's2_w'), Dom('advarsel', 'x', 1.2, .7, iso(44), 5, 20)
    assert X.saetning(p, d, n) == 'Streng 1, effekt i forhold til Streng 2, effekt er lavere kl. 11-14 siden 15/10: 0,70 mod 1,20 på lignende dage (5 dage)', X.saetning(p, d, n)
    assert X.titel(p, n) == 'Streng 1, effekt er lavere end før kl. 11-14 i forhold til Streng 2, effekt'
    q, e = Paastand('vp', 0, 24, 'højere', dage(48, 48)), Dom('observation', 'x', 1830.2, 2766.4, iso(48), 1, 9)
    assert X.saetning(q, e, n) == 'Varmepumpen er højere hele døgnet siden 19/10: 2.766 W mod 1.830 W på lignende dage (1 dag)', X.saetning(q, e, n)
    assert X.titel(q, n) == 'Varmepumpen er højere end før'
    # en måling uden tal i de seneste dage, eller med kun nul, sendes ikke
    uden = {**H, 'vp': {t: v for t, v in H['vp'].items() if t < START(dag(30)).timestamp()}, 'bil': {t: (0.0, 0.0, 0.0) for t in H['bil']}}
    t = X.opgave(uden, dag(48), START); assert 'Varmepumpen (W)' not in t and 'Elbilens ladning (W)' not in t and 'Husets forbrug (W)' in t


def svaret():
    H = klip(ANLAEG['fuldt'], 48)
    f = X.felter(H, dag(48))
    assert list(f)[0] == X.GENNEMGANG and 'forklaring' not in f and list(X.felter(H, dag(48), True))[1] == 'forklaring'
    valg = f['maaling_1']['selector']['select']['options']
    assert valg[0] == X.INTET and 'Streng 1, effekt' in valg and not {'Batteriets niveau', 'Elbilens ladning'} & set(valg), 'det, der følger prisen, kan ikke vælges'
    assert {k for k, v in f.items() if 'text' in v['selector']} == {X.GENNEMGANG}, 'alt andet er valg, og den tekst bruges ikke'
    god = {'maaling_1': 'Streng 1, effekt', 'mod_1': 'Streng 2, effekt', 'retning_1': 'lavere', 'fra_kl_1': 11, 'til_kl_1': 14.0, 'fra_dag_1': '15/10', 'forklaring_1': X.AARSAGER[0]}
    assert X.laes(god, H, dag(48)) == [(Paastand('s1_w', 11, 14, 'lavere', dage(44, 48), 's2_w'), X.AARSAGER[0])]
    assert X.laes({**god, 'forklaring_1': 'Skygge?'}, H, dag(48))[0][1] == ''
    assert X.laes({**god, 'mod_1': X.UDEN}, H, dag(48))[0][0].mod == '' and X.laes({**god, 'mod_1': 'Varmepumpen'}, H, dag(48))[0][0].mod == ''
    for k, v in (('maaling_1', X.INTET), ('maaling_1', 'Batteriets niveau'), ('maaling_1', 's1_w'), ('maaling_1', None), ('maaling_1', ['x']), ('maaling_1', 'sluk inverteren'), ('retning_1', 'op'), ('retning_1', None), ('retning_1', ['lavere']), ('retning_1', {}),
                 ('fra_kl_1', 14), ('fra_kl_1', -1), ('fra_kl_1', 'nan'), ('fra_kl_1', float('inf')), ('fra_kl_1', None), ('til_kl_1', 25), ('til_kl_1', 'x'), ('fra_dag_1', '1/1'), ('fra_dag_1', None), ('fra_dag_1', {})):
        assert X.laes({**god, k: v}, H, dag(48)) == [], (k, v)
    for x in (None, 'x', [], 5, {}, {'maaling_1': 5}):
        assert X.laes(x, H, dag(48)) == [], x
    to = {**god, **{k.replace('_1', '_2'): v for k, v in god.items()}, 'maaling_3': 'Varmepumpen', 'retning_3': 'højere', 'fra_kl_3': '0', 'til_kl_3': '6', 'fra_dag_3': '19/10'}
    assert [p.rolle for p, _ in X.laes(to, H, dag(48))] == ['s1_w', 'vp'], 'den samme måling kun én gang'


def ordene():
    """AI'ens gæt på årsagen er et valg fra en liste: ingen fri tekst, intet tal, og intet om, at noget er defekt eller i orden."""
    assert X.bud(X.AARSAGER[0]) == X.AARSAGER[0] and len(set(X.AARSAGER)) == len(X.AARSAGER)
    for t in (X.UVIST, 'Strengen er defekt.', 'Alt er i orden.', '<b>x</b>', {'a': 1}, ['x'], 5, None, ''):
        assert X.bud(t) == '', t
    assert not re.search(r'(?i)\d|defekt|i orden|udskift|farlig|[<>&]', ' '.join(X.AARSAGER))


def uret():
    """Solen kender ikke sommertid. En streng med skygge kl. 11-14 må hverken blive til en afvigelse eller holde op med at være en, fordi uret stilles – forår og efterår."""
    for fra, skift in ((date(2030, 8, 25), date(2030, 10, 27)), (date(2030, 2, 1), date(2030, 3, 31))):
        H = {}
        for n in range(100):
            d = fra + timedelta(days=n)
            for t in range(int(START(d).timestamp()), int(START(d + timedelta(days=1)).timestamp()), 3600):
                sol = t % 86400 // 3600 - 11  # (middag er kl. 11 UTC hele året)
                lys = max(0.0, 1 - (sol / 5) ** 2) * (1 + .03 * (n % 3))
                H.setdefault('s1_w', {})[t] = (5000 * lys * (.6 if sol in (0, 1, 2) else 1),) * 3  # (en fast skygge lige efter middag)
                H.setdefault('s2_w', {})[t] = (4000 * lys,) * 3
                H.setdefault('last', {})[t] = (300 + 10 * (n % 4) + (900 if dt_util.as_local(dt_util.utc_from_timestamp(t)).hour == 6 else 0),) * 3  # (en vane følger uret på væggen)
        k = (skift - fra).days
        for n in (k + 1, k + 4, k + 8):
            sidste = fra + timedelta(days=n)
            Y = {r: {t: v for t, v in x.items() if t < START(sidste + timedelta(days=1)).timestamp()} for r, x in H.items()}
            assert K.stoerste(Y, sidste, START) == [], (skift, n, K.stoerste(Y, sidste, START))
            d4 = tuple((sidste - timedelta(days=i)).isoformat() for i in range(4))
            for a in (9, 11, 13, 15):
                for p in (Paastand('s1_w', a, a + 2, 'lavere', d4), Paastand('last', a - 6, a - 4, 'højere', d4)):
                    assert K.doem(Y, p, START).alvor is None, (skift, n, p, K.doem(Y, p, START))
            # (på vinterens ur ligger sommerens sidste time efter midnat: dagen i går er hel alligevel)
            assert sidste.isoformat() in K.serie(Y, Paastand('s1_w', 10, 24, 'lavere', (sidste.isoformat(),), 's2_w', (skift - timedelta(days=1)).isoformat()), START), (skift, n)
        # en fejl begynder ti dage før og følges hen over skiftet: den ses hver dag, og den holder op, den dag den er væk
        F = {**H, 's1_w': {t: tuple(v * (.5 if START(skift - timedelta(days=10)).timestamp() <= t < START(skift + timedelta(days=15)).timestamp() and t % 86400 // 3600 in (8, 9) else 1) for v in x) for t, x in H['s1_w'].items()}}
        time_ = dt_util.as_local(dt_util.utc_from_timestamp(START(skift - timedelta(days=6)).timestamp() // 86400 * 86400 + 86400 + 8 * 3600)).hour
        p0 = Paastand('s1_w', time_, time_ + 2, 'lavere', tuple((skift - timedelta(days=i)).isoformat() for i in (9, 8, 7, 6)), 's2_w')
        Y = {r: {t: v for t, v in x.items() if t < START(skift - timedelta(days=5)).timestamp()} for r, x in F.items()}
        d = K.doem(Y, p0, START)
        assert (d.alvor == 'advarsel' if 10 <= time_ <= 13 else d.alvor == 'observation' and 'Om morgenen' in d.hvorfor) and d.fra == (skift - timedelta(days=10)).isoformat(), ('kun hele dagen og midt på dagen kan blive til en advarsel', skift, d)
        for i in range(-5, 20):
            x = K.ses(F, Paastand('s1_w', time_, time_ + 2, 'lavere', ((skift + timedelta(days=i)).isoformat(),), 's2_w', p0.dage[0]), START, (), d.fra)
            assert x is (i < 15), (skift, i, x)
        # teksten til AI'en: husets vane står i den samme kolonne hele vejen, og døgnet med 23 eller 25 timer er med
        f = X.forloeb(H['last'], [skift + timedelta(days=i) for i in (-1, 0, 1)], START, 3)
        assert len(f) == 3 and all(max(range(8), key=lambda b: y[b]) == 2 for y in f.values()), f


def graenserne():
    """Tal, der kan regnes i hovedet: ét tal pr. dag, ingen temperatur at sammenligne med."""
    def flad(**roller):
        return {r: {START(dag(n)).timestamp() + 3600 * k: (float(v),) * 3 for n, v in enumerate(x) for k in range(24)} for r, x in roller.items()}

    def svar(foer, nu, antal, retning='højere', rolle='last', **andre):
        n = len(foer)
        return K.doem(flad(**{rolle: [*foer, *[nu] * antal]}, **{r: x * (n + antal) for r, x in andre.items()}), Paastand(rolle, 10, 15, retning, dage(n, n + antal - 1)), START)
    # huset svinger: 140 W op og 500 W ned er almindeligt. 400 W mere er mærkbart, men ikke mere end tre gange udsvinget (3 x 1,48 x 140 = 623 W)
    sving = [1140, 500, 1000, 1140, 500] * 8
    assert svar(sving, 1400, 6).alvor is None and svar(sving, 1800, 6).alvor == 'advarsel', (svar(sving, 1400, 6), svar(sving, 1800, 6))
    # fire dage er for lidt til en advarsel om husets forbrug, fem er nok
    assert [svar([1000] * 30, 1500, n).alvor for n in (4, 5)] == ['observation', 'advarsel']
    assert [svar([40] * 30, 60, n, rolle='inv_t').alvor for n in (4, 5)] == ['observation', 'advarsel'], 'inverterens temperatur følger dens arbejde'
    # det normale er de seneste 28 dage, ikke det, der var før
    assert svar([1000] * 20 + [2000] * 28, 1500, 5).forventet == 2000
    # ét batteri alene følger planen. Er der to, måles det mod det andet
    assert svar([2000] * 30, 900, 6, 'lavere', 'b1_w', last=[1000]).alvor == 'information'
    assert svar([2000] * 30, 900, 6, 'lavere', 'b1_w', b2_w=[2000]).alvor == 'advarsel'
    # én dag er kun nok til en advarsel, når den er længere ude end alt, der er set før
    for foer, alvor in (([2000] * 40, 'advarsel'), ([2000] * 20 + [900] + [2000] * 19, 'observation')):
        H = flad(s1_w=[*foer, 1000], s1_v=[*[400] * 40, 200], s2_w=[2000] * 41)
        assert K.doem(H, Paastand('s1_w', 10, 15, 'lavere', dage(40, 40)), START).alvor == alvor, (alvor, K.doem(H, Paastand('s1_w', 10, 15, 'lavere', dage(40, 40)), START))


def renheden():
    """Begge moduler er rene: intet fra Home Assistant, så de kan ikke gøre noget."""
    for m, egne in ((K, {'const'}), (X, {'afvigelser', 'ai_kontrol'})):
        x = {(n.module if isinstance(n, ast.ImportFrom) else a.name) for n in ast.walk(ast.parse(pathlib.Path(m.__file__).read_text(encoding='utf-8'))) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        assert x <= {'__future__', 'collections.abc', 'dataclasses', 'datetime', 'statistics', 'typing', *egne}, x


if __name__ == '__main__':
    dt_util.set_default_time_zone(TA.TZ)
    assert dag(48) == date(2030, 10, 19)
    for f in (renheden, ordene, graenserne, uret, svaret, teksten, reglerne, fejlene, bliver_ikke_normalt, normale):
        if not sys.argv[1:] or f.__name__ in sys.argv[1:]:
            f()
            print('OK:', f.__name__, flush=True)
