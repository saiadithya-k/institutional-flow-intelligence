import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { useAuth } from "@/features/auth/AuthContext";
import { formatTimestamp } from "@/lib/format";
import { apiRequest } from "@/services/apiClient";
import { AdminAuditLogItem, RiskHealthResponse } from "@/types/api";

export const AdminPage: React.FC = () => {
  const { user } = useAuth();
  const [selectedLog, setSelectedLog] = useState<AdminAuditLogItem | null>(null);

  const logsQ = useQuery({
    queryKey: ["admin-audit-logs"],
    queryFn: ({ signal }) => apiRequest<{ items: AdminAuditLogItem[]; total?: number }>("/admin/audit-logs?limit=50", { signal }),
  });

  const riskHealthQ = useQuery({
    queryKey: ["risk-health"],
    queryFn: ({ signal }) => apiRequest<RiskHealthResponse>("/risk/health", { signal }),
  });

  const logs = logsQ.data?.items ?? [];

  const cols: ColumnDef<AdminAuditLogItem>[] = [
    { key: "evt", header: "Event Type", render: (r) => <span className="font-mono text-[#f19b65]">{r.event_type}</span> },
    {
      key: "out",
      header: "Outcome",
      render: (r) => <Badge tone={r.outcome === "success" || r.outcome === "allowed" ? "positive" : "negative"}>{r.outcome}</Badge>,
    },
    { key: "actor", header: "Actor ID", render: (r) => <span className="font-mono text-[11px] text-[#9c948c]">{r.actor_user_id ?? "—"}</span> },
    { key: "ts", header: "Timestamp", align: "right", render: (r) => <span>{formatTimestamp(r.created_at)}</span> },
  ];

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Security & Administration"
        subtitle="Active workspace principal permissions, immutable security audit events & live-trading enforcement"
        action={<Badge tone="cyan">{user?.roles?.[0] ?? "LOCAL_OWNER"}</Badge>}
      />

      {logsQ.isError && <ErrorState message="Unable to load /api/v1/admin/audit-logs." />}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Active Principal" value={user?.username ?? "ifi_owner"} icon={<ShieldCheck className="w-4 h-4" />} />
        <MetricCard label="Active Permissions" value={user?.permissions?.length ?? 0} tone="accent" />
        <MetricCard label="Live Execution" value={riskHealthQ.data?.live_trading_enabled ? "ENABLED" : "BLOCKED"} tone="positive" />
        <MetricCard label="Audit Log Events" value={logs.length} numericValue={logs.length} />
      </div>

      <div className="terminal-panel p-4">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-[#8c857e] mb-2">
          Granted Scope Permissions ({user?.permissions?.length ?? 0})
        </p>
        <div className="flex flex-wrap gap-1.5">
          {(user?.permissions ?? []).map((p) => (
            <span key={p} className="px-2 py-0.5 rounded bg-white/[0.04] border border-white/[0.07] font-mono text-[11px] text-[#d6cfc7]">
              {p}
            </span>
          ))}
        </div>
      </div>

      <DataTable
        columns={cols}
        rows={logs}
        rowKey={(r) => r.audit_id}
        loading={logsQ.isLoading}
        onRowClick={setSelectedLog}
        selectedKey={selectedLog?.audit_id}
        emptyKind="zero"
        emptyTitle="0 Security Audit Events"
        emptyDescription="Audit log table returned 0 records."
      />

      <DrawerPanel
        open={Boolean(selectedLog)}
        title={selectedLog?.event_type ?? ""}
        subtitle={formatTimestamp(selectedLog?.created_at)}
        onClose={() => setSelectedLog(null)}
      >
        {selectedLog && (
          <pre className="text-xs font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.06] overflow-x-auto">
            {JSON.stringify(selectedLog, null, 2)}
          </pre>
        )}
      </DrawerPanel>
    </div>
  );
};
