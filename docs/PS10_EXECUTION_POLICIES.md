# PS-10 Execution Policies (`POL_A` through `POL_G`)

All seven versioned execution research policies live in [`builtin_execution_policies`](file:///C:/TRADING AGENT/backend/execution_research/policies/policy_registry.py#L12-L87) and sync read-only into `ExecutionPolicyRecord` without altering production PS-03 execution rules.

| Policy ID | Slippage (bps) | Cost Mult | Max Participation (% ADV) | Min ADV Floor (₹/day) | Volatility Slippage Mult | Max Est. Cost Gate (bps) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `POL_A_PS03_BASELINE` | `5.0` | `1.0x` | `5.0%` | `₹0` | `1.0x` | `None` |
| `POL_B_CONSERVATIVE_SLIPPAGE` | `20.0` | `1.0x` | `5.0%` | `₹0` | `1.0x` | `None` |
| `POL_C_PARTICIPATION_CAPPED` | `5.0` | `1.0x` | `2.0%` | `₹0` | `1.0x` | `None` |
| `POL_D_LIQUIDITY_AWARE` | `5.0` | `1.0x` | `5.0%` | `₹200 Cr` (`2.0e9`) | `1.0x` | `None` |
| `POL_E_VOLATILITY_AWARE` | `10.0` | `1.0x` | `5.0%` | `₹0` | `2.0x` | `None` |
| `POL_F_COST_AWARE` | `12.0` | `1.5x` | `5.0%` | `₹0` | `1.0x` | `30.0` |
| `POL_G_COMBINED_EXECUTION` | `15.0` | `1.25x` | `2.5%` | `₹150 Cr` (`1.5e9`) | `1.5x` | `40.0` |

## Versioning & Determinism
Each [`ExecutionPolicyConfig`](file:///C:/TRADING AGENT/backend/execution_research/config.py#L46-L61) computes a 16-character canonical SHA-256 `policy_config_hash`. Any parameter change automatically yields a distinct hash for experiment auditability.

