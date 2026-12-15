# 0.7.0: hvad-hvis med et andet batteri (samme kWh nu, kun pladsen ændres; 0 = intet batteri), og intet ændres uden batteristørrelse.
# Kør: python tests/test_070.py   (kræver: pip install homeassistant)
import asyncio

from test_flow import REPO, ny_hass
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml
import indstillinger  # noqa: E402


def variabel(navn):
    """Skabelonen for en variabel i planens script (som i den udgivne pakke)."""
    for trin in load_yaml(str(REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml'))['script']['emhass_test_helios']['sequence']:  # (Python = dem, test_bestilling)
        if isinstance(trin, dict) and navn in (trin.get('variables') or {}):
            return trin['variables'][navn]
    raise AssertionError(navn)


async def main():
    hass, _ = await ny_hass('')
    S = hass.states.async_set

    # ---------------- hvad-hvis: andet batteri ----------------
    hh = Template(variabel('hh_ekstra'), hass)
    S('number.wattlas_batteri_kwh', '10'); S('number.wattlas_maks_netimport_w', '11000')
    v = {'soc': 60, 'maks_soc': 100, 'hh': {'reserve': 20, 'slut_soc': 30, 'max_net_kw': 11, 'slid': 0.25}}
    r = hh.async_render(v)
    assert r['battery_minimum_state_of_charge'] == 0.2 and r['soc_final'] == 0.3 and 'soc_init' not in r and 'battery_nominal_energy_capacity' not in r, ('som før', r)
    assert hh.async_render({**v, 'hh': {**v['hh'], 'batteri_kwh': 10}}) == r, 'samme batteri = som før'
    r = hh.async_render({**v, 'hh': {**v['hh'], 'batteri_kwh': 20}})
    # 6 kWh nu, 2 kWh reserve og 3 kWh ved slut – i et 20 kWh-batteri
    assert r['battery_nominal_energy_capacity'] == 20000 and r['soc_init'] == 0.3 and r['battery_minimum_state_of_charge'] == 0.1 and r['soc_final'] == 0.15, ('større', r)
    assert r['publish_prefix'] == 'hh_' and r['weight_battery_discharge'] == 0.25, r
    r = hh.async_render({**v, 'hh': {**v['hh'], 'batteri_kwh': 5}})
    assert r['soc_init'] == 1.0 and r['soc_final'] == 0.6 and r['battery_minimum_state_of_charge'] == 0.4, ('mindre: fuldt, højst 100 %', r)
    r = hh.async_render({**v, 'hh': {**v['hh'], 'batteri_kwh': 0}})
    assert r['battery_charge_power_max'] == 0 and r['battery_discharge_power_max'] == 0 and r['soc_final'] == 0.6, ('intet batteri: slut = start', r)
    assert 'battery_nominal_energy_capacity' not in r, r
    # meget mindre batteri og et højeste niveau under 100 %: aldrig over det (ellers kan EMHASS ikke løse planen)
    r = hh.async_render({**v, 'maks_soc': 90, 'hh': {**v['hh'], 'reserve': 30, 'batteri_kwh': 2.5}})
    assert r['battery_minimum_state_of_charge'] == 0.85 and r['soc_init'] == 0.9 and r['soc_final'] == 0.9, ('lille batteri', r)
    assert hh.async_render({**v, 'hh': None}) == {}, 'den rigtige plan'
    # tjenesten wattlas.hvadhvis sender batteriet videre (tvilling mod det gamle script: tests/test_tjenester_styring.py)

    # ---------------- plan mod virkelighed: dagsplanen ----------------
    from datetime import timedelta
    from types import SimpleNamespace
    from homeassistant.util import dt as dt_util
    from custom_components.wattlas import prognoser as PG  # dagsplanen er integrationens egen sensor (omskrivningen fase 3)
    dp = next(x for x in PG.SENSORER if x.noegle == 'wattlas_dagsplan')
    assert dp.kl == (23, 50, 0), dp.kl
    plan_nu = lambda tilstand=None, forrige=None: dp.beregn(PG.Laeser(hass, forrige, tilstand))[1]  # noqa: E731
    i_morgen = (dt_util.now() + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    tider = [i_morgen + timedelta(minutes=30 * k) for k in range(-2, 3)]  # to halvtimer i dag (skal ikke med) og tre i morgen
    ts = [str(t) for t in tider]
    S('sensor.p_pv_forecast', '0', {'forecasts': [{'date': t, 'p_pv_forecast': 100 * k} for k, t in enumerate(ts)]})
    S('sensor.p_load_forecast', '0', {'forecasts': [{'date': t, 'p_load_forecast': 1000} for t in ts]})
    S('sensor.p_deferrable0', '0', {'deferrables_schedule': [{'date': ts[3], 'p_deferrable0': '500.0'}]})
    S('sensor.wattlas_lader_plan', '0', {'deferrables_schedule': [{'date': ts[4], 'wattlas_lader_plan': 1000}]})
    S('sensor.p_grid_forecast', '0', {'forecasts': [{'date': t, 'p_grid_forecast': -200} for t in ts]})
    S('sensor.unit_load_cost', '0', {'unit_load_cost_forecasts': [{'date': t, 'unit_load_cost': 2.5} for t in ts]})
    S('sensor.unit_prod_price', '0', {'unit_prod_price_forecasts': [{'date': t, 'unit_prod_price': 0.81234} for t in ts]})
    plan = plan_nu()['plan']
    sek = [int(t.timestamp()) for t in tider[2:]]
    assert plan == [[sek[0], 200, 1000, -200, 2.5, 0.812], [sek[1], 300, 1500, -200, 2.5, 0.812], [sek[2], 400, 2000, -200, 2.5, 0.812]], ('dagsplan', plan)
    # en last, der ikke kom med i den seneste plan, står på sin gamle plan: den tælles ikke
    import time as _t
    S('sensor.p_deferrable0', '0', {'deferrables_schedule': [{'date': ts[3], 'p_deferrable0': '500.0'}]}, timestamp=_t.time() - 3600)
    assert plan_nu()['plan'][1][2] == 1000, 'gammel plan for forbrugeren'
    x = plan_nu('2026-01-01', {'plan': [['00:00', 1, 2, 3, 4, 5]]})
    assert x['forrige'] == [['00:00', 1, 2, 3, 4, 5]] and x['forrige_dag'] == '2026-01-01'
    assert plan_nu()['forrige_dag'] is None, 'første gang'
    S('sensor.p_pv_forecast', 'unavailable', {})
    assert plan_nu()['plan'] == [], 'ingen plan'

    await hass.async_stop()
    print('Hvad-hvis med andet batteri og dagsplan: OK')
    await vagt_test()
    await varmtvand_test()
    await boost_test()
    await systemtest_test()
    await sommertid_test()
    ladetid_test()
    # EMHASS' lastsensorer findes kun, mens lasten er i planen: står navnet helt i en skabelon, melder Spook "ukendt entitet" (skal deles: 'sensor.' ~ '…')
    import re
    for f in (REPO / 'packages/wattlas').glob('*.yaml'):
        fund = re.findall(r"sensor\.(?:p_deferrable\d|wattlas_lader_plan|wattlas_forbruger\d_plan)\b", '\n'.join(x.split('#')[0] for x in f.read_text(encoding='utf-8').splitlines()))
        assert not fund, (f.name, fund)
    print('Spook: ingen hele lastnavne i skabeloner: OK')
    print('OK – 0.7.0')


AUT = """
automation:
  - id: wattlas_skygge_skift  # et id fra Wattlas' egne filer
    alias: Wattlas kanal
    triggers: [{trigger: state, entity_id: sensor.inv_soc}]
    actions: [{action: number.set_value, target: {entity_id: number.inv_program_1_power}, data: {value: 1}}]
  - id: min_egen
    alias: Min egen batteristyring
    triggers: [{trigger: time, at: '01:00:00'}]
    actions: [{action: number.set_value, target: {entity_id: number.inv_program_2_power}, data: {value: 5000}}]
  - id: slaaet_fra
    alias: Slået fra
    initial_state: false
    triggers: [{trigger: time, at: '02:00:00'}]
    actions: [{action: number.set_value, target: {entity_id: number.inv_program_2_power}, data: {value: 1}}]
  - id: laeser_kun
    alias: Læser kun
    triggers: [{trigger: state, entity_id: sensor.inv_soc}]
    actions: [{action: switch.turn_on, target: {entity_id: switch.lampe}}]
script:
  emhass_selvforbrug:  # et script fra Wattlas' egne filer
    sequence: [{action: switch.turn_on, target: {entity_id: switch.inv_netladning}}]
  mit_script:
    sequence: [{action: switch.turn_off, target: {entity_id: switch.inv_netladning}}]
  emhass_mit_gamle:  # brugerens eget fra en hjemmelavet EMHASS-opsætning – navnet gør det ikke til Wattlas'
    sequence: [{action: number.set_value, target: {entity_id: number.inv_program_1_power}, data: {value: 0}}]
"""


async def vagt_test():
    """Andre automationer/scripts, der rører inverterens indstillinger, vises under Reparationer – Wattlas' egne, slåede-fra og læsning ikke."""
    from homeassistant import config_entries
    from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
    from homeassistant.setup import async_setup_component
    hass, cfg = await ny_hass(AUT)
    from custom_components.wattlas import vagt  # noqa: E402 (indlæses fra testens config-mappe)
    e = config_entries.ConfigEntry(version=1, minor_version=1, domain='falsk_inverter', title='inv', data={}, options={}, source='user',
                                   unique_id='inv', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(e)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=e.entry_id, identifiers={('falsk_inverter', 'inv')})
    lampe = dr.async_get(hass).async_get_or_create(config_entry_id=e.entry_id, identifiers={('falsk_inverter', 'lampe')})
    hw = dr.async_get(hass).async_get_or_create(config_entry_id=e.entry_id, identifiers={('falsk_inverter', 'hw')})
    reg = er.async_get(hass)
    for dom, navn, d in (('sensor', 'inv_soc', dev), ('number', 'inv_program_1_power', dev), ('number', 'inv_program_2_power', dev),
                         ('switch', 'inv_netladning', dev), ('switch', 'lampe', lampe), ('number', 'hw_effekt', hw)):
        reg.async_get_or_create(dom, 'falsk_inverter', navn, device_id=d.id, suggested_object_id=navn)
    from homeassistant import config as ha_config
    conf = await ha_config.async_hass_config_yaml(hass)
    for dom in ('automation', 'script'):
        assert await async_setup_component(hass, dom, conf), dom
    await hass.async_block_till_done()
    assert await vagt.tjek(hass) == {}, 'i skygge må andre gerne styre'
    hass.states.async_set('switch.emhass_har_overtaget', 'on')
    fund = await vagt.tjek(hass)
    assert fund == {'automation.min_egen_batteristyring': ['number.inv_program_2_power'], 'script.emhass_mit_gamle': ['number.inv_program_1_power'],
                    'script.mit_script': ['switch.inv_netladning']}, fund
    i = ir.async_get(hass).async_get_issue('wattlas', 'anden_styring')
    assert i and 'Min egen batteristyring' in i.translation_placeholders['liste'], i
    # fjernes de, forsvinder meddelelsen; en automation, der bruger selve enheden, ses også
    uden = (AUT.replace('number.inv_program_1_power}, data: {value: 0}', 'number.andet}, data: {value: 0}').replace('number.inv_program_2_power', 'number.andet')
            .replace('switch.turn_off, target: {entity_id: switch.inv_netladning}', 'switch.turn_off, target: {entity_id: switch.lampe}'))

    async def genindlaes(tekst):
        (cfg / 'configuration.yaml').write_text(tekst, encoding='utf-8')
        for dom in ('automation', 'script'):
            await hass.services.async_call(dom, 'reload', blocking=True)
        await hass.async_block_till_done()
    await genindlaes(uden.replace("    actions: [{action: number.set_value, target: {entity_id: number.andet}, data: {value: 5000}}]",
                                  f"    actions: [{{action: number.set_value, target: {{device_id: {dev.id}}}, data: {{value: 5000}}}}]"))
    assert await vagt.tjek(hass) == {'automation.min_egen_batteristyring': ['enheden']}, 'enheden'
    # Wattlas styrer enheden med device_id (som Huaweis tjenester): dens indstillinger vogtes også
    await genindlaes(uden.replace("    sequence: [{action: switch.turn_on, target: {entity_id: switch.inv_netladning}}]",
                                  f"    sequence: [{{action: number.set_value, target: {{device_id: {hw.id}}}, data: {{value: 1}}}}]")
                         .replace("    sequence: [{action: switch.turn_off, target: {entity_id: switch.lampe}}]",
                                  "    sequence: [{action: number.set_value, target: {entity_id: number.hw_effekt}, data: {value: 2}}]"))
    assert await vagt.tjek(hass) == {'script.mit_script': ['number.hw_effekt']}, 'device_id'
    await genindlaes(uden)
    assert await vagt.tjek(hass) == {} and ir.async_get(hass).async_get_issue('wattlas', 'anden_styring') is None, 'ryddet'
    # Deye-familien: mellemleddene er integrationens, så ingen af Wattlas' automationer/scripts nævner inverteren – dens indstillinger vogtes alligevel
    reg.async_get_or_create('switch', 'falsk_inverter', 'inv_battery_grid_charging', device_id=dev.id, suggested_object_id='inv_battery_grid_charging')
    await genindlaes(uden.replace('number.inv_program_1_power}, data: {value: 1}', 'number.wattlas_program_1_power}, data: {value: 1}')
                         .replace('entity_id: sensor.inv_soc}', 'entity_id: sensor.wattlas_soc}', 1)  # (Wattlas' egen automation)
                         .replace('switch.turn_on, target: {entity_id: switch.inv_netladning}', 'switch.turn_on, target: {entity_id: switch.wattlas_netladning}')
                         .replace('switch.turn_off, target: {entity_id: switch.lampe}', 'switch.turn_off, target: {entity_id: switch.inv_battery_grid_charging}'))
    assert (x := await vagt.tjek(hass)) == {}, ('uden opsætning kendes inverteren ikke', x)
    w = config_entries.ConfigEntry(version=1, minor_version=1, domain='wattlas', title='Wattlas', data={'kanal': 'deye', 'prefix': 'inv'}, options={},
                                   source='user', unique_id='wattlas', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(w)
    assert await vagt.tjek(hass) == {'script.mit_script': ['switch.inv_battery_grid_charging']}, 'mellemleddenes mål'
    hass.config_entries.async_update_entry(w, data={'kanal': 'sonnen', 'prefix': 'inv'})  # (Sonnen: kanalens YAML – som før, ud fra automationerne)
    assert await vagt.tjek(hass) == {}, 'sonnen'
    # kanalerne med styring i Python (kanalstyring.py): de entiteter, styringen skriver til, vogtes (her Growatts VPP-effekt på samme enhed)
    hass.config_entries.async_update_entry(w, data={'kanal': 'growatt', 'prefix': 'inv'})
    assert await vagt.tjek(hass) == {}, 'growatt uden sine entiteter på enheden'
    reg.async_get_or_create('number', 'falsk_inverter', 'inv_vpp_power', device_id=dev.id, suggested_object_id='inv_vpp_power')
    assert await vagt.tjek(hass) == {'script.mit_script': ['switch.inv_battery_grid_charging']}, 'growatt: styringens mål'
    await hass.async_stop()
    print('Vagt mod anden styring: OK')


async def varmtvand_test():
    """Målet hæves kun i billige timer/ved soloverskud, mens Wattlas styrer, højst til maksimum/75 °C, holdes mindst 30 min,
    og brugerens eget mål kommer altid tilbage – også med en beholder, der først viser det nye mål ved næste aflæsning."""
    import time
    from custom_components.wattlas import varmtvand as VV
    hass, _ = await ny_hass('')
    S = hass.states.async_set
    await indstillinger.opret(hass)  # Wattlas' indstillinger (og varmtvandets hukommelse) er integrationens egne entiteter
    kald, langsom, ventende = [], [False], {}

    def vis(e, felt, x):
        st = hass.states.get(e)
        S(e, str(x) if felt is None else st.state, st.attributes if felt is None else {**st.attributes, felt: x})

    def skriv(e, felt, x):  # en langsom beholder viser først det nye mål ved næste aflæsning (poll)
        kald.append(x)
        if langsom[0]:
            ventende[e] = (felt, x)
        else:
            vis(e, felt, x)

    async def vh(call):
        e = call.data['entity_id']; skriv(e[0] if isinstance(e, list) else e, 'temperature', call.data['temperature'])

    async def nr(call):
        e = call.data['entity_id']; skriv(e[0] if isinstance(e, list) else e, None, call.data['value'])

    def poll():
        for e, (felt, x) in list(ventende.items()):
            vis(e, felt, x)
        ventende.clear()
    hass.services.async_register('water_heater', 'set_temperature', vh)
    hass.services.async_register('number', 'set_value', indstillinger.omslut(hass, nr))

    async def k(dom, tj, **d):
        await hass.services.async_call(dom, tj, d, blocking=True); await hass.async_block_till_done()

    async def koer():  # én kørsel (fase 8: varmtvand.trin; før automationen wattlas_varmtvand – tvilling: test_varmtvand_py.py)
        await VV.trin(hass, 0.2); await hass.async_block_till_done()

    def aeld():  # som om der er gået en halv time, siden målet blev hævet eller sat tilbage
        st = hass.states.get('number.wattlas_varmtvand_brugerens')  # samme tilstand flytter ikke last_changed: skift frem og tilbage
        S(st.entity_id, '-1', st.attributes, timestamp=time.time() - 2000); S(st.entity_id, st.state, st.attributes, timestamp=time.time() - 2000)
    temp = lambda: hass.states.get('water_heater.vv').attributes['temperature']  # noqa: E731
    gemt = lambda: float(hass.states.get('number.wattlas_varmtvand_brugerens').state)  # noqa: E731
    S('water_heater.vv', 'eco', {'temperature': 50, 'max_temp': 65}); S('sensor.wattlas_prisniveau', 'billig'); S('binary_sensor.emhass_ui_data_frisk', 'on')
    S('sensor.emhass_m_grid_out_total_power', '500'); S('switch.emhass_styring_aktiv', 'on'); S('switch.emhass_har_overtaget', 'off')
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='water_heater.vv')
    S('number.wattlas_varmtvand_ekstra', '10.0')  # testen erstatter number.set_value med udstyrets
    aeld(); await koer(); assert temp() == 50 and not kald, 'slået fra: intet'
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); aeld(); await koer()
    assert temp() == 50 and not kald, 'skygge: intet'
    S('switch.emhass_har_overtaget', 'on'); await koer()
    assert temp() == 60 and gemt() == 50, ('billig: hævet', temp(), gemt())
    await koer(); assert temp() == 60 and len(kald) == 1, 'hævet: intet nyt'
    S('sensor.wattlas_prisniveau', 'normal'); await koer()
    assert temp() == 60, 'holdes mindst 30 min'
    aeld(); await koer()
    assert temp() == 50 and gemt() == 0, ('normal: tilbage', temp(), gemt())
    S('sensor.wattlas_prisniveau', 'billig'); await koer(); assert temp() == 50, 'ikke straks igen'
    # højst beholderens maksimum
    S('water_heater.vv', 'eco', {'temperature': 58, 'max_temp': 65}); aeld(); await koer()
    assert temp() == 65 and gemt() == 58, 'klippet til maks'
    # ekstra grader ændres undervejs: stadig Wattlas' eget mål, så det sættes tilbage
    S('number.wattlas_varmtvand_ekstra', '5.0')  # testen erstatter number.set_value med udstyrets; await koer()
    assert temp() == 65 and gemt() == 58, 'ekstra ændret: ikke brugerens'
    # en datafejl (målingerne mangler i 2 min) og hovedafbryderen stopper straks (også under de 30 min) – et kort blink i målingerne gør ikke
    S('binary_sensor.emhass_ui_data_frisk', 'off'); await koer()
    assert temp() == 65 and gemt() == 58, 'kort blink: ingen ændring'
    S('binary_sensor.emhass_ui_datafejl', 'on'); await koer()
    assert temp() == 58 and gemt() == 0, 'datafejl: tilbage'
    S('binary_sensor.emhass_ui_datafejl', 'off'); S('binary_sensor.emhass_ui_data_frisk', 'on'); aeld(); await koer(); assert temp() == 63, 'hævet igen (5 grader)'
    S('switch.emhass_styring_aktiv', 'off'); await koer(); assert temp() == 58 and gemt() == 0, 'hovedafbryder: tilbage'
    S('switch.emhass_styring_aktiv', 'on'); aeld(); await koer(); assert temp() == 63, 'igen'
    aeld(); await koer(); assert temp() == 63 and gemt() == 58, ('stadig billigt efter en halv time: det hævede gemmes aldrig som brugerens', temp(), gemt())
    # brugeren ændrer selv målet: det nye ønske står, intet sættes tilbage
    S('water_heater.vv', 'eco', {'temperature': 55, 'max_temp': 65}); await koer()
    assert temp() == 55 and gemt() == 0, 'brugerens ændring'
    S('sensor.wattlas_prisniveau', 'normal'); await koer(); assert temp() == 55, 'brugerens ændring står'
    # soloverskud hæver; beholderen æder selv overskuddet, så det holdes; importloftet sætter tilbage
    S('sensor.emhass_m_grid_out_total_power', '-2000'); aeld(); await koer(); assert temp() == 60 and gemt() == 55, 'sol'
    S('sensor.emhass_m_grid_out_total_power', '1000'); await koer(); assert temp() == 60, 'beholderen æder overskuddet: holdes'
    S('number.wattlas_import_graense_w', '11000'); S('sensor.emhass_m_grid_out_total_power', '12000'); await koer()
    assert temp() == 55 and gemt() == 0, 'importloft'
    hass.data.pop('wattlas_varmtvand_plads_stop', None)  # (en halv time senere: hvilen efter et stop for plads er forbi – test_varmtvand_plads)
    # en langsom beholder: målet kravler ikke op (den gamle visning er ikke brugerens ændring, og det hævede gemmes aldrig)
    S('sensor.emhass_m_grid_out_total_power', '500'); S('sensor.wattlas_prisniveau', 'billig'); langsom[0] = True; aeld(); await koer()  # ekstra er stadig 5
    assert temp() == 55 and gemt() == 55, 'langsom: hævet, ikke vist endnu'
    await koer(); poll(); await koer()
    assert temp() == 60 and gemt() == 55, ('langsom: vist', temp(), gemt())
    S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert gemt() == 55 and temp() == 60, 'langsom: sat tilbage, ikke vist endnu – brugerens mål huskes, til det ses'
    poll(); await koer()
    assert gemt() == 0 and temp() == 55, ('langsom: vist – nu glemt', gemt(), temp())
    S('sensor.wattlas_prisniveau', 'billig'); await koer(); assert gemt() == 0, 'det gamle hævede mål gemmes ikke som brugerens'
    poll(); aeld(); await koer(); poll()
    assert temp() == 60 and gemt() == 55, ('igen fra brugerens', temp(), gemt())
    langsom[0] = False
    # beholderen svarer ikke: intet ændres, og når den er tilbage, sættes målet tilbage
    S('water_heater.vv', 'unavailable', {}); await k('switch', 'turn_off', entity_id='switch.wattlas_varmtvand'); await koer()
    assert gemt() == 55, 'utilgængelig: husket'
    S('water_heater.vv', 'eco', {'temperature': 60, 'max_temp': 65}); await koer()
    assert temp() == 55 and gemt() == 0, 'tilbage, når den svarer igen'
    # number-entitet uden rigtigt maksimum (HA's standard er 100): aldrig over 75 °C
    S('number.wattlas_varmtvand_ekstra', '10.0')  # testen erstatter number.set_value med udstyrets
    S('number.vv_maal', '70', {'max': 100, 'min': 30}); await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='number.vv_maal')
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); aeld(); await koer()
    assert float(hass.states.get('number.vv_maal').state) == 75 and gemt() == 70, ('number: højst 75 °C', hass.states.get('number.vv_maal'))
    # Wattlas fjernes, mens beholderen er offline: intet nulstilles, og brugeren får besked
    from custom_components.wattlas.kerne import _varmtvand_tilbage
    beskeder = []
    hass.services.async_register('persistent_notification', 'create', lambda call: beskeder.append(call.data))
    S('number.vv_maal', 'unavailable', {})
    await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert gemt() == 70 and beskeder and '70' in beskeder[-1]['message'], ('offline ved fjernelse', beskeder)
    assert hass.states.get('switch.wattlas_varmtvand').state == 'off', 'kontakten slukkes'
    # Wattlas fjernes: brugerens mål tilbage
    S('number.vv_maal', '75.0', {'max': 100, 'min': 30})
    await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert float(hass.states.get('number.vv_maal').state) == 70 and gemt() == 0, 'fjernet'
    # et mål på 0 (fx et tillæg) hæves aldrig: 0 betyder "intet hævet", så det kunne aldrig sættes tilbage
    S('number.vv_tillaeg', '0', {'max': 10, 'min': 0}); await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='number.vv_tillaeg')
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); S('sensor.wattlas_prisniveau', 'billig'); aeld(); await koer()
    assert hass.states.get('number.vv_tillaeg').state == '0' and gemt() == 0, ('mål på 0: hæves ikke', hass.states.get('number.vv_tillaeg'))
    await hass.async_stop()
    print('Varmt vand på billig strøm: OK')


