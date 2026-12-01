# Omskrivningen fase 8: varmt vand i Python (varmtvand.trin) = automationen wattlas_varmtvand fra før flytningen
# (tests/tvilling/wattlas_varmtvand.yaml). Samme tilfældige tilstande (beholder, boost, hukommelse med alder, priser, net, faser) køres gennem
# begge, med en beholder, der svarer eller ej; hvert kald til beholderen og hukommelsen bagefter skal være ens. Kør: python tests/test_varmtvand_py.py
import asyncio, random
import yaml
from tvillingtest import REPO, ny_hass
import indstillinger
from custom_components.wattlas import varmtvand as VV
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
FIL = yaml.load((REPO / 'tests/tvilling/wattlas_varmtvand.yaml').read_text(encoding='utf-8'), L_)
UDSTYR = ('water_heater.vv', 'number.vv', 'select.vp', 'switch.ep', 'button.vp')
BOOST, OPT = 'One-time in­crease', ['Off', 'One-time in­crease', '3 hr']
# hukommelsen: før (input_*) og nu (integrationens egne)
HUK = {'gemt': ('input_number.wattlas_varmtvand_brugerens', VV.GEMT), 'sat': ('input_number.wattlas_varmtvand_sat', VV.SAT),
       'foer': ('input_text.wattlas_varmtvand_foer', VV.FOER), 'slut': ('input_datetime.wattlas_varmtvand_boost_slut', VV.SLUT)}


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    await indstillinger.opret(hass)
    for dom in ('input_number', 'input_text', 'input_datetime'):
        assert await async_setup_component(hass, dom, {dom: FIL[dom]}), dom
    # (tidsudløserne ud: testen udløser selv automationen)
    aut = [{k: v for k, v in a.items() if k != 'triggers'} | {'triggers': [{'trigger': 'event', 'event_type': 'wattlas_test_aldrig'}]} for a in FIL['automation']]
    assert await async_setup_component(hass, 'automation', {'automation': aut})
    await hass.async_block_till_done()
    aid = next(e for e in hass.states.async_entity_ids('automation') if hass.states.get(e).attributes.get('id') == 'wattlas_varmtvand')
    kald, svarer = [], [True]

    @callback
    def spy(ev):
        d = ev.data
        e = d['service_data'].get('entity_id'); e = e[0] if isinstance(e, list) else e
        if e in UDSTYR:
            sd = d['service_data']
            kald.append((d['domain'], d['service'], e, sd.get('temperature', sd.get('value', sd.get('option')))))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)

    def udstyr(call):  # beholderen viser kaldet med det samme – eller aldrig (svarer ikke)
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        s = hass.states.get(e)
        if not svarer[0] or s is None:
            return
        if call.domain == 'water_heater':
            S(e, s.state, {**s.attributes, 'temperature': call.data['temperature']})
        elif call.service in ('turn_on', 'turn_off'):
            S(e, call.service[5:], s.attributes)
        elif call.service != 'press':
            S(e, str(call.data.get('value', call.data.get('option'))), s.attributes)
    hass.services.async_register('water_heater', 'set_temperature', udstyr)
    hass.services.async_register('button', 'press', udstyr)
    for dom, tj in (('number', 'set_value'), ('select', 'select_option'), ('switch', 'turn_on'), ('switch', 'turn_off')):
        hass.services.async_register(dom, tj, indstillinger.omslut(hass, udstyr))

    rnd = random.Random(53)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens, udfald = 0, {'hæv': 0, 'tilbage': 0, 'brugerens': 0, 'boost': 0, 'stop': 0, 'færdig': 0, 'venter': 0, 'intet': 0}
    for runde in range(2000):
        nu[0] = ur().replace(microsecond=0)
        t = nu[0].timestamp()
        tilstand = []  # (entity_id, tilstand, egenskaber, sekunder siden ændring)

        def sat(e, v, siden=0, attr=None):
            tilstand.append((e, str(v), attr or {}, siden))
        ent = vaelg(*UDSTYR, *UDSTYR, 'sensor.x', 'unknown')
        sat('text.wattlas_varmtvand_entitet', ent)
        sat('text.wattlas_varmtvand_boost', vaelg(BOOST, BOOST, 'One-time increase', 'unknown'))
        sat('switch.wattlas_varmtvand', vaelg('on', 'on', 'off'))
        sat('number.wattlas_varmtvand_ekstra', vaelg('10.0', '5.0', '0.0'))
        sat('water_heater.vv', vaelg('eco', 'eco', 'unavailable'), 0, {k: v for k, v in (('temperature', vaelg(50, 58, 64.8, 65, 0, None)),
                                                                                         ('max_temp', vaelg(65, 80, None))) if v is not None})
        sat('number.vv', vaelg('50.0', '70', '0', 'x', 'unavailable'), 0, {'max': vaelg(100, 60, None), 'min': 0})
        sat('select.vp', vaelg(*OPT, 'unavailable', 'unknown'), 0, {'options': vaelg(OPT, OPT, None)})
        sat('switch.ep', vaelg('on', 'off', 'off', 'unavailable', 'unknown'))
        sat('button.vp', vaelg('unknown', '2026-12-01T10:00:00+00:00', 'unavailable'))
        gemt = vaelg(0, 0, 50, 58, 70)
        siden = vaelg(100, 700, 2000)
        foer = vaelg('', '', 'Off', 'off', 'tryk', '3 hr', '1.50')
        slut = t - vaelg(100, 1000, 2000, 11000, 99999, -5000)
        sat2 = vaelg(0, 60, 65, 75)
        for e, v in (('sensor.wattlas_prisniveau', vaelg('billig', 'billig', 'normal', 'dyr')), ('binary_sensor.emhass_ui_datafejl', vaelg('off', 'off', 'on')),
                     ('switch.emhass_styring_aktiv', vaelg('on', 'on', 'off')), ('input_boolean.emhass_har_overtaget', vaelg('on', 'on', 'off')),
                     ('sensor.emhass_m_grid_out_total_power', vaelg(500, -2000, 12000, 'x')), ('number.wattlas_import_graense_w', vaelg(0, 11000)),
                     ('number.wattlas_fase_graense_a', vaelg(0, 20, 20))):
            sat(e, v)
        for i in (1, 2, 3):
            sat(f'sensor.emhass_m_external_ct_w_l{i}', vaelg(500, 500, 5000, 'x')); sat(f'sensor.emhass_m_grid_current_v_l{i}', vaelg(230, 'unknown'))
        svarer[0] = rnd.random() < .7
        if rnd.random() < .3:  # alt klar til at hæve/starte (så de veje prøves – også tæt på grænserne)
            god = {'switch.wattlas_varmtvand': 'on', 'switch.emhass_styring_aktiv': 'on', 'input_boolean.emhass_har_overtaget': 'on',
                   'binary_sensor.emhass_ui_datafejl': 'off', 'sensor.wattlas_prisniveau': vaelg('billig', 'normal'), 'text.wattlas_varmtvand_boost': BOOST,
                   'sensor.emhass_m_grid_out_total_power': vaelg('500', '-1600', '10900'), 'number.wattlas_import_graense_w': vaelg('0', '11000'),
                   'number.wattlas_varmtvand_ekstra': '10.0', 'number.vv': vaelg('50.0', '64.7'), 'select.vp': 'Off', 'switch.ep': 'off'}
            tilstand = [(e, god.get(e, v), {'temperature': vaelg(50, 64.5), 'max_temp': 65} if e == 'water_heater.vv' else
                         {'options': OPT} if e == 'select.vp' else a, s) for e, v, a, s in tilstand]
            tilstand = [(e, 'eco' if e == 'water_heater.vv' else v, a, s) for e, v, a, s in tilstand]
            gemt, siden, foer, slut = 0, vaelg(700, 500), '', t - vaelg(99999, 10900, 700, 500)

        def gendan(vej):  # (fjernes først: en uændret tilstand ville ellers beholde sin gamle "senest ændret")
            for e, v, a, s in tilstand:
                hass.states.async_remove(e)
                S(e, v, a, timestamp=t - s)
            g, sa, fo, sl = (x[0 if vej == 'yaml' else 1] for x in HUK.values())
            attr = {e: dict(hass.states.get(e).attributes) for e in (g, sa, fo, sl)}
            for e in (g, sa, fo, sl):
                hass.states.async_remove(e)
            S(g, str(float(gemt)), attr[g], timestamp=t - siden)
            S(sa, str(float(sat2)), attr[sa])
            S(fo, foer, attr[fo])
            lt = dt_util.as_local(dt_util.utc_from_timestamp(slut))
            S(sl, lt.strftime('%Y-%m-%d %H:%M:%S') if vej == 'yaml' else lt.isoformat(), {**attr[sl], 'timestamp': slut})

        def hukommelse(vej):
            g, sa, fo, sl = (hass.states.get(x[0 if vej == 'yaml' else 1]) for x in HUK.values())
            return float(g.state), float(sa.state), fo.state, round(sl.attributes['timestamp'])
        resultat = {}
        for vej in ('yaml', 'python'):
            gendan(vej); kald.clear()
            await hass.async_block_till_done()
            if vej == 'yaml':
                await hass.services.async_call('automation', 'trigger', {'entity_id': aid, 'skip_condition': False, 'variables': {'vent_s': 0.05}},
                                               blocking=True)
            else:
                await VV.trin(hass, 0.05)
            await hass.async_block_till_done()
            for _ in range(500):  # (automationen kører færdig – også en ventetid – før næste vej/runde; ellers lander dens kald dér)
                if not hass.states.get(aid).attributes.get('current'):
                    break
                await asyncio.sleep(.01)
            assert not hass.states.get(aid).attributes.get('current'), 'automationen kører stadig'
            resultat[vej] = (list(kald), hukommelse(vej), {e: hass.states.get(e).state for e in UDSTYR})
        assert resultat['yaml'] == resultat['python'], (runde, svarer[0], resultat, {e: (v, a, s) for e, v, a, s in tilstand},
                                                         (gemt, siden, foer, t - slut, sat2))
        k, (g, _s, fo, _sl) = resultat['yaml'][0], resultat['yaml'][1]
        b = ent.split('.')[0] in ('select', 'switch', 'button')
        udfald['hæv'] += not b and g > 0 and gemt == 0
        udfald['tilbage'] += not b and bool(k) and g == 0 and gemt > 0
        udfald['brugerens'] += not b and not k and gemt > 0 and g == 0
        udfald['boost'] += b and bool(k) and foer == '' and fo != ''
        udfald['stop'] += b and bool(k) and foer != '' and fo == ''
        udfald['færdig'] += b and not k and foer != '' and fo == ''
        udfald['venter'] += bool(k) and not svarer[0]
        udfald['intet'] += not k
        ens += 1
    dt_util.now = ur
    assert all(x > 15 for x in udfald.values()), udfald
    print(f'Varmt vand i Python = automationen ({ens} kørsler, {udfald}): OK')
    await hass.async_stop(force=True)

    # tilkoblingen (varmtvand.opret, som automationens udløsere): et skift i prisniveauet hæver straks; slået fra sættes straks tilbage
    hass = await ny_hass(); S = hass.states.async_set
    hass.data['varmtvand_live'] = True
    await indstillinger.opret(hass)
    maal = []

    def vh(call):
        maal.append(call.data['temperature']); s = hass.states.get('water_heater.vv2')
        S('water_heater.vv2', s.state, {**s.attributes, 'temperature': call.data['temperature']})
    hass.services.async_register('water_heater', 'set_temperature', vh)
    for e, v in (('water_heater.vv2', 'eco'), ('binary_sensor.emhass_ui_datafejl', 'off'), ('switch.emhass_styring_aktiv', 'on'),
                 ('input_boolean.emhass_har_overtaget', 'on'), ('sensor.emhass_m_grid_out_total_power', '500'), ('sensor.wattlas_prisniveau', 'normal')):
        S(e, v, {'temperature': 50, 'max_temp': 65} if e == 'water_heater.vv2' else {})
    await hass.services.async_call('text', 'set_value', {'entity_id': 'text.wattlas_varmtvand_entitet', 'value': 'water_heater.vv2'}, blocking=True)
    await hass.services.async_call('number', 'set_value', {'entity_id': 'number.wattlas_varmtvand_ekstra', 'value': 10}, blocking=True)
    g = hass.states.get(VV.GEMT); hass.states.async_remove(VV.GEMT); S(VV.GEMT, g.state, g.attributes, timestamp=dt_util.now().timestamp() - 700)
    await hass.services.async_call('switch', 'turn_on', {'entity_id': VV.VV}, blocking=True)
    await hass.async_block_till_done()
    assert maal == [], ('normal pris: intet', maal)
    S('sensor.wattlas_prisniveau', 'billig'); await hass.async_block_till_done()
    assert maal == [60] and float(hass.states.get(VV.GEMT).state) == 50, ('billig: hævet straks', maal)
    await hass.services.async_call('switch', 'turn_off', {'entity_id': VV.VV}, blocking=True); await hass.async_block_till_done()
    assert maal == [60, 50] and float(hass.states.get(VV.GEMT).state) == 0, ('slået fra: tilbage straks', maal)
    # køen som automationens mode: queued, max: 3 (én kører, to venter, resten droppes); en kørsel, der hænger, opgives efter TIK_S;
    # en fejl stopper ikke de næste
    n, slip, gl_trin, gl_tik = [0], asyncio.Event(), VV.trin, VV.TIK_S

    async def langsom(_h, vent_s=0):
        n[0] += 1; await slip.wait()
    VV.trin = langsom
    for x in ('normal', 'billig', 'normal', 'billig', 'normal'):
        S('sensor.wattlas_prisniveau', x)
    await asyncio.sleep(.1); slip.set(); await asyncio.sleep(.1); await hass.async_block_till_done()
    assert n[0] == 3, ('højst 3 (1 kører + 2 i kø)', n)
    n[0] = 0; slip.clear(); VV.TIK_S = .1
    S('sensor.wattlas_prisniveau', 'dyr'); await asyncio.sleep(.3)
    S('sensor.wattlas_prisniveau', 'billig'); await asyncio.sleep(.3)
    assert n[0] == 2, ('en hængende kørsel opgives', n)

    async def fejler(_h, vent_s=0):
        n[0] += 1; raise RuntimeError('prøve')
    VV.trin, n[0] = fejler, 0
    S('sensor.wattlas_prisniveau', 'dyr'); await hass.async_block_till_done(); S('sensor.wattlas_prisniveau', 'billig'); await hass.async_block_till_done()
    assert n[0] == 2, ('en fejl stopper ikke de næste', n)
    VV.trin, VV.TIK_S = gl_trin, gl_tik
    slip.set()
    print('Varmt vand kobles på som automationen (udløsere, start, kø, hængende/fejlende kørsel): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
