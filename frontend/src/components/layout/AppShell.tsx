import React, { useEffect, useMemo, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bell,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  RefreshCw,
  Search,
  Settings,
  Terminal,
  User as UserIcon,
} from "lucide-react";
import { NAV_GROUPS, NAV_ITEMS } from "@/components/layout/navigation";
import { MarketTicker } from "@/components/layout/MarketTicker";
import { useTopBarTelemetry } from "@/components/layout/TopBarTelemetryContext";
import { StatusIndicator, StatusTone } from "@/components/ui/StatusIndicator";
import { ErrorState } from "@/components/ui/StatePanels";
import { useAuth } from "@/features/auth/AuthContext";
import { PageTransition } from "@/lib/motion";
import { SurveillanceIncident } from "@/features/surveillance/types";
import { alertText } from "@/features/terminal/format";
import type { PriceAlert } from "@/features/terminal/types";
import { sentence } from "@/lib/labels";
import { apiRequest } from "@/services/apiClient";
import { InstrumentListResponse, MonitoringHealthResponse, PlatformHealthResponse } from "@/types/api";

const RECENT_STORAGE_KEY = "ifi_recent_routes";

class RouteErrorBoundary extends React.Component<
  { routeKey: string; children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { routeKey: string; children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: unknown) {
    return { hasError: true, message: error instanceof Error ? error.message : "Unexpected render error" };
  }

  componentDidUpdate(prevProps: { routeKey: string }) {
    if (prevProps.routeKey !== this.props.routeKey && this.state.hasError) {
      this.setState({ hasError: false, message: "" });
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <ErrorState
          title="Workspace Render Error Caught Safely"
          message={`${this.state.message} (route: ${this.props.routeKey})`}
        />
      );
    }
    return this.props.children;
  }
}

