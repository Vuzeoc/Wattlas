# 1.1.17: "hvil" på en Growatt GEN4. VPP Power 0 % aflader 370–430 W og sælger det (målt hos en ejer af en MOD 10KTL3-XH); 1 % med loftet for ladning
# fra nettet på 0,2 kW holdt batteriet mellem −5 og +15 W i en uge (målt af en ejer af en MOD 8KTL3-XH med APX, 0xAHA/Growatt_ModbusTCP#504).
# Og dødzonen: skyer må ikke skifte mellem hvil og fri hvert minut. Kør: python tests/test_growatt_hvil.py
import asyncio

from homeassistant.util import dt as dt_util

from falsk_growatt import GW_P, koer, ny, program
from custom_components.wattlas import kanalstyring as KS, maalekilde as MK
from custom_components.wattlas.strompris import Laeser

AC, LOFT, P = 'vpp_allow_ac_charging', 'vpp_ac_charge_max_power_2', 'vpp_power'
EGET = 'text.wattlas_growatt_eget_loft'
inv = lambda V: [(n, x) for s, n, x in V.log if s not in ('w', 'gem')]  # noqa: E731


async def hviler(foer=None, **f):
    """Planen vil have batteriet stille (programmets effekt 0) – ingen sol, medmindre andet er sagt."""
    hass, V = await ny('growatt', **{'soc': 63.0, 'hus': 900.0, 'pv': 0.0, **f})
    program(V, soc=60, power=0, net=False)
    if LOFT in V.reg:
        V.reg[LOFT] = 3.0; V.vis()  # (dit eget)
    if foer:  # (inverterens entitet findes, men kan ikke læses – fra før Wattlas overtager)
        n, e = foer
        V.reg.pop(n)
        V.S(e, 'unknown')
        V.fysik = lambda dt=0.0: None
    V.log.clear()
    V.S('switch.emhass_har_overtaget', 'on')  # (udløser den første kørsel)
    await hass.async_block_till_done()
    return hass, V


async def holdet():
    hass, V = await hviler()
    for _ in range(10):
        await koer(hass, V, 60)
        assert -20 <= V.batt <= 20 and V.net >= 880, ('batteriet hviler, og huset køber selv', V.batt, V.net, V.reg)
    assert (V.reg[P], V.reg[LOFT], V.reg[AC], V.reg['vpp_time']) == (1.0, 0.2, 'Enabled', 10), V.reg
    # de to, der gemmes i inverteren (Allow AC charging) eller ikke er ændret, skrives kun én gang
    assert not [x for x in inv(V) if x[0] in (AC, LOFT, P)][3:], inv(V)
    # HA dør: inverterens egen nedtælling slipper det
    V.frem(700); V.frem(1)
    assert V.tilstand() == 'selv' and V.batt < -500, (V.tilstand(), V.batt)
    # loftet står, før procenten skrives, og AC er husket som din (Disabled) før den første skrivning
    hass, V = await hviler()
    await koer(hass, V)
    navne = [n for n, _ in inv(V)]
    assert navne.index(LOFT) < navne.index(P) and navne.index(AC) < navne.index(P), inv(V)
    alle = [n for _, n, _ in V.log]
    assert alle.index('wattlas_growatt_ac_sat') < alle.index(AC), V.log
    assert alle.index('wattlas_growatt_eget_loft') < alle.index(LOFT) and 'gem' in [s for s, _, _ in V.log][:alle.index(LOFT)], ('dit eget loft husket først, også i nødstoppets plan', V.log)
    # Wattlas slipper: din AC-ladning og dit eget loft tilbage – det glemmes først, når inverteren viser det
    V.S('switch.emhass_har_overtaget', 'off')
    await hass.async_block_till_done()
    await koer(hass, V)
    assert (V.reg['vpp_remote_control'], V.reg[P], V.reg[AC]) == ('Disabled', 0.0, 'Disabled') and V.reg[LOFT] == 3.0 and V.st(EGET) == '', (V.reg, V.st(EGET))
    # … også når HA viser et ældre tal, og et eget loft på 0
    for eget, vist in ((3.0, 3.0), (0.0, 0.2)):
        V.reg[LOFT] = eget; V.vis()
        V.S('switch.emhass_har_overtaget', 'on'); await hass.async_block_till_done(); await koer(hass, V)
        assert V.reg[LOFT] == 0.2 and float(V.st(EGET)) == eget, (V.reg, V.st(EGET))
        V.S(f'number.{GW_P}_{LOFT}', vist)
        vis, V.vis = V.vis, lambda: None  # (solax_modbus læser først om lidt)
        V.S('switch.emhass_har_overtaget', 'off'); await hass.async_block_till_done()
        assert V.reg[LOFT] == eget, ('med det samme', V.reg)
        V.vis = vis; V.vis(); await koer(hass, V)
        assert V.reg[LOFT] == eget and V.st(EGET) == '', (eget, V.reg, V.st(EGET))
    V.log.clear(); await koer(hass, V)
    assert not inv(V), inv(V)
    # tager inverteren ikke imod dit eget, er det stadig husket, og der prøves igen
    V.reg[LOFT] = 3.0; V.vis()
    V.S('switch.emhass_har_overtaget', 'on'); await hass.async_block_till_done(); await koer(hass, V)
    V.f['afvis'] = (LOFT,)
    V.S('switch.emhass_har_overtaget', 'off'); await hass.async_block_till_done(); await koer(hass, V)
    assert V.reg[LOFT] == 0.2 and float(V.st(EGET)) == 3.0, (V.reg, V.st(EGET))
    V.f['afvis'] = (); await koer(hass, V)
    assert V.reg[LOFT] == 3.0 and V.st(EGET) == '', (V.reg, V.st(EGET))


