"""The price list and the "what would this have cost on the API" sum. Expected values are worked out by hand
from the public price lists (USD per million tokens)."""
import pytest

from ai_usage_bar import prices
from conftest import write_config

M = 1_000_000
EACH = {"in": M, "cw": M, "cw1h": M, "cr": M, "out": M}      # one million tokens of every kind


@pytest.mark.parametrize("model, expected", [
    ("claude-opus-5-6", 4 + 5 + 8 + 0.20 + 20),
    ("claude-opus-5-5", 4 + 5 + 8 + 0.20 + 20),
    ("claude-fable-5-2", 8 + 10 + 16 + 0.20 + 40),
    ("claude-sonnet-5-6", 2 + 2.50 + 4 + 0.10 + 10),
    ("claude-sonnet-5-5", 2 + 2.50 + 4 + 0.10 + 10),
    ("claude-haiku-5-5", 0.10 + 0.125 + 0.20 + 0.01 + 0.50),
    ("claude-opus-4-8", 5 + 6.25 + 10 + 0.50 + 25),
    ("gpt-6.3-astra", 8 + 10 + 20 + 0.40 + 40),
    ("gpt-6.1-sol", 2 + 2.50 + 5 + 0.10 + 10),
])
def test_standard_prices(model, expected):
    assert prices.cost(model, "", EACH) == pytest.approx(expected)


def test_each_kind_of_token_has_its_own_price():
    assert prices.cost("claude-opus-5-5", "", {"in": M}) == pytest.approx(4)
    assert prices.cost("claude-opus-5-5", "", {"cw": M}) == pytest.approx(5)
    assert prices.cost("claude-opus-5-5", "", {"cw1h": M}) == pytest.approx(8)
    assert prices.cost("claude-opus-5-5", "", {"cr": M}) == pytest.approx(0.20)
    assert prices.cost("claude-opus-5-5", "", {"out": M}) == pytest.approx(20)
    assert prices.cost("claude-opus-5-5", "", {}) == 0


def test_a_realistic_request():
    # 1,200 uncached + 80,000 cache read + 3,000 written for an hour + 900 out, on Opus 5.5
    c = {"in": 1200, "cr": 80000, "cw1h": 3000, "out": 900}
    assert prices.cost("claude-opus-5-5", "", c) == pytest.approx(0.0048 + 0.016 + 0.024 + 0.018)


def test_fast_mode_doubles_every_kind_on_the_models_that_have_it():
    assert prices.cost("claude-opus-5-6", "fast", EACH) == pytest.approx(2 * 37.2)
    assert prices.cost("claude-opus-5-5", "fast", EACH) == pytest.approx(2 * 37.2)
    assert prices.cost("claude-fable-5-2", "fast", EACH) == pytest.approx(2 * 74.2)
    assert prices.cost("claude-sonnet-5-6", "fast", EACH) == pytest.approx(18.6)     # no fast price: standard
    assert prices.cost("claude-sonnet-5-5", "fast", EACH) == pytest.approx(18.6)


def test_us_only_inference_adds_ten_percent():
    assert prices.cost("claude-opus-5-5", "us", EACH) == pytest.approx(37.2 * 1.1)
    assert prices.cost("claude-opus-5-5", "fast+us", EACH) == pytest.approx(37.2 * 2 * 1.1)


def test_long_prompts_cost_more_on_the_models_priced_by_length():
    assert prices.cost("claude-haiku-5-5", "long", EACH) == pytest.approx(0.50 + 0.625 + 1 + 0.05 + 2.50)
    assert prices.cost("gpt-6.3-astra", "long", EACH) == pytest.approx(16 + 20 + 40 + 0.80 + 60)
    assert prices.cost("claude-opus-5-5", "long", EACH) == pytest.approx(37.2)      # one price for any length
    assert prices.long_over("claude-haiku-5-5") == 100_000
    assert prices.long_over("gpt-6.3-astra") == 272_000
    assert prices.long_over("claude-opus-5-5") is None
    assert prices.long_over("no-such-model") is None


def test_web_searches_are_charged_per_search():
    assert prices.cost("claude-opus-5-5", "", {"ws": 1000}) == pytest.approx(10)


def test_unknown_models_have_no_price():
    assert prices.cost("some-new-model", "", EACH) is None
    assert prices.find("some-new-model") is None
    assert prices.find(None) is None
    assert prices.find("") is None


def test_a_dated_model_id_uses_the_price_of_the_model():
    assert prices.cost("claude-sonnet-4-5-20250929", "", {"in": M, "out": M}) == pytest.approx(3 + 15)
    assert prices.cost("claude-opus-4-5@20251101", "", {"in": M, "out": M}) == pytest.approx(5 + 25)


def test_a_newer_model_is_not_priced_as_an_older_one_with_a_similar_name():
    assert prices.cost("claude-opus-5-7", "", EACH) is None
    assert prices.cost("claude-opus-5-5-preview", "", EACH) is None
    assert prices.cost("gpt-6.3-astra-mini", "", EACH) is None


