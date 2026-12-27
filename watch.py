"""Spots and grades mechanics in the live feed of car and ball positions from the plugin.

Each detector turns the feed into a few measurements, and each grader turns measurements into a
Result. Only the measurements are saved, so old tries can be regraded. Distances are in game units
(1 unit is 1 cm), speeds in units a second. Where the limits come from is in TARGETS.md.
"""
import math

from engine import GREAT, INFO, MISS, OK, Check, _in_goal, _on_target, _over, _score, _under
from flights import KMH, _axes

GRAVITY = 650
AIR_JUMP, FLIP, BUTTON = 1, 6, 8  # bits in P.flags: jumped; double jumped or flipping; jump held


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _car(p):
    return p.cx, p.cy, p.cz


def _ball(p):
    return p.bx, p.by, p.bz


def _vel(p):
    return p.vx, p.vy, p.vz


def _spin(p):
    return p.ux, p.uy, p.uz


def _distance(p):
    return math.dist(_car(p), _ball(p))


def _local(p):
    """Ball position level with the ground: how far ahead of the car, and how far to its right."""
    yaw, dx, dy = math.radians(p.yaw), p.bx - p.cx, p.by - p.cy
    return dx * math.cos(yaw) + dy * math.sin(yaw), dy * math.cos(yaw) - dx * math.sin(yaw)


def _along(v, n):
    """The part of a velocity that runs along a surface with normal n."""
    k = _dot(v, n)
    return tuple(a - k * b for a, b in zip(v, n))


def _pressed(p, q, bits):
    return p.flags & bits and not q.flags & bits


def _touched(p, q, least=60):
    """How hard the car just hit the ball, or 0. Bounces off the floor, walls and ceiling don't count."""
    if _distance(q) > 280:
        return 0
    dt = p.t - q.t
    change = (p.ux - q.ux, p.uy - q.uy, p.uz - q.uz + GRAVITY * dt)
    size = math.hypot(*change)
    for near, axis, away in ((p.bz < 110, 2, 1), (p.bz > 1900, 2, -1),
                             (abs(p.bx) > 3950, 0, -math.copysign(1, p.bx)),
                             (abs(p.by) > 4970, 1, -math.copysign(1, p.by))):
        push = change[axis] * away
        if near and push > 0 and math.sqrt(max(0, size ** 2 - push ** 2)) < 60:
            return 0
    return size if size > least else 0


def _on_ball(p):
    """Wheels on the ball in mid-air, as in a flip reset, rather than on the arena."""
    return (p.wheels and _distance(p) < 200 and 150 < p.cz < 1900
            and abs(p.cx) < 3900 and abs(p.cy) < 4900)


class Recovery:
    """A landing after at least 0.6 s in the air, on any surface."""

    def __init__(self):
        self.left = self.down = self.settled = self.before = None

    def feed(self, p, q):
        if self.down is None:
            if p.wheels == 0:
                self.left = p.t if self.left is None else self.left
                crashed = p.cz < 60 and q.vz < -150 and p.vz > q.vz / 2
                if not crashed:
                    return None
            if self.left is None:
                return None
            long_enough, self.left = p.t - self.left >= 0.6, None
            if not long_enough:
                return None
            self.down, self.before = p.t, _vel(q)
        if self.settled is None:
            if _pressed(p, q, FLIP):
                self.__init__()  # a wavedash or zap dash, not a plain landing
                return None
            if p.wheels >= 3:
                nose, roof = _axes(p)
                self.settled, self.roof = p.t, roof
                way = _along(self.before, roof)
                self.speed = math.hypot(*way)
                self.off = math.degrees(math.acos(max(-1, min(1, _dot(nose, way) / max(self.speed, 1)))))
            elif p.t - self.down > 1.5:
                speed = math.hypot(*self.before[:2])
                self.__init__()
                return {"speed": round(speed), "settle": None} if speed > 400 else None
            return None
        # Jumping or dashing away early ends the measurement.
        if p.t - self.settled < 0.3 and p.wheels >= 3:
            return None
        m = {"speed": round(self.speed), "settle": round((self.settled - self.down) * 1000),
             "off": round(self.off), "after": round(math.hypot(*_along(_vel(q), self.roof)))}
        self.__init__()
        self.left = p.t if p.wheels == 0 else None
        return m if m["speed"] > 400 else None  # below 14 km/h there's nothing to keep


