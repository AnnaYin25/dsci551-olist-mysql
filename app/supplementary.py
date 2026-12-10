"""Phase III supplementary experiments on the fixed demo index layout (no DDL).

S1  Sorting: Q3 under different sort_buffer_size values -> in-memory vs external merge sort.
    Plus a trace-only contrast: Q1 without its ordering index uses a LIMIT 50 priority queue.
S2  Join algorithms: Q2 (all methods) with three enforced strategies over three selectivities.
S3  Q4 materialization: original CTEs aggregate whole detail tables; rewrite restricts them to the window.

Every timed result must match the independent CSV reference hash in evidence/correctness.json.
"""
import csv
import json
import platform
import random
import re
import statistics
import time
from datetime import datetime, timezone
from db import EVIDENCE, ROOT, TABLES, connect, query, save_json, scalar, utc_now
from queries import period, q1, q2, q3, q4
from verify import digest

REPS, WARMUPS, SEED = 10, 2, 5512027
WINDOWS = {'narrow': ('2018-02-01', '2018-03-01'), 'wide': ('2018-01-01', '2018-07-01'),
           'full': ('2016-01-01', '2019-01-01')}
SORT_BUFFERS = [32768, 262144, 1048576, 4194304, 16777216, 67108864]   # 32 KiB .. 64 MiB; 256 KiB is the server default
DEMO_LAYOUT = {'Orders': {'PRIMARY', 'uq_orders_customer', 'ix_exp_status_purchase', 'ix_exp_purchase'},
               'Payments': {'PRIMARY', 'ix_exp_method_order'}}
STATUS_KEYS = ('Sort_merge_passes', 'Sort_rows', 'Sort_range', 'Sort_scan', 'Created_tmp_tables',
               'Created_tmp_disk_tables', 'Handler_read_key', 'Handler_read_next', 'Handler_read_prev',
               'Handler_read_rnd_next', 'Handler_read_first')

# ---------- statement builders ----------
def q2_join(window, strategy):
    """Same Q2 text and output; only optimizer hints / join-index visibility differ."""
    sql, args = q2(*WINDOWS[window])
    if strategy == 'inlj_orders_outer':      # range on Orders, PK lookup into Payments per order
        hint = '/*+ JOIN_ORDER(o, p) NO_BNL(o, p) */'
        sql = sql.replace('SELECT p.payment_type', f'SELECT {hint} p.payment_type', 1)
    elif strategy == 'inlj_payments_outer':  # scan Payments, PK lookup into Orders, filter purchase time
        hint = '/*+ JOIN_ORDER(p, o) NO_BNL(o, p) */'
        sql = sql.replace('SELECT p.payment_type', f'SELECT {hint} p.payment_type', 1)
    elif strategy == 'hash_join':            # build hash table on filtered Orders, probe with a Payments scan
        hint = '/*+ JOIN_ORDER(o, p) BNL(o, p) */'
        sql = sql.replace('SELECT p.payment_type', f'SELECT {hint} p.payment_type', 1)
        sql = sql.replace('JOIN Payments p ON', 'JOIN Payments p IGNORE INDEX FOR JOIN (PRIMARY) ON', 1)
    else:
        raise ValueError(strategy)
    return sql, args

EXPECTED_JOIN = {'inlj_orders_outer': ('Nested loop inner join', 'o'),
                 'inlj_payments_outer': ('Nested loop inner join', 'p'),
                 'hash_join': ('Inner hash join', 'p')}   # for hash join: the probe (first) input

def q4_pushdown(start, end):
    """Equivalent Q4: restrict both per-order aggregates to the requested purchase window first."""
    start, end = period(start, end)
    return '''WITH target AS (
 SELECT order_id, order_status, order_purchase_timestamp FROM Orders
 WHERE order_purchase_timestamp >= %s AND order_purchase_timestamp < %s
), item_totals AS (
 SELECT i.order_id, COUNT(*) AS item_records, SUM(i.price+i.freight_value) AS item_charge_brl
 FROM target t JOIN OrderItems i ON i.order_id=t.order_id GROUP BY i.order_id
), payment_totals AS (
 SELECT p.order_id, COUNT(*) AS payment_records, SUM(p.payment_value) AS payment_amount_brl
 FROM target t JOIN Payments p ON p.order_id=t.order_id GROUP BY p.order_id
)
SELECT o.order_id, o.order_status, o.order_purchase_timestamp,
 i.item_records, p.payment_records, i.item_charge_brl, p.payment_amount_brl,
 i.item_charge_brl-p.payment_amount_brl AS difference_brl,
 CASE WHEN i.order_id IS NULL AND p.order_id IS NULL THEN 'Missing items and payments'
      WHEN i.order_id IS NULL THEN 'Missing items'
      WHEN p.order_id IS NULL THEN 'Missing payments'
      ELSE 'Amount difference > 0.01 BRL' END AS check_reason
FROM target o LEFT JOIN item_totals i ON i.order_id=o.order_id
LEFT JOIN payment_totals p ON p.order_id=o.order_id
WHERE (i.order_id IS NULL OR p.order_id IS NULL OR ABS(i.item_charge_brl-p.payment_amount_brl)>0.01)
ORDER BY (i.order_id IS NULL OR p.order_id IS NULL) DESC,
 ABS(i.item_charge_brl-p.payment_amount_brl) DESC, o.order_id''', (start, end)

