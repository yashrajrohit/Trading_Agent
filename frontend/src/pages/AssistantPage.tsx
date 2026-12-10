import React, { useEffect, useRef, useState } from "react";
import {
  Send,
  Sparkles,
  Bot,
  User,
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ChevronDown,
  ChevronUp,
  Info,
  TrendingUp,
  RefreshCw,
  FileText,
  Briefcase,
  Compass,
} from "lucide-react";
import { formatInr, formatNum, StatusBadge } from "../components/Common";
import { AdvancedDetails, EducationalTerm, ErrorBoundary } from "../components/FintechComponents";
import { dashboardApi } from "../services/api";
import type { AgentRunResultData, GeminiHealthStatus } from "../types/dashboard";

interface AssistantPageProps {
  initialPrompt?: string;
  onPromptConsumed?: () => void;
}

interface ChatMessage {
  id: string;
  sender: "user" | "assistant";
  text?: string;
  runResult?: AgentRunResultData;
  timestamp: string;
}

export const AssistantPage: React.FC<AssistantPageProps> = ({ initialPrompt = "", onPromptConsumed }) => {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputPrompt, setInputPrompt] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [geminiStatus, setGeminiStatus] = useState<GeminiHealthStatus | null>(null);
  const [currentStep, setCurrentStep] = useState<string>("Analyzing objective...");

  // Synchronous atomic in-flight guard to prevent duplicate submissions from rapid events
  const isSubmittingRef = useRef<boolean>(false);
  const initialPromptSubmittedRef = useRef<boolean>(false);
  const lastSubmissionRef = useRef<{ text: string; timestamp: number } | null>(null);
  const lastSessionIdRef = useRef<string | null>(null);

  useEffect(() => {
    // Load Gemini connectivity status
    dashboardApi.agentStatus()
      .then((res) => {
        if (res.data?.gemini) setGeminiStatus(res.data.gemini);
      })
      .catch(() => null);

    // If initial prompt provided from Home page, submit it exactly once
    if (initialPrompt && initialPrompt.trim() && !initialPromptSubmittedRef.current) {
      initialPromptSubmittedRef.current = true;
      const promptToRun = initialPrompt.trim();
      onPromptConsumed?.();
      handleSubmitPrompt(promptToRun);
    } else if (messages.length === 0) {
      // Welcome message
      setMessages([
        {
          id: "welcome-1",
          sender: "assistant",
          text: "Hello! I am your QuantBench AI quantitative research assistant. I can inspect market conditions, evaluate statistically validated strategies, check financial news, and evaluate simulated portfolio risks. How can I help you today?",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        },
      ]);
    }
  }, []);

  const handleSubmitPrompt = async (promptText: string) => {
    const text = (promptText || "").trim();
    if (!text) return;

    // Synchronous atomic submission lock: reject any concurrent in-flight call
    if (isSubmittingRef.current || running) {
      return;
    }

    // Debounce rapid identical submissions (< 1200ms) to prevent double-click / double-event race
    const now = Date.now();
    if (
      lastSubmissionRef.current &&
      lastSubmissionRef.current.text.toLowerCase() === text.toLowerCase() &&
      now - lastSubmissionRef.current.timestamp < 1200
    ) {
      return;
    }

    lastSubmissionRef.current = { text, timestamp: now };
    isSubmittingRef.current = true;

    // Generate unique client request ID for idempotency and deterministic rendering
    const clientReqId = `REQ_${now}_${Math.random().toString(36).substring(2, 8).toUpperCase()}`;

    const userMsg: ChatMessage = {
      id: `usr-${clientReqId}`,
      sender: "user",
      text,
      timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    };

    // Deduplicate user message insertion
    setMessages((prev) => (prev.some((m) => m.id === userMsg.id) ? prev : [...prev, userMsg]));
    setInputPrompt("");
    setRunning(true);
    setError(null);
    setCurrentStep("Reviewing market conditions and stock universe...");

    // Human step simulation during research
    const stepTimer1 = setTimeout(() => setCurrentStep("Evaluating PS-07 & PS-11 strategy evidence..."), 1200);
    const stepTimer2 = setTimeout(() => setCurrentStep("Checking point-in-time financial news..."), 2400);
    const stepTimer3 = setTimeout(() => setCurrentStep("Simulating historical backtest vs Buy-and-Hold..."), 3600);
    const stepTimer4 = setTimeout(() => setCurrentStep("Evaluating portfolio risk & stop-loss bounds..."), 4800);

    try {
      const res = await dashboardApi.agentRun({
        objective: text,
        paper_account_id: "paper_hackathon_demo",
        execute_paper_trade: false,
        allow_sandbox_research_trial: true,
        parent_session_id: lastSessionIdRef.current,
        request_id: clientReqId,
      });

      clearTimeout(stepTimer1);
      clearTimeout(stepTimer2);
      clearTimeout(stepTimer3);
      clearTimeout(stepTimer4);

      const runData = res.data?.result || res.data;
      if (runData?.session_id) {
        lastSessionIdRef.current = runData.session_id;
      }

      const agentMsg: ChatMessage = {
        id: `agent-${clientReqId}`,
        sender: "assistant",
        runResult: runData,
        timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      };

      // Deduplicate agent message insertion
      setMessages((prev) => (prev.some((m) => m.id === agentMsg.id) ? prev : [...prev, agentMsg]));
    } catch (e: any) {
      clearTimeout(stepTimer1);
      clearTimeout(stepTimer2);
      clearTimeout(stepTimer3);
      clearTimeout(stepTimer4);
      const errMsg = e?.message || "Failed to execute agent research session.";
      setError(errMsg);
      const errorChatMsg: ChatMessage = {
        id: `agent-err-${clientReqId}`,
        sender: "assistant",
        text: `I encountered an issue executing your research request: ${errMsg}. Please ensure the backend is running and try again.`,
        timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      };
      setMessages((prev) => (prev.some((m) => m.id === errorChatMsg.id) ? prev : [...prev, errorChatMsg]));
    } finally {
      setRunning(false);
      isSubmittingRef.current = false;
      setCurrentStep("");
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!running && !isSubmittingRef.current && inputPrompt.trim()) {
        handleSubmitPrompt(inputPrompt);
      }
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!running && !isSubmittingRef.current && inputPrompt.trim()) {
      handleSubmitPrompt(inputPrompt);
    }
  };

  const promptSuggestions = [
    "Explain my latest trade.",
    "Best shares for tomorrow to trade.",
    "How is my portfolio performing?",
    "Why did QuantBench recommend NO_TRADE?",
    "Which strategies have passed walk-forward validation?",
    "What is QuantBench and how does it work?",
  ];

  return (
    <div className="chat-container">
      {/* 1. Header with Mode Badge & Safety Guarantee */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingBottom: 12, borderBottom: "1px solid var(--border-subtle)" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <div style={{ width: 28, height: 28, borderRadius: "50%", backgroundColor: "var(--accent-primary-subtle)", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--accent-primary)" }}>
            <Bot size={16} />
          </div>
          <div>
            <div style={{ fontWeight: 600, fontSize: 14 }}>QuantBench AI Assistant</div>
            <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              {geminiStatus?.status === "CONNECTED"
                ? `Active: ${geminiStatus.model} (${geminiStatus.transport})`
                : "Active: Deterministic Quant Research Engine"}
            </div>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span className="badge badge-paper">
            <ShieldCheck size={11} /> Non-Bypassable Risk Controls
          </span>
        </div>
      </div>

      {/* 2. Chat Conversation Feed */}
      <div style={{ display: "flex", flexDirection: "column", gap: 18, minHeight: 380, padding: "10px 0" }}>
        {messages.map((msg) => (
          <div key={msg.id} style={{ display: "flex", flexDirection: "column" }}>
            {msg.sender === "user" ? (
              <div className="chat-bubble-user">
                <div>{msg.text}</div>
                <div style={{ fontSize: 10, textAlign: "right", marginTop: 4, opacity: 0.8 }}>{msg.timestamp}</div>
              </div>
            ) : (
              <div className="chat-bubble-agent">
                {msg.text ? (
                  <div style={{ fontSize: 13.5, lineHeight: 1.6, color: "var(--text-primary)" }}>{msg.text}</div>
                ) : msg.runResult ? (
                  <StructuredAgentResponse data={msg.runResult} />
                ) : null}
                <div style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 10 }}>{msg.timestamp}</div>
              </div>
            )}
          </div>
        ))}

        {/* Live Running Stepper */}
        {running && (
          <div className="chat-bubble-agent" style={{ borderStyle: "dashed" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
              <Loader2 size={16} className="text-secondary" style={{ animation: "spin 1s linear infinite" }} />
              <strong style={{ fontSize: 13 }}>QuantBench is researching your request...</strong>
            </div>
            <div style={{ fontSize: 12, color: "var(--accent-primary)", fontWeight: 500, paddingLeft: 26 }}>
              {currentStep}
            </div>
          </div>
        )}

        {error && (
          <div className="card" style={{ borderColor: "var(--rose-border)", backgroundColor: "var(--rose-subtle)", color: "var(--rose-text)", padding: 14 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle size={16} />
              <strong>Research Error:</strong> {error}
            </div>
          </div>
        )}
      </div>

      {/* 3. Suggested Prompts (when idle) */}
      {!running && messages.length <= 2 && (
        <div style={{ margin: "8px 0" }}>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)", fontWeight: 500, marginBottom: 6 }}>Suggested questions:</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {promptSuggestions.map((p, i) => (
              <button
                key={i}
                type="button"
                className="btn btn-sm btn-pill"
                onClick={() => handleSubmitPrompt(p)}
                style={{ fontSize: 12 }}
              >
                {p}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 4. Large Sticky Input Field */}
      <form onSubmit={handleFormSubmit} className="chat-input-bar">
        <Sparkles size={16} color="#6366f1" style={{ flexShrink: 0 }} />
        <input
          type="text"
          placeholder="Ask a question or request a simulated quantitative research analysis..."
          value={inputPrompt}
          onChange={(e) => setInputPrompt(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={running || isSubmittingRef.current}
        />
        <button
          type="submit"
          className="btn btn-primary"
          disabled={running || isSubmittingRef.current || !inputPrompt.trim()}
          style={{ padding: "6px 14px" }}
        >
          {running ? <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} /> : <Send size={14} />}
        </button>
      </form>
    </div>
  );
};

// ----------------------------------------------------------------------
// Helper: Safe Inline & Block Markdown Content Renderer
// ----------------------------------------------------------------------

const renderInlineMarkdown = (text: string): React.ReactNode => {
  const parts: React.ReactNode[] = [];
  const tokenRegex = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code
          key={`c-${match.index}`}
          className="mono"
          style={{ backgroundColor: "var(--bg-canvas)", padding: "1px 5px", borderRadius: 4, fontSize: 12 }}
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(<strong key={`b-${match.index}`}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      parts.push(<em key={`i-${match.index}`}>{token.slice(1, -1)}</em>);
    }
    lastIndex = tokenRegex.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts.length > 0 ? parts : text;
};

const isTableSeparatorRow = (line: string): boolean => {
  const trimmed = line.trim();
  if (!trimmed.startsWith("|")) return false;
  const cells = trimmed.replace(/^\|/, "").replace(/\|$/, "").split("|");
  return cells.length > 0 && cells.every((c) => /^:?-+:?$/.test(c.trim()));
};

const parseTableRow = (line: string): string[] => {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
};

const MarkdownContent: React.FC<{ content: string }> = ({ content }) => {
  if (!content) return null;
  const lines = content.split("\n");
  const elements: React.ReactNode[] = [];
  let currentUlItems: React.ReactNode[] = [];
  let currentOlItems: React.ReactNode[] = [];
  let keyCounter = 0;

  const flushLists = () => {
    if (currentUlItems.length > 0) {
      elements.push(
        <ul
          key={`ul-${keyCounter++}`}
          style={{ margin: "6px 0 10px 0", paddingLeft: 20, display: "flex", flexDirection: "column", gap: 5 }}
        >
          {currentUlItems}
        </ul>
      );
      currentUlItems = [];
    }
    if (currentOlItems.length > 0) {
      elements.push(
        <ol
          key={`ol-${keyCounter++}`}
          style={{ margin: "6px 0 10px 0", paddingLeft: 22, display: "flex", flexDirection: "column", gap: 6 }}
        >
          {currentOlItems}
        </ol>
      );
      currentOlItems = [];
    }
  };

  let idx = 0;
  while (idx < lines.length) {
    const rawLine = lines[idx];
    const trimmed = rawLine.trim();

    if (!trimmed) {
      flushLists();
      idx += 1;
      continue;
    }

    // Horizontal Rule
    if (/^-{3,}$/.test(trimmed) || /^\*{3,}$/.test(trimmed)) {
      flushLists();
      elements.push(<hr key={`hr-${keyCounter++}`} style={{ border: "none", borderTop: "1px solid var(--border-subtle)", margin: "12px 0" }} />);
      idx += 1;
      continue;
    }

    // Markdown Table block
    if (trimmed.startsWith("|") && idx + 1 < lines.length && isTableSeparatorRow(lines[idx + 1])) {
      flushLists();
      const headers = parseTableRow(trimmed);
      idx += 2; // skip header & separator
      const rows: string[][] = [];
      while (idx < lines.length && lines[idx].trim().startsWith("|")) {
        rows.push(parseTableRow(lines[idx]));
        idx += 1;
      }
      elements.push(
        <div key={`tbl-${keyCounter++}`} className="table-wrap" style={{ margin: "10px 0 14px 0" }}>
          <table className="data-table">
            <thead>
              <tr>
                {headers.map((h, hIdx) => (
                  <th key={hIdx}>{renderInlineMarkdown(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx} style={{ fontSize: 12.5 }}>
                      {renderInlineMarkdown(r[cIdx] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote / GitHub Alert Callout (> [!NOTE], > [!WARNING], > ...)
    if (trimmed.startsWith(">")) {
      flushLists();
      const quoteLines: string[] = [];
      while (idx < lines.length && lines[idx].trim().startsWith(">")) {
        quoteLines.push(lines[idx].trim().replace(/^>\s?/, ""));
        idx += 1;
      }
      let alertType: string | null = null;
      if (quoteLines.length > 0) {
        const alertMatch = quoteLines[0].match(/^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$/i);
        if (alertMatch) {
          alertType = alertMatch[1].toUpperCase();
          quoteLines.shift();
        }
      }
      const isWarn = alertType === "WARNING" || alertType === "CAUTION";
      elements.push(
        <div
          key={`bq-${keyCounter++}`}
          style={{
            margin: "10px 0",
            padding: "10px 14px",
            borderRadius: "var(--radius-md)",
            borderLeft: `3px solid ${isWarn ? "#f59e0b" : "#6366f1"}`,
            backgroundColor: isWarn ? "rgba(245, 158, 11, 0.08)" : "rgba(99, 102, 241, 0.06)",
            fontSize: 12.5,
            lineHeight: 1.55,
            color: "var(--text-primary)",
          }}
        >
          {alertType && (
            <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.04em", marginBottom: 4, color: isWarn ? "#b45309" : "#4f46e5" }}>
              {alertType}
            </div>
          )}
          {quoteLines.map((ql, qIdx) => (
            <div key={qIdx}>{renderInlineMarkdown(ql)}</div>
          ))}
        </div>
      );
      continue;
    }

    // Headings
    if (trimmed.startsWith("#### ")) {
      flushLists();
      elements.push(
        <h5
          key={`h5-${keyCounter++}`}
          style={{ fontSize: 13.5, fontWeight: 700, margin: "12px 0 5px 0", color: "var(--text-primary)" }}
        >
          {renderInlineMarkdown(trimmed.slice(5))}
        </h5>
      );
    } else if (trimmed.startsWith("### ")) {
      flushLists();
      elements.push(
        <h4
          key={`h4-${keyCounter++}`}
          style={{ fontSize: 14, fontWeight: 700, margin: "14px 0 6px 0", color: "var(--text-primary)" }}
        >
          {renderInlineMarkdown(trimmed.slice(4))}
        </h4>
      );
    } else if (trimmed.startsWith("## ")) {
      flushLists();
      elements.push(
        <h3
          key={`h3-${keyCounter++}`}
          style={{ fontSize: 15, fontWeight: 700, margin: "16px 0 8px 0", color: "var(--text-primary)" }}
        >
          {renderInlineMarkdown(trimmed.slice(3))}
        </h3>
      );
    } else if (/^\d+\.\s+/.test(trimmed)) {
      if (currentUlItems.length > 0) flushLists();
      const itemText = trimmed.replace(/^\d+\.\s+/, "");
      currentOlItems.push(
        <li key={`oli-${keyCounter++}`} style={{ fontSize: 13, lineHeight: 1.55, color: "var(--text-primary)" }}>
          {renderInlineMarkdown(itemText)}
        </li>
      );
    } else if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      if (currentOlItems.length > 0 && !rawLine.startsWith("   ")) {
        flushLists();
      }
      currentUlItems.push(
        <li key={`uli-${keyCounter++}`} style={{ fontSize: 13, lineHeight: 1.55, color: "var(--text-primary)" }}>
          {renderInlineMarkdown(trimmed.slice(2))}
        </li>
      );
    } else {
      flushLists();
      elements.push(
        <p key={`p-${keyCounter++}`} style={{ margin: "0 0 8px 0", fontSize: 13, lineHeight: 1.6, color: "var(--text-primary)" }}>
          {renderInlineMarkdown(trimmed)}
        </p>
      );
    }

    idx += 1;
  }

  flushLists();
  return <div className="markdown-body">{elements}</div>;
};

// ----------------------------------------------------------------------
// Intent-Aware Consumer Structured Agent Response Component
// ----------------------------------------------------------------------

const StructuredAgentResponse: React.FC<{ data: any }> = ({ data }) => {
  const run = data?.result || data || {};
  const decision = run?.decision || {};
  const intent = (decision?.intent || run?.intent || "TRADE_DECISION").toUpperCase();
  const finalAction = decision?.final_action || run?.final_action || run?.status || "NO_TRADE";
  const explanation =
    decision?.plain_language_explanation ||
    run?.plain_language_explanation ||
    run?.explanation_text ||
    "The autonomous quantitative research session completed.";
  const riskEval = decision?.risk_evaluation;
  const backtestEvidence = decision?.backtest_evidence;
  const toolCalls = Array.isArray(run?.tool_calls) ? run.tool_calls : [];
  const selectedSymbol = decision?.selected_symbol || run?.selected_symbol;
  const selectedStrategy = decision?.selected_strategy || run?.selected_strategy;
  const executionMode = run?.execution_mode || "RESEARCH_ONLY";
  const sessionId = run?.session_id || "N/A";
  const geminiModel = run?.gemini_model || "None (Deterministic Rules)";

  // Intent-based visual configuration
  let badgeLabel = `Decision: ${finalAction}`;
  let badgeClass = "badge-info";
  let intentCategoryLabel = "Autonomous Research";

  if (intent === "TRADE_HISTORY" || finalAction === "TRADE_EXPLANATION") {
    badgeLabel = "Verified Trade History";
    badgeClass = "badge-paper";
    intentCategoryLabel = "PS-06 Trade Journal";
  } else if (intent === "MARKET_DIRECTION" || finalAction === "MARKET_DIRECTION_ANALYSIS") {
    badgeLabel = "Market Direction & Bias";
    badgeClass = "badge-info";
    intentCategoryLabel = "Directional Bias & Regime";
  } else if (intent === "BEARISH_WATCHLIST_QUERY") {
    badgeLabel = "Bearish Watchlist Screening";
    badgeClass = "badge-warn";
    intentCategoryLabel = "Relative Weakness & Regime Conflict";
  } else if (intent === "BULLISH_WATCHLIST_QUERY") {
    badgeLabel = "Bullish Watchlist Screening";
    badgeClass = "badge-success";
    intentCategoryLabel = "Momentum & Trend Alignment";
  } else if (intent === "NEUTRAL_WATCHLIST_QUERY") {
    badgeLabel = "Neutral Watchlist Screening";
    badgeClass = "badge-info";
    intentCategoryLabel = "Sideways & Rangebound";
  } else if (intent === "WATCHLIST_QUERY" || finalAction === "WATCHLIST_QUERY_RESULTS" || finalAction === "DIRECTIONAL_WATCHLIST_SCREENING") {
    badgeLabel = "Directional Watchlist Screening";
    badgeClass = "badge-info";
    intentCategoryLabel = "PS-02 Pre-Market Watchlist";
  } else if (intent === "MARKET_RESEARCH" || finalAction === "RESEARCH_WATCHLIST") {
    badgeLabel = "Candidate Research Watchlist";
    badgeClass = "badge-info";
    intentCategoryLabel = "NIFTY 50 Scanner";
  } else if (intent === "PORTFOLIO" || intent === "PORTFOLIO_QUERY" || finalAction === "PORTFOLIO_REVIEW") {
    badgeLabel = "Simulated Portfolio Status";
    badgeClass = "badge-success";
    intentCategoryLabel = "MockBroker Account";
  } else if (intent === "STRATEGY_RESEARCH" || finalAction === "STRATEGY_EXPLANATION") {
    badgeLabel = "Strategy Validation (PS-07 / PS-11)";
    badgeClass = "badge-warn";
    intentCategoryLabel = "Walk-Forward Evidence";
  } else if (intent === "PLATFORM_OVERVIEW" || intent === "GENERAL_QUANTBENCH" || finalAction === "PLATFORM_OVERVIEW_BRIEF" || finalAction === "GENERAL_QA") {
    badgeLabel = "QuantBench Platform Overview";
    badgeClass = "badge-paper";
    intentCategoryLabel = "Architecture & Safety";
  } else if (intent === "GENERAL_CONVERSATION" || finalAction === "CONVERSATIONAL_RESPONSE") {
    badgeLabel = "QuantBench Assistant";
    badgeClass = "badge-info";
    intentCategoryLabel = "Assistant Response";
  } else {
    // Standard TRADE_DECISION
    if (finalAction === "NO_TRADE") {
      badgeLabel = "Decision: Capital Preserved (NO_TRADE)";
      badgeClass = "badge-warn";
      intentCategoryLabel = "Risk Gated";
    } else if (finalAction === "PAPER_BUY") {
      badgeLabel = "Simulated Order: PAPER_BUY";
      badgeClass = "badge-success";
      intentCategoryLabel = "Paper Order";
    }
  }

  return (
    <ErrorBoundary fallbackTitle="Error Displaying Decision Details">
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {/* A. Intent & Mode Topbar */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            borderBottom: "1px solid var(--border-subtle)",
            paddingBottom: 10,
            flexWrap: "wrap",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span className={`badge ${badgeClass}`} style={{ fontSize: 12, padding: "4px 10px" }}>
              {badgeLabel}
            </span>
            {selectedSymbol && (
              <span style={{ fontWeight: 600, fontSize: 13, color: "var(--text-primary)" }}>
                {selectedSymbol}
              </span>
            )}
            <span
              style={{
                fontSize: 11,
                padding: "2px 8px",
                borderRadius: 12,
                backgroundColor: "var(--bg-hover)",
                color: "var(--text-secondary)",
                fontWeight: 500,
              }}
            >
              {intentCategoryLabel}
            </span>
          </div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Mode: <strong>{executionMode}</strong>
          </div>
        </div>

        {/* B. Formatted Plain-Language Markdown Response */}
        <div style={{ backgroundColor: "var(--bg-surface)", borderRadius: "var(--radius-md)" }}>
          <MarkdownContent content={explanation} />
        </div>

        {/* C. Risk Assessment & Protective Stop (For Trade Decisions) */}
        {intent === "TRADE_DECISION" && riskEval && (
          <div
            style={{
              padding: "12px 14px",
              borderRadius: "var(--radius-md)",
              border: "1px solid var(--border-subtle)",
              backgroundColor: "var(--bg-surface)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontSize: 12,
                fontWeight: 700,
                color: "var(--text-secondary)",
                marginBottom: 6,
              }}
            >
              <ShieldCheck size={14} color="#059669" aria-hidden="true" focusable="false" />
              <span>RISK & PROTECTION GUARDRAILS</span>
            </div>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: 12 }}>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Approved Shares: </span>
                <strong>{riskEval.position_size_shares || 0}</strong>
              </div>
              <div>
                <span style={{ color: "var(--text-muted)" }}>
                  <EducationalTerm term="Protective Stop" />:{" "}
                </span>
                <strong>₹{riskEval.stop_loss_price || "N/A"}</strong>
              </div>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Daily Loss Limit: </span>
                <strong>{riskEval.daily_loss_pct || 0}% utilized</strong>
              </div>
            </div>
          </div>
        )}

        {/* D. Advanced Technical Details Disclosure */}
        <AdvancedDetails title="Show Technical Quantitative Details (For Researchers)">
          <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 11.5 }}>
            <div>
              <strong>Session ID:</strong> <span className="mono">{sessionId}</span>
            </div>
            <div>
              <strong>Gemini Model Used:</strong> {geminiModel}
            </div>
            {backtestEvidence && (
              <div>
                <strong>Backtest vs Buy & Hold:</strong>
                <div style={{ padding: 8, backgroundColor: "var(--bg-canvas)", borderRadius: 6, marginTop: 4 }}>
                  <div>
                    Strategy Return: {backtestEvidence.strategy_return_pct ?? "N/A"}% | Sharpe:{" "}
                    {backtestEvidence.strategy_sharpe ?? "N/A"}
                  </div>
                  <div>
                    Buy & Hold Return: {backtestEvidence.buy_and_hold_return_pct ?? "N/A"}% | Outperformed:{" "}
                    {backtestEvidence.outperformed_buy_and_hold ? "Yes" : "No"}
                  </div>
                </div>
              </div>
            )}
            <div>
              <strong>Tools Executed ({toolCalls.length}):</strong>
              {toolCalls.length === 0 ? (
                <div className="text-secondary" style={{ marginTop: 4 }}>
                  None recorded.
                </div>
              ) : (
                <ul style={{ margin: "4px 0", paddingLeft: 20 }}>
                  {toolCalls.map((t: any, idx: number) => (
                    <li key={idx}>
                      <span className="mono">{t.tool_name || "unknown_tool"}</span> — {t.status || "OK"} (
                      {t.duration_ms ?? 0}ms)
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </AdvancedDetails>
      </div>
    </ErrorBoundary>
  );
};

