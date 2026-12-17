# Selvtjek af integrationens filhåndtering (custom_components/wattlas/installer.py) – omskrivningen fase 8: der lægges intet i /config. Installeren
# tjekker opsætningen og rydder op efter en ældre version (pakker og YAML-dashboards flyttes til backup). configuration.yaml røres aldrig
# (1.1.7, HACS-review): står Wattlas' gamle packages-linje tilbage, finder packages_linje() den til reparationen. Kør: python tests/test_installer.py   (kræver kun PyYAML)
import pathlib, shutil, sys, tempfile, time
sys.dont_write_bytecode = True  # (ingen __pycache__ i repoet – scan_udgivelse ville læse brugernavnet i den indlejrede sti; audit 5/12 D10)
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / 'custom_components' / 'wattlas'))
import installer as I  # kun denne fil – uden at indlæse Home Assistant
sys.path.pop(0)  # (ellers skygger pakkens select.py/datetime.py for standardbiblioteket – på Linux henter subprocess 'select')

LINJE = I.PACKAGES_LINJE


def ny(conf, **filer):
    d = pathlib.Path(tempfile.mkdtemp())
    (d / 'configuration.yaml').write_text(conf, encoding='utf-8')
    for sti, tekst in filer.items():
        (d / sti.replace('__', '/')).parent.mkdir(parents=True, exist_ok=True)
        (d / sti.replace('__', '/')).write_text(tekst, encoding='utf-8')
    return d


def alt(d):
    return sorted((str(p.relative_to(d)), p.read_text(encoding='utf-8') if p.is_file() else None) for p in d.rglob('*'))


# configuration.yaml: kun Wattlas' egen linje genkendes (linjenummeret); ellers None
assert I.find_packages_linje('default_config:\n\nhomeassistant:\n  ' + LINJE + '\n', 'packages') == 4
assert I.find_packages_linje('homeassistant:\n  ' + LINJE + '\n  name: Hjem\nhttp:\n', 'packages') == 2
assert I.find_packages_linje('homeassistant:\n    name: Hjem\n    ' + LINJE + '\n', 'packages') == 3
assert I.find_packages_linje('homeassistant:\r\n  ' + LINJE + '\r\n  name: Hjem\r\n', 'packages') == 2
assert I.find_packages_linje('andet:\n  ' + LINJE + '\nhomeassistant:\n  name: Hjem\n  ' + LINJE + '\n', 'packages') == 5, 'linjen i blokken – ikke en anden med samme tekst'
for t in ('homeassistant:\n  packages: !include_dir_merge_named packages\n', 'homeassistant: !include ha.yaml\n', 'default_config:\n',
          'homeassistant:\n  name: Hjem\n', 'homeassistant:\n  customize:\n    ' + LINJE + '\n'):
    assert I.find_packages_linje(t, 'packages') is None, t
assert I.find_packages_linje('homeassistant:\n  ' + LINJE + '\n', 'mine_pakker') is None
print('packages-linjen: kun Wattlas\' egen genkendes, i alle former: OK')
# reparationens linjenummer: kun med Wattlas' kopi, tom eller manglende mappe og præcis Wattlas' linje
_kopi = {'configuration.yaml.wattlas_20251101-120000': 'x\n'}
for conf, filer, nr in (('default_config:\n\nhomeassistant:\n  ' + LINJE + '\n', _kopi, 4), ('homeassistant:\n  ' + LINJE + '\n', {}, None),
                        ('homeassistant:\n  ' + LINJE + '\n', {**_kopi, 'packages__mine.yaml': 'x: 1\n'}, None), ('default_config:\n', _kopi, None),
                        ('homeassistant:\n  name: Hjem\n  ' + LINJE + '\n', {**_kopi, 'packages__tom__.keep': ''}, None)):  # (sidste: en undermappe = ikke tom)
    d = ny(conf, **filer)
    assert I.packages_linje(str(d)) == nr, (conf, filer, I.packages_linje(str(d)))
    shutil.rmtree(d, ignore_errors=True)
d = ny('homeassistant:\n  name: Hjem\n  ' + LINJE + '\n', **_kopi); (d / 'packages').mkdir()
assert I.packages_linje(str(d)) == 3, 'tom mappe: linjen står ubrugt'
shutil.rmtree(d, ignore_errors=True)
print('Reparationens packages-linje: OK')

