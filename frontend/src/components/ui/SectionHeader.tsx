import React from "react";

interface SectionHeaderProps {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
}

export const SectionHeader: React.FC<SectionHeaderProps> = ({ title, subtitle, action }) => (
  <div className="flex flex-wrap items-center justify-between gap-3 pb-3.5 border-b border-white/[0.07]">
    <div className="min-w-0">
      <h2 className="text-base font-semibold tracking-tight text-[#f5f3f0]">{title}</h2>
      {subtitle && <p className="text-xs text-[#9c968e] mt-0.5">{subtitle}</p>}
    </div>
    {action && <div className="shrink-0 max-w-full">{action}</div>}
  </div>
);
