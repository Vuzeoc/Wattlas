# 1.1.3: styrekanalen Growatt SPH (enfaset GEN3 via solax_modbus, eksperimentel) – kæden mod en falsk SPH (tests/falsk_growatt.py):
# lad/gem/fri/slip med korte tidsvinduer (SPH har ingen nedtælling), vinduet over midnat, skrivninger kun ved forskel og højst 40 pr. døgn
# (flash), dine egne værdier tilbage, nødstoppets "slip", inverterens ur, enfaset fasegrænse, målekildens værste fase og kommando-tjekket.
# Designnote: wattlas-src/port/KANAL_GROWATT_SPH.md. Kør: python tests/test_sph.py
import asyncio
from datetime import timedelta

from falsk_growatt import PN, SPH_P, koer, ny, program
from custom_components.wattlas import kanalstyring as KS, maalekilde as MK, styrekanal as SK
from custom_components.wattlas.strompris import Laeser
from homeassistant.helpers.template import Template

P = SPH_P
BF, GF, AC = 'battery_first_time_1', 'grid_first_time_1', 'battery_first_charge_from_grid'


def skriv(V, fra=0):
    return [(n, v) for s, n, v in V.log[fra:] if s not in ('gem', 'w')]


async def lad_klar(netlad=False, overtag=True, **f):
    hass, V = await ny('growatt_sph', **f)
    # dine egne værdier (huskes ved overtagelsen og gives tilbage)
    V.reg.update(battery_first_charge_rate=70.0, battery_first_maximum_soc=95.0, grid_first_discharge_rate=50.0, grid_first_battery_minimum_soc=20.0)
    V.reg[AC] = 'Enabled'
    V.vis(); V.fysik()
    program(V, soc=80, power=17000, net=True)  # (afladning tilladt: uden netladning kører inverteren selv – fri)
    V.S('number.wattlas_sph_netladestroem', 48.0)  # 48 A × 50 V = 2400 W = 40 % af 6000 W (rundet ned til hele 10 %)
    if netlad:  # (netladningen bestilt, før Wattlas overtager: den første kørsel lader – loggen viser hele overtagelsen)
        V.S('switch.wattlas_sph_netladning', 'on')
    if overtag:
        V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    if not netlad:
        V.log.clear()
    return hass, V


