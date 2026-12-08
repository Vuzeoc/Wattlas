# Faseværnet fra en ekstern elmåler (fasevagt.py, valgfrit – idé fra PR #3): strøm pr. fase uden fortegn (A, W, kW ÷ fasens spænding),
# en ukendt måling giver fejl og intet værn, en gammel fase giver fejl men bruges stadig (kan kun stoppe), advarsel efter 30 s over fasegrænsen,
# stop efter 1 min over hovedsikringen (0 = fasegrænsen) eller 10 min over fasegrænsen, når hovedsikringen er sat højere; slip efter 10 min.
# Reguleringens del prøves i test_reguler; Konfigurer-tjekket her.
import pathlib, sys, types
from datetime import timedelta

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import config_flow as CF, fasevagt as FV, reguler as RG, statusbeskeder as SB  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402

NU = dt_util.now()


class Tilstande:
    def __init__(self, d):
        self.d = {}
        for e, v in d.items():
            s, a, alder = (v + ({}, 0)[len(v) - 1:])[:3] if isinstance(v, tuple) else (v, {}, 0)
            self.d[e] = types.SimpleNamespace(state=str(s), attributes=a, last_reported=NU - timedelta(seconds=alder), last_changed=NU - timedelta(seconds=alder))

    def get(self, e):
        return self.d.get(e)


def L(d):
    l = Laeser(types.SimpleNamespace(states=Tilstande(d)))
    l.nu = lambda: NU
    return l


A, W, KW = {'unit_of_measurement': 'A'}, {'unit_of_measurement': 'W'}, {'unit_of_measurement': 'kW'}
GR = {FV.FASE: 25, FV.SIKRING: 0}


def m(*faser, **ekstra):
    """faser: (tilstand, egenskaber[, alder s]) for L1, L2, L3 – None = ikke valgt."""
    d = dict(GR) | ekstra
    for i, f in enumerate(faser, 1):
        if f is not None:
            d[f'text.wattlas_elmaaler_l{i}'] = f'sensor.maaler_l{i}'
            d[f'sensor.maaler_l{i}'] = f
    return L(d)


# måling: uden fortegn, enheder, spænding
assert FV.maaler_a(m()) == {}                                                       # ingen måler valgt: intet værn, ingen fejl
assert FV.maaler_a(m(('12', A), ('-30', A), None)) == {1: 12.0, 2: 30.0}            # salg (negativ) belaster også sikringen
assert FV.maaler_a(m(('4600', W))) == {1: 4600 / 230}                               # uden spænding: 230 V
assert FV.maaler_a(m(('4600', W), **{FV.V[0]: 250})) == {1: 4600 / 250}             # fasens egen spænding
assert FV.maaler_a(m(('4600', W), **{FV.V[0]: 50})) == {1: 4600 / 230}              # urimelig spænding: 230 V
assert FV.maaler_a(m(('-5.75', KW))) == {1: 5750 / 230}
for daarlig in (('12', {'unit_of_measurement': 'mA'}), ('12', {}), ('unavailable', A), ('x', A)):
    assert FV.maaler_a(m(daarlig)) is None and FV.maaler_fejl(m(daarlig))[0] is True, daarlig  # ukendt enhed eller intet tal: ikke brugbar
d = L(GR | {'text.wattlas_elmaaler_l1': 'sensor.findes_ikke'})
assert FV.maaler_a(d) is None and FV.maaler_fejl(d)[0] is True
assert FV.maaler_fejl(m())[0] is False and FV.maaler_fejl(m(('3', A)))[0] is False
# audit 6/12 fund 3: én ubrugelig fase slår ikke værnet fra på de andre (før: hele måleren "ubrugelig" = intet værn) – og fejlen meldes stadig
for daarlig in (('unavailable', A), ('x', A), ('12', {}), ('12', {'unit_of_measurement': 'mA'})):
    mm = m(('30', A), daarlig, ('26', A))
    assert FV.maaler_a(mm) == {1: 30.0, 3: 26.0} and FV.maaler_fejl(mm)[0] is True, daarlig
    assert FV.maaler_overbelaster(mm)[0] is True and FV.maaler_advarsel(mm)[0] is True and 'fase 1' in FV.maaler_advarsel(mm)[1]['forklaring'], daarlig
    mm = m(('3', A), daarlig)  # de brugbare faser er under grænsen: intet stop, men stadig fejl
    assert FV.maaler_overbelaster(mm)[0] is False and FV.maaler_fejl(mm)[0] is True, daarlig
