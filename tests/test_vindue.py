# Vinduet mellem første og anden genstart efter en opdatering fra en version med YAML-pakker (Fable-review 3/12 fund 7, 8, 10, 29, 41) og
# nedgradering (fund 11) – i en RIGTIG Home Assistant: 0.8.0's egne pakker (git: v0.8.0, lagt på plads af 0.8.0's egen installer) kører side om
# side med denne version, med rigtige inverter-entiteter (test_fjernelse) og HA's egne genindlæsninger (script/automation/input_boolean.reload).
# - panelet/egne automationer slår switch.emhass_styring_aktiv fra → den gamle hovedafbryder giver inverteren tilbage (fund 7/10)
# - scripts, automationer og hjælpere genindlæses i vinduet → de gamle pakker er der stadig, og den gamle regulering kører (fund 8/29/41)
# - fjernelse i vinduet → inverteren givet tilbage af den gamle YAML, varmtvandet slået fra, beskeden "fjernet" (fund 10)
# - nedlukning → pakkerne flyttes til backup, versionen gemmes; anden opstart: Python styrer
# - en ældre version hentes (også lige før en genstart) → ingen pakker lagt på plads, inverteren givet tilbage, reparation (fund 11)
# Kør: python tests/test_vindue.py [navne]   (kræver git-tagget v0.8.0)
import asyncio, importlib.util, io, pathlib, shutil, subprocess, sys, tarfile, tempfile
from test_fjernelse import FKontakt, FTal, FValg, INV, REPO, inverter, opsaet, st, til
import test_fjernelse as F
from homeassistant import bootstrap, config as ha_config, config_entries, core, loader
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

P = 'mit_anlaeg'
STYRING, OVERTAGET = 'switch.emhass_styring_aktiv', 'switch.emhass_har_overtaget'
GL = {'styring': 'input_boolean.emhass_styring_aktiv', 'overtaget': 'input_boolean.emhass_har_overtaget',
      'klar': 'input_boolean.emhass_opstart_klar', 'varmtvand': 'input_boolean.wattlas_varmtvand'}
HJAELPERE = ('input_boolean', 'input_number', 'input_text', 'input_datetime', 'input_select')


def v080() -> pathlib.Path:
    """0.8.0's integration fra git-tagget (den eneste udgivne version med pakker)."""
    d = pathlib.Path(tempfile.mkdtemp())
    tar = subprocess.run(['git', '-C', str(REPO), 'archive', 'v0.8.0', 'custom_components/wattlas'], capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(tar)).extractall(d, filter='data')
    return d / 'custom_components' / 'wattlas'


V080 = v080()


def inverter_e():
    return [FKontakt(f'switch.{P}_battery_grid_charging', True), FKontakt(f'switch.{P}_export_surplus', True),
            FTal(f'number.{P}_battery_grid_charging_current', 60),
            *(FValg(f'select.{P}_program_{i}_charging', 'Grid', ['Disabled', 'Grid', 'Gen', 'Both']) for i in range(1, 7)),
            *(FTal(f'number.{P}_program_{i}_soc', 90) for i in range(1, 7)),
            *(FTal(f'number.{P}_program_{i}_power', 5000, 12000) for i in range(1, 7))]


def netlader(hass):
    return st(hass, f'switch.{P}_battery_grid_charging') == 'on' or any(st(hass, f'select.{P}_program_{i}_charging') != 'Disabled' for i in range(1, 7))


async def netlad(hass):
    """Inverteren står i Wattlas' netladning (det sidste program, Wattlas gav den)."""
    for e in [f'switch.{P}_battery_grid_charging', *(f'select.{P}_program_{i}_charging' for i in range(1, 7))]:
        ent = hass.data['entity_components'][e.split('.')[0]].get_entity(e)
        ent.v = True if e.startswith('switch.') else 'Grid'
        ent.async_write_ha_state()
    await hass.async_block_till_done()
    assert netlader(hass)


