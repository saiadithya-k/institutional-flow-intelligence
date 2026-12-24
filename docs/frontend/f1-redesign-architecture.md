# IFI Frontend F1-R — Architecture

## 1. Architectural Structure
The F1-R frontend (`frontend/`) preserves the single React 19 + TypeScript + Vite + Tailwind + TanStack Query + React Router v7 application while organizing the interface into clean, reusable layers:

```text
frontend/src/
├── App.tsx                                   # QueryClient, ToastProvider, AuthProvider, Router wiring
├── main.tsx                                  # Root mount
├── components/
│   ├── charts/ObsidianCharts.tsx             # Edge-to-edge SVG Area/Drawdown & Bar charts
│   ├── layout/
│   │   ├── AppShell.tsx                      # Collapsible grouped sidebar, global search, dual health topbar
│   │   └── navigation.ts                     # 15 permission-mapped navigation entries across 4 groups
│   └── ui/
│       ├── Badge.tsx, Button.tsx, Input.tsx  # Core interactive primitives
│       ├── DataTable.tsx                     # Sortable, selectable institutional table
│       ├── DrawerPanel.tsx                   # Contextual slide-over detail drawer
│       ├── MetricCard.tsx                    # Dynamic numeric KPI tile with pulse highlights
│       ├── SectionHeader.tsx, StatusIndicator.tsx, Tabs.tsx, ToastProvider.tsx
│       └── StatePanels.tsx                   # 5-state handler (Zero, No Records, Unavailable, Denied, Unverified)
├── features/
│   ├── auth/{AuthContext,LoginPage,RouteGuards}.tsx
│   ├── dashboard/{OverviewPage,SettingsPage}.tsx
│   ├── institutional-flow/InstitutionalFlowPage.tsx   # Reserved owner-design boundary
│   └── modules/
│       ├── MarketsPage.tsx
│       ├── MultiTimeframePage.tsx
│       ├── AgentsPage.tsx
│       ├── MonitoringPage.tsx
│       ├── RiskManagementPage.tsx
│       ├── PaperTradingPage.tsx
│       ├── BacktestingPage.tsx
│       ├── MarketRegimesPage.tsx
│       ├── FundamentalsEvidencePages.tsx
│       ├── ProvidersPage.tsx
│       └── AdminPage.tsx
├── lib/{format.ts,motion/{index.ts,MotionPrimitives.tsx,tokens.ts}}
├── services/apiClient.ts
└── types/api.ts
```

## 2. Key Architectural Decisions
- **Zero Auth Friction in Single-User Docker Mode:** `AuthContext` probes `GET /api/v1/auth/me` on boot even without a stored `refresh_token`. When backend runs with `AUTH_ENABLED=false` (local Docker config), `/auth/me` returns the `ifi_owner` (`SUPER_ADMIN`) principal immediately with zero login wall.
- **Zero Static Placeholder Routes:** `ModulePlaceholderPage.tsx` was removed; all 12 domain routes resolve to dedicated workspaces backed by real endpoints, while `/institutional-flow` remains strictly reserved per Section 10.
- **Unmodified Backend:** No backend API contracts, database models, or Alembic migrations were altered during F1-R.
