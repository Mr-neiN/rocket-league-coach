"""Turns a stream of controller samples into graded mechanic attempts.

Knows nothing about windows or hardware, so it can be tested with made-up inputs.
Stick axes: x right = +1, y forward (up) = +1. Times are in seconds.
"""
import math
from collections import namedtuple

Sample = namedtuple("Sample", "t x y buttons")
Check = namedtuple("Check", "name grade value target tip weight")
Result = namedtuple("Result", "mechanic counted score headline checks attempt cancel_ms")

GREAT, OK, MISS = "great", "ok", "miss"
INFO = "info"  # shown for interest, never graded
ROLL_SIDES = {"left": -1, "right": 1, "either": 0}

DODGE_WINDOW = 1.45   # the second jump is lost about this long after the first
TAIL = 0.75           # how long to keep recording after the dodge

# Timing targets: (great, ok), except the cancels, which are windows. Loosen or tighten them here.
TARGETS = {  # milliseconds; where each number comes from is in TARGETS.md
    "speedflip": {"gap": (150, 220), "cancel": (0, 100), "cancel_ok": (0, 120)},
    "halfflip": {"gap": (200, 300), "cancel": (230, 380), "cancel_ok": (170, 450), "roll": (450, 600)},
    "fastaerial": {"gap": (300, 400), "hold": (150, 90), "boost": (100, 200)},
}

DEFAULT_BINDINGS = {
    "jump": "south",
    "boost": "east",
    "airroll": "west",
    "airroll_left": None,
    "airroll_right": None,
}


class Attempt:
    """Everything recorded from the first jump to shortly after the second."""

    def __init__(self, samples, jump_t, release_t, dodge_t, dodge):
        self.samples = samples
        self.jump_t = jump_t
        self.release_t = release_t
        self.dodge_t = dodge_t
        self.dodge = dodge  # the sample at the second press

    @property
    def gap(self):
        return self.dodge_t - self.jump_t

    def share(self, start, end, test):
        """Fraction of the time between start and end during which test(sample) holds."""
        held = total = 0.0
        for a, b in zip(self.samples, self.samples[1:]):
            lo, hi = max(a.t, start), min(b.t, end)
            if hi > lo:
                total += hi - lo
                if test(a):
                    held += hi - lo
        return held / total if total else 0.0

    def first(self, test):
        """Seconds from the dodge until test(sample) first holds, or None."""
        for s in self.samples:
            if s.t >= self.dodge_t and test(s):
                return s.t - self.dodge_t
        return None


class Tracker:
    """Feed it samples; it returns an Attempt when a two-press sequence finishes."""

    def __init__(self, bindings):
        self.bindings = bindings
        self.reset()

    def reset(self):
        self.samples = []
        self.jump_t = self.release_t = self.dodge_t = self.dodge = None
        self.was_down = True  # a button already held is not a new press

    def feed(self, s):
        down = self.bindings["jump"] in s.buttons
        pressed, released = down and not self.was_down, self.was_down and not down
        self.was_down = down

        if self.jump_t is not None and self.dodge_t is None and s.t - self.jump_t > DODGE_WINDOW:
            self._clear()  # just a single jump

        if self.jump_t is None:
            if pressed:
                self.jump_t, self.samples = s.t, [s]
            return None

        self.samples.append(s)
        if self.dodge_t is None:
            if released:
                self.release_t = s.t
            elif pressed:
                self.dodge_t, self.dodge = s.t, s
            return None

        if s.t - self.dodge_t >= TAIL:
            done = Attempt(self.samples, self.jump_t, self.release_t, self.dodge_t, self.dodge)
            self._clear()
            return done
        return None

    def _clear(self):
        self.samples = []
        self.jump_t = self.release_t = self.dodge_t = self.dodge = None


def _under(value, limits):
    return GREAT if value <= limits[0] else OK if value <= limits[1] else MISS


def _over(value, limits):
    return GREAT if value >= limits[0] else OK if value >= limits[1] else MISS


def _ms(seconds):
    return round(seconds * 1000)


def _roll_dir(s, b):
    """-1 left, +1 right, 0 no air roll."""
    if b.get("airroll_left") and b["airroll_left"] in s.buttons:
        return -1
    if b.get("airroll_right") and b["airroll_right"] in s.buttons:
        return 1
    if b.get("airroll") and b["airroll"] in s.buttons and abs(s.x) > 0.35:
        return 1 if s.x > 0 else -1
    return 0


def _gap_check(a, limits, name="Second jump"):
    gap = _ms(a.gap)
    hold = _ms(a.release_t - a.jump_t)
    grade = _under(gap, limits)
    if hold > gap / 2:
        tip = f"Tap the first jump. You held it {hold} ms."
    else:
        tip = f"Press jump again sooner. You waited {gap - hold} ms after letting go."
    return Check(name, grade, f"{gap} ms", f"under {limits[0]} ms", tip, 2)