async def vent(hass, ok, sek=30.0):
    for _ in range(int(sek / 0.1)):
        if ok():
            return True
        await asyncio.sleep(0.1)
    return ok()


DATA = {}


async def data():
    """Opsætningens data (som 0.8.0's opsætning havde dem) – fra denne versions opsætning i en anden HA."""
    if not DATA:
        hass = await F.ny_hass()
        await inverter(hass, inverter_e())
        entry = await opsaet(hass, 'deye', f'sensor.{P}_pv_power')
        DATA.update({k: v for k, v in entry.data.items() if k != 'ny'})
        await hass.async_stop(force=True)
    return dict(DATA)


async def ny_hass(cfg: pathlib.Path):
    hass = core.HomeAssistant(str(cfg))
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    hass.config.language = 'da'
    hass.config.skip_pip = True
    hass.config.components.add('repairs')
    hass.set_state(core.CoreState.running)
    from datetime import datetime, timedelta
    t0 = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    hass.states.async_set('sensor.energi_data_service', '1.5', {'raw_today': []})
    hass.states.async_set('binary_sensor.workday_sensor', 'on')
    hass.states.async_set('sensor.helios_power_now', '0', {'forecast': [{'datetime': (t0 + timedelta(minutes=15 * i)).isoformat(), 'watts': 0} for i in range(96)]})
    hass.states.async_set('weather.test', 'sunny', {'temperature': 5})
    hass.states.async_set(f'sensor.{P}_pv_power', '0')
    for d in ('switch', 'select', 'number'):
        assert await async_setup_component(hass, d, {})
    await inverter(hass, inverter_e())
    return hass


async def wattlas(hass, data_, version):
    e = config_entries.ConfigEntry(version=1, minor_version=1, domain='wattlas', title='Wattlas', data={**data_, 'version': version}, options={},
                                   source='user', unique_id=None, discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(e)
    await hass.async_block_till_done()
    return hass.config_entries.async_entries('wattlas')[0]


async def vindue():
    """Første opstart efter opdateringen fra 0.8.0: 0.8.0's pakker ligger i /config (lagt af 0.8.0's installer), og denne version er hentet."""
    cfg = pathlib.Path(tempfile.mkdtemp())
    (cfg / 'configuration.yaml').write_text('homeassistant:\n', encoding='utf-8')
    spec = importlib.util.spec_from_file_location('wattlas080_installer', V080 / 'installer.py')
    inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)
    inst.installer(str(cfg), 'deye', P, None, '0.8.0')
    assert 'packages:' in (cfg / 'configuration.yaml').read_text(encoding='utf-8')
    shutil.copytree(REPO / 'custom_components', cfg / 'custom_components')
    d = await data()
    hass = await ny_hass(cfg)
    conf = await ha_config.async_hass_config_yaml(hass)
    assert 'emhass_reguler' in conf['script'], 'pakkerne er flettet ind'
    for dom in HJAELPERE:
        assert await async_setup_component(hass, dom, conf), dom
    for e in ('styring', 'overtaget', 'klar'):  # 0.8.0 styrer og har overtaget (før automationerne: ingen hovedafbryder-skift)
        await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': GL[e]}, blocking=True)
    for dom in ('template', 'script', 'automation'):
        assert await async_setup_component(hass, dom, conf), dom
    await hass.async_block_till_done()
    entry = await wattlas(hass, d, '0.8.0')
    assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
    assert ir.async_get(hass).async_get_issue('wattlas', 'genstart') is not None, 'genstart mangler'
    return hass, cfg, entry


def automationer(hass):
    return {s.entity_id for s in hass.states.async_all('automation') if not s.attributes.get('restored') and s.state != 'unavailable'}


