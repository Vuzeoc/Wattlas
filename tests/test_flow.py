# Wattlas' opsætning, overførsel af indstillinger, opdatering og fjernelse i en rigtig (minimal) Home Assistant.
# Kør: python tests/test_flow.py   (kræver: pip install homeassistant)
import asyncio, json, os, pathlib, shutil, sys, tempfile, time, types
from unittest.mock import patch
if sys.platform == 'win32':  # Home Assistant importerer to moduler, der kun findes på Linux
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import datetime, timedelta
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import entity_registry as er_reg
from homeassistant.helpers import issue_registry as ir

REPO = pathlib.Path(__file__).parent.parent
TAL = {'batteri': {'batteri_kwh': 20, 'maks_ladeeffekt_w': 10000, 'maks_afladeeffekt_w': 10000, 'maks_ladestroem_a': 200,
                   'maks_afladestroem_a': 200, 'maks_netladestroem_a': 100, 'maks_netladeeffekt_w': 6000},
       'elnet': {'fase_graense_a': 16, 'import_graense_w': 11000, 'maks_netimport_w': 9000, 'maks_eksport_w': 6000},
       'netselskab': {'netselskab': 'manuel'},
       'priser': {'nettarif_lav': 0.1, 'nettarif_hoej': 0.3, 'nettarif_spids': 0.9, 'elafgift': 0.8}}
STYRING, OVERTAGET = 'switch.emhass_styring_aktiv', 'switch.emhass_har_overtaget'
GENSTART, FLYT = 'wattlas_genstart_mangler', 'wattlas_flyt_ved_stop'


async def ny_hass(conf):
    cfg = pathlib.Path(tempfile.mkdtemp())
    (cfg / 'configuration.yaml').write_text(conf, encoding='utf-8')
    shutil.copytree(REPO / 'custom_components', cfg / 'custom_components')
    hass = core.HomeAssistant(str(cfg))
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    hass.config.language = 'da'
    hass.config.skip_pip = True  # testen installerer ikke Python-pakker (fx app-oversigtens), som en rigtig HA har i forvejen
    hass.config.components.add('repairs')  # rigtig HA har den altid (default_config); her uden http-server
    hass.set_state(core.CoreState.running)
    t0 = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    hass.states.async_set('sensor.energi_data_service', '1.5', {'raw_today': []})  # sensor.wattlas_spotpris regnes af integrationen (kilder.py)
    hass.states.async_set('binary_sensor.workday_sensor', 'on')
    hass.states.async_set('sensor.helios_power_now', '0', {'forecast': [{'datetime': (t0 + timedelta(minutes=15 * i)).isoformat(), 'watts': 0} for i in range(96)]})
    hass.states.async_set('weather.test', 'sunny', {'temperature': 5})
    return hass, cfg


async def opsaet(hass, kanal, inverter, inv2=None):
    """Går hele opsætningen igennem, som brugeren gør det i vinduet."""
    hass.states.async_set(inverter, '0')
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': kanal})
    r = await fm.async_configure(r['flow_id'], {'inverter': inverter, 'inverter2': bool(inv2)})
    if inv2:
        assert r['step_id'] == 'inverter2', r
        fejl = await fm.async_configure(r['flow_id'], {'inverter2_tilslutning': 'ac'})  # AC uden sensor skal afvises
        assert fejl['errors'] == {'inverter2_effekt': 'mangler_effekt'}, fejl
        fejl = await fm.async_configure(r['flow_id'], {**inv2, 'inverter2_navn': 'SMA "stor"'})  # navnet skrives i YAML
        assert fejl['errors'] == {'inverter2_navn': 'navn_tegn'}, fejl
        r = await fm.async_configure(r['flow_id'], inv2)
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        assert r.get('step_id') == t, r
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()


def alle_tilstande(hass):
    return json.dumps([s.as_dict() for s in hass.states.async_all()], default=str)


def issue(hass, navn):
    return ir.async_get(hass).async_get_issue('wattlas', navn)


def fang_kald(hass, selvforbrug=True):
    """Erstatter hjælpernes tjenester og husker kaldene. turn_off slår også 'har overtaget' fra, som hovedafbryderen gør –
    undtagen med selvforbrug=False, som svarer til en inverter, der ikke svarer."""
    kald = []

    async def fang(call):
        e = call.data.get('entity_id'); e = e[0] if isinstance(e, list) and len(e) == 1 else e  # (en liste med ét navn = navnet)
        kald.append((call.domain, call.service, e, call.data.get('value')))
        if call.service == 'turn_off':
            hass.states.async_set(STYRING, 'off')
            if selvforbrug:
                hass.states.async_set(OVERTAGET, 'off')
    for dom, tj in (('input_number', 'set_value'), ('input_text', 'set_value'), ('input_boolean', 'turn_on'), ('input_boolean', 'turn_off'),
                    ('number', 'set_value'), ('text', 'set_value'), ('switch', 'turn_on'), ('switch', 'turn_off'), ('select', 'select_option')):
        hass.services.async_register(dom, tj, fang)
    return kald


