"""Validate the publisher snapshot before an atomic six-table import."""
import csv
import hashlib
import json
import re
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from db import EXTERNAL, PROJECT, ROOT, TABLES, EVIDENCE, connect, query, save_json, utc_now

SOURCES={'CustomerRecords':'olist_customers_dataset.csv','Products':'olist_products_dataset.csv',
'Sellers':'olist_sellers_dataset.csv','Orders':'olist_orders_dataset.csv','OrderItems':'olist_order_items_dataset.csv','Payments':'olist_order_payments_dataset.csv'}
COLUMNS={
'CustomerRecords':['customer_id','customer_unique_id','customer_zip_code_prefix','customer_city','customer_state'],
'Products':['product_id','product_category_name','product_category_name_english'],
'Sellers':['seller_id','seller_zip_code_prefix','seller_city','seller_state'],
'Orders':['order_id','customer_id','order_status','order_purchase_timestamp','order_approved_at','order_delivered_carrier_date','order_delivered_customer_date','order_estimated_delivery_date'],
'OrderItems':['order_id','order_item_id','product_id','seller_id','shipping_limit_date','price','freight_value'],
'Payments':['order_id','payment_sequential','payment_type','payment_installments','payment_value']}
KEYS={'CustomerRecords':('customer_id',),'Products':('product_id',),'Sellers':('seller_id',),'Orders':('order_id',),'OrderItems':('order_id','order_item_id'),'Payments':('order_id','payment_sequential')}
NULLABLE={'product_category_name','product_category_name_english','order_approved_at','order_delivered_carrier_date','order_delivered_customer_date'}
IDS={'customer_id','customer_unique_id','order_id','product_id','seller_id'}
TIMES={'order_purchase_timestamp','order_approved_at','order_delivered_carrier_date','order_delivered_customer_date','order_estimated_delivery_date','shipping_limit_date'}
MONEY={'price','freight_value','payment_value'}
INTS={'order_item_id','payment_sequential','payment_installments'}
TARGETS={'CustomerRecords':99441,'Products':32951,'Sellers':3095,'Orders':99441,'OrderItems':112650,'Payments':103886}

def parse_value(col, val):
    if val=='':
        if col in NULLABLE: return None
        raise ValueError(f'{col}: required value is missing')
    if col in IDS:
        if not re.fullmatch('[0-9a-f]{32}',val): raise ValueError(f'{col}: invalid ID {val!r}')
    elif col in TIMES: return datetime.strptime(val,'%Y-%m-%d %H:%M:%S')
    elif col in MONEY:
        try: amount=Decimal(val)
        except InvalidOperation as e: raise ValueError(f'{col}: invalid money') from e
        if not amount.is_finite() or amount<0 or amount>=Decimal('10000000000') or amount!=amount.quantize(Decimal('.01')):
            raise ValueError(f'{col}: invalid DECIMAL(12,2) {val!r}')
        return amount
    elif col in INTS:
        if not re.fullmatch('[0-9]+',val) or int(val)>2147483647: raise ValueError(f'{col}: invalid integer')
        if col!='payment_installments' and int(val)<1: raise ValueError(f'{col}: expected positive sequence')
        return int(val)
    elif col.endswith('zip_code_prefix'):
        if not re.fullmatch('[0-9]{1,5}',val): raise ValueError(f'{col}: invalid postal prefix')
        return val.zfill(5)
    return val

def validate_records(records):
    keysets={}
    for table, rows in records.items():
        seen=set()
        for r in rows:
            key=tuple(r[c] for c in KEYS[table])
            if None in key or key in seen: raise ValueError(f'{table}: missing or duplicate key {key}')
            seen.add(key)
        keysets[table]=seen
    customers=set()
    for r in records['Orders']:
        if (r['customer_id'],) not in keysets['CustomerRecords']: raise ValueError('Orders: orphan customer')
        if r['customer_id'] in customers: raise ValueError('Orders: duplicate UNIQUE customer_id')
        customers.add(r['customer_id'])
    for r in records['OrderItems']:
        for col,t in [('order_id','Orders'),('product_id','Products'),('seller_id','Sellers')]:
            if (r[col],) not in keysets[t]: raise ValueError(f'OrderItems: orphan {col}')
    for r in records['Payments']:
        if (r['order_id'],) not in keysets['Orders']: raise ValueError('Payments: orphan order')