async def tager_ikke_imod():
    """Tager inverteren ikke imod loftet eller Allow AC charging (stille eller med en fejl): 0 % som før 1.1.17 – aldrig 1 % uden dem, holdet og
    nedtællingen går ikke tabt, og der skrives ikke hvert minut i et hvil på mange timer."""
    for navn in (AC, LOFT):
        for hvordan in ('afvis', 'fejler'):
            hass, V = await hviler(**{hvordan: (navn,)})
            for _ in range(9):
                await koer(hass, V, 60)
            n = lambda: len([x for x in inv(V) if x[0] == navn])  # noqa: E731
            assert (V.reg[P], V.reg['vpp_time'], V.reg['vpp_remote_control'], V.tilstand()) == (0, 10, 'Enabled', 'vpp'), (navn, hvordan, V.reg)
            assert n() == 1 and (P, 1) not in inv(V), (navn, hvordan, inv(V))
            hass.data['wattlas_ordrer'].clear(); V.frem(120)  # (ordren er blevet gammel: et nyt forsøg)
            V.f[hvordan] = ()
            await koer(hass, V)
            assert n() == 2 and V.reg[P] == 1 and (V.reg[LOFT], V.reg[AC]) == (0.2, 'Enabled'), (navn, hvordan, V.reg, inv(V))
            V.S('switch.emhass_har_overtaget', 'off'); await hass.async_block_till_done(); await koer(hass, V)
            assert (V.reg[LOFT], V.reg[AC]) == (3.0, 'Disabled'), (navn, hvordan, V.reg)


async def fri_og_noedstop():
    """Mens Wattlas styrer, bliver loftet stående (det gælder kun fjernstyringen): skyer skriver det ikke. Nødstoppet giver dit eget tilbage."""
    from homeassistant.helpers.template import Template
    hass, V = await hviler()
    await koer(hass, V)
    slip, tjek, _ = KS.KANALER['growatt'](hass).slip()
    sendt = lambda i: [(k[2]['entity_id'].removeprefix(f'number.{GW_P}_').removeprefix(f'select.{GW_P}_'), k[2].get('value', k[2].get('option')))  # noqa: E731
                       for k in slip if Template(k[i], hass).async_render()]
    assert (LOFT, 3.0) in sendt(3) and (LOFT, 3.0) in sendt(4) and (P, 0) in sendt(3) and (AC, 'Disabled') in sendt(3), sendt(3)
    assert [n for n, _ in sendt(3)].index('vpp_remote_control') < [n for n, _ in sendt(3)].index(LOFT), 'først når fjernstyringen er slået fra'
    assert LOFT not in tjek
    V.S(f'number.{GW_P}_{LOFT}', 3.0)
    assert LOFT not in dict(sendt(3)) and (LOFT, 3.0) in sendt(4), 'første gang også, når HA viser dit eget: visningen kan være ældre'
    eget = V.st(EGET); V.S(EGET, '')
    assert not [k for k in KS.KANALER['growatt'](hass).slip()[0] if k[2]['entity_id'].endswith(LOFT)], 'intet husket: loftet røres ikke'
    V.S(EGET, eget)
    V.vis()
    program(V, soc=30, power=6000)  # (planen vil bruge batteriet)
    await koer(hass, V)
    assert V.tilstand() == 'selv' and V.reg[LOFT] == 0.2 and V.reg[AC] == 'Enabled', V.reg  # (begge først tilbage, når Wattlas slipper)
    V.log.clear()
    await koer(hass, V)
    assert not inv(V), inv(V)
    program(V, soc=60, power=0); await koer(hass, V)
    assert V.reg[P] == 1 and LOFT not in dict(inv(V)), inv(V)
    # en ladning får sit eget loft – og dit huskes stadig
    V.S('number.wattlas_growatt_netladestroem', 40.0); program(V, soc=80, net=True); V.S('switch.wattlas_growatt_netladning', 'on')
    await koer(hass, V)
    assert V.reg[LOFT] == 2.0
    program(V, soc=30, power=6000, net=False); V.S('switch.wattlas_growatt_netladning', 'off')
    await koer(hass, V)
    assert V.tilstand() == 'selv' and V.reg[LOFT] == 2.0 and float(V.st(EGET)) == 3.0, V.reg
    V.S('switch.emhass_har_overtaget', 'off'); await hass.async_block_till_done(); await koer(hass, V)
    assert V.reg[LOFT] == 3.0, V.reg


