import React from "react";
import { DynamicMetricValue } from "@/lib/motion";

interface MetricCardProps {
  label: string;
  value: string | number;
  numericValue?: number | null;
  subtext?: string;
  tone?: "default" | "positive" | "negative" | "warning" | "accent" | "cyan";
  loading?: boolean;
  icon?: React.ReactNode;
}

const VALUE_TONE: Record<NonNullable<MetricCardProps["tone"]>, string> = {
  default: "text-[#f5f2ef]",
  positive: "text-[#3ee08f]",
  negative: "text-[#f26b6b]",
  warning: "text-[#fbbf24]",
  accent: "text-[#f19b65]",
  cyan: "text-[#2dd4bf]",
};

export const MetricCard: React.FC<MetricCardProps> = ({
  label,
  value,
  numericValue,
  subtext,
  tone = "default",
  loading = false,
  icon,
}) => {
  return (
    <div className="terminal-surface-elevated p-4 transition-colors duration-150 hover:border-white/[0.14]">
      <div className="flex items-center justify-between gap-2 mb-1.5">
        <span className="text-[11px] font-medium uppercase tracking-wider text-[#8c857e]">{label}</span>
        {icon && <span className="text-[#857e76]">{icon}</span>}
      </div>
      {loading ? (
        <div className="h-7 w-24 rounded-md bg-white/[0.06] animate-pulse" />
      ) : (
        <div className={`text-xl font-semibold tracking-tight ${VALUE_TONE[tone]}`}>
          <DynamicMetricValue value={value} numericValue={numericValue} />
        </div>
      )}
      {subtext && <p className="mt-1 text-[11px] text-[#7d766f] tabular-nums truncate">{subtext}</p>}
    </div>
  );
};