def _cancel_check(cancel, targets, way):
    (first, last), (ok_first, ok_last) = targets["cancel"], targets["cancel_ok"]
    target = f"{first}-{last} ms" if first else f"under {last} ms"
    if cancel is None:
        when = "about 0.3 seconds into" if first else "right after"
        return Check("Flip cancel", MISS, "never", target, f"Push the stick fully {way} {when} the flip.", 4)
    ms = _ms(cancel)
    grade = GREAT if first <= ms <= last else OK if ok_first <= ms <= ok_last else MISS
    if ms < first:
        tip = f"Cancel later. Stick {way} was {first - ms} ms early, so the car stops before it's all the way round."
    else:
        tip = f"Cancel sooner. Stick {way} was {ms - last} ms late."
    return Check("Flip cancel", grade, f"{ms} ms", target, tip, 4)


def _ignored(mechanic, attempt, why):
    return Result(mechanic, False, None, why, [], attempt, None)


def _score(mechanic, attempt, checks, cancel):
    points = {GREAT: 1.0, OK: 0.6, MISS: 0.0, INFO: 0.0}
    total = sum(c.weight for c in checks)
    score = round(100 * sum(points[c.grade] * c.weight for c in checks) / total)
    faults = [c for c in checks if c.grade not in (GREAT, INFO)]
    if faults:
        # One thing to fix at a time: whichever fault costs the most points.
        headline = max(faults, key=lambda c: (1 - points[c.grade]) * c.weight).tip
    else:
        headline = "Clean. Do it again."
    return Result(mechanic, True, score, headline, checks, attempt,
                  None if cancel is None else _ms(cancel))


def grade_speedflip(a, b, deadzone, roll_side):
    d, targets = a.dodge, TARGETS["speedflip"]
    if abs(d.x) + abs(d.y) < deadzone:
        return _ignored("speedflip", a, "Double jump: the stick was centred on the second press.")
    angle = math.degrees(math.atan2(abs(d.x), d.y))
    if angle > 75:
        return _ignored("speedflip", a, "Not counted: that was a side or back flip.")
    cancel = a.first(lambda s: s.y <= -0.7)
    if angle < 12 and cancel is None:
        return _ignored("speedflip", a, "Not counted: that was a normal front flip.")

    side = 1 if d.x > 0 else -1
    word = "right" if side > 0 else "left"
    if angle < 20:
        tip = f"Aim the flip more to the {word}. It went almost straight."
    else:
        tip = "Aim the flip more forward. It went too far sideways."
    checks = [
        _gap_check(a, targets["gap"]),
        Check("Flip angle", GREAT if 20 <= angle <= 50 else OK if 12 <= angle <= 60 else MISS,
              f"{angle:.0f}° {word}", "20–50°", tip, 2),
        _cancel_check(cancel, targets, "back"),
    ]
    end = a.dodge_t + 0.6
    held = 0 if cancel is None else a.share(a.dodge_t + cancel, end, lambda s: s.y <= -0.5)
    checks.append(Check("Hold the cancel", _over(held, (0.85, 0.6)), f"{held:.0%}", "85% or more",
                        "Keep the stick back until the car levels out.", 3))
    # "either" means toward the side of the flip; otherwise the player's chosen side.
    want = ROLL_SIDES[roll_side] or side
    roll_word = "right" if want > 0 else "left"
    roll = a.share(a.dodge_t, a.dodge_t + TAIL, lambda s: _roll_dir(s, b) == want) * TAIL
    checks.append(Check(f"Air roll {roll_word}", _over(_ms(roll), (150, 60)), f"{_ms(roll)} ms",
                        "150 ms or more", f"Air roll {roll_word} to land on your wheels.", 1))
    boost = a.share(a.jump_t, end, lambda s: b["boost"] in s.buttons)
    checks.append(Check("Boost held", _over(boost, (0.85, 0.6)), f"{boost:.0%}", "85% or more",
                        "Keep boosting through the whole flip.", 1))
    return _score("speedflip", a, checks, cancel)


