"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertOctagon,
  Award,
  CheckCircle2,
  EyeOff,
  FileCheck2,
  Lightbulb,
  Sparkles,
} from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfFilterBar from "@/components/perf-eval/PerfFilterBar";
import PerfKpiCard from "@/components/perf-eval/PerfKpiCard";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import {
  DEFAULT_PERF_FILTERS,
  fetchPerfDashboard,
  fetchPerfScope,
  fmtFaHours,
  fmtFaNum,
  fmtFaPct,
  PerfFilters,
  PerfScopeResponse,
} from "@/lib/perfEval";

const CATEGORY_META: Record<string, { label: string; icon: any; cls: string }> = {
  critical_alert: { label: "هشدار عملیاتی بحرانی", icon: AlertOctagon, cls: "border-rose-500/40 bg-rose-500/5 text-rose-500" },
  strength: { label: "نقاط قوت و عملکرد برتر", icon: Award, cls: "border-emerald-500/40 bg-emerald-500/5 text-emerald-600 dark:text-emerald-300" },
  anomaly: { label: "ناهنجاری آماری و کیفیت داده", icon: Sparkles, cls: "border-amber-500/40 bg-amber-500/5 text-amber-600 dark:text-amber-300" },
  recommendation: { label: "پیشنهاد اقدام و بازنگری", icon: Lightbulb, cls: "border-blue-500/40 bg-blue-500/5 text-blue-600 dark:text-blue-300" },
};

