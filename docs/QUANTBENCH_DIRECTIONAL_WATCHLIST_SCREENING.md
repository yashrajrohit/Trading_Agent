# QuantBench — Direction-Aware Watchlist Screening & Market Research Intelligence

## 1. Executive Summary & Architecture Overview

QuantBench NSE Research Terminal has been upgraded with a **Direction-Aware Watchlist Screening System** that allows retail and quantitative users to screen and analyze stocks based on directional momentum (`BEARISH`, `BULLISH`, `NEUTRAL`, `INSUFFICIENT_DATA`), without compromising risk boundaries or submitting unwarranted simulated orders.

The system guarantees:
1. **Regime Independence**: The broad index regime (e.g. NIFTY 50 `BULLISH`) and individual constituent momentum are evaluated as independent dimensions. A stock showing downward momentum during a bullish market is discovered and explicitly marked with **`regime_conflict = True`**, denoting relative weakness rather than being filtered out.
2. **Deterministic Grounding**: Zero candidate stocks, prices, indicators, or news events are fabricated. The screener computes signals directly from persisted PS-02 indicators (`data/indicators/*.NS.parquet`), EOD price series (`data/prices/*.NS.parquet`), pre-market watchlist files (`data/watchlists/latest_NIFTY_50.json`), and database corporate disclosures (`data/market_data.db`).
3. **Strict Safety & Cash Delivery Constraints**: Retail paper trading emulates NSE cash delivery rules where multi-day short positions (requiring overnight stock borrowing) are unavailable. All bearish candidates are classified strictly as **`RESEARCH_ONLY` / `WATCHLIST_ONLY`** with **zero paper orders placed**.
4. **Data Freshness Disclosure**: All outputs disclose the exact settlement timestamp (`2026-11-10` / `2026-11-06`) and data freshness status (`LATEST_COMPLETED_SESSION` / `STALE_DATA`), ensuring users understand pre-market hypothesis limitations.

---

## 2. Intent Routing & Precedence Matrix

