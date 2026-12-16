#!/usr/bin/env python3
"""Random scoring cases with the scores the Python implementation gives them, in the format of
tests/score_vectors.json. The menu bar app checks its own results against this file:

    python3 tests/random_vectors.py 3000 > random.json && AIUsage --selftest random.json

score_vectors.json holds the hand-checked cases; this is the differential test on top of it: the same
thousands of inputs through both implementations must give the same numbers and the same pick.
Usage: random_vectors.py [count] [seed]"""
import json, os, random, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from ai_usage_bar.common import score_account, weight  # noqa: E402

NOW = 1000000
PCTS = [0, 1, 9.5, 10, 37.5, 40, 59.5, 60, 62.5, 89.5, 90, 90.5, 95, 96.5, 97, 97.5, 99, 100, 104, 120]
RESETS = [None, NOW - 3600, NOW - 1, NOW, NOW + 1, NOW + 900, NOW + 1799, NOW + 1800, NOW + 1801, NOW + 3599,
          NOW + 3600, NOW + 3601, NOW + 7200, NOW + 18000, NOW + 90000, NOW + 360000, NOW + 604800]
WEIGHTS = [1, 1, 1, 5, 10, 20, 0.5, 0, "5", True, -2, None]


def window(rnd):
    kind = rnd.random()
    if kind < 0.15:
        return None
    if kind < 0.2:
        return {"pct": None, "resetsAt": rnd.choice(RESETS)}
    pct = rnd.choice(PCTS) if rnd.random() < 0.7 else rnd.randrange(0, 2200) / 20
    return {"pct": pct, "resetsAt": rnd.choice(RESETS)}


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    rnd = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 20261217)
    cases, rankings = [], []
    for i in range(count):
        c = {"name": f"random {i}", "now": NOW, "weight": rnd.choice(WEIGHTS), "h5": window(rnd), "d7": window(rnd)}
        c["score"] = score_account(c["h5"], c["d7"], weight(c, "weight"), NOW)[0]
        cases.append(c)
    for i in range(count // 4):
        accounts, best = [], None
        for k in range(rnd.randrange(0, 6)):
            a = {"name": f"a{k}", "h5": window(rnd), "d7": window(rnd)}
            if rnd.random() < 0.5:
                a["weight"] = rnd.choice(WEIGHTS)
            if rnd.random() < 0.1:
                a["error"] = "HTTP 500"
            accounts.append(a)
            score = None if a.get("error") else score_account(a["h5"], a["d7"], weight(a, "weight"), NOW)[0]
            if score is not None and (best is None or score > best[0]):
                best = (score, a["name"])
        rankings.append({"name": f"random ranking {i}", "now": NOW, "accounts": accounts, "best": best and best[1]})
    json.dump({"cases": cases, "rankings": rankings}, sys.stdout)


if __name__ == "__main__":
    main()
