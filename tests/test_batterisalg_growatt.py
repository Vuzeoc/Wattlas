# 1.1.3: salg fra batteriet på Growatt (GEN4, negativ VPP Power) og Growatt SPH (Grid First 1) – eksperimentel, standard fra. Kanalerne har
# ingen arbejdstilstand: valget er kanalens eget (select.wattlas_<k>_salg, mellemled.WORK_MODE), og kanalens styring er den eneste, der skriver
# til inverteren. Reguleringens runde (reguler.koer) kører mod de falske invertere (tests/falsk_growatt.py) med kanalens rigtige styring (løberen).
# Samme vagter som Deye (batterisalg.py): programmerne før valget, brugerens valg husket, nødstoppets plan med kanalens stop, bekræftelse på
# målt eksport (accepteret ≠ udført), straks ud, skygge = ingen kald. Kør: python tests/test_batterisalg_growatt.py [growatt|growatt_sph]
import asyncio
import sys
from datetime import timedelta

from falsk_growatt import PN, koer, ny, program
from custom_components.wattlas import batterisalg as BS, kanalstyring as KS, mellemled as M, reguler as RG
from homeassistant.helpers import issue_registry as ir

KANALER = sys.argv[1:] or ['growatt', 'growatt_sph']
STD_W = 17000


def v_(V, p_batt=3000, p_net=-2800, maal=30, **k):
    per = RG.periode(V.nu.hour)
    return {'drift_ok': True, 'selected': {'mode': 'Frisk', 'valid': True, 'row': [0, p_batt, p_net, maal], 'age': 60}, 'periode': per, 'soc': V.f['soc'],
            'p_batt': p_batt, 'p_net': p_net, 'maal': maal, 'ts': 'ingen', 'ts_soc': 80, 'storm': {'paa': False, 'r': 0, 'lad': False},
            'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'fuld_kraevet': False, 'netladning': False, 'ladeamp': 0, **k}


async def ny_salg(kanal, **f):
    hass, V = await ny(kanal, **f)
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('sensor.emhass_ui_afladegraense_w', STD_W), (BS.INDSTILLING, 'on'), (BS.AKTIV, 'off'), (BS.BRUGERENS, 'unknown'),
                 ('switch.wattlas_netladning', 'off'), ('switch.wattlas_solsalg', 'on'), ('switch.emhass_plan_gyldig', 'on'),
                 ('number.emhass_plan_batteri_w', 0), ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0)):
        V.S(e, x)
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1})
        V.S(f'number.wattlas_program_{i}_power', STD_W, {'min': 0, 'max': 50000, 'step': 10})
    program(V, soc=15, power=STD_W, net=False)
    for i in (1, 2, 3):
        V.S(f'sensor.emhass_m_grid_current_v_l{i}', 230); V.S(f'sensor.emhass_m_external_ct_w_l{i}', 300)
    V.f['soc'] = 60.0
    V.fysik()
    V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    V.log.clear()
    return hass, V


async def runde(hass, V, v=None, s=30, **k):
    await RG.koer(hass, v if v is not None else v_(V, **k))
    await hass.async_block_till_done()
    V.fysik()
    V.frem(s)


def inverter(V, fra=0):
    return [(n, x) for s, n, x in V.log[fra:] if s not in ('gem', 'w')]


def w(V, fra=0):
    return [(n, x) for s, n, x in V.log[fra:] if s == 'w' and n.startswith('wattlas_')]


def issue(hass, n):
    return ir.async_get(hass).async_get_issue('wattlas', n) is not None


def saelger(V):
    return V.tilstand() == 'grid' if V.kanal == 'growatt_sph' else (V.tilstand() == 'vpp' and V.reg['vpp_power'] < 0)


