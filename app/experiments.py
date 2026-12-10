"""Controlled Q1/Q2 trials: fixed results, retained constraints, rotating designs."""
import csv
import hashlib
import json
import os
import platform
import random
import re
import statistics
import time
from datetime import datetime,timezone
from db import ROOT,EVIDENCE,TABLES,connect,query,scalar,save_json,utc_now
from queries import q1,q2,q3,q4
from verify import digest

CANDIDATES={
 'ix_exp_purchase':('Orders','order_purchase_timestamp'),
 'ix_exp_status_purchase':('Orders','order_status, order_purchase_timestamp'),
 'ix_exp_purchase_status':('Orders','order_purchase_timestamp, order_status'),
 'ix_exp_method_order':('Payments','payment_type, order_id'),
 'ix_exp_method_cover':('Payments','payment_type, order_id, payment_value')}
# Application layout. The Payments index was (payment_type, order_id) during the formal and supplementary
# trials; the Q2 follow-up (q2_followup.py) showed the covering version is faster in every cell, so it was adopted.
MEASURED_LAYOUT=['ix_exp_status_purchase','ix_exp_purchase','ix_exp_method_order']
APP_LAYOUT=['ix_exp_status_purchase','ix_exp_purchase','ix_exp_method_cover']
DESIGNS={
 'Q1':{'baseline':[], 'purchase':['ix_exp_purchase'], 'status_purchase':['ix_exp_status_purchase'], 'purchase_status':['ix_exp_purchase_status']},
 'Q2':{'baseline':[], 'purchase':['ix_exp_purchase'], 'method_order':['ix_exp_method_order'], 'both':['ix_exp_purchase','ix_exp_method_order']}}
WINDOWS={'narrow':('2018-02-01','2018-03-01'),'wide':('2018-01-01','2018-07-01')}

def indexes(conn):
    return {t:query(conn,f'SHOW INDEX FROM {t}') for t in TABLES}

def set_design(conn,names):
    # This allow-list is the only set of indexes the experiment may remove.
    existing={(t,r['Key_name']) for t in ['Orders','Payments'] for r in query(conn,f'SHOW INDEX FROM {t}')}
    for name,(table,cols) in CANDIDATES.items():
        if (table,name) in existing and name not in names: query(conn,f'ALTER TABLE {table} DROP INDEX {name}')
        if name in names and (table,name) not in existing: query(conn,f'CREATE INDEX {name} ON {table} ({cols})')
    for table in ['Orders','Payments']: query(conn,f'ANALYZE TABLE {table}')
    for t in TABLES:
        keys={r['Key_name'] for r in query(conn,f'SHOW INDEX FROM {t}')}
        required={'PRIMARY'} | ({'uq_orders_customer'} if t=='Orders' else {'ix_items_product','ix_items_seller'} if t=='OrderItems' else set())
        if not required<=keys: raise AssertionError(f'Required index lost: {t} {keys}')

def sizes(conn):
    query(conn,'SET SESSION information_schema_stats_expiry=0')
    return {'tables':query(conn,'''SELECT TABLE_NAME, ENGINE, TABLE_ROWS AS estimated_rows,
 DATA_LENGTH, INDEX_LENGTH, DATA_FREE FROM information_schema.TABLES
 WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME'''),
 'indexes':query(conn,'''SELECT table_name,index_name,stat_value AS pages,
 stat_value * @@innodb_page_size AS bytes FROM mysql.innodb_index_stats
 WHERE database_name=DATABASE() AND stat_name='size' ORDER BY table_name,index_name''')}

def plan(conn,sql,args):
    tree=next(iter(query(conn,'EXPLAIN FORMAT=TREE '+sql,args)[0].values()))
    actual=next(iter(query(conn,'EXPLAIN ANALYZE '+sql,args)[0].values()))
    traditional=query(conn,'EXPLAIN FORMAT=TRADITIONAL '+sql,args)
    nodes=[]
    for line in actual.splitlines():
        m=re.search(r'actual time=([\d.]+)\.\.([\d.]+) rows=([\d.e+]+) loops=(\d+)',line)
        if m: nodes.append({'operation':line.split('(cost=')[0].strip(),'first_row_ms':float(m[1]),'last_row_ms':float(m[2]),'actual_rows_per_loop':float(m[3]),'loops':int(m[4])})
    return {'tree':tree,'analyze':actual,'traditional':traditional,'actual_nodes':nodes}

