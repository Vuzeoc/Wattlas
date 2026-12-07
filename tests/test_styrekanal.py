# Omskrivningen fase 7: styrekanalen (binary_sensor.emhass_styrekanal_ok) i Python (styrekanal.py) = skabelonen i hver af de 12 kanalers
# emhass_maalinger.yaml fra før flytningen (tests/tvilling/kanaler_fase7/<kanal>.yaml). Hvert tik får begge samme tilfældige tilstande:
# kanalens skrive-entiteter (tal, tekst, unknown, unavailable, manglende), programmerne, målekildens egenskaber (sand/1/falsk, friske/gamle/
# fremtidige tider), Huaweis enheder i registret og Deye-parallels slave (ens/forskellig, ændret for nylig/længe siden).
# Derudover: brugerens prefix, sensoren lytter på alt, skabelonen læste, og den findes kun for en kendt kanal. Kør: python tests/test_styrekanal.py
import asyncio, random, re
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import maalinger as MA, styrekanal as SK
from custom_components.wattlas.maalekilde import MK
from custom_components.wattlas.strompris import Laeser
from homeassistant.helpers import device_registry as dr, entity_registry as er, template as T
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)


def skabelon(kanal):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_fase7/{kanal}.yaml').read_text(encoding='utf-8'), L_)
    return next(s for b in d['template'] for s in b.get('binary_sensor', []) or [] if s.get('unique_id') == 'emhass_styrekanal_ok')