def grade_recovery(m):
    late = m["settle"] is None
    settle = "never" if late else f"{m['settle']} ms"
    checks = [Check("Wheels down", MISS if late else _under(m["settle"], (100, 350)), settle, "under 100 ms",
                    "Get your wheels under you before you land. Air roll the short way round.", 4)]
    if not late:
        off, kept = m["off"], m["after"] / m["speed"]
        checks += [
            Check("Nose along your path", _under(off, (20, 45)), f"{off}° off", "under 20°",
                  "Point your nose the way you're flying before you touch down. Hold powerslide if you're a bit off.", 3),
            Check("Speed kept", _over(kept, (0.95, 0.8)), f"{kept:.0%}", "95% or more",
                  "You lose speed as you land. Keep your foot down and land with your wheels flat.", 3)]
    return _score("recovery", None, checks, None)


class Carry:
    """The ball riding on the car for at least a second."""

    def __init__(self):
        self.start = None
        self.spots = []

    def feed(self, p, q):
        ahead, right = _local(p)
        on = (p.wheels >= 3 and _axes(p)[1][2] > 0.9 and math.hypot(ahead, right) < 150
              and 80 < p.bz - p.cz < 210)
        if on:
            self.start = p.t if self.start is None else self.start
            self.last = p.t
            self.spots.append((ahead, right))
            return None
        if self.start is None:
            return None
        jumped = p.wheels == 0 and p.flags & AIR_JUMP
        if not jumped and p.t - self.last < 0.3:
            return None
        spots, seconds = self.spots, self.last - self.start
        self.__init__()
        if seconds < 1:
            return None
        good = sum(5 <= a <= 95 and abs(r) <= 40 for a, r in spots) / len(spots)
        end_a, end_r = spots[-1]
        lost = "jump" if jumped else "side" if abs(end_r) > abs(end_a - 45) else "front" if end_a > 45 else "back"
        return {"seconds": round(seconds, 1), "good": round(good, 2), "end": lost,
                "ahead": round(sum(a for a, _ in spots) / len(spots))}


def grade_carry(m):
    tips = {"front": "The ball rolls off the front. Speed up a little as it creeps forward.",
            "back": "The ball rolls off the back. Let off as it creeps back.",
            "side": "The ball slips off the side. Steer gently toward it as it drifts."}
    end = m["end"]
    return _score("carry", None, [
        Check("Time on the car", _over(m["seconds"], (3, 1.5)), f"{m['seconds']:.1f} s", "3 s or more",
              tips.get(end, "Let the ball settle for longer before you jump."), 3),
        Check("In the right spot", _over(m["good"], (0.8, 0.5)), f"{m['good']:.0%} of the time", "80% or more",
              "Keep the ball over your hood with small taps of throttle, not boost.", 3),
        Check("How it ended", GREAT if end == "jump" else OK,
              "you jumped" if end == "jump" else f"off the {end}", "your choice", tips.get(end, ""), 2),
        Check("Average spot", INFO, f"{m['ahead']} cm ahead", "5-95 cm", "", 0)], None)


