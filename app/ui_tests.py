"""Exercise the A–E presentation and the unchanged queries against real MySQL."""
from datetime import date
from streamlit.testing.v1 import AppTest
from db import ROOT,EVIDENCE,save_json,utc_now

SECTIONS=['A · Data acquisition','B · Database','C · Query workload','D · Physical-design experiment','E · Query processing','Demo preparation']
QUERIES=['Q1 · Historical order search','Q2 · Payment method summary','Q3 · Seller and category ranking','Q4 · Order charge record check']

def by_label(elements,label): return next(x for x in elements if x.label==label)
def section(app,name):
    by_label(app.radio,'Demo section').set_value(name).run()
    assert not app.exception,(name,app.exception)
def choose_query(app,name):
    section(app,SECTIONS[2]);by_label(app.radio,'Query').set_value(name).run()
    assert not app.exception,(name,app.exception)

def run():
    app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=60).run()
    assert not app.exception,app.exception
    assert app.radio[0].options==SECTIONS, 'Sidebar must follow the approved A–E sequence'
    assert any(x.value=='Data acquisition' for x in app.title)
    by_label(app.button,'Run source and transformation validation').click().run()
    assert not app.exception
    assert any('All seven files' in x.value for x in app.success)
    for name in SECTIONS:
        section(app,name)
    section(app,SECTIONS[4])
    for example in ['Q1 · Range access and ordering','Q2 · Indexed nested-loop join','Q3 · Aggregation and sorting']:
        by_label(app.selectbox,'Processing example').set_value(example).run()
        assert not app.exception,(example,app.exception)
    for name in QUERIES:
        choose_query(app,name)
        by_label(app.button,'Run query').click().run()
        assert not app.exception,(name,app.exception)
        assert len(app.dataframe)>0
    choose_query(app,QUERIES[0])
    by_label(app.selectbox,'Open one order').select_index(1).run()
    assert not app.exception
    assert any(x.value=='Order details' for x in app.subheader)
    oid=by_label(app.selectbox,'Open one order').value
    by_label(app.text_input,'Order ID').set_value(oid)
    by_label(app.button,'Open ID').click().run()
    assert not app.exception
    choose_query(app,QUERIES[1]);by_label(app.selectbox,'Payment method').set_value('voucher')
    by_label(app.button,'Run query').click().run()
    assert not app.exception
    assert len(app.dataframe[0].value)==1 and app.dataframe[0].value.iloc[0]['payment_type']=='voucher'
    choose_query(app,QUERIES[2]);by_label(app.selectbox,'Product category').set_value('Missing category')
    by_label(app.button,'Run query').click().run()
    assert not app.exception and app.dataframe[0].value['product_category_name'].isna().all()
    choose_query(app,QUERIES[0]);app.date_input[0].set_value(date(2018,4,1))
    by_label(app.button,'Run query').click().run()
    assert not app.exception and any('Start must be earlier' in x.value for x in app.error)
    save_json(EVIDENCE/'ui_tests.json',{'recorded_at_utc':utc_now(),'pages':SECTIONS,'queries':QUERIES,'acquisition_validation':True,'processing_examples':3,'order_details':True,'invalid_period':True,'voucher_filter':True,'missing_category_filter':True,'same_order_two_detail_entrypoints':True,'exceptions':0})
    print('Passed: A–E + preparation, all four queries, real source validation, optional filters, both detail entries and invalid dates')

if __name__=='__main__': run()
