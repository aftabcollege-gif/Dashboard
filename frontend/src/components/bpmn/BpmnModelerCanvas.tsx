"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Copy,
  Download,
  GitBranch,
  Hand,
  LayoutGrid,
  Link2,
  Maximize2,
  MousePointer2,
  PlusCircle,
  Redo2,
  RotateCcw,
  Save,
  SlidersHorizontal,
  Trash2,
  Undo2,
  XCircle,
  ZoomIn,
  ZoomOut,
} from "lucide-react";

export interface BpmnStepOverlay {
  bpmn_element_id?: string | null;
  step_name: string;
  bottleneck_score: number;
  bottleneck_level: string;
  avg_wait_hours?: number | null;
  volume_count?: number;
}

export interface BpmnValidationIssue {
  severity: "error" | "warning" | string;
  code: string;
  element_id?: string | null;
  element_name?: string | null;
  message?: string;
  message_fa?: string;
}

interface Props {
  bpmnXml: string;
  editable?: boolean;
  height?: number;
  heatmapOverlays?: BpmnStepOverlay[];
  validationIssues?: BpmnValidationIssue[];
  onSaveXml?: (xml: string, svg: string) => Promise<void> | void;
  onElementClick?: (elementId: string, name: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
  isFa?: boolean;
}

const STUDIO_ELEMENTS: {
  bpmnType: string;
  labelFa: string;
  group: "event" | "task" | "gateway" | "artifact";
  defaultName: string;
  width: number;
  height: number;
}[] = [
  { bpmnType: "bpmn:StartEvent", labelFa: "شروع", group: "event", defaultName: "شروع فرآیند", width: 36, height: 36 },
  { bpmnType: "bpmn:IntermediateThrowEvent", labelFa: "رویداد میانی", group: "event", defaultName: "رویداد میانی", width: 36, height: 36 },
  { bpmnType: "bpmn:EndEvent", labelFa: "پایان", group: "event", defaultName: "پایان فرآیند", width: 36, height: 36 },
  { bpmnType: "bpmn:UserTask", labelFa: "گام کاربری", group: "task", defaultName: "وظیفه کاربری", width: 130, height: 74 },
  { bpmnType: "bpmn:ServiceTask", labelFa: "گام سیستمی", group: "task", defaultName: "سرویس سیستمی", width: 130, height: 74 },
  { bpmnType: "bpmn:ManualTask", labelFa: "گام دستی", group: "task", defaultName: "وظیفه دستی", width: 130, height: 74 },
  { bpmnType: "bpmn:ScriptTask", labelFa: "گام اسکریپت", group: "task", defaultName: "اسکریپت خودکار", width: 130, height: 74 },
  { bpmnType: "bpmn:BusinessRuleTask", labelFa: "قاعده تصمیم", group: "task", defaultName: "قاعده کسب‌وکار", width: 130, height: 74 },
  { bpmnType: "bpmn:CallActivity", labelFa: "فراخوانی فرآیند", group: "task", defaultName: "فراخوانی فرآیند", width: 130, height: 74 },
  { bpmnType: "bpmn:SubProcess", labelFa: "زیرفرآیند", group: "task", defaultName: "زیرفرآیند", width: 180, height: 110 },
  { bpmnType: "bpmn:ExclusiveGateway", labelFa: "دروازه XOR", group: "gateway", defaultName: "تصمیم‌گیری", width: 50, height: 50 },
  { bpmnType: "bpmn:ParallelGateway", labelFa: "دروازه موازی", group: "gateway", defaultName: "اجرای موازی", width: 50, height: 50 },
  { bpmnType: "bpmn:InclusiveGateway", labelFa: "دروازه فراگیر", group: "gateway", defaultName: "انشعاب فراگیر", width: 50, height: 50 },
  { bpmnType: "bpmn:DataObjectReference", labelFa: "سند / داده", group: "artifact", defaultName: "مدرک / فرم", width: 36, height: 50 },
  { bpmnType: "bpmn:TextAnnotation", labelFa: "یادداشت", group: "artifact", defaultName: "توضیح فرآیند", width: 130, height: 52 },
  { bpmnType: "bpmn:Group", labelFa: "گروه‌بندی", group: "artifact", defaultName: "بخش عملیاتی", width: 220, height: 150 },
];

const EMPTY_OVERLAYS: BpmnStepOverlay[] = [];
const EMPTY_ISSUES: BpmnValidationIssue[] = [];

export default function BpmnModelerCanvas({
  bpmnXml,
  editable = false,
  height = 560,
  heatmapOverlays = EMPTY_OVERLAYS,
  validationIssues = EMPTY_ISSUES,
  onSaveXml,
  onElementClick,
  onDirtyChange,
  isFa = true,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<any>(null);
  const overlayIdsRef = useRef<string[]>([]);
  const onElementClickRef = useRef(onElementClick);
  onElementClickRef.current = onElementClick;
  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [canUndo, setCanUndo] = useState(false);
  const [canRedo, setCanRedo] = useState(false);
  const [connectPendingFromId, setConnectPendingFromId] = useState<string | null>(null);
  const [selectedCount, setSelectedCount] = useState(0);
  const [availableNodes, setAvailableNodes] = useState<{ id: string; name: string; type: string }[]>([]);
  const [liveIssues, setLiveIssues] = useState<BpmnValidationIssue[]>([]);

  // Selected Node or Flow inspector
  const [selectedEl, setSelectedEl] = useState<{
    id: string;
    type: string;
    isFlow: boolean;
    name: string;
    documentation: string;
    condition: string;
    isDefault: boolean;
    sourceId: string;
    targetId: string;
    canBeDefault: boolean;
  } | null>(null);

  useEffect(() => {
    onDirtyChangeRef.current?.(dirty);
  }, [dirty]);

  const computeLiveClientIssues = useCallback((inst: any) => {
    if (!inst) return;
    try {
      const reg = inst.get("elementRegistry");
      const all: any[] = reg.getAll() || [];
      const shapes = all.filter(
        (e) =>
          e &&
          !e.waypoints &&
          e.type !== "bpmn:Process" &&
          e.type !== "bpmn:Collaboration" &&
          e.type !== "bpmn:Participant" &&
          e.type !== "bpmn:Lane" &&
          e.type !== "label" &&
          !String(e.id || "").endsWith("_label")
      );
      const flows = all.filter((e) => e && Array.isArray(e.waypoints));

      setAvailableNodes(
        shapes
          .filter((s) => s.type !== "bpmn:TextAnnotation" && s.type !== "bpmn:Group")
          .map((s) => ({
            id: String(s.id),
            name: String(s.businessObject?.name || s.id),
            type: String(s.type || "").replace("bpmn:", ""),
          }))
      );

      const flowNodes = shapes.filter(
        (s) => s.type !== "bpmn:TextAnnotation" && s.type !== "bpmn:Group"
      );
      const issues: BpmnValidationIssue[] = [];
      const starts = flowNodes.filter((s) => s.type === "bpmn:StartEvent");
      const ends = flowNodes.filter((s) => s.type === "bpmn:EndEvent");
      const tasks = flowNodes.filter((s) => /Task|SubProcess/.test(String(s.type)));

      if (flowNodes.length === 0) {
        issues.push({
          severity: "error",
          code: "empty_model",
          message_fa: "مدل BPMN خالی است؛ حداقل یک شروع، فعالیت و پایان اضافه کنید.",
        });
      }
      if (starts.length === 0) {
        issues.push({
          severity: "error",
          code: "missing_start",
          message_fa: "رویداد شروع (Start Event) در مدل وجود ندارد.",
        });
      }
      if (ends.length === 0) {
        issues.push({
          severity: "error",
          code: "missing_end",
          message_fa: "رویداد پایان (End Event) در مدل وجود ندارد.",
        });
      }
      if (tasks.length === 0) {
        issues.push({
          severity: "warning",
          code: "missing_task",
          message_fa: "هیچ فعالیت یا گام کاری (Task) در مدل تعریف نشده است.",
        });
      }

      const seqFlows = flows.filter((f) => f.type === "bpmn:SequenceFlow");
      for (const s of flowNodes) {
        const inc = seqFlows.filter((f) => f.target?.id === s.id);
        const out = seqFlows.filter((f) => f.source?.id === s.id);
        const nm = String(s.businessObject?.name || s.id);

        if (s.type === "bpmn:StartEvent" && out.length === 0) {
          issues.push({
            severity: "error",
            code: "start_no_outgoing",
            element_id: s.id,
            element_name: nm,
            message_fa: `رویداد شروع «${nm}» مسیر خروجی ندارد.`,
          });
        } else if (s.type === "bpmn:EndEvent" && inc.length === 0) {
          issues.push({
            severity: "error",
            code: "end_no_incoming",
            element_id: s.id,
            element_name: nm,
            message_fa: `رویداد پایان «${nm}» مسیر ورودی ندارد.`,
          });
        } else if (/Task|SubProcess|Intermediate/.test(String(s.type))) {
          if (inc.length === 0 && out.length === 0) {
            issues.push({
              severity: "error",
              code: "disconnected_node",
              element_id: s.id,
              element_name: nm,
              message_fa: `المان «${nm}» به هیچ مسیری متصل نیست.`,
            });
          } else if (out.length === 0) {
            issues.push({
              severity: "warning",
              code: "dead_end_task",
              element_id: s.id,
              element_name: nm,
              message_fa: `فعالیت «${nm}» بن‌بست است و خروجی ندارد.`,
            });
          }
        } else if (/Gateway/.test(String(s.type))) {
          if (inc.length === 0 || out.length === 0 || (inc.length < 2 && out.length < 2)) {
            issues.push({
              severity: "error",
              code: "incomplete_gateway",
              element_id: s.id,
              element_name: nm,
              message_fa: `دروازه «${nm}» ناقص است (باید ورودی و حداقل ۲ شاخه انشعاب/ادغام داشته باشد).`,
            });
          } else if (
            out.length >= 2 &&
            (s.type === "bpmn:ExclusiveGateway" || s.type === "bpmn:InclusiveGateway")
          ) {
            const defId = s.businessObject?.default?.id;
            const noCond = out.filter(
              (f) =>
                f.id !== defId &&
                !String(f.businessObject?.conditionExpression?.body || "").trim() &&
                !String(f.businessObject?.name || "").trim()
            );
            if (noCond.length > 0) {
              issues.push({
                severity: "warning",
                code: "gateway_missing_condition",
                element_id: s.id,
                element_name: nm,
                message_fa: `دروازه «${nm}» دارای ${noCond.length} مسیر بدون شرط یا بدون علامت پیش‌فرض است.`,
              });
            }
          }
        }
      }
      setLiveIssues(issues);
    } catch {
      // optional
    }
  }, []);

  const syncSelectedFromElement = useCallback((el: any) => {
    if (!el?.id || !el?.businessObject) {
      setSelectedEl(null);
      return;
    }
    const bo = el.businessObject;
    const docArr = Array.isArray(bo.documentation) ? bo.documentation : [];
    const isFlow = Array.isArray(el.waypoints) || /Flow|Association/.test(String(el.type));
    const srcBo = el.source?.businessObject;
    const isDefault = Boolean(isFlow && srcBo?.default?.id && srcBo.default.id === el.id);
    const canBeDefault = Boolean(
      el.type === "bpmn:SequenceFlow" &&
        srcBo &&
        (/Gateway/.test(String(el.source?.type)) || /Task/.test(String(el.source?.type)))
    );
    setSelectedEl({
      id: el.id,
      type: String(el.type || bo.$type || ""),
      isFlow,
      name: String(bo.name || ""),
      documentation: String(docArr[0]?.text || ""),
      condition: String(bo.conditionExpression?.body || ""),
      isDefault,
      sourceId: String(el.source?.id || ""),
      targetId: String(el.target?.id || ""),
      canBeDefault,
    });
  }, []);

  const computeLiveClientIssuesRef = useRef(computeLiveClientIssues);
  computeLiveClientIssuesRef.current = computeLiveClientIssues;
  const syncSelectedRef = useRef(syncSelectedFromElement);
  syncSelectedRef.current = syncSelectedFromElement;

  const heatmapOverlaysKey = useMemo(() => JSON.stringify(heatmapOverlays || []), [heatmapOverlays]);
  const validationIssuesKey = useMemo(() => JSON.stringify(validationIssues || []), [validationIssues]);

  useEffect(() => {
    let destroyed = false;
    let instance: any = null;

    async function mountBpmn() {
      if (!containerRef.current || !bpmnXml) return;
      setImportError(null);
      setReady(false);
      setDirty(false);
      setSelectedEl(null);
      setConnectPendingFromId(null);
      overlayIdsRef.current = [];
      containerRef.current.innerHTML = "";
      try {
        const mod = editable
          ? await import("bpmn-js/lib/Modeler")
          : await import("bpmn-js/lib/NavigatedViewer");
        if (destroyed || !containerRef.current) return;
        const BpmnClass = mod.default;
        instance = new BpmnClass({
          container: containerRef.current,
          keyboard: editable ? { bindTo: document } : undefined,
        });
        instanceRef.current = instance;
        await instance.importXML(bpmnXml);
        if (destroyed) return;
        const canvas = instance.get("canvas");
        canvas.zoom("fit-viewport", "auto");

        const eventBus = instance.get("eventBus");

        if (editable) {
          try {
            const commandStack = instance.get("commandStack");
            const syncStack = () => {
              if (destroyed) return;
              setDirty(true);
              setCanUndo(Boolean(commandStack?.canUndo?.()));
              setCanRedo(Boolean(commandStack?.canRedo?.()));
              computeLiveClientIssuesRef.current(instance);
            };
            eventBus.on("commandStack.changed", syncStack);
          } catch {
            // optional
          }
        }

        eventBus.on("selection.changed", (e: any) => {
          if (destroyed) return;
          const sel: any[] = e?.newSelection || [];
          setSelectedCount(sel.length);
          if (sel.length === 1) {
            syncSelectedRef.current(sel[0]);
          } else {
            setSelectedEl(null);
          }
        });

        eventBus.on("element.click", (e: any) => {
          const el = e?.element;
          if (!el?.id || !el?.businessObject) return;
          syncSelectedRef.current(el);
          if (onElementClickRef.current) {
            onElementClickRef.current(el.id, String(el.businessObject.name || el.id));
          }
        });

        computeLiveClientIssuesRef.current(instance);
        setReady(true);
      } catch (err: any) {
        if (!destroyed) {
          setImportError(err?.message || "خطا در بارگذاری دیاگرام BPMN 2.0");
        }
      }
    }

    mountBpmn();
    return () => {
      destroyed = true;
      overlayIdsRef.current = [];
      if (instanceRef.current) {
        try {
          instanceRef.current.destroy();
        } catch {
          // ignore
        }
        instanceRef.current = null;
      }
    };
  }, [bpmnXml, editable]);

  // Apply validation & bottleneck heatmap overlays incrementally without rebuilding bpmn-js
  useEffect(() => {
    const inst = instanceRef.current;
    if (!ready || !inst) return;
    try {
      const overlaysSvc = inst.get("overlays");
      const elementRegistry = inst.get("elementRegistry");

      // Clear previously added overlay badges
      for (const oid of overlayIdsRef.current) {
        try {
          overlaysSvc.remove(oid);
        } catch {
          // already gone
        }
      }
      const nextIds: string[] = [];

      if (validationIssues.length > 0) {
        for (const iss of validationIssues) {
          if (!iss.element_id) continue;
          const target = elementRegistry.get(iss.element_id);
          if (!target) continue;
          const badge = document.createElement("div");
          const isErr = iss.severity === "error";
          badge.style.cssText = `background:${isErr ? "#dc2626" : "#d97706"};color:#fff;font-size:10px;font-weight:700;padding:1px 6px;border-radius:999px;white-space:nowrap;box-shadow:0 2px 6px rgba(0,0,0,0.25);pointer-events:none;`;
          badge.textContent = isErr ? "!" : "⚠";
          badge.title = (isFa ? iss.message_fa : iss.message) || iss.code;
          const oid = overlaysSvc.add(target.id, {
            position: { top: -8, left: -8 },
            html: badge,
          });
          if (oid) nextIds.push(String(oid));
        }
      }

      if (heatmapOverlays.length > 0) {
        const allElements = elementRegistry.getAll() || [];
        for (const item of heatmapOverlays) {
          let targetEl = item.bpmn_element_id ? elementRegistry.get(item.bpmn_element_id) : null;
          if (!targetEl) {
            targetEl = allElements.find(
              (el: any) =>
                el?.businessObject?.name &&
                String(el.businessObject.name).trim() === String(item.step_name).trim()
            );
          }
          if (targetEl) {
            const bg =
              item.bottleneck_level === "critical"
                ? "#dc2626"
                : item.bottleneck_level === "high"
                ? "#ea580c"
                : item.bottleneck_level === "medium"
                ? "#d97706"
                : "#059669";
            const badge = document.createElement("div");
            badge.style.cssText = `background:${bg};color:#fff;font-size:10px;font-weight:700;padding:2px 6px;border-radius:999px;white-space:nowrap;box-shadow:0 2px 6px rgba(0,0,0,0.25);pointer-events:none;`;
            badge.textContent = `${item.bottleneck_score}${item.avg_wait_hours != null ? ` · ${item.avg_wait_hours}h` : ""}`;
            const oid = overlaysSvc.add(targetEl.id, {
              position: { top: -10, right: 0 },
              html: badge,
            });
            if (oid) nextIds.push(String(oid));
          }
        }
      }

      overlayIdsRef.current = nextIds;
    } catch {
      // overlays optional
    }
  }, [ready, heatmapOverlaysKey, validationIssuesKey, isFa]);

  // Click-to-connect fallback handler when user clicks source -> target
  useEffect(() => {
    const inst = instanceRef.current;
    if (!inst || !editable || !connectPendingFromId) return;
    const eventBus = inst.get("eventBus");
    const onElClick = (e: any) => {
      const target = e?.element;
      if (!target?.id || target.id === connectPendingFromId || Array.isArray(target.waypoints)) return;
      if (target.type === "bpmn:Process" || target.type === "bpmn:Collaboration") return;
      try {
        const reg = inst.get("elementRegistry");
        const modeling = inst.get("modeling");
        const src = reg.get(connectPendingFromId);
        if (src && target) {
          const isAnnot = src.type === "bpmn:TextAnnotation" || target.type === "bpmn:TextAnnotation";
          modeling.connect(src, target, isAnnot ? { type: "bpmn:Association" } : { type: "bpmn:SequenceFlow" });
        }
      } catch {
        // invalid connection ignored safely
      } finally {
        setConnectPendingFromId(null);
      }
    };
    eventBus.on("element.click", onElClick);
    return () => {
      try {
        eventBus.off("element.click", onElClick);
      } catch {
        // ignore
      }
    };
  }, [connectPendingFromId, editable]);

  const zoomBy = (delta: number) => {
    const inst = instanceRef.current;
    if (!inst) return;
    const canvas = inst.get("canvas");
    const cur = canvas.zoom();
    canvas.zoom(Math.max(0.25, Math.min(3.0, cur + delta)));
  };

  const fitViewport = () => {
    const inst = instanceRef.current;
    if (!inst) return;
    inst.get("canvas").zoom("fit-viewport", "auto");
  };

  const handleUndo = () => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    const cs = inst.get("commandStack");
    if (cs?.canUndo?.()) cs.undo();
  };

  const handleRedo = () => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    const cs = inst.get("commandStack");
    if (cs?.canRedo?.()) cs.redo();
  };

