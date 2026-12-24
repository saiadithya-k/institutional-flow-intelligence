import React, { useState } from "react";
import { FlowSubView } from "./FlowTerminalHeader";
import { IntegratedFlowGraph } from "./IntegratedFlowGraph";
import {
  FlowCanvasMetric,
  FlowSortField,
  FlowTimeframe,
  FlowWorkstationDataset,
} from "./types";

interface UnifiedFlowWorkbenchProps {
  activeView: FlowSubView;
  dataset: FlowWorkstationDataset;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
  sortBy: FlowSortField;
  timeframe: FlowTimeframe;
  metric: FlowCanvasMetric;
  onRequestPreview: () => void;
  fullscreen: boolean;
  onCloseFullscreen: () => void;
}

/**
 * Seamless borderless Integrated Flow Graph paired with the external capsule controls
 * and sand-themed KPI ribbon sitting above the main canvas.
 */
export const UnifiedFlowWorkbench: React.FC<UnifiedFlowWorkbenchProps> = ({
  dataset,
  selectedSymbol,
  onSelectSymbol,
  sortBy,
  timeframe,
  metric,
  onRequestPreview,
  fullscreen,
  onCloseFullscreen,
}) => {
  const [hoveredSymbol, setHoveredSymbol] = useState<string | null>(null);

  return (
    <div data-testid="unified-flow-workbench" className="space-y-2.5">
      <IntegratedFlowGraph
        dataset={dataset}
        selectedSymbol={selectedSymbol}
        onSelectSymbol={onSelectSymbol}
        hoveredSymbol={hoveredSymbol}
        onHoverSymbol={setHoveredSymbol}
        sortBy={sortBy}
        timeframe={timeframe}
        metric={metric}
        onRequestPreview={onRequestPreview}
        fullscreen={fullscreen}
        onCloseFullscreen={onCloseFullscreen}
      />
    </div>
  );
};