# frisk installation: intet i /config ændres (ingen packages-linje, ingen filer, ingen backup-mappe)
d = ny('default_config:\n')
foer = alt(d)
k = I.installer(str(d), 'deye', 'min_inverter', None, 't1')
assert alt(d) == foer and k['nye'] == [] and k['flyttet'] == [] and k['gammel_conf'] is None, (alt(d), k)
I.rul_tilbage(k)
assert alt(d) == foer
shutil.rmtree(d, ignore_errors=True)
print('Frisk installation: intet skrives i /config: OK')

# opdatering fra en version med pakker, hvor Wattlas selv lagde packages-linjen (kopien configuration.yaml.wattlas_… viser det)
CONF = 'default_config:\n\nhomeassistant:\n  ' + LINJE + '\n'
d = ny(CONF, **{'configuration.yaml.wattlas_20251101-120000': 'default_config:\n', 'packages__wattlas__emhass_forbindelse.yaml': 'script: {}\n',
                'packages__wattlas_kanal__wattlas_kanal_deye.yaml': '# kanal\n', 'wattlas__dashboards__wattlas.yaml': 'views: []\n'})
for n in ('20200101-000001', '20200101-000002', '20200101-000003', '20200101-000004', 'mine_egne'):
    (d / f'wattlas_backup_{n}').mkdir()
foer = alt(d)
conf_foer = (d / 'configuration.yaml').read_bytes()
k = I.installer(str(d), 'deye', 'min_inverter', None, 't2')
assert not any((d / 'packages').iterdir()) and not (d / 'wattlas').exists(), 'pakker, kanal og dashboards flyttes (den tomme mappe bliver: linjen peger på den)'
b = pathlib.Path(k['backup'])
assert (b / 'packages_wattlas/emhass_forbindelse.yaml').exists() and (b / 'packages_wattlas_kanal/wattlas_kanal_deye.yaml').exists() and (b / 'wattlas').exists()
assert (d / 'configuration.yaml').read_bytes() == conf_foer, 'configuration.yaml røres aldrig (1.1.7) – heller ikke Wattlas\' egen linje'
assert not list(d.glob('configuration.yaml.wattlas_*_foer_fjernelse')) and k['gammel_conf'] is None and 'tom_mappe' not in k, 'ingen ny fil ved configuration.yaml'
assert I.packages_linje(str(d)) == 4, 'reparationen viser linjen'
# kun de 3 nyeste backups beholdes; en mappe uden Wattlas' tidsstempel røres aldrig
assert not (d / 'wattlas_backup_20200101-000001').exists() and not (d / 'wattlas_backup_20200101-000002').exists() and (d / 'wattlas_backup_mine_egne').exists()
# tilbagerulning (fx konfigurationstjekket fejler): alt som før – undtagen de gamle backups, som oprydningen tog
I.rul_tilbage(k)
gamle = lambda x: [y for y in x if not y[0].startswith(('wattlas_backup_2020', 'configuration.yaml.wattlas_') ) or y[0] == 'configuration.yaml.wattlas_20251101-120000']  # noqa: E731
assert gamle(alt(d)) == gamle(foer), (set(alt(d)) ^ set(foer))
shutil.rmtree(d, ignore_errors=True)
print('Opdatering: pakker og dashboards i backup, configuration.yaml uændret, tilbagerulning: OK')

# brugerens egne pakker: linjen og mappen bliver (også selv om Wattlas engang lagde linjen); kun Wattlas' mapper flyttes
for ekstra in ({'packages__mine.yaml': 'input_boolean: {}\n'}, {}):
    kopi = {} if ekstra else {}  # (uden kopien af configuration.yaml: linjen var brugerens egen)
    d = ny('homeassistant:\n  ' + LINJE + '\n', **{**ekstra, **({'configuration.yaml.wattlas_20251101-120000': 'x\n'} if ekstra else {}),
                                                   'packages__wattlas__a.yaml': 'x: 1\n'})
    k = I.installer(str(d), 'deye', 'min_inverter', None, 't3')
    assert (d / 'configuration.yaml').read_text(encoding='utf-8') == 'homeassistant:\n  ' + LINJE + '\n', 'brugerens packages-linje røres ikke'
    assert not (d / 'packages/wattlas').exists() and (d / 'packages').exists(), alt(d)  # (uden kopien af configuration.yaml: linjen er brugerens)
    assert k['gammel_conf'] is None
    shutil.rmtree(d, ignore_errors=True)
print('Brugerens egne pakker og packages-linje røres ikke: OK')