d = L(GR | {'text.wattlas_elmaaler_l1': 'sensor.findes_ikke', 'text.wattlas_elmaaler_l2': 'sensor.maaler_l2', 'sensor.maaler_l2': ('30', A)})
assert FV.maaler_a(d) == {2: 30.0} and FV.maaler_overbelaster(d)[0] is True and FV.maaler_fejl(d)[0] is True
# en fase, der ikke har meldt i 3 min (fx en måler, der kun melder ved ændring): advarsel – men dens sidste tal bruges stadig, så værnet holder
assert FV.maaler_fejl(m(('3', A, 179)))[0] is False and FV.maaler_fejl(m(('3', A), ('0', A, 181)))[0] is True
assert FV.maaler_a(m(('30', A), ('0', A, 900))) == {1: 30.0, 2: 0.0} and FV.maaler_overbelaster(m(('30', A), ('0', A, 900)))[0] is True
assert FV.maaler_overbelaster(m(('30', A, 900)))[0] is True                         # en gammel høj værdi stopper (kan aldrig give mere)

# grænserne (fasegrænse 25 A; sikring 0 = fasegrænsen)
assert FV.maaler_advarsel(m(('25', A)))[0] is False and FV.maaler_advarsel(m(('25.1', A)))[0] is True    # over fasegrænsen
assert FV.maaler_advarsel(m(('24', A)))[1] == {}                                   # (slukket: ingen tal i egenskaberne – ingen skrivning pr. måling)
assert 'fase 2' in FV.maaler_advarsel(m(('5', A), ('26', A)))[1]['forklaring']
assert FV.maaler_overbelaster(m(('25', A)))[0] is False and FV.maaler_overbelaster(m(('25.2', A)))[0] is True
assert FV.maaler_over_regulering(m(('30', A)))[0] is False                         # uden højere sikring: kun 1 min-reglen
s35 = {FV.SIKRING: 35}
assert FV.maaler_over_regulering(m(('25.2', A), **s35))[0] is True and FV.maaler_overbelaster(m(('25.2', A), **s35))[0] is False
assert FV.maaler_overbelaster(m(('35.5', A), **s35))[0] is True
for f in (FV.maaler_advarsel, FV.maaler_overbelaster, FV.maaler_over_regulering):  # ingen eller ubrugelig måler: intet værn (advarsel i stedet)
    assert f(m())[0] is False and f(m(('99', {})))[0] is False and f(m(('99', A), **{FV.FASE: 0}))[0] is False

# forsinkelserne og at alt lytter på de valgte målere og grænserne
B = {b.noegle: b for b in FV.SENSORER}
assert (B['emhass_ui_fase_advarsel'].til_s, B['emhass_ui_fase_advarsel'].fra_s) == (30, 120)
assert (B['wattlas_elmaaler_overbelaster'].til_s, B['wattlas_elmaaler_overbelaster'].fra_s) == (60, 600)
assert (B['wattlas_elmaaler_over_regulering'].til_s, B['wattlas_elmaaler_over_regulering'].fra_s) == (600, 600)
assert B['emhass_ui_elmaaler_fejl'].til_s == 120 and B['emhass_ui_elmaaler_fejl'].minut  # (alderen kræver genberegning hvert minut)
for k in ('emhass_ui_fase_advarsel', 'wattlas_elmaaler_overbelaster', 'wattlas_elmaaler_over_regulering', 'emhass_ui_elmaaler_fejl'):
    assert {'sensor.maaler_l1', FV.FASE, FV.SIKRING, 'text.wattlas_elmaaler_l1'} <= set(B[k].kilder(m(('3', A)))), k
assert FV.STOP == tuple(f'binary_sensor.{k}' for k in ('wattlas_elmaaler_overbelaster', 'wattlas_elmaaler_over_regulering')) and RG.FASEVAERN is FV.STOP
assert {'binary_sensor.emhass_ui_fase_advarsel', 'binary_sensor.emhass_ui_elmaaler_fejl'} <= set(SB.PROBLEMER)  # push-besked

# Konfigurer → Elnet og sikringer: målerens enhed tjekkes
hass = types.SimpleNamespace(states=Tilstande({'sensor.a': ('3', A), 'sensor.w': ('3', W), 'sensor.temp': ('3', {'unit_of_measurement': '°C'})}))
assert CF._maaler_fejl(hass, {'elmaaler_l1': 'sensor.a', 'elmaaler_l2': 'sensor.w', 'elmaaler_l3': ''}) == {}
assert CF._maaler_fejl(hass, {'elmaaler_l1': 'sensor.temp', 'elmaaler_l2': 'sensor.findes_ikke', 'elmaaler_l3': ''}) == \
    {'elmaaler_l1': 'maaler_enhed', 'elmaaler_l2': 'maaler_enhed'}
print('Faseværnet fra elmåleren (måling, grænser, forsinkelser, Konfigurer): OK')
