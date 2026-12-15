# 1.1.10: inverterens integration læser langsomt og lægger en ældre læsning oven på en frisk skrivning (live 13/12, Deye via Solarman: HA viste i 5 min
# "til", mens inverteren stod på fra – og omvendt). De rigtige mellemled og kontrol.py mod en falsk inverter, hvis visning (HA) og virkelighed (fk)
# er hver sin: stop og tilbagelevering når inverteren, Wattlas' egne tal huskes aldrig som dine, og der skrives kun én gang ekstra.
# Kør: python tests/test_forsinket.py
import asyncio, logging
from datetime import timedelta
import test_kontrol_py as T
from custom_components.wattlas import reguler as R, drift, kontrol as K, mellemled as M, mellemled_entitet as ME, noedstop_plan as NP
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import EntityPlatform

OV, NET, P3 = 'switch.emhass_har_overtaget', 'switch.wattlas_netladning', 'switch.emhass_netladning_p3'
DATA = {'kanal': 'deye', 'prefix': 'min_inverter'}
SPEC = M.spec(DATA)
EGNE = {**{f'emhass_netladning_p{i}': 'Disabled' for i in range(1, 7)}, 'wattlas_netladning': 'off', 'wattlas_solsalg': 'off', 'wattlas_netladestroem': 120.0,
        **{f'wattlas_program_{i}_soc': 40.0 for i in range(1, 7)}, **{f'wattlas_program_{i}_power': 5000.0 for i in range(1, 7)}}


class Inverter:
    """fk = det, inverteren står på; HA's tilstand = det, der vises. frys: visningen følger ikke skrivningerne. fejl: kald til disse fejler."""
    async def op(self):
        self.hass = hass = await T.opsaet(True)
        self.log, self.frys, self.fejl = [], False, set()
        hass.data['wattlas_opsaetning'] = DATA
        ME.kanal_data = lambda h: DATA
        for e in (*T.INV, *T.PROG, 'switch.wattlas_solsalg', 'number.wattlas_netladestroem'):
            hass.states.async_remove(e)
        S = hass.states.async_set
        self.fk = {}
        for u, v in EGNE.items():
            self.fk[SPEC[u]['e']] = v
            S(SPEC[u]['e'], str(v), {'min': 0, 'max': 20000, 'step': 1} if SPEC[u]['art'] == 'tal' else {})
        self.ent = {}
        for dm in ('switch', 'number'):
            p = EntityPlatform(hass=hass, logger=logging.getLogger('t'), domain=dm, platform_name='wattlas', platform=None,
                               scan_interval=timedelta(seconds=30), entity_namespace=None)
            await p.async_add_entities(ME.lav(hass, dm))
            self.ent |= p.entities

        async def kald(call):
            es = call.data['entity_id']
            for e in [es] if isinstance(es, str) else es:
                if (m := self.ent.get(e)) is not None:
                    await (m.async_set_native_value(float(call.data['value'])) if call.domain == 'number' else m.async_turn_on()
                           if call.service == 'turn_on' else m.async_turn_off())
                    continue
                v = {'turn_on': 'on', 'turn_off': 'off'}.get(call.service, call.data.get('option', call.data.get('value')))
                if e in self.fk:
                    if e in self.fejl:
                        raise HomeAssistantError('inverteren svarer ikke')
                    self.log.append((e, v)); self.fk[e] = v
                    if self.frys:
                        continue
                S(e, str(v), hass.states.get(e).attributes if hass.states.get(e) else {})
        for d, s in (('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value'), ('select', 'select_option'), ('text', 'set_value')):
            hass.services.async_register(d, s, kald)
        for e, v in {'binary_sensor.wattlas_konfigureret': 'on', 'switch.emhass_styring_aktiv': 'on', 'switch.wattlas_skygge': 'off', OV: 'off',
                     'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.emhass_styrekanal_ok': 'on', 'binary_sensor.emhass_plan_brugbar': 'on',
                     'binary_sensor.wattlas_storm': 'off', 'binary_sensor.wattlas_tidsprogram_aktiv': 'on', 'number.wattlas_reserve': '15',
                     'sensor.emhass_ui_afladegraense_w': '17000', 'sensor.emhass_ui_plan_afladegraense_w': '17000', NP.BRUGERENS: 'unknown'}.items():
            S(e, v)
        await hass.async_block_till_done()
        return self

    def st(self, e):
        return self.hass.states.get(e).state

    def vis(self, **u):  # (en læsning lander: HA viser dette – inverteren er uændret)
        for k, v in u.items():
            e = SPEC[k]['e']; self.hass.states.async_set(e, str(v), self.hass.states.get(e).attributes)

    def aeld(self, sek):  # (tiden går: ordrerne bliver ældre)
        o = self.hass.data.get('wattlas_ordrer', {})
        for e, (v, foer, t) in list(o.items()):
            o[e] = (v, foer, t - sek)

    def faktisk(self):
        return {u: self.fk[SPEC[u]['e']] for u in EGNE}

    async def til(self):
        self.hass.states.async_set('switch.emhass_styring_aktiv', 'on')
        await K.genoptag(self.hass); await self.hass.async_block_till_done()
        assert self.st(OV) == 'on', 'overtaget'

    async def lad(self):  # Wattlas lader i program 3 med sine egne tal
        for u in EGNE:
            if u.startswith('wattlas_program_'):
                await K.skriv_tal(self.hass, f'number.{u}', 100 if u.endswith('soc') else 17000)
        await K.skriv_tal(self.hass, 'number.wattlas_netladestroem', 300)
        await self.hass.services.async_call('switch', 'turn_on', {'entity_id': [NET, P3, 'switch.wattlas_solsalg']}, blocking=True)
        await self.hass.async_block_till_done()
        assert self.faktisk()['wattlas_netladning'] == 'on' and self.faktisk()['emhass_netladning_p3'] == 'Grid'

    async def fra(self):
        self.hass.states.async_set('switch.emhass_styring_aktiv', 'off')
        await K.hovedafbryder(self.hass, False); await self.hass.async_block_till_done()


