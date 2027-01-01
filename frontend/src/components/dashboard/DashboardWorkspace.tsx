"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Responsive } from "react-grid-layout";
import {
  ArrowLeft,
  ArrowUp,
  BookmarkCheck,
  Bot,
  Check,
  Clipboard,
  Copy,
  Download,
  Edit3,
  Eye,
  FileText,
  Filter,
  History,
  Layers,
  Maximize2,
  MessageSquare,
  Minimize2,
  Plus,
  Redo2,
  RefreshCw,
  RotateCcw,
  Save,
  Settings2,
  Share2,
  Sparkles,
  Trash2,
  Undo2,
  Wand2,
  X,
} from "lucide-react";
import Link from "next/link";
import ErrorBoundary from "@/components/common/ErrorBoundary";
import WidgetRenderer from "@/components/charts/WidgetRenderer";
import GlobalFilterBar from "@/components/dashboard/GlobalFilterBar";
import PropertiesPanel from "@/components/dashboard/PropertiesPanel";
import { PersianAssistantPanel } from "@/components/ai/PersianAssistantPanel";
import { IntelligentDashboardStudio } from "@/components/ai/IntelligentDashboardStudio";
import { apiDownload, apiFetch } from "@/lib/api";
import { CHART_REGISTRY, normalizePersonalOverlay, PersonalWidgetOverlay } from "@/lib/chart-registry";
import { useBi } from "@/lib/context";
import { hasPermission } from "@/lib/permissions";
import {
  addDemoCustomWidget,
  applyDemoDashboardOverrides,
  getDemoCreatedDashboards,
  markDemoWidgetDeleted,
  mergeDemoDashboardList,
} from "@/lib/demoStore";
import { BpmnGraphModel, inferBpmnFieldMapping, parseBpmnXml } from "@/lib/bpmnParser";
import { evaluateWidgetVisibility } from "@/lib/visibility";
import {
  BiTheme,
  CompositeFilterGroup,
  DashboardDetail,
  DashboardWidget,
  DatasetInfo,
  WidgetDataResult,
  WidgetDrillDetailsResponse,
} from "@/types/bi";

