# Omskrivningen fase 8: kernens styring i Python (kontrol.py) = de gamle scripts og automationer (tests/tvilling/fase8: emhass_forbindelse.yaml,
# wattlas_skygge.yaml, script.wattlas_besked). To Home Assistant'er side om side: den ene kører YAML'en (driftsflagene som input_*), den anden
# Python (driftsflagene som integrationens navne). Fra samme tilfældige tilstand (flag, inverterens kontakter og programmer, målinger, plan,
# om inverteren svarer) og samme handling (skriv et tal, netladning fra, selvforbrug, start, genoptag, hovedafbryderen til/fra, oprydningen,
# skygge-skiftet) skal de give de samme kald til inverteren, de samme beskeder og de samme flag bagefter. Ventetiderne er skaleret til 1 s
# i begge. Også: driftsflagene (hjaelpere.DRIFT) = YAML'ens hjælpere (navn, grænser, initial). Kør: python tests/test_kontrol_py.py [runder]
import asyncio, random, sys
import yaml
from tvillingtest import REPO, ny_hass
sys.path.insert(0, str(REPO.parent / 'wattlas-src'))
from custom_components.wattlas import kontrol as K
from custom_components.wattlas.hjaelpere import DRIFT
from homeassistant.core import callback
from homeassistant.setup import async_setup_component

F8 = REPO / 'tests/tvilling/fase8'
FLAG = ('emhass_har_overtaget', 'emhass_opstart_klar', 'emhass_opstartsfejl', 'emhass_plan_gyldig')
INV = ('switch.wattlas_netladning', *(f'switch.emhass_netladning_p{i}' for i in range(1, 7)))
PROG = tuple(f'number.wattlas_program_{i}_{x}' for i in range(1, 7) for x in ('soc', 'power'))
HANDLINGER = ('skriv', 'netfra', 'selvforbrug', 'start', 'genoptag', 'til', 'fra', 'oprydning', 'skygge')


def drift_som_yaml():
    """hjaelpere.DRIFT = YAML'ens definitioner (som flyt_indstillinger tjekkede dem i bygget)."""
    import flyt_indstillinger as fi
    defs = {}
    for f in F8.glob('*.yaml'):
        d = yaml.safe_load(f.read_text(encoding='utf-8').replace('!secret', '')) or {}
        for dom in ('input_boolean', 'input_number', 'input_text', 'input_datetime', 'input_select'):
            defs |= {f'{dom}.{k}': v or {} for k, v in (d.get(dom) or {}).items()}
    for h in DRIFT:
        assert h.gammel in defs, h.gammel
        assert defs[h.gammel] == fi._forventet(h), (h.gammel, defs[h.gammel], fi._forventet(h))
    return len(DRIFT)


def yaml_tekst(navn):
    t = (F8 / navn).read_text(encoding='utf-8')
    for a, b in (('00:00:15', '00:00:01'), ('00:03:00', '00:00:01'), ('00:02:00', '00:00:01')):
        t = t.replace(a, b)
    return yaml.safe_load(t)