async def main():
    hass = await ny_hass()
    rnd = random.Random(30)
    v = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]
    dt_util.now = lambda tz=None: nu[0]
    # Huawei: batteri og inverter skal være enheder i registret (skabelonens device_id(...) is not none)
    falsk_entry = type('E', (), {'entry_id': 'falsk', 'domain': 'huawei_solar', 'disabled_by': None, 'state': None})()
    gl_get = hass.config_entries.async_get_entry
    hass.config_entries.async_get_entry = lambda eid: falsk_entry if eid == 'falsk' else gl_get(eid)
    dreg, ereg = dr.async_get(hass), er.async_get(hass)
    enhed = dreg.async_get_or_create(config_entry_id='falsk', identifiers={('huawei_solar', 'luna')}, name='LUNA').id
    ereg.async_get_or_create('sensor', 'huawei_solar', 'soc', suggested_object_id='min_luna_state_of_capacity', device_id=enhed)
    ereg.async_get_or_create('sensor', 'huawei_solar', 'pv', suggested_object_id='min_huawei_input_power')  # (ingen enhed)
    n = {}
    GODE = {'working_mode': ('maximise_self_consumption',), 'ess_control_mode': ('maximum_self_consumption', 'third_party_dispatch'),
            'vpp_status': ('Enabled',), 'time_of_use': ('on', 'Enabled'), 'timeofuse': ('on',)}
    for kanal, k in ((m, x) for m, x in SK.KANALER.items() if m != 'growatt_sph'):  # (1.1.3 SPH: ingen YAML-facit – tests/test_sph.py)
        s = skabelon(kanal)
        assert set(s) == {'name', 'unique_id', 'default_entity_id', 'state'}, s  # (ingen forsinkelse, tilgængelighed eller egenskaber)
        tpl = T.Template(s['state'], hass)
        MA._mappe = lambda h, x=kanal: x
        L = Laeser(hass)
        kilder = set(SK._kilder(L))
        laest = set(re.findall(r"\b(?:sensor|binary_sensor|switch|number|select|button)\.[a-z0-9_]+[a-z0-9]", s['state'])) - {MK} - set(
            re.findall(r"device_id\('([a-z0-9_.]+)'\)", s['state']))  # (registret: ingen tilstand at lytte på – heller ikke for skabelonen)
        bygget = {e for e in kilder if any(p in e for p in ('program_', 'netladning_p', 'charge_p', 'time_point_', 'timepoint_'))}
        laest = {e for e in laest if not any(x.startswith(e) and x != e for x in kilder)}  # (halve navne, skabelonen sætter sammen: 'program_'~i~…)
        assert laest <= kilder, (kanal, laest - kilder)  # (sensoren lytter på alt, skabelonen læste)
        assert bygget, kanal
        alle = sorted((kilder - {MK}) | {'sensor.min_huawei_input_power', 'sensor.min_luna_state_of_capacity'})
        tael = {True: 0, False: 0}
        for tik in range(1500):
            nu[0] += timedelta(seconds=v(10, 30, 70))
            t = nu[0].timestamp()
            god = rnd.random() < .8
            for e in alle:
                if rnd.random() < (.003 if god else .05):
                    hass.states.async_remove(e); continue
                if e.startswith(('select.', 'switch.')) or e.endswith(('_status', '_state')):
                    x = v('on', 'on', 'on', 'Enabled', 'Enabled', 'Disabled', 'maximise_self_consumption', 'maximum_self_consumption', 'third_party_dispatch',
                          'off', 'Normal')
                elif e.endswith('_control_mode'):
                    x = v('2', '2', '2', '1')
                else:
                    x = v('5', '2', '100', '1.5', '0') if god else v('5', 'x', 'unknown', '')
                for slut, gode in GODE.items():  # (driftstilstande, kanalen kan styre i – ellers bliver den sjældent klar)
                    if e.endswith(slut) and rnd.random() < .7:
                        x = v(*gode)
                if rnd.random() < (.002 if god else .05):
                    x = v('unknown', 'unavailable')
                attr = {'max': v(5000, 5000, 5000, 'x', None)} if 'maximum_' in e and e.endswith('_power') else {}
                if kanal == 'sonnen' and e.endswith('_status'):
                    attr = {'OperatingMode': v(2, '10', None, 'x') if not god else v(2, '10')}
                gl = hass.states.get(e)
                if gl is not None and gl.state != x and rnd.random() < .7:
                    x = gl.state  # (ofte uændret, så "ændret for over 3 min siden" også ses)
                hass.states.async_set(e, x, attr)
                if gl is None or gl.state != x:
                    hass.states.get(e).last_changed = nu[0] - timedelta(seconds=v(5, 100, 200, 400))
            for e in alle:  # (Deye parallel: slaven følger oftest masteren)
                if '.min_slave_' in e and (m := hass.states.get(e.replace('.min_slave_', '.min_inverter_'))) and rnd.random() < .8:
                    hass.states.async_set(e, m.state, dict(m.attributes))
            hass.states.async_set(MK, 'x', {'solarman_heartbeat': t - v(5, 50, 95, -5), 'sunmate_heartbeat': t - v(5, 50, 95),
                                            'sample_time': t - v(5, 20, 30, 95, -5), **{a: v(True, True, 1, False, 'true', None)
                                            for a in ('huawei_ok', 'sofar_ok', 'solax_ok', 'solis_ok', 'growatt_ok', 'spf_ok', 'sonnen_ok')}})
            ereg.async_update_entity('sensor.min_huawei_input_power', device_id=enhed if rnd.random() < .85 else None)
            forventet = tpl.async_render()
            assert isinstance(forventet, bool), (kanal, forventet)
            py, attr, tilg = SK._beregn(Laeser(hass))
            assert tilg and attr == {} and py is forventet, (kanal, tik, py, forventet)
            tael[py] += 1
        assert min(tael.values()) > 20, (kanal, tael)
        n[kanal] = tael
    # brugerens navne: installerens prefix
    SK.erstatninger = lambda h: {'min_inverter': 'mit_anlaeg'}
    MA._mappe = lambda h: 'deye_solarman'
    assert 'number.mit_anlaeg_program_1_soc' in SK._kilder(Laeser(hass)) and 'select.mit_anlaeg_time_of_use' in SK._kilder(Laeser(hass))
    # binær, og regnes også hvert minut: friskheden og slavens 3 min bruger now() – uden det kunne den stå "on", når målekilden går i stå
    assert (SK.SENSORER[0].domaene, SK.SENSORER[0].minut, SK.SENSORER[0].husk) == ('binary_sensor', True, False), SK.SENSORER[0]
    # kun en kendt kanal får sensoren (ellers ingen styrekanal – som uden kanalens YAML)
    for mappe, med in (('deye_solarman', True), ('sonnen', True), (None, False), ('emaldo', False)):
        MA._mappe = lambda h, m=mappe: m
        assert SK._kendt(hass) is med, mappe
    dt_util.now = ur
    await hass.async_stop(force=True)
    print(f'Styrekanalen for alle 12 kanaler i Python = skabelonen ({n}): OK')


asyncio.run(main())
