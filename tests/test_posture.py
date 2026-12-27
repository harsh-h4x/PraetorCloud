import unittest,json,copy
from pathlib import Path
from posture import assess,render
ROOT=Path(__file__).resolve().parents[1]
def fixtures():return tuple(json.loads((ROOT/'fixtures'/f'inventory-{v}.json').read_text()) for v in ('before','after'))
class Posture(unittest.TestCase):
    def test_totals(self):
        r=assess(*fixtures(),100)
        self.assertEqual(r['cost_estimate']['known_total_usd'],'140')
        self.assertEqual(r['cost_estimate']['missing_estimates'],1)
        self.assertTrue(r['cost_estimate']['known_over_budget'])
        self.assertEqual(r['drift'],{'added':2,'removed':1,'changed':2})
        self.assertEqual(r['policy_review_count'],3)
    def test_event_contract(self):
        r=assess(*fixtures(),100)
        for e in r['events']:
            self.assertEqual(set(e),{'schema_version','source','event_id','observed_at','event_type','severity','summary','evidence_refs'})
            self.assertEqual(e['source'],'praetor-cloud')
            self.assertEqual(e['schema_version'],'1')
            self.assertTrue(e['observed_at'].endswith('Z'))
            self.assertNotIn('sample-',json.dumps(e))
        self.assertEqual(len({e['event_id'] for e in r['events']}),len(r['events']))
        self.assertEqual(r,assess(*fixtures(),100))
    def test_duplicate(self):
        a,b=fixtures();b['resources'].append(b['resources'][0])
        with self.assertRaises(ValueError):assess(a,b,100)
    def test_reject_unknown_fields(self):
        a,b=fixtures();b['resources'][0]['credential']='placeholder'
        with self.assertRaises(ValueError):assess(a,b,100)
    def test_missing_control(self):
        a,b=fixtures();del b['resources'][0]['controls']['backup_configured']
        with self.assertRaises(ValueError):assess(a,b,100)
    def test_out_of_order(self):
        a,b=fixtures()
        with self.assertRaises(ValueError):assess(b,a,100)
    def test_unknown_not_noncompliant(self):
        r=assess(*fixtures(),100)
        self.assertEqual([f['severity'] for f in r['findings'] if f['status']=='unknown'],['info'])
    def test_html(self):
        self.assertNotIn(b'<script>alert',render(form={'before':'<script>alert'}))
if __name__=='__main__':unittest.main()
