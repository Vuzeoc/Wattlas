"""1.1.11: overvågningens motor inde i Home Assistant (overvaagning.py): timerne, lageret, beskederne, fejlteksterne og siden – og at den intet kan styre."""
import ast
import asyncio
import json
import pathlib
import re
import sys
from datetime import date, datetime, timedelta
from types import SimpleNamespace

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / 'tests')]
from tvillingtest import ny_hass  # noqa: E402
import test_afvigelser as TA  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import OPSAETNING, haendelser as H, maalere, overvaagning as O, selvtjek  # noqa: E402
from custom_components.wattlas.const import OVERVAAGNING_LAGER, TRIN  # noqa: E402

KILDE = REPO / 'custom_components/wattlas'
UR = SimpleNamespace(nu=None)


class Falsk:
    """Målingerne: navne og timetal fra test_afvigelser."""

    def __init__(self, X):
        self.X, self.kald, self.uden, self.hist, self.fejltekster = X, [], set(), {}, []

    def find(self, _hass):
        return [maalere.Maaling(r, f'sensor.{r}', {'s1_w': 'Streng 1, effekt', 's2_w': 'Streng 2, effekt', 's1_v': 'Streng 1, spænding', 's2_v': 'Streng 2, spænding'}.get(r, r),
                                'Fravalgt af dig.' if r == 'ude' and 'ude' in self.uden else '') for r in self.X]

    async def hent(self, _hass, ent, fra, til=None):
        self.kald.append((sorted(ent), fra))
        til = (til or UR.nu).timestamp()
        return {e: [{'start': float(t), 'mean': v[0], 'min': v[1], 'max': v[2]} for t, v in self.X[e[7:]].items() if fra.timestamp() <= t and t + 3600 <= til] for e in ent}

    async def eget(self, _hass, dage):
        self.eget_dage = dage
        return self.hist


async def op(F):
    hass = await ny_hass()
    O.maalere = SimpleNamespace(find=F.find, hent=F.hent, har_timetal=F.har if hasattr(F, 'har') else maalere.har_timetal, FAELLES=maalere.FAELLES, Maaling=maalere.Maaling,
                                fejltekster=lambda _h: F.fejltekster, fejl_nu=maalere.fejl_nu)
    hass.data[OPSAETNING] = {'kanal': 'deye'}
    hass.config.components.add('recorder')
    for k in (*TRIN['batteri'], *TRIN['elnet']):
        hass.states.async_set(f'number.wattlas_{k}', '10')
    hass.states.async_set('number.wattlas_batteri_kwh', '30')
    hass.states.async_set('switch.emhass_ui_recovery', 'on')
    sendt = []

    async def send(_h, titel, tekst, tag):
        sendt.append((str(titel), str(tekst), tag))
    O.send_besked, O.async_get_integration = send, lambda *_: asyncio.sleep(0, SimpleNamespace(version='1.1.11'))
    O.selvtjek = SimpleNamespace(eget=F.eget, EGET=selvtjek.EGET, perioder=selvtjek.perioder, egen_styring=selvtjek.egen_styring)
    hass.data[H.HISTORIK] = SimpleNamespace(h=H.Historik(), n=0)
    hass.data[H.HISTORIK].aendret = lambda: setattr(hass.data[H.HISTORIK], 'n', hass.data[H.HISTORIK].n + 1)
    return hass, sendt


def stil(dag, time, minut=7):
    UR.nu = dt_util.start_of_local_day(TA.FRA + timedelta(days=dag)).replace(hour=time, minute=minut)