def conditions(q):
    return [(w,p) for w in WINDOWS for p in (['delivered','canceled'] if q=='Q1' else [None,'credit_card','voucher'])]

def statement(q,w,p): return (q1 if q=='Q1' else q2)(*WINDOWS[w],p)

def run():
    correctness=json.loads((EVIDENCE/'correctness.json').read_text())
    golden={r['name']:r['result_sha256'] for r in correctness['cases']}
    target=EVIDENCE/'experiments'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target.mkdir(parents=True)
    rng=random.Random(5512026)
    raw=[]; plans=[]; orders=[]; round_plans=[]
    with connect() as conn:
        if not scalar(conn,'SELECT VERSION()').startswith('8.4.'): raise RuntimeError('Formal experiment requires MySQL 8.4')
        env={'started_at_utc':utc_now(),'version':scalar(conn,'SELECT VERSION()'),'python':platform.python_version(),
         'platform':platform.platform(),'machine':platform.machine(),'cpu_count':os.cpu_count(),
         'variables':query(conn,"SHOW VARIABLES WHERE Variable_name IN ('innodb_buffer_pool_size','innodb_page_size','innodb_buffer_pool_instances','sort_buffer_size','join_buffer_size','tmp_table_size','max_heap_table_size','optimizer_switch','sql_mode','character_set_server','collation_server','lower_case_table_names','innodb_stats_persistent','innodb_stats_persistent_sample_pages','innodb_adaptive_hash_index','version_compile_machine')"),
         'counts':{t:scalar(conn,f'SELECT COUNT(*) FROM {t}') for t in TABLES},
         'method':{'repetitions':10,'warmups_per_design_visit':2,'seed':5512026,
          'timing':'perf_counter_ns around cursor execute + full fetch on existing Unix-socket connection; excludes DDL, ANALYZE TABLE, EXPLAIN, hash check and UI',
          'cache':'warm workload, no cache flush, no cold-disk claims; no concurrent project queries during timing',
          'plan_phase':'EXPLAIN ANALYZE collected after all timings; each timed visit has a non-executing TREE snapshot; rebuilt indexes can refresh sampled statistics',
          'order':'shuffle design order each round and condition order each visit; rebuild only changed candidate indexes; ANALYZE TABLE after switching designs',
          'limits':'single local machine; index builds and sampled statistics may influence cache and plans; close timings do not prove a universal ranking'}}
        save_json(target/'environment.json',env)
        selections=[]
        for w,(start,end) in WINDOWS.items():
            date_count=scalar(conn,'SELECT COUNT(*) FROM Orders WHERE order_purchase_timestamp >= %s AND order_purchase_timestamp < %s',(start,end))
            for status in ['delivered','canceled']:
                n=scalar(conn,'SELECT COUNT(*) FROM Orders WHERE order_purchase_timestamp >= %s AND order_purchase_timestamp < %s AND order_status=%s',(start,end,status))
                selections.append({'query':'Q1','window':w,'parameter':status,'matched_before_limit':n,'date_orders':date_count,'fraction_all_orders':n/env['counts']['Orders'],'returned_rows':min(50,n)})
            for method in [None,'credit_card','voucher']:
                sql='''SELECT COUNT(*) AS matching_payment_rows, COUNT(DISTINCT p.order_id) AS matching_orders
 FROM Orders o JOIN Payments p USING(order_id) WHERE o.order_purchase_timestamp >= %s AND o.order_purchase_timestamp < %s'''
                args=[start,end]
                if method: sql+=' AND p.payment_type=%s';args.append(method)
                r=query(conn,sql,args)[0]
                selections.append({'query':'Q2','window':w,'parameter':method,'date_orders':date_count,**r,'fraction_all_payment_rows':r['matching_payment_rows']/env['counts']['Payments']})
        save_json(target/'selectivity.json',selections)
        try:
            for q,designs in DESIGNS.items():
                for repeat in range(10):
                    names=list(designs);rng.shuffle(names);orders.append({'query':q,'repeat':repeat+1,'design_order':names})
                    for design in names:
                        set_design(conn,designs[design])
                        conds=conditions(q);rng.shuffle(conds)
                        for w,p in conds:
                            sql,args=statement(q,w,p)
                            s,e=WINDOWS[w]
                            golden_name=f'Q1 {s} {e} {p} None' if q=='Q1' else f'Q2 {s} {e} {p}'
                            for _ in range(2):
                                result=query(conn,sql,args)
                                if digest(result)!=golden[golden_name]: raise AssertionError(f'Incorrect warmup result {q} {w} {p}')
                            t0=time.perf_counter_ns(); result=query(conn,sql,args); elapsed=(time.perf_counter_ns()-t0)/1e6
                            h=digest(result)
                            if h!=golden[golden_name]: raise AssertionError(f'Incorrect timed result {q} {w} {p}')
                            raw.append({'query':q,'design':design,'window':w,'parameter':p or 'all','repeat':repeat+1,'milliseconds':elapsed,'returned_rows':len(result),'result_sha256':h})
                            round_plans.append({'query':q,'design':design,'window':w,'parameter':p or 'all','repeat':repeat+1,
                              'tree':next(iter(query(conn,'EXPLAIN FORMAT=TREE '+sql,args)[0].values()))})
                        if repeat==0:
                            save_json(target/f'physical_{q}_{design}.json',{'indexes':indexes(conn),'sizes':sizes(conn)})
                        save_json(target/'raw_timings.json',raw)
                        save_json(target/'round_plans.json',round_plans)
                        save_json(target/'run_order.json',orders)
                    print(q,'round',repeat+1,'of 10',flush=True)
            # Separate plan phase: all 400 uninstrumented timings have finished.
            # Rebuilt indexes may obtain new sampled statistics; round_plans records the plan selected in each timed visit.
            for q,designs in DESIGNS.items():
                for design,candidates in designs.items():
                    set_design(conn,candidates)
                    for w,p in conditions(q):
                        sql,args=statement(q,w,p)
                        plans.append({'query':q,'design':design,'window':w,'parameter':p or 'all','sql':sql,'parameters':args,**plan(conn,sql,args)})
                        save_json(target/'plans.json',plans)
            for q,build in [('Q3',q3),('Q4',q4)]:
                sql,args=build(*WINDOWS['narrow']);plans.append({'query':q,'design':'after_main_trials','window':'narrow','parameter':'default','sql':sql,'parameters':args,**plan(conn,sql,args)})
        finally:
            # Keep a usable application layout after both success and failure; never keep a half-switched experimental design.
            set_design(conn,APP_LAYOUT)
        summary=[]
        for q,designs in DESIGNS.items():
            for design in designs:
                for w,p in conditions(q):
                    samples=[r['milliseconds'] for r in raw if (r['query'],r['design'],r['window'],r['parameter'])==(q,design,w,p or 'all')]
                    if len(samples)!=10: raise AssertionError('Incomplete measurement cell')
                    quartiles=statistics.quantiles(samples,n=4,method='inclusive')
                    summary.append({'query':q,'design':design,'window':w,'parameter':p or 'all','n':len(samples),
                     'median_ms':statistics.median(samples),'q1_ms':quartiles[0],'q3_ms':quartiles[2], 'min_ms':min(samples),'max_ms':max(samples)})
        save_json(target/'plans.json',plans);save_json(target/'summary.json',summary);save_json(target/'run_order.json',orders)
        save_json(target/'final_layout.json',{'indexes':indexes(conn),'sizes':sizes(conn)})
        with (target/'timings.csv').open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(raw[0]));writer.writeheader();writer.writerows(raw)
        save_json(target/'completion.json',{'completed_at_utc':utc_now(),'timed_runs':len(raw),'cells':len(summary),'all_results_match_independent_csv':True})
    (EVIDENCE/'latest_experiment.txt').write_text(str(target.relative_to(ROOT))+'\n')
    print('Completed:',target, 'runs:',len(raw))

if __name__=='__main__': run()
