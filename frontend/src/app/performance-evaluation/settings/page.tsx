"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Bell,
  CalendarClock,
  Check,
  History,
  Plus,
  Save,
  Shield,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import PerfDatasetAddModal from "@/components/perf-eval/PerfDatasetAddModal";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { fetchPerfScope, fmtFaNum, PerfScopeResponse } from "@/lib/perfEval";

const FIELD_KEYS = [
  { key: "process_field", labelFa: "نام فرایند" },
  { key: "step_field", labelFa: "نام گام *" },
  { key: "request_id_field", labelFa: "شناسه پرونده (object_id) *" },
  { key: "row_id_field", labelFa: "شناسه ردیف (id)" },
  { key: "entered_at_field", labelFa: "زمان ورود به کارتابل *" },
  { key: "exited_at_field", labelFa: "زمان خروج از کارتابل" },
  { key: "wait_field", labelFa: "زمان انتظار واقعی *" },
  { key: "standard_time_field", labelFa: "زمان استاندارد / SLA" },
  { key: "status_field", labelFa: "وضعیت پرونده" },
  { key: "assignee_field", labelFa: "فرد اقدام‌کننده" },
  { key: "org_post_field", labelFa: "سمت سازمانی" },
  { key: "office_field", labelFa: "دفتر / واحد" },
  { key: "deputy_field", labelFa: "معاونت" },
  { key: "activity_type_field", labelFa: "نوع فعالیت" },
];

