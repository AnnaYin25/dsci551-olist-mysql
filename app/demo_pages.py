"""Presentation sections A, E and preparation; use existing source and experiment evidence."""
import csv
import json
import re
from decimal import Decimal
from datetime import datetime,timezone
from pathlib import Path
import pandas as pd
import streamlit as st
from db import ROOT,PROJECT,EVIDENCE,TABLES,save_json,utc_now
from loader import SOURCES,parse_value,read_snapshot

@st.cache_data(show_spinner=False)
def transformation_examples():
    raw=PROJECT/'data/raw'
    def records(name):
        with (raw/name).open(encoding='utf-8-sig',newline='') as f:
            yield from csv.DictReader(f)
    examples=[]
    def add(file,col,value,output,record):
        examples.append({'source_file':file,'field':col,'source_value':'(empty)' if value=='' else value,
                         'loaded_value':'NULL' if output is None else str(output),'record_id':record})
    f=SOURCES['CustomerRecords'];r=next(x for x in records(f) if x['customer_zip_code_prefix'].startswith('0'))
    col='customer_zip_code_prefix';add(f,col,r[col],parse_value(col,r[col]),r['customer_id'])
    f=SOURCES['Orders'];r=next(x for x in records(f) if x['order_approved_at']=='')
    col='order_approved_at';add(f,col,r[col],parse_value(col,r[col]),r['order_id'])
    f=SOURCES['Payments'];r=next(x for x in records(f) if Decimal(x['payment_value'])==0)
    col='payment_value';add(f,col,r[col],format(parse_value(col,r[col]),'.2f'),r['order_id'])
    translation={x['product_category_name']:x['product_category_name_english'] for x in records('product_category_name_translation.csv')}
    f=SOURCES['Products'];r=next(x for x in records(f) if x['product_category_name'] and x['product_category_name'] not in translation)
    add(f,'product_category_name → English label',r['product_category_name'],None,r['product_id'])
    return examples

