"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ClipboardList,
  Copy,
  Database,
  Download,
  Edit3,
  FilePlus2,
  Lock,
  Plus,
  Rocket,
  Save,
  Send,
  Shield,
  Sparkles,
  Star,
  Trash2,
} from "lucide-react";
import AppShell from "@/components/layout/AppShell";
import PermissionGuard from "@/components/common/PermissionGuard";
import { apiDownload, apiFetch } from "@/lib/api";
import { useBi } from "@/lib/context";
import {
  buildAriaProps,
  isValidFlexibleDate,
  isValidIranianNationalId,
  normalizeDigits,
  parseApiFieldErrors,
  reportValidationTelemetry,
} from "@/lib/formValidation";

const ALL_25_FIELD_TYPES = [
  { id: "short_text", fa: "متن کوتاه" },
  { id: "long_text", fa: "متن بلند" },
  { id: "number", fa: "عدد صحیح" },
  { id: "decimal", fa: "عدد اعشاری" },
  { id: "currency", fa: "مبلغ ریالی / ارزی" },
  { id: "percent", fa: "درصد" },
  { id: "date", fa: "تاریخ میلادی" },
  { id: "jalali_date", fa: "تاریخ شمسی (جلالی)" },
  { id: "time", fa: "ساعت" },
  { id: "datetime", fa: "تاریخ و ساعت" },
  { id: "select", fa: "لیست تک‌انتخابی" },
  { id: "multiselect", fa: "لیست چندانتخابی" },
  { id: "radio", fa: "گزینه رادیویی" },
  { id: "checkbox", fa: "چک‌باکس تکی" },
  { id: "switch", fa: "سوئیچ بله/خیر" },
  { id: "file", fa: "آپلود فایل پیوست" },
  { id: "signature", fa: "امضای دیجیتال" },
  { id: "email", fa: "ایمیل" },
  { id: "phone", fa: "شماره تماس" },
  { id: "url", fa: "آدرس وب (URL)" },
  { id: "national_id", fa: "کد ملی ایران" },
  { id: "rating", fa: "امتیاز ستاره‌ای (۱ تا ۵)" },
  { id: "slider", fa: "اسلایدر عددی" },
  { id: "computed", fa: "فیلد محاسباتی (فرمول AST)" },
  { id: "lookup_dataset", fa: "انتخاب از دیتاست (Lookup)" },
];

function evalRuleClient(rule: any, vals: Record<string, any>): boolean {
  if (!rule || !rule.field) return true;
  const actual = vals[rule.field];
  const expected = rule.value;
  switch (rule.operator) {
    case "eq":
      return actual === expected || String(actual ?? "") === String(expected ?? "");
    case "neq":
      return String(actual ?? "") !== String(expected ?? "");
    case "gt":
      return Number(actual) > Number(expected);
    case "gte":
      return Number(actual) >= Number(expected);
    case "lt":
      return Number(actual) < Number(expected);
    case "lte":
      return Number(actual) <= Number(expected);
    case "contains":
      return String(actual ?? "").includes(String(expected ?? ""));
    case "is_empty":
      return actual === undefined || actual === null || actual === "";
    case "not_empty":
      return actual !== undefined && actual !== null && actual !== "";
    default:
      return true;
  }
}

function evalSimpleComputed(expr: string, vals: Record<string, any>): number | null {
  if (!expr) return null;
  try {
    let safe = expr;
    for (const [k, v] of Object.entries(vals)) {
      if (/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(k)) {
        const num = Number(normalizeDigits(String(v ?? 0)));
        if (!Number.isNaN(num)) {
          safe = safe.replace(new RegExp(`\\b${k}\\b`, "g"), String(num));
        }
      }
    }
    if (/[^0-9+\-*/().\s]/.test(safe)) return null;
    // eslint-disable-next-line no-new-func
    const res = Function(`"use strict"; return (${safe});`)();
    return typeof res === "number" && Number.isFinite(res) ? Math.round(res * 100) / 100 : null;
  } catch {
    return null;
  }
}

