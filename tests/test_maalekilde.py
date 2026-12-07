# Omskrivningen fase 7: målekilden for alle 12 kanaler i Python (maalekilde.py) = trigger-skabelonen i kanalernes emhass_maalinger.yaml
# fra før flytningen (tests/tvilling/kanaler_fase7/<kanal>.yaml: deye_solarman, deye_esphome, deye_parallel, sunmate). Hvert tik får begge
# samme tilfældige kilder (tal, tekst, ukendt, manglende, gamle/friske/fremtidige meldetider), samme forrige tilstand (den sidste værdi
# skabelonen gav: "Deye siden", fortegnsfejl) og samme udløser (tid eller HA's start). Tilstand og alle egenskaber skal være ens.
# Derudover: brugerens navne (installerens prefix) bruges, som i YAML'en. Kør: python tests/test_maalekilde.py
import asyncio, random
from dataclasses import replace
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import maalekilde as MK, maalinger as MA
from custom_components.wattlas.strompris import Laeser, tal
from homeassistant.helpers import template as T
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)


def blok(kanal):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_fase7/{kanal}.yaml').read_text(encoding='utf-8'), L_)
    return next(b for b in d['template'] if 'triggers' in b)


async def main():
    hass = await ny_hass()
    rnd = random.Random(29)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    n = {}
    for kanal, cfg in MK.KANALER.items():
        b = blok(kanal)
        assert b['triggers'] == [{'trigger': 'time_pattern', 'seconds': '/10'}, {'trigger': 'homeassistant', 'event': 'start'}], b['triggers']
        variabler = {}
        for a in b['actions']:
            variabler.update(a['variables'])
        sample, sensor = variabler.pop('sample'), b['sensor'][0]
        assert variabler.get('mapping', MK.MAPPING) == MK.MAPPING and list(variabler.get('required', MK.REQUIRED)) == list(MK.REQUIRED)
        assert list(variabler.get('fast', MK.FAST)) == list(MK.FAST)
        if 'smap' in variabler:
            assert variabler['smap'] == {k: cfg.sensor(k) for k in MK.MAPPING}, kanal
        assert (sensor['unique_id'], sensor['name']) == ('emhass_maalekilde', 'EMHASS målekilde')
        MA._mappe = lambda h, k=kanal: k
        hass.states.async_remove(MK.MK)
        kilder = [MK.DEYE + s for s in MK.MAPPING.values()] + [cfg.sensor(k) for k in MK.MAPPING] + [
            MK.DEYE + 'run_state', cfg.status, 'sensor.min_inverter_out_of_grid_total_power', 'sensor.min_slave_battery_power',
            'sensor.min_slave_device_state', 'sensor.min_slave_temperature', 'sensor.min_inverter_grid_power', 'sensor.emhass_solproduktion_samlet',
            'sensor.min_inverter_battery_power']
        tilstande = {'Deye': 0, cfg.navn: 0, 'Ingen': 0, 'fortegnsfejl': 0, 'start': 0}
        deye_god = solar_god = True
        for tik in range(700):
            nu[0] += timedelta(seconds=v(10, 10, 10, 30, 70))
            t = nu[0].timestamp()
            if rnd.random() < .1:
                deye_god = not deye_god
            if rnd.random() < .1:
                solar_god = not solar_god
            for e in dict.fromkeys(kilder):
                god = deye_god if e.startswith(MK.DEYE) else solar_god
                if rnd.random() < (.02 if god else .25):
                    hass.states.async_remove(e); continue
                x = v('1234.5', '-300', '52.1', '230', '0') if god or rnd.random() < .6 else v('x', 'unknown', 'unavailable', '')
                if e.endswith(('run_state', 'device_state', 'running_status', 'inverter_status')):
                    x = v('Normal', 'normal', 'Fejl', 'unavailable') if not god else v('Normal', 'normal')
                if e.endswith('load_power') or e.endswith(('load_totalpower', 'load_w_totalpower')):
                    x = ('-450' if rnd.random() < .01 else v('1234.5', '52.1', '230', '0', '-150')) if god else x  # (en sjælden omvendt strømtang)
                alder = (v(1, 5, 30, 85) if rnd.random() < .95 else v(95, -5)) if god else v(1, 95, 600, -5)  # (også én enkelt gammel/fremtidig måling)
                hass.states.async_set(e, x, {}, timestamp=t - alder)
            platform = v('time_pattern', 'time_pattern', 'time_pattern', 'homeassistant')
            # skabelonen
            s = T.Template(sample, hass).async_render({**variabler, 'trigger': {'platform': platform}})
            tilstand = T.Template(sensor['state'], hass).async_render({'sample': s})
            egenskaber = {a: T.Template(x, hass).async_render({'sample': s}) for a, x in sensor['attributes'].items()}
            # Python, med samme forrige tilstand (sensorens egne egenskaber)
            gl = hass.states.get(MK.MK)
            L = Laeser(hass, dict(gl.attributes) if gl else None, gl.state if gl else None)
            L.start = platform == 'homeassistant'
            # (hjerteslaget er en bevidst forskel fra YAML-facit for SunMate og – valgt bevidst 5/12 – Deye via ESPHome; prøves nedenfor)
            # (… og slavens alder og "to negative i træk" for Deye parallel – audit 6/12, bevidste forskelle; prøves nedenfor)
            py, py_attr, ok = MK.to_kilder(L, replace(cfg, puls=False, **({'ekstra_ok': MK._slave_ok, 'neg_i_traek': 1} if kanal == 'deye_parallel' else {})))
            assert ok and py == tilstand and py_attr == egenskaber, (kanal, tik, platform, py, tilstand, {k: (py_attr.get(k), egenskaber.get(k)) for k in egenskaber
                                                                                                    if py_attr.get(k) != egenskaber.get(k)})
            hass.states.async_set(MK.MK, tilstand, egenskaber)
            tilstande[tilstand] = tilstande.get(tilstand, 0) + 1
            tilstande['fortegnsfejl'] += bool(egenskaber['fortegn_fejl_siden'])
            tilstande['start'] += platform == 'homeassistant'
        assert all(x > 5 for x in tilstande.values()), (kanal, tilstande)
        n[kanal] = tilstande
    # SunMate (issue #5): ESPHome melder kun ved ændring. Flade målinger (CT ~0 W, stabil spænding), der ikke er meldt i 10 min, mens
    # husets og nettets effekt melder: SunMate bruges. Står alle stille (enheden er gået i stå): Ingen. En utilgængelig måling: Ingen.
    # Uden hjerteslaget (YAML'en) blev SunMate afvist ved den første flade måling.
    # Deye via ESPHome (5/12, valgt bevidst): samme regel – én CT stille i 5 min, mens resten melder: ESPHome (før: Ingen, og kilden skiftede)
    for kanal, navn, alder in (('sunmate', 'SunMate', lambda k: 600 if 'ct' in k or 'current_v' in k else 5),
                               ('deye_esphome', 'ESPHome', lambda k: 300 if k == 'external_ct_w_l1' else 5)):
        cfg = MK.KANALER[kanal]
        MA._mappe = lambda h, k=kanal: k
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        t = nu[0].timestamp()
        for k in MK.MAPPING:
            x = {'battery_soc': '55', 'battery_voltage': '52.1', 'inverter_status': 'Normal'}.get(k, '0' if 'ct' in k else '230' if 'current_v' in k else '1234')
            hass.states.async_set(cfg.sensor(k), x, {}, timestamp=t - alder(k))
        hass.states.async_set(cfg.status, 'Normal', {}, timestamp=t - 3600)

        def kilde(c):
            return MK.to_kilder(Laeser(hass, None, None), c)
        assert kilde(cfg)[0] == navn and kilde(replace(cfg, puls=False))[0] == 'Ingen', (kanal, kilde(cfg)[0], kilde(cfg)[1]['solarman_heartbeat' if kanal != 'sunmate' else 'sunmate_heartbeat'])
        for k in MK.MAPPING:  # alle stille i 95 s
            hass.states.async_set(cfg.sensor(k), hass.states.get(cfg.sensor(k)).state, {}, timestamp=t - 95)
        assert kilde(cfg)[0] == 'Ingen', (kanal, 'alle målinger stille > 90 s')
        hass.states.async_set(cfg.sensor('load_w_totalpower'), '1300', {}, timestamp=t - 2)
        assert kilde(cfg)[0] == navn, kanal
        hass.states.async_set(cfg.sensor('external_ct_w_l2'), 'unavailable', {}, timestamp=t - 2)
        assert kilde(cfg)[0] == 'Ingen', (kanal, 'en utilgængelig måling')
    print('SunMate og Deye via ESPHome: hjerteslaget i stedet for hver målings alder (issue #5, 5/12): OK')
    # Deye parallel (audit 6/12 fund 4): slavens batterieffekt lægges til masterens og skal også være frisk – en slave, hvis Solarman hænger
    # (sidste tal −4000 W i en time), gav ellers en godkendt kilde med et batteri, der "lader" 4 kW mere, end det gør
    cfg = MK.KANALER['deye_parallel']
    MA._mappe = lambda h: 'deye_parallel'
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    t = nu[0].timestamp()
    for k in MK.MAPPING:
        x = {'battery_soc': '55', 'battery_voltage': '52.1', 'inverter_status': 'Normal'}.get(k, '0' if 'ct' in k else '230' if 'current_v' in k else '1234')
        hass.states.async_set(cfg.sensor(k), x, {}, timestamp=t - 5)
    hass.states.async_set(cfg.status, 'Normal', {}, timestamp=t - 5)
    hass.states.async_set('sensor.min_slave_device_state', 'Normal', {}, timestamp=t - 3600)  # (tilstanden skifter sjældent: kun effekten har en alder)

    def slave(alder, x='-4000'):
        hass.states.async_set('sensor.min_slave_battery_power', x, {}, timestamp=t - alder)
        r = MK.to_kilder(Laeser(hass, None, None), cfg)
        return r[0], r[1]['values'].get('battery_output_w_power') if r[0] != 'Ingen' else None
    assert slave(5) == ('Solarman', 1234 - 4000) and slave(89)[0] == 'Solarman', slave(5)
    for gammel in (95, 3600, -5):  # for gammel – eller fra fremtiden (et ur, der er skævt)
        assert slave(gammel) == ('Ingen', None), (gammel, slave(gammel))
    assert slave(5, 'unavailable')[0] == 'Ingen' and MK.to_kilder(Laeser(hass, None, None), replace(cfg, ekstra_ok=MK._slave_ok))[0] == 'Ingen'
    hass.states.async_set('sensor.min_slave_battery_power', '-4000', {}, timestamp=t - 3600)
    assert MK.to_kilder(Laeser(hass, None, None), replace(cfg, ekstra_ok=MK._slave_ok))[0] == 'Solarman', 'YAML-facit: slaven uden alder'
    print('Deye parallel: slavens batterieffekt skal være meldt inden for 90 s (audit 6/12): OK')
    # Huawei og Huawei med EMMA: én kilde, fortegn vendt, den ældste meldetid, regnestykke-tjek med 2 min respit
    import re
    for kanal in ('huawei', 'huawei_emma'):
        b = blok(kanal)
        assert b['triggers'] == [{'trigger': 'time_pattern', 'seconds': '/10'}, {'trigger': 'homeassistant', 'event': 'start'}], b['triggers']
        sample, sensor = b['actions'][0]['variables']['sample'], b['sensor'][0]
        MA._mappe = lambda h, k=kanal: k
        hass.states.async_remove(MK.MK)
        kilder = sorted(set(re.findall(r"sensor\.[a-z0-9_]*[a-z0-9]", sample)) - {MK.MK})
        tilstande = {'Huawei': 0, 'Ingen': 0, 'balancefejl': 0, 'respit': 0}
        for tik in range(700):
            nu[0] += timedelta(seconds=v(10, 10, 10, 30, 70))
            t = nu[0].timestamp()
            god = rnd.random() < .85
            pv, bat, hus = v(0, 3000, 6000), v(-2000, 0, 1500), v(500, 2500)
            f = hus + bat - pv  # (EMMA: køb + sol − ladning = hus)
            skaev = 1 if rnd.random() < .85 else v(3, -1)  # (et regnestykke, der ikke passer)
            tal_ = {'sensor.min_huawei_input_power': pv, 'sensor.min_luna_charge_discharge_power': bat, 'sensor.min_huawei_active_power': (pv - bat) * skaev,
                    'sensor.min_emma_feed_in_power': f * skaev, 'sensor.min_emma_pv_output_power': pv, 'sensor.min_emma_load_power': hus,
                    'sensor.min_hmaaler_active_power': -f, 'sensor.min_luna_state_of_capacity': v(20, 55.5, 100)}
            for e in kilder:
                if rnd.random() < (.01 if god else .2):
                    hass.states.async_remove(e); continue
                if e in tal_:
                    x = str(tal_[e])
                elif 'phase_' in e and e.endswith('active_power'):
                    x = str(round(f / 3, 2))
                elif e.endswith('device_status'):
                    x = v('On-grid', 'On-grid: …', 'Grid Connection', 'Grid scheduling', 'Standby: no irradiation', 'Shutdown: ESS end-of-discharge', 'Fejl', 'unavailable')
                else:
                    x = v('230', '25.5', '52.1', 'x', 'unknown') if not god else v('230', '25.5', '52.1')
                if not god and rnd.random() < .3:
                    x = v('x', 'unavailable', '')
                hass.states.async_set(e, x, {}, timestamp=t - ((v(1, 5, 30, 85) if rnd.random() < .95 else v(95, -5)) if god else v(1, 95, 600)))
            platform = v('time_pattern', 'time_pattern', 'homeassistant')
            s = T.Template(sample, hass).async_render({'trigger': {'platform': platform}})
            tilstand = T.Template(sensor['state'], hass).async_render({'sample': s})
            egenskaber = {a: T.Template(x, hass).async_render({'sample': s}) for a, x in sensor['attributes'].items()}
            gl = hass.states.get(MK.MK)
            L = Laeser(hass, dict(gl.attributes) if gl else None, gl.state if gl else None)
            L.start = platform == 'homeassistant'
            py, py_attr, ok = MK.BEREGN[kanal](L)
            assert ok and py == tilstand and py_attr == egenskaber, (kanal, tik, py, tilstand, {k: (py_attr.get(k), egenskaber.get(k)) for k in egenskaber
                                                                                       if py_attr.get(k) != egenskaber.get(k)})
            hass.states.async_set(MK.MK, tilstand, egenskaber)
            tilstande[tilstand] += 1
            tilstande['balancefejl'] += not egenskaber['balance_ok']
            tilstande['respit'] += tilstand == 'Huawei' and not egenskaber['balance_ok']
        assert all(x > 5 for x in tilstande.values()), (kanal, tilstande)
        n[kanal] = tilstande
    # Sofar, SolaX, Solis, Growatt, SPF og Sonnen: én kilde. Målingerne hænger sammen (sol + køb = hus + ladning), så regnestykket passer,
    # undtagen når et tal skævvrides; kommando-tjekket (styret + lader + bedt), spærren i 1 time og SPF's ordrekontrol får samme tilfældige input.
    def tal_for(kanal, pv, lad, hus, net, n3):
        k = lambda x: x / 1000  # noqa: E731 (kW)
        if kanal == 'sofar':
            d = {'active_power_pcc_total': k(-net), 'active_power_load_sys': k(hus), 'battery_power_total': k(lad), 'pv_power_total': k(pv),
                 **{f'active_power_pcc_l{i}': k(-n3[i - 1]) for i in (1, 2, 3)}}
        elif kanal == 'solax':
            d = {'grid_feed_in_power': -net, 'house_load': hus, 'battery_power_charge': lad, 'pv_power_total': pv,
                 **{f'measured_power_l{i}': -n3[i - 1] for i in (1, 2, 3)}}
        elif kanal == 'solis':
            bp = v(0, 0, 150)
            d = {'meter_active_power_total': k(-net), 'house_load': hus - bp, 'bypass_load': bp, 'battery_input_energy': max(0, lad) + 7,
                 'battery_output_energy': max(0, -lad) + 7, 'pv_total_power': pv, **{f'meter_active_power_l{i}': k(-n3[i - 1]) for i in (1, 2, 3)}}
        elif kanal == 'growatt':
            d = {'total_import_power': max(0, net), 'total_export_power': max(0, -net), 'total_load_power': hus, 'battery_charge_power': max(0, lad),
                 'battery_discharge_power': max(0, -lad), 'pv_power_total': pv}
        elif kanal == 'growatt_spf':
            d = {'net': net, 'forbrug': hus, 'batteri': lad, 'sol': pv, 'netstroem': v(5, 20, 40)}
        else:
            d = {f'maaler_w_l{i}': -n3[i - 1] for i in (1, 2, 3)}
        return d
    PRE = {'sofar': 'sofar', 'solax': 'solax', 'solis': 'solis', 'growatt': 'growatt', 'growatt_spf': 'spf', 'sonnen': 'sonnen'}
    TEKST = {'system_state': ('Grid-connected', 'Self-Charging', 'Fault'), 'run_mode': ('Normal Mode', 'Normal (R)', 'Idle Mode', 'EPS Mode'),
             'inverter_status': ('Normal Running', 'Generating', 'Fault'), 'machine_status': ('Normal', 'Standby', 'Fault'),
             'tilstand': ('Solar/Battery', 'Fault mode', 'Fejl 03', 'Normal'), 'output': ('SBU', 'Utility first'),
             'lader': ('Solar and utility simultaneously', 'Solar only'), 'remotecontrol_power_control_mode_1': ('Enabled Power Control', 'Disabled'),
             'dispatch_control_mode': ('Battery Charge', 'Self Use')}
    assert MK.SONNEN_NEG_I_TRAEK == 2
    MK.SONNEN_NEG_I_TRAEK = 1  # (tvillingen: YAML'ens regel – "to negative i træk" for Sonnen er en bevidst forskel, prøvet nedenfor)
    for kanal, kilde in (('sofar', 'Sofar'), ('solax', 'SolaX'), ('solis', 'Solis'), ('growatt', 'Growatt'), ('growatt_spf', 'SPF'), ('sonnen', 'Sonnen')):
        b = blok(kanal)
        assert b['triggers'] == [{'trigger': 'time_pattern', 'seconds': '/10'}, {'trigger': 'homeassistant', 'event': 'start'}], b['triggers']
        sample, sensor = b['actions'][0]['variables']['sample'], b['sensor'][0]
        MA._mappe = lambda h, k=kanal: k
        hass.states.async_remove(MK.MK)
        p = PRE[kanal]
        enheder = sorted(set(re.findall(rf"\b(?:sensor|select|number)\.min_{p}_[a-z0-9_]*[a-z0-9]", sample)))
        hjaelpere = sorted(set(re.findall(r"\binput_(?:boolean|number|text)\.wattlas_[a-z0-9_]+", sample)))
        assert enheder, kanal
        tilstande = {kilde: 0, 'Ingen': 0, 'fejl': 0, 'respit': 0}
        fast = {}  # styringen og scenariet skifter sjældnere end målingerne (så en kommando-fejl kan vare over 2 min)

        def klaeb(e, ny):
            if e not in fast or rnd.random() < .15:
                fast[e] = ny()
            return fast[e]
        for tik in range(700):
            nu[0] += timedelta(seconds=v(10, 10, 10, 30, 70))
            t = nu[0].timestamp()
            god = rnd.random() < .85
            pv, lad, hus = klaeb('scenarie', lambda: (v(0, 3000, 6000), v(-2000, 0, 1500, 4000), v(500, 2500)))
            net = hus + lad - pv
            n3 = [round(net / 3, 1)] * 3
            skaev = 1 if rnd.random() < .85 else v(3, -1)
            maaler = net if rnd.random() < .9 else v(0, 100)  # (en elmåler, der mangler eller sidder forkert: næsten intet køb)
            tal_ = {f'min_{p}_{x}': y for x, y in tal_for(kanal, pv, lad, hus, maaler, n3).items()}
            if skaev != 1:  # (et regnestykke, der ikke passer: én af målingerne er skæv)
                x = rnd.choice(sorted(tal_))
                tal_[x] = tal_[x] * skaev + 700
            for e in enheder:
                if rnd.random() < (.01 if god else .2):
                    hass.states.async_remove(e); continue
                en = e.split('.', 1)[1]
                kort = en[len(f'min_{p}_'):]
                if en in tal_:
                    x = str(round(tal_[en], 4))
                elif e.startswith(('select.', 'number.')):
                    x = klaeb(e, lambda: v(*TEKST[kort]) if kort in TEKST else str(v(0, 1500, 3000, 8000)))
                elif kort in TEKST:
                    x = v(*TEKST[kort]) if god else v(*TEKST[kort], 'unavailable')
                elif kanal == 'sonnen' and kort == 'status':
                    x = str(hus) if rnd.random() < .97 else '-450'  # (en sjælden omvendt måler)
                else:
                    x = v('230', '25.5', '52.1', '55') if god else v('230', '25.5', 'x', 'unknown')
                if not god and rnd.random() < .3:
                    x = v('x', 'unavailable', '')
                attr = {}
                if kanal == 'sonnen' and kort == 'status':
                    attr = {'GridFeedIn_W': -net * skaev, 'Pac_total_W': -lad, 'USOC': v(20, 55, 100), 'Ubat': v(51.2, 52.0),
                            'SystemStatus': v('OnGrid', 'OnGrid', 'OffGrid', None)}
                    if not god or rnd.random() < .05:  # (også ét enkelt ugyldigt tal, mens resten er i orden)
                        attr[v('GridFeedIn_W', 'Pac_total_W', 'USOC', 'Ubat')] = v(None, 'x')
                alder = (v(1, 5, 30, 85) if rnd.random() < .95 else v(95, -5)) if god else v(1, 95, 600)
                hass.states.async_set(e, x, attr, timestamp=t - alder)
            for e in hjaelpere:  # styret/lader/bedt (og SPF's ønskede ordre og sat strøm)
                if e.startswith('input_boolean.'):
                    x = klaeb(e, lambda: v('on', 'off'))
                elif e.endswith('_oensket'):
                    x = klaeb(e, lambda: v('SBU|Solar only', 'Utility first|Solar and utility simultaneously', 'x'))
                elif e.endswith('_tilstand_nu'):
                    x = klaeb(e, lambda: v('lad', 'hold'))
                else:
                    x = klaeb(e, lambda: str(v(0, 10, 30, 60)))
                if rnd.random() < .05:
                    hass.states.async_remove(e); continue
                hass.states.async_set(e, x, {}, timestamp=t - v(5, 100, 200, 400))
            platform = v('time_pattern', 'time_pattern', 'homeassistant')
            s = T.Template(sample, hass).async_render({'trigger': {'platform': platform}})
            tilstand = T.Template(sensor['state'], hass).async_render({'sample': s})
            egenskaber = {a: T.Template(x, hass).async_render({'sample': s}) for a, x in sensor['attributes'].items()}
            gl = hass.states.get(MK.MK)
            L = Laeser(hass, dict(gl.attributes) if gl else None, gl.state if gl else None)
            L.start = platform == 'homeassistant'
            py, py_attr, ok = MK.BEREGN[kanal](L)
            assert ok and py == tilstand and py_attr == egenskaber, (kanal, tik, py, tilstand, {k: (py_attr.get(k), egenskaber.get(k)) for k in
                                                                                       set(egenskaber) | set(py_attr) if py_attr.get(k) != egenskaber.get(k)})
            hass.states.async_set(MK.MK, tilstand, egenskaber)
            tilstande[tilstand] += 1
            fejl = not egenskaber['balance_ok'] if 'balance_ok' in egenskaber else bool(egenskaber['fortegn_fejl_siden'])
            tilstande['fejl'] += fejl
            tilstande['respit'] += tilstand == kilde and fejl
            for x in ('spaerret', 'ordre_ikke_taget'):
                tilstande.setdefault(x, 0)
            tilstande['spaerret'] += t < tal(egenskaber.get('spaerret_til'), 0)
            tilstande['ordre_ikke_taget'] += egenskaber.get('ordre_taget') is False
        assert all(x > 5 for k, x in tilstande.items() if not (k == 'spaerret' and kanal not in ('solax', 'solis', 'growatt'))
                   and not (k == 'ordre_ikke_taget' and kanal != 'growatt_spf')), (kanal, tilstande)
        n[kanal] = tilstande
    MK.SONNEN_NEG_I_TRAEK = 2
    # valgt 6/12 (audit A): på Deye parallel og Sonnen starter 2-minutters-uret mod et negativt husforbrug først ved den ANDEN negative måling
    # i træk (én skæv måling – master og slave læses hver for sig – gav 13 min uden målekilde). Holdet på 15 min er uændret. De øvrige
    # kanaler i Deye-familien er uændrede: dér starter én negativ måling uret
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)

    def forloeb(kanal, hus):
        """En måling hvert 10. s med husforbruget `hus[i]`; giver [(kilde, uret går)] – sensorens egne egenskaber føres videre."""
        cfg, forrige, ud = MK.KANALER.get(kanal), None, []
        MA._mappe = lambda h, k=kanal: k
        for last in hus:
            nu[0] += timedelta(seconds=10)
            t = nu[0].timestamp()
            if kanal == 'sonnen':
                hass.states.async_set('sensor.min_sonnen_status', str(last), {'GridFeedIn_W': -500, 'Pac_total_W': 0, 'USOC': 55, 'Ubat': 52.0, 'SystemStatus': 'OnGrid'}, timestamp=t - 5)
                for i in (1, 2, 3):
                    hass.states.async_set(f'sensor.min_sonnen_maaler_w_l{i}', '200', {}, timestamp=t - 5); hass.states.async_set(f'sensor.min_sonnen_maaler_v_l{i}', '230', {}, timestamp=t - 5)
            else:
                for k in MK.MAPPING:
                    x = {'battery_soc': '55', 'battery_voltage': '52.1', 'inverter_status': 'Normal', 'load_w_totalpower': str(last)}.get(
                        k, '0' if 'ct' in k else '230' if 'current_v' in k else '1234')
                    hass.states.async_set(cfg.sensor(k), x, {}, timestamp=t - 5)
                hass.states.async_set(cfg.status, 'Normal', {}, timestamp=t - 5)
                # (parallel regner husforbruget selv: net + sol + master + slave – slaven er én aflæsning bagud, mens netladningen stopper)
                for e, x in (('sensor.min_slave_device_state', 'Normal'), ('sensor.min_slave_battery_power', str(last - 300)), ('sensor.min_inverter_grid_power', '300'),
                             ('sensor.emhass_solproduktion_samlet', '0'), ('sensor.min_inverter_battery_power', '0')):
                    hass.states.async_set(e, x, {}, timestamp=t - 5)
            kilde, forrige, _ok = MK.BEREGN[kanal](Laeser(hass, forrige, None))
            ud.append((kilde, bool(forrige['fortegn_fejl_siden'])))
        return ud
    POS, NEG = 1300, -3700
    for kanal, navn in (('deye_parallel', 'Solarman'), ('sonnen', 'Sonnen')):
        # én enkelt negativ måling: uret starter ikke, og kilden bruges i hele kvarteret efter (før: "Ingen" fra 2 min til 15 min efter)
        r = forloeb(kanal, [POS, NEG] + [POS] * 95)
        assert all(x == (navn, False) for x in r), (kanal, 'én negativ måling må ikke starte uret', [i for i, x in enumerate(r) if x != (navn, False)][:5])
        # negativ, positiv, negativ: ikke to i træk
        r = forloeb(kanal, [NEG, POS, NEG, POS, POS])
        assert all(x == (navn, False) for x in r), (kanal, 'ikke i træk', r)
        # to i træk: uret starter ved den anden; 2 min senere er kilden "Ingen" og holdes ude, til der har været 15 min uden en negativ måling
        r = forloeb(kanal, [POS, NEG, NEG] + [POS] * 100)
        assert r[1] == (navn, False) and r[2] == (navn, True), (kanal, 'uret starter ved den anden negative i træk', r[:4])
        assert all(x == (navn, True) for x in r[2:14]) and r[14][0] == 'Ingen', (kanal, 'afvist 2 min efter den anden', r[12:16])
        assert all(x[0] == 'Ingen' for x in r[14:92]) and r[93] == (navn, False), (kanal, 'holdt ude i 15 min efter den sidste negative', r[88:95])
        # et ur, der går, forlænges af én negativ måling (holdet er ikke lempet)
        r = forloeb(kanal, [NEG, NEG] + [POS] * 60 + [NEG] + [POS] * 60)
        assert all(x[0] == 'Ingen' for x in r[14:]), (kanal, 'en negativ måling under holdet forlænger det', [i for i, x in enumerate(r[14:]) if x[0] != 'Ingen'][:3])
    for kanal, navn in (('deye_solarman', 'Solarman'), ('deye_esphome', 'ESPHome'), ('sunmate', 'SunMate')):  # uændrede: én negativ starter uret
        assert MK.KANALER[kanal].neg_i_traek == 1
        r = forloeb(kanal, [POS, NEG] + [POS] * 14)
        assert r[1] == (navn, True) and r[13][0] == 'Ingen', (kanal, 'én negativ måling starter uret (som før)', r[:3], r[12:14])
    assert MK.KANALER['deye_parallel'].neg_i_traek == 2
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    print('Deye parallel og Sonnen: to negative målinger i træk starter uret, holdet på 15 min står; de øvrige som før (valgt 6/12): OK')
    # selve sensoren: HA's start når frem til beregningen (L.start), så "Deye siden" begynder forfra som i skabelonen
    from custom_components.wattlas import sensor as SE
    MA._mappe = lambda h: 'deye_solarman'
    t = nu[0].timestamp()
    for e in [MK.DEYE + s for s in MK.MAPPING.values()] + [MK.DEYE + 'run_state']:
        hass.states.async_set(e, 'Normal' if e.endswith('run_state') else '230', {}, timestamp=t - 2)
    ent = SE.HuskendeSensor(MK.SENSORER[0]); ent.hass = hass
    for start, ventet in ((False, t - 30), (True, t)):
        ent._attr_extra_state_attributes = {'deye_siden': t - 30, 'fortegn_fejl_siden': 0, 'fortegn_sidst': 0}
        ent._start_nu = start
        ent._beregn()
        assert ent._attr_extra_state_attributes['deye_siden'] == ventet and ent._attr_native_value == 'Deye' if not start else True, (start, ent._attr_extra_state_attributes)
        assert ent._attr_extra_state_attributes['deye_siden'] == ventet, (start, ent._attr_extra_state_attributes['deye_siden'], ventet)
    ent._start_nu = False
    # som skabelonen: hvert 10. s og ved HA-start, husker sine egenskaber – og regner ikke under opstarten (udløserne kobles først på, når HA
    # er startet; før regnede den med de gendannede egenskaber, mens kilderne manglede, og glemte fx en kendt fortegnsfejl)
    b = MK.SENSORER[0]
    assert (b.minut, b.hvert, b.husk, b.start) == (True, '/10', True, True), b
    from homeassistant.core import CoreState
    gemt = {'deye_siden': t - 30, 'fortegn_fejl_siden': t - 600, 'fortegn_sidst': t - 5, 'deye_ok': True}
    ent._attr_extra_state_attributes = dict(gemt); ent.async_write_ha_state = lambda: None
    hass.set_state(CoreState.starting)
    ent._aendret(None)
    assert ent._attr_extra_state_attributes == gemt, 'under opstarten regnes der ikke'
    hass.set_state(CoreState.running)
    ent._aendret(None)
    assert ent._attr_extra_state_attributes != gemt, 'efter starten regnes der'
    # en uventet værdi i en kilde ("nan" giver en fejl i afrundingen): ingen kilde, intet godkendt – den gamle kilde må ikke blive stående
    MA._mappe = lambda h: 'sofar'
    for e in MK.kanaldata.KILDER['sofar'] + ('sensor.min_sofar_system_state',):
        hass.states.async_set(e, 'nan' if e.endswith('load_sys') else 'Grid-connected' if e.endswith('state') else '1')
    L = Laeser(hass, {'sofar_ok': True, 'balance_ok': True, 'balance_fejl_siden': t - 50, 'values': {'battery_soc': '50'}}, 'Sofar')
    v, a, tilg = MK._beregn(L)
    assert (v, a['sofar_ok'], a['values'], a['balance_fejl_siden'], tilg) == ('Ingen', False, {}, t - 50, True), (v, a)
    MA._mappe = lambda h: 'deye_solarman'
    L = Laeser(hass, {'solarman_ok': True, 'deye_ok': True, 'solarman_heartbeat': t, 'deye_siden': t - 999, 'values': {'a': 1}}, 'Deye')
    MK.BEREGN['deye_solarman'], gl = (lambda L: 1 / 0), MK.BEREGN['deye_solarman']
    v, a, _ = MK._beregn(L)
    MK.BEREGN['deye_solarman'] = gl
    assert (v, a['solarman_ok'], a['deye_ok'], a['solarman_heartbeat'], a['deye_siden']) == ('Ingen', False, False, 0, 0), a  # (Deye venter 60 s igen)
    # kommando-tjekket præcis på grænserne (skabelonen: dis > 300, fra_net > 1000 and imp < 200, fra_net > bedt × 1,25 + 300)
    kf = MK._kommandofejl  # (chg, dis, pv, load, imp, bedt)
    assert not kf(0, 300, 0, 0, 0, 0) and kf(0, 301, 0, 0, 0, 0)
    assert not kf(1000, 0, 0, 0, 0, 10000) and kf(1001, 0, 0, 0, 199, 10000) and not kf(1001, 0, 0, 0, 200, 10000)
    assert not kf(925, 0, 0, 0, 500, 500) and kf(926, 0, 0, 0, 500, 500)
    assert not kf(1400, 0, 900, 500, 0, 5000) and kf(1401, 0, 900, 500, 0, 5000), 'solen ind i batteriet tæller ikke som fra nettet'
    # kun de flyttede kanaler får målekilden i Python (de andre har stadig deres trigger-skabelon – ellers to med samme navn)
    for mappe, med in (('deye_solarman', True), ('sunmate', True), ('huawei', True), ('huawei_emma', True), ('sonnen', True), ('growatt', True), (None, False)):
        MA._mappe = lambda h, m=mappe: m
        assert any(getattr(x, '_b', None) and x._b.noegle == 'emhass_maalekilde' for x in SE._nye(hass)) is med, mappe
    dt_util.now = ur
    # opsætningens tjek af inverterens entiteter (installer.entiteter_i_kanal) kender præcis de navne, den gamle skabelon læste
    import re
    from custom_components.wattlas import kanaldata
    for kanal in [k for k in MK.BEREGN if k != 'growatt_sph']:  # (1.1.3 SPH: ingen YAML – tests/test_sph.py)
        gl = {m.group(0) for m in re.finditer(r"\b(sensor|binary_sensor|switch|number|select|button)\.(min_inverter|min_sunmate|min_slave|min_huawei|min_luna|min_hmaaler|min_emma|min_sofar|min_solax|min_solis|min_growatt|min_spf|min_sonnen)_[a-z0-9_]+",
                                               yaml.safe_dump(blok(kanal), allow_unicode=True, width=10000)) if not m.group(0).endswith('_')}
        assert gl <= set(kanaldata.LAESER[kanal]) and (kanal == 'sunmate' or gl == set(kanaldata.LAESER[kanal])), (kanal, gl ^ set(kanaldata.LAESER[kanal]))
        # (SunMate: skabelonen byggede navnene ('sensor.min_sunmate_' ~ k), så det gamle tjek så dem ikke – bevidst forbedring)
    # brugerens navne: installerens prefix (og ekstra prefixer) bruges, som i YAML'en
    falsk = type('H', (), {'config_entries': type('C', (), {'async_entries': lambda self, d: [type('E', (), {'data': {
        'kanal': 'deye_parallel', 'prefix': 'mit_anlaeg', 'ekstra': {'min_slave': 'mit_slave'}}})()]})()})()
    erst = MK.erstatninger(falsk)
    assert MK.navn(erst, 'sensor.min_inverter_load_power') == 'sensor.mit_anlaeg_load_power'
    assert MK.navn(erst, 'sensor.min_slave_battery_power') == 'sensor.mit_slave_battery_power'
    assert MK.navn(erst, MK.DEYE + 'load_power') == MK.DEYE + 'load_power', 'hjemmemåleren har faste navne'
    await hass.async_stop(force=True)
    print(f'Målekilden for alle 12 kanaler i Python = trigger-skabelonen ({n}): OK')


asyncio.run(main())
