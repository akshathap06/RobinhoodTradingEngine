"""Unit tests for the deterministic Risk Guard: the last gate before any order
reaches the broker. These run offline, with no API keys and no network."""
from types import SimpleNamespace

import pytest

from app.models import Fundamentals, OrderRequest, TradePlan
from app.risk import risk_guard


@pytest.fixture(autouse=True)
def fixed_settings(monkeypatch):
    """Pin risk limits so tests don't depend on a local .env."""
    settings = SimpleNamespace(
        risk_max_position_usd=1000.0,
        risk_max_position_pct=20.0,
        risk_max_daily_drawdown_pct=5.0,
        risk_min_avg_dollar_volume=2_000_000.0,
        risk_require_stop=True,
    )
    monkeypatch.setattr(risk_guard, "get_settings", lambda: settings)
    return settings


def buy(qty=1.0, price=100.0, stop=95.0, target=None):
    return OrderRequest(symbol="AAPL", side="buy", quantity=qty,
                        order_type="limit", limit_price=price, stop=stop, target=target)


def evaluate(order, **kw):
    kw.setdefault("account_value", 10_000.0)
    kw.setdefault("buying_power", 10_000.0)
    return risk_guard.evaluate(order, **kw)


def test_clean_order_is_approved_unchanged():
    result = evaluate(buy(qty=2, price=100, stop=95))
    assert result.approved
    assert result.adjusted_quantity == 2
    assert result.adjusted_notional_usd == 200
    assert result.reasons == ["All risk checks passed."]


def test_rejects_order_without_valid_price():
    order = OrderRequest(symbol="AAPL", side="buy", quantity=1, stop=95)
    result = evaluate(order, last_price=None)
    assert not result.approved


def test_daily_drawdown_circuit_breaker_vetoes_buys():
    result = evaluate(buy(), day_pnl_pct=-6.0)
    assert not result.approved
    assert "VETO" in result.reasons[0]


def test_drawdown_breaker_does_not_block_sells():
    sell = OrderRequest(symbol="AAPL", side="sell", quantity=1, limit_price=100)
    result = evaluate(sell, day_pnl_pct=-20.0)
    assert result.approved


def test_size_is_capped_by_buying_power():
    result = evaluate(buy(qty=5, price=100), buying_power=250.0)
    assert result.approved
    assert result.adjusted_notional_usd <= 250.0


def test_size_is_capped_by_max_position_usd():
    result = evaluate(buy(qty=50, price=100))  # $5,000 requested, $1,000 cap
    assert result.approved
    assert result.adjusted_notional_usd == pytest.approx(1000.0)


def test_size_is_capped_by_percent_of_account():
    # 20% of a $2,000 account = $400, tighter than the $1,000 cap.
    result = evaluate(buy(qty=8, price=100), account_value=2_000.0)
    assert result.adjusted_notional_usd == pytest.approx(400.0)


def test_illiquid_names_are_vetoed():
    fundamentals = Fundamentals(symbol="TINY", avg_dollar_volume_20d=50_000.0)
    result = evaluate(buy(), fundamentals=fundamentals)
    assert not result.approved
    assert "liquidity" in result.reasons[0]


def test_buy_without_stop_is_vetoed():
    result = evaluate(buy(stop=None))
    assert not result.approved
    assert "stop loss is required" in result.reasons[0]


def test_stop_above_entry_is_vetoed():
    result = evaluate(buy(price=100, stop=101))
    assert not result.approved


def test_stop_from_trade_plan_is_accepted():
    plan = TradePlan(action="buy", stop=90.0, target=130.0)
    result = evaluate(buy(stop=None), plan=plan)
    assert result.approved


def test_poor_risk_reward_warns_but_allows():
    # Risk $5, reward $2 -> R:R 0.4
    result = evaluate(buy(price=100, stop=95, target=102))
    assert result.approved
    assert any("risk:reward" in r for r in result.reasons)


def test_quantity_rounded_to_broker_precision():
    result = evaluate(buy(qty=1.123456789, price=10, stop=9))
    assert result.adjusted_quantity == round(1.123456789, 6)


def test_quantity_rounding_to_zero_is_vetoed():
    result = evaluate(buy(qty=0.0000001, price=100, stop=95))
    assert not result.approved
