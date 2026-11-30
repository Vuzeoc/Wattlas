# Egenskaber for elbil-laderens beslutning (lader_logik) på tusindvis af tilfældige forløb over tid – reglerne, der aldrig må brydes:
#  1. strømmen er None (rør ikke), 0 eller et helt tal mellem laveste og højeste – og ikke over pladsen, undtagen laveste strøm i højst
#     VENT_FASE_S (lidt plads) eller den sidste strøm i højst VENT_DATA_S (målinger mangler)
#  2. ned straks, op først efter vent_op_s sekunder med plads (ingen spring opad i samme øjeblik som pladsen kom)
#  3. efter et stop ingen ny start inden for hvilepausen (HVILE_S, ved "lad nu" HVILE_NU_S)
#  4. over hovedsikringen: højst laveste strøm, og stop efter VENT_FASE_S
#  5. plads(): ingen fase og ikke importloftet overskrides med den strøm, den giver; ugyldige tal giver None
# Kør: python tests/test_egenskaber_lader.py
import importlib.util, math, pathlib, random, sys
_s = importlib.util.spec_from_file_location('lader_logik', pathlib.Path(__file__).parent.parent / 'custom_components/wattlas/lader_logik.py')
LL = importlib.util.module_from_spec(_s); sys.modules['lader_logik'] = LL; _s.loader.exec_module(LL)  # (mappen må ikke på sys.path)

rnd = random.Random(1203)
u, v = rnd.uniform, rnd.choice
n = {'forløb': 0, 'skridt': 0, 'lader': 0, 'stop': 0, 'genstart_spaerret': 0, 'over_sikring': 0, 'op': 0, 'lidt_plads': 0, 'blind': 0}

# 5: plads()
for _ in range(20000):
    antal = v((1, 3))
    fw, fv = [u(-6000, 12000) for _ in range(3)], [u(212, 248) for _ in range(3)]
    g, imp, loft, egen = v((10, 16, 20, 25, 35)), u(-8000, 20000), v((6000, 11000, 17000)), u(0, 11000)
    p = LL.plads(fw, fv, g, imp, loft, egen, antal)
    if p is None or p <= 0:
        continue
    egen_a, vmax = egen / (antal * max(fv)), max(fv)
    for w, vv in zip(fw, fv):  # laderens egen strøm ligger i målingen: ny fasestrøm = w/v − egen + p
        assert w / vv - egen_a + p <= g + 1e-9, ('fase', w, vv, p, g)
    assert imp - egen + p * antal * vmax <= loft + 1e-6, ('import', imp, egen, p, loft)
for skidt in ([1, 2], [math.nan, 0, 0], [0, 0, math.inf]):
    assert LL.plads(skidt, [230] * 3, 16, 0, 11000, 0, 3) is None
assert LL.plads([0] * 3, [230, 230, 260], 16, 0, 11000, 0, 3) is None and LL.plads([0] * 3, [230] * 3, 0, 0, 11000, 0, 3) is None
assert LL.plads([0] * 3, [230] * 3, 16, 0, 11000, -1, 3) is None and LL.plads([0] * 3, [230] * 3, 16, 0, 11000, 0, 2) is None

