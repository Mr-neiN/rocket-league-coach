"""Rebuilds the full result of a past try from history.jsonl and raw.jsonl."""
from engine import MECHANICS, Check, Result, Sample, Tracker, advise_follow, grade, grade_flipreset
from flights import grade_flight
from watch import grade_measured


def _attempt(raw):
    """Plays saved controller inputs back through the tracker."""
    tracker, rows, i = Tracker(raw["bindings"]), raw["inputs"], 0
    tracker.feed(Sample(-0.01, 0, 0, frozenset()))
    for ms in range(0, 3000, 4):
        while i + 1 < len(rows) and rows[i + 1][0] <= ms:
            i += 1
        done = tracker.feed(Sample(ms / 1000, rows[i][1], rows[i][2], frozenset(rows[i][3].split())))
        if done:
            return done
    return None


def _saved(row):
    """Only the score and measurements are left for tries made before raw.jsonl existed."""
    checks = [Check(name, g, value, "", "", 0) for name, (value, g) in row["checks"].items()]
    return Result(row["mechanic"], True, row["score"], "Saved before the coach kept full details.",
                  checks, None, row["cancel_ms"])


def rebuild(row, raws, deadzone=0.5):
    """The Result for a history row, regraded with today's rules when its details were saved."""
    if "measured" in row:
        return grade_measured(row["mechanic"], row["measured"])
    if row["mechanic"] == "flipreset":
        near = [i for i, r in enumerate(raws) if r["source"] == "plugin" and r["event"]["type"] == "touch"
                and abs(r["time"] - row["time"]) <= 2]
        if not near:
            return _saved(row)
        i = min(near, key=lambda i: abs(raws[i]["time"] - row["time"]))
        r = grade_flipreset(raws[i]["event"])
        for later in raws[i + 1:]:
            if later["source"] != "plugin":
                continue
            if later["event"]["type"] == "touch":
                break
            if later["event"]["type"] == "follow":
                tip, checks = advise_follow(later["event"])
                return r._replace(headline=tip, checks=r.checks + checks)
        return r
    if MECHANICS[row["mechanic"]]["source"] == "flight":
        raw = next((r for r in raws if r["source"] == "plugin" and r["event"]["type"] == "flight"
                    and r["time"] == row["time"]), None)
        r = raw and grade_flight(row["mechanic"], raw["event"]["points"])
        return r if r and r.counted else _saved(row)
    raw = next((r for r in raws if r["source"] == "controller" and r["mechanic"] == row["mechanic"]
                and r["time"] == row["time"]), None)
    attempt = raw and _attempt(raw)
    if not attempt:
        return _saved(row)
    r = grade(row["mechanic"], attempt, raw["bindings"], deadzone, raw["roll_side"])
    return r if r.counted else _saved(row)
