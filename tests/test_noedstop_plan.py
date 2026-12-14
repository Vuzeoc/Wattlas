# Fase 8 – tvilling: nødstop-planen (noedstop_plan.deye) afspillet direkte på inverteren = emhass_selvforbrug gennem kanalens mellemled (YAML, facit fra før fase 8: tests/tvilling/fase8),
# når integrationen er død (styringen utilgængelig). Samme tilfældige udgangspunkt → samme tilstand i inverteren bagefter, og planens tjek =
# selvforbrugets vent. Deye-familien (Solarman, parallel, ESPHome). Kør: python tests/test_noedstop_plan.py
import asyncio, os, random
from tvillingtest import REPO, ny_hass  # noqa: E402
from custom_components.wattlas import noedstop_plan as P, mellemled as M  # noqa: E402
import yaml  # noqa: E402
from homeassistant.helpers.entity_component import DATA_INSTANCES  # noqa: E402
from homeassistant.helpers.template import Template  # noqa: E402
from homeassistant.setup import async_setup_component  # noqa: E402

L = type('L', (yaml.SafeLoader,), {}); L.add_multi_constructor('!', lambda l, s, n: None)
SCRIPTS = yaml.load((REPO / 'tests/tvilling/fase8/emhass_forbindelse.yaml').read_text(encoding='utf-8'), L)['script']


def _kort_vent(x):  # audit 5/12 D9: scriptenes 15 s ventetid (netladningen kan ikke bekræftes slukket) gav ca. 20 min ren ventetid – her 0,2 s
    if isinstance(x, dict):
        return {k: (0.2 if k == 'timeout' and str(v) in ('15', '00:00:15') else _kort_vent(v)) for k, v in x.items()}
    return [_kort_vent(v) for v in x] if isinstance(x, list) else x


SCRIPTS = _kort_vent(SCRIPTS)