export default function DashboardWorkspace({ dashboardId }: { dashboardId: string }) {
  const { user, locale, t, authStatus, themes, applyThemeTokens, showToast, dataRevision } = useBi();

  const [dash, setDash] = useState<DashboardDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [allDashboards, setAllDashboards] = useState<{ id: string; title: string; is_template?: boolean }[]>([]);
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [activePageId, setActivePageId] = useState<string>("");
  const [editMode, setEditMode] = useState(false);
  const [selectedWidgetId, setSelectedWidgetId] = useState<string | null>(null);
  const [isMobile, setIsMobile] = useState(false);
  const gridContainerRef = useRef<HTMLDivElement>(null);
  const [gridWidth, setGridWidth] = useState<number>(0);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(max-width: 767px)");
    const sync = () => setIsMobile(mq.matches);
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  // Widget Data Results (Progressive map)
  const [widgetData, setWidgetData] = useState<Record<string, WidgetDataResult>>({});
  const [loadingWidgets, setLoadingWidgets] = useState<Record<string, boolean>>({});
  const [lastBatchMs, setLastBatchMs] = useState<number | null>(null);

  // Filter, Cross-Filter & Drill States
  const [filterValues, setFilterValues] = useState<Record<string, any>>({});
  const [crossFilters, setCrossFilters] = useState<
    {
      field_name: string;
      operator: string;
      value: any;
      source_widget_id: string;
      source_widget_title?: string;
      scope?: "page" | "dashboard" | "widget";
      drill_level?: number;
      is_active?: boolean;
    }[]
  >([]);
  const [crossFilterLogic, setCrossFilterLogic] = useState<"AND" | "OR">("AND");
  const [compositeFilter, setCompositeFilter] = useState<CompositeFilterGroup | null>(null);
  const [drillStates, setDrillStates] = useState<
    Record<string, { field: string; value: any }[]>
  >({});
  const [bpmnProcessMap, setBpmnProcessMap] = useState<Record<string, string>>({});
  const [bpmnFieldOverridesMap, setBpmnFieldOverridesMap] = useState<Record<string, Record<string, string | null>>>({});
  const [widgetChartOverrides, setWidgetChartOverrides] = useState<Record<string, string | PersonalWidgetOverlay>>({});
  const [clickModes, setClickModes] = useState<Record<string, "drill" | "cross_filter">>({});

  // Undo / Redo Stack for Layout & Edits
  const [undoStack, setUndoStack] = useState<any[]>([]);
  const [redoStack, setRedoStack] = useState<any[]>([]);
  const [copiedWidget, setCopiedWidget] = useState<DashboardWidget | null>(null);

  // Layer 4: Ephemeral per-widget fullscreen & ephemeral View-Mode drag/resize (NO DB/localStorage persistence)
  const [fullscreenWidgetId, setFullscreenWidgetId] = useState<string | null>(null);
  const [viewTempLayouts, setViewTempLayouts] = useState<Record<string, { x: number; y: number; w: number; h: number }>>({});

  useEffect(() => {
    if (!fullscreenWidgetId) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setFullscreenWidgetId(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [fullscreenWidgetId]);

  // Side Drawers & Modals
  const [showAddWidget, setShowAddWidget] = useState(false);
  const [showAiDrawer, setShowAiDrawer] = useState(false);
  const [showVersions, setShowVersions] = useState(false);
  const [showComments, setShowComments] = useState(false);
  const [shareInfo, setShareInfo] = useState<string | null>(null);
  const [showEditKpisModal, setShowEditKpisModal] = useState(false);
  const [prevNonDrillPageId, setPrevNonDrillPageId] = useState<string>("");

  // KPI / Bullet / Gauge Interactive Drill-Down Modal State
  const [kpiDrillWidget, setKpiDrillWidget] = useState<DashboardWidget | null>(null);
  const [kpiDrillData, setKpiDrillData] = useState<WidgetDrillDetailsResponse | null>(null);
  const [kpiDrillLoading, setKpiDrillLoading] = useState(false);

  // Add Widget Form
  const [newWTitle, setNewWTitle] = useState("");
  const [newWChart, setNewWChart] = useState("bar");
  const [newWDs, setNewWDs] = useState("");
  const [newWX, setNewWX] = useState("");
  const [newWY, setNewWY] = useState("");
  const [newWAgg, setNewWAgg] = useState("SUM");
  const [newWBpmnAssignee, setNewWBpmnAssignee] = useState("");
  const [newWBpmnReqId, setNewWBpmnReqId] = useState("");
  const [newWBpmnStatus, setNewWBpmnStatus] = useState("");
  const [newWBpmnHeatmap, setNewWBpmnHeatmap] = useState(true);
  const [newWBpmnGraph, setNewWBpmnGraph] = useState<BpmnGraphModel | null>(null);
  const [newWBpmnXml, setNewWBpmnXml] = useState<string>("");

  useEffect(() => {
    if (newWChart === "bpmn") {
      const targetDs = datasets.find((d) => d.id === newWDs) || datasets[0];
      if (!targetDs) return;
      const cols = (targetDs.fields || []).map((f) => f.field_name);
      const inferred = inferBpmnFieldMapping(cols);
      if (inferred.step_field) setNewWX(inferred.step_field);
      if (inferred.wait_field) setNewWY(inferred.wait_field);
      if (inferred.assignee_field) setNewWBpmnAssignee(inferred.assignee_field);
      if (inferred.request_id_field) setNewWBpmnReqId(inferred.request_id_field);
      if (inferred.status_field) setNewWBpmnStatus(inferred.status_field);
      setNewWAgg("AVG");
    }
  }, [newWChart, newWDs, datasets]);

  // AI Drawer State
  const [aiTab, setAiTab] = useState<"builder" | "nlq">("builder");
  const [assistantEditWidgetId, setAssistantEditWidgetId] = useState<string | null>(null);
  const [assistantMode, setAssistantMode] = useState<"auto" | "create_dashboard" | "add_widget" | "edit">("auto");
  const [nlqQuestion, setNlqQuestion] = useState("");
  const [nlqResult, setNlqResult] = useState<any>(null);
  const [aiInsights, setAiInsights] = useState<any>(null);

  // Versions, Named Layouts & Comments State
  const [versionsList, setVersionsList] = useState<any[]>([]);
  const [namedLayouts, setNamedLayouts] = useState<any[]>([]);
  const [commentsList, setCommentsList] = useState<any[]>([]);
  const [newComment, setNewComment] = useState("");

  const workspaceDomRef = useRef<HTMLDivElement>(null);
  const [dashLoadTick, setDashLoadTick] = useState(0);
  const batchReqSeqRef = useRef(0);

  const loadDashboard = useCallback(async () => {
    setLoadError(null);
    try {
      const localCreated = getDemoCreatedDashboards().find((x) => x.id === dashboardId) || null;
      const canFetchDatasets = hasPermission(user, "dataset", "view");
      const [d, dsList, savedState, dashList, namedLayoutList] = await Promise.all([
        localCreated
          ? Promise.resolve(localCreated)
          : apiFetch<DashboardDetail>(`/dashboards/${dashboardId}`).catch((e) => {
              const fallback = getDemoCreatedDashboards().find((x) => x.id === dashboardId);
              if (fallback) return fallback;
              throw e;
            }),
        canFetchDatasets ? apiFetch<DatasetInfo[]>("/datasets").catch(() => []) : Promise.resolve([]),
        apiFetch<any>(`/dashboards/${dashboardId}/state`).catch(() => null),
        apiFetch<any[]>("/dashboards").catch(() => []),
        apiFetch<any[]>(`/dashboards/${dashboardId}/named-layouts`).catch(() => []),
      ]);
      setNamedLayouts(namedLayoutList || []);
      const mergedList = authStatus?.environment === "vercel-preview-demo" ? mergeDemoDashboardList(dashList || []) : (dashList || []);
      setAllDashboards(mergedList);
      const resolvedDash =
        typeof window !== "undefined" && authStatus?.environment === "vercel-preview-demo"
          ? applyDemoDashboardOverrides(d, themes)
          : d;
      setDash(resolvedDash);
      setDatasets(dsList);
      if (resolvedDash.theme) {
        applyThemeTokens(resolvedDash.theme.tokens, resolvedDash.theme.mode);
      }
      if (savedState?.active_page_id && d.pages.some((p) => p.id === savedState.active_page_id)) {
        setActivePageId(savedState.active_page_id);
      } else if ((!activePageId || !d.pages.some((p) => p.id === activePageId)) && d.pages.length > 0) {
        const firstMain = d.pages.find((p) => !p.is_drill_through) || d.pages[0];
        setActivePageId(firstMain.id);
      }
      if (savedState?.filter_state && Object.keys(filterValues).length === 0) {
        setFilterValues(savedState.filter_state);
      }
      if (savedState?.drill_state && Object.keys(drillStates).length === 0) {
        setDrillStates(savedState.drill_state);
      }
      if (savedState?.widget_overrides && Object.keys(widgetChartOverrides).length === 0) {
        setWidgetChartOverrides(savedState.widget_overrides);
      }
      if (dsList.length > 0 && !newWDs) setNewWDs(dsList[0].id);
      setDashLoadTick((t) => t + 1);
    } catch (err: any) {
      const msg = err?.message || (locale === "fa" ? "خطا در بارگذاری داشبورد" : "Failed to load dashboard");
      setLoadError(msg);
      showToast(msg);
    }
  }, [dashboardId, dataRevision]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get("ai") === "1") {
        setAiTab("builder");
        setShowAiDrawer(true);
      }
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || authStatus?.environment !== "vercel-preview-demo" || !dash || themes.length === 0) return;
    const storedThemeId = localStorage.getItem(`bi_demo_theme_${dash.id}`);
    if (!storedThemeId || storedThemeId === dash.theme_id) return;
    const overrideTh = themes.find((x) => x.id === storedThemeId);
    if (overrideTh) {
      applyThemeTokens(overrideTh.tokens, overrideTh.mode);
      setDash((prev) => (prev ? { ...prev, theme_id: overrideTh.id, theme: overrideTh } : prev));
    }
  }, [authStatus?.environment, dash?.id, themes]);

  // Build compiled active_filters array for API
  const compiledActiveFilters = useMemo(() => {
    if (!dash) return [];
    return dash.filters
      .map((f) => ({
        filter_id: f.id,
        field_name: f.field_name,
        operator: f.operator,
        value: filterValues[f.id],
        is_active: true,
      }))
      .filter((af) => af.value !== undefined && af.value !== "" && (!Array.isArray(af.value) || af.value.length > 0));
  }, [dash, filterValues]);

  const drillSyncedFilters = useMemo(() => {
    if (!dash) return [];
    const out: {
      field_name: string;
      operator: string;
      value: any;
      source_widget_id: string;
      source_widget_title: string;
      drill_level: number;
    }[] = [];
    for (const w of dash.widgets) {
      const stack = drillStates[w.id] || [];
      if (stack.length === 0) continue;
      const lvlRule = (w.drill_rule?.level_rules || []).find((r) => r.level === stack.length);
      const syncEnabled = lvlRule?.sync_filters !== undefined ? Boolean(lvlRule.sync_filters) : true;
      if (!syncEnabled) continue;
      stack.forEach((step, idx) => {
        if (step.field && step.value !== undefined && step.value !== null && step.value !== "") {
          out.push({
            field_name: step.field,
            operator: "eq",
            value: step.value,
            source_widget_id: w.id,
            source_widget_title: w.config?.label_overrides?.title || w.title,
            drill_level: idx + 1,
          });
        }
      });
    }
    return out;
  }, [dash, drillStates]);

  const activeCrossItems = useMemo(
    () =>
      [
        ...crossFilters.filter((cf) => cf.is_active !== false),
        ...drillSyncedFilters.map((df) => ({
          field_name: df.field_name,
          operator: df.operator,
          value: df.value,
          source_widget_id: df.source_widget_id,
          source_widget_title: df.source_widget_title,
          drill_level: df.drill_level,
          is_active: true,
        })),
      ],
    [crossFilters, drillSyncedFilters]
  );

  const effectiveCompositeFilter = useMemo<CompositeFilterGroup | null>(() => {
    const activeManualCross = crossFilters.filter((cf) => cf.is_active !== false);
    if (crossFilterLogic === "OR" && activeManualCross.length > 1) {
      const orGroup: CompositeFilterGroup = {
        kind: "group",
        id: "cross-or-group",
        logic: "OR",
        children: activeManualCross.map((cf, idx) => ({
          kind: "condition" as const,
          id: `cf-${idx}`,
          field_name: cf.field_name,
          operator: cf.operator || "eq",
          value: cf.value,
          is_active: true,
        })),
      };
      if (compositeFilter && Array.isArray(compositeFilter.children) && compositeFilter.children.length > 0) {
        return {
          kind: "group",
          id: "root-merged",
          logic: "AND",
          children: [compositeFilter, orGroup],
        };
      }
      return orGroup;
    }
    return compositeFilter;
  }, [compositeFilter, crossFilters, crossFilterLogic]);

  const effectiveCrossFilters = useMemo(() => {
    const activeManualCross = crossFilters.filter((cf) => cf.is_active !== false);
    const baseManual = crossFilterLogic === "OR" && activeManualCross.length > 1 ? [] : activeManualCross;
    return [
      ...baseManual,
      ...drillSyncedFilters.map((df) => ({
        field_name: df.field_name,
        operator: df.operator,
        value: df.value,
        source_widget_id: df.source_widget_id,
      })),
    ];
  }, [crossFilters, crossFilterLogic, drillSyncedFilters]);

  const dashRef = useRef(dash);
  dashRef.current = dash;
  const compiledActiveFiltersRef = useRef(compiledActiveFilters);
  compiledActiveFiltersRef.current = compiledActiveFilters;
  const crossFiltersRef = useRef(effectiveCrossFilters);
  crossFiltersRef.current = effectiveCrossFilters;
  const compositeFilterRef = useRef(effectiveCompositeFilter);
  compositeFilterRef.current = effectiveCompositeFilter;
  const drillStatesRef = useRef(drillStates);
  drillStatesRef.current = drillStates;
  const bpmnProcessMapRef = useRef(bpmnProcessMap);
  bpmnProcessMapRef.current = bpmnProcessMap;
  const bpmnFieldOverridesMapRef = useRef(bpmnFieldOverridesMap);
  bpmnFieldOverridesMapRef.current = bpmnFieldOverridesMap;

  const compiledFiltersKey = useMemo(() => JSON.stringify(compiledActiveFilters), [compiledActiveFilters]);
  const crossFiltersKey = useMemo(() => JSON.stringify(effectiveCrossFilters), [effectiveCrossFilters]);
  const compositeFilterKey = useMemo(() => JSON.stringify(effectiveCompositeFilter), [effectiveCompositeFilter]);
  const pageStructureSig = useMemo(() => {
    if (!dash || !activePageId) return "";
    return JSON.stringify(
      dash.widgets
        .filter((w) => w.page_id === activePageId)
        .map((w) => ({
          id: w.id,
          ds: w.dataset_id,
          ct: w.chart_type,
          qm: w.query?.query_mode,
          sql: w.query?.sql_text,
          xf: w.query?.visual_spec?.x_field,
          yf: w.query?.visual_spec?.y_field,
          sf: w.query?.visual_spec?.series_field,
          ag: w.query?.visual_spec?.aggregation,
        }))
    );
  }, [dash, activePageId]);

  // Execute all widgets on active page (progressive + cached)
  const executePageWidgets = useCallback(
    async (pageId: string, useCache: boolean = true) => {
      const curDash = dashRef.current;
      if (!curDash || !pageId) return;
      const reqSeq = ++batchReqSeqRef.current;
      const pageWidgets = curDash.widgets.filter((w) => w.page_id === pageId);
      const loadingMap: Record<string, boolean> = {};
      pageWidgets.forEach((w) => {
        loadingMap[w.id] = true;
      });
      setLoadingWidgets((prev) => ({ ...prev, ...loadingMap }));

      try {
        const curCompiled = compiledActiveFiltersRef.current;
        const curCross = crossFiltersRef.current;
        const curComposite = compositeFilterRef.current;
        const curDrills = drillStatesRef.current;
        const curProcMap = bpmnProcessMapRef.current;
        const curFieldOvMap = bpmnFieldOverridesMapRef.current;

        const cleanOverridesMap: Record<string, Record<string, string>> = {};
        for (const [wid, ov] of Object.entries(curFieldOvMap)) {
          const clean: Record<string, string> = {};
          for (const [k, v] of Object.entries(ov || {})) {
            if (v === "__NONE__" || v === null || v === "") clean[k] = "__NONE__";
            else if (v) clean[k] = v;
          }
          if (Object.keys(clean).length > 0) cleanOverridesMap[wid] = clean;
        }
        const res = await apiFetch<any>(`/dashboards/${curDash.id}/execute-batch`, {
          method: "POST",
          body: JSON.stringify({
            page_id: pageId,
            active_filters: curCompiled,
            cross_filters: curCross,
            composite_filter: curComposite,
            drill_states: curDrills,
            use_cache: useCache,
            bpmn_process_map: curProcMap,
            bpmn_field_overrides_map: cleanOverridesMap,
          }),
        }).catch(() => ({ widgets: {}, load_ms: 1 }));
        if (reqSeq !== batchReqSeqRef.current) return;
        const mergedWidgets: Record<string, any> = { ...(res.widgets || {}) };
        const missingCustom = pageWidgets.filter(
          (w) => !(w.id in mergedWidgets) && w.dataset_id && w.query?.visual_spec
        );
        if (missingCustom.length > 0) {
          const allFilters = [
            ...curCompiled,
            ...curCross.map((cf) => ({
              field_name: cf.field_name,
              operator: cf.operator,
              value: cf.value,
              is_active: true,
            })),
          ];
          await Promise.all(
            missingCustom.map(async (cw) => {
              try {
                const vr = await apiFetch<any>("/queries/execute-visual", {
                  method: "POST",
                  body: JSON.stringify({
                    dataset_id: cw.dataset_id,
                    visual_spec: cw.query.visual_spec,
                    filters: allFilters,
                  }),
                });
                mergedWidgets[cw.id] = {
                  ...vr,
                  effective_chart_type: cw.chart_type,
                };
              } catch {
                // ignore
              }
            })
          );
        }
        if (reqSeq !== batchReqSeqRef.current) return;
        setWidgetData((prev) => ({ ...prev, ...mergedWidgets }));
        setLastBatchMs(res.load_ms);
      } catch (err: any) {
        if (reqSeq === batchReqSeqRef.current) showToast(err.message);
      } finally {
        if (reqSeq === batchReqSeqRef.current) {
          const doneMap: Record<string, boolean> = {};
          pageWidgets.forEach((w) => {
            doneMap[w.id] = false;
          });
          setLoadingWidgets((prev) => ({ ...prev, ...doneMap }));
        }
      }
    },
    [showToast]
  );

  useEffect(() => {
    if (dash?.id && activePageId) {
      executePageWidgets(activePageId, true);
    }
  }, [dash?.id, dashLoadTick, activePageId, pageStructureSig, compiledFiltersKey, crossFiltersKey, compositeFilterKey, executePageWidgets]);

  // Execute single widget (used on drill down / manual widget refresh / BPMN process switch)
  const executeSingleWidget = async (
    w: DashboardWidget,
    nextDrillStack: { field: string; value: any }[],
    useCache = true,
    overrideProcessName?: string | null,
    overrideFields?: Record<string, string | null>
  ) => {
    const prevStack = drillStates[w.id] || [];
    const prevLen = prevStack.length;
    if (nextDrillStack.length !== prevLen) {
      setWidgetChartOverrides((prev) => {
        if (!(w.id in prev)) return prev;
        const copy = { ...prev };
        delete copy[w.id];
        return copy;
      });
      if (nextDrillStack.length < prevLen) {
        // Strict drill-up / root cleanup: clear any cross-filters created at deeper drill levels of this widget
        setCrossFilters((prev) =>
          prev.filter(
            (cf) =>
              cf.source_widget_id !== w.id ||
              (cf.drill_level !== undefined ? cf.drill_level <= nextDrillStack.length : nextDrillStack.length > 0)
          )
        );
      }
    }
    setLoadingWidgets((p) => ({ ...p, [w.id]: true }));
    try {
      const effectiveProc =
        overrideProcessName !== undefined ? overrideProcessName : bpmnProcessMap[w.id] ?? null;
      const rawFieldOv = overrideFields !== undefined ? overrideFields : bpmnFieldOverridesMap[w.id] || {};
      const cleanFieldOv: Record<string, string> = {};
      for (const [k, v] of Object.entries(rawFieldOv)) {
        if (v === "__NONE__" || v === null || v === "") cleanFieldOv[k] = "__NONE__";
        else if (v) cleanFieldOv[k] = v;
      }
      const res = await apiFetch<WidgetDataResult>(`/dashboards/widgets/${w.id}/data`, {
        method: "POST",
        body: JSON.stringify({
          active_filters: compiledActiveFilters,
          cross_filters: effectiveCrossFilters,
          composite_filter: effectiveCompositeFilter,
          drill_stack: nextDrillStack,
          use_cache: useCache,
          bpmn_process_name: effectiveProc,
          bpmn_field_overrides: Object.keys(cleanFieldOv).length > 0 ? cleanFieldOv : null,
        }),
      });
      setWidgetData((prev) => ({ ...prev, [w.id]: res }));
      if (JSON.stringify(prevStack) !== JSON.stringify(nextDrillStack)) {
        setDrillStates((prev) => ({ ...prev, [w.id]: nextDrillStack }));
      }
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setLoadingWidgets((p) => ({ ...p, [w.id]: false }));
    }
  };

  const handleBpmnProcessSelect = async (w: DashboardWidget, processName: string) => {
    setBpmnProcessMap((prev) => ({ ...prev, [w.id]: processName }));
    await executeSingleWidget(w, drillStates[w.id] || [], false, processName, undefined);
  };

  const handleBpmnFieldOverride = async (w: DashboardWidget, overrides: Record<string, string | null>) => {
    setBpmnFieldOverridesMap((prev) => ({ ...prev, [w.id]: overrides }));
    await executeSingleWidget(w, drillStates[w.id] || [], false, undefined, overrides);
  };

  const handleBpmnMappingSaved = async (w: DashboardWidget, savedCfg: Record<string, any>) => {
    setDash((prev) =>
      prev
        ? {
            ...prev,
            widgets: prev.widgets.map((item) =>
              item.id === w.id
                ? {
                    ...item,
                    query: {
                      ...item.query,
                      visual_spec: { ...(item.query.visual_spec || {}), bpmn_config: savedCfg },
                    },
                    config: {
                      ...item.config,
                      visualization: { ...(item.config.visualization || {}), bpmn_config: savedCfg },
                    },
                  }
                : item
            ),
          }
        : prev
    );
    setBpmnFieldOverridesMap((prev) => {
      const next = { ...prev };
      delete next[w.id];
      return next;
    });
    const updatedWidget: DashboardWidget = {
      ...w,
      query: { ...w.query, visual_spec: { ...(w.query.visual_spec || {}), bpmn_config: savedCfg } },
      config: { ...w.config, visualization: { ...(w.config.visualization || {}), bpmn_config: savedCfg } },
    };
    await executeSingleWidget(updatedWidget, drillStates[w.id] || [], false, undefined, {});
  };

  const getWidgetClickMode = (w: DashboardWidget): "drill" | "cross_filter" => {
    if (clickModes[w.id]) return clickModes[w.id];
    const hasDrill = (w.drill_rule?.hierarchy?.length || 0) > 0;
    if (!hasDrill) return "cross_filter";
    if (w.chart_type === "donut" && w.config.interactions?.cross_filter !== false) return "cross_filter";
    return "drill";
  };

  const loadKpiDrillDetails = async (w: DashboardWidget, breakdownDim?: string) => {
    setKpiDrillWidget(w);
    setKpiDrillLoading(true);
    try {
      const res = await apiFetch<WidgetDrillDetailsResponse>(`/dashboards/widgets/${w.id}/drill-details`, {
        method: "POST",
        body: JSON.stringify({
          active_filters: compiledActiveFilters,
          cross_filters: effectiveCrossFilters,
          composite_filter: compositeFilter,
          breakdown_dimension: breakdownDim || undefined,
          limit: 100,
        }),
      });
      setKpiDrillData(res);
    } catch (err: any) {
      showToast(err.message || "خطا در دریافت جزئیات KPI");
    } finally {
      setKpiDrillLoading(false);
    }
  };

  // Handle click on any chart point (KPI Drill Modal OR Chart Drill Down OR Cross-Filter!)
  const handleWidgetPointClick = async (w: DashboardWidget, field: string, value: any) => {
    if (field === "__kpi_drill__") {
      await loadKpiDrillDetails(w);
      return;
    }

    const hierarchy = w.drill_rule?.hierarchy || [];
    const currentStack = drillStates[w.id] || [];
    const mode = getWidgetClickMode(w);

    // 1. If in Drill mode and widget has deeper drill level and user can drill down -> Drill Down!
    if (mode === "drill" && hierarchy.length > 0 && currentStack.length < hierarchy.length && w.permissions.drill_down) {
      const currentDim = hierarchy[currentStack.length]?.field || field;
      const nextStack = [...currentStack, { field: currentDim, value }];
      await executeSingleWidget(w, nextStack);
      return;
    }

    // 2. Otherwise trigger Cross-Filtering if enabled (replace prior selection from same widget)!
    if (w.config.interactions?.cross_filter !== false) {
      setCrossFilters((prev) => {
        const sameExact = prev.some(
          (cf) => cf.source_widget_id === w.id && cf.field_name === field && String(cf.value) === String(value)
        );
        const withoutThisWidget = prev.filter((cf) => cf.source_widget_id !== w.id);
        if (sameExact) return withoutThisWidget;
        return [
          ...withoutThisWidget,
          {
            field_name: field,
            operator: "eq",
            value,
            source_widget_id: w.id,
            source_widget_title: w.config?.label_overrides?.title || w.title,
            scope: "page",
            drill_level: currentStack.length,
            is_active: true,
          },
        ];
      });
    }
  };

  const applyDrillToDashboardCrossFilter = (w: DashboardWidget) => {
    const stack = drillStates[w.id] || [];
    if (stack.length === 0) return;
    setCrossFilters((prev) => {
      const withoutThisWidget = prev.filter((cf) => cf.source_widget_id !== w.id);
      const nextEntries = stack.map((item, idx) => ({
        field_name: item.field,
        operator: "eq",
        value: item.value,
        source_widget_id: w.id,
        source_widget_title: w.config?.label_overrides?.title || w.title,
        scope: "dashboard" as const,
        drill_level: idx + 1,
        is_active: true,
      }));
      return [...withoutThisWidget, ...nextEntries];
    });
    showToast(`Applied ${stack.map((s) => `${s.field}=${s.value}`).join(" & ")} to all dashboard widgets`);
  };

  // Layout change handler with Undo stack + RTL mirroring & container-width awareness
  const currentPage = dash?.pages.find((p) => p.id === activePageId);
  const colsCount = currentPage?.layout_settings?.columns_count || 12;
  const isRtl = locale === "fa";

  const pageWidgets = useMemo(
    () => (dash?.widgets || []).filter((w) => w.page_id === activePageId),
    [dash, activePageId]
  );

  const userRoleSlugs = useMemo(
    () => (user?.effective_permissions?.roles || []) as string[],
    [user]
  );

  const visibilityMap = useMemo(() => {
    const out: Record<string, { visible: boolean; hideMode: "collapse" | "placeholder"; placeholderText?: string }> = {};
    const widgetAnalysisUnits: Record<string, string> = {};
    for (const pw of pageWidgets) {
      const u =
        widgetData[pw.id]?.table_data?.canonical_analysis_unit ||
        widgetData[pw.id]?.drill?.effective_analysis_unit ||
        pw.config?.table_settings?.analysis_unit ||
        pw.drill_rule?.root_analysis_unit;
      if (u) widgetAnalysisUnits[pw.id] = u;
    }
    for (const w of pageWidgets) {
      const serverHidden = widgetData[w.id]?.hidden;
      const clientRes = evaluateWidgetVisibility(w, {
        activeFilters: compiledActiveFilters,
        crossFilters: activeCrossItems,
        drillStates,
        userRoles: userRoleSlugs,
        selectedProcesses: bpmnProcessMap,
        widgetAnalysisUnits,
      });
      out[w.id] =
        typeof serverHidden === "boolean" && !serverHidden === clientRes.visible
          ? clientRes
          : clientRes;
    }
    return out;
  }, [pageWidgets, widgetData, compiledActiveFilters, activeCrossItems, drillStates, userRoleSlugs, bpmnProcessMap]);

  const visiblePageWidgets = useMemo(
    () =>
      pageWidgets.filter((w) => {
        if (editMode) return true;
        const vis = visibilityMap[w.id];
        return !vis || vis.visible || vis.hideMode === "placeholder";
      }),
    [pageWidgets, visibilityMap, editMode]
  );

  useEffect(() => {
    if (isMobile) return;
    const el = gridContainerRef.current;
    if (!el) return;
    const measure = () => {
      const measured = Math.floor(el.getBoundingClientRect().width);
      if (measured > 0) setGridWidth((prev) => (prev === measured ? prev : measured));
    };
    measure();
    const ro = new ResizeObserver((entries) => {
      const measured = Math.floor(entries[0]?.contentRect?.width || el.getBoundingClientRect().width);
      if (measured > 0) setGridWidth((prev) => (prev === measured ? prev : measured));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [Boolean(dash), activePageId, isMobile, showAiDrawer, Boolean(selectedWidgetId)]);

  const effectiveGridWidth =
    gridWidth > 0
      ? gridWidth
      : typeof window !== "undefined"
      ? Math.max(680, window.innerWidth - 320)
      : 1120;

  const activeBreakpoint =
    effectiveGridWidth > 960
      ? "lg"
      : effectiveGridWidth > 680
      ? "md"
      : effectiveGridWidth > 480
      ? "sm"
      : "xs";

  const gridLayouts = useMemo(() => {
    const getEffLayout = (w: DashboardWidget) =>
      !editMode && viewTempLayouts[w.id] ? viewTempLayouts[w.id] : w.layout;

    // Identify hidden collapsed rows so remaining widgets in a partially hidden row can reflow cleanly
    const collapsedByY = new Set<number>();
    if (!editMode) {
      for (const w of pageWidgets) {
        const vis = visibilityMap[w.id];
        if (vis && !vis.visible && vis.hideMode === "collapse") {
          collapsedByY.add(Number(getEffLayout(w)?.y || 0));
        }
      }
    }

    const sorted = [...visiblePageWidgets].sort((a, b) => {
      const la = getEffLayout(a);
      const lb = getEffLayout(b);
      return (Number(la?.y || 0) - Number(lb?.y || 0)) || (Number(la?.x || 0) - Number(lb?.x || 0));
    });

    // Proportional horizontal reflow map for rows with collapsed conditional widgets
    const reflowedRowCoords: Record<string, { x: number; w: number }> = {};
    if (!editMode && collapsedByY.size > 0) {
      for (const cy of Array.from(collapsedByY)) {
        const siblings = sorted.filter((sw) => Number(getEffLayout(sw)?.y || 0) === cy);
        if (siblings.length === 0) continue;
        const totalOrigW = siblings.reduce((acc, sw) => acc + Math.max(2, Number(getEffLayout(sw)?.w || 4)), 0);
        if (totalOrigW > 0 && totalOrigW < colsCount) {
          let cursorX = 0;
          siblings.forEach((sw, idx) => {
            const origW = Math.max(2, Number(getEffLayout(sw)?.w || 4));
            const newW =
              idx === siblings.length - 1
                ? Math.max(2, colsCount - cursorX)
                : Math.max(2, Math.floor((origW / totalOrigW) * colsCount));
            reflowedRowCoords[sw.id] = { x: cursorX, w: newW };
            cursorX += newW;
          });
        }
      }
    }

    const lg = sorted.map((w) => {
      const eff = getEffLayout(w);
      let rawW = Math.max(2, Math.min(Number(eff?.w || 4), colsCount));
      let rawX = Math.max(0, Math.min(Number(eff?.x || 0), Math.max(0, colsCount - rawW)));
      const rawY = Math.max(0, Number(eff?.y || 0));
      if (!editMode && reflowedRowCoords[w.id]) {
        rawW = reflowedRowCoords[w.id].w;
        rawX = reflowedRowCoords[w.id].x;
      }
      const hasFooter = Boolean(
        w.config?.advanced?.narrative_fa ||
          (w.config?.advanced?.analysis_type && w.description)
      );
      const minCardH = w.chart_type === "kpi" || w.chart_type === "gauge" ? (hasFooter ? 4 : 3) : 4;
      const rawH = Math.max(minCardH, Number(eff?.h || 4));
      const displayX = isRtl ? Math.max(0, colsCount - rawW - rawX) : rawX;
      return {
        i: w.id,
        x: displayX,
        y: rawY,
        w: rawW,
        h: rawH,
        minW: 2,
        minH: w.chart_type === "kpi" || w.chart_type === "gauge" ? 3 : 4,
      };
    });

    // Clean collision-free 6-col packing for narrow desktop / drawer-open split
    const sm: any[] = [];
    let smX = 0;
    let smY = 0;
    let smRowMaxH = 0;
    for (const item of lg) {
      const smW = item.w <= 4 ? 3 : 6;
      if (smX + smW > 6) {
        smY += smRowMaxH;
        smX = 0;
        smRowMaxH = 0;
      }
      const displaySmX = isRtl ? 6 - smW - smX : smX;
      sm.push({
        ...item,
        x: displaySmX,
        y: smY,
        w: smW,
        minW: Math.min(item.minW, smW),
      });
      smRowMaxH = Math.max(smRowMaxH, item.h);
      smX += smW;
      if (smX >= 6) {
        smY += smRowMaxH;
        smX = 0;
        smRowMaxH = 0;
      }
    }

    let xsY = 0;
    const xs = lg.map((item) => {
      const out = { ...item, x: 0, y: xsY, w: 4, minW: 2 };
      xsY += item.h;
      return out;
    });

    return { lg, md: lg, sm, xs };
  }, [pageWidgets, visiblePageWidgets, visibilityMap, colsCount, isRtl, editMode, viewTempLayouts]);

  const applyViewTempLayout = (currentLayout: any[]) => {
    if (!dash || editMode) return;
    if (activeBreakpoint !== "lg" && activeBreakpoint !== "md") return;
    const canonicalLayout = currentLayout.map((item) => {
      const canonicalX = isRtl ? Math.max(0, colsCount - item.w - item.x) : item.x;
      return { ...item, canonicalX };
    });
    const changed = canonicalLayout.some((item) => {
      const w = pageWidgets.find((pw) => pw.id === item.i);
      if (!w) return false;
      const cur = viewTempLayouts[w.id] || w.layout;
      return cur.x !== item.canonicalX || cur.y !== item.y || cur.w !== item.w || cur.h !== item.h;
    });
    if (!changed) return;
    setViewTempLayouts((prev) => {
      const next = { ...prev };
      for (const item of canonicalLayout) {
        next[item.i] = { x: item.canonicalX, y: item.y, w: item.w, h: item.h };
      }
      return next;
    });
  };

  const handleLayoutChange = (currentLayout: any[]) => {
    if (!dash || !editMode) return;
    // Never overwrite canonical 12/16/24-col coordinates when viewing a narrow sm/xs breakpoint
    if (activeBreakpoint !== "lg" && activeBreakpoint !== "md") return;
    const canonicalLayout = currentLayout.map((item) => {
      const canonicalX = isRtl ? Math.max(0, colsCount - item.w - item.x) : item.x;
      return { ...item, canonicalX };
    });

    const prevSnapshot = pageWidgets.map((w) => ({ i: w.id, ...w.layout }));
    const changed = canonicalLayout.some((item) => {
      const old = prevSnapshot.find((o) => o.i === item.i);
      return old && (old.x !== item.canonicalX || old.y !== item.y || old.w !== item.w || old.h !== item.h);
    });
    if (!changed) return;

    setUndoStack((s) => [...s.slice(-19), prevSnapshot]);
    setRedoStack([]);
    setDash((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        widgets: prev.widgets.map((w) => {
          const updated = canonicalLayout.find((l) => l.i === w.id);
          return updated
            ? { ...w, layout: { x: updated.canonicalX, y: updated.y, w: updated.w, h: updated.h } }
            : w;
        }),
      };
    });
  };

  const handleUndo = () => {
    if (undoStack.length === 0 || !dash) return;
    const prevCoords = undoStack[undoStack.length - 1];
    const currCoords = pageWidgets.map((w) => ({ i: w.id, ...w.layout }));
    setUndoStack((s) => s.slice(0, -1));
    setRedoStack((s) => [...s, currCoords]);
    setDash({
      ...dash,
      widgets: dash.widgets.map((w) => {
        const c = prevCoords.find((p: any) => p.i === w.id);
        return c ? { ...w, layout: { x: c.x, y: c.y, w: c.w, h: c.h } } : w;
      }),
    });
  };

  const handleRedo = () => {
    if (redoStack.length === 0 || !dash) return;
    const nextCoords = redoStack[redoStack.length - 1];
    const currCoords = pageWidgets.map((w) => ({ i: w.id, ...w.layout }));
    setRedoStack((s) => s.slice(0, -1));
    setUndoStack((s) => [...s, currCoords]);
    setDash({
      ...dash,
      widgets: dash.widgets.map((w) => {
        const c = nextCoords.find((p: any) => p.i === w.id);
        return c ? { ...w, layout: { x: c.x, y: c.y, w: c.w, h: c.h } } : w;
      }),
    });
  };

  const saveLayoutToServer = async () => {
    if (!dash || !activePageId) return;
    try {
      await apiFetch(`/dashboards/${dash.id}/layout`, {
        method: "PUT",
        body: JSON.stringify({
          page_id: activePageId,
          columns_count: currentPage?.layout_settings?.columns_count || 12,
          items: pageWidgets.map((w) => ({ i: w.id, ...w.layout })),
        }),
      });
      showToast("Layout saved");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const savePersonalState = async () => {
    if (!dash) return;
    try {
      await apiFetch(`/dashboards/${dash.id}/state`, {
        method: "PUT",
        body: JSON.stringify({
          active_page_id: activePageId,
          filter_state: filterValues,
          drill_state: drillStates,
          widget_overrides: widgetChartOverrides,
        }),
      });
      showToast("Personal dashboard state saved");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleThemeChange = async (themeId: string) => {
    if (!dash) return;
    const th = themes.find((x) => x.id === themeId);
    if (th) {
      applyThemeTokens(th.tokens, th.mode);
      setDash((prev) =>
        prev
          ? {
              ...prev,
              theme_id: th.id,
              theme: th,
            }
          : prev
      );
    }
    if (typeof window !== "undefined") {
      localStorage.setItem(`bi_demo_theme_${dash.id}`, themeId);
    }
    try {
      await apiFetch(`/dashboards/${dash.id}`, {
        method: "PUT",
        body: JSON.stringify({ theme_id: themeId }),
      });
      showToast(locale === "fa" ? `قالب به ${th?.name || "سفارشی"} تغییر کرد` : `Theme switched to ${th?.name || "custom"}`);
      if (authStatus?.environment !== "vercel-preview-demo") {
        loadDashboard();
      }
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAddWidgetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dash || !activePageId) return;
    const isBpmn = newWChart === "bpmn";
    const visualSpecPayload: Record<string, any> = {
      x_field: newWX || undefined,
      y_field: newWY || "*",
      aggregation: isBpmn ? "AVG" : newWAgg,
      ...(isBpmn
        ? {
            bpmn_config: {
              process_name: newWBpmnGraph?.processName || newWTitle || "فرآیند BPMN",
              step_field: newWX || "step_name",
              wait_field: newWY && newWY !== "*" ? newWY : "wait_hours",
              assignee_field: newWBpmnAssignee || undefined,
              request_id_field: newWBpmnReqId || undefined,
              status_field: newWBpmnStatus || undefined,
              heatmap_enabled: newWBpmnHeatmap,
              heatmap_metric: "avg_wait",
              ...(newWBpmnXml ? { bpmn_xml: newWBpmnXml } : {}),
              ...(newWBpmnGraph?.nodes?.length ? { nodes: newWBpmnGraph.nodes, edges: newWBpmnGraph.edges } : {}),
            },
          }
        : {}),
    };
    const wTitle = newWTitle || (isBpmn ? "نمودار گردش فرآیند و کشف گلوگاه (BPMN)" : "New BI Widget");
    const wLayout = {
      x: 0,
      y: 99,
      w: newWChart === "kpi" ? 4 : isBpmn ? 12 : 6,
      h: newWChart === "kpi" ? 3 : isBpmn ? 9 : 7,
    };
    try {
      const createdRes = await apiFetch<any>(`/dashboards/${dash.id}/widgets`, {
        method: "POST",
        body: JSON.stringify({
          page_id: activePageId,
          title: wTitle,
          chart_type: newWChart,
          dataset_id: newWDs || null,
          layout_x: wLayout.x,
          layout_y: wLayout.y,
          layout_w: wLayout.w,
          layout_h: wLayout.h,
          visual_spec: visualSpecPayload,
        }),
      });
      if (typeof window !== "undefined" && authStatus?.environment === "vercel-preview-demo") {
        const wid = createdRes?.id && !String(createdRes.id).startsWith("preview") ? createdRes.id : `w_custom_${Date.now()}`;
        addDemoCustomWidget(dash.id, {
          id: wid,
          dashboard_id: dash.id,
          page_id: activePageId,
          title: wTitle,
          description: isBpmn ? "BPMN Process & Bottleneck Map" : "",
          chart_type: newWChart,
          dataset_id: newWDs || null,
          layout: wLayout,
          config: {
            style: {},
            visualization: { show_legend: true, show_tooltip: true, heatmap_enabled: newWBpmnHeatmap },
            interactions: { cross_filter: true },
            advanced: {},
          },
          query: {
            query_mode: "visual",
            sql_text: null,
            visual_spec: visualSpecPayload,
            parameters: {},
          },
          drill_rule: { hierarchy: [], level_rules: [], drill_through_page_id: null },
          widget_filters: [],
          permissions: { view: true, edit: true, delete: true, drill_down: true },
        });
      }
      setShowAddWidget(false);
      setNewWTitle("");
      setNewWBpmnGraph(null);
      setNewWBpmnXml("");
      showToast(locale === "fa" ? "ویجت اضافه شد" : "Widget added");
      loadDashboard();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDuplicateOrPaste = async (w: DashboardWidget) => {
    try {
      await apiFetch(`/dashboards/widgets/${w.id}/duplicate`, { method: "POST" });
      showToast("Widget duplicated");
      loadDashboard();
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDeleteWidget = async (wId: string) => {
    try {
      await apiFetch(`/dashboards/widgets/${wId}`, { method: "DELETE" });
      if (selectedWidgetId === wId) setSelectedWidgetId(null);
      if (dash && typeof window !== "undefined" && authStatus?.environment === "vercel-preview-demo") {
        markDemoWidgetDeleted(dash.id, wId);
        setDash((prev) => (prev ? { ...prev, widgets: prev.widgets.filter((x) => x.id !== wId) } : prev));
      } else {
        loadDashboard();
      }
      showToast(locale === "fa" ? "ویجت حذف شد" : "Widget deleted");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAddPage = async () => {
    if (!dash) return;
    const title = prompt("New page title:");
    if (!title) return;
    try {
      const p = await apiFetch<{ id: string }>(`/dashboards/${dash.id}/pages`, {
        method: "POST",
        body: JSON.stringify({ title }),
      });
      await loadDashboard();
      setActivePageId(p.id);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleNlq = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetDsId = datasets[0]?.id;
    if (!targetDsId || !nlqQuestion.trim()) return;
    try {
      const res = await apiFetch("/ai/nlq", {
        method: "POST",
        body: JSON.stringify({ dataset_id: targetDsId, question: nlqQuestion }),
      });
      setNlqResult(res);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleRunAnomalyForecast = async (wId: string) => {
    const wd = widgetData[wId];
    if (!wd || !wd.rows?.length) return;
    const labelKey = wd.columns[0];
    const valKey = wd.columns.includes("value") ? "value" : wd.columns[wd.columns.length - 1];
    const labels = wd.rows.map((r) => String(r[labelKey]));
    const values = wd.rows.map((r) => Number(r[valKey] || 0));
    try {
      const res = await apiFetch("/ai/insights", {
        method: "POST",
        body: JSON.stringify({ labels, values, forecast_periods: 3 }),
      });
      setAiInsights({ widgetTitle: dash?.widgets.find((x) => x.id === wId)?.title, ...res });
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const openVersions = async () => {
    if (!dash) return;
    setShowVersions(true);
    const list = await apiFetch(`/dashboards/${dash.id}/versions`).catch(() => []);
    setVersionsList(list);
  };

  const saveVersionSnapshot = async () => {
    if (!dash) return;
    const label = prompt("Version label:", `Snapshot ${new Date().toLocaleTimeString()}`);
    if (!label) return;
    await apiFetch(`/dashboards/${dash.id}/versions`, { method: "POST", body: JSON.stringify({ label }) });
    openVersions();
    showToast("Dashboard version saved");
  };

  const openComments = async () => {
    if (!dash) return;
    setShowComments(true);
    const list = await apiFetch(`/dashboards/${dash.id}/comments`).catch(() => []);
    setCommentsList(list);
  };

  const submitComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dash || !newComment.trim()) return;
    await apiFetch(`/dashboards/${dash.id}/comments`, {
      method: "POST",
      body: JSON.stringify({ content: newComment }),
    });
    setNewComment("");
    openComments();
  };

  const handleShare = async () => {
    if (!dash) return;
    try {
      const res = await apiFetch<{ embed_token: string }>(`/dashboards/${dash.id}/share`, { method: "POST" });
      setShareInfo(`${window.location.origin}/public/${res.embed_token}`);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleExportPng = () => {
    const canvases = workspaceDomRef.current?.querySelectorAll("canvas");
    if (!canvases || canvases.length === 0) {
      showToast("No rendered chart canvas available; try PDF/Excel export.");
      return;
    }
    const url = (canvases[0] as HTMLCanvasElement).toDataURL("image/png");
    const a = document.createElement("a");
    a.href = url;
    a.download = `dashboard_chart_${dash?.id.slice(0, 6)}.png`;
    a.click();
  };

  if (loadError && !dash) {
    return (
      <div className="p-8 flex flex-col items-center justify-center gap-3 text-center">
        <div className="bi-card max-w-md w-full p-6 space-y-3 border border-red-500/30">
          <div className="text-sm font-bold text-red-500">
            {locale === "fa" ? "خطا در بارگذاری داشبورد" : "Dashboard Load Error"}
          </div>
          <p className="text-xs" style={{ color: "var(--bi-muted)" }}>{loadError}</p>
          <div className="flex items-center justify-center gap-2 pt-1">
            <button
              type="button"
              onClick={() => loadDashboard()}
              className="px-4 py-1.5 rounded-lg text-xs font-semibold text-white"
              style={{ background: "var(--bi-primary)" }}
            >
              {locale === "fa" ? "تلاش مجدد" : "Retry"}
            </button>
            <Link
              href="/dashboards"
              className="px-4 py-1.5 rounded-lg border text-xs font-semibold"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {locale === "fa" ? "بازگشت به فهرست" : "Back to Dashboards"}
            </Link>
          </div>
        </div>
      </div>
    );
  }

  if (!dash) {
    return <div className="p-8 text-sm opacity-70">{locale === "fa" ? "در حال بارگذاری داشبورد..." : "Loading Dashboard Workspace..."}</div>;
  }

  const selectedWidget = dash.widgets.find((w) => w.id === selectedWidgetId) || null;
  const addDs = datasets.find((d) => d.id === newWDs) || datasets[0];

  const sortedMobileWidgets = [...visiblePageWidgets].sort(
    (a, b) => (a.layout.y - b.layout.y) || (a.layout.x - b.layout.x)
  );

  const renderWidgetCard = (w: DashboardWidget, mobileStack = false, isFullscreenModal = false) => {
    const wd = widgetData[w.id];
    const isSelected = selectedWidgetId === w.id;
    const autoType = wd?.effective_chart_type || w.chart_type;
    const personalOverlay = normalizePersonalOverlay(widgetChartOverrides[w.id]);
    const effType = personalOverlay.chart_type || autoType;
    const hasPersonalOverlay = Boolean(
      personalOverlay.chart_type ||
        (personalOverlay.abbreviate_mode && personalOverlay.abbreviate_mode !== "inherit") ||
        (personalOverlay.sort_order && personalOverlay.sort_order !== "default") ||
        (personalOverlay.top_n && personalOverlay.top_n > 0)
    );
    const updatePersonalWidgetOverlay = (patch: Partial<PersonalWidgetOverlay>) => {
      setWidgetChartOverrides((prev) => {
        const cur = normalizePersonalOverlay(prev[w.id]);
        const merged: PersonalWidgetOverlay = { ...cur, ...patch };
        if (merged.chart_type === autoType) delete merged.chart_type;
        if (!merged.abbreviate_mode || merged.abbreviate_mode === "inherit") delete merged.abbreviate_mode;
        if (!merged.sort_order || merged.sort_order === "default") delete merged.sort_order;
        if (!merged.top_n) delete merged.top_n;
        const nextMap = { ...prev };
        if (Object.keys(merged).length === 0) {
          delete nextMap[w.id];
        } else {
          nextMap[w.id] = merged;
        }
        apiFetch(`/dashboards/${dash.id}/state`, {
          method: "PUT",
          body: JSON.stringify({
            active_page_id: activePageId,
            filter_state: filterValues,
            drill_state: drillStates,
            widget_overrides: nextMap,
          }),
        }).catch(() => {});
        return nextMap;
      });
    };
    const drillCrumbs = wd?.drill?.breadcrumbs || [];
    const hasDrill = (w.drill_rule?.hierarchy?.length || 0) > 0;
    const isDrilled = drillCrumbs.length > 1;
    const clickMode = getWidgetClickMode(w);
    const isCrossSource = crossFilters.some((cf) => cf.source_widget_id === w.id);
    const canCrossFilter =
      w.config.interactions?.cross_filter !== false &&
      w.chart_type !== "kpi" &&
      w.chart_type !== "gauge" &&
      w.chart_type !== "table";
    const canConvertChart = w.chart_type !== "kpi" && w.chart_type !== "gauge";
    const convertOptions = Array.from(
      new Set([
        effType,
        autoType,
        w.chart_type,
        "bar",
        "horizontal_bar",
        "line",
        "area",
        "pie",
        "donut",
        "stacked_bar",
        "combo",
        "waterfall",
        "funnel",
        "treemap",
        "radar",
        "bpmn",
        "table",
      ])
    );
    const customStyle = w.config.style || {};
    const isCompactMetric = !isFullscreenModal && (w.chart_type === "kpi" || effType === "gauge");
    const mobileCardClass = isFullscreenModal
      ? "w-full h-full"
      : mobileStack
      ? isCompactMetric
        ? "col-span-1 h-36"
        : effType === "bpmn"
        ? "col-span-2 h-[440px]"
        : effType === "table" || effType === "pivot_table"
        ? "col-span-2 h-[350px]"
        : "col-span-2 h-[310px]"
      : "";

    return (
      <div
        key={isFullscreenModal ? `fs-${w.id}` : w.id}
        dir={isRtl ? "rtl" : "ltr"}
        onClick={() => editMode && !isFullscreenModal && setSelectedWidgetId(w.id)}
        className={`bi-card flex flex-col overflow-hidden transition-shadow ${mobileCardClass} ${
          isSelected ? "ring-2 ring-blue-500" : isCrossSource ? "ring-2 ring-emerald-500/70" : ""
        }`}
        style={{
          background: customStyle.background_color || "var(--bi-card)",
          color: customStyle.text_color || "var(--bi-text)",
          borderRadius: customStyle.border_radius ? `${customStyle.border_radius}px` : "var(--bi-radius)",
        }}
      >
        {/* Widget Header */}
        <div
          className={`px-3 py-1.5 border-b flex flex-wrap items-center justify-between gap-1.5 ${
            !mobileStack && !isFullscreenModal ? "widget-drag-handle cursor-grab active:cursor-grabbing" : ""
          }`}
          style={{ borderColor: "var(--bi-border)" }}
        >
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 min-w-0">
              <span
                className="text-xs font-bold leading-snug truncate"
                title={w.config?.label_overrides?.title || w.title}
              >
                {w.config?.label_overrides?.title || w.title}
              </span>
              {editMode && visibilityMap[w.id] && !visibilityMap[w.id].visible && (
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-600 dark:text-amber-300 font-semibold shrink-0">
                  {locale === "fa" ? "شرطی: در این نما مخفی" : "Conditional: Hidden"}
                </span>
              )}
              {hasDrill && canCrossFilter ? (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    const nextMode = clickMode === "drill" ? "cross_filter" : "drill";
                    setClickModes((prev) => ({ ...prev, [w.id]: nextMode }));
                    showToast(
                      nextMode === "drill"
                        ? `${w.title}: ${locale === "fa" ? "کلیک برای دریل‌داون" : "Click points to Drill-Down"}`
                        : `${w.title}: ${locale === "fa" ? "کلیک برای فیلتر کل داشبورد" : "Click points to Cross-Filter whole dashboard"}`
                    );
                  }}
                  className={`text-[9px] px-1.5 py-0.5 rounded font-semibold shrink-0 transition ${
                    clickMode === "drill"
                      ? "bg-blue-500/15 text-blue-500 hover:bg-blue-500/25"
                      : isCrossSource
                      ? "bg-emerald-500 text-white"
                      : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/25"
                  }`}
                  title={locale === "fa" ? "برای تغییر حالت دریل‌داون / فیلتر کل داشبورد کلیک کنید" : "Click badge to toggle between Drill-Down and Dashboard Cross-Filter"}
                >
                  {clickMode === "drill"
                    ? "Drill-Down ⇄"
                    : isCrossSource
                    ? locale === "fa" ? "در حال فیلتر ⇄" : "Filtering Dashboard ⇄"
                    : "Cross-Filter ⇄"}
                </button>
              ) : hasDrill ? (
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-500 font-semibold shrink-0">
                  Drill-Down
                </span>
              ) : canCrossFilter ? (
                <span
                  className={`text-[9px] px-1.5 py-0.5 rounded font-semibold shrink-0 ${
                    isCrossSource
                      ? "bg-emerald-500 text-white"
                      : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                  }`}
                >
                  {isCrossSource ? (locale === "fa" ? "در حال فیلتر" : "Filtering Dashboard") : "Cross-Filter"}
                </span>
              ) : null}
              {isDrilled && (
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-500 font-semibold shrink-0">
                  {w.chart_type} → {effType}
                </span>
              )}
            </div>
            {isDrilled && (
              <div className="flex items-center gap-1 text-[10px] mt-0.5 flex-wrap">
                {drillCrumbs.map((bc, idx) => (
                  <React.Fragment key={bc.level}>
                    {idx > 0 && <span>/</span>}
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        const nextStack = (drillStates[w.id] || []).slice(0, bc.level);
                        executeSingleWidget(w, nextStack);
                      }}
                      className="hover:underline text-blue-500 font-semibold"
                    >
                      {bc.label}
                    </button>
                  </React.Fragment>
                ))}
              </div>
            )}
          </div>

          <div className="flex items-center gap-1 shrink-0 flex-wrap">
            {wd?.cache_hit && (
              <span className="text-[9px] px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-500 font-semibold">
                CACHE
              </span>
            )}
            {isDrilled && (
              <>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    applyDrillToDashboardCrossFilter(w);
                  }}
                  className={`text-[10px] px-1.5 py-1 sm:py-0.5 rounded border font-semibold flex items-center gap-1 transition ${
                    isCrossSource
                      ? "bg-emerald-500 text-white border-emerald-500"
                      : "border-emerald-500/40 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/10"
                  }`}
                  title={locale === "fa" ? "اعمال این دریل‌داون روی کل داشبورد" : "Filter entire dashboard by this drill level"}
                >
                  <Filter className="w-2.5 h-2.5" />
                  <span>{locale === "fa" ? "فیلتر داشبورد" : "Filter All"}</span>
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    const nextStack = (drillStates[w.id] || []).slice(0, -1);
                    executeSingleWidget(w, nextStack);
                  }}
                  className="p-1.5 sm:p-1 rounded hover:bg-blue-500/10 text-blue-500"
                  title={t("drillUp")}
                >
                  <ArrowUp className="w-3.5 h-3.5" />
                </button>
              </>
            )}
            {canConvertChart && (
              <select
                aria-label={`Convert ${w.title} chart type`}
                value={effType}
                onClick={(e) => e.stopPropagation()}
                onChange={(e) => {
                  e.stopPropagation();
                  const nextChart = e.target.value;
                  if (editMode && dash.permissions.edit) {
                    setWidgetChartOverrides((prev) => ({
                      ...prev,
                      [w.id]: { ...normalizePersonalOverlay(prev[w.id]), chart_type: nextChart },
                    }));
                    apiFetch(`/dashboards/widgets/${w.id}/switch-chart`, {
                      method: "POST",
                      body: JSON.stringify({ target_chart_type: nextChart }),
                    }).catch((err: any) => {
                      showToast(err?.message || (locale === "fa" ? "تغییر موقت است و در سرور ذخیره نشد" : "Temporary switch failed to persist"));
                    });
                    showToast(locale === "fa" ? `ویجت به ${nextChart} تغییر و ذخیره شد` : `Widget saved as ${nextChart}`);
                  } else {
                    updatePersonalWidgetOverlay({ chart_type: nextChart });
                    showToast(locale === "fa" ? `نمایش شخصی به ${nextChart} تغییر یافت` : `Personal view switched to ${nextChart}`);
                  }
                }}
                className={`text-[10px] px-1.5 py-1 sm:py-0.5 rounded border font-semibold cursor-pointer max-w-[125px] ${
                  isDrilled ? "border-violet-500/60 text-violet-500" : ""
                }`}
                style={{
                  background: "var(--bi-surface)",
                  color: isDrilled ? undefined : "var(--bi-text)",
                  borderColor: isDrilled ? undefined : "var(--bi-border)",
                }}
                title={
                  editMode && dash.permissions.edit
                    ? (locale === "fa" ? "تغییر نوع نمودار (ذخیره برای همه)" : "Change chart type (shared)")
                    : (locale === "fa" ? "تغییر شخصی نوع نمودار (بدون تغییر داشبورد)" : "Personal chart view (non-destructive)")
                }
              >
                {convertOptions.map((ct) => {
                  const meta = CHART_REGISTRY.find((c) => c.id === ct);
                  return (
                    <option key={ct} value={ct} style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}>
                      {meta ? (locale === "fa" ? meta.labelFa : meta.label) : ct}
                    </option>
                  );
                })}
              </select>
            )}
            {/* Non-destructive personal compact number & Top-N / sort controls */}
            {!editMode && effType !== "bpmn" && (
              <>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    const order: Array<"inherit" | "abbreviate" | "exact"> = ["inherit", "abbreviate", "exact"];
                    const cur = personalOverlay.abbreviate_mode || "inherit";
                    const nextMode = order[(order.indexOf(cur) + 1) % order.length];
                    updatePersonalWidgetOverlay({ abbreviate_mode: nextMode });
                  }}
                  className={`text-[10px] px-1.5 py-0.5 rounded border font-mono font-semibold ${
                    personalOverlay.abbreviate_mode && personalOverlay.abbreviate_mode !== "inherit"
                      ? "border-blue-500/50 bg-blue-500/10 text-blue-500"
                      : ""
                  }`}
                  style={{ borderColor: personalOverlay.abbreviate_mode && personalOverlay.abbreviate_mode !== "inherit" ? undefined : "var(--bi-border)" }}
                  title={locale === "fa" ? "تغییر شخصی فرمت اعداد (K/M/B ↔ دقیق)" : "Personal K/M/B vs Exact toggle"}
                >
                  {personalOverlay.abbreviate_mode === "abbreviate"
                    ? "K/M"
                    : personalOverlay.abbreviate_mode === "exact"
                    ? "1,234"
                    : "Auto"}
                </button>
                {w.chart_type !== "kpi" && w.chart_type !== "gauge" && (
                  <select
                    aria-label={`Sort or Top-N ${w.title}`}
                    value={`${personalOverlay.sort_order || "default"}:${personalOverlay.top_n || 0}`}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) => {
                      e.stopPropagation();
                      const [sOrd, topS] = e.target.value.split(":");
                      updatePersonalWidgetOverlay({
                        sort_order: sOrd as "default" | "desc" | "asc",
                        top_n: Number(topS) || null,
                      });
                    }}
                    className="text-[10px] px-1 py-0.5 rounded border cursor-pointer max-w-[85px]"
                    style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
                    title={locale === "fa" ? "مرتب‌سازی / Top-N شخصی" : "Personal Sort / Top-N"}
                  >
                    <option value="default:0">{locale === "fa" ? "ترتیب پیش‌فرض" : "Default"}</option>
                    <option value="desc:0">{locale === "fa" ? "مرتب نزولی" : "Sort Desc"}</option>
                    <option value="asc:0">{locale === "fa" ? "مرتب صعودی" : "Sort Asc"}</option>
                    <option value="desc:5">{locale === "fa" ? "برتر ۵" : "Top 5"}</option>
                    <option value="desc:10">{locale === "fa" ? "برتر ۱۰" : "Top 10"}</option>
                  </select>
                )}
              </>
            )}
            {hasPersonalOverlay && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  updatePersonalWidgetOverlay({
                    chart_type: autoType,
                    abbreviate_mode: "inherit",
                    sort_order: "default",
                    top_n: null,
                  });
                  showToast(locale === "fa" ? "نمایش ویجت به حالت پیش‌فرض بازنشانی شد" : "Widget reset to default");
                }}
                className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-300 font-semibold"
                title={locale === "fa" ? "بازنشانی تغییرات شخصی این ویجت" : "Reset personal widget overrides"}
              >
                {locale === "fa" ? "بازنشانی" : "Reset"}
              </button>
            )}
            {w.drill_rule?.drill_through_page_id &&
              dash.pages.some((p) => p.id === w.drill_rule?.drill_through_page_id) && (
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  if (!currentPage?.is_drill_through) {
                    setPrevNonDrillPageId(activePageId);
                  }
                  setActivePageId(w.drill_rule.drill_through_page_id!);
                }}
                className="text-[10px] px-1.5 py-1 sm:py-0.5 rounded border hover:bg-blue-500/10"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {locale === "fa" ? "جزئیات" : "Details →"}
              </button>
            )}
            {dash.permissions.edit && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setAssistantEditWidgetId(w.id);
                  setAssistantMode("edit");
                  setAiTab("builder");
                  setShowAiDrawer(true);
                }}
                className="p-1.5 sm:p-1 rounded text-violet-500 hover:bg-violet-500/10"
                title={locale === "fa" ? "ویرایش این نمودار با دستیار فارسی" : "Edit with Persian AI Assistant"}
              >
                <Wand2 className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              onClick={(e) => {
                e.stopPropagation();
                executeSingleWidget(w, drillStates[w.id] || [], false);
              }}
              className="p-1.5 sm:p-1 rounded hover:opacity-70"
              title="Refresh widget"
            >
              <RefreshCw className={`w-3 h-3 ${loadingWidgets[w.id] ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setFullscreenWidgetId(isFullscreenModal ? null : w.id);
              }}
              className="p-1.5 sm:p-1 rounded hover:bg-blue-500/10 text-blue-500"
              title={
                isFullscreenModal
                  ? locale === "fa" ? "خروج از تمام‌صفحه (Esc)" : "Exit Fullscreen (Esc)"
                  : locale === "fa" ? "نمایش تمام‌صفحه این ویجت" : "Fullscreen Widget"
              }
            >
              {isFullscreenModal ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            </button>

            {editMode && !isFullscreenModal && (
              <>
                <button
                  onClick={(e) => { e.stopPropagation(); setSelectedWidgetId(w.id); }}
                  className="p-1.5 sm:p-1 rounded hover:opacity-70"
                  title="Properties"
                >
                  <Settings2 className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={(e) => { e.stopPropagation(); setCopiedWidget(w); showToast("Widget copied"); }}
                  className="p-1.5 sm:p-1 rounded hover:opacity-70"
                  title={t("copy")}
                >
                  <Copy className="w-3 h-3" />
                </button>
                <button
                  onClick={(e) => { e.stopPropagation(); handleDeleteWidget(w.id); }}
                  className="p-1.5 sm:p-1 rounded text-red-500 hover:bg-red-500/10"
                  title="Delete"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </>
            )}
          </div>
        </div>

        {/* Widget Body */}
        <div className={`flex-1 min-h-0 ${isCompactMetric ? "px-2.5 py-2" : "p-2.5 sm:p-3"}`}>
          <ErrorBoundary
            compact
            locale={locale}
            title={w.title}
            onRetry={() => executeSingleWidget(w, drillStates[w.id] || [], false)}
          >
            {!editMode && visibilityMap[w.id] && !visibilityMap[w.id].visible && visibilityMap[w.id].hideMode === "placeholder" ? (
              <div className="h-full flex items-center justify-center text-xs opacity-70 text-center px-4">
                {visibilityMap[w.id].placeholderText ||
                  (locale === "fa"
                    ? "این ویجت مطابق قوانین نمایش شرطی در وضعیت فعلی غیرفعال است."
                    : "This widget is conditionally hidden for the current filter/drill state.")}
              </div>
            ) : wd?.error ? (
              <div className="h-full flex flex-col items-center justify-center gap-2 text-xs text-red-500 text-center p-2">
                <span>{wd.error}</span>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    executeSingleWidget(w, drillStates[w.id] || [], false);
                  }}
                  className="px-2.5 py-1 rounded border text-[11px] font-semibold"
                  style={{ borderColor: "var(--bi-border)", color: "var(--bi-text)" }}
                >
                  {locale === "fa" ? "تلاش مجدد" : "Retry"}
                </button>
              </div>
            ) : (
              (() => {
                const curDepth = (drillStates[w.id] || []).length;
                const lvlRule = (w.drill_rule?.level_rules || []).find((r) => r.level === curDepth);
                const mergedTableSettings = lvlRule?.table_settings
                  ? { ...(w.config.table_settings || {}), ...lvlRule.table_settings }
                  : w.config.table_settings;
                return (
                  <WidgetRenderer
                    chartType={effType}
                    columns={wd?.columns || []}
                    rows={wd?.rows || []}
                    styleConfig={customStyle}
                    vizConfig={w.config.visualization}
                    visualSpec={w.query.visual_spec}
                    dashboardSettings={dash.settings}
                    tableSettings={mergedTableSettings}
                    labelOverrides={w.config.label_overrides}
                    initialTableData={wd?.table_data}
                    compositeFilter={effectiveCompositeFilter}
                    drillStack={drillStates[w.id] || []}
                    personalOverride={personalOverlay}
                    onPointClick={(field, val) => handleWidgetPointClick(w, field, val)}
                    widgetId={w.id}
                    datasetId={w.dataset_id || undefined}
                    datasetFields={datasets.find((d) => d.id === w.dataset_id)?.fields}
                    activeFilters={compiledActiveFilters}
                    crossFilters={effectiveCrossFilters}
                    bpmnAnalytics={wd?.bpmn_analytics}
                    onProcessSelect={(proc) => handleBpmnProcessSelect(w, proc)}
                    onFieldMappingOverride={(ov) => handleBpmnFieldOverride(w, ov)}
                    onBpmnMappingSaved={(savedCfg) => handleBpmnMappingSaved(w, savedCfg)}
                  />
                );
              })()
            )}
          </ErrorBoundary>
        </div>

        {/* Descriptive Narrative & Source Provenance Footer */}
        {(w.config?.advanced?.narrative_fa || (w.config?.advanced?.analysis_type && w.description)) && (
          <div
            className="px-3 py-1.5 border-t text-[10px] leading-relaxed flex flex-wrap items-start justify-between gap-1.5"
            style={{
              borderColor: "var(--bi-border)",
              background: "color-mix(in srgb, var(--bi-surface) 75%, transparent)",
            }}
          >
            <div className="flex items-start gap-1.5 flex-1 min-w-0">
              <FileText className="w-3 h-3 text-emerald-500 shrink-0 mt-0.5" />
              <span className="line-clamp-2" title={w.config?.advanced?.narrative_fa || w.description}>
                {w.config?.advanced?.narrative_fa || w.description}
              </span>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              {typeof w.config?.advanced?.confidence === "number" && (
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold">
                  {Math.round(w.config.advanced.confidence * 100)}%
                </span>
              )}
              {Array.isArray(w.config?.advanced?.limitations) && w.config.advanced.limitations.length > 0 && (
                <span
                  className="text-[9px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-400 font-semibold cursor-help"
                  title={w.config.advanced.limitations.join(" | ")}
                >
                  محدودیت
                </span>
              )}
              {Array.isArray(w.config?.advanced?.sources_used) && w.config.advanced.sources_used.length > 0 && (
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-500 font-semibold">
                  {w.config.advanced.sources_used.join(" + ")}
                </span>
              )}
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div ref={workspaceDomRef} className="space-y-4">
      {/* Top Toolbar */}
      <div className="bi-card p-2.5 sm:p-3 flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 sm:gap-3">
        <div className="flex items-start sm:items-center gap-2.5 sm:gap-3 min-w-0">
          <Link href="/dashboards" className="p-2 sm:p-1.5 rounded-lg border hover:opacity-80 shrink-0" style={{ borderColor: "var(--bi-border)" }}>
            <ArrowLeft className={`w-4 h-4 ${locale === "fa" ? "rotate-180" : ""}`} />
          </Link>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-sm sm:text-base font-bold truncate">{dash.title}</h1>
              {lastBatchMs !== null && (
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 font-semibold shrink-0">
                  {lastBatchMs} ms
                </span>
              )}
            </div>
            <p className="text-[11px] sm:text-xs line-clamp-1 sm:truncate max-w-md" style={{ color: "var(--bi-muted)" }}>{dash.description}</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {/* Quick Switch Between Dashboards / Templates */}
          {allDashboards.length > 1 && (
            <select
              aria-label={locale === "fa" ? "انتخاب داشبورد" : "Switch Dashboard"}
              value={dash.id}
              onChange={(e) => {
                if (e.target.value && e.target.value !== dash.id) {
                  window.location.href = `/dashboards/${e.target.value}`;
                }
              }}
              className="px-2 py-1.5 rounded-lg border text-xs font-medium max-w-[165px] sm:max-w-[200px]"
              style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
              title={locale === "fa" ? "تغییر داشبورد / نمونه" : "Switch Dashboard / Template"}
            >
              {allDashboards.map((dItem) => (
                <option key={dItem.id} value={dItem.id} style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}>
                  {dItem.title}
                </option>
              ))}
            </select>
          )}

          {/* Edit / View Mode Toggle */}
          {dash.permissions.edit && (
            <button
              onClick={() => { setEditMode((m) => !m); if (editMode) setSelectedWidgetId(null); }}
              className="px-2.5 sm:px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition text-white"
              style={{ background: editMode ? "#10b981" : "var(--bi-primary)" }}
            >
              {editMode ? <><Eye className="w-3.5 h-3.5" /> {t("viewMode")}</> : <><Edit3 className="w-3.5 h-3.5" /> {t("editMode")}</>}
            </button>
          )}

          {editMode && (
            <>
              {dash.permissions.add_widget && (
                <>
                  <button
                    onClick={() => setShowAddWidget(true)}
                    className="px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <Plus className="w-3.5 h-3.5" /> {t("addWidget")}
                  </button>
                  <button
                    onClick={() => {
                      setAiTab("builder");
                      setShowAiDrawer(true);
                    }}
                    className="px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1 text-violet-500 border-violet-500/40 hover:bg-violet-500/10"
                  >
                    <Sparkles className="w-3.5 h-3.5" /> {locale === "fa" ? "ساخت ویجت با متن" : "Text KPI"}
                  </button>
                </>
              )}
              <button onClick={handleUndo} disabled={undoStack.length === 0} className="p-1.5 rounded-lg border disabled:opacity-30" style={{ borderColor: "var(--bi-border)" }} title={t("undo")}>
                <Undo2 className="w-3.5 h-3.5" />
              </button>
              <button onClick={handleRedo} disabled={redoStack.length === 0} className="p-1.5 rounded-lg border disabled:opacity-30" style={{ borderColor: "var(--bi-border)" }} title={t("redo")}>
                <Redo2 className="w-3.5 h-3.5" />
              </button>
              {copiedWidget && (
                <button onClick={() => handleDuplicateOrPaste(copiedWidget)} className="px-2 py-1.5 rounded-lg border text-xs flex items-center gap-1" style={{ borderColor: "var(--bi-border)" }}>
                  <Clipboard className="w-3.5 h-3.5" /> {t("paste")}
                </button>
              )}
              <button onClick={saveLayoutToServer} className="px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1" style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}>
                <Save className="w-3.5 h-3.5" /> {t("saveLayout")}
              </button>
              <button
                type="button"
                onClick={async () => {
                  const nm = prompt(locale === "fa" ? "نام چیدمان جدید:" : "Named layout title:");
                  if (!nm?.trim()) return;
                  try {
                    await saveLayoutToServer();
                    await apiFetch(`/dashboards/${dash.id}/named-layouts`, {
                      method: "POST",
                      body: JSON.stringify({ name: nm.trim() }),
                    });
                    const updated = await apiFetch<any[]>(`/dashboards/${dash.id}/named-layouts`).catch(() => []);
                    setNamedLayouts(updated);
                    showToast(locale === "fa" ? `چیدمان «${nm}» ذخیره شد` : "Named layout saved");
                  } catch (err: any) {
                    showToast(err.message);
                  }
                }}
                className="px-2 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1"
                style={{ borderColor: "var(--bi-border)" }}
                title={locale === "fa" ? "ذخیره با نام برای جابه‌جایی سریع بین چیدمان‌ها" : "Save named layout preset"}
              >
                <Plus className="w-3 h-3" /> {locale === "fa" ? "چیدمان جدید" : "Named Layout"}
              </button>
              {namedLayouts.length > 0 && (
                <select
                  aria-label={locale === "fa" ? "اعمال چیدمان ذخیره‌شده" : "Apply Named Layout"}
                  defaultValue=""
                  onChange={async (e) => {
                    const lid = e.target.value;
                    if (!lid) return;
                    try {
                      await apiFetch(`/dashboards/${dash.id}/named-layouts/${lid}/apply`, { method: "POST" });
                      showToast(locale === "fa" ? "چیدمان اعمال شد" : "Layout applied");
                      await loadDashboard();
                    } catch (err: any) {
                      showToast(err.message);
                    } finally {
                      e.target.value = "";
                    }
                  }}
                  className="px-2 py-1.5 rounded-lg border text-xs max-w-[140px]"
                  style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
                >
                  <option value="">{locale === "fa" ? "چیدمان‌ها..." : "Layouts..."}</option>
                  {namedLayouts.map((nl) => (
                    <option key={nl.id} value={nl.id}>
                      {nl.name}
                    </option>
                  ))}
                </select>
              )}
              <select
                value={currentPage?.layout_settings?.columns_count || 12}
                onChange={(e) => {
                  const colsVal = Number(e.target.value);
                  setDash((prev) =>
                    prev
                      ? {
                          ...prev,
                          pages: prev.pages.map((p) =>
                            p.id === activePageId
                              ? { ...p, layout_settings: { ...p.layout_settings, columns_count: colsVal } }
                              : p
                          ),
                        }
                      : prev
                  );
                }}
                className="px-2 py-1.5 rounded-lg border text-xs"
                style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
                title="Grid Columns"
              >
                <option value={12}>12 Cols</option>
                <option value={16}>16 Cols</option>
                <option value={24}>24 Cols</option>
              </select>
            </>
          )}

          {/* Theme / Visual Template Selector */}
          {dash.permissions.change_theme && themes.length > 0 && (
            <select
              aria-label={locale === "fa" ? "انتخاب تم و قالب ظاهری" : "Dashboard Theme / Template"}
              value={dash.theme_id || ""}
              onChange={(e) => handleThemeChange(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg border text-xs font-medium"
              style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
              title={locale === "fa" ? "تغییر تم / قالب داشبورد" : "Dashboard Theme / Template"}
            >
              {themes.map((th) => (
                <option key={th.id} value={th.id} style={{ background: "var(--bi-surface)", color: "var(--bi-text)" }}>
                  {locale === "fa" ? `قالب: ${th.name}` : th.name}
                </option>
              ))}
            </select>
          )}

          {/* Dashboard-wide Number Display Scope (User -> Dashboard -> Widget) */}
          {dash.permissions.edit && (
            <select
              aria-label={locale === "fa" ? "حالت نمایش اعداد داشبورد" : "Dashboard Number Format"}
              value={String(dash.settings?.number_display_mode || "inherit")}
              onChange={async (e) => {
                const mode = e.target.value as "inherit" | "exact" | "abbreviate";
                const nextSettings = { ...(dash.settings || {}), number_display_mode: mode };
                setDash((prev) => (prev ? { ...prev, settings: nextSettings } : prev));
                try {
                  await apiFetch(`/dashboards/${dash.id}`, {
                    method: "PUT",
                    body: JSON.stringify({ settings_json: nextSettings }),
                  });
                  showToast(
                    locale === "fa"
                      ? mode === "exact"
                        ? "اعداد داشبورد روی حالت دقیق تنظیم شدند."
                        : mode === "abbreviate"
                        ? "اعداد داشبورد روی حالت خلاصه (K/M) تنظیم شدند."
                        : "اعداد داشبورد تابع تنظیمات کاربر است."
                      : `Dashboard numbers set to ${mode}`
                  );
                } catch (err: any) {
                  showToast(err?.message || "Failed to update dashboard number setting");
                }
              }}
              className="px-2 py-1.5 rounded-lg border text-xs font-medium"
              style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
              title={locale === "fa" ? "فرمت نمایش اعداد در کل داشبورد" : "Dashboard-level number display mode"}
            >
              <option value="inherit">{locale === "fa" ? "اعداد: ارث‌بری از کاربر" : "Numbers: Inherit User"}</option>
              <option value="exact">{locale === "fa" ? "اعداد: دقیق کامل" : "Numbers: Exact"}</option>
              <option value="abbreviate">{locale === "fa" ? "اعداد: خلاصه (K/M)" : "Numbers: K/M"}</option>
            </select>
          )}

          {!editMode && Object.keys(viewTempLayouts).length > 0 && (
            <button
              type="button"
              onClick={() => {
                setViewTempLayouts({});
                showToast(locale === "fa" ? "چیدمان موقت به حالت پیش‌فرض بازگردانده شد" : "Temporary layout reset");
              }}
              className="px-2.5 py-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-300 text-xs font-semibold flex items-center gap-1"
              title={locale === "fa" ? "تغییر اندازه/جایگاه در حالت نمایش موقتی است و با رفرش صفحه پاک می‌شود" : "Temporary view-mode layout resets on refresh"}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {locale === "fa" ? "بازنشانی چیدمان موقت" : "Reset View Layout"}
            </button>
          )}
          <button onClick={() => executePageWidgets(activePageId, false)} className="p-1.5 rounded-lg border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }} title="Live Refresh">
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          <button onClick={savePersonalState} className="p-1.5 rounded-lg border hover:opacity-80" style={{ borderColor: "var(--bi-border)" }} title={t("saveState")}>
            <BookmarkCheck className="w-3.5 h-3.5" />
          </button>
          {dash.permissions.edit && (
            <>
              <button
                type="button"
                onClick={() => setShowEditKpisModal(true)}
                className="px-2.5 py-1.5 rounded-lg border border-violet-500/40 text-violet-600 dark:text-violet-300 text-xs font-semibold flex items-center gap-1 hover:bg-violet-500/10"
                title={locale === "fa" ? "انتخاب و ویرایش شاخص‌های کلیدی این داشبورد" : "Edit & Re-confirm Dashboard KPIs"}
              >
                <Sparkles className="w-3.5 h-3.5" />
                {locale === "fa" ? "ویرایش KPIها" : "Edit KPIs"}
              </button>

              <button
                onClick={() => {
                  setAssistantEditWidgetId(null);
                  setAssistantMode("auto");
                  setAiTab("builder");
                  setShowAiDrawer((s) => !s);
                }}
                className="px-2.5 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1 text-violet-500"
                style={{ borderColor: "var(--bi-border)" }}
              >
                <Wand2 className="w-3.5 h-3.5" /> {locale === "fa" ? "دستیار فارسی ساخت و ویرایش" : "Persian AI Assistant"}
              </button>
              <button onClick={openVersions} className="p-1.5 rounded-lg border" style={{ borderColor: "var(--bi-border)" }} title={t("versions")}>
                <History className="w-3.5 h-3.5" />
              </button>
            </>
          )}
          <button onClick={openComments} className="p-1.5 rounded-lg border" style={{ borderColor: "var(--bi-border)" }} title={t("comments")}>
            <MessageSquare className="w-3.5 h-3.5" />
          </button>
          {hasPermission(user, "dashboard", "share", dash.id) && (
            <button onClick={handleShare} className="p-1.5 rounded-lg border" style={{ borderColor: "var(--bi-border)" }} title={t("share")}>
              <Share2 className="w-3.5 h-3.5" />
            </button>
          )}

          {dash.permissions.export && (
            <div className="flex items-center border rounded-lg overflow-hidden text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
              {(["pdf", "xlsx", "csv"] as const).map((fmt, fIdx) => (
                <button
                  key={fmt}
                  onClick={() =>
                    apiDownload(`/exports/dashboards/${dash.id}/${fmt}`, `${dash.title}.${fmt}`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({
                        page_id: activePageId,
                        active_filters: compiledActiveFilters,
                        cross_filters: effectiveCrossFilters,
                        composite_filter: compositeFilter,
                        drill_states: drillStates,
                      }),
                    })
                  }
                  className={`px-2 py-1.5 hover:bg-blue-500/10 font-semibold ${fIdx > 0 ? "border-s" : ""}`}
                  style={fIdx > 0 ? { borderColor: "var(--bi-border)" } : undefined}
                >
                  {fmt.toUpperCase()}
                </button>
              ))}
              <button onClick={handleExportPng} className="px-2 py-1.5 border-s hover:bg-blue-500/10 font-semibold" style={{ borderColor: "var(--bi-border)" }}>PNG</button>
            </div>
          )}
        </div>
      </div>

      {/* Share link banner */}
      {shareInfo && (
        <div className="bi-card p-3 flex items-center justify-between text-xs border-emerald-500">
          <span><b>Public Embed Link:</b> <a href={shareInfo} target="_blank" className="underline text-blue-500">{shareInfo}</a></span>
          <button onClick={() => setShareInfo(null)}><X className="w-4 h-4" /></button>
        </div>
      )}

      {/* Multi-Page Tabs (hide drill-through pages unless actively opened) */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {dash.pages
          .filter((p) => !p.is_drill_through || p.id === activePageId)
          .map((p) => (
            <button
              key={p.id}
              onClick={() => {
                if (!p.is_drill_through) setPrevNonDrillPageId(p.id);
                setActivePageId(p.id);
              }}
              className="px-3.5 py-1.5 rounded-lg text-xs font-semibold border transition whitespace-nowrap flex items-center gap-1.5"
              style={{
                background: p.id === activePageId ? "var(--bi-primary)" : "var(--bi-card)",
                color: p.id === activePageId ? "#fff" : "var(--bi-text)",
                borderColor: "var(--bi-border)",
              }}
            >
              <Layers className="w-3.5 h-3.5" />
              {p.title}
              {p.is_drill_through && <span className="text-[10px] opacity-85">(جزئیات)</span>}
            </button>
          ))}
        {editMode && (
          <button
            onClick={handleAddPage}
            className="px-2.5 py-1.5 rounded-lg border border-dashed text-xs font-semibold flex items-center gap-1"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Plus className="w-3.5 h-3.5" /> Page
          </button>
        )}
      </div>

      {/* Back Banner when viewing a hidden Drill-Through page */}
      {currentPage?.is_drill_through && (
        <div
          className="px-3.5 py-2 rounded-xl border text-xs flex items-center justify-between gap-2 bg-blue-500/10 border-blue-500/30"
        >
          <span className="font-semibold text-blue-600 dark:text-blue-300">
            {locale === "fa"
              ? `در حال مشاهده صفحه جزئیات (${currentPage.title})`
              : `Viewing Drill-Through Details Page (${currentPage.title})`}
          </span>
          <button
            type="button"
            onClick={() => {
              const targetBack =
                (prevNonDrillPageId && dash.pages.some((p) => p.id === prevNonDrillPageId) && prevNonDrillPageId) ||
                dash.pages.find((p) => !p.is_drill_through)?.id ||
                dash.pages[0]?.id;
              if (targetBack) setActivePageId(targetBack);
            }}
            className="px-3 py-1 rounded-lg bg-blue-600 text-white font-semibold hover:bg-blue-700"
          >
            {locale === "fa" ? "بازگشت به صفحه داشبورد" : "Back to Dashboard"}
          </button>
        </div>
      )}

      {/* Interactive Analytics Guide Strip */}
      {pageWidgets.some((w) => (w.drill_rule?.hierarchy?.length || 0) > 0 || w.config.interactions?.cross_filter !== false) && (
        <div
          className="px-3.5 py-2 rounded-xl border text-[11px] flex flex-wrap items-center justify-between gap-2"
          style={{
            background: "color-mix(in srgb, var(--bi-primary) 6%, var(--bi-card))",
            borderColor: "color-mix(in srgb, var(--bi-primary) 24%, var(--bi-border))",
          }}
        >
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            {locale === "fa" ? (
              <>
                <span>
                  <strong className="text-blue-500">۱. دریل‌داون:</strong> روی میله‌های نمودار دارای نشانگر{" "}
                  <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-500 font-semibold">Drill-Down</span> کلیک کنید (مثلاً سال ← فصل ← ماه ← روز).
                </span>
                <span>
                  <strong className="text-emerald-500">۲. فیلتر کل داشبورد:</strong> روی هر بخش از نمودارهای{" "}
                  <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 font-semibold">Cross-Filter</span> کلیک کنید تا تمام ویجت‌ها فیلتر شوند.
                </span>
                <span>
                  <strong className="text-violet-500">۳. تبدیل ویجت بعد دریل‌داون:</strong> علاوه بر تبدیل خودکار نمودار در هر سطح، از منوی بالای ویجت آن را به هر ویجت دیگری تبدیل کنید.
                </span>
              </>
            ) : (
              <>
                <span>
                  <strong className="text-blue-500">1. Drill-Down:</strong> Click bars on{" "}
                  <span className="px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-500 font-semibold">Drill-Down</span> widgets (e.g., Year → Quarter → Month → Day).
                </span>
                <span>
                  <strong className="text-emerald-500">2. Dashboard Cross-Filter:</strong> Click any slice/bar on{" "}
                  <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 font-semibold">Cross-Filter</span> widgets to filter the entire dashboard.
                </span>
                <span>
                  <strong className="text-violet-500">3. Post-Drill Conversion:</strong> Widgets auto-convert per drill level and can be switched anytime via the header chart selector.
                </span>
              </>
            )}
          </div>
          {(crossFilters.length > 0 || Object.values(drillStates).some((s) => s.length > 0) || Object.keys(widgetChartOverrides).length > 0) && (
            <button
              onClick={() => {
                setFilterValues({});
                setCrossFilters([]);
                setDrillStates({});
                setWidgetChartOverrides({});
              }}
              className="px-2.5 py-1 rounded-lg bg-red-500/10 text-red-500 font-semibold hover:bg-red-500/20 shrink-0"
            >
              {locale === "fa" ? "بازنشانی تعاملات" : "Reset Interactions"}
            </button>
          )}
        </div>
      )}

      {/* Global & Dashboard Filter Bar */}
      <GlobalFilterBar
        dashboardId={dash.id}
        pageId={activePageId}
        filters={dash.filters}
        datasets={datasets}
        filterValues={filterValues}
        onChangeValue={(fid, val) => setFilterValues((prev) => ({ ...prev, [fid]: val }))}
        onResetAll={() => {
          setFilterValues({});
          setCrossFilters([]);
          setCrossFilterLogic("AND");
          setCompositeFilter(null);
          setDrillStates({});
          setWidgetChartOverrides({});
          setDashLoadTick((t) => t + 1);
        }}
        crossFilters={crossFilters}
        onClearCrossFilter={(idx) =>
          setCrossFilters((prev) => (idx === undefined ? [] : prev.filter((_, i) => i !== idx)))
        }
        onToggleCrossFilter={(idx) =>
          setCrossFilters((prev) =>
            prev.map((cf, i) => (i === idx ? { ...cf, is_active: cf.is_active === false } : cf))
          )
        }
        crossFilterLogic={crossFilterLogic}
        onChangeCrossFilterLogic={setCrossFilterLogic}
        compositeFilter={compositeFilter}
        onChangeCompositeFilter={setCompositeFilter}
        drillSyncedFilters={drillSyncedFilters}
        onClearDrillSyncedFilter={(wid) => {
          if (wid) {
            setDrillStates((prev) => {
              const next = { ...prev };
              delete next[wid];
              return next;
            });
          }
        }}
        editMode={editMode}
        onFilterAdded={loadDashboard}
      />

      {/* Main Split: Grid Canvas + Right Properties Panel */}
      <div className="flex flex-col lg:flex-row gap-4 items-start">
        <div className="flex-1 min-w-0 w-full">
          {isMobile ? (
            <div className="grid grid-cols-2 gap-3">
              {sortedMobileWidgets.map((w) => renderWidgetCard(w, true))}
            </div>
          ) : (
            <div ref={gridContainerRef} dir="ltr" className="w-full min-w-0">
              <Responsive
                key={activePageId}
                className="layout"
                width={effectiveGridWidth}
                layouts={gridLayouts}
                breakpoints={{ lg: 960, md: 680, sm: 480, xs: 0 }}
                cols={{
                  lg: colsCount,
                  md: colsCount,
                  sm: 6,
                  xs: 4,
                }}
                rowHeight={currentPage?.layout_settings?.row_height || 42}
                margin={[currentPage?.layout_settings?.gap_px || 16, currentPage?.layout_settings?.gap_px || 16]}
                isDraggable={!isMobile && !fullscreenWidgetId}
                isResizable={!isMobile && !fullscreenWidgetId}
                draggableHandle=".widget-drag-handle"
                draggableCancel="button, input, select, textarea, a, .no-drag"
                onDragStop={(layout) => {
                  if (!editMode) applyViewTempLayout(layout);
                }}
                onResizeStop={(layout) => {
                  if (!editMode) applyViewTempLayout(layout);
                }}
                onLayoutChange={(layout) => handleLayoutChange(layout)}
              >
                {visiblePageWidgets.map((w) => renderWidgetCard(w, false))}
              </Responsive>
            </div>
          )}
        </div>

        {/* Right Properties Panel (Edit Mode + Selected Widget) */}
        {editMode && selectedWidget && (
          <div className="fixed inset-0 z-50 bg-black/50 p-3 flex items-end sm:items-center justify-center lg:static lg:inset-auto lg:bg-transparent lg:p-0 lg:block shrink-0">
            <div className="w-full max-w-md max-h-[88vh] overflow-y-auto lg:max-h-none lg:w-auto">
              <PropertiesPanel
                key={selectedWidget.id}
                widget={selectedWidget}
                datasets={datasets}
                pages={dash.pages}
                allWidgets={pageWidgets.map((pw) => ({ id: pw.id, title: pw.title, chart_type: pw.chart_type }))}
                bpmnAnalytics={widgetData[selectedWidget.id]?.bpmn_analytics}
                onClose={() => setSelectedWidgetId(null)}
                onUpdated={loadDashboard}
                onChartSwitched={(wid, chartType) =>
                  setWidgetChartOverrides((prev) => ({ ...prev, [wid]: chartType }))
                }
              />
            </div>
          </div>
        )}

        {/* AI Assistant Drawer */}
        {showAiDrawer && dash.permissions.edit && (
          <div className="fixed inset-0 z-50 bg-black/50 p-3 flex items-end sm:items-center justify-center lg:static lg:inset-auto lg:bg-transparent lg:p-0 lg:block shrink-0">
            <div className="w-full max-w-md lg:w-96 shrink-0 bi-card p-4 space-y-3 max-h-[88vh] lg:h-[calc(100vh-140px)] overflow-y-auto lg:sticky lg:top-4">
              <div className="flex items-center justify-between border-b pb-2" style={{ borderColor: "var(--bi-border)" }}>
                <div className="flex items-center gap-2 font-bold text-sm">
                  <Sparkles className="w-4 h-4 text-violet-500" />
                  {locale === "fa" ? "دستیار هوشمند ساخت و ویرایش" : "AI Dashboard & Widget Copilot"}
                </div>
                <button onClick={() => setShowAiDrawer(false)} aria-label="Close AI Copilot">
                  <X className="w-4 h-4" />
                </button>
              </div>

              {/* Tabs */}
              <div className="grid grid-cols-2 gap-1 p-1 rounded-lg border text-[11px] font-semibold" style={{ borderColor: "var(--bi-border)" }}>
                <button
                  type="button"
                  onClick={() => setAiTab("builder")}
                  className="py-1.5 px-2 rounded-md transition"
                  style={{
                    background: aiTab === "builder" ? "var(--bi-primary)" : "transparent",
                    color: aiTab === "builder" ? "#fff" : "var(--bi-muted)",
                  }}
                >
                  {locale === "fa" ? "ساخت ویجت / KPI متنی" : "Text-to-Widget & KPI"}
                </button>
                <button
                  type="button"
                  onClick={() => setAiTab("nlq")}
                  className="py-1.5 px-2 rounded-md transition"
                  style={{
                    background: aiTab === "nlq" ? "var(--bi-primary)" : "transparent",
                    color: aiTab === "nlq" ? "#fff" : "var(--bi-muted)",
                  }}
                >
                  {locale === "fa" ? "پرسش تحلیلی و پیش‌بینی" : "NLQ & Insights"}
                </button>
              </div>

              {aiTab === "builder" ? (
                <PersianAssistantPanel
                  compact
                  dashboardId={dash.id}
                  pageId={activePageId}
                  initialWidgetId={assistantEditWidgetId}
                  initialMode={assistantMode}
                  currentWidgets={dash.widgets}
                  onApplied={async (res) => {
                    await loadDashboard();
                    if (res?.status === "widget_updated" && res.widget && res.preview_data) {
                      setWidgetData((prev) => ({
                        ...prev,
                        [res.widget.id]: {
                          ...res.preview_data,
                          effective_chart_type: res.widget.chart_type,
                        },
                      }));
                    }
                  }}
                />
              ) : (
                <>
                  <form onSubmit={handleNlq} className="space-y-2">
                    <label className="block text-xs font-semibold">Natural Language Query (EN / فارسی)</label>
                    <input
                      value={nlqQuestion}
                      onChange={(e) => setNlqQuestion(e.target.value)}
                      placeholder="e.g., total revenue by region / مجموع فروش بر اساس منطقه"
                      className="w-full px-3 py-2 rounded-lg border text-xs bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                    <button type="submit" className="w-full py-2 rounded-lg text-xs font-bold text-white bg-violet-600">
                      Ask AI Data Engine
                    </button>
                  </form>

                  {nlqResult && (
                    <div className="space-y-2 pt-2 border-t text-xs" style={{ borderColor: "var(--bi-border)" }}>
                      <div className="font-mono text-[10px] p-2 rounded bg-slate-900/80 text-emerald-400 overflow-x-auto">
                        {nlqResult.generated_sql}
                      </div>
                      <div className="h-48">
                        <WidgetRenderer
                          chartType={nlqResult.recommended_chart_type}
                          columns={nlqResult.result.columns}
                          rows={nlqResult.result.rows}
                        />
                      </div>
                    </div>
                  )}

                  <div className="pt-2 border-t space-y-2 text-xs" style={{ borderColor: "var(--bi-border)" }}>
                    <div className="font-semibold">Statistical Anomaly Detection & Forecast</div>
                    <div className="space-y-1">
                      {pageWidgets.filter((w) => w.chart_type !== "kpi").slice(0, 4).map((w) => (
                        <button
                          key={w.id}
                          onClick={() => handleRunAnomalyForecast(w.id)}
                          className="w-full text-start px-2.5 py-1.5 rounded border hover:bg-violet-500/10 truncate"
                          style={{ borderColor: "var(--bi-border)" }}
                        >
                          Analyze: {w.title}
                        </button>
                      ))}
                    </div>
                    {aiInsights && (
                      <div className="p-2.5 rounded border space-y-1.5 text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                        <div className="font-bold">{aiInsights.widgetTitle}</div>
                        <div>Trend: <b>{aiInsights.trend_direction}</b> (slope {aiInsights.trend_slope})</div>
                        <div>Mean: {aiInsights.mean} · StdDev: {aiInsights.std_dev}</div>
                        <div>Anomalies detected: <b>{aiInsights.anomalies?.length || 0}</b></div>
                        {aiInsights.forecast?.length > 0 && (
                          <div>
                            Forecast: {aiInsights.forecast.map((f: any) => `${f.label}: ${f.value}`).join(" | ")}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Add Widget Modal */}
      {showAddWidget && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <form onSubmit={handleAddWidgetSubmit} className="bi-card w-full max-w-lg p-6 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold">Add New Widget</h3>
              <button type="button" onClick={() => setShowAddWidget(false)}><X className="w-4 h-4" /></button>
            </div>
            <div>
              <label className="block font-semibold mb-1">Title</label>
              <input value={newWTitle} onChange={(e) => setNewWTitle(e.target.value)} placeholder="Revenue by Product" className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} required />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold mb-1">{locale === "fa" ? "نوع نمودار" : "Chart Type (31 Supported)"}</label>
                <select value={newWChart} onChange={(e) => setNewWChart(e.target.value)} className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  {CHART_REGISTRY.map((c) => <option key={c.id} value={c.id}>{locale === "fa" ? `${c.labelFa} (${c.label})` : c.label}</option>)}
                </select>
              </div>
              <div>
                <label className="block font-semibold mb-1">{locale === "fa" ? "منبع داده" : "Dataset"}</label>
                <select value={newWDs} onChange={(e) => setNewWDs(e.target.value)} className="w-full px-3 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  {datasets.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
              </div>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block font-semibold mb-1">
                  {newWChart === "bpmn" ? (locale === "fa" ? "ستون گام فرآیند" : "BPMN Step Field") : "X Dimension"}
                </label>
                <select value={newWX} onChange={(e) => setNewWX(e.target.value)} className="w-full px-2 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="">None</option>
                  {(addDs?.fields || []).map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                </select>
              </div>
              <div>
                <label className="block font-semibold mb-1">
                  {newWChart === "bpmn" ? (locale === "fa" ? "ستون زمان انتظار" : "Wait Time Field") : "Y Measure"}
                </label>
                <select value={newWY} onChange={(e) => setNewWY(e.target.value)} className="w-full px-2 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="*">* (Count)</option>
                  {(addDs?.fields || []).map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                </select>
              </div>
              <div>
                <label className="block font-semibold mb-1">Aggregation</label>
                <select value={newWAgg} onChange={(e) => setNewWAgg(e.target.value)} className="w-full px-2 py-2 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  {["SUM", "AVG", "COUNT", "COUNT_DISTINCT", "MIN", "MAX", "MEDIAN"].map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </div>
            </div>
            {newWChart === "bpmn" && (
              <div className="p-3 rounded-lg border space-y-2.5 bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                <div className="font-bold text-[11px] flex items-center justify-between">
                  <span>{locale === "fa" ? "تنظیمات مدل BPMN، کارتابل و نقشه حرارتی" : "BPMN Model, Cartable & Heatmap Config"}</span>
                  <label className="flex items-center gap-1.5 font-semibold cursor-pointer">
                    <input type="checkbox" checked={newWBpmnHeatmap} onChange={(e) => setNewWBpmnHeatmap(e.target.checked)} />
                    <span>{locale === "fa" ? "نقشه حرارتی" : "Wait Heatmap"}</span>
                  </label>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{locale === "fa" ? "ستون فرد کارتابل" : "Assignee Field"}</label>
                    <select value={newWBpmnAssignee} onChange={(e) => setNewWBpmnAssignee(e.target.value)} className="w-full px-2 py-1.5 rounded border bg-transparent text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="">Auto</option>
                      {(addDs?.fields || []).map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{locale === "fa" ? "ستون کد درخواست" : "Request ID"}</label>
                    <select value={newWBpmnReqId} onChange={(e) => setNewWBpmnReqId(e.target.value)} className="w-full px-2 py-1.5 rounded border bg-transparent text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="">Auto</option>
                      {(addDs?.fields || []).map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] font-semibold mb-0.5">{locale === "fa" ? "ستون وضعیت" : "Status Field"}</label>
                    <select value={newWBpmnStatus} onChange={(e) => setNewWBpmnStatus(e.target.value)} className="w-full px-2 py-1.5 rounded border bg-transparent text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                      <option value="">Auto</option>
                      {(addDs?.fields || []).map((f) => <option key={f.field_name} value={f.field_name}>{f.display_name || f.field_name}</option>)}
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block text-[10px] font-semibold mb-1">
                    {locale === "fa" ? "آپلود فایل استاندارد BPMN (.bpmn / .xml) — اختیاری (در غیر این صورت خودکار از گام‌های داده ساخته می‌شود)" : "Upload BPMN 2.0 XML (.bpmn / .xml) — optional (auto-generated from data if omitted)"}
                  </label>
                  <input
                    type="file"
                    accept=".bpmn,.xml"
                    onChange={async (ev) => {
                      const f = ev.target.files?.[0];
                      if (!f) return;
                      const xml = await f.text();
                      const parsed = parseBpmnXml(xml);
                      setNewWBpmnXml(xml);
                      setNewWBpmnGraph(parsed);
                      if (!newWTitle) setNewWTitle(parsed.processName);
                    }}
                    className="text-[11px]"
                  />
                  {newWBpmnGraph && (
                    <div className="mt-1 text-[10px] text-emerald-500 font-semibold">
                      ✅ {newWBpmnGraph.processName}: {newWBpmnGraph.nodes.length} nodes, {newWBpmnGraph.edges.length} flows
                    </div>
                  )}
                </div>
              </div>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowAddWidget(false)} className="px-4 py-2 rounded-lg border" style={{ borderColor: "var(--bi-border)" }}>Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg text-white font-semibold" style={{ background: "var(--bi-primary)" }}>Create Widget</button>
            </div>
          </form>
        </div>
      )}

      {/* Versions Modal */}
      {showVersions && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bi-card w-full max-w-md p-5 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold">Dashboard Versions</h3>
              <button onClick={() => setShowVersions(false)}><X className="w-4 h-4" /></button>
            </div>
            <button onClick={saveVersionSnapshot} className="w-full py-2 rounded-lg text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
              Save Snapshot Now
            </button>
            <div className="space-y-1.5 max-h-64 overflow-y-auto">
              {versionsList.map((v) => (
                <div key={v.id} className="p-2 rounded border flex justify-between" style={{ borderColor: "var(--bi-border)" }}>
                  <span><b>v{v.version_number}</b> — {v.label}</span>
                  <span className="opacity-60">{new Date(v.created_at).toLocaleString()}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Comments Modal */}
      {showComments && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bi-card w-full max-w-md p-5 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold">Dashboard Comments</h3>
              <button onClick={() => setShowComments(false)}><X className="w-4 h-4" /></button>
            </div>
            <form onSubmit={submitComment} className="flex gap-2">
              <input value={newComment} onChange={(e) => setNewComment(e.target.value)} placeholder="Write annotation..." className="flex-1 px-3 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
              <button type="submit" className="px-3 py-1.5 rounded text-white font-semibold" style={{ background: "var(--bi-primary)" }}>Post</button>
            </form>
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {commentsList.map((c) => (
                <div key={c.id} className="p-2.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-bold">{c.author_name}</div>
                  <div className="mt-0.5">{c.content}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* KPI / Gauge / Bullet Drill-Down & Underlying Rows Modal */}
      {kpiDrillWidget && (
        <div className="fixed inset-0 bg-black/55 z-50 flex items-center justify-center p-3 sm:p-5">
          <div className="bi-card w-full max-w-4xl max-h-[88vh] flex flex-col overflow-hidden">
            <div className="p-4 border-b flex flex-wrap items-center justify-between gap-2" style={{ borderColor: "var(--bi-border)" }}>
              <div className="space-y-0.5 min-w-0">
                <h3 className="text-sm sm:text-base font-bold truncate">
                  {locale === "fa" ? `تحلیل و جزئیات KPI: ${kpiDrillWidget.title}` : `KPI Drill-Down: ${kpiDrillWidget.title}`}
                </h3>
                {(kpiDrillData?.formula || kpiDrillWidget.query?.visual_spec?.formula) && (
                  <div dir="ltr" className="text-[11px] font-mono opacity-75 truncate">
                    {kpiDrillData?.formula || kpiDrillWidget.query?.visual_spec?.formula}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                {(kpiDrillData?.drill_through_page_id || kpiDrillWidget.drill_rule?.drill_through_page_id) && (
                  <button
                    type="button"
                    onClick={() => {
                      const targetPage =
                        kpiDrillData?.drill_through_page_id ||
                        kpiDrillWidget.drill_rule?.drill_through_page_id;
                      if (targetPage) {
                        if (!currentPage?.is_drill_through) setPrevNonDrillPageId(activePageId);
                        setActivePageId(targetPage);
                      }
                      setKpiDrillWidget(null);
                    }}
                    className="px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
                  >
                    {locale === "fa" ? "مشاهده در صفحه جزئیات (Drill-Through)" : "Open Details Page"}
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setKpiDrillWidget(null);
                    setKpiDrillData(null);
                  }}
                  className="p-1.5 rounded-lg hover:bg-rose-500/10 text-rose-500"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="p-4 overflow-y-auto space-y-4 text-xs flex-1">
              {kpiDrillLoading && (
                <div className="py-10 text-center opacity-70">
                  {locale === "fa" ? "در حال بارگذاری تفکیک ابعادی و رکوردهای خام..." : "Loading KPI breakdown & raw records..."}
                </div>
              )}

              {!kpiDrillLoading && kpiDrillData && (
                <>
                  {/* Dimension Breakdown Section */}
                  {kpiDrillData.available_dimensions && kpiDrillData.available_dimensions.length > 0 && (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold">
                          {locale === "fa" ? "تفکیک ابعادی KPI:" : "KPI Breakdown by Dimension:"}
                        </span>
                        <select
                          value={kpiDrillData.breakdown_dimension || ""}
                          onChange={(e) => loadKpiDrillDetails(kpiDrillWidget, e.target.value)}
                          className="px-2.5 py-1.5 rounded-lg border text-xs"
                          style={{ background: "var(--bi-surface)", color: "var(--bi-text)", borderColor: "var(--bi-border)" }}
                        >
                          {kpiDrillData.available_dimensions.map((dim) => (
                            <option key={dim} value={dim}>{dim}</option>
                          ))}
                        </select>
                      </div>

                      {kpiDrillData.breakdown_rows && kpiDrillData.breakdown_rows.length > 0 && (
                        <div className="overflow-x-auto max-h-52 rounded-xl border" style={{ borderColor: "var(--bi-border)" }}>
                          <table className="w-full text-start border-collapse">
                            <thead className="sticky top-0" style={{ background: "var(--bi-surface)" }}>
                              <tr className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                                {kpiDrillData.breakdown_columns.map((c) => (
                                  <th key={c} className="p-2 font-bold">{c}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {kpiDrillData.breakdown_rows.map((r, idx) => (
                                <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                                  {kpiDrillData.breakdown_columns.map((c) => (
                                    <td key={c} className="p-2">
                                      {typeof r[c] === "number" ? Number(r[c]).toLocaleString() : String(r[c] ?? "—")}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Underlying Raw Rows Section */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-bold">
                        {locale === "fa"
                          ? `رکوردهای پایه (نمایش ${kpiDrillData.rows?.length || 0} ردیف با رعایت فیلترهای فعال و RLS/CLS)`
                          : `Underlying Records (${kpiDrillData.rows?.length || 0} rows matching filters & RLS/CLS)`}
                      </span>
                    </div>
                    {kpiDrillData.rows && kpiDrillData.rows.length > 0 ? (
                      <div className="overflow-x-auto max-h-64 rounded-xl border" style={{ borderColor: "var(--bi-border)" }}>
                        <table className="w-full text-start border-collapse text-[11px]">
                          <thead className="sticky top-0" style={{ background: "var(--bi-surface)" }}>
                            <tr className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                              {kpiDrillData.columns.map((c) => (
                                <th key={c} className="p-2 font-bold whitespace-nowrap">{c}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {kpiDrillData.rows.map((r, idx) => (
                              <tr key={idx} className="border-b hover:bg-blue-500/5" style={{ borderColor: "var(--bi-border)" }}>
                                {kpiDrillData.columns.map((c) => (
                                  <td key={c} className="p-2 whitespace-nowrap">
                                    {typeof r[c] === "number" ? Number(r[c]).toLocaleString() : String(r[c] ?? "—")}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <div className="p-4 text-center rounded-xl border opacity-70" style={{ borderColor: "var(--bi-border)" }}>
                        {locale === "fa" ? "رکوردی با فیلترهای فعلی یافت نشد." : "No matching records under current filters."}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Per-Widget Ephemeral Fullscreen Modal (All Widget Types) */}
      {fullscreenWidgetId && (() => {
        const fsWidget = dash.widgets.find((item) => item.id === fullscreenWidgetId);
        if (!fsWidget) return null;
        return (
          <div
            className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm p-3 sm:p-6 flex items-center justify-center"
            onClick={(e) => {
              if (e.target === e.currentTarget) setFullscreenWidgetId(null);
            }}
          >
            <div className="w-full h-full max-w-[96vw] max-h-[94vh] flex flex-col">
              {renderWidgetCard(fsWidget, false, true)}
            </div>
          </div>
        );
      })()}

      {/* Edit KPIs Modal (re-opens IntelligentDashboardStudio in edit/regenerate mode) */}
      {showEditKpisModal && dash && (
        <div className="fixed inset-0 bg-black/60 z-50 overflow-y-auto p-3 sm:p-6">
          <div className="max-w-6xl mx-auto">
            <IntelligentDashboardStudio
              initialDatasetId={
                dash.settings?.kpi_config?.dataset_id ||
                dash.widgets.find((w) => w.dataset_id)?.dataset_id ||
                datasets[0]?.id
              }
              editingDashboardId={dash.id}
              initialConfirmedKpis={dash.settings?.kpi_config?.confirmed_kpis || []}
              initialSettings={{
                title: dash.title,
                template_mode: (dash.settings?.kpi_config?.template_mode as any) || "executive",
                detail_level: (dash.settings?.kpi_config?.detail_level as any) || "standard",
                calendar_mode: (dash.settings?.kpi_config?.calendar_mode as any) || "jalali",
                related_dataset_ids: dash.settings?.kpi_config?.related_dataset_ids || [],
              }}
              onClose={() => setShowEditKpisModal(false)}
              onGenerated={async () => {
                setShowEditKpisModal(false);
                await loadDashboard();
              }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