export default function ExecutiveReportPage() {
  const { showToast } = useBi();
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [noteByFp, setNoteByFp] = useState<Record<string, string>>({});

  useEffect(() => {
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfDashboard("executive-report", filters);
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در دریافت گزارش هوشمند مدیریتی");
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const updateAlertStatus = async (fp: string, status: string) => {
    try {
      await apiFetch("/performance-evaluation/alerts/state", {
        method: "POST",
        body: JSON.stringify({
          signal_fingerprint: fp,
          status,
          note: noteByFp[fp] || "",
        }),
      });
      showToast("وضعیت سیگنال ثبت و در گزارش ممیزی ذخیره شد.");
      loadData();
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ثبت وضعیت");
    }
  };

  const summary = data?.overall_summary || {};
  const signals = data?.signals || [];

  return (
    <AppShell>
      <PermissionGuard resourceType="perf_eval" action="view_executive">
        <div className="space-y-4">
          {/* Formal Print-Ready Header */}
          <div className="bi-card p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
                <FileCheck2 className="w-5 h-5 text-blue-500" />
                گزارش هوشمند مدیریتی ارزیابی عملکرد
              </h1>
              <p className="text-xs mt-1" style={{ color: "var(--bi-muted)" }}>
                تحلیل قواعدمدار پشتیبان تصمیم بدون حدس‌زدن یا برچسب خودکار — همراه با شواهد عددی، مخرج کسر و ردپای بازنگری
              </p>
            </div>
            <div className="text-[11px] space-y-0.5 text-end" style={{ color: "var(--bi-muted)" }}>
              <div>سطح محدوده: {data?.scope_level || "—"}</div>
              <div>مبنای زمانی: {filters.time_basis}</div>
            </div>
          </div>

          <PerfFilterBar
            pageKey="executive"
            exportSection="executive"
            filters={filters}
            onChange={setFilters}
            scope={scope}
            dataQuality={data?.data_quality}
          />

          {err && (
            <div className="bi-card p-4 border-rose-500/40 text-xs text-rose-500">{err}</div>
          )}

          {/* Executive Summary KPIs */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            <PerfKpiCard label="کل فعالیت‌ها" value={fmtFaNum(summary.activity_count)} accent="blue" />
            <PerfKpiCard label="پرونده‌های یکتا" value={fmtFaNum(summary.unique_cases)} accent="violet" />
            <PerfKpiCard label="نرخ تکمیل" value={fmtFaPct(summary.completion_rate_pct)} accent="emerald" />
            <PerfKpiCard label="میانگین انتظار" value={fmtFaHours(summary.avg_wait_hours)} accent="slate" />
            <PerfKpiCard label="رعایت استاندارد (SLA)" value={fmtFaPct(summary.sla_compliance_pct)} accent="emerald" />
            <PerfKpiCard label="پرونده‌های معوق جاری" value={fmtFaNum(summary.overdue_active_count)} accent="rose" />
          </div>

          {/* Rule-Driven Smart Signals */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold">یافته‌ها و هشدارهای هوشمند مدیریتی ({fmtFaNum(signals.length)} مورد)</h2>
              <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                تمامی یافته‌ها قابل تایید، پیگیری و ثبت یادداشت رسمی هستند.
              </span>
            </div>

            {loading ? (
              <div className="bi-card p-8 text-center text-xs" style={{ color: "var(--bi-muted)" }}>
                در حال تحلیل و تولید سیگنال‌های هوشمند...
              </div>
            ) : signals.length === 0 ? (
              <div className="bi-card p-8 text-center text-xs" style={{ color: "var(--bi-muted)" }}>
                در این محدوده و بازه زمانی، هیچ هشدار یا ناهنجاری قواعدمداری فعال نشده است.
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {signals.map((sig: any, idx: number) => {
                  const meta = CATEGORY_META[sig.category] || CATEGORY_META.recommendation;
                  const Icon = meta.icon;
                  const state = sig.alert_state;
                  return (
                    <div key={idx} className={`bi-card p-4 space-y-2.5 border ${meta.cls}`}>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Icon className="w-4 h-4 shrink-0" />
                          <span className="text-[11px] font-bold">{meta.label}</span>
                        </div>
                        <span className="px-2 py-0.5 rounded-full text-[10px] border font-semibold" style={{ borderColor: "var(--bi-border)", color: "var(--bi-text)" }}>
                          {sig.scope_label}
                        </span>
                      </div>

                      <h3 className="text-sm font-extrabold" style={{ color: "var(--bi-text)" }}>
                        {sig.title_fa}
                      </h3>
                      <p className="text-xs leading-relaxed" style={{ color: "var(--bi-text)" }}>
                        {sig.evidence_summary_fa}
                      </p>

                      {state && (
                        <div className="px-2.5 py-1.5 rounded bg-black/5 dark:bg-white/5 text-[11px]">
                          <strong>وضعیت فعلی:</strong> {state.status} {state.note ? `— ${state.note}` : ""}
                        </div>
                      )}

                      {scope?.role_level !== "report_viewer" && sig.fingerprint && (
                        <div className="pt-2 border-t flex flex-wrap items-center gap-2 no-print" style={{ borderColor: "var(--bi-border)" }}>
                          <input
                            value={noteByFp[sig.fingerprint] || ""}
                            onChange={(e) => setNoteByFp({ ...noteByFp, [sig.fingerprint]: e.target.value })}
                            placeholder="یادداشت مدیریتی (اختیاری)..."
                            className="flex-1 min-w-[140px] px-2 py-1 rounded border text-[11px] bg-transparent"
                            style={{ borderColor: "var(--bi-border)", color: "var(--bi-text)" }}
                          />
                          <button
                            type="button"
                            onClick={() => updateAlertStatus(sig.fingerprint, "acknowledged")}
                            className="px-2.5 py-1 rounded text-[11px] font-semibold bg-emerald-600 text-white inline-flex items-center gap-1"
                          >
                            <CheckCircle2 className="w-3 h-3" />
                            تایید/پیگیری
                          </button>
                          <button
                            type="button"
                            onClick={() => updateAlertStatus(sig.fingerprint, "dismissed")}
                            className="px-2 py-1 rounded border text-[11px] inline-flex items-center gap-1"
                            style={{ borderColor: "var(--bi-border)", color: "var(--bi-text)" }}
                          >
                            <EyeOff className="w-3 h-3" />
                            بستن
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
