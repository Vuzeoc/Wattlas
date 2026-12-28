# 1.1.5 batteriets ladekurve (ladekurve.py): målingen (kun når batteriet tog tydeligt mindre end bedt, ladestrømmen stod stille, i toppen),
# læringen (90-percentil, faldende opad, gulv, glemsel – kurven kan stige igen), EMHASS-tabellen (SOC ved trinnets start, rækkevidde over
# båndkanterne), den lette hjerne (lader tidligere, når toppen er langsom; ingen/ugyldig kurve = byte for byte som før), forløbet i planlaeg
# (feltet kun med kurve, nyt forsøg uden ved fejl, hvad-hvis med andet batteri, skånsom med egen tabel) og "fuld kl." (reguler.fuld_minutter).
# EMHASS 0.20 i VM'en: wattlas-src/testvm/prov_ladekurve.py. Kør: python tests/test_ladekurve.py
import asyncio, copy, importlib.util, json, pathlib, sys, types
from datetime import datetime, timedelta
from tvillingtest import ny_hass
from custom_components.wattlas import bestilling as BE, emhass as E, indstilling as I, ladekurve as K, plan as PL, reguler as R
from homeassistant.core import SupportsResponse
from homeassistant.util import dt as dt_util

_s = importlib.util.spec_from_file_location('lethjerne_k', pathlib.Path(__file__).parent.parent / 'custom_components/wattlas/lethjerne.py')
LH = importlib.util.module_from_spec(_s); sys.modules['lethjerne_k'] = LH; _s.loader.exec_module(LH)
Z = dt_util.get_default_time_zone
KAP, CL = 30000, 17000
T0 = datetime(2030, 1, 15, 2, 0, tzinfo=Z())
RIGTIGT_UR = dt_util.now


class Lager:  # (indstilling.LAGER: (Store, data) – skrivningen tælles kun)
    n = 0

    def async_delay_save(self, f, s):
        Lager.n += 1


def ur(t):
    dt_util.now, dt_util.utcnow = (lambda tz=None: t.astimezone(tz) if tz else t), (lambda: t.astimezone(dt_util.UTC))


def kurve_data(baand: dict, t=T0, n=12):
    """Lagerets form: {bånd: [[ts, W], …]} – n ens målinger pr. bånd."""
    return {str(b): [[int(t.timestamp()) - 60 * i, w] for i in range(n)] for b, w in baand.items()}


