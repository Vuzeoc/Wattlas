# Omskrivningen fase 4: EMHASS-bestillingen i Python (bestilling.py) = variablerne i script.emhass_test_helios fra 0.9.0
# (tests/tvilling/emhass_forbindelse.yaml) på tilfældige solprognoser, priser og tariffer – også over sommer-/vintertid.
# Kør: python tests/test_bestilling.py
import asyncio, random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import yaml
from tvillingtest import REPO, ny_hass
from custom_components.wattlas import bestilling as BE
from custom_components.wattlas.hjaelpere import HJAELPERE
from homeassistant.helpers import template as T
from homeassistant.util import dt as dt_util

Z = ZoneInfo('Europe/Copenhagen')
_l = lambda ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime('%H:%M')  # noqa: E731


def script():
    tekst = (REPO / 'tests/tvilling/emhass_forbindelse.yaml').read_text(encoding='utf-8')
    for h in HJAELPERE:
        tekst = tekst.replace(h.gammel, h.entity_id)

    class L(yaml.SafeLoader):
        pass
    L.add_multi_constructor('!', lambda loader, s, n: None)
    seq = yaml.load(tekst, L)['script']['emhass_test_helios']['sequence']
    return {k: v for trin in seq if isinstance(trin, dict) and 'variables' in trin for k, v in trin['variables'].items()}


