"""Grades mechanics from whole flights recorded by the BakkesMod plugin.

How each move is done follows published guides; the numeric limits are estimates.
45 flick:  https://dignitas.gg/articles/how-to-master-the-45-degree-flick
90/180:    https://dignitas.gg/articles/a-rocket-league-guide-to-different-flicks-with-yukeo
Wavedash:  https://dignitas.gg/articles/wave-dashing-a-rocket-league-guide
"""
import math
from collections import namedtuple

from engine import GREAT, INFO, MISS, OK, Check, Result, _direction, _on_target, _score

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
        Check("Tilt", _grade(tilt, (8, 35), (3, 50)), f"{tilt:.0f}°", "8-35°",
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
    "musty": ((90, 150), (75, 170), "90° or more", 180),
}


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
    checks = [
        Check(label, _grade(turn, great, ok), value, target, turn_tip, 3),
        Check("Flip", GREAT if off <= 30 else OK if off <= 50 else MISS, went, want,
              f"Hold the stick {want} when you flip. You flipped {went}.", 3),
        Check("Hit the ball", GREAT if hit else MISS, "yes" if hit else "no", "yes",
              "You missed the ball. Keep it closer to the middle of your car as you jump.", 4),
    ]
    if hit:
        after = [p for p in pts if p.t <= hit.t + 0.1][-1]
        gain = (math.hypot(after.ux, after.uy, after.uz) - math.hypot(f.ux, f.uy, f.uz)) * KMH
        goal = _on_target((after.bx, after.by, after.bz), (after.ux, after.uy, after.uz))
        checks += [
            Check("Power", _grade(gain, (30, 999), (10, 999)), f"{gain:+.0f} km/h", "+30 or more",
                  "Weak hit. Let the ball settle on your car, then flip while it's still touching.", 2),
            Check("On target", INFO, "yes" if goal else "no", "yes", "", 0),
        ]
    return _score(name, None, checks, None)


def grade_flight(mechanic, points):
    pts = [P(*p) for p in points]
    return grade_wavedash(pts) if mechanic == "wavedash" else grade_flick(mechanic, pts)