# ---------- helpers ----------
def status(conn):
    rows = query(conn, 'SHOW SESSION STATUS WHERE Variable_name IN (' + ','.join(['%s'] * len(STATUS_KEYS)) + ')', STATUS_KEYS)
    return {r['Variable_name']: int(r['Value']) for r in rows}

def delta(before, after):
    return {k: after[k] - before[k] for k in STATUS_KEYS}

def plan(conn, sql, args):
    return {'tree': next(iter(query(conn, 'EXPLAIN FORMAT=TREE ' + sql, args)[0].values())),
            'analyze': next(iter(query(conn, 'EXPLAIN ANALYZE ' + sql, args)[0].values()))}

def filesort_trace(conn, sql, args):
    """Run once with the optimizer trace on and return every filesort_summary / priority-queue decision."""
    query(conn, "SET SESSION optimizer_trace='enabled=on', optimizer_trace_max_mem_size=16777216, end_markers_in_json=off")
    try:
        query(conn, sql, args)
        trace = json.loads(query(conn, 'SELECT TRACE FROM information_schema.OPTIMIZER_TRACE')[0]['TRACE'])
    finally:
        query(conn, "SET SESSION optimizer_trace='enabled=off'")
    found = []
    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ('filesort_summary', 'filesort_priority_queue_optimization'): found.append({k: v})
                walk(v)
        elif isinstance(node, list):
            for v in node: walk(v)
    walk(trace)
    return found

def summarize(raw, keys):
    cells = {}
    for r in raw: cells.setdefault(tuple(r[k] for k in keys), []).append(r['milliseconds'])
    out = []
    for key, samples in cells.items():
        if len(samples) != REPS: raise AssertionError(f'Incomplete cell {key}')
        q = statistics.quantiles(samples, n=4, method='inclusive')
        out.append({**dict(zip(keys, key)), 'n': len(samples), 'median_ms': statistics.median(samples),
                    'q1_ms': q[0], 'q3_ms': q[2], 'min_ms': min(samples), 'max_ms': max(samples)})
    return out

def timed(conn, sql, args, golden_hash, label):
    for _ in range(WARMUPS):
        if digest(query(conn, sql, args)) != golden_hash: raise AssertionError('Wrong warm-up result ' + label)
    before = status(conn)
    t0 = time.perf_counter_ns(); rows = query(conn, sql, args); ms = (time.perf_counter_ns() - t0) / 1e6
    after = status(conn)
    h = digest(rows)
    if h != golden_hash: raise AssertionError('Wrong timed result ' + label)
    return ms, len(rows), h, delta(before, after)

# ---------- main ----------
def run():
    # The reported supplementary run used the original Payments index; switch to it, then restore the app layout.
    from experiments import set_design, MEASURED_LAYOUT, APP_LAYOUT
    with connect() as conn: set_design(conn, MEASURED_LAYOUT)
    try: return _run()
    finally:
        with connect() as conn: set_design(conn, APP_LAYOUT)

