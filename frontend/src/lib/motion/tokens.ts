export const MOTION_DURATIONS = {
  fastMs: 140,
  normalMs: 220,
  slowMs: 340,
  pulseMs: 650,
} as const;

export const MOTION_EASINGS = {
  outQuint: "cubic-bezier(0.16, 1, 0.3, 1)",
  standard: "cubic-bezier(0.4, 0, 0.2, 1)",
} as const;

export const Z_INDEX_LAYERS = {
  base: 0,
  sticky: 20,
  popover: 30,
  drawer: 40,
  modal: 50,
  toast: 60,
} as const;

export const DESIGN_TOKENS = {
  bgOuter: "#050504",
  bgWorkspace: "#0b0a09",
  bgGraphite: "#100f0e",
  bgSurface: "#141210",
  bgElevated: "#1b1815",
  accentCopper: "#e07b42",
  accentAmber: "#f59e0b",
  accentCyan: "#2dd4bf",
  statusPositive: "#3ee08f",
  statusNegative: "#f26b6b",
  statusWarning: "#fbbf24",
  statusNeutral: "#857e76",
} as const;
