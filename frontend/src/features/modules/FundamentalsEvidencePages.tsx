import React from "react";
import { useQuery } from "@tanstack/react-query";
import { FileSearch, Landmark } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { DataTable } from "@/components/ui/DataTable";
import { MetricCard } from "@/components/ui/MetricCard";
import { SectionHeader } from "@/components/ui/SectionHeader";
import { EmptyState, ErrorState } from "@/components/ui/StatePanels";
import { apiRequest } from "@/services/apiClient";
import { ApiError } from "@/types/api";

interface ParsedListResult {
  items: Array<Record<string, unknown>>;
  unexpectedStructure: boolean;
}

function parseListResponse(raw: unknown): ParsedListResult {
  if (raw === undefined || raw === null) {
    return { items: [], unexpectedStructure: false };
  }
  if (Array.isArray(raw)) {
    const objects = raw.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object" && !Array.isArray(item));
    return { items: objects, unexpectedStructure: objects.length !== raw.length };
  }
  if (typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const candidate = Array.isArray(obj.items) ? obj.items : Array.isArray(obj.managers) ? obj.managers : null;
    if (candidate !== null) {
      const objects = candidate.filter(
        (item): item is Record<string, unknown> => Boolean(item) && typeof item === "object" && !Array.isArray(item)
      );
      return { items: objects, unexpectedStructure: objects.length !== candidate.length };
    }
    return { items: [], unexpectedStructure: true };
  }
  return { items: [], unexpectedStructure: true };
}

interface ParsedEvidenceSummary {
  totalDocuments: number;
  extractedDocuments: number;
  failedDocuments: number;
  unexpectedStructure: boolean;
}

function parseEvidenceSummary(raw: unknown): ParsedEvidenceSummary {
  if (raw === undefined || raw === null) {
    return { totalDocuments: 0, extractedDocuments: 0, failedDocuments: 0, unexpectedStructure: false };
  }
  if (typeof raw !== "object" || Array.isArray(raw)) {
    return { totalDocuments: 0, extractedDocuments: 0, failedDocuments: 0, unexpectedStructure: true };
  }
  const obj = raw as Record<string, unknown>;
  const hasKnownKey =
    "total_documents" in obj || "extracted_documents" in obj || "failed_documents" in obj;
  const safeInt = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  return {
    totalDocuments: safeInt(obj.total_documents),
    extractedDocuments: safeInt(obj.extracted_documents),
    failedDocuments: safeInt(obj.failed_documents),
    unexpectedStructure: Object.keys(obj).length > 0 && !hasKnownKey,
  };
}