async def panel_og_genindlaes():
    """Fund 7/10 og 8/29/41: i vinduet."""
    hass, cfg, entry = await vindue()
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists(), 'pakkerne flyttes først ved nedlukningen'
    for dom in ('script', 'automation', 'input_boolean'):  # (fx et script eller en automation gemt i UI'et; Udviklerværktøjer → YAML)
        foer = automationer(hass)
        await hass.services.async_call(dom, 'reload', blocking=True)
        await hass.async_block_till_done()
        assert hass.services.has_service('script', 'emhass_reguler') and st(hass, GL['styring']) == 'on', (dom, 'de gamle pakker er væk')
        assert automationer(hass) == foer and 'automation.emhass_hovedafbryder' in foer, (dom, foer ^ automationer(hass))
    # nogen regulerer stadig: den gamle periodiske regulering kører sit script
    foer = hass.states.get('script.emhass_reguler').attributes.get('last_triggered')
    await hass.services.async_call('automation', 'trigger', {'entity_id': 'automation.emhass_reguler_periodisk', 'skip_condition': True}, blocking=True)
    assert await vent(hass, lambda: hass.states.get('script.emhass_reguler').attributes.get('last_triggered') not in (None, foer)), 'reguleringen kørte ikke'
    print('vinduet: script/automation/input_boolean.reload – de gamle pakker regulerer stadig: OK')
    # panelet/egne automationer: grænser, tekster og valg går videre til de gamle hjælpere (fx en sænket fasegrænse)
    for dom, tj, e, v, gl in (('number', 'set_value', 'number.wattlas_fase_graense_a', 13, '13.0'), ('text', 'set_value', 'text.wattlas_besked_handling', 'notify.x', 'notify.x'),
                              ('select', 'select_option', 'select.wattlas_lader_tilstand', 'stop', 'stop')):
        await hass.services.async_call(dom, tj, {'entity_id': e, 'value' if dom != 'select' else 'option': v}, blocking=True)
        assert st(hass, 'input_' + e) == gl and st(hass, e) == gl, (e, st(hass, 'input_' + e), st(hass, e))
    # … og den nye hovedafbryder slås fra → den gamle giver inverteren tilbage
    await netlad(hass)
    await hass.services.async_call('switch', 'turn_off', {'entity_id': STYRING}, blocking=True)
    assert st(hass, GL['styring']) == 'off' and st(hass, STYRING) == 'off', 'den nye hovedafbryder går videre til den gamle'
    assert await vent(hass, lambda: not netlader(hass) and st(hass, GL['overtaget']) == 'off'), \
        ('inverteren givet tilbage af 0.8.0', st(hass, f'switch.{P}_battery_grid_charging'), st(hass, GL['overtaget']))
    print('vinduet: switch.emhass_styring_aktiv fra → selvforbrug (0.8.0\'s hovedafbryder): OK')
    # en Konfigurer, der lægger filer, venter til genstarten (ellers flyttede den pakkerne midt i vinduet)
    CF = sys.modules['custom_components.wattlas.config_flow']
    assert 'Genstart' in (await CF._laeg_filer(hass, dict(entry.data)) or ''), 'Konfigurer i vinduet'
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists()
    # nedlukning: pakkerne flyttes, versionen gemmes
    K = sys.modules['custom_components.wattlas.kerne']
    await hass.async_stop()
    assert not (cfg / 'packages/wattlas').exists() and list(cfg.glob('wattlas_backup_*/packages_wattlas/emhass_forbindelse.yaml')), 'flyttet ved nedlukningen'
    assert 'packages:' in (cfg / 'configuration.yaml').read_text(encoding='utf-8'), 'configuration.yaml røres ikke (1.1.7: reparationen viser linjen)'
    import json
    gemt = json.loads((cfg / '.storage/core.config_entries').read_text(encoding='utf-8'))['data']['entries']
    d = next(e['data'] for e in gemt if e['domain'] == 'wattlas')
    assert d['version'] == K.VERSION, ('versionen gemt på disken', d['version'])
    print('nedlukning: pakkerne flyttet, versionen gemt: OK')
    return cfg, d


