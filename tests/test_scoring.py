import unittest
from datetime import date

from flugtracker.models import Leg, Offer, Query
from flugtracker.scoring import best, combine_one_ways, evaluate, plausible, rank

from helpers import cfg


def offer(price, out=None, back=None, **kw):
    base = dict(query_key=kw.pop("key", f"k{price}"), queried_at="2026-12-20T07:00:00+01:00", track="A",
                kind="roundtrip", dest="HAN", route="FRA ⇄ HAN", dep_date="2027-09-08",
                ret_date="2027-09-25", stay=17, price_pp=price, out=out, back=back)
    base.update(kw)
    return Offer(**base)


GOOD = Leg(stops=1, duration=880, airlines=["LOT"], via=["WAW"], min_layover=165, max_layover=165)


class EvaluateTest(unittest.TestCase):
    def setUp(self):
        self.c = cfg()

    def test_good_flight_is_recommended(self):
        o = evaluate(offer(671, GOOD, GOOD), self.c)
        self.assertTrue(o.recommended)
        self.assertEqual(o.warnings, [])

    def test_two_stops_blocks(self):
        o = evaluate(offer(589, Leg(stops=2, duration=1715), GOOD), self.c)
        self.assertFalse(o.recommended)
        self.assertIn("Hinflug 2 Stopps", o.warnings)

    def test_too_long_blocks(self):
        o = evaluate(offer(600, GOOD, Leg(stops=1, duration=30 * 60)), self.c)
        self.assertFalse(o.recommended)
        self.assertIn("Rückflug 30 Std.", o.warnings)

    def test_exactly_limit_is_ok(self):
        o = evaluate(offer(600, Leg(stops=1, duration=20 * 60), GOOD), self.c)
        self.assertTrue(o.recommended)

    def test_self_transfer_blocks_and_is_first_warning(self):
        o = evaluate(offer(548, GOOD, GOOD, self_transfer=True), self.c)
        self.assertFalse(o.recommended)
        self.assertEqual(o.warnings[0], "Eigener Transfer / getrennte Tickets")

    def test_self_transfer_allowed_by_config(self):
        c = cfg(filters={"allow_self_transfer": True})
        o = evaluate(offer(548, GOOD, GOOD, self_transfer=True), c)
        self.assertTrue(o.recommended)
        self.assertTrue(o.warnings)

    def test_airport_change_blocks(self):
        o = evaluate(offer(640, Leg(stops=1, duration=900, airport_change="CDG→ORY"), GOOD), self.c)
        self.assertFalse(o.recommended)
        self.assertIn("Hinflug Flughafenwechsel (CDG→ORY)", o.warnings)

    def test_soft_warnings_do_not_block(self):
        leg = Leg(stops=1, duration=1100, min_layover=45, max_layover=45, overnight_layover=True)
        o = evaluate(offer(650, leg, GOOD), self.c)
        self.assertTrue(o.recommended)
        self.assertIn("Hinflug kurzer Umstieg (45 Min.)", o.warnings)
        self.assertIn("Hinflug Umstieg über Nacht", o.warnings)
        long = evaluate(offer(650, Leg(stops=1, duration=1150, max_layover=9 * 60), GOOD), self.c)
        self.assertIn("Hinflug langer Umstieg (9 Std.)", long.warnings)

    def test_unverified_return_gets_note(self):
        o = evaluate(offer(671, GOOD, None), self.c)
        self.assertTrue(o.recommended)
        self.assertEqual(o.note, "Rückflug-Details nicht geprüft")

    def test_plausible(self):
        self.assertFalse(plausible(None, self.c))
        self.assertFalse(plausible(67.1, self.c))  # z. B. Komma-Fehler
        self.assertFalse(plausible(67100, self.c))
        self.assertTrue(plausible(671, self.c))
        self.assertTrue(plausible(320, self.c, one_way=True))


class RankingTest(unittest.TestCase):
    def test_two_rankings(self):
        c = cfg()
        offers = [evaluate(offer(548, GOOD, GOOD, self_transfer=True), c),
                  evaluate(offer(671, GOOD, GOOD), c),
                  evaluate(offer(589, Leg(stops=2, duration=1715), GOOD), c),
                  evaluate(offer(712, GOOD, GOOD), c)]
        self.assertEqual([o.price_pp for o in rank(offers, True)], [671, 712])
        self.assertEqual([o.price_pp for o in rank(offers, False)], [548, 589, 671, 712])
        self.assertEqual(best(offers, True).price_pp, 671)
        self.assertEqual(best(offers).price_pp, 548)


class OneWayComboTest(unittest.TestCase):
    def test_combines_within_stay_window(self):
        c = cfg()
        out = [evaluate(offer(360, GOOD, None, kind="oneway_out", key="o1", ret_date=None, stay=None), c),
               evaluate(offer(300, Leg(stops=2, duration=2000), None, kind="oneway_out", key="o2", ret_date=None, stay=None), c)]
        back = [evaluate(offer(330, None, GOOD, kind="oneway_back", key="b1", dep_date=None, ret_date="2027-10-15", stay=None), c),
                evaluate(offer(250, None, GOOD, kind="oneway_back", key="b2", dep_date=None, ret_date="2027-11-30", stay=None), c),
                evaluate(offer(340, None, GOOD, kind="oneway_back", key="b3", dep_date=None, ret_date="2027-10-17", stay=None, dest="SGN"), c)]
        combos = combine_one_ways(out, back, c)
        by_dest = {x.dest: x for x in combos}
        self.assertEqual(set(by_dest), {"HAN", "HAN/SGN"})
        han = by_dest["HAN"]
        self.assertEqual(han.price_pp, 690)  # 2-Stopp-Hinflug ignoriert, 30.11. außerhalb 35–42 Tage
        self.assertEqual(han.stay, 37)
        self.assertEqual(han.kind, "2x_oneway")
        self.assertTrue(han.recommended)
        self.assertIn("2 One-Way-Tickets", han.note)


if __name__ == "__main__":
    unittest.main()
