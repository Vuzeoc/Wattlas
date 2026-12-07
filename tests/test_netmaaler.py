# Elmåleren som netmåling (1.1.2, eksperimentel – fx en AMS-læser/Pow-K på Kamstrup eller Aidon): maalekilde.netmaaler og krogen i _beregn.
# Kun nettet skiftes; ukendt, gammel, ikke et tal ≥ 0, ukendt enhed eller tydeligt mindre køb end inverteren = inverterens egen måling.
# Slået fra (intet valgt) = præcis som før, uden ny egenskab. Fejlen meldes af emhass_ui_elmaaler_fejl ("ukendt" er normalt).
import pathlib, sys, types
from datetime import timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import config_flow as CF, fasevagt as FV, hjaelpere as HJ, maalekilde as MK, maalinger as MA  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402

NU = dt_util.now()
T = NU.timestamp()
W, KW = {'unit_of_measurement': 'W'}, {'unit_of_measurement': 'kW'}
IMP, EKS = 'sensor.ams_reader_active_import', 'sensor.ams_reader_active_export'


class Tilstande:
    def __init__(self, d):
        self.d = {}
        for e, v in d.items():
            s, a, alder = (v + ({}, 0)[len(v) - 1:])[:3] if isinstance(v, tuple) else (v, {}, 0)
            t = NU - timedelta(seconds=alder)
            self.d[e] = types.SimpleNamespace(state=str(s), attributes=a, last_changed=t, last_reported=t)

    def get(self, e):
        return self.d.get(e)


def L(d, forrige=None):
    l = Laeser(types.SimpleNamespace(states=Tilstande(d)))
    l.nu = lambda: NU
    l.forrige = forrige
    return l


def m(imp=None, eks=None, **ekstra):
    """imp/eks: (tilstand, egenskaber[, alder s]) – None = ikke valgt."""
    d = dict(ekstra)
    if imp is not None:
        d[FV.NET_IMPORT], d[IMP] = IMP, imp
    if eks is not None:
        d[FV.NET_EKSPORT], d[EKS] = EKS, eks
    return L(d)


def nm(l, inv):
    return MK.netmaaler(l, T, inv)


# køb, salg og enheder
assert nm(m(('1500', W)), 1400) == (1500, 'elmåler')                                     # køb uden salgs-sensor: køb = net
assert nm(m(('1.5', KW)), 1400) == (1500, 'elmåler')                                     # kW
assert nm(m(('0', W), ('2000', W)), -1950) == (-2000, 'elmåler')                         # salg
assert nm(m(('0', W), ('0', W)), 20) == (0, 'elmåler')                                   # begge 0 (inverteren holder 0)
assert nm(m(('0', W)), 0) == (None, 'ukendt')                                            # køb 0, salget ukendt (AKA før første salg)
assert nm(m(('0', W), ('unavailable', W)), 0) == (None, 'ukendt')                        # salgs-sensoren udløbet: ukendt, ikke fejl
assert nm(m(('800', W), ('unavailable', W)), 700) == (800, 'elmåler')                    # køb > 0: salget behøves ikke
assert nm(m(('2500', W)), 0) == (2500, 'elmåler')                                        # mere køb end inverteren (forbrug uden for strømtangen)
# friskhed på ændring – parret: køb står på 0 i timevis, mens der sælges
assert nm(m(('1500', W, 91)), 1500) == (None, 'fejl')                                    # frosset
assert nm(m(('1500', W, 89)), 1500) == (1500, 'elmåler')
assert nm(m(('0', W, 3600), ('2000', W, 5)), -2000) == (-2000, 'elmåler')                # køb gammel, salg frisk
assert nm(m(('0', W, 3600), ('2000', W, 95)), -2000) == (None, 'fejl')                   # begge gamle
assert nm(m(('0', W, 3600)), 600) == (None, 'ukendt')                                    # køb 0 i en time uden salg: ukendt, ingen besked (VM 7/12)
assert nm(m(('0', W, 3600), ('0', W, 3600)), 30) == (None, 'ukendt')                     # 0 og 0 uden ændring: ukendt
assert nm(m(('0', W, 3600), ('50', W, 3600)), -50) == (None, 'fejl')                     # et salg, der står stille: fejl
assert nm(m(('0', W, 3600), ('0', W, 5)), 30) == (0, 'elmåler')                          # 0 og 0: et nyt salgstal holder parret frisk
# review 7/12: hvert ben over 0 for sig – et hængende emne holdes ikke "frisk" af det andet ben
assert nm(m(('1500', W, 200), ('0', W, 5)), 1500) == (None, 'fejl')                      # køb frosset, salget lige gået til 0
assert nm(m(('1500', W, 5), ('300', W, 200)), 1500) == (None, 'fejl')                    # salg frosset på 300 (gav 300 W mere importplads)
assert nm(m(('1500', W, 5), ('300', W, 5)), 1200) == (1200, 'elmåler')                   # en måler, der ikke udligner faserne: begge friske
# ikke brugbar: fejl (inverterens tal)
for daarlig in (('unknown', W), ('unavailable', W), ('', W), ('x', W), ('nan', W), ('inf', W), ('True', W), ('-5', W),
                ('1500', {'unit_of_measurement': 'A'}), ('1500', {}), ('1500', {'unit_of_measurement': 'mW'})):
    assert nm(m(daarlig), 1000) == (None, 'fejl'), daarlig
