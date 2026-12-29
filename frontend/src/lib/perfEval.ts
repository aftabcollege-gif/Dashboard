import { apiFetch, getCsrfCookie, getStoredToken } from "@/lib/api";

export type PerfTimeBasis = "entered_at" | "exited_at" | "event_time" | "case_closed_at";

export interface PerfFilters {
  dataset_id?: string;
  time_basis: PerfTimeBasis;
  date_from?: string;
  date_to?: string;
  deputies: string[];
  offices: string[];
  assignees: string[];
  org_posts: string[];
  processes: string[];
  steps: string[];
  activity_types: string[];
  status: string;
  person?: string;
  office?: string;
  deputy?: string;
}

export const DEFAULT_PERF_FILTERS: PerfFilters = {
  time_basis: "entered_at",
  deputies: [],
  offices: [],
  assignees: [],
  org_posts: [],
  processes: [],
  steps: [],
  activity_types: [],
  status: "all",
};

export interface PerfCapabilities {
  can_view_self: boolean;
  can_view_office: boolean;
  can_view_deputy: boolean;
  can_view_org: boolean;
  can_compare: boolean;
  can_view_bottlenecks: boolean;
  can_view_executive: boolean;
  can_view_raw: boolean;
  can_export: boolean;
  can_manage_settings: boolean;
  can_submit_appeal: boolean;
  can_review_appeal: boolean;
}

export interface PerfScopeResponse {
  user_id: string;
  username: string;
  role_level: string;
  allowed_deputies: string[];
  allowed_offices: string[];
  allowed_assignees: string[];
  mask_individual_names: boolean;
  capabilities: PerfCapabilities;
}

export interface MetricCatalogEntry {
  key: string;
  title_fa: string;
  formula_fa: string;
  denominator_fa: string;
  scope_fa: string;
  unit: string;
  version: string;
}

export const TIME_BASIS_OPTIONS: Array<{
  value: PerfTimeBasis;
  labelFa: string;
  descFa: string;
}> = [
  {
    value: "entered_at",
    labelFa: "زمان ورود به کارتابل",
    descFa: "تاریخ و ساعت ورود پرونده به گام/کارتابل (پیش‌فرض عملیاتی)",
  },
  {
    value: "exited_at",
    labelFa: "زمان خروج از کارتابل",
    descFa: "تاریخ و ساعت تکمیل/خروج از گام (فقط در صورت موجود بودن ستون)",
  },
  {
    value: "event_time",
    labelFa: "زمان ثبت رویداد",
    descFa: "برچسب زمانی ثبت رویداد در سامانه مبدا",
  },
  {
    value: "case_closed_at",
    labelFa: "زمان خاتمه پرونده",
    descFa: "فقط برای پرونده‌های خاتمه‌یافته بر اساس آخرین رویداد پرونده",
  },
];

export function fmtFaNum(val: number | null | undefined, decimals = 0, isFa = true): string {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  const num = Number(val);
  try {
    return num.toLocaleString(isFa ? "fa-IR" : "en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  } catch {
    return num.toFixed(decimals);
  }
}

export function fmtFaHours(val: number | null | undefined, isFa = true): string {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return `${fmtFaNum(val, 1, isFa)} ${isFa ? "ساعت" : "h"}`;
}

export function fmtFaPct(val: number | null | undefined, isFa = true): string {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return `${fmtFaNum(val, 1, isFa)}٪`;
}

export async function fetchPerfScope(): Promise<PerfScopeResponse> {
  return apiFetch<PerfScopeResponse>("/performance-evaluation/scope");
}

export async function fetchPerfFilterOptions(filters: PerfFilters): Promise<any> {
  return apiFetch("/performance-evaluation/filter-options", {
    method: "POST",
    body: JSON.stringify(filters),
  });
}

export async function fetchPerfDashboard(
  section: "individual" | "office" | "deputy" | "executive-report",
  filters: PerfFilters
): Promise<any> {
  return apiFetch(`/performance-evaluation/${section}`, {
    method: "POST",
    body: JSON.stringify(filters),
  });
}

export async function fetchPerfCompare(payload: {
  dataset_id?: string;
  scenario: string;
  targets: string[];
  filters: PerfFilters;
  period_a?: { date_from: string; date_to: string };
  period_b?: { date_from: string; date_to: string };
}): Promise<any> {
  return apiFetch("/performance-evaluation/compare", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchPerfBottlenecks(payload: {
  dataset_id?: string;
  filters: PerfFilters;
  bucket?: string | null;
  page?: number;
  page_size?: number;
}): Promise<any> {
  return apiFetch("/performance-evaluation/bottlenecks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchPerfDrillRecords(payload: {
  dataset_id?: string;
  filters: PerfFilters;
  metric_filter?: string | null;
  page?: number;
  page_size?: number;
}): Promise<any> {
  return apiFetch("/performance-evaluation/drill-records", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function downloadPerfExport(payload: {
  dataset_id?: string;
  section: "individual" | "office" | "deputy" | "bottlenecks" | "executive" | "compare";
  format: "excel" | "pdf" | "csv";
  filters: PerfFilters;
  scenario?: string;
  targets?: string[];
}): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const csrf = getCsrfCookie();
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const tok = getStoredToken();
  if (tok) headers["Authorization"] = `Bearer ${tok}`;

  const res = await fetch("/api/v1/performance-evaluation/export", {
    method: "POST",
    credentials: "include",
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let msg = `خطا در خروجی (${res.status})`;
    try {
      const j = await res.json();
      if (j?.detail) msg = String(j.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const ext = payload.format === "pdf" ? "pdf" : payload.format === "csv" ? "csv" : "xlsx";
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `perf_eval_${payload.section}.${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
