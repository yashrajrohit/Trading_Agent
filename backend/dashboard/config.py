"""
Validated Configuration & Hard Safety Controls for PS-12 Dashboard.
Enforces strict RESEARCH_ONLY mode, localhost-only binding, CORS whitelist & cache TTLs.
"""

import os
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class CachePolicyConfig(BaseModel):
    system_health_ttl_sec: int = 10
    market_data_ttl_sec: int = 30
    paper_trading_ttl_sec: int = 15
    research_ttl_sec: int = 60
    reports_index_ttl_sec: int = 30
    max_entries: int = 128


class DashboardConfig(BaseModel):
    dashboard_version: str = "1.0.0"
    platform_name: str = "QuantBench NSE Research Terminal"
    operating_mode: Literal["RESEARCH_ONLY"] = "RESEARCH_ONLY"

    # Hard Safety Controls (Permanently Disabled in PS-12)
    allow_real_money: Literal[False] = False
    allow_broker_execution: Literal[False] = False
    allow_paper_execution: Literal[False] = False
    enable_production_suppression: Literal[False] = False

    # Network & Security Controls
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origins: List[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ]
    )
    api_token: Optional[str] = None
    api_token_env_var: str = "DASHBOARD_API_TOKEN"
    expose_stack_traces: bool = False
    stale_market_data_days_threshold: int = 10

    cache: CachePolicyConfig = Field(default_factory=CachePolicyConfig)

    def configured_token(self) -> Optional[str]:
        if self.api_token and self.api_token.strip():
            return self.api_token.strip()
        val = os.getenv(self.api_token_env_var, "").strip()
        return val or None

    def safety_flags(self) -> Dict[str, bool]:
        return {
            "research_only": True,
            "allow_real_money": self.allow_real_money,
            "allow_broker_execution": self.allow_broker_execution,
            "allow_paper_execution": self.allow_paper_execution,
            "enable_production_suppression": self.enable_production_suppression,
        }

