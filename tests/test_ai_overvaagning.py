"""1.1.11: den valgfri AI inde i Home Assistant (ai_overvaagning.py): hvornår der spørges, tælleren, pausen efter fejl, at kun det, Wattlas kan regne efter, når historikken –
og at AI'en intet kan styre."""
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
import test_ai_kontrol as TK  # noqa: E402
from homeassistant.core import SupportsResponse  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import OPSAETNING, ai_overvaagning as I, ai_tekst, haendelser as H, overvaagning as O  # noqa: E402
from custom_components.wattlas.const import AI_LAGER  # noqa: E402

KILDE = REPO / 'custom_components/wattlas'
UR = SimpleNamespace(nu=None)
TZ = TA.TZ
VALG = {**I.STANDARD, 'tit': 'daglig'}


# --- hvornår ---
def aaret():
    """Et helt år, set efter hvert 10. minut: det rigtige antal, aldrig to for tæt, også over sommertid og med en genstart efter hver analyse."""
    for tit, antal in (('fra', 0), ('manuel', 0), ('ugentlig', 52), ('daglig', 365), ('to_daglige', 730)):
        for spred in (0, 93, 179):
            d, n, sidst = {'tid': datetime(2030, 1, 1, tzinfo=TZ).isoformat()}, 0, None
            t = dt_util.as_utc(datetime(2030, 1, 1, tzinfo=TZ))
            while t < datetime(2031, 1, 1, tzinfo=TZ):
                nu = t.astimezone(TZ)
                if I.skal(d, {**VALG, 'tit': tit}, nu, set(), spred):
                    d = json.loads(json.dumps({**d, 'tid': nu.isoformat()}))  # (alt, den skal huske, er i filen)
                    n += 1
                    assert sidst is None or nu - sidst > timedelta(hours=10), (tit, sidst, nu)
                    assert 9 <= nu.hour <= 12 or tit == 'to_daglige' and (nu.hour >= 21 or nu.hour == 0), nu
                    sidst = nu
                t += timedelta(minutes=10)
            assert abs(n - antal) <= 1, (tit, spred, n)
    d = {'tid': datetime(2030, 3, 1, 9, tzinfo=TZ).isoformat()}
    nu = datetime(2030, 3, 22, 14, tzinfo=TZ)
    assert I.skal(d, VALG, nu, set(), 0) == 'planlagt'
    d['tid'] = nu.isoformat()
    assert I.skal(d, VALG, nu + timedelta(minutes=10), set(), 0) == '', 'tre uger slukket: én analyse, ikke 21'
    # næste tid passer med det, der sker, og en pause skubber den
    nu = datetime(2030, 5, 6, 8, tzinfo=TZ)
    assert I.naeste_tid('daglig', nu, 93) == datetime(2030, 5, 6, 10, 33, tzinfo=TZ) and I.naeste_tid('manuel', nu, 93) is None
    assert I.naeste_tid('to_daglige', nu, 179) == datetime(2030, 5, 6, 11, 59, tzinfo=TZ) and I.naeste_tid('ugentlig', nu, 93) == datetime(2030, 5, 8, 10, 33, tzinfo=TZ)
    assert I.naeste_tid('daglig', nu, 93, nu + timedelta(hours=11)) == datetime(2030, 5, 7, 10, 33, tzinfo=TZ)


def ekstra():
    """Den ekstra analyse: kun når den er slået til, kun ved en ny væsentlig afvigelse, og højst så mange, du har valgt."""
    nu = datetime(2030, 5, 6, 14, tzinfo=TZ)
    d, ny = {'tid': nu.isoformat(), 'set': []}, {'a:advarsel'}
    for tit in ('manuel', 'daglig'):
        assert I.skal(d, {**VALG, 'tit': tit}, nu, ny, 0) == ''
    v = {**VALG, 'ekstra': True, 'maks': 2}
    assert I.skal(d, v, nu, set(), 0) == '' and I.skal(d, v, nu, ny, 0) == 'ekstra'
    assert I.skal(d, {**v, 'tit': 'fra'}, nu, ny, 0) == '' and I.skal(d, {**v, 'tit': 'manuel'}, nu, ny, 0) == 'ekstra'
    assert I.skal({**d, 'set': ['a:advarsel']}, v, nu, ny, 0) == '' and I.skal({**d, 'set': ['a:advarsel']}, v, nu, {'a:fejl'}, 0) == 'ekstra', 'blevet værre'
    assert I.skal({**d, 'tidligst': (nu + timedelta(hours=1)).isoformat()}, v, nu, ny, 0) == '', 'heller ingen ekstra i pausen efter en fejl'
    for n in (1, 2):
        I.taeller(d, nu, 'ekstra')
        assert d['ekstra'] == ['2030-05-06', n] and d['kald'] == {'2030-05-06': n}
        assert I.skal(d, v, nu, {'b:fejl'}, 0) == ('ekstra' if n < 2 else '')
    assert I.skal(d, v, nu + timedelta(hours=11), {'b:fejl'}, 0) == 'ekstra', 'i morgen igen'
    I.taeller(d, nu, 'tryk')
    I.taeller(d, nu, 'planlagt')
    assert d['kald'] == {'2030-05-06': 4} and d['ekstra'][1] == 2
    I.taeller(d, datetime(2030, 6, 1, 9, tzinfo=TZ), 'planlagt')
    assert d['kald'] == {'2030-06-01': 1}, 'en ny måned'


# --- i Home Assistant ---
SENTINEL = 'HEMMELIG-NOTE'
INGEN = {'maaling_1': 'ingen'}


