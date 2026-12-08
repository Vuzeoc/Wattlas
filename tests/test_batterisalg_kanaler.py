# 1.1.5: salg fra batteriet på SolaX (Enabled Battery Control), Sofar (Passive, batteriet låst), Solis (Battery Charge, negativ effekt) og
# Huawei/EMMA (tvungen afladning) – eksperimentel, standard fra. Samme mønster som Growatt (test_batterisalg_growatt): valget er kanalens eget
# (select.wattlas_<k>_salg, mellemled.WORK_MODE), og kanalens styring er den eneste, der skriver til inverteren. Reguleringens runde (reguler.koer)
# kører mod de falske invertere (tests/falsk_salg.py) med kanalens rigtige styring (løberen). Samme vagter som Deye: programmerne før valget,
# brugerens valg husket, nødstoppets plan med kanalens stop, bekræftelse på målt eksport (accepteret ≠ udført), straks ud, skygge = ingen kald,
# begge tolkninger af effekten (afladning og eksport), nødstoppets "slip" stopper salget, og Wattlas' tilbagelevering stopper det.
# Kør: python tests/test_batterisalg_kanaler.py [solax|sofar|solis|huawei|huawei_emma]
import asyncio
import sys
from datetime import timedelta

from falsk_salg import K, koer, ny, program
from custom_components.wattlas import batterisalg as BS, kanalstyring as KS, mellemled as M, reguler as RG
from custom_components.wattlas import indstilling
from custom_components.wattlas.hjaelpere import KANAL_HJAELPERE
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.template import Template

KANALER = sys.argv[1:] or ['solax', 'sofar', 'solis', 'huawei', 'huawei_emma']
STD_W = 17000


def v_(V, p_batt=3000, p_net=-2800, maal=30, **k):
    per = RG.periode(V.nu.hour)
    return {'drift_ok': True, 'selected': {'mode': 'Frisk', 'valid': True, 'row': [0, p_batt, p_net, maal], 'age': 60}, 'periode': per, 'soc': V.f['soc'],
            'p_batt': p_batt, 'p_net': p_net, 'maal': maal, 'ts': 'ingen', 'ts_soc': 80, 'storm': {'paa': False, 'r': 0, 'lad': False},
            'elbil': False, 'fuld_aktiv': False, 'fuld_hvile': False, 'fuld_kraevet': False, 'netladning': False, 'ladeamp': 0, **k}


async def ny_salg(kanal, **f):
    hass, V = await ny(kanal, **f)
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('binary_sensor.wattlas_solsalg_stoppet', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('sensor.emhass_ui_salgspris', 1.5), ('number.wattlas_reserve', 15), ('number.wattlas_maks_eksport_w', 10000),
                 ('sensor.emhass_ui_afladegraense_w', STD_W), (BS.INDSTILLING, 'on'), (BS.AKTIV, 'off'), (BS.BRUGERENS, 'unknown'),
                 ('switch.wattlas_netladning', 'off'), ('switch.wattlas_solsalg', 'on'), ('switch.emhass_plan_gyldig', 'on'),
                 ('number.emhass_plan_batteri_w', 0), ('number.emhass_plan_net_w', 0), ('number.emhass_plan_soc', 0)):
        V.S(e, x)
    for i in range(1, 7):
        V.S(f'switch.emhass_netladning_p{i}', 'off')
        V.S(f'number.wattlas_program_{i}_soc', 15, {'min': 0, 'max': 100, 'step': 1})
        V.S(f'number.wattlas_program_{i}_power', STD_W, {'min': 0, 'max': 50000, 'step': 10})
    program(V, soc=15, power=STD_W, net=False)
    for i in (1, 2, 3):
        V.S(f'sensor.emhass_m_grid_current_v_l{i}', 230); V.S(f'sensor.emhass_m_external_ct_w_l{i}', 300)
    V.f['soc'] = 60.0
    V.fysik()
    V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    V.log.clear()
    return hass, V