class AirDribble:
    """Several touches in one flight, or one long one, after taking off from the floor or a wall."""

    start = None

    def __init__(self):
        self.took_off = "ground"
        self.reset()

    def reset(self):
        self.first = self.boosting = None
        self.hold = 0

    def feed(self, p, q):
        if p.wheels >= 3:
            self.took_off = "wall" if abs(_axes(p)[1][2]) < 0.7 else "ground"
        flying = p.wheels == 0 and p.cz > 150
        if flying and p.bz > 250 and _touched(p, q, 20):
            if self.first is None:
                self.first, self.began, self.touches, self.gap, self.apart = p.t, self.took_off, 0, 0, 0
                self.latest = -9
            if p.t - self.latest > 0.12:
                self.touches += 1
                self.gap = max(self.gap, self.apart)  # only distances you came back from
            self.latest, self.apart, self.ball = p.t, 0, p
        elif self.first is not None:
            self.apart = max(self.apart, _distance(p))
            if p.t - self.latest < 0.06:
                self.ball = p
        if self.first is None:
            return None
        if not p.boost:
            self.boosting = None
        else:
            self.boosting = p.t if self.boosting is None else self.boosting
            self.hold = max(self.hold, p.t - self.boosting)
        if p.wheels < 3 and p.bz > 120 and p.t - self.latest < 2:
            return None
        seconds = self.latest - self.first
        m = {"start": self.began, "touches": self.touches, "seconds": round(seconds, 1), "gap": round(self.gap),
             "hold": round(self.hold, 1), "goal": _on_target(_ball(self.ball), _spin(self.ball))}
        self.reset()
        return m if m["start"] == self.start and (m["touches"] >= 2 or seconds >= 0.6) else None


class GroundDribble(AirDribble):
    start = "ground"


class WallDribble(AirDribble):
    start = "wall"


def _grade_air(mechanic, m):
    apart = "The ball gets away from you. Touch it more softly, and wait a beat before you boost."
    if m.get("hold", 0) > 0.6:
        apart = f"You held boost for {m['hold']:.1f} s and pushed the ball away. Tap it in short bursts."
    checks = [
        Check("Time on the ball", _over(m["seconds"], (1.5, 0.8)), f"{m['seconds']:.1f} s", "1.5 s or more",
              "Stay with it for longer. Tap boost in short bursts, with your nose just under the ball.", 3),
        Check("Furthest apart", _under(m["gap"], (300, 450)), f"{m['gap'] / 100:.1f} m", "under 3 m", apart, 3),
        Check("On target", GREAT if m["goal"] else OK, "yes" if m["goal"] else "no", "yes",
              "Good control. Now steer the last touch toward the goal.", 1),
        Check("Touches", INFO, str(m["touches"]), "", "", 0)]
    if "hold" in m:
        checks.append(Check("Longest boost", INFO, f"{m['hold']:.1f} s", "short taps", "", 0))
    return _score(mechanic, None, checks, None)


def grade_airdribble(m):
    return _grade_air("airdribble", m)


def grade_groundair(m):
    return _grade_air("groundair", m)


CURVE = 256  # how high the bend between floor and side wall reaches. Measured from recorded flights.


def _wall_gap(p):
    """Space between the ball and the nearest side wall, or the curve below it."""
    x, z = abs(p.bx), p.bz
    if z < CURVE and x > 4096 - CURVE:
        return CURVE - 91 - math.hypot(x - (4096 - CURVE), CURVE - z)
    return 4096 - 91 - x


class KuxirPinch:
    """Hitting the ball into a side wall in mid-air, so it's squeezed out."""

    def __init__(self):
        self.hit = self.flip = None
        self.quiet = -9

    def feed(self, p, q):
        if _pressed(p, q, FLIP):
            self.flip = p if abs(p.sf) + abs(p.sr) >= 0.5 else None
        elif p.wheels >= 3:
            self.flip = None
        if self.hit is not None:
            self.best = p if math.hypot(*_spin(p)) > math.hypot(*_spin(self.best)) else self.best
            if p.t - self.at < 0.15:
                return None
            b = self.best
            m = {**self.hit, "ball": round(math.hypot(*_spin(b))), "goal": _on_target(_ball(b), _spin(b))}
            self.hit, self.quiet = None, p.t
            return m
        if not _touched(p, q):
            return None
        fresh, self.quiet = p.t - self.quiet > 0.3, p.t
        toward = _dot(_vel(q), [b - c for b, c in zip(_ball(q), _car(q))]) / max(_distance(q), 1)
        gap = min(_wall_gap(p), _wall_gap(q))
        if fresh and p.wheels < 3 and gap < 150 and abs(q.cx) < abs(q.bx) and toward > 400:
            f = self.flip
            self.hit = {"gap": max(0, round(gap)), "height": round(q.bz), "car": round(math.hypot(*_vel(q))),
                        "flip": None if f is None else round((p.t - f.t) * 1000),
                        "stick": None if f is None else [round(f.sf, 2), round(f.sr, 2)]}
            self.at, self.best = p.t, p
        return None


