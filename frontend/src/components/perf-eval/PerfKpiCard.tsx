"use client";

import React, { useState } from "react";
import { HelpCircle, ArrowUpRight, ArrowDownRight } from "lucide-react";
import { MetricCatalogEntry } from "@/lib/perfEval";

interface Props {
  label: string;
  value: string;
  sublabel?: string;
  metricKey?: string;
  metricCatalog?: Record<string, MetricCatalogEntry>;
  accent?: "blue" | "emerald" | "amber" | "rose" | "violet" | "slate";
  deltaPct?: number | null;
  onDrill?: () => void;
}

const ACCENTS: Record<string, string> = {
  blue: "#2563eb",
  emerald: "#10b981",
  amber: "#f59e0b",
  rose: "#ef4444",
  violet: "#8b5cf6",
  slate: "#64748b",
};

export default function PerfKpiCard({
  label,
  value,
  sublabel,
  metricKey,
  metricCatalog,
  accent = "blue",
  deltaPct,
  onDrill,
}: Props) {
  const [openInfo, setOpenInfo] = useState(false);
  const info = metricKey && metricCatalog ? metricCatalog[metricKey] : undefined;
  const color = ACCENTS[accent] || ACCENTS.blue;

  return (
    <div
      className={`bi-card p-3.5 relative transition ${onDrill ? "cursor-pointer hover:border-blue-500/50" : ""}`}
      style={{ borderTop: `3px solid ${color}` }}
      onClick={() => onDrill && onDrill()}
    >
      <div className="flex items-start justify-between gap-1.5">
        <span className="text-[11px] font-semibold leading-tight" style={{ color: "var(--bi-muted)" }}>
          {label}
        </span>
        {info && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setOpenInfo((v) => !v);
            }}
            className="p-0.5 rounded hover:bg-blue-500/10 text-blue-500 shrink-0 no-print"
            title="فرمول محاسبه"
          >
            <HelpCircle className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      <div className="mt-2 flex items-baseline justify-between gap-2">
        <div className="text-lg sm:text-xl font-extrabold tracking-tight" style={{ color }}>
          {value}
        </div>
        {deltaPct !== undefined && deltaPct !== null && (
          <span
            className={`text-[10px] font-bold inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded ${
              deltaPct >= 0 ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300" : "bg-rose-500/15 text-rose-500"
            }`}
          >
            {deltaPct >= 0 ? <ArrowUpRight className="w-3 h-3" /> : <ArrowDownRight className="w-3 h-3" />}
            {Math.abs(deltaPct).toFixed(1)}٪
          </span>
        )}
      </div>

      {sublabel && (
        <div className="mt-1 text-[10px] truncate" style={{ color: "var(--bi-muted)" }}>
          {sublabel}
        </div>
      )}

      {openInfo && info && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="mt-2 p-2.5 rounded-lg border text-[10px] space-y-1 bg-blue-500/5"
          style={{ borderColor: "rgba(37,99,235,0.3)" }}
        >
          <div className="font-bold">{info.title_fa}</div>
          <div>فرمول: {info.formula_fa}</div>
          <div>مخرج: {info.denominator_fa}</div>
        </div>
      )}
    </div>
  );
}