def grade_halfflip(a, b, deadzone, roll_side):
    d, targets = a.dodge, TARGETS["halfflip"]
    if abs(d.x) + abs(d.y) < deadzone:
        return _ignored("halfflip", a, "Double jump: the stick was centred on the second press.")
    angle = math.degrees(math.atan2(abs(d.x), -d.y))
    if angle > 60:
        return _ignored("halfflip", a, "Not counted: that wasn't a backflip.")
    word = "right" if d.x > 0 else "left"
    cancel = a.first(lambda s: s.y >= 0.7)
    checks = [
        _gap_check(a, targets["gap"]),
        Check("Straight back", _under(angle, (12, 25)), f"{angle:.0f}° {word}" if angle >= 1 else "0°", "under 12°",
              f"Pull straight back. The stick drifted {word}.", 2),
        _cancel_check(cancel, targets, "forward"),
    ]
    held = 0
    if cancel is not None:
        start = a.dodge_t + cancel
        held = a.share(start, max(start + 0.1, a.dodge_t + 0.45), lambda s: s.y >= 0.4)
    checks.append(Check("Hold the cancel", _over(held, (0.85, 0.6)), f"{held:.0%}", "85% or more",
                        "Keep the stick forward while the car comes round.", 2))
    want = ROLL_SIDES[roll_side]
    name = f"Air roll {roll_side}" if want else "Air roll"
    rolling = lambda s: _roll_dir(s, b) in ((want,) if want else (-1, 1))
    start = a.first(rolling)
    length = _ms(a.share(a.dodge_t, a.dodge_t + TAIL, rolling) * TAIL)
    limits = targets["roll"]
    if start is None or length < 80:
        roll = Check(name, MISS, "none" if start is None else f"only {length} ms",
                     f"by {limits[0]} ms", f"{name} after the cancel to land on your wheels.", 3)
    else:
        roll = Check(name, _under(_ms(start), limits), f"{_ms(start)} ms",
                     f"by {limits[0]} ms", "Start the air roll sooner after the cancel.", 3)
    checks.append(roll)
    return _score("halfflip", a, checks, cancel)


def grade_fastaerial(a, b, deadzone, roll_side):
    d, targets = a.dodge, TARGETS["fastaerial"]
    flipped = abs(d.x) + abs(d.y) >= deadzone
    if flipped and -d.y < abs(d.x):
        return _ignored("fastaerial", a, "Not counted: that was a front or side flip.")
    boosting = lambda s: b["boost"] in s.buttons
    tilt = a.share(a.jump_t, a.dodge_t, lambda s: s.y <= -0.5)
    boost_t = next((s.t for s in a.samples if boosting(s)), None)
    if boost_t is None and (flipped or tilt < 0.25):
        return _ignored("fastaerial", a, "Not counted: no boost, so not a fast aerial.")

    hold, gap = _ms(a.release_t - a.jump_t), _ms(a.gap)
    if gap - hold > 120:
        gap_tip = f"Jump again sooner. You waited {gap - hold} ms after letting go."
    else:
        gap_tip = f"Let go of the first jump sooner. You held it {hold} ms."
    checks = [
        Check("Hold first jump", _over(hold, targets["hold"]), f"{hold} ms",
              f"{targets['hold'][0]} ms or more",
              "Hold the first jump a little longer for more height.", 2),
        Check("Second jump", _under(gap, targets["gap"]), f"{gap} ms",
              f"under {targets['gap'][0]} ms", gap_tip, 3),
        Check("No backflip", MISS if flipped else GREAT, "flipped" if flipped else "clean",
              "stick centred", "Centre the stick as you jump again. That one backflipped.", 4),
        Check("Tilt back", _over(tilt, (0.5, 0.25)), f"{tilt:.0%}", "50% or more",
              "Pull the stick back as soon as you jump.", 2),
    ]
    if boost_t is None:
        checks.append(Check("Boost start", MISS, "never", f"by {targets['boost'][0]} ms",
                            "Boost as soon as you jump.", 3))
    else:
        start = _ms(boost_t - a.jump_t)
        held = a.share(boost_t, a.dodge_t + 0.6, boosting)
        checks += [
            Check("Boost start", _under(start, targets["boost"]), f"{start} ms",
                  f"by {targets['boost'][0]} ms", f"Boost sooner. It started {start} ms after the jump.", 2),
            Check("Boost held", _over(held, (0.85, 0.6)), f"{held:.0%}", "85% or more",
                  "Keep boosting through the second jump.", 1),
        ]
    return _score("fastaerial", a, checks, None)


CONTACT = 160      # car centre to ball centre when they touch, in game units. An estimate.
GRAVITY = 650
FLIP_SPEED = 500   # what a flip adds, in the direction of the flip
DIRECTIONS = ["front", "front-right", "right side", "back-right", "back", "back-left", "left side",
              "front-left"]


def _direction(ahead, right):
    return DIRECTIONS[round(math.degrees(math.atan2(right, ahead)) / 45) % 8]


def _in_goal(pos):
    """Is the ball's centre past a goal line? It can only get there through the goal."""
    return abs(pos[1]) > 5120


def _on_target(pos, vel):
    """Is the ball in a goal, or would it reach one in the air, ignoring bounces and drag?"""
    if _in_goal(pos):
        return True
    if abs(vel[1]) < 100:
        return False
    t = (math.copysign(5120, vel[1]) - pos[1]) / vel[1]
    x, z = pos[0] + vel[0] * t, pos[2] + vel[2] * t - 325 * t * t
    return t > 0 and abs(x) < 893 and z < 643


