# 1.1.5: vagt mod en frossen fasemåler (fasevagt.frossen). Står alle tre fase-effekter helt stille i 15 min, mens Wattlas styrer strøm
# (netladning, salg, forbruger, lader), er fasemålingen ukendt: ingen netladning (reguler), forbrugeren slukkes/startes ikke, en besked
# (binary_sensor.emhass_ui_fase_frossen) – og tilbage, så snart et tal ændrer sig. 0 W på alle tre (ingen strømtænger) og en stille nat
# uden styring giver ingen alarm. Fundet én gang holder den (ingen start/stop hver runde). Elmåleren: kun advarslen (den kan kun stoppe).
# Kør: python tests/test_fase_frossen.py
import asyncio
from datetime import datetime
from tvillingtest import ny_hass
from custom_components.wattlas import fasevagt as FV, forbrugere as FB, reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util

SENSOR = next(b for b in FV.SENSORER if b.noegle == 'emhass_ui_fase_frossen')


async def main():
    hass = await ny_hass()
    nu = datetime(2030, 1, 15, 1, 0, 0, tzinfo=dt_util.get_default_time_zone())
    ur, dt_util.now = dt_util.now, (lambda tz=None: nu)
    t = nu.timestamp()

    def S(e, x, a=None, siden=0):
        hass.states.async_remove(e)  # (så "siden" altid gælder – også for samme tilstand)
        hass.states.async_set(e, str(x), a or {}, timestamp=t - siden)
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on'),
                 ('sensor.emhass_m_battery_soc', 40), ('number.wattlas_maks_ladeeffekt_w', 10000), ('number.wattlas_maks_afladeeffekt_w', 10000),
                 ('number.wattlas_maks_eksport_w', 10000), ('number.wattlas_maks_netimport_w', 11000), ('number.wattlas_maks_netladeeffekt_w', 8000),
                 ('number.wattlas_import_graense_w', 11000), ('number.wattlas_fase_graense_a', 25), ('number.wattlas_reserve', 15),
                 ('sensor.emhass_m_battery_voltage', 52), ('sensor.emhass_solproduktion_samlet', 0), ('number.wattlas_maks_ladestroem_a', 200),
                 ('sensor.wattlas_maks_ladestroem', 200), ('number.wattlas_maks_netladestroem_a', 160), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'),
                 ('sensor.wattlas_aktiv_regel', 'ingen'), ('binary_sensor.wattlas_elbil_hold', 'off'), ('sensor.emhass_m_grid_out_total_power', 1500),
                 ('sensor.emhass_m_load_w_totalpower', 1500), ('sensor.emhass_m_battery_output_w_power', 0), ('number.wattlas_lader_reserve', 0)):
        S(e, v)
    S('switch.wattlas_netladning', 'off', siden=3600)  # (de 10 min efter et stop er gået)
    S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - 60).isoformat(), {'schema': 1, 'rows': [[(t // 1800) * 1800, -8000, 9000, 100]]})
    S('datetime.emhass_plan_tid', dt_util.utc_from_timestamp(t - 60).isoformat())

    def faser(w, siden, v=230):
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_grid_current_v_l{i}', v); S(f'sensor.emhass_m_external_ct_w_l{i}', w[i - 1], siden=siden)
    b = lambda: RG.beslut(Laeser(hass))  # noqa: E731

    def sensor():  # binary_sensor.emhass_ui_fase_frossen, som den regnes hvert minut
        v, a, ok = SENSOR.beregn(Laeser(hass))
        assert ok and 'forklaring' in a and '15 minutter' in a['forklaring'], a
        return v

    # 1) frisk måling: netladning som før
    faser((500, 600, 700), 0)
    v = b()
    assert v['fase_ok'] is True and v['netladning'] is True, v
    # 2) en stille nat uden styring (lav last, intet ændret i 16 min): ingen alarm, netladningen må starte (den første runde med styring stopper)
    faser((3, 2, 11), 960)
    assert sensor() is False and b()['netladning'] is True, 'stille nat uden styring: ingen falsk alarm'
    # 3) netladningen kører, og alle tre har stået stille i 15 min (900 s): ukendt = ingen netladning + besked
    S('switch.wattlas_netladning', 'on', siden=60)
    faser((1200, 900, 1100), 899)
    assert sensor() is False and b()['fase_ok'] is True, 'under 15 min: som før'
    faser((1200, 900, 1100), 900)
    v = b()
    assert sensor() is True and v['fase_ok'] is False and v['netladning'] is False, ('frossen under netladning: stop', v['fase_ok'], v['netladning'])
    # 4) fundet: holder, selv om netladningen nu er stoppet (ingen start/stop hver runde – heller ikke de 10 min efter stoppet)
    S('switch.wattlas_netladning', 'off', siden=3600)
    for i, x in ((1, 1200), (2, 900), (3, 1100)):  # måleren melder stadig (samme tal, nyt last_reported) – det er ingen ændring
        hass.states.async_set(f'sensor.emhass_m_external_ct_w_l{i}', str(x), {}, timestamp=t)
    assert sensor() is True and b()['netladning'] is False, 'fundet holder, til et tal ændrer sig'
    # 5) ét tal ændrer sig: tilbage straks
    S('sensor.emhass_m_external_ct_w_l2', 905)
    v = b()
    assert sensor() is False and v['fase_ok'] is True and v['netladning'] is True, ('ændret: tilbage', v['fase_ok'], v['netladning'])
    # 6) 0 W på alle tre (ingen strømtænger) under netladning: ingen alarm (kan ikke skelnes fra en frossen 0 – står i svigt-tabellen)
    S('switch.wattlas_netladning', 'on', siden=60)
    faser((0, 0, 0), 3600)
    assert sensor() is False and b()['fase_ok'] is True, '0 W på alle tre: ingen alarm'
    faser((0, 0, 40), 3600)
    assert sensor() is True and b()['fase_ok'] is False, 'kun alle tre 0 er undtaget'
    # 7) en måling, der mangler eller ikke er et tal: ikke "stille" (ingen besked) – men stoppet som en manglende måling (som før)
    for x in ('unavailable', 'unknown'):
        faser((1200, 900, 1100), 3600); S('sensor.emhass_m_external_ct_w_l3', x, siden=3600)
        assert FV.frossen(Laeser(hass)) is False and b()['fase_ok'] is False, x
    # 8) de andre former for styring tæller også: forbrugeren kører, laderen har en ordre, salget kører (fasevagt._styrer)
    S('switch.wattlas_netladning', 'off', siden=3600)
    faser((1200, 900, 1100), 1000)
    assert FV.frossen(Laeser(hass)) is False
    S('sensor.wattlas_lader', 'lader', {'ordre_a': 10})
    assert FV.frossen(Laeser(hass)) is True, 'laderen har en ordre'
    S('sensor.wattlas_lader', 'venter', {'ordre_a': 0})
    assert FV.frossen(Laeser(hass)) is True, 'fundet: holder'
    hass.data.pop(FV._HUSKET)  # (glemt – så prøves næste slags styring for sig)
    S('switch.wattlas_forbruger2_aktiv', 'on'); S('text.wattlas_forbruger2_entitet', 'switch.vp'); S('switch.vp', 'on')
    assert FV.frossen(Laeser(hass)) is True, 'forbrugeren kører'
    S('switch.vp', 'off'); hass.data.pop(FV._HUSKET)
    assert FV.frossen(Laeser(hass)) is False
    # review 3: varmtvandet er det eneste, Wattlas styrer (en boost står, eller målet er hævet)
    from custom_components.wattlas import varmtvand as VV
    for e, v, tom in ((VV.FOER, 'Normal', ''), (VV.GEMT, 48, 0)):
        S(e, v)
        assert FV.frossen(Laeser(hass)) is True, ('varmtvandet styrer', e)
        S(e, tom); hass.data.pop(FV._HUSKET)
        assert FV.frossen(Laeser(hass)) is False, e
    # sensorens kilder: faserne og styringen (genberegnes også hvert minut)
    k = set(SENSOR.kilder(Laeser(hass)))
    assert set(FV.CT) <= k and {'switch.wattlas_netladning', 'sensor.wattlas_lader', 'switch.wattlas_forbruger2_aktiv', 'switch.vp'} <= k and SENSOR.minut, k
    from custom_components.wattlas import statusbeskeder as SB, kilder as KI
    assert FV.FROSSEN in SB.PROBLEMER and FV.FROSSEN in KI.ALARMER  # beskeden og Wattlas problem
    print('Frossen fasemåler: stop ved 15 min stille under styring, tilbage ved ændring, fundet holder (også uden sensoren), ingen alarm ved 0 W / stille nat: OK')

    # 9) forbrugeren: en kørende slukkes, en hvilende starter ikke, når fasemålingen står stille – og starter, når den ændrer sig
    kald = []

    async def taend(call):
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        kald.append((call.service, e)); S(e, 'on' if call.service == 'turn_on' else 'off')
    for tj in ('turn_on', 'turn_off'):
        hass.services.async_register('homeassistant', tj, taend)
    hass.services.async_register('logbook', 'log', lambda call: None)
    hass.services.async_register('number', 'set_value', lambda call: None)
    for e, v in (('switch.wattlas_forbruger2_aktiv', 'off'), ('switch.wattlas_forbruger1_aktiv', 'on'), ('text.wattlas_forbruger1_entitet', 'switch.f1'),
                 ('number.wattlas_forbruger1_timer', 5), ('number.wattlas_forbruger1_koert', 0), ('number.wattlas_forbruger1_effekt', 1000),
                 ('number.wattlas_forbruger1_faser', 1), ('number.wattlas_forbruger1_reserve', 0), ('binary_sensor.emhass_ui_planfejl', 'off'),
                 ('binary_sensor.emhass_ui_datafejl', 'off'), ('binary_sensor.wattlas_forbruger1_overbelaster', 'off'),
                 ('binary_sensor.wattlas_forbruger1_over_regulering', 'off'), ('sensor.wattlas_forbrugere_effekt', 0)):
        S(e, v)
    S('sensor.p_deferrable0', 1000, siden=60)
    S('switch.f1', 'on', siden=3600)
    faser((1200, 900, 1100), 1000)
    await FB.trin(hass, 1)
    assert ('turn_off', 'switch.f1') in kald, ('kører på en stille måling: slukket', kald)
    S('switch.f1', 'off', siden=3600); kald.clear()
    await FB.trin(hass, 1)
    assert kald == [], ('starter ikke på en stille måling (fundet ved stoppet – uden sensoren)', kald)
    S('sensor.emhass_m_external_ct_w_l1', 1210)
    await FB.trin(hass, 1)
    assert kald == [('turn_on', 'switch.f1')], ('ændret: starter igen', kald)
    print('Frossen fasemåler: forbrugeren slukkes og starter ikke, til målingen ændrer sig: OK')

    # 10) elmåleren (faseværnet): melder, men står stille under styring = advarslen "svarer ikke" (værnet kan kun stoppe – ingen lås)
    S('switch.f1', 'off'); S('switch.wattlas_forbruger1_aktiv', 'off')
    for i in (1, 2, 3):
        S(f'text.wattlas_elmaaler_l{i}', f'sensor.m{i}'); S(f'sensor.m{i}', 5 + i, {'unit_of_measurement': 'A'}, siden=1000)
        hass.states.async_set(f'sensor.m{i}', str(5 + i), {'unit_of_measurement': 'A'}, timestamp=t)  # melder lige nu, samme tal
        assert hass.states.get(f'sensor.m{i}').last_changed.timestamp() == t - 1000
    fejl = lambda: FV.maaler_fejl(Laeser(hass))[0]  # noqa: E731
    assert fejl() is False, 'stille uden styring: ingen advarsel'
    S('switch.wattlas_netladning', 'on', siden=60)
    assert fejl() is True, 'stille under netladning: advarsel'
    S('sensor.m2', 9, {'unit_of_measurement': 'A'})
    assert fejl() is False, 'ændret: ingen advarsel'
    print('Frossen elmåler: advarslen under styring: OK')
    dt_util.now = ur
    await hass.async_stop(force=True)

asyncio.run(main())
