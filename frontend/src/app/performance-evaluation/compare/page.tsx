"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import type * as echarts from "echarts";
import { AlertTriangle, CheckCircle2, GitCompare, ShieldAlert } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfFilterBar from "@/components/perf-eval/PerfFilterBar";
import PerfWidgetCard from "@/components/perf-eval/PerfWidgetCard";
import {
  DEFAULT_PERF_FILTERS,
  fetchPerfCompare,
  fetchPerfFilterOptions,
  fetchPerfScope,
  fmtFaHours,
  fmtFaNum,
  fmtFaPct,
  PerfFilters,
  PerfScopeResponse,
} from "@/lib/perfEval";

const SCENARIOS = [
  { key: "offices", labelFa: "مقایسه چند دفتر با یکدیگر" },
  { key: "deputies", labelFa: "مقایسه چند معاونت با یکدیگر" },
  { key: "persons", labelFa: "مقایسه چند فرد با یکدیگر" },
  { key: "person_vs_office", labelFa: "مقایسه فرد با میانگین دفتر" },
  { key: "office_vs_deputy", labelFa: "مقایسه دفتر با میانگین معاونت" },
  { key: "self_vs_peer", labelFa: "مقایسه خود با میانگین هم‌رده‌ها" },
  { key: "two_periods", labelFa: "مقایسه عملکرد در دو بازه زمانی" },
];

