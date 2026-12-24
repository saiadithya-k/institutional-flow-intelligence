import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface CustomSelectOption {
  value: string;
  label: string;
  hint?: string;
}

interface CustomSelectProps {
  ariaLabel: string;
  prefix?: string;
  value: string;
  options: CustomSelectOption[];
  onChange: (value: string) => void;
  className?: string;
  roundedFull?: boolean;
}

export const CustomSelect: React.FC<CustomSelectProps> = ({
  ariaLabel,
  prefix,
  value,
  options,
  onChange,
  className = "",
  roundedFull = false,
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onMouseDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onMouseDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onMouseDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const current = options.find((o) => o.value === value) ?? options[0];

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <button
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={`px-3 ${roundedFull ? "h-8 rounded-full bg-[#15120f] px-3.5" : "h-7 rounded-lg bg-[#141210]"} hover:bg-[#1c1713] border text-[11px] flex items-center gap-1.5 transition-all duration-150 ${
          open
            ? "border-[#f49d56]/55 text-[#fff6eb] shadow-[0_0_0_1px_rgba(244,157,86,0.22)]"
            : "border-[#2a231c] hover:border-[#e07b42]/40 text-[#e6d7c7]"
        }`}
      >
        {prefix && <span className="text-[#9e8670] text-[10px]">{prefix}</span>}
        <span className="font-medium text-[#fff4e6] whitespace-nowrap">{current?.label ?? value}</span>
        <ChevronDown
          className={`w-3 h-3 text-[#b59c84] transition-transform duration-150 ${open ? "rotate-180 text-[#f7a864]" : ""}`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label={ariaLabel}
          className="absolute right-0 mt-1.5 min-w-[175px] rounded-2xl bg-[#14110e] border border-[#f49d56]/25 p-1.5 shadow-[0_24px_48px_-8px_rgba(0,0,0,0.98),inset_0_1px_0_rgba(255,214,165,0.08)] z-50 animate-panel-enter"
        >
          {options.map((opt) => {
            const active = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={active}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`w-full flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-xl text-[11px] text-left transition-colors ${
                  active
                    ? "bg-gradient-to-r from-[#ffb56b]/20 to-[#f48c42]/10 text-[#fff4e6] font-semibold"
                    : "text-[#c4b4a3] hover:bg-white/[0.05] hover:text-[#fff4e6]"
                }`}
              >
                <span className="flex items-center gap-2 truncate">
                  <span>{opt.label}</span>
                  {opt.hint && <span className="text-[9px] font-mono text-[#8d7965]">{opt.hint}</span>}
                </span>
                {active && <Check className="w-3 h-3 text-[#ffb56b] shrink-0" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
