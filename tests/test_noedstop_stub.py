# Fase 8: stubbens nødstop og reguleringsvagt (__init__.py) og planens forbrugere/varmtvand (noedstop_plan.py) – erstatter YAML-nødstoppet
# (wattlas_noedstop.yaml: test_noedstop_uden + test_reguleringsvagt). Inverterens kald og tjek: test_noedstop_plan (tvilling mod selvforbruget).
import asyncio, pathlib, sys
from datetime import timedelta
REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
import custom_components.wattlas as S  # noqa: E402
from custom_components.wattlas import noedstop_plan as NP  # noqa: E402

NU = [1000.0]
S.tid.monotonic = lambda: NU[0]  # (stubbens eget ur: testen flytter tiden)
OV = 'input_boolean.emhass_har_overtaget'
KALD = [[]]  # (den aktuelle opsætnings kaldliste – stubbens pause skrives ind i den)


async def _pause(s):  # (stubbens asyncio.sleep: testens ur står stille, så pausen optages i stedet – audit 3/12 A2)
    KALD[0].append(('pause', s, '', None))
S.asyncio = __import__('types').SimpleNamespace(sleep=_pause, shield=__import__('asyncio').shield)  # (1.1.5: stubbens gem skærmes)
PLAN = {'overtaget': True,
        'forbrugere': [['homeassistant', 'turn_off', {'entity_id': 'switch.forbruger'}, "{{ is_state('switch.forbruger', 'on') }}"]],
        'varmtvand': [['number', 'set_value', {'entity_id': 'number.vvb', 'value': "{{ states('input_number.vvb_bruger') | float }}"},
                       "{{ states('input_number.vvb_bruger') | float(0) > 0 }}"]],
        'inverter': [['switch', 'turn_off', {'entity_id': 'switch.inv_netladning'}],
                     ['number', 'set_value', {'entity_id': 'number.inv_p1_soc', 'value': 15}]],
        'tjek': "{{ is_state('switch.inv_netladning', 'off') and states('number.inv_p1_soc') | float(-1) == 15 }}",
        'tjek_mild': "{{ is_state('switch.inv_netladning', 'off') and (not has_value('number.inv_p1_soc') or states('number.inv_p1_soc') | float(-1) == 15) }}"}


class Kerne:
    def __init__(self, fejl=None, svar=True): self.fejl, self.svar = fejl, svar
    async def async_setup(self, hass, config):
        if self.fejl == 'setup': raise RuntimeError('kerne')
        return self.svar
    async def async_setup_entry(self, hass, entry):
        if self.fejl == 'entry': raise RuntimeError('entry')
        return True


async def opsaet(plan, kerne, haenger=False, fejler=(), soc_vaek=False, overtaget='on', script=False, data=None, tilst=(), husk=(), imens=None):
    hass = await ny_hass()
    if data is not None:  # (opsætningens data: kanal og prefix)
        import types
        hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=data)]
    kald = KALD[0] = []

    async def falsk(call):
        e = call.data.get('entity_id', '')
        kald.append((call.domain, call.service, e or call.data.get('topic', ''),
                     call.data.get('value', call.data.get('payload', (call.data.get('custom_profile') or {}).get('transactionId')))))
        if e in (imens or {}): hass.states.async_set(*imens[e])  # (noget andet sker, mens kaldet står på)
        if e in fejler: raise HomeAssistantError('svarer ikke')
        if call.service == 'turn_off' and not haenger: hass.states.async_set(e, 'off')
        if call.service == 'set_value' and not (soc_vaek and e == 'number.inv_p1_soc'): hass.states.async_set(e, str(float(call.data['value'])))
        if call.service == 'select_option' and not haenger: hass.states.async_set(e, call.data['option'])
    for d, t in (('switch', 'turn_off'), ('number', 'set_value'), ('homeassistant', 'turn_off'), ('input_boolean', 'turn_off'), ('select', 'select_option'), ('mqtt', 'publish'),
                 ('huawei_solar', 'set_maximum_feed_grid_power'), ('huawei_solar', 'stop_forcible_charge'), ('ocpp', 'set_charge_rate')):
        hass.services.async_register(d, t, falsk)
    if script:
        async def selvforbrug(call):
            kald.append(('script', 'emhass_selvforbrug', '', None)); hass.states.async_set('switch.wattlas_netladning', 'off')
        hass.services.async_register('script', 'emhass_selvforbrug', selvforbrug)
        hass.states.async_set('switch.wattlas_netladning', 'on')
    for e, v in (('switch.forbruger', 'on'), ('switch.inv_netladning', 'on'), ('switch.inv_battery_grid_charging', 'on'),
                 *((f'select.inv_program_{i}_charging', 'Disabled') for i in range(1, 7)), ('number.inv_p1_soc', '40'), ('number.vvb', '60'),
                 ('input_number.vvb_bruger', '50'), (OV, overtaget), ('input_boolean.emhass_opstart_klar', 'on'), ('script.emhass_start', 'off')):
        hass.states.async_set(e, v)
    if soc_vaek:
        hass.states.async_set('number.inv_p1_soc', 'unavailable')
    for e, v, *a in tilst:
        hass.states.async_set(e, v, *a)
    if husk:  # (integrationens gemte tilstande fra sidste kørsel – fx kanalens hukommelse, når integrationen ikke kører)
        from homeassistant.core import State
        from homeassistant.helpers import restore_state
        from homeassistant.util import dt as dt_util
        rs = restore_state.async_get(hass)
        for e, v in husk:
            rs.last_states_by_entity_id[e] = restore_state.StoredState(State(e, v), None, dt_util.utcnow())
    if plan is not None:
        await S.Store(hass, 1, S.NS).async_save(plan)
    ur = S._indlaes_kerne
    S._indlaes_kerne = (lambda: (_ for _ in ()).throw(ImportError('prøve'))) if kerne is None else (lambda: kerne)
    try:
        assert await S.async_setup(hass, {}) is True
        await S.async_setup_entry(hass, None)
    finally:
        S._indlaes_kerne = ur
    await hass.async_block_till_done()
    return hass, hass.data[S.NS], kald


def beskeder(hass):
    return [n['message'] for n in S.pn._async_get_or_create_notifications(hass).values()]


