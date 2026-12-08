"""Small on-stage Q1 comparison, separate from the formal repeated experiment."""
import json
import statistics
import time
from db import ROOT,EVIDENCE,connect,query,save_json,utc_now
from experiments import CANDIDATES,set_design,plan,indexes
from queries import q1
from verify import digest

def run():
    sql,args=q1('2018-02-01','2018-03-01','canceled')
    golden=next(r['result_sha256'] for r in json.loads((EVIDENCE/'correctness.json').read_text())['cases'] if r['name']=='Q1 2018-02-01 2018-03-01 canceled None')
    results=[]
    with connect() as c:
        previous=[name for name,(table,_) in CANDIDATES.items() if any(r['Key_name']==name for r in query(c,f'SHOW INDEX FROM {table}'))]
        try:
            for name,design in [('baseline',[]),('status_purchase',['ix_exp_status_purchase'])]:
                set_design(c,design)
                for _ in range(2): query(c,sql,args)
                samples=[]
                for _ in range(10):
                    t0=time.perf_counter_ns(); rows=query(c,sql,args);samples.append((time.perf_counter_ns()-t0)/1e6)
                    assert digest(rows)==golden
                results.append({'design':name,'returned_rows':len(rows),'median_ms':statistics.median(samples),
                 'min_ms':min(samples),'max_ms':max(samples),'raw_ms':samples,'result_sha256':digest(rows),**plan(c,sql,args)})
        finally: set_design(c,previous)
        restored=[name for name,(table,_) in CANDIDATES.items() if any(r['Key_name']==name for r in query(c,f'SHOW INDEX FROM {table}'))]
        if set(restored)!=set(previous): raise AssertionError('Index restoration failed')
    evidence={'recorded_at_utc':utc_now(),'purpose':'On-stage Q1 before/after; fixed presentation order, separate from formal trials','results':results,'restored_indexes':restored}
    save_json(EVIDENCE/'live_comparison.json',evidence)
    return evidence

if __name__=='__main__':
    for r in run()['results']: print(r['design'],r['median_ms'])
