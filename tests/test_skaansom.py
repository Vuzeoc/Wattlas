# 1.1.5 skånsom ladning (bestilling.skaansom): planen regnes en gang til med ladeeffekten = den bløde grænse og bruges kun, når den hårde
# plan lader fra nettet hårdere end grænsen (a), den bløde højst SKAANSOM_KR er dyrere (b), aldrig har mindre i batteriet før en afladning/et
# salg og når samme højeste og slut-SOC (c), og begge er gyldige (d). Alt andet – og enhver fejl i forsøget – giver den hårde plan.
# Planerne regnes af den lette hjerne (den rigtige optimering); EMHASS i VM'en: wattlas-src/testvm/prov_skaansom.py.
# Kør: python tests/test_skaansom.py
import asyncio, copy, importlib.util, json, pathlib, sys
from datetime import datetime
from tvillingtest import ny_hass
from custom_components.wattlas import bestilling as BE, emhass as E, plan as PL
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

_s = importlib.util.spec_from_file_location('lethjerne_t', pathlib.Path(__file__).parent.parent / 'custom_components/wattlas/lethjerne.py')
LH = importlib.util.module_from_spec(_s); sys.modules['lethjerne_t'] = LH; _s.loader.exec_module(LH)
Z = dt_util.get_default_time_zone
KAP, HAARD, BLOED = 30000, 17000, 5000
START = datetime(2030, 1, 15, 0, 0, tzinfo=Z()).timestamp()
RIGTIGT_UR = dt_util.now  # (koer stiller uret; hver kørsel starter fra det rigtige)


def bestil(koeb, salg=None, soc=20, pv=None, last=1000, laast=True, pch=HAARD, slut=15):
    n = len(koeb)
    return dict(prediction_horizon=n, optimization_time_step=30, pv_power_forecast=pv or [0] * n, load_forecast_method='list',
                load_power_forecast=[last] * n, load_cost_forecast=koeb, prod_price_forecast=salg or [0.3] * n, soc_init=soc / 100,
                battery_minimum_state_of_charge=.15, battery_maximum_state_of_charge=.95, soc_final=slut / 100, battery_nominal_energy_capacity=KAP,
                battery_charge_power_max=pch, battery_discharge_power_max=HAARD, maximum_power_from_grid=HAARD, maximum_power_to_grid=HAARD,
                set_nodischarge_to_grid=laast, battery_charge_efficiency=.95, battery_discharge_efficiency=.95, weight_battery_discharge=.25)


def ud(p, start=START):  # den lette hjernes plan i plan_ud-form
    r = lambda k: [[int(start + 1800 * i), v] for i, v in enumerate(p[k])]  # noqa: E731
    return {'p_batt_forecast': r('p_batt'), 'p_grid_forecast': r('p_grid'), 'soc_batt_forecast': r('soc')}


def valg(koeb, salg=None, **kw):
    d = bestil(koeb, salg, **kw)
    H = ud(LH.optimer(d, START))
    S = ud(LH.optimer({**d, 'battery_charge_power_max': BLOED}, START))
    return H, S, BE.skaansom_bandt(H, BLOED), BE.skaansom_grund(H, S, koeb, salg or [0.3] * len(koeb), .25)


def ladet(P):
    return max(-x[1] for x in P['p_batt_forecast'])


def soc(P):
    return [x[1] for x in P['soc_batt_forecast']]