async def main():
    # 1) kernen kan ikke indlæses / sættes op (også halvt): forbrugere, varmtvand og inverter afspilles; "har overtaget" først slukket, når
    #    tjekket holder; besked; derefter intet mere
    for kerne in (None, Kerne('setup'), Kerne(svar=False), Kerne('entry')):
        hass, ns, kald = await opsaet(PLAN, kerne)
        assert ns.doed and NP.noedstop_aktiv(hass), kerne
        assert kald == [('homeassistant', 'turn_off', 'switch.forbruger', None), ('number', 'set_value', 'number.vvb', '50.0'),  # (data som tekst)
                        ('switch', 'turn_off', 'switch.inv_netladning', None), ('number', 'set_value', 'number.inv_p1_soc', 15),
                        ('input_boolean', 'turn_off', OV, None)], (kerne, kald)
        assert ns.plan['overtaget'] is False and (await ns.lager.async_load())['overtaget'] is False
        assert any('givet tilbage' in b for b in beskeder(hass)), beskeder(hass)
        kald.clear(); await ns.minut()
        assert kald == [], 'givet tilbage: intet mere'
        await hass.async_stop(force=True)
    # 2) inverteren svarer ikke (netladningen bliver "on"): "har overtaget" står, og der prøves igen hvert minut
    hass, ns, kald = await opsaet(PLAN, None, haenger=True)
    assert ns.plan['overtaget'] is True and ('input_boolean', 'turn_off', OV, None) not in kald
    n = len(kald); await ns.minut()
    assert ('switch', 'turn_off', 'switch.inv_netladning', None) in kald[n:] and ns.plan['overtaget'] is True, kald[n:]
    await hass.async_stop(force=True)
    # 3) programmets tal er ikke landet (Solarman halvt klar ved opstart: enheden utilgængelig): det strenge tjek holder ikke de første
    #    10 min – der prøves igen; derefter tåles en utilgængelig enhed (mildt tjek), så der ikke prøves for evigt
    NU[0] = 1000.0
    hass, ns, kald = await opsaet(PLAN, None, soc_vaek=True)
    assert ns.plan['overtaget'] is True
    NU[0] += 300; await ns.minut(); assert ns.plan['overtaget'] is True, 'stadig strengt efter 5 min'
    NU[0] += 400; await ns.minut(); assert ns.plan['overtaget'] is False, 'mildt efter 10 min'
    await hass.async_stop(force=True)
    # 4) et kald fejler: resten køres alligevel
    hass, ns, kald = await opsaet(PLAN, None, fejler=('switch.forbruger',))
    assert [k[2] for k in kald][:4] == ['switch.forbruger', 'number.vvb', 'switch.inv_netladning', 'number.inv_p1_soc'] and not ns.plan['overtaget']
    await hass.async_stop(force=True)
    # 5) tjekket kan ikke regnes: ikke givet tilbage (prøves igen)
    hass, ns, kald = await opsaet(PLAN | {'tjek': "{{ states('switch.inv_netladning') | float }}"}, None)
    assert ns.plan['overtaget'] is True
    assert any('skiftes ud, når det er sket' in b for b in beskeder(hass)), ('audit 4/12 B1: besked straks, også uden bekræftelse', beskeder(hass))
    await hass.async_stop(force=True)
    # 6) Wattlas havde ikke overtaget: intet til inverteren – men besked om, at Wattlas ikke kører (audit 4/12 B1)
    hass, ns, kald = await opsaet(PLAN | {'overtaget': False}, None, overtaget='off')
    assert kald == [] and [b for b in beskeder(hass) if 'styrede ikke inverteren' in b] and not any('laderens app' in b for b in beskeder(hass)), beskeder(hass)
    await hass.async_stop(force=True)
    # audit 4/12 C5: elbil-laderen stoppes af nødstoppet (også når inverteren ikke var overtaget) – OCPP: 0 A på transaktionen (som tal)
    hass, ns, kald = await opsaet(None, None)
    import types
    hass.data['wattlas_lader'] = types.SimpleNamespace(sendt=10, skygge=False, d={'slags': 'ocpp', 'devid': 'lader', 'transaktion': 'sensor.tx',
                                                                                'effekt': 'sensor.lader_w'})
    LP = NP.lader(hass)
    E = hass.data['wattlas_lader']
    hass.states.async_set('number.lader_a', '16', {'min': 6})
    for d, ventet in (({'slags': 'entiteter', 'til_fra': 'switch.lader', 'strom': 'number.lader_a'}, [('homeassistant', 'turn_off', 'switch.lader'), ('number', 'set_value', 6)]),
                      ({'slags': 'entiteter', 'strom': 'number.lader_a'}, [('number', 'set_value', 0)]),
                      ({'slags': 'entiteter', 'stop': 'button.stop'}, [('button', 'press', 'button.stop')]),
                      ({'slags': 'easee', 'enhed': 'x'}, [('easee', 'action_command', 'pause'), ('easee', 'set_charger_dynamic_limit', 0)])):
        E.d = d
        fik = [(k[0], k[1], k[2].get('entity_id') if k[0] in ('homeassistant', 'button') else k[2].get('value', k[2].get('action_command', k[2].get('current'))))
               for k in NP.lader(hass)]
        assert fik == ventet, (d, fik)
    E.d = {'slags': 'ocpp', 'devid': 'lader', 'transaktion': 'sensor.tx', 'effekt': 'sensor.lader_w'}
    hass.data['wattlas_lader'].skygge = True
    assert NP.lader(hass) == [], 'skygge: Wattlas har ikke sendt noget – laderen røres ikke'
    await hass.async_stop(force=True)
    # (audit 5/12 A1: OCPP melder i kW – 11,04 kW er ikke "under 300"; en omvendt strømtang melder negativt)
    for w, ventet, enhed in (('3000', True, 'W'), ('0', False, 'W'), ('unavailable', True, 'W'), ('11.04', True, 'kW'), ('0.1', False, 'kW'),
                             ('-11000', True, 'W'), ('-0.05', False, 'kW')):
        hass, ns, kald = await opsaet(PLAN | {'overtaget': False, 'lader': LP}, None, overtaget='off',
                                      tilst=(('sensor.tx', '42'), ('sensor.lader_w', w, {'unit_of_measurement': enhed})))
        assert (('ocpp', 'set_charge_rate', '', 42) in kald) is ventet, (w, kald)
        await hass.async_stop(force=True)
    # (Fable-audit 1.1.15 #8) HA har glemt nummeret (0), men laderen lader stadig på det: Wattlas' huskede nummer bruges
    hass, ns, kald = await opsaet(None, None)
    hass.data['wattlas_lader'] = types.SimpleNamespace(sendt=10, skygge=False, lader=types.SimpleNamespace(tx=42), d={'slags': 'ocpp', 'devid': 'lader',
                                                       'transaktion': 'sensor.tx', 'effekt': 'sensor.lader_w'})
    LP2 = NP.lader(hass)
    await hass.async_stop(force=True)
    hass, ns, kald = await opsaet(PLAN | {'overtaget': False, 'lader': LP2}, None, overtaget='off',
                                  tilst=(('sensor.tx', '0'), ('sensor.lader_w', '11000', {'unit_of_measurement': 'W'})))
    assert ('ocpp', 'set_charge_rate', '', 42) in kald, kald
    await hass.async_stop(force=True)
    hass, ns, kald = await opsaet(PLAN | {'overtaget': False}, None, overtaget='off', data={'lader': {'slags': 'ocpp'}})
    assert any('laderens app' in b for b in beskeder(hass)), ('en elbil-lader styres ikke af nødstoppet: sagt', beskeder(hass))
    await hass.async_stop(force=True)
    # 7) ingen plan (resten fejlede allerede ved første opstart efter opdateringen): selvforbrugs-scriptet, hvis det findes; ellers besked
    hass, ns, kald = await opsaet(None, None, script=True)
    assert ('script', 'emhass_selvforbrug', '', None) in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    await hass.async_stop(force=True)
    hass, ns, kald = await opsaet(None, None)
    assert kald == [] and any('egen app' in b for b in beskeder(hass)), beskeder(hass)
    await hass.async_stop(force=True)
    # … Deye-familien (fase 7: mellemleddene er integrationens, så scriptet kan ikke skrive gennem dem): stubben regner planen selv ud fra
    #    opsætningens navne – direkte til inverteren, og "har overtaget" slukkes, når tjekket holder
    hass, ns, kald = await opsaet(None, None, script=True, data={'kanal': 'deye', 'prefix': 'inv'})
    assert ('switch', 'turn_off', 'switch.inv_battery_grid_charging', None) in kald and ('number', 'set_value', 'number.inv_program_1_soc', 15) in kald, kald
    assert ('script', 'emhass_selvforbrug', '', None) not in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    await hass.async_stop(force=True)
    # … også ved en fjernelse med død kerne: HA har slettet opsætningen, før async_remove_entry kaldes – planen regnes ud fra den kopi,
    #    async_remove_entry får med (Fable-review 3/12 fund 2/4)
    import types
    hass, ns, kald = await opsaet(None, None)
    assert kald == [] and not hass.config_entries.async_entries('wattlas')
    import os
    vaerdier = os.path.join(hass.config.config_dir, '.storage', 'wattlas_indstillinger_vaerdier')  # (indstillingernes lager fra en tidligere kørsel)
    os.makedirs(os.path.dirname(vaerdier), exist_ok=True)
    open(vaerdier, 'w', encoding='utf-8').write('{"version": 1, "minor_version": 1, "key": "wattlas_indstillinger_vaerdier", "data": {}}')
    await S.async_remove_entry(hass, types.SimpleNamespace(data={'kanal': 'deye', 'prefix': 'inv'}))
    assert ('switch', 'turn_off', 'switch.inv_battery_grid_charging', None) in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    assert not os.path.exists(vaerdier), 'audit B2: indstillingernes lager ryddes også, når kun stubben kører'
    from homeassistant.helpers import issue_registry as ir_
    fj = ir_.async_get(hass).async_get_issue('wattlas', 'fjernet')  # audit 4/12 B4: samme kvittering som kernens fjernelse
    assert fj is not None and fj.translation_key == 'fjernet', fj
    # audit 5/12 D4: … inverteren svarer ikke (står overtaget): "tjek inverteren", ældre filer flyttes, og opdateringens reparationer ryddes
    hass2, ns2, kald2 = await opsaet(None, None, haenger=True)
    os.makedirs(os.path.join(hass2.config.config_dir, 'packages', 'wattlas'), exist_ok=True)
    open(os.path.join(hass2.config.config_dir, 'configuration.yaml'), 'w', encoding='utf-8').write('homeassistant: {}\n')
    ir_.async_create_issue(hass2, 'wattlas', 'genstart', is_fixable=False, severity=ir_.IssueSeverity.WARNING, translation_key='genstart')
    ir_.async_create_issue(hass2, 'wattlas', 'styring_fra_nedgradering', is_fixable=False, is_persistent=True, severity=ir_.IssueSeverity.WARNING,
                           translation_key='styring_fra_nedgradering')  # (1.1.2: den gemte reparation ryddes også af stubben)
    await S.async_remove_entry(hass2, types.SimpleNamespace(data={'kanal': 'deye', 'prefix': 'inv'}))
    fj2 = ir_.async_get(hass2).async_get_issue('wattlas', 'fjernet')
    assert fj2 is not None and fj2.translation_key == 'fjernet_tjek' and 'flyttet til' in fj2.translation_placeholders['backup'], fj2
    assert ir_.async_get(hass2).async_get_issue('wattlas', 'genstart') is None, 'D4: opdateringens reparationer ryddes'
    assert ir_.async_get(hass2).async_get_issue('wattlas', 'styring_fra_nedgradering') is None, 'stubbens fjernelse rydder reparationen om nedgraderingen'
    await hass2.async_stop(force=True)
    # … og deaktiveret med død kerne, mens Wattlas havde overtaget: "tjek inverteren"
    ns.plan = {**ns.plan, 'overtaget': True}
    await S.async_unload_entry(hass, types.SimpleNamespace(disabled_by='user', data={}))
    assert ir_.async_get(hass).async_get_issue('wattlas', 'deaktiveret_tjek') is not None
    ns.plan = {**ns.plan, 'overtaget': False}
    # review 4/12: … også uden NS (Wattlas aldrig indlæst), og en levende Store (kernen døde efter indstilling.opret) tømmes og skriver ikke igen
    from homeassistant.helpers.storage import Store
    hass.data.pop(S.NS, None)
    for levende in (False, True):
        open(vaerdier, 'w', encoding='utf-8').write('{"version": 1, "minor_version": 1, "key": "wattlas_indstillinger_vaerdier", "data": {}}')
        if levende:
            st, d = Store(hass, 1, 'wattlas_indstillinger_vaerdier'), {'number.wattlas_fase_graense_a': [16, 'x']}
            hass.data['wattlas_indstillinger_lager'] = (st, d)
            st.async_delay_save(lambda: d, 60)
        await S.async_remove_entry(hass, types.SimpleNamespace(data={'kanal': 'deye', 'prefix': 'inv'}))
        await hass.async_block_till_done()
        # audit 6/12 fund 10: uden nødstop (deaktiveret, så genstartet) afgør den gemte "tjek inverteren" kvitteringen: første gang fandtes
        # den (oprettet ovenfor) = "tjek inverteren"; anden gang ikke = "fjernet". Selve den gemte ryddes begge gange
        fj = ir_.async_get(hass).async_get_issue('wattlas', 'fjernet')
        assert fj is not None and fj.translation_key == ('fjernet' if levende else 'fjernet_tjek'), (levende, fj and fj.translation_key)
        assert fj.severity == (ir_.IssueSeverity.WARNING if levende else ir_.IssueSeverity.ERROR)
        assert ir_.async_get(hass).async_get_issue('wattlas', 'deaktiveret_tjek') is None
        assert not os.path.exists(vaerdier), ('review 4/12: lageret ryddes uden NS', levende)
        assert not levende or d == {}, 'den levende Store tømmes'
    await hass.async_stop(force=True)
    assert not os.path.exists(vaerdier), 'nedlukningen skriver ikke lageret igen'
    # … fase 8: en plan gemt af en ældre version kan nævne selvforbrugs-scriptet, som ikke findes mere – den regnes så forfra (Deye: direkte)
    gl_plan = {**PLAN, 'inverter': [['script', 'emhass_selvforbrug', {}]], 'tjek': '{{ false }}', 'tjek_mild': '{{ false }}'}
    hass, ns, kald = await opsaet(gl_plan, None, data={'kanal': 'deye', 'prefix': 'inv'})
    assert ('switch', 'turn_off', 'switch.inv_battery_grid_charging', None) in kald and ('number', 'set_value', 'number.inv_program_1_soc', 15) in kald, kald
    assert ('input_boolean', 'turn_off', OV, None) in kald, ('givet tilbage: har overtaget slukkes', kald)
    await hass.async_stop(force=True)
    # … men et kald med "hvis" (kanalerne med styring i Python: selvforbruget gennem kernen) må mangle – kanalens "slip" står i planen
    #    og afspilles, også når planen ikke kan regnes forfra (resten kan ikke indlæses)
    vogtet = {**PLAN, 'inverter': [['wattlas', 'selvforbrug', {}, "{{ has_value('switch.wattlas_growatt_netladning') }}"]],
              'slip': [['switch', 'turn_off', {'entity_id': 'switch.inv_netladning'}]], 'tjek': "{{ is_state('switch.inv_netladning', 'off') }}",
              'tjek_mild': "{{ is_state('switch.inv_netladning', 'off') }}"}
    hass, ns, kald = await opsaet(vogtet, None)
    assert ('switch', 'turn_off', 'switch.inv_netladning', None) in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    assert not any('egen app' in b for b in beskeder(hass)), beskeder(hass)
    await hass.async_stop(force=True)
    # … og med integrationens egne driftsflag (fase 8: switch.emhass_har_overtaget): det, der står "on", slås fra, når inverteren er givet tilbage
    hass, ns, kald = await opsaet(PLAN, None, overtaget='off', tilst=(('switch.emhass_har_overtaget', 'on'),))
    assert ('switch', 'turn_off', 'switch.emhass_har_overtaget', None) in kald and ('input_boolean', 'turn_off', OV, None) not in kald, kald
    await hass.async_stop(force=True)
    # 8) kernen kører: intet nødstop – men vagten (3 min uden gennemført regulering) sætter inverteren i selvforbrug, én gang pr. stop,
    #    og beholder styringen (kun inverterens kald, "har overtaget" står)
    NU[0] = 1000.0
    hass, ns, kald = await opsaet(PLAN, Kerne())
    assert not ns.doed and not NP.noedstop_aktiv(hass) and kald == []
    NU[0] += 170; await ns.minut(); assert kald == []
    NU[0] += 20; await ns.minut()
    assert [k[2] for k in kald] == ['switch.inv_netladning', 'number.inv_p1_soc'] and ns.plan['overtaget'] is True, kald
    assert any('regulere' in b for b in beskeder(hass))
    NU[0] += 60; await ns.minut(); assert len(kald) == 2, 'én gang pr. stop'
    ns.runde(); NU[0] += 100; await ns.minut(); assert len(kald) == 2
    NU[0] += 100; await ns.minut(); assert len(kald) == 4, 'nyt stop: igen'
    for e, v in (('input_boolean.emhass_opstart_klar', 'off'), ('script.emhass_start', 'on'), (OV, 'off')):  # opstart / start-script / ikke overtaget
        ns.runde(); NU[0] += 400; hass.states.async_set(e, v); n = len(kald); await ns.minut()
        assert len(kald) == n, e
        hass.states.async_set(e, {'input_boolean.emhass_opstart_klar': 'on', 'script.emhass_start': 'off', OV: 'on'}[e])
    await hass.async_stop(force=True)
    # 1.1.10: gik et kald ikke igennem, er inverteren måske ikke i selvforbrug – beskeden siger det, og der prøves igen næste minut, til det lykkes
    fejler = {'number.inv_p1_soc'}
    hass, ns, kald = await opsaet(PLAN, Kerne(), fejler=fejler)
    NU[0] += 200; await ns.minut(); n = len(kald)
    assert n and any('svarede ikke på alt' in b for b in beskeder(hass)) and not any('er sat i selvforbrug' in b for b in beskeder(hass)), beskeder(hass)
    S.pn.async_dismiss(hass, 'wattlas_reguleringsvagt')
    NU[0] += 60; await ns.minut(); assert len(kald) > n, 'vagten gav op efter et kald, der fejlede'
    assert not any('regulere' in b for b in beskeder(hass)), 'beskeden om fejlen kommer én gang, ikke hvert minut'
    fejler.clear(); NU[0] += 60; await ns.minut(); n = len(kald)
    NU[0] += 60; await ns.minut(); assert len(kald) == n, 'lykkedes: én gang pr. stop'
    await hass.async_stop(force=True)
    # … og netladningens "fra" (egen betingelse første gang) sendes, til det er nået frem, selv om HA viser "fra" (en ældre læsning) – derefter kun efter
    # visningen. Så længe et kald fejler, er inverteren ikke givet tilbage
    plan = {**PLAN, 'inverter': [['switch', 'turn_off', {'entity_id': 'switch.inv_netladning'}, "{{ is_state('switch.inv_netladning', 'on') }}",
                                  "{{ is_state('switch.inv_netladning', 'on') or is_state('switch.inv_netladning', 'off') }}"],
                                 ['number', 'set_value', {'entity_id': 'number.inv_p1_soc', 'value': 15}, '{{ false }}']]}
    for kerne in (Kerne(), None):
        fejler = {'switch.inv_netladning'}
        hass, ns, kald = await opsaet(plan, kerne, fejler=fejler, tilst=(('switch.inv_netladning', 'off'),))
        kald.clear(); ns._naaet.clear(); ns.plan = {**plan, 'overtaget': True, 'tjek': '{{ true }}', 'tjek_mild': '{{ true }}'}
        NU[0] += 400; await ns.minut()
        assert [k[2] for k in kald if k[2].endswith(('netladning', 'p1_soc'))][:1] == ['switch.inv_netladning'], (kerne, kald)
        assert 'number.inv_p1_soc' not in [k[2] for k in kald], 'en almindelig betingelse gælder også første gang'
        n = len(beskeder(hass)); kald.clear(); NU[0] += 60; await ns.minut()
        assert 'switch.inv_netladning' in [k[2] for k in kald] and ns.plan['overtaget'] is True, (kerne, 'kaldet fejlede: prøves igen, og ikke givet tilbage', kald)
        assert not any('er sat i selvforbrug' in b for b in beskeder(hass)) and len(beskeder(hass)) == n, beskeder(hass)
        fejler.clear(); kald.clear(); NU[0] += 60; await ns.minut()
        assert 'switch.inv_netladning' in [k[2] for k in kald], (kerne, 'prøves, til det er nået frem', kald)
        assert ns.plan['overtaget'] is (kerne is not None) and any('er sat i selvforbrug' in b for b in beskeder(hass)), (kerne, beskeder(hass))
        kald.clear(); ns.plan = {**ns.plan, 'overtaget': True}; ns.vagt_udloest = False; NU[0] += 60; await ns.minut()
        assert 'switch.inv_netladning' not in [k[2] for k in kald], (kerne, 'nået frem: kun efter visningen', kald)
        for nulstil in (ns.runde, lambda: S.async_setup_entry(hass, None)):  # (en gennemført runde/kernen kører igen: næste stop begynder forfra)
            if kerne is None:
                break
            if (r := nulstil()) is not None:
                await r
            kald.clear(); NU[0] += 400; ns.vagt_udloest = False; await ns.minut()
            assert 'switch.inv_netladning' in [k[2] for k in kald], ('forfra', kald)
        await hass.async_stop(force=True)
    # 8b) fase 8: vagten med integrationens egne flag (switch.emhass_har_overtaget, switch.emhass_opstart_klar) og kernens kørsler (ingen
    #     script-entitet: start-kørslen melder selv, om den kører) – fyrer efter 3 min; ikke, mens start kører; ikke uden kørsler (kernen er ikke klar)
    import types
    NU[0] = 1000.0
    hass, ns, kald = await opsaet(PLAN, Kerne(), tilst=(('switch.emhass_har_overtaget', 'on'), ('switch.emhass_opstart_klar', 'on')))
    for e in (OV, 'input_boolean.emhass_opstart_klar', 'script.emhass_start'):
        hass.states.async_remove(e)
    start = types.SimpleNamespace(koerer=True)
    hass.data['wattlas_koersler'] = {'script.emhass_start': start}
    NU[0] += 200; await ns.minut(); assert kald == [], 'start kører: reguleringen kommer bagefter'
    start.koerer = False; await ns.minut()
    assert [k[2] for k in kald] == ['switch.inv_netladning', 'number.inv_p1_soc'], kald
    ns.runde(); NU[0] += 400; kald.clear(); hass.data.pop('wattlas_koersler'); await ns.minut()
    assert kald == [], 'uden kernens kørsler fyrer vagten ikke'
    hass.data['wattlas_koersler'] = {'script.emhass_start': start}; hass.states.async_set('switch.emhass_opstart_klar', 'off'); await ns.minut()
    assert kald == [], 'opstarten er ikke klar'
    # review: i vinduet før genstart 2 gælder den levende gamle hjælper – integrationens kan stå forældet på "on"
    hass.states.async_set('switch.emhass_opstart_klar', 'on'); hass.states.async_set(OV, 'off'); ns.runde(); NU[0] += 400; await ns.minut()
    assert kald == [], 'den gamle hjælper siger: ikke overtaget'
    await hass.async_stop(force=True)

    # 9) planens forbrugere og varmtvand (noedstop_plan): kun aktive forbrugere med en gyldig kontakt; varmtvand pr. styringsmåde
    hass = await ny_hass()
    for e, v in (('switch.wattlas_forbruger1_aktiv', 'on'), ('text.wattlas_forbruger1_entitet', 'switch.pumpe'), ('switch.wattlas_forbruger2_aktiv', 'off'),
                 ('text.wattlas_forbruger2_entitet', 'switch.toerrer'), ('switch.wattlas_forbruger3_aktiv', 'on'), ('text.wattlas_forbruger3_entitet', 'sensor.x')):
        hass.states.async_set(e, v)
    assert NP.forbrugere(hass) == [['homeassistant', 'turn_off', {'entity_id': 'switch.pumpe'}, "{{ is_state('switch.pumpe', 'on') }}"]]
    vv = {}
    # (varmtvandets hukommelse er integrationens egne entiteter: værdierne skrives ind i planen, da de er utilgængelige, når resten er død)
    hass.states.async_set('number.wattlas_varmtvand_brugerens', '52.0'); hass.states.async_set('text.wattlas_varmtvand_foer', '1.50')
    for ent in ('water_heater.vvb', 'number.vvb', 'switch.boost', 'select.vvb_boost', 'sensor.forkert', ''):
        hass.states.async_set('text.wattlas_varmtvand_entitet', ent); hass.states.async_set('text.wattlas_varmtvand_boost', 'One-time increase')
        vv[ent] = NP.varmtvand(hass)
    assert vv['water_heater.vvb'][0][:2] == ['water_heater', 'set_temperature'] and vv['water_heater.vvb'][0][2]['temperature'] == 52
    assert len(vv['number.vvb']) == 1 and vv['number.vvb'][0][:3] == ['number', 'set_value', {'entity_id': 'number.vvb', 'value': 52.0}], vv['number.vvb']
    assert vv['switch.boost'] == [['switch', 'turn_off', {'entity_id': 'switch.boost'}, "{{ states('switch.boost') not in ['unavailable', 'unknown'] }}"]]
    assert vv['select.vvb_boost'][0][:3] == ['select', 'select_option', {'entity_id': 'select.vvb_boost', 'option': '1.50'}]
    assert vv['sensor.forkert'] == [] and vv[''] == []
    # i vinduet før anden genstart styrer den gamle automation stadig: dens hjælper (levende, ikke gendannet) gælder
    hass.states.async_set('text.wattlas_varmtvand_entitet', 'number.vvb'); hass.states.async_set('input_number.wattlas_varmtvand_brugerens', '47.0')
    assert NP.varmtvand(hass)[0][2] == {'entity_id': 'number.vvb', 'value': 47.0}, 'den gamle hjælper i vinduet'
    hass.states.async_remove('input_number.wattlas_varmtvand_brugerens')
    hass.states.async_set('number.wattlas_varmtvand_brugerens', '0.0'); hass.states.async_set('text.wattlas_varmtvand_foer', '')
    for ent in ('number.vvb', 'switch.boost', 'select.vvb_boost'):
        hass.states.async_set('text.wattlas_varmtvand_entitet', ent)
        assert NP.varmtvand(hass) == [], ('intet hævet/ingen boost: intet i planen', ent)
    # og de virker, når de afspilles (hukommelsen utilgængelig): målet tilbage, kun når beholderen ikke allerede viser det; valglisten kun
    # tilbage, hvis den stadig står på Wattlas' valg
    for e in ('number.wattlas_varmtvand_brugerens', 'text.wattlas_varmtvand_foer'):
        hass.states.async_set(e, 'unavailable', {'restored': True})
    kald, fejl_vvb = [], []
    async def falsk(call):
        kald.append((call.domain, call.service, dict(call.data)))
        if call.service == 'set_value' and call.domain == 'number' and not fejl_vvb:
            hass.states.async_set(call.data['entity_id'], str(float(call.data['value'])))
    for d, t in (('number', 'set_value'), ('select', 'select_option')):
        hass.services.async_register(d, t, falsk)
    ns = S.Noedstop(hass, S.Store(hass, 1, 'x'), {})
    hass.states.async_set('number.vvb', '65')
    ns.plan = {'varmtvand': vv['number.vvb']}; await ns._afspil('varmtvand')
    assert kald == [('number', 'set_value', {'entity_id': 'number.vvb', 'value': 52.0})], kald
    kald.clear(); await ns._afspil('varmtvand')
    assert kald == [], 'allerede tilbage: intet nyt kald hvert minut'
    # beholderen tager ikke imod målet: der prøves igen næste minut
    kald.clear(); fejl_vvb.append(1); hass.states.async_set('number.vvb', '65')
    await ns._afspil('varmtvand'); await ns._afspil('varmtvand'); fejl_vvb.clear()
    assert [k[:2] for k in kald] == [('number', 'set_value')] * 2, kald
    kald.clear(); hass.states.async_set('select.vvb_boost', 'One-time increase', {'options': ['1.50', 'One-time increase']})
    ns.plan = {'varmtvand': vv['select.vvb_boost']}; await ns._afspil('varmtvand')
    assert kald == [('select', 'select_option', {'entity_id': 'select.vvb_boost', 'option': '1.50'})], kald  # (tekst, ikke 1.5)
    # 1.1.10: viser den valget fra før (måske ældre end boosten), sendes det én gang
    for n in (1, 0):
        if n:
            ns._naaet.clear()
        kald.clear(); hass.states.async_set('select.vvb_boost', '1.50', {'options': ['1.50', 'One-time increase']}); await ns._afspil('varmtvand')
        assert len(kald) == n, kald
    ns._naaet.clear()
    kald.clear(); hass.states.async_set('select.vvb_boost', '3 hr', {'options': ['1.50', 'One-time increase', '3 hr']}); await ns._afspil('varmtvand')
    assert kald == [], 'brugeren har selv skiftet: rør ikke valget'
    # planen regnes straks, når varmtvandet hæves (ikke først om et minut): ellers mangler tilbagestillingen, hvis HA genstartes lige efter
    gemte = []
    class FNS:
        doed, plan = False, {}
        async def gem(self, p):
            self.plan = p; gemte.append(p)
    hass.data[NP.NS] = FNS()
    # … men ikke under opstarten: der mangler entiteter endnu (fx stormen), så en halv plan ville erstatte den sidste hele
    from homeassistant.core import CoreState
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    hass.set_state(CoreState.starting)
    NP.opret(hass); hass.states.async_set('number.wattlas_varmtvand_brugerens', '47.0'); await hass.async_block_till_done()
    assert gemte == [], ('under opstarten: ingen plan gemt', gemte)
    hass.set_state(CoreState.running); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED); await hass.async_block_till_done()
    assert gemte, 'startet: planen gemmes'
    gemte.clear()
    hass.states.async_set('text.wattlas_varmtvand_entitet', 'number.vvb'); hass.states.async_set('number.wattlas_varmtvand_brugerens', '48.0')
    await hass.async_block_till_done()
    assert gemte and gemte[-1]['varmtvand'][0][2] == {'entity_id': 'number.vvb', 'value': 48.0}, gemte
    # Deye-familien: inverterens navne fra opsætningen (mellemled.py, fase 7) – ikke fra den installerede kanal-YAML (findes ikke her)
    import types
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data={'kanal': 'deye', 'prefix': 'min_x'})]
    gemte.clear(); hass.states.async_set('number.wattlas_varmtvand_brugerens', '49.0'); await hass.async_block_till_done()
    assert any(k[2].get('entity_id') == 'select.min_x_program_1_charging' for k in gemte[-1]['inverter']), gemte[-1]['inverter']
    # … under en fjernelse (opsætningen er slettet): kopien – ikke en plan uden kanal
    hass.config_entries.async_entries = lambda d=None: []
    hass.data[S.OPSAETNING] = {'kanal': 'deye', 'prefix': 'min_y'}
    gemte.clear(); hass.states.async_set('number.wattlas_varmtvand_brugerens', '50.0'); await hass.async_block_till_done()
    assert any(k[2].get('entity_id') == 'select.min_y_program_1_charging' for k in gemte[-1]['inverter']), gemte[-1]['inverter']
    await hass.async_stop(force=True)
    # 10) en halvt opsat kerne skriver ikke imod nødstoppet: reguleringen og forbrugerne holder sig væk, når det er aktivt
    from custom_components.wattlas import drift, forbrugere
    hass = await ny_hass()
    regul = []
    async def reguler_script(call):
        regul.append(1)
    hass.services.async_register('script', 'emhass_reguler', reguler_script)
    for e, v in (('input_boolean.emhass_opstart_klar', 'on'), ('switch.emhass_styring_aktiv', 'on'), ('script.emhass_start', 'off'), ('script.emhass_reguler', 'off'),  # (det gamle script findes: kontrol.kald bruger det)
                 ('switch.wattlas_forbruger1_aktiv', 'on'), ('text.wattlas_forbruger1_entitet', 'switch.pumpe'), ('switch.pumpe', 'off')):
        hass.states.async_set(e, v)
    hass.data[S.NS] = type('NS', (), {'doed': False, 'runde': lambda self: None})()
    await drift.reguler(hass); assert regul == [1], 'kernen kører: reguleringen kører'
    hass.data[S.NS].doed = True
    await drift.reguler(hass); assert regul == [1], 'nødstoppet aktivt: ingen regulering'
    tændt = []
    async def taend(call):
        tændt.append(call.data)
    hass.services.async_register('switch', 'turn_on', taend); hass.services.async_register('homeassistant', 'turn_on', taend)
    fb_kald = []
    async def fb(call):
        fb_kald.append((call.domain, call.service))
    for d, t in (('input_number', 'set_value'), ('number', 'set_value'), ('homeassistant', 'turn_off'), ('logbook', 'log')):  # (fase 8: forbrugerens tal er integrationens)
        hass.services.async_register(d, t, fb)
    hass.states.async_set('switch.pumpe', 'on')  # (kører: ellers tæller eller slukker forbrugeren altid)
    await forbrugere.trin(hass, 1); assert tændt == [] and fb_kald == [], ('nødstoppet aktivt: forbrugeren røres ikke', fb_kald)
    hass.data[S.NS].doed = False
    await forbrugere.trin(hass, 1); assert fb_kald, 'kernen kører: forbrugeren styres'
    hass.data[S.NS].doed = True; hass.states.async_set('switch.pumpe', 'off')
    # … heller ikke varmtvandet (her en boost-kontakt, der ellers startes)
    from custom_components.wattlas import varmtvand as VVP
    for e, v in (('switch.wattlas_varmtvand', 'on'), ('text.wattlas_varmtvand_entitet', 'switch.ep'), ('switch.ep', 'off'), ('sensor.wattlas_prisniveau', 'billig'),
                 ('binary_sensor.emhass_ui_datafejl', 'off'), ('input_boolean.emhass_har_overtaget', 'on')):
        hass.states.async_set(e, v)
    for d in ('datetime', 'text'):
        hass.services.async_register(d, 'set_value', lambda call: None)
    await VVP.trin(hass, 0.05); assert tændt == [], 'nødstoppet aktivt: varmtvandet røres ikke'
    # … men en igangværende boost stoppes stadig (nødstoppet afspiller kun, til inverteren er givet tilbage – svarede kontakten ikke i det
    # minut, er det her, den slukkes)
    slukket = []
    async def sluk_ep(call):
        slukket.append(call.data); hass.states.async_set('switch.ep', 'off')
    hass.services.async_register('switch', 'turn_off', sluk_ep)
    hass.states.async_set('text.wattlas_varmtvand_foer', 'off'); hass.states.async_set('switch.ep', 'on')
    await VVP.trin(hass, 0.05); assert slukket and tændt == [], ('nødstoppet aktivt: boosten stoppes', slukket, tændt)
    hass.states.async_set('text.wattlas_varmtvand_foer', ''); hass.states.async_set('switch.ep', 'off')
    hass.data[S.NS].doed = False

    async def taend_ep(call):  # (kontakten viser "on" med det samme: testens ur står stille, så en ventetid udløber aldrig)
        tændt.append(call.data); hass.states.async_set('switch.ep', 'on')
    hass.services.async_register('switch', 'turn_on', taend_ep)
    await VVP.trin(hass, 0.05); assert tændt and tændt[-1]['entity_id'] == 'switch.ep', ('kernen kører: boosten startes', tændt)
    hass.data[S.NS].doed = True; tændt.clear()
    # … heller ikke wattlas.reguler: start- og genoptagelses-scripterne ender her, før der skrives til inverteren
    from custom_components.wattlas import reguler as RG, tjenester as TJ
    koert, ur_k = [], RG.koer
    async def koer(h, *a):
        koert.append(1)
    RG.koer = koer
    try:
        TJ.opret(hass)
        await hass.services.async_call('wattlas', 'reguler', {}, blocking=True)
        assert koert == [], 'nødstoppet aktivt: wattlas.reguler regulerer ikke'
        hass.data[S.NS].doed = False
        await hass.services.async_call('wattlas', 'reguler', {}, blocking=True)
        assert koert == [1], 'kernen kører: wattlas.reguler regulerer'
        # et direkte kald af wattlas.reguler (fx fra Udviklerværktøjer) går ikke uden om "ét løb ad gangen" (før i test_reguleringsvagt)
        n, slip = [0], asyncio.Event()

        async def langsom(_h, *a):  # (venter på en Event, ikke et ur: testens ur står stille)
            n[0] += 1; await slip.wait()

        async def slip_senere():
            for _ in range(50):
                await asyncio.sleep(0)
            slip.set()
        RG.koer = langsom
        await asyncio.gather(slip_senere(), *(hass.services.async_call('wattlas', 'reguler', {}, blocking=True) for _ in range(3)))
        assert n[0] == 1, ('ét løb ad gangen', n)
    finally:
        RG.koer = ur_k
    await hass.async_stop(force=True)

    # 11) review-rettelser: planen for en ikke-Deye-kanal sender reserve og afladegrænse med; den sidste afladegrænse over 0 huskes
    hass = await ny_hass()
    hass.states.async_set('number.wattlas_reserve', '40'); hass.states.async_set('sensor.emhass_ui_afladegraense_w', '0')
    p = NP.lav(hass, 'deye_solarman', None, forrige_aflad=6000)  # (uden mellemled: selvforbrugs-scriptet med reserve og afladegrænse)
    assert p['inverter'] == [['wattlas', 'selvforbrug', {'reserve_gemt': 40.0, 'aflad_gemt': 6000}]] and p['aflad_w'] == 6000, p['inverter']
    assert p['tjek'] == NP.TJEK_MELLEMLED == S.TJEK_MELLEMLED and p['slip'] == []
    hass.states.async_set('sensor.emhass_ui_afladegraense_w', '4200')
    assert NP.lav(hass, 'deye_solarman', None, forrige_aflad=6000)['aflad_w'] == 4000  # (rundet som kaldene: aflad() – audit 3/12 A7)
    # audit 3/12 A7: afladegrænsen følger batterispændingen – en lille ændring giver samme plan (ingen skrivning til disken hvert minut)
    hass.states.async_set('sensor.emhass_ui_afladegraense_w', '4210'); a = NP.lav(hass, 'deye_solarman', None)
    hass.states.async_set('sensor.emhass_ui_afladegraense_w', '4290'); b = NP.lav(hass, 'deye_solarman', None)
    assert a == b and a['aflad_w'] == 4000 and a['inverter'][0][2]['aflad_gemt'] == 4000, (a, b)
    hass.states.async_set('sensor.emhass_ui_afladegraense_w', '4510')
    assert NP.lav(hass, 'deye_solarman', None)['aflad_w'] == 4500, 'en ændring, kaldene bruger, giver stadig en ny plan'
    # audit 3/12 A6: "har overtaget" skifter → planen gemmes straks (ikke først om et minut) – også under det gamle navn før genstarten
    ns_ = hass.data[NP.NS] = S.Noedstop(hass, S.Store(hass, 1, S.NS), {})
    hass.states.async_set('switch.emhass_har_overtaget', 'off')
    NP.opret(hass); await hass.async_block_till_done()
    assert ns_.plan.get('overtaget') is False, ns_.plan
    hass.states.async_set('switch.emhass_har_overtaget', 'on'); await hass.async_block_till_done()
    assert ns_.plan['overtaget'] is True, ('gemt ved skiftet', ns_.plan)
    hass.states.async_set(OV, 'off'); await hass.async_block_till_done()  # (den gamle hjælper lever: de gamle pakker kører før genstarten)
    assert ns_.plan['overtaget'] is False, ('også den gamle hjælper', ns_.plan)
    hass.states.async_remove(OV); del hass.data[NP.NS]
    # SunMates mellemled er integrationens (fase 7): er den død, når selvforbrugs-scriptet ikke inverteren – planen skal have de direkte kald
    from custom_components.wattlas import mellemled as ML
    p = NP.lav(hass, 'sunmate', ML.for_opsaetning({'kanal': 'sunmate', 'prefix': 'sm1'}))
    assert p['inverter'] and all(k[0] in ('switch', 'number') and str(k[2]['entity_id']).startswith(('switch.sm1_', 'number.sm1_')) for k in p['inverter']), p['inverter']
    # audit 3/12 A3: solsalget gives tilbage (tilgængeligt og slukket) – som selvforbruget kun, når styringen ikke er "til" (reguleringsvagten)
    from homeassistant.helpers.template import Template
    sol = next(k for k in p['inverter'] if k[1] == 'turn_on')
    assert sol[2]['entity_id'] == 'switch.sm1_solar_sell', sol
    for sty, ventet in (('unavailable', True), ('off', True), ('on', False)):
        hass.states.async_set('switch.emhass_styring_aktiv', sty); hass.states.async_set('switch.sm1_solar_sell', 'off')
        assert Template(sol[3], hass).async_render() is ventet, (sty, sol)
    hass.states.async_set('switch.sm1_solar_sell', 'on')
    assert Template(sol[3], hass).async_render() is False, 'står allerede til'
    hass.states.async_remove('switch.emhass_styring_aktiv')
    await hass.async_stop(force=True)
    # 12) ingen plan, men et program står stadig på netladning: ikke "givet tilbage" (selvforbruget stopper ved sin vent)
    hass, ns, kald = await opsaet(None, None, script=True)
    hass.states.async_set(OV, 'on'); hass.states.async_set('switch.emhass_netladning_p3', 'on'); kald.clear()
    await ns.minut()
    assert ('input_boolean', 'turn_off', OV, None) not in kald, 'et program på netladning: ikke givet tilbage'
    await hass.async_stop(force=True)
    # 14) fase 7: en kanal med styring i Python (Growatt). Er integrationen død, gør selvforbrugs-scriptet intet (dets "hvis": hukommelsen findes
    # ikke) – planens "slip" slipper Wattlas' egen VPP-styring og giver et stoppet solsalg tilbage. Først fra en gemt plan, så uden plan (den
    # gemte hukommelse fra sidste kørsel), og en VPP, du selv har slået til (Wattlas' flag er fra), røres ikke.
    import types
    GW = {'kanal': 'growatt', 'prefix': 'gw'}
    INV = (('select.gw_vpp_remote_control', 'Enabled'), ('number.gw_vpp_power', '40'), ('number.gw_grid_export_limit', '0'))
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=GW)]
    for e_, v in (('switch.wattlas_growatt_vpp_styret', 'on'), ('switch.wattlas_growatt_salg_stoppet', 'on'), ('number.wattlas_growatt_egen_eksportgraense', '60.0'),
                  ('switch.wattlas_growatt_netladning', 'off'), *INV):
        hass.states.async_set(e_, v)
    p = NP.lav(hass, 'growatt', None)
    assert p['inverter'][0][:2] == ['wattlas', 'selvforbrug'] and p['inverter'][0][3] == "{{ has_value('switch.wattlas_growatt_netladning') }}", p['inverter']
    assert [(k[1], k[2]['entity_id'], k[2].get('value', k[2].get('option'))) for k in p['slip']] == [
        ('set_value', 'number.gw_vpp_power', 0), ('select_option', 'select.gw_vpp_remote_control', 'Disabled'),
        ('set_value', 'number.gw_grid_export_limit', 60.0)], p['slip']
    await hass.async_stop(force=True)
    for plan, husk, hvad in ((p, (), 'gemt plan'), (None, (('switch.wattlas_growatt_vpp_styret', 'on'), ('switch.wattlas_growatt_salg_stoppet', 'on'),
                                                          ('number.wattlas_growatt_egen_eksportgraense', '60.0')), 'uden plan')):
        hass, ns, kald = await opsaet(plan, None, data=GW, tilst=INV, husk=husk)
        assert ns.doed and ('select', 'select_option', 'select.gw_vpp_remote_control', None) in kald, (hvad, kald)
        assert hass.states.get('select.gw_vpp_remote_control').state == 'Disabled' and hass.states.get('number.gw_vpp_power').state == '0.0', hvad
        assert hass.states.get('number.gw_grid_export_limit').state == '60.0', hvad
        assert ('input_boolean', 'turn_off', OV, None) in kald and ('script', 'emhass_selvforbrug', '', None) not in kald, (hvad, kald)
        kald.clear(); await ns.minut()
        assert kald == [], ('givet tilbage: intet mere', hvad, kald)
        await hass.async_stop(force=True)
    # ... Sofar (audit 3/12 A1): stubbens tjek forbliver strengt – Passive Mode = ikke givet tilbage (kun fjernelsen nøjes med flagene, Sofars
    # timeout går selv tilbage); også med de frie tal sendt
    from homeassistant.helpers.template import Template
    SF = {'kanal': 'sofar', 'prefix': 'min_sofar'}
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=SF)]
    for e_, v in (('switch.wattlas_sofar_fjern_styret', 'on'), ('switch.wattlas_sofar_salg_stoppet', 'off'), ('select.min_sofar_energy_storage_mode', 'Passive Mode'),
                  ('number.min_sofar_passive_minimum_battery_power', '-20000.0'), ('number.min_sofar_passive_maximum_battery_power', '20000.0'),
                  ('number.min_sofar_passive_desired_grid_power', '0.0')):
        hass.states.async_set(e_, v)
    ps = NP.lav(hass, 'sofar', None)
    assert ps['slip'] and Template(ps['tjek'], hass).async_render() is False and Template(ps['tjek_mild'], hass).async_render() is False, ps
    hass.states.async_set('select.min_sofar_energy_storage_mode', 'Self Use')
    assert Template(ps['tjek'], hass).async_render() is True, 'timeouten er gået: givet tilbage'
    await hass.async_stop(force=True)
    # ... og "har overtaget" allerede slukket (fx slået fra lige før, eller netladning med kun hovedafbryderen): "slip" afspilles alligevel –
    # det er vogtet af sine "hvis" – men selvforbruget, forbrugerne og varmtvandet røres ikke
    sl = {**p, 'overtaget': False}
    hass, ns, kald = await opsaet(sl, None, data=GW, tilst=INV, overtaget='off')
    assert ('select', 'select_option', 'select.gw_vpp_remote_control', None) in kald and ('homeassistant', 'turn_off', 'switch.forbruger', None) not in kald, kald
    kald.clear(); await ns.minut()
    assert kald == [], ('givet tilbage: intet mere', kald)
    await hass.async_stop(force=True)
    # ... den gemte hukommelse: den nyeste af integrationens og den gamle hjælpers (et nyere "fra" i den gamle vinder over et ældre "til")
    from homeassistant.core import State
    from homeassistant.helpers import restore_state
    from homeassistant.util import dt as dt_util
    from custom_components.wattlas import kanalstyring as KSM, indstilling as IND
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=GW)]
    rs, nu_ = restore_state.async_get(hass), dt_util.utcnow()
    rs.last_states_by_entity_id['switch.wattlas_growatt_vpp_styret'] = restore_state.StoredState(State('switch.wattlas_growatt_vpp_styret', 'on', last_changed=nu_ - timedelta(hours=1)), None, nu_)
    rs.last_states_by_entity_id['input_boolean.wattlas_growatt_vpp_styret'] = restore_state.StoredState(State('input_boolean.wattlas_growatt_vpp_styret', 'off', last_changed=nu_), None, nu_)
    assert KSM.Growatt(hass).husket('vpp_styret') == 'off'
    # ... og mens den gamle kanal-YAML endnu er installeret (første opstart efter opdateringen), opretter Python intet for kanalen
    from custom_components.wattlas.kanal_sensorer import INSTALLERET
    assert KSM.kanal(hass) is not None and any(h.noegle.startswith('wattlas_growatt_') for h in IND.alle(hass))
    hass.data[INSTALLERET] = 'input_boolean:\n  wattlas_growatt_netladning:\n    name: x\n'
    assert KSM.kanal(hass) is None and not any(h.noegle.startswith('wattlas_growatt_') for h in IND.alle(hass)), 'gammel kanal-YAML: Python venter'
    await hass.async_stop(force=True)
    # ... den gemte plans selvforbrug kan ikke bruges (scriptet findes ikke), og ingen egen plan (opsætningen kan ikke læses): planens "slip"
    # afspilles alligevel – kanalens egen tilbagelevering må ikke vente på et selvforbrug, der ikke findes
    hass, ns, kald = await opsaet({**p, 'inverter': [['script', 'emhass_selvforbrug', {}]]}, None, tilst=INV)
    assert ns.doed and hass.states.get('select.gw_vpp_remote_control').state == 'Disabled', ('gemt slip uden brugbar inverterplan', kald)
    await hass.async_stop(force=True)
    # ... din egen VPP (Wattlas' flag fra): røres ikke
    hass, ns, kald = await opsaet(None, None, data=GW, tilst=INV, husk=(('switch.wattlas_growatt_vpp_styret', 'off'),))
    assert hass.states.get('select.gw_vpp_remote_control').state == 'Enabled' and not any(k[2] == 'select.gw_vpp_remote_control' for k in kald), kald
    await hass.async_stop(force=True)
    print('Kanal med styring i Python (Growatt): planens slip giver inverteren tilbage – med og uden gemt plan: OK')
    # ... og Sonnen (ingen nedtælling): setpointene ryddes og din driftstilstand (10) kommer tilbage direkte gennem batteriets API (stubbens
    # sonnen_kald) – uden gemt plan, fra den gemte hukommelse. Fund 3/5: statussensoren er Wattlas' egen og findes ikke, når resten er død –
    # så sendes der i blinde (højst BLIND_N gange), og nødstoppet melder aldrig "givet tilbage", men beder dig kontrollere batteriet
    http, ur_kald, svarer, fejl = [], S.sonnen_kald, [False], [0]

    async def sonnen_kald(h, metode, sti, data=None):
        if fejl[0]:
            fejl[0] -= 1
            raise HomeAssistantError('Sonnen svarer ikke')
        http.append((metode, sti, data))
        if data and svarer[0]:  # (batteriet melder den nye tilstand – kun hvis statussensoren findes)
            h.states.async_set('sensor.min_sonnen_status', '500', {'OperatingMode': int(data.split('=')[1])})
    S.sonnen_kald = sonnen_kald
    SN = {'kanal': 'sonnen', 'prefix': 'min_sonnen'}
    HUSK = (('switch.wattlas_sonnen_fjern_styret', 'on'), ('number.wattlas_sonnen_egen_driftstilstand', '10.0'))
    RUNDE = [('POST', '/api/v2/setpoint/charge/0', None), ('POST', '/api/v2/setpoint/discharge/0', None), ('PUT', '/api/v2/configurations', 'EM_OperatingMode=10')]
    try:
        for doed_sensor in ((), (('sensor.min_sonnen_status', 'unavailable'),)):  # (findes ikke / registrets "unavailable")
            NU[0] = 1000.0
            http.clear()
            hass, ns, kald = await opsaet(None, None, data=SN, husk=HUSK, tilst=doed_sensor)
            assert http == RUNDE, ('død kerne: slip sendes i blinde', doed_sensor, http)
            for _ in range(5):
                NU[0] += 300; await ns.minut()
            assert http == RUNDE * S.BLIND_N, ('højst BLIND_N gange', len(http))
            assert ('input_boolean', 'turn_off', OV, None) not in kald and ns.plan.get('overtaget') is not False, ('intet læst: ikke givet tilbage', kald)
            assert (await ns.lager.async_load())['blind_n'] == S.BLIND_N, 'husket i planen (en genstart giver ikke flere)'
            b = beskeder(hass)
            assert any('Kontrollér batteriet/inverteren' in x for x in b) and not any('givet tilbage' in x for x in b), b
            await hass.async_stop(force=True)
        # batteriet svarer ikke (kaldet fejler): tæller ikke – der prøves igen hvert minut
        http.clear(); fejl[0] = 9
        hass, ns, kald = await opsaet(None, None, data=SN, husk=HUSK)
        for _ in range(2):
            await ns.minut()
        assert fejl[0] == 0 and ns.plan.get('blind_n', 0) == 0 and http == [], (fejl, ns.plan.get('blind_n'))
        await ns.minut()
        assert http == RUNDE and ns.plan['blind_n'] == 1, http
        await hass.async_stop(force=True)
        # ... svarer det aldrig: efter 10 min beder beskeden dig kontrollere batteriet (men der prøves stadig, til loftet)
        http.clear(); fejl[0] = 10 ** 6; NU[0] = 1000.0
        hass, ns, kald = await opsaet(None, None, data=SN, husk=HUSK)
        assert not any('Kontrollér' in x for x in beskeder(hass))
        NU[0] += 700; f0 = fejl[0]; await ns.minut()
        b = beskeder(hass)
        assert any('Kontrollér batteriet/inverteren' in x for x in b) and not any('givet tilbage' in x for x in b), b
        await ns.minut()
        assert fejl[0] < f0 - 3 and ('input_boolean', 'turn_off', OV, None) not in kald, (f0, fejl[0], kald)
        fejl[0] = 0
        await hass.async_stop(force=True)
        # kan statussensoren læses (fx fejlede kun opsætningen, ikke kernen), bekræfter batteriet: givet tilbage, derefter intet mere
        http.clear(); svarer[0] = True
        hass, ns, kald = await opsaet(None, None, data=SN, husk=HUSK)
        assert http == RUNDE and ('input_boolean', 'turn_off', OV, None) in kald, (http, kald)
        assert any('givet tilbage' in x for x in beskeder(hass)), beskeder(hass)
        http.clear(); await ns.minut()
        assert http == [], http
        await hass.async_stop(force=True)
        # "har overtaget" allerede fra, men batteriet stadig Wattlas' (flaget til): "slip" afspilles hvert minut – i blinde også her højst BLIND_N gange
        http.clear(); svarer[0] = False
        hass = await ny_hass()
        hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=SN)]
        from homeassistant.core import State
        from homeassistant.helpers import restore_state
        from homeassistant.util import dt as dt_util
        for e, v in HUSK:
            restore_state.async_get(hass).last_states_by_entity_id[e] = restore_state.StoredState(State(e, v), None, dt_util.utcnow())
        plan_sn = NP.lav(hass, 'sonnen', None)
        await hass.async_stop(force=True)
        hass, ns, kald = await opsaet(plan_sn | {'overtaget': False}, None, data=SN, husk=HUSK, overtaget='off')
        for _ in range(4):
            await ns.minut()
        assert http == RUNDE * S.BLIND_N, ('uden overtaget: højst BLIND_N gange', len(http))
        await hass.async_stop(force=True)
        # Wattlas havde ikke overtaget batteriet (flaget fra): din egen driftstilstand røres ikke
        hass, ns, kald = await opsaet(None, None, data=SN, tilst=(('sensor.min_sonnen_status', '500'),),
                                      husk=(('switch.wattlas_sonnen_fjern_styret', 'off'), ('number.wattlas_sonnen_egen_driftstilstand', '10.0')))
        hass.states.async_set('sensor.min_sonnen_status', '500', {'OperatingMode': 6}); http.clear()
        await ns.minut()
        assert http == [], ('ikke overtaget: intet til batteriet', http)
        await hass.async_stop(force=True)
    finally:
        S.sonnen_kald = ur_kald
    # ... og SPF (ingen nedtælling): dine egne tre værdier sendes direkte med mqtt.publish – målingerne er Wattlas' egne (SpfMaaling) og findes
    # ikke, når resten er død: i blinde, højst BLIND_N gange, med og uden gemt plan; ingen "givet tilbage"
    SP = {'kanal': 'spf', 'prefix': 'min_spf'}
    SPH = (('switch.wattlas_spf_styret', 'on'), ('text.wattlas_spf_egen_lader', 'Solar first'), ('text.wattlas_spf_egen_output', 'Solar/Battery/Utility'),
           ('number.wattlas_spf_egen_stroem', '30.0'))
    SPR = [('mqtt', 'publish', f'solar_assistant/inverter_1/{e}/set', v) for e, v in
           (('charger_source_priority', 'Solar first'), ('output_source_priority', 'Solar/Battery/Utility'), ('max_grid_charge_current', '30'))]
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=SP)]
    from homeassistant.core import State
    from homeassistant.helpers import restore_state
    from homeassistant.util import dt as dt_util
    rs = restore_state.async_get(hass)
    for e, v in SPH:
        rs.last_states_by_entity_id[e] = restore_state.StoredState(State(e, v), None, dt_util.utcnow())
    plan_spf = NP.lav(hass, 'growatt_spf', None)  # (planen, som den levende kode gemmer den)
    assert plan_spf['slip'] and plan_spf['blind'], plan_spf
    await hass.async_stop(force=True)
    for plan, hvad in ((plan_spf | {'overtaget': True, 'forbrugere': PLAN['forbrugere']}, 'gemt plan'), (None, 'uden plan')):
        hass, ns, kald = await opsaet(plan, None, data=SP, husk=SPH)
        mq = lambda: [k for k in kald if k[0] == 'mqtt']  # noqa: E731
        assert mq() == SPR, (hvad, 'død kerne: dine egne værdier i blinde', kald)
        # audit 3/12 A2: Solar Assistant skriver én ad gangen – SEND_PAUSE_S mellem ordrerne (som kanalen), ingen efter den sidste
        P = ('pause', S.SEND_PAUSE_S, '', None)
        assert S.SEND_PAUSE_S == 5 and [k for k in kald if k[0] in ('mqtt', 'pause')] == [SPR[0], P, SPR[1], P, SPR[2]], (hvad, kald)
        for _ in range(4):
            NU[0] += 700; await ns.minut()  # (efter 10 min, før loftet: det milde tjek kvitterer heller ikke)
        assert mq() == SPR * S.BLIND_N, (hvad, 'højst BLIND_N gange', len(kald))
        b = beskeder(hass)
        assert any('Kontrollér batteriet/inverteren' in x for x in b) and not any('givet tilbage' in x for x in b), (hvad, b)
        # opgivet: forbrugerne (og varmtvandet) slukkes/sættes ikke tilbage hvert minut for evigt
        hass.states.async_set('switch.forbruger', 'on'); kald.clear(); await ns.minut()
        assert kald == [], (hvad, 'opgivet: intet mere', kald)
        await hass.async_stop(force=True)
    print('SPF: den døde stub giver dine egne værdier tilbage i blinde (højst 3 gange) og beder dig kontrollere inverteren: OK')
    print('Sonnen: den døde stub giver batteriet tilbage gennem dets API: OK')
    # 17) fund 15: en forbruger, der ikke svarer, da inverteren gives tilbage (stikket er endnu utilgængeligt efter genstarten), slukkes, så
    #     snart den svarer – og beskeden siger først "slukket", når det er sket. Derefter røres den ikke mere (tænder du den selv: din)
    hass, ns, kald = await opsaet(PLAN, None, tilst=(('switch.forbruger', 'unavailable'),))
    assert ns.plan['overtaget'] is False and ns.plan['venter'] == ['switch.forbruger'], ns.plan
    assert ('homeassistant', 'turn_off', 'switch.forbruger', None) not in kald and not any('er slukket' in b for b in beskeder(hass)), beskeder(hass)
    assert any('svarer ikke endnu' in b and 'switch.forbruger' in b for b in beskeder(hass)), beskeder(hass)
    kald.clear(); await ns.minut()
    assert kald == [], ('svarer stadig ikke: intet', kald)
    hass.states.async_set('switch.forbruger', 'on'); await ns.minut()
    assert kald == [('homeassistant', 'turn_off', 'switch.forbruger', None)], ('svarer nu: slukkes (kun den)', kald)
    assert ns.plan['venter'] == [] and (await ns.lager.async_load())['venter'] == [] and any('er slukket' in b for b in beskeder(hass)), beskeder(hass)
    hass.states.async_set('switch.forbruger', 'on'); kald.clear(); await ns.minut()
    assert kald == [], ('har svaret én gang: røres ikke mere', kald)
    await hass.async_stop(force=True)
    # ... også et stik, der kommer op, mens inverteren skrives (det blev sprunget over i samme minut)
    hass, ns, kald = await opsaet(PLAN, None, tilst=(('switch.forbruger', 'unavailable'),), imens={'switch.inv_netladning': ('switch.forbruger', 'on')})
    assert ns.plan['overtaget'] is False and ns.plan['venter'] == ['switch.forbruger'], ns.plan
    kald.clear(); await ns.minut()
    assert kald == [('homeassistant', 'turn_off', 'switch.forbruger', None)], kald
    await hass.async_stop(force=True)
    # ... også når stubben opgiver (blindt, SPF): en forbruger, der ikke svarede i de blinde forsøg, slukkes, når den svarer
    hass, ns, kald = await opsaet(plan_spf | {'overtaget': True, 'forbrugere': PLAN['forbrugere']}, None, data=SP, husk=SPH,
                                  tilst=(('switch.forbruger', 'unavailable'),))
    for _ in range(3):
        await ns.minut()
    assert ns._opgivet and ns.plan['venter'] == ['switch.forbruger'] and ('homeassistant', 'turn_off', 'switch.forbruger', None) not in kald, (ns.plan, kald)
    hass.states.async_set('switch.forbruger', 'on'); kald.clear(); await ns.minut()
    assert ('homeassistant', 'turn_off', 'switch.forbruger', None) in kald and ns.plan['venter'] == [], ('opgivet: slukkes, når den svarer', kald)
    hass.states.async_set('switch.forbruger', 'on'); kald.clear(); await ns.minut()
    assert kald == [], kald
    assert not any('givet tilbage' in b for b in beskeder(hass)), ('opgivet: aldrig "givet tilbage"', beskeder(hass))
    await hass.async_stop(force=True)
    print('Fund 15: forbrugere/varmtvand, der ikke svarer ved tilbageleveringen, slukkes/sættes tilbage, når de svarer: OK')
    # 18) fund 16/17/19: Huawei. Salgsloftet kan ikke læses tilbage (intet "hvis"): stubben sender det, til det er gået igennem én gang – ikke
    #     hvert minut uden ende, heller ikke efter en genstart (mærket huskes i planen); et fejlet kald prøves igen. Charge from grid, som Wattlas
    #     ikke har tændt (fx i skygge – din egen natladning), røres ikke
    HW = {'kanal': 'huawei'}
    NET, LOFT = 'switch.min_luna_charge_from_grid', ('huawei_solar', 'set_maximum_feed_grid_power', '', None)
    hass = await ny_hass()
    hass.config_entries.async_entries = lambda d=None: [types.SimpleNamespace(data=HW)]
    for e_, v in (('switch.wattlas_huawei_salg_stoppet', 'on'), ('switch.wattlas_huawei_tvangsladning', 'off'), ('switch.wattlas_huawei_afladegraense_sat', 'off'),
                  ('number.wattlas_maks_eksport_w', '5000'), ('switch.wattlas_huawei_netladning', 'off'), (NET, 'on')):
        hass.states.async_set(e_, v)
    plan_hw = NP.lav(hass, 'huawei', None)
    assert [k[:2] for k in plan_hw['slip']] == [['huawei_solar', 'set_maximum_feed_grid_power']], ('dit Charge from grid: ikke i slip', plan_hw['slip'])
    hass.states.async_set('switch.wattlas_huawei_tvangsladning', 'on')
    plan_hw_lad = NP.lav(hass, 'huawei', None)
    assert ['switch', 'turn_off', {'entity_id': NET}, f"{{{{ is_state('{NET}', 'on') }}}}"] in plan_hw_lad['slip'] and NET in plan_hw_lad['tjek'], plan_hw_lad
    await hass.async_stop(force=True)
    for ov in ('on', 'off'):  # (med og uden overtaget)
        hass, ns, kald = await opsaet(plan_hw | {'overtaget': ov == 'on'}, None, data=HW, overtaget=ov, tilst=((NET, 'on'),))
        assert kald.count(LOFT) == 1, (ov, kald)
        assert ov == 'off' or ('input_boolean', 'turn_off', OV, None) in kald, ('dit Charge from grid står "on": givet tilbage alligevel', kald)
        for _ in range(3):
            await ns.minut()
        assert kald.count(LOFT) == 1 and not any(k[2] == NET for k in kald), ('én gang; dit Charge from grid røres ikke', ov, kald)
        gemt = await ns.lager.async_load()
        await hass.async_stop(force=True)
        hass, ns, kald = await opsaet(gemt, None, data=HW, overtaget=ov, tilst=((NET, 'on'),))
        await ns.minut()
        assert LOFT not in kald, ('mærket huskes: en genstart sender det ikke igen', ov, kald)
        await hass.async_stop(force=True)
    fejler = ['']  # (Huawei Solar svarer ikke: kaldet fejler)
    hass, ns, kald = await opsaet(plan_hw | {'overtaget': False}, None, data=HW, overtaget='off', fejler=fejler)
    await ns.minut()
    assert kald.count(LOFT) == 2 and not ns.plan.get('sendt'), ('fejlet: prøves igen', kald)
    fejler.clear(); await ns.minut(); await ns.minut()
    assert kald.count(LOFT) == 3 and ns.plan['sendt'], ('gået igennem: ikke mere', kald)
    await hass.async_stop(force=True)
    # ... Wattlas' egen ladning (flaget til): Charge from grid slås fra – kun den, der står "on"
    hass, ns, kald = await opsaet(plan_hw_lad | {'overtaget': True}, None, data=HW, tilst=((NET, 'on'),))
    assert ('switch', 'turn_off', NET, None) in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    await hass.async_stop(force=True)
    print('Fund 16/17/19: Huaweis salgsloft sendes én gang (også efter genstart, fejl prøves igen), dit Charge from grid røres ikke: OK')
    # 13) en genindlæsning, der lykkes efter en fejl, nulstiller nødstoppet
    hass, ns, kald = await opsaet(PLAN, Kerne('entry'))
    assert ns.doed
    hass.data[S._KERNE] = Kerne(); ns._opgivet = ns._meldt = True
    assert await S.async_setup_entry(hass, None) and not ns.doed and not NP.noedstop_aktiv(hass) and not ns._opgivet
    assert not ns._meldt, 'D4 5/12: "kører ikke" siges igen, hvis kernen dør igen'
    await hass.async_stop(force=True)
    # 14) vagten tier, mens den gamle YAML-regulering kører (første opstart efter opdatering fra 0.8.0 – den melder ingen runder)
    NU[0] = 1000.0
    hass, ns, kald = await opsaet(PLAN, Kerne())
    from homeassistant.helpers import entity_registry as er
    eid = er.async_get(hass).async_get_or_create('automation', 'automation', 'emhass_reguler_periodisk').entity_id
    hass.states.async_set(eid, 'on')
    NU[0] += 400; await ns.minut(); assert kald == [], 'gammel regulering: ingen vagt'
    hass.states.async_set(eid, 'unavailable', {'restored': True})
    await ns.minut(); assert len(kald) == 2, ('den gamle er væk: vagten igen', kald)
    await hass.async_stop(force=True)
    # 14b) 1.1.9: med dine huskede værdier i planen giver vagten selvforbrug som før ("inverter_vagt") – ikke dine værdier (Wattlas styrer stadig)
    NU[0] = 1000.0
    hass, ns, kald = await opsaet(PLAN | {'inverter_vagt': [['switch', 'turn_off', {'entity_id': 'switch.inv_vagt'}]]}, Kerne())
    NU[0] += 400; await ns.minut()
    assert kald == [('switch', 'turn_off', 'switch.inv_vagt', None)], ('vagten: selvforbrug, ikke dine værdier', kald)
    await hass.async_stop(force=True)
    # 15) en afspilning, der stadig kører, får ikke en ny oven i
    hass, ns, kald = await opsaet(PLAN, Kerne())
    ns._koerer = True; NU[0] += 400; await ns.minut(); assert kald == []
    await hass.async_stop(force=True)
    # 16) Wattlas deaktiveres: kernen giver tilbage, før den lukkes (efter en genstart sættes Wattlas – og stubben – ikke op)
    from custom_components.wattlas import kerne as K
    hass = await ny_hass()
    gav, ur_g = [], K._giv_tilbage
    async def giv(h):
        gav.append(1); return True
    K._giv_tilbage = giv
    try:
        for deaktiveret, ventet in ((None, []), ('user', [1])):
            gav.clear()
            await K.async_unload_entry(hass, type('E', (), {'disabled_by': deaktiveret, 'data': {}})())
            assert gav == ventet, deaktiveret
    finally:
        K._giv_tilbage = ur_g
    await hass.async_stop(force=True)
    print('Stubbens nødstop (død/halv kerne, svarer ikke, strengt → mildt tjek, fejlende kald, ingen plan, vagt, halv kerne skriver ikke) og planens forbrugere/varmtvand: OK')


asyncio.run(main())