async def motoren():
    """Ny installation på et anlæg med 40 dages historik; en streng falder ud dag 42 kl. 11; den er tilbage dag 44."""
    X, _L, _k = TA.anlaeg('fuldt', fejl=lambda n, kl, v: kl != 'bil' and (n == 42 and kl >= 11 or n == 43) and v.update(s2_w=0.0, s2_v=1.0))
    F = Falsk(X)

    async def har(_h, ent, _nu):
        return set(ent) - {'sensor.l3_v'}
    F.har = har
    hass, sendt = await op(F)
    af = await O.opret(hass)
    v = hass.data[O.VAGT]
    stil(40, 3)
    await v.time()
    d = v.data
    assert len(d['dage']) == 40 and d['regnet'] == '2030-10-10' and not sendt and not hass.data[H.HISTORIK].h.liste, 'første gang: straks, med det, Home Assistant har gemt'
    assert [m.grund for m in v.maalinger if m.rolle == 'l3_v'] == ['Home Assistant har ingen timetal for den det seneste døgn.'] and 'l3_v' not in d['roller']
    n = len(F.kald)
    stil(40, 5); await v.time()
    assert len(F.kald) == n + 1 and F.kald[-1][1] == dt_util.start_of_local_day(TA.FRA + timedelta(days=39)), 'ellers kun i går og i dag'
    stil(41, 7); await v.time(); assert d['regnet'] == '2030-10-10'
    stil(41, 8); await v.time(); assert d['regnet'] == '2030-10-11' and len(d['dage']) == 41, 'i går først kl. 8'
    n, skrevet = len(F.kald), hass.data[H.HISTORIK].n; stil(41, 9); await v.time(); assert len(F.kald) == n + 1 and d['regnet'] == '2030-10-11', 'én gang i døgnet'
    assert hass.data[H.HISTORIK].n == skrevet, 'intet nyt: historikken skrives ikke'
    for kl in range(8, 18):
        stil(42, kl); await v.time()
        if kl < 13:
            assert not sendt, kl
            skrevet = hass.data[H.HISTORIK].n
        assert kl != 13 or hass.data[H.HISTORIK].n > skrevet, 'et nyt fund midt på dagen gemmes og vises med det samme'
    assert len(sendt) == 1 and sendt[0][0] == 'Kontrollér: Streng 2 leverer ikke strøm' and sendt[0][2] == 'wattlas_ov_s2_vaek', sendt
    h = hass.data[H.HISTORIK].h.nyeste('ov_s2_vaek')
    assert h['beskeder'][0]['titel'] == sendt[0][0] and h['beskeder'][0]['tekst'] == sendt[0][1] and H.aktiv(h) and h['perioder'][0][0][:13] == '2030-10-13T13', h['perioder']
    side = v.side()
    assert {'navn': 'Streng 2: Leverer strøm', 'status': 'afvigelse', 'tekst': 'Streng 2 leverer ikke strøm'} in side['regler'] and side['dage'] == 42 and side['gemmes']
    assert 'Husets grundforbrug' in {x['navn'] for x in side['regler']}, 'de regler, der kun regnes om morgenen, står der hele dagen'
    assert all(x['tekst'] for x in side['regler'] if x['status'] == 'mangler') and all(':' in x['navn'] or x['navn'] in O.REGLER.values() for x in side['regler'])
    assert not [x for x in side['regler'] if re.search(r'_|^[a-z]\d', x['navn'])], side['regler']
    # genstart midt i fejlen: intet er glemt, og der kommer ikke en besked mere
    await v.lager.async_save(d)
    hist = hass.data[H.HISTORIK]
    af()
    af = await O.opret(hass)
    v2 = hass.data[O.VAGT]
    v2.maalinger = v.maalinger  # (navnene findes igen to minutter efter starten)
    assert v2 is not v and v2.data == json.loads(json.dumps(d)) and v2.side()['regler'] == v.side()['regler'] != [], 'siden viser det samme efter en genstart'
    v2.maalinger = []
    stil(43, 8); await v2.time(); stil(43, 12); await v2.time()
    assert len(sendt) == 1 and H.aktiv(hist.h.nyeste('ov_s2_vaek'))
    for kl in (8, 10, 12, 14):
        stil(44, kl); await v2.time()
    assert len(sendt) == 2 and sendt[1][0] == 'Normal igen: Streng 2 leverer ikke strøm' and not H.aktiv(hist.h.nyeste('ov_s2_vaek')), sendt
    assert [x['titel'] for x in hist.h.nyeste('ov_s2_vaek')['beskeder']] == [x[0] for x in sendt]
    # Home Assistant var slukket i tre dage: de mangler ikke
    stil(48, 8); await v2.time()
    assert set(v2.data['dage']) == {(TA.FRA + timedelta(days=n)).isoformat() for n in range(48)}
    # ændringer, der kan forklare noget, får en dato
    assert not v2.data.get('maerker')
    hass.states.async_set(f"number.wattlas_{TRIN['batteri'][0]}", '7')
    F.uden.add('ude')
    O.forfra(hass); await hass.async_block_till_done()
    assert v2.data['maerker'] == {'2030-10-18': ['ændrede grænser i Wattlas', 'nye eller fjernede målinger']}, v2.data['maerker']
    for _ in range(2):  # (samme ændring to gange: hentningen fejlede første gang)
        v2.data['vilkaar']['version'] = '1'; await v2._maerker(TA.FRA + timedelta(days=47), set(), set())
    assert v2.data['maerker'].pop('2030-10-18')[2:] == ['en ny version af Wattlas (1.1.11)']; v2.data['maerker']['2030-10-18'] = []
    hass.states.async_set(f"number.wattlas_{TRIN['batteri'][0]}", 'unavailable'); stil(49, 8); await v2.time()
    assert list(v2.data['maerker']) == ['2030-10-18'], 'en indstilling, der ikke svarer, er ikke en ændring'
    # fejler noget, når det kun loggen, og næste time prøver igen
    F.hent, gl = None, F.hent
    O.maalere.hent = None
    stil(49, 9); await v2.time(); assert not v2.i_gang
    O.maalere.hent = gl
    hass.data.pop(H.HISTORIK); await v2.time()
    hass.data[H.HISTORIK] = hist
    # slet: filen er væk, og en levende timer kan ikke skrive den igen
    await v2.lager.async_save(v2.data)
    fil = pathlib.Path(hass.config.config_dir) / '.storage' / OVERVAAGNING_LAGER
    assert fil.exists()
    await O.fjern(hass); assert not fil.exists() and v2.data == {'dage': {}}
    hass.data.pop(OPSAETNING); v2.gem(); hass.bus.async_fire('homeassistant_final_write'); await hass.async_block_till_done(); assert not fil.exists()
    af()
    await hass.async_stop(force=True)


