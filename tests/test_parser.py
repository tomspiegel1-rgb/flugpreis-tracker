import unittest
from datetime import date

from flugtracker.http import ApiError
from flugtracker.models import Query
from flugtracker.providers import serpapi, serpent, travelpayouts
from flugtracker.scoring import select_offers

from helpers import cfg, fixture

Q_HAN = Query("A", "roundtrip", "FRA", "HAN", "HAN", date(2027, 9, 8), date(2027, 9, 25))


class SerpentParserTest(unittest.TestCase):
    def setUp(self):
        self.opts = serpent.parse_flights(fixture("serpent_roundtrip_han.json"))

    def test_parses_all_rows_with_segments(self):
        self.assertEqual(len(self.opts), 5)

    def test_lot_example_from_plausibility_check(self):
        """Stand 20.12.2026: LOT über Warschau, 8.–25.9., 671 € p. P."""
        lot = self.opts[0]
        self.assertEqual(lot.price, 671.0)
        self.assertEqual(lot.airlines, ["LOT"])
        self.assertEqual(lot.stops, 1)
        self.assertEqual(lot.total_duration, 880)
        self.assertEqual(lot.layovers[0].airport, "WAW")
        self.assertEqual(lot.layovers[0].minutes, 165)
        self.assertFalse(lot.layovers[0].overnight)
        self.assertIsNone(lot.self_transfer)
        self.assertEqual(lot.departure_token, "dep-LOT")

    def test_self_transfer_and_airport_change(self):
        st = self.opts[1]
        self.assertTrue(st.self_transfer)
        self.assertEqual(st.layovers[0].airport_change, "BKK→DMK")

    def test_two_stops_overnight(self):
        ai = self.opts[2]
        self.assertEqual(ai.stops, 2)
        self.assertTrue(ai.layovers[1].overnight)

    def test_null_price_kept_but_not_plausible(self):
        self.assertIsNone(self.opts[4].price)
        picked = select_offers(Q_HAN, self.opts, "serpent", cfg(), keep=10)
        self.assertEqual(len(picked), 4)

    def test_plausibility_range_han(self):
        """Günstigster empfohlener Preis muss im Bereich vom 20.12.2026 liegen (630–710 €)."""
        picked = select_offers(Q_HAN, self.opts, "serpent", cfg(), keep=10)
        rec = [o for o, _ in picked if o.recommended]
        self.assertTrue(rec)
        cheapest = min(o.price_pp for o in rec)
        self.assertGreaterEqual(cheapest, 630)
        self.assertLessEqual(cheapest, 710)
        self.assertEqual(cheapest, 671)

    def test_error_payload(self):
        with self.assertRaises(ApiError):
            serpent.parse_flights({"success": False, "error": "invalid_parameter"})
        with self.assertRaises(ApiError):
            serpent.parse_flights({"success": True})

    def test_booking_separate_tickets(self):
        b = serpent.parse_booking(fixture("serpent_booking.json"))
        self.assertEqual([x.seller for x in b], ["Kiwi.com", "Opodo", "LOT"])
        self.assertTrue(b[0].separate_tickets)
        self.assertFalse(b[1].separate_tickets)
        self.assertEqual(b[1].price, 662)

    def test_params_roundtrip_openjaw_oneway(self):
        p = serpent.SerpentProvider("k", cfg())
        rt = p.base_params(Q_HAN)
        self.assertEqual((rt["departure_id"], rt["arrival_id"], rt["return_date"]), ("FRA", "HAN", "2027-09-25"))
        self.assertEqual(rt["adults"], 1)
        self.assertEqual(rt["currency"], "EUR")
        oj = p.base_params(Query("A", "openjaw", "FRA", "HAN", "SGN", date(2027, 9, 8), date(2027, 9, 25)))
        self.assertEqual(oj["multi_city"], "FRA:HAN:2027-09-08,SGN:FRA:2027-09-25")
        ob = p.base_params(Query("B", "oneway_back", "FRA", None, "SGN", None, date(2027, 10, 15)))
        self.assertEqual((ob["departure_id"], ob["arrival_id"], ob["outbound_date"]), ("SGN", "FRA", "2027-10-15"))
        self.assertNotIn("return_date", ob)


class SerpApiParserTest(unittest.TestCase):
    def test_parse(self):
        opts = serpapi.parse_flights(fixture("serpapi_roundtrip_sgn.json"))
        self.assertEqual(len(opts), 2)
        tk, af = opts
        self.assertEqual(tk.price, 718)
        self.assertEqual(tk.layovers[0].minutes, 140)
        self.assertTrue(tk.layovers[0].overnight)
        self.assertEqual(tk.segments[0].dep_time, "2027-09-08T18:55")
        self.assertEqual(af.layovers[0].airport_change, "CDG→ORY")
        self.assertTrue(af.self_transfer)

    def test_no_results_is_empty(self):
        self.assertEqual(serpapi.parse_flights({"error": "Google Flights hasn't returned any results for this query."}), [])

    def test_openjaw_params(self):
        p = serpapi.SerpApiProvider("k", cfg()).base_params(
            Query("A", "openjaw", "FRA", "HAN", "SGN", date(2027, 9, 8), date(2027, 9, 25)))
        self.assertEqual(p["type"], 3)
        self.assertIn('"SGN"', p["multi_city_json"])


class TravelpayoutsParserTest(unittest.TestCase):
    def test_parse_and_window(self):
        rows = travelpayouts.parse_prices(fixture("travelpayouts_han.json"))
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0]["link"].startswith("https://www.aviasales.com/search/"))

        class Fake(travelpayouts.TravelpayoutsProvider):
            def month_prices(self, dest):
                return rows

        tp = Fake("t", cfg())
        a = tp.cheapest("HAN", 14, 21)
        self.assertEqual((a["price_pp"], a["stay"]), (655.0, 17))  # 20.9. liegt außerhalb des Hinflugfensters
        b = tp.cheapest("HAN", 35, 49)
        self.assertEqual(b["price_pp"], 590.0)


if __name__ == "__main__":
    unittest.main()
