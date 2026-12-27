"""Plays made-up moments, with known right answers, through the live detectors."""
import math
import unittest

from engine import MECHANICS
from flights import P
from watch import KINDS, Watcher, grade_measured, summarise

FAR = (0, 0, 93)  # a ball lying still, out of the way


def moment(t, car, vel, ball=FAR, spin=(0, 0, 0), yaw=0, pitch=0, roll=0, wheels=0, flags=0, stick=0):
    return P(t, *car, *vel, yaw, pitch, roll, *ball, *spin, wheels, flags, stick, 0, 0)


def film(seconds, frame, rate=60):
    """frame(t) -> keyword arguments for moment()."""
    return [moment(i / rate, **frame(i / rate)) for i in range(int(seconds * rate))]


def watch(points):
    w = Watcher()
    return [found for p in points for found in w.feed(p)]


def only(kind, points):
    return [m for name, m in watch(points) if name == kind]


def by_name(result, name):
    return next(c for c in result.checks if c.name == name)


def landing(roll_until=0.0, yaw=0, after=1400, extra=lambda t: {}):
    """A second in the air at 1400, touching down at 1.2 s; wheels flat from roll_until on."""
    def frame(t):
        air, z = 0.2 < t < 1.2, 17 + max(0, 325 * (t - 0.2) * (1.2 - t))
        flat = not air and (t < 1 or t >= 1.2 + roll_until)
        speed = 1400 if t < 1.2 else after
        return {"car": (1000 + speed * (t - 1.2), 2000, z), "vel": (speed, 0, 325 - 650 * (t - 0.2) if air else 0),
                "yaw": yaw, "roll": 0 if flat or air else 180, "wheels": 4 if flat else 0, **extra(t)}
    return film(2.5 + roll_until, frame)


class RecoveryTests(unittest.TestCase):
    def test_clean(self):
        [m] = only("recovery", landing())
        self.assertLess(m["settle"], 20)
        self.assertEqual(m["off"], 0)
        self.assertEqual(grade_measured("recovery", m).score, 100)

    def test_on_the_roof(self):
        [m] = only("recovery", landing(roll_until=0.6, after=700))
        self.assertAlmostEqual(m["settle"], 600, delta=40)
        self.assertIn("wheels under you", grade_measured("recovery", m).headline)

    def test_never_gets_up(self):
        [m] = only("recovery", landing(roll_until=2.0, after=700))
        self.assertIsNone(m["settle"])
        self.assertLess(grade_measured("recovery", m).score, 20)

    def test_sideways(self):
        [m] = only("recovery", landing(yaw=70))
        self.assertEqual(m["off"], 70)
        self.assertIn("way you're flying", grade_measured("recovery", m).headline)

    def test_wavedash_is_not_a_bad_landing(self):
        def dash(t):
            return {"wheels": 2, "flags": 1 if t < 1.25 else 7} if 1.2 <= t < 1.4 else {}
        self.assertEqual(only("recovery", landing(extra=dash)), [])

    def test_flip_reset_is_not_a_landing(self):
        pts = film(1.5, lambda t: {"car": (0, 0, 900), "vel": (900, 0, 0), "ball": (0, 0, 1030),
                                   "spin": (900, 0, 0), "wheels": 4 if 0.8 < t < 0.9 else 0})
        self.assertEqual(only("recovery", pts), [])


def carrying(seconds, ahead=45, jump=False, drift=0):
    def frame(t):
        x = -2000 + 900 * t
        off = max(0, t - seconds)
        spot = ahead + drift * t + (0 if jump else 900 * off)
        return {"car": (x, 0, 17), "vel": (900, 0, 0), "ball": (x + spot, 0, 150 if off == 0 or jump else 93),
                "spin": (900, 0, 0), "wheels": 0 if jump and off else 4, "flags": 1 if jump and off else 0}
    return film(seconds + 1, frame)


class CarryTests(unittest.TestCase):
    def test_good_carry(self):
        [m] = only("carry", carrying(4, jump=True))
        self.assertAlmostEqual(m["seconds"], 4, delta=0.1)
        self.assertEqual((m["good"], m["end"], m["ahead"]), (1, "jump", 45))
        self.assertEqual(grade_measured("carry", m).score, 100)

    def test_rolls_off_the_front(self):
        [m] = only("carry", carrying(2, drift=40))
        self.assertEqual(m["end"], "front")
        self.assertIn("Speed up", grade_measured("carry", m).headline)

    def test_too_far_back(self):
        [m] = only("carry", carrying(3, ahead=-30))
        self.assertEqual(m["good"], 0)

    def test_short_one_is_ignored(self):
        self.assertEqual(only("carry", carrying(0.6)), [])

    def test_ball_in_front_is_not_a_carry(self):
        pts = film(3, lambda t: {"car": (900 * t, 0, 17), "vel": (900, 0, 0), "ball": (900 * t + 170, 0, 93),
                                 "spin": (900, 0, 0), "wheels": 4})
        self.assertEqual(only("carry", pts), [])


