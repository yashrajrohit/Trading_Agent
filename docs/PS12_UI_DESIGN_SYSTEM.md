# PS-12 UI Design System & Research Terminal Aesthetics

## 1. Visual Hierarchy
- **Dark-First Obsidian Palette** (`frontend/src/styles/terminal.css`): `#0B0F17` primary canvas, `#111827` surface cards, `#1E293B` 1px borders, `#F1F5F9` high-contrast primary text, `#94A3B8` secondary labels.
- **Typography**: Inter/system sans-serif for headers paired with `JetBrains Mono` / `Consolas` + `font-variant-numeric: tabular-nums` (`class="num"`, `class="mono"`) across all INR values, BPS costs, dates, Sharpe ratios, and hashes.

## 2. Shared Component Grammar (`frontend/src/components/Common.tsx`)
- `StatusBadge`: Color-coded status semantics separating operational availability (`HEALTHY`/`OK` emerald, `DEGRADED`/`STALE`/`WARN` amber, `ERROR`/`NEGATIVE`/`UNAVAILABLE` crimson) from research posture (`RESEARCH_ONLY`/`SIGNAL_ONLY` violet).
- `MetricCard`: Top KPI tiles displaying label, status pill, tabular value, and context sublabel without hiding negative values.
- `ChartProvenanceBar`: Displays exact chart metadata above performance curves (`Source`, `Span`, `Benchmark`, `Freq`, `Basis`, `Type`, `Costs`).
- `LoadingState`, `ErrorState`, `EmptyState`: Explicit fault boundaries with retry actions rather than blank panes or fake zeros.

