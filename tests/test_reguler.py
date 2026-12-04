# Omskrivningen fase 6: reguleringens beslutning i Python (reguler.beslut) = variabel-trinene i script.emhass_reguler fra før flytningen
# (tests/tvilling/emhass_forbindelse_fase5.yaml). Scriptets egne trin (betingelserne, alle variabler og trin 18: fasevagt, ladebudget,
# ladestrøm, netladning) køres med en hændelse til sidst, der sender alle variablerne ud; Python skal give de samme værdier på samme
# tilfældige tilstand (gemt plan, fuldladning, tilsidesættelse, tidsregel, storm, elbil, faser, reserver, ladestrøm) og frosne ur.
# Kør: python tests/test_reguler.py
import asyncio, math, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant import core
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
SEQ = yaml.load((REPO / 'tests/tvilling/emhass_forbindelse_fase5.yaml').read_text(encoding='utf-8'), L_)['script']['emhass_reguler']['sequence']
NAVNE = ('selected', 'plan_alder', 'periode', 'soc', 'p_batt', 'p_net', 'maal', 'drift_ok', 'fuld_kraevet', 'fuld_minutter', 'fuld_aktiv',
         'fuld_hvile', 'ts', 'ts_soc', 'storm', 'elbil', 'fase_ok', 'ladebudget_w', 'ladeamp', 'netladning')