async def boost_test():
    """Varmt vand med boost: valgliste (valget ordret, med usynlig bindestreg), kontakt og knap. Starter kun i billige timer, mens Wattlas
    styrer, aldrig oven i en igangværende, sættes tilbage som den stod (valglisten kun, hvis den stadig står på Wattlas' valg), og en
    engangsopvarmning/et knaptryk giver 3 timers pause."""
    import time
    from custom_components.wattlas import varmtvand as VV
    from homeassistant.util import dt as dt_util
    hass, _ = await ny_hass('')
    S = hass.states.async_set
    await indstillinger.opret(hass)  # Wattlas' indstillinger (og varmtvandets hukommelse) er integrationens egne entiteter
    kald = []

    def eid(call):
        e = call.data['entity_id']; return e[0] if isinstance(e, list) else e

    async def vaelg(call):
        e = eid(call); kald.append(('valg', call.data['option'])); S(e, call.data['option'], hass.states.get(e).attributes)

    langsom = [False]  # en cloud-kontakt, der først viser "on" ved næste aflæsning

    async def taend(call):
        kald.append(('on', eid(call)))
        if not langsom[0]:
            S(eid(call), 'on')

    doev = [False]  # en kontakt, der misser beskeden (HA får ingen fejl)

    async def sluk(call):
        kald.append(('off', eid(call)))
        if not doev[0]:
            S(eid(call), 'off')

    async def tryk(call):
        kald.append(('tryk', eid(call)))
    hass.services.async_register('select', 'select_option', indstillinger.omslut(hass, vaelg))
    hass.services.async_register('switch', 'turn_on', indstillinger.omslut(hass, taend))
    hass.services.async_register('switch', 'turn_off', indstillinger.omslut(hass, sluk))
    hass.services.async_register('button', 'press', tryk)

    async def k(dom, tj, **d):
        await hass.services.async_call(dom, tj, d, blocking=True); await hass.async_block_till_done()

    async def koer():  # én kørsel (fase 8: varmtvand.trin; før automationen wattlas_varmtvand – tvilling: test_varmtvand_py.py)
        await VV.trin(hass, 0.2); await hass.async_block_till_done()

    def aeld():  # som om boosten startede for en halv time siden
        st = hass.states.get('datetime.wattlas_varmtvand_boost_slut')
        S(st.entity_id, st.state, {**st.attributes, 'timestamp': time.time() - 2000})

    def genstart_foer():  # efter en genstart er hjælperens last_changed = genstarten
        st = hass.states.get('text.wattlas_varmtvand_foer')
        S(st.entity_id, st.state + 'x', st.attributes); S(st.entity_id, st.state, st.attributes)

    async def pause(s):  # den sidste boost sluttede for s sekunder siden
        await k('datetime', 'set_value', entity_id=VV.SLUT, datetime=dt_util.as_local(dt_util.utc_from_timestamp(time.time() - s)))
    foer = lambda: hass.states.get('text.wattlas_varmtvand_foer').state.replace('unknown', '')  # noqa: E731 – ny hjælper uden værdi er "unknown"
    vp = lambda: hass.states.get('select.vp_boost').state  # noqa: E731
    BOOST, OPT = 'One-time in\u00adcrease', {'options': ['Off', 'One-time in\u00adcrease', '3 hr']}
    S('select.vp_boost', 'Off', OPT); S('sensor.wattlas_prisniveau', 'billig'); S('binary_sensor.emhass_ui_data_frisk', 'on')
    S('sensor.emhass_m_grid_out_total_power', '500'); S('switch.emhass_styring_aktiv', 'on'); S('switch.emhass_har_overtaget', 'on')
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='select.vp_boost')
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_boost', value='One-time increase')  # skrevet af, uden den usynlige bindestreg
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); await pause(99999); await koer()
    # (1.1.0: før skulle valget være ordret – nu sendes listens eget valg, også uden den bløde bindestreg; myUplink)
    assert kald == [('valg', BOOST)] and foer() == 'Off', ('billig: boost med listens valg', kald, foer())
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_boost', value=BOOST); await koer()
    assert kald == [('valg', BOOST)], ('samme valg ordret: i gang, intet nyt', kald)
    await koer(); assert len(kald) == 1, 'i gang: intet nyt'
    # engangsopvarmning: pumpen går selv tilbage = færdig, og så 3 timers pause
    S('select.vp_boost', 'Off', OPT); aeld(); await koer()
    assert foer() == '' and len(kald) == 1, ('færdig af sig selv', kald, foer())
    await koer(); assert len(kald) == 1, 'pause: ikke straks igen'
    await pause(1000); await koer(); assert len(kald) == 1, 'pause: 3 timer for en valgliste, ikke 10 min'
    await pause(11000); await koer(); assert kald[-1] == ('valg', BOOST) and len(kald) == 2, ('efter pausen', kald)
    # dyr time: holdes 30 min, så sættes valget tilbage til det, det var
    S('sensor.wattlas_prisniveau', 'normal'); await koer(); assert vp() == BOOST, 'holdes mindst 30 min'
    aeld(); genstart_foer(); await koer()  # en genstart midt i boosten forlænger ikke de 30 min
    assert vp() == 'Off' and foer() == '' and kald[-1] == ('valg', 'Off'), ('tilbage', kald)
    # brugeren vælger selv noget andet imens: det står
    await pause(11000); S('sensor.wattlas_prisniveau', 'billig'); await koer(); assert vp() == BOOST
    S('select.vp_boost', '3 hr', OPT); S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert vp() == '3 hr' and foer() == '', 'brugerens valg står'
    # allerede i boost (brugerens egen): Wattlas starter ikke, og sætter derfor heller intet tilbage
    await pause(11000); S('select.vp_boost', BOOST, OPT); n = len(kald); S('sensor.wattlas_prisniveau', 'billig'); await hass.async_block_till_done(); await koer()
    assert len(kald) == n and foer() == '', ('allerede i gang: intet', kald[n:], foer(), vp())
    # skygge stopper straks, også inden for de 30 min
    S('select.vp_boost', 'Off', OPT); await koer(); assert vp() == BOOST and foer() == 'Off'
    S('switch.emhass_har_overtaget', 'off'); await koer(); assert vp() == 'Off' and foer() == '', 'skygge: tilbage'
    S('switch.emhass_har_overtaget', 'on')
    # utilgængelig: intet, og når den svarer igen, sættes den tilbage
    await pause(11000); await koer(); assert vp() == BOOST
    S('select.vp_boost', 'unavailable', OPT); await k('switch', 'turn_off', entity_id='switch.wattlas_varmtvand'); await koer()
    assert foer() == 'Off', 'utilgængelig: husket'
    S('select.vp_boost', BOOST, OPT); await koer(); assert vp() == 'Off' and foer() == '', 'tilbage, når den svarer (også slået fra)'
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand')
    # kontakt: tændes og slukkes, 10 min pause
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='switch.elpatron'); S('switch.elpatron', 'off')
    await pause(700); await koer(); assert hass.states.get('switch.elpatron').state == 'on' and foer() == 'off', 'kontakt tændt'
    S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert hass.states.get('switch.elpatron').state == 'off' and foer() == '', 'kontakt slukket'
    # en kontakt, der ikke slukker: "før" står, og der slukkes igen næste gang (før: glemt – elpatronen kørte videre i de dyre timer)
    S('sensor.wattlas_prisniveau', 'billig'); await pause(700); await koer(); assert hass.states.get('switch.elpatron').state == 'on'
    doev[0] = True; S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert hass.states.get('switch.elpatron').state == 'on' and foer() == 'off', ('ikke slukket: husket', foer())
    n = len(kald); await koer(); assert ('off', 'switch.elpatron') in kald[n:], 'slukkes igen'
    doev[0] = False; await koer()
    assert hass.states.get('switch.elpatron').state == 'off' and foer() == '', 'slukket'
    # en fase over fasegrænsen: boosten startes ikke, og en, der kører, stoppes (som importloftet)
    S('number.wattlas_fase_graense_a', '20'); S('sensor.emhass_m_grid_current_v_l1', '230')
    S('sensor.wattlas_prisniveau', 'billig'); await pause(700); await koer(); assert hass.states.get('switch.elpatron').state == 'on'
    S('sensor.emhass_m_external_ct_w_l1', '5000'); await koer()
    assert hass.states.get('switch.elpatron').state == 'off' and foer() == '', 'fase over grænsen: stoppet'
    await pause(700); await koer(); assert hass.states.get('switch.elpatron').state == 'off', 'fase over grænsen: startes ikke'
    S('sensor.emhass_m_external_ct_w_l1', '500')
    hass.data.pop('wattlas_varmtvand_plads_stop', None)  # (en halv time senere: hvilen efter et stop for plads er forbi – test_varmtvand_plads)
    # en kontakt, der selv slukker (tanken er varm): én opvarmning, så 3 timers pause – ikke en ny hvert 15. min
    S('sensor.wattlas_prisniveau', 'billig'); await pause(700); await koer(); assert hass.states.get('switch.elpatron').state == 'on'
    S('switch.elpatron', 'off'); aeld(); await koer(); assert foer() == '', 'kontakt slukket af sig selv: færdig'
    st = hass.states.get('datetime.wattlas_varmtvand_boost_slut')  # et kvarter senere
    S(st.entity_id, st.state, {**st.attributes, 'timestamp': st.attributes['timestamp'] - 1000})
    n = len(kald); await koer(); assert len(kald) == n, ('selvslukket kontakt: 3 timers pause, ikke 10 min', kald[n:])
    # en langsom kontakt, der endnu ikke viser "on", slukkes alligevel ved stop (ellers kunne en elpatron blive stående tændt)
    await pause(99999); langsom[0] = True; await koer()
    assert foer() == 'off' and hass.states.get('switch.elpatron').state == 'off', ('langsom kontakt: husket', foer())
    S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert kald[-1] == ('off', 'switch.elpatron') and foer() == '', ('langsom kontakt: slukket', kald[-3:])
    langsom[0] = False
    # knap: ét tryk (også en knap, der aldrig er trykket på), intet at sætte tilbage, så 3 timers pause
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='button.vp_boost'); S('button.vp_boost', 'unknown')
    S('sensor.wattlas_prisniveau', 'billig'); await pause(11000); n = len(kald); await koer()
    assert kald[n:] == [('tryk', 'button.vp_boost')] and foer() == 'tryk', ('knap', kald[n:])
    await koer(); aeld(); await koer(); await koer()
    assert len(kald) == n + 1 and foer() == '', ('ét tryk, så pause', kald[n:], foer())
    # Wattlas fjernes under en boost: valglisten sættes tilbage
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='select.vp_boost'); S('select.vp_boost', 'Off', OPT)
    await pause(11000); await koer(); assert vp() == BOOST
    from custom_components.wattlas.kerne import _varmtvand_tilbage
    await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert vp() == 'Off' and foer() == '' and hass.states.get('switch.wattlas_varmtvand').state == 'off', 'fjernet: tilbage'
    # 1.1.10: viser listen det gamle valg (måske ældre end boosten), sendes det alligevel, før hukommelsen ryddes
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); await pause(11000); await koer(); assert vp() == BOOST
    S('select.vp_boost', 'Off', OPT); n = len(kald); await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert len(kald) == n + 1 and foer() == '', ('fjernet, mens listen viser det gamle valg', kald[n:])
    # … men har brugeren selv valgt noget andet imens, står det
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); await pause(11000); await koer(); assert vp() == BOOST
    S('select.vp_boost', '3 hr', OPT); await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert vp() == '3 hr' and foer() == '', 'fjernet: brugerens valg står'
    # audit 6/12 fund 9: valget gemt UDEN den bløde bindestreg (tilladt siden 1.1.0), beholderen melder det MED: også sat tilbage ved fjernelse
    S('select.vp_boost', 'Off', OPT); await k('text', 'set_value', entity_id='text.wattlas_varmtvand_boost', value='One-time increase')
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); await pause(11000); await koer()
    assert vp() == BOOST and foer() == 'Off', ('boost med valget uden blød bindestreg', vp(), foer())
    await _varmtvand_tilbage(hass); await hass.async_block_till_done()
    assert vp() == 'Off' and foer() == '', ('fjernet under en boost: valglisten skal tilbage, også uden blød bindestreg i det gemte valg', vp(), foer())
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_boost', value=BOOST)
    # valg, der ligner tal ("1.50", "2"): HA gør dem ellers til tal, så de gemmes og sættes tilbage ordret
    await k('switch', 'turn_on', entity_id='switch.wattlas_varmtvand'); S('sensor.wattlas_prisniveau', 'billig')
    S('select.tal', '1.50', {'options': ['1.50', '2', 'Boost']})
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_entitet', value='select.tal')
    await k('text', 'set_value', entity_id='text.wattlas_varmtvand_boost', value='2')
    await pause(11000); await koer(); assert hass.states.get('select.tal').state == '2' and foer() == '1.50', ('tal: boost', foer())
    S('sensor.wattlas_prisniveau', 'normal'); aeld(); await koer()
    assert hass.states.get('select.tal').state == '1.50' and foer() == '', ('tal: tilbage', hass.states.get('select.tal').state)
    await hass.async_stop()
    print('Varmt vand med boost: OK')


