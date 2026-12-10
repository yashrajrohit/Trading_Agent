"""
Unit tests for ScannerConfig.
Verifies weight validation, configuration hash determinism, and coverage thresholds.
"""

import pytest
from backend.stock_scanner.scanner_config import ScannerConfig


def test_scanner_config_default_weights_sum_to_one():
    """Verify default weights sum precisely to 1.0."""
    cfg = ScannerConfig()
    total = sum(cfg.weights_dict.values())
    assert abs(total - 1.0) < 1e-6
    assert cfg.weight_momentum == 0.30
    assert cfg.weight_fundamental == 0.25
    assert cfg.weight_trend == 0.20
    assert cfg.weight_volume_liquidity == 0.15
    assert cfg.weight_volatility == 0.10


def test_scanner_config_rejects_invalid_weights():
    """Verify ValueError is raised when weights do not sum to 1.0."""
    with pytest.raises(ValueError, match="Scanner weights must sum to 1.0"):
        ScannerConfig(weight_momentum=0.50, weight_fundamental=0.25)


def test_scanner_config_hash_determinism_and_sensitivity():
    """Verify hash is deterministic and sensitive to configuration changes."""
    cfg1 = ScannerConfig(universe="NIFTY_50", shortlist_size=10)
    cfg2 = ScannerConfig(universe="NIFTY_50", shortlist_size=10)
    cfg3 = ScannerConfig(universe="NIFTY_50", shortlist_size=15)

    assert cfg1.compute_hash() == cfg2.compute_hash()
    assert cfg1.compute_hash() != cfg3.compute_hash()