def read_snapshot():
    raw=PROJECT/'data/raw'
    manifest=json.loads((PROJECT/'data/source/official_source_manifest.json').read_text())
    official={x['name']:x['official_sha256'] for x in manifest['files']}
    hashes={}
    for filename in list(SOURCES.values())+['product_category_name_translation.csv']:
        hashes[filename]=hashlib.sha256((raw/filename).read_bytes()).hexdigest()
        if hashes[filename]!=official[filename]: raise ValueError(f'Source checksum mismatch: {filename}')
    with (raw/'product_category_name_translation.csv').open(newline='',encoding='utf-8-sig') as f:
        translation_rows=list(csv.DictReader(f))
    translations={r['product_category_name']:r['product_category_name_english'] for r in translation_rows}
    if len(translations)!=len(translation_rows): raise ValueError('Duplicate translation key')
    records={}
    for table,filename in SOURCES.items():
        rows=[]
        with (raw/filename).open(newline='',encoding='utf-8-sig') as f:
            for line,r in enumerate(csv.DictReader(f),start=2):
                if table=='Products': r['product_category_name_english']=translations.get(r['product_category_name'],'')
                try: rows.append({col:parse_value(col,r[col]) for col in COLUMNS[table]})
                except (ValueError,KeyError) as e: raise ValueError(f'{filename}:{line}: {e}') from e
        records[table]=rows
        if len(rows)!=TARGETS[table]: raise ValueError(f'{table}: unexpected snapshot row count {len(rows)}')
    validate_records(records)
    return records,hashes

def load(audit_existing=False,database="olist_demo"):
    if database not in {"olist_demo","olist_rebuild_check"}: raise ValueError("Unapproved database name")
    started=time.perf_counter()
    records,hashes=read_snapshot()
    manifest=json.loads((PROJECT/"data/source/official_source_manifest.json").read_text())
    with connect(None) as c:
        if audit_existing:
            c.select_db(database)
        else:
            if query(c,"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",(database,)):
                raise ValueError('olist_demo already exists. Import refuses to overwrite it; use a separate instance for another load.')
            query(c,f'CREATE DATABASE {database} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci')
            c.select_db(database)
            for statement in (ROOT/'sql/schema.sql').read_text().split(';'):
                if statement.strip(): query(c,statement)
            c.begin()
            try:
                with c.cursor() as cur:
                    for table in TABLES:
                        cols=COLUMNS[table]
                        sql=f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join(["%s"]*len(cols))})'
                        for start in range(0,len(records[table]),1000):
                            cur.executemany(sql,[tuple(r[k] for k in cols) for r in records[table][start:start+1000]])
                c.commit()
            except Exception:
                c.rollback(); raise
        if not audit_existing:
            for table in TABLES: query(c,f'ANALYZE TABLE {table}')
            if not EXTERNAL:  # isolated project server: create the SELECT-only account used by the interface
                query(c,"CREATE USER IF NOT EXISTS 'olist_reader'@'localhost'")
                query(c,f"GRANT SELECT ON {database}.* TO 'olist_reader'@'localhost'")
        counts={t:query(c,f'SELECT COUNT(*) n FROM {t}')[0]['n'] for t in TABLES}
        if counts!=TARGETS: raise AssertionError(counts)
        report={'database':database,'recorded_at_utc':utc_now(),'version':query(c,'SELECT VERSION() version')[0]['version'],
          'source_url':manifest['source_url'],'source_sha256':hashes,'counts':counts,'total_rows':sum(counts.values()),
          'translation_rows':len(set(r['product_category_name_english'] for r in records['Products'] if r['product_category_name_english'])),
          'missing_category':sum(r['product_category_name'] is None for r in records['Products']),
          'untranslated_nonnull_category':sum(r['product_category_name'] is not None and r['product_category_name_english'] is None for r in records['Products']),
          'mode':'audit-existing' if audit_existing else 'import',
          'validation_and_audit_seconds' if audit_existing else 'elapsed_seconds':time.perf_counter()-started,
          'checks':['source SHA256','strict parsing','duplicate PK','UNIQUE customer_id','all FK references','exact loaded counts','transactional inserts'],
          'representative_rows':{t:query(c,f'SELECT * FROM {t} LIMIT 3') for t in TABLES},
          'schema':{t:query(c,f'SHOW CREATE TABLE {t}')[0] for t in TABLES}}
        save_json(EVIDENCE/('load_report.json' if database=='olist_demo' else 'rebuild_load_report.json'),report)
        print(counts,report['total_rows'])

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("--audit-existing",action="store_true");parser.add_argument("--database",default="olist_demo",choices=["olist_demo","olist_rebuild_check"]);args=parser.parse_args()
    try: load(args.audit_existing,args.database)
    except Exception as e:
        save_json(EVIDENCE/'load_error.json',{'recorded_at_utc':utc_now(),'error':str(e)}); raise
