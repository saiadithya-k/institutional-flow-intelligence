import React from "react";

export interface TabOption {
  id: string;
  label: string;
  count?: number;
}

export const Tabs: React.FC<{
  tabs: TabOption[];
  activeTab: string;
  onChange: (id: string) => void;
}> = ({ tabs, activeTab, onChange }) => (
  <div className="inline-flex flex-wrap items-center gap-1 p-1 rounded-xl bg-[#0e0c0b] border border-white/[0.07]">
    {tabs.map((tab) => {
      const active = tab.id === activeTab;
      return (
        <button
          key={tab.id}
          type="button"
          onClick={() => onChange(tab.id)}
          className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all duration-150 flex items-center gap-2 ${
            active
              ? "bg-[#221e1a] text-white border border-white/[0.09] shadow-sm"
              : "text-[#8c857e] hover:text-[#f5f2ef] border border-transparent"
          }`}
        >
          <span>{tab.label}</span>
          {tab.count !== undefined && (
            <span
              className={`px-1.5 py-0.2 rounded text-[10px] tabular-nums ${
                active ? "bg-[#e07b42]/20 text-[#f19b65]" : "bg-white/[0.05] text-[#857e76]"
              }`}
            >
              {tab.count}
            </span>
          )}
        </button>
      );
    })}
  </div>
);
