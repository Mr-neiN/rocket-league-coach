import time
import unittest

import plan
from engine import GREAT, MECHANICS, MISS, OK, Check, Result

NOW = time.mktime((2026, 12, 26, 20, 0, 0, 0, 0, -1))
DAY = 86400


def tries(scores, days_ago=0):
    return [{"score": s, "time": NOW - days_ago * DAY - (len(scores) - i) * 10} for i, s in enumerate(scores)]


def history(**given):
    return {m: given.get(m, tries([95] * 20)) for m in MECHANICS}


def picked(p):
    return [i["mechanic"] for i in p["items"]]


class Need(unittest.TestCase):
    def test_worse_needs_more(self):
        self.assertGreater(plan.need(tries([30] * 20), NOW)[0], plan.need(tries([70] * 20), NOW)[0])

    def test_reasons(self):
        self.assertIn("haven't tried", plan.need([], NOW)[1])
        self.assertIn("Only 3", plan.need(tries([50] * 3), NOW)[1])
        self.assertIn("from 90 to 60", plan.need(tries([90] * 20 + [60] * 20), NOW)[1])
        self.assertIn("4 days", plan.need(tries([90] * 20, 4), NOW)[1])
        self.assertIn("average 40", plan.need(tries([40] * 20), NOW)[1])

    def test_improving_is_not_slipping(self):
        self.assertEqual(plan.need(tries([20] * 20 + [60] * 20), NOW)[0], 40)

    def test_after_midnight_is_the_same_day(self):
        late = time.mktime((2026, 12, 27, 2, 0, 0, 0, 0, -1))
        self.assertEqual(plan.day(late), plan.day(NOW))
        self.assertNotEqual(plan.day(late + 3 * 3600), plan.day(NOW))


class Make(unittest.TestCase):
    def test_weakest_first_choice_easiest_first_in_order(self):
        p = plan.make(history(carry=tries([20] * 20), speedflip=tries([60] * 20), kuxir=tries([40] * 20)), NOW)
        self.assertEqual(picked(p), ["speedflip", "kuxir", "carry"])

    def test_one_per_folder(self):
        p = plan.make(history(speedflip=tries([10] * 20), halfflip=tries([11] * 20), wavedash=tries([12] * 20)), NOW)
        folders = [MECHANICS[m]["folder"] for m in picked(p)]
        self.assertEqual(len(set(folders)), 3)

    def test_new_player_gets_a_full_plan(self):
        self.assertEqual(len(plan.make({m: [] for m in MECHANICS}, NOW)["items"]), 3)

    def test_at_most_one_new_mechanic(self):
        self.assertEqual(sum(not h for h in map(history(flick90=[], zapdash=[]).get, picked(
            plan.make(history(flick90=[], zapdash=[]), NOW)))), 1)

    def test_never_recoveries(self):
        self.assertNotIn("recovery", picked(plan.make(history(recovery=tries([0] * 20)), NOW)))

    def test_skip(self):
        self.assertNotIn("carry", picked(plan.make(history(carry=tries([0] * 20)), NOW, ["carry"])))

    def test_aim(self):
        self.assertIsNone(plan.aim(tries([90] * 4)))
        self.assertEqual(plan.aim(tries([10] * 20)), 2)
        self.assertEqual(plan.aim(tries([90, 10] * 10)), 10)
        self.assertEqual(plan.aim(tries([90] * 20)), 15)


class Follow(unittest.TestCase):
    def test_counts_only_since_the_plan(self):
        h = history(carry=tries([10] * 20))
        p = plan.make(h, NOW)
        item = next(i for i in p["items"] if i["mechanic"] == "carry")
        self.assertEqual(plan.done(p, item, h), (0, 0))
        h["carry"] += [{"score": 90, "time": NOW + 5}, {"score": 20, "time": NOW + 9}]
        self.assertEqual(plan.done(p, item, h), (2, 1))

    def test_counts_a_try_in_the_same_second(self):
        h = history()
        p = plan.make(h, NOW + 0.4)
        m = p["items"][0]
        h[m["mechanic"]] = h[m["mechanic"]] + [{"score": 90, "time": round(NOW + 0.45)}]
        self.assertEqual(plan.done(p, m, h), (1, 1))

    def test_moves_on_and_ends(self):
        h = history()
        p = plan.make(h, NOW)
        for m in picked(p):
            self.assertEqual(plan.next_item(p, h)["mechanic"], m)
            h[m] = h[m] + [{"score": 90, "time": NOW + 5}] * plan.TRIES
        self.assertIsNone(plan.next_item(p, h))

    def test_saved_plan(self):
        p = plan.make(history(), NOW)
        self.assertTrue(plan.usable(p, NOW + 3600))
        self.assertFalse(plan.usable(p, NOW + DAY))
        for broken in (None, {}, {"made": NOW, "items": []}, {"made": NOW, "items": [{"mechanic": "gone"}]}):
            self.assertFalse(plan.usable(broken, NOW))


class Sums(unittest.TestCase):
    def result(self, *checks):
        return Result("carry", True, 50, "", [Check(n, g, "", "", t, w) for n, g, t, w in checks], None, None)

    def test_fix_first(self):
        r = self.result(("Spot", MISS, "Tap", 3), ("End", OK, "Slow", 3), ("Time", GREAT, "x", 9))
        self.assertEqual(plan.fix_first([r, r]), ("Spot", "0 of 2", "Tap"))
        self.assertIsNone(plan.fix_first([self.result(("Time", GREAT, "x", 9))]))
        self.assertIsNone(plan.fix_first([]))
        self.assertEqual(plan.fix_first([self.result(("A", GREAT, "", 0), ("B", MISS, "", 0))]), ("B", "0 of 1", ""))

    def test_progress(self):
        self.assertEqual(plan.progress([]), (None, None))
        self.assertEqual(plan.progress(tries([50] * 4)), (None, 50))
        self.assertEqual(plan.progress(tries([40] * 6 + [80] * 6)), (40, 80))
        self.assertEqual(plan.progress(tries([40] * 20 + [0] * 9 + [80] * 20)), (40, 80))

    def test_curve_marks_new_days(self):
        c = plan.curve(tries([10, 20], 1) + tries([60]))
        self.assertEqual([m for _, m in c], [False, False, True])
        self.assertEqual(c[-1][0], 30)


if __name__ == "__main__":
    unittest.main()
