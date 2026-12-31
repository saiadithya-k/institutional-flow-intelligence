import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ErrorState } from "@/components/ui/StatePanels";
import { Tabs } from "@/components/ui/Tabs";
import { ActivityMonitor } from "./ActivityMonitor";
import { AlertCenterPanel } from "./AlertCenterPanel";
import { AlertPreferencesPanel } from "./AlertPreferencesPanel";
import { LiveSurveillanceFeed } from "./LiveSurveillanceFeed";
import { PriorityWatchlistPanel } from "./PriorityWatchlistPanel";
import { StockInvestigationPanel } from "./StockInvestigationPanel";
import { SurveillanceOverview } from "./SurveillanceOverview";
import { AlertHistoryEntry, SurveillanceAlert } from "./types";
import { useSurveillanceData } from "./useSurveillanceData";

type WorkspaceTab = "desk" | "alerts" | "investigate" | "preferences";

export const SurveillancePage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialInstrument = searchParams.get("instrument");
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(
    searchParams.get("view") === "alerts" ? "alerts" : initialInstrument ? "investigate" : "desk"
  );
  const [selectedInstrumentKey, setSelectedInstrumentKey] = useState<string | null>(
    initialInstrument
  );
  const [selectedAlert, setSelectedAlert] = useState<SurveillanceAlert | null>(null);
  const [alertHistory, setAlertHistory] = useState<AlertHistoryEntry[]>([]);

  const {
    wsState,
    statusQuery,
    universeQuery,
    watchlistsQuery,
    feedQuery,
    alertsQuery,
    incidentsQuery,
    statsQuery,
    policiesQuery,
    preferencesQuery,
    investigationQuery,
    runCycleMutation,
    addWatchlistItemMutation,
    removeWatchlistItemMutation,
    alertActionMutation,
    updatePreferencesMutation,
    updatePolicyMutation,
    fetchAlertHistory,
  } = useSurveillanceData(selectedInstrumentKey);

  // The bell in the top bar links here while the page may already be open.
  const requestedView = searchParams.get("view");
  useEffect(() => {
    if (requestedView === "alerts") setActiveTab("alerts");
  }, [requestedView]);

  useEffect(() => {
    if (!selectedInstrumentKey && universeQuery.data?.items.length) {
      setSelectedInstrumentKey(universeQuery.data.items[0].instrument_key);
    }
  }, [selectedInstrumentKey, universeQuery.data]);

  useEffect(() => {
    if (!selectedAlert) {
      setAlertHistory([]);
      return;
    }
    let active = true;
    fetchAlertHistory(selectedAlert.alert_id)
      .then((hist) => {
        if (active) setAlertHistory(hist);
      })
      .catch(() => {
        if (active) setAlertHistory([]);
      });
    return () => {
      active = false;
    };
  }, [selectedAlert, fetchAlertHistory]);

  const handleInvestigate = (instrumentKey: string) => {
    setSelectedInstrumentKey(instrumentKey);
    setActiveTab("investigate");
    setSearchParams({ instrument: instrumentKey }, { replace: true });
  };

  const handleSelectAlertById = (alertId: string) => {
    const found = alertsQuery.data?.items.find((a) => a.alert_id === alertId) ?? null;
    if (found) {
      setSelectedAlert(found);
      if (!found.is_read) {
        void alertActionMutation.mutateAsync({ alertId: found.alert_id, action: "read" });
      }
    }
  };

  const apiError =
    statusQuery.error ||
    alertsQuery.error ||
    watchlistsQuery.error ||
    feedQuery.error ||
    universeQuery.error;

  const stats = statsQuery.data;
  const activeAlertsCount =
    (stats?.detected ?? 0) + (stats?.validating ?? 0) + (stats?.confirmed ?? 0) + (stats?.active ?? 0);

  return (
    <div className="space-y-4">
      <SurveillanceOverview
        status={statusQuery.data}
        loading={statusQuery.isLoading}
        wsState={wsState}
        runningCycle={runCycleMutation.isPending}
        onRunCycle={() => void runCycleMutation.mutateAsync()}
      />

      {apiError && (
        <ErrorState
          title="Surveillance API Error"
          message={apiError instanceof Error ? apiError.message : "Unable to load surveillance telemetry."}
        />
      )}

      <Tabs
        activeTab={activeTab}
        onChange={(id) => setActiveTab(id as WorkspaceTab)}
        tabs={[
          { id: "desk", label: "Monitor", count: universeQuery.data?.total ?? 0 },
          { id: "alerts", label: "Alert center", count: activeAlertsCount },
          {
            id: "investigate",
            label: "Stock investigation",
          },
          { id: "preferences", label: "Alert preferences" },
        ]}
      />

      {activeTab === "desk" && (
        <div className="space-y-4">
          <ActivityMonitor
            stocks={universeQuery.data?.items ?? []}
            incidents={incidentsQuery.data?.items ?? []}
            loading={universeQuery.isLoading}
            selectedKey={selectedInstrumentKey}
            onSelect={setSelectedInstrumentKey}
            fetchHistory={fetchAlertHistory}
            onAction={(args) => alertActionMutation.mutateAsync(args)}
          />
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          <div className="xl:col-span-7">
            <LiveSurveillanceFeed
              items={feedQuery.data?.items ?? []}
              loading={feedQuery.isLoading}
              wsState={wsState}
              onSelectInstrument={handleInvestigate}
              onSelectAlert={handleSelectAlertById}
            />
          </div>
          <div className="xl:col-span-5">
            <PriorityWatchlistPanel
              watchlists={watchlistsQuery.data?.items ?? []}
              loading={watchlistsQuery.isLoading}
              mutating={
                addWatchlistItemMutation.isPending || removeWatchlistItemMutation.isPending
              }
              onAddStock={(args) => addWatchlistItemMutation.mutateAsync(args)}
              onRemoveStock={(args) => removeWatchlistItemMutation.mutateAsync(args)}
              onInvestigate={setSelectedInstrumentKey}
            />
          </div>
        </div>
        </div>
      )}

      {activeTab === "alerts" && (
        <AlertCenterPanel
          alerts={alertsQuery.data?.items ?? []}
          loading={alertsQuery.isLoading}
          selectedAlert={selectedAlert}
          history={alertHistory}
          onSelectAlert={setSelectedAlert}
          onAlertAction={async (args) => {
            const updated = await alertActionMutation.mutateAsync(args);
            if (selectedAlert && selectedAlert.alert_id === updated.alert_id) {
              setSelectedAlert(updated);
              const hist = await fetchAlertHistory(updated.alert_id);
              setAlertHistory(hist);
            }
            return updated;
          }}
          onInvestigateStock={handleInvestigate}
        />
      )}

      {/* Keep Alert Inspection Drawer reachable from Desk feed clicks too */}
      {activeTab !== "alerts" && selectedAlert && (
        <AlertCenterPanel
          alerts={[]}
          loading={false}
          selectedAlert={selectedAlert}
          history={alertHistory}
          onSelectAlert={setSelectedAlert}
          onAlertAction={async (args) => {
            const updated = await alertActionMutation.mutateAsync(args);
            setSelectedAlert(updated);
            return updated;
          }}
          onInvestigateStock={handleInvestigate}
        />
      )}

      {activeTab === "investigate" && (
        <StockInvestigationPanel
          universe={universeQuery.data?.items ?? []}
          selectedInstrumentKey={selectedInstrumentKey}
          investigation={investigationQuery.data}
          loading={investigationQuery.isLoading}
          onSelectInstrument={handleInvestigate}
        />
      )}

      {activeTab === "preferences" && (
        <AlertPreferencesPanel
          preferences={preferencesQuery.data}
          policies={policiesQuery.data?.items ?? []}
          loading={preferencesQuery.isLoading || policiesQuery.isLoading}
          saving={updatePreferencesMutation.isPending || updatePolicyMutation.isPending}
          onSavePreferences={(body) => updatePreferencesMutation.mutateAsync(body)}
          onTogglePolicy={({ policyId, enabled }) =>
            updatePolicyMutation.mutateAsync({ policyId, body: { enabled } })
          }
        />
      )}
    </div>
  );
};
