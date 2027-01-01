"use client";

import React, { useEffect, useState } from "react";
import { Filter, GitMerge, Lock, Plus, RotateCcw, Sparkles, Trash2, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import {
  CompositeFilterCondition,
  CompositeFilterGroup,
  DashboardFilterDef,
  DatasetInfo,
} from "@/types/bi";

interface DrillSyncedFilterItem {
  field_name: string;
  operator: string;
  value: any;
  source_widget_id: string;
  source_widget_title?: string;
  drill_level?: number;
}

interface CrossFilterChip {
  field_name: string;
  operator: string;
  value: any;
  source_widget_id: string;
  source_widget_title?: string;
  scope?: "page" | "dashboard" | "widget";
  drill_level?: number;
  is_active?: boolean;
}

interface Props {
  dashboardId: string;
  pageId: string;
  filters: DashboardFilterDef[];
  datasets: DatasetInfo[];
  filterValues: Record<string, any>;
  onChangeValue: (filterId: string, val: any) => void;
  onResetAll: () => void;
  crossFilters: CrossFilterChip[];
  onClearCrossFilter: (idx?: number) => void;
  onToggleCrossFilter?: (idx: number) => void;
  crossFilterLogic?: "AND" | "OR";
  onChangeCrossFilterLogic?: (logic: "AND" | "OR") => void;
  compositeFilter?: CompositeFilterGroup | null;
  onChangeCompositeFilter?: (next: CompositeFilterGroup | null) => void;
  drillSyncedFilters?: DrillSyncedFilterItem[];
  onClearDrillSyncedFilter?: (widgetId?: string, idx?: number) => void;
  editMode: boolean;
  onFilterAdded: () => void;
}

const OP_LABELS = [
  { v: "eq", fa: "مساوی (=)", en: "Equals (=)" },
  { v: "neq", fa: "نامساوی (!=)", en: "Not Equal (!=)" },
  { v: "in", fa: "شامل لیست (IN)", en: "In (comma-sep)" },
  { v: "not_in", fa: "خارج از لیست", en: "Not In" },
  { v: "contains", fa: "دارای عبارت", en: "Contains" },
  { v: "starts_with", fa: "شروع با", en: "Starts With" },
  { v: "ends_with", fa: "پایان با", en: "Ends With" },
  { v: "gt", fa: "بزرگ‌تر (>)", en: "Greater (>)" },
  { v: "gte", fa: "بزرگ‌تر مساوی (≥)", en: "Greater/Eq (≥)" },
  { v: "lt", fa: "کوچک‌تر (<)", en: "Less (<)" },
  { v: "lte", fa: "کوچک‌تر مساوی (≤)", en: "Less/Eq (≤)" },
  { v: "between", fa: "بین دو مقدار (min,max)", en: "Between (a,b)" },
  { v: "is_null", fa: "خالی است", en: "Is Null" },
  { v: "not_null", fa: "خالی نیست", en: "Not Null" },
];

function makeId() {
  return Math.random().toString(36).slice(2, 9);
}

function countCompositeConditions(g: CompositeFilterGroup | null | undefined): number {
  if (!g || !Array.isArray(g.children)) return 0;
  let total = 0;
  for (const ch of g.children) {
    if ("children" in ch) {
      total += countCompositeConditions(ch);
    } else if (ch.is_active !== false && ch.field_name) {
      total += 1;
    }
  }
  return total;
}

function CompositeGroupEditor({
  group,
  allFields,
  isFa,
  depth = 0,
  onChange,
  onRemove,
}: {
  group: CompositeFilterGroup;
  allFields: string[];
  isFa: boolean;
  depth?: number;
  onChange: (next: CompositeFilterGroup) => void;
  onRemove?: () => void;
}) {
  const addCondition = () => {
    const cond: CompositeFilterCondition = {
      kind: "condition",
      id: makeId(),
      field_name: allFields[0] || "",
      operator: "eq",
      value: "",
      is_active: true,
    };
    onChange({ ...group, children: [...(group.children || []), cond] });
  };

  const addSubGroup = () => {
    const sub: CompositeFilterGroup = {
      kind: "group",
      id: makeId(),
      logic: group.logic === "AND" ? "OR" : "AND",
      children: [
        {
          kind: "condition",
          id: makeId(),
          field_name: allFields[0] || "",
          operator: "eq",
          value: "",
          is_active: true,
        },
      ],
    };
    onChange({ ...group, children: [...(group.children || []), sub] });
  };

  const updateChild = (idx: number, nextChild: CompositeFilterCondition | CompositeFilterGroup) => {
    const next = [...group.children];
    next[idx] = nextChild;
    onChange({ ...group, children: next });
  };

  const removeChild = (idx: number) => {
    onChange({ ...group, children: group.children.filter((_, i) => i !== idx) });
  };

  return (
    <div
      className="p-2.5 rounded-lg border space-y-2 text-xs"
      style={{
        borderColor: group.logic === "OR" ? "rgba(139,92,246,0.45)" : "var(--bi-border)",
        background: depth % 2 === 0 ? "rgba(37,99,235,0.03)" : "rgba(139,92,246,0.04)",
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="text-[11px] font-bold opacity-75">
            {depth === 0 ? (isFa ? "منطق ترکیب ریشه:" : "Root Logic:") : (isFa ? "زیرگروه:" : "Sub-group:")}
          </span>
          <div className="inline-flex rounded border overflow-hidden text-[11px] font-bold" style={{ borderColor: "var(--bi-border)" }}>
            {(["AND", "OR"] as const).map((lg) => (
              <button
                key={lg}
                type="button"
                onClick={() => onChange({ ...group, logic: lg })}
                className="px-2.5 py-0.5 transition"
                style={{
                  background: group.logic === lg ? (lg === "OR" ? "#7c3aed" : "var(--bi-primary)") : "transparent",
                  color: group.logic === lg ? "#fff" : "var(--bi-text)",
                }}
              >
                {lg === "AND" ? (isFa ? "AND (و)" : "AND") : (isFa ? "OR (یا)" : "OR")}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={addCondition}
            className="px-2 py-0.5 rounded border text-[11px] font-semibold flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
          >
            <Plus className="w-3 h-3" /> {isFa ? "افزودن شرط" : "Condition"}
          </button>
          {depth < 3 && (
            <button
              type="button"
              onClick={addSubGroup}
              className="px-2 py-0.5 rounded border text-[11px] font-semibold flex items-center gap-1 text-violet-500 border-violet-500/40 hover:bg-violet-500/10"
            >
              <GitMerge className="w-3 h-3" /> {isFa ? "زیرگروه (AND/OR)" : "Sub-group"}
            </button>
          )}
          {onRemove && (
            <button type="button" onClick={onRemove} className="p-1 text-red-500 hover:bg-red-500/10 rounded">
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="space-y-1.5">
        {(group.children || []).map((child, idx) => {
          if ("children" in child) {
            return (
              <CompositeGroupEditor
                key={child.id || idx}
                group={child}
                allFields={allFields}
                isFa={isFa}
                depth={depth + 1}
                onChange={(ng) => updateChild(idx, ng)}
                onRemove={() => removeChild(idx)}
              />
            );
          }

          const needsValue = child.operator !== "is_null" && child.operator !== "not_null";
          return (
            <div key={child.id || idx} className="flex flex-wrap items-center gap-1.5">
              <select
                value={child.field_name}
                onChange={(e) => updateChild(idx, { ...child, field_name: e.target.value })}
                className="px-2 py-1 rounded border bg-transparent min-w-[120px] flex-1"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "انتخاب ستون..." : "Select field..."}</option>
                {allFields.map((f) => (
                  <option key={f} value={f}>{f}</option>
                ))}
              </select>

              <select
                value={child.operator}
                onChange={(e) => updateChild(idx, { ...child, operator: e.target.value })}
                className="px-2 py-1 rounded border bg-transparent min-w-[120px]"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {OP_LABELS.map((op) => (
                  <option key={op.v} value={op.v}>{isFa ? op.fa : op.en}</option>
                ))}
              </select>

              {needsValue && (
                <input
                  value={Array.isArray(child.value) ? child.value.join(",") : String(child.value ?? "")}
                  onChange={(e) => {
                    const raw = e.target.value;
                    let parsed: any = raw;
                    if (child.operator === "in" || child.operator === "not_in") {
                      parsed = raw.split(",").map((s) => s.trim()).filter(Boolean);
                    } else if (child.operator === "between") {
                      const parts = raw.split(",").map((s) => s.trim());
                      parsed = { min: parts[0] ?? "", max: parts[1] ?? "" };
                    }
                    updateChild(idx, { ...child, value: parsed });
                  }}
                  placeholder={
                    child.operator === "in" || child.operator === "not_in"
                      ? (isFa ? "مقدار۱, مقدار۲" : "val1, val2")
                      : child.operator === "between"
                      ? (isFa ? "حداقل, حداکثر" : "min, max")
                      : (isFa ? "مقدار..." : "Value...")
                  }
                  className="px-2 py-1 rounded border bg-transparent flex-1 min-w-[120px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              )}

              <button
                type="button"
                onClick={() => removeChild(idx)}
                className="p-1 text-red-500 hover:bg-red-500/10 rounded"
                title={isFa ? "حذف شرط" : "Remove condition"}
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function GlobalFilterBar({
  dashboardId,
  pageId,
  filters,
  datasets,
  filterValues,
  onChangeValue,
  onResetAll,
  crossFilters,
  onClearCrossFilter,
  onToggleCrossFilter,
  crossFilterLogic = "AND",
  onChangeCrossFilterLogic,
  compositeFilter,
  onChangeCompositeFilter,
  drillSyncedFilters = [],
  onClearDrillSyncedFilter,
  editMode,
  onFilterAdded,
}: Props) {
  const { locale, t, showToast } = useBi();
  const isFa = locale === "fa";
  const [optionsMap, setOptionsMap] = useState<Record<string, any[]>>({});
  const [showAdd, setShowAdd] = useState(false);
  const [showComposite, setShowComposite] = useState(false);
  const [draftComposite, setDraftComposite] = useState<CompositeFilterGroup>(
    compositeFilter || { kind: "group", id: "root", logic: "AND", children: [] }
  );

  const [newName, setNewName] = useState("");
  const [newDatasetId, setNewDatasetId] = useState(datasets[0]?.id || "");
  const [newField, setNewField] = useState("");
  const [newScope, setNewScope] = useState<"global" | "dashboard">("global");
  const [newType, setNewType] = useState("multi_select");
  const [newOp, setNewOp] = useState("in");
  const [newParentId, setNewParentId] = useState("");
  const [newLocked, setNewLocked] = useState(false);

  useEffect(() => {
    if (compositeFilter) {
      setDraftComposite(compositeFilter);
    }
  }, [compositeFilter]);

  const visibleFilters = filters.filter(
    (f) => f.scope === "global" || !f.page_id || f.page_id === pageId
  );

  const allDatasetFields = React.useMemo(() => {
    const s = new Set<string>();
    for (const d of datasets) {
      for (const f of d.fields || []) {
        if (f.field_name) s.add(f.field_name);
      }
    }
    return Array.from(s);
  }, [datasets]);

  const activeCompositeCount = countCompositeConditions(compositeFilter);

  // Fetch cascading filter options whenever parent filter values change
  useEffect(() => {
    let cancelled = false;
    async function loadOptions() {
      const nextMap: Record<string, any[]> = {};
      for (const f of visibleFilters) {
        if (!f.dataset_id) continue;
        if (["relative_date", "date_range", "numeric_range", "top_n", "text_search", "is_null", "not_null"].includes(f.filter_type)) {
          continue;
        }
        const parentFilters: any[] = [];
        if (f.parent_filter_id) {
          const parent = filters.find((pf) => pf.id === f.parent_filter_id);
          const pVal = parent ? filterValues[parent.id] : undefined;
          if (parent && pVal !== undefined && pVal !== "" && (!Array.isArray(pVal) || pVal.length > 0)) {
            parentFilters.push({
              field_name: parent.field_name,
              operator: parent.operator,
              value: pVal,
              is_active: true,
            });
          }
        }
        try {
          const res = await apiFetch<{ values: any[] }>(`/datasets/${f.dataset_id}/filter-options`, {
            method: "POST",
            body: JSON.stringify({ field_name: f.field_name, parent_filters: parentFilters, limit: 100 }),
          });
          nextMap[f.id] = res.values || [];
        } catch {
          nextMap[f.id] = [];
        }
      }
      if (!cancelled) setOptionsMap(nextMap);
    }
    loadOptions();
    return () => {
      cancelled = true;
    };
  }, [JSON.stringify(visibleFilters.map((f) => f.id)), JSON.stringify(filterValues)]);

  const handleAddFilter = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName || !newField) return;
    try {
      await apiFetch(`/dashboards/${dashboardId}/filters`, {
        method: "POST",
        body: JSON.stringify({
          page_id: newScope === "dashboard" ? pageId : null,
          scope: newScope,
          name: newName,
          field_name: newField,
          dataset_id: newDatasetId || datasets[0]?.id,
          filter_type: newType,
          operator: newOp,
          parent_filter_id: newParentId || null,
          is_locked: newLocked,
        }),
      });
      setShowAdd(false);
      setNewName("");
      setNewParentId("");
      setNewLocked(false);
      showToast(isFa ? "فیلتر اضافه شد" : "Filter added");
      onFilterAdded();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDeleteFilter = async (fid: string) => {
    try {
      await apiFetch(`/dashboards/filters/${fid}`, { method: "DELETE" });
      onFilterAdded();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const selectedDataset = datasets.find((d) => d.id === (newDatasetId || datasets[0]?.id));

  return (
    <div className="bi-card p-2.5 sm:p-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider opacity-75">
          <Filter className="w-3.5 h-3.5" />
          <span>{t("globalFilters")}</span>
        </div>

        {visibleFilters.map((f) => {
          const opts = optionsMap[f.id] || [];
          const val = filterValues[f.id];

          return (
            <div
              key={f.id}
              className="flex items-center justify-between sm:justify-start gap-1.5 px-2.5 py-1.5 sm:py-1 rounded-lg border text-xs flex-1 sm:flex-initial min-w-[140px]"
              style={{ borderColor: "var(--bi-border)", background: "var(--bi-surface)", color: "var(--bi-text)" }}
            >
              <span className="font-semibold opacity-80 shrink-0">
                {f.name}
                {f.scope === "dashboard" ? (isFa ? " (صفحه)" : " (Page)") : ""}:
              </span>
              {f.is_locked && <Lock className="w-3 h-3 text-amber-500 shrink-0" />}

              {f.filter_type === "relative_date" ? (
                <select
                  disabled={f.is_locked}
                  value={val || ""}
                  onChange={(e) => onChangeValue(f.id, e.target.value)}
                  style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}
                  className="outline-none font-medium min-w-0 flex-1 sm:flex-initial"
                >
                  <option value="">{isFa ? "همه زمان‌ها" : "All Time"}</option>
                  <option value="last_7_days">Last 7 Days</option>
                  <option value="last_30_days">Last 30 Days</option>
                  <option value="last_90_days">Last 90 Days</option>
                  <option value="last_365_days">Last 365 Days</option>
                  <option value="ytd">Year to Date (YTD)</option>
                  <option value="mtd">Month to Date (MTD)</option>
                </select>
              ) : f.filter_type === "date_range" ? (
                <div className="flex items-center gap-1">
                  <input
                    type="date"
                    disabled={f.is_locked}
                    value={val?.start || ""}
                    onChange={(e) => onChangeValue(f.id, { ...(val || {}), start: e.target.value })}
                    className="bg-transparent outline-none text-[11px]"
                  />
                  <span>–</span>
                  <input
                    type="date"
                    disabled={f.is_locked}
                    value={val?.end || ""}
                    onChange={(e) => onChangeValue(f.id, { ...(val || {}), end: e.target.value })}
                    className="bg-transparent outline-none text-[11px]"
                  />
                </div>
              ) : f.filter_type === "numeric_range" ? (
                <div className="flex items-center gap-1">
                  <input
                    type="number"
                    disabled={f.is_locked}
                    placeholder="Min"
                    value={val?.min ?? ""}
                    onChange={(e) => onChangeValue(f.id, { ...(val || {}), min: e.target.value ? Number(e.target.value) : "" })}
                    className="bg-transparent outline-none w-14 text-[11px]"
                  />
                  <span>–</span>
                  <input
                    type="number"
                    disabled={f.is_locked}
                    placeholder="Max"
                    value={val?.max ?? ""}
                    onChange={(e) => onChangeValue(f.id, { ...(val || {}), max: e.target.value ? Number(e.target.value) : "" })}
                    className="bg-transparent outline-none w-14 text-[11px]"
                  />
                </div>
              ) : f.filter_type === "text_search" ? (
                <input
                  disabled={f.is_locked}
                  value={val || ""}
                  onChange={(e) => onChangeValue(f.id, e.target.value)}
                  placeholder={isFa ? "جستجو..." : "Search..."}
                  className="bg-transparent outline-none w-24"
                />
              ) : f.filter_type === "top_n" ? (
                <input
                  type="number"
                  min={1}
                  max={100}
                  disabled={f.is_locked}
                  value={val || ""}
                  onChange={(e) => onChangeValue(f.id, e.target.value ? Number(e.target.value) : "")}
                  placeholder="Top N"
                  className="bg-transparent outline-none w-16"
                />
              ) : f.operator === "is_null" || f.operator === "not_null" ? (
                <span className="text-[11px] font-mono opacity-80">{f.operator.toUpperCase()}</span>
              ) : (
                <select
                  disabled={f.is_locked}
                  value={Array.isArray(val) ? val[0] ?? "" : val ?? ""}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (!v) onChangeValue(f.id, f.operator === "in" || f.operator === "not_in" ? [] : "");
                    else {
                      const typed = opts.find((o) => String(o) === v) ?? v;
                      onChangeValue(f.id, f.operator === "in" || f.operator === "not_in" ? [typed] : typed);
                    }
                  }}
                  style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}
                  className="outline-none font-medium min-w-0 max-w-[140px]"
                >
                  <option value="">{isFa ? "همه" : "All"}</option>
                  {opts.map((o) => (
                    <option key={String(o)} value={String(o)}>
                      {String(o)}
                    </option>
                  ))}
                </select>
              )}

              {editMode && (
                <button
                  onClick={() => handleDeleteFilter(f.id)}
                  className="text-red-500 hover:opacity-80"
                  title="Remove filter"
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>
          );
        })}

        {onChangeCompositeFilter && (
          <button
            type="button"
            onClick={() => setShowComposite((v) => !v)}
            className={`px-2.5 py-1 rounded-lg border text-xs font-semibold flex items-center gap-1 transition ${
              showComposite || activeCompositeCount > 0 ? "border-violet-500/60 bg-violet-500/10 text-violet-500" : ""
            }`}
            style={{ borderColor: showComposite || activeCompositeCount > 0 ? undefined : "var(--bi-border)" }}
          >
            <GitMerge className="w-3.5 h-3.5" />
            <span>{isFa ? "منطق ترکیبی (AND / OR)" : "Composite AND/OR"}</span>
            {activeCompositeCount > 0 && (
              <span className="px-1.5 rounded-full bg-violet-500 text-white text-[10px]">{activeCompositeCount}</span>
            )}
          </button>
        )}

        {editMode && (
          <button
            onClick={() => setShowAdd((s) => !s)}
            className="px-2.5 py-1 rounded-lg border border-dashed text-xs font-medium flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
          >
            <Plus className="w-3.5 h-3.5" /> {isFa ? "افزودن فیلتر" : "Add Filter"}
          </button>
        )}

        <button
          onClick={() => {
            setDraftComposite({ kind: "group", id: "root", logic: "AND", children: [] });
            onResetAll();
          }}
          className="ms-auto px-2.5 py-1 rounded-lg border text-xs flex items-center gap-1 hover:opacity-80"
          style={{ borderColor: "var(--bi-border)" }}
        >
          <RotateCcw className="w-3 h-3" /> {t("resetFilters")}
        </button>
      </div>

      {/* Synchronized Drill-Down Filter Pills */}
      {drillSyncedFilters.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 pt-1 border-t" style={{ borderColor: "var(--bi-border)" }}>
          <span className="text-[11px] font-semibold flex items-center gap-1 text-violet-500">
            <GitMerge className="w-3 h-3" />
            {isFa ? "همگام‌سازی دریل (Drill-Synced):" : "Drill-Synced Filters:"}
          </span>
          {drillSyncedFilters.map((df, idx) => (
            <span
              key={`${df.source_widget_id}-${df.field_name}-${idx}`}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-violet-500/15 text-violet-600 dark:text-violet-300"
            >
              {df.source_widget_title ? `[${df.source_widget_title}] ` : ""}
              {df.field_name} = {String(df.value)}
              {onClearDrillSyncedFilter && (
                <button type="button" onClick={() => onClearDrillSyncedFilter(df.source_widget_id, idx)}>
                  <X className="w-3 h-3" />
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      {/* Active Cross-Filter Pills (with source widget metadata, active toggle & multi-widget AND/OR) */}
      {crossFilters.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 pt-1 border-t" style={{ borderColor: "var(--bi-border)" }}>
          <span className="text-[11px] font-semibold flex items-center gap-1 text-sky-500">
            <Sparkles className="w-3 h-3" /> {isFa ? "فیلتر متقاطع ویجت‌ها:" : "Widget Cross-Filters:"}
          </span>
          {crossFilters.length > 1 && onChangeCrossFilterLogic && (
            <div className="inline-flex rounded border overflow-hidden text-[10px] font-bold" style={{ borderColor: "var(--bi-border)" }}>
              {(["AND", "OR"] as const).map((lg) => (
                <button
                  key={lg}
                  type="button"
                  onClick={() => onChangeCrossFilterLogic(lg)}
                  className="px-1.5 py-0.5 transition"
                  style={{
                    background: crossFilterLogic === lg ? (lg === "OR" ? "#7c3aed" : "var(--bi-primary)") : "transparent",
                    color: crossFilterLogic === lg ? "#fff" : "var(--bi-text)",
                  }}
                >
                  {lg}
                </button>
              ))}
            </div>
          )}
          {crossFilters.map((cf, i) => {
            const isActive = cf.is_active !== false;
            return (
              <span
                key={`${cf.source_widget_id}-${cf.field_name}-${i}`}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border transition ${
                  isActive
                    ? "bg-sky-500/15 text-sky-600 dark:text-sky-400 border-sky-500/30"
                    : "bg-slate-500/10 text-slate-500 line-through border-slate-500/20 opacity-65"
                }`}
              >
                {onToggleCrossFilter && (
                  <button
                    type="button"
                    onClick={() => onToggleCrossFilter(i)}
                    className="text-[9px] px-1 rounded bg-black/10 dark:bg-white/10"
                    title={isFa ? "فعال/غیرفعال موقت" : "Toggle active"}
                  >
                    {isActive ? "●" : "○"}
                  </button>
                )}
                {cf.source_widget_title && <span className="opacity-75">[{cf.source_widget_title}]</span>}
                {cf.drill_level !== undefined && <span className="text-[9px] opacity-70">L{cf.drill_level}</span>}
                <span>{cf.field_name} = {String(cf.value)}</span>
                {cf.scope && (
                  <span className="text-[9px] opacity-70">
                    ({cf.scope === "dashboard" ? (isFa ? "داشبورد" : "dash") : cf.scope === "widget" ? (isFa ? "ویجت" : "wid") : (isFa ? "صفحه" : "pg")})
                  </span>
                )}
                <button onClick={() => onClearCrossFilter(i)}><X className="w-3 h-3" /></button>
              </span>
            );
          })}
          <button onClick={() => onClearCrossFilter()} className="text-[11px] underline opacity-75">
            {isFa ? "پاک کردن همه" : "Clear all"}
          </button>
        </div>
      )}

      {/* Composite AND / OR Builder Panel */}
      {showComposite && onChangeCompositeFilter && (
        <div className="pt-2 border-t space-y-2" style={{ borderColor: "var(--bi-border)" }}>
          <CompositeGroupEditor
            group={draftComposite}
            allFields={allDatasetFields}
            isFa={isFa}
            onChange={setDraftComposite}
          />
          <div className="flex flex-wrap items-center justify-end gap-2 text-xs">
            <button
              type="button"
              onClick={() => {
                const empty: CompositeFilterGroup = { kind: "group", id: "root", logic: "AND", children: [] };
                setDraftComposite(empty);
                onChangeCompositeFilter(null);
              }}
              className="px-3 py-1 rounded border hover:opacity-80"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {isFa ? "حذف فیلتر ترکیبی" : "Clear Composite"}
            </button>
            <button
              type="button"
              onClick={() => {
                onChangeCompositeFilter(
                  draftComposite.children.length > 0 ? draftComposite : null
                );
                showToast(isFa ? "فیلتر ترکیبی اعمال شد" : "Composite filter applied");
              }}
              className="px-4 py-1 rounded text-white font-semibold"
              style={{ background: "var(--bi-primary)" }}
            >
              {isFa ? "اعمال روی داشبورد" : "Apply Composite Filter"}
            </button>
          </div>
        </div>
      )}

      {/* Add Filter Inline Form */}
      {showAdd && (
        <form onSubmit={handleAddFilter} className="pt-2 border-t grid grid-cols-2 md:grid-cols-8 gap-2 text-xs" style={{ borderColor: "var(--bi-border)" }}>
          <input
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder={isFa ? "عنوان فیلتر" : "Filter Label"}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
            required
          />
          <select
            value={newDatasetId || datasets[0]?.id || ""}
            onChange={(e) => setNewDatasetId(e.target.value)}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          >
            {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <select
            value={newField}
            onChange={(e) => setNewField(e.target.value)}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
            required
          >
            <option value="">{isFa ? "انتخاب ستون..." : "Select Field..."}</option>
            {(selectedDataset?.fields || []).map((f) => (
              <option key={f.field_name} value={f.field_name}>{f.field_name}</option>
            ))}
          </select>
          <select
            value={newScope}
            onChange={(e) => setNewScope(e.target.value as any)}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <option value="global">{isFa ? "سراسری (همه صفحات)" : "Global (All Pages)"}</option>
            <option value="dashboard">{isFa ? "محدود به این صفحه" : "Page Scope"}</option>
          </select>
          <select
            value={`${newType}:${newOp}`}
            onChange={(e) => {
              const [ft, op] = e.target.value.split(":");
              setNewType(ft);
              setNewOp(op);
            }}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <option value="multi_select:in">Multi Select (Include)</option>
            <option value="multi_select:not_in">Exclude Values</option>
            <option value="dropdown:eq">Dropdown (=)</option>
            <option value="dropdown:neq">Not Equal (!=)</option>
            <option value="date_range:date_range">Date Range (Between)</option>
            <option value="relative_date:relative_date">Relative Date</option>
            <option value="numeric_range:between">Numeric Range (Min/Max)</option>
            <option value="text_search:contains">Text Search (Contains)</option>
            <option value="text_search:starts_with">Text Starts With</option>
            <option value="text_search:ends_with">Text Ends With</option>
            <option value="top_n:top_n">Top N</option>
            <option value="is_null:is_null">Is Null</option>
            <option value="not_null:not_null">Is Not Null</option>
          </select>
          <select
            value={newParentId}
            onChange={(e) => setNewParentId(e.target.value)}
            className="px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <option value="">{isFa ? "مستقل (بدون والد)" : "No Parent (Independent)"}</option>
            {filters.map((pf) => <option key={pf.id} value={pf.id}>Cascade: {pf.name}</option>)}
          </select>
          <label className="flex items-center gap-1 px-2">
            <input type="checkbox" checked={newLocked} onChange={(e) => setNewLocked(e.target.checked)} />
            <span>{isFa ? "قفل" : "Lock"}</span>
          </label>
          <button type="submit" className="px-3 py-1.5 rounded text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
            {isFa ? "ایجاد فیلتر" : "Create Filter"}
          </button>
        </form>
      )}
    </div>
  );
}
