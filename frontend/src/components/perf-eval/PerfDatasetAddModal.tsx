"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, Database, FileSpreadsheet, Layers, Plus, UploadCloud, X } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";

interface Props {
  open: boolean;
  onClose: () => void;
  onDatasetAdded: (datasetId: string) => void;
  allOrgDatasets?: Array<{
    id: string;
    name: string;
    warehouse_table: string;
    row_count: number;
    perf_enabled?: boolean;
  }>;
}

export default function PerfDatasetAddModal({
  open,
  onClose,
  onDatasetAdded,
  allOrgDatasets = [],
}: Props) {
  const { locale, showToast, bumpDataRevision } = useBi();
  const isFa = locale === "fa";

  const [tab, setTab] = useState<"upload" | "attach">("upload");
  const [file, setFile] = useState<File | null>(null);
  const [datasetName, setDatasetName] = useState("");
  const [sheetName, setSheetName] = useState("");
  const [hasHeader, setHasHeader] = useState(true);
  const [deduplicate, setDeduplicate] = useState(false);
  const [uploading, setUploading] = useState(false);

  const [orgDatasets, setOrgDatasets] = useState<any[]>(allOrgDatasets);
  const [selectedExistingId, setSelectedExistingId] = useState("");
  const [attaching, setAttaching] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (allOrgDatasets.length > 0) {
      setOrgDatasets(allOrgDatasets);
    }
    apiFetch<{ available_datasets?: any[]; all_datasets?: any[] }>("/performance-evaluation/datasets")
      .then((res) => {
        if (Array.isArray(res?.all_datasets)) {
          setOrgDatasets(res.all_datasets);
          const firstUnlinked = res.all_datasets.find((d) => !d.perf_enabled);
          if (firstUnlinked) setSelectedExistingId(firstUnlinked.id);
          else if (res.all_datasets[0]) setSelectedExistingId(res.all_datasets[0].id);
        }
      })
      .catch(() => {
        apiFetch<any[]>("/datasets")
          .then((list) => {
            setOrgDatasets(list || []);
            if (list?.[0]) setSelectedExistingId(list[0].id);
          })
          .catch(() => {});
      });
  }, [open, allOrgDatasets]);

  if (!open) return null;

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      showToast(isFa ? "لطفاً ابتدا یک فایل اکسل یا CSV انتخاب کنید." : "Select a file first.");
      return;
    }
    const cleanName = datasetName.trim() || file.name.replace(/\.[^.]+$/, "");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("dataset_name", cleanName);
    if (sheetName.trim()) fd.append("sheet_name", sheetName.trim());
    fd.append("has_header", String(hasHeader));
    fd.append("deduplicate", String(deduplicate));

    setUploading(true);
    try {
      const res: any = await apiFetch("/performance-evaluation/datasets/import", {
        method: "POST",
        body: fd,
      });
      const newId = res?.dataset_id || res?.dataset?.id;
      showToast(
        isFa
          ? `دیتاست «${cleanName}» با موفقیت وارد شد و به ارزیابی عملکرد متصل گردید.`
          : `Dataset "${cleanName}" imported and attached to Performance Evaluation.`
      );
      bumpDataRevision();
      setFile(null);
      setDatasetName("");
      setSheetName("");
      if (newId) onDatasetAdded(newId);
      onClose();
    } catch (err: any) {
      showToast(err?.message || (isFa ? "خطا در آپلود و ثبت دیتاست" : "Dataset import failed"));
    } finally {
      setUploading(false);
    }
  };

  const handleAttachExisting = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedExistingId) return;
    setAttaching(true);
    try {
      const res: any = await apiFetch("/performance-evaluation/datasets/attach", {
        method: "POST",
        body: JSON.stringify({ dataset_id: selectedExistingId }),
      });
      showToast(
        isFa
          ? `دیتاست «${res?.dataset?.name || ""}» به بخش ارزیابی عملکرد اضافه شد.`
          : `Dataset attached to Performance Evaluation.`
      );
      bumpDataRevision();
      onDatasetAdded(selectedExistingId);
      onClose();
    } catch (err: any) {
      showToast(err?.message || (isFa ? "خطا در اتصال دیتاست" : "Failed to attach dataset"));
    } finally {
      setAttaching(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-[130] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4"
    >
      <div className="bi-card max-w-lg w-full p-5 space-y-4 shadow-2xl">
        <div className="flex items-center justify-between border-b pb-3" style={{ borderColor: "var(--bi-border)" }}>
          <h3 className="text-sm font-bold flex items-center gap-2">
            <Database className="w-4 h-4 text-emerald-500" />
            {isFa ? "افزودن دیتاست جدید به ارزیابی عملکرد" : "Add Dataset to Performance Evaluation"}
          </h3>
          <button type="button" onClick={onClose} className="p-1 rounded-lg hover:bg-slate-500/10">
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Mode Tabs */}
        <div className="flex gap-2 text-xs">
          <button
            type="button"
            onClick={() => setTab("upload")}
            className={`flex-1 py-2 px-3 rounded-lg border font-semibold flex items-center justify-center gap-1.5 transition ${
              tab === "upload" ? "bg-blue-600 text-white border-blue-600" : ""
            }`}
            style={tab !== "upload" ? { borderColor: "var(--bi-border)" } : undefined}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            {isFa ? "آپلود فایل جدید (اکسل / CSV)" : "Upload New File (Excel/CSV)"}
          </button>
          <button
            type="button"
            onClick={() => setTab("attach")}
            className={`flex-1 py-2 px-3 rounded-lg border font-semibold flex items-center justify-center gap-1.5 transition ${
              tab === "attach" ? "bg-blue-600 text-white border-blue-600" : ""
            }`}
            style={tab !== "attach" ? { borderColor: "var(--bi-border)" } : undefined}
          >
            <Layers className="w-3.5 h-3.5" />
            {isFa ? `انتخاب از دیتاست‌های سازمان (${orgDatasets.length})` : `Select Existing Dataset (${orgDatasets.length})`}
          </button>
        </div>

        {tab === "upload" ? (
          <form onSubmit={handleUploadSubmit} className="space-y-3 text-xs">
            <div
              className="border-2 border-dashed rounded-xl p-4 text-center space-y-2"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <UploadCloud className="w-7 h-7 mx-auto opacity-60" />
              <div className="font-semibold">
                {isFa
                  ? "فایل رویدادهای کارتابل یا عملکرد (xlsx / xls / csv / json) را انتخاب کنید"
                  : "Select Excel, CSV, or JSON event log file"}
              </div>
              <input
                type="file"
                accept=".xlsx,.xls,.csv,.tsv,.json,.jsonl"
                onChange={(e) => {
                  const f = e.target.files?.[0] || null;
                  setFile(f);
                  if (f && !datasetName) {
                    setDatasetName(f.name.replace(/\.[^.]+$/, ""));
                  }
                }}
                className="text-xs mx-auto"
                required
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div>
                <label className="block text-[11px] font-semibold mb-1">
                  {isFa ? "نام دیتاست *" : "Dataset Name *"}
                </label>
                <input
                  value={datasetName}
                  onChange={(e) => setDatasetName(e.target.value)}
                  placeholder={isFa ? "مثلاً: عملکرد کارتابل ۱۴۰۵" : "Performance Log 2026"}
                  className="w-full px-3 py-2 rounded-lg border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                  required
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold mb-1">
                  {isFa ? "نام شیت اکسل (اختیاری)" : "Excel Sheet Name (Optional)"}
                </label>
                <input
                  value={sheetName}
                  onChange={(e) => setSheetName(e.target.value)}
                  placeholder={isFa ? "پیش‌فرض: شیت اول" : "Default: First sheet"}
                  className="w-full px-3 py-2 rounded-lg border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4 text-[11px]">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={hasHeader} onChange={(e) => setHasHeader(e.target.checked)} />
                <span>{isFa ? "سطر اول سرستون است" : "First row is header"}</span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={deduplicate} onChange={(e) => setDeduplicate(e.target.checked)} />
                <span>{isFa ? "حذف ردیف‌های دقیقاً تکراری" : "Deduplicate exact rows"}</span>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="px-3.5 py-2 rounded-lg border font-semibold"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {isFa ? "انصراف" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={uploading}
                className="px-4 py-2 rounded-lg text-white font-semibold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 inline-flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                {uploading ? (isFa ? "در حال ورود و تحلیل..." : "Importing...") : (isFa ? "ورود و فعال‌سازی در ارزیابی عملکرد" : "Import & Activate")}
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleAttachExisting} className="space-y-3 text-xs">
            <div>
              <label className="block text-[11px] font-semibold mb-1.5">
                {isFa ? "انتخاب از دیتاست‌های انبار داده سازمان:" : "Choose an existing organization dataset:"}
              </label>
              <select
                value={selectedExistingId}
                onChange={(e) => setSelectedExistingId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border bg-transparent"
                style={{ borderColor: "var(--bi-border)" }}
                required
              >
                {orgDatasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({Number(d.row_count || 0).toLocaleString(isFa ? "fa-IR" : "en-US")} ردیف)
                    {d.perf_enabled ? " — متصل" : ""}
                  </option>
                ))}
              </select>
            </div>

            <div
              className="p-2.5 rounded-lg border text-[11px] flex items-start gap-2"
              style={{ borderColor: "var(--bi-border)", background: "rgba(16,185,129,0.06)" }}
            >
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
              <span>
                {isFa
                  ? "پس از اتصال، نگاشت ستون‌های پرونده، زمان ورود، واحد/معاونت و اقدام‌کننده به‌صورت خودکار تشخیص داده می‌شود و در صورت نیاز در بخش «تنظیمات» قابل ویرایش است."
                  : "Column mappings are auto-detected immediately and can be fine-tuned in Performance Settings."}
              </span>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="px-3.5 py-2 rounded-lg border font-semibold"
                style={{ borderColor: "var(--bi-border)" }}
              >
                {isFa ? "انصراف" : "Cancel"}
              </button>
              <button
                type="submit"
                disabled={attaching || !selectedExistingId}
                className="px-4 py-2 rounded-lg text-white font-semibold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 inline-flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                {attaching ? (isFa ? "در حال اتصال..." : "Attaching...") : (isFa ? "افزودن به ارزیابی عملکرد" : "Attach Dataset")}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