async def kaede():
    hass, V = await lad_klar(netlad=True)
    V.frem(60)
    w = skriv(V)
    assert V.st('switch.wattlas_sph_styret') == 'on', 'overtaget'
    assert [float(V.st(f'number.wattlas_sph_egen_{k}')) for k in ('bf_rate', 'bf_soc', 'gf_rate', 'gf_soc', 'ac')] == [70, 95, 50, 20, 1], 'dine egne husket'
    navne = [n for n, _ in w]
    assert navne.index('battery_first_charge_rate') < navne.index(BF) and navne.index('battery_first_maximum_soc') < navne.index(BF), \
        ('raten og stop-SOC før vinduet slås til', w)
    assert ('battery_first_charge_rate', 40) in w and ('battery_first_maximum_soc', 80) in w and w[-1] == (BF, 'Enabled'), w
    assert ('battery_first_time_1_begin', '21:30:00') in w and ('battery_first_time_1_end', '23:30:00') in w, ('kort vindue: nu − 5 min → +90 min', w)
    assert AC not in navne, 'AC charge stod allerede på Enabled – skrives ikke'
    assert V.tilstand() == 'battery' and V.batt == 0.4 * PN, ('lader 40 % fra nettet', V.batt)
    # intet ændret → intet skrives (flash)
    n = len(V.log)
    for _ in range(5):
        await koer(hass, V, 60)
    assert skriv(V, n) == [], skriv(V, n)
    # vinduet fornyes, når der er under 30 min tilbage – kun sluttiden
    V.nu = V.nu.replace(hour=23, minute=1)
    n = len(V.log)
    await koer(hass, V, 30)
    assert skriv(V, n) == [('battery_first_time_1_end', '23:59:00')], ('fornyet (højst 23:59)', skriv(V, n))
    # over midnat: gårsdagens vindue dækker ikke nu → slås fra, laves forfra og til igen (aldrig et øjeblik over hele døgnet)
    V.nu = V.nu.replace(hour=0, minute=1) + timedelta(days=1)
    V.fysik()
    assert V.tilstand() == 'load', 'det gamle vindue er udløbet af sig selv'
    n = len(V.log)
    await koer(hass, V, 30)
    assert skriv(V, n) == [(BF, 'Disabled'), ('battery_first_time_1_begin', '00:00:00'), ('battery_first_time_1_end', '01:31:00'), (BF, 'Enabled')], \
        skriv(V, n)
    # raten: ned med det samme, op højst hvert 10. min
    V.S('number.wattlas_sph_netladestroem', 24.0)  # 1200 W = 20 %
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [('battery_first_charge_rate', 20)], ('ned: straks', skriv(V, n))
    V.S('number.wattlas_sph_netladestroem', 72.0)  # 3600 W = 60 %
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [], ('op: først efter 3 min', skriv(V, n))
    V.frem(180)
    await koer(hass, V, 60)
    assert skriv(V, n) == [('battery_first_charge_rate', 60)], skriv(V, n)
    # enfaset: husets forbrug stiger under ladningen – raten ned til pladsen på én fase med det samme (25 A × 230 V − 5000 W) × 0,9 ÷ 50 V = 13 A
    V.f['hus'] = 5000; V.fysik()
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [('battery_first_charge_rate', 10)], ('pladsen på én fase', skriv(V, n))
    V.f['hus'] = 500; V.fysik()
    # netladningen fra: ladning fra nettet stoppes med det samme i kontaktens kald (styringen afbrydes ikke af en hængende kørsel)
    k = KS.kanal(hass)
    n = len(V.log)
    await k.stop_nu()  # (selve stoppet – uden at styringen kører)
    assert skriv(V, n) == [(AC, 'Disabled')], skriv(V, n)
    V.reg[AC] = 'Enabled'; V.vis()
    n = len(V.log)
    await k.saet_netladning(False)
    assert skriv(V, n)[0] == (AC, 'Disabled'), skriv(V, n)
    await hass.async_block_till_done()
    assert V.tilstand() in ('battery', 'load') and V.batt <= 0.0 + 1, ('ingen ladning fra nettet', V.batt)
    # gem: Battery First uden AC charge (aflader ikke); skift mellem gem og fri højst hvert 10. min
    program(V, soc=80, power=0, net=False)
    await koer(hass, V, 60)
    assert V.reg[BF] == 'Enabled' and V.reg[AC] == 'Disabled' and V.tilstand() == 'battery', 'gem'
    program(V, soc=10, power=17000)  # (planen må aflade: fri – vinduet har stået i over 10 min)
    V.frem(600)
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [(BF, 'Disabled')] and V.tilstand() == 'load', skriv(V, n)
    program(V, soc=80, power=0)  # (tilbage til gem: først 10 min efter sidste skift – sol og sky skifter ofte)
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [], skriv(V, n)
    V.frem(600)
    await koer(hass, V, 60)
    assert skriv(V, n)[-1] == (BF, 'Enabled'), skriv(V, n)
    # slip: Wattlas styrer ikke længere – vinduerne fra og dine egne værdier tilbage, så slukkes flaget
    V.S('switch.emhass_styring_aktiv', 'off')
    n = len(V.log)
    await koer(hass, V, 60)
    assert {('battery_first_charge_rate', 70.0), ('battery_first_maximum_soc', 95.0), (AC, 'Enabled')} <= set(skriv(V, n)), skriv(V, n)
    assert V.st('switch.wattlas_sph_styret') == 'off' and V.reg[BF] == V.reg[GF] == 'Disabled', 'givet tilbage'
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [], 'Wattlas styrer ikke: intet skrives'
    print('SPH lad/gem/fri/slip, kort vindue, fornyelse, midnat, rater, stop: OK')


