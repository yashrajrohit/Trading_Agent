import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { AssistantPage } from "../pages/AssistantPage";
import App from "../App";
import { dashboardApi } from "../services/api";

const mockNestleindRunResult = {
  request_id: "REQ_MOCK_NESTLEIND_01",
  session_id: "SESS_TEST_NESTLEIND",
  status: "SUCCESS",
  execution_mode: "DETERMINISTIC_FALLBACK",
  gemini_model: "gemini-2.5-flash",
  decision: {
    intent: "BEARISH_WATCHLIST_QUERY",
    final_action: "DIRECTIONAL_WATCHLIST_SCREENING",
    selected_symbol: "NESTLEIND.NS",
    selected_strategy: "directional_watchlist_screener",
    plain_language_explanation: `### Quantitative Directional Screening: NESTLEIND.NS (Bearish Underperformance Analysis)

- **Market Session / Price**: ₹1,282.10 (as of 2026-11-06)
- **Moving Averages**: Price below SMA-20 (₹1,310.45), SMA-50 (₹1,340.20), and SMA-200 (₹1,385.10)
- **Relative Strength**: -15.39% vs NIFTY 50
- **Momentum & RSI**: RSI(14) = 53.4 (Bearish Divergence)
- **Summary**: Significant relative weakness despite broader market conditions.
- **Safety**: No paper trade executed (RESEARCH ONLY).`,
    safety_notes: ["ZERO_ORDERS_SUBMITTED", "RESEARCH_ONLY"],
    risk_evaluation: {
      overall_risk_acceptable: true,
      passed_circuit_breaker: true,
      max_position_size_pct: 0.05,
    },
    backtest_evidence: null,
  },
  tool_calls: [
    {
      tool_name: "screen_directional_watchlist",
      input_params: { requested_direction: "BEARISH", focus_symbol: "NESTLEIND.NS" },
      success: true,
      output_summary: "Screened 1 bearish candidate",
    },
  ],
};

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
    key_findings_warnings: [],
    cards: [],
    performance_chart_meta: {},
    equity_comparison_series: [],
    strategies_summary: [],
    subsystems_health: [],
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
      last_updated: "2026-11-12T00:00:00Z",
    },
    journal: { entries_count: 0, entries: [] },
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
      fallback_mode_active: true,
      message: "Ready",
      checked_at_utc: "2026-11-12T00:00:00Z",
    },
    safety: { paper_trading_only: true, allow_real_money: false },
    active_sessions_count: 0,
  },
};

