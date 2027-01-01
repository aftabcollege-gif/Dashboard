"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Clock, TimerOff } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfFilterBar from "@/components/perf-eval/PerfFilterBar";
import PerfWidgetCard from "@/components/perf-eval/PerfWidgetCard";
import {
  DEFAULT_PERF_FILTERS,
  fetchPerfBottlenecks,
  fetchPerfScope,
  fmtFaHours,
  fmtFaNum,
  fmtFaPct,
  PerfFilters,
  PerfScopeResponse,
} from "@/lib/perfEval";

const BUCKET_COLORS: Record<string, string> = {
  within_sla: "border-emerald-500/40 bg-emerald-500/5 text-emerald-600 dark:text-emerald-300",
  near_sla: "border-amber-500/40 bg-amber-500/5 text-amber-600 dark:text-amber-300",
  breached_sla: "border-orange-500/40 bg-orange-500/5 text-orange-600 dark:text-orange-300",
  severe_delay: "border-rose-500/40 bg-rose-500/5 text-rose-500",
  no_valid_sla: "border-slate-500/30 bg-slate-500/5 text-slate-500",
};

export default function BottlenecksOverduePage() {
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [selectedBucket, setSelectedBucket] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfBottlenecks({
        dataset_id: filters.dataset_id,
        filters,
        bucket: selectedBucket,
        page,
        page_size: 20,
      });
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در دریافت گلوگاه‌ها و پرونده‌های معوق");
    } finally {
      setLoading(false);
    }
  }, [filters, selectedBucket, page]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const buckets = data?.buckets || [];
  const queue = data?.overdue_cases || {};
  const totalPages = Math.max(1, Math.ceil(Number(queue.total || 0) / 20));

  return (
    <AppShell>
      <PermissionGuard resourceType="perf_eval" action="view_bottlenecks">
        <div className="space-y-4">
          <div>
            <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
              <TimerOff className="w-5 h-5 text-rose-500" />
              تحلیل گلوگاه‌های فرآیندی و پرونده‌های معوق
            </h1>
            <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
              سطل‌بندی وضعیت استاندارد (SLA) با نمایش هم‌زمان «مدت توقف تقویمی» و «ساعت کاری واقعی شیفت ایران با احتساب تعطیلات»
            </p>
          </div>

          <PerfFilterBar
            pageKey="bottlenecks"
            exportSection="bottlenecks"
            filters={filters}
            onChange={(next) => {
              setPage(1);
              setFilters(next);
            }}
            scope={scope}
            dataQuality={data?.data_quality}
          />

          {/* 5 SLA Buckets */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            {buckets.map((b: any) => {
              const active = selectedBucket === b.key;
              return (
                <button
                  key={b.key}
                  type="button"
                  onClick={() => {
                    setPage(1);
                    setSelectedBucket((prev) => (prev === b.key ? null : b.key));
                  }}
                  className={`bi-card p-3.5 text-start border transition ${BUCKET_COLORS[b.key] || ""} ${
                    active ? "ring-2 ring-blue-500" : ""
                  }`}
                >
                  <div className="text-[11px] font-bold">{b.label_fa}</div>
                  <div className="text-2xl font-extrabold mt-1 font-mono">{fmtFaNum(b.count)}</div>
                  <div className="text-[10px] opacity-80 mt-0.5">
                    {active ? "فیلتر فعال (کلیک برای لغو)" : "کلیک برای فیلتر صف"}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Bottleneck Charts */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PerfWidgetCard
              title="گلوگاه گام‌های فرآیندی (درصد عبور از استاندارد و میانه انتظار)"
              loading={loading}
              error={err}
              onRetry={loadData}
              rows={data?.step_bottlenecks || []}
              xKey="step_name"
              series={[
                { key: "sla_breach_pct", label: "عبور از استاندارد %", color: "#ef4444" },
                { key: "median_wait_hours", label: "میانه انتظار (ساعت)", color: "#f59e0b" },
              ]}
              defaultChartType="horizontal_bar"
            />

            <PerfWidgetCard
              title="گلوگاه فرایندها (پرونده معوق و میانگین انتظار)"
              loading={loading}
              error={err}
              rows={data?.process_bottlenecks || []}
              xKey="process_name"
              series={[
                { key: "overdue_active_count", label: "معوق جاری", color: "#ef4444" },
                { key: "avg_wait_hours", label: "میانگین انتظار", color: "#2563eb" },
              ]}
              defaultChartType="bar"
            />
          </div>

          {/* Paginated Overdue Queue with Dual Calendar & Working Dwell Hours */}
          <div className="bi-card p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-bold flex items-center gap-2">
                <Clock className="w-4 h-4 text-amber-500" />
                صف پرونده‌های درگردش و معوق (مجموع: {fmtFaNum(queue.total)})
              </h3>
              <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                ساعت کاری بر پایه تقویم شیفت رسمی ایران (شنبه تا چهارشنبه + تعطیلات رسمی) محاسبه می‌شود.
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">کد پرونده</th>
                    <th className="text-start py-2 px-2">فرایند / گام</th>
                    <th className="text-start py-2 px-2">فرد / دفتر</th>
                    <th className="text-start py-2 px-2">تاریخ ورود (شمسی)</th>
                    <th className="text-start py-2 px-2">توقف تقویمی (ساعت)</th>
                    <th className="text-start py-2 px-2">توقف کاری شیفت (ساعت)</th>
                    <th className="text-start py-2 px-2">استاندارد SLA</th>
                    <th className="text-start py-2 px-2">وضعیت سطل</th>
                  </tr>
                </thead>
                <tbody>
                  {(queue.items || []).map((c: any, idx: number) => (
                    <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-mono font-bold">{c.object_id}</td>
                      <td className="py-2 px-2">
                        <div className="font-semibold">{c.process_name}</div>
                        <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                          {c.step_name}
                        </div>
                      </td>
                      <td className="py-2 px-2">
                        <div>{c.assignee_name}</div>
                        <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                          {c.office_name}
                        </div>
                      </td>
                      <td className="py-2 px-2 font-mono">{c.entered_at_jalali}</td>
                      <td className="py-2 px-2 font-mono font-semibold">{fmtFaHours(c.calendar_dwell_hours)}</td>
                      <td className="py-2 px-2 font-mono font-bold text-blue-600 dark:text-blue-300">
                        {fmtFaHours(c.working_dwell_hours)}
                      </td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(c.sla_hours)}</td>
                      <td className="py-2 px-2">
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${BUCKET_COLORS[c.bucket] || ""}`}>
                          {c.bucket_label_fa}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between pt-2 border-t text-xs" style={{ borderColor: "var(--bi-border)" }}>
              <span>
                صفحه {fmtFaNum(page)} از {fmtFaNum(totalPages)}
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="px-2.5 py-1 rounded border disabled:opacity-40 flex items-center gap-1"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                  قبلی
                </button>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  className="px-2.5 py-1 rounded border disabled:opacity-40 flex items-center gap-1"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  بعدی
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