# 1–4: forløb over tid
for forløb in range(3000):
    h = LL.Husk()
    t = u(0, 1e6)
    maks, mini = v((16, 32)), v((6, 6, 8))
    vent_op = v((60, 120))
    tilstand, tilsl = v(('lad_nu', 'klar', 'sol', 'lad_nu')), True
    plads_a = u(0, 40)
    sidst, sidst_stop, rum_siden, trang_siden, over_siden, blind_siden = 0, -1e12, None, None, None, None
    for skridt in range(120):
        t += v((5, 10, 10, 30, 60, 90))
        if rnd.random() < .08:
            tilstand = v(LL.TILSTANDE + ('ukendt',))
        if rnd.random() < .05:
            tilsl = v((True, True, False, None))
        if rnd.random() < .3:
            plads_a = v((u(0, 40), u(0, 8), u(5, 7), None, math.nan, math.inf, -5))
        over = rnd.random() < .07
        i = LL.Ind(nu=t, tilstand=tilstand, tilsluttet=tilsl, maks_a=maks, min_a=mini, plads_a=plads_a, over_sikring=over,
                   plan=rnd.random() < .7, noed=rnd.random() < .1, faerdig=rnd.random() < .1, vent_op_s=vent_op, sol_a=u(0, 20),
                   sol_faerdig=rnd.random() < .2)
        gl = h.sat
        a, grund = LL.beslut(i, h)
        rum = plads_a if plads_a is not None and math.isfinite(plads_a) else None
        # sporing (uafhængig af koden): siden hvornår plads/trang/sikring/blind
        blind_siden = None if rum is not None else (t if blind_siden is None else blind_siden)
        over_siden = (t if over_siden is None else over_siden) if over else None
        if a is None:
            assert tilstand not in LL.TILSTANDE[1:] and h.sat == 0, (forløb, skridt, tilstand)
            sidst, rum_siden, trang_siden = 0, None, None
            continue
        assert isinstance(a, int) and (a == 0 or mini <= a <= maks), (forløb, skridt, a, grund)  # 1 (heltal og grænser)
        if a > 0:
            n['lader'] += 1
            if tilsl is False or tilstand in ('stop', 'fra'):
                raise AssertionError((forløb, skridt, 'lader frakoblet eller stoppet', grund))
            if gl == 0:  # 3: start – ikke inden for hvilepausen, og kun med målinger og plads
                hvile = LL.HVILE_NU_S if tilstand == 'lad_nu' else LL.HVILE_S
                assert t - sidst_stop >= hvile, (forløb, skridt, 'start i hvilepausen', t - sidst_stop)
                assert rum is not None and a <= rum and not over, (forløb, skridt, 'start uden plads', a, rum, over)
            elif rum is None:  # 1: målinger mangler – den gamle strøm (højst), i højst VENT_DATA_S
                assert a <= gl and t - blind_siden < LL.VENT_DATA_S, (forløb, skridt, 'blind for længe', a, gl)
                n['blind'] += 1
            elif a > math.floor(rum):  # 1: over pladsen – kun laveste strøm, i højst VENT_FASE_S
                assert a == mini and a <= gl, (forløb, skridt, 'over pladsen', a, rum, gl)
                trang_siden = t if trang_siden is None else trang_siden
                assert t - trang_siden < LL.VENT_FASE_S, (forløb, skridt, 'lidt plads for længe')
                n['lidt_plads'] += 1
            if over:  # 4
                assert a <= mini and t - over_siden < LL.VENT_FASE_S, (forløb, skridt, 'over sikring', a)
                n['over_sikring'] += 1
            if gl > 0 and a > gl:  # 2: op – kun efter vent_op sekunder med plads til mere
                assert rum_siden is not None and t - rum_siden >= vent_op, (forløb, skridt, 'op for hurtigt', gl, a)
                n['op'] += 1
        if gl > 0 and a == 0:
            sidst_stop = t
            n['stop'] += 1
        elif gl == 0 and a == 0 and t - sidst_stop < LL.HVILE_S:
            n['genstart_spaerret'] += 1
        # plads til mere (som koden måler den: ønsket over det satte og ingen trang) – starter tælleren forfra ved hvert brud
        mere = a > 0 and rum is not None and math.floor(min(rum, maks)) > a and not over
        rum_siden = (t if rum_siden is None else rum_siden) if mere else None
        trang_siden = trang_siden if (a > 0 and rum is not None and a > math.floor(rum)) else None
        sidst = a
        n['skridt'] += 1
    n['forløb'] += 1
assert all(x > 50 for x in n.values()), n
print(f'Elbil-laderens egenskaber (grænser, plads, op langsomt/ned straks, hvile, sikring, blinde målinger, plads()): OK ({n})')
