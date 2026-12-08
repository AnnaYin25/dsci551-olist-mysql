"""The Phase II presentation UI. Business results are read from MySQL on every run."""
import hashlib
import json
import time
from datetime import date
from pathlib import Path
import pandas as pd
import streamlit as st
from db import ROOT,PROJECT,EVIDENCE,TABLES,connect,query,scalar
from queries import q1,q2,q3,q4,order_details
from demo_pages import acquisition,processing,preparation

st.set_page_config(page_title='Olist | Historical records',page_icon='◫',layout='wide')
st.markdown('''<style>
.block-container {padding-top:2.2rem;padding-bottom:3rem;max-width:1440px}
h1 {letter-spacing:-.035em} h2 {letter-spacing:-.02em}
[data-testid="stMetricValue"] {font-size:1.85rem}
[data-testid="stSidebar"] {background:#eff3f8}
div.stButton > button[kind="primary"] {border-radius:6px}
</style>''',unsafe_allow_html=True)
PAGES=['A · Data acquisition','B · Database','C · Query workload','D · Physical-design experiment','E · Query processing','Demo preparation']
with st.sidebar:
    st.markdown('### OLIST / RECORDS')
    st.caption('DSCI 551 · Fall 2026\n\nYue Yin · Individual project')
    page=st.radio('Demo section',PAGES,key='demo_section')
    st.markdown('---')
    st.caption('All period filters use order purchase time. The end date is excluded. Amounts are in BRL.')
    try:
        with connect(reader=True) as c: version=scalar(c,'SELECT VERSION()')
        st.success('MySQL '+version+' · connected')
    except Exception:
        st.error('Project database is unavailable.')
        st.code('./start_demo.command')
        st.stop()

def fetch(sql,args=()):
    with connect(reader=True) as c: return query(c,sql,args)

def frame(rows): return pd.DataFrame(rows)

def show_table(rows, key='results'):
    if not rows:
        st.info('No records match these filters. Try a wider period or another selection.')
        return
    display=frame(rows)
    if key=='Q4':
        display=display[['order_id','check_reason','item_charge_brl','payment_amount_brl','difference_brl','order_status','order_purchase_timestamp','item_records','payment_records']]
    elif key=='Q3':
        display=display[['seller_id','product_category_name_english','item_amount_brl','freight_amount_brl','distinct_orders','seller_city','seller_state','product_category_name']]
    st.dataframe(display,width='stretch',hide_index=True,key=f'data_{key}_{len(rows)}')
    st.download_button('Download results as CSV',frame(rows).to_csv(index=False).encode('utf-8-sig'),key+'.csv','text/csv',key='download_'+key)

def details(oid,slot="selected"):
    with connect(reader=True) as c: ds=order_details(c,oid)
    if not ds['order']: st.info('Order ID was not found.');return
    st.subheader('Order details')
    st.dataframe(frame(ds['order']),width='stretch',hide_index=True,key=slot+'_detail_header_'+oid)
    left,right=st.columns(2)
    with left:
        st.markdown('**Items**')
        if ds['items']: st.dataframe(frame(ds['items']),width='stretch',hide_index=True,key=slot+'_detail_items_'+oid)
        else: st.info('This order has no item records.')
    with right:
        st.markdown('**Payments**')
        if ds['payments']: st.dataframe(frame(ds['payments']),width='stretch',hide_index=True,key=slot+'_detail_payments_'+oid)
        else: st.info('This order has no payment records.')
    st.caption('Item and payment details are retrieved separately. A combined detail join could repeat amounts.')

st.caption('DSCI 551 / PHASE II / WORKING DATABASE')
if page==PAGES[0]:
    acquisition(fetch)
elif page==PAGES[1]:
    st.title('Database')
    st.write('Search orders, summarize recorded payments, compare seller–category item amounts, and inspect records that need a closer look.')
    counts={t:fetch(f'SELECT COUNT(*) AS n FROM {t}')[0]['n'] for t in TABLES}
    a,b,c,d=st.columns(4)
    a.metric('Orders',f'{counts["Orders"]:,}');b.metric('Item records',f'{counts["OrderItems"]:,}');c.metric('Payment records',f'{counts["Payments"]:,}');d.metric('Rows across six tables',f'{sum(counts.values()):,}')
    st.header('Six tables, two separate detail paths')
    st.graphviz_chart('''digraph {rankdir=LR; node[shape=box style="rounded,filled" fillcolor="#eef3fa" color="#7892b5" fontname="Arial"];
 CustomerRecords -> Orders [label="0..1 order / record"];
 Orders -> OrderItems [label="0..N"];
 Orders -> Payments [label="0..N"];
 Products -> OrderItems [label="0..N"];
 Sellers -> OrderItems [label="0..N"];
}''',width='stretch')
    st.caption('Orders.customer_id is a UNIQUE, NOT NULL foreign key. The item and payment composite keys preserve each detail record. CustomerRecords stores an order-associated delivery snapshot.')
    sizes=fetch('''SELECT TABLE_NAME AS table_name, ENGINE AS engine, DATA_LENGTH AS table_bytes,
 INDEX_LENGTH AS secondary_index_bytes FROM information_schema.TABLES
 WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME''')
    count_rows=[{'table':t,'actual_rows':n} for t,n in counts.items()]
    left,right=st.columns([1,1.6])
    with left: st.dataframe(frame(count_rows),width='stretch',hide_index=True,key='overview_counts')
    with right:
        st.dataframe(frame(sizes),width='stretch',hide_index=True,key='overview_sizes')
        total=sum(r['table_bytes']+r['secondary_index_bytes'] for r in sizes)
        st.caption(f'Allocated table + secondary-index pages: approximately {total/1024**2:.1f} MiB (metadata estimate; excludes logs, system tables and free space).')
    selected=st.selectbox('Inspect a table',TABLES)
    st.dataframe(frame(fetch(f'SELECT * FROM {selected} LIMIT 5')),width='stretch',hide_index=True,key='sample_'+selected)
    with st.expander('Implemented schema and relationships'):
        st.code((ROOT/'sql/schema.sql').read_text(),language='sql')

