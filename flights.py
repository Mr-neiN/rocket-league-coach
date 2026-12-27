"""Grades mechanics from whole flights recorded by the BakkesMod plugin.

How each move is done follows published guides; the numeric limits are estimates.
45 flick:  https://dignitas.gg/articles/how-to-master-the-45-degree-flick
90/180:    https://dignitas.gg/articles/a-rocket-league-guide-to-different-flicks-with-yukeo
Wavedash:  https://dignitas.gg/articles/wave-dashing-a-rocket-league-guide
"""
import math
from collections import namedtuple

from engine import GREAT, INFO, MECHANICS, MISS, OK, Check, Result, _direction, _on_target, _score

P = namedtuple("P", "t cx cy cz vx vy vz yaw pitch roll bx by bz ux uy uz wheels flags sf sr boost")
KMH = 0.036


def _wrap(degrees):
    return (degrees + 180) % 360 - 180


def _ignored(mechanic, why):
    return Result(mechanic, False, None, why, [], None, None)


def _axes(p):
    """The car's nose and roof directions in the arena."""
    y, i, r = (math.radians(v) for v in (p.yaw, p.pitch, p.roll))
    nose = (math.cos(i) * math.cos(y), math.cos(i) * math.sin(y), math.sin(i))
    roof = (-math.cos(r) * math.sin(i) * math.cos(y) - math.sin(r) * math.sin(y),
            -math.cos(r) * math.sin(i) * math.sin(y) + math.sin(r) * math.cos(y),
            math.cos(r) * math.cos(i))
    return nose, roof


def _find_flip(pts):
    """Index of the first moment a flip or double jump begins in the air."""
    for i in range(1, len(pts)):
        if pts[i].t > 0 and (pts[i].flags & 6) and not pts[i - 1].flags & 6:
            return i
    return None


def _grade(value, great, ok):
    return GREAT if great[0] <= value <= great[1] else OK if ok[0] <= value <= ok[1] else MISS


# Degrees of tilt before a wavedash. The top comes from the one guide that gives a number (60-70):
# https://www.gamepressunited.com/rocket-league-blog/complete-wavedash-tutorial/
# Recorded tries kept the full +18 km/h up to 46. The bottom is an estimate.
WAVE_TILT = (8, 70)


def grade_wavedash(pts):
    name, flip = "wavedash", _find_flip(pts)
    land = next((i for i, p in enumerate(pts) if p.t > 0.05 and p.wheels >= 2), None)
    if flip is None or (land is not None and land < flip):
        again = land is not None and next(
            (p for a, p in zip(pts[land:], pts[land + 1:]) if p.flags & 1 and not a.flags & 1), None)
        if again and again.t - pts[land].t < 0.25 and abs(again.sf) + abs(again.sr) >= 0.5:
            late = again.t - pts[land].t
            tip = f"Too late. Your wheels were down {late * 1000:.0f} milliseconds before you pressed jump."
            return _score(name, None, [Check("Flip before landing", MISS, f"{late * 1000:.0f} ms late",
                                             "just before", tip, 1)], None)
        return _ignored(name, "Not counted: no flip near the ground.")
    f, before = pts[flip], pts[flip - 1]
    if abs(f.sf) + abs(f.sr) < 0.5:
        return _ignored(name, "Not counted: that was a double jump. Hold a direction as you press jump.")
    down = next((p for p in pts[flip:] if p.wheels >= 2), None)
    if down is None or down.t - f.t > 0.6 or f.cz > 160:
        return _ignored(name, "Not counted: that flip was too high to be a wavedash.")

    wait = (down.t - f.t) * 1000
    after = [p for p in pts if p.t <= down.t + 0.15][-1]
    gain = (math.hypot(after.vx, after.vy) - math.hypot(before.vx, before.vy)) * KMH
    _, roof = _axes(before)
    dash = math.radians(f.yaw) + math.atan2(f.sr, f.sf)
    tilt = -math.degrees(math.asin(max(-1, min(1, roof[0] * math.cos(dash) + roof[1] * math.sin(dash)))))
    lean = "Pull your nose up a little" if abs(f.sf) >= abs(f.sr) and f.sf > 0 else "Tilt away from the dash a little"
    checks = [
        Check("Flip to landing", _grade(wait, (0, 120), (0, 220)), f"{wait:.0f} ms", "under 120 ms",
              "Flip later, just before your wheels touch.", 4),
        Check("Tilt", _grade(tilt, WAVE_TILT, (3, 85)), f"{tilt:.0f}°", "8-70°",
              f"{lean} before you land." if tilt < 8 else "Tilt less. You came down too steeply.", 2),
        Check("Speed gained", _grade(gain, (12, 999), (5, 999)), f"{gain:+.0f} km/h", "+12 or more",
              "Not much speed. Get your wheels flat on the ground right after the flip.", 3),
        Check("Hop height", INFO, f"{(max(p.cz for p in pts[:flip + 1]) - pts[0].cz) / 100:.1f} m",
              "lower is quicker", "", 0),
    ]
    return _score(name, None, checks, None)


