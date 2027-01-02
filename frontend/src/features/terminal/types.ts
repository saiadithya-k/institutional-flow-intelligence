export type Cell = string | number | null | number[] | undefined;
export type Row = Record<string, Cell>;

export interface Column {
  key: string;
  label: string;
  kind: string;
  digits: number;
}
export interface TableSection {
  type: "table";
  title: string;
  columns: Column[];
  rows: Row[];
  empty: string;
  total: number;
}
export interface CardsSection {
  type: "cards";
  title: string;
  items: Array<{ label: string; value: string | number; kind: string; note: string }>;
}
export interface LinesSection {
  type: "lines";
  title: string;
  x: "time" | "years" | "number";
  unit: string;
  digits: number;
  series: Array<{ label: string; points: Array<[number, number]> }>;
}
export interface Overlay {
  label: string;
  values: Array<number | null>;
}
export interface CandlesSection {
  type: "candles";
  title: string;
  /** time, open, high, low, close, volume */
  bars: number[][];
  unit: string;
  line_only: boolean;
  over: Overlay[];
  under: Overlay[];
  under_kind: "rsi" | "macd" | "none";
}
export interface HeatSection {
  type: "heat";
  title: string;
  items: Array<{ label: string; name: string; value: number; size: number; go: string }>;
  empty: string;
}
export type Section =
  | TableSection
  | CardsSection
  | LinesSection
  | CandlesSection
  | HeatSection
  | { type: "text"; title: string; text: string; url: string }
  | { type: "watch"; symbols: string[] }
  | { type: "alerts" };

export interface PanelData {
  code: string;
  title: string;
  symbol: string | null;
  sections: Section[];
  choices: Array<{ key: string; label: string; selected: string; values: Array<{ value: string; label: string }> }>;
  inputs: Array<{ key: string; label: string; value: string }>;
  notes: string[];
  problems: string[];
  sources: string[];
  as_of: string;
}
export interface Layout {
  commands: string[];
  watch: string[];
}
export interface PriceAlert {
  id: string;
  symbol: string;
  kind: string;
  value: number;
  base: number;
  state: "ARMED" | "FIRED";
  created_at: string;
  fired_at: string | null;
  fired_price: number | null;
  seen_at: string | null;
}
