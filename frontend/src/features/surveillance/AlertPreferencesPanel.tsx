import React, { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { LoadingSkeleton } from "@/components/ui/StatePanels";
import { AlertPolicy, SurveillancePreference } from "./types";

interface AlertPreferencesPanelProps {
  preferences?: SurveillancePreference;
  policies: AlertPolicy[];
  loading: boolean;
  saving: boolean;
  onSavePreferences: (body: Partial<SurveillancePreference>) => Promise<unknown>;
  onTogglePolicy: (args: { policyId: string; enabled: boolean }) => Promise<unknown>;
}

export const AlertPreferencesPanel: React.FC<AlertPreferencesPanelProps> = ({
  preferences,
  policies,
  loading,
  saving,
  onSavePreferences,
  onTogglePolicy,
}) => {
  const [alertsEnabled, setAlertsEnabled] = useState(true);
  const [buyEnabled, setBuyEnabled] = useState(true);
  const [sellEnabled, setSellEnabled] = useState(true);
  const [watchlistBoost, setWatchlistBoost] = useState(true);
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const [minScore, setMinScore] = useState(65);
  const [minConf, setMinConf] = useState(55);
  const [minPersist, setMinPersist] = useState(2);
  const [minTfs, setMinTfs] = useState(2);
  const [cooldown, setCooldown] = useState(300);
  const [mutedText, setMutedText] = useState("");
  const [savedNotice, setSavedNotice] = useState(false);

  useEffect(() => {
    if (!preferences) return;
    setAlertsEnabled(preferences.alerts_enabled);
    setBuyEnabled(preferences.buy_alerts_enabled);
    setSellEnabled(preferences.sell_alerts_enabled);
    setWatchlistBoost(preferences.watchlist_priority_boost);
    setWatchlistOnly(preferences.watchlist_only_alerts);
    setMinScore(preferences.min_activity_score);
    setMinConf(preferences.min_evidence_confidence);
    setMinPersist(preferences.min_persistence_windows);
    setMinTfs(preferences.min_timeframes);
    setCooldown(preferences.cooldown_seconds);
    setMutedText(preferences.muted_symbols.join(", "));
  }, [preferences]);

  if (loading) {
    return (
      <div className="rounded-xl border border-white/[0.08] bg-[#12100e] p-5">
        <LoadingSkeleton lines={6} />
      </div>
    );
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavedNotice(false);
    await onSavePreferences({
      alerts_enabled: alertsEnabled,
      buy_alerts_enabled: buyEnabled,
      sell_alerts_enabled: sellEnabled,
      watchlist_priority_boost: watchlistBoost,
      watchlist_only_alerts: watchlistOnly,
      min_activity_score: minScore,
      min_evidence_confidence: minConf,
      min_persistence_windows: minPersist,
      min_timeframes: minTfs,
      cooldown_seconds: cooldown,
      muted_symbols: mutedText
        .split(",")
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean),
    });
    setSavedNotice(true);
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <form
        onSubmit={handleSave}
        className="lg:col-span-6 rounded-xl border border-white/[0.08] bg-[#12100e] p-5 space-y-4 text-xs"
      >
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[#f5f2ef]">Alert Thresholds & Preferences</h2>
            <p className="text-[11px] text-[#8c857e]">
              User-scoped rules saved persistently in database
            </p>
          </div>
          {savedNotice && <span className="text-[#3ee08f] font-medium">Preferences saved</span>}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="flex items-center justify-between p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07]">
            <span className="text-[#e5dfd9]">Alerts Enabled</span>
            <input
              type="checkbox"
              checked={alertsEnabled}
              onChange={(e) => setAlertsEnabled(e.target.checked)}
              className="accent-[#e07b42]"
            />
          </label>
          <label className="flex items-center justify-between p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07]">
            <span className="text-[#3ee08f]">Buying Activity Alerts</span>
            <input
              type="checkbox"
              checked={buyEnabled}
              onChange={(e) => setBuyEnabled(e.target.checked)}
              className="accent-[#3ee08f]"
            />
          </label>
          <label className="flex items-center justify-between p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07]">
            <span className="text-[#f26b6b]">Selling Activity Alerts</span>
            <input
              type="checkbox"
              checked={sellEnabled}
              onChange={(e) => setSellEnabled(e.target.checked)}
              className="accent-[#f26b6b]"
            />
          </label>
          <label className="flex items-center justify-between p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07]">
            <span className="text-[#f19b65]">Watchlist Priority Scheduling</span>
            <input
              type="checkbox"
              checked={watchlistBoost}
              onChange={(e) => setWatchlistBoost(e.target.checked)}
              className="accent-[#e07b42]"
            />
          </label>
          <label className="flex items-center justify-between p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07] sm:col-span-2">
            <span className="text-[#e5dfd9]">Restrict Alerts to Watchlist Only</span>
            <input
              type="checkbox"
              checked={watchlistOnly}
              onChange={(e) => setWatchlistOnly(e.target.checked)}
              className="accent-[#e07b42]"
            />
          </label>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
          <label className="space-y-1">
            <span className="text-[11px] text-[#8c857e]">Min Activity Score</span>
            <input
              type="number"
              min={0}
              max={100}
              value={minScore}
              onChange={(e) => setMinScore(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef] tabular-nums"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-[#8c857e]">Min Confidence (%)</span>
            <input
              type="number"
              min={0}
              max={100}
              value={minConf}
              onChange={(e) => setMinConf(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef] tabular-nums"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-[#8c857e]">Persistence Windows</span>
            <input
              type="number"
              min={1}
              max={20}
              value={minPersist}
              onChange={(e) => setMinPersist(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef] tabular-nums"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-[#8c857e]">Min Timeframes</span>
            <input
              type="number"
              min={1}
              max={6}
              value={minTfs}
              onChange={(e) => setMinTfs(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef] tabular-nums"
            />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="text-[11px] text-[#8c857e]">Cooldown Period (seconds)</span>
            <input
              type="number"
              min={30}
              max={86400}
              value={cooldown}
              onChange={(e) => setCooldown(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef] tabular-nums"
            />
          </label>
        </div>

        <label className="block space-y-1">
          <span className="text-[11px] text-[#8c857e]">Muted Symbols (comma separated)</span>
          <input
            type="text"
            value={mutedText}
            onChange={(e) => setMutedText(e.target.value)}
            placeholder="e.g. TEST, XYZ"
            className="w-full px-3 py-1.5 rounded-lg bg-[#0b0a09] border border-white/[0.1] text-[#f5f2ef]"
          />
        </label>

        <Button type="submit" disabled={saving}>
          <Save className="w-3.5 h-3.5" />
          {saving ? "Saving..." : "Save Alert Preferences"}
        </Button>
      </form>

      {/* Alert Rules Matrix */}
      <div className="lg:col-span-6 rounded-xl border border-white/[0.08] bg-[#12100e] p-5 space-y-3 text-xs">
        <div>
          <h2 className="text-sm font-semibold text-[#f5f2ef]">Alert Rule Policies</h2>
          <p className="text-[11px] text-[#8c857e]">
            Deterministic rules gated by minimum evidence & cooldown windows
          </p>
        </div>

        <div className="space-y-2 max-h-[420px] overflow-y-auto">
          {policies.map((pol) => (
            <div
              key={pol.id}
              className="p-3 rounded-lg bg-[#0b0a09] border border-white/[0.07] flex items-center justify-between gap-3"
            >
              <div>
                <div className="font-semibold text-[#f5f2ef]">{pol.name}</div>
                <div className="text-[11px] text-[#8c857e] tabular-nums mt-0.5">
                  Score &ge; {pol.min_activity_score} · Conf &ge; {pol.min_evidence_confidence}% ·{" "}
                  Cooldown {pol.cooldown_seconds}s · {pol.severity}
                </div>
              </div>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <span className="text-[11px] text-[#9c948c]">
                  {pol.enabled ? "Enabled" : "Disabled"}
                </span>
                <input
                  type="checkbox"
                  checked={pol.enabled}
                  onChange={(e) =>
                    void onTogglePolicy({ policyId: pol.id, enabled: e.target.checked })
                  }
                  className="accent-[#e07b42]"
                />
              </label>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
