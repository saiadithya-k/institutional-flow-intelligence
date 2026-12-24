import React from "react";

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
}

export const Input: React.FC<InputProps> = ({ label, error, id, className = "", ...props }) => {
  const inputId = id || (label ? label.toLowerCase().replace(/\s+/g, "-") : undefined);
  return (
    <div className="space-y-1.5">
      {label && (
        <label htmlFor={inputId} className="block text-[11px] font-medium uppercase tracking-wider text-[#9c948c]">
          {label}
        </label>
      )}
      <input
        id={inputId}
        className={`w-full h-9 px-3 rounded-lg bg-[#0d0c0a] border text-sm text-[#f5f2ef] placeholder:text-[#7d766f] transition-colors focus:outline-none focus:ring-1 ${
          error
            ? "border-[#f26b6b]/60 focus:border-[#f26b6b] focus:ring-[#f26b6b]/30"
            : "border-white/[0.09] focus:border-[#e07b42]/70 focus:ring-[#e07b42]/25"
        } ${className}`}
        {...props}
      />
      {error && <p className="text-xs text-[#f26b6b]">{error}</p>}
    </div>
  );
};
