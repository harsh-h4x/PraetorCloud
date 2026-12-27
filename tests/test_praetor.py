import unittest
from praetor import review,receipt,parse,render
def plan(*pairs): return {"resource_changes":[{"type":t,"change":{"actions":a}} for t,a in pairs]}
class Reviews(unittest.TestCase):
    def test_budget(self):
        r=review(plan(("a",["create"])),{"a":"20.00"},10)
        self.assertEqual(r["known_new_monthly_usd"],"20.00");self.assertEqual(r["status"],"REVIEW REQUIRED")
    def test_gross_cost_not_offset(self):
        r=review(plan(("a",["create"]),("b",["delete"])),{"a":20,"b":100},10)
        self.assertEqual(r["known_net_delta_usd"],"-80");self.assertTrue(any("budget" in x for x in r["flags"]))
    def test_change(self): self.assertFalse(review(plan(("a",["update"])),{"a":3},100)["complete_under_static_assumptions"])
    def test_unknown(self): self.assertFalse(review(plan(("a",["create"])),{},100)["complete_under_static_assumptions"])
    def test_replace(self): self.assertEqual(review(plan(("a",["delete","create"])),{},100)["counts"]["replace"],1)
    def test_noop(self): self.assertEqual(review(plan(("a",["no-op"])),{},0)["status"],"WITHIN ASSUMPTIONS")
    def test_deterministic(self):
        p=plan(("a",["create"]));self.assertEqual(review(p,{"a":1},2),review(p,{"a":1},2))
    def test_receipt(self):
        r=review(plan(),{},0); self.assertEqual(receipt(r,"Operator","defer","review")["report_sha256"],r["report_sha256"])
    def test_reject_bad_money(self):
        for x in [-1,"NaN","Infinity",True]:
            with self.assertRaises(ValueError): review(plan(),{},x)
    def test_reject_dup_key(self):
        with self.assertRaises(ValueError): parse('{"x":1,"x":2}')
    def test_escape(self):
        self.assertNotIn(b'<script>alert',render({"plan":"<script>alert"}))
    def test_receipt_reject(self):
        with self.assertRaises(ValueError): receipt(review(plan(),{},0),"","approve","")
if __name__=="__main__":unittest.main()
