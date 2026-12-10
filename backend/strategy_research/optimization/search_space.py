"""
Curated Parameter Search Space Definitions, Validation & Deterministic Grid/Random Generation
strictly mapped to real attributes on PS-02 `StrategyConfig`.
"""

import itertools
from typing import Any, Dict, List, Optional, Tuple

from backend.strategy.strategy_config import StrategyConfig
from backend.strategy_research.utils.hashing import canonical_hash, deterministic_rng

DEFAULT_SEARCH_SPACES: Dict[str, Dict[str, List[Any]]] = {
    "trend_following": {
        "trend_min_conditions_met": [3, 4, 5],
        "trend_rsi_min": [45.0, 48.0, 52.0],
        "trend_stop_atr_mult": [1.25, 1.5, 2.0],
        "trend_target_rr": [1.8, 2.0, 2.5],
    },
    "momentum": {
        "mom_rsi_min": [50.0, 52.0, 55.0],
        "mom_min_roc10": [1.0, 1.5, 2.5],
        "mom_min_rvol": [1.0, 1.1, 1.3],
        "mom_stop_atr_mult": [1.25, 1.5, 2.0],
        "mom_target_rr": [1.8, 2.0, 2.5],
    },
    "breakout": {
        "breakout_lookback": [15, 20, 30],
        "breakout_min_rvol": [1.1, 1.2, 1.5],
        "breakout_stop_atr_mult": [1.25, 1.5, 2.0],
        "breakout_target_rr": [1.8, 2.2, 2.8],
    },
    "pullback": {
        "pullback_ma_proximity_pct": [2.0, 3.0, 4.0],
        "pullback_rsi_low": [35.0, 38.0, 42.0],
        "pullback_rsi_high": [55.0, 58.0, 62.0],
        "pullback_stop_atr_mult": [1.25, 1.5, 2.0],
        "pullback_target_rr": [1.8, 2.0, 2.5],
    },
    "mean_reversion": {
        "mr_rsi_max": [32.0, 36.0, 40.0],
        "mr_bb_pct_b_max": [0.15, 0.20, 0.30],
        "mr_stop_atr_mult": [1.0, 1.25, 1.5],
        "mr_target_rr": [1.5, 1.8, 2.2],
    },
}


def validate_candidate_params(strategy_id: str, params: Dict[str, Any], base_config: Optional[StrategyConfig] = None) -> Tuple[bool, Optional[str], Optional[StrategyConfig]]:
    """Apply `params` to `StrategyConfig` and validate semantic + Pydantic constraints."""
    base = base_config or StrategyConfig(enabled_strategies=[strategy_id])
    valid_fields = set(StrategyConfig.model_fields.keys())
    unknown = [k for k in params.keys() if k not in valid_fields]
    if unknown:
        return False, f"Unknown StrategyConfig parameter(s): {unknown}", None

    try:
        merged = base.model_dump()
        merged.update(params)
        merged["enabled_strategies"] = [strategy_id]
        cfg = StrategyConfig.model_validate(merged)

        # Cross-field domain sanity rules
        if cfg.trend_rsi_min >= cfg.trend_rsi_max:
            return False, "trend_rsi_min must be < trend_rsi_max", None
        if cfg.mom_rsi_min >= cfg.mom_rsi_max:
            return False, "mom_rsi_min must be < mom_rsi_max", None
        if cfg.pullback_rsi_low >= cfg.pullback_rsi_high:
            return False, "pullback_rsi_low must be < pullback_rsi_high", None

        return True, None, cfg
    except Exception as exc:
        return False, str(exc), None


def generate_candidates(
    strategy_id: str,
    method: str = "random",
    budget: int = 10,
    seed: int = 42,
    custom_space: Optional[Dict[str, List[Any]]] = None,
) -> List[Dict[str, Any]]:
    """Generate deterministic, deduplicated parameter candidate dicts up to `budget`."""
    space = custom_space if custom_space is not None else DEFAULT_SEARCH_SPACES.get(strategy_id, {})
    if not space:
        return [{}]

    keys = sorted(space.keys())
    value_lists = [space[k] for k in keys]
    all_combos: List[Dict[str, Any]] = [
        dict(zip(keys, vals))
        for vals in itertools.product(*value_lists)
    ]

    # Deduplicate canonically
    seen: set = set()
    unique_combos: List[Dict[str, Any]] = []
    for c in all_combos:
        h = canonical_hash(c)
        if h not in seen:
            seen.add(h)
            unique_combos.append(c)

    if method == "random" and len(unique_combos) > budget:
        rng = deterministic_rng(seed)
        sampled = rng.sample(unique_combos, budget)
        return sampled

    return unique_combos[:budget]