export const AppShell: React.FC = () => {
  const { user, isAuthenticated, hasPermission, reducedMotion, toggleReducedMotion } = useAuth();
  const { participants } = useTopBarTelemetry();
  const [collapsed, setCollapsed] = useState(true);
  const [notifOpen, setNotifOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedResultIdx, setSelectedResultIdx] = useState(0);
  const [recentPaths, setRecentPaths] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem(RECENT_STORAGE_KEY);
      return raw ? (JSON.parse(raw) as string[]) : ["/"];
    } catch {
      return ["/"];
    }
  });
  const location = useLocation();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const healthQuery = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => apiRequest<PlatformHealthResponse>("/health", { signal, skipAuth: true }),
    refetchInterval: 30_000,
    retry: 1,
  });

  const monHealthQuery = useQuery({
    queryKey: ["monitoring-health"],
    queryFn: ({ signal }) => apiRequest<MonitoringHealthResponse>("/monitoring/health", { signal }),
    refetchInterval: 30_000,
    retry: 1,
  });

  const canSeeAlerts = hasPermission("flow.read");
  const incidentsQuery = useQuery({
    queryKey: ["surveillance", "incidents"],
    queryFn: ({ signal }) =>
      apiRequest<{ items?: SurveillanceIncident[] }>("/surveillance/incidents", { signal }),
    refetchInterval: 20_000,
    enabled: canSeeAlerts,
    retry: 1,
  });
  const openIncidents = incidentsQuery.data?.items ?? [];
  const priceAlertsQuery = useQuery({
    queryKey: ["global-terminal", "alerts"],
    queryFn: ({ signal }) => apiRequest<PriceAlert[]>("/global-terminal/alerts", { signal }),
    refetchInterval: 30_000,
    enabled: Boolean(user?.is_super_admin),
    retry: 1,
  });
  const firedPrices = (Array.isArray(priceAlertsQuery.data) ? priceAlertsQuery.data : []).filter((a) => a.state === "FIRED" && !a.seen_at);
  const unreadIncidents = openIncidents.filter((i) => i.unread_count > 0).length + firedPrices.length;

  const trimmedQuery = searchQuery.trim();
  const instrumentSearchQ = useQuery({
    queryKey: ["global-search-instruments", trimmedQuery],
    queryFn: ({ signal }) =>
      apiRequest<InstrumentListResponse>(`/instruments?search=${encodeURIComponent(trimmedQuery)}&limit=6`, { signal }),
    enabled: searchOpen && trimmedQuery.length >= 2,
    retry: false,
  });

  useEffect(() => {
    setRecentPaths((prev) => {
      const next = [location.pathname, ...prev.filter((p) => p !== location.pathname)].slice(0, 5);
      try {
        localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // ignore storage restrictions
      }
      return next;
    });
  }, [location.pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && (e.code === "Space" || e.key.toLowerCase() === "k")) {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setSearchOpen(false);
        setNotifOpen(false);
        setUserMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const hasTypedPrincipal = Boolean(user && typeof user.is_super_admin === "boolean" && Array.isArray(user.permissions));

  const visibleNav = useMemo(() => {
    if (!hasTypedPrincipal) return NAV_ITEMS;
    return NAV_ITEMS.filter((item) => hasPermission(item.permission));
  }, [hasTypedPrincipal, hasPermission]);

  const mainNav = visibleNav.filter((i) => i.id !== "settings");
  const qLower = trimmedQuery.toLowerCase();

  const filteredModules = useMemo(() => {
    if (!qLower) return visibleNav;
    return visibleNav.filter(
      (i) =>
        i.label.toLowerCase().includes(qLower) ||
        i.description.toLowerCase().includes(qLower) ||
        i.endpoints.some((ep) => ep.toLowerCase().includes(qLower))
    );
  }, [visibleNav, qLower]);

  const matchingEndpoints = useMemo(() => {
    if (!qLower) return [];
    const results: Array<{ endpoint: string; moduleLabel: string; path: string }> = [];
    for (const item of visibleNav) {
      for (const ep of item.endpoints) {
        if (ep.toLowerCase().includes(qLower)) {
          results.push({ endpoint: ep, moduleLabel: item.label, path: item.path });
        }
      }
    }
    return results.slice(0, 8);
  }, [visibleNav, qLower]);

  const recentItems = useMemo(
    () => recentPaths.map((p) => visibleNav.find((n) => n.path === p)).filter(Boolean) as typeof visibleNav,
    [recentPaths, visibleNav]
  );

  useEffect(() => {
    setSelectedResultIdx(0);
  }, [qLower, searchOpen]);

  let connTone: StatusTone = "neutral";
  let connLabel = "Checking...";
  if (healthQuery.isError) {
    connTone = "offline";
    connLabel = "Backend Offline";
  } else if (healthQuery.data) {
    const dbOk = healthQuery.data.dependencies?.database?.status === "healthy";
    const rdOk = healthQuery.data.dependencies?.redis?.status === "healthy";
    const pipeDegraded = monHealthQuery.data?.processing_status === "degraded";
    if (healthQuery.data.status === "healthy" && dbOk && rdOk) {
      connTone = pipeDegraded ? "degraded" : "healthy";
      connLabel = pipeDegraded ? "API Live · Warn" : "Live API";
    } else {
      connTone = "degraded";
      connLabel = "Degraded";
    }
  }

  const warnings = monHealthQuery.data?.warnings ?? [];
  const warningCount = warnings.length + (monHealthQuery.data?.active_alerts ?? 0);

  return (
    <div
      data-testid="terminal-viewport-shell"
      className="w-[100dvw] h-[100dvh] bg-[#0b0a09] text-[#f5f2ef] flex flex-col overflow-hidden"
    >
      <MarketTicker />
      {/* Full-Viewport Edge-to-Edge Terminal Workstation Shell */}
      <div className="w-full flex-1 min-h-0 flex overflow-hidden">
        {/* Compact Icon-First Navigation Rail — click empty space to expand or contract */}
        <aside
          aria-label="Primary Navigation"
          aria-expanded={!collapsed}
          title={collapsed ? "Click empty space to expand sidebar" : "Click empty space to contract sidebar"}
          onClick={(e) => {
            const target = e.target as HTMLElement | null;
            if (target?.closest("a, button, input, select, textarea")) return;
            setCollapsed((prev) => !prev);
          }}
          className={`shrink-0 bg-[#0e0d0b] border-r border-white/[0.06] flex flex-col justify-between transition-[width] duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] cursor-pointer select-none ${
            collapsed ? "w-[70px]" : "w-60"
          }`}
        >
          <div className="flex-1 overflow-y-auto overflow-x-hidden">
            {/* Brand Header (Minimal Obsidian Mark — no green badge) */}
            <div className="h-[68px] px-3 flex items-center justify-between border-b border-white/[0.05]">
              {collapsed ? (
                <span
                  className="mx-auto text-[11px] font-mono font-bold tracking-[0.22em] text-[#b5ada5] hover:text-[#f5f2ef] transition-colors"
                  title="STOCK PRO — Institutional Flow Intelligence"
                >
                  IFI
                </span>
              ) : (
                <div className="min-w-0 animate-sidebar-label pl-1">
                  <span className="text-xs font-bold tracking-widest uppercase text-[#f5f2ef] block">
                    STOCK PRO
                  </span>
                  <span className="text-[10px] text-[#8c857e] block">IFI Workstation</span>
                </div>
              )}
              {!collapsed && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setCollapsed(true);
                  }}
                  aria-label="Collapse sidebar"
                  className="p-1.5 rounded-lg text-[#8c857e] hover:text-white hover:bg-white/[0.06] transition-colors"
                >
                  <ChevronLeft className="w-4 h-4" />
                </button>
              )}
            </div>

            {/* Grouped Navigation */}
            <nav className="px-2.5 py-3 space-y-3">
              {NAV_GROUPS.map((grp) => {
                const groupItems = mainNav.filter((i) => i.group === grp);
                if (groupItems.length === 0) return null;
                return (
                  <div key={grp} className="space-y-1">
                    {!collapsed && (
                      <p className="px-2.5 pb-0.5 text-[10px] font-semibold uppercase tracking-widest text-[#6b645d] animate-sidebar-label">
                        {grp}
                      </p>
                    )}
                    {groupItems.map((item) => {
                      const Icon = item.icon;
                      return (
                        <NavLink
                          key={item.id}
                          to={item.path}
                          end={item.path === "/"}
                          title={collapsed ? `${item.label} (${item.group})` : undefined}
                          className={({ isActive }) =>
                            `group flex items-center gap-3 h-[38px] px-2.5 rounded-xl text-xs font-medium transition-all duration-200 ${
                              collapsed ? "justify-center w-[42px] mx-auto px-0" : ""
                            } ${
                              isActive
                                ? "bg-gradient-to-b from-[#f48247] to-[#df6328] text-white animate-nav-active"
                                : "text-[#857e76] hover:text-[#f5f2ef] hover:bg-white/[0.05] hover:translate-x-[1px]"
                            }`
                          }
                        >
                          <Icon className="w-[17px] h-[17px] shrink-0 transition-transform duration-150 group-hover:scale-110" />
                          {!collapsed && (
                            <span className="truncate flex-1 flex items-center justify-between gap-1.5 animate-sidebar-label">
                              <span className="truncate">{item.label}</span>
                              {item.status === "Reserved Design" && (
                                <span className="text-[9px] px-1.5 py-0.2 rounded bg-[#2dd4bf]/15 text-[#2dd4bf]">
                                  RSV
                                </span>
                              )}
                            </span>
                          )}
                        </NavLink>
                      );
                    })}
                  </div>
                );
              })}
            </nav>
          </div>

          {/* Bottom Controls */}
          <div className="px-2.5 py-3 space-y-1.5 border-t border-white/[0.05]">
            {collapsed && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setCollapsed(false);
                }}
                aria-label="Expand sidebar"
                title="Expand sidebar"
                className="w-[42px] h-[38px] mx-auto flex items-center justify-center rounded-xl text-[#857e76] hover:text-white hover:bg-white/[0.05] transition-colors"
              >
                <ChevronRight className="w-[17px] h-[17px]" />
              </button>
            )}
            <NavLink
              to="/settings"
              title="Settings"
              className={({ isActive }) =>
                `group flex items-center gap-3 h-[38px] px-2.5 rounded-xl text-xs font-medium transition-all duration-200 ${
                  collapsed ? "justify-center w-[42px] mx-auto px-0" : ""
                } ${
                  isActive
                    ? "bg-gradient-to-b from-[#f48247] to-[#df6328] text-white animate-nav-active"
                    : "text-[#857e76] hover:text-[#f5f2ef] hover:bg-white/[0.05]"
                }`
              }
            >
              <Settings className="w-[17px] h-[17px] shrink-0 transition-transform duration-300 group-hover:rotate-45" />
              {!collapsed && <span className="animate-sidebar-label">Settings</span>}
            </NavLink>
          </div>
        </aside>

        {/* Main Workspace Column */}
        <div className="flex-1 min-w-0 flex flex-col bg-[#0b0a09]">
          <header className="h-[68px] px-3 sm:px-6 border-b border-white/[0.05] flex items-center justify-between gap-3 shrink-0">
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              className="flex-1 min-w-0 sm:min-w-[200px] max-w-[340px] 2xl:max-w-[420px] h-10 px-4 rounded-xl bg-[#141210] border border-[#26201a] hover:border-[#3d3126] flex items-center justify-between text-xs text-[#857e76] transition-colors"
            >
              <span className="flex items-center gap-2.5 truncate">
                <Search className="w-3.5 h-3.5 text-[#857e76] shrink-0" />
                <span className="truncate">Search modules, instruments, or endpoints...</span>
              </span>
              <kbd className="hidden sm:inline-block px-2 py-0.5 rounded-md bg-[#201c19] text-[10px] text-[#d6cfc7] border border-[#2e261f] font-mono shrink-0 ml-2">
                ⌘ + Space
              </kbd>
            </button>

            <div className="flex items-center gap-2.5 shrink-0">
              {participants && participants.length > 0 && (
                <div
                  data-testid="header-institutional-categories"
                  className="hidden lg:flex items-center gap-3 h-9 px-3 rounded-xl bg-gradient-to-r from-[#1c1510] via-[#14110e] to-[#110f0d] border border-[#2f231a] shadow-[inset_0_1px_0_rgba(241,155,101,0.06)] animate-panel-enter"
                >
                  <span className="text-[9.5px] font-semibold uppercase tracking-wider text-[#a89380] border-r border-[#2c241d] pr-2.5 whitespace-nowrap">
                    Institutional Categories
                  </span>
                  {participants.map((p, idx) => (
                    <div
                      key={p.category}
                      className={`flex items-baseline gap-1.5 text-[11px] whitespace-nowrap ${
                        idx > 0 ? "border-l border-[#2c241d] pl-2.5" : ""
                      }`}
                    >
                      <span className="font-semibold text-[#f5f2ef]">{p.category}</span>
                      <span className="text-[9.5px] text-[#8c7a69] hidden 2xl:inline">{p.period}</span>
                      {p.netCr !== null ? (
                        <span
                          className={`font-mono font-semibold tabular-nums ${
                            p.netCr >= 0 ? "text-[#3ee08f]" : "text-[#f26b6b]"
                          }`}
                        >
                          {p.netCr >= 0 ? "+" : ""}₹{p.netCr.toLocaleString()} Cr
                        </span>
                      ) : (
                        <span className="text-[10px] text-[#7d766f]">Awaiting</span>
                      )}
                    </div>
                  ))}
                </div>
              )}

              <span className="hidden xl:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-[#141210] border border-[#26201a] text-[11px] font-medium text-[#2dd4bf]">
                Paper-Only Mode
              </span>

              <div className="hidden sm:flex items-center px-3 py-1.5 rounded-lg bg-[#141210] border border-[#26201a]">
                <StatusIndicator tone={connTone} label={connLabel} />
              </div>

              <button
                type="button"
                onClick={() => void qc.invalidateQueries()}
                aria-label="Refresh data"
                title="Refresh all terminal queries"
                className="h-9 w-9 rounded-lg bg-[#141210] border border-[#26201a] hover:border-[#e07b42]/40 flex items-center justify-center text-[#b5ada5] hover:text-white transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" />
              </button>

              {/* Notifications & Runtime Warnings Popover */}
              <div className="relative">
                <button
                  type="button"
                  onClick={() => {
                    setNotifOpen((o) => !o);
                    setUserMenuOpen(false);
                  }}
                  aria-label="Notifications"
                  className="relative h-9 w-9 rounded-lg bg-[#141210] border border-[#26201a] hover:border-[#e07b42]/40 flex items-center justify-center text-[#b5ada5] hover:text-white transition-colors"
                >
                  <Bell className="w-3.5 h-3.5" />
                  {unreadIncidents > 0 ? (
                    <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-[#e07b42] text-[10px] font-semibold text-white leading-4 text-center tabular-nums">
                      {unreadIncidents}
                    </span>
                  ) : (
                    warningCount > 0 && (
                      <span className="absolute top-2 right-2 h-2 w-2 rounded-full bg-[#fbbf24] ring-2 ring-[#141210]" />
                    )
                  )}
                </button>
                {notifOpen && (
                  <div className="absolute right-0 mt-2 w-80 terminal-panel p-4 shadow-2xl z-30 animate-panel-enter space-y-2.5">
                    {canSeeAlerts && (
                      <div className="pb-3 mb-1 border-b border-white/[0.07] space-y-1.5">
                        <p className="text-xs font-semibold text-[#f5f2ef]">Activity alerts</p>
                        {openIncidents.length === 0 ? (
                          <p className="text-xs text-[#9c948c]">No open alerts in your watchlist.</p>
                        ) : (
                          openIncidents.slice(0, 5).map((i) => (
                            <button
                              key={i.incident_key}
                              type="button"
                              onClick={() => {
                                setNotifOpen(false);
                                navigate("/surveillance?view=alerts");
                              }}
                              className="w-full flex items-center justify-between gap-2 px-2 py-1.5 -mx-2 rounded-lg text-xs hover:bg-white/[0.05]"
                            >
                              <span className="flex items-center gap-2">
                                <span className={`w-1.5 h-1.5 rounded-full ${i.unread_count > 0 ? "bg-[#e07b42]" : "bg-white/20"}`} />
                                <span className="font-semibold text-[#f5f2ef]">{i.symbol}</span>
                                <span className={i.direction === "SELL" ? "text-[#f26b6b]" : "text-[#3ee08f]"}>
                                  {i.direction === "SELL" ? "Selling" : i.direction === "BUY" ? "Buying" : "Activity"}
                                </span>
                              </span>
                              <span className="text-[#9c948c]">{sentence(i.lifecycle_state)}</span>
                            </button>
                          ))
                        )}
                      </div>
                    )}
                    {firedPrices.length > 0 && (
                      <div className="pb-3 mb-1 border-b border-white/[0.07] space-y-1.5">
                        <p className="text-xs font-semibold text-[#f5f2ef]">Price alerts</p>
                        {firedPrices.slice(0, 5).map((a) => (
                          <p key={a.id} className="text-xs text-[#d6cfc7]">
                            <b className="text-[#f5f2ef]">{a.symbol}</b> {alertText(a)}
                          </p>
                        ))}
                        <button
                          type="button"
                          onClick={async () => {
                            setNotifOpen(false);
                            navigate("/terminal?cmd=ALRT");
                            await apiRequest("/global-terminal/alerts/seen", { method: "POST" }).catch(() => undefined);
                            void qc.invalidateQueries({ queryKey: ["global-terminal", "alerts"] });
                          }}
                          className="text-[11px] text-[#f19b65] hover:underline"
                        >
                          Open and mark as read
                        </button>
                      </div>
                    )}
                    <div className="flex items-center justify-between">
                      <p className="text-xs font-semibold text-[#f5f2ef]">System</p>
                      <span className="text-[10px] font-mono text-[#8c857e]">
                        {monHealthQuery.data?.processing_status?.toUpperCase() ?? "UNKNOWN"}
                      </span>
                    </div>
                    {healthQuery.isError ? (
                      <p className="text-xs text-[#f26b6b]">Backend API unreachable.</p>
                    ) : warnings.length === 0 ? (
                      <p className="text-xs text-[#3ee08f]">No system warnings.</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {warnings.map((w) => (
                          <li
                            key={w}
                            className="flex items-center gap-2 text-xs text-[#fde68a] bg-[#fbbf24]/10 border border-[#fbbf24]/20 rounded-lg px-2.5 py-1.5"
                          >
                            <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-[#fbbf24]" />
                            <span className="font-mono text-[11px]">{w}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setNotifOpen(false);
                        navigate("/monitoring");
                      }}
                      className="text-[11px] text-[#f19b65] hover:underline"
                    >
                      Open Pipeline Monitoring
                    </button>
                  </div>
                )}
              </div>

              <button
                type="button"
                onClick={toggleReducedMotion}
                aria-label="Toggle reduced motion"
                title={reducedMotion ? "Animations Disabled (Click to enable)" : "Reduce Motion"}
                className={`h-9 px-2.5 rounded-lg border text-[11px] font-medium transition-colors ${
                  reducedMotion
                    ? "bg-[#e07b42]/15 border-[#e07b42]/40 text-[#f19b65]"
                    : "bg-[#141210] border-[#26201a] text-[#9c948c] hover:text-white"
                }`}
              >
                {reducedMotion ? "Motion: Off" : "Motion: On"}
              </button>

              {/* Workspace / User Menu */}
              <div className="relative">
                <button
                  type="button"
                  onClick={() => {
                    setUserMenuOpen((o) => !o);
                    setNotifOpen(false);
                  }}
                  className="flex items-center gap-2.5 pl-1.5 pr-3 py-1 rounded-xl bg-[#141210] border border-[#26201a] hover:border-[#e07b42]/40 transition-colors"
                >
                  <div className="h-7 w-7 rounded-lg bg-gradient-to-br from-[#eb7b3f] to-[#9a3412] flex items-center justify-center text-white text-xs font-semibold">
                    <UserIcon className="w-3.5 h-3.5" />
                  </div>
                  <div className="text-left leading-tight hidden md:block">
                    <p className="text-xs font-semibold text-[#f5f2ef]">
                      {user?.username ?? "Not logged in"}
                    </p>
                    <p className="text-[10px] text-[#857e76]">
                      {user?.roles?.[0] ?? "No data is shown"}
                    </p>
                  </div>
                  <ChevronDown className="w-3.5 h-3.5 text-[#857e76] hidden md:block" />
                </button>
                {userMenuOpen && (
                  <div className="absolute right-0 mt-2 w-64 terminal-panel p-4 shadow-2xl z-30 animate-panel-enter space-y-3 text-xs">
                    <div>
                      <p className="font-semibold text-[#f5f2ef]">
                        {isAuthenticated ? user?.email : "Open Research Mode"}
                      </p>
                      <p className="text-[11px] text-[#8c857e] mt-0.5">
                        {isAuthenticated
                          ? `Roles: ${user?.roles?.join(", ") || "None"}`
                          : "Authentication disabled in local Docker config"}
                      </p>
                    </div>
                    <div className="border-t border-white/[0.07] pt-2.5 flex flex-col gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setUserMenuOpen(false);
                          navigate("/admin");
                        }}
                        className="text-left px-2 py-1.5 rounded-lg hover:bg-white/[0.05] text-[#d6cfc7]"
                      >
                        Security & Audit Log
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setUserMenuOpen(false);
                          navigate("/settings");
                        }}
                        className="text-left px-2 py-1.5 rounded-lg hover:bg-white/[0.05] text-[#d6cfc7]"
                      >
                        Terminal Preferences
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </header>

          {/* Enhanced Command Palette Modal (Modules, Endpoints, Instruments, Recent) */}
          {searchOpen && (
            <div
              className="fixed inset-0 z-50 bg-black/75 flex items-start justify-center pt-20 p-4"
              onClick={() => setSearchOpen(false)}
            >
              <div
                className="w-full max-w-xl terminal-panel p-4 shadow-2xl animate-panel-enter space-y-3"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="flex items-center gap-2.5 pb-3 border-b border-white/[0.07]">
                  <Search className="w-4 h-4 text-[#e07b42]" />
                  <input
                    autoFocus
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (filteredModules.length === 0) return;
                      if (e.key === "ArrowDown") {
                        e.preventDefault();
                        setSelectedResultIdx((i) => (i + 1) % filteredModules.length);
                      } else if (e.key === "ArrowUp") {
                        e.preventDefault();
                        setSelectedResultIdx((i) => (i - 1 + filteredModules.length) % filteredModules.length);
                      } else if (e.key === "Enter") {
                        e.preventDefault();
                        const chosen = filteredModules[selectedResultIdx];
                        if (chosen) {
                          navigate(chosen.path);
                          setSearchOpen(false);
                          setSearchQuery("");
                        }
                      }
                    }}
                    placeholder="Search modules, API endpoints, or instrument symbols..."
                    className="flex-1 bg-transparent text-sm text-white placeholder:text-[#7d766f] focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setSearchOpen(false)}
                    className="px-2 py-0.5 rounded bg-white/[0.05] text-[10px] font-mono text-[#857e76] hover:text-white"
                  >
                    ESC
                  </button>
                </div>

                <div className="max-h-80 overflow-y-auto space-y-3 pr-1">
                  {!qLower && recentItems.length > 0 && (
                    <div>
                      <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#7d766f] flex items-center gap-1.5">
                        <Clock className="w-3 h-3" /> Recent Workspaces
                      </p>
                      <div className="space-y-1">
                        {recentItems.map((item) => {
                          const Icon = item.icon;
                          return (
                            <button
                              key={`recent-${item.id}`}
                              type="button"
                              onClick={() => {
                                navigate(item.path);
                                setSearchOpen(false);
                              }}
                              className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-xs text-[#d6cfc7] hover:bg-white/[0.06]"
                            >
                              <span className="flex items-center gap-2">
                                <Icon className="w-3.5 h-3.5 text-[#2dd4bf]" />
                                <span>{item.label}</span>
                              </span>
                              <span className="text-[10px] text-[#7d766f]">{item.group}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {trimmedQuery.length >= 2 && hasPermission("market.read") && (
                    <button
                      type="button"
                      onClick={() => {
                        navigate(`/terminal?cmd=${encodeURIComponent(trimmedQuery)}`);
                        setSearchOpen(false);
                        setSearchQuery("");
                      }}
                      className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-xs text-[#f5f2ef] hover:bg-white/[0.06]"
                    >
                      <span>
                        Open <span className="font-mono font-semibold text-[#f19b65] uppercase">{trimmedQuery}</span> in Global Terminal
                      </span>
                      <Terminal className="w-3.5 h-3.5 text-[#8c857e]" />
                    </button>
                  )}

                  {trimmedQuery.length >= 2 && (
                    <div>
                      <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#7d766f]">
                        Live Instrument Lookup
                      </p>
                      {instrumentSearchQ.isLoading ? (
                        <p className="px-3 py-1.5 text-xs text-[#8c857e]">Querying /api/v1/instruments...</p>
                      ) : (instrumentSearchQ.data?.items.length ?? 0) > 0 ? (
                        instrumentSearchQ.data!.items.map((inst) => (
                          <button
                            key={inst.id}
                            type="button"
                            onClick={() => {
                              navigate("/markets");
                              setSearchOpen(false);
                              setSearchQuery("");
                            }}
                            className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-xs text-[#f5f2ef] hover:bg-white/[0.06]"
                          >
                            <span className="font-mono font-semibold text-[#f19b65]">{inst.canonical_symbol}</span>
                            <span className="text-[#8c857e]">{inst.exchange_code}</span>
                          </button>
                        ))
                      ) : (
                        <p className="px-3 py-1.5 text-xs text-[#7d766f]">
                          No persisted instruments matching &ldquo;{trimmedQuery}&rdquo; (DB total: {instrumentSearchQ.data?.total ?? 0}).
                        </p>
                      )}
                    </div>
                  )}

                  {matchingEndpoints.length > 0 && (
                    <div>
                      <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#7d766f] flex items-center gap-1.5">
                        <Terminal className="w-3 h-3" /> API Endpoint Directory
                      </p>
                      <div className="space-y-1">
                        {matchingEndpoints.map((ep) => (
                          <button
                            key={`${ep.path}-${ep.endpoint}`}
                            type="button"
                            onClick={() => {
                              navigate(ep.path);
                              setSearchOpen(false);
                              setSearchQuery("");
                            }}
                            className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-xs hover:bg-white/[0.06]"
                          >
                            <code className="text-[11px] text-[#2dd4bf] font-mono">{ep.endpoint}</code>
                            <span className="text-[10px] text-[#857e76]">{ep.moduleLabel}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#7d766f]">
                      Terminal Modules
                    </p>
                    <div className="space-y-1">
                      {filteredModules.map((item, idx) => {
                        const Icon = item.icon;
                        const activeKbd = idx === selectedResultIdx;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onMouseEnter={() => setSelectedResultIdx(idx)}
                            onClick={() => {
                              navigate(item.path);
                              setSearchOpen(false);
                              setSearchQuery("");
                            }}
                            className={`w-full flex items-center justify-between gap-3 px-3 py-2 rounded-lg text-xs transition-colors ${
                              activeKbd
                                ? "bg-[#e07b42]/15 text-white border border-[#e07b42]/35"
                                : "text-[#d6cfc7] hover:bg-white/[0.06] hover:text-white border border-transparent"
                            }`}
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <Icon className="w-3.5 h-3.5 text-[#e07b42] shrink-0" />
                              <span className="text-left min-w-0">
                                <span className="font-medium block truncate">{item.label}</span>
                                <span className="text-[10px] text-[#7d766f] block truncate">{item.description}</span>
                              </span>
                            </span>
                            <span className="text-[10px] text-[#857e76] shrink-0">{item.group}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Main Content Route Area */}
          <main
            className={`flex-1 min-w-0 overflow-y-auto overflow-x-hidden ${
              location.pathname === "/institutional-flow" ? "p-2.5 sm:p-3" : "p-5 sm:p-6"
            }`}
          >
            <RouteErrorBoundary routeKey={location.pathname}>
              <PageTransition key={location.pathname}>
                <Outlet />
              </PageTransition>
            </RouteErrorBoundary>
          </main>
        </div>
      </div>
    </div>
  );
};
