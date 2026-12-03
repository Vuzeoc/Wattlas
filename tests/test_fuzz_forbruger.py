# Fuzz af en fleksibel forbrugers tik (forbrugere.trin) – den tænder og slukker en rigtig kontakt. Tilfældige tilstande (også ukendte,
# manglende og affald), forbruger 1, de andre slukket. Reglerne:
#  1. den tænder kun, når alt er gyldigt: friske data, plads på den værste fase og under importloftet med forbrugerens effekt lagt til,
#     mindst 10 min hvile, styringen har overtaget, ingen planfejl, en frisk plan (> 50 W, < 12 min) og timer tilbage
#  2. kører den, slukker den ved overbelastning, datafejl, planfejl eller når styringen er slået fra
#  3. en ukendt fase-/netmåling tænder aldrig (regnes som 99999 W)
#  4. reserven, reguleringen læser, er et endeligt tal ≥ 0
# Kør: python tests/test_fuzz_forbruger.py
import asyncio, math, random
from datetime import datetime
from tvillingtest import ny_hass
from custom_components.wattlas import forbrugere as FB
from homeassistant.util import dt as dt_util

AFFALD = ('unknown', 'unavailable', '', 'x', 'nan')  # (nan: sammenligningen er vendt, så den giver ingen plads)
# inf/1e400 kan ikke komme fra Wattlas' egne målinger (sensor.emhass_m_*): de er et endeligt tal eller utilgængelige (test_fuzz_kanal, regel 3)


def _f(x):
    try:
        f = float(x)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