def flip_path(point, direction):
    """Simulates a flip from this moment, with no boost.

    point is [time, ball ahead, right, above, car velocity x3, ball velocity x3, ...].
    Returns (closest distance to the ball, seconds until then, height of the ball then).
    """
    _, x, y, z, cx, cy, cz, bx, by, bz = point[:10]
    angle = math.radians(45 * DIRECTIONS.index(direction))
    cx, cy = cx + FLIP_SPEED * math.cos(angle), cy + FLIP_SPEED * math.sin(angle)
    best, dt = (math.inf, 0, 0), 1 / 120
    for i in range(1, 79):  # a flip lasts about 0.65 s
        t = i * dt
        # From 0.15 s into a flip the game kills your falling speed. The ball keeps falling.
        cz = cz - GRAVITY * dt if t < 0.15 else 0
        bz -= GRAVITY * dt
        x, y, z = x + (bx - cx) * dt, y + (by - cy) * dt, z + (bz - cz) * dt
        distance = math.sqrt(x * x + y * y + z * z)
        if distance < best[0]:
            best = (distance, t, z)
    return best


def best_flip(point):
    """(direction, closest distance, seconds, ball height then) for the flip that gets nearest."""
    return min(((d, *flip_path(point, d)) for d in DIRECTIONS), key=lambda r: r[1])


def _later(point, wait):
    """The same moment after drifting for a while. Car and ball fall alike, so gravity cancels."""
    t, x, y, z, cx, cy, cz, bx, by, bz = point[:10]
    return [t + wait, x + (bx - cx) * wait, y + (by - cy) * wait, z + (bz - cz) * wait,
            cx, cy, cz - GRAVITY * wait, bx, by, bz - GRAVITY * wait]


def _window(track):
    """The longest run of moments when some flip would have hit: (start, end, direction)."""
    runs, run = [], []
    for point in track:
        direction, distance, _, _ = best_flip(point)
        if distance <= CONTACT:
            run.append((point[0], distance, direction))
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    if not runs:
        return None
    run = max(runs, key=len)
    return run[0][0], run[-1][0], min(run, key=lambda r: r[1])[2]


BOOST = 1058       # how hard boost pushes, in game units per second squared
TURN_RATE = 12.46  # how fast full stick speeds up a turn, in radians per second squared. RocketSim.


def _aim_words(ahead, right, up):
    """Turns a direction into something you can do with the nose of the car."""
    flat = math.hypot(ahead, right)
    height = math.degrees(math.atan2(up, flat))
    side = _direction(ahead, right).replace(" side", "").replace("front", "ahead")
    side = {"ahead": "straight ahead", "back": "behind you", "left": "to your left",
            "right": "to your right"}.get(side, side.replace("-", " and "))
    if height > 65:
        return "almost straight up"
    if height < -65:
        return "almost straight down"
    return f"{side}, " + ("steeply up" if height > 35 else "slightly up" if height > 10 else
                          "level" if height > -10 else "slightly down" if height > -35 else "steeply down")


def catch_up(track):
    """(tip, checks) for getting back to the ball after a reset, or None without enough data.

    Works in the frame of a falling car, where gravity cancels: the ball drifts away at a
    steady speed and boost is the only thing that closes the gap.
    """
    if len(track) < 5 or len(track[0]) < 13:
        return None

    def world(point, i):
        c, s = math.cos(math.radians(point[10])), math.sin(math.radians(point[10]))
        return (point[i] * c - point[i + 1] * s, point[i] * s + point[i + 1] * c, point[i + 2])

    first = track[0]
    gap = world(first, 1)
    drift = [b - c for b, c in zip(world(first, 7), world(first, 4))]
    size = math.hypot(*gap)
    leaving = sum(g * d for g, d in zip(gap, drift)) / size  # how fast the ball pulls away

    def off(point, way):
        yaw, pitch = math.radians(point[10]), math.radians(point[11])
        nose = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
        return math.degrees(math.acos(max(-1, min(1, sum(n * a for n, a in zip(nose, way))))))

    seconds = aim = None
    turning = 0  # how long it takes to get the nose round
    for i in range(3, 41):
        t = i / 20
        path = [g + d * t for g, d in zip(gap, drift)]
        way = [p / math.hypot(*path) for p in path]
        turning = math.sqrt(2 * math.radians(off(first, way)) / TURN_RATE)
        if 0.5 * BOOST * max(0, t - turning) ** 2 >= math.hypot(*path) - CONTACT:
            seconds, aim = t, way
            break

    checks = [Check("Ball left you at", GREAT if leaving < 250 else OK if leaving < 500 else MISS,
                    f"{max(0, leaving) * 0.036:.0f} km/h", "under 9 km/h", "", 0)]
    if aim is None:
        return ("The touch pushed you apart too fast to catch. Let go of boost earlier on the way in, "
                "so you're moving with the ball when you touch.", checks)

    c, s = math.cos(math.radians(first[10])), math.sin(math.radians(first[10]))
    where = _aim_words(aim[0] * c + aim[1] * s, -aim[0] * s + aim[1] * c, aim[2])
    length = f"{max(0.1, seconds - turning):.1f} seconds"

    ready = round(max(0.3, turning + 0.1), 1)  # turn first, then boost
    boosts = [p for p in track if p[12]]
    start = boosts[0][0] if boosts else None
    checks.append(Check("Boost after reset", GREAT if start is not None and start <= ready + 0.05 else MISS,
                        "none" if start is None else f"at {start:.1f} s", f"by {ready} s", "", 0))
    if start is None:
        return f"Chase it: point your nose {where}, and boost for about {length}.", checks
    chase = [p for p in boosts if p[0] <= start + 0.5]
    wrong = sum(off(p, aim) for p in chase) / len(chase)
    checks.append(Check("Nose to ball's path", GREAT if wrong <= 25 else OK if wrong <= 45 else MISS,
                        f"{wrong:.0f}° off", "under 25°", "", 0))
    if wrong > 45:
        return f"Your boost went the wrong way. Point your nose {where} first, then boost.", checks
    if start > ready + 0.05:
        return f"Boost sooner. You waited {start:.1f} seconds. Point your nose {where} right after the reset.", checks
    return f"Good chase, but too short. Hold boost for about {length}, with your nose {where}.", checks


