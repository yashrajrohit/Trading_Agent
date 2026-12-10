import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import App from "../App";
import { EmptyState, ErrorState } from "../components/Common";
import { EducationalTerm } from "../components/FintechComponents";

const mockOverviewPayload = {
  request_id: "REQ_MOCK_001",
  operating_mode: "RESEARCH_ONLY",
  platform_name: "QuantBench NSE Research Terminal",
  safety_flags: { research_only: true, allow_real_money: false },
  generated_at_utc: "2026-11-12T00:00:00Z",
  cache_meta: { cache_hit: false },
  data: {
    market_session_status: "CLOSED",
    current_ist_time: "2026-11-12T04:15:00+05:30",
    last_market_data_date: "2026-11-06",
    overall_health: "DEGRADED",
    key_findings_warnings: [
      "RESEARCH_ONLY: No real-money execution active.",
      "PS-11 Adaptive Allocation verdict is INSUFFICIENT_EVIDENCE.",
    ],
    cards: [
      { key: "nifty50", label: "NIFTY 50 Index (^NSEI)", value: "25,030.35", sublabel: "2026-11-06 | BULLISH", status: "INFO" },
      { key: "latest_backtest", label: "Latest Backtest", value: "-8.72%", sublabel: "combined (2026)", status: "NEGATIVE" },
      { key: "ps11_verdict", label: "PS-11 Adaptive Verdict", value: "INSUFFICIENT_EVIDENCE", sublabel: "Adaptive -4.84% vs EW -5.07%", status: "WARN" },
    ],
    performance_chart_meta: {
      source_experiment_id: "BT_TEST_01",
      date_range: "2026-01-01..2026-10-31",
      benchmark: "^NSEI",
      data_frequency: "1D_EOD",
      return_basis: "NET_AFTER_COSTS",
      evaluation_type: "SIMULATED_HISTORICAL_BACKTEST",
      cost_assumptions: "NSE_CASH_DELIVERY_2025_EST",
    },
    equity_comparison_series: [{ date: "2026-01-02", equity: 995000 }],
    strategies_summary: [
      {
        strategy_id: "momentum",
        total_trades: 30,
        gross_return_pct: -2.1,
        net_return_pct: -2.8,
        sharpe_ratio: -0.75,
        max_drawdown_pct: 4.5,
        expectancy_inr: -450,
        cost_sensitive: true,
        last_span: "2026-01-01..2026-10-31",
      },
    ],
    subsystems_health: [
      {
        subsystem: "strategy_intelligence",
        display_name: "PS-11 Strategy Intelligence",
        status: "RESEARCH_ONLY",
        research_verdict: "INSUFFICIENT_EVIDENCE",
        records_count: 4,
        diagnostic_message: "Latest verdict=INSUFFICIENT_EVIDENCE.",
      },
    ],
  },
};

const mockPaperAccountPayload = {
  ...mockOverviewPayload,
  data: {
    exists: true,
    account: {
      account_id: "PAPER_ACC_01",
      account_name: "Autonomous Research Account",
      cash_balance: 1000000.0,
      available_cash: 896202.75,
      total_equity: 999162.75,
      unrealized_pnl: -51.48,
      realized_pnl: 0.0,
      positions_count: 0,
      open_orders_count: 0,
      positions: [],
      open_orders: [],
      portfolio: {
        portfolio_id: "PORT_01",
        account_id: "PAPER_ACC_01",
        cash_balance: 896202.75,
        total_equity: 999162.75,
        unrealized_pnl: -51.48,
        realized_pnl: 0.0,
        positions_count: 0,
        open_orders_count: 0,
        holdings: [],
        orders: [],
        last_updated: "2026-11-12T00:00:00Z",
      },
      last_updated: "2026-11-12T00:00:00Z",
    },
    journal: {
      entries_count: 0,
      entries: [],
    },
  },
};

const mockWatchlistPayload = {
  ...mockOverviewPayload,
  data: {
    watchlist_available: true,
    watchlist_id: "WL_20261110_TEST",
    trading_date: "2026-11-10",
    market_regime: "BULLISH",
    rejected_count: 40,
    selected_candidates: [
      {
        symbol: "ICICIBANK.NS",
        company_name: "ICICI Bank Ltd.",
        score: 93.8,
        scanner_score: 84.0,
        eligibility_status: "ELIGIBLE",
        market_metrics: { close: 1571.2 },
        indicator_snapshot: { rsi_14: 79.6, macd: 31.3, relative_volume: 2.95 },
        trend_metrics: { trend_classification: "STRONG_BULLISH" },
        setup: { setup_type: "BREAKOUT", observed_facts: ["Relative volume expanding at 2.95x"] },
        explanation: { summary: "ICICIBANK.NS demonstrates high quantitative conviction (Score: 84.0/100)." },
      },
      {
        symbol: "TCS.NS",
        company_name: "Tata Consultancy Services Ltd.",
        score: 82.5,
        scanner_score: 78.0,
        eligibility_status: "ELIGIBLE",
        market_metrics: { close: 4120.0 },
        indicator_snapshot: { rsi_14: 65.2, macd: 18.4, relative_volume: 1.8 },
        trend_metrics: { trend_classification: "BULLISH" },
        setup: { setup_type: "PULLBACK", observed_facts: ["20-day SMA support holding"] },
        explanation: { summary: "TCS.NS testing pullback support with steady volume." },
      },
    ],
    rankings: [],
  },
};

