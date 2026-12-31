# Elbil-lader i Home Assistant: oversætterne, svar der ikke passer med målingen, skygge, frakobling, genstart og slip. En falsk lader adlyder (eller ej).
# Kør: python tests/test_lader_ha.py   (kræver: pip install homeassistant)
import asyncio, types
from datetime import timedelta

from test_flow import REPO, ny_hass
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
import indstillinger  # noqa: E402

KONF = {'slags': 'entiteter', 'effekt': 'sensor.lader_w', 'status': 'sensor.lader_status', 'strom': 'number.lader_a', 'til_fra': 'switch.lader', 'faser': 3,
        'inde': True}  # inde: prøven har vist, at laderen sidder bag husets måling


async def main():
    hass, *_ = await ny_hass('')
    import custom_components.wattlas.lader as M
    await indstillinger.opret(hass)  # Wattlas' indstillinger og driftsflag (fase 8: også "ladet" og "venter på plads") er integrationens egne entiteter
    await hass.async_block_till_done()
    S = hass.states.async_set
    ur = [1000.0]
    M.monotonic = lambda: ur[0]
    M.SVAR_S = 0  # testens målinger kommer på samme tid som ordren
    fysik = {'a': 16, 'til': False, 'adlyd': True, 'adlyd_a': True, 'fejl': False, 'bil': True, 'hus': 500, 'maal': True, 'omvendt': False}
    kald = []

    async def tjeneste(call):
        e = call.data.get('entity_id')
        e = e[0] if isinstance(e, list) else e
        kald.append((call.domain, call.service, e, call.data.get('value', call.data.get('option'))))
        if fysik['fejl']:
            raise (RuntimeError if fysik['fejl'] == 'anden' else HomeAssistantError)('nej')  # 'anden': integrationens egen fejlklasse
        if call.domain == 'number':
            if fysik['adlyd_a']:
                fysik['a'] = call.data['value']
            S('number.lader_a', call.data['value'])
        elif call.service in ('turn_on', 'turn_off'):
            til = (call.service == 'turn_on') != fysik['omvendt']
            if fysik['adlyd'] or til:
                fysik['til'] = til
                if til and fysik.get('tx'):
                    hass.loop.call_later(.4, lambda: S('sensor.tx', '42'))  # nummeret står på det gamle et øjeblik
        elif call.domain == 'button':
            fysik['til'] = e == 'button.start'
        elif call.domain == 'select':
            fysik['til'] = call.data['option'] == '2'
        elif call.domain == 'easee':
            ordre = call.data.get('action_command', call.data.get('current'))
            fysik.setdefault('easee', []).append((call.service, ordre))
            if ordre == fysik.get('easee_a'):  # easee_hass 2026.11.0: viser HA allerede tallet, fejler tjenesten (og sender intet)
                raise AttributeError("'bool' object has no attribute 'set_dynamic_charger_current'")
            fysik['easee_a'] = 0 if ordre == 'pause' else ordre
            fysik['til'] = fysik['easee_a'] > 0
            fysik['a'] = fysik['easee_a'] or fysik['a']
        elif call.domain == 'ocpp':
            lim = call.data['custom_profile']['chargingSchedule']['chargingSchedulePeriod'][0]['limit']
            assert type(lim) is int and call.data['custom_profile']['transactionId'] == 42
            fysik['ocpp_lim'] = lim
            if fysik['til']:
                fysik['a'] = lim or fysik['a']
            if lim == 0:
                fysik['til'] = False
                S('sensor.tx', '0')
    for dom, tj in (('number', 'set_value'), ('homeassistant', 'turn_on'), ('homeassistant', 'turn_off'), ('button', 'press'),
                    ('select', 'select_option'), ('ocpp', 'set_charge_rate'), ('easee', 'set_charger_dynamic_limit'), ('easee', 'action_command')):
        hass.services.async_register(dom, tj, indstillinger.omslut(hass, tjeneste))

    def verden(**k):
        fysik.update(k)
        w = fysik['a'] * 230 * fysik['f'] if fysik['til'] and fysik['bil'] else 0
        S('sensor.lader_w', round(w), {'unit_of_measurement': 'W'})
        S('sensor.lader_status', fysik.get('status') or ('Faulted' if fysik.get('laderfejl') else 'charging' if w else 'connected' if fysik['bil'] else 'disconnected'))
        m = w if fysik['maal'] else 0
        S('sensor.wattlas_elbil_effekt', 'unavailable' if fysik.get('udfald') else fysik.get('haeng') or m)
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', m / 3 + fysik['hus'])
            S(f'sensor.maaler_l{i}', w / 3 + fysik['hus'], {'unit_of_measurement': 'W'})  # elmåleren ved hovedsikringen ser altid laderen
            S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
        S('sensor.emhass_m_grid_out_total_power', m + 3 * fysik['hus'])
        S('sensor.emhass_m_load_w_totalpower', m + 1500)  # husets forbrug med bilen, som husets måling viser det
        S('sensor.emhass_solproduktion_samlet', fysik.get('sol', 0))

    async def trin(n=1, **k):
        for _ in range(n):
            verden(**k)
            ur[0] += 10
            await hass.data[M.NOEGLE].trin()
            verden()
        await hass.async_block_till_done()
        return hass.states.get('sensor.wattlas_lader')

    async def trin_raa():
        ur[0] += 10
        hass.data[M.NOEGLE].meldt = None  # sensoren meldes ellers kun én gang i minuttet, når intet andet ændrer sig
        await hass.data[M.NOEGLE].trin()
        await hass.async_block_till_done()
        return hass.states.get('sensor.wattlas_lader')

    async def saet(dom, e, **k):
        dom = e.split('.')[0]  # Wattlas' egne indstillinger er select/number (før input_*)
        await hass.services.async_call(dom, {'select': 'select_option', 'number': 'set_value', 'input_select': 'select_option', 'input_number': 'set_value'}[dom], {'entity_id': e, **k}, blocking=True)

    async def til(o):
        await saet('input_select', 'select.wattlas_lader_tilstand', option=o)
    for e, s in {'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.wattlas_konfigureret': 'on', 'number.wattlas_fase_graense_a': 23,
                 'number.wattlas_sikring_a': 25, 'number.wattlas_import_graense_w': 30000, 'sensor.emhass_solproduktion_samlet': 0,
                 'sensor.emhass_m_load_w_totalpower': 1500}.items():
        S(e, s)
    await saet('input_number', 'number.wattlas_lader_maks_a', value=16)
    await saet('input_number', 'number.wattlas_lader_kwh', value=20)

    async def ny(**konf):
        fysik.update(a=16, f=3, til=False, adlyd=True, adlyd_a=True, fejl=False, bil=True, hus=500, maal=True, omvendt=False)
        S('number.lader_a', 16)
        for k, st in (('til_fra', 'off'), ('start', 'unknown'), ('stop', 'unknown')):  # laderens entiteter findes (en knap står på "unknown")
            if (e := {**KONF, **konf}.get(k)) and hass.states.get(e) is None:
                S(e, '1' if e.startswith('select.') else st)
        await til('fra')
        await M.aktiver(hass, types.SimpleNamespace(data={'lader': {**KONF, **konf}}))
        ur[0] += 1000
        await trin()
        kald.clear()

    def problem(p):
        return ir.async_get(hass).async_get_issue('wattlas', p) is not None

    # fra = laderen røres ikke, også når bilen lader
    await ny()
    await trin(5, til=True)
    assert kald == [], 'fra: ingen kald'
    # lad nu: strømmen først; derefter skrives kun ved ændring; ned straks, op langsomt
    await ny(); await til('lad_nu')
    assert (await trin()).state == 'starter' and [k[:3] for k in kald] == [('number', 'set_value', 'number.lader_a'), ('homeassistant', 'turn_on', 'switch.lader')], kald  # strømmen først, også når den står der
    kald.clear()
    assert (await trin(6)).state == 'lader' and kald == [] and fysik['til'], kald
    await trin(1, hus=2000)
    assert kald[-1] == ('number', 'set_value', 'number.lader_a', 14) and fysik['a'] == 14, kald  # 23 A − 2000 W / 230 V = 14,3 A
    await trin(1, hus=2400)
    assert fysik['a'] == 12, 'under sikringen: kun det, der mangler'
    await trin(1, hus=4000)
    assert fysik['a'] == 6, 'over sikringen: straks laveste strøm'
    n = len(kald)
    await trin(5, hus=500)
    assert len(kald) == n, 'op først efter et minut'
    await trin(3)
    assert fysik['a'] == 16
    await til('stop'); await trin()
    assert not fysik['til'] and ('homeassistant', 'turn_off', 'switch.lader', None) in kald[-2:] and fysik['a'] == 0, ('stop: kontakt fra og strøm ned', kald[-2:])
    await ny(); fysik['a'] = 6; S('number.lader_a', 6); await til('lad_nu'); await trin()
    assert [k[0] for k in kald] == ['number', 'homeassistant'], ('strømmen før start', kald)
    print('Fra, lad nu, faserne, op langsomt, stop: OK')

    # laderen siger ja til stop, men kontakten slukker ikke: strømmen sættes også ned, så den står stille alligevel
    await ny(); await til('lad_nu'); await trin(2)
    fysik['adlyd'] = False
    await til('stop'); await trin(3)
    assert fysik['a'] == 0 and not problem('lader_stopper_ikke'), ('stop sænker også strømmen', fysik)
    # … adlyder den heller ikke strømmen, meldes det, og stop sendes igen
    await ny(); await til('lad_nu'); await trin(2)
    fysik['adlyd'] = fysik['adlyd_a'] = False
    await til('stop'); await trin(12)
    assert problem('lader_stopper_ikke') and sum(k[1] == 'turn_off' for k in kald) >= 3, kald
    fysik['adlyd'] = fysik['adlyd_a'] = True
    await trin(5)
    assert not fysik['til']
    # grænsen accepteres, men holdes ikke
    await ny(); await til('lad_nu'); await trin(2)
    fysik['adlyd_a'] = False
    await trin(8, hus=2400)
    assert problem('lader_over_graense') and not fysik['til'], ('nødstop på det målte', fysik)
    n = len(kald); await trin(200, hus=2400)  # (over en halv time: pausen "over grænsen" udløber ikke – audit 4/12 C1)
    assert not any(k[1] == 'turn_on' for k in kald[n:]), ('nødstop: ikke start igen efter hvilen', kald[n:])
    # brugeren (eller bilen) starter selv, mens Wattlas siger stop
    await ny(); await til('stop'); await trin(2)
    await trin(1, til=True); await trin(5)
    assert not fysik['til'], 'det målte tæller'
    print('Accepteret er ikke udført (stop, strøm, start udefra): OK')

    # HA genstartet midt i ladning, og laderens effekt er ukendt: stop sendes alligevel (og laderen svarer stadig ikke på noget at måle)
    await ny(); await til('stop'); fysik['til'] = True
    for _ in range(3):
        verden(); S('sensor.lader_w', 'unavailable'); ur[0] += 10
        await hass.data[M.NOEGLE].trin()
    assert not fysik['til'] and ('homeassistant', 'turn_off', 'switch.lader', None) in kald, ('ukendt effekt er ikke "står stille"', kald)
    # Wallbox uden bil: Ready og Locked betyder ingen bil
    await ny(); await til('lad_nu')
    for status in ('Ready', 'Locked', 'Disconnected'):
        S('sensor.lader_status', status); assert hass.data[M.NOEGLE]._tilsluttet() is False, status
    S('sensor.lader_status', 'Locked, car connected'); assert hass.data[M.NOEGLE]._tilsluttet() is True
    # en måler, der kun melder en gang i minuttet: ingen falsk vagt, og ingen plads, der ikke findes
    await ny(); await til('lad_nu'); await trin(4)
    ægte = hass.data[M.NOEGLE]._ny_maaling
    hass.data[M.NOEGLE]._ny_maaling = lambda nu: False
    for _ in range(8):
        verden(hus=2600); S('sensor.lader_w', 16 * 690, {'unit_of_measurement': 'W'}); S('sensor.wattlas_elbil_effekt', 16 * 690); ur[0] += 10
        await hass.data[M.NOEGLE].trin()
    assert not problem('lader_over_graense') and fysik['a'] == 11, ('en gammel måling giver hverken falsk vagt eller plads, der ikke findes', fysik)
    hass.data[M.NOEGLE]._ny_maaling = ægte
    s, M.SVAR_S = hass.data[M.NOEGLE], 8
    s.sendt_nu, s.sendt_tid = ur[0], dt_util.utcnow()
    assert not s._ny_maaling(ur[0] + 50) and s._ny_maaling(ur[0] + 101), 'en måler, der intet melder, bruges alligevel til sidst'
    s.sendt_tid = dt_util.utcnow() - timedelta(seconds=60)
    verden()
    assert s._ny_maaling(ur[0] + 1)
    M.SVAR_S = 0
    # (Fable-review 1.1.13 #2) lige efter en hævning er laderens måling gammel (14 A), mens husets faser allerede bærer de 16 A. Ordren holdes,
    # til laderen har målt – men kun så længe ingen fase er over grænsen (23 A). Set live 18/12: 16 → 14 A
    await ny(); await til('lad_nu'); await trin(4)
    s = hass.data[M.NOEGLE]; s._ny_maaling = lambda nu: False

    async def efter_haevning(h, haevet):
        s.sendt, s.haevet, fysik['a'] = 16, haevet, 16
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', (16 + h) * 230); S(f'sensor.maaler_l{i}', (16 + h) * 230, {'unit_of_measurement': 'W'})
        S('sensor.emhass_m_grid_out_total_power', 3 * (16 + h) * 230)
        S('sensor.lader_w', 14 * 690, {'unit_of_measurement': 'W'}); S('sensor.wattlas_elbil_effekt', 14 * 690)
        return await trin_raa()
    st = await efter_haevning(6, True)
    assert fysik['a'] == 16 and st.attributes['ordre_a'] == 16, ('efter en hævning: holdes, til laderen har målt', st)
    st = await efter_haevning(6, False)
    assert fysik['a'] == 15, ('efter en sænkning: pladsen med den gamle måling gælder som før', fysik, st)
    st = await efter_haevning(8, True)
    assert fysik['a'] <= 13, ('en fase over grænsen: ned straks, også lige efter en hævning', fysik, st)
    # (18/12) laderen holdt op med at melde (OCPP efter en genforbindelse): det gamle tal (14 A) er for lavt, bilens strøm regnes som husets.
    # Ordren holdes – også efter en sænkning – så længe ingen fase er over grænsen; over: ned straks. Kun OCPP (andre melder måske kun ved ændring)
    s._maaling_gammel = lambda: True
    s.husk.sat = 16  # (ordren stod på 16 A, før laderen holdt op med at melde)
    st = await efter_haevning(6, False)
    assert fysik['a'] == 16 and st.attributes['gammel_maaling'] is True, ('laderen melder ikke: ordren holdes', fysik, st)
    st = await efter_haevning(8, False)
    assert fysik['a'] <= 13, ('laderen melder ikke, en fase over grænsen: ned straks', fysik, st)
    # forløbet fra 18/12 med den rigtige alder: det gamle tal (14 A) blev gendannet for 200 s siden og skrevet igen ved en ny genforbindelse
    # (ny last_reported, samme last_changed) – det tæller ikke som en måling
    ægte_g = type(s)._maaling_gammel
    s._maaling_gammel = lambda: ægte_g(types.SimpleNamespace(hass=hass, d={**s.d, 'slags': 'ocpp'}))
    s.husk.sat = 16
    hass.states.async_set('sensor.lader_w', 'unavailable', {'unit_of_measurement': 'W'}, timestamp=dt_util.utcnow().timestamp() - 201)  # (genforbindelsen)
    hass.states.async_set('sensor.lader_w', str(14 * 690), {'unit_of_measurement': 'W'}, timestamp=dt_util.utcnow().timestamp() - 200)
    st = await efter_haevning(6, False)  # (skriver det samme tal igen)
    assert fysik['a'] == 16 and st.attributes['gammel_maaling'] is True, ('genforbindelsen skrev det gamle tal igen: stadig gammel', fysik, st)
    del s._maaling_gammel
    gl_d = s.d
    for slags, alder, gammel in (('ocpp', 100, False), ('entiteter', 600, False), ('ocpp', 200, True)):
        s.d = {**gl_d, 'slags': slags}
        hass.states.async_set('sensor.lader_w', str(9000 + alder), {'unit_of_measurement': 'W'}, timestamp=dt_util.utcnow().timestamp() - alder)
        assert s._maaling_gammel() is gammel, (slags, alder)
    hass.states.async_set('sensor.lader_w', str(9000 + 200), {'unit_of_measurement': 'W'})  # samme tal skrevet igen nu: stadig gammel
    s.d = {**gl_d, 'slags': 'ocpp'}; assert s._maaling_gammel() is True
    s.d = gl_d
    del s._ny_maaling
    await ny(); await til('lad_nu'); await trin(1)
    assert hass.data[M.NOEGLE].haevet, 'en start (0 → x) er en hævning'
    print('Langsom måler: OK')

    # kan kun tændes og slukkes: aldrig startet uden plads til fuld strøm, og slukket efter et minut uden plads
    await ny(strom=None); await til('lad_nu'); await trin(3, hus=2000)
    assert kald == [], ('13 A plads er ikke 16 A', kald)
    await trin(3, hus=500)
    assert fysik['til'] and all(k[0] == 'homeassistant' for k in kald)
    await trin(3, hus=2000)
    assert fysik['til'] and not problem('lader_over_graense')
    await trin(6)
    assert not fysik['til'] and not problem('lader_over_graense'), 'slukket for faserne, ikke som en fejl'
    print('Kun tænd/sluk: OK')

    # kaldet fejler
    await ny(); fysik['fejl'] = True; await til('lad_nu'); await trin(40)
    assert problem('lader_svarer_ikke')
    fysik['fejl'] = False
    await trin(10)
    assert fysik['til'] and not problem('lader_svarer_ikke')
    # skygge og ikke konfigureret: intet kald
    await ny(); S('switch.wattlas_skygge', 'on'); await til('lad_nu')
    st = await trin(3)
    assert kald == [] and st.attributes['ordre_a'] == 16 and st.attributes['skygge'] is True, st
    S('switch.wattlas_skygge', 'off')
    await ny(); S('binary_sensor.wattlas_konfigureret', 'off'); await til('lad_nu'); await trin(3)
    assert kald == []
    S('binary_sensor.wattlas_konfigureret', 'on')
    # husets målinger forsvinder
    await ny(); await til('lad_nu'); await trin(2); S('binary_sensor.emhass_ui_data_frisk', 'off')
    await trin(11)
    assert fysik['til']
    await trin(3)
    assert not fysik['til'], 'stop efter to minutter uden målinger'
    S('binary_sensor.emhass_ui_data_frisk', 'on')
    # 1.1.5: husets fasemåling står stille (alle tre uændret i 15 min, mens laderen lader) = målinger mangler: stop som ovenfor
    await ny(); await til('lad_nu'); await trin(2)
    ur_dt = dt_util.now
    dt_util.now = lambda tz=None: ur_dt() + timedelta(seconds=901)  # (verden() skriver de samme fasetal: de står stille)
    await trin(11)
    assert fysik['til']
    await trin(3)
    dt_util.now = ur_dt
    assert not fysik['til'], ('stop på en stille fasemåling', hass.states.get('sensor.wattlas_lader'))
    # laderens egen effekt forsvinder
    await ny(); await til('lad_nu'); await trin(2)
    for _ in range(14):
        verden(); S('sensor.lader_w', 'unavailable'); ur[0] += 10
        await hass.data[M.NOEGLE].trin()
    assert not fysik['til']
    for _ in range(40):
        verden(); S('sensor.lader_w', 'unavailable'); ur[0] += 10; await hass.data[M.NOEGLE].trin()
    n = len(kald); st = await trin(5)
    assert not fysik['til'] and len(kald) == n and st.state == 'effekten mangler', ('ikke start og stop i ring', st)
    # OCPP: ukendt effekt er 0 W, men kun når laderens egen status siger, at den ikke lader
    await ny(slags='ocpp', strom=None, transaktion='sensor.tx', devid='lader')
    for status, svar in (('Available', 0.0), ('Preparing', 0.0), ('Finishing', 0.0), ('Charging', None), ('SuspendedEV', None), ('unavailable', None), ('Faulted', None)):
        S('sensor.lader_w', 'unavailable')
        hass.states.async_set('sensor.lader_status', status, {}, timestamp=dt_util.utcnow().timestamp() - 20)  # (har stået i 20 s: ikke et blink)
        assert hass.data[M.NOEGLE]._effekt() == svar, status
        S('sensor.lader_w', 4100, {'unit_of_measurement': 'W'})
        assert hass.data[M.NOEGLE]._effekt() == (0.0 if svar == 0.0 else 4100), ('en gammel effekt efter ladningen', status)
    await ny()
    S('sensor.lader_w', 'unavailable'); S('sensor.lader_status', 'available')
    assert hass.data[M.NOEGLE]._effekt() is None
    # (20/12) en OCPP-genforbindelse melder "Available" i et par sekunder, mens bilen lader (set live 18/12 kl. 11:27:09–11:27:11): det ladede,
    # "Lad nu" og ordren bliver stående. Står det i 15 s, er stikket taget ud
    LADET, VALG = 'number.wattlas_lader_ladet', 'select.wattlas_lader_tilstand'
    ny_status = lambda st, alder=0: hass.states.async_set('sensor.lader_status', st, {}, timestamp=dt_util.utcnow().timestamp() - alder)  # noqa: E731
    S('sensor.tx', '41'); fysik['tx'] = True; await ny(slags='ocpp', strom=None, transaktion='sensor.tx', devid='lader'); await til('lad_nu'); await trin(5)
    await saet('number', LADET, value=7)
    s, n = hass.data[M.NOEGLE], len(kald)
    assert s.sendt == 16 and fysik['til'], (s.sendt, fysik)
    ny_status('Available'); st = await trin_raa()
    assert st.attributes['tilsluttet'] is True and st.attributes['effekt_w'] is None and st.attributes['ordre_a'] == 16, ('blink: ordren holdes', st)
    assert float(hass.states.get(LADET).state) >= 7 and hass.states.is_state(VALG, 'lad_nu') and len(kald) == n, ('blink: intet nulstilles', kald[n:])
    ny_status('Charging'); st = await trin_raa()
    assert st.attributes['effekt_w'] and st.attributes['ordre_a'] == 16 and hass.states.is_state(VALG, 'lad_nu'), ('tilbage efter blinket', st)
    ny_status('Available', 16); st = await trin_raa()
    assert st.attributes['tilsluttet'] is False and float(hass.states.get(LADET).state) == 0 and hass.states.is_state(VALG, 'klar'), ('taget ud', st)
    # … var den allerede taget ud, gælder det straks. Efter en genstart er det ukendt, til det har stået (det ladede er gemt og må ikke nulstilles)
    for foer, svar, w in ((False, False, 0.0), (None, None, None), (True, True, None)):
        s.tilsluttet_foer = foer; ny_status('Charging'); ny_status('Available')
        assert (s._tilsluttet(), s._effekt()) == (svar, w), foer
    s.d = {**s.d, 'slags': 'entiteter'}; assert s._tilsluttet() is False, 'kun OCPP'
    S('sensor.tx', '0'); fysik['tx'] = False; ny_status('Charging')
    # laderen sidder uden for husets måling: stoppes og prøves først igen om en halv time (ikke hvert andet minut)
    await ny(); await til('lad_nu'); await trin(10, maal=False)
    assert problem('lader_udenfor') and not fysik['til']
    n = sum(k[1] == 'turn_on' for k in kald)
    st = await trin(30, maal=False)
    assert sum(k[1] == 'turn_on' for k in kald) == n and st.state == 'uden for målingen', ('ingen ny start i pausen', st)
    # … og prøvens bevis gælder ikke længere: efter pausen startes der ikke igen før en ny prøve (Fable-review 3/12 fund 1)
    st = await trin(160, maal=False)
    assert not fysik['til'] and st.state == 'ikke prøvet' and problem('lader_ikke_proevet') and KONF['inde'] is True, ('beviset trukket tilbage', st)
    # … også gemt: en genstart (styringen startet igen med opsætningen) giver ikke det gamle bevis tilbage (audit 4/12 C2)
    ent = types.SimpleNamespace(entry_id='e1', data={'lader': dict(KONF)})
    ur_get, ur_upd = hass.config_entries.async_get_entry, hass.config_entries.async_update_entry
    hass.config_entries.async_get_entry = lambda i: ent if i == 'e1' else None
    hass.config_entries.async_update_entry = lambda e, data: setattr(e, 'data', data)
    try:
        await ny(); await til('lad_nu')
        await M.aktiver(hass, ent); await trin(10, maal=False)
        assert problem('lader_udenfor') and ent.data['lader']['inde'] is False and ent.data['lader']['proevet'] is False, ent.data
        await M.aktiver(hass, ent); ur[0] += 4000; st = await trin(3)
        assert not fysik['til'] and st.state == 'ikke prøvet', ('genstart: beviset er stadig væk', st)
    finally:
        hass.config_entries.async_get_entry, hass.config_entries.async_update_entry = ur_get, ur_upd
    print('Fejl i kald, skygge, spærre, manglende målinger, uden for målingen: OK')

    # energien tælles og nulstilles ved frakobling
    await ny(); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('lad_nu'); await trin(37)
    ladet = float(hass.states.get('number.wattlas_lader_ladet').state)
    assert 1.0 < ladet < 1.2, ladet  # 11 kW i godt 6 min
    assert (await trin(2, bil=False)).state == 'frakoblet' and float(hass.states.get('number.wattlas_lader_ladet').state) == 0
    # bilen tager ikke imod (fuld): pause i stedet for at blive ved, men nyt forsøg senere
    await ny(); await til('lad_nu'); await trin(3)
    S('sensor.lader_w', 0, {'unit_of_measurement': 'W'})
    fysik_a, fysik['a'] = fysik['a'], 0
    S('number.lader_a', 16)
    st = await trin(19)
    assert st.state == 'bilen tager ikke imod', st
    # … og "Lad nu" gælder kun denne ladning: fuld → Auto. Selv i en planlagt time prøver Auto kun efter hvilen og opgiver igen (bilen er fuld)
    valgt = lambda: hass.states.get('select.wattlas_lader_tilstand').state  # noqa: E731
    assert valgt() == 'klar', ('fuld bil: tilbage til Auto', valgt())
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=12)).strftime('%H:%M:%S')); S('sensor.wattlas_lader_plan', 11000)
    assert (await trin(5, f=0)).state == 'hviler' and not fysik['til']  # f=0: laderen er tændt, men bilen tager ingen strøm
    assert (await trin(50)).state == 'bilen tager ikke imod' and valgt() == 'klar'
    S('sensor.wattlas_lader_plan', 0)
    # stikket ud → Auto, også når statussen er ukendt imens
    await ny(); await til('lad_nu'); await trin(3); verden(); S('sensor.lader_status', 'unavailable'); await trin_raa()
    assert valgt() == 'lad_nu', 'ukendt status er ikke "stikket taget ud"'
    await trin(1, bil=False)
    assert valgt() == 'klar', ('stikket taget ud: tilbage til Auto', valgt())
    for andet in ('sol', 'stop', 'fra'):  # kun "Lad nu" skifter af sig selv
        await ny(); await til(andet); await trin(2); await trin(2, bil=False)
        assert valgt() == andet, ('et andet valg bliver stående', andet, valgt())
    # valgt før stikket sættes i: bliver stående, til bilen har været koblet til
    await ny(); await trin(2, bil=False); await til('lad_nu'); await trin(3, bil=False)
    assert valgt() == 'lad_nu', 'valgt uden bil: venter på den'
    await trin(8, bil=True)
    assert fysik['til'] and valgt() == 'lad_nu', 'bilen sættes i: lader straks'
    # bilen er aldrig gået i gang (sover): ikke fuld – bliver på "Lad nu" og prøver igen. Heller ikke uden plads på faserne
    await ny(); await til('lad_nu'); st = await trin(25, f=0)
    assert st.state == 'bilen tager ikke imod' and valgt() == 'lad_nu', ('aldrig ladet: ikke fuld', st.state, valgt())
    await ny(); await til('lad_nu'); await trin(3); st = await trin(25, hus=5000)
    assert st.state == 'ingen plads' and valgt() == 'lad_nu', ('ingen plads er ikke fuld', st.state)
    # har bilen ladet i Auto, tæller det ikke med i et nyt "Lad nu"
    await ny(); S('sensor.wattlas_lader_plan', 11000); await til('klar'); await trin(3)
    assert fysik['til']
    S('sensor.wattlas_lader_plan', 0); await trin(2); await til('lad_nu')
    st = await trin(30, f=0)
    assert st.state == 'bilen tager ikke imod' and valgt() == 'lad_nu', ('målt før valget: ikke fuld', st.state, valgt())
    # brugeren vælger Stop, mens laderen svarer på det samme trin: det valg gælder
    await ny(); await til('lad_nu'); await trin(3); lader_ = hass.data[M.NOEGLE].lader; gl_stop = lader_.stop
    async def langsom_stop():
        await til('stop'); await gl_stop()
    lader_.stop = langsom_stop; await trin(1, bil=False); lader_.stop = gl_stop
    assert valgt() == 'stop', ('valgt imens: Stop gælder', valgt())
    # valget kan ikke skrives: stoppet er sendt alligevel
    await ny(); await til('lad_nu'); await trin(3)
    gl_saet, M.indstilling.saet = M.indstilling.saet, lambda *a: (_ for _ in ()).throw(RuntimeError('lager')) if a[1].startswith('select.') else gl_saet(*a)
    await trin(1, bil=False)
    M.indstilling.saet = gl_saet
    assert hass.data[M.NOEGLE].sendt == 0 and valgt() == 'lad_nu', 'stop før valget skrives'
    # klar kl.: kun planen eller nød
    await ny(); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('klar')
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=12)).strftime('%H:%M:%S'))
    assert (await trin(2)).state == 'venter' and not fysik['til']
    S('sensor.wattlas_lader_plan', 11000); await trin(2)
    assert fysik['til']
    S('sensor.wattlas_lader_plan', 0); st = await trin(2)
    assert fysik['til'] and st.attributes['i_gang'] is True, ('18/12: én sammenhængende ladning – en ny plan uden bilen stopper den ikke', st)
    l0 = float(hass.states.get('number.wattlas_lader_ladet').state)
    s = hass.data[M.NOEGLE]; s.frist = dt_util.now() - timedelta(minutes=1); st = await trin(2)
    assert fysik['til'] and st.attributes['i_gang'] is True, ('18/12: heller ikke fristen', st)
    assert float(hass.states.get('number.wattlas_lader_ladet').state) >= l0 > 0, 'fristen nulstiller ikke det ladede midt i ladningen (målet starter ikke forfra)'
    # en genstart: den igangværende ladning gendannes kun fra en frisk melding
    for alder, ventet in ((60, True), (3600, False)):
        st0 = hass.states.get('sensor.wattlas_lader')
        hass.states.async_set('sensor.wattlas_lader', st0.state, {**st0.attributes, 'i_gang': True, 'tid': (dt_util.utcnow() - timedelta(seconds=alder)).isoformat()})
        s.tilstand, s.gendan, s.gendan_s0, s.i_gang = None, True, None, False
        await trin_raa()
        assert s.i_gang is ventet, (alder, 'gendannes kun, når den sidste melding er højst 15 min gammel')
    # (Fable-audit 1.1.13 #9) valget mangler i første trin efter genstarten: meldingen fra før genstarten bruges stadig, når valget kommer
    st0 = hass.states.get('sensor.wattlas_lader')
    hass.states.async_set('sensor.wattlas_lader', st0.state, {**st0.attributes, 'i_gang': True, 'tid': dt_util.utcnow().isoformat()})
    s.tilstand, s.gendan, s.gendan_s0, s.i_gang = None, True, None, False
    valg = hass.states.get('select.wattlas_lader_tilstand'); hass.states.async_remove('select.wattlas_lader_tilstand')
    await trin_raa(); assert not s.i_gang and hass.states.get('sensor.wattlas_lader').attributes['i_gang'] is False
    hass.states.async_set('select.wattlas_lader_tilstand', valg.state, valg.attributes)
    await trin_raa()
    assert s.i_gang, 'gendannet fra meldingen før genstarten, ikke fra Wattlas\' egen første melding'
    await til('stop'); await trin(2); await til('klar'); st = await trin(2)
    assert not fysik['til'] and st.attributes['i_gang'] is False, ('et andet valg slutter ladningen', st)
    # en laderfejl og skygge slutter også ladningen i ét stræk
    for slut in ('fejl', 'skygge'):
        S('sensor.wattlas_lader_plan', 11000); await trin(40); S('sensor.wattlas_lader_plan', 0); await trin(2)
        assert s.i_gang and fysik['til'], slut
        if slut == 'fejl':
            await trin(3, laderfejl=True); assert s.i_gang is False, 'laderfejl'
            await trin(40, laderfejl=False)
        else:
            S('switch.wattlas_skygge', 'on'); await trin(2); assert s.i_gang is False, 'skygge'
            S('switch.wattlas_skygge', 'off'); await trin(40)
        assert not fysik['til'] and s.i_gang is False, (slut, 'bagefter: ingen plan, ingen ladning')
    S('sensor.wattlas_lader_plan', 11000); S('binary_sensor.emhass_ui_planfejl', 'on'); await trin(40)
    assert not fysik['til'], 'en plan med fejl starter intet'
    S('binary_sensor.emhass_ui_planfejl', 'off')
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=1)).strftime('%H:%M:%S')); await trin(40)
    assert fysik['til'] and hass.states.get('sensor.wattlas_lader').attributes['noed'] is True, 'nødladning uden plan'
    assert dt_util.parse_datetime(hass.states.get('sensor.wattlas_lader').attributes['frist']) == hass.data[M.NOEGLE].frist > dt_util.now(), 'fristen med dato til planen og kortet'
    # uden statusentitet: "ladet" nulstilles, når "klar kl." er passeret – ellers lader bilen kun én nat
    await ny(status=None); await saet('input_number', 'number.wattlas_lader_ladet', value=19.5); await til('klar')
    s = hass.data[M.NOEGLE]; await trin()
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 19.5, 'ikke før fristen'
    S('sensor.wattlas_lader_plan', 0); s.frist = dt_util.now() - timedelta(minutes=1); await trin()
    # (18/12) bilen lader i ét stræk: fristen nulstiller først, når målet (20 kWh) er nået – så lader bilen ikke det hele igen
    assert s.i_gang and float(hass.states.get('number.wattlas_lader_ladet').state) >= 19.5, ('midt i ladningen: det ladede huskes', s.i_gang, hass.states.get('number.wattlas_lader_ladet').state)
    # (Fable-review 1.1.13 #8) en genstart mellem fristen og slutningen: den nye periode venter stadig (ellers lader bilen kun én nat)
    assert s.ny_venter and hass.states.get('sensor.wattlas_lader').attributes['ny_venter'] is True
    s.tilstand, s.gendan, s.gendan_s0, s.i_gang, s.ny_venter = None, True, None, False, False
    hass.states.async_set('sensor.wattlas_lader', 'lader', {**hass.states.get('sensor.wattlas_lader').attributes, 'tid': dt_util.utcnow().isoformat()})
    await trin_raa()
    assert s.i_gang and s.ny_venter, ('efter genstarten venter den nye periode stadig', s.i_gang, s.ny_venter)
    await trin(30)
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 0 and s.frist > dt_util.now() and not fysik['til'], 'ny periode, når ladningen er slut'
    # batteriet viger ikke for en bil, der ikke tager imod
    S('switch.wattlas_netladning', 'on')
    await ny(); await til('lad_nu'); await trin(3)
    S('sensor.lader_w', 0, {'unit_of_measurement': 'W'}); fysik_a, fysik['a'] = fysik['a'], 0
    st = await trin(19)
    assert st.state == 'bilen tager ikke imod' and float(hass.states.get('number.wattlas_lader_reserve').state) == 0, (st, hass.states.get('number.wattlas_lader_reserve'))
    fysik['a'] = fysik_a
    S('switch.wattlas_netladning', 'off')
    print('Energi, frakobling, fuld bil, klar kl.: OK')

    # bilen i HA: procent i stedet for kWh – men kun når den sidder i laderen
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=12)).strftime('%H:%M:%S')); S('sensor.wattlas_lader_plan', 11000)
    await saet('input_number', 'number.wattlas_lader_maal', value=80); await saet('input_number', 'number.wattlas_lader_ladet', value=0)
    S('sensor.bil_soc', 50); S('sensor.bil_km', 210); S('binary_sensor.bil_stik', 'on')
    BIL = {'bil_soc': 'sensor.bil_soc', 'bil_kwh': 60.0, 'bil_stik': 'binary_sensor.bil_stik', 'bil_km': 'sensor.bil_km'}
    await ny(**BIL); await til('klar'); st = await trin(2)
    assert (st.attributes['bil_soc'], st.attributes['bil_km'], st.attributes['rest_kwh']) == (50, 210, 20.0) and fysik['til'], st
    await trin(60)  # 10 min: 1,8 kWh, og bilens procent har ikke rørt sig
    rest = (await trin(6)).attributes['rest_kwh']
    assert 17.5 < rest < 18.5, rest
    s = hass.data[M.NOEGLE]; foer = s.soc; s._bil(None, 99.0)  # 30 s OCPP-udfald (status ukendt): udgangspunktet huskes
    assert s.soc == foer, ('kort udfald nulstiller ikke bilens udgangspunkt', s.soc, foer)
    S('binary_sensor.bil_stik', 'unavailable'); s._bil(True, 99.0)  # bilens sky falder kort ud
    assert s.soc == foer, ('bilens sky-udfald nulstiller ikke', s.soc, foer)
    S('binary_sensor.bil_stik', 'on')
    S('sensor.bil_soc', 80); st = await trin(3)
    assert not fysik['til'] and st.state == 'færdig', st
    for e, s in (('binary_sensor.bil_stik', 'off'), ('sensor.bil_soc', 'unavailable'), ('sensor.bil_soc', 150)):
        S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50); S(e, s)
        await ny(**BIL); await til('klar'); st = await trin(3)
        assert st.attributes['bil_soc'] is None and st.attributes['bil_km'] is None and st.attributes['rest_kwh'] > 15, (e, st)
    # 1.1.12: bilens sky falder ud, efter den er færdig: den lades ikke igen efter kWh. Nyt tal bagefter gælder
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 80); await ny(**BIL); await til('klar'); await saet('input_number', 'number.wattlas_lader_ladet', value=0)
    assert (await trin(3)).state == 'færdig'
    S('sensor.bil_soc', 'unavailable'); S('binary_sensor.bil_stik', 'unavailable'); st = await trin(90)
    assert st.state == 'færdig' and not fysik['til'] and st.attributes['bil_soc'] == 80, ('udfald i 15 min: stadig færdig', st)
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 60); st = await trin(40)
    assert fysik['til'] and st.attributes['bil_soc'] == 60, st
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50); st = await trin(8, bil=False)
    assert st.attributes['bil_soc'] is None, 'kun fremme, når den er koblet på'
    await ny(); await til('klar'); await saet('input_number', 'number.wattlas_lader_ladet', value=0)
    assert (await trin(7)).attributes['bil_soc'] is None, 'ingen bil valgt'
    # "100 % til næste tur": målet er 100 %, og den slår fra af sig selv, når bilen kobles fra
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50)
    await ny(**BIL); await til('klar'); await saet('input_number', 'number.wattlas_lader_ladet', value=0)
    await hass.services.async_call('switch', 'turn_on', {'entity_id': 'switch.wattlas_lader_tur'}, blocking=True)
    st = await trin(2)
    assert abs(st.attributes['rest_kwh'] - 50 / 100 * 60 / 0.9) < 0.2 and st.attributes['plan_kwh'] == st.attributes['rest_kwh'], ('til 100 %', st)
    S('sensor.bil_soc', 80); st = await trin(3)
    assert st.state != 'færdig' and fysik['til'], ('80 % er ikke færdig, når turen kræver 100 %', st)
    await trin(2, bil=False)
    await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_lader_tur'}, blocking=True)
    # 18/12: et skøn (sidste procent + det ladede siden) til 100 % stopper ikke en bil, der stadig tager strøm – den målte procent gør, eller at
    # bilen selv holder op. Under 100 % gælder skønnet som før (der stopper bilen ikke selv)
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50); await saet('input_number', 'number.wattlas_lader_maal', value=100)
    await ny(**BIL); await til('klar'); await saet('input_number', 'number.wattlas_lader_ladet', value=0); st = await trin(3)
    assert fysik['til'], st
    s = hass.data[M.NOEGLE]; s.soc = (50, s.soc[1] - 35.0)  # skønnet siger fuld: 35 kWh ladet siden de 50 % (der skal 33,3 til 100 %)
    st = await trin(7)  # (sensoren meldes én gang i minuttet, når intet andet ændrer sig)
    assert fysik['til'] and st.state != 'færdig' and st.attributes['skoen_faerdig'] is True and st.attributes['rest_kwh'] == 0, ('skønnet alene stopper ikke', st)
    # (Fable-audit 1.1.13 #11) planen får resten af skønnet: (50 % / 0,9 + 15 %) × 60 kWh − 35 = 7,3 kWh, højst en times ladning
    assert 6.8 <= st.attributes['plan_kwh'] <= 7.4 < st.attributes['p_maks_w'] / 1000, ('planen: resten af skønnet (minus det ladede i trinene)', st)
    await saet('input_number', 'number.wattlas_lader_maks_a', value=6); st = await trin(7)
    assert st.attributes['plan_kwh'] == round(st.attributes['p_maks_w'] / 1000, 1) < 6.8, ('højst en times ladning', st)
    await saet('input_number', 'number.wattlas_lader_maks_a', value=16)
    s.soc = (50, s.soc[1] - 10.0); st = await trin(7)  # 45 kWh: mere end skønnet + 15 % af bilens batteri – så gælder skønnet
    assert not fysik['til'] and st.state == 'færdig', ('skønnet gælder, når bilens procent må være gammel', st)
    S('binary_sensor.bil_stik', 'off'); await trin(2); S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50)
    await til('fra'); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('klar'); st = await trin(40)
    assert fysik['til'], st
    S('sensor.bil_soc', 100); st = await trin(7)
    assert not fysik['til'] and st.state == 'færdig' and st.attributes['skoen_faerdig'] is False, ('målt 100 % = færdig', st)
    S('binary_sensor.bil_stik', 'off'); await trin(2); S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 50)
    await saet('input_number', 'number.wattlas_lader_maal', value=80)
    await til('fra'); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('klar'); st = await trin(40)
    assert fysik['til'], st
    s.soc = (50, s.soc[1] - 25.0); st = await trin(7)  # mål 80 %: skønnet (25 kWh, der skal 20) stopper som før
    assert not fysik['til'] and st.state == 'færdig' and st.attributes['skoen_faerdig'] is False, ('under 100 %: skønnet gælder som før', st)
    await trin(2, bil=False)
    # 1.1.16 (natten 24/12): bilen holdt selv op kl. 04:45 (fuld), men skønnet manglede 1,9 kWh – Wattlas prøvede at starte hvert 5. min i seks timer, og
    # da fristen passerede, kom bilens gamle procent (hængt siden 00:10) igen som ny: 17,7 kWh til en fuld bil
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=12)).strftime('%H:%M:%S')); S('sensor.wattlas_lader_plan', 11000)
    await saet('input_number', 'number.wattlas_lader_maal', value=100)
    tændt = lambda: [k for k in kald if k[1] == 'turn_on']  # noqa: E731

    async def bil_lader(soc=50):
        S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', soc)
        await ny(**BIL); await til('fra'); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('klar')
        st = await trin(3)
        assert fysik['til'], st
        return hass.data[M.NOEGLE]

    async def fuld():  # bilen holder selv op nær målet, og tager heller ikke strøm i forsøget efter pausen
        st = await trin(25, f=0)
        assert st.state == 'bilen tager ikke imod' and st.attributes['bil_fuld'] is False, ('første stop nær målet: én chance mere (en pause er ikke fuld)', st)
        kald.clear(); st = await trin(200, f=0)
        assert tændt() and st.attributes['bil_fuld'] is True and st.attributes['rest_kwh'] == 0 and st.attributes['plan_kwh'] == 0, ('andet forsøg uden strøm: fuld', st, kald[:5])
        return st

    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0)  # skønnet: der mangler ca. 3,3 kWh til 100 % (margin 15 % × 60 = 9 kWh)
    st = await trin(25, f=0)  # (Fable-review #1) bilen holder pause nær målet (laderens laststyring, solen, bilens app): lader igen efter pausen
    kald.clear(); st = await trin(200, f=3)
    assert fysik['til'] and st.attributes['bil_fuld'] is False and tændt(), ('en pause nær målet er ikke fuld', st)
    await til('stop'); await trin(3); await til('klar'); st = await trin(25, f=0)  # tog strøm igen, så stoppede Wattlas den, og den sover nu
    kald.clear(); st = await trin(200, f=0)
    assert st.attributes['bil_fuld'] is False and tændt(), ('"nær målet" glemmes, når bilen har taget strøm igen', st)
    st = await trin(200, f=3); assert fysik['til'], st  # (lader igen efter pausen)
    s.soc = (50, float(hass.states.get('number.wattlas_lader_ladet').state) - 30.0)
    st = await fuld()
    kald.clear(); st = await trin(200, f=0)  # også efter pausen (30 min) og i en planlagt time
    assert st.state == 'færdig' and not fysik['til'] and not tændt(), ('fuld: ingen nye forsøg', st, kald[:5])
    s.frist = dt_util.now() - timedelta(seconds=1); st = await trin(3, f=0)  # fristen passerer
    assert st.state == 'færdig' and st.attributes['bil_fuld'] is True and not tændt(), ('fuld efter fristen', st)
    S('sensor.bil_soc', 90); st = await trin(3, f=0)
    assert st.attributes['bil_fuld'] is True and st.state == 'færdig', ('ny procent nær målet: stadig fuld', st)
    S('sensor.bil_soc', 70); st = await trin(40, f=3)
    assert st.attributes['bil_fuld'] is False and fysik['til'], ('bilen melder selv langt under målet: lad igen', st)
    s.soc = (70, float(hass.states.get('number.wattlas_lader_ladet').state) - 18.0); await fuld()  # holder op igen nær målet
    await til('lad_nu'); st = await trin(40, f=3)
    assert st.attributes['bil_fuld'] is False and fysik['til'], ('"Lad nu", og bilen tager strøm: ikke fuld længere', st)
    s.soc = (70, float(hass.states.get('number.wattlas_lader_ladet').state) - 18.0); await til('klar'); await fuld()
    st = await trin(2, bil=False)
    assert st.attributes['bil_fuld'] is False, ('stikket ud: ikke fuld', st)
    # (Fable-review #5/#6) ny frist, og Wattlas kan ikke se laderens stik: ikke fuld længere (bilen kan have været væk)
    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0); await fuld()
    s.stik_kendt = False; s.frist = dt_util.now() - timedelta(seconds=1); st = await trin(2, f=0)
    assert st.attributes['bil_fuld'] is False, ('ny frist uden kendt stik: ikke fuld', st)
    await trin(2, bil=False)
    # (Fable-review #8) uden bilens procent (en gæst, eller tallet mangler) regnes kWh-målet mod den opsatte bils batteri: aldrig fuld
    S('sensor.bil_soc', 'unknown'); await ny(**BIL); await til('fra'); await saet('input_number', 'number.wattlas_lader_ladet', value=15)
    await saet('input_number', 'number.wattlas_lader_kwh', value=20); await til('klar'); await trin(3)
    st = await trin(25, f=0); kald.clear(); st = await trin(200, f=0)
    assert tændt() and st.attributes['bil_fuld'] is False, ('uden procent: aldrig fuld', st)
    await trin(2, bil=False)
    # (Fable-audit #3) laderen siger selv, at den holder igen (SuspendedEVSE: laststyring, egen tidsplan): ikke bilen, aldrig fuld
    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0); fysik['status'] = 'SuspendedEVSE'
    await trin(25, f=0); kald.clear(); st = await trin(400, f=0)
    assert st.attributes['bil_fuld'] is False and tændt(), ('laderens egen pause: ikke fuld, prøv igen', st)
    fysik['status'] = None; await trin(2, bil=False)
    # (Fable-audit #5) et gammelt tal fra før starten er ikke "bilen tog strøm"
    s = await bil_lader(); await til('stop'); await trin(35); s.soc = (50, s.soc[1] - 30.0)  # (hvilen efter stoppet er ovre)
    s._ny_maaling = lambda nu: False; await til('klar'); st = await trin(3, f=3)  # laderen viser stadig det gamle tal
    assert st.attributes['ordre_a'] and fysik['til'] and not s.tog, ('startet, men tallet er ikke målt efter ordren', st)
    st = await trin(25, f=0); del s._ny_maaling
    kald.clear(); st = await trin(200, f=0)
    assert st.attributes['bil_fuld'] is False, ('gammelt tal ved starten: ikke "tog strøm", ikke fuld', st)
    await trin(2, bil=False)
    # (Fable-review #5) bilens eget stik ude (laderen viser det ikke): ikke fuld
    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0); await fuld()
    S('binary_sensor.bil_stik', 'off'); st = await trin(2); S('binary_sensor.bil_stik', 'on'); st = await trin(2)
    assert st.attributes['bil_fuld'] is False, ('bilens eget stik ude: ikke fuld', st)
    await trin(2, bil=False)
    # (Fable-review #4) et højere mål slipper "fuld", også når bilens procent er den samme
    await saet('input_number', 'number.wattlas_lader_maal', value=85)
    s = await bil_lader(); s.soc = (50, s.soc[1] - 20.0); await fuld()  # skønnet 80 %, mål 85 %
    await saet('input_number', 'number.wattlas_lader_maal', value=100); st = await trin(3, f=3)
    assert st.attributes['bil_fuld'] is False and st.attributes['rest_kwh'] > 10, ('målet hævet: ikke fuld', st)
    await trin(2, bil=False)
    # (Fable-review #7) laderen afviser start efter start (24/12: bilen fuld, "ingen ny transaktion"): pause efter tre, ikke et forsøg hvert 5. min
    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0); st = await trin(25, f=0)  # stop nær målet
    gl_lad, n = s.lader.lad, [0]

    async def afvis(a, start):
        if start:
            n[0] += 1
            raise HomeAssistantError('ingen ny transaktion')
        await gl_lad(a, start)
    s.lader.lad = afvis
    st = await trin(240, f=0)
    assert st.attributes['bil_fuld'] is True and st.state == 'færdig', ('pausen, så tre afviste starter: fuld', st)
    s.lader.lad = gl_lad; await trin(2, bil=False)
    await saet('input_number', 'number.wattlas_lader_maal', value=100)
    s = await bil_lader(); s.soc = (50, s.soc[1] - 5.0); st = await trin(25, f=0)  # langt fra målet, og laderen afviser
    s.lader.lad, gl_lad, n[0] = afvis, s.lader.lad, 0
    await trin(1080, f=0)  # 3 timer (før: et forsøg hvert 5. min = 31–36)
    assert 3 <= n[0] <= 15, ('afviste starter på 3 timer: pause efter tre i træk', n[0])
    s.lader.lad = gl_lad; await trin(2, bil=False)
    # holder den op langt fra målet (egen tidsplan, pause): ikke fuld – prøv igen efter pausen som før
    s = await bil_lader(); s.soc = (50, s.soc[1] - 5.0)  # mangler ca. 28 kWh
    st = await trin(25, f=0)
    assert st.state == 'bilen tager ikke imod' and st.attributes['bil_fuld'] is False, st
    kald.clear(); st = await trin(200, f=0)
    assert tændt() and st.attributes['bil_fuld'] is False, ('langt fra målet: nyt forsøg efter pausen, aldrig fuld', st)
    kald.clear(); st = await trin(200, f=0)
    assert tændt() and st.attributes['bil_fuld'] is False, ('langt fra målet: stadig forsøg', st)
    # tog bilen strøm, før Wattlas selv stoppede den, tæller det ikke: den holdt ikke selv op
    s = await bil_lader(); s.soc = (50, s.soc[1] - 30.0)
    await til('stop'); await trin(3); await til('klar'); st = await trin(60, f=0)
    assert st.state == 'bilen tager ikke imod' and st.attributes['bil_fuld'] is False, ('stoppet af Wattlas, så ingen strøm: ikke fuld', st)
    await trin(2, bil=False)
    # har bilen aldrig taget strøm (sover), er den ikke fuld
    S('binary_sensor.bil_stik', 'on'); S('sensor.bil_soc', 99)
    await ny(**BIL); await til('fra'); await saet('input_number', 'number.wattlas_lader_ladet', value=0); await til('klar')
    st = await trin(25, f=0)
    assert st.state == 'bilen tager ikke imod' and st.attributes['bil_fuld'] is False, ('aldrig taget strøm: ikke fuld', st)
    await trin(2, bil=False)
    # en ny frist med bilen i laderen: bilens sidste procent og det ladede siden huskes (før: den gamle procent igen, det ladede væk)
    s = await bil_lader(); await saet('input_number', 'number.wattlas_lader_ladet', value=25); r1 = (await trin(7)).attributes['rest_kwh']
    assert 7.5 < r1 < 8.4, r1  # 50 → 100 % = 33,3 kWh, 25 ladet siden procenten
    await til('stop'); await trin(2); s.frist = dt_util.now() - timedelta(seconds=1); await trin(2)
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 0 and s.soc[0] == 50, ('fristen: det ladede nulstillet, procenten husket', s.soc)
    await til('klar'); st = await trin(7)
    assert abs(st.attributes['rest_kwh'] - r1) < 0.3, ('det ladede siden procenten huskes over fristen', r1, st.attributes['rest_kwh'])
    st = await trin(2, bil=False); S('binary_sensor.bil_stik', 'on'); st = await trin(3, bil=True)
    assert abs(st.attributes['rest_kwh'] - 50 / 100 * 60 / 0.9) < 0.2, ('stikket ud og i: procenten forfra', st)
    # (Fable-review #6) kan Wattlas ikke se stikket, kan bilen have været væk: fristen begynder forfra som før
    await saet('input_number', 'number.wattlas_lader_ladet', value=25); await trin(3); s.stik_kendt = False
    await til('stop'); await trin(2); s.frist = dt_util.now() - timedelta(seconds=1); await trin(2)
    await til('klar'); st = await trin(3)
    assert abs(st.attributes['rest_kwh'] - 50 / 100 * 60 / 0.9) < 0.3, ('stikket ukendt: forfra ved fristen', st)
    await trin(2, bil=False)
    await saet('input_number', 'number.wattlas_lader_maal', value=80)
    print('1.1.16: bilen holder selv op = fuld, procenten huskes over fristen: OK')
    # 18/12: laderens egen måling pr. fase. Husets faser er ens (som en inverter, der udligner), så skævheden ses aldrig – én fase målt af
    # laderen giver bilen hele sin egen strøm tilbage i pladsen; tre faser målt: som før
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=12)).strftime('%H:%M:%S'))
    await ny(); await til('lad_nu'); st = await trin(8, f=1)
    uden = st.attributes['plads_a']; assert st.attributes['faser_maalt'] is None, st
    s = hass.data[M.NOEGLE]; s.fase_e = 'sensor.lader_a_faser'
    S('sensor.lader_a_faser', 16, {'unit_of_measurement': 'A', 'L1': 16.0, 'L2': 0, 'L3': 0}); await trin(7, f=1); st = await trin_raa()
    assert st.attributes['faser_maalt'] == 1 and s.en_fase_n >= 3 and st.attributes['plads_a'] > uden + 8, ('én fase målt: hele bilens strøm tælles', uden, st)
    S('sensor.lader_a_faser', 16, {'unit_of_measurement': 'A', 'L1': 5.3, 'L2': 5.3, 'L3': 5.4}); st = await trin(7, f=1)
    assert st.attributes['faser_maalt'] == 3 and s.en_fase_n == 0, ('tre faser målt: låsen slippes straks', st)
    # en måling, der ikke passer med laderens effekt, mangler en fase eller ikke er et tal, gælder ikke (og stopper intet)
    for a in ({'L1': 16.0, 'L2': 0, 'L3': 0, 'f': 3}, {'L1': 16.0, 'f': 1}, {'L1': 16.0, 'L2': 'nan', 'L3': 'nan', 'f': 3}):
        f = a.pop('f'); S('sensor.lader_a_faser', 16, {'unit_of_measurement': 'A', **a}); st = await trin(7, f=f)
        assert st.attributes['faser_maalt'] is None and fysik['til'], (a, st)
    S('sensor.lader_a_faser', 16, {'unit_of_measurement': 'A', 'L1': 16.0, 'L2': 0, 'L3': 0}); st = await trin(7, f=1)
    assert st.attributes['faser_maalt'] == 1, ('en frisk måling gælder igen', st)
    hass.states.async_set('sensor.lader_a_faser', '16', {'unit_of_measurement': 'A', 'L1': 16.0, 'L2': 0, 'L3': 0}, timestamp=dt_util.utcnow().timestamp() - 600)
    st = await trin_raa()
    assert st.attributes['faser_maalt'] is None, ('en gammel måling gælder ikke', st)
    # (Fable-review 1.1.13 #1) bilen på én fase (låst), ordren sænket til 10 A, men laderens måling er stadig den gamle 16 A: loftet over den
    # gamle måling regnes med én fase (10 A), ikke tre (30 A) – ellers ville pladsen blive 6 A for stor. Fasen har 10 A hus + 10 A bil, grænse 23 A
    await ny(); await til('lad_nu'); await trin(4, f=1)
    s = hass.data[M.NOEGLE]; s.fase_e = 'sensor.lader_a_faser'; s._ny_maaling = lambda nu: False
    s.sendt, s.haevet, s.en_fase_n, fysik['a'] = 10, False, 5, 10
    hoejst = 0
    for n in range(12):  # fase 1 = 10 A hus + bilens rigtige strøm (ordren); laderens måling står på de gamle 16 A
        S('sensor.lader_a_faser', 16, {'unit_of_measurement': 'A', 'L1': 16.0, 'L2': 0, 'L3': 0})
        S('sensor.lader_w', 16 * 230, {'unit_of_measurement': 'W'}); S('sensor.wattlas_elbil_effekt', 16 * 230)
        for i, a in ((1, 10 + fysik['a']), (2, 10), (3, 10)):
            S(f'sensor.emhass_m_external_ct_w_l{i}', a * 230); S(f'sensor.maaler_l{i}', a * 230, {'unit_of_measurement': 'W'})
        S('sensor.emhass_m_grid_out_total_power', (30 + fysik['a']) * 230)
        st = await trin_raa(); hoejst = max(hoejst, fysik['a'])
    assert s.en_fase_n >= 3 and hoejst <= 13, ('én fase: ingen plads ud over den, der findes (23 − 10 = 13 A)', hoejst, st)
    del s._ny_maaling
    await ny(**BIL); await til('klar'); await trin(2, bil=False)  # (tilbage til bilen i HA for resten)
    assert hass.states.get('switch.wattlas_lader_tur').state == 'off', 'bilen er kørt: slået fra'
    for e, s, hvorfor in (('sensor.bil_soc', 99, 'fuld'), ('binary_sensor.bil_stik', 'off', 'bilens eget stik er ude')):
        S('sensor.bil_soc', 50); S('binary_sensor.bil_stik', 'on'); await trin(2, bil=True)
        await hass.services.async_call('switch', 'turn_on', {'entity_id': 'switch.wattlas_lader_tur'}, blocking=True)
        await trin(2)
        assert hass.states.get('switch.wattlas_lader_tur').state == 'on', 'bilen er i laderen og ikke fuld: bliver på'
        S(e, s); await trin(2)
        assert hass.states.get('switch.wattlas_lader_tur').state == 'off', hvorfor
    S('binary_sensor.bil_stik', 'on')
    # gratis sol i "klar til tid" uden for planens timer – op til solens grænse, aldrig under "lad til"
    S('sensor.wattlas_lader_plan', 0); S('sensor.bil_soc', 85)
    await saet('input_number', 'number.wattlas_lader_sol_maal', value=90)
    await ny(**BIL); await til('klar'); st = await trin(3, sol=0)
    assert not fysik['til'] and st.state == 'færdig', ('ingen sol, målet nået', st)
    st = await trin(12, sol=8000)
    assert fysik['til'] and st.attributes['ordre_a'] == 9, ('8000 W sol − 1500 W hus = 9 A', st)
    S('sensor.bil_soc', 90); st = await trin(3, sol=8000)
    assert not fysik['til'], ('solens grænse nået', st)
    await saet('input_number', 'number.wattlas_lader_sol_maal', value=50); S('sensor.bil_soc', 85); st = await trin(3, sol=8000)
    assert not fysik['til'], ('solens grænse under "lad til" (80 %) tæller som "lad til"', st)
    S('sensor.bil_soc', 70); st = await trin(40, sol=8000)  # efter et stop hviler laderen 5 min
    assert fysik['til'], ('70 % < "lad til" 80 %: solen lader, selv om "sol op til" står lavere', st)
    # planen lader husbatteriet med 3 kW af solen: det er ikke overskud (8000 − 1500 − 3000 W = 5 A < 6 A)
    S('number.emhass_plan_batteri_w', -3000); st = await trin(12, sol=8000)
    assert fysik['til'], ('styringen er slået fra: en gammel planværdi tæller ikke', st)
    for e in ('switch.emhass_styring_aktiv', 'switch.emhass_har_overtaget', 'switch.emhass_plan_gyldig'):
        S(e, 'on')
    st = await trin(12, sol=8000)
    assert not fysik['til'], ('husbatteriet får sin sol først', st)
    S('number.emhass_plan_batteri_w', 0)
    for e in ('switch.emhass_styring_aktiv', 'switch.emhass_har_overtaget', 'switch.emhass_plan_gyldig'):
        S(e, 'off')
    # "Kun sol": som før – til bilen selv stopper, uanset "sol op til"
    S('sensor.bil_soc', 95); await til('sol'); st = await trin(40, sol=8000)
    assert fysik['til'], ('Kun sol stopper ikke ved "sol op til"', st)
    await til('klar')
    await saet('input_number', 'number.wattlas_lader_sol_maal', value=100); S('sensor.bil_soc', 50)
    fysik['sol'] = 0
    S('sensor.wattlas_lader_plan', 0)
    print('Bilen i HA: OK')

    # 1.1.12: plug-in-hybrid – "klar til tid" kun når strømmen er billigere end benzin, heller ikke for at nå fristen
    HY = {'bil_el': 25.0, 'bil_benzin': 7.0}  # 13 kr./l × 7 l × 0,9 ÷ 25 kWh = 3,28 kr./kWh
    KOEB, SALG, RES = 'sensor.emhass_ui_koebspris', 'sensor.emhass_ui_salgspris', 'number.wattlas_lader_reserve'
    om = lambda t: S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=t)).strftime('%H:%M:%S'))  # noqa: E731
    await saet('number', 'number.wattlas_lader_benzinpris', value=13)
    await saet('number', 'number.wattlas_lader_ladet', value=0)
    om(12); S('sensor.wattlas_lader_plan', 11000); S(KOEB, 3.28); S(SALG, 0.5)
    await ny(**BIL, **HY); await til('klar'); st = await trin(2)
    assert fysik['til'] and st.attributes['maks_kr'] == 3.28, ('på grænsen: lader', st)
    S(KOEB, 3.29); st = await trin(2)
    assert not fysik['til'] and st.state == M.BENZIN_GRUND and st.attributes['ordre_a'] == 0, ('over grænsen: stop, også i planens timer', st)
    S('switch.wattlas_netladning', 'on'); await trin(2)
    assert float(hass.states.get(RES).state) == 0, 'husbatteriet viger ikke for en bil, der venter på prisen'
    S('switch.wattlas_netladning', 'off')
    om(1); st = await trin(40)
    assert not fysik['til'] and st.state == M.BENZIN_GRUND and st.attributes['noed'] is False, ('fristen nås ikke: stadig ikke i dyre timer', st)
    S(KOEB, 1.0); await trin(40); assert fysik['til']
    S(KOEB, 'unavailable'); n_kald = len(kald); st = await trin(10)
    assert fysik['til'] and len(kald) == n_kald, ('100 s uden pris: den seneste gælder, ingen stop og start', st)
    S(KOEB, 9.0); st = await trin(1); assert not fysik['til'], ('en kendt dyr pris stopper med det samme', st)
    S(KOEB, 1.0); await trin(40); assert fysik['til']
    for pris in ('unavailable', 'unknown', 'nan'):
        S(KOEB, pris); st = await trin(14)
        assert not fysik['til'] and st.state == M.PRIS_GRUND, ('ukendt pris: ingen ladning, og det siges', pris, st)
    S(KOEB, 1.0); S('sensor.wattlas_lader_plan', 0); st = await trin(40)
    assert fysik['til'], ('billigt og kort tid: lader uden for planens timer som ellers', st)
    S(KOEB, 9.0); await til('lad_nu'); st = await trin(40)
    assert fysik['til'] and st.state != M.BENZIN_GRUND, ('Lad nu: uanset prisen', st)
    # solen: gratis kun når den ikke kan sælges for mere, end benzinen koster
    om(12); await til('stop'); await trin(3); await til('klar'); st = await trin(40, sol=8000)
    assert fysik['til'], ('sol til en lav salgspris lader, selv om købsprisen er høj', st)
    S(SALG, 3.5); st = await trin(3, sol=8000)
    assert not fysik['til'], ('solen sælges for mere, end benzinen koster', st)
    S(SALG, 0.5)
    # tilskuddet i solladning er strøm fra nettet: kun når den er billigst
    await saet('number', 'number.wattlas_lader_tilskud_w', value=6000); await til('sol'); st = await trin(40, sol=2000)
    assert not fysik['til'], ('intet tilskud i dyre timer', st)
    S(KOEB, 1.0); st = await trin(40, sol=2000)
    assert fysik['til'], ('tilskud i billige timer', st)
    await saet('number', 'number.wattlas_lader_tilskud_w', value=0); fysik['sol'] = 0
    # ikke en hybrid: prisen bruges ikke
    S(KOEB, 99); S('sensor.wattlas_lader_plan', 11000)
    await ny(**BIL); await til('klar'); st = await trin(3)
    assert fysik['til'] and st.attributes['maks_kr'] is None, ('ikke en hybrid: som før', st)
    print('Plug-in-hybrid (grænse, frist, ukendt pris, Lad nu, sol, tilskud, ikke en hybrid): OK')

    # bilen er hjemme: stikket kan også sidde i en lader på arbejdet
    HJ = {**BIL, 'bil_hjem': 'device_tracker.bil'}
    S('sensor.bil_soc', 50); S('device_tracker.bil', 'home'); await ny(**HJ); await til('klar')
    assert (await trin(2)).attributes['bil_soc'] == 50
    s = hass.data[M.NOEGLE]; foer = s.soc
    S('device_tracker.bil', 'unavailable'); s._bil(True, 99.0)
    assert s.soc == foer, 'et kort udfald nulstiller ikke'
    for ude in ('not_home', 'Arbejde'):
        S('device_tracker.bil', 'home'); await trin(2); foer = s.soc
        S('device_tracker.bil', ude); st = await trin(12)
        assert st.attributes['bil_soc'] == 50 and s.soc == foer, ('et hop på to minutter nulstiller ikke', ude, st)
        S('sensor.bil_soc', 60); await trin(1); assert s.soc == foer, 'et nyt tal bruges først, når den er hjemme igen'
        S('sensor.bil_soc', 50)
        S('device_tracker.bil', 'home'); await trin(1); S('device_tracker.bil', ude); await trin(12)
        assert s.soc == foer, 'uret begynder forfra'
        assert (await trin(14)).attributes['bil_soc'] is None and s.soc[0] is None, ('ude: bilens tal bruges ikke', ude)

    # 1.1.18: bilen er kørt, men laderen melder stadig, at den sidder i (28/12: "Finishing" i otte timer – 61 kWh i planen og starter hvert 5. min)
    ST = {**HJ, 'bil_stik': 'binary_sensor.kabel'}
    assert M.VAEK_S == 300; M.VAEK_S = 0
    async def sat_i(**k):
        S('binary_sensor.kabel', 'on'); S('device_tracker.bil', 'home'); S('sensor.bil_soc', 100); S('sensor.wattlas_lader_plan', 0)
        await ny(**ST); await til('klar'); st = await trin(2, status='Finishing', **k)
        assert st.attributes['tilsluttet'] is True and st.attributes['bil_soc'] == 100, st
    async def koert():
        await sat_i(); S('binary_sensor.kabel', 'off'); S('sensor.wattlas_lader_plan', 11000); S('device_tracker.bil', 'not_home'); st = await trin(2)
        assert st.attributes['tilsluttet'] is False and not fysik['til'] and st.state == 'frakoblet', ('kørt: laderen hænger', st)
    await sat_i(); S('sensor.bil_soc', 50); S('binary_sensor.kabel', 'off'); S('sensor.wattlas_lader_plan', 11000)
    st = await trin(40); assert st.attributes['tilsluttet'] is True and fysik['til'], ('hjemme: et falsk "ude" fra bilen må ikke lade den stå uden strøm', st)
    await koert(); kald.clear()
    for kabel, hjem in (('off', 'not_home'), ('off', 'home'), ('on', 'Arbejde'), ('unavailable', 'not_home'), ('off', 'unavailable')):
        S('binary_sensor.kabel', kabel); S('device_tracker.bil', hjem); st = await trin(40)
        assert st.attributes['tilsluttet'] is False and not any(k[1] == 'turn_on' for k in kald), ('væk hele turen', kabel, hjem, st)
    S('sensor.bil_soc', 5); S('device_tracker.bil', 'home'); S('binary_sensor.kabel', 'on'); st = await trin(40)
    assert st.attributes['tilsluttet'] is True and fysik['til'] and st.attributes['bil_soc'] == 5, ('hjemme og sat i igen: lader, også når laderen intet nyt har meldt', st)
    for hjem in ('unavailable', 'unknown'):  # placeringen mangler: hellere en bil for meget i planen end en, der ikke lades
        await koert(); S('device_tracker.bil', hjem); S('binary_sensor.kabel', 'on'); assert (await trin(2)).attributes['tilsluttet'] is True, hjem
    await koert(); st = await trin(40, status='Preparing')
    assert st.attributes['tilsluttet'] is True and fysik['til'], ('laderen melder noget nyt: en gæst, der lader', st)
    await koert(); await til('lad_nu'); st = await trin(40)
    assert fysik['til'] and st.attributes['tilsluttet'] is True, ('Lad nu er brugerens eget valg', st)
    await sat_i(); await til('lad_nu'); S('sensor.bil_soc', 60); await trin(40); assert fysik['til']
    S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home'); st = await trin(3)
    assert st.attributes['tilsluttet'] is True and fysik['til'], ('laderen giver strøm: en bil sidder i', st)
    await sat_i(); S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'unavailable'); assert (await trin(3)).attributes['tilsluttet'] is True, 'placeringen mangler'
    await sat_i(); S('binary_sensor.kabel', 'unavailable'); S('device_tracker.bil', 'not_home')
    assert (await trin(3)).attributes['tilsluttet'] is True, 'et udfald i bilens data er ikke en bil, der er kørt'
    # en gæst i laderen, mens din egen bil tages ud et andet sted, eller kun står hjemme
    for kabel, hjem in (('on', 'Arbejde'), ('off', 'home'), ('on', 'unavailable')):
        S('binary_sensor.kabel', kabel); S('device_tracker.bil', hjem); await ny(**ST); await til('klar'); await trin(2, status='Finishing')
        S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home')
        assert (await trin(3)).attributes['tilsluttet'] is True, ('gæsten bliver', kabel, hjem)
    S('binary_sensor.kabel', 'on'); await ny(**{**ST, 'bil_hjem': None}); await til('klar'); await trin(2, status='Finishing')
    S('binary_sensor.kabel', 'off'); assert (await trin(3)).attributes['tilsluttet'] is True, 'uden bilens placering: som før'
    await sat_i(); await til('lad_nu'); await trin(2); await til('lad_nu'); S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home'); fysik['til'] = False; st = await trin(2, bil=False)
    assert st.attributes['tilsluttet'] is False and hass.states.get('select.wattlas_lader_tilstand').state == 'klar', ('kørt under Lad nu: tilbage til Auto', st)
    # laderen meldte noget nyt lige før, bilen sagde "ude" (en gæst sat i, mens bilens tal var forsinket): laderen gælder
    M.VAEK_S = 300; await sat_i(); S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home')
    assert (await trin(3)).attributes['tilsluttet'] is True
    M.VAEK_S = 0
    # laderen giver strøm, uden at dens status skifter: der sidder en bil i, også når den bliver færdig
    await koert(); S('sensor.wattlas_lader_plan', 0); fysik['til'] = True; st = await trin()
    assert st.attributes['tilsluttet'] is True and st.attributes['effekt_w'] > 1000, st
    fysik['til'] = False; assert (await trin(3)).attributes['tilsluttet'] is True, 'gæsten er kun færdig'
    # bilens tal hænger: laderen meldte "fri", mens bilen stadig sagde "sat i" – så er det en gæst, der sidder i nu
    await sat_i(); assert (await trin(2, status='Available')).attributes['tilsluttet'] is False
    S('sensor.wattlas_lader_plan', 11000); await trin(2, status='Finishing')
    S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home'); st = await trin(40)
    assert st.attributes['tilsluttet'] is True and any(k[1] == 'turn_on' for k in kald), ('gæsten lades', st)
    # din egen bil blev sat i længe før laderen fik en bil: den lader et andet sted hjemme, og en anden bil sidder i laderen
    for samtidig in (1e-9, 1800):
        M.SAMTIDIG_S = samtidig; S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'home'); S('sensor.bil_soc', 50); S('sensor.wattlas_lader_plan', 0)
        await ny(**ST); await til('klar'); await trin(2, status='Available'); S('binary_sensor.kabel', 'on'); await trin(2, status='Preparing'); await trin(2, status='Finishing')
        S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home'); st = await trin(3)
        assert st.attributes['tilsluttet'] is (samtidig < 1), (samtidig, st)
    # meldes laderen fri bagefter, er bilen ikke længere "kørt" – laderens stik er kendt nu
    s = hass.data[M.NOEGLE]; assert s.vaek; s.stik_kendt = False; await trin(2, status='Available'); assert s.vaek is None and s.stik_kendt is True
    # en lader, hvis "fri" Wattlas ikke kender: at bilen er kørt, gør ikke laderens stik kendt
    fysik['status'] = 'Finishing'; await sat_i(); hass.data[M.NOEGLE].stik_kendt = False; S('binary_sensor.kabel', 'off'); S('device_tracker.bil', 'not_home'); st = await trin(2)
    assert st.attributes['tilsluttet'] is False and hass.data[M.NOEGLE].stik_kendt is False, 'stikket er kendt fra laderen, ikke fra bilen'
    fysik['status'] = None; S('device_tracker.bil', 'home'); S('sensor.bil_soc', 50); S('binary_sensor.kabel', 'on'); S('sensor.wattlas_lader_plan', 0)
    print('Bilen kørt, mens laderen hænger på "sat i": OK')

    # laderen melder selv en fejl: den startes ikke, det siges, og det ladede huskes
    await ny(); await til('lad_nu'); await trin(20); ladet = float(hass.states.get('number.wattlas_lader_ladet').state)
    assert fysik['til'] and ladet > 0
    S('switch.wattlas_netladning', 'on')
    st = await trin(3, laderfejl=True)
    assert st.state == M.FEJL_GRUND and st.attributes['ordre_a'] == 0 and not fysik['til'], st
    assert st.attributes['tilsluttet'] is not False and float(hass.states.get('number.wattlas_lader_ladet').state) >= ladet, 'ikke som en bil, der er kørt'
    assert float(hass.states.get(RES).state) == 0, 'husbatteriet viger ikke for en lader med fejl'
    S('switch.wattlas_netladning', 'off')
    kald.clear(); st = await trin(40)
    assert not any(k[1] == 'turn_on' for k in kald) and st.state == M.FEJL_GRUND, (kald, st)
    await til('fra'); await trin(2); kald.clear(); st = await trin(3)  # (brugerens egen strøm er givet tilbage én gang, som altid)
    assert st.state == M.FEJL_GRUND and not kald and st.attributes['ordre_a'] is None, ('Slip: kun vist, laderen røres ikke', kald, st)
    await til('lad_nu'); st = await trin(40, laderfejl=False)
    assert fysik['til'] and st.state != M.FEJL_GRUND, ('fejlen væk: lader igen af sig selv', st)
    # afviser laderen også stop, mens fejlen står på, lades der igen efter den almindelige hvile – ikke først efter "bilen tager ikke imod" (30 min)
    for n in range(27, 33):  # (fejlen går væk lige før, samtidig med og lige efter, at hvilen fra dens første trin er omme)
        await ny(); await til('lad_nu'); await trin(40); assert fysik['til']
        await trin(1, laderfejl=True, fejl=True); fysik['til'] = False; await trin(n); st = await trin(40, laderfejl=False, fejl=False)
        assert fysik['til'] and st.state not in (M.FEJL_GRUND, 'bilen tager ikke imod'), ('afvist stop under fejlen', n, st)
    # OCPP: HA viser den sidste effekt videre under fejlen. Den må hverken tælles med eller ligne en lader uden for målingen
    s = hass.data[M.NOEGLE]; d = s.d; s.d = {**d, 'slags': 'ocpp'}
    S('sensor.lader_w', 7000, {'unit_of_measurement': 'W'}); S('sensor.lader_status', 'Charging')
    assert s._effekt() == 7000
    S('sensor.lader_status', 'Faulted'); assert s._effekt() == 0, 'hænger fra før fejlen'
    S('sensor.lader_w', 6990, {'unit_of_measurement': 'W'}); assert s._effekt() == 6990, 'ny måling under fejlen: den trækker stadig strøm'
    s.d = {**d, 'slags': 'entiteter'}; S('sensor.lader_w', 7000, {'unit_of_measurement': 'W'}); S('sensor.lader_status', 'Charging'); S('sensor.lader_status', 'fault')
    assert s._effekt() == 7000 and s.melder_fejl(), 'kun OCPP'
    s.d = d
    S('sensor.wattlas_lader_plan', 0); S(KOEB, 1.0)
    print('Bilen hjemme og laderens egen fejl: OK')

    # Solladning med tilskud: 3000 W sol − 1500 W hus = 2 A (for lidt); + 3000 W tilskud = 6 A. Tilskuddet gælder ikke "Klar til tid"
    await ny(); await til('sol'); st = await trin(3, sol=3000)
    assert not fysik['til'], ('uden tilskud: for lidt sol', st)
    await saet('input_number', 'number.wattlas_lader_tilskud_w', value=3000); st = await trin(40, sol=3000)
    assert fysik['til'] and st.attributes['ordre_a'] == 6, ('sol + tilskud = 6 A', st)
    assert (st.attributes['min_a'], st.attributes['graense_a'], st.attributes['w_pr_a']) == (6, 32, 3 * 230), st  # kortets skøn regnes af dem
    S('sensor.wattlas_lader_plan', 0); await saet('input_number', 'number.wattlas_lader_ladet', value=25)  # færdig: kun gratis sol
    await til('klar'); st = await trin(3, sol=3000)
    assert not fysik['til'], ('Klar til tid tager ikke tilskuddet', st)
    await saet('input_number', 'number.wattlas_lader_tilskud_w', value=0); await saet('input_number', 'number.wattlas_lader_ladet', value=0)
    # en bil, der kun lader på én fase: 6 A er 1380 W, ikke 4140 W. Starten regner forsigtigt med tre faser ((4000 − 1500 + 2000) W / 690 = 6 A),
    # derefter med den ene, der måles: 4500 W / 230 V = 19 A → højeste strøm 16 A
    await ny(); fysik['f'] = 1; await til('sol'); await saet('input_number', 'number.wattlas_lader_tilskud_w', value=2000)
    st = await trin(40, sol=4000)
    assert fysik['til'] and st.attributes['ordre_a'] == 16, ('én fase: solen regnes pr. målt fase', st)
    await saet('input_number', 'number.wattlas_lader_tilskud_w', value=0); fysik['f'] = 3
    fysik['sol'] = 0
    print('Solladning med tilskud: OK')
    # 1.1.0 batterisalg (inv. 7): mens Wattlas sælger fra batteriet, er husets måling upålidelig (målt 46–69 W) – intet soloverskud til bilen
    S('switch.wattlas_batterisalg_aktiv', 'on')
    await ny(); await til('sol'); st = await trin(40, sol=8000)
    assert not fysik['til'], ('batterisalg: ingen solladning', st)
    S('switch.wattlas_batterisalg_aktiv', 'off'); st = await trin(40, sol=8000)
    assert fysik['til'], ('salget slut: solladning igen', st)
    await til('fra'); fysik['sol'] = 0
    print('Solladning under salg fra batteriet: OK')

    # knapper, valg, omvendt kontakt, kun 0 A og OCPP
    await ny(til_fra=None, start='button.start', stop='button.stop'); await til('lad_nu'); await trin(2)
    assert fysik['til']
    await til('stop'); await trin(2)
    assert not fysik['til']
    await ny(til_fra='select.frc', til_valg='2', fra_valg='1'); await til('lad_nu'); await trin(2)
    assert fysik['til']
    await til('stop'); await trin(2)
    assert not fysik['til']
    await ny(omvendt=True); fysik['omvendt'] = True; await til('lad_nu'); await trin(2)
    assert fysik['til'] and kald[-1][1] == 'turn_off', kald
    await til('stop'); await trin(2)
    assert not fysik['til']
    await ny(til_fra=None); fysik['til'] = True; await til('lad_nu'); await trin(3); await til('stop'); await trin(3)
    assert fysik['a'] == 0
    S('sensor.tx', '41'); fysik['tx'] = True  # HA viser stadig det gamle nummer, bilen lader ikke
    await ny(slags='ocpp', strom=None, transaktion='sensor.tx', devid='lader'); await til('lad_nu'); await trin(3)
    assert [k[:2] for k in kald] == [('homeassistant', 'turn_on'), ('ocpp', 'set_charge_rate')] and fysik['til'], kald
    S('sensor.tx', '0')  # HA glemmer nummeret (som efter RemoteStop), men laderen lader videre
    await til('stop'); await trin(3)
    assert not fysik['til'] and not any(k[1] == 'turn_off' for k in kald), 'stop = 0 A på det huskede nummer, aldrig stop-kontakten'
    S('sensor.tx', '42')  # en lader, hvor 0 A kun pauser: transaktionen fortsætter
    await til('fra'); await trin()
    assert kald[-1][0] == 'ocpp' and fysik['ocpp_lim'] == 16, ('fra: strømmen tilbage på transaktionen', kald[-1], fysik)
    n = len(kald); await trin(6)
    assert len(kald) == n, 'stoppet er stoppet'
    # en lader, der kun pauser ved 0 A: samme transaktion genoptages med grænsen, uden ny start
    await ny(slags='ocpp', strom=None, transaktion='sensor.tx', devid='lader'); S('sensor.tx', '42'); await til('lad_nu')
    hass.data[M.NOEGLE]._effekt, hass.data[M.NOEGLE].lader._status = (lambda: 0.0), (lambda: 'suspendedevse')
    await trin(2)
    assert [k[0] for k in kald] == ['ocpp'], kald
    fysik['tx'] = False
    print('Knapper, valg, omvendt, 0 A og OCPP: OK')

    # skygge slået til midt i en ladning: laderen slippes (brugerens egen strøm tilbage) og vises kun
    await ny(); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2)
    assert fysik['a'] == 16
    S('switch.wattlas_skygge', 'on'); await trin(2)
    assert fysik['a'] == 13 and hass.data[M.NOEGLE].sendt is None, ('skygge slipper laderen', fysik)
    S('switch.wattlas_skygge', 'off')
    # … fejler slippet (sky-udfald), prøves det igen næste trin – laderen bliver ikke stående på Wattlas' strøm (audit 4/12 C4)
    await ny(); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2)
    fysik['fejl'] = True; S('switch.wattlas_skygge', 'on'); await trin(2)
    assert fysik['a'] == 16 and hass.data[M.NOEGLE].sendt is not None, ('slippet fejlede: huskes', fysik)
    fysik['fejl'] = False; await trin(1)
    assert fysik['a'] == 13 and hass.data[M.NOEGLE].sendt is None, ('slippet prøvet igen', fysik)
    S('switch.wattlas_skygge', 'off')
    # … og ved deaktivering (ingen næste styring prøver igen): besked om at give laderen fri selv
    noter = []

    async def note(c):
        noter.append(c.data)
    hass.services.async_register('persistent_notification', 'create', note)
    await ny(); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2)
    fysik['fejl'] = True; await M.afslut(hass, fjern=True); fysik['fejl'] = False
    assert noter and 'laderens app' in noter[-1]['message'], noter
    # kan kun tændes og slukkes: opsætningens strøm gælder, ikke appens tal
    await ny(strom=None, maks_a=16); await saet('input_number', 'number.wattlas_lader_maks_a', value=10); await til('lad_nu')
    st = await trin(2, hus=2600)  # plads til 10 A, men ikke til de 16 A, laderen trækker
    assert not fysik['til'] and st.attributes['fast_a'] is True, st
    assert st.attributes['hold_kan'] is True, 'kontakten "Kun fra elnettet" vises'
    await saet('input_number', 'number.wattlas_lader_maks_a', value=16)
    # aldrig over opsætningens højeste, selv om appens tal står højere
    await ny(maks_a=13); await saet('input_number', 'number.wattlas_lader_maks_a', value=20); await til('lad_nu'); await trin(2)
    assert fysik['a'] == 13, fysik
    assert float(hass.states.get('number.wattlas_lader_maks_a').state) == 13, 'appens tal sættes tilbage til den grænse, der gælder'
    await saet('input_number', 'number.wattlas_lader_maks_a', value=16)
    # kun strøm-tal: tallet står allerede på 0, men laderen trækker – vagten skriver igen
    await ny(til_fra=None); await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    fysik['adlyd_a'] = False; fysik['a'] = 16; fysik['til'] = True; n = sum(k[0] == 'number' for k in kald)
    await trin(8)
    assert sum(k[0] == 'number' for k in kald) > n + 1, ('stop sendes igen, også når tallet står på 0', kald[-4:])
    fysik['adlyd_a'] = True
    # en sænkning, der ikke kommer igennem: stop straks
    await ny(); await til('lad_nu'); await trin(2); fysik['fejl'] = True
    await trin(1, hus=2400)
    fysik['fejl'] = False
    assert ('homeassistant', 'turn_off', 'switch.lader', None) in kald and hass.data[M.NOEGLE].sendt == 0, kald
    # … og kommer stoppet heller ikke igennem (et udfald), sendes det igen, så snart laderen svarer
    await ny(); await til('lad_nu'); await trin(2); fysik['fejl'] = True
    await trin(1, hus=2400); fysik['fejl'] = False; n = len(kald)
    await trin(1)
    assert ('homeassistant', 'turn_off', 'switch.lader', None) in kald[n:], ('stop igen efter udfaldet', kald[n:])
    # OCPP uden kendt transaktion (fx efter en genstart), mens laderen lader: ikke "stoppet" – fejl, så det prøves igen
    o = M.Ocpp(hass, {'status': 'sensor.ocpp_st', 'transaktion': 'sensor.ocpp_tx', 'devid': 'lader'})
    S('sensor.ocpp_tx', '0'); S('sensor.ocpp_st', 'Charging')
    try:
        await o.stop(); raise AssertionError('OCPP-stop uden transaktion skal fejle, mens den lader')
    except HomeAssistantError:
        pass
    S('sensor.ocpp_st', 'Available'); await o.stop()  # står stille: intet at stoppe
    S('sensor.ocpp_st', 'SuspendedEVSE'); await o.stop()  # pausen efter 0 A: ingen falsk fejl
    # én fase på en trefaset lader: "klar" regner ud fra det målte (11 A × 230 V, ikke × 3)
    await saet('number', 'number.wattlas_lader_bil_w_pr_a', value=0)  # (ingen bil husket)
    await ny(); await til('lad_nu'); await trin(2)
    S('sensor.lader_w', 16 * 230, {'unit_of_measurement': 'W'}); st = await trin_raa()
    assert st.attributes['p_maks_w'] < 4000, ('én fase', st.attributes['p_maks_w'])
    # Easee: kun den dynamiske grænse (aldrig resume, der nulstiller den); slip giver grænsen tilbage. 'pause' har sat 0, så tallet 0 fejler – det er ikke en fejl
    await ny(slags='easee', enhed='dev1', strom=None, til_fra=None); fysik['easee'] = []
    await til('lad_nu'); await trin(); await til('stop'); await trin()
    assert hass.data[M.NOEGLE].fejl == 0, 'tallet stod der allerede: ikke en fejl fra laderen'
    await til('fra'); await trin()
    assert fysik['easee'] == [('set_charger_dynamic_limit', 16), ('action_command', 'pause'), ('set_charger_dynamic_limit', 0), ('set_charger_dynamic_limit', 32)], fysik['easee']
    i = fysik['easee'].index(('action_command', 'pause'))
    assert fysik['easee'][i + 1] == ('set_charger_dynamic_limit', 0), ('Easee-stop: også 0 A', fysik['easee'])
    # laderen kører højere, end den fik besked på (22 A mod 16, stadig under fasegrænsen på 23): vagten på den målte effekt sender pause
    await ny(slags='easee', enhed='dev1', strom=None, til_fra=None); fysik.update(easee=[], easee_a=None, hus=0)
    await til('lad_nu'); await trin(3)
    assert fysik['easee'] == [('set_charger_dynamic_limit', 16)] and fysik['til'], fysik['easee']
    fysik['a'] = 22
    for _ in range(12):
        await trin()
    assert fysik['easee'][-2:] == [('action_command', 'pause'), ('set_charger_dynamic_limit', 0)] and problem('lader_over_graense') and not fysik['til'], ('over grænsen: stop, og ikke start igen', fysik['easee'])
    # huset bruger mere, men HA viser allerede det lavere tal (gammelt), så sænkningen sendes ikke: så stoppes laderen i samme trin
    await ny(slags='easee', enhed='dev1', strom=None, til_fra=None); fysik.update(easee=[], easee_a=None)
    await til('lad_nu'); await trin(3); fysik['easee'].clear(); fysik['easee_a'] = 6
    await trin(hus=(23 - 8.5) * 230)
    assert fysik['easee'] == [('set_charger_dynamic_limit', 6), ('action_command', 'pause'), ('set_charger_dynamic_limit', 0)] and not fysik['til'], ('usendt sænkning', fysik['easee'])
    # stikket ud og i: Easee har glemt 0 A, så stop sendes igen i samme trin – men kun én gang
    await ny(slags='easee', enhed='dev1', strom=None, til_fra=None); fysik.update(easee=[], easee_a=None)
    await til('lad_nu'); await trin(2); await til('stop'); await trin(2); await trin(bil=False); fysik['easee'].clear(); fysik['easee_a'] = 32
    await trin(bil=True, til=True, a=16)
    assert ('action_command', 'pause') in fysik['easee'] and not fysik['til'], ('stikket i igen', fysik['easee'])
    n = len(fysik['easee']); await trin(5)
    assert len(fysik['easee']) == n, ('kun én gang', fysik['easee'])
    # en anden fejl fra integrationen (her: laderen findes ikke) tæller stadig som en fejl
    class Vaek:
        async def async_call(self, *_a, **_k):
            raise AttributeError("'NoneType' object has no attribute 'set_dynamic_charger_current'")
    e = M.Easee(types.SimpleNamespace(services=Vaek(), states=hass.states), {'enhed': 'dev1'})
    try:
        await e.graense(8); raise SystemExit('en lader, der ikke findes, må ikke ligne et udført kald')
    except AttributeError:
        pass
    # brugerens egen strøm gives tilbage; HA lukker midt i ladning
    await ny(); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2)
    assert fysik['a'] == 16
    await til('fra'); await trin()
    assert fysik['a'] == 13
    await ny(); await til('lad_nu'); await trin(2)
    assert fysik['til']
    await hass.data[M.NOEGLE].luk()
    assert not fysik['til'], 'ingen ladning uden fasevagt'
    await M.afslut(hass)
    assert M.NOEGLE not in hass.data and not problem('lader_stopper_ikke')
    # HA lukker: en lader, der kun stoppes med 0 A, bliver på 0 A (men gives tilbage, når Wattlas fjernes)
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    assert fysik['a'] == 0
    await hass.data[M.NOEGLE].luk(object())
    assert fysik['a'] == 0, ('ingen fuld strøm uden fasevagt ved genstart', fysik)
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    await M.afslut(hass)  # genindlæsning (unload): ingen fuld strøm uden fasevagt
    assert fysik['a'] == 0, ('genindlæst: bliver på 0 A', fysik)
    # … men den nye styring overtager den stoppede lader: i "fra" gives den tilbage (før: den stod på 0 A for altid)
    await til('fra'); await M.aktiver(hass, types.SimpleNamespace(data={'lader': {**KONF, 'til_fra': None}})); await trin()
    assert fysik['a'] == 13, ('genindlæst i "fra": laderen gives tilbage', fysik)
    # fjernelse efter en genindlæsning: brugerens egen strøm tilbage
    await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    assert fysik['a'] == 0
    await M.afslut(hass)
    await M.slip_ved_fjernelse(hass, types.SimpleNamespace(data={'lader': {**KONF, 'til_fra': None}}))
    assert fysik['a'] == 13, 'fjernet: brugerens strøm tilbage'
    # HA lukker, mens et stop mangler (fx efter et udfald): stop sendes
    await ny(); await til('lad_nu'); await trin(2)
    s = hass.data[M.NOEGLE]; s.sendt, s.husk.sat, s.skylder_stop = 0, 0, True; n = len(kald)
    await s.luk(object())
    assert ('homeassistant', 'turn_off', 'switch.lader', None) in kald[n:], ('luk: stop, der mangler', kald[n:])
    await ny()
    # 1.1.14: afgangstiden slået fra – samme korte tid til "klar kl.", men ingen nødladning; det ladede nulstilles ikke af et klokkeslæt
    S('sensor.wattlas_lader_plan', 0); await til('stop'); await trin(3); S(M.AFGANG, 'off'); S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=1)).strftime('%H:%M:%S')); await ny(); await trin(bil=False); await til('klar'); st = await trin(40, bil=True)
    assert not fysik['til'] and st.attributes['noed'] is False and st.attributes['frist'] is False and st.attributes['klar'] == '', ('uden afgangstid: venter på planen', st)
    await saet('input_number', 'number.wattlas_lader_ladet', value=3.5); hass.data[M.NOEGLE].frist = dt_util.now() - timedelta(minutes=1); await trin()
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 3.5, 'stikket sidder i: det ladede huskes'
    S('sensor.wattlas_lader_plan', 11000); await trin(40); assert fysik['til'], 'i planens timer lader den'
    # (review) fristen er passeret under ladningen, og afgangstiden slås fra bagefter: målet nås kun én gang
    hass.data[M.NOEGLE].ny_venter = True; await saet('input_number', 'number.wattlas_lader_ladet', value=20); S('sensor.wattlas_lader_plan', 0); await trin(3)
    assert float(hass.states.get('number.wattlas_lader_ladet').state) >= 20 and not fysik['til'], ('ingen ladning nummer to', fysik, hass.states.get('number.wattlas_lader_ladet'))
    # … og at stikket kendes, huskes over en genstart
    st = await trin_raa(); assert st.attributes['stik_kendt'] is True
    s = hass.data[M.NOEGLE]; s.gendan, s.gendan_s0, s.stik_kendt, s.tilstand = True, None, False, None; await trin(); assert s.stik_kendt
    # OCPP og en binary_sensor viser altid, om stikket er ude – også før Wattlas har set det ude
    for konf, kendt in (({'slags': 'ocpp', 'strom': None, 'transaktion': 'sensor.tx', 'devid': 'lader'}, True), ({'status': 'binary_sensor.stik'}, True), ({}, False), ({'status': None}, False)):
        S('sensor.wattlas_lader', 'venter', {}); S('binary_sensor.stik', 'on'); S('sensor.tx', '0'); await ny(**konf); assert hass.data[M.NOEGLE].stik_kendt is kendt, konf
    # en statustekst, Wattlas ikke kender som "stikket ude": hvert døgn som før – ellers lader bilen kun én gang
    S('sensor.wattlas_lader', 'venter', {}); await ny(); await til('klar'); await saet('input_number', 'number.wattlas_lader_ladet', value=20)
    S('sensor.lader_w', 0, {'unit_of_measurement': 'W'}); S('sensor.lader_status', 'Ikke tilsluttet'); await trin_raa()
    hass.data[M.NOEGLE].frist = dt_util.now() - timedelta(minutes=1); await trin_raa()
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 0, 'ukendt statustekst'
    await ny(status=None); await saet('input_number', 'number.wattlas_lader_ladet', value=3.5); await til('klar'); await trin()
    hass.data[M.NOEGLE].frist = dt_util.now() - timedelta(minutes=1); await trin()
    assert float(hass.states.get('number.wattlas_lader_ladet').state) == 0, 'stikket kendes ikke: hvert døgn som før'
    S(M.AFGANG, 'on'); await til('fra'); await trin(3)
    # (review 1.1.14) laderen melder slet ikke efter en sænkning: det gamle tal beviser ikke, at den tog for meget – stop, men prøv igen senere
    for melder in (False, True):
        ir.async_delete_issue(hass, 'wattlas', 'lader_over_graense'); await ny(); await til('lad_nu'); await trin(4); s = hass.data[M.NOEGLE]
        assert s.sendt == 16; s._maaling_gammel = lambda: True
        foer = dt_util.utcnow().timestamp() - 600  # (melder: tallet rører sig; ellers skrives det gamle igen, som ved en genforbindelse)
        for i in range(90):
            if s.pause: break
            fysik['hus'] = 3600; verden()
            for tid in (foer, None):  # (gammelt tal, skrevet igen nu)
                hass.states.async_set('sensor.lader_w', str(11040 + i if melder and not tid else 11040), {'unit_of_measurement': 'W'}, timestamp=tid)
            S('sensor.wattlas_elbil_effekt', 11040); st = await trin_raa()
        assert s.sendt == 0 and not fysik['til'] and s.pause_grund == ('over grænsen' if melder else 'effekten mangler'), (melder, st, s.pause_grund)
        assert problem('lader_over_graense') is melder, melder
        del s._maaling_gammel
    ir.async_delete_issue(hass, 'wattlas', 'lader_over_graense')
    # en fase over grænsen, mens laderen forbinder igen ("Available" i få sekunder): ordren sænkes straks – og holdes, når der er plads
    for hus, over in ((500, False), (2000, True)):
        S('sensor.tx', '41'); fysik['tx'] = True; await ny(slags='ocpp', strom=None, transaktion='sensor.tx', devid='lader'); ur[0] += 2000; await til('lad_nu'); await trin(5)
        s = hass.data[M.NOEGLE]; assert s.sendt == 16, s.sendt
        fysik['hus'] = hus; verden(); hass.states.async_set('sensor.lader_status', 'Available'); st = await trin_raa()
        assert s.sendt == (14 if over else 16), (hus, s.sendt, st)
        assert not over or s.ordre_w == s.saenket_fra_w == 11040, ('bilen læres ikke af det gamle tal bagefter', s.ordre_w, s.saenket_fra_w)
    fysik['tx'] = False; S('sensor.lader_status', 'charging'); await til('fra'); await trin(3); await ny()
    # sommertid: lørdag 22:00 før skiftet til kl. 07 er 8 rigtige timer, ikke 9
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ægte_nu = M.dt_util.now
    M.dt_util.now = lambda: datetime(2027, 3, 27, 22, 0, tzinfo=ZoneInfo('Europe/Copenhagen'))
    try:
        S('time.wattlas_lader_klar', '07:00:00')
        assert abs(hass.data[M.NOEGLE]._timer()[0] - 8.0) < 1e-9, hass.data[M.NOEGLE]._timer()
        # 1.1.14: egen afgangstid lørdag og søndag. Fredag den 18. … mandag den 21.
        S('time.wattlas_lader_klar', '06:00:00'); S(M.KLAR_WEEKEND, '09:00:00')
        s = hass.data[M.NOEGLE]

        def kl(dag, t, m=0):
            M.dt_util.now = lambda: datetime(2027, 6, dag, t, m, tzinfo=ZoneInfo('Europe/Copenhagen'))
            s.frist = None
            timer, klar, _ = s._timer()
            return round(timer, 2), klar, s.frist.day
        S(M.WEEKEND, 'off')
        assert [kl(18, 22), kl(19, 7), kl(20, 22)] == [(8, '06:00', 19), (23, '06:00', 20), (8, '06:00', 21)], 'slået fra: samme tid alle dage'
        S(M.WEEKEND, 'on')
        assert kl(17, 22) == (8, '06:00', 18), 'natten til fredag: hverdag'
        assert kl(18, 5, 30) == (0.5, '06:00', 18) and kl(18, 7) == (26, '09:00', 19), ('fredag efter afgang: lørdagens tid', kl(18, 7))
        assert kl(18, 22) == (11, '09:00', 19) and kl(19, 7) == (2, '09:00', 19) and kl(19, 10) == (23, '09:00', 20), 'natten til lørdag, lørdag og søndag'
        assert kl(20, 10) == (20, '06:00', 21) and kl(20, 22) == (8, '06:00', 21), 'natten til mandag: hverdag'
        S(M.KLAR_WEEKEND, '04:00:00'); assert kl(19, 5) == (23, '04:00', 20) and kl(18, 23) == (5, '04:00', 19), 'weekendens tid kan også være den tidligste'
        S(M.KLAR_WEEKEND, 'unavailable'); assert kl(18, 22) == (8, '06:00', 19), 'weekendens tid kan ikke læses: den almindelige'
        S(M.KLAR_WEEKEND, '09:00:00')
        # … fristen passerer: ny periode én gang, også når den næste har et andet klokkeslæt
        kl(18, 5, 59); M.dt_util.now = lambda: datetime(2027, 6, 18, 6, 0, tzinfo=ZoneInfo('Europe/Copenhagen'))
        assert s._timer()[2] is True and s._timer()[2] is False, 'fredag kl. 06: ny periode én gang'
        # … efter en genstart søndag kl. 10 var den forrige frist søndag kl. 09 – ikke kl. 06 som den næste (mandag)
        M.dt_util.now = lambda: datetime(2027, 6, 20, 10, 0, tzinfo=ZoneInfo('Europe/Copenhagen'))
        for t, passeret in ((8, True), (9, False)):  # (kl. 8:30 og 9:30)
            S('sensor.wattlas_lader', 'venter', {'tid': datetime(2027, 6, 20, t, 30, tzinfo=ZoneInfo('Europe/Copenhagen')).isoformat()}); s.frist = None
            assert s._timer()[2] is passeret, ('genstart hen over søndagens frist', t)
        S(M.WEEKEND, 'off'); s.frist = None
    finally:
        M.dt_util.now = ægte_nu
    # genstart, mens fristen passerede: "ladet" nulstilles alligevel
    S('sensor.wattlas_lader', 'venter', {'tid': (dt_util.now() - timedelta(days=2)).isoformat()})
    await saet('input_number', 'number.wattlas_lader_ladet', value=19.5)
    s = M.Styring(hass, types.SimpleNamespace(data={'lader': {**KONF, 'status': None}}))
    assert s._timer()[2] is True
    S('sensor.wattlas_lader', 'venter', {'tid': dt_util.now().isoformat()})
    s = M.Styring(hass, types.SimpleNamespace(data={'lader': KONF}))
    assert s._timer()[2] is False, 'en kort genstart nulstiller ikke'
    # nedlukning: et trin efter luk() starter intet, heller ikke efter et afbrudt start-trin
    await ny(); await til('lad_nu'); await trin(2)
    s = hass.data[M.NOEGLE]; s.sendt = 0  # som hvis et trin blev afbrudt midt i en start
    await s.luk(object()); kald.clear()
    await trin(3)
    assert not fysik['til'] and not any(k[1] == 'turn_on' for k in kald), ('intet efter luk', kald)
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': {**KONF}, 'kanal': 'sonnen'})); ur[0] += 1000
    assert (await trin()).attributes['hold_kan'] is False, 'Sonnen kan ikke holde batteriet: kontakten skjules'
    print('Egen strøm tilbage, luk og afslut: OK')

    # ---- audit af 0.8.0 ----
    # 12) elbil-effekten mangler i 90 s (inverterens målinger): det er "målinger mangler", ikke "uden for målingen" med en halv times pause
    await ny(); await til('lad_nu'); await trin(3)
    assert fysik['til']
    fysik['udfald'] = True; await trin(9); fysik['udfald'] = False; await trin(2)
    assert fysik['til'] and not problem('lader_udenfor'), ('kort måleudfald', fysik, kald[-3:])
    # 9) en hængende elbil-effekt (fx OCPP efter ladningen) giver ikke plads, der ikke findes – heller ikke efter en genstart (sendt = None)
    await ny(); fysik.update(haeng=11040, hus=4600); await til('lad_nu'); await trin(2)
    assert not fysik['til'], ('hængende effekt: start over fasegrænsen', kald)
    fysik.update(haeng=0, hus=500)
    # 10) en fejl, der ikke er HomeAssistantError: tælles, brugeren får besked, og afslut() kaster ikke
    await ny(); await til('lad_nu'); await trin(3)
    fysik['fejl'] = 'anden'; await trin(4, hus=4000)
    assert hass.data[M.NOEGLE].fejl >= 3 and problem('lader_svarer_ikke'), hass.data[M.NOEGLE].fejl
    await M.afslut(hass)
    fysik['fejl'] = False
    # 13) en utilgængelig kontakt: stoppet tæller ikke som udført (HA springer den over uden fejl) – det prøves igen, og brugeren får besked
    await ny(); await til('lad_nu'); await trin(3)
    S('switch.lader', 'unavailable'); await til('stop'); await trin(3)
    assert hass.data[M.NOEGLE].fejl >= 3 and problem('lader_svarer_ikke') and fysik['til'], hass.data[M.NOEGLE].fejl
    S('switch.lader', 'on'); await trin(2)
    assert not fysik['til'], 'stoppet kommer igennem, når kontakten er tilbage'
    # 8) HA lukker, mens en lader med kontakt kører, og kontakten ikke adlyder: strømmen bliver på laveste – ikke brugerens egne 10 A
    await ny(); S('number.lader_a', 10); await til('lad_nu'); await trin(3)
    fysik['adlyd'] = False; n = len(kald)
    await hass.data[M.NOEGLE].luk(object())
    tal = [k[3] for k in kald[n:] if k[0] == 'number']
    assert tal and tal[-1] < 10 and fysik['til'], ('luk: strømmen tilbage uden bekræftet stop', kald[n:])
    fysik['adlyd'] = True
    await ny()
    print('Audit: udfald, hængende effekt, ukendte fejl, utilgængelig kontakt og luk: OK')

    # ---- Fable-review 3/12 ----
    # 1) laderen sidder uden for husets måling, men huset bruger over halvdelen af dens effekt: elbil-effekten (inddata) siger "inde" (haeng = laderens
    #    fulde effekt). Uden bevist placering startes intet – før blev laderens strøm lagt oven i pladsen, og hovedsikringen bar hus + bil
    await ny(inde=None); fysik['maal'] = False; await til('lad_nu')
    st = await trin(3, haeng=11040)
    assert not fysik['til'] and st.state == 'ikke prøvet' and problem('lader_ikke_proevet'), ('ikke bevist: ingen start', st, kald)
    assert st.attributes['plads_a'] < 21, ('ikke bevist: laderens strøm lægges ikke til pladsen (23 − 2,2 A)', st.attributes['plads_a'])
    S('switch.wattlas_netladning', 'on')
    await trin(1, til=True, haeng=11040); st = await trin(3, haeng=11040)
    assert not fysik['til'], ('ikke bevist: en ladning, der allerede kører, stoppes', st)
    assert float(hass.states.get('number.wattlas_lader_reserve').state) == 0, 'batteriet viger ikke for en bil, der ikke lades'
    # audit 4/12 C6: reserven meldes igen hvert trin, mens den er over 0 (reguleringen bruger den 5 min efter sidste melding); 0 skrives ikke igen
    s_, RS = hass.data[M.NOEGLE], 'number.wattlas_lader_reserve'
    await s_._reserve(16, 10); r1 = hass.states.get(RS).last_reported
    await asyncio.sleep(0.01); await s_._reserve(16, 10)
    assert float(hass.states.get(RS).state) == 3 * 6 * 230 and hass.states.get(RS).last_reported > r1, hass.states.get(RS)
    await s_._reserve(0, 0); r1 = hass.states.get(RS).last_reported
    await asyncio.sleep(0.01); await s_._reserve(0, 0)
    assert float(hass.states.get(RS).state) == 0 and hass.states.get(RS).last_reported == r1
    S('switch.wattlas_netladning', 'off')
    await ny(inde=None); fysik['maal'] = False; fysik['til'] = True; await til('lad_nu')  # lader allerede (startet et andet sted), Wattlas har intet sendt
    st = await trin(1, haeng=11040)
    assert st.attributes['plads_a'] < 21 and not fysik['til'], ('ikke bevist: laderens egen strøm giver ingen plads', st.attributes['plads_a'])
    # … bevist placering, men laderen er flyttet uden for CT'en: elmåleren ved hovedsikringen ser hus + bil og holder fasen under grænsen
    for i in (1, 2, 3):
        await hass.services.async_call('text', 'set_value', {'entity_id': f'text.wattlas_elmaaler_l{i}', 'value': f'sensor.maaler_l{i}'}, blocking=True)
    await ny(); fysik['maal'] = False; await til('lad_nu'); await trin(3, haeng=11040)
    assert fysik['til'] and fysik['a'] == 16
    await trin(2, haeng=11040, hus=1840)  # 8 A hus + 16 A bil = 24 A > 23 A (under hovedsikringen): elmåleren siger 23 − 24 + 16 = 15 A
    assert fysik['til'] and fysik['hus'] / 230 + fysik['a'] <= 23 + 0.1, ('elmåleren: fasen under grænsen', fysik['a'])
    # … og over hovedsikringen (25 A) set af elmåleren alene: straks laveste strøm
    await ny(); fysik['maal'] = False; await til('lad_nu'); await trin(3, haeng=11040)
    await trin(1, haeng=11040, hus=2400)  # CT: 10,4 A (ingen fare set); elmåleren: 10,4 + 16 = 26,4 A > 25 A
    assert fysik['a'] == 6 or not fysik['til'], ('elmåleren over hovedsikringen', fysik)
    for i in (1, 2, 3):
        await hass.services.async_call('text', 'set_value', {'entity_id': f'text.wattlas_elmaaler_l{i}', 'value': ''}, blocking=True)
    fysik.update(haeng=0, maal=True)
    await ny()
    # 12) en lader med kun en start-knap kan ikke stoppes: stop er en fejl (ikke et tomt kald, der tæller som udført), og den startes aldrig
    kun_start = M.Entiteter(hass, {'slags': 'entiteter', 'start': 'button.start'})
    for kald_ in (kun_start.stop(), kun_start.lad(16, True)):
        try:
            await kald_; raise AssertionError('kun start-knap: skal fejle')
        except HomeAssistantError:
            pass
    assert not fysik['til']
    # 13) skygge: luk() sender intet til en lader, Wattlas ikke styrer (ordren er kun vist)
    await ny(); S('switch.wattlas_skygge', 'on'); await til('lad_nu'); await trin(3, til=True)
    s = hass.data[M.NOEGLE]; assert s.husk.sat == 16 and s.sendt is None and kald == []
    await s.luk(object())
    assert kald == [] and fysik['til'], ('skygge: luk() rører ikke laderen', kald)
    await M.afslut(hass)
    assert kald == [] and M.EGEN not in hass.data
    S('switch.wattlas_skygge', 'off'); fysik['til'] = False
    # 14) deaktiveret: stoppet, og brugerens egen strøm tilbage (der kommer ingen næste styring) – også en lader, en styring efterlod
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    assert fysik['a'] == 0
    await M.afslut(hass, fjern=True)
    assert fysik['a'] == 13 and M.EGEN not in hass.data, ('deaktiveret: brugerens strøm tilbage', fysik)
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    await M.afslut(hass)  # (en genindlæsning efterlod den på 0 A, og så blev Wattlas deaktiveret)
    assert fysik['a'] == 0 and M.EGEN in hass.data
    await M.afslut(hass, fjern=True)
    assert fysik['a'] == 13 and M.EGEN not in hass.data, ('deaktiveret efter genindlæsning', fysik)
    await ny(); await til('fra'); await trin(3, til=True); await M.afslut(hass, fjern=True)
    assert kald == [] and fysik['til'], ('"fra": intet sendt ved deaktivering', kald)
    fysik['til'] = False
    await ny()
    print('Fable-review 3/12 (placering ikke bevist, elmåler, kun start-knap, skygge ved luk, deaktivering): OK')

    # ---- audit 3/12 ----
    # B9: laderens integration er nede – hvert stop-forsøg tælles (reparationen efter 3), men advarslen logges kun ved 1., 3. og hver 360. fejl
    import logging
    advarsler = []
    logging.getLogger(M.__name__).addHandler(type('H', (logging.Handler,), {'emit': lambda _s, r: advarsler.append(r.getMessage()) if 'tog ikke imod' in r.getMessage() else None})())
    s = hass.data[M.NOEGLE]

    async def nede():
        raise HomeAssistantError('skyen er nede')
    for _ in range(721):
        assert await s._proev(nede()) is False
    assert s.fejl == 721 and problem('lader_svarer_ikke') and len(advarsler) == 4, (s.fejl, len(advarsler))
    assert '720 gange' in advarsler[-1], advarsler[-1]

    async def ok():
        return None
    assert await s._proev(ok()) and s.fejl == 0 and not problem('lader_svarer_ikke')
    # B10: HA lukker (luk), og en nedgradering ses først bagefter (afslut med fjern): den efterladte lader får brugerens strøm tilbage
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    assert fysik['a'] == 0
    s = hass.data[M.NOEGLE]
    await s.luk(object())
    assert fysik['a'] == 0, 'nedlukningen alene: bliver på 0 A'
    await M.afslut(hass, fjern=True)
    assert fysik['a'] == 13 and M.EGEN not in hass.data, ('nedgraderet under nedlukningen: brugerens strøm tilbage', fysik)
    # … omvendt rækkefølge: givet fri først – nedlukningens luk() sender ikke stop bagefter (fx efter et afbrudt start-trin)
    await ny(til_fra=None); S('number.lader_a', 13); fysik['a'] = 13; await til('lad_nu'); await trin(2); await til('stop'); await trin(2)
    s = hass.data[M.NOEGLE]
    await M.afslut(hass, fjern=True)
    assert fysik['a'] == 13
    s.husk.sat = 16; kald.clear()
    await s.luk(object())
    assert fysik['a'] == 13 and kald == [], ('intet stop efter frigivelsen', kald)
    # … og i skygge: intet skrevet, heller ikke ved den anden luk
    await ny(); await til('lad_nu'); S('switch.wattlas_skygge', 'on'); await trin(2); kald.clear()
    s = hass.data[M.NOEGLE]
    await s.luk(object())
    await M.afslut(hass, fjern=True)
    assert kald == [], ('skygge: intet skrevet', kald)
    S('switch.wattlas_skygge', 'off')
    print('Audit 3/12 B9 (advarsel ikke hvert trin), B10 (nedlukning før nedgradering, begge rækkefølger, skygge): OK')

    # B11: fjernes Wattlas i skygge, skrives intet til en lader, Wattlas aldrig har rørt (faldbakken springes over) …
    easee = types.SimpleNamespace(data={'lader': {**KONF, 'slags': 'easee', 'enhed': 'eas'}})
    hass.data.pop(M.EGEN, None); fysik.pop('easee', None)
    S('switch.wattlas_skygge', 'on'); kald.clear()
    await M.slip_ved_fjernelse(hass, easee)
    assert kald == [] and 'easee' not in fysik, ('skygge: Easees grænse røres ikke', kald)
    # … men en lader, Wattlas selv efterlod, gives stadig tilbage
    S('number.lader_a', 0); fysik['a'] = 0
    hass.data[M.EGEN] = {'d': {**KONF, 'til_fra': None}, 'egen': 13, 'efterladt': True}
    await M.slip_ved_fjernelse(hass, easee)
    assert fysik['a'] == 13 and M.EGEN not in hass.data, ('skygge: den efterladte lader tilbage', fysik)
    S('switch.wattlas_skygge', 'off')
    await M.slip_ved_fjernelse(hass, easee)
    assert fysik.get('easee') == [('set_charger_dynamic_limit', 32)], ('uden skygge: faldbakken som før', fysik.get('easee'))
    # B3: prøven efterlod et strøm-tal på 0 A (brugerens 16 A huskes). En anden lader (eller ingen) rører den ikke …
    K = {**KONF, 'til_fra': None}
    S('number.lader_a', 0); fysik['a'] = 0
    hass.data[M.PROEVE] = {'d': K, 'egen': 16}
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': {**K, 'strom': 'number.anden_a'}})); await til('fra'); await trin(2)
    assert fysik['a'] == 0 and M.PROEVE in hass.data, 'en anden lader: intet givet fri'
    # … en afvist prøve af den gemte lader: overtaget, men ikke givet fri af sig selv – "Stop" og så "Slip laderen" giver de 16 A tilbage
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': K})); await trin(2)
    assert fysik['a'] == 0 and M.PROEVE not in hass.data, ('afvist prøve: aldrig givet fri af sig selv', fysik)
    await til('stop'); await trin(2); await til('fra'); await trin(2)
    assert fysik['a'] == 16, ('Stop → Slip laderen: brugerens strøm fra før prøven', fysik)
    # 1.1.11 (opgave 4): gemt fra før, og brugeren vælger "Giv laderen fri nu" – styringen går i "Slip laderen" og stopper den ikke igen
    for t in ('fra', 'lad_nu', 'stop'):
        await til(t); S('number.lader_a', 0); fysik['a'] = 0
        hass.data[M.PROEVE] = {'d': K, 'egen': 16}
        await M.aktiver(hass, types.SimpleNamespace(data={'lader': K}))
        assert await M.giv_fri(hass, types.SimpleNamespace(data={}), K, 16) == 'ok' and fysik['a'] == 16, ('givet fri', t, fysik)
        await trin(3)
        assert fysik['a'] == 16 and hass.states.get('select.wattlas_lader_tilstand').state == 'fra', ('ikke stoppet igen', t, fysik)
    # … laderen svarer ikke: det siges, og styringen prøver igen hvert trin. Trækker den strøm, røres den ikke (heller ikke tilstanden)
    await til('stop'); S('number.lader_a', 0); fysik['a'] = 0
    hass.data[M.PROEVE] = {'d': K, 'egen': 16}
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': K}))
    S('sensor.lader_w', 4000)
    assert await M.giv_fri(hass, None, K, 16) == 'effekt' and fysik['a'] == 0 and hass.states.get('select.wattlas_lader_tilstand').state == 'stop'
    S('sensor.lader_w', 0); fysik['fejl'] = True
    # (20/12) uden kørende styring gælder laderens "Available" med det samme (den gamle effekt hænger i HA efter en ladning)
    kørende = hass.data.pop(M.NOEGLE, None); S('sensor.ocpp_blink', 'Available'); S('sensor.ocpp_w', 5000, {'unit_of_measurement': 'W'})
    assert await M.giv_fri(hass, types.SimpleNamespace(data={}), {'slags': 'ocpp', 'devid': 'x', 'transaktion': 'sensor.findes_ikke', 'effekt': 'sensor.ocpp_w', 'status': 'sensor.ocpp_blink'}, None) == 'ok'
    if kørende:
        hass.data[M.NOEGLE] = kørende
    assert await M.giv_fri(hass, None, K, 16) == 'igen' and fysik['a'] == 0, fysik
    fysik['fejl'] = False; await trin(2)
    assert fysik['a'] == 16, ('styringen prøver igen af sig selv', fysik)
    # … godkendt og gemt: "Slip laderen" (tilstanden efter opsætningen) giver den fri
    S('number.lader_a', 0); fysik['a'] = 0
    hass.data[M.PROEVE] = {'d': K, 'egen': 16, 'efterladt': True}
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': K})); await trin(2)
    assert fysik['a'] == 16, ('godkendt prøve: Slip laderen giver den fri', fysik)
    await ny()
    # review 4/12: afvist prøve, laderen aldrig gemt, Wattlas fjernes (også i skygge – prøven sendte selv de 0 A): brugerens 16 A tilbage
    hass.data.pop(M.EGEN, None); S('number.lader_a', 0); fysik['a'] = 0
    hass.data[M.PROEVE] = {'d': K, 'egen': 16}
    S('switch.wattlas_skygge', 'on')
    await M.slip_ved_fjernelse(hass, types.SimpleNamespace(data={}))
    S('switch.wattlas_skygge', 'off')
    assert fysik['a'] == 16 and M.PROEVE not in hass.data, ('fjernet efter afvist prøve: givet fri', fysik)
    print('Audit 3/12 B11 (skygge: ingen faldbakke) og B3 (prøvens 0 A huskes – kun givet fri efter en godkendt prøve): OK')

    # audit 4/12 C3/C8: en enfaset bil på en trefaset lader – hele bilens strøm ligger på L1 (verden() fordeler den ellers på tre faser)
    def verden1(**k):
        verden(**k)
        w = fysik['a'] * 230 if fysik['til'] and fysik['bil'] else 0
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', fysik['hus'] + (w if i == 1 else 0))

    async def trin1(n=1, **k):
        for _ in range(n):
            verden1(**k); ur[0] += 10
            await hass.data[M.NOEGLE].trin(); verden1()
        await hass.async_block_till_done()
        return hass.states.get('sensor.wattlas_lader')
    S('number.wattlas_fase_graense_a', 23); S('number.wattlas_sikring_a', 25)
    await ny(); fysik['f'] = 1; await til('lad_nu')
    st = await trin1(90, hus=500)
    assert fysik['til'] and fysik['a'] == 16 and abs(st.attributes['plads_a'] - (23 - (500 + 16 * 230) / 230 + 16)) < 0.2, ('plads til 16 A på bilens fase', fysik, st.attributes)
    assert hass.data[M.NOEGLE].en_fase_n >= 3
    fysik['adlyd_a'] = False; S('number.wattlas_lader_maks_a', 6); await saet('number', 'number.wattlas_lader_maks_a', value=6)
    await trin1(10, hus=500)
    assert problem('lader_over_graense'), ('enfaset bil: 16 A mod bestilt 6 A opdages af vagten', fysik)
    fysik['adlyd_a'] = True; await saet('number', 'number.wattlas_lader_maks_a', value=16)
    # … en trefaset bil (verden() fordeler strømmen) regnes ikke som enfaset
    await ny(); fysik['f'] = 3; await til('lad_nu'); await trin(30, hus=500)
    assert hass.data[M.NOEGLE].en_fase_n == 0 and not problem('lader_over_graense'), hass.data[M.NOEGLE].en_fase_n
    # … heller ikke, når den kun trækker en tredjedel af det bestilte (fuldt batteri: 16 A bestilt, 5,33 A pr. fase = 16 A "på én fase");
    #    ellers huskedes den som enfaset, og vagten stoppede den, når den tog fuld strøm igen (VM-sporet 4/12)
    fysik['adlyd_a'] = False; fysik['a'] = 16 / 3; await trin(10, hus=500)
    assert hass.data[M.NOEGLE].en_fase_n == 0, ('trefaset bil på en tredjedel: ikke enfaset', hass.data[M.NOEGLE].en_fase_n)
    fysik['a'] = 16; await trin(10, hus=500)
    assert fysik['til'] and not problem('lader_over_graense'), ('fuld strøm igen: ingen falsk vagt', fysik)
    fysik['adlyd_a'] = True
    # audit 5/12 A4: … heller ikke, når HUSET er skævt (2,5 kW på L1), mens den trækker en tredjedel: før huskedes den som enfaset (husets
    #    skævhed lignede bilens), og vagten stoppede den for altid som "over grænsen", da den tog de bestilte 3 × 16 A
    async def trin3(n=1, **k):
        def v3(**k):
            verden(**k)
            S('sensor.emhass_m_external_ct_w_l1', float(hass.states.get('sensor.emhass_m_external_ct_w_l1').state) + 2500)
        for _ in range(n):
            v3(**k); ur[0] += 10
            await hass.data[M.NOEGLE].trin(); v3()
        await hass.async_block_till_done()
    S('number.wattlas_fase_graense_a', 32); S('number.wattlas_sikring_a', 35)  # (fasen har plads til huset og bilen: kun vagten kan stoppe den)
    await ny(); fysik['f'] = 3; await til('lad_nu'); await trin3(30, hus=500)
    fysik['adlyd_a'] = False; fysik['a'] = 16 / 3; await trin3(6, hus=500)
    fysik['a'] = 16; await trin3(20, hus=500)
    assert hass.data[M.NOEGLE].en_fase_n == 0 and fysik['til'] and not problem('lader_over_graense'), \
        ('A4: trefaset bil + skævt hus: låsen slippes på CT-bevis, ingen falsk vagt', hass.data[M.NOEGLE].en_fase_n, fysik)
    fysik['adlyd_a'] = True
    # … og pladsen regner først med én fase, når den er set 3 gange: L1 bærer huset (3 kW) + bilens 5,3 A – pladsen til de bestilte 16 A pr. fase
    #    findes ikke (før: "hele bilens strøm på én fase" fra første måling – 20,6 A plads, strømmen blev ikke sat ned)
    S('number.wattlas_fase_graense_a', 23); S('number.wattlas_sikring_a', 25)
    await ny(); fysik['f'] = 3; await til('lad_nu'); await trin(10, hus=500)
    fysik['adlyd_a'] = False; fysik['a'] = 16 / 3; await trin3(2, hus=500)
    assert hass.data[M.NOEGLE].sendt < 16 and hass.data[M.NOEGLE].en_fase_n < 3, ('A4: pladsen som trefaset til det er set', hass.data[M.NOEGLE].sendt)
    fysik['adlyd_a'] = True
    # 1.1.13: det, bilen tager på én fase, huskes til næste ladning – kun til ladetiden og planen. Målt på en rigtig bil: 6 A = 1300 W, 16 A = 3300 W
    S('number.wattlas_fase_graense_a', 23); S('number.wattlas_sikring_a', 25); S('sensor.wattlas_lader_plan', 0); fysik['sol'] = 0
    BW = 'number.wattlas_lader_bil_w_pr_a'

    def bw():
        return float(hass.states.get(BW).state)

    async def maal(w, n):  # laderen melder w watt i n trin
        for _ in range(n):
            S('sensor.lader_w', w, {'unit_of_measurement': 'W'}); S('sensor.wattlas_elbil_effekt', w); S('sensor.emhass_m_load_w_totalpower', 1500 + w)
            for i in (1, 2, 3):  # god plads på faserne: her prøves kun målingen
                S(f'sensor.emhass_m_external_ct_w_l{i}', 500)
            st = await trin_raa()
        return st
    await saet('number', BW, value=0); await saet('number', 'number.wattlas_lader_ladet', value=0)
    S('time.wattlas_lader_klar', (dt_util.now() + timedelta(hours=4)).strftime('%H:%M:%S'))
    await ny(); await til('klar'); st = await trin(2)
    assert not fysik['til'] and (st.attributes['p_maks_w'], st.attributes['bil_w_pr_a']) == (11040, None), ('ukendt bil: som laderen', st)
    await saet('number', BW, value=6); st = await trin(2)  # (Fable-review 1.1.13 #6) et halvt skrevet tal: 6 W pr. A × 16 A = 96 W
    assert not fysik['til'] and st.attributes['p_maks_w'] == 11040, ('et for lille tal gør det ikke nødvendigt at starte nu', st)
    await saet('number', BW, value=0)
    await til('lad_nu'); await maal(1500, 3)
    assert bw() == 0, 'ikke, mens strømmen lige er sat'
    st = await maal(3300, 14)
    assert bw() == 206 and st.attributes['p_maks_w'] == 3296, (bw(), st)
    await maal(900, 5)
    assert bw() == 206, 'et næsten fuldt batteri er ikke bilens grænse'
    # (Fable-audit 1.1.13 #2, audittens forløb) ordren sænkes 16 → 9 A, laderen bliver ved med at melde 3300 W i 14 trin: 3300 / 9 = 367 W pr. A
    # læres ikke. Først når effekten falder (9 × 206 W), tæller den igen
    await maal(3300, 3); await saet('input_number', 'number.wattlas_lader_maks_a', value=9)
    await maal(3300, 14)
    assert hass.data[M.NOEGLE].sendt == 9 and bw() == 206, ('en lader, der følger langsomt efter en sænkning, lærer ikke', hass.data[M.NOEGLE].sendt, bw())
    await maal(1860, 14)
    assert bw() == 206, bw()
    # (20/12, kun OCPP) hævet igen, men laderen når kun at være utilgængelig og skrive det gamle tal (1860 W / 16 A = 116): læres ikke
    gl_d = hass.data[M.NOEGLE].d; hass.data[M.NOEGLE].d = {**gl_d, 'slags': 'ocpp'}
    await saet('input_number', 'number.wattlas_lader_maks_a', value=16)
    while hass.data[M.NOEGLE].sendt != 16:
        await maal(1860, 1)
    hass.data[M.NOEGLE].bil_top = (0, 0, 0.0); S('sensor.lader_w', 'unavailable'); await maal(1860, 8)
    assert hass.data[M.NOEGLE].sendt == 16 and bw() == 206, ('samme tal som ved ordren', hass.data[M.NOEGLE].sendt, bw())
    hass.data[M.NOEGLE].d = gl_d
    await maal(3300, 3)
    # (Fable-audit 1.1.13 #2) en melding fra før en sænkning, laderen ikke har meldt igen, læres ikke (3300 W / 4 A = 825 W pr. A)
    s = hass.data[M.NOEGLE]
    s.sendt, s.sendt_nu, s.sendt_tid, s.saenket_fra_w = 4, ur[0] - 200, dt_util.utcnow(), None  # (kun meldingens tid prøves her, ikke sænkningen)
    hass.states.async_set('sensor.lader_w', '3300', {'unit_of_measurement': 'W'}, timestamp=dt_util.utcnow().timestamp() - 30)
    await trin_raa()
    assert bw() == 206, ('en melding fra før ordren læres ikke', bw())
    # (20/12) en OCPP-genforbindelse skriver det gamle tal igen: 1700 W fra 8 A må ikke læres som 1700 / 16 = 106 W pr. A – heller ikke, når den
    # først var utilgængelig (så er tallet "ændret", men det samme som ved ordren)
    await saet('number', BW, value=150); s.d = {**gl_d, 'slags': 'ocpp'}

    def gammelt_tal(w, alder):
        hass.states.async_set('sensor.lader_w', w, {'unit_of_measurement': 'W'}, timestamp=dt_util.utcnow().timestamp() - alder)
    for utilgaengelig, ordre_w in ((False, None), (True, 1700.0)):
        s.bil_top, s.sendt, s.husk.sat, s.sendt_nu, s.saenket_fra_w, s.ordre_w = (0, 0, 0.0), 16, 16, ur[0] - 200, None, ordre_w
        s.sendt_tid = dt_util.utcnow() - timedelta(seconds=60)
        gammelt_tal('unavailable', 301); gammelt_tal('1700', 300)
        if utilgaengelig:
            gammelt_tal('unavailable', 12)
        gammelt_tal('1700', 0); await trin_raa()
        assert s.sendt == 16 and bw() == 150, ('det gamle tal læres ikke', utilgaengelig, s.sendt, bw())
    S('sensor.lader_w', 3300, {'unit_of_measurement': 'W'}); await trin_raa()
    assert bw() == 206, ('den nye måling læres', bw())
    # … andre ladere er som før: en bil, der allerede trak sin effekt, da ordren kom, læres af laderens næste melding
    s.d = gl_d; await saet('number', BW, value=150)
    s.bil_top, s.sendt, s.husk.sat, s.sendt_nu, s.sendt_tid, s.ordre_w = (0, 0, 0.0), 16, 16, ur[0] - 200, dt_util.utcnow() - timedelta(seconds=60), 3300.0
    gammelt_tal('unavailable', 301); gammelt_tal('3300', 300); gammelt_tal('3300', 0); await trin_raa()
    assert bw() == 206, ('ikke OCPP: en melding er nok', bw())
    # (#1) et tal over laderens egen strøm pr. A (3300 W / 3 A = 1100) læres højst som laderen (690) – og kan det ikke gemmes, kører laderen videre
    s.sendt, s.sendt_nu, s.sendt_tid = 3, ur[0] - 200, dt_util.utcnow() - timedelta(seconds=60)
    S('sensor.lader_w', 3300, {'unit_of_measurement': 'W'}); await trin_raa()
    assert bw() == 690, ('aldrig over laderens egen strøm pr. A', bw())
    gl_saet = M.indstilling.saet

    async def kan_ikke(h, e, v):
        if e == BW:
            raise ValueError('over indstillingens grænse')
        return await gl_saet(h, e, v)
    M.indstilling.saet, s.bil_top = kan_ikke, (0, 0, 0.0)
    await saet('number', BW, value=206)
    s.sendt, s.sendt_nu, s.sendt_tid = 3, ur[0] - 200, dt_util.utcnow() - timedelta(seconds=60)
    S('sensor.lader_w', 3300, {'unit_of_measurement': 'W'}); await trin_raa()
    M.indstilling.saet = gl_saet
    assert bw() == 206 and s.sendt != 3, ('et tal, der ikke kan gemmes, standser ikke ordren', bw(), s.sendt)
    # (#7) en enfaset bil, der tager 2000 W ved 16 A (125 W pr. A, under 75 % af én fase), læres også
    await trin(2, bil=False); await saet('number', BW, value=0); await ny(); await til('lad_nu'); await maal(2000, 14)
    assert bw() == 125, ('125 W pr. A læres', bw())
    await saet('number', BW, value=206)
    # … næste dag: kendt fra start. 20 kWh på 4 timer nås kun ved at begynde nu (som trefaset ventede den på planen)
    await trin(2, bil=False); await saet('number', 'number.wattlas_lader_ladet', value=0); await ny(); await til('klar'); st = await trin(1)
    assert (st.attributes['p_maks_w'], st.attributes['bil_w_pr_a'], st.attributes['w_pr_a']) == (3296, 206, 690), ('solen starter stadig som tre faser', st)
    assert st.attributes['noed'] and fysik['til'] and fysik['a'] == 16, ('lader nu for at nå det – med laderens fulde strøm', st)
    await saet('number', 'number.wattlas_lader_maks_a', value=6); st = await trin(1)
    assert st.attributes['p_maks_w'] == 1236, ('6 A på én fase', st)
    await saet('number', 'number.wattlas_lader_maks_a', value=16)
    # … strømmen, pladsen og vagten er de samme, uanset hvad der er husket: en trefaset gæst får laderens fulde 16 A, og tallet retter sig selv
    spor = {}
    for v in (0, 206):
        await saet('number', BW, value=v); await ny(); await til('lad_nu'); spor[v] = []
        for _ in range(14):
            st = await trin(1, hus=2500); spor[v].append((st.attributes['ordre_a'], st.attributes['plads_a'], st.attributes['w_pr_a'], fysik['a'], hass.data[M.NOEGLE].en_fase_n))
    assert spor[0] == spor[206] and spor[0][-1][3] > 6, spor
    assert bw() == 690 and st.attributes['p_maks_w'] == 11040 and not problem('lader_over_graense'), (bw(), st)
    await ny(); await til('lad_nu'); await trin(6); await maal(16 * 230, 14)
    assert fysik['til'] and hass.data[M.NOEGLE].sendt == 16 and bw() == 690, ('en trefaset bil mod fuldt batteri tager også en tredjedel: ikke enfaset', bw())
    # … en ny ladning, der begynder med et næsten fuldt batteri, ændrer heller ikke tallet
    await saet('number', BW, value=206); await ny(); await til('lad_nu'); await maal(900, 14)
    assert hass.data[M.NOEGLE].sendt and bw() == 206, ('næsten fuldt fra start', bw())
    # … dit eget tal (Forventet ladeeffekt på kortet) er et udgangspunkt: tager bilen mere eller mindre, lærer Wattlas det
    for skrevet, taget, laert in ((206, 6600, 412), (412, 3300, 206)):
        await saet('number', BW, value=skrevet); await ny(); await til('lad_nu'); st = await maal(taget, 14)
        assert bw() == laert and st.attributes['p_maks_w'] == laert * 16, ('lært', skrevet, taget, bw(), st)
    # … en lader uden "stik": en gæsts 11 kW gælder kun til næste "klar kl.", så lærer Wattlas din egen bil igen
    await saet('number', BW, value=206); await ny(status=None); await til('lad_nu'); await maal(11040, 14)
    assert bw() == 690, bw()
    hass.data[M.NOEGLE].frist = dt_util.now() - timedelta(minutes=1); await maal(3300, 14)
    assert bw() == 206, ('gæstens tal hænger ikke', bw())
    # … og det bliver aldrig til mere, end laderen kan
    await trin(2, bil=False); await saet('number', BW, value=1000); await ny(); await til('klar'); st = await trin(1)
    assert st.attributes['p_maks_w'] == 11040, ('højst laderens effekt', st)
    # … er din egen bil i Home Assistant, rører en gæst ikke dens tal
    await saet('number', BW, value=206); S('sensor.bil_soc', 50); S('binary_sensor.bil_stik', 'off')
    await ny(**BIL); await til('lad_nu'); st = await trin(14)
    assert bw() == 206 and (st.attributes['p_maks_w'], st.attributes['bil_w_pr_a']) == (11040, None), ('gæst', bw(), st)
    S('binary_sensor.bil_stik', 'on'); await ny(**BIL); st = await trin(1)
    assert st.attributes['p_maks_w'] == 3296, ('din egen bil igen', st)
    await saet('number', BW, value=412); await saet('number', 'number.wattlas_lader_maal', value=100); S('sensor.bil_soc', 95)
    await ny(**BIL); await til('lad_nu'); await maal(3300, 14)
    assert hass.data[M.NOEGLE].sendt and bw() == 412, ('næsten fuld: bilen skruer selv ned, det læres ikke', bw())
    S('sensor.bil_soc', 50); await maal(3300, 5)
    assert bw() == 206, ('… men ellers', bw())
    await saet('number', BW, value=0)
    print('Det, bilen tager, huskes – kun til ladetid og plan: OK')
    # audit 4/12 C5: en halvt opsat kerne (nødstoppet aktivt) – laderens styring skriver ikke imod nødstoppets stop
    await ny(); await til('lad_nu'); n = len(kald)
    hass.data['wattlas_noedstop'] = types.SimpleNamespace(doed=True)
    await trin(5)
    assert len(kald) == n and not fysik['til'], ('nødstop aktivt: laderen startes ikke', kald[n:])
    del hass.data['wattlas_noedstop']
    print('Audit 4/12 C3/C8 (enfaset bil: plads på én fase, vagten regner med én fase; trefaset uændret): OK')

    # ---- valgt 6/12 efter auditten (B og C) ----
    # B: under et salg fra batteriet viser husets måling kun ca. 50 W (her: maal=False), så vagten "uden for målingen" stoppede bilen og
    # kasserede prøven. Brugerens valg på lader-siden: "Bilen går forud" (standard) eller "Vagten venter under salg"
    VS, AKTIV = 'select.wattlas_lader_ved_salg', 'switch.wattlas_batterisalg_aktiv'
    assert hass.states.get(VS).state == 'bil' and hass.states.get(VS).attributes['options'] == ['bil', 'vagt'], hass.states.get(VS)
    sat_i_gang, gl_start = [], M.kontrol.saet_i_gang
    M.kontrol.saet_i_gang = lambda h, navn: sat_i_gang.append(navn)
    # "Vagten venter under salg": mens Wattlas sælger, tæller uret ikke – bilen lader videre, og prøvens bevis står
    await saet('select', VS, option='vagt')
    await ny(); await til('lad_nu'); await trin(8); assert fysik['til'] and not problem('lader_udenfor')
    M.batterisalg._d(hass)['bekraeftet'] = True  # (salget er bekræftet på målt eksport)
    S(AKTIV, 'on'); st = await trin(30, maal=False)  # 5 min salg
    assert fysik['til'] and not problem('lader_udenfor') and hass.data[M.NOEGLE].d.get('inde'), ('vagten venter under salg: bilen må ikke stoppes', st)
    assert sat_i_gang == [], 'vagten venter: reguleringen sættes ikke i gang (salget skal fortsætte)'
    # … salget er slut, men laderen ses stadig ikke i husets måling: uret begynder forfra, og vagten stopper den efter 60 s som altid
    S(AKTIV, 'off'); st = await trin(4, maal=False)
    assert fysik['til'] and not problem('lader_udenfor'), ('uret begynder forfra efter salget (40 s er ikke nok)', st)
    st = await trin(4, maal=False)
    assert not fysik['til'] and problem('lader_udenfor') and st.state == 'uden for målingen', ('efter salget gælder vagten igen', st)
    # … og vagten venter kun under et salg: uden salg stopper den som før, også med valget sat
    await ny(); await til('lad_nu'); await trin(10, maal=False)
    assert not fysik['til'] and problem('lader_udenfor'), 'valget alene (uden salg) ændrer intet'
    # … og kun under et BEKRÆFTET salg (valgt 6/12): flaget alene, uden målt eksport, giver ingen ventetid
    M.batterisalg._d(hass)['bekraeftet'] = False
    await ny(); await til('lad_nu'); await trin(8); assert fysik['til']
    S(AKTIV, 'on'); await trin(10, maal=False)
    assert not fysik['til'] and problem('lader_udenfor'), 'et salg, der ikke er bekræftet, venter vagten ikke på'
    assert sat_i_gang == [], 'valget "vagt": reguleringen sættes ikke i gang (den stopper ikke salget)'
    S(AKTIV, 'off')
    # "Bilen går forud" (standard): vagten er uændret – den stopper efter 60 s, også under et salg … men når uret starter under et salg,
    # sættes reguleringen i gang straks, så salget stoppes nu (batterisalg.grund: "elbilen lader") og ikke først ved næste runde
    await saet('select', VS, option='bil')
    await ny(); await til('lad_nu'); await trin(8); assert fysik['til'] and sat_i_gang == []
    M.batterisalg._d(hass)['bekraeftet'] = True  # (review 7/12: et BEKRÆFTET salg – ellers kunne vagten vente i "bil", uden at testen så det)
    S(AKTIV, 'on'); await trin(1, maal=False)
    assert sat_i_gang == ['emhass_reguler'], ('bilen går forud: reguleringen sættes i gang, når bilen lader under et salg', sat_i_gang)
    await trin(3, maal=False)  # review 7/12: igen hvert 30. s, til salget er ude (en kørende regulering startes ikke igen) – ikke oftere (+10 A pr. kørsel)
    assert sat_i_gang == ['emhass_reguler'] * 2 and fysik['til'], ('igen efter 30 s (4 trin à 10 s), ikke ved hvert trin', sat_i_gang)
    st = await trin(4, maal=False)
    assert not fysik['til'] and problem('lader_udenfor'), ('bilen går forud: vagten er uændret (stopper salget ikke, stopper den som før)', st)
    S(AKTIV, 'off'); sat_i_gang.clear(); M.batterisalg._d(hass)['bekraeftet'] = False
    await ny(); await til('lad_nu'); await trin(10, maal=False)
    assert sat_i_gang == [], 'uden salg sættes reguleringen ikke i gang'
    M.kontrol.saet_i_gang = gl_start
    print('Valgt 6/12 B: "Vagten venter under salg" (uret står, begynder forfra) og "Bilen går forud" (vagten uændret, reguleringen straks): OK')

    # C: laderen er offline (effekten kan ikke læses), "lad nu": ordren er 0 A – så viger husbatteriets netladning ikke for den
    # (før: 3 × 16 A × 230 V = 11040 W meldt som reserve, så længe netladningen var tændt). Med en lader, der kan læses, er reserven som før
    RS = 'number.wattlas_lader_reserve'
    res = lambda: float(hass.states.get(RS).state)  # noqa: E731
    S('switch.wattlas_netladning', 'on')
    await ny(); await til('lad_nu')
    for _ in range(6):
        verden(); S('sensor.lader_w', 'unavailable'); S('sensor.lader_status', 'unavailable'); ur[0] += 10
        await hass.data[M.NOEGLE].trin()
    await hass.async_block_till_done(); st = hass.states.get('sensor.wattlas_lader')
    assert st.attributes['ordre_a'] == 0 and res() == 0, ('offline lader med ordre 0: ingen reserve', st.state, st.attributes['ordre_a'], res())
    await ny(); await til('lad_nu'); st = await trin(3, hus=5000)  # læsbar lader, der mangler plads (23 A − 21,7 A): reserven meldes som før
    assert st.attributes['ordre_a'] == 0 and res() == round(3 * 16 * 230), ('læsbar lader, der venter på plads: reserven står', st.state, res())
    S('switch.wattlas_netladning', 'off')
    print('Valgt 6/12 C: en lader, der ikke kan læses (ordre 0 A), reserverer ikke plads; en læsbar gør som før: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
