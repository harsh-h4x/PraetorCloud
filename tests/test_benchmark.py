import unittest
from benchmarks.local_api import summarize, benchmark

class BenchmarkTests(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(summarize([1,2,3,4])["median_ms"],2.5)
        self.assertEqual(summarize([1,2,3,4])["p95_ms"],4)
        with self.assertRaises(ValueError):summarize([])
    def test_bound(self):
        for n in (0,101,True,1.5):
            with self.assertRaises(ValueError):benchmark(n)
    def test_local_synthetic_smoke(self):
        result=benchmark(3)
        self.assertEqual(result["configuration"]["total_measured_requests"],15)
        self.assertEqual(result["configuration"]["outbound_provider_requests"],0)
        self.assertEqual(result["configuration"]["measured_errors"],0)
        self.assertEqual(result["configuration"]["stored_review_count"],8)
        self.assertEqual(len(result["latency"]),5)
        for row in result["latency"].values():
            self.assertEqual(row["samples"],3)
            self.assertGreater(row["median_ms"],0)
