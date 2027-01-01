"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Circle,
  Crosshair,
  Loader2,
  MapPin,
  Plus,
  Save,
  Square,
  Trash2,
} from "lucide-react";
import { getStoredToken } from "@/lib/api";

export interface ImageHotspotRegion {
  id: string;
  label: string;
  description: string;
  step_name: string;
  stable_step_id?: string;
  shape: "rect" | "circle";
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
  badge_anchor?: { x_pct: number; y_pct: number };
  tooltip_anchor?: { x_pct: number; y_pct: number };
}

interface Props {
  imageUrl: string;
  initialRegions: ImageHotspotRegion[];
  discoveredSteps: string[];
  onSaveRegions: (regions: ImageHotspotRegion[]) => Promise<void>;
  readOnly?: boolean;
  isFa?: boolean;
}

export default function ImageHotspotEditor({
  imageUrl,
  initialRegions,
  discoveredSteps,
  onSaveRegions,
  readOnly = false,
  isFa = true,
}: Props) {
  const [regions, setRegions] = useState<ImageHotspotRegion[]>(() => initialRegions || []);
  const [selectedId, setSelectedId] = useState<string | null>(initialRegions?.[0]?.id || null);
  const [blobSrc, setBlobSrc] = useState<string | null>(null);
  const [imgErr, setImgErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [drawShape, setDrawShape] = useState<"rect" | "circle">("rect");
  const [anchorPickMode, setAnchorPickMode] = useState<"none" | "badge" | "tooltip">("none");

  // Drag / Draw state
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [dragState, setDragState] = useState<{
    mode: "move" | "resize" | "create";
    id?: string;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
    origW: number;
    origH: number;
  } | null>(null);

  const initialRegionsKey = JSON.stringify(initialRegions || []);
  useEffect(() => {
    setRegions(initialRegions || []);
    if (initialRegions?.length && !selectedId) {
      setSelectedId(initialRegions[0].id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialRegionsKey]);

  useEffect(() => {
    let active = true;
    let objUrl: string | null = null;
    async function loadProtectedImg() {
      if (!imageUrl) return;
      setImgErr(null);
      try {
        const tok = getStoredToken();
        const res = await fetch(imageUrl, {
          credentials: "include",
          headers: tok ? { Authorization: `Bearer ${tok}` } : {},
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = await res.blob();
        if (!active) return;
        objUrl = URL.createObjectURL(blob);
        setBlobSrc(objUrl);
      } catch (err: any) {
        if (active) setImgErr(err?.message || "خطا در بارگذاری تصویر BPMN");
      }
    }
    loadProtectedImg();
    return () => {
      active = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [imageUrl]);

  const pctFromPointer = (clientX: number, clientY: number) => {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return { x: 10, y: 10 };
    const x = Math.max(0, Math.min(99, ((clientX - rect.left) / rect.width) * 100));
    const y = Math.max(0, Math.min(99, ((clientY - rect.top) / rect.height) * 100));
    return { x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) };
  };

  const selectedRegion = regions.find((r) => r.id === selectedId) || null;

  const updateRegion = (id: string, patch: Partial<ImageHotspotRegion>) => {
    setRegions((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };

  const handleStageMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (readOnly) return;
    const { x, y } = pctFromPointer(e.clientX, e.clientY);

    if (anchorPickMode !== "none" && selectedRegion) {
      if (anchorPickMode === "badge") {
        updateRegion(selectedRegion.id, { badge_anchor: { x_pct: x, y_pct: y } });
      } else {
        updateRegion(selectedRegion.id, { tooltip_anchor: { x_pct: x, y_pct: y } });
      }
      setAnchorPickMode("none");
      return;
    }

    // Only start drawing if clicked directly on stage/img background
    if ((e.target as HTMLElement)?.dataset?.regionRole) return;
    const newId = `region_${Date.now().toString(36)}`;
    const defaultStep = discoveredSteps[0] || "";
    const newReg: ImageHotspotRegion = {
      id: newId,
      label: defaultStep || `گام ${regions.length + 1}`,
      description: "",
      step_name: defaultStep,
      stable_step_id: defaultStep || newId,
      shape: drawShape,
      x_pct: x,
      y_pct: y,
      w_pct: 12,
      h_pct: 10,
      badge_anchor: { x_pct: x, y_pct: Math.max(0, y - 2) },
      tooltip_anchor: { x_pct: Math.min(98, x + 6), y_pct: Math.min(98, y + 10) },
    };
    setRegions((prev) => [...prev, newReg]);
    setSelectedId(newId);
    setDragState({
      mode: "create",
      id: newId,
      startX: x,
      startY: y,
      origX: x,
      origY: y,
      origW: 12,
      origH: 10,
    });
  };

  const handleStageMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!dragState || readOnly || !dragState.id) return;
    const { x, y } = pctFromPointer(e.clientX, e.clientY);
    const dx = x - dragState.startX;
    const dy = y - dragState.startY;

    if (dragState.mode === "move") {
      const nx = Math.max(0, Math.min(99 - dragState.origW, dragState.origX + dx));
      const ny = Math.max(0, Math.min(99 - dragState.origH, dragState.origY + dy));
      updateRegion(dragState.id, {
        x_pct: Number(nx.toFixed(2)),
        y_pct: Number(ny.toFixed(2)),
        badge_anchor: { x_pct: Number(nx.toFixed(2)), y_pct: Number(Math.max(0, ny - 2).toFixed(2)) },
        tooltip_anchor: {
          x_pct: Number(Math.min(98, nx + dragState.origW / 2).toFixed(2)),
          y_pct: Number(Math.min(98, ny + dragState.origH).toFixed(2)),
        },
      });
    } else if (dragState.mode === "resize") {
      const nw = Math.max(3, Math.min(99 - dragState.origX, dragState.origW + dx));
      const nh = Math.max(3, Math.min(99 - dragState.origY, dragState.origH + dy));
      updateRegion(dragState.id, {
        w_pct: Number(nw.toFixed(2)),
        h_pct: Number(nh.toFixed(2)),
      });
    } else if (dragState.mode === "create") {
      const rx = Math.min(dragState.startX, x);
      const ry = Math.min(dragState.startY, y);
      const rw = Math.max(4, Math.abs(x - dragState.startX));
      const rh = Math.max(4, Math.abs(y - dragState.startY));
      updateRegion(dragState.id, {
        x_pct: Number(rx.toFixed(2)),
        y_pct: Number(ry.toFixed(2)),
        w_pct: Number(rw.toFixed(2)),
        h_pct: Number(rh.toFixed(2)),
        badge_anchor: { x_pct: Number(rx.toFixed(2)), y_pct: Number(Math.max(0, ry - 2).toFixed(2)) },
        tooltip_anchor: {
          x_pct: Number(Math.min(98, rx + rw / 2).toFixed(2)),
          y_pct: Number(Math.min(98, ry + rh).toFixed(2)),
        },
      });
    }
  };

  const handleStageMouseUp = () => {
    setDragState(null);
  };

  const addQuickRegion = () => {
    const newId = `region_${Date.now().toString(36)}`;
    const idx = regions.length;
    const step = discoveredSteps[idx % Math.max(1, discoveredSteps.length)] || "";
    const xp = 10 + (idx % 4) * 20;
    const yp = 14 + Math.floor(idx / 4) * 18;
    const reg: ImageHotspotRegion = {
      id: newId,
      label: step || `ناحیه ${idx + 1}`,
      description: "",
      step_name: step,
      stable_step_id: step || newId,
      shape: drawShape,
      x_pct: Math.min(82, xp),
      y_pct: Math.min(82, yp),
      w_pct: 15,
      h_pct: 11,
      badge_anchor: { x_pct: Math.min(82, xp), y_pct: Math.max(0, Math.min(82, yp) - 2) },
      tooltip_anchor: { x_pct: Math.min(96, xp + 7), y_pct: Math.min(96, yp + 11) },
    };
    setRegions((prev) => [...prev, reg]);
    setSelectedId(newId);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSaveRegions(regions);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="bi-card p-4 space-y-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2" style={{ borderColor: "var(--bi-border)" }}>
        <div>
          <div className="font-bold text-sm flex items-center gap-2">
            <MapPin className="w-4 h-4 text-sky-500" />
            <span>{isFa ? "ویرایشگر نواحی تعاملی تصویر BPMN (حفظ تصویر اصلی)" : "Interactive BPMN Image Hotspot Editor"}</span>
          </div>
          <p className="text-[11px] mt-0.5" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "تصویر اصلی بدون تبدیل خودکار حفظ می‌شود. روی تصویر کادر بکشید یا ناحیه بسازید و هر ناحیه را به گام واقعی داده متصل کنید."
              : "Original diagram image is preserved. Drag on the image to draw hotspot regions and link them to dataset steps."}
          </p>
        </div>

        {!readOnly && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setDrawShape("rect")}
              className={`px-2.5 py-1 rounded border flex items-center gap-1 ${drawShape === "rect" ? "bg-sky-600 text-white border-sky-600" : ""}`}
              style={drawShape === "rect" ? undefined : { borderColor: "var(--bi-border)" }}
            >
              <Square className="w-3.5 h-3.5" />
              مستطیل
            </button>
            <button
              type="button"
              onClick={() => setDrawShape("circle")}
              className={`px-2.5 py-1 rounded border flex items-center gap-1 ${drawShape === "circle" ? "bg-sky-600 text-white border-sky-600" : ""}`}
              style={drawShape === "circle" ? undefined : { borderColor: "var(--bi-border)" }}
            >
              <Circle className="w-3.5 h-3.5" />
              دایره / بیضی
            </button>
            <button
              type="button"
              onClick={addQuickRegion}
              className="px-2.5 py-1 rounded border flex items-center gap-1 font-semibold hover:bg-sky-500/10"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <Plus className="w-3.5 h-3.5" />
              افزودن ناحیه جدید
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="px-3 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5 disabled:opacity-50"
              style={{ background: "var(--bi-primary)" }}
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              ذخیره نواحی و اتصال به گام‌ها
            </button>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Left: Original preserved image + interactive draggable/resizable regions */}
        <div className="lg:col-span-8">
          {imgErr ? (
            <div className="p-6 rounded border border-red-500/40 bg-red-500/10 text-red-500">{imgErr}</div>
          ) : !blobSrc ? (
            <div className="h-72 flex items-center justify-center border rounded" style={{ borderColor: "var(--bi-border)" }}>
              <Loader2 className="w-5 h-5 animate-spin text-sky-500" />
            </div>
          ) : (
            <div
              ref={stageRef}
              onMouseDown={handleStageMouseDown}
              onMouseMove={handleStageMouseMove}
              onMouseUp={handleStageMouseUp}
              onMouseLeave={handleStageMouseUp}
              className={`relative w-full select-none rounded-xl overflow-hidden border bg-white ${
                anchorPickMode !== "none" ? "cursor-crosshair" : "cursor-crosshair"
              }`}
              style={{ borderColor: "var(--bi-border)" }}
            >
              <img
                src={blobSrc}
                alt="BPMN Original Image"
                draggable={false}
                className="w-full h-auto block pointer-events-none"
              />

              {regions.map((r) => {
                const isSel = r.id === selectedId;
                return (
                  <React.Fragment key={r.id}>
                    <div
                      data-region-role="box"
                      onMouseDown={(e) => {
                        e.stopPropagation();
                        setSelectedId(r.id);
                        if (readOnly || anchorPickMode !== "none") return;
                        const { x, y } = pctFromPointer(e.clientX, e.clientY);
                        setDragState({
                          mode: "move",
                          id: r.id,
                          startX: x,
                          startY: y,
                          origX: r.x_pct,
                          origY: r.y_pct,
                          origW: r.w_pct,
                          origH: r.h_pct,
                        });
                      }}
                      className={`absolute transition-colors ${
                        r.shape === "circle" ? "rounded-full" : "rounded-lg"
                      } ${
                        isSel
                          ? "border-2 border-blue-600 bg-blue-500/20 ring-2 ring-blue-400/50"
                          : "border-2 border-emerald-600/80 bg-emerald-500/10 hover:bg-emerald-500/20"
                      } cursor-move`}
                      style={{
                        left: `${r.x_pct}%`,
                        top: `${r.y_pct}%`,
                        width: `${r.w_pct}%`,
                        height: `${r.h_pct}%`,
                      }}
                    >
                      <div
                        data-region-role="label"
                        className="absolute -top-5 start-0 px-1.5 py-0.5 rounded text-[10px] font-bold bg-slate-900 text-white whitespace-nowrap shadow pointer-events-none"
                      >
                        {r.label || r.step_name || r.id}
                      </div>

                      {!readOnly && isSel && (
                        <div
                          data-region-role="resize"
                          onMouseDown={(e) => {
                            e.stopPropagation();
                            const { x, y } = pctFromPointer(e.clientX, e.clientY);
                            setDragState({
                              mode: "resize",
                              id: r.id,
                              startX: x,
                              startY: y,
                              origX: r.x_pct,
                              origY: r.y_pct,
                              origW: r.w_pct,
                              origH: r.h_pct,
                            });
                          }}
                          className="absolute -bottom-1.5 -end-1.5 w-3.5 h-3.5 rounded-full bg-blue-600 border-2 border-white cursor-nwse-resize shadow"
                          title="تغییر اندازه ناحیه"
                        />
                      )}
                    </div>

                    {isSel && r.badge_anchor && (
                      <div
                        className="absolute w-3 h-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-amber-500 border-2 border-white shadow pointer-events-none"
                        style={{ left: `${r.badge_anchor.x_pct}%`, top: `${r.badge_anchor.y_pct}%` }}
                        title="نقطه اتصال نشان KPI"
                      />
                    )}
                    {isSel && r.tooltip_anchor && (
                      <div
                        className="absolute w-3 h-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-violet-600 border-2 border-white shadow pointer-events-none"
                        style={{ left: `${r.tooltip_anchor.x_pct}%`, top: `${r.tooltip_anchor.y_pct}%` }}
                        title="نقطه لنگر Tooltip"
                      />
                    )}
                  </React.Fragment>
                );
              })}
            </div>
          )}
        </div>

        {/* Right: Selected Hotspot Properties + Region List */}
        <div className="lg:col-span-4 space-y-3">
          {selectedRegion ? (
            <div className="p-3 rounded-xl border space-y-2.5" style={{ borderColor: "var(--bi-border)", background: "var(--bi-surface)" }}>
              <div className="flex items-center justify-between">
                <span className="font-bold flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-blue-600" />
                  تنظیمات ناحیه انتخاب‌شده
                </span>
                {!readOnly && (
                  <button
                    type="button"
                    onClick={() => {
                      setRegions((prev) => prev.filter((x) => x.id !== selectedRegion.id));
                      setSelectedId(null);
                    }}
                    className="p-1 rounded text-red-500 hover:bg-red-500/10"
                    title="حذف ناحیه"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              <div>
                <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>عنوان نمایشی روی تصویر</label>
                <input
                  value={selectedRegion.label}
                  disabled={readOnly}
                  onChange={(e) => updateRegion(selectedRegion.id, { label: e.target.value })}
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>

              <div>
                <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>اتصال به گام واقعی دیتاست</label>
                <select
                  value={selectedRegion.step_name}
                  disabled={readOnly}
                  onChange={(e) => {
                    const st = e.target.value;
                    updateRegion(selectedRegion.id, {
                      step_name: st,
                      stable_step_id: st || selectedRegion.id,
                      label: selectedRegion.label || st,
                    });
                  }}
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="">— انتخاب گام دیتاست —</option>
                  {discoveredSteps.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
                {discoveredSteps.length === 0 && (
                  <input
                    value={selectedRegion.step_name}
                    disabled={readOnly}
                    onChange={(e) => updateRegion(selectedRegion.id, { step_name: e.target.value, stable_step_id: e.target.value })}
                    placeholder="نام گام در دیتاست..."
                    className="w-full mt-1.5 px-2.5 py-1.5 rounded border bg-transparent text-xs"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                )}
              </div>

              <div>
                <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>توضیح گام (نمایش در Tooltip)</label>
                <textarea
                  rows={2}
                  value={selectedRegion.description}
                  disabled={readOnly}
                  onChange={(e) => updateRegion(selectedRegion.id, { description: e.target.value })}
                  placeholder="توضیحات راهنما و مسئولیت گام..."
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[10px] mb-1" style={{ color: "var(--bi-muted)" }}>شکل ناحیه</label>
                  <select
                    value={selectedRegion.shape}
                    disabled={readOnly}
                    onChange={(e) => updateRegion(selectedRegion.id, { shape: e.target.value === "circle" ? "circle" : "rect" })}
                    className="w-full px-2 py-1 rounded border bg-transparent text-[11px]"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="rect">مستطیل</option>
                    <option value="circle">دایره / بیضی</option>
                  </select>
                </div>
                <div className="text-[10px] flex flex-col justify-end" style={{ color: "var(--bi-muted)" }}>
                  <span>X: {selectedRegion.x_pct}% · Y: {selectedRegion.y_pct}%</span>
                  <span>W: {selectedRegion.w_pct}% · H: {selectedRegion.h_pct}%</span>
                </div>
              </div>

              {!readOnly && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  <button
                    type="button"
                    onClick={() => setAnchorPickMode(anchorPickMode === "badge" ? "none" : "badge")}
                    className={`px-2 py-1 rounded border text-[10px] flex items-center gap-1 ${
                      anchorPickMode === "badge" ? "bg-amber-500 text-white border-amber-500" : ""
                    }`}
                    style={anchorPickMode === "badge" ? undefined : { borderColor: "var(--bi-border)" }}
                  >
                    <Crosshair className="w-3 h-3" />
                    تعیین محل نشان KPI روی تصویر
                  </button>
                  <button
                    type="button"
                    onClick={() => setAnchorPickMode(anchorPickMode === "tooltip" ? "none" : "tooltip")}
                    className={`px-2 py-1 rounded border text-[10px] flex items-center gap-1 ${
                      anchorPickMode === "tooltip" ? "bg-violet-600 text-white border-violet-600" : ""
                    }`}
                    style={anchorPickMode === "tooltip" ? undefined : { borderColor: "var(--bi-border)" }}
                  >
                    <Crosshair className="w-3 h-3" />
                    تعیین لنگر Tooltip
                  </button>
                </div>
              )}
              {anchorPickMode !== "none" && (
                <div className="text-[10px] text-amber-600 font-semibold">
                  اکنون روی نقطه دلخواه داخل تصویر کلیک کنید...
                </div>
              )}
            </div>
          ) : (
            <div className="p-4 rounded-xl border text-center" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
              روی تصویر بکشید یا دکمه «افزودن ناحیه جدید» را بزنید تا ناحیه قابل کلیک ساخته شود.
            </div>
          )}

          <div className="p-3 rounded-xl border space-y-1.5 max-h-60 overflow-y-auto" style={{ borderColor: "var(--bi-border)" }}>
            <div className="font-bold text-[11px]">نواحی تعریف‌شده ({regions.length})</div>
            {regions.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => setSelectedId(r.id)}
                className={`w-full text-start px-2.5 py-1.5 rounded-lg border flex items-center justify-between text-[11px] ${
                  r.id === selectedId ? "border-blue-600 bg-blue-500/10 font-bold" : ""
                }`}
                style={r.id === selectedId ? undefined : { borderColor: "var(--bi-border)" }}
              >
                <span className="truncate">{r.label || r.step_name || r.id}</span>
                <span className="text-[10px] opacity-75 truncate ms-2">{r.step_name || "بدون اتصال"}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
