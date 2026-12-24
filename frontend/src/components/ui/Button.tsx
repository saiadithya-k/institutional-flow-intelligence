import React from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
}

const VARIANT_CLASSES: Record<Variant, string> = {
  primary:
    "bg-[#ea7c3f] text-white font-medium hover:bg-[#f08b52] focus-visible:ring-[#ea7c3f]/60 border border-[#ea7c3f]/40 shadow-lg shadow-[#ea7c3f]/20",
  secondary:
    "bg-[#1b1815] text-[#e7e2dc] hover:bg-[#25201c] border border-white/[0.08] focus-visible:ring-white/30",
  ghost:
    "bg-transparent text-[#b5ada5] hover:bg-white/[0.06] hover:text-white border border-transparent focus-visible:ring-white/20",
  danger:
    "bg-red-500/15 text-red-300 hover:bg-red-500/25 border border-red-500/30 focus-visible:ring-red-400/50",
};

const SIZE_CLASSES: Record<Size, string> = {
  sm: "h-8 px-3 text-xs rounded-full",
  md: "h-9 px-4 text-sm rounded-full",
};

export const Button: React.FC<ButtonProps> = ({
  variant = "primary",
  size = "md",
  className = "",
  disabled,
  children,
  ...props
}) => {
  return (
    <button
      disabled={disabled}
      className={`inline-flex items-center justify-center gap-2 whitespace-nowrap shrink-0 transition-all duration-150 ease-out hover:-translate-y-[0.5px] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:translate-y-0 disabled:active:scale-100 ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
};