# ---------------- (1) valget på den lette hjernes planer ----------------
# billig kort periode: én billig halv time, så dyrt – fuld kraft fylder batteriet dér; blødt når det ikke → hård (dyrere eller mindre SOC)
H, S, bandt, grund = valg([0.5] + [3.0] * 15)
assert bandt and ladet(H) > BLOED + 50 and grund == 'mindre i batteriet før afladningen kl. 00:30', (ladet(H), grund)
print(f'Kort billig periode: hård ({grund}), hård lader {ladet(H):.0f} W: OK')
# lang billig periode (6 timer, samme pris), så dyrt: blødt fordeler ladningen – mindst samme slut-SOC og SOC før afladningen → blød
H, S, bandt, grund = valg([0.5] * 12 + [3.0] * 12, last=1500)
assert bandt and grund == '' and ladet(S) <= BLOED + 1 and soc(S)[-1] >= soc(H)[-1] - BE.SKAANSOM_SOC, (grund, ladet(S), soc(H)[-1], soc(S)[-1])
assert soc(S)[11] >= soc(H)[11] - BE.SKAANSOM_SOC, 'lige så meget i batteriet, når de dyre timer starter'
print(f'Lang billig periode: blød ({ladet(S):.0f} W i stedet for {ladet(H):.0f} W), slut-SOC {soc(H)[-1]} / {soc(S)[-1]} %: OK')
# kendt grænse: den lette hjernes SOC-gitter følger ladeeffekten, og dens hårde plan lader her lidt mere end nødvendigt (slut 24,6 % mod målet
# 15 %) – den bløde har så "mindre i batteriet" og afvises. Sikker retning: den hårde plan. (EMHASS regner uden gitter: VM-prøven)
H, S, bandt, grund = valg([0.5] * 12 + [3.0] * 12, last=1000)
assert bandt and grund.startswith('mindre i batteriet') and soc(H)[-1] > 15 + 5, (grund, soc(H)[-1])
print(f'Kendt: den lette hjernes gitter (hård slut {soc(H)[-1]} % > målet 15 %) → hård ({grund}): OK')
# salg om morgenen (salg fra batteriet tilladt): billigt om natten, højt salg kl. 06–07. Kort nat: blødt har mindre i batteriet før salget → hård
salg = [0.2] * 12 + [6.0] * 2 + [0.2] * 10
for nat, ventet in ((2, 'hård'), (12, 'lige så fuld')):
    koeb = [0.3] * nat + [3.0] * (24 - nat)
    H, S, bandt, grund = valg(koeb, salg, laast=False)
    salgstrin = [i for i, x in enumerate(H['p_batt_forecast']) if x[1] > 50 and H['p_grid_forecast'][i][1] < -50]
    assert bandt and salgstrin, ('planen sælger om morgenen', salgstrin)
    if ventet == 'hård':
        assert grund == f'mindre i batteriet før afladningen kl. {BE._lokal(START + 1800 * salgstrin[0], "%H:%M")}', grund
    else:  # lang nat: blødt er lige så fuldt før salget. (Den lette hjernes gitter giver 0,6 % forskel efter salget → hård – kendt, sikker retning)
        assert all(soc(S)[i - 1] >= soc(H)[i - 1] - BE.SKAANSOM_SOC for i in salgstrin), (soc(H), soc(S))
        assert not grund or BE._lokal(START + 1800 * salgstrin[-1], "%H:%M") < grund[-5:], grund
    print(f'Salg om morgenen, billig nat {nat / 2:.0f} t: hård lader {ladet(H):.0f} W, før salget {soc(H)[salgstrin[0] - 1]} / '
          f'{soc(S)[salgstrin[0] - 1]} %, valg: {"blød" if not grund else "hård: " + grund}: OK')
# tomt batteri (ved reserven), fuldt batteri, negativ pris
H, S, bandt, grund = valg([0.5] * 12 + [3.0] * 12, soc=15, last=1500)
assert bandt and grund == '', grund
H, S, bandt, grund = valg([0.5] * 12 + [3.0] * 12, soc=95, last=1500)
assert not bandt, 'fuldt batteri: intet at lade – ingen ekstra beregning'
H, S, bandt, grund = valg([-0.5] * 2 + [2.0] * 14, soc=40)
assert bandt and grund, ('negativ pris: fuld kraft betaler sig', grund)
H, S, bandt, grund = valg([0.5] * 12 + [3.0] * 12, pv=[0] * 4 + [12000] * 8 + [0] * 12, last=1500)
print(f'Tomt: blød · fuldt: ikke bundet · negativ pris: hård ({grund}) · sol: bundet={bandt} ({grund or "blød"}): OK')

