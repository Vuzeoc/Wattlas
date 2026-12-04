# Omskrivningen fase 5½: wattlas.diagnose (diagnose.gem) = script.emhass_diagnose_log fra før flytningen (tests/tvilling/scripts_fase5.yaml).
# To HA'er får samme tilfældige målinger (tal, tekst, unknown/unavailable, manglende, nan/inf, skæve alderstider) og samme frosne ur;
# hændelsen emhass_diagnose_record (årsag + øjebliksbillede) og loglinjen (system_log.write) skal være ens – også når øjebliksbilledet ikke
# kan tolkes (en egenskab, der ikke er en simpel værdi, gør det til tekst). Kør: python tests/test_tjenester_diagnose.py
import asyncio, random, re
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import diagnose as D, tjenester as TJ
from homeassistant import core
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

SCRIPT = yaml.safe_load((REPO / 'tests/tvilling/scripts_fase5.yaml').read_text(encoding='utf-8'))['script']['emhass_diagnose_log']
TAL = ('230', '231.5', '209.9', '250.1', '52.5', '44.9', '58', '59.5', '0', '-1500', '4500', '50', '100', '100.05', '-0.1', 'nan', 'inf', '1e3')
ANDET = ('unknown', 'unavailable', 'Normal', 'Fejl', 'on', 'off', '', 'x')


async def koer(vej, seed):
    rnd = random.Random(seed)
    hass = await ny_hass()
    if vej == 'yaml':
        assert await async_setup_component(hass, 'script', {'script': {'emhass_diagnose_log': SCRIPT}})
    else:
        TJ.opret(hass)
    log = []
    hass.services.async_register('system_log', 'write', lambda call: None)

    @callback
    def spy(ev):
        if ev.event_type == 'emhass_diagnose_record':
            log.append(('hændelse', repr(ev.data['cause']), repr(ev.data['snapshot'])))
        elif ev.data.get('domain') == 'system_log':
            log.append(('log', repr(sorted(ev.data['service_data'].items()))))
    hass.bus.async_listen(EVENT_CALL_SERVICE, spy)
    hass.bus.async_listen('emhass_diagnose_record', spy)
    ur, nu = dt_util.now, [datetime(2030, 3, 4, 10, 0, tzinfo=dt_util.get_default_time_zone())]  # (fast ur: ens i begge HA'er)
    dt_util.now = lambda tz=None: nu[0]
    v = lambda *x: rnd.choice(x)  # noqa: E731
    for n in range(60):
        nu[0] = nu[0] + timedelta(seconds=rnd.randint(1, 4000))
        god = rnd.random() < .2  # (alt i orden: ingen grunde)
        for k in (*D._MAALT, 'battery_soc'):
            e = D._P + k
            if rnd.random() < .08 and not god:
                hass.states.async_remove(e); continue
            x = v(*TAL) if rnd.random() < .75 else v(*ANDET)
            if k == 'inverter_status':
                x = v('Normal', 'Normal', 'Fejl', 'unavailable')
            if god:
                x = {'battery_soc': '50', 'battery_voltage': '52.5', 'inverter_status': 'Normal'}.get(k, '230' if 'grid_current' in k else v('1500', '-3000', '0'))
            t0 = nu[0].timestamp() - rnd.choice((0, 3.25, 60, 7200))
            hass.states.async_set(e, x, {}, timestamp=t0)
            if rnd.random() < .5:  # (samme værdi meldt igen: last_reported nyere end last_changed)
                hass.states.async_set(e, x, {}, timestamp=t0 + rnd.choice((0.04, 1.5, 30)))
        for e in ('binary_sensor.emhass_ui_beskeddata_ok', 'binary_sensor.emhass_styrekanal_ok', 'binary_sensor.emhass_ui_data_frisk',
                  'binary_sensor.emhass_ui_plan_frisk', 'switch.emhass_styring_aktiv', 'switch.wattlas_netladning',
                  *(f'binary_sensor.emhass_ui_{a}' for a in D._ALARMER)):
            if rnd.random() < .9 or god:
                hass.states.async_set(e, 'on' if god and e.endswith('beskeddata_ok') else v('on', 'on', 'off', 'unavailable'))
            else:
                hass.states.async_remove(e)
        hass.states.async_set('sensor.emhass_maalekilde', v('deye', 'huawei', 'unknown'), {'raw_reported': v('2030-01-01T10:00:00+00:00', None, 12.5)})
        hass.states.async_set('sensor.emhass_planvalg', v('Frisk', 'Reserve', 'Ingen'))
        hass.states.async_set('input_number.emhass_plan_batteri_w', v('-2500.0', '0.0', 'unknown'))
        for e in ('sensor.emhass_ui_periode_soc', 'sensor.emhass_ui_periode_effekt'):
            hass.states.async_set(e, v('80', '-3000', 'unknown'))
        if rnd.random() < .85:
            hass.states.async_set(D._ESU, v('1.25', '0', 'unknown'), {
                'mistanke': v(True, False, None), 'gyldig': v(True, False), 'soc': v(55.5, None, '60'), 'watt': v(-2000, 0.5, None),
                'tid': v('2030-01-01T10:00:00+01:00', None, datetime(2030, 1, 1, 10, tzinfo=dt_util.get_default_time_zone()))},
                timestamp=nu[0].timestamp() - rnd.choice((0, 12.5, 900)))
        else:
            hass.states.async_remove(D._ESU)
        aarsag = v('Fem-minutters prøve under fejl', 'binary_sensor.emhass_ui_datafejl: off -> on', '123', '[1, 2]', 'None', ' æøå ', None)
        d = {} if aarsag is None else {'cause': aarsag}
        dom, tj = ('script', 'emhass_diagnose_log') if vej == 'yaml' else ('wattlas', 'diagnose')
        for _ in range(v(1, 1, 2)):  # (to på én gang: queued, i rækkefølge)
            await hass.services.async_call(dom, tj, d, blocking=False, context=core.Context())
        await hass.async_block_till_done()
    dt_util.now = ur
    await hass.async_stop(force=True)
    return log


