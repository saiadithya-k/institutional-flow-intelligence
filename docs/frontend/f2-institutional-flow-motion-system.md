# F2 — Motion System & Reduced-Motion Engineering

## 1. Animation Objectives
The F2 workstation delivers subtle, purposeful institutional motion without overwhelming desktop performance or triggering vestibular discomfort:

- **Flow Stream Particles (`MarketFlowCanvas.tsx`)**: Bounded directional SVG circles traverse cubic Bezier ribbons emitted from the intraday origin point, visually conveying accumulation (`#20D879`) and distribution (`#F06B72`) momentum.
- **Metric Value Transitions (`DynamicMetricValue`)**: Smooth keyframe numeric updates in `FlowKpiStrip.tsx` when timeframe or data mode switches.
- **Interactive Hover & Focus Highlighting**: Fast border/elevation transitions (`transition-colors`, `transition-all`) on 20+20 stock blocks, sidebar context lists, candlestick crosshairs, and bottom signal rows.

## 2. Performance & Frame Budget Controls
- Particle animation runs ONLY inside `MarketFlowCanvas.tsx` using a clean `requestAnimationFrame` callback guarded by two mandatory conditions:
  1. `hasFlowData === true` (zero RAF work occurs in live empty states when `stocks.length === 0`).
  2. `motionEnabled === true` (checked via `useMotionEnabled()` from `src/lib/motion.tsx`, honoring both OS `prefers-reduced-motion` and the workstation's persistent header `Motion: On / Reduce` toggle stored in `ifi_reduced_motion`).
- Particle count is bounded to top 12 flow streams (`streams.slice(0, 12)` × 2 particles per stream = max 24 lightweight SVG circles), advancing a single scalar `particlePhase` modulo `1`.
- Cleanup: `cancelAnimationFrame(rafRef.current)` executes synchronously on unmount, empty data transition, or Reduce Motion activation.

## 3. Accessibility & Automated Verification
- Fullscreen canvas overlay and detail telemetry modal close reliably via `Escape` key listeners and accessible `aria-label` buttons (`Expand canvas fullscreen` / `Exit canvas fullscreen`).
- Automated Vitest verification (`stops particle RAF animation loop cleanly when Reduce Motion is active on /institutional-flow`) spies on `window.requestAnimationFrame`, toggles Reduce Motion via `Toggle reduced motion`, and asserts `localStorage.ifi_reduced_motion === "1"` and RAF scheduling halts cleanly.
