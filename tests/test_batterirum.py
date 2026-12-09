# Temperaturen ved batteriet (1.1.7, valgfri – kun overvågning): en valgt temperaturføler under 5 °C giver advarslen "Koldt ved batteriet"
# (efter 30 min, væk efter 10 min), push-besked og Wattlas-problem. Uden valgt føler, eller når den ikke melder et tal, er advarslen
# utilgængelig (ingen falsk alarm). Den styrer intet: ingen anden kode læser den.
import pathlib, sys, types

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from custom_components.wattlas import beskeder as BS, const, hjaelpere, kilder, statusbeskeder as SB  # noqa: E402
from custom_components.wattlas.strompris import Laeser  # noqa: E402


class Tilstande:
    def __init__(self, d):
        self.d = {e: types.SimpleNamespace(state=str(v), attributes={}) for e, v in d.items()}

    def get(self, e):
        return self.d.get(e)


def kold(d):
    return BS.batterirum_kold(Laeser(types.SimpleNamespace(states=Tilstande(d))))


F = 'sensor.temperatur_ved_batteriet'
for t, ventet in (('4.9', True), ('-3', True), ('5', False), ('18.3', False)):
    paa, eg, ok = kold({BS.BATTRUM: F, F: t})
    assert ok and paa is ventet and 'Wattlas ændrer intet' in eg['forklaring'], t
for d in ({}, {BS.BATTRUM: ''}, {BS.BATTRUM: 'unknown'}, {BS.BATTRUM: F}, {BS.BATTRUM: F, F: 'unavailable'}, {BS.BATTRUM: F, F: 'x'}):
    paa, _, ok = kold(d)
    assert not ok and paa is False, d  # ikke valgt / intet tal: utilgængelig, ingen advarsel

B = {b.noegle: b for b in BS.SENSORER}
b = B['emhass_ui_batterirum_kold']
assert (b.til_s, b.fra_s, b.domaene) == (1800, 600, 'binary_sensor')
assert set(b.kilder(Laeser(types.SimpleNamespace(states=Tilstande({BS.BATTRUM: F}))))) == {BS.BATTRUM, F}  # følger føleren, når den skiftes
E = 'binary_sensor.emhass_ui_batterirum_kold'
assert E in SB.PROBLEMER and E in kilder.ALARMER  # push-besked og wattlas_problem
assert const.TEKST['batteritemperatur'] == 'batteri_temperatur_entitet'
assert hjaelpere.nyt('input_text.wattlas_batteri_temperatur_entitet') == BS.BATTRUM  # opsætningen skriver til den rigtige indstilling
# kun overvågning: ingen styring læser føleren
for f in (REPO / 'custom_components' / 'wattlas').glob('*.py'):
    if f.name not in ('beskeder.py', 'hjaelpere.py'):
        assert 'batteri_temperatur_entitet' not in f.read_text(encoding='utf8') or f.name == 'const.py', f.name
print('OK')
