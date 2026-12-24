# IFI Frontend F1-R — Design System

## 1. Layered Dark Graphite Surface Hierarchy
Defined as CSS custom properties in `frontend/src/styles/index.css` and Tailwind extensions in `frontend/tailwind.config.js`:

| Token / Class | Value | Purpose |
|---|---|---|
| `--ifi-bg-outer` | `#050504` | Outer canvas frame |
| `--ifi-bg-workspace` | `#0b0a09` | Main terminal workspace background |
| `--ifi-bg-graphite` | `#100f0e` | Secondary graphite surface |
| `--ifi-bg-surface` / `.terminal-panel` | `#141210` radial | Structured panels, tables, forms |
| `--ifi-bg-elevated` / `.terminal-surface-elevated` | `#1b1815` | Compact KPI tiles & interactive cards |
| `.terminal-hero-chart` | Warm bronze radial + `#0e0c0b` | Equity & drawdown chart canvas |
| `.terminal-copper-surface` | Warm bronze spotlight | Highlighted Paper Accounts deck & Institutional Flow CTA |
| `--ifi-border-subtle` | `rgba(255,255,255,0.065)` | Hairline structural borders |
| `--ifi-border-strong` | `rgba(255,255,255,0.13)` | Active / interactive panel borders |

## 2. Accent & Semantic Discipline
- **Primary Accent (Copper / Amber):** `--ifi-accent-copper` (`#e07b42`), `--ifi-accent-amber` (`#f59e0b`) — used selectively for active sidebar pill, key primary action CTAs, and active symbol identifiers.
- **Secondary Accent (Cyan / Teal):** `--ifi-accent-cyan` (`#2dd4bf`) — used for safety mode badges (`Paper-Only Mode`), Redis streams, and regime/config identifiers.
- **Semantic Status:** Positive `#3ee08f`, Negative `#f26b6b`, Warning `#fbbf24`, Neutral `#857e76`.

## 3. Typography & Numeric Precision
- **UI Sans:** `Plus Jakarta Sans`, `Inter`, system sans-serif.
- **Monospace / Identifiers:** `JetBrains Mono`, `ui-monospace`.
- **Tabular Numerals:** `.tabular-nums` (`font-variant-numeric: tabular-nums`) applied across all KPIs, balances, table numeric columns, and chart ticks.

## 4. Radii & Z-Index Scale
- **Panel Radius:** `18px` (`--ifi-radius-panel`); controls & inputs `10px`; tabular cells sharp inside structured frames.
- **Z-Index Layers:** `sticky: 20`, `popover: 30`, `drawer: 40`, `modal: 50`, `toast: 60`.