elif page==PAGES[2]:
    query_choice=st.radio('Query',['Q1 · Historical order search','Q2 · Payment method summary','Q3 · Seller and category ranking','Q4 · Order charge record check'],horizontal=True,key='query_choice')
    q=query_choice[:2]
    titles={'Q1':'Find historical orders','Q2':'Summarize payment methods','Q3':'Rank sellers and categories','Q4':'Inspect order charge records'}
    descriptions={
      'Q1':'Which orders match a purchase period, status and optional delivery state? One result row represents one order.',
      'Q2':'For orders purchased in this period, how many payment records and distinct orders use each method, and what amount is recorded?',
      'Q3':'Which seller–category combinations have the largest recorded item-price totals? Freight is reported separately.',
      'Q4':'Which orders lack item/payment records, or have an absolute difference above 0.01 BRL between item charges and recorded payments?'}
    st.title(titles[q]);st.write(descriptions[q])
    with st.form('filters_'+q):
        a,b=st.columns(2)
        start=a.date_input('Purchase start (included)',date(2018,2,1),key=q+'_start')
        end=b.date_input('Purchase end (excluded)',date(2018,3,1),key=q+'_end')
        if q in ['Q1','Q3']:
            states=fetch('SELECT DISTINCT order_status FROM Orders ORDER BY order_status')
            options=[r['order_status'] for r in states]
            status=st.selectbox('Order status',options,index=options.index('delivered'))
        if q=='Q1':
            states=['All states']+[r['customer_state'] for r in fetch('SELECT DISTINCT customer_state FROM CustomerRecords ORDER BY customer_state')]
            state=st.selectbox('Delivery state',states)
        if q=='Q2':
            methods=['All methods']+[r['payment_type'] for r in fetch('SELECT DISTINCT payment_type FROM Payments ORDER BY payment_type')]
            method=st.selectbox('Payment method',methods)
        if q=='Q3':
            cats=fetch('SELECT DISTINCT product_category_name, product_category_name_english FROM Products WHERE product_category_name IS NOT NULL ORDER BY product_category_name')
            categories=[None,'__MISSING__']+[r['product_category_name'] for r in cats]
            labels={r['product_category_name']:(r['product_category_name_english'] or r['product_category_name']) for r in cats}
            category_options={'All categories':None,'Missing category':'__MISSING__',**{labels[v]+' ('+v+')':v for v in categories[2:]}}
            category_label=st.selectbox('Product category',list(category_options))
            category=category_options[category_label]
        submitted=st.form_submit_button('Run query',type='primary')
    result_key='result_'+q
    if submitted or result_key not in st.session_state:
        try:
            build={'Q1':lambda:q1(start,end,status,None if state=='All states' else state),
                   'Q2':lambda:q2(start,end,None if method=='All methods' else method),
                   'Q3':lambda:q3(start,end,status,category), 'Q4':lambda:q4(start,end)}[q]
            sql,args=build()
            filter_note={'Q1':lambda:f'Status: {status} · Delivery state: {state}', 'Q2':lambda:f'Method: {method}', 'Q3':lambda:f'Status: {status} · Category: {category_label}', 'Q4':lambda:'Missing details or absolute amount difference > 0.01 BRL'}[q]()
            with st.spinner('Querying MySQL…'):
                t0=time.perf_counter();rows=fetch(sql,args);elapsed=(time.perf_counter()-t0)*1000
            st.session_state[result_key]={'rows':rows,'sql':sql,'args':args,'elapsed':elapsed,'start':start,'end':end,'filter_note':filter_note}
        except ValueError as e: st.error(str(e));st.stop()
        except Exception:
            st.error('The query could not run. Check the project database, then try again.');st.stop()
    result=st.session_state[result_key];rows=result['rows']
    st.caption(f'Executed against MySQL · {result["start"]} ≤ purchase time < {result["end"]} · {len(rows):,} result rows · {result["elapsed"]:.1f} ms including connection and retrieval (not benchmark timing)')
    st.caption(result.get('filter_note',''))
    if q=='Q1': st.caption('Latest 50 matches, ordered by purchase timestamp descending and order ID descending.')
    if q=='Q2': st.info('An order using several payment methods appears in each relevant group. Distinct-order counts across methods cannot be added. These are not payment-event dates.')
    if q=='Q3': st.info('Item amounts are recorded merchandise prices, not seller proceeds or settlement. Missing categories remain a separate group.')
    if q=='Q4': st.info('Flags identify records for inspection. Missing totals remain NULL; an amount difference does not establish its cause.')
    show_table(rows,q)
    with st.expander('SQL and bound parameters'):
        st.code(result['sql'],language='sql');st.write([str(v) for v in result['args']])
    if q in ['Q1','Q4']:
        ids=['Choose an order']+[r['order_id'] for r in rows]
        oid=st.selectbox('Open one order',ids,key='open_'+q)
        if oid!='Choose an order': details(oid)
        with st.expander('Look up another order ID'):
            manual=st.text_input('Order ID',key='manual_'+q)
            if st.button('Open ID',key='button_'+q):
                if len(manual)!=32: st.error('Enter a 32-character order ID.')
                else: details(manual,slot="manual")

