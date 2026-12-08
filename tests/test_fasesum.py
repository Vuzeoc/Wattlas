# 1.1.4 nettets total = summen af faserne (maalekilde.fasesum og krogen i _beregn). Målt på en Deye: i Export First melder grid_power den
# interne strømtang (inverterens egen udveksling), mens de eksterne ved netforbindelsen viser ca. 1,4 kW mindre salg; huset (Deyes load_power)
# viste ca. 0,1 kW i stedet for ca. 1,4 kW. Svigt: en fase ukendt/nan/inf/tekst/sand/mangler, alle tre 0 (ingen strømtænger) eller tydeligt
# mindre køb end totalen = kanalens total (som før), aldrig 0. Kanaler med skønnede/kopierede faser summeres ikke.
import pathlib, sys, types
from datetime import timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import batterisalg as BS, fasevagt as FV, maalekilde as MK, maalinger as MA  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402

NU = dt_util.now()
T = NU.timestamp()
W = {'unit_of_measurement': 'W'}


class Tilstande:
    def __init__(self, d):
        self.d = {e: types.SimpleNamespace(state=str(s), attributes=a, last_changed=NU, last_reported=NU) for e, (s, a) in d.items()}

    def get(self, e):
        return self.d.get(e)


def L(d=None, forrige=None):
    l = Laeser(types.SimpleNamespace(states=Tilstande(d or {})))
    l.nu = lambda: NU
    l.forrige = forrige
    return l


# salget fra batteriet (timemiddel): nettet −8489 (intern), faserne −7108 i alt, huset (inverterens) 87 W
SALG = {'load_w_totalpower': 87, 'grid_out_total_power': -8489, 'battery_output_w_power': 7564, 'battery_soc': 80,
        'external_ct_w_l1': -2400, 'external_ct_w_l2': -2300, 'external_ct_w_l3': -2408}


def beregn(kanal, val, kilde='Deye', d=None, forrige=None):
    MA._mappe = lambda h: kanal
    gl = MK.BEREGN[kanal]
    MK.BEREGN[kanal] = lambda _: (kilde, {'values': dict(val), 'sample_time': T}, True)
    try:
        return MK._beregn(L(d, forrige))
    finally:
        MK.BEREGN[kanal] = gl


# 1) det målte: nettet = faserne, huset rettet med samme forskel, kanalens eget tal ved siden af
k, a, ok = beregn('deye_solarman', SALG)
assert a['values']['grid_out_total_power'] == -7108, ('nettet skal være summen af faserne', a['values'])
assert a['values']['load_w_totalpower'] == 87 + 1381 and a['net_kanal'] == -8489, a
assert {x: a['values'][x] for x in SALG if 'external' in x or x.startswith('battery')} == {x: SALG[x] for x in SALG if 'external' in x or x.startswith('battery')}
print('Deye i Export First: nettet = faserne (−7108), huset 1468 W, kanalens −8489 ved siden af: OK')

# 2) alle kanaler med rigtige fasemålinger ved netforbindelsen summeres; de skønnede/kopierede ikke
for kanal in MK.BEREGN:
    k, a, _ = beregn(kanal, SALG)
    assert (a['values']['grid_out_total_power'] == -7108) is (kanal in MK.FASESUM), kanal
    assert ('net_kanal' in a) is (kanal in MK.FASESUM), kanal
assert MK.FASESUM == {'deye_solarman', 'deye_parallel', 'deye_esphome', 'sunmate', 'huawei', 'huawei_emma', 'sofar', 'solax', 'solis'}
assert set(MK.BEREGN) - MK.FASESUM == {'growatt', 'growatt_sph', 'growatt_spf', 'sonnen'}
print('Summeret: Deye (Solarman, parallel, ESPHome), SunMate, Huawei (+EMMA), Sofar, SolaX, Solis – ikke Growatt, SPH, SPF, Sonnen: OK')

# 3) normal drift (nettet = faserne): intet ændres ud over egenskaben
NORMAL = {**SALG, 'grid_out_total_power': -7108}
k, a, _ = beregn('deye_solarman', NORMAL)
assert a['values'] == {**NORMAL, 'grid_out_total_power': -7108, 'load_w_totalpower': 87} and a['net_kanal'] == -7108, a

# 4) svigt-tabellen: kanalens total (som før), aldrig 0 – og huset uændret
for fejl in ('unknown', 'unavailable', 'nan', 'inf', '-inf', 'x', '', None, True, False, float('nan'), float('inf'), 'MANGLER'):
    for i in (1, 2, 3):
        v = dict(SALG)
        if fejl == 'MANGLER':
            del v[f'external_ct_w_l{i}']
        else:
            v[f'external_ct_w_l{i}'] = fejl
        k, a, _ = beregn('deye_solarman', v)
        assert a['values'] == v and 'net_kanal' not in a, (fejl, i, a)
k, a, _ = beregn('deye_solarman', {**SALG, **{f'external_ct_w_l{i}': 0 for i in (1, 2, 3)}})
assert a['values']['grid_out_total_power'] == -8489 and 'net_kanal' not in a, 'alle tre 0 (ingen strømtænger): totalen'
k, a, _ = beregn('deye_solarman', {**SALG, **{f'external_ct_w_l{i}': '0.0' for i in (1, 2, 3)}})
assert a['values']['grid_out_total_power'] == -8489, 'også som tekst'
for net in ('unknown', None, 'nan'):
    k, a, _ = beregn('deye_solarman', {**SALG, 'grid_out_total_power': net})
    assert a['values']['grid_out_total_power'] == net and 'net_kanal' not in a, net