const mockPaperAccountWithHoldingsPayload = {
  ...mockOverviewPayload,
  data: {
    exists: true,
    account: {
      account_id: "PACC_TEST_01",
      account_name: "paper_hackathon_demo",
      total_equity: 999162.75,
      available_cash: 896202.75,
      initial_capital: 1000000.0,
      unrealized_pnl: -51.48,
      realized_pnl: 0.0,
      positions_count: 1,
      open_orders_count: 1,
      positions: [
        {
          symbol: "RELIANCE.NS",
          quantity: 78,
          average_entry_price: 1320.66,
          unrealized_pnl: -51.48,
        },
      ],
      open_orders: [
        {
          order_id: "PORD_TEST_STOP_01",
          symbol: "RELIANCE.NS",
          side: "SELL",
          order_type: "STOP_MARKET",
          quantity: 78,
          trigger_price: 1256.35,
          status: "ACCEPTED",
        },
      ],
    },
    journal: {
      entries_count: 1,
      entries: [
        {
          entry_id: "JRN_01",
          symbol: "RELIANCE.NS",
          action: "PAPER_BUY",
          reason: "Trend following breakout",
        },
      ],
    },
  },
};

const mockAgentStatusPayload = {
  ...mockOverviewPayload,
  data: {
    gemini: {
      status: "READY",
      configured: true,
      enabled: true,
      model: "gemini-2.5-flash",
      transport: "REST_HTTPX",
      validated_live: true,
      fallback_mode_active: false,
      message: "Ready",
      checked_at_utc: "2026-11-12T00:00:00Z",
    },
    safety: { paper_trading_only: true, allow_real_money: false },
    active_sessions_count: 0,
  },
};