export default function ComparePerformancePage() {
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [filters, setFilters] = useState<PerfFilters>(() => ({ ...DEFAULT_PERF_FILTERS }));
  const [scenario, setScenario] = useState("offices");
  const [targets, setTargets] = useState<string[]>([]);
  const [opts, setOpts] = useState<any>({});
  const [periodA, setPeriodA] = useState({ date_from: "1405/01/01", date_to: "1405/03/31" });
  const [periodB, setPeriodB] = useState({ date_from: "1405/04/01", date_to: "1405/06/31" });
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    fetchPerfScope().then(setScope).catch(() => {});
  }, []);

  useEffect(() => {
    fetchPerfFilterOptions(filters)
      .then((res) => setOpts(res?.options || {}))
      .catch(() => {});
  }, [filters]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      const res = await fetchPerfCompare({
        dataset_id: filters.dataset_id,
        scenario,
        targets,
        filters,
        period_a: scenario === "two_periods" ? periodA : undefined,
        period_b: scenario === "two_periods" ? periodB : undefined,
      });
      setData(res);
    } catch (e: any) {
      setErr(e?.message || "خطا در محاسبه مقایسه عملکرد");
    } finally {
      setLoading(false);
    }
  }, [filters, scenario, targets, periodA, periodB]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const candidateTargets: string[] = useMemo(() => {
    if (scenario === "deputies") return opts.deputies || [];
    if (scenario === "persons" || scenario === "person_vs_office" || scenario === "self_vs_peer") return opts.assignees || [];
    return opts.offices || [];
  }, [scenario, opts]);

  const toggleTarget = (val: string) => {
    setTargets((prev) => (prev.includes(val) ? prev.filter((x) => x !== val) : [...prev, val]));
  };

  const items = data?.items || [];
  const comp = data?.comparability || {};

  const radarOption = useMemo<echarts.EChartsOption | null>(() => {
    if (!items.length) return null;
    const maxAct = Math.max(1, ...items.map((x: any) => Number(x.activity_count || 0)));
    const maxUniq = Math.max(1, ...items.map((x: any) => Number(x.unique_cases || 0)));
    return {
      tooltip: { trigger: "item" },
      legend: { bottom: 0, type: "scroll", textStyle: { fontSize: 11 } },
      radar: {
        indicator: [
          { name: "تعداد فعالیت", max: maxAct },
          { name: "پرونده یکتا", max: maxUniq },
          { name: "نرخ تکمیل %", max: 100 },
          { name: "رعایت SLA %", max: 100 },
          { name: "امتیاز ۰-۱۰۰", max: 100 },
        ],
        radius: "62%",
      },
      series: [
        {
          type: "radar",
          data: items.slice(0, 5).map((it: any) => ({
            name: it.label,
            value: [
              Number(it.activity_count || 0),
              Number(it.unique_cases || 0),
              Number(it.completion_rate_pct || 0),
              Number(it.sla_compliance_pct || 0),
              Number(it.perf_score || 0),
            ],
          })),
        },
      ],
    };
  }, [items]);

  return (
    <AppShell>
      <PermissionGuard resourceType="perf_eval" action="compare">
        <div className="space-y-4">
          <div>
            <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
              <GitCompare className="w-5 h-5 text-blue-500" />
              مقایسه عادلانه و چندبعدی عملکرد
            </h1>
            <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
              ۷ سناریوی مقایسه در ۷ معیار استاندارد همراه با محافظ سازگاری آماری و هشدار تفاوت زمینه
            </p>
          </div>

          <PerfFilterBar
            pageKey="compare"
            exportSection="compare"
            filters={filters}
            onChange={setFilters}
            scope={scope}
            dataQuality={data?.data_quality}
            extraControls={
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold">سناریوی مقایسه:</span>
                  {SCENARIOS.map((sc) => (
                    <button
                      key={sc.key}
                      type="button"
                      onClick={() => {
                        setScenario(sc.key);
                        setTargets([]);
                      }}
                      className="px-2.5 py-1.5 rounded-lg border text-[11px] font-semibold transition"
                      style={{
                        background: scenario === sc.key ? "var(--bi-primary)" : "transparent",
                        color: scenario === sc.key ? "#fff" : "var(--bi-text)",
                        borderColor: "var(--bi-border)",
                      }}
                    >
                      {sc.labelFa}
                    </button>
                  ))}
                </div>

                {scenario === "two_periods" ? (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    <div>
                      <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>
                        شروع دوره اول (الف)
                      </label>
                      <input value={periodA.date_from} onChange={(e) => setPeriodA({ ...periodA, date_from: e.target.value })} className="w-full px-2 py-1 rounded border text-xs bg-transparent font-mono" style={{ borderColor: "var(--bi-border)" }} />
                    </div>
                    <div>
                      <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>
                        پایان دوره اول (الف)
                      </label>
                      <input value={periodA.date_to} onChange={(e) => setPeriodA({ ...periodA, date_to: e.target.value })} className="w-full px-2 py-1 rounded border text-xs bg-transparent font-mono" style={{ borderColor: "var(--bi-border)" }} />
                    </div>
                    <div>
                      <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>
                        شروع دوره دوم (ب)
                      </label>
                      <input value={periodB.date_from} onChange={(e) => setPeriodB({ ...periodB, date_from: e.target.value })} className="w-full px-2 py-1 rounded border text-xs bg-transparent font-mono" style={{ borderColor: "var(--bi-border)" }} />
                    </div>
                    <div>
                      <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>
                        پایان دوره دوم (ب)
                      </label>
                      <input value={periodB.date_to} onChange={(e) => setPeriodB({ ...periodB, date_to: e.target.value })} className="w-full px-2 py-1 rounded border text-xs bg-transparent font-mono" style={{ borderColor: "var(--bi-border)" }} />
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-semibold" style={{ color: "var(--bi-muted)" }}>
                      انتخاب اهداف (اختیاری - پیش‌فرض خودکار):
                    </span>
                    {candidateTargets.slice(0, 14).map((t) => {
                      const active = targets.includes(t);
                      return (
                        <button
                          key={t}
                          type="button"
                          onClick={() => toggleTarget(t)}
                          className="px-2 py-1 rounded-full border text-[10px] font-medium transition"
                          style={{
                            background: active ? "rgba(37,99,235,0.16)" : "transparent",
                            borderColor: active ? "var(--bi-primary)" : "var(--bi-border)",
                            color: active ? "var(--bi-primary)" : "var(--bi-text)",
                          }}
                        >
                          {t}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            }
          />

          {/* Comparability Guard Banner */}
          {comp.status && (
            <div
              className={`bi-card p-3.5 border ${
                comp.status === "comparable"
                  ? "border-emerald-500/40 bg-emerald-500/5"
                  : comp.status === "partially_comparable"
                  ? "border-amber-500/40 bg-amber-500/5"
                  : "border-rose-500/40 bg-rose-500/5"
              }`}
            >
              <div className="flex items-start gap-2.5">
                {comp.status === "comparable" ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
                ) : comp.status === "partially_comparable" ? (
                  <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
                ) : (
                  <ShieldAlert className="w-4 h-4 text-rose-500 shrink-0 mt-0.5" />
                )}
                <div className="space-y-1 text-xs">
                  <div className="font-bold">وضعیت هم‌ترازی مقایسه: {comp.label_fa}</div>
                  {comp.warnings_fa?.length > 0 && (
                    <ul className="list-disc ps-4 space-y-0.5 text-[11px]" style={{ color: "var(--bi-muted)" }}>
                      {comp.warnings_fa.map((w: string, i: number) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <PerfWidgetCard
              title="نمودار راداری ۵ شاخص کلیدی مقایسه"
              loading={loading}
              error={err}
              onRetry={loadData}
              customOption={radarOption}
              height={300}
            />

            <PerfWidgetCard
              title="مقایسه امتیاز ترکیبی (۰-۱۰۰) و رعایت استاندارد (SLA)"
              loading={loading}
              error={err}
              rows={items}
              xKey="label"
              series={[
                { key: "perf_score", label: "امتیاز ۰-۱۰۰", color: "#2563eb" },
                { key: "sla_compliance_pct", label: "رعایت SLA %", color: "#10b981" },
                { key: "completion_rate_pct", label: "نرخ تکمیل %", color: "#8b5cf6" },
              ]}
              defaultChartType="bar"
              height={300}
            />
          </div>

          <div className="bi-card p-4 space-y-3">
            <h3 className="text-sm font-bold">جدول تطبیقی ۷ معیار عملکردی</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">موجودیت / بازه</th>
                    <th className="text-start py-2 px-2">فعالیت</th>
                    <th className="text-start py-2 px-2">پرونده یکتا</th>
                    <th className="text-start py-2 px-2">نرخ تکمیل</th>
                    <th className="text-start py-2 px-2">میانگین انتظار</th>
                    <th className="text-start py-2 px-2">میانه انتظار</th>
                    <th className="text-start py-2 px-2">صدک ۹۰ (P90)</th>
                    <th className="text-start py-2 px-2">رعایت SLA %</th>
                    <th className="text-start py-2 px-2">معوق جاری</th>
                    <th className="text-start py-2 px-2">امتیاز ۰-۱۰۰</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it: any, idx: number) => (
                    <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-bold">{it.label}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(it.activity_count)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaNum(it.unique_cases)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaPct(it.completion_rate_pct)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(it.avg_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(it.median_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(it.p90_wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaPct(it.sla_compliance_pct)}</td>
                      <td className="py-2 px-2 font-mono text-rose-500 font-bold">{fmtFaNum(it.overdue_active_count)}</td>
                      <td className="py-2 px-2 font-mono font-bold text-blue-600 dark:text-blue-300">
                        {it.perf_score !== null && it.perf_score !== undefined ? fmtFaNum(it.perf_score, 1) : "کم‌نمونه"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