class Falsk:
    def __init__(self, X):
        self.X, self.kald = X, []

    async def hent(self, _hass, ent, fra, til=None):
        self.kald.append(fra)
        return {e: [{'start': float(t), 'mean': v[0], 'min': v[1], 'max': v[2]} for t, v in self.X.get(e[7:], {}).items() if fra.timestamp() <= t <= UR.nu.timestamp()] for e in ent}


def god(p, navn, **k):
    """Det svar, en AI ville give på påstanden p."""
    f = date.fromisoformat(p.dage[0])
    return {'gennemgang': 'x', 'maaling_1': navn[p.rolle], 'mod_1': ai_tekst.UDEN, 'retning_1': p.retning, 'fra_kl_1': p.fra_kl, 'til_kl_1': p.til_kl, 'fra_dag_1': f'{f.day}/{f.month}',
            'forklaring_1': ai_tekst.AARSAGER[0], 'maaling_2': 'ingen', **k}


async def op(X, ai='ai_task.min', **valg):
    hass = await ny_hass()
    F = Falsk(X)
    I.maalere = SimpleNamespace(hent=F.hent)
    hass.data[OPSAETNING] = {'kanal': 'deye', **({'ai': {**I.STANDARD, **valg}} if valg else {})}
    sendt, spurgt, svar, alle = [], [], [INGEN], []

    async def spoerg(call):
        spurgt.append(dict(call.data))
        if callable(svar[0]):
            return {'data': await svar[0]()}
        if isinstance(svar[0], Exception):
            raise svar[0]
        return {'conversation_id': 'x', 'data': svar[0]}
    hass.services.async_register('ai_task', 'generate_data', spoerg, supports_response=SupportsResponse.ONLY)
    hass.bus.async_listen('call_service', lambda e: alle.append((e.data['domain'], e.data['service'])))
    if ai is not None:
        hass.states.async_set(I.AI, ai)
    hass.states.async_set('ai_task.min', 'unknown', {'friendly_name': 'Min AI'})
    hass.states.async_set('switch.emhass_ui_recovery', 'on')

    async def send(_h, titel, tekst, tag):
        sendt.append((str(titel), str(tekst), tag))
    O.send_besked = send
    hist = hass.data[H.HISTORIK] = SimpleNamespace(h=H.Historik(), n=0)
    hist.aendret = lambda: setattr(hist, 'n', hist.n + 1)
    v = hass.data[O.VAGT] = O.Vagt(hass, None, {'dage': {}, 'roller': {r: f'sensor.{r}' for r in X}})
    af = await I.opret(hass)
    return SimpleNamespace(hass=hass, F=F, a=hass.data[I.AI_VAGT], v=v, o=hist.h, sendt=sendt, spurgt=spurgt, svar=svar, alle=alle, af=af)


def stil(dag, time, minut=0):
    UR.nu = dt_util.start_of_local_day(TA.FRA + timedelta(days=dag)).replace(hour=time, minute=minut)


async def luk(x):
    x.af()
    await x.hass.async_stop(force=True)

P_ = TK.Paastand('l2_v', 17, 21, 'højere', TK.dage(44, 46))


def anlaegget(til=200):
    """Fase 2 er 12 V højere hver aften fra dag 44 (15/10). Uden udetemperatur kan alle dage sammenlignes."""
    X = TA.anlaeg('uden_sol', sidste=110, fejl=TK.jaevnt)[0]
    del X['ude']
    return TK.aendr(X, 'l2_v', 44, min(til, 109), (17, 21), lambda x: x + 12)


