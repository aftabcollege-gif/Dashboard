"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Scale, Users } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfFilterBar from "@/components/perf-eval/PerfFilterBar";
import PerfKpiCard from "@/components/perf-eval/PerfKpiCard";
import PerfWidgetCard from "@/components/perf-eval/PerfWidgetCard";
import PerfDrillDrawer from "@/components/perf-eval/PerfDrillDrawer";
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

export default function OfficePerformancePage() {
  const router = useRouter();
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [drillMetric, setDrillMetric] = useState<string | null>(null);
  const [drillOpen, setDrillOpen] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const sp = new URLSearchParams(window.location.search);
      const off = sp.get("office");
      if (off) setFilters((prev) => ({ ...prev, office: off, offices: [off] }));
    }
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfDashboard("office", filters);
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در دریافت داده‌های عملکرد دفتر");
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
  const staff = data?.staff_matrix || [];

  return (
    <AppShell>
      <PermissionGuard
        anyOf={[
          ["perf_eval", "view_office"],
          ["perf_eval", "view_deputy"],
          ["perf_eval", "view_org"],
        ]}
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
                <Users className="w-5 h-5 text-blue-500" />
                داشبورد ارزیابی عملکرد دفتر: {entity.office_name || "—"}
              </h1>
              <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
                پایش توزیع بار کاری، شاخص توازن جینی، امتیاز وزن‌دار حجم و ماتریس عملکرد کارکنان دفتر
              </p>
            </div>
            {entity.deputy_name && (
              <span className="px-3 py-1 rounded-full border text-xs font-semibold" style={{ borderColor: "var(--bi-border)" }}>
                زیرمجموعه: {entity.deputy_name}
              </span>
            )}
          </div>

          <PerfFilterBar
            pageKey="office"
            exportSection="office"
            filters={filters}
            onChange={setFilters}
            scope={scope}
            dataQuality={data?.data_quality}
          />

          {/* 10 Office KPIs */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <PerfKpiCard label="کارکنان فعال دفتر" value={fmtFaNum(kpis.active_staff)} accent="blue" />
            <PerfKpiCard label="کل فعالیت‌های دفتر" value={fmtFaNum(kpis.total_activities)} sublabel={`پرونده یکتا: ${fmtFaNum(kpis.unique_cases)}`} metricKey="total_activities" metricCatalog={mc} accent="violet" onDrill={scope?.capabilities?.can_view_raw ? () => { setDrillMetric(null); setDrillOpen(true); } : undefined} />
            <PerfKpiCard label="نرخ تکمیل پرونده‌ها" value={fmtFaPct(kpis.completion_rate_pct)} metricKey="completion_rate_pct" metricCatalog={mc} accent="emerald" />
            <PerfKpiCard label="میانگین زمان انتظار" value={fmtFaHours(kpis.avg_wait_hours)} sublabel={`میانه: ${fmtFaHours(kpis.median_wait_hours)}`} metricKey="avg_wait_hours" metricCatalog={mc} accent="slate" />
            <PerfKpiCard label="صدک ۹۰ زمان انتظار (P90)" value={fmtFaHours(kpis.p90_wait_hours)} accent="amber" />
            <PerfKpiCard label="درصد رعایت استاندارد (SLA)" value={fmtFaPct(kpis.sla_compliance_pct)} metricKey="sla_compliance_pct" metricCatalog={mc} accent="emerald" />
            <PerfKpiCard label="پرونده‌های معوق جاری" value={fmtFaNum(kpis.overdue_active_count)} metricKey="overdue_active_count" metricCatalog={mc} accent="rose" onDrill={scope?.capabilities?.can_view_raw ? () => { setDrillMetric("overdue"); setDrillOpen(true); } : undefined} />
            <PerfKpiCard label="تغییر SLA نسبت به دوره قبل" value={kpis.period_change_pct !== null && kpis.period_change_pct !== undefined ? `${fmtFaNum(kpis.period_change_pct, 1)}٪` : "—"} deltaPct={kpis.period_change_pct} accent="blue" />
            <PerfKpiCard label="شاخص عدم تعادل بار (Gini)" value={fmtFaNum(kpis.workload_gini, 3)} sublabel={`نسبت پرکار/کم‌کار: ${fmtFaNum(kpis.workload_imbalance_ratio, 1)}×`} metricKey="workload_gini" metricCatalog={mc} accent="amber" />
            <PerfKpiCard label="امتیاز عملکرد دفتر (۰-۱۰۰)" value={score.score !== null && score.score !== undefined ? fmtFaNum(score.score, 1) : "—"} sublabel="میانگین وزن‌دار حجم" metricKey="perf_score" metricCatalog={mc} accent="blue" />
          </div>

          {/* 10 Charts */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PerfWidgetCard
              title="۱. سهم و توزیع حجم فعالیت بین کارکنان دفتر"
              loading={loading}
              error={err}
              onRetry={loadData}
              rows={staff}
              xKey="assignee_name"
              series={[
                { key: "activity_count", label: "تعداد فعالیت", color: "#2563eb" },
                { key: "unique_cases", label: "پرونده یکتا", color: "#8b5cf6" },
              ]}
              defaultChartType="horizontal_bar"
              onItemClick={(r) => {
                if (!r.is_masked) router.push(`/performance-evaluation/individual?person=${encodeURIComponent(r.assignee_name)}`);
              }}
            />

            <PerfWidgetCard
              title="۲. رتبه عملکرد و رعایت استاندارد SLA در بین کارکنان"
              metricKey="sla_compliance_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={staff}
              xKey="assignee_name"
              series={[
                { key: "sla_compliance_pct", label: "رعایت SLA %", color: "#10b981" },
                { key: "perf_score", label: "امتیاز ۰-۱۰۰", color: "#2563eb" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۳. مقایسه میانگین زمان انتظار و پرونده‌های معوق کارکنان"
              loading={loading}
              error={err}
              rows={staff}
              xKey="assignee_name"
              series={[
                { key: "avg_wait_hours", label: "میانگین انتظار (ساعت)", color: "#0ea5e9" },
                { key: "overdue_active_count", label: "تعداد معوق", color: "#ef4444" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۴. روند ماهانه حجم فعالیت دفتر"
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[{ key: "activity_count", label: "فعالیت", color: "#2563eb" }]}
              defaultChartType="line"
            />

            <PerfWidgetCard
              title="۵. روند ماهانه رعایت استاندارد (SLA) دفتر"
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
              title="۶. توزیع فرایندهای جاری دفتر"
              loading={loading}
              error={err}
              rows={charts.process_distribution || []}
              xKey="process_name"
              series={[{ key: "activity_count", label: "تعداد فعالیت", color: "#8b5cf6" }]}
              defaultChartType="donut"
            />

            <PerfWidgetCard
              title="۷. تحلیل گلوگاه گام‌ها در دفتر"
              loading={loading}
              error={err}
              rows={charts.step_bottlenecks || []}
              xKey="step_name"
              series={[
                { key: "sla_breach_pct", label: "عبور از استاندارد %", color: "#ef4444" },
                { key: "median_wait_hours", label: "میانه انتظار (ساعت)", color: "#f59e0b" },
              ]}
              defaultChartType="horizontal_bar"
            />

            <PerfWidgetCard
              title="۸. روند ماهانه پرونده‌های معوق دفتر"
              metricKey="overdue_active_count"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[{ key: "overdue_active_count", label: "معوق", color: "#ef4444" }]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۹. سهم سمت‌های سازمانی از کار دفتر"
              loading={loading}
              error={err}
              rows={staff.slice(0, 12)}
              xKey="org_post"
              series={[{ key: "activity_count", label: "حجم فعالیت", color: "#14b8a6" }]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۱۰. مقایسه با سایر دفاتر سازمان (گمنام‌سازی شده در سطح دفتر)"
              loading={loading}
              error={err}
              rows={charts.org_office_benchmark || []}
              xKey="office_label"
              series={[
                { key: "sla_compliance_pct", label: "رعایت SLA %", color: "#10b981" },
                { key: "avg_wait_hours", label: "میانگین انتظار", color: "#2563eb" },
              ]}
              defaultChartType="bar"
            />
          </div>

          {/* Staff Matrix Table */}
          <div className="bi-card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold flex items-center gap-2">
                <Scale className="w-4 h-4 text-blue-500" />
                ماتریس کامل عملکرد کارکنان دفتر (کلیک روی فرد برای نمای تفصیلی)
              </h3>
              <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                امتیاز دفتر با وزن‌دهی حجم کار محاسبه می‌شود (نه میانگین ساده).
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">نام فرد</th>
                    <th className="text-start py-2 px-2">سمت</th>
                    <th className="text-start py-2 px-2">فعالیت</th>
                    <th className="text-start py-2 px-2">پرونده یکتا</th>
                    <th className="text-start py-2 px-2">درگردش</th>
                    <th className="text-start py-2 px-2">خاتمه یافته</th>
                    <th className="text-start py-2 px-2">میانگین انتظار</th>
                    <th className="text-start py-2 px-2">رعایت SLA %</th>
                    <th className="text-start py-2 px-2">معوق</th>
                    <th className="text-start py-2 px-2">امتیاز ۰-۱۰۰</th>
                  </tr>
                </thead>
                <tbody>
                  {staff.map((r: any, idx: number) => (
                    <tr
                      key={idx}
                      onClick={() => {
                        if (!r.is_masked) router.push(`/performance-evaluation/individual?person=${encodeURIComponent(r.assignee_name)}`);
                      }}
                      className={`border-b ${r.is_masked ? "" : "cursor-pointer hover:bg-blue-500/5"}`}
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <td className="py-2 px-2 font-semibold">{r.assignee_name}</td>
                      <td className="py-2 px-2">{r.org_post}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(r.activity_count)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(r.unique_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(r.in_progress_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(r.finished_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(r.avg_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaPct(r.sla_compliance_pct)}</td>
                      <td className="py-2 px-2 font-mono text-rose-500 font-bold">{fmtFaNum(r.overdue_active_count)}</td>
                      <td className="py-2 px-2 font-mono font-bold text-blue-600 dark:text-blue-300">
                        {r.perf_score !== null && r.perf_score !== undefined ? fmtFaNum(r.perf_score, 1) : "کم‌نمونه"}
                      </td>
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
          title={`ریز رکوردهای دفتر — ${entity.office_name || ""}`}
          filters={filters}
          metricFilter={drillMetric}
          canSubmitAppeal={Boolean(scope?.capabilities?.can_submit_appeal)}
        />
      </PermissionGuard>
    </AppShell>
  );
}