async def main():
    hass = await ny_hass()
    S = hass.states.async_set
    var = script()
    rnd = random.Random(71)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens, udfald = 0, {'fejl': 0, 'ok': 0, 'tom': 0}
    for runde in range(1500):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = vaelg(ur() + timedelta(hours=rnd.uniform(-200, 200)),
                      datetime(2026, 10, 25, 1, rnd.choice((0, 15, 40)), tzinfo=Z) + timedelta(minutes=rnd.choice((0, 30, 60, 90, 120))),  # vintertid
                      datetime(2026, 3, 29, 0, 30, tzinfo=Z) + timedelta(minutes=rnd.choice((0, 30, 60, 90))))  # sommertid
        start_ts = (nu[0].timestamp() // 1800) * 1800
        t0 = (start_ts // 3600) * 3600 - 3600 * rnd.randint(0, 3)
        ren = rnd.random() < .5  # halvdelen af runderne uden støj: hele prognoser
        sol = vaelg('sensor.helios', 'sensor.solcast')
        S('text.wattlas_solprognose_entitet', sol)
        pv = [{'datetime': dt_util.as_local(dt_util.utc_from_timestamp(t0 + 900 * k)).isoformat(),
               'watts': round(rnd.uniform(0, 9000), 1) if ren else vaelg(round(rnd.uniform(0, 9000), 1), 0, 0, '120', 'x', None)}
              for k in range(rnd.randint(150, 250) if ren else rnd.randint(0, 200)) if ren or rnd.random() > .03]
        S(sol, '1', {'forecast': pv if ren else vaelg(pv, pv, pv, None, 'x')})
        trin = vaelg(3600, 900)
        priser = [{'hour': dt_util.as_local(dt_util.utc_from_timestamp(t0 + trin * k)).isoformat(), 'price': round(rnd.uniform(-0.5, 4), 4) if ren else vaelg(round(rnd.uniform(-0.5, 4), 4), 1.2, 'x', None)}
                  for k in range(int(48 * 3600 / trin) if ren else rnd.randint(0, int(60 * 3600 / trin))) if ren or rnd.random() > .03] + ([] if ren else vaelg([], [], ['x'], [{'hour': None, 'price': 1}]))
        halv = len(priser) // 2
        S('sensor.wattlas_spotpris', '1', {'raw_today': priser[:halv], 'raw_tomorrow': vaelg(priser[halv:], None)})
        for e in BE._T.values():
            S(e, str(vaelg(round(rnd.uniform(0, 1), 3), 0, 'unknown')))
        py = BE.prognose(BE.Laeser(hass), start_ts)
        gl = T.Template(var['prognose'], hass).async_render({'start_ts': start_ts})
        assert py == gl, (runde, nu[0], {k: (py[k], gl[k]) for k in py if py[k] != gl[k]})
        udfald['tom' if not py['intervaller'] else 'fejl' if py['fejl'] else 'ok'] += 1
        ens += 1
    # vintertid: Helios udelader den gentagne kl. 02 – med 0 lige før og efter udfyldes den (ingen fejl), ellers er den en fejl
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    nu[0] = datetime(2026, 10, 25, 0, 0, tzinfo=Z)
    start_ts = nu[0].timestamp()
    t = [start_ts + 900 * k for k in range(4 * 8)]  # 00:00 … 07:00 lokal (8 timer: 02 forekommer to gange)
    anden_02 = [x for x in t if _l(x)[:2] == '02' and _l(x) == _l(x - 3600)]
    assert len(anden_02) == 4, [_l(x) for x in t]
    S('text.wattlas_solprognose_entitet', 'sensor.helios')
    S('sensor.wattlas_spotpris', '1', {'raw_today': [{'hour': dt_util.utc_from_timestamp(start_ts + 3600 * k).isoformat(), 'price': 1.0} for k in range(9)]})
    for vaerdi, fejl in ((0, 0), (50, 2)):
        S('sensor.helios', '1', {'forecast': [{'datetime': dt_util.utc_from_timestamp(x).isoformat(), 'watts': vaerdi if x in (anden_02[0] - 900, anden_02[-1] + 900) else 0}
                                              for x in t if x not in anden_02]})
        py = BE.prognose(BE.Laeser(hass), start_ts)
        assert py == T.Template(var['prognose'], hass).async_render({'start_ts': start_ts}), py
        assert len(py['fejl']) == fejl, ('gentaget kl. 02 udfyldes kun med 0 lige før og efter', vaerdi, py['fejl'])
    print('Vintertidens gentagne kl. 02 (Helios udelader den): som 0.9.0: OK')
    dt_util.now = ur
    assert all(x > 50 for x in udfald.values()), udfald
    print(f'Bestillingens prognose (sol, købs- og salgspris pr. halve time) = 0.9.0 ({ens} sammenligninger, {udfald}): OK')
    await hass.async_stop(force=True)



async def hus():
    """Husets forbrug: historik pr. halve time og time, ferie (fra/til, udelukkelse, ingen hjemme), vejrudsigt og kulde = 0.9.0."""
    import json
    hass = await ny_hass()
    S = hass.states.async_set
    var = script()
    rnd = random.Random(73)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens, udfald = 0, {'historik': 0, 'ferie': 0, 'fejl': 0, 'kulde': 0}
    for runde in range(800):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = vaelg(ur() + timedelta(hours=rnd.uniform(-500, 500)), datetime(2026, 10, 26, 9, 0, tzinfo=Z), datetime(2026, 3, 30, 21, 30, tzinfo=Z))
        t = nu[0].timestamp()
        start_ts = (t // 1800) * 1800
        n = vaelg(48, 72, 4, 0)
        hist = [[int(x), vaelg(round(rnd.uniform(100, 3000)), 800.0, 'x')] for x in range(int(start_ts - 10 * 86400), int(start_ts), 1800) if rnd.random() < vaelg(.95, .5, .1)]
        S('sensor.emhass_husforbrug_historik', str(len(hist)), {'data': vaelg(json.dumps(hist), hist, None)})
        temp = [[int(x), round(rnd.uniform(-10, 20), 1)] for x in range(int(start_ts - 10 * 86400) // 3600 * 3600, int(start_ts), 3600) if rnd.random() < .9]
        S('sensor.emhass_udetemperatur_historik', str(len(temp)), {'data': vaelg(json.dumps(temp), temp, None)})
        lang = [[int(x), round(rnd.uniform(100, 3000))] for x in range(int(start_ts - 61 * 86400) // 3600 * 3600, int(start_ts), 3600) if rnd.random() < .9]
        S('sensor.wattlas_husforbrug_lang', str(len(lang)), {'data': json.dumps(lang)})
        S('number.wattlas_kulde_w_pr_grad', str(vaelg(0, 120, 300)))
        S('sensor.wattlas_udetemperatur', str(vaelg(round(rnd.uniform(-8, 22), 1), 'unknown')))
        S('text.wattlas_vejr_entitet', 'weather.test')
        S('sensor.emhass_m_load_w_totalpower', str(vaelg(1500, 'unavailable', 300))); S('sensor.wattlas_elbil_effekt', str(vaelg(0, 2000))); S('sensor.wattlas_forbrugere_effekt', '0')
        fra = t + rnd.uniform(-6, 3) * 86400
        S('binary_sensor.wattlas_ferie', vaelg('on', 'off'), vaelg({}, {'fra_ts': fra, 'til_ts': fra + rnd.uniform(0, 5) * 86400, 'udeluk_fra': fra - rnd.uniform(0, 2) * 86400,
                                                                    'udeluk_til': fra + rnd.uniform(0, 4) * 86400, 'ingen_hjemme': vaelg(True, False)}))
        vejr = vaelg(None, {'weather.test': {'forecast': [{'datetime': dt_util.as_local(dt_util.utc_from_timestamp(start_ts + 3600 * h)).isoformat(),
                                                          'temperature': vaelg(round(rnd.uniform(-10, 10), 1), 'x')} for h in range(40)]}})
        prog = {'intervaller': n}
        v = {'prognose': prog, 'start_ts': start_ts, 'kulde_w_pr_grad': T.Template(var['kulde_w_pr_grad'], hass).async_render(), **({'vejr': vejr} if vejr else {})}
        py = BE.hus(BE.Laeser(hass), prog, start_ts, vejr)
        gl = T.Template(var['hus'], hass).async_render(v)
        assert py == gl, (runde, nu[0], {k: (py[k], gl[k]) for k in py if py[k] != gl[k]})
        udfald['historik'] += py['fejl'] == 0 and n > 0
        udfald['ferie'] += py['ferie'] > 0
        udfald['fejl'] += py['fejl'] > 0
        udfald['kulde'] += py['kulde_kwh'] != 0
        ens += 1
    dt_util.now = ur
    assert all(x > 30 for x in udfald.values()), udfald
    print(f'Bestillingens husforbrug (historik, ferie, kulde, sommertid) = 0.9.0 ({ens} sammenligninger, {udfald}): OK')
    await hass.async_stop(force=True)



async def basis_storm():
    """Højeste batteriniveau, EMHASS' faste felter og stormens tillæg = 0.9.0 på tilfældige indstillinger, SOC, grænser og storm."""
    hass = await ny_hass()
    S = hass.states.async_set
    var = script()
    rnd = random.Random(79)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ens, storme = 0, 0
    for _ in range(3000):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        for k, v in (('reserve', vaelg(15, 20, 5, 'unknown')), ('maks_soc', vaelg(0, 90, 100, 60, 'x')), ('maks_eksport_w', vaelg(9000, 0, 'unknown')),
                     ('slut_soc', vaelg(30, 50, 'x')), ('batteri_kwh', vaelg(10, 20, 0, 'unknown')), ('maks_netimport_w', vaelg(11000, 0, 500, 'x')),
                     ('max_net_kw', vaelg(9, 0, 'unknown')), ('slid', vaelg(0.25, 0, 2, -1, 'x'))):
            S(f'number.wattlas_{k}', str(v))
        S('binary_sensor.wattlas_storm', vaelg('on', 'on', 'off', 'unavailable'))
        soc, cl, dl = vaelg(55.0, 3.0, 99.5, 0.0), vaelg(5000.0, 0.0, 120.5), vaelg(6000.0, 300.0)
        prog = {'intervaller': vaelg(48, 4, 72), 'pv': [round(rnd.uniform(0, 12000), 2) for _ in range(4)], 'koeb': [1.0] * 4, 'salg': [0.5] * 4}
        hus = vaelg({'ok': True, 'liste': [vaelg(400, 2500.0) for _ in range(4)]}, {'ok': False, 'liste': []})
        hh = vaelg(None, None, None, {'batteri_kwh': 15})
        v = {'prognose': prog, 'soc': soc, 'charge_limit': cl, 'discharge_limit': dl, 'hus': hus, 'hh': hh}
        v['maks_soc'] = T.Template(var['maks_soc'], hass).async_render(v)
        L = BE.Laeser(hass)
        assert BE.maks_soc(L) == v['maks_soc'], (BE.maks_soc(L), v['maks_soc'])
        gl = {k: (T.Template(x, hass).async_render(v) if isinstance(x, str) else x) for k, x in var['beregning_basis'].items()}
        py = BE.basis(L, prog, soc, v['maks_soc'], cl, dl)
        if soc < 5:  # bevidst forskel (fund 26): under gulvet bestilles planen fra gulvet (5 %), så den kan godkendes – 0.9.0 sendte den målte SOC
            assert py['soc_init'] == py['battery_minimum_state_of_charge'] == 0.05 and gl['soc_init'] == soc / 100, (py['soc_init'], gl['soc_init'])
            gl['soc_init'] = py['soc_init']
        assert py == gl and all(type(py[k]) is type(gl[k]) for k in gl if not isinstance(gl[k], list)), {k: (py[k], gl[k], type(py[k]), type(gl[k])) for k in gl if py[k] != gl[k] or (type(py[k]) is not type(gl[k]) and not isinstance(gl[k], list))}  # (int og float sendes forskelligt til EMHASS)
        v['beregning_basis'] = gl
        se = T.Template(var['storm_ekstra'], hass).async_render(v)
        assert BE.storm_ekstra(L, hh, soc, v['maks_soc'], cl, gl, hus, prog) == se, (BE.storm_ekstra(L, hh, soc, v['maks_soc'], cl, gl, hus, prog), se)
        storme += bool(se)
        ens += 1
    assert storme > 500, storme
    print(f'Bestillingens højeste niveau, faste felter og stormtillæg = 0.9.0 ({ens} sammenligninger, {storme} med storm): OK')
    await hass.async_stop(force=True)



async def laster():
    """De udskydelige laster (forbrugerne og elbilen) og hvad-hvis-felterne = scriptet (0.9.0 med fase 1's nye navne på forbrugernes
    indstillinger – sammenlignes derfor med det byggede script)."""
    hass = await ny_hass()
    S = hass.states.async_set

    class L_(yaml.SafeLoader):
        pass
    L_.add_multi_constructor('!', lambda loader, s, n: None)
    seq = yaml.load((REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml').read_text(encoding='utf-8'), L_)['script']['emhass_test_helios']['sequence']
    var = {k: v for trin in seq if isinstance(trin, dict) and 'variables' in trin for k, v in trin['variables'].items()}
    rnd = random.Random(83)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens, udfald = 0, {'forbruger': 0, 'elbil': 0, 'hh': 0, 'tom': 0, 'hh_gulv': 0}
    for _ in range(2500):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = ur() + timedelta(minutes=rnd.uniform(-3000, 3000))
        for i in (1, 2, 3):
            f = f'wattlas_forbruger{i}'
            S(f'switch.{f}_aktiv', vaelg('on', 'on', 'off')); S(f'number.{f}_effekt', str(vaelg(2000, 50, 1500.5, 'x')))
            S(f'number.{f}_timer', str(vaelg(3, 1.5, 0, 'x'))); S(f'input_number.{f}_koert', str(vaelg(0, 1.2, 4)))
            S(f'time.{f}_faerdig', vaelg('06:00:00', '23:30:00', (nu[0] + timedelta(minutes=rnd.randint(-90, 90))).strftime('%H:%M:%S')))
        S('select.wattlas_lader_tilstand', vaelg('klar', 'klar', 'sol', 'stop'))
        S('sensor.wattlas_lader', 'klar', {'tilsluttet': vaelg(True, None, False), 'rest_kwh': vaelg(20, 0.05, 7.3), 'p_maks_w': vaelg(11000, 4000, 1000),
                                           'klar': vaelg('07:00', None, (nu[0] + timedelta(minutes=rnd.randint(-60, 600))).strftime('%H:%M'))},
          timestamp=nu[0].timestamp() - vaelg(10, 200, 400))
        S('number.wattlas_batteri_kwh', str(vaelg(10, 20, 0))); S('number.wattlas_maks_netimport_w', str(vaelg(11000, 4000)))
        prog = {'intervaller': vaelg(48, 72, 6), 'pv': [1.0] * 4, 'koeb': [1.0] * 4, 'salg': [0.5] * 4}
        hus = vaelg({'ok': True, 'liste': [vaelg(400, 2500.0, 6000) for _ in range(4)]}, {'ok': False, 'liste': []})
        hh = vaelg(None, None, {'forbruger': vaelg(True, False), 'batteri_kwh': vaelg(15, 0, 0.5, 'x'), 'reserve': vaelg(20, 'x'), 'slut_soc': 50, 'max_net_kw': vaelg(9, 0), 'slid': 0.4})
        soc, maks = vaelg(55.0, 3.0, 99.5), vaelg(90, 100, 50)
        basis = {'maximum_power_from_grid': vaelg(11000, 9000, 1000)}
        v = {'prognose': prog, 'hus': hus, 'hh': hh, 'beregning_basis': basis, 'soc': soc, 'maks_soc': maks}
        L = BE.Laeser(hass)
        gl = T.Template(var['fb_ekstra'], hass).async_render(v)
        py = BE.fb_ekstra(L, hh, prog, hus, basis)
        if isinstance(gl, dict) and 'wattlas_lader_plan' in str(gl):  # bevidst forskel (18/12): elbilen i ét stræk (single_constant) – 0.9.0 lod EMHASS dele den op
            gl = {**gl, 'set_deferrable_load_single_constant': [f['entity_id'] == 'sensor.wattlas_lader_plan' for f in gl['custom_deferrable_forecast_id']]}
        assert py == gl, (py, gl)
        gh = T.Template(var['hh_ekstra'], hass).async_render(v)
        ph = BE.hh_ekstra(L, hh, soc, maks)
        if soc < 5 and hh is not None:
            # bevidst forskel (audit 3/12 C8): hvad-hvis regner som den rigtige plan fra gulvet (5 %) – 0.9.0 sendte den målte SOC, så
            # soc_init/soc_final lå under minimum, og EMHASS svarede 400. Gulvet er altid 5 % her, så scriptet med SOC 5 er facit.
            udfald['hh_gulv'] += gh != T.Template(var['hh_ekstra'], hass).async_render({**v, 'soc': 5.0})
            gh = T.Template(var['hh_ekstra'], hass).async_render({**v, 'soc': 5.0})
        assert ph == gh and all(type(ph[k]) is type(gh[k]) for k in gh), (ph, gh)
        if ph:  # EMHASS kan løse hvad-hvis: start og slut ikke under minimum
            assert ph.get('soc_init', 1) >= ph['battery_minimum_state_of_charge'] <= ph['soc_final'], ph
        navne = [x['friendly_name'] for x in py.get('custom_deferrable_forecast_id', [])]
        udfald['forbruger'] += any('forbruger' in x for x in navne)
        udfald['elbil'] += 'Wattlas elbil' in navne
        udfald['hh'] += bool(ph)
        udfald['tom'] += not py
        ens += 1
    dt_util.now = ur
    assert all(x > 100 for k, x in udfald.items() if k != 'hh_gulv') and udfald['hh_gulv'] > 20, udfald
    # 1.1.12: plug-in-hybrid – planen får kun de halve timer under grænsen, og ingen bil, når laderen melder fejl
    from custom_components.wattlas.lader import FEJL_GRUND
    for e in list(hass.states.async_entity_ids()):
        hass.states.async_remove(e)
    S('select.wattlas_lader_tilstand', 'klar')

    ekstra = []

    def bil(koeb, maks_kr, rest=10, st='klar', p=10000):
        S('sensor.wattlas_lader', st, {'tilsluttet': True, 'rest_kwh': rest, 'p_maks_w': p, 'klar': (nu[0] + timedelta(hours=4, minutes=1)).strftime('%H:%M'),
                                       **({} if maks_kr == 'ingen' else {'maks_kr': maks_kr})}, timestamp=nu[0].timestamp())
        ud = BE.fb_ekstra(BE.Laeser(hass), None, {'intervaller': 48, 'pv': [0.0] * 48, 'koeb': koeb, 'salg': [0.0] * 48}, {'ok': True, 'liste': [500]}, {'maximum_power_from_grid': 17000})
        ekstra[:] = [ud]
        return ud and tuple(ud[f'{k}_of_each_deferrable_load'][0] for k in ('operating_hours', 'start_timesteps', 'end_timesteps'))
    nu[0] = nu[0].replace(hour=10, minute=0, second=0, microsecond=0)
    dt_util.now = lambda tz=None: nu[0]
    dyrt, blandet = [5.0] * 48, [5.0, 5.0, 3.0, 5.0, 3.0] + [5.0] * 43
    assert bil(dyrt, 'ingen') == bil(dyrt, None) == bil(dyrt, 5.0) == (1.0, 0, 8), (bil(dyrt, 'ingen'), bil(dyrt, None), bil(dyrt, 5.0))
    assert bil(dyrt, None, rest=2, p=1236) == (2.0, 0, 8) and not bil(dyrt, None, p=1000), ('6 A på én fase er også en ladning (1.1.13)', bil(dyrt, None, rest=2, p=1236))
    assert bil(blandet, 3.0) == (1.0, 2, 5), bil(blandet, 3.0)
    assert bil(blandet, 3.0, rest=30) == (1.0, 2, 5), ('aldrig flere timer end de billige', bil(blandet, 3.0, rest=30))
    assert bil(blandet, 3.0, rest=4) == (0.5, 2, 3), bil(blandet, 3.0, rest=4)
    assert ekstra[0]['wattlas_halve_timer'] == [[2, 4]], ekstra[0]
    samlet = [5.0, 2.9, 2.9, 2.0, 2.9] + [5.0] * 43  # (det billigste ligger midt i et billigt stykke: hele stykket er vinduet)
    assert bil(samlet, 3.0, rest=4) == (0.5, 1, 5), bil(samlet, 3.0, rest=4)
    spredt = [5.0, 2.9, 5.0, 2.0, 5.0, 2.0, 5.0, 2.9] + [5.0] * 40  # (de billigste hænger ikke sammen: fra den første til den sidste billige)
    assert bil(spredt, 3.0) == (1.0, 1, 8), bil(spredt, 3.0)
    # EMHASS kender ét vindue: rummer ét billigt stykke de billigste timer, bruges kun det (2,0 ligger alene og er for lidt)
    assert bil([2.9, 5.0, 2.0, 2.1, 2.2, 5.0, 2.9, 2.9] + [5.0] * 40, 3.0, rest=10) == (1.0, 2, 5), bil([2.9, 5.0, 2.0, 2.1, 2.2, 5.0, 2.9, 2.9] + [5.0] * 40, 3.0, rest=10)
    assert bil([2.0, 5.0, 5.0, 2.0] + [5.0] * 44, 3.0) == (1.0, 0, 4), 'de billigste ligger hver for sig: fra den første til den sidste'
    assert bil(dyrt, 'ingen') and 'wattlas_halve_timer' not in ekstra[0], 'ikke en hybrid: kaldet er som før'
    assert bil(dyrt, 4.99) == {} and bil([5.0] * 10 + [1.0] * 38, 3.0) == {}, 'ingen billige timer før fristen'
    assert bil(dyrt, 'ingen', st=FEJL_GRUND) == {}, 'laderen melder fejl'
    # 1.1.14: laderens frist med dato (weekendtid: "09:00" er først i morgen) – en gammel eller ulæselig frist bruges ikke
    for frist, slut in ((nu[0] + timedelta(hours=14), 28), (nu[0] - timedelta(minutes=1), 8), (None, 8), ('x', 8)):
        S('sensor.wattlas_lader', 'klar', {'tilsluttet': True, 'rest_kwh': 10, 'p_maks_w': 10000, 'klar': (nu[0] + timedelta(hours=4, minutes=1)).strftime('%H:%M'),
                                                 'frist': frist.isoformat() if hasattr(frist, 'isoformat') else frist}, timestamp=nu[0].timestamp())
        ud = BE.fb_ekstra(BE.Laeser(hass), None, {'intervaller': 48, 'pv': [0.0] * 48, 'koeb': dyrt, 'salg': [0.0] * 48}, {'ok': True, 'liste': [500]}, {'maximum_power_from_grid': 17000})
        assert ud['end_timesteps_of_each_deferrable_load'] == [slut], (frist, ud)
    # 1.1.14: uden afgangstid (frist = False) – det billigste stræk i alt, planen kender; 10 kWh ved 10 kW = 2 halve timer
    def fri(koeb, pv=None, salg=None, hus=None, **a):
        S('sensor.wattlas_lader', 'venter', {'tilsluttet': True, 'rest_kwh': 10, 'p_maks_w': 10000, 'klar': '', 'frist': False, **a}, timestamp=nu[0].timestamp())
        n = len(koeb)
        ud = BE.fb_ekstra(BE.Laeser(hass), None, {'intervaller': n, 'pv': pv or [0.0] * n, 'koeb': koeb, 'salg': salg or [0.0] * n}, {'ok': True, 'liste': hus or [500] * n}, {'maximum_power_from_grid': 17000})
        return ud and tuple(ud[f'{k}_of_each_deferrable_load'][0] for k in ('operating_hours', 'start_timesteps', 'end_timesteps'))
    assert fri([5.0] * 60 + [1.0] * 2 + [5.0] * 8) == (1.0, 60, 62), ('et døgn efter det gamle "klar kl."', fri([5.0] * 60 + [1.0] * 2 + [5.0] * 8))
    assert fri([2.0] * 70) == (1.0, 0, 2), 'samme pris hele vejen: det tidligste – bilen skubbes ikke foran sig'
    assert fri([2.0] * 40 + [1.995] * 30) == (1.0, 0, 2) and fri([2.0] * 40 + [1.9] * 30) == (1.0, 40, 42), 'under 1 øre er ikke værd at vente på'
    assert fri([3.0, 1.0] + [3.0] * 20 + [1.5] * 20) == (1.0, 22, 24), 'hele strækket skal være billigt, ikke kun én halv time'
    assert fri([1.0] * 35) == {} and fri([1.0] * 36) == (1.0, 0, 2), 'under 18 timer med kendte priser: venter på morgendagens'
    assert fri([1.0] * 10, i_gang=True) == (1.0, 0, 2), 'en ladning i gang bliver i planen'
    # … men en ladning, planen allerede har lagt, bliver stående om formiddagen (ellers rykkes en ladning midt på dagen til dagen efter, dag efter dag)
    def gammel_plan(*halve, alder=60):  # de halve timer fra nu, hvor bilen lader i den seneste plan
        t0 = nu[0].timestamp() // 1800 * 1800
        S('sensor.wattlas_lader_plan', 0, {'deferrables_schedule': [{'date': datetime.fromtimestamp(t0 + i * 1800, ZoneInfo('UTC')).isoformat(), 'wattlas_lader_plan': '10000.0' if i in halve else '0.0'}
                                                                    for i in range(-4, 36)]}, timestamp=nu[0].timestamp() - alder)
    gammel_plan(8, 9); assert fri([1.0] * 20) == (1.0, 8, 10), ('lagt aftenen før', fri([1.0] * 20))
    assert fri([1.0] * 40) == (1.0, 0, 2), 'med nye priser vælges der igen'
    gammel_plan(8, 9, alder=7300); assert fri([1.0] * 20) == {}, 'en plan fra en tidligere tilslutning tæller ikke'
    gammel_plan(0, 1); assert fri([1.0] * 20) == (1.0, 0, 2), 'tiden er nu'
    gammel_plan(-2, -1); assert fri([1.0] * 20) == {}, 'en ladning, der er passeret, tæller ikke'
    gammel_plan(9); assert fri([1.0] * 10) == (1.0, 8, 10), 'mangler bilen mere end før, skal den stadig nå det inden for de kendte priser'
    gammel_plan(8, 9); assert fri([1.0] * 20, maks_kr=3.0) == (1.0, 8, 10)
    gammel_plan(8, 10); assert fri([5.0] * 8 + [1.0, 5.0, 1.0] + [5.0] * 9, maks_kr=3.0) == (1.0, 8, 11), 'hybrid: billige halve timer hver for sig, ingen blok hen over den dyre'
    S('sensor.wattlas_lader_plan', 0)
    # (review) pladsen regnes af husets forbrug i strækket: én spids på et andet tidspunkt holder ikke bilen ude (ingen nødladning redder den)
    h = [500] * 70; h[12] = 16500
    assert fri([2.0] * 30 + [1.0] * 40, hus=h) == (1.0, 30, 32) and fri([2.0] * 70, hus=h) == (1.0, 0, 2), ('spids', fri([2.0] * 30 + [1.0] * 40, hus=h))
    assert fri([3.0] * 12 + [1.0] + [3.0] * 57, hus=h) == (1.0, 0, 2), 'aldrig hen over spidsen'
    assert fri([2.0] * 70, hus=[500, 500, 9500] * 23 + [500], rest_kwh=20)[0] == 3.0, 'mindre plads = længere stræk'
    assert fri([2.0] * 70, hus=([500] * 3 + [16500]) * 17 + [500] * 2, rest_kwh=20) == (1.0, 0, 2), 'ikke plads til det hele i ét stræk: en del, så den kommer i gang'
    assert fri([2.0] * 70, hus=[16500] * 70) == {}, 'aldrig plads'
    assert fri([2.0] * 10, hus=[500] * 4 + [16500] * 6, i_gang=True) == (1.0, 0, 2), 'i gang: pladsen nu'
    # i gang: fra nu, også når senere er billigere · plug-in-hybrid uden plads til det hele: ikke en del, men de billige halve timer som før
    assert fri([2.0] * 4 + [1.0] * 40, i_gang=True) == (1.0, 0, 2), 'i gang er fra nu'
    assert fri([2.0] * 10 + [1.0] * 30, hus=[9000] * 10 + [500] * 30, rest_kwh=20, i_gang=True) == (2.5, 0, 5), 'i gang: pladsen og tiden regnes fra nu, ikke fra et billigere stræk senere'
    trangt = ([500] * 3 + [13000]) * 17 + [500] * 2
    assert fri([2.0] * 70, hus=trangt, rest_kwh=150, maks_kr=3.0) == (35.0, 0, 70) and fri([2.0] * 70, hus=trangt, rest_kwh=150) == (19.0, 0, 38)
    # en fleksibel forbruger på samme tid, som der ikke er plads til sammen med bilen: bilen må flyttes senere
    for e, v in (('switch.wattlas_forbruger1_aktiv', 'on'), ('number.wattlas_forbruger1_effekt', 7000), ('number.wattlas_forbruger1_timer', 2), ('number.wattlas_forbruger1_koert', 0)): S(e, v)
    S('time.wattlas_forbruger1_faerdig', (nu[0] + timedelta(hours=8)).strftime('%H:%M:00'))
    fri([2.0] * 70)  # (bilen venter igen)
    def bil(koeb, hus): return BE.fb_ekstra(BE.Laeser(hass), None, {'intervaller': 70, 'pv': [0.0] * 70, 'koeb': koeb, 'salg': [0.0] * 70}, {'ok': True, 'liste': hus}, {'maximum_power_from_grid': 17000})
    assert [bil([2.0] * 70, [w] * 70)['end_timesteps_of_each_deferrable_load'][1] for w in (0, 500)] == [2, 70], 'plads til begge / ikke plads'
    assert bil([2.0] * 40 + [1.0] * 30, [500] * 70)['end_timesteps_of_each_deferrable_load'][1] == 42, 'forbrugeren er færdig inden'
    S('switch.wattlas_forbruger1_aktiv', 'off')
    sol = [0.0] * 20 + [10500.0] * 2 + [0.0] * 48
    assert fri([2.0] * 70, pv=sol, salg=[0.5] * 70) == (1.0, 20, 22) and fri([2.0] * 70, pv=sol, salg=[3.0] * 70) == (1.0, 0, 2), 'solens overskud koster det, den kunne sælges for'
    assert fri([2.0] * 70, pv=sol, salg=[0.5] * 70, hus=[10500] * 70) == (2.0, 0, 4), 'huset bruger solen: intet overskud'
    # … plug-in-hybrid: kun et stræk, hvor hver halve time er billigere end benzin – ellers de enkelte billige som før
    assert fri([1.0, 4.0] + [5.0] * 20 + [2.9] * 48, maks_kr=3.0) == (1.0, 22, 24), 'ikke ind i en dyr halv time'
    assert fri([5.0, 2.0] * 35, maks_kr=3.0) == (1.0, 1, 70), ('billige halve timer hver for sig', fri([5.0, 2.0] * 35, maks_kr=3.0))
    assert fri([5.0] * 70, maks_kr=3.0) == {}, 'aldrig over benzinprisen'
    dt_util.now = ur
    print('Plug-in-hybrid i planen (kun billige halve timer før fristen) og en lader med fejl: OK')
    print(f'Bestillingens udskydelige laster og hvad-hvis = scriptet ({ens} sammenligninger, {udfald}): OK')
    await hass.async_stop(force=True)



async def efter_emhass():
    """Genforsøget uden laveste prioritet, kontrollen af EMHASS' publicerede tal og kandidaten til den gemte plan = scriptet."""
    hass = await ny_hass()
    S = hass.states.async_set

    class L_(yaml.SafeLoader):
        pass
    L_.add_multi_constructor('!', lambda loader, s, n: None)
    seq = yaml.load((REPO / 'tests/tvilling/emhass_forbindelse_fase3.yaml').read_text(encoding='utf-8'), L_)['script']['emhass_test_helios']['sequence']
    drop = next(t for t in seq if isinstance(t, dict) and 'repeat' in t)['repeat']['sequence'][0]['variables']['fb_ekstra']
    var = {k: v for trin in seq if isinstance(trin, dict) and 'variables' in trin for k, v in trin['variables'].items()}
    rnd = random.Random(89)
    vaelg = lambda *x: rnd.choice(x)  # noqa: E731
    ur, nu = dt_util.now, [dt_util.now()]
    dt_util.now = lambda tz=None: nu[0]
    ens, ok_ = 0, 0
    for _ in range(3000):
        for e in list(hass.states.async_entity_ids()):
            hass.states.async_remove(e)
        nu[0] = ur() + timedelta(minutes=rnd.uniform(-600, 600))
        t = nu[0].timestamp()
        # genforsøg uden laveste prioritet
        n = rnd.randint(1, 4)
        navne = [f'sensor.p{i}' for i in range(n)]
        if rnd.random() < .5:
            navne[-1] = 'sensor.wattlas_lader_plan'
        fb = {'number_of_deferrable_loads': n, 'nominal_power_of_deferrable_loads': list(range(n)), 'operating_hours_of_each_deferrable_load': [1.5] * n,
              'custom_deferrable_forecast_id': [{'entity_id': x, 'unit_of_measurement': 'W', 'friendly_name': x} for x in navne]}
        assert BE.uden_laveste(fb) == T.Template(drop, hass).async_render({'fb_ekstra': fb}), fb
        # EMHASS' publicerede tal
        god = rnd.random() < .5  # halvdelen: en gyldig publicering
        pub = t - (1 if god else vaelg(1, 1, 30, -5))
        for e, v in (('sensor.optim_status', vaelg('Optimal', 'Optimal', 'Infeasible', 'unknown')), ('sensor.p_batt_forecast', vaelg(1500, -9000, 'x', 'unavailable')),
                     ('sensor.soc_batt_forecast', vaelg(55, 3, 101)), ('sensor.p_grid_forecast', vaelg(200, -12000, 20000))):
            S(e, str({'sensor.optim_status': 'Optimal', 'sensor.p_batt_forecast': 1500, 'sensor.soc_batt_forecast': 55, 'sensor.p_grid_forecast': 200}[e] if god else v), {},
              timestamp=pub + (0 if god else vaelg(0, 0, 0, -10)))
        for k, v in (('maks_eksport_w', vaelg(9000, 'x')), ('maks_netimport_w', vaelg(11000, 'unknown'))):
            S(f'number.wattlas_{k}', str(v if not god else {'maks_eksport_w': 9000, 'maks_netimport_w': 11000}[k]))
        start_ts = (t // 1800) * 1800 if god else vaelg((t // 1800) * 1800, (t // 1800) * 1800 - 1800)
        status, cl, dl = (200, 5000.0, 6000.0) if god else (vaelg(200, 200, 500, '200'), vaelg(5000.0, 1000.0), vaelg(6000.0, 1000.0))
        v = {'publiceret_fra': pub, 'publicering': {'status': status}, 'charge_limit': cl, 'discharge_limit': dl, 'start_ts': start_ts}
        gl = T.Template(var['resultater_ok'], hass).async_render(v)
        assert BE.resultater_ok(BE.Laeser(hass), pub, status, cl, dl, start_ts) == gl, (v, gl)
        ok_ += gl
        # kandidaten (EMHASS' publicerede serier)
        for e, a, k in BE._UD:
            S(e, '1', {a: vaelg([{'date': dt_util.utc_from_timestamp(t + 1800 * i).isoformat(), k: vaelg(round(rnd.uniform(-5000, 5000), 1), '12', None, 'x')}
                                 for i in range(vaelg(48, 60, 3, 0))], None)})
        go = T.Template(var['candidate_event']['output'], hass).async_render({})
        assert BE.plan_ud(BE.Laeser(hass)) == go
        ens += 1
    # bevidst forskel (1.1.10): "Optimal (Incumbent)" = EMHASS nåede tidsgrænsen, men planen overholder alle begrænsninger – godtages. En plan med droppede
    # begrænsninger ("Optimal (Relaxed)") og alt andet afvises stadig
    for status, godt in (('Optimal', True), ('Optimal (Incumbent)', True), ('Optimal (Relaxed)', False), ('Incumbent', False), ('user_limit', False), ('Infeasible', False)):
        t = nu[0].timestamp()
        for e, x in (('sensor.optim_status', status), ('sensor.p_batt_forecast', 1500), ('sensor.soc_batt_forecast', 55), ('sensor.p_grid_forecast', 200),
                     ('number.wattlas_maks_eksport_w', 9000), ('number.wattlas_maks_netimport_w', 11000)):
            hass.states.async_remove(e); S(e, str(x), {}, timestamp=t - 1)
        assert BE.resultater_ok(BE.Laeser(hass), t - 1, 200, 5000.0, 6000.0, (t // 1800) * 1800) is godt, status
    dt_util.now = ur
    assert ok_ > 50, ok_
    print(f'Genforsøg uden laveste prioritet, kontrol af EMHASS-tallene og kandidaten = scriptet ({ens} sammenligninger, {ok_} godkendt): OK')
    await hass.async_stop(force=True)


asyncio.run(main())
asyncio.run(hus())
asyncio.run(basis_storm())
asyncio.run(laster())
asyncio.run(efter_emhass())
