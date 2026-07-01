"""Central configuration loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root = two levels up from this file (backend/app/config.py -> repo root)
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ENV_FILE), extra="ignore")

    # LLM
    llm_provider: str = "auto"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    openai_model: str = "gpt-4o"

    # Alpaca market data (data only — execution stays on Robinhood)
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""
    alpaca_data_feed: str = "iex"

    # Robinhood / execution
    robinhood_mcp_url: str = "https://agent.robinhood.com/mcp/trading"
    enable_live_trading: bool = False
    require_manual_approval: bool = True

    # Risk Guard
    risk_max_position_usd: float = 1000.0
    risk_max_position_pct: float = 20.0
    risk_max_daily_drawdown_pct: float = 5.0
    risk_min_avg_dollar_volume: float = 2_000_000.0
    risk_require_stop: bool = True

    # Server
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_origin: str = "http://localhost:5173"

    @property
    def resolved_provider(self) -> str:
        """Resolve 'auto' to a concrete provider based on which keys exist."""
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.anthropic_api_key:
            return "anthropic"
        if self.openai_api_key:
            return "openai"
        return "none"

    @property
    def llm_enabled(self) -> bool:
        return self.resolved_provider in ("anthropic", "openai")


@lru_cache
def get_settings() -> Settings:
    return Settings()