def touches(times, gap=200, end=3.0, hit=250, wall=True, boost=0):
    """Air dribble: the ball is knocked on at each time, and the car stays gap behind between touches."""
    pts, ball, spin = [], [0, -3000, 900], [0, 800, 200]
    for i in range(int(end * 60)):
        t = i / 60
        spin[2] -= 650 / 60
        if any(abs(t - x) < 1 / 121 for x in times):
            spin[2] += hit
        ball = [b + s / 60 for b, s in zip(ball, spin)]
        near = min(abs(t - x) for x in times) < 0.06
        pts.append(moment(t, (ball[0], ball[1] - (150 if near else gap), ball[2] - 20), spin, ball, spin, yaw=90))
    # Taking off first, from the side wall or the floor, well before the ball is touched.
    spot = dict(car=(4080, -3300, 900), roll=-90) if wall else dict(car=(300, -3300, 17))
    start = [moment(-0.5 + i / 60, vel=(0, 0, 0), wheels=4, ball=tuple(pts[0][10:13]),
                    spin=(0, 800, 200), **spot) for i in range(12)]
    first = pts[0]
    start += [moment(-0.3 + i / 60, tuple(a + (b - a) * (i + 1) / 18 for a, b in zip(spot["car"], first[1:4])),
                     (0, 0, 0), tuple(first[10:13]), (0, 800, 200)) for i in range(17)]
    return start + [p._replace(boost=boost) for p in pts]


class AirDribbleTests(unittest.TestCase):
    def test_carry(self):
        found = only("airdribble", touches([0.3, 0.7, 1.1, 1.5, 1.9], end=4.5))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["touches"], 5)
        self.assertAlmostEqual(found[0]["seconds"], 1.6, delta=0.05)
        self.assertGreaterEqual(grade_measured("airdribble", found[0]).score, 85)

    def test_soft_touches_count(self):
        [m] = only("airdribble", touches([0.3, 0.7, 1.1], hit=40, end=3.5))
        self.assertEqual(m["touches"], 3)

    def test_too_far_apart(self):
        [m] = only("airdribble", touches([0.3, 0.9, 1.5], gap=500, end=4))
        self.assertAlmostEqual(m["gap"], 500, delta=5)
        self.assertIn("gets away", grade_measured("airdribble", m).headline)

    def test_floor_and_wall_starts_are_told_apart(self):
        for wall, mine, other in ((True, "airdribble", "groundair"), (False, "groundair", "airdribble")):
            pts = touches([0.3, 0.7, 1.1, 1.5, 1.9], end=4.5, wall=wall)
            self.assertEqual((len(only(mine, pts)), len(only(other, pts))), (1, 0))
            self.assertEqual(only(mine, pts)[0]["touches"], 5)

    def test_landing_on_the_wall_does_not_change_the_start(self):
        pts = touches([0.3, 0.7, 1.1], end=1.5, wall=False)
        landed = [pts[-1]._replace(t=1.5 + i / 60, wheels=4, roll=-90) for i in range(5)]
        self.assertEqual(only("groundair", pts + landed)[0]["start"], "ground")

    def test_holding_boost_is_named_as_the_cause(self):
        [m] = only("groundair", touches([0.3, 0.9, 1.5], gap=500, end=4, wall=False, boost=1))
        self.assertGreater(m["hold"], 1)
        self.assertIn("held boost", grade_measured("groundair", m).headline)

    def test_tries_from_before_the_split_still_open(self):
        old = {"touches": 3, "seconds": 1.8, "gap": 248, "goal": True}
        self.assertEqual(grade_measured("airdribble", old).score, 100)

    def test_one_touch_is_not_a_dribble(self):
        self.assertEqual(only("airdribble", touches([0.5], end=4)), [])


def shot(speed=2200, flip=0.1, beside=0, ball=3200, wide=0):
    """Drives at the ball from 2 s away and hits it at 1 s."""
    def frame(t):
        hit = max(0, t - 1)
        return {"car": (beside, 1000 + min(t - 1, 0.05) * speed - 150, 60), "vel": (0, speed, 0), "yaw": 90,
                "ball": (wide * hit, 1000 + ball * hit, 100), "spin": (wide if hit else 0, ball if hit else 0, 0),
                "wheels": 0 if t > 0.6 else 4, "stick": 1,
                "flags": 0 if t < 0.6 else 5 if flip is not None and t > 1 - flip else 1}
    return film(1.6, frame)


