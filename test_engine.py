import math
import unittest

import pads
from flights import P, _ball_on_car, grade_flight, guide_message, list_message, ring_message
from engine import DEFAULT_BINDINGS as B, Sample, Tracker, advise_follow, best_flip, catch_up, flip_path, grade, grade_flipreset


def play(*phases, tail=1.6, rate=250):
    """phases: (start_ms, x, y, 'buttons'), each lasting until the next one starts."""
    tracker, out = Tracker(B), []
    for i in range(int((phases[-1][0] / 1000 + tail) * rate)):
        ms = i * 1000 / rate
        x, y, names = 0, 0, ""
        for p in phases:
            if ms >= p[0]:
                _, x, y, names = p
        done = tracker.feed(Sample(ms / 1000, x, y, frozenset(names.split())))
        if done:
            out.append(done)
    return out


def speedflip(cancel=60, gap=90, x=0.5, y=0.85):
    d = 100 + gap
    return play((0, 0, 0, "east"), (100, x, y, "east south"), (140, x, y, "east"),
                (d, x, y, "east south"), (d + cancel, 0, -1, "east"),
                (d + 250, 0.6, -0.8, "east west"), (d + 640, 0, 0, ""))


def halfflip(cancel=300, roll=True, x=0.0):
    late = "west" if roll else ""
    return play((0, 0, 0, ""), (100, x, -1, "south"), (160, x, -1, ""), (240, x, -1, "south"),
                (240 + cancel, 0, 1, ""), (240 + cancel + 100, 0.6, 0.8, late), (940, 0, 0, ""))


def fastaerial(centre=True, hold=190, gap=250, boost=20):
    y = 0 if centre else -1
    at = {0: (0, 0, ""), 100: (0, -1, "south"), 100 + boost: (0, -1, "south east"),
          100 + hold: (0, y, "east"), 100 + gap: (0, y, "south east"), 180 + gap: (0, -0.6, "east")}
    return play(*[(t, *v) for t, v in sorted(at.items())])


def by_name(result, start):
    return next(c for c in result.checks if c.name.startswith(start))


class Speedflip(unittest.TestCase):
    def test_clean(self):
        [a] = speedflip()
        r = grade("speedflip", a, B)
        self.assertEqual((r.score, r.cancel_ms), (100, 60), r.checks)

    def test_late_cancel_is_the_headline(self):
        [a] = speedflip(cancel=200)
        r = grade("speedflip", a, B)
        self.assertEqual(r.headline, "Cancel sooner. Stick back was 100 ms late.")
        self.assertLess(r.score, 80)

    def test_slow_second_jump(self):
        [a] = speedflip(gap=260)
        c = by_name(grade("speedflip", a, B), "Second")
        self.assertEqual((c.grade, c.value), ("miss", "260 ms"))
        self.assertIn("waited 220 ms", c.tip)

    def test_left_side_rolls_left(self):
        [a] = speedflip(x=-0.5)
        self.assertEqual(by_name(grade("speedflip", a, B), "Air roll").name, "Air roll left")

    def test_front_flip_and_double_jump_do_not_count(self):
        [a] = play((0, 0, 0, ""), (100, 0, 1, "south"), (150, 0, 1, ""), (200, 0, 1, "south"), (260, 0, 0, ""))
        self.assertFalse(grade("speedflip", a, B).counted)
        [a] = play((0, 0, 0, ""), (100, 0, 0, "south"), (150, 0, 0, ""), (200, 0, 0, "south"), (260, 0, 0, ""))
        self.assertIn("Double jump", grade("speedflip", a, B).headline)