# Bevidst forskel (audit 3/12 C11): scriptet læste SOC-sensoren to gange ("original" og "hjælper" = samme tal), så "uden for 0–100 %" stod
# altid to gange, og "afviger" kunne aldrig ske. Python melder den én gang: scriptets anden linje fjernes her – i hændelsen (repr), i
# øjebliksbilledet som tekst (\'…\') og i loglinjens JSON ("…"). Den står altid lige efter "Original SOC …" (samme betingelse).
HJAELPER = re.compile(r''', ?(\\?['"])SOC-hjælper uden for 0–100 %\1''')
fjernet = [0]


def uden_hjaelper(x):
    ud = []
    for s in x:
        s, n = HJAELPER.subn('', s)
        fjernet[0] += n
        ud.append(s)
    return tuple(ud)


async def main():
    n = {'hændelser': 0, 'tekst': 0, 'grunde': 0, 'ingen grunde': 0}
    for seed in range(25):
        y, p = await koer('yaml', seed), await koer('python', seed)
        assert not any('SOC-hjælper' in s or 'afviger' in s for x in p for s in x), 'Python melder SOC én gang'
        y = [uden_hjaelper(x) for x in y]
        if y != p:
            a, b = next(((a, b) for a, b in zip(y, p) if a != b), (len(y), len(p)))
            i = next((i for i, (c, d) in enumerate(zip(str(a), str(b))) if c != d), 0)
            raise AssertionError((seed, str(a)[max(0, i - 150):i + 80], str(b)[max(0, i - 150):i + 80]))
        for x in y:
            if x[0] == 'hændelse':
                n['hændelser'] += 1
                n['tekst'] += x[2].startswith(("'", '"'))  # (øjebliksbilledet kunne ikke tolkes: tekst)
                n['grunde'] += "'control_reasons': ['" in x[2]
                n['ingen grunde'] += "'control_reasons': []" in x[2]
    assert all(x > 10 for x in n.values()) and fjernet[0] > 50, (n, fjernet)
    print(f'Diagnosen i Python = scriptet (25 × 60 kald, {n}): OK')


asyncio.run(main())
