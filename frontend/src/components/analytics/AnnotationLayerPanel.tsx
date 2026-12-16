"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Edit3, Layers, Plus, RotateCcw, ShieldCheck, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import { buildAriaProps, parseApiFieldErrors } from "@/lib/formValidation";

interface Props {
  domain: "process_intel" | "security_log";
  targetRefId: string;
  onChanged?: () => void;
}

export default function AnnotationLayerPanel({ domain, targetRefId, onChanged }: Props) {
  const { locale, showToast } = useBi();
  const isFa = locale === "fa";

  const [layers, setLayers] = useState<any[]>([]);
  const [layerType, setLayerType] = useState(domain === "process_intel" ? "hypothesis" : "soc_annotation");
  const [title, setTitle] = useState("");
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [formErr, setFormErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [approveId, setApproveId] = useState<string | null>(null);
  const [evidenceText, setEvidenceText] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editReason, setEditReason] = useState("");
  const [editNote, setEditNote] = useState("");

  const loadLayers = async () => {
    if (!targetRefId) return;
    try {
      const rows = await apiFetch<any[]>(
        `/processes/annotations?domain=${encodeURIComponent(domain)}&target_ref_id=${encodeURIComponent(targetRefId)}&include_reverted=true`
      );
      setLayers(rows);
    } catch {
      // ignore if restricted
    }
  };

  useEffect(() => {
    loadLayers();
  }, [domain, targetRefId]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr(null);
    if (title.trim().length < 2) {
      setFormErr(isFa ? "عنوان لایه تحلیلی الزامی است." : "Title is required.");
      return;
    }
    if (reason.trim().length < 3) {
      setFormErr(isFa ? "ثبت دلیل (Reason) تغییر تحلیلی الزامی است." : "Reason is required.");
      return;
    }
    setBusy(true);
    try {
      await apiFetch("/processes/annotations", {
        method: "POST",
        body: JSON.stringify({
          domain,
          target_ref_id: targetRefId,
          layer_type: layerType,
          title: title.trim(),
          reason: reason.trim(),
          payload: { note: notes.trim(), correlation_only: true },
        }),
      });
      setTitle("");
      setReason("");
      setNotes("");
      await loadLayers();
      onChanged?.();
      showToast(isFa ? "لایه تحلیلی جدید بدون تغییر داده خام ثبت شد." : "Analytical overlay saved.");
    } catch (err: any) {
      setFormErr(parseApiFieldErrors(err).summary);
    } finally {
      setBusy(false);
    }
  };

  const handleApproveCausation = async (id: string) => {
    if (evidenceText.trim().length < 5) {
      showToast(isFa ? "شواهد و مستندات برای تایید علیت الزامی است (حداقل ۵ کاراکتر)." : "Evidence required (5+ chars).");
      return;
    }
    try {
      await apiFetch(`/processes/annotations/${id}/approve-causation`, {
        method: "POST",
        body: JSON.stringify({ approval_evidence: evidenceText.trim() }),
      });
      setApproveId(null);
      setEvidenceText("");
      await loadLayers();
      onChanged?.();
      showToast(isFa ? "علیت با استناد به شواهد تایید شد." : "Causation approved with evidence.");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSaveEdit = async (id: string) => {
    if (editTitle.trim().length < 2) {
      showToast(isFa ? "عنوان لایه تحلیلی الزامی است." : "Title is required.");
      return;
    }
    if (editReason.trim().length < 3) {
      showToast(isFa ? "ثبت دلیل ویرایش الزامی است (حداقل ۳ کاراکتر)." : "Edit reason required.");
      return;
    }
    setBusy(true);
    try {
      await apiFetch(`/processes/annotations/${id}`, {
        method: "PUT",
        body: JSON.stringify({
          title: editTitle.trim(),
          reason: editReason.trim(),
          payload: { note: editNote.trim(), correlation_only: true },
        }),
      });
      setEditingId(null);
      await loadLayers();
      onChanged?.();
      showToast(isFa ? "نسخه جدید لایه تحلیلی با حفظ تاریخچه قبلی ثبت شد." : "New annotation version saved.");
    } catch (err: any) {
      showToast(err?.message || "خطا در ویرایش لایه تحلیلی");
    } finally {
      setBusy(false);
    }
  };

  const handleRevert = async (id: string) => {
    try {
      await apiFetch(`/processes/annotations/${id}/revert`, {
        method: "POST",
        body: JSON.stringify({ reason: "بازگشت تک‌کلیکی به وضعیت قبلی" }),
      });
      await loadLayers();
      onChanged?.();
      showToast(isFa ? "تغییر تحلیلی به حالت قبل بازگردانده شد (داده خام محفوظ است)." : "Reverted overlay.");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const typeOptions =
    domain === "process_intel"
      ? [
          { value: "hypothesis", label: isFa ? "فرضیه آماری (همبستگی)" : "Statistical Hypothesis" },
          { value: "causation_claim", label: isFa ? "ادعای علیت (نیازمند شواهد)" : "Causation Claim" },
          { value: "path_override", label: isFa ? "اصلاح/یادداشت مسیر" : "Path Override" },
          { value: "deviation_mark", label: isFa ? "علامت‌گذاری انحراف" : "Deviation Mark" },
          { value: "bottleneck_override", label: isFa ? "تفسیر گلوگاه" : "Bottleneck Override" },
        ]
      : [
          { value: "soc_annotation", label: isFa ? "یادداشت تحلیل‌گر SOC" : "SOC Analyst Annotation" },
          { value: "false_positive_mark", label: isFa ? "علامت‌گذاری مثبت کاذب (False Positive)" : "False Positive Mark" },
          { value: "incident_link_hypothesis", label: isFa ? "فرضیه ارتباط با رخداد" : "Incident Link Hypothesis" },
          { value: "causation_claim", label: isFa ? "تعیین علت ریشه‌ای (نیازمند شواهد)" : "Root Cause Claim" },
        ];

  return (
    <div className="bi-card p-4 space-y-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-bold text-sm flex items-center gap-2">
            <Layers className="w-4 h-4" style={{ color: "var(--bi-primary)" }} />
            {isFa ? "لایه تحلیلی و حاشیه‌نویسی غیرمخرب (Raw Data Immutability)" : "Non-Destructive Analytical Annotation Layer"}
          </h3>
          <p className="text-[11px] mt-0.5" style={{ color: "var(--bi-muted)" }}>
            {isFa
              ? "داده‌های خام هرگز تغییر نمی‌کنند؛ تمام فرضیه‌ها، اصلاحات مسیر و علت‌های تاییدشده با تاریخچه نسخه و بازگشت تک‌کلیکی نگهداری می‌شوند."
              : "Raw source records are immutable; overlays store hypotheses, overrides & evidence-backed causations with one-click revert."}
          </p>
        </div>
      </div>

      <form onSubmit={handleCreate} className="grid grid-cols-1 md:grid-cols-12 gap-2.5 items-end p-3 rounded-lg border" style={{ borderColor: "var(--bi-border)" }}>
        <div className="md:col-span-3">
          <label className="block font-semibold mb-1">{isFa ? "نوع لایه" : "Layer Type"}</label>
          <select
            value={layerType}
            onChange={(e) => setLayerType(e.target.value)}
            className="w-full px-2 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          >
            {typeOptions.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <div className="md:col-span-3">
          <label className="block font-semibold mb-1">{isFa ? "عنوان" : "Title"}</label>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={isFa ? "مثلاً: کندی تایید در شیفت عصر" : "Title..."}
            {...buildAriaProps("ann-title", formErr || undefined)}
            className="w-full px-2.5 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          />
        </div>
        <div className="md:col-span-4">
          <label className="block font-semibold mb-1">{isFa ? "دلیل ثبت (الزامی)" : "Mandatory Reason"}</label>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={isFa ? "توضیح مستند دلیل تحلیل..." : "Reason for annotation..."}
            className="w-full px-2.5 py-1.5 rounded border bg-transparent"
            style={{ borderColor: "var(--bi-border)" }}
          />
        </div>
        <div className="md:col-span-2">
          <button
            type="submit"
            disabled={busy}
            className="w-full px-3 py-1.5 rounded-lg text-white font-semibold flex items-center justify-center gap-1"
            style={{ background: "var(--bi-primary)" }}
          >
            <Plus className="w-3.5 h-3.5" />
            {busy ? "..." : isFa ? "ثبت لایه" : "Add Overlay"}
          </button>
        </div>
        {formErr && (
          <div id="ann-title-error" className="md:col-span-12 text-red-500 text-[11px]">
            {formErr}
          </div>
        )}
      </form>

      <div className="space-y-2 max-h-72 overflow-auto">
        {layers.length === 0 && (
          <div className="text-center py-4 text-[11px]" style={{ color: "var(--bi-muted)" }}>
            {isFa ? "هنوز لایه تحلیلی برای این مورد ثبت نشده است." : "No annotations recorded yet."}
          </div>
        )}
        {layers.map((l) => (
          <div
            key={l.id}
            className={`p-3 rounded-lg border space-y-1.5 ${l.status === "reverted" ? "opacity-50" : ""}`}
            style={{ borderColor: "var(--bi-border)" }}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-500/15">v{l.version_number}</span>
                <span className="font-bold">{l.title}</span>
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-600">{l.layer_type}</span>
                {l.status === "superseded" && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-500/15 text-slate-500">
                    {isFa ? "جایگزین‌شده با نسخه جدید" : "Superseded"}
                  </span>
                )}
                {l.status === "reverted" && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-red-500/15 text-red-500">
                    {isFa ? "بازگشت‌داده‌شده" : "Reverted"}
                  </span>
                )}
                {l.is_approved_causation ? (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-600 font-semibold flex items-center gap-1">
                    <ShieldCheck className="w-3 h-3" />
                    {isFa ? "علیت تاییدشده با شواهد" : "Approved Causation"}
                  </span>
                ) : (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-600 flex items-center gap-1">
                    <AlertCircle className="w-3 h-3" />
                    {isFa ? "همبستگی / فرضیه آماری" : "Correlation / Hypothesis Only"}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {l.status === "active" && !l.is_approved_causation && (
                  <button
                    type="button"
                    onClick={() => setApproveId(approveId === l.id ? null : l.id)}
                    className="px-2 py-1 rounded border text-[11px] font-medium text-emerald-600 border-emerald-500/40"
                  >
                    {isFa ? "تایید علیت با شواهد" : "Approve Causation"}
                  </button>
                )}
                {l.status === "active" && (
                  <button
                    type="button"
                    onClick={() => {
                      if (editingId === l.id) {
                        setEditingId(null);
                      } else {
                        setEditingId(l.id);
                        setEditTitle(l.title || "");
                        setEditReason(l.reason || "");
                        setEditNote(String(l.payload?.note || ""));
                      }
                    }}
                    className="px-2 py-1 rounded border text-[11px] flex items-center gap-1"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <Edit3 className="w-3 h-3" />
                    {isFa ? "ویرایش نسخه‌ای" : "Edit"}
                  </button>
                )}
                {l.status === "active" && (
                  <button
                    type="button"
                    onClick={() => handleRevert(l.id)}
                    className="px-2 py-1 rounded border text-[11px] flex items-center gap-1"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <RotateCcw className="w-3 h-3" />
                    {isFa ? "بازگشت (Revert)" : "Revert"}
                  </button>
                )}
              </div>
            </div>
            <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
              {isFa ? "دلیل:" : "Reason:"} {l.reason}
              {l.payload?.note ? ` · ${isFa ? "یادداشت:" : "Note:"} ${l.payload.note}` : ""}
              {l.approval_evidence ? ` · ${isFa ? "شواهد:" : "Evidence:"} ${l.approval_evidence}` : ""}
            </div>
            {editingId === l.id && (
              <div className="grid grid-cols-1 md:grid-cols-12 gap-2 pt-2 border-t" style={{ borderColor: "var(--bi-border)" }}>
                <input
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  placeholder={isFa ? "عنوان جدید" : "New title"}
                  className="md:col-span-4 px-2 py-1 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <input
                  value={editReason}
                  onChange={(e) => setEditReason(e.target.value)}
                  placeholder={isFa ? "دلیل ویرایش (الزامی)" : "Edit reason"}
                  className="md:col-span-4 px-2 py-1 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <input
                  value={editNote}
                  onChange={(e) => setEditNote(e.target.value)}
                  placeholder={isFa ? "یادداشت تحلیلی" : "Note"}
                  className="md:col-span-2 px-2 py-1 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <div className="md:col-span-2 flex gap-1 justify-end">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleSaveEdit(l.id)}
                    className="px-2.5 py-1 rounded text-white font-semibold"
                    style={{ background: "var(--bi-primary)" }}
                  >
                    {isFa ? "ثبت نسخه" : "Save"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditingId(null)}
                    className="p-1 rounded border"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
            {approveId === l.id && (
              <div className="flex gap-2 pt-1">
                <input
                  value={evidenceText}
                  onChange={(e) => setEvidenceText(e.target.value)}
                  placeholder={isFa ? "لینک گزارش ممیزی، شماره تیکت یا مستندات علیت..." : "Evidence documentation..."}
                  className="flex-1 px-2.5 py-1 rounded border bg-transparent text-xs"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <button
                  type="button"
                  onClick={() => handleApproveCausation(l.id)}
                  className="px-3 py-1 rounded bg-emerald-600 text-white font-semibold flex items-center gap-1"
                >
                  <CheckCircle2 className="w-3 h-3" />
                  {isFa ? "ثبت تایید" : "Confirm"}
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
