# Omskrivningen fase 5½: Wattlas' tjenester (tjenester.py) = scriptene fra før flytningen (tests/tvilling/scripts_fase5.yaml).
# To HA'er får samme tilfældige forløb af kald og tilstande; den ene kører de gamle scripts, den anden tjenesterne. Hvert kald videre
# (notifikation, logbog, seneste besked, brugerens modtager – notify.… eller script.…) skal være ens og komme i samme rækkefølge, også når
# kaldene overlapper (queued: i rækkefølge; single: det andet kald ignoreres). Overlapper forskellige tjenester, er rækkefølgen mellem dem
# tilfældig (begge veje) – så sammenlignes kaldene uden rækkefølge. Kør: python tests/test_tjenester.py
import asyncio, random
from datetime import datetime
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import tjenester as TJ
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

SCRIPTS = yaml.safe_load((REPO / 'tests/tvilling/scripts_fase5.yaml').read_text(encoding='utf-8'))['script']
NAVNE = {('script', 'wattlas_besked'): ('wattlas', 'besked'), ('script', 'emhass_ui_test_besked'): ('wattlas', 'testbesked')}
DRIVER = {('script', 'emhass_ui_send_besked')}  # (testens eget kald – Python kalder funktionen direkte)
FALSKE = (('persistent_notification', 'create'), ('input_text', 'set_value'), ('logbook', 'log'), ('notify', 'min_telefon'),
          ('notify', 'fejler'), ('script', 'min_modtager'), ('light', 'turn_on'))


async def koer(vej, seed):
    rnd, rs = random.Random(seed), random.Random(seed + 1000)
    hass = await ny_hass()
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]  # (fast ur: ens i begge HA'er)
    dt_util.now = lambda tz=None: nu[0]
    if vej == 'yaml':
        assert await async_setup_component(hass, 'script', {'script': {k: SCRIPTS[k] for k in ('wattlas_besked', 'emhass_ui_send_besked', 'emhass_ui_test_besked')}})
    else:
        TJ.opret(hass)
        hass.states.async_set('input_text.emhass_ui_seneste_besked', '')  # (facit skriver den gamle hjælper; Python gennem aliaset – som før genstarten)
    log, runder = [], []

    async def falsk(call):
        for _ in range(rs.randint(0, 3)):  # (en langsom modtager: kaldene overlapper)
            await asyncio.sleep(0)
        if (call.domain, call.service) == ('notify', 'fejler'):
            raise HomeAssistantError('modtageren svarer ikke')
    for d, t in FALSKE:
        hass.services.async_register(d, t, falsk)

    @callback
    def spy(ev):
        k = (ev.data['domain'], ev.data['service'])
        if k not in DRIVER:
            d = dict(ev.data['service_data'])
            if isinstance(d.get('entity_id'), list) and len(d['entity_id']) == 1:  # (scriptets target: giver en liste)
                d['entity_id'] = d['entity_id'][0]
            log.append((*NAVNE.get(k, k), repr(sorted(d.items()))))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    vaerdi = lambda: v('Hej', 'Batteri: 42 %', '123', '2.5', 'true', '[1, 2]', 'None', '', '  med mellemrum  ', 7, 3.25, 'æøå · –', 'x' * 300)  # noqa: E731
    for n in range(40):
        nu[0] = nu[0].replace(minute=rnd.randint(0, 59), hour=rnd.randint(0, 23))
        h = v('notify.min_telefon', 'script.min_modtager', 'notify.fejler', 'notify.findes_ikke', 'light.turn_on', 'notify.min telefon', '', 'unknown', None)
        if h is None:
            hass.states.async_remove(TJ.HANDLING)
        else:
            hass.states.async_set(TJ.HANDLING, h)
        hass.states.async_set('switch.emhass_ui_push', v('on', 'on', 'off', 'unavailable'))
        kald = []
        for _ in range(v(1, 1, 3)):
            hvad = v('besked', 'besked', 'send', 'test')
            if hvad == 'besked':
                d = {k: vaerdi() for k in ('title', 'message') if rnd.random() < .8}
                if rnd.random() < .6:
                    d['data'] = v({'tag': 'energi_uge', 'group': 'energi', 'url': '/wattlas-energi/app#okonomi'}, {}, {'tag': '12'}, None)
                kald.append(('script', 'wattlas_besked', d) if vej == 'yaml' else ('wattlas', 'besked', d))
            elif hvad == 'send':
                kald.append((vaerdi(), vaerdi(), v('emhass_ui_planfejl', 'deye_forbindelse', '5')))
            else:
                kald.append(('script', 'emhass_ui_test_besked', {}) if vej == 'yaml' else ('wattlas', 'testbesked', {}))
        for k in kald:  # (samtidigt: queued kører dem i rækkefølge, single kun det første)
            if len(k) == 3 and isinstance(k[2], dict):
                await hass.services.async_call(*k, blocking=False)
            elif vej == 'yaml':
                await hass.services.async_call('script', 'emhass_ui_send_besked', {'titel': k[0], 'besked': k[1], 'tag': k[2]}, blocking=False)
            else:
                hass.async_create_task(TJ.send_besked(hass, *k))
        await hass.async_block_till_done()
        blandet = len({type(k[2]) is dict and k[1] for k in kald}) > 1  # (besked sammen med send/test)
        runder.append(sorted(log) if blandet else list(log)); log.clear()
    dt_util.now = ur
    await hass.async_stop(force=True)
    return runder


