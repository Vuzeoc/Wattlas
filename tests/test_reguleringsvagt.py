# Reguleringsvagten (packages/wattlas/wattlas_noedstop.yaml, wattlas_reguleringsvagt) med det byggede script.emhass_reguler (indpakning om
# wattlas.reguler, der slår input_boolean.wattlas_reguleret til efter hver gennemført runde): integrationen kører, men reguleringen står
# stille (koden fejler hver runde, tjenesten findes ikke, fx når ny YAML er indlæst før genstarten) → efter vagt_s selvforbrug og en besked,
# én gang pr. stop. Ingen afhængighed af integrationen. Kør: python tests/test_reguleringsvagt.py
import asyncio
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import reguler as RG, tjenester as TJ
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
PK = REPO / 'packages/wattlas'
F = yaml.load((PK / 'emhass_forbindelse.yaml').read_text(encoding='utf-8'), L_)
N = yaml.load((PK / 'wattlas_noedstop.yaml').read_text(encoding='utf-8'), L_)
VAGT = next(a for a in N['automation'] if a['id'] == 'wattlas_reguleringsvagt')
assert VAGT['triggers'] == [{'trigger': 'time_pattern', 'minutes': '/1', 'seconds': '50'}] and VAGT['variables'] == {'vagt_s': 180}
assert 'wattlas.' not in yaml.safe_dump(VAGT), 'vagten må ikke afhænge af integrationen'


async def main():
    hass = await ny_hass()
    ib = {k: F['input_boolean'][k] for k in ('emhass_har_overtaget', 'emhass_opstart_klar')} | N['input_boolean']
    assert await async_setup_component(hass, 'input_boolean', {'input_boolean': ib})
    assert await async_setup_component(hass, 'script', {'script': {'emhass_reguler': F['script']['emhass_reguler']}})
    # (udløseren kl. :50 hvert minut skiftes ud med en, der aldrig kommer af sig selv: ellers kørte vagten midt i testen, når den varede
    # over et :50 under fuld last, og brugte sin ene besked pr. stop – testen udløser selv)
    assert await async_setup_component(hass, 'automation', {'automation': [VAGT | {'variables': {'vagt_s': 1},
                                                                                   'triggers': [{'trigger': 'event', 'event_type': 'test_aldrig'}]}]})
    await hass.async_block_till_done()
    vagt = next(e for e in hass.states.async_entity_ids('automation'))
    kald, koer = [], {'fejl': False}
    for d, t in (('script', 'emhass_selvforbrug'), ('script', 'wattlas_besked'), ('persistent_notification', 'create')):
        hass.services.async_register(d, t, lambda call: None)

    @callback
    def spy(ev):
        if (ev.data['domain'], ev.data['service']) in (('script', 'emhass_selvforbrug'), ('script', 'wattlas_besked'), ('persistent_notification', 'create')):
            kald.append(ev.data['service'])
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)

    async def falsk_koer(_hass, vente=None):
        if koer['fejl']:
            raise HomeAssistantError('en fejl i reguleringen')
    RG.koer = falsk_koer
    TJ.opret(hass)
    for e in ('input_boolean.emhass_har_overtaget', 'input_boolean.emhass_opstart_klar'):
        await hass.services.async_call('input_boolean', 'turn_on', {'entity_id': e}, blocking=True)
    hass.states.async_set('script.emhass_start', 'off')

    async def runde():
        try:
            await hass.services.async_call('script', 'emhass_reguler', {}, blocking=True)
        except Exception:  # noqa: BLE001 (en fejlet runde)
            pass
        await hass.async_block_till_done()

    async def tjek():
        kald.clear()
        await hass.services.async_call('automation', 'trigger', {'entity_id': vagt, 'skip_condition': False}, blocking=True)
        await hass.async_block_till_done()
        return list(kald)
    await runde()
    assert await tjek() == [], 'lige reguleret: intet'
    await asyncio.sleep(1.3)
    assert await tjek() == ['emhass_selvforbrug', 'create', 'wattlas_besked'], 'stod stille: selvforbrug og besked'
    assert await tjek() == [], 'kun én gang pr. stop'
    await runde(); await asyncio.sleep(.2)
    assert await tjek() == [], 'reguleret igen (mærket opdateret, selv om det allerede var tændt)'
    await asyncio.sleep(1.3)
    assert await tjek() == ['emhass_selvforbrug', 'create', 'wattlas_besked'], 'nyt stop: igen'
    await runde(); koer['fejl'] = True
    for _ in range(3):
        await runde(); await asyncio.sleep(.5)
    assert await tjek() == ['emhass_selvforbrug', 'create', 'wattlas_besked'], 'reguleringen fejler hver runde'
    koer['fejl'] = False; await runde()
    hass.services.async_remove('wattlas', 'reguler')  # (tjenesten findes ikke: ny YAML med gammel kode, eller integrationen død)
    for _ in range(3):
        await runde(); await asyncio.sleep(.5)
    assert await tjek() == ['emhass_selvforbrug', 'create', 'wattlas_besked'], 'tjenesten findes ikke'
    TJ.opret(hass); await runde(); await asyncio.sleep(1.3)
    for e, x in (('input_boolean.emhass_har_overtaget', 'off'), ('input_boolean.emhass_opstart_klar', 'off'), ('script.emhass_start', 'on')):
        gl = hass.states.get(e).state
        hass.states.async_set(e, x)
        assert await tjek() == [], (e, x, 'ikke vagtens sag')
        hass.states.async_set(e, gl)
    assert await tjek() == ['emhass_selvforbrug', 'create', 'wattlas_besked']
    # et direkte kald af wattlas.reguler (fx fra Udviklerværktøjer) går ikke uden om "ét løb ad gangen"
    n = [0]

    async def langsom(_hass, vente=None):
        n[0] += 1; await asyncio.sleep(.3)
    RG.koer = langsom
    await asyncio.gather(*(hass.services.async_call('wattlas', 'reguler', {}, blocking=True) for _ in range(3)))
    assert n[0] == 1, n
    await hass.async_stop(force=True)
    print('Reguleringsvagten: stop opdages (fejl, manglende tjeneste), én gang pr. stop, kun når Wattlas har overtaget: OK')


asyncio.run(main())