async def genindlaes(hass, genstart=False):
    """Indlæser integrationen igen. genstart=True svarer til, at Home Assistant er genstartet (hukommelsen er tom)."""
    if genstart:
        hass.data.pop(GENSTART, None); hass.data.pop(FLYT, None)
    entry = hass.config_entries.async_entries('wattlas')[0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return hass.config_entries.async_entries('wattlas')[0]


async def nedluk(hass):
    """Nedlukningen (testens HA kører videre): en ældre versions pakker flyttes først dér (fund 8 – i vinduet før genstarten kører de)."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    return hass.config_entries.async_entries('wattlas')[0]


async def main():
    W = None  # integrationens modul, når det er indlæst

    # A: Deye, én inverter → overførsel én gang → fjernelse → tilføjet igen uden genstart
    hass, cfg = await ny_hass('homeassistant:\n  name: Test\n')
    await opsaet(hass, 'deye', 'sensor.min_inverter_pv_power')
    W = sys.modules['custom_components.wattlas.kerne']  # (fase 8: resten bag stubben)
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert issue(hass, 'genstart') is not None
    assert entry.data['tal']['slid'] == 0.25, 'slidprisen skal være forudfyldt'
    assert (cfg / 'configuration.yaml').read_text(encoding='utf-8') == 'homeassistant:\n  name: Test\n' and not (cfg / 'packages').exists(), \
        'fase 8: Wattlas skriver intet i /config'
    r = await hass.config_entries.flow.async_init('wattlas', context={'source': 'user'})
    assert r['type'] == 'abort', 'kun én opsætning'
    kald = fang_kald(hass)  # "efter genstart": hjælperne findes nu (tomme)
    hass.states.async_set('binary_sensor.wattlas_konfigureret', 'off')
    hass.states.async_set('number.wattlas_batteri_kwh', '0.0')
    hass.states.async_set('number.wattlas_slid', '0.0')
    hass.states.async_set('number.wattlas_fase_graense_a', '18.0')  # en gammel værdi (fjern + tilføj): den nye opsætning (16) vinder
    hass.states.async_set('switch.emhass_fuld_opladning', 'off')
    entry = await genindlaes(hass, genstart=True)
    assert ('number', 'set_value', 'number.wattlas_batteri_kwh', 20) in kald
    assert ('number', 'set_value', 'number.wattlas_slid', 0.25) in kald
    assert ('number', 'set_value', 'number.wattlas_fase_graense_a', 16) in kald, 'ny opsætning: det tastede vinder over en gammel værdi'
    assert 'ny' not in entry.data, 'kun første overførsel'
    assert not any('wattlas_emhass_' in str(k[2]) or 'hemmelig123' in str(k[3]) for k in kald), 'nøgle og adresse må ikke sættes som tilstand'
    assert ('switch', 'turn_on', 'switch.emhass_fuld_opladning', None) in kald
    assert issue(hass, 'genstart') is None
    assert entry.data['emhass_noegle'] == 'hemmelig123' and 'slid' in entry.data['overfoert'], 'nøglen ligger kun i integrationens opsætning'
    assert 'hemmelig123' not in alle_tilstande(hass)
    kald.clear()
    await genindlaes(hass, genstart=True)
    assert not kald, 'indstillingerne overføres kun én gang'
    # en senere version får en ny indstilling med standardværdi: den skal nå en opsætning, der allerede er overført
    W.STANDARD['ny_ting'] = 5
    hass.states.async_set('input_number.wattlas_ny_ting', '0.0')
    entry = await genindlaes(hass, genstart=True)
    assert kald == [('input_number', 'set_value', 'input_number.wattlas_ny_ting', 5)], kald
    assert 'ny_ting' in entry.data['overfoert']
    del W.STANDARD['ny_ting']
    print('A opsætning og overførsel: OK')
    kald.clear()
    assert hass.states.get('switch.wattlas_forbruger1_aktiv') is not None, 'indstillingerne er integrationens egne entiteter'
    from custom_components.wattlas import overvaagning
    vagt = hass.data[overvaagning.VAGT]; vagt.data['dage'] = {'2030-01-01': {'hus': 1.0}}; await vagt.lager.async_save(vagt.data)
    hass.states.async_set(STYRING, 'on'); hass.states.async_set(OVERTAGET, 'on')
    lagre = [pathlib.Path(hass.config.config_dir) / '.storage' / x for x in ('wattlas_haendelser', 'wattlas_overvaagning', 'wattlas_ai')]
    for f in lagre: f.parent.mkdir(exist_ok=True); f.write_text('{}', encoding='utf-8')
    await hass.config_entries.async_remove(entry.entry_id); await hass.async_block_till_done()
    assert not [f.name for f in lagre if f.exists()], 'historikken, overvågningens tal og AI-delens tal slettes også'
    assert await vagt.lager.async_load() is None and not vagt.data['dage'], 'overvågningens målinger følger med ud'
    assert ('switch', 'turn_off', STYRING, None) in kald, 'styringen skal slås fra, før filerne flyttes'
    assert hass.states.get('switch.wattlas_forbruger1_aktiv') is None and er_reg.async_get(hass).async_get('switch.wattlas_forbruger1_aktiv') is None, 'fjernet med integrationen'
    assert er_reg.async_get(hass).async_get('sensor.solcelle_sparet_i_alt') is None, 'sensorerne fjernes også – først efter tilbageleveringen'
    assert not (cfg / 'packages').exists() and not list(cfg.glob('wattlas_backup_*')), 'intet at flytte – intet ligger i /config'
    assert issue(hass, 'fjernet').translation_key == 'fjernet' and not issue(hass, 'fjernet').is_persistent, 'der bedes stadig om genstart'
    print('A fjernelse: OK')
    # tilføjet igen uden genstart: de gamle pakker (og sensoren) lever stadig i hukommelsen
    kald.clear()
    await opsaet(hass, 'deye', 'sensor.min_inverter_pv_power')
    assert issue(hass, 'genstart') is not None, 'der skal stadig bedes om genstart'
    assert hass.states.get('switch.wattlas_forbruger1_aktiv') is not None, 'tilføjet igen: indstillingerne er tilbage'
    assert er_reg.async_get(hass).async_get('sensor.solcelle_sparet_i_alt') is not None, 'tilføjet igen: sensorerne er tilbage'
    assert not kald, ('intet må overføres til de gamle hjælpere', kald)
    await genindlaes(hass)  # "Genindlæs" på integrationen er ikke en genstart
    assert issue(hass, 'genstart') is not None and not kald
    hass.states.async_set('number.wattlas_batteri_kwh', '0.0')
    await genindlaes(hass, genstart=True)
    assert issue(hass, 'genstart') is None and ('number', 'set_value', 'number.wattlas_batteri_kwh', 20) in kald
    print('A tilføjet igen uden genstart: OK')
    # lille maskine: opsætningen advarer om RAM og plads (EMHASS kan vælte HA), men man kan fortsætte (fx EMHASS på en anden maskine)
    CF = sys.modules['custom_components.wattlas.config_flow']
    rigtig_maskine, CF._maskine = CF._maskine, lambda _d: (1.8, 2.0)
    lille, _ = await ny_hass('default_config:\n')
    lille.states.async_set('sensor.min_inverter_pv_power', '0')
    fm = lille.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'deye'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.min_inverter_pv_power', 'inverter2': False})
    liste = (r.get('description_placeholders') or {}).get('liste', '')
    assert r['step_id'] == 'tjek' and '1.8 GB RAM' in liste and '2.0 GB fri plads' in liste and 'forstaaet' in str(r['data_schema'].schema), r
    fm.async_abort(r['flow_id'])
    CF._maskine = rigtig_maskine
    await lille.async_stop(force=True)
    print('A advarsel om lille maskine: OK')
    # den lette hjerne: ingen EMHASS-app, -adresse eller -nøgle i opsætningen; i Konfigurer kan der skiftes til EMHASS (så kræves adresse og nøgle)
    let, _ = await ny_hass('default_config:\n')
    let.states.async_set('sensor.min_inverter_pv_power', '0')
    fm = let.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'deye', 'hjerne': 'let'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.min_inverter_pv_power', 'inverter2': False})
    assert r['step_id'] == 'tjek' and 'lette hjerne' in r['description_placeholders']['liste'], r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    assert r['step_id'] == 'forbindelser' and 'emhass_adresse' not in str(r['data_schema'].schema), r
    r = await fm.async_configure(r['flow_id'], {'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        assert r.get('step_id') == t, r
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    e = let.config_entries.async_entries('wattlas')[0]
    assert e.data['hjerne'] == 'let' and not e.data.get('emhass_noegle'), e.data
    await let.async_block_till_done()
    EM = sys.modules['custom_components.wattlas.emhass']  # 1.1.7: planens sensorer er rigtige entiteter (sensor.py's platform)
    N_ = 4
    await EM._udgiv(let, {'start_ts': 0, 'trin_s': 1800, 'p_pv': [0] * N_, 'p_load': [1] * N_, 'p_batt': [2] * N_, 'soc': [50] * N_, 'p_grid': [0] * N_,
                          'koeb': [1] * N_, 'salg': [0] * N_, 'laster': [], 'total': 0}, '', [], 0)
    reg_ = __import__('homeassistant.helpers.entity_registry', fromlist=['x']).async_get(let)
    assert let.states.get('sensor.p_batt_forecast').state == '2.00' and reg_.async_get('sensor.p_batt_forecast').platform == 'wattlas'
    HI = sys.modules['custom_components.wattlas.historik']
    planer, ur_plan = [], HI._ny_plan

    async def ny_plan(h):
        planer.append(1)
    HI._ny_plan = ny_plan
    om = let.config_entries.options
    r = await om.async_init(e.entry_id)
    assert 'hjerne' in r['menu_options'], r
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'hjerne'})
    fejl = await om.async_configure(r['flow_id'], {'hjerne': 'emhass'})
    assert fejl['type'] == 'form' and fejl['errors'], ('EMHASS uden adresse og nøgle skal afvises', fejl)
    r = await om.async_configure(r['flow_id'], {'hjerne': 'emhass', 'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123'})
    assert r['type'] == 'create_entry', r
    e = let.config_entries.async_entries('wattlas')[0]
    assert e.data['hjerne'] == 'emhass' and e.data['emhass_noegle'] == 'hemmelig123', e.data
    await let.async_block_till_done()
    assert reg_.async_get('sensor.p_batt_forecast') is None and let.states.get('sensor.p_batt_forecast') is None, 'skift til EMHASS: planens sensorer væk'
    assert planer == [1], 'skift af hjerne: ny plan med det samme (ikke først om op til 5 min)'
    HI._ny_plan = ur_plan
    reg_.async_get_or_create('sensor', 'wattlas', 'let_optim_status', suggested_object_id='optim_status')  # (efterladt, fx fra før en genstart)
    assert await let.config_entries.async_reload(e.entry_id)
    await let.async_block_till_done()
    assert reg_.async_get('sensor.optim_status') is None, 'start med EMHASS: den lette hjernes registreringer ryddes'
    # fjernes Wattlas med den lette hjerne: planens sensorer og registreringer går med
    let.config_entries.async_update_entry(e, data={**e.data, 'hjerne': 'let'})
    await EM._udgiv(let, {'start_ts': 0, 'trin_s': 1800, 'p_pv': [0] * N_, 'p_load': [1] * N_, 'p_batt': [2] * N_, 'soc': [50] * N_, 'p_grid': [0] * N_,
                          'koeb': [1] * N_, 'salg': [0] * N_, 'laster': [], 'total': 0}, '', [], 0)
    assert reg_.async_get('sensor.p_batt_forecast')
    await let.config_entries.async_remove(e.entry_id)
    await let.async_block_till_done()
    assert not EM._egne(reg_) and let.states.get('sensor.p_batt_forecast') is None, 'fjernelse: den lette hjernes sensorer væk'
    await let.async_stop(force=True)
    print('A let hjerne i opsætningen og skift i Konfigurer: OK')
    # Workday under et andet navn: Wattlas bruger den og omdøber den IKKE (brugerens egne automationer bruger navnet)
    wd, _ = await ny_hass('default_config:\n')
    wd.states.async_remove('binary_sensor.workday_sensor')
    from homeassistant.helpers import entity_registry as er_wd
    reg = er_wd.async_get(wd)
    reg.async_get_or_create('binary_sensor', 'workday', 'wd-dk', suggested_object_id='workday_sensor_dk')
    wd.states.async_set('binary_sensor.workday_sensor_dk', 'on')
    await opsaet(wd, 'deye', 'sensor.min_inverter_pv_power')
    e = wd.config_entries.async_entries('wattlas')[0]
    assert e.data.get('workday') == 'binary_sensor.workday_sensor_dk', e.data
    assert reg.async_get('binary_sensor.workday_sensor_dk') is not None and reg.async_get('binary_sensor.workday_sensor') is None, 'Workday blev omdøbt'
    await wd.async_stop(force=True)
    print('A Workday under andet navn: bruges, omdøbes ikke: OK')
    await hass.async_stop(force=True)

    # B: Deye + ekstra AC-koblet inverter → opdatering (fra en version med pakker) → opdatering der fejler
    hass, cfg = await ny_hass('homeassistant:\n  packages: !include_dir_named packages\n')
    await opsaet(hass, 'deye', 'sensor.min_inverter_pv_power',
                 {'inverter2_navn': 'SMA', 'inverter2_tilslutning': 'ac', 'inverter2_effekt': 'sensor.sma_power'})
    assert hass.config_entries.async_entries('wattlas')[0].data['inverter2']['effekt'] == 'sensor.sma_power'  # (lægges til i Python: kanal_sensorer)
    from custom_components.wattlas import installer as INST
    assert INST.kort_config(hass.config_entries.async_entries('wattlas')[0].data)['wattlas-styring']['inverter2_prefix'] == 'sma_'
    print('B ekstra AC-inverter: OK')
    fang_kald(hass)
    hass.states.async_set('binary_sensor.wattlas_konfigureret', 'on')
    entry = await genindlaes(hass, genstart=True)
    ny_version = entry.data['version']
    fil = cfg / 'packages/wattlas/emhass_forbindelse.yaml'  # (en ældre versions pakke)
    fil.parent.mkdir(parents=True, exist_ok=True); fil.write_text('# gammel\n', encoding='utf-8')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)  # genstart efter at markedspladsen har hentet en ny version
    assert fil.exists() and entry.data['version'] == '0.0.1', 'i vinduet kører den ældre versions pakker – de flyttes først ved nedlukningen'
    assert issue(hass, 'genstart') is not None, 'efter en opdatering skal brugeren bedes om at genstarte'
    entry = await nedluk(hass)
    assert not fil.exists(), 'den ældre versions pakker flyttes til backup'
    assert entry.data['version'] == ny_version and list(cfg.glob('wattlas_backup_*/packages_wattlas'))
    # efter genstarten: reparationen væk, ingen ny installation, og overførslen har ikke skrevet den gamle version tilbage
    backups = len(list(cfg.glob('wattlas_backup_*')))
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'genstart') is None
    assert entry.data['version'] == ny_version and len(list(cfg.glob('wattlas_backup_*'))) == backups
    print('B opdatering: OK')

    async def tjek_fejler(_hass):
        return types.SimpleNamespace(errors=[types.SimpleNamespace(message='testfejl')])
    CF = sys.modules['custom_components.wattlas.config_flow']  # tjekket ligger i den fælles laeg_paa_plads
    rigtigt_tjek, CF.async_check_ha_config_file = CF.async_check_ha_config_file, tjek_fejler
    await asyncio.sleep(1.1)  # backup-mappen navngives pr. sekund
    fil.parent.mkdir(parents=True, exist_ok=True); fil.write_text('# gammel\n', encoding='utf-8')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    entry = await nedluk(hass)
    assert 'gammel' in fil.read_text(encoding='utf-8'), 'den gamle version skal lægges tilbage'
    assert entry.data['version'] == '0.0.1' and issue(hass, 'opdatering_fejlede') is not None
    assert ir.async_get(hass).async_get_issue('wattlas', 'opdatering_fejlede').is_persistent, 'ved nedlukningen: gemt, så den ses efter genstarten'
    # … også når selve tjekket går i stykker ved opstarten (før: ukontrolleret YAML på disken, og loggen sagde "rullet tilbage")
    async def tjek_i_stykker(_hass):
        raise OSError('tjekket kunne ikke køre')
    CF.async_check_ha_config_file = tjek_i_stykker
    await asyncio.sleep(1.1)
    fil.parent.mkdir(parents=True, exist_ok=True); fil.write_text('# gammel2\n', encoding='utf-8')
    entry = await genindlaes(hass, genstart=True)
    entry = await nedluk(hass)
    assert 'gammel2' in fil.read_text(encoding='utf-8') and entry.data['version'] == '0.0.1', 'nedlukningen rullede ikke tilbage, da tjekket fejlede'
    CF.async_check_ha_config_file = rigtigt_tjek
    print('B opdatering der fejler: OK')
    await hass.async_stop(force=True)

    # C: SunMate → fjernelse, hvor inverteren ikke svarer
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'sunmate', 'number.min_sunmate_timepoint_1_power')
    assert not (cfg / 'packages').exists() and (cfg / 'configuration.yaml').read_text(encoding='utf-8') == 'default_config:\n'
    print('C SunMate: OK')
    fang_kald(hass, selvforbrug=False)
    W.VENT_S = 2
    hass.states.async_set(STYRING, 'on'); hass.states.async_set(OVERTAGET, 'on')
    await hass.config_entries.async_remove(hass.config_entries.async_entries('wattlas')[0].entry_id); await hass.async_block_till_done()
    assert issue(hass, 'fjernet').translation_key == 'fjernet_tjek', 'brugeren skal have at vide, at inverteren ikke svarede'
    print('C fjernelse uden svar fra inverteren: OK')
    await hass.async_stop(force=True)

    # D: Huawei – tre enheder, A-grænser udregnes fra W, og en opdatering bruger de samme enheder
    hass, cfg = await ny_hass('default_config:\n')
    for e in ('sensor.inverter_input_power', 'sensor.batteries_state_of_capacity', 'sensor.power_meter_active_power'):
        hass.states.async_set(e, '0')
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'huawei'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.inverter_input_power', 'inverter2': False})
    assert r['step_id'] == 'huawei', r
    fejl = await fm.async_configure(r['flow_id'], {'batteri': 'sensor.power_meter_active_power', 'maaler': 'sensor.power_meter_active_power'})
    assert fejl['errors'] == {'batteri': 'forkert_entitet'}, fejl
    r = await fm.async_configure(r['flow_id'], {'batteri': 'sensor.batteries_state_of_capacity', 'maaler': 'sensor.power_meter_active_power'})
    assert r['step_id'] == 'tjek', r
    assert 'number.batteries_maximum_discharging_power' in r['description_placeholders']['liste'] or 'entiteter' in r['description_placeholders']['liste']
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['step_id'] == 'batteri' and not any(str(k).endswith('_a') for k in r['data_schema'].schema), 'Huawei spørges ikke om A'
    hb = {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')}
    r = await fm.async_configure(r['flow_id'], hb)
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['ekstra'] == {'min_luna': 'batteries', 'min_hmaaler': 'power_meter'}, entry.data
    assert entry.data['tal']['maks_ladestroem_a'] == 200 and entry.data['tal']['maks_netladestroem_a'] == 120  # 10000/50, 6000/50
    # (fase 7: kanalens navne står i Python – opsætningens tjek kender dem med brugerens prefixer)
    from custom_components.wattlas import installer as INST
    kanal = INST.entiteter_i_kanal('huawei', entry.data['prefix'], entry.data['ekstra'])
    assert 'sensor.batteries_state_of_capacity' in kanal and not any('min_luna_' in x for x in kanal)
    print('D Huawei: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None, 'opdateringen skal kende batteri og elmåler'
    assert entry.data['version'] != '0.0.1' and 'number.batteries_maximum_discharging_power' in \
        INST.entiteter_i_kanal('huawei', entry.data['prefix'], entry.data['ekstra'])
    assert 'sensor.power_meter_active_power' in INST.entiteter_i_kanal('huawei', entry.data['prefix'], entry.data['ekstra'])
    print('D Huawei opdatering: OK')
    await hass.async_stop(force=True)

    # E: Huawei med EMMA (ekstern måler = "_2") – opsætning og opdatering
    hass, cfg = await ny_hass('default_config:\n')
    for e in ('sensor.inverter_input_power', 'sensor.batteries_state_of_capacity', 'sensor.emma_feed_in_power',
              'sensor.emma_phase_a_active_power_2'):
        hass.states.async_set(e, '0')
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'huawei'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.inverter_input_power', 'inverter2': False})
    assert r['step_id'] == 'huawei', r
    fejl = await fm.async_configure(r['flow_id'], {'elmaaler': 'emma', 'batteri': 'sensor.batteries_state_of_capacity',
                                                   'maaler': 'sensor.emma_load_power'})  # en anden EMMA-sensor end Feed in power
    assert fejl['errors'] == {'maaler': 'forkert_emma'}, fejl
    r = await fm.async_configure(r['flow_id'], {'elmaaler': 'emma', 'batteri': 'sensor.batteries_state_of_capacity',
                                                'maaler': 'sensor.emma_feed_in_power', 'ekstern_maaler': True})
    assert r['step_id'] == 'tjek', r
    assert 'sensor.emma_phase_a_active_power_2' in r['description_placeholders']['liste'] or 'entiteter' in r['description_placeholders']['liste'], 'slåede-fra fasesensorer skal nævnes'
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['step_id'] == 'batteri' and not any(str(k).endswith('_a') for k in r['data_schema'].schema), 'EMMA spørges ikke om A'
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['kanal'] == 'huawei_emma' and entry.data['ekstra'] == {'min_luna': 'batteries', 'min_hmaaler': 'emma|_2', 'min_emma': 'emma'}, entry.data
    assert entry.data['tal']['maks_ladestroem_a'] == 200
    from custom_components.wattlas import maalekilde as MK  # målekildens navne er i Python: samme erstatning som installeren
    assert MK.navn(MK.erstatninger(hass), 'sensor.min_hmaaler_phase_a_active_power') == 'sensor.emma_phase_a_active_power_2'
    print('E Huawei med EMMA: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1'
    assert issue(hass, 'genstart') is None, 'D6 5/12: intet flyttet (ingen pakker) – den nye kører allerede alene, ingen ekstra genstart'
    from custom_components.wattlas import installer as INST
    assert 'sensor.emma_feed_in_power' in INST.entiteter_i_kanal('huawei_emma', entry.data['prefix'], entry.data['ekstra'])
    print('E Huawei med EMMA opdatering: OK')
    await hass.async_stop(force=True)

    # G: Growatt (solax_modbus) – én enhed valgt via batteriets SOC, A-grænser fra W, og opdateringen består HA's konfigurationstjek
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    hass.states.async_set('sensor.mod_10k_battery_soc', '50')
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'growatt'})
    fejl = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.weather_temp', 'inverter2': False})
    assert fejl['errors'] == {'inverter': 'forkert_entitet'}, fejl
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.mod_10k_battery_soc', 'inverter2': False})
    assert r['step_id'] == 'tjek' and 'select.mod_10k_vpp_status' in r['description_placeholders']['liste'] or 'entiteter' in r['description_placeholders']['liste'], r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['step_id'] == 'batteri' and not any(str(k).endswith('_a') for k in r['data_schema'].schema), 'Growatt spørges ikke om A'
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['kanal'] == 'growatt' and entry.data['prefix'] == 'mod_10k' and entry.data['tal']['maks_ladestroem_a'] == 200, entry.data
    from custom_components.wattlas import installer as INST
    assert 'number.mod_10k_vpp_power' in INST.entiteter_i_kanal('growatt', entry.data['prefix'])
    print('G Growatt: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'Growatt-kanalen skal bestå konfigurationstjekket'
    print('G Growatt opdatering: OK')
    await hass.async_stop(force=True)

    # G2 (1.1.3): Growatt SPH – valgt via batteriets SOC, A fra W, tidsvinduerne med i opsætningens tjek, og en ny opsætning starter i skygge
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    hass.states.async_set('sensor.sph5k_battery_soc', '50')
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'growatt_sph'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.sph5k_battery_soc', 'inverter2': False})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['step_id'] == 'batteri' and not any(str(k).endswith('_a') for k in r['data_schema'].schema), 'SPH spørges ikke om A'
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['kanal'] == 'growatt_sph' and entry.data['prefix'] == 'sph5k', entry.data
    alle = INST.entiteter_i_kanal('growatt_sph', entry.data['prefix'])
    assert {'time.sph5k_grid_first_time_1_begin', 'select.sph5k_battery_first_time_1', 'sensor.sph5k_rtc', 'number.sph5k_grid_first_discharge_rate'} <= set(alle), alle
    entry = await genindlaes(hass, genstart=True)  # (opsætningens tal overføres efter genstarten – også skygge)
    assert hass.states.is_state('switch.wattlas_skygge', 'on') and 'ny' not in entry.data, ('SPH: en ny opsætning starter i skygge', hass.states.get('switch.wattlas_skygge'))
    await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_skygge'}, blocking=True)
    entry = await genindlaes(hass, genstart=True)
    assert hass.states.is_state('switch.wattlas_skygge', 'off'), 'kun én gang: du slår selv skygge fra, og det huskes efter en genstart'
    print('G2 Growatt SPH: opsætning, tjek og skygge først (én gang): OK')
    await hass.async_stop(force=True)

    # X: SolaX (solax_modbus, X3-Hybrid G4) – valgt via batteriets SOC ("Battery Capacity"), A-grænser fra W (højvolt),
    #    og opdateringen består HA's konfigurationstjek
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    hass.states.async_set('sensor.x3_g4_battery_capacity', '50')
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'solax'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.x3_g4_battery_capacity', 'inverter2': False})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['step_id'] == 'batteri' and not any(str(k).endswith('_a') for k in r['data_schema'].schema), 'SolaX spørges ikke om A'
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['kanal'] == 'solax' and entry.data['prefix'] == 'x3_g4' and entry.data['tal']['maks_ladestroem_a'] == 200, entry.data
    from custom_components.wattlas import installer as INST
    kanalfil = str(INST.entiteter_i_kanal('solax', entry.data['prefix']))
    assert 'button.x3_g4_remotecontrol_trigger_mode_1_7' in kanalfil and 'min_solax' not in kanalfil
    print('X SolaX: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'SolaX-kanalen skal bestå konfigurationstjekket'
    print('X SolaX opdatering: OK')
    await hass.async_stop(force=True)

    # Y: Sofar (solax_modbus, Passive Mode) – valgt via "Battery Capacity Total", A-grænser fra W, opdateringen består tjekket
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    hass.states.async_set('sensor.hyd_battery_capacity_total', '50')
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'sofar'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.hyd_battery_capacity_total', 'inverter2': False})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    from custom_components.wattlas import installer as INST
    kanalfil = str(INST.entiteter_i_kanal('sofar', entry.data['prefix']))
    assert entry.data['prefix'] == 'hyd' and 'button.hyd_passive_update_battery_charge_discharge' in kanalfil and 'min_sofar' not in kanalfil
    print('Y Sofar: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'Sofar-kanalen skal bestå konfigurationstjekket'
    print('Y Sofar opdatering: OK')
    await hass.async_stop(force=True)

    # Z: Solis (solax_modbus, plugin Solis FB00) – valgt via "Remote Dispatch Function Version", opdateringen består tjekket
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    hass.states.async_set('sensor.s6_remote_dispatch_function_version', '1')
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'solis'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.s6_remote_dispatch_function_version', 'inverter2': False})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    r = await fm.async_configure(r['flow_id'], {k: v for k, v in TAL['batteri'].items() if not k.endswith('_a')})
    for t in ('elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    from custom_components.wattlas import installer as INST
    kanalfil = str(INST.entiteter_i_kanal('solis', entry.data['prefix']))
    assert entry.data['prefix'] == 's6' and 'button.s6_apply_remote_dispatch' in kanalfil and 'min_solis' not in kanalfil
    print('Z Solis: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'Solis-kanalen skal bestå konfigurationstjekket'
    print('Z Solis opdatering: OK')
    await hass.async_stop(force=True)

    # SPF: Growatt off-grid via Solar Assistants MQTT – ingen inverter-entitet at vælge, kun et tjek af, at emnerne kommer
    hass, cfg = await ny_hass('default_config:\n')
    fm = hass.config_entries.flow
    CF = sys.modules['custom_components.wattlas.config_flow']
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'spf'})
    assert r['step_id'] == 'spf', r
    r = await fm.async_configure(r['flow_id'], {})
    assert r['errors'] == {'base': 'mqtt_mangler'}, r          # ingen MQTT-integration
    rigtig = CF._sa_svarer

    async def svarer(_hass):
        return None
    CF._sa_svarer = svarer
    r = await fm.async_configure(r['flow_id'], {})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    CF._sa_svarer = rigtig
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    from custom_components.wattlas import installer as INST
    kanalfil = str(INST.entiteter_i_kanal('spf', entry.data['prefix']))
    assert entry.data['prefix'] == 'min_spf' and 'sensor.min_spf_forbrug' in kanalfil and entry.data['tal'].get('maks_ladestroem_a')
    print('SPF via Solar Assistant: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'SPF-kanalen skal bestå konfigurationstjekket'
    print('SPF opdatering: OK')
    await hass.async_stop(force=True)

    # E2: Deye via ESPHome – valgt via PV1 Power, A-grænser spørges om (lavvolt), og opdateringen består konfigurationstjekket
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye_esphome', 'sensor.sun12k_pv1_power')
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['kanal'] == 'deye_esphome' and entry.data['prefix'] == 'sun12k', entry.data
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'ESPHome-kanalen skal bestå konfigurationstjekket'
    print('E2 Deye via ESPHome + opdatering: OK')
    await hass.async_stop(force=True)

    # R: skift af styrekanal (fx Huawei → Growatt) efterlader registreringer; de gamle fjernes, og "_2"-tvillingen får navnet tilbage
    hass, cfg = await ny_hass('default_config:\n')
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    W = sys.modules['custom_components.wattlas.kerne']  # (fase 8: resten bag stubben)
    gammel = reg.async_get_or_create('sensor', 'template', 'wattlas_total_koebt', suggested_object_id='wattlas_total_koebt')
    ny = reg.async_get_or_create('sensor', 'integration', 'wattlas_total_koebt', suggested_object_id='wattlas_total_koebt')
    assert ny.entity_id == 'sensor.wattlas_total_koebt_2', ny.entity_id  # sådan ser fejlen ud
    hass.states.async_set(ny.entity_id, '1.2')
    reg.async_get_or_create('automation', 'automation', 'wattlas_skygge_skift', suggested_object_id='wattlas_skygge_skift')
    reg.async_get_or_create('automation', 'automation', 'wattlas_min_egen', suggested_object_id='wattlas_min_egen',
                            disabled_by=er.RegistryEntryDisabler.USER)  # brugerens egen, slået fra: har ingen tilstand
    reg.async_get_or_create('sensor', 'template', 'wattlas_i_dag_ladet', suggested_object_id='wattlas_i_dag_ladet')  # står i filerne
    reg.async_get_or_create('sensor', 'template', 'helt_anden', suggested_object_id='helt_anden')  # ikke Wattlas'
    reg.async_get_or_create('sensor', 'template', 'emhass_min_egen', suggested_object_id='emhass_min_egen')  # brugerens egen EMHASS-sensor
    mq = config_entries.ConfigEntry(version=1, minor_version=1, domain='mqtt', title='MQTT', data={}, options={}, source='user', unique_id='m',
                                    discovery_keys={}, subentries_data=None, disabled_by=config_entries.ConfigEntryDisabler.USER)
    await hass.config_entries.async_add(mq)  # (YAML-MQTT-sensorer hører til MQTT-opsætningen – fund 9; flytningen prøves i test_kanal_sensorer)
    for uid in ('min_spf_soc', 'min_spf_egen'):  # SPF-kanalens mqtt-sensorer, og brugerens egen med samme forstavelse
        reg.async_get_or_create('sensor', 'mqtt', uid, suggested_object_id=uid, config_entry=mq)
    for e in ('sensor.wattlas_total_koebt', 'automation.wattlas_skygge_skift', 'sensor.wattlas_i_dag_ladet', 'sensor.helt_anden',
              'sensor.emhass_min_egen', 'sensor.min_spf_soc', 'sensor.min_spf_egen'):
        hass.states.async_set(e, 'unavailable', {'restored': True})  # sådan står efterladte registreringer efter en genstart
    kendt = sys.modules['custom_components.wattlas.installer'].kendt_tekst()
    assert 'wattlas_skygge_skift' in kendt and 'emhass_min_egen' not in kendt
    ryddet = W._ryd_efterladte(hass, 'unique_id: wattlas_i_dag_ladet\nunique_id: wattlas_total_koebt\n', kendt)
    # (fase 7: kanalernes målinger og tællere er integrationens – står ikke i nogen YAML mere; deres gamle registreringer (mqtt, integration,
    # template) flyttes eller fjernes af kerne._fra_skabeloner, ikke af denne oprydning, som kun kender Wattlas' YAML)
    assert sorted(ryddet) == ['automation.wattlas_skygge_skift'], ryddet
    behold = ('sensor.wattlas_i_dag_ladet', 'sensor.helt_anden', 'automation.wattlas_min_egen', 'sensor.emhass_min_egen', 'sensor.min_spf_egen')
    assert all(reg.async_get(e) for e in behold), [e for e in behold if not reg.async_get(e)]
    assert W._ryd_efterladte(hass, '', kendt) == [], 'uden filer (fx midlertidig fejl) må kun tvillinger ryddes'
    print('R kanalskift rydder efterladte registreringer: OK')
    await hass.async_stop(force=True)

    # D2: en anden database end SQLite (fx MariaDB) giver en advarsel i tjekket – husprognosen og historikken bruger SQLite-SQL
    hass, cfg = await ny_hass('default_config:\n')
    CF = sys.modules['custom_components.wattlas.config_flow']
    rigtig_db, CF._database = CF._database, (lambda _h: 'mysql')
    hass.states.async_set('sensor.min_inverter_pv_power', '0')
    r = await hass.config_entries.flow.async_init('wattlas', context={'source': 'user'})
    r = await hass.config_entries.flow.async_configure(r['flow_id'], {'kanal': 'deye'})
    r = await hass.config_entries.flow.async_configure(r['flow_id'], {'inverter': 'sensor.min_inverter_pv_power', 'inverter2': False})
    CF._database = rigtig_db
    assert r['step_id'] == 'tjek' and 'SQLite' in r['description_placeholders']['liste'], r
    assert CF._database(hass) is None, 'uden recorder kendes databasen ikke – ingen advarsel'
    print('D2 advarsel ved anden database end SQLite: OK')
    await hass.async_stop(force=True)

    # P: to Deye i parallel – slaven vælges i et ekstra trin; samme inverter to gange afvises; opdateringen består konfigurationstjekket
    hass, cfg = await ny_hass('default_config:\n')
    for e in ('sensor.deye_m_pv_power', 'sensor.deye_s_pv_power'):
        hass.states.async_set(e, '0')
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'deye_parallel'})
    r = await fm.async_configure(r['flow_id'], {'inverter': 'sensor.deye_m_pv_power', 'inverter2': False})
    assert r['step_id'] == 'slave', r
    fejl = await fm.async_configure(r['flow_id'], {'slave': 'sensor.deye_m_pv_power'})
    assert fejl['errors'] == {'slave': 'samme_inverter'}, fejl
    r = await fm.async_configure(r['flow_id'], {'slave': 'sensor.deye_s_pv_power'})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['ekstra'] == {'min_slave': 'deye_s'} and entry.data['prefix'] == 'deye_m', entry.data
    from custom_components.wattlas import mellemled as ML  # (fase 7: mellemleddene er integrationens – slaven med brugerens navn)
    assert ML.spec(dict(entry.data))['wattlas_netladestroem']['slave'] == 'number.deye_s_battery_grid_charging_current'
    print('P Deye i parallel: OK')
    # … og i drift (fase 7): målekilden, styrekanalen og målingerne er integrationens egne entiteter og læser brugerens navne
    from custom_components.wattlas import installer as INST, kanaldata
    for e in INST.entiteter_i_kanal('deye_parallel', 'deye_m', {'min_slave': 'deye_s'}):
        x = ('Normal' if e.endswith('device_state') else 'Enabled' if e.endswith('time_of_use') else 'Disabled' if e.startswith('select.')
             else 'off' if e.startswith('switch.') else '55' if e.endswith('_battery') else '230')
        hass.states.async_set(e, x)
    for e in [f'sensor.deye_home_monitor_{s}' for s in kanaldata.MAPPING.values()] + [f'switch.emhass_netladning_p{i}' for i in range(1, 7)]:
        hass.states.async_set(e, 'off' if e.startswith('switch.') else 'Normal' if e.endswith('run_state') else '60' if 'state_of_charge' in e else '230')
    sat = time.time()
    for _ in range(30):  # (målekilden regnes hvert 10. s – vent på en beregning efter, at tallene er sat)
        await asyncio.sleep(.5)
        if (mk := hass.states.get('sensor.emhass_maalekilde')) and float(mk.attributes.get('sample_time') or 0) > sat:
            break
    mk, sk = hass.states.get('sensor.emhass_maalekilde'), hass.states.get('binary_sensor.emhass_styrekanal_ok')
    assert mk.state == 'Solarman' and mk.attributes['values']['battery_soc'] == '55', mk  # (Deyes hjemmemåler først efter 60 s friske målinger)
    assert sk is not None and sk.state == 'on', sk
    await asyncio.sleep(1.5)  # (målingerne regnes igen, når målekilden skifter)
    assert hass.states.get('sensor.emhass_m_battery_soc').state == '55', hass.states.get('sensor.emhass_m_battery_soc')
    hass.states.async_set('switch.deye_s_battery_grid_charging', 'unavailable'); await hass.async_block_till_done()
    assert hass.states.get('binary_sensor.emhass_styrekanal_ok').state == 'off', 'slavens netladning forsvandt: styrekanalen er ikke klar'
    print('P Deye i parallel i drift (målekilde, styrekanal, målinger med brugerens navne): OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'parallel-kanalen skal bestå konfigurationstjekket'
    print('P Deye i parallel opdatering: OK')
    await hass.async_stop(force=True)

    # S: Sonnen – adresse og token i et eget trin (batteriet "svarer" her uden netværk); opdateringen beholder dem
    hass, cfg = await ny_hass('default_config:\n')
    svar = {'kode': 'sonnen_afvist'}
    async def svarer(hass, host, token):
        return svar['kode']
    sys.modules['custom_components.wattlas.config_flow']._sonnen_svarer = svarer
    fm = hass.config_entries.flow
    r = await fm.async_init('wattlas', context={'source': 'user'})
    r = await fm.async_configure(r['flow_id'], {'kanal': 'sonnen'})
    assert r['step_id'] == 'sonnen', r
    fejl = await fm.async_configure(r['flow_id'], {'sonnen_host': '10.0.0.5', 'sonnen_token': 'abcdefgh12'})
    assert fejl['errors'] == {'sonnen_host': 'sonnen_adresse'}, fejl
    fejl = await fm.async_configure(r['flow_id'], {'sonnen_host': 'http://10.0.0.5/', 'sonnen_token': 'abcdefgh12'})
    assert fejl['errors'] == {'base': 'sonnen_afvist'}, fejl
    svar['kode'] = None
    r = await fm.async_configure(r['flow_id'], {'sonnen_host': 'http://10.0.0.5/', 'sonnen_token': 'abcdefgh12'})
    assert r['step_id'] == 'tjek', r
    r = await fm.async_configure(r['flow_id'], {'forstaaet': True})
    r = await fm.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5000', 'emhass_noegle': 'hemmelig123',
                                               'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    for t in ('batteri', 'elnet', 'netselskab', 'priser'):
        r = await fm.async_configure(r['flow_id'], TAL[t])
    assert r['type'] == 'create_entry', r
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['sonnen'] == {'host': 'http://10.0.0.5', 'token': 'abcdefgh12'} and entry.data['prefix'] == 'min_sonnen', entry.data
    # (fase 7: adresse og token bruges fra opsætningen – de står ikke i nogen fil)
    filer = lambda: ''.join(f.read_text(encoding='utf-8') for f in (cfg / 'packages').rglob('*.yaml'))  # noqa: E731
    assert '10.0.0.5' not in filer() and 'abcdefgh12' not in filer() and not (cfg / 'packages/wattlas_kanal/emhass_maalinger.yaml').exists()
    print('S Sonnen: OK')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'opdatering_fejlede') is None and entry.data['version'] != '0.0.1', 'Sonnen-kanalen skal bestå konfigurationstjekket'
    assert entry.data['sonnen']['host'] == 'http://10.0.0.5' and 'abcdefgh12' not in filer(), 'opdateringen mistede adressen'
    print('S Sonnen opdatering: OK')
    # Konfigurer → Sonnen: ny adresse (ny IP fra routeren), tomt token = behold; filerne skrives igen, og der bedes om genstart
    om = hass.config_entries.options
    hass.data.pop(GENSTART, None); ir.async_delete_issue(hass, 'wattlas', 'genstart')
    r = await om.async_init(entry.entry_id)
    assert 'sonnen' in r['menu_options'], r
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'sonnen'})
    svar['kode'] = 'sonnen_svarer_ikke'
    fejl = await om.async_configure(r['flow_id'], {'sonnen_host': 'http://10.0.0.9'})
    assert fejl['errors'] == {'base': 'sonnen_svarer_ikke'} and hass.config_entries.async_entries('wattlas')[0].data['sonnen']['host'] == 'http://10.0.0.5', fejl
    svar['kode'] = None
    r = await om.async_configure(r['flow_id'], {'sonnen_host': 'http://10.0.0.9'})
    assert r['type'] == 'create_entry', r
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['sonnen'] == {'host': 'http://10.0.0.9', 'token': 'abcdefgh12'}, entry.data['sonnen']
    assert '10.0.0.9' not in filer() and 'abcdefgh12' not in filer()
    assert issue(hass, 'genstart') is not None and hass.data.get(GENSTART), 'en ny adresse kræver genstart'
    print('S Sonnen ny adresse i Konfigurer: OK')
    await hass.async_stop(force=True)

    # I: inverter 2 på GEN-porten med Deyes egen måling som effekt – det er ikke inverterens egen sensor, så Teknik får intet prefix.
    #    Konfigurer → Inverter 2: dens egen sensor og relæet; filerne skrives igen, og der bedes om genstart
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye', 'sensor.min_inverter_pv_power',
                 {'inverter2_navn': 'Streng', 'inverter2_tilslutning': 'gen', 'inverter2_effekt': 'sensor.min_inverter_microinverter_power'})
    from custom_components.wattlas import installer as INST
    styr = lambda: INST.kort_config(hass.config_entries.async_entries('wattlas')[0].data)['wattlas-styring']  # noqa: E731
    entry = hass.config_entries.async_entries('wattlas')[0]
    assert entry.data['inverter2']['prefix'] == '' and 'inverter2_prefix' not in styr(), entry.data['inverter2']
    om = hass.config_entries.options
    hass.data.pop(GENSTART, None); ir.async_delete_issue(hass, 'wattlas', 'genstart')
    r = await om.async_init(entry.entry_id)
    assert 'inverter2' in r['menu_options'], r
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'inverter2'})
    r = await om.async_configure(r['flow_id'], {'inverter2_navn': 'Streng', 'inverter2_tilslutning': 'gen', 'inverter2_effekt': 'sensor.min_inverter_microinverter_power',
                                                'inverter2_egen': 'sensor.streng_output_ac_power', 'inverter2_relae': 'switch.streng_relae'})
    assert r['type'] == 'create_entry', r
    assert styr()['inverter2_prefix'] == 'streng_' and styr()['inverter2_relae'] == 'switch.streng_relae', styr()
    assert hass.config_entries.async_entries('wattlas')[0].data['inverter2']['prefix'] == 'streng' and issue(hass, 'genstart') is not None
    r = await om.async_init(entry.entry_id)  # næste gang er den egne sensor udfyldt, så den ikke tabes, når fx kun navnet rettes
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'inverter2'})
    forslag = {str(k): (k.description or {}).get('suggested_value') for k in r['data_schema'].schema}
    assert forslag['inverter2_egen'] == 'sensor.streng_output_ac_power' and forslag['inverter2_relae'] == 'switch.streng_relae', forslag
    om.async_abort(r['flow_id'])
    print('I inverter 2 i Konfigurer: OK')
    await hass.async_stop(force=True)

    # K: Konfigurer – felterne er udfyldt med de nuværende værdier, ændringer skrives til hjælperne og huskes i opsætningen
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye', 'sensor.min_inverter_pv_power')
    kald = fang_kald(hass)
    hass.states.async_set('number.wattlas_fase_graense_a', '16')
    hass.states.async_set('text.wattlas_solprognose_entitet', 'sensor.helios_power_now')
    hass.states.async_set('text.wattlas_vejr_entitet', 'weather.test')
    entry = hass.config_entries.async_entries('wattlas')[0]
    om = hass.config_entries.options
    r = await om.async_init(entry.entry_id)
    assert r['type'] == 'menu' and set(r['menu_options']) == {'hjerne', 'forbindelser', 'batteri', 'elnet', 'netselskab', 'priser', 'elbil', 'lader', 'bil', 'overvaagning', 'ai'}, r
    # 1.1.11: Overvågning – alle felter er valgfri, valgene ligger på opsætningen, og et tomt felt fjerner dem igen
    for valgt, gemt in (({'varmepumpe': 'sensor.vp', 'fravalgt': ['sensor.emhass_m_load_w_totalpower']},) * 2, ({}, {})):
        a = await om.async_configure((await om.async_init(entry.entry_id))['flow_id'], {'next_step_id': 'overvaagning'})
        valg = next(v for k, v in a['data_schema'].schema.items() if str(k) == 'fravalgt').config['include_entities']
        assert a['step_id'] == 'overvaagning' and 'sensor.emhass_m_load_w_totalpower' in valg, valg
        kald.clear()
        a = await om.async_configure(a['flow_id'], valgt)
        assert a['type'] == 'create_entry' and entry.data['overvaag'] == gemt and not kald, (a, entry.data.get('overvaag'), kald)
    # 1.1.11: Spørg AI – man vælger selv sin AI (kun dem, der kan svare med tal og tekst), og et tomt felt slår den fra
    from custom_components.wattlas import ai_overvaagning as AIO
    with patch.dict(sys.modules, {'homeassistant.components.ai_task': None}):  # ingen AI i Home Assistant: vinduet åbner alligevel og henter ikke modulet
        a = await om.async_configure((await om.async_init(entry.entry_id))['flow_id'], {'next_step_id': 'ai'})
        assert a['step_id'] == 'ai' and next(v for k, v in a['data_schema'].schema.items() if str(k) == 'ai').config['filter'] == [{'domain': ['ai_task']}], a
    try:
        import homeassistant.components.ai_task  # noqa: F401
    except ImportError:  # (GitHub har kun selve homeassistant, ikke delenes egne krav)
        sys.modules['homeassistant.components.ai_task'] = types.SimpleNamespace(AITaskEntityFeature=types.SimpleNamespace(GENERATE_DATA=types.SimpleNamespace(value=1)))
    hass.config.components.add('ai_task')
    standard_ai = {'tit': 'manuel', 'ekstra': False, 'maks': 1, 'omfang': 'normal'}
    for valgt, gemt, valg in (({'ai': 'ai_task.min_ai'}, 'ai_task.min_ai', standard_ai), ({'ai': 'ai_task.min_ai', 'tit': 'to_daglige', 'ekstra': True, 'maks': 3.0, 'omfang': 'udvidet'}, 'ai_task.min_ai', {'tit': 'to_daglige', 'ekstra': True, 'maks': 3, 'omfang': 'udvidet'}),
                             ({}, '', {'tit': 'to_daglige', 'ekstra': True, 'maks': 3, 'omfang': 'udvidet'})):
        kald.clear()
        a = await om.async_configure((await om.async_init(entry.entry_id))['flow_id'], {'next_step_id': 'ai'})
        felt = next(v for k, v in a['data_schema'].schema.items() if str(k) == 'ai').config
        assert a['step_id'] == 'ai' and felt['filter'] == [{'domain': ['ai_task'], 'supported_features': [1]}], felt
        assert {m['value'] if isinstance(m, dict) else m for m in next(v for k, v in a['data_schema'].schema.items() if str(k) == 'tit').config['options']} == set(AIO.TIT)
        nulstillet, hass.data[AIO.AI_VAGT] = [], types.SimpleNamespace(forfra=lambda: nulstillet.append(1), gem=lambda: asyncio.sleep(0))
        gl_ai = hass.data[AIO.AI_VAGT]
        a = await om.async_configure(a['flow_id'], valgt)
        assert a['type'] == 'create_entry' and [k[:4] for k in kald] == [('text', 'set_value', 'text.wattlas_ai_entitet', gemt)], (a, kald)
        assert entry.data['ai'] == valg and type(entry.data['ai']['maks']) is int and nulstillet == [1] and hass.data.pop(AIO.AI_VAGT) is gl_ai, (entry.data.get('ai'), nulstillet)
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'elnet'})
    standard = {str(k): k.default() for k in r['data_schema'].schema if callable(getattr(k, 'default', None))}
    assert standard.get('fase_graense_a') == 16.0, standard  # den nuværende værdi, ikke opsætningens
    fejl = await om.async_configure(r['flow_id'], {'fase_graense_a': 0, 'import_graense_w': 11000, 'maks_netimport_w': 11000, 'maks_eksport_w': 9000})
    assert fejl['errors'] == {'fase_graense_a': 'over_nul'}, fejl
    fejl = await om.async_configure(r['flow_id'], {'sikring_a': 16, 'fase_graense_a': 18, 'import_graense_w': 11000, 'maks_netimport_w': 11000, 'maks_eksport_w': 9000})
    assert fejl['errors'] == {'sikring_a': 'sikring_lav'}, fejl
    r = await om.async_configure(r['flow_id'], {'sikring_a': 18, 'fase_graense_a': 18, 'import_graense_w': 11000, 'maks_netimport_w': 11000, 'maks_eksport_w': 9000})
    assert r['type'] == 'create_entry', r
    assert ('number', 'set_value', 'number.wattlas_sikring_a', 18) in kald, kald
    assert ('number', 'set_value', 'number.wattlas_fase_graense_a', 18) in kald, kald
    assert hass.config_entries.async_entries('wattlas')[0].data['tal']['fase_graense_a'] == 18
    # forbindelser: en tom nøgle beholder den nuværende (ingen skrivning til nøgle-hjælperen)
    kald.clear()
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'solprognose': 'sensor.gammel', 'pris': 'sensor.gammel_pris'})
    r = await om.async_init(entry.entry_id)
    r = await om.async_configure(r['flow_id'], {'next_step_id': 'forbindelser'})
    r = await om.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5001', 'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    assert r['type'] == 'create_entry', r
    data = lambda: hass.config_entries.async_entries('wattlas')[0].data  # noqa: E731
    # fund 28: kilderne gemmes også i opsætningen (opstartens pris-tjek, diagnostikken og overførslen efter en ny opsætning læser dem)
    assert data()['solprognose'] == 'sensor.helios_power_now' and data()['vejr'] == 'weather.test' and data()['pris'] != 'sensor.gammel_pris', data()
    assert data()['emhass_noegle'] == 'hemmelig123' and data()['emhass_adresse'] == 'http://emhass:5001'
    assert not [k for k in kald if 'wattlas_emhass_' in k[2]], kald
    # ny nøgle: gemmes i opsætningen – og kun i den gamle hjælper, hvis pakker fra før 0.4.2 stadig kører
    async def skift(noegle):
        hass.states.async_set('text.wattlas_vejr_entitet', 'weather.test')  # (testens falske tjenester skriver ikke selv værdien)
        r = await om.async_init(entry.entry_id)
        r = await om.async_configure(r['flow_id'], {'next_step_id': 'forbindelser'})
        udfyldt = {str(k): k.default() for k in r['data_schema'].schema if callable(getattr(k, 'default', None))}
        assert udfyldt['emhass_adresse'] == 'http://emhass:5001', 'adressen skal komme fra opsætningen, ikke fra en tilstand'
        assert udfyldt.get('vejr') == 'weather.test', 'Konfigurer viser den flyttede indstilling (text.wattlas_vejr_entitet)'
        return await om.async_configure(r['flow_id'], {'emhass_adresse': 'http://emhass:5001', 'emhass_noegle': noegle,
                                                       'solprognose': 'sensor.helios_power_now', 'vejr': 'weather.test'})
    hass.states.async_set('input_text.wattlas_emhass_adresse', 'http://fremmed:1')
    for daarlig in ('kort', 'to linjer\nX-Andet: 1'):
        assert (await skift(daarlig))['errors'] == {'emhass_noegle': 'noegle'}
    hass.states.async_remove('input_text.wattlas_emhass_adresse')
    assert (await skift('ny-noegle-{{ 1 }}"'))['type'] == 'create_entry'
    assert data()['emhass_noegle'] == 'ny-noegle-{{ 1 }}"' and not [k for k in kald if 'noegle' in k[2]], kald
    hass.states.async_set('input_text.wattlas_emhass_noegle', 'gammel-noegle')  # (de gamle pakker kører stadig: genstart mangler)
    hass.states.async_set('input_text.wattlas_emhass_adresse', 'http://gammel:5000')
    kald.clear()
    assert (await skift('nyeste-noegle'))['type'] == 'create_entry'
    assert not [k for k in kald if k[0] == 'input_text'], ('1.1.7, HACS-review: nøglen skrives aldrig i en hjælper (en tilstand)', kald)
    await genindlaes(hass)
    assert data()['emhass_noegle'] == 'nyeste-noegle' and data()['emhass_adresse'] == 'http://emhass:5001', \
        'en nøgle fra Konfigurer mellem de to genstarter overlever – hjælperens gamle overskriver ikke opsætningen'
    assert 'gammel-noegle' not in str(data()), 'kun et aftryk af hjælperens værdi i opsætningen – aldrig nøglen selv'
    for e in ('input_text.wattlas_emhass_noegle', 'input_text.wattlas_emhass_adresse'):  # (genstart med pakkerne liggende: samme værdi, ny last_changed)
        v = hass.states.get(e).state; hass.states.async_remove(e); hass.states.async_set(e, v)
    await genindlaes(hass)
    assert data()['emhass_noegle'] == 'nyeste-noegle', '1.1.8: heller ikke efter en genstart (last_changed = starttiden)'
    hass.states.async_set('input_text.wattlas_emhass_noegle', 'rettet-i-hjaelperen')  # (ændret bagefter: hjælperen er den nyeste)
    await genindlaes(hass)
    assert data()['emhass_noegle'] == 'rettet-i-hjaelperen', 'en senere ændret hjælper overtages stadig'
    hass.states.async_remove('input_text.wattlas_emhass_noegle'); hass.states.async_remove('input_text.wattlas_emhass_adresse')
    # højvolt (A følger W): Konfigurer → Elnet skriver ikke A-grænserne fra opsætningens gamle W (W kan være sænket under Hjælpere)
    hass.config_entries.async_update_entry(entry, data={**data(), 'kanal': 'huawei', 'tal': {**(data().get('tal') or {}), 'maks_netladeeffekt_w': 6000}})
    kald.clear()
    r = await om.async_init(entry.entry_id); r = await om.async_configure(r['flow_id'], {'next_step_id': 'elnet'})
    r = await om.async_configure(r['flow_id'], {'sikring_a': 18, 'fase_graense_a': 18, 'import_graense_w': 11000, 'maks_netimport_w': 11000, 'maks_eksport_w': 9000})
    assert r['type'] == 'create_entry' and not [k for k in kald if k[2] == 'number.wattlas_maks_netladestroem_a'], kald
    print('K Konfigurer: OK')
    await hass.async_stop(force=True)

    # N: EMHASS-nøglen – migrering fra 0.4.1 (nøglen lå i en hjælper), manglende nøgle og selve kaldet til EMHASS
    from aiohttp import ClientSession, web
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers.template import Template
    import yaml
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye', 'sensor.deye_x_pv_power')
    W = sys.modules['custom_components.wattlas.kerne']  # (fase 8: resten bag stubben)
    W.TJEK_S = 10 ** 6
    GL, GLA = 'input_text.wattlas_emhass_noegle', 'input_text.wattlas_emhass_adresse'
    fang_kald(hass)
    hass.states.async_set('binary_sensor.wattlas_konfigureret', 'off')
    entry = hass.config_entries.async_entries('wattlas')[0]
    reg = er.async_get(hass)

    def som_041(tilstand, adresse='http://rettet-i-041:5000', **attr):
        # 0.4.1: nøglen kun i hjælperen, adressen i opsætningen er den fra dengang (0.4.1's Konfigurer rettede kun hjælperen)
        hass.config_entries.async_update_entry(entry, data={**{k: v for k, v in entry.data.items() if k != 'emhass_noegle'},
                                                            'emhass_adresse': 'http://gammel:5000', 'overfoert': ['emhass_adresse', 'emhass_noegle', 'slid']})
        hass.states.async_set(GL, tilstand, attr)
        hass.states.async_set(GLA, adresse, attr)
    # 1) gyldige værdier i de levende hjælpere: flyttes (også før de nye filer lægges på plads)
    som_041('gammel "nøgle" {{x}} 1')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.4.1'})
    rigtig_opdater, set_ved_install = W.installer.opdater, []
    W.installer.opdater = lambda cfg_, data, v: (set_ved_install.append(entry.data.get('emhass_noegle')), rigtig_opdater(cfg_, data, v))[1]
    entry = await genindlaes(hass)
    W.installer.opdater = rigtig_opdater
    assert set_ved_install == ['gammel "nøgle" {{x}} 1'], 'nøglen skal være gemt, før de nye filer lægges på plads'
    assert entry.data['emhass_noegle'] == 'gammel "nøgle" {{x}} 1' and entry.data['emhass_adresse'] == 'http://rettet-i-041:5000'
    assert entry.data['overfoert'] == ['slid'], entry.data['overfoert']
    # rettes hjælperen mellem de to genstarter, er den nye værdi den rigtige
    hass.states.async_set(GL, 'rettet mellem genstarterne')
    entry = await genindlaes(hass)
    assert entry.data['emhass_noegle'] == 'rettet mellem genstarterne'
    # ... og de gamle, døde registreringer ryddes efter genstarten, en levende røres ikke
    for e, uid in ((GL, 'wattlas_emhass_noegle'), (GLA, 'wattlas_emhass_adresse')):
        hass.states.async_remove(e)
        reg.async_get_or_create('input_text', 'input_text', uid, suggested_object_id=uid)
        assert reg.async_get(e) is not None
    hass.states.async_set(GL, 'levende')
    hass.states.async_set(GLA, 'unavailable', {'restored': True})
    entry = await genindlaes(hass, genstart=True)
    assert reg.async_get(GL) is not None and reg.async_get(GLA) is None, 'kun den døde hjælper må fjernes'
    hass.states.async_set(GL, 'unavailable', {'restored': True})
    entry = await genindlaes(hass, genstart=True)
    assert reg.async_get(GL) is None and issue(hass, 'noegle_mangler') is None
    assert 'mellem genstarterne' not in ''.join(f.read_text(encoding='utf-8') for f in cfg.rglob('*.yaml')), 'nøglen må ikke stå i filerne'
    # 2) ingen brugbar nøgle: intet flyttes, og brugeren får besked
    for tilstand, attr in (('', {}), ('unknown', {}), ('unavailable', {}), ('langnok-men-gendannet', {'restored': True})):
        som_041(tilstand, adresse='', **attr)
        entry = await genindlaes(hass, genstart=True)
        assert 'emhass_noegle' not in entry.data and entry.data['emhass_adresse'] == 'http://gammel:5000', tilstand
        assert issue(hass, 'noegle_mangler') is not None
    for e in (GL, GLA):
        hass.states.async_remove(e)
    # kommer nøglen til senere, forsvinder beskeden igen
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'emhass_noegle': 'kom-til-senere'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'noegle_mangler') is None
    hass.config_entries.async_update_entry(entry, data={k: v for k, v in entry.data.items() if k != 'emhass_noegle'})
    # 3) kaldet: nøglen sendes i headeren, svaret er som rest_command's – også ved 401 – og fejl viser aldrig nøglen
    set_, status = [], [200]

    async def svar(req):
        set_.append((req.path, req.headers.get('Authorization'), await req.json()))
        return web.Response(status=status[0], text='svaret')
    app = web.Application(); app.router.add_post('/{sti:.*}', svar)
    runner = web.AppRunner(app); await runner.setup()
    site = web.TCPSite(runner, '127.0.0.1', 0); await site.start()
    port = site._server.sockets[0].getsockname()[1]
    sess = ClientSession()  # HA's egen kræver zeroconf og netværk, som denne minimale HA ikke har
    W.emhass.async_get_clientsession = lambda _hass: sess
    kald_emhass = lambda h='publish-data', **d: hass.services.async_call('wattlas', 'emhass', {'handling': h, 'data': d}, blocking=True, return_response=True)  # noqa: E731

    async def afvist(hvad):
        try:
            await hvad
        except HomeAssistantError as e:
            assert 'hemmelig-9' not in str(e) and e.__cause__ is None
            return str(e)
        raise AssertionError('skulle være afvist')
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'emhass_adresse': f'http://127.0.0.1:{port}/'})
    assert 'mangler' in await afvist(kald_emhass())
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'emhass_noegle': 'hemmelig-9'})
    hass.states.async_set(GLA, 'http://fremmed.invalid:1')  # en tilstand må ikke kunne sende nøglen et andet sted hen
    assert await kald_emhass('naive-mpc-optim', a=[1.5], b=False) == {'status': 200, 'content': 'svaret'}
    assert set_ == [('/action/naive-mpc-optim', 'Bearer hemmelig-9', {'a': [1.5], 'b': False})], set_
    status[0] = 401
    assert (await kald_emhass())['status'] == 401
    await runner.cleanup()
    assert 'svarede ikke' in await afvist(kald_emhass())
    await sess.close()
    try:
        await kald_emhass('../config')
        raise AssertionError('kun de to handlinger må kaldes')
    except __import__('voluptuous').Invalid:
        pass
    assert 'hemmelig-9' not in alle_tilstande(hass)
    # 4) scriptets skabeloner giver det samme indhold som før (dict, ikke tekst)
    trin = []

    def find(x):
        if isinstance(x, dict):
            if x.get('action') == 'wattlas.emhass':
                trin.append(x['data'])
            for v in x.values(): find(v)
        elif isinstance(x, list):
            for v in x: find(v)
    find(yaml.safe_load((REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml').read_text(encoding='utf-8')))  # (planens script før fase 4 – Python = det, test_planlaeg)
    assert [t['handling'] for t in trin] == ['naive-mpc-optim'] * 4 + ['publish-data'] * 2  # planen, storm som hold, uden storm, uden forbruger
    base = {'method_ts_round': 'first', 'continual_publish': False, 'set_use_battery': True, 'number_of_deferrable_loads': 0}
    forbr = {'number_of_deferrable_loads': 1, 'custom_deferrable_forecast_id': [{'entity_id': 'sensor.p_deferrable0', 'unit_of_measurement': 'W', 'friendly_name': 'Wattlas fleksibel forbruger'}]}
    for t, ekstra in zip(trin[4:], ({'publish_prefix': 'hh_'}, {})):
        assert Template(t['data'], hass).async_render({'fb_ekstra': {}}) == {**base, **ekstra}
        assert Template(t['data'], hass).async_render({'fb_ekstra': {**forbr, 'x': 1}}) == {**base, **ekstra, **forbr}
    v = {'hus': {'ok': True, 'liste': [1, 2]}, 'beregning_basis': {'a': True}, 'fb_ekstra': {'b': 1}, 'hh_ekstra': {}, 'storm_ekstra': {'s': 1, 'a': 2}}
    r = Template(trin[0]['data'], hass).async_render(v)
    assert r == {'a': 2, 'load_forecast_method': 'list', 'load_power_forecast': [1, 2], 'b': 1, 's': 1}, ('stormen vinder over basis', r)
    # genforsøg med stormen som "hold niveauet" (samme skabelon), så uden storm (målet kunne ikke nås), men med forbrugeren
    assert Template(trin[1]['data'], hass).async_render(v) == Template(trin[0]['data'], hass).async_render(v)
    # genforsøget uden forbrugerne (EMHASS svarer 400, når opgaven ikke kan løses) beholder stormen og de laster, der er tilbage
    # (elbilen alene, eller ingen – fb_ekstra skæres til før kaldet; se test_forbrugere)
    r = Template(trin[2]['data'], hass).async_render({**v, 'hh_ekstra': {'c': 2}})
    assert r == {'a': 2, 'load_forecast_method': 'list', 'load_power_forecast': [1, 2], 'b': 1, 's': 1, 'c': 2}, r
    assert Template(trin[2]['data'], hass).async_render({**v, 'fb_ekstra': {}})['s'] == 1
    # først til sidst uden storm
    r = Template(trin[3]['data'], hass).async_render(v)
    assert r == {'a': True, 'load_forecast_method': 'list', 'load_power_forecast': [1, 2], 'b': 1}, r
    # startspærren og stop må ikke afhænge af noget, der forsvinder, før inverteren gives tilbage ved fjernelse: ingen af Wattlas'
    # entiteter må følge opsætningen (de forsvinder ved "Genindlæs" og før async_remove_entry). Alle lever til efter tilbageleveringen.
    bundne = [e.entity_id for e in reg.entities.values() if e.platform == 'wattlas' and e.config_entry_id]
    egne = {e.entity_id for e in reg.entities.values() if e.platform == 'wattlas' and not e.config_entry_id}
    assert not bundne, bundne
    from custom_components.wattlas.hjaelpere import HJAELPERE
    from custom_components.wattlas.sensor import SENSORER
    from custom_components.wattlas import kanal_sensorer as KS  # (kanalens sensorer: kun den installerede kanals – og dens tællere)
    alle = {h.entity_id for h in HJAELPERE} | {f'{b.domaene}.{b.noegle}' for b in SENSORER if b.kun is None or b.kun(hass)} | {
        t.entity_id for t in KS.taellere(hass)} | {'sensor.wattlas_total_batterisalg', 'sensor.wattlas_i_dag_batterisalg'}  # (1.1.3: alle kanaler)
    from custom_components.wattlas import mellemled as ML, mellemled_entitet as ME  # (fase 7: styrekanalens mellemled – også uden for opsætningen)
    if ML.for_opsaetning(dict(entry.data)):
        alle |= {f'{ME.domaene(u)}.{u}' for u in ML.NAVNE}
    assert egne == alle, egne ^ alle
    # 5) fjernelse: nøglen forsvinder med opsætningen
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.services.has_service('wattlas', 'emhass') and not hass.config_entries.async_entries('wattlas')
    print('N EMHASS-nøglen: migrering, kald og fjernelse: OK')

    # diagnostik-download: med alt det, fejlsøgning kræver, men uden hemmeligheder, navne og brugerens egne entiteter
    from custom_components.wattlas import diagnostics
    hass, cfg = await ny_hass('homeassistant:\n')
    await opsaet(hass, 'deye', 'sensor.hemmeligvej_12_pv_power', None)
    entry = hass.config_entries.async_entries('wattlas')[0]
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'sonnen': {'host': '10.9.8.7', 'token': 'tok-hemmelig'}})
    hass.states.async_set('binary_sensor.wattlas_konfigureret', 'off', {'mangler': ['number.wattlas_slid'], 'friendly_name': 'Hemmeligt navn'})
    hass.states.async_set('sensor.wattlas_regler', '1', {'regler': [{'navn': 'Hemmelig regel'}]})
    hass.states.async_set('text.wattlas_besked_handling', 'notify.mobile_app_hemmelig')
    hass.states.async_set('person.hemmelig', 'home')
    hass.states.async_set('automation.wattlas_lad_hemmelig_bil', 'on')
    hass.states.async_set('sensor.p_deferrable0', '3000')
    hass.states.async_set('number.wattlas_nettarif_spids', '0.733171')  # tarifferne afslører netselskabet: kun "sat"
    d = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert d['tilstande'].get('number.wattlas_nettarif_spids') == {'sat': True}, d['tilstande'].get('number.wattlas_nettarif_spids')
    r = json.dumps(d, ensure_ascii=False)
    assert '0.733171' not in r
    assert '"kanal": "deye"' in r and 'number.wattlas_slid' in r and '"tal"' in r and 'sensor.p_deferrable0' in r and '"emhass_sat": true' in r, r[:600]
    for ord_ in ('hemmelig', 'Hemmelig', '10.9.8.7', 'http://emhass', 'helios_power_now', 'weather.test'):
        assert ord_ not in r, ord_
    print('D diagnostik uden hemmeligheder: OK')

    # Energi Data Service med tariffer slået til: opsætningen spærrer, og en kørende Wattlas får en reparation
    from custom_components.wattlas.config_flow import priser_fejl
    for attr, fejl in (({}, False), ({'tariffs': None, 'use_cent': False, 'unit': 'kWh'}, False), ({'tariffs': {'tariffs': {'0': .1}}}, True), ({'use_cent': True}, True), ({'unit': 'MWh'}, True)):
        hass.states.async_set('sensor.energi_data_service', '1.5', {'raw_today': [], **attr})
        assert priser_fejl(hass) is fejl, attr
    # ... og moms slået fra i Energi Data Service (issue #6: spotprisen ca. 20 % for lav) – ses kun i dens opsætning (vat); en egen faktor i
    # Wattlas' pris (|1.25) tæller som rettet, og en anden sensor (fx Nordpool, uden opsætning fra Energi Data Service) røres ikke
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.helpers import entity_registry as er_
    for vat, pris, fejl in ((True, 'sensor.eds_moms', False), (False, 'sensor.eds_moms', True), (False, 'sensor.eds_moms|1.25', False), (None, 'sensor.eds_moms', False)):
        ce = ConfigEntry(domain='energidataservice', title='EDS', data={}, options={} if vat is None else {'vat': vat}, version=1, minor_version=1,
                         source='user', unique_id=f'eds{vat}', discovery_keys={}, subentries_data=None)
        hass.config_entries._entries[ce.entry_id] = ce
        reg_ = er_.async_get(hass)
        if reg_.async_get('sensor.eds_moms'):
            reg_.async_remove('sensor.eds_moms')
        hass.states.async_remove('sensor.eds_moms')  # (ellers får den nye registrering "_2")
        assert reg_.async_get_or_create('sensor', 'energidataservice', f'eds{vat}', suggested_object_id='eds_moms', config_entry=ce).entity_id == 'sensor.eds_moms'
        hass.states.async_set('sensor.eds_moms', '1.5', {'raw_today': []})
        assert priser_fejl(hass, pris) is fejl, (vat, pris)
    ce = ConfigEntry(domain='nordpool', title='NP', data={}, options={'vat': False}, version=1, minor_version=1, source='user', unique_id='np',
                     discovery_keys={}, subentries_data=None)  # (Nordpools egen "uden moms" klares af opsætningens hak/faktor)
    hass.config_entries._entries[ce.entry_id] = ce
    assert er_.async_get(hass).async_get_or_create('sensor', 'nordpool', 'np', suggested_object_id='nordpool_x', config_entry=ce).entity_id == 'sensor.nordpool_x'
    hass.states.async_set('sensor.nordpool_x', '1.5', {'raw_today': []})
    assert priser_fejl(hass, 'sensor.nordpool_x') is False
    # audit 7/12 fund 10: tomt prisfelt og ingen sensor.energi_data_service – Energi Data Service findes under integrationens navn
    from custom_components.wattlas import config_flow as CF_
    gl = hass.states.get('sensor.energi_data_service'); hass.states.async_remove('sensor.energi_data_service')
    ui = {}; CF_._kilder(hass, ui)
    assert ui.get('priser') == 'sensor.eds_moms', ui
    hass.states.async_set('sensor.energi_data_service', gl.state, gl.attributes)
    # fund 28: Nordpool i MWh/Wh med opsætningens faktor (|0.001) er rigtig – kun tarifferne kan en faktor ikke rette
    hass.states.async_set('sensor.nordpool_mwh', '1500', {'raw_today': [], 'unit': 'MWh'})
    assert priser_fejl(hass, 'sensor.nordpool_mwh|0.001') is False and priser_fejl(hass, 'sensor.nordpool_mwh') is True
    hass.states.async_set('sensor.eds_t', '1.5', {'raw_today': [], 'tariffs': {'tariffs': {'0': .1}}})
    assert priser_fejl(hass, 'sensor.eds_t|1.25') is True
    # ... og tjekket ved opstart og i diagnostikken ser på den pris, Wattlas bruger (indstillingen, fx skiftet i Konfigurer), ikke opsætningens
    entry = hass.config_entries.async_entries('wattlas')[0]
    # første fulde start efter opsætningen: indstillingen er tom – opsætningens pris tjekkes (og overføres); derefter vinder indstillingen
    await hass.services.async_call('text', 'set_value', {'entity_id': 'text.wattlas_pris_entitet', 'value': ''}, blocking=True)
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'pris': 'sensor.eds_t'})
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'priser_dobbelt') is not None and hass.states.get('text.wattlas_pris_entitet').state == 'sensor.eds_t'
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'pris': 'sensor.nordpool_mwh|0.001'})
    for brugt, fejl in (('sensor.eds_t', True), ('sensor.nordpool_mwh|0.001', False), ('sensor.eds_t|1.25', True), ('sensor.eds_moms', False)):
        await hass.services.async_call('text', 'set_value', {'entity_id': 'text.wattlas_pris_entitet', 'value': brugt}, blocking=True)
        entry = await genindlaes(hass, genstart=True)
        assert (issue(hass, 'priser_dobbelt') is not None) is fejl, brugt
        assert (await diagnostics.async_get_config_entry_diagnostics(hass, entry))['priser_fejl'] is fejl, brugt
    hass2, _ = await ny_hass('homeassistant:\n')
    hass2.states.async_set('sensor.energi_data_service', '1.5', {'raw_today': [], 'tariffs': {'tariffs': {'0': .1}}})
    hass2.states.async_set('sensor.deye_pv_power', '0')
    r = await hass2.config_entries.flow.async_init('wattlas', context={'source': 'user'})
    r = await hass2.config_entries.flow.async_configure(r['flow_id'], {'kanal': 'deye'})
    r = await hass2.config_entries.flow.async_configure(r['flow_id'], {'inverter': 'sensor.deye_pv_power', 'inverter2': False})
    assert r['step_id'] == 'tjek' and 'ren spotpris' in r['description_placeholders']['liste'], r
    r = await hass2.config_entries.flow.async_configure(r['flow_id'], {})
    assert r['step_id'] == 'tjek', r
    await hass2.async_stop(force=True)
    print('D prisvagt: OK')
    await hass.async_stop(force=True)

    # U: én genstart – en nyere version på disken (hentet af Markedspladsen, endnu ikke indlæst) lægges på plads af den
    #    kørende version med den NYE versions installer (fase 8: den rydder kun op – intet lægges i /config). Efter genstarten passer
    #    kode og opsætning, så der ikke skal genstartes igen.
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye', 'sensor.deye_x_pv_power')
    W = sys.modules['custom_components.wattlas.kerne']  # (fase 8: resten bag stubben)
    CF = sys.modules['custom_components.wattlas.config_flow']
    W.TJEK_S = 10 ** 6  # Wattlas' eget minut-tjek må ikke køre i baggrunden samtidig med testens kald (de ville dele samme opdatering)
    entry = await genindlaes(hass, genstart=True)
    her = W.HER  # integrationens mappe på "disken" (den, modulet blev indlæst fra)
    original = pathlib.Path(tempfile.mkdtemp()) / 'wattlas'
    shutil.copytree(her, original, ignore=shutil.ignore_patterns('__pycache__'))

    def hentet(version, alder_s, bevaret=False):
        """Som når Markedspladsen har lagt en ny version i mappen for alder_s sekunder siden (Wattlas' ur flyttes frem: ctime kan ikke
        sættes tilbage). bevaret: en kopi, der bevarer ændringstiden (Samba, cp -p, unzip) – gammel mtime, men skrevet lige nu."""
        m = json.loads((original / 'manifest.json').read_text(encoding='utf-8'))
        (her / 'manifest.json').write_text(json.dumps({**m, 'version': version}), encoding='utf-8')
        for f in her.rglob('*'):
            if f.is_file():
                os.utime(f, (time.time() - (1000 if bevaret else 0),) * 2)
        W.tid = types.SimpleNamespace(time=lambda: time.time() + (0 if bevaret else alder_s))

    async def tjek_fejler(_hass):
        return types.SimpleNamespace(errors=[types.SimpleNamespace(message='testfejl')])

    def backups():
        return len(list(cfg.glob('wattlas_backup_*')))
    try:
        ir.async_delete_issue(hass, 'wattlas', 'genstart')
        hass.data.pop(GENSTART, None)
        # 1) filerne skrives stadig (lige ændret): der ventes
        hentet('9.9.9', 0)
        await W._forbered_opdatering(hass, entry)
        assert entry.data['version'] == W.VERSION and issue(hass, 'genstart') is None, 'en halvt hentet version må ikke lægges på plads'
        # 1b) en kopi, der bevarer ændringstiden (gammel mtime), mens den skrives: der ventes stadig (ctime – på Linux, som Home Assistant kører på)
        if sys.platform != 'win32':
            hentet('9.9.9', 0, bevaret=True)
            await W._forbered_opdatering(hass, entry)
            assert entry.data['version'] == W.VERSION, 'bevarede tidsstempler: ikke lagt på plads halvt'
        # 2) filerne har ligget stille: den nye version lægges på plads nu, og der bedes om én genstart
        hentet('9.9.9', 100)
        await W._forbered_opdatering(hass, entry)
        assert entry.data['version'] == '9.9.9', entry.data['version']
        assert issue(hass, 'genstart') is not None and hass.data.get(GENSTART), 'brugeren skal bedes om (én) genstart, også efter "Genindlæs"'
        assert (cfg / 'configuration.yaml').read_text(encoding='utf-8') == 'default_config:\n' and not (cfg / 'packages').exists()
        # 3) efter genstarten kører den nye kode: opsætningen passer allerede, så der installeres ikke igen og bedes ikke om genstart
        n = backups()
        rigtig, W.VERSION = W.VERSION, '9.9.9'
        ir.async_delete_issue(hass, 'wattlas', 'genstart')
        entry = await genindlaes(hass, genstart=True)
        W.VERSION = rigtig
        assert backups() == n and issue(hass, 'genstart') is None and issue(hass, 'opdatering_fejlede') is None, 'der blev bedt om en genstart mere'
        # 4) genindlæses Wattlas, mens den gamle kode stadig kører, må den ikke "installere" sin egne (gamle) version
        hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.0.1'})
        entry = await genindlaes(hass)
        assert backups() == n and entry.data['version'] == '0.0.1', 'den gamle kode installerede oven i den nye version'
        hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '9.9.9'})
        # 5) en ny version, der ikke består konfigurationstjekket: alt rulles tilbage, og der prøves ikke igen før genstarten
        rigtigt, CF.async_check_ha_config_file = CF.async_check_ha_config_file, tjek_fejler
        hentet('9.9.10', 100)
        await W._forbered_opdatering(hass, entry)
        CF.async_check_ha_config_file = rigtigt
        assert entry.data['version'] == '9.9.9', 'den fejlende version blev ikke rullet tilbage'
        n = backups()
        await W._forbered_opdatering(hass, entry)
        assert backups() == n and hass.data[W.FORSOEGT] == '9.9.10'
        # 6) selve konfigurationstjekket går i stykker: også da rulles der tilbage
        async def i_stykker(_hass):
            raise OSError('tjekket kunne ikke køre')
        rigtigt, CF.async_check_ha_config_file = CF.async_check_ha_config_file, i_stykker
        hentet('9.9.11', 100)
        await W._forbered_opdatering(hass, entry)
        CF.async_check_ha_config_file = rigtigt
        assert entry.data['version'] == '9.9.9', 'der blev ikke rullet tilbage'
        # 7) genstartes der lige efter hentningen (før tjekket har nået det), lægges den på plads, mens HA lukker ned: stadig én genstart
        hentet('9.9.12', 10)
        await W._forbered_opdatering(hass, entry)
        assert entry.data['version'] == '9.9.9', 'filer, der kun har ligget stille i 10 s, må ikke lægges på plads af tjekket'
        from homeassistant.const import EVENT_HOMEASSISTANT_STOP
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert entry.data['version'] == '9.9.12', 'nedlukningen lagde ikke den nye version på plads'
        # Konfigurer (fx Sonnen eller inverter 2), mens en nyere version ligger på disken: den gamle installer må ikke køre
        tekst = await CF._laeg_filer(hass, dict(entry.data))
        assert tekst and 'Genstart' in tekst, tekst
        # 8) reparationens genstartknap: en afvist genstart ("Another job is running") må ikke fjerne reparationen
        from homeassistant.exceptions import HomeAssistantError
        from custom_components.wattlas import repairs as R
        genstartet = []
        async def afvist(_call):
            raise HomeAssistantError('Another job is running for job group home_assistant_core')
        async def ok(_call):
            genstartet.append(1)
        for tj, forventet in ((afvist, 'abort'), (ok, 'create_entry')):
            hass.services.async_register('homeassistant', 'restart', tj)
            fl = R.Genstart(); fl.hass, fl.flow_id, fl.handler = hass, 'x', 'wattlas'
            r = await fl.async_step_confirm({})
            assert r['type'] == forventet, r
        assert r and genstartet == [1]
        print('U én genstart ved opdatering: OK')
    finally:
        shutil.copytree(original, her, dirs_exist_ok=True)
        W.tid = time
    await hass.async_stop(force=True)

    # U2: opdatering fra en version, der styrer gennem sine pakker: den kørende (gamle) kode læser den nye installer fra disken – den rører
    #     intet før genstarten (en genindlæsning af YAML'en ville ellers tage scripts og automationer midt i styringen). Efter genstarten
    #     rydder den nye kode op (pakker til backup) og beder om én genstart mere. configuration.yaml røres aldrig (1.1.7): reparationen
    #     packages_linje viser Wattlas' gamle linje, til brugeren selv har fjernet den.
    hass, cfg = await ny_hass('default_config:\n')
    await opsaet(hass, 'deye', 'sensor.deye_x_pv_power')
    W = sys.modules['custom_components.wattlas.kerne']
    CF = sys.modules['custom_components.wattlas.config_flow']
    entry = await genindlaes(hass, genstart=True)
    (cfg / 'configuration.yaml').write_text('homeassistant:\n  name: Test\n  packages: !include_dir_named packages\n', encoding='utf-8')
    (cfg / 'configuration.yaml.wattlas_20251101-120000').write_text('default_config:\n', encoding='utf-8')  # (Wattlas lagde linjen)
    (cfg / 'packages/wattlas').mkdir(parents=True); (cfg / 'packages/wattlas/emhass_forbindelse.yaml').write_text('script: {}\n', encoding='utf-8')
    conf_foer = (cfg / 'configuration.yaml').read_bytes()
    hass.config_entries.async_update_entry(entry, data={**entry.data, 'version': '0.9.5'})  # (en ældre version end den, der ligger på disken)
    try:
        await CF.laeg_paa_plads(hass, await hass.async_add_executor_job(W._ny_installer), dict(entry.data), W.VERSION)
        raise AssertionError('den gamle kode må ikke rydde op før genstarten')
    except Exception as x:  # noqa: BLE001
        assert type(x).__name__ == 'InstallFejl', repr(x)
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists() and 'packages' in (cfg / 'configuration.yaml').read_text(encoding='utf-8')
    entry = await genindlaes(hass, genstart=True)  # genstart: den nye kode kører – de gamle pakker i hukommelsen styrer til næste genstart
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists() and entry.data['version'] == '0.9.5', 'vinduet: intet flyttes før nedlukningen'
    assert 'Genstart' in (await CF._laeg_filer(hass, dict(entry.data)) or ''), 'Konfigurer i vinduet flytter ikke pakkerne'
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists()
    ur, W._paa_disk = W._paa_disk, (lambda: '0.9.5')  # hentes en anden version i vinduet (her den ældre igen): den har brug for pakkerne
    try:
        entry = await nedluk(hass)
    finally:
        W._paa_disk = ur
    assert (cfg / 'packages/wattlas/emhass_forbindelse.yaml').exists() and entry.data['version'] == '0.9.5', 'en anden version på disken: intet flyttes'
    entry = await genindlaes(hass, genstart=True)
    entry = await nedluk(hass)  # nedlukningen før anden genstart: nu flyttes de
    assert not (cfg / 'packages/wattlas').exists() and (cfg / 'configuration.yaml').read_bytes() == conf_foer, \
        ('oprydningen efter genstarten: configuration.yaml uændret', issue(hass, 'opdatering_fejlede'))
    assert sorted(p.name for p in cfg.glob('configuration.yaml*')) == ['configuration.yaml', 'configuration.yaml.wattlas_20251101-120000'], 'ingen ny fil'
    assert list(cfg.glob('wattlas_backup_*/packages_wattlas/emhass_forbindelse.yaml')) and entry.data['version'] == W.VERSION
    assert issue(hass, 'genstart') is not None, 'én genstart mere (de gamle pakker kører i hukommelsen til da)'
    entry = await genindlaes(hass, genstart=True)
    i = issue(hass, 'packages_linje')
    assert i is not None and i.translation_placeholders == {'linje': '3', 'tekst': 'packages: !include_dir_named packages'}, i
    assert (cfg / 'configuration.yaml').read_bytes() == conf_foer
    (cfg / 'configuration.yaml').write_text('homeassistant:\n  name: Test\n', encoding='utf-8')  # (brugeren fjerner selv linjen)
    entry = await genindlaes(hass, genstart=True)
    assert issue(hass, 'packages_linje') is None, 'reparationen væk, når linjen er fjernet'
    print('U2 opdatering fra en version med pakker: oprydning efter genstarten, reparation for packages-linjen: OK')
    await hass.async_stop(force=True)

    # kortene: én statisk sti og én modul-adresse pr. HA-kørsel (ingen dobbelt indlæsning ved genindlæsning), og adressen fjernes ved unload
    hass, cfg = await ny_hass('default_config:\n')
    stier, urls = [], []

    async def registrer(p):
        stier.extend(p)
    hass.http = types.SimpleNamespace(async_register_static_paths=registrer)
    ægte_add, ægte_rm = W.add_extra_js_url, W.remove_extra_js_url
    W.add_extra_js_url, W.remove_extra_js_url = (lambda h, u: urls.append(u)), (lambda h, u: urls.remove(u))
    hass.config.components.add('frontend')

    async def afmeld(_entry, _platforme):  # (sensorplatformen er ikke sat op i denne lille HA)
        return True
    hass.config_entries.async_unload_platforms = afmeld
    try:
        await W._kort(hass); await W._kort(hass)
        assert len(stier) == 1 and stier[0].url_path == '/wattlas_static' and pathlib.Path(stier[0].path).joinpath('energi-app-card.js').is_file(), stier
        assert urls == [f'/wattlas_static/energi-app-card.js?v={W.KORT_V}'] and W.KORT_V.startswith(W.VERSION + '-'), urls
        await W.async_unload_entry(hass, types.SimpleNamespace(entry_id='x'))
        assert urls == [], 'fjernet ved unload'
        await W._kort(hass)
        assert len(stier) == 1 and len(urls) == 1, 'genindlæst: stien registreres ikke igen, adressen én gang'
        # sidepanelerne: integrationens egne (ingen dashboards i YAML), med kortets opsætning fra opsætningen; fjernes ved unload
        paneler, fjernet = {}, []

        async def registrer_panel(h, **k):
            assert k['frontend_url_path'] not in paneler, 'et panel registreret to gange'
            paneler[k['frontend_url_path']] = k
        ægte_pc, ægte_fe = W.panel_custom, W.frontend
        W.panel_custom = types.SimpleNamespace(async_register_panel=registrer_panel)
        W.frontend = types.SimpleNamespace(async_remove_panel=lambda h, sti, warn_if_unknown=True: (fjernet.append(sti), paneler.pop(sti, None)))
        try:
            await W._paneler(hass, {'kanal': 'deye', 'prefix': 'mit_deye'})
            assert set(paneler) == {'wattlas-energi', 'wattlas-styring'}, paneler
            p = paneler['wattlas-styring']
            assert p['webcomponent_name'] == 'wattlas-panel-v-' + W.KORT_V.replace('.', '-') and p['module_url'] == f'/wattlas_static/wattlas-panel.js?v={W.KORT_V}', p  # (samme navn som ENDELSE i wattlas-panel.js)
            assert p['config']['kort']['inverter_prefix'] == 'mit_deye_' and 'styring' in p['config']['kort']['tabs'], p
            assert pathlib.Path(stier[0].path).joinpath('wattlas-panel.js').is_file(), 'panelets fil skal ligge i integrationens mappe'
            await W._paneler(hass, {'kanal': 'deye', 'prefix': 'mit_deye'})  # genindlæst: de gamle fjernes først, så de ikke kolliderer
            await W.async_unload_entry(hass, types.SimpleNamespace(entry_id='x'))
            assert paneler == {}, 'fjernet ved unload'
        finally:
            W.panel_custom, W.frontend = ægte_pc, ægte_fe
    finally:
        W.add_extra_js_url, W.remove_extra_js_url = ægte_add, ægte_rm
    print('Kortene fra integrationens mappe: OK')
    await hass.async_stop(force=True)

    # F: opdateret uden genstart (koden på disken er nyere end den version, HA læste ved start) → opsætningen beder om genstart
    hass, cfg = await ny_hass('default_config:\n')
    CF = sys.modules['custom_components.wattlas.config_flow']
    rigtig, CF.VERSION = CF.VERSION, '99.0.0'
    r = await hass.config_entries.flow.async_init('wattlas', context={'source': 'user'})
    CF.VERSION = rigtig
    assert r['type'] == 'abort' and r['reason'] == 'install_fejl' and 'Genstart' in r['description_placeholders']['fejl'], r
    print('F opdateret uden genstart: OK')
    await hass.async_stop(force=True)

if __name__ == '__main__':
    asyncio.run(main())