async def tilbagelevering(led, uden_husket):
    x = await Inverter().op()
    await x.til(); await x.lad()
    if uden_husket:  # (overtaget af en version før 1.1.9: intet husket – "givet tilbage" er så kun netladningen)
        x.hass.states.async_set(NP.BRUGERENS, '')
    # læsningen fra før Wattlas tændte lander: HA viser DINE værdier, inverteren lader med 300 A
    x.vis(**{u: v for u, v in EGNE.items()})
    await x.hass.async_block_till_done()
    assert x.st(NET) == 'off' and x.faktisk()['wattlas_netladning'] == 'on'
    # et led svarer ikke: visningen "fra" er ikke et bevis – "har overtaget" bliver, og oprydningen prøver igen
    x.fejl = {SPEC[led]['e']}
    await x.fra()
    assert x.st(OV) == 'on' and (uden_husket or NP.brugerens(x.st(NP.BRUGERENS))), 'givet tilbage på en forældet visning, selv om kaldet fejlede'
    x.fejl = set()
    await K.oprydning(x.hass); await x.hass.async_block_till_done()
    if uden_husket:
        assert x.st(OV) == 'off' and x.faktisk()['wattlas_netladning'] == 'off' and x.faktisk()['emhass_netladning_p3'] == 'Disabled', x.faktisk()
        await x.hass.async_stop(force=True)
        return
    assert x.faktisk() == EGNE, ('inverteren står ikke, som du havde den', {u: v for u, v in x.faktisk().items() if v != EGNE[u]})
    assert x.st(OV) == 'off' and x.st(NP.BRUGERENS) in ('', 'unknown')
    await x.hass.async_stop(force=True)