def ens(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(a - b) < 1e-9
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(ens(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(ens(x, y) for x, y in zip(a, b))
    return a == b


async def main():
    hass = await ny_hass()
    ud = []
    hass.bus.async_listen('wattlas_test_variabler', lambda e: ud.append(dict(e.data)))
    script = Script(hass, cv.SCRIPT_SCHEMA(SEQ[:13] + [SEQ[18], {'event': 'wattlas_test_variabler', 'event_data': {k: '{{ ' + k + ' }}' for k in NAVNE}}]),
                    'test', 'wattlas')
    rnd = random.Random(31)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [None]
    dt_util.now = lambda tz=None: nu[0]
    n = {'kørt': 0, 'stop': 0, 'drift_ok': 0, 'netladning': 0, 'fuld_aktiv': 0, 'fuld_hvile': 0, 'storm_lad': 0}
    n |= {f'ts_{x}': 0 for x in ('lad', 'gem', 'brug', 'ingen_netladning', 'ingen')}
    for runde in range(3000):
        nu[0] = ur().replace(hour=rnd.randint(0, 5) if rnd.random() < .3 else rnd.randint(0, 23), minute=rnd.randint(0, 59), second=rnd.choice((5, 40)), microsecond=0)
        t = nu[0].timestamp()
        slot = (t // 1800) * 1800
        S = lambda e, x, a=None, siden=0: hass.states.async_set(e, str(x), a or {}, timestamp=t - siden)  # noqa: E731
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        S('binary_sensor.wattlas_konfigureret', v('on', 'on', 'off')); S('input_boolean.emhass_har_overtaget', v('on', 'on', 'off'))
        S('switch.emhass_styring_aktiv', v('on', 'on', 'on', 'off')); S('switch.wattlas_skygge', v('off', 'on'))
        god = rnd.random() < .6
        alder = v(5, 300, 900, 3000, 8000) if not god else v(5, 300, 900)
        pb, pn, ps = v(-4000, -2000, 0, 1500, 3000, '2500', 'x'), v(-3000, 0, 500, 4000, 12000), v(15, 50, 80, 100, 3, '60')
        if god and rnd.random() < .6:  # (en plan, der vil lade fra nettet)
            pb, pn, ps = v(-4000, -2000, -2500.5), v(4000, 6000), v(80, 100, 95)
        rk = [[slot, pb, pn, ps]] + ([[slot - 1800, 100, 0, 50], [slot + 1800, -100, 200, 60]] if rnd.random() < .7 else [])
        if not god:
            rk += v([], [[slot, 1, 1, 50]], [['x']], [[slot, 1, 2]], 'x')
        S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - alder).isoformat(), {'schema': v(1, 1, 1, 2) if not god else 1, 'rows': rk})
        for e, x in (('number.wattlas_maks_ladeeffekt_w', v(5000, 10000)), ('number.wattlas_maks_afladeeffekt_w', v(5000, 10000, 'unknown')),
                     ('number.wattlas_maks_eksport_w', v(10000, 3000)), ('number.wattlas_maks_netimport_w', v(11000, 6000)),
                     ('sensor.emhass_m_battery_soc', v(5, 19, 20, 49.5, 80, 99, 100, 'unavailable')),
                     ('binary_sensor.emhass_ui_data_frisk', v('on', 'on', 'off')), ('binary_sensor.emhass_styrekanal_ok', v('on', 'on', 'off')),
                     ('switch.emhass_fuld_opladning', v('on', 'off')), ('number.wattlas_batteri_kwh', v(15, 30, 'x')),
                     ('number.wattlas_maks_netladeeffekt_w', v(5000, 3000, 800, 'unknown')), ('sensor.emhass_ui_koebspris', v(2.5, 4.5, 'x')),
                     ('binary_sensor.wattlas_tilsidesaettelse_aktiv', v('off', 'off', 'on')),
                     ('input_select.wattlas_tilsidesaettelse', v('lad', 'gem', 'brug', 'ingen_netladning', 'ingen')),
                     ('input_number.wattlas_tilsidesaet_soc', v(60, 95, 'x')), ('number.wattlas_reserve', v(15, 30, 'x')),
                     ('number.wattlas_maks_soc', v(100, 90, 0)), ('sensor.emhass_m_load_w_totalpower', v(500, 2500, 'x')),
                     ('number.wattlas_import_graense_w', v(11000, 0, 6000)), ('number.wattlas_fase_graense_a', v(25, 16, 0)),
                     ('sensor.emhass_ui_afladegraense_w', v(5000, 2700, 'x')), ('binary_sensor.wattlas_elbil_hold', v('off', 'off', 'on')),
                     ('sensor.emhass_m_battery_output_w_power', v(-4000, 0, 2500, 'x')), ('sensor.emhass_solproduktion_samlet', v(0, 3000, 8000)),
                     ('sensor.emhass_m_battery_voltage', v(52.5, 51, 44, 'x')), ('number.wattlas_maks_ladestroem_a', v(100, 50, 'x')),
                     ('sensor.wattlas_maks_ladestroem', v(100, 80)), ('sensor.emhass_m_grid_out_total_power', v(500, 6000, 'unavailable')),
                     ('number.wattlas_maks_netladestroem_a', v(60, 100, 20)), ('binary_sensor.wattlas_pv_maaling_ok', v('on', 'on', 'off'))):
            if rnd.random() < .95:
                S(e, x)
        S('input_datetime.emhass_plan_tid', dt_util.utc_from_timestamp(t - v(10, 2000)).isoformat())
        S('input_datetime.emhass_sidst_fuld', v((nu[0] - timedelta(days=v(1, 8, 20))).date().isoformat(), 'unknown', '1999-01-01'))
        S('binary_sensor.emhass_batteri_fuldt', v('on', 'off'), siden=v(100, 4000))
        S('sensor.wattlas_aktiv_regel', v('ingen', 'lad', 'gem', 'brug', 'ingen_netladning', 'solsalg_stop'), {'soc': v(70, 10, 120, 'x', None)})
        storm = rnd.random() < .4
        if storm:
            S('binary_sensor.wattlas_storm', 'on', {'fra': v((nu[0] + timedelta(hours=v(1, 5, 30))).isoformat(), None, 'x')})
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_grid_current_v_l{i}', v(230, 230, 231.5, 50, 260, 'x'))
            S(f'sensor.emhass_m_external_ct_w_l{i}', v(800, 4000, 'x'))
            S(f'input_number.wattlas_forbruger{i}_reserve', v(0, 0, 4000), siden=v(10, 400))
            S(f'text.wattlas_forbruger{i}_entitet', f'input_boolean.pumpe{i}'); S(f'input_boolean.pumpe{i}', v('off', 'on'))
        S('input_number.wattlas_lader_reserve', v(0, 2000), siden=v(10, 400))
        nl = v('on', 'off', 'off')
        S('switch.wattlas_netladning', nl, siden=v(30, 300, 700))
        S('number.wattlas_netladestroem', v(0, 20, 37, 60, 'x') if nl == 'on' else 0, {'max': v(160, 100, None), 'step': v(1, 5, None)})
        if god:  # (en tredjedel af gangene alt klar: så netladningen, budgettet og rampen prøves)
            for e, x in (('binary_sensor.wattlas_konfigureret', 'on'), ('input_boolean.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                         ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on'),
                         ('sensor.emhass_m_battery_voltage', v(52.5, 51)), ('sensor.emhass_m_battery_soc', v(20, 49.5, 80)),
                         ('sensor.emhass_solproduktion_samlet', v(0, 0, 3000)), ('number.wattlas_maks_netladeeffekt_w', v(5000, 3000)),
                         ('number.wattlas_import_graense_w', 11000), ('number.wattlas_fase_graense_a', 25),
                         ('sensor.emhass_m_grid_out_total_power', v(500, 2000, 9500, 10500, 'unavailable'))):  # (også importloftet nået)
                st = hass.states.get(e)
                S(e, x, dict(st.attributes) if st else {}, siden=(t - st.last_changed.timestamp()) if st else 0)
            for i in (1, 2, 3):
                S(f'sensor.emhass_m_grid_current_v_l{i}', v(230, 231.5)); S(f'sensor.emhass_m_external_ct_w_l{i}', v(800, 1500))
        if storm and rnd.random() < .3:  # (nettet faldet ud: alle faser uden spænding – så holder stormen ikke igen)
            for i in (1, 2, 3):
                S(f'sensor.emhass_m_grid_current_v_l{i}', v(0, 50))
        ud.clear()
        await script.async_run(context=core.Context())
        await hass.async_block_till_done()
        py = RG.beslut(Laeser(hass))
        if not ud:
            assert py is None, (runde, py)
            n['stop'] += 1
            continue
        y = ud[0]
        assert py is not None, (runde, y)
        forskel = {k: (y[k], py[k]) for k in NAVNE if not ens(y[k], py[k])}
        if 'ladeamp' in forskel:  # bevidst forskel (audit 4/12 A3): en sænkning rundes ned til hele 5 A (scriptet skrev den præcise)
            ns_ = hass.states.get('number.wattlas_netladestroem')
            cur = float(ns_.state) if hass.states.is_state('switch.wattlas_netladning', 'on') and ns_.state not in ('x',) else 0
            trin = float(ns_.attributes.get('step') or 1)
            ya, pa = (float(x) for x in forskel['ladeamp'])
            if 0 < ya < cur and pa == math.floor(math.floor(ya / 5) * 5 / trin) * trin:
                del forskel['ladeamp']; n['ned 5 A'] = n.get('ned 5 A', 0) + 1
        assert not forskel, (runde, nu[0], forskel)
        n['kørt'] += 1
        if py['netladning'] is True:  # faseværnet fra elmåleren (ikke i scriptet): hvert af de to stop forhindrer netladningen, resten uændret
            for e in ('binary_sensor.wattlas_elmaaler_overbelaster', 'binary_sensor.wattlas_elmaaler_over_regulering'):
                S(e, 'on')
                v2 = RG.beslut(Laeser(hass))
                assert v2['netladning'] is False and {k: v2[k] for k in NAVNE if k != 'netladning'} == {k: py[k] for k in NAVNE if k != 'netladning'}, (runde, e)
                S(e, 'off')
            assert RG.beslut(Laeser(hass))['netladning'] is True
            n['faseværn'] = n.get('faseværn', 0) + 1
        for k in ('drift_ok', 'netladning', 'fuld_aktiv', 'fuld_hvile'):
            n[k] += y[k] is True
        n['storm_lad'] += y['storm']['lad'] is True
        if f"ts_{y['ts']}" in n:
            n[f"ts_{y['ts']}"] += 1
    dt_util.now = ur
    assert all(x > 15 for x in n.values()), n
    assert n.get('ned 5 A', 0) > 0, ('sænkningen til hele 5 A skal være prøvet', n)
    print(f'Reguleringens beslutning i Python = scriptets trin (3000 runder, {n}): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
