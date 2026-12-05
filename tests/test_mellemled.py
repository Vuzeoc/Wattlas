# Omskrivningen fase 7: styrekanalernes skrive-mellemled som data (mellemled.py) = skabelon-kontakterne og -tallene i kanalens YAML fra før (tests/tvilling/kanaler_skriv) –
# præcis samme skabeloner og handlinger, også med brugerens prefix (som installeren skriver dem). Kør: python tests/test_mellemled.py
import pathlib, sys
import yaml
REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO / 'custom_components/wattlas'))
import installer, mellemled  # noqa: E402 (kun data – ingen Home Assistant)


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
FELTER = ('state', 'availability', 'turn_on', 'turn_off', 'set_value', 'min', 'max', 'step', 'unit_of_measurement')


def fra_yaml(tekst):
    ud = {}
    for b in (yaml.load(tekst, L_) or {}).get('template') or []:
        for k in ('switch', 'number'):
            for s in b.get(k) or []:
                ud[s['unique_id']] = {f: s[f] for f in FELTER if f in s}
    return ud


n = 0
for mappe in mellemled.KANALER:
    tekst = (REPO / f'tests/tvilling/kanaler_skriv/{mappe}.yaml').read_text(encoding='utf-8')  # (facit: kanalen før flytningen – bygget fjerner dem nu)
    y, p = fra_yaml(tekst), mellemled.skabeloner(mappe)
    assert set(y) == set(p) and len(p) == 21, (mappe, set(y) ^ set(p))
    for u in y:
        assert y[u] == p[u], (mappe, u, y[u], p[u])
        n += 1
    # med brugerens navne – som installeren skriver dem i kanalfilen
    kanal = next(k for k, (m, _) in installer.KANALER.items() if m == mappe)
    std = installer.KANALER[kanal][1]
    ekstra = {pl: f'bruger_{i}' for i, pl in enumerate(installer.EKSTRA.get(kanal, ()))}
    t = tekst
    for pl, ny in {std: 'min_deye_2', **ekstra}.items():
        t = installer._erstat(t, pl, ny)
    assert fra_yaml(t) == mellemled.for_opsaetning({'kanal': kanal, 'prefix': 'min_deye_2', 'ekstra': ekstra}), mappe
assert mellemled.for_opsaetning({'kanal': 'huawei', 'prefix': 'x'}) is None and mellemled.for_opsaetning({}) is None
print(f'Mellemleddene som data = kanalernes skabeloner ({len(mellemled.KANALER)} kanaler, {n} mellemled, også med eget prefix): OK')
# audit 4/12 A5: navnene bygges én gang pr. opsætning – et nyt prefix giver nye navne (intet forældet)
a = mellemled.spec({'kanal': 'deye', 'prefix': 'inv_a'})
assert a is mellemled.spec({'kanal': 'deye', 'prefix': 'inv_a'}) and 'inv_b' in str(mellemled.spec({'kanal': 'deye', 'prefix': 'inv_b'})) and 'inv_b' not in str(a)
# audit 5/12 D4: … og nye ekstra navne (slavens prefix i Deye parallel) = nye navne
p1 = mellemled.spec({'kanal': 'deye_parallel', 'prefix': 'inv_a', 'ekstra': {'min_slave': 'slave_a'}})
p2 = mellemled.spec({'kanal': 'deye_parallel', 'prefix': 'inv_a', 'ekstra': {'min_slave': 'slave_b'}})
assert 'slave_a' in str(p1) and 'slave_b' in str(p2) and 'slave_b' not in str(p1), 'nye ekstra navne = nye navne'
print('Mellemleddenes navne gemt pr. opsætning, nyt prefix = nye navne: OK')
