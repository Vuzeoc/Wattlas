# Fuzz af reguleringens beslutning (reguler.beslut): vilkårligt affald i alt, den læser (tomme, nan, inf, 1e400, komma-tal, tekst, manglende
# entiteter, ødelagte planrækker og egenskaber). Reglerne:
#  1. ingen undtagelse (så stod reguleringen stille – vagten ville stoppe styringen, men det er en fejl)
#  2. netladning udføres (netladning og drift_ok – ellers kører koer selvforbrug) kun, når de data, den bygger på, er gyldige: friske data, PV-måling, tre faser med tal og 210–250 V, batterispænding
#     45–58 V, en gyldig planrække og mindst 5 A – og ladestrømmen er altid et endeligt tal (den skrives kun ved netladning)
# Kør: python tests/test_fuzz_reguler.py
import asyncio, math, random, re
from datetime import datetime
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util

AFFALD = ('', ' ', 'nan', 'inf', '-inf', '1e400', '5,5', 'None', 'true', 'unknown', 'unavailable', 'x', '9' * 250)
TAL = ('0', '5', '20', '49.5', '52.4', '80', '100', '230', '231', '800', '1500', '4000', '11000', '16', '25', '-2000', '-4000')


def _ok(x, lo=-math.inf, hi=math.inf):
    try:
        f = float(x)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(f) and lo <= f <= hi


