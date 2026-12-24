# IFI Frontend F1 — Institutional Design System

## 1. Color Palette
- **Primary Canvas:** `#080c14` (deep charcoal/navy)
- **Card / Surface:** `#0f1623`
- **Elevated Interactive Surface:** `#151f30`
- **Subtle Borders:** `#1e293b` (hover `#334155`)
- **Restrained Accent:** `#06b6d4` / cyan-300
- **Semantic Status:** Positive `#10b981`, Negative `#ef4444`, Warning `#f59e0b`, Neutral `#64748b`

## 2. Typography & Numerals
- Sans-serif terminal UI (`Inter` / system-ui) paired with `JetBrains Mono` / monospace for endpoint paths and codes.
- `tabular-nums` applied to all numerical KPIs, latencies, execution counts, and timestamps.

## 3. Cinematic & Motion Discipline
- Implemented: smooth sidebar width transition (`200ms`), subtle panel entrance animation (`panelEnter 200ms`), restrained top-bar ambient gradient (`terminal-ambient-header`), animated loading skeletons, and animated toast notifications.
- Safeguards: `@media (prefers-reduced-motion: reduce)` and a persistent user toggle (`.reduce-motion` via top bar button and Settings) disable all nonessential transitions and animations.