FLICKS = {
    # name: (turn: great range, ok range, target text), flip relative to a right turn, in degrees
    "flick45": ((25, 65), (15, 75), "25-65°", -135),
    "flick90": ((70, 110), (60, 125), "70-110°", -90),
    "flick180": ((155, 180), (135, 180), "155° or more", 180),
    "musty": ((90, 150), (85, 180), "90° or more", 180),
}


# Where the ball should be as you jump, in cm from the car's centre: ahead (great, ok), to the
# side (great, ok). The musty numbers are from recorded tries. The rest turn guides' words, such as
# "slightly forward on your hood", into numbers. See TARGETS.md.
SETUP = {
    "flick45": ((25, 80), (5, 95), 40, 55),
    "flick90": ((25, 85), (5, 100), 40, 55),
    "flick180": ((25, 70), (5, 90), 20, 40),
    "musty": ((78, 100), (60, 110), 20, 40),
}


# Carries are graded on 5-95 cm ahead and 40 to the side (watch.py). The ring turns thin a little
# before that, while there's still time to catch the ball.
CARRY_RING = "ring 50 15 80 30"


def ring_message(mechanic):
    """Tells the plugin where to draw the green ring. Read by parseRing in plugin/ring.h."""
    if mechanic == "carry":
        return CARRY_RING
    if mechanic not in SETUP:
        return "ring off"
    (nearest, farthest), _, side, _ = SETUP[mechanic]
    return f"ring {(nearest + farthest) / 2:.0f} {nearest} {farthest} {side}"


def requirements(mechanic):
    """[(what, what's needed)] to do it well. For flicks, from the limits they're graded by."""
    if mechanic not in SETUP:
        return MECHANICS[mechanic].get("needs", [])
    (nearest, farthest), _, side, _ = SETUP[mechanic]
    flip = {"flick45": "diagonally back, away from your turn", "flick90": "sideways, away from your turn"}
    return [("Ball", f"{nearest}-{farthest} cm ahead, within {side} cm of centre"),
            ("Nose down" if mechanic == "musty" else "Turn", FLICKS[mechanic][2]),
            ("Flip", flip.get(mechanic, "straight back")),
            ("Ball speed", "90 km/h or more") if mechanic == "flick45" else ("Power", "+30 km/h or more")]


def list_message(mechanic):
    """The same list for the plugin to show in the game, in plain ASCII. Read by parseList."""
    lines = (f"{what}: {need}".replace("°", " degrees") for what, need in requirements(mechanic))
    return "list " + "\n".join(lines)


def guide_message(mechanic):
    """Which moving guide the plugin should draw. Read by parseGuide in plugin/guides.h."""
    if mechanic == "flipreset":
        return "guide aim"
    if mechanic not in FLICKS:
        return "guide off"
    nearest, farthest = FLICKS[mechanic][0]
    return f"guide turn {nearest} {farthest} {int(mechanic == 'musty')}"


def _ball_on_car(pts):
    """Where the ball sat as the car left the ground: cm ahead of its centre, cm to its right."""
    before = [p for p in pts if p.t <= 0]
    p = next((p for p in reversed(before) if p.wheels >= 3), before[-1])
    yaw, dx, dy = math.radians(p.yaw), p.bx - p.cx, p.by - p.cy
    return dx * math.cos(yaw) + dy * math.sin(yaw), dy * math.cos(yaw) - dx * math.sin(yaw)


def _setup_checks(name, pts):
    ahead, right = _ball_on_car(pts)
    great, ok, side_great, side_ok = SETUP[name]
    if ahead < great[0]:
        tip = (f"The ball was {great[0] - ahead:.0f} centimetres too far back. "
               "Slow down slightly so it rolls forward, then jump.")
    else:
        tip = (f"The ball was {ahead - great[1]:.0f} centimetres too far forward. "
               "Speed up slightly to get under it, then jump.")
    side = "right" if right > 0 else "left"
    return [
        Check("Ball front to back", _grade(ahead, great, ok),
              f"{abs(ahead):.0f} cm {'ahead' if ahead >= 0 else 'behind'}", f"{great[0]}-{great[1]} ahead", tip, 3),
        Check("Ball side to side", _grade(abs(right), (0, side_great), (0, side_ok)),
              "centred" if abs(right) < 5 else f"{abs(right):.0f} cm {side}", f"within {side_great} cm",
              f"The ball was too far {side}. Steer {side} slightly to get back under it.", 2),
    ]


