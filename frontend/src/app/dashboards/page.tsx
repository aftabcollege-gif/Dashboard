"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Bot, FolderKanban, Plus, Sparkles, Trash2, Wand2 } from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import { IntelligentDashboardStudio } from "@/components/ai/IntelligentDashboardStudio";
import { PersianAssistantPanel } from "@/components/ai/PersianAssistantPanel";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { deleteDemoCreatedDashboard, mergeDemoDashboardList } from "@/lib/demoStore";
import { buildAriaProps, parseApiFieldErrors, reportValidationTelemetry } from "@/lib/formValidation";
import { hasAnyPermission, hasPermission } from "@/lib/permissions";

export default function DashboardsListPage() {
  const { user, locale, showToast, authStatus, dataRevision } = useBi();
  const isFa = locale === "fa";
  const [dashboards, setDashboards] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [showAssistant, setShowAssistant] = useState(false);
  const [showSmartStudio, setShowSmartStudio] = useState(false);
  const [studioDatasetId, setStudioDatasetId] = useState("");
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [createErr, setCreateErr] = useState<string | null>(null);
  const [creatingDash, setCreatingDash] = useState(false);

  const canCreate = hasPermission(user, "dashboard", "add");
  const canEdit = hasAnyPermission(user, [["dashboard", "add"], ["dashboard", "edit"]]);
  const canDelete = hasPermission(user, "dashboard", "delete");
  const canViewDatasets = hasPermission(user, "dataset", "view");
  const canViewReports = hasAnyPermission(user, [["export", "view"], ["dashboard", "export"], ["dashboard", "add"]]);

  const load = useCallback(() => {
    apiFetch<any[]>("/dashboards")
      .then((list) => {
        const merged = authStatus?.environment === "vercel-preview-demo" ? mergeDemoDashboardList(list) : list;
        setDashboards(merged);
      })
      .catch((err: any) => showToast(err?.message || "خطا در دریافت لیست داشبوردها"));
    if (canViewDatasets) {
      apiFetch<any[]>("/datasets").then(setDatasets).catch(() => {});
    }
  }, [authStatus?.environment, showToast, canViewDatasets]);

  useEffect(() => {
    if (user) load();
  }, [user, load, dataRevision]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateErr(null);
    if (title.trim().length < 2) {
      const msg = isFa ? "عنوان داشبورد حداقل ۲ کاراکتر باشد." : "Dashboard title min 2 chars.";
      setCreateErr(msg);
      reportValidationTelemetry({ formName: "create_dashboard", route: "/dashboards", fieldKey: "title", errorCode: "min_length", locale });
      return;
    }
    setCreatingDash(true);
    try {
      const res = await apiFetch<{ id: string }>("/dashboards", {
        method: "POST",
        body: JSON.stringify({ title: title.trim(), description: desc.trim() }),
      });
      window.location.href = `/dashboards/${res.id}`;
    } catch (err: any) {
      const parsed = parseApiFieldErrors(err);
      setCreateErr(parsed.summary);
      showToast(parsed.summary);
    } finally {
      setCreatingDash(false);
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await apiFetch(`/dashboards/${id}`, { method: "DELETE" });
      deleteDemoCreatedDashboard(id);
      showToast(isFa ? "داشبورد حذف شد" : "Dashboard deleted");
      load();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAiGen = (dsId: string) => {
    setStudioDatasetId(dsId);
    setShowSmartStudio(true);
    if (typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  };

  return (
    <AppShell>
      <PermissionGuard resourceType="dashboard" action="view" fallbackPath="/">
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold flex items-center gap-2">
                <FolderKanban className="w-5 h-5" style={{ color: "var(--bi-primary)" }} />{" "}
                {isFa ? "داشبوردها و قالب‌ها" : "Dashboards"}
              </h1>
              <p className="text-xs mt-1" style={{ color: "var(--bi-muted)" }}>
                {canEdit
                  ? isFa
                    ? "می‌توانید با دستیار فارسی داشبورد جدید بسازید یا داشبوردهای موجود را ویرایش کنید."
                    : "Create or edit dashboards effortlessly with the Persian assistant or manage existing workspaces."
                  : isFa
                  ? "مشاهده داشبوردهای سازمانی مجاز برای حساب کاربری شما."
                  : "Browse enterprise dashboards available to your role."}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {canCreate && (
                <>
                  <button
                    type="button"
                    onClick={() => setShowSmartStudio((s) => !s)}
                    className="px-3.5 py-2 rounded-lg text-xs font-semibold text-white bg-indigo-600 hover:bg-indigo-700 flex items-center gap-1.5"
                  >
                    <Sparkles className="w-4 h-4" />
                    {showSmartStudio ? "بستن استودیوی KPI" : isFa ? "استودیوی هوشمند KPI (۷ صفحه)" : "Smart KPI Studio"}
                  </button>
                  <Link
                    href="/descriptive-builder"
                    className="px-3.5 py-2 rounded-lg text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-700 flex items-center gap-1.5"
                  >
                    <Sparkles className="w-4 h-4" />
                    {isFa ? "تولید داشبورد توصیفی" : "Descriptive Builder"}
                  </Link>
                </>
              )}
              {canEdit && (
                <button
                  type="button"
                  onClick={() => setShowAssistant((s) => !s)}
                  className="px-3.5 py-2 rounded-lg text-xs font-semibold text-white bg-violet-600 hover:bg-violet-700 flex items-center gap-1.5"
                >
                  <Wand2 className="w-4 h-4" />
                  {showAssistant ? "بستن دستیار فارسی" : "ساخت و ویرایش با دستیار فارسی"}
                </button>
              )}
              {canViewReports && (
                <Link
                  href="/reports"
                  className="px-3.5 py-2 rounded-lg border text-xs font-semibold flex items-center gap-1.5"
                  style={{ borderColor: "var(--bi-border)", background: "var(--bi-card)" }}
                >
                  {isFa ? "گالری قالب‌ها" : "Templates Gallery"}
                </Link>
              )}
              {canCreate && (
                <button
                  onClick={() => setShowCreate((s) => !s)}
                  className="px-4 py-2 rounded-lg text-xs font-semibold text-white flex items-center gap-1.5"
                  style={{ background: "var(--bi-primary)" }}
                >
                  <Plus className="w-4 h-4" /> {isFa ? "ساخت دستی داشبورد" : "New Dashboard"}
                </button>
              )}
            </div>
          </div>

          {canCreate && showSmartStudio && (
            <IntelligentDashboardStudio
              key={studioDatasetId || datasets[0]?.id || "default"}
              initialDatasetId={studioDatasetId || datasets[0]?.id}
              onClose={() => setShowSmartStudio(false)}
            />
          )}

          {canEdit && showAssistant && (
            <PersianAssistantPanel
              initialMode="create_dashboard"
              onApplied={() => load()}
            />
          )}

          {canCreate && showCreate && (
            <form onSubmit={handleCreate} className="bi-card p-4 sm:p-5 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              <div>
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={isFa ? "عنوان داشبورد" : "Dashboard Title"}
                  {...buildAriaProps("dash-create-title", createErr || undefined)}
                  className="w-full px-3 py-2 rounded-lg border bg-transparent"
                  style={{ borderColor: createErr ? "#ef4444" : "var(--bi-border)" }}
                  required
                />
                {createErr && <p id="dash-create-title-error" className="text-[11px] text-red-500 mt-1">{createErr}</p>}
              </div>
              <input
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                placeholder={isFa ? "توضیحات" : "Description"}
                className="px-3 py-2 rounded-lg border bg-transparent h-fit"
                style={{ borderColor: "var(--bi-border)" }}
              />
              <button type="submit" disabled={creatingDash} className="px-4 py-2 rounded-lg text-white font-semibold h-fit disabled:opacity-50" style={{ background: "var(--bi-primary)" }}>
                {creatingDash ? "..." : isFa ? "ساخت و ورود به طراح" : "Create & Open Designer"}
              </button>
            </form>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 sm:gap-4">
            {dashboards.map((d) => (
              <div key={d.id} className="bi-card p-4 sm:p-5 flex flex-col justify-between gap-3 sm:gap-4">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Link href={`/dashboards/${d.id}`} className="text-sm sm:text-base font-bold hover:underline">
                        {d.title}
                      </Link>
                      {d.is_template && (
                        <span className="text-[10px] px-2 py-0.5 rounded bg-violet-500/15 text-violet-500 font-semibold">
                          TEMPLATE
                        </span>
                      )}
                    </div>
                    {canDelete && (
                      <button onClick={() => handleDelete(d.id)} className="text-red-500 p-1 hover:bg-red-500/10 rounded shrink-0">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                  <p className="text-xs mt-1.5" style={{ color: "var(--bi-muted)" }}>{d.description}</p>
                </div>
                <div className="flex items-center justify-between pt-3 border-t text-xs" style={{ borderColor: "var(--bi-border)" }}>
                  <span style={{ color: "var(--bi-muted)" }}>{d.widget_count} {isFa ? "ویجت" : "widgets"}</span>
                  <Link href={`/dashboards/${d.id}`} className="font-bold flex items-center gap-1" style={{ color: "var(--bi-primary)" }}>
                    {isFa ? "باز کردن" : "Launch"} <ArrowRight className={`w-3.5 h-3.5 ${isFa ? "rotate-180" : ""}`} />
                  </Link>
                </div>
              </div>
            ))}
          </div>

          {canCreate && datasets.length > 0 && (
            <div className="bi-card p-5 space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold">
                <Bot className="w-4 h-4 text-violet-500" /> {isFa ? "تحلیل و انتخاب KPIها برای ساخت داشبورد از منبع داده" : "Analyze & Confirm KPIs to Generate AI Dashboard"}
              </div>
              <div className="flex flex-wrap gap-2">
                {datasets.map((ds) => (
                  <button
                    key={ds.id}
                    onClick={() => handleAiGen(ds.id)}
                    className="px-3 py-1.5 rounded-lg border text-xs font-semibold hover:bg-violet-500/10"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    + {ds.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </PermissionGuard>
    </AppShell>
  );
}