async def anden_opstart(cfg, d):
    """Anden opstart (samme /config): ingen pakker – Python styrer."""
    hass = await ny_hass(cfg)
    conf = await ha_config.async_hass_config_yaml(hass)
    assert 'script' not in conf and 'automation' not in conf, 'ingen pakker'
    entry = await wattlas(hass, d, d['version'])
    K, KO = sys.modules['custom_components.wattlas.kerne'], sys.modules['custom_components.wattlas.kontrol']
    K.VENT_S, KO.VENT_S = 2, 2
    await F.overtag(hass)
    await netlad(hass)
    await til(hass, STYRING, False)
    assert await vent(hass, lambda: not netlader(hass) and st(hass, OVERTAGET) == 'off'), 'Python giver tilbage'
    print('anden opstart: Python styrer: OK')
    return hass, entry


async def nedgrader(hass, cfg, entry, stopper=False):
    """Fund 11: Markedspladsen henter 0.8.0, mens denne version styrer (netladning i gang). Med stopper=True: genstartet, før tjekket nåede det."""
    K = sys.modules['custom_components.wattlas.kerne']
    hass.data.pop(K.FORSOEGT, None); ir.async_delete_issue(hass, 'wattlas', 'nedgradering')
    await til(hass, STYRING)
    await til(hass, OVERTAGET)
    await netlad(hass)
    if stopper:
        NP = sys.modules['custom_components.wattlas.noedstop_plan']
        await NP.gem(hass)  # (planen hos stubben, som den levende kode gemmer hvert minut)
        assert hass.data['wattlas_noedstop'].plan.get('overtaget'), hass.data['wattlas_noedstop'].plan
    mappe = pathlib.Path(K.__file__).parent  # (integrationens mappe – den kørende kode blev indlæst derfra)
    gem = pathlib.Path(tempfile.mkdtemp()) / 'ny'
    shutil.copytree(mappe, gem)
    shutil.copytree(V080, mappe, dirs_exist_ok=True)  # (Markedspladsen skriver den ældre version)
    assert K._paa_disk() == '0.8.0'
    try:
        if stopper:
            hass.set_state(core.CoreState.stopping)
        await K._forbered_opdatering(hass, entry, K.RO_STOP_S if stopper else K.RO_S)  # (filerne er lige skrevet: ingen ventetid ved nedgradering)
        await hass.async_block_till_done()
    finally:
        shutil.rmtree(mappe); shutil.copytree(gem, mappe)
        hass.set_state(core.CoreState.running)
    assert not (cfg / 'packages/wattlas').exists() and not (cfg / 'packages/wattlas_kanal').exists(), 'den ældre versions pakker lægges ikke på plads'
    assert entry.data['version'] == K.VERSION, entry.data['version']
    assert not netlader(hass), ('inverteren givet tilbage', st(hass, f'switch.{P}_battery_grid_charging'))
    assert ir.async_get(hass).async_get_issue('wattlas', 'nedgradering') is not None
    assert st(hass, STYRING) == 'off', 'styringen slået fra (hentes denne version igen, styrer den ikke af sig selv)'
    assert ir.async_get(hass).async_get_issue('wattlas', K.STYRING_FRA) is not None, 'styringen stod til: den gemte reparation (også lige før genstarten)'
    if not stopper:
        assert st(hass, OVERTAGET) == 'off', st(hass, OVERTAGET)
        await til(hass, STYRING)  # audit 4/12 B3: slås styringen til igen, sættes den tilbage på "fra" (den ældre version kan ikke overtage)
        await hass.async_block_till_done()
        assert st(hass, STYRING) == 'off' and st(hass, OVERTAGET) == 'off', ('ældre version hentet: styringen spærret', st(hass, STYRING))
        assert ir.async_get(hass).async_get_issue('wattlas', 'nedgradering').translation_key == 'nedgradering'  # (0.8.0: fjern før genstarten)
        await K._forbered_opdatering(hass, entry)  # (filerne er lagt tilbage: den kørende version ligger på disken igen)
        assert not hass.data.get('wattlas_nedgraderet'), 'den kørende version hentet igen: spærren ryddet'
        # audit 6/12 fund 12: … og reparationen "der er hentet en ældre Wattlas" er væk (den bad om netop det); beskeden om styringen står
        assert ir.async_get(hass).async_get_issue('wattlas', 'nedgradering') is None, 'den kørende version hentet igen: reparationen skal væk'
        assert ir.async_get(hass).async_get_issue('wattlas', K.STYRING_FRA) is not None, 'beskeden om den slukkede styring røres ikke'
        await K._nedgradering(hass, '1.0.0'); await hass.async_block_till_done()  # audit 4/12 B7: en 1.x-tilbagerulning skal blot genstartes
        assert ir.async_get(hass).async_get_issue('wattlas', 'nedgradering').translation_key == 'nedgradering_1x'
        # 1.1.2 (live 6/12): gemt reparation + linje i "Seneste beskeder", der står over en genstart, til brugeren selv slår styringen til
        reg, SB = ir.async_get(hass), 'text.emhass_ui_seneste_besked'
        i = reg.async_get_issue('wattlas', K.STYRING_FRA)
        assert i is not None and i.active and i.is_persistent and st(hass, STYRING) == 'off', i
        assert 'ældre version' in st(hass, SB), st(hass, SB)
        await reg._store.async_save(reg._data_to_save())  # genstart: registeret gemmes og læses igen
        ny = ir.IssueRegistry(hass)
        await ny.async_load()
        assert ny.async_get_issue('wattlas', K.STYRING_FRA).active and not ny.async_get_issue('wattlas', 'nedgradering').active, 'kun den gemte står efter genstarten'
        hass.states.async_set(SB, 'x')
        await K._styring_fra(hass)  # efter starten, styringen stadig fra: linjen står igen
        assert 'ældre version' in st(hass, SB) and reg.async_get_issue('wattlas', K.STYRING_FRA) is not None, st(hass, SB)
        # Fable-review 6/12 fund 5: ingen ny linje, mens den ældre version stadig ligger hentet (beskeden er lige givet) – reparationen står
        hass.states.async_set(SB, 'x'); hass.data['wattlas_nedgraderet'] = '0.8.0'
        await K._styring_fra(hass)
        assert st(hass, SB) == 'x' and reg.async_get_issue('wattlas', K.STYRING_FRA) is not None, ('ældre version stadig hentet: ingen ny linje', st(hass, SB))
        hass.data.pop('wattlas_nedgraderet')
        await til(hass, STYRING)  # brugeren slår selv styringen til: væk
        await hass.async_block_till_done()
        assert st(hass, STYRING) == 'on' and reg.async_get_issue('wattlas', K.STYRING_FRA) is None, 'styringen slået til: reparationen væk'
        ir.async_create_issue(hass, 'wattlas', K.STYRING_FRA, is_fixable=False, is_persistent=True, severity=ir.IssueSeverity.WARNING,
                              translation_key=K.STYRING_FRA)
        await K._styring_fra(hass)  # efter starten med styringen til (slået til i den ældre version): væk
        assert reg.async_get_issue('wattlas', K.STYRING_FRA) is None
        # review 1.1.2 fund 7a: havde brugeren selv styringen fra, slog Wattlas intet fra – ingen gemt reparation og ingen linje
        await til(hass, STYRING, False)
        hass.states.async_set(SB, 'x')
        await K._nedgradering(hass, '1.0.0'); await hass.async_block_till_done()
        assert st(hass, STYRING) == 'off' and reg.async_get_issue('wattlas', K.STYRING_FRA) is None and st(hass, SB) == 'x', \
            ('styringen var fra: ingen besked om, at Wattlas slog den fra', st(hass, SB))
        print('nedgradering: gemt reparation + seneste besked over genstart, væk når styringen slås til: OK')
    print(f'nedgradering{" lige før genstarten" if stopper else ""}: ingen pakker, inverteren givet tilbage, reparation: OK')


