"""Independent CSV oracle: integer cents, Python grouping; never the SQL aggregation."""
import csv
import hashlib
import json
from collections import defaultdict, Counter
from pathlib import Path
from db import PROJECT,EVIDENCE,TABLES,connect,query,save_json,json_default,utc_now
from queries import q1,q2,q3,q4,order_details

def digest(rows):
    return hashlib.sha256(json.dumps(rows,default=json_default,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def raw(name):
    with (PROJECT/'data/raw'/name).open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))

def cents(s):
    # Publisher money has exactly two decimals. Integer cents provide a separate arithmetic path.
    whole,dot,frac=s.partition('.')
    if len(frac)>2: raise ValueError(s)
    return int(whole)*100+int((frac+'00')[:2])

def money(n): return None if n is None else f'{n//100}.{n%100:02d}' if n>=0 else '-'+money(-n)

def normalize(rows): return json.loads(json.dumps(rows,default=json_default))

def run(database="olist_demo"):
    orders=raw('olist_orders_dataset.csv'); items=raw('olist_order_items_dataset.csv'); payments=raw('olist_order_payments_dataset.csv')
    products={r['product_id']:r for r in raw('olist_products_dataset.csv')}
    sellers={r['seller_id']:r for r in raw('olist_sellers_dataset.csv')}
    customers={r['customer_id']:r for r in raw('olist_customers_dataset.csv')}
    translations={r['product_category_name']:r['product_category_name_english'] for r in raw('product_category_name_translation.csv')}
    ordermap={r['order_id']:r for r in orders}
    reports=[]
    def selected(start,end): return {r['order_id']:r for r in orders if start <= r['order_purchase_timestamp'] < end}
    def check(name,build,expected):
        sql,args=build; actual=normalize(query(conn,sql,args))
        if actual!=expected:
            save_json(EVIDENCE/'verification_failure.json',{'name':name,'actual_first':actual[:10],'expected_first':expected[:10], 'actual_rows':len(actual),'expected_rows':len(expected)})
            raise AssertionError(f'{name}: SQL does not match independent CSV calculation')
        reports.append({'name':name,'rows':len(actual),'result_sha256':digest(actual),'independent_csv_match':True})
    with connect(database) as conn:
        windows=[('2018-02-01','2018-03-01'),('2018-01-01','2018-07-01'),('2016-01-01','2019-01-01')]
        for start,end in windows:
            chosen=selected(start,end)
            for status in ['delivered','canceled']:
                for state in [None,'SP']:
                    rs=[r for r in chosen.values() if r['order_status']==status and (state is None or customers[r['customer_id']]['customer_state']==state)]
                    rs.sort(key=lambda r:(r['order_purchase_timestamp'],r['order_id']),reverse=True)
                    exp=[{k:r[k] for k in ['order_id','order_status','order_purchase_timestamp']} for r in rs[:50]]
                    check(f'Q1 {start} {end} {status} {state}',q1(start,end,status,state),exp)
            for method in [None,'credit_card','voucher']:
                groups={}
                for r in payments:
                    if r['order_id'] in chosen and (method is None or r['payment_type']==method):
                        g=groups.setdefault(r['payment_type'],{'count':0,'orders':set(),'cents':0})
                        g['count']+=1;g['orders'].add(r['order_id']);g['cents']+=cents(r['payment_value'])
                keys=sorted(groups,key=lambda k:(-groups[k]['cents'],k))
                exp=[{'payment_type':k,'payment_records':groups[k]['count'],'distinct_orders':len(groups[k]['orders']),'payment_amount_brl':money(groups[k]['cents'])} for k in keys]
                check(f'Q2 {start} {end} {method}',q2(start,end,method),exp)
            for category in [None,'beleza_saude','__MISSING__']:
                groups={}
                for r in items:
                    o=chosen.get(r['order_id'])
                    if o is None or o['order_status']!='delivered': continue
                    cat=products[r['product_id']]['product_category_name'] or None
                    if category=='__MISSING__' and cat is not None: continue
                    if category not in [None,'__MISSING__'] and cat!=category: continue
                    g=groups.setdefault((r['seller_id'],cat),{'price':0,'freight':0,'orders':set()})
                    g['price']+=cents(r['price']);g['freight']+=cents(r['freight_value']);g['orders'].add(r['order_id'])
                keys=sorted(groups,key=lambda k:(-groups[k]['price'],k[0],k[1] or ''))
                exp=[]
                for sid,cat in keys:
                    g=groups[(sid,cat)];s=sellers[sid]
                    exp.append({'seller_id':sid,'seller_city':s['seller_city'],'seller_state':s['seller_state'],
                    'product_category_name':cat,'product_category_name_english':translations.get(cat),
                    'item_amount_brl':money(g['price']),'freight_amount_brl':money(g['freight']),'distinct_orders':len(g['orders'])})
                check(f'Q3 {start} {end} {category}',q3(start,end,category=category),exp)
            it={};pt={};ic=Counter();pc=Counter()
            for r in items:
                oid=r['order_id'];it[oid]=it.get(oid,0)+cents(r['price'])+cents(r['freight_value']);ic[oid]+=1
            for r in payments:
                oid=r['order_id'];pt[oid]=pt.get(oid,0)+cents(r['payment_value']);pc[oid]+=1
            exp=[]
            for oid,o in chosen.items():
                a,b=it.get(oid),pt.get(oid);diff=a-b if a is not None and b is not None else None
                if a is not None and b is not None and abs(diff)<=1: continue
                reason='Missing items and payments' if a is None and b is None else 'Missing items' if a is None else 'Missing payments' if b is None else 'Amount difference > 0.01 BRL'
                exp.append({'order_id':oid,'order_status':o['order_status'],'order_purchase_timestamp':o['order_purchase_timestamp'],
                 'item_records':ic.get(oid),'payment_records':pc.get(oid),'item_charge_brl':money(a),'payment_amount_brl':money(b),'difference_brl':money(diff),'check_reason':reason})
            # Use Decimal only for signed ordering; raw per-side totals above were integer cents.
            from decimal import Decimal
            exp.sort(key=lambda r:(0 if r['check_reason'].startswith('Missing') else 1,-abs(Decimal(r['difference_brl'])) if r['difference_brl'] else 0,r['order_id']))
            check(f'Q4 {start} {end}',q4(start,end),exp)
        # Exact timestamp boundaries, an empty interval of data, and a known multi-item/multi-payment order.
        boundary=orders[0]['order_purchase_timestamp']
        from datetime import datetime,timedelta
        end=(datetime.fromisoformat(boundary)+timedelta(seconds=1)).isoformat(sep=' ')
        rs=[r for r in orders if boundary<=r['order_purchase_timestamp']<end and r['order_status']==orders[0]['order_status']]
        rs.sort(key=lambda r:(r['order_purchase_timestamp'],r['order_id']),reverse=True)
        check('Q1 exact inclusive second',q1(boundary,end,orders[0]['order_status']),[{k:r[k] for k in ['order_id','order_status','order_purchase_timestamp']} for r in rs[:50]])
        check('Q1 empty future period',q1('2020-01-01','2020-02-01'),[])
        check('Q4 empty future period',q4('2020-01-01','2020-02-01'),[])
        ic=Counter(r['order_id'] for r in items);pc=Counter(r['order_id'] for r in payments)
        oid=next(r['order_id'] for r in orders if ic[r['order_id']]>1 and pc[r['order_id']]>1)
        details=order_details(conn,oid)
        assert len(details['items'])==ic[oid] and len(details['payments'])==pc[oid]
        # Compare each returned detail field, not just the number of rows.
        from loader import parse_value
        raw_items=sorted([r for r in items if r['order_id']==oid],key=lambda r:int(r['order_item_id']))
        raw_payments=sorted([r for r in payments if r['order_id']==oid],key=lambda r:int(r['payment_sequential']))
        for actual,source in zip(details['items'],raw_items):
            for col,val in source.items(): assert actual[col]==parse_value(col,val),(oid,col)
            product=products[source['product_id']]
            assert actual['product_category_name']==(product['product_category_name'] or None)
            assert actual['product_category_name_english']==translations.get(product['product_category_name'])
            seller=sellers[source['seller_id']]
            assert actual['seller_city']==seller['seller_city'] and actual['seller_state']==seller['seller_state']
        for actual,source in zip(details['payments'],raw_payments):
            for col,val in source.items(): assert actual[col]==parse_value(col,val),(oid,col)
        for col,val in ordermap[oid].items(): assert details['order'][0][col]==parse_value(col,val)
        relationship_checks={
          'orders_without_items':len(set(ordermap)-set(ic)),
          'orders_without_payments':len(set(ordermap)-set(pc)),
          'orders_with_multiple_items':sum(n>1 for n in ic.values()),
          'orders_with_multiple_payments':sum(n>1 for n in pc.values())}
        for t in TABLES: assert query(conn,f'SELECT COUNT(*) n FROM {t}')[0]['n']==len({'Orders':orders,'OrderItems':items,'Payments':payments,'Products':products,'Sellers':sellers,'CustomerRecords':customers}[t])
        save_json(EVIDENCE/('correctness.json' if database=='olist_demo' else 'rebuild_correctness.json'),{'recorded_at_utc':utc_now(),'version':query(conn,'SELECT VERSION() version')[0]['version'],
        'method':'Independent raw CSV joins/grouping in Python with integer cents; compared every output row/column and ordering to SQL.',
        'passed_cases':len(reports),'cases':reports,'relationship_checks':relationship_checks,
        'multi_detail_example':{'order_id':oid,'items':ic[oid],'payments':pc[oid],
        'correct_item_charge_brl':money(sum(cents(r['price'])+cents(r['freight_value']) for r in items if r['order_id']==oid)),
        'correct_payment_brl':money(sum(cents(r['payment_value']) for r in payments if r['order_id']==oid))}})
    print('Independent CSV verification passed:',len(reports),'cases',relationship_checks)

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--database',default='olist_demo',choices=['olist_demo','olist_rebuild_check']);a=p.parse_args();run(a.database)
