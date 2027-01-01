"use client";

import React, { useEffect, useState } from "react";
import { Download, Eye, GitMerge, Loader2, Plus, Trash2, X } from "lucide-react";
import WidgetRenderer from "@/components/charts/WidgetRenderer";
import { apiDownload, apiFetch } from "@/lib/api";
import { CHART_REGISTRY } from "@/lib/chart-registry";
import { useBi } from "@/lib/context";
import { saveDemoWidgetEdit } from "@/lib/demoStore";
import { parseBpmnXml } from "@/lib/bpmnParser";
import {
  DashboardWidget,
  DatasetInfo,
  DrillLevelRule,
  EnterpriseTableComputedColumn,
  EnterpriseTableSettings,
  VisibilityConditionGroup,
  VisibilityConditionRule,
  WidgetLabelOverrides,
  WidgetVisibilityRules,
} from "@/types/bi";

interface Props {
  widget: DashboardWidget;
  datasets: DatasetInfo[];
  pages: { id: string; title: string }[];
  allWidgets?: { id: string; title: string; chart_type: string }[];
  bpmnAnalytics?: any;
  onClose: () => void;
  onUpdated: () => void;
  onChartSwitched?: (widgetId: string, chartType: string) => void;
}

function VisibilityGroupEditor({
  group,
  dsFields,
  allWidgets,
  isFa,
  depth = 0,
  onChange,
  onRemove,
}: {
  group: { logic: "AND" | "OR"; children: Array<VisibilityConditionRule | VisibilityConditionGroup> };
  dsFields: { field_name: string }[];
  allWidgets: { id: string; title: string; chart_type: string }[];
  isFa: boolean;
  depth?: number;
  onChange: (next: { logic: "AND" | "OR"; children: Array<VisibilityConditionRule | VisibilityConditionGroup> }) => void;
  onRemove?: () => void;
}) {
  const children = group.children || [];
  const updateChild = (idx: number, nextChild: VisibilityConditionRule | VisibilityConditionGroup) => {
    const next = [...children];
    next[idx] = nextChild;
    onChange({ ...group, children: next });
  };
  const removeChild = (idx: number) => {
    onChange({ ...group, children: children.filter((_, i) => i !== idx) });
  };

  return (
    <div
      className="p-2 rounded border space-y-1.5"
      style={{
        borderColor: group.logic === "OR" ? "rgba(139,92,246,0.45)" : "var(--bi-border)",
        background: depth > 0 ? "rgba(139,92,246,0.04)" : "transparent",
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-1">
        <div className="inline-flex rounded border overflow-hidden text-[10px] font-bold" style={{ borderColor: "var(--bi-border)" }}>
          {(["AND", "OR"] as const).map((lg) => (
            <button
              key={lg}
              type="button"
              onClick={() => onChange({ ...group, logic: lg })}
              className="px-2 py-0.5"
              style={{
                background: group.logic === lg ? (lg === "OR" ? "#7c3aed" : "var(--bi-primary)") : "transparent",
                color: group.logic === lg ? "#fff" : "var(--bi-text)",
              }}
            >
              {lg}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() =>
              onChange({
                ...group,
                children: [...children, { kind: "rule", type: "drill_level", operator: "gte", value: 1, enabled: true }],
              })
            }
            className="px-1.5 py-0.5 rounded border text-[10px] font-semibold text-violet-500 border-violet-500/40"
          >
            + {isFa ? "شرط" : "Rule"}
          </button>
          {depth < 2 && (
            <button
              type="button"
              onClick={() =>
                onChange({
                  ...group,
                  children: [
                    ...children,
                    {
                      kind: "group",
                      logic: group.logic === "AND" ? "OR" : "AND",
                      enabled: true,
                      rules: [{ kind: "rule", type: "filter", field: dsFields[0]?.field_name || "", operator: "not_empty", value: "", enabled: true }],
                    },
                  ],
                })
              }
              className="px-1.5 py-0.5 rounded border text-[10px] font-semibold text-blue-500 border-blue-500/40 flex items-center gap-0.5"
            >
              <GitMerge className="w-2.5 h-2.5" /> {isFa ? "گروه" : "Group"}
            </button>
          )}
          {onRemove && (
            <button type="button" onClick={onRemove} className="text-red-500 p-0.5">
              <X className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {children.map((node, idx) => {
        const sub = (node as VisibilityConditionGroup).rules || (node as VisibilityConditionGroup).children;
        if (Array.isArray(sub) || (node as VisibilityConditionGroup).kind === "group") {
          const g = node as VisibilityConditionGroup;
          return (
            <VisibilityGroupEditor
              key={idx}
              group={{ logic: g.logic || "AND", children: sub || [] }}
              dsFields={dsFields}
              allWidgets={allWidgets}
              isFa={isFa}
              depth={depth + 1}
              onChange={(ng) => updateChild(idx, { kind: "group", logic: ng.logic, enabled: g.enabled !== false, rules: ng.children })}
              onRemove={() => removeChild(idx)}
            />
          );
        }

        const cond = node as VisibilityConditionRule;
        const needField = ["filter", "widget_selection", "org_unit", "process_type", "execution_status"].includes(cond.type);
        const needWidget = ["drill_level", "widget_selection", "process_type"].includes(cond.type);
        const needValue = cond.operator !== "empty" && cond.operator !== "is_empty" && cond.operator !== "not_empty";

        return (
          <div key={idx} className="p-1.5 rounded border space-y-1 bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
            <div className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={cond.enabled !== false}
                onChange={(e) => updateChild(idx, { ...cond, enabled: e.target.checked })}
                title={isFa ? "فعال/غیرفعال" : "Enable/Disable"}
              />
              <select
                value={cond.type}
                onChange={(e) => updateChild(idx, { ...cond, type: e.target.value as any })}
                className="flex-1 px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="drill_level">{isFa ? "سطح دریل (Drill Level)" : "Drill Level"}</option>
                <option value="filter">{isFa ? "فیلتر فعال داشبورد" : "Active Filter"}</option>
                <option value="widget_selection">{isFa ? "انتخاب در ویجت مبدا" : "Widget Selection"}</option>
                <option value="org_unit">{isFa ? "واحد سازمانی" : "Org Unit"}</option>
                <option value="process_type">{isFa ? "نوع فرایند" : "Process Type"}</option>
                <option value="execution_status">{isFa ? "وضعیت اجرا" : "Execution Status"}</option>
                <option value="analysis_unit">{isFa ? "واحد تحلیل" : "Analysis Unit"}</option>
                <option value="role">{isFa ? "نقش کاربر" : "User Role"}</option>
              </select>
              <select
                value={cond.operator || "eq"}
                onChange={(e) => updateChild(idx, { ...cond, operator: e.target.value })}
                className="w-20 px-1 py-0.5 rounded border bg-transparent text-[10px]"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="eq">=</option>
                <option value="neq">!=</option>
                <option value="gte">&gt;=</option>
                <option value="lte">&lt;=</option>
                <option value="gt">&gt;</option>
                <option value="contains">{isFa ? "شامل" : "contains"}</option>
                <option value="not_empty">{isFa ? "پر باشد" : "not empty"}</option>
                <option value="empty">{isFa ? "خالی باشد" : "empty"}</option>
                <option value="in">IN</option>
                <option value="not_in">NOT IN</option>
              </select>
              <button type="button" onClick={() => removeChild(idx)} className="text-red-500 p-0.5">
                <X className="w-3 h-3" />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-1">
              {needWidget && allWidgets.length > 0 && (
                <select
                  value={cond.source_widget_id || cond.widget_id || ""}
                  onChange={(e) => updateChild(idx, { ...cond, source_widget_id: e.target.value || undefined, widget_id: e.target.value || undefined })}
                  className="flex-1 min-w-[100px] px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="">{cond.type === "drill_level" ? (isFa ? "خود ویجت" : "Self Widget") : (isFa ? "همه ویجت‌ها" : "Any Widget")}</option>
                  {allWidgets.map((aw) => (
                    <option key={aw.id} value={aw.id}>{aw.title}</option>
                  ))}
                </select>
              )}
              {needField && (
                <input
                  value={cond.field_name || cond.field || ""}
                  onChange={(e) => updateChild(idx, { ...cond, field_name: e.target.value, field: e.target.value })}
                  placeholder={isFa ? "نام ستون..." : "Field name..."}
                  list="pp-ds-fields-list"
                  className="flex-1 min-w-[90px] px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              )}
              {needValue && (
                <input
                  value={Array.isArray(cond.value) ? cond.value.join(",") : String(cond.value ?? "")}
                  onChange={(e) => {
                    const valRaw = e.target.value;
                    const val =
                      cond.type === "drill_level" && cond.operator !== "in"
                        ? Number(valRaw)
                        : cond.operator === "in" || cond.operator === "not_in"
                        ? valRaw.split(",").map((s) => s.trim()).filter(Boolean)
                        : valRaw;
                    updateChild(idx, { ...cond, value: val });
                  }}
                  placeholder={cond.type === "drill_level" ? "1" : isFa ? "مقدار شرط" : "Condition value"}
                  className="flex-1 min-w-[90px] px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              )}
            </div>
          </div>
        );
      })}
      <datalist id="pp-ds-fields-list">
        {dsFields.map((f) => <option key={f.field_name} value={f.field_name} />)}
      </datalist>
    </div>
  );
}

export default function PropertiesPanel({ widget, datasets, pages, allWidgets = [], bpmnAnalytics, onClose, onUpdated, onChartSwitched }: Props) {
  const { t, locale, authStatus, showToast } = useBi();
  const isFa = locale === "fa";
  const [tab, setTab] = useState<"data" | "viz" | "style" | "filters" | "drill" | "advanced">("data");

  // Local editable drafts initialized from widget (and seeded from active BPMN mapping when available)
  const [title, setTitle] = useState(widget.title);
  const [description, setDescription] = useState(widget.description || "");
  const [datasetId, setDatasetId] = useState(widget.dataset_id || "");
  const [queryMode, setQueryMode] = useState(widget.query.query_mode || "visual");
  const [sqlText, setSqlText] = useState(widget.query.sql_text || "");
  const [visualSpec, setVisualSpec] = useState<Record<string, any>>(() => {
    const baseSpec = widget.query.visual_spec || {};
    if (widget.chart_type === "bpmn") {
      const mergedBpmn = {
        ...(bpmnAnalytics?.mapping || {}),
        ...(widget.config?.visualization?.bpmn_config || {}),
        ...(baseSpec.bpmn_config || {}),
      };
      return { ...baseSpec, bpmn_config: mergedBpmn };
    }
    return baseSpec;
  });
  const [style, setStyle] = useState<Record<string, any>>(widget.config.style || {});
  const [viz, setViz] = useState<Record<string, any>>(widget.config.visualization || {});
  const [interactions, setInteractions] = useState<Record<string, any>>(widget.config.interactions || {});
  const [visibilityRules, setVisibilityRules] = useState<WidgetVisibilityRules>(() => {
    const raw = widget.config.visibility_rules || { enabled: false, logic: "AND", hide_mode: "collapse", conditions: [] };
    const kids = raw.rules || raw.conditions || raw.children || [];
    return { ...raw, rules: kids, conditions: kids };
  });
  const [labelOverrides, setLabelOverrides] = useState<WidgetLabelOverrides>(
    widget.config.label_overrides || { columns: {}, values: {} }
  );
  const [tableSettings, setTableSettings] = useState<EnterpriseTableSettings>(
    widget.config.table_settings || { page_size: 25, density: "comfortable", show_summary_footer: true }
  );
  const [compColName, setCompColName] = useState("");
  const [compColLabel, setCompColLabel] = useState("");
  const [compColExpr, setCompColExpr] = useState("");
  const [compColFmt, setCompColFmt] = useState("number");
  const [hierarchy, setHierarchy] = useState<{ field: string }[]>(widget.drill_rule.hierarchy || []);
  const [levelRules, setLevelRules] = useState<DrillLevelRule[]>(
    widget.drill_rule.level_rules || []
  );
  const [rootAnalysisUnit, setRootAnalysisUnit] = useState<string>(
    widget.drill_rule.root_analysis_unit || "process_step"
  );
  const [drillThroughPage, setDrillThroughPage] = useState(widget.drill_rule.drill_through_page_id || "");
  const [fallbackFields, setFallbackFields] = useState<{ field_name: string; display_name?: string; data_type?: string }[]>([]);

  // Value label override quick-add draft
  const [valOvKey, setValOvKey] = useState("");
  const [valOvLabel, setValOvLabel] = useState("");

  // Live Visual Preview inside PropertiesPanel
  const [showLivePreview, setShowLivePreview] = useState(true);
  const [livePreviewLoading, setLivePreviewLoading] = useState(false);
  const [livePreviewData, setLivePreviewData] = useState<{ columns: string[]; rows: any[]; bpmn_analytics?: any } | null>(null);
  const [livePreviewError, setLivePreviewError] = useState<string | null>(null);

  // New Widget Filter form
  const [wfField, setWfField] = useState("");
  const [wfOp, setWfOp] = useState("eq");
  const [wfVal, setWfVal] = useState("");

  const activeDs = datasets.find((d) => d.id === datasetId);

  useEffect(() => {
    let active = true;
    if (!datasetId || (activeDs?.fields && activeDs.fields.length > 0)) {
      setFallbackFields([]);
      return;
    }
    apiFetch<any>(`/datasets/${datasetId}`)
      .then((res) => {
        if (!active) return;
        const flds = Array.isArray(res?.fields) ? res.fields : [];
        if (flds.length > 0) setFallbackFields(flds);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [datasetId, activeDs?.fields]);

  const dsFields = React.useMemo(() => {
    const byName = new Map<string, { field_name: string; display_name?: string; data_type?: string }>();
    const add = (fname?: string, dname?: string, dtype?: string) => {
      const k = String(fname || "").trim();
      if (!k) return;
      if (!byName.has(k)) {
        byName.set(k, { field_name: k, display_name: dname || k, data_type: dtype || "text" });
      }
    };
    for (const f of activeDs?.fields || []) add(f.field_name, f.display_name, f.data_type);
    for (const f of fallbackFields) add(f.field_name, f.display_name, f.data_type);
    for (const m of (bpmnAnalytics?.available_columns_meta || []) as any[]) {
      if (typeof m === "string") add(m, m);
      else if (m) add(m.field_name ?? m.name, m.display_name ?? m.label, m.data_type ?? m.type);
    }
    for (const c of (bpmnAnalytics?.available_columns || []) as string[]) add(c, c);
    return Array.from(byName.values());
  }, [activeDs?.fields, fallbackFields, bpmnAnalytics?.available_columns_meta, bpmnAnalytics?.available_columns]);

  useEffect(() => {
    if (!showLivePreview || !datasetId || queryMode !== "visual") {
      return;
    }
    if (widget.chart_type === "bpmn") {
      // Avoid expensive /queries/execute-visual preview on BPMN widgets; reuse existing BPMN analytics cleanly
      if (bpmnAnalytics) {
        setLivePreviewData({
          columns: bpmnAnalytics.available_columns || [],
          rows: [],
          bpmn_analytics: bpmnAnalytics,
        });
      }
      return;
    }
    const timer = setTimeout(() => {
      setLivePreviewLoading(true);
      setLivePreviewError(null);
      apiFetch<any>("/queries/execute-visual", {
        method: "POST",
        body: JSON.stringify({
          dataset_id: datasetId,
          visual_spec: visualSpec,
          filters: [],
        }),
      })
        .then((res) => {
          setLivePreviewData({ columns: res.columns || [], rows: res.rows || [] });
        })
        .catch((err: any) => {
          setLivePreviewError(err?.message || "Preview error");
        })
        .finally(() => setLivePreviewLoading(false));
    }, 350);
    return () => clearTimeout(timer);
  }, [showLivePreview, datasetId, queryMode, visualSpec, widget.chart_type, bpmnAnalytics]);

  const handleSave = async () => {
    try {
      await apiFetch(`/dashboards/widgets/${widget.id}`, {
        method: "PUT",
        body: JSON.stringify({
          title,
          description,
          dataset_id: datasetId || null,
          query_mode: queryMode,
          sql_text: sqlText || null,
          visual_spec_json: visualSpec,
          style_json: style,
          visualization_json: viz,
          interactions_json: interactions,
          visibility_rules: visibilityRules,
          label_overrides: labelOverrides,
          table_settings: tableSettings,
          drill_hierarchy: hierarchy,
          drill_rules: levelRules,
          root_analysis_unit: rootAnalysisUnit,
          drill_through_page_id: drillThroughPage || null,
        }),
      });
      if ((widget.chart_type === "bpmn" || visualSpec.bpmn_config) && visualSpec.bpmn_config) {
        const bc = visualSpec.bpmn_config;
        await apiFetch(`/dashboards/widgets/${widget.id}/bpmn-mapping`, {
          method: "PUT",
          body: JSON.stringify({
            process_field: bc.process_field || null,
            step_field: bc.step_field || null,
            wait_field: bc.wait_field || null,
            entered_at_field: bc.entered_at_field || null,
            exited_at_field: bc.exited_at_field || null,
            request_id_field: bc.request_id_field || null,
            row_id_field: bc.row_id_field || null,
            request_title_field: bc.request_title_field || null,
            status_field: bc.status_field || null,
            sla_field: bc.sla_field || null,
            assignee_field: bc.assignee_field || null,
            assignee_role_field: bc.assignee_role_field || null,
            department_field: bc.department_field || null,
            deputy_field: bc.deputy_field || null,
            heatmap_enabled: bc.heatmap_enabled ?? true,
            heatmap_metric: bc.heatmap_metric || "avg_wait",
            usage_mode: bc.usage_mode || "date_column",
            usage_date_col: bc.usage_date_col || null,
            usage_month_col: bc.usage_month_col || null,
            usage_year_col: bc.usage_year_col || null,
          }),
        });
      }
      if (typeof window !== "undefined" && authStatus?.environment === "vercel-preview-demo") {
        saveDemoWidgetEdit(widget.dashboard_id, widget.id, {
          title,
          visual_spec: visualSpec,
        });
      }
      showToast(isFa ? "تنظیمات ویجت ذخیره و اعمال شد" : "Widget properties saved");
      onUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSwitchChart = async (targetType: string) => {
    try {
      const res = await apiFetch(`/dashboards/widgets/${widget.id}/switch-chart`, {
        method: "POST",
        body: JSON.stringify({ target_chart_type: targetType }),
      });
      onChartSwitched?.(widget.id, targetType);
      if (res.warnings?.length) {
        showToast(res.warnings[0]);
      } else {
        showToast(isFa ? `نمودار به ${targetType} تغییر یافت` : `Switched to ${targetType}`);
      }
      onUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAddWidgetFilter = async () => {
    if (!wfField) return;
    try {
      await apiFetch(`/dashboards/widgets/${widget.id}/filters`, {
        method: "POST",
        body: JSON.stringify({
          field_name: wfField,
          filter_type: "dropdown",
          operator: wfOp,
          value: wfVal,
        }),
      });
      setWfVal("");
      showToast(isFa ? "فیلتر ویجت اضافه شد" : "Widget filter added");
      onUpdated();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDeleteWidgetFilter = async (id: string) => {
    await apiFetch(`/dashboards/widget-filters/${id}`, { method: "DELETE" });
    onUpdated();
  };

  const tabs = [
    { id: "data", label: isFa ? "۱. داده و فرمول" : t("dataTab") },
    { id: "viz", label: isFa ? "۲. نوع نمودار" : t("vizTab") },
    { id: "style", label: isFa ? "۳. ظاهر و رنگ" : t("styleTab") },
    { id: "filters", label: isFa ? "۴. فیلترها" : t("filtersTab") },
    { id: "drill", label: isFa ? "۵. دریل‌داون" : t("interactionsTab") },
    { id: "advanced", label: isFa ? "۶. پیشرفته" : t("advancedTab") },
  ] as const;

  return (
    <div
      dir={isFa ? "rtl" : "ltr"}
      className="w-full lg:w-[410px] shrink-0 bi-card p-4 flex flex-col max-h-[88vh] lg:h-[calc(100vh-130px)] lg:sticky lg:top-4 overflow-hidden"
    >
      <div className="flex items-center justify-between pb-3 border-b" style={{ borderColor: "var(--bi-border)" }}>
        <div className="min-w-0">
          <h3 className="text-sm font-bold truncate max-w-[260px]">{title || widget.title}</h3>
          <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
            {isFa ? `ویرایشگر زنده ویجت · ${widget.chart_type}` : `Widget Properties · ${widget.chart_type}`}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setShowLivePreview((p) => !p)}
            className={`px-2 py-1 rounded border text-[10px] font-semibold flex items-center gap-1 ${
              showLivePreview ? "bg-blue-500/15 border-blue-500/50 text-blue-500" : ""
            }`}
            style={showLivePreview ? undefined : { borderColor: "var(--bi-border)" }}
          >
            <Eye className="w-3 h-3" />
            {isFa ? "پیش‌نمایش زنده" : "Live Preview"}
          </button>
          <button onClick={onClose} className="p-1 rounded hover:opacity-70"><X className="w-4 h-4" /></button>
        </div>
      </div>

      {/* Live Visual Preview Box */}
      {showLivePreview && queryMode === "visual" && datasetId && (
        <div
          className="mt-2.5 rounded-xl border p-2 shrink-0"
          style={{ borderColor: "var(--bi-border)", background: "rgba(59,130,246,0.03)" }}
        >
          <div className="flex items-center justify-between text-[10px] mb-1 px-1" style={{ color: "var(--bi-muted)" }}>
            <span>{isFa ? "پیش‌نمایش لحظه‌ای با داده‌های واقعی" : "Live Preview"}</span>
            {livePreviewLoading && <Loader2 className="w-3 h-3 animate-spin text-blue-500" />}
          </div>
          {livePreviewError ? (
            <div className="text-[10px] text-amber-500 py-3 text-center">{livePreviewError}</div>
          ) : livePreviewData ? (
            <div className="h-36">
              <WidgetRenderer
                chartType={widget.chart_type}
                columns={livePreviewData.columns}
                rows={livePreviewData.rows}
                styleConfig={style}
                vizConfig={viz}
                visualSpec={visualSpec}
                tableSettings={tableSettings}
                labelOverrides={labelOverrides}
                datasetId={datasetId || undefined}
                datasetFields={dsFields}
                bpmnAnalytics={livePreviewData.bpmn_analytics}
              />
            </div>
          ) : (
            <div className="h-24 flex items-center justify-center text-[10px] opacity-60">...</div>
          )}
        </div>
      )}

      {/* Tabs */}
      <div className="grid grid-cols-3 gap-1 py-2 border-b text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
        {tabs.map((tb) => (
          <button
            key={tb.id}
            onClick={() => setTab(tb.id)}
            className="py-1.5 px-2 rounded-md font-semibold transition truncate"
            style={{
              background: tab === tb.id ? "var(--bi-primary)" : "transparent",
              color: tab === tb.id ? "#fff" : "var(--bi-muted)",
            }}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto py-3 space-y-3 text-xs">
        {tab === "data" && (
          <>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "مجموعه‌داده مشترک (Dataset)" : "Dataset"}</label>
              <select
                value={datasetId}
                onChange={(e) => setDatasetId(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "انتخاب مجموعه‌داده..." : "Select dataset..."}</option>
                {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </div>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "حالت کوئری" : "Query Mode"}</label>
              <select
                value={queryMode}
                onChange={(e) => setQueryMode(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="visual">{isFa ? "سازنده دیداری (بدون کدنویسی)" : "Visual Aggregation Builder"}</option>
                <option value="sql">{isFa ? "کوئری سفارشی SQL" : "Custom SQL Query"}</option>
              </select>
            </div>

            {queryMode === "visual" ? (
              <>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "ستون محور X / دسته‌بندی (Dimension)" : "X Axis / Category Dimension"}</label>
                  <select
                    value={visualSpec.x_field || ""}
                    onChange={(e) => setVisualSpec({ ...visualSpec, x_field: e.target.value })}
                    className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="">{isFa ? "بدون دسته‌بندی (کارت KPI / عددی)" : "None (KPI / Scalar)"}</option>
                    {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name} ({f.data_type})</option>)}
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "تفکیک سری / گروه رنگی (اختیاری)" : "Series / Legend Split (Optional)"}</label>
                  <select
                    value={visualSpec.series_field || ""}
                    onChange={(e) => setVisualSpec({ ...visualSpec, series_field: e.target.value || undefined })}
                    className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="">{isFa ? "ندارد" : "None"}</option>
                    {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block font-semibold mb-1">{isFa ? "ستون شاخص (Y)" : "Y Measure"}</label>
                    <select
                      value={visualSpec.y_field || ""}
                      onChange={(e) => setVisualSpec({ ...visualSpec, y_field: e.target.value })}
                      className="w-full px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="*">{isFa ? "* (تعداد ردیف)" : "* (Rows)"}</option>
                      {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">{isFa ? "تابع تجمیع / فرمول" : "Aggregation / Formula"}</label>
                    <select
                      value={visualSpec.aggregation || "SUM"}
                      onChange={(e) => setVisualSpec({ ...visualSpec, aggregation: e.target.value })}
                      className="w-full px-2 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {["SUM", "AVG", "COUNT", "COUNT_DISTINCT", "MIN", "MAX", "MEDIAN", "RANK", "PERCENTAGE", "YOY", "MOM", "YTD", "MTD", "RUNNING_TOTAL", "RAW"].map((a) => (
                        <option key={a} value={a}>{a}</option>
                      ))}
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "شاخص دوم (نمودار ترکیبی / حبابی)" : "Secondary Y Measure"}</label>
                  <select
                    value={visualSpec.secondary_y_field || ""}
                    onChange={(e) => setVisualSpec({ ...visualSpec, secondary_y_field: e.target.value || undefined })}
                    className="w-full px-2 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="">{isFa ? "ندارد" : "None"}</option>
                    {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                  </select>
                </div>

                {/* Analysis Grain (Row vs Case) & Case ID Field */}
                <div className="p-2.5 rounded-lg border space-y-2 bg-slate-500/5" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-bold text-[11px]">
                    {isFa ? "واحد تحلیل کوئری (سطح رویداد در برابر سطح پرونده)" : "Analysis Grain (Row vs Case)"}
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "واحد تحلیل" : "Analysis Unit"}</label>
                      <select
                        value={visualSpec.analysis_unit || "row"}
                        onChange={(e) => setVisualSpec({ ...visualSpec, analysis_unit: e.target.value })}
                        className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        <option value="row">{isFa ? "ردیف / رویداد (Row)" : "Row / Event"}</option>
                        <option value="case">{isFa ? "پرونده / شیء یکتا (Case)" : "Unique Case / Object"}</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "ستون شناسه پرونده" : "Case ID Field"}</label>
                      <select
                        value={visualSpec.case_id_field || ""}
                        onChange={(e) => setVisualSpec({ ...visualSpec, case_id_field: e.target.value || undefined })}
                        className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        <option value="">{isFa ? "تشخیص خودکار" : "Auto-detect"}</option>
                        {dsFields.map((f) => (
                          <option key={f.field_name} value={f.field_name}>{f.field_name}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>

                {(widget.chart_type === "bpmn" || visualSpec.bpmn_config) && (
                  <div className="p-2.5 rounded-lg border space-y-2 bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                    <div className="font-bold text-[11px]">
                      {isFa ? "تنظیمات و نگاشت دائمی ویجت BPMN" : "BPMN Process Mapping & Heatmap"}
                    </div>
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={visualSpec.bpmn_config?.heatmap_enabled ?? true}
                        onChange={(e) =>
                          setVisualSpec({
                            ...visualSpec,
                            bpmn_config: { ...(visualSpec.bpmn_config || {}), heatmap_enabled: e.target.checked },
                          })
                        }
                      />
                      <span>{isFa ? "نمایش نقشه حرارتی زمان انتظار" : "Show Wait-Time Heatmap"}</span>
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      {[
                        { k: "process_field", fa: "نام فرآیند" },
                        { k: "step_field", fa: "گام / فعالیت" },
                        { k: "request_id_field", fa: "شناسه شیء / پرونده" },
                        { k: "row_id_field", fa: "شناسه ترتیب رویداد (id)" },
                        { k: "wait_field", fa: "زمان انتظار" },
                        { k: "entered_at_field", fa: "تاریخ ورود" },
                        { k: "exited_at_field", fa: "تاریخ خروج" },
                        { k: "sla_field", fa: "سقف استاندارد SLA" },
                        { k: "status_field", fa: "وضعیت" },
                        { k: "assignee_field", fa: "مسئول کارتابل" },
                        { k: "assignee_role_field", fa: "سمت / پست" },
                        { k: "department_field", fa: "اداره / واحد" },
                        { k: "deputy_field", fa: "معاونت" },
                      ].map((role) => (
                        <div key={role.k}>
                          <label className="block text-[10px] font-semibold">{isFa ? role.fa : role.k}</label>
                          <select
                            value={visualSpec.bpmn_config?.[role.k] || ""}
                            onChange={(e) =>
                              setVisualSpec({
                                ...visualSpec,
                                bpmn_config: { ...(visualSpec.bpmn_config || {}), [role.k]: e.target.value || null },
                              })
                            }
                            className="w-full px-1.5 py-1 rounded border bg-transparent text-[11px]"
                            style={{ borderColor: "var(--bi-border)" }}
                          >
                            <option value="">{isFa ? "— بدون نگاشت —" : "None / Clear"}</option>
                            {dsFields.map((f) => (
                              <option key={f.field_name} value={f.field_name}>
                                {f.display_name && f.display_name !== f.field_name ? `${f.display_name} (${f.field_name})` : f.field_name}
                              </option>
                            ))}
                          </select>
                        </div>
                      ))}
                    </div>
                    <div>
                      <label className="block text-[10px] font-semibold mb-1">
                        {isFa ? "بارگذاری فایل BPMN (.bpmn/.xml)" : "Upload BPMN Model (.bpmn/.xml)"}
                      </label>
                      <input
                        type="file"
                        accept=".bpmn,.xml"
                        onChange={async (ev) => {
                          const f = ev.target.files?.[0];
                          if (!f) return;
                          const xml = await f.text();
                          const parsed = parseBpmnXml(xml);
                          setVisualSpec({
                            ...visualSpec,
                            bpmn_config: {
                              ...(visualSpec.bpmn_config || {}),
                              process_name: parsed.processName,
                              bpmn_xml: xml,
                              nodes: parsed.nodes,
                              edges: parsed.edges,
                            },
                          });
                          showToast(`مدل BPMN با ${parsed.nodes.length} گام بارگذاری شد`);
                        }}
                        className="text-[10px]"
                      />
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div>
                <label className="block font-semibold mb-1">{isFa ? "متن کوئری SQL (فقط SELECT)" : "SQL Query"}</label>
                <textarea
                  rows={6}
                  dir="ltr"
                  value={sqlText}
                  onChange={(e) => setSqlText(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono text-[11px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
            )}
          </>
        )}

        {tab === "viz" && (
          <div className="space-y-2">
            <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
              {isFa
                ? "با کلیک روی هر نوع نمودار، نمایش ویجت با حفظ مجموعه داده و فیلترها تغییر می‌کند:"
                : "Click any chart type to convert live while preserving dataset, colors, and filters:"}
            </p>
            <div className="grid grid-cols-2 gap-1.5">
              {CHART_REGISTRY.map((ct) => {
                const active = widget.chart_type === ct.id;
                return (
                  <button
                    key={ct.id}
                    onClick={() => handleSwitchChart(ct.id)}
                    className="text-start px-2.5 py-2 rounded-lg border text-[11px] transition"
                    style={{
                      borderColor: active ? "var(--bi-primary)" : "var(--bi-border)",
                      background: active ? "var(--bi-primary)" : "transparent",
                      color: active ? "#fff" : "var(--bi-text)",
                    }}
                  >
                    <div className="font-semibold truncate">{isFa ? ct.labelFa : ct.label}</div>
                    <div className="text-[10px] opacity-70">{ct.category}</div>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {tab === "style" && (
          <>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "عنوان ویجت" : "Widget Title"}</label>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </div>
            <div>
              <label className="block font-semibold mb-1">{isFa ? "توضیحات" : "Description"}</label>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold mb-1">{isFa ? "رنگ پس‌زمینه" : "Background Color"}</label>
                <input
                  type="color"
                  value={style.background_color || "#ffffff"}
                  onChange={(e) => setStyle({ ...style, background_color: e.target.value })}
                  className="w-full h-8 rounded border bg-transparent"
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "رنگ متن" : "Text Color"}</label>
                <input
                  type="color"
                  value={style.text_color || "#0f172a"}
                  onChange={(e) => setStyle({ ...style, text_color: e.target.value })}
                  className="w-full h-8 rounded border bg-transparent"
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold mb-1">{isFa ? "فرمت اعداد" : "Number Format"}</label>
                <select
                  value={style.number_format || "number"}
                  onChange={(e) => setStyle({ ...style, number_format: e.target.value })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="number">{isFa ? "عددی" : "Number"}</option>
                  <option value="currency">{isFa ? "ارزی / مبلغ" : "Currency"}</option>
                  <option value="percentage">{isFa ? "درصد (%)" : "Percentage (%)"}</option>
                  <option value="custom">{isFa ? "واحد سفارشی" : "Custom Unit"}</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "تعداد اعشار" : "Decimals"}</label>
                <input
                  type="number"
                  min={0}
                  max={4}
                  value={style.decimals ?? 0}
                  onChange={(e) => setStyle({ ...style, decimals: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold mb-1">{isFa ? "اندازه فونت (px)" : "Font Size (px)"}</label>
                <input
                  type="number"
                  min={9}
                  max={22}
                  value={style.font_size ?? 11}
                  onChange={(e) => setStyle({ ...style, font_size: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "گردی گوشه‌ها (px)" : "Corner Radius (px)"}</label>
                <input
                  type="number"
                  min={0}
                  max={32}
                  value={style.border_radius ?? 12}
                  onChange={(e) => setStyle({ ...style, border_radius: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold mb-1">{isFa ? "ضخامت خط" : "Line Width"}</label>
                <input
                  type="number"
                  step={0.5}
                  min={1}
                  max={8}
                  value={style.line_width ?? 2.5}
                  onChange={(e) => setStyle({ ...style, line_width: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "رنگ اصلی سری داده" : "Primary Series Color"}</label>
                <input
                  type="color"
                  value={style.colors?.[0] || "#2563eb"}
                  onChange={(e) => setStyle({ ...style, colors: [e.target.value, ...(style.colors?.slice(1) || ["#0ea5e9", "#10b981", "#f59e0b"])] })}
                  className="w-full h-8 rounded border bg-transparent"
                />
              </div>
            </div>
            <div className="space-y-1.5 pt-1">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={viz.show_legend !== false} onChange={(e) => setViz({ ...viz, show_legend: e.target.checked })} />
                <span>{isFa ? "نمایش راهنما (Legend)" : "Show Legend"}</span>
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={viz.show_tooltip !== false} onChange={(e) => setViz({ ...viz, show_tooltip: e.target.checked })} />
                <span>{isFa ? "نمایش راهنمای شناور (Tooltip)" : "Show Tooltip"}</span>
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={Boolean(viz.data_labels)} onChange={(e) => setViz({ ...viz, data_labels: e.target.checked })} />
                <span>{isFa ? "نمایش برچسب مقادیر روی نمودار" : "Show Data Labels"}</span>
              </label>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "حالت نمایش اعداد (اختصار)" : "Number Display Mode"}</label>
                <select
                  value={
                    style.abbreviate_mode ||
                    (style.abbreviate === true ? "abbreviate" : style.abbreviate === false ? "exact" : "inherit")
                  }
                  onChange={(e) => {
                    const mode = e.target.value as "inherit" | "exact" | "abbreviate";
                    const nextStyle: Record<string, any> = { ...style, abbreviate_mode: mode };
                    if (mode === "inherit") delete nextStyle.abbreviate;
                    else nextStyle.abbreviate = mode === "abbreviate";
                    setStyle(nextStyle);
                  }}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="inherit">{isFa ? "ارث‌بری از داشبورد / تنظیمات کاربر" : "Inherit (Dashboard / User)"}</option>
                  <option value="exact">{isFa ? "نمایش عدد دقیق کامل (بدون K/M)" : "Exact Full Numbers"}</option>
                  <option value="abbreviate">{isFa ? "نمایش خلاصه (K / M / B)" : "Abbreviated (K / M / B)"}</option>
                </select>
              </div>
              <div className="grid grid-cols-2 gap-2 pt-1">
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "مرتب‌سازی پیش‌فرض" : "Default Sort"}</label>
                  <select
                    value={viz.sort_order || "default"}
                    onChange={(e) => setViz({ ...viz, sort_order: e.target.value })}
                    className="w-full px-2 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="default">{isFa ? "پیش‌فرض کوئری" : "Query Order"}</option>
                    <option value="desc">{isFa ? "نزولی (بیشترین)" : "Descending"}</option>
                    <option value="asc">{isFa ? "صعودی (کمترین)" : "Ascending"}</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "محدودیت Top-N" : "Top-N Limit"}</label>
                  <input
                    type="number"
                    min={0}
                    max={500}
                    value={viz.top_n ?? ""}
                    placeholder={isFa ? "همه" : "All"}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setViz({ ...viz, top_n: val > 0 ? val : null });
                    }}
                    className="w-full px-2 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
              </div>
            </div>

            {/* Part 7: Label & Axis & Column Overrides */}
            <div className="p-2.5 rounded-lg border space-y-2 pt-2 bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
              <div className="font-bold text-[11px]">
                {isFa ? "ویرایش برچسب‌های سفارشی (نمایش و خروجی Excel/PDF)" : "Custom Label Overrides (Chart, Table & Export)"}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "عنوان جایگزین ویجت" : "Override Title"}</label>
                  <input
                    value={labelOverrides.title || ""}
                    onChange={(e) => setLabelOverrides({ ...labelOverrides, title: e.target.value })}
                    placeholder={title}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "عنوان محور X" : "X-Axis Label"}</label>
                  <input
                    value={labelOverrides.x_axis || ""}
                    onChange={(e) => setLabelOverrides({ ...labelOverrides, x_axis: e.target.value })}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "عنوان محور Y" : "Y-Axis Label"}</label>
                  <input
                    value={labelOverrides.y_axis || ""}
                    onChange={(e) => setLabelOverrides({ ...labelOverrides, y_axis: e.target.value })}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
                <div>
                  <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "برچسب سری" : "Series Label"}</label>
                  <input
                    value={labelOverrides.series || ""}
                    onChange={(e) => setLabelOverrides({ ...labelOverrides, series: e.target.value })}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
              </div>

              {dsFields.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[10px] font-semibold">{isFa ? "تغییر نام ستون‌ها در جدول و خروجی:" : "Column Label Overrides:"}</div>
                  <div className="max-h-28 overflow-y-auto space-y-1">
                    {dsFields.slice(0, 14).map((f) => (
                      <div key={f.field_name} className="grid grid-cols-2 gap-1.5 items-center">
                        <span className="text-[10px] font-mono truncate opacity-75">{f.field_name}</span>
                        <input
                          value={labelOverrides.columns?.[f.field_name] || ""}
                          onChange={(e) => {
                            const nextCols = { ...(labelOverrides.columns || {}) };
                            if (e.target.value) nextCols[f.field_name] = e.target.value;
                            else delete nextCols[f.field_name];
                            setLabelOverrides({ ...labelOverrides, columns: nextCols });
                          }}
                          placeholder={f.display_name || f.field_name}
                          className="px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                          style={{ borderColor: "var(--bi-border)" }}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Categorical Value Label Mapping */}
              <div className="space-y-1 pt-1 border-t" style={{ borderColor: "var(--bi-border)" }}>
                <div className="text-[10px] font-semibold">{isFa ? "ترجمه / برچسب مقادیر (مثلاً نام وضعیت‌ها):" : "Value Label Overrides:"}</div>
                {Object.entries(labelOverrides.values || {}).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between text-[10px] px-1.5 py-0.5 rounded bg-slate-500/10">
                    <span><b>{k}</b> → {v}</span>
                    <button
                      type="button"
                      onClick={() => {
                        const nv = { ...(labelOverrides.values || {}) };
                        delete nv[k];
                        setLabelOverrides({ ...labelOverrides, values: nv });
                      }}
                      className="text-red-500"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ))}
                <div className="flex gap-1">
                  <input
                    value={valOvKey}
                    onChange={(e) => setValOvKey(e.target.value)}
                    placeholder={isFa ? "مقدار اصلی" : "Raw value"}
                    className="flex-1 px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                  <input
                    value={valOvLabel}
                    onChange={(e) => setValOvLabel(e.target.value)}
                    placeholder={isFa ? "برچسب نمایشی" : "Display label"}
                    className="flex-1 px-1.5 py-0.5 rounded border bg-transparent text-[10px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (!valOvKey.trim() || !valOvLabel.trim()) return;
                      setLabelOverrides({
                        ...labelOverrides,
                        values: { ...(labelOverrides.values || {}), [valOvKey.trim()]: valOvLabel.trim() },
                      });
                      setValOvKey("");
                      setValOvLabel("");
                    }}
                    className="px-2 py-0.5 rounded text-white text-[10px] font-semibold"
                    style={{ background: "var(--bi-primary)" }}
                  >
                    +
                  </button>
                </div>
              </div>
            </div>

            {/* Enterprise Table Settings */}
            {(widget.chart_type === "table" || widget.chart_type === "enterprise_table") && (
              <div className="p-2.5 rounded-lg border space-y-2.5 bg-slate-500/5" style={{ borderColor: "var(--bi-border)" }}>
                <div className="font-bold text-[11px]">{isFa ? "تنظیمات تخصصی جدول داده (۳ گرین و ستون محاسباتی)" : "Enterprise Table Settings"}</div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "واحد تحلیل پیش‌فرض" : "Analysis Unit"}</label>
                    <select
                      value={tableSettings.analysis_unit || "process_step"}
                      onChange={(e) => setTableSettings({ ...tableSettings, analysis_unit: e.target.value })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="process_step">{isFa ? "سطح مرحله / ردیف" : "Process Step / Row"}</option>
                      <option value="process_instance">{isFa ? "سطح پرونده یکتا" : "Process Instance / Case"}</option>
                      <option value="process_type">{isFa ? "سطح نوع فرایند" : "Process Type Summary"}</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "آمار زمان انتظار" : "Wait Stat Mode"}</label>
                    <select
                      value={tableSettings.wait_stat_mode || "step"}
                      onChange={(e) => setTableSettings({ ...tableSettings, wait_stat_mode: e.target.value as any })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="step">{isFa ? "انتظار مرحله" : "Step Wait"}</option>
                      <option value="case_total">{isFa ? "مجموع انتظار پرونده" : "Case Total Wait"}</option>
                      <option value="both">{isFa ? "هر دو" : "Both"}</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "ستون شناسه پرونده" : "Case ID Field"}</label>
                    <select
                      value={tableSettings.case_id_field || ""}
                      onChange={(e) => setTableSettings({ ...tableSettings, case_id_field: e.target.value || undefined })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="">{isFa ? "تشخیص خودکار" : "Auto-detect"}</option>
                      {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.field_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "ستون نوع فرایند" : "Process Type Field"}</label>
                    <select
                      value={tableSettings.process_type_field || ""}
                      onChange={(e) => setTableSettings({ ...tableSettings, process_type_field: e.target.value || undefined })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="">{isFa ? "تشخیص خودکار" : "Auto-detect"}</option>
                      {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.field_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "تعداد ردیف در صفحه" : "Page Size"}</label>
                    <select
                      value={tableSettings.page_size || 25}
                      onChange={(e) => setTableSettings({ ...tableSettings, page_size: Number(e.target.value) })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {[15, 25, 50, 100, 200].map((ps) => <option key={ps} value={ps}>{ps}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "چگالی" : "Density"}</label>
                    <select
                      value={tableSettings.density || "comfortable"}
                      onChange={(e) => setTableSettings({ ...tableSettings, density: e.target.value as any })}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="comfortable">{isFa ? "استاندارد" : "Comfortable"}</option>
                      <option value="compact">{isFa ? "فشرده" : "Compact"}</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "گروه‌بندی پیش‌فرض (با کاما)" : "Group By (comma-sep)"}</label>
                    <input
                      value={(tableSettings.group_by || []).join(", ")}
                      onChange={(e) =>
                        setTableSettings({
                          ...tableSettings,
                          group_by: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                        })
                      }
                      placeholder="process_name, office_name"
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "ستون‌های ثابت (Pinned)" : "Pinned Columns"}</label>
                    <input
                      value={(tableSettings.pinned_columns || []).join(", ")}
                      onChange={(e) =>
                        setTableSettings({
                          ...tableSettings,
                          pinned_columns: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                        })
                      }
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-[10px] font-semibold mb-0.5">{isFa ? "ستون‌های مخفی (Hidden — با کاما)" : "Hidden Columns (comma-sep)"}</label>
                  <input
                    value={(tableSettings.hidden_columns || []).join(", ")}
                    onChange={(e) =>
                      setTableSettings({
                        ...tableSettings,
                        hidden_columns: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                      })
                    }
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>

                {/* Computed Columns Builder */}
                <div className="pt-1 border-t space-y-1.5" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="text-[10px] font-bold">{isFa ? "ستون‌های محاسباتی جدول (Computed Columns):" : "Table Computed Columns:"}</div>
                  {(tableSettings.computed_columns || []).map((cc, ci) => (
                    <div key={ci} className="flex items-center justify-between gap-1 px-2 py-1 rounded bg-slate-500/10 text-[10px]">
                      <span className="truncate font-mono">
                        <b>{cc.label || cc.name}</b> = {cc.expression} ({cc.format || "number"})
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setTableSettings({
                            ...tableSettings,
                            computed_columns: (tableSettings.computed_columns || []).filter((_, j) => j !== ci),
                          })
                        }
                        className="text-red-500"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                  <div className="grid grid-cols-2 gap-1">
                    <input
                      value={compColName}
                      onChange={(e) => setCompColName(e.target.value)}
                      placeholder={isFa ? "نام فنی (مثلاً avg_per_step)" : "Field name"}
                      className="px-1.5 py-1 rounded border bg-transparent text-[10px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                    <input
                      value={compColLabel}
                      onChange={(e) => setCompColLabel(e.target.value)}
                      placeholder={isFa ? "عنوان نمایشی" : "Display label"}
                      className="px-1.5 py-1 rounded border bg-transparent text-[10px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  </div>
                  <div className="flex gap-1">
                    <input
                      dir="ltr"
                      value={compColExpr}
                      onChange={(e) => setCompColExpr(e.target.value)}
                      placeholder="valid_total_wait / step_count"
                      className="flex-1 px-1.5 py-1 rounded border bg-transparent font-mono text-[10px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                    <select
                      value={compColFmt}
                      onChange={(e) => setCompColFmt(e.target.value)}
                      className="px-1 py-1 rounded border bg-transparent text-[10px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="number">Number</option>
                      <option value="percentage">%</option>
                      <option value="currency">Currency</option>
                      <option value="duration_hours">Hours</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => {
                        if (!compColName.trim() || !compColExpr.trim()) return;
                        const nextCol: EnterpriseTableComputedColumn = {
                          name: compColName.trim(),
                          label: compColLabel.trim() || compColName.trim(),
                          expression: compColExpr.trim(),
                          format: compColFmt,
                        };
                        setTableSettings({
                          ...tableSettings,
                          computed_columns: [...(tableSettings.computed_columns || []), nextCol],
                        });
                        setCompColName("");
                        setCompColLabel("");
                        setCompColExpr("");
                      }}
                      className="px-2 py-1 rounded text-white text-[10px] font-semibold"
                      style={{ background: "var(--bi-primary)" }}
                    >
                      +
                    </button>
                  </div>
                </div>

                {/* Per-column Format & Alignment overrides */}
                {dsFields.length > 0 && (
                  <div className="pt-1 border-t space-y-1" style={{ borderColor: "var(--bi-border)" }}>
                    <div className="text-[10px] font-semibold">{isFa ? "فرمت / تراز / عرض هر ستون:" : "Per-Column Format / Align / Width:"}</div>
                    <div className="max-h-28 overflow-y-auto space-y-1">
                      {dsFields.slice(0, 10).map((f) => (
                        <div key={f.field_name} className="grid grid-cols-4 gap-1 items-center text-[10px]">
                          <span className="font-mono truncate opacity-80">{f.field_name}</span>
                          <select
                            value={tableSettings.column_formats?.[f.field_name] || ""}
                            onChange={(e) => {
                              const next = { ...(tableSettings.column_formats || {}) };
                              if (e.target.value) next[f.field_name] = e.target.value;
                              else delete next[f.field_name];
                              setTableSettings({ ...tableSettings, column_formats: next });
                            }}
                            className="px-1 py-0.5 rounded border bg-transparent"
                            style={{ borderColor: "var(--bi-border)" }}
                          >
                            <option value="">Auto</option>
                            <option value="number">Num</option>
                            <option value="currency">Currency</option>
                            <option value="percentage">%</option>
                            <option value="duration_hours">Hours</option>
                            <option value="boolean">Bool</option>
                          </select>
                          <select
                            value={tableSettings.column_alignments?.[f.field_name] || ""}
                            onChange={(e) => {
                              const next = { ...(tableSettings.column_alignments || {}) };
                              if (e.target.value) next[f.field_name] = e.target.value as any;
                              else delete next[f.field_name];
                              setTableSettings({ ...tableSettings, column_alignments: next });
                            }}
                            className="px-1 py-0.5 rounded border bg-transparent"
                            style={{ borderColor: "var(--bi-border)" }}
                          >
                            <option value="">Align</option>
                            <option value="start">Start</option>
                            <option value="center">Center</option>
                            <option value="end">End</option>
                          </select>
                          <input
                            type="number"
                            min={60}
                            max={600}
                            placeholder="px"
                            value={tableSettings.column_widths?.[f.field_name] ?? ""}
                            onChange={(e) => {
                              const next = { ...(tableSettings.column_widths || {}) };
                              const val = Number(e.target.value);
                              if (val > 0) next[f.field_name] = val;
                              else delete next[f.field_name];
                              setTableSettings({ ...tableSettings, column_widths: next });
                            }}
                            className="px-1 py-0.5 rounded border bg-transparent"
                            style={{ borderColor: "var(--bi-border)" }}
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap gap-3 pt-1">
                  <label className="flex items-center gap-1.5 cursor-pointer text-[11px]">
                    <input
                      type="checkbox"
                      checked={tableSettings.show_summary_footer !== false}
                      onChange={(e) => setTableSettings({ ...tableSettings, show_summary_footer: e.target.checked })}
                    />
                    <span>{isFa ? "فوتر جمع و میانگین" : "Summary Footer"}</span>
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer text-[11px]">
                    <input
                      type="checkbox"
                      checked={Boolean(tableSettings.include_footer_percentiles)}
                      onChange={(e) => setTableSettings({ ...tableSettings, include_footer_percentiles: e.target.checked })}
                    />
                    <span>{isFa ? "میانه و P90 در فوتر" : "Median & P90 Footer"}</span>
                  </label>
                </div>
              </div>
            )}
          </>
        )}

        {tab === "filters" && (
          <div className="space-y-3">
            <p className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
              {isFa
                ? "فیلترهای اختصاصی ویجت فقط روی همین نمودار اعمال می‌شوند."
                : "Widget-isolated filters only affect this chart without changing other widgets."}
            </p>
            {widget.widget_filters.map((wf) => (
              <div key={wf.id} className="flex items-center justify-between p-2 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                <span><b>{wf.field_name}</b> {wf.operator} {JSON.stringify(wf.value?.value ?? wf.value)}</span>
                <button onClick={() => handleDeleteWidgetFilter(wf.id)} className="text-red-500"><Trash2 className="w-3.5 h-3.5" /></button>
              </div>
            ))}
            <div className="space-y-2 pt-2 border-t" style={{ borderColor: "var(--bi-border)" }}>
              <select
                value={wfField}
                onChange={(e) => setWfField(e.target.value)}
                className="w-full px-2 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "انتخاب ستون..." : "Select field..."}</option>
                {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.field_name}</option>)}
              </select>
              <div className="grid grid-cols-2 gap-2">
                <select value={wfOp} onChange={(e) => setWfOp(e.target.value)} className="px-2 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="eq">{isFa ? "مساوی (=)" : "Equals"}</option>
                  <option value="neq">{isFa ? "نامساوی (!=)" : "Not Equals"}</option>
                  <option value="gt">{isFa ? "بزرگ‌تر از (>)" : "Greater Than"}</option>
                  <option value="lt">{isFa ? "کوچک‌تر از (<)" : "Less Than"}</option>
                  <option value="contains">{isFa ? "شامل" : "Contains"}</option>
                  <option value="not_null">{isFa ? "خالی نباشد" : "Not Null"}</option>
                </select>
                <input
                  value={wfVal}
                  onChange={(e) => setWfVal(e.target.value)}
                  placeholder={isFa ? "مقدار" : "Value"}
                  className="px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <button
                type="button"
                onClick={handleAddWidgetFilter}
                className="w-full py-1.5 rounded border font-semibold flex items-center justify-center gap-1"
                style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
              >
                <Plus className="w-3.5 h-3.5" /> {isFa ? "افزودن فیلتر ویجت" : "Add Widget Filter"}
              </button>
            </div>

            {/* Part 5: Conditional Widget Visibility & Dynamic Reflow */}
            <div className="p-2.5 rounded-lg border space-y-2 bg-violet-500/5" style={{ borderColor: "var(--bi-border)" }}>
              <div className="flex items-center justify-between">
                <span className="font-bold text-[11px]">
                  {isFa ? "نمایش شرطی ویجت (Conditional Visibility)" : "Conditional Visibility Rules"}
                </span>
                <label className="flex items-center gap-1 cursor-pointer text-[11px]">
                  <input
                    type="checkbox"
                    checked={Boolean(visibilityRules.enabled)}
                    onChange={(e) => setVisibilityRules({ ...visibilityRules, enabled: e.target.checked })}
                  />
                  <span>{isFa ? "فعال" : "Enabled"}</span>
                </label>
              </div>

              {visibilityRules.enabled && (
                <div className="space-y-2">
                  <div className="grid grid-cols-2 gap-1.5">
                    <select
                      value={visibilityRules.logic || "AND"}
                      onChange={(e) => setVisibilityRules({ ...visibilityRules, logic: e.target.value as any })}
                      className="px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="AND">{isFa ? "همه شروط برقرار باشند (AND)" : "All Match (AND)"}</option>
                      <option value="OR">{isFa ? "حداقل یک شرط (OR)" : "Any Match (OR)"}</option>
                    </select>
                    <select
                      value={visibilityRules.hide_mode || "collapse"}
                      onChange={(e) => setVisibilityRules({ ...visibilityRules, hide_mode: e.target.value as any })}
                      className="px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <option value="collapse">{isFa ? "مخفی و بازچینی فضا (Collapse)" : "Collapse & Reflow"}</option>
                      <option value="placeholder">{isFa ? "نمایش پیام راهنما" : "Placeholder Card"}</option>
                    </select>
                  </div>

                  {visibilityRules.hide_mode === "placeholder" && (
                    <input
                      value={visibilityRules.placeholder_text || ""}
                      onChange={(e) => setVisibilityRules({ ...visibilityRules, placeholder_text: e.target.value })}
                      placeholder={isFa ? "متن جایگزین هنگام پنهان بودن..." : "Placeholder message..."}
                      className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                  )}

                  <VisibilityGroupEditor
                    group={{
                      logic: visibilityRules.logic || "AND",
                      children: visibilityRules.rules || visibilityRules.conditions || [],
                    }}
                    dsFields={dsFields}
                    allWidgets={allWidgets}
                    isFa={isFa}
                    onChange={(ng) =>
                      setVisibilityRules({
                        ...visibilityRules,
                        logic: ng.logic,
                        rules: ng.children,
                        conditions: ng.children,
                      })
                    }
                  />
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "drill" && (
          <div className="space-y-3">
            <label className="flex items-center gap-2 font-semibold">
              <input
                type="checkbox"
                checked={interactions.cross_filter !== false}
                onChange={(e) => setInteractions({ ...interactions, cross_filter: e.target.checked })}
              />
              <span>{isFa ? "فعال‌سازی Cross-Filter با کلیک روی نمودار" : "Enable Cross-Filtering on Click"}</span>
            </label>

            <div>
              <label className="block text-[11px] font-semibold mb-1">
                {isFa ? "واحد تحلیل ریشه (سطح ۰ دریل)" : "Root Analysis Unit (Level 0)"}
              </label>
              <select
                value={rootAnalysisUnit}
                onChange={(e) => setRootAnalysisUnit(e.target.value)}
                className="w-full px-2 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="process_step">{isFa ? "سطح مرحله / ردیف (Step / Row)" : "Step / Row Level"}</option>
                <option value="process_instance">{isFa ? "سطح پرونده یکتا (Case / Instance)" : "Process Instance / Case Level"}</option>
                <option value="process_type">{isFa ? "سطح نوع فرایند (Process Type)" : "Process Type Summary"}</option>
              </select>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <span className="font-semibold">{isFa ? "سلسله‌مراتب، واحد تحلیل و جدول هر سطح Drill-Down" : "Per-Level Drill Hierarchy, Unit & Table"}</span>
                <button
                  type="button"
                  onClick={() => setHierarchy([...hierarchy, { field: dsFields[0]?.field_name || "year" }])}
                  className="text-blue-500 font-semibold"
                >
                  {isFa ? "+ افزودن سطح" : "+ Level"}
                </button>
              </div>
              <div className="space-y-2">
                {hierarchy.map((h, i) => {
                  const rule = levelRules.find((r) => r.level === i) || { level: i, chart_type: "" };
                  const updateRule = (patch: Partial<DrillLevelRule>) => {
                    const others = levelRules.filter((r) => r.level !== i);
                    const merged: DrillLevelRule = { ...rule, level: i, ...patch };
                    setLevelRules([...others, merged]);
                  };
                  const isTableInLevel =
                    rule.chart_type === "table" ||
                    rule.chart_type === "enterprise_table" ||
                    (!rule.chart_type && (widget.chart_type === "table" || widget.chart_type === "enterprise_table"));
                  const lvlTable = rule.table_settings || {};
                  return (
                    <div key={i} className="p-2 rounded border space-y-1.5" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="flex items-center gap-1.5">
                        <span className="w-12 font-semibold opacity-75">{isFa ? `سطح ${i}:` : `Lvl ${i}:`}</span>
                        <select
                          value={h.field}
                          onChange={(e) => {
                            const next = [...hierarchy];
                            next[i] = { field: e.target.value };
                            setHierarchy(next);
                          }}
                          className="flex-1 px-2 py-1 rounded border bg-transparent"
                          style={{ borderColor: "var(--bi-border)" }}
                        >
                          {dsFields.map((f) => <option key={f.field_name} value={f.field_name}>{f.field_name}</option>)}
                        </select>
                        <button onClick={() => setHierarchy(hierarchy.filter((_, j) => j !== i))} className="text-red-500">
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                      <div className="grid grid-cols-2 gap-1.5 text-[10px]">
                        <select
                          value={rule.chart_type || ""}
                          onChange={(e) => updateRule({ chart_type: e.target.value })}
                          className="px-1.5 py-1 rounded border bg-transparent"
                          style={{ borderColor: "var(--bi-border)" }}
                        >
                          <option value="">{isFa ? "حفظ نمودار" : "Keep chart"}</option>
                          {CHART_REGISTRY.map((c) => <option key={c.id} value={c.id}>{c.id}</option>)}
                        </select>
                        <select
                          value={rule.analysis_unit || ""}
                          onChange={(e) => updateRule({ analysis_unit: e.target.value || undefined })}
                          className="px-1.5 py-1 rounded border bg-transparent"
                          style={{ borderColor: "var(--bi-border)" }}
                        >
                          <option value="">{isFa ? "واحد پیش‌فرض" : "Default Unit"}</option>
                          <option value="process_step">{isFa ? "سطح مرحله (Step)" : "Step / Row"}</option>
                          <option value="process_instance">{isFa ? "سطح پرونده (Case)" : "Case / Instance"}</option>
                          <option value="process_type">{isFa ? "سطح نوع فرایند" : "Process Type"}</option>
                        </select>
                      </div>
                      {isTableInLevel && (
                        <div className="p-1.5 rounded bg-slate-500/5 border space-y-1 text-[10px]" style={{ borderColor: "var(--bi-border)" }}>
                          <div className="font-semibold opacity-80">{isFa ? `تنظیمات جدول سطح ${i}:` : `Level ${i} Table Settings:`}</div>
                          <div className="grid grid-cols-2 gap-1">
                            <input
                              value={(lvlTable.group_by || []).join(", ")}
                              onChange={(e) =>
                                updateRule({
                                  table_settings: {
                                    ...lvlTable,
                                    group_by: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                                  },
                                })
                              }
                              placeholder={isFa ? "گروه‌بندی (با کاما)" : "group_by"}
                              className="px-1.5 py-0.5 rounded border bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                            <input
                              value={(lvlTable.hidden_columns || []).join(", ")}
                              onChange={(e) =>
                                updateRule({
                                  table_settings: {
                                    ...lvlTable,
                                    hidden_columns: e.target.value.split(",").map((s) => s.trim()).filter(Boolean),
                                  },
                                })
                              }
                              placeholder={isFa ? "ستون‌های مخفی" : "hidden_columns"}
                              className="px-1.5 py-0.5 rounded border bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                          </div>
                        </div>
                      )}
                      <label className="flex items-center gap-1.5 text-[10px] cursor-pointer">
                        <input
                          type="checkbox"
                          checked={rule.sync_filters !== false}
                          onChange={(e) => updateRule({ sync_filters: e.target.checked })}
                        />
                        <span>{isFa ? "همگام‌سازی خودکار با فیلترهای داشبورد در این سطح" : "Sync drill selection with dashboard filters"}</span>
                      </label>
                    </div>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="block font-semibold mb-1">{isFa ? "صفحه مقصد Drill-Through" : "Drill-Through Target Page"}</label>
              <select
                value={drillThroughPage}
                onChange={(e) => setDrillThroughPage(e.target.value)}
                className="w-full px-2 py-1.5 rounded border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <option value="">{isFa ? "ندارد" : "None"}</option>
                {pages.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
              </select>
            </div>
          </div>
        )}

        {tab === "advanced" && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block font-semibold mb-1">{isFa ? "مقدار هدف (Target)" : "KPI Target Value"}</label>
                <input
                  type="number"
                  value={style.target_value ?? ""}
                  onChange={(e) => setStyle({ ...style, target_value: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "مقدار دوره قبل" : "KPI Previous Value"}</label>
                <input
                  type="number"
                  value={style.previous_value ?? ""}
                  onChange={(e) => setStyle({ ...style, previous_value: Number(e.target.value) })}
                  className="w-full px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
            </div>
            <div className="p-2.5 rounded border space-y-1 text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
              <div><b>{isFa ? "وضعیت تازگی:" : "Freshness:"}</b> {widget.dataset_freshness?.status || "fresh"}</div>
              <div><b>{isFa ? "نسخه داده:" : "Data Version:"}</b> v{widget.dataset_freshness?.data_version || 1}</div>
              <div><b>{isFa ? "تعداد ردیف:" : "Total Rows:"}</b> {widget.dataset_freshness?.row_count || 0}</div>
            </div>
            <div className="space-y-1.5">
              <div className="font-semibold">{isFa ? "خروجی داده‌های ویجت" : "Export Widget Data"}</div>
              <div className="flex gap-2">
                {["csv", "xlsx", "pdf"].map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => apiDownload(`/exports/widgets/${widget.id}/${fmt}`, `widget_${widget.id.slice(0, 6)}.${fmt}`)}
                    className="flex-1 py-1.5 rounded border text-xs font-semibold flex items-center justify-center gap-1"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <Download className="w-3 h-3" /> {fmt.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Save Button */}
      <div className="pt-3 border-t" style={{ borderColor: "var(--bi-border)" }}>
        <button
          onClick={handleSave}
          className="w-full py-2 rounded-lg text-xs font-bold text-white transition"
          style={{ background: "var(--bi-primary)" }}
        >
          {isFa ? "ذخیره و اعمال تغییرات ویجت" : "Apply & Save Widget Settings"}
        </button>
      </div>
    </div>
  );
}
