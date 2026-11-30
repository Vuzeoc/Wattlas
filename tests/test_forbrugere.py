# Op til tre fleksible forbrugere i en rigtig (minimal) Home Assistant: prioritet, fælles fasevagt, rækkefølgen ved for lidt plads, reserven,
# EMHASS-kaldet med flere laster og genforsøget uden forbrugerne. Kør: python tests/test_forbrugere.py   (kræver: pip install homeassistant)
import asyncio, pathlib, sys, tempfile, time, types
if sys.platform == 'win32':  # Home Assistant importerer to moduler, der kun findes på Linux
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from datetime import timedelta
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.core import SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

import indstillinger  # noqa: E402

PK = pathlib.Path(__file__).parent.parent / 'packages/wattlas'
AUTO = {1: 'automation.wattlas_fleksibel_forbruger_folger_planen', 2: 'automation.wattlas_fleksibel_forbruger_2_folger_planen',
        3: 'automation.wattlas_fleksibel_forbruger_3_folger_planen'}
PLAN = {1: 'sensor.p_deferrable0', 2: 'sensor.wattlas_forbruger2_plan', 3: 'sensor.wattlas_forbruger3_plan'}


def find(o, pred):
    if pred(o):
        return o
    for v in (o.values() if isinstance(o, dict) else o if isinstance(o, list) else []):
        if (r := find(v, pred)) is not None:
            return r
    return None


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    await indstillinger.opret(hass)  # forbrugernes indstillinger er integrationens egne entiteter
    f = {n: load_yaml(str(PK / f'wattlas_forbruger{"" if n == 1 else n}.yaml')) for n in (1, 2, 3)}
    st = load_yaml(str(PK / 'wattlas_styring.yaml'))
    saml = lambda dom, *ekstra: {k: v for d in (*ekstra, *(f[n].get(dom) or {} for n in (2, 3))) for k, v in d.items()}  # noqa: E731
    conf = {'input_number': saml('input_number', f[1]['input_number'], st['input_number']),
            'input_text': saml('input_text', st['input_text']),
            'input_boolean': saml('input_boolean', {'vand1': None, 'vand2': None, 'vand3': None}),
            'template': [b for n in (1, 2, 3) for b in f[n].get('template') or []], 'automation': [a for n in (1, 2, 3) for a in f[n].get('automation') or []],
            'logbook': {}, 'homeassistant': {}}
    for dom, c in conf.items():
        assert await async_setup_component(hass, dom, {dom: c}) or dom == 'logbook', dom
    await hass.async_block_till_done()
    from custom_components.wattlas import forbrugere as FB  # (fase 5: styringen er integrationens; = automationerne, test_forbrugere_py)
    if not hass.services.has_service('logbook', 'log'):  # (logbog kan ikke sættes op i testen; i HA findes den altid)
        hass.services.async_register('logbook', 'log', lambda call: None)
    # hver sin egen plan og hjælpere, og de kører forskudt (højst én start pr. tik)
    assert FB._SEKUNDER == {1: (0, 30), 2: (10, 40), 3: (20, 50)}, FB._SEKUNDER
    assert not any('sensor' in b for b in f[2].get('template') or []) and 'forbruger1' not in str(f[3]), 'summen står kun i forbruger 1s fil'
    assert FB._plan_eid(2) == 'sensor.wattlas_forbruger2_plan', 'egen plan'

    def sæt(e, s, gammel=0, **attr):
        hass.states.async_remove(e)
        hass.states.async_set(e, str(s), attr, timestamp=time.time() - gammel)

    async def tal(e, v):
        await hass.services.async_call(e.split('.')[0], 'set_value', {'entity_id': e, 'value': v}, blocking=True)

    def hus(faser=(500, 500, 500), batteri=0, lader=False):
        for i in range(3):
            sæt(f'sensor.emhass_m_external_ct_w_l{i + 1}', faser[i]); sæt(f'sensor.emhass_m_grid_current_v_l{i + 1}', 230)
        sæt('sensor.emhass_m_grid_out_total_power', sum(faser)); sæt('sensor.emhass_m_battery_output_w_power', batteri)
        sæt('switch.wattlas_netladning', 'on' if lader else 'off')

    async def kør(n):
        await FB.trin(hass, n)
        await hass.async_block_till_done()
        return hass.states.get(f'input_boolean.vand{n}').state

    async def forfra(tændt=(), siden=700):
        for n in (1, 2, 3):
            sæt(f'input_boolean.vand{n}', 'on' if n in tændt else 'off', siden); sæt(PLAN[n], 2000, 60)
            await tal(f'input_number.wattlas_forbruger{n}_koert', 0); await tal(f'input_number.wattlas_forbruger{n}_reserve', 0)
            sæt(f'binary_sensor.wattlas_forbruger{n}_over_regulering', 'off'); sæt(f'binary_sensor.wattlas_forbruger{n}_overbelaster', 'off')
        sæt('binary_sensor.emhass_ui_datafejl', 'off'); sæt('binary_sensor.emhass_ui_data_frisk', 'on')
        hus()

    for e in ('switch.emhass_styring_aktiv', 'input_boolean.emhass_har_overtaget'):
        sæt(e, 'on')
    sæt('binary_sensor.emhass_ui_planfejl', 'off')
    for e, v in (('fase_graense_a', 20), ('import_graense_w', 13000)):
        sæt(f'number.wattlas_{e}', v)
    sæt('sensor.emhass_solproduktion_samlet', 0); sæt('sensor.emhass_m_load_w_totalpower', 1500)
    for n in (1, 2, 3):
        await hass.services.async_call('text', 'set_value', {'entity_id': f'text.wattlas_forbruger{n}_entitet', 'value': f'input_boolean.vand{n}'}, blocking=True)
        await tal(f'number.wattlas_forbruger{n}_effekt', 2000); await tal(f'number.wattlas_forbruger{n}_timer', 2); await tal(f'number.wattlas_forbruger{n}_faser', 1)
        sæt(f'switch.wattlas_forbruger{n}_aktiv', 'on')

    # 1) to vil gerne, der er plads til én (4600 W pr. fase): 1 tændes, og 2 ser 1's effekt, før målingen gør – 2 venter
    await forfra(); hus((1500, 1500, 1500))
    assert await kør(1) == 'on'
    await tal('input_number.wattlas_forbruger1_reserve', 0)  # forbruger 1's næste tik (den holder plads det første halve minut)
    assert await kør(2) == 'off', 'forbruger 2 må ikke starte på målinger, der endnu ikke viser forbruger 1'
    # … to minutter senere står 1 i målingen: 2 regner kun med målingen og har stadig ikke plads
    sæt('input_boolean.vand1', 'on', 130); hus((3500, 1500, 1500))
    assert await kør(2) == 'off'
    # … er der plads til begge, starter 2 også
    await forfra(); hus((500, 500, 500))
    assert await kør(1) == 'on'
    assert await kør(2) == 'off', 'forbruger 1 holder stadig plads (til dens næste tik)'
    await tal('input_number.wattlas_forbruger1_reserve', 0)
    assert await kør(2) == 'on'
    await tal('input_number.wattlas_forbruger2_reserve', 0)
    assert await kør(3) == 'off', 'tre á 2000 W på én fase: kun to kan være der'
    # … importloftet (5 kW, faserne har plads): 1 tændes, og 2 regner 1's effekt med i loftet
    await forfra(); sæt('number.wattlas_import_graense_w', 5000)
    assert await kør(1) == 'on'
    await tal('input_number.wattlas_forbruger1_reserve', 0)
    assert await kør(2) == 'off'
    sæt('number.wattlas_import_graense_w', 13000)
    # 2) højere prioritet venter på plads (netladningen viger for den): de lavere starter ikke og holder ikke plads
    await forfra(); await tal('input_number.wattlas_forbruger1_reserve', 6000); sæt('input_boolean.vand1', 'off', 700)
    hus((500, 500, 500))
    assert await kør(2) == 'off' and float(hass.states.get('input_number.wattlas_forbruger2_reserve').state) == 0
    sæt('input_number.wattlas_forbruger1_reserve', 6000, 301)  # en gammel reserve tæller ikke
    assert await kør(2) == 'on'
    # 2b) en højere prioritet, hvis plan lige er kommet (endnu intet tik), får pladsen først – også når den lavere tikker først
    await forfra(); hus((1500, 1500, 1500)); sæt(PLAN[1], 2000, 5)
    assert await kør(3) == 'off', '3 tikker først efter en ny plan: venter på 1'
    assert await kør(1) == 'on'
    sæt(PLAN[1], 2000, 60); await tal('input_number.wattlas_forbruger1_reserve', 0)
    assert await kør(3) == 'off', 'nu er pladsen brugt af 1'
    # 2c) en tændt forbruger, der ikke trækker strøm (termostat), ses ikke i målingen – men den kan begynde: den regnes med
    await forfra(tændt=(1,)); hus((1500, 1500, 1500)); sæt('sensor.emhass_m_load_w_totalpower', 1500)
    assert await kør(2) == 'off', 'forbruger 1 er tændt uden at trække: der er kun plads til én'
    sæt('sensor.emhass_m_load_w_totalpower', 3500); hus((3500, 1500, 1500))  # nu trækker den: ses i målingen og i summen
    assert await kør(2) == 'off' and float(hass.states.get('input_number.wattlas_forbruger2_reserve').state) == 0
    sæt('sensor.emhass_m_load_w_totalpower', 3500); hus((1500, 1500, 1500))  # ses i summen, og fasen har plads: 2 må gerne starte
    assert await kør(2) == 'on', 'en forbruger, der ses i målingen, regnes ikke med to gange'
    # 3) over reguleringsgrænsen: laveste prioritet slukkes først, og de højere venter, til dens slukning kan ses
    await forfra(tændt=(1, 2, 3))
    for n in (1, 2, 3):
        sæt(f'binary_sensor.wattlas_forbruger{n}_over_regulering', 'on')
    assert (await kør(1), await kør(2)) == ('on', 'on'), 'de højere prioriteter venter'
    assert await kør(3) == 'off'
    assert (await kør(1), await kør(2)) == ('on', 'on'), '3 er lige slukket – målingen har ikke set det endnu'
    sæt('input_boolean.vand3', 'off', 130)
    assert await kør(1) == 'on' and await kør(2) == 'off'
    sæt('input_boolean.vand2', 'off', 130)
    assert await kør(1) == 'off'
    # … men en lavere, der bliver stående (eller blinker), holder højst 10 min ekstra: så slukkes den højere alligevel
    await forfra(tændt=(1, 3)); sæt('binary_sensor.wattlas_forbruger1_over_regulering', 'on')
    assert await kør(1) == 'on', 'venter på 3'
    sæt('binary_sensor.wattlas_forbruger1_over_regulering', 'on', 700)
    assert await kør(1) == 'off', 'efter 10 min ekstra: slukket alligevel'
    # … en lavere, Wattlas ikke styrer (slået fra), holder ikke de højere tændt
    await forfra(tændt=(1, 3)); sæt('switch.wattlas_forbruger3_aktiv', 'off'); sæt('binary_sensor.wattlas_forbruger1_over_regulering', 'on')
    assert await kør(1) == 'off'
    sæt('switch.wattlas_forbruger3_aktiv', 'on')
    # … over hovedsikringen slukker hver forbruger med det samme – uden at vente på de lavere
    await forfra(tændt=(1, 2, 3)); sæt('binary_sensor.wattlas_forbruger1_overbelaster', 'on')
    assert await kør(1) == 'off'
    print('Prioritet, fælles fasevagt og rækkefølge ved for lidt plads: OK')

    # 4) netladningen viger for den første friske reserve i prioritetsorden
    fb = load_yaml(str(PK / 'emhass_forbindelse.yaml'))
    V = find(fb, lambda o: isinstance(o, dict) and 'ladebudget_w' in o)['ladebudget_w']
    for e, v in (('number.wattlas_maks_ladestroem_a', 300), ('sensor.wattlas_maks_ladestroem', 300), ('sensor.emhass_m_battery_voltage', 52)):
        sæt(e, v)
    await forfra(); hus((4000, 3000, 3000), batteri=-7600, lader=True)
    budget = lambda: Template(V, hass).async_render({'p_batt': -20000})  # noqa: E731
    før = budget()
    sæt('input_number.wattlas_forbruger2_reserve', 6000); sæt('input_number.wattlas_forbruger3_reserve', 9000)
    assert budget() == før - 6000, (før, budget())
    sæt('input_number.wattlas_forbruger1_reserve', 3000)
    assert budget() == før - 3000
    sæt('input_boolean.vand1', 'on')  # kører allerede: dens reserve tæller ikke, den næste gør
    assert budget() == før - 6000
    print('Reserven i prioritetsorden: OK')

    # 5) summen af de kørende forbrugere (husprognosen trækker den fra): kun den del, husets måling kan bære
    await hass.async_block_till_done()
    from custom_components.wattlas import inddata as ID  # (omskrivningen: summen er integrationens sensor)
    sum_s = types.SimpleNamespace(async_render=lambda: ID.forbrugere_effekt(ID.Laeser(hass))[0])
    await forfra(tændt=(1, 2)); sæt('sensor.emhass_m_load_w_totalpower', 4500)
    assert float(sum_s.async_render()) == 4000
    sæt('sensor.emhass_m_load_w_totalpower', 2900)  # 2 trækker ikke strøm (termostat): kun 1 tælles
    assert float(sum_s.async_render()) == 2000
    sæt('sensor.emhass_m_load_w_totalpower', 1500)  # mindre end én forbrugers effekt: ingen af dem trækker det hele – intet trækkes fra
    assert float(sum_s.async_render()) == 0
    sæt('sensor.emhass_m_load_w_totalpower', 2900); sæt('sensor.wattlas_elbil_effekt', 2500)
    assert float(sum_s.async_render()) == 0, 'elbilen står for målingen'
    sæt('sensor.wattlas_elbil_effekt', 0); sæt('switch.wattlas_forbruger2_aktiv', 'off')
    assert float(sum_s.async_render()) == 2000
    sæt('switch.wattlas_forbruger2_aktiv', 'on')
    print('Summen af forbrugerne: OK')

    # 6) EMHASS-kaldet: forbrugerne i prioritetsorden med egne planer; hvad-hvis-knappen gælder dem alle
    fbx = find(load_yaml(str(PK.parent.parent / 'tests/tvilling/emhass_forbindelse_fase3.yaml')), lambda o: isinstance(o, dict) and 'fb_ekstra' in o and isinstance(o['fb_ekstra'], str) and 'range(1, 4)' in o['fb_ekstra'])['fb_ekstra']
    for n in (1, 2, 3):
        sæt(f'time.wattlas_forbruger{n}_faerdig', (dt_util.now() + timedelta(hours=6)).strftime('%H:%M:%S'))
    await tal('number.wattlas_forbruger2_effekt', 1000)
    r = Template(fbx, hass).async_render({'hh': None, 'prognose': {'intervaller': 48}})
    assert [x['entity_id'] for x in r['custom_deferrable_forecast_id']] == ['sensor.p_deferrable0', 'sensor.wattlas_forbruger2_plan', 'sensor.wattlas_forbruger3_plan'], r
    assert r['nominal_power_of_deferrable_loads'] == [2000, 1000, 2000] and r['number_of_deferrable_loads'] == 3
    sæt('switch.wattlas_forbruger2_aktiv', 'off')
    r = Template(fbx, hass).async_render({'hh': None, 'prognose': {'intervaller': 48}})
    assert r['number_of_deferrable_loads'] == 2 and 'sensor.wattlas_forbruger2_plan' not in str(r)
    assert Template(fbx, hass).async_render({'hh': {'forbruger': False}, 'prognose': {'intervaller': 48}}) == {}
    sæt('switch.wattlas_forbruger1_aktiv', 'off')
    r = Template(fbx, hass).async_render({'hh': {'forbruger': True}, 'prognose': {'intervaller': 48}})
    assert r['number_of_deferrable_loads'] == 2, 'hvad-hvis: forbruger 1 med (som før) + de slåede til'
    sæt('switch.wattlas_forbruger1_aktiv', 'on'); sæt('switch.wattlas_forbruger2_aktiv', 'on')
    print('EMHASS-kaldet med flere forbrugere: OK')

    # 7) kan planen ikke løses: forbrugerne tages ud én ad gangen (laveste prioritet først), elbilen sidst – højst fire genforsøg
    trin = find(load_yaml(str(PK.parent.parent / 'tests/tvilling/emhass_forbindelse_fase3.yaml')), lambda o: isinstance(o, dict) and 'repeat' in o and 'fb_ekstra' in str(o['repeat'].get('while')))
    kald, beholdt = [], []

    async def emhass(call):
        d = call.data['data']
        kald.append(d.get('number_of_deferrable_loads', 0)); beholdt.append([x['entity_id'] for x in d.get('custom_deferrable_forecast_id') or []])
        return {'status': 200 if d.get('number_of_deferrable_loads', 0) <= ok_ved else 400}
    hass.services.async_register('wattlas', 'emhass', emhass, supports_response=SupportsResponse.ONLY)
    lad = dict(nominal_power_of_deferrable_loads=[2000, 1000, 7000], custom_deferrable_forecast_id=[
        {'entity_id': 'sensor.p_deferrable0'}, {'entity_id': 'sensor.wattlas_forbruger2_plan'}, {'entity_id': 'sensor.wattlas_lader_plan'}])
    for laster, ok_ved, ventet_kald, ventet_rest in ((lad, 1, [2, 1], 1), (lad, 0, [2, 1, 0], 0), (lad, -1, [2, 1, 0], 0),
                                                       (dict(lad, custom_deferrable_forecast_id=lad['custom_deferrable_forecast_id'][:2]), 0, [1, 0], 0)):
        kald.clear(); beholdt.clear()
        start = {'fb_ekstra': dict(laster, number_of_deferrable_loads=len(laster['custom_deferrable_forecast_id'])), 'emhass_svar': {'status': 400},
                 'storm_ekstra': {}, 'hh_ekstra': {}, 'beregning_basis': {}, 'hus': {'ok': False}, 'fb_udeladt': False}
        await Script(hass, cv.SCRIPT_SCHEMA([{'variables': start}, trin]), 'test', 'wattlas').async_run(context=core.Context())
        await hass.async_block_till_done()
        assert kald == ventet_kald and kald[-1] == ventet_rest, (ok_ved, kald)
        if laster is lad:  # forbruger 2 først, så forbruger 1 – elbilen beholdes til sidst
            assert beholdt[:2] == [['sensor.p_deferrable0', 'sensor.wattlas_lader_plan'], ['sensor.wattlas_lader_plan']], beholdt
    print('Genforsøg: én forbruger ad gangen, elbilen sidst: OK')

    # 8) ny periode går ikke tabt: er det seneste færdig-tidspunkt passeret uden nulstilling (genstart, rettet tidspunkt), nulstilles "kørt"
    NUL, KOERT = 'automation.wattlas_fleksibel_forbruger_2_ny_periode', 'input_number.wattlas_forbruger2_koert'

    async def nulstil():
        await hass.services.async_call('automation', 'trigger', {'entity_id': NUL, 'skip_condition': False}, blocking=True)
        await hass.async_block_till_done()
        return float(hass.states.get(KOERT).state)
    trig = {x.get('trigger') for x in f[2]['automation'][0]['triggers']}
    assert trig == {'template', 'homeassistant', 'time_pattern'}, trig  # time-entiteter kan ikke bruges i `at:` – en skabelon i stedet
    # (trin 6's "om 6 timer" er efter kl. 18 i morgen tidlig, som today_at() læser som i morges: så er den allerede udløst – start forfra)
    a = hass.states.get(NUL); hass.states.async_set(NUL, a.state, {**a.attributes, 'last_triggered': dt_util.now() - timedelta(days=1)})
    await tal(KOERT, 2)
    sæt('time.wattlas_forbruger2_faerdig', max(dt_util.now() - timedelta(minutes=10), dt_util.start_of_local_day()).strftime('%H:%M:%S'))  # (efter midnat: ikke i går)
    await hass.async_block_till_done()
    assert float(hass.states.get(KOERT).state) == 0, 'udløseren nulstiller selv, når færdig-tidspunktet er nået'
    a = hass.states.get(NUL); hass.states.async_set(NUL, a.state, {**a.attributes, 'last_triggered': dt_util.now() - timedelta(days=1)})  # som om den blev misset
    await tal(KOERT, 2)
    assert await nulstil() == 0, 'tidspunktet er passeret, perioden ikke nulstillet'
    await tal(KOERT, 2)
    assert await nulstil() == 2, 'allerede nulstillet i denne periode'
    sæt('time.wattlas_forbruger2_faerdig', (dt_util.now() + timedelta(minutes=10)).strftime('%H:%M:%S'))
    assert await nulstil() == 2, 'tidspunktet er ikke nået endnu'
    sæt('time.wattlas_forbruger2_faerdig', max(dt_util.now() - timedelta(minutes=10), dt_util.start_of_local_day()).strftime('%H:%M:%S'))  # (efter midnat: ikke i går)
    a = hass.states.get(NUL); hass.states.async_set(NUL, a.state, {**a.attributes, 'last_triggered': dt_util.now() - timedelta(days=1)})
    assert await nulstil() == 0, 'sidste nulstilling ligger før det seneste færdig-tidspunkt (fx genstart over tidspunktet)'
    # udløseren: sand fra færdig-tidspunktet til midnat (fyrer én gang, når den bliver sand)
    vt = next(x['value_template'] for x in f[2]['automation'][0]['triggers'] if x.get('trigger') == 'template')
    for minutter, ventet in ((-1, True), (1, False)):
        sæt('time.wattlas_forbruger2_faerdig', (dt_util.now() + timedelta(minutes=minutter)).strftime('%H:%M:%S'))
        assert Template(vt, hass).async_render() is ventet, (minutter, vt)
    sæt('time.wattlas_forbruger2_faerdig', 'unavailable')
    assert Template(vt, hass).async_render() is False, 'uden indstilling (integrationen nede): ingen fejl, ingen udløsning'
    print('Ny periode efter genstart eller rettet tidspunkt: OK')

    # 9) fjernes Wattlas, slukkes de forbrugere, Wattlas styrer (automationerne forsvinder ved genstarten) – en, brugeren selv styrer, røres ikke
    sys.path.insert(0, str(PK.parent.parent))
    from custom_components.wattlas import _forbrugere_fra
    for n in (1, 2, 3):
        sæt(f'input_boolean.vand{n}', 'on'); sæt(f'switch.wattlas_forbruger{n}_aktiv', 'off' if n == 3 else 'on')
    await _forbrugere_fra(hass); await hass.async_block_till_done()
    assert [hass.states.get(f'input_boolean.vand{n}').state for n in (1, 2, 3)] == ['off', 'off', 'on']
    print('Fjernelse slukker forbrugerne: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
