"""Pydantic schemas shared across services, agents, and the API layer."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Bias = Literal["bullish", "bearish", "neutral"]
Action = Literal["buy", "sell", "hold"]


# --------------------------------------------------------------------------- #
# Market data                                                                  #
# --------------------------------------------------------------------------- #
class Candle(BaseModel):
    time: int  # unix seconds
    open: float
    high: float
    low: float
    close: float
    volume: float


class Quote(BaseModel):
    symbol: str
    price: float
    change: float
    change_pct: float
    currency: str = "USD"
    market_state: str = "UNKNOWN"


class Fundamentals(BaseModel):
    symbol: str
    name: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    market_cap: Optional[float] = None
    pe: Optional[float] = None
    forward_pe: Optional[float] = None
    peg: Optional[float] = None
    price_to_book: Optional[float] = None
    profit_margin: Optional[float] = None
    revenue_growth: Optional[float] = None
    earnings_growth: Optional[float] = None
    debt_to_equity: Optional[float] = None
    beta: Optional[float] = None
    dividend_yield: Optional[float] = None
    target_mean_price: Optional[float] = None
    recommendation: Optional[str] = None
    next_earnings_date: Optional[str] = None
    avg_dollar_volume_20d: Optional[float] = None


# --------------------------------------------------------------------------- #
# Technicals                                                                   #
# --------------------------------------------------------------------------- #
class FairValueGap(BaseModel):
    direction: Literal["bullish", "bearish"]
    top: float
    bottom: float
    time: int
    filled: bool = False
    displacement: bool = False  # backed by a high-volume displacement candle


class LiquidityLevel(BaseModel):
    kind: Literal["buy_side", "sell_side"]  # resting liquidity above/below
    price: float
    time: int
    swept: bool = False


class OrderBlock(BaseModel):
    direction: Literal["bullish", "bearish"]
    top: float
    bottom: float
    time: int


class TechnicalSnapshot(BaseModel):
    symbol: str
    timeframe: str
    last_close: float
    rsi: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_hist: Optional[float] = None
    ema_20: Optional[float] = None
    ema_50: Optional[float] = None
    ema_200: Optional[float] = None
    bb_upper: Optional[float] = None
    bb_lower: Optional[float] = None
    bb_squeeze: bool = False
    atr: Optional[float] = None
    trend: Bias = "neutral"
    golden_cross: bool = False
    death_cross: bool = False
    support: list[float] = Field(default_factory=list)
    resistance: list[float] = Field(default_factory=list)
    fair_value_gaps: list[FairValueGap] = Field(default_factory=list)
    liquidity: list[LiquidityLevel] = Field(default_factory=list)
    order_blocks: list[OrderBlock] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# News / catalysts                                                             #
# --------------------------------------------------------------------------- #
class NewsItem(BaseModel):
    title: str
    source: Optional[str] = None
    url: Optional[str] = None
    published: Optional[str] = None
    summary: Optional[str] = None
    category: Optional[str] = None  # earnings | m&a | analyst | macro | politics | general


# --------------------------------------------------------------------------- #
# Agents                                                                       #
# --------------------------------------------------------------------------- #
class AgentVerdict(BaseModel):
    agent: str
    bias: Bias = "neutral"
    confidence: int = 0  # 0-100
    summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)  # cited sources/urls/data


class TradePlan(BaseModel):
    action: Action = "hold"
    entry: Optional[float] = None
    stop: Optional[float] = None
    target: Optional[float] = None
    quantity: Optional[float] = None
    notional_usd: Optional[float] = None
    rationale: str = ""


class Synthesis(BaseModel):
    symbol: str
    bias: Bias = "neutral"
    conviction: int = 0  # 0-100
    price_target_12m: Optional[float] = None
    fair_value: Optional[float] = None
    summary: str = ""
    plan: TradePlan = Field(default_factory=TradePlan)


class AnalysisResult(BaseModel):
    symbol: str
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    quote: Optional[Quote] = None
    fundamentals: Optional[Fundamentals] = None
    technicals: Optional[TechnicalSnapshot] = None
    candles: list[Candle] = Field(default_factory=list)
    news: list[NewsItem] = Field(default_factory=list)
    agents: list[AgentVerdict] = Field(default_factory=list)
    synthesis: Optional[Synthesis] = None
    llm_used: bool = False
    warnings: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Risk + execution                                                             #
# --------------------------------------------------------------------------- #
class RiskCheck(BaseModel):
    approved: bool
    reasons: list[str] = Field(default_factory=list)  # why vetoed / warnings
    adjusted_quantity: Optional[float] = None
    adjusted_notional_usd: Optional[float] = None


class OrderRequest(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    quantity: float
    order_type: Literal["market", "limit"] = "market"
    limit_price: Optional[float] = None
    stop: Optional[float] = None
    target: Optional[float] = None
    notes: str = ""


class OrderResult(BaseModel):
    status: Literal["reviewed", "placed", "rejected", "error", "blocked"]
    review: Optional[dict[str, Any]] = None  # raw review_equity_order output
    order: Optional[dict[str, Any]] = None  # raw place_equity_order output
    risk: Optional[RiskCheck] = None
    message: str = ""


# --------------------------------------------------------------------------- #
# Requests                                                                     #
# --------------------------------------------------------------------------- #
class AnalyzeRequest(BaseModel):
    symbol: Optional[str] = None
    context: Optional[str] = None  # free-text the user pasted
    timeframe: str = "3mo"
    interval: str = "1d"
    deep: bool = True  # run web-search catalyst hunting


# --------------------------------------------------------------------------- #
# Portfolio analytics (live P&L)                                               #
# --------------------------------------------------------------------------- #
class PositionPnL(BaseModel):
    symbol: str
    quantity: float
    avg_cost: float
    last_price: Optional[float] = None
    market_value: Optional[float] = None
    cost_basis: float = 0.0
    unrealized_pl: Optional[float] = None
    unrealized_pl_pct: Optional[float] = None
    day_change_pct: Optional[float] = None
    weight_pct: Optional[float] = None


class PortfolioSummary(BaseModel):
    total_value: Optional[float] = None
    cash: Optional[float] = None
    buying_power: Optional[float] = None
    total_cost_basis: float = 0.0
    total_market_value: float = 0.0
    total_unrealized_pl: float = 0.0
    total_unrealized_pl_pct: Optional[float] = None
    positions: list[PositionPnL] = Field(default_factory=list)
    agentic_value: Optional[float] = None
    agentic_funded: bool = False


# --------------------------------------------------------------------------- #
# Advisor                                                                      #
# --------------------------------------------------------------------------- #
class Idea(BaseModel):
    symbol: str
    action: Action = "hold"
    thesis: str = ""
    confidence: int = 0
    held: bool = False


class UpcomingEvent(BaseModel):
    symbol: Optional[str] = None
    label: str = ""  # Earnings / Fed / catalyst
    date: Optional[str] = None
    note: Optional[str] = None


class Consideration(BaseModel):
    text: str
    severity: Literal["info", "watch", "risk"] = "info"


class AdvisorResult(BaseModel):
    query: str = ""
    intent: str = "general"
    answer: str = ""
    focus_symbol: Optional[str] = None
    ideas: list[Idea] = Field(default_factory=list)
    upcoming: list[UpcomingEvent] = Field(default_factory=list)
    considerations: list[Consideration] = Field(default_factory=list)
    portfolio: Optional[PortfolioSummary] = None
    analysis: Optional[AnalysisResult] = None
    llm_used: bool = False
    warnings: list[str] = Field(default_factory=list)


class AdvisorRequest(BaseModel):
    prompt: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: str = "6mo"