assert nm(L({FV.NET_IMPORT: 'sensor.findes_ikke'}), 1000) == (None, 'fejl')
assert nm(m(('0', W), ('-100', W)), 0) == (None, 'ukendt')                               # et negativt salg er ikke brugbart
# uenig med inverteren: viser elmåleren tydeligt mindre køb, gælder inverterens (det forsigtige) – byttet om, eller forkert valgt
assert nm(m(('0', W), ('2000', W)), 2000) == (None, 'fejl')                              # køb og salg byttet om
assert nm(m(('750', W)), 1000) == (750, 'elmåler')                                       # inden for 300 W + 10 %
assert nm(m(('650', W)), 1000) == (650, 'elmåler')                                       # 10 % af inverterens tal tæller med
assert nm(m(('590', W)), 1000) == (None, 'fejl')                                         # under 1000 − 300 − 100
assert nm(m(('0', W), ('2700', W)), -2500) == (-2700, 'elmåler')                         # salg: lidt mere end inverteren
assert nm(m(('0', W), ('3100', W)), -2500) == (None, 'fejl')                             # tydeligt mere salg end inverteren (> 300 + 250)
print('netmaaler (køb, salg, enheder, friskhed, ubrugelige tal, uenighed): OK')

# krogen i _beregn: kun nettet skiftes; fra = præcis som før
VAL = {'load_w_totalpower': 1200, 'grid_out_total_power': 1000, 'external_ct_w_l1': 333}
MA._mappe = lambda h: 'test'


def beregn(l, kilde='Deye', val=VAL):
    MK.BEREGN['test'] = lambda _: (kilde, {'values': dict(val), 'sample_time': T}, True)
    return MK._beregn(l)


k, a, ok = beregn(L({}))
assert (k, a, ok) == ('Deye', {'values': VAL, 'sample_time': T}, True), a                # intet valgt: ingen ny egenskab
k, a, _ = beregn(m(('1100', W)))
assert a['values'] == {**VAL, 'grid_out_total_power': 1100} and a['netmaaler'] == 'elmåler', a
k, a, _ = beregn(m(('0', W)))
assert a['values'] == VAL and a['netmaaler'] == 'ukendt', a
k, a, _ = beregn(m(('0', W), ('900', W)))
assert a['values'] == VAL and a['netmaaler'] == 'fejl', a                                # salg 900 mod køb 1000: inverterens
k, a, _ = beregn(m(('1100', W)), kilde='Ingen', val={})
assert k == 'Ingen' and 'netmaaler' not in a and a['values'] == {}                        # ingen kilde: elmåleren alene giver ingen
k, a, _ = beregn(m(('1100.4', W)))
assert a['values']['grid_out_total_power'] == 1100 and a['values']['load_w_totalpower'] == 1200 and a['values']['external_ct_w_l1'] == 333
# fejl i kanalen: ingen kilde, og en gammel elmåler-status hænger ikke ved (ellers en falsk besked)
MK.BEREGN['test'] = lambda _: 1 / 0
k, a, _ = MK._beregn(L({FV.NET_IMPORT: IMP}, forrige={'netmaaler': 'fejl', 'deye_ok': True}))
assert k == 'Ingen' and 'netmaaler' not in a, a
del MK.BEREGN['test']
print('_beregn (kun nettet, fra = uændret, ingen kilde, fejl): OK')

# beskeden: emhass_ui_elmaaler_fejl
B = {b.noegle: b for b in FV.SENSORER}
F = B['emhass_ui_elmaaler_fejl']
fejl = lambda d: F.beregn(L(d))  # noqa: E731
assert fejl({})[0] is False and fejl({})[1]['forklaring'] == FV._FASE_TEKST              # fra: som før
assert fejl({FV.NET_IMPORT: IMP, MK.MK: ('Deye', {'netmaaler': 'fejl'})})[0] is True
assert 'netmåling' in fejl({FV.NET_IMPORT: IMP, MK.MK: ('Deye', {'netmaaler': 'fejl'})})[1]['forklaring']
assert fejl({FV.NET_IMPORT: IMP, MK.MK: ('Deye', {'netmaaler': 'ukendt'})})[0] is False   # ukendt salg er normalt
assert fejl({FV.NET_IMPORT: IMP, MK.MK: ('Deye', {'netmaaler': 'elmåler'})})[0] is False
assert fejl({MK.MK: ('Deye', {'netmaaler': 'fejl'})})[0] is False                         # ikke valgt (længere): ingen besked
assert F.til_s == 120 and {FV.NET_IMPORT, MK.MK} <= set(F.kilder(L({})))                  # 2 min – en uenighed, der varer
print('elmåler-fejlen (netmålingen, ukendt er normalt, 2 min): OK')

# opsætningen og indstillingerne
hass = types.SimpleNamespace(states=Tilstande({'sensor.w': ('1', W), 'sensor.kw': ('1', KW), 'sensor.a': ('1', {'unit_of_measurement': 'A'})}))
assert CF._maaler_fejl(hass, {'elmaaler_import': 'sensor.w', 'elmaaler_eksport': 'sensor.kw'}) == {}
assert CF._maaler_fejl(hass, {'elmaaler_import': 'sensor.a', 'elmaaler_eksport': 'sensor.findes_ikke', 'elmaaler_l1': 'sensor.a'}) == \
    {'elmaaler_import': 'net_enhed', 'elmaaler_eksport': 'net_enhed'}
assert CF._maaler_fejl(hass, {'elmaaler_import': '', 'elmaaler_eksport': 'sensor.w'}) == {'elmaaler_import': 'net_enhed'}  # salg uden køb
assert CF._maaler_fejl(hass, {'elmaaler_import': '', 'elmaaler_eksport': ''}) == {}
assert {'elmaaler_import', 'elmaaler_eksport'} <= set(CF.MAALER_FELTER)
assert {f'{h.domaene}.{h.noegle}' for h in HJ.HJAELPERE} >= {FV.NET_IMPORT, FV.NET_EKSPORT}
print('opsætning og indstillinger: OK')
