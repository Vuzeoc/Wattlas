# Omskrivningen fase 3: husprognosens historik i Python (historik.py) = SQL-sensorerne fra 0.9.0 (tests/tvilling/emhass_husprognose.yaml):
# de originale SQL-forespørgsler køres i SQLite på HA's statistiktabeller med tilfældige data, og Python-beregningen får de samme rækker,
# som recorderens statistik-API ville give. Kør: python tests/test_historik.py
import pathlib, random, sqlite3, sys, time, types
import yaml

REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import historik as H  # noqa: E402

sql = {s['unique_id']: s for s in yaml.safe_load((REPO / 'tests/tvilling/emhass_husprognose.yaml').read_text(encoding='utf-8'))['sql']}
assert {b.noegle for b in H.SENSORER} == set(sql), 'hver SQL-sensor har sin Python-tvilling'
assert all((b.navn, b.ikon) == (sql[b.noegle]['name'], sql[b.noegle].get('icon')) for b in H.SENSORER)
rnd = random.Random(67)
IDS = (H.LAST, H.ELBIL, H.FORBRUGERE, H.UDE)


def db():
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT)')
    for t in ('statistics', 'statistics_short_term'):
        c.execute(f'CREATE TABLE {t} (id INTEGER PRIMARY KEY, metadata_id INTEGER, start_ts REAL, mean REAL)')
    for i, e in enumerate(IDS, 1):
        c.execute('INSERT INTO statistics_meta VALUES (?, ?)', (i, e))
    return c


ens = 0
for runde in range(40):
    c = db()
    nu = time.time()
    raekker = {('statistics_short_term', e): [] for e in IDS} | {('statistics', e): [] for e in IDS}
    for tabel, trin, dage in (('statistics_short_term', 300, 10), ('statistics', 3600, 61)):
        t0 = (nu - dage * 86400 + 2 * trin) // trin * trin  # (lidt inden for vinduet: ingen kant mellem SQL's og Pythons "nu")
        kant = (nu - 10 * 86400) // 3600 * 3600  # (timer tæt på 10-døgnsgrænsen springes over – ingen kant der heller)
        for i, e in enumerate(IDS, 1):
            if rnd.random() < .1:
                continue  # en statistik, der ikke findes
            t = t0 - rnd.choice((0, 5)) * trin  # (nogle rækker uden for vinduet)
            while t < nu:
                if rnd.random() < .95 and not (tabel == 'statistics' and abs(t - (nu - 10 * 86400)) < 7200):
                    m = rnd.choice((rnd.uniform(-500, 6000), rnd.uniform(0, 11000), rnd.uniform(-10, 25), None, 0.5, 2.5, -2.5, 1234.5))
                    c.execute(f'INSERT INTO {tabel} (metadata_id, start_ts, mean) VALUES (?, ?, ?)', (i, t, m))
                    raekker[(tabel, e)].append({'start': t, 'mean': m})
                t += trin
    for b in H.SENSORER:
        dage, periode, ider = H._HENT[b.noegle]
        tabel = 'statistics_short_term' if periode == '5minute' else 'statistics'
        # (audit 5/12 D2: samme "nu" begge steder i hele sekunder – SQLite's 'now' var et andet ur, og rækken på et 5-minutters-mærke kom med hos
        # den ene og ikke hos den anden, når testen løb hen over mærket)
        rows = {e: [r for r in raekker[(tabel, e)] if r['start'] >= int(nu) - dage * 86400] for e in ider if raekker[(tabel, e)]}
        antal, data = c.execute(sql[b.noegle]['query'].replace("strftime('%s', 'now')", str(int(nu)))).fetchone()
        py = b.beregn(rows)
        import json
        assert len(py) == antal and py == json.loads(data), (b.noegle, runde, len(py), antal, [x for x in zip(py, json.loads(data)) if x[0] != x[1]][:3])
        ens += 1
print(f'Husprognosens historik i Python = SQL-sensorerne fra 0.9.0 ({ens} sammenligninger på tilfældige statistikker): OK')

# audit 3/12 C9: hentes ved start og hvert 5. minut kl. xx:x0:05 (før genberegningen og recorderens statistik kl. xx:x0:10) – ikke hvert 30. s
import asyncio  # noqa: E402
tider, start, hentet, fjernet = [], [], [], []
H.async_track_time_change = lambda hass, f, **k: (tider.append((f, k)), lambda: fjernet.append('tid'))[1]
H.async_at_started = lambda hass, f: (start.append(f), lambda: fjernet.append('start'))[1]
for b in H.SENSORER:
    tider.clear(); start.clear(); hentet.clear(); fjernet.clear()
    s = H.HistorikSensor(b)
    s.hass = types.SimpleNamespace(config=types.SimpleNamespace(components={'recorder'}))
    s.async_schedule_update_ha_state = lambda force_refresh=False: hentet.append(force_refresh)
    asyncio.run(s.async_added_to_hass())
    assert s.should_poll is False, 'ingen polling hvert 30. s'
    assert [k for _f, k in tider] == [{'minute': list(range(0, 60, 5)), 'second': 5}] and len(start) == 1, (tider, start)
    start[0](None); tider[0][0](None)
    assert hentet == [True, True], hentet
    s._call_on_remove_callbacks()
    assert sorted(fjernet) == ['start', 'tid'], fjernet
    # review 7/12: uden recorder skrives intet (før: sensorens tomme tilstand oven i den gamle – test_ferie_storm fejlede ved xx:x0:05/xx:x5:05)
    hentet.clear(); s.hass.config.components = set()
    start[0](None); tider[0][0](None)
    assert hentet == [], ('uden recorder: ingen opdatering', hentet)
print('Historikken hentes ved start og hvert 5. minut før genberegningen (ikke hvert 30. s), uden recorder intet: OK')
assert H._rund(2.5) == 3 and H._rund(-2.5) == -3 and H._rund(0.25, 1) == 0.3, 'SQLite runder halve væk fra nul'
print('Afrunding som SQLite: OK')