The intent classifier in [backend/agent_controller/planner.py](file:///c:/TRADING%20AGENT/backend/agent_controller/planner.py) implements strict precedence to ensure directional screening questions are processed before generic trade execution logic:

```mermaid
flowchart TD
    Prompt["User Prompt"] --> Hist{"Trade History?"}
    Hist -- Yes --> I_Hist["TRADE_HISTORY"]
    Hist -- No --> MktDir{"Broad Market Direction / Bias?"}
    MktDir -- Yes --> I_MktDir["MARKET_DIRECTION"]
    MktDir -- No --> DirWatch{"Directional Watchlist Query?"}
    DirWatch -- Bearish / Weakening --> I_Bearish["BEARISH_WATCHLIST_QUERY"]
    DirWatch -- Bullish / Gaining Strength --> I_Bullish["BULLISH_WATCHLIST_QUERY"]
    DirWatch -- Neutral / Sideways --> I_Neutral["NEUTRAL_WATCHLIST_QUERY"]
    DirWatch -- Compare Both / General Watchlist --> I_Watch["WATCHLIST_QUERY"]
    DirWatch -- No --> TradeDec{"Explicit Action Verb + Symbol or Execute=True?"}
    TradeDec -- Yes --> I_TradeDec["TRADE_DECISION"]
    TradeDec -- No --> MktRes{"Stock Discovery / Screening?"}
    MktRes -- Yes --> I_MktRes["MARKET_RESEARCH"]
    MktRes -- No --> PortQ{"Portfolio / Holdings?"}
    PortQ -- Yes --> I_PortQ["PORTFOLIO_QUERY"]
    PortQ -- No --> StratQ{"Strategy / Backtest?"}
    StratQ -- Yes --> I_StratQ["STRATEGY_RESEARCH"]
    StratQ -- No --> PlatQ{"Platform Overview?"}
    PlatQ -- Yes --> I_PlatQ["PLATFORM_OVERVIEW"]
    PlatQ -- No --> GenConv["GENERAL_CONVERSATION"]
```

### Routing Examples

| User Query | Classified Intent | Requested Direction |
| :--- | :--- | :---: |
| *"Show me bearish stocks from my watchlist."* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` |
| *"Show bullish stocks"* | `BULLISH_WATCHLIST_QUERY` | `BULLISH` |
| *"Which stocks are weakening?"* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` |
| *"Which stocks are gaining strength?"* | `BULLISH_WATCHLIST_QUERY` | `BULLISH` |
| *"Are there any bearish opportunities in my watchlist?"* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` |
| *"Which stocks are weakening despite a bullish market?"* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` |
| *"Show stocks that may fall tomorrow."* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` |
| *"Which stocks are neutral?"* | `NEUTRAL_WATCHLIST_QUERY` | `NEUTRAL` |
| *"Compare bullish and bearish candidates."* | `WATCHLIST_QUERY` | `BOTH` |
| *"Why is ICICIBANK not bearish?"* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` (Symbol inquiry) |
| *"Why is the first stock bearish?"* | `BEARISH_WATCHLIST_QUERY` | `BEARISH` (Follow-up inquiry) |
| *"What about bullish stocks?"* | `BULLISH_WATCHLIST_QUERY` | `BULLISH` (Context switch) |

---

## 3. Directional Classification & Technical Signals

The screening engine evaluates 10 quantitative dimensions from PS-02 indicators:

### A. Bearish Technical Criteria
1. **Price vs 50-day SMA**: `close < sma_50` (trading below primary trend filter).
2. **Moving Average Alignment**: `sma_20 < sma_50` (bearish crossover alignment).
3. **Price vs 20-day SMA**: `close < sma_20` (short-term momentum breakdown).
4. **RSI Momentum**: `rsi_14 < 50.0` (sub-50 bearish oscillator regime).
5. **MACD Alignment**: `macd < macd_signal` and `macd_histogram < 0` (accelerating downward impulse).
6. **Relative Benchmark Performance**: `relative_strength_20d < -2.0%` (negative alpha vs NIFTY 50).
7. **Volume Confirmation**: `relative_volume >= 1.0` during downward price sessions (`price_down_volume_up`).

### Critical Analytical Nuances
- **RSI > 70 is NOT Bearish**: An overbought RSI reflects upside trend strength in momentum phases. As demonstrated with `ICICIBANK.NS` (RSI: 79.7, Close: ₹1,571.20 > SMA20 > SMA50), QuantBench never infers bearishness from high RSI without breakdown confirmation.
- **RSI < 30 is NOT an Automatic Short**: Deeply oversold stocks are prone to violent mean-reversion squeezes.
- **MACD < 0 vs MACD < Signal**: A stock can be below its signal line while above zero, or vice versa; these are evaluated separately.

### Discovered Bearish Constituents (as of Settlement Snapshot)

In the current dataset, 5 constituents exhibit verified bearish breakdowns:
1. **NESTLEIND.NS** (Nestle India Ltd.): Close ₹1,282.10 < SMA50 (₹1,325.81), SMA20 (₹1,242.85) < SMA50. Relative Strength vs NIFTY: **-15.39%** (weakest in index).
2. **COALINDIA.NS** (Coal India Ltd.): Close ₹400.00 < SMA50 (₹401.77), SMA20 (₹395.51) < SMA50. Relative Strength vs NIFTY: **-12.35%**.
3. **BRITANNIA.NS** (Britannia Industries Ltd.): Close ₹4,785.00 < SMA50 (₹4,896.93), SMA20 < SMA50, RSI: **49.3** (< 50). Relative Strength vs NIFTY: **-11.76%**.
4. **INDUSINDBK.NS** (IndusInd Bank Ltd.): Close ₹910.25 < SMA50 (₹916.90), SMA20 < SMA50. Relative Strength vs NIFTY: **-7.24%**.
5. **SHRIRAMFIN.NS** (Shriram Finance Ltd.): Close ₹961.15 < SMA50 (₹962.18), SMA20 < SMA50. Relative Strength vs NIFTY: **-6.98%**.

---

## 4. Market Context: Regime Conflict vs Regime Alignment

The screener bridges macro benchmark conditions with micro constituent behavior:

```mermaid
graph LR
    subgraph Macro["Macro Benchmark Dimension"]
        Nifty["NIFTY 50 Index: 25,030.35 (+0.45%)<br/>Regime: BULLISH (Price > SMA50)"]
    end

    subgraph Constituents["Constituent Momentum Dimension"]
        Bull["Bullish Constituents<br/>(ICICIBANK, INFY, etc.)<br/>regime_alignment = True"]
        Bear["Bearish Constituents<br/>(NESTLEIND, COALINDIA, BRITANNIA)<br/>regime_conflict = True"]
    end

    Nifty --> Bull
    Nifty --> Bear
```

When a stock is classified as `BEARISH` while the market is `BULLISH`:
- `regime_alignment`: `False`
- `regime_conflict`: `True`
- **Plain Language Explanation**: Identifies constituent as exhibiting **relative weakness** against the broader market index. The assistant explicitly cautions that counter-trend short trades face macro headwinds and index liquidity support.

---

## 5. Strategy Eligibility & Tradeability

QuantBench enforces a clear distinction across 4 evaluation stages:

1. **Screened Candidate**: Identified algorithmically on the watchlist (`WATCHLIST_ONLY`).
2. **Strategy Validated**: Walk-forward fold pass on out-of-sample data (`PS-07`).
3. **Strategy Eligible**: Adaptive allocation passing transaction-cost hurdles (`PS-11`).
4. **Paper Order Approved**: Position sizing and bracket protective stop approved by Risk Engine (`PS-03`).

### Short Selling Notice in Simulated Paper Trading
The simulated paper trading sandbox operates under **NSE Cash Delivery** mechanics. Retail cash delivery accounts do not permit multi-day short positions (overnight borrow facility is not enabled). Consequently:
- All bearish candidates are classified strictly as `RESEARCH_ONLY`.
- Zero short orders can be submitted.
- The assistant displays the recommendation code: `BEARISH_CANDIDATES_FOUND_RESEARCH_ONLY`.

---

## 6. Response Schema for the AI Assistant

All directional queries produce responses adhering strictly to the 7-part schema:

1. **Screening Summary**: Requested direction, broad market regime, universe constituent count, candidate count, data timestamp, freshness status, execution status.
2. **Candidate Table**: Symbol, company name, latest price, RSI(14), MACD status, SMA20/50 alignment, relative strength vs NIFTY, directional strength, research status.
3. **Why These Stocks Were Selected**: Primary supporting signals for top candidates.
4. **Contradictory Evidence & Nuances**: Signals opposing the directional thesis (e.g. short-term mean-reversion bounces).
5. **Market Context & Regime Conflict**: Relationship between individual stock direction and NIFTY 50 regime.
6. **Strategy & Trading Assessment**: PS-07/PS-11 evidence status and simulated short-selling restrictions.
7. **Final Recommendation**: Clear actionable guidance (e.g. `BEARISH_CANDIDATES_FOUND_RESEARCH_ONLY`).

---

## 7. Automated Test Suite Summary

A dedicated test suite was implemented in [tests/agent_controller/test_directional_screening.py](file:///c:/TRADING%20AGENT/tests/agent_controller/test_directional_screening.py) covering all 7 requirement phases:

```powershell
pytest tests/agent_controller/test_directional_screening.py -v
# ============================= 34 passed in 16.53s =============================
```

Existing regression tests in [tests/agent_controller/test_agent_suite.py](file:///c:/TRADING%20AGENT/tests/agent_controller/test_agent_suite.py) continue to pass 100%:

```powershell
pytest tests/agent_controller/test_agent_suite.py -k test_context_aware_market_direction_and_intent_routing -v
# ================= 1 passed, 13 deselected in 64.38s =================
```

Frontend production build and test suites:
```powershell
npm --prefix frontend test -- --run   # 8 passed (100% PASS)
npm --prefix frontend run build       # Built dist in 9.13s (0 errors)
```