# (a)–(c) enkeltvis på konstruerede planer (de samme rækker, én ting ændret ad gangen)
T = [int(START + 1800 * i) for i in range(6)]
P = lambda b, g, s: {'p_batt_forecast': [[t, x] for t, x in zip(T, b)], 'p_grid_forecast': [[t, x] for t, x in zip(T, g)],  # noqa: E731
                     'soc_batt_forecast': [[t, x] for t, x in zip(T, s)]}
k6, s6 = [1.0] * 6, [0.3] * 6
Hk = P([-10000, -10000, 0, 2000, 2000, 0], [11000, 11000, 1000, -1000, -1000, 1000], [30, 61.7, 61.7, 55, 48.3, 48.3])
Sk = P([-5000, -5000, -5000, -5000, 2000, 0], [6000, 6000, 6000, 6000, -1000, 1000], [30, 45.8, 55.0, 61.7, 55, 55])
assert BE.skaansom_bandt(Hk, BLOED) and not BE.skaansom_bandt(Hk, 10000) and not BE.skaansom_bandt(Sk, BLOED)
assert not BE.skaansom_bandt(P([-10000] * 6, [-500] * 6, [50] * 6), BLOED), 'kun solen lader hårdt (nettet køber ikke): ikke bundet'
assert BE.skaansom_grund(Hk, Hk, k6, s6, .25) == ''
assert BE.skaansom_grund(Hk, Sk, k6, s6, .25).startswith('mindre i batteriet før afladningen'), 'trin 3 aflader: den hårde har 61,7 ved trinnets start, den bløde 55'
Sk2 = P([-5000, -5000, -10000, 0, 2000, 0], [6000, 6000, 11000, 1000, -1000, 1000], [30, 45.8, 61.7, 61.7, 55, 48.3])
assert BE.skaansom_grund(Hk, Sk2, k6, s6, .25) == '', BE.skaansom_grund(Hk, Sk2, k6, s6, .25)
assert BE.skaansom_grund(Hk, P([-5000, -5000, -10000, 0, 2000, 0], [6000, 6000, 11000, 1000, -1000, 1000], [30, 45.8, 61.0, 61.0, 54.4, 48.3]), k6, s6, .25)
assert BE.skaansom_grund(Hk, P([-5000, -5000, -10000, 0, 2000, 0], [6000, 6000, 11000, 1000, -1000, 1000], [30, 45.8, 61.2, 61.2, 55, 48.3]), k6, s6, .25) == '', 'inden for 0,5'
# (ingen afladning i planen: kun højeste og slut afgør)
Hl = P([-10000, 0, 0, 0, 0, 0], [11000, 1000, 1000, 1000, 1000, 1000], [30, 61.7, 61.7, 61.7, 61.7, 60])
lav = P([-5000, -5000, -2000, 0, 0, 0], [6000, 6000, 3000, 1000, 1000, 1000], [30, 45.8, 55.0, 61.0, 61.0, 60])
assert BE.skaansom_grund(Hl, lav, k6, s6, .25) == 'når ikke samme højeste batteriniveau', BE.skaansom_grund(Hl, lav, k6, s6, .25)
slut = P([-5000, -5000, -10000, 0, 2000, 500], [6000, 6000, 11000, 1000, -1000, 500], [30, 45.8, 61.7, 61.7, 55, 47])
assert BE.skaansom_grund(Hk, slut, k6, s6, .25) == 'mindre i batteriet ved planens slutning'
# blødt køber 5 kWh i trin 2 i stedet for trin 0–1, og trin 3 køber 0,5 kWh i stedet for at aflade (0,4 kr. ved lige priser):
# ekstra = 0,4 + 5 × (pris i trin 2 − 1)
kr = lambda p2: BE.skaansom_grund(Hk, Sk2, [1.0, 1.0, p2, 1.0, 1.0, 1.0], s6, .25)  # noqa: E731
assert kr(3.0) == '10,40 kr. dyrere' and kr(1.1) == '' and kr(1.14) == '1,10 kr. dyrere', (kr(3.0), kr(1.1), kr(1.14))
assert BE.skaansom_grund(Hk, {**Sk2, 'soc_batt_forecast': Sk2['soc_batt_forecast'][:5]}, k6, s6, .25) == 'planerne dækker ikke de samme halve timer'
print('Grundene enkeltvis (bundet, før afladning, højeste, slut, kr., længde): OK')


