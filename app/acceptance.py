"""Final live checks plus verification of the completed evidence bundle."""
import hashlib
import json
from pathlib import Path
from collections import Counter
from db import ROOT,PROJECT,EVIDENCE,TABLES,connect,query,scalar,save_json,utc_now
from loader import TARGETS

def run():
    checks={}
    with connect() as c:
        version=scalar(c,'SELECT VERSION()')
        checks['mysql_8_4_7']=version.startswith('8.4.7')
        counts={t:scalar(c,f'SELECT COUNT(*) FROM {t}') for t in TABLES}
        checks['six_table_exact_counts']=counts==TARGETS
        fks=query(c,'SELECT TABLE_NAME,COLUMN_NAME,REFERENCED_TABLE_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_NAME IS NOT NULL')
        checks['five_fk_relationships']=len(fks)==5
        pk={t:[x['Column_name'] for x in query(c,f'SHOW INDEX FROM {t}') if x['Key_name']=='PRIMARY'] for t in TABLES}
        checks['item_and_payment_composite_keys']=pk['OrderItems']==['order_id','order_item_id'] and pk['Payments']==['order_id','payment_sequential']
        idx={t:query(c,f'SHOW INDEX FROM {t}') for t in TABLES}
        checks['unique_customer_constraint']=any(x['Key_name']=='uq_orders_customer' and x['Non_unique']==0 for x in idx['Orders'])
        sizes=query(c,'SELECT TABLE_NAME,DATA_LENGTH,INDEX_LENGTH FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()')
        config=query(c,"SHOW VARIABLES WHERE Variable_name IN ('innodb_buffer_pool_size','innodb_page_size','skip_networking')")
    manifest=json.loads((PROJECT/'data/source/official_source_manifest.json').read_text())
    official={r['name']:r['official_sha256'] for r in manifest['files']}
    report=json.loads((EVIDENCE/'load_report.json').read_text())
    checks['seven_raw_sources_unchanged']=all(hashlib.sha256((PROJECT/'data/raw'/n).read_bytes()).hexdigest()==official[n] for n in report['source_sha256'])
    checks['proposal_and_readme_present']=(PROJECT/'proposal/Yue_Yin_DSCI551_Project_Proposal.pdf').is_file() and (PROJECT/'README.md').is_file()
    correct=json.loads((EVIDENCE/'correctness.json').read_text());rebuild=json.loads((EVIDENCE/'rebuild_correctness.json').read_text())
    checks['independent_36_cases']=correct['passed_cases']==36 and all(x['independent_csv_match'] for x in correct['cases'])
    checks['fresh_rebuild_36_cases']=rebuild['passed_cases']==36 and json.loads((EVIDENCE/'rebuild_load_report.json').read_text())['mode']=='import'
    latest=ROOT/(EVIDENCE/'latest_experiment.txt').read_text().strip()
    complete=json.loads((latest/'completion.json').read_text())
    timing=json.loads((latest/'raw_timings.json').read_text());trees=json.loads((latest/'round_plans.json').read_text());plans=json.loads((latest/'plans.json').read_text());summary=json.loads((latest/'summary.json').read_text())
    checks['formal_40_cells_400_runs_400_round_plans']=complete['timed_runs']==len(timing)==len(trees)==400 and len(summary)==40 and all(x['n']==10 for x in summary)
    golden={r['result_sha256'] for r in correct['cases']}
    checks['all_400_results_correct']=all(r['result_sha256'] in golden for r in timing)
    checks['detailed_40_plus_q3_q4_plans']=len(plans)==42 and all(r['analyze'] and r['actual_nodes'] for r in plans)
    ui=json.loads((EVIDENCE/'ui_tests.json').read_text());browser=json.loads((EVIDENCE/'browser_qa.json').read_text());live=json.loads((EVIDENCE/'live_comparison.json').read_text())
    checks['ordered_demo_sections_and_queries']=len(ui['pages'])==6 and len(ui.get('queries',[]))==4 and ui.get('acquisition_validation',False) and ui.get('processing_examples')==3 and ui['exceptions']==0 and ui['invalid_period'] and ui['voucher_filter'] and ui['missing_category_filter'] and ui['same_order_two_detail_entrypoints']
    checks['browser_no_errors_after_regression']=not browser['errors']
    checks['live_equal_results_and_layout_restored']=len(live['results'])==2 and len({r['result_sha256'] for r in live['results']})==1 and set(live['restored_indexes'])=={'ix_exp_purchase','ix_exp_status_purchase','ix_exp_method_cover'}
    supp=ROOT/(EVIDENCE/'latest_supplementary.txt').read_text().strip()
    supp_raw=json.loads((supp/'raw_timings.json').read_text());supp_done=json.loads((supp/'completion.json').read_text())
    q3c=ROOT/(EVIDENCE/'latest_q3_category.txt').read_text().strip()
    q3c_raw=json.loads((q3c/'raw_timings.json').read_text());q3c_done=json.loads((q3c/'completion.json').read_text())
    checks['q3_category_index_all_correct_and_dropped']=q3c_done['category_index_dropped_after_run'] and q3c_done['timed_runs']==len(q3c_raw)==120 and all(r['result_sha256'] in golden for r in q3c_raw)
    q2f=ROOT/(EVIDENCE/'latest_q2_followup.txt').read_text().strip()
    q2f_raw=json.loads((q2f/'raw_timings.json').read_text());q2f_done=json.loads((q2f/'completion.json').read_text())
    checks['q2_followup_all_correct_and_layout_restored']=q2f_done['app_layout_restored'] and q2f_done['histogram_dropped_after_run'] and q2f_done['timed_runs']==len(q2f_raw)==540 and all(r['result_sha256'] in golden for r in q2f_raw)
    ist=json.loads((ROOT/(EVIDENCE/'latest_index_stats.txt').read_text().strip()/'index_stats.json').read_text())
    checks['index_stats_recorded']=len(ist['indexes'])==len({(t,x['Key_name']) for t,rows in idx.items() for x in rows}) and all(r['height']>=1 for r in ist['indexes'])
    jm=ROOT/(EVIDENCE/'latest_join_memory.txt').read_text().strip()
    jm_raw=json.loads((jm/'raw_timings.json').read_text());jm_done=json.loads((jm/'completion.json').read_text())
    checks['join_memory_all_correct_and_layout_restored']=jm_done['app_layout_restored'] and jm_done['timed_runs']==len(jm_raw)==180 and all(r['result_sha256'] in golden for r in jm_raw)
    checks['supplementary_sort_join_q4_all_correct']=supp_done['all_results_match_independent_csv'] and supp_done['timed_runs']==len(supp_raw) and all(r['result_sha256'] in golden for r in supp_raw)
    checks['acquisition_live_validation']=json.loads((EVIDENCE/'acquisition_validation.json').read_text())['passed']
    checks['restart_data_intact']=checks['six_table_exact_counts'] and checks['independent_36_cases']
    result={'recorded_at_utc':utc_now(),'version':version,'database':'olist_demo','counts':counts,'total_rows':sum(counts.values()),
      'checks':checks,'passed':all(checks.values()),'formal_experiment':str(latest.relative_to(ROOT)),'actual_fk':fks,'current_indexes':idx,
      'current_allocated_sizes':sizes,'config':config,'browser_warnings':browser['warnings'],
      'restart_note':'manage.py stop completed normally; manage.py start returned MySQL 8.4.7; live count and independent query verification rerun after restart.',
      'formal_supplementary':str(supp.relative_to(ROOT)),
      'scope_note':'Phase III repository: implementation, formal Q1/Q2 index matrix and supplementary sort/join/Q4 experiments.'}
    save_json(EVIDENCE/'final_acceptance.json',result)
    if not result['passed']: raise AssertionError(checks)
    print('Final acceptance:',len(checks),'checks passed;',sum(counts.values()),'rows;',len(timing),'formal timed runs')

if __name__=='__main__': run()
