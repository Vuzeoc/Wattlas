# Fase 8: stubbens nødstop og reguleringsvagt (__init__.py) og planens forbrugere/varmtvand (noedstop_plan.py) – erstatter YAML-nødstoppet
# (wattlas_noedstop.yaml: test_noedstop_uden + test_reguleringsvagt). Inverterens kald og tjek: test_noedstop_plan (tvilling mod selvforbruget).
import asyncio, pathlib, sys
REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
import custom_components.wattlas as S  # noqa: E402
from custom_components.wattlas import noedstop_plan as NP  # noqa: E402

NU = [1000.0]
S.tid.monotonic = lambda: NU[0]  # (stubbens eget ur: testen flytter tiden)
OV = 'input_boolean.emhass_har_overtaget'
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


async def opsaet(plan, kerne, haenger=False, fejler=(), soc_vaek=False, overtaget='on', script=False):
    hass = await ny_hass()
    kald = []

    async def falsk(call):
        e = call.data.get('entity_id', '')
        kald.append((call.domain, call.service, e, call.data.get('value')))
        if e in fejler: raise HomeAssistantError('svarer ikke')
        if call.service == 'turn_off' and not haenger: hass.states.async_set(e, 'off')
        if call.service == 'set_value' and not (soc_vaek and e == 'number.inv_p1_soc'): hass.states.async_set(e, str(float(call.data['value'])))
    for d, t in (('switch', 'turn_off'), ('number', 'set_value'), ('homeassistant', 'turn_off'), ('input_boolean', 'turn_off')):
        hass.services.async_register(d, t, falsk)
    if script:
        async def selvforbrug(call):
            kald.append(('script', 'emhass_selvforbrug', '', None)); hass.states.async_set('switch.wattlas_netladning', 'off')
        hass.services.async_register('script', 'emhass_selvforbrug', selvforbrug)
        hass.states.async_set('switch.wattlas_netladning', 'on')
    for e, v in (('switch.forbruger', 'on'), ('switch.inv_netladning', 'on'), ('number.inv_p1_soc', '40'), ('number.vvb', '60'),
                 ('input_number.vvb_bruger', '50'), (OV, overtaget), ('input_boolean.emhass_opstart_klar', 'on'), ('script.emhass_start', 'off')):
        hass.states.async_set(e, v)
    if soc_vaek:
        hass.states.async_set('number.inv_p1_soc', 'unavailable')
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
        assert kald == [('homeassistant', 'turn_off', 'switch.forbruger', None), ('number', 'set_value', 'number.vvb', 50.0),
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
    assert len(kald) > n and ns.plan['overtaget'] is True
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
    await hass.async_stop(force=True)
    # 6) Wattlas havde ikke overtaget: intet
    hass, ns, kald = await opsaet(PLAN | {'overtaget': False}, None, overtaget='off')
    assert kald == [] and not beskeder(hass)
    await hass.async_stop(force=True)
    # 7) ingen plan (resten fejlede allerede ved første opstart efter opdateringen): selvforbrugs-scriptet, hvis det findes; ellers besked
    hass, ns, kald = await opsaet(None, None, script=True)
    assert ('script', 'emhass_selvforbrug', '', None) in kald and ('input_boolean', 'turn_off', OV, None) in kald, kald
    await hass.async_stop(force=True)
    hass, ns, kald = await opsaet(None, None)
    assert kald == [] and any('egen app' in b for b in beskeder(hass)), beskeder(hass)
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

    # 9) planens forbrugere og varmtvand (noedstop_plan): kun aktive forbrugere med en gyldig kontakt; varmtvand pr. styringsmåde
    hass = await ny_hass()
    for e, v in (('switch.wattlas_forbruger1_aktiv', 'on'), ('text.wattlas_forbruger1_entitet', 'switch.pumpe'), ('switch.wattlas_forbruger2_aktiv', 'off'),
                 ('text.wattlas_forbruger2_entitet', 'switch.tørrer'), ('switch.wattlas_forbruger3_aktiv', 'on'), ('text.wattlas_forbruger3_entitet', 'sensor.x')):
        hass.states.async_set(e, v)
    assert NP.forbrugere(hass) == [['homeassistant', 'turn_off', {'entity_id': 'switch.pumpe'}, "{{ is_state('switch.pumpe', 'on') }}"]]
    vv = {}
    for ent in ('water_heater.vvb', 'number.vvb', 'switch.boost', 'select.vvb_boost', 'sensor.forkert', ''):
        hass.states.async_set('text.wattlas_varmtvand_entitet', ent); hass.states.async_set('text.wattlas_varmtvand_boost', 'One-time increase')
        vv[ent] = NP.varmtvand(hass)
    assert vv['water_heater.vvb'][0][:2] == ['water_heater', 'set_temperature'] and 'temperature' in vv['water_heater.vvb'][0][2]
    assert vv['number.vvb'][0][:2] == ['number', 'set_value'] and vv['number.vvb'][1][:2] == ['input_number', 'set_value']
    assert vv['switch.boost'][0][:2] == ['switch', 'turn_off'] and vv['select.vvb_boost'][0][:2] == ['select', 'select_option']
    assert vv['sensor.forkert'] == [] and vv[''] == []
    # og de virker, når de afspilles: målet tilbage, kun når det er hævet; valglisten kun tilbage, hvis den stadig står på Wattlas' valg
    kald = []
    async def falsk(call):
        kald.append((call.domain, call.service, dict(call.data)))
    for d, t in (('number', 'set_value'), ('input_number', 'set_value'), ('select', 'select_option'), ('input_text', 'set_value')):
        hass.services.async_register(d, t, falsk)
    ns = S.Noedstop(hass, S.Store(hass, 1, 'x'), {})
    hass.states.async_set('number.vvb', '65'); hass.states.async_set('input_number.wattlas_varmtvand_brugerens', '52')
    ns.plan = {'varmtvand': vv['number.vvb']}; await ns._afspil('varmtvand')
    assert kald == [('number', 'set_value', {'entity_id': 'number.vvb', 'value': 52.0}),
                    ('input_number', 'set_value', {'entity_id': 'input_number.wattlas_varmtvand_brugerens', 'value': 0})], kald
    kald.clear(); hass.states.async_set('input_number.wattlas_varmtvand_brugerens', '0'); await ns._afspil('varmtvand')
    assert kald == [], 'intet hævet: intet'
    hass.states.async_set('select.vvb_boost', 'One-time increase', {'options': ['Off', 'One-time increase']})
    hass.states.async_set('input_text.wattlas_varmtvand_foer', 'Off')
    ns.plan = {'varmtvand': vv['select.vvb_boost']}; await ns._afspil('varmtvand')
    assert kald[0] == ('select', 'select_option', {'entity_id': 'select.vvb_boost', 'option': 'Off'}), kald
    kald.clear(); hass.states.async_set('select.vvb_boost', 'Off', {'options': ['Off', 'One-time increase']}); await ns._afspil('varmtvand')
    assert ('select', 'select_option') not in [k[:2] for k in kald], 'brugeren har selv skiftet: rør ikke valget'
    await hass.async_stop(force=True)
    print('Stubbens nødstop (død/halv kerne, svarer ikke, strengt → mildt tjek, fejlende kald, ingen plan, vagt) og planens forbrugere/varmtvand: OK')


asyncio.run(main())