async def kanal_proeve(kanal):
    k = 'sph' if kanal == 'growatt_sph' else 'growatt'
    WM = f'select.wattlas_{k}_salg'
    a = M.work_mode({'kanal': kanal, 'prefix': 'p1'})
    assert a.entitet == WM and (a.salg, a.standard) == ('Sælg', 'Normal') and a.stop.startswith(('select.p1_',)), a
    # ---- ind: programmerne før valget, brugerens valg husket, nødstoppets plan med kanalens stop, så sælger inverteren (målt) ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V)
    ww = w(V)
    i_valg = ww.index((f'wattlas_{k}_salg', 'Sælg'))
    per = RG.periode((V.nu - timedelta(seconds=30)).hour)
    # (1.1.3: planens eksport 2800 + huset 500 = 3300, højst planens afladning 3000 W – raten er batteriets afladning)
    assert ww.index((f'wattlas_program_{per}_power', 3000)) < i_valg, ('programmerne før valget', ww)
    assert ww.index(('wattlas_batterisalg_brugerens', 'Normal')) < i_valg, 'brugerens valg husket før'
    assert any(c[2].get('entity_id') == M.work_mode({'kanal': kanal, 'prefix': V.p}).stop for c in hass.data['wattlas_noedstop'].plan['slip']), \
        ('nødstoppets slip stopper salget', hass.data['wattlas_noedstop'].plan['slip'])
    assert saelger(V) and V.net < -1500, (kanal, 'sælger', V.tilstand(), V.net, V.reg)
    if kanal == 'growatt_sph':
        assert V.reg['grid_first_battery_minimum_soc'] == 30 and V.reg['grid_first_discharge_rate'] == 50, ('stop-SOC = målet, rate 3000/6000 → 50 %', V.reg)
    else:
        assert V.reg['vpp_power'] == -50 and V.reg['vpp_time'] == 10, ('−50 % (3000/6000, trin á 5 %), nedtælling 10 min', V.reg)
    assert abs(-V.net - 2500) < BS.MARGEN_W, ('eksporten = afladningen − huset', V.net)
    await runde(hass, V)
    assert BS._d(hass).get('bekraeftet') and V.st(BS.AKTIV) == 'on', 'bekræftet på målt eksport'
    # programmets SOC er nået hos inverteren selv: den stopper (SPH: stop-SOC; Growatt: kanalen går i gem)
    # ---- ud: planen sælger ikke mere → valget først, så stopper kanalen; bekræftet på målt effekt ----
    n = len(V.log)
    await runde(hass, V, p_batt=500, p_net=0)
    assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal'), ('valget først', w(V, n))
    assert not saelger(V), ('kanalen har stoppet (valget er en udløser)', V.tilstand(), V.reg)
    await runde(hass, V, p_batt=500, p_net=0)  # (bekræftet på målt effekt i næste runde: kanalen stopper efter valget)
    assert V.st(BS.AKTIV) == 'off' and V.st(BS.BRUGERENS) == '', 'ude og givet tilbage'
    # ---- skygge: planen sælger, men intet skrives til inverteren ----
    hass, V = await ny_salg(kanal)
    V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off')
    for _ in range(4):
        await runde(hass, V)
    assert inverter(V) == [] and V.st(WM) == 'Normal', ('skygge: ingen kald', V.log)
    # valget (og flaget) sat i hånden sælger ikke, når Wattlas ikke styrer
    V.S(BS.AKTIV, 'on'); V.S(WM, 'Sælg')
    await koer(hass, V, 30)
    assert inverter(V) == [], ('skygge: kanalen sælger ikke', V.log)
    # … og med Wattlas styrende sælger et valg uden batterisalgets flag heller ikke (review 7/12: ellers med programmernes normale værdier)
    hass, V = await ny_salg(kanal)
    V.S(WM, 'Sælg')
    await koer(hass, V, 30)
    assert not saelger(V), ('valget alene sælger ikke', V.reg)
    # ---- accepteret ≠ udført: inverteren tager imod, men sælger ikke → ud, reparation, nyt forsøg først næste halvtime ----
    hass, V = await ny_salg(kanal, doev=True)
    for _ in range(5):  # (1.1.3: bekræftelsen fejler efter BEKRAEFT_S = 90 s – runden ved 120 s)
        await runde(hass, V)
    assert V.st(WM) == 'Normal' and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND), ('intet salg målt → ud + reparation', V.st(WM), V.st(BS.AKTIV))
    if kanal == 'growatt_sph':
        assert V.reg['grid_first_time_1'] == 'Disabled', V.reg
    else:
        assert V.reg['vpp_power'] >= 0, V.reg
    # ---- straks ud: negativ salgspris, solsalg stoppet ----
    for navn, st in (('pris', {'sensor.emhass_ui_salgspris': -0.1}), ('solsalg', {'binary_sensor.wattlas_solsalg_stoppet': 'on'})):
        hass, V = await ny_salg(kanal)
        await runde(hass, V); await runde(hass, V)
        assert saelger(V), navn
        for e, x in st.items():
            V.S(e, x)
        n = len(V.log)
        await runde(hass, V)
        assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal') and not saelger(V), (navn, 'straks ud', w(V, n), V.reg)
    # ---- 1.1.3 (f): eksportloftet sænket under salget – skruet ned (raten ned straks), ikke stoppet ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V); await runde(hass, V)
    V.S('number.wattlas_maks_eksport_w', 1000)
    for _ in range(3):
        await runde(hass, V)
    assert saelger(V) and V.st(WM) == 'Sælg' and -V.net <= 1000, ('loft: skruet ned, ikke stoppet', V.net, V.reg)
    # ---- nødstoppets plan uden kanalens stop: ingen salg (batterisalg._plan_ok) ----
    hass, V = await ny_salg(kanal)
    ns = hass.data['wattlas_noedstop']

    async def gem_uden(plan):
        ns.plan = {**plan, 'slip': [c for c in plan['slip'] if c[2].get('entity_id') != M.work_mode({'kanal': kanal, 'prefix': V.p}).stop]}
    ns.gem = gem_uden
    for _ in range(3):
        await runde(hass, V)
    assert (f'wattlas_{k}_salg', 'Sælg') not in w(V) and not saelger(V) and issue(hass, BS.IND), ('plan uden stop: intet salg', w(V))
    # ---- stubbens slip har stoppet, så snart salget kan være sat – også før kanalens første salgsskrivning ----
    hass, V = await ny_salg(kanal)
    assert not any(c[2].get('entity_id', '').endswith(('grid_first_time_1', 'vpp_remote_control')) for c in KS.kanal(hass).slip()[0]), 'intet salg: intet stop'
    V.S(BS.AKTIV, 'on')
    kald = KS.kanal(hass).slip()[0]
    assert any(c[2].get('entity_id') == M.work_mode({'kanal': kanal, 'prefix': V.p}).stop for c in kald), ('AKTIV: slip stopper salget', kald)
    # ---- kanalen selv: ved programmets mål sælges der ikke (også hvis valget står på "Sælg") ----
    hass, V = await ny_salg(kanal)
    program(V, soc=60, power=2500)
    V.S(BS.AKTIV, 'on'); V.S(WM, 'Sælg')
    await koer(hass, V, 30)
    assert not saelger(V), ('ved målet: intet salg', V.reg)
    program(V, soc=40)
    await koer(hass, V, 30)
    assert saelger(V), ('over målet: salg', V.reg)
    # ---- genstart midt i salget: ud før noget andet ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V); await runde(hass, V)
    BS._d(hass)['genstart'] = True
    n = len(V.log)
    await runde(hass, V)
    assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal') and not saelger(V), ('genstart: ud først', w(V, n))
    print(f'Batterisalg {kanal}: ind, ud, skygge, accepteret ≠ udført, straks ud, nødstoppets plan, genstart: OK')


