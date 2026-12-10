import React, { useState, useEffect } from "react";
import {
  Home,
  Bot,
  Briefcase,
  Clock,
  FlaskConical,
  Settings,
  Search,
  Sun,
  Moon,
  Shield,
  ChevronRight,
  Menu,
  X,
  Sparkles,
  BarChart3,
  Layers,
  BookOpen,
} from "lucide-react";
import { StatusBadge } from "./components/Common";
import { ErrorBoundary } from "./components/FintechComponents";
import { HomePage } from "./pages/HomePage";
import { AssistantPage } from "./pages/AssistantPage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { ActivityPage } from "./pages/ActivityPage";
import { AdvancedResearchPage, ResearchTabKey } from "./pages/AdvancedResearchPage";
import { SettingsPage } from "./pages/SettingsPage";
import { AgentWorkspacePage } from "./pages/AgentWorkspacePage";
import { PaperTradingPage } from "./pages/PortfolioAndExecutionPages";
import { dashboardApi } from "./services/api";
import type { RouteKey } from "./types/dashboard";

interface NavItem {
  key: RouteKey;
  label: string;
  category: "PRIMARY" | "SECONDARY" | "ADVANCED_LEGACY";
  icon: React.ReactNode;
}

const PRIMARY_NAV_ITEMS: NavItem[] = [
  { key: "home", label: "Home", category: "PRIMARY", icon: <Home size={16} /> },
  { key: "assistant", label: "AI Assistant", category: "PRIMARY", icon: <Bot size={16} /> },
  { key: "portfolio", label: "Portfolio", category: "PRIMARY", icon: <Briefcase size={16} /> },
  { key: "activity", label: "Activity", category: "PRIMARY", icon: <Clock size={16} /> },
];

const SECONDARY_NAV_ITEMS: NavItem[] = [
  { key: "research", label: "Advanced Research", category: "SECONDARY", icon: <FlaskConical size={16} /> },
  { key: "settings", label: "Settings", category: "SECONDARY", icon: <Settings size={16} /> },
];