  const handleActivateTool = (tool: "hand" | "lasso" | "connect") => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    try {
      if (tool === "hand") {
        inst.get("handTool").activateHand({});
      } else if (tool === "lasso") {
        inst.get("lassoTool").activateSelection({});
      } else if (tool === "connect") {
        if (selectedEl && !selectedEl.isFlow) {
          setConnectPendingFromId(selectedEl.id);
        } else {
          inst.get("globalConnect").toggle();
        }
      }
    } catch {
      // ignore if tool unavailable
    }
  };

  const handleAddBpmnElement = (spec: (typeof STUDIO_ELEMENTS)[number]) => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    try {
      const elementFactory = inst.get("elementFactory");
      const modeling = inst.get("modeling");
      const canvas = inst.get("canvas");
      const selection = inst.get("selection");
      const reg = inst.get("elementRegistry");
      const root = canvas.getRootElement();
      const parent =
        (root?.children || []).find((c: any) => c.type === "bpmn:Participant" || c.type === "bpmn:Lane") || root;

      const curSel = (selection.get() || [])[0];
      let x = 320;
      let y = 200;
      if (curSel && !Array.isArray(curSel.waypoints) && curSel.x != null && curSel.y != null) {
        x = Math.round(curSel.x + (curSel.width || 100) + 85);
        y = Math.round(curSel.y + ((curSel.height || 50) - spec.height) / 2);
      } else {
        const vb = canvas.viewbox();
        x = Math.round((vb?.x || 0) + (vb?.width || 600) / 2);
        y = Math.round((vb?.y || 0) + (vb?.height || 400) / 2);
      }

      const shape = elementFactory.createShape({
        type: spec.bpmnType,
        width: spec.width,
        height: spec.height,
      });
      const created = modeling.createShape(shape, { x, y }, parent);
      modeling.updateProperties(created, { name: spec.defaultName });

      // Auto-connect if a compatible node was selected and user isn't adding a StartEvent or Group
      if (
        curSel &&
        !Array.isArray(curSel.waypoints) &&
        curSel.type !== "bpmn:EndEvent" &&
        spec.bpmnType !== "bpmn:StartEvent" &&
        spec.bpmnType !== "bpmn:Group" &&
        reg.get(curSel.id)
      ) {
        try {
          if (spec.bpmnType === "bpmn:TextAnnotation") {
            modeling.connect(curSel, created, { type: "bpmn:Association" });
          } else {
            modeling.connect(curSel, created, { type: "bpmn:SequenceFlow" });
          }
        } catch {
          // ignore if disallowed
        }
      }
      selection.select(created);
      syncSelectedFromElement(created);
      setDirty(true);
    } catch {
      // ignore creation error
    }
  };

  const handleDuplicateSelected = () => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    try {
      const selection = inst.get("selection");
      const selected = (selection.get() || []).filter((e: any) => !Array.isArray(e.waypoints));
      if (selected.length === 0) return;
      const copyPaste = inst.get("copyPaste");
      const elementFactory = inst.get("elementFactory");
      const modeling = inst.get("modeling");
      const canvas = inst.get("canvas");
      const root = canvas.getRootElement();
      if (copyPaste?.copy && copyPaste?.paste) {
        const first = selected[0];
        copyPaste.copy(selected);
        copyPaste.paste({
          element: root,
          point: { x: (first.x || 200) + 60, y: (first.y || 200) + 90 },
        });
        setDirty(true);
        return;
      }
      // Manual clone fallback
      const cloned: any[] = [];
      for (const el of selected) {
        const sh = elementFactory.createShape({
          type: el.type,
          width: el.width,
          height: el.height,
        });
        const c = modeling.createShape(sh, { x: (el.x || 200) + 50, y: (el.y || 200) + 80 }, root);
        modeling.updateProperties(c, { name: `${el.businessObject?.name || el.id} (کپی)` });
        cloned.push(c);
      }
      if (cloned.length) selection.select(cloned);
      setDirty(true);
    } catch {
      // ignore
    }
  };

  const handleDeleteSelected = () => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    try {
      const selection = inst.get("selection");
      const modeling = inst.get("modeling");
      const sel = selection.get() || [];
      if (sel.length > 0) {
        modeling.removeElements(sel);
        setSelectedEl(null);
        setDirty(true);
      }
    } catch {
      // ignore
    }
  };

  const handleAutoLayout = () => {
    const inst = instanceRef.current;
    if (!inst || !editable) return;
    try {
      const reg = inst.get("elementRegistry");
      const modeling = inst.get("modeling");
      const canvas = inst.get("canvas");
      const all: any[] = reg.getAll() || [];
      const nodes = all.filter(
        (e) =>
          e &&
          !e.waypoints &&
          e.type !== "bpmn:Process" &&
          e.type !== "bpmn:Collaboration" &&
          e.type !== "bpmn:Participant" &&
          e.type !== "bpmn:Lane" &&
          e.type !== "bpmn:TextAnnotation" &&
          e.type !== "bpmn:Group" &&
          e.type !== "label" &&
          !String(e.id || "").endsWith("_label")
      );
      if (nodes.length === 0) return;

      const seqs = all.filter((e) => e && e.type === "bpmn:SequenceFlow");
      const adj = new Map<string, string[]>();
      const inDeg = new Map<string, number>();
      nodes.forEach((n) => {
        adj.set(n.id, []);
        inDeg.set(n.id, 0);
      });
      seqs.forEach((f) => {
        if (f.source?.id && f.target?.id && adj.has(f.source.id) && inDeg.has(f.target.id)) {
          adj.get(f.source.id)!.push(f.target.id);
          inDeg.set(f.target.id, (inDeg.get(f.target.id) || 0) + 1);
        }
      });

      const layer = new Map<string, number>();
      const q: string[] = [];
      nodes.forEach((n) => {
        if (n.type === "bpmn:StartEvent" || (inDeg.get(n.id) || 0) === 0) {
          layer.set(n.id, 0);
          q.push(n.id);
        }
      });
      if (q.length === 0 && nodes[0]) {
        layer.set(nodes[0].id, 0);
        q.push(nodes[0].id);
      }
      while (q.length > 0) {
        const u = q.shift()!;
        const ul = layer.get(u) || 0;
        for (const v of adj.get(u) || []) {
          if (!layer.has(v)) {
            layer.set(v, ul + 1);
            q.push(v);
          }
        }
      }
      let maxL = 0;
      layer.forEach((v) => {
        if (v > maxL) maxL = v;
      });
      nodes.forEach((n) => {
        if (!layer.has(n.id)) {
          maxL += 1;
          layer.set(n.id, n.type === "bpmn:EndEvent" ? maxL : 1);
        }
      });

      const cols = new Map<number, any[]>();
      nodes.forEach((n) => {
        const l = layer.get(n.id) || 0;
        const arr = cols.get(l) || [];
        arr.push(n);
        cols.set(l, arr);
      });

      Array.from(cols.entries()).forEach(([l, arr]) => {
        arr.forEach((el, rIdx) => {
          const targetX = 110 + l * 210 + (130 - (el.width || 100)) / 2;
          const targetY = 120 + rIdx * 135 + (74 - (el.height || 50)) / 2;
          const dx = Math.round(targetX - (el.x || 0));
          const dy = Math.round(targetY - (el.y || 0));
          if (dx !== 0 || dy !== 0) {
            modeling.moveElements([el], { x: dx, y: dy });
          }
        });
      });

      seqs.forEach((f) => {
        try {
          modeling.layoutConnection(f);
        } catch {
          // ignore
        }
      });
      canvas.zoom("fit-viewport", "auto");
      setDirty(true);
    } catch {
      // ignore layout error
    }
  };

  const handleApplyElementProps = () => {
    const inst = instanceRef.current;
    if (!inst || !editable || !selectedEl) return;
    try {
      const reg = inst.get("elementRegistry");
      const modeling = inst.get("modeling");
      const bpmnFactory = inst.get("bpmnFactory");
      const el = reg.get(selectedEl.id);
      if (!el) return;

      if (selectedEl.isFlow) {
        const condText = selectedEl.condition.trim();
        const displayLabel = selectedEl.name.trim() || condText;
        const props: Record<string, any> = { name: displayLabel };
        if (condText && el.type === "bpmn:SequenceFlow") {
          props.conditionExpression = bpmnFactory.create("bpmn:FormalExpression", { body: condText });
        } else if (!condText && el.type === "bpmn:SequenceFlow") {
          props.conditionExpression = undefined;
        }
        modeling.updateProperties(el, props);

        if (selectedEl.canBeDefault && el.source) {
          if (selectedEl.isDefault) {
            modeling.updateProperties(el.source, { default: el });
          } else if (el.source.businessObject?.default?.id === el.id) {
            modeling.updateProperties(el.source, { default: undefined });
          }
        }

        // Reroute Source / Target safely without breaking logical flow ID or conditions
        if (selectedEl.sourceId && el.source?.id !== selectedEl.sourceId) {
          const newSrc = reg.get(selectedEl.sourceId);
          if (newSrc && newSrc.id !== (selectedEl.targetId || el.target?.id)) {
            modeling.reconnectStart(el, newSrc, {
              x: (newSrc.x || 0) + (newSrc.width || 40) / 2,
              y: (newSrc.y || 0) + (newSrc.height || 40) / 2,
            });
          }
        }
        if (selectedEl.targetId && el.target?.id !== selectedEl.targetId) {
          const newTgt = reg.get(selectedEl.targetId);
          if (newTgt && newTgt.id !== (selectedEl.sourceId || el.source?.id)) {
            modeling.reconnectEnd(el, newTgt, {
              x: (newTgt.x || 0) + (newTgt.width || 40) / 2,
              y: (newTgt.y || 0) + (newTgt.height || 40) / 2,
            });
          }
        }
      } else {
        const props: Record<string, any> = {};
        if (el.type === "bpmn:TextAnnotation") {
          props.text = selectedEl.name;
        } else {
          props.name = selectedEl.name;
        }
        if (selectedEl.documentation.trim()) {
          const doc = bpmnFactory.create("bpmn:Documentation", { text: selectedEl.documentation.trim() });
          props.documentation = [doc];
        } else {
          props.documentation = [];
        }
        modeling.updateProperties(el, props);
      }

      setDirty(true);
      computeLiveClientIssues(inst);
    } catch {
      // ignore if root process element
    }
  };

  const focusElementById = (elemId?: string | null) => {
    const inst = instanceRef.current;
    if (!inst || !elemId) return;
    try {
      const reg = inst.get("elementRegistry");
      const el = reg.get(elemId);
      if (!el) return;
      inst.get("selection")?.select?.(el);
      inst.get("canvas")?.scrollToElement?.(el);
      syncSelectedFromElement(el);
    } catch {
      // ignore
    }
  };

  const handleSave = async () => {
    const inst = instanceRef.current;
    if (!inst || !onSaveXml) return;
    setBusy(true);
    try {
      const { xml } = await inst.saveXML({ format: true });
      let svg = "";
      try {
        const resSvg = await inst.saveSVG();
        svg = resSvg?.svg || "";
      } catch {
        svg = "";
      }
      await onSaveXml(xml, svg);
      setDirty(false);
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadBpmn = async () => {
    const inst = instanceRef.current;
    if (!inst) return;
    const { xml } = await inst.saveXML({ format: true });
    const blob = new Blob([xml], { type: "application/xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "process_model.bpmn";
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleDownloadSvg = async () => {
    const inst = instanceRef.current;
    if (!inst) return;
    const { svg } = await inst.saveSVG();
    const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "process_diagram.svg";
    a.click();
    URL.revokeObjectURL(url);
  };

  const mergedIssues = useMemo(() => {
    const seen = new Set<string>();
    const list: BpmnValidationIssue[] = [];
    for (const iss of [...validationIssues, ...liveIssues]) {
      const key = `${iss.severity}:${iss.code}:${iss.element_id || ""}`;
      if (!seen.has(key)) {
        seen.add(key);
        list.push(iss);
      }
    }
    return list;
  }, [validationIssues, liveIssues]);

  return (
    <div className="bi-card overflow-hidden flex flex-col">
      {/* Primary Studio Toolbar */}
      <div
        className="px-3 py-2 border-b flex flex-wrap items-center justify-between gap-2 text-xs"
        style={{ borderColor: "var(--bi-border)", background: "var(--bi-surface)" }}
      >
        <div className="flex items-center gap-1.5 flex-wrap">
          {editable && (
            <>
              <button
                type="button"
                onClick={handleUndo}
                disabled={!ready || !canUndo}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80 disabled:opacity-35"
                style={{ borderColor: "var(--bi-border)" }}
                title="بازگشت (Undo / Ctrl+Z)"
              >
                <Undo2 className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={handleRedo}
                disabled={!ready || !canRedo}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80 disabled:opacity-35"
                style={{ borderColor: "var(--bi-border)" }}
                title="تکرار (Redo / Ctrl+Y)"
              >
                <Redo2 className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => handleActivateTool("hand")}
                disabled={!ready}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
                title="جابه‌جایی صفحه (Pan)"
              >
                <Hand className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => handleActivateTool("lasso")}
                disabled={!ready}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
                style={{ borderColor: "var(--bi-border)" }}
                title="انتخاب چندتایی (Multi-select Lasso)"
              >
                <MousePointer2 className="w-3.5 h-3.5" />
                <span>چندتایی</span>
              </button>
              <button
                type="button"
                onClick={() => handleActivateTool("connect")}
                disabled={!ready}
                className={`px-2 py-1 rounded border flex items-center gap-1 ${
                  connectPendingFromId ? "bg-sky-600 text-white border-sky-600" : "hover:opacity-80"
                }`}
                style={connectPendingFromId ? undefined : { borderColor: "var(--bi-border)" }}
                title="اتصال المان‌ها به یکدیگر"
              >
                <Link2 className="w-3.5 h-3.5" />
                <span>{connectPendingFromId ? "مقصد را انتخاب کنید..." : "اتصال"}</span>
              </button>
              <button
                type="button"
                onClick={handleDuplicateSelected}
                disabled={!ready || selectedCount === 0}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80 disabled:opacity-35"
                style={{ borderColor: "var(--bi-border)" }}
                title="کپی / تکثیر المان‌های انتخاب‌شده"
              >
                <Copy className="w-3.5 h-3.5" />
                <span>تکثیر</span>
              </button>
              <button
                type="button"
                onClick={handleDeleteSelected}
                disabled={!ready || selectedCount === 0}
                className="px-2 py-1 rounded border text-rose-500 flex items-center gap-1 hover:bg-rose-500/10 disabled:opacity-35"
                style={{ borderColor: "var(--bi-border)" }}
                title="حذف المان‌های انتخاب‌شده (Del)"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={handleAutoLayout}
                disabled={!ready}
                className="px-2 py-1 rounded border flex items-center gap-1 hover:bg-sky-500/10"
                style={{ borderColor: "var(--bi-border)" }}
                title="چیدمان خودکار توپولوژیک"
              >
                <LayoutGrid className="w-3.5 h-3.5 text-sky-500" />
                <span>چیدمان خودکار</span>
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => zoomBy(0.15)}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title="بزرگ‌نمایی"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => zoomBy(-0.15)}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title="کوچک‌نمایی"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={fitViewport}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title="تطبیق در کادر"
          >
            <Maximize2 className="w-3.5 h-3.5" />
            <span>{isFa ? "تطبیق نما" : "Fit"}</span>
          </button>
          <button
            type="button"
            onClick={handleDownloadBpmn}
            disabled={!ready}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80 disabled:opacity-40"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Download className="w-3.5 h-3.5" />
            <span>BPMN</span>
          </button>
          <button
            type="button"
            onClick={handleDownloadSvg}
            disabled={!ready}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80 disabled:opacity-40"
            style={{ borderColor: "var(--bi-border)" }}
          >
            <Download className="w-3.5 h-3.5" />
            <span>SVG</span>
          </button>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {editable && dirty && (
            <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-blue-500/15 text-blue-600 flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" />
              {isFa ? "تغییرات ذخیره‌نشده" : "Unsaved changes"}
            </span>
          )}
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
              editable ? "bg-amber-500/15 text-amber-600" : "bg-emerald-500/15 text-emerald-600"
            }`}
          >
            {editable ? "حالت طراحی پیش‌نویس" : "نسخه رسمی (فقط‌خواندنی)"}
          </span>
          {editable && onSaveXml && (
            <button
              type="button"
              disabled={!ready || busy}
              onClick={handleSave}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center gap-1.5 disabled:opacity-50"
              style={{ background: "var(--bi-primary)" }}
            >
              {busy ? <RotateCcw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>{busy ? "..." : "ذخیره مدل BPMN"}</span>
            </button>
          )}
        </div>
      </div>

      {/* Complete BPMN 2.0 Quick-Add Element Palette (All 16 Element Types) */}
      {editable && (
        <div
          className="px-3 py-1.5 border-b flex flex-wrap items-center gap-1 text-[11px]"
          style={{ borderColor: "var(--bi-border)", background: "rgba(15, 23, 42, 0.025)" }}
        >
          <span className="font-bold me-1 flex items-center gap-1" style={{ color: "var(--bi-muted)" }}>
            <PlusCircle className="w-3.5 h-3.5 text-sky-500" />
            افزودن المان:
          </span>
          {STUDIO_ELEMENTS.map((sp) => {
            const cls =
              sp.group === "event"
                ? "border-emerald-500/35 hover:bg-emerald-500/10"
                : sp.group === "gateway"
                ? "border-amber-500/40 hover:bg-amber-500/10"
                : sp.group === "artifact"
                ? "border-violet-500/35 hover:bg-violet-500/10"
                : "border-sky-500/35 hover:bg-sky-500/10";
            return (
              <button
                key={sp.bpmnType}
                type="button"
                disabled={!ready}
                onClick={() => handleAddBpmnElement(sp)}
                className={`px-2 py-0.5 rounded border font-medium transition disabled:opacity-40 ${cls}`}
              >
                + {sp.labelFa}
              </button>
            );
          })}
        </div>
      )}

      {/* Selected Element / Flow / Gateway Condition & Reroute Inspector */}
      {selectedEl && !selectedEl.type.endsWith("Process") && !selectedEl.type.endsWith("Collaboration") && (
        <div
          className="px-3 py-2 border-b flex flex-wrap items-center gap-2 text-xs"
          style={{ borderColor: "var(--bi-border)", background: "rgba(37, 99, 235, 0.05)" }}
        >
          <span className="font-bold flex items-center gap-1">
            <SlidersHorizontal className="w-3.5 h-3.5" style={{ color: "var(--bi-primary)" }} />
            {selectedEl.isFlow ? "تنظیمات مسیر / شرط دروازه:" : "مشخصات المان:"}
          </span>
          <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-500/15">
            {selectedEl.type.replace("bpmn:", "")} ({selectedEl.id})
          </span>

          {editable ? (
            selectedEl.isFlow ? (
              <>
                <input
                  value={selectedEl.name}
                  onChange={(e) => setSelectedEl({ ...selectedEl, name: e.target.value })}
                  placeholder="برچسب مسیر (مثال: تایید شده)"
                  className="px-2 py-1 rounded border bg-transparent text-xs min-w-[140px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                {selectedEl.type === "bpmn:SequenceFlow" && (
                  <input
                    value={selectedEl.condition}
                    onChange={(e) => setSelectedEl({ ...selectedEl, condition: e.target.value })}
                    placeholder="شرط انشعاب (مثال: amount > 5000000)"
                    className="px-2 py-1 rounded border bg-transparent text-xs min-w-[180px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                )}
                {selectedEl.canBeDefault && (
                  <label className="flex items-center gap-1 cursor-pointer select-none px-1.5">
                    <input
                      type="checkbox"
                      checked={selectedEl.isDefault}
                      onChange={(e) => setSelectedEl({ ...selectedEl, isDefault: e.target.checked })}
                    />
                    <span className="text-[11px] font-semibold">مسیر پیش‌فرض</span>
                  </label>
                )}
                <div className="flex items-center gap-1 text-[11px]">
                  <ArrowRightLeft className="w-3 h-3 opacity-70" />
                  <select
                    value={selectedEl.sourceId}
                    onChange={(e) => setSelectedEl({ ...selectedEl, sourceId: e.target.value })}
                    className="px-1.5 py-1 rounded border bg-transparent max-w-[125px]"
                    style={{ borderColor: "var(--bi-border)" }}
                    title="تغییر مبدأ جریان"
                  >
                    {availableNodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        مبدأ: {n.name}
                      </option>
                    ))}
                  </select>
                  <span>→</span>
                  <select
                    value={selectedEl.targetId}
                    onChange={(e) => setSelectedEl({ ...selectedEl, targetId: e.target.value })}
                    className="px-1.5 py-1 rounded border bg-transparent max-w-[125px]"
                    style={{ borderColor: "var(--bi-border)" }}
                    title="تغییر مقصد جریان"
                  >
                    {availableNodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        مقصد: {n.name}
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="button"
                  onClick={handleApplyElementProps}
                  className="px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold flex items-center gap-1"
                >
                  <CheckCircle2 className="w-3 h-3" />
                  اعمال روی مسیر
                </button>
              </>
            ) : (
              <>
                <input
                  value={selectedEl.name}
                  onChange={(e) => setSelectedEl({ ...selectedEl, name: e.target.value })}
                  placeholder="نام گام / رویداد / دروازه"
                  className="px-2 py-1 rounded border bg-transparent text-xs min-w-[160px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <input
                  value={selectedEl.documentation}
                  onChange={(e) => setSelectedEl({ ...selectedEl, documentation: e.target.value })}
                  placeholder="توضیح گام، SLA یا نقش مسئول..."
                  className="flex-1 min-w-[180px] px-2 py-1 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <button
                  type="button"
                  onClick={handleApplyElementProps}
                  className="px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold flex items-center gap-1"
                >
                  <CheckCircle2 className="w-3 h-3" />
                  اعمال روی مدل
                </button>
              </>
            )
          ) : (
            <span className="font-semibold">
              {selectedEl.name || "—"} {selectedEl.condition ? `· شرط: ${selectedEl.condition}` : ""}{" "}
              {selectedEl.documentation ? `· ${selectedEl.documentation}` : ""}
            </span>
          )}
        </div>
      )}

      {importError ? (
        <div className="p-6 text-xs text-red-500">{importError}</div>
      ) : (
        <div
          ref={containerRef}
          className="w-full bg-white"
          style={{ height: `${height}px`, minHeight: "380px" }}
        />
      )}

      {/* Real-time Click-to-Focus Validation Bar */}
      {mergedIssues.length > 0 && (
        <div
          className="px-3 py-2 border-t text-[11px] flex flex-wrap items-center gap-1.5"
          style={{ borderColor: "var(--bi-border)", background: "var(--bi-surface)" }}
        >
          <span className="font-bold flex items-center gap-1">
            <GitBranch className="w-3.5 h-3.5 text-amber-500" />
            اعتبارسنجی BPMN 2.0 ({mergedIssues.length}):
          </span>
          {mergedIssues.slice(0, 8).map((iss, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => focusElementById(iss.element_id)}
              className={`px-2 py-0.5 rounded-full border flex items-center gap-1 transition hover:opacity-80 ${
                iss.severity === "error"
                  ? "border-red-500/40 bg-red-500/10 text-red-600"
                  : "border-amber-500/40 bg-amber-500/10 text-amber-600"
              }`}
            >
              {iss.severity === "error" ? <XCircle className="w-3 h-3" /> : <AlertTriangle className="w-3 h-3" />}
              <span>{iss.message_fa || iss.message || iss.code}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
