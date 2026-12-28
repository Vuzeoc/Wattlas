# 1.1.11: Growatt (VPP og SPH), når Home Assistant viser noget ældre end Wattlas' seneste ordre. solax_modbus læser normalt hvert 15. s; til og med
# 2026.06 kunne en læsning, der var i gang, lægges oven på en frisk skrivning. Et stop må ikke springes over, fordi HA viser "stoppet":
# 1) netladning fra, 2) styringens kørsel (gem, skru ned, slip), 3) nødstoppets plan (første gang altid). Og højst én ekstra skrivning pr. ordre.
# Simuleret – ikke prøvet på en rigtig Growatt. Kør: python tests/test_growatt_forsinket.py
import asyncio
from datetime import timezone

from falsk_growatt import GW_P, SPH_P, koer, ny, program
from custom_components.wattlas import kanalstyring as KS
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util


async def lader(kanal, k):
    """Kanalen lader fra nettet; derefter viser HA det, der stod før (gammel)."""
    hass, V = await ny(kanal)
    dt_util.utcnow = lambda: V.nu.astimezone(timezone.utc)  # (ordrens alder følger testens ur)
    program(V, soc=80, power=17000, net=True)
    V.S(f'number.wattlas_{k}_netladestroem', 48.0)
    V.S('switch.emhass_har_overtaget', 'on'); V.S(f'switch.wattlas_{k}_netladning', 'on')
    await hass.async_block_till_done()
    for _ in range(3):
        await koer(hass, V, 60)
    return hass, V


def gammel(V, **vist):
    """HA viser `vist` (til netop det register ændres), inverteren står, som den gør."""
    V.__dict__.pop('vis', None)
    rigtig, foer = V.vis, {n: V.reg[n] for n in vist}

    def vis():
        rigtig()
        for n, v in vist.items():
            if V.reg[n] == foer[n]:
                V.S(f"{'number' if isinstance(v, float) else 'select'}.{V.p}_{n}", v)
    V.vis = vis
    vis()
    V.log.clear()


def inv(V):
    return [x for x in V.log if x[0] not in ('w', 'gem')]


async def plan_hvis(hass, entitet):
    """(hvis, hvis første gang) i nødstoppets plan for entiteten."""
    k = next(k for k in KS.kanal(hass).slip()[0] if k[2]['entity_id'] == entitet)
    return tuple(Template(x, hass).async_render(parse_result=True) for x in k[3:])


async def vpp():
    hass, V = await lader('growatt', 'growatt')
    P, F = f'number.{GW_P}_vpp_power', f'select.{GW_P}_vpp_remote_control'
    assert V.reg['vpp_power'] > 0 and V.reg['vpp_remote_control'] == 'Enabled' and V.batt > 0, V.reg
    # nødstoppets plan: visningen siger "stoppet" – første gang sendes det alligevel, derefter kun ved forskel
    gammel(V, vpp_power=0.0, vpp_remote_control='Disabled')
    assert await plan_hvis(hass, P) == (False, True) and await plan_hvis(hass, F) == (False, True)
    V.S(P, 'unavailable'); V.S(F, 'unavailable')
    assert await plan_hvis(hass, P) == (False, False) and await plan_hvis(hass, F) == (False, False)  # (ikke klar: som før)
    # 1) netladningen slås fra, mens HA viser 0 %: der skrives
    gammel(V, vpp_power=0.0)
    k = KS.kanal(hass)  # (stoppet alene – styringens egen kørsel er 2))
    await k.stop_nu()
    assert V.reg['vpp_power'] == 0 and inv(V) == [('set_value', 'vpp_power', 0)], (V.reg, V.log)
    V.log.clear()
    await KS.kanal(hass).stop_nu()
    assert not inv(V), 'ordren er nu den samme: ingen flere skrivninger'
    # 2) styringen: gem (1 %), mens HA viser 1 %, men inverteren lader
    program(V, soc=80, net=True)
    for _ in range(2):
        await koer(hass, V, 60)
    assert V.reg['vpp_power'] > 0
    gammel(V, vpp_power=1.0, vpp_ac_charge_max_power_2=0.2)
    program(V, soc=80, power=0, net=False)
    await koer(hass, V, 60)
    assert (V.reg['vpp_power'], V.reg['vpp_ac_charge_max_power_2']) == (1, 0.2) and V.batt <= 20, (V.reg, V.log)
    V.log.clear()
    await koer(hass, V, 60)
    assert [x[1] for x in inv(V)] == ['vpp_time'], ('kun nedtællingen fornyes', V.log)
    # fjernstyringen blev slået fra hos inverteren lige før (ordren), men HA viser endnu Enabled: den slås til igen
    program(V, soc=20, power=17000, net=False)  # (fri)
    await koer(hass, V, 60)
    assert V.reg['vpp_remote_control'] == 'Disabled', V.reg
    gammel(V, vpp_remote_control='Enabled')
    program(V, soc=80, net=True)
    await koer(hass, V, 60)
    assert V.reg['vpp_remote_control'] == 'Enabled' and V.batt > 0, (V.reg, V.log)
    await hass.async_stop(force=True)
    print('Growatt VPP: et stop sendes, selv om HA viser "stoppet" – og kun én gang: OK')