async def kun_huset():
    """Planen siger kun "batteriet dækker huset" (intet salg, ingen netladning): ingen fjernstyring – heller ikke lige efter et salg, med salget slået
    til, eller når din maks. afladeeffekt er over inverterens størrelse (16/12: en ejer så −5 % og køb, mens planen dækkede huset)."""
    for aflad in (5000, 10000, 17000):
        for foer in (False, True):
            hass, V = await ny_salg('growatt', pn=10000.0, hus=900.0)
            V.S('number.wattlas_maks_afladeeffekt_w', aflad)
            for _ in range(2 if foer else 0):
                await runde(hass, V, p_batt=3000, p_net=-2100)
            assert saelger(V) == foer, (aflad, foer, V.reg)
            await runde(hass, V, p_batt=900, p_net=0)
            for _ in range(4):
                await runde(hass, V, p_batt=900, p_net=0)
                assert V.tilstand() == 'selv' and V.reg['vpp_remote_control'] == 'Disabled' and abs(V.net) < 50, (aflad, foer, V.tilstand(), V.net, V.reg)
            assert foer or inverter(V) == [], inverter(V)
            await hass.async_stop(force=True)
    print('growatt: planen dækker kun huset – inverteren kører selv, intet købes: OK')


async def umuligt_salg(kanal):
    """1.1.11: programmets effekt er batteriets afladning, og huset tager sin del først. Kan loftet (planens afladning, afladeeffekten, eksportloftet –
    i kanalens trin) ikke bære huset + 600 W, startes der ikke: før gik batteriet i fjernstyring under husets forbrug, og huset købte resten i 2 min
    pr. forsøg. Kan det bære det, sælges der som før."""
    sph = ((PN, 1400, 900, 3000, -1400, False), (PN, 1500, 900, 3000, -1500, False),  # (trin á 10 % = 600 W: 1500 W bliver 1200 W)
           (PN, 1800, 900, 3000, -1800, True), (PN, 10000, 900, 3000, -2100, True))
    vpp = ((10000, 600, 900, 1500, -600, False), (10000, 1400, 900, 3000, -1400, False), (10000, 1500, 900, 3000, -1500, True),
           (10000, 10000, 900, 3000, -2100, True), (17000, 1500, 900, 3000, -1500, False),  # (trin á 5 % = 850 W: 1500 W bliver 850 W)
           (17000, 1700, 900, 3000, -1700, True))
    for aflad, eksport, hus, pb, pn, salg in (sph if kanal == 'growatt_sph' else vpp):
        navn = (kanal, aflad, eksport, hus, pb, pn)
        hass, V = await ny_salg(kanal, hus=float(hus), **({'pn': float(aflad)} if kanal == 'growatt' else {}))
        V.S('number.wattlas_maks_afladeeffekt_w', aflad); V.S('number.wattlas_maks_eksport_w', eksport)
        koebt = 0
        for _ in range(12):
            await runde(hass, V, p_batt=pb, p_net=pn)
            koebt = max(koebt, V.net)
        assert saelger(V) == salg, (navn, V.reg)
        if salg:
            assert BS._d(hass).get('bekraeftet') and V.net < -BS.MARGEN_W, (navn, V.net, V.reg)
        else:
            assert inverter(V) == [] and V.st(BS.AKTIV) == 'off' and not any('batterisalg' in n or n.endswith('_salg') for n, _ in w(V)) \
                and not issue(hass, BS.IND) and not issue(hass, BS.LOFT), (navn, V.log)
            assert koebt <= 50, (navn, 'intet køb', koebt)
        await hass.async_stop(force=True)
    print(kanal + ': et salg, der ikke kan bære huset + 600 W, startes ikke – ellers sælges der som før: OK')


async def main():
    if 'growatt' in KANALER:
        await kun_huset()
    for kanal in KANALER:
        await umuligt_salg(kanal)
    for kanal in KANALER:
        await kanal_proeve(kanal)
    print('Batterisalg Growatt/SPH: alt OK')

if __name__ == '__main__':
    asyncio.run(main())
