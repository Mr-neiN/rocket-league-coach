"""Picks what to practise today from past tries, and sums up progress. No window code here."""
import time

from engine import GREAT, INFO, MECHANICS, OK

ITEMS = 3        # mechanics in a plan
TRIES = 15       # tries of each
CLEAN = 80       # a clean try scores at least this, as in the window
FEW = 5          # below this many tries an average means little
RECENT = 20      # tries that count as "now"
SLIP = 8         # points lost before it counts as slipping
AWAY = 3         # days without practice before it's worth mentioning
DAY_START = 4    # playing past midnight still belongs to the evening before

# Recoveries happen by themselves in any practice, so they never need their own slot.
PLANNABLE = [m for m in MECHANICS if m != "recovery"]


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t - DAY_START * 3600))


def _days_between(old, new):
    a, b = (time.mktime(time.strptime(day(t), "%Y-%m-%d")) for t in (old, new))
    return round((b - a) / 86400)  # rounded, because a day can have 23 or 25 hours


def _mean(rows):
    return sum(r["score"] for r in rows) / len(rows)


def need(rows, now):
    """(how much this needs practice, why, in words)."""
    if len(rows) < FEW:
        return 35, "You haven't tried this yet." if not rows else f"Only {len(rows)} tries so far."
    average = _mean(rows[-RECENT:])
    away = _days_between(rows[-1]["time"], now)
    before = rows[-2 * RECENT:-RECENT]
    slip = _mean(before) - average if len(before) >= RECENT // 2 else 0
    points = 100 - average + 10 * min(away, 5) + 2 * max(slip, 0)
    if slip >= SLIP:
        why = f"Slipping: your average went from {_mean(before):.0f} to {average:.0f}."
    elif away >= AWAY:
        why = f"Not practised for {away} days."
    else:
        why = f"You average {average:.0f} out of 100."
    return points, why


def aim(rows):
    """Clean tries to go for: two more than your recent rate. None without enough tries."""
    if len(rows) < FEW:
        return None
    recent = rows[-RECENT:]
    rate = sum(r["score"] >= CLEAN for r in recent) / len(recent)
    return min(TRIES, round(rate * TRIES) + 2)


def fix_first(results):
    """(check, how often it was good, tip) for what cost the most over these results, or None."""
    points = {GREAT: 1.0, OK: 0.6}
    lost, seen, good, tips = {}, {}, {}, {}
    for r in results:
        weighted = any(c.weight for c in r.checks)  # the oldest tries were saved without weights
        for c in r.checks:
            if c.grade == INFO:
                continue
            seen[c.name] = seen.get(c.name, 0) + 1
            good[c.name] = good.get(c.name, 0) + (c.grade == GREAT)
            lost[c.name] = lost.get(c.name, 0) + (1 - points.get(c.grade, 0)) * (c.weight if weighted else 1)
            if c.grade != GREAT and c.tip:
                tips.setdefault(c.name, []).append(c.tip)
    if not lost or not max(lost.values()):
        return None
    worst = max(lost, key=lost.get)
    said = tips.get(worst, [""])
    return worst, f"{good[worst]} of {seen[worst]}", max(reversed(said), key=said.count)


def make(history, now, skip=()):
    """Today's plan: what needs it most, at most one per folder, easiest first as a warm-up."""
    ranked = sorted(((*need(history[m], now), m) for m in PLANNABLE if m not in skip),
                    key=lambda x: -x[0])
    chosen, folders, new = [], set(), False
    for several_new in (False, True):  # one new thing a day, unless there's nothing else to pick
        for _, why, m in ranked:
            folder, untried = MECHANICS[m]["folder"], len(history[m]) < FEW
            if len(chosen) == ITEMS or folder in folders or (untried and new and not several_new):
                continue
            folders.add(folder)
            new |= untried
            chosen.append((m, why))
    chosen.sort(key=lambda x: -_mean(history[x[0]][-RECENT:]) if len(history[x[0]]) >= FEW else 0)
    return {"made": round(now),  # saved tries have whole seconds too
             "items": [{"mechanic": m, "why": why, "aim": aim(history[m])} for m, why in chosen]}


def usable(plan, now):
    """Whether a saved plan is still today's."""
    try:
        return bool(plan["items"]) and day(plan["made"]) == day(now) and all(
            i["mechanic"] in MECHANICS and "why" in i and "aim" in i for i in plan["items"])
    except (KeyError, TypeError):
        return False


def done(plan, item, history):
    """(tries, clean tries) since the plan was made."""
    rows = [r for r in history[item["mechanic"]] if r["time"] >= plan["made"]]
    return len(rows), sum(r["score"] >= CLEAN for r in rows)


def next_item(plan, history):
    return next((i for i in plan["items"] if done(plan, i, history)[0] < TRIES), None)


def progress(rows):
    """(average at the start, average now), without overlap. The start is None with too few tries."""
    if not rows:
        return None, None
    size = min(RECENT, len(rows) // 2)
    return (_mean(rows[:size]) if size >= FEW else None), _mean(rows[-(size if size >= FEW else RECENT):])


def curve(rows, window=10):
    """[(average of the last few tries, whether a new day starts here)], one per try."""
    return [(_mean(rows[max(0, i - window + 1):i + 1]), i > 0 and day(rows[i]["time"]) != day(rows[i - 1]["time"]))
            for i in range(len(rows))]
