# Omskrivningen fase 5: driftsbeskederne i Python (statusbeskeder.py) = automationerne emhass_ui_problem_beskeder og
# emhass_ui_soc_afvigelse_besked fra før flytningen (tests/tvilling/emhass_overblik.yaml, med indstillingernes nye navne). To HA'er får samme
# opstart og samme tilfældige forløb af problem-sensorer, SOC-afvigelse, "besked når fejl er væk" og målinger; hvert kald (beskedscriptet med
# titel/tekst/tag, notifikation oprettet/fjernet) skal være ens og komme i samme rækkefølge. Kør: python tests/test_statusbeskeder.py
import asyncio, random
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import statusbeskeder as SB


async def _send(hass, titel, besked, tag):  # (send_besked selv = scriptet emhass_ui_send_besked: tests/test_tjenester.py)
    await hass.services.async_call('script', 'emhass_ui_send_besked', {'titel': titel, 'besked': besked, 'tag': tag}, blocking=True)
SB.send_besked = _send
from custom_components.wattlas.hjaelpere import HJAELPERE
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_START, EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.setup import async_setup_component


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
tekst = (REPO / 'tests/tvilling/emhass_overblik.yaml').read_text(encoding='utf-8')
for h in HJAELPERE:
    tekst = tekst.replace(h.gammel, h.entity_id)
AUT = yaml.load(tekst, L_)['automation']
PROBLEMER = tuple(next(a for a in AUT if a['id'] == 'emhass_ui_problem_beskeder')['triggers'][0]['entity_id'])  # (fra automationen, ikke fra koden)
MAAL = ('sensor.emhass_m_battery_soc', 'sensor.emhass_m_battery_output_w_power', 'sensor.emhass_m_grid_out_total_power',
        'sensor.emhass_m_battery_temperature', 'sensor.emhass_ui_drift')


async def koer(vej, seed):
    rnd = random.Random(seed)
    hass = await ny_hass()
    hass.set_state(core.CoreState.starting)
    S = hass.states.async_set
    log = []

    @callback
    def spy(ev):
        d = ev.data
        if (d['domain'], d['service']) in (('script', 'emhass_ui_send_besked'), ('persistent_notification', 'create'), ('persistent_notification', 'dismiss')):
            log.append((len(skridt), d['service'], sorted(d['service_data'].items())))
    skridt = []
    for dom, tj in (('script', 'emhass_ui_send_besked'), ('persistent_notification', 'create'), ('persistent_notification', 'dismiss')):
        hass.services.async_register(dom, tj, lambda call: None)
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)

    def tilfaeldig(e):
        if e in PROBLEMER or e == SB.SOC:
            S(e, rnd.choice(('on', 'off', 'off', 'unavailable')), rnd.choice(({'friendly_name': 'EMHASS planfejl', 'forklaring': 'Planen er for gammel.'},
                                                                             {'friendly_name': 'Lav SOC'}, {}, {'forklaring': '42'})))
        elif e == 'switch.emhass_ui_recovery':
            S(e, rnd.choice(('on', 'off')))
        else:
            S(e, rnd.choice(('51', '-1200.5', 'unavailable', 'Normal drift', '3')))
    alle = (*PROBLEMER, SB.SOC, 'switch.emhass_ui_recovery', *MAAL)
    for e in alle:
        if rnd.random() < .8:
            tilfaeldig(e)
    if vej == 'yaml':
        assert await async_setup_component(hass, 'automation', {'automation': AUT})
    else:
        SB.opret(hass)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_START); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(core.CoreState.running)
    await hass.async_block_till_done()
    for _ in range(30):
        e = rnd.choice(alle)
        if rnd.random() < .05:
            hass.states.async_remove(e)
        else:
            tilfaeldig(e)
        skridt.append(e)
        await hass.async_block_till_done()
    await hass.async_stop(force=True)
    return log


