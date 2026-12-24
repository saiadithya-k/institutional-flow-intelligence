import React from "react";

type BadgeTone = "neutral" | "accent" | "cyan" | "positive" | "negative" | "warning";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-[#24201c] text-[#d6d0c8] border-[#342c24]",
  accent: "bg-[#e07b42]/15 text-[#f19b65] border-[#e07b42]/30",
  cyan: "bg-[#2dd4bf]/10 text-[#2dd4bf] border-[#2dd4bf]/30",
  positive: "bg-[#3ee08f]/10 text-[#3ee08f] border-[#3ee08f]/25",
  negative: "bg-[#f87171]/10 text-[#f87171] border-[#f87171]/25",
  warning: "bg-[#fbbf24]/10 text-[#fbbf24] border-[#fbbf24]/25",
};

interface BadgeProps {
  tone?: BadgeTone;
  children: React.ReactNode;
  className?: string;
}

export const Badge: React.FC<BadgeProps> = ({ tone = "neutral", children, className = "" }) => (
  <span
    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium uppercase tracking-wide border ${TONE_CLASSES[tone]} ${className}`}
  >
    {children}
  </span>
);
