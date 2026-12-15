# 1.1.0: varmt vand ved soloverskud – kun med fuldt batteri (switch.wattlas_varmtvand_sol_fuldt) og først efter N min uafbrudt overskud
# (number.wattlas_varmtvand_sol_min, sporet af en lytter på nettets måling), og et boost-valg med blød bindestreg (myUplink). Standard = som før
# (tvillingen: test_varmtvand_py). Kør: python tests/test_varmtvand_sol.py
import asyncio
from datetime import timedelta
from tvillingtest import ny_hass
from custom_components.wattlas import varmtvand as VV
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    t0 = dt_util.now()
    nu = [t0]
    ur, dt_util.now = dt_util.now, (lambda tz=None: nu[0])
    try:
        for e, v in ((VV.BILLIGST, 'fra'), (VV.SOL_W, 1500), (VV.PRIS_UNDER, 0), ('sensor.emhass_m_battery_soc', 80), ('number.wattlas_reserve', 15),
                     ('number.wattlas_maks_soc', 0), ('binary_sensor.emhass_batteri_fuldt', 'off')):
            S(e, v)
        krav = lambda net: VV.krav(Laeser(hass), net)  # noqa: E731
        # standard (ingen af de nye valg): som før – over 1,5 kW ud på nettet
        assert krav(-2000) and not krav(-1000)
        # kun med fuldt batteri: samme "fuldt" som resten af Wattlas (emhass_batteri_fuldt ≥ 98,5 %, eller planens højeste niveau, når det er lavere)
        S(VV.SOL_FULDT, 'on')
        assert not krav(-2000), 'batteriet er ikke fuldt'
        S('sensor.emhass_m_battery_soc', 99); S('binary_sensor.emhass_batteri_fuldt', 'on')
        assert krav(-2000)
        S('sensor.emhass_m_battery_soc', 79); S('binary_sensor.emhass_batteri_fuldt', 'off'); S('number.wattlas_maks_soc', 80)
        assert krav(-2000), 'planens højeste niveau (80 %) er nået'
        S('sensor.emhass_m_battery_soc', 'unknown')
        assert not krav(-2000), 'ukendt SOC: ikke fuldt'
        S(VV.SOL_FULDT, 'off'); S('number.wattlas_maks_soc', 0); S('sensor.emhass_m_battery_soc', 80)
        # overskuddet i mindst 30 min uafbrudt – sporet ved hver måling; en dip eller en ukendt måling starter forfra
        S(VV.SOL_MIN, 30)

        def maal(minut, net):
            nu[0] = t0 + timedelta(minutes=minut)
            S(VV.NET, net)
            VV.sol_spor(hass)
            return krav(float(net) if net != 'unknown' else 0)
        assert not maal(0, -4000) and not maal(20, -4000), 'under 30 min'
        assert maal(31, -4000), 'uafbrudt i 31 min'
        assert not maal(32, -1000) and not maal(40, -4000) and not maal(65, -4000), 'en dip starter forfra (40 → 70)'
        assert maal(71, -4000)
        assert not maal(72, 'unknown') and not maal(73, -4000), 'ukendt måling = intet krav, og forfra'
        assert hass.data[VV.SOL_START] == (t0 + timedelta(minutes=73)).timestamp()
        S(VV.SOL_MIN, 0)
        # boost-valg uden blød bindestreg: listens eget valg sendes (myUplink: "One-time in­crease")
        kald = []

        async def valg(call):
            kald.append(call.data['option']); S('select.vp', call.data['option'], {'options': ['Off', 'One-time in­crease']})
        hass.services.async_register('select', 'select_option', valg)
        for e, v in ((VV.ENT, 'select.vp'), (VV.VALG, 'One-time increase'), (VV.VV, 'on'), (VV.FOER, ''), ('sensor.wattlas_prisniveau', 'billig'),
                     (VV.BILLIGST, 'tredjedel'), ('binary_sensor.emhass_ui_datafejl', 'off'), ('switch.emhass_styring_aktiv', 'on'),
                     ('switch.emhass_har_overtaget', 'on'), ('number.wattlas_import_graense_w', 0), ('number.wattlas_fase_graense_a', 0)):
            S(e, v)
        S('select.vp', 'Off', {'options': ['Off', 'One-time in­crease']})
        nu[0] = t0 + timedelta(hours=10)
        hass.services.async_register('text', 'set_value', lambda c: S(c.data['entity_id'][0] if isinstance(c.data['entity_id'], list) else c.data['entity_id'], c.data['value']))
        hass.services.async_register('datetime', 'set_value', lambda c: None)
        await VV.trin(hass, vent_s=.05)
        assert kald == ['One-time in­crease'], kald
        # komfort-tilstand som boost (Normal → Luxury → Normal). myUplink melder "unknown", når forbindelsen kommer tilbage: tilbagestillingen
        # sendes alligevel (før blev Luxury hængende); "unavailable": intet sendes, og "før" står til næste kørsel
        CM = {'options': ['Economy', 'Normal', 'Luxury']}

        async def cm(call):
            kald.append(call.data['option']); S('select.cm', call.data['option'], CM)
        hass.services.async_register('select', 'select_option', cm)
        slutter = []
        hass.services.async_register('datetime', 'set_value', lambda c: slutter.append(c.data['datetime'].timestamp()))
        for tilstand, sendt in (('unknown', ['Luxury', 'Normal']), ('unavailable', ['Luxury'])):
            kald.clear(); S(VV.NET, 0); S(VV.FOER, ''); S('sensor.wattlas_prisniveau', 'billig'); S(VV.ENT, 'select.cm'); S(VV.VALG, 'Luxury'); S('select.cm', 'Normal', CM)
            nu[0] += timedelta(hours=4)
            await VV.trin(hass, vent_s=.05)
            assert kald == ['Luxury'] and hass.states.get(VV.FOER).state == 'Normal', (kald, hass.states.get(VV.FOER))
            S('select.cm', tilstand, CM); S('sensor.wattlas_prisniveau', 'normal'); nu[0] += timedelta(minutes=31)
            await VV.trin(hass, vent_s=.05)
            assert kald == sendt, (tilstand, kald)
            if tilstand == 'unknown':  # audit 5/12 A9: sat tilbage fra "unknown" = som en læsbar liste: 10 minutters pause, ikke 3 timer
                assert slutter[-1] <= nu[0].timestamp() - 10200 + 1, ('A9', nu[0].timestamp() - slutter[-1])
            assert hass.states.get(VV.FOER).state == ('' if tilstand == 'unknown' else 'Normal'), (tilstand, hass.states.get(VV.FOER))
        # … svarer den ikke (står stadig "unknown" efter kaldet), bevares "før" til næste kørsel
        async def doev(call):
            kald.append(call.data['option'])
        hass.services.async_register('select', 'select_option', doev)
        kald.clear(); S(VV.FOER, 'Normal'); S('select.cm', 'unknown', CM)
        await VV.trin(hass, vent_s=.05)
        assert kald == ['Normal'] and hass.states.get(VV.FOER).state == 'Normal', (kald, hass.states.get(VV.FOER))
        nu[0] += timedelta(hours=4); kald.clear()
        await VV.trin(hass, vent_s=.05)  # (og "færdig af sig selv" gælder ikke en ukendt tilstand: den prøves igen)
        assert kald == ['Normal'] and hass.states.get(VV.FOER).state == 'Normal', (kald, hass.states.get(VV.FOER))
        # … ønsket stadig (billigt), men tilstanden ukendt: ikke "færdig af sig selv" – "før" bevares, intet sendes
        S('sensor.wattlas_prisniveau', 'billig'); nu[0] += timedelta(hours=4); kald.clear()
        await VV.trin(hass, vent_s=.05)
        assert kald == [] and hass.states.get(VV.FOER).state == 'Normal', (kald, hass.states.get(VV.FOER))
        S('sensor.wattlas_prisniveau', 'normal')
        # … stubbens nødstop: samme tilbagestilling, også ved "unknown"
        from custom_components.wattlas import noedstop_plan as NP
        from homeassistant.helpers.template import Template
        S(VV.FOER, 'Normal'); S(VV.VALG, 'Luxury')
        (dom, tj, data, hvis, _foerste), = NP.varmtvand(hass)
        for tilstand, ventet in (('unknown', True), ('Luxury', True), ('Normal', False), ('Economy', False)):
            S('select.cm', tilstand, CM)
            assert Template(hvis, hass).async_render(parse_result=True) is ventet and data['option'] == 'Normal', (tilstand, hvis)
    finally:
        dt_util.now = ur
    await hass.async_stop(force=True)
    print('Varmt vand ved soloverskud: fuldt batteri, N min uafbrudt (dip/ukendt = forfra), blød bindestreg i boost-valget: OK')

asyncio.run(main())