async def ekstra():
    # et gammelt vindue over hele døgnet (fx dit eget, slået fra) bruges aldrig: det laves forfra (højst +90 min)
    hass, V = await lad_klar()
    for x, v in (('begin', '00:00:00'), ('end', '23:59:00')):
        V.reg[f'battery_first_time_1_{x}'] = v
    V.vis()
    V.S('switch.wattlas_sph_netladning', 'on')
    await hass.async_block_till_done()
    assert V.reg['battery_first_time_1_end'] == '23:30:00', ('ikke hele døgnet', V.reg)
    await hass.async_stop(force=True)
    # et register, der ikke tager imod: flaget står (ikke givet tilbage), og der prøves igen
    hass, V = await lad_klar()
    V.S('switch.wattlas_sph_netladning', 'on'); await hass.async_block_till_done()
    assert V.reg['battery_first_maximum_soc'] == 80
    V.f['afvis'] = {'battery_first_maximum_soc'}
    V.S('switch.emhass_styring_aktiv', 'off')
    await koer(hass, V, 60)
    assert V.st('switch.wattlas_sph_styret') == 'on', 'ikke givet tilbage: flaget står'
    V.f['afvis'] = set()
    await koer(hass, V, 60)
    assert V.st('switch.wattlas_sph_styret') == 'off' and V.reg['battery_first_maximum_soc'] == 95
    await hass.async_stop(force=True)
    # fra lad direkte til gem (programmet uden netladning): ladning fra nettet slås fra, før vinduet bruges til at holde batteriet
    hass, V = await lad_klar()
    V.S('switch.wattlas_sph_netladning', 'on'); await hass.async_block_till_done()
    assert V.reg[AC] == 'Enabled' and V.reg[BF] == 'Enabled'
    program(V, power=0, net=False)
    await koer(hass, V, 60)
    assert V.reg[AC] == 'Disabled' and V.reg[BF] == 'Enabled' and V.batt <= 0, ('gem: ingen ladning fra nettet', V.reg[AC], V.batt)
    await hass.async_stop(force=True)
    # VM 7/12: lige efter en genstart (inverterens entiteter har ny last_changed) holdes batteriet straks – skift-ventetiden er Wattlas' egne skift
    hass, V = await lad_klar(overtag=False)
    program(V, soc=80, power=0, net=False)
    V.S(f'select.{P}_{BF}', 'Disabled', {'options': ['Disabled', 'Enabled']})  # (som efter en genstart: tilstanden er lige meldt)
    V.S('switch.emhass_har_overtaget', 'on')
    await hass.async_block_till_done()
    assert V.reg[BF] == 'Enabled' and V.reg[AC] == 'Disabled', ('gem straks efter start', V.reg[BF])
    await hass.async_stop(force=True)
    print('SPH gammelt døgnvindue, register der ikke tager imod, lad → gem, gem straks efter start: OK')


async def skygge_og_budget():
    # skygge (overtaget fra): intet skrives til inverteren, heller ikke med netladning og salg bestilt
    hass, V = await lad_klar(overtag=False)
    V.S('switch.wattlas_skygge', 'on')
    V.S('switch.wattlas_sph_netladning', 'on'); V.S('switch.wattlas_batterisalg_aktiv', 'on'); V.S('select.wattlas_sph_salg', 'Sælg')
    for _ in range(3):
        await koer(hass, V, 60)
    assert skriv(V) == [] and V.st('switch.wattlas_sph_styret') == 'off', ('skygge: ingen kald', V.log)
    # døgnets skrivninger brugt: intet startes eller fornyes – et stop skrives altid
    hass, V = await lad_klar()
    V.S('switch.wattlas_sph_netladning', 'on')
    await koer(hass, V, 60)
    assert V.reg[BF] == 'Enabled'
    V.S('number.wattlas_sph_skrivninger', 40.0)
    n = len(V.log)
    await koer(hass, V, 60)
    assert skriv(V, n) == [(BF, 'Disabled')] and V.tilstand() == 'load', ('loftet nået: vinduet fra', skriv(V, n))
    n = len(V.log)
    for _ in range(3):
        await koer(hass, V, 60)
    assert skriv(V, n) == [], 'intet nyt før midnat'
    k = KS.kanal(hass)
    await k.nulstil()
    assert float(V.st('number.wattlas_sph_skrivninger')) >= 40, 'samme dag: ikke nulstillet'
    V.nu += timedelta(days=1)
    await k.nulstil()
    assert float(V.st('number.wattlas_sph_skrivninger')) == 0, 'ny dag: nulstillet'
    # tælleren tæller hver skrivning til inverteren (og kun dem)
    n, t0 = len(V.log), float(V.st('number.wattlas_sph_skrivninger'))
    await koer(hass, V, 60)
    assert float(V.st('number.wattlas_sph_skrivninger')) - t0 == len(skriv(V, n)) > 0
    # ukendt SOC: intet startes (fri)
    hass, V = await lad_klar()
    V.S('switch.wattlas_sph_netladning', 'on')
    V.f['frys'] = True; V.S(f'sensor.{P}_battery_soc', 'unavailable')
    await koer(hass, V, 60)
    assert V.reg[AC] == 'Disabled', 'ukendt SOC: ingen ladning fra nettet (et hold må gerne stå)'
    print('SPH skygge, døgnloft, nulstilling, ukendt SOC: OK')


