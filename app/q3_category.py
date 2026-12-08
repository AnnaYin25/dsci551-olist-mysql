"""Q3 category filter: app index layout vs. adding INDEX Products(product_category_name).

The proposal listed a Products category index as a Q3 candidate. This checks whether a category
filter makes MySQL start the four-table join from Products instead of from the Orders window.
The candidate index is dropped again at the end, so the app layout is unchanged.
"""
import csv
import json
import random
import time
from datetime import datetime, timezone
from db import EVIDENCE, ROOT, connect, query, save_json, scalar, utc_now
from queries import q3
from supplementary import WINDOWS, plan, summarize
from verify import digest

REPS, WARMUPS, SEED = 10, 2, 5512028
INDEX = ('ix_exp_category', 'Products', 'product_category_name')
CATEGORIES = ['beleza_saude', '__MISSING__']

def set_index(conn, present):
    name, table, col = INDEX
    exists = any(r['Key_name'] == name for r in query(conn, f'SHOW INDEX FROM {table}'))
    if present and not exists: query(conn, f'CREATE INDEX {name} ON {table} ({col})')
    if not present and exists: query(conn, f'ALTER TABLE {table} DROP INDEX {name}')
    query(conn, f'ANALYZE TABLE {table}')

def run():
    golden = {c['name']: c['result_sha256'] for c in json.loads((EVIDENCE / 'correctness.json').read_text())['cases']}
    target = EVIDENCE / 'q3_category' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    rng = random.Random(SEED)
    raw, plans = [], []
    with connect() as conn:
        selectivity = {
            'products_total': scalar(conn, 'SELECT COUNT(*) FROM Products'),
            'products_beleza_saude': scalar(conn, "SELECT COUNT(*) FROM Products WHERE product_category_name='beleza_saude'"),
            'products_missing_category': scalar(conn, 'SELECT COUNT(*) FROM Products WHERE product_category_name IS NULL'),
            'items_beleza_saude': scalar(conn, "SELECT COUNT(*) FROM OrderItems i JOIN Products p USING(product_id) WHERE p.product_category_name='beleza_saude'"),
            'items_missing_category': scalar(conn, 'SELECT COUNT(*) FROM OrderItems i JOIN Products p USING(product_id) WHERE p.product_category_name IS NULL'),
            'items_total': scalar(conn, 'SELECT COUNT(*) FROM OrderItems')}
        save_json(target / 'environment.json', {'started_at_utc': utc_now(), 'version': scalar(conn, 'SELECT VERSION()'),
                  'method': {'repetitions': REPS, 'warmups_per_visit': WARMUPS, 'seed': SEED, 'designs': ['app_layout', 'with_category_index'],
                             'windows': WINDOWS, 'categories': CATEGORIES}, 'selectivity': selectivity})
        try:
            for rep in range(REPS):
                designs = ['app_layout', 'with_category_index']; rng.shuffle(designs)
                for design in designs:
                    set_index(conn, design == 'with_category_index')
                    conds = [(w, c) for w in WINDOWS for c in CATEGORIES]; rng.shuffle(conds)
                    for w, cat in conds:
                        s, e = WINDOWS[w]; sql, args = q3(s, e, 'delivered', cat); g = golden[f'Q3 {s} {e} {cat}']
                        for _ in range(WARMUPS):
                            if digest(query(conn, sql, args)) != g: raise AssertionError('warm-up result')
                        t0 = time.perf_counter_ns(); rows = query(conn, sql, args); ms = (time.perf_counter_ns() - t0) / 1e6
                        h = digest(rows)
                        if h != g: raise AssertionError('timed result')
                        raw.append({'experiment': 'Q3cat', 'window': w, 'variant': f'{design}|{cat}', 'repeat': rep + 1,
                                    'milliseconds': ms, 'returned_rows': len(rows), 'result_sha256': h,
                                    'tree': next(iter(query(conn, 'EXPLAIN FORMAT=TREE ' + sql, args)[0].values()))})
                print('round', rep + 1, 'of', REPS, flush=True)
            for design in ['app_layout', 'with_category_index']:
                set_index(conn, design == 'with_category_index')
                for w in WINDOWS:
                    for cat in CATEGORIES:
                        s, e = WINDOWS[w]; sql, args = q3(s, e, 'delivered', cat)
                        plans.append({'design': design, 'window': w, 'category': cat, 'sql': sql, 'parameters': args, **plan(conn, sql, args)})
        finally:
            set_index(conn, False)
    summary = summarize(raw, ('experiment', 'window', 'variant'))
    save_json(target / 'raw_timings.json', raw); save_json(target / 'summary.json', summary); save_json(target / 'plans.json', plans)
    with (target / 'timings.csv').open('w', newline='') as f:
        cols = [k for k in raw[0] if k != 'tree']
        wr = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore'); wr.writeheader(); wr.writerows(raw)
    save_json(target / 'completion.json', {'completed_at_utc': utc_now(), 'timed_runs': len(raw), 'cells': len(summary),
                                           'all_results_match_independent_csv': True, 'category_index_dropped_after_run': True})
    (EVIDENCE / 'latest_q3_category.txt').write_text(str(target.relative_to(ROOT)) + '\n')
    print('Completed:', target, 'runs:', len(raw))

if __name__ == '__main__': run()