def grade_kuxir(m):
    flip, height = m["flip"], m["height"]
    if flip is None:
        flipping = Check("Flip into it", MISS, "no flip", "just before",
                         "Flip diagonally into the ball just before you reach it.", 3)
    else:
        diagonal = m["stick"][0] > 0.25 and abs(m["stick"][1]) > 0.25
        flipping = Check("Flip into it", _under(flip, (200, 350)) if diagonal else OK,
                         f"{flip} ms before" if diagonal else "not diagonal", "diagonal, under 200 ms",
                         "You flipped too early. Wait until you're almost at the ball." if diagonal
                         else "Flip diagonally, so the front corner of your car hits the ball.", 3)
    low = height < CURVE
    where = GREAT if CURVE <= height <= 500 else OK if 180 <= height <= 700 else MISS
    return _score("kuxir", None, [
        Check("Ball speed", _over(m["ball"] * KMH, (130, 100)), f"{m['ball'] * KMH:.0f} km/h", "130 or more",
              "It didn't squeeze. Hit the side of the ball with your front corner, into the wall.", 4),
        Check("Ball height", where, f"{height / 100:.1f} m", "2.6-5 m",
              "Too early: the ball was still on the curve. Wait until it's just above it." if low
              else "Too late: the ball was too high. Hit it just above the curve.", 3),
        Check("Ball to wall", _under(m["gap"], (20, 60)), f"{m['gap']} cm", "under 20 cm",
              "The ball was off the wall, so nothing squeezed it. Roll it at the wall without bouncing.", 3),
        flipping,
        Check("On target", GREAT if m["goal"] else OK, "yes" if m["goal"] else "no", "yes",
              "Good pinch, but wide. Aim your flip more toward the goal.", 1)], None)


class PowerShot:
    """A hard hit from the ground or a low jump."""

    def __init__(self):
        self.hit = self.flip = None
        self.quiet = -9

    def feed(self, p, q):
        if _pressed(p, q, FLIP):
            self.flip = p.t if abs(p.sf) + abs(p.sr) >= 0.5 else None
        elif p.wheels >= 3:
            self.flip = None
        if self.hit is None:
            touched = _touched(p, q)
            if touched and p.t - self.quiet > 0.3 and p.cz < 400:
                gap = [b - c for b, c in zip(_ball(q), _car(q))]
                toward = _dot(_vel(q), gap) / max(_distance(q), 1)
                if toward > 600 and toward > _dot(_spin(q), gap) / max(_distance(q), 1) + 300:
                    speed = math.hypot(*_vel(q)[:2])
                    beside = abs(gap[0] * q.vy - gap[1] * q.vx) / max(speed, 1)
                    self.hit = {"car": round(math.hypot(*_vel(q))), "beside": round(beside),
                                "flip": None if self.flip is None else round((p.t - self.flip) * 1000)}
                    self.at = p.t
            if touched:
                self.quiet = p.t
            return None
        if p.t - self.at < 0.12:
            return None
        m = {**self.hit, "ball": round(math.hypot(*_spin(p))), "goal": _on_target(_ball(p), _spin(p))}
        self.hit, self.quiet = None, p.t
        return m


