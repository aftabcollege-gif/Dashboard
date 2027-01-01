"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, CheckCircle2, Cpu, Download, Search, ShieldAlert, Trash2, XCircle } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import { apiDownload, apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";

export default function MonitoringAdminPage() {
  const { user, locale, showToast } = useBi();
  const isFa = locale === "fa";
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [perf, setPerf] = useState<any>(null);
  const [telemetry, setTelemetry] = useState<any | null>(null);
  const [bgJobs, setBgJobs] = useState<any[]>([]);
  const [systemErrors, setSystemErrors] = useState<any[]>([]);
  const [errSourceFilter, setErrSourceFilter] = useState<string>("");
  const [errStatusFilter, setErrStatusFilter] = useState<string>("open");
  const [selectedError, setSelectedError] = useState<any>(null);
  const [search, setSearch] = useState("");
  const [selectedDiff, setSelectedDiff] = useState<any>(null);
  const [loadErrors, setLoadErrors] = useState<string[]>([]);

  const load = useCallback(async () => {
    const errs: string[] = [];
    const errQuery = new URLSearchParams();
    if (errStatusFilter) errQuery.set("status", errStatusFilter);
    if (errSourceFilter) errQuery.set("source", errSourceFilter);
    errQuery.set("limit", "100");
    const [logsRes, perfRes, telRes, jobsRes, sysErrRes] = await Promise.allSettled([
      apiFetch(`/monitoring/audit-logs?search=${encodeURIComponent(search)}&limit=100`),
      apiFetch("/monitoring/performance"),
      apiFetch("/monitoring/form-telemetry"),
      apiFetch("/jobs?limit=25"),
      apiFetch(`/monitoring/errors?${errQuery.toString()}`),
    ]);
    if (logsRes.status === "fulfilled") {
      setAuditLogs(Array.isArray(logsRes.value) ? logsRes.value : []);
    } else {
      errs.push(`Audit Logs: ${logsRes.reason?.message || "Failed to load"}`);
    }
    if (perfRes.status === "fulfilled") {
      setPerf(perfRes.value || null);
    } else {
      errs.push(`Performance Telemetry: ${perfRes.reason?.message || "Failed to load"}`);
    }
    if (telRes.status === "fulfilled") {
      setTelemetry(telRes.value || null);
    }
    if (jobsRes.status === "fulfilled") {
      setBgJobs(Array.isArray(jobsRes.value) ? jobsRes.value : []);
    }
    if (sysErrRes.status === "fulfilled") {
      setSystemErrors(Array.isArray(sysErrRes.value?.errors) ? sysErrRes.value.errors : []);
    }
    setLoadErrors(errs);
  }, [search, errStatusFilter, errSourceFilter]);

  useEffect(() => {
    if (user) load();
  }, [user, load]);

  const handleInvalidateCache = async () => {
    try {
      await apiFetch("/monitoring/cache/invalidate", { method: "POST" });
      showToast("Layer 3 Cache invalidated");
      await load();
    } catch (err: any) {
      showToast(err?.message || "Failed to invalidate cache");
    }
  };

  const handleExportAudit = async () => {
    try {
      await apiDownload("/monitoring/audit-logs/export", "audit_logs.csv");
    } catch (err: any) {
      showToast(err?.message || "Failed to export audit logs");
    }
  };

  const handleResolveError = async (errId: string) => {
    try {
      await apiFetch(`/monitoring/errors/${errId}/resolve`, { method: "POST" });
      showToast(isFa ? "خطا به عنوان حل‌شده علامت‌گذاری شد" : "Error marked resolved");
      load();
    } catch (err: any) {
      showToast(err?.message || "Failed to resolve error");
    }
  };

  return (
    <AppShell>
      <PermissionGuard resourceType="admin" action="view" fallbackPath="/">
        <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold flex items-center gap-2">
              <Activity className="w-5 h-5" style={{ color: "var(--bi-primary)" }} /> Performance Monitor & Security Audit Trail
            </h1>
            <p className="text-xs mt-1" style={{ color: "var(--bi-muted)" }}>
              Three-layer observability: Cache hit ratio, slowest queries, system CPU/RAM/DuckDB metrics, and immutable before/after audit diffs.
            </p>
          </div>
          <div className="flex gap-2">
            <button onClick={handleInvalidateCache} className="px-3 py-2 rounded-lg border text-xs font-semibold flex items-center gap-1" style={{ borderColor: "var(--bi-border)", background: "var(--bi-card)" }}>
              <Trash2 className="w-3.5 h-3.5 text-amber-500" /> Clear Cache
            </button>
            <button onClick={handleExportAudit} className="px-3 py-2 rounded-lg text-xs font-semibold text-white flex items-center gap-1" style={{ background: "var(--bi-primary)" }}>
              <Download className="w-3.5 h-3.5" /> Export Audit CSV
            </button>
          </div>
        </div>

        {loadErrors.length > 0 && (
          <div className="p-3 rounded-xl border border-red-500/40 bg-red-500/10 text-xs space-y-1 text-red-400">
            <div className="font-bold text-red-500 flex items-center gap-1.5">
              <ShieldAlert className="w-4 h-4 shrink-0" />
              Failed to load monitoring data:
            </div>
            {loadErrors.map((e, i) => (
              <div key={i}>{e}</div>
            ))}
          </div>
        )}

        {/* Performance Telemetry */}
        {perf && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
              <div className="bi-card p-3.5"><div className="opacity-70">Cache Hit Ratio</div><div className="text-xl font-bold text-emerald-500 mt-1">{perf.cache.hit_ratio_percent}%</div></div>
              <div className="bi-card p-3.5"><div className="opacity-70">Cache Hits / Misses</div><div className="text-xl font-bold mt-1">{perf.cache.hits} / {perf.cache.misses}</div></div>
              <div className="bi-card p-3.5"><div className="opacity-70">Avg Widget / Dash</div><div className="text-xl font-bold mt-1">{perf.averages.widget_load_ms} / {perf.averages.dashboard_load_ms} ms</div></div>
              <div className="bi-card p-3.5"><div className="opacity-70">CPU / Process RAM</div><div className="text-xl font-bold mt-1">{perf.system.cpu_percent}% / {perf.system.memory_mb} MB</div></div>
              <div className="bi-card p-3.5"><div className="opacity-70">Warehouse DuckDB</div><div className="text-xl font-bold mt-1">{(perf.system.warehouse_size_bytes / (1024 * 1024)).toFixed(2)} MB</div></div>
            </div>

            {perf.slowest_queries?.length > 0 && (
              <div className="bi-card p-4 text-xs space-y-2">
                <h2 className="text-sm font-bold flex items-center gap-1.5"><Cpu className="w-4 h-4 text-amber-500" /> Top Slowest Executed Queries</h2>
                <div className="space-y-1">
                  {perf.slowest_queries.map((q: any, i: number) => (
                    <div key={i} className="flex justify-between p-2 rounded border font-mono text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                      <span>Query Hash: {q.query_hash} ({q.status})</span>
                      <span className="font-bold text-amber-500">{q.execution_ms} ms ({q.rows_returned} rows)</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Audit Logs */}
        <div className="bi-card p-5 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold">Audit & Security Logs ({auditLogs.length})</h2>
            <div className="flex gap-2">
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search action, username, resource..." className="px-3 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
              <button onClick={load} className="px-3 py-1.5 rounded border font-semibold flex items-center gap-1" style={{ borderColor: "var(--bi-border)" }}>
                <Search className="w-3.5 h-3.5" /> Filter
              </button>
            </div>
          </div>

          <div className="overflow-x-auto max-h-96">
            <table className="w-full">
              <thead>
                <tr className="border-b text-start" style={{ borderColor: "var(--bi-border)" }}>
                  <th className="py-2 text-start">Time</th>
                  <th className="py-2 text-start">Actor</th>
                  <th className="py-2 text-start">Action</th>
                  <th className="py-2 text-start">Target</th>
                  <th className="py-2 text-start">Status</th>
                  <th className="py-2 text-start">Diff</th>
                </tr>
              </thead>
              <tbody>
                {auditLogs.map((a) => (
                  <tr key={a.id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                    <td className="py-2 whitespace-nowrap">{new Date(a.created_at).toLocaleString()}</td>
                    <td className="py-2 font-semibold">{a.username || "system"}</td>
                    <td className="py-2 font-mono">{a.action}</td>
                    <td className="py-2">{a.resource_type} {a.resource_id ? a.resource_id.slice(0, 8) : ""}</td>
                    <td className="py-2">
                      <span className={a.status === "success" ? "text-emerald-500 font-semibold" : "text-red-500 font-semibold"}>{a.status}</span>
                    </td>
                    <td className="py-2">
                      {(a.before || a.after) && (
                        <button onClick={() => setSelectedDiff(a)} className="underline text-blue-500">Inspect</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {selectedDiff && (
            <div className="p-3 rounded border font-mono text-[11px] grid grid-cols-2 gap-3" style={{ borderColor: "var(--bi-border)" }}>
              <div><div className="font-bold mb-1">Before:</div><pre className="overflow-x-auto">{JSON.stringify(selectedDiff.before, null, 2)}</pre></div>
              <div><div className="font-bold mb-1">After:</div><pre className="overflow-x-auto">{JSON.stringify(selectedDiff.after, null, 2)}</pre></div>
            </div>
          )}
        </div>

        {/* Form Validation Telemetry & Background Jobs */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 text-xs">
          <div className="bi-card p-4 space-y-2">
            <h2 className="text-sm font-bold">Form Validation Telemetry (Privacy-Safe Aggregated)</h2>
            {telemetry?.summary?.length ? (
              <div className="space-y-1.5 max-h-60 overflow-auto">
                {telemetry.summary.map((t: any, idx: number) => (
                  <div key={idx} className="p-2 rounded border flex items-center justify-between" style={{ borderColor: "var(--bi-border)" }}>
                    <span>
                      <strong>{t.form_name}</strong> · <code>{t.field_key}</code> ({t.error_code})
                    </span>
                    <span className="font-mono font-bold text-amber-500">{t.total}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="opacity-70 py-4">No validation telemetry events logged yet.</div>
            )}
          </div>

          <div className="bi-card p-4 space-y-2">
            <h2 className="text-sm font-bold">Background Jobs & Cooperative Cancellation</h2>
            {bgJobs.length ? (
              <div className="space-y-1.5 max-h-60 overflow-auto">
                {bgJobs.map((j) => (
                  <div key={j.id} className="p-2 rounded border flex items-center justify-between gap-2" style={{ borderColor: "var(--bi-border)" }}>
                    <div>
                      <div className="font-semibold">{j.title || j.job_type}</div>
                      <div className="text-[11px] opacity-70">{j.status} · {j.progress_pct}%</div>
                    </div>
                    {(j.status === "queued" || j.status === "running") && !j.cancel_requested && (
                      <button
                        type="button"
                        onClick={async () => {
                          await apiFetch(`/jobs/${j.id}/cancel`, { method: "POST" });
                          showToast("Cancellation requested");
                          load();
                        }}
                        className="px-2.5 py-1 rounded border border-red-500/40 text-red-500 flex items-center gap-1"
                      >
                        <XCircle className="w-3.5 h-3.5" /> Cancel
                      </button>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="opacity-70 py-4">No background jobs in queue.</div>
            )}
          </div>
        </div>

        {/* Axis 4: Central System Error Center (Backend + Frontend) */}
        <div className="bi-card p-5 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-bold flex items-center gap-1.5">
              <ShieldAlert className="w-4 h-4 text-red-500" />
              {isFa ? `مرکز مدیریت خطاهای سیستم (${systemErrors.length})` : `Central System Error Log (${systemErrors.length})`}
            </h2>
            <div className="flex flex-wrap gap-2">
              <select
                value={errSourceFilter}
                onChange={(e) => setErrSourceFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded border text-xs"
                style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "همه منابع (سرور + کلاینت)" : "All Sources"}</option>
                <option value="backend">Backend (500 / Exceptions)</option>
                <option value="frontend">Frontend (UI / Boundaries)</option>
              </select>
              <select
                value={errStatusFilter}
                onChange={(e) => setErrStatusFilter(e.target.value)}
                className="px-2.5 py-1.5 rounded border text-xs"
                style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
              >
                <option value="open">{isFa ? "باز (حل‌نشده)" : "Open"}</option>
                <option value="resolved">{isFa ? "حل‌شده" : "Resolved"}</option>
                <option value="all">{isFa ? "همه" : "All"}</option>
              </select>
            </div>
          </div>

          {systemErrors.length > 0 ? (
            <div className="overflow-x-auto max-h-80">
              <table className="w-full">
                <thead>
                  <tr className="border-b text-start" style={{ borderColor: "var(--bi-border)" }}>
                    <th className="py-2 text-start">{isFa ? "زمان" : "Time"}</th>
                    <th className="py-2 text-start">{isFa ? "منبع" : "Source"}</th>
                    <th className="py-2 text-start">{isFa ? "کد خطا / شناسه درخواست" : "Code / Request ID"}</th>
                    <th className="py-2 text-start">{isFa ? "مسیر" : "Route"}</th>
                    <th className="py-2 text-start">{isFa ? "پیام خطا" : "Message"}</th>
                    <th className="py-2 text-start">{isFa ? "عملیات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody>
                  {systemErrors.map((e) => (
                    <tr key={e.id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 whitespace-nowrap">{e.created_at ? new Date(e.created_at).toLocaleString() : "—"}</td>
                      <td className="py-2">
                        <span className={`px-2 py-0.5 rounded font-semibold ${e.source === "backend" ? "bg-red-500/15 text-red-500" : "bg-amber-500/15 text-amber-500"}`}>
                          {e.source}
                        </span>
                      </td>
                      <td className="py-2 font-mono text-[11px]">
                        <div>{e.error_code}</div>
                        {e.request_id && <div className="opacity-70">{e.request_id}</div>}
                      </td>
                      <td className="py-2 font-mono text-[11px] max-w-[180px] truncate">{e.route || "—"}</td>
                      <td className="py-2 max-w-[260px] truncate">{e.message}</td>
                      <td className="py-2 whitespace-nowrap flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setSelectedError(selectedError?.id === e.id ? null : e)}
                          className="underline text-blue-500"
                        >
                          {isFa ? "جزئیات" : "Inspect"}
                        </button>
                        {!e.resolved && (
                          <button
                            type="button"
                            onClick={() => handleResolveError(e.id)}
                            className="px-2 py-0.5 rounded bg-emerald-600 text-white font-semibold inline-flex items-center gap-1"
                          >
                            <CheckCircle2 className="w-3 h-3" /> {isFa ? "حل شد" : "Resolve"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="opacity-70 py-4">{isFa ? "هیچ خطای سیستمی ثبت نشده است." : "No matching system errors recorded."}</div>
          )}

          {selectedError && (
            <div className="p-3 rounded-lg border font-mono text-[11px] space-y-2" style={{ borderColor: "var(--bi-border)" }}>
              <div className="flex justify-between font-bold">
                <span>{selectedError.error_code} · {selectedError.request_id || selectedError.id}</span>
                <button type="button" onClick={() => setSelectedError(null)} className="underline">Close</button>
              </div>
              <div>{selectedError.message}</div>
              {selectedError.stack_preview && (
                <pre className="p-2 rounded bg-slate-500/10 overflow-x-auto max-h-48 whitespace-pre-wrap">{selectedError.stack_preview}</pre>
              )}
            </div>
          )}
        </div>
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