async def main():
    hass = await ny_hass()
    rnd = random.Random(1205)
    v = rnd.choice
    navne = sorted(set(re.findall(r'"((?:sensor|binary_sensor|switch|number|input_number|input_boolean|input_select|input_datetime|text)\.[a-z0-9_]+)"',
                                  (REPO / 'custom_components/wattlas/reguler.py').read_text(encoding='utf-8'))))
    navne += [f'sensor.emhass_m_{x}_l{i}' for x in ('external_ct_w', 'grid_current_v') for i in (1, 2, 3)]
    navne += [f'{d}.wattlas_forbruger{i}_{k}' for i in (1, 2, 3) for d, k in (('input_number', 'reserve'), ('text', 'entitet'))]
    ur = dt_util.now
    n = {'kørt': 0, 'netladning': 0, 'stop': 0}
    for runde in range(8000):
        nu = datetime(2030, 1, 15, v((1, 2, 3, 13, 22)), rnd.randint(0, 59), 5, tzinfo=dt_util.get_default_time_zone())
        dt_util.now = lambda tz=None, n_=nu: n_
        t = nu.timestamp()
        slot = (t // 1800) * 1800
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        pæn = rnd.random() < .6
        for e in navne:
            if rnd.random() < (.02 if pæn else .1):
                continue
            x = v(TAL) if pæn and rnd.random() < .93 else v(AFFALD + TAL)
            if (e.startswith(('number.wattlas_', 'input_number.', 'sensor.emhass_m_')) and not e.startswith(('number.wattlas_netladestroem', 'number.wattlas_program_'))):
                # Wattlas' egne tal-indstillinger har grænser i HA, og målingerne er et endeligt tal eller utilgængelige (test_fuzz_kanal) –
                # affald kan komme fra kanalens mellemled og alt udefra
                x = v(TAL + ('unknown', 'unavailable'))
            if e.startswith(('binary_sensor.', 'switch.', 'input_boolean.')):
                x = 'on' if pæn and rnd.random() < .97 else v(('on', 'off', 'unknown', '', 'x'))
            attr = {'max': v((160, 100, None, 'x', math.nan)), 'step': v((1, 5, 0, None, -1, 'x'))} if e == 'number.wattlas_netladestroem' else {}
            if e.startswith('sensor.emhass_m_grid_current_v') and pæn:
                x = v(('230', '231.5', '228'))
            if e == 'sensor.emhass_m_battery_voltage' and pæn:
                x = v(('52.4', '51'))
            hass.states.async_set(e, x, attr, timestamp=t - v((5, 60, 700)))
        raekke = [slot, v((-4000, -2500.5, 'x', None, math.nan)) if not pæn else -4000, v((6000, 'x', None)) if not pæn else 6000, 90 if pæn else v((90, 'x', 200))]
        hass.states.async_set('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - 60).isoformat(),
                              {'schema': 1 if pæn else v((1, 2, 'x', None)), 'rows': [raekke] if pæn else v(([raekke], [raekke, raekke], 'x', None, [[1]], [raekke]))})
        for e, x in (('number.wattlas_maks_ladeeffekt_w', '10000'), ('number.wattlas_maks_afladeeffekt_w', '10000'),
                     ('number.wattlas_maks_eksport_w', '10000'), ('number.wattlas_maks_netimport_w', '11000')):
            if pæn:
                hass.states.async_set(e, x)
        if pæn and rnd.random() < .5:  # (et realistisk anlæg, så netladning faktisk kan vælges – affaldet kommer stadig andre steder fra)
            for e, x in (('number.wattlas_import_graense_w', '11000'), ('number.wattlas_fase_graense_a', '25'), ('number.wattlas_maks_netladeeffekt_w', '5000'),
                         ('number.wattlas_maks_netladestroem_a', '100'), ('sensor.wattlas_maks_ladestroem', '100'), ('number.wattlas_maks_ladestroem_a', '100'),
                         ('sensor.emhass_m_battery_soc', v(('20', '49.5'))), ('sensor.emhass_m_grid_out_total_power', '800'),
                         *((f'sensor.emhass_m_external_ct_w_l{i}', v(('300', '800'))) for i in (1, 2, 3))):
                hass.states.async_set(e, x, {'max': 160, 'step': 1} if e == 'number.wattlas_netladestroem' else {}, timestamp=t)  # (prøvens ur – 1.1.5: ellers stod faserne stille i år)
        hass.states.async_set('sensor.wattlas_aktiv_regel', v(('ingen', 'lad', 'x', '')), {'soc': v((80, 'x', None, math.inf))})
        hass.states.async_set('binary_sensor.wattlas_storm', v(('off', 'on', 'x')), {'fra': v((None, 'x', nu.isoformat(), 5))})
        hass.states.async_set('input_datetime.emhass_sidst_fuld', v(('2029-12-01', 'x', '', 'unknown')))
        b = RG.beslut(Laeser(hass))  # 1
        if b is None:
            n['stop'] += 1
            continue
        n['kørt'] += 1
        la = b['ladeamp']
        assert _ok(la), (runde, 'ladestrøm', la)  # (kan være negativ med et negativt loft – men skrives kun ved netladning, der kræver ≥ 5 A)
        if b['netladning'] and b['drift_ok']:  # 2 (koer udfører kun netladning med drift_ok – ellers selvforbrug)
            st = lambda e: hass.states.get(e).state if hass.states.get(e) else None  # noqa: E731
            assert st('binary_sensor.emhass_ui_data_frisk') == 'on' and st('binary_sensor.wattlas_pv_maaling_ok') == 'on', (runde, 'flag')
            assert all(_ok(st(f'sensor.emhass_m_external_ct_w_l{i}')) and _ok(st(f'sensor.emhass_m_grid_current_v_l{i}'), 210, 250) for i in (1, 2, 3)), (runde, 'faser')
            assert _ok(st('sensor.emhass_m_battery_voltage'), 45, 58), (runde, 'batterispænding')
            assert b['selected']['valid'] and float(la) >= 5, (runde, 'plan/ladestrøm', b['selected'], la)
            n['netladning'] += 1
    dt_util.now = ur
    assert n['netladning'] > 100 and n['kørt'] > 1000, n
    # sikkerhedsnettet: fejler beregningen alligevel, går inverteren straks i selvforbrug, og fejlen sendes videre (runden tæller ikke)
    kald = []
    for d, s in (('script', 'emhass_selvforbrug'), ('input_boolean', 'turn_off')):
        hass.services.async_register(d, s, lambda c, d=d, s=s: kald.append(f'{d}.{s}'))
    # (de gamle scripts og hjælpere findes her: kernen bruger dem, som før genstarten efter en opdatering)
    hass.states.async_set('script.emhass_selvforbrug', 'off'); hass.states.async_set('input_boolean.emhass_plan_gyldig', 'on')
    gl, RG.beslut = RG.beslut, lambda L: 1 / 0
    try:
        await RG.koer(hass)
        raise AssertionError('fejlen skulle sendes videre')
    except ZeroDivisionError:
        pass
    finally:
        RG.beslut = gl
    assert kald == ['input_boolean.turn_off', 'script.emhass_selvforbrug'], kald
    await hass.async_stop(force=True)
    print(f'Fuzz af reguleringens beslutning: OK ({n})')


asyncio.run(main())
