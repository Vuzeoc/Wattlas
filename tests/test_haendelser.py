# Historikken (1.1.11, haendelser.py): én varig liste over alt, Wattlas har sagt eller lagt mærke til. Her: alle veje, en besked kan komme ad, bliver til én
# hændelse; den slutter, når årsagen er væk (ikke når beskeden gør); den overlever genstart, opdatering og en ødelagt fil; en aktiv glemmes aldrig; og
# historikken kan hverken stoppe en besked eller nås fra styringen. Kør: python tests/test_haendelser.py
import ast, asyncio, json, pathlib, re, sys
from datetime import datetime, timedelta, timezone

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / 'tests'))
from tvillingtest import ny_hass  # noqa: E402
from homeassistant.components import persistent_notification as pn  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers import issue_registry as ir  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402
from custom_components.wattlas import OPSAETNING, haendelser as H, kontrol, sensor, statusbeskeder, tjenester  # noqa: E402

if sys.platform == 'win32':
    for m in ('fcntl', 'resource'):  # (tvillingtests stand-ins: Home Assistants fejllog slår modulernes fil op)
        sys.modules[m].__file__ = m
    from homeassistant.helpers import storage
    omdoeb = storage.os.rename
    storage.os.rename = lambda a, b: omdoeb(a, b[:2] + b[2:].replace(':', ''))  # (tidspunktet i navnet på en ødelagt fil har kolon)
NU = datetime(2030, 3, 10, 12, 0, tzinfo=timezone.utc)
KILDE = REPO / 'custom_components/wattlas'
t = lambda **k: NU + timedelta(**k)  # noqa: E731