def grade_powershot(m):
    flip = m["flip"]
    if flip is None:
        flipping = Check("Flip into it", MISS, "no flip", "just before", "Front flip into the ball just before you reach it.", 3)
    else:
        early = flip > 350
        flipping = Check("Flip into it", OK if early else GREAT, f"{flip} ms before", "under 350 ms",
                         "You flipped too early. Wait until you're almost at the ball.", 3)
    return _score("powershot", None, [
        Check("Ball speed", _over(m["ball"] * KMH, (100, 75)), f"{m['ball'] * KMH:.0f} km/h", "100 or more",
              "Hit it at full speed, with a front flip through the middle of the ball.", 3),
        flipping,
        Check("Your speed", _over(m["car"] * KMH, (70, 50)), f"{m['car'] * KMH:.0f} km/h", "70 or more",
              "Come in faster. Keep boosting until you hit the ball.", 2),
        Check("Lined up", _under(m["beside"], (30, 60)), f"{m['beside']} cm off", "under 30 cm",
              "Line up with the middle of the ball sooner. You hit it off to one side.", 2),
        Check("On target", GREAT if m["goal"] else OK, "yes" if m["goal"] else "no", "yes",
              "Good hit, but wide. Get the ball between you and the goal first.", 1)], None)


class DoubleTap:
    """Your touch, off the backboard, then a second touch in the air. Then it waits to see if it goes in."""

    def __init__(self):
        self.bounce = None
        self.touch = -9
        self.tapped = None

    def feed(self, p, q):
        touched = _touched(p, q)
        if self.bounce is None:
            if touched:
                self.touch = p.t
            off_wall = abs(p.by) > 4900 and p.bz > 300 and q.uy * p.uy < 0 and q.uy * q.by > 0
            if off_wall and p.t - self.touch < 4 and not touched:
                self.bounce, self.nearest, self.flying = p.t, p, False
            return None
        if self.tapped is not None:
            since, side = p.t - self.tapped, math.copysign(1, self.nearest.by)
            if since > 0.15 and _touched(p, q):  # a third touch: judge the second by where it was going
                return self.finish(q)
            gone = since > 0.3 and p.by * side < 4000 and p.uy * side < 0
            return self.finish(p) if _in_goal(_ball(p)) or gone or since > 3 else None
        up = p.wheels == 0 and p.cz > 150
        self.flying |= up
        if _distance(p) < _distance(self.nearest):
            self.nearest = p
        if touched and up:
            self.tapped = p.t
            return None
        if p.bz > 130 and p.t - self.bounce < 3.5 and not touched:
            return None
        n, flying = self.nearest, self.flying
        self.__init__()
        if not flying or _distance(n) > 1500:
            return None  # you weren't going for it
        height = n.bz - n.cz
        return {"hit": False, "gap": round(_distance(n)),
                "where": "low" if height > 150 else "high" if height < -150 else "far"}

    def finish(self, p):
        side = math.copysign(1, self.nearest.by)
        goal = p.by * side > 0 and (_in_goal(_ball(p)) or p.uy * side > 0 and _on_target(_ball(p), _spin(p)))
        m = {"hit": True, "wait": round(self.tapped - self.bounce, 2), "goal": goal,
             "ended": [round(v) for v in _ball(p)]}
        self.__init__()
        return m

    def stop(self, p):
        """The ball was reset, as after a goal. p is the last moment before that."""
        return self.finish(p) if self.tapped is not None else None


def grade_doubletap(m):
    if not m["hit"]:
        tip = {"low": "You were too low for the rebound. Keep climbing after the first touch.",
               "high": "You were too high for the rebound. Level out sooner after the first touch.",
               "far": "You didn't get to the rebound. Hit the first touch harder, then follow it straight in."}[m["where"]]
        return _score("doubletap", None, [
            Check("Second touch", MISS, "no", "yes", tip, 5),
            Check("Closest you got", OK if m["gap"] < 400 else MISS, f"{m['gap'] / 100:.1f} m", "touching", tip, 2)], None)
    return _score("doubletap", None, [
        Check("Second touch", GREAT, "yes", "yes", "", 5),
        Check("On target", GREAT if m["goal"] else MISS, "yes" if m["goal"] else "no", "yes",
              "You reached it, but it went wide. Meet the ball from the side away from the goal.", 3),
        Check("After the bounce", INFO, f"{m['wait']:.1f} s", "", "", 0)], None)