async def main():
    hass = await ny_hass()
    rnd = random.Random(1206)
    u, v = rnd.uniform, rnd.choice
    nu = datetime(2030, 3, 5, 12, 0, 0, tzinfo=dt_util.get_default_time_zone())
    ur = dt_util.now
    dt_util.now = lambda tz=None: nu
    t = nu.timestamp()
    kald = []
    for d, s in (('homeassistant', 'turn_on'), ('homeassistant', 'turn_off'), ('number', 'set_value'), ('logbook', 'log')):  # (fase 8: reserven er integrationens number)
        hass.services.async_register(d, s, lambda c, d=d, s=s: kald.append((f'{d}.{s}', dict(c.data))))
    n = {'tændt': 0, 'slukket': 0, 'kørt': 0, 'reserve': 0}
    for runde in range(15000):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        S = lambda e, x, siden=0, a=None: hass.states.async_set(e, str(x), a or {}, timestamp=t - siden)  # noqa: E731
        pæn = rnd.random() < .7
        g = lambda gode, *dårlige: v(gode) if pæn and rnd.random() < .93 else v(dårlige + gode)  # noqa: E731
        A, imp, P, faser = v((16, 25)), v((11000, 6000)), v((1000, 3000, 6000)), v((1, 3))
        koerer = rnd.random() < .4
        S('switch.wattlas_forbruger1_aktiv', g(('on',), 'off')); S('text.wattlas_forbruger1_entitet', 'switch.vp1')
        S('switch.vp1', 'on' if koerer else 'off', siden=v((30, 300, 700, 3000)))
        S('number.wattlas_forbruger1_effekt', P); S('number.wattlas_forbruger1_faser', faser)
        S('number.wattlas_forbruger1_timer', v((4, 2))); S('number.wattlas_forbruger1_koert', v((0, 1.5, 4)))
        S('number.wattlas_forbruger1_reserve', v((0, 0, 1500)), siden=60)
        for j in (2, 3):
            S(f'switch.wattlas_forbruger{j}_aktiv', 'off'); S(f'text.wattlas_forbruger{j}_entitet', f'switch.vp{j}'); S(f'switch.vp{j}', 'off', siden=3000)
        S('switch.emhass_styring_aktiv', g(('on',), 'off')); S('switch.emhass_har_overtaget', g(('on',), 'off'))
        S('binary_sensor.emhass_ui_planfejl', g(('off',), 'on')); S('binary_sensor.emhass_ui_data_frisk', g(('on',), 'off', 'unavailable'))
        S('binary_sensor.emhass_ui_datafejl', g(('off',), 'on')); S('binary_sensor.wattlas_forbruger1_overbelaster', g(('off',), 'on'))
        S('binary_sensor.wattlas_forbruger1_over_regulering', g(('off',), 'on'), siden=v((60, 900)))
        S(FB._plan_eid(1), g((v((0, 2000, 3000)),), *AFFALD), siden=v((10, 300, 900)))
        S('number.wattlas_fase_graense_a', A); S('number.wattlas_import_graense_w', imp)
        grid = g((u(-3000, 9000),), *AFFALD)
        S('sensor.emhass_m_grid_out_total_power', grid)
        ct = [g((u(0, 4500),), *AFFALD) for _ in range(3)]
        vv = [g((u(215, 245),), *AFFALD) for _ in range(3)]
        for i in range(3):
            S(f'sensor.emhass_m_external_ct_w_l{i + 1}', ct[i]); S(f'sensor.emhass_m_grid_current_v_l{i + 1}', vv[i])
        S('sensor.wattlas_forbrugere_effekt', 0); S('switch.wattlas_netladning', v(('off', 'on')))
        S('sensor.emhass_solproduktion_samlet', u(0, 5000)); S('sensor.emhass_m_load_w_totalpower', u(200, 5000)); S('sensor.emhass_m_battery_output_w_power', u(-5000, 3000))
        kald.clear()
        await FB.trin(hass, 1)
        await hass.async_block_till_done()
        st = lambda e: hass.states.get(e).state  # noqa: E731
        taendt = any(k == 'homeassistant.turn_on' for k, _ in kald)
        slukket = any(k == 'homeassistant.turn_off' for k, _ in kald)
        if taendt:  # 1 + 3
            p_fase = P / (3 if faser >= 3 else 1)
            assert not koerer and st('binary_sensor.emhass_ui_data_frisk') == 'on' and st('switch.wattlas_forbruger1_aktiv') == 'on', (runde, 'flag')
            assert st('switch.emhass_styring_aktiv') == 'on' and st('switch.emhass_har_overtaget') == 'on' and st('binary_sensor.emhass_ui_planfejl') != 'on', runde
            assert (_f(st(FB._plan_eid(1))) or 0) > 50 and t - hass.states.get(FB._plan_eid(1)).last_reported.timestamp() < 720, runde
            assert t - hass.states.get('switch.vp1').last_changed.timestamp() >= 600, (runde, 'hvile')
            assert _f(grid) is not None and _f(grid) + P <= imp, (runde, 'import', grid, P, imp)
            for i in range(3):
                assert _f(ct[i]) is not None and _f(vv[i]) is not None and _f(ct[i]) + p_fase <= A * _f(vv[i]), (runde, 'fase', i, ct[i], vv[i], p_fase)
            n['tændt'] += 1
        if koerer and st('switch.wattlas_forbruger1_aktiv') == 'on' and (
                st('binary_sensor.wattlas_forbruger1_overbelaster') == 'on' or st('binary_sensor.emhass_ui_datafejl') == 'on'
                or st('binary_sensor.emhass_ui_planfejl') == 'on' or st('switch.emhass_styring_aktiv') != 'on'):
            assert slukket, (runde, 'skulle slukke')  # 2
        n['slukket'] += slukket
        for k, d in kald:  # 4
            if k == 'number.set_value' and d.get('entity_id') in ('number.wattlas_forbruger1_reserve', ['number.wattlas_forbruger1_reserve']):
                assert _f(d['value']) is not None and float(d['value']) >= 0, (runde, 'reserve', d)
                n['reserve'] += 1
        n['kørt'] += 1
    dt_util.now = ur
    assert n['tændt'] > 100 and n['slukket'] > 100 and n['reserve'] > 100, n
    await hass.async_stop(force=True)
    print(f'Fuzz af den fleksible forbrugers tik: OK ({n})')


asyncio.run(main())