async def maalingen_forsvinder():
    """En streng falder ud, og dagen efter melder inverteren slet ikke mere: hændelsen må ikke lukke, fordi målingen mangler. Det gør den kun, når du fravælger den."""
    X, _L, _k = TA.anlaeg('fuldt', fejl=lambda n, kl, v: kl != 'bil' and n >= 42 and v.update(s2_w=0.0, s2_v=1.0))
    vaek = dt_util.start_of_local_day(TA.FRA + timedelta(days=43)).timestamp()
    for r in ('s1_w', 's2_w', 's1_v', 's2_v'):
        X[r] = {t: v for t, v in X[r].items() if t < vaek}
    F = Falsk(X)

    async def har(_h, ent, nu):
        return {e for e in ent if any(nu.timestamp() - 86400 <= t < nu.timestamp() for t in X[e[7:]])}
    F.har = har
    hass, sendt = await op(F)
    hass.states.async_set('switch.emhass_ui_recovery', 'off')
    af = await O.opret(hass)
    v, hist = hass.data[O.VAGT], hass.data[H.HISTORIK]
    for dag, kl in ((42, 8), (42, 16), (43, 8), (44, 9), (45, 9), (46, 9)):
        stil(dag, kl); await v.time()
    h = hist.h.nyeste('ov_s2_vaek')
    assert H.aktiv(h) and [m.grund for m in v.maalinger if m.rolle == 's2_w'] == [O.UDEN_TAL] and len(sendt) == 1, (h['perioder'], sendt)
    find, O.maalere.find = O.maalere.find, lambda _h: [maalere.Maaling(m.rolle, m.entitet, m.navn, 'Fravalgt af dig.') if m.rolle[0] == 's' and m.rolle[1:2].isdigit() else m for m in F.find(_h)]
    O.forfra(hass); await hass.async_block_till_done()
    assert h['afsluttet_af'] == 'maales_ikke' and len(sendt) == 1, (h['perioder'], v.data['roller'])
    O.maalere.find = find
    # "Normal igen" er slået fra: hændelsen slutter i historikken, men der kommer ingen besked
    h = hist.h.meld('ov_x', UR.nu, alvor='advarsel', titel='X'); hist.h.besked(h, UR.nu, 'X', 'x')
    for valg, n in (('off', 1), ('on', 2)):
        hass.states.async_set('switch.emhass_ui_recovery', valg); await v.send(h, True, UR.nu); assert len(sendt) == n, valg
    af()
    await hass.async_stop(force=True)