elif page==PAGES[3]:
    st.title('Physical-design experiment')
    st.header('D1 · Controlled index comparison')
    st.write('Compare the same query and result under different physical designs. The saved trials use MySQL 8.4, two date windows and contrasting filter frequencies.')
    latest=EVIDENCE/'latest_experiment.txt'
    if not latest.exists(): st.info('Formal measurements have not finished.');st.stop()
    experiment=ROOT/latest.read_text().strip()
    summary=json.loads((experiment/'summary.json').read_text());plans=json.loads((experiment/'plans.json').read_text())
    a,b,c=st.columns(3)
    which=a.selectbox('Workload',['Q1','Q2'],key='d_query')
    window=b.selectbox('Date window',['narrow','wide'])
    st.caption('narrow: February 2018 · wide: January–June 2018')
    parameter=c.selectbox('Filter',['canceled','delivered'] if which=='Q1' else ['all','credit_card','voucher'])
    rows=[r for r in summary if (r['query'],r['window'],r['parameter'])==(which,window,parameter)]
    st.dataframe(frame(rows)[['design','n','median_ms','q1_ms','q3_ms','min_ms','max_ms']].rename(columns={'q1_ms':'p25_ms','q3_ms':'p75_ms'}).round(3),width='stretch',hide_index=True,key=f'benchmark_{which}_{window}_{parameter}')
    st.bar_chart(frame(rows).set_index('design')[['median_ms']],x_label='Index design',y_label='Median duration (ms)')
    st.caption('10 measured runs per cell, two warm-ups at each design visit, shuffled design and condition order. Query execution + full retrieval on an existing connection; EXPLAIN ANALYZE and UI time are excluded. Warm local workload; no cold-I/O claim.')
    st.caption('Detailed actual plans below were collected after all timing, with indexes rebuilt. Sampled statistics and chosen paths may differ from a timed round; see the per-round TREE evidence for those choices.')
    st.caption('For the step-by-step operator explanation, continue to E · Query processing.')
    selected=[r for r in plans if (r['query'],r['window'],r['parameter'])==(which,window,parameter)]
    for p in selected:
        with st.expander(p['design']+' · actual execution plan',expanded=p['design']=='baseline'):
            st.code(p['analyze'],language='text')
            st.dataframe(frame(p['actual_nodes']),width='stretch',hide_index=True,key=f'plan_{which}_{window}_{parameter}_{p["design"]}')
    st.header('D2 · Live before / after')
    st.write('Q1, canceled orders in February 2018: compare the required-index baseline with (order_status, order_purchase_timestamp). This action changes only the project candidate indexes and restores the prior layout.')
    if st.button('Run live index comparison',type='primary'):
        from live_compare import run
        with st.spinner('Measuring the same query under both designs…'): st.session_state['live_comparison']=run()
    if 'live_comparison' in st.session_state:
        live=st.session_state['live_comparison']
        st.success('Both results match the independent CSV reference. Original index layout restored.')
        st.dataframe(frame([{k:r[k] for k in ['design','returned_rows','median_ms','min_ms','max_ms']} for r in live['results']]),width='stretch',hide_index=True,key='live_results')
        for r in live['results']:
            st.markdown('**'+r['design']+'**');st.code(r['analyze'],language='text')
    with st.expander('Q3 aggregation / sorting and Q4 record-check plans'):
        for p in plans:
            if p['query'] in ['Q3','Q4']:
                st.markdown('**'+p['query']+'**');st.code(p['analyze'],language='text')
    with st.expander('Environment, selectivity and exact index sets'):
        st.json(json.loads((experiment/'environment.json').read_text()))
        st.dataframe(frame(json.loads((experiment/'selectivity.json').read_text())),width='stretch',hide_index=True,key='selectivity')
        st.json(json.loads((experiment/f'physical_{which}_{rows[0]["design"]}.json').read_text()))
    st.caption('Actual rows in EXPLAIN ANALYZE are per loop. Node times overlap; do not add them. A Sort/filesort does not prove a disk spill. Saved plans are measurements of this snapshot and environment.')

elif page==PAGES[4]:
    processing()
else:
    preparation()
