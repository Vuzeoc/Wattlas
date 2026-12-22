# Skift mellem 1 og 3 faser i solen (1.1.15, eksperimentel, kun Easee): reglerne som rene tal, og hele vejen gennem laderens styring mod en
# falsk Easee (fasevalg, pause, en- og trefaset bil, en lader der ikke adlyder fasevalget, en bil der ikke stopper). Uret er testens eget.
# Kør: python tests/test_faseskift.py   (kræver: pip install homeassistant)
import asyncio, types
from datetime import timedelta

from test_flow import ny_hass
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import indstillinger  # noqa: E402

HUS = 1500


def regler(F):
    k = dict(tilladt=True, kun_sol=True, min_a=6, volt=230.0)  # trefaset laveste = 4140 W, enfaset = 1380 W
    # ned: kun en trefaset bil, kun efter NED_S med sol mellem enfaset og trefaset laveste
    h = F.Husk()
    assert F.oensket(0, h, sol_w=3000, **k) is None and F.oensket(500, h, sol_w=3000, **k) is None, 'bilen ikke set på tre faser'
    h = F.Husk(bil3=True)
    assert F.oensket(0, h, sol_w=3000, **k) is None and F.oensket(F.NED_S - 1, h, sol_w=3000, **k) is None
    assert F.oensket(F.NED_S, h, sol_w=3000, **k) == 1
    for sol in (1379, 4140, 9000):  # under enfaset laveste (ingen ladning alligevel) eller nok til tre faser
        h = F.Husk(bil3=True)
        assert all(F.oensket(t, h, sol_w=sol, **k) is None for t in range(0, 1000, 10)), sol
    h = F.Husk(bil3=True)  # en sky afbryder uret
    F.oensket(0, h, sol_w=3000, **k); F.oensket(100, h, sol_w=5000, **k)
    assert F.oensket(F.NED_S, h, sol_w=3000, **k) is None and F.oensket(2 * F.NED_S - 1, h, sol_w=3000, **k) is None and F.oensket(2 * F.NED_S, h, sol_w=3000, **k) == 1
    for felt in (dict(tilladt=False), dict(kun_sol=False)):
        h = F.Husk(bil3=True)
        assert all(F.oensket(t, h, sol_w=3000, **{**k, **felt}) is None for t in range(0, 1000, 10)), felt
    h = F.Husk(bil3=True, laast=True)
    assert all(F.oensket(t, h, sol_w=3000, **k) is None for t in range(0, 1000, 10)), 'låst'
    # grænser: et kvarter mellem skift, PR_LADNING ned pr. ladning, PR_DOEGN skrivninger pr. døgn
    h = F.Husk(bil3=True, sidst=0)  # (uret startes først: ellers giver det første kald None uanset reglen)
    F.oensket(0, h, sol_w=3000, **k)
    assert F.oensket(F.NED_S, h, sol_w=3000, **k) is None and F.oensket(F.MELLEM_S - 1, h, sol_w=3000, **k) is None and F.oensket(F.MELLEM_S, h, sol_w=3000, **k) == 1
    h = F.Husk(bil3=True, n=F.PR_LADNING)
    assert all(F.oensket(t, h, sol_w=3000, **k) is None for t in range(0, 1000, 10)), 'pr. ladning'
    h = F.Husk(bil3=True, dag=[-86000.0] * F.PR_DOEGN)
    F.oensket(0, h, sol_w=3000, **k)
    assert F.oensket(F.NED_S, h, sol_w=3000, **k) is None and F.oensket(500, h, sol_w=3000, **k) == 1, 'døgnloftet glider'
    # op: straks, når solen ikke bestemmer, det fejlede, eller bilen ikke må; i solen først efter OP_S og et kvarter
    for felt in (dict(tilladt=False), dict(kun_sol=False)):
        h = F.Husk(en=True, sidst=0)
        assert F.oensket(1, h, sol_w=0, **{**k, **felt}) == 3, felt
    h = F.Husk(en=True, sidst=0, laast=True)
    assert F.oensket(1, h, sol_w=0, **k) == 3
    h = F.Husk(en=True, sidst=-1e9)
    assert F.oensket(0, h, sol_w=4639, **k) is None and F.oensket(500, h, sol_w=4639, **k) is None, 'op kræver trefaset laveste + 500 W'
    assert F.oensket(600, h, sol_w=4640, **k) is None and F.oensket(600 + F.OP_S, h, sol_w=4640, **k) == 3
    h = F.Husk(en=True, sidst=0)
    F.oensket(0, h, sol_w=9000, **k)
    assert F.oensket(F.OP_S, h, sol_w=9000, **k) is None and F.oensket(F.MELLEM_S, h, sol_w=9000, **k) == 3, 'et kvarter'
    h = F.Husk(en=True, sidst=-1e9, n=F.PR_LADNING, dag=[0.0] * 10)
    assert F.oensket(0, h, sol_w=9000, **k) is None and F.oensket(F.OP_S, h, sol_w=9000, **k) == 3, 'tilbage er aldrig spærret'
    h = F.Husk(en=True, bil3=True, laast=True, n=3)
    h.ny_ladning()
    assert h.en and not (h.bil3 or h.laast or h.n), 'ny ladning: fasevalget gives stadig tilbage'