async def maalingen():
    hass = await ny_hass()
    hass.data[I.LAGER] = (Lager(), {})
    S = hass.states.async_set
    nu = [T0]
    base = {'switch.wattlas_netladning': 'on', 'number.wattlas_netladestroem': '150', 'sensor.emhass_m_battery_soc': '92',
            'sensor.emhass_m_battery_voltage': '55', 'sensor.emhass_m_battery_output_w_power': '-4900', 'number.emhass_plan_soc': '99.8'}

    def saet(**aendr):  # (tilstandene stemples med testens ur)
        for e, v in {**base, **{k.replace('__', '.'): v for k, v in aendr.items()}}.items():
            S(e, v, timestamp=nu[0].timestamp())

    def frem():  # (tilstandene er sat "nu": stillestående først efter STABIL_S)
        nu[0] += timedelta(seconds=K.STABIL_S + 1); ur(nu[0])
    ur(T0); saet()
    assert K.maaling(BE.Laeser(hass)) is None, 'lige sat: ladestrømmen står ikke stille endnu'
    frem()
    assert K.maaling(BE.Laeser(hass)) == (90, 4900.0), K.maaling(BE.Laeser(hass))
    S('number.wattlas_netladestroem', '160', timestamp=nu[0].timestamp())
    assert K.maaling(BE.Laeser(hass)) is None, 'ladestrømmen lige ændret (optrapning)'
    frem(); S('switch.wattlas_netladning', 'off', timestamp=nu[0].timestamp()); S('switch.wattlas_netladning', 'on', timestamp=nu[0].timestamp())
    assert K.maaling(BE.Laeser(hass)) is None, 'netladningen lige slået til'
    # det, der ikke er en BMS-grænse: lille forskel (inverterens tab ~5 %), under 15 A, lav SOC, lille bestilling, ukendte tal, spænding uden for
    for navn, a in (('5 % tab', dict(sensor__emhass_m_battery_output_w_power=str(-150 * 55 * .95))),
                    ('20 A mindre, men 87 %', dict(sensor__emhass_m_battery_output_w_power=str(-130 * 55))),
                    ('14 A forskel', dict(number__wattlas_netladestroem='40', sensor__emhass_m_battery_output_w_power=str(-26 * 55))),
                    ('bedt < 1500 W', dict(number__wattlas_netladestroem='25', sensor__emhass_m_battery_output_w_power='-300')),
                    ('netladning fra', dict(switch__wattlas_netladning='off')), ('SOC ukendt', dict(sensor__emhass_m_battery_soc='unknown')),
                    ('effekt utilgængelig', dict(sensor__emhass_m_battery_output_w_power='unavailable')), ('spænding 60 V', dict(sensor__emhass_m_battery_voltage='60')),
                    ('spænding mangler', dict(sensor__emhass_m_battery_voltage='unknown')), ('ladestrøm tekst', dict(number__wattlas_netladestroem='x')),
                    ('SOC over 100', dict(sensor__emhass_m_battery_soc='101')), ('SOC under 0', dict(sensor__emhass_m_battery_soc='-1')),
                    # ved programmets mål (planens mål i hele 5 %) stopper inverteren selv – det er ikke BMS'en (review)
                    ('ved målet 95 %', dict(number__emhass_plan_soc='92', sensor__emhass_m_battery_soc='94', sensor__emhass_m_battery_output_w_power='-600')),
                    ('målet ukendt', dict(number__emhass_plan_soc='unknown'))):
        saet(**a); frem()
        assert K.maaling(BE.Laeser(hass)) is None, navn
        saet(); frem()
        assert K.maaling(BE.Laeser(hass)) == (90, 4900.0), ('tilbage', navn)
    for e in ('switch.wattlas_netladning', 'number.wattlas_netladestroem'):
        hass.states.async_remove(e)
        assert K.maaling(BE.Laeser(hass)) is None, f'{e} mangler'
        saet(); frem()
    saet(number__emhass_plan_soc='92', sensor__emhass_m_battery_soc='93.9'); assert K.maaling(BE.Laeser(hass)) == (90, 4900.0), 'under målet – 1 %'
    # 1.1.6: hele SOC-området (live 9/12: BMS'en tog kun 152 A fra 33 % – 1.1.5 lærte kun fra 85 %, og planen regnede med 14 kW)
    for soc, b in (('5', 0), ('33', 30), ('84.9', 80), ('85', 85), ('89.9', 85), ('95', 95), ('97.9', 95), ('98', 98), ('98.9', 98)):
        saet(sensor__emhass_m_battery_soc=soc); assert K.maaling(BE.Laeser(hass))[0] == b, soc
    # 1.1.10 (live 13/12 02:47): HA viste netladningen "til", men inverteren stod på "fra" (forsinket aflæsning) – batteriet ladede slet ikke,
    # og 0 W blev lært som batteriets grænse ved 20 %. Uden ladning er der ingen måling
    for navn, a in (('live 13/12', dict(number__wattlas_netladestroem='65', sensor__emhass_m_battery_soc='20', sensor__emhass_m_battery_voltage='53',
                                        sensor__emhass_m_battery_output_w_power='10', number__emhass_plan_soc='23.67')),
                    ('aflader', dict(sensor__emhass_m_battery_output_w_power='800')), ('140 W', dict(sensor__emhass_m_battery_output_w_power='-140'))):
        saet(**a); frem()
        assert K.maaling(BE.Laeser(hass)) is None, navn
    saet(sensor__emhass_m_battery_output_w_power='-509'); frem()
    assert K.maaling(BE.Laeser(hass)) == (90, 509.0), 'næsten fuldt: BMS\'ens lille strøm er en måling'
    # grænsen: 150 W er en måling, 149 W er ikke
    for w, godt in ((150, True), (149, False)):
        saet(sensor__emhass_m_battery_output_w_power=str(-w)); frem()
        assert (K.maaling(BE.Laeser(hass)) is not None) is godt, w
    # … og aldrig, mens Wattlas' egen seneste ordre siger noget andet end HA (en ældre læsning; solen kan lade batteriet imens)
    saet(); frem()
    t = nu[0].timestamp()
    for e, v, godt in (('switch.wattlas_netladning', 'off', False), ('switch.wattlas_netladning', 'on', True),
                       ('number.wattlas_netladestroem', 10.0, False), ('number.wattlas_netladestroem', 150.0, True),
                       ('number.wattlas_netladestroem', 151.0, True)):  # (151: to invertere i parallel deler – HA viser 150)
        hass.data['wattlas_ordrer'] = {e: (v, [None], t)}
        assert (K.maaling(BE.Laeser(hass)) is not None) is godt, (e, v)
    hass.data.pop('wattlas_ordrer')
    # læringen: i lageret, højst N pr. bånd, skrivningen sat i gang
    saet()
    for i in range(K.N + 5):
        ur(nu[0] + timedelta(seconds=30 * i))
        K.laer(hass, BE.Laeser(hass))
    d = hass.data[I.LAGER][1][K.NOEGLE]
    assert list(d) == ['90'] and len(d['90']) == K.N and Lager.n >= K.N, (list(d), len(d['90']))
    del hass.data[I.LAGER]
    K.laer(hass, BE.Laeser(hass))  # (uden lageret: intet, ingen fejl)
    await hass.async_stop(force=True)
    print('Målingen: kun stillestående ladestrøm, hele SOC-området, tydeligt mindre end bedt; læringen i lageret: OK')


