import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    from loader import parse_value, validate_records
except ImportError:
    parse_value = validate_records = None

class LoadingContract(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(parse_value, 'Strict loader has not been implemented')
    def test_postal_and_money(self):
        from decimal import Decimal
        self.assertEqual(parse_value('customer_zip_code_prefix','1001'), '01001')
        self.assertEqual(parse_value('payment_value','0.00'), Decimal('0.00'))
        self.assertIsNone(parse_value('order_approved_at',''))
        self.assertEqual(parse_value('payment_installments','0'), 0)
    def test_reject_bad_values(self):
        for col,val in [('order_id','bad'),('price','NaN'),('price','1.234'),('price','-1'),('order_approved_at','2018-02-30 00:00:00'),('payment_installments','1.5')]:
            with self.subTest(col=col,val=val):
                with self.assertRaises(ValueError): parse_value(col,val)
    def test_duplicate_and_orphan(self):
        base={'CustomerRecords':[{'customer_id':'a','customer_unique_id':'x'}], 'Orders':[{'order_id':'b','customer_id':'a'}], 'Products':[{'product_id':'p'}], 'Sellers':[{'seller_id':'s'}], 'OrderItems':[], 'Payments':[]}
        validate_records(base)
        base['Payments']=[{'order_id':'missing','payment_sequential':1}]
        with self.assertRaises(ValueError): validate_records(base)
        base['Payments']=[]
        base['Orders'].append({'order_id':'c','customer_id':'a'})
        with self.assertRaises(ValueError): validate_records(base)

if __name__=='__main__': unittest.main()

class QueryContract(unittest.TestCase):
    def test_half_open_validation_and_bound_parameters(self):
        try:
            from queries import q1, q2, q3, q4
        except ImportError:
            self.fail('Query builders have not been implemented')
        for fn in [q1,q2,q3,q4]:
            with self.assertRaises(ValueError): fn('2018-03-01','2018-02-01')
        sql,args=q1('2018-02-01','2018-03-01',"x' OR 1=1 --")
        self.assertNotIn("x' OR",sql)
        self.assertIn("x' OR 1=1 --",args)
        self.assertIn(' < %s',sql)
