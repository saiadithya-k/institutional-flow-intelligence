import React from "react";

export type StatusTone = "healthy" | "degraded" | "offline" | "warning" | "neutral";

const DOT_CLASSES: Record<StatusTone, string> = {
  healthy: "bg-[#3ee08f] shadow-[0_0_8px_rgba(62,224,143,0.7)]",
  degraded: "bg-[#fbbf24] shadow-[0_0_8px_rgba(251,191,36,0.6)]",
  warning: "bg-[#fbbf24]",
  offline: "bg-[#f26b6b] shadow-[0_0_8px_rgba(242,107,107,0.65)]",
  neutral: "bg-[#857e76]",
};

interface StatusIndicatorProps {
  tone: StatusTone;
  label: string;
}

export const StatusIndicator: React.FC<StatusIndicatorProps> = ({ tone, label }) => {
  const pulse = tone === "healthy" || tone === "degraded";
  return (
    <span className="inline-flex items-center gap-2 text-xs text-[#d6cfc7] font-medium">
      <span className="relative inline-flex h-2 w-2 items-center justify-center" aria-hidden="true">
        {pulse && (
          <span
            className={`absolute inset-0 rounded-full animate-status-ping ${
              tone === "healthy" ? "bg-[#3ee08f]" : "bg-[#fbbf24]"
            }`}
          />
        )}
        <span className={`relative h-2 w-2 rounded-full ${DOT_CLASSES[tone]}`} />
      </span>
      <span>{label}</span>
    </span>
  );
};