async def hele_vejen():
    """Planlagt analyse: AI'en peger, Wattlas regner efter, én besked, dagene efter regnes uden at spørge, og den bliver overstået."""
    X = TK.aendr(anlaegget(60), 'l2_v', 55, 55, (17, 21), lambda x: x - 12)  # (én dag midt i er den væk: så begynder de to normale dage forfra)
    x = await op(X, tit='daglig')
    a, navn = x.a, ai_tekst.navne(X)
    x.svar[0] = god(P_, navn, maaling_2='Fase 1, spænding', mod_2=ai_tekst.UDEN, retning_2='lavere', fra_kl_2=0, til_kl_2=6, fra_dag_2='15/10', forklaring_2='Opdigtet.')
    a.d['tid'] = dt_util.start_of_local_day(TA.FRA + timedelta(days=47)).isoformat()
    stil(47, 8)
    await a.se_efter()
    assert not x.spurgt, 'ikke før tiden'
    stil(47, 13)
    await a.se_efter()
    await x.hass.async_block_till_done()
    assert len(x.spurgt) == 1 and set(x.spurgt[0]) == {'entity_id', 'task_name', 'instructions', 'structure'} and x.spurgt[0]['entity_id'] == 'ai_task.min', 'ingen værktøjer'
    t = x.spurgt[0]['instructions']
    assert 'Fase 2, spænding er højere kl. 17-21 siden 15/10' in t and '17/10: ' in t and '18/10: ' not in t and 'sensor.' not in t, 'Wattlas\' egen liste er med, og dagen i dag er ikke'
    h = x.o.nyeste('ai_l2_v')
    assert H.aktiv(h) and h['alvor'] == 'advarsel' and h['kilde'] == 'ai' and h['bekraeftet'] and h['titel'] == 'Fase 2, spænding er højere end før kl. 17-21', h
    assert date.fromisoformat(h['perioder'][0][0][:10]) in (date(2030, 10, 14), date(2030, 10, 15)), h['perioder']
    assert h['ai'] == {'tekst': ai_tekst.AARSAGER[0], 'ai': 'ai_task.min', 't': a.d['sidst']['t']} and 'Opdigtet' not in json.dumps([x.o.liste, a.d]), h
    assert h['grundlag'].startswith('Fase 2, spænding er højere kl. 17-21 siden 15/10: 24') and h['enhed'] == 'Fase 2' and h['omraade'] == 'Elnet', h
    assert [len(x.o.liste), a.d['sidst']['forkastet'], len(a.d['sidst']['fund'])] == [1, 1, 1], 'den opdigtede er smidt væk'
    assert len(x.sendt) == 1 and x.sendt[0][0] == 'Kontrollér: Fase 2, spænding er højere end før kl. 17-21' and x.sendt[0][2] == 'wattlas_ai_l2_v'
    assert 'har ikke ændret noget' in x.sendt[0][1] and ai_tekst.AARSAGER[0] not in x.sendt[0][1], 'AI\'ens gæt sendes ikke til telefonen'
    assert set(x.alle) == {('ai_task', 'generate_data')}, x.alle
    # resten af dagen: intet. Næste dag: igen (nye tal) – den er allerede meldt, så den kommer ikke to gange
    for kl in (14, 20, 23):
        stil(47, kl)
        await a.se_efter()
    assert len(x.spurgt) == 1
    stil(48, 13)
    x.svar[0] = god(P_, navn, retning_1='lavere')  # (det er meldt: selv en skæv påstand om det er ikke noget, målingerne modsiger)
    await a.se_efter()
    assert a.d['sidst']['forkastet'] == 0 and not a.d['sidst']['fejl'], a.d['sidst']
    assert len(x.spurgt) == 2 and len(x.o.liste) == 1 and len(x.sendt) == 1 and not a.d['sidst']['fund'] and 'Fase 2, spænding er højere end før kl. 17-21 (siden 15/10)' in x.spurgt[1]['instructions'].split('allerede meldt')[1]
    assert 'forklaring' in x.spurgt[1]['structure'] and 'forklaring' not in x.spurgt[0]['structure']
    # genstart: alt står i filen. Der spørges ikke, når AI'en er slået fra, men Wattlas regner videre på fundet
    x.af()
    x.af = await I.opret(x.hass)
    b = x.hass.data[I.AI_VAGT]
    assert b is not a and b.d == json.loads(json.dumps(a.d)) and list(b.d['aabne']) == ['ai_l2_v']
    x.hass.states.async_set(I.AI, '')
    n = len(x.F.kald)
    stil(49, 7)
    await b.se_efter()
    assert len(x.F.kald) == n, 'først kl. 8'
    for dag in range(49, 62):
        if dag == 57:  # (afviger stadig, men dommen er ikke til en hændelse: det er heller ikke en normal dag)
            b._doem = lambda *_a, **_k: TK.Dom(None, 'x')
        stil(dag, 9)
        await b.se_efter()
        await b.se_efter()
        assert H.aktiv(h) and h['alvor'] == 'advarsel', dag
    assert len(x.F.kald) == n + 13 and len(x.spurgt) == 2 and len(x.sendt) == 1 and b.d['aabne']['ai_l2_v']['fra'] == '2030-10-15', 'én gang om dagen, med den samme begyndelse'
    assert x.F.kald[-1].date() == date(2030, 10, 15) - timedelta(days=I.HENT_DAGE), 'det normale fra før den begyndte'
    stil(62, 9)
    await b.se_efter()
    assert H.aktiv(h) and b.d['aabne']['ai_l2_v']['ok'] <= 1, 'én dag uden er ikke nok'
    for dag in (63, 64, 65):
        stil(dag, 9)
        await b.se_efter()
    assert not H.aktiv(h) and not b.d['aabne'] and len(x.sendt) == 2 and x.sendt[1][0].startswith('Normal igen: Fase 2') and len(x.spurgt) == 2, (h['perioder'], x.sendt)
    n = len(x.F.kald)
    stil(66, 9)
    await b.se_efter()
    assert len(x.F.kald) == n, 'intet åbent: intet at hente'
    # slet: filen er væk, og hverken den gamle eller den levende skriver den igen
    fil = pathlib.Path(x.hass.config.config_dir) / '.storage' / AI_LAGER
    assert fil.exists()
    await I.fjern(x.hass)
    assert not fil.exists() and not b.d['kald']
    x.hass.data.pop(OPSAETNING)
    await b.gem()
    await x.hass.async_block_till_done()
    assert not fil.exists()
    await luk(x)


async def valgene():
    """Fra er fra; den, der allerede har valgt en AI, lander på knappen; og kun en ai_task kan spørges."""
    X = anlaegget()
    for ai, valg, tryk, selv in ((None, {'tit': 'daglig'}, 0, 0), ('', {'tit': 'daglig'}, 0, 0), ('light.stue', {'tit': 'daglig'}, 0, 0), ('ai_task.min', {'tit': 'fra', 'ekstra': True}, 0, 0),
                                 ('ai_task.min', {'tit': 'vrøvl'}, 0, 0), ('ai_task.min', {}, 1, 0), ('ai_task.min', {'tit': 'manuel'}, 1, 0), ('ai_task.min', {'tit': 'to_daglige'}, 1, 1)):
        stil(47, 8)
        x = await op(X, ai, **valg)
        s = await x.a.side(False)
        assert s['til'] is bool(tryk) and bool(s['naeste']) is bool(selv), (ai, valg, s)
        stil(48, 14)
        await x.a.se_efter()
        assert len(x.spurgt) == selv, (ai, valg)
        await x.hass.services.async_call('wattlas', 'spoerg_ai', {}, blocking=True)
        assert len(x.spurgt) == selv + tryk, (ai, valg)
        await luk(x)


