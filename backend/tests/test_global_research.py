"""India events and research commands: correct formulas, no look-ahead, and honest messages."""

from datetime import datetime, timezone
import math

import numpy as np
import pytest

from app.global_terminal import india
from app.global_terminal import research_math as rm
from tests.global_terminal_fakes import FakeOwnPrices
from tests.test_global_terminal import panels, rows, show

RNG = np.random.default_rng(3)


def walk(n: int = 500, sd: float = 0.01, seed: int = 1) -> np.ndarray:
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, sd, n)))


def test_tearsheet_on_known_prices() -> None:
    times = np.arange(5) * 86400.0
    t = rm.tearsheet(times, np.array([100, 110, 99, 99, 108.9]))
    assert t["total"] == pytest.approx(0.089)
    assert t["worst_fall"] == pytest.approx(-0.1)
    assert t["longest_below"] == 3
    assert t["best"] == pytest.approx(0.1) and t["up_days"] == 0.5
    assert t["yearly"] is None, "Four days say nothing about a year."
    assert rm.per_year(times) == 365


def test_pair_and_level_tests_tell_real_from_random() -> None:
    hits = sum(rm.unit_root(np.log(walk(seed=s)))[0] < -2.86 for s in range(200))
    assert hits <= 20, "About 5% of random prices may pass by luck."
    gap = np.zeros(500)
    for i in range(1, 500):
        gap[i] = 0.9 * gap[i - 1] + RNG.normal()
    root, half = rm.unit_root(gap)
    assert root < -4 and half == pytest.approx(-math.log(2) / math.log(0.9), rel=0.5)


def test_variance_ratio() -> None:
    wrong = sum(abs(rm.variance_ratio(walk(seed=s))[1]) > 1.96 for s in range(200))
    assert wrong <= 22
    steady = np.repeat(RNG.normal(0, 0.01, 100), 5)
    ratio, z = rm.variance_ratio(np.exp(np.cumsum(steady)))
    assert ratio > 2 and z > 1.96


def test_portfolio_weights() -> None:
    c = np.diag([0.04, 0.01])
    assert rm.risk_parity(c) == pytest.approx([1 / 3, 2 / 3])
    assert rm.smallest_risk(c) == pytest.approx([0.2, 0.8], abs=1e-4)
    for s in range(20):  # Holdings that move against each other must not break it.
        c = np.cov(np.random.default_rng(s).normal(0, 1, (5, 200)) + np.outer([1, -1, 1, -1, 0], np.random.default_rng(s + 99).normal(0, 2, 200)))
        w = rm.risk_parity(c)
        assert (w > 0).all() and rm.risk_shares(w, c) == pytest.approx([0.2] * 5, abs=1e-6)
    linked = np.array([[0.04, 0.019], [0.019, 0.01]])
    assert rm.smallest_risk(linked) == pytest.approx([0, 1], abs=1e-6), "No short selling."
    r = RNG.normal(0, 0.01, (300, 4)) @ RNG.normal(0, 1, (4, 4))
    full = rm.covariance(r)
    assert rm.risk_shares(rm.risk_parity(full), full) == pytest.approx([0.25] * 4, abs=1e-6)


def test_score_does_not_use_later_prices() -> None:
    prices = np.column_stack([walk(400, seed=s) for s in range(6)])
    before = rm.total_score(rm.factor_scores(prices[:300]))
    changed = prices.copy()
    changed[300:] *= 5
    assert rm.total_score(rm.factor_scores(changed[:300])) == pytest.approx(before)
    links = [np.mean(rm.score_record(np.column_stack([walk(500, seed=100 * k + s) for s in range(8)]))) for k in range(20)]
    assert abs(np.mean(links)) < 0.08, "Random prices must show no skill."


def test_event_paths_remove_the_market() -> None:
    market = RNG.normal(0, 0.01, 300)
    stock = 1.5 * market
    stock[200] += 0.05
    path = rm.event_paths(stock, market, [200])[0]
    assert path[4] == pytest.approx(0, abs=1e-9) and path[-1] == pytest.approx(0.05, abs=1e-9)
    assert len(rm.event_paths(stock, market, [10, 298])) == 0


