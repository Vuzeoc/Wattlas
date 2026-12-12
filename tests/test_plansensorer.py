# Den lette hjernes plan-sensorer som rigtige entiteter (1.1.7, HACS-review 10/12) – tvilling mod 1.1.6's hass.states.async_set:
# samme tilstand og egenskaber for alle præfikser og de udskydelige laster, skrevet ved hver udgivelse (last_reported), ingen "_2",
# fejlkode når navnet er optaget, og væk igen ved skift til EMHASS. Kør: python tests/test_plansensorer.py
import asyncio, logging, pathlib, sys, types
if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):
        mod = types.ModuleType(m); mod.__getattr__ = lambda n: (lambda *a, **k: (0, 0)); sys.modules[m] = mod
sys.dont_write_bytecode = True
REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from homeassistant import core  # noqa: E402
from homeassistant.exceptions import HomeAssistantError  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers.entity_platform import EntityPlatform  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
import custom_components.wattlas.emhass as E  # noqa: E402

# 1.1.6's _udgiv (tvillingen), uændret fra 6f989e9
_ns = {'HomeAssistant': core.HomeAssistant, 'dt_util': dt_util}
exec((REPO / 'tests/tvilling/emhass_udgiv_116.py').read_text(encoding='utf-8'), _ns)
GAMMEL = _ns['_udgiv']

N = 48
PLAN = {'start_ts': 1797000000 // 1800 * 1800, 'trin_s': 1800, 'p_pv': [float(i * 37 % 900) for i in range(N)], 'p_load': [1000.123456] * N,
        'p_batt': [(-1) ** i * 1234.56789 for i in range(N)], 'soc': [50 + i / 3 for i in range(N)], 'p_grid': [0.0] * N,
        'koeb': [2.345678] * N, 'salg': [0.5] * N, 'laster': [[2000.0] * N, [0.0] * N, [3000.0] * N], 'total': -12.3456}
EGNE = [{'entity_id': 'sensor.p_deferrable0', 'friendly_name': 'Wattlas fleksibel forbruger'}, {'entity_id': 'sensor.wattlas_forbruger2_plan'},
        {'entity_id': 'sensor.wattlas_lader_plan', 'friendly_name': 'Wattlas elbil'}]
UDGIVELSER = [('', EGNE, 3), ('hh_', [], 0), ('skaansom_', [], 0), ('', [None, {}], 2)]


sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402  (HA med registrene)


def platform(hass):
    return EntityPlatform(hass=hass, logger=logging.getLogger('test'), domain='sensor', platform_name='wattlas', platform=None,
                          scan_interval=__import__('datetime').timedelta(seconds=30), entity_namespace=None)


class Advarsler(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING); self.linjer = []

    def emit(self, r):
        self.linjer.append(r.getMessage())


