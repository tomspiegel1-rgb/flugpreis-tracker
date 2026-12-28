import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from flugtracker import runner
from flugtracker.analysis import build_view
from flugtracker.dashboard import build_site
from flugtracker.http import ApiError
from flugtracker.models import Query
from flugtracker.notify import compose
from flugtracker.providers.serpent import SerpentProvider
from flugtracker.storage import Store

from helpers import cfg, fixture


class FixtureProvider(SerpentProvider):
    """Antwortet mit den gespeicherten Beispielantworten."""

    def __init__(self, c):
        super().__init__("k", c)

    def _call(self, params):
        self.calls += 1
        if params.get("booking_token"):
            return fixture("serpent_booking.json")
        if params.get("departure_token"):
            return fixture("serpent_return_han.json")
        return fixture("serpent_roundtrip_han.json")


class VerifyTest(unittest.TestCase):
    def test_verify_picks_good_return_and_clean_seller(self):
        c = cfg()
        p = FixtureProvider(c)
        q = Query("A", "roundtrip", "FRA", "HAN", "HAN", date(2027, 9, 8), date(2027, 9, 25))
        from flugtracker.scoring import select_offers
        found = {q.key: select_offers(q, p.search(q), p.name, c, keep=10)}
        errors = []
        runner.verify_top(p, {q.key: q}, found, c, errors, 12, date(2026, 12, 20))
        lot = next(o for o, _ in found[q.key] if o.airlines == ["LOT"])
        self.assertTrue(lot.verified)
        self.assertEqual(lot.back.via, ["WAW"])  # 2-Stopp-Rückflug (652 €) wurde verworfen
        self.assertEqual(lot.seller, "Opodo")  # Kiwi.com wäre getrennte Tickets
        self.assertEqual(lot.price_pp, 662)
        self.assertFalse(lot.self_transfer)
        self.assertTrue(lot.recommended)
        self.assertEqual(errors, [])


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"FLUG_DATA_DIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_mock_run_end_to_end_and_dashboard(self):
        c = cfg()
        for d in (date(2026, 12, 19), date(2026, 12, 20)):
            info = runner.run(c, force=True, today=d, mode="mock", notify=False)
            self.assertEqual(info["status"], "ok")
            self.assertGreater(info["offers"], 100)
        store = Store(Path(self.tmp.name))
        st = store.state()
        self.assertEqual(st["last_success_date"], "2026-12-20")
        self.assertGreater(st["month_calls"]["2026-12"], 300)
        view = build_view(store, c, date(2026, 12, 20))
        a = view["tracks"]["A"]["best_rec"]
        self.assertIsNotNone(a)
        self.assertTrue(a["recommended"])
        self.assertEqual(a["price_total"], round(a["price_pp"] * 2, 2))
        self.assertIsNotNone(view["tracks"]["A"]["yesterday_rec"])
        self.assertTrue(view["movers"])
        self.assertTrue(any(c_["kind"] == "2x_oneway" for c_ in view["cells"]))
        out = Path(self.tmp.name) / "site"
        build_site(c, store, out, date(2026, 12, 20), "mock")
        self.assertTrue((out / "index.html").exists())
        self.assertIn("window.FLIGHT_DATA=", (out / "data.js").read_text())
        subject, text, _ = compose(c, view, {"status": "ok"})
        self.assertIn("€ p. P.", text)
        self.assertIn("Spur A", text)

    def test_api_outage_keeps_old_data(self):
        c = cfg()
        runner.run(c, force=True, today=date(2026, 12, 19), mode="mock", notify=False)
        store = Store(Path(self.tmp.name))
        before = store.load_offers(date(2026, 12, 19))

        class Broken(SerpentProvider):
            def _call(self, params):
                raise ApiError("HTTP 503", status=503, retryable=True)

        with mock.patch.object(runner, "make_primary", lambda *a: Broken("k", c)):
            info = runner.run(c, force=True, today=date(2026, 12, 20), mode="live", notify=False)
        self.assertEqual(info["status"], "failed")
        self.assertIn("8 Abfragen", info["message"])
        self.assertEqual(len(store.load_offers(date(2026, 12, 19))), len(before))
        self.assertEqual(store.state()["last_success_date"], "2026-12-19")
        view = build_view(store, c, date(2026, 12, 20))
        self.assertIsNotNone(view["tracks"]["A"]["best_rec"])  # Dashboard zeigt weiter den letzten Stand

    def test_invalid_key_aborts_immediately(self):
        c = cfg()

        class Denied(SerpentProvider):
            def _call(self, params):
                raise ApiError("HTTP 401", status=401)

        with mock.patch.object(runner, "make_primary", lambda *a: Denied("k", c)):
            info = runner.run(c, force=True, today=date(2026, 12, 20), mode="live", notify=False)
        self.assertEqual(info["status"], "failed")
        self.assertEqual(len(info["errors"]), 1)

    def test_missing_key_fails_cleanly(self):
        with mock.patch.dict(os.environ, {"SERPENT_API_KEY": ""}):
            info = runner.run(cfg(), force=True, today=date(2026, 12, 20), mode="live", notify=False)
        self.assertEqual(info["status"], "failed")
        self.assertIn("SERPENT_API_KEY", info["message"])

    def test_skip_rules(self):
        c = cfg()
        st = {}
        self.assertEqual(runner.should_skip(cfg(general={"paused": True}), date(2027, 1, 1), st, True, False, 8), "paused")
        self.assertEqual(runner.should_skip(c, date(2027, 9, 14), st, True, False, 8), "ended")
        self.assertIsNone(runner.should_skip(c, date(2027, 9, 13), st, True, False, 8))
        self.assertEqual(runner.should_skip(c, date(2027, 1, 1), st, True, False, 6), "too_early")
        self.assertEqual(runner.should_skip(c, date(2027, 1, 1), {"last_success_date": "2027-01-01"}, True, False, 8),
                         "already_done")
        failed = [{"date": "2027-01-01", "status": "failed"}]
        self.assertIsNone(runner.should_skip(c, date(2027, 1, 1), {"runs": failed}, True, False, 8))
        self.assertEqual(runner.should_skip(c, date(2027, 1, 1), {"runs": failed * 2}, True, False, 8), "already_tried")
        self.assertIsNone(runner.should_skip(cfg(general={"paused": True}), date(2027, 1, 1), st, True, True, 6))
        # manueller Start (nicht per Zeitplan) ignoriert Uhrzeit und "schon gelaufen"
        self.assertIsNone(runner.should_skip(c, date(2027, 1, 1), {"last_success_date": "2027-01-01"}, False, False, 3))


if __name__ == "__main__":
    unittest.main()
