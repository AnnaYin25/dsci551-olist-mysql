"""Q2 follow-up: can statistics or a covering index remove the credit-card regression?

With the original app layout, Q2 for credit cards over January-June reads 74% of Payments through the
non-covering index (payment_type, order_id). Without an index or histogram on payment_type the
optimizer assumes 10% selectivity for the equality. Six variants are compared:

  time_only            no secondary index on Payments (Orders keeps its time index)
  time_only_histogram  time_only + histogram on Payments.payment_type
  app_layout           Payments(payment_type, order_id)                       (the original app layout)
  histogram            app layout + histogram on Payments.payment_type
  covering             Payments(payment_type, order_id, payment_value) instead of the app index (adopted afterwards)
  covering_histogram   covering index + histogram

The Orders indexes stay as in the app layout. Based on this run the covering index was adopted:
at the end the covering layout is left in place and the histogram is dropped.
"""
import csv
import json
import random
from datetime import datetime, timezone
from db import EVIDENCE, ROOT, connect, query, save_json, scalar, utc_now
from queries import q2
from supplementary import WINDOWS, plan, summarize, timed

REPS, SEED = 10, 5512029
VARIANTS = ['time_only', 'time_only_histogram', 'app_layout', 'histogram', 'covering', 'covering_histogram']
METHODS = [None, 'credit_card', 'voucher']
APP_INDEX = ('ix_exp_method_order', '(payment_type, order_id)')
COVER_INDEX = ('ix_exp_method_cover', '(payment_type, order_id, payment_value)')

def indexes(conn):
    return {r['Key_name'] for r in query(conn, 'SHOW INDEX FROM Payments')}

def set_variant(conn, variant):
    want = {APP_INDEX: variant in ('app_layout', 'histogram'), COVER_INDEX: variant.startswith('covering')}
    for (name, cols), on in want.items():
        have = indexes(conn)
        if on and name not in have: query(conn, f'CREATE INDEX {name} ON Payments {cols}')
        if not on and name in have: query(conn, f'ALTER TABLE Payments DROP INDEX {name}')
    query(conn, 'ANALYZE TABLE Payments')
    if variant.endswith('histogram'): query(conn, 'ANALYZE TABLE Payments UPDATE HISTOGRAM ON payment_type WITH 16 BUCKETS')
    else: query(conn, 'ANALYZE TABLE Payments DROP HISTOGRAM ON payment_type')

def index_pages(conn):
    rows = query(conn, """SELECT index_name, stat_name, stat_value FROM mysql.innodb_index_stats
                          WHERE database_name = DATABASE() AND LOWER(table_name) = 'payments' AND stat_name IN ('size', 'n_leaf_pages')""")
    out = {}
    for r in rows: out.setdefault(r['index_name'], {})[r['stat_name']] = int(r['stat_value'])
    return out

def run():
    golden = {c['name']: c['result_sha256'] for c in json.loads((EVIDENCE / 'correctness.json').read_text())['cases']}
    target = EVIDENCE / 'q2_followup' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    rng = random.Random(SEED)
    raw, plans, sizes = [], [], {}
    with connect() as conn:
        save_json(target / 'environment.json', {'started_at_utc': utc_now(), 'version': scalar(conn, 'SELECT VERSION()'),
                  'method': {'repetitions': REPS, 'seed': SEED, 'variants': VARIANTS, 'windows': WINDOWS,
                             'methods': METHODS, 'app_index': APP_INDEX, 'covering_index': COVER_INDEX},
                  'payment_type_counts': query(conn, 'SELECT payment_type, COUNT(*) AS n FROM Payments GROUP BY payment_type ORDER BY n DESC')})
        try:
            for rep in range(REPS):
                variants = VARIANTS[:]; rng.shuffle(variants)
                for variant in variants:
                    set_variant(conn, variant)
                    conds = [(w, m) for w in WINDOWS for m in METHODS]; rng.shuffle(conds)
                    for w, m in conds:
                        s, e = WINDOWS[w]; sql, args = q2(s, e, m)
                        ms, n, h, counters = timed(conn, sql, args, golden[f'Q2 {s} {e} {m}'], f'{variant} {w} {m}')
                        raw.append({'experiment': 'Q2followup', 'window': w, 'variant': f'{variant}|{m or "all"}', 'repeat': rep + 1,
                                    'milliseconds': ms, 'returned_rows': n, 'result_sha256': h, **counters,
                                    'tree': next(iter(query(conn, 'EXPLAIN FORMAT=TREE ' + sql, args)[0].values()))})
                print('round', rep + 1, 'of', REPS, flush=True)
            for variant in VARIANTS:
                set_variant(conn, variant)
                sizes[variant] = index_pages(conn)
                if variant.endswith('histogram'):
                    sizes[variant]['histogram'] = query(conn, """SELECT HISTOGRAM FROM information_schema.column_statistics
                        WHERE schema_name = DATABASE() AND table_name = 'Payments' AND column_name = 'payment_type'""")[0]['HISTOGRAM']
                for w in WINDOWS:
                    for m in METHODS:
                        s, e = WINDOWS[w]; sql, args = q2(s, e, m)
                        plans.append({'variant': variant, 'window': w, 'method': m or 'all', 'sql': sql, 'parameters': args, **plan(conn, sql, args)})
        finally:
            set_variant(conn, 'covering')
            layout_ok = indexes(conn) == {'PRIMARY', COVER_INDEX[0]}
            histogram_left = scalar(conn, """SELECT COUNT(*) FROM information_schema.column_statistics
                                             WHERE schema_name = DATABASE() AND table_name = 'Payments'""")
    if not layout_ok or histogram_left: raise AssertionError('Adopted app layout was not restored')
    summary = summarize(raw, ('experiment', 'window', 'variant'))
    save_json(target / 'raw_timings.json', raw); save_json(target / 'summary.json', summary)
    save_json(target / 'plans.json', plans); save_json(target / 'index_sizes.json', sizes)
    with (target / 'timings.csv').open('w', newline='') as f:
        cols = [k for k in raw[0] if k != 'tree']
        wr = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore'); wr.writeheader(); wr.writerows(raw)
    save_json(target / 'completion.json', {'completed_at_utc': utc_now(), 'timed_runs': len(raw), 'cells': len(summary),
                                           'all_results_match_independent_csv': True, 'app_layout_restored': True,
                                           'histogram_dropped_after_run': True})
    (EVIDENCE / 'latest_q2_followup.txt').write_text(str(target.relative_to(ROOT)) + '\n')
    print('Completed:', target, 'runs:', len(raw))

if __name__ == '__main__': run()
