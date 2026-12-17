# Omskrivningen fase 8: kernens styring i Python (kontrol.py) = de gamle scripts og automationer (tests/tvilling/fase8: emhass_forbindelse.yaml,
# wattlas_skygge.yaml, script.wattlas_besked). To Home Assistant'er side om side: den ene kører YAML'en (driftsflagene som input_*), den anden
# Python (driftsflagene som integrationens navne). Fra samme tilfældige tilstand (flag, inverterens kontakter og programmer, målinger, plan,
# om inverteren svarer) og samme handling (skriv et tal, netladning fra, selvforbrug, start, genoptag, hovedafbryderen til/fra, oprydningen,
# skygge-skiftet) skal de give de samme kald til inverteren, de samme beskeder og de samme flag bagefter. Ventetiderne er skaleret til 1 s
# i begge. Også: driftsflagene (hjaelpere.DRIFT) = YAML'ens hjælpere (navn, grænser, initial). Kør: python tests/test_kontrol_py.py [runder]
import asyncio, random, sys
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import kontrol as K
from custom_components.wattlas.hjaelpere import DRIFT
from homeassistant.core import callback
from homeassistant.setup import async_setup_component

F8 = REPO / 'tests/tvilling/fase8'
FLAG = ('emhass_har_overtaget', 'emhass_opstart_klar', 'emhass_opstartsfejl', 'emhass_plan_gyldig')
INV = ('switch.wattlas_netladning', *(f'switch.emhass_netladning_p{i}' for i in range(1, 7)))
PROG = tuple(f'number.wattlas_program_{i}_{x}' for i in range(1, 7) for x in ('soc', 'power'))
HANDLINGER = ('skriv', 'netfra', 'selvforbrug', 'start', 'genoptag', 'til', 'fra', 'oprydning', 'skygge')


def _forventet(h):
    """Den YAML-definition, Python-entiteten svarer til (input_*-standarderne udeladt) – samme regel som byggets flyt_indstillinger._forventet
    (kopieret her: byggemappen er privat og findes ikke på GitHub)."""
    if h.domaene == 'number':
        d = {'name': h.navn, 'min': h.min, 'max': h.max, 'step': h.step}
        if h.mode != 'slider': d['mode'] = h.mode
        if h.initial is not None: d['initial'] = h.initial
        if h.enhed: d['unit_of_measurement'] = h.enhed
    elif h.domaene == 'text':
        d = {'name': h.navn, 'max': h.max} | ({'min': h.min} if h.min else {})
    elif h.domaene == 'time':
        d = {'name': h.navn, 'has_date': False, 'has_time': True}
    elif h.domaene in ('datetime', 'date'):
        d = {'name': h.navn, 'has_date': True, 'has_time': h.domaene == 'datetime'}
    elif h.domaene == 'select':
        d = {'name': h.navn, 'options': list(h.valg)}
    else:
        d = {'name': h.navn} | ({'initial': h.initial} if h.initial is not None else {})
    return d | ({'icon': h.ikon} if h.ikon else {})


def drift_som_yaml():
    """hjaelpere.DRIFT = YAML'ens definitioner (som flyt_indstillinger tjekkede dem i bygget)."""
    defs = {}
    for f in F8.glob('*.yaml'):
        d = yaml.safe_load(f.read_text(encoding='utf-8').replace('!secret', '')) or {}
        for dom in ('input_boolean', 'input_number', 'input_text', 'input_datetime', 'input_select'):
            defs |= {f'{dom}.{k}': v or {} for k, v in (d.get(dom) or {}).items()}
    for h in (h for h in DRIFT if not h.ny):  # (nye driftsflag – 1.1.0 batterisalget – havde ingen YAML)
        assert h.gammel in defs, h.gammel
        forv = _forventet(h)
        if h.gammel == 'input_select.wattlas_tilsidesaettelse':  # 1.1.2: "saelg" er nyt (fandtes ikke i YAML'en)
            forv['options'] = [o for o in forv['options'] if o != 'saelg']
        assert defs[h.gammel] == forv, (h.gammel, defs[h.gammel], forv)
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
        if (port := ctx.get('port')) is not None:  # (en træg inverter: skrivningen venter, til testen åbner – fund 21)
            await port.wait()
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


