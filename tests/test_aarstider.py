"""1.1.11: solens vej flytter sig hen over året. To strenge, der vender forskelligt, må ikke blive til en advarsel af den grund – hverken i Wattlas' egne regler eller i efterkontrollen af AI'en.
Solhøjde og retning er regnet for 55,5° nord, med skiftende skyer og spredt lys. Kør: python tests/test_aarstider.py"""
import math
import pathlib
import random
import sys
from datetime import date, timedelta

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).resolve().parent)]
import test_afvigelser as TA  # noqa: E402

from homeassistant.util import dt as dt_util  # noqa: E402

from custom_components.wattlas import afvigelser as A, ai_kontrol as K, haendelser as H, overvaagning as O  # noqa: E402

START, BREDDE = dt_util.start_of_local_day, math.radians(55.5)
TAGE = {'øst/vest': ((-80, 25), (80, 25)), 'syd/vest': ((0, 40), (90, 30)), 'syd/syd': ((0, 25), (0, 45)), 'sydøst/sydvest': ((-45, 30), (45, 30)), 'syd/nord': ((0, 20), (180, 20))}  # (retning fra syd, hældning)


def effekt(t, retning, haeldning, sky):
    """Andel af fuld sol på en flade. sky: 1 = klart, 0 = helt overskyet."""
    dekl = math.radians(-23.44 * math.cos(2 * math.pi * (t / 86400 % 365.25 + 10) / 365.25))
    vinkel = math.radians((t % 86400 / 3600 + .5 - 11.2) * 15)
    sh = math.sin(BREDDE) * math.sin(dekl) + math.cos(BREDDE) * math.cos(dekl) * math.cos(vinkel)
    if sh <= .02:
        return 0.0
    ch = (1 - sh * sh) ** .5
    fra_syd = math.copysign(math.acos(max(-1, min(1, (sh * math.sin(BREDDE) - math.sin(dekl)) / (ch * math.cos(BREDDE))))), vinkel)
    direkte = max(0, sh * math.cos(haeldning) + ch * math.sin(haeldning) * math.cos(fra_syd - retning))
    return 1.1 * sky * direkte * .75 ** (.7 / max(sh, .05)) + (.12 + .1 * (1 - sky)) * sh * (1 + math.cos(haeldning)) / 2


def anlaeg(tag, start, dage, fejl=1.0):
    """Timetal for to strenge. `fejl`: strengens andel fra dag 60. Spændingen falder kun lidt i svagt lys."""
    R, X = random.Random(f'{tag}{start}'), {k: {} for k in ('s1_w', 's2_w', 's1_v', 's2_v', 'sol', 'last', 'net', 'bat')}
    flader = [(math.radians(a), math.radians(b)) for a, b in TAGE[tag]]
    for n in range(dage):
        d, vejr = start + timedelta(days=n), R.choice([1, .9, .7, .4, .15, .05])
        for t in range(int(START(d).timestamp()), int(START(d + timedelta(days=1)).timestamp()), 3600):
            sky = max(0, min(1, vejr + R.gauss(0, .15)))
            w = [p * effekt(t, *f, sky) * R.uniform(.98, 1.02) for p, f in zip((6000, 5000), flader)]
            w[0] *= fejl if n >= 60 else 1
            v = {'s1_w': w[0], 's2_w': w[1], 'sol': sum(w), 'last': 500 + R.gauss(0, 50), 'net': 100.0, 'bat': 0.0}
            for s, p, u in (('s1', 6000, 600), ('s2', 5000, 430)):
                g = v[s + '_w'] / p
                v[s + '_v'] = u * max(.3, 1.05 + .045 * math.log(g)) + R.gauss(0, 4) if g > .001 else 8.0
            for k, x in v.items():
                X[k][t] = (x, x - 1, x + 1)
    return X


def regler(X, start, dage):
    data, h = {'dage': {}}, H.Historik()
    for n in range(1, dage):
        i_dag = start + timedelta(days=n)
        i_gaar, nu = i_dag - timedelta(days=1), START(i_dag).replace(hour=8, minute=7)
        data['dage'][i_gaar.isoformat()] = A.doegn(X, START(i_gaar), START(i_dag))
        O.doem(data, h, O.regn(data, h, A.doegn(X, START(i_dag), nu), i_dag, set(X), True, navne={'s1': 'Streng 1', 's2': 'Streng 2'}), nu, True)
    return {x['noegle']: x['perioder'][0][0][:10] for x in h.liste if x['alvor'] == 'advarsel'}


def ai(X, start, dage):
    ud = []
    for n in dage:
        d = start + timedelta(days=n)
        Y = {r: {t: v for t, v in x.items() if t < START(d + timedelta(days=1)).timestamp()} for r, x in X.items()}
        ud += [(n, p, e) for p, e in K.stoerste(Y, d, START) if e.alvor == 'advarsel']
    return ud


def normale():
    for tag, maaned in (('øst/vest', 11), ('syd/vest', 1), ('syd/vest', 3), ('sydøst/sydvest', 11), ('syd/nord', 3), ('syd/nord', 7)):
        start = date(2030, maaned, 1)
        assert not (x := regler(anlaeg(tag, start, 100), start, 100)), (tag, maaned, x)
    for tag, maaned in (('syd/syd', 3), ('syd/syd', 7), ('sydøst/sydvest', 7), ('sydøst/sydvest', 9)):
        start = date(2030, maaned, 1)
        assert not (x := ai(anlaeg(tag, start, 100), start, range(20, 100, 4))), (tag, maaned, x)


def fejlene():
    """Streng 1 giver 30 % mindre fra dag 60: reglen finder den, også når strengene vender forskelligt. Efterkontrollen regner pr. tidsrum og svinger mere på øst/vest."""
    for tag, maaned in (('øst/vest', 3), ('sydøst/sydvest', 5), ('syd/syd', 7)):
        start = date(2030, maaned, 1)
        X = anlaeg(tag, start, 85, .7)
        fandt = regler(X, start, 85)
        assert list(fandt) == ['ov_s1_ydelse'] and abs((date.fromisoformat(fandt['ov_s1_ydelse']) - start).days - 60) <= 3, (tag, fandt)
        assert tag == 'øst/vest' or any(p.rolle == 's1_w' and p.retning == 'lavere' for _, p, _ in ai(X, start, (70, 76))), tag


if __name__ == '__main__':
    dt_util.set_default_time_zone(TA.TZ)
    for f in (normale, fejlene):
        f()
        print('OK:', f.__name__)
