# Olist Order & Payment Records — a MySQL Query-Processing Study

**DSCI 551 (Fall 2026) course project · Yue Yin (individual project)**

This repository contains the code, data and evidence for a six-table MySQL 8.4 database built from the public
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).
It also has a four-query application workload, a Streamlit interface, and controlled physical-design and
query-processing experiments. The final report is in [`report/`](report/).

| | |
| --- | --- |
| Database | MySQL 8.4.7 / InnoDB, 6 tables, **451,464 rows**, 5 foreign keys |
| Workload | Q1 order search · Q2 payment-method summary · Q3 seller–category ranking · Q4 item-vs-payment reconciliation |
| Correctness | Every query result checked against an independent pure-Python recomputation from the raw CSVs (36 cases) |
| Index experiments | Q1: 4 index designs × 4 conditions; Q2: 4 designs × 6 conditions; 10 timed runs each (400 runs) |
| Processing experiments | S1 sort-buffer size → external merge sort (Q3); S2 join algorithms × selectivity (Q2) and hash-join memory; S3 Q4 window push-down; Q2 histogram / covering-index follow-up; B+ tree shape of every index |
| Timed runs | 1,570 in total, every result checked against the reference hashes |
| Application indexes | `Orders(order_status, order_purchase_timestamp)`, `Orders(order_purchase_timestamp)`, covering `Payments(payment_type, order_id, payment_value)` |
| Interface | Streamlit app (`app/app.py`) that runs live, parameterized SQL against MySQL |

## Repository map

| Path | What it holds |
| --- | --- |
| `report/` | Final report (PDF and Word); `make_figures.py` redraws Figures 3–5 from the evidence |
| `proposal/` | Phase I proposal |
| `data/raw/` | The 7 unchanged publisher CSV files the database uses (CC BY-NC-SA 4.0, see `DATA_SOURCE.md`) |
| `data/source/official_source_manifest.json` | Publisher URL, archive hash and SHA-256 of every source file |
| `app/sql/schema.sql` | DDL: types, primary/foreign/unique keys, CHECK constraints |
| `app/loader.py` | Hash check → strict parsing → key/FK pre-validation → transactional load |
| `app/queries.py` | The four parameterized workload queries (Q1–Q4) and order-detail lookups |
| `app/verify.py` | Independent CSV recomputation (integer cents) compared row-by-row with MySQL output |
| `app/experiments.py` | Formal Q1/Q2 index-design matrix (randomized order, warm-up, 10 reps, plans per run) |
| `app/supplementary.py` | Sorting, join-algorithm and Q4 rewrite experiments (no DDL; hints / session variables only) |
| `app/q3_category.py` | Q3 category-index experiment (creates one candidate index on Products and always drops it) |
| `app/q2_followup.py` | Q2 follow-up: `payment_type` histogram and covering index against the credit-card regression; led to adopting the covering index |
| `app/join_memory.py` | Forced hash join with `join_buffer_size` from 256 KiB to 64 MiB: when it partitions to disk and what that costs |
| `app/index_stats.py` | B+ tree height (from each root page) and leaf/total page counts of every index (read-only) |
| `app/live_compare.py` | Small before/after index comparison used in the live demo |
| `app/app.py`, `app/demo_pages.py` | Streamlit interface, five pages: acquisition → database → queries → physical design → query processing |
| `app/tests/`, `app/ui_tests.py`, `app/acceptance.py` | Unit tests, interface tests against the real DB, final acceptance checks |
| `app/evidence/` | Evidence written by the scripts: load reports, correctness hashes, raw timings, every EXPLAIN / EXPLAIN ANALYZE, optimizer traces |

Formal results: `app/evidence/experiments/20261120T094934Z/` (index matrix) and the folder named in
`app/evidence/latest_supplementary.txt` (sorting / joins / Q4), `app/evidence/latest_q3_category.txt` (Q3 category index), `app/evidence/latest_q2_followup.txt` (Q2 follow-up), `app/evidence/latest_join_memory.txt` (hash join by join memory) and `app/evidence/latest_index_stats.txt` (B+ tree shape). Each folder has `environment.json`,
`raw_timings.json`/`timings.csv`, `summary.json` (median, IQR, min/max), `plans.json` and `completion.json`.

## Reproduce

Requirements: Python 3.11 and MySQL 8.4 (8.0.18+ also works for the queries; plan details can differ by version).

### Option A — any OS, your own MySQL server (simplest for grading)

```bash
cd app
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
export OLIST_DB_HOST=127.0.0.1 OLIST_DB_PORT=3306 OLIST_DB_USER=root OLIST_DB_PASSWORD='your-password'
.venv/bin/python loader.py          # creates database olist_demo and loads 451,464 rows (well under a minute on a laptop)
.venv/bin/python verify.py          # 36 independent correctness cases
.venv/bin/python -m streamlit run app.py
```

The loader refuses to overwrite an existing `olist_demo` database. Use an account that can create a database.
The interface uses the same account in this mode.

### Option B — Apple Silicon macOS, fully isolated local server

```bash
cd app
python3 setup_demo.py      # venv + official MySQL 8.4.7 archive (MD5-checked) + private server + load + verify
./start_demo.command       # http://127.0.0.1:8551
```

This server listens only on a private Unix socket. It never touches a system MySQL installation.

### Re-run the evidence (in `app/`, one at a time, nothing else using the DB)

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python verify.py
.venv/bin/python experiments.py      # a few minutes; creates/drops only the allow-listed candidate indexes, then restores the app layout
.venv/bin/python supplementary.py    # a few minutes; switches to the original (payment_type, order_id) index for the run, then restores the app layout
.venv/bin/python q3_category.py      # about a minute; adds and then drops ix_exp_category on Products
.venv/bin/python q2_followup.py      # a few minutes; swaps Payments indexes / histogram, then restores the app layout (covering index)
.venv/bin/python join_memory.py      # about a minute; varies join_buffer_size per session, switches to the original Payments index for the run, then restores the app layout
.venv/bin/python index_stats.py      # seconds; read-only (briefly locks each table with FLUSH TABLES ... FOR EXPORT)
.venv/bin/python ui_tests.py
.venv/bin/python acceptance.py
```

Timings depend on hardware. The report interprets plans, row counts, loops and status counters, and treats
millisecond differences of a few percent as ties.

## The four queries

| Query | Question it answers | Result grain |
| --- | --- | --- |
| Q1 | Which orders with status *s* were purchased in window *[start, end)*? Newest 50 first, optional customer state | one order |
| Q2 | For orders purchased in the window, how many payment records, distinct orders and how much money per payment method? | one payment method |
| Q3 | Which seller–category combinations sold the most merchandise (price, freight separate) in the window? | seller × category |
| Q4 | Which orders in the window have missing items/payments, or item charges that differ from payments by > 0.01 BRL? | one flagged order |

## Data and license

Data © Olist, published under CC BY-NC-SA 4.0. The CSVs here are unchanged copies of 7 of the 9 publisher files
(the geolocation and review files are not used by this schema). Code and documentation were written for this
course project.