async def lader_og_tid():
    """Audit 3/12 B6/B8: i vinduet."""
    hass, cfg, entry = await vindue()
    # audit 3/12 B8: også klokkeslæt, dato og tidspunkt (i husets tidszone – input_datetime gemmer lokal tid uden zone)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    from datetime import date, datetime as dtm
    from homeassistant.util import dt as dt_util
    ferie = dtm(2030, 12, 20, 8, 0, tzinfo=dt_util.get_default_time_zone())
    for dom, e, data, gl in (('time', 'time.wattlas_lader_klar', {'time': '07:30:00'}, '07:30:00'),
                             ('date', 'date.solcelle_start_dato', {'date': date(2025, 7, 9)}, '2025-07-09'),
                             ('datetime', 'datetime.wattlas_ferie_fra', {'datetime': ferie.astimezone(dt_util.UTC)}, '2030-12-20 08:00:00')):
        await hass.services.async_call(dom, 'set_value', {'entity_id': e, **data}, blocking=True)
        g = hass.states.get('input_datetime.' + e.split('.', 1)[1])
        assert g.state == gl, (e, g.state, gl)
    assert hass.states.get('input_datetime.wattlas_ferie_fra').attributes['timestamp'] == ferie.timestamp(), 'samme øjeblik'
    print('vinduet: klokkeslæt, dato og tidspunkt går videre til de gamle hjælpere: OK')
    # audit 3/12 B6: laderen læser de gamle hjælpere i vinduet (0.8.0's kort og egne automationer skriver dem): tilstand, "klar kl.", 100 % og skygge
    L = sys.modules['custom_components.wattlas.lader']
    import types
    await hass.services.async_call('input_select', 'select_option', {'entity_id': 'input_select.wattlas_lader_tilstand', 'option': 'lad_nu'}, blocking=True)
    for e in ('input_boolean.wattlas_lader_tur', 'input_boolean.wattlas_skygge'):
        await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': e}, blocking=True)
    await hass.services.async_call('input_datetime', 'set_datetime', {'entity_id': 'input_datetime.wattlas_lader_klar', 'time': '06:15:00'}, blocking=True)
    hass.states.async_set('sensor.bil_soc', '50')
    hass.states.async_set('binary_sensor.bil_stik', 'on')
    assert (st(hass, 'select.wattlas_lader_tilstand'), st(hass, 'switch.wattlas_lader_tur'), st(hass, 'switch.wattlas_skygge')) == ('fra', 'off', 'off'), "Wattlas' egne står på andet"
    s = L.Styring(hass, types.SimpleNamespace(data={'lader': {'slags': 'entiteter', 'effekt': 'sensor.lader_w', 'strom': 'number.lader_a', 'faser': 3,
                                                               'inde': True, 'bil_soc': 'sensor.bil_soc', 'bil_kwh': 60}}))
    meldt = []
    hass.bus.async_listen('wattlas_lader', lambda ev: meldt.append(ev.data))
    await s._trin()
    await hass.async_block_till_done()
    assert s.tilstand == 'lad_nu' and meldt and meldt[-1]['skygge'] is True and meldt[-1]['klar'] == '06:15', (s.tilstand, meldt[-1:])
    assert s._bil(True, 0.0)[1] == L.logik.bil_rest(50, 100.0, 60.0, 0.0), ('100 % til næste tur', s._bil(True, 0.0))
    s.d = {**s.d, 'status': 'binary_sensor.bil_stik'}
    hass.states.async_set('binary_sensor.bil_stik', 'off')
    await s._trin()
    await hass.async_block_till_done()
    assert st(hass, 'input_boolean.wattlas_lader_tur') == 'off', 'bilen er kørt: "100 % til næste tur" slås fra (den gamle hjælper)'
    print('vinduet: laderen læser tilstand, "klar kl.", 100 % og skygge fra de gamle hjælpere: OK')
    await hass.async_stop(force=True)