def grade_flick(name, pts):
    great, ok, target, expected = FLICKS[name]
    carry = [p for p in pts if -0.3 <= p.t <= 0]
    on_car = [p for p in carry if math.hypot(p.bx - p.cx, p.by - p.cy) < 150 and 80 < p.bz - p.cz < 210]
    if not carry or len(on_car) < 0.6 * len(carry):
        return _ignored(name, "Not counted: carry the ball on your car before you jump.")
    flip = _find_flip(pts)
    if flip is None:
        return _ignored(name, "Not counted: you jumped but didn't flip.")
    f, start = pts[flip], next(p for p in pts if p.t >= 0)

    if name == "musty":
        nose, _ = _axes(f)
        yaw = math.radians(start.yaw)
        turn = math.degrees(math.atan2(-nose[2], nose[0] * math.cos(yaw) + nose[1] * math.sin(yaw)))
        label, value = "Nose down", f"{turn:.0f}°"
        turn_tip = ("Tip your nose further down before you flip, past straight down." if turn < great[0]
                    else "You tipped too far. Flip sooner.")
        side = 1
    else:
        signed = _wrap(f.yaw - start.yaw)
        turn, side = abs(signed), 1 if signed >= 0 else -1
        label, value = "Turn", f"{turn:.0f}° {'right' if side > 0 else 'left'}"
        turn_tip = (f"Turn further before you flip. You only turned {turn:.0f}°." if turn < great[0]
                    else f"Flip sooner. You turned {turn:.0f}°, which is too far for this flick.")

    want = _direction(math.cos(math.radians(expected * side)), math.sin(math.radians(expected * side)))
    centred = abs(f.sf) + abs(f.sr) < 0.5
    off = 180 if centred else abs(_wrap(math.degrees(math.atan2(f.sr, f.sf)) - expected * side))
    went = "none" if centred else _direction(f.sf, f.sr)

    hit = None
    for a, b in zip(pts[flip:], pts[flip + 1:]):
        if b.t - f.t > 0.65:
            break
        near = math.dist((b.cx, b.cy, b.cz), (b.bx, b.by, b.bz)) < 280
        if near and math.dist((a.ux, a.uy, a.uz), (b.ux, b.uy, b.uz)) > 100:
            hit = b
            break
    setup = _setup_checks(name, pts)
    # A bad setup or a late flip explains a miss or a weak hit better than a general tip does.
    cause = next((c.tip for c in setup if c.grade != GREAT), None)
    if name == "musty" and f.t > 0.7:
        cause = cause or f"You flipped {f.t:.1f} seconds after jumping. Flip sooner, before the ball gets away."
    checks = setup + [
        Check(label, _grade(turn, great, ok), value, target, turn_tip, 3),
        Check("Flip", GREAT if off <= 30 else OK if off <= 50 else MISS, went, want,
              f"Hold the stick {want} when you flip. You flipped {went}.", 3),
        Check("Hit the ball", GREAT if hit else MISS, "yes" if hit else "no", "yes",
              "You missed the ball. " + (cause or "Flip while it's still close to your car."), 4),
    ]
    if hit:
        after = [p for p in pts if p.t <= hit.t + 0.1][-1]
        speed = math.hypot(after.ux, after.uy, after.uz) * KMH
        gain = speed - math.hypot(f.ux, f.uy, f.uz) * KMH
        weak = "Weak hit. " + (cause or "Let the ball settle on your car, then flip while it's still close.")
        goal = _on_target((after.bx, after.by, after.bz), (after.ux, after.uy, after.uz))
        checks += [
            Check("Ball speed", _grade(speed, (90, 999), (70, 999)), f"{speed:.0f} km/h", "90 or more", weak, 2)
            if name == "flick45" else
            Check("Power", _grade(gain, (30, 999), (10, 999)), f"{gain:+.0f} km/h", "+30 or more", weak, 2),
            Check("On target", INFO, "yes" if goal else "no", "yes", "", 0),
        ]
    else:  # nothing to measure, but keep what's needed on screen
        what, need = requirements(name)[-1]
        checks.append(Check(what, INFO, "no hit", need.replace(" km/h", ""), "", 0))
    return _score(name, None, checks, None)


def grade_flight(mechanic, points):
    pts = [P(*p) for p in points]
    return grade_wavedash(pts) if mechanic == "wavedash" else grade_flick(mechanic, pts)
