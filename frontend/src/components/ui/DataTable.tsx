import React from "react";
import { ArrowUpDown } from "lucide-react";
import { EmptyState, LoadingSkeleton } from "@/components/ui/StatePanels";

export interface ColumnDef<T> {
  key: string;
  header: string;
  align?: "left" | "right";
  sortable?: boolean;
  render: (row: T) => React.ReactNode;
}

interface DataTableProps<T> {
  columns: ColumnDef<T>[];
  rows: T[];
  rowKey: (row: T, index: number) => string;
  loading?: boolean;
  emptyTitle?: string;
  emptyDescription?: string;
  emptyKind?: "zero" | "no_records" | "unverified";
  sortKey?: string;
  sortDir?: "asc" | "desc";
  onSort?: (key: string) => void;
  onRowClick?: (row: T) => void;
  selectedKey?: string;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading = false,
  emptyTitle = "No records found",
  emptyDescription = "Query returned 0 persisted entries.",
  emptyKind = "no_records",
  sortKey,
  sortDir,
  onSort,
  onRowClick,
  selectedKey,
}: DataTableProps<T>) {
  if (loading) {
    return (
      <div className="terminal-panel p-5">
        <LoadingSkeleton lines={5} />
      </div>
    );
  }

  if (rows.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} kind={emptyKind} />;
  }

  return (
    <div className="terminal-panel overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-white/[0.07] bg-white/[0.02]">
              {columns.map((col) => (
                <th
                  key={col.key}
                  className={`px-3.5 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-[#8c857e] whitespace-nowrap ${
                    col.align === "right" ? "text-right" : "text-left"
                  }`}
                >
                  {col.sortable && onSort ? (
                    <button
                      type="button"
                      onClick={() => onSort(col.key)}
                      className={`inline-flex items-center gap-1 hover:text-[#f5f2ef] transition-colors ${
                        sortKey === col.key ? "text-[#f19b65]" : ""
                      }`}
                    >
                      <span>{col.header}</span>
                      <ArrowUpDown className="w-3 h-3" />
                      {sortKey === col.key && (
                        <span className="text-[9px] uppercase">{sortDir === "asc" ? "↑" : "↓"}</span>
                      )}
                    </button>
                  ) : (
                    col.header
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.05]">
            {rows.map((row, idx) => {
              const id = rowKey(row, idx);
              const isSelected = selectedKey === id;
              return (
                <tr
                  key={id}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                  style={{ animationDelay: `${Math.min(idx, 12) * 24}ms` }}
                  className={`text-xs transition-colors duration-150 animate-row-enter ${
                    onRowClick ? "cursor-pointer hover:bg-white/[0.035]" : "hover:bg-white/[0.02]"
                  } ${isSelected ? "bg-[#e07b42]/15" : ""}`}
                >
                  {columns.map((col) => (
                    <td
                      key={col.key}
                      className={`px-3.5 py-2.5 text-[#e6dfd7] whitespace-nowrap ${
                        col.align === "right" ? "text-right tabular-nums" : "text-left"
                      }`}
                    >
                      {col.render(row)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