async def salg_og_langsom():
    # salg: Grid First 1 med raten (i hele 10 % af din afladeeffekt) og stop-SOC = programmets mål – kun når Wattlas styrer
    hass, V = await lad_klar()
    program(V, soc=30, power=2500, net=False)  # 2500 W = 41 % → 40 %
    V.S('select.wattlas_sph_salg', 'Sælg')  # (uden batterisalgets flag: et valg sat i hånden sælger ikke)
    await hass.async_block_till_done()
    assert V.reg[GF] == 'Disabled', 'valget alene sælger ikke'
    V.S('switch.wattlas_batterisalg_aktiv', 'on'); V.S('select.wattlas_sph_salg', 'Normal'); V.S('select.wattlas_sph_salg', 'Sælg')
    await hass.async_block_till_done()  # (valget er en udløser)
    w = skriv(V)
    assert ('grid_first_discharge_rate', 40) in w and ('grid_first_battery_minimum_soc', 30) in w and w[-1] == (GF, 'Enabled'), w
    V.fysik()
    assert V.tilstand() == 'grid' and V.net < -1500, ('sælger', V.net)
    # stop: valget tilbage → Grid First fra (en ny kørsel afbryder en igangværende)
    V.S('select.wattlas_sph_salg', 'Normal')
    await hass.async_block_till_done()
    assert V.reg[GF] == 'Disabled', 'salget stoppet'
    # langsom inverter: salget startes og stoppes hurtigt efter hinanden – en forældet salgsordre må aldrig komme sidst
    hass, V = await lad_klar(svartid=0.3)
    program(V, soc=30, power=2500, net=False)
    V.S('switch.wattlas_batterisalg_aktiv', 'on')
    V.S('select.wattlas_sph_salg', 'Sælg')
    await asyncio.sleep(0.5)
    V.S('select.wattlas_sph_salg', 'Normal')
    await asyncio.sleep(3)
    await hass.async_block_till_done()
    assert V.reg[GF] == 'Disabled', ('ingen forældet salgsordre', V.log)
    # ved programmets mål: intet salg (gem)
    hass, V = await lad_klar()
    program(V, soc=60, power=2500, net=False)
    V.S('switch.wattlas_batterisalg_aktiv', 'on')
    V.S('select.wattlas_sph_salg', 'Sælg')
    await hass.async_block_till_done()
    assert V.reg[GF] == 'Disabled', 'SOC ved målet: intet salg'
    print('SPH salg (Grid First), stop, langsom inverter, målet: OK')


async def slip_stub():
    """Nødstoppets "slip" (integrationen død): kaldene gives direkte til inverteren; tjekket holder bagefter."""
    hass, V = await lad_klar()
    V.S('switch.wattlas_sph_netladning', 'on')
    await koer(hass, V, 60)
    k = KS.kanal(hass)
    kald, tjek, mild = k.slip()
    assert any(c[2]['entity_id'] == f'select.{P}_{GF}' for c in kald), 'slip slår også Grid First fra'
    assert not Template(tjek, hass).async_render(), 'endnu ikke givet tilbage'
    V.f['afvis'] = {'battery_first_maximum_soc'}  # (et register tager ikke imod: ikke givet tilbage – stubben prøver igen)
    for dom, tj, data, *hvis in kald:  # (som stubben: kun når "hvis" er sand)
        if not hvis or Template(hvis[0], hass).async_render():
            await hass.services.async_call(dom, tj, data, blocking=True)
    assert not Template(tjek, hass).async_render() and not Template(mild, hass).async_render(), 'stop-SOC ikke din: ikke givet tilbage'
    V.f['afvis'] = set()
    for dom, tj, data, *hvis in kald:
        if not hvis or Template(hvis[0], hass).async_render():
            await hass.services.async_call(dom, tj, data, blocking=True)
    assert Template(tjek, hass).async_render() and Template(mild, hass).async_render(), V.reg
    assert V.reg['battery_first_charge_rate'] == 70 and V.reg[AC] == 'Enabled' and V.reg[BF] == 'Disabled'
    n = len(V.log)
    for dom, tj, data, *hvis in k.slip()[0]:
        if not hvis or Template(hvis[0], hass).async_render():
            await hass.services.async_call(dom, tj, data, blocking=True)
    assert skriv(V, n) == [], 'afspillet igen: intet skrives (kun ved forskel)'
    # inverteren har mistet hukommelsen: styringen skriver det, der mangler
    V.glem(); V.fysik()
    n = len(V.log)
    await koer(hass, V, 60)
    assert V.reg[BF] == 'Enabled' and ('battery_first_charge_rate', 40) in skriv(V, n), skriv(V, n)
    print('SPH nødstoppets slip (og afspillet igen), mistet hukommelse: OK')