class Halfflip(unittest.TestCase):
    def test_clean(self):
        [a] = halfflip()
        r = grade("halfflip", a, B)
        self.assertEqual(r.score, 100, r.checks)

    def test_no_cancel(self):
        [a] = play((0, 0, 0, ""), (100, 0, -1, "south"), (150, 0, -1, ""), (220, 0, -1, "south"), (300, 0, -1, ""))
        r = grade("halfflip", a, B)
        self.assertIn("fully forward", r.headline)
        self.assertIsNone(r.cancel_ms)

    def test_missing_roll(self):
        [a] = halfflip(roll=False)
        self.assertIn("Air roll", grade("halfflip", a, B).headline)

    def test_cancel_and_air_roll_at_the_same_instant(self):
        b = {**B, "airroll_left": "l1", "airroll_right": "r1"}
        for button in ("l1", "r1"):
            [a] = play((0, 0, 0, ""), (100, 0, -1, "south"), (160, 0, -1, ""), (240, 0, -1, "south"),
                       (540, 0, 1, "south " + button), (600, 0, 1, button), (940, 0, 0, ""))
            r = grade("halfflip", a, b)
            self.assertEqual(r.score, 100, r.checks)
            self.assertEqual(by_name(r, "Air roll").value, "300 ms")

    def test_half_flip_cancel_can_be_too_early(self):
        for ms, word in ((100, "Cancel later"), (300, "Clean"), (550, "Cancel sooner")):
            [a] = halfflip(cancel=ms)
            self.assertIn(word, grade("halfflip", a, B).headline)

    def test_chosen_roll_side(self):
        [a] = halfflip()  # rolls right
        for side, want in (("either", "great"), ("right", "great"), ("left", "miss")):
            self.assertEqual(by_name(grade("halfflip", a, B, roll_side=side), "Air roll").grade, want)
        [a] = speedflip()  # flips and rolls right
        c = by_name(grade("speedflip", a, B, roll_side="left"), "Air roll")
        self.assertEqual((c.name, c.grade), ("Air roll left", "miss"))

    def test_front_flip_not_counted(self):
        [a] = speedflip()
        self.assertFalse(grade("halfflip", a, B).counted)


class Fastaerial(unittest.TestCase):
    def test_clean(self):
        [a] = fastaerial()
        r = grade("fastaerial", a, B)
        self.assertEqual(r.score, 100, r.checks)

    def test_stick_still_back_is_a_backflip(self):
        [a] = fastaerial(centre=False)
        self.assertIn("backflipped", grade("fastaerial", a, B).headline)

    def test_slow_second_jump(self):
        [a] = fastaerial(gap=500)
        self.assertIn("waited 3", grade("fastaerial", a, B).headline)

    def test_boost_already_held(self):
        [a] = play((0, 0, -1, "east"), (100, 0, -1, "south east"), (300, 0, 0, "east"),
                   (350, 0, 0, "south east"), (430, 0, -0.6, "east"))
        r = grade("fastaerial", a, B)
        self.assertEqual((by_name(r, "Boost start").value, r.score), ("0 ms", 100))

    def test_other_moves_do_not_count(self):
        [a] = speedflip()
        self.assertFalse(grade("fastaerial", a, B).counted)
        [a] = play((0, 0, 0, ""), (100, 0, 0, "south"), (200, 0, 0, ""), (260, 0, 0, "south"), (320, 0, 0, ""))
        self.assertFalse(grade("fastaerial", a, B).counted)
        [a] = halfflip()
        self.assertFalse(grade("fastaerial", a, B).counted)


class Flipreset(unittest.TestCase):
    def touch(self, got, wheels, mask):
        return grade_flipreset({"got": got, "wheels": wheels, "mask": mask, "angle": 45, "speed": 900})

    def test_three_wheel_reset_is_full_marks(self):
        self.assertEqual(self.touch(True, 3, 7).score, 100)
        self.assertEqual(self.touch(True, 4, 15).score, 100)

    def test_angle_is_shown_but_never_scored(self):
        r = self.touch(True, 3, 15)
        c = by_name(r, "Angle at touch")
        self.assertEqual((c.value, c.grade, r.score), ("45°", "info", 100))

    def test_says_which_wheels_missed(self):
        for mask, side in ((12, "front"), (3, "back"), (10, "left"), (5, "right")):
            r = self.touch(False, 2, mask)
            self.assertIn(f"Your {side} wheels missed", r.headline)
            self.assertLess(r.score, 50)

    def test_diagonal_wheels_and_old_plugin(self):
        self.assertIn("No reset", self.touch(False, 2, 9).headline)
        self.assertIn("No reset", grade_flipreset({"got": False, "wheels": 2}).headline)