def _motion(point):
    return "falling" if point[9] < -200 else "rising" if point[9] > 200 else "floating"


def _out_of_reach(point):
    """Why no flip works from here, and what to do about it."""
    _, _, _, height = best_flip(point)
    motion = _motion(point)
    if height < -100:
        how = "was falling" if motion == "falling" else "would have dropped"
        return f"The ball {how} below you. Flip while it is still slightly above you."
    if height > 100:
        how = "rising" if motion == "rising" else "too high"
        return f"The ball was {how} above you. Boost up closer to it before you flip."
    return "The ball got away. Boost after it first, then flip once you're close."


def advise_follow(e):
    """(headline, checks) for what happened with the flip after a reset."""
    point, track = e["moving"], e["track"]
    motion = _motion(point)
    metres = f"{math.dist(point[1:4], (0, 0, 0)) / 100:.1f} m, {motion}"
    want, nearest, _, _ = best_flip(point)
    reachable = nearest <= CONTACT
    window = _window(track)

    if not e["used"]:
        checks = [Check("Used the flip", MISS, "no", "yes", "", 0),
                  Check("Closest ball", GREAT if window else OK, metres, "in reach", "", 0)]
        if not window:
            tip, more = catch_up(track) or (_out_of_reach(point), [])
            return tip, checks + more
        start, end, direction = window
        checks.append(Check("Time to flip", GREAT, f"{start:.1f}-{end:.1f} s", direction, "", 0))
        when = f"about {start:.1f} seconds" if end - start < 0.1 else f"{start:.1f} to {end:.1f} seconds"
        return f"You could have hit that with a {direction} flip, {when} after the reset.", checks

    forward, side = e["stick_forward"], e["stick_right"]
    double = abs(forward) + abs(side) < 0.5
    went = "none" if double else _direction(forward, side)
    mine = math.inf if double else flip_path(point, went)[0]
    good = e["hit"] or mine <= CONTACT
    checks = [Check("Flip", MISS if double else GREAT if good else OK, went, want, "", 0),
              Check("Ball at flip", GREAT if reachable or e["hit"] else MISS, metres, "in reach", "", 0),
              Check("Hit the ball", GREAT if e["hit"] else MISS, "yes" if e["hit"] else "no", "yes", "", 0)]
    if e["hit"]:
        gain = (math.hypot(*e["velocity"]) - e["speed_before"]) * 0.036
        goal = _on_target(e["ball"], e["velocity"])
        checks += [Check("Ball speed", GREAT if gain >= 25 else OK if gain > 0 else MISS,
                         f"{gain:+.0f} km/h", "+25 or more", "", 0),
                   Check("On target", GREAT if goal else OK, "yes" if goal else "no", "yes", "", 0)]
        if goal and gain >= 25:
            return "Great use of the reset. Hard, and on target.", checks
        if goal:
            return "On target, but soft. Flip so the nose or a corner of the car hits the ball.", checks
        return "Good contact, but off target. Get the ball between you and the goal before you flip.", checks
    if double:
        hint = f"Hold the stick for a {want} flip" if reachable else "Hold the stick toward the ball"
        return f"That was a double jump. {hint} as you press jump.", checks
    if good:
        return "Right flip, just missed. Line up a little closer to the ball's path.", checks
    if reachable:
        return f"Wrong way. The ball was {motion}, and a {want} flip would have met it.", checks
    if window:
        return f"Too late. A {window[2]} flip {window[1]:.1f} seconds after the reset would have hit.", checks
    for wait in (0.1, 0.2, 0.3, 0.4, 0.5):
        direction, distance, _, _ = best_flip(_later(point, wait))
        if distance <= CONTACT:
            return f"Too early. Wait about {wait:.1f} seconds more, then {direction} flip.", checks
    tip, more = catch_up(track) or (_out_of_reach(point), [])
    return tip, checks + more


