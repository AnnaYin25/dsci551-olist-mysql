"""Hash join memory: when does MySQL's hash join stop spilling to disk?

The F.4 join experiment (supplementary.py, S2) used the default join_buffer_size of 256 KiB. With that
buffer the hash table on the filtered Orders does not fit, and MySQL writes both inputs to chunk files
on disk (a partitioned hash join). This script repeats the forced hash join of S2 for join_buffer_size
from 256 KiB to 64 MiB, with the index nested loop (Orders outer) as the reference, and counts the
temporary files each execution creates.

It runs on the index layout of the S2 run (original Payments index) and restores the app layout at
the end. Every result is checked against the independent CSV reference.
"""
import csv
import json
import random
import time
from datetime import datetime, timezone
from db import EVIDENCE, ROOT, connect, query, save_json, scalar, utc_now
from experiments import set_design, MEASURED_LAYOUT, APP_LAYOUT
from supplementary import WINDOWS, REPS, WARMUPS, STATUS_KEYS, q2_join, plan, summarize
from verify import digest

SEED = 5512030
JOIN_BUFFERS = [262144, 1048576, 4194304, 16777216, 67108864]   # 256 KiB (server default) .. 64 MiB
KEYS = STATUS_KEYS + ('Created_tmp_files',)
CELLS = ([('hash_join', w, b) for w in WINDOWS for b in JOIN_BUFFERS] +
         [('inlj_orders_outer', w, 262144) for w in WINDOWS])

def status(conn):
    rows = query(conn, 'SHOW SESSION STATUS WHERE Variable_name IN (' + ','.join(['%s'] * len(KEYS)) + ')', KEYS)
    return {r['Variable_name']: int(r['Value']) for r in rows}

def timed(conn, sql, args, golden_hash, label):
    for _ in range(WARMUPS):
        if digest(query(conn, sql, args)) != golden_hash: raise AssertionError('Wrong warm-up result ' + label)
    before = status(conn)
    t0 = time.perf_counter_ns(); rows = query(conn, sql, args); ms = (time.perf_counter_ns() - t0) / 1e6
    after = status(conn)
    if digest(rows) != golden_hash: raise AssertionError('Wrong timed result ' + label)
    return ms, len(rows), digest(rows), {k: after[k] - before[k] for k in KEYS}

def run():
    golden = {c['name']: c['result_sha256'] for c in json.loads((EVIDENCE / 'correctness.json').read_text())['cases']}
    target = EVIDENCE / 'join_memory' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    rng = random.Random(SEED)
    raw, plans = [], []
    with connect() as conn:
        set_design(conn, MEASURED_LAYOUT)
        try:
            save_json(target / 'environment.json', {'started_at_utc': utc_now(), 'version': scalar(conn, 'SELECT VERSION()'),
                      'method': {'repetitions': REPS, 'warmups_per_cell_visit': WARMUPS, 'seed': SEED, 'windows': WINDOWS,
                                 'join_buffer_sizes': JOIN_BUFFERS, 'index_layout': MEASURED_LAYOUT,
                                 'timing': 'perf_counter_ns around execute + full fetch; counters read outside the timed interval'},
                      'variables': query(conn, "SHOW VARIABLES WHERE Variable_name IN ('join_buffer_size','sort_buffer_size','innodb_buffer_pool_size','tmpdir')")})
            # Plan-shape guard: the hints must give a hash join (Payments probe) / a nested loop (Orders outer).
            for strategy, w, b in CELLS:
                query(conn, 'SET SESSION join_buffer_size=%s', (b,))
                tree = plan(conn, *q2_join(w, strategy))['tree']
                op = 'Inner hash join' if strategy == 'hash_join' else 'Nested loop inner join'
                if op not in tree: raise AssertionError(f'{strategy} {w} {b}: {tree}')
            for rep in range(REPS):
                order = CELLS[:]; rng.shuffle(order)
                for strategy, w, b in order:
                    query(conn, 'SET SESSION join_buffer_size=%s', (b,))
                    s, e = WINDOWS[w]; sql, args = q2_join(w, strategy)
                    ms, n, h, d = timed(conn, sql, args, golden[f'Q2 {s} {e} None'], f'{strategy} {w} {b}')
                    raw.append({'experiment': 'join_memory', 'window': w, 'variant': f'{strategy}|{b}', 'repeat': rep + 1,
                                'milliseconds': ms, 'returned_rows': n, 'result_sha256': h, **d})
                print('round', rep + 1, 'of', REPS, flush=True)
            for strategy, w, b in CELLS:
                query(conn, 'SET SESSION join_buffer_size=%s', (b,))
                sql, args = q2_join(w, strategy)
                plans.append({'strategy': strategy, 'window': w, 'join_buffer_size': b, 'sql': sql, 'parameters': args, **plan(conn, sql, args)})
        finally:
            query(conn, 'SET SESSION join_buffer_size=DEFAULT')
            set_design(conn, APP_LAYOUT)
            restored = {r['Key_name'] for r in query(conn, 'SHOW INDEX FROM Payments')}
    if restored != {'PRIMARY', 'ix_exp_method_cover'}: raise AssertionError(f'App layout not restored: {restored}')
    summary = summarize(raw, ('experiment', 'window', 'variant'))
    for c in summary:   # attach the (constant) counters of each cell
        rows = [r for r in raw if (r['window'], r['variant']) == (c['window'], c['variant'])]
        c['created_tmp_files'] = sorted({r['Created_tmp_files'] for r in rows})
        c['handler_read_rnd_next'] = sorted({r['Handler_read_rnd_next'] for r in rows})
        c['handler_read_key'] = sorted({r['Handler_read_key'] for r in rows})
    save_json(target / 'raw_timings.json', raw); save_json(target / 'summary.json', summary); save_json(target / 'plans.json', plans)
    with (target / 'timings.csv').open('w', newline='') as f:
        wr = csv.DictWriter(f, fieldnames=list(raw[0])); wr.writeheader(); wr.writerows(raw)
    save_json(target / 'completion.json', {'completed_at_utc': utc_now(), 'timed_runs': len(raw), 'cells': len(summary),
                                           'all_results_match_independent_csv': True, 'app_layout_restored': True})
    (EVIDENCE / 'latest_join_memory.txt').write_text(str(target.relative_to(ROOT)) + '\n')
    print('Completed:', target, 'runs:', len(raw))

if __name__ == '__main__': run()
