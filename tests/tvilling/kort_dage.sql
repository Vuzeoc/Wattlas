-- (audit 4/12: produktionen fra livstidstælleren, som historik.PRODUKTION – dagstallene PV + GEN dobbelttalte ved midnat)
-- Omskrivningen: kortets daglige historik, som den var før wattlas.historik (dist/energi-app-card.js 30/11, 181d9f7) – facit for tests/test_historik_dage.py.
-- ${start} = anlæggets startdato (YYYY-MM-DD).
WITH r AS (SELECT sm.statistic_id id, st.start_ts ts, st.state sv, st.sum - LAG(st.sum) OVER (PARTITION BY sm.statistic_id ORDER BY st.start_ts) ds
 FROM statistics st JOIN statistics_meta sm ON st.metadata_id = sm.id
 WHERE sm.statistic_id IN ('sensor.wattlas_total_produktion','sensor.wattlas_total_koebt','sensor.wattlas_total_solgt',
 'sensor.wattlas_i_dag_ladet','sensor.wattlas_i_dag_afladet','sensor.energi_data_service','sensor.wattlas_spotpris')
 AND st.start_ts >= CAST(strftime('%s', '${start}', '-1 day') AS INTEGER)),
h AS (SELECT ts, CAST(strftime('%H', ts, 'unixepoch', 'localtime') AS INTEGER) hr,
 MAX(0, COALESCE(SUM(CASE WHEN id = 'sensor.wattlas_total_produktion' THEN ds END), 0)) pv, MAX(0, COALESCE(SUM(CASE WHEN id = 'sensor.wattlas_total_koebt' THEN ds END), 0)) b,
 MAX(0, COALESCE(SUM(CASE WHEN id = 'sensor.wattlas_total_solgt' THEN ds END), 0)) s, MAX(0, COALESCE(SUM(CASE WHEN id = 'sensor.wattlas_i_dag_ladet' THEN ds END), 0)) ch,
 MAX(0, COALESCE(SUM(CASE WHEN id = 'sensor.wattlas_i_dag_afladet' THEN ds END), 0)) dis, MAX(CASE WHEN id IN ('sensor.energi_data_service','sensor.wattlas_spotpris') THEN sv END) p FROM r GROUP BY ts)
SELECT date(ts, 'unixepoch', 'localtime') d, ROUND(SUM(pv), 1) pv, ROUND(SUM(b), 1) b, ROUND(SUM(s), 1) s, ROUND(SUM(ch), 1) ch, ROUND(SUM(dis), 1) dis,
 ROUND(SUM(CASE WHEN hr < 6 THEN b ELSE 0 END), 1) bl, ROUND(SUM(CASE WHEN hr >= 17 AND hr < 21 THEN b ELSE 0 END), 1) bs,
 ROUND(SUM(CASE WHEN (hr >= 6 AND hr < 17) OR hr >= 21 THEN b ELSE 0 END), 1) bh
FROM h WHERE date(ts, 'unixepoch', 'localtime') >= '${start}' GROUP BY 1 ORDER BY 1
