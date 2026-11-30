# Egenskaber for reguleringens beslutning (reguler.beslut) på tusindvis af tilfældige, kontinuerte tilstande – ikke ens med en skabelon
# (det beviser test_reguler), men de regler, der aldrig må brydes, uanset kombinationen:
#  1. faseloft: den valgte netladestrøm løfter ingen fase over fasegrænsen og nettet ikke over importloftet (reserver til forbrugere/lader fratrukket)
#  2. ladestrøm: aldrig over opsætningens, inverterens eller registrets maks, og højst +10 A pr. runde
#  3. failsafe: ukendt/ugyldig fase, netspænding, batterispænding, gamle data eller PV-måling → ingen netladning
#  4. monotoni: mere last på en fase giver aldrig mere ladestrøm
# Kør: python tests/test_egenskaber.py
import asyncio, random
from datetime import datetime
from tvillingtest import ny_hass
from custom_components.wattlas import reguler as RG
from custom_components.wattlas.strompris import Laeser
from homeassistant.util import dt as dt_util

EPS = 1e-6


async def main():
    hass = await ny_hass()
    rnd = random.Random(1201)
    u = rnd.uniform
    ur = dt_util.now
    nu = datetime(2030, 1, 15, 2, 10, 5, tzinfo=dt_util.get_default_time_zone())  # (nat: planen lader fra nettet)
    dt_util.now = lambda tz=None: nu
    t = nu.timestamp()
    slot = (t // 1800) * 1800

    def S(e, x, a=None, siden=0):
        hass.states.async_set(e, str(x), a or {}, timestamp=t - siden)

    def tilstand():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        x = {'A': rnd.choice((10, 16, 20, 25, 35)), 'imp': rnd.choice((0, 6000, 11000, 17000)), 'vb': u(46, 57.5),
             'V': [u(212, 248) for _ in range(3)], 'p': [u(-3000, 6000) for _ in range(3)], 'grid': u(-5000, 15000), 'b': u(-8000, 3000),
             'pv': rnd.choice((0, 0, u(0, 9000))), 'load': u(200, 9000), 'netlad_on': rnd.random() < .5, 'cur': rnd.choice((0, 10, 37, 60, 120)),
             'maks_a': rnd.choice((20, 60, 100, 200)), 'inst': rnd.choice((50, 80, 100, 240)), 'reg_max': rnd.choice((30, 100, 160, 240)),
             'step': rnd.choice((1, 5)), 'res': [rnd.choice((0, 0, 1500, 4000)) for _ in range(3)], 'lres': rnd.choice((0, 0, 2000)),
             'pb': u(-12000, -200), 'pn': u(200, 15000)}
        for e, v in (('binary_sensor.wattlas_konfigureret', 'on'), ('input_boolean.emhass_har_overtaget', 'on'), ('switch.emhass_styring_aktiv', 'on'),
                     ('binary_sensor.emhass_ui_data_frisk', 'on'), ('binary_sensor.emhass_styrekanal_ok', 'on'), ('binary_sensor.wattlas_pv_maaling_ok', 'on'),
                     ('sensor.emhass_m_battery_soc', u(5, 90)), ('number.wattlas_maks_ladeeffekt_w', 15000), ('number.wattlas_maks_afladeeffekt_w', 15000),
                     ('number.wattlas_maks_eksport_w', 15000), ('number.wattlas_maks_netimport_w', 20000), ('number.wattlas_maks_netladeeffekt_w', u(1000, 12000)),
                     ('number.wattlas_import_graense_w', x['imp']), ('number.wattlas_fase_graense_a', x['A']), ('number.wattlas_reserve', 15),
                     ('sensor.emhass_m_battery_voltage', x['vb']), ('sensor.emhass_m_grid_out_total_power', x['grid']),
                     ('sensor.emhass_m_battery_output_w_power', x['b']), ('sensor.emhass_solproduktion_samlet', x['pv']),
                     ('sensor.emhass_m_load_w_totalpower', x['load']), ('number.wattlas_maks_ladestroem_a', u(50, 300)),
                     ('sensor.wattlas_maks_ladestroem', x['inst']), ('number.wattlas_maks_netladestroem_a', x['maks_a']),
                     ('binary_sensor.wattlas_tilsidesaettelse_aktiv', 'off'), ('sensor.wattlas_aktiv_regel', 'ingen'), ('binary_sensor.wattlas_elbil_hold', 'off')):
            S(e, v)
        S('sensor.emhass_gemt_plan', dt_util.utc_from_timestamp(t - 60).isoformat(), {'schema': 1, 'rows': [[slot, x['pb'], x['pn'], 100]]})
        S('input_datetime.emhass_plan_tid', dt_util.utc_from_timestamp(t - 60).isoformat())
        for i in (1, 2, 3):
            S(f'sensor.emhass_m_grid_current_v_l{i}', x['V'][i - 1]); S(f'sensor.emhass_m_external_ct_w_l{i}', x['p'][i - 1])
            S(f'input_number.wattlas_forbruger{i}_reserve', x['res'][i - 1], siden=60)
            S(f'text.wattlas_forbruger{i}_entitet', f'input_boolean.pumpe{i}'); S(f'input_boolean.pumpe{i}', 'off')
        S('input_number.wattlas_lader_reserve', x['lres'], siden=60)
        S('switch.wattlas_netladning', 'on' if x['netlad_on'] else 'off', siden=rnd.choice((60, 900)))
        S('number.wattlas_netladestroem', x['cur'] if x['netlad_on'] else 0, {'max': x['reg_max'], 'step': x['step']})
        return x

    def regn(x):
        """Uafhængig af koden: hvad den valgte strøm giver på hver fase og på nettet (inverteren trefaset, ladning på netsiden / 0,95)."""
        surplus = max(0, x['pv'] - x['load'])
        existing = max(0, -x['b'] / 0.95 - surplus) if x['netlad_on'] else 0
        reserve = next((r for r in x['res'] if r), 0) + x['lres']  # (den første forbruger med en reserve tæller, som i scriptet)
        return existing, reserve

    n = {'runder': 0, 'netladning': 0, 'ladestroem>0': 0, 'failsafe': 0, 'monotoni': 0}
    for runde in range(4000):
        x = tilstand()
        v = RG.beslut(Laeser(hass))
        assert v is not None, runde
        la = float(v['ladeamp'])
        existing, reserve = regn(x)
        cur = x['cur'] if x['netlad_on'] else 0
        # 2: ladestrømmens lofter
        assert la <= min(x['maks_a'], x['inst'], x['reg_max']) + EPS and la <= cur + 10 + EPS and la >= 0, (runde, la, x)
        # 1: faseloft og importloft for den strøm, der skrives (net-siden: A × V / 0,95; den eksisterende ladning er allerede i målingerne)
        ny_w = la * x['vb'] / 0.95
        for i in range(3):
            assert la == 0 or x['p'][i] + (ny_w - existing) / 3 <= x['A'] * x['V'][i] - reserve / 3 + EPS, \
                (runde, 'fase', i + 1, la, x['p'][i] + (ny_w - existing) / 3, x['A'] * x['V'][i] - reserve / 3)
        assert la == 0 or x['grid'] - existing + ny_w <= x['imp'] - reserve + EPS, (runde, 'import', la, x)
        n['ladestroem>0'] += la > 0
        n['netladning'] += bool(v['netladning'])
        # 4: monotoni – mere last på en tilfældig fase giver aldrig mere strøm
        if la > 0 and runde % 4 == 0:
            i = rnd.randrange(3)
            S(f'sensor.emhass_m_external_ct_w_l{i + 1}', x['p'][i] + u(1, 3000))
            assert float(RG.beslut(Laeser(hass))['ladeamp']) <= la + EPS, (runde, 'monotoni')
            n['monotoni'] += 1
            S(f'sensor.emhass_m_external_ct_w_l{i + 1}', x['p'][i])
        # 3: failsafe – én ugyldig måling eller et manglende flag: ingen netladning, og en ukendt batterispænding: 0 A
        fejl = rnd.choice(('fase_ukendt', 'fase_mangler', 'spaending_lav', 'spaending_hoej', 'vb_ukendt', 'vb_lav', 'data_gammel', 'pv_ukendt'))
        i = rnd.randrange(1, 4)
        if fejl == 'fase_ukendt':
            S(f'sensor.emhass_m_external_ct_w_l{i}', rnd.choice(('unknown', 'unavailable', 'x', '')))
        elif fejl == 'fase_mangler':
            hass.states.async_remove(f'sensor.emhass_m_external_ct_w_l{i}')
        elif fejl == 'spaending_lav':
            S(f'sensor.emhass_m_grid_current_v_l{i}', u(0, 209.9))
        elif fejl == 'spaending_hoej':
            S(f'sensor.emhass_m_grid_current_v_l{i}', u(250.1, 400))
        elif fejl == 'vb_ukendt':
            S('sensor.emhass_m_battery_voltage', rnd.choice(('unknown', 'unavailable', 'x')))
        elif fejl == 'vb_lav':
            S('sensor.emhass_m_battery_voltage', rnd.choice((u(0, 44.9), u(58.1, 800))))
        elif fejl == 'data_gammel':
            S('binary_sensor.emhass_ui_data_frisk', rnd.choice(('off', 'unavailable')))
        else:
            S('binary_sensor.wattlas_pv_maaling_ok', rnd.choice(('off', 'unavailable')))
        w = RG.beslut(Laeser(hass))
        assert w['netladning'] is False, (runde, fejl, w)
        if fejl.startswith(('vb_', 'fase_')):  # (ukendt batterispænding eller fase: 0 A – en ukendt last regnes som 99999 W)
            assert float(w['ladeamp']) == 0, (runde, fejl, w['ladeamp'])
        if fejl.startswith(('fase_', 'spaending')):
            assert w['fase_ok'] is False, (runde, fejl)
        n['failsafe'] += 1
        n['runder'] += 1
    assert n['netladning'] > 200 and n['ladestroem>0'] > 500 and n['monotoni'] > 100, n
    dt_util.now = ur
    await hass.async_stop(force=True)
    print(f'Reguleringens egenskaber (faseloft, importloft, ladestrøm, failsafe, monotoni) på tilfældige tilstande: OK ({n})')


asyncio.run(main())
