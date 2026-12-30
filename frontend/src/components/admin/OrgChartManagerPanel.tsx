"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Database,
  GitBranch,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  UserCheck,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";

interface Props {
  users: any[];
  datasets: any[];
}

interface TreeNode {
  id: string;
  external_unit_id: string;
  unit_name: string;
  unit_level?: string;
  level_order?: number;
  parent_external_id?: string | null;
  parent_unit_id?: string | null;
  assignments?: any[];
  children?: TreeNode[];
}

export default function OrgChartManagerPanel({ users, datasets }: Props) {
  const { locale, showToast } = useBi();
  const isFa = locale === "fa";

  const [loading, setLoading] = useState(true);
  const [dataSources, setDataSources] = useState<any[]>([]);
  const [sources, setSources] = useState<any[]>([]);
  const [treeData, setTreeData] = useState<TreeNode[]>([]);
  const [flatUnits, setFlatUnits] = useState<any[]>([]);
  const [assignments, setAssignments] = useState<any[]>([]);
  const [myScope, setMyScope] = useState<any>(null);
  const [validationReport, setValidationReport] = useState<any>(null);

  // Unified Session & Org-Chart RLS Security Policy (Part 4 & Part 8)
  const [idleTimeoutMinutes, setIdleTimeoutMinutes] = useState<number>(120);
  const [warningBeforeSec, setWarningBeforeSec] = useState<number>(300);
  const [allowSessionExtend, setAllowSessionExtend] = useState<boolean>(true);
  const [enforceOrgRls, setEnforceOrgRls] = useState<boolean>(true);
  const [policySaving, setPolicySaving] = useState(false);

  // Dynamic Org Chart Source Form (matches backend OrgChartSourceCreate exactly)
  const [srcName, setSrcName] = useState("چارت سازمانی پویا");
  const [srcMode, setSrcMode] = useState<"datasource_query" | "dataset_query">("datasource_query");
  const [srcDataSourceId, setSrcDataSourceId] = useState("");
  const [srcDatasetId, setSrcDatasetId] = useState("");
  const [srcSql, setSrcSql] = useState("SELECT unit_id, unit_name, parent_id, unit_level FROM org_units");
  const [srcPersonnelSql, setSrcPersonnelSql] = useState("");
  const [unitIdCol, setUnitIdCol] = useState("unit_id");
  const [unitNameCol, setUnitNameCol] = useState("unit_name");
  const [parentIdCol, setParentIdCol] = useState("parent_id");
  const [unitLevelCol, setUnitLevelCol] = useState("unit_level");
  const [personNameCol, setPersonNameCol] = useState("");
  const [usernameCol, setUsernameCol] = useState("");
  const [positionRoleCol, setPositionRoleCol] = useState("");
  const [enforceSourceScope, setEnforceSourceScope] = useState(true);
  const [discoveredCols, setDiscoveredCols] = useState<string[]>([]);
  const [discoveredPersCols, setDiscoveredPersCols] = useState<string[]>([]);
  const [previewRows, setPreviewRows] = useState<any[]>([]);
  const [syncingId, setSyncingId] = useState<string | null>(null);

  // Interactive Tree state
  const [treeSearch, setTreeSearch] = useState("");
  const [collapsedNodes, setCollapsedNodes] = useState<Record<string, boolean>>({});
  const [selectedUnitId, setSelectedUnitId] = useState<string>("");

  // Quick Manual Unit Create Form
  const [newUnitExtId, setNewUnitExtId] = useState("");
  const [newUnitName, setNewUnitName] = useState("");
  const [newUnitParentId, setNewUnitParentId] = useState("");
  const [newUnitLevel, setNewUnitLevel] = useState("department");

  // User Assignment Form (matches backend OrgAssignmentCreate exactly: unit_id is UUID!)
  const [assignUserId, setAssignUserId] = useState("");
  const [assignUnitId, setAssignUnitId] = useState("");
  const [assignScopeMode, setAssignScopeMode] = useState<"subtree" | "self_only">("subtree");
  const [assignRole, setAssignRole] = useState("manager");
  const [assignPrimary, setAssignPrimary] = useState(true);

  const loadAllOrgData = useCallback(async () => {
    setLoading(true);
    try {
      const [dsRes, srcRes, treeRes, scopeRes, polRes] = await Promise.allSettled([
        apiFetch<any[]>("/data-sources"),
        apiFetch<{ sources: any[] }>("/org-chart/sources"),
        apiFetch<any>("/org-chart/tree"),
        apiFetch<any>("/org-chart/my-scope"),
        apiFetch<any>("/rbac/session-policy"),
      ]);
      if (dsRes.status === "fulfilled") {
        const list = Array.isArray(dsRes.value) ? dsRes.value : [];
        setDataSources(list);
        if (list.length > 0 && !srcDataSourceId) setSrcDataSourceId(list[0].id);
      }
      if (srcRes.status === "fulfilled") {
        const list = Array.isArray(srcRes.value?.sources) ? srcRes.value.sources : [];
        setSources(list);
      }
      if (treeRes.status === "fulfilled" && treeRes.value) {
        setTreeData(Array.isArray(treeRes.value.tree) ? treeRes.value.tree : []);
        const uList = Array.isArray(treeRes.value.units) ? treeRes.value.units : [];
        setFlatUnits(uList);
        if (uList.length > 0 && !assignUnitId) {
          setAssignUnitId(uList[0].id);
        }
        setAssignments(Array.isArray(treeRes.value.assignments) ? treeRes.value.assignments : []);
        if (treeRes.value.validation) {
          setValidationReport(treeRes.value.validation);
        }
      }
      if (scopeRes.status === "fulfilled") {
        setMyScope(scopeRes.value);
      }
      if (polRes.status === "fulfilled" && polRes.value) {
        setIdleTimeoutMinutes(Number(polRes.value.idle_timeout_minutes ?? 120));
        setWarningBeforeSec(Number(polRes.value.warning_before_seconds ?? 300));
        setAllowSessionExtend(Boolean(polRes.value.allow_session_extend ?? true));
        setEnforceOrgRls(Boolean(polRes.value.enforce_org_chart_rls ?? true));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAllOrgData();
  }, [loadAllOrgData]);

  useEffect(() => {
    if (users.length > 0 && !assignUserId) setAssignUserId(users[0].id);
    if (datasets.length > 0 && !srcDatasetId) setSrcDatasetId(datasets[0].id);
  }, [users, datasets]);

  const handleSavePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    setPolicySaving(true);
    try {
      await apiFetch("/rbac/session-policy", {
        method: "PUT",
        body: JSON.stringify({
          idle_timeout_minutes: Number(idleTimeoutMinutes),
          warning_before_seconds: Number(warningBeforeSec),
          allow_session_extend: allowSessionExtend,
          enforce_org_chart_rls: enforceOrgRls,
          reason: "Updated from Security & Org Chart Admin UI",
        }),
      });
      showToast(isFa ? "سیاست نشست و امنیت چارت سازمانی ذخیره شد" : "Session & Org-Chart RLS policy saved");
    } catch (err: any) {
      showToast(err?.message || "Failed to save policy");
    } finally {
      setPolicySaving(false);
    }
  };

  const handlePreviewQuery = async () => {
    try {
      const res = await apiFetch<any>("/org-chart/sources/preview-query", {
        method: "POST",
        body: JSON.stringify({
          source_mode: srcMode,
          data_source_id: srcMode === "datasource_query" ? srcDataSourceId : null,
          dataset_id: srcMode === "dataset_query" ? srcDatasetId : null,
          sql_query: srcSql,
          personnel_sql_query: srcPersonnelSql,
          limit: 50,
        }),
      });
      setDiscoveredCols(res.columns || []);
      setDiscoveredPersCols(res.personnel_columns?.length ? res.personnel_columns : (res.columns || []));
      setPreviewRows(res.sample_rows || []);
      const sug = res.suggested_mapping || {};
      if (sug.unit_id_col) setUnitIdCol(sug.unit_id_col);
      if (sug.unit_name_col) setUnitNameCol(sug.unit_name_col);
      if (sug.parent_id_col) setParentIdCol(sug.parent_id_col);
      if (sug.unit_level_col) setUnitLevelCol(sug.unit_level_col);
      if (sug.person_name_col) setPersonNameCol(sug.person_name_col);
      if (sug.person_username_col || sug.username_col) setUsernameCol(sug.person_username_col || sug.username_col);
      if (sug.role_in_unit_col || sug.position_role_col) setPositionRoleCol(sug.role_in_unit_col || sug.position_role_col);
      showToast(
        isFa
          ? `${(res.columns || []).length} ستون کشف شد و نگاشت پیشنهادی اعمال گردید`
          : `Discovered ${(res.columns || []).length} columns`
      );
    } catch (err: any) {
      showToast(err?.message || "Query preview failed");
    }
  };

  const handleCreateSource = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const created = await apiFetch<any>("/org-chart/sources", {
        method: "POST",
        body: JSON.stringify({
          name: srcName,
          source_mode: srcMode,
          data_source_id: srcMode === "datasource_query" ? srcDataSourceId : null,
          dataset_id: srcMode === "dataset_query" ? srcDatasetId : null,
          sql_query: srcSql,
          personnel_sql_query: srcPersonnelSql,
          mapping_json: {
            unit_id_col: unitIdCol,
            unit_name_col: unitNameCol,
            parent_id_col: parentIdCol || "",
            unit_level_col: unitLevelCol || "",
            person_name_col: personNameCol || "",
            person_username_col: usernameCol || "",
            role_in_unit_col: positionRoleCol || "",
          },
          enforce_mandatory_scope: enforceSourceScope,
          is_active: true,
        }),
      });
      showToast(isFa ? "منبع چارت سازمانی ایجاد شد. در حال همگام‌سازی..." : "Source created; syncing...");
      if (created?.id) {
        await handleSyncSource(created.id);
      } else {
        await loadAllOrgData();
      }
    } catch (err: any) {
      showToast(err?.message || "Failed to create org chart source");
    }
  };

  const handleSyncSource = async (sourceId: string) => {
    setSyncingId(sourceId);
    try {
      const res = await apiFetch<any>(`/org-chart/sources/${sourceId}/sync`, { method: "POST" });
      setValidationReport(res.validation || null);
      const sm = res.summary || {};
      const uCount = (sm.added_units ?? 0) + (sm.updated_units ?? 0) || sm.units_synced || sm.total_units || 0;
      const aCount = sm.synced_assignments ?? sm.assignments_synced ?? 0;
      showToast(
        isFa
          ? `همگام‌سازی موفق: ${uCount} واحد و ${aCount} انتساب`
          : `Synced ${uCount} units & ${aCount} assignments`
      );
      await loadAllOrgData();
    } catch (err: any) {
      showToast(err?.message || "Sync failed");
    } finally {
      setSyncingId(null);
    }
  };

  const handleDeleteSource = async (sourceId: string) => {
    try {
      await apiFetch(`/org-chart/sources/${sourceId}`, { method: "DELETE" });
      showToast(isFa ? "منبع چارت حذف شد" : "Org chart source removed");
      await loadAllOrgData();
    } catch (err: any) {
      showToast(err?.message || "Delete failed");
    }
  };

  const handleCreateUnit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUnitExtId.trim() || !newUnitName.trim()) return;
    try {
      await apiFetch("/org-chart/units", {
        method: "POST",
        body: JSON.stringify({
          external_unit_id: newUnitExtId.trim(),
          unit_name: newUnitName.trim(),
          parent_unit_id: newUnitParentId || null,
          unit_level: newUnitLevel,
        }),
      });
      setNewUnitExtId("");
      setNewUnitName("");
      showToast(isFa ? "واحد سازمانی جدید ثبت شد" : "Org unit added");
      await loadAllOrgData();
    } catch (err: any) {
      showToast(err?.message || "Failed to create unit");
    }
  };

  const handleCreateAssignment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!assignUserId || !assignUnitId) return;
    try {
      await apiFetch("/org-chart/assignments", {
        method: "POST",
        body: JSON.stringify({
          user_id: assignUserId,
          unit_id: assignUnitId,
          scope_mode: assignScopeMode,
          position_role: assignRole,
          is_primary: assignPrimary,
        }),
      });
      showToast(isFa ? "انتساب کاربر به چارت سازمانی ذخیره شد" : "User assigned to org unit");
      await loadAllOrgData();
    } catch (err: any) {
      showToast(err?.message || "Assignment failed");
    }
  };

  const handleDeleteAssignment = async (id: string) => {
    try {
      await apiFetch(`/org-chart/assignments/${id}`, { method: "DELETE" });
      showToast(isFa ? "انتساب حذف شد" : "Assignment deleted");
      await loadAllOrgData();
    } catch (err: any) {
      showToast(err?.message || "Failed");
    }
  };

  const assignmentsByUnitId = useMemo(() => {
    const map: Record<string, any[]> = {};
    for (const a of assignments) {
      const key = String(a.unit_id || "");
      map[key] = map[key] || [];
      map[key].push(a);
    }
    return map;
  }, [assignments]);

  const unitNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const u of flatUnits) {
      map[u.id] = u.unit_name;
    }
    return map;
  }, [flatUnits]);

  const renderTreeNodes = (nodes: TreeNode[], depth = 0): React.ReactNode => {
    const q = treeSearch.trim().toLowerCase();
    return nodes.map((n) => {
      const hasChildren = Array.isArray(n.children) && n.children.length > 0;
      const matches =
        !q ||
        n.unit_name.toLowerCase().includes(q) ||
        n.external_unit_id.toLowerCase().includes(q) ||
        String(n.unit_level || "").toLowerCase().includes(q);
      const isCollapsed = Boolean(collapsedNodes[n.id]);
      const unitAssigns = n.assignments || assignmentsByUnitId[n.id] || [];
      const isSelected = selectedUnitId === n.id;

      if (!matches && !hasChildren) return null;

      return (
        <div key={n.id} className="select-none">
          <div
            onClick={() => {
              setSelectedUnitId(n.id);
              setAssignUnitId(n.id);
            }}
            className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg cursor-pointer transition text-xs border mb-1 ${
              isSelected ? "border-blue-500 bg-blue-500/10" : "border-transparent hover:bg-slate-500/10"
            }`}
            style={{ marginInlineStart: `${depth * 18}px` }}
          >
            <div className="flex items-center gap-1.5 min-w-0">
              {hasChildren ? (
                <button
                  type="button"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    setCollapsedNodes((p) => ({ ...p, [n.id]: !isCollapsed }));
                  }}
                  className="p-0.5 rounded hover:bg-slate-500/20"
                >
                  {isCollapsed ? (
                    isFa ? <ChevronLeft className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />
                  ) : (
                    <ChevronDown className="w-3.5 h-3.5" />
                  )}
                </button>
              ) : (
                <span className="w-4 inline-block" />
              )}
              <Building2 className="w-3.5 h-3.5 text-blue-500 shrink-0" />
              <span className="font-bold truncate">{n.unit_name}</span>
              <span className="text-[10px] font-mono opacity-60">#{n.external_unit_id}</span>
              {n.unit_level && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-500/15">{n.unit_level}</span>
              )}
            </div>
            <div className="flex items-center gap-1.5 shrink-0 text-[10px]">
              {unitAssigns.length > 0 && (
                <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-500 font-semibold">
                  {unitAssigns.length} {isFa ? "نفر" : "assigned"}
                </span>
              )}
            </div>
          </div>
          {hasChildren && !isCollapsed && renderTreeNodes(n.children!, depth + 1)}
        </div>
      );
    });
  };

  return (
    <div className="space-y-6 text-xs">
      {/* 1. Unified Session & Org-Chart RLS Security Policy */}
      <form onSubmit={handleSavePolicy} className="bi-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold flex items-center gap-2">
              <Clock className="w-4 h-4 text-blue-500" />
              {isFa ? "سیاست یکپارچه نشست کاربری و امنیت سلسله‌مراتبی چارت" : "Unified Session Policy & Org-Chart RLS Enforcement"}
            </h2>
            <p className="text-[11px] mt-0.5" style={{ color: "var(--bi-muted)" }}>
              {isFa
                ? "مدت اعتبار پیش‌فرض نشست ۱۲۰ دقیقه است و از سمت سرور روی تمام کوئری‌ها و توکن‌ها اعمال می‌شود."
                : "Server-enforced idle session timeout (120 min default) and fail-closed hierarchical org-chart RLS."}
            </p>
          </div>
          <button
            type="submit"
            disabled={policySaving}
            className="px-4 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5"
            style={{ background: "var(--bi-primary)" }}
          >
            <Save className="w-3.5 h-3.5" />
            {policySaving ? "..." : isFa ? "ذخیره سیاست امنیت" : "Save Security Policy"}
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="block font-semibold mb-1">{isFa ? "مهلت عدم فعالیت (دقیقه)" : "Idle Timeout (Minutes)"}</label>
            <input
              type="number"
              min={5}
              max={1440}
              value={idleTimeoutMinutes}
              onChange={(e) => setIdleTimeoutMinutes(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded border bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
            />
          </div>
          <div>
            <label className="block font-semibold mb-1">{isFa ? "آستانه هشدار قبل از خروج (ثانیه)" : "Warning Before Expiry (Sec)"}</label>
            <input
              type="number"
              min={30}
              max={3600}
              value={warningBeforeSec}
              onChange={(e) => setWarningBeforeSec(Number(e.target.value))}
              className="w-full px-3 py-1.5 rounded border bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
            />
          </div>
          <label className="flex items-center gap-2 pt-5 font-semibold cursor-pointer">
            <input type="checkbox" checked={allowSessionExtend} onChange={(e) => setAllowSessionExtend(e.target.checked)} />
            <span>{isFa ? "اجازه تمدید نشست توسط کاربر" : "Allow User Session Extend"}</span>
          </label>
          <label className="flex items-center gap-2 pt-5 font-semibold cursor-pointer">
            <input type="checkbox" checked={enforceOrgRls} onChange={(e) => setEnforceOrgRls(e.target.checked)} />
            <span className="text-emerald-600 dark:text-emerald-400">
              {isFa ? "الزام RLS سلسله‌مراتبی چارت (Fail-Closed)" : "Enforce Hierarchical Org-Chart RLS"}
            </span>
          </label>
        </div>
      </form>

      {/* 2. Dynamic Org-Chart Source Builder (Zero-Hardcode) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <form onSubmit={handleCreateSource} className="bi-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold flex items-center gap-2">
              <Database className="w-4 h-4 text-violet-500" />
              {isFa ? "تعریف منبع چارت سازمانی پویا (SQL / دیتاست)" : "Connect Dynamic Org-Chart Source"}
            </h2>
            <button
              type="button"
              onClick={handlePreviewQuery}
              className="px-2.5 py-1 rounded border font-semibold flex items-center gap-1 hover:opacity-80"
              style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
            >
              <RefreshCw className="w-3 h-3" /> {isFa ? "کشف ستون‌ها و پیش‌نمایش" : "Preview & Map"}
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <div>
              <label className="block font-semibold mb-1">{isFa ? "نام منبع چارت" : "Source Name"}</label>
              <input
                value={srcName}
                onChange={(e) => setSrcName(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              />
            </div>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "حالت دریافت" : "Source Mode"}</label>
              <select
                value={srcMode}
                onChange={(e) => setSrcMode(e.target.value as any)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="datasource_query">{isFa ? "منبع داده (Data Source) + کوئری SQL" : "Data Source + SQL Query"}</option>
                <option value="dataset_query">{isFa ? "دیتاست انبار داده + کوئری SQL" : "Warehouse Dataset Query"}</option>
              </select>
            </div>
          </div>

          {srcMode === "datasource_query" ? (
            <div>
              <label className="block font-semibold mb-1">{isFa ? "انتخاب منبع داده" : "Data Source"}</label>
              <select
                value={srcDataSourceId}
                onChange={(e) => setSrcDataSourceId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              >
                <option value="">{isFa ? "انتخاب کنید..." : "Select..."}</option>
                {dataSources.map((ds) => (
                  <option key={ds.id} value={ds.id}>{ds.name} ({ds.source_type})</option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label className="block font-semibold mb-1">{isFa ? "انتخاب دیتاست" : "Dataset"}</label>
              <select
                value={srcDatasetId}
                onChange={(e) => setSrcDatasetId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              >
                <option value="">{isFa ? "انتخاب کنید..." : "Select..."}</option>
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>{d.name}</option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block font-semibold mb-1">{isFa ? "کوئری SQL واحدهای سازمانی (SELECT)" : "Org Units SQL Query (SELECT)"}</label>
            <textarea
              rows={2}
              dir="ltr"
              value={srcSql}
              onChange={(e) => setSrcSql(e.target.value)}
              className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono text-[11px]"
              style={{ borderColor: "var(--bi-border)" }}
              required
            />
          </div>

          <div>
            <label className="block font-semibold mb-1">{isFa ? "کوئری SQL انتساب پرسنل (اختیاری)" : "Personnel Assignment SQL (Optional)"}</label>
            <textarea
              rows={2}
              dir="ltr"
              value={srcPersonnelSql}
              onChange={(e) => setSrcPersonnelSql(e.target.value)}
              placeholder="SELECT unit_id, person_name, username, role FROM org_staff"
              className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono text-[11px]"
              style={{ borderColor: "var(--bi-border)" }}
            />
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {[
              { label: isFa ? "ستون شناسه واحد*" : "unit_id_col*", val: unitIdCol, set: setUnitIdCol, cols: discoveredCols },
              { label: isFa ? "ستون نام واحد*" : "unit_name_col*", val: unitNameCol, set: setUnitNameCol, cols: discoveredCols },
              { label: isFa ? "ستون والد" : "parent_id_col", val: parentIdCol, set: setParentIdCol, cols: discoveredCols },
              { label: isFa ? "ستون سطح واحد" : "unit_level_col", val: unitLevelCol, set: setUnitLevelCol, cols: discoveredCols },
              { label: isFa ? "ستون نام شخص" : "person_name_col", val: personNameCol, set: setPersonNameCol, cols: discoveredPersCols },
              { label: isFa ? "ستون نام کاربری" : "username_col", val: usernameCol, set: setUsernameCol, cols: discoveredPersCols },
              { label: isFa ? "ستون نقش/پست" : "position_role_col", val: positionRoleCol, set: setPositionRoleCol, cols: discoveredPersCols },
            ].map((m) => (
              <div key={m.label}>
                <label className="block text-[10px] font-semibold mb-0.5">{m.label}</label>
                {m.cols.length > 0 ? (
                  <select
                    value={m.val}
                    onChange={(e) => m.set(e.target.value)}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="">—</option>
                    {m.cols.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                ) : (
                  <input
                    value={m.val}
                    onChange={(e) => m.set(e.target.value)}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                )}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input type="checkbox" checked={enforceSourceScope} onChange={(e) => setEnforceSourceScope(e.target.checked)} />
              <span>{isFa ? "اعمال اجباری محدوده چارت روی کوئری‌ها" : "Enforce mandatory chart scope"}</span>
            </label>
            <button
              type="submit"
              className="px-4 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5"
              style={{ background: "var(--bi-primary)" }}
            >
              <Plus className="w-3.5 h-3.5" /> {isFa ? "ثبت منبع و همگام‌سازی" : "Save & Sync Chart"}
            </button>
          </div>

          {previewRows.length > 0 && (
            <div className="pt-2 border-t text-[10px]" style={{ borderColor: "var(--bi-border)" }}>
              <div className="font-semibold mb-1">{isFa ? "نمونه سطرهای کشف‌شده:" : "Sample discovered rows:"}</div>
              <div className="max-h-24 overflow-auto font-mono opacity-80">
                {previewRows.slice(0, 3).map((r, i) => <div key={i}>{JSON.stringify(r)}</div>)}
              </div>
            </div>
          )}
        </form>

        {/* Active Org Chart Sources + Validation Status */}
        <div className="bi-card p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold flex items-center gap-2">
              <GitBranch className="w-4 h-4 text-emerald-500" />
              {isFa ? `منابع ثبت‌شده چارت سازمانی (${sources.length})` : `Registered Org-Chart Sources (${sources.length})`}
            </h2>
            <button onClick={loadAllOrgData} className="p-1.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>

          {sources.length === 0 ? (
            <div className="py-8 text-center opacity-60">
              {isFa
                ? "هنوز منبع چارت سازمانی پویایی ثبت نشده است. از فرم کناری یک منبع داده یا دیتاست متصل کنید یا واحد دستی بسازید."
                : "No org-chart source configured yet."}
            </div>
          ) : (
            <div className="space-y-2">
              {sources.map((s) => (
                <div key={s.id} className="p-3 rounded-lg border space-y-1.5" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <div className="font-bold">{s.name}</div>
                      <div className="text-[10px] opacity-70">
                        {s.source_mode} · {s.mapping_json?.unit_id_col || "?"} → {s.mapping_json?.unit_name_col || "?"}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleSyncSource(s.id)}
                        disabled={syncingId === s.id}
                        className="px-2.5 py-1 rounded text-white font-semibold flex items-center gap-1"
                        style={{ background: "var(--bi-primary)" }}
                      >
                        <RefreshCw className={`w-3 h-3 ${syncingId === s.id ? "animate-spin" : ""}`} />
                        {isFa ? "همگام‌سازی فوری" : "Sync Now"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteSource(s.id)}
                        className="p-1 rounded text-red-500 hover:bg-red-500/10"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2 text-[10px]" style={{ color: "var(--bi-muted)" }}>
                    <span>{isFa ? "وضعیت:" : "Active:"} <b>{s.is_active ? (isFa ? "فعال" : "Active") : (isFa ? "غیرفعال" : "Inactive")}</b></span>
                    {s.last_synced_at && <span>· {new Date(s.last_synced_at).toLocaleString(isFa ? "fa-IR" : "en-US")}</span>}
                    {s.last_sync_summary && (s.last_sync_summary.added_units !== undefined || s.last_sync_summary.updated_units !== undefined) && (
                      <span>
                        · {(s.last_sync_summary.added_units ?? 0) + (s.last_sync_summary.updated_units ?? 0)} {isFa ? "واحد" : "units"}
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {validationReport && (
            <div
              className={`p-3 rounded-lg border text-[11px] space-y-1 ${
                validationReport.is_fully_clean ? "border-emerald-500/40 bg-emerald-500/10" : "border-amber-500/40 bg-amber-500/10"
              }`}
            >
              <div className="font-bold flex items-center gap-1.5">
                {validationReport.is_fully_clean ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-amber-500" />
                )}
                {isFa ? "اعتبارسنجی ساختار درختی چارت:" : "Tree Integrity Validation:"}{" "}
                ({validationReport.total_unique_units ?? 0} {isFa ? "واحد یکتا" : "units"})
              </div>
              {Array.isArray(validationReport.warnings) &&
                validationReport.warnings.map((w: string, i: number) => <div key={i}>• {w}</div>)}
            </div>
          )}

          {/* My Scope Diagnostic */}
          {myScope && (
            <div className="p-3 rounded-lg border space-y-1 bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
              <div className="font-bold flex items-center gap-1.5">
                <ShieldCheck className="w-4 h-4 text-blue-500" />
                {isFa ? "حوزه دسترسی مؤثر کاربر فعلی (My Scope):" : "Current User Effective Org Scope:"}
              </div>
              <div className="text-[11px] opacity-85">
                {myScope.unrestricted
                  ? (isFa ? "دسترسی کامل سازمانی (مدیر ارشد)" : "Unrestricted Organization Access")
                  : myScope.deny_all
                  ? (isFa ? "مسدودشده (فاقد انتساب فعال — Fail-Closed)" : "Denied (Unassigned — Fail-Closed)")
                  : `${(myScope.allowed_unit_ids || []).length} ${isFa ? "واحد مجاز" : "allowed units"}`}
              </div>
              {!myScope.unrestricted && Array.isArray(myScope.allowed_unit_names) && myScope.allowed_unit_names.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {myScope.allowed_unit_names.slice(0, 12).map((un: string) => (
                    <span key={un} className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-500 text-[10px] font-semibold">
                      {un}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 3. Interactive Hierarchy Tree & User Assignments */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bi-card p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-bold flex items-center gap-2">
              <Building2 className="w-4 h-4 text-blue-500" />
              {isFa ? `درخت تعاملی چارت سازمانی (${flatUnits.length} واحد)` : `Interactive Org Tree (${flatUnits.length} units)`}
            </h2>
            <input
              value={treeSearch}
              onChange={(e) => setTreeSearch(e.target.value)}
              placeholder={isFa ? "جستجوی واحد..." : "Search unit..."}
              className="px-2.5 py-1 rounded border bg-transparent text-xs w-40"
              style={{ borderColor: "var(--bi-border)" }}
            />
          </div>

          <div className="max-h-72 overflow-y-auto p-2 rounded-lg border" style={{ borderColor: "var(--bi-border)" }}>
            {treeData.length === 0 ? (
              <div className="py-8 text-center opacity-60">
                {isFa ? "واحدی در چارت سازمانی وجود ندارد." : "No org units available."}
              </div>
            ) : (
              renderTreeNodes(treeData)
            )}
          </div>

          {/* Quick Manual Unit Creation */}
          <form onSubmit={handleCreateUnit} className="pt-2 border-t grid grid-cols-2 sm:grid-cols-4 gap-1.5" style={{ borderColor: "var(--bi-border)" }}>
            <input
              value={newUnitExtId}
              onChange={(e) => setNewUnitExtId(e.target.value)}
              placeholder={isFa ? "شناسه واحد (کد)" : "Unit Code"}
              className="px-2 py-1 rounded border bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
              required
            />
            <input
              value={newUnitName}
              onChange={(e) => setNewUnitName(e.target.value)}
              placeholder={isFa ? "نام واحد" : "Unit Name"}
              className="px-2 py-1 rounded border bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
              required
            />
            <select
              value={newUnitParentId}
              onChange={(e) => setNewUnitParentId(e.target.value)}
              className="px-2 py-1 rounded border bg-transparent"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <option value="">{isFa ? "ریشه (بدون والد)" : "Root Unit"}</option>
              {flatUnits.map((u) => (
                <option key={u.id} value={u.id}>{u.unit_name}</option>
              ))}
            </select>
            <div className="flex gap-1">
              <select
                value={newUnitLevel}
                onChange={(e) => setNewUnitLevel(e.target.value)}
                className="flex-1 px-1.5 py-1 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="organization">{isFa ? "سازمان" : "Org"}</option>
                <option value="deputy">{isFa ? "معاونت" : "Deputy"}</option>
                <option value="office">{isFa ? "اداره/دفتر" : "Office"}</option>
                <option value="department">{isFa ? "بخش" : "Dept"}</option>
                <option value="unit">{isFa ? "واحد" : "Unit"}</option>
              </select>
              <button
                type="submit"
                className="px-2.5 py-1 rounded text-white font-semibold"
                style={{ background: "var(--bi-primary)" }}
              >
                +
              </button>
            </div>
          </form>
        </div>

        <div className="bi-card p-5 space-y-4">
          <h2 className="text-sm font-bold flex items-center gap-2">
            <UserCheck className="w-4 h-4 text-emerald-500" />
            {isFa ? "انتساب کاربران به واحدهای چارت و دامنه دسترسی" : "User-to-Unit Assignments & Subtree Scope"}
          </h2>

          <form onSubmit={handleCreateAssignment} className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <div>
              <label className="block font-semibold mb-1">{isFa ? "کاربر سیستم" : "System User"}</label>
              <select
                value={assignUserId}
                onChange={(e) => setAssignUserId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              >
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name || u.username} ({u.username})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "واحد سازمانی" : "Org Unit"}</label>
              <select
                value={assignUnitId}
                onChange={(e) => setAssignUnitId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              >
                <option value="">{isFa ? "انتخاب واحد..." : "Select unit..."}</option>
                {flatUnits.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.unit_name} (#{u.external_unit_id})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "دامنه دسترسی (Scope Mode)" : "Scope Mode"}</label>
              <select
                value={assignScopeMode}
                onChange={(e) => setAssignScopeMode(e.target.value as any)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="subtree">{isFa ? "این واحد + تمام زیرمجموعه‌ها (Subtree)" : "Subtree (Unit + Descendants)"}</option>
                <option value="self_only">{isFa ? "فقط همین واحد (Self Only)" : "Self Only (Exact Unit)"}</option>
              </select>
            </div>
            <div className="flex items-end justify-between gap-2 pb-1">
              <select
                value={assignRole}
                onChange={(e) => setAssignRole(e.target.value)}
                className="px-2 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="manager">{isFa ? "مدیر/رئیس" : "Manager"}</option>
                <option value="staff">{isFa ? "کارشناس" : "Staff"}</option>
              </select>
              <label className="flex items-center gap-1 cursor-pointer">
                <input type="checkbox" checked={assignPrimary} onChange={(e) => setAssignPrimary(e.target.checked)} />
                <span>{isFa ? "اصلی" : "Primary"}</span>
              </label>
              <button
                type="submit"
                className="px-3.5 py-1.5 rounded-lg text-white font-semibold"
                style={{ background: "var(--bi-primary)" }}
              >
                {isFa ? "ثبت انتساب" : "Assign"}
              </button>
            </div>
          </form>

          <div className="max-h-64 overflow-y-auto space-y-1.5 pt-2 border-t" style={{ borderColor: "var(--bi-border)" }}>
            {assignments.length === 0 ? (
              <div className="py-6 text-center opacity-60">
                {isFa ? "انتسابی ثبت نشده است." : "No assignments yet."}
              </div>
            ) : (
              assignments.map((a) => (
                <div
                  key={a.id}
                  className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded border"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <div className="min-w-0">
                    <div className="font-semibold truncate">
                      {a.person_name || a.username || a.user_id} →{" "}
                      <span className="text-blue-500">{unitNameById[a.unit_id] || a.unit_id}</span>
                    </div>
                    <div className="text-[10px] opacity-70">
                      {a.scope_mode === "subtree"
                        ? isFa ? "واحد و زیرمجموعه" : "Subtree"
                        : isFa ? "فقط خود واحد" : "Self Only"}
                      {a.position_role ? ` · ${a.position_role}` : ""}
                      {a.is_primary ? (isFa ? " · اصلی" : " · Primary") : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDeleteAssignment(a.id)}
                    className="p-1 text-red-500 hover:bg-red-500/10 rounded"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
