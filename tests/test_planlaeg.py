# Omskrivningen fase 4: forløbet i bestilling.planlaeg = script.emhass_test_helios fra før flytningen (tests/tvilling/emhass_forbindelse_fase3.yaml).
# Begge køres i samme scenarier mod den samme falske EMHASS: hvert kald (byte for byte som JSON), beskederne, de gemte tal, hændelsen og
# om det ender med en fejl skal være ens. Kør: python tests/test_planlaeg.py
import asyncio, copy, json, random
from datetime import timedelta
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import bestilling as BE
from homeassistant.components import persistent_notification as pn
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util


class L_(yaml.SafeLoader):
    pass


L_.add_multi_constructor('!', lambda loader, s, n: None)
GAMMEL = yaml.load((REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml').read_text(encoding='utf-8'), L_)
STYRING = yaml.load((REPO / 'tests/tvilling/fase8/wattlas_styring.yaml').read_text(encoding='utf-8'), L_)


async def ny(scenarie, rnd):
    hass = await ny_hass()
    S = hass.states.async_set
    for dom in ('input_boolean', 'input_number', 'input_datetime'):
        assert await async_setup_component(hass, dom, {dom: GAMMEL.get(dom) or {}}), dom
    assert await async_setup_component(hass, 'input_text', {'input_text': STYRING['input_text']})
    assert await async_setup_component(hass, 'persistent_notification', {})
    if scenarie.get('gammel_besked'):  # (en besked fra en tidligere plan, der måtte tage en forbruger ud)
        pn.async_create(hass, 'Planen er regnet uden dem.', 'Wattlas – fleksible forbrugere', 'wattlas_forbruger_udeladt')
    assert await async_setup_component(hass, 'script', {'script': {'emhass_test_helios': GAMMEL['script']['emhass_test_helios']}})
    log = []
    nu = dt_util.now()
    start = (nu.timestamp() // 1800) * 1800

    async def emhass(call):
        d = json.loads(json.dumps(call.data['data'], sort_keys=True))
        log.append((call.data['handling'], json.dumps(d, sort_keys=True)))
        if call.data['handling'] == 'publish-data':
            if 'publish_prefix' not in d:  # den rigtige plan: EMHASS' sensorer
                t = dt_util.now().timestamp()
                rk = lambda k, f: [{'date': dt_util.utc_from_timestamp(start + 1800 * i).isoformat(), k: f(i)} for i in range(48)]  # noqa: E731
                S('sensor.optim_status', scenarie.get('optim', 'Optimal'), timestamp=t)
                S('sensor.p_batt_forecast', '1500', {'battery_scheduled_power': rk('p_batt_forecast', lambda i: 1500)}, timestamp=t)
                S('sensor.soc_batt_forecast', '55', {'battery_scheduled_soc': rk('soc_batt_forecast', lambda i: 55)}, timestamp=t)
                S('sensor.p_grid_forecast', '200', {'forecasts': rk('p_grid_forecast', lambda i: scenarie.get('net', 200))}, timestamp=t)
                S('sensor.p_load_forecast', '900', {'forecasts': rk('p_load_forecast', lambda i: 900)}, timestamp=t)
                S('sensor.p_pv_forecast', '0', {'forecasts': rk('p_pv_forecast', lambda i: 0)}, timestamp=t)
            return {'status': 200, 'content': 'ok'}
        return {'status': scenarie['svar'](d), 'content': 'svar ' * 400}
    hass.services.async_register('wattlas', 'emhass', emhass, supports_response=SupportsResponse.OPTIONAL)
    if scenarie.get('let'):  # Wattlas' lette hjerne i stedet (den rigtige optimering og udgivelse)
        from custom_components.wattlas import emhass as E

        async def let(call):
            log.append((call.data['handling'], json.dumps(json.loads(json.dumps(call.data['data'], sort_keys=True)), sort_keys=True)))
            return await E._let(hass, call.data['handling'], call.data['data'])
        hass.services.async_register('wattlas', 'emhass', let, supports_response=SupportsResponse.OPTIONAL)

    async def vejr(call):
        return {call.data['entity_id'][0] if isinstance(call.data['entity_id'], list) else call.data['entity_id']:
                {'forecast': [{'datetime': dt_util.utc_from_timestamp(start + 3600 * h).isoformat(), 'temperature': 2.0} for h in range(30)]}}
    hass.services.async_register('weather', 'get_forecasts', vejr, supports_response=SupportsResponse.ONLY)

    def gemt(ev):  # den gemte plan tager hændelsen (som sensoren)
        S('sensor.emhass_gemt_plan', dt_util.now().isoformat()); S('binary_sensor.emhass_plan_brugbar', 'on')
    hass.bus.async_listen('emhass_plan_record', gemt)
    haendelser = []
    hass.bus.async_listen('emhass_plan_record', lambda ev: haendelser.append(copy.deepcopy(dict(ev.data))))
    # tilstanden
    S('binary_sensor.wattlas_konfigureret', scenarie.get('konfigureret', 'on'))
    S('sensor.emhass_m_battery_soc', str(scenarie.get('soc', 55)))
    S('sensor.emhass_ui_plan_ladegraense_w', '5000'); S('sensor.emhass_ui_plan_afladegraense_w', '6000')
    S('text.wattlas_solprognose_entitet', 'sensor.helios'); S('text.wattlas_vejr_entitet', 'weather.test')
    fra = start - 3600
    S('sensor.helios', '1', {'forecast': [{'datetime': dt_util.utc_from_timestamp(fra + 900 * k).isoformat(), 'watts': round(rnd.uniform(0, 5000), 1)} for k in range(4 * 40)]})
    if scenarie.get('priser', True):
        S('sensor.wattlas_spotpris', '1', {'raw_today': [{'hour': dt_util.utc_from_timestamp(fra + 3600 * k).isoformat(), 'price': round(rnd.uniform(0, 3), 3)} for k in range(30)]})
    for k, v in (('nettarif_lav', 0.1), ('nettarif_hoej', 0.3), ('nettarif_spids', 0.8), ('elafgift', 0.7), ('tillaeg', 0.05), ('salg_nettarif', 0.01), ('salg_gebyr', 0.02),
                 ('reserve', 20), ('maks_soc', 90), ('maks_eksport_w', 9000), ('slut_soc', 30), ('batteri_kwh', 20), ('maks_netimport_w', 11000), ('max_net_kw', 0),
                 ('slid', 0.25), ('kulde_w_pr_grad', 100), ('maks_ladeeffekt_w', 8000), ('maks_afladeeffekt_w', 9000), ('netladestroem', 10), ('fase_graense_a', 25)):
        S(f'number.wattlas_{k}', str(v))
    S('sensor.emhass_husforbrug_historik', '1', {'data': [[int(x), 800.0] for x in range(int(start - 10 * 86400), int(start), 1800)]})
    S('sensor.emhass_udetemperatur_historik', '1', {'data': [[int(x), 5.0] for x in range(int(start - 10 * 86400) // 3600 * 3600, int(start), 3600)]})
    S('sensor.wattlas_udetemperatur', '3'); S('sensor.wattlas_maks_ladestroem', '100'); S('sensor.wattlas_maks_afladestroem', '120')
    S('binary_sensor.wattlas_storm', scenarie.get('storm', 'off'))
    if 'planvalg' in scenarie:  # (1.1.4: planvalgets række for det igangværende trin)
        S('sensor.emhass_planvalg', 'Frisk', {'row': [start, scenarie['planvalg'], 0, 80]})
    for i in (1, 2):
        f = f'wattlas_forbruger{i}'
        S(f'switch.{f}_aktiv', 'on' if scenarie.get('forbrugere') else 'off'); S(f'number.{f}_effekt', '2000'); S(f'number.{f}_timer', '2')
        S(f'input_number.{f}_koert', '0'); S(f'time.{f}_faerdig', (nu + timedelta(hours=5)).strftime('%H:%M:00'))
    await hass.async_block_till_done()
    return hass, log, haendelser


def facit(hass, log, haendelser, fejl):
    notes = {k: (v.get('title'), v.get('message')) for k, v in pn._async_get_or_create_notifications(hass).items()}
    tal = {e: hass.states.get(e).state for e in ('input_number.emhass_plan_batteri_w', 'input_number.emhass_plan_soc', 'input_number.emhass_plan_net_w',
                                                 'input_boolean.emhass_plan_gyldig', 'input_text.wattlas_hvadhvis_status')}
    h = [{k: v for k, v in x.items() if k != 'time'} for x in haendelser]
    for x in h:
        x['input'] = json.dumps(x['input'], sort_keys=True); x['output'] = json.dumps(x['output'], sort_keys=True); x['settings'] = json.dumps(x['settings'], sort_keys=True)
    hh = tal.pop('input_text.wattlas_hvadhvis_status')
    return {'kald': log, 'beskeder': notes, 'tal': tal, 'hændelser': h, 'fejl': fejl, 'hh_status': hh[:-5]}


async def koer(scenarie, ny_vej, frø):
    hass, log, haendelser = await ny(scenarie, random.Random(frø))
    fejl = None
    try:
        if ny_vej:
            try:
                await BE.planlaeg(hass, scenarie.get('hvadhvis'))
            except BE.Stop:
                pass  # (som kontrol._planlaeg: logges, ingen fejl – før wattlas.planlaeg_tjeneste)
        else:
            await hass.services.async_call('script', 'emhass_test_helios', {'hvadhvis': scenarie['hvadhvis']} if 'hvadhvis' in scenarie else {}, blocking=True)
    except HomeAssistantError:
        fejl = True
    await hass.async_block_till_done()
    f = facit(hass, log, haendelser, fejl)
    await hass.async_stop(force=True)
    return f


SCENARIER = {
    'alt ok': {'svar': lambda d: 200},
    'storm: først uløselig, så med målet = bunden': {'storm': 'on', 'svar': lambda d: 500 if d.get('soc_final') != d.get('battery_minimum_state_of_charge') else 200},
    'storm: kun uden stormen': {'storm': 'on', 'svar': lambda d: 500 if d.get('battery_minimum_state_of_charge', 0) >= 0.8 else 200},
    'forbrugerne: uløselig, til de er taget ud': {'forbrugere': True, 'svar': lambda d: 500 if d.get('number_of_deferrable_loads', 0) > 0 else 200},
    'forbrugerne: den laveste ud': {'forbrugere': True, 'svar': lambda d: 500 if d.get('number_of_deferrable_loads', 0) > 1 else 200},
    'alt fejler': {'forbrugere': True, 'storm': 'on', 'svar': lambda d: 500},
    'hvad-hvis': {'hvadhvis': {'reserve': 30, 'slut_soc': 40, 'max_net_kw': 9, 'slid': 0.3, 'forbruger': True, 'batteri_kwh': 15}, 'forbrugere': True, 'svar': lambda d: 200},
    'hvad-hvis fejler': {'hvadhvis': {'reserve': 30}, 'svar': lambda d: 400},
    'publiceret plan ikke Optimal': {'svar': lambda d: 200, 'optim': 'Infeasible'},
    'publiceret plan over importloftet': {'svar': lambda d: 200, 'net': 20000},
    'ingen priser': {'priser': False, 'svar': lambda d: 200},
    'SOC mangler': {'soc': 'unknown', 'svar': lambda d: 200},
    'startspærren nede': {'konfigureret': 'off', 'svar': lambda d: 200},
}


async def main():
    ur, utc_ur = dt_util.now, dt_util.utcnow
    for navn, sc in SCENARIER.items():
        fast = ur()  # (samme ur for begge veje: under fuld last kunne de to kørsler ellers ligge på hver sin side af et minut/halvtime-skel)
        dt_util.now, dt_util.utcnow = lambda tz=None, f=fast: f.astimezone(tz) if tz else f, lambda f=fast: f.astimezone(dt_util.UTC)
        try:
            gl, py = await koer(sc, False, 7), await koer(sc, True, 7)
        finally:
            dt_util.now, dt_util.utcnow = ur, utc_ur
        # bevidst forskel (PR #4): planloggens minimum_soc er brugerens reserve (gulv 5 %), ikke fast 15 % som i scriptet
        for gh, ph in zip(gl.get('hændelser') or [], py.get('hændelser') or []):
            gs, ps = __import__('json').loads(gh['settings']), __import__('json').loads(ph['settings'])
            assert gs['minimum_soc'] == 15 and ps['minimum_soc'] >= 5, (navn, gs['minimum_soc'], ps['minimum_soc'])
            ph['settings'] = gh['settings'] if {**ps, 'minimum_soc': 15} == gs else ph['settings']
        assert gl == py, (navn, {k: (gl[k], py[k]) for k in gl if gl[k] != py[k]})
        print(f'  {navn}: {len(gl["kald"])} EMHASS-kald, fejl={bool(gl["fejl"])}, beskeder={sorted(gl["beskeder"])}: ens')
    print(f'Forløbet i Python = script.emhass_test_helios ({len(SCENARIER)} scenarier, hvert kald byte for byte): OK')
    # bevidst forskel (audit 4/12 D3): lykkes en rigtig plan med alle forbrugere, fjernes beskeden "regnet uden dem" (scriptet lod den stå)
    for sc, staar in (({'forbrugere': True, 'gammel_besked': True, 'svar': lambda d: 200}, False),
                      ({'forbrugere': True, 'gammel_besked': True, 'svar': lambda d: 500 if d.get('number_of_deferrable_loads', 0) > 1 else 200}, True)):
        f = await koer(sc, True, 7)
        assert ('wattlas_forbruger_udeladt' in f['beskeder']) is staar, (staar, f['beskeder'])
    print('  "Regnet uden forbrugerne" fjernes, når de er med igen: OK')
    # fund 26: batteriet under 5 % (planens gulv). Planen bestilles fra gulvet (soc_init = 5 %): den kan kun holde eller lade, og Wattlas'
    # egen kontrol (SOC ≥ 5 i hver række) godkender den – før blev ingen plan godkendt, og Wattlas ladede ikke selv batteriet op igen
    for navn, sc in (('falsk EMHASS (uløselig, når start < minimum)', {'soc': 3, 'svar': lambda d: 400 if d['soc_init'] < d['battery_minimum_state_of_charge'] else 200}),
                     ('den lette hjerne', {'soc': 3, 'let': True, 'svar': lambda d: 200}),
                     ('den lette hjerne, 0 %', {'soc': 0, 'let': True, 'svar': lambda d: 200})):
        f = await koer(sc, True, 7)
        bestilt = json.loads(next(d for h, d in f['kald'] if h == 'naive-mpc-optim'))
        assert not f['fejl'] and f['tal']['input_boolean.emhass_plan_gyldig'] == 'on', (navn, f['fejl'], f['tal'], f['beskeder'])
        assert bestilt['soc_init'] == bestilt['battery_minimum_state_of_charge'] == 0.05, (navn, bestilt['soc_init'], bestilt['battery_minimum_state_of_charge'])
        assert json.loads(f['hændelser'][0]['input'])['soc_init'] == sc['soc'] / 100, 'planloggen viser den målte SOC'
        print(f'  SOC {sc["soc"]} % – {navn}: planen godkendes: OK')
    # 1.1.4: 20 min inde i trinnet trækkes soc_init tilbage med det, planvalgets række for trinnet flytter batteriet i den tid (bestilling.soc_trin);
    # planloggen viser stadig den målte SOC
    midt = dt_util.as_local(dt_util.utc_from_timestamp((ur().timestamp() // 1800) * 1800 + 1200))
    dt_util.now, dt_util.utcnow = lambda tz=None: midt.astimezone(tz) if tz else midt, lambda: midt.astimezone(dt_util.UTC)
    try:
        for p0, ventet in ((-4000, 55 - 4000 * .95 * (20 / 60) / 20000 * 100), (3000, 55 + 3000 / .95 * (20 / 60) / 20000 * 100), (None, 55)):
            f = await koer({'svar': lambda d: 200, **({'planvalg': p0} if p0 is not None else {})}, True, 7)
            bestilt = json.loads(next(d for h, d in f['kald'] if h == 'naive-mpc-optim'))
            assert abs(bestilt['soc_init'] * 100 - ventet) < 1e-6 and not f['fejl'], (p0, bestilt['soc_init'], ventet, f['fejl'])
            assert json.loads(f['hændelser'][0]['input'])['soc_init'] == .55, 'planloggen viser den målte SOC'
        # hvad-hvis med et andet batteri (20 → 40 kWh): samme tilbagetrækning, omregnet til det andet batteri
        f = await koer({'svar': lambda d: 200, 'planvalg': -4000, 'hvadhvis': {'batteri_kwh': 40}}, True, 7)
        bestilt = json.loads(next(d for h, d in f['kald'] if h == 'naive-mpc-optim'))
        assert abs(bestilt['soc_init'] * 100 - (55 - 4000 * .95 * (20 / 60) / 20000 * 100) * .5) < 1e-6, bestilt['soc_init']
    finally:
        dt_util.now, dt_util.utcnow = ur, utc_ur
    print('  Midt i trinnet: soc_init trukket tilbage med trinnets plan (ladning, salg, ingen række = målt, hvad-hvis): OK')


if __name__ == '__main__':
    asyncio.run(main())
