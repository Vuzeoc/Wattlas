# Omskrivningen fase 3: overblikkets prognoser og prisniveauet i Python (prognoser.py) = trigger-skabelonerne fra 0.9.0
# (tests/tvilling/wattlas_prognoser.yaml og wattlas_status.yaml):
# skabelonens variabler regnes først (som når den udløses), så tilstand, tilgængelighed og egenskaber – på tilfældige planer og priser,
# også over sommertid og med kvarterpriser. Kør: python tests/test_prognoser.py
import asyncio, random, time
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import prognoser as PG
from custom_components.wattlas.hjaelpere import HJAELPERE
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import template as T
from homeassistant.util import dt as dt_util


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    blokke = {}
    for fil in ('wattlas_prognoser', 'wattlas_status'):  # (prisniveauet lå i wattlas_status.yaml)
        tekst = (REPO / f'tests/tvilling/{fil}.yaml').read_text(encoding='utf-8')
        for h in HJAELPERE:
            tekst = tekst.replace(h.gammel, h.entity_id)
        blokke |= {b['sensor'][0]['unique_id']: b for b in yaml.safe_load(tekst)['template'] if 'triggers' in b and b.get('sensor')}
    for b in [x for x in PG.SENSORER if not x.husk]:
        s = blokke[b.noegle]['sensor'][0]
        assert (b.navn, b.ikon, b.device_class, b.enhed, b.minut) == (s['name'], s.get('icon'), s.get('device_class'), s.get('unit_of_measurement'), True), b.noegle
    rnd = random.Random(19)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731

    ur, nu = dt_util.now, [dt_util.now()]  # alle tider på døgnet (begge sider bruger dt_util.now) – ellers afhang udfaldene af klokken
    dt_util.now = lambda tz=None: nu[0]

    def tilfaeldig():
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = ur() + __import__("datetime").timedelta(seconds=rnd.uniform(-43200, 43200))
        t = nu[0].timestamp()
        slot = (t // 1800) * 1800
        rows = [[slot + 1800 * (i + vaelg(0, 0, -2)), vaelg(-1000, 0, 2000), 0, vaelg(rnd.uniform(5, 100), 99, 100, 16, 15, 80, '50', 'x')]
                for i in range(rnd.randint(0, 30))] + vaelg([], [], [[1, 2, 3]], [['x', 1, 2, 3]])
        S(PG.PLAN, dt_util.utc_from_timestamp(t - vaelg(100, 3000, 7300, -50)).isoformat(), {'schema': vaelg(1, 1, 2, None), 'rows': vaelg(rows, rows, None)})
        S(PG.RESERVE, str(vaelg(15, 5, 2, 40, 'unknown'))); S(PG.MAKS, str(vaelg(100, 90, 0, 60, 'x')))
        S(PG.STORM, vaelg('on', 'off')); S(PG.OVERTAGET, vaelg('on', 'off'))
        fra = dt_util.start_of_local_day().timestamp()
        trin = vaelg(3600, 900)
        raekker = [{'hour': vaelg(dt_util.utc_from_timestamp(fra + trin * i).isoformat(), dt_util.as_local(dt_util.utc_from_timestamp(fra + trin * i)).isoformat()),
                    'price': vaelg(round(rnd.uniform(-0.5, 4), 4), 1.2, 'x', None)} for i in range(int(48 * 3600 / trin)) if rnd.random() > .05]
        S(PG.SPOT, '1', {'raw_today': raekker[:len(raekker) // 2], 'raw_tomorrow': vaelg(raekker[len(raekker) // 2:], [], None)})
        for e in (PG.LAV, PG.HOEJ, PG.SPIDS, PG.AFGIFT, PG.TILLAEG):
            S(e, str(vaelg(round(rnd.uniform(0, 1), 3), 0, 'unknown')))

    def render(s, v):
        try:
            return T.Template(s, hass).async_render(v)
        except TemplateError:
            return None

    ens, udfald, niveauer = 0, {}, set()
    for runde in range(1500):
        tilfaeldig()
        L = PG.Laeser(hass)
        for b in [x for x in PG.SENSORER if not x.husk]:
            blok = blokke[b.noegle]
            v = {}
            for navn, s in blok['actions'][0]['variables'].items():  # variablerne i rækkefølge (hver kan bruge de forrige)
                v[navn] = T.Template(s, hass).async_render(v)
            s = blok['sensor'][0]
            ok_gl = T.Template(s['availability'], hass).async_render(v)
            vaerdi, attr, ok = b.beregn(L)
            assert ok == ok_gl, (runde, b.noegle, ok, ok_gl, v)
            udfald.setdefault(b.noegle, set()).add(ok)
            if not ok:
                continue
            assert str(vaerdi) == str(T.Template(s['state'], hass).async_render(v)), (runde, b.noegle, vaerdi, T.Template(s['state'], hass).async_render(v))
            for a, sk in (s.get('attributes') or {}).items():
                assert attr.get(a) == render(sk, v), (runde, b.noegle, a, attr.get(a), render(sk, v))
            ens += 1
            if b.noegle == 'wattlas_prisniveau':
                niveauer.add(vaerdi)
    # (antallet afhænger af klokken: sent på dagen er der færre timer tilbage, og uden morgendagens priser er flere utilgængelige)
    dt_util.now = ur
    assert ens > 1000 and all(len(x) == 2 for x in udfald.values()) and niveauer == {'billig', 'normal', 'dyr'}, (ens, udfald, niveauer)
    print(f'Overblikkets prognoser i Python = trigger-skabelonerne fra 0.9.0 og prisniveauet ({ens} sammenligninger): OK')

    # den time, der lige er startet, holdes 1 minut (så en tidspunkt-udløser på sensoren når at køre); derefter regnes fra næste hele time
    from datetime import timedelta
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    hel = dt_util.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    S(PG.SPOT, '1', {'raw_today': [{'hour': (hel + timedelta(hours=i)).isoformat(), 'price': p} for i, p in enumerate((0.1, 0.5, 0.9))], 'raw_tomorrow': []})

    class Ur(PG.Laeser):
        def __init__(self, h, nu):
            super().__init__(h); self._nu = nu

        def nu(self):
            return self._nu
    assert PG._billigst(Ur(hass, hel + timedelta(seconds=30)))[0] == hel.timestamp(), 'første minut: timen, der lige er startet, tæller'
    assert PG._billigst(Ur(hass, hel + timedelta(seconds=90)))[0] == (hel + timedelta(hours=1)).timestamp(), 'derefter: fra næste hele time'
    print('Billigste time: den lige startede time holdes 1 minut: OK')
    await hass.async_stop(force=True)



async def dagsplan():
    """Dagsplanen (trigger-skabelon kl. 23:50 med `this`) = 0.9.0 på tilfældige EMHASS-serier, publiceringstider og forrige planer."""
    from datetime import timedelta
    from homeassistant import core
    hass = await ny_hass()
    S = hass.states.async_set
    blok = next(x for x in yaml.safe_load((REPO / 'tests/tvilling/wattlas_dagsplan.yaml').read_text(encoding='utf-8'))['template']
                if 'triggers' in x and x['sensor'][0]['unique_id'] == 'wattlas_dagsplan')
    g, b = blok['sensor'][0], next(x for x in PG.SENSORER if x.noegle == 'wattlas_dagsplan')
    assert (b.navn, b.ikon, b.husk, b.kl) == (g['name'], g['icon'], True, tuple(int(x) for x in blok['triggers'][0]['at'].split(':')))
    rnd = random.Random(43)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens = 0
    for _ in range(600):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = ur().replace(hour=23, minute=50, second=0, microsecond=0) + timedelta(days=rnd.randint(-200, 200))
        start = dt_util.start_of_local_day(nu[0] + timedelta(days=1))
        trin = vaelg(1800, 900)
        tider = [start + timedelta(seconds=trin * i) for i in range(int(86400 / trin) + vaelg(0, 4, -4))]
        tekst = lambda t: str(t).replace('T', ' ')  # noqa: E731  (som EMHASS: '2030-01-16 00:00:00+01:00')
        pub = nu[0].timestamp() - 300
        S('sensor.p_pv_forecast', '1', {'forecasts': [{'date': tekst(t), 'p_pv_forecast': vaelg(round(rnd.uniform(0, 9000), 1), '120', None, 'x')} for t in tider]}, timestamp=pub)
        for n, eid, attr, key in PG._SERIER:
            if rnd.random() < .85:
                S(eid, '1', {attr: [{'date': tekst(t), key: vaelg(round(rnd.uniform(-5000, 5000), 2), round(rnd.uniform(-1, 6), 4), 0, '1.5', None)} for t in tider if rnd.random() < .95]},
                  timestamp=pub + vaelg(0, 10, 700, 800, -900))
        forrige = vaelg({}, {'plan': [[1, 2, 3, 4, 0.5, 0.2]]})
        tidl = vaelg('unknown', '2030-01-15', 'unavailable')
        v = {'this': core.State('sensor.wattlas_dagsplan', tidl, forrige)}
        tilstand, attr, ok = b.beregn(PG.Laeser(hass, forrige, None if tidl == 'unknown' else tidl))
        assert ok and tilstand == T.Template(g['state'], hass).async_render(v, parse_result=False), (tilstand,)
        for a, sk in g['attributes'].items():
            assert attr[a] == T.Template(sk, hass).async_render(v), (a, attr[a], T.Template(sk, hass).async_render(v))
        ens += 1
    dt_util.now = ur
    print(f'Dagsplanen i Python = trigger-skabelonen fra 0.9.0 ({ens} sammenligninger): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
asyncio.run(dagsplan())