# en fremmed styring i packages stopper installationen uden at røre noget; en løs kopi uden for packages indlæses ikke af HA og blokerer ikke
d = ny('homeassistant:\n  ' + LINJE + '\n', **{'packages__andet__emhass_forbindelse.yaml': 'x: 1\n', 'gammelt__emhass_forbindelse.yaml': 'x: 1\n'})
foer = alt(d)
try:
    I.installer(str(d), 'deye', 'min_inverter', None, 't4')
    raise AssertionError('en anden styring skulle stoppe installationen')
except I.InstallFejl as e:
    assert 'andet' in str(e), e
assert alt(d) == foer
(d / 'packages/andet/emhass_forbindelse.yaml').unlink()
I.installer(str(d), 'deye', 'min_inverter', None, 't4')
shutil.rmtree(d, ignore_errors=True)
print('Anden styring stopper installationen: OK')

# opsætningens tjek: Huawei uden batteri/elmåler, Sonnen uden gyldig adresse/token og inverter 2 AC på en kanal uden plads – intet røres
d = ny('default_config:\n', **{'packages__wattlas__a.yaml': 'x: 1\n'})
foer = alt(d)
for kanal, ekstra, sonnen, inv2 in (('huawei', {}, None, None), ('huawei', {'min_luna': 'b', 'min_hmaaler': 'm x'}, None, None),
                                    ('sonnen', {}, {'host': 'http://10.0.0.5', 'token': 'kort'}, None), ('sonnen', {}, {'host': 'ftp://x', 'token': 'Ab-12_x.y~z+/='}, None),
                                    ('growatt', {}, None, {'navn': 'SMA', 'ac': True, 'effekt': 'sensor.sma_power'})):
    try:
        I.installer(str(d), kanal, 'p', inv2, 't5', ekstra, sonnen)
        raise AssertionError(('skulle afvises', kanal, ekstra, sonnen, inv2))
    except I.InstallFejl:
        pass
assert alt(d) == foer
I.installer(str(d), 'huawei', 'min_huawei', None, 't5', {'min_luna': 'batterier', 'min_hmaaler': 'maaler'})
I.installer(str(d), 'sonnen', 'min_sonnen', None, 't5', None, {'host': 'http://10.0.0.5:8080', 'token': 'Ab-12_x.y~z+/='})
I.installer(str(d), 'deye', 'mit_deye', {'navn': 'SMA', 'ac': True, 'effekt': 'sensor.sma_power'}, 't5')
shutil.rmtree(d, ignore_errors=True)
print('Opsætningens tjek (enheder, Sonnen, inverter 2): OK')

# Sonnen fra en version med tokenet i kanalfilen: det står i backuppen, til opdateringen er godkendt (tilbagerulning), og skjules så
d = ny('homeassistant:\n  ' + LINJE + '\n', **{'packages__wattlas_kanal__wattlas_kanal_sonnen.yaml': 'rest_command:\n  x:\n    headers:\n      Auth-Token: "Ab-12_x.y~z+/="\n'})
k = I.opdater(str(d), {'kanal': 'sonnen', 'prefix': 'min_sonnen', 'sonnen': {'host': 'http://10.0.0.5:8080', 'token': 'Ab-12_x.y~z+/='}}, 't6')
tekst = lambda m: ''.join(f.read_text(encoding='utf-8') for f in pathlib.Path(m).rglob('*.yaml'))  # noqa: E731
assert 'Ab-12_x.y~z+/=' in tekst(k['backup'])
I.skjul_token(k['backup'])
assert 'Ab-12_x.y~z+/=' not in tekst(k['backup']) and 'Auth-Token: "__SONNEN_TOKEN__"' in tekst(k['backup'])
assert 'Ab-12_x.y~z+/=' not in tekst(d), 'tokenet står ingen steder i /config'
shutil.rmtree(d, ignore_errors=True)
print('Sonnens token skjules i backuppen: OK')

# to opdateringer i samme sekund får hver sin backup-mappe (ellers lægger en tilbagerulning de forkerte filer tilbage)
d = ny('homeassistant:\n  ' + LINJE + '\n', **{'packages__wattlas__a.yaml': 'a1\n'})
k1 = I.installer(str(d), 'growatt', 'inv', None, 'a1')
(d / 'packages/wattlas').mkdir(parents=True); (d / 'packages/wattlas/a.yaml').write_text('a2\n', encoding='utf-8')
k2 = I.installer(str(d), 'growatt', 'inv', None, 'a2')
assert k1['backup'] != k2['backup']
I.rul_tilbage(k2)
assert (d / 'packages/wattlas/a.yaml').read_text(encoding='utf-8') == 'a2\n'
shutil.rmtree(d, ignore_errors=True)