def acquisition(fetch):
    st.title('Data acquisition')
    st.write('Olist Historical Order and Payment Records Query System · Source files become a validated six-table MySQL database.')
    st.header('A1 · Source and inputs')
    st.markdown('[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) · CC BY-NC-SA 4.0')
    st.write('Publisher ZIP → seven unchanged CSV inputs → Python transformation and validation → MySQL parent tables → order details')
    st.caption('Six files supply the core tables. The 71-row category translation file is a loading lookup, not a seventh business table.')
    source=json.loads((PROJECT/'data/source/official_source_manifest.json').read_text())
    files={r['name']:r for r in source['files']}
    st.dataframe(pd.DataFrame([{'input':n,'purpose':table,'source_rows':files[n]['row_count']} for table,n in SOURCES.items()]+
      [{'input':'product_category_name_translation.csv','purpose':'English category lookup','source_rows':files['product_category_name_translation.csv']['row_count']}]),width='stretch',hide_index=True,key='a_source_inputs')
    st.header('A2 · Transformations on actual source records')
    examples=transformation_examples()
    st.dataframe(pd.DataFrame(examples).drop(columns='record_id'),width='stretch',hide_index=True,key='a_transform_examples')
    st.write('Postal prefixes retain five characters; missing timestamps remain NULL; a valid zero payment remains 0.00; an untranslated category keeps its product and original name.')
    st.caption('These are real records read from the local publisher files and transformed by the actual loader logic. No example values were invented.')
    with st.expander('Locate the example records'):
        st.dataframe(pd.DataFrame(examples),width='stretch',hide_index=True,key='a_example_ids')
    st.header('A3 · Validate and load')
    st.write('Before inserting: verify all seven file hashes, parse types, reject missing required values and duplicate keys, and check all foreign-key references. Load CustomerRecords, Products and Sellers, then Orders, then OrderItems and Payments. Row inserts share a transaction; MySQL schema DDL is separate.')
    if st.button('Run source and transformation validation',type='primary'):
        with st.spinner('Checking seven source files, parsed records, keys and references…'):
            records,hashes=read_snapshot()
            counts={t:fetch(f'SELECT COUNT(*) AS n FROM {t}')[0]['n'] for t in TABLES}
            if any(len(records[t])!=counts[t] for t in TABLES): raise ValueError('Source and live database counts differ')
            result={'checked_at_utc':utc_now(),'source_sha256':hashes,'parsed_rows':{t:len(records[t]) for t in TABLES},'live_counts':counts,'passed':True,
                    'action':'Source parsing, key/reference validation and live count comparison; this button does not reimport records.'}
            save_json(EVIDENCE/'acquisition_validation.json',result)
            st.session_state['acquisition_validation']=result
    if 'acquisition_validation' in st.session_state:
        checked=st.session_state['acquisition_validation']
        st.success('All seven files match the publisher snapshot; parsing, keys and references passed; source and live database counts agree.')
        st.caption('Validation performed at '+checked['checked_at_utc']+' · existing database checked, not reloaded.')
    load=json.loads((EVIDENCE/'load_report.json').read_text());rebuild=json.loads((EVIDENCE/'rebuild_load_report.json').read_text())
    counts={t:fetch(f'SELECT COUNT(*) AS n FROM {t}')[0]['n'] for t in TABLES}
    st.metric('Live rows across six tables',f'{sum(counts.values()):,}')
    st.dataframe(pd.DataFrame([{'table':t,'CSV_rows':load['counts'][t],'live_MySQL_rows':counts[t]} for t in TABLES]),width='stretch',hide_index=True,key='a_load_counts')
    st.caption(f'A separate fresh rebuild was completed on MySQL {rebuild["version"]}, then checked with the same 36 independent CSV query cases. The demo database remains intact.')
    with st.expander('Source manifest and load reports'):
        st.dataframe(pd.DataFrame([{'source_file':k,'sha256':v} for k,v in load['source_sha256'].items()]),width='stretch',hide_index=True,key='a_source_hashes')
        st.json({'demo_database_audit':{k:load[k] for k in ['database','mode','recorded_at_utc','counts','checks'] if k in load},
                 'separate_fresh_import':{k:rebuild[k] for k in ['database','mode','recorded_at_utc','counts','checks']}})
        st.code('.venv/bin/python loader.py                 # fresh database only\n.venv/bin/python loader.py --audit-existing # existing snapshot check')

def experiment_evidence():
    p=ROOT/(EVIDENCE/'latest_experiment.txt').read_text().strip()
    return p,json.loads((p/'plans.json').read_text()),json.loads((p/'round_plans.json').read_text())

