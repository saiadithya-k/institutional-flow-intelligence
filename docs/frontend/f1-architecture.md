# IFI Frontend F1 — Architecture

## 1. Stack
- **React 19 + TypeScript 5.7 + Vite 6**
- **Tailwind CSS 3.4**
- **React Router 7** (`BrowserRouter`, `RequireAuth`, `RequirePermission`)
- **TanStack Query 5** (`QueryClient`, request cancellation via `AbortSignal`)
- **Lucide React** icons
- **Vitest 3 + Testing Library**

## 2. Folder Structure (`frontend/src/`)
- `components/layout/`: `AppShell.tsx` (collapsible sidebar + top bar), `navigation.ts` (15 permission-mapped items)
- `components/ui/`: `Button.tsx`, `Input.tsx`, `Badge.tsx`, `StatusIndicator.tsx`, `MetricCard.tsx`, `SectionHeader.tsx`, `StatePanels.tsx`, `ToastProvider.tsx`
- `features/auth/`: `AuthContext.tsx`, `LoginPage.tsx`, `RouteGuards.tsx`
- `features/dashboard/`: `OverviewPage.tsx`, `SettingsPage.tsx`, `ModulePlaceholderPage.tsx`
- `features/institutional-flow/`: `InstitutionalFlowPage.tsx` (reserved boundary for owner UI design)
- `services/`: `apiClient.ts`
- `types/`: `api.ts`
- `lib/`: `format.ts`
- `styles/`: `index.css`
