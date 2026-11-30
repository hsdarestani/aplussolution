"""Run only through a PostgreSQL connection configured to be read-only."""
from django.db import connection, transaction

PERIODS = [
    ('2025-01-01', '2025-12-31', ''),
    ('2026-01-01', '2026-06-30', ''),
    ('2026-07-01', '2026-11-30', 'SL'),
]
comparison = 0
positive = 0
sl_positive = 0
with transaction.atomic(), connection.cursor() as cursor:
    cursor.execute("SELECT current_setting('transaction_read_only'), pg_is_in_recovery()")
    readonly, recovery = cursor.fetchone()
    if readonly != 'on' or recovery:
        raise SystemExit('Authoritative PostgreSQL read-only connection unavailable')
    cursor.execute("""
        SELECT w.id
        FROM core_workerprofile w
        JOIN core_user u ON u.id = w.user_id
        JOIN core_timeentry t ON t.worker_id = w.id
        WHERE u.role = 'worker' AND u.deletion_requested_at IS NULL
          AND u.email NOT ILIKE '%@sync.invalid'
          AND t.clock_in >= '2025-01-01'
          AND t.clock_out > t.clock_in
          AND (t.approved OR coalesce(t.wiw_time_id, '') <> '')
        GROUP BY w.id ORDER BY count(*) DESC, w.id LIMIT 8
    """)
    workers = [row[0] for row in cursor.fetchall()]
    for worker_id in workers:
        for start, end, role in PERIODS:
            cursor.execute("""
                WITH evidence AS (
                    SELECT t.shift_id, (t.clock_in AT TIME ZONE 'Europe/Berlin')::date AS work_day,
                           floor(extract(epoch FROM (t.clock_out - t.clock_in)) / 60)::integer AS gross,
                           coalesce(t.break_minutes, s.break_minutes, 0) AS pause
                    FROM core_timeentry t
                    LEFT JOIN core_shift s ON s.id = t.shift_id
                    LEFT JOIN core_position p ON p.id = s.position_id
                    WHERE t.worker_id = %s AND (t.clock_in AT TIME ZONE 'Europe/Berlin')::date BETWEEN %s AND %s
                      AND t.clock_out > t.clock_in AND t.clock_out <= now()
                      AND (t.approved OR coalesce(t.wiw_time_id, '') <> '')
                      AND s.status IS DISTINCT FROM 'cancelled'
                      AND (NOT %s OR regexp_replace(lower(p.name), '[^a-z0-9]', '', 'g') IN ('sl', 'serviceleitung'))
                )
                SELECT count(DISTINCT shift_id), count(DISTINCT work_day), count(*),
                       coalesce(sum(gross), 0), coalesce(sum(pause), 0), coalesce(sum(gross - pause), 0)
                FROM evidence WHERE gross > 0 AND pause <= gross
            """, [worker_id, start, end, bool(role)])
            expected = cursor.fetchone()
            actual, = reports.result_for({'tool': 'employee_work', 'worker_ids': [str(worker_id)],
                                          'start': start, 'end': end, 'role': role, 'approval': 'verified'})['totals']
            fields = ('worked_shifts', 'working_days', 'entries', 'gross_minutes', 'break_minutes', 'net_minutes')
            if tuple(actual[field] for field in fields) != expected:
                raise SystemExit('Assistant and independent SQL totals differ on at least one case')
            comparison += 1
            positive += int(expected[2] > 0)
            sl_positive += int(role == 'SL' and expected[0] > 0)
if comparison == 0 or positive == 0 or sl_positive == 0:
    raise SystemExit('Insufficient read-only evidence for the requested reconciliation')
print(f'AUTHORITATIVE_RECONCILIATION=PASS cases={comparison} nonempty={positive} sl_nonempty={sl_positive}')