def rent():
    """Reglerne på en liste – uden Home Assistant."""
    h = H.Historik()
    a = h.meld('x', t(), alvor=H.ADV, titel='A'); h.besked(a, t(), 'A', 'tekst')
    assert H.aktiv(a) and H.status(a) == 'aktiv' and len(a['perioder']) == 1
    assert h.meld('x', t(hours=1), alvor=H.INFO, titel='A') is a and a['alvor'] == H.ADV, 'alvoren falder ikke undervejs'
    a['laest'] = True
    h.meld('x', t(hours=2), alvor=H.ADV); assert a['laest']
    h.meld('x', t(hours=2), alvor=H.DRIFTSFEJL); assert not a['laest'] and a['alvor'] == H.DRIFTSFEJL, 'værre = ulæst igen'
    # samme tekst: tælles (ikke inden for 120 s – den er kommet ad to veje), en ny tekst: en ny linje
    h.besked(a, t(seconds=60), 'A', 'tekst'); assert 'n' not in a['beskeder'][0]
    h.besked(a, t(minutes=5), 'A', 'tekst'); h.besked(a, t(minutes=10), 'A', 'tekst')
    b = a['beskeder']; assert len(b) == 1 and b[0]['n'] == 3 and H._tid(b[0]['sidst']) == t(minutes=10) and H._tid(b[0]['t']) == t()
    for i in range(80):
        h.besked(a, t(hours=3 + i), 'A', f'tekst {i}')
    assert len(b) == H.MAKS_BESKEDER and b[0]['tekst'] == 'tekst' and b[-1]['tekst'] == 'tekst 79' and a['udeladt'] == 31
    # overstået, og tilbage: inden for 7 dage den samme, senere en ny
    h.afslut(a, t(days=5)); assert H.status(a) == 'overstaaet' and H._tid(a['perioder'][-1][1]) == t(days=5)
    h.afslut(a, t(days=6)); assert H._tid(a['perioder'][-1][1]) == t(days=5), 'sluttidspunktet flyttes ikke'
    a['laest'] = True
    assert h.meld('x', t(days=12)) is a and len(a['perioder']) == 2 and H.aktiv(a) and not a['laest']
    h.afslut(a, t(days=13))
    b = h.meld('x', t(days=20, minutes=1)); assert b is not a and len(h.liste) == 2 and h.nyeste('x') is b
    for i in range(250):
        h.afslut(b, t(days=21, hours=2 * i)); h.meld('x', t(days=21, hours=2 * i + 1))
    assert len(b['perioder']) == H.MAKS_PERIODER and H._tid(b['perioder'][0][0]) == t(days=20, minutes=1), 'første gang huskes'
    # en enkelt besked er overstået med det samme og lægges aldrig sammen
    c, e = h.meld('y', t(), engangs=True), h.meld('y', t(minutes=5), engangs=True)
    assert c is not e and H.status(c) == 'overstaaet'
    # alderen: en aktiv glemmes aldrig, en overstået gemmes mindst 12 måneder – også når indstillingen er 0
    h = H.Historik(); a, b = h.meld('aktiv', t()), h.meld('slut', t())
    h.afslut(b, t(days=1))
    h.ryd(t(days=360), 0); assert len(h.liste) == 2
    h.ryd(t(days=395), 24); assert len(h.liste) == 2
    h.ryd(t(days=395), 12); assert h.liste == [a], 'kun den overståede'
    h.ryd(t(days=3650), 12); assert h.liste == [a] and H.aktiv(a)

    # brugerens valg
    a['niveau'] = 'A'
    for id_, handling, fejl in ((a['id'], 'ignorer', 'ikke ignoreres'), ('findes ikke', 'laest', 'findes ikke')):
        try:
            h.valg(id_, handling, '', t())
        except ValueError as x:
            assert fejl in str(x)
        else:
            raise AssertionError(handling)
    h.valg(a['id'], 'fejlagtig', '  ' + 'g' * 900, t()); assert len(a['fejlagtig']['tekst']) <= H.MAKS_NOTE and H.status(a) == 'aktiv', 'niveau A står stadig som aktiv'
    h.valg(a['id'], 'fejlagtig_ikke', '', t()); assert a['fejlagtig'] is None
    a['niveau'] = 'B'
    h.valg(a['id'], 'ignorer', 'ved det', t()); assert H.status(a) == 'ignoreret' and a['ignoreret']['tekst'] == 'ved det'
    h.valg(a['id'], 'ignorer_ikke', '', t()); assert H.status(a) == 'aktiv'
    h.valg(a['id'], 'fejlagtig', '', t()); assert H.status(a) == 'ignoreret'
    h.valg(a['id'], 'fejlagtig_ikke', '', t()); assert H.status(a) == 'aktiv'
    h.valg(a['id'], 'aarsag', 'Sikringen', t()); assert a['kendt'] == 'Sikringen'
    h.valg(a['id'], 'laest', '', t()); assert a['laest']
    h.valg(a['id'], 'ulaest', '', t()); assert not a['laest']
    h.valg('', 'alle_laest', '', t()); assert a['laest']
    # overvågningen opdager først noget, når det har stået på lidt: begyndelsen må ligge før nu, men aldrig før den forrige periode sluttede – og aldrig i fremtiden
    o = H.Historik(); x = o.meld('ov_s1_ydelse', t(days=5), begyndte=t(days=2), alvor=H.ADV, niveau='B', titel='S'); assert H._tid(x['perioder'][0][0]) == t(days=2)
    o.afslut(x, t(days=6)); assert o.meld('ov_s1_ydelse', t(days=8), begyndte=t(days=3)) is x and H._tid(x['perioder'][1][0]) == t(days=6)
    assert H._tid(o.meld('ov_q', t(days=8), begyndte=t(days=9))['perioder'][0][0]) == t(days=8)
    x['maalt'] = {'forventet': 10.0, 'maalt': 7.0, 'norm': None}; o.valg(x['id'], 'ignorer', '', t(days=8)); assert x['ignoreret']['foer'] == x['maalt'], 'så den kan komme igen, hvis den bliver klart værre'
    try:
        o.valg(x['id'], 'med_vilje', '', t(days=9)); raise AssertionError('uden et normalt er der intet at flytte (fx netspændingen)')
    except ValueError:
        assert H.aktiv(x) and not x.get('siden')
    x['maalt']['norm'] = 10.0
    o.valg(x['id'], 'med_vilje', ' Ny skygge ', t(days=9)); assert not H.aktiv(x) and x['afsluttet_af'] == 'dig' and x['siden'] == x['perioder'][-1][0][:10] and x['kendt'] == 'Ny skygge' and x['laest']
    assert o.meld('ov_s1_ydelse', t(days=10)) is not x, 'det nye er det normale nu: kommer der mere, er det en ny hændelse, og dens dage er ikke normale'
    y = o.meld('emhass_x', t()); y['niveau'] = 'B'
    try:
        o.valg(y['id'], 'med_vilje', '', t())
    except ValueError:
        assert H.aktiv(y) and not y.get('siden')
    else:
        raise AssertionError('med_vilje gælder kun en afvigelse fra det normale')
    # filen: gem → læs er ens, også gennem JSON; nye felter i en senere version får en standard; noget uventet opdages
    gemt = json.loads(json.dumps({'liste': h.liste})); g = H.Historik(gemt)
    assert g.hel and g.liste == h.liste and H.Historik(None).hel
    gl = {k: v for k, v in gemt['liste'][0].items() if k not in ('udeladt', 'ai', 'afsluttet_af')}
    assert H.Historik({'liste': [gl]}).hel and H.Historik({'liste': [gl]}).liste[0]['udeladt'] == 0
    for skidt in ([], 'x', {}, {'liste': 'x'}, {'liste': [gl, 5]}, {'liste': [gl, {**gl, 'perioder': []}]}, {'liste': [{**gl, 'perioder': [['i går', None]]}, gl]},
                  {'liste': [gl, {**gl, 'beskeder': [{'t': 'x'}]}]}, {'liste': [gl, {**gl, 'alvor': 'katastrofe'}]}, {'liste': [gl, {**gl, 'titel': 5}]}):
        x = H.Historik(skidt); assert not x.hel and len(x.liste) == (1 if isinstance(skidt, dict) and isinstance(skidt.get('liste'), list) else 0), skidt
    a, b = H._ny(), H._ny(); a['beskeder'].append(1); assert b['beskeder'] == [] and H.TOM['beskeder'] == [], 'ingen delte lister'


