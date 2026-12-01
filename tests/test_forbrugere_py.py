# Omskrivningen fase 5: de fleksible forbrugeres styring i Python (forbrugere.trin) = automationerne wattlas_forbrugerN_styring fra før
# flytningen (tests/tvilling/wattlas_forbruger*_fase4.yaml). Samme tilfældige tilstande (med alder på tændinger, planer og reserver) køres
# gennem begge; hvert tjenestekald (tænd, sluk, logbog, reserve, kørte timer) skal være ens. Kør: python tests/test_forbrugere_py.py
import asyncio, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import forbrugere as FB
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
FIL = {n: yaml.load((REPO / f'tests/tvilling/wattlas_forbruger{"" if n == 1 else n}_fase4.yaml').read_text(encoding='utf-8'), L_) for n in (1, 2, 3)}


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    assert await async_setup_component(hass, 'input_number', {'input_number': {k: v for n in (1, 2, 3) for k, v in FIL[n]['input_number'].items()}
                                                              | {f'wattlas_forbruger{n}_koert': {'min': 0, 'max': 24, 'step': 0.0001} for n in (1, 2, 3)}})
    styring = [a for n in (1, 2, 3) for a in FIL[n]['automation'] if a['id'].endswith('_styring')]
    assert len(styring) == 3
    # (tidsudløserne ud: ellers kan en automation køre af sig selv midt i Python-runden – testen udløser dem selv)
    styring = [{k: v for k, v in a.items() if k not in ('trigger', 'triggers')} | {'triggers': [{'trigger': 'event', 'event_type': 'wattlas_test_aldrig'}]} for a in styring]
    assert await async_setup_component(hass, 'automation', {'automation': styring})
    await hass.async_block_till_done()
    kald = []

    @callback
    def spy(ev):
        d = ev.data
        if d['domain'] in ('homeassistant', 'logbook') or (d['domain'] == 'input_number' and d['service'] == 'set_value'):
            e = d['service_data'].get('entity_id'); e = e[0] if isinstance(e, list) else e
            kald.append((d['domain'], d['service'], e, d['service_data'].get('value'), d['service_data'].get('message')))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)

    async def taend(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        S(e, 'on' if call.service == 'turn_on' else 'off')
    for t in ('turn_on', 'turn_off'):
        hass.services.async_register('homeassistant', t, taend)
    hass.services.async_register('logbook', 'log', lambda call: None)
    rnd = random.Random(97)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    aid = {n: next(e for e in hass.states.async_entity_ids('automation') if hass.states.get(e).attributes.get('id') == f'wattlas_forbruger{n}_styring') for n in (1, 2, 3)}
    ens, udfald = 0, {'tænd': 0, 'sluk': 0, 'reserve': 0, 'kørt': 0, 'logbog': 0, 'intet': 0}
    for runde in range(1500):
        nu[0] = ur()
        t = nu[0].timestamp()
        tilstand = []  # (entity_id, tilstand, egenskaber, sekunder siden ændring)

        def sat(e, v, siden=0, attr=None):
            tilstand.append((e, str(v), attr or {}, siden))
        for j in (1, 2, 3):
            f = f'wattlas_forbruger{j}'
            sat(f'switch.{f}_aktiv', vaelg('on', 'on', 'off'))
            sat(f'text.{f}_entitet', vaelg(f'input_boolean.pumpe{j}', f'input_boolean.pumpe{j}', 'sensor.x', 'unknown'))
            sat(f'input_boolean.pumpe{j}', vaelg('on', 'off', 'off'), vaelg(10, 100, 200, 700, 5000))
            sat(f'number.{f}_effekt', vaelg(2000, 1200, 6000, 'x')); sat(f'number.{f}_faser', vaelg(1, 3, 3, 'x'))
            sat(f'number.{f}_timer', vaelg(2, 0.5, 0)); sat(f'input_number.{f}_koert', vaelg(0, 0.3, 1.9, 2))
            sat(f'input_number.{f}_reserve', vaelg(0, 0, 4000), vaelg(10, 200, 400))
            sat(FB._plan_eid(j), vaelg(2000, 0, 30, 'unavailable'), vaelg(5, 30, 60, 800))
            sat(f'binary_sensor.{f}_overbelaster', vaelg('off', 'off', 'on')); sat(f'binary_sensor.{f}_over_regulering', vaelg('off', 'on'), vaelg(30, 700))
        for e, v in (('switch.emhass_styring_aktiv', vaelg('on', 'on', 'off')), ('input_boolean.emhass_har_overtaget', vaelg('on', 'on', 'off')),
                     ('binary_sensor.emhass_ui_planfejl', vaelg('off', 'off', 'on')), ('binary_sensor.emhass_ui_data_frisk', vaelg('on', 'on', 'off')),
                     ('binary_sensor.emhass_ui_datafejl', vaelg('off', 'off', 'on')), ('sensor.wattlas_forbrugere_effekt', vaelg(0, 2000, 3200)),
                     ('sensor.emhass_m_grid_out_total_power', vaelg(500, 6000, 'unavailable')), ('number.wattlas_import_graense_w', vaelg(11000, 7000)),
                     ('number.wattlas_fase_graense_a', vaelg(25, 16, 'x')), ('sensor.emhass_solproduktion_samlet', vaelg(0, 3000)),
                     ('sensor.emhass_m_load_w_totalpower', vaelg(800, 2500)), ('sensor.emhass_m_battery_output_w_power', vaelg(-4000, 1000)),
                     ('switch.wattlas_netladning', vaelg('on', 'off'))):
            sat(e, v)
        for i in (1, 2, 3):
            sat(f'sensor.emhass_m_external_ct_w_l{i}', vaelg(800, 4500, 'x')); sat(f'sensor.emhass_m_grid_current_v_l{i}', vaelg(230, 231.5, 'unknown'))

        if rnd.random() < .35:  # en tredjedel af runderne: alt klar til at tænde (så tænd-vejen og kørt-tælleren prøves)
            god = {'switch.emhass_styring_aktiv': 'on', 'input_boolean.emhass_har_overtaget': 'on', 'binary_sensor.emhass_ui_planfejl': 'off',
                   'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_ui_datafejl': 'off', 'sensor.emhass_m_grid_out_total_power': vaelg('500', '500', '8500'),
                   'sensor.wattlas_forbrugere_effekt': vaelg('0', '2000', '4000'),
                   'number.wattlas_import_graense_w': '11000', 'number.wattlas_fase_graense_a': '25'}
            for j in (1, 2, 3):
                f = f'wattlas_forbruger{j}'
                god |= {f'switch.{f}_aktiv': 'on', f'text.{f}_entitet': f'input_boolean.pumpe{j}', f'number.{f}_effekt': vaelg('2000', '1200'),
                        f'number.{f}_timer': '2', f'input_number.{f}_koert': vaelg('0', '1.99'), f'binary_sensor.{f}_overbelaster': 'off',
                        f'binary_sensor.{f}_over_regulering': 'off'}
            for i in (1, 2, 3):
                god |= {f'sensor.emhass_m_external_ct_w_l{i}': vaelg('800', '800', '4300'), f'sensor.emhass_m_grid_current_v_l{i}': '230'}  # (tæt på grænserne)
            tilstand = [(e, god.get(e, v), a, siden) for e, v, a, siden in tilstand]
            tilstand = [(e, v, a, vaelg(5, 5, 5, 800) if e == FB._plan_eid(1) or e.endswith('_plan') else (vaelg(700, 700, 30) if e.startswith('input_boolean.pumpe') else siden))
                        for e, v, a, siden in tilstand]  # (de andre kan være lige tændt: ikke i målingen endnu)
            tilstand = [(e, '2000' if e == FB._plan_eid(1) or e.endswith('_plan') else v, a, siden) for e, v, a, siden in tilstand]

        def gendan():  # (fjernes først: en uændret tilstand ville ellers beholde sin gamle "senest ændret")
            for e, v, a, siden in tilstand:
                hass.states.async_remove(e)
                S(e, v, a, timestamp=t - siden)
        resultat = {}
        nr = rnd.randint(1, 3)
        for vej in ('yaml', 'python'):
            gendan(); kald.clear()
            await hass.async_block_till_done()
            if vej == 'yaml':
                await hass.services.async_call('automation', 'trigger', {'entity_id': aid[nr], 'skip_condition': False}, blocking=True)
            else:
                await FB.trin(hass, nr)
            await hass.async_block_till_done()
            resultat[vej] = list(kald)
        assert resultat['yaml'] == resultat['python'], (runde, nr, resultat, {e: (v, s) for e, v, _a, s in tilstand})
        k = resultat['yaml']
        udfald['tænd'] += any(x[1] == 'turn_on' for x in k); udfald['sluk'] += any(x[1] == 'turn_off' for x in k)
        udfald['reserve'] += any(x[2] and x[2].endswith('_reserve') for x in k); udfald['kørt'] += any(x[2] and x[2].endswith('_koert') for x in k)
        udfald['logbog'] += any(x[0] == 'logbook' for x in k); udfald['intet'] += not k
        ens += 1
    dt_util.now = ur
    # den gamle automations registrering fjernes efter opdateringen (her: forbruger 3 som gendannet, ikke indlæst) – aldrig en indlæst
    from custom_components.wattlas.kerne import _fjern_automationer
    from homeassistant.helpers import entity_registry as er
    reg = er.async_get(hass)
    assert all(reg.async_get(aid[n]) for n in (1, 2, 3))
    S(aid[3], 'unavailable', {'restored': True})
    _fjern_automationer(hass)
    assert reg.async_get(aid[3]) is None and reg.async_get(aid[1]) and reg.async_get(aid[2]), 'kun den gamle fjernes'
    assert all(x > 20 for x in udfald.values()), udfald
    # en enhed, der aldrig svarer, låser ikke forbrugeren: tikket opgives efter TIK_S, og det næste kører igen
    gl_trin, gl_s, n_trin = FB.trin, FB.TIK_S, [0]

    async def haenger(_h, _nr):
        n_trin[0] += 1; await asyncio.sleep(99)
    FB.trin, FB.TIK_S = haenger, .1
    laas = asyncio.Lock()
    await FB._koer(hass, 1, laas); await FB._koer(hass, 1, laas)
    assert n_trin[0] == 2 and not laas.locked(), n_trin
    FB.trin, FB.TIK_S = gl_trin, gl_s
    print(f'Forbrugernes styring i Python = automationerne ({ens} tik, {udfald}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
