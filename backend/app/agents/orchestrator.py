"""Top-level analysis pipeline: data -> specialists -> synthesis."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from ..models import AnalysisResult
from ..services import indicators, market_data, news as news_svc
from . import analysts, portfolio_manager


def analyze(symbol: str, timeframe: str = "3mo", interval: str = "1d",
            deep: bool = True) -> AnalysisResult:
    symbol = symbol.upper().strip().lstrip("$")
    warnings: list[str] = []

    df = market_data.get_history(symbol, period=timeframe, interval=interval)
    if df.empty:
        return AnalysisResult(symbol=symbol,
                              warnings=[f"No market data for '{symbol}'. Check the ticker."])

    # Fetch independent data concurrently
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_fund = pool.submit(market_data.get_fundamentals, symbol, df)
        f_quote = pool.submit(market_data.get_quote, symbol, df)
        f_macro = pool.submit(news_svc.get_macro_context) if deep else None
        fundamentals = f_fund.result()
        quote = f_quote.result()
        company = fundamentals.name
        f_news = pool.submit(news_svc.get_news, symbol, company, deep)
        news_items = f_news.result()
        macro_headlines = f_macro.result() if f_macro else []

    tech = indicators.build_snapshot(symbol, df, timeframe)
    candles = market_data.history_to_candles(df)
    last_price = tech.last_close

    # Specialist agents
    verdicts = [
        analysts.technical_agent(tech),
        analysts.fundamental_agent(fundamentals, last_price),
        analysts.news_agent(symbol, news_items),
        analysts.macro_agent(symbol, macro_headlines),
        analysts.sentiment_agent(quote, news_items),
    ]

    synthesis = portfolio_manager.synthesize(symbol, verdicts, tech, fundamentals, last_price)

    from ..services import llm
    return AnalysisResult(
        symbol=symbol,
        quote=quote,
        fundamentals=fundamentals,
        technicals=tech,
        candles=candles,
        news=news_items,
        agents=verdicts,
        synthesis=synthesis,
        llm_used=llm.is_enabled(),
        warnings=warnings,
    )