async def main():
    n = {'create': 0, 'min_telefon': 0, 'min_modtager': 0, 'fejler': 0, 'set_value': 0, 'test': 0}
    for seed in range(40):
        y, p = await koer('yaml', seed), await koer('python', seed)
        assert y == p, (seed, next(((i, [x for x in a if x not in b], [x for x in b if x not in a], len(a), len(b)) for i, (a, b) in enumerate(zip(y, p)) if a != b), (len(y), len(p))))
        for x in (x for r in y for x in r):
            n['create'] += x[:2] == ('persistent_notification', 'create')
            n['min_telefon'] += x[:2] == ('notify', 'min_telefon')
            n['min_modtager'] += x[:2] == ('script', 'min_modtager')
            n['fejler'] += x[:2] == ('notify', 'fejler')
            n['set_value'] += x[:2] == ('input_text', 'set_value')
            n['test'] += x[:2] == ('wattlas', 'testbesked')
        assert not any(x[:2] == ('light', 'turn_on') for r in y for x in r), seed  # (kun notify.… og script.… udføres)
    assert all(x > 20 for x in n.values()), n
    # de flyttede scripts' gamle registrering fjernes efter opdateringen (kun når de ikke er indlæst) – fase 8: også script.wattlas_besked
    from custom_components.wattlas.kerne import _fjern_automationer
    from homeassistant.helpers import entity_registry as er
    hass = await ny_hass()
    reg = er.async_get(hass)
    a, b, c = (reg.async_get_or_create('script', 'script', k).entity_id for k in ('emhass_ui_send_besked', 'emhass_ui_test_besked', 'wattlas_besked'))
    hass.states.async_set(a, 'unavailable', {'restored': True}); hass.states.async_set(b, 'off'); hass.states.async_set(c, 'unavailable', {'restored': True})
    _fjern_automationer(hass)
    assert reg.async_get(a) is None and reg.async_get(b) and reg.async_get(c) is None, 'kun de gamle, ikke-indlæste scripts fjernes'
    await hass.async_stop(force=True)
    # en modtager, der hænger eller selv kalder wattlas.besked, låser ikke de senere beskeder (højst MODTAGER_S pr. modtager)
    hass = await ny_hass()
    TJ.opret(hass)
    TJ.MODTAGER_S, sendt = .3, []
    hass.services.async_register('persistent_notification', 'create', lambda call: sendt.append(call.data['message']))

    async def igen(call):  # (brugerens eget script, der selv sender med Wattlas)
        await hass.services.async_call('wattlas', 'besked', {'message': 'indre'}, blocking=True)
    hass.services.async_register('script', 'min_modtager', igen)
    hass.states.async_set(TJ.HANDLING, 'script.min_modtager')
    await asyncio.wait_for(hass.services.async_call('wattlas', 'besked', {'message': 'ydre'}, blocking=True), 5)
    await asyncio.wait_for(hass.services.async_call('wattlas', 'besked', {'message': 'næste'}, blocking=True), 5)
    await hass.async_block_till_done()
    assert sendt[:1] == ['ydre'] and 'næste' in sendt, sendt
    await hass.async_stop(force=True)
    print('En hængende modtager låser ikke beskederne: OK')
    print(f'Beskederne i Python = scriptene (40 forløb, {n}): OK')


asyncio.run(main())