async def opstart():
    """Som automationen: gendannelsen under opstarten er intet skift, og kører den gamle automation stadig (genstart mangler), lytter Python ikke."""
    for gammel in (False, True):
        hass = await ny_hass()
        hass.set_state(core.CoreState.not_running)
        kald = []
        hass.services.async_register('script', 'emhass_ui_send_besked', lambda call: kald.append(call.data))
        for dom, tj in (('persistent_notification', 'create'), ('persistent_notification', 'dismiss')):
            hass.services.async_register(dom, tj, lambda call: None)
        if gammel:
            assert await async_setup_component(hass, 'automation', {'automation': [{'id': 'emhass_ui_problem_beskeder', 'triggers': [], 'actions': []}]})
        SB.opret(hass)
        hass.states.async_set('binary_sensor.emhass_ui_planfejl', 'on', {'friendly_name': 'Planfejl'})  # (gendannet under opstarten)
        await hass.async_block_till_done()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_START); hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        hass.set_state(core.CoreState.running)
        await hass.async_block_till_done()
        assert not kald, ('gendannet "on" under opstarten: ingen besked', kald)
        hass.states.async_set('binary_sensor.emhass_ui_datafejl', 'on', {'friendly_name': 'Datafejl'}); await hass.async_block_till_done()
        assert len(kald) == (0 if gammel else 1), (gammel, kald)
        if gammel:  # automationerne genindlæses (i stedet for en genstart), og den gamle er væk: nu lytter Python
            hass.states.async_remove(next(e for e in hass.states.async_entity_ids('automation')))
            hass.bus.async_fire('automation_reloaded'); await hass.async_block_till_done()
            hass.states.async_set('binary_sensor.emhass_ui_lav_soc', 'on', {'friendly_name': 'Lav SOC'}); await hass.async_block_till_done()
            assert len(kald) == 1, ('efter genindlæsning af automationerne', kald)
        await hass.async_stop(force=True)
    print('Driftsbeskederne: ingen besked fra opstarten, og ingen dobbelt med den gamle automation: OK')


async def ikke_givet_tilbage():
    """Audit 3/12 A5: styringen slået fra, mens inverteren ikke svarer – advarslen om, at den ikke er givet tilbage, kommer, og de andre
    advarslers "Normal igen" (de går kun fra, fordi styringen er slået fra) sendes ikke, mens den er aktiv."""
    assert SB.TILBAGE in SB.PROBLEMER
    hass = await ny_hass()
    kald = []
    hass.services.async_register('script', 'emhass_ui_send_besked', lambda call: kald.append(call.data['titel']))
    for dom, tj in (('persistent_notification', 'create'), ('persistent_notification', 'dismiss')):
        hass.services.async_register(dom, tj, lambda call: None)
    S = hass.states.async_set
    S('switch.emhass_ui_recovery', 'on'); S('binary_sensor.emhass_ui_datafejl', 'off', {'friendly_name': 'Datafejl'})
    S(SB.TILBAGE, 'off', {'friendly_name': 'Ikke givet tilbage', 'forklaring': 'x'})
    S('switch.emhass_styring_aktiv', 'on'); S('switch.emhass_har_overtaget', 'on')
    SB.opret(hass); await hass.async_block_till_done()
    # styringen slås fra, inverteren svarer ikke ("har overtaget" står): datafejl går fra efter 60 s – før advarslen selv (120 s)
    for e, v in (('binary_sensor.emhass_ui_datafejl', 'on'), ('switch.emhass_styring_aktiv', 'off'), ('binary_sensor.emhass_ui_datafejl', 'off'),
                 (SB.TILBAGE, 'on'), ('binary_sensor.emhass_ui_datafejl', 'on'), ('binary_sensor.emhass_ui_datafejl', 'off')):
        S(e, v, hass.states.get(e).attributes); await hass.async_block_till_done()
    assert kald == ['Kontrollér: Datafejl', 'Kontrollér: Ikke givet tilbage', 'Kontrollér: Datafejl'], ('ingen "Normal igen", mens inverteren ikke er givet tilbage', kald)
    S('switch.emhass_har_overtaget', 'off'); S(SB.TILBAGE, 'off', hass.states.get(SB.TILBAGE).attributes); await hass.async_block_till_done()
    S('binary_sensor.emhass_ui_datafejl', 'on', {'friendly_name': 'Datafejl'}); await hass.async_block_till_done()
    S('binary_sensor.emhass_ui_datafejl', 'off', {'friendly_name': 'Datafejl'}); await hass.async_block_till_done()
    assert kald[3:] == ['Normal igen: Ikke givet tilbage', 'Kontrollér: Datafejl', 'Normal igen: Datafejl'], kald
    await hass.async_stop(force=True)
    print('Inverteren ikke givet tilbage: advarsel, og ingen "Normal igen" for de andre imens: OK')


async def main():
    n = {'emhass_ui_send_besked': 0, 'create': 0, 'dismiss': 0, 'normal': 0}
    for seed in range(150):
        y, p = await koer('yaml', seed), await koer('python', seed)
        assert y == p, (seed, [x for x in y if x not in p][:2], [x for x in p if x not in y][:2])
        for _s, tj, d in y:
            n[tj] += 1
            n['normal'] += tj == 'emhass_ui_send_besked' and dict(d)['titel'].startswith('Normal')
    assert all(v > 30 for v in n.values()), n
    print(f'Driftsbeskederne i Python = automationerne (150 forløb, kald {n}): OK')


asyncio.run(opstart())
asyncio.run(ikke_givet_tilbage())
asyncio.run(main())