# ---------------- (2) forløbet i planlaeg: den lette hjerne bag wattlas.emhass, der kan fejle på bestilling ----------------
async def koer(graense, koeb, fejl=None, gange=1, pv=None):
    hass = await ny_hass()
    S_ = hass.states.async_set
    fast = RIGTIGT_UR()
    start = (fast.timestamp() // 1800) * 1800
    ur = [fast]
    dt_util.now, dt_util.utcnow = (lambda tz=None: ur[0].astimezone(tz) if tz else ur[0]), (lambda: ur[0].astimezone(dt_util.UTC))
    n = len(koeb)
    BE.prognose = lambda L, s: {'pv': pv or [0] * n, 'koeb': koeb, 'salg': [0.3] * n, 'fejl': [], 'intervaller': n}
    BE.hus = lambda L, p, s, v: {'ok': True, 'liste': [1500] * n, 'fejl': [], 'kwh': n / 2, 'kulde_kwh': 0, 'vejr_timer': 0, 'ferie': 0}
    skrevet = {}

    async def saet(hass_, e, v):
        skrevet[e] = v
    BE.indstilling.saet = saet
    log = []

    async def emhass(call):
        h, d = call.data['handling'], call.data['data']
        log.append((h, json.dumps(d, sort_keys=True)))
        f = fejl(h, d, ur, start, hass) if fejl else None
        if asyncio.iscoroutine(f):  # (krogene, der udgiver selv: _udgiv er async – 1.1.7)
            f = await f
        if isinstance(f, Exception):
            raise f
        if f is not None:
            return f
        return await E._let(hass, h, d)
    hass.services.async_register('wattlas', 'emhass', emhass, supports_response=SupportsResponse.OPTIONAL)
    haendelser, gl = [], {}

    def gemt(ev):  # den rigtige gemte plan (plan.gemt_plan) tager hændelsen – afviser den planen, ender planlaeg med Stop
        haendelser.append(copy.deepcopy(dict(ev.data)))
        st, attr, _ = PL.gemt_plan(dict(ev.data), BE.Laeser(hass, gl.get('a')), gl.get('s'))
        gl.update(s=st, a=attr)
        S_('sensor.emhass_gemt_plan', st, attr); S_('binary_sensor.emhass_plan_brugbar', 'on')
    hass.bus.async_listen('emhass_plan_record', gemt)
    S_('binary_sensor.wattlas_konfigureret', 'on'); S_('sensor.emhass_m_battery_soc', '20')
    S_('sensor.emhass_ui_plan_ladegraense_w', str(HAARD)); S_('sensor.emhass_ui_plan_afladegraense_w', str(HAARD))
    for k, v in (('reserve', 15), ('maks_soc', 95), ('slut_soc', 15), ('batteri_kwh', KAP / 1000), ('maks_netimport_w', HAARD), ('max_net_kw', 0),
                 ('maks_eksport_w', HAARD), ('slid', .25), ('maks_ladeeffekt_w', HAARD), ('maks_afladeeffekt_w', HAARD)):
        S_(f'number.wattlas_{k}', str(v))
    if graense is not None:
        S_(BE.SKAANSOM, str(graense))
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    reg.async_get_or_create('sensor', 'wattlas', E.UID + 'skaansom_optim_status', suggested_object_id='skaansom_optim_status')  # (fra en tidligere blød plan)
    await hass.async_block_till_done()
    stop = []
    for _ in range(gange):
        try:
            await BE.planlaeg(hass)
        except BE.Stop as e:
            stop.append(str(e))
    await hass.async_block_till_done()
    skrevet['reg_skaansom'] = bool(reg.async_get_entity_id('sensor', 'wattlas', E.UID + 'skaansom_optim_status'))
    hovedplan = BE.plan_ud(BE.Laeser(hass))
    for x in haendelser:  # (den gemte plans egenskab = hændelsens)
        assert (gl['a'] or {}).get('skaansom') == haendelser[-1].get('skaansom') and gl['a']['rows'][0][1] == haendelser[-1]['output']['p_batt_forecast'][0][1], gl
    await hass.async_stop(force=True)
    return log, haendelser, stop, hovedplan, skrevet


async def main():
    ur0, utc0, prog0, hus0, saet0 = dt_util.now, dt_util.utcnow, BE.prognose, BE.hus, BE.indstilling.saet
    lang, kort = [0.5] * 12 + [3.0] * 12, [0.5] + [3.0] * 23
    try:
        # 0 = fra: hvert kald byte for byte og hændelsen som uden indstillingen (ingen nøgle 'skaansom', intet ekstra kald)
        uden, nul = await koer(None, lang), await koer(0, lang)
        rens = lambda r: (r[0], [{k: v for k, v in h.items() if k != 'time'} for h in r[1]], r[2], {k: v for k, v in r[4].items() if k != 'datetime.emhass_plan_tid'})  # noqa: E731
        assert rens(uden) == rens(nul) and len(uden[0]) == 2 and 'skaansom' not in uden[1][0], [(x, y) for x, y in zip(rens(uden), rens(nul)) if x != y]
        assert ladet(uden[1][0]['output']) > BLOED + 50, 'uden: fuld kraft'
        assert not uden[4]['reg_skaansom'] and not nul[4]['reg_skaansom'], 'slået fra: den lette hjernes skaansom_-sensorer væk (1.1.7)'
        print('0 = fra: samme kald byte for byte, samme hændelse, ingen ekstra beregning, skaansom_-sensorerne væk: OK')

        # lang billig periode: blød bruges – fem kald (hård + udgiv, blød + udgiv med præfiks, udgiv igen), den gemte plan og sensorerne = blød
        log, h, stop, hoved, skrevet = await koer(BLOED, lang)
        assert not stop and [x[0] for x in log] == ['naive-mpc-optim', 'publish-data', 'naive-mpc-optim', 'publish-data', 'publish-data'], (stop, log)
        assert json.loads(log[2][1])['battery_charge_power_max'] == BLOED and json.loads(log[3][1])['publish_prefix'] == BE.SKAANSOM_PRE
        assert 'publish_prefix' not in json.loads(log[4][1])
        assert {k: v for k, v in json.loads(log[2][1]).items() if k != 'battery_charge_power_max'} == {k: v for k, v in json.loads(log[0][1]).items() if k != 'battery_charge_power_max'}, 'samme bestilling'
        assert h[0]['skaansom'].startswith('brugt (+') and ladet(h[0]['output']) <= BLOED + 1, (h[0]['skaansom'], ladet(h[0]['output']))
        assert hoved == h[0]['output'] and skrevet['number.emhass_plan_batteri_w'] == h[0]['output']['p_batt_forecast'][0][1], 'sensorerne viser den bløde'
        assert skrevet['reg_skaansom'], 'sat: skaansom_-sensorerne bliver'
        print(f'Lang billig periode gennem planlaeg: {h[0]["skaansom"]}, gemt plan lader højst {ladet(h[0]["output"]):.0f} W: OK')

        # kort billig periode: hård, og afvisningen huskes resten af halvtimen (anden genberegning: ingen blød beregning)
        log, h, stop, hoved, _ = await koer(BLOED, kort, gange=2)
        assert not stop and len(h) == 2 and h[0]['skaansom'].startswith('hård: ') and h[1]['skaansom'] == h[0]['skaansom'], [x.get('skaansom') for x in h]
        assert [x[0] for x in log].count('naive-mpc-optim') == 3 and ladet(h[0]['output']) > BLOED + 50 and hoved == h[1]['output'], log
        print(f'Kort billig periode: {h[0]["skaansom"]}, husket ved næste genberegning (3 beregninger for 2 planer): OK')

        # ikke bundet (grænsen over det, planen lader med): ingen ekstra beregning
        log, h, stop, _, _ = await koer(16000, lang)
        assert not stop and len(log) == 2 and h[0]['skaansom'] == 'ikke nødvendig', (log, h[0].get('skaansom'))
        print('Grænsen bandt ikke: "ikke nødvendig", ingen ekstra beregning: OK')

        # den bløde beregning fejler på alle måder: den hårde plan gemmes, sensorerne viser den hårde, aldrig Stop
        blod = lambda h_, d: h_ == 'naive-mpc-optim' and d.get('battery_charge_power_max') == BLOED  # noqa: E731
        forsoeg = {'400 (uløselig)': lambda h_, d, ur, s, hs: {'status': 400, 'content': 'Infeasible'} if blod(h_, d) else None,
                   'timeout (undtagelse)': lambda h_, d, ur, s, hs: HomeAssistantError('timeout') if blod(h_, d) else None,
                   'udgivelsen fejler': lambda h_, d, ur, s, hs: {'status': 500, 'content': 'x'} if h_ == 'publish-data' and d.get('publish_prefix') else None,
                   'udgivelsen mangler': lambda h_, d, ur, s, hs: {'status': 200, 'content': 'ok'} if h_ == 'publish-data' and d.get('publish_prefix') else None,
                   'genudgivelsen fejler': lambda h_, d, ur, s, hs, n=[0]: ({'status': 500, 'content': 'x'} if h_ == 'publish-data' and not d.get('publish_prefix')
                                                                            and (n.__setitem__(0, n[0] + 1) or n[0]) == 2 else None)}

        async def forældet(h_, d, ur, s, hs):  # sensor.skaansom_* fra en tidligere plan (her: den hårde), og udgivelsen opdaterer dem ikke
            if h_ == 'publish-data' and not d.get('publish_prefix') and not hs.states.get('sensor.skaansom_optim_status'):
                await E._udgiv(hs, hs.data[E.LET], BE.SKAANSOM_PRE, [], 0)
            if blod(h_, d):  # (uret stilles frem til nu: de gamle sensorer er ældre end udgivelsen)
                ur[0] = max(ur[0], dt_util.as_local(dt_util.utc_from_timestamp(__import__('time').time() + 1)))
            return {'status': 200, 'content': 'ok'} if h_ == 'publish-data' and d.get('publish_prefix') else None

        def halvtime(h_, d, ur, s, hs):  # den bløde beregning krydser halvtimeskiftet
            if blod(h_, d):
                ur[0] = dt_util.as_local(dt_util.utc_from_timestamp(s + 1801))
        forsoeg['forældet (gamle sensorer)'] = forældet

        def over_loftet(h_, d, ur, s, hs):  # den bløde plan lader over ladegrænsen i en senere række (første række, pris og SOC uændret)
            if h_ == 'publish-data' and d.get('publish_prefix'):
                hs.data[E.LET]['p_batt'][5] = -(HAARD + 1000)  # (også i genudgivelsen: ellers afviste den anden plan den alligevel)
        forsoeg['blød plan over ladegrænsen senere (kandidat)'] = over_loftet

        async def anden(h_, d, ur, s, hs, n=[0]):  # genudgivelsen udgiver en anden plan end den bløde (fx en anden beregning imens)
            if h_ == 'publish-data' and not d.get('publish_prefix'):
                n[0] += 1
                if n[0] == 2:
                    pl = copy.deepcopy(hs.data[E.LET]); pl['p_batt'][3] += 100; pl['p_grid'][0] += 100
                    await E._udgiv(hs, pl, '', [], 0)
                    return {'status': 200, 'content': 'ok'}
        forsoeg['genudgivelsen er en anden plan'] = anden

        def halvtime_genudgiv(h_, d, ur, s, hs, n=[0]):  # halvtimeskiftet lige før genudgivelsen
            if h_ == 'publish-data' and not d.get('publish_prefix'):
                n[0] += 1
                if n[0] == 2:
                    ur[0] = dt_util.as_local(dt_util.utc_from_timestamp(s + 1801))
        forsoeg['halvtimeskift før genudgivelsen'] = halvtime_genudgiv
        forsoeg['halvtimeskift under den bløde beregning'] = halvtime
        for navn, f in forsoeg.items():
            log, h, stop, hoved, skrevet = await koer(BLOED, lang, f)
            assert skrevet['number.emhass_plan_net_w'] == h[0]['output']['p_grid_forecast'][0][1], (navn, 'tallene fra den gemte plan')
            assert not stop and len(h) == 1 and h[0]['skaansom'].startswith('hård: ') and ladet(h[0]['output']) > BLOED + 50, (navn, stop, h and h[0].get('skaansom'))
            if navn not in ('genudgivelsen er en anden plan', 'halvtimeskift før genudgivelsen'):  # (dér viser sensorerne den anden/bløde
                # plan til næste beregning – den gemte plan, som reguleringen bruger, er den hårde)
                assert hoved == h[0]['output'], (navn, 'sensorerne viser den hårde plan')
            print(f'  blød fejler – {navn}: {h[0]["skaansom"]}: OK')
        print('Fejl i det bløde forsøg giver altid den hårde plan: OK')
    finally:
        dt_util.now, dt_util.utcnow, BE.prognose, BE.hus, BE.indstilling.saet = ur0, utc0, prog0, hus0, saet0


asyncio.run(main())


# ---------------- (2b) EMHASS lukkede en ledig forbindelse (målt i VM'en): ét nyt forsøg – men ikke ved andre fejl, og ikke mere end ét ----------------
async def forbindelse():
    import types
    import aiohttp
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data={'emhass_noegle': 'x', 'emhass_adresse': 'http://emhass:5000'})]
    kald = types.SimpleNamespace(hass=hass, data={'handling': 'publish-data', 'data': {'a': 1, E.HALVE_TIMER: [None, [2]]}})
    sendt = []

    class Svar:
        status = 200
        async def text(self, errors=None): return 'ok'
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

    def session(fejl):
        n = []
        def post(*a, **k):
            n.append(1); sendt[:] = [k['json']]
            if len(n) <= len(fejl):
                raise fejl[len(n) - 1]
            return Svar()
        return types.SimpleNamespace(post=post), n
    ur = E.async_get_clientsession
    try:
        for fejl, ventet, forsoeg in (([], 200, 1), ([aiohttp.ServerDisconnectedError()], 200, 2),
                                      ([aiohttp.ServerDisconnectedError()] * 2, 'fejl', 2), ([TimeoutError()], 'fejl', 1)):
            s, n = session(fejl)
            E.async_get_clientsession = lambda h, s=s: s
            try:
                r = (await E._kald(kald))['status']
            except HomeAssistantError:
                r = 'fejl'
            assert r == ventet and len(n) == forsoeg, (fejl, r, len(n))
            assert E.HALVE_TIMER not in sendt[0] and sendt[0] == {'a': 1}, ('Wattlas\' eget felt sendes ikke til EMHASS', sendt)
    finally:
        E.async_get_clientsession = ur
    await hass.async_stop(force=True)
    print('EMHASS lukkede forbindelsen: ét nyt forsøg (ikke ved timeout, højst ét): OK')