async def fjernelse():
    """Fund 10: Wattlas fjernes i vinduet (inverteren træg: 0.8.0's selvforbrug skriver længere end ventetiden)."""
    hass, cfg, entry = await vindue()
    K = sys.modules['custom_components.wattlas.kerne']
    K.VENT_S = 2
    await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': GL['varmtvand']}, blocking=True)
    # (0.8.0's eget kort skriver kun de gamle hjælpere: Wattlas' kopier kan vise andet end det, de gamle pakker styrer efter)
    hass.states.async_set(STYRING, 'off'); hass.states.async_set('switch.wattlas_varmtvand', 'off')
    await netlad(hass)
    INV.forsinkelse = 0.3  # (12 tal × 0,3 s > ventetiden)
    try:
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
    finally:
        INV.forsinkelse = 0.0
    assert not netlader(hass), 'inverteren givet tilbage af 0.8.0'
    assert st(hass, GL['styring']) == 'off' and st(hass, GL['overtaget']) == 'off'
    assert st(hass, GL['varmtvand']) == 'off', 'varmtvandet slået fra i den gamle hjælper'
    i = ir.async_get(hass).async_get_issue('wattlas', 'fjernet')
    assert i and i.translation_key == 'fjernet', i and i.translation_key
    assert not (cfg / 'packages/wattlas').exists(), 'fjernelsen flytter pakkerne'
    print('fjernelse i vinduet: givet tilbage, varmtvand fra, "fjernet": OK')
    await hass.async_stop(force=True)


