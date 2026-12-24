import React from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Lock, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { useAuth } from "@/features/auth/AuthContext";
import { formatLatencyMs, formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import { PlatformHealthResponse, RiskHealthResponse, SystemInfoResponse } from "@/types/api";

export const SettingsPage: React.FC = () => {
  const { user, isAuthenticated, reducedMotion, toggleReducedMotion } = useAuth();

  const healthQ = useQuery({
    queryKey: ["platform-health"],
    queryFn: ({ signal }) => apiRequest<PlatformHealthResponse>("/health", { signal, skipAuth: true }),
  });

  const sysInfoQ = useQuery({
    queryKey: ["system-info"],
    queryFn: ({ signal }) => apiRequest<SystemInfoResponse>("/system/info", { signal }),
  });

  const riskHealthQ = useQuery({
    queryKey: ["risk-health"],
    queryFn: ({ signal }) => apiRequest<RiskHealthResponse>("/risk/health", { signal }),
  });

  const env = sysInfoQ.data?.environment ?? healthQ.data?.application.environment ?? "development";
  const isLocalOwnerMode = isAuthenticated && user?.user_id === "00000000-0000-0000-0000-000000000002";

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Terminal Settings, Diagnostics & Security Audit"
        subtitle="Motion preferences, backend connectivity diagnostics, session verification & local-dev auth isolation"
        action={<Badge tone="cyan">F1-R2 Workstation</Badge>}
      />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard
          label="API Connectivity"
          value={healthQ.isError ? "OFFLINE" : (healthQ.data?.status ?? "—").toUpperCase()}
          tone={healthQ.isError ? "negative" : "positive"}
        />
        <MetricCard label="TimescaleDB" value={formatLatencyMs(healthQ.data?.dependencies.database.latency_ms)} tone="cyan" />
        <MetricCard label="Redis Latency" value={formatLatencyMs(healthQ.data?.dependencies.redis.latency_ms)} tone="accent" />
        <MetricCard
          label="Paper-Only Guard"
          value={riskHealthQ.data?.live_trading_enabled ? "LIVE" : "SAFE (OFF)"}
          subtext={`Python ${sysInfoQ.data?.python_version ?? "3.12"}`}
          tone="positive"
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <div className="lg:col-span-6 terminal-panel p-5 space-y-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c]">
            Workspace & Accessibility Preferences
          </h3>

          <div className="flex items-center justify-between gap-4 py-2 border-b border-white/[0.06]">
            <div>
              <p className="text-sm font-medium text-[#f5f2ef]">Reduce Motion & Cinematic Effects</p>
              <p className="text-xs text-[#9c948c] mt-0.5">
                Disables panel transitions, chart path draw, drawer slides & numeric pulse highlights. Honors OS{" "}
                <code className="font-mono text-[#d6cfc7]">prefers-reduced-motion</code>.
              </p>
            </div>
            <Button variant={reducedMotion ? "primary" : "secondary"} size="sm" onClick={toggleReducedMotion}>
              {reducedMotion ? "Reduced Motion: ON" : "Reduced Motion: OFF"}
            </Button>
          </div>

          <div className="space-y-2 text-xs">
            <p className="font-semibold text-[#f5f2ef]">Backend Service Metadata</p>
            <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-3.5 space-y-1.5 font-mono">
              <div className="flex justify-between"><span className="text-[#8c857e]">Deployment Env</span><span className="text-[#2dd4bf]">{env}</span></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">API Prefix</span><span>{sysInfoQ.data?.api_prefix ?? "/api/v1"}</span></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Paper / Live Trading</span><span>{String(sysInfoQ.data?.trading_modes.paper_trading_enabled ?? true)} / {String(sysInfoQ.data?.trading_modes.live_trading_enabled ?? false)}</span></div>
              <div className="flex justify-between"><span className="text-[#8c857e]">Last Health Check</span><span>{formatTimestamp(healthQ.data?.timestamp)}</span></div>
            </div>
          </div>
        </div>

        <div className="lg:col-span-6 terminal-panel p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9c948c] flex items-center gap-1.5">
              <ShieldCheck className="w-4 h-4 text-[#3ee08f]" /> Authentication & Session Boundary Audit
            </h3>
            <Badge tone={isLocalOwnerMode ? "warning" : "positive"}>
              {isLocalOwnerMode ? "AUTH_ENABLED=false (Dev)" : "JWT Enforced"}
            </Badge>
          </div>

          <div className="rounded-xl bg-[#0b0a09] border border-white/[0.06] p-3.5 space-y-1.5 text-xs font-mono">
            <div className="flex justify-between"><span className="text-[#8c857e]">Principal</span><span className="text-[#f19b65]">{user?.username ?? "Unauthenticated"}</span></div>
            <div className="flex justify-between"><span className="text-[#8c857e]">Roles</span><span>{user?.roles?.join(", ") || "—"}</span></div>
            <div className="flex justify-between"><span className="text-[#8c857e]">Permissions Granted</span><span>{user?.permissions?.length ?? 0}</span></div>
          </div>

          {isLocalOwnerMode && (
            <div className="rounded-xl border border-[#fbbf24]/30 bg-[#fbbf24]/10 p-3.5 text-xs space-y-1.5 text-[#fde68a]">
              <div className="flex items-center gap-2 font-semibold">
                <AlertTriangle className="w-4 h-4 text-[#fbbf24] shrink-0" />
                <span>Local Development Isolation Advisory</span>
              </div>
              <p className="text-[11px] leading-relaxed text-[#fcd34d]/90">
                <code className="font-mono">AUTH_ENABLED=false</code> resolves local requests as{" "}
                <code className="font-mono">ifi_owner (SUPER_ADMIN)</code> when <code className="font-mono">APP_ENV != production</code>. Ensure Docker port <code className="font-mono">8000</code> stays host-local / firewall-isolated and never expose this dev mode on shared networks.
              </p>
            </div>
          )}

          <div className="rounded-xl border border-white/[0.07] bg-[#141210] px-3.5 py-2.5 flex items-center gap-2 text-xs text-[#9c948c]">
            <Lock className="w-3.5 h-3.5 text-[#2dd4bf] shrink-0" />
            <span>Production builds enforce Bearer JWT verification and RBAC deny-by-default permissions.</span>
          </div>
        </div>
      </div>
    </div>
  );
};
