import React, { useState } from "react";
import {
  BarChart3,
  FlaskConical,
  Cpu,
  Newspaper,
  Globe,
  Layers,
  Activity,
  FileText,
  Wrench,
  TrendingUp,
} from "lucide-react";
import { MarketPage, WatchlistPage } from "./OverviewAndMarketPages";
import { ExecutionPage } from "./PortfolioAndExecutionPages";
import {
  BacktestsPage,
  EventRiskPage,
  StrategyIntelligencePage,
  StrategyResearchPage,
} from "./ResearchPages";
import { ExperimentsPage, ObservabilityPage, ReportsPage } from "./SystemPages";

export type ResearchTabKey =
  | "strategies"
  | "backtests"
  | "intelligence"
  | "news-risk"
  | "market-data"
  | "execution-tca"
  | "observability"
  | "reports";

interface AdvancedResearchPageProps {
  initialTab?: ResearchTabKey;
}

export const AdvancedResearchPage: React.FC<AdvancedResearchPageProps> = ({ initialTab = "strategies" }) => {
  const [activeTab, setActiveTab] = useState<ResearchTabKey>(initialTab);

  const tabs: Array<{ key: ResearchTabKey; label: string; icon: React.ReactNode; desc: string }> = [
    {
      key: "strategies",
      label: "Strategy Research",
      icon: <FlaskConical size={14} />,
      desc: "PS-07 statistical validation, Sharpe ratios, and walk-forward stability",
    },
    {
      key: "backtests",
      label: "Backtests Archive",
      icon: <BarChart3 size={14} />,
      desc: "Simulated event-driven backtests vs cost-matched Buy-and-Hold benchmarks",
    },
    {
      key: "intelligence",
      label: "Strategy Intelligence",
      icon: <Cpu size={14} />,
      desc: "PS-11 regime compatibility, multi-strategy ranking, and allocation budgets",
    },
    {
      key: "news-risk",
      label: "News & Event Risk",
      icon: <Newspaper size={14} />,
      desc: "PS-08 point-in-time corporate disclosures, sentiment, and abnormal returns",
    },
    {
      key: "market-data",
      label: "Market & Scanner",
      icon: <Globe size={14} />,
      desc: "PS-02 technical indicators, momentum scans, and NIFTY 50 watchlist",
    },
    {
      key: "execution-tca",
      label: "Execution Analytics",
      icon: <Layers size={14} />,
      desc: "PS-09 transaction cost analysis (TCA), slippage breakdown, and fee modeling",
    },
    {
      key: "observability",
      label: "System Health & Logs",
      icon: <Activity size={14} />,
      desc: "PS-12 operational health, SQLite database diagnostics, and audit logs",
    },
    {
      key: "reports",
      label: "Reports Explorer",
      icon: <FileText size={14} />,
      desc: "Exported research briefs, backtest markdown summaries, and JSON artifacts",
    },
  ];

  const currentTab = tabs.find((t) => t.key === activeTab);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* 1. Header */}
      <div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, letterSpacing: "-0.02em" }}>
            Advanced Quantitative Research
          </h1>
          <span className="badge badge-muted">For Quant Researchers</span>
        </div>
        <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
          {currentTab?.desc || "Deep quantitative models, statistical validation, and execution analytics."}
        </div>
      </div>

      {/* 2. Sub-Navigation Tabs */}
      <div className="tabs-nav" style={{ flexWrap: "wrap" }}>
        {tabs.map((tab) => (
          <button
            key={tab.key}
            type="button"
            className={`tab-btn ${activeTab === tab.key ? "active" : ""}`}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.icon}
            <span>{tab.label}</span>
          </button>
        ))}
      </div>

      {/* 3. Render Active Technical View */}
      <div>
        {activeTab === "strategies" && <StrategyResearchPage />}
        {activeTab === "backtests" && <BacktestsPage />}
        {activeTab === "intelligence" && <StrategyIntelligencePage />}
        {activeTab === "news-risk" && <EventRiskPage />}
        {activeTab === "market-data" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            <MarketPage />
            <WatchlistPage />
          </div>
        )}
        {activeTab === "execution-tca" && <ExecutionPage />}
        {activeTab === "observability" && <ObservabilityPage />}
        {activeTab === "reports" && <ReportsPage />}
      </div>
    </div>
  );
};