async def tilbage():
    """Fund 21: "har overtaget" slukkes kun, når inverteren bevisligt er givet tilbage – netladningen fra OG selvforbruget færdigt. Et
    selvforbrug, der springes over, fordi et andet stadig skriver programmerne (single), eller fordi HA lukker ned, tæller ikke. Oprydningen
    slukker heller ikke flaget, hvis styringen er slået til, mens dens eget selvforbrug kørte."""
    from homeassistant import core
    hass = await opsaet(True)
    ctx, S, OV = hass.data['_ctx'], hass.states.async_set, flag(True, 'emhass_har_overtaget')
    ov = lambda: hass.states.get(OV).state  # noqa: E731

    async def fra(styring='off', skygge='off'):  # netladningen er fra, programmerne skal skrives om (100 → reserven 15)
        t = {'binary_sensor.wattlas_konfigureret': 'on', 'switch.emhass_styring_aktiv': styring, 'switch.wattlas_skygge': skygge,
             'switch.wattlas_solsalg': 'on', 'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_styrekanal_ok': 'on',
             'binary_sensor.emhass_plan_brugbar': 'on', 'binary_sensor.wattlas_storm': 'off', 'binary_sensor.wattlas_tidsprogram_aktiv': 'on',
             'sensor.emhass_planvalg': 'EMHASS', 'number.wattlas_reserve': '15', 'sensor.emhass_ui_afladegraense_w': '0',
             'sensor.emhass_ui_plan_afladegraense_w': '0', **{e: 'off' for e in INV}, **{e: '100' for e in PROG}}
        await saet(hass, True, t, {n: 'off' for n in FLAG} | {'emhass_har_overtaget': 'on'}, True)
        ctx['port'] = asyncio.Event()

    async def traeg(aw):  # (kørslen er nået til første programtal og venter på inverteren)
        t = hass.async_create_task(aw)
        for _ in range(100):
            await asyncio.sleep(0.01)
        assert K.koerer(hass, 'emhass_selvforbrug') and not t.done()
        return t

    async def aabn(t):
        ctx['port'].set()
        await t
        await hass.async_block_till_done()
        ctx['port'] = None

    # 1) oprydningen ved minutskiftet, mens hovedafbryderens selvforbrug skriver: springes over – flaget bliver stående
    await fra()
    sf = await traeg(K.kald(hass, 'emhass_selvforbrug'))
    await K.oprydning(hass)
    assert ov() == 'on', 'oprydningen slukkede "har overtaget", mens selvforbruget stadig skrev'
    # 2) hovedafbryderen "fra", mens et selvforbrug skriver: dens eget springes over – flaget bliver stående
    await K.hovedafbryder(hass, False)
    assert ov() == 'on', 'hovedafbryderen slukkede "har overtaget", mens selvforbruget stadig skrev'
    await aabn(sf)  # (hovedafbryderen stoppede den igangværende skrivning, som før – oprydningen skriver den igen)
    assert ov() == 'on', ov()
    from homeassistant.helpers import issue_registry as ir
    hass.data[K.DEAKTIVERET] = True  # audit 4/12 B6: deaktiveret, mens inverteren ikke svarede – lykkes oprydningen senere, er "tjek inverteren" væk
    ir.async_create_issue(hass, 'wattlas', 'deaktiveret_tjek', is_fixable=False, severity=ir.IssueSeverity.ERROR, translation_key='deaktiveret_tjek')
    await K.oprydning(hass)  # … næste minut: selvforbruget skriver alt, og først nu slukkes flaget
    assert ov() == 'off' and all(hass.states.get(f'number.wattlas_program_{i}_soc').state == '15.0' for i in range(1, 7)), ov()
    assert ir.async_get(hass).async_get_issue('wattlas', 'deaktiveret_tjek') is None, 'givet tilbage: reparationen slettet'
    del hass.data[K.DEAKTIVERET]
    # 3) styringen slås til, mens oprydningens eget selvforbrug skriver: flaget tilhører nu starten – oprydningen slukker det ikke
    await fra()
    op = await traeg(K.oprydning(hass))
    S('switch.emhass_styring_aktiv', 'unavailable'); S('switch.emhass_styring_aktiv', 'on')  # (via unavailable: hovedafbryderen udløses ikke)
    await aabn(op)
    assert ov() == 'on', 'oprydningen slukkede "har overtaget" oven i en styring, der er slået til igen'
    # 4) genoptag i skygge (skiftet til skygge), mens et andet selvforbrug skriver: inverteren er ikke givet tilbage endnu – flaget bliver
    await fra(styring='on', skygge='on')
    sf = await traeg(K.kald(hass, 'emhass_selvforbrug'))
    await K.genoptag(hass)
    assert ov() == 'on', 'genoptag (skygge) slukkede "har overtaget", mens selvforbruget stadig skrev'
    await aabn(sf)
    # 5) under nedlukningen startes intet selvforbrug: intet er bevisligt givet tilbage (oprydningen klarer det efter genstarten)
    await fra()
    hass.set_state(core.CoreState.stopping)
    await K.hovedafbryder(hass, False)
    hass.set_state(core.CoreState.running)
    assert ov() == 'on' and hass.states.get('number.wattlas_program_1_soc').state == '100', 'under nedlukningen blev flaget slukket uden selvforbrug'
    # 6) fund 22/36: styring til + opstart klar + "har overtaget" fra uden skygge (efter nødstop + vellykket Genindlæs): den automatiske
    # genoptagelse (drift.genoptag) går hele vejen – netladning fra, data, start – og Wattlas har overtaget og regulerer igen
    from custom_components.wattlas import drift as DR
    await fra(styring='on')
    ctx['port'] = None
    for e in PROG:
        S(e, '15', hass.states.get(e).attributes)
    for n, s in (('emhass_har_overtaget', 'off'), ('emhass_opstart_klar', 'on')):
        S(flag(True, n), s)
    hass.data['_log'].clear()
    await DR.genoptag(hass)
    await hass.async_block_till_done()
    assert ov() == 'on' and hass.states.get(flag(True, 'emhass_opstart_klar')).state == 'on' and ('reguler',) in hass.data['_log'], (ov(), hass.data['_log'])
    await hass.async_stop(force=True)
    print('"har overtaget" slukkes kun, når selvforbruget er færdigt (oprydning, hovedafbryder, skygge, nedlukning, styring slået til): OK')