def adskilt():
    """Intet i styringen kender historikken, og hver besked i koden står i listen her."""
    maa = {'haendelser.py', 'kerne.py', 'sensor.py', 'overvaagning.py', 'ai_overvaagning.py'}  # (kernen sætter den op og fjerner den; sensoren viser antallet; overvågningen og den valgfri AI skriver deres fund i den)
    tekster = {f.name: f.read_text(encoding='utf-8') for f in KILDE.glob('*.py')}
    for f, s in tekster.items():
        navne = set()
        for x in ast.walk(ast.parse(s)):
            if isinstance(x, (ast.Import, ast.ImportFrom)):
                navne |= {n.name.rsplit('.', 1)[-1] for n in x.names} | {(getattr(x, 'module', '') or '').rsplit('.', 1)[-1]}
        assert f in maa or ('haendelser' not in navne and 'haendelser_historik' not in s and 'sensor.wattlas_haendelser' not in s), f'{f} læser historikken'
    assert sorted(set(re.findall(r'haendelser\.(\w+)', tekster['kerne.py']))) == ['opret']
    # historikken kalder ingen tjeneste, sætter ingen tilstand og henter kun navne og opslag fra resten – ingen funktion, der gør noget
    for forbudt in ('async_call(', 'async_set(', 'async_fire_internal'):
        assert forbudt not in tekster['haendelser.py'], forbudt
    egne = {(x.module, n.name) for x in ast.walk(ast.parse(tekster['haendelser.py'])) if isinstance(x, ast.ImportFrom) and x.level for n in x.names}
    assert egne == {(None, 'opsaetning'), ('anlaegstjek', 'HAENDELSE'), ('anlaegstjek', 'TJEK'), ('const', 'ADV'), ('const', 'ALVOR'), ('const', 'DRIFTSFEJL'), ('const', 'INFO'), ('const', 'OBS'), ('const', 'BESKED_SENDT'), ('const', 'DOMAIN'), ('const', 'HAENDELSER_LAGER'), ('kontrol', 'FEJL'),
                    ('kontrol', 'STYRING'), *(('selvtjek', n) for n in ('NORMALE_DAGE', 'SELVTJEK', 'TJEKSIDEN', 'VARSEL_DAGE', 'aaben')),
                    *(('statusbeskeder', n) for n in ('FORBINDELSE', 'PROBLEMER', 'SOC', 'staar_stadig')), *(('strompris', n) for n in ('Beskrivelse', 'Laeser', 'tal'))}, egne
    # hver entitet, en hændelse slutter på, findes
    from custom_components.wattlas.hjaelpere import DRIFT, HJAELPERE
    findes = {f'{b.domaene}.{b.noegle}' for b in sensor.SENSORER} | {h.entity_id for h in (*HJAELPERE, *DRIFT)} | {statusbeskeder.FORBINDELSE}
    for tag, (_, omr, alvor, slut) in H.BESKEDER.items():
        assert omr and alvor in H.ALVOR and (slut in (None, H.PLAN, H.REP) or slut[0] in findes), (tag, slut)
    assert set(H._P) == {*statusbeskeder.PROBLEMER, statusbeskeder.SOC}
    # hvert sted, der laver en besked: id'et skal være kendt
    steder = [f for f, s in tekster.items() for _ in re.finditer(r'(?:persistent_notification|pn)\.async_create\(|"persistent_notification", "create"', s)]
    assert sorted(steder) == ['__init__.py'] * 2 + ['bestilling.py'] + ['kerne.py'] * 2 + ['kontrol.py', 'lader.py', 'statusbeskeder.py'] + ['tjenester.py'] * 2, (
        steder, 'et nyt sted laver beskeder: skal med i haendelser.BESKEDER')
    alt = '\n'.join(s for f, s in tekster.items() if f != 'haendelser.py')
    ider = {i for r in (r'notification_id"?\s*[:=]\s*"(\w+)"', r'"tag": "(\w+)"') for i in re.findall(r, alt)}
    for m in re.finditer(r'_besked\(hass,', alt):  # kaldet til og med dets sidste parentes
        n = alt[m.start():m.start() + 1500]; dybde = 0
        for j, c in enumerate(n):
            dybde += (c == '(') - (c == ')')
            if c == ')' and not dybde:
                ider |= set(re.findall(r'"((?:emhass|wattlas)_\w+)"', n[:j])); break
    assert len(ider) >= 14 and ider <= set(H.BESKEDER) | {'energi_uge'}, ider - set(H.BESKEDER)
    # reparationerne: hver id er enten en hændelse eller bevidst udeladt
    strings = set(json.loads((KILDE / 'strings.json').read_text(encoding='utf-8'))['issues']) - {'nedgradering_1x'}
    assert strings == set(H.REPARATIONER) | set(H.UDEN), strings ^ (set(H.REPARATIONER) | set(H.UDEN))