# inverter 2 gemt med hovedinverterens GEN-måling som "prefix" (0.7.2 og ældre): Teknik må ikke lede efter entiteter, der ikke findes
assert 'inverter2_prefix' not in I.kort_config({'kanal': 'deye', 'prefix': 'mit_deye', 'inverter2': {'navn': 'X', 'ac': False, 'effekt': 'sensor.mit_deye_microinverter_power',
                                                 'relae': '', 'prefix': 'mit_deye_microinverter'}})['wattlas-styring'], 'hovedinverterens måling blev brugt som inverter 2'
# absolut sti til packages (fx "/config/packages") er den samme mappe, ikke config/config/packages
ab = ny('x'); (ab / 'configuration.yaml').write_text(f"homeassistant:\n  packages: !include_dir_named {str(ab).replace(chr(92), '/')}/packages\n", encoding='utf-8')
assert I.packages_mappe(str(ab)) == 'packages', I.packages_mappe(str(ab))
shutil.rmtree(ab, ignore_errors=True)

# tilbagerulning skriver kun configuration.yaml tilbage, hvis installationen selv rettede den – brugerens egne ændringer imens bevares.
# Navnene og nøglen er de samme, som ældre versioner kalder (ny.rul_tilbage(kvit), ny.skjul_token(kvit["backup"])): ret dem aldrig
d = ny('homeassistant:\n  name: Hjem\n  ' + LINJE + '\n', **{'packages__wattlas__a.yaml': 'x\n'})
kv = I.opdater(str(d), {'kanal': 'deye', 'prefix': 'min_inverter'}, 't7')
(d / 'configuration.yaml').write_text('homeassistant:\n  name: Hjem\n# brugerens rettelse\n', encoding='utf-8')
I.skjul_token(kv["backup"]); I.rul_tilbage(kv)
assert '# brugerens rettelse' in (d / 'configuration.yaml').read_text(encoding='utf-8'), 'tilbagerulningen overskrev configuration.yaml'
# en kopi af kortene fra en ældre version (www/wattlas) flyttes til backup efter genstarten
(d / 'www/wattlas').mkdir(parents=True, exist_ok=True); (d / 'www/wattlas/energi-app-card.js').write_text('// gammel', encoding='utf-8')
b = I.ryd_www(str(d))
assert b and not (d / 'www/wattlas').exists() and (pathlib.Path(b) / 'www_wattlas/energi-app-card.js').exists() and I.ryd_www(str(d)) is None
# afinstallation flytter det, der måtte ligge tilbage, til backup – og intet, når der intet er
time.sleep(1.1)
b = I.afinstaller(str(d))
assert b and not (d / 'packages/wattlas').exists() and (pathlib.Path(b) / 'packages_wattlas').exists()
assert I.afinstaller(str(d)) is None
shutil.rmtree(d, ignore_errors=True)
print('Tilbagerulning, kort fra ældre version og afinstallation: OK')

# kaldt af en kørende ældre version (læst fra disken), mens dens pakker ligger i /config: intet røres før genstarten (den gamle kode styrer
# gennem pakkernes scripts – en genindlæsning af YAML'en imens ville tage dem midt i styringen). Den nye version rydder op efter genstarten.
import importlib.util
_s = importlib.util.spec_from_file_location('wattlas_installer_paa_disk', I.__file__); PD = importlib.util.module_from_spec(_s); _s.loader.exec_module(PD)
pd = ny('homeassistant:\n  ' + LINJE + '\n', **{'configuration.yaml.wattlas_20251101-120000': 'x\n', 'packages__wattlas__emhass_forbindelse.yaml': 'script: {}\n'})
foer = alt(pd)
for gl in ('0.10.0', '0.9.0', None):
    try:
        PD.opdater(str(pd), {'kanal': 'deye', 'prefix': 'min_inverter', 'version': gl}, '0.10.1')
        raise AssertionError(('ryddet op før genstarten', gl))
    except PD.InstallFejl:
        pass