async def dagene():
    """Ferie, egen styring og planens tal kommer på dagene; en fil fra en nyere version bliver ikke overskrevet."""
    X, _L, _k = TA.anlaeg('fuldt')
    F = Falsk(X)

    async def har(_h, ent, _nu):
        return set(ent)
    F.har = har
    hass, sendt = await op(F)
    fil = pathlib.Path(hass.config.config_dir) / '.storage' / OVERVAAGNING_LAGER
    fil.parent.mkdir(exist_ok=True)
    nyere = json.dumps({'version': 9, 'minor_version': 1, 'key': OVERVAAGNING_LAGER, 'data': {'dage': {}}})
    fil.write_text(nyere, encoding='utf-8')
    af = await O.opret(hass)
    v = hass.data[O.VAGT]
    assert v.lager is None and v.side()['gemmes'] is False
    dag = TA.FRA + timedelta(days=39)
    t0 = dt_util.start_of_local_day(dag).timestamp()
    rows = [[t0 + 1800 * n, 2000.0 if 20 <= n < 30 else 0.0, 1000.0, 1000.0 if n < 20 else -1000.0] for n in range(48)]
    hass.states.async_set('sensor.wattlas_dagsplan', 'x', {'forrige': rows, 'forrige_dag': dag.isoformat()})
    st = lambda s, t: SimpleNamespace(state=s, last_changed=datetime.fromtimestamp(t, dt_util.UTC), last_updated=datetime.fromtimestamp(t, dt_util.UTC))  # noqa: E731
    F.hist = {'binary_sensor.wattlas_ferie': [st('on', t0 - 40 * 3600), st('off', t0 - 30 * 3600)]}
    stil(40, 8); await v.time()
    x = v.data['dage'][dag.isoformat()]
    assert (x['prog_sol'], x['prog_hus'], x['prog_bat']) == (10.0, 24.0, 18.0) and 'eget' not in x, x
    foer = v.data['dage'][(dag - timedelta(days=2)).isoformat()]
    assert foer.get('ferie') == 1 and 'prog_sol' not in foer and F.eget_dage == 11, (foer.get('ferie'), F.eget_dage)
    assert sum(1 for r in v.data['dage'].values() if r.get('ferie')) <= 2
    v.gem(); await hass.async_block_till_done(); assert fil.read_text(encoding='utf-8') == nyere
    af()
    await hass.async_stop(force=True)
    L = lambda a: SimpleNamespace(attr=lambda _e, k: a.get(k))  # noqa: E731
    assert O.dagsplanens(L({'forrige_dag': '2030-01-01', 'forrige': rows}), '2030-01-02') == {} and O.dagsplanens(L({'forrige_dag': 'a', 'forrige': [['x']]}), 'a') == {}
    assert O.dagsplanens(L({'forrige_dag': 'a', 'forrige': rows[:10]}), 'a') == {}, 'en halv plan er ikke en plan'
    assert O.tabel({'sensor.a': [{'start': 3600.0, 'change': 1.5}, {'start': 7200.0, 'mean': None}], 'sensor.b': []}, {'x': 'sensor.a', 'y': 'sensor.b'}) == {'x': {3600: (1500.0, None, None)}}


