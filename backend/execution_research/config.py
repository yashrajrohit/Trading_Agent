"""
Validated Configuration Models for PS-10 Execution Quality & Market Microstructure Research Engine.
Strictly keeps L1/L2 order-book, tick, and true intraday VWAP/TWAP modes disabled until real intraday feeds exist.
"""

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from backend.backtesting.backtest_config import SlippageConfig, TransactionCostConfig
from backend.execution_research.enums import ExecutionPolicyType, ImpactModelType
from backend.execution_research.hashing import canonical_hash

PS10_ENGINE_VERSION = "1.0.0"


class LiquiditySettings(BaseModel):
    adv_lookback_sessions: int = Field(default=20, ge=5, le=120)
    high_liquidity_adv_inr: float = Field(default=500_000_000.0, gt=0.0)      # >= ₹50 Cr/day
    moderate_liquidity_adv_inr: float = Field(default=100_000_000.0, gt=0.0) # >= ₹10 Cr/day
    low_liquidity_adv_inr: float = Field(default=20_000_000.0, gt=0.0)       # >= ₹2 Cr/day
    participation_scenarios_pct: List[float] = Field(default_factory=lambda: [1.0, 2.0, 5.0, 10.0, 15.0])
    default_safe_participation_pct: float = Field(default=5.0, gt=0.0, le=50.0)


class MarketImpactSettings(BaseModel):
    model_version: str = "ps10_impact_v1.0"
    default_model: ImpactModelType = ImpactModelType.SQUARE_ROOT
    fixed_bps: float = Field(default=10.0, ge=0.0)
    linear_coeff: float = Field(default=0.10, ge=0.0)     # impact_rate = coeff * participation
    sqrt_y_coeff: float = Field(default=0.35, ge=0.0)     # impact = Y * sigma_daily * sqrt(Q / ADV)
    volatility_lookback_sessions: int = Field(default=20, ge=5, le=120)
    min_calibration_samples: int = Field(default=30, ge=10)


class ExecutionSimulatorSettings(BaseModel):
    simulator_version: str = "ps10_sim_v1.0"
    random_seed: int = Field(default=42, ge=0)
    default_participation_cap_pct: float = Field(default=5.0, gt=0.0, le=50.0)
    allow_partial_fills: bool = True
    unavailable_volume_behavior: Literal["HOLD_ZERO_FILL", "CONSERVATIVE_MICRO_CAP"] = "HOLD_ZERO_FILL"
    # Intraday / L1 / L2 capabilities strictly gated off by default until intraday provider exists
    enable_intraday_microstructure: bool = False
    enable_true_vwap_twap: bool = False


class ExecutionPolicyConfig(BaseModel):
    policy_id: str
    policy_name: str
    policy_type: ExecutionPolicyType
    policy_version: str = "ps10_epol_v1.0"
    slippage_bps: float = Field(default=5.0, ge=0.0, le=500.0)
    cost_multiplier: float = Field(default=1.0, ge=0.0, le=10.0)
    max_participation_pct: float = Field(default=5.0, gt=0.0, le=100.0)
    allow_partial_fills: bool = True
    volatility_slippage_multiplier: float = Field(default=1.0, ge=0.5, le=10.0)
    min_adv_value_inr: float = Field(default=0.0, ge=0.0)
    max_expected_cost_bps: Optional[float] = Field(default=None, gt=0.0)
    description: str = ""

    def compute_hash(self) -> str:
        return canonical_hash(self, length=16)


class ExecutionResearchConfig(BaseModel):
    """Master configuration for PS-10 Execution Quality & Market Microstructure Research."""

    engine_version: str = PS10_ENGINE_VERSION
    universe: str = "NIFTY_50"
    benchmark_symbol: str = "^NSEI"
    operating_mode: Literal["RESEARCH_ONLY"] = "RESEARCH_ONLY"

    # Hard Safety Controls (Disabled permanently in PS-10)
    allow_real_money: Literal[False] = False
    allow_broker_execution: Literal[False] = False
    allow_paper_execution: Literal[False] = False
    enable_production_suppression: Literal[False] = False

    cost_schedule_effective_date: str = "2024-10-01"
    transaction_cost: TransactionCostConfig = Field(default_factory=TransactionCostConfig)
    slippage: SlippageConfig = Field(default_factory=SlippageConfig)
    liquidity: LiquiditySettings = Field(default_factory=LiquiditySettings)
    market_impact: MarketImpactSettings = Field(default_factory=MarketImpactSettings)
    simulator: ExecutionSimulatorSettings = Field(default_factory=ExecutionSimulatorSettings)

    def compute_hash(self) -> str:
        return canonical_hash(self, length=16)

