export interface TreemapInputItem {
  id: string;
  weight: number;
}

export interface TreemapRect {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

function worstAspectRatio(rowAreas: number[], shortSide: number): number {
  if (rowAreas.length === 0 || shortSide <= 0) return Infinity;
  let sum = 0;
  let minA = Infinity;
  let maxA = 0;
  for (const area of rowAreas) {
    sum += area;
    if (area < minA) minA = area;
    if (area > maxA) maxA = area;
  }
  if (sum <= 0 || minA <= 0) return Infinity;
  const s2 = shortSide * shortSide;
  return Math.max((s2 * maxA) / (sum * sum), (sum * sum) / (s2 * minA));
}

function layoutRow(row: Array<{ id: string; area: number }>, box: Box): { rects: TreemapRect[]; remaining: Box } {
  const rowSum = row.reduce((acc, item) => acc + item.area, 0);
  const rects: TreemapRect[] = [];
  if (rowSum <= 0 || box.width <= 0 || box.height <= 0) {
    return { rects, remaining: box };
  }

  const horizontal = box.width >= box.height;
  if (horizontal) {
    const stripWidth = rowSum / box.height;
    let cy = box.y;
    for (const item of row) {
      const h = item.area / stripWidth;
      rects.push({
        id: item.id,
        x: box.x,
        y: cy,
        width: stripWidth,
        height: h,
      });
      cy += h;
    }
    return {
      rects,
      remaining: {
        x: box.x + stripWidth,
        y: box.y,
        width: Math.max(0, box.width - stripWidth),
        height: box.height,
      },
    };
  }

  const stripHeight = rowSum / box.width;
  let cx = box.x;
  for (const item of row) {
    const w = item.area / stripHeight;
    rects.push({
      id: item.id,
      x: cx,
      y: box.y,
      width: w,
      height: stripHeight,
    });
    cx += w;
  }
  return {
    rects,
    remaining: {
      x: box.x,
      y: box.y + stripHeight,
      width: box.width,
      height: Math.max(0, box.height - stripHeight),
    },
  };
}

/**
 * Computes a deterministic Bruls-Huizing-van Wijk squarified treemap
 * inside the provided bounding box (default 0..100 percentage space).
 */
export function computeSquarifiedTreemap(
  items: TreemapInputItem[],
  bounds: Box = { x: 0, y: 0, width: 100, height: 100 }
): TreemapRect[] {
  if (items.length === 0 || bounds.width <= 0 || bounds.height <= 0) return [];

  const sanitized = items
    .map((item) => ({ id: item.id, weight: Math.max(0.01, Number.isFinite(item.weight) ? item.weight : 0.01) }))
    .sort((a, b) => b.weight - a.weight);

  const totalWeight = sanitized.reduce((acc, item) => acc + item.weight, 0);
  const totalArea = bounds.width * bounds.height;
  const scaled = sanitized.map((item) => ({
    id: item.id,
    area: (item.weight / totalWeight) * totalArea,
  }));

  const results: TreemapRect[] = [];
  let currentBox: Box = { ...bounds };
  let currentRow: Array<{ id: string; area: number }> = [];

  for (const item of scaled) {
    const shortSide = Math.min(currentBox.width, currentBox.height);
    if (currentRow.length === 0) {
      currentRow.push(item);
      continue;
    }

    const currentAreas = currentRow.map((r) => r.area);
    const nextAreas = [...currentAreas, item.area];

    if (worstAspectRatio(nextAreas, shortSide) <= worstAspectRatio(currentAreas, shortSide)) {
      currentRow.push(item);
    } else {
      const laid = layoutRow(currentRow, currentBox);
      results.push(...laid.rects);
      currentBox = laid.remaining;
      currentRow = [item];
    }
  }

  if (currentRow.length > 0) {
    const laid = layoutRow(currentRow, currentBox);
    results.push(...laid.rects);
  }

  return results;
}

export type HeatmapColorMode = "net_flow" | "change_pct" | "flow_strength";

export function getHeatmapTilePalette(
  mode: HeatmapColorMode,
  opts: { side: "BUY" | "SELL"; netFlowCr: number | null; changePct: number | null; flowStrength: number }
): { bg: string; border: string; text: string; subtext: string } {
  let signedIntensity = 0;

  if (mode === "change_pct") {
    const chg = opts.changePct ?? (opts.side === "BUY" ? 1.5 : -1.5);
    signedIntensity = Math.max(-1, Math.min(1, chg / 6));
  } else if (mode === "flow_strength") {
    const norm = Math.max(0.18, Math.min(1, opts.flowStrength / 100));
    signedIntensity = opts.side === "BUY" ? norm : -norm;
  } else {
    const flow = opts.netFlowCr !== null ? opts.netFlowCr : opts.side === "BUY" ? opts.flowStrength * 10 : -opts.flowStrength * 10;
    signedIntensity = Math.max(-1, Math.min(1, flow / 1800));
    if (Math.abs(signedIntensity) < 0.14) {
      signedIntensity = opts.side === "BUY" ? 0.22 : -0.22;
    }
  }

  if (signedIntensity >= 0.65) {
    return {
      bg: "#08995d",
      border: "rgba(62, 224, 143, 0.55)",
      text: "#ffffff",
      subtext: "rgba(236, 253, 245, 0.92)",
    };
  }
  if (signedIntensity >= 0.35) {
    return {
      bg: "#0c7c4e",
      border: "rgba(62, 224, 143, 0.38)",
      text: "#f0fdf4",
      subtext: "rgba(209, 250, 229, 0.88)",
    };
  }
  if (signedIntensity > 0.05) {
    return {
      bg: "#12573c",
      border: "rgba(62, 224, 143, 0.26)",
      text: "#dcfce7",
      subtext: "rgba(167, 243, 208, 0.82)",
    };
  }
  if (signedIntensity <= -0.65) {
    return {
      bg: "#c82348",
      border: "rgba(251, 113, 133, 0.55)",
      text: "#ffffff",
      subtext: "rgba(255, 241, 242, 0.92)",
    };
  }
  if (signedIntensity <= -0.35) {
    return {
      bg: "#9f1d3a",
      border: "rgba(251, 113, 133, 0.38)",
      text: "#fff1f2",
      subtext: "rgba(254, 205, 211, 0.88)",
    };
  }
  if (signedIntensity < -0.05) {
    return {
      bg: "#6d1b2e",
      border: "rgba(251, 113, 133, 0.26)",
      text: "#ffe4e6",
      subtext: "rgba(254, 205, 211, 0.80)",
    };
  }
  return {
    bg: "#262320",
    border: "rgba(255, 255, 255, 0.12)",
    text: "#e5e0da",
    subtext: "#9c948c",
  };
}