async def opsaet(py):
    hass = await ny_hass()
    S = hass.states.async_set
    log, ctx = [], {'svarer': True}
    hass.data['_log'], hass.data['_ctx'] = log, ctx

    def setfor(e):  # (entiteter med state i testen: inverterens kontakter/programmer svarer kun, når "svarer")
        return ctx['svarer'] or not (e in INV or e in PROG)

    async def switch(call):
        es = call.data['entity_id']
        for e in ([es] if isinstance(es, str) else es):
            if not e.startswith('switch.emhass_') or e in INV or e == 'switch.emhass_styring_aktiv':
                log.append(('switch', call.service, e))
            if setfor(e) and (s := hass.states.get(e)) is not None and s.state != 'unavailable':
                S(e, 'on' if call.service == 'turn_on' else 'off', s.attributes)
            elif setfor(e) and s is None:
                S(e, 'on' if call.service == 'turn_on' else 'off')

    async def number(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        log.append(('number', e, float(call.data['value'])))
        if setfor(e) and (s := hass.states.get(e)) is not None:
            S(e, str(float(call.data['value'])), s.attributes)

    async def pn(call):
        log.append(('pn', call.service, call.data.get('notification_id'), call.data.get('title')))

    async def logbog(call):
        log.append(('logbook', call.data.get('message')))
    for d, s, f in (('switch', 'turn_on', switch), ('switch', 'turn_off', switch), ('number', 'set_value', number),
                    ('persistent_notification', 'create', pn), ('persistent_notification', 'dismiss', pn), ('logbook', 'log', logbog)):
        hass.services.async_register(d, s, f)
    hass.bus.async_listen('wattlas_skygge', callback(lambda ev: log.append(('skygge', ev.data['entitet'], ev.data['vaerdi']))))  # (i løkken, i rækkefølge)

    async def reguler(*_a, **_k):
        log.append(('reguler',))

    async def planlaeg(*_a, **_k):
        log.append(('planlaeg',))
    if py:
        K.VENT_S = K.START_VENT_S = K.SKYGGE_VENT_S = 1
        K._KOERSLER['emhass_reguler'] = (lambda h: reguler(), 'single', 1, True)
        K._KOERSLER['emhass_test_helios'] = (lambda h, hvadhvis=None: planlaeg(), 'single', 1, True)
        K.async_track_time_change = lambda *a, **k: (lambda: None)  # (oprydningen hvert minut: testen udløser selv)
        K.opret(hass)
        await hass.async_block_till_done()
    else:
        hass.services.async_register('wattlas', 'reguler', reguler)
        hass.services.async_register('wattlas', 'planlaeg', planlaeg)
        f = yaml_tekst('emhass_forbindelse.yaml')
        for dom in ('input_boolean', 'input_number', 'input_datetime'):
            assert await async_setup_component(hass, dom, {dom: f[dom]})
        besked = yaml_tekst('wattlas_indstillinger.yaml')['script']
        assert await async_setup_component(hass, 'script', {'script': {**f['script'], **besked}})
        aut = f['automation'] + yaml_tekst('wattlas_skygge.yaml')['automation']
        for a in aut:
            if a['id'] == 'emhass_oprydning_efter_genstart':
                a['triggers'] = [{'trigger': 'event', 'event_type': 'oprydning_nu'}]  # (testen udløser selv – ikke hvert minut)
        assert await async_setup_component(hass, 'automation', {'automation': aut})
        await hass.async_block_till_done()
    return hass


def flag(py, n):
    return f"{'switch' if py else 'input_boolean'}.{n}"


def tilstand(rnd):
    god = rnd.random() < 0.6
    v = lambda *x: rnd.choice(x)  # noqa: E731
    t = {'binary_sensor.wattlas_konfigureret': 'on' if god or rnd.random() < .5 else 'off',
         'switch.emhass_styring_aktiv': v('on', 'off'), 'switch.wattlas_skygge': v('off', 'off', 'on'), 'switch.wattlas_solsalg': v('on', 'off'),
         'binary_sensor.emhass_ui_data_frisk': 'on' if god or rnd.random() < .5 else 'off', 'binary_sensor.emhass_styrekanal_ok': 'on' if god or rnd.random() < .5 else 'off',
         'binary_sensor.emhass_plan_brugbar': v('on', 'on', 'off'), 'binary_sensor.wattlas_storm': v('off', 'off', 'on'),
         'binary_sensor.wattlas_tidsprogram_aktiv': 'on' if god or rnd.random() < .5 else 'off', 'sensor.emhass_planvalg': v('Reserve', 'EMHASS'),
         'number.wattlas_reserve': v('15', '20', '5', 'unknown'), 'sensor.emhass_ui_afladegraense_w': v('0', '4500', '730', 'unknown', '-50'),
         'sensor.emhass_ui_plan_afladegraense_w': v('0', '3000', 'unknown'), 'switch.wattlas_netladning': 'off' if god else v('on', 'off', 'unknown', 'unavailable')}
    for e in INV[1:]:
        t[e] = 'off' if god and rnd.random() < .8 else v('on', 'off', 'unknown', 'unavailable')
    for e in PROG:
        t[e] = v('15', '100', '20', '4500', '0') if god or rnd.random() < .8 else v('unknown', 'unavailable')
    flagg = {n: v('on', 'off') for n in FLAG}
    return t, flagg, rnd.random() < 0.8


async def saet(hass, py, t, flagg, svarer):
    S = hass.states.async_set
    hass.data['_ctx']['svarer'] = svarer
    for e in ('switch.emhass_styring_aktiv', 'switch.wattlas_skygge'):  # (via "unavailable": opsætningen udløser hverken hovedafbryder eller skygge-skift)
        S(e, 'unavailable')
    for e, s in t.items():
        attr = ({'min': 5, 'max': 100} if e.endswith('_soc') else {'min': 0, 'max': 20000}) if e in PROG else {}
        S(e, s, attr)
    for n, s in flagg.items():
        if py:
            S(flag(True, n), s)
        else:
            await hass.services.async_call('input_boolean', 'turn_on' if s == 'on' else 'turn_off', {'entity_id': flag(False, n)}, blocking=True)
    await hass.async_block_till_done()
    hass.data['_log'].clear()


async def udfoer(hass, py, h, arg):
    S = hass.states.async_set
    try:
        if h in ('skriv', 'netfra', 'selvforbrug', 'start', 'genoptag'):
            navn = {'skriv': 'emhass_skriv_tal', 'netfra': 'emhass_netopladning_fra', 'selvforbrug': 'emhass_selvforbrug', 'start': 'emhass_start',
                    'genoptag': 'emhass_genoptag'}[h]
            if py:
                await K.kald(hass, navn, **arg)
            else:
                await hass.services.async_call('script', navn, arg, blocking=True)
        elif h in ('til', 'fra'):
            S('switch.emhass_styring_aktiv', 'on' if h == 'til' else 'off')
        elif h == 'oprydning':
            if py:
                await K.oprydning(hass)
            else:
                hass.bus.async_fire('oprydning_nu')
        elif h == 'skygge':
            s = hass.states.get('switch.wattlas_skygge').state
            S('switch.wattlas_skygge', 'off' if s == 'on' else 'on')
    except Exception as e:  # noqa: BLE001 (et script med "stop … error: true" fejler – Python rejser også)
        hass.data['_log'].append(('fejl', type(e).__name__ != 'ServiceNotFound'))
    for _ in range(3):
        await hass.async_block_till_done()
        await asyncio.sleep(0.05)


def slut(hass, py):
    s = lambda e: getattr(hass.states.get(e), 'state', None)  # noqa: E731
    return ({n: s(flag(py, n)) for n in FLAG}, {e: s(e) for e in (*INV, *PROG, 'switch.wattlas_solsalg', 'switch.emhass_styring_aktiv')})


async def spaerre(runder):
    """Startspærren (kontrol.konfigureret) = skabelonen binary_sensor.wattlas_konfigureret (tilstand og "mangler"), og kilderne dækker alt,
    skabelonen læser."""
    from homeassistant.helpers.template import Template
    from custom_components.wattlas.strompris import Laeser
    s = next(x for b in yaml_tekst('wattlas_indstillinger.yaml')['template'] for x in b.get('binary_sensor', []) if x['unique_id'] == 'wattlas_konfigureret')
    b = K.SENSORER[0]
    assert (b.noegle, b.navn, b.ikon, b.domaene) == (s['unique_id'], s['name'], s['icon'], 'binary_sensor')
    hass = await ny_hass()
    S = hass.states.async_set
    rnd = random.Random(88)
    udfald = {True: 0, False: 0}
    for _ in range(runder):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        for k in K.SPAERRE_TAL:
            if rnd.random() < .93:
                S(f'number.wattlas_{k}', rnd.choice(('1', '25', '0', '-1', 'unknown', 'x', '0.0001')) if rnd.random() < .2 else '10')
        sol = rnd.choice(('sensor.sol', 'sensor.sol', 'sensor.ingen', '', 'unknown'))
        if rnd.random() < .9:
            S('text.wattlas_solprognose_entitet', sol)
        if rnd.random() < .85:
            S('sensor.sol', '1', {'forecast': []} if rnd.random() < .9 else {})
        S('text.wattlas_vejr_entitet', rnd.choice(('weather.test', 'weather.test', 'sensor.vejr', '', 'unknown')))
        if rnd.random() < .9:
            S('sensor.wattlas_spotpris', rnd.choice(('1.2', '1.2', 'unknown', 'unavailable')))
        wd = rnd.choice(('binary_sensor.arbejdsdag', 'binary_sensor.workday_sensor', 'sensor.x', '', 'unknown'))
        if rnd.random() < .9:
            S('text.wattlas_workday_entitet', wd)
        for w in ('binary_sensor.arbejdsdag', 'binary_sensor.workday_sensor'):
            if rnd.random() < .7:
                S(w, rnd.choice(('on', 'off', 'unavailable')))
        if rnd.random() < .5:  # (halvdelen af gangene: alt i orden – så falder kun det, testen nedenfor ændrer)
            for k in K.SPAERRE_TAL:
                S(f'number.wattlas_{k}', '10')
            S('text.wattlas_solprognose_entitet', 'sensor.sol'); S('sensor.sol', '1', {'forecast': []}); S('text.wattlas_vejr_entitet', 'weather.test')
            S('sensor.wattlas_spotpris', '1.2'); S('text.wattlas_workday_entitet', wd := 'binary_sensor.arbejdsdag'); S(wd, 'off')
            if rnd.random() < .5:
                S(rnd.choice([f'number.wattlas_{k}' for k in K.SPAERRE_TAL]), rnd.choice(('0', 'unknown')))
        L = Laeser(hass)
        v, a, ok = K.konfigureret(L)
        assert ok and v == Template(s['state'], hass).async_render() and a['mangler'] == Template(s['attributes']['mangler'], hass).async_render(), \
            (v, a, Template(s['attributes']['mangler'], hass).async_render())
        kilder = set(b.kilder(L))
        laest = {f'number.wattlas_{k}' for k in K.SPAERRE_TAL} | {'text.wattlas_solprognose_entitet', L.st('text.wattlas_solprognose_entitet'),
                 'text.wattlas_vejr_entitet', 'sensor.wattlas_spotpris', 'text.wattlas_workday_entitet',
                 wd if wd.startswith('binary_sensor.') and L.st('text.wattlas_workday_entitet') == wd else 'binary_sensor.workday_sensor'}
        assert laest <= kilder, laest - kilder  # (alt, skabelonen læser, er en kilde)
        udfald[v] += 1
    await hass.async_stop(force=True)
    assert min(udfald.values()) > runder // 10, udfald
    print('startspærren = skabelonen:', runder, 'runder', udfald)


async def vindue():
    """Første opstart efter en opdatering: det gamle YAML-script og de gamle hjælpere bruges, mens de lever – gendannede (væk efter genstarten)
    gør ikke: så er det Python-kørslen og integrationens egne navne."""
    from custom_components.wattlas import indstilling as IND
    from custom_components.wattlas.strompris import Laeser
    hass = await ny_hass()
    S = hass.states.async_set
    kald = []

    async def script(call):
        kald.append(call.service)
    hass.services.async_register('script', 'emhass_netopladning_fra', script)
    K.koersel(hass, 'emhass_netopladning_fra')
    for tilstand, attr, yaml_ in (('off', {}, True), ('unavailable', {'restored': True}, False), ('off', {'restored': True}, False)):
        S('script.emhass_netopladning_fra', tilstand, attr)
        kald.clear()
        await K.kald(hass, 'emhass_netopladning_fra')
        assert (kald == ['emhass_netopladning_fra']) is yaml_, (tilstand, attr, kald)
        # og scriptets "kører" læses som Python-kørslens, når scriptet ikke lever
        assert Laeser(hass).st('script.emhass_netopladning_fra') == ('off' if yaml_ else 'off'), Laeser(hass).st('script.emhass_netopladning_fra')
    S('script.emhass_netopladning_fra', 'unavailable', {'restored': True})
    j = K.koersel(hass, 'emhass_netopladning_fra'); j.loeb.append(object())
    assert Laeser(hass).st('script.emhass_netopladning_fra') == 'on' and K.koerer(hass, 'emhass_netopladning_fra'), 'kørslens tilstand'
    j.loeb.clear()
    # driftsflagene: den gamle hjælper, mens den lever – ellers integrationens
    S('switch.emhass_har_overtaget', 'off'); S('input_boolean.emhass_har_overtaget', 'on')
    assert Laeser(hass).st('switch.emhass_har_overtaget') == 'on' and IND.eid(hass, 'switch.emhass_har_overtaget') == 'input_boolean.emhass_har_overtaget'
    S('input_boolean.emhass_har_overtaget', 'unavailable', {'restored': True})
    assert Laeser(hass).st('switch.emhass_har_overtaget') == 'off' and IND.eid(hass, 'switch.emhass_har_overtaget') == 'switch.emhass_har_overtaget'
    assert set(IND.med_gamle(['switch.emhass_har_overtaget', 'number.wattlas_reserve'])) == {
        'switch.emhass_har_overtaget', 'input_boolean.emhass_har_overtaget', 'number.wattlas_reserve'}, 'kun driftsflagene får det gamle navn med'
    await hass.async_stop(force=True)
    # review: genindlæses scripts før genstart 2, er de gamle scripts væk, mens de gamle automationer kører videre – så tager Python over
    from homeassistant.setup import async_setup_component
    hass = await ny_hass()
    S = hass.states.async_set
    K.VENT_S = K.START_VENT_S = K.SKYGGE_VENT_S = 1
    skrevet = []

    async def kontakt(call):
        es = call.data['entity_id']
        for e in ([es] if isinstance(es, str) else es):
            skrevet.append((call.service, e)); hass.states.async_set(e, 'on' if call.service == 'turn_on' else 'off')
    for s in ('turn_on', 'turn_off'):
        hass.services.async_register('switch', s, kontakt)
    assert await async_setup_component(hass, 'automation', {'automation': [{'id': 'emhass_hovedafbryder', 'alias': 'gammel',
                                                                             'triggers': [{'trigger': 'event', 'event_type': 'aldrig'}], 'actions': []}]})
    hass.services.async_register('script', 'emhass_selvforbrug', script)
    S('script.emhass_selvforbrug', 'off'); S('switch.emhass_styring_aktiv', 'off'); S('binary_sensor.wattlas_konfigureret', 'on')
    S('switch.emhass_opstart_klar', 'on')
    K.opret(hass); await hass.async_block_till_done()
    S('switch.emhass_styring_aktiv', 'on'); await hass.async_block_till_done()
    assert ('turn_off', 'switch.emhass_opstart_klar') not in skrevet, ('de gamle automationer styrer', skrevet)
    hass.services.async_remove('script', 'emhass_selvforbrug'); hass.states.async_remove('script.emhass_selvforbrug')
    await hass.async_block_till_done()
    S('switch.emhass_styring_aktiv', 'off'); await hass.async_block_till_done(); S('switch.emhass_styring_aktiv', 'on')
    for _ in range(20):
        await hass.async_block_till_done(); await asyncio.sleep(0.05)
    assert ('turn_off', 'switch.emhass_opstart_klar') in skrevet, ('scriptene væk: Python tager over', skrevet)
    # review: en kørsel, der afbrydes, før den når at starte, står ikke som "kører"; nedlukning stopper kørslerne
    j = K.koersel(hass, 'emhass_start')
    t = hass.async_create_task(j())
    t.cancel()
    for _ in range(5):
        await asyncio.sleep(0)
    assert not j.koerer, 'afbrudt før start'
    S('switch.emhass_styring_aktiv', 'on'); S('switch.emhass_opstart_klar', 'off'); S('binary_sensor.emhass_ui_data_frisk', 'off')
    K.START_VENT_S = 60
    hass.async_create_task(K.kald(hass, 'emhass_genoptag'))
    for _ in range(10):
        await asyncio.sleep(0.02)
    assert K.koerer(hass, 'emhass_genoptag'), 'genoptag venter på data'
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    for _ in range(20):
        await asyncio.sleep(0.02)
    assert not K.koerer(hass, 'emhass_genoptag'), 'nedlukningen stopper kørslerne'
    K.START_VENT_S = 1
    await hass.async_stop(force=True)
    print('vinduet efter en opdatering (gamle scripts og hjælpere, mens de lever; scriptene genindlæst; nedlukning): OK')


async def main(runder):
    print('driftsflag som YAML:', drift_som_yaml())
    await vindue()
    await spaerre(1500)
    A, B = await opsaet(False), await opsaet(True)
    rnd = random.Random(8)
    tael = {}
    for r in range(runder):
        t, flagg, svarer = tilstand(rnd)
        h = rnd.choice(HANDLINGER)
        if h == 'til':
            t['switch.emhass_styring_aktiv'] = 'off'
        elif h == 'fra':
            t['switch.emhass_styring_aktiv'] = 'on'
        arg = {}
        if h == 'skriv':
            arg = {'entitet': rnd.choice(PROG + ('number.findes_ikke',)), 'vaerdi': rnd.choice((0, 15, 50, 120, 4500, 30000, 'x', -3))}
        elif h == 'selvforbrug' and rnd.random() < .5:
            arg = {k: rnd.choice((None, 10, 25, 900, 'x')) for k in ('reserve_gemt', 'aflad_gemt')}
            arg = {k: v for k, v in arg.items() if v is not None}
        for hass, py in ((A, False), (B, True)):
            await saet(hass, py, t, flagg, svarer)
        await asyncio.gather(udfoer(A, False, h, arg), udfoer(B, True, h, arg))
        la, lb = A.data['_log'], B.data['_log']
        # (skygge-hændelserne for sig: HA afleverer bus-hændelser fra et YAML-script først, når scriptet slipper løkken – rækkefølgen blandt
        # dem selv og blandt tjenestekaldene er den samme, men ikke indbyrdes)
        del_ = lambda l: ([x for x in l if x[0] != 'skygge'], [x for x in l if x[0] == 'skygge'])  # noqa: E731
        if h == 'skygge':  # bevidst forskel: YAML'ens hovedafbryder (mode restart) får "fra" og "til" lige efter hinanden og kan starte genoptag
            # en ekstra gang, der straks stoppes (et ekstra "netladning fra" – harmløst); Python kører den én gang. Samme kald, samme slut.
            del_ = lambda l: (sorted(set(map(str, (x for x in l if x[0] != 'skygge')))), sorted(set(map(str, (x for x in l if x[0] == 'skygge')))))  # noqa: E731
        if del_(la) != del_(lb):
            import difflib
            print('\n'.join(difflib.unified_diff([str(x) for x in la], [str(x) for x in lb], 'YAML', 'PY', lineterm='')))
        assert del_(la) == del_(lb), (r, h, arg, t, flagg, svarer, '\nYAML:', la, '\nPY:  ', lb)
        assert slut(A, False) == slut(B, True), (r, h, arg, t, flagg, svarer, slut(A, False), slut(B, True))
        tael[h] = tael.get(h, 0) + 1
        tael['kald'] = tael.get('kald', 0) + bool(la)
    print('kontrol = YAML:', runder, 'runder', tael)
    for hass in (A, B):
        await hass.async_stop(force=True)


if __name__ == '__main__':
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 200))
    print('OK')