def test_option_plans() -> None:
    call = rm.option_plan("call", 100, 0.2, 1, 0.05, 0.05)
    assert call["cost"] == pytest.approx(10.4506, abs=1e-3)
    assert call["best"] is None and call["worst"] == pytest.approx(-call["cost"])
    assert call["even"] == [pytest.approx(110.4506, abs=0.01)]
    bull = rm.option_plan("bull", 100, 0.2, 1, 0.05, 0.05)
    assert bull["best"] - bull["worst"] == pytest.approx(5)
    condor = rm.option_plan("condor", 100, 0.2, 0.1, 0.05, 0.05)
    assert condor["cost"] < 0 and condor["best"] == pytest.approx(-condor["cost"])
    assert condor["worst"] == pytest.approx(-condor["cost"] - 5) and len(condor["even"]) == 2
    covered = rm.option_plan("covered", 100, 0.2, 1, 0.05, 0.05)
    assert covered["worst"] == pytest.approx(-covered["cost"]), "The share can fall to zero."
    assert covered["best"] is not None
    for plan in rm.OPTION_PLANS:
        assert 0 <= rm.option_plan(plan, 100, 0.2, 0.1, 0.05, 0.05)["chance"] <= 1
    d2 = (math.log(100 / call["even"][0]) + (0.05 - 0.02)) / 0.2
    assert call["chance"] == pytest.approx(0.5 * math.erfc(-d2 / math.sqrt(2)), abs=1e-3)


def test_position_size() -> None:
    assert rm.position_size(100_000, 1, 1500, 1450) == {"units": 20, "value": 30_000, "loss": 1000, "limited_by_cash": 0}
    assert rm.position_size(10_000, 50, 1500, 1499)["units"] == 6
    assert rm.kelly(0.5, 1.5) == pytest.approx(1 / 6) and rm.kelly(0.4, 1) < 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Resignation of Statutory Auditor", ("risk", "Auditor change")), ("Action(s) taken or orders passed", ("risk", "Regulator or court")), ("Resignation of Mr X as Chief Financial Officer", ("risk", "Top person left")),
        ("Financial Results |Meeting Date: 14-Oct-2026", ("results", "Results")), ("Interim Dividend - Rs 5 Per Share", ("money", "Dividend")), ("Company has received an order worth Rs 20 crore", ("business", "Order won")),
        ("Appointment of Company Secretary", ("other", "Other")), ("Firefly Ltd updates", ("other", "Other")), ("Analysts/Institutional Investor Meet", ("business", "Investor meeting")), ("Default Rules", ("other", "Other")),
    ],
)
def test_word_rules(text: str, expected: tuple[str, str]) -> None:
    assert india.sort_event(text) == expected


def test_indian_dates() -> None:
    assert india.read_ist("31-Dec-2026 22:07:27") == datetime(2026, 12, 31, 16, 37, 27, tzinfo=timezone.utc).timestamp()
    assert india.meeting_day("Financial Results |Meeting Date: 14-Oct-2026") == "2026-10-14"
    assert india.meeting_day("no date") is None


async def test_indian_news_works_without_upstox() -> None:
    p = panels(accepted=[])
    news = await show(p, "TCS CN")
    assert news["problems"] == []
    titles = {r["title"]: r for r in rows(news)}
    assert "Bagged a new order worth Rs 900 crore" in titles and "Shares rise - after results" in titles
    assert titles["Shares rise - after results"]["src"] == "Example Times (Google News)"
    assert not any("Auditor" in t for t in titles), "News of another company must not appear."
    radar = await show(p, "RADAR", tab="risk")
    assert [(r["sym"], r["kind"]) for r in rows(radar)] == [("RELIANCE", "Auditor change")]
    assert rows(await show(p, "RADAR", find="tcs"))[0]["go"] == "TCS CN"
    assert rows(await show(p, "CACT"))[0]["day"] == "2027-01-14"
    assert {r["tag"] for r in rows(await show(p, "RELIANCE CF"))} == {"Dividend", "Auditor change"}
    assert {r["src"] for r in rows(await show(p, "N"))} >= {"Mint", "SEBI"}


async def test_member_gets_official_news_but_no_personal_feeds() -> None:
    p = panels(accepted=[])
    news = await show(p, "TCS CN", is_owner=False)
    assert any("Bagged" in r["title"] for r in rows(news)) and not any("Google" in r["src"] for r in rows(news))
    assert rows(await show(p, "RADAR", is_owner=False))


async def test_research_messages() -> None:
    p = panels(own=FakeOwnPrices())
    size = await show(p, "SIZE", stop="1600")
    assert "must be below" in size["problems"][0] and len(size["inputs"]) == 6
    assert "type a number" in (await show(p, "OSB", vol="abc"))["problems"][0]
    assert "at least 3" in (await show(p, "RANK", list="TCS INFY"))["problems"][0]
    assert "Write each holding" in (await show(p, "PORT", list="NIFTY -5"))["problems"][0]
    assert "US companies only" in (await show(p, "TCS EVTS"))["problems"][0]
    port = await show(p, "PORT", list="NIFTY 60, GOLD 40")
    shares = rows(port)
    assert [r["w0"] for r in shares] == [60, 40]
    assert all(r[f"w{i}"] is not None for r in shares for i in range(4))
    assert sum(r["risk"] for r in shares) == pytest.approx(100)
