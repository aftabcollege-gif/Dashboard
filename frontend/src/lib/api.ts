import {
  DemoUploadedDataset,
  deleteDemoUploadedDataset,
  getDemoCreatedDashboards,
  getDemoUploadedDatasets,
  isDemoPreviewMode,
  mergeDemoDatasetList,
  saveDemoCreatedDashboard,
  saveDemoUploadedDataset,
} from "@/lib/demoStore";
import { parseSpreadsheetBuffer } from "@/lib/excelParser";
import {
  evaluateDemoKpiFormula,
  evaluateDemoStandardAndBusinessKpis,
  formatKpiVal,
} from "@/lib/vercelDemoKpi";

const TOKEN_KEY = "bi_access_token";
const CSRF_COOKIE_NAME = "bi_csrf_token";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

export function getCsrfCookie(): string | null {
  if (typeof document === "undefined") return null;
  const escaped = CSRF_COOKIE_NAME.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${escaped}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

export class ApiError extends Error {
  status: number;
  code: string;
  requestId?: string;
  detail?: any;
  constructor(status: number, message: string, detail?: any, code?: string, requestId?: string) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.code = code || `HTTP_${status}`;
    this.requestId = requestId;
  }
}

let _lastClientErrSig = "";
let _lastClientErrAt = 0;

export async function reportClientError(payload: {
  message: string;
  severity?: "error" | "warning" | "critical";
  error_code?: string;
  route?: string;
  stack_preview?: string;
  request_id?: string;
  metadata?: Record<string, any>;
}): Promise<void> {
  if (typeof window === "undefined" || isDemoPreviewMode()) return;
  const sig = `${payload.error_code || ""}:${payload.message || ""}`;
  const now = Date.now();
  if (sig === _lastClientErrSig && now - _lastClientErrAt < 5000) return;
  _lastClientErrSig = sig;
  _lastClientErrAt = now;
  try {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const csrf = getCsrfCookie();
    if (csrf) headers["X-CSRF-Token"] = csrf;
    await fetch("/api/v1/monitoring/client-errors", {
      method: "POST",
      credentials: "include",
      headers,
      body: JSON.stringify({
        component: String(payload.metadata?.title || payload.error_code || "ui").slice(0, 120),
        route: payload.route || window.location.pathname,
        error_code: payload.error_code || "CLIENT_ERROR",
        status_code: Number(payload.metadata?.status || 500),
        request_id: payload.request_id,
        message: String(payload.message || "Client error").slice(0, 600),
        details: {
          ...(payload.metadata || {}),
          severity: payload.severity || "error",
          stack_preview: String(payload.stack_preview || "").slice(0, 600),
        },
      }),
    });
  } catch {
    // non-blocking telemetry
  }
}

export interface ApiFetchOptions extends RequestInit {
  timeoutMs?: number;
}

function defaultErrorMessageForStatus(status: number): { code: string; message: string } {
  switch (status) {
    case 401:
      return { code: "UNAUTHORIZED", message: "نشست کاربری منقضی شده یا احراز هویت معتبر نیست. لطفاً دوباره وارد شوید." };
    case 403:
      return { code: "FORBIDDEN", message: "شما مجوز انجام این عملیات یا مشاهده این منبع را ندارید." };
    case 404:
      return { code: "NOT_FOUND", message: "مورد یا شناسه درخواستی یافت نشد." };
    case 409:
      return { code: "CONFLICT", message: "تضاد نسخه یا وضعیت: داده همزمان تغییر کرده یا قفل شده است." };
    case 413:
      return { code: "PAYLOAD_TOO_LARGE", message: "حجم فایل یا داده ارسالی از حد مجاز بیشتر است." };
    case 422:
      return { code: "VALIDATION_ERROR", message: "داده‌های ورودی معتبر نیستند؛ لطفاً فیلدهای مشخص‌شده را بررسی کنید." };
    case 429:
      return { code: "RATE_LIMITED", message: "تعداد درخواست‌ها بیش از حد مجاز است؛ لطفاً چند لحظه صبر کنید." };
    default:
      if (status >= 500) {
        return { code: "SERVER_ERROR", message: `خطای داخلی سرور (${status})؛ لطفاً لحظاتی بعد دوباره تلاش کنید.` };
      }
      return { code: `HTTP_${status}`, message: `درخواست با خطا مواجه شد (${status})` };
  }
}

