# Omskrivningen: kortets daglige historik i Python (historik.dage bag tjenesten wattlas.historik) = SQL'en, kortet sendte til sql.query
# (tests/tvilling/kort_dage.sql) – den virkede kun, så længe HA's SQL-integration var indlæst af Wattlas' YAML (faldt væk i fase 3).
# SQL'en køres i SQLite på HA's statistiktabeller med tilfældige timer (huller, nulstillede tællere, manglende sum, kun en pris, sommertid),
# og Python får de samme rækker, som recorderens statistik-API ville give. Kør: python tests/test_historik_dage.py
import os, pathlib, random, sqlite3, sys, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

if hasattr(time, 'tzset'):  # (SQLite's 'localtime' = processens tidszone: GitHub kører UTC. Windows læser ikke TZ rigtigt – dér gælder maskinens)
    os.environ['TZ'] = 'Europe/Copenhagen'
    time.tzset()
REPO = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(REPO))
from custom_components.wattlas import historik as H  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402

dt_util.set_default_time_zone(ZoneInfo('Europe/Copenhagen'))
SQL = '\n'.join(l for l in (REPO / 'tests/tvilling/kort_dage.sql').read_text(encoding='utf-8').splitlines() if not l.startswith('--'))
rnd = random.Random(41)
n = {'dage': 0, 'nulstillet': 0, 'kun pris': 0, 'tomme': 0}
for runde in range(120):
    start = (datetime(2030, rnd.choice((3, 10)), rnd.choice((20, 24, 26, 27, 29)))).date().isoformat()  # (omkring sommertid i marts og oktober)
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT)')
    c.execute('CREATE TABLE statistics (id INTEGER PRIMARY KEY, metadata_id INTEGER, start_ts REAL, state REAL, sum REAL)')
    rows = {}
    fra = datetime.fromisoformat(start).replace(tzinfo=timezone.utc) - timedelta(days=1)
    t0 = fra.timestamp() - rnd.choice((0, 3, 30)) * 3600  # (nogle rækker før vinduet: LAG ser dem ikke)
    if rnd.random() < .08:
        t0 -= 20 * 86400  # (ingen tal fra startdatoen: ingen dage)
    for i, e in enumerate(H.DAGE_IDER, 1):
        c.execute('INSERT INTO statistics_meta VALUES (?, ?)', (i, e))
        if rnd.random() < .12:
            continue  # (en statistik, der ikke findes)
        s, t, pris = rnd.uniform(0, 5000), t0, e in H.PRISER
        hul = (fra.timestamp(), fra.timestamp() + rnd.randint(24, 40) * 3600) if rnd.random() < .2 else (0, 0)  # (intet fra vinduets start til startdagen)
        while t < t0 + rnd.choice((5, 12)) * 86400:
            if rnd.random() < .92 and not hul[0] <= t < hul[1]:
                if not pris:
                    s += rnd.choice((0, 0, rnd.uniform(0, 4), rnd.uniform(0, .05), 2.25, .05))
                    if rnd.random() < .01:
                        s, n['nulstillet'] = rnd.uniform(0, 3), n['nulstillet'] + 1  # (tælleren nulstillet: negativ stigning = 0)
                v = None if rnd.random() < .02 else (None if pris else s)
                st = rnd.choice((1.25, 2.5, None)) if pris else s
                c.execute('INSERT INTO statistics (metadata_id, start_ts, state, sum) VALUES (?, ?, ?, ?)', (i, t, st, v))
                rows.setdefault(e, []).append({'start': t, 'state': st, 'sum': v})  # (også før vinduet: dage() skærer selv fra som SQL'en)
            t += 3600
    cur = c.execute(SQL.replace('${start}', start))
    navne = [d[0] for d in cur.description]
    sql = [dict(zip(navne, r)) for r in cur.fetchall()]
    py = H.dage(rows, start)
    assert py == sql, (runde, start, next(((a, b) for a, b in zip(py, sql) if a != b), (len(py), len(sql))))
    n['dage'] += len(sql)
    n['tomme'] += not sql
    n['kun pris'] += any(not any(r[k] for k in ('pv', 'b', 's', 'ch', 'dis')) for r in sql)
assert all(x > 3 for x in n.values()), n
# afrundingen er SQLite's ROUND: det præcise binære tal, halve væk fra nul (6.85 er 6.8499… → 6.8; 0.25 → 0.3)
c = sqlite3.connect(':memory:')
assert H._rund(6.85, 1) == 6.8 and H._rund(0.25, 1) == 0.3 and H._rund(-2.5) == -3 and H._rund(2.5) == 3
for _ in range(20000):
    x, d = rnd.choice((rnd.uniform(-100, 100), round(rnd.uniform(-50, 50), rnd.choice((1, 2, 3))), rnd.randint(-999, 999) / 20)), rnd.choice((0, 1, 2))
    assert H._rund(x, d) == c.execute('SELECT ROUND(?, ?)', (x, d)).fetchone()[0], (x, d)
print(f'Kortets daglige historik i Python = SQL\'en (120 runder, {n}): OK')

# audit 4/12 (live): produktionen kommer fra livstidstælleren – og den har alle kanaler (som skabelon eller tæller)
from custom_components.wattlas import kanal_sensorer as KS  # noqa: E402
assert H.PRODUKTION == 'sensor.wattlas_total_produktion'
mangler = [m for m in KS.SPEC if 'wattlas_total_produktion' not in KS.SPEC[m] and 'wattlas_total_produktion' not in KS.TAELLERE.get(m, {})]
assert not mangler, ('kanaler uden wattlas_total_produktion', mangler)
print('Produktionen fra wattlas_total_produktion, som alle kanaler har: OK')

# audit 5/12 B5: et spring i en livstidstæller (kanalskift, ny inverter) over 1000 kWh på én time er ikke produktion – flere døgns produktion
# efter et udfald (fx 300 kWh) tæller stadig
t1 = datetime(2030, 1, 10, 12, tzinfo=timezone.utc).timestamp()
r = {H.PRODUKTION: [{'start': t1, 'sum': 1200.0}, {'start': t1 + 3600, 'sum': 8000.0}, {'start': t1 + 7200, 'sum': 8300.0}, {'start': t1 + 10800, 'sum': 8303.0}]}
assert [x['pv'] for x in H.dage(r, '2030-01-10')] == [303.0], H.dage(r, '2030-01-10')
print('Audit 5/12 B5: tællerspring over 1000 kWh/time tælles ikke: OK')
