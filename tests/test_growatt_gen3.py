# 1.1.11: trefaset Growatt GEN3 med VPP (fx SPH 10000TL3 BH-UP) gennem Growatt-kanalen. solax_modbus har andre navne til nettets og husets
# effekt, en anden "Machine Status" og (i ældre udgaver) intet "VPP AC Charge Max Power 2". Simuleret – ikke prøvet på en rigtig GEN3.
# 1) Wattlas kender GEN3 på registreringerne i batteriets forbindelse, 2) målingerne og kanalens "klar", 3) netladning uden loftet bliver aldrig
# større end bedt om, 4) fjernstyring, der først starter, når tiden skrives, mens den er slået til, 5) salg, 6) opsætningens liste.
# Kør: python tests/test_growatt_gen3.py
import asyncio

from falsk_growatt import GW_P, gen3_register, koer, ny, program
from test_batterisalg_growatt import inverter, ny_salg, runde, saelger
from tvillingtest import ny_hass
from custom_components.wattlas import batterisalg as BS, installer as INST, kanalstyring as KS, maalekilde as MK, styrekanal as SK
from custom_components.wattlas.strompris import Laeser
from homeassistant.helpers import entity_registry as er

LOFT = f'number.{GW_P}_vpp_ac_charge_max_power_2'
NAVNE = {f'sensor.min_growatt_{a}': f'sensor.{GW_P}_{b}' for a, b in (
    ('total_load_power', 'total_house_load'), ('total_import_power', 'ac_power_to_user_total'), ('total_export_power', 'ac_power_to_grid_total'))}


def maal(hass, V):
    """Målekilden, som Wattlas' sensor viser den (kanalens "klar" læser den)."""
    L = Laeser(hass)
    L.nu = lambda: V.nu
    kilde, a, _ = MK.growatt(L)
    V.S(MK.MK, kilde, a)
    for i in range(1, 7):  # (kernens programmer – kanalens "klar" kræver dem)
        V.S(f'number.wattlas_program_{i}_soc', 80); V.S(f'number.wattlas_program_{i}_power', 5000); V.S(f'switch.emhass_netladning_p{i}', 'on')
    return kilde, a, SK.ok(L, SK.KANALER['growatt'])


async def kendes():
    for uden, med, gen3 in (((), (), True), ((), ('total_load_power',), False), (('total_house_load',), (), False),
                            (('ac_power_to_user_total',), (), False), (('ac_power_to_grid_total',), (), False)):
        hass = await ny_hass()
        hass.data['wattlas_opsaetning'] = {'kanal': 'growatt', 'prefix': GW_P}
        await gen3_register(hass, uden, med)
        erst = MK.erstatninger(hass)
        for gl, ny_n in NAVNE.items():
            assert MK.navn(erst, gl) == (ny_n if gen3 else gl.replace('min_growatt', GW_P)), (uden, med, gl, MK.navn(erst, gl))
        assert MK.growatt_uden_loft(hass, erst) == gen3, (uden, med)  # (en GEN4 uden loft er ikke klar – som før)
        if gen3:  # opsætningens liste over det, der mangler
            alle = MK.growatt_navne(hass, GW_P, INST.entiteter_i_kanal('growatt', GW_P))
            assert set(NAVNE.values()) <= set(alle) and LOFT not in alle and not any('total_load_power' in e for e in alle), alle
            for a, findes in (({}, True), ({'restored': True}, False)):
                hass.states.async_set(LOFT, 'unavailable', a)
                assert (LOFT in MK.growatt_navne(hass, GW_P, INST.entiteter_i_kanal('growatt', GW_P))) == findes == (not MK.growatt_uden_loft(hass, erst)), a
            er.async_get(hass).async_update_entity(f'sensor.{GW_P}_total_house_load', disabled_by=er.RegistryEntryDisabler.USER)
            assert MK.navn(MK.erstatninger(hass), 'sensor.min_growatt_total_load_power') == f'sensor.{GW_P}_total_load_power', 'slået fra: bruges ikke'
        await hass.async_stop(force=True)
    print('GEN3: kendes på registreringerne i batteriets forbindelse, opsætningens liste bruger de rigtige navne: OK')


async def lad(**f):
    """En 10 kW GEN3, hvor du har sat maks. ladeeffekt til 5 kW – Wattlas beder om 5 kW fra nettet."""
    hass, V = await ny('growatt', gen3=True, pn=10000.0, **f)
    program(V, soc=80, power=17000, net=True)
    V.S('number.wattlas_maks_ladeeffekt_w', 5000)
    V.S('number.wattlas_growatt_netladestroem', 100.0)
    V.S('switch.emhass_har_overtaget', 'on'); V.S('switch.wattlas_growatt_netladning', 'on')
    await hass.async_block_till_done()
    return hass, V