let refreshPromise: Promise<boolean> | null = null;

async function attemptCookieRefresh(): Promise<boolean> {
  if (typeof window === "undefined") return false;
  if (isDemoPreviewMode()) return false;
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    try {
      const headers: Record<string, string> = {};
      const csrf = getCsrfCookie();
      if (csrf) headers["X-CSRF-Token"] = csrf;
      const res = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        credentials: "include",
        headers,
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function handleClientDemoFileUpload(path: string, fd: FormData): Promise<any> {
  const fileEntry = fd.get("file");
  if (!(fileEntry instanceof File)) {
    throw new ApiError(400, "No file selected");
  }
  const buf = await fileEntry.arrayBuffer();
  let colRenames: Record<string, string> = {};
  let typeOverrides: Record<string, string> = {};
  try {
    const r = fd.get("column_renames_json");
    if (typeof r === "string" && r) colRenames = JSON.parse(r);
  } catch { /* ignore */ }
  try {
    const t = fd.get("type_overrides_json");
    if (typeof t === "string" && t) typeOverrides = JSON.parse(t);
  } catch { /* ignore */ }

  const parsed = await parseSpreadsheetBuffer(buf, fileEntry.name, {
    sheetName: (fd.get("sheet_name") as string) || undefined,
    hasHeader: String(fd.get("has_header") ?? "true") !== "false",
    nullStrategy: (fd.get("null_strategy") as string) || "keep",
    deduplicate: String(fd.get("deduplicate") ?? "false") === "true",
    columnRenames: colRenames,
    typeOverrides: typeOverrides,
  });

  if (path === "/data-sources/files/preview") {
    return {
      sheets: parsed.sheets,
      selected_sheet: parsed.selected_sheet,
      total_rows: parsed.total_rows,
      duplicate_count: parsed.duplicate_count,
      columns: parsed.columns,
      preview_rows: parsed.preview_rows,
    };
  }

  const dsName = String(fd.get("dataset_name") || fileEntry.name.replace(/\.[^.]+$/, "")).trim() || "Excel Dataset";
  const dsId = `ds_xl_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
  const whTable = `wh_upload_${Date.now()}`;
  const uploaded: DemoUploadedDataset = {
    id: dsId,
    name: dsName,
    warehouse_table: whTable,
    row_count: parsed.total_rows,
    columns_count: parsed.columns.length,
    columns: parsed.columns.map((c) => c.field_name),
    fields: parsed.columns.map((c, idx) => ({
      id: `${dsId}_f_${idx + 1}`,
      field_name: c.field_name,
      display_name: c.display_name,
      data_type: c.data_type,
      semantic_role: c.semantic_role,
      nullable: c.nullable,
    })),
    rows: parsed.all_rows,
    created_at: new Date().toISOString(),
  };
  saveDemoUploadedDataset(uploaded);
  return {
    id: uploaded.id,
    dataset_id: uploaded.id,
    name: uploaded.name,
    warehouse_table: uploaded.warehouse_table,
    row_count: uploaded.row_count,
    columns_count: uploaded.columns_count,
    fields: uploaded.fields,
  };
}

export async function apiFetch<T = any>(
  path: string,
  options: ApiFetchOptions = {}
): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const inBrowser = typeof window !== "undefined";
  const inDemo = inBrowser && isDemoPreviewMode();
  const timeoutMs = options.timeoutMs ?? 28_000;

  if (inBrowser && typeof navigator !== "undefined" && navigator.onLine === false && !inDemo) {
    throw new ApiError(0, "اتصال شبکه برقرار نیست (Offline). لطفاً ارتباط اینترنت یا سرور محلی را بررسی کنید.", undefined, "OFFLINE");
  }

  // Client-side Vercel Preview Demo interception for user-uploaded Excel/CSV datasets
  if (inDemo) {
    if (method === "POST" && (path === "/data-sources/files/preview" || path === "/data-sources/files/import") && options.body instanceof FormData) {
      return handleClientDemoFileUpload(path, options.body) as Promise<T>;
    }

    const uploaded = getDemoUploadedDatasets();
    if (uploaded.length > 0) {
      const mProfile = path.match(/^\/datasets\/([^/]+)\/profile$/);
      if (method === "GET" && mProfile) {
        const hit = uploaded.find((d) => d.id === mProfile[1]);
        if (hit) {
          const profFields = hit.fields.map((f) => {
            let nullCount = 0;
            const distinctSet = new Set<any>();
            for (const r of hit.rows) {
              const v = r[f.field_name];
              if (v === "" || v === null || v === undefined) {
                nullCount++;
              } else if (distinctSet.size < 50000) {
                distinctSet.add(v);
              }
            }
            return {
              field_name: f.field_name,
              column_name: f.field_name,
              display_name: f.display_name,
              data_type: f.data_type,
              raw_type: f.data_type.toUpperCase(),
              semantic_role: f.semantic_role,
              nullable: f.nullable,
              null_count: nullCount,
              distinct_count: distinctSet.size,
            };
          });
          return {
            dataset_id: hit.id,
            row_count: hit.row_count,
            fields: profFields,
            columns: profFields,
          } as unknown as T;
        }
      }

      const mPreview = path.match(/^\/datasets\/([^/?]+)\/preview(\?.*)?$/);
      if (method === "GET" && mPreview) {
        const hit = uploaded.find((d) => d.id === mPreview[1]);
        if (hit) {
          const sp = new URLSearchParams((mPreview[2] || "").replace(/^\?/, ""));
          const lim = Number(sp.get("limit") || 30);
          return { columns: hit.columns, rows: hit.rows.slice(0, lim), row_count: Math.min(lim, hit.rows.length) } as unknown as T;
        }
      }

      const mDel = path.match(/^\/datasets\/([^/]+)$/);
      if (method === "DELETE" && mDel) {
        const hit = uploaded.find((d) => d.id === mDel[1]);
        if (hit) {
          deleteDemoUploadedDataset(hit.id);
          return { status: "deleted" } as unknown as T;
        }
      }

      const mRec = path.match(/^\/ai\/recommend\/([^/?]+)(\?.*)?$/);
      if (method === "GET" && mRec) {
        const hit = uploaded.find((d) => d.id === mRec[1]);
        if (hit) {
          const sp = new URLSearchParams((mRec[2] || "").replace(/^\?/, ""));
          const calMode = sp.get("calendar_mode") || "jalali";
          const evalRes = evaluateDemoStandardAndBusinessKpis(hit, hit.rows || [], calMode, {});
          const fieldsCls = (hit.fields || []).map((f) => {
            const isNum = ["int", "integer", "float", "double", "decimal", "numeric", "number"].includes(
              String(f.data_type || "").toLowerCase()
            );
            const vals = isNum
              ? (hit.rows || []).map((r) => Number(r[f.field_name])).filter((v) => !Number.isNaN(v))
              : [];
            const avg = vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 100) / 100 : undefined;
            return {
              field_name: f.field_name,
              display_name: f.display_name || f.field_name,
              data_type: isNum ? "numeric" : String(f.data_type).includes("date") ? "date" : "categorical",
              raw_type: f.data_type,
              semantic_class: isNum ? "Additive Measure" : "Category",
              confidence: 0.9,
              needs_user_confirmation: false,
              default_aggregation: isNum ? "SUM" : "COUNT",
              sum_allowed: isNum,
              stats: {
                avg,
                median: avg,
                stddev: avg ? Math.round(avg * 0.25 * 100) / 100 : undefined,
                null_pct: 0,
                distinct_count: new Set((hit.rows || []).map((r) => r[f.field_name])).size,
                iqr_outlier_count: 0,
              },
            };
          });
          const numExtra = fieldsCls
            .filter((f) => f.data_type === "numeric")
            .slice(0, 4)
            .map((f, idx) => {
              const form = `SUM("${f.field_name}")`;
              const val = evaluateDemoKpiFormula(form, hit.rows || [], calMode);
              return {
                id: `demo_${f.field_name}`,
                slug: `${f.field_name}_sum`,
                name: `مجموع ${f.display_name}`,
                formula: form,
                base_fields: [f.field_name],
                format_type: "number",
                display_format: "number",
                unit: "",
                value: val !== null ? Math.round(val * 100) / 100 : null,
                formatted_value: formatKpiVal(val, "number", ""),
                category: idx === 0 ? "domain" : "aggregate",
                score: 88 - idx * 3,
                confidence: 0.9,
                status: "suggested",
                computability_status: "computable",
                computability_status_fa: "قابل محاسبه",
                source: hit.name,
                comparison_basis: "کل دوره داده‌ها",
                limitations: [],
              };
            });
          const stdSigs = new Set(evalRes.computableStandard.map((k) => k.formula.toLowerCase().replace(/\s+/g, "")));
          const extraClean = numExtra.filter((k) => !stdSigs.has(k.formula.toLowerCase().replace(/\s+/g, "")));
          const allBiz = [...evalRes.computableStandard, ...extraClean];
          return {
            dataset_id: hit.id,
            dataset_name: hit.name,
            domain_detection: {
              primary_domain: "sales_marketing",
              primary_domain_fa: "تحلیل داده فایل آپلودی",
              confidence: 0.88,
              evidence_fa: `تحلیل ${hit.row_count} ردیف و ${hit.columns_count} ستون`,
            },
            deep_profile: {
              row_count: hit.row_count,
              field_count: hit.columns_count,
              duplicate_row_count: 0,
              completeness_pct: 100,
              is_approximate: false,
            },
            field_classifications: fieldsCls,
            kpis: {
              standard: evalRes.standard,
              selected: allBiz.slice(0, 5),
              suggested: allBiz.slice(5),
              needs_confirmation: [],
              needs_data: evalRes.needsData,
              data_quality: [
                {
                  id: "dq_completeness_pct",
                  name: "درصد تکمیل داده‌ها",
                  formula: "100.0",
                  formatted_value: "100%",
                },
              ],
              uncomputable: evalRes.uncomputable,
              all_business: allBiz,
              all_candidates: [...evalRes.standard, ...extraClean],
            },
            recommended_pages: [
              { title: "۱. خلاصه مدیریتی و KPIها", page_key: "executive_summary", widgets_count: 6, chart_types: ["kpi", "area", "bar"] },
              { title: "۲. تحلیل روند زمانی", page_key: "trends", widgets_count: 2, chart_types: ["line", "area"] },
              { title: "۳. تفکیک و مقایسه ابعادی", page_key: "breakdown", widgets_count: 3, chart_types: ["grouped_bar", "pie"] },
            ],
            suggested_widgets: [],
          } as unknown as T;
        }
      }

      const mKpiPrev = path.match(/^\/ai\/datasets\/([^/]+)\/kpis\/preview$/);
      if (method === "POST" && mKpiPrev && typeof options.body === "string") {
        const hit = uploaded.find((d) => d.id === mKpiPrev[1]);
        if (hit) {
          const pBody = JSON.parse(options.body);
          const val = evaluateDemoKpiFormula(
            pBody.formula || "",
            hit.rows || [],
            pBody.calendar_mode || "jalali",
            pBody.multi_source_agg || null
          );
          return {
            valid: true,
            name: pBody.name || "Custom KPI",
            formula: pBody.formula,
            value: val !== null ? Math.round(val * 10000) / 10000 : null,
            formatted_value: formatKpiVal(val, pBody.format_type || "number", pBody.unit || ""),
            target_value: pBody.target_value,
            warnings: [],
          } as unknown as T;
        }
      }
    }
  }

  const buildHeaders = () => {
    const headers: Record<string, string> = {
      ...(options.headers as Record<string, string> || {}),
    };
    const token = inDemo ? getStoredToken() : null;
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const csrf = getCsrfCookie();
      if (csrf && !headers["X-CSRF-Token"]) {
        headers["X-CSRF-Token"] = csrf;
      }
    }
    if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    return headers;
  };

  let effectiveBody = options.body;
  // Automatically include uploaded Excel datasets and custom dashboards in Preview Demo API calls
  if (
    inDemo &&
    method === "POST" &&
    typeof effectiveBody === "string" &&
    (path.startsWith("/ai/") ||
      path.startsWith("/descriptive-builder/") ||
      path.startsWith("/queries/") ||
      path.includes("/execute-batch") ||
      path.includes("/filter-options") ||
      (path.startsWith("/dashboards/") &&
        (path.endsWith("/data") ||
          path.endsWith("/drill-details") ||
          path.endsWith("/bpmn-drill") ||
          path.endsWith("/bpmn-drill/export"))))
  ) {
    try {
      const parsedBody = JSON.parse(effectiveBody);
      const uploaded = getDemoUploadedDatasets();
      const customDashes = getDemoCreatedDashboards();
      if (uploaded.length > 0 && !parsedBody.demo_uploaded_datasets) {
        const capRowsForServerDemo = (u: DemoUploadedDataset) => ({
          ...u,
          is_uploaded_excel: true,
          rows: (u.rows || []).slice(0, 5000),
        });
        if (path === "/ai/generate-dashboard") {
          const wantedIds = new Set<string>([
            ...(parsedBody.dataset_id ? [parsedBody.dataset_id] : []),
            ...(Array.isArray(parsedBody.related_dataset_ids) ? parsedBody.related_dataset_ids : []),
          ]);
          const target = wantedIds.size > 0
            ? uploaded.filter((u) => wantedIds.has(u.id))
            : uploaded;
          parsedBody.demo_uploaded_datasets = target.map(capRowsForServerDemo);
        } else if (path.startsWith("/ai/")) {
          parsedBody.demo_uploaded_datasets = uploaded.map(capRowsForServerDemo);
        } else if (parsedBody.dataset_id) {
          const one = uploaded.find((u) => u.id === parsedBody.dataset_id);
          if (one) parsedBody.demo_uploaded_datasets = [capRowsForServerDemo(one)];
        } else {
          parsedBody.demo_uploaded_datasets = uploaded.map(capRowsForServerDemo);
        }
      }
      if (customDashes.length > 0 && !parsedBody.demo_context?.custom_dashboards) {
        parsedBody.demo_context = {
          ...(parsedBody.demo_context || {}),
          custom_dashboards: customDashes,
        };
      }
      effectiveBody = JSON.stringify(parsedBody);
    } catch {
      // ignore non-JSON body
    }
  }

  const doFetch = async (): Promise<Response> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const parentSignal = options.signal;
    const onParentAbort = () => controller.abort();
    if (parentSignal) {
      if (parentSignal.aborted) controller.abort();
      else parentSignal.addEventListener("abort", onParentAbort, { once: true });
    }
    try {
      const { timeoutMs: _drop, ...reqInit } = options;
      return await fetch(`/api/v1${path}`, {
        ...reqInit,
        signal: controller.signal,
        credentials: "include",
        body: effectiveBody,
        headers: buildHeaders(),
      });
    } catch (err: any) {
      if (err?.name === "AbortError") {
        throw new ApiError(
          408,
          "زمان انتظار پاسخ سرور به پایان رسید (Timeout). لطفاً دوباره تلاش کنید.",
          undefined,
          "TIMEOUT"
        );
      }
      throw new ApiError(
        0,
        "برقراری ارتباط با سرور ناموفق بود. لطفاً وضعیت سرویس را بررسی کنید.",
        undefined,
        "NETWORK_ERROR"
      );
    } finally {
      clearTimeout(timer);
      if (parentSignal) parentSignal.removeEventListener("abort", onParentAbort);
    }
  };

  let res = await doFetch();

  const skipRefreshPaths = ["/auth/login", "/auth/refresh", "/auth/bootstrap-admin", "/auth/status"];
  if (
    res.status === 401 &&
    !inDemo &&
    !skipRefreshPaths.some((p) => path.startsWith(p))
  ) {
    const refreshed = await attemptCookieRefresh();
    if (refreshed) {
      res = await doFetch();
    }
  }

  if (!res.ok) {
    const fallback = defaultErrorMessageForStatus(res.status);
    let msg = fallback.message;
    let errCode = fallback.code;
    let detail: any = undefined;
    let requestId = res.headers.get("x-request-id") || undefined;
    try {
      const errJson = await res.json();
      detail = errJson.detail;
      if (typeof errJson.error_code === "string" && errJson.error_code.trim()) {
        errCode = errJson.error_code;
      }
      if (!requestId && (typeof errJson.request_id === "string" || typeof errJson.error_id === "string")) {
        requestId = errJson.request_id || errJson.error_id;
      }
      if (detail && typeof detail === "object") {
        msg = detail.message || JSON.stringify(detail);
      } else if (typeof detail === "string" && detail.trim()) {
        msg = detail;
      } else if (typeof errJson.message === "string" && errJson.message.trim()) {
        msg = errJson.message;
      }
    } catch {
      // ignore parse err
    }
    if (
      res.status === 401 &&
      inBrowser &&
      !inDemo &&
      !skipRefreshPaths.some((p) => path.startsWith(p)) &&
      path !== "/auth/me"
    ) {
      window.dispatchEvent(new CustomEvent("nexusbi:session-expired", { detail: { path, reason: msg } }));
    }
    if (res.status >= 500 && path !== "/monitoring/client-errors") {
      reportClientError({
        message: `${method} ${path} -> ${res.status}: ${msg}`,
        severity: "error",
        error_code: errCode,
        request_id: requestId,
        metadata: { status: res.status, api_path: path },
      });
    }
    throw new ApiError(res.status, msg, detail, errCode, requestId);
  }

  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    const jsonRes = await res.json();
    if (inDemo && method === "GET" && path === "/datasets" && Array.isArray(jsonRes)) {
      return mergeDemoDatasetList(jsonRes) as unknown as T;
    }
    if (inDemo && method === "GET" && path === "/descriptive-builder/datasets" && Array.isArray(jsonRes?.datasets)) {
      const existingIds = new Set(jsonRes.datasets.map((d: any) => d.id));
      const uploadedExtras = getDemoUploadedDatasets()
        .filter((u) => !existingIds.has(u.id))
        .map((u) => ({
          id: u.id,
          name: u.name,
          description: `Uploaded dataset (${u.row_count} rows)`,
          schema_type: "fact",
          row_count: u.row_count,
          freshness_status: "fresh",
          last_refreshed_at: new Date().toISOString(),
          has_security_restrictions: false,
          fields: (u.fields || []).map((f: any) => ({
            ...f,
            is_primary_key: false,
            is_calculated: false,
            calculation_type: "physical",
            expression: null,
            format_type: "number",
            unit: "",
            description: "",
            version: 1,
            access_scope: "dataset",
          })),
          metrics: [],
        }));
      return { ...jsonRes, datasets: [...uploadedExtras, ...jsonRes.datasets] } as unknown as T;
    }
    if (
      inDemo &&
      method === "POST" &&
      (path === "/ai/generate-dashboard" || path === "/descriptive-builder/save") &&
      jsonRes?.created_dashboard
    ) {
      saveDemoCreatedDashboard(jsonRes.created_dashboard);
    }
    return jsonRes;
  }
  return res.text() as unknown as T;
}

export async function apiDownload(path: string, filename: string, options: RequestInit = {}) {
  const inDemo = typeof window !== "undefined" && isDemoPreviewMode();
  const token = inDemo ? getStoredToken() : null;
  const mergedHeaders: Record<string, string> = {
    ...((options.headers as Record<string, string>) || {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
  let res = await fetch(`/api/v1${path}`, {
    ...options,
    credentials: "include",
    headers: mergedHeaders,
  });
  if (res.status === 401 && !inDemo) {
    const refreshed = await attemptCookieRefresh();
    if (refreshed) {
      res = await fetch(`/api/v1${path}`, {
        ...options,
        credentials: "include",
        headers: mergedHeaders,
      });
    }
  }
  if (!res.ok) {
    throw new ApiError(res.status, `Download failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
