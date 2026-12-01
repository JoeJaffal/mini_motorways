import unittest

from run import ROOT, design, evaluate, network, os, priority_tree, run, total_time


class TransferTest(unittest.TestCase):
    def setUp(self):
        self.previous = os.getcwd()
        os.chdir(ROOT)
        self.addCleanup(os.chdir, self.previous)

    def test_priority_reads_frozen_coefficients(self):
        self.assertAlmostEqual(evaluate(priority_tree(), {"tiles_needed": 2}), -0.8896)

    def test_all_published_designs_are_feasible(self):
        for instance in range(1, 11):
            ids, cost, budget = design(instance, "cstar")
            links = network(instance).links2
            self.assertEqual(len(links), 10)
            self.assertTrue(set(ids) <= {a.id for a in links})
            self.assertEqual(cost, sum(a.cost for a in links if a.id in ids))
            self.assertLessEqual(cost, budget)

    def test_verified_instances(self):
        for instance, score in [(1, 7321.33), (2, 6778.27)]:
            self.assertAlmostEqual(run(instance, "cstar")["travel_time"], score, delta=1)

    def test_published_objectives_at_table_precision(self):
        for instance, ids, reference in [(1, {80, 81}, 6219.7), (2, {84, 85}, 6530.4)]:
            self.assertEqual(round(total_time(instance, ids), 1), reference)

    def test_native_gp8_uses_scaled_priority_and_hold(self):
        result = run(1, "gp8")
        self.assertEqual(result["links"], [76, 78])
        first = result["decisions"][0]
        self.assertAlmostEqual(first["priority"], 0.59459265625)
        self.assertAlmostEqual(first["hold"], -0.61552421875)
        self.assertTrue(first["build"])
        self.assertLessEqual(result["cost"], result["budget"])