async def salg():
    """Under salg fra batteriet (negativ effekt) må "netladning fra" ikke afbryde salget."""
    hass, V = await lader('growatt', 'growatt')
    V.reg['vpp_power'] = -50.0; V.vis()
    hass.data['wattlas_ordrer'] = {f'number.{GW_P}_vpp_power': (-50.0, [], V.nu.timestamp())}
    for vist in (-50.0, 0.0):  # (også når HA endnu viser 0 %)
        gammel(V, vpp_power=vist)
        await KS.kanal(hass).stop_nu()
        assert V.reg['vpp_power'] == -50 and not inv(V), (vist, V.log)
    # nødstoppet giver din eksportgrænse tilbage første gang, også når HA allerede viser den
    E = f'number.{GW_P}_grid_export_limit'
    V.S('switch.wattlas_growatt_salg_stoppet', 'on'); V.S('number.wattlas_growatt_egen_eksportgraense', 100.0); V.S(E, 100.0)
    assert await plan_hvis(hass, E) == (False, True)
    await hass.async_stop(force=True)
    print('Growatt VPP: salget afbrydes ikke af "netladning fra": OK')


async def sph():
    hass, V = await lader('growatt_sph', 'sph')
    BF, AC, RATE = f'select.{SPH_P}_battery_first_time_1', f'select.{SPH_P}_battery_first_charge_from_grid', f'number.{SPH_P}_battery_first_charge_rate'
    assert V.reg['battery_first_time_1'] == 'Enabled' == V.reg['battery_first_charge_from_grid'] and V.batt > 0, V.reg
    # nødstoppets plan: alt, Wattlas kan have sat, første gang – ellers stod vinduet i op til 1½ time
    gammel(V, battery_first_time_1='Disabled', battery_first_charge_from_grid='Disabled', battery_first_charge_rate=100.0)
    for e in (BF, f'select.{SPH_P}_grid_first_time_1', AC, RATE, f'number.{SPH_P}_grid_first_battery_minimum_soc'):
        assert await plan_hvis(hass, e) == (False, True), e
    V.S(BF, 'unavailable'); V.S(RATE, 'unknown')
    assert await plan_hvis(hass, BF) == (False, False) and await plan_hvis(hass, RATE) == (False, False)
    # 1) netladningen fra, mens HA viser vinduet (eller ladning fra nettet) slået fra
    for vist in ({'battery_first_time_1': 'Disabled'}, {'battery_first_charge_from_grid': 'Disabled'}):
        V.reg.update(battery_first_time_1='Enabled', battery_first_charge_from_grid='Enabled'); V.vis()
        for e in (BF, AC):
            hass.data['wattlas_ordrer'][e] = ('Enabled', [], V.nu.timestamp())
        gammel(V, **vist)
        await KS.kanal(hass).stop_nu()
        assert V.reg['battery_first_charge_from_grid'] == 'Disabled' and len(inv(V)) == 1, (vist, V.reg, V.log)
        V.log.clear()
        await KS.kanal(hass).stop_nu()
        assert not inv(V), ('kun én skrivning (registret gemmes i inverteren)', V.log)
    # 2) styringen slås fra, mens HA viser det hele som før: alt gives tilbage
    V.reg.update(battery_first_time_1='Enabled', battery_first_charge_from_grid='Enabled'); V.vis()
    for e in (BF, AC):
        hass.data['wattlas_ordrer'][e] = ('Enabled', [], V.nu.timestamp())
    rate = V.reg['battery_first_charge_rate']
    assert rate != 100
    gammel(V, battery_first_time_1='Disabled', battery_first_charge_from_grid='Disabled', battery_first_charge_rate=100.0)
    V.S('switch.emhass_styring_aktiv', 'off')
    await koer(hass, V)
    assert (V.reg['battery_first_time_1'], V.reg['battery_first_charge_from_grid'], V.reg['battery_first_charge_rate']) == ('Disabled', 'Disabled', 100), V.reg
    # en gammel ordre (over 10 min) er ikke længere et tegn på noget: intet ekstra
    V.log.clear(); V.S('switch.wattlas_sph_styret', 'on')
    V.frem(700)
    await koer(hass, V)
    assert not inv(V), V.log
    await hass.async_stop(force=True)
    print('Growatt SPH: stop, tilbagelevering og nødstop sendes, selv om HA viser "fra" – uden ekstra skrivninger bagefter: OK')