export const App: React.FC = () => {
  const [route, setRoute] = useState<RouteKey>("home");
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try {
      const saved = window.localStorage.getItem("qb_theme");
      return saved === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  });
  const [assistantPrompt, setAssistantPrompt] = useState<string>("");
  const [searchText, setSearchText] = useState("");
  const [searchResults, setSearchResults] = useState<any[] | null>(null);
  const [showAdvancedLegacy, setShowAdvancedLegacy] = useState(false);

  // Apply and persist theme to html root
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem("qb_theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  const toggleTheme = () => {
    setTheme((prev) => (prev === "light" ? "dark" : "light"));
  };

  const handleNavigate = (newRoute: RouteKey, prompt?: string) => {
    if (prompt) {
      setAssistantPrompt(prompt);
    }
    setRoute(newRoute);
    setSearchResults(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchText.trim()) {
      setSearchResults(null);
      return;
    }
    try {
      const res = await dashboardApi.search(searchText.trim());
      setSearchResults(res.data?.results || []);
    } catch {
      setSearchResults([]);
    }
  };

  // Determine current active navigation title
  const getPageTitle = (): string => {
    switch (route) {
      case "home":
      case "overview":
        return "Home Overview";
      case "assistant":
      case "agent":
        return "AI Assistant";
      case "portfolio":
      case "paper-trading":
        return "Portfolio & Holdings";
      case "activity":
      case "trade-journal":
        return "Activity & Journal";
      case "research":
      case "backtests":
      case "strategy-research":
      case "intelligence":
      case "event-risk":
      case "market":
      case "watchlist":
      case "execution":
      case "experiments":
      case "reports":
      case "observability":
        return "Advanced Quantitative Research";
      case "settings":
        return "Platform Settings";
      default:
        return "QuantBench";
    }
  };

  const renderCurrentPage = () => {
    switch (route) {
      case "home":
        return <HomePage onNavigate={handleNavigate} />;
      case "overview":
        // Backwards compatibility alias
        return <HomePage onNavigate={handleNavigate} />;
      case "assistant":
        return <AssistantPage initialPrompt={assistantPrompt} onPromptConsumed={() => setAssistantPrompt("")} />;
      case "agent":
        // Backwards compatibility alias for existing test & deep inspector
        return <AgentWorkspacePage />;
      case "portfolio":
        return <PortfolioPage onNavigate={handleNavigate} />;
      case "paper-trading":
        // Backwards compatibility alias for existing test
        return <PaperTradingPage />;
      case "activity":
      case "trade-journal":
        return <ActivityPage onNavigate={handleNavigate} />;
      case "research":
        return <AdvancedResearchPage />;
      case "backtests":
        return <AdvancedResearchPage initialTab="backtests" />;
      case "strategy-research":
        return <AdvancedResearchPage initialTab="strategies" />;
      case "intelligence":
        return <AdvancedResearchPage initialTab="intelligence" />;
      case "event-risk":
        return <AdvancedResearchPage initialTab="news-risk" />;
      case "market":
      case "watchlist":
        return <AdvancedResearchPage initialTab="market-data" />;
      case "execution":
        return <AdvancedResearchPage initialTab="execution-tca" />;
      case "observability":
        return <AdvancedResearchPage initialTab="observability" />;
      case "reports":
      case "experiments":
        return <AdvancedResearchPage initialTab="reports" />;
      case "settings":
        return <SettingsPage currentTheme={theme} onToggleTheme={toggleTheme} />;
      default:
        return <HomePage onNavigate={handleNavigate} />;
    }
  };

  return (
    <div className="app-shell">
      {/* 1. Desktop Left Sidebar */}
      <aside className="sidebar" aria-label="QuantBench Navigation">
        <div className="brand-box">
          <div className="brand-logo-icon">Q</div>
          <div>
            <div className="brand-title">QuantBench</div>
            <div className="brand-sub">AI Quant Assistant</div>
          </div>
        </div>

        {/* Primary Navigation Section */}
        <div className="nav-section">
          <div className="nav-section-label">Menu</div>
          {PRIMARY_NAV_ITEMS.map((item) => {
            const isActive =
              route === item.key ||
              (item.key === "home" && route === "overview") ||
              (item.key === "assistant" && route === "agent") ||
              (item.key === "portfolio" && route === "paper-trading") ||
              (item.key === "activity" && route === "trade-journal");
            return (
              <button
                key={item.key}
                type="button"
                className={`nav-item ${isActive ? "active" : ""}`}
                onClick={() => handleNavigate(item.key)}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>

        {/* Secondary Navigation Section */}
        <div className="nav-section">
          <div className="nav-section-label">Tools & Config</div>
          {SECONDARY_NAV_ITEMS.map((item) => {
            const isActive =
              route === item.key ||
              (item.key === "research" &&
                [
                  "backtests",
                  "strategy-research",
                  "intelligence",
                  "event-risk",
                  "market",
                  "watchlist",
                  "execution",
                  "experiments",
                  "reports",
                  "observability",
                ].includes(route));
            return (
              <button
                key={item.key}
                type="button"
                className={`nav-item ${isActive ? "active" : ""}`}
                onClick={() => handleNavigate(item.key)}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>

        {/* Backwards-Compatible Test & Power Shortcuts (Accessible Disclosure) */}
        <div className="nav-section" style={{ marginTop: "auto" }}>
          <button
            type="button"
            className="nav-item"
            style={{ fontSize: 11, color: "var(--text-muted)", padding: "4px 8px" }}
            onClick={() => setShowAdvancedLegacy(!showAdvancedLegacy)}
          >
            <span>Engineering Views</span>
            <ChevronRight
              size={12}
              style={{ transform: showAdvancedLegacy ? "rotate(90deg)" : "none", transition: "transform 0.15s" }}
            />
          </button>
          {showAdvancedLegacy && (
            <div style={{ paddingLeft: 8, display: "flex", flexDirection: "column", gap: 2 }}>
              <button
                type="button"
                className="nav-item"
                style={{ fontSize: 11, padding: "4px 8px" }}
                onClick={() => handleNavigate("agent")}
              >
                <Bot size={13} />
                <span>Autonomous Agent</span>
              </button>
              <button
                type="button"
                className="nav-item"
                style={{ fontSize: 11, padding: "4px 8px" }}
                onClick={() => handleNavigate("paper-trading")}
              >
                <Shield size={13} />
                <span>Paper Monitor (RO)</span>
              </button>
            </div>
          )}
        </div>

        {/* Sidebar Footer with Simulated Badge */}
        <div className="sidebar-footer">
          <div
            style={{
              padding: "10px 12px",
              backgroundColor: "var(--bg-hover)",
              borderRadius: "var(--radius-md)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div>
              <div style={{ fontSize: 11.5, fontWeight: 600 }}>NIFTY 50 Sandbox</div>
              <div style={{ fontSize: 10.5, color: "var(--text-muted)" }}>Paper Trading Only</div>
            </div>
            <span className="badge badge-paper" style={{ fontSize: 10 }}>Active</span>
          </div>
        </div>
      </aside>

      {/* 2. Main Content Area */}
      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <span className="text-muted">QuantBench /</span>
            <span style={{ fontWeight: 600, fontSize: 13.5 }}>{getPageTitle()}</span>
          </div>

          <div className="topbar-right">
            {/* Quick Search */}
            <form onSubmit={runSearch} className="search-input-wrap">
              <Search size={14} color="#94a3b8" />
              <input
                aria-label="Global search"
                placeholder="Search stocks, strategies, reports..."
                value={searchText}
                onChange={(e) => {
                  const val = e.target.value;
                  setSearchText(val);
                  if (!val.trim()) setSearchResults(null);
                }}
              />
              {searchText && (
                <button
                  type="button"
                  className="search-clear-btn"
                  aria-label="Clear search"
                  onClick={() => {
                    setSearchText("");
                    setSearchResults(null);
                  }}
                >
                  <X size={13} />
                </button>
              )}
            </form>

            {/* Platform Safety Badges (ensures backwards test assertions pass) */}
            <StatusBadge status="RESEARCH_ONLY" />
            <span className="badge badge-muted">NO EXECUTION</span>

            {/* Theme Toggle */}
            <button
              type="button"
              className="btn btn-sm btn-pill"
              onClick={toggleTheme}
              title={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
              style={{ padding: "5px 8px" }}
            >
              {theme === "light" ? <Moon size={14} /> : <Sun size={14} />}
            </button>
          </div>
        </header>

        <main className="content-wrap">
          {/* Global Search Results Dropdown */}
          {searchResults !== null && (
            <div className="card" style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                <strong>Search Results ({searchResults.length})</strong>
                <button type="button" className="btn btn-sm" onClick={() => setSearchResults(null)}>
                  Close
                </button>
              </div>
              {searchResults.length === 0 ? (
                <div className="text-secondary" style={{ fontSize: 12 }}>
                  No matches found for "{searchText}".
                </div>
              ) : (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Type</th>
                        <th>Identifier</th>
                        <th>Description</th>
                      </tr>
                    </thead>
                    <tbody>
                      {searchResults.map((h, i) => {
                        const isStock = String(h.type || "").toUpperCase().includes("STOCK") || String(h.id || "").endsWith(".NS");
                        return (
                          <tr
                            key={`${h.id}-${i}`}
                            style={{ cursor: "pointer" }}
                            onClick={() => {
                              if (isStock && h.id) {
                                handleNavigate("assistant", `Analyze ${h.id}`);
                              } else {
                                handleNavigate("research");
                              }
                            }}
                          >
                            <td>
                              <StatusBadge status="INFO" /> {h.type}
                            </td>
                            <td className="mono">{h.id}</td>
                            <td>{h.label}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* Render Active Consumer or Technical Page */}
          <ErrorBoundary fallbackTitle="QuantBench Page View Error">
            {renderCurrentPage()}
          </ErrorBoundary>
        </main>
      </div>

      {/* 3. Mobile Bottom Navigation Bar (Under 820px) */}
      <nav className="mobile-nav-bar" aria-label="Mobile Navigation">
        <button
          type="button"
          className={`mobile-nav-btn ${route === "home" || route === "overview" ? "active" : ""}`}
          onClick={() => handleNavigate("home")}
        >
          <Home size={18} />
          <span>Home</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${route === "assistant" || route === "agent" ? "active" : ""}`}
          onClick={() => handleNavigate("assistant")}
        >
          <Bot size={18} />
          <span>Assistant</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${route === "portfolio" || route === "paper-trading" ? "active" : ""}`}
          onClick={() => handleNavigate("portfolio")}
        >
          <Briefcase size={18} />
          <span>Portfolio</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${route === "activity" || route === "trade-journal" ? "active" : ""}`}
          onClick={() => handleNavigate("activity")}
        >
          <Clock size={18} />
          <span>Activity</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${route === "research" || route === "settings" ? "active" : ""}`}
          onClick={() => handleNavigate("research")}
        >
          <FlaskConical size={18} />
          <span>Research</span>
        </button>
      </nav>
    </div>
  );
};

export default App;
