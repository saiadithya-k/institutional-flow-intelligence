import { ageText } from "@/lib/labels";
import type { Cell, Column, PriceAlert, Row } from "./types";

const fixed = (v: number, digits: number) => v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const minus = (v: number, text: string) => (v < 0 ? `−${text.replace("-", "")}` : text);

/** Enough decimals to be useful: 26,150.00, 1.1712, 0.00002150. */
export function price(v: number): string {
  const size = Math.abs(v);
  return fixed(v, size >= 100 || size === 0 ? 2 : size >= 10 ? 3 : size >= 0.1 ? 4 : size >= 0.001 ? 6 : 8);
}

export function big(v: number): string {
  for (const [limit, letter] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]] as const) {
    if (Math.abs(v) >= limit) return `${fixed(v / limit, 2)}${letter}`;
  }
  return fixed(v, Number.isInteger(v) ? 0 : 2);
}

export const day = (seconds: number) => new Date(seconds * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const signed = (v: number, digits: number) => (v > 0 ? "+" : "") + minus(v, fixed(v, digits));

export function show(value: Cell, kind: string, digits = 2): string {
  if (value === null || value === undefined || value === "") return "–";
  if (Array.isArray(value)) return "";
  if (typeof value === "string") return value;
  if (!Number.isFinite(value)) return "–";
  switch (kind) {
    case "price":
      return price(value);
    case "pct":
      return `${signed(value, 2)}%`;
    case "pct4":
      return `${signed(value, 4)}%`;
    case "signed":
      return signed(value, digits);
    case "percent":
      return `${minus(value, fixed(value, digits))}%`;
    case "money":
      return `$${big(value)}`;
    case "big":
      return big(value);
    case "count":
      return fixed(value, 0);
    case "day":
      return day(value);
    case "ago":
      return ageText(Math.max(0, Date.now() / 1000 - value));
    default:
      return minus(value, fixed(value, digits));
  }
}

export const isNumeric = (kind: string) => !["text", "go", "link", "state", "wrap", "ago", "spark"].includes(kind);

export function tone(value: Cell, kind: string): string | undefined {
  if (typeof value !== "number" || !["pct", "pct4", "signed"].includes(kind) || value === 0) return undefined;
  return value > 0 ? "#3ee08f" : "#f26b6b";
}

/** Only normal web links from outside are made clickable. */
export const safeLink = (url: Cell) => (typeof url === "string" && /^https?:\/\//.test(url) ? url : undefined);

/** A cell that starts with = + - @ would run as a formula in Excel, so text like that gets a quote in front. */
export function csvCell(value: Cell): string {
  if (value === null || value === undefined || Array.isArray(value)) return "";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  const text = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(columns: Column[], rows: Row[]): string {
  const kept = columns.filter((c) => c.kind !== "spark");
  const header = kept.map((c) => csvCell(c.label || c.key));
  const withLink = rows.some((r) => r.url);
  const lines = rows.map((r) => {
    const cells = kept.map((c) => csvCell(c.kind === "day" && typeof r[c.key] === "number" ? new Date((r[c.key] as number) * 1000).toISOString().slice(0, 10) : c.kind === "ago" && typeof r[c.key] === "number" ? new Date((r[c.key] as number) * 1000).toISOString() : r[c.key]));
    return [...cells, ...(withLink ? [csvCell(r.url)] : [])].join(",");
  });
  return [[...header, ...(withLink ? ["Link"] : [])].join(","), ...lines].join("\r\n");
}

export function download(name: string, text: string) {
  // The mark at the start tells Excel that the file is UTF-8, so ₹ and accents show correctly.
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${name.replace(/[^A-Za-z0-9_-]+/g, "-")}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function alertText(a: Pick<PriceAlert, "kind" | "value" | "base">): string {
  switch (a.kind) {
    case "above":
      return `reaches ${price(a.value)} or more`;
    case "below":
      return `falls to ${price(a.value)} or less`;
    case "up":
      return `rises ${a.value}% from ${price(a.base)}`;
    case "down":
      return `falls ${a.value}% from ${price(a.base)}`;
    default:
      return `funding reaches ${a.value}% an hour`;
  }
}