class WallDash:
    """Jump and flip straight back onto the wall, once or several times in a row."""

    def __init__(self):
        self.chain = []
        self.ground = self.off = self.flip = None
        self.landed = -9

    def feed(self, p, q):
        tap = _pressed(p, q, BUTTON)
        if self.off is None:
            if p.wheels >= 3:
                self.ground = p
            if tap and self.ground and p.t - self.ground.t < 0.1 and abs(_axes(self.ground)[1][2]) < 0.5:
                self.off, self.flip, self.left = p, None, False
                return None
            return self.finish(False) if self.chain and p.t - self.landed > 0.6 else None
        if tap and self.flip is None and abs(p.sf) + abs(p.sr) >= 0.5:
            self.flip = p.t
        self.left |= p.wheels < 3
        if self.left and p.wheels >= 3:
            off, flip = self.off, self.flip
            self.off, self.ground = None, p
            if flip is None:
                return self.finish(False) if self.chain else None
            self.chain.append((flip - off.t, p.t - flip, math.hypot(*_vel(off)), math.hypot(*_vel(p))))
            self.landed = p.t
        elif p.t - self.off.t > 0.7:
            fell = self.flip is not None and self.flip - self.off.t < 0.35
            gap = (self.flip or 0) - self.off.t
            self.off = None
            if self.chain or fell:
                return self.finish(fell, gap)
        return None

    def finish(self, fell, tap=0):
        c, self.chain = self.chain, []
        n = len(c)
        mean = lambda i: round(sum(d[i] for d in c) / n * 1000)
        if not n:
            return {"dashes": 0, "fell": True, "tap": round(tap * 1000)}
        return {"dashes": n, "fell": fell, "tap": mean(0), "back": mean(1),
                "from": round(c[0][2]), "to": round(c[-1][3])}


def grade_walldash(m):
    n = m["dashes"]
    late = m["tap"] > 170
    # A late second tap flips you too far out to get back, so that comes before the air roll.
    stay = "You fell off the wall. Hold air roll on the wall's side: left for a left wall, right for a right wall."
    checks = [Check("Dashes in a row", GREAT if n >= 3 else OK if n else MISS, str(n), "3 or more",
                    stay if m["fell"] else "Keep going: tap, tap, and again as soon as your wheels are back.", 3),
              Check("Second tap", _under(m["tap"], (100, 170)), f"{m['tap']} ms", "under 100 ms",
                    "Second tap too late, so you flip too far from the wall. Tap-tap, as fast as you can.", 5 if late else 3)]
    if n:
        gain, fast = (m["to"] - m["from"]) * KMH / n, m["to"] * KMH >= 79
        checks += [Check("Back on the wall", _under(m["back"], (250, 400)), f"{m['back']} ms", "under 250 ms",
                         "Your wheels come back late. Hold air roll before you jump, and don't let go.", 2),
                   Check("Speed per dash", GREAT if fast else _over(gain, (8, 4)), f"{gain:+.0f} km/h",
                         "+8 or top speed", "Little speed gained. Point the stick straight along the wall, not toward it.", 2)]
    return _score("walldash", None, checks, None)