def moment(t=0.8, at=(300, 0, 0), car=(0, 0, 0), ball=(0, 0, 0)):
    return [t, *at, *car, *ball]


def approach(angle, ball_up=0, closing=400):
    """angle(t) for the last 1.2 s before the touch."""
    return [[t / 40, angle(t / 40), 200, 0, 0, closing, 0, ball_up] for t in range(-47, 0)]


class Timing(unittest.TestCase):
    def grade(self, angle, got=False, ball_up=0, closing=400):
        return grade_flipreset({"got": got, "wheels": 2, "mask": 3, "approach": approach(angle, ball_up, closing)})

    def test_on_time_leaves_the_wheel_advice(self):
        r = self.grade(lambda t: max(5, -200 * (t + 0.4)), closing=550)
        self.assertEqual(by_name(r, "Turn timing").value, "on time")
        self.assertIn("back wheels missed", r.headline)
        self.assertEqual(by_name(r, "Wheels facing").grade, "great")

    def test_too_soon(self):
        r = self.grade(lambda t: 5 + 150 * abs(t + 0.3))
        self.assertIn("too soon", r.headline)
        self.assertEqual(by_name(r, "Turn timing").value, "0.3 s early")

    def test_too_late(self):
        r = self.grade(lambda t: 40 - 150 * t)
        self.assertIn("0.2 seconds sooner", r.headline)
        self.assertNotIn("falling", r.headline)
        self.assertIn("ball was falling", self.grade(lambda t: 40 - 150 * t, ball_up=-600).headline)

    def test_stopped_short(self):
        self.assertIn("40° short", self.grade(lambda t: 40).headline)

    def meet(self, closing=550, car=0, ball=-200, got=False):
        a = [[t / 40, 5, 200, 0, 0, closing, car, ball] for t in range(-47, 0)]
        return grade_flipreset({"got": got, "wheels": 2, "mask": 3, "approach": a})

    def test_how_you_met_the_ball(self):
        self.assertIn("back wheels missed", self.meet().headline)
        for r, name, tip in ((self.meet(closing=300), "Closing in", "barely closing"),
                             (self.meet(closing=1500), "Closing in", "too hard"),
                             (self.meet(ball=300), "Ball", "still rising"),
                             (self.meet(ball=-900), "Ball", "dropping fast"),
                             (self.meet(car=400), "Your car", "still climbing"),
                             (self.meet(car=-400), "Your car", "already falling")):
            self.assertIn(tip, r.headline)
            self.assertEqual([c.name for c in r.checks[-3:] if c.grade != "great"], [name])
            self.assertEqual(r.score, self.meet().score)
        self.assertEqual(self.meet(closing=300, got=True).score, 100)

    def test_never_costs_points_on_a_reset(self):
        r = self.grade(lambda t: 40, got=True)
        self.assertEqual((r.score, r.headline), (100, "You got the reset. Now use the flip."))


def chase(boost_from=9.0, pitch=0, yaw=0, drift=300, up=0):
    """After a reset the ball drifts away ahead (world +x); the car's heading is yaw."""
    out, c, s = [], math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    for i in range(2, 24):
        t = i / 20
        x, z = 170 + drift * t, up * t
        out.append([t, x * c, -x * s, z, 0, 0, 0, drift * c, -drift * s, up, yaw, pitch, int(t >= boost_from)])
    return out