def processing():
    st.title('Query processing')
    st.write('Explain how MySQL performs the work observed in section D, using the actual operators and row counts.')
    st.caption('Saved MySQL 8.4.7 EXPLAIN ANALYZE, collected after formal timing. Read each tree from the bottom upward. Timed-round TREE snapshots are shown separately where plans varied.')
    _,plans,rounds=experiment_evidence()
    example=st.selectbox('Processing example',['Q1 · Range access and ordering','Q2 · Indexed nested-loop join','Q3 · Aggregation and sorting'])
    if example.startswith('Q1'):
        pair=[next(p for p in plans if (p['query'],p['design'],p['window'],p['parameter'])==('Q1',d,'narrow','canceled')) for d in ['baseline','status_purchase']]
        st.header('E1 · Same 50 orders, different access paths')
        cols=st.columns(2)
        for col,p in zip(cols,pair):
            node=next(n for n in p['actual_nodes'] if ('Table scan on o' in n['operation'] if p['design']=='baseline' else 'Covering index range scan' in n['operation']))
            with col:
                st.subheader('Baseline' if p['design']=='baseline' else 'Status → purchase time index')
                st.metric('Rows emitted by access node',f'{node["actual_rows_per_loop"]:,.0f}')
                st.code(p['analyze'],language='text')
        st.markdown('**Read the baseline:** table scan → filter date/status → explicit sort → LIMIT 50.')
        st.markdown('**Read the indexed plan:** covering range scan for one status and date window, in reverse order → stop after 50 matches; no separate Sort node.')
        st.write('The status-first B+ tree narrows the contiguous range. InnoDB carries the primary key order_id in the secondary index, covering the three selected columns. Index order supplies the requested descending order, so LIMIT can stop early.')
        st.caption('Connection to class: B+ tree range traversal, secondary/clustered indexes, covering access and iterator-based early stopping. This explains this query and projection; it is not a guarantee for every query.')
    elif example.startswith('Q2'):
        st.header('E2 · A selective method can change the join direction')
        for d in ['baseline','method_order']:
            p=next(p for p in plans if (p['query'],p['design'],p['window'],p['parameter'])==('Q2',d,'wide','voucher'))
            st.subheader('Baseline' if d=='baseline' else 'Payment method → order index')
            st.code(p['analyze'],language='text')
        st.write('With the method index, the outer access reads voucher payments first. The inner PRIMARY-key lookup checks each corresponding order and its purchase date. This is an indexed nested-loop join; the SQL text does not dictate the chosen join order.')
        snapshots=[r for r in rounds if (r['query'],r['design'],r['window'],r['parameter'])==('Q2','baseline','wide','voucher')]
        rows=[]
        for r in snapshots:
            first=re.search(r'(?:scan|lookup) on ([op])\b',r['tree'])
            rows.append({'round':r['repeat'],'first_table':'Orders' if first and first[1]=='o' else 'Payments' if first else 'See plan'})
        st.dataframe(pd.DataFrame(rows),width='stretch',hide_index=True,key='e_q2_round_paths')
        with st.expander('Timed-round TREE snapshots'):
            repeat=st.selectbox('Round',[r['repeat'] for r in snapshots])
            st.code(next(r['tree'] for r in snapshots if r['repeat']==repeat),language='text')
        st.caption('Baseline paths varied across timed visits. Rebuilt-index sampled statistics are a plausible contributor, not a proven sole cause. The detailed plan above is one separately collected execution, not the path of every timed run. Hash joins are a course alternative; these displayed executions use indexed nested loops.')
    else:
        st.header('E3 · Group first, then rank the groups')
        p=next(p for p in plans if p['query']=='Q3')
        st.code(p['analyze'],language='text')
        st.write('The delivered February workload joins 7,518 item records and forms 1,427 seller–category groups. A sort prepares the grouping keys; a later sort ranks the computed item-amount totals. A source-column index cannot directly provide the order of a SUM that has not yet been calculated.')
        st.caption('Connection to class: joins, grouping, aggregate operators and explicit sorting. A Sort/filesort label does not establish an external disk spill; no disk-spill claim is made.')
    st.info('actual rows are reported per loop. Check loops before interpreting repeated work. Parent node times include child work and cannot be added together.')

def preparation():
    st.title('Demo preparation')
    st.write('Follow A → B → C → D → E. The annotated notes identify each screen, control, expected result and spoken transition.')
    guide=ROOT/'docs/demo_guide.md'
    html=guide.with_suffix('.html')
    if html.exists():
        st.download_button('Download illustrated speaker notes (HTML)',html.read_bytes(),'Olist_illustrated_demo_guide.html','text/html')
    if guide.exists():
        st.download_button('Download annotated speaker notes',guide.read_bytes(),'Olist_annotated_demo_guide.md','text/markdown')
    else:
        st.caption('Speaker notes were demo-day material and are not part of the public repository; the final report documents the full analysis.')
    st.dataframe(pd.DataFrame([
     {'guideline':'F · NoSQL, if applicable','this_project':'Not applicable to the approved individual MySQL scope.'},
     {'guideline':'G · Team understanding','this_project':'Prepare to explain the entire system; design reasons and Q&A are in the notes.'},
     {'guideline':'H · Demo readiness','this_project':'Rehearse startup, A validation, all four queries, D live comparison and E plan explanation before class.'}]),width='stretch',hide_index=True,key='prep_fgh')
    st.markdown('**Before class:** open this app; check MySQL connected; use the fixed February window in the notes; keep the annotated speaker notes visible on a second screen or printed.')
    with st.expander('Guideline coverage and speaking route'):
        st.markdown('A: source / transformation / loading → B: schema / relationships / samples / scale → C: meaningful live queries → D: index before/after → E: execution mechanisms. F is conditional; G is demonstrated through understanding; H is a pre-demo condition.')
