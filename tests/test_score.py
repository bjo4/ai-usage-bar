"""Scoring. tests/score_vectors.json is shared with the menu bar app (AIUsage --selftest), so the Python
and Swift implementations are checked against the same expected numbers."""
import json, os, re

import pytest

from ai_usage_bar import cli, common
from conftest import ROOT, TESTS

VECTORS = json.load(open(os.path.join(TESTS, "score_vectors.json")))


@pytest.mark.parametrize("c", VECTORS["cases"], ids=lambda c: c["name"])
def test_case(c):
    got, why = common.score_account(c["h5"], c["d7"], common.weight({"x": c["weight"]}, "x"), c["now"])
    if c["score"] is None:
        assert got is None
    else:
        assert got == pytest.approx(c["score"], rel=1e-9, abs=1e-12)
    assert why, "every result comes with an explanation"


def _rows(r):
    weights = {a["name"]: a["weight"] for a in r["accounts"] if "weight" in a}
    return weights, [{"name": a["name"], "current": False, "plan": None, "error": a.get("error"), "note": None,
                      "groups": [(None, {k: a[k] for k in ("h5", "d7") if a.get(k)})]} for a in r["accounts"]]


@pytest.mark.parametrize("r", VECTORS["rankings"], ids=lambda r: r["name"])
def test_ranking(r, monkeypatch):
    weights, accounts = _rows(r)
    monkeypatch.setattr(cli, "config", lambda tool: {"default": "personal", "order": [], "weights": weights})
    assert cli.best("claude", accounts, r["now"]) == r["best"]


@pytest.mark.parametrize("r", VECTORS["rankings"], ids=lambda r: r["name"])
def test_rank_agrees_with_best(r, capsys):
    """`*-auto` (common.rank) picks the same account as the ★ in the table (cli.best)."""
    rows = [(a["name"], None, a["error"]) if a.get("error") else
            (a["name"], *common.score_account(a.get("h5"), a.get("d7"), common.weight(a, "weight"), r["now"]))
            for a in r["accounts"]]
    if r["best"] is None:
        with pytest.raises(SystemExit) as e:
            common.rank(rows)
        assert e.value.code == 1
        assert "沒有可用的帳號" in capsys.readouterr().err
    else:
        assert common.rank(rows) == r["best"]


def test_vectors_cover_both_outcomes():
    scores = [c["score"] for c in VECTORS["cases"]]
    assert any(s is None for s in scores) and any(s for s in scores)
    assert len(VECTORS["cases"]) >= 25 and len(VECTORS["rankings"]) >= 8


def test_swift_uses_the_same_thresholds():
    """The three constants are written once in each language; this catches one side being changed alone."""
    swift = open(os.path.join(ROOT, "app", "Sources", "Score.swift")).read()

    def const(name):
        return float(re.search(rf"static let {name} = ([\d.]+)", swift).group(1))

    assert const("min5hLeft") == common.MIN_5H_LEFT
    assert const("min7dLeft") == common.MIN_7D_LEFT
    assert const("full5h") == common.FULL_5H


@pytest.mark.parametrize("value, expected", [(5, 5), (0.5, 0.5), (0, 0), ("5", 1), (True, 1), (False, 1), (-1, 1),
                                             (None, 1), ([2], 1), (float("inf"), 1), (float("nan"), 1)])
def test_weight(value, expected):
    assert common.weight({"a": value}, "a") == expected


def test_weight_missing_or_not_a_table():
    assert common.weight({}, "a") == 1
    assert common.weight(["a"], "a") == 1
    assert common.weight(None, "a") == 1
