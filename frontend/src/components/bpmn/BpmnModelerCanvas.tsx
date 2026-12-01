"use client";

import React, { useEffect, useRef, useState } from "react";
import { Download, Maximize2, RotateCcw, Save, ZoomIn, ZoomOut } from "lucide-react";

export interface BpmnStepOverlay {
  bpmn_element_id?: string | null;
  step_name: string;
  bottleneck_score: number;
  bottleneck_level: string;
  avg_wait_hours?: number | null;
  volume_count?: number;
}

interface Props {
  bpmnXml: string;
  editable?: boolean;
  height?: number;
  heatmapOverlays?: BpmnStepOverlay[];
  onSaveXml?: (xml: string, svg: string) => Promise<void> | void;
  onElementClick?: (elementId: string, name: string) => void;
  isFa?: boolean;
}

export default function BpmnModelerCanvas({
  bpmnXml,
  editable = false,
  height = 540,
  heatmapOverlays = [],
  onSaveXml,
  onElementClick,
  isFa = true,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<any>(null);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  useEffect(() => {
    let destroyed = false;
    let instance: any = null;

    async function mountBpmn() {
      if (!containerRef.current || !bpmnXml) return;
      setImportError(null);
      setReady(false);
      containerRef.current.innerHTML = "";
      try {
        const mod = editable
          ? await import("bpmn-js/lib/Modeler")
          : await import("bpmn-js/lib/NavigatedViewer");
        if (destroyed || !containerRef.current) return;
        const BpmnClass = mod.default;
        instance = new BpmnClass({
          container: containerRef.current,
        });
        instanceRef.current = instance;
        await instance.importXML(bpmnXml);
        if (destroyed) return;
        const canvas = instance.get("canvas");
        canvas.zoom("fit-viewport", "auto");

        if (onElementClick) {
          const eventBus = instance.get("eventBus");
          eventBus.on("element.click", (e: any) => {
            const el = e?.element;
            if (el?.id && el?.businessObject) {
              onElementClick(el.id, String(el.businessObject.name || el.id));
            }
          });
        }

        // Apply bottleneck heatmap overlays when provided
        if (heatmapOverlays.length > 0) {
          try {
            const overlaysSvc = instance.get("overlays");
            const elementRegistry = instance.get("elementRegistry");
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
                overlaysSvc.add(targetEl.id, {
                  position: { top: -10, right: 0 },
                  html: badge,
                });
              }
            }
          } catch {
            // overlays optional
          }
        }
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
      if (instanceRef.current) {
        try {
          instanceRef.current.destroy();
        } catch {
          // ignore
        }
        instanceRef.current = null;
      }
    };
  }, [bpmnXml, editable, heatmapOverlays]);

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

  return (
    <div className="bi-card overflow-hidden flex flex-col">
      <div
        className="px-3 py-2 border-b flex flex-wrap items-center justify-between gap-2 text-xs"
        style={{ borderColor: "var(--bi-border)", background: "var(--bi-surface)" }}
      >
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => zoomBy(0.15)}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title={isFa ? "بزرگ‌نمایی" : "Zoom In"}
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => zoomBy(-0.15)}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title={isFa ? "کوچک‌نمایی" : "Zoom Out"}
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={fitViewport}
            className="px-2 py-1 rounded border flex items-center gap-1 hover:opacity-80"
            style={{ borderColor: "var(--bi-border)" }}
            title={isFa ? "تنظیم در کادر" : "Fit Viewport"}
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

        <div className="flex items-center gap-2">
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
              editable ? "bg-amber-500/15 text-amber-600" : "bg-emerald-500/15 text-emerald-600"
            }`}
          >
            {editable ? (isFa ? "حالت طراحی پیش‌نویس" : "Editable Draft") : (isFa ? "نمایشگر رسمی (فقط‌خواندنی)" : "Published Read-Only")}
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
              <span>{busy ? "..." : isFa ? "ذخیره پیش‌نویس BPMN" : "Save BPMN Draft"}</span>
            </button>
          )}
        </div>
      </div>

      {importError ? (
        <div className="p-6 text-xs text-red-500">{importError}</div>
      ) : (
        <div
          ref={containerRef}
          className="w-full bg-white"
          style={{ height: `${height}px`, minHeight: "360px" }}
        />
      )}
    </div>
  );
}