async def runde(hass, V, v=None, s=30, **k):
    await RG.koer(hass, v if v is not None else v_(V, **k))
    await hass.async_block_till_done()
    await koer(hass, V)  # (kanalens minut – Huaweis netladning/salg kører ellers kun hvert 5. min og ved skift)
    V.fysik()
    V.frem(s)


def inverter(V, fra=0):
    return [(n, x) for s, n, x in V.log[fra:] if s not in ('gem', 'w')]


def w(V, fra=0):
    return [(n, x) for s, n, x in V.log[fra:] if s == 'w' and n.startswith('wattlas_')]


def issue(hass, n):
    return ir.async_get(hass).async_get_issue('wattlas', n) is not None


def stop_i(kald, a):
    return any(a.stop in ((c[2] or {}).get('entity_id'), f'{c[0]}.{c[1]}') for c in kald)


async def afspil(hass, kald):
    """Stubbens afspilning af "slip" (som __init__._afspil: "hvis" regnes, ellers sendes kaldet)."""
    for dom, tj, data, *hvis in kald:
        if hvis and not Template(hvis[0], hass).async_render():
            continue
        await hass.services.async_call(dom, tj, {k: Template(x, hass).async_render() if isinstance(x, str) and '{{' in x else x
                                                 for k, x in data.items()}, blocking=True)
    await hass.async_block_till_done()


def ordre(V):
    """Det kanalen har sendt til salget (pr. mærke) – til at se, at effekten er batteriets afladning."""
    p, r = V.p, V.reg
    if V.kanal == 'solax':
        return r[f'select.{p}_remotecontrol_power_control_mode_1'], r[f'number.{p}_remotecontrol_active_power_mode_1']
    if V.kanal == 'sofar':
        return r[f'select.{p}_energy_storage_mode'], r[f'number.{p}_passive_minimum_battery_power'], r[f'number.{p}_passive_maximum_battery_power']
    if V.kanal == 'solis':
        return (r[f'select.{p}_dispatch_control_mode'], r[f'number.{p}_dispatch_power'], r[f'number.{p}_dispatch_soc_minimum'],
                r[f'select.{p}_dispatch_grid_charging'])
    return [(s, d.get('power'), d.get('duration')) for s, n, d in V.log if n == 'huawei_solar' and s != 'stop_forcible_charge'][-1:]


FORVENTET = {'solax': ('Enabled Battery Control', -3000.0), 'sofar': ('Passive Mode', -3000.0, -3000.0),
             'solis': ('Battery Charge', -3000.0, 30.0, 'Disallow'), 'huawei': [('forcible_discharge', 3000, 10)]}