asyncio.run(forbindelse())


# ---------------- (3) genberegning: hver halve time en ny plan fra det, batteriet faktisk har (planen følges) ----------------
def forloeb(koeb, salg, laast, skaansom, last, pv=None, n=24, soc0=20.0):
    """Følger den valgte plans første trin hver halve time (horisonten skrumper ikke: priserne er kendte et døgn frem). Returnerer SOC før
    hvert trin, batteriets effekt og nettets pris."""
    s, socs, eff, kr, bloed = soc0, [], [], 0.0, 0
    for k in range(n):
        kk, ss_ = (koeb * 3)[k:k + 24], (salg * 3)[k:k + 24]
        pvk = ((pv or [0] * len(koeb)) * 3)[k:k + 24]
        d = bestil(kk, ss_, soc=s, pv=pvk, laast=laast, last=last)
        H = ud(LH.optimer(d, START + 1800 * k), START + 1800 * k)
        valgt = H
        if skaansom and BE.skaansom_bandt(H, BLOED):
            S = ud(LH.optimer({**d, 'battery_charge_power_max': BLOED}, START + 1800 * k), START + 1800 * k)
            valgt, bloed = (S, bloed + 1) if BE.skaansom_grund(H, S, kk, ss_, .25) == '' else (H, bloed)
        socs.append(s)
        pb, g = valgt['p_batt_forecast'][0][1], valgt['p_grid_forecast'][0][1]
        eff.append(pb)
        kr += (max(g, 0) * kk[0] - max(-g, 0) * ss_[0] + .25 * max(pb, 0)) / 2000
        s = valgt['soc_batt_forecast'][0][1]
    return socs, eff, kr, bloed