class ZapDash:
    """Land on the front wheels, jump off them at once, then flip forward."""

    def __init__(self):
        self.step = None

    def feed(self, p, q):
        if self.step is None:
            if q.wheels == 0 and 1 <= p.wheels <= 2 and p.cz < 120 and q.pitch < -2:
                self.step, self.touch, self.nose, self.speed = "touch", p.t, -q.pitch, math.hypot(q.vx, q.vy)
                self.jump = None
            return None
        tap = _pressed(p, q, BUTTON)
        if self.step == "touch":
            if tap:
                self.step, self.jump = "jump", p.t
            elif p.t - self.touch > 0.3:
                self.step = None
        elif self.step == "jump":
            if tap and abs(p.sf) + abs(p.sr) >= 0.5:
                self.step, self.flip = "flip", p.t
            elif p.t - self.jump > 0.35:
                self.step = None
        elif self.step == "flip":
            if p.wheels >= 3:
                self.step, self.land = "land", p.t
            elif p.t - self.flip > 0.6:
                self.step = None
        elif p.t - self.land >= 0.1:
            self.step = None
            return {"nose": round(self.nose), "jump": round((self.jump - self.touch) * 1000),
                    "flip": round((self.flip - self.jump) * 1000),
                    "gain": round(math.hypot(p.vx, p.vy) - self.speed)}
        return None


def grade_zapdash(m):
    gain = m["gain"] * KMH
    return _score("zapdash", None, [
        Check("Jump after touching", _under(m["jump"], (80, 140)), f"{m['jump']} ms", "under 80 ms",
              "Jump the moment your front wheels touch.", 3),
        Check("Flip after the jump", _under(m["flip"], (100, 180)), f"{m['flip']} ms", "under 100 ms",
              "Flip sooner, while you're still only just off the ground.", 3),
        Check("Speed gained", _over(gain, (15, 8)), f"{gain:+.0f} km/h", "+15 or more",
              "Not much speed. Push the stick fully forward for the flip, and land on all four wheels.", 3),
        Check("Nose down", INFO, f"{m['nose']}°", "front wheels first", "", 0)], None)


KINDS = {"recovery": (Recovery, grade_recovery), "carry": (Carry, grade_carry),
         "groundair": (GroundDribble, grade_groundair), "airdribble": (WallDribble, grade_airdribble),
         "kuxir": (KuxirPinch, grade_kuxir), "powershot": (PowerShot, grade_powershot),
         "doubletap": (DoubleTap, grade_doubletap), "walldash": (WallDash, grade_walldash),
         "zapdash": (ZapDash, grade_zapdash)}


def grade_measured(mechanic, m):
    return KINDS[mechanic][1](m)


class Watcher:
    """Feeds every detector and returns [(mechanic, measurements)] for whatever just finished."""

    def __init__(self):
        self.prev = None
        self.watching = {}

    def feed(self, p):
        if _on_ball(p):
            p = p._replace(wheels=0)
        q, self.prev = self.prev, p
        # A pause, a reset ball or a new spot makes everything before it meaningless.
        if (q is None or not 0 < p.t - q.t < 0.25 or math.dist(_car(p), _car(q)) > 400
                or math.dist(_ball(p), _ball(q)) > 1000):
            last = [(name, d.stop(q)) for name, d in self.watching.items() if hasattr(d, "stop")]
            self.watching = {name: kind() for name, (kind, _) in KINDS.items()}
            return [(name, m) for name, m in last if m]
        found = [(name, d.feed(p, q)) for name, d in self.watching.items()]
        return [(name, m) for name, m in found if m]


def summarise(mechanic, results):
    """One Result for the last results of something graded in the background."""
    points = {GREAT: 1.0, OK: 0.6, MISS: 0.0}
    seen, lost = {}, {}
    for r in results:
        for c in r.checks:
            if c.grade != INFO:
                seen.setdefault(c.name, []).append(c)
                lost[c.name] = lost.get(c.name, 0) + (1 - points[c.grade]) * c.weight
    checks = []
    for name, all_ in seen.items():
        good = sum(c.grade == GREAT for c in all_)
        checks.append(Check(name, _over(good / len(all_), (0.8, 0.5)), f"{good} of {len(all_)}", all_[-1].target, "", 0))
    worst = max(lost, key=lost.get)
    tips = [c.tip for c in seen[worst] if c.grade != GREAT]
    headline = max(set(tips), key=tips.count) if tips else "Clean every time. Keep it up."
    return results[-1]._replace(score=round(sum(r.score for r in results) / len(results)), headline=headline,
                                checks=checks)