async def kanal_proeve(kanal):
    k = K[kanal]
    WM = f'select.wattlas_{k}_salg'
    a = M.work_mode({'kanal': kanal, 'prefix': 'p1'})
    assert a.entitet == WM and (a.salg, a.standard) == ('Sælg', 'Normal') and a.stop, a
    A = M.work_mode({'kanal': kanal, 'prefix': (await ny(kanal))[1].p})
    # ---- ind: programmerne før valget, brugerens valg husket, nødstoppets plan med kanalens stop, så sælger inverteren (målt) ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V)
    ww = w(V)
    i_valg = ww.index((f'wattlas_{k}_salg', 'Sælg'))
    per = RG.periode((V.nu - timedelta(seconds=30)).hour)
    # (planens eksport 2800 + huset 500 = 3300, højst planens afladning 3000 W – effekten er batteriets afladning)
    assert ww.index((f'wattlas_program_{per}_power', 3000)) < i_valg, ('programmerne før valget', ww)
    assert ww.index(('wattlas_batterisalg_brugerens', 'Normal')) < i_valg, 'brugerens valg husket før'
    assert stop_i(hass.data['wattlas_noedstop'].plan['slip'], A), ('nødstoppets slip stopper salget', hass.data['wattlas_noedstop'].plan['slip'])
    assert V.saelger() and V.net < -1500, (kanal, 'sælger', V.ordre, V.net)
    assert ordre(V) == FORVENTET.get(kanal, FORVENTET['huawei']), (kanal, 'ordren', ordre(V))
    assert abs(-V.net - 2500) < BS.MARGEN_W, ('eksporten = afladningen − huset', V.net)
    await runde(hass, V)
    assert BS._d(hass).get('bekraeftet') and V.st(BS.AKTIV) == 'on', 'bekræftet på målt eksport'
    if kanal.startswith('huawei'):
        assert V.st('number.min_luna_maximum_discharging_power') == '3000.0', ('afladeeffekten følger salget', V.reg)
    if kanal == 'solax':  # SolaX holder hver kommando i Remotecontrol Duration: under salg 20 s (din egen var 600 s)
        assert V.reg[f'number.{V.p}_remotecontrol_duration_mode_1_8'] == 20, V.reg
    # ---- ud: planen sælger ikke mere → valget først, så stopper kanalen; bekræftet på målt effekt ----
    n = len(V.log)
    await runde(hass, V, p_batt=500, p_net=0)
    assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal'), ('valget først', w(V, n))
    assert not V.saelger(), ('kanalen har stoppet (valget er en udløser)', V.ordre, V.net)
    await runde(hass, V, p_batt=500, p_net=0)
    assert V.st(BS.AKTIV) == 'off' and V.st(BS.BRUGERENS) == '', 'ude og givet tilbage'
    # ---- den anden tolkning: inverteren læser effekten som EKSPORT (huset kommer oveni) – salget lykkes, eksporten holdes under loftet ----
    hass, V = await ny_salg(kanal, som_eksport=True)
    V.S('number.wattlas_maks_eksport_w', 3000)
    for _ in range(4):
        await runde(hass, V)
    assert BS._d(hass).get('bekraeftet') and V.saelger() and -V.net <= 3000 + BS.MARGEN_W, ('som eksport: bekræftet, under loftet', V.net, V.ordre)
    # ---- skygge: planen sælger, men intet skrives til inverteren ----
    hass, V = await ny_salg(kanal)
    V.S('switch.wattlas_skygge', 'on'); V.S('switch.emhass_har_overtaget', 'off')
    await koer(hass, V)
    V.log.clear()  # (Sofar/Huawei: Wattlas' egen overtagelse gives tilbage – det er ikke salget)
    for _ in range(4):
        await runde(hass, V)
    assert inverter(V) == [] and V.st(WM) == 'Normal', ('skygge: ingen kald', V.log)
    V.S(BS.AKTIV, 'on'); V.S(WM, 'Sælg')  # valget (og flaget) sat i hånden sælger ikke, når Wattlas ikke styrer
    await koer(hass, V, 30)
    assert inverter(V) == [], ('skygge: kanalen sælger ikke', V.log)
    # … og med Wattlas styrende sælger et valg uden batterisalgets flag heller ikke
    hass, V = await ny_salg(kanal)
    V.S(WM, 'Sælg')
    await koer(hass, V, 30)
    assert not V.saelger(), ('valget alene sælger ikke', V.ordre)
    # ---- accepteret ≠ udført: inverteren tager imod, men sælger ikke → ud, reparation ----
    hass, V = await ny_salg(kanal, doev=True)
    for _ in range(5):
        await runde(hass, V)
    assert V.st(WM) == 'Normal' and V.st(BS.AKTIV) == 'off' and issue(hass, BS.IND), ('intet salg målt → ud + reparation', V.st(WM), V.st(BS.AKTIV))
    # ---- straks ud: negativ salgspris, solsalg stoppet ----
    for navn, st in (('pris', {'sensor.emhass_ui_salgspris': -0.1}), ('solsalg', {'binary_sensor.wattlas_solsalg_stoppet': 'on'})):
        hass, V = await ny_salg(kanal)
        await runde(hass, V); await runde(hass, V)
        assert V.saelger(), navn
        for e, x in st.items():
            V.S(e, x)
        n = len(V.log)
        await runde(hass, V)
        assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal') and not V.saelger(), (navn, 'straks ud', w(V, n), V.ordre)
    # ---- eksportloftet sænket under salget – skruet ned, ikke stoppet ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V); await runde(hass, V)
    V.S('number.wattlas_maks_eksport_w', 1000)
    for _ in range(3):
        await runde(hass, V)
    assert V.saelger() and V.st(WM) == 'Sælg' and -V.net <= 1000, ('loft: skruet ned, ikke stoppet', V.net, V.ordre)
    # ---- nødstoppets plan uden kanalens stop: intet salg (batterisalg._plan_ok) ----
    hass, V = await ny_salg(kanal)
    ns = hass.data['wattlas_noedstop']

    async def gem_uden(plan):
        ns.plan = {**plan, 'slip': [c for c in plan.get('slip') or [] if not stop_i([c], A)]}
    ns.gem = gem_uden
    await gem_uden(ns.plan)  # (Sofar: "slip" har stoppet allerede fra overtagelsen – planen ændres ikke af salget)
    for _ in range(3):
        await runde(hass, V)
    assert (f'wattlas_{k}_salg', 'Sælg') not in w(V) and not V.saelger() and issue(hass, BS.IND), ('plan uden stop: intet salg', w(V))
    # ---- nødstop: integrationen død midt i salget – stubbens "slip" (fra den gemte plan) stopper inverteren; også et salg med hele
    # afladeeffekten (Sofar: det mindste tal står så allerede på −aflad) ----
    for kw in ({}, {'p_batt': 6000, 'p_net': -5500}):
        hass, V = await ny_salg(kanal)
        await runde(hass, V, **kw); await runde(hass, V, **kw)
        assert V.saelger(), kw
        indstilling.kanal_mappe = lambda h: None  # (resten er død: kanalens styring kører ikke mere – kun stubben)
        for e in [x.entity_id for x in KANAL_HJAELPERE[kanal]] + [BS.AKTIV, WM]:
            hass.states.async_remove(e)  # (resten er død: Wattlas' egne entiteter er væk)
        await afspil(hass, hass.data['wattlas_noedstop'].plan['slip'])
        V.fysik()
        assert not V.saelger(), ('nødstop: slip stopper salget', kw, V.ordre, V.net)
    # ---- stubbens slip har stoppet, så snart salget kan være sat – ingen stop uden salg ----
    hass, V = await ny_salg(kanal)
    for h in KANAL_HJAELPERE[kanal]:  # (kanalens egne flag fra: Sofars "fri" står ellers i slip, så længe Wattlas har sendt egne Passive-tal)
        if h.domaene == 'switch':
            V.S(h.entity_id, 'off')
    assert not stop_i(KS.kanal(hass).slip()[0], A), 'intet salg: intet stop'
    V.S(BS.AKTIV, 'on')
    assert stop_i(KS.kanal(hass).slip()[0], A), ('AKTIV: slip stopper salget', KS.kanal(hass).slip()[0])
    # ---- tilbagelevering: Wattlas slipper inverteren (har overtaget fra) midt i et salg – kanalen sælger ikke mere ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V); await runde(hass, V)
    assert V.saelger()
    V.S('switch.emhass_har_overtaget', 'off')
    await hass.async_block_till_done()  # (kanalens styring udløses af "har overtaget" – ikke først næste minut)
    V.fysik()
    assert not V.saelger(), ('tilbagelevering: intet salg', V.ordre, V.net)
    # ---- kanalen selv: ved programmets mål sælges der ikke (også hvis valget står på "Sælg") ----
    hass, V = await ny_salg(kanal)
    program(V, soc=60, power=2500)
    V.S(BS.AKTIV, 'on'); V.S(WM, 'Sælg')
    await koer(hass, V, 30)
    o = V.ordre  # (ingen ordre om afladning – også hvor inverterens egen SOC-bund ville stoppe den: Solis)
    assert not V.saelger() and not (o and (o[0] == 'aflad' or (o[0] == 'klem' and o[1][1] < 0))), ('ved målet: intet salg', o)
    assert not any(x[0] == 'forcible_discharge' for x in V.log), ('ved målet: ingen tvungen afladning', V.log)
    program(V, soc=40)
    await koer(hass, V, 30)
    assert V.saelger(), ('over målet: salg', V.ordre)
    # ---- netladningens "fra" (batterisalget slår den fra hver runde) stopper ikke salget ----
    await KS.kanal(hass).stop_nu()
    await hass.async_block_till_done()
    V.fysik()
    assert V.saelger(), ('stop_nu: salget kører videre', V.ordre)
    # ---- Huawei: et stop, der fejler, prøves igen (flaget står, til stoppet er gået igennem) ----
    if kanal.startswith('huawei'):
        hass, V = await ny_salg(kanal)
        await runde(hass, V); await runde(hass, V)
        assert V.saelger() and V.st('switch.wattlas_huawei_tvangsafladning') == 'on'
        V.f['stop_fejler'] = True
        await runde(hass, V, p_batt=500, p_net=0)
        assert V.st('switch.wattlas_huawei_tvangsafladning') == 'on', 'stoppet fejlede: flaget står'
        V.f['stop_fejler'] = False
        await koer(hass, V, 30)
        assert not V.saelger() and V.st('switch.wattlas_huawei_tvangsafladning') == 'off', ('stoppet prøvet igen', V.ordre)
    # ---- SolaX uden Remotecontrol Duration (ældre solax_modbus): intet salg – kommandoens varighed i inverteren kendes ikke ----
    if kanal == 'solax':
        hass, V = await ny_salg(kanal)
        hass.states.async_remove(f'number.{V.p}_remotecontrol_duration_mode_1_8')
        for _ in range(2):
            await runde(hass, V)
        assert not V.saelger() and V.reg[f'select.{V.p}_remotecontrol_power_control_mode_1'] != 'Enabled Battery Control', ('uden varighed: intet salg', V.ordre)
    # ---- genstart midt i salget: ud før noget andet ----
    hass, V = await ny_salg(kanal)
    await runde(hass, V); await runde(hass, V)
    BS._d(hass)['genstart'] = True
    n = len(V.log)
    await runde(hass, V)
    assert w(V, n)[0] == (f'wattlas_{k}_salg', 'Normal') and not V.saelger(), ('genstart: ud først', w(V, n))
    print(f'Batterisalg {kanal}: ind, ud, begge tolkninger, skygge, accepteret ≠ udført, straks ud, nødstoppets plan og slip, '
          f'tilbagelevering, genstart: OK')


