# IFI Frontend F1-R2 — Interaction & Motion Audit

**Date:** 2026-12-14  
**Motion Library:** Zero external paid libraries; pure CSS + lightweight React hooks (`frontend/src/lib/motion/`).

## 1. Audited Interactive Flows

| Interaction | Implementation | Accessibility & Reduced Motion Behavior |
|---|---|---|
| Global Search Keyboard Navigation | `⌘+Space` / `Ctrl+K` opens modal; `ArrowDown` / `ArrowUp` cycles highlights; `Enter` navigates to selected module; `ESC` closes | Zero layout shift; highlight follows visible selection ring |
| Overview Timeframe Slicing | Clicking `1 year` / `6 month` / `3 month` / `1 month` slices persisted equity points cleanly | Triggers controlled `clipPath` draw when `useMotionEnabled()` is true |
| Chart Crosshair & Tooltip | Hovering SVG hit targets updates active dot, vertical crosshair guide, bottom scrubber, and floating white tooltip | Instant deterministic position without heavy blur/glow loops |
| Agent Topology Selection | Clicking any of the 6 runtime nodes highlights the card and opens `DrawerPanel` with job, stream target, execution count & last error | `Escape` key closes drawer; `.animate-drawer-in` clamped to `0.01ms` under Reduce Motion |
| Monitoring Warning Action | Clicking `Inspect Consumer →` inside `inactive_consumers:1` opens `DrawerPanel` showing exact `inactivity_seconds` & `last_activity_at` | Preserves alert severity visibility |
| Backtesting Run & Chart Switching | Clicking any row updates equity/drawdown/regimes/signals/comparison views; toggling `Equity Curve` vs `Drawdown Curve` updates axis suffix (`₹` vs `%`) and coral/copper tone | Uses `clipPath` left-to-right reveal on real data change only |
| Paper Account Creation & Orders | Overview `+ New Account` modal and Paper Trading forms execute real `POST /api/v1/paper/accounts` and `POST /api/v1/paper/orders` with cache invalidation & toast feedback | `ENABLE_LIVE_TRADING=false` permanently locked |
| Reduce Motion Toggle | Accessible via topbar `Motion: On/Off` and Settings page; persisted in `localStorage` (`ifi_reduced_motion`) and synced with OS `prefers-reduced-motion` | Forces `0.01ms` duration across all CSS transitions & animations |