def _run():
    golden = {c['name']: c['result_sha256'] for c in json.loads((EVIDENCE / 'correctness.json').read_text())['cases']}
    target = EVIDENCE / 'supplementary' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    rng = random.Random(SEED)
    with connect() as conn:
        layout = {t: {r['Key_name'] for r in query(conn, f'SHOW INDEX FROM {t}')} for t in DEMO_LAYOUT}
        if layout != DEMO_LAYOUT: raise RuntimeError(f'Expected the demo index layout, found {layout}')
        default_sort = int(scalar(conn, 'SELECT @@session.sort_buffer_size'))
        env = {'started_at_utc': utc_now(), 'version': scalar(conn, 'SELECT VERSION()'), 'python': platform.python_version(),
               'platform': platform.platform(), 'index_layout': {k: sorted(v) for k, v in layout.items()},
               'counts': {t: scalar(conn, f'SELECT COUNT(*) FROM {t}') for t in TABLES},
               'variables': query(conn, "SHOW VARIABLES WHERE Variable_name IN ('innodb_buffer_pool_size','sort_buffer_size','join_buffer_size','tmp_table_size','max_heap_table_size','internal_tmp_mem_storage_engine','temptable_max_ram','optimizer_switch')"),
               'method': {'repetitions': REPS, 'warmups_per_cell_visit': WARMUPS, 'seed': SEED, 'windows': WINDOWS,
                          'timing': 'perf_counter_ns around execute + full fetch on an existing Unix-socket connection; status counters, plans and traces are read outside the timed interval',
                          'order': 'cells shuffled within each repetition round; no DDL during the run; demo index layout fixed',
                          'correctness': 'every warm-up and timed result hash must equal the independent CSV reference'}}
        save_json(target / 'environment.json', env)

        cells = ([('S1', w, b) for w in WINDOWS for b in SORT_BUFFERS] +
                 [('S2', w, s) for w in WINDOWS for s in EXPECTED_JOIN] +
                 [('S3', w, v) for w in WINDOWS for v in ('original', 'window_pushdown')])

        def statement(exp, w, var):
            s, e = WINDOWS[w]
            if exp == 'S1': return (*q3(s, e), f'Q3 {s} {e} None')
            if exp == 'S2': return (*q2_join(w, var), f'Q2 {s} {e} None')
            build = q4 if var == 'original' else q4_pushdown
            return (*build(s, e), f'Q4 {s} {e}')

        # Plan-shape guard for S2 before any timing: the hints must produce the intended algorithm.
        for w in WINDOWS:
            for strategy, (op, access) in EXPECTED_JOIN.items():
                tree = plan(conn, *q2_join(w, strategy))['tree']
                first = re.search(r'(?:scan|lookup) on (\w+)', tree.split(op, 1)[1]) if op in tree else None
                if not first or first.group(1) != access:
                    raise AssertionError(f'S2 {w} {strategy} did not produce {op}: {tree}')

        raw = []
        try:
            for rep in range(REPS):
                order = cells[:]; rng.shuffle(order)
                for exp, w, var in order:
                    query(conn, 'SET SESSION sort_buffer_size=%s', (var if exp == 'S1' else default_sort,))
                    sql, args, gname = statement(exp, w, var)
                    ms, n, h, d = timed(conn, sql, args, golden[gname], f'{exp} {w} {var}')
                    raw.append({'experiment': exp, 'window': w, 'variant': str(var), 'repeat': rep + 1,
                                'milliseconds': ms, 'returned_rows': n, 'result_sha256': h, **d})
                save_json(target / 'raw_timings.json', raw)
                print('round', rep + 1, 'of', REPS, flush=True)

            # Plan / trace phase after all timings.
            plans, traces = [], []
            for exp, w, var in cells:
                query(conn, 'SET SESSION sort_buffer_size=%s', (var if exp == 'S1' else default_sort,))
                sql, args, _ = statement(exp, w, var)
                plans.append({'experiment': exp, 'window': w, 'variant': str(var), 'sql': sql, 'parameters': args, **plan(conn, sql, args)})
                if exp == 'S1':
                    traces.append({'experiment': exp, 'window': w, 'sort_buffer_size': var, 'filesort': filesort_trace(conn, sql, args)})
            # Trace-only contrast: Q1 (LIMIT 50) with its ordering indexes hidden -> top-N priority queue.
            for buf in (32768, default_sort):
                query(conn, 'SET SESSION sort_buffer_size=%s', (buf,))
                for w in WINDOWS:
                    sql, args = q1(*WINDOWS[w], 'delivered')
                    sql = sql.replace('FROM Orders o', 'FROM Orders o IGNORE INDEX (ix_exp_status_purchase, ix_exp_purchase)', 1)
                    s, e = WINDOWS[w]
                    if digest(query(conn, sql, args)) != golden[f'Q1 {s} {e} delivered None']: raise AssertionError('Q1 trace result')
                    before = status(conn); query(conn, sql, args); d = delta(before, status(conn))
                    traces.append({'experiment': 'S1-Q1-limit', 'window': w, 'sort_buffer_size': buf, 'status_delta': d,
                                   'filesort': filesort_trace(conn, sql, args), **plan(conn, sql, args)})
        finally:
            query(conn, 'SET SESSION sort_buffer_size=%s', (default_sort,))

        summary = summarize(raw, ('experiment', 'window', 'variant'))
        counters = {}
        for r in raw:
            counters.setdefault((r['experiment'], r['window'], r['variant']), {k: r[k] for k in STATUS_KEYS})
        for s in summary: s['status_delta_first_timed_run'] = counters[(s['experiment'], s['window'], s['variant'])]
        save_json(target / 'raw_timings.json', raw); save_json(target / 'summary.json', summary)
        save_json(target / 'plans.json', plans); save_json(target / 'sort_traces.json', traces)
        with (target / 'timings.csv').open('w', newline='') as f:
            wr = csv.DictWriter(f, fieldnames=list(raw[0])); wr.writeheader(); wr.writerows(raw)
        save_json(target / 'completion.json', {'completed_at_utc': utc_now(), 'timed_runs': len(raw), 'cells': len(summary),
                                               'all_results_match_independent_csv': True})
    (EVIDENCE / 'latest_supplementary.txt').write_text(str(target.relative_to(ROOT)) + '\n')
    print('Completed:', target, 'runs:', len(raw))

if __name__ == '__main__': run()
