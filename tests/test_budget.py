import unittest
from datetime import date, timedelta

from flugtracker.planner import (all_queries, budget_report, due_today, expand_group, monthly_call_cap,
                                 plan_for_day)

from helpers import cfg


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.c = cfg()

    def test_combination_counts(self):
        groups = {g["name"]: expand_group(self.c, g) for g in self.c.schedule}
        # 13 Abflugtage (1.–13.9.) × 3 Ziele × 1 Aufenthalt
        self.assertEqual(len(groups["A Kern: 17 Tage, HAN/SGN/DAD"]), 39)
        # 13 × 2 Gabelflug-Richtungen
        self.assertEqual(len(groups["A Kern: Gabelflug HAN↔SGN, 17 Tage"]), 26)
        # 13 × 3 × 7 weitere Aufenthaltslängen
        self.assertEqual(len(groups["A andere Aufenthaltslängen, HAN/SGN/DAD"]), 273)
        # Rückflugtage 6.10. (1.9.+35) bis 25.10. (13.9.+42), jeder 2. Tag = 10 Tage × 3 Ziele
        self.assertEqual(len(groups["B One-Way zurück"]), 30)
        self.assertEqual(len(all_queries(self.c)), 615)

    def test_departure_window_and_stays(self):
        qs = all_queries(self.c)
        deps = {q.dep_date for q in qs if q.dep_date}
        self.assertEqual(min(deps), date(2027, 9, 1))
        self.assertEqual(max(deps), date(2027, 9, 13))
        for q in qs:
            if q.stay is None:
                continue
            if q.track == "A":
                self.assertTrue(14 <= q.stay <= 21, q.key)
            else:
                self.assertTrue(35 <= q.stay <= 42, q.key)

    def test_report_math(self):
        r = budget_report(self.c)
        expected_per_day = 39 + 26 / 2 + 273 / 7 + 39 / 3 + 52 / 4 + 117 / 3 + 39 / 3 + 30 / 3 + 12
        self.assertAlmostEqual(r["per_day"], expected_per_day)
        self.assertAlmostEqual(r["per_month"], expected_per_day * 30.4)
        self.assertAlmostEqual(r["cost_usd"], r["per_month"] * 0.60 / 1000)
        self.assertLess(r["cost_eur"], 5.0)  # innerhalb des Budgets
        self.assertEqual(monthly_call_cap(self.c), int(5 / 0.9 / 0.0006))

    def test_tenfold_price_exceeds_budget(self):
        r = budget_report(self.c, price_multiplier=10)
        self.assertGreater(r["cost_eur"], 5.0)

    def test_every_query_runs_exactly_once_per_interval(self):
        start = date(2027, 1, 1)
        for g in self.c.schedule:
            n = g["every_days"]
            for q in expand_group(self.c, g):
                hits = sum(due_today(q, start + timedelta(days=i)) for i in range(n))
                self.assertEqual(hits, 1, q.key)

    def test_load_is_spread_evenly(self):
        counts = [len(plan_for_day(self.c, date(2027, 1, 1) + timedelta(days=i)).queries) for i in range(28)]
        self.assertLess(max(counts) - min(counts), 70)
        self.assertAlmostEqual(sum(counts) / len(counts), 179, delta=15)

    def test_plan_cuts_low_priority_when_budget_tight(self):
        tight = cfg(budget={"usd_per_1k_calls": 6.0})
        p = plan_for_day(tight, date(2027, 1, 1), calls_used_this_month=0)
        self.assertLessEqual(len(p.queries) + p.detail_reserve, p.allowed_calls)
        self.assertTrue(p.dropped)
        self.assertTrue(p.reason)
        # Nur die wichtigste Gruppe (Priorität 1) passt noch, und zwar rotierend
        self.assertEqual(set(q.priority for q in p.queries), {1})
        self.assertLessEqual(max(q.priority for q in p.queries), min(q.priority for q in p.dropped))
        p2 = plan_for_day(tight, date(2027, 1, 2), calls_used_this_month=p.allowed_calls)
        covered = {q.key for q in p.queries} | {q.key for q in p2.queries}
        core = [q for q in all_queries(tight) if q.priority == 1]
        self.assertEqual(len(covered), len(core))  # nach 2 Tagen ist jede Kern-Kombination dran gewesen

    def test_plan_stops_when_month_budget_used_up(self):
        p = plan_for_day(self.c, date(2027, 1, 20), calls_used_this_month=monthly_call_cap(self.c))
        self.assertEqual(p.queries, [])


if __name__ == "__main__":
    unittest.main()