class CatchUp(unittest.TestCase):
    def test_no_boost_says_where_and_how_long(self):
        tip = catch_up(chase())[0]
        self.assertRegex(tip, r"nose straight ahead, level, and boost for about \d\.\d seconds")
        self.assertIn("steeply up", catch_up(chase(drift=200, up=500))[0])

    def test_directions_are_relative_to_the_car(self):
        self.assertIn("to your right", catch_up(chase(yaw=-90))[0])
        self.assertIn("to your left", catch_up(chase(yaw=90))[0])
        self.assertIn("behind you", catch_up(chase(yaw=180))[0])

    def test_causes(self):
        self.assertIn("Boost sooner", catch_up(chase(boost_from=0.7))[0])
        self.assertIn("wrong way", catch_up(chase(boost_from=0.2, pitch=80))[0])
        self.assertIn("Good chase", catch_up(chase(boost_from=0.2))[0])
        self.assertIn("too fast to catch", catch_up(chase(drift=1500))[0])

    def test_reaches_the_coach_and_old_data_is_safe(self):
        e = {"used": False, "hit": False, "moving": chase()[-1], "track": chase(drift=400)[8:]}
        self.assertIn("nose", advise_follow(e)[0])
        self.assertIsNone(catch_up([moment()] * 10))


class Follow(unittest.TestCase):
    def tip(self, point=None, track=(), stick=(1, 0), **kw):
        e = {"used": True, "hit": False, "stick_forward": stick[0], "stick_right": stick[1],
             "speed_before": 800, "ball": [0, 3000, 600], "velocity": [0, 2500, 200],
             "moving": point or moment(), "track": list(track)}
        return advise_follow({**e, **kw})[0]

    def test_best_flip_follows_the_ball(self):
        for at, name in (((300, 0, 0), "front"), ((0, 300, 0), "right side"), ((0, -300, 0), "left side"),
                         ((-300, 0, 0), "back"), ((220, 220, 0), "front-right")):
            self.assertEqual(best_flip(moment(at=at))[0], name)
        # ahead now, but crossing quickly to the right
        self.assertEqual(best_flip(moment(at=(200, -50, 0), ball=(0, 900, 0)))[0], "front-right")

    def test_flipping_stops_your_fall_but_not_the_balls(self):
        both_falling = {"car": (0, 0, -900), "ball": (0, 0, -900)}
        low = flip_path(moment(at=(300, 0, 0), **both_falling), "front")
        high = flip_path(moment(at=(300, 0, 200), **both_falling), "front")
        self.assertLess(low[2], -50)        # level now, so it drops below you
        self.assertLess(high[0], low[0])    # starting above is better when falling

    def test_unused(self):
        track = [moment(t / 20, at=(250 + t * 40, 0, 0)) for t in range(2, 30)]
        self.assertRegex(self.tip(used=False, track=track), r"front flip, 0\.1 to 0\.\d seconds")
        self.assertIn("falling below you", self.tip(moment(at=(200, 0, -300), ball=(0, 0, -900)), used=False))
        self.assertIn("rising above you", self.tip(moment(at=(200, 0, 400), ball=(0, 0, 700)), used=False))
        self.assertIn("got away", self.tip(moment(at=(1500, 0, 100)), used=False))

    def test_missed(self):
        self.assertIn("double jump", self.tip(stick=(0, 0)))
        self.assertIn("left side flip would have met it", self.tip(moment(at=(0, -300, 0)), stick=(0, 1)))
        self.assertIn("just missed", self.tip())
        self.assertIn("Too late", self.tip(moment(at=(900, 0, 100)), [moment(0.4)]))
        self.assertIn("Too early", self.tip(moment(at=(900, 0, 150), ball=(-500, 0, 0))))

    def test_hit(self):
        self.assertIn("Great use", self.tip(hit=True))
        self.assertIn("soft", self.tip(hit=True, speed_before=2500))
        self.assertIn("off target", self.tip(hit=True, velocity=[2500, 500, 0]))
        self.assertIn("Great use", self.tip(hit=True, ball=[0, -3000, 600], velocity=[0, -2500, 200]))