async def fejltekster():
    F = Falsk({})
    hass, sendt = await op(F)
    af = await O.opret(hass)
    v, hist, e = hass.data[O.VAGT], hass.data[H.HISTORIK], 'sensor.inv_fault'
    F.fejltekster = [e]
    stil(1, 10, 0)

    async def minutter(n, tilstand):
        hass.states.async_set(e, tilstand, {'friendly_name': 'Inverter Fault'})
        for _ in range(n):
            UR.nu += timedelta(minutes=1)
            await v.minut()
    await minutter(5, 'OK'); await minutter(4, 'Problem'); await minutter(6, 'OK'); assert not hist.h.liste, 'et blink er ingenting'
    await minutter(7, 'Problem')
    h = hist.h.nyeste('inv_' + e)
    assert h['alvor'] == 'observation' and H.aktiv(h) and h['titel'] == 'Inverter Fault: Problem' and not sendt
    await minutter(4, 'OK'); assert H.aktiv(h)
    await minutter(3, 'OK'); assert not H.aktiv(h)
    await minutter(70, 'F23 Tz_GFCI_OC'); h = hist.h.nyeste('inv_' + e)
    assert len(sendt) == 1 and h['alvor'] == 'advarsel' and 'F23' in sendt[0][0] and sendt[0][2] == 'wattlas_inv_' + e, sendt
    await minutter(12, 'unavailable'); await minutter(70, 'F23 Tz_GFCI_OC'); assert len(sendt) == 1 and H.aktiv(h) and len(h['perioder']) == 2, 'utilgængelig er ikke overstået, og der kommer ikke en ny besked'
    n = hist.n; v.meldt.clear(); await minutter(70, 'F23 Tz_GFCI_OC'); assert hist.n == n, 'efter en genstart skrives den samme fejl ikke igen hvert minut'
    await minutter(1, 'X' * 250); n = hist.n; await minutter(5, 'X' * 250); assert hist.n == n and len(h['titel']) == 200, 'heller ikke en lang tekst'
    F.fejltekster = []; await minutter(1, 'F23'); assert h['afsluttet_af'] == 'maales_ikke'
    # har styringens egen advarsel meldt det, kommer der ikke to
    F.fejltekster = ['sensor.b']; hass.states.async_set('sensor.b', 'Fault'); hass.states.async_set('binary_sensor.emhass_ui_inverterfejl', 'on')
    for _ in range(70):
        UR.nu += timedelta(minutes=1); await v.minut()
    assert len(sendt) == 1 and H.aktiv(hist.h.nyeste('inv_sensor.b'))
    # laderens meldinger bliver til ladninger – ikke i skygge
    for skygge in (True, False):
        for n in range(40):
            UR.nu += timedelta(minutes=1)
            hass.bus.async_fire('wattlas_lader', {'ordre_a': 16, 'effekt_w': 11000.0, 'tilsluttet': True, 'bil_soc': None, 'skygge': skygge})
            await hass.async_block_till_done()
        hass.bus.async_fire('wattlas_lader', {'ordre_a': 0, 'effekt_w': 0.0, 'tilsluttet': False, 'skygge': skygge}); await hass.async_block_till_done()
    assert [x['w'] for x in v.data['ladninger']] == [{'16': 11000}], v.data.get('ladninger')
    v.data['dage'] = {'2030-09-01': {}}
    for lader in ({}, {'effekt': 'sensor.x'}):
        hass.data[OPSAETNING] = {'kanal': 'deye', 'lader': lader}; assert ('bil_afbrudt' in v._regn({}, date(2030, 9, 2), {}, True)) == bool(lader)
    # en ladning i gang, hvor intet er galt endnu, lukker ikke den forriges fejl – den kan selv vise den
    v.data['ladninger'] = [{'fra': '2030-09-01T20:00:00', 'w': {'16': 11000}, 'fald': [11000.0, 3700.0], 'afbrud': 3, 'soc': True}]
    nu_ = {'fra': '2030-09-02T01:00:00', 'w': {'16': 11000}, 'fald': None, 'afbrud': 0, 'soc': True}
    for i_gang, fald, afbrud in ((nu_, True, True), ({**nu_, 'afbrud': 4}, False, True), ({**nu_, 'fald': [11000.0, 3700.0]}, True, False)):
        v.ladning = SimpleNamespace(nu=lambda x=i_gang: x); s = v._regn({}, date(2030, 9, 2), {}, False)
        assert (isinstance(s['bil_effekt'], TA.A.Fund), isinstance(s['bil_afbrudt'], TA.A.Fund)) == (fald, afbrud), (i_gang, s)
    v.data['dage'] = {}
    r = await hass.services.async_call('wattlas', 'overvaagning', {}, blocking=True, return_response=True)
    assert r == {'maalinger': [], 'regler': [], 'fejltekster': 1, 'dage': 0, 'regnet': None, 'maerker': [], 'gemmes': True}, r
    json.dumps(r)
    af()
    await hass.async_stop(force=True)


