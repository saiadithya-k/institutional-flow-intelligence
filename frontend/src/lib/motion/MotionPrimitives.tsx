import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "@/features/auth/AuthContext";
import { MOTION_DURATIONS } from "@/lib/motion/tokens";

export function useMotionEnabled(): boolean {
  const { reducedMotion } = useAuth();
  const [osReduced, setOsReduced] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setOsReduced(mq.matches);
    const listener = (e: MediaQueryListEvent) => setOsReduced(e.matches);
    mq.addEventListener("change", listener);
    return () => mq.removeEventListener("change", listener);
  }, []);

  return !reducedMotion && !osReduced;
}

export const PageTransition: React.FC<{
  children: React.ReactNode;
  className?: string;
}> = ({ children, className = "" }) => {
  const enabled = useMotionEnabled();
  return (
    <div className={`${enabled ? "animate-page-enter" : ""} ${className}`}>
      {children}
    </div>
  );
};

export const RevealPanel: React.FC<{
  children: React.ReactNode;
  delayMs?: number;
  className?: string;
}> = ({ children, delayMs = 0, className = "" }) => {
  const enabled = useMotionEnabled();
  return (
    <div
      className={`${enabled ? "animate-panel-enter" : ""} ${className}`}
      style={enabled && delayMs > 0 ? { animationDelay: `${delayMs}ms`, animationFillMode: "both" } : undefined}
    >
      {children}
    </div>
  );
};

/**
 * Highlights genuine value updates smoothly without inventing fake ticking numbers.
 */
export const DynamicMetricValue: React.FC<{
  value: string | number;
  numericValue?: number | null;
  className?: string;
}> = ({ value, numericValue, className = "" }) => {
  const enabled = useMotionEnabled();
  const prevRef = useRef<number | null | undefined>(numericValue);
  const [pulseClass, setPulseClass] = useState<"" | "animate-pulse-up" | "animate-pulse-down">("");

  useEffect(() => {
    if (!enabled || numericValue === undefined || numericValue === null) {
      prevRef.current = numericValue;
      return;
    }
    const prev = prevRef.current;
    if (prev !== undefined && prev !== null && prev !== numericValue) {
      setPulseClass(numericValue > prev ? "animate-pulse-up" : "animate-pulse-down");
      const timer = setTimeout(() => setPulseClass(""), MOTION_DURATIONS.pulseMs);
      prevRef.current = numericValue;
      return () => clearTimeout(timer);
    }
    prevRef.current = numericValue;
  }, [numericValue, enabled]);

  return <span className={`tabular-nums inline-block px-0.5 transition-colors ${pulseClass} ${className}`}>{value}</span>;
};