def flight(yaw=0, pitch=0, stick=(1, 0), flip_at=0.5, land_at=1.2, ball=(35, 0, 130), kick=1500, gain=0,
           height=100):
    """Drives along +x at 1000, jumps at 0, flips at flip_at, lands at land_at."""
    out = []
    for i in range(-25, int((land_at + 0.4) * 50)):
        t = i / 50
        air, flipped = 0 <= t < land_at, t >= flip_at
        turned = 1 if flipped else max(0, t / flip_at)
        z = 17 + (height if 0.04 < t < land_at - 0.04 else 0)
        fast = kick if t > flip_at + 0.05 else 1000
        out.append([t, 1000 * t, 0, z, 1000 + (gain if t > land_at else 0), 0, 0, yaw * turned, pitch * turned, 0,
                    1000 * t + ball[0], ball[1], z + ball[2], fast, 0, 300 if fast > 1000 else 0,
                    0 if air else 4, (7 if flipped else 1) if air else 0, *stick, 0])
    return out


class Flicks(unittest.TestCase):
    def test_documented_versions_are_clean(self):
        for name, yaw, stick in (("flick45", 45, (-0.7, -0.7)), ("flick45", -45, (-0.7, 0.7)),
                                 ("flick90", 90, (0, -1)), ("flick90", -90, (0, 1)), ("flick180", 175, (-1, 0))):
            r = grade_flight(name, flight(yaw=yaw, stick=stick, kick=2500))
            self.assertEqual(r.score, 100, (name, yaw, r.checks))

    def test_faults(self):
        self.assertIn("only turned 5", grade_flight("flick45", flight(yaw=5, stick=(-.7, -.7), kick=2500)).headline)
        self.assertIn("too far for this", grade_flight("flick45", flight(yaw=100, stick=(-.7, -.7), kick=2500)).headline)
        self.assertIn("Hold the stick left side", grade_flight("flick90", flight(yaw=90, stick=(1, 0), kick=2500)).headline)
        self.assertIn("missed the ball", grade_flight("flick90", flight(yaw=90, stick=(0, -1), kick=1000)).headline)

    def test_musty_needs_the_nose_past_straight_down(self):
        # past vertical the game reports the yaw reversed and the pitch coming back up
        self.assertEqual(grade_flight("musty", flight(yaw=180, pitch=-70, stick=(-1, 0), kick=2500,
                                                       ball=(88, 0, 130))).score, 100)
        self.assertIn("further down", grade_flight("musty", flight(pitch=-40, stick=(-1, 0), kick=2500,
                                                                  ball=(88, 0, 130))).headline)

    def test_ball_position(self):
        def headline(name, x, y=0, **k):
            return grade_flight(name, flight(yaw=k.pop("yaw", 180), stick=k.pop("stick", (-1, 0)), kick=2500,
                                             ball=(x, y, 130), **k)).headline
        self.assertIn("48 centimetres too far back", headline("musty", 30, pitch=-70))
        self.assertIn("too far forward", headline("musty", 130, pitch=-70))
        self.assertIn("35 centimetres too far forward", headline("flick90", 120, yaw=90, stick=(0, -1)))
        self.assertIn("Steer right", headline("flick180", 30, 60, yaw=175))
        missed = grade_flight("musty", flight(yaw=180, pitch=-70, stick=(-1, 0), kick=1000, ball=(30, 0, 130)))
        self.assertRegex(missed.headline, "missed the ball.*too far back")

    def test_ball_position_follows_the_car(self):
        pts = [P(*p) for p in flight()]
        turned = [p._replace(yaw=90, bx=p.cx - 10, by=p.cy + 60) for p in pts]   # facing +y
        ahead, right = _ball_on_car(turned)
        self.assertAlmostEqual(ahead, 60)
        self.assertAlmostEqual(right, 10)

    def test_ring_message(self):
        self.assertEqual(ring_message("musty"), "ring 89 78 100 20")  # plugin/test_detector.cpp reads this
        self.assertEqual(ring_message("halfflip"), "ring off")
        ahead, near, far, side = map(int, ring_message("carry").split()[1:])
        self.assertTrue(5 < near < ahead < far < 95 and side < 40)  # inside what's graded in watch.py
        self.assertEqual(guide_message("musty"), "guide turn 90 150 1")
        self.assertEqual(guide_message("flick180"), "guide turn 155 180 0")
        self.assertEqual((guide_message("flipreset"), guide_message("wavedash")), ("guide aim", "guide off"))

    def test_requirements_always_show(self):
        for name in ("flick45", "flick90", "flick180", "musty"):
            text = list_message(name)
            self.assertTrue(text.isascii() and len(text) < 500, text)
            self.assertEqual(text.count("\n"), 3)
        self.assertEqual(list_message("halfflip"), "list ")
        missed = grade_flight("flick45", flight(yaw=45, stick=(-0.7, -0.7), kick=1000))
        self.assertEqual((missed.checks[-1].name, missed.checks[-1].target), ("Ball speed", "90 or more"))

    def test_needs_a_carry(self):
        self.assertFalse(grade_flight("flick45", flight(yaw=45, stick=(-1, -1), ball=(900, 0, 100))).counted)