# Which wheels missed the ball -> what to do about it. Bits as in plugin/reset_detector.h.
WHEEL_SIDES = [(1 | 2, "front", "Bring the nose in toward the ball."),
               (4 | 8, "back", "Bring the tail in toward the ball."),
               (1 | 4, "left", "Roll your left side in toward the ball."),
               (2 | 8, "right", "Roll your right side in toward the ball.")]


def judge_timing(approach):
    """(tip or None, checks) for how the car turned to meet the ball before the touch.

    approach holds [seconds before the touch, angle off the ball, ..., ball's upward speed].
    The limits here are estimates until there are enough real tries to check them against.
    """
    if len(approach) < 8:
        return None, []
    end = approach[-1]
    best = min(approach, key=lambda p: p[1])
    recent = next(p for p in approach if p[0] >= end[0] - 0.12)
    turning = (end[1] - recent[1]) / max(end[0] - recent[0], 0.001)  # degrees a second; negative = closing in
    falling = end[7] < -200
    ready = 0
    for p in reversed(approach):
        if p[1] > 30:
            break
        ready = -p[0]

    if best[0] < -0.07 and end[1] - best[1] > 12:
        value, tip = f"{-best[0]:.1f} s early", (
            f"You turned too soon. Your wheels lined up best {-best[0]:.1f} seconds before the touch.")
    elif end[1] > 25 and turning < -60:
        late = min(0.5, (end[1] - 10) / -turning)
        why = "The ball was falling, so you had less time. " if falling else ""
        value, tip = f"{late:.1f} s late", f"{why}Start turning about {max(late, 0.1):.1f} seconds sooner."
    elif end[1] > 25:
        value, tip = f"{end[1]:.0f}° short", f"You stopped turning {end[1]:.0f}° short. Keep rolling until your wheels face the ball."
    else:
        value, tip = "on time", None
    return tip, [Check("Turn timing", OK if tip else GREAT, value, "on time", "", 0),
                 Check("Wheels facing ball", GREAT if ready >= 0.15 else OK, f"last {ready:.1f} s", "0.2 s or more", "", 0)]


# What the player's own resets had in common 0.1 s before the touch, from 97 recorded touches.
# A pattern rather than a rule, so it never costs points. See TARGETS.md.
MEET_SPEED, BALL_DROP, CAR_LEVEL = (16, 36), (-14.5, 0), 5.5  # km/h


def judge_approach(approach):
    """(tip or None, checks) for how the car and ball were moving just before they met."""
    near = min(approach, key=lambda p: abs(p[0] + 0.1), default=None)
    if near is None or abs(near[0] + 0.1) > 0.05:
        return None, []
    closing, car, ball = (near[i] * 0.036 for i in (5, 6, 7))
    word = lambda v, up, down: f"{up if v > 0 else down} {abs(v):.0f} km/h"
    slow, fast = closing < MEET_SPEED[0], closing > MEET_SPEED[1]
    met = BALL_DROP[0] <= ball <= BALL_DROP[1]
    level = abs(car) <= CAR_LEVEL
    tip = ("You were barely closing in. Keep moving into the ball." if slow else
           "You met the ball too hard. Ease off just before the touch." if fast else
           "The ball was still rising. Wait until it starts to drop." if ball > 0 else
           "The ball was dropping fast. Meet it sooner, just after its peak." if not met else
           "You were still climbing. Get up there a little sooner." if car > CAR_LEVEL else
           "You were already falling. Take off a little later." if not level else None)
    return tip, [Check("Closing in", OK if slow or fast else GREAT, f"{closing:.0f} km/h", "16-36 km/h", "", 0),
                 Check("Ball", GREAT if met else OK, word(ball, "rising", "dropping"), "dropping gently", "", 0),
                 Check("Your car", GREAT if level else OK, word(car, "climbing", "falling"), "about level", "", 0)]


def grade_flipreset(e):
    """Grades a ball touch reported by the BakkesMod plugin, not controller input."""
    got, wheels, mask = e["got"], e["wheels"], e.get("mask", 0)
    missed = next((side for side in WHEEL_SIDES if mask and not mask & side[0]), None)
    if missed:
        tip = f"Your {missed[1]} wheels missed. {missed[2]}"
    else:
        tip = "No reset. Get at least three wheels on the ball together."
    timing, timing_checks = judge_timing(e.get("approach", []))
    motion, motion_checks = judge_approach(e.get("approach", []))
    if timing:
        tip = timing
    elif motion:  # square on the ball already, so how you met it matters more than which wheel missed
        tip = motion
    checks = [
        Check("Flip reset", GREAT if got else MISS, "yes" if got else "no", "yes", tip, 5),
        # Three is enough in real play, so a reset never loses points here.
        Check("Wheels on ball", GREAT if got else _over(wheels, (3, 2)), f"{wheels} of 4",
              "3 or 4", tip, 2),
    ]
    if missed:
        checks.append(Check("Missed wheels", OK if got else MISS, missed[1], "none", tip, 0))
    if "angle" in e:
        checks.append(Check("Angle at touch", INFO, f"{e['angle']:.0f}°", "0° = wheels square on", "", 0))
    r = _score("flipreset", None, checks + timing_checks + motion_checks, None)
    return r._replace(headline="You got the reset. Now use the flip.") if got else r


