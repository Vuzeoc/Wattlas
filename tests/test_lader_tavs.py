# (21/12) En elbil-lader, der går tavs: OCPP stod live i 14 timer på "Available" uden ét heartbeat, og bilen fik ingen plan. Wattlas skal melde det
# og (kun OCPP) genindlæse integrationen – højst hver time og 3 gange i døgnet – og aldrig i skygge eller "fra". Uret er testens eget.
# Kør: python tests/test_lader_tavs.py   (kræver: pip install homeassistant)
import asyncio, types
from datetime import timedelta

from test_flow import ny_hass
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
import indstillinger  # noqa: E402

OCPP = {'slags': 'ocpp', 'effekt': 'sensor.lader_w', 'status': 'sensor.lader_status', 'transaktion': 'sensor.tx', 'devid': 'lader',
        'til_fra': 'switch.lader', 'faser': 3, 'maks_a': 16, 'inde': True}
HB = 'sensor.lader_heartbeat'


async def main():
    hass, *_ = await ny_hass('')
    import custom_components.wattlas.lader as M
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
    # laderens enhed: effekt og heartbeat på samme enhed og samme opsætning (som HA's OCPP)
    from homeassistant import config_entries
    entry = config_entries.ConfigEntry(version=1, minor_version=1, domain='falsk_ocpp', title='ocpp', data={}, options={}, source='user',
                                       unique_id='ocpp', discovery_keys={}, subentries_data=None)
    await hass.config_entries.async_add(entry)
    reg = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={('ocpp', 'lader')})
    for uid, eid in (('w', 'lader_w'), ('hb', 'lader_heartbeat'), ('st', 'lader_status')):
        reg.async_get_or_create('sensor', 'ocpp', uid, suggested_object_id=eid, device_id=dev.id, config_entry=entry)
    genindlaest, beskeder = [], []

    async def genindlaes(eid):  # som HA: entiteterne skrives igen (utilgængelige et øjeblik, så den sidste værdi) – laderen forbinder sig ikke
        genindlaest.append((ur[0], eid))
        for e in (HB, 'sensor.lader_status'):
            v = hass.states.get(e).state
            S(e, 'unavailable'); S(e, v)
        return True
    hass.config_entries.async_reload = genindlaes

    async def besked(_h, titel, tekst, tag):
        beskeder.append((ur[0], titel, tekst))
    M.tjenester.send_besked = besked

    async def tjeneste(call):
        pass
    for dom, tj in (('homeassistant', 'turn_on'), ('homeassistant', 'turn_off'), ('ocpp', 'set_charge_rate')):
        hass.services.async_register(dom, tj, indstillinger.omslut(hass, tjeneste))
    for e, v in {'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.wattlas_konfigureret': 'on', 'number.wattlas_fase_graense_a': 25,
                 'number.wattlas_sikring_a': 25, 'number.wattlas_import_graense_w': 30000, 'switch.lader': 'off', 'sensor.tx': 0}.items():
        S(e, v)
    for i in (1, 2, 3):
        S(f'sensor.emhass_m_external_ct_w_l{i}', 200); S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
    f = {'hb': 300}

    async def trin(n=1):
        """n trin à 10 s. Laderen sender heartbeat hvert f['hb'] s (None = tavs)."""
        for _ in range(n):
            if f['hb'] and ur[0] % f['hb'] == 0:
                S(HB, nu().isoformat())
            ur[0] += 10
            await hass.data[M.NOEGLE].trin()
        await hass.async_block_till_done()

    async def til(o):
        await hass.services.async_call('select', 'select_option', {'entity_id': 'select.wattlas_lader_tilstand', 'option': o}, blocking=True)

    async def ny(tilstand='klar', konf=OCPP, hb=300, status='Available'):
        ur[0] = (ur[0] // 3600 + 30) * 3600  # (et nyt døgn: grænsen på 3 pr. døgn starter forfra)
        f['hb'] = hb
        genindlaest.clear(); beskeder.clear()
        S('sensor.lader_w', 0, {'unit_of_measurement': 'W'}); S('sensor.lader_status', status); S(HB, nu().isoformat())
        await til('fra')
        await M.aktiver(hass, types.SimpleNamespace(data={'lader': konf}))
        await til(tilstand)
        await trin(1)
        return hass.data[M.NOEGLE]

    def problem():
        return ir.async_get(hass).async_get_issue('wattlas', 'lader_tavs') is not None

    meldt = []
    hass.bus.async_listen('wattlas_lader', callback(lambda ev: meldt.append(ev.data)))  # (callback: i rækkefølge, ikke i en tråd)

    def attr():
        return types.SimpleNamespace(attributes=meldt[-1])
    await hass.services.async_call('switch', 'turn_on', {'entity_id': M.GENINDLAES}, blocking=True)
    assert hass.states.is_state(M.GENINDLAES, 'on')

    # --- 1. laderen melder hvert 5. min: intet sker i 2 timer
    await ny()
    await trin(720)
    assert not genindlaest and not beskeder and not problem(), (genindlaest, beskeder)
    # --- 2. den går tavs: genindlæses efter 15 min (ikke før), og da det ikke hjælper: besked efter de næste 15 min (ikke en genindlæsning mere i timen)
    f['hb'], start = None, ur[0]
    await trin(80)  # 13 min 20 s
    assert not genindlaest, ('for tidligt', genindlaest)
    await trin(20)
    assert len(genindlaest) == 1 and 900 <= genindlaest[0][0] - start <= 1220 and genindlaest[0][1] == entry.entry_id, genindlaest
    assert not beskeder and not problem(), 'først genindlæsning, så besked'
    await trin(100)
    assert len(genindlaest) == 1 and len(beskeder) == 1 and beskeder[0][1] == 'Elbil-laderen svarer ikke' and 'genindlæst' in beskeder[0][2], beskeder
    assert problem()
    # … en genindlæsning viser status "unavailable" et øjeblik: det er ikke et svar fra laderen
    S('sensor.lader_status', 'unavailable')
    await trin(1)
    S('sensor.lader_status', 'Available')
    await trin(1)
    assert len(beskeder) == 1 and problem(), ('"unavailable" er ikke et svar', beskeder)
    # … højst én gang i timen og 3 gange i døgnet; én besked
    await trin(6 * 360)
    assert len(genindlaest) == 3 and len(beskeder) == 1, (genindlaest, beskeder)
    assert all(b[0] - a[0] >= 3600 for a, b in zip(genindlaest, genindlaest[1:])), genindlaest
    # --- 3. den svarer igen: reparationen væk, én besked "svarer igen"
    f['hb'] = 300
    await trin(40)
    assert not problem() and len(beskeder) == 2 and beskeder[1][1] == 'Elbil-laderen svarer igen', beskeder
    # … en genindlæsning, der hjalp, og tavs igen inden for timen: besked uden "genindlæst" (den hjalp jo sidst), ingen ny genindlæsning
    await ny()
    await trin(70)
    f['hb'] = None
    await trin(100)
    assert len(genindlaest) == 1 and not beskeder, (genindlaest, beskeder)
    f['hb'] = 300
    await trin(40)
    f['hb'] = None
    await trin(110)
    assert len(genindlaest) == 1 and len(beskeder) == 1 and 'genindlæst' not in beskeder[0][2], (genindlaest, beskeder)
    f['hb'] = 300
    await trin(40)
    # --- 4. kontakten fra, skygge og "fra": ingen genindlæsning, kun besked
    for navn, slaa in (('kontakt fra', lambda: hass.services.async_call('switch', 'turn_off', {'entity_id': M.GENINDLAES}, blocking=True)),
                       ('skygge', lambda: hass.services.async_call('switch', 'turn_on', {'entity_id': 'switch.wattlas_skygge'}, blocking=True)),
                       ('fra', lambda: til('fra'))):
        await ny()
        await slaa()
        await trin(70)  # (to heartbeats: intervallet kendes)
        f['hb'] = None
        await trin(120)
        assert not genindlaest and len(beskeder) == 1 and problem(), (navn, genindlaest, beskeder)
        await hass.services.async_call('switch', 'turn_on', {'entity_id': M.GENINDLAES}, blocking=True)
        await hass.services.async_call('switch', 'turn_off', {'entity_id': 'switch.wattlas_skygge'}, blocking=True)
    # --- 5. en lader med heartbeat hver halve time: ingen alarm efter 15 min, først efter 3 × intervallet
    await ny(hb=1800)
    await trin(400)  # intervallet ses
    f['hb'], start = None, ur[0]
    await trin(300)  # 50 min
    assert not genindlaest and not beskeder, ('langt interval er ikke tavs', genindlaest)
    await trin(300)
    assert genindlaest, 'tavs efter 3 × intervallet'
    # … og kun ét heartbeat set (intervallet ukendt): ingen alarm på heartbeatet
    await ny(hb=None)
    await trin(400)
    assert not genindlaest and not beskeder, 'intervallet er ikke set'
    # --- 6. status utilgængelig i 15 min (også uden heartbeat): tavs
    await ny(hb=None, status='unavailable')
    await trin(80)
    assert not genindlaest
    await trin(20)
    assert len(genindlaest) == 1, 'utilgængelig i 15 min'
    # … men "unknown" i timevis (en hvilende lader kan stå sådan) er ikke tavs
    await ny(status='unknown')
    S('sensor.lader_w', 'unknown')
    await trin(400)
    assert not genindlaest and not beskeder, ('unknown er ikke tavs', genindlaest, beskeder)
    # --- 7. bilens eget stik: sat i og hjemme, mens laderen i 15 min siger "Available" → tavs. Ude: intet. Laderen siger "Preparing": intet
    for sted, laderen, ventet in (('home', 'Available', 1), ('not_home', 'Available', 0), ('home', 'Preparing', 0)):
        S('binary_sensor.bil_stik', 'on'); S('device_tracker.bil', sted)
        await ny(konf={**OCPP, 'bil_stik': 'binary_sensor.bil_stik', 'bil_hjem': 'device_tracker.bil'}, status=laderen)
        await trin(100)
        assert len(genindlaest) == ventet, (sted, laderen, genindlaest)
        if ventet:
            assert attr().attributes.get('tavs') == 'bilen sat i', (attr().attributes.get('tavs'), genindlaest, beskeder, [m.get('tavs') for m in meldt[-15:]])
    # --- 8. andre ladere: aldrig genindlæsning, kun besked
    await ny(konf={'slags': 'entiteter', 'effekt': 'sensor.lader_w', 'status': 'sensor.lader_status', 'til_fra': 'switch.lader', 'faser': 3,
                   'maks_a': 16, 'inde': True}, hb=None, status='unavailable')
    await trin(120)
    assert not genindlaest and len(beskeder) == 1 and problem(), (genindlaest, beskeder)
    assert attr().attributes.get('ocpp') is False
    # --- 9. en fejl i vagten standser ikke styringen (den melder kun)
    await ny(tilstand='lad_nu', status='Charging')
    o = M.Styring._tavs
    M.Styring._tavs = lambda *_: 1 / 0
    try:
        styr = hass.data[M.NOEGLE]
        styr.sidst_w = 'før'
        await trin(3)
        assert styr.sidst_w == 0, ('styringen kørte ikke videre efter en fejl i vagten', styr.sidst_w)
    finally:
        M.Styring._tavs = o
    print('Tavs elbil-lader: besked, og OCPP genindlæses højst hver time og 3 gange i døgnet: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
