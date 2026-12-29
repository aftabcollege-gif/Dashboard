"use client";

import React, { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Flag, Loader2, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { fetchPerfDrillRecords, fmtFaHours, fmtFaNum, PerfFilters } from "@/lib/perfEval";

interface Props {
  open: boolean;
  onClose: () => void;
  title: string;
  filters: PerfFilters;
  metricFilter?: string | null;
  canSubmitAppeal?: boolean;
}

export default function PerfDrillDrawer({
  open,
  onClose,
  title,
  filters,
  metricFilter = null,
  canSubmitAppeal = false,
}: Props) {
  const { showToast } = useBi();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [appealTarget, setAppealTarget] = useState<any>(null);
  const [appealReason, setAppealReason] = useState("wrong_org_attribution");
  const [appealDesc, setAppealDesc] = useState("");
  const [submittingAppeal, setSubmittingAppeal] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPage(1);
  }, [open, metricFilter]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setErr(null);
    fetchPerfDrillRecords({
      dataset_id: filters.dataset_id,
      filters,
      metric_filter: metricFilter,
      page,
      page_size: 20,
    })
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((e: any) => {
        if (alive) setErr(e?.message || "خطا در دریافت ریز رکوردها");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, filters, metricFilter, page]);

  if (!open) return null;

  const total = Number(data?.total || 0);
  const totalPages = Math.max(1, Math.ceil(total / 20));

  const submitAppeal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!appealTarget || !appealDesc.trim()) return;
    setSubmittingAppeal(true);
    try {
      await apiFetch("/performance-evaluation/appeals", {
        method: "POST",
        body: JSON.stringify({
          dataset_id: filters.dataset_id,
          entity_type: "case",
          entity_name: appealTarget.assignee_name || appealTarget.office_name || "پرونده",
          object_id: String(appealTarget.object_id || ""),
          reason_category: appealReason,
          description: appealDesc,
        }),
      });
      showToast("درخواست بازنگری با موفقیت ثبت و در تاریخچه ممیزی ذخیره شد.");
      setAppealTarget(null);
      setAppealDesc("");
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ثبت درخواست");
    } finally {
      setSubmittingAppeal(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex justify-end no-print">
      <div
        className="w-full max-w-5xl h-full bi-surface border-s flex flex-col shadow-2xl"
        style={{ borderColor: "var(--bi-border)" }}
      >
        <div className="p-4 border-b flex items-center justify-between gap-3" style={{ borderColor: "var(--bi-border)" }}>
          <div>
            <h3 className="text-sm font-bold">{title}</h3>
            <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
              ردیابی مستقیم به ریز رکوردهای خام انبار داده (مجموع: {fmtFaNum(total)} رکورد)
            </p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }}>
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-auto p-4 space-y-3">
          {loading ? (
            <div className="py-12 flex items-center justify-center gap-2 text-xs" style={{ color: "var(--bi-muted)" }}>
              <Loader2 className="w-4 h-4 animate-spin" />
              در حال دریافت رکوردهای پشتیبان...
            </div>
          ) : err ? (
            <div className="p-4 rounded-lg border border-red-500/30 bg-red-500/10 text-xs text-red-500">{err}</div>
          ) : !data?.items?.length ? (
            <div className="py-12 text-center text-xs" style={{ color: "var(--bi-muted)" }}>
              رکوردی یافت نشد.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-[11px]">
                <thead>
                  <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="text-start py-2 px-2">کد پرونده</th>
                    <th className="text-start py-2 px-2">فرایند / گام</th>
                    <th className="text-start py-2 px-2">فرد / سمت</th>
                    <th className="text-start py-2 px-2">دفتر / معاونت</th>
                    <th className="text-start py-2 px-2">ورود (شمسی)</th>
                    <th className="text-start py-2 px-2">خروج (شمسی)</th>
                    <th className="text-start py-2 px-2">انتظار</th>
                    <th className="text-start py-2 px-2">استاندارد</th>
                    <th className="text-start py-2 px-2">وضعیت</th>
                    {canSubmitAppeal && <th className="text-start py-2 px-2">بازنگری</th>}
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((r: any, idx: number) => (
                    <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-mono font-semibold">{r.object_id}</td>
                      <td className="py-2 px-2">
                        <div className="font-semibold">{r.process_name}</div>
                        <div style={{ color: "var(--bi-muted)" }}>{r.step_name}</div>
                      </td>
                      <td className="py-2 px-2">
                        <div>{r.assignee_name}</div>
                        <div style={{ color: "var(--bi-muted)" }}>{r.org_post}</div>
                      </td>
                      <td className="py-2 px-2">
                        <div>{r.office_name}</div>
                        <div style={{ color: "var(--bi-muted)" }}>{r.deputy_name}</div>
                      </td>
                      <td className="py-2 px-2 font-mono">{r.entered_at_jalali}</td>
                      <td className="py-2 px-2 font-mono">{r.exited_at_jalali}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(r.wait_hours)}</td>
                      <td className="py-2 px-2 font-mono">{fmtFaHours(r.sla_hours)}</td>
                      <td className="py-2 px-2">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                            r.case_status === "finished"
                              ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                              : r.case_status === "in_progress"
                              ? "bg-amber-500/15 text-amber-600 dark:text-amber-300"
                              : "bg-slate-500/15 text-slate-500"
                          }`}
                        >
                          {r.case_status === "finished" ? "خاتمه یافته" : r.case_status === "in_progress" ? "درگردش" : "نامشخص"}
                        </span>
                        {r.rework_flag ? (
                          <span className="ms-1 px-1.5 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-500">برگشت</span>
                        ) : null}
                      </td>
                      {canSubmitAppeal && (
                        <td className="py-2 px-2">
                          <button
                            type="button"
                            onClick={() => setAppealTarget(r)}
                            className="p-1 rounded border hover:bg-amber-500/10 text-amber-600"
                            style={{ borderColor: "var(--bi-border)" }}
                            title="ثبت درخواست بازنگری / اصلاح داده"
                          >
                            <Flag className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {appealTarget && (
            <form onSubmit={submitAppeal} className="bi-card p-4 space-y-3 border-amber-500/40">
              <div className="flex items-center justify-between">
                <h4 className="text-xs font-bold">ثبت درخواست بازنگری برای پرونده {appealTarget.object_id}</h4>
                <button type="button" onClick={() => setAppealTarget(null)} className="text-xs opacity-60">
                  انصراف
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <select
                  value={appealReason}
                  onChange={(e) => setAppealReason(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg border text-xs bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="wrong_org_attribution">خطای انتساب دفتر/معاونت یا تاریخچه انتقال</option>
                  <option value="external_dependency">تاخیر ناشی از وابستگی به واحد دیگر / مراجع</option>
                  <option value="unrealistic_sla">نامتناسب بودن زمان استاندارد (SLA)</option>
                  <option value="holiday_outage">تداخل با تعطیلات یا قطعی سامانه</option>
                  <option value="other">سایر موارد</option>
                </select>
                <input
                  value={appealDesc}
                  onChange={(e) => setAppealDesc(e.target.value)}
                  placeholder="توضیح مستند برای بررسی مدیر..."
                  required
                  className="px-2.5 py-1.5 rounded-lg border text-xs bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <button
                type="submit"
                disabled={submittingAppeal}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white"
                style={{ background: "var(--bi-primary)" }}
              >
                {submittingAppeal ? "در حال ثبت..." : "ثبت درخواست بازنگری"}
              </button>
            </form>
          )}
        </div>

        <div className="p-3 border-t flex items-center justify-between text-xs" style={{ borderColor: "var(--bi-border)" }}>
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
  );
}
