/**
 * Unified Frontend Validation, Normalization, Jalali Date & Telemetry Utilities (v1.3)
 */

export interface FieldValidationError {
  field: string;
  code: string;
  message: string;
  message_en?: string;
}

const PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
const ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩";

export function normalizeDigits(input: unknown): string {
  if (input === null || input === undefined) return "";
  let s = String(input);
  for (let i = 0; i < 10; i += 1) {
    s = s.replaceAll(PERSIAN_DIGITS[i], String(i)).replaceAll(ARABIC_DIGITS[i], String(i));
  }
  return s.trim();
}

export function normalizePersianText(input: unknown): string {
  return normalizeDigits(input)
    .replaceAll("ي", "ی")
    .replaceAll("ى", "ی")
    .replaceAll("ك", "ک")
    .replaceAll("ة", "ه")
    .replace(/[\u200e\u200f]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function isValidIranianNationalId(input: string): boolean {
  const s = normalizeDigits(input);
  if (!/^\d{10}$/.test(s)) return false;
  if (/^(\d)\1{9}$/.test(s)) return false;
  const check = Number(s[9]);
  let total = 0;
  for (let i = 0; i < 9; i += 1) {
    total += Number(s[i]) * (10 - i);
  }
  const rem = total % 11;
  const expected = rem < 2 ? rem : 11 - rem;
  return check === expected;
}

export function isJalaliLeap(jy: number): boolean {
  const breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178];
  let jp = breaks[0];
  let jump = 0;
  for (let i = 1; i < breaks.length; i += 1) {
    const jm = breaks[i];
    jump = jm - jp;
    if (jy < jm) break;
    jp = jm;
  }
  let n = jy - jp;
  if (jump - n < 6) n = n - jump + Math.floor((jump + 4) / 33) * 33;
  let leap = (((n + 1) % 33) - 1) % 4;
  if (leap === -1) leap = 4;
  return leap === 0;
}

export function isValidFlexibleDate(input: string): boolean {
  const s = normalizeDigits(input);
  if (!s) return false;
  const m = s.match(/^(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})(?:[T\s](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?/);
  if (m) {
    const y = Number(m[1]);
    const mo = Number(m[2]);
    const d = Number(m[3]);
    if (mo < 1 || mo > 12 || d < 1) return false;
    if (y >= 1200 && y <= 1600) {
      const maxD = mo <= 6 ? 31 : mo <= 11 ? 30 : isJalaliLeap(y) ? 30 : 29;
      return d <= maxD;
    }
    const dt = new Date(Date.UTC(y, mo - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d;
  }
  return !Number.isNaN(Date.parse(s));
}

export function isValidEmail(v: string): boolean {
  return /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$/.test(normalizeDigits(v));
}

export function isValidPhone(v: string): boolean {
  const s = normalizeDigits(v).replace(/[\s\-()]/g, "");
  return /^(?:\+?\d{7,15}|09\d{9}|0\d{2,3}\d{7,8})$/.test(s);
}

export function isValidHttpUrl(v: string): boolean {
  return /^https?:\/\/[^\s/$.?#].[^\s]*$/i.test(normalizeDigits(v));
}

export function isValidCron(v: string): boolean {
  const parts = normalizeDigits(v).split(/\s+/).filter(Boolean);
  if (parts.length !== 5) return false;
  return parts.every((p) => /^[0-9*/,\-]+$/.test(p));
}

export function validateFormulaSyntaxClient(expr: string, isFa = true): string | null {
  const s = normalizeDigits(expr);
  if (!s) return isFa ? "فرمول نمی‌تواند خالی باشد." : "Formula cannot be empty.";
  if (s.length > 600) return isFa ? "طول فرمول نباید بیش از ۶۰۰ کاراکتر باشد." : "Formula exceeds 600 characters.";
  if (/[;{}[\]$`\\]/.test(s)) {
    return isFa ? "کاراکتر غیرمجاز در فرمول وجود دارد." : "Formula contains disallowed characters.";
  }
  let bal = 0;
  for (const ch of s) {
    if (ch === "(") bal += 1;
    else if (ch === ")") bal -= 1;
    if (bal < 0) return isFa ? "پرانتزهای فرمول متوازن نیستند." : "Unbalanced parentheses.";
  }
  if (bal !== 0) return isFa ? "پرانتزهای فرمول بسته نشده‌اند." : "Unclosed parentheses.";
  return null;
}

export function parseApiFieldErrors(err: unknown, fallbackMessage = "خطای اعتبارسنجی رخ داد"): {
  summary: string;
  fieldErrors: Record<string, string>;
} {
  const fieldErrors: Record<string, string> = {};
  if (!err || typeof err !== "object") {
    return { summary: String(err || fallbackMessage), fieldErrors };
  }
  const anyErr = err as Record<string, unknown>;
  const rawDetail = anyErr.detail ?? anyErr.message;
  if (Array.isArray(anyErr.errors)) {
    for (const item of anyErr.errors) {
      if (item && typeof item === "object") {
        const obj = item as Record<string, unknown>;
        const k = String(obj.field || "");
        const m = String(obj.message || obj.message_en || fallbackMessage);
        if (k) fieldErrors[k] = m;
      }
    }
  }
  if (Array.isArray(rawDetail)) {
    const msgs: string[] = [];
    for (const item of rawDetail) {
      if (item && typeof item === "object") {
        const obj = item as Record<string, unknown>;
        const loc = Array.isArray(obj.loc) ? obj.loc : [];
        const field = String(loc[loc.length - 1] || "");
        const msg = String(obj.msg || fallbackMessage);
        if (field && field !== "body") fieldErrors[field] = msg;
        msgs.push(field && field !== "body" ? `${field}: ${msg}` : msg);
      }
    }
    return { summary: msgs.join(" | ") || fallbackMessage, fieldErrors };
  }
  if (rawDetail && typeof rawDetail === "object" && "errors" in (rawDetail as Record<string, unknown>)) {
    const det = rawDetail as { message?: string; errors?: FieldValidationError[] };
    for (const e of det.errors || []) {
      if (e.field) fieldErrors[e.field] = e.message || e.message_en || fallbackMessage;
    }
    return { summary: det.message || fallbackMessage, fieldErrors };
  }
  return {
    summary: typeof rawDetail === "string" ? rawDetail : fallbackMessage,
    fieldErrors,
  };
}

export function buildAriaProps(fieldKey: string, error?: string) {
  const errId = `${fieldKey}-error`;
  return {
    "aria-invalid": Boolean(error),
    "aria-describedby": error ? errId : undefined,
    errorId: errId,
  };
}

export async function reportValidationTelemetry(params: {
  formName: string;
  route: string;
  fieldKey: string;
  errorCode: string;
  locale?: "fa" | "en";
}) {
  try {
    if (typeof window === "undefined") return;
    const token = localStorage.getItem("bi_access_token");
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (token) headers["Authorization"] = `Bearer ${token}`;
    await fetch("/api/v1/monitoring/form-telemetry", {
      method: "POST",
      credentials: "include",
      headers,
      body: JSON.stringify({
        form_name: params.formName.slice(0, 120),
        route: params.route.slice(0, 180),
        field_key: params.fieldKey.slice(0, 120),
        error_code: params.errorCode.slice(0, 80),
        source: "client",
        locale: params.locale === "en" ? "en" : "fa",
      }),
    });
  } catch {
    // Non-blocking telemetry
  }
}