async def netladning():
    for streng in (False, True):
        hass, V = await lad(streng=streng)
        kilde, a, klar = maal(hass, V)
        assert kilde == 'Growatt' and klar and a['values']['inverter_status'] == 'Normal', (kilde, a, klar)
        for _ in range(4):
            await koer(hass, V, 60)
            kilde, a, klar = maal(hass, V)
            assert kilde == 'Growatt' and klar and a['balance_ok'], (streng, kilde, a, V.reg)
        assert V.batt == 5000 and V.reg['vpp_power'] == 50, ('aldrig mere end bedt om – også når procenten er af 10 kW', V.batt, V.reg)
        assert a['values']['grid_out_total_power'] == 5500 and a['values']['load_w_totalpower'] == 500, a
        assert not any(n == 'vpp_ac_charge_max_power_2' for s, n, x in V.log), 'intet loft: intet skrevet'
        # netladningen slås fra: stoppet med det samme
        V.S('switch.wattlas_growatt_netladning', 'off')
        await hass.async_block_till_done(); await koer(hass, V, 10)
        assert V.batt <= 0, (V.batt, V.reg)
        await hass.async_stop(force=True)
    # de andre tal kræves stadig: kan VPP Power ikke læses, er kanalen ikke klar
    hass, V = await lad()
    assert maal(hass, V)[2]
    V.S(f'number.{GW_P}_vpp_power', 'unavailable')
    assert not maal(hass, V)[2]
    await hass.async_stop(force=True)
    # en fejl vises stadig som fejl (kun GEN3's tre normale tilstande tæller som normal)
    hass, V = await lad()
    V.S(f'sensor.{GW_P}_machine_status', 'Fault')
    assert maal(hass, V)[1]['values']['inverter_status'] == 'Fault'
    # findes loftet på en GEN3 (solax_modbus 2026.12.01), bruges det som på GEN4 – og er det utilgængeligt, er kanalen ikke klar
    V.reg['vpp_ac_charge_max_power_2'] = 0.0; V.vis()
    await koer(hass, V, 60)
    assert V.reg['vpp_ac_charge_max_power_2'] == 5.0 and V.reg['vpp_power'] == 100, V.reg
    assert maal(hass, V)[2]
    V.S(LOFT, 'unavailable', {})
    assert not maal(hass, V)[2], 'loftet findes, men kan ikke læses: ikke klar'
    await hass.async_stop(force=True)
    # GEN4 uden loft: ikke klar (som før)
    hass, V = await ny('growatt')
    assert maal(hass, V)[2]
    hass.states.async_remove(LOFT)
    assert not maal(hass, V)[2], 'GEN4 kræver loftet'
    await hass.async_stop(force=True)
    print('GEN3: målinger, netladning uden loft (aldrig mere end bedt om), også med den strenge timer, stop, GEN4 uændret: OK')


async def salg():
    # den strenge timer: starter først på en tid skrevet, mens fjernstyringen er slået til – uden at vente på minuttets fornyelse
    hass, V = await ny_salg('growatt', gen3=True, streng=True)
    await runde(hass, V); await runde(hass, V)
    assert saelger(V), ('salget starter med det samme, ikke først næste minut', inverter(V))
    for _ in range(2):
        await runde(hass, V)
    # (en 6 kW SPH sælger langsommere end bedt, fordi procenten regnes af 10 kW – men salget bekræftes og fortsætter)
    assert saelger(V) and BS._d(hass).get('bekraeftet') and -3000 < V.net < -1000, (V.tilstand(), V.net, V.reg)
    assert all(n in ('vpp_power', 'vpp_time', 'vpp_remote_control') for n, _ in inverter(V)), inverter(V)
    await hass.async_stop(force=True)
    # 10 kW-inverter, men din maks. afladeeffekt er sat til 6 kW: procenten er af inverterens størrelse – aldrig mere end bedt om
    hass, V = await ny_salg('growatt', gen3=True, pn=10000.0)
    mest = 0.0
    for _ in range(5):
        await runde(hass, V); await koer(hass, V, 10)
        bedt = max(KS.tal(hass.states.get(f'number.wattlas_program_{i}_power').state, 0) for i in range(1, 7))
        mest = max(mest, -V.batt)
        assert -V.batt <= bedt + 1, ('aldrig mere salg end bedt om', V.batt, bedt, V.reg)
    assert mest > 1000, ('der blev solgt', mest, V.reg)
    await hass.async_stop(force=True)
    print('GEN3: salg bekræftet på målt eksport, også med den strenge timer: OK')


async def main():
    await kendes()
    await netladning()
    await salg()


if __name__ == '__main__':
    asyncio.run(main())
    print('OK')