async def growatt():
    """Fund 41: en kanal med styring i Python (Growatt). I vinduet styrer 0.8.0's kanal-automationer; en fuld genindlæsning af automationerne
    indlæser dem igen (før: de forsvandt, og Python-kanalen tilmeldte sig aldrig – ingen oversatte til inverteren)."""
    g = 'mod_10k'
    hass0 = await F.ny_hass()
    hass0.states.async_set(f'sensor.{g}_battery_soc', '50')
    d = {k: v for k, v in (await opsaet(hass0, 'growatt', f'sensor.{g}_battery_soc')).data.items() if k != 'ny'}
    await hass0.async_stop(force=True)
    cfg = pathlib.Path(tempfile.mkdtemp())
    (cfg / 'configuration.yaml').write_text('homeassistant:\n', encoding='utf-8')
    spec = importlib.util.spec_from_file_location('wattlas080_installer', V080 / 'installer.py')
    inst = importlib.util.module_from_spec(spec); spec.loader.exec_module(inst)
    inst.installer(str(cfg), 'growatt', g, None, '0.8.0')
    hass = await ny_hass(cfg)
    hass.states.async_set(f'sensor.{g}_battery_soc', '50')
    conf = await ha_config.async_hass_config_yaml(hass)
    for dom in (*HJAELPERE, 'template', 'script', 'automation'):
        assert await async_setup_component(hass, dom, conf), dom
    await hass.async_block_till_done()
    await wattlas(hass, d, '0.8.0')
    KS = sys.modules['custom_components.wattlas.kanalstyring']
    foer = automationer(hass)
    assert 'automation.wattlas_growatt_styring' in foer and 'wattlas_growatt_styring' not in hass.data.get(KS.KOERERE, {}), 'i vinduet styrer 0.8.0'
    await hass.services.async_call('automation', 'reload', blocking=True)
    await hass.async_block_till_done()
    assert automationer(hass) == foer, ('Growatts automationer efter automation.reload', foer ^ automationer(hass))
    print('vinduet, Growatt: automation.reload – 0.8.0\'s kanal-automationer styrer stadig: OK')
    await hass.async_stop(force=True)


async def main(valg):
    if not valg or {'vindue', 'nedgrader'} & set(valg):
        cfg, d = await panel_og_genindlaes()
        hass, entry = await anden_opstart(cfg, d)
        await nedgrader(hass, cfg, entry)
        await nedgrader(hass, cfg, entry, stopper=True)
        await hass.async_stop(force=True)
    if not valg or 'lader' in valg:
        await lader_og_tid()
    if not valg or 'fjern' in valg:
        await fjernelse()
    if not valg or 'growatt' in valg:
        await growatt()


asyncio.run(main(sys.argv[1:]))
print('OK')
