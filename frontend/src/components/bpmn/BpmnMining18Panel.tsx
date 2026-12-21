"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Check, Play, Sparkles, X } from "lucide-react";
import BpmnModelerCanvas, { BpmnStepOverlay } from "@/components/bpmn/BpmnModelerCanvas";
import AnnotationLayerPanel from "@/components/analytics/AnnotationLayerPanel";
import { apiFetch } from "@/lib/api";
import { formatBIValue, resolveNumberAbbreviation } from "@/lib/chart-registry";
import { useBi } from "@/lib/context";

export default function BpmnMining18Panel() {
  const { locale, showToast, preferences } = useBi();
  const showToastRef = useRef(showToast);
  showToastRef.current = showToast;
  const analysisReqSeqRef = useRef(0);
  const isFa = locale === "fa";
  const abbreviate = resolveNumberAbbreviation(undefined, undefined, preferences.abbreviate_numbers);

  const [processes, setProcesses] = useState<any[]>([]);
  const [selectedProcId, setSelectedProcId] = useState("");
  const [sourceMode, setSourceMode] = useState<"" | "live_instances" | "offline_dataset" | "external_db">("");
  const [dataSources, setDataSources] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [extSourceId, setExtSourceId] = useState("");
  const [extTableOrQuery, setExtTableOrQuery] = useState("");
  const [offlineDatasetId, setOfflineDatasetId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [stepFilter, setStepFilter] = useState("");
  const [onlyBottlenecks, setOnlyBottlenecks] = useState(false);
  const [procDetail, setProcDetail] = useState<any | null>(null);
  const [mining, setMining] = useState<any | null>(null);
  const [miningError, setMiningError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);

  const loadList = async () => {
    try {
      const [list, srcs, ds] = await Promise.all([
        apiFetch<any[]>("/processes"),
        apiFetch<any[]>("/data-sources").catch(() => []),
        apiFetch<any[]>("/datasets").catch(() => []),
      ]);
      setProcesses(list || []);
      setDataSources(srcs || []);
      setDatasets(ds || []);
      if (srcs?.[0]?.id && !extSourceId) setExtSourceId(srcs[0].id);
      if (ds?.[0]?.id && !offlineDatasetId) setOfflineDatasetId(ds[0].id);
      if (list?.[0]?.id && !selectedProcId) {
        setSelectedProcId(list[0].id);
      }
    } catch {
      // ignore if restricted
    }
  };

  const loadAnalysis = useCallback(async (pid: string, forceRun: boolean = false) => {
    if (!pid) return;
    const reqSeq = ++analysisReqSeqRef.current;
    setRunning(true);
    setMiningError(null);
    if (forceRun) setMining(null);
    try {
      const det = await apiFetch<any>(`/processes/${pid}`);
      if (reqSeq !== analysisReqSeqRef.current) return;
      setProcDetail(det);
      let res: any = null;
      if (!forceRun) {
        const latest = await apiFetch<any>(`/processes/${pid}/snapshots/latest`).catch(() => null);
        if (reqSeq !== analysisReqSeqRef.current) return;
        if (latest && latest.snapshot_id) {
          res = latest;
        }
      }
      if (!res || forceRun) {
        if (forceRun && sourceMode === "external_db" && extSourceId && extTableOrQuery.trim()) {
          await apiFetch(`/processes/${pid}/dataset-link`, {
            method: "POST",
            body: JSON.stringify({
              source_mode: "external_db",
              data_source_id: extSourceId,
              table_or_query: extTableOrQuery.trim(),
              column_mapping: det?.dataset_links?.[0]?.column_mapping || {
                activity: "step_name",
                case_id: "request_id",
                wait_hours: "wait_hours",
                sla_hours: "sla_hours",
                actor: "assignee_name",
                status: "status",
              },
            }),
          });
        } else if (forceRun && sourceMode === "offline_dataset" && offlineDatasetId) {
          await apiFetch(`/processes/${pid}/dataset-link`, {
            method: "POST",
            body: JSON.stringify({
              source_mode: "offline_dataset",
              dataset_id: offlineDatasetId,
              column_mapping: det?.dataset_links?.[0]?.column_mapping || {
                activity: "step_name",
                case_id: "request_id",
                wait_hours: "wait_hours",
                sla_hours: "sla_hours",
                actor: "assignee_name",
                status: "status",
              },
            }),
          });
        }
        const payload: Record<string, any> = {};
        if (sourceMode) payload.source_mode = sourceMode;
        if (dateFrom.trim()) payload.date_from = dateFrom.trim();
        if (dateTo.trim()) payload.date_to = dateTo.trim();
        if (stepFilter.trim()) {
          payload.step_names = stepFilter.split(",").map((x) => x.trim()).filter(Boolean);
        }
        if (onlyBottlenecks) payload.only_bottlenecks = true;
        res = await apiFetch<any>(`/processes/${pid}/analyze`, {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      if (reqSeq !== analysisReqSeqRef.current) return;
      setMining(res);
    } catch (err: any) {
      if (reqSeq !== analysisReqSeqRef.current) return;
      const msg = err.message || "خطا در تحلیل ۱۸ شاخص BPMN";
      setMining(null);
      setMiningError(msg);
      showToastRef.current(msg);
    } finally {
      if (reqSeq === analysisReqSeqRef.current) {
        setRunning(false);
      }
    }
  }, [sourceMode, extSourceId, extTableOrQuery, offlineDatasetId, dateFrom, dateTo, stepFilter, onlyBottlenecks]);

  useEffect(() => {
    loadList();
  }, []);

  useEffect(() => {
    if (selectedProcId) loadAnalysis(selectedProcId, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProcId]);

  const handleSuggestionDecision = async (sugId: string, decision: "approved" | "rejected") => {
    if (!selectedProcId) return;
    try {
      await apiFetch(`/processes/${selectedProcId}/suggestions/${sugId}/decide`, {
        method: "POST",
        body: JSON.stringify({
          status: decision,
          decision_note: decision === "approved" ? "تایید در پنل هوش فرآیندی" : "رد توسط مالک فرآیند",
        }),
      });
      await loadAnalysis(selectedProcId, false);
      showToastRef.current(decision === "approved" ? (isFa ? "پیشنهاد بهبود تایید شد." : "Approved") : (isFa ? "پیشنهاد رد شد." : "Rejected"));
    } catch (err: any) {
      showToastRef.current(err.message);
    }
  };

  const stepRows: any[] = mining?.steps || [];
  const overlays: BpmnStepOverlay[] = useMemo(
    () =>
      stepRows.map((s) => {
        const k = s.kpis || s;
        return {
          bpmn_element_id: s.bpmn_element_id,
          step_name: s.step_name,
          bottleneck_score: Number(s.bottleneck_score || 0),
          bottleneck_level: s.bottleneck_level || "low",
          avg_wait_hours: k.avg_wait_hours,
          volume_count: k.volume_count,
        };
      }),
    [stepRows]
  );

  const pk = mining?.process_kpis || {};
  const totalCases = mining?.total_cases ?? mining?.summary?.total_cases ?? 0;
  const totalRows = mining?.total_rows ?? mining?.summary?.total_events ?? 0;
  const confRate = mining?.conformance_rate ?? mining?.summary?.conformance_rate_pct ?? null;

  return (
    <div className="space-y-4">
      <div className="bi-card p-3 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold">{isFa ? "فرآیند BPMN:" : "BPMN Process:"}</span>
          <select
            value={selectedProcId}
            onChange={(e) => setSelectedProcId(e.target.value)}
            className="px-3 py-1.5 rounded-lg border bg-transparent min-w-[240px]"
            style={{ borderColor: "var(--bi-border)" }}
          >
            {processes.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <select
            value={sourceMode}
            onChange={(e) => setSourceMode(e.target.value as any)}
            className="px-2.5 py-1.5 rounded-lg border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
            title={isFa ? "حالت منبع داده" : "Source Mode"}
          >
            <option value="">{isFa ? "منبع: خودکار (بر اساس اتصال فرآیند)" : "Source: Auto"}</option>
            <option value="live_instances">{isFa ? "نمونه‌های زنده فرآیند" : "Live Instances"}</option>
            <option value="offline_dataset">{isFa ? "دیتاست / اکسل آفلاین" : "Offline Dataset"}</option>
            <option value="external_db">{isFa ? "پایگاه‌داده آنلاین (SQL)" : "Online External DB"}</option>
          </select>
          {sourceMode === "offline_dataset" && datasets.length > 0 && (
            <select
              value={offlineDatasetId}
              onChange={(e) => setOfflineDatasetId(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border bg-transparent max-w-[200px]"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
          )}
          {sourceMode === "external_db" && (
            <>
              <select
                value={extSourceId}
                onChange={(e) => setExtSourceId(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg border bg-transparent max-w-[180px]"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "منبع آنلاین..." : "Data Source..."}</option>
                {dataSources.map((s) => (
                  <option key={s.id} value={s.id}>{s.name} ({s.source_type})</option>
                ))}
              </select>
              <input
                value={extTableOrQuery}
                onChange={(e) => setExtTableOrQuery(e.target.value)}
                placeholder={isFa ? "نام جدول یا SELECT..." : "Table or SELECT..."}
                className="px-2.5 py-1.5 rounded-lg border bg-transparent min-w-[180px]"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </>
          )}
          {mining?.source_provenance?.source_mode && (
            <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-500/10 text-blue-600">
              {mining.source_provenance.source_mode === "external_db"
                ? (isFa ? `دیتابیس آنلاین (${mining.source_provenance.data_source_name || "SQL"})` : `External DB (${mining.source_provenance.data_source_name || "SQL"})`)
                : mining.source_provenance.source_mode === "offline_dataset"
                ? (isFa ? "دیتاست آفلاین" : "Offline Dataset")
                : (isFa ? "فرآیند زنده" : "Live Instances")}
            </span>
          )}
        </div>
        <button
          type="button"
          disabled={running || !selectedProcId}
          onClick={() => loadAnalysis(selectedProcId, true)}
          className="px-4 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5 disabled:opacity-50"
          style={{ background: "var(--bi-primary)" }}
        >
          <Play className="w-3.5 h-3.5" />
          {running ? "..." : isFa ? "اجرای محاسبه ۱۸ KPI و انطباق BPMN" : "Run 18-KPI Mining & Conformance"}
        </button>

        {/* Axis 1: Date Range, Step & Bottleneck Filters */}
        <div className="w-full pt-2 border-t flex flex-wrap items-center gap-2 text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
          <input
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            placeholder={isFa ? "از تاریخ (۱۴۰۵/۰۱/۰۱ یا 2026-01-01)" : "From date (YYYY-MM-DD)"}
            className="px-2.5 py-1 rounded border bg-transparent min-w-[185px]"
            style={{ borderColor: "var(--bi-border)" }}
          />
          <input
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            placeholder={isFa ? "تا تاریخ (۱۴۰۵/۱۲/۲۹ یا 2026-12-31)" : "To date (YYYY-MM-DD)"}
            className="px-2.5 py-1 rounded border bg-transparent min-w-[185px]"
            style={{ borderColor: "var(--bi-border)" }}
          />
          <input
            value={stepFilter}
            onChange={(e) => setStepFilter(e.target.value)}
            placeholder={isFa ? "فیلتر نام گام‌ها (با ویرگول جدا کنید)" : "Step names (comma-separated)"}
            className="px-2.5 py-1 rounded border bg-transparent min-w-[180px]"
            style={{ borderColor: "var(--bi-border)" }}
          />
          <label className="inline-flex items-center gap-1.5 cursor-pointer px-2 py-1 rounded border" style={{ borderColor: "var(--bi-border)" }}>
            <input
              type="checkbox"
              checked={onlyBottlenecks}
              onChange={(e) => setOnlyBottlenecks(e.target.checked)}
            />
            <span>{isFa ? "فقط گام‌های گلوگاه (High/Critical)" : "Only Bottlenecks"}</span>
          </label>
        </div>
      </div>

      {miningError && (
        <div className="p-3 rounded-lg border border-red-500/40 bg-red-500/10 text-xs text-red-500 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{miningError}</span>
        </div>
      )}

      {mining && (
        <>
          {mining.is_stale && (
            <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-xs flex flex-wrap items-center justify-between gap-2 text-amber-700 dark:text-amber-300">
              <div className="flex items-center gap-2 font-semibold">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>
                  {isFa
                    ? "این اسنپ‌شات قدیمی است؛ پس از آخرین تحلیل، داده‌های منبع یا ETL به‌روزرسانی شده‌اند. برای نتایج دقیق دکمه «اجرای محاسبه» را بزنید."
                    : "This snapshot is stale because source dataset rows updated after computation."}
                </span>
              </div>
              <button
                type="button"
                onClick={() => loadAnalysis(selectedProcId, true)}
                className="px-2.5 py-1 rounded bg-amber-600 text-white text-[11px] font-bold"
              >
                {isFa ? "به‌روزرسانی تحلیل" : "Refresh"}
              </button>
            </div>
          )}

          {mining.designed_vs_actual && (
            <div className="bi-card p-3 space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-bold">
                  {isFa ? "مقایسه مدل طراحی‌شده BPMN با اجرای واقعی (Designed vs Actual)" : "Designed BPMN vs Actual Execution"}
                </span>
                <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                  {isFa
                    ? `نسخه مدل: ${mining.designed_vs_actual.process_version_number ?? "—"} · گام‌های منطبق: ${(mining.designed_vs_actual.matched_steps || []).length}`
                    : `Version: ${mining.designed_vs_actual.process_version_number ?? "—"} · Matched: ${(mining.designed_vs_actual.matched_steps || []).length}`}
                </span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2 text-[11px]">
                <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-semibold text-emerald-600 mb-1">
                    {isFa ? `گام‌های منطبق (${(mining.designed_vs_actual.matched_steps || []).length})` : "Matched Steps"}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(mining.designed_vs_actual.matched_steps || []).map((ms: any, idx: number) => (
                      <span key={idx} className="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 text-[10px]">
                        {ms.designed_name || ms.actual_step} {ms.stable_step_id ? `(${ms.stable_step_id})` : ""}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-semibold text-amber-600 mb-1">
                    {isFa ? `گام‌های طراحی‌شده بدون اجرا (${(mining.designed_vs_actual.skipped_designed_steps || []).length})` : "Skipped Designed Steps"}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(mining.designed_vs_actual.skipped_designed_steps || []).map((sk: any, idx: number) => (
                      <span key={idx} className="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-600 text-[10px]">
                        {sk.name || sk.step_name || sk}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-semibold text-rose-600 mb-1">
                    {isFa ? `گام‌های واقعی خارج از مدل (${(mining.designed_vs_actual.undesigned_actual_steps || []).length})` : "Undesigned Actual Steps"}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(mining.designed_vs_actual.undesigned_actual_steps || []).map((ua: any, idx: number) => (
                      <span key={idx} className="px-1.5 py-0.5 rounded bg-rose-500/10 text-rose-600 text-[10px]">
                        {ua.step_name || ua}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
              {Array.isArray(mining.designed_vs_actual.mapping_ambiguities) && mining.designed_vs_actual.mapping_ambiguities.length > 0 && (
                <div className="p-2 rounded border border-amber-500/40 bg-amber-500/10 text-[11px] text-amber-700 dark:text-amber-300">
                  {isFa ? "ابهام در نگاشت گام به شناسه پایدار:" : "Step Mapping Ambiguities:"}{" "}
                  {mining.designed_vs_actual.mapping_ambiguities.map((a: any) => a.actual_step || a.name).join("، ")}
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-2 md:grid-cols-6 gap-3 text-xs">
            {[
              { label: isFa ? "کل پرونده‌ها" : "Total Cases", val: formatBIValue(totalCases, "number", 0, "", abbreviate) },
              { label: isFa ? "کل رویدادها" : "Total Events", val: formatBIValue(totalRows, "number", 0, "", abbreviate) },
              {
                label: isFa ? "نرخ انطباق BPMN" : "Conformance",
                val: confRate != null ? `${confRate}%` : "N/A",
              },
              {
                label: isFa ? "میانگین Lead Time (ساعت)" : "Avg Lead (h)",
                val: pk.avg_lead_time_hours != null ? formatBIValue(pk.avg_lead_time_hours, "number", 2, "", abbreviate) : "N/A",
              },
              {
                label: isFa ? "نرخ پایبندی SLA" : "SLA Compliance",
                val: pk.overall_sla_compliance_pct != null ? `${pk.overall_sla_compliance_pct}%` : "N/A",
              },
              {
                label: isFa ? "حالات انحراف مسیر" : "Deviations",
                val: formatBIValue((mining.deviations || []).length, "number", 0, "", abbreviate),
              },
            ].map((k, idx) => (
              <div key={idx} className="bi-card p-3">
                <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>{k.label}</div>
                <div className="text-lg font-bold mt-1 font-mono">{k.val}</div>
              </div>
            ))}
          </div>

          {Array.isArray(mining.uncomputable_metrics) && mining.uncomputable_metrics.length > 0 && (
            <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-xs space-y-1">
              <div className="font-bold flex items-center gap-1 text-amber-600">
                <AlertTriangle className="w-4 h-4" />
                {isFa ? "شاخص‌های غیرقابل محاسبه به دلیل کمبود ستون یا داده (شفافیت داده‌ای):" : "Uncomputable Metrics (Data Transparency):"}
              </div>
              {mining.uncomputable_metrics.map((u: any, idx: number) => (
                <div key={idx}>
                  • <strong>{u.metric}</strong>: {isFa ? (u.reason_fa || u.reason) : (u.reason_en || u.reason)}
                </div>
              ))}
            </div>
          )}

          {procDetail?.active_version?.bpmn_xml && (
            <BpmnModelerCanvas
              bpmnXml={procDetail.active_version.bpmn_xml}
              editable={false}
              height={430}
              heatmapOverlays={overlays}
              isFa={isFa}
            />
          )}

          <div className="bi-card p-4 overflow-x-auto text-xs space-y-2">
            <div className="font-bold text-sm">{isFa ? "جدول کامل ۱۸ شاخص عملکردی گام‌های فرآیند (18-KPI Matrix)" : "Full 18-KPI Process Step Matrix"}</div>
            <table className="w-full text-start border-collapse min-w-[1150px]">
              <thead>
                <tr className="border-b text-[11px]" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                  <th className="py-2 px-2 text-start">{isFa ? "گام" : "Step"}</th>
                  <th className="py-2 px-2">{isFa ? "حجم" : "Vol"}</th>
                  <th className="py-2 px-2">{isFa ? "در جریان" : "Pending"}</th>
                  <th className="py-2 px-2">{isFa ? "تکمیل" : "Done"}</th>
                  <th className="py-2 px-2">{isFa ? "میانگین انتظار" : "Avg Wait"}</th>
                  <th className="py-2 px-2">{isFa ? "میانه" : "Med"}</th>
                  <th className="py-2 px-2">P90</th>
                  <th className="py-2 px-2">{isFa ? "حداکثر" : "Max"}</th>
                  <th className="py-2 px-2">{isFa ? "سیکل" : "Cycle"}</th>
                  <th className="py-2 px-2">SLA%</th>
                  <th className="py-2 px-2">{isFa ? "نقض SLA%" : "Breach%"}</th>
                  <th className="py-2 px-2">{isFa ? "دوباره‌کاری%" : "Rework%"}</th>
                  <th className="py-2 px-2">{isFa ? "حلقه" : "Loops"}</th>
                  <th className="py-2 px-2">{isFa ? "دست‌به‌دست" : "Handoff"}</th>
                  <th className="py-2 px-2">{isFa ? "سهم جریان%" : "Share%"}</th>
                  <th className="py-2 px-2">{isFa ? "امتیاز گلوگاه" : "Bottleneck"}</th>
                </tr>
              </thead>
              <tbody>
                {stepRows.map((s: any, idx: number) => {
                  const k = s.kpis || s;
                  return (
                    <tr key={idx} className="border-b hover:bg-slate-500/5" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-semibold">{s.step_name}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.volume_count ?? 0}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.pending_count ?? 0}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.completed_count ?? 0}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.avg_wait_hours ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.median_wait_hours ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.p90_wait_hours ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.max_wait_hours ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.cycle_time_hours ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.sla_compliance_pct ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.sla_breach_pct ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.rework_rate_pct ?? "—"}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.loop_count ?? 0}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.handoff_count ?? 0}</td>
                      <td className="py-2 px-2 text-center font-mono">{k.flow_share_pct ?? 0}%</td>
                      <td className="py-2 px-2 text-center">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            s.bottleneck_level === "critical"
                              ? "bg-red-500/15 text-red-600"
                              : s.bottleneck_level === "high"
                              ? "bg-orange-500/15 text-orange-600"
                              : s.bottleneck_level === "medium"
                              ? "bg-amber-500/15 text-amber-600"
                              : "bg-emerald-500/15 text-emerald-600"
                          }`}
                        >
                          {s.bottleneck_score} ({s.bottleneck_level})
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
            <div className="bi-card p-4 space-y-2">
              <div className="font-bold text-sm">{isFa ? "انحرافات انطباق با مدل BPMN" : "BPMN Conformance Deviations"}</div>
              {(mining.deviations || []).length === 0 ? (
                <div style={{ color: "var(--bi-muted)" }}>{isFa ? "انحرافی ثبت نشده است." : "No conformance deviations."}</div>
              ) : (
                <div className="space-y-1.5 max-h-60 overflow-auto">
                  {mining.deviations.map((d: any, i: number) => (
                    <div key={i} className="p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="flex items-center justify-between font-semibold">
                        <span>{d.case_code || d.case_id} — {d.deviation_type}</span>
                        <span className="text-amber-600">{d.to_step || d.from_step || d.actual_step}</span>
                      </div>
                      <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>{d.description || d.detail}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bi-card p-4 space-y-2">
              <div className="font-bold text-sm flex items-center gap-1.5">
                <Sparkles className="w-4 h-4" style={{ color: "var(--bi-primary)" }} />
                {isFa ? "پیشنهادهای بهبود مبتنی بر شواهد (تایید/رد مدیر)" : "Evidence-Backed Improvement Suggestions"}
              </div>
              {(mining.suggestions || []).length === 0 ? (
                <div style={{ color: "var(--bi-muted)" }}>{isFa ? "پیشنهادی یافت نشد." : "No suggestions."}</div>
              ) : (
                <div className="space-y-2 max-h-64 overflow-auto">
                  {mining.suggestions.map((sg: any) => (
                    <div key={sg.id} className="p-2.5 rounded border space-y-1" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold">{sg.title}</span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-slate-500/15">{sg.status}</span>
                      </div>
                      <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>{sg.rationale}</div>
                      {(sg.status === "proposed" || sg.status === "pending") && (
                        <div className="flex gap-2 pt-1">
                          <button
                            type="button"
                            onClick={() => handleSuggestionDecision(sg.id, "approved")}
                            className="px-2.5 py-1 rounded bg-emerald-600 text-white text-[11px] flex items-center gap-1"
                          >
                            <Check className="w-3 h-3" /> {isFa ? "تایید" : "Approve"}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleSuggestionDecision(sg.id, "rejected")}
                            className="px-2.5 py-1 rounded border border-red-500/40 text-red-500 text-[11px] flex items-center gap-1"
                          >
                            <X className="w-3 h-3" /> {isFa ? "رد" : "Reject"}
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <AnnotationLayerPanel domain="process_intel" targetRefId={selectedProcId} />
        </>
      )}
    </div>
  );
}
