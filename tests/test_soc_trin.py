# 1.1.4 planen midt i et trin (bestilling.soc_trin + basis): EMHASS og den lette hjerne regner trin 0 som en hel halv time fra soc_init (række i =
# SOC ved trinnets slutning). Målt: med 5 min tilbage af en netladning viste række 0 næsten fuldt og intet i næste trin – batteriet nåede ikke
# derop. Nu trækkes soc_init tilbage med det, det igangværende trins plan flytter batteriet i den forløbne tid, så række 0 = nuværende SOC +
# effekten i resten af trinnet. Grænserne regnes af den målte SOC; soc_init klippes til [bund, højeste]. Prøvet gennem basis → den lette hjerne.
# Kør: python tests/test_soc_trin.py
import asyncio, importlib.util, pathlib, sys
from datetime import datetime, timedelta
from tvillingtest import ny_hass
from custom_components.wattlas import bestilling as BE
from homeassistant.util import dt as dt_util

_s = importlib.util.spec_from_file_location('lethjerne_t', pathlib.Path(__file__).parent.parent / 'custom_components/wattlas/lethjerne.py')
LH = importlib.util.module_from_spec(_s); sys.modules['lethjerne_t'] = LH; _s.loader.exec_module(LH)
Z = dt_util.get_default_time_zone


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    for k, v in (('reserve', 15), ('maks_soc', 95), ('slut_soc', 30), ('batteri_kwh', 30), ('maks_netimport_w', 11000), ('max_net_kw', 0),
                 ('slid', 0.25), ('maks_eksport_w', 9000)):
        S(f'number.wattlas_{k}', str(v))
    slot = datetime(2030, 1, 15, 4, 30, tzinfo=Z())
    start = slot.timestamp()
    ur, nu = dt_util.now, [slot]
    dt_util.now = lambda tz=None: nu[0]
    L = BE.Laeser(hass)

    def ved(min_, p0, slot_ts=start):
        nu[0] = slot + timedelta(minutes=min_)
        S('sensor.emhass_planvalg', 'Frisk', {'row': [slot_ts, p0, 0, 80]} if p0 is not None else {'row': []})

    # 1) soc_trin som tal: ladning (P < 0) trækkes tilbage med × 0,95, afladning (P > 0) frem med ÷ 0,95; ellers uændret
    ved(25, -6000)
    assert abs(BE.soc_trin(L, 89, start) - (89 - 6000 * .95 * (25 / 60) / 30000 * 100)) < 1e-9
    ved(20, 6000)
    assert abs(BE.soc_trin(L, 60, start) - (60 + 6000 / .95 * (20 / 60) / 30000 * 100)) < 1e-9
    for p0, slot_ts, min_ in ((None, start, 20), (-6000, start - 1800, 20), (-6000, start + 1800, 20), ('x', start, 20), (-6000, start, 0)):
        ved(min_, p0, slot_ts)
        assert BE.soc_trin(L, 70, start) == 70, (p0, slot_ts, min_)
    ved(20, -6000)
    S('number.wattlas_batteri_kwh', '0')
    assert BE.soc_trin(L, 70, start) == 70, 'ukendt kapacitet: uændret'
    S('number.wattlas_batteri_kwh', '30')
    print('soc_trin: ladning/afladning i den forløbne tid, andet trin/ingen række/ukendt = uændret: OK')

    # 2) basis: uden soc_init som før; soc_init klippes til [bund, højeste], og grænserne regnes af den målte SOC
    prog = {'intervaller': 8, 'pv': [0] * 8, 'koeb': [1.0] * 8, 'salg': [0.5] * 8}
    b = lambda soc, si=None: BE.basis(L, prog, soc, 95, 6000, 6000, si)  # noqa: E731
    assert b(50) == BE.basis(L, prog, 50, 95, 6000, 6000)
    assert b(50, 40)['soc_init'] == .40 and b(50, 40)['battery_minimum_state_of_charge'] == .15
    assert b(20, 8)['soc_init'] == .15, 'under bunden: bunden'
    assert b(93, 99)['soc_init'] == .95 and b(97, 99)['soc_init'] == .97, 'over højeste: højeste (eller målt, hvis den er over)'
    assert b(10, 2)['soc_init'] == .10 and b(10, 2)['battery_minimum_state_of_charge'] == .10, 'under reserven: holdes'
    print('basis: som før uden soc_init; klippet til bund og højeste: OK')

    # 3) det målte forløb gennem basis → den lette hjerne: billig 04:30–06:00, dyr bagefter, ladning med 6 kW; 25 min inde i trinnet, SOC 89 %
    def plan(soc, min_, p0, koeb, salg=None, laast=True, pmax=6000):
        ved(min_, p0)
        n = len(koeb)
        pr = {'intervaller': n, 'pv': [0] * n, 'koeb': koeb, 'salg': salg or [0.3] * n}
        d = {**BE.basis(L, pr, soc, 95, pmax, pmax, BE.soc_trin(L, soc, start)), 'load_forecast_method': 'list', 'load_power_forecast': [4000] * n}
        d['set_nodischarge_to_grid'] = laast
        gl = {**d, 'soc_init': BE.basis(L, pr, soc, 95, pmax, pmax)['soc_init']}
        return LH.optimer(d, start), LH.optimer(gl, start), d

    def gyldig(p, d):  # det, planens kontrol (plan.kandidat) og reguleringens grænser kræver
        for i in range(len(p['soc'])):
            assert 5 <= p['soc'][i] <= d['battery_maximum_state_of_charge'] * 100 + 1e-6, (i, p['soc'][i])
            assert -d['battery_charge_power_max'] - 1 <= p['p_batt'][i] <= d['battery_discharge_power_max'] + 1, (i, p['p_batt'][i])
            assert -d['maximum_power_to_grid'] - 1 <= p['p_grid'][i] <= d['maximum_power_from_grid'] + 1, (i, p['p_grid'][i])

    billig = [1.0, 1.1, 1.2] + [3.0] * 13
    ny, gl, d = plan(89, 25, -6000, billig)
    gyldig(ny, d), gyldig(gl, d)
    rigtig = 89 + 6000 * .95 * (5 / 60) / 30000 * 100  # 90,58 %: SOC ved 05:00, hvis der lades med 6 kW i de sidste 5 min
    assert gl['soc'][0] > 94.9 and gl['p_batt'][1] > -100, ('før: række 0 fuld, ingen ladning 05:00', gl['soc'][:3], gl['p_batt'][:3])
    assert abs(ny['soc'][0] - rigtig) < .01 and ny['p_batt'][1] < -1000 and max(ny['soc']) <= 95, (ny['soc'][:3], ny['p_batt'][:3])
    print(f"Målt forløb: række 0 {gl['soc'][0]} → {ny['soc'][0]} % (rigtigt {rigtig:.2f}), ladning 05:00 {gl['p_batt'][1]} → {ny['p_batt'][1]} W: OK")

    # 4) salg (afladning i trinnet): række 0 = nuværende − resten; planen sælger ikke mere, end batteriet har
    ny, gl, d = plan(60, 20, 6000, [2.0] * 16, salg=[5.0] * 2 + [0.1] * 14, laast=False)
    gyldig(ny, d), gyldig(gl, d)
    assert abs(d['soc_init'] * 100 - (60 + 6000 / .95 * (20 / 60) / 30000 * 100)) < 1e-9 and ny['p_batt'][0] > 3000, (d['soc_init'], ny['p_batt'][:3])
    assert gl['soc'][0] < ny['soc'][0] < 60, ('før: planen troede, batteriet blev tømt 20 min mere', gl['soc'][0], ny['soc'][0])
    # 5) tomt batteri (ved reserven, ladning i gang): soc_init klippes til bunden – aldrig under (shortcut i soc_trin)
    ny, gl, d = plan(16, 20, -6000, billig)
    gyldig(ny, d)
    assert d['soc_init'] == .15 and ny['soc'][0] <= gl['soc'][0], (d['soc_init'], ny['soc'][0], gl['soc'][0])
    # 6) fuldt batteri: intet at trække tilbage over højeste; planen lader ikke over
    ny, gl, d = plan(95, 20, 0, billig)
    gyldig(ny, d)
    assert d['soc_init'] == .95 and ny['soc'] == gl['soc']
    ny, gl, d = plan(94, 25, -6000, billig)
    gyldig(ny, d)
    assert max(ny['soc']) <= 95 and ny['soc'][0] <= 95
    # 7) negativ pris (ladning betaler sig): gyldig, aldrig over højeste
    ny, gl, d = plan(50, 15, -6000, [-0.5] * 4 + [2.0] * 12)
    gyldig(ny, d)
    assert abs(ny['soc'][0] - (50 + 6000 * .95 * (15 / 60) / 30000 * 100)) < .01, ny['soc'][:3]
    # 8) planen skifter midt i trinnet (gemt: ingen ladning – ny: ladning): som før (shortcut: rettes i den næste plan 5 min senere)
    ny, gl, d = plan(70, 20, 0, billig)
    assert d['soc_init'] == .70 and ny['soc'] == gl['soc']
    print('Salg, tomt (klippet til bunden), fuldt, negativ pris, planskift midt i trinnet (som før): gyldige planer: OK')

    # 9) reguleringen med den lavere række 0: netladningen står til trinnets slutning (målet rundes op til hele 5 %, og række 0 ligger over
    # den målte SOC, så længe der lades), og programmets SOC er over den målte – rampen (+10 A/30 s) starter ikke forfra ved trinskiftet
    from custom_components.wattlas import reguler as RG
    nu[0] = slot + timedelta(minutes=25)
    t = nu[0].timestamp()
    for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('switch.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                 ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on'),
                 ('number.wattlas_maks_ladeeffekt_w', 6000), ('number.wattlas_maks_afladeeffekt_w', 6000), ('number.wattlas_maks_netladeeffekt_w', 6000),
                 ('number.wattlas_import_graense_w', 17000), ('number.wattlas_fase_graense_a', 25), ('sensor.emhass_m_battery_voltage', 52),
                 ('sensor.emhass_solproduktion_samlet', 0), ('number.wattlas_maks_ladestroem_a', 200), ('sensor.wattlas_maks_ladestroem', 200),
                 ('number.wattlas_maks_netladestroem_a', 160), ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'),
                 ('binary_sensor.wattlas_elbil_hold', 'off'), ('sensor.emhass_m_grid_out_total_power', 10000), ('sensor.emhass_m_load_w_totalpower', 4000),
                 ('sensor.emhass_m_battery_output_w_power', -6000), ('number.wattlas_netladestroem', 110), ('switch.wattlas_netladning', 'on')):
        S(e, str(x))
    for i in (1, 2, 3):
        S(f'sensor.emhass_m_grid_current_v_l{i}', '230'); S(f'sensor.emhass_m_external_ct_w_l{i}', '3333', timestamp=t)  # (prøvens ur – 1.1.5 fasevagt.frossen)
    S('datetime.emhass_plan_tid', dt_util.utc_from_timestamp(t - 60).isoformat())
    n = 0
    for soc in (15, 40, 50, 89, 90, 94):
        for p0 in (-500, -2000, -6000):
            for min_ in (5, 10, 15, 20, 25):
                nu[0] = slot + timedelta(minutes=min_)
                t = nu[0].timestamp()
                ved(min_, p0)
                pr = {'intervaller': 4, 'pv': [0] * 4, 'koeb': billig[:4], 'salg': [.3] * 4}
                si = BE.basis(L, pr, soc, 95, 6000, 6000, BE.soc_trin(L, soc, start))['soc_init'] * 100
                maal = round(min(95, si - p0 * .95 * .5 / 30000 * 100), 2)  # (række 0, når planen beholder effekten: EMHASS' regel, afsnit 3)
                if maal <= soc:  # (fuldt: intet at regulere)
                    continue
                S('sensor.emhass_m_battery_soc', str(soc))
                S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - 60).isoformat(), {'schema': 1, 'rows': [[start, p0, -p0 + 4000, maal]]})
                v = RG.beslut(BE.Laeser(hass))
                assert v['netladning'] is True and RG._kap(float(v['maal']), True) > soc, (soc, p0, min_, maal, v['netladning'], v['maal'])
                n += 1
    assert n > 40, n
    print(f'Reguleringen: netladningen står til trinnets slutning, programmets SOC over den målte ({n} tilfælde): OK')
    dt_util.now = ur
    await hass.async_stop(force=True)


asyncio.run(main())