async def systemtest_test():
    """Systemtesten starter kun under de rigtige forhold, går gennem tilsidesættelsen og slutter altid med "ingen"."""
    from homeassistant.setup import async_setup_component
    hass, _ = await ny_hass('')
    S = hass.states.async_set
    from custom_components.wattlas import tjenester as TJ  # (systemtesten er tjenesten wattlas.systemtest, fase 5½)
    pk = load_yaml(str(REPO / 'tests/tvilling/fase8/wattlas_systemtest.yaml'))  # (fase 8: den gamle hjælper – Python skriver den gennem aliaset)
    assert await async_setup_component(hass, 'input_text', {'input_text': pk['input_text']})
    assert 'script' not in pk, 'scriptet er flyttet'
    TJ.opret(hass)
    ordrer, svar = [], {}

    async def tilsidesaet(_hass, tilstand, minutter=120, soc=None):  # den rigtige tilsidesættelse er testet andetsteds; her svarer "batteriet"
        ordrer.append((tilstand, soc))
        S('sensor.emhass_m_battery_output_w_power', str(svar.get(tilstand, 0)))
    TJ.tilsidesaet = tilsidesaet
    tekst = lambda: hass.states.get('input_text.wattlas_systemtest').state  # noqa: E731

    async def koer(**d):
        ordrer.clear()
        await hass.services.async_call('wattlas', 'systemtest', {'vent_s': 1, **d}, blocking=True); await hass.async_block_till_done()
    klar = {'switch.emhass_styring_aktiv': 'on', 'switch.emhass_har_overtaget': 'on', 'binary_sensor.wattlas_tilsidesaettelse_aktiv': 'off',
            'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_styrekanal_ok': 'on', 'sensor.emhass_m_battery_soc': '52', 'sensor.wattlas_elbil_effekt': '0',
            'sensor.emhass_m_load_w_totalpower': '900', 'sensor.emhass_m_battery_output_w_power': '0'}
    for e, x in klar.items(): S(e, x)
    for e, x, hvorfor in (('switch.emhass_har_overtaget', 'off', 'skygge'), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'on', 'tilsidesættelse'),
                          ('binary_sensor.emhass_styrekanal_ok', 'off', 'styrekanal'), ('sensor.emhass_m_battery_soc', '90', 'fuldt'), ('sensor.emhass_m_battery_soc', '15', 'tomt'),
                          ('sensor.emhass_m_battery_soc', 'unavailable', 'ukendt'), ('sensor.wattlas_elbil_effekt', '7000', 'elbil')):
        S(e, x); await koer()
        assert not ordrer and tekst().startswith('Ikke startet'), (hvorfor, tekst(), ordrer)
        S(e, klar[e])
    S('number.wattlas_reserve', '50'); await koer()
    assert not ordrer and 'reserven' in tekst(), ('for tæt på reserven', tekst())
    S('number.wattlas_reserve', '20')
    svar.update(lad=-2500, brug=1200); await koer()
    assert ordrer == [('lad', 65), ('brug', None), ('ingen', None)] and 'Lader: OK' in tekst() and 'Aflader: OK' in tekst(), (ordrer, tekst())
    svar.update(lad=0, brug=50); await koer()
    assert ordrer[-1] == ('ingen', None) and 'Lader: NEJ' in tekst() and 'Aflader: NEJ' in tekst(), (ordrer, tekst())
    S('sensor.emhass_m_load_w_totalpower', '200'); await koer()
    assert 'Aflader: uafgjort' in tekst(), tekst()
    # solen lader allerede: netladningen kan ikke ses
    S('sensor.emhass_m_load_w_totalpower', '900'); S('sensor.emhass_m_battery_output_w_power', '-2000'); svar.update(lad=-2500, brug=1200); await koer()
    assert 'Lader: uafgjort' in tekst() and 'Aflader: OK' in tekst(), tekst()
    await hass.async_stop()
    print('Test dit system: OK')