async def ekstra_i_drift():
    """En ny advarsel fra Wattlas' egne regler giver én ekstra analyse. Den samme giver ikke to, og AI'ens egne fund, ignorerede og observationer ingen."""
    stil(47, 14)
    x = await op(anlaegget(), tit='manuel', ekstra=True, maks=1)
    a, o = x.a, x.o
    await a.se_efter()
    assert not x.spurgt
    for k, f in (('ov_vp_x', {'alvor': 'observation'}), ('ai_vp', {'alvor': 'advarsel', 'kilde': 'ai'}), ('planfejl', {'alvor': 'fejl', 'niveau': 'A'}), ('ov_b', {'alvor': 'advarsel', 'ignoreret': {'t': '', 'tekst': ''}}),
                 ('ov_c', {'alvor': 'advarsel', 'fejlagtig': {'t': '', 'tekst': ''}})):
        o.meld(k, UR.nu, **{'niveau': 'B', 'titel': k, **f})
    await a.se_efter()
    assert not x.spurgt
    h = o.meld('ov_varmepumpe', UR.nu, niveau='B', alvor='advarsel', titel=SENTINEL, enhed=SENTINEL, kendt=SENTINEL, grundlag=SENTINEL)
    await a.se_efter()
    await a.se_efter()
    stil(47, 20)
    await a.se_efter()
    assert len(x.spurgt) == 1 and a.d['sidst']['art'] == 'ekstra' and SENTINEL not in json.dumps(x.spurgt, default=str) and 'Varmepumpens forbrug (siden 18/10)' in x.spurgt[0]['instructions'], x.spurgt
    o.meld('ov_grundforbrug', UR.nu, niveau='B', alvor='advarsel', titel='Ny')
    await a.se_efter()
    assert len(x.spurgt) == 1, 'højst én i døgnet'
    stil(48, 1)
    x.svar[0] = RuntimeError('429')
    await a.se_efter()
    ny = o.nyeste('ov_grundforbrug')['id'] + ':advarsel'
    assert len(x.spurgt) == 2 and a.d['set'] == [h['id'] + ':advarsel'], 'AI\'en svarede ikke: den nye afvigelse er ikke set på'
    x.svar[0] = INGEN
    stil(49, 2)
    await a.se_efter()
    assert len(x.spurgt) == 3 and a.d['sidst']['art'] == 'ekstra' and set(a.d['set']) == {h['id'] + ':advarsel', ny}, (a.d['set'], a.d['sidst'])
    # hændelser, der er slettet efter et år, bliver ikke stående i filen
    o.liste.remove(h)
    stil(50, 3)
    await a.spoerg('tryk')
    assert a.d['set'] == [ny]
    await luk(x)


async def fejl_og_pause():
    """Fejler den, skriver siden det, og der går længere og længere tid – højst en uge. Ingen besked. Knappen virker stadig."""
    stil(47, 8)
    x = await op(anlaegget(), tit='to_daglige')
    a, hass, spurgt, svar = x.a, x.hass, x.spurgt, x.svar
    svar[0] = RuntimeError('429 kvote')
    stil(47, 9)
    tider, ur = [], UR.nu
    for _ in range(24 * 40):
        UR.nu, n = ur, len(spurgt)
        await a.se_efter()
        if len(spurgt) > n:
            tider.append(ur)
        ur += timedelta(hours=1)
    gab = [(b - c).total_seconds() / 3600 for c, b in zip(tider, tider[1:])]
    assert gab == [12, 24, 48, 96, 168, 168, 168, 168][:len(gab)] and len(gab) >= 6 and not x.sendt, gab
    s = await a.side(False)
    assert s['fejl'] == len(tider) and s['sidst']['fejl'] == "AI'en svarede ikke brugbart." and s['i_dag'] <= 1 and s['naeste'], s
    assert '429' not in json.dumps(s), 'udbyderens fejltekst står kun i loggen'
    n, svar[0] = len(spurgt), INGEN
    await hass.services.async_call('wattlas', 'spoerg_ai', {}, blocking=True)
    assert len(spurgt) == n + 1 and a.d['fejl'] == 0 and a.d['tidligst'] is None and a.d['sidst']['fejl'] == ''
    for skidt in ('tekst', None, {}, {'undren': 'x'}, []):
        svar[0] = skidt
        await a.spoerg('tryk')
        assert a.d['sidst']['fejl'] and not x.o.liste, skidt
    # nye valg i Konfigurer: pausen hørte til det gamle valg, og en tid, der er gået, gælder ikke
    assert a.d['tidligst']
    I.forfra(hass)
    await hass.async_block_till_done()
    assert a.d['tidligst'] is None and a.d['fejl'] == 0 and I.skal(a.d, a.valg, UR.nu, set(), 0) == ''
    # AI'en findes ikke (slettet i Home Assistant): der spørges ikke, og der tælles ikke
    n, k = len(spurgt), dict(a.d['kald'])
    hass.states.async_remove('ai_task.min')
    await a.spoerg('tryk')
    assert len(spurgt) == n and a.d['kald'] == k and a.d['sidst']['fejl']
    # den svarer aldrig: den bliver sluppet
    hass.states.async_set('ai_task.min', 'unknown')
    gl, I.VENT_S = I.VENT_S, .05
    svar[0] = lambda: asyncio.sleep(3, INGEN)
    await a.spoerg('tryk')
    I.VENT_S = gl
    assert a.d['sidst']['fejl'] and not hass.data[I.KOERER]
    await luk(x)