class PowerShotTests(unittest.TestCase):
    def test_good(self):
        [m] = only("powershot", shot())
        self.assertAlmostEqual(m["flip"], 100, delta=35)
        self.assertEqual((m["ball"], m["goal"], m["beside"]), (3200, True, 0))
        self.assertEqual(grade_measured("powershot", m).score, 100)

    def test_no_flip(self):
        [m] = only("powershot", shot(flip=None, ball=2000))
        self.assertIsNone(m["flip"])

    def test_off_centre_and_wide(self):
        [m] = only("powershot", shot(beside=70, wide=2500))
        self.assertEqual((m["beside"], m["goal"]), (70, False))

    def test_ball_dropping_on_a_slow_car_is_not_a_shot(self):
        def frame(t):
            z = 1000 - 325 * t * t if t < 1.6 else 160
            return {"car": (0, 0, 17), "vel": (300, 0, 0), "ball": (0, 0, z),
                    "spin": (0, 0, -650 * t if t < 1.6 else 200), "wheels": 4}
        self.assertEqual(only("powershot", film(2, frame)), [])

    def test_ball_bouncing_off_a_wall_is_not_a_touch(self):
        def frame(t):
            before = t < 0.5
            return {"car": (3750, 0, 100), "vel": (900, 0, 0), "ball": (4000 - 1000 * abs(t - 0.5), 0, 150),
                    "spin": (1000 if before else -900, 0, 0), "wheels": 4}
        self.assertEqual(only("powershot", film(0.6, frame)), [])


def pinch(height=330, x=3995, flip=0.1, stick=(0.7, 0.7), ball=4500, wheels=0, side=1):
    """Flies into a ball at the side wall and hits it at 0.5 s; the ball leaves along the wall."""
    def frame(t):
        hit = max(0, t - 0.5)
        back = min(t - 0.5, 0) * 1500 - 120
        return {"car": (side * (x + back * 0.7), back * 0.7, height), "vel": (side * 1060, 1060, 0), "yaw": 45,
                "ball": (side * (x - 100 * hit), ball * hit, height), "wheels": wheels,
                "spin": (0, ball, 0) if hit else (0, 0, 0),
                "flags": 5 if flip is not None and t > 0.5 - flip else 1}
    return [p._replace(sf=stick[0], sr=stick[1]) for p in film(1, frame)]


class KuxirTests(unittest.TestCase):
    def test_good_on_both_walls(self):
        for side in (1, -1):
            [m] = only("kuxir", pinch(side=side))
            self.assertEqual((m["ball"], m["height"]), (4500, 330))
            self.assertLess(m["gap"], 20)
            self.assertGreaterEqual(grade_measured("kuxir", m).score, 90)

    def test_too_early_on_the_curve(self):
        [m] = only("kuxir", pinch(height=170, x=3978, ball=2000))
        self.assertLess(m["gap"], 20)
        self.assertEqual(by_name(grade_measured("kuxir", m), "Ball height").grade, "miss")

    def test_ball_off_the_wall(self):
        [m] = only("kuxir", pinch(x=3900, ball=2800))
        self.assertAlmostEqual(m["gap"], 105, delta=3)
        self.assertEqual(by_name(grade_measured("kuxir", m), "Ball to wall").grade, "miss")

    def test_flip_direction_and_none(self):
        [m] = only("kuxir", pinch(stick=(1, 0)))
        self.assertEqual(by_name(grade_measured("kuxir", m), "Flip into it").value, "not diagonal")
        [m] = only("kuxir", pinch(flip=None))
        self.assertIsNone(m["flip"])

    def test_not_a_pinch_in_midfield_or_while_driving_on_the_wall(self):
        self.assertEqual(only("kuxir", pinch(x=1500)), [])
        self.assertEqual(only("kuxir", pinch(wheels=4)), [])


