# Elbil-lader over OCPP, der melder sin effekt sent eller slet ikke: Solladning må ikke svinge. Og stikket ud og i: laderens egen nye ladning får
# Wattlas' grænse med det samme, og et stop på en ladning, der er slut, sendes ikke igen og igen. Uret er testens eget.
# Kør: python tests/test_lader_sol.py   (kræver: pip install homeassistant)
import asyncio, types
from datetime import timedelta

from test_flow import ny_hass
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import indstillinger  # noqa: E402

OCPP = {'slags': 'ocpp', 'effekt': 'sensor.lader_w', 'status': 'sensor.lader_status', 'transaktion': 'sensor.tx', 'devid': 'lader',
        'til_fra': 'switch.lader', 'faser': 3, 'maks_a': 16, 'inde': True}
HUS = 1500


async def main():
    hass, *_ = await ny_hass('')
    import custom_components.wattlas.lader as M
    await indstillinger.opret(hass)
    await hass.async_block_till_done()
    t0, ur = dt_util.utcnow(), [0]
    nu = lambda: t0 + timedelta(seconds=ur[0])  # noqa: E731
    M.monotonic = lambda: 1000.0 + ur[0]

    class Ur:  # laderen ser testens ur; resten af Home Assistant det rigtige
        utcnow = staticmethod(nu)

        def __getattr__(self, n):
            return getattr(dt_util, n)
    M.dt_util = Ur()

    def S(e, v, a=None):
        hass.states.async_set(e, v, a, timestamp=nu().timestamp())
    f = {}
    ordrer = []  # (tid, transaktion, A)

    async def tjeneste(call):
        if call.domain == 'homeassistant':
            assert call.service == 'turn_on', 'OCPP: integrationens stop-kontakt bruges aldrig'
            f.update(tx=f['tx_nr'] + 1, tx_nr=f['tx_nr'] + 1, lim=16, status='Charging')
            S('sensor.tx', f['tx']); S('sensor.lader_status', 'Charging')
            return
        p = call.data['custom_profile']
        a = p['chargingSchedule']['chargingSchedulePeriod'][0]['limit']
        ordrer.append((ur[0], p['transactionId'], a))
        if f.get('tavs'):
            raise HomeAssistantError('the charger did not answer the custom profile')
        if p['transactionId'] != f['tx'] or f.get('afviser'):
            raise HomeAssistantError('custom profile: Rejected')
        f['lim'] = a
        if a == 0:
            f.update(tx=0, status='Finishing')
            S('sensor.tx', 0); S('sensor.lader_status', 'Finishing')
    for dom, tj in (('homeassistant', 'turn_on'), ('homeassistant', 'turn_off'), ('ocpp', 'set_charge_rate')):
        hass.services.async_register(dom, tj, indstillinger.omslut(hass, tjeneste))

    def verden():
        """Bilen følger grænsen, husets måling viser det med det samme, og laderen melder hvert 60. sekund (melder = False: slet ikke).
        ramme: som en rigtig bil – den begynder først 'ramme' sekunder efter starten og er derefter 20 s om at nå op."""
        maal = round(min(f['lim'], f['bil_a']) * 230 * f['f']) if f['tx'] else 0
        if not maal:
            f['fra_t'] = None
        elif f.get('fra_t') is None:
            f['fra_t'] = ur[0]
        w = maal
        if maal and f.get('ramme'):
            w = 0 if ur[0] - f['fra_t'] < f['ramme'] else min(maal, f['w'] + maal // 2) if maal > f['w'] else maal
        f['w'] = w
        if f['status'] != f.get('st'):
            S('sensor.lader_status', f['status']); f['st'] = f['status']
        if f['melder'] and w and ur[0] - f['meldt'] >= 60:
            S('sensor.lader_w', w, {'unit_of_measurement': 'W'}); f['meldt'] = ur[0]
        S('sensor.wattlas_elbil_effekt', hass.states.get('sensor.lader_w').state)  # (bygget af laderens tal: lige så gammelt)
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_external_ct_w_l{i}', 200 + (w / 3 if f['f'] == 3 else w if i == 1 else 0))
            S(f'sensor.emhass_m_grid_current_v_l{i}', 230)
        S('sensor.emhass_m_grid_out_total_power', 600 + w)
        f.setdefault('hus', []).append(HUS + w)
        S('sensor.emhass_m_load_w_totalpower', f['hus'][-1 - min(f.get('bagud', 0), len(f['hus']) - 1)])  # (bagud: så mange trin er husets måling efter)
        S('sensor.emhass_solproduktion_samlet', f['sol'])
        if f.get('som_ha'):  # som inddata.elbil_effekt: under halvdelen af laderens tal i husets forbrug = 0 (laderen ses ikke i målingen)
            lw, last = float(hass.states.get('sensor.lader_w').state), float(f['hus'][-1 - min(f.get('bagud', 0), len(f['hus']) - 1)])
            S('sensor.wattlas_elbil_effekt', 0 if last < lw / 2 else lw)

    async def trin(n=1, **k):
        """n trin à 10 s. Svarer med ordrerne undervejs."""
        f.update(k)
        fra = len(ordrer)
        for _ in range(n):
            verden(); ur[0] += 10
            await hass.data[M.NOEGLE].trin()
        await hass.async_block_till_done()
        return [a for _t, _x, a in ordrer[fra:]]

    async def til(o):
        await hass.services.async_call('select', 'select_option', {'entity_id': 'select.wattlas_lader_tilstand', 'option': o}, blocking=True)

    async def tal(e, v):
        await hass.services.async_call('number', 'set_value', {'entity_id': e, 'value': v}, blocking=True)
    for e, v in {'binary_sensor.emhass_ui_data_frisk': 'on', 'binary_sensor.wattlas_konfigureret': 'on', 'number.wattlas_fase_graense_a': 25,
                 'number.wattlas_sikring_a': 25, 'number.wattlas_import_graense_w': 30000}.items():
        S(e, v)
    S('switch.lader', 'off')
    await tal('number.wattlas_lader_maks_a', 16); await tal('number.wattlas_lader_kwh', 100)

    async def ny(tilstand, konf=OCPP, **k):
        ur[0] += 2000
        f.clear(); f.update({'tx': 0, 'tx_nr': 41, 'lim': 16, 'bil_a': 16, 'f': 3, 'melder': True, 'meldt': -1e9, 'sol': 0, 'status': 'Finishing', 'w': 0, **k})
        S('sensor.tx', 0); S('sensor.lader_w', 0, {'unit_of_measurement': 'W'})
        await tal('number.wattlas_lader_bil_w_pr_a', k.get('bil_w', 0))
        await til('fra')
        await M.aktiver(hass, types.SimpleNamespace(data={'lader': konf}))
        await trin(3); ordrer.clear()
        await til(tilstand)
        return hass.data[M.NOEGLE]

    def problem(p):
        return ir.async_get(hass).async_get_issue('wattlas', p) is not None

    # --- 1. Solladning med en lader, der melder hvert minut: 9000 W sol − 1500 W hus = 10,9 A. Én start, og ordren bliver stående
    await ny('sol')
    o = await trin(360, sol=9000)
    assert o == [10], ('én start på 10 A, derefter ingen ændring i en time', o)
    # … solen stiger og falder: én ændring hver gang
    assert (o := await trin(60, sol=11000)) == [13], ('op én gang', o)
    assert (o := await trin(60, sol=7000)) == [7], ('ned én gang, ikke i flere hop', o)
    # --- 1b. en bil, der er længe om at begynde, og en melding midt i, at strømmen stiger: stadig én start og ingen svingninger
    for ramme in (10, 20, 30, 40):
        for fase in (0, 10, 20, 30, 40, 50):
            await ny('sol', ramme=ramme); f['meldt'] = ur[0] - fase
            o = await trin(45, sol=9000)
            assert o == [10], ('langsom start', ramme, fase, o)
    # --- 1c. husets måling er 10–20 s efter bilen: en sænkning må ikke ses som mindre sol og give ét hop mere (set i test-VM'en 20/12: 12 → 10 → 8 → 10)
    for bagud in (1, 2):
        for melder in (True, False):
            await ny('sol', bagud=bagud); await trin(60, sol=9000); assert f['lim'] == 10, f
            for sol, a in ((11000, 13), (9000, 10), (11000, 13)):
                assert (o := await trin(60, sol=sol, melder=melder)) == [a], ('huset bagud', bagud, melder, a, o)
    # --- 2. laderen holder op med at melde: det sidste tal står (7 A), men solen følges stadig, og ordren svinger ikke
    await ny('sol'); await trin(60, sol=9000); assert f['lim'] == 10, f
    o = await trin(60, melder=False)
    assert o == [], ('uændret sol, ingen melding: uændret ordre', o)
    assert (o := await trin(120, sol=11000)) == [13], ('op én gang uden melding', o)
    assert (o := await trin(120, sol=9000)) == [10], ('ned én gang uden melding', o)
    # … og går solen væk, stopper den
    assert (o := await trin(30, sol=3000)) == [0] and not f['tx'], ('solen væk: stop', o)

    # --- 3. tavs, og bilen holder selv op: husets forbrug viser, at den ikke trækker. Dens gamle tal må ikke blive til sol
    await ny('sol'); await trin(60, sol=9000)
    o = await trin(60, melder=False, bil_a=0, sol=3000)
    assert o and o[-1] == 0, ('bilen trækker ikke, og solen er væk: stop – ikke videre på det gamle tal', o)

    # … også når solen er præcis så lav, at det gamle tal (6900 W) ville give den samme ordre som før
    await ny('sol'); await trin(60, sol=9000)
    o = await trin(60, melder=False, bil_a=0, sol=HUS)
    assert o == [0], ('kun strøm til huset: stop, også uden melding', o)

    # --- 2b. en genforbindelse skriver tallet fra før ordren igen (set live 18/12 og 20/12) og melder så ikke mere: det er ikke en måling.
    # (kun opad: er det gamle tal over den nye grænse, ligner det en lader, der ikke adlyder, og så skal vagten stoppe den)
    for straks in (True, False):  # med og uden "utilgængelig" imellem
        s = await ny('sol'); await trin(60, sol=7000)
        assert f['lim'] == 7 and s.bil_tager == (690, 3), (f, s.bil_tager)
        f.update(sol=9000, melder=False)
        while s.sendt != 10:
            await trin()
        await trin(7)  # 70 s efter ordren: bilen har fulgt med, tallet er det gamle
        gammelt = hass.states.get('sensor.lader_w'); assert gammelt.state == '4830', gammelt
        if straks:
            S('sensor.lader_w', 'unavailable')
        S('sensor.lader_w', gammelt.state, dict(gammelt.attributes))
        assert (o := await trin(60)) == [] and s.bil_tager == (690, 3), ('det gamle tal igen', straks, o, s.bil_tager)

    # --- 2c. tavs, og solen falder, så den nye grænse er under det sidste tal: det kan ikke afvises, at laderen trækker for meget. Vagten sender grænsen igen og stopper
    # (som før), uden fejlbesked, og der prøves igen efter en halv time
    s = await ny('sol'); await trin(60, sol=9000)
    o = await trin(60, sol=7000, melder=False)
    assert o == [7, 7, 0] and s.pause_grund == 'effekten mangler' and not problem('lader_over_graense'), ('tavs under det sidste tal', o, s.pause_grund)

    # --- 3b. en bil, der højst tager 10 A: tallet rører sig ikke, når ordren går op. Falder solen, følger ordren med alligevel
    await ny('sol', bil_a=10); await trin(60, sol=9000); await trin(60, sol=11000)
    assert f['lim'] > 10 and f['w'] == 6900, f
    for sol, a in ((8500, 10), (7000, 7)):
        await trin(60, sol=sol); assert f['lim'] <= a + 2 and await trin(30) == [], ('bilens egen grænse: ro', sol, f['lim'])
        assert f['w'] <= sol - HUS, ('bilens egen grænse: intet købt', sol, f)

    # --- 4. en bil på én fase: starten regner med tre faser, derefter med det målte. 2500 W / 230 V = 10 A, også uden melding
    await ny('sol', f=1); await trin(60, sol=6000)
    assert f['lim'] == 16, f
    assert (o := await trin(60, sol=4000)) == [10], ('én fase', o)
    assert (o := await trin(60, melder=False)) == [], o
    assert (o := await trin(120, sol=4700)) == [13], ('én fase uden melding', o)
    # … *Forventet ladeeffekt* (230 W pr. A) bruges ikke til solen (Fable-review/-audit 1.1.15): før den første melding regnes der med
    # opsætningens faser – for lidt sol til en enfaset bil et øjeblik, aldrig for meget til en trefaset
    s = await ny('sol', f=1, bil_w=230); await trin(1, sol=6000, melder=False)
    assert s._bil_sol(0.0, 3, 3, 230.0, 0.0, 90000.0) == (690 * s.sendt, 3), 'kun det målte i denne ladning'

    # … og ved 92 % i bilen, hvor det, den tager, ikke læres til næste ladning: det målte i denne ladning gælder (ikke opsætningens tre faser)
    S('sensor.bil_soc', 92)
    s = await ny('sol', {**OCPP, 'bil_soc': 'sensor.bil_soc', 'bil_kwh': 100}, f=1); await trin(60, sol=6000)
    assert f['lim'] == 16 and s.bil_tager == (230, 1), (f, s.bil_tager)
    assert (o := await trin(60, sol=4000)) == [10], ('én fase ved 92 %', o)
    assert (o := await trin(60, sol=4700)) == [13], ('én fase ved 92 %', o)
    # … glemmes, når stikket tages ud: den næste bil kan være en anden. Og kun OCPP regner sådan
    await trin(6, status='Available', tx=0); assert s.bil_tager is None
    s.d = {**s.d, 'slags': 'entiteter'}; s.sendt = 10; ur[0] += 300
    assert s._bil_sol(100.0, 3, 3, 230.0, 100.0, 9000.0) == (100.0, 3), 'andre ladere: laderens eget tal, som før'

    # --- 5. "Lad nu" → Solladning uden sol
    await ny('lad_nu'); await trin(1); assert f['lim'] == 16
    await til('sol')
    assert (o := await trin(1)) == [0], ('skiftet gælder straks', o)

    # --- 6. laderen melder aldrig, og bilen tager ikke imod (0 W): efter 100 s gælder de 0 W igen – pause som før
    s = await ny('sol'); await trin(25, sol=9000, bil_a=0)
    assert s.pause_grund == 'bilen tager ikke imod' and not f['tx'], (s.pause_grund, f)

    # --- 7. stikket tages ud midt i ladningen: transaktionen er slut, og laderen afviser 0 A på den. Ét forsøg, ingen falsk reparation
    s = await ny('lad_nu'); await trin(12); assert f['w'] == 16 * 690
    ordrer.clear(); f.update(tx=0, status='Available'); S('sensor.tx', 0)
    o = await trin(30)
    assert o == [0] and s.sendt == 0 and s.fejl == 0 and not problem('lader_svarer_ikke'), ('stop på en ladning, der er slut', o, s.sendt, s.fejl)
    # … stikket i igen, og laderen går selv i gang (den nye transaktion har ingen grænse): 0 A på den nye i samme trin, ikke først efter målingen
    await til('stop'); await trin(2); ordrer.clear()
    f.update(tx=90, tx_nr=90, lim=16, status='Charging'); S('sensor.tx', 90)
    await trin(1)
    assert ordrer == [(ur[0], 90, 0)] and not f['tx'], ('ny ladning uden om Wattlas: stoppet straks', ordrer)
    assert await trin(12) == [], 'kun én gang'
    # … afviser laderen, prøves der igen, til det lykkes
    f.update(tx=91, tx_nr=91, lim=16, status='Charging', afviser=True); S('sensor.tx', 91)
    await trin(2); assert f['tx'] == 91 and s.skylder_stop
    f['afviser'] = False; await trin(1); assert not f['tx'] and not s.skylder_stop, f
    # … HA viser et nummer, mens laderen ikke lader (Finishing): intet at stoppe
    f.update(status='Finishing'); verden(); S('sensor.tx', 77); assert await trin(6) == [], 'et gammelt nummer i HA er ikke en ny ladning'
    S('sensor.tx', 0)

    # --- 8. en ny transaktion midt i Wattlas' egen ladning (laderen genstartede): grænsen sendes igen på den nye
    s = await ny('lad_nu'); await tal('number.wattlas_lader_maks_a', 8); await trin(12); ordrer.clear()
    f.update(tx=95, tx_nr=95, lim=16); S('sensor.tx', 95)
    await trin(1)
    assert ordrer == [(ur[0], 95, 8)] and f['lim'] == 8, ('grænsen på den nye transaktion', ordrer)
    # … afviser laderen den, kører bilen ikke videre uden grænse: stop sendes, til det kommer igennem
    f.update(tx=96, tx_nr=96, lim=16, afviser=True); S('sensor.tx', 96); ordrer.clear()
    await trin(2); assert f['lim'] == 16 and s.sendt == 0 and s.skylder_stop, (ordrer, s.sendt)
    f['afviser'] = False; await trin(1)
    assert ordrer[-1][1:] == (96, 0) and not f['tx'], ('afvist grænse: stop', ordrer)
    await tal('number.wattlas_lader_maks_a', 16)

    # --- 9. et stop, der fejler, mens ladningen stadig er i gang – eller lige efter en genforbindelse – er ikke udført
    o = M.Ocpp(hass, OCPP)
    for status, tx, alder, fejler in (('Charging', 0, 60, True), ('SuspendedEVSE', 0, 60, True), ('Finishing', 50, 60, True), ('Available', 0, 5, True),
                                      ('Available', 0, 60, False), ('Finishing', 0, 60, False), ('unavailable', 0, 60, True)):
        S('sensor.lader_status', 'x'); S('sensor.lader_status', status); S('sensor.tx', tx); ur[0] += alder
        f.update(tx=0); o.tx = 50
        try:
            await o.stop(); fejlede = False
        except HomeAssistantError:
            fejlede = True
        assert fejlede is fejler and o.tx == 50, (status, tx, alder, fejlede)
    # … og kun en udtrykkelig afvisning tæller: svarer laderen slet ikke, er stoppet ikke udført
    S('sensor.lader_status', 'Finishing'); S('sensor.tx', 0); ur[0] += 60; f['tavs'] = True
    try:
        await o.stop(); raise AssertionError('intet svar er ikke et stop')
    except HomeAssistantError:
        f['tavs'] = False

    # --- 10. en lader med kun et strøm-tal kan glemme 0 A, når stikket tages ud: stop sendes igen, når det sættes i
    S('number.lader_a', 16)
    tal_kald = []

    async def saet_tal(c):
        tal_kald.append(c.data['value']); S('number.lader_a', c.data['value'])
    hass.services.async_register('number', 'set_value', indstillinger.omslut(hass, saet_tal))
    s = await ny('stop', {'slags': 'entiteter', 'effekt': 'sensor.lader_w', 'status': 'sensor.lader_status', 'strom': 'number.lader_a', 'faser': 3, 'inde': True})
    await trin(3); assert s.sendt == 0; tal_kald.clear()
    await trin(3, status='disconnected'); await trin(3, status='connected')
    assert tal_kald == [0], ('stop igen, én gang', tal_kald)
    # --- 11. (Fable-review 1.1.15 #1) bil med egen grænse 10 A og en lært *Forventet ladeeffekt* fra fuld strøm (6900 W / 16 A = 431 W pr. A):
    # sol til 10,9 A giver én start og ro – ikke start/stop hvert 5. minut
    s = await ny('sol', bil_a=10, bil_w=431)
    o = await trin(360, sol=9000)
    assert 0 not in o and len(o) <= 2, ('egen grænse + lært ladeeffekt: ro', o)
    # --- 12. (Fable-review 1.1.15 #2) bilen er 90 s om at begynde: ordren hæves ikke over solen, før laderen har set den trække
    s = await ny('sol', ramme=90)
    o = await trin(15, sol=9000)
    assert o and max(o) <= 10, ('langsom start: ingen hævning over solen', o)
    # --- 13. (Fable-audit 1.1.15 #3) et tal fra før bilen fulgte en sænkning, skrevet igen efter en genforbindelse: aldrig mere, end ordren kan give
    s = await ny('sol'); await trin(60, sol=10500); assert f['lim'] == 13, f
    await trin(1, sol=6500); assert f['lim'] == 7, f
    S('sensor.lader_w', 8950, {'unit_of_measurement': 'W'}); await trin(7, melder=False)
    S('sensor.lader_w', 'unavailable'); S('sensor.lader_w', 8950, {'unit_of_measurement': 'W'})
    o = await trin(6)
    assert s.bil_tager is None or s.bil_tager[0] <= 690, ('umuligt tal lært', s.bil_tager)
    assert all(a <= 8 for a in o), ('ingen hævning på et umuligt tal', o)
    # --- 14. (Fable-audit 1.1.15 #1) *Slip laderen*: et skyldt stop sendes ikke senere
    s = await ny('sol'); await trin(60, sol=9000)
    s.skylder_stop = True; await til('fra'); await trin(3)
    assert s.sendt is None and not s.skylder_stop, (s.sendt, s.skylder_stop)
    # --- 15. (Fable-audit 1.1.15 #4) Lad nu 16 A, sænket til 10 A, bilen følger – så skriver en genforbindelse det gamle tal (16 A) igen, og laderen tier.
    # Det er ikke bevis for, at den tager for meget: stop og prøv igen senere, ingen varig 'over grænsen'
    s = await ny('lad_nu'); await trin(60)
    await tal('number.wattlas_lader_maks_a', 10); await trin(12)
    assert f['lim'] == 10 and f['w'] == 6900, f
    f['melder'] = False; S('sensor.lader_w', 'unavailable'); S('sensor.lader_w', 11040, {'unit_of_measurement': 'W'})
    await trin(20)
    assert not problem('lader_over_graense') and s.pause_grund == 'effekten mangler', (s.pause_grund, problem('lader_over_graense'))
    await tal('number.wattlas_lader_maks_a', 16)
    # --- 16. (Fable-audit 1.1.15 #2) tavs OCPP-lader med 11 kW stående, bilen holder op: 'uden for målingen' og pause, men prøvens bevis bliver
    s = await ny('lad_nu', som_ha=True); await trin(60)
    await trin(15, melder=False, bil_a=0)
    assert problem('lader_udenfor') and s.pause_grund == 'uden for målingen', (s.pause_grund, s.udenfor)
    assert s.d.get('inde') is True, ('beviset slettet på et gammelt tal', s.d)
    # … melder laderen derimod sit tal igen, mens uret går, og huset viser det ikke, slettes beviset som før
    s = await ny('lad_nu', som_ha=True); await trin(60)
    f['bil_a'] = 0; S('sensor.emhass_m_load_w_totalpower', 1500)
    for _ in range(9):
        S('sensor.lader_w', 'unavailable'); S('sensor.lader_w', 11040, {'unit_of_measurement': 'W'}); await trin(1, melder=False)
    assert s.d.get('inde') is False, ('laderen melder og ses stadig ikke i huset: beviset gælder ikke', s.d)
    await tal('number.wattlas_lader_maks_a', 16)
    # --- 17. (Fable-review 1.1.15 #3) laderen afviser 0 A, status 'Available' i over 15 s og intet nummer – men effekten har ændret sig efter status: bilen lader
    o = M.Ocpp(hass, OCPP)
    S('sensor.lader_status', 'x'); S('sensor.lader_status', 'Available'); S('sensor.tx', 0); ur[0] += 60
    S('sensor.lader_w', 10300, {'unit_of_measurement': 'W'}); f.update(tx=0); o.tx = 50
    try:
        await o.stop(); raise AssertionError('stoppet slugt, mens bilen lader')
    except HomeAssistantError:
        pass
    # --- 18. (Fable-review 1.1.15 #5) en ny transaktion glemmer, hvad bilen tog (måske en anden bil eller andre faser)
    s = await ny('sol'); await trin(60, sol=9000); assert s.bil_tager, s.bil_tager
    f.update(tx=97, tx_nr=97); S('sensor.tx', 97); await trin(1)
    assert s.bil_tager is None, s.bil_tager
    # … og uden status-entitet er et nummer ved start ikke en ny ladning: ingen 0 A hvert 10. sekund og ingen falsk 'svarer ikke'
    s = await ny('stop', {k: v for k, v in OCPP.items() if k != 'status'}); await trin(3); ordrer.clear()
    S('sensor.tx', 77); await trin(12)
    assert len(ordrer) <= 1 and not problem('lader_svarer_ikke'), ('gammelt nummer uden status', ordrer)
    # --- 19. bilens ladeeffekt (W pr. A) læres ikke af en melding midt i, at bilen kommer op i strøm (kun til ladetid og plan)
    for fase in (0, 10, 20, 30, 40):
        await ny('lad_nu', ramme=30); f['meldt'] = ur[0] - fase
        for n in range(1, 13):  # hvert trin, også lige efter meldingen midt i stigningen (det højeste vinder ellers bagefter)
            await trin(1)
            laert = float(hass.states.get('number.wattlas_lader_bil_w_pr_a').state)
            assert laert == 0 or abs(laert - 690) <= 10, ('lært midt i opstarten', fase, n, laert)
    print('Solladning uden svingninger, når laderen melder sent eller slet ikke – og stikket ud og i på OCPP: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
