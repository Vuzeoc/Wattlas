# Omskrivningen fase 3: overblikkets beskeds-sensorer i Python (beskeder.py + binary_sensor.py) = skabelonerne fra 0.9.0
# (tests/tvilling/emhass_overblik.yaml): 1) beregningen på tilfældige tilstande, 2) forsinkelse og gendannelse mod HA's egen skabelon-binærsensor.
# Kør: python tests/test_beskeder.py
import asyncio, dataclasses, pathlib, random, re, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
import yaml
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.helpers import template as T
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import beskeder as BS  # noqa: E402
from custom_components.wattlas.binary_sensor import BinaerSensor  # noqa: E402
from custom_components.wattlas.hjaelpere import HJAELPERE  # noqa: E402


async def ny_hass():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    return hass


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    tekst = (REPO / 'tests/tvilling/emhass_overblik.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:
        tekst = tekst.replace(h.gammel, h.entity_id)
    alle = {s['unique_id']: (k, s) for b in yaml.safe_load(tekst)['template'] if 'triggers' not in b for k in ('sensor', 'binary_sensor')
            for s in (b.get(k) or [])}
    for b in BS.SENSORER:
        k, g = alle[b.noegle]
        sek = lambda d: (d or {}).get('seconds', 0) + 60 * (d or {}).get('minutes', 0)  # noqa: E731
        assert (b.domaene, b.navn, b.ikon, b.enhed, b.device_class, b.til_s, b.fra_s) == (
            k, g['name'], g.get('icon'), g.get('unit_of_measurement'), g.get('device_class'), sek(g.get('delay_on')), sek(g.get('delay_off'))), b.noegle
        assert b.minut == ('now()' in g['state']), b.noegle
        kilder = set(re.findall(r"(?:binary_sensor|input_boolean|input_number|sensor|number|switch|script)\.\w+", g['state'] + g.get('availability', '')))
        kilder = {x for x in kilder if not x.endswith(('_p', '_program_'))}  # sammensatte navne dækkes af b.kilder (alle perioder)
        assert kilder <= set(b.kilder), (b.noegle, kilder - set(b.kilder))
    rnd = random.Random(3)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    TAL = lambda *x: str(vaelg(*x, 'unknown', 'unavailable'))  # noqa: E731

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        for e in (BS.STYRING, BS.OVERTAGET, BS.SKYGGE, BS.FRISK, BS.BRUGBAR, BS.START, BS.HELIOS, 'binary_sensor.wattlas_konfigureret',
                  'input_boolean.emhass_opstart_klar', 'binary_sensor.emhass_styrekanal_ok', 'binary_sensor.emhass_reserveplan_aktiv',
                  'switch.wattlas_netladning', 'binary_sensor.emhass_ui_netdata_ok', *(f'switch.emhass_netladning_p{i}' for i in range(1, 7))):
            S(e, vaelg('on', 'off', 'on', 'unavailable'))
        S('binary_sensor.wattlas_konfigureret', vaelg('on', 'off'), {'mangler': vaelg(None, [], ['number.wattlas_slid', 'text.wattlas_vejr_entitet'])})
        S(BS.PLAN_B, TAL(rnd.uniform(-6000, 6000), 0, 160, -600)); S(BS.PLAN_NET, TAL(rnd.uniform(-100, 100), 0, 40)); S(BS.PLAN_SOC, TAL(rnd.uniform(0, 100), 100))
        S(BS.SOC, TAL(rnd.uniform(0, 100), 10, 50)); S(BS.BATT, TAL(rnd.uniform(-6000, 6000), -50, -400))
        S('sensor.emhass_ui_afladegraense_w', TAL(rnd.uniform(0, 12000), 5000)); S('sensor.emhass_ui_periode_soc', TAL(rnd.uniform(0, 100), 60))
        for i in range(1, 7):
            S(f'number.wattlas_program_{i}_power', TAL(round(rnd.uniform(0, 12000), -2), 5000)); S(f'number.wattlas_program_{i}_soc', TAL(rnd.randint(5, 100)))
        S('sensor.emhass_solproduktion_samlet', TAL(rnd.uniform(0, 9000))); S('sensor.emhass_m_load_w_totalpower', TAL(rnd.uniform(0, 9000)))
        for i in (1, 2, 3):
            S(f'sensor.emhass_ui_fase_{i}', TAL(rnd.uniform(0, 40), 26))
        S('number.wattlas_sikring_a', TAL(0, 25, 35)); S('number.wattlas_fase_graense_a', TAL(16, 20))
        S('sensor.emhass_m_battery_temperature', TAL(rnd.uniform(-5, 50), 46, 4))
        if rnd.random() > .1:
            S('sensor.emhass_m_inverter_status', vaelg('Normal', 'normal', 'Fault', 'Standby', 'unknown', 'unavailable'))
        S('sensor.emhass_ui_energi_uden_soc_aendring', vaelg('1.23', '0', '12', 'unknown', '2.5'), {'mistanke': vaelg(True, False, None, 'true')})

    ens = 0
    for runde in range(500):
        tilfaeldig()
        L = BS.Laeser(hass)
        for b in BS.SENSORER:
            k, g = alle[b.noegle]
            ok_gl = T.Template(g['availability'], hass).async_render() if 'availability' in g else True
            v, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, 'tilgængelig', ok, ok_gl)
            if not ok:
                continue
            v_gl = T.Template(g['state'], hass).async_render()
            if k == 'binary_sensor':
                assert bool(v) == T.result_as_boolean(v_gl), (runde, b.noegle, v, v_gl)
            else:
                assert str(v) == str(v_gl), (runde, b.noegle, v, v_gl)
            for a, skabelon in (g.get('attributes') or {}).items():
                a_gl = T.Template(skabelon, hass).async_render() if '{' in skabelon else skabelon
                assert attr.get(a) == a_gl, (runde, b.noegle, a, attr.get(a), a_gl)
            ens += 1
    assert ens > 3000, ens
    print(f'Beskeds-sensorerne i Python = skabelonerne fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)

    # 2) forsinkelse og gendannelse: Wattlas' binære sensor mod HA's skabelon-binærsensor med samme (korte) forsinkelser og samme forløb
    hass = await ny_hass()
    S = hass.states.async_set
    b = dataclasses.replace(next(x for x in BS.SENSORER if x.noegle == 'emhass_ui_lav_soc'), til_s=0.6, fra_s=0.1)
    _, g = alle['emhass_ui_lav_soc']
    skabelon = {**g, 'unique_id': 'tvilling', 'default_entity_id': 'binary_sensor.tvilling', 'delay_on': {'milliseconds': 600}, 'delay_off': {'milliseconds': 100}}
    S(BS.STYRING, 'on'); S(BS.SOC, '50')
    assert await async_setup_component(hass, 'template', {'template': [{'binary_sensor': [skabelon]}]})
    komp = EntityComponent(__import__('logging').getLogger('test'), 'binary_sensor', hass)
    mig = BinaerSensor(b)
    await komp.async_add_entities([mig]); await hass.async_block_till_done()

    async def vent(s):
        await asyncio.sleep(s); await hass.async_block_till_done()

    def par():
        return hass.states.get('binary_sensor.tvilling').state, hass.states.get('binary_sensor.emhass_ui_lav_soc').state
    # delay_on og delay_off er meget forskellige, så en ombytning ses; et kort blip afbryder forsinkelsen
    forloeb = [('50', 0.1), ('10', 0.3), ('50', 0.2), ('10', 0.8), ('50', 0.05), ('10', 0.1), ('50', 0.3), ('10', 0.8)]
    for soc, s in forloeb:
        S(BS.SOC, soc); await vent(s)
        assert par()[0] == par()[1], (soc, par())
    S(BS.SOC, 'unavailable'); await vent(0.1)
    assert hass.states.get('binary_sensor.emhass_ui_lav_soc').state == 'unavailable' == hass.states.get('binary_sensor.tvilling').state
    print('Forsinkelse (delay_on/delay_off) og utilgængelig som HA\'s skabelon: OK')

    # gendannelse ved opstart (som skabelonen): sidste tilstand 'on' bliver stående, til delay_off er gået – selv om betingelsen er falsk
    from homeassistant.helpers import restore_state
    from homeassistant.util import dt as dt_util
    b2 = dataclasses.replace(b, noegle='tvilling_gendan')
    restore_state.async_get(hass).last_states_by_entity_id['binary_sensor.tvilling_gendan'] = restore_state.StoredState(
        core.State('binary_sensor.tvilling_gendan', 'on'), None, dt_util.utcnow())
    S(BS.SOC, '50')
    g2 = BinaerSensor(b2)
    await komp.async_add_entities([g2]); await hass.async_block_till_done()
    assert hass.states.get('binary_sensor.tvilling_gendan').state == 'on', 'den gendannede tilstand gælder under forsinkelsen'
    await vent(0.4)
    assert hass.states.get('binary_sensor.tvilling_gendan').state == 'off'
    print('Gendannelse ved opstart: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