async def egne_119():
    """1.1.9 (HACS-review): Deye-familien og SunMate – dine egne værdier i inverteren huskes ved overtagelsen og sættes tilbage, når styringen
    slås fra (tallene, solsalget, dit eget tændte led og dit eget ladevalg). Kan én ikke læses, overtager Wattlas ikke."""
    from custom_components.wattlas import mellemled as M, noedstop_plan as NP
    hass = await opsaet(True)
    S, OV = hass.states.async_set, flag(True, 'emhass_har_overtaget')
    hass.data['wattlas_opsaetning'] = {'kanal': 'deye', 'prefix': 'min'}
    spec = M.spec(hass.data['wattlas_opsaetning'])

    async def tekst(call):
        S(call.data['entity_id'][0], call.data['value'])

    async def valg(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        hass.data['_log'].append(('valg', e, call.data['option']))
        S(e, call.data['option'])
    hass.services.async_register('text', 'set_value', tekst)
    hass.services.async_register('select', 'select_option', valg)
    st = lambda e: hass.states.get(e).state  # noqa: E731
    egne = {**{e: ('40' if e.endswith('_soc') else '5000') for e in PROG}, 'number.wattlas_netladestroem': '120', 'switch.wattlas_solsalg': 'off',
            **{e: 'off' for e in INV}, 'switch.emhass_netladning_p2': 'on'}

    async def klar(**ekstra):
        t = {'binary_sensor.wattlas_konfigureret': 'on', 'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_skygge': 'off',
             'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_styrekanal_ok': 'on', 'binary_sensor.emhass_plan_brugbar': 'on',
             'binary_sensor.wattlas_storm': 'off', 'binary_sensor.wattlas_tidsprogram_aktiv': 'on', 'number.wattlas_reserve': '15',
             'sensor.emhass_ui_afladegraense_w': '17000', 'sensor.emhass_ui_plan_afladegraense_w': '17000', **egne, **ekstra}
        await saet(hass, True, t, {n: 'off' for n in FLAG}, True)
        S('number.wattlas_netladestroem', st('number.wattlas_netladestroem'), {'min': 0, 'max': 300})
        S(spec['emhass_netladning_p4']['e'], 'Gen'); S(spec['emhass_netladning_p4']['e'].replace('select.', 'switch.'), 'unknown')
        S(NP.BRUGERENS, 'unknown')
    # 1) overtagelsen (genoptag – den eneste vej) husker dine værdier, FØR netladningen slås fra (også p4's ladevalg "Gen" fra inverteren)
    await klar()
    S('switch.emhass_netladning_p4', 'off')
    await K.genoptag(hass)
    await hass.async_block_till_done()
    husket = NP.brugerens(st(NP.BRUGERENS))
    assert st(OV) == 'on' and husket is not None and husket['emhass_netladning_p2'] == 'on' and husket['emhass_netladning_p4'] == 'Gen' \
        and husket['wattlas_program_3_soc'] == 40 and husket['wattlas_netladestroem'] == 120 and husket['wattlas_solsalg'] == 'off', st(NP.BRUGERENS)
    # 2) Wattlas styrer (sine egne tal, solsalget til, netladningen fra) – så slås styringen fra: dine værdier tilbage, og så glemmes de
    for e in PROG:
        S(e, '15' if e.endswith('_soc') else '17000', hass.states.get(e).attributes)
    for e in INV:
        S(e, 'off')
    S('switch.wattlas_solsalg', 'on'); S(spec['emhass_netladning_p4']['e'], 'Disabled'); S('number.wattlas_netladestroem', '300', {'min': 0, 'max': 300})
    await hass.async_block_till_done()
    S('switch.emhass_styring_aktiv', 'off')
    p3 = hass.states.get('number.wattlas_program_3_power')
    S(p3.entity_id, p3.state, {**p3.attributes, 'max': 4000})  # (dit tal kan ikke skrives lige nu: ikke givet tilbage – hukommelsen bliver)
    await K.hovedafbryder(hass, False)
    await hass.async_block_till_done()
    assert st(OV) == 'on' and NP.brugerens(st(NP.BRUGERENS)) == husket, (st(OV), st(NP.BRUGERENS))
    S(p3.entity_id, st(p3.entity_id), p3.attributes)
    await K.oprydning(hass)  # (næste minut: nu kan det skrives)
    await hass.async_block_till_done()
    forkert = {e: st(e) for e, v in egne.items() if e != 'switch.emhass_styring_aktiv' and (st(e) != v and not (e.startswith('number.') and float(st(e)) == float(v)))}
    assert not forkert and st(spec['emhass_netladning_p4']['e']) == 'Gen', (forkert, hass.data['_log'])
    assert st(OV) == 'off' and st(NP.BRUGERENS) == '', (st(OV), st(NP.BRUGERENS))
    # 3) én værdi kan ikke læses: Wattlas overtager ikke, husker intet og skriver intet til inverteren (kun opstartsfejlen)
    await klar(**{'number.wattlas_program_3_soc': 'unavailable'})
    hass.data['_log'].clear()
    await K.genoptag(hass)
    await hass.async_block_till_done()
    skrevet = [x for x in hass.data['_log'] if x[0] in ('number', 'valg') or (x[0] == 'switch' and x[2] in (*INV, 'switch.wattlas_solsalg'))]
    assert st(OV) == 'off' and st(NP.BRUGERENS) == 'unknown' and not skrevet and st(flag(True, 'emhass_opstartsfejl')) == 'on', \
        (st(OV), st(NP.BRUGERENS), skrevet)
    # 3b) start alene (fx tjenesten) uden hukommelse: husker også selv – og overtager ikke, når en værdi ikke kan læses
    await K.start(hass)
    assert st(OV) == 'off' and st(NP.BRUGERENS) == 'unknown'
    # 4) har Wattlas allerede overtaget (fra før 1.1.9, intet husket): som før – selvforbrugets værdier og solsalget til
    await klar()
    S(OV, 'on'); S('switch.emhass_styring_aktiv', 'off')
    await K.kald(hass, 'emhass_selvforbrug')
    await hass.async_block_till_done()
    assert st('number.wattlas_program_1_soc') == '15.0' and st('switch.wattlas_solsalg') == 'on', (st('number.wattlas_program_1_soc'), st('switch.wattlas_solsalg'))
    await hass.async_stop(force=True)
    print('1.1.9: dine egne værdier huskes ved overtagelsen og sættes tilbage (Deye): OK')


async def skygge_uden_kanal():
    """1.1.6 (Growatt uden VPP i skygge): styrekanalen og inverterens programmer er ikke klar, men skygge er slået til – opstarten bliver klar,
    planen bestilles og genberegnes, og intet skrives til inverteren. Uden skygge kræves styrekanalen stadig (ingen plan, ingen overtagelse)."""
    from custom_components.wattlas import drift as DR, maalinger as M
    hass = await opsaet(True)
    log, beskeder = hass.data['_log'], []

    async def pn(call):
        beskeder.append(call.data.get('message'))
    hass.services.async_register('persistent_notification', 'create', pn)
    klar = lambda: hass.states.get(flag(True, 'emhass_opstart_klar')).state  # noqa: E731
    skriv = lambda: [x for x in log if x[0] in ('switch', 'number')]  # noqa: E731

    async def koer(skygge, brugbar):
        t = {'binary_sensor.wattlas_konfigureret': 'on', 'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_skygge': skygge,
             'switch.wattlas_solsalg': 'on', 'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_styrekanal_ok': 'off',
             'binary_sensor.emhass_plan_brugbar': brugbar, 'binary_sensor.wattlas_storm': 'off', 'binary_sensor.wattlas_tidsprogram_aktiv': 'off',
             'sensor.emhass_planvalg': 'EMHASS', 'number.wattlas_reserve': '15', 'sensor.emhass_ui_afladegraense_w': '0',
             'sensor.emhass_ui_plan_afladegraense_w': '0', 'switch.wattlas_netladning': 'off', **{e: 'unavailable' for e in INV[1:]},
             **{e: 'unknown' for e in PROG}}
        await saet(hass, True, t, {n: 'off' for n in FLAG}, True)
        beskeder.clear()
        await K.genoptag(hass)
        for _ in range(5):
            await hass.async_block_till_done()
            await asyncio.sleep(0.05)
    # 1) skygge, en brugbar plan: opstarten klar, reguleringen og planen kører – intet skrevet, ingen opstartsfejl, ikke overtaget
    await koer('on', 'on')
    assert klar() == 'on' and ('reguler',) in log and ('planlaeg',) in log and not skriv() and not beskeder, (klar(), log, beskeder)
    assert hass.states.get(flag(True, 'emhass_har_overtaget')).state == 'off'
    log.clear()
    await DR.genberegn(hass)  # … og planen genberegnes hvert 5. min
    assert ('planlaeg',) in log and not skriv(), log
    # 2) skygge, ingen plan endnu: planen bestilles; uden brugbar plan en opstartsfejl, der siger, at intet er skrevet
    await koer('on', 'off')
    assert (('planlaeg',) in log and not skriv() and klar() == 'off' and beskeder[0] == K.OPSTARTSFEJL[2]
            and not any('forsøgt' in x for x in beskeder)), (log, klar(), beskeder)
    # 3) uden skygge: styrekanalen kræves stadig – ingen plan, ingen overtagelse, den gamle besked
    await koer('off', 'on')
    assert ('planlaeg',) not in log and ('reguler',) not in log and klar() == 'off' and beskeder[0] == K.OPSTARTSFEJL[1], (log, klar(), beskeder)
    # 3b) skygge, men Wattlas har stadig overtaget (skiftet til skygge, inverteren ikke givet tilbage): start går ikke videre uden styrekanal
    S = hass.states.async_set
    S('binary_sensor.emhass_plan_brugbar', 'on'); S(flag(True, 'emhass_har_overtaget'), 'on')
    S('switch.wattlas_skygge', 'unavailable'); S('switch.wattlas_skygge', 'on')  # (via unavailable: skygge-skiftet udløses ikke)
    await hass.async_block_till_done()
    assert hass.states.get('switch.emhass_styring_aktiv').state == 'on'
    log.clear()
    await K.kald(hass, 'emhass_start')
    assert ('reguler',) not in log and ('planlaeg',) not in log, ('har overtaget i skygge: styrekanalen kræves', log)
    # 3c) skygge efter en genstart: målingerne bliver friske undervejs – genoptagelsen venter på dem (som på programmerne) og bliver klar
    for n in FLAG:
        S(flag(True, n), 'off')
    S('binary_sensor.emhass_ui_data_frisk', 'off')
    hass.loop.call_later(0.3, lambda: S('binary_sensor.emhass_ui_data_frisk', 'on'))
    await K.genoptag(hass)
    for _ in range(5):
        await hass.async_block_till_done()
        await asyncio.sleep(0.05)
    assert klar() == 'on', ('skygge: venter på friske målinger', klar(), log)
    # 3d) den var gået i fejl ved opstarten: når den er klar igen, er fejlen væk – og den er væk, før beskeden sendes
    S(flag(True, 'emhass_opstartsfejl'), 'on'); S(flag(True, 'emhass_opstart_klar'), 'off')
    set_, gemt = [], K._besked

    async def besked(_h, titel, *_a):
        set_.append((titel, hass.states.get(flag(True, 'emhass_opstartsfejl')).state))
    K._besked = besked
    await K.genoptag(hass)
    K._besked = gemt
    assert klar() == 'on' and hass.states.get(flag(True, 'emhass_opstartsfejl')).state == 'off' and set_ == [('EMHASS er genoptaget', 'off')], (klar(), set_)
    # 4) Overvågningens forklaring i skygge siger ikke "netopladning forsøgt stoppet"
    mappe, M._mappe = M._mappe, lambda h: 'growatt'
    try:
        from custom_components.wattlas.strompris import Laeser
        S = hass.states.async_set
        S('switch.wattlas_skygge', 'on'); S(flag(True, 'emhass_har_overtaget'), 'off')
        f = M.styrekanalfejl(Laeser(hass))[1]['forklaring']
        assert 'forsøgt stoppet' not in f and 'Skygge' in f and 'VPP' in f and 'når Wattlas skal styre' in f, f
        S('switch.wattlas_skygge', 'off')
        assert 'forsøgt stoppet' in M.styrekanalfejl(Laeser(hass))[1]['forklaring']
    finally:
        M._mappe = mappe
    await hass.async_stop(force=True)
    print('Skygge uden styrekanal: planen laves og genberegnes, intet skrives; uden skygge kræves styrekanalen: OK')


async def deaktiveret():
    """Audit 3/12 B5: er Wattlas deaktiveret, starter hovedafbryderens "til" intet (ingen overtagelse uden nødstop efter næste genstart) –
    "fra" og oprydningens genforsøg hvert minut virker stadig. Aktiveret igen: "til" virker."""
    hass = await ny_hass()
    tider, hoved, ryd = [], [], []
    ur = K.async_track_time_change, K.hovedafbryder, K.oprydning

    async def h(_h, til):
        hoved.append(til)

    async def o(_h):
        ryd.append(1)
    async def sw(call):
        hass.states.async_set(call.data['entity_id'][0], 'on' if call.service == 'turn_on' else 'off')
    for tj in ('turn_on', 'turn_off'):
        hass.services.async_register('switch', tj, sw)
    K.async_track_time_change = lambda h_, f, **k: (tider.append(f), lambda: None)[1]
    K.hovedafbryder, K.oprydning = h, o
    try:
        hass.states.async_set(K.STYRING, 'off')
        K.opret(hass); await hass.async_block_till_done()
        assert len(tider) == 1 and ryd == [1], (tider, ryd)  # (oprydningen ved start)
        hass.data[K.DEAKTIVERET] = True
        hass.states.async_set(K.STYRING, 'on'); await hass.async_block_till_done()
        # "til" sættes tilbage på "fra" (ellers stoppede oprydningen, og kanalernes styring tog inverteren) – og det "fra" virker
        assert hass.states.get(K.STYRING).state == 'off' and hoved == [False], ('deaktiveret: kun "fra"', hass.states.get(K.STYRING), hoved)
        tider[0](); await hass.async_block_till_done()
        assert ryd == [1, 1], ('deaktiveret: oprydningen hvert minut virker', ryd)
        del hass.data[K.DEAKTIVERET]
        hass.states.async_set(K.STYRING, 'on'); await hass.async_block_till_done()
        assert hoved == [False, True], ('aktiveret: "til" virker igen', hoved)
    finally:
        K.async_track_time_change, K.hovedafbryder, K.oprydning = ur
    await hass.async_stop(force=True)
    print('Deaktiveret: styringen slås ikke til, "fra" og oprydningen virker: OK')


async def main(runder):
    print('driftsflag som YAML:', drift_som_yaml())
    await egne_119()
    await deaktiveret()
    await skygge_uden_kanal()
    await tilbage()
    await vindue()
    await spaerre(1500)
    A, B = await opsaet(False), await opsaet(True)
    rnd = random.Random(8)
    tael = {}
    for r in range(runder):
        t, flagg, svarer = tilstand(rnd)
        h = rnd.choice(HANDLINGER)
        if t['switch.wattlas_skygge'] == 'on' or h == 'skygge':
            # 1.1.6 bevidst forskel: i skygge kræver Python hverken styrekanalen eller inverterens programmer (YAML'en gjorde) – her er de klar,
            # så resten sammenlignes som før; selve forskellen prøves i skygge_uden_kanal()
            t |= {'binary_sensor.emhass_styrekanal_ok': 'on', 'binary_sensor.wattlas_tidsprogram_aktiv': 'on'}
            t |= {e: '15' for e in PROG if t[e] in ('unknown', 'unavailable')} | {e: 'off' for e in INV if t[e] in ('unknown', 'unavailable')}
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
