# Nødstop, når Wattlas' integration ikke kører, mens den styrer (packages/wattlas/wattlas_noedstop.yaml): hovedafbryderen og indstillingerne
# er integrationens egne og står "unavailable" (gendannet), når koden ikke kan indlæses. Så skal YAML'en give inverteren tilbage, slukke de
# fleksible forbrugere, Wattlas styrede, og sætte varmtvandet tilbage – med de navne, den huskede, mens integrationen kørte.
# Kør: python tests/test_noedstop_uden.py
import asyncio, pathlib, sys, tempfile, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml

REPO = pathlib.Path(__file__).parent.parent
DOED = {'restored': True}  # sådan står en integrations entiteter, når den ikke kunne indlæses


async def main():
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    nd = load_yaml(str(REPO / 'packages/wattlas/wattlas_noedstop.yaml'))
    vv = load_yaml(str(REPO / 'packages/wattlas/wattlas_varmtvand.yaml'))
    for dom in ('input_text', 'input_number', 'input_datetime'):
        assert await async_setup_component(hass, dom, {dom: vv.get(dom) or {}}), dom
    assert await async_setup_component(hass, 'input_boolean', {'input_boolean': {'emhass_har_overtaget': {}}})
    assert await async_setup_component(hass, 'persistent_notification', {})
    assert await async_setup_component(hass, 'template', {'template': nd['template']})
    assert await async_setup_component(hass, 'automation', {'automation': nd['automation'] + vv['automation']})
    kald = []

    async def selvforbrug(call):
        kald.append('selvforbrug'); S('switch.wattlas_netladning', 'off')

    async def sluk(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        kald.append(('sluk', e)); S(e, 'off')

    async def vh(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        kald.append(('temperatur', call.data['temperature'])); S(e, 'eco', {**hass.states.get(e).attributes, 'temperature': call.data['temperature']})
    hass.services.async_register('script', 'emhass_selvforbrug', selvforbrug)
    hass.services.async_register('homeassistant', 'turn_off', sluk)
    hass.services.async_register('water_heater', 'set_temperature', vh)

    async def k(dom, tj, **d):
        await hass.services.async_call(dom, tj, d, blocking=True); await hass.async_block_till_done()

    aut = lambda i: next(e for e in hass.states.async_entity_ids('automation') if hass.states.get(e).attributes.get('id') == i)  # noqa: E731

    async def noedstop():
        await k('automation', 'trigger', entity_id=aut('wattlas_noedstop_uden_integration'), skip_condition=False, variables={'vent_s': 0.1})
        await asyncio.sleep(0.4); await hass.async_block_till_done()
    K = 'sensor.wattlas_styrede_kontakter'

    # 1) integrationen kører: navnene huskes (kun forbrugere, Wattlas styrer)
    for e, s in {'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_forbruger1_aktiv': 'on', 'text.wattlas_forbruger1_entitet': 'switch.pumpe',
                 'switch.wattlas_forbruger2_aktiv': 'off', 'text.wattlas_forbruger2_entitet': 'switch.andet', 'switch.wattlas_forbruger3_aktiv': 'on',
                 'text.wattlas_forbruger3_entitet': 'ikke en kontakt', 'text.wattlas_varmtvand_entitet': 'water_heater.vv', 'text.wattlas_varmtvand_boost': '',
                 'switch.wattlas_varmtvand': 'on', 'number.wattlas_varmtvand_ekstra': '10'}.items():
        S(e, s); await hass.async_block_till_done()
    assert hass.states.get(K).state == 'ok' and hass.states.get(K).attributes['forbrugere'] == ['switch.pumpe'], hass.states.get(K)
    assert hass.states.get(K).attributes['varmtvand'] == 'water_heater.vv', hass.states.get(K)
    # styringen kører og har overtaget: nødstoppet gør intet
    S('input_boolean.emhass_har_overtaget', 'on'); S('switch.pumpe', 'on'); S('switch.andet', 'on'); S('switch.wattlas_netladning', 'on')
    await noedstop()
    assert not kald and hass.states.get('input_boolean.emhass_har_overtaget').state == 'on', kald
    print('Integrationen kører: navnene huskes, nødstoppet gør intet: OK')

    # 2) styringen slået fra (kendt tilstand): det klarer den normale oprydning – nødstoppet gør intet
    S('switch.emhass_styring_aktiv', 'off'); await noedstop()
    assert not kald, kald
    # 3) integrationen kommer lidt efter ved opstarten: hovedafbryderen er tilbage inden for ventetiden – intet sker
    S('switch.emhass_styring_aktiv', 'unavailable', DOED)
    await hass.services.async_call('automation', 'trigger', {'entity_id': aut('wattlas_noedstop_uden_integration'), 'skip_condition': False,
                                                             'variables': {'vent_s': 0.4}}, blocking=False)
    await asyncio.sleep(0.1); S('switch.emhass_styring_aktiv', 'on'); await asyncio.sleep(0.6); await hass.async_block_till_done()
    assert not kald and hass.states.get('input_boolean.emhass_har_overtaget').state == 'on', kald
    print('Styring fra, eller integrationen kommer inden for ventetiden: intet nødstop: OK')

    # 4) integrationen kører ikke: alt Wattlas' står "unavailable" – forbrugeren slukkes, inverteren gives tilbage, besked
    for e in ('switch.emhass_styring_aktiv', 'switch.wattlas_forbruger1_aktiv', 'text.wattlas_forbruger1_entitet', 'switch.wattlas_forbruger2_aktiv',
              'text.wattlas_forbruger2_entitet', 'switch.wattlas_forbruger3_aktiv', 'text.wattlas_forbruger3_entitet', 'text.wattlas_varmtvand_entitet',
              'text.wattlas_varmtvand_boost', 'switch.wattlas_varmtvand', 'number.wattlas_varmtvand_ekstra'):
        S(e, 'unavailable', DOED); await hass.async_block_till_done()
    # Wattlas havde hævet målet fra 50 til 60 (sat efter, at alt er utilgængeligt: ved opstarten er det sådan fra starten)
    S('input_number.wattlas_varmtvand_brugerens', '50'); S('input_number.wattlas_varmtvand_sat', '60')
    S('water_heater.vv', 'eco', {'temperature': 60, 'max_temp': 65}); await hass.async_block_till_done(); kald.clear()
    assert hass.states.get(K).state == 'integrationen kører ikke' and hass.states.get(K).attributes['forbrugere'] == ['switch.pumpe'], hass.states.get(K)
    assert hass.states.get(K).attributes['varmtvand'] == 'water_heater.vv', 'de huskede navne står'
    await noedstop()
    assert ('sluk', 'switch.pumpe') in kald and ('sluk', 'switch.andet') not in kald, ('kun Wattlas\' forbrugere', kald)
    assert 'selvforbrug' in kald and hass.states.get('input_boolean.emhass_har_overtaget').state == 'off', kald
    from homeassistant.components import persistent_notification as pn
    assert 'wattlas_noedstop' in pn._async_get_or_create_notifications(hass), 'besked til brugeren'
    print('Integrationen kører ikke: forbrugeren slukket, inverteren givet tilbage: OK')

    # 5) varmtvandet: dets egen automation (den reagerer på 'har overtaget') har sat målet tilbage med det huskede navn – også ved næste kørsel
    await k('automation', 'trigger', entity_id=aut('wattlas_varmtvand'), skip_condition=False, variables={'vent_s': 0.2})
    await asyncio.sleep(0.6); await hass.async_block_till_done()
    assert ('temperatur', 50.0) in kald or ('temperatur', 50) in kald, ('brugerens mål tilbage', kald)
    print('Integrationen kører ikke: varmtvandets mål sat tilbage: OK')

    # 6) inverteren svarer ikke (netladningen står stadig): "har overtaget" står, så der prøves igen
    kald.clear(); S('input_boolean.emhass_har_overtaget', 'on')
    hass.services.async_remove('script', 'emhass_selvforbrug')
    hass.services.async_register('script', 'emhass_selvforbrug', lambda call: kald.append('selvforbrug'))
    S('switch.wattlas_netladning', 'on'); await noedstop()
    assert 'selvforbrug' in kald and hass.states.get('input_boolean.emhass_har_overtaget').state == 'on', kald
    print('Inverteren svarer ikke: "har overtaget" står til næste forsøg: OK')
    await hass.async_stop(force=True)
    await rigtige_scripts()


async def rigtige_scripts():
    """Med de rigtige scripts (selvforbrug → stop netopladning → skriv tal) og en Deye-agtig kanal, hvor alt integrationens står
    "unavailable": netladningen slås fra, programmernes SOC skrives (reserve 15 %, brugerens kendes ikke), 0 W skrives aldrig, og
    "har overtaget" slukkes. (Deye beholder sine programmer i inverteren – her skal Wattlas selv skrive dem tilbage.)"""
    import sys
    sys.path.insert(0, str(REPO))
    from custom_components.wattlas.hjaelpere import HJAELPERE
    from custom_components.wattlas.sensor import SENSORER
    hass = core.HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    loader.async_setup(hass)
    assert await bootstrap.async_load_base_functionality(hass)
    await hass.config.async_set_time_zone('Europe/Copenhagen')
    hass.set_state(core.CoreState.running)
    S = hass.states.async_set
    pk = {n: load_yaml(str(REPO / f'packages/wattlas/{n}.yaml')) for n in ('emhass_forbindelse', 'wattlas_skygge', 'wattlas_noedstop')}
    for dom in ('input_boolean', 'input_number', 'input_datetime', 'input_text'):
        conf = {k: v for p in pk.values() for k, v in (p.get(dom) or {}).items()}
        assert await async_setup_component(hass, dom, {dom: conf}), dom
    for dom, conf in (('persistent_notification', {}), ('system_log', {}), ('script', pk['emhass_forbindelse']['script']),
                      ('template', (pk['wattlas_skygge'].get('template') or []) + pk['wattlas_noedstop']['template']),
                      ('automation', pk['wattlas_noedstop']['automation'])):
        assert await async_setup_component(hass, dom, {dom: conf}), dom
    await hass.async_block_till_done()
    for e in {h.entity_id for h in HJAELPERE} | {f'{b.domaene}.{b.noegle}' for b in SENSORER}:
        S(e, 'unavailable', DOED)  # integrationen kunne ikke indlæses
    kald = []

    async def skriv(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        v = {'turn_on': 'on', 'turn_off': 'off'}.get(call.service, call.data.get('value'))
        kald.append((e, v)); S(e, str(v), hass.states.get(e).attributes if hass.states.get(e) else {})
    for dom, tj in (('number', 'set_value'), ('switch', 'turn_on'), ('switch', 'turn_off')):
        hass.services.async_register(dom, tj, skriv)
    S('binary_sensor.wattlas_konfigureret', 'off')  # (startspærren falder også, når integrationens grænser mangler – stop må ikke afhænge af den)
    for i in range(1, 7):
        S(f'number.wattlas_program_{i}_soc', '40', {'min': 0, 'max': 100}); S(f'number.wattlas_program_{i}_power', '8000', {'min': 0, 'max': 12000})
        S(f'switch.emhass_netladning_p{i}', 'on' if i in (2, 3) else 'off')
    S('switch.wattlas_netladning', 'on'); S('switch.wattlas_solsalg', 'off')
    await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': 'input_boolean.emhass_har_overtaget'}, blocking=True)
    aut = next(e for e in hass.states.async_entity_ids('automation') if hass.states.get(e).attributes.get('id') == 'wattlas_noedstop_uden_integration')
    await hass.services.async_call('automation', 'trigger', {'entity_id': aut, 'skip_condition': False, 'variables': {'vent_s': 0.1}}, blocking=True)
    await asyncio.sleep(0.5); await hass.async_block_till_done()
    assert all(hass.states.get(e).state == 'off' for e in ['switch.wattlas_netladning'] + [f'switch.emhass_netladning_p{i}' for i in range(1, 7)]), kald
    assert all(float(hass.states.get(f'number.wattlas_program_{i}_soc').state) == 15 for i in range(1, 7)), ('programmernes SOC = reserven 15 %', kald)
    assert not any(e.endswith('_power') for e, _ in kald), ('0 W/ukendt effekt skrives aldrig', kald)
    assert hass.states.get('input_boolean.emhass_har_overtaget').state == 'off', kald
    print('Med de rigtige scripts og en Deye-agtig kanal: netladning fra, programmerne i selvforbrug, givet tilbage: OK')

    # Wattlas havde sat programmerne på 0 W (batteriet holdes). Uden den spejlede afladegrænse ville de blive stående: batteriet aflader ikke,
    # og ved fuldt batteri lukker Deye for solen. Spejlet lærte grænsen, mens integrationen kørte, og husker den, når alt er "unavailable"
    K = 'sensor.wattlas_styrede_kontakter'
    S('switch.emhass_styring_aktiv', 'on'); S('sensor.emhass_ui_afladegraense_w', '9240'); S('number.wattlas_reserve', '30'); S('text.wattlas_forbruger1_entitet', 'switch.x')
    await hass.async_block_till_done()
    assert float(hass.states.get(K).attributes['aflad_w']) == 9240, hass.states.get(K)
    for e in ('switch.emhass_styring_aktiv', 'sensor.emhass_ui_afladegraense_w', 'number.wattlas_reserve', 'text.wattlas_forbruger1_entitet'):
        S(e, 'unavailable', DOED)
    await hass.async_block_till_done()
    assert float(hass.states.get(K).attributes['aflad_w']) == 9240, ('grænsen huskes, når integrationen er død', hass.states.get(K))
    for i in range(1, 7):
        S(f'number.wattlas_program_{i}_power', '0', {'min': 0, 'max': 12000}); S(f'switch.emhass_netladning_p{i}', 'on' if i == 1 else 'off')
    S('switch.wattlas_netladning', 'on'); kald.clear()
    await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': 'input_boolean.emhass_har_overtaget'}, blocking=True)
    await hass.services.async_call('automation', 'trigger', {'entity_id': aut, 'skip_condition': False, 'variables': {'vent_s': 0.1}}, blocking=True)
    await asyncio.sleep(0.5); await hass.async_block_till_done()
    assert all(float(hass.states.get(f'number.wattlas_program_{i}_power').state) == 9000 for i in range(1, 7)), ('sidste kendte grænse (hele 500 W)', kald)
    assert all(float(hass.states.get(f'number.wattlas_program_{i}_soc').state) == 30 for i in range(1, 7)), ('brugerens reserve 30 %, ikke 15', kald)
    assert hass.states.get('input_boolean.emhass_har_overtaget').state == 'off', kald
    print('Programmerne stod på 0 W: den sidste kendte afladegrænse og brugerens reserve skrives: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