describe("QuantBench Consumer Fintech Frontend UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.scrollTo = vi.fn();
  });

  const setupGlobalFetch = (customPaperAccountPayload: any = mockPaperAccountPayload) => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any) => {
      const url = String(input);
      if (url.includes("/agent/paper-account")) {
        return { ok: true, json: async () => customPaperAccountPayload } as Response;
      }
      if (url.includes("/agent/status")) {
        return { ok: true, json: async () => mockAgentStatusPayload } as Response;
      }
      if (url.includes("/agent/sessions")) {
        return { ok: true, json: async () => ({ ...mockOverviewPayload, data: { total: 0, sessions: [] } }) } as Response;
      }
      if (url.includes("/watchlist")) {
        return { ok: true, json: async () => mockWatchlistPayload } as Response;
      }
      return { ok: true, json: async () => mockOverviewPayload } as Response;
    });
  };

  it("renders consumer topbar with safety badge and default Home page", async () => {
    setupGlobalFetch();
    render(<App />);

    // Brand and safety badges
    expect(screen.getByText("QuantBench")).toBeInTheDocument();
    expect(screen.getByText("RESEARCH_ONLY")).toBeInTheDocument();
    expect(screen.getByText("NO EXECUTION")).toBeInTheDocument();

    // Home page elements
    await waitFor(() => {
      expect(screen.getByText("Welcome to QuantBench")).toBeInTheDocument();
      expect(screen.getAllByText(/Simulated/i).length).toBeGreaterThan(0);
      expect(screen.getAllByText(/NIFTY 50/i).length).toBeGreaterThan(0);
    });
  });

  it("navigates across all primary consumer routes: AI Assistant, Portfolio, Activity, and Settings", async () => {
    setupGlobalFetch();
    render(<App />);

    // 1. AI Assistant
    fireEvent.click(screen.getAllByText("AI Assistant")[0]);
    await waitFor(() => {
      expect(screen.getByText(/QuantBench AI Assistant/i)).toBeInTheDocument();
      expect(screen.getByPlaceholderText(/Ask a question/i)).toBeInTheDocument();
    });

    // 2. Portfolio
    fireEvent.click(screen.getAllByText("Portfolio")[0]);
    await waitFor(() => {
      expect(screen.getAllByText(/Simulated Portfolio/i).length).toBeGreaterThan(0);
      expect(screen.getByText(/Current Holdings/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Available Cash/i).length).toBeGreaterThan(0);
    });

    // 3. Activity
    fireEvent.click(screen.getAllByText("Activity")[0]);
    await waitFor(() => {
      expect(screen.getByText(/Activity & Decision History/i)).toBeInTheDocument();
      expect(screen.getByText(/All Activity/i)).toBeInTheDocument();
    });

    // 4. Settings
    fireEvent.click(screen.getAllByText("Settings")[0]);
    await waitFor(() => {
      expect(screen.getByText(/Platform Settings & Safety Controls/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Emergency Kill Switch/i).length).toBeGreaterThan(0);
      expect(screen.getByText(/Deterministic Risk Guardrails/i)).toBeInTheDocument();
      expect(screen.getByText(/Non-Bypassable/i)).toBeInTheDocument();
    });
  });

  it("navigates to Advanced Research and displays quantitative research tabs", async () => {
    setupGlobalFetch();
    render(<App />);

    fireEvent.click(screen.getAllByText("Advanced Research")[0]);
    await waitFor(() => {
      expect(screen.getAllByText(/Advanced Quantitative Research/i).length).toBeGreaterThan(0);
      expect(screen.getAllByText(/Strategy Research/i).length).toBeGreaterThan(0);
      expect(screen.getAllByText(/Backtests Archive/i).length).toBeGreaterThan(0);
      expect(screen.getAllByText(/Strategy Intelligence/i).length).toBeGreaterThan(0);
    });

    // Switch tab to Strategy Intelligence (PS-11)
    fireEvent.click(screen.getAllByText(/Strategy Intelligence/i)[0]);
    await waitFor(() => {
      expect(screen.getAllByText(/INSUFFICIENT_EVIDENCE/i).length).toBeGreaterThan(0);
    });
  });

  it("renders educational tooltips with plain-language definitions", () => {
    render(
      <EducationalTerm term="Protective Stop">
        <span>Stop-Loss</span>
      </EducationalTerm>
    );
    expect(screen.getByText("Stop-Loss")).toBeInTheDocument();
    expect(screen.getByTitle(/Protective Stop:/i)).toBeInTheDocument();
  });

  it("renders graceful error and empty states", () => {
    const retry = vi.fn();
    render(<ErrorState message="500: DB Offline" onRetry={retry} />);
    expect(screen.getByText(/500: DB Offline/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Retry"));
    expect(retry).toHaveBeenCalledTimes(1);

    render(<EmptyState title="Empty Dataset" detail="Zero rows recorded." />);
    expect(screen.getByText("Empty Dataset")).toBeInTheDocument();
  });

  it("renders Your Holdings, Market Watchlist, AI Insights, and 4 Risk Indicators on HomePage", async () => {
    setupGlobalFetch(mockPaperAccountWithHoldingsPayload);
    render(<App />);

    await waitFor(() => {
      // 1. Holdings Section
      expect(screen.getByText("Your Holdings")).toBeInTheDocument();
      expect(screen.getAllByText("RELIANCE.NS").length).toBeGreaterThan(0);
      expect(screen.getAllByText("Reliance Industries Ltd.").length).toBeGreaterThan(0);
      expect(screen.getByText("78 shares")).toBeInTheDocument();
      expect(screen.getByText(/SELL STOP @ ₹1,256.35/i)).toBeInTheDocument();

      // 2. Market Watchlist Section
      expect(screen.getByText("Market Watchlist")).toBeInTheDocument();
      expect(screen.getAllByText("ICICIBANK.NS").length).toBeGreaterThan(0);
      expect(screen.getByText("ICICI Bank Ltd.")).toBeInTheDocument();
      expect(screen.getAllByText("WATCHLIST_ONLY").length).toBeGreaterThan(0);

      // 3. AI Research Insights Section
      expect(screen.getByText("AI Quantitative Research Insights")).toBeInTheDocument();
      expect(screen.getByText(/Screening Rejections/i)).toBeInTheDocument();
      expect(screen.getByText(/Watchlist vs Approved Order Distinction/i)).toBeInTheDocument();

      // 4. Risk Protection Architecture (4 clear indicators)
      expect(screen.getByText("Risk Protection Architecture")).toBeInTheDocument();
      expect(screen.getByText("OPERATIONAL")).toBeInTheDocument();
      expect(screen.getByText("ENABLED (3.0%)")).toBeInTheDocument();
      expect(screen.getByText("NOT ENGAGED")).toBeInTheDocument();
      expect(screen.getByText("ALLOWED (MockBroker)")).toBeInTheDocument();
    });
  });

  it("filters market watchlist candidates using filter pills", async () => {
    setupGlobalFetch(mockPaperAccountWithHoldingsPayload);
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Market Watchlist")).toBeInTheDocument();
      expect(screen.getAllByText("ICICIBANK.NS").length).toBeGreaterThan(0);
      expect(screen.getAllByText("TCS.NS").length).toBeGreaterThan(0);
    });

    // Click Bullish filter
    fireEvent.click(screen.getByText("Bullish"));
    await waitFor(() => {
      expect(screen.getAllByText("ICICIBANK.NS").length).toBeGreaterThan(0);
    });

    // Reset filter
    fireEvent.click(screen.getByText("All Candidates"));
    await waitFor(() => {
      expect(screen.getAllByText("ICICIBANK.NS").length).toBeGreaterThan(0);
      expect(screen.getAllByText("TCS.NS").length).toBeGreaterThan(0);
    });
  });

  it("renders empty state in Your Holdings when account has 0 open positions", async () => {
    setupGlobalFetch(mockPaperAccountPayload);
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Your Holdings")).toBeInTheDocument();
      expect(screen.getByText("No Open Holdings")).toBeInTheDocument();
      expect(screen.getByText(/Find Opportunities with AI/i)).toBeInTheDocument();
    });
  });
});
