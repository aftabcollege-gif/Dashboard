"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Copy,
  Database,
  FileImage,
  FileUp,
  GitBranch,
  GitCompare,
  History,
  Link2,
  Play,
  Plus,
  Rocket,
  Sliders,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import BpmnModelerCanvas from "@/components/bpmn/BpmnModelerCanvas";
import ImageHotspotEditor, { ImageHotspotRegion } from "@/components/bpmn/ImageHotspotEditor";
import { apiFetch, getStoredToken } from "@/lib/api";
import { useBi } from "@/lib/context";
import { buildAriaProps, parseApiFieldErrors, validateFormulaSyntaxClient } from "@/lib/formValidation";

export default function ProcessStudioPage() {
  const { locale, showToast } = useBi();
  const isFa = locale === "fa";

  const [activeTab, setActiveTab] = useState<"designer" | "image_extract" | "mapping_rules">("designer");
  const [processes, setProcesses] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [detail, setDetail] = useState<any | null>(null);
  const [selectedVersionId, setSelectedVersionId] = useState<string>("");
  const [versionXml, setVersionXml] = useState<string>("");
  const [versionEditable, setVersionEditable] = useState<boolean>(false);
  const [versionWarnings, setVersionWarnings] = useState<string[]>([]);
  const [versionErrors, setVersionErrors] = useState<string[]>([]);
  const [versionIssues, setVersionIssues] = useState<any[]>([]);
  const [versionMode, setVersionMode] = useState<"bpmn_xml" | "xml_imported" | "image_overlay">("bpmn_xml");
  const [versionImageUrl, setVersionImageUrl] = useState<string>("");
  const [versionImageRegions, setVersionImageRegions] = useState<ImageHotspotRegion[]>([]);
  const [discoveredSteps, setDiscoveredSteps] = useState<string[]>([]);
  const [studioDirty, setStudioDirty] = useState(false);
  const [boundDatasetId, setBoundDatasetId] = useState<string>("");
  const [boundProcessName, setBoundProcessName] = useState<string>("");
  const [xmlUploadBusy, setXmlUploadBusy] = useState(false);
  const [xmlUploadErr, setXmlUploadErr] = useState<string | null>(null);
  const xmlInputRef = React.useRef<HTMLInputElement | null>(null);
  const imgOverlayInputRef = React.useRef<HTMLInputElement | null>(null);
  const [diffResult, setDiffResult] = useState<any | null>(null);
  const [diffTargetVerId, setDiffTargetVerId] = useState<string>("");

  // Create process modal
  const [showNewModal, setShowNewModal] = useState(false);
  const [newName, setNewName] = useState("");
  const [newCategory, setNewCategory] = useState("عملیاتی");
  const [newDesc, setNewDesc] = useState("");
  const [newErr, setNewErr] = useState<string | null>(null);
  const [creatingProc, setCreatingProc] = useState(false);

  // Image-to-BPMN pipeline state
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [langHint, setLangHint] = useState("fa+en");
  const [providerMode, setProviderMode] = useState("local_cv_ocr");
  const [pdfPage, setPdfPage] = useState(1);
  const [contrastBoost, setContrastBoost] = useState(true);
  const [denoise, setDenoise] = useState(true);
  const [binarize, setBinarize] = useState(true);
  const [extractBusy, setExtractBusy] = useState(false);
  const [extractJob, setExtractJob] = useState<any | null>(null);
  const [extractElements, setExtractElements] = useState<any[]>([]);
  const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
  const [applyProcName, setApplyProcName] = useState("");
  const [applyTargetProcId, setApplyTargetProcId] = useState("");
  const [applyBusy, setApplyBusy] = useState(false);
  const [bgJobId, setBgJobId] = useState<string | null>(null);

  // Step mapping & dynamic bottleneck AST rule state
  const [datasets, setDatasets] = useState<any[]>([]);
  const [dataSources, setDataSources] = useState<any[]>([]);
  const [linkSourceMode, setLinkSourceMode] = useState<"offline_dataset" | "external_db">("offline_dataset");
  const [linkDatasetId, setLinkDatasetId] = useState("");
  const [extDataSourceId, setExtDataSourceId] = useState("");
  const [extTableName, setExtTableName] = useState("");
  const [extSqlQuery, setExtSqlQuery] = useState("");
  const [extInspectResult, setExtInspectResult] = useState<any | null>(null);
  const [colActivity, setColActivity] = useState("step_name");
  const [colCase, setColCase] = useState("request_id");
  const [colWait, setColWait] = useState("wait_hours");
  const [colSla, setColSla] = useState("sla_hours");
  const [colActor, setColActor] = useState("assignee_name");
  const [colStatus, setColStatus] = useState("status");
  const [mappingData, setMappingData] = useState<any | null>(null);
  const [editedMappings, setEditedMappings] = useState<any[]>([]);
  const [mappingBusy, setMappingBusy] = useState(false);

  const [ruleName, setRuleName] = useState("فرمول امتیاز گلوگاه سازمانی");
  const [ruleFormula, setRuleFormula] = useState(
    "0.30 * min(100, avg_wait * 2.5) + 0.25 * sla_breach_pct + 0.20 * min(100, pending_count * 2) + 0.25 * flow_share"
  );
  const [ruleWarn, setRuleWarn] = useState(45);
  const [ruleCrit, setRuleCrit] = useState(78);
  const [rulePreview, setRulePreview] = useState<any | null>(null);
  const [ruleError, setRuleError] = useState<string | null>(null);
  const [ruleBusy, setRuleBusy] = useState(false);

  const loadProcesses = async (preferId?: string) => {
    try {
      const list = await apiFetch<any[]>("/processes");
      setProcesses(list);
      const target = preferId || selectedId || list[0]?.id || "";
      if (target) setSelectedId(target);
    } catch {
      // ignore if restricted
    }
  };

  const loadDatasets = async () => {
    try {
      const [ds, srcs] = await Promise.all([
        apiFetch<any[]>("/datasets").catch(() => []),
        apiFetch<any[]>("/data-sources").catch(() => []),
      ]);
      setDatasets(ds || []);
      setDataSources(srcs || []);
      if (ds?.[0] && !linkDatasetId) setLinkDatasetId(ds[0].id);
      if (srcs?.[0] && !extDataSourceId) setExtDataSourceId(srcs[0].id);
    } catch {
      // ignore
    }
  };

  const detailReqSeqRef = useRef(0);

  const loadDetail = async (procId: string) => {
    if (!procId) return;
    const reqSeq = ++detailReqSeqRef.current;
    try {
      const d = await apiFetch<any>(`/processes/${procId}`);
      if (reqSeq !== detailReqSeqRef.current) return;
      setDetail(d);
      if (d.active_version) {
        setSelectedVersionId(d.active_version.id);
        setVersionXml(d.active_version.bpmn_xml || "");
        setVersionEditable(!d.active_version.is_immutable);
        setVersionMode((d.active_version.schematic_mode as any) || "bpmn_xml");
        setVersionImageUrl(d.active_version.image_url || "");
        setVersionImageRegions(d.active_version.image_regions || []);
        setVersionWarnings(d.active_version.validation?.warnings || []);
        setVersionErrors([
          ...(d.active_version.validation?.errors || []),
          ...(d.active_version.validation?.structural_errors || []),
        ]);
        setVersionIssues(d.active_version.validation?.issues || []);
      }
      setStudioDirty(false);
      if (d.process?.linked_dataset_id) {
        setBoundDatasetId(d.process.linked_dataset_id);
        setBoundProcessName(d.process.source_process_name || d.process.name || "");
        // Load discovered step names from the dataset so ImageHotspotEditor offers dropdown options
        apiFetch<any>(`/process-intelligence/datasets/${d.process.linked_dataset_id}/analyze`, {
          method: "POST",
          body: JSON.stringify(
            d.process.source_process_name ? { process_name: d.process.source_process_name } : {}
          ),
        })
          .then((ana) => {
            if (reqSeq !== detailReqSeqRef.current) return;
            const names = (ana?.bottlenecks || []).map((b: any) => String(b.activity)).filter(Boolean);
            setDiscoveredSteps(names);
          })
          .catch(() => {});
      }
      if (d.versions?.length >= 2) {
        setDiffTargetVerId(d.versions[1].id);
      } else {
        setDiffTargetVerId("");
      }
      setDiffResult(null);
      if (d.dataset_links?.[0]) {
        const lk = d.dataset_links[0];
        if (lk.source_mode === "external_db") {
          setLinkSourceMode("external_db");
          if (lk.data_source_id) setExtDataSourceId(lk.data_source_id);
          const tq = String(lk.table_or_query || "");
          if (/^select\s+/i.test(tq.trim())) {
            setExtSqlQuery(tq);
            setExtTableName("");
          } else {
            setExtTableName(tq);
            setExtSqlQuery("");
          }
        } else {
          setLinkSourceMode("offline_dataset");
          if (lk.dataset_id) setLinkDatasetId(lk.dataset_id);
        }
        const m = lk.column_mapping || {};
        if (m.activity) setColActivity(m.activity);
        if (m.case_id) setColCase(m.case_id);
        if (m.wait_hours) setColWait(m.wait_hours);
        if (m.sla_hours) setColSla(m.sla_hours);
        if (m.actor) setColActor(m.actor);
        if (m.status) setColStatus(m.status);
      }
    } catch (err: any) {
      showToast(err.message || "خطا در دریافت اطلاعات فرآیند");
    }
  };

  useEffect(() => {
    const sp = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
    const preferProcId = sp?.get("processId") || undefined;
    const dsParam = sp?.get("datasetId") || "";
    const pNameParam = sp?.get("processName") || "";
    if (dsParam) setBoundDatasetId(dsParam);
    if (pNameParam) setBoundProcessName(pNameParam);

    async function bootstrap() {
      await loadDatasets();
      if (preferProcId) {
        await loadProcesses(preferProcId);
      } else if (dsParam && pNameParam) {
        try {
          const dsSch = await apiFetch<any>(`/processes/by-dataset/${encodeURIComponent(dsParam)}`);
          const found = (dsSch?.schematics || []).find(
            (s: any) =>
              String(s.source_process_name || "").trim() === pNameParam.trim() ||
              String(s.name || "").trim() === pNameParam.trim()
          );
          if (found?.process_id) {
            await loadProcesses(found.process_id);
            return;
          }
          // Auto-create bound schematic draft for (dataset, process_name)
          const created = await apiFetch<any>("/processes/bind-schematic", {
            method: "POST",
            body: JSON.stringify({
              dataset_id: dsParam,
              source_process_name: pNameParam,
              process_name: pNameParam,
              schematic_mode: "bpmn_xml",
              changelog: `شروع طراحی BPMN برای فرآیند «${pNameParam}»`,
            }),
          });
          await loadProcesses(created.process.id);
          return;
        } catch {
          await loadProcesses();
        }
      } else {
        await loadProcesses();
      }
    }
    bootstrap();
  }, []);

  useEffect(() => {
    if (!studioDirty) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [studioDirty]);

  useEffect(() => {
    if (selectedId) loadDetail(selectedId);
  }, [selectedId]);

  const handleSelectProcessGuarded = (nextId: string) => {
    if (studioDirty && !window.confirm("تغییرات ذخیره‌نشده وجود دارد. آیا از جابه‌جایی مطمئن هستید؟")) {
      return;
    }
    setSelectedId(nextId);
  };

  const handleSelectVersion = async (verId: string) => {
    if (!selectedId || !verId) return;
    if (studioDirty && !window.confirm("تغییرات ذخیره‌نشده وجود دارد. نسخه تغییر یابد؟")) {
      return;
    }
    setSelectedVersionId(verId);
    try {
      const v = await apiFetch<any>(`/processes/${selectedId}/versions/${verId}`);
      setVersionXml(v.bpmn_xml || "");
      setVersionEditable(!v.is_immutable);
      setVersionMode((v.schematic_mode as any) || "bpmn_xml");
      setVersionImageUrl(v.image_url || "");
      setVersionImageRegions(v.image_regions || []);
      setVersionWarnings(v.validation?.warnings || []);
      setVersionErrors([
        ...(v.validation?.errors || []),
        ...(v.validation?.structural_errors || []),
      ]);
      setVersionIssues(v.validation?.issues || []);
      setStudioDirty(false);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleActivateVersion = async (verId: string) => {
    if (!selectedId || !verId) return;
    try {
      const res = await apiFetch<any>(`/processes/${selectedId}/versions/${verId}/activate`, {
        method: "POST",
      });
      showToast(
        isFa
          ? `نسخه v${res.version_number} به‌عنوان نسخه فعال تنظیم شد (داده‌های آماری حفظ شدند).`
          : `Version v${res.version_number} activated.`
      );
      await loadDetail(selectedId);
    } catch (err: any) {
      showToast(err.message || "خطا در تغییر نسخه فعال");
    }
  };

  const handleUploadXmlOrBpmn = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const dsId = detail?.process?.linked_dataset_id || boundDatasetId || linkDatasetId;
    const pName = detail?.process?.source_process_name || detail?.process?.name || boundProcessName || file.name.replace(/\.[^.]+$/, "");
    if (!dsId) {
      showToast("برای بارگذاری فایل به منبع داده متصل، ابتدا یک دیتاست انتخاب کنید.");
      return;
    }
    setXmlUploadBusy(true);
    setXmlUploadErr(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("dataset_id", dsId);
      fd.append("source_process_name", pName);
      fd.append("process_name", detail?.process?.name || pName);
      const res = await apiFetch<any>("/processes/import-xml-file", {
        method: "POST",
        body: fd,
      });
      showToast(
        res.source_format === "generic_xml_converted"
          ? `فایل XML به مدل استاندارد BPMN 2.0 (نسخه v${res.version_number}) تبدیل و آماده ویرایش شد.`
          : `فایل BPMN 2.0 (نسخه v${res.version_number}) بارگذاری شد.`
      );
      await loadProcesses(res.process_id);
      await loadDetail(res.process_id);
    } catch (err: any) {
      const msg = err?.message || "خطا در پردازش یا تبدیل فایل XML/BPMN";
      setXmlUploadErr(msg);
      showToast(msg);
    } finally {
      setXmlUploadBusy(false);
    }
  };

  const handleUploadImageOverlay = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const dsId = detail?.process?.linked_dataset_id || boundDatasetId || linkDatasetId;
    const pName = detail?.process?.source_process_name || detail?.process?.name || boundProcessName || file.name.replace(/\.[^.]+$/, "");
    if (!dsId) {
      showToast("ابتدا منبع داده متصل را مشخص کنید.");
      return;
    }
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("dataset_id", dsId);
      fd.append("source_process_name", pName);
      fd.append("process_name", detail?.process?.name || pName);
      const res = await apiFetch<any>("/processes/bind-image-overlay", {
        method: "POST",
        body: fd,
      });
      showToast(`تصویر اصلی BPMN (نسخه v${res.version_number}) ذخیره شد؛ اکنون نواحی قابل کلیک را مشخص کنید.`);
      await loadProcesses(res.process_id);
      await loadDetail(res.process_id);
    } catch (err: any) {
      showToast(err?.message || "خطا در بارگذاری تصویر BPMN");
    }
  };

  const handleSaveImageRegions = async (regions: ImageHotspotRegion[]) => {
    if (!selectedId || !selectedVersionId) return;
    const res = await apiFetch<any>(`/processes/${selectedId}/versions/${selectedVersionId}/image-regions`, {
      method: "PUT",
      body: JSON.stringify({ regions }),
    });
    setVersionImageRegions(res.image_regions || regions);
    showToast(`تعداد ${regions.length} ناحیه تعاملی ذخیره و روی تمام داشبوردها همگام شد.`);
    await loadDetail(selectedId);
  };

  const handleCreateProcess = async (e: React.FormEvent) => {
    e.preventDefault();
    setNewErr(null);
    if (newName.trim().length < 2) {
      setNewErr(isFa ? "نام فرآیند حداقل ۲ کاراکتر باشد." : "Process name must be at least 2 chars.");
      return;
    }
    setCreatingProc(true);
    try {
      const res = await apiFetch<any>("/processes", {
        method: "POST",
        body: JSON.stringify({
          name: newName.trim(),
          category: newCategory.trim() || "عملیاتی",
          description: newDesc.trim(),
        }),
      });
      setShowNewModal(false);
      setNewName("");
      setNewDesc("");
      await loadProcesses(res.process.id);
      await loadDetail(res.process.id);
      showToast(isFa ? "فرآیند جدید ایجاد شد." : "Process created.");
    } catch (err: any) {
      setNewErr(parseApiFieldErrors(err).summary);
    } finally {
      setCreatingProc(false);
    }
  };

  const handleSaveDraftXml = async (xml: string, svg: string) => {
    if (!selectedId || !selectedVersionId) return;
    try {
      const res = await apiFetch<any>(`/processes/${selectedId}/versions/${selectedVersionId}/xml`, {
        method: "PUT",
        body: JSON.stringify({ bpmn_xml: xml, svg_preview: svg }),
      });
      setVersionXml(xml);
      setVersionWarnings(res.validation?.warnings || []);
      setVersionErrors([
        ...(res.validation?.errors || []),
        ...(res.validation?.structural_errors || []),
      ]);
      setVersionIssues(res.validation?.issues || []);
      showToast(isFa ? "پیش‌نویس BPMN با موفقیت ذخیره شد." : "Draft BPMN saved.");
      await loadDetail(selectedId);
    } catch (err: any) {
      showToast(err.message || "خطا در ذخیره مدل BPMN");
    }
  };

  const handlePublishVersion = async () => {
    if (!selectedId || !selectedVersionId) return;
    try {
      await apiFetch(`/processes/${selectedId}/versions/${selectedVersionId}/publish`, {
        method: "POST",
        body: JSON.stringify({ changelog: "انتشار رسمی نسخه از استودیو BPMN" }),
      });
      showToast(isFa ? "نسخه منتشر شد و قفل غیرقابل‌تغییر (Immutable) فعال گردید." : "Version published (Immutable).");
      await loadProcesses(selectedId);
      await loadDetail(selectedId);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCloneDraft = async () => {
    if (!selectedId || !selectedVersionId) return;
    try {
      const res = await apiFetch<any>(`/processes/${selectedId}/versions/${selectedVersionId}/clone-draft`, {
        method: "POST",
        body: JSON.stringify({ changelog: "پیش‌نویس ویرایش جدید" }),
      });
      showToast(isFa ? `پیش‌نویس v${res.version_number} آماده ویرایش شد.` : `Draft v${res.version_number} created.`);
      await loadDetail(selectedId);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCompareVersions = async () => {
    if (!selectedId || !selectedVersionId || !diffTargetVerId) return;
    try {
      const res = await apiFetch<any>(
        `/processes/${selectedId}/versions/diff?version_a_id=${encodeURIComponent(diffTargetVerId)}&version_b_id=${encodeURIComponent(selectedVersionId)}`
      );
      setDiffResult(res);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const loadAuthenticatedImagePreview = async (imageId: string) => {
    try {
      const tok = getStoredToken();
      const res = await fetch(`/api/v1/processes/images/${imageId}/preview?processed=true`, {
        credentials: "include",
        headers: tok ? { Authorization: `Bearer ${tok}` } : {},
      });
      if (!res.ok) return;
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      setPreviewBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return url;
      });
    } catch {
      // ignore
    }
  };

  const handleRunImageExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadFile) {
      showToast(isFa ? "لطفاً یک فایل تصویر یا PDF انتخاب کنید." : "Select an image or PDF file.");
      return;
    }
    setExtractBusy(true);
    setBgJobId(null);
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      fd.append("language_hint", langHint);
      fd.append("provider_mode", providerMode);
      fd.append("selected_page", String(pdfPage));
      fd.append("contrast_boost", String(contrastBoost));
      fd.append("denoise", String(denoise));
      fd.append("binarize", String(binarize));
      fd.append("async_mode", "false");

      const res = await apiFetch<any>("/processes/image-extract", {
        method: "POST",
        body: fd,
      });
      if (res.async && res.background_job_id) {
        setBgJobId(res.background_job_id);
      } else if (res.extraction_job) {
        setExtractJob(res.extraction_job);
        setExtractElements(res.elements || []);
        setApplyProcName(uploadFile.name.replace(/\.[^.]+$/, ""));
        if (res.extraction_job.source_image_id) {
          loadAuthenticatedImagePreview(res.extraction_job.source_image_id);
        }
        showToast(isFa ? "استخراج انجام شد؛ لطفاً عناصر را بازبینی و تایید کنید." : "Extraction complete; review elements.");
      }
    } catch (err: any) {
      showToast(err.message || "خطا در استخراج تصویر");
    } finally {
      setExtractBusy(false);
    }
  };

  const handleCancelBgJob = async () => {
    if (!bgJobId) return;
    try {
      await apiFetch(`/jobs/${bgJobId}/cancel`, { method: "POST" });
      showToast(isFa ? "درخواست لغو عملیات ثبت شد." : "Cancellation requested.");
      setBgJobId(null);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleApplyExtraction = async () => {
    if (!extractJob?.id) return;
    if (applyProcName.trim().length < 2) {
      showToast(isFa ? "نام فرآیند مقصد حداقل ۲ کاراکتر باشد." : "Process name required.");
      return;
    }
    setApplyBusy(true);
    try {
      const res = await apiFetch<any>(`/processes/image-extract/${extractJob.id}/apply`, {
        method: "POST",
        body: JSON.stringify({
          process_name: applyProcName.trim(),
          target_process_id: applyTargetProcId || undefined,
          elements: extractElements,
        }),
      });
      await loadProcesses(res.process_id);
      await loadDetail(res.process_id);
      setActiveTab("designer");
      showToast(isFa ? "مدل BPMN با موفقیت ساخته و در طراح باز شد." : "BPMN model created & opened in designer.");
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setApplyBusy(false);
    }
  };

  const handleInspectExternalDb = async () => {
    if (!extDataSourceId) {
      showToast(isFa ? "ابتدا یک منبع داده آنلاین انتخاب کنید." : "Select an online data source first.");
      return;
    }
    setMappingBusy(true);
    try {
      const res = await apiFetch<any>("/processes/external-db/inspect", {
        method: "POST",
        body: JSON.stringify({
          data_source_id: extDataSourceId,
          table_or_query: extSqlQuery.trim() || extTableName.trim() || "",
        }),
      });
      setExtInspectResult(res);
      if (!extTableName.trim() && res.selected_table_or_query && !extSqlQuery.trim()) {
        setExtTableName(res.selected_table_or_query);
      }
      const sugg = res.suggested_column_mapping || {};
      if (sugg.activity) setColActivity(sugg.activity);
      if (sugg.case_id) setColCase(sugg.case_id);
      if (sugg.wait_hours) setColWait(sugg.wait_hours);
      if (sugg.sla_hours) setColSla(sugg.sla_hours);
      if (sugg.actor) setColActor(sugg.actor);
      if (sugg.status) setColStatus(sugg.status);
      showToast(isFa ? "ستون‌های منبع آنلاین بازرسی و نگاشت پیشنهادی اعمال شد." : "External DB inspected.");
    } catch (err: any) {
      showToast(err?.message || "خطا در بازرسی منبع آنلاین");
    } finally {
      setMappingBusy(false);
    }
  };

  const handleLinkAndSuggestMappings = async () => {
    if (!selectedId) return;
    if (linkSourceMode === "offline_dataset" && !linkDatasetId) return;
    if (linkSourceMode === "external_db" && (!extDataSourceId || (!extTableName.trim() && !extSqlQuery.trim()))) {
      showToast(isFa ? "منبع داده آنلاین و نام جدول یا کوئری SELECT را وارد کنید." : "Specify data source and table or SELECT query.");
      return;
    }
    setMappingBusy(true);
    try {
      const linkRes = await apiFetch<any>(`/processes/${selectedId}/dataset-link`, {
        method: "POST",
        body: JSON.stringify({
          source_mode: linkSourceMode,
          dataset_id: linkSourceMode === "offline_dataset" ? linkDatasetId : undefined,
          data_source_id: linkSourceMode === "external_db" ? extDataSourceId : undefined,
          table_or_query: linkSourceMode === "external_db" ? (extSqlQuery.trim() || extTableName.trim()) : undefined,
          process_version_id: selectedVersionId || undefined,
          column_mapping: {
            activity: colActivity,
            case_id: colCase,
            wait_hours: colWait,
            sla_hours: colSla,
            actor: colActor,
            status: colStatus,
          },
        }),
      });
      const sug = await apiFetch<any>(
        `/processes/${selectedId}/step-mappings/suggest?link_id=${encodeURIComponent(linkRes.link_id)}`
      );
      setMappingData(sug);
      setEditedMappings(sug.suggestions || []);
      showToast(isFa ? "پیشنهاد خودکار نگاشت گام‌ها آماده شد." : "Step mapping suggestions ready.");
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setMappingBusy(false);
    }
  };

  const handleConfirmMappings = async () => {
    if (!selectedId || !mappingData?.link_id) return;
    setMappingBusy(true);
    try {
      const res = await apiFetch<any>(`/processes/${selectedId}/step-mappings/confirm`, {
        method: "POST",
        body: JSON.stringify({
          link_id: mappingData.link_id,
          process_version_id: mappingData.process_version_id,
          mappings: editedMappings
            .filter((m) => m.stable_step_id)
            .map((m) => ({
              excel_step_name: m.excel_step_name,
              stable_step_id: m.stable_step_id,
              bpmn_element_id: m.bpmn_element_id,
              bpmn_step_label: m.bpmn_step_label,
              match_type: m.match_type || "manual",
              confidence: Number(m.confidence || 1.0),
              is_confirmed: true,
            })),
          review_notes: "تایید نگاشت در استودیو فرآیند",
        }),
      });
      showToast(
        isFa
          ? `${res.matched_count} نگاشت گام با موفقیت تایید و ذخیره شد.`
          : `${res.matched_count} step mappings confirmed.`
      );
      await loadDetail(selectedId);
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setMappingBusy(false);
    }
  };

  const handlePreviewRule = async () => {
    setRuleError(null);
    const synErr = validateFormulaSyntaxClient(ruleFormula, isFa);
    if (synErr) {
      setRuleError(synErr);
      return;
    }
    if (!selectedId) return;
    setRuleBusy(true);
    try {
      const res = await apiFetch<any>(`/processes/${selectedId}/bottleneck-rules/preview`, {
        method: "POST",
        body: JSON.stringify({
          formula_expression: ruleFormula,
          warning_threshold: Number(ruleWarn),
          critical_threshold: Number(ruleCrit),
        }),
      });
      setRulePreview(res);
    } catch (err: any) {
      setRuleError(err.message);
    } finally {
      setRuleBusy(false);
    }
  };

  const handleSaveRule = async () => {
    setRuleError(null);
    const synErr = validateFormulaSyntaxClient(ruleFormula, isFa);
    if (synErr) {
      setRuleError(synErr);
      return;
    }
    if (!selectedId) return;
    setRuleBusy(true);
    try {
      await apiFetch(`/processes/${selectedId}/bottleneck-rules`, {
        method: "POST",
        body: JSON.stringify({
          name: ruleName.trim(),
          formula_expression: ruleFormula,
          warning_threshold: Number(ruleWarn),
          critical_threshold: Number(ruleCrit),
        }),
      });
      showToast(isFa ? "فرمول پویای گلوگاه با نسخه‌بندی ذخیره شد." : "Bottleneck rule saved.");
      await loadDetail(selectedId);
    } catch (err: any) {
      setRuleError(err.message);
    } finally {
      setRuleBusy(false);
    }
  };

  return (
    <AppShell>
      <PermissionGuard anyOf={[["process_intel", "design"], ["process_intel", "extract_image"]]} fallbackPath="/dashboards">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold flex items-center gap-2">
              <GitBranch className="w-5 h-5" style={{ color: "var(--bi-primary)" }} />
              {isFa ? "استودیو طراحی BPMN 2.0 و استخراج فرآیند از تصویر" : "BPMN 2.0 Designer & Image-to-BPMN Studio"}
            </h1>
            <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
              {isFa
                ? "مدل‌سازی رسمی BPMN، تبدیل تصویر/PDF به دیاگرام، کنترل نسخه غیرقابل‌تغییر، نگاشت گام و فرمول گلوگاه"
                : "Official BPMN 2.0 modeling, Image/PDF extraction, immutable versioning, step mapping & bottleneck formulas"}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedId}
              onChange={(e) => handleSelectProcessGuarded(e.target.value)}
              className="px-3 py-1.5 rounded-lg border text-xs bg-transparent min-w-[220px]"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {processes.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.status === "published" ? "منتشرشده" : "پیش‌نویس"})
                </option>
              ))}
            </select>
            <input
              ref={xmlInputRef}
              type="file"
              accept=".xml,.bpmn,.bpmn2"
              onChange={handleUploadXmlOrBpmn}
              className="hidden"
            />
            <input
              ref={imgOverlayInputRef}
              type="file"
              accept=".png,.jpg,.jpeg,.webp,.svg,.tif,.tiff,.pdf"
              onChange={handleUploadImageOverlay}
              className="hidden"
            />
            <button
              type="button"
              disabled={xmlUploadBusy}
              onClick={() => xmlInputRef.current?.click()}
              className="px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 hover:bg-sky-500/10"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <FileUp className="w-3.5 h-3.5 text-sky-500" />
              {xmlUploadBusy ? "در حال تبدیل..." : "بارگذاری XML / BPMN"}
            </button>
            <button
              type="button"
              onClick={() => imgOverlayInputRef.current?.click()}
              className="px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 hover:bg-violet-500/10"
              style={{ borderColor: "var(--bi-border)" }}
            >
              <FileImage className="w-3.5 h-3.5 text-violet-500" />
              بارگذاری تصویر BPMN
            </button>
            <button
              type="button"
              onClick={() => setShowNewModal(true)}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center gap-1.5"
              style={{ background: "var(--bi-primary)" }}
            >
              <Plus className="w-3.5 h-3.5" />
              {isFa ? "فرآیند جدید" : "New Process"}
            </button>
          </div>
        </div>

        {(detail?.process?.linked_dataset_id || boundDatasetId) && (
          <div
            className="px-3 py-2 rounded-xl border border-emerald-500/30 bg-emerald-500/5 text-xs flex flex-wrap items-center justify-between gap-2"
          >
            <div className="flex items-center gap-2">
              <Database className="w-4 h-4 text-emerald-600" />
              <span>
                متصل به دیتاست{" "}
                <b>
                  {datasets.find((d) => d.id === (detail?.process?.linked_dataset_id || boundDatasetId))?.name ||
                    detail?.process?.linked_dataset_id ||
                    boundDatasetId}
                </b>
                {(detail?.process?.source_process_name || boundProcessName) && (
                  <>
                    {" "}· فرآیند داده: <b>«{detail?.process?.source_process_name || boundProcessName}»</b>
                  </>
                )}
              </span>
            </div>
            <span className="text-[11px] text-emerald-700 dark:text-emerald-300 font-semibold">
              هر ویرایش به صورت خودکار در تمام داشبوردهای متصل همگام می‌شود (بدون تغییر داده‌های آماری)
            </span>
          </div>
        )}

        {xmlUploadErr && (
          <div className="p-3 rounded-lg border border-red-500/50 bg-red-500/10 text-xs flex items-center justify-between gap-2 text-red-600">
            <span>خطا در تبدیل فایل XML / BPMN: {xmlUploadErr}</span>
            <button type="button" onClick={() => setXmlUploadErr(null)} className="underline">
              بستن
            </button>
          </div>
        )}

        {/* Navigation Tabs */}
        <div className="flex flex-wrap gap-2 border-b pb-2" style={{ borderColor: "var(--bi-border)" }}>
          {[
            { id: "designer", icon: GitBranch, label: isFa ? "طراحی و نسخه‌های BPMN 2.0" : "BPMN Designer & Versions" },
            { id: "image_extract", icon: FileImage, label: isFa ? "تبدیل تصویر/PDF به BPMN" : "Image/PDF to BPMN" },
            { id: "mapping_rules", icon: Link2, label: isFa ? "نگاشت گام‌ها و فرمول گلوگاه" : "Step Mapping & Bottleneck Rules" },
          ].map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id as any)}
                className="px-3 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition"
                style={{
                  background: active ? "var(--bi-primary)" : "transparent",
                  color: active ? "#fff" : "var(--bi-text)",
                }}
              >
                <Icon className="w-3.5 h-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* TAB 1: BPMN 2.0 DESIGNER & VERSION LIFECYCLE */}
        {activeTab === "designer" && detail && (
          <div className="space-y-4">
            <div className="bi-card p-3 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">{isFa ? "نسخه فعال:" : "Version:"}</span>
                <select
                  value={selectedVersionId}
                  onChange={(e) => handleSelectVersion(e.target.value)}
                  className="px-2.5 py-1 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  {(detail.versions || []).map((v: any) => (
                    <option key={v.id} value={v.id}>
                      v{v.version_number} — {v.schematic_mode === "image_overlay" ? "تصویر تعاملی" : v.schematic_mode === "xml_imported" ? "XML واردشده" : "مدل BPMN"} ({v.status}) {v.is_immutable ? "🔒" : "✏️"}
                    </option>
                  ))}
                </select>

                {selectedVersionId && detail.process?.active_version_id !== selectedVersionId && (
                  <button
                    type="button"
                    onClick={() => handleActivateVersion(selectedVersionId)}
                    className="px-2.5 py-1 rounded-lg border border-sky-500 text-sky-600 font-semibold flex items-center gap-1 hover:bg-sky-500/10"
                  >
                    <History className="w-3.5 h-3.5" />
                    فعال‌سازی این نسخه (Rollback)
                  </button>
                )}

                {versionMode !== "image_overlay" && (versionEditable ? (
                  <button
                    type="button"
                    onClick={handlePublishVersion}
                    className="px-3 py-1 rounded-lg bg-emerald-600 text-white font-semibold flex items-center gap-1"
                  >
                    <Rocket className="w-3.5 h-3.5" />
                    {isFa ? "انتشار رسمی نسخه (Immutable)" : "Publish Immutable Version"}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handleCloneDraft}
                    className="px-3 py-1 rounded-lg border font-semibold flex items-center gap-1"
                    style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
                  >
                    <Copy className="w-3.5 h-3.5" />
                    {isFa ? "ساخت پیش‌نویس جدید از این نسخه" : "Clone to New Draft"}
                  </button>
                ))}
              </div>

              {(detail.versions || []).length >= 2 && (
                <div className="flex items-center gap-2">
                  <select
                    value={diffTargetVerId}
                    onChange={(e) => setDiffTargetVerId(e.target.value)}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    {(detail.versions || []).map((v: any) => (
                      <option key={v.id} value={v.id}>
                        v{v.version_number} ({v.status})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleCompareVersions}
                    className="px-2.5 py-1 rounded border flex items-center gap-1"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <GitCompare className="w-3.5 h-3.5" />
                    {isFa ? "مقایسه نسخه‌ها" : "Compare Diff"}
                  </button>
                </div>
              )}
            </div>

            {versionErrors.length > 0 && (
              <div className="p-3 rounded-lg border border-red-500/50 bg-red-500/10 text-xs space-y-1">
                <div className="font-semibold flex items-center gap-1 text-red-600">
                  <XCircle className="w-4 h-4" />
                  {isFa ? "خطاهای ساختاری مانع انتشار رسمی BPMN:" : "Publish-Blocking BPMN Structural Errors:"}
                </div>
                {versionErrors.map((eMsg, idx) => (
                  <div key={idx}>• {eMsg}</div>
                ))}
              </div>
            )}

            {versionWarnings.length > 0 && (
              <div className="p-3 rounded-lg border border-amber-400/50 bg-amber-500/10 text-xs space-y-1">
                <div className="font-semibold flex items-center gap-1 text-amber-600">
                  <AlertTriangle className="w-4 h-4" />
                  {isFa ? "هشدارهای ساختاری مدل BPMN:" : "BPMN Structural Warnings:"}
                </div>
                {versionWarnings.map((w, idx) => (
                  <div key={idx}>• {w}</div>
                ))}
              </div>
            )}

            {diffResult && (
              <div className="bi-card p-3 text-xs space-y-2">
                <div className="font-bold flex items-center justify-between">
                  <span>
                    {isFa
                      ? `تفاوت v${diffResult.version_a.version_number} و v${diffResult.version_b.version_number}`
                      : `Diff v${diffResult.version_a.version_number} -> v${diffResult.version_b.version_number}`}
                  </span>
                  <button type="button" onClick={() => setDiffResult(null)} className="text-[11px] underline">
                    {isFa ? "بستن" : "Close"}
                  </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <div className="p-2 rounded border border-emerald-500/30 bg-emerald-500/5">
                    <div className="font-semibold text-emerald-600">افزوده‌شده ({diffResult.added_activities.length})</div>
                    {diffResult.added_activities.map((a: any) => (
                      <div key={a.stable_step_id}>+ {a.name}</div>
                    ))}
                  </div>
                  <div className="p-2 rounded border border-red-500/30 bg-red-500/5">
                    <div className="font-semibold text-red-600">حذف‌شده ({diffResult.removed_activities.length})</div>
                    {diffResult.removed_activities.map((a: any) => (
                      <div key={a.stable_step_id}>- {a.name}</div>
                    ))}
                  </div>
                  <div className="p-2 rounded border border-amber-500/30 bg-amber-500/5">
                    <div className="font-semibold text-amber-600">تغییریافته ({diffResult.modified_activities.length})</div>
                    {diffResult.modified_activities.map((a: any) => (
                      <div key={a.stable_step_id}>
                        ~ {a.before.name} → {a.after.name}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            {versionMode === "image_overlay" && versionImageUrl ? (
              <ImageHotspotEditor
                imageUrl={versionImageUrl}
                initialRegions={versionImageRegions}
                discoveredSteps={discoveredSteps}
                onSaveRegions={handleSaveImageRegions}
                readOnly={!versionEditable}
                isFa={isFa}
              />
            ) : (
              <BpmnModelerCanvas
                bpmnXml={versionXml}
                editable={versionEditable}
                height={560}
                validationIssues={versionIssues}
                onSaveXml={handleSaveDraftXml}
                onDirtyChange={setStudioDirty}
                isFa={isFa}
              />
            )}
          </div>
        )}

        {/* TAB 2: IMAGE / PDF TO BPMN PIPELINE + INTERACTIVE REVIEW EDITOR */}
        {activeTab === "image_extract" && (
          <div className="space-y-4">
            <form onSubmit={handleRunImageExtract} className="bi-card p-4 space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                <div className="md:col-span-2">
                  <label className="block font-semibold mb-1">
                    {isFa ? "انتخاب تصویر فرآیند یا فایل PDF (حداکثر ۲۵ مگابایت)" : "Process Image or PDF (max 25MB)"}
                  </label>
                  <input
                    type="file"
                    accept=".png,.jpg,.jpeg,.webp,.tif,.tiff,.pdf"
                    onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                    className="w-full px-2 py-1.5 rounded border bg-transparent text-xs"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "زبان OCR" : "OCR Language"}</label>
                  <select
                    value={langHint}
                    onChange={(e) => setLangHint(e.target.value)}
                    className="w-full px-2.5 py-2 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="fa+en">فارسی + انگلیسی (fa+en)</option>
                    <option value="fa">فقط فارسی (fa)</option>
                    <option value="en">فقط انگلیسی (en)</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "موتور استخراج" : "Extraction Mode"}</label>
                  <select
                    value={providerMode}
                    onChange={(e) => setProviderMode(e.target.value)}
                    className="w-full px-2.5 py-2 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  >
                    <option value="local_cv_ocr">{isFa ? "پردازش محلی تصویر + OCR (آفلاین)" : "Local CV + OCR (Offline)"}</option>
                    <option value="vision_ai">{isFa ? "ترکیب با Vision AI (اختیاری)" : "Optional Vision AI"}</option>
                  </select>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-4 text-xs">
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" checked={contrastBoost} onChange={(e) => setContrastBoost(e.target.checked)} />
                  <span>{isFa ? "تقویت کنتراست" : "Contrast Boost"}</span>
                </label>
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" checked={denoise} onChange={(e) => setDenoise(e.target.checked)} />
                  <span>{isFa ? "حذف نویز" : "Denoise"}</span>
                </label>
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" checked={binarize} onChange={(e) => setBinarize(e.target.checked)} />
                  <span>{isFa ? "باینری‌سازی خودکار" : "Adaptive Binarize"}</span>
                </label>
                <div className="flex items-center gap-1.5">
                  <span>{isFa ? "صفحه PDF:" : "PDF Page:"}</span>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={pdfPage}
                    onChange={(e) => setPdfPage(Math.max(1, Number(e.target.value) || 1))}
                    className="w-16 px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>

                <div className="ms-auto flex items-center gap-2">
                  {bgJobId && (
                    <button
                      type="button"
                      onClick={handleCancelBgJob}
                      className="px-3 py-1.5 rounded-lg border border-red-500 text-red-500 font-semibold flex items-center gap-1"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      {isFa ? "لغو پردازش" : "Cancel"}
                    </button>
                  )}
                  <button
                    type="submit"
                    disabled={extractBusy}
                    className="px-4 py-2 rounded-lg text-white font-semibold flex items-center gap-1.5 disabled:opacity-50"
                    style={{ background: "var(--bi-primary)" }}
                  >
                    <Upload className="w-3.5 h-3.5" />
                    {extractBusy ? "..." : isFa ? "اجرای استخراج تصویر به BPMN" : "Run Image-to-BPMN"}
                  </button>
                </div>
              </div>
            </form>

            {extractJob && (
              <div className="space-y-4">
                {Array.isArray(extractJob.warnings) && extractJob.warnings.length > 0 && (
                  <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-xs space-y-1">
                    <div className="font-bold flex items-center gap-1 text-amber-600">
                      <AlertTriangle className="w-4 h-4" />
                      {isFa
                        ? `هشدارهای بازبینی استخراج (ضریب اطمینان کل: ${Math.round((extractJob.overall_confidence || 0) * 100)}٪):`
                        : `Extraction Review Warnings (Confidence: ${Math.round((extractJob.overall_confidence || 0) * 100)}%):`}
                    </div>
                    {extractJob.warnings.map((w: string, i: number) => (
                      <div key={i}>• {w}</div>
                    ))}
                  </div>
                )}

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  {/* Left: Preprocessed image preview */}
                  <div className="bi-card p-3 space-y-2">
                    <div className="text-xs font-bold flex items-center justify-between">
                      <span>{isFa ? "پیش‌نمایش تصویر پیش‌پردازش‌شده" : "Preprocessed Diagram Preview"}</span>
                      <span className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                        {extractJob.width_px}×{extractJob.height_px}px
                      </span>
                    </div>
                    {previewBlobUrl ? (
                      <img src={previewBlobUrl} alt="Extracted process preview" className="w-full max-h-[420px] object-contain rounded border bg-white" />
                    ) : (
                      <div className="h-64 flex items-center justify-center text-xs" style={{ color: "var(--bi-muted)" }}>
                        {isFa ? "در حال بارگذاری تصویر..." : "Loading preview..."}
                      </div>
                    )}
                  </div>

                  {/* Right: Interactive Review Editor */}
                  <div className="bi-card p-3 space-y-3 flex flex-col">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold">
                        {isFa ? "ویرایشگر بازبینی عناصر و جریان‌های استخراج‌شده" : "Interactive Extraction Review Editor"}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setExtractElements((prev) => [
                            ...prev,
                            {
                              element_key: `Elem_${prev.length + 1}`,
                              element_type: "userTask",
                              label: "گام جدید",
                              role_or_lane: "",
                              confidence: 1.0,
                              is_ambiguous: false,
                            },
                          ])
                        }
                        className="px-2 py-1 rounded border text-[11px] flex items-center gap-1"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        <Plus className="w-3 h-3" />
                        {isFa ? "افزودن گره" : "Add Node"}
                      </button>
                    </div>

                    <div className="overflow-auto max-h-[340px] space-y-2">
                      {extractElements.map((el, idx) => (
                        <div
                          key={idx}
                          className={`p-2 rounded-lg border text-xs grid grid-cols-12 gap-2 items-center ${
                            el.is_ambiguous ? "border-amber-500/50 bg-amber-500/5" : ""
                          }`}
                          style={!el.is_ambiguous ? { borderColor: "var(--bi-border)" } : undefined}
                        >
                          <div className="col-span-3">
                            <select
                              value={el.element_type}
                              onChange={(e) => {
                                const next = [...extractElements];
                                next[idx] = { ...el, element_type: e.target.value };
                                setExtractElements(next);
                              }}
                              className="w-full px-1.5 py-1 rounded border bg-transparent text-[11px]"
                              style={{ borderColor: "var(--bi-border)" }}
                            >
                              <option value="startEvent">شروع (Start)</option>
                              <option value="userTask">گام انسانی (UserTask)</option>
                              <option value="serviceTask">گام سیستمی (Service)</option>
                              <option value="exclusiveGateway">دروازه XOR</option>
                              <option value="parallelGateway">دروازه AND</option>
                              <option value="endEvent">پایان (End)</option>
                              <option value="sequenceFlow">مسیر (Flow)</option>
                            </select>
                          </div>

                          {el.element_type === "sequenceFlow" ? (
                            <div className="col-span-7 flex items-center gap-1">
                              <input
                                value={el.source_ref || ""}
                                onChange={(e) => {
                                  const next = [...extractElements];
                                  next[idx] = { ...el, source_ref: e.target.value };
                                  setExtractElements(next);
                                }}
                                placeholder="مبدا"
                                className="w-1/3 px-1.5 py-1 rounded border bg-transparent text-[11px]"
                              />
                              <span>→</span>
                              <input
                                value={el.target_ref || ""}
                                onChange={(e) => {
                                  const next = [...extractElements];
                                  next[idx] = { ...el, target_ref: e.target.value };
                                  setExtractElements(next);
                                }}
                                placeholder="مقصد"
                                className="w-1/3 px-1.5 py-1 rounded border bg-transparent text-[11px]"
                              />
                              <input
                                value={el.label || ""}
                                onChange={(e) => {
                                  const next = [...extractElements];
                                  next[idx] = { ...el, label: e.target.value };
                                  setExtractElements(next);
                                }}
                                placeholder="شرط"
                                className="w-1/3 px-1.5 py-1 rounded border bg-transparent text-[11px]"
                              />
                            </div>
                          ) : (
                            <div className="col-span-7 flex items-center gap-1.5">
                              <input
                                value={el.label || ""}
                                onChange={(e) => {
                                  const next = [...extractElements];
                                  next[idx] = { ...el, label: e.target.value, is_ambiguous: false };
                                  setExtractElements(next);
                                }}
                                className="w-2/3 px-2 py-1 rounded border bg-transparent text-xs"
                                style={{ borderColor: "var(--bi-border)" }}
                              />
                              <input
                                value={el.role_or_lane || ""}
                                placeholder={isFa ? "نقش/واحد" : "Lane"}
                                onChange={(e) => {
                                  const next = [...extractElements];
                                  next[idx] = { ...el, role_or_lane: e.target.value };
                                  setExtractElements(next);
                                }}
                                className="w-1/3 px-2 py-1 rounded border bg-transparent text-[11px]"
                                style={{ borderColor: "var(--bi-border)" }}
                              />
                            </div>
                          )}

                          <div className="col-span-2 flex items-center justify-end gap-1">
                            <span className="text-[10px] font-mono">{Math.round((el.confidence || 0) * 100)}%</span>
                            <button
                              type="button"
                              onClick={() => setExtractElements((prev) => prev.filter((_, i) => i !== idx))}
                              className="p-1 text-red-500 hover:bg-red-500/10 rounded"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="pt-2 border-t flex flex-wrap items-center gap-2 text-xs" style={{ borderColor: "var(--bi-border)" }}>
                      <input
                        value={applyProcName}
                        onChange={(e) => setApplyProcName(e.target.value)}
                        placeholder={isFa ? "نام فرآیند جدید یا به‌روزرسانی..." : "Target process name"}
                        className="flex-1 min-w-[160px] px-2.5 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                      <select
                        value={applyTargetProcId}
                        onChange={(e) => setApplyTargetProcId(e.target.value)}
                        className="px-2 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        <option value="">{isFa ? "ایجاد فرآیند مستقل جدید" : "Create New Process"}</option>
                        {processes.map((p) => (
                          <option key={p.id} value={p.id}>
                            {isFa ? `نسخه جدید در: ${p.name}` : `New version in: ${p.name}`}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={applyBusy}
                        onClick={handleApplyExtraction}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold flex items-center gap-1.5"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        {applyBusy ? "..." : isFa ? "اعمال و ساخت مدل BPMN" : "Apply to BPMN Model"}
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 3: STEP MAPPING GOVERNANCE & BOTTLENECK AST FORMULA */}
        {activeTab === "mapping_rules" && detail && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Step Mapping Governance */}
            <div className="bi-card p-4 space-y-3 text-xs">
              <div className="font-bold text-sm flex items-center gap-2">
                <ArrowRightLeft className="w-4 h-4" style={{ color: "var(--bi-primary)" }} />
                {isFa ? "اتصال دیتاست و نگاشت گام‌های BPMN به فایل داده" : "Dataset Link & BPMN Step Mapping"}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div className="col-span-2 flex gap-2">
                  <button
                    type="button"
                    onClick={() => setLinkSourceMode("offline_dataset")}
                    className={`flex-1 py-1.5 rounded border font-semibold ${
                      linkSourceMode === "offline_dataset" ? "text-white" : ""
                    }`}
                    style={{
                      background: linkSourceMode === "offline_dataset" ? "var(--bi-primary)" : "transparent",
                      borderColor: "var(--bi-border)",
                    }}
                  >
                    {isFa ? "فایل / دیتاست آفلاین" : "Offline Dataset"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setLinkSourceMode("external_db")}
                    className={`flex-1 py-1.5 rounded border font-semibold ${
                      linkSourceMode === "external_db" ? "text-white" : ""
                    }`}
                    style={{
                      background: linkSourceMode === "external_db" ? "var(--bi-primary)" : "transparent",
                      borderColor: "var(--bi-border)",
                    }}
                  >
                    {isFa ? "پایگاه‌داده آنلاین (SQL)" : "Online External DB"}
                  </button>
                </div>

                {linkSourceMode === "offline_dataset" ? (
                  <div className="col-span-2">
                    <label className="block font-semibold mb-1">{isFa ? "مجموعه‌داده (Dataset)" : "Dataset"}</label>
                    <select
                      value={linkDatasetId}
                      onChange={(e) => setLinkDatasetId(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      {datasets.map((ds) => (
                        <option key={ds.id} value={ds.id}>
                          {ds.name} ({ds.row_count} ردیف)
                        </option>
                      ))}
                    </select>
                  </div>
                ) : (
                  <div className="col-span-2 space-y-2 p-2.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                    <div>
                      <label className="block font-semibold mb-1">{isFa ? "منبع داده آنلاین (Data Source)" : "Data Source"}</label>
                      <select
                        value={extDataSourceId}
                        onChange={(e) => setExtDataSourceId(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        <option value="">{isFa ? "انتخاب منبع داده..." : "Select Data Source..."}</option>
                        {dataSources.map((src) => (
                          <option key={src.id} value={src.id}>
                            {src.name} ({src.source_type})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        value={extTableName}
                        onChange={(e) => setExtTableName(e.target.value)}
                        placeholder={isFa ? "نام جدول (مثلاً process_logs)" : "Table name"}
                        className="px-2 py-1 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                      <button
                        type="button"
                        disabled={mappingBusy || !extDataSourceId}
                        onClick={handleInspectExternalDb}
                        className="px-2.5 py-1 rounded border font-semibold"
                        style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
                      >
                        {isFa ? "بازرسی جدول/کوئری" : "Inspect Schema"}
                      </button>
                    </div>
                    <textarea
                      rows={2}
                      dir="ltr"
                      value={extSqlQuery}
                      onChange={(e) => setExtSqlQuery(e.target.value)}
                      placeholder="SELECT case_id, step_name, wait_hours, assignee_name FROM process_events"
                      className="w-full px-2 py-1 rounded border bg-transparent font-mono text-[11px]"
                      style={{ borderColor: "var(--bi-border)" }}
                    />
                    {extInspectResult?.columns && (
                      <div className="text-[11px]" style={{ color: "var(--bi-muted)" }}>
                        {isFa ? "ستون‌های کشف‌شده:" : "Detected columns:"}{" "}
                        {(extInspectResult.columns || []).map((c: any) => (typeof c === "string" ? c : c.name)).join(", ")}
                      </div>
                    )}
                  </div>
                )}
                <div>
                  <label className="block mb-1">{isFa ? "ستون گام/مرحله" : "Step Column"}</label>
                  <input value={colActivity} onChange={(e) => setColActivity(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block mb-1">{isFa ? "ستون شناسه پرونده" : "Case ID Column"}</label>
                  <input value={colCase} onChange={(e) => setColCase(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block mb-1">{isFa ? "ستون انتظار (ساعت)" : "Wait Hours"}</label>
                  <input value={colWait} onChange={(e) => setColWait(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block mb-1">{isFa ? "ستون SLA (ساعت)" : "SLA Hours"}</label>
                  <input value={colSla} onChange={(e) => setColSla(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block mb-1">{isFa ? "ستون مسئول/کارتابل" : "Actor Column"}</label>
                  <input value={colActor} onChange={(e) => setColActor(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
                <div>
                  <label className="block mb-1">{isFa ? "ستون وضعیت" : "Status Column"}</label>
                  <input value={colStatus} onChange={(e) => setColStatus(e.target.value)} className="w-full px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }} />
                </div>
              </div>

              <button
                type="button"
                disabled={mappingBusy || (linkSourceMode === "offline_dataset" ? !linkDatasetId : !extDataSourceId)}
                onClick={handleLinkAndSuggestMappings}
                className="px-3 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5"
                style={{ background: "var(--bi-primary)" }}
              >
                <Play className="w-3.5 h-3.5" />
                {mappingBusy ? "..." : isFa ? "اتصال و پیشنهاد هوشمند تطبیق گام‌ها" : "Link & Suggest Step Mappings"}
              </button>

              {mappingData && (
                <div className="space-y-2 pt-2 border-t" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="text-[11px] font-semibold">
                    {isFa
                      ? `گام‌های مدل: ${mappingData.bpmn_activities?.length || 0} | گام‌های فایل: ${mappingData.excel_steps?.length || 0} | تطبیق‌نیافته: ${mappingData.unmatched_excel_steps?.length || 0}`
                      : `Model steps: ${mappingData.bpmn_activities?.length || 0} | File steps: ${mappingData.excel_steps?.length || 0}`}
                  </div>
                  <div className="max-h-64 overflow-auto space-y-1.5">
                    {editedMappings.map((m, idx) => (
                      <div key={idx} className="grid grid-cols-12 gap-2 items-center p-1.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                        <div className="col-span-5 truncate font-medium">{m.excel_step_name} ({m.row_count})</div>
                        <div className="col-span-5">
                          <select
                            value={m.stable_step_id || ""}
                            onChange={(e) => {
                              const sid = e.target.value;
                              const act = (mappingData.bpmn_activities || []).find((a: any) => a.stable_step_id === sid);
                              const next = [...editedMappings];
                              next[idx] = {
                                ...m,
                                stable_step_id: sid || null,
                                bpmn_element_id: act?.bpmn_element_id || null,
                                bpmn_step_label: act?.name || null,
                                match_type: sid ? "manual" : "unmatched",
                              };
                              setEditedMappings(next);
                            }}
                            className="w-full px-1.5 py-1 rounded border bg-transparent text-[11px]"
                            style={{ borderColor: "var(--bi-border)" }}
                          >
                            <option value="">{isFa ? "— بدون نگاشت —" : "— Unmapped —"}</option>
                            {(mappingData.bpmn_activities || []).map((a: any) => (
                              <option key={a.stable_step_id} value={a.stable_step_id}>
                                {a.name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="col-span-2 text-end text-[10px]">
                          {Math.round((m.confidence || 0) * 100)}%
                        </div>
                      </div>
                    ))}
                  </div>
                  <button
                    type="button"
                    disabled={mappingBusy}
                    onClick={handleConfirmMappings}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold flex items-center gap-1.5"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {isFa ? "تایید و ذخیره نهایی نگاشت گام‌ها" : "Confirm Step Mappings"}
                  </button>
                </div>
              )}
            </div>

            {/* Dynamic Bottleneck AST Formula Editor */}
            <div className="bi-card p-4 space-y-3 text-xs">
              <div className="font-bold text-sm flex items-center gap-2">
                <Sliders className="w-4 h-4" style={{ color: "var(--bi-primary)" }} />
                {isFa ? "موتور فرمول پویای امتیاز گلوگاه (AST ایمن)" : "Dynamic Bottleneck Formula Engine"}
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "نام قانون" : "Rule Name"}</label>
                <input
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">
                  {isFa ? "فرمول ریاضی (متغیرهای مجاز: avg_wait, p90_wait, sla_breach_pct, pending_count, rework_rate, flow_share, handoff_count)" : "Formula Expression"}
                </label>
                <textarea
                  rows={3}
                  dir="ltr"
                  value={ruleFormula}
                  onChange={(e) => setRuleFormula(e.target.value)}
                  {...buildAriaProps("bottleneck-formula", ruleError || undefined)}
                  className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono text-xs"
                  style={{ borderColor: ruleError ? "#ef4444" : "var(--bi-border)" }}
                />
                {ruleError && (
                  <p id="bottleneck-formula-error" className="text-[11px] text-red-500 mt-1">
                    {ruleError}
                  </p>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "آستانه هشدار (۰–۱۰۰)" : "Warning Threshold"}</label>
                  <input
                    type="number"
                    min={1}
                    max={99}
                    value={ruleWarn}
                    onChange={(e) => setRuleWarn(Number(e.target.value))}
                    className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
                <div>
                  <label className="block font-semibold mb-1">{isFa ? "آستانه بحرانی (۰–۱۰۰)" : "Critical Threshold"}</label>
                  <input
                    type="number"
                    min={2}
                    max={100}
                    value={ruleCrit}
                    onChange={(e) => setRuleCrit(Number(e.target.value))}
                    className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={ruleBusy}
                  onClick={handlePreviewRule}
                  className="px-3 py-1.5 rounded-lg border font-semibold"
                  style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
                >
                  {isFa ? "پیش‌نمایش تاثیر فرمول روی داده‌ها" : "Preview Impact"}
                </button>
                <button
                  type="button"
                  disabled={ruleBusy}
                  onClick={handleSaveRule}
                  className="px-3 py-1.5 rounded-lg text-white font-semibold"
                  style={{ background: "var(--bi-primary)" }}
                >
                  {isFa ? "ذخیره و فعال‌سازی فرمول" : "Save & Activate Rule"}
                </button>
              </div>

              {rulePreview?.preview_steps?.length > 0 && (
                <div className="pt-2 border-t space-y-1 max-h-56 overflow-auto" style={{ borderColor: "var(--bi-border)" }}>
                  <div className="font-semibold">{isFa ? "مقایسه امتیاز فعلی و جدید گام‌ها:" : "Score Impact Preview:"}</div>
                  {rulePreview.preview_steps.map((ps: any, i: number) => (
                    <div key={i} className="flex items-center justify-between py-1 border-b text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                      <span className="font-medium">{ps.step_name}</span>
                      <span className="font-mono">
                        {ps.previous_score} → <strong>{ps.new_score}</strong> ({ps.new_level})
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* New Process Modal */}
        {showNewModal && (
          <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
            <form onSubmit={handleCreateProcess} className="bi-card w-full max-w-md p-5 space-y-3 text-xs">
              <div className="font-bold text-sm">{isFa ? "ایجاد مدل فرآیند BPMN جدید" : "New BPMN Process"}</div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "نام فرآیند" : "Process Name"}</label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  {...buildAriaProps("new-proc-name", newErr || undefined)}
                  className="w-full px-3 py-2 rounded border bg-transparent"
                  style={{ borderColor: newErr ? "#ef4444" : "var(--bi-border)" }}
                  required
                />
                {newErr && <p id="new-proc-name-error" className="text-[11px] text-red-500 mt-1">{newErr}</p>}
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "دسته‌بندی" : "Category"}</label>
                <input
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value)}
                  className="w-full px-3 py-2 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "توضیحات" : "Description"}</label>
                <textarea
                  rows={2}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  className="w-full px-3 py-2 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button type="button" onClick={() => setShowNewModal(false)} className="px-3 py-1.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                  {isFa ? "انصراف" : "Cancel"}
                </button>
                <button type="submit" disabled={creatingProc} className="px-4 py-1.5 rounded text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
                  {creatingProc ? "..." : isFa ? "ایجاد و بازکردن در طراح" : "Create"}
                </button>
              </div>
            </form>
          </div>
        )}
      </div>
      </PermissionGuard>
    </AppShell>
  );
}
