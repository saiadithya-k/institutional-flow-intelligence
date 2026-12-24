import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { PlugZap } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { ColumnDef, DataTable } from "@/components/ui/DataTable";
import { DrawerPanel } from "@/components/ui/DrawerPanel";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { ErrorState } from "@/components/ui/StatePanels";
import { apiRequest } from "@/services/apiClient";
import { EntitlementItem, InstrumentProviderItem } from "@/types/api";

export const ProvidersPage: React.FC = () => {
  const [selected, setSelected] = useState<EntitlementItem | null>(null);

  const entitlementsQ = useQuery({
    queryKey: ["entitlements"],
    queryFn: ({ signal }) => apiRequest<{ items: EntitlementItem[]; total?: number }>("/entitlements", { signal }),
  });

  const instProvidersQ = useQuery({
    queryKey: ["instruments-providers"],
    queryFn: ({ signal }) => apiRequest<InstrumentProviderItem[]>("/instruments/providers", { signal }),
  });

  const fxQ = useQuery({
    queryKey: ["fx-providers"],
    queryFn: ({ signal }) => apiRequest<{ registered_provider?: { provider_name?: string } }>("/fx/providers", { signal }),
  });

  const macroQ = useQuery({
    queryKey: ["macro-providers"],
    queryFn: ({ signal }) => apiRequest<{ registered_provider?: { is_enabled?: boolean } }>("/macro/providers", { signal }),
  });

  const secQ = useQuery({
    queryKey: ["sec-health"],
    queryFn: ({ signal }) => apiRequest<{ enabled?: boolean }>("/sec/health", { signal }),
  });

  const items = Array.isArray(entitlementsQ.data?.items) ? entitlementsQ.data!.items : [];
  const approvedCount = items.filter((p) => p.authorization_status === "APPROVED").length;
  const enabledAdapters = (Array.isArray(instProvidersQ.data) ? instProvidersQ.data : []).filter((p) => p.is_enabled).length;

  const cols: ColumnDef<EntitlementItem>[] = [
    { key: "code", header: "Provider", render: (r) => <span className="font-mono font-semibold text-[#f19b65]">{r.provider_code}</span> },
    { key: "name", header: "Entitlement", render: (r) => <span>{r.entitlement_name}</span> },
    { key: "scope", header: "Scope", render: (r) => <Badge tone={r.access_scope === "PERSONAL" ? "warning" : r.access_scope === "PUBLIC" ? "cyan" : "neutral"}>{r.access_scope}</Badge> },
    {
      key: "auth",
      header: "Authorization",
      render: (r) => <Badge tone={r.authorization_status === "APPROVED" ? "positive" : "warning"}>{r.authorization_status}</Badge>,
    },
    { key: "cls", header: "Classification", render: (r) => <span className="text-[#9c948c] text-[11px]">{r.data_classification}</span> },
    {
      key: "paper",
      header: "Paper Allowed",
      align: "right",
      render: (r) => <Badge tone={r.allowed_paper_trading ? "positive" : "negative"}>{r.allowed_paper_trading ? "YES" : "NO"}</Badge>,
    },
  ];

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Data Providers & Entitlement Control"
        subtitle="Centralized compliance permissions matrix, Personal vs TEAM scope isolation & feed adapter health"
        action={<Badge tone="accent">{approvedCount}/{items.length} Approved</Badge>}
      />

      {entitlementsQ.isError && <ErrorState message="Failed to query /api/v1/entitlements." />}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Seeded Providers" value={items.length} icon={<PlugZap className="w-4 h-4" />} />
        <MetricCard label="Approved Scopes" value={approvedCount} tone="positive" />
        <MetricCard label="Enabled Market Adapters" value={`${enabledAdapters}/${Array.isArray(instProvidersQ.data) ? instProvidersQ.data.length : 0}`} tone="cyan" />
        <MetricCard
          label="FX / Macro / SEC"
          value={fxQ.data?.registered_provider ? "FX READY" : "OFF"}
          subtext={`FRED: ${macroQ.data?.registered_provider?.is_enabled ? "ON" : "OFF"} · SEC: ${secQ.data?.enabled ? "ON" : "OFF"}`}
          tone="accent"
        />
      </div>

      <DataTable
        columns={cols}
        rows={items}
        rowKey={(r) => r.provider_code}
        loading={entitlementsQ.isLoading}
        onRowClick={setSelected}
        selectedKey={selected?.provider_code}
      />

      <DrawerPanel
        open={Boolean(selected)}
        title={selected?.provider_code ?? ""}
        subtitle={selected?.entitlement_name}
        onClose={() => setSelected(null)}
      >
        {selected && (
          <pre className="text-xs font-mono text-[#d6cfc7] bg-[#0b0a09] p-4 rounded-xl border border-white/[0.06] overflow-x-auto">
            {JSON.stringify(selected, null, 2)}
          </pre>
        )}
      </DrawerPanel>
    </div>
  );
};
