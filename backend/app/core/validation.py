"""Unified Validation, Normalization, Jalali Date & Safe AST Formula Engine (Part 13 & Core)."""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.models.forms import FormValidationTelemetry

PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
PERSIAN_LETTERS_MAP = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه"})

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$")
PHONE_RE = re.compile(r"^(?:\+?\d{7,15}|09\d{9}|0\d{2,3}\d{7,8})$")
URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,95}$")
FIELD_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
SAFE_CRON_PART_RE = re.compile(r"^[0-9*/,\-]+$")

_AST_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}
_AST_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_AST_FUNCS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
}


def normalize_digits(val: Any) -> str:
    if val is None:
        return ""
    s = str(val)
    return s.translate(PERSIAN_DIGITS).translate(ARABIC_DIGITS).strip()


def normalize_persian_text(val: Any) -> str:
    if val is None:
        return ""
    s = normalize_digits(val).translate(PERSIAN_LETTERS_MAP)
    s = s.replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"\s+", " ", s).strip()


def is_jalali_leap(jy: int) -> bool:
    breaks = (-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178)
    bl = len(breaks)
    gy = jy + 621
    leap_j = -14
    jp = breaks[0]
    jump = 0
    for i in range(1, bl):
        jm = breaks[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j = leap_j + (jump // 33) * 8 + ((jump % 33) // 4)
        jp = jm
    n = jy - jp
    if jump - n < 6:
        n = n - jump + ((jump + 4) // 33) * 33
    leap = (((n + 1) % 33) - 1) % 4
    if leap == -1:
        leap = 4
    return leap == 0


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    if jy < 1200 or jy > 1600:
        raise ValueError("Jalali year out of supported range")
    if jm < 1 or jm > 12:
        raise ValueError("Jalali month must be 1..12")
    max_d = 31 if jm <= 6 else (30 if jm <= 11 else (30 if is_jalali_leap(jy) else 29))
    if jd < 1 or jd > max_d:
        raise ValueError(f"Invalid Jalali day {jd} for {jy}/{jm}")
    jy_adj = jy - 979
    jm_adj = jm - 1
    jd_adj = jd - 1
    j_day_no = 365 * jy_adj + (jy_adj // 33) * 8 + (((jy_adj % 33) + 3) // 4)
    for i in range(jm_adj):
        j_day_no += 31 if i < 6 else 30
    j_day_no += jd_adj
    g_day_no = j_day_no + 79

    gy = 1600 + 400 * (g_day_no // 146097)
    g_day_no %= 146097
    leap = True
    if g_day_no >= 36525:
        g_day_no -= 1
        gy += 100 * (g_day_no // 36524)
        g_day_no %= 36524
        if g_day_no >= 365:
            g_day_no += 1
        else:
            leap = False
    gy += 4 * (g_day_no // 1461)
    g_day_no %= 1461
    if g_day_no >= 366:
        leap = False
        g_day_no -= 1
        gy += g_day_no // 365
        g_day_no %= 365

    g_days_in_month = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 0
    while gm < 12 and g_day_no >= g_days_in_month[gm]:
        g_day_no -= g_days_in_month[gm]
        gm += 1
    return date(gy, gm + 1, g_day_no + 1)


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1]
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def parse_flexible_date(val: Any) -> Optional[datetime]:
    """Parses Gregorian ISO or Persian Jalali (YYYY/MM/DD or YYYY-MM-DD) dates cleanly into UTC datetime."""
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=timezone.utc)
    s = normalize_digits(val)
    if not s:
        return None

    m_j = re.match(r"^(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})(?:[T\s](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?", s)
    if m_j:
        yr, mo, dy = int(m_j.group(1)), int(m_j.group(2)), int(m_j.group(3))
        hh = int(m_j.group(4) or 0)
        mm = int(m_j.group(5) or 0)
        ss = int(m_j.group(6) or 0)
        if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
            raise ValueError("Invalid time component")
        if 1200 <= yr <= 1600:
            g_date = jalali_to_gregorian(yr, mo, dy)
            return datetime(g_date.year, g_date.month, g_date.day, hh, mm, ss, tzinfo=timezone.utc)
        g_date = date(yr, mo, dy)
        return datetime(g_date.year, g_date.month, g_date.day, hh, mm, ss, tzinfo=timezone.utc)

    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except Exception as exc:
        raise ValueError("Invalid date/datetime format") from exc


def validate_iranian_national_id(val: str) -> bool:
    s = normalize_digits(val)
    if not re.match(r"^\d{10}$", s):
        return False
    if len(set(s)) == 1:
        return False
    check = int(s[9])
    total = sum(int(s[i]) * (10 - i) for i in range(9))
    rem = total % 11
    expected = rem if rem < 2 else (11 - rem)
    return check == expected


def safe_eval_arithmetic_ast(
    expression: str,
    variables: dict[str, float],
    *,
    allowed_vars: Optional[set[str]] = None,
) -> float:
    """Safely evaluates an arithmetic/KPI expression via strict Python AST whitelist (no eval/exec/attr/subscript)."""
    expr = normalize_digits(expression or "").strip()
    if not expr:
        raise ValueError("Expression is empty")
    if len(expr) > 600:
        raise ValueError("Expression exceeds maximum length (600 chars)")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid formula syntax: {exc.msg}") from exc

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                v = float(node.value)
                if math.isnan(v) or math.isinf(v):
                    raise ValueError("Non-finite constant")
                return v
            raise ValueError("Only numeric constants are allowed in formulas")
        if isinstance(node, ast.Name):
            if allowed_vars is not None and node.id not in allowed_vars:
                raise ValueError(f"Unknown or disallowed variable '{node.id}'")
            if node.id not in variables:
                return 0.0
            return float(variables[node.id])
        if isinstance(node, ast.BinOp):
            op_fn = _AST_BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Operator {type(node.op).__name__} is not allowed")
            left = _eval_node(node.left)
            right = _eval_node(node.right)
            if isinstance(node.op, (ast.Div, ast.Mod)) and right == 0.0:
                return 0.0
            res = float(op_fn(left, right))
            if math.isnan(res) or math.isinf(res):
                return 0.0
            return res
        if isinstance(node, ast.UnaryOp):
            u_fn = _AST_UNARY_OPS.get(type(node.op))
            if u_fn is None:
                raise ValueError("Unsupported unary operator")
            return float(u_fn(_eval_node(node.operand)))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _AST_FUNCS:
                raise ValueError("Only min/max/abs/round functions are permitted")
            if node.keywords:
                raise ValueError("Keyword arguments are not permitted in formula functions")
            args = [_eval_node(a) for a in node.args]
            if not args:
                raise ValueError("Function call requires arguments")
            fn = _AST_FUNCS[node.func.id]
            if node.func.id == "round":
                if len(args) == 1:
                    return float(round(args[0]))
                return float(round(args[0], max(0, min(6, int(args[1])))))
            if node.func.id == "abs":
                return float(abs(args[0]))
            return float(fn(*args))
        raise ValueError(f"Disallowed syntax element: {type(node).__name__}")

    return round(_eval_node(tree), 4)


def validate_formula_ast_only(expression: str, allowed_vars: Optional[set[str]] = None) -> tuple[bool, Optional[str], list[str]]:
    """Validates formula AST syntax & extracts referenced variables without executing."""
    expr = normalize_digits(expression or "").strip()
    if not expr:
        return False, "فرمول نمی‌تواند خالی باشد", []
    if len(expr) > 600:
        return False, "طول فرمول نباید بیش از ۶۰۰ کاراکتر باشد", []
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        return False, f"خطای نحوی فرمول: {exc.msg}", []

    refs: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Expression, ast.Constant, ast.BinOp, ast.UnaryOp, ast.Call, ast.Load)):
            continue
        if isinstance(node, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.UAdd, ast.USub)):
            continue
        if isinstance(node, ast.Name):
            if node.id in _AST_FUNCS:
                continue
            if allowed_vars is not None and node.id not in allowed_vars:
                return False, f"متغیر ناشناخته یا غیرمجاز: {node.id}", []
            if node.id not in refs:
                refs.append(node.id)
            continue
        return False, f"ساختار غیرمجاز در فرمول: {type(node).__name__}", []

    try:
        safe_eval_arithmetic_ast(expr, {r: 1.0 for r in refs}, allowed_vars=allowed_vars)
    except Exception as exc:
        return False, str(exc), []
    return True, None, refs


@dataclass
class ValidationIssue:
    field: str
    code: str
    message: str
    message_en: str

    def to_dict(self) -> dict[str, str]:
        return {
            "field": self.field,
            "code": self.code,
            "message": self.message,
            "message_en": self.message_en,
        }


def evaluate_rule_condition(rule: dict[str, Any], values: dict[str, Any]) -> Optional[bool]:
    """Evaluates a JSON conditional rule (`{field, operator, value}` or `{all: [...]}` / `{any: [...]}`)."""
    if not rule or not isinstance(rule, dict):
        return None
    if "all" in rule and isinstance(rule["all"], list):
        return all(bool(evaluate_rule_condition(sub, values)) for sub in rule["all"])
    if "any" in rule and isinstance(rule["any"], list):
        return any(bool(evaluate_rule_condition(sub, values)) for sub in rule["any"])
    target_field = rule.get("field")
    if not target_field:
        return None
    op = str(rule.get("operator") or "eq").lower()
    expected = rule.get("value")
    actual = values.get(target_field)
    if op == "is_empty":
        return actual in (None, "", [], {})
    if op == "not_empty":
        return actual not in (None, "", [], {})
    if op in ("eq", "=="):
        return str(actual or "").strip() == str(expected or "").strip()
    if op in ("neq", "!="):
        return str(actual or "").strip() != str(expected or "").strip()
    if op == "in":
        exp_list = expected if isinstance(expected, list) else [x.strip() for x in str(expected or "").split(",") if x.strip()]
        if isinstance(actual, list):
            return any(str(a) in [str(e) for e in exp_list] for a in actual)
        return str(actual or "") in [str(e) for e in exp_list]
    if op in ("gt", "gte", "lt", "lte"):
        try:
            a_num = float(normalize_digits(actual))
            e_num = float(normalize_digits(expected))
            return {
                "gt": a_num > e_num,
                "gte": a_num >= e_num,
                "lt": a_num < e_num,
                "lte": a_num <= e_num,
            }[op]
        except Exception:
            return False
    if op == "contains":
        return str(expected or "").lower() in str(actual or "").lower()
    return None


def validate_form_submission_payload(
    fields: list[dict[str, Any]],
    raw_data: dict[str, Any],
    *,
    is_draft: bool = False,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Authoritative server-side field normalizer + validator for all 25 Dynamic Form field types.
    Enforces hidden-field clean policy so hidden conditional fields are cleared & do not block submission."""
    normalized: dict[str, Any] = {}
    errors: list[dict[str, str]] = []

    working = dict(raw_data or {})
    ordered_fields = sorted(fields, key=lambda f: int(f.get("order_index") or 0))

    # Pass 1: Normalize primitive inputs and compute visibility
    visible_map: dict[str, bool] = {}
    for f in ordered_fields:
        fk = str(f["field_key"])
        if f.get("is_hidden"):
            visible_map[fk] = False
            continue
        vis_rule = f.get("visibility_rule_json") or f.get("visibility_rule") or {}
        vis_res = evaluate_rule_condition(vis_rule, working)
        visible_map[fk] = True if vis_res is None else bool(vis_res)

    # Pass 2: Evaluate computed fields & validate visible fields
    numeric_vars: dict[str, float] = {}
    for f in ordered_fields:
        fk = str(f["field_key"])
        if not visible_map.get(fk, True):
            continue
        val = working.get(fk)
        ftype = str(f.get("field_type") or "short_text")
        if ftype in ("number", "decimal", "currency", "percent", "rating", "slider") and val not in (None, ""):
            try:
                numeric_vars[fk] = float(normalize_digits(val).replace(",", ""))
            except Exception:
                pass

    for f in ordered_fields:
        fk = str(f["field_key"])
        label = str(f.get("label") or fk)
        ftype = str(f.get("field_type") or "short_text")
        rules = f.get("validation_rules_json") or f.get("validation_rules") or {}

        # Hidden-field clean policy: ignore & omit hidden conditional values
        if not visible_map.get(fk, True):
            normalized[fk] = None
            continue

        if ftype == "computed":
            expr = str(f.get("formula_expression") or "").strip()
            if expr:
                try:
                    computed_val = safe_eval_arithmetic_ast(expr, numeric_vars)
                    normalized[fk] = computed_val
                    numeric_vars[fk] = computed_val
                except Exception:
                    normalized[fk] = None
            else:
                normalized[fk] = working.get(fk)
            continue

        val = working.get(fk)
        req_rule = f.get("required_rule_json") or f.get("required_rule") or {}
        cond_req = evaluate_rule_condition(req_rule, working)
        is_req = bool(f.get("is_required")) or bool(cond_req is True)

        empty = val is None or val == "" or (isinstance(val, list) and len(val) == 0)
        if not is_draft and is_req and empty:
            if ftype in ("checkbox", "switch") and val is False:
                errors.append(ValidationIssue(fk, "required", f"تکمیل یا تأیید «{label}» الزامی است.", f"{label} is required.").to_dict())
                continue
            if empty:
                errors.append(ValidationIssue(fk, "required", f"فیلد «{label}» الزامی است.", f"{label} is required.").to_dict())
                continue

        if empty:
            normalized[fk] = [] if ftype == "multiselect" else (False if ftype in ("checkbox", "switch") else None)
            continue

        # Type-specific normalization & validation
        if ftype in ("short_text", "long_text"):
            s = normalize_persian_text(val)
            min_len = rules.get("min_length")
            max_len = rules.get("max_length") or (250 if ftype == "short_text" else 10000)
            if min_len is not None and len(s) < int(min_len):
                errors.append(ValidationIssue(fk, "min_length", f"«{label}» حداقل باید {min_len} کاراکتر باشد.", f"{label} must be at least {min_len} chars.").to_dict())
            elif len(s) > int(max_len):
                errors.append(ValidationIssue(fk, "max_length", f"«{label}» نباید بیش از {max_len} کاراکتر باشد.", f"{label} exceeds {max_len} chars.").to_dict())
            pat = rules.get("regex")
            if pat and isinstance(pat, str) and len(pat) <= 200:
                try:
                    if not re.match(pat, s):
                        errors.append(ValidationIssue(fk, "pattern", f"قالب «{label}» با الگوی مجاز مطابقت ندارد.", f"{label} format mismatch.").to_dict())
                except re.error:
                    pass
            normalized[fk] = s

        elif ftype in ("number", "decimal", "currency", "percent", "rating", "slider"):
            raw_num = normalize_digits(val).replace(",", "")
            try:
                num = float(raw_num)
                if math.isnan(num) or math.isinf(num):
                    raise ValueError("Non-finite")
            except Exception:
                errors.append(ValidationIssue(fk, "invalid_number", f"مقدار عددی «{label}» نامعتبر است.", f"{label} must be a valid number.").to_dict())
                continue
            if ftype == "number" and not num.is_integer():
                errors.append(ValidationIssue(fk, "must_be_integer", f"«{label}» باید عدد صحیح باشد.", f"{label} must be an integer.").to_dict())
                continue
            min_v = rules.get("min")
            max_v = rules.get("max")
            if ftype == "percent":
                min_v = 0 if min_v is None else min_v
                max_v = 100 if max_v is None else max_v
            if ftype == "rating":
                min_v = 1 if min_v is None else min_v
                max_v = 5 if max_v is None else max_v
            if min_v is not None and num < float(min_v):
                errors.append(ValidationIssue(fk, "min_value", f"مقدار «{label}» نباید کمتر از {min_v} باشد.", f"{label} must be >= {min_v}.").to_dict())
            elif max_v is not None and num > float(max_v):
                errors.append(ValidationIssue(fk, "max_value", f"مقدار «{label}» نباید بیشتر از {max_v} باشد.", f"{label} must be <= {max_v}.").to_dict())
            normalized[fk] = int(num) if ftype == "number" and num.is_integer() else round(num, 4)

        elif ftype in ("date", "jalali_date", "datetime"):
            try:
                dt = parse_flexible_date(val)
                normalized[fk] = dt.isoformat() if dt else None
            except ValueError:
                errors.append(ValidationIssue(fk, "invalid_date", f"تاریخ «{label}» معتبر نیست (شمسی یا میلادی YYYY-MM-DD).", f"{label} is not a valid date.").to_dict())

        elif ftype == "time":
            s = normalize_digits(val)
            m_t = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", s)
            if not m_t or int(m_t.group(1)) > 23 or int(m_t.group(2)) > 59:
                errors.append(ValidationIssue(fk, "invalid_time", f"ساعت «{label}» معتبر نیست (HH:MM).", f"{label} must be HH:MM.").to_dict())
            else:
                normalized[fk] = f"{int(m_t.group(1)):02d}:{int(m_t.group(2)):02d}"

        elif ftype == "email":
            s = normalize_digits(val).lower()
            if not EMAIL_RE.match(s):
                errors.append(ValidationIssue(fk, "invalid_email", f"نشانی ایمیل در «{label}» معتبر نیست.", f"{label} must be a valid email.").to_dict())
            else:
                normalized[fk] = s

        elif ftype == "phone":
            s = re.sub(r"[\s\-()]", "", normalize_digits(val))
            if not PHONE_RE.match(s):
                errors.append(ValidationIssue(fk, "invalid_phone", f"شماره تماس «{label}» معتبر نیست.", f"{label} must be a valid phone number.").to_dict())
            else:
                normalized[fk] = s

        elif ftype == "url":
            s = normalize_digits(val)
            if not URL_RE.match(s):
                errors.append(ValidationIssue(fk, "invalid_url", f"نشانی اینترنتی «{label}» باید با http یا https شروع شود.", f"{label} must be a valid http(s) URL.").to_dict())
            else:
                normalized[fk] = s

        elif ftype == "national_id":
            s = normalize_digits(val)
            if not validate_iranian_national_id(s):
                errors.append(ValidationIssue(fk, "invalid_national_id", f"کد ملی واردشده در «{label}» معتبر نیست.", f"{label} is not a valid 10-digit national ID.").to_dict())
            else:
                normalized[fk] = s

        elif ftype in ("select", "radio", "lookup_dataset"):
            s = str(val).strip()
            opts = f.get("options_json") or f.get("options") or []
            allowed_vals = {str(o.get("value") if isinstance(o, dict) else o) for o in opts}
            if allowed_vals and ftype != "lookup_dataset" and s not in allowed_vals:
                errors.append(ValidationIssue(fk, "invalid_option", f"گزینه انتخاب‌شده برای «{label}» مجاز نیست.", f"Invalid option for {label}.").to_dict())
            else:
                normalized[fk] = s

        elif ftype == "multiselect":
            vals_list = val if isinstance(val, list) else [x.strip() for x in str(val).split(",") if x.strip()]
            opts = f.get("options_json") or f.get("options") or []
            allowed_vals = {str(o.get("value") if isinstance(o, dict) else o) for o in opts}
            if allowed_vals and any(str(v) not in allowed_vals for v in vals_list):
                errors.append(ValidationIssue(fk, "invalid_option", f"یکی از گزینه‌های «{label}» مجاز نیست.", f"Invalid selection in {label}.").to_dict())
            else:
                normalized[fk] = [str(v) for v in vals_list]

        elif ftype in ("checkbox", "switch"):
            if isinstance(val, bool):
                normalized[fk] = val
            else:
                normalized[fk] = str(val).strip().lower() in ("true", "1", "yes", "on", "بله")

        elif ftype in ("file", "signature"):
            if isinstance(val, dict):
                normalized[fk] = val
            else:
                normalized[fk] = str(val)
        else:
            normalized[fk] = val

    return normalized, errors


def record_form_validation_telemetry(
    db: Session,
    *,
    organization_id: str,
    user_id: Optional[str],
    form_name: str,
    route: str,
    field_key: str,
    error_code: str,
    source: str = "server",
    locale: str = "fa",
) -> None:
    """Persists strictly non-sensitive validation telemetry (zero field values, zero PII)."""
    try:
        db.add(
            FormValidationTelemetry(
                organization_id=organization_id,
                user_id=user_id,
                form_name=(form_name or "unknown")[:120],
                route=(route or "")[:180],
                field_key=(field_key or "")[:120],
                error_code=(error_code or "validation_error")[:80],
                source="client" if source == "client" else "server",
                locale="en" if locale == "en" else "fa",
            )
        )
        db.commit()
    except Exception:
        db.rollback()