export default function FormsPage() {
  const { locale, showToast, dataRevision } = useBi();
  const isFa = locale === "fa";

  const [formsList, setFormsList] = useState<any[]>([]);
  const [selectedFormId, setSelectedFormId] = useState("");
  const [formDetail, setFormDetail] = useState<any | null>(null);
  const [activeTab, setActiveTab] = useState<"entry" | "builder" | "submissions" | "acl">("entry");

  // New form modal
  const [showNewModal, setShowNewModal] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newSlug, setNewSlug] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newErr, setNewErr] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  // Builder draft state
  const [sections, setSections] = useState<any[]>([]);
  const [fields, setFields] = useState<any[]>([]);
  const [selectedFieldIdx, setSelectedFieldIdx] = useState<number>(0);
  const [builderBusy, setBuilderBusy] = useState(false);
  const [processes, setProcesses] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<any[]>([]);
  const [dataSources, setDataSources] = useState<any[]>([]);
  const [linkProcessId, setLinkProcessId] = useState("");
  const [linkStepId, setLinkStepId] = useState("");

  // Live Data Entry state
  const [entryValues, setEntryValues] = useState<Record<string, any>>({});
  const [entryErrors, setEntryErrors] = useState<Record<string, string>>({});
  const [entrySummaryErr, setEntrySummaryErr] = useState<string | null>(null);
  const [submitBusy, setSubmitBusy] = useState(false);
  const [lastTrackingCode, setLastTrackingCode] = useState<string | null>(null);
  const [lookupOptions, setLookupOptions] = useState<Record<string, any[]>>({});

  // Submissions & Sync state
  const [submissions, setSubmissions] = useState<any[]>([]);
  const [subTotal, setSubTotal] = useState(0);
  const [subSearch, setSubSearch] = useState("");
  const [syncResult, setSyncResult] = useState<any | null>(null);
  const [editingSubId, setEditingSubId] = useState<string | null>(null);
  const [editingSubData, setEditingSubData] = useState<Record<string, any>>({});

  // ACL & Audit state
  const [aclRules, setAclRules] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [aclAction, setAclAction] = useState("submit");
  const [aclScope, setAclScope] = useState("own_only");
  const [aclSubjectType, setAclSubjectType] = useState("role");
  const [aclSubjectId, setAclSubjectId] = useState("viewer");
  const [aclEffect, setAclEffect] = useState("allow");
  const [draftSubmissionId, setDraftSubmissionId] = useState<string | null>(null);

  const loadForms = async (preferId?: string) => {
    try {
      const list = await apiFetch<any[]>("/forms");
      setFormsList(list);
      const tgt = preferId || selectedFormId || list[0]?.id || "";
      if (tgt) setSelectedFormId(tgt);
    } catch {
      // ignore
    }
  };

  const loadFormDetail = async (fid: string) => {
    if (!fid) return;
    try {
      const d = await apiFetch<any>(`/forms/${fid}`);
      setFormDetail(d);
      setLinkProcessId(d.form?.linked_process_id || "");
      setLinkStepId(d.form?.linked_step_id || "");
      setSections(d.sections || []);
      setFields(d.fields || []);
      setEntryValues({});
      setEntryErrors({});
      setEntrySummaryErr(null);
      setLastTrackingCode(null);
      setDraftSubmissionId(null);

      // Load lookup datasets or online data sources for lookup_dataset fields
      for (const fld of d.fields || []) {
        if (fld.field_type === "lookup_dataset" && (fld.lookup_config?.dataset_id || fld.lookup_config?.data_source_id)) {
          try {
            const opts = await apiFetch<any[]>(`/forms/${fid}/lookup/${encodeURIComponent(fld.field_key)}`);
            setLookupOptions((prev) => ({ ...prev, [fld.field_key]: opts }));
          } catch {
            // ignore
          }
        }
      }

      if (d.permissions?.can_view_submissions) {
        loadSubmissions(fid, "");
      } else {
        setSubmissions([]);
        setActiveTab("entry");
      }
      if (d.permissions?.can_manage_permissions) {
        loadAclAndAudit(fid);
      }
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const loadSubmissions = async (fid: string, q: string) => {
    try {
      const res = await apiFetch<any>(`/forms/${fid}/submissions?q=${encodeURIComponent(q)}&limit=100`);
      const list = res.submissions || [];
      setSubmissions(list);
      setSubTotal(list.length);
    } catch {
      setSubmissions([]);
    }
  };

  const loadAclAndAudit = async (fid: string) => {
    try {
      const [acls, logs] = await Promise.all([
        apiFetch<any[]>(`/forms/${fid}/permissions`),
        apiFetch<any[]>(`/forms/${fid}/audit-logs`),
      ]);
      setAclRules(acls);
      setAuditLogs(logs);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    setLookupOptions({});
    setSyncResult(null);
    loadForms().then(() => {
      if (selectedFormId) loadFormDetail(selectedFormId);
    });
    apiFetch<any[]>("/processes").then(setProcesses).catch(() => {});
    apiFetch<any[]>("/datasets").then(setDatasets).catch(() => {});
    apiFetch<any[]>("/data-sources").then(setDataSources).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataRevision]);

  useEffect(() => {
    if (selectedFormId) loadFormDetail(selectedFormId);
  }, [selectedFormId]);

  const computedEntryValues = useMemo(() => {
    const merged: Record<string, any> = { ...entryValues };
    for (const f of fields) {
      if (f.field_type === "computed" && f.formula_expression) {
        const res = evalSimpleComputed(f.formula_expression, merged);
        if (res !== null) merged[f.field_key] = res;
      }
    }
    return merged;
  }, [entryValues, fields]);

  const handleCreateForm = async (e: React.FormEvent) => {
    e.preventDefault();
    setNewErr(null);
    if (newTitle.trim().length < 2) {
      setNewErr(isFa ? "عنوان فرم حداقل ۲ کاراکتر باشد." : "Title min 2 chars.");
      return;
    }
    setCreating(true);
    try {
      const res = await apiFetch<any>("/forms", {
        method: "POST",
        body: JSON.stringify({
          title: newTitle.trim(),
          slug: newSlug.trim() || undefined,
          description: newDesc.trim(),
        }),
      });
      setShowNewModal(false);
      setNewTitle("");
      setNewSlug("");
      setNewDesc("");
      await loadForms(res.form_id);
      await loadFormDetail(res.form_id);
      setActiveTab("builder");
      showToast(isFa ? "فرم جدید ایجاد شد." : "Form created.");
    } catch (err: any) {
      setNewErr(parseApiFieldErrors(err).summary);
    } finally {
      setCreating(false);
    }
  };

  const handleSaveDraftSchema = async () => {
    if (!selectedFormId) return;
    setBuilderBusy(true);
    try {
      await apiFetch(`/forms/${selectedFormId}/draft`, {
        method: "PUT",
        body: JSON.stringify({
          linked_process_id: linkProcessId || null,
          linked_step_id: linkStepId || null,
          sections: sections.length > 0 ? sections : [{ section_key: "sec_main", title: "اطلاعات پایه", columns_count: 2, order_index: 0 }],
          fields: fields.map((f, idx) => ({ ...f, order_index: idx })),
        }),
      });
      showToast(isFa ? "پیش‌نویس ساختار فرم ذخیره شد." : "Draft form saved.");
      await loadFormDetail(selectedFormId);
    } catch (err: any) {
      showToast(err.message);
    } finally {
      setBuilderBusy(false);
    }
  };

  const handlePublishForm = async () => {
    if (!selectedFormId) return;
    try {
      await apiFetch(`/forms/${selectedFormId}/publish`, {
        method: "POST",
        body: JSON.stringify({ changelog: "انتشار رسمی فرم" }),
      });
      showToast(isFa ? "نسخه فرم منتشر شد و آماده ورود داده است." : "Form published.");
      await loadForms(selectedFormId);
      await loadFormDetail(selectedFormId);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleCloneDraft = async () => {
    if (!selectedFormId) return;
    try {
      await apiFetch(`/forms/${selectedFormId}/clone-draft`, { method: "POST" });
      showToast(isFa ? "پیش‌نویس ویرایش جدید از نسخه منتشرشده ساخته شد." : "Draft cloned.");
      await loadFormDetail(selectedFormId);
      setActiveTab("builder");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleFileAttachment = async (fieldKey: string, file: File) => {
    if (!selectedFormId) return;
    try {
      let sid = draftSubmissionId;
      if (!sid) {
        const draftRes = await apiFetch<any>(`/forms/${selectedFormId}/submit`, {
          method: "POST",
          body: JSON.stringify({ data: computedEntryValues, is_draft: true }),
        });
        sid = draftRes.submission_id;
        setDraftSubmissionId(sid);
      }
      const fd = new FormData();
      fd.append("submission_id", sid || "");
      fd.append("field_key", fieldKey);
      fd.append("file", file);
      const att = await apiFetch<any>(`/forms/${selectedFormId}/attachments`, {
        method: "POST",
        body: fd,
      });
      setEntryValues((prev) => ({
        ...prev,
        [fieldKey]: { attachment_id: att.id, filename: att.original_filename, size_bytes: att.file_size_bytes },
      }));
      showToast(isFa ? "فایل پیوست با موفقیت بارگذاری شد." : "Attachment uploaded.");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleSubmitEntry = async (isDraft: boolean) => {
    if (!selectedFormId) return;
    setEntryErrors({});
    setEntrySummaryErr(null);

    if (!isDraft) {
      const localErrs: Record<string, string> = {};
      for (const f of fields) {
        if (!evalRuleClient(f.visibility_rule, computedEntryValues)) continue;
        const val = computedEntryValues[f.field_key];
        const empty = val === undefined || val === null || val === "" || (Array.isArray(val) && val.length === 0);
        const condReq = f.required_rule && evalRuleClient(f.required_rule, computedEntryValues);
        if ((f.is_required || condReq) && empty && f.field_type !== "computed") {
          localErrs[f.field_key] = isFa ? `تکمیل فیلد «${f.label}» الزامی است.` : `${f.label} is required.`;
          reportValidationTelemetry({ formName: formDetail?.form?.slug || "dynamic_form", route: "/forms", fieldKey: f.field_key, errorCode: "required", locale });
          continue;
        }
        if (!empty) {
          if (f.field_type === "national_id" && !isValidIranianNationalId(String(val))) {
            localErrs[f.field_key] = isFa ? "کد ملی نامعتبر است." : "Invalid National ID.";
          }
          if (f.field_type === "jalali_date" && !isValidFlexibleDate(String(val))) {
            localErrs[f.field_key] = isFa ? "تاریخ شمسی باید به صورت YYYY/MM/DD معتبر باشد." : "Invalid Jalali date.";
          }
        }
      }
      if (Object.keys(localErrs).length > 0) {
        setEntryErrors(localErrs);
        setEntrySummaryErr(Object.values(localErrs)[0]);
        return;
      }
    }

    setSubmitBusy(true);
    try {
      const res = await apiFetch<any>(`/forms/${selectedFormId}/submit`, {
        method: "POST",
        body: JSON.stringify({
          data: computedEntryValues,
          is_draft: isDraft,
          client_request_id: `req-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        }),
      });
      setLastTrackingCode(res.tracking_code);
      showToast(
        isFa
          ? `فرم با کد رهگیری ${res.tracking_code} با موفقیت ثبت شد.`
          : `Submitted with tracking code ${res.tracking_code}.`
      );
      if (!isDraft) setEntryValues({});
      if (formDetail?.permissions?.can_view_submissions) {
        await loadSubmissions(selectedFormId, subSearch);
      }
    } catch (err: any) {
      const parsed = parseApiFieldErrors(err);
      setEntryErrors(parsed.fieldErrors);
      setEntrySummaryErr(parsed.summary);
    } finally {
      setSubmitBusy(false);
    }
  };

  const handleSyncToDataset = async () => {
    if (!selectedFormId) return;
    try {
      const res = await apiFetch<any>(`/forms/${selectedFormId}/sync-dataset`, { method: "POST" });
      setSyncResult(res);
      showToast(isFa ? `همگام‌سازی زنده با دیتاست BI انجام شد (${res.rows_synced} ردیف).` : `Synced ${res.rows_synced} rows to BI.`);
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleDeleteForm = async () => {
    if (!selectedFormId) return;
    if (typeof window !== "undefined" && !window.confirm(isFa ? "آیا از حذف این فرم اطمینان دارید؟" : "Delete this form?")) {
      return;
    }
    try {
      await apiFetch(`/forms/${selectedFormId}`, { method: "DELETE" });
      showToast(isFa ? "فرم با موفقیت حذف شد." : "Form deleted.");
      setSelectedFormId("");
      setFormDetail(null);
      await loadForms();
    } catch (err: any) {
      showToast(err?.message || "خطا در حذف فرم");
    }
  };

  const moveBuilderField = (idx: number, delta: -1 | 1) => {
    const target = idx + delta;
    if (target < 0 || target >= fields.length) return;
    const next = [...fields];
    const [item] = next.splice(idx, 1);
    next.splice(target, 0, item);
    setFields(next);
    setSelectedFieldIdx(target);
  };

  const handleSaveEditedSubmission = async () => {
    if (!selectedFormId || !editingSubId) return;
    try {
      await apiFetch(`/forms/${selectedFormId}/submissions/${editingSubId}`, {
        method: "PUT",
        body: JSON.stringify({ data: editingSubData }),
      });
      setEditingSubId(null);
      await loadSubmissions(selectedFormId, subSearch);
      showToast(isFa ? "ثبت ویرایش و در تاریخچه ممیزی ذخیره شد." : "Submission updated.");
    } catch (err: any) {
      showToast(parseApiFieldErrors(err).summary);
    }
  };

  const handleDeleteSubmission = async (sid: string) => {
    if (!selectedFormId) return;
    try {
      await apiFetch(`/forms/${selectedFormId}/submissions/${sid}`, { method: "DELETE" });
      await loadSubmissions(selectedFormId, subSearch);
      showToast(isFa ? "ثبت انتخاب‌شده حذف شد." : "Submission deleted.");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const handleAddAcl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFormId || !aclSubjectId.trim()) return;
    try {
      const nextRules = [
        ...aclRules.map((r) => ({
          subject_type: r.subject_type,
          subject_id: r.subject_id,
          action: r.action,
          effect: r.effect || "allow",
          row_scope: r.row_scope || "own_only",
        })),
        {
          subject_type: aclSubjectType,
          subject_id: aclSubjectId.trim(),
          action: aclAction,
          effect: aclEffect,
          row_scope: aclScope,
        },
      ];
      await apiFetch(`/forms/${selectedFormId}/permissions`, {
        method: "PUT",
        body: JSON.stringify({ rules: nextRules }),
      });
      await loadAclAndAudit(selectedFormId);
      showToast(isFa ? "قانون دسترسی فرم ذخیره شد." : "ACL rule saved.");
    } catch (err: any) {
      showToast(err.message);
    }
  };

  const perms = formDetail?.permissions || {};
  const isDraftForm = formDetail?.version && !formDetail.version.is_immutable;
  const activeField = fields[selectedFieldIdx] || null;

  return (
    <AppShell>
      <PermissionGuard anyOf={[["form", "create"], ["form", "edit"], ["form", "submit"], ["form", "view"]]} fallbackPath="/dashboards">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold flex items-center gap-2">
              <ClipboardList className="w-5 h-5" style={{ color: "var(--bi-primary)" }} />
              {isFa ? "فرم‌ساز پویا، ورود داده سازمانی و اتصال زنده به BI" : "Dynamic Form Builder, Data Entry & Live BI Sync"}
            </h1>
            <p className="text-xs mt-0.5" style={{ color: "var(--bi-muted)" }}>
              {isFa
                ? "۲۵ نوع فیلد استاندارد و شمسی، قواعد شرطی و محاسباتی، کنترل دسترسی مجزای ثبت و مشاهده، و خروجی مستقیم دیتاست BI"
                : "25 field types, conditional & computed rules, strict submit vs view_submissions ACLs, and direct live BI dataset sync"}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedFormId}
              onChange={(e) => setSelectedFormId(e.target.value)}
              className="px-3 py-1.5 rounded-lg border text-xs bg-transparent min-w-[220px]"
              style={{ borderColor: "var(--bi-border)" }}
            >
              {formsList.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.title} ({f.status})
                </option>
              ))}
            </select>
            {perms.can_edit !== false && (
              <button
                type="button"
                onClick={() => setShowNewModal(true)}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold text-white flex items-center gap-1.5"
                style={{ background: "var(--bi-primary)" }}
              >
                <FilePlus2 className="w-3.5 h-3.5" />
                {isFa ? "فرم جدید" : "New Form"}
              </button>
            )}
            {perms.can_delete && selectedFormId && (
              <button
                type="button"
                onClick={handleDeleteForm}
                className="px-2.5 py-1.5 rounded-lg border border-red-500/40 text-red-500 text-xs font-semibold flex items-center gap-1"
              >
                <Trash2 className="w-3.5 h-3.5" />
                {isFa ? "حذف فرم" : "Delete Form"}
              </button>
            )}
          </div>
        </div>

        {/* Strict RBAC-gated Tabs */}
        <div className="flex flex-wrap gap-2 border-b pb-2" style={{ borderColor: "var(--bi-border)" }}>
          <button
            type="button"
            onClick={() => setActiveTab("entry")}
            className="px-3 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5"
            style={{ background: activeTab === "entry" ? "var(--bi-primary)" : "transparent", color: activeTab === "entry" ? "#fff" : "var(--bi-text)" }}
          >
            <Send className="w-3.5 h-3.5" />
            {isFa ? "تکمیل و ثبت فرم" : "Fill & Submit Form"}
          </button>

          {perms.can_edit && (
            <button
              type="button"
              onClick={() => setActiveTab("builder")}
              className="px-3 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5"
              style={{ background: activeTab === "builder" ? "var(--bi-primary)" : "transparent", color: activeTab === "builder" ? "#fff" : "var(--bi-text)" }}
            >
              <Sparkles className="w-3.5 h-3.5" />
              {isFa ? "طراح فیلدها و قوانین (Builder)" : "Form Builder"}
            </button>
          )}

          {perms.can_view_submissions && (
            <button
              type="button"
              onClick={() => setActiveTab("submissions")}
              className="px-3 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5"
              style={{ background: activeTab === "submissions" ? "var(--bi-primary)" : "transparent", color: activeTab === "submissions" ? "#fff" : "var(--bi-text)" }}
            >
              <Database className="w-3.5 h-3.5" />
              {isFa ? `داده‌های ثبت‌شده (${subTotal}) و اتصال BI` : `Submissions (${subTotal}) & BI Sync`}
            </button>
          )}

          {perms.can_manage_permissions && (
            <button
              type="button"
              onClick={() => setActiveTab("acl")}
              className="px-3 py-2 rounded-lg text-xs font-semibold flex items-center gap-1.5"
              style={{ background: activeTab === "acl" ? "var(--bi-primary)" : "transparent", color: activeTab === "acl" ? "#fff" : "var(--bi-text)" }}
            >
              <Shield className="w-3.5 h-3.5" />
              {isFa ? "دسترسی‌های فرم و لاگ ممیزی" : "Form ACL & Audit"}
            </button>
          )}
        </div>

        {/* TAB 1: LIVE DATA ENTRY RUNNER */}
        {activeTab === "entry" && formDetail && (
          <div className="bi-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3" style={{ borderColor: "var(--bi-border)" }}>
              <div>
                <h2 className="text-base font-bold">{formDetail.form?.title}</h2>
                <p className="text-xs" style={{ color: "var(--bi-muted)" }}>{formDetail.form?.description}</p>
              </div>
              <span className="text-xs px-2.5 py-1 rounded-full bg-slate-500/10 font-mono">
                v{formDetail.version?.version_number || 1} ({formDetail.version?.status})
              </span>
            </div>

            {lastTrackingCode && (
              <div className="p-3 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-xs flex items-center gap-2 text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>
                  {isFa ? "ثبت با موفقیت انجام شد. کد رهگیری شما:" : "Submitted successfully. Tracking code:"}{" "}
                  <strong className="font-mono">{lastTrackingCode}</strong>
                </span>
              </div>
            )}

            {entrySummaryErr && (
              <div className="p-3 rounded-lg border border-red-500/40 bg-red-500/10 text-xs text-red-600">
                {entrySummaryErr}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
              {fields.map((f) => {
                if (!evalRuleClient(f.visibility_rule, computedEntryValues)) return null;
                const val = computedEntryValues[f.field_key] ?? "";
                const err = entryErrors[f.field_key];
                const condReq = f.required_rule && evalRuleClient(f.required_rule, computedEntryValues);
                const req = Boolean(f.is_required || condReq);
                const setVal = (v: any) => setEntryValues((prev) => ({ ...prev, [f.field_key]: v }));

                return (
                  <div key={f.field_key} className={f.field_type === "long_text" ? "md:col-span-2" : ""}>
                    <label className="block font-semibold mb-1">
                      {f.label} {req && <span className="text-red-500">*</span>}
                    </label>

                    {f.field_type === "long_text" ? (
                      <textarea
                        rows={3}
                        value={String(val)}
                        onChange={(e) => setVal(e.target.value)}
                        {...buildAriaProps(`fld-${f.field_key}`, err)}
                        className="w-full px-3 py-2 rounded-lg border bg-transparent"
                        style={{ borderColor: err ? "#ef4444" : "var(--bi-border)" }}
                      />
                    ) : f.field_type === "select" ? (
                      <select
                        value={String(val)}
                        onChange={(e) => setVal(e.target.value)}
                        {...buildAriaProps(`fld-${f.field_key}`, err)}
                        className="w-full px-3 py-2 rounded-lg border bg-transparent"
                        style={{ borderColor: err ? "#ef4444" : "var(--bi-border)" }}
                      >
                        <option value="">{isFa ? "انتخاب کنید..." : "Select..."}</option>
                        {(f.options || []).map((o: any, oi: number) => (
                          <option key={oi} value={o.value}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    ) : f.field_type === "radio" ? (
                      <div className="flex flex-wrap gap-3 py-1.5">
                        {(f.options || []).map((o: any, oi: number) => (
                          <label key={oi} className="flex items-center gap-1.5 cursor-pointer">
                            <input
                              type="radio"
                              name={`fld-radio-${f.field_key}`}
                              checked={String(val) === String(o.value)}
                              onChange={() => setVal(o.value)}
                            />
                            <span>{o.label}</span>
                          </label>
                        ))}
                      </div>
                    ) : f.field_type === "multiselect" ? (
                      <div className="flex flex-wrap gap-2 py-1">
                        {(f.options || []).map((o: any, oi: number) => {
                          const arr = Array.isArray(val) ? val : [];
                          const checked = arr.includes(o.value);
                          return (
                            <label
                              key={oi}
                              className={`px-2.5 py-1 rounded-full border cursor-pointer flex items-center gap-1.5 ${
                                checked ? "bg-blue-500/15 border-blue-500 text-blue-600 font-semibold" : ""
                              }`}
                              style={!checked ? { borderColor: "var(--bi-border)" } : undefined}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  if (e.target.checked) setVal([...arr, o.value]);
                                  else setVal(arr.filter((x: any) => x !== o.value));
                                }}
                                className="hidden"
                              />
                              <span>{o.label}</span>
                            </label>
                          );
                        })}
                      </div>
                    ) : f.field_type === "lookup_dataset" ? (
                      <select
                        value={String(val)}
                        onChange={(e) => setVal(e.target.value)}
                        className="w-full px-3 py-2 rounded-lg border bg-transparent"
                        style={{ borderColor: err ? "#ef4444" : "var(--bi-border)" }}
                      >
                        <option value="">{isFa ? "انتخاب از منبع متصل..." : "Select from connected source..."}</option>
                        {(lookupOptions[f.field_key] || []).map((o: any, oi: number) => (
                          <option key={oi} value={o.value}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    ) : f.field_type === "checkbox" ? (
                      <label className="flex items-center gap-2 py-2 cursor-pointer">
                        <input type="checkbox" checked={Boolean(val)} onChange={(e) => setVal(e.target.checked)} />
                        <span>{f.help_text || (isFa ? "بله / تایید" : "Yes")}</span>
                      </label>
                    ) : f.field_type === "switch" ? (
                      <button
                        type="button"
                        role="switch"
                        aria-checked={Boolean(val)}
                        onClick={() => setVal(!Boolean(val))}
                        className={`px-3 py-1.5 rounded-full border font-semibold flex items-center gap-2 ${
                          val ? "bg-emerald-600 text-white border-emerald-600" : ""
                        }`}
                        style={!val ? { borderColor: "var(--bi-border)" } : undefined}
                      >
                        <span className={`w-2.5 h-2.5 rounded-full ${val ? "bg-white" : "bg-slate-400"}`} />
                        <span>{val ? (isFa ? "فعال (بله)" : "ON") : (isFa ? "غیرفعال (خیر)" : "OFF")}</span>
                      </button>
                    ) : f.field_type === "rating" ? (
                      <div className="flex items-center gap-1 py-1.5">
                        {[1, 2, 3, 4, 5].map((starVal) => (
                          <button
                            key={starVal}
                            type="button"
                            onClick={() => setVal(starVal)}
                            className="p-1"
                            title={`${starVal}/5`}
                          >
                            <Star
                              className={`w-5 h-5 ${
                                Number(val || 0) >= starVal ? "fill-amber-400 text-amber-400" : "text-slate-400"
                              }`}
                            />
                          </button>
                        ))}
                        <span className="text-[11px] font-mono ms-2">{Number(val || 0)}/5</span>
                      </div>
                    ) : f.field_type === "slider" ? (
                      <div className="flex items-center gap-3 py-1.5">
                        <input
                          type="range"
                          min={Number(f.validation_rules?.min ?? 0)}
                          max={Number(f.validation_rules?.max ?? 100)}
                          value={Number(val === "" ? (f.validation_rules?.min ?? 0) : val)}
                          onChange={(e) => setVal(Number(e.target.value))}
                          className="flex-1"
                        />
                        <span className="font-mono font-bold px-2 py-0.5 rounded bg-slate-500/15">
                          {val === "" ? (f.validation_rules?.min ?? 0) : val}
                        </span>
                      </div>
                    ) : f.field_type === "signature" ? (
                      <div className="space-y-1">
                        <input
                          type="text"
                          value={String(val)}
                          onChange={(e) => setVal(e.target.value)}
                          placeholder={isFa ? "نام و امضای تایید دیجیتال خود را وارد کنید..." : "Type digital signature..."}
                          {...buildAriaProps(`fld-${f.field_key}`, err)}
                          className="w-full px-3 py-2 rounded-lg border border-dashed bg-transparent italic font-serif"
                          style={{ borderColor: err ? "#ef4444" : "var(--bi-border)" }}
                        />
                      </div>
                    ) : f.field_type === "file" ? (
                      <div className="space-y-1">
                        <input
                          type="file"
                          onChange={(e) => e.target.files?.[0] && handleFileAttachment(f.field_key, e.target.files[0])}
                          className="w-full px-2 py-1.5 rounded-lg border bg-transparent"
                          style={{ borderColor: "var(--bi-border)" }}
                        />
                        {val?.filename && <div className="text-[11px] text-emerald-600">✓ {val.filename}</div>}
                      </div>
                    ) : f.field_type === "computed" ? (
                      <input
                        readOnly
                        value={val === "" ? "—" : String(val)}
                        className="w-full px-3 py-2 rounded-lg border bg-slate-500/10 font-mono font-bold"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                    ) : (
                      <input
                        type={
                          f.field_type === "number" || f.field_type === "decimal" || f.field_type === "currency" || f.field_type === "percent"
                            ? "number"
                            : f.field_type === "date"
                            ? "date"
                            : f.field_type === "time"
                            ? "time"
                            : f.field_type === "datetime"
                            ? "datetime-local"
                            : f.field_type === "email"
                            ? "email"
                            : f.field_type === "phone"
                            ? "tel"
                            : f.field_type === "url"
                            ? "url"
                            : "text"
                        }
                        step={f.field_type === "decimal" || f.field_type === "percent" ? "any" : undefined}
                        dir={f.field_type === "national_id" || f.field_type === "jalali_date" || f.field_type === "email" || f.field_type === "url" || f.field_type === "phone" ? "ltr" : undefined}
                        placeholder={f.placeholder || (f.field_type === "jalali_date" ? "1405/08/25" : "")}
                        value={String(val)}
                        onChange={(e) => setVal(e.target.value)}
                        {...buildAriaProps(`fld-${f.field_key}`, err)}
                        className="w-full px-3 py-2 rounded-lg border bg-transparent"
                        style={{ borderColor: err ? "#ef4444" : "var(--bi-border)" }}
                      />
                    )}
                    {f.help_text && f.field_type !== "checkbox" && f.field_type !== "switch" && (
                      <div className="text-[10px] mt-0.5" style={{ color: "var(--bi-muted)" }}>{f.help_text}</div>
                    )}
                    {err && (
                      <p id={`fld-${f.field_key}-error`} className="text-[11px] text-red-500 mt-1">
                        {err}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>

            {perms.can_submit && (
              <div className="flex flex-wrap justify-end gap-2 pt-3 border-t" style={{ borderColor: "var(--bi-border)" }}>
                <button
                  type="button"
                  disabled={submitBusy}
                  onClick={() => handleSubmitEntry(true)}
                  className="px-4 py-2 rounded-lg border text-xs font-semibold"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  {isFa ? "ذخیره پیش‌نویس موقت" : "Save Draft"}
                </button>
                <button
                  type="button"
                  disabled={submitBusy}
                  onClick={() => handleSubmitEntry(false)}
                  className="px-5 py-2 rounded-lg text-white text-xs font-semibold flex items-center gap-1.5"
                  style={{ background: "var(--bi-primary)" }}
                >
                  <Send className="w-3.5 h-3.5" />
                  {submitBusy ? "..." : isFa ? "ثبت نهایی فرم" : "Submit Form"}
                </button>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: FORM BUILDER */}
        {activeTab === "builder" && perms.can_edit && formDetail && (
          <div className="space-y-4 text-xs">
            <div className="bi-card p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold">
                  v{formDetail.version?.version_number} ({formDetail.version?.status})
                </span>
                <select
                  value={linkProcessId}
                  onChange={(e) => setLinkProcessId(e.target.value)}
                  className="px-2 py-1 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <option value="">{isFa ? "— بدون اتصال به فرآیند BPMN —" : "— Unlinked —"}</option>
                  {processes.map((p) => (
                    <option key={p.id} value={p.id}>
                      BPMN: {p.name}
                    </option>
                  ))}
                </select>
                {linkProcessId && (
                  <input
                    value={linkStepId}
                    onChange={(e) => setLinkStepId(e.target.value)}
                    placeholder={isFa ? "شناسه گام BPMN (مثلاً Activity_...)" : "BPMN step id"}
                    className="px-2 py-1 rounded border bg-transparent"
                    style={{ borderColor: "var(--bi-border)" }}
                  />
                )}
              </div>

              <div className="flex flex-wrap gap-2">
                {isDraftForm ? (
                  <>
                    <button
                      type="button"
                      disabled={builderBusy}
                      onClick={handleSaveDraftSchema}
                      className="px-3 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1"
                      style={{ background: "var(--bi-primary)" }}
                    >
                      <Save className="w-3.5 h-3.5" />
                      {isFa ? "ذخیره پیش‌نویس" : "Save Draft"}
                    </button>
                    <button
                      type="button"
                      onClick={handlePublishForm}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold flex items-center gap-1"
                    >
                      <Rocket className="w-3.5 h-3.5" />
                      {isFa ? "انتشار رسمی نسخه" : "Publish Version"}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={handleCloneDraft}
                    className="px-3 py-1.5 rounded-lg border font-semibold flex items-center gap-1"
                    style={{ borderColor: "var(--bi-primary)", color: "var(--bi-primary)" }}
                  >
                    <Copy className="w-3.5 h-3.5" />
                    {isFa ? "ساخت پیش‌نویس جدید برای ویرایش" : "Clone to Draft"}
                  </button>
                )}
              </div>
            </div>

            {!isDraftForm && (
              <div className="p-3 rounded-lg border border-amber-500/40 bg-amber-500/10 flex items-center gap-2 text-amber-600">
                <Lock className="w-4 h-4" />
                {isFa ? "این نسخه منتشرشده و غیرقابل‌تغییر است. برای تغییر فیلدها روی «ساخت پیش‌نویس جدید» کلیک کنید." : "Published version is immutable. Clone to draft to edit."}
              </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              {/* Field list */}
              <div className="lg:col-span-5 bi-card p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-bold">{isFa ? `فیلدهای فرم (${fields.length})` : `Fields (${fields.length})`}</span>
                  {isDraftForm && (
                    <button
                      type="button"
                      onClick={() => {
                        const key = `field_${fields.length + 1}`;
                        setFields((prev) => [
                          ...prev,
                          {
                            field_key: key,
                            label: `فیلد جدید ${fields.length + 1}`,
                            field_type: "short_text",
                            section_key: sections[0]?.section_key || "sec_main",
                            is_required: false,
                          },
                        ]);
                        setSelectedFieldIdx(fields.length);
                      }}
                      className="px-2 py-1 rounded border flex items-center gap-1"
                      style={{ borderColor: "var(--bi-border)" }}
                    >
                      <Plus className="w-3 h-3" /> {isFa ? "افزودن فیلد" : "Add Field"}
                    </button>
                  )}
                </div>
                <div className="space-y-1.5 max-h-96 overflow-auto">
                  {fields.map((f, idx) => (
                    <div
                      key={idx}
                      onClick={() => setSelectedFieldIdx(idx)}
                      className={`p-2 rounded border cursor-pointer flex items-center justify-between ${
                        idx === selectedFieldIdx ? "border-blue-500 bg-blue-500/10" : ""
                      }`}
                      style={idx !== selectedFieldIdx ? { borderColor: "var(--bi-border)" } : undefined}
                    >
                      <div>
                        <div className="font-semibold">
                          {f.label} {f.is_required ? "*" : ""}
                        </div>
                        <div className="text-[10px] font-mono" style={{ color: "var(--bi-muted)" }}>
                          {f.field_key} · {f.field_type}
                        </div>
                      </div>
                      {isDraftForm && (
                        <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => moveBuilderField(idx, -1)}
                            className="p-1 rounded hover:bg-slate-500/15 disabled:opacity-30"
                            title={isFa ? "انتقال به بالا" : "Move Up"}
                          >
                            <ArrowUp className="w-3 h-3" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === fields.length - 1}
                            onClick={() => moveBuilderField(idx, 1)}
                            className="p-1 rounded hover:bg-slate-500/15 disabled:opacity-30"
                            title={isFa ? "انتقال به پایین" : "Move Down"}
                          >
                            <ArrowDown className="w-3 h-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setFields((prev) => prev.filter((_, i) => i !== idx));
                              if (selectedFieldIdx >= fields.length - 1) {
                                setSelectedFieldIdx(Math.max(0, fields.length - 2));
                              }
                            }}
                            className="p-1 text-red-500"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Field inspector */}
              <div className="lg:col-span-7 bi-card p-4 space-y-3">
                {!activeField ? (
                  <div style={{ color: "var(--bi-muted)" }}>{isFa ? "یک فیلد را انتخاب یا اضافه کنید." : "Select a field."}</div>
                ) : (
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold mb-1">{isFa ? "برچسب نمایشی" : "Label"}</label>
                      <input
                        disabled={!isDraftForm}
                        value={activeField.label || ""}
                        onChange={(e) => {
                          const next = [...fields];
                          next[selectedFieldIdx] = { ...activeField, label: e.target.value };
                          setFields(next);
                        }}
                        className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                    </div>
                    <div>
                      <label className="block font-semibold mb-1">{isFa ? "کلید دیتابیس (slug)" : "Field Key"}</label>
                      <input
                        disabled={!isDraftForm}
                        dir="ltr"
                        value={activeField.field_key || ""}
                        onChange={(e) => {
                          const next = [...fields];
                          next[selectedFieldIdx] = { ...activeField, field_key: e.target.value.replace(/[^a-zA-Z0-9_]/g, "_") };
                          setFields(next);
                        }}
                        className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                    </div>
                    <div>
                      <label className="block font-semibold mb-1">{isFa ? "نوع فیلد (۲۵ نوع)" : "Field Type (25 types)"}</label>
                      <select
                        disabled={!isDraftForm}
                        value={activeField.field_type || "short_text"}
                        onChange={(e) => {
                          const next = [...fields];
                          next[selectedFieldIdx] = { ...activeField, field_type: e.target.value };
                          setFields(next);
                        }}
                        className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      >
                        {ALL_25_FIELD_TYPES.map((ft) => (
                          <option key={ft.id} value={ft.id}>
                            {isFa ? `${ft.fa} (${ft.id})` : ft.id}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="flex items-end pb-1.5">
                      <label className="flex items-center gap-2 font-semibold">
                        <input
                          disabled={!isDraftForm}
                          type="checkbox"
                          checked={Boolean(activeField.is_required)}
                          onChange={(e) => {
                            const next = [...fields];
                            next[selectedFieldIdx] = { ...activeField, is_required: e.target.checked };
                            setFields(next);
                          }}
                        />
                        <span>{isFa ? "فیلد اجباری است" : "Required Field"}</span>
                      </label>
                    </div>

                    {activeField.field_type === "computed" && (
                      <div className="col-span-2">
                        <label className="block font-semibold mb-1">{isFa ? "فرمول محاسبه (AST)" : "Formula Expression"}</label>
                        <input
                          disabled={!isDraftForm}
                          dir="ltr"
                          value={activeField.formula_expression || ""}
                          onChange={(e) => {
                            const next = [...fields];
                            next[selectedFieldIdx] = { ...activeField, formula_expression: e.target.value };
                            setFields(next);
                          }}
                          placeholder="unit_amount * quantity"
                          className="w-full px-2.5 py-1.5 rounded border bg-transparent font-mono"
                          style={{ borderColor: "var(--bi-border)" }}
                        />
                      </div>
                    )}

                    {(activeField.field_type === "select" || activeField.field_type === "multiselect" || activeField.field_type === "radio") && (
                      <div className="col-span-2">
                        <label className="block font-semibold mb-1">{isFa ? "گزینه‌ها (هر سطر: مقدار:برچسب)" : "Options (value:label per line)"}</label>
                        <textarea
                          disabled={!isDraftForm}
                          rows={3}
                          value={(activeField.options || []).map((o: any) => `${o.value}:${o.label}`).join("\n")}
                          onChange={(e) => {
                            const opts = e.target.value
                              .split("\n")
                              .filter(Boolean)
                              .map((line) => {
                                const [v, ...rest] = line.split(":");
                                return { value: v.trim(), label: (rest.join(":") || v).trim() };
                              });
                            const next = [...fields];
                            next[selectedFieldIdx] = { ...activeField, options: opts };
                            setFields(next);
                          }}
                          className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                          style={{ borderColor: "var(--bi-border)" }}
                        />
                      </div>
                    )}

                    {activeField.field_type === "lookup_dataset" && (
                      <div className="col-span-2 space-y-2 p-2.5 rounded border" style={{ borderColor: "var(--bi-border)" }}>
                        <div className="grid grid-cols-3 gap-2">
                          <select
                            disabled={!isDraftForm}
                            value={activeField.lookup_config?.source_type || (activeField.lookup_config?.data_source_id ? "data_source" : "dataset")}
                            onChange={(e) => {
                              const next = [...fields];
                              next[selectedFieldIdx] = {
                                ...activeField,
                                lookup_config: { ...(activeField.lookup_config || {}), source_type: e.target.value },
                              };
                              setFields(next);
                            }}
                            className="px-2 py-1.5 rounded border bg-transparent"
                            style={{ borderColor: "var(--bi-border)" }}
                          >
                            <option value="dataset">{isFa ? "دیتاست BI آفلاین" : "Offline BI Dataset"}</option>
                            <option value="data_source">{isFa ? "پایگاه‌داده آنلاین (Data Source)" : "Online Data Source"}</option>
                          </select>

                          {(activeField.lookup_config?.source_type || (activeField.lookup_config?.data_source_id ? "data_source" : "dataset")) === "data_source" ? (
                            <select
                              disabled={!isDraftForm}
                              value={activeField.lookup_config?.data_source_id || ""}
                              onChange={(e) => {
                                const next = [...fields];
                                next[selectedFieldIdx] = {
                                  ...activeField,
                                  lookup_config: { ...(activeField.lookup_config || {}), source_type: "data_source", data_source_id: e.target.value },
                                };
                                setFields(next);
                              }}
                              className="col-span-2 px-2 py-1.5 rounded border bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            >
                              <option value="">{isFa ? "انتخاب پایگاه‌داده آنلاین..." : "Select Data Source..."}</option>
                              {dataSources.map((src) => (
                                <option key={src.id} value={src.id}>{src.name} ({src.source_type})</option>
                              ))}
                            </select>
                          ) : (
                            <select
                              disabled={!isDraftForm}
                              value={activeField.lookup_config?.dataset_id || ""}
                              onChange={(e) => {
                                const next = [...fields];
                                next[selectedFieldIdx] = {
                                  ...activeField,
                                  lookup_config: { ...(activeField.lookup_config || {}), source_type: "dataset", dataset_id: e.target.value },
                                };
                                setFields(next);
                              }}
                              className="col-span-2 px-2 py-1.5 rounded border bg-transparent"
                              style={{ borderColor: "var(--bi-border)" }}
                            >
                              <option value="">{isFa ? "انتخاب دیتاست" : "Dataset"}</option>
                              {datasets.map((d) => (
                                <option key={d.id} value={d.id}>{d.name}</option>
                              ))}
                            </select>
                          )}
                        </div>
                        {(activeField.lookup_config?.source_type || (activeField.lookup_config?.data_source_id ? "data_source" : "dataset")) === "data_source" && (
                          <div className="grid grid-cols-2 gap-2">
                            <input
                              disabled={!isDraftForm}
                              dir="ltr"
                              placeholder="table_name (e.g. branches)"
                              value={activeField.lookup_config?.table_name || ""}
                              onChange={(e) => {
                                const next = [...fields];
                                next[selectedFieldIdx] = {
                                  ...activeField,
                                  lookup_config: { ...(activeField.lookup_config || {}), table_name: e.target.value },
                                };
                                setFields(next);
                              }}
                              className="px-2 py-1.5 rounded border bg-transparent font-mono"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                            <input
                              disabled={!isDraftForm}
                              dir="ltr"
                              placeholder="SELECT id, title FROM ... (optional)"
                              value={activeField.lookup_config?.sql_query || ""}
                              onChange={(e) => {
                                const next = [...fields];
                                next[selectedFieldIdx] = {
                                  ...activeField,
                                  lookup_config: { ...(activeField.lookup_config || {}), sql_query: e.target.value },
                                };
                                setFields(next);
                              }}
                              className="px-2 py-1.5 rounded border bg-transparent font-mono"
                              style={{ borderColor: "var(--bi-border)" }}
                            />
                          </div>
                        )}
                        <div className="grid grid-cols-2 gap-2">
                          <input
                            disabled={!isDraftForm}
                            dir="ltr"
                            placeholder="label_column"
                            value={activeField.lookup_config?.label_column || ""}
                            onChange={(e) => {
                              const next = [...fields];
                              next[selectedFieldIdx] = {
                                ...activeField,
                                lookup_config: { ...(activeField.lookup_config || {}), label_column: e.target.value },
                              };
                              setFields(next);
                            }}
                            className="px-2 py-1.5 rounded border bg-transparent font-mono"
                            style={{ borderColor: "var(--bi-border)" }}
                          />
                          <input
                            disabled={!isDraftForm}
                            dir="ltr"
                            placeholder="value_column"
                            value={activeField.lookup_config?.value_column || ""}
                            onChange={(e) => {
                              const next = [...fields];
                              next[selectedFieldIdx] = {
                                ...activeField,
                                lookup_config: { ...(activeField.lookup_config || {}), value_column: e.target.value },
                              };
                              setFields(next);
                            }}
                            className="px-2 py-1.5 rounded border bg-transparent font-mono"
                            style={{ borderColor: "var(--bi-border)" }}
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* TAB 3: SUBMISSIONS GOVERNANCE & BI DATASET SYNC */}
        {activeTab === "submissions" && perms.can_view_submissions && (
          <div className="space-y-4 text-xs">
            <div className="bi-card p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <input
                  value={subSearch}
                  onChange={(e) => setSubSearch(e.target.value)}
                  placeholder={isFa ? "جستجو در ثبت‌ها یا کد رهگیری..." : "Search submissions..."}
                  className="px-3 py-1.5 rounded-lg border bg-transparent min-w-[220px]"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <button
                  type="button"
                  onClick={() => loadSubmissions(selectedFormId, subSearch)}
                  className="px-3 py-1.5 rounded-lg border font-semibold"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  {isFa ? "جستجو" : "Search"}
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => apiDownload(`/forms/${selectedFormId}/export?format=xlsx`, "form_submissions.xlsx")}
                  className="px-3 py-1.5 rounded-lg border flex items-center gap-1"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <Download className="w-3.5 h-3.5" /> Excel
                </button>
                <button
                  type="button"
                  onClick={() => apiDownload(`/forms/${selectedFormId}/export?format=csv`, "form_submissions.csv")}
                  className="px-3 py-1.5 rounded-lg border flex items-center gap-1"
                  style={{ borderColor: "var(--bi-border)" }}
                >
                  <Download className="w-3.5 h-3.5" /> CSV
                </button>
                <button
                  type="button"
                  onClick={handleSyncToDataset}
                  className="px-3 py-1.5 rounded-lg text-white font-semibold flex items-center gap-1.5"
                  style={{ background: "var(--bi-primary)" }}
                >
                  <Database className="w-3.5 h-3.5" />
                  {isFa ? "همگام‌سازی زنده به دیتاست BI" : "Sync Live to BI Dataset"}
                </button>
              </div>
            </div>

            {syncResult && (
              <div className="p-3 rounded-lg border border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">
                ✓ {isFa ? `دیتاست زنده «${syncResult.warehouse_table}» با ${syncResult.rows_synced} ردیف در BI آماده داشبوردسازی است.` : `Synced ${syncResult.rows_synced} rows to ${syncResult.warehouse_table}.`}
              </div>
            )}

            <div className="bi-card p-3 overflow-x-auto">
              <table className="w-full text-start border-collapse">
                <thead>
                  <tr className="border-b text-[11px]" style={{ borderColor: "var(--bi-border)", color: "var(--bi-muted)" }}>
                    <th className="py-2 px-2 text-start">{isFa ? "کد رهگیری" : "Tracking"}</th>
                    <th className="py-2 px-2">{isFa ? "وضعیت" : "Status"}</th>
                    <th className="py-2 px-2">{isFa ? "تاریخ ثبت" : "Submitted"}</th>
                    <th className="py-2 px-2 text-start">{isFa ? "خلاصه داده‌ها" : "Payload"}</th>
                    <th className="py-2 px-2">{isFa ? "عملیات" : "Actions"}</th>
                  </tr>
                </thead>
                <tbody>
                  {submissions.map((s) => (
                    <tr key={s.id} className="border-b" style={{ borderColor: "var(--bi-border)" }}>
                      <td className="py-2 px-2 font-mono font-semibold">{s.tracking_code}</td>
                      <td className="py-2 px-2 text-center">{s.status}</td>
                      <td className="py-2 px-2 text-center font-mono text-[11px]">{String(s.submitted_at || s.created_at).slice(0, 16)}</td>
                      <td className="py-2 px-2 max-w-md truncate font-mono text-[11px]">{JSON.stringify(s.data)}</td>
                      <td className="py-2 px-2 text-center">
                        <div className="flex items-center justify-center gap-1">
                          {perms.can_edit_submission && (
                            <button
                              type="button"
                              onClick={() => {
                                setEditingSubId(s.id);
                                setEditingSubData({ ...(s.data || {}) });
                              }}
                              className="p-1 text-blue-500 hover:bg-blue-500/10 rounded"
                              title={isFa ? "ویرایش ثبت" : "Edit Submission"}
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {perms.can_delete_submission && (
                            <button
                              type="button"
                              onClick={() => handleDeleteSubmission(s.id)}
                              className="p-1 text-red-500 hover:bg-red-500/10 rounded"
                              title={isFa ? "حذف ثبت" : "Delete Submission"}
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {submissions.length === 0 && (
                    <tr>
                      <td colSpan={5} className="py-6 text-center" style={{ color: "var(--bi-muted)" }}>
                        {isFa ? "هنوز ثبت قابل مشاهده‌ای برای شما وجود ندارد." : "No visible submissions."}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {editingSubId && (
              <div className="bi-card p-4 space-y-3 border border-blue-500/40">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-sm">{isFa ? "ویرایش ثبت انتخاب‌شده" : "Edit Submission"}</span>
                  <button type="button" onClick={() => setEditingSubId(null)} className="text-xs underline">
                    {isFa ? "بستن" : "Close"}
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {fields.map((f) => (
                    <div key={f.field_key}>
                      <label className="block font-semibold mb-1">{f.label}</label>
                      <input
                        value={editingSubData[f.field_key] === undefined || editingSubData[f.field_key] === null ? "" : String(editingSubData[f.field_key])}
                        onChange={(e) => setEditingSubData((prev) => ({ ...prev, [f.field_key]: e.target.value }))}
                        className="w-full px-2.5 py-1.5 rounded border bg-transparent"
                        style={{ borderColor: "var(--bi-border)" }}
                      />
                    </div>
                  ))}
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={handleSaveEditedSubmission}
                    className="px-4 py-1.5 rounded-lg text-white font-semibold"
                    style={{ background: "var(--bi-primary)" }}
                  >
                    {isFa ? "ذخیره تغییرات" : "Save Changes"}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: PER-FORM ACL & IMMUTABLE AUDIT LOG */}
        {activeTab === "acl" && perms.can_manage_permissions && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
            <div className="bi-card p-4 space-y-3">
              <div className="font-bold text-sm">{isFa ? "کنترل دسترسی مجزای ثبت vs مشاهده ثبت‌ها" : "Per-Form Submit vs View Submissions ACL"}</div>
              <form onSubmit={handleAddAcl} className="grid grid-cols-2 gap-2">
                <select value={aclSubjectType} onChange={(e) => setAclSubjectType(e.target.value)} className="px-2 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="role">نقش (Role)</option>
                  <option value="user">کاربر (User ID)</option>
                  <option value="group">گروه (Group)</option>
                  <option value="org_unit">واحد سازمانی (Org Unit)</option>
                </select>
                <input
                  value={aclSubjectId}
                  onChange={(e) => setAclSubjectId(e.target.value)}
                  placeholder="مثلاً: viewer یا analyst"
                  className="px-2 py-1.5 rounded border bg-transparent"
                  style={{ borderColor: "var(--bi-border)" }}
                />
                <select value={aclAction} onChange={(e) => setAclAction(e.target.value)} className="px-2 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="submit">فقط ارسال فرم (submit)</option>
                  <option value="view_submissions">مشاهده ثبت‌ها (view_submissions)</option>
                  <option value="edit_submission">ویرایش ثبت‌ها</option>
                  <option value="delete_submission">حذف ثبت‌ها</option>
                  <option value="export">خروجی Excel/CSV</option>
                </select>
                <select value={aclScope} onChange={(e) => setAclScope(e.target.value)} className="px-2 py-1.5 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                  <option value="own_only">فقط ثبت‌های خودش (own_only)</option>
                  <option value="org_unit">هم‌واحدی (org_unit)</option>
                  <option value="all">همه ثبت‌های فرم (all)</option>
                </select>
                <div className="col-span-2 flex items-center justify-between pt-1">
                  <select value={aclEffect} onChange={(e) => setAclEffect(e.target.value)} className="px-2 py-1 rounded border bg-transparent" style={{ borderColor: "var(--bi-border)" }}>
                    <option value="allow">{isFa ? "مجاز (Allow)" : "Allow"}</option>
                    <option value="deny">{isFa ? "ممنوع (Deny)" : "Deny"}</option>
                  </select>
                  <button type="submit" className="px-3 py-1.5 rounded-lg text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
                    {isFa ? "افزودن قانون ACL" : "Add Rule"}
                  </button>
                </div>
              </form>
              <div className="space-y-1.5 max-h-60 overflow-auto">
                {aclRules.map((r) => (
                  <div key={r.id} className="p-2 rounded border flex items-center justify-between" style={{ borderColor: "var(--bi-border)" }}>
                    <span>
                      <strong>{r.subject_type}:{r.subject_id}</strong> → {r.action} ({r.row_scope})
                    </span>
                    <span className={r.effect === "allow" ? "text-emerald-600 font-bold" : "text-red-500 font-bold"}>
                      {String(r.effect || "allow").toUpperCase()}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="bi-card p-4 space-y-2">
              <div className="font-bold text-sm">{isFa ? "تاریخچه ممیزی فرم (Audit Trail)" : "Form Audit Trail"}</div>
              <div className="space-y-1.5 max-h-80 overflow-auto">
                {auditLogs.map((al) => (
                  <div key={al.id} className="p-2 rounded border flex items-center justify-between text-[11px]" style={{ borderColor: "var(--bi-border)" }}>
                    <span>
                      <strong>{al.action}</strong> ({al.username || "system"})
                    </span>
                    <span className="font-mono" style={{ color: "var(--bi-muted)" }}>{String(al.created_at).slice(0, 19)}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* New Form Modal */}
        {showNewModal && (
          <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
            <form onSubmit={handleCreateForm} className="bi-card w-full max-w-md p-5 space-y-3 text-xs">
              <div className="font-bold text-sm">{isFa ? "ایجاد فرم سازمانی جدید" : "New Dynamic Form"}</div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "عنوان فرم" : "Form Title"}</label>
                <input
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  {...buildAriaProps("new-form-title", newErr || undefined)}
                  className="w-full px-3 py-2 rounded border bg-transparent"
                  style={{ borderColor: newErr ? "#ef4444" : "var(--bi-border)" }}
                  required
                />
                {newErr && <p id="new-form-title-error" className="text-[11px] text-red-500 mt-1">{newErr}</p>}
              </div>
              <div>
                <label className="block font-semibold mb-1">{isFa ? "نامک انگلیسی (Slug - اختیاری)" : "Slug (optional)"}</label>
                <input
                  dir="ltr"
                  value={newSlug}
                  onChange={(e) => setNewSlug(e.target.value)}
                  placeholder="expense-request"
                  className="w-full px-3 py-2 rounded border bg-transparent font-mono"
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
                <button type="submit" disabled={creating} className="px-4 py-1.5 rounded text-white font-semibold" style={{ background: "var(--bi-primary)" }}>
                  {creating ? "..." : isFa ? "ایجاد فرم" : "Create Form"}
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