async def stub_gemmer_faerdigt():
    """Fundet i VM (Sofar): kanalens styring (mode restart) blev afbrudt midt i stubbens gem – planen stod i hukommelsen, men aldrig på disken,
    og næste gem så ingen forskel. Gemningen skal gøres færdig, også når kalderen afbrydes."""
    from custom_components.wattlas import Noedstop
    from tvillingtest import ny_hass
    hass = await ny_hass()
    gemt, slip = [], asyncio.Event()

    class Lager:
        async def async_save(self, plan):
            await slip.wait()
            gemt.append(plan)
    ns = Noedstop(hass, Lager(), {})
    t = asyncio.ensure_future(ns.gem({'slip': ['stop']}))
    await asyncio.sleep(0)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    slip.set()
    for _ in range(5):
        await asyncio.sleep(0)
    assert gemt == [{'slip': ['stop']}] and ns.plan == {'slip': ['stop']}, ('afbrudt gem: planen alligevel på disken', gemt)
    print('Stubbens gem gøres færdig, også når kanalens styring afbrydes: OK')


async def main():
    await stub_gemmer_faerdigt()
    # SPF (off-grid), Sonnen (ingen nedtælling, eksport ikke bekræftet) og Deye parallel kan ikke sælge fra batteriet: ingen salgsvalg, indstillingen virker ikke
    for k in ('spf', 'sonnen', 'deye_parallel'):  # (Deye parallel: slavens Work Mode ikke bekræftet – docs)
        assert M.work_mode({'kanal': k}) is None, k
    for kanal in KANALER:
        await kanal_proeve(kanal)
    print('Batterisalg SolaX/Sofar/Solis/Huawei: alt OK')

asyncio.run(main())
