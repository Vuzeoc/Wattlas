# 1.1.17: tidligt solsalg (tidligtsalg.py) – solen sælges, mens prisen er høj, og batteriet fyldes af solen senere samme dag. Growatt, SolaX og
# Solis; eksperimentel, standard fra. Reguleringens runde (reguler.koer) og kanalens rigtige styring mod de falske invertere (falsk_growatt,
# falsk_salg). Det, inverteren gør, er antaget efter solax_modbus' kode og Wattlas' egne noter – ikke målt på en rigtig inverter.
# Kør: python tests/test_tidligt_solsalg.py [growatt|solax|solis]
import asyncio
import sys
import types
from datetime import datetime

import falsk_growatt as FG
import falsk_salg as FS
from custom_components.wattlas import lethjerne, plan as PL, reguler as RG, tidligtsalg as T
from homeassistant.util import dt as dt_util

KANALER = sys.argv[1:] or ['growatt', 'solax', 'solis']
F = lambda k: FG if k == 'growatt' else FS  # noqa: E731


def plan_ud(start, b, g):
    return {'p_batt_forecast': [[start + i * 1800, x] for i, x in enumerate(b)], 'p_grid_forecast': [[start + i * 1800, x] for i, x in enumerate(g)]}


def halvtimer():
    start = datetime(2030, 6, 10, 8, 0, tzinfo=dt_util.get_default_time_zone()).timestamp()
    b, g = [0, 0, -4000, -4000, 0, 2000], [-4000, -4000, 0, 0, -4000, 0]
    dyr = [1.0, 1.0, 0.2, 0.2, 0.2, 1.0]
    f = lambda **k: T.halvtimer(plan_ud(k.get('start', start), k.get('b', b), k.get('g', g)), k.get('salg', dyr))  # noqa: E731
    assert f() == [start, start + 1800], f()
    assert f(salg=[0.29, 0.31, 0.2, 0.2, 0.2, 1.0]) == [start + 1800], 'under 10 øre: batteriet først'
    assert f(g=[-4000, -4000, 0, 0, 0, 0]) == [start], 'fra kl. 8:30 rækker solen ikke halvanden gang til resten (heller ikke når elbilen tager den)'
    assert f(b=[0, 0, 0, 0, 0, 2000]) == [], 'solen fylder ikke batteriet senere: ingen grund til at vente'
    assert f(g=[-4000, -4000, 3500, 3500, -4000, 0]) == [], 'lades der senere fra nettet, er det ikke solen, der fylder'
    # … heller ikke, når der er rigeligt med sol til margenen: så er prisen dér købsprisen, ikke salgsprisen
    assert f(b=[0, 0, -4000, 0, 0, 0], g=[-4000, -4000, 3500, -4000, -4000, 0]) == [], 'netladning senere er ikke solens'
    assert f(b=[-1000, 0, -4000, -4000, 0, 2000]) == [start + 1800], 'planen lader selv nu'
    assert f(g=[0, -4000, 0, 0, -4000, 0]) == [start + 1800], 'planen sælger ikke nu'
    # solen i morgen tæller ikke: batteriet skal være fyldt samme dag
    aften = datetime(2030, 6, 10, 23, 0, tzinfo=dt_util.get_default_time_zone()).timestamp()
    assert f(start=aften) == [], f(start=aften)
    # den lette hjerne planlægger det selv (kun udførelsen manglede)
    n = 16
    d = {'prediction_horizon': n, 'optimization_time_step': 30, 'load_forecast_method': 'list', 'pv_power_forecast': [4500] * 12 + [0] * 4,
         'load_power_forecast': [500] * 12 + [2500] * 4, 'load_cost_forecast': [2.5] * n, 'prod_price_forecast': [1.0] * 4 + [0.2] * 12, 'soc_init': 0.2,
         'soc_final': 0.2, 'battery_minimum_state_of_charge': 0.2, 'battery_maximum_state_of_charge': 1.0, 'battery_nominal_energy_capacity': 6000,
         'battery_charge_power_max': 4000, 'battery_discharge_power_max': 4000, 'maximum_power_from_grid': 9000, 'maximum_power_to_grid': 9000,
         'weight_battery_discharge': 0.1, 'set_nodischarge_to_grid': True}
    p = lethjerne.optimer(d, start, 0)
    ts = T.halvtimer(plan_ud(start, p['p_batt'], p['p_grid']), d['prod_price_forecast'])
    assert ts[:4] == [start + i * 1800 for i in range(4)], (ts, p['p_batt'])