async def sph_gammel():
    """HA viser et øjeblik det, der stod før Wattlas' ordre, og styringen kører igen imens: den må ikke ophæve sin egen ordre."""
    hass, V = await lader('growatt_sph', 'sph')
    K = KS.kanal(hass)
    for power, soc, navn in ((17000, 20, 'fri'), (0, 80, 'gem')):
        V.frem(700)
        program(V, soc=soc, power=power, net=False)
        foer = V.reg['battery_first_time_1']
        await koer(hass, V)
        rigtig = V.reg['battery_first_time_1']
        assert rigtig == ('Enabled' if navn == 'gem' else 'Disabled'), (navn, V.reg)
        if foer != rigtig:
            gammel(V, battery_first_time_1=foer)
            assert KS.kanal(hass)._nu() == navn
            await koer(hass, V, 30)
            assert V.reg['battery_first_time_1'] == rigtig, (navn, V.log)
    # ned sker med det samme, også når HA viser en lavere rate end den, inverteren står på
    R_ = f'number.{SPH_P}_battery_first_charge_rate'
    V.reg['battery_first_charge_rate'] = 60.0; V.vis()
    hass.data['wattlas_ordrer'][R_] = (60.0, [], V.nu.timestamp())
    gammel(V, battery_first_charge_rate=30.0)
    await KS.kanal(hass)._rate(KS.GrowattSph.BF_RATE, 40)
    assert V.reg['battery_first_charge_rate'] == 40, V.reg
    await hass.async_stop(force=True)
    print('Growatt SPH: en gammel visning ophæver ikke Wattlas\' egen ordre, og raten sænkes med det samme: OK')


async def sph_gem():
    """Holder den batteriet, mens HA viser vinduet slået fra (visningen er bagud, eller registret tager ikke imod), skrives det ikke hvert minut."""
    for afvis, hoejst in (((), 3), (('battery_first_time_1',), 9)):
        hass, V = await ny('growatt_sph')
        dt_util.utcnow = lambda V=V: V.nu.astimezone(timezone.utc)
        program(V, soc=80, power=0, net=False)
        V.S('switch.emhass_har_overtaget', 'on')
        V.f['afvis'] = afvis
        rigtig, vist = V.vis, [(0, dict(V.reg))]

        def vis(V=V, rigtig=rigtig, vist=vist):  # (300 s bagud)
            vist.append((V.nu.timestamp(), dict(V.reg)))
            nu, V.reg = V.reg, next(r for t, r in reversed(vist) if t <= V.nu.timestamp() - 300)
            rigtig()
            V.reg = nu
        V.vis = vis
        await hass.async_block_till_done()
        for _ in range(45):
            await koer(hass, V, 60)
            vis()
        n = len(inv(V))
        assert 0 < n <= hoejst and (afvis or V.reg['battery_first_time_1'] == 'Enabled'), (afvis, n, V.log)
        await hass.async_stop(force=True)
    # men vinduet må ikke mangle: begyndte det kl. 23.52, skal det laves igen efter midnat – og efter et kort salg holdes batteriet igen med det samme
    hass, V = await ny('growatt_sph')
    dt_util.utcnow = lambda: V.nu.astimezone(timezone.utc)
    program(V, soc=80, power=0, net=False)
    V.nu = V.nu.replace(hour=23, minute=52)
    V.S('switch.emhass_har_overtaget', 'on')
    await koer(hass, V, 60)
    assert V.reg['battery_first_time_1_end'].startswith('23:59') and V.reg['battery_first_time_1'] == 'Enabled', V.reg
    V.frem(8 * 60)
    await koer(hass, V, 0)
    assert V.nu.hour == 0 and V.reg['battery_first_time_1_end'].startswith('01:3') and V.reg['battery_first_time_1'] == 'Enabled', (V.nu, V.reg)
    program(V, soc=30, power=2500, net=False)
    V.S('switch.wattlas_batterisalg_aktiv', 'on'); V.S('select.wattlas_sph_salg', 'Sælg')
    await koer(hass, V, 60)
    assert V.reg['battery_first_time_1'] == 'Disabled' and V.reg['grid_first_time_1'] == 'Enabled', V.reg
    program(V, soc=80, power=0, net=False)
    V.S('select.wattlas_sph_salg', 'Normal')
    await koer(hass, V, 60)
    assert V.reg['battery_first_time_1'] == 'Enabled' and V.reg['grid_first_time_1'] == 'Disabled', V.reg
    await hass.async_stop(force=True)
    print('Growatt SPH: "gem" skrives ikke hvert minut, når visningen er bagud eller registret ikke tager imod: OK')


async def main():
    await vpp(); await salg(); await sph(); await sph_gammel(); await sph_gem()


if __name__ == '__main__':
    asyncio.run(main())
    print('OK')
