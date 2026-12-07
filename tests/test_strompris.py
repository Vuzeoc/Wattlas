# Omskrivningen fase 3 (tvillingtest): husets og batteriets elpriser i Python (strompris.py) giver præcis det samme som skabelonerne fra 0.9.0
# (tests/tvilling/emhass_strompris.yaml) – tilstand, egenskaber og tilgængelighed – på tilfældige tilstande, også med huller og skæve planer.
# Og sensorerne overtager de gamle skabeloners entity_id (historik og automationer bevares). Kør: python tests/test_strompris.py
import asyncio, pathlib, random, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import entity_registry as er
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml
import yaml

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import strompris as SP  # noqa: E402


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    from custom_components.wattlas.hjaelpere import HJAELPERE
    tekst = (REPO / 'tests/tvilling/emhass_strompris.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:  # den gamle skabelon med de nye navne (omskrivningen fase 1) – ellers uændret
        tekst = tekst.replace(h.gammel, h.entity_id)
    gammel = {s['unique_id']: s for s in yaml.safe_load(tekst)['template'][0]['sensor']}
    assert set(gammel) == {b.noegle for b in SP.SENSORER}, 'hver gammel skabelon har sin Python-tvilling'
    rnd = random.Random(7)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        n = rnd.randint(0, 12)
        datoer = [f'2030-01-01T{h:02d}:00:00+01:00' for h in range(n)]
        skaev = lambda d: d if rnd.random() > .05 else 'x' + d  # noqa: E731  – en sjælden række, der ikke passer
        S('sensor.p_batt_forecast', '0', {'battery_scheduled_power': [{'date': d, 'p_batt_forecast': vaelg(rnd.uniform(-6000, 6000), 0, -100, 200, 'unknown')} for d in datoer]})
        if rnd.random() > .1:
            S('sensor.p_grid_forecast', '0', {'forecasts': [{'date': skaev(d), 'p_grid_forecast': vaelg(rnd.uniform(-5000, 9000), 0, None)} for d in datoer]})
        S('sensor.unit_load_cost', '0', {'unit_load_cost_forecasts': [{'date': skaev(d), 'unit_load_cost': round(rnd.uniform(0, 4), 3)} for d in datoer[:rnd.randint(0, n)] or datoer]})
        S('sensor.unit_prod_price', '0', {'unit_prod_price_forecasts': [{'date': d, 'unit_prod_price': 0.5} for d in datoer]})
        S('binary_sensor.emhass_ui_plan_frisk', vaelg('on', 'off', 'unavailable'))
        for e, v in (('number.wattlas_solcelle_slid', vaelg(0.1, 0.05, 'unknown')), ('number.wattlas_slid', vaelg(0.25, 0, 0.4, 'unavailable')),
                     ('sensor.emhass_m_load_w_totalpower', vaelg(rnd.uniform(0, 8000), 30, 'unknown')),
                     ('sensor.emhass_m_grid_out_total_power', vaelg(rnd.uniform(-6000, 8000), -60, 'unavailable')),
                     ('sensor.emhass_m_battery_output_w_power', vaelg(rnd.uniform(-5000, 5000), 0)),
                     ('sensor.emhass_ui_koebspris', vaelg(round(rnd.uniform(0.5, 4), 3), 'unknown')), ('sensor.emhass_ui_salgspris', vaelg(round(rnd.uniform(-0.2, 1.5), 3), 'unknown')),
                     ('sensor.batteri_brugspris', vaelg(round(rnd.uniform(0.3, 3), 2), 'unknown', 'unavailable')),
                     ('sensor.batteri_pris_med_slid', vaelg(round(rnd.uniform(0.3, 3), 2), 'unknown')), ('sensor.batteri_kontantpris', vaelg(round(rnd.uniform(0, 3), 2), 'unavailable'))):
            if rnd.random() > .05:
                S(e, str(v))
        if rnd.random() > .1:
            r = {k: vaelg(round(rnd.uniform(0, 20), 3), 0, 0.01) for k in ('grid_kwh', 'other_kwh', 'grid_cost')}
            if rnd.random() < .1:
                del r['grid_cost']
            S('sensor.emhass_besparelse_regnskab', '1', {'regnskab': r})
        else:
            S('sensor.emhass_besparelse_regnskab', '1', {'regnskab': vaelg(None, 'tekst')})

    ens = fejlede = 0
    for runde in range(600):
        tilfaeldig()
        L = SP.Laeser(hass)
        for b in SP.SENSORER:
            g = gammel[b.noegle]
            ok_gl = Template(g['availability'], hass).async_render() if 'availability' in g else True
            v, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            try:
                v_gl = Template(g['state'], hass).async_render()
            except TemplateError:  # bevidst forskel: skabelonen fejlede (fx et felt, der mangler i regnskabet) = utilgængelig; Python regner feltet som 0
                fejlede += 1
                continue
            assert v == v_gl or (v is None and v_gl in (None, 'None')), (runde, b.noegle, v, v_gl)
            for k, skabelon in (g.get('attributes') or {}).items():
                a_gl = Template(skabelon, hass).async_render()
                assert attr.get(k) == a_gl, (runde, b.noegle, k, attr.get(k), a_gl)
            ens += 1
    assert ens > 1000 and fejlede < ens / 10, (ens, fejlede)
    print(f'Elpriserne i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger, {fejlede} hvor skabelonen fejlede): OK')

    # registreringen: den gamle skabelon (platform template) fjernes, så Wattlas' sensor får samme entity_id; en kørende skabelon røres ikke
    from custom_components.wattlas.kerne import _fra_skabeloner
    from custom_components.wattlas.sensor import BeregnetSensor
    for e in list(hass.states.async_entity_ids()):  # de tilfældige runders tilstande ville optage navnene
        hass.states.async_remove(e)
    reg = er.async_get(hass)
    for b in SP.SENSORER:
        reg.async_get_or_create('sensor', 'template', b.noegle, suggested_object_id=b.noegle)
    S('sensor.hus_strompris_kontant', '1.2')  # kører stadig (gamle pakker i hukommelsen)
    S('sensor.batteri_brugspris', 'unavailable', {'restored': True})  # efter genstarten: kun registreringen er tilbage
    hass.states.async_remove('sensor.batteri_kontantpris')
    gl_id = reg.async_get('sensor.batteri_brugspris').id
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'template', 'batteri_brugspris') is None and reg.async_get_entity_id('sensor', 'template', 'batteri_kontantpris') is None
    # flyttet, ikke slettet: samme registrering (gemt tilstand, brugerens navn og område følger med)
    assert reg.async_get('sensor.batteri_brugspris').platform == 'wattlas' and reg.async_get('sensor.batteri_brugspris').id == gl_id
    assert reg.async_get_entity_id('sensor', 'template', 'hus_strompris_kontant') == 'sensor.hus_strompris_kontant', 'en kørende skabelon må ikke fjernes'
    from homeassistant.helpers.entity_component import EntityComponent
    import logging
    from datetime import timedelta
    from homeassistant.helpers.entity_platform import EntityPlatform
    komp = EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=timedelta(seconds=30), entity_namespace=None)  # som i HA: platformen hedder wattlas
    hass.states.async_remove('sensor.batteri_brugspris')
    s = BeregnetSensor(SP.SENSORER[0])
    await komp.async_add_entities([s]); await hass.async_block_till_done()
    assert s.entity_id == 'sensor.batteri_brugspris', s.entity_id
    # genberegnes, når en kilde ændrer sig
    S('binary_sensor.emhass_ui_plan_frisk', 'on')
    S('sensor.p_batt_forecast', '0', {'battery_scheduled_power': [{'date': 'd1', 'p_batt_forecast': -4000}]})
    S('sensor.p_grid_forecast', '0', {'forecasts': [{'date': 'd1', 'p_grid_forecast': 4000}]})
    S('sensor.unit_load_cost', '0', {'unit_load_cost_forecasts': [{'date': 'd1', 'unit_load_cost': 1.0}]})
    S('sensor.unit_prod_price', '0', {'unit_prod_price_forecasts': [{'date': 'd1', 'unit_prod_price': 0.5}]})
    S('number.wattlas_slid', '0.25'); await hass.async_block_till_done()
    assert hass.states.get('sensor.batteri_brugspris').state == str(round(1.0 / 0.9025 + 0.25, 2)), hass.states.get('sensor.batteri_brugspris')
    S('binary_sensor.emhass_ui_plan_frisk', 'off'); await hass.async_block_till_done()
    assert hass.states.get('sensor.batteri_brugspris').state == 'unavailable'
    # en sensor, der fik "_2" (skabelonen kørte stadig), får sit rigtige navn, når det er ledigt
    reg.async_get_or_create('sensor', 'wattlas', 'batteri_kontantpris', suggested_object_id='batteri_kontantpris_2')
    # findes Wattlas' "_2" allerede (skabelonen kørte ved sidste opstart), fjernes den døde skabelon, og "_2" får det rigtige navn
    reg.async_remove('sensor.batteri_pris_med_slid')  # (flyttet ovenfor)
    reg.async_get_or_create('sensor', 'template', 'batteri_pris_med_slid', suggested_object_id='batteri_pris_med_slid')
    reg.async_get_or_create('sensor', 'wattlas', 'batteri_pris_med_slid', suggested_object_id='batteri_pris_med_slid_2')
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'wattlas', 'batteri_pris_med_slid') == 'sensor.batteri_pris_med_slid'
    assert reg.async_get_entity_id('sensor', 'template', 'batteri_pris_med_slid') is None
    # hus_strompris_kontant: skabelonen kører stadig (sat ovenfor), så Wattlas' "_2" venter, og skabelonen røres ikke
    reg.async_get_or_create('sensor', 'wattlas', 'hus_strompris_kontant', suggested_object_id='hus_strompris_kontant_2')
    _fra_skabeloner(hass)
    assert reg.async_get_entity_id('sensor', 'wattlas', 'batteri_kontantpris') == 'sensor.batteri_kontantpris'
    assert reg.async_get_entity_id('sensor', 'wattlas', 'hus_strompris_kontant') == 'sensor.hus_strompris_kontant_2', ('optaget: venter', reg.async_get_entity_id('sensor', 'wattlas', 'hus_strompris_kontant'))
    assert reg.async_get_entity_id('sensor', 'template', 'hus_strompris_kontant') == 'sensor.hus_strompris_kontant'
    # … og platformen opretter ikke en sensor, hvis navn en kørende skabelon har (ellers "_2")
    from custom_components.wattlas import sensor as SEN
    tilfoejet = SEN._nye(hass)
    tilfoejet = [x for x in tilfoejet if hasattr(x, '_b')]  # (1.1.3: batterisalgets tællere har ingen beskrivelse)
    assert 'hus_strompris_kontant' not in [x._b.noegle for x in tilfoejet] and 'hus_strompris_nu' in [x._b.noegle for x in tilfoejet], [x._b.noegle for x in tilfoejet]
    print('Sensorerne overtager skabelonernes entity_id og genberegnes: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