async def ellers_nul():
    """Uden lov eller loft, der kan læses, holdes som før (0 %) – aldrig 1 % uden et loft, og aldrig ingen fornyelse af nedtællingen."""
    for navn, e in ((AC, f'select.{GW_P}_{AC}'), (LOFT, f'number.{GW_P}_{LOFT}')):
        hass, V = await hviler(foer=(navn, e))
        await koer(hass, V)
        assert V.reg[P] == 0 and ('vpp_time', 10) in inv(V) and not [x for x in inv(V) if x[0] in (AC, LOFT)], (navn, inv(V))
    # GEN3 uden loftet: præcis som før
    hass, V = await hviler(gen3=True)
    await koer(hass, V)
    assert V.reg[P] == 0 and V.batt == 0 and not [x for x in inv(V) if x[0] == AC], (V.reg, inv(V))


async def skift():
    """Fra hvil til ladning og tilbage: loftet følger med begge veje, også når HA viser det gamle (solax_modbus læser hvert 15. s)."""
    hass, V = await hviler(soc=40.0)
    await koer(hass, V)
    assert V.reg[LOFT] == 0.2
    V.S('number.wattlas_growatt_netladestroem', 60.0)  # 3 kW
    program(V, soc=80, power=0, net=True); await hass.async_block_till_done()
    V.S(f'number.{GW_P}_{LOFT}', 3.0)  # (HA viser et ældre tal: det samme, som nu ønskes)
    vis, V.vis = V.vis, lambda: None
    V.S('switch.wattlas_growatt_netladning', 'on'); await hass.async_block_till_done()
    assert V.reg[LOFT] == 3.0, ('med det samme', V.reg)
    V.vis = vis; V.vis(); await koer(hass, V)
    assert V.reg[LOFT] == 3.0 and V.reg[P] == 50 and V.batt == 3000, V.reg
    V.log.clear(); await koer(hass, V, 60)
    assert LOFT not in dict(inv(V)), ('skrives kun ved ændring', inv(V))
    # netladningen slås fra: stoppes med det samme, og så hvil – et hvil i gang nulstilles ikke af et nyt "fra"
    k = KS.KANALER['growatt'](hass)
    program(V, soc=30, net=False)
    V.S(f'number.{GW_P}_{LOFT}', 0.2)
    await k.saet_netladning(False)
    assert V.reg[P] == 0 or V.reg[P] == 1, V.reg
    await hass.async_block_till_done(); await koer(hass, V)
    assert V.reg[LOFT] == 0.2 and V.reg[P] == 1, V.reg
    V.log.clear()
    await k.saet_netladning(False)
    assert not [x for x in inv(V) if x[0] == P] and V.reg[P] == 1, ('et hvil er ikke en ladning', inv(V))
    # … også når HA stadig viser hvilet, men Wattlas lige har bedt om ladning: den stoppes
    V.reg[P] = 50.0
    hass.data['wattlas_ordrer'][f'number.{GW_P}_{P}'] = (50, [], dt_util.utcnow().timestamp())
    await k.stop_nu()
    assert V.reg[P] == 0, V.reg
    # … og en ældre ladning, hvor ordren ikke længere huskes
    V.reg[P] = 50.0; V.vis(); hass.data.pop('wattlas_ordrer')
    await k.stop_nu()
    assert V.reg[P] == 0, V.reg