async def main():
    hass, *_ = await ny_hass('')
    import custom_components.wattlas.lader as M
    regler(M.faseskift)
    await indstillinger.opret(hass)
    await hass.async_block_till_done()
    t0, ur = dt_util.utcnow(), [0]
    nu = lambda: t0 + timedelta(seconds=ur[0])  # noqa: E731
    M.monotonic = lambda: 1000.0 + ur[0]

    class Ur:
        utcnow = staticmethod(nu)

        def __getattr__(self, n):
            return getattr(dt_util, n)
    M.dt_util = Ur()

    def S(e, v, a=None):
        hass.states.async_set(e, v, a, timestamp=nu().timestamp())
    # laderens enhed i Easee-integrationen: fasevalget og strømmen i klemmerne (begge slået fra som standard i integrationen)
    from homeassistant import config_entries
    entry = config_entries.ConfigEntry(version=1, minor_version=1, domain='falsk_easee', title='easee', data={}, options={}, source='user',
                                       unique_id='easee', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(entry)
    reg = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={('easee', 'EH000000')})
    for uid, eid, tk in (('w', 'easee_w', 'power'), ('pm', 'easee_phase_mode', 'phase_mode'), ('i', 'easee_current', 'current'), ('st', 'easee_status', 'status')):
        reg.async_get_or_create('sensor', 'easee', uid, suggested_object_id=eid, device_id=dev.id, config_entry=entry, translation_key=tk)
    EASEE = {'slags': 'easee', 'enhed': dev.id, 'effekt': 'sensor.easee_w', 'status': 'sensor.easee_status', 'faser': 3, 'maks_a': 16, 'inde': True}
    f, kald = {}, []  # kald: (tid, tjeneste, værdi)

    async def tjeneste(call):
        assert call.data['device_id'] == dev.id
        if call.service == 'set_charger_phase_mode':
            kald.append((ur[0], 'fase', call.data['phase_mode']))
            assert not f['w'], ('fasevalget skrevet, mens bilen trækker strøm', f['w'], kald[-6:])  # (Easee: aldrig under last)
            if f['fase_fejl'] == 'udfoert':  # (skyen udfører kaldet, men Home Assistant får en fejl)
                f['mode'] = {'1_phase': 'single', 'auto_phase': 'auto', '3_phase': 'three'}[call.data['phase_mode']]
            if f['fase_fejl']:
                raise M.HomeAssistantError('Easee: cloud error')
            f['mode'] = {'1_phase': 'single', 'auto_phase': 'auto', '3_phase': 'three'}[call.data['phase_mode']]
            return
        if call.service == 'action_command':
            kald.append((ur[0], 'pause', call.data['action_command']))
            f['lim'] = 0
            return
        kald.append((ur[0], 'A', call.data['current']))
        f['lim'] = call.data['current']
    for tj in ('set_charger_dynamic_limit', 'action_command', 'set_charger_phase_mode'):
        hass.services.async_register('easee', tj, indstillinger.omslut(hass, tjeneste))

    def faser():
        """Det, bilen faktisk lader på: én fase, når laderen står på én fase (og adlyder), ellers bilens egne faser."""
        if f['bil_f'] == 1 or f['mode'] == 'single' and f['adlyder']:
            f['har_vaeret_en'] = True
            return 1
        return 1 if f['naegter_op'] and f.get('har_vaeret_en') else 3

    def verden():
        n = faser()
        a = min(f['lim'] or (f['bil_a'] if f['stopper_ikke'] and f['w'] else 0), f['bil_a']) if f['bil'] else 0
        a += f['over'] if a else 0  # (en bil, der tager mere end bestilt)
        if not a and f['traeg'] > 0 and f['w']:  # (en bil, der er længe om at stoppe)
            f['traeg'] -= 1; a = f['w'] / (230 * n)
        w = round(a * 230 * n)
        f['w'], f['n'] = w, n
        S('sensor.easee_status', 'disconnected' if not f['bil'] else 'charging' if w else 'awaiting_start')
        S('sensor.easee_w', w, {'unit_of_measurement': 'W'})
        if f['pm']:
            S('sensor.easee_phase_mode', f['mode'])
        if f['klemmer']:  # Easee: T2–T5 (faserne og nul). En enfaset bil: fasen og nul
            t = [a, a, a, 0] if n == 3 else [a, a, 0, 0]
            S('sensor.easee_current', max(t), {'unit_of_measurement': 'A', **{f'state_inCurrentT{i + 2}': x for i, x in enumerate(t)}})
        S('sensor.wattlas_elbil_effekt', w)
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', 200 + (f['l1'] if i == 1 else 0) + (w / 3 if n == 3 else w if i == 1 else 0))
            S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
        S('sensor.emhass_m_grid_out_total_power', 600 + w)
        S('sensor.emhass_m_load_w_totalpower', HUS + w)
        S('sensor.emhass_solproduktion_samlet', f['sol'])
        # sikkerheden: aldrig mere på en fase end det, Wattlas har bedt om (+ vagtens 2 A), og aldrig strøm på én fase uden et fasevalg fra brugeren eller Wattlas
        if w and f['lim'] and not f['over']:
            assert w / (230 * n) <= f['lim'] + 2, ('over den bestilte strøm pr. fase', f)

    async def trin(n=1, **k):
        f.update(k)
        fra = len(kald)
        for _ in range(n):
            verden(); ur[0] += 10
            await hass.data[M.NOEGLE].trin()
        await hass.async_block_till_done()
        return kald[fra:]

    async def til(o):
        await hass.services.async_call('select', 'select_option', {'entity_id': 'select.wattlas_lader_tilstand', 'option': o}, blocking=True)

    async def tal(e, v):
        await hass.services.async_call('number', 'set_value', {'entity_id': e, 'value': v}, blocking=True)

    async def kontakt(til_):
        await hass.services.async_call('switch', 'turn_on' if til_ else 'turn_off', {'entity_id': 'switch.wattlas_lader_faseskift'}, blocking=True)
    for e, v in {'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.wattlas_konfigureret': 'on', 'number.wattlas_fase_graense_a': 25,
                 'number.wattlas_sikring_a': 25, 'number.wattlas_import_graense_w': 30000}.items():
        S(e, v)
    await tal('number.wattlas_lader_maks_a', 16); await tal('number.wattlas_lader_kwh', 100)
    assert hass.states.get('switch.wattlas_lader_faseskift').state == 'off', 'fra som standard'

    async def ny(tilstand='sol', faseskift=True, **k):
        ur[0] += 100000  # (et nyt døgn: døgnloftet starter forfra)
        f.clear(); f.update({'lim': 0, 'bil_a': 16, 'bil_f': 3, 'bil': True, 'mode': 'auto', 'adlyder': True, 'naegter_op': False, 'stopper_ikke': False,
                             'pm': True, 'klemmer': True, 'fase_fejl': False, 'sol': 9000, 'w': 0, 'over': 0, 'l1': 0, 'traeg': 0, **k})
        S('sensor.wattlas_lader', 'fra', {})  # (intet husket fasevalg fra en tidligere prøve)
        await kontakt(faseskift)
        await til('fra')
        await M.aktiver(hass, types.SimpleNamespace(data={'lader': EASEE}))
        await trin(3)
        await til(tilstand)
        await trin(60)  # sol til tre faser: bilen ses på tre faser (eller én)
        kald.clear()
        return hass.data[M.NOEGLE]

    def fase_kald(k):
        return [v for _t, x, v in k if x == 'fase']

    def problem(p):
        return ir.async_get(hass).async_get_issue('wattlas', p) is not None

    def attr(k):
        return hass.states.get('sensor.wattlas_lader').attributes.get(k)

    # --- 1. fra som standard: lidt sol stopper en trefaset bil som før, fasevalget røres aldrig
    s = await ny(faseskift=False)
    assert f['lim'] == 10 and f['n'] == 3 and s.fs.bil3, ('tre faser i solen', f)
    k = await trin(200, sol=3000)
    assert fase_kald(k) == [] and f['w'] == 0 and f['mode'] == 'auto', ('slået fra: ingen faseskift', k)
    # --- 2. slået til: efter 3 min under trefaset laveste – bilen står stille – én fase, og den lader på solen
    s = await ny()
    k = await trin(30, sol=3000)
    assert fase_kald(k) == ['1_phase'] and f['mode'] == 'single' and s.fs.en, k
    i = next(j for j, (_t, x, _v) in enumerate(k) if x == 'fase')
    assert k[i - 1][1:] == ('A', 0) or k[i - 1][1] == 'pause', ('stop før skiftet', k)
    assert k[i][0] - k[0][0] >= 170, ('først efter 3 min', k)
    k = await trin(60, sol=3000)
    assert f['n'] == 1 and f['w'] >= 6 * 230 and f['lim'] == 6, ('lader på én fase med solen', f, k)
    assert attr('fase_brugers') == 'auto_phase' and attr('fase_en') is True, (attr('fase_brugers'), attr('fase_en'))
    assert not problem('lader_over_graense') and not problem('lader_stopper_ikke')
    # mere sol på én fase: strømmen følger (16 A er højst ca. 3,7 kW)
    await trin(30, sol=4500)
    assert f['n'] == 1 and f['lim'] == 13, f
    # --- 3. solen rækker til tre faser igen (≥ 4140 + 500 W i 2 min, og et kvarter efter skiftet): først 0 A, så brugerens eget valg
    k = await trin(120, sol=8000)
    assert fase_kald(k) == ['auto_phase'] and f['mode'] == 'auto' and not s.fs.en, k
    i = next(j for j, (_t, x, _v) in enumerate(k) if x == 'fase')
    assert [v for _t, x, v in k[:i] if x == 'A'][-1] == 0, ('0 A lige før tre faser (strømmen fra én fase må aldrig ramme tre)', k)
    k = await trin(60, sol=8000)
    assert f['n'] == 3 and f['lim'] == 9, ('tilbage på tre faser', f, k)
    assert attr('fase_brugers') is None
    # --- 4. "Lad nu" på én fase: tilbage straks (intet kvarter), så fuld strøm på tre faser
    s = await ny(); await trin(90, sol=3000); assert s.fs.en and f['w'], f
    f['traeg'] = 8; await til('lad_nu')  # (bilen er 80 s om at stoppe: pausen efter stoppet er forbi, når fasevalget skrives)
    k = await trin(30)
    assert fase_kald(k) == ['auto_phase'] and f['mode'] == 'auto', k
    k += await trin(20)
    assert f['n'] == 3 and f['lim'] == 16, f
    tf = next(t for t, x, _v in k if x == 'fase')
    assert next(t for t, x, v in k if x == 'A' and v and t > tf) - tf >= 60, ('et minut på 0 A efter skiftet', k)
    # --- 5. stikket ud på én fase: brugerens valg tilbage; den næste ladning starter forfra (bilen skal ses på tre faser igen)
    s = await ny(); await trin(30, sol=3000); assert s.fs.en
    k = await trin(5, bil=False)
    assert fase_kald(k) == ['auto_phase'] and f['mode'] == 'auto' and not s.fs.bil3, k
    k = await trin(60, bil=True, sol=3000)
    assert fase_kald(k) == [], ('ny ladning: bilen er ikke set på tre faser endnu', k)
    # --- 6. en enfaset bil (fx en plug-in-hybrid): laderen røres aldrig – begge slags biler lader som før
    s = await ny(bil_f=1)
    k = await trin(200, sol=3000)
    assert fase_kald(k) == [] and not s.fs.bil3 and f['n'] == 1 and f['lim'] == 6, ('enfaset bil', k, f)
    # … også uden Easees klemmer (kun effekten): en enfaset bil ligner aldrig en trefaset
    s = await ny(bil_f=1, klemmer=False)
    assert fase_kald(await trin(200, sol=3000)) == [] and not s.fs.bil3
    # --- 7. uden Easees klemmer: en trefaset bil ses af effekten (mere end én fase kan bære) – skiftet virker også dér
    s = await ny(klemmer=False)
    assert s.fs.bil3
    assert fase_kald(await trin(30, sol=3000)) == ['1_phase']
    # --- 8. fasevalget kan ikke læses (sensoren slået fra), eller brugeren har selv låst laderen til én fase: intet skift
    for k_ in (dict(pm=False), dict(mode='single')):
        s = await ny(**k_)
        if not f['pm']:
            hass.states.async_remove('sensor.easee_phase_mode')
        k = await trin(200, sol=3000)
        assert fase_kald(k) == [] and not s.fs.laast and s.fs.skifter is None and not s.fs.en, (k_, k, s.fs)  # (intet forsøg)
    # --- 9. laderen siger ja, men lader stadig på tre faser: opdaget på effekten, tilbage til brugerens valg, ingen flere skift i ladningen, ingen nødstop
    s = await ny(adlyder=False)
    k = await trin(90, sol=3000)
    assert fase_kald(k) == ['1_phase', 'auto_phase'] and s.fs.laast and not s.fs.en, k
    assert not problem('lader_over_graense'), 'ikke en strøm over grænsen: hver fase havde den bestilte strøm'
    assert fase_kald(await trin(400, sol=3000)) == [], 'låst resten af ladningen'
    # --- 10. bilen stopper ikke på 0 A: fasevalget skrives aldrig (målt stille, ikke svaret)
    s = await ny(stopper_ikke=True)
    k = await trin(60, sol=3000)
    assert fase_kald(k) == [] and s.fs.laast, k
    # --- 11. Easees sky svarer med en fejl: måske udført – dit fasevalg gives straks tilbage (det fejler også her), ingen nye forsøg på at gå ned,
    # pladsen regnes på alle faser, og der prøves igen efter 5 min (review 1.1.15 #2 og #4)
    s = await ny(fase_fejl=True)
    k = await trin(100, sol=3000)
    fk = [x for x in k if x[1] == 'fase']
    assert [x[2] for x in fk] == ['1_phase', 'auto_phase', 'auto_phase'] and fk[2][0] - fk[1][0] == 300, ('straks, så efter 5 min', k)
    assert s.fs.en and s.fs.laast and f['mode'] == 'auto' and len(s.fs.dag) == 3 and s.fs.fejl == 3, s.fs
    assert attr('w_pr_a') > 600, ('uvist fasevalg: pladsen og solen regnes på alle faser', attr('w_pr_a'))
    f['fase_fejl'] = False
    k = await trin(300, sol=3000)
    assert fase_kald(k) == [], ('efter tre fejl i træk: en time', k)
    k = await trin(100, sol=3000)
    assert fase_kald(k) == ['auto_phase'] and not s.fs.en and s.fs.laast, k
    # … skyen udførte skiftet ned, men svarede med en fejl: laderen står på én fase – tilbage til dit valg med det samme, også i Lad nu
    s = await ny(fase_fejl='udfoert')
    k = await trin(30, sol=3000)
    assert fase_kald(k)[:2] == ['1_phase', 'auto_phase'] and s.fs.en and f['mode'] == 'auto', k
    f['fase_fejl'] = False; await til('lad_nu')
    k = await trin(30)
    assert fase_kald(k) == ['auto_phase'] and not s.fs.en and f['mode'] == 'auto', k
    # … og et skift tilbage, der fejler, prøves igen (laderen står imens på én fase, og pladsen regnes på én)
    s = await ny(); await trin(30, sol=3000); assert s.fs.en
    f['fase_fejl'] = True; await til('lad_nu')
    k = await trin(20)
    assert fase_kald(k) == ['auto_phase'] and s.fs.en and f['mode'] == 'single', k
    assert attr('plads_a') < 20, ('uvist fasevalg: pladsen regnes på alle faser (bilens strøm tæller ikke tre gange)', attr('plads_a'))
    f['fase_fejl'] = False
    k = await trin(40)
    assert fase_kald(k) == ['auto_phase'] and not s.fs.en and f['mode'] == 'auto', ('igen efter 5 min', k)
    # --- 12. "fra" og skygge: laderen gives fri – fasevalget først, så strømmen
    # (review 1.1.15 #1) bilen lader på én fase, når "fra"/skygge vælges: først 0 A og bilen målt stille, så fasevalget, så strømmen (fakens vagt
    # fejler testen, hvis fasevalget skrives under last)
    for valg in ('fra', 'skygge'):
        s = await ny(); await trin(90, sol=3000); assert s.fs.en and f['w'] > 1000, f
        if valg == 'fra':
            await til('fra')
        else:
            await hass.services.async_call('switch', 'turn_on', {'entity_id': 'switch.wattlas_skygge'}, blocking=True)
        k = await trin(20)
        v = [x for x in k if x[1] in ('fase', 'A')]
        assert [x[1:] for x in v] == [('A', 0), ('fase', 'auto_phase'), ('A', 32)] and v[0][0] < v[1][0], (valg, k)
        assert not s.fs.en and f['mode'] == 'auto' and attr('fase_brugers') is None, (valg, s.fs)  # (ellers skrives det igen ved hver genstart)
        if valg == 'skygge':
            await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_skygge'}, blocking=True)
    # … og svarer Easees sky med en fejl: laderen bliver på 0 A, og der prøves igen efter 5 min – ikke hvert trin, og strømmen gives ikke fri imens
    s = await ny(); await trin(90, sol=3000); assert s.fs.en
    f['fase_fejl'] = True; await til('fra')
    k = await trin(25)
    assert fase_kald(k) == ['auto_phase'] and not [x for x in k if x[1] == 'A' and x[2]] and s.fs.en, k
    f['fase_fejl'] = False
    k = await trin(15)
    assert [x[1:] for x in k if x[1] in ('fase', 'A')] == [('fase', 'auto_phase'), ('A', 32)] and not s.fs.en, k
    # --- 13. en genstart på én fase: det huskede fasevalg gives tilbage af den nye styring (fx når stikket tages ud)
    s = await ny(); await trin(30, sol=3000); assert s.fs.en and attr('fase_brugers') == 'auto_phase'
    await s.luk()
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': EASEE}))
    s2 = hass.data[M.NOEGLE]
    k = await trin(1)
    assert s2 is not s and s2.fs.en and s2.lader.brugers == 'auto_phase', 'husket efter genstart'
    k = await trin(5, bil=False)
    assert fase_kald(k) == ['auto_phase'] and f['mode'] == 'auto', k
    # … og står valget på "fra" efter genstarten: fasevalget gives tilbage (Wattlas har ikke sendt noget endnu)
    s = await ny(); await trin(30, sol=3000); assert s.fs.en
    await M.afslut(hass); await til('fra')
    hass.data.pop(M.EGEN, None); hass.data.pop(M.PROEVE, None)  # (en rigtig genstart: intet i hukommelsen)
    # (review 1.1.15 #3) et strømsvigt: HA's gendannede tilstand er fra før skiftet (uden fase_brugers) – Wattlas' eget lager husker det
    hass.states.async_set('sensor.wattlas_lader', 'lader', {})
    assert await M._husket_fase(hass, dev.id) == 'auto_phase' and await M._husket_fase(hass, 'en anden lader') is None, 'kun denne lader (#5)'
    await M.aktiver(hass, types.SimpleNamespace(data={'lader': EASEE}))
    k = await trin(3)
    assert fase_kald(k) == ['auto_phase'] and f['mode'] == 'auto' and not hass.data[M.NOEGLE].fs.en, k
    # … og når Wattlas fjernes, mens laderen står på én fase uden en styring (slip_ved_fjernelse)
    s = await ny(); await trin(30, sol=3000); assert s.fs.en
    await s.luk(); kald.clear()
    await M._slip(hass, {'d': EASEE})
    assert fase_kald(kald) == ['auto_phase'], kald
    # --- 14. bilen tager ikke de ekstra faser igen (nogle først i en ny ladning): bliver på det, ingen nye skift ned i ladningen
    s = await ny(naegter_op=True); await trin(30, sol=3000); assert s.fs.en
    await trin(120, sol=8000)
    assert not s.fs.en and f['n'] == 1 and s.fs.laast, ('nægter', s.fs, f)
    assert fase_kald(await trin(300, sol=3000)) == []
    # --- 16. fasegrænsen på én fase: bilen får kun pladsen på den fase, den sidder på (anden last på L1)
    s = await ny(); await trin(30, sol=4500); assert s.fs.en
    await trin(30, l1=3700)
    assert f['n'] == 1 and f['lim'] == 8, ('pladsen på L1 (25 A − 17 A anden last)', f)
    # --- 17. bilen tager mere end bestilt på én fase: vagten regner med én fase (ellers så 9 A på én fase ud som 3 A)
    s = await ny(); await trin(90, sol=3000); assert s.fs.en and f['lim'] == 6, f
    await trin(8, over=3)
    assert problem('lader_over_graense') and not s.fs.laast, ('over grænsen på én fase', f, s.fs)
    ir.async_get(hass).async_delete('wattlas', 'lader_over_graense')
    # --- 18. (advisor) Easees sky melder sent: en enfaset bil skrues ned fra 16 til 6 A, og det gamle tal (3680 W) ligner tre faser ved 6 A.
    # Direkte på _faseskift (i hele forløbet stopper andre vagter bilen, før et friskt tal kommer): efter en sænkning læres tre faser først,
    # når tallet er faldet tydeligt
    s = await ny(bil_f=1, faseskift=False); await trin(3)
    ind = types.SimpleNamespace(tilsluttet=True, tilstand='sol', plan=False, noed=False, i_gang=False, min_a=6)
    nu0 = M.monotonic()
    s.sendt, s.sendt_nu, s.fs = 6, nu0 - 200, M.faseskift.Husk()
    s.saenket_fra_w = 3680
    await s._faseskift(nu0, ind, 3680.0, None, 2000.0, 230.0)
    assert not s.fs.bil3, 'gammelt tal efter en sænkning taget for tre faser'
    s.saenket_fra_w = 4300  # (… et tal, der er faldet tydeligt, tæller: fx en trefaset bil fra 6,2 kW)
    await s._faseskift(nu0, ind, 3680.0, None, 2000.0, 230.0)
    assert s.fs.bil3, 'faldet tal tæller'
    s.fs, s.saenket_fra_w = M.faseskift.Husk(), None  # (… og uden sænkning)
    await s._faseskift(nu0, ind, 3680.0, None, 2000.0, 230.0)
    assert s.fs.bil3, 'uden sænkning'
    # --- 19. "står stille" kræver 0 A sendt og en måling efter stoppet (ikke et tal fra lige før, fx lige efter en start)
    kald.clear(); f['w'] = 0  # (fakens vagt: bilen står stille, når fasevalget skrives)
    s.fs = M.faseskift.Husk(skifter=1, skift_fra=nu0)
    s.sendt = 6
    assert await s._faseskift(nu0, ind, 0.0, None, 2000.0, 230.0) == 'skifter faser' and fase_kald(kald) == [] and s.fs.skifter == 1, 'ikke stoppet endnu'
    s.sendt, s.sendt_nu, s.sendt_tid = 0, nu0, nu() + timedelta(seconds=3600)  # (stoppet lige nu; målingen er fra før)
    assert await s._faseskift(nu0, ind, 0.0, None, 2000.0, 230.0) == 'skifter faser' and fase_kald(kald) == [], 'måling fra før stoppet'
    s.sendt_nu = nu0 - 200  # (… efter 100 s gælder den: stoppet er så gammelt, at bilen står stille)
    await s._faseskift(nu0, ind, 0.0, None, 2000.0, 230.0)
    assert fase_kald(kald) == ['1_phase'] and s.fs.en, kald
    await s._faseskift(nu0 + 1000, types.SimpleNamespace(**{**vars(ind), 'tilstand': 'lad_nu'}), 0.0, None, 2000.0, 230.0)  # (tilbage igen)
    assert fase_kald(kald) == ['1_phase', 'auto_phase'], kald
    # --- 15. Easees klemmer: en enfaset bil (fasen og nul) = én fase, en trefaset = tre
    s = await ny(bil_f=1); await trin(3)
    assert s._faser_maalt(f['w']) == 1, f
    s = await ny(); await trin(3)
    assert s._faser_maalt(f['w']) == 3, f
    S('sensor.easee_current', 10, {'unit_of_measurement': 'A', 'state_inCurrentT2': 1.5, 'state_inCurrentT3': 1.5, 'state_inCurrentT4': 1.5, 'state_inCurrentT5': 0})
    assert s._faser_maalt(f['w']) is None, 'klemmerne passer ikke med effekten'
    print('Faseskift (Easee, eksperimentel): regler, skift ned og op, tilbage ved Lad nu/stik ud/fra/skygge/genstart, enfaset bil urørt, fejl opdaget: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