async def klar_og_maaling():
    hass, V = await lad_klar(overtag=False)
    L = Laeser(hass)
    N = lambda e: e.replace('min_sph_', f'{P}_')  # noqa: E731
    assert SK._sph(L, N), 'klar'
    V.f['ur_s'] = 400; V.fysik()
    assert not SK._sph(L, N), 'uret går 400 s forkert: ikke klar'
    V.f['ur_s'] = -200; V.fysik()
    assert SK._sph(L, N), '200 s er inden for'
    V.S(f'sensor.{P}_rtc', 'unknown')
    assert not SK._sph(L, N), 'ukendt ur: ikke klar'
    V.fysik()
    V.reg['grid_first_time_4'] = 'Enabled'; V.vis()
    assert not SK._sph(L, N), 'dit eget vindue 4: ikke klar'
    V.reg['grid_first_time_4'] = 'Disabled'; V.reg[BF] = 'Enabled'; V.vis()
    assert not SK._sph(L, N), 'Time 1 er dit (Wattlas har ikke overtaget): ikke klar'
    V.S('switch.wattlas_sph_styret', 'on')
    assert SK._sph(L, N), 'Time 1 er Wattlas\''
    # enfaset: netladestrømmens maks. er pladsen på én fase (16 A × 230 V − 1000 W huset) × 0,9 ÷ 50 V, højst ladeeffekten ÷ 50 V
    V.S('number.wattlas_fase_graense_a', 16); V.f['hus'] = 1000; V.fysik()
    k = KS.kanal(hass)
    assert k.maks_netladestroem() == 48, k.maks_netladestroem()
    V.S('number.wattlas_fase_graense_a', 63)
    assert k.maks_netladestroem() == PN / 50, k.maks_netladestroem()
    V.S(f'sensor.{P}_total_house_load', 'unknown')
    assert k.maks_netladestroem() == 0, 'ukendt hus: 0 A'
    # målekilden: værste fase på alle tre, netspændingen på alle tre, kommando-tjekket under ladning
    V.f['hus'] = 800; V.fysik()
    kilde, a, _ = MK.sph(L)
    m = a['values']
    m = m if isinstance(m, dict) else eval(m)
    assert kilde == 'Growatt' and m['external_ct_w_l1'] == m['external_ct_w_l2'] == m['external_ct_w_l3'] >= 800, m
    assert m['grid_current_v_l2'] == m['grid_current_v_l3'] == 230 or str(m['grid_current_v_l3']) == '230', m
    # sol sendes ud: inverterens fase kan bære hele dens effekt – den værste fase er positiv (regnes som køb: forsigtigt, docs)
    V.reg[BF] = 'Disabled'; V.vis(); V.f['pv'] = 4000; V.fysik()  # (Load First: solen dækker huset, lader og sender resten ud)
    m = MK.sph(Laeser(hass))[1]['values']
    m = m if isinstance(m, dict) else eval(m)
    assert m['external_ct_w_l1'] == m['external_ct_w_l3'] == round(max(abs(V.net), V.f['hus'], abs(V.ud))) > 0, (m, V.net, V.ud)
    V.f['pv'] = 0; V.fysik()
    V.S('switch.wattlas_sph_netladning', 'on'); V.S('switch.wattlas_sph_styret', 'off'); V.reg[BF] = 'Disabled'; V.vis()
    V.S('switch.emhass_har_overtaget', 'on')
    await koer(hass, V, 60)
    assert MK.sph(Laeser(hass))[1]['balance_ok'], ('lader som bedt', V.reg, V.batt, V.net, MK.sph(Laeser(hass))[1])
    V.S(f'sensor.{P}_battery_discharge_power', 2000); V.S(f'sensor.{P}_battery_charge_power', 0)
    assert not MK.sph(Laeser(hass))[1]['balance_ok'], 'aflader, mens Wattlas lader: kommando-fejl'
    print('SPH klar (ur, vinduer), enfaset netladestrøm, målekilde og kommando-tjek: OK')


async def main():
    await kaede()
    await ekstra()
    await skygge_og_budget()
    await salg_og_langsom()
    await slip_stub()
    await klar_og_maaling()
    print('Growatt SPH: alt OK')

asyncio.run(main())