async def vagterne():
    """Tælleren gemmes før kaldet, kun én ad gangen, ingen nye tal = intet kald, og en fil, der ikke kan læses, giver kun knappen."""
    X = anlaegget()
    stil(47, 8)
    x = await op(X, tit='daglig')
    a, hass, spurgt, svar = x.a, x.hass, x.spurgt, x.svar
    fil, set_ = pathlib.Path(hass.config.config_dir) / '.storage' / AI_LAGER, []

    async def kig():
        set_.append(json.loads(fil.read_text(encoding='utf-8'))['data'])
        await a.spoerg('tryk')
        await a.se_efter()  # (imens: knappen og uret)
        s = await a.side(False)
        assert s['i_gang'] and s['sidst']['fejl'] == 'Venter på svar.'
        return INGEN
    svar[0] = kig
    stil(47, 13)
    await a.se_efter()
    assert len(spurgt) == 1 and set_[0]['kald'] == {'2030-10-18': 1} and set_[0]['tid'] == UR.nu.isoformat(), set_
    assert set_[0]['sidst']['fejl'] == I.AFBRUDT and set_[0]['sidst']['spoerg'] == spurgt[0]['instructions'] and a.d['sidst']['fejl'] == '', 'afbrydes det af en genstart, står det sendte der stadig'
    # Home Assistant har ikke fået nye tal siden: den planlagte spørger ikke, knappen gør
    svar[0] = INGEN
    hele, x.F.X = X, {r: {t: y for t, y in z.items() if t < UR.nu.timestamp() - 7200} for r, z in X.items()}
    await a.spoerg('tryk')
    stil(48, 13)
    await a.se_efter()
    assert len(spurgt) == 2 and a.d['sidst']['art'] == 'tryk' and a.d['tid'] == UR.nu.isoformat()
    x.F.X = hele
    # overvågningen er ved at regne, en analyse kører, eller historikken mangler: intet
    for saet, tilbage in ((lambda: setattr(x.v, 'i_gang', True), lambda: setattr(x.v, 'i_gang', False)), (lambda: hass.data.update({I.KOERER: True}), lambda: hass.data.update({I.KOERER: False})),
                          (lambda: hass.data.update({H.HISTORIK: None}), lambda h=hass.data[H.HISTORIK]: hass.data.update({H.HISTORIK: h}))):
        a.d['tid'], a.d['aftryk'] = '2030-01-01T00:00:00+01:00', ''
        saet()
        await a.se_efter()
        assert len(spurgt) == 2
        tilbage()

    # fjernet, mens den svarer: intet skrives
    async def vaek():
        hass.data.pop(OPSAETNING)
        return god(P_, ai_tekst.navne(X))
    svar[0], gl = vaek, dict(hass.data[OPSAETNING])
    await a.spoerg('tryk')
    assert not x.o.liste and not x.sendt
    hass.data[OPSAETNING] = gl

    # slået fra, eller en anden AI valgt, mens den svarer (rigtigt eller med en fejl): svaret bruges ikke, og pausen efter fejl gælder ikke den nye
    async def skifter(fra, ud):
        hass.data[OPSAETNING] = {**gl, 'ai': {**gl['ai'], 'tit': 'fra'}} if fra else gl
        hass.states.async_set(I.AI, 'ai_task.min' if fra else 'ai_task.ny')
        if ud is None:
            raise RuntimeError('afbrudt')
        return ud
    for fra in (True, False):
        for ud in (god(P_, ai_tekst.navne(X)), None):
            svar[0], n, sidst = lambda fra=fra, ud=ud: skifter(fra, ud), len(spurgt), a.d.get('sidst')
            await a.spoerg('tryk')
            hass.data[OPSAETNING] = gl
            hass.states.async_set(I.AI, 'ai_task.min')
            assert len(spurgt) == n + 1 and not x.o.liste and not x.sendt and a.d['fejl'] == 0 and not a.d['tidligst'] and a.d['sidst'] == sidst, (fra, ud)
    svar[0] = INGEN
    # for få dage: der spørges ikke
    x.F.X, n = {r: {t: y for t, y in z.items() if t >= (UR.nu - timedelta(days=10)).timestamp()} for r, z in X.items()}, len(spurgt)
    await a.spoerg('tryk')
    assert len(spurgt) == n and '14 dage' in a.d['sidst']['fejl'] and '14 dage' in (await a.side(True))['tekst']

    # kan målingerne ikke hentes, når fejlen kun loggen – og der prøves ikke igen hvert 10. minut
    async def braender(*_a, **_k):
        raise RuntimeError('recorder')
    I.maalere.hent, a.d['tid'] = braender, '2030-01-01T00:00:00+01:00'
    await a.se_efter()
    assert len(spurgt) == n and not hass.data[I.KOERER] and I.skal(a.d, a.valg, UR.nu, set(), a.spred) == ''
    I.maalere.hent, x.F.X = x.F.hent, X
    x.af()
    # en fil fra en nyere version: den bliver stående, og uden en tæller spørges der kun på tryk
    nyere = json.dumps({'version': 9, 'minor_version': 1, 'key': AI_LAGER, 'data': {}})
    fil.write_text(nyere, encoding='utf-8')
    stil(48, 8)
    x.af = await I.opret(hass)
    b = hass.data[I.AI_VAGT]
    stil(50, 13)
    selv, rigtig = [], b.spoerg
    b.spoerg = lambda art: selv.append(art) or rigtig(art)
    await b.se_efter()
    b.spoerg = rigtig
    s = await b.side(False)
    assert not selv, 'uden en tæller forsøges der heller ikke'
    assert b.lager is None and len(spurgt) == n and s['gemmes'] is False and s['naeste'] is None
    await b.spoerg('tryk')
    assert len(spurgt) == n + 1 and fil.read_text(encoding='utf-8') == nyere
    for skidt in (None, [], 'x', {'aabne': [], 'kald': 5, 'set': None, 'fejl': 'x', 'tid': 'i går'}, {'tid': 5}):
        y = I.AiVagt(hass, None, skidt)
        assert (y.d['aabne'], y.d['kald'], y.d['set'], y.d['fejl']) == ({}, {}, [], 0) and I.skal(y.d, y.valg, UR.nu, set(), 0) == '', skidt
    await luk(x)