MECHANICS = {
    "speedflip": {
        "folder": "Ground",
        "source": "controller",
        "name": "Speedflip",
        "grade": grade_speedflip,
        "steps": [
            "Drive forward and hold boost the whole time.",
            "Tap jump with the stick forward and slightly to one side.",
            "Tap jump again straight away to flip diagonally.",
            "Snap the stick fully back at once, and hold it there.",
            "Air roll to land on your wheels.",
        ],
    },
    "halfflip": {
        "folder": "Ground",
        "source": "controller",
        "name": "Half flip",
        "grade": grade_halfflip,
        "steps": [
            "Drive in reverse, or start from a stop.",
            "Tap jump with the stick straight back.",
            "Tap jump again to backflip.",
            "Just before you're upside down, push the stick fully forward and hold it.",
            "Air roll until you land on your wheels, facing the other way.",
        ],
    },
    "fastaerial": {
        "folder": "Air",
        "source": "controller",
        "name": "Fast aerial",
        "grade": grade_fastaerial,
        "steps": [
            "Press jump, pull the stick back and start boosting together.",
            "Hold that first jump for about a fifth of a second.",
            "Let go of jump and centre the stick.",
            "Tap jump again right away. If the stick is still back, you'll backflip.",
            "Pull back again to aim, and keep boosting.",
        ],
    },
    "flipreset": {
        "folder": "Air",
        "source": "reset",
        "name": "Flip reset",
        "steps": [
            "Fast aerial so you meet the ball just after its peak, as it starts to drop.",
            "Air roll until your wheels face the ball.",
            "Keep closing in on the ball gently. Don't float and wait for it.",
            "Get your wheels flat on the ball. Three is enough.",
            "Stay close and level with the ball, then flip toward it.",
        ],
    },
    "wavedash": {
        "folder": "Ground",
        "source": "flight",
        "name": "Wavedash",
        "steps": [
            "Do a small hop. The lower, the better.",
            "Pull the stick back slightly to bring your nose up.",
            "Just before your wheels touch, push the stick forward and press jump.",
            "Your wheels slam down flat, and you shoot forward.",
            "To dash sideways, tilt away from the direction you want to go.",
        ],
    },
    "flick45": {
        "folder": "Flicks",
        "source": "flight",
        "name": "45° flick",
        "steps": [
            "Balance the ball on your hood, slightly in front of the middle.",
            "Jump, and turn your car slightly to the right.",
            "Flip diagonally: back and to the left.",
            "Don't turn too far first, or it becomes a 90° flick.",
            "You can mirror it: turn left, then flip back and to the right.",
        ],
    },
    "flick90": {
        "folder": "Flicks",
        "source": "flight",
        "name": "90° flick",
        "steps": [
            "Balance the ball toward the front of your hood.",
            "Jump, and turn a quarter turn to the right.",
            "Side flip to the left. The ball goes left, fast.",
            "You can mirror it: turn left, then flip right.",
        ],
    },
    "flick180": {
        "folder": "Flicks",
        "source": "flight",
        "name": "180° flick",
        "steps": [
            "Balance the ball slightly forward on your hood, in the middle, and jump.",
            "Turn all the way round while the ball stays above you.",
            "Backflip, so your nose swings up through the ball.",
            "It's slow to set up, so start it early.",
        ],
    },
    "musty": {
        "folder": "Flicks",
        "source": "flight",
        "name": "Musty",
        "steps": [
            "Let the ball roll toward your front bumper, then jump.",
            "Push the stick forward to tip your nose down, past straight down.",
            "Pull the stick back and press jump to backflip.",
            "If you flip before your nose is far enough down, you get a normal backflip.",
        ],
    },
    "walldash": {
        "folder": "Ground",
        "source": "feed",
        "name": "Wall dash",
        "steps": [
            "Drive along a side wall and keep holding throttle.",
            "Wall on your left: hold {left}. Wall on your right: hold {right}. Don't let go until you're done.",
            "Push the stick straight forward, not toward the wall.",
            "Tap {jump} twice, very fast. The second tap flips you.",
            "When your wheels are back on the wall, tap-tap again.",
        ],
        "practise": [
            "Hold air roll and tap {jump} once. Repeat until you always snap back.",
            "Do one dash, drive on, then do another.",
            "Chain two, then three. Learn both walls.",
        ],
        "needs": [
            ("Second tap", "under 100 ms after the first"),
            ("Back on the wall", "under 250 ms after the flip"),
        ],
    },
    "zapdash": {
        "folder": "Ground",
        "source": "feed",
        "name": "Zap dash",
        "steps": [
            "Do a small hop, and tip your nose down so your front wheels land first.",
            "Centre the stick and tap jump the moment they touch.",
            "Push the stick forward and tap jump again at once to flip.",
            "It's the opposite of a wavedash, which lands on the back wheels.",
        ],
        "needs": [
            ("Jump", "under 80 ms after your front wheels touch"),
            ("Flip", "under 100 ms after that jump"),
            ("Speed gained", "+15 km/h or more"),
        ],
    },
    "groundair": {
        "folder": "Air",
        "source": "feed",
        "name": "Ground to air",
        "steps": [
            "Get the ball bouncing toward you in small bounces.",
            "Right after a bounce, hit it with your hood and jump at the same moment.",
            "Centre the stick and jump again, then tip your nose up.",
            "Wait a beat, then follow, nose just under the ball.",
            "Carry it softly with short taps of boost.",
        ],
        "needs": [
            ("Time on the ball", "1.5 seconds or more"),
            ("Distance", "never more than 3 m away"),
        ],
        "practise": [
            "Only pop the ball up, until it rises just ahead of you.",
            "Pop it, double jump and get one soft touch.",
            "Add a second and third touch.",
        ],
    },
    "airdribble": {
        "folder": "Air",
        "source": "feed",
        "name": "Wall to air",
        "steps": [
            "Roll the ball up a side wall and follow just behind it.",
            "Brake as you touch it near the top, then jump off.",
            "Turn upright: hold {left} if the wall is on your left, {right} if it's on your right.",
            "Wait a beat before you boost, or you knock it away.",
            "Carry it on your nose with short taps of boost.",
        ],
        "needs": [
            ("Time on the ball", "1.5 seconds or more"),
            ("Distance", "never more than 3 m away"),
        ],
        "practise": [
            "No ball: jump off the wall and turn upright.",
            "Only roll the ball up and pop it off cleanly.",
            "Training pack: 1F27-4030-7FDE-B4D5",
        ],
    },
    "doubletap": {
        "folder": "Shots",
        "source": "feed",
        "name": "Double tap",
        "steps": [
            "Hit the ball hard in the air, at the backboard above the goal.",
            "Stop boosting right after the touch, and stay in the air.",
            "Meet the rebound with short bursts of boost.",
            "Turn it down into the goal with your second touch.",
        ],
        "needs": [
            ("Second touch", "in the air, after the backboard"),
            ("Direction", "on target"),
        ],
    },
    "powershot": {
        "folder": "Shots",
        "source": "feed",
        "name": "Power shot",
        "steps": [
            "Line up with the middle of the ball and keep boosting.",
            "Jump a few car lengths before you reach it.",
            "Front flip just before you hit it, so your nose swings through the middle.",
            "Keep the stick forward until the ball is gone.",
        ],
        "needs": [
            ("Your speed", "70 km/h or more"),
            ("Flip", "less than 350 ms before you hit it"),
            ("Lined up", "within 30 cm of the middle"),
            ("Ball speed", "100 km/h or more"),
        ],
    },
    "kuxir": {
        "folder": "Shots",
        "source": "feed",
        "name": "Kuxir pinch",
        "steps": [
            "Roll the ball at a side wall, fairly fast, no bouncing.",
            "Follow a few car lengths behind, at an angle.",
            "Jump before it climbs and roll a quarter turn. Wall on your left: {left}. On your right: {right}.",
            "Flip diagonally: stick forward and away from the wall.",
            "Hit its side with your front corner, above the curve.",
        ],
        "needs": [
            ("Ball height", "2.6 to 5 m, just above the curve"),
            ("Ball speed", "130 km/h or more"),
        ],
        "practise": [
            "Only roll it, and watch where it leaves the curve.",
            "Follow it, jump and turn, without hitting it.",
            "Training pack: 0E99-5226-5F68-4804",
        ],
    },
    "recovery": {
        "folder": "Background",
        "source": "feed",
        "passive": True,
        "name": "Recoveries",
        "steps": [
            "Just play. Every landing after a real flight is graded quietly.",
            "Get your wheels toward the ground early. Air roll the short way.",
            "Point your nose the way you're flying.",
            "Hold powerslide as you touch down, and keep your foot down.",
        ],
    },
    "carry": {
        "folder": "Background",
        "source": "feed",
        "passive": True,
        "name": "Ball carrying",
        "steps": [
            "Just play. Every carry of a second or more is graded quietly.",
            "Let the ball settle over your hood, with its own ring on the green one.",
            "If the green ring turns thin, act: speed up if the ball is ahead, let off if it's behind.",
            "If it drifts sideways, steer gently toward it.",
        ],
    },
}
FOLDERS = ["Ground", "Air", "Flicks", "Shots", "Background"]


def grade(mechanic, attempt, bindings, deadzone=0.5, roll_side="either"):
    return MECHANICS[mechanic]["grade"](attempt, bindings, deadzone, roll_side)