async def ny(kanal, **f):
    hass, V = await F(kanal).ny(kanal, **f)
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('sensor.emhass_ui_afladegraense_w', 17000), (T.INDSTILLING, 'on'), (T.AKTIV, 'off'), ('switch.wattlas_batterisalg', 'off'),
                 ('switch.wattlas_batterisalg_aktiv', 'off'), ('text.wattlas_batterisalg_brugerens', ''), ('switch.wattlas_netladning', 'off'),
                 ('switch.wattlas_solsalg', 'on'), ('switch.emhass_plan_gyldig', 'on'), ('number.emhass_plan_batteri_w', 0),
                 ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0), ('binary_sensor.wattlas_pv_maaling_ok', 'on')):
        V.S(e, x)
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1})
        V.S(f'number.wattlas_program_{i}_power', 17000, {'min': 0, 'max': 50000, 'step': 10})
    F(kanal).program(V, soc=15, power=17000, net=False)
    V.f.update(soc=40.0, pv=3000.0, hus=500.0)
    V.fysik()
    V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    V.log.clear()
    return hass, V


async def runde(hass, V, s=30, plan=True, **k):
    slot = (V.nu.timestamp() // 1800) * 1800
    V.S('sensor.emhass_gemt_plan', V.nu.isoformat(), {'schema': 1, 'tidligt_solsalg': [slot] if plan else []})
    V.S('sensor.emhass_m_load_w_totalpower', V.f['hus'])
    v = {'drift_ok': True, 'selected': {'mode': 'Frisk', 'valid': True, 'row': [slot, 0, -2500, 40], 'age': 60}, 'periode': RG.periode(V.nu.hour),
         'soc': V.f['soc'], 'p_batt': 0, 'p_net': -2500, 'maal': 40, 'ts': 'ingen', 'ts_soc': 80, 'storm': {'paa': False, 'r': 0, 'lad': False},
         'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'fuld_kraevet': False, 'netladning': False, 'ladeamp': 0, **k}
    await RG.koer(hass, v)
    await hass.async_block_till_done()
    await F(V.kanal).koer(hass, V)
    V.fysik()
    V.frem(s)


holder = lambda V: -50 < V.batt < (200 if V.kanal == 'growatt' else 50) and V.net < -2000  # noqa: E731 (batteriet stille – en Growatt lader ca. 185 W)
lader = lambda V: V.batt > 2000  # noqa: E731


async def kanal_proeve(kanal):
    til = lambda V: V.st(T.AKTIV)  # noqa: E731
    # slået fra: præcis som før – batteriet lader af solen, og intet sendes til inverteren
    hass, V = await ny(kanal)
    V.S(T.INDSTILLING, 'off')
    for _ in range(4):
        await runde(hass, V)
    assert lader(V) and til(V) == 'off' and not [x for x in V.log if x[0] not in ('gem', 'w')], (kanal, V.batt, V.log)
    # til: solen sælges, batteriet venter – og bliver ved, også over KONTROL_S og flere halve timer
    hass, V = await ny(kanal)
    assert lader(V), 'udgangspunktet: inverteren lader selv af solen'
    await runde(hass, V)
    assert holder(V) and til(V) == 'on', (kanal, V.batt, V.net, til(V))
    for _ in range(130):
        await runde(hass, V)
        assert holder(V), (kanal, V.nu, V.batt, V.net, hass.data[T.DATA])
    # planen slutter: med det samme (skiftet udløser kanalen – ikke først næste minut)
    V.log.clear()
    await runde(hass, V, plan=False)
    assert lader(V) and til(V) == 'off', (kanal, V.batt, til(V))
    hass, V = await ny(kanal)
    await runde(hass, V)
    assert holder(V)
    await T.afgoer(hass, None)
    await hass.async_block_till_done()
    assert lader(V), (kanal, 'flagets skift alene udløser kanalen', V.batt)
    # ingen eksportgrænse slået til i inverteren (solsalgs-kontakten er utilgængelig): solen kan sagtens sælges (VM 27/12)
    hass, V = await ny(kanal)
    V.S('switch.wattlas_solsalg', 'unavailable')
    await runde(hass, V)
    assert holder(V) and til(V) == 'on', (kanal, 'uden eksportgrænse', V.batt, til(V))
    # Home Assistant dør: inverterens egen nedtælling giver batteriet tilbage
    hass, V = await ny(kanal)
    await runde(hass, V)
    assert holder(V)
    V.frem(700); V.frem(1)
    assert lader(V), (kanal, 'nedtællingen', V.batt)
    # reguleringen dør, men kanalens minut kører: flaget er for gammelt efter FRISK_S
    hass, V = await ny(kanal)
    await runde(hass, V)
    for _ in range(3):
        await F(kanal).koer(hass, V); V.frem(60)
    assert til(V) == 'on' and lader(V), (kanal, 'forældet flag', V.batt)
    # hver betingelse for sig: batteriet lader som normalt
    for navn, saet, k in (
            ('tilsidesat', {}, {'ts': 'gem'}), ('storm', {}, {'storm': {'paa': True, 'r': 80, 'lad': False}}), ('elbil', {}, {'elbil': True}),
            ('fuldladning', {}, {'fuld_aktiv': True}), ('fuld hvile', {}, {'fuld_hvile': True}), ('planen lader', {}, {'p_batt': -2000}),
            ('planen sælger ikke', {}, {'p_net': 0}), ('gammel plan', {}, {'selected': {'valid': True, 'row': [0, 0, -2500, 40], 'age': 60}}),
            ('plan over 12 min', {}, {'alder': 721}), ('netladning', {}, {'saelg_net': True}),
            ('pris', {'sensor.emhass_ui_salgspris': 0}, {}), ('ukendt pris', {'sensor.emhass_ui_salgspris': 'unknown'}, {}),
            ('solsalg fra', {'switch.wattlas_solsalg': 'off'}, {}), ('solsalg stoppet', {'binary_sensor.wattlas_solsalg_stoppet': 'on'}, {}),
            ('regel', {'sensor.wattlas_aktiv_regel': 'solsalg_stop'}, {}), ('reserven', {'number.wattlas_reserve': 40}, {}),
            ('solmåling', {'binary_sensor.wattlas_pv_maaling_ok': 'off'}, {}), ('skygge', {'switch.wattlas_skygge': 'on'}, {}),
            ('styring fra', {'switch.emhass_styring_aktiv': 'off'}, {}), ('eksportloft', {'number.wattlas_maks_eksport_w': 2500}, {}),
            ('eksportloft ukendt', {'number.wattlas_maks_eksport_w': 'unknown'}, {}),
            ('sælger fra batteriet', {'switch.wattlas_batterisalg_aktiv': 'on'}, {}), ('driften er ikke ok', {}, {'drift_ok': False}),
            ('har ikke overtaget', {'switch.emhass_har_overtaget': 'off'}, {}), ('nødstop', {}, {'noedstop': True}), ('fuldt batteri', {}, {'soc': 99}),
            ('ukendt reserve', {'number.wattlas_reserve': 'unknown'}, {}), ('ukendt forbrug', {'hus': 'unknown'}, {}), ('umuligt forbrug', {'hus': 'nan'}, {})):
        hass, V = await ny(kanal)
        saet, k = dict(saet), dict(k)
        hus, hass.data['wattlas_noedstop'].doed = saet.pop('hus', 500), k.pop('noedstop', False)
        for e, x in saet.items():
            V.S(e, x)
        L = T.Laeser(hass)
        slot = (V.nu.timestamp() // 1800) * 1800
        V.S('sensor.emhass_gemt_plan', V.nu.isoformat(), {'schema': 1, 'tidligt_solsalg': [slot]}); V.S('sensor.emhass_m_load_w_totalpower', hus)
        v = {'drift_ok': True, 'selected': {'valid': True, 'row': [slot, 0, -2500, 40], 'age': k.pop('alder', 60)}, 'soc': 40, 'p_batt': 0, 'p_net': -2500, 'ts': 'ingen',
             'storm': {'paa': False}, 'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'netladning': k.pop('saelg_net', False), **k}
        await T.afgoer(hass, v)
        assert til(V) == 'off' and not T.aktiv(hass), (kanal, navn, T.grund(L, v))
    hass, V = await ny(kanal)  # (og uden nogen af dem: til – ellers beviser listen intet)
    await runde(hass, V)
    assert T.aktiv(hass)
    await T.afgoer(hass, None)  # (reguleringen stopper ved sine første betingelser)
    assert til(V) == 'off' and not T.aktiv(hass)
    # ordren tages, men solen lader batteriet alligevel: opgives inden for 5 min; tre gange i træk → et døgns fri
    hass, V = await ny(kanal, ulydig=True)
    V.f['ulydig'] = True
    for _ in range(9):
        await runde(hass, V)
    assert til(V) == 'off' and hass.data[T.DATA]['fejl'] == 1, (kanal, hass.data[T.DATA])
    for _ in range(130):
        await runde(hass, V)
    assert til(V) == 'off' and hass.data[T.DATA]['laast_til'] > V.nu.timestamp() + 72000, (kanal, hass.data[T.DATA])
    # inverteren lukker ned for solen, når batteriet holdes stille: batteriet får den igen (overskuddet kan ikke ses, så længe den er lukket)
    hass, V = await ny(kanal)
    V.f['lukker'] = True
    await runde(hass, V)
    for _ in range(10):
        await runde(hass, V)
    assert til(V) == 'off' and lader(V), (kanal, 'lukket ned', V.batt, hass.data[T.DATA])
    # batteriet aflader i stedet for at stå stille: opgives også
    hass, V = await ny(kanal)
    V.f['aflader'] = True
    for _ in range(9):
        await runde(hass, V)
    assert til(V) == 'off' and hass.data[T.DATA]['fejl'] == 1 and lader(V), (kanal, 'aflader', V.batt, hass.data[T.DATA])
    # indstillingen fra og til starter forfra
    V.f['aflader'] = False
    V.S(T.INDSTILLING, 'off'); await runde(hass, V); V.S(T.INDSTILLING, 'on'); await runde(hass, V)
    assert til(V) == 'on', (kanal, 'forfra', hass.data[T.DATA])
    # en grå morgen uden overskud er ikke en fejl
    hass, V = await ny(kanal)
    V.f['pv'] = 300.0
    V.fysik()
    for _ in range(150):
        await runde(hass, V)
    assert til(V) == 'off' and not hass.data[T.DATA].get('fejl') and not hass.data[T.DATA].get('laast_til'), (kanal, 'grå', hass.data[T.DATA])
    # huset bruger solen et stykke tid, også hen over et halvtimeskift (ovn, varmepumpe): heller ikke en fejl, og holdet fortsætter bagefter
    hass, V = await ny(kanal)
    for hus in (500.0,) * 10 + (2900.0,) * 20 + (4500.0,) * 60 + (500.0,) * 20:
        V.f['hus'] = hus
        await runde(hass, V)
    assert til(V) == 'on' and holder(V) and not hass.data[T.DATA].get('laast_til'), (kanal, 'stort forbrug', V.batt, V.net, hass.data[T.DATA])
    # solen falder (en sky): det samme
    hass, V = await ny(kanal)
    await runde(hass, V)
    V.f['pv'] = 900.0
    for _ in range(8):
        await runde(hass, V)
    assert til(V) == 'off', (kanal, 'solen faldt', hass.data[T.DATA])


async def bestillingen(til, kanal='solax', husok=True, braek=False):
    """Den rigtige vej: bestilling.planlaeg med den lette hjerne og den rigtige gemte plan (mønster: test_skaansom.koer)."""
    from homeassistant.core import SupportsResponse
    from tvillingtest import ny_hass
    from custom_components.wattlas import bestilling as BE, emhass as E
    hass = await ny_hass()
    S = hass.states.async_set
    ur = datetime(2026, 6, 10, 8, 0, tzinfo=dt_util.get_default_time_zone())  # (i fortiden: sensorernes egne tidsstempler er de ægte)
    dt_util.now, dt_util.utcnow = (lambda tz=None: ur.astimezone(tz) if tz else ur), (lambda: ur.astimezone(dt_util.UTC))
    n, start = 24, ur.timestamp()
    pv, salg = [4500] * 14 + [0] * 10, [1.0] * 4 + [0.2] * 20
    gl = BE.prognose, BE.hus, BE.indstilling.saet, T.indstilling.kanal_mappe, T.halvtimer
    BE.prognose = lambda L, s: {'pv': pv, 'koeb': [2.5] * n, 'salg': salg, 'fejl': [], 'intervaller': n}
    BE.hus = lambda L, p, s, v: {'ok': husok, 'liste': [500] * 14 + [1500] * 10, 'fejl': [], 'kwh': 8, 'kulde_kwh': 0, 'vejr_timer': 0, 'ferie': 0}
    T.indstilling.kanal_mappe = lambda h: kanal

    async def saet(*a):
        pass
    BE.indstilling.saet = saet
    if braek:
        T.halvtimer = lambda *a: 1 / 0

    async def emhass(call):
        return await E._let(hass, call.data['handling'], call.data['data'])
    hass.services.async_register('wattlas', 'emhass', emhass, supports_response=SupportsResponse.OPTIONAL)
    ud = {}

    def gemt(ev):
        st, attr, _ = PL.gemt_plan(dict(ev.data), BE.Laeser(hass, None), None)
        ud.update(st=st, attr=attr)
        S('sensor.emhass_gemt_plan', st, attr); S('binary_sensor.emhass_plan_brugbar', 'on')
    hass.bus.async_listen('emhass_plan_record', gemt)
    S('binary_sensor.wattlas_konfigureret', 'on'); S('sensor.emhass_m_battery_soc', '20'); S(T.INDSTILLING, til)
    S('sensor.emhass_ui_plan_ladegraense_w', '4000'); S('sensor.emhass_ui_plan_afladegraense_w', '4000')
    for k, v in (('reserve', 15), ('maks_soc', 95), ('slut_soc', 15), ('batteri_kwh', 8), ('maks_netimport_w', 9000), ('max_net_kw', 0),
                 ('maks_eksport_w', 9000), ('slid', .1), ('maks_ladeeffekt_w', 4000), ('maks_afladeeffekt_w', 4000)):
        S(f'number.wattlas_{k}', str(v))
    try:
        await BE.planlaeg(hass)
        await hass.async_block_till_done()
    finally:
        BE.prognose, BE.hus, BE.indstilling.saet, T.indstilling.kanal_mappe, T.halvtimer = gl
        await hass.async_stop(force=True)
    assert len(ud['attr']['rows']) == n, ud
    return ud['attr'].get('tidligt_solsalg'), start, ud['attr']['rows']


async def planen():
    ts, start, rows = await bestillingen('on')
    assert ts == [start + i * 1800 for i in range(4)], (ts, rows)
    assert all(t in [r[0] for r in rows] for t in ts), 'samme tidsstempler som planens rækker (reguleringen slår op i dem)'
    assert (await bestillingen('off'))[0] is None and (await bestillingen('on', kanal='deye_esphome'))[0] is None
    assert (await bestillingen('on', husok=False))[0] == [] and (await bestillingen('on', braek=True))[0] == [], 'planen gemmes stadig'


async def solax_varighed():
    """Din egen varighed (op til 8 timer) må ikke blive på ordren: så sendte SolaX batteriet ud, når solen falder, og HA er død."""
    E = 'number.{}_remotecontrol_duration_mode_1_8'
    hass, V = await ny('solax')
    e = E.format(V.p)
    V.reg[e] = 28800; V.vis()
    await runde(hass, V)
    assert holder(V) and float(V.reg[e]) == 20, V.reg[e]
    hass, V = await ny('solax')
    V.reg.pop(e); hass.states.async_remove(e)
    await runde(hass, V)
    assert lader(V) and not [x for x in V.log if 'remotecontrol' in str(x[1])], ('uden varigheden: ingen ordre', V.log)


async def varmtvand():
    """Varmt vand må ikke tage den sol, der sælges dyrt nu."""
    from custom_components.wattlas import varmtvand as VV
    hass, V = await ny('solax')
    V.S(VV.BILLIGST, 'fra'); V.S(VV.SOL_W, 1500); V.S(VV.NET, -2500)
    assert VV.krav(T.Laeser(hass), -2500.0)
    VV.sol_spor(hass)
    assert VV.SOL_START in hass.data
    await runde(hass, V)
    assert T.aktiv(hass) and not VV.krav(T.Laeser(hass), -2500.0)
    VV.sol_spor(hass)
    assert VV.SOL_START not in hass.data


async def andre():
    T.ladestroem.entitet = lambda h: None  # (Deye: test_tidligt_deye)
    for kanal in ('deye_parallel', 'deye_esphome', 'sunmate', 'sofar', 'growatt_sph', 'huawei', 'sonnen', 'spf', None):
        T.indstilling.kanal_mappe = lambda h, k=kanal: k
        assert not T.kan(None), kanal
    # planens halve timer følger med den gemte plan – og kun, når bestillingen sender dem
    L = types.SimpleNamespace(forrige=None, st=lambda e: '20000', attr=lambda *a: None, nu=dt_util.now, hass=None)
    PL._eksportloft = lambda L, std: 20000
    start = (dt_util.now().timestamp() // 1800) * 1800
    ud = {**plan_ud(start, [0] * 4, [0] * 4), 'soc_batt_forecast': [[start + i * 1800, 50] for i in range(4)]}
    d = {'time': dt_util.now().isoformat(), 'input': {'start_ts': start}, 'output': ud}
    assert PL.gemt_plan({**d, 'tidligt_solsalg': [start]}, L, None)[1]['tidligt_solsalg'] == [start]
    assert 'tidligt_solsalg' not in PL.gemt_plan(d, L, None)[1]


async def main():
    nu, utc = dt_util.now, dt_util.utcnow
    halvtimer()
    for k in KANALER:
        await kanal_proeve(k)
        print(k, 'ok')
    if 'solax' in KANALER:
        await solax_varighed()
        await varmtvand()
    dt_util.now = nu
    await planen()
    dt_util.now, dt_util.utcnow = nu, utc
    await andre()
    print('tidligt solsalg: ok')

asyncio.run(main())