class Ur:
    """Tiden, som historikken ser den."""
    def __enter__(self):
        self.nu, self.gl = NU, H.dt_util

        class Falsk:
            utcnow = staticmethod(lambda: self.nu)
            __getattr__ = lambda _, n: getattr(dt_util, n)  # noqa: E731
        H.dt_util = Falsk()
        return self

    def __exit__(self, *a):
        H.dt_util = self.gl

    def frem(self, **k):
        self.nu += timedelta(**k)


async def start(hass):
    for d, n in (('logbook', 'log'), ('system_log', 'write'), ('text', 'set_value')):
        if not hass.services.has_service(d, n):
            hass.services.async_register(d, n, lambda c: None)
    from homeassistant.setup import async_setup_component
    assert await async_setup_component(hass, 'persistent_notification', {})
    hass.config.components.add('wattlas'); hass.data[OPSAETNING] = {'kanal': 'deye'}
    af = await H.opret(hass); await hass.async_block_till_done()
    return hass.data[H.HISTORIK], af


async def beskeder():
    """Alle veje: de to fælles, de direkte, reparationerne. Én besked = én linje, også når den kommer ad to veje."""
    hass = await ny_hass()
    push, klar = [], hass.async_block_till_done
    with Ur() as ur:
        o, _ = await start(hass); S = hass.states.async_set

        def gaa(*minutter):
            o.afstem()
            for m in minutter:
                ur.frem(minutes=m); o.afstem()

        async def til_push(call):
            push.append(call.data); await tjenester.besked(hass, **call.data)
        hass.services.async_register('wattlas', 'besked', til_push)
        for x in ('emhass_ui_push', 'emhass_styring_aktiv', 'emhass_har_overtaget', 'emhass_ui_recovery'):
            S(f'switch.{x}', 'on')
        e = 'binary_sensor.emhass_ui_temperatur'
        S(e, 'on', {'friendly_name': 'Batteritemperatur', 'forklaring': 'For varmt'})
        await statusbeskeder.problem(hass, e, True); await klar()
        assert len(push) == 1 and len(o.h.liste) == 1, o.h.liste
        S('switch.emhass_ui_push', 'off')  # (beskeden kun i Home Assistant kommer også med: de næste sendes uden telefon)
        h = o.h.liste[0]
        assert h['noegle'] == 'emhass_ui_temperatur' and h['titel'] == 'Batteritemperatur' and h['omraade'] == 'Batteri' and len(h['beskeder']) == 1, h
        assert h['beskeder'][0]['titel'] == 'Kontrollér: Batteritemperatur' and h['beskeder'][0]['tekst'].startswith('For varmt') and 'n' not in h['beskeder'][0]
        # swipet væk er ikke løst
        pn.async_dismiss(hass, 'emhass_ui_temperatur'); gaa(10, 10); assert H.aktiv(h)
        # en genstart sender beskeden igen: samme hændelse, samme periode
        await statusbeskeder.problem(hass, e, True); await klar()
        assert len(o.h.liste) == 1 and len(h['perioder']) == 1 and h['beskeder'][0]['n'] == 2, h
        # ukendt er ikke løst; off i 5 min er – også uden "Normal igen"
        for v in ('unknown', 'unavailable'):
            S(e, v); gaa(10); assert H.aktiv(h), v
        S(e, 'off'); gaa(4); assert H.aktiv(h), 'et blink er ikke nok'
        S(e, 'on'); o.afstem(); S(e, 'off'); vaek = ur.nu; gaa(4); assert H.aktiv(h), 'tiden starter forfra'
        gaa(1); assert not H.aktiv(h) and H._tid(h['perioder'][0][1]) == vaek, 'slut = da den gik væk'
        # "Normal igen" bagefter: kommer med, men åbner den ikke igen
        S(e, 'off', {'friendly_name': 'Batteritemperatur'}); await statusbeskeder.problem(hass, e, False); await klar()
        assert h['beskeder'][-1]['titel'] == 'Normal igen: Batteritemperatur' and not H.aktiv(h) and h['titel'] == 'Batteritemperatur' and len(o.h.liste) == 1
        # tilbage dagen efter: den samme, anden gang
        ur.frem(days=1); S(e, 'on', {'friendly_name': 'Batteritemperatur', 'forklaring': 'For varmt'})
        await statusbeskeder.problem(hass, e, True); await klar(); assert len(o.h.liste) == 1 and len(h['perioder']) == 2
        # … men styringen slået fra, mens inverteren ikke er givet tilbage, er ikke løst
        S(e, 'off'); S('switch.emhass_styring_aktiv', 'off'); gaa(10); assert H.aktiv(h)
        S('switch.emhass_har_overtaget', 'off'); gaa(5); assert not H.aktiv(h)

        # forbindelsen: løst = on
        S(statusbeskeder.FORBINDELSE, 'off'); await statusbeskeder.forbindelse(hass, True, None); await klar()
        f = o.h.nyeste('deye_forbindelse'); gaa(10, 10); assert H.aktiv(f) and f['alvor'] == H.DRIFTSFEJL
        S(statusbeskeder.FORBINDELSE, 'on'); await statusbeskeder.forbindelse(hass, False, dt_util.now() - timedelta(minutes=20)); await klar()
        gaa(5); assert not H.aktiv(f) and len(f['beskeder']) == 2, f

        # planens beskeder: direkte, hvert 5. minut, slutter når planerne igen laves uden
        from custom_components.wattlas import bestilling
        for _ in range(6):
            bestilling._besked(hass, 'For lidt plads', 'Uden forbrugere', 'wattlas_forbruger_udeladt'); await klar(); ur.frem(minutes=5)
        p = o.h.nyeste('wattlas_forbruger_udeladt'); assert p['beskeder'][0]['n'] == 6 and len(p['beskeder']) == 1 and p['alvor'] == H.INFO
        plan = lambda: S('datetime.emhass_plan_tid', 'x', {'timestamp': ur.nu.timestamp()})  # noqa: E731
        plan(); gaa(6); assert H.aktiv(p), 'for tidligt'
        ur.frem(minutes=20); plan(); gaa(5); assert not H.aktiv(p)
        # en enkelt besked er overstået straks; brugerens egne er ikke hændelser
        n = len(o.h.liste)
        await tjenester.besked(hass, 'Ugerapport', 'tal', {'tag': 'energi_uge'}, 'wattlas_ugerapport'); await klar()
        assert len(o.h.liste) == n + 1 and H.status(o.h.liste[-1]) == 'overstaaet'
        await tjenester.besked(hass, 'Min egen', 'x'); await tjenester.besked(hass, 'Min egen', 'x', {'tag': 'vaskemaskine'}); pn.async_create(hass, 'x', 'y', 'andet')
        await klar(); assert len(o.h.liste) == n + 1
        # de andre, også uden om wattlas.besked
        alle = [i for i, x in H.BESKEDER.items() if not isinstance(x[3], tuple)]
        for i in alle:
            pn.async_create(hass, f'tekst {i}', f'titel {i}', i)
        await klar()
        assert all(any(b['tekst'] == f'tekst {i}' for x in o.h.liste for b in x['beskeder']) for i in alle)

        # reparationer: løst, når den er slettet; ignoreret i Home Assistant er hverken løst eller en ny besked; et trin i en opdatering er ikke en hændelse
        lav = lambda i, **k: ir.async_create_issue(hass, 'wattlas', i, is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key=i, **k)  # noqa: E731
        lav('tarif_fejl', translation_placeholders={'fejl': 'x'}); lav('genstart'); lav('batterisalg_ud'); await klar()
        r = o.h.nyeste('rep_tarif_fejl'); assert r and r['beskeder'] and H.aktiv(r) and o.h.nyeste('rep_genstart') is None, o.h.liste
        ur.frem(hours=1); ir.async_ignore_issue(hass, 'wattlas', 'tarif_fejl', True); await klar()
        ur.frem(hours=1); ir.async_ignore_issue(hass, 'wattlas', 'tarif_fejl', False); await klar(); gaa(10)
        assert len(r['beskeder']) == 1 and 'n' not in r['beskeder'][0] and H.aktiv(r)
        await kontrol._besked(hass, 'Salget stoppede ikke', 'x', 'wattlas_batterisalg'); await klar()
        x = [h for h in o.h.liste if h['noegle'] == 'rep_batterisalg_ud']  # (løkken ovenfor, reparationen og beskeden nu)
        assert len(x) == 1 and len(x[0]['beskeder']) == 3 and x[0]['beskeder'][-1]['titel'] == 'Salget stoppede ikke', 'beskeden og reparationen er den samme hændelse'
        ir.async_delete_issue(hass, 'wattlas', 'tarif_fejl'); await klar(); gaa(5); assert not H.aktiv(r)

        # historikken går i stykker: beskeden kommer frem alligevel
        gl, push[:] = o.h.meld, []
        o.h.meld = lambda *a, **k: 1 / 0; S('switch.emhass_ui_push', 'on')
        S(e, 'on', {'friendly_name': 'Batteritemperatur', 'forklaring': 'Igen'}); await statusbeskeder.problem(hass, e, True); await klar()
        assert len(push) == 1 and 'emhass_ui_temperatur' in pn._async_get_or_create_notifications(hass)
        o.h.meld = gl
    await hass.async_stop(force=True)


