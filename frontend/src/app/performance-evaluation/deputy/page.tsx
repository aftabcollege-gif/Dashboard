"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, Building2 } from "lucide-react";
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

export default function DeputyPerformancePage() {
  const router = useRouter();
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [drillMetric, setDrillMetric] = useState<string | null>(null);
  const [drillOpen, setDrillOpen] = useState(false);

  useEffect(() => {
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfDashboard("deputy", filters);
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در دریافت داده‌های عملکرد معاونت");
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
  const offices = data?.offices_table || [];

  return (
    <AppShell>
      <PermissionGuard
        anyOf={[
          ["perf_eval", "view_deputy"],
          ["perf_eval", "view_org"],
        ]}
      >
        <div className="space-y-4">
          <div>
            <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
              <Building2 className="w-5 h-5 text-blue-500" />
              داشبورد ارزیابی عملکرد معاونت: {entity.deputy_name || "—"}
            </h1>
            <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
              سهم هر دفتر از تاخیرهای معاونت، شناسایی دفاتر نیازمند پشتیبانی و پایش روندهای کلان فرایندی
            </p>
          </div>

          <PerfFilterBar
            pageKey="deputy"
            exportSection="deputy"
            filters={filters}
            onChange={setFilters}
            scope={scope}
            dataQuality={data?.data_quality}
          />

          {/* 10 Deputy KPIs */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <PerfKpiCard label="دفاتر زیرمجموعه" value={fmtFaNum(kpis.office_count)} sublabel={`کارکنان فعال: ${fmtFaNum(kpis.active_staff)}`} accent="blue" />
            <PerfKpiCard label="کل فعالیت‌های معاونت" value={fmtFaNum(kpis.total_activities)} sublabel={`پرونده یکتا: ${fmtFaNum(kpis.unique_cases)}`} metricKey="total_activities" metricCatalog={mc} accent="violet" onDrill={scope?.capabilities?.can_view_raw ? () => { setDrillMetric(null); setDrillOpen(true); } : undefined} />
            <PerfKpiCard label="نرخ تکمیل پرونده‌ها" value={fmtFaPct(kpis.completion_rate_pct)} metricKey="completion_rate_pct" metricCatalog={mc} accent="emerald" />
            <PerfKpiCard label="میانگین زمان انتظار" value={fmtFaHours(kpis.avg_wait_hours)} metricKey="avg_wait_hours" metricCatalog={mc} accent="slate" />
            <PerfKpiCard label="میانه زمان انتظار" value={fmtFaHours(kpis.median_wait_hours)} metricKey="median_wait_hours" metricCatalog={mc} accent="blue" />
            <PerfKpiCard label="صدک ۹۰ انتظار (P90)" value={fmtFaHours(kpis.p90_wait_hours)} accent="amber" />
            <PerfKpiCard label="درصد رعایت استاندارد (SLA)" value={fmtFaPct(kpis.sla_compliance_pct)} metricKey="sla_compliance_pct" metricCatalog={mc} accent="emerald" />
            <PerfKpiCard label="پرونده‌های معوق جاری" value={fmtFaNum(kpis.overdue_active_count)} metricKey="overdue_active_count" metricCatalog={mc} accent="rose" onDrill={scope?.capabilities?.can_view_raw ? () => { setDrillMetric("overdue"); setDrillOpen(true); } : undefined} />
            <PerfKpiCard label="دفاتر نیازمند پشتیبانی" value={fmtFaNum((charts.offices_needing_support || []).length)} accent="amber" />
            <PerfKpiCard label="امتیاز عملکرد معاونت (۰-۱۰۰)" value={score.score !== null && score.score !== undefined ? fmtFaNum(score.score, 1) : "—"} metricKey="perf_score" metricCatalog={mc} accent="blue" />
          </div>

          {/* 10 Charts */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PerfWidgetCard
              title="۱. سهم حجم فعالیت دفاتر زیرمجموعه"
              loading={loading}
              error={err}
              onRetry={loadData}
              rows={offices}
              xKey="office_name"
              series={[
                { key: "activity_count", label: "تعداد فعالیت", color: "#2563eb" },
                { key: "unique_cases", label: "پرونده یکتا", color: "#8b5cf6" },
              ]}
              defaultChartType="bar"
              onItemClick={(r) => router.push(`/performance-evaluation/office?office=${encodeURIComponent(r.office_name)}`)}
            />

            <PerfWidgetCard
              title="۲. مقایسه رعایت استاندارد و امتیاز ۰-۱۰۰ دفاتر"
              metricKey="sla_compliance_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={offices}
              xKey="office_name"
              series={[
                { key: "sla_compliance_pct", label: "رعایت SLA %", color: "#10b981" },
                { key: "perf_score", label: "امتیاز ۰-۱۰۰", color: "#2563eb" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۳. سهم هر دفتر از کل تاخیرهای معاونت (%)"
              metricKey="delay_share_pct"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.delay_share_by_office || []}
              xKey="office_name"
              series={[{ key: "delay_share_pct", label: "سهم تاخیر %", color: "#ef4444" }]}
              defaultChartType="donut"
            />

            <PerfWidgetCard
              title="۴. روند ماهانه حجم فعالیت معاونت"
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[{ key: "activity_count", label: "تعداد فعالیت", color: "#2563eb" }]}
              defaultChartType="line"
            />

            <PerfWidgetCard
              title="۵. روند ماهانه رعایت استاندارد (SLA) معاونت"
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
              title="۶. میانگین زمان انتظار در دفاتر زیرمجموعه"
              metricKey="avg_wait_hours"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={offices}
              xKey="office_name"
              series={[{ key: "avg_wait_hours", label: "میانگین انتظار (ساعت)", color: "#0ea5e9" }]}
              defaultChartType="horizontal_bar"
            />

            <PerfWidgetCard
              title="۷. ترکیب و سهم فرایندهای معاونت"
              loading={loading}
              error={err}
              rows={charts.process_distribution || []}
              xKey="process_name"
              series={[{ key: "activity_count", label: "تعداد فعالیت", color: "#8b5cf6" }]}
              defaultChartType="donut"
            />

            <PerfWidgetCard
              title="۸. روند ماهانه تعداد پرونده‌های معوق"
              metricKey="overdue_active_count"
              metricCatalog={mc}
              loading={loading}
              error={err}
              rows={charts.monthly_trend || []}
              xKey="month_ym"
              series={[{ key: "overdue_active_count", label: "معوق جاری", color: "#ef4444" }]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۹. تعداد کارکنان فعال در برابر حجم فعالیت دفاتر"
              loading={loading}
              error={err}
              rows={offices}
              xKey="office_name"
              series={[
                { key: "active_staff", label: "کارکنان فعال", color: "#14b8a6" },
                { key: "overdue_active_count", label: "معوق جاری", color: "#ef4444" },
              ]}
              defaultChartType="bar"
            />

            <PerfWidgetCard
              title="۱۰. دفاتر نیازمند پشتیبانی و مداخله"
              loading={loading}
              error={err}
              emptyReason="همه دفاتر در وضعیت قابل قبول قرار دارند و مورد بحرانی ثبت نشده است."
              rows={charts.offices_needing_support || []}
              xKey="office_name"
              series={[
                { key: "delay_share_pct", label: "سهم تاخیر %", color: "#ef4444" },
                { key: "perf_score", label: "امتیاز ۰-۱۰۰", color: "#f59e0b" },
              ]}
              defaultChartType="horizontal_bar"
            />
          </div>

          {/* Comprehensive Offices Table */}
          <div className="bi-card p-4 space-y-3">
            <h3 className="text-sm font-bold">جدول عملکرد دفاتر زیرمجموعه (کلیک روی دفتر برای ورود به نمای تفصیلی)</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">دفتر</th>
                    <th className="text-start py-2 px-2">کارکنان</th>
                    <th className="text-start py-2 px-2">فعالیت</th>
                    <th className="text-start py-2 px-2">پرونده یکتا</th>
                    <th className="text-start py-2 px-2">میانگین انتظار</th>
                    <th className="text-start py-2 px-2">رعایت SLA %</th>
                    <th className="text-start py-2 px-2">معوق</th>
                    <th className="text-start py-2 px-2">سهم از تاخیر %</th>
                    <th className="text-start py-2 px-2">امتیاز ۰-۱۰۰</th>
                    <th className="text-start py-2 px-2">وضعیت</th>
                  </tr>
                </thead>
                <tbody>
                  {offices.map((o: any, idx: number) => (
                    <tr
                      key={idx}
                      onClick={() => router.push(`/performance-evaluation/office?office=${encodeURIComponent(o.office_name)}`)}
                      className="border-b cursor-pointer hover:bg-blue-500/5"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <td className="py-2 px-2 font-bold">{o.office_name}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(o.active_staff)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(o.activity_count)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(o.unique_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(o.avg_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaPct(o.sla_compliance_pct)}</td>
                      <td className="py-2 px-2 font-mono text-rose-500 font-bold">{fmtFaNum(o.overdue_active_count)}</td>
                      <td className="py-2 px-2 font-mono font-semibold">{fmtFaPct(o.delay_share_pct)}</td>
                      <td className="py-2 px-2 font-mono font-bold text-blue-600 dark:text-blue-300">
                        {o.perf_score !== null && o.perf_score !== undefined ? fmtFaNum(o.perf_score, 1) : "—"}
                      </td>
                      <td className="py-2 px-2">
                        {o.needs_support ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-rose-500/15 text-rose-500">
                            <AlertCircle className="w-3 h-3" />
                            نیازمند پشتیبانی
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-emerald-600 dark:text-emerald-300">
                            عادی
                          </span>
                        )}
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
          title={`ریز رکوردهای معاونت — ${entity.deputy_name || ""}`}
          filters={filters}
          metricFilter={drillMetric}
          canSubmitAppeal={Boolean(scope?.capabilities?.can_submit_appeal)}
        />
      </PermissionGuard>
    </AppShell>
  );
}
