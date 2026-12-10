# PS-06 — Trade Journal & Execution Analytics Engine

## 1. Overview
PS-06 (`backend/trade_journal/`) transforms authoritative PS-02, PS-03, PS-04, and PS-05 records into an auditable, account-isolated, read-only trade-level historical journal and quantitative execution analytics engine.

## 2. Core Principles
1. **PS-03 Remains Accounting Authority**: PS-06 reads `PaperAccount`, `PaperOrder`, `PaperFill`, `PaperPosition`, `PaperTransaction`, `PaperSignalRecord`, and `PaperRiskDecisionRecord` read-only and never modifies source cash, positions, orders, fills, or backtest records.
2. **No Fabricated History or Attribution**: Missing signal or strategy metadata remains `MISSING` / `UNKNOWN` (`None`) and is never guessed from symbol or trade outcome. Zero-trade accounts (`SIGNAL_ONLY`) explicitly report zero executed/completed trades.
3. **Strict Temporal & Statistical Discipline**: Execution slippage is calculated strictly against pre-execution market observations or valid reference prices (zero look-ahead). Open trades are excluded from completed-trade statistics, and small sample sizes trigger explicit reliability warnings.
4. **Read-Only Reconciliation**: Discrepancies between PS-06 projections and PS-03 ledgers are reported with preserved evidence and never auto-repaired.

## 3. CLI Usage (`main.py` & `scripts/run_trade_journal.py`)
```bash
python main.py --task trade-journal-sync --account paper_nifty50_default
python main.py --task trade-journal-status --account paper_nifty50_default
python main.py --task trade-journal-list --account paper_nifty50_default [--symbol RELIANCE.NS] [--strategy breakout] [--trade-status CLOSED]
python main.py --task trade-journal-open --account paper_nifty50_default
python main.py --task trade-journal-closed --account paper_nifty50_default
python main.py --task trade-journal-detail --account paper_nifty50_default --trade-id TRD_... [--note "Review note"]
python main.py --task trade-journal-performance --account paper_nifty50_default
python main.py --task trade-journal-execution --account paper_nifty50_default
python main.py --task trade-journal-strategy --account paper_nifty50_default [--strategy breakout]
python main.py --task trade-journal-quality --account paper_nifty50_default
python main.py --task trade-journal-reconcile --account paper_nifty50_default
python main.py --task trade-journal-report --account paper_nifty50_default --output-format markdown
python scripts/run_trade_journal.py --account paper_nifty50_default --export
```