def beskederne():
    h = H.Historik(); nu = datetime(2030, 12, 1, 12, tzinfo=dt_util.UTC)
    x = h.meld('ov_y', nu, alvor='observation', titel='T', grundlag='G.', goer='Gør.', maalt={'hvad': 'Tab', 'forventet': 3.0, 'maalt': 4.25, 'enhed': 'kWh'})
    assert not O.skal_sendes(x, nu)
    x = h.meld('ov_y', nu, alvor='advarsel'); assert O.skal_sendes(x, nu)
    assert O.besked(x, False) == ('Kontrollér: T', 'Tab: 4,2 kWh (normalt 3).\nG.\nGør.\nWattlas har kun målt det og har ikke ændret noget. Se mere under Anlægstjek.')
    h.besked(x, nu, 'T', 't'); x['beskeder'][-1]['alvor'] = 'advarsel'
    assert not O.skal_sendes(x, nu + timedelta(days=30)), 'den samme, der bare bliver ved, gentages ikke'
    h.afslut(x, nu + timedelta(days=1)); h.meld('ov_y', nu + timedelta(days=2)); assert not O.skal_sendes(x, nu + timedelta(days=2)), 'tilbage inden for en uge'
    h.afslut(x, nu + timedelta(days=6)); h.meld('ov_y', nu + timedelta(days=8)); assert O.skal_sendes(x, nu + timedelta(days=8)), 'tilbage efter mere end en uge'
    h.besked(x, nu + timedelta(days=8), 'T', 't'); assert len(x['beskeder']) == 1 and x['beskeder'][0]['n'] == 2
    h.afslut(x, nu + timedelta(days=8, hours=1)); h.meld('ov_y', nu + timedelta(days=8, hours=2)); assert not O.skal_sendes(x, nu + timedelta(days=8, hours=2)), 'den samme tekst igen: ugen regnes fra den sidste gang'
    h.afslut(x, nu + timedelta(days=9)); h.meld('ov_y', nu + timedelta(days=15, hours=1)); assert O.skal_sendes(x, nu + timedelta(days=15, hours=1))
    assert O.normal_igen(x) and not O.normal_igen({**x, 'fejlagtig': {'t': ''}}) and not O.normal_igen({**x, 'ignoreret': {'t': ''}}) and not O.normal_igen({**x, 'beskeder': []})
    assert not O.normal_igen({**x, 'beskeder': [*x['beskeder'], {'titel': 'Normal igen'}]}), 'kun én gang pr. advarsel'
    h.meld('ov_y', nu + timedelta(days=2), alvor='fejl'); assert O.skal_sendes(x, nu + timedelta(days=2)), 'værre'
    for k in ('ignoreret', 'fejlagtig'):
        assert not O.skal_sendes({**x, k: {'t': '', 'tekst': ''}}, nu + timedelta(days=2)), k


def adskilt():
    """Overvågningen kan ikke styre noget: den henter ingen funktion, der gør noget, ud over send_besked – og intet i styringen kender den."""
    tekster = {f.name: f.read_text(encoding='utf-8') for f in KILDE.glob('*.py')}
    for f, s in tekster.items():
        if f not in ('overvaagning.py', 'kerne.py', 'config_flow.py'):
            assert not re.search(r'\b(overvaagning|afvigelser|maalere)\b(?!\.py)', re.sub(r'#.*|""".*?"""', '', s, flags=re.S)) or f in ('maalere.py', 'afvigelser.py', '__init__.py', 'ai_overvaagning.py', 'ai_tekst.py'), f
    assert sorted(set(re.findall(r'overvaagning\.(\w+)', tekster['kerne.py']))) == ['opret']
    s = tekster['overvaagning.py']
    for forbudt in ('async_call(', 'async_set(', 'async_fire', 'async_update_entry', 'ai_task'):
        assert forbudt not in s, forbudt
    egne = {(x.module, n.name) for x in ast.walk(ast.parse(s)) if isinstance(x, ast.ImportFrom) and x.level for n in x.names}
    assert egne == {(None, 'afvigelser'), (None, 'maalere'), (None, 'opsaetning'), (None, 'selvtjek'), ('afvigelser', 'Fund'), ('afvigelser', 'Ladning'), ('afvigelser', 'Ramme'),
                    *(('const', n) for n in ('ADV', 'ALVOR', 'DOMAIN', 'DRIFTSFEJL', 'OBS', 'OVERVAAGNING_LAGER', 'TRIN')), *(('haendelser', n) for n in ('HISTORIK', 'OV', 'Historik', 'aktiv')),
                    *(('strompris', n) for n in ('Laeser', 'som_skabelon', 'tal')), ('tjenester', 'send_besked'), ('udloesere', 'efter_start')}, egne
    assert set(re.findall(r'selvtjek\.(\w+)', s)) == {'eget', 'perioder', 'egen_styring', 'EGET'}


async def alt():
    dt_util.set_default_time_zone(TA.TZ)
    O.dt_util = SimpleNamespace(now=lambda: UR.nu, utcnow=lambda: dt_util.as_utc(UR.nu), as_local=dt_util.as_local, start_of_local_day=dt_util.start_of_local_day, parse_datetime=dt_util.parse_datetime)
    UR.nu = dt_util.start_of_local_day(date(2030, 5, 1))
    adskilt()
    beskederne()
    for f in (motoren, maalingen_forsvinder, dagene, fejltekster):
        await f()
        print('OK:', f.__name__, flush=True)

asyncio.run(alt())
print('OK')
