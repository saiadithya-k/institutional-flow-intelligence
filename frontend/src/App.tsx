import React, { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/layout/AppShell";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { ToastProvider } from "@/components/ui/ToastProvider";
import { AuthProvider, useAuth } from "@/features/auth/AuthContext";
import { TopBarTelemetryProvider } from "@/components/layout/TopBarTelemetryContext";
import { LoginPage } from "@/features/auth/LoginPage";
import { OverviewPage } from "@/features/dashboard/OverviewPage";
import { SettingsPage } from "@/features/dashboard/SettingsPage";
import { InstitutionalFlowPage } from "@/features/institutional-flow/InstitutionalFlowPage";
import { OrderBlocksPage } from "@/features/institutional-flow/OrderBlocksPage";
import { SurveillancePage } from "@/features/surveillance/SurveillancePage";
import { AdminPage } from "@/features/modules/AdminPage";
import { AgentsPage } from "@/features/modules/AgentsPage";
import { BacktestingPage } from "@/features/modules/BacktestingPage";
import { EvidencePage, FundamentalsPage } from "@/features/modules/FundamentalsEvidencePages";
import { MarketRegimesPage } from "@/features/modules/MarketRegimesPage";
import { MarketsPage } from "@/features/modules/MarketsPage";
import { MonitoringPage } from "@/features/modules/MonitoringPage";
import { MultiTimeframePage } from "@/features/modules/MultiTimeframePage";
import { PaperTradingPage } from "@/features/modules/PaperTradingPage";
import { ProvidersPage } from "@/features/modules/ProvidersPage";
import { RiskManagementPage } from "@/features/modules/RiskManagementPage";

const IntelligencePage = lazy(() => import("@/features/intelligence/IntelligencePage"));
const TerminalPage = lazy(() => import("@/features/terminal/TerminalPage"));
const ValidationPage = lazy(() => import("@/features/research/ValidationPage"));

const loaded = (page: React.ReactElement) => <Suspense fallback={<LoadingSkeleton lines={6} />}>{page}</Suspense>;

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
    },
  },
});

/** Without a login every request is refused, so pages would look offline. Ask for the login instead. */
const SignedInShell: React.FC = () => {
  const { needsLogin, isLoading } = useAuth();
  // Pages must not ask for data before a saved login is restored, or the server refuses every request.
  if (isLoading) {
    return (
      <div className="min-h-screen bg-[#0b0a09] p-10" aria-label="Restoring your session">
        <LoadingSkeleton lines={6} />
      </div>
    );
  }
  return needsLogin ? <Navigate to="/login" replace /> : <AppShell />;
};

export const AppRoutes: React.FC = () => (
  <Routes>
    <Route path="/login" element={<LoginPage />} />
    <Route path="/" element={<SignedInShell />}>
      <Route index element={<OverviewPage />} />
      <Route path="markets" element={<MarketsPage />} />
      <Route path="terminal" element={loaded(<TerminalPage />)} />
      <Route path="institutional-flow" element={<InstitutionalFlowPage />} />
      <Route path="order-blocks" element={<OrderBlocksPage />} />
      <Route path="surveillance" element={<SurveillancePage />} />
      <Route path="intelligence" element={loaded(<IntelligencePage />)} />
      <Route path="validation" element={loaded(<ValidationPage />)} />
      <Route path="multi-timeframe" element={<MultiTimeframePage />} />
      <Route path="agents" element={<AgentsPage />} />
      <Route path="monitoring" element={<MonitoringPage />} />
      <Route path="risk" element={<RiskManagementPage />} />
      <Route path="paper-trading" element={<PaperTradingPage />} />
      <Route path="backtesting" element={<BacktestingPage />} />
      <Route path="regimes" element={<MarketRegimesPage />} />
      <Route path="fundamentals" element={<FundamentalsPage />} />
      <Route path="evidence" element={<EvidencePage />} />
      <Route path="providers" element={<ProvidersPage />} />
      <Route path="admin" element={<AdminPage />} />
      <Route path="settings" element={<SettingsPage />} />
    </Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes>
);

export const App: React.FC = () => (
  <QueryClientProvider client={queryClient}>
    <ToastProvider>
      <AuthProvider>
        <TopBarTelemetryProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </TopBarTelemetryProvider>
      </AuthProvider>
    </ToastProvider>
  </QueryClientProvider>
);

export default App;
