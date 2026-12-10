"""
Immutable Strategy Research Version Registry Service for PS-07.
Wraps PS-02 StrategyRegistry and StrategyConfig/RiskConfig/ExecutionConfig hashing
so every experiment references an immutable, versioned strategy artifact.
"""

from typing import Any, Dict, List, Optional

from backend.backtesting.backtest_config import ExecutionConfig, SlippageConfig, TransactionCostConfig
from backend.indicators.indicator_config import IndicatorConfig
from backend.risk.risk_config import RiskConfig
from backend.strategy.registry import StrategyRegistry, create_default_registry
from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.repositories.research_repository import ResearchRepository
from backend.strategy_research.schemas import StrategyResearchVersion
from backend.strategy_research.utils.hashing import canonical_hash, detect_git_commit_short
from backend.utils.helpers import get_current_ist_time


class StrategyResearchRegistryService:
    """Registers, retrieves, validates, and compares immutable strategy versions."""

    def __init__(
        self,
        repository: Optional[ResearchRepository] = None,
        plugin_registry: Optional[StrategyRegistry] = None,
    ):
        self.repository = repository or ResearchRepository()
        self.plugin_registry = plugin_registry or create_default_registry()

    def register_version(
        self,
        strategy_id: str,
        strategy_config: Optional[StrategyConfig] = None,
        risk_profile: str = "BALANCED",
        universe: str = "NIFTY_50",
        benchmark: str = "^NSEI",
        execution_config: Optional[ExecutionConfig] = None,
        transaction_cost_config: Optional[TransactionCostConfig] = None,
        slippage_config: Optional[SlippageConfig] = None,
        notes: Optional[str] = None,
    ) -> StrategyResearchVersion:
        sid = strategy_id.strip().lower()
        plugin = self.plugin_registry.get(sid)
        if plugin is None:
            raise ValueError(f"Strategy '{strategy_id}' is not registered in PS-02 StrategyRegistry.")

        s_cfg = (strategy_config or StrategyConfig(enabled_strategies=[sid])).model_copy(
            deep=True,
            update={"enabled_strategies": [sid]},
        )
        # Re-validate via model_validate cleanly
        StrategyConfig.model_validate(s_cfg.model_dump())

        r_cfg = RiskConfig.from_profile(risk_profile)
        e_cfg = execution_config or ExecutionConfig()
        t_cfg = transaction_cost_config or TransactionCostConfig()
        sl_cfg = slippage_config or SlippageConfig()
        i_cfg = IndicatorConfig()

        s_hash = s_cfg.compute_hash()
        r_hash = r_cfg.compute_hash()
        e_hash = canonical_hash({"exec": e_cfg.model_dump(), "cost": t_cfg.model_dump(), "slip": sl_cfg.model_dump()})
        i_hash = canonical_hash(i_cfg.model_dump())
        code_ver = detect_git_commit_short()

        full_ver_payload = {
            "strategy_id": sid,
            "impl_version": plugin.version,
            "strategy_config_hash": s_hash,
            "risk_config_hash": r_hash,
            "execution_config_hash": e_hash,
            "indicator_config_hash": i_hash,
            "code_version": code_ver,
        }
        ver_id = f"SVER_{sid[:8].upper()}_{canonical_hash(full_ver_payload, 10).upper()}"

        ver = StrategyResearchVersion(
            version_id=ver_id,
            strategy_id=sid,
            strategy_name=plugin.strategy_name,
            implementation_version=plugin.version,
            config_version=s_cfg.config_version,
            config_hash=s_hash,
            code_version=code_ver,
            indicator_config_hash=i_hash,
            risk_config_hash=r_hash,
            execution_config_hash=e_hash,
            universe=universe,
            benchmark=benchmark,
            parameters=s_cfg.model_dump(mode="json"),
            required_indicators=list(plugin.required_indicators),
            supported_regimes=[r.value for r in plugin.supported_regimes],
            full_config={
                "strategy_config": s_cfg.model_dump(mode="json"),
                "risk_profile": risk_profile,
                "required_indicators": list(plugin.required_indicators),
                "supported_regimes": [r.value for r in plugin.supported_regimes],
            },
            notes=notes,
            created_at=get_current_ist_time().isoformat(),
        )
        saved, _ = self.repository.save_strategy_version(ver)
        return saved

    def get_version(self, version_id: str) -> Optional[StrategyResearchVersion]:
        return self.repository.get_strategy_version(version_id)

    def list_versions(self, strategy_id: Optional[str] = None) -> List[StrategyResearchVersion]:
        return self.repository.list_strategy_versions(strategy_id=strategy_id)

    @staticmethod
    def compare_versions(v1: StrategyResearchVersion, v2: StrategyResearchVersion) -> Dict[str, Any]:
        diffs: Dict[str, Dict[str, Any]] = {}
        keys = sorted(set(v1.parameters.keys()) | set(v2.parameters.keys()))
        for k in keys:
            val1, val2 = v1.parameters.get(k), v2.parameters.get(k)
            if val1 != val2:
                diffs[k] = {"v1": val1, "v2": val2}
        return {
            "v1_id": v1.version_id,
            "v2_id": v2.version_id,
            "same_config_hash": v1.config_hash == v2.config_hash,
            "same_implementation_version": v1.implementation_version == v2.implementation_version,
            "param_diffs": diffs,
        }

