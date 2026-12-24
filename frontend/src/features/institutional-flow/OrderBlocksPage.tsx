import React, { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { OrderBlocksDashboard } from "./OrderBlocksDashboard";
import { FlowDataMode, FlowSideFilter, FlowTimeframe, FlowWorkstationDataset } from "./types";
import { useInstitutionalFlowData } from "./useInstitutionalFlowData";

export const OrderBlocksPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [mode, setMode] = useState<FlowDataMode>(searchParams.get("preview") === "1" ? "preview" : "live");
  const [timeframe, setTimeframe] = useState<FlowTimeframe>("5m");
  const [sideFilter, setSideFilter] = useState<FlowSideFilter>("ALL");
  const [scaleLimit, setScaleLimit] = useState<number>(20);
  const [selectedSymbol, setSelectedSymbol] = useState<string>(searchParams.get("symbol") || "HDFCBANK");

  useEffect(() => {
    const paramSym = searchParams.get("symbol");
    if (paramSym) setSelectedSymbol(paramSym.toUpperCase());
  }, [searchParams]);

  const { dataset, isError, errorMessage } = useInstitutionalFlowData(mode, timeframe, selectedSymbol, Math.max(20, scaleLimit));

  const filteredDataset = useMemo<FlowWorkstationDataset>(() => {
    const list =
      sideFilter === "ALL" ? dataset.stocks : dataset.stocks.filter((s) => s.side === sideFilter);
    const buys = list.filter((s) => s.side === "BUY");
    const sells = list.filter((s) => s.side === "SELL");
    const hasFlowValues = list.some((s) => s.netFlowCr !== null);
    const buyCr = hasFlowValues
      ? Number(buys.reduce((acc, s) => acc + Math.abs(s.netFlowCr ?? 0), 0).toFixed(1))
      : null;
    const sellCr = hasFlowValues
      ? Number(sells.reduce((acc, s) => acc + Math.abs(s.netFlowCr ?? 0), 0).toFixed(1))
      : null;
    const netCr = buyCr !== null && sellCr !== null ? Number((buyCr - sellCr).toFixed(1)) : null;

    return {
      ...dataset,
      stocks: list,
      profitCount: buys.length,
      lossCount: sells.length,
      buyFlowCr: buyCr,
      sellFlowCr: sellCr,
      netFlowCr: netCr,
    };
  }, [dataset, sideFilter]);

  useEffect(() => {
    if (filteredDataset.stocks.length === 0) return;
    if (!filteredDataset.stocks.some((s) => s.symbol === selectedSymbol)) {
      setSelectedSymbol(filteredDataset.stocks[0].symbol);
    }
  }, [filteredDataset.stocks, selectedSymbol]);

  const handleToggleMode = (nextMode: FlowDataMode) => {
    setMode(nextMode);
    const next = new URLSearchParams(searchParams);
    if (nextMode === "preview") {
      next.set("preview", "1");
    } else {
      next.delete("preview");
    }
    setSearchParams(next, { replace: true });
  };

  return (
    <div className="space-y-3">
      {isError && (
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-rose-950/30 border border-[#f26b6b]/30 text-[11px] text-[#f26b6b]">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{errorMessage ?? "Backend error"}</span>
        </div>
      )}

      <OrderBlocksDashboard
        dataset={filteredDataset}
        mode={mode}
        onToggleMode={handleToggleMode}
        timeframe={timeframe}
        onChangeTimeframe={setTimeframe}
        sideFilter={sideFilter}
        onChangeSideFilter={setSideFilter}
        selectedSymbol={selectedSymbol}
        onSelectSymbol={setSelectedSymbol}
        totalAllCount={dataset.stocks.length}
        buyTotalCount={dataset.stocks.filter((s) => s.side === "BUY").length}
        sellTotalCount={dataset.stocks.filter((s) => s.side === "SELL").length}
        scaleLimit={scaleLimit}
        onChangeScaleLimit={setScaleLimit}
      />
    </div>
  );
};
