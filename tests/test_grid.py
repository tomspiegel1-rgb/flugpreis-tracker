"""Preisraster: jede Kombination 1.–15.9. × 16.–30.9., ohne das Kontingent zu überschreiten."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from flugtracker import runner
from flugtracker.analysis import build_view
from flugtracker.config import load_config
from flugtracker.grid import all_jobs, all_pairs, plan_grid
from flugtracker.http import ApiError
from flugtracker.models import Query
from flugtracker.notify import compose
from flugtracker.planner import budget_report
from flugtracker.providers import fluege, serpapi, toolzer
from flugtracker.providers.mock import MockProvider
from flugtracker.storage import Store

from helpers import ROOT


def conf(primary):
    c = load_config(ROOT / "config.toml")
    c.raw["providers"]["primary"] = primary
    return c


class CoverageTest(unittest.TestCase):
    def test_every_combination_exactly_as_requested(self):
        want = {(date(2027, 9, a), date(2027, 9, b)) for a in range(1, 16) for b in range(16, 31)}
        self.assertEqual(len(want), 225)
        for primary, per_dest in (("toolzer", 9), ("serpapi", 15)):
            c = conf(primary)
            jobs = all_jobs(c)
            self.assertEqual(len(jobs), per_dest * len(c.grid_dests))
            for dest in c.grid_dests:
                self.assertEqual({p for j in jobs if j.dest == dest for p in j.pairs()}, want)

    def test_budget(self):
        free, paid = budget_report(conf("serpapi")), budget_report(conf("toolzer"))
        self.assertEqual(free["cost_eur"], 0)
        self.assertLess(free["per_month"], 250)
        self.assertAlmostEqual(paid["per_day"], 27 + 12)
        self.assertLess(paid["cost_eur"], 2)


class ParserTest(unittest.TestCase):
    def test_toolzer_requests_and_grid(self):
        c, seen = conf("toolzer"), []
        p = toolzer.ToolzerProvider("k", c)

        def fake(url, params, **kw):
            seen.append((url, params))
            return {"data": {"currency": "EUR", "cells": [
                {"departure_date": "2027-09-01", "return_date": "2027-09-16", "price": 671},
                {"departure_date": "2027-09-02", "return_date": "2027-09-16", "price": None}]}}
        with mock.patch.object(toolzer, "request_json", fake):
            for j in all_jobs(c):
                got = p.grid(j)
                dep, ret = (date.fromisoformat(seen[-1][1][k]) for k in ("departure_date", "return_date"))
                # Der Dienst liefert ±3 Tage um die Mitte – das muss genau unser Fenster sein
                self.assertEqual((dep - timedelta(3), dep + timedelta(3)), (j.deps[0], j.deps[-1]))
                self.assertEqual((ret - timedelta(3), ret + timedelta(3)), (j.rets[0], j.rets[-1]))
        self.assertEqual(got[(date(2027, 9, 1), date(2027, 9, 16))], 671)
        self.assertIsNone(got[(date(2027, 9, 2), date(2027, 9, 16))])
        self.assertEqual(seen[0][1]["stops"], "one_stop")
        self.assertEqual(p.calls, 27)
        with self.assertRaises(ApiError):
            toolzer.parse_grid({"data": {"currency": "USD", "cells": []}})

    def test_toolzer_flights_and_booking(self):
        seg = {"departure_airport": {"code": "FRA"}, "arrival_airport": {"code": "WAW"}, "airline": "LOT",
               "flight_number": "LO 380", "departure_time": "2027-09-08T12:00", "arrival_time": "2027-09-08T13:45",
               "duration_minutes": 105}
        seg2 = {**seg, "departure_airport": {"code": "WAW"}, "arrival_airport": {"code": "HAN"},
                "departure_time": "2027-09-08T16:00", "arrival_time": "2027-09-09T07:00", "duration_minutes": 600}
        o = toolzer.parse_flights({"data": {"best_flights": [{"price": 671, "duration_minutes": 840,
            "segments": [seg, seg2], "layovers": [{"duration_minutes": 135}], "departure_token": "t"}]}})[0]
        self.assertEqual((o.price, o.stops, o.layovers[0].minutes, o.departure_token), (671, 1, 135, "t"))
        self.assertEqual(toolzer.parse_flights({"data": None, "details": {"reason": "no_results"}}), [])
        b = toolzer.parse_booking({"data": {"options": [{"seller": "Opodo", "price": 660, "booking_url": "https://x"}]}})[0]
        self.assertEqual((b.seller, b.price, b.link, b.separate_tickets), ("Opodo", 660, "https://x", None))

    def test_serpapi_calendar(self):
        c, seen = conf("serpapi"), []
        p = serpapi.SerpApiProvider("k", c)

        def fake(url, params, **kw):
            seen.append(params)
            return {"prices": [{"outbound_date": "2027-09-01", "return_date": "2027-09-16", "price": 671}]}
        with mock.patch.object(serpapi, "request_json", fake):
            got = p.grid(all_jobs(c)[0])
        self.assertEqual(got, {(date(2027, 9, 1), date(2027, 9, 16)): 671})
        self.assertEqual((seen[0]["date_range_start"], seen[0]["date_range_end"], seen[0]["stops"]),
                         ("2027-09-01", "2027-09-30", 2))

    def test_fluege_de(self):
        it = {"price": {"currency_code": "EUR", "total_decimal": "765.10"}, "booking_url": "https://www.fluege.de/x",
              "outbound": {"segments": [{"legs": [{"carrier": "AI"}, {"carrier": "AI"}]}]}}
        self.assertEqual(fluege.parse_offer({"result": {"structuredContent": {"itineraries": [it]}}}),
                         {"price_pp": 765.10, "airline": "AI", "link": "https://www.fluege.de/x"})
        self.assertIsNone(fluege.parse_offer({"result": {"structuredContent": {"itineraries": []}, "isError": True}}))


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"FLUG_DATA_DIR": self.tmp.name})
        self.env.start()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def go(self, c, day):
        return runner.run(c, force=True, today=day, mode="mock", notify=False)

    def test_paid_checks_all_combinations_every_day(self):
        c = conf("toolzer")
        for d in (1, 2):
            info = self.go(c, date(2027, 1, d))
            self.assertEqual((info["status"], info["combos"]), ("ok", 675))
        view = build_view(self.store, c, date(2027, 1, 2))
        g = view["grid"]
        self.assertEqual((g["fresh"], g["checked"], g["total"]), (675, 675, 675))
        self.assertTrue(all(x["prev"] for cells in g["cells"].values() for x in cells.values()))
        self.assertTrue(view["movers"])
        best = view["tracks"]["A"]["best_rec"]
        self.assertTrue(best["verified"])
        self.assertEqual(list(view["tracks"]), ["A"])
        text = compose(c, view, {"status": "ok"})[1]
        self.assertIn("675 von 675 heute geprüft", text)

    def test_free_never_exceeds_quota_and_completes_grid(self):
        c, used = conf("serpapi"), {}
        for i in range(70):  # Start kurz vor Monatsende: schwierigster Fall
            day = date(2026, 12, 24) + timedelta(days=i)
            info = self.go(c, day)
            self.assertEqual(info["status"], "ok")
            used[i] = info["calls"]
            g = build_view(self.store, c, day)["grid"]
            self.assertEqual(g["checked"], 450)
            self.assertLessEqual(max(x["age"] for cells in g["cells"].values() for x in cells.values()), 5)
        # egal an welchem Tag der Abrechnungsmonat des Anbieters beginnt
        for start in used:
            self.assertLessEqual(sum(used.get(start + k, 0) for k in range(31)), 250, start)

    def test_free_manual_reruns_stay_in_quota(self):
        c = conf("serpapi")
        for used in range(0, 300, 7):
            for checked in ({}, {"x": "2027-01-01"}):
                p = plan_grid(c, date(2027, 1, 31), used, checked)
                self.assertLessEqual(used + len(p.jobs), max(250, used))

    def test_partial_failure_keeps_old_prices(self):
        c = conf("toolzer")
        self.go(c, date(2027, 1, 1))
        bad = {j.key for j in all_jobs(c)[:3]}
        with mock.patch.object(runner, "make_primary", lambda cfg, m, d: MockProvider(cfg, d, fail_keys=bad)):
            info = self.go(c, date(2027, 1, 2))
        self.assertEqual(info["status"], "ok")
        self.assertEqual(len([e for e in info["errors"] if "Raster" in e]), 3)
        g = build_view(self.store, c, date(2027, 1, 2))["grid"]
        self.assertEqual(g["checked"], 675)
        self.assertLess(g["fresh"], 675)

    def test_wrong_key_and_unsupported_source_abort(self):
        class Denied(MockProvider):
            def grid(self, job):
                raise ApiError("HTTP 402", status=402)
        with mock.patch.object(runner, "make_primary", lambda cfg, m, d: Denied(cfg, d)):
            info = self.go(conf("toolzer"), date(2027, 1, 1))
        self.assertEqual(info["status"], "failed")
        self.assertIn("Guthaben", info["message"])

    def test_outdated_detail_offer_is_dropped(self):
        c = conf("toolzer")
        self.go(c, date(2027, 1, 1))
        best = build_view(self.store, c, date(2027, 1, 1))["tracks"]["A"]["best_rec"]
        pair = (date.fromisoformat(best["dep_date"]), date.fromisoformat(best["ret_date"]))
        self.store.save_grid(date(2027, 1, 2), {best["dest"]: {pair: 1500.0}}, [])
        after = build_view(self.store, c, date(2027, 1, 2))["tracks"]["A"]
        self.assertNotIn(best["query_key"], [o["query_key"] for o in after["ranking_any"]])


if __name__ == "__main__":
    unittest.main()