def backboard(second=True, low=0, away=False):
    """Hits the ball at 0.2 s, it bounces off the backboard at 1 s, and meets the car at 1.5 s."""
    def frame(t):
        if t < 0.2:
            ball, spin = (0, 3400, 1100), (0, 0, 0)
        elif t < 1:
            ball, spin = (0, 3400 + 2030 * (t - 0.2), 1100), (0, 2030, 0)
        elif t < 1.5 or not second:
            ball, spin = (0, 5024 - 800 * (t - 1), 1100 - 300 * (t - 1)), (0, -800, -300)
        else:
            way = -1500 if away else 1500
            ball, spin = (0, 4624 + way * (t - 1.5), 950 - 1000 * (t - 1.5)), (0, way, -1000)
        y = 3250 + 1000 * max(0, min(t, 1.55) - 0.2)
        if second and t >= 1.45:
            y = 4624 - 150
        return {"car": (0, y, ball[2] - 20 - (low if t > 0.4 else 0)), "vel": (0, 1000, 0), "yaw": 90,
                "ball": ball, "spin": spin}
    return film(5 if not second else 2, frame)


def tap_in(path, spin):
    """Like backboard(), but the ball follows path(seconds since the second touch at 1.2 s)."""
    pts = [p._replace(cy=p.cy + max(0, p.t - 0.7) * 1100) for p in backboard(second=False) if p.t < 1.2]
    for i in range(210):
        t = 1.2 + (i + 1) / 60
        x, y, z = path(i / 60)
        pts.append(moment(t, (0, 4700 if i < 3 else 4300, 850), (0, 0, 0), yaw=90, ball=(x, y, z), spin=spin))
    return pts


class DoubleTapTests(unittest.TestCase):
    def test_scored(self):
        [m] = only("doubletap", backboard())
        self.assertTrue(m["hit"] and m["goal"])
        self.assertAlmostEqual(m["wait"], 0.5, delta=0.05)
        self.assertEqual(grade_measured("doubletap", m).score, 100)

    def test_second_touch_away_from_goal(self):
        [m] = only("doubletap", backboard(away=True))
        self.assertFalse(m["goal"])

    def test_quick_tap_is_over_the_line_at_once(self):
        [m] = only("doubletap", tap_in(lambda s: (0, min(5120 + 700, 4850 + 3000 * s), 500), (0, 3000, 0)))
        self.assertTrue(m["goal"])

    def test_goal_that_resets_the_ball(self):
        pts = [p for p in backboard() if p.t < 1.75]  # still short of the line, then the ball is gone
        self.assertLess(pts[-1].by, 5120)
        again = [p._replace(t=p.t + 2, bx=0, by=0, bz=93, ux=0, uy=0, uz=0) for p in pts[:5]]
        [m] = only("doubletap", pts + again)
        self.assertTrue(m["goal"])

    def test_in_off_the_crossbar_or_the_floor(self):
        """It looks too high at first, then drops in."""
        path = lambda s: (0, 4850 + 600 * min(s, 0.2), 900) if s < 0.2 else (0, 4970 + 500 * (s - 0.2), 900 - 1200 * (s - 0.2))
        [m] = only("doubletap", tap_in(path, (0, 600, 300)))
        self.assertTrue(m["goal"])

    def test_really_wide(self):
        [m] = only("doubletap", tap_in(lambda s: (1500 * s, min(5029, 4850 + 300 * s), max(93, 1000 - 300 * s)), (1500, 100, -300)))
        self.assertFalse(m["goal"])
        [m] = only("doubletap", tap_in(lambda s: (0, 4850 - 1500 * s, 900), (0, -1500, 0)))
        self.assertFalse(m["goal"])

    def test_missed_below(self):
        [m] = only("doubletap", backboard(second=False, low=350))
        self.assertEqual((m["hit"], m["where"]), (False, "low"))

    def test_leaving_the_rebound_alone_is_not_a_try(self):
        def frame(t):
            f = {"ball": (0, 5024 - 800 * abs(t - 1), 1100), "spin": (0, 800 if t < 1 else -800, 0)}
            return {**f, "car": (0, 4100, 17) if t > 0.1 else (0, 4150, 1100), "vel": (0, 0, 0), "wheels": 4}
        self.assertEqual(only("doubletap", film(3, frame)), [])


def wall(dashes=4, tap=0.06, back=0.15, stick=1, fall=False, gain=250):
    """Dashes along the side wall: tap, tap, wheels back, 60 ms of driving, repeat."""
    pts, t, speed, x = [], 0.0, 1300, -3000.0
    def add(wheels, flags):
        nonlocal t, x
        x += speed / 60
        pts.append(moment(t, (4080, x, 600), (0, speed, 0), yaw=90, roll=-90, wheels=wheels, flags=flags, stick=stick))
        t += 1 / 60
    for _ in range(20):
        add(4, 0)
    for n in range(dashes):
        last = fall and n == dashes - 1
        press, land = t, t + tap + (2 if last else back)
        while t < land:
            since = t - press
            held = since < 0.03 or tap <= since < tap + 0.03
            add(0 if since > 0.02 else 4, (1 if since < tap else 5) | (8 if held else 0))
        if last:
            return pts
        speed += gain
        for _ in range(4):
            add(4, 0)
    for _ in range(60):
        add(4, 0)
    return pts