async def maalingen():
    """Kommando-tjekket gælder ladning: et hvil, der trækker lidt eller aflader (som før 1.1.17), må ikke spærre kanalen."""
    hass, V = await hviler()
    await koer(hass, V)
    assert V.reg[P] == 1
    S = lambda k, x: V.S(f'sensor.{GW_P}_{k}', x)  # noqa: E731
    tjek = lambda: MK.growatt(Laeser(hass))  # noqa: E731
    ok = lambda: [x for x in (tjek() if isinstance(tjek(), tuple) else (tjek(),)) if isinstance(x, dict) and 'balance_ok' in x][0]['balance_ok']  # noqa: E731
    for lad, aflad in ((330, 0), (0, 400)):
        S('battery_charge_power', lad); S('battery_discharge_power', aflad)
        S('total_import_power', 900 + lad - aflad)
        assert ok() is True, (lad, aflad, tjek())
    V.reg[P] = 50.0; V.vis()
    S('battery_charge_power', 0); S('battery_discharge_power', 400)
    assert ok() is False, 'under en ladning fanges det stadig'


async def doedzonen():
    """Som ejerens 13 minutter: solen svinger om husets forbrug."""
    hass, V = await hviler(pv=900.0, hus=900.0)
    for _ in range(3):
        await koer(hass, V, 60)
    assert V.tilstand() == 'vpp', 'intet overskud: hvil med det samme'
    skift, foer = 0, 'vpp'
    for pv in (1200, 900, 1300, 800, 1200, 700, 1700, 850, 1250, 900, 1200, 800, 1300):
        V.f['pv'] = float(pv); V.fysik()
        await koer(hass, V, 60)
        skift += V.tilstand() != foer; foer = V.tilstand()
    assert skift == 1 and V.tilstand() == 'selv', ('ét skift, ikke ét i minuttet', skift, V.tilstand())
    # solen bliver væk: hvil igen efter 5 min – ikke før
    V.f['pv'] = 800.0; V.fysik()
    for i in range(1, 7):
        await koer(hass, V, 60)
        assert (V.tilstand() == 'vpp') == (i >= 5), (i, V.tilstand())
    # et stort forbrug (ovn, bil) venter ikke: batteriet hviler med det samme
    V.f['pv'] = 1500.0; V.fysik(); await koer(hass, V, 60)
    assert V.tilstand() == 'selv'
    V.f['hus'] = 3000.0; V.fysik(); await koer(hass, V)
    assert V.tilstand() == 'vpp' and V.batt > -20, (V.tilstand(), V.batt)
    # og ladning fra nettet venter heller ikke på dødzonen
    V.f.update(hus=900.0, pv=1500.0, soc=40.0); V.fysik(); await koer(hass, V, 60)
    V.f['pv'] = 800.0; V.fysik()
    V.S('number.wattlas_growatt_netladestroem', 60.0); program(V, soc=80, net=True)
    V.S('switch.wattlas_growatt_netladning', 'on')
    await hass.async_block_till_done()
    assert V.reg[P] == 50, V.reg


async def reserven():
    """Skyer i fem timer med batteriet på programmets SOC (reserven): dødzonen må ikke tømme det (review 28/12: 20 % blev til 10 %)."""
    for gen3 in (False, True):
        hass, V = await hviler(soc=20.0, gen3=gen3, pv=400.0)
        program(V, soc=20, power=6000)
        for i in range(300):
            V.f['pv'] = 1300.0 if i % 4 == 0 else 400.0; V.fysik()
            await koer(hass, V, 60)
            assert V.f['soc'] >= 19.5, (gen3, i, V.f['soc'])


async def slipper():
    """Lukkede inverteren ned for solen, mens batteriet hvilede (tidligt solsalg), køres der frit – også længe efter det sidste overskud."""
    from custom_components.wattlas import tidligtsalg as TS
    hass, V = await hviler()
    await koer(hass, V)
    assert V.tilstand() == 'vpp'
    hass.data[TS.DATA] = {'slip_til': V.nu.timestamp() + 180}
    await koer(hass, V)
    assert V.tilstand() == 'selv', V.reg
    V.frem(200); await koer(hass, V)
    assert V.tilstand() == 'vpp', V.reg


async def main():
    for f in (reserven, slipper, holdet, tager_ikke_imod, fri_og_noedstop, ellers_nul, skift, maalingen, doedzonen):
        await f()
        print(f.__name__, 'ok')

asyncio.run(main())