def test_prices_from_the_config_file():
    write_config({"prices": {"some-new-model": {"in": 1, "out": 2, "cache_read": 0.5, "cache_write": 3, "cache_write_1h": 4},
                             "claude-opus-5-5": {"in": 100, "out": 200},
                             "broken": {"in": "x"}, "also-broken": 5}})
    t = prices.table()
    assert prices.cost("some-new-model", "", EACH, t) == pytest.approx(1 + 3 + 4 + 0.5 + 2)
    # only in / out given: cached and cache-writing tokens are charged like ordinary input
    assert prices.cost("claude-opus-5-5", "", EACH, t) == pytest.approx(100 * 4 + 200)
    assert prices.cost("broken", "", EACH, t) is None
    assert prices.cost("also-broken", "", EACH, t) is None
    assert prices.cost("claude-sonnet-5-5", "", EACH, t) == pytest.approx(18.6)      # the rest is untouched


def test_a_broken_config_file_leaves_the_built_in_prices():
    write_config({"prices": ["not", "a", "dict"]})
    assert prices.cost("claude-opus-5-5", "", EACH) == pytest.approx(37.2)


def test_every_built_in_price_is_complete():
    for model, p in prices.BUILT_IN.items():
        for row in (p, p.get("long") or p):
            assert all(isinstance(row[k], (int, float)) and row[k] >= 0 for k in ("in", "cw", "cw1h", "cr", "out")), model
        assert p["cr"] <= p["in"] <= p["cw"] <= p["cw1h"], model
        assert p["in"] < p["out"], model


# ---- Gemini (the models Antigravity runs on) and the names Antigravity gives its models ----
C3 = {"in": M, "cr": M, "out": M}       # Antigravity reports input, cached input and output


@pytest.mark.parametrize("model, inp, cached, out", [
    ("gemini-4-carbon", 4, 0.20, 20),
    ("gemini-4-neon", 3, 0.15, 15),
    ("gemini-4-hydrogen", 1.50, 0.075, 7.50),
    ("gemini-3.1-pro-preview", 2, 0.20, 12),
    ("gemini-3.5-flash-lite", 0.30, 0.03, 2.50),
    ("gemini-3.1-flash-lite", 0.25, 0.025, 1.50),
    ("gemini-3-flash-preview", 0.50, 0.05, 3),
    ("gemini-2.5-flash-lite", 0.10, 0.01, 0.40),
])
def test_gemini_prices(model, inp, cached, out):
    assert prices.cost(model, "", {"in": M}) == pytest.approx(inp)
    assert prices.cost(model, "", {"cr": M}) == pytest.approx(cached)
    assert prices.cost(model, "", {"out": M}) == pytest.approx(out)


def test_gemini_pro_costs_more_when_the_prompt_is_over_200k_tokens():
    assert prices.long_over("gemini-3.1-pro-preview") == 200_000
    assert prices.cost("gemini-3.1-pro-preview", "long", C3) == pytest.approx(4 + 0.40 + 18)
    assert prices.long_over("gemini-4-neon") is None


def test_a_price_that_changes_on_an_announced_day():
    # Gemini 3.8 Flash and 3.6 Flash: one price through 2026-12-31, twice that from 2027-01-01
    for model in ("gemini-3.8-flash", "gemini-3.6-flash"):
        assert prices.cost(model, "", C3, day="2026-12-31") == pytest.approx(0.75 + 0.075 + 3.75)
        assert prices.cost(model, "", C3, day="2027-01-01") == pytest.approx(1.50 + 0.15 + 7.50)
        assert prices.cost(model, "", C3, day="2027-08-15") == pytest.approx(1.50 + 0.15 + 7.50)
        assert prices.cost(model, "", C3) == pytest.approx(0.75 + 0.075 + 3.75)      # no day given: the first price
    assert prices.cost("claude-opus-5-5", "", C3, day="2027-01-01") == pytest.approx(4 + 0.20 + 20)


def test_antigravity_puts_the_thinking_effort_after_the_model_id():
    t = prices.table()
    assert prices.base("claude-sonnet-5-5-high", t) == "claude-sonnet-5-5"
    assert prices.base("claude-opus-5-5-medium", t) == "claude-opus-5-5"
    assert prices.base("claude-opus-4-6-thinking", t) == "claude-opus-4-6"
    assert prices.base("gemini-4-neon", t) == "gemini-4-neon"
    assert prices.cost(prices.base("claude-sonnet-5-5-high", t), "", C3, t) == pytest.approx(2 + 0.10 + 10)


@pytest.mark.parametrize("model", ["gemini-4-hydrogen-tiered-high", "gemini-4-argon-trial", "gemini-3.7-flash",
                                   "some-new-model-high", "claude-opus-5-7-high", "high", "", None])
def test_a_name_that_is_not_a_priced_model_plus_an_effort_is_left_alone(model):
    t = prices.table()
    assert prices.base(model, t) == model
    assert prices.cost(prices.base(model, t), "", C3, t) is None


def test_a_price_given_for_the_full_name_wins_over_the_shorter_name():
    write_config({"prices": {"claude-sonnet-5-5-high": {"in": 1, "out": 2}}})
    t = prices.table()
    assert prices.base("claude-sonnet-5-5-high", t) == "claude-sonnet-5-5-high"
    assert prices.cost(prices.base("claude-sonnet-5-5-high", t), "", {"in": M, "out": M}, t) == pytest.approx(3)


def test_a_price_that_changes_later_is_complete_too():
    later = [p["then"] for p in prices.BUILT_IN.values() if p.get("then")]
    assert later, "the Flash models carry their 2027 price"
    for day, row in later:
        assert day == "2027-01-01"
        assert all(isinstance(row[k], (int, float)) and row[k] >= 0 for k in ("in", "cw", "cw1h", "cr", "out"))