async def husket():
    for navn, vent, aendret, forvent in (('straks', 0, {}, {}), ('du ændrede selv et tal imens', 0, {'wattlas_program_2_soc': 25.0}, {'wattlas_program_2_soc': 25.0})):
        x = await Inverter().op()
        x.fk[SPEC['emhass_netladning_p4']['e']] = 'Gen'; x.vis(emhass_netladning_p4='Gen')  # (Deyes eget ladevalg med generator)
        await x.til()
        dine = x.st(NP.BRUGERENS)
        await x.lad()
        await x.hass.services.async_call('switch', 'turn_off', {'entity_id': ['switch.emhass_netladning_p4']}, blocking=True)
        gammel = x.faktisk()
        await x.fra()
        assert x.st(OV) == 'off' and x.faktisk() == {**EGNE, 'emhass_netladning_p4': 'Gen'}, x.faktisk()
        x.vis(**{**gammel, **aendret}); await x.hass.async_block_till_done()  # en ældre læsning: Wattlas' tal vises igen
        await x.til()
        assert x.faktisk()['emhass_netladning_p4'] == 'Gen', 'ladevalget med generator er ikke netladning: det røres ikke ved overtagelsen'
        b, d = NP.brugerens(x.st(NP.BRUGERENS)), NP.brugerens(dine)
        assert b == {**d, **forvent}, (navn, {k: (b[k], d[k]) for k in d if b[k] != d[k]})
        await x.hass.async_stop(force=True)
    # efter FORSINKET_S gælder visningen (inverteren er læst igen)
    x = await Inverter().op()
    await x.til(); await x.lad(); gammel = x.faktisk(); await x.fra()
    x.vis(**gammel); x.aeld(ME.FORSINKET_S + 1); await x.hass.async_block_till_done()
    await x.til()
    assert NP.brugerens(x.st(NP.BRUGERENS))['wattlas_netladestroem'] == 300.0, 'efter 10 min er det, HA viser, dit'
    await x.hass.async_stop(force=True)


async def dine_aendringer():
    """Fra → til inden for 10 min, hvor du selv har ændret inverteren imens (visningen skifter senere end den ældre læsning ville): det er dit."""
    for navn, start, aendr, vent, forvent in (
            ('du slår din egen netladning fra', {'wattlas_netladning': 'on', 'emhass_netladning_p1': 'Grid'}, {'wattlas_netladning': 'off', 'emhass_netladning_p1': 'Disabled'}, 180,
             {'wattlas_netladning': 'off', 'emhass_netladning_p1': 'off'}),
            ('… med det samme: i tvivl = fra', {'wattlas_netladning': 'on', 'emhass_netladning_p1': 'Grid'}, {'wattlas_netladning': 'off', 'emhass_netladning_p1': 'Disabled'}, 0,
             {'wattlas_netladning': 'off', 'emhass_netladning_p1': 'off'}),
            ('du tænder selv', {}, {'wattlas_netladning': 'on', 'wattlas_solsalg': 'on', 'wattlas_netladestroem': 300.0}, 180,
             {'wattlas_netladning': 'on', 'wattlas_solsalg': 'on', 'wattlas_netladestroem': 300.0}),
            # Wattlas lader i det program, hvor du har et ladevalg med generator: tilbageleveringen sender to ordrer (fra, så dit valg)
            ('ældre læsning: Grid i dit generatorprogram', {'emhass_netladning_p3': 'Gen'}, {'emhass_netladning_p3': 'Grid'}, 0, {'emhass_netladning_p3': 'Gen'})):
        x = await Inverter().op()
        for u, v in start.items():
            x.fk[SPEC[u]['e']] = v
        x.vis(**start); await x.hass.async_block_till_done()
        await x.til(); await x.lad(); await x.fra()
        assert x.st(OV) == 'off' and x.faktisk() == {**EGNE, **start}, (navn, x.faktisk())
        x.aeld(vent); x.vis(**aendr); await x.hass.async_block_till_done()
        await x.til()
        b = NP.brugerens(x.st(NP.BRUGERENS))
        assert {k: b[k] for k in forvent} == forvent, (navn, {k: b[k] for k in forvent})
        await x.hass.async_stop(force=True)