export default function PerfEvalSettingsPage() {
  const { showToast } = useBi();
  const [scope, setScope] = useState<PerfScopeResponse | null>(null);
  const [tab, setTab] = useState<"weights" | "mapping" | "alerts" | "org" | "appeals">("weights");
  const [settingsData, setSettingsData] = useState<any>(null);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [perfDatasets, setPerfDatasets] = useState<any[]>([]);
  const [allOrgDatasets, setAllOrgDatasets] = useState<any[]>([]);
  const [showAddDatasetModal, setShowAddDatasetModal] = useState(false);
  const [appeals, setAppeals] = useState<any[]>([]);
  const [orgAssigns, setOrgAssigns] = useState<any[]>([]);
  const [scopeBindings, setScopeBindings] = useState<any[]>([]);
  const [saving, setSaving] = useState(false);

  // Editable config state
  const [weights, setWeights] = useState<Record<string, number>>({
    sla_compliance: 35,
    throughput: 25,
    completion_rate: 20,
    backlog_control: 10,
    improvement_trend: 10,
  });
  const [thresholds, setThresholds] = useState<Record<string, any>>({
    min_events_for_score: 5,
    k_anonymity_min: 3,
    missing_component_policy: "renormalize_active",
    severe_delay_multiplier: 2.0,
    near_sla_ratio: 0.75,
  });
  const [fieldMap, setFieldMap] = useState<Record<string, string>>({});
  const [changelog, setChangelog] = useState("");

  // New Alert Rule
  const [newRule, setNewRule] = useState({
    code: "",
    title_fa: "",
    metric_key: "sla_compliance_pct",
    operator: "lt",
    threshold_value: 60,
    severity: "warning",
  });

  // New Org Assignment
  const [newOrg, setNewOrg] = useState({
    assignee_name: "",
    org_post: "",
    office_name: "",
    deputy_name: "",
    valid_from: "1405/01/01",
    valid_to: "",
  });

  // New Appeal
  const [newAppeal, setNewAppeal] = useState({
    entity_type: "individual",
    entity_name: "",
    object_id: "",
    reason_category: "wrong_org_attribution",
    description: "",
  });
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({});

  const loadAll = useCallback(async (overrideDatasetId?: string) => {
    const dsParam = overrideDatasetId ?? selectedDatasetId;
    try {
      const sc = await fetchPerfScope();
      setScope(sc);
      if (!sc.capabilities.can_manage_settings) {
        setTab("appeals");
      }
      const settingsUrl = dsParam
        ? `/performance-evaluation/settings?dataset_id=${encodeURIComponent(dsParam)}`
        : "/performance-evaluation/settings";
      const [sRes, aRes, dsRes] = await Promise.all([
        apiFetch<any>(settingsUrl),
        apiFetch<any[]>("/performance-evaluation/appeals"),
        apiFetch<any>("/performance-evaluation/datasets").catch(() => null),
      ]);
      setSettingsData(sRes);
      if (!dsParam && sRes?.dataset?.id) {
        setSelectedDatasetId(sRes.dataset.id);
      }
      if (dsRes) {
        setPerfDatasets(dsRes.available_datasets || []);
        setAllOrgDatasets(dsRes.all_datasets || []);
      }
      setAppeals(aRes || []);
      if (sRes?.active_config?.weights) setWeights(sRes.active_config.weights);
      if (sRes?.active_config?.thresholds) setThresholds(sRes.active_config.thresholds);
      if (sRes?.detected_mapping?.mapping) setFieldMap(sRes.detected_mapping.mapping);

      if (sc.capabilities.can_manage_settings) {
        const [oa, sb] = await Promise.all([
          apiFetch<any[]>("/performance-evaluation/org-assignments"),
          apiFetch<any[]>("/performance-evaluation/scope-bindings"),
        ]);
        setOrgAssigns(oa || []);
        setScopeBindings(sb || []);
      }
    } catch {
      // ignore
    }
  }, [selectedDatasetId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleSaveConfig = async () => {
    setSaving(true);
    try {
      await apiFetch("/performance-evaluation/settings", {
        method: "PUT",
        body: JSON.stringify({
          dataset_id: settingsData?.dataset?.id,
          changelog: changelog || "به‌روزرسانی از پنل تنظیمات",
          weights,
          thresholds,
          field_mapping: fieldMap,
        }),
      });
      showToast("نسخه جدید تنظیمات امتیازدهی و نگاشت با موفقیت ذخیره و ثبت ممیزی شد.");
      setChangelog("");
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ذخیره تنظیمات");
    } finally {
      setSaving(false);
    }
  };

  const handleCreateRule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/performance-evaluation/alert-rules", {
        method: "POST",
        body: JSON.stringify({ ...newRule, dataset_id: settingsData?.dataset?.id }),
      });
      showToast("قانون هشدار جدید اضافه شد.");
      setNewRule({ ...newRule, code: "", title_fa: "" });
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا");
    }
  };

  const handleDeleteRule = async (id: string) => {
    await apiFetch(`/performance-evaluation/alert-rules/${id}`, { method: "DELETE" });
    loadAll();
  };

  const handleCreateOrgAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/performance-evaluation/org-assignments", {
        method: "POST",
        body: JSON.stringify(newOrg),
      });
      showToast("سابقه انتقال سازمانی ثبت شد.");
      setNewOrg({ ...newOrg, assignee_name: "", office_name: "", deputy_name: "" });
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا در ثبت انتساب");
    }
  };

  const handleUpdateScope = async (b: any) => {
    try {
      await apiFetch(`/performance-evaluation/scope-bindings/${b.user_id}`, {
        method: "PUT",
        body: JSON.stringify({
          role_level: b.role_level,
          assignee_aliases: typeof b.assignee_aliases === "string" ? b.assignee_aliases.split(",").map((x: string) => x.trim()).filter(Boolean) : b.assignee_aliases,
          allowed_offices: typeof b.allowed_offices === "string" ? b.allowed_offices.split(",").map((x: string) => x.trim()).filter(Boolean) : b.allowed_offices,
          allowed_deputies: typeof b.allowed_deputies === "string" ? b.allowed_deputies.split(",").map((x: string) => x.trim()).filter(Boolean) : b.allowed_deputies,
          mask_individual_names: Boolean(b.mask_individual_names),
        }),
      });
      showToast(`محدوده دسترسی ${b.username} ذخیره شد.`);
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا");
    }
  };

  const handleCreateAppeal = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/performance-evaluation/appeals", {
        method: "POST",
        body: JSON.stringify({ ...newAppeal, dataset_id: settingsData?.dataset?.id }),
      });
      showToast("درخواست بازنگری ثبت شد.");
      setNewAppeal({ ...newAppeal, entity_name: "", object_id: "", description: "" });
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا");
    }
  };

  const handleReviewAppeal = async (id: string, status: string) => {
    try {
      await apiFetch(`/performance-evaluation/appeals/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status, review_note: reviewNotes[id] || "" }),
      });
      showToast("پاسخ رسمی درخواست بازنگری ثبت شد.");
      loadAll();
    } catch (ex: any) {
      showToast(ex?.message || "خطا");
    }
  };

  const cols = settingsData?.detected_mapping?.available_columns || [];
  const canManage = Boolean(scope?.capabilities?.can_manage_settings);

  return (
    <AppShell>
      <PermissionGuard
        anyOf={[
          ["perf_eval", "manage_settings"],
          ["perf_eval", "submit_appeal"],
          ["perf_eval", "review_appeal"],
        ]}
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h1 className="text-lg sm:text-xl font-extrabold flex items-center gap-2">
                <SlidersHorizontal className="w-5 h-5 text-blue-500" />
                تنظیمات مدل امتیازدهی، نگاشت فیلدها و گردش کار بازنگری
              </h1>
              <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
                مدیریت نسخه‌دار وزن‌های امتیاز ۰-۱۰۰، نگاشت ۱۴ ستون متعارف، قوانین هشدار، سوابق انتقال پرسنل و درخواست‌های بازنگری
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {perfDatasets.length > 0 && (
                <select
                  data-help-key="perf_dataset_select"
                  value={selectedDatasetId || settingsData?.dataset?.id || ""}
                  onChange={(e) => {
                    const id = e.target.value;
                    setSelectedDatasetId(id);
                    loadAll(id);
                  }}
                  className="px-2.5 py-1.5 rounded-lg border text-xs bg-transparent font-medium"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  {perfDatasets.map((d) => (
                    <option key={d.id} value={d.id}>
                      دیتاست: {d.name}
                    </option>
                  ))}
                </select>
              )}
              {canManage && (
                <button
                  type="button"
                  data-help-key="perf_add_dataset"
                  onClick={() => setShowAddDatasetModal(true)}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 inline-flex items-center gap-1.5"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>افزودن دیتاست جدید</span>
                </button>
              )}
              {settingsData?.active_config?.version_number && (
                <span className="px-3 py-1 rounded-full border text-xs font-bold" style={{ borderColor: "var(--bi-border)" }}>
                  نسخه فعال فعلی: v{fmtFaNum(settingsData.active_config.version_number)}
                </span>
              )}
            </div>
          </div>

          <PerfDatasetAddModal
            open={showAddDatasetModal}
            onClose={() => setShowAddDatasetModal(false)}
            allOrgDatasets={allOrgDatasets}
            onDatasetAdded={(newId) => {
              setSelectedDatasetId(newId);
              loadAll(newId);
            }}
          />

          {/* Tabs */}
          <div className="flex flex-wrap gap-1.5 border-b pb-2" style={{ borderColor: "var(--bi-border)" }}>
            {canManage && (
              <>
                <button type="button" onClick={() => setTab("weights")} className="px-3 py-1.5 rounded-lg text-xs font-semibold" style={{ background: tab === "weights" ? "var(--bi-primary)" : "transparent", color: tab === "weights" ? "#fff" : "var(--bi-text)" }}>
                  وزن‌ها و آستانه‌ها
                </button>
                <button type="button" onClick={() => setTab("mapping")} className="px-3 py-1.5 rounded-lg text-xs font-semibold" style={{ background: tab === "mapping" ? "var(--bi-primary)" : "transparent", color: tab === "mapping" ? "#fff" : "var(--bi-text)" }}>
                  نگاشت ۱۴ ستون متعارف
                </button>
                <button type="button" onClick={() => setTab("alerts")} className="px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1" style={{ background: tab === "alerts" ? "var(--bi-primary)" : "transparent", color: tab === "alerts" ? "#fff" : "var(--bi-text)" }}>
                  <Bell className="w-3.5 h-3.5" />
                  قوانین هشدار
                </button>
                <button type="button" onClick={() => setTab("org")} className="px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1" style={{ background: tab === "org" ? "var(--bi-primary)" : "transparent", color: tab === "org" ? "#fff" : "var(--bi-text)" }}>
                  <Shield className="w-3.5 h-3.5" />
                  سوابق انتقال و دسترسی
                </button>
              </>
            )}
            <button type="button" onClick={() => setTab("appeals")} className="px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1" style={{ background: tab === "appeals" ? "var(--bi-primary)" : "transparent", color: tab === "appeals" ? "#fff" : "var(--bi-text)" }}>
              <History className="w-3.5 h-3.5" />
              درخواست‌های بازنگری ({fmtFaNum(appeals.length)})
            </button>
          </div>

          {/* Tab 1: Weights & Thresholds */}
          {tab === "weights" && canManage && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div className="bi-card p-4 space-y-3">
                <h3 className="text-sm font-bold">وزن ۵ مؤلفه امتیاز ترکیبی (۰ تا ۱۰۰)</h3>
                {[
                  ["sla_compliance", "نرخ رعایت زمان استاندارد (SLA)"],
                  ["throughput", "سرانه و حجم عملکرد نسبت به هم‌رده‌ها"],
                  ["completion_rate", "نرخ تکمیل و مختومه‌سازی"],
                  ["backlog_control", "کنترل کارهای معوق و باز"],
                  ["improvement_trend", "روند بهبود نسبت به دوره قبل"],
                ].map(([k, lbl]) => (
                  <div key={k} className="flex items-center justify-between gap-3">
                    <label className="text-xs font-medium">{lbl}</label>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={weights[k] ?? 0}
                      onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })}
                      className="w-24 px-2 py-1 rounded border text-xs font-mono bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  </div>
                ))}
              </div>

              <div className="bi-card p-4 space-y-3">
                <h3 className="text-sm font-bold">آستانه‌های آماری و حریم خصوصی</h3>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="block mb-1" style={{ color: "var(--bi-muted)" }}>حداقل رویداد برای نمره قطعی</label>
                    <input type="number" value={thresholds.min_events_for_score ?? 5} onChange={(e) => setThresholds({ ...thresholds, min_events_for_score: Number(e.target.value) })} className="w-full px-2 py-1.5 rounded border font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  </div>
                  <div>
                    <label className="block mb-1" style={{ color: "var(--bi-muted)" }}>حداقل گروه هم‌رده (k-anonymity)</label>
                    <input type="number" min={2} value={thresholds.k_anonymity_min ?? 3} onChange={(e) => setThresholds({ ...thresholds, k_anonymity_min: Number(e.target.value) })} className="w-full px-2 py-1.5 rounded border font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  </div>
                  <div>
                    <label className="block mb-1" style={{ color: "var(--bi-muted)" }}>ضریب تأخیر شدید</label>
                    <input type="number" step="0.1" value={thresholds.severe_delay_multiplier ?? 2.0} onChange={(e) => setThresholds({ ...thresholds, severe_delay_multiplier: Number(e.target.value) })} className="w-full px-2 py-1.5 rounded border font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  </div>
                  <div>
                    <label className="block mb-1" style={{ color: "var(--bi-muted)" }}>آستانه نزدیک به پایان SLA</label>
                    <input type="number" step="0.05" value={thresholds.near_sla_ratio ?? 0.75} onChange={(e) => setThresholds({ ...thresholds, near_sla_ratio: Number(e.target.value) })} className="w-full px-2 py-1.5 rounded border font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  </div>
                </div>
                <div className="pt-2 flex items-center gap-2">
                  <input value={changelog} onChange={(e) => setChangelog(e.target.value)} placeholder="علت تغییر (برای تاریخچه نسخه‌ها)..." className="flex-1 px-2.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <button type="button" disabled={saving} onClick={handleSaveConfig} className="px-4 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center gap-1" style={{ background: "var(--bi-primary)" }}>
                    <Save className="w-3.5 h-3.5" />
                    {saving ? "..." : "ثبت نسخه جدید"}
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Tab 2: 14-Field Mapping */}
          {tab === "mapping" && canManage && (
            <div className="bi-card p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold">نگاشت ۱۴ ستون متعارف برای دیتاست: {settingsData?.dataset?.name}</h3>
                <button type="button" disabled={saving} onClick={handleSaveConfig} className="px-4 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center gap-1" style={{ background: "var(--bi-primary)" }}>
                  <Save className="w-3.5 h-3.5" />
                  ذخیره نگاشت
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {FIELD_KEYS.map((fk) => (
                  <div key={fk.key}>
                    <label className="block text-[11px] font-semibold mb-1">{fk.labelFa}</label>
                    <select
                      value={fieldMap[fk.key] || ""}
                      onChange={(e) => setFieldMap({ ...fieldMap, [fk.key]: e.target.value })}
                      className="w-full px-2.5 py-1.5 rounded-lg border text-xs bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="">— شناسایی نشده / اختیاری —</option>
                      {cols.map((c: any) => (
                        <option key={c.column_name} value={c.column_name}>
                          {c.column_name} ({c.column_type})
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Tab 3: Alert Rules */}
          {tab === "alerts" && canManage && (
            <div className="space-y-4">
              <form onSubmit={handleCreateRule} className="bi-card p-4 grid grid-cols-2 sm:grid-cols-6 gap-2 items-end">
                <div>
                  <label className="block text-[10px] mb-1">کد قانون</label>
                  <input value={newRule.code} onChange={(e) => setNewRule({ ...newRule, code: e.target.value })} placeholder="LOW_SLA_80" required className="w-full px-2 py-1.5 rounded border text-xs bg-transparent font-mono" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div className="sm:col-span-2">
                  <label className="block text-[10px] mb-1">عنوان فارسی هشدار</label>
                  <input value={newRule.title_fa} onChange={(e) => setNewRule({ ...newRule, title_fa: e.target.value })} placeholder="افت رعایت استاندارد زیر ۶۰٪" required className="w-full px-2 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block text-[10px] mb-1">شاخص</label>
                  <select value={newRule.metric_key} onChange={(e) => setNewRule({ ...newRule, metric_key: e.target.value })} className="w-full px-2 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                    <option value="sla_compliance_pct">رعایت SLA %</option>
                    <option value="overdue_active_count">تعداد معوق</option>
                    <option value="avg_wait_hours">میانگین انتظار</option>
                    <option value="workload_gini">جینی بار کار</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] mb-1">شرط و آستانه</label>
                  <div className="flex gap-1">
                    <select value={newRule.operator} onChange={(e) => setNewRule({ ...newRule, operator: e.target.value })} className="px-1.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="lt">&lt;</option>
                      <option value="gt">&gt;</option>
                    </select>
                    <input type="number" step="0.1" value={newRule.threshold_value} onChange={(e) => setNewRule({ ...newRule, threshold_value: Number(e.target.value) })} className="w-full px-2 py-1.5 rounded border text-xs font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  </div>
                </div>
                <button type="submit" className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center justify-center gap-1" style={{ background: "var(--bi-primary)" }}>
                  <Plus className="w-3.5 h-3.5" />
                  افزودن
                </button>
              </form>

              <div className="bi-card p-4 overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                      <th className="text-start py-2 px-2">کد</th>
                      <th className="text-start py-2 px-2">عنوان</th>
                      <th className="text-start py-2 px-2">شاخص</th>
                      <th className="text-start py-2 px-2">آستانه</th>
                      <th className="text-start py-2 px-2">حذف</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(settingsData?.alert_rules || []).map((r: any) => (
                      <tr key={r.id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                        <td className="py-2 px-2 font-mono">{r.code}</td>
                        <td className="py-2 px-2 font-semibold">{r.title_fa}</td>
                        <td className="py-2 px-2 font-mono">{r.metric_key}</td>
                        <td className="py-2 px-2 font-mono">{r.operator} {r.threshold_value}</td>
                        <td className="py-2 px-2">
                          <button type="button" onClick={() => handleDeleteRule(r.id)} className="text-rose-500 p-1">
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Tab 4: Org History & Scope Bindings */}
          {tab === "org" && canManage && (
            <div className="space-y-4">
              <div className="bi-card p-4 space-y-3">
                <h3 className="text-sm font-bold flex items-center gap-1.5">
                  <CalendarClock className="w-4 h-4 text-blue-500" />
                  ثبت تاریخچه انتساب سازمانی (رفع خطای تغییر دفتر/معاونت در گذر زمان)
                </h3>
                <form onSubmit={handleCreateOrgAssign} className="grid grid-cols-2 sm:grid-cols-6 gap-2 items-end">
                  <input value={newOrg.assignee_name} onChange={(e) => setNewOrg({ ...newOrg, assignee_name: e.target.value })} placeholder="نام فرد *" required className="px-2 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input value={newOrg.office_name} onChange={(e) => setNewOrg({ ...newOrg, office_name: e.target.value })} placeholder="نام دفتر در آن بازه *" required className="px-2 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input value={newOrg.deputy_name} onChange={(e) => setNewOrg({ ...newOrg, deputy_name: e.target.value })} placeholder="معاونت (اختیاری)" className="px-2 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input value={newOrg.valid_from} onChange={(e) => setNewOrg({ ...newOrg, valid_from: e.target.value })} placeholder="از تاریخ (1405/01/01)" required className="px-2 py-1.5 rounded border text-xs font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <input value={newOrg.valid_to} onChange={(e) => setNewOrg({ ...newOrg, valid_to: e.target.value })} placeholder="تا تاریخ (خالی=تا امروز)" className="px-2 py-1.5 rounded border text-xs font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                  <button type="submit" className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white" style={{ background: "var(--bi-primary)" }}>
                    ثبت انتساب
                  </button>
                </form>

                {orgAssigns.length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                          <th className="text-start py-1.5 px-2">فرد</th>
                          <th className="text-start py-1.5 px-2">دفتر</th>
                          <th className="text-start py-1.5 px-2">معاونت</th>
                          <th className="text-start py-1.5 px-2">از</th>
                          <th className="text-start py-1.5 px-2">تا</th>
                          <th className="text-start py-1.5 px-2">حذف</th>
                        </tr>
                      </thead>
                      <tbody>
                        {orgAssigns.map((oa) => (
                          <tr key={oa.id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                            <td className="py-1.5 px-2 font-semibold">{oa.assignee_name}</td>
                            <td className="py-1.5 px-2">{oa.office_name}</td>
                            <td className="py-1.5 px-2">{oa.deputy_name || "—"}</td>
                            <td className="py-1.5 px-2 font-mono">{String(oa.valid_from).slice(0, 10)}</td>
                            <td className="py-1.5 px-2 font-mono">{oa.valid_to ? String(oa.valid_to).slice(0, 10) : "تاکنون"}</td>
                            <td className="py-1.5 px-2">
                              <button type="button" onClick={async () => { await apiFetch(`/performance-evaluation/org-assignments/${oa.id}`, { method: "DELETE" }); loadAll(); }} className="text-rose-500">
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="bi-card p-4 space-y-3">
                <h3 className="text-sm font-bold">مدیریت محدوده رسمی دسترسی کاربران (Role Scope Bindings)</h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                        <th className="text-start py-2 px-2">کاربر</th>
                        <th className="text-start py-2 px-2">سطح نقش ارزیابی</th>
                        <th className="text-start py-2 px-2">دفاتر مجاز (با کاما)</th>
                        <th className="text-start py-2 px-2">معاونت‌های مجاز</th>
                        <th className="text-start py-2 px-2">نام کارتابل فرد</th>
                        <th className="text-start py-2 px-2">ماسک نام افراد</th>
                        <th className="text-start py-2 px-2">ذخیره</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scopeBindings.map((b, idx) => (
                        <tr key={b.user_id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                          <td className="py-2 px-2 font-semibold">{b.username}</td>
                          <td className="py-2 px-2">
                            <select
                              value={b.role_level}
                              onChange={(e) => {
                                const next = [...scopeBindings];
                                next[idx] = { ...b, role_level: e.target.value };
                                setScopeBindings(next);
                              }}
                              className="px-2 py-1 rounded border text-xs bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            >
                              <option value="executive_admin">executive_admin</option>
                              <option value="deputy_manager">deputy_manager</option>
                              <option value="office_manager">office_manager</option>
                              <option value="regular_user">regular_user</option>
                              <option value="report_viewer">report_viewer</option>
                            </select>
                          </td>
                          <td className="py-2 px-2">
                            <input
                              value={Array.isArray(b.allowed_offices) ? b.allowed_offices.join(", ") : b.allowed_offices}
                              onChange={(e) => {
                                const next = [...scopeBindings];
                                next[idx] = { ...b, allowed_offices: e.target.value };
                                setScopeBindings(next);
                              }}
                              className="w-40 px-2 py-1 rounded border text-xs bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                          </td>
                          <td className="py-2 px-2">
                            <input
                              value={Array.isArray(b.allowed_deputies) ? b.allowed_deputies.join(", ") : b.allowed_deputies}
                              onChange={(e) => {
                                const next = [...scopeBindings];
                                next[idx] = { ...b, allowed_deputies: e.target.value };
                                setScopeBindings(next);
                              }}
                              className="w-40 px-2 py-1 rounded border text-xs bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                          </td>
                          <td className="py-2 px-2">
                            <input
                              value={Array.isArray(b.assignee_aliases) ? b.assignee_aliases.join(", ") : b.assignee_aliases}
                              onChange={(e) => {
                                const next = [...scopeBindings];
                                next[idx] = { ...b, assignee_aliases: e.target.value };
                                setScopeBindings(next);
                              }}
                              className="w-32 px-2 py-1 rounded border text-xs bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                          </td>
                          <td className="py-2 px-2 text-center">
                            <input
                              type="checkbox"
                              checked={Boolean(b.mask_individual_names)}
                              onChange={(e) => {
                                const next = [...scopeBindings];
                                next[idx] = { ...b, mask_individual_names: e.target.checked };
                                setScopeBindings(next);
                              }}
                            />
                          </td>
                          <td className="py-2 px-2">
                            <button type="button" onClick={() => handleUpdateScope(b)} className="px-2.5 py-1 rounded text-[11px] font-semibold text-white" style={{ background: "var(--bi-primary)" }}>
                              ذخیره
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* Tab 5: Human Review & Appeals */}
          {tab === "appeals" && (
            <div className="space-y-4">
              {scope?.capabilities?.can_submit_appeal && (
                <form onSubmit={handleCreateAppeal} className="bi-card p-4 space-y-3">
                  <h3 className="text-sm font-bold">ثبت درخواست بازنگری / اصلاح داده عملکردی</h3>
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                    <select value={newAppeal.entity_type} onChange={(e) => setNewAppeal({ ...newAppeal, entity_type: e.target.value })} className="px-2.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="individual">عملکرد فرد</option>
                      <option value="office">عملکرد دفتر</option>
                      <option value="case">پرونده خاص</option>
                    </select>
                    <input value={newAppeal.entity_name} onChange={(e) => setNewAppeal({ ...newAppeal, entity_name: e.target.value })} placeholder="نام فرد / دفتر *" required className="px-2.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                    <input value={newAppeal.object_id} onChange={(e) => setNewAppeal({ ...newAppeal, object_id: e.target.value })} placeholder="کد پرونده (اختیاری)" className="px-2.5 py-1.5 rounded border text-xs font-mono bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                    <select value={newAppeal.reason_category} onChange={(e) => setNewAppeal({ ...newAppeal, reason_category: e.target.value })} className="px-2.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="wrong_org_attribution">خطای انتساب سازمانی</option>
                      <option value="external_dependency">وابستگی به واحد دیگر</option>
                      <option value="unrealistic_sla">SLA غیرواقعی</option>
                      <option value="holiday_outage">تداخل تعطیلات/قطعی</option>
                      <option value="other">سایر</option>
                    </select>
                  </div>
                  <div className="flex gap-2">
                    <input value={newAppeal.description} onChange={(e) => setNewAppeal({ ...newAppeal, description: e.target.value })} placeholder="شرح دقیق مستندات و دلیل بازنگری..." required className="flex-1 px-2.5 py-1.5 rounded border text-xs bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                    <button type="submit" className="px-4 py-1.5 rounded-lg text-xs font-semibold text-white" style={{ background: "var(--bi-primary)" }}>
                      ثبت درخواست
                    </button>
                  </div>
                </form>
              )}

              <div className="bi-card p-4 space-y-3">
                <h3 className="text-sm font-bold">فهرست درخواست‌های بازنگری و پاسخ مدیران</h3>
                {appeals.length === 0 ? (
                  <div className="py-8 text-center text-xs" style={{ color: "var(--bi-muted)" }}>
                    تاکنون درخواست بازنگری ثبت نشده است.
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {appeals.map((ap) => (
                      <div key={ap.id} className="p-3 rounded-lg border space-y-2" style={{ borderColor: "var(--bi-border)" }}>
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <div className="flex items-center gap-2 font-bold">
                            <span>{ap.entity_name}</span>
                            {ap.object_id && <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-slate-500/10">{ap.object_id}</span>}
                            <span className="text-[11px] font-normal" style={{ color: "var(--bi-muted)" }}>
                              ثبت‌کننده: {ap.submitted_by_username}
                            </span>
                          </div>
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                            ap.status === "approved_adjusted_note"
                              ? "bg-emerald-500/15 text-emerald-600"
                              : ap.status === "rejected"
                              ? "bg-rose-500/15 text-rose-500"
                              : "bg-amber-500/15 text-amber-600"
                          }`}>
                            {ap.status}
                          </span>
                        </div>
                        <p className="text-xs">{ap.description}</p>
                        {ap.review_note && (
                          <div className="text-[11px] p-2 rounded bg-blue-500/5">
                            <strong>پاسخ بررسی ({ap.reviewer_username}):</strong> {ap.review_note}
                          </div>
                        )}
                        {scope?.capabilities?.can_review_appeal && ap.status === "open" && (
                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            <input
                              value={reviewNotes[ap.id] || ""}
                              onChange={(e) => setReviewNotes({ ...reviewNotes, [ap.id]: e.target.value })}
                              placeholder="یادداشت رسمی داوری..."
                              className="flex-1 px-2 py-1 rounded border text-xs bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                            <button type="button" onClick={() => handleReviewAppeal(ap.id, "approved_adjusted_note")} className="px-2.5 py-1 rounded text-[11px] font-semibold bg-emerald-600 text-white inline-flex items-center gap-1">
                              <Check className="w-3 h-3" />
                              تایید و اصلاح یادداشت
                            </button>
                            <button type="button" onClick={() => handleReviewAppeal(ap.id, "rejected")} className="px-2.5 py-1 rounded text-[11px] font-semibold bg-rose-600 text-white">
                              رد
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
