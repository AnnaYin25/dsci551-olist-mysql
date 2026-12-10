"""Rebuild the report's result charts from the saved evidence (run from the repository root or anywhere)."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

REPO = Path(__file__).resolve().parents[1]
EV = REPO / 'app' / 'evidence'
OUT = Path(__file__).resolve().parent / 'figures'
OUT.mkdir(exist_ok=True)
SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600']
TEXT, TEXT2, GRID = '#191919', '#666666', '#e6e6e6'
plt.rcParams.update({'font.family': 'Times New Roman', 'font.size': 9.5, 'axes.edgecolor': '#bdbdbd', 'axes.labelcolor': TEXT2,
                     'xtick.color': TEXT2, 'ytick.color': TEXT2, 'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': 0.6, 'axes.axisbelow': True})

def load(folder, name): return json.loads((EV / folder / name).read_text())

# Figure 3: Q1 index designs (formal matrix).
formal = (EV / 'latest_experiment.txt').read_text().strip().removeprefix('evidence/')
summary = load(formal, 'summary.json')
med = {(s['design'], s['window'], s['parameter']): s['median_ms'] for s in summary if s['query'] == 'Q1'}
conds = [('narrow', 'delivered', 'Feb 2018\ndelivered'), ('narrow', 'canceled', 'Feb 2018\ncanceled'),
         ('wide', 'delivered', 'Jan–Jun 2018\ndelivered'), ('wide', 'canceled', 'Jan–Jun 2018\ncanceled')]
designs = [('baseline', 'Baseline (no extra index)'), ('purchase', 'INDEX(purchase_ts)'),
           ('status_purchase', 'INDEX(status, purchase_ts)'), ('purchase_status', 'INDEX(purchase_ts, status)')]
fig, ax = plt.subplots(figsize=(6.5, 3.0), dpi=220)
w = 0.2
for j, (d, label) in enumerate(designs):
    xs = [i + (j - 1.5) * w for i in range(len(conds))]
    ys = [med[(d, c[0], c[1])] for c in conds]
    ax.bar(xs, ys, width=w - 0.02, color=SERIES[j], label=label, edgecolor='white', linewidth=0.8)
    for x, y in zip(xs, ys):
        ax.text(x, y * 1.12, f'{y:.1f}' if y >= 10 else f'{y:.2f}', ha='center', va='bottom', fontsize=6.5, color=TEXT)
ax.set_yscale('log'); ax.set_ylim(0.2, 200)
ax.set_xticks(range(len(conds)), [c[2] for c in conds])
ax.set_ylabel('Median time, ms (log scale)')
ax.grid(axis='x', visible=False)
ax.legend(ncol=4, frameon=False, fontsize=7.5, loc='upper center', bbox_to_anchor=(0.5, 1.13))
fig.tight_layout(); fig.savefig(OUT / 'fig2_q1_index_designs.png'); plt.close(fig)

supp = (EV / 'latest_supplementary.txt').read_text().strip().removeprefix('evidence/')
S = load(supp, 'summary.json')
get = lambda e, w, v: next(s for s in S if (s['experiment'], s['window'], s['variant']) == (e, w, str(v)))

# Figure 4: Q2 join algorithms vs selectivity (S2).
share = {'narrow': 6728 / 99441 * 100, 'wide': 41187 / 99441 * 100, 'full': 100.0}
strategies = [('inlj_orders_outer', 'Index nested-loop, Orders outer (optimizer’s choice)'),
              ('hash_join', 'Hash join, default 256 KiB join buffer (partitions to disk)'),
              ('inlj_payments_outer', 'Index nested-loop, Payments outer')]
fig, ax = plt.subplots(figsize=(6.5, 3.0), dpi=220)
for j, (k, label) in enumerate(strategies):
    xs = [share[w] for w in ['narrow', 'wide', 'full']]
    ys = [get('S2', w, k)['median_ms'] for w in ['narrow', 'wide', 'full']]
    ax.plot(xs, ys, color=SERIES[j], linewidth=2, marker='o', markersize=5, label=label,
            markeredgecolor='white', markeredgewidth=1)
    # label above or below each point so neighbouring series never collide
    below = {'inlj_orders_outer': [True, True, False], 'hash_join': [False, False, True], 'inlj_payments_outer': [False, False, False]}[k]
    for i, (x, y, b) in enumerate(zip(xs, ys, below)):
        if k == 'inlj_orders_outer' and i in (0, 1):   # beside the point: near the axis / near the dashed line
            ax.annotate(f'{y:.0f}', (x, y), textcoords='offset points', xytext=(8, -3), ha='left', fontsize=7, color=TEXT)
            continue
        ax.annotate(f'{y:.0f}', (x, y), textcoords='offset points', xytext=(0, -13 if b else 6),
                    ha='center', fontsize=7, color=TEXT)
# Same forced hash join with a 16 MiB join buffer (join_memory.py): fits in memory, no partitions on disk.
jm = (EV / 'latest_join_memory.txt').read_text().strip().removeprefix('evidence/')
JM = load(jm, 'summary.json')
xs = [share[w] for w in ['narrow', 'wide', 'full']]
ys = [next(s for s in JM if (s['window'], s['variant']) == (w, 'hash_join|16777216'))['median_ms'] for w in ['narrow', 'wide', 'full']]
ax.plot(xs, ys, color=SERIES[3], linewidth=2, linestyle='--', marker='o', markersize=5, markeredgecolor='white', markeredgewidth=1,
        label='Hash join with 16 MiB join buffer (in memory; separate run)')
for i, (x, y) in enumerate(zip(xs, ys)):
    off, ha = ((-8, -3), 'right') if i == 0 else ((0, -13), 'center')
    ax.annotate(f'{y:.0f}', (x, y), textcoords='offset points', xytext=off, ha=ha, fontsize=7, color=TEXT)
ax.set_xlabel('Orders inside the purchase window (% of all 99,441 orders)')
ax.set_ylabel('Median time, ms')
ax.set_xticks([share['narrow'], share['wide'], 100], ['6.8%\n(Feb 2018)', '41.4%\n(Jan–Jun 2018)', '100%\n(2016–2018)'])
ax.set_ylim(0, 400); ax.set_xlim(-2, 106)
ax.legend(frameon=False, fontsize=7.5, loc='upper left')
fig.tight_layout(); fig.savefig(OUT / 'fig3_q2_join_algorithms.png'); plt.close(fig)

# Figure 5: Q3 sort buffer size (S1): spill vs. time, two panels.
traces = load(supp, 'sort_traces.json')
bufs = [32768, 262144, 1048576, 4194304, 16777216, 67108864]
blabels = ['32K', '256K\n(default)', '1M', '4M', '16M', '64M']
wins = [('narrow', 'Feb 2018'), ('wide', 'Jan–Jun 2018'), ('full', '2016–2018')]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.5, 2.8), dpi=220)
for j, (wk, wl) in enumerate(wins):
    chunks = []
    for b in bufs:
        t = next(x for x in traces if x['experiment'] == 'S1' and x['window'] == wk and x['sort_buffer_size'] == b)
        chunks.append([f['filesort_summary'] for f in t['filesort'] if 'filesort_summary' in f][0]['num_initial_chunks_spilled_to_disk'])
    a1.plot(range(len(bufs)), chunks, color=SERIES[j], linewidth=2, marker='o', markersize=4.5, label=wl,
            markeredgecolor='white', markeredgewidth=1)
    a1.annotate(str(chunks[0]), (0, chunks[0]), textcoords='offset points', xytext=(9, 0), va='center', fontsize=7, color=TEXT)
    times = [get('S1', wk, b)['median_ms'] for b in bufs]
    a2.plot(range(len(bufs)), times, color=SERIES[j], linewidth=2, marker='o', markersize=4.5, label=wl,
            markeredgecolor='white', markeredgewidth=1)
    a2.annotate(f'{times[0]:.0f}', (0, times[0]), textcoords='offset points', xytext=(0, 6), ha='center', fontsize=7, color=TEXT)
    a2.annotate(f'{times[-1]:.0f}', (len(bufs) - 1, times[-1]), textcoords='offset points', xytext=(0, 6), ha='center', fontsize=7, color=TEXT)
for a, title, yl in [(a1, '(a) Sorted runs spilled to disk', 'Runs spilled (grouping sort)'),
                     (a2, '(b) Whole-query time', 'Median time, ms')]:
    a.set_xticks(range(len(bufs)), blabels, fontsize=7.5); a.set_xlabel('sort_buffer_size'); a.set_ylabel(yl)
    a.set_title(title, fontsize=9, color=TEXT, loc='left'); a.grid(axis='x', visible=False)
a2.set_ylim(0, 1000)
a1.legend(frameon=False, fontsize=7.5)
fig.tight_layout(); fig.savefig(OUT / 'fig4_q3_sort_buffer.png'); plt.close(fig)
print('figures written to', OUT)
