"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  CheckCircle2,
  Download,
  Filter,
  Info,
  Plus,
  Printer,
  RotateCcw,
  Save,
  Trash2,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { hasAnyPermission } from "@/lib/permissions";
import PerfDatasetAddModal from "@/components/perf-eval/PerfDatasetAddModal";
import {
  DEFAULT_PERF_FILTERS,
  downloadPerfExport,
  fetchPerfFilterOptions,
  fmtFaNum,
  PerfFilters,
  PerfScopeResponse,
  PerfTimeBasis,
  TIME_BASIS_OPTIONS,
} from "@/lib/perfEval";

interface Props {
  pageKey: string;
  exportSection: "individual" | "office" | "deputy" | "bottlenecks" | "executive" | "compare";
  filters: PerfFilters;
  onChange: (next: PerfFilters) => void;
  scope: PerfScopeResponse | null;
  dataQuality?: any;
  extraControls?: React.ReactNode;
}

export default function PerfFilterBar({
  pageKey,
  exportSection,
  filters,
  onChange,
  scope,
  dataQuality,
  extraControls,
}: Props) {
  const { user, showToast, dataRevision } = useBi();
  const [optionsPayload, setOptionsPayload] = useState<any>(null);
  const [presets, setPresets] = useState<any[]>([]);
  const [presetName, setPresetName] = useState("");
  const [showPresetModal, setShowPresetModal] = useState(false);
  const [showAddDatasetModal, setShowAddDatasetModal] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(true);

  const canAddDataset =
    Boolean(scope?.capabilities?.can_manage_settings) ||
    hasAnyPermission(user, [
      ["perf_eval", "manage_settings"],
      ["dataset", "add"],
      ["dataset", "edit"],
    ]);

  useEffect(() => {
    let alive = true;
    fetchPerfFilterOptions(filters)
      .then((res) => {
        if (!alive) return;
        setOptionsPayload(res);
        if (!filters.dataset_id && res?.dataset?.id) {
          onChange({ ...filters, dataset_id: res.dataset.id });
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    filters.dataset_id,
    filters.time_basis,
    filters.deputies.join("|"),
    filters.offices.join("|"),
    filters.processes.join("|"),
    dataRevision,
  ]);

  useEffect(() => {
    apiFetch<any[]>(`/performance-evaluation/presets?page_key=${encodeURIComponent(pageKey)}`)
      .then((list) => setPresets(list || []))
      .catch(() => {});
  }, [pageKey]);

  const opts = optionsPayload?.options || {};
  const caps = optionsPayload?.capabilities || {};
  const availableDatasets = optionsPayload?.available_datasets || [];
  const allOrgDatasets = optionsPayload?.all_datasets || availableDatasets;

  const canChangeDeputy = !scope || scope.role_level === "executive_admin" || scope.role_level === "report_viewer";
  const canChangeOffice = !scope || scope.role_level !== "regular_user";
  const canChangeAssignee = !scope || scope.role_level !== "regular_user";

  const handleSavePreset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!presetName.trim()) return;
    try {
      const created = await apiFetch<any>("/performance-evaluation/presets", {
        method: "POST",
        body: JSON.stringify({
          page_key: pageKey,
          name: presetName.trim(),
          is_default: false,
          config_json: { filters },
        }),
      });
      setPresets((prev) => [created, ...prev]);
      setPresetName("");
      setShowPresetModal(false);
      showToast("پیش‌تنظیم شخصی با موفقیت ذخیره شد.");
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ذخیره پیش‌تنظیم");
    }
  };

  const handleApplyPreset = (p: any) => {
    const f = p?.config_json?.filters;
    if (f) {
      onChange({ ...DEFAULT_PERF_FILTERS, ...f });
      showToast(`پیش‌تنظیم «${p.name}» اعمال شد.`);
    }
  };

  const handleDeletePreset = async (id: string) => {
    try {
      await apiFetch(`/performance-evaluation/presets/${id}`, { method: "DELETE" });
      setPresets((prev) => prev.filter((x) => x.id !== id));
    } catch {
      // ignore
    }
  };

  const runExport = async (fmt: "excel" | "pdf" | "csv") => {
    setExporting(fmt);
    try {
      await downloadPerfExport({
        dataset_id: filters.dataset_id,
        section: exportSection,
        format: fmt,
        filters,
      });
      showToast(`خروجی ${fmt.toUpperCase()} آماده دانلود شد.`);
    } catch (ex: any) {
      showToast(ex?.message || "خطا در تولید خروجی");
    } finally {
      setExporting(null);
    }
  };

  const selectSingleOrClear = (key: "deputies" | "offices" | "assignees" | "org_posts" | "processes" | "steps" | "activity_types", val: string) => {
    const next: PerfFilters = { ...filters, [key]: val ? [val] : [] };
    if (key === "deputies") {
      next.offices = [];
      next.assignees = [];
      next.office = undefined;
      next.person = undefined;
    }
    if (key === "offices") {
      next.assignees = [];
      next.person = undefined;
    }
    if (key === "processes") {
      next.steps = [];
    }
    onChange(next);
  };

  return (
    <div className="space-y-2.5">
      <div className="bi-card p-3.5 space-y-3 no-print">
        {/* Top Row: Dataset, Time Basis, Presets & Exports */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="px-2.5 py-1.5 rounded-lg border text-xs font-bold flex items-center gap-1.5"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Filter className="w-3.5 h-3.5 text-blue-500" />
              <span>فیلترهای یکپارچه</span>
            </button>

            {availableDatasets.length > 0 && (
              <select
                data-help-key="perf_dataset_select"
                value={filters.dataset_id || optionsPayload?.dataset?.id || ""}
                onChange={(e) => onChange({ ...DEFAULT_PERF_FILTERS, dataset_id: e.target.value })}
                className="px-2.5 py-1.5 rounded-lg border text-xs bg-transparent font-medium"
                style={{ borderColor: "var(--bi-border)" }}
                title="انتخاب منبع داده فرآیندی"
              >
                {availableDatasets.map((d: any) => (
                  <option key={d.id} value={d.id}>
                    دیتاست: {d.name}
                  </option>
                ))}
              </select>
            )}

            {canAddDataset && (
              <button
                type="button"
                data-help-key="perf_add_dataset"
                onClick={() => setShowAddDatasetModal(true)}
                className="px-2.5 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 inline-flex items-center gap-1"
                title="افزودن یا آپلود دیتاست جدید در ارزیابی عملکرد"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>افزودن دیتاست</span>
              </button>
            )}

            {/* Time Basis Selector */}
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] font-semibold" style={{ color: "var(--bi-muted)" }}>
                مبنای زمانی:
              </span>
              <select
                data-help-key="perf_time_basis"
                value={filters.time_basis}
                onChange={(e) => onChange({ ...filters, time_basis: e.target.value as PerfTimeBasis })}
                className="px-2.5 py-1.5 rounded-lg border text-xs bg-transparent font-semibold text-blue-600 dark:text-blue-300"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {TIME_BASIS_OPTIONS.map((tb) => {
                  const disabled = tb.value === "exited_at" && caps.has_exited_at === false;
                  return (
                    <option key={tb.value} value={tb.value} disabled={disabled}>
                      {tb.labelFa}
                      {disabled ? " (در این دیتاست موجود نیست)" : ""}
                    </option>
                  );
                })}
              </select>
            </div>
          </div>

          {/* Actions: Presets, Reset, Print, Exports */}
          <div className="flex flex-wrap items-center gap-1.5">
            {presets.length > 0 && (
              <select
                defaultValue=""
                onChange={(e) => {
                  const p = presets.find((x) => x.id === e.target.value);
                  if (p) handleApplyPreset(p);
                  e.target.value = "";
                }}
                className="px-2 py-1.5 rounded-lg border text-[11px] bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">پیش‌تنظیم‌های من ({fmtFaNum(presets.length)})</option>
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              onClick={() => setShowPresetModal((v) => !v)}
              className="px-2.5 py-1.5 rounded-lg border text-[11px] font-medium hover:opacity-80 flex items-center gap-1"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Bookmark className="w-3.5 h-3.5 text-violet-500" />
              <span>ذخیره نما</span>
            </button>

            <button
              type="button"
              onClick={() =>
                onChange({
                  ...DEFAULT_PERF_FILTERS,
                  dataset_id: filters.dataset_id,
                  time_basis: filters.time_basis,
                })
              }
              className="px-2.5 py-1.5 rounded-lg border text-[11px] font-medium hover:opacity-80 flex items-center gap-1"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>بازنشانی</span>
            </button>

            <button
              type="button"
              onClick={() => window.print()}
              className="px-2.5 py-1.5 rounded-lg border text-[11px] font-medium hover:opacity-80 flex items-center gap-1"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Printer className="w-3.5 h-3.5" />
              <span>چاپ</span>
            </button>

            {scope?.capabilities?.can_export && (
              <>
                <button
                  type="button"
                  disabled={!!exporting}
                  onClick={() => runExport("excel")}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-white bg-emerald-600 hover:bg-emerald-700 flex items-center gap-1 disabled:opacity-50"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>{exporting === "excel" ? "..." : "Excel"}</span>
                </button>
                <button
                  type="button"
                  disabled={!!exporting}
                  onClick={() => runExport("pdf")}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold text-white bg-rose-600 hover:bg-rose-700 flex items-center gap-1 disabled:opacity-50"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>{exporting === "pdf" ? "..." : "PDF فارسی"}</span>
                </button>
              </>
            )}
          </div>
        </div>

        {/* Save Preset Form */}
        {showPresetModal && (
          <form onSubmit={handleSavePreset} className="p-2.5 rounded-lg border flex flex-wrap items-center gap-2 bg-violet-500/5" style={{ borderColor: "var(--bi-border)" }}>
            <input
              value={presetName}
              onChange={(e) => setPresetName(e.target.value)}
              placeholder="نام پیش‌تنظیم شخصی (مثلاً گزارش ماهانه اداره کل)..."
              required
              className="flex-1 min-w-[200px] px-2.5 py-1.5 rounded border text-xs bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
            />
            <button type="submit" className="px-3 py-1.5 rounded text-xs font-semibold text-white bg-violet-600 flex items-center gap-1">
              <Save className="w-3.5 h-3.5" />
              ذخیره
            </button>
            {presets.map((p) => (
              <span key={p.id} className="inline-flex items-center gap-1 px-2 py-1 rounded border text-[10px]" style={{ borderColor: "var(--bi-border)" }}>
                <button type="button" onClick={() => handleApplyPreset(p)} className="hover:underline">
                  {p.name}
                </button>
                <button type="button" onClick={() => handleDeletePreset(p.id)} className="text-red-500">
                  <Trash2 className="w-3 h-3" />
                </button>
              </span>
            ))}
          </form>
        )}

        {/* Cascading Dimensions Row */}
        {expanded && (
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9 gap-2 pt-1 border-t" style={{ borderColor: "var(--bi-border)" }}>
            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                از تاریخ (شمسی/میلادی)
              </label>
              <input
                value={filters.date_from || ""}
                onChange={(e) => onChange({ ...filters, date_from: e.target.value || undefined })}
                placeholder="مثلاً 1405/01/01"
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent font-mono"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                تا تاریخ
              </label>
              <input
                value={filters.date_to || ""}
                onChange={(e) => onChange({ ...filters, date_to: e.target.value || undefined })}
                placeholder="مثلاً 1405/06/31"
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent font-mono"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                معاونت
              </label>
              <select
                disabled={!canChangeDeputy}
                value={filters.deputies[0] || ""}
                onChange={(e) => selectSingleOrClear("deputies", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent disabled:opacity-60"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{canChangeDeputy ? "همه معاونت‌ها" : scope?.allowed_deputies[0] || "محدود"}</option>
                {(opts.deputies || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                دفتر / واحد
              </label>
              <select
                disabled={!canChangeOffice}
                value={filters.offices[0] || ""}
                onChange={(e) => selectSingleOrClear("offices", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent disabled:opacity-60"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{canChangeOffice ? "همه دفاتر" : scope?.allowed_offices[0] || "محدود"}</option>
                {(opts.offices || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                فرد اقدام‌کننده
              </label>
              <select
                disabled={!canChangeAssignee}
                value={filters.assignees[0] || ""}
                onChange={(e) => selectSingleOrClear("assignees", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent disabled:opacity-60"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{canChangeAssignee ? "همه افراد" : scope?.allowed_assignees[0] || "کاربر جاری"}</option>
                {(opts.assignees || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                سمت / پست
              </label>
              <select
                value={filters.org_posts[0] || ""}
                onChange={(e) => selectSingleOrClear("org_posts", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">همه سمت‌ها</option>
                {(opts.org_posts || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                فرایند
              </label>
              <select
                value={filters.processes[0] || ""}
                onChange={(e) => selectSingleOrClear("processes", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">همه فرایندها</option>
                {(opts.processes || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                گام
              </label>
              <select
                value={filters.steps[0] || ""}
                onChange={(e) => selectSingleOrClear("steps", e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">همه گام‌ها</option>
                {(opts.steps || []).map((v: string) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[10px] font-semibold mb-1" style={{ color: "var(--bi-muted)" }}>
                وضعیت پرونده
              </label>
              <select
                value={filters.status}
                onChange={(e) => onChange({ ...filters, status: e.target.value })}
                className="w-full px-2 py-1.5 rounded-lg border text-xs bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="all">همه وضعیت‌ها</option>
                <option value="finished">خاتمه یافته</option>
                <option value="in_progress">در گردش</option>
                <option value="unknown">نامشخص</option>
              </select>
            </div>
          </div>
        )}

        {extraControls && <div className="pt-2 border-t" style={{ borderColor: "var(--bi-border)" }}>{extraControls}</div>}
      </div>

      {/* Data Quality & Historical Org Attribution Transparency Banner */}
      {dataQuality && (
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg border text-[11px] bi-surface" style={{ borderColor: "var(--bi-border)" }}>
          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-1 font-bold text-emerald-600 dark:text-emerald-300">
              <CheckCircle2 className="w-3.5 h-3.5" />
              امتیاز کیفیت داده: {fmtFaNum(dataQuality.dq_score, 1)}٪
            </span>
            <span style={{ color: "var(--bi-muted)" }}>
              پرونده در گردش: {fmtFaNum(dataQuality.open_cases_pct, 1)}٪ | بدون زمان انتظار: {fmtFaNum(dataQuality.missing_wait_pct, 1)}٪ | بدون SLA: {fmtFaNum(dataQuality.missing_sla_pct, 1)}٪
            </span>
          </div>
          {dataQuality.historical_attribution_limited ? (
            <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-300 font-medium">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
              {dataQuality.historical_attribution_note}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 text-blue-600 dark:text-blue-300 font-medium">
              <Info className="w-3.5 h-3.5 shrink-0" />
              مجهز به تاریخچه انتساب زمانی پرسنل ({dataQuality.attribution_mode})
            </span>
          )}
        </div>
      )}

      <PerfDatasetAddModal
        open={showAddDatasetModal}
        onClose={() => setShowAddDatasetModal(false)}
        allOrgDatasets={allOrgDatasets}
        onDatasetAdded={(newDatasetId) => {
          onChange({ ...DEFAULT_PERF_FILTERS, dataset_id: newDatasetId });
        }}
      />
    </div>
  );
}