async def main():
    adv = Advarsler(); logging.getLogger().addHandler(adv)
    a, b = await ny_hass(), await ny_hass()
    b.data[E.PLATFORM] = platform(b)
    for pre, egne, antal in UDGIVELSER:
        GAMMEL(a, PLAN, pre, egne, antal)
        await E._udgiv(b, PLAN, pre, egne, antal)
        await b.async_block_till_done()
    ea, eb = sorted(a.states.async_entity_ids()), sorted(b.states.async_entity_ids())
    assert ea == eb and len(ea) == 9 * 3 + 3 + 1, (set(ea) ^ set(eb), len(ea))  # (+ p_deferrable1 fra den sidste udgivelse uden navne)
    for eid in ea:
        sa, sb = a.states.get(eid), b.states.get(eid)
        if sa.attributes.get('device_class') == 'monetary':  # bevidst forskel: monetary + measurement giver HA's advarsel – klassen udelades
            assert 'device_class' not in sb.attributes and sb.attributes['state_class'] == 'measurement', sb.attributes
            sa = core.State(eid, sa.state, {k: v for k, v in sa.attributes.items() if k != 'device_class'})
        assert sa.state == sb.state, (eid, sa.state, sb.state)
        assert dict(sa.attributes) == dict(sb.attributes), (eid, set(sa.attributes.items()) ^ set(sb.attributes.items()) if False else
                                                           {k: (sa.attributes.get(k), sb.attributes.get(k)) for k in set(sa.attributes) | set(sb.attributes)
                                                            if sa.attributes.get(k) != sb.attributes.get(k)})
    assert not [x for x in adv.linjer if 'sensor' in x.lower()], adv.linjer
    reg = er.async_get(b)
    assert all(reg.async_get(eid) and reg.async_get(eid).platform == 'wattlas' and reg.async_get(eid).unique_id == E.UID + eid[7:] for eid in eb)
    print(f'Tvilling: {len(ea)} plan-sensorer med samme tilstand og egenskaber som 1.1.6, i registret, ingen advarsler: OK')

    # samme plan igen: alle skrives (last_reported nyere) – ellers afviste resultater_ok planen
    foer = {e: b.states.get(e).last_reported for e in eb}
    await asyncio.sleep(0.01)
    await E._udgiv(b, PLAN, '', EGNE, 3)
    assert all(b.states.get(e).last_reported > foer[e] for e in E._plan_tilstande(PLAN, '', EGNE, 3)), 'uændret plan skal også skrives'
    print('Uændret plan skrives igen (last_reported): OK')

    # en tilstand uden registrering (EMHASS' fra før skiftet til den lette hjerne): ingen "_2"
    c = await ny_hass(); c.data[E.PLATFORM] = platform(c)
    c.states.async_set('sensor.p_batt_forecast', '1', {'friendly_name': 'fra EMHASS'})
    await E._udgiv(c, PLAN, '', [], 0)
    assert c.states.get('sensor.p_batt_forecast').attributes['friendly_name'] == 'Battery Power Forecast' and not c.states.get('sensor.p_batt_forecast_2')
    print('EMHASS\' gamle tilstand giver ingen "_2": OK')

    # navnet optaget af en anden integration: fejlkode (planen godkendes ikke), intet halvt skrevet under et andet navn
    d = await ny_hass(); d.data[E.PLATFORM] = platform(d)
    er.async_get(d).async_get_or_create('sensor', 'anden', 'x', suggested_object_id='optim_status')
    try:
        await E._udgiv(d, PLAN, '', [], 0)
        raise AssertionError('optaget navn skulle give en fejl')
    except HomeAssistantError as e:
        assert 'sensor.optim_status' in str(e), e
    d.data[E.LET] = PLAN
    assert (await E._let(d, 'publish-data', {}))['status'] == 500
    assert 'sensor.optim_status' not in d.data[E.SENSORER]
    await d.async_block_till_done()
    assert not d.states.get('sensor.optim_status_2') and not er.async_get(d).async_get_entity_id('sensor', 'wattlas', E.UID + 'optim_status'), 'intet "_2" efterladt'
    print('Optaget navn: fejlkode som fra EMHASS: OK')

    # uden platform (før sensorerne er klar): fejlkode, ingen tilstand sat uden entitet
    f = await ny_hass(); f.data[E.LET] = PLAN; f.data.pop(E.PLATFORM)
    assert (await E._let(f, 'publish-data', {}))['status'] == 500 and not f.states.async_entity_ids()
    print('Uden platform: fejlkode, ingen løs tilstand: OK')

    # skift til EMHASS / fjernelse: sensorerne og registreringerne væk; en ny udgivelse opretter dem igen
    E.fjern(b)
    await b.async_block_till_done()
    assert not b.states.async_entity_ids('sensor') and not [e for e in reg.entities.values() if e.platform == 'wattlas'], b.states.async_entity_ids()
    await E._udgiv(b, PLAN, '', [], 0)
    assert b.states.get('sensor.p_batt_forecast') is not None and reg.async_get('sensor.p_batt_forecast')
    print('Skift til EMHASS fjerner sensorerne; næste udgivelse opretter dem igen: OK')

    # fjernet af brugeren (registret) mellem to udgivelser: oprettes igen
    reg.async_remove('sensor.optim_status'); await b.async_block_till_done()
    await E._udgiv(b, PLAN, '', [], 0)
    assert b.states.get('sensor.optim_status').state == 'Optimal'
    print('Fjernet entitet oprettes igen ved næste udgivelse: OK')
    # deaktiveret eller omdøbt af brugeren: fejlkode (planen godkendes ikke), men brugerens valg bevares i registret
    reg.async_update_entity('sensor.optim_status', disabled_by=er.RegistryEntryDisabler.USER); await b.async_block_till_done()
    b.data[E.LET] = PLAN
    assert (await E._let(b, 'publish-data', {}))['status'] == 500
    assert reg.async_get('sensor.optim_status').disabled_by == er.RegistryEntryDisabler.USER and not b.states.get('sensor.optim_status')
    reg.async_update_entity('sensor.optim_status', disabled_by=None, new_entity_id='sensor.min_status'); await b.async_block_till_done()
    assert (await E._let(b, 'publish-data', {}))['status'] == 500
    assert reg.async_get('sensor.min_status') and reg.async_get('sensor.min_status').unique_id == E.UID + 'optim_status'
    print('Deaktiveret/omdøbt af brugeren: fejlkode, registreringen bevares: OK')
    # udskydelige laster: en forbruger, der ikke er med mere (gendannet efter genstarten, aldrig udgivet siden) fjernes; en, planen lige nu
    # har taget ud (udgivet tidligere i denne kørsel), beholdes – ellers slettet og oprettet hver 5. min
    g = await ny_hass(); g.data[E.PLATFORM] = platform(g); rg = er.async_get(g)
    await E._udgiv(g, PLAN, '', EGNE, 3)
    rg.async_get_or_create('sensor', 'wattlas', E.UID + 'wattlas_forbruger3_plan', suggested_object_id='wattlas_gammel_plan')
    g.states.async_set('sensor.wattlas_gammel_plan', 'unavailable', {'restored': True})
    await E._udgiv(g, PLAN, '', EGNE[:1], 1)  # (en last taget ud + en gammel)
    assert not rg.async_get('sensor.wattlas_gammel_plan'), 'gammel, ikke udgivet siden starten: væk'
    tilbage = {e.unique_id for e in E._egne(rg)}
    assert all(E.UID + eid[7:] in tilbage for eid in E._plan_tilstande(PLAN, '', EGNE, 3)), 'den, planen lige nu har taget ud, beholdes'
    await E._udgiv(g, PLAN, 'hh_', [], 0); await E._udgiv(g, PLAN, 'skaansom_', [], 0)
    for eid in ('sensor.hh_optim_status', 'sensor.skaansom_optim_status'):  # (som efter en genstart: gendannet, ikke udgivet siden)
        g.states.async_set(eid, 'unavailable', {'restored': True})
    await E._udgiv(g, PLAN, '', EGNE, 3)
    assert rg.async_get('sensor.hh_optim_status') and rg.async_get('sensor.skaansom_optim_status'), 'hh_/skaansom_ er ikke laster: bliver'
    E.fjern(g, 'skaansom_'); await g.async_block_till_done()
    assert not E._egne(rg, 'skaansom_') and E._egne(rg, 'hh_') and rg.async_get('sensor.p_batt_forecast'), 'kun skaansom_ fjernes'
    print('Efterladte laster ryddes efter genstart, taget-ud beholdes; skånsom fra fjerner kun skaansom_: OK')
    for h in (a, b, c, d, f, g):
        await h.async_stop(force=True)
    print('plan-sensorer: alle tjek OK')


asyncio.run(main())