async def fundene():
    """Det, der ikke kan regnes efter, er information. Samtidig med en ændring: en observation uden besked. Ignoreret, fejlagtig, med vilje, og Wattlas' egen regel går forud."""
    X = anlaegget()
    x = await op(X, tit='manuel')
    a, o, sendt, spurgt = x.a, x.o, x.sendt, x.spurgt
    x.svar[0] = god(P_, ai_tekst.navne(X))
    stil(47, 14)

    async def morgen(*dage):
        for d in dage:
            stil(d, 9)
            await a.se_efter()
    # kan ikke regnes efter (for få lignende dage): information, én gang om måneden, aldrig en besked
    x.F.X = {**X, 'l2_v': {t: y for t, y in X['l2_v'].items() if t >= dt_util.start_of_local_day(TA.FRA + timedelta(days=41)).timestamp()}}
    for minut in (0, 1, 2):
        stil(47, 14, minut)
        await a.spoerg('tryk')
    assert [(h['alvor'], h['bekraeftet'], H.aktiv(h)) for h in o.liste] == [('information', False, False)] and 'kan ikke regne det efter' in o.liste[0]['grundlag'] and not sendt and not a.d['aabne'], o.liste
    x.F.X = X
    o.liste.clear()
    # lige efter en ny version: observation uden besked; nogle dage efter er den en advarsel, uden at AI'en er spurgt igen
    x.v.data['maerker'] = {'2030-10-16': ['en ny version af Wattlas (1.1.11)']}
    await a.spoerg('tryk')
    h, n = o.nyeste('ai_l2_v'), len(spurgt)
    assert h['alvor'] == 'observation' and not h['bekraeftet'] and not sendt and 'samtidig med en ny version' in h['grundlag'], h
    assert 'Wattlas (1.1.11)' in spurgt[-1]['instructions'].split('Ændringer, der er kendt')[1]
    await morgen(48)
    assert h['alvor'] == 'observation'
    await morgen(49)
    assert h['alvor'] == 'advarsel' and h['bekraeftet'] and 'Samtidig kom der en ny version' in h['grundlag'] and len(sendt) == 1 and len(spurgt) == n, (h, sendt)
    # ignoreret: ingen besked. Klart værre: den kommer frem igen
    o.valg(h['id'], 'ignorer', SENTINEL, UR.nu)
    h['beskeder'].clear()
    await morgen(50)
    assert h['ignoreret'] and len(sendt) == 1
    x.F.X = TK.aendr(X, 'l2_v', 46, 109, (17, 21), lambda v: v + 40)
    await morgen(52)
    assert h['ignoreret'] is None and len(sendt) == 2, (h, sendt)
    await a.spoerg('tryk')
    assert SENTINEL not in json.dumps(spurgt, default=str)
    # en måling, der ikke kan regnes den dag, er ikke overstået
    x.F.X = {r: z for r, z in X.items() if r != 'l2_v'}
    await morgen(53, 54, 55, 56)
    assert H.aktiv(h)
    x.F.X = X
    # målingen er fravalgt eller fjernet: den lukkes uden "Normal igen"
    gemt, d_ = json.dumps(h), json.dumps(a.d)
    roller = x.v.data['roller']
    x.v.data['roller'] = {k: y for k, y in roller.items() if k != 'l2_v'}
    await morgen(57)
    assert h['afsluttet_af'] == 'maales_ikke' and not H.aktiv(h) and not a.d['aabne'] and len(sendt) == 2
    h.clear()
    h.update(json.loads(gemt))
    a.d, x.v.data['roller'] = json.loads(d_), roller
    # Wattlas' egen regel melder det samme: den går forud, AI'ens slutter uden "Normal igen", og den samme kan ikke komme igen
    e = o.meld('ov_fase2_skaev', UR.nu, niveau='B', alvor='advarsel', titel='Fase 2')
    await morgen(57)
    assert not H.aktiv(h) and not a.d['aabne'] and len(sendt) == 2
    x.svar[0] = god(P_, ai_tekst.navne(X), fra_dag_1='24/10')  # (kun de sidste 10 dage kan vælges; Wattlas finder selv begyndelsen)
    await a.spoerg('tryk')
    assert not H.aktiv(h) and a.d['sidst']['fund'] == [] and 'Fase 2: Afstand til de andre faser' in spurgt[-1]['instructions']
    o.liste.remove(e)
    # fejlagtig: afsluttet, og dagene tæller igen som normale
    o.liste.clear()
    await a.spoerg('tryk')
    h = o.nyeste('ai_l2_v')
    assert H.aktiv(h)
    o.valg(h['id'], 'fejlagtig', '', UR.nu)
    await morgen(58)
    assert not H.aktiv(h) and not a.d['aabne'] and a.ikke('l2_v') == set()
    # med vilje: sammenligningen begynder forfra dér
    o.liste.clear()
    await a.spoerg('tryk')
    h = o.nyeste('ai_l2_v')
    assert H.aktiv(h)
    o.valg(h['id'], 'med_vilje', 'Ny måler', UR.nu)
    T = await a.timer(UR.nu)
    assert min(T['l2_v']) >= dt_util.start_of_local_day(date.fromisoformat(h['siden'])).timestamp() > min(T['l1_v']) and max(T['l1_v']) <= UR.nu.timestamp() - 3600
    stil(59, 9)
    await a.spoerg('tryk')
    assert not H.aktiv(h) and not any(y['alvor'] == 'advarsel' and H.aktiv(y) for y in o.liste)
    # ferie, egen styring og overståede afvigelser i den samme måling tæller ikke som normale
    o.liste.clear()
    x.v.data['dage'] = {'2030-09-05': {'ferie': 1}, '2030-09-06': {'eget': 1}, '2030-09-07': {'hus': 1}}
    y = o.meld('ov_fase2_skaev', UR.nu, begyndte=UR.nu - timedelta(days=2), niveau='B', alvor='advarsel', titel='x')
    assert len(a.ikke('l2_v')) == 2, 'i gang: dagene er dem, der ses på, ikke det normale'
    o.afslut(y, UR.nu)
    assert len(a.ikke('l2_v')) == 5 and len(a.ikke('vp')) == 2
    await luk(x)


