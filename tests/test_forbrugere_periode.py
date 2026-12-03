# Omskrivningen fase 5: "ny periode" for de fleksible forbrugere i Python (forbrugere.nulstil/opret_perioder) = automationerne
# wattlas_forbrugerN_nulstil fra før flytningen (tests/tvilling/wattlas_forbruger2_fase4.yaml). 1) Beslutningen: automationens betingelse
# (med this.attributes.last_triggered) og Python på samme frosne tid (også sommertidsdagene), færdig-tidspunkt (også ugyldigt) og sidste
# nulstilling. 2) Forløbet: nulstil én gang pr. periode, aldrig ved den første kørsel efter flytningen (hukommelsen er væk), og hukommelsen
# overlever en genstart (HA's lager). Kør: python tests/test_forbrugere_periode.py
import asyncio, random
from datetime import datetime, timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import forbrugere as FB
from homeassistant.helpers.template import Template, result_as_boolean
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
AUT = next(a for a in yaml.load((REPO / 'tests/tvilling/wattlas_forbruger2_fase4.yaml').read_text(encoding='utf-8'), L_)['automation']
           if a['id'] == 'wattlas_forbruger2_nulstil')
FAERDIG = 'time.wattlas_forbruger2_faerdig'


async def beslutning(hass):
    skabelon = Template(AUT['conditions'][0]['value_template'], hass)
    tjek = lambda h, v: result_as_boolean(skabelon.async_render(v, parse_result=False))  # noqa: E731 – som HA's template-betingelse
    rnd = random.Random(8)
    ur, nu = dt_util.now, [None]
    dt_util.now = lambda tz=None: nu[0]
    tz = dt_util.get_default_time_zone()
    n = {True: 0, False: 0}
    for runde in range(4000):
        dag = rnd.choice((datetime(2030, 3, 31), datetime(2030, 10, 27), datetime(2030, 6, 12), datetime(2030, 12, 31)))
        nu[0] = (dag + timedelta(minutes=rnd.randint(0, 24 * 60 - 1), seconds=rnd.choice((0, 30)))).replace(tzinfo=tz)
        f = rnd.choice(('06:00:00', '00:00:00', '23:59:00', '02:30:00', '12:00:00', '07:15:00')) if rnd.random() < .9 else rnd.choice(('unknown', 'unavailable'))
        hass.states.async_set(FAERDIG, f)
        sidst = None if rnd.random() < .1 else nu[0] - timedelta(minutes=rnd.choice((1, 30, 300, 1000, 1440, 1500, 3000)))
        try:
            yaml_ok = tjek(hass, {'this': {'attributes': {'last_triggered': sidst}}})
        except Exception:  # noqa: BLE001 – en betingelse, der fejler, kører ikke automationen
            yaml_ok = False
        assert bool(yaml_ok) == FB._ny_periode(f, sidst), (runde, nu[0], f, sidst, yaml_ok)
        n[bool(yaml_ok)] += 1
    dt_util.now = ur
    assert n[True] > 500 and n[False] > 500, n
    return n


async def forloeb(hass):
    kald = []
    hass.services.async_register('number', 'set_value', lambda call: kald.append(call.data['entity_id'][0]))  # (fase 8: de kørte timer er integrationens)
    for i in (1, 2, 3):
        hass.states.async_set(f'time.wattlas_forbruger{i}_faerdig', (dt_util.now() - timedelta(minutes=10)).strftime('%H:%M:%S'))
    sidst = {}
    assert not await FB.nulstil(hass, 2, sidst) and not kald, 'første kørsel efter flytningen: ingen nulstilling'
    assert not await FB.nulstil(hass, 2, sidst), 'perioden er allerede regnet som nulstillet'
    sidst['2'] -= timedelta(days=1)  # (som om den blev misset)
    assert await FB.nulstil(hass, 2, sidst) and kald == ['number.wattlas_forbruger2_koert'], kald
    assert not await FB.nulstil(hass, 2, sidst), 'kun én gang pr. periode'
    hass.states.async_set('time.wattlas_forbruger2_faerdig', 'unavailable'); sidst2 = {}
    assert not await FB.nulstil(hass, 2, sidst2) and sidst2 == {}, 'ugyldigt tidspunkt: intet huskes'
    hass.states.async_set('time.wattlas_forbruger2_faerdig', (dt_util.now() - timedelta(minutes=10)).strftime('%H:%M:%S')); kald.clear()
    assert not await FB.nulstil(hass, 2, sidst2) and not kald, 'tidspunktet bliver gyldigt: stadig ingen nulstilling midt i perioden'
    # hukommelsen i HA's lager: opret_perioder gemmer og læser den igen efter en "genstart"
    from homeassistant.helpers.storage import Store
    lager = Store(hass, 1, 'wattlas.forbrugere_periode')
    gl = {'1': (dt_util.now() - timedelta(days=2)).isoformat(), '2': dt_util.now().isoformat(), '3': None}
    await lager.async_save(gl)
    kald.clear()
    stop = FB.opret_perioder(hass)
    for _ in range(20):
        await asyncio.sleep(.05); await hass.async_block_till_done()
    stop()
    assert kald == ['number.wattlas_forbruger1_koert'], kald  # (3: ingen gemt dato = som første gang efter flytningen: ingen nulstilling)
    gemt = await Store(hass, 1, 'wattlas.forbrugere_periode').async_load()
    assert gemt['2'] == gl['2'] and gemt['1'] > (dt_util.now() - timedelta(minutes=1)).isoformat(), gemt


async def main():
    hass = await ny_hass()
    n = await beslutning(hass)
    await forloeb(hass)
    print(f'Ny periode i Python = automationerne ({n}), én gang pr. periode, ikke efter flytningen, husket efter genstart: OK')
    await hass.async_stop(force=True)


asyncio.run(main())