async def tekster():
    """Reparationens tekst er den, brugeren ser – med tallene sat ind."""
    hass = await ny_hass(); ure, gl_ur = [], H.async_track_time_interval
    H.async_track_time_interval = lambda _h, f, hvor_tit, **k: ure.append((f, hvor_tit)) or (lambda: None)
    o, _ = await start(hass); H.async_track_time_interval = gl_ur
    assert ure == [(o.afstem, timedelta(minutes=1))], 'der ses efter hvert minut'
    gl, H.async_get_translations = H.async_get_translations, None

    async def falsk(_h, sprog, slags, dom):
        assert slags == 'issues' and dom == {'wattlas'}
        return {'component.wattlas.issues.tarif_fejl.title': 'Tariffen {fejl}', 'component.wattlas.issues.tarif_fejl.description': 'Fordi {fejl}.'}

    async def i_stykker(*_a):
        raise RuntimeError
    for f, titel, tekst in ((falsk, 'Tariffen <mangler>', 'Fordi <mangler>.'), (i_stykker, 'tarif_fejl', '')):
        H.async_get_translations = f
        ir.async_create_issue(hass, 'wattlas', 'tarif_fejl', is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key='tarif_fejl', translation_placeholders={'fejl': '<mangler>'})
        await hass.async_block_till_done(); h = o.h.nyeste('rep_tarif_fejl')
        assert h['titel'] == titel and (h['beskeder'][-1]['titel'], h['beskeder'][-1]['tekst']) == (titel, tekst), h
        ir.async_delete_issue(hass, 'wattlas', 'tarif_fejl'); await hass.async_block_till_done(); o.h.liste.clear()
    H.async_get_translations = gl
    await hass.async_stop(force=True)