async def slid():
    """Ét ekstra kald pr. led, uanset hvor længe visningen hænger (20 runder á 30 s) – ikke ét pr. runde."""
    x = await Inverter().op()
    await x.til(); await x.lad()
    x.vis(wattlas_netladning='off', emhass_netladning_p3='Disabled'); x.frys = True; x.log.clear()
    for _ in range(20):
        await K.netopladning_fra(x.hass); x.aeld(25)  # (20 runder inden for FORSINKET_S)
    assert sorted(x.log) == sorted([(SPEC['wattlas_netladning']['e'], 'off'), (SPEC['emhass_netladning_p3']['e'], 'Disabled')]), x.log
    # den anden vej (live 13/12 02:45): HA viser "til", men Wattlas' seneste ordre var "fra"
    x.vis(wattlas_netladning='on', emhass_netladning_p3='Grid'); x.log.clear()
    for _ in range(20):
        await x.hass.services.async_call('switch', 'turn_on', {'entity_id': [NET, P3]}, blocking=True); x.aeld(25)
    assert sorted(x.log) == sorted([(SPEC['wattlas_netladning']['e'], 'on'), (SPEC['emhass_netladning_p3']['e'], 'Grid')]), x.log
    # en ordre, der fejlede, kan være nået frem: så er visningen heller ikke et bevis
    e = SPEC['wattlas_netladning']['e']
    await x.hass.services.async_call('switch', 'turn_off', {'entity_id': [NET]}, blocking=True)
    x.vis(wattlas_netladning='off'); x.fejl = {e}
    try:
        await x.hass.services.async_call('switch', 'turn_on', {'entity_id': [NET]}, blocking=True)
        raise AssertionError('kaldet skulle fejle')
    except HomeAssistantError:
        pass
    x.fejl = set(); x.fk[e] = 'on'; x.log.clear()
    await K.netopladning_fra(x.hass)
    assert (e, 'off') in x.log and x.fk[e] == 'off', x.log
    # tal: HA viser 10 A, seneste ordre var 300 A
    await x.hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_netladestroem', 'value': 300}, blocking=True)
    x.vis(wattlas_netladestroem=10); x.log.clear()
    for _ in range(20):
        await K.skriv_tal(x.hass, 'number.wattlas_netladestroem', 10); x.aeld(25)
    assert x.log == [(SPEC['wattlas_netladestroem']['e'], 10.0)], x.log
    # uden en frisk ordre er visningen nok (efter 10 min): intet skrives
    await x.hass.services.async_call('switch', 'turn_on', {'entity_id': [NET, P3]}, blocking=True)
    await x.hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_netladestroem', 'value': 300}, blocking=True)
    x.aeld(601); x.log.clear(); x.vis(wattlas_netladning='off', emhass_netladning_p3='Disabled')
    await K.netopladning_fra(x.hass); await K.skriv_tal(x.hass, 'number.wattlas_netladestroem', 10)
    assert x.log == [], x.log
    await x.hass.async_stop(force=True)


async def reguleringen():
    """Reguleringens egen runde: skifter perioden, slukkes det gamle programs netladning, også når HA viser "fra"; ladestrømmen skrives ned, også når
    HA viser den lave; og en ladestrøm over inverterens maks (skrives ikke) holder ikke netladningen ude."""
    x = await Inverter().op()
    await x.til(); await x.lad()
    for e in ('switch.emhass_plan_gyldig', 'number.emhass_plan_batteri_w', 'number.emhass_plan_net_w', 'number.emhass_plan_soc'):
        x.hass.states.async_set(e, '0' if e.startswith('number') else 'off')
    x.vis(emhass_netladning_p3='Disabled', wattlas_netladestroem=40); await x.hass.async_block_till_done()
    v = {'drift_ok': True, 'p_batt': -3000, 'p_net': 3000, 'maal': 80, 'periode': 4, 'soc': 50, 'netladning': True, 'ladeamp': 40}
    x.hass.states.async_set('sensor.emhass_ui_afladegraense_w', '17000')
    assert await R.koer(x.hass, v) is None
    f = x.faktisk()
    assert (f['emhass_netladning_p3'], f['emhass_netladning_p4'], f['wattlas_netladning'], f['wattlas_netladestroem']) == ('Disabled', 'Grid', 'on', 40.0), f
    n = len(x.log)
    for _ in range(20):
        assert await R.koer(x.hass, v) is None
    assert len(x.log) == n, ('20 ens runder skriver intet', x.log[n:])
    e = SPEC['wattlas_netladestroem']['e']
    x.hass.states.async_set(e, x.st(e), {'min': 0, 'max': 100, 'step': 1}); await x.hass.async_block_till_done()
    await x.hass.services.async_call('switch', 'turn_off', {'entity_id': [NET]}, blocking=True)
    assert await R.koer(x.hass, {**v, 'ladeamp': 300}) is None and x.faktisk()['wattlas_netladning'] == 'on' and x.fk[e] == 40, x.fk[e]
    await x.hass.async_stop(force=True)


