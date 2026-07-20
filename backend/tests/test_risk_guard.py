from app.config import get_settings
from app.models import Fundamentals, OrderRequest
from app.risk.risk_guard import evaluate


def setup_function() -> None:
    get_settings.cache_clear()


def test_buy_requires_a_stop() -> None:
    result = evaluate(
        OrderRequest(symbol="TEST", side="buy", quantity=1),
        account_value=10_000,
        buying_power=10_000,
        last_price=100,
    )
    assert result.approved is False
    assert "stop loss is required" in result.reasons[0]


def test_daily_drawdown_vetoes_new_buy() -> None:
    result = evaluate(
        OrderRequest(symbol="TEST", side="buy", quantity=1, stop=90),
        account_value=10_000,
        buying_power=10_000,
        day_pnl_pct=-5,
        last_price=100,
    )
    assert result.approved is False
    assert "account down" in result.reasons[0]


def test_position_is_scaled_to_account_cap() -> None:
    result = evaluate(
        OrderRequest(symbol="TEST", side="buy", quantity=100, stop=90),
        account_value=1_000,
        buying_power=10_000,
        last_price=100,
    )
    assert result.approved is True
    assert result.adjusted_quantity == 2
    assert result.adjusted_notional_usd == 200


def test_liquidity_floor_vetoes_buy() -> None:
    result = evaluate(
        OrderRequest(symbol="TEST", side="buy", quantity=1, stop=90),
        account_value=10_000,
        buying_power=10_000,
        last_price=100,
        fundamentals=Fundamentals(symbol="TEST", avg_dollar_volume_20d=10_000),
    )
    assert result.approved is False
    assert "liquidity floor" in result.reasons[0]