async def kanal(navn, runder):
    d = yaml.load((REPO / f'tests/tvilling/kanaler_skriv/{navn}.yaml').read_text(encoding='utf-8'), L)
    blokke = [b for b in d['template'] if set(b) <= {'switch', 'number'}]
    # planen bruger mellemleddene som data (mellemled.py, fase 7) – kanalens skabeloner kører her som facit (test_mellemled: ens)
    proxier = M.skabeloner(navn)
    assert set(proxier) == {s['unique_id'] for b in blokke for k in ('switch', 'number') for s in b.get(k) or []}
    hass = await ny_hass()
    assert await async_setup_component(hass, 'template', {'template': blokke})
    assert await async_setup_component(hass, 'script', {'script': {k: SCRIPTS[k] for k in ('emhass_skriv_tal', 'emhass_netopladning_fra', 'emhass_selvforbrug')}})
    await hass.async_block_till_done()
    proxy_id = {e for dom in ('switch', 'number') for e in hass.states.async_entity_ids(dom) if 'min_' not in e}
    kald, fast = [], set()

    async def tjeneste(call):  # mellemled → deres egen handling; inverterens entiteter → tilstanden ændres straks
        e = call.data['entity_id']; e = e[0] if isinstance(e, list) else e
        if e in proxy_id:
            ent = hass.data[DATA_INSTANCES][call.domain].get_entity(e)
            await {'turn_on': lambda: ent.async_turn_on(), 'turn_off': lambda: ent.async_turn_off(),
                   'set_value': lambda: ent.async_set_native_value(float(call.data['value']))}[call.service]()
            return
        kald.append((call.service, e, call.data.get('value', call.data.get('option'))))
        s = hass.states.get(e)
        if s is None or s.state == 'unavailable':  # (inverterens utilgængelige entitet tager ikke imod skrivninger)
            raise ValueError('utilgængelig')
        if e in fast:  # svarer "OK", men udfører ikke
            return
        ny = {'turn_on': 'on', 'turn_off': 'off', 'select_option': call.data.get('option')}.get(call.service)
        if call.service == 'set_value':
            v = float(call.data['value'])
            if not s.attributes['min'] <= v <= s.attributes['max']:
                raise ValueError('uden for området')
            ny = str(v)
        hass.states.async_set(e, ny, s.attributes if s else {})
    for dom, tj in (('switch', 'turn_on'), ('switch', 'turn_off'), ('number', 'set_value'), ('select', 'select_option')):
        hass.services.async_register(dom, tj, tjeneste)
    enheder = sorted({x for c in proxier.values() for k in ('turn_off', 'turn_on', 'set_value') for h in c.get(k) or [] for x in [h['target']['entity_id']]}
                     | {e for c in proxier.values() for e in __import__('re').findall(r"'((?:select|switch|number)\.min_[a-z0-9_]+)'", str(c.get('availability')))})
    rnd = random.Random(7)
    hoved = proxier['wattlas_netladning']['turn_off'][0]['target']['entity_id']
    sol = proxier['wattlas_solsalg']['turn_on'][0]['target']['entity_id']
    sol_navne = __import__('re').findall(r"'((?:switch)\.min_[a-z0-9_]+)'", proxier['wattlas_solsalg']['availability'])
    n = {'ens': 0, 'givet tilbage': 0, 'reserve ukendt': 0, 'ingen effekt': 0, 'netladning var til': 0}
    for runde in range(runder):
        start = {}
        for e in enheder:
            if rnd.random() < (.04 if e == hoved else .008):
                start[e] = ('unavailable', {})
            elif e.startswith('select.'):
                start[e] = (rnd.choice(['Grid', 'Disabled', 'Both', 'Generator']), {'options': ['Disabled', 'Grid', 'Generator', 'Both']})
            elif e.startswith('switch.'):
                start[e] = (rnd.choice(['on', 'off']), {})
            elif e.endswith(('_soc', '_capacity')):
                start[e] = (str(float(rnd.randint(5, 100))), {'min': 0, 'max': 100, 'step': 1})
            else:
                start[e] = (str(float(rnd.randrange(0, 9001, 100))), {'min': 0, 'max': 9000, 'step': 100})
        reserve = rnd.choice([None, 5, 15, 30.0, 55, 100])
        x = [rnd.choice([0, 0, 0, 120, 480, 2900, 7999, 17000]) for _ in range(3)]
        inddata = {'number.wattlas_reserve': ('unavailable' if reserve is None else str(reserve), {}),
                   'sensor.wattlas_styrede_kontakter': ('integrationen kører ikke', {'reserve': 22, 'aflad_w': x[2]}),
                   'sensor.emhass_ui_afladegraense_w': (str(x[0]), {}), 'sensor.emhass_ui_plan_afladegraense_w': (str(x[1]), {}),
                   'switch.emhass_styring_aktiv': ('unavailable', {}), 'binary_sensor.wattlas_storm': ('off', {}),
                   # (nødstoppets tilfælde: Wattlas har overtaget, integrationens skygge-kontakt findes ikke)
                   'input_boolean.emhass_har_overtaget': ('on', {}), 'binary_sensor.wattlas_konfigureret': (rnd.choice(['on', 'off']), {}),
                   'switch.wattlas_skygge': ('unavailable', {})}
        fast.clear(); fast.update(e for e in enheder if e.startswith(('select.', 'switch.')) and rnd.random() < .01)
        res = {}
        for vej in ('yaml', 'plan'):
            for e, (s, a) in (start | inddata).items():
                hass.states.async_set(e, s, a)
            await hass.async_block_till_done(); kald.clear()
            if vej == 'yaml':
                try:
                    await hass.services.async_call('script', 'emhass_selvforbrug', {'reserve_gemt': 22, 'aflad_gemt': x[2]}, blocking=True)  # (som stubbens plan sender)
                except Exception:  # noqa: BLE001 (selvforbruget stopper ved en fejl – tælles nedenfor)
                    pass
            else:
                m = hass.states.get('number.wattlas_program_1_power')
                pk, streng, mild = P.deye(hass, proxier, 22 if reserve is None else reserve, next((v for v in x if v), 0),
                                          maks_w=m.attributes.get('max') if m and m.state != 'unavailable' else None)
                plan = {'kald': pk, 'tjek': mild}
                for dom, tj, data, *hvis in plan['kald']:
                    try:
                        if hvis and not Template(hvis[0], hass).async_render(parse_result=True):
                            continue
                        await hass.services.async_call(dom, tj, data, blocking=True)
                    except Exception:  # noqa: BLE001 (= stubben: fortsætter)
                        pass
            await hass.async_block_till_done()
            res[vej] = ({e: hass.states.get(e).state for e in enheder}, list(kald))
            if vej == 'plan':
                tjek = Template(plan['tjek'], hass).async_render(parse_result=True)
                # det strenge tjek (de første 10 min): også alle programmernes tal er landet i inverteren – ellers prøves der igen
                tal_ok = all((s := hass.states.get(k[2]['entity_id'])) is not None and s.state != 'unavailable' and float(s.state) == float(k[2]['value'])
                             for k in pk if k[1] == 'set_value')
                assert Template(streng, hass).async_render(parse_result=True) == (tjek and tal_ok), (navn, runde, tjek, tal_ok)
                n['strengt holder ikke'] = n.get('strengt holder ikke', 0) + (tjek and not tal_ok)
                # det milde tjek (efter 10 min): selvforbrugets vent, og programmernes tal landet, hvor enheden svarer
                mild_tal = all((s := hass.states.get(k[2]['entity_id'])) is None or s.state == 'unavailable' or float(s.state) == float(k[2]['value'])
                               for k in pk if k[1] == 'set_value')
        yaml_tilst, plan_tilst = res['yaml'][0], res['plan'][0]
        # bevidst forskel (audit 3/12 A3): planen giver solsalget tilbage (tilgængeligt og slukket). Selvforbruget gør det kun, når styringen er
        # "off" – er integrationen død, er den "unavailable", så YAML'en lod et solsalg, Wattlas havde stoppet ved negativ pris, stå slukket
        sol_klar = all(start[x][0] != 'unavailable' for x in sol_navne) and start[sol][0] == 'off' and sol not in fast
        assert yaml_tilst[sol] == start[sol][0] and plan_tilst[sol] == ('on' if sol_klar else start[sol][0]), (navn, runde, sol, start[sol], plan_tilst[sol])
        n['solsalg tilbage'] = n.get('solsalg tilbage', 0) + sol_klar
        yaml_tilst, plan_tilst = ({e: v for e, v in d.items() if e != sol} for d in (yaml_tilst, plan_tilst))
        tal_vaek = [e for e in enheder if e.startswith('number.') and start[e][0] == 'unavailable']
        # tjekket = selvforbrugets vent: hovedkontakten fra, og intet program står på netladning (også når inverteren siger OK uden at udføre)
        assert tjek == (hass.states.get('switch.wattlas_netladning').state == 'off' and all(hass.states.get(f'switch.emhass_netladning_p{i}').state != 'on' for i in range(1, 7))
                        and mild_tal), (navn, runde, tjek, plan_tilst)
        n['inverter udfører ikke'] = n.get('inverter udfører ikke', 0) + bool(fast)
        # bevidst forskel 2: kan netladningen ikke bekræftes slukket (hovedkontakten utilgængelig), stopper selvforbruget efter 15 s uden at
        # skrive programmerne; planen skriver dem alligevel (mere givet tilbage), men tjekket holder ikke, så "har overtaget" står og der prøves igen
        if not tjek:
            n['ikke bekræftet'] = n.get('ikke bekræftet', 0) + 1
        if tal_vaek or not tjek:  # bevidst forskel: emhass_skriv_tal stopper selvforbruget ved den første utilgængelige programværdi; planen skriver resten
            n['programværdi væk'] = n.get('programværdi væk', 0) + 1
            soc_maal = {k[2]['entity_id'] for k in plan['kald'] if k[1] == 'set_value' and k[2]['entity_id'].endswith(('_soc', '_capacity'))}
            assert len(soc_maal) == 6, soc_maal
            for e in soc_maal:
                    assert plan_tilst[e] in ('unavailable', str(float(P.min_soc(22 if reserve is None else reserve, False)))), (navn, runde, e, plan_tilst[e])
            continue
        over = P.aflad(next((v for v in x if v), 0)) > (m.attributes.get('max', 1e9) if m and m.state != 'unavailable' else 1e9)
        if over:  # bevidst forskel: selvforbruget stopper ved første for store effekt (resten af programmerne røres ikke); planen skriver loftet
            n['over loftet'] = n.get('over loftet', 0) + 1
            eff = {k[2]['entity_id']: float(k[2]['value']) for k in plan['kald'] if k[1] == 'set_value' and k[2]['entity_id'].endswith('_power')}
            assert len(eff) >= 6 and all(plan_tilst[e] in ('unavailable', str(w)) for e, w in eff.items()), (navn, runde, eff, plan_tilst)
            assert all(w == start[e][1]['max'] for e, w in eff.items()), ('loftet skrives', navn, runde, eff)
            continue
        assert yaml_tilst == plan_tilst, (navn, runde, {e: (yaml_tilst[e], plan_tilst[e]) for e in enheder if yaml_tilst[e] != plan_tilst[e]}, start, inddata)
        hoved = proxier['wattlas_netladning']['turn_off'][0]['target']['entity_id']
        assert tjek == (yaml_tilst[hoved] == 'off'), (navn, runde, tjek, yaml_tilst)
        n['ens'] += 1; n['givet tilbage'] += bool(tjek); n['reserve ukendt'] += reserve is None
        n['ingen effekt'] += not any(x); n['netladning var til'] += start[hoved][0] == 'on'
    assert 'RUNDER' in os.environ or all(v > 3 for v in n.values()), (navn, n)
    print(f'{navn}: planen = selvforbrug ({runder} runder, {n}): OK')
    await brugerens(navn, hass, proxier, enheder, kald, fast, rnd, max(runder // 3, 20))
    await hass.async_stop(force=True)


async def brugerens(navn, hass, proxier, enheder, kald, fast, rnd, runder):
    """1.1.9 (HACS-review): dine egne værdier, husket ved overtagelsen (som_tekst), sættes tilbage af nødstoppets plan – præcis som de var, også
    et ladevalg med generator og et led, du selv havde tændt (tændes efter tallene). En utilgængelig værdi = intet husket (Wattlas overtager ikke)."""
    from custom_components.wattlas.strompris import Laeser
    spec = M._spec(navn)
    styring = {'number.wattlas_reserve': ('15', {}), 'sensor.emhass_ui_afladegraense_w': ('0', {}), 'sensor.emhass_ui_plan_afladegraense_w': ('0', {}),
               'switch.emhass_styring_aktiv': ('unavailable', {}), 'binary_sensor.wattlas_storm': ('off', {})}

    def tilfaeldig(valg_raa):
        ud = {}
        for e in enheder:
            if e.startswith('select.'):
                ud[e] = (rnd.choice(['Grid', 'Disabled', *valg_raa]), {'options': ['Disabled', 'Grid', 'Gen', 'Grid & Gen']})
            elif e.startswith('switch.'):
                ud[e] = (rnd.choice(['on', 'off']), {})
            elif e.endswith(('_soc', '_capacity')):
                ud[e] = (str(float(rnd.randint(5, 100))), {'min': 0, 'max': 100, 'step': 1})
            else:
                ud[e] = (str(float(rnd.randrange(0, 9001, 100))), {'min': 0, 'max': 9000, 'step': 100})
        return ud
    t = {'tilbage': 0, 'eget ladevalg': 0, 'eget led tændt': 0, 'utilgængelig': 0}
    fast.clear()
    for _ in range(runder):
        for e, (st, a) in (tilfaeldig(['Gen', 'Grid & Gen']) | styring).items():
            hass.states.async_set(e, st, a)
        await hass.async_block_till_done()
        tekst = P.som_tekst(Laeser(hass), spec)
        b = P.brugerens(tekst)
        assert b is not None and P.som_tekst(Laeser(hass), spec) == tekst, (navn, tekst)
        foer = {e: hass.states.get(e).state for e in enheder}
        slaver = {x['slave'] for x in spec.values() if x['slave']}
        for e, (st, a) in tilfaeldig([]).items():  # (Wattlas har styret: alt andet end dit – parallel: kun masteren skrives, slaven følger den selv)
            if e in slaver:
                continue
            hass.states.async_set(e, st, a)
        await hass.async_block_till_done(); kald.clear()
        pk, streng, mild = P.deye(hass, proxier, 15, 0, bruger=b)
        # (en plan med dine værdier tænder aldrig dine egne led, mens styringen er "til" – her står de slukket/Wattlas' efter styringen)
        egne_kald = [k for k in pk if k[1] in ('turn_on', 'select_option') and k[2].get('option') != 'Disabled'
                     and k[2]['entity_id'] in {spec[u]['e'] for u in P.NETLADNING}]
        aktive = [k for k in egne_kald if Template(k[3], hass).async_render(parse_result=True)]
        hass.states.async_set('switch.emhass_styring_aktiv', 'on')
        assert not any(Template(k[3], hass).async_render(parse_result=True) for k in egne_kald), (navn, egne_kald)
        hass.states.async_set('switch.emhass_styring_aktiv', 'unavailable')
        t['styring til'] = t.get('styring til', 0) + bool(aktive)
        for dom, tj, data, *hvis in pk:
            if hvis and not Template(hvis[0], hass).async_render(parse_result=True):
                continue
            await hass.services.async_call(dom, tj, data, blocking=True)
        await hass.async_block_till_done()
        efter = {e: hass.states.get(e).state for e in enheder}
        assert efter == foer, (navn, {e: (foer[e], efter[e]) for e in enheder if foer[e] != efter[e]})
        assert Template(streng, hass).async_render(parse_result=True) is True and Template(mild, hass).async_render(parse_result=True) is True, navn
        assert P.som_tekst(Laeser(hass), spec) == tekst, navn
        # (dit eget tændte led og dit eget ladevalg først efter alle tallene)
        sidste_tal = max((i for i, k in enumerate(kald) if k[0] == 'set_value'), default=-1)
        egne = [i for i, k in enumerate(kald) if k[1] in {spec[u]['e'] for u in P.NETLADNING if b[u] != 'off'} and k[0] in ('turn_on', 'select_option')
                and k[2] != 'Disabled']
        assert all(i > sidste_tal for i in egne), (navn, kald)
        # (reguleringsvagten – Wattlas styrer stadig – får sin egen plan uden dine værdier: præcis selvforbruget som før)
        hass.states.async_set(P.BRUGERENS, tekst)
        lavet = P.lav(hass, navn, proxier)
        hass.states.async_remove(P.BRUGERENS)
        gammel = P.lav(hass, navn, proxier)
        assert 'inverter_vagt' not in gammel and lavet['inverter_vagt'] == gammel['inverter'] and lavet['inverter'] != gammel['inverter'], navn
        t['vagt'] = t.get('vagt', 0) + 1
        # (det milde tjek: et af dine tændte led utilgængeligt holder ikke nødstoppet i gang)
        if (u := next((u for u in P.NETLADNING[1:] if b[u] != 'off'), None)) is not None:
            e = spec[u]['e']; gl = hass.states.get(e)
            hass.states.async_set(e, 'unavailable', gl.attributes)
            assert Template(mild, hass).async_render(parse_result=True) is True and Template(streng, hass).async_render(parse_result=True) is False, (navn, u)
            hass.states.async_set(e, gl.state, gl.attributes)
        # (dit eget tændte led slukkes ikke først – og tjekket kræver det tændt igen)
        for u in (u for u in P.NETLADNING if b[u] != 'off'):
            e = spec[u]['e']
            assert ('turn_off', e, None) not in kald and ('select_option', e, 'Disabled') not in kald, (navn, u, kald)
            gl = hass.states.get(e)
            hass.states.async_set(e, 'Disabled' if e.startswith('select.') else 'off', gl.attributes)
            assert Template(streng, hass).async_render(parse_result=True) is False, (navn, u)
            hass.states.async_set(e, gl.state, gl.attributes)
        t['tilbage'] += 1; t['eget ladevalg'] += any(v not in ('on', 'off') for v in b.values() if isinstance(v, str))
        t['eget led tændt'] += any(b[u] == 'on' for u in P.NETLADNING)
    for e, (st, a) in tilfaeldig([]).items():
        hass.states.async_set(e, st, a)
    if spec['emhass_netladning_p1']['art'] == 'valg':  # (et ladevalg med komma kan ikke huskes i teksten: intet husket)
        e = spec['emhass_netladning_p1']['e']; gl = hass.states.get(e)
        hass.states.async_set(e, 'Grid, Gen', gl.attributes)
        assert P.som_tekst(Laeser(hass), spec) is None, navn
        hass.states.async_set(e, gl.state, gl.attributes)
    for u in P.ORDEN:  # én utilgængelig værdi: intet husket
        e = spec[u]['e']
        gl = hass.states.get(e)
        hass.states.async_set(e, 'unavailable', gl.attributes)
        await hass.async_block_till_done()
        assert P.som_tekst(Laeser(hass), spec) is None, (navn, u)
        hass.states.async_set(e, gl.state, gl.attributes)
        t['utilgængelig'] += 1
    await hass.async_block_till_done()
    dele = P.som_tekst(Laeser(hass), spec).split(',')
    for i, v in ((0, 'x'), (0, 'Gen'), (len(P.KONTAKTER) - 1, 'Gen'), (len(P.KONTAKTER), 'x'), (len(P.KONTAKTER), '')):  # (hovedled/solsalg kun 0/1, tal kun tal)
        assert P.brugerens(','.join(dele[:i] + [v] + dele[i + 1:])) is None, (navn, i, v)
    assert P.brugerens(None) is None and P.brugerens('') is None and P.brugerens(','.join(dele[:-1])) is None and P.brugerens(','.join(dele)) is not None
    assert all(v > 0 for k, v in t.items() if k != 'eget ladevalg' or spec['emhass_netladning_p1']['art'] == 'valg'), (navn, t)
    print(f'{navn}: dine egne værdier tilbage ({t}): OK')


async def main():
    for navn in ('deye_solarman', 'deye_parallel', 'deye_esphome', 'sunmate'):
        await kanal(navn, int(os.environ.get('RUNDER', 300)))


asyncio.run(main())