assert alt(pd) == foer, 'intet ændret'
I.opdater(str(pd), {'kanal': 'deye', 'prefix': 'min_inverter', 'version': '0.10.0'}, '0.10.1')  # (den nye kode selv efter genstarten: rydder op)
assert not (pd / 'packages/wattlas').exists() and (pd / 'configuration.yaml').read_text(encoding='utf-8') == 'homeassistant:\n  ' + LINJE + '\n'
shutil.rmtree(pd, ignore_errors=True)
pd = ny('default_config:\n')
PD.opdater(str(pd), {'kanal': 'deye', 'prefix': 'min_inverter', 'version': '0.10.1'}, '0.10.2')  # (uden pakker: intet at vente på)
shutil.rmtree(pd, ignore_errors=True)
# under en opdatering læses installeren fra disken uden pakken og uden sys.path (kerne._ny_installer): inverter 2 skal stadig kunne afgøres
import subprocess  # noqa: E402
pdisk = ny('default_config:\n')
kode = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('wattlas_installer_paa_disk', sys.argv[1]); m = importlib.util.module_from_spec(s); "
        "s.loader.exec_module(m); inv = {'navn': 'SMA', 'ac': True, 'effekt': 'sensor.sma_power', 'relae': '', 'prefix': 'sma'}; m.installer(sys.argv[2], 'deye', 'mit_deye', inv, 'd1')\n"
        "try:\n    m.installer(sys.argv[2], 'deye_esphome', 'sun12k', inv, 'd2'); print('ikke afvist')\nexcept m.InstallFejl:\n    print('afvist')")
r = subprocess.run([sys.executable, '-I', '-B', '-c', kode, str(pathlib.Path(I.__file__).resolve()), str(pdisk)], capture_output=True, text=True)
assert r.returncode == 0 and r.stdout.strip() == 'afvist', (r.stdout, r.stderr[-800:])
shutil.rmtree(pdisk, ignore_errors=True)
print('Opdatering fra en kørende ældre version: ryddes op efter genstarten: OK')

# Wattlas' kendte navne (en ældre versions pakker, der kører før genstarten): vagten og oprydningen genkender scripts og automationer
k = I.kendt_tekst()
for n in ('  emhass_selvforbrug:', '  emhass_genoptag:', '  wattlas_besked:', '- id: emhass_hovedafbryder', '- id: wattlas_skygge_skift', 'unique_id: wattlas_konfigureret'):
    assert n in k, n
assert 'def ' in I.kendt_tekst(True) and 'def ' not in k
print('installer: alle tjek OK')
# audit 4/12 E4: fanen Teknik kun for kanaler, hvis tal den kan vise (Deye-familien og Sonnen)
for k, med in (('deye', True), ('deye_parallel', True), ('sonnen', True), ('huawei', False), ('growatt', False), ('sunmate', False), ('spf', False)):
    assert ('teknik' in I.kort_config({'kanal': k, 'prefix': 'x'})['wattlas-styring']['tabs']) is med, k
print('Teknik-fanen kun for Deye og Sonnen: OK')
# audit 5/12 ekstra 4: Planens logik ligger på Wattlas (Energi) lige efter Live; Styring har den ikke mere
k = I.kort_config({'kanal': 'deye', 'prefix': 'x'})
assert k['wattlas-energi']['tabs'] == ['live', 'plan', 'okonomi', 'historik', 'elpris', 'sol'], k['wattlas-energi']['tabs']
assert k['wattlas-styring']['tabs'] == ['styring', 'regler', 'overvaagning', 'tjek', 'teknik'], k['wattlas-styring']['tabs']
print('Fanerne: Planens logik på Wattlas efter Live: OK')
# audit 5/12 D1: install.sh (vejen uden Markedspladsen) installerer fra en udgave af repoet
if shutil.which('sh'):
    rod = pathlib.Path(__file__).resolve().parent.parent
    for kilde in (rod, None):
        cfg = ny('default_config:\n')
        if kilde is None:  # en udgave uden payload: afvises
            kilde = pathlib.Path(tempfile.mkdtemp()); shutil.copytree(rod / 'custom_components', kilde / 'custom_components', ignore=shutil.ignore_patterns('payload', '__pycache__'))
        r = subprocess.run(['sh', str(rod / 'install.sh'), '--kilde', str(kilde).replace(chr(92), '/'), '--config', str(cfg).replace(chr(92), '/')], capture_output=True, text=True)
        if kilde == rod:
            assert r.returncode == 0 and (cfg / 'custom_components/wattlas/payload/www/energi-app-card.js').exists() and 'punkt 1 er nok' in r.stdout, (r.stdout, r.stderr)
        else:
            assert r.returncode != 0 and 'ligner ikke en Wattlas-udgave' in r.stderr, (r.stdout, r.stderr)
            shutil.rmtree(kilde, ignore_errors=True)
        shutil.rmtree(cfg, ignore_errors=True)
    print('install.sh installerer fra repoet og afviser en udgave uden kort: OK')
else:
    print('install.sh: sh mangler – sprunget over')