async def stubben():
    """Nødstoppets plan (stubben, uden kernens hukommelse): "fra" sendes første gang, også når HA viser "fra" – men aldrig over dit ladevalg med
    generator; anden gang kun efter visningen."""
    from homeassistant.helpers.template import Template
    x = await Inverter().op()
    x.vis(emhass_netladning_p4='Gen', emhass_netladning_p5='unavailable')
    x.vis(wattlas_program_1_soc=15)  # (HA viser allerede reserven)
    plan = {k[2]['entity_id']: k for k in NP.lav(x.hass, 'deye_solarman', M.for_opsaetning(DATA))['inverter'] if len(k) == 5}
    r = {u: tuple(Template(plan[SPEC[u]['e']][i], x.hass).async_render() for i in (4, 3)) for u in NP.NETLADNING}
    assert r == {u: (False, False) if u.endswith('p4') else (True, True) if u.endswith('p5') else (True, False) for u in NP.NETLADNING}, r
    e = SPEC['wattlas_program_1_soc']['e']
    assert [Template(plan[e][i], x.hass).async_render() for i in (4, 3)] == [True, False], 'et tal sendes også første gang'
    await x.hass.async_stop(force=True)


async def tal_er_ikke_bevis():
    x = await Inverter().op()
    await x.til()
    b = NP.brugerens(x.st(NP.BRUGERENS))
    assert K._som_husket(x.hass, b)
    await K.skriv_tal(x.hass, 'number.wattlas_program_2_power', 17000)
    x.vis(wattlas_program_2_power=5000); await x.hass.async_block_till_done()
    assert not K._som_husket(x.hass, b), 'et tal fra før Wattlas\' skrivning er ikke et bevis for, at inverteren er givet tilbage'
    await x.hass.async_stop(force=True)


async def solsalg():
    """Solsalget slået fra ved negativ pris, men HA viser igen "til": ny pris = der skrives; og "fra" bekræftes ikke af en ældre læsning."""
    x = await Inverter().op()
    await x.til()
    S = x.hass.states.async_set
    S('switch.emhass_opstart_klar', 'on'); S('sensor.emhass_ui_salgspris', '0.5')
    x.hass.services.async_register('system_log', 'write', T_tom)
    await x.hass.services.async_call('switch', 'turn_off', {'entity_id': ['switch.wattlas_solsalg']}, blocking=True)
    x.vis(wattlas_solsalg='on'); await x.hass.async_block_till_done()
    await drift.solsalg(x.hass)
    assert x.faktisk()['wattlas_solsalg'] == 'on', 'solsalget blev stående på fra'
    # uden husket (som før 1.1.9): selvforbruget, når styringen er slået fra, tænder solsalget – også mod en ældre læsning
    await x.hass.services.async_call('switch', 'turn_off', {'entity_id': ['switch.wattlas_solsalg']}, blocking=True)
    x.vis(wattlas_solsalg='on'); S(NP.BRUGERENS, ''); S('switch.emhass_styring_aktiv', 'off'); await x.hass.async_block_till_done()
    await K.selvforbrug(x.hass)
    assert x.faktisk()['wattlas_solsalg'] == 'on', 'selvforbruget tændte ikke solsalget'
    await x.hass.async_stop(force=True)


async def T_tom(_call):
    pass


for led, uden in (('emhass_netladning_p3', False), ('emhass_netladning_p3', True), ('wattlas_program_2_soc', False)):
    asyncio.run(tilbagelevering(led, uden))
print('Tilbagelevering mod en forældet "fra": inverteren står, som du havde den, og et fejlet kald er ikke et bevis: OK')
asyncio.run(tal_er_ikke_bevis())
asyncio.run(husket())
print('Fra → til inden for et læseinterval: dine værdier huskes (også ladevalget med generator og det, du selv ændrede), ikke Wattlas\': OK')
asyncio.run(dine_aendringer())
print('Det, du selv slår til eller fra imens, huskes; i tvivl huskes netladningen som fra; dit generatorvalg også i ladeprogrammet: OK')
asyncio.run(slid())
print('Hængende visning i 20 runder: ét ekstra kald pr. led, og ingen uden en frisk ordre: OK')
asyncio.run(reguleringen())
print('Reguleringen: periodeskift og lavere ladestrøm når inverteren mod en ældre læsning; ens runder skriver intet: OK')
asyncio.run(stubben())
print('Nødstoppets plan: "fra" sendes første gang uanset visningen, dit ladevalg med generator røres ikke: OK')
asyncio.run(solsalg())
print('Solsalget: en ældre læsning holder det ikke slukket: OK')
