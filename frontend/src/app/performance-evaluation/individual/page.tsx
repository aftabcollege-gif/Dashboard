"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Award, Flag, ShieldCheck, UserCheck } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfFilterBar from "@/components/perf-eval/PerfFilterBar";
import PerfKpiCard from "@/components/perf-eval/PerfKpiCard";
import PerfWidgetCard from "@/components/perf-eval/PerfWidgetCard";
import PerfDrillDrawer from "@/components/perf-eval/PerfDrillDrawer";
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

export default function IndividualPerformancePage() {
  const { showToast } = useBi();
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [drillMetric, setDrillMetric] = useState<string | null>(null);
  const [drillOpen, setDrillOpen] = useState(false);

  const [appealOpen, setAppealOpen] = useState(false);
  const [appealReason, setAppealReason] = useState("wrong_org_attribution");
  const [appealDesc, setAppealDesc] = useState("");
  const [submittingAppeal, setSubmittingAppeal] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const sp = new URLSearchParams(window.location.search);
      const p = sp.get("person");
      if (p) setFilters((prev) => ({ ...prev, person: p, assignees: [p] }));
    }
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfDashboard("individual", filters);
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در دریافت داده‌های عملکرد فرد");
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const entity = data?.entity || {};
  const kpis = data?.kpis || {};
  const score = data?.score || {};
  const charts = data?.charts || {};
  const mc = data?.metric_catalog || {};
  const peer = charts.peer_benchmark || {};
  const lowSampleNote = score?.sample_status === "low_sample" ? "نمونه کم (غیرقطعی)" : null;

  const openDrill = (metric: string | null = null) => {
    setDrillMetric(metric);
    setDrillOpen(true);
  };

  const handleSubmitAppeal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!appealDesc.trim()) return;
    setSubmittingAppeal(true);
    try {
      await apiFetch("/performance-evaluation/appeals", {
        method: "POST",
        body: JSON.stringify({
          dataset_id: filters.dataset_id,
          entity_type: "individual",
          entity_name: entity.person || filters.person || "کاربر",
          reason_category: appealReason,
          description: appealDesc,
        }),
      });
      showToast("درخواست بازنگری عملکرد فردی ثبت شد.");
      setAppealOpen(false);
      setAppealDesc("");
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ثبت درخواست");
    } finally {
      setSubmittingAppeal(false);
    }
  };

  return (
    <AppShell>
      <PermissionGuard
        anyOf={[
          ["perf_eval", "view_self"],
          ["perf_eval", "view_office"],
          ["perf_eval", "view_deputy"],
          ["perf_eval", "view_org"],
        ]}
      >
        <div className="space-y-4">
          {/* Header & Identity Card */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
                <UserCheck className="w-5 h-5 text-blue-500" />
                داشبورد ارزیابی عملکرد فرد
              </h1>
              <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
                پایش کامل حجم فعالیت، پایداری فرآیندی، رعایت زمان استاندارد و مقایسه شفاف با هم‌رده‌های هم‌سمت
              </p>
            </div>
            {scope?.capabilities?.can_submit_appeal && (
              <button
                type="button"
                onClick={() => setAppealOpen((v) => !v)}
                className="px-3 py-1.5 rounded-lg border text-xs font-semibold hover:bg-amber-500/10 text-amber-600 dark:text-amber-300 flex items-center gap-1.5 no-print"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <Flag className="w-3.5 h-3.5" />
                درخواست بازنگری / اصلاح داده
              </button>
            )}
          </div>

          <PerfFilterBar
            pageKey="individual"
            exportSection="individual"
            filters={filters}
            onChange={setFilters}
            scope={scope}
            dataQuality={data?.data_quality}
          />

          {appealOpen && (
            <form onSubmit={handleSubmitAppeal} className="bi-card p-4 space-y-3 border-amber-500/40 no-print">
              <h3 className="text-xs font-bold">ثبت درخواست بازنگری عملکرد برای «{entity.person || "فرد انتخابی"}»</h3>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <select
                  value={appealReason}
                  onChange={(e) => setAppealReason(e.target.value)}
                  className="px-2.5 py-2 rounded-lg border text-xs bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="wrong_org_attribution">خطای انتساب دفتر/معاونت</option>
                  <option value="external_dependency">وابستگی به واحد بیرونی</option>
                  <option value="unrealistic_sla">نامتناسب بودن استاندارد (SLA)</option>
                  <option value="holiday_outage">تداخل با تعطیلات/قطعی</option>
                  <option value="other">سایر</option>
                </select>
                <input
                  value={appealDesc}
                  onChange={(e) => setAppealDesc(e.target.value)}
                  placeholder="توضیح و مستندات بازنگری..."
                  required
                  className="sm:col-span-2 px-2.5 py-2 rounded-lg border text-xs bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setAppealOpen(false)} className="px-3 py-1.5 rounded border text-xs" style={{ borderColor: "var(--bi-border)" }}>
                  بستن
                </button>
                <button type="submit" disabled={submittingAppeal} className="px-4 py-1.5 rounded text-xs font-semibold text-white" style={{ background: "var(--bi-primary)" }}>
                  {submittingAppeal ? "در حال ارسال..." : "ارسال درخواست"}
                </button>
              </div>
            </form>
          )}

          {/* Individual Identity & Score Banner */}
          <div className="bi-card p-4 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-base font-extrabold">{entity.person || "—"}</span>
                {entity.org_post && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-blue-500/15 text-blue-600 dark:text-blue-300">
                    {entity.org_post}
                  </span>
                )}
                {entity.office_name && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium border" style={{ borderColor: "var(--bi-border)" }}>
                    {entity.office_name}
                  </span>
                )}
                {entity.deputy_name && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium border" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    {entity.deputy_name}
                  </span>
                )}
              </div>
              <div className="text-[11px] flex items-center gap-2 flex-wrap" style={{ color: "var(--bi-muted)" }}>
                <span>وضعیت نمونه: {score.confidence_label_fa || "نامشخص"}</span>
                <span>•</span>
                <span>نسخه مدل امتیازدهی: {score.formula_version || "1.0.0"}</span>
              </div>
            </div>

            <div className="flex items-center gap-4">
              <div className="text-center px-4 py-2 rounded-xl border bg-blue-500/5" style={{ borderColor: "rgba(37,99,235,0.3)" }}>
                <div className="text-[10px] font-semibold" style={{ color: "var(--bi-muted)" }}>
                  امتیاز ترکیبی عملکرد (۰ تا ۱۰۰)
                </div>
                <div className="text-2xl font-extrabold text-blue-600 dark:text-blue-300 flex items-center justify-center gap-1">
                  <Award className="w-5 h-5" />
                  {score.score !== null && score.score !== undefined ? fmtFaNum(score.score, 1) : "ناقص"}
                </div>
              </div>
            </div>
          </div>

          {/* 12 Executive Individual KPI Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-3">
            <PerfKpiCard label="کل فعالیت‌های ثبت‌شده" value={fmtFaNum(kpis.total_activities)} metricKey="total_activities" metricCatalog={mc} accent="blue" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill() : undefined} />
            <PerfKpiCard label="پرونده‌های یکتا" value={fmtFaNum(kpis.unique_cases)} metricKey="unique_cases" metricCatalog={mc} accent="violet" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill() : undefined} />
            <PerfKpiCard label="پرونده‌های خاتمه‌یافته" value={fmtFaNum(kpis.finished_cases)} sublabel={`نرخ تکمیل: ${fmtFaPct(kpis.completion_rate_pct)}`} metricKey="completion_rate_pct" metricCatalog={mc} accent="emerald" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill("finished") : undefined} />
            <PerfKpiCard label="پرونده‌های در گردش" value={fmtFaNum(kpis.in_progress_cases)} accent="amber" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill("in_progress") : undefined} />
            <PerfKpiCard label="میانگین زمان انتظار" value={fmtFaHours(kpis.avg_wait_hours)} metricKey="avg_wait_hours" metricCatalog={mc} accent="slate" />
            <PerfKpiCard label="میانه زمان انتظار" value={fmtFaHours(kpis.median_wait_hours)} sublabel={`صدک ۹۰: ${fmtFaHours(kpis.p90_wait_hours)}`} metricKey="median_wait_hours" metricCatalog={mc} accent="blue" />
            <PerfKpiCard label="درصد رعایت استاندارد (SLA)" value={fmtFaPct(kpis.sla_compliance_pct)} metricKey="sla_compliance_pct" metricCatalog={mc} accent="emerald" />
            <PerfKpiCard label="درصد عبور از استاندارد" value={fmtFaPct(kpis.sla_breach_pct)} metricKey="sla_breach_pct" metricCatalog={mc} accent="rose" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill("sla_breach") : undefined} />
            <PerfKpiCard label="پرونده‌های معوق جاری" value={fmtFaNum(kpis.overdue_active_count)} sublabel={`فاقد SLA: ${fmtFaNum(kpis.missing_sla_open_count)}`} metricKey="overdue_active_count" metricCatalog={mc} accent="rose" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill("overdue") : undefined} />
            <PerfKpiCard label="نرخ بازگشت و اصلاح" value={fmtFaPct(kpis.rework_rate_pct)} metricKey="rework_rate_pct" metricCatalog={mc} accent="amber" onDrill={scope?.capabilities?.can_view_raw ? () => openDrill("rework") : undefined} />
            <PerfKpiCard label="مقایسه با هم‌رده‌ها" value={peer?.k_anonymity_ok ? fmtFaPct(peer?.peer_sla_compliance_pct) : "محرمانه"} sublabel={peer?.k_anonymity_ok ? `میانگین فعالیت هم‌رده‌ها: ${fmtFaNum(peer?.peer_median_activities, 0)}` : peer?.reason_fa} accent="violet" />
            <PerfKpiCard label="امتیاز عملکرد ۰-۱۰۰" value={score.score !== null && score.score !== undefined ? fmtFaNum(score.score, 1) : "—"} sublabel={score.confidence_label_fa} metricKey="perf_score" metricCatalog={mc} accent="blue" />
          </div>

          {/* 10 Analytical Charts */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PerfWidgetCard
              title="۱. روند ماهانه حجم فعالیت (تقویم شمسی)"
              subtitle="تعداد کل فعالیت‌ها در هر ماه شمسی بر اساس مبنای زمانی انتخاب‌شده"
              metricKey="total_activities"
              metricCatalog={mc}
              loading={loading}
              error={err}
              onRetry={loadData}
              lowSampleNote={lowSampleNote}
              canViewRaw={scope?.capabilities?.can_view_raw}
              onDrillRaw={() => openDrill()}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[
                { key: "activity_count", label: "تعداد فعالیت", color: "#2563eb" },
                { key: "unique_cases", label: "پرونده یکتا", color: "#8b5cf6" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۲. روند ماهانه زمان انتظار (میانگین و میانه) در برابر SLA"
              metricKey="median_wait_hours"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[
                { key: "avg_wait_hours", label: "میانگین انتظار", color: "#0ea5e9" },
                { key: "median_wait_hours", label: "میانه انتظار", color: "#10b981" },
                { key: "avg_sla_hours", label: "زمان استاندارد", color: "#f59e0b" },
              ]}
              defaultChartType="line"
            />

            <PerfWidgetCard
              title="۳. مقایسه وضعیت پرونده‌ها (خاتمه‌یافته / در گردش)"
              metricKey="completion_rate_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.status_breakdown || []}
              xKey="label"
              series={[{ key: "value", label: "تعداد", color: "#10b981" }]}
              defaultChartType="donut"
            />

            <PerfWidgetCard
              title="۴. توزیع نوع فعالیت و نقش اقدام"
              loading={loading}
              error={err}
              rows={charts.activity_type_breakdown || []}
              xKey="label"
              series={[{ key: "value", label: "تعداد", color: "#8b5cf6" }]}
              defaultChartType="horizontal_bar"
            />

            <PerfWidgetCard
              title="۵. عملکرد در گام‌های مختلف (تعداد و رعایت استاندارد)"
              loading={loading}
              error={err}
              rows={charts.step_performance || []}
              xKey="step_name"
              series={[
                { key: "activity_count", label: "تعداد فعالیت", color: "#2563eb" },
                { key: "sla_breach_pct", label: "عبور از استاندارد %", color: "#ef4444" },
              ]}
              defaultChartType="horizontal_bar"
            />

            <PerfWidgetCard
              title="۶. زمان انتظار در برابر استاندارد در فرایندهای اصلی"
              metricKey="sla_compliance_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.process_sla_and_share || []}
              xKey="process_name"
              series={[
                { key: "avg_wait_hours", label: "میانگین انتظار", color: "#2563eb" },
                { key: "avg_sla_hours", label: "استاندارد", color: "#f59e0b" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۷. سطل‌بندی مدت توقف پرونده‌های باز جاری"
              metricKey="overdue_active_count"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.open_dwell_buckets || []}
              xKey="bucket"
              series={[{ key: "count", label: "تعداد پرونده باز", color: "#f59e0b" }]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۸. روند ماهانه رعایت استاندارد SLA (درصد)"
              metricKey="sla_compliance_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[{ key: "sla_compliance_pct", label: "رعایت SLA %", color: "#10b981" }]}
              defaultChartType="area"
            />

            <PerfWidgetCard
              title="۹. مقایسه فرد با میانگین هم‌رده‌های هم‌سمت (حریم خصوصی k ≥ ۳)"
              subtitle={peer?.k_anonymity_ok ? `بر پایه ${fmtFaNum(peer.peer_count)} همکار هم‌سمت` : undefined}
              loading={loading}
              error={err}
              lockedReason={!peer?.k_anonymity_ok ? peer?.reason_fa || "تعداد هم‌رده‌ها کمتر از حد نصاب محرمانگی است." : null}
              rows={
                peer?.k_anonymity_ok
                  ? [
                      {
                        metric: "نرخ رعایت SLA %",
                        self_val: kpis.sla_compliance_pct || 0,
                        peer_val: peer.peer_sla_compliance_pct || 0,
                      },
                      {
                        metric: "نرخ تکمیل %",
                        self_val: kpis.completion_rate_pct || 0,
                        peer_val: peer.peer_completion_rate_pct || 0,
                      },
                      {
                        metric: "میانگین انتظار (ساعت)",
                        self_val: kpis.avg_wait_hours || 0,
                        peer_val: peer.peer_avg_wait_hours || 0,
                      },
                      {
                        metric: "میانه انتظار (ساعت)",
                        self_val: kpis.median_wait_hours || 0,
                        peer_val: peer.peer_median_wait_hours || 0,
                      },
                    ]
                  : []
              }
              xKey="metric"
              series={[
                { key: "self_val", label: entity.person || "فرد", color: "#2563eb" },
                { key: "peer_val", label: "میانگین هم‌رده‌ها", color: "#10b981" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۱۰. شفافیت مؤلفه‌های امتیاز ۰ تا ۱۰۰"
              metricKey="perf_score"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={(score?.components || []).map((c: any) => ({
                label: c.label_fa,
                component_score: c.score ?? 0,
                weight_pct: c.weight_pct,
              }))}
              xKey="label"
              series={[
                { key: "component_score", label: "امتیاز مؤلفه (۰-۱۰۰)", color: "#2563eb" },
                { key: "weight_pct", label: "وزن %", color: "#8b5cf6" },
              ]}
              defaultChartType="horizontal_bar"
            />
          </div>

          {/* 10-Column Detail Table */}
          <div className="bi-card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-500" />
                جدول جامع تفکیک فرایند و گام‌های فرد
              </h3>
              {scope?.capabilities?.can_view_raw && (
                <button
                  type="button"
                  onClick={() => openDrill()}
                  className="px-3 py-1 rounded-lg border text-xs font-semibold hover:opacity-80 no-print"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  مشاهده همه رکوردهای خام
                </button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">فرایند</th>
                    <th className="text-start py-2 px-2">گام</th>
                    <th className="text-start py-2 px-2">تعداد فعالیت</th>
                    <th className="text-start py-2 px-2">پرونده یکتا</th>
                    <th className="text-start py-2 px-2">خاتمه‌یافته</th>
                    <th className="text-start py-2 px-2">درگردش</th>
                    <th className="text-start py-2 px-2">میانگین انتظار</th>
                    <th className="text-start py-2 px-2">میانه انتظار</th>
                    <th className="text-start py-2 px-2">استاندارد</th>
                    <th className="text-start py-2 px-2">عبور از استاندارد %</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.detail_table || []).map((row: any, idx: number) => (
                    <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-semibold">{row.process_name}</td>
                      <td className="py-2 px-2">{row.step_name}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(row.activity_count)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(row.unique_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(row.finished_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(row.in_progress_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(row.avg_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(row.median_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(row.avg_sla_hours)}</td>
                      <td className="py-2 px-2 font-mono font-bold">{fmtFaPct(row.sla_breach_pct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <PerfDrillDrawer
          open={drillOpen}
          onClose={() => setDrillOpen(false)}
          title={`ریز رکوردهای عملکرد فردی — ${entity.person || ""}`}
          filters={filters}
          metricFilter={drillMetric}
          canSubmitAppeal={Boolean(scope?.capabilities?.can_submit_appeal)}
        />
      </PermissionGuard>
    </AppShell>
  );
}