async def gemmes():
    """Genstart, en uventet fil, ødelagt JSON og en fil fra en nyere version."""
    hass = await ny_hass()
    fil, kopi = (pathlib.Path(hass.config.config_dir) / '.storage' / n for n in (H.HAENDELSER_LAGER, H.HAENDELSER_LAGER + '_ulaeselig'))
    laes = lambda f: json.loads(f.read_text(encoding='utf-8'))  # noqa: E731
    o, af = await start(hass)
    await kontrol._besked(hass, 'Opstart', 'mangler data', 'emhass_opstart'); await hass.async_block_till_done()
    assert len(o.h.liste) == 1
    hass.states.async_set(H.OPSTARTSFEJL, 'off'); await kontrol._besked(hass, 'EMHASS er genoptaget', 'x', 'emhass_opstart'); await hass.async_block_till_done()
    assert o.h.liste[0]['titel'] == 'Opstart' and len(o.h.liste[0]['beskeder']) == 2, 'den gode besked er ikke hændelsens navn'
    hass.states.async_remove(H.OPSTARTSFEJL)
    af(); await o.lager.async_save({'liste': o.h.liste}); foer = laes(fil)
    o2, af = await start(hass); assert o2 is not o and o2.h.liste == o.h.liste and H.aktiv(o2.h.liste[0]); af(); await o2.lager.async_save({'liste': o2.h.liste})
    # en af hændelserne er ødelagt: resten læses, og den oprindelige fil er gemt ved siden af
    skidt = {**foer, 'data': {'liste': [*foer['data']['liste'], {'id': 5}]}}; fil.write_text(json.dumps(skidt), encoding='utf-8')
    o3, af = await start(hass); assert len(o3.h.liste) == 1 and laes(kopi)['data'] == skidt['data'] and o3.lager is not None; af(); await o3.lager.async_save({'liste': []})
    # ødelagt JSON: Home Assistant lægger den selv til side
    fil.write_text('{"version": 1, "da', encoding='utf-8')
    o4, af = await start(hass); assert o4.h.liste == [] and list(fil.parent.glob(fil.name + '.corrupt*')) and o4.lager is not None; af(); await o4.lager.async_save({'liste': []})
    # fra en nyere version: historikken kører uden at gemme, og filen er urørt
    ny = json.dumps({**foer, 'version': 9}); fil.write_text(ny, encoding='utf-8')
    o5, af = await start(hass); assert o5.lager is None and o5.kort()['gemmes'] is False
    await kontrol._besked(hass, 'Opstart', 'x', 'emhass_opstart'); await hass.async_block_till_done()
    assert len(o5.h.liste) == 1 and fil.read_text(encoding='utf-8') == ny; af()
    fil.write_text(json.dumps(foer), encoding='utf-8'); o6, af = await start(hass)
    # tjenesterne og sensoren
    svar = await hass.services.async_call('wattlas', 'haendelser', {}, blocking=True, return_response=True)
    assert [x['status'] for x in svar['haendelser']] == ['aktiv'] and json.dumps(svar)
    id_ = svar['haendelser'][0]['id']
    kald = lambda **k: hass.services.async_call('wattlas', 'haendelse', k, blocking=True)  # noqa: E731
    await kald(handling='aarsag', id=id_, tekst='Routeren'); await kald(handling='alle_laest'); assert o6.h.liste[0]['kendt'] == 'Routeren' and o6.h.liste[0]['laest']
    hass.bus.async_fire('homeassistant_final_write'); await hass.async_block_till_done(); assert laes(fil)['data']['liste'][0]['kendt'] == 'Routeren', 'en ændring skrives af sig selv'
    for k in ({'handling': 'ignorer', 'id': id_}, {'handling': 'laest', 'id': 'x'}):
        try:
            await kald(**k)
        except ServiceValidationError:
            continue
        raise AssertionError(k)
    v, attr, ok = H.gemt_sensor(o6.kort(), None); assert v == 1 and ok and attr['liste'][0]['id'] == id_ and 'beskeder' not in attr['liste'][0]
    for i in range(300):
        o6.h.meld(f'z{i}', NU, titel='x' * 400, alvor=H.INFO)
    attr = H.gemt_sensor(o6.kort(), None)[1]; assert len(json.dumps(attr)) < 8000 and attr['liste'][0]['alvor'] == H.DRIFTSFEJL, 'det alvorligste først, og sensoren bliver aldrig stor'
    # fjernelse: filen er væk og kommer ikke igen, heller ikke med en skrivning på vej
    o6.aendret(); af(); await H.fjern(hass); assert not fil.exists()
    hass.data.pop(OPSAETNING); o6.aendret(); await hass.async_stop(force=True); assert not fil.exists() and not kopi.exists()  # (Anlægstjekket kl. 08.20, før Home Assistant er genstartet)


