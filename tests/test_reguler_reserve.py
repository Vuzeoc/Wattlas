# Audit 4/12 C6: laderens reserve (netladningen viger for bilen) gælder i 5 min efter sidste *melding* – laderen melder den igen hvert trin, mens
# den er over 0, så en sky-lader, der først hæves efter 15 min med plads, ikke mister pladsen undervejs. De 300 s (en død lader-styring) står.
# Kør: python tests/test_reguler_reserve.py
import asyncio
from datetime import datetime, timedelta
from tvillingtest import ny_hass
from custom_components.wattlas import reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    nu = datetime(2030, 1, 15, 1, 0, 0, tzinfo=dt_util.get_default_time_zone())
    ur, dt_util.now = dt_util.now, (lambda tz=None: nu)
    t = nu.timestamp()

    def S(e, x, a=None, siden=0):
        hass.states.async_set(e, str(x), a or {}, timestamp=t - siden)
    for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on'),
                 ('sensor.emhass_m_battery_soc', 40), ('number.wattlas_maks_ladeeffekt_w', 10000), ('number.wattlas_maks_afladeeffekt_w', 10000),
                 ('number.wattlas_maks_eksport_w', 10000), ('number.wattlas_maks_netimport_w', 11000), ('number.wattlas_maks_netladeeffekt_w', 8000),
                 ('number.wattlas_import_graense_w', 11000), ('number.wattlas_fase_graense_a', 25), ('number.wattlas_reserve', 15),
                 ('sensor.emhass_m_battery_voltage', 52), ('sensor.emhass_solproduktion_samlet', 0), ('number.wattlas_maks_ladestroem_a', 200),
                 ('sensor.wattlas_maks_ladestroem', 200), ('number.wattlas_maks_netladestroem_a', 160), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'),
                 ('sensor.wattlas_aktiv_regel', 'ingen'), ('binary_sensor.wattlas_elbil_hold', 'off'), ('sensor.emhass_m_grid_out_total_power', 1500),
                 ('sensor.emhass_m_load_w_totalpower', 1500), ('sensor.emhass_m_battery_output_w_power', 0), ('switch.wattlas_netladning', 'off')):
        S(e, v)
    S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - 60).isoformat(), {'schema': 1, 'rows': [[(t // 1800) * 1800, -8000, 9000, 100]]})
    S('datetime.emhass_plan_tid', dt_util.utc_from_timestamp(t - 60).isoformat())
    for i in (1, 2, 3):
        S(f'sensor.emhass_m_grid_current_v_l{i}', 230); S(f'sensor.emhass_m_external_ct_w_l{i}', 500)
    budget = lambda: float(RG.beslut(Laeser(hass))['ladebudget_w'])  # noqa: E731
    S('number.wattlas_lader_reserve', 0, siden=3600)
    uden = budget()
    S('number.wattlas_lader_reserve', 3000, siden=900)  # sat for 15 min siden …
    assert budget() == uden, 'en reserve, der ikke er meldt i 5 min, gælder ikke (en død lader-styring)'
    S('number.wattlas_lader_reserve', 3000, siden=10)    # … og meldt igen for 10 s siden (samme tal: last_changed er stadig 15 min gammel)
    assert hass.states.get('number.wattlas_lader_reserve').last_changed.timestamp() == t - 900
    assert budget() == 11000 - 1500 - 3000 < uden, (budget(), uden)  # (importloftet − nettet − reserven)
    # valgt 6/12 (audit C): en lader, der er offline med ordre 0 A, melder ingen reserve mere (før 3 × 16 A × 230 V = 11040 W, test_lader_ha) –
    # så får netladningen plads …
    hass.states.async_remove('switch.wattlas_netladning'); S('switch.wattlas_netladning', 'off', siden=3600)  # (de 10 min efter et stop er gået)
    S('number.wattlas_lader_reserve', 11040, siden=10)
    v = RG.beslut(Laeser(hass))
    assert float(v['ladebudget_w']) == 0 and v['netladning'] is False, ('med reserven: ingen netladning', v['ladebudget_w'], v['netladning'])
    S('number.wattlas_lader_reserve', 0, siden=10)
    v = RG.beslut(Laeser(hass))
    assert float(v['ladebudget_w']) == uden == 8000 / 1 and v['netladning'] is True and float(v['ladeamp']) >= 5, ('uden reserven: netladningen får plads', v['ladebudget_w'], v['netladning'], v['ladeamp'])
    # … men fasegrænsen og importloftet gælder stadig: en fase ved grænsen (25 A × 230 V) eller nettet ved importloftet giver ingen netladning
    S('sensor.emhass_m_external_ct_w_l2', 25 * 230)
    v = RG.beslut(Laeser(hass))
    assert float(v['ladebudget_w']) == 0 and v['netladning'] is False, ('fasegrænsen holder uden reserven', v['ladebudget_w'])
    S('sensor.emhass_m_external_ct_w_l2', 25 * 230 - 300)  # 300 W plads på den værste fase = 900 W til batteriet
    assert float(RG.beslut(Laeser(hass))['ladebudget_w']) == 900, RG.beslut(Laeser(hass))['ladebudget_w']
    S('sensor.emhass_m_external_ct_w_l2', 500); S('sensor.emhass_m_grid_out_total_power', 11000)
    v = RG.beslut(Laeser(hass))
    assert float(v['ladebudget_w']) == 0 and v['netladning'] is False, ('importloftet holder uden reserven', v['ladebudget_w'])
    S('sensor.emhass_m_grid_out_total_power', 1500)
    dt_util.now = ur
    await hass.async_stop(force=True)
    print('Laderens reserve gælder 5 min efter sidste melding (ikke ændring); uden reserve gælder fasegrænsen og importloftet stadig: OK')

asyncio.run(main())
