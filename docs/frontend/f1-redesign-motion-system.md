# IFI Frontend F1-R — Motion & Interaction System

## 1. Architecture (`frontend/src/lib/motion/`)
Zero external paid or heavyweight animation dependencies were introduced. All motion builds on pure CSS keyframes plus lightweight React primitives reading user accessibility state:

- `tokens.ts`: Central duration constants (`fastMs: 140`, `normalMs: 220`, `slowMs: 340`, `pulseMs: 650`), cubic-bezier easing curves (`cubic-bezier(0.16, 1, 0.3, 1)`), and z-index layer tokens.
- `MotionPrimitives.tsx`:
  - `useMotionEnabled()`: Combines `AuthContext.reducedMotion` (`ifi_reduced_motion` in `localStorage`) with live OS media query `(prefers-reduced-motion: reduce)`.
  - `PageTransition`: Smooth subtle opacity + 4px vertical entrance on route navigation.
  - `RevealPanel`: Controlled panel fade/slide entrance.
  - `DynamicMetricValue`: Compares consecutive real API numeric readings and triggers a brief 650ms green (`animate-pulse-up`) or coral (`animate-pulse-down`) highlight flash—never fabricating ticking numbers.

## 2. Surface & Control Transitions
- **Sidebar Collapse/Expand:** Smooth 200ms width transition (`70px` ↔ `240px`) preserving icon center alignment.
- **Contextual Side Drawer (`DrawerPanel.tsx`):** `animate-drawer-in` horizontal slide-in (`Escape` key + backdrop close).
- **Modals & Toasts:** `animate-panel-enter` entrance (`Global Search`, `Create Paper Account`, `ToastProvider`).

## 3. Accessibility & Performance Guarantees
- Both `@media (prefers-reduced-motion: reduce)` and `.reduce-motion` force `animation-duration: 0.01ms` and `transition-duration: 0.01ms`.
- Continuous GPU-heavy background loops are avoided; idle terminal frames consume minimal GPU/CPU.