brugt = 0
for navn, koeb, salg, laast, last in (('lang billig nat', [0.5] * 12 + [3.0] * 12, [0.3] * 24, True, 1500),
                                      ('lang billig nat, mindre hus', [0.5] * 12 + [3.0] * 12, [0.3] * 24, True, 1000),
                                      ('kort billig nat', [0.5] * 2 + [3.0] * 22, [0.3] * 24, True, 1500),
                                      ('salg om morgenen', [0.3] * 12 + [3.0] * 12, [0.2] * 12 + [6.0] * 2 + [0.2] * 10, False, 1500),
                                      ('to billige perioder', [0.4] * 6 + [3.0] * 6 + [0.6] * 6 + [3.5] * 6, [0.3] * 24, True, 1500)):
    sh, eh, kh, _ = forloeb(koeb, salg, laast, False, last)
    sb, eb, kb, nb = forloeb(koeb, salg, laast, True, last)
    brugt += nb
    # hvor det hårde forløb aflader/sælger, har det bløde lige så meget i batteriet; prisen højst 1 kr. mere over døgnet. Tolerancen er her ét
    # trin i den lette hjernes SOC-gitter (1,25 %): planerne følger hinanden, og gitteret giver små forskelle i afladningen (målt: 1289 mod
    # 1395 W i samme trin, også når den bløde plan ikke lader anderledes)
    mangler = [(i, sh[i], sb[i]) for i in range(len(sh)) if eh[i] > 50 and sb[i] < sh[i] - 100 / LH.GITTER]
    assert not mangler and kb <= kh + BE.SKAANSOM_KR and min(sb) >= 15 - 1e-6, (navn, mangler, kh, kb)
    print(f'Genberegning hver halve time, {navn}: blød i {nb} af 24 planer, højeste ladning {-min(eh):.0f} → {-min(eb):.0f} W, '
          f'{kh:.2f} → {kb:.2f} kr., aldrig mindre før afladning: OK')
assert brugt > 0, 'den bløde plan blev aldrig valgt – forløbet beviser intet'
print('Skånsom ladning: OK')
