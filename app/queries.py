"""Parameterized workload. Each date range is [start, end)."""
from datetime import date, datetime
from db import query

def period(start,end):
    def parse(x):
        if isinstance(x,datetime): return x
        if isinstance(x,date): return datetime.combine(x,datetime.min.time())
        return datetime.fromisoformat(x)
    start,end=parse(start),parse(end)
    if start>=end: raise ValueError('Start must be earlier than the excluded end date.')
    return start,end

def q1(start,end,status='delivered',state=None):
    start,end=period(start,end)
    sql='''SELECT o.order_id, o.order_status, o.order_purchase_timestamp
FROM Orders o'''
    if state: sql+=' JOIN CustomerRecords c ON c.customer_id=o.customer_id'
    sql+=' WHERE o.order_purchase_timestamp >= %s AND o.order_purchase_timestamp < %s AND o.order_status=%s'
    args=[start,end,status]
    if state: sql+=' AND c.customer_state=%s'; args.append(state)
    return sql+' ORDER BY o.order_purchase_timestamp DESC, o.order_id DESC LIMIT 50',tuple(args)

def q2(start,end,method=None):
    start,end=period(start,end)
    sql='''SELECT p.payment_type, COUNT(*) AS payment_records,
 COUNT(DISTINCT p.order_id) AS distinct_orders, SUM(p.payment_value) AS payment_amount_brl
FROM Orders o JOIN Payments p ON p.order_id=o.order_id
WHERE o.order_purchase_timestamp >= %s AND o.order_purchase_timestamp < %s'''
    args=[start,end]
    if method: sql+=' AND p.payment_type=%s'; args.append(method)
    return sql+' GROUP BY p.payment_type ORDER BY payment_amount_brl DESC, p.payment_type',tuple(args)

def q3(start,end,status='delivered',category=None):
    start,end=period(start,end)
    sql='''SELECT i.seller_id, s.seller_city, s.seller_state,
 p.product_category_name, p.product_category_name_english,
 SUM(i.price) AS item_amount_brl, SUM(i.freight_value) AS freight_amount_brl,
 COUNT(DISTINCT i.order_id) AS distinct_orders
FROM Orders o JOIN OrderItems i ON i.order_id=o.order_id
JOIN Products p ON p.product_id=i.product_id JOIN Sellers s ON s.seller_id=i.seller_id
WHERE o.order_purchase_timestamp >= %s AND o.order_purchase_timestamp < %s AND o.order_status=%s'''
    args=[start,end,status]
    if category=='__MISSING__': sql+=' AND p.product_category_name IS NULL'
    elif category: sql+=' AND p.product_category_name=%s'; args.append(category)
    sql+=''' GROUP BY i.seller_id, s.seller_city, s.seller_state,
 p.product_category_name, p.product_category_name_english
ORDER BY item_amount_brl DESC, i.seller_id, p.product_category_name'''
    return sql,tuple(args)

def q4(start,end):
    start,end=period(start,end)
    return '''WITH item_totals AS (
 SELECT order_id, COUNT(*) AS item_records, SUM(price+freight_value) AS item_charge_brl
 FROM OrderItems GROUP BY order_id
), payment_totals AS (
 SELECT order_id, COUNT(*) AS payment_records, SUM(payment_value) AS payment_amount_brl
 FROM Payments GROUP BY order_id
)
SELECT o.order_id, o.order_status, o.order_purchase_timestamp,
 i.item_records, p.payment_records, i.item_charge_brl, p.payment_amount_brl,
 i.item_charge_brl-p.payment_amount_brl AS difference_brl,
 CASE WHEN i.order_id IS NULL AND p.order_id IS NULL THEN 'Missing items and payments'
      WHEN i.order_id IS NULL THEN 'Missing items'
      WHEN p.order_id IS NULL THEN 'Missing payments'
      ELSE 'Amount difference > 0.01 BRL' END AS check_reason
FROM Orders o LEFT JOIN item_totals i ON i.order_id=o.order_id
LEFT JOIN payment_totals p ON p.order_id=o.order_id
WHERE o.order_purchase_timestamp >= %s AND o.order_purchase_timestamp < %s
 AND (i.order_id IS NULL OR p.order_id IS NULL OR ABS(i.item_charge_brl-p.payment_amount_brl)>0.01)
ORDER BY (i.order_id IS NULL OR p.order_id IS NULL) DESC,
 ABS(i.item_charge_brl-p.payment_amount_brl) DESC, o.order_id''',(start,end)

def order_details(conn,order_id):
    return {
      'order':query(conn,'SELECT o.*, c.customer_unique_id, c.customer_city, c.customer_state FROM Orders o JOIN CustomerRecords c USING(customer_id) WHERE o.order_id=%s',(order_id,)),
      'items':query(conn,'''SELECT i.*, p.product_category_name, p.product_category_name_english,
 s.seller_city, s.seller_state FROM OrderItems i JOIN Products p USING(product_id)
 JOIN Sellers s USING(seller_id) WHERE i.order_id=%s ORDER BY i.order_item_id''',(order_id,)),
      'payments':query(conn,'SELECT * FROM Payments WHERE order_id=%s ORDER BY payment_sequential',(order_id,))}