export const FundamentalsPage: React.FC = () => {
  const healthQ = useQuery({
    queryKey: ["fundamentals-health"],
    queryFn: ({ signal }) => apiRequest<{ status?: string; module?: string; version?: string }>("/fundamentals/health", { signal }),
  });

  const llmQ = useQuery({
    queryKey: ["fundamentals-llm-health"],
    queryFn: ({ signal }) =>
      apiRequest<{ provider_code?: string; model_name?: string; available?: boolean; message?: string }>(
        "/fundamentals/llm/health",
        { signal }
      ),
  });

  const companiesQ = useQuery({
    queryKey: ["fundamentals-companies"],
    queryFn: ({ signal }) => apiRequest<unknown>("/fundamentals/companies", { signal }),
  });

  const secQ = useQuery({
    queryKey: ["sec-companies"],
    queryFn: ({ signal }) => apiRequest<{ items?: Array<Record<string, unknown>>; total?: number }>("/sec/companies", { signal }),
  });

  const parsedCompanies = parseListResponse(companiesQ.data);
  const secRows = Array.isArray(secQ.data?.items) ? secQ.data.items : [];
  const rows = [...parsedCompanies.items, ...secRows];
  const llmAvailable = Boolean(llmQ.data?.available);

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Fundamentals and SEC filings"
        subtitle="Which companies have reported figures loaded. Open Stock Intelligence to see them judged."
        action={<Badge tone="positive">{healthQ.data?.status ?? "checking"}</Badge>}
      />

      {(healthQ.isError || companiesQ.isError) && (
        <ErrorState
          isUnavailable={
            (healthQ.error instanceof ApiError && healthQ.error.isNetworkError) ||
            (companiesQ.error instanceof ApiError && companiesQ.error.isNetworkError)
          }
          message={
            (companiesQ.error instanceof Error ? companiesQ.error.message : null) ||
            (healthQ.error instanceof Error ? healthQ.error.message : "Failed to query /api/v1/fundamentals endpoints.")
          }
        />
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard label="Module Version" value={healthQ.data?.version ?? "—"} icon={<Landmark className="w-4 h-4" />} loading={healthQ.isLoading} />
        <MetricCard label="Manual company records" value={parsedCompanies.items.length} tone={parsedCompanies.items.length ? "positive" : "warning"} loading={companiesQ.isLoading} />
        <MetricCard label="Companies with SEC data" value={secQ.data?.total ?? 0} tone={secQ.data?.total ? "cyan" : "warning"} loading={secQ.isLoading} />
        <MetricCard
          label="Local AI (optional)"
          value={llmQ.data ? (llmAvailable ? "On" : "Off") : "—"}
          subtext={llmQ.data?.model_name ? `${llmQ.data.provider_code ?? "ollama"} · ${llmQ.data.model_name}` : undefined}
          tone={llmAvailable ? "positive" : "warning"}
          loading={llmQ.isLoading}
        />
      </div>

      <DataTable
        columns={[
          { key: "sym", header: "Company / Symbol", render: (r) => <span className="font-mono text-[#f19b65]">{String(r.company_name ?? r.symbol ?? "—")}</span> },
          { key: "sec", header: "Sector", render: (r) => <span>{String(r.sector ?? r.sic_description ?? "—")}</span> },
          { key: "src", header: "Source", render: (r) => <span>{r.cik ? `SEC, CIK ${String(r.cik)}` : "Manual record"}</span> },
        ]}
        rows={rows}
        rowKey={(r, idx) => String(r.id ?? r.cik ?? r.symbol ?? `company-${idx}`)}
        loading={companiesQ.isLoading || secQ.isLoading}
        emptyKind="zero"
        emptyTitle="No company figures loaded yet"
        emptyDescription="Set SEC_EDGAR_ENABLED=true with your contact email in .env. Figures for the US stocks in the list then load once a day."
      />
    </div>
  );
};

export const EvidencePage: React.FC = () => {
  const summaryQ = useQuery({
    queryKey: ["evidence-summary"],
    queryFn: ({ signal }) => apiRequest<unknown>("/fundamentals/evidence/summary", { signal }),
  });

  const managersQ = useQuery({
    queryKey: ["sec-13f-managers"],
    queryFn: ({ signal }) => apiRequest<unknown>("/sec/ownership/13f/managers", { signal }),
  });

  const summary = parseEvidenceSummary(summaryQ.data);
  const managersResult = parseListResponse(managersQ.data);
  const hasAnyError = summaryQ.isError || managersQ.isError;
  const isNetworkDown =
    (summaryQ.error instanceof ApiError && summaryQ.error.isNetworkError) ||
    (managersQ.error instanceof ApiError && managersQ.error.isNetworkError);
  const combinedErrorMsg =
    (managersQ.error instanceof Error ? managersQ.error.message : null) ||
    (summaryQ.error instanceof Error ? summaryQ.error.message : null) ||
    "Failed to fetch evidence summary or 13F ownership endpoints.";

  return (
    <div className="space-y-5">
      <SectionHeader
        title="Evidence and 13F managers"
        subtitle="Filing documents that were read, and the fund managers who report holdings to the SEC"
        action={hasAnyError ? <Badge tone="negative">Endpoint Error</Badge> : undefined}
      />

      {hasAnyError && (
        <ErrorState
          title={isNetworkDown ? "Evidence Endpoints Unreachable" : "Evidence Request Failed"}
          isUnavailable={isNetworkDown}
          message={combinedErrorMsg}
        />
      )}

      {(summary.unexpectedStructure || managersResult.unexpectedStructure) && !hasAnyError && (
        <EmptyState
          kind="unverified"
          title="Unexpected Response Format Received"
          description="One of the evidence endpoints returned an unexpected schema shape. Raw structure was rejected safely without rendering fabricated records."
        />
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MetricCard
          label="Total Documents"
          value={summary.totalDocuments}
          numericValue={summary.totalDocuments}
          icon={<FileSearch className="w-4 h-4" />}
          loading={summaryQ.isLoading}
        />
        <MetricCard
          label="Extracted"
          value={summary.extractedDocuments}
          numericValue={summary.extractedDocuments}
          tone="positive"
          loading={summaryQ.isLoading}
        />
        <MetricCard
          label="Extraction Failures"
          value={summary.failedDocuments}
          numericValue={summary.failedDocuments}
          tone={summary.failedDocuments > 0 ? "negative" : "positive"}
          loading={summaryQ.isLoading}
        />
        <MetricCard
          label="13F Managers"
          value={managersResult.items.length}
          numericValue={managersResult.items.length}
          loading={managersQ.isLoading}
        />
      </div>

      <DataTable
        columns={[
          { key: "mgr", header: "13F Manager", render: (r) => <span>{String(r.manager_name ?? r.name ?? "—")}</span> },
          { key: "cik", header: "CIK", render: (r) => <span className="font-mono">{String(r.cik ?? "—")}</span> },
        ]}
        rows={managersResult.items}
        rowKey={(r, idx) => String(r.cik ?? r.manager_name ?? `mgr-${idx}`)}
        loading={managersQ.isLoading}
        emptyKind="zero"
        emptyTitle="0 Evidence Documents & 0 13F Managers Ingested"
        emptyDescription="Zero extracted filing documents or SEC 13F ownership managers currently persisted in database."
      />
    </div>
  );
};