async def sommertid_test():
    """Sommer-/vintertid (døgn på 25 og 23 timer): husprognosen tager samme klokkeslæt de forrige døgn, dagsplanen gemmer rigtige
    tidspunkter (kl. 02 to gange), og kortet lægger plan og målinger sammen pr. rigtig time."""
    import json, re, shutil, subprocess
    from datetime import datetime, timedelta
    from unittest.mock import patch
    from zoneinfo import ZoneInfo
    from homeassistant.util import dt as dt_util
    hass, _ = await ny_hass('')
    S = hass.states.async_set
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    Z = ZoneInfo('Europe/Copenhagen')
    try:
        # husprognosen: forbruget er klokkeslættet (kl. 07:30 = 730 W) alle dage. To dage efter skiftet skal kl. 07 give 700 – ikke 800 eller 600
        hus = Template(variabel('hus'), hass)
        S('sensor.emhass_udetemperatur_historik', '0', {'data': '[]'}); S('text.wattlas_vejr_entitet', 'weather.test')
        for start in (datetime(2026, 10, 27, 7, tzinfo=Z), datetime(2026, 3, 31, 7, tzinfo=Z)):
            t0 = int(start.timestamp())
            hist = [[t, datetime.fromtimestamp(t, Z).hour * 100 + datetime.fromtimestamp(t, Z).minute] for t in range(t0 - 10 * 86400, t0, 1800)]
            S('sensor.emhass_husforbrug_historik', str(len(hist)), {'data': json.dumps(hist)})
            r = hus.async_render({'prognose': {'intervaller': 4}, 'start_ts': t0, 'kulde_w_pr_grad': 0})
            assert r['ok'] and r['liste'] == [700, 730, 800, 830], ('husprognose over tidsskiftet', start, r)
        # dagsplanen for tidsskiftets døgn: alle halve timer med hver sit tidspunkt (som EMHASS: "ÅÅÅÅ-MM-DD 02:00:00+02:00")
        from custom_components.wattlas import prognoser as PG
        for aften, halve in ((datetime(2026, 10, 24, 23, 50, tzinfo=Z), 50), (datetime(2026, 3, 28, 23, 50, tzinfo=Z), 46)):
            m0 = (aften + timedelta(minutes=10)).timestamp()
            ts = [int(m0) + 1800 * i for i in range(halve)]
            ds = [str(datetime.fromtimestamp(t, Z)) for t in ts]
            for e, attr, key in (('sensor.p_pv_forecast', 'forecasts', 'p_pv_forecast'), ('sensor.p_load_forecast', 'forecasts', 'p_load_forecast'),
                                 ('sensor.p_grid_forecast', 'forecasts', 'p_grid_forecast'), ('sensor.unit_load_cost', 'unit_load_cost_forecasts', 'unit_load_cost'),
                                 ('sensor.unit_prod_price', 'unit_prod_price_forecasts', 'unit_prod_price')):
                S(e, '0', {attr: [{'date': d, key: 1000} for d in ds]})
            with patch.object(dt_util, 'now', return_value=aften):
                plan = PG.dagsplan(PG.Laeser(hass))[1]['plan']
            assert [p[0] for p in plan] == ts and all(p[1:3] == [1000, 1000] for p in plan), ('dagsplan over tidsskiftet', aften, [p[0] for p in plan][:8])
    finally:
        await hass.async_stop()
    # kortet (node): planens halve timer og målingernes timer pr. rigtig time
    node = shutil.which('node')
    if not node:
        print('Sommer-/vintertid: OK (kortet ikke testet – node mangler)')
        return
    kort = (REPO / 'custom_components/wattlas/payload/www/energi-app-card.js').read_text(encoding='utf-8')
    fn = re.search(r"\n  const planMaal = .*?\n  };\n", kort, re.S)
    assert fn, 'planMaal findes ikke i kortet'
    js = "process.env.TZ = 'Europe/Copenhagen';" + fn.group(0) + r"""
const ids = ['sensor.emhass_solproduktion_samlet', 'sensor.emhass_m_load_w_totalpower', 'sensor.emhass_m_grid_out_total_power'], ud = {};
for (const [navn, y, m, d] of [['vinter', 2026, 9, 25], ['sommer', 2026, 2, 29], ['normal', 2026, 10, 26]]) {
  const a = new Date(y, m, d).getTime(), b = new Date(y, m, d + 1).getTime(), P = [], M = {};
  for (let t = a; t < b; t += 18e5) P.push([t / 1000, 2000, 1000, 500, 2, 1]);
  ids.forEach(id => { M[id] = []; for (let t = a; t < b; t += 36e5) M[id].push({start: t, mean: 1000}); });
  const R = planMaal(P, M, a, b);
  ud[navn] = [R.length, [...new Set(R.map(o => o.n))], R.reduce((s, o) => s + o.pv, 0), R[R.length - 1].x, (b - a) / 36e5];
}
const a = new Date(2026, 10, 26).getTime(), b = new Date(2026, 10, 27).getTime(), M = {};
ids.forEach(id => { M[id] = [{start: a, mean: 1}]; });
ud.gammel = planMaal([['00:00', 2000, 1000, 500, 2, 1], ['00:30', 2000, 1000, 500, 2, 1], ['23:30', 1, 1, 1, 1, 1]], M, a, b).map(o => [o.x, o.n]);
console.log(JSON.stringify(ud));
"""
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    ud = json.loads(p.stdout)
    assert ud['vinter'] == [25, [2], 50, 24.5, 25] and ud['sommer'] == [23, [2], 46, 22.5, 23] and ud['normal'] == [24, [2], 48, 23.5, 24], ('kortet', ud)
    assert ud['gammel'] == [[0.5, 2]], ('en ældre plan med klokkeslæt', ud)
    print('Sommer-/vintertid: OK')