async def naboen():
    """Peges der på en streng alene, måles den mod naboen – og det siger titlen også."""
    X = TK.aendr(TA.anlaeg('fuldt', fejl=TK.jaevnt)[0], 's1_w', 44, 48, (11, 14), lambda v: v * .6)
    x = await op(X, tit='manuel')
    x.svar[0] = god(TK.Paastand('s1_w', 11, 14, 'lavere', TK.dage(44, 46)), ai_tekst.navne(X))
    stil(47, 14)
    await x.a.spoerg('tryk')
    h = x.o.nyeste('ai_s1_w')
    assert h['titel'] == x.a.d['sidst']['fund'][0]['titel'] == 'Streng 1, effekt er lavere end før kl. 11-14 i forhold til Streng 2, effekt', h
    await luk(x)


def samme():
    for k, r, ja in (('ai_vp', 'vp', 1), ('ov_varmepumpe', 'vp', 1), ('ov_varmepumpe', 'last', 0), ('ov_s1_vaek', 's1_w', 1), ('ov_s1_vaek', 's1_v', 1), ('ov_s1_vaek', 's2_w', 0), ('ov_s1_vaek', 's1x2_w', 0), ('ov_faser', 'l3_v', 1),
                     ('ov_fase3_skaev', 'l3_v', 1), ('ov_fase3_skaev', 'l1_v', 0), ('ov_batteri_slid', 'b1_w', 1), ('ov_bil_effekt', 'ude', 0), ('ov_x', 'bat_t', 0), ('planfejl', 'vp', 0), ('ov_inverter_tab', 'tab', 1), ('ov_sol_samlet', 'sol', 1)):
        assert I._samme({'noegle': k}, r) is bool(ja), (k, r)
    h, navn = {'perioder': [['2030-12-01T10:00:00+01:00', None]], 'titel': 'T', 'grundlag': 'G', 'omraade': 'O'}, {'s1_w': 'Streng 1, effekt'}
    for k, t in (('inv_sensor.hemmelig', 'Udstyret viser selv en fejltekst'), ('ov_s1_vaek', 'Streng 1: Leverer strøm'), ('ov_fase2_skaev', 'Fase 2: Afstand til de andre faser'), ('ov_varmepumpe', 'Varmepumpens forbrug'),
                 ('tjek_hul', 'T: G'), ('ai_vp', 'T'), ('ov_s9_ny', 'O: afviger fra det normale')):
        assert I.kendt({**h, 'noegle': k}, navn) == t + ' (siden 1/12)', (k, I.kendt({**h, 'noegle': k}, navn))


async def audit():
    """Fundet af auditten 17/12: deaktiveret, fuld disk, et ur, der stod frem, meget gamle fund og et grundlag, der modsagde advarslen."""
    import threading
    from homeassistant.util.file import WriteError
    X = anlaegget()
    stil(47, 8)
    x = await op(X, tit='daglig')
    a, hass, spurgt = x.a, x.hass, x.spurgt
    # deaktiveret i Home Assistant: urene lever til næste genstart, men der spørges ikke, heller ikke på knappen
    e = SimpleNamespace(data=hass.data[OPSAETNING], disabled_by='user', entry_id='x')
    hass.config_entries.async_entries = lambda *_a, **_k: [e]
    stil(47, 13)
    await a.se_efter()
    await a.spoerg('tryk')
    assert not spurgt and (await a.side(False))['til'] is False
    e.disabled_by = None
    # disken er fuld: Home Assistant skriver det kun i loggen. Der spørges ikke, for så ville hver genstart give et kald mere. Knappen virker
    skriv = a.lager._async_write_data

    async def fuld(_data):
        raise WriteError('disken er fuld')
    a.lager._async_write_data = fuld
    await a.se_efter()
    s = await a.side(False)
    assert not spurgt and s['i_dag'] == 0 and 'kunne ikke gemmes på disken' in s['sidst']['fejl'] and a.d['tidligst'], s
    await a.spoerg('tryk')
    assert len(spurgt) == 1
    a.lager._async_write_data = skriv
    # uret stod et år frem og blev rettet: der spørges igen fra næste dag
    for felt, dage in (('tid', 365), ('tidligst', 30)):
        a.forfra()
        a.d[felt] = (UR.nu + timedelta(days=dage)).isoformat()
        n, dag = len(spurgt), UR.nu
        for _ in range(3):
            UR.nu += timedelta(days=1)
            await a.se_efter()
        assert len(spurgt) == n + 2, felt  # (dagen, hvor det bliver opdaget, er sprunget over)
        UR.nu = dag
    a.forfra()
    a.d['tidligst'] = (UR.nu + timedelta(days=2)).isoformat()
    await a.se_efter()
    assert a.d['tidligst'], 'en rigtig pause efter en fejl bliver stående'
    # et fund, der har stået åbent længe, giver mange rækker: de vendes i en tråd, ikke i Home Assistants løkke
    traad, gl = [], I.tabel
    I.tabel = lambda *y: (traad.append(threading.current_thread()), gl(*y))[1]
    assert set(await a.timer(UR.nu)) == set(X) and traad and threading.main_thread() not in traad
    I.tabel = gl
    # er den en advarsel, bliver grundlaget stående, når en senere dag kun giver en observation. Og et fund uden `uret` (gemt af en tidlig udgave) regnes også
    x.svar[0] = god(P_, ai_tekst.navne(X))
    await a.spoerg('tryk')
    h = x.o.nyeste('ai_l2_v')
    assert h['alvor'] == 'advarsel' and a.d['aabne']['ai_l2_v'].pop('uret')
    foer = h['grundlag'], h['maalt']
    dom = TK.Dom('observation', 'Der skal mindst 3 til.', 230, 231, '2030-10-15', 2, .9)
    await a._meld(P_, dom, ai_tekst.navne(X), UR.nu, h['ai'])
    assert (h['grundlag'], h['maalt']) == foer and h['bekraeftet'] and datetime.fromisoformat(h['sidst']) == UR.nu, h
    a.d['aabne']['ai_l2_v'].pop('uret')
    stil(48, 9)
    await a.se_efter()
    assert a.d['aabne']['ai_l2_v']['ok'] == 0 and a.d['regnet'] == '2030-10-19' and h['grundlag'] != foer[0], (a.d['aabne'], h['grundlag'])
    await luk(x)


