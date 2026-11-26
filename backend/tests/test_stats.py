from datetime import UTC, datetime, timedelta

import pytest

from davicash.trading.stats import TradeRec, breakdown, by_family, summary

T = datetime(2026, 1, 1, tzinfo=UTC)


def rec(i, pnl, tf="M15", d="BUY", fam=()):
    return TradeRec(
        tf, d, pnl, pnl / 50, T + timedelta(hours=i), T + timedelta(hours=i, minutes=30), tuple(fam)
    )


def test_summary_hand_computed():
    ts = [rec(0, 100), rec(1, -50), rec(2, -50), rec(3, 100), rec(4, -50)]
    s = summary(ts, 1000.0)
    assert (
        s["trades"] == 5
        and s["wins"] == 2
        and s["losses"] == 3
        and s["win_rate"] == pytest.approx(40.0)
    )
    assert s["profit_factor"] == pytest.approx(200 / 150) and s["expectancy"] == pytest.approx(10.0)
    assert s["avg_win"] == 100 and s["avg_loss"] == -50 and s["payoff"] == pytest.approx(2.0)
    assert s["max_drawdown"] == pytest.approx(100.0) and s["max_drawdown_pct"] == pytest.approx(
        100 / 1100 * 100
    )
    assert (
        s["max_consecutive_losses"] == 2
        and s["net_pnl"] == pytest.approx(50.0)
        and s["final_equity"] == pytest.approx(1050)
    )


def test_empty_and_all_winners():
    assert summary([], 1000.0)["trades"] == 0 and summary([], 1000.0)["win_rate"] is None
    s = summary([rec(0, 10), rec(1, 20)], 1000.0)
    assert s["profit_factor"] is None and s["max_drawdown"] == 0 and s["win_rate"] == 100


def test_breakdowns():
    ts = [
        rec(0, 100, "M5", "BUY", ["ema", "sweep"]),
        rec(1, -50, "M15", "SELL", ["ema"]),
        rec(2, 100, "M15", "BUY", ["sweep"]),
    ]
    by = breakdown(ts, 1000.0, "tf")
    assert by["M5"]["trades"] == 1 and by["M15"]["trades"] == 2
    assert breakdown(ts, 1000.0, "direction")["SELL"]["net_pnl"] == -50
    f = by_family(ts, 1000.0, ["ema", "sweep", "htf"])
    assert f["ema"]["with"]["trades"] == 2 and f["ema"]["without"]["trades"] == 1
    assert f["htf"]["with"]["trades"] == 0 and f["sweep"]["with"]["net_pnl"] == 200
