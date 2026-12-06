"""Trade-plan levels from the portfolio manager. Offline, no API keys."""
from app.agents.portfolio_manager import _build_plan
from app.models import TechnicalSnapshot


def tech(support, resistance, atr=2.0, last=100.0):
    # Levels are given ascending, exactly as indicators.py produces them.
    return TechnicalSnapshot(symbol="TEST", timeframe="6mo", last_close=last, atr=atr,
                             support=sorted(support), resistance=sorted(resistance))


def test_long_stop_uses_nearest_support_not_farthest():
    plan = _build_plan(0.5, tech(support=[50, 70, 96], resistance=[]), 100.0)
    assert plan.action == "buy"
    assert 94.0 < plan.stop < 96.0          # just under the 96 support
    assert plan.stop < plan.entry < plan.target


def test_long_far_support_falls_back_to_atr_stop():
    plan = _build_plan(0.5, tech(support=[50], resistance=[]), 100.0)
    assert plan.stop == 97.0                 # 1.5 x ATR(2)


def test_long_stop_never_tighter_than_one_atr():
    plan = _build_plan(0.5, tech(support=[99.8], resistance=[]), 100.0)
    assert plan.stop <= 98.0


def test_long_target_pays_at_least_2r():
    plan = _build_plan(0.5, tech(support=[96], resistance=[101, 104, 130]), 100.0)
    risk = plan.entry - plan.stop
    assert plan.target - plan.entry >= 2 * risk - 1e-9
    assert plan.target == 130.0              # 101/104 are too close for 2R


def test_short_levels_mirror_long():
    plan = _build_plan(-0.5, tech(support=[60, 80], resistance=[103, 150]), 100.0)
    assert plan.action == "sell"
    assert 103.0 < plan.stop < 104.0         # just above nearest resistance
    risk = plan.stop - plan.entry
    assert plan.entry - plan.target >= 2 * risk - 1e-9


def test_neutral_score_holds():
    plan = _build_plan(0.05, tech(support=[95], resistance=[105]), 100.0)
    assert plan.action == "hold" and plan.stop is None