async def tjekket():
    """Anlægstjekkets fund og selvtjekkets hændelser."""
    hass = await ny_hass()
    with Ur() as ur:
        o, _ = await start(hass); S = hass.states.async_set

        def gaa(m):
            o.afstem(); ur.frem(minutes=m); o.afstem()
        navne, e = dict(H.TJEK), H.SELVTJEK
        tj = lambda tidl=(), fund=(), **k: {'fund': list(fund), 'tidligere': list(tidl), 'tjek': [{'navn': n, 'status': k.get(i, 'ok'), 'hvorfor': ''} for i, n in navne.items()]}  # noqa: E731
        o.tjek(tj(fund=[{'id': 'batteritab', 'titel': 'Tab', 'tekst': '25 %', 'goer': 'se efter'}], batteritab='fund')); h = o.h.nyeste('tjek_batteritab')
        assert H.aktiv(h) and h['niveau'] == 'B' and h['kilde'] == 'statistik' and h['grundlag'] == '25 %' and h['alvor'] == H.OBS and h['beskeder'] == []
        ur.frem(days=1); o.tjek(tj(batteritab='mangler')); assert H.aktiv(h), 'kunne ikke regnes = ikke overstået'
        o.tjek({}); gaa(9); assert H.aktiv(h)
        o.tjek(tj()); assert not H.aktiv(h)
        # selvtjekket: beskeden kl. 08.15 og siden kl. 08.20 er den samme hændelse
        x = {'fra': '2030-03-08', 'til': '2030-03-09', 'dage': 2, 'hoejest': 40.0, 'normalt': 95.0, 'sidst': 40.0, 'normale': 0, 'kwh': 32, 'bagud': False}
        gl = {**x, 'fra': '2030-02-20', 'til': '2030-02-21', 'dage': 1, 'hoejest': 50.0, 'normale': 2, 'bagud': True}
        S(e, 'on', {'friendly_name': 'Lidt strøm', 'forklaring': 'f'}); S(H.TJEKSIDEN, 'x', {'tidligere': [x, gl]})
        o.besked('emhass_ui_selvtjek', 'Kontrollér: Lidt strøm', 'f')
        for _ in range(3):
            o.tjek(tj([x, gl]))
        alle = lambda: [h for h in o.h.liste if h['noegle'] == 'emhass_ui_selvtjek']  # noqa: E731
        s = alle()
        assert len(s) == 2 and [H.aktiv(h) for h in s] == [False, True] and s[1]['perioder'][0][0].startswith('2030-03-08') and len(s[1]['beskeder']) == 1, s
        assert s[0]['perioder'] == [['2030-02-20T00:00:00+01:00', '2030-02-22T00:00:00+01:00']] and 'bagud' in s[0]['grundlag'] and s[1]['niveau'] == 'B'
        assert [h['alvor'] for h in s] == ['observation', 'advarsel'], 'én lav dag er kun en observation'
        assert s[1]['maalt'] == {'hvad': 'Batteriets højeste niveau', 'forventet': 95.0, 'maalt': 40.0, 'enhed': '%'} and '2 dage' in s[1]['grundlag']
        # "Ikke tjekket" og en hændelse, der endnu ikke har haft to normale dage, er ikke løst
        S(e, 'off', {'forklaring': 'Ikke tjekket: ferie'}); gaa(9); assert H.aktiv(s[1])
        S(e, 'off', {'forklaring': ''}); gaa(9); assert H.aktiv(s[1]), 'siden siger stadig i gang'
        x2 = {**x, 'normale': 2}; S(e, 'off', {'forklaring': 'Ikke tjekket: ferie'}); S(H.TJEKSIDEN, 'x', {'tidligere': [x2, gl]}); o.tjek(tj([x2, gl])); gaa(9); assert H.aktiv(s[1])
        S(e, 'off', {'forklaring': ''}); gaa(5); assert not H.aktiv(s[1])
        # "Normal igen" uden en hændelse at lukke (fx opdateret midt i den): navnet er uden beskedens forled
        gemt_, o.h.liste[:] = list(o.h.liste), []
        S(e, 'on'); o.besked('emhass_ui_selvtjek', 'Normal igen: Lidt strøm', 'f'); assert alle()[-1]['titel'] == 'Lidt strøm', alle()
        o.h.liste[:] = gemt_; S(e, 'off', {'forklaring': ''})
        # den forsvinder fra siden efter 30 dage – ikke herfra; og et nyt tjek åbner den ikke igen
        o.tjek(tj([x2, gl])); o.tjek(tj()); assert len(alle()) == 2 and not H.aktiv(s[1])
        # dit eget valg afslutter den. Den første lave dag er en observation, den anden en advarsel
        ur.frem(days=20); y = {**x, 'fra': '2030-03-29', 'til': '2030-03-29', 'dage': 1}; S(H.TJEKSIDEN, 'x', {'tidligere': [y]}); o.tjek(tj([y])); assert alle()[-1]['alvor'] == 'observation'
        y |= {'til': '2030-03-30', 'dage': 2}; S(H.TJEKSIDEN, 'x', {'tidligere': [y]}); o.tjek(tj([y])); assert alle()[-1]['alvor'] == 'advarsel'
        n = alle()[-1]; assert H.aktiv(n) and n is not s[1] and len(alle()) == 3
        S(e, 'on'); o.besked('emhass_ui_selvtjek', 'Kontrollér: Lidt strøm', 'igen'); assert len(n['beskeder']) == 1
        o.tjek(tj([{**y, 'normale': 2, 'valgt': True}])); assert not H.aktiv(n) and n['afsluttet_af'] == 'dig'
    await hass.async_stop(force=True)


def opsaetning():
    """Den rigtige opsætning: historikken er der før den første besked, og går den i stykker, starter resten."""
    from custom_components.wattlas import hjaelpere
    m = next(h for h in hjaelpere.HJAELPERE if h.entity_id == H.MAANEDER); assert (m.min, m.max, m.standard) == (12, 60, 12)
    assert any(b.noegle == 'wattlas_haendelser' for b in sensor.SENSORER)
    kerne = (KILDE / 'kerne.py').read_text(encoding='utf-8')
    assert re.search(r'try:\n\s+await haendelser\.opret\(hass\)[^\n]*\n\s+except Exception:', kerne) and kerne.index('await haendelser.opret(hass)') < kerne.index('tjenester.opret(hass)')
    assert '"haendelser", "haendelser_ulaeselig", "overvaagning"' in (KILDE / '__init__.py').read_text(encoding='utf-8')


rent(); adskilt(); opsaetning()
for prov in (beskeder, tekster, gemmes, tjekket):
    asyncio.run(prov())
print('OK: historikken')