def ladetid_test():
    """Elbil: kortets skøn over ladetiden (kWh ved laderens fulde effekt, rundet op til 10 min; intet skøn uden energi eller effekt)."""
    import json, re, shutil, subprocess
    node = shutil.which('node')
    if not node:
        print('Ladetid: ikke testet – node mangler')
        return
    kort = (REPO / 'custom_components/wattlas/payload/www/energi-app-card.js').read_text(encoding='utf-8')
    fn = re.search(r"\n  const ladetid = .*?\n", kort)
    assert fn, 'ladetid findes ikke i kortet'
    js = fn.group(0) + "console.log(JSON.stringify([ladetid(20, 11040), ladetid(5, 11040), ladetid(20, 10000), ladetid(0, 11040), ladetid(20, 0), ladetid(20, undefined), ladetid(4, 11040)]));"
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ['ca. 1 t 50 min', 'ca. 30 min', 'ca. 2 t', '', '', '', 'ca. 30 min'], p.stdout
    print('Ladetid: OK')
    fn = re.search(r"\n  const solstart = .*?\n    return .*?\n", kort)
    assert fn, 'solstart findes ikke i kortet'
    js = fn.group(0) + "console.log(JSON.stringify([solstart(4140, 11040, 0), solstart(4140, 11040, 3000), solstart(4140, 11040, 5000), solstart(4140, 11040, 11040), solstart(undefined, 11040, 0), solstart(4140, 11040, NaN)]));"
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    nb = ' '  # hårdt mellemrum, så "kW" ikke knækker væk fra tallet
    assert json.loads(p.stdout) == [f'starter ved ca. 4,1{nb}kW overskud · fuld strøm ved 11,0{nb}kW', f'starter ved ca. 1,1{nb}kW overskud · fuld strøm ved 8,0{nb}kW',
                                    f'lader også uden sol · fuld strøm ved 6,0{nb}kW overskud', 'lader med fuld strøm, også uden sol', '',
                                    f'starter ved ca. 4,1{nb}kW overskud · fuld strøm ved 11,0{nb}kW'], p.stdout
    print('Solladning-skøn: OK')
    # varmt vand: listen viser beholdere og boost-entiteter, men aldrig Wattlas' egne eller fx rumtermostaters forvalg
    fn = re.search(r"\n  const vvBoost = .*?\n  const vvGyldig = .*?\n.*?\n  const vvKandidater = .*?\.sort\(\); \};\n", kort, re.S)
    assert fn, 'vvKandidater findes ikke i kortet'
    js = fn.group(0) + """const S = {'water_heater.tank': {attributes: {}}, 'select.vp_hot_water_boost': {attributes: {}}, 'switch.relae_3': {attributes: {friendly_name: 'Elpatron'}},
      'number.klima_stue_preset_eco_temp': {attributes: {}}, 'text.wattlas_varmtvand_entitet': {attributes: {}}, 'switch.wattlas_varmtvand': {attributes: {}},
      'switch.lys_1': {attributes: {}}, 'sensor.hot_water_top': {attributes: {}}, 'button.pumpe_x': {attributes: {}}};
console.log(JSON.stringify([vvKandidater(S, ''), vvKandidater(S, 'button.pumpe_x'), vvBoost('button'), vvBoost('number')]));"""
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [['select.vp_hot_water_boost', 'switch.relae_3', 'water_heater.tank'],
                                    ['button.pumpe_x', 'select.vp_hot_water_boost', 'switch.relae_3', 'water_heater.tank'], True, False], p.stdout
    print('Varmt vand-liste: OK')
    # Økonomi: målet fordelt efter årstid giver stadig investeringen ÷ 15 over et år, mere om sommeren end om vinteren, aldrig under 1 kr.
    fn = re.search(r"\n  const SOL_MD = .*?\n  const maalDag = .*?\n  // din pris.*?\n  const dinPris = .*? : null\}; \};\n", kort, re.S)
    assert fn, 'maalDag/dinPris findes ikke i kortet'
    js = fn.group(0) + """let aar = 0; for (let d = new Date(2027, 0, 1); d.getFullYear() === 2027; d.setDate(d.getDate() + 1)) aar += maalDag(150000, d);
const pi = [0, 1, 2, 3].map(h => ({h, buy: [1, 2, 3, 4][h]}));
console.log(JSON.stringify([Math.round(aar), +maalDag(150000, new Date(2027, 10, 15)).toFixed(2), +maalDag(150000, new Date(2027, 5, 15)).toFixed(2), maalDag(0, new Date()),
  dinPris(pi, {0: 3, 2: 1}, 3), dinPris(pi, {}, 3).din, dinPris(pi, {0: 1}, 1).gns,
  dinPris([1, 2, 3, 4].map(b => ({h: 0, buy: b})), {0: 3}, 0)]));"""
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    aar, nov, jun, nul, dp, ingen, gns, kvarter = json.loads(p.stdout)
    assert kvarter == {'kwh': 3, 'din': 2.5, 'gns': 2.5}, ('kvarterpriser: timens 3 kWh tælles én gang (audit 4/12 E2)', kvarter)
    assert aar == 10000 and nov == 18.72 and jun == 37.39 and nul == 1, ('mål pr. år/nov/jun', aar, nov, jun, nul)
    assert dp == {'kwh': 4, 'din': 1.5, 'gns': 2.5} and ingen is None and gns == 1.5, ('din pris: (3×1 + 1×3)/4 mod (1+2+3+4)/4', dp, ingen, gns)
    print('Økonomi-mål efter årstid og din pris i dag: OK')
    # audit 3/12 C7: fortegn efter beløbet (negativ pris gav "+-0,20 kr/t"); C2: Solcast har ingen søstersensorer (watt blev vist som kWh)
    fn = re.search(r"\n  const nf = .*?\n.*?\n", kort, re.S); fk = re.search(r"\n  const krt = .*?\n", kort); fp = re.search(r"\n    prog\(k\) \{.*?\n", kort)
    assert fn and fk and fp, 'nf/krt/prog findes ikke i kortet'
    js = fn.group(0) + fk.group(0) + "const K = {e: '', st(id) { return id === 'text.wattlas_solprognose_entitet' ? {state: this.e} : null; }," + fp.group(0) + """};
const ud = [krt(2 * 0.1), krt(2 * -0.1), krt(-1.5 * 0.4), krt(-1.5 * -0.1)];
for (const e of ['sensor.helios_power_now', 'sensor.wattlas_solprognose_solcast']) { K.e = e; ud.push([K.prog('power_now'), K.prog('energy_today_remaining'), K.prog('energy_day_2')]); }
console.log(JSON.stringify(ud));"""
    p = subprocess.run([node, '-'], input=js, capture_output=True, text=True, encoding='utf-8')
    assert p.returncode == 0, p.stderr
    nb = '\u00a0'
    assert json.loads(p.stdout) == ['+0,20 kr/t', '−0,20 kr/t', '−0,60 kr/t', '+0,15 kr/t',
                                    ['sensor.helios_power_now', 'sensor.helios_energy_today_remaining', 'sensor.helios_energy_day_2'],
                                    ['sensor.wattlas_solprognose_solcast', '', '']], p.stdout
    print('Kortets kr/t-fortegn og Solcast-prognose: OK')
    # review 4/12: C10's lager hed _hist = historikfanens valg ('30', 'maaneder' …) → '30'.filter gav TypeError ved næste hentning
    assert '_histR' in kort and not re.search(r"this\._hist\b\s*(=\s*\[|\.filter)", kort), 'historikkens rækker skal have eget navn (ikke fanens _hist)'
    print('Kortets historiklager adskilt fra fanevalget: OK')


asyncio.run(main())
