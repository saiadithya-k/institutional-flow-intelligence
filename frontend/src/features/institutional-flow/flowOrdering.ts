import { FlowSortField, StockFlowItem } from "./types";

export function getAgreementCount(st: StockFlowItem): number {
  return st.timeframeBreakdown.filter(
    (tf) =>
      (st.side === "BUY" && tf.bias === "Long") ||
      (st.side === "SELL" && tf.bias === "Short")
  ).length;
}

export function getInstitutionalRankScore(st: StockFlowItem): number {
  const agree = getAgreementCount(st);
  const flowMag = Math.abs(st.netFlowCr ?? 0);
  return agree * 100_000 + st.flowStrength * 1_000 + flowMag;
}

export function compareFlowStocks(a: StockFlowItem, b: StockFlowItem, sortBy: FlowSortField): number {
  if (sortBy === "net_flow") return Math.abs(b.netFlowCr ?? 0) - Math.abs(a.netFlowCr ?? 0);
  if (sortBy === "change_pct") return Math.abs(b.changePct ?? 0) - Math.abs(a.changePct ?? 0);
  if (sortBy === "strength") return b.flowStrength - a.flowStrength;
  return getInstitutionalRankScore(b) - getInstitutionalRankScore(a);
}