class Wavedash(unittest.TestCase):
    def test_clean(self):
        r = grade_flight("wavedash", flight(pitch=20, flip_at=0.62, land_at=0.7, gain=480))
        self.assertEqual(r.score, 100, r.checks)

    def test_steep_tilt_is_fine_up_to_the_guides_limit(self):
        def tilt(pitch):
            return grade_flight("wavedash", flight(pitch=pitch, flip_at=0.62, land_at=0.7, gain=480))
        self.assertEqual(tilt(45).score, 100)
        self.assertEqual(tilt(68).score, 100)
        self.assertIn("Tilt less", tilt(82).headline)

    def test_early_late_and_high(self):
        early = grade_flight("wavedash", flight(pitch=20, flip_at=0.4, land_at=0.7, gain=480))
        self.assertIn("Flip later", early.headline)
        self.assertIn("nose up", grade_flight("wavedash", flight(flip_at=0.62, land_at=0.7, gain=480)).headline)
        self.assertFalse(grade_flight("wavedash", flight(flip_at=0.62, land_at=0.7, height=400)).counted)
        pts = flight(flip_at=9, land_at=0.7)
        for p in pts:
            if p[0] >= 0.78:
                p[17] = 1
        self.assertIn("Too late", grade_flight("wavedash", pts).headline)


class Tracking(unittest.TestCase):
    def test_single_jump_is_ignored(self):
        self.assertEqual(play((0, 0, 0, ""), (100, 0, 1, "south"), (200, 0, 0, ""), tail=3), [])

    def test_jumps_too_far_apart_are_separate(self):
        self.assertEqual(play((0, 0, 0, ""), (100, 0, 1, "south"), (200, 0, 1, ""),
                              (1700, 0, 1, "south"), (1800, 0, 0, ""), tail=3), [])

    def test_two_attempts_in_a_row(self):
        one = [(100, 0, -1, "south"), (150, 0, -1, ""), (220, 0, -1, "south"), (300, 0, 1, "")]
        two = [(t + 1500, x, y, b) for t, x, y, b in one]
        self.assertEqual(len(play((0, 0, 0, ""), *one, *two)), 2)


class Reports(unittest.TestCase):
    def test_dualsense_usb(self):
        r = bytearray(64)
        r[0], r[1], r[2], r[8], r[9], r[6] = 1, 255, 0, 0x28, 0x02, 255
        x, y, buttons = pads.parse_ps(r, 0x0CE6, 64)
        self.assertAlmostEqual(x, 1)
        self.assertAlmostEqual(y, 1, places=1)
        self.assertEqual(buttons, {"south", "r1", "r2"})

    def test_dualsense_bluetooth(self):
        r = bytearray(78)
        r[0], r[2], r[3], r[9] = 0x31, 0, 255, 0x48
        x, y, buttons = pads.parse_ps(r, 0x0CE6, 78)
        self.assertEqual((x, y, buttons), (-1, -1, {"east"}))


if __name__ == "__main__":
    unittest.main()