describe("Assistant Page E2E Intent Routing & Deduplication", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.scrollTo = vi.fn();
  });

  const setupGlobalFetch = () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input: any) => {
      const url = String(input);
      if (url.includes("/agent/status")) {
        return { ok: true, json: async () => mockAgentStatusPayload } as Response;
      }
      if (url.includes("/agent/paper-account")) {
        return { ok: true, json: async () => mockPaperAccountPayload } as Response;
      }
      if (url.includes("/agent/sessions")) {
        return { ok: true, json: async () => ({ ...mockOverviewPayload, data: { total: 0, sessions: [] } }) } as Response;
      }
      return { ok: true, json: async () => mockOverviewPayload } as Response;
    });
  };

  it("submits prompt exactly once on single button click and renders stock-specific explanation", async () => {
    setupGlobalFetch();
    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun").mockResolvedValue({
      data: { result: mockNestleindRunResult },
    } as any);

    render(<AssistantPage />);

    const input = screen.getByPlaceholderText(/Ask a question/i);
    const form = input.closest("form")!;
    const submitBtn = form.querySelector("button[type='submit']")!;

    fireEvent.change(input, { target: { value: "Why is NESTLEIND bearish?" } });
    fireEvent.click(submitBtn);

    // Verify API called exactly once with request_id
    expect(agentRunSpy).toHaveBeenCalledTimes(1);
    expect(agentRunSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        objective: "Why is NESTLEIND bearish?",
        request_id: expect.stringMatching(/^REQ_\d+_[A-Z0-9]+$/),
      })
    );

    // Verify user bubble appears exactly once
    await waitFor(() => {
      expect(screen.getAllByText("Why is NESTLEIND bearish?")).toHaveLength(1);
    });

    // Verify assistant response rendered with Bearish badge and quantitative metrics
    await waitFor(() => {
      expect(screen.getByText("Bearish Watchlist Screening")).toBeInTheDocument();
      expect(screen.getByText("Relative Weakness & Regime Conflict")).toBeInTheDocument();
      expect(screen.getByText(/₹1,282.10/)).toBeInTheDocument();
      expect(screen.getByText(/SMA-20/)).toBeInTheDocument();
      expect(screen.getByText(/-15.39%/)).toBeInTheDocument();
    });
  });

  it("drops duplicate submissions on rapid double-click via isSubmittingRef atomic guard", async () => {
    setupGlobalFetch();
    // Simulate delay in backend response
    let resolvePromise: (val: any) => void;
    const pendingPromise = new Promise((resolve) => {
      resolvePromise = resolve;
    });

    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun").mockImplementation(() => pendingPromise as any);

    render(<AssistantPage />);

    const input = screen.getByPlaceholderText(/Ask a question/i);
    const form = input.closest("form")!;
    const submitBtn = form.querySelector("button[type='submit']")!;

    fireEvent.change(input, { target: { value: "Why is NESTLEIND bearish?" } });

    // First click initiates request
    fireEvent.click(submitBtn);
    // Immediate second click (simulating double-click bounce)
    fireEvent.click(submitBtn);

    // Should only have been called ONCE due to atomic guard
    expect(agentRunSpy).toHaveBeenCalledTimes(1);

    // User message in UI appears once
    expect(screen.getAllByText("Why is NESTLEIND bearish?")).toHaveLength(1);

    // Now complete the response
    resolvePromise!({ data: { result: mockNestleindRunResult } });

    await waitFor(() => {
      expect(screen.getByText("Bearish Watchlist Screening")).toBeInTheDocument();
    });

    // Still only 1 user message
    expect(screen.getAllByText("Why is NESTLEIND bearish?")).toHaveLength(1);
  });

  it("prevents double submission when hitting Enter key while in-flight", async () => {
    setupGlobalFetch();
    let resolvePromise: (val: any) => void;
    const pendingPromise = new Promise((resolve) => {
      resolvePromise = resolve;
    });

    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun").mockImplementation(() => pendingPromise as any);

    render(<AssistantPage />);

    const input = screen.getByPlaceholderText(/Ask a question/i);

    fireEvent.change(input, { target: { value: "Why is NESTLEIND bearish?" } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });

    // Rapid second Enter
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });

    expect(agentRunSpy).toHaveBeenCalledTimes(1);
    expect(screen.getAllByText("Why is NESTLEIND bearish?")).toHaveLength(1);

    resolvePromise!({ data: { result: mockNestleindRunResult } });

    await waitFor(() => {
      expect(screen.getByText("Bearish Watchlist Screening")).toBeInTheDocument();
    });
  });

  it("permits deliberate retry after an error without getting blocked", async () => {
    setupGlobalFetch();
    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun")
      .mockRejectedValueOnce(new Error("Network timeout"))
      .mockResolvedValueOnce({ data: { result: mockNestleindRunResult } } as any);

    render(<AssistantPage />);

    const input = screen.getByPlaceholderText(/Ask a question/i);
    const form = input.closest("form")!;
    const submitBtn = form.querySelector("button[type='submit']")!;

    fireEvent.change(input, { target: { value: "Why is NESTLEIND bearish?" } });
    fireEvent.click(submitBtn);

    // Error should be shown (in chat bubble and error banner)
    await waitFor(() => {
      expect(screen.getAllByText(/Network timeout/i).length).toBeGreaterThan(0);
    });

    // Advance clock past 1200ms debounce window
    await new Promise((resolve) => setTimeout(resolve, 1300));

    fireEvent.change(input, { target: { value: "Why is NESTLEIND bearish?" } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(agentRunSpy).toHaveBeenCalledTimes(2);
      expect(screen.getByText("Bearish Watchlist Screening")).toBeInTheDocument();
    });
  });

  it("submits initialPrompt exactly once when navigated from external page and calls onPromptConsumed", async () => {
    setupGlobalFetch();
    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun").mockResolvedValue({
      data: { result: mockNestleindRunResult },
    } as any);

    const onConsumedMock = vi.fn();

    render(
      <AssistantPage
        initialPrompt="Why is NESTLEIND bearish?"
        onPromptConsumed={onConsumedMock}
      />
    );

    // Initial prompt should be consumed immediately
    expect(onConsumedMock).toHaveBeenCalledTimes(1);

    // And submitted once
    expect(agentRunSpy).toHaveBeenCalledTimes(1);
    expect(agentRunSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        objective: "Why is NESTLEIND bearish?",
      })
    );

    await waitFor(() => {
      expect(screen.getByText("Bearish Watchlist Screening")).toBeInTheDocument();
    });
  });

  it("renders markdown tables, alerts, H4 headings, and threads parent_session_id across turns", async () => {
    setupGlobalFetch();
    const tableRunResult = {
      ...mockNestleindRunResult,
      session_id: "SESS_THREAD_01",
      decision: {
        ...mockNestleindRunResult.decision,
        plain_language_explanation: `### 1. Screening Summary

| Symbol | Price (₹) | Direction |
| :--- | :---: | :---: |
| **COALINDIA.NS** | ₹390.50 | BEARISH |

#### Next Review
> [!NOTE]
> Intraday live pricing feed is offline.

1. First observation step`,
      },
    };
    const agentRunSpy = vi.spyOn(dashboardApi, "agentRun").mockResolvedValue({
      data: { result: tableRunResult },
    } as any);

    render(<AssistantPage />);

    const input = screen.getByPlaceholderText(/Ask a question/i);
    const submitBtn = input.closest("form")!.querySelector("button[type='submit']")!;

    // Turn 1
    fireEvent.change(input, { target: { value: "Show bearish stocks" } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByRole("table")).toBeInTheDocument();
      expect(screen.getByText("COALINDIA.NS")).toBeInTheDocument();
      expect(screen.getByText("₹390.50")).toBeInTheDocument();
      expect(screen.getByText("Next Review")).toBeInTheDocument();
      expect(screen.getByText(/Intraday live pricing feed is offline/i)).toBeInTheDocument();
    });

    // Advance past 1200ms debounce and run Turn 2 follow-up
    await new Promise((resolve) => setTimeout(resolve, 1300));
    fireEvent.change(input, { target: { value: "Why is this stock bearish?" } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(agentRunSpy).toHaveBeenCalledTimes(2);
      expect(agentRunSpy).toHaveBeenLastCalledWith(
        expect.objectContaining({
          objective: "Why is this stock bearish?",
          parent_session_id: "SESS_THREAD_01",
        })
      );
    });
  });
});