async def siden():
    stil(47, 14)
    x = await op(anlaegget(), tit='ugentlig', ekstra=True, maks=3, omfang='udvidet')
    k = lambda **y: x.hass.services.async_call('wattlas', 'ai_status', y, blocking=True, return_response=True)  # noqa: E731
    s = await k()
    json.dumps(s)
    assert s.pop('naeste') and s == {'til': True, 'tit': 'ugentlig', 'ekstra': True, 'maks': 3, 'omfang': 'udvidet', 'ai': 'Min AI', 'i_gang': False, 'sidst': None, 'fejl': 0, 'i_dag': 0, 'maaned': 0, 'gemmes': True}, s
    t = (await k(vis=True))['tekst']
    assert not x.spurgt and 'hver time' in t
    await x.a.spoerg('tryk')
    s = await k()
    assert x.spurgt[0]['instructions'] == t == s['sidst']['spoerg'] and s['i_dag'] == s['maaned'] == 1 and s['sidst']['fund'] == [], 'siden viser præcis det, der sendes'
    await luk(x)


def adskilt():
    """Kun ét sted spørger en AI, og det sted kan intet andet: ingen anden tjeneste, ingen tilstand, og intet i styringen kender det."""
    tekster = {f.name: f.read_text(encoding='utf-8') for f in KILDE.glob('*.py')}
    assert [f for f, s in tekster.items() if re.search(r'generate_data|llm_api', re.sub(r'"""[\s\S]*?"""', '', s))] == ['ai_overvaagning.py']
    s = tekster['ai_overvaagning.py']
    assert re.findall(r'async_call\("(\w+)", "(\w+)"', s) == [('ai_task', 'generate_data')] and s.count('async_call(') == 1
    for forbudt in ('async_set(', 'async_fire', 'async_update_entry', 'send_besked', 'set_value', 'turn_on', 'turn_off', 'tools', 'llm'):
        assert forbudt not in s, forbudt
    for f, x in tekster.items():
        for n in ast.walk(ast.parse(x)):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                navne = {a.name.rsplit('.', 1)[-1] for a in n.names} | {(getattr(n, 'module', '') or '').rsplit('.', 1)[-1]}
                assert not navne & {'ai_overvaagning', 'ai_kontrol', 'ai_tekst'} or f in ('ai_overvaagning.py', 'ai_tekst.py', 'kerne.py', 'config_flow.py'), f'{f} kender AI\'en'
        # navnet på den valgte AI, dens lager og dens fund nævnes ingen andre steder, og entry.data["ai"] læses kun her og i opsætningen
        assert not re.search(r'AI_ENTITET|AI_LAGER|wattlas_ai', x) or f in ('ai_overvaagning.py', 'const.py', 'config_flow.py', 'hjaelpere.py'), f
        assert not re.search(r'get\("ai"\)|\["ai"\]', x) or f in ('ai_overvaagning.py', 'config_flow.py'), f
    kald = lambda f: sorted(set(re.findall(r'(?<!import )\bai_overvaagning\.(?!py)(\w+)', tekster[f])))  # noqa: E731
    assert kald('kerne.py') == ['opret'] and 'for m in (haendelser, overvaagning, ai_overvaagning):' in tekster['kerne.py'] and kald('config_flow.py') == ['STANDARD', 'TIT', 'ai_tekst', 'forfra'], (kald('kerne.py'), kald('config_flow.py'))
    egne = {(x.module, n.name) for x in ast.walk(ast.parse(s)) if isinstance(x, ast.ImportFrom) and x.level for n in x.names}
    assert {m for m, _ in egne} == {None, 'ai_kontrol', 'const', 'haendelser', 'overvaagning', 'udloesere'} and {n for m, n in egne if m is None} == {'ai_kontrol', 'ai_tekst', 'maalere', 'opsaetning'}, egne
    assert re.search(r'for n in \(.*"ai"\)', tekster['__init__.py']), 'filen slettes også, når kernen er død'


async def alt():
    dt_util.set_default_time_zone(TZ)
    I.dt_util = O.dt_util = SimpleNamespace(now=lambda: UR.nu, utcnow=lambda: dt_util.as_utc(UR.nu), **{k: getattr(dt_util, k) for k in ('as_local', 'start_of_local_day', 'parse_datetime', 'utc_from_timestamp', 'as_timestamp', 'UTC')})
    UR.nu = datetime(2030, 5, 1, tzinfo=TZ)
    for f in (adskilt, samme, ekstra, aaret, hele_vejen, valgene, ekstra_i_drift, fejl_og_pause, vagterne, fundene, naboen, audit, siden):
        if sys.argv[1:] and f.__name__ not in sys.argv[1:]:
            continue
        x = f()
        if asyncio.iscoroutine(x):
            await x
        print('OK:', f.__name__, flush=True)

if __name__ == '__main__':
    asyncio.run(alt())
    print('OK')