class WallDashTests(unittest.TestCase):
    def test_four_in_a_row(self):
        [m] = only("walldash", wall())
        self.assertEqual((m["dashes"], m["fell"]), (4, False))
        self.assertAlmostEqual(m["tap"], 60, delta=20)
        self.assertAlmostEqual(m["back"], 150, delta=25)
        self.assertGreaterEqual(grade_measured("walldash", m).score, 90)

    def test_flags_that_never_clear(self):
        pts = [p._replace(flags=p.flags | 7) for p in wall()]
        self.assertEqual(only("walldash", pts)[0]["dashes"], 4)

    def test_falling_off(self):
        [m] = only("walldash", wall(dashes=1, fall=True))
        self.assertEqual((m["dashes"], m["fell"]), (0, True))
        self.assertIn("fell off", grade_measured("walldash", m).headline)
        [slow] = only("walldash", wall(dashes=1, fall=True, tap=0.2))
        self.assertIn("Second tap too late", grade_measured("walldash", slow).headline)
        [m] = only("walldash", wall(dashes=3, fall=True))
        self.assertEqual((m["dashes"], m["fell"]), (2, True))

    def test_slow_second_tap(self):
        [m] = only("walldash", wall(tap=0.2))
        self.assertIn("Second tap too late", grade_measured("walldash", m).headline)

    def test_plain_jump_off_the_wall(self):
        self.assertEqual(only("walldash", wall(dashes=1, fall=True, tap=1.0)), [])


def zap(jump=0.05, flip=0.06, stick=1, pitch=-12):
    """Hops, lands on the front wheels at 0.5 s, jumps, flips and drives off."""
    a, b = 0.5 + jump, 0.5 + jump + flip
    def frame(t):
        fast = t > b + 0.03
        wheels = 4 if t < 0.1 or t > b + 0.05 else 2 if 0.5 <= t < a + 0.02 else 0
        held = 0.1 <= t < 0.14 or a <= t < a + 0.03 or b <= t < b + 0.03
        return {"car": (1400 * t, 0, 30), "vel": (2000 if fast else 1400, 0, 0), "wheels": wheels,
                "pitch": pitch if 0.2 < t < a else 0, "flags": (0 if t < 0.1 else 1) | (8 if held else 0),
                "stick": stick if t >= b - 0.02 else 0}
    return film(1.5, frame)


class ZapDashTests(unittest.TestCase):
    def test_good(self):
        [m] = only("zapdash", zap())
        self.assertAlmostEqual(m["jump"], 50, delta=20)
        self.assertAlmostEqual(m["flip"], 60, delta=20)
        self.assertEqual((m["nose"], m["gain"]), (12, 600))
        self.assertEqual(grade_measured("zapdash", m).score, 100)

    def test_slow_jump(self):
        [m] = only("zapdash", zap(jump=0.2))
        self.assertIn("moment your front wheels", grade_measured("zapdash", m).headline)

    def test_back_wheels_first_is_a_wavedash(self):
        self.assertEqual(only("zapdash", zap(pitch=12)), [])


class FeedTests(unittest.TestCase):
    def test_quiet_when_nothing_happens(self):
        self.assertEqual(watch(film(5, lambda t: {"car": (1400 * t - 3000, 2000, 17), "vel": (1400, 0, 0), "wheels": 4})), [])

    def test_a_jump_in_time_or_place_starts_over(self):
        pts = carrying(3)
        cut = [p for p in pts if not 0.8 < p.t < 2.4]
        self.assertEqual(only("carry", cut), [])

    def test_everything_from_the_feed_can_be_shown(self):
        self.assertEqual(set(KINDS), {k for k, m in MECHANICS.items() if m["source"] == "feed"})

    def test_summary(self):
        ms = [only("recovery", landing())[0]] * 3 + [only("recovery", landing(roll_until=0.6, after=700))[0]] * 2
        s = summarise("recovery", [grade_measured("recovery", m) for m in ms])
        self.assertEqual(by_name(s, "Wheels down").value, "3 of 5")
        self.assertIn("wheels under you", s.headline)
        clean = summarise("recovery", [grade_measured("recovery", ms[0])] * 5)
        self.assertEqual((clean.score, clean.headline), (100, "Clean every time. Keep it up."))


if __name__ == "__main__":
    unittest.main()