async def kurven():
    hass = await ny_hass()
    nu = T0.timestamp()
    hass.data[I.LAGER] = (Lager(), {})
    assert K.kurve(hass, nu) == {}, 'intet lært: ingen kurve'
    d = hass.data[I.LAGER][1]
    # 90-percentil: 10 målinger 1000…10000 W → 10000; faldende opad (1.1.10: 95 tog 7000, så 90 kan også); gulv; for få målinger
    M = K.MIN_N
    d[K.NOEGLE] = {'85': [[nu - i, 1000 * (i + 1)] for i in range(10)], '90': [[nu, 6000]] * M, '95': [[nu, 7000]] * M, '98': [[nu, 300]] * M}
    assert K.kurve(hass, nu) == {85: 10000, 90: 7000, 95: 7000, 98: K.GULV_W}, K.kurve(hass, nu)
    # 1.1.10: en falsk "til" varer til Solarmans næste læsning (300 s) – højst 8 målinger efter de 90 s. Det må ikke alene blive en kurve
    d[K.NOEGLE] = {'20': [[nu, 2700]] * ((300 + 30 - K.STABIL_S) // 30)}
    assert K.kurve(hass, nu) == {}, 'ét forsinket aflæst forløb er ikke nok'
    d[K.NOEGLE] = {'20': [[nu, 0]] * 20}
    assert K.kurve(hass, nu) == {}, 'gemte 0 W fra før 1.1.10 bruges ikke – heller ikke mange, og uden højere bånd'
    d[K.NOEGLE] = {'90': [[nu, 6000]] * 9}  # (grænsen er 10: ét forløb kan give 8, og der er én at give af)
    assert K.kurve(hass, nu) == {}, 'for få målinger'
    d[K.NOEGLE] = {'90': [[nu, 6000]] * K.MIN_N}
    assert K.kurve(hass, nu) == {90: 6000, 95: 6000, 98: 6000}, 'båndene over arver (grænsen falder kun opad); under 90: ingen grænse'
    # glemsel: 14 dage gamle målinger tæller ikke – så kan kurven stige igen (planen beder kun om kurven, og "bad om mere" sker ikke igen)
    d[K.NOEGLE] = {'90': [[nu - K.ALDER_S - 1, 3000]] * 10 + [[nu, 6000]] * K.MIN_N}
    assert K.kurve(hass, nu) == {90: 6000, 95: 6000, 98: 6000}, K.kurve(hass, nu)
    assert K.kurve(hass, nu + K.ALDER_S + 1) == {}, 'alle gamle: som før'
    # ødelagt lager: ignoreres
    for skidt in ({'90': 'x'}, {'90': [[1, 2, 3]] * 9, '85': [['a', 'b']] * 9}, 'x', None, {'90': [[nu, None]] * 9}):
        d[K.NOEGLE] = skidt
        assert K.kurve(hass, nu) == {}, skidt
    # læringen glemmer de gamle, når den skriver (også et ødelagt lager)
    for e, v in (('switch.wattlas_netladning', 'on'), ('number.wattlas_netladestroem', '150'), ('sensor.emhass_m_battery_soc', '96'),
                 ('sensor.emhass_m_battery_voltage', '55'), ('sensor.emhass_m_battery_output_w_power', '-2000'), ('number.emhass_plan_soc', '100')):
        hass.states.async_set(e, v, timestamp=nu)
    d[K.NOEGLE] = {'95': [[nu - K.ALDER_S - 5, 1]] * 3 + [[nu, 2100]], '90': 'x'}
    ur(dt_util.utc_from_timestamp(nu + K.STABIL_S + 1))
    K.laer(hass, BE.Laeser(hass))
    assert d[K.NOEGLE]['95'] == [[nu, 2100], [int(nu + K.STABIL_S + 1), 2000]], d[K.NOEGLE]
    await hass.async_stop(force=True)
    print('Kurven: 90-percentil, faldende opad, gulv, mindst 10, glemsel efter 14 dage (kan stige igen), ødelagt lager = ingen: OK')


def tabellen():
    assert K.tabel({}, CL, KAP) == [] and K.tabel({90: 5000}, 0, KAP) == [] and K.tabel({90: 5000}, CL, 0) == []
    k = {90: 5000, 95: 2500, 98: 1200}
    t = K.tabel(k, CL, KAP)
    soc, f = [x[0] for x in t], [x[1] for x in t]
    assert soc == sorted(soc) and f == sorted(f, reverse=True) and all(0 < x < .95 for x in f), t
    # start 80 %: 10 % (3000 Wh) ved fuld kraft (16150 W ind: 0,186 t), 5 % (1500 Wh) ved 5000 W (0,3 t), resten (0,014 t) ved 2500 W = 4535 Wh
    # på ½ t (EMHASS ville ellers lade 80 → 100 % på én halv time, fordi den kun ser SOC ved trinnets start). Brøken er af ladeeffekten (17 kW) –
    # EMHASS 0.20 lader højst brøk × ladeeffekt ind i batteriet (målt i VM'en; fuld kraft = 0,95)
    r = dict((round(a * 100), b) for a, b in t)
    p_ind = CL * .95
    t1 = 3000 / p_ind
    e80 = 3000 + 1500 + 2500 * (0.5 - t1 - 0.3)
    assert abs(r[80] - e80 / (CL * 0.5)) < 0.002, (r[80], e80 / (CL * 0.5))
    assert abs(r[90] - (1500 + 2500 * (0.5 - 1500 / 5000)) / (CL * 0.5)) < 0.002, r[90]
    assert abs(r[98] - 1200 / CL) < 0.002, 'fyldt før trinnet slutter: gennemsnittet over tiden, der lades (ikke en grænse for, at det når 100 %)'
    assert min(soc) > 0.5 and 0.5 not in soc, 'langt under toppen: ingen række'
    # kun et lavt loft (cl under kurven): ingen række
    assert K.tabel({90: 20000}, CL, KAP) == []
    assert LH._brok(t, 0.81) == r[80] == LH._brok(t, 0.80) and LH._brok(t, 0.7999) == r[78] and LH._brok(t, 0.4) == 1.0, 'SOC ≥ rækkens (som EMHASS)'
    for skidt in ([[0.9, 3]], [[0.9, 0.5], [0.8, 0.3]], [['x', 1]], [[1.0, 0.5]], 'x', [[0.9]]):
        assert LH._brok(skidt, 0.95) == 1.0, skidt
    print(f'Tabellen: stigende SOC, faldende brøk, rækkevidde over båndkanterne (start 80 %: {r[80]:.3f}), ugyldig = fuld kraft: OK')


def bestil(koeb, soc=85, slut=15, maks=1.0, last=1500, **k):
    n = len(koeb)
    return dict(prediction_horizon=n, optimization_time_step=30, pv_power_forecast=[0] * n, load_forecast_method='list',
                load_power_forecast=[last] * n, load_cost_forecast=koeb, prod_price_forecast=[0.3] * n, soc_init=soc / 100,
                battery_minimum_state_of_charge=.15, battery_maximum_state_of_charge=maks, soc_final=slut / 100, battery_nominal_energy_capacity=KAP,
                battery_charge_power_max=CL, battery_discharge_power_max=CL, maximum_power_from_grid=CL + 3000, maximum_power_to_grid=CL,
                set_nodischarge_to_grid=True, battery_charge_efficiency=.95, battery_discharge_efficiency=.95, weight_battery_discharge=.25, **k)


def lette_hjerne():
    k = {90: 5000, 95: 2500, 98: 1200}
    t = K.tabel(k, CL, KAP)
    koeb = [1.2, 1.0] + [.5] + [3.0] * 21  # kort billig periode (½ t) – lidt dyrere halve timer før, og et hus, der skal bruge et fuldt batteri
    uden, med = LH.optimer(bestil(koeb, last=3000), 0), LH.optimer(bestil(koeb, last=3000, battery_charge_power_derating=t), 0)
    assert uden == LH.optimer(bestil(koeb, last=3000, battery_charge_power_derating=[]), 0) == LH.optimer(bestil(koeb, last=3000, battery_charge_power_derating=[[0.9, 5]]), 0), \
        'ingen eller ugyldig kurve: byte for byte som før'
    # uden: tømmer batteriet til 75 % og fylder det i den billige halve time (fuld kraft helt op) – med: batteriet kan ikke tage det i toppen,
    # så planen gemmer mere i batteriet før den billige halve time (køber dér i stedet) og fylder kun det, toppen kan nå
    assert -uden['p_batt'][2] > CL * .8 and uden['soc'][2] > 99, ('uden: alt i den billige halve time', uden['p_batt'][:4], uden['soc'][:4])
    assert med['soc'][1] > uden['soc'][1] + 5 and med['soc'][2] > 96, ('med: mere i batteriet før og ved den billige halve time', uden['soc'][:4], med['soc'][:4])
    # hvert trin holder sig under kurven fra trinnets start (som EMHASS) – på hjernens SOC-gitter (trin ca. 1,2 %: SOC afrundes til nærmeste)
    soc0 = 85.0
    for i, pb in enumerate(med['p_batt']):
        fra = soc0 if i == 0 else med['soc'][i - 1]
        assert -pb <= CL * LH._brok(t, (fra - 0.65) / 100) / .95 + 1, (i, fra, pb)  # (brøk × ladeeffekt ind i batteriet)
    # fra 80 % på én halv time: uden kurve 100 %, med kurve kun det, batteriet kan tage
    p = LH.optimer(bestil([.5] + [3.0] * 23, soc=80, last=3000), 0); q = LH.optimer(bestil([.5] + [3.0] * 23, soc=80, last=3000, battery_charge_power_derating=t), 0)
    assert p['soc'][0] > 99 and q['soc'][0] < 97, (p['soc'][0], q['soc'][0])
    # som EMHASS: brøk × ladeeffekt ind i batteriet. Start på et gitterpunkt (66 × 367 Wh = 80,75 %): 0,534 × 17 kW × ½ t = 4539 Wh → 12 trin
    # = 14,7 % (med virkningsgraden én gang til: 11 trin)
    q = LH.optimer(bestil([.5] + [3.0] * 23, soc=80.75, last=3000, battery_charge_power_derating=t), 0)
    assert 95.2 < q['soc'][0] < 95.7, q['soc'][0]
    print(f'Let hjerne: gemmer mere før den billige halve time med langsom top (SOC {uden["soc"][:3]} → {med["soc"][:3]}), uden/ugyldig kurve = som før: OK')


# ---------------- forløbet i planlaeg (den lette hjerne bag wattlas.emhass) ----------------
async def koer(kurve=None, fejl=None, hvadhvis=None, skaansom=None):
    hass = await ny_hass()
    S_ = hass.states.async_set
    fast = RIGTIGT_UR()
    ur(fast)
    if kurve is not None:
        hass.data[I.LAGER] = (Lager(), {K.NOEGLE: kurve_data(kurve, fast)})
    koeb = [1.2, 1.0, .5] + [3.0] * 21
    n = len(koeb)
    BE.prognose = lambda L, s: {'pv': [0] * n, 'koeb': koeb, 'salg': [0.3] * n, 'fejl': [], 'intervaller': n}
    BE.hus = lambda L, p, s, v: {'ok': True, 'liste': [3000] * n, 'fejl': [], 'kwh': n * 1.5, 'kulde_kwh': 0, 'vejr_timer': 0, 'ferie': 0}

    async def saet(hass_, e, v):
        pass
    BE.indstilling.saet = saet
    log = []

    async def emhass(call):
        h, d = call.data['handling'], call.data['data']
        log.append((h, copy.deepcopy(d)))
        if fejl and h == 'naive-mpc-optim' and fejl(d):
            return {'status': 400, 'content': 'Infeasible'}
        return await E._let(hass, h, d)
    hass.services.async_register('wattlas', 'emhass', emhass, supports_response=SupportsResponse.OPTIONAL)
    haendelser, gl = [], {}

    def gemt(ev):
        haendelser.append(copy.deepcopy(dict(ev.data)))
        st, attr, _ = PL.gemt_plan(dict(ev.data), BE.Laeser(hass, gl.get('a')), gl.get('s'))
        gl.update(s=st, a=attr)
        S_('sensor.emhass_gemt_plan', st, attr); S_('binary_sensor.emhass_plan_brugbar', 'on')
    hass.bus.async_listen('emhass_plan_record', gemt)
    S_('binary_sensor.wattlas_konfigureret', 'on'); S_('sensor.emhass_m_battery_soc', '85')
    S_('sensor.emhass_ui_plan_ladegraense_w', str(CL)); S_('sensor.emhass_ui_plan_afladegraense_w', str(CL))
    for k, v in (('reserve', 15), ('maks_soc', 100), ('slut_soc', 15), ('batteri_kwh', KAP / 1000), ('maks_netimport_w', CL + 3000),
                 ('maks_eksport_w', CL), ('slid', .25), ('maks_ladeeffekt_w', CL), ('maks_afladeeffekt_w', CL)):
        S_(f'number.wattlas_{k}', str(v))
    S_('number.wattlas_max_net_kw', '11')  # (1.1.5: den gamle "maks. køb" (kW) læses ikke mere – én importgrænse)
    if skaansom:
        S_(BE.SKAANSOM, str(skaansom))
    await hass.async_block_till_done()
    stop = None
    try:
        await BE.planlaeg(hass, hvadhvis)
    except BE.Stop as e:
        stop = str(e)
    await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log, haendelser, stop, gl.get('a') or {}


async def forloebet():
    prog0, hus0, saet0 = BE.prognose, BE.hus, BE.indstilling.saet
    k = {90: 5000, 95: 2500, 98: 1200}
    try:
        # ingen kurve (intet lager / tomt lager): bestilling og hændelse byte for byte ens og uden feltet
        a, b = await koer(), await koer({})
        rens = lambda r: ([(h, json.dumps(d, sort_keys=True)) for h, d in r[0]], [{x: y for x, y in e.items() if x != 'time'} for e in r[1]], r[2])  # noqa: E731
        assert a[0][0][1]['maximum_power_from_grid'] == CL + 3000, ('én importgrænse', a[0][0][1]['maximum_power_from_grid'])
        assert rens(a) == rens(b) and K.FELT not in a[0][0][1] and 'ladekurve' not in a[1][0] and 'ladekurve' not in a[3] and not a[2], (a[2], a[0][0][0])
        # med kurve: feltet i bestillingen, på hændelsen og den gemte plan; planen lader tidligere end uden
        log, h, stop, gemt_ = await koer(k)
        t = K.tabel(k, CL, KAP)
        assert not stop and log[0][1][K.FELT] == t and h[0]['ladekurve'] == t and gemt_['ladekurve'] == t, (stop, log[0][1].get(K.FELT))
        assert {x: y for x, y in log[0][1].items() if x != K.FELT} == a[0][0][1], 'resten af bestillingen uændret'
        foer = lambda e: e['output']['soc_batt_forecast'][1][1]  # noqa: E731  (SOC, når den billige halve time begynder)
        assert foer(h[0]) > foer(a[1][0]) + 5, (foer(h[0]), foer(a[1][0]))
        # uløselig med kurven / ældre EMHASS afviser feltet: ét nyt forsøg uden – planen som før (aldrig ingen plan)
        log, h, stop, gemt_ = await koer(k, fejl=lambda d: K.FELT in d)
        assert not stop and [K.FELT in d for x, d in log if x == 'naive-mpc-optim'] == [True, False] and 'ladekurve' not in h[0] and 'ladekurve' not in gemt_, log
        assert h[0]['output'] == a[1][0]['output'], 'planen uden kurve'
        # fejler planen også uden: Stop som før (to forsøg i stedet for ét)
        log, h, stop, _ = await koer(k, fejl=lambda d: True)
        assert stop and not h and [x for x, _ in log] == ['naive-mpc-optim'] * 2, (stop, log)
        # hvad-hvis med et andet batteri: intet felt (kurven er dette batteris); med samme batteri: feltet
        log, h, stop, _ = await koer(k, hvadhvis={'reserve': 15, 'slut_soc': 15, 'max_net_kw': 0, 'slid': .25, 'batteri_kwh': 15})
        assert K.FELT not in log[0][1] and log[0][1]['battery_nominal_energy_capacity'] == 15000, log[0][1].keys()
        log, h, stop, _ = await koer(k, hvadhvis={'reserve': 15, 'slut_soc': 15, 'max_net_kw': 0, 'slid': .25, 'batteri_kwh': KAP / 1000})
        assert log[0][1][K.FELT] == t and log[0][1]['publish_prefix'] == 'hh_', log[0][1].keys()
        # skånsom ladning: den bløde beregning har tabellen regnet for den bløde ladeeffekt (ellers nedsat to gange)
        log, h, stop, _ = await koer(k, skaansom=6000)
        bl = [d for x, d in log if x == 'naive-mpc-optim' and d['battery_charge_power_max'] == 6000]
        assert bl and bl[0][K.FELT] == K.tabel(k, 6000, KAP) != t, (bl and bl[0].get(K.FELT))
        log, h, stop, _ = await koer({90: 9000}, skaansom=6000)  # (kurven over den bløde effekt: ingen række → intet felt)
        bl = [d for x, d in log if x == 'naive-mpc-optim' and d['battery_charge_power_max'] == 6000]
        assert not bl or K.FELT not in bl[0], bl
        print('Forløbet: uden kurve byte for byte som før; med kurve lader tidligere og står på den gemte plan; fejl → uden kurve; hvad-hvis/skånsom: OK')
    finally:
        BE.prognose, BE.hus, BE.indstilling.saet = prog0, hus0, saet0
        dt_util.now = RIGTIGT_UR


def fuld_kl():
    k = {90: 5000, 95: 2500, 98: 1200}
    # uden kurve: som før (formlen); med kurve: toppen tager længere
    gl = lambda soc, kap, w: max(100 - soc, 0) * kap / 100 / 0.95 / max(w / 1000, 1) * 60  # noqa: E731
    assert abs(K.minutter({}, 50, 30, 17000) - gl(50, 30, 17000)) < 1e-9 and abs(K.minutter({}, 99, 30, 500) - gl(99, 30, 500)) < 1e-9
    m = K.minutter(k, 85, 30, 17000)
    ventet = 5 * 300 / 0.95 / 17000 * 60 + 5 * 300 / 5000 * 60 + 3 * 300 / 2500 * 60 + 2 * 300 / 1200 * 60
    assert abs(m - ventet) < 1e-6 and m > gl(85, 30, 17000) * 3, (m, ventet)
    assert K.minutter(k, 100, 30, 17000) == 0 and K.minutter(k, -1, 30, 17000) > 0
    print(f'Fuld kl.: uden kurve som før, med kurve 85 → 100 % {m:.0f} min i stedet for {gl(85, 30, 17000):.0f}: OK')


async def fuld_i_reguleringen():
    """reguler.beslut: fuld_minutter (og dermed fuldladningens start) følger kurven – uden kurve præcis formlen (test_reguler: tvillingen)."""
    hass = await ny_hass()
    S = hass.states.async_set
    ur(T0)
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('switch.emhass_har_overtaget', 'on'),
                 ('sensor.emhass_m_battery_soc', '85'), ('number.wattlas_batteri_kwh', '30'), ('number.wattlas_maks_netladeeffekt_w', '17000')):
        S(e, v)
    v0 = R.beslut(BE.Laeser(hass))
    hass.data[I.LAGER] = (Lager(), {K.NOEGLE: kurve_data({90: 5000, 95: 2500, 98: 1200})})
    v1 = R.beslut(BE.Laeser(hass))
    assert abs(v0['fuld_minutter'] - 15 * 300 / 0.95 / 17000 * 60) < 1e-6 and v1['fuld_minutter'] == K.minutter({90: 5000, 95: 2500, 98: 1200}, 85, 30, 17000), (v0['fuld_minutter'], v1['fuld_minutter'])
    await hass.async_stop(force=True)
    dt_util.now = RIGTIGT_UR
    print(f'Reguleringen: fuld_minutter {v0["fuld_minutter"]:.0f} → {v1["fuld_minutter"]:.0f} med kurven: OK')


async def laering_i_reguleringen():
    """reguler.koer lærer hver runde – og en fejl i læringen stopper aldrig reguleringen."""
    hass = await ny_hass()
    kald, gl = [], (K.laer, R.indstilling.saet, R.kontrol.kald)

    async def intet(*a, **k):
        pass
    R.indstilling.saet, R.kontrol.kald = intet, intet
    try:
        K.laer = lambda h, L: kald.append(1)
        assert (await R.koer(hass, {'drift_ok': False})).startswith('Ingen brugbar tidsplan') and kald == [1], kald
        K.laer = lambda h, L: 1 / 0
        assert (await R.koer(hass, {'drift_ok': False})).startswith('Ingen brugbar tidsplan'), 'en fejl i læringen stopper ikke reguleringen'
        from custom_components.wattlas import tidligtsalg as TS  # (1.1.17: det samme for tidligt solsalg)
        afgoer, TS.afgoer = TS.afgoer, lambda h, v: kald.append(2) or 1 / 0
        try:
            assert (await R.koer(hass, {'drift_ok': False})).startswith('Ingen brugbar tidsplan') and kald[-1] == 2, kald
        finally:
            TS.afgoer = afgoer
    finally:
        K.laer, R.indstilling.saet, R.kontrol.kald = gl
    await hass.async_stop(force=True)
    print('Reguleringen lærer hver runde, og en fejl i læringen stopper den ikke: OK')




def hele_omraadet():
    """1.1.6: en grænse midt i SOC-området (live 9/12: 152 A ≈ 8,3 kW fra 33 %): kurven, EMHASS-tabellen og "fuld kl." regner med den."""
    hass = types.SimpleNamespace(data={I.LAGER: (Lager(), {K.NOEGLE: kurve_data({30: 8300})})})
    nu = T0.timestamp()
    k = K.kurve(hass, nu)
    assert k == {b: 8300 for b in K.BAAND if b >= 30}, k
    t = K.tabel(k, CL, KAP)
    r = dict((round(a * 100), b) for a, b in t)
    assert t and min(r) > 0 and LH._brok(t, 0.5) == r[50] < 1.0, ('tabellen skal være gyldig for EMHASS/hjernen (SOC > 0)', t[:3])
    assert abs(r[30] - 8300 / CL) < 0.002 and abs(r[60] - 8300 / CL) < 0.002, (r[30], r[60])
    assert 8300 / CL < r[20] < .95 and 4 in r and 2 not in r, 'start under grænsen: delvis (16 kW × ½ t = 27 % når 30 % fra 4 %); længere under: ingen række'
    t0 = K.tabel({0: 5000}, CL, KAP)  # (grænse helt nede: ingen række ved SOC 0 – EMHASS/hjernen ville forkaste hele tabellen)
    assert t0[0][0] == 0.02 and LH._brok(t0, 0.02) == t0[0][1] < 1.0, t0[:2]
    m = K.minutter(k, 15, 30, 17000)
    assert abs(m - (15 * 300 / 0.95 / 17000 * 60 + 70 * 300 / 8300 * 60)) < 1e-6, m
    print(f'Hele området: grænse fra 30 % i kurve, tabel (fra {min(r)} %) og fuld kl. ({m:.0f} min fra 15 %): OK')


def live_1312():
    """1.1.10: lageret fra det rigtige anlæg 15/12 – 7 målinger på 0 W ved 20 % (netladningen stod kun på "til" i HA) gjorde kurven til
    gulvet (500 W) fra 20 % og op: batteriet nåede 39–43 % i stedet for 99 %."""
    nu = T0.timestamp()
    top = [7940, 7855, 7811, 7619, 7177, 6641, 6365, 5815, 4467, 4269, 3361, 8356, 8359, 8377, 8377, 8383, 8212, 7618, 7506, 7190, 6190, 5408, 3985, 3058, 2581]
    naesten = [2462, 2409, 2313, 2241, 1157, 1143, 533, 521, 996, 600, 588, 576, 532, 509]
    for falsk in (0, 300, 2700):  # (0 = live; 300/2700 W: en falsk måling over grænsen for "lader" – de højere bånd beviser, at batteriet kan mere)
        data = {'20': [falsk] * 7, '30': [8290] * 39, '40': [8290] * 40, '50': [8300] * 40, '60': [8335] * 22, '70': [8358] * 37, '80': [8356] * 13,
                '85': [8355] * 27, '90': top, '95': naesten}
        for n in (7, 20):
            data['20'] = [falsk] * n
            k = K.kurve(types.SimpleNamespace(data={I.LAGER: (Lager(), {K.NOEGLE: {b: [[nu, w] for w in v] for b, v in data.items()}})}), nu)
            assert k.get(20, 99999) >= 8290 and 8290 <= k[30] == k[80] < 8400 and 8200 < k[90] < 8400 and 2000 < k[95] < 2500, (falsk, n, k)
            t = K.tabel(k, CL, KAP)
            assert LH._brok(t, 0.4) > 8200 / CL, (falsk, n, t[:3])
    print(f'Live 13/12: 0–2700 W uden rigtig ladning ændrer ikke kurven (30 %: {k[30]:.0f} W, 95 %: {k[95]:.0f} W): OK')


asyncio.run(maalingen())
live_1312()
hele_omraadet()
asyncio.run(laering_i_reguleringen())
asyncio.run(kurven())
tabellen()
lette_hjerne()
asyncio.run(forloebet())
fuld_kl()
asyncio.run(fuld_i_reguleringen())