k, a, _ = beregn('deye_solarman', {**SALG, **{f'external_ct_w_l{i}': 1e308 for i in (1, 2, 3)}})
assert k == 'Deye' and a['values']['grid_out_total_power'] == -8489, 'summen er ikke endelig: totalen'
k, a, _ = beregn('deye_solarman', {}, kilde='Ingen')
assert (k, a['values']) == ('Ingen', {}) and 'net_kanal' not in a
print('Svigt (ukendt, nan, inf, tekst, sand/falsk, None, mangler, alle 0, total ukendt, ingen kilde): kanalens total: OK')

# 5) importloftet får aldrig mere plads end tolerancen: tydeligt mindre køb i faserne (en strømtang mangler?) = totalen
KOEB = {**SALG, 'grid_out_total_power': 6000, 'load_w_totalpower': 3000}
grænse = 6000 - 300 - 600
for s, brugt in ((grænse, True), (grænse - 1, False), (6000, True), (9000, True)):
    v = {**KOEB, 'external_ct_w_l1': s, 'external_ct_w_l2': 0, 'external_ct_w_l3': 0}
    k, a, _ = beregn('deye_solarman', v)
    assert a['values']['grid_out_total_power'] == (s if brugt else 6000), (s, a['values'])
# melder kanalen salg (Deyes interne strømtang i Export First), gælder faserne – også med mere salg end kanalens (en AC-koblet inverter 2 på
# nettets side sælger med), og også når kanalen melder lidt køb, men inden for tolerancen
for net, s in ((-7108, -9500), (-500, -3000), (0, -2000), (100, -210)):
    k, a, _ = beregn('deye_solarman', {**SALG, 'grid_out_total_power': net, 'external_ct_w_l1': s + 4708})
    assert a['values']['grid_out_total_power'] == s and a['net_kanal'] == net, (net, s, a['values'])
print('Tydeligt mindre køb i faserne end kanalens køb (300 W + 10 %): totalen; kanalen sælger: faserne: OK')

# 6) huset: et forbrug ≥ 0 bliver ikke negativt; et negativt (omvendt strømtang) rettes, men klippes ikke (kanalens vagt ser det rå tal)
k, a, _ = beregn('deye_solarman', {**NORMAL, 'grid_out_total_power': -7000, 'load_w_totalpower': 50})
assert a['values']['load_w_totalpower'] == 0, a['values']
k, a, _ = beregn('deye_solarman', {**NORMAL, 'grid_out_total_power': -7000, 'load_w_totalpower': -500})
assert a['values']['load_w_totalpower'] == -608, a['values']
k, a, _ = beregn('deye_solarman', {**SALG, 'load_w_totalpower': 'unknown'})
assert a['values']['grid_out_total_power'] == -7108 and a['values']['load_w_totalpower'] == 'unknown', a['values']
print('Huset: ≥ 0 forbliver ≥ 0, et negativt rettes uden klip, ukendt forbliver ukendt: OK')

# 7) elmåleren som netmåling sammenlignes med det rettede tal, og net_inverter er aldrig den interne (batterisalg._net tager min ved salg)
IMP, EKS = 'sensor.ams_reader_active_import', 'sensor.ams_reader_active_export'
d = {FV.NET_IMPORT: (IMP, {}), FV.NET_EKSPORT: (EKS, {}), IMP: ('0', W), EKS: ('7000', W)}
k, a, _ = beregn('deye_solarman', SALG, d=d)
assert a['netmaaler'] == 'elmåler' and a['values']['grid_out_total_power'] == -7000 and a['net_inverter'] == -7108 and a['net_kanal'] == -8489, a
# fejl i kanalen: ingen kilde, og kanalens gamle tal hænger ikke ved
MA._mappe = lambda h: 'deye_solarman'
gl, MK.BEREGN['deye_solarman'] = MK.BEREGN['deye_solarman'], (lambda _: 1 / 0)
k, a, _ = MK._beregn(L(forrige={'net_kanal': -8489, 'deye_ok': True}))
MK.BEREGN['deye_solarman'] = gl
assert k == 'Ingen' and 'net_kanal' not in a, a
print('Elmåleren mod det rettede tal, net_inverter = faserne, fejl rydder kanalens tal: OK')

# 8) salget og huset fra balancen (batterisalg) følger det rettede net via målesensorerne
k, a, _ = beregn('deye_solarman', SALG)
MS = {'sensor.emhass_maalekilde': ('Deye', {**a, 'sample_time': T})}
for b in MA.SENSORER:
    if b.noegle.startswith('emhass_m_') and b.domaene == 'sensor':
        tilst, _a, ok = b.beregn(L(MS))
        if ok:
            MS[f'sensor.{b.noegle}'] = (tilst, {})
MS['sensor.emhass_solproduktion_samlet'] = ('9', {})
assert str(MS['sensor.emhass_m_grid_out_total_power'][0]) == '-7108' and str(MS['sensor.emhass_m_load_w_totalpower'][0]) == '1468', MS
l = L(MS)
assert BS._eksport_fra_batteri(l) == 7108 - 9 and BS._hus(l, True) == 7564 - 7108 + 9, (BS._eksport_fra_batteri(l), BS._hus(l, True))
print('Målesensorerne, salgets eksport (7099 W) og husets balance (465 W) følger faserne: OK')
