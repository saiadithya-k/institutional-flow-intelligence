import React from "react";
import { AlertTriangle, Database, HelpCircle, Lock, ServerCrash, ShieldAlert } from "lucide-react";

export type DataStateKind = "zero" | "no_records" | "unavailable" | "permission_denied" | "unverified";

export const LoadingSkeleton: React.FC<{ lines?: number }> = ({ lines = 3 }) => (
  <div className="space-y-2.5 animate-pulse" aria-label="Loading">
    {Array.from({ length: lines }).map((_, idx) => (
      <div key={idx} className="h-4 rounded-lg bg-white/[0.05] w-full" />
    ))}
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  kind?: "zero" | "no_records" | "unverified";
  action?: React.ReactNode;
}> = ({ title, description, kind = "no_records", action }) => {
  const badgeText =
    kind === "zero" ? "ZERO COUNT" : kind === "unverified" ? "DATA NOT VERIFIED" : "NO RECORDS";
  const badgeColor =
    kind === "unverified"
      ? "text-[#fbbf24] bg-[#fbbf24]/10 border-[#fbbf24]/25"
      : "text-[#9c948c] bg-white/[0.04] border-white/[0.08]";

  return (
    <div className="rounded-xl border border-dashed border-white/[0.09] bg-white/[0.015] p-6 text-center space-y-2">
      <div className="flex items-center justify-center gap-2">
        {kind === "unverified" ? (
          <ShieldAlert className="w-5 h-5 text-[#fbbf24]" />
        ) : kind === "zero" ? (
          <HelpCircle className="w-5 h-5 text-[#857e76]" />
        ) : (
          <Database className="w-5 h-5 text-[#857e76]" />
        )}
        <span className={`text-[10px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded border ${badgeColor}`}>
          {badgeText}
        </span>
      </div>
      <p className="text-sm font-medium text-[#f5f2ef]">{title}</p>
      <p className="text-xs text-[#9c948c] max-w-md mx-auto leading-relaxed">{description}</p>
      {action && <div className="pt-2">{action}</div>}
    </div>
  );
};

export const ErrorState: React.FC<{
  title?: string;
  message: string;
  isUnavailable?: boolean;
}> = ({ title, message, isUnavailable = false }) => (
  <div className="rounded-xl border border-[#f26b6b]/30 bg-[#f26b6b]/10 p-4 flex items-start gap-3">
    {isUnavailable ? (
      <ServerCrash className="w-5 h-5 text-[#f26b6b] shrink-0 mt-0.5" />
    ) : (
      <AlertTriangle className="w-5 h-5 text-[#f26b6b] shrink-0 mt-0.5" />
    )}
    <div>
      <p className="text-sm font-medium text-[#fecaca]">
        {title || (isUnavailable ? "API Service Unavailable" : "Request Error")}
      </p>
      <p className="text-xs text-[#fca5a5]/85 mt-0.5">{message}</p>
    </div>
  </div>
);

export const AccessDeniedState: React.FC<{ requiredPermission?: string }> = ({ requiredPermission }) => (
  <div className="rounded-xl border border-[#fbbf24]/30 bg-[#fbbf24]/10 p-6 text-center">
    <Lock className="w-6 h-6 text-[#fbbf24] mx-auto mb-2" />
    <p className="text-sm font-medium text-[#fde68a]">Permission Denied</p>
    <p className="text-xs text-[#fcd34d]/80 mt-1">
      {requiredPermission
        ? `Your active profile does not hold the required permission (${requiredPermission}).`
        : "Your current role does not permit access to this module."}
    </p>
  </div>
);
