"""Unified Process Intelligence & BPMN Data Contract, KPI Formula Engine, Ordering Validator & 14-Check Data Quality Engine.

Single source of truth consumed by:
- backend/app/engines/bpmn_analytics.py
- backend/app/engines/process_intelligence.py
- backend/app/engines/process_mining_v13.py

Versioned governance:
- DATA_DICTIONARY_VERSION = "1.0.0"
- KPI_FORMULA_VERSION = "1.0.0"
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from app.core.rls_cls import DataSecurityContext, apply_cls_and_masking, is_safe_column_ident
from app.engines.warehouse import warehouse

DATA_DICTIONARY_VERSION = "1.0.0"
KPI_FORMULA_VERSION = "1.0.0"

SEMANTIC_ORG_DISCLAIMER_FA = (
    "زمان ثبت‌شده بیانگر توقف/انتظار در کارتابل است و به معنای زمان کار مفید یا عملکرد فردی "
    "بدون درنظرگرفتن پیچیدگی پرونده، تفویض یا عوامل بیرونی نیست."
)
SEMANTIC_CYCLE_DISCLAIMER_FA = (
    "مجموع زمان انتظار ثبت‌شده در گام‌ها ممکن است به‌دلیل هم‌زمانی، فاصله بین مراحل یا تاخیر ثبت، "
    "با زمان کل تقویمی چرخه (از اولین ورود تا آخرین خروج) متفاوت باشد."
)

UNIT_TO_HOURS: dict[str, float] = {
    "hours": 1.0,
    "hour": 1.0,
    "h": 1.0,
    "minutes": 1.0 / 60.0,
    "minute": 1.0 / 60.0,
    "m": 1.0 / 60.0,
    "seconds": 1.0 / 3600.0,
    "second": 1.0 / 3600.0,
    "s": 1.0 / 3600.0,
    "days": 24.0,
    "day": 24.0,
    "d": 24.0,
}

# Canonical status tokens (after Arabic->Persian & ZWNJ normalization)
CANONICAL_FINISHED_TOKENS = ("خاتمه یافته", "خاتمه‌یافته")
CANONICAL_IN_PROGRESS_TOKENS = ("درگردش", "در گردش")
CANONICAL_FINISHED_FA = "خاتمه یافته"
CANONICAL_IN_PROGRESS_FA = "درگردش"
CANONICAL_UNFINALIZED_FA = "نامشخص / بدون وضعیت نهایی"

# Negative status guard: never let unfinished/incomplete phrases match finished substrings
NEGATIVE_FINISHED_SUBSTRINGS = (
    "خاتمه نیافته",
    "خاتمه‌نیافته",
    "ناتمام",
    "نا تمام",
    "unfinished",
    "not finished",
    "incomplete",
    "unfinalized",
)

# Legacy compatibility aliases (reported as non-canonical in DQ unless user configured strict contract)
COMPAT_FINISHED_SUBSTRINGS = (
    "خاتمه یافته",
    "خاتمه یاب",
    "completed",
    "done",
    "closed",
    "approved",
    "finished",
    "تکمیل",
    "پایان",
    "بسته",
)
FINISHED_STATUS_LOWER = frozenset(COMPAT_FINISHED_SUBSTRINGS)


def is_finished_status_text(raw: Any) -> bool:
    if raw is None:
        return False
    low = norm_py_text(str(raw)).lower()
    if not low:
        return False
    if low in FINISHED_STATUS_LOWER:
        return True
    return any(tok in low for tok in COMPAT_FINISHED_SUBSTRINGS)
COMPAT_IN_PROGRESS_SUBSTRINGS = (
    "درگردش",
    "در گردش",
    "pending",
    "in progress",
    "in_progress",
    "active",
    "open",
    "waiting",
    "review",
    "انتظار",
    "بررسی",
    "باز",
    "جاری",
    "تاخیر",
    "تأخیر",
    "overdue",
)


@dataclass(frozen=True)
class CanonicalFieldSpec:
    key: str
    label_fa: str
    required_for: str
    aliases: tuple[tuple[str, float], ...]
    exclude_tokens: tuple[str, ...] = ()


CANONICAL_FIELD_SPECS: tuple[CanonicalFieldSpec, ...] = (
    CanonicalFieldSpec(
        key="process_field",
        label_fa="نام فرایند",
        required_for="تفکیک چندفرایند",
        aliases=(
            ("نام فرایندهای سازمان", 0.99),
            ("نام فرایند سازمان", 0.99),
            ("فرایندهای سازمان", 0.96),
            ("نام فرایند", 1.0),
            ("نام فرآیند", 1.0),
            ("عنوان فرایند", 0.96),
            ("نوع فرایند", 0.94),
            ("process_name", 1.0),
            ("workflow_name", 0.97),
            ("process_title", 0.95),
            ("process_type", 0.92),
            ("فرایند", 0.84),
            ("process", 0.80),
            ("workflow", 0.80),
        ),
        exclude_tokens=("step", "stage", "activity", "task", "گام", "مرحله", "فعالیت", "کد", "شناسه", "id", "code", "مدت", "زمان", "تاریخ", "wait", "sla", "time"),
    ),
    CanonicalFieldSpec(
        key="step_field",
        label_fa="نام گام",
        required_for="الزامی برای تمام تحلیل‌ها",
        aliases=(
            ("نام گام", 1.0),
            ("نام مرحله", 0.98),
            ("گامهای هر فرایند", 0.99),
            ("گام های هر فرایند", 0.99),
            ("گام فرایند", 0.96),
            ("مرحله فرایند", 0.96),
            ("مرحله فرآیند", 0.96),
            ("step_name", 1.0),
            ("activity_name", 0.99),
            ("activity", 0.97),
            ("stage_name", 0.95),
            ("task_name", 0.95),
            ("گام", 0.92),
            ("مرحله", 0.92),
            ("فعالیت", 0.93),
            ("step", 0.85),
            ("stage", 0.85),
            ("task", 0.84),
        ),
        exclude_tokens=("کد", "شناسه", "id", "code", "مدت", "زمان", "تاریخ", "wait", "sla", "تعداد", "شماره"),
    ),
    CanonicalFieldSpec(
        key="request_id_field",
        label_fa="شناسه درخواست (object_id)",
        required_for="الزامی برای شاخص‌های پرونده‌محور، مسیر، حلقه و FPY",
        aliases=(
            ("object_id", 1.0),
            ("request_id", 0.98),
            ("case_id", 0.98),
            ("request_code", 0.97),
            ("process_instance_id", 0.96),
            ("instance_id", 0.95),
            ("trace_id", 0.95),
            ("ticket_id", 0.90),
            ("شناسه درخواست", 0.98),
            ("کد درخواست", 0.97),
            ("شماره درخواست", 0.95),
            ("شناسه پرونده", 0.97),
            ("کد پرونده", 0.95),
            ("شماره پرونده", 0.94),
            ("کد رهگیری", 0.92),
            ("پرونده", 0.82),
            ("درخواست", 0.78),
        ),
        exclude_tokens=("عنوان", "موضوع", "title", "subject", "نام", "وضعیت", "status", "زمان", "تاریخ", "مدت"),
    ),
    CanonicalFieldSpec(
        key="row_id_field",
        label_fa="شناسه ردیف رویداد (id)",
        required_for="ترتیب صعودی رویدادها (پس از راستی‌آزمایی با زمان)",
        aliases=(
            ("id", 1.0),
            ("row_id", 0.99),
            ("event_id", 0.98),
            ("log_id", 0.97),
            ("seq_id", 0.95),
            ("شناسه ردیف", 0.98),
            ("شماره ردیف", 0.95),
            ("ردیف", 0.90),
        ),
        exclude_tokens=("object", "request", "case", "instance", "step", "process", "گام", "فرایند", "درخواست", "پرونده"),
    ),
    CanonicalFieldSpec(
        key="entered_at_field",
        label_fa="زمان ورود به کارتابل",
        required_for="ردیابی زمانی، چرخه تقویمی و راستی‌آزمایی id",
        aliases=(
            ("زمان ورود به کارتابل", 1.0),
            ("تاریخ ورود به کارتابل", 0.99),
            ("زمان ورود", 0.97),
            ("تاریخ ورود", 0.96),
            ("entered_at", 1.0),
            ("entry_time", 0.98),
            ("cartable_enter_at", 0.97),
            ("start_time", 0.93),
            ("started_at", 0.93),
            ("event_time", 0.92),
            ("occurred_at", 0.90),
            ("timestamp", 0.88),
            ("created_at", 0.84),
            ("زمان شروع", 0.90),
            ("تاریخ", 0.78),
        ),
        exclude_tokens=("خروج", "پایان", "exit", "end", "finish", "complete", "انتظار", "استاندارد", "wait", "sla"),
    ),
    CanonicalFieldSpec(
        key="exited_at_field",
        label_fa="زمان خروج از کارتابل",
        required_for="چرخه تقویمی و همخوانی با زمان ورود (هرگز جایگزین انتظار واقعی نیست)",
        aliases=(
            ("زمان خروج از کارتابل", 1.0),
            ("تاریخ خروج از کارتابل", 0.99),
            ("زمان خروج", 0.97),
            ("تاریخ خروج", 0.96),
            ("exited_at", 1.0),
            ("exit_time", 0.98),
            ("cartable_exit_at", 0.97),
            ("end_time", 0.95),
            ("completed_at", 0.94),
            ("finished_at", 0.93),
            ("closed_at", 0.90),
            ("زمان پایان", 0.92),
        ),
        exclude_tokens=("ورود", "شروع", "enter", "entry", "start", "انتظار", "استاندارد", "wait", "sla"),
    ),
    CanonicalFieldSpec(
        key="wait_field",
        label_fa="زمان انتظار واقعی",
        required_for="الزامی برای شاخص‌های انتظار (هرگز از ورود/خروج بازمحاسبه نمی‌شود)",
        aliases=(
            ("زمان انتظار واقعی", 1.0),
            ("مدت انتظار واقعی", 0.99),
            ("زمان انتظار", 0.97),
            ("مدت انتظار", 0.96),
            ("میزان انتظار", 0.94),
            ("wait_hours", 0.99),
            ("actual_wait", 0.99),
            ("actual_wait_hours", 0.99),
            ("wait_time", 0.97),
            ("waiting_hours", 0.95),
            ("duration_hours", 0.90),
            ("queue_hours", 0.90),
            ("انتظار", 0.85),
            ("تاخیر", 0.80),
            ("wait", 0.78),
        ),
        exclude_tokens=("استاندارد", "standard", "sla", "سقف", "مجاز", "مهلت", "هدف", "target", "ورود", "خروج"),
    ),
    CanonicalFieldSpec(
        key="standard_time_field",
        label_fa="زمان استاندارد",
        required_for="محاسبه انحراف و درصد خارج از استاندارد (هرگز ۲۴ جایگزین نمی‌شود)",
        aliases=(
            ("زمان استاندارد", 1.0),
            ("مدت استاندارد", 0.98),
            ("standard_time", 1.0),
            ("standard_hours", 0.99),
            ("sla_hours", 0.98),
            ("sla_target", 0.95),
            ("sla_limit", 0.95),
            ("target_hours", 0.92),
            ("sla", 0.86),
            ("سقف مجاز", 0.94),
            ("مهلت", 0.86),
            ("استاندارد", 0.85),
        ),
        exclude_tokens=("انتظار واقعی", "wait", "actual"),
    ),
    CanonicalFieldSpec(
        key="status_field",
        label_fa="وضعیت",
        required_for="تفکیک خاتمه یافته / درگردش / نامشخص و FPY",
        aliases=(
            ("وضعیت درخواست", 0.98),
            ("وضعیت گام", 0.98),
            ("وضعیت", 1.0),
            ("status", 1.0),
            ("state", 0.90),
            ("outcome", 0.82),
        ),
        exclude_tokens=("زمان", "تاریخ", "مدت", "کد", "شناسه"),
    ),
    CanonicalFieldSpec(
        key="assignee_field",
        label_fa="نام فرد",
        required_for="کارتابل فردی و مقایسه هم‌رده‌ها",
        aliases=(
            ("نام فرد در کارتابل", 1.0),
            ("نام فرد", 1.0),
            ("نام کارشناس", 0.98),
            ("صاحب کارتابل", 0.97),
            ("مسئول کارتابل", 0.96),
            ("نام مجری", 0.95),
            ("اقدام کننده", 0.94),
            ("نام کاربر", 0.92),
            ("assignee_name", 1.0),
            ("actor_name", 0.99),
            ("assignee", 0.97),
            ("actor", 0.96),
            ("handler", 0.92),
            ("operator", 0.90),
            ("owner_name", 0.90),
            ("employee_name", 0.90),
            ("کارشناس", 0.88),
            ("مجری", 0.86),
            ("مسئول", 0.86),
            ("فرد", 0.80),
        ),
        exclude_tokens=("فرایند", "گام", "مرحله", "پست", "سمت", "دفتر", "معاونت", "واحد", "role", "post", "office", "deputy", "department"),
    ),
    CanonicalFieldSpec(
        key="org_post_field",
        label_fa="پست سازمانی",
        required_for="تحلیل پست و مقایسه هم‌رده‌های پست سازمانی",
        aliases=(
            ("پست سازمانی", 1.0),
            ("عنوان پست", 0.98),
            ("پست", 0.93),
            ("سمت سازمانی", 0.96),
            ("سمت", 0.92),
            ("نقش", 0.88),
            ("org_post", 1.0),
            ("post_name", 0.98),
            ("assignee_role", 0.97),
            ("actor_role", 0.97),
            ("position", 0.92),
            ("role", 0.88),
        ),
        exclude_tokens=("نام فرد", "دفتر", "معاونت", "office", "deputy"),
    ),
    CanonicalFieldSpec(
        key="office_field",
        label_fa="دفتر محل خدمت",
        required_for="تحلیل سطح دفتر محل خدمت",
        aliases=(
            ("دفتر محل خدمت", 1.0),
            ("دفتر", 0.95),
            ("نام دفتر", 0.97),
            ("office_name", 1.0),
            ("office", 0.96),
            ("واحد محل خدمت", 0.92),
            ("واحد سازمانی", 0.88),
            ("department", 0.86),
            ("org_unit", 0.85),
            ("unit", 0.82),
        ),
        exclude_tokens=("معاونت", "deputy", "پست", "سمت", "role"),
    ),
    CanonicalFieldSpec(
        key="deputy_field",
        label_fa="معاونت محل خدمت",
        required_for="تحلیل سطح معاونت محل خدمت",
        aliases=(
            ("معاونت محل خدمت", 1.0),
            ("معاونت", 0.98),
            ("نام معاونت", 0.99),
            ("deputy_name", 1.0),
            ("deputy", 0.98),
            ("vice_presidency", 0.95),
            ("directorate", 0.88),
        ),
        exclude_tokens=("دفتر", "office", "پست", "سمت"),
    ),
    CanonicalFieldSpec(
        key="request_title_field",
        label_fa="عنوان درخواست",
        required_for="نمایش خوانای ردیف در کارتابل",
        aliases=(
            ("عنوان درخواست", 0.98),
            ("موضوع درخواست", 0.96),
            ("request_title", 0.98),
            ("case_title", 0.96),
            ("title", 0.88),
            ("subject", 0.85),
            ("عنوان", 0.84),
            ("موضوع", 0.82),
        ),
        exclude_tokens=("فرایند", "گام", "پست", "process", "step"),
    ),
)

CANONICAL_FIELD_KEYS: tuple[str, ...] = tuple(s.key for s in CANONICAL_FIELD_SPECS)


def norm_py_text(val: Any) -> str:
    s = str(val or "").strip()
    for a, b in (
        ("ي", "ی"),
        ("ى", "ی"),
        ("ك", "ک"),
        ("\u200c", " "),
        ("\u200f", ""),
    ):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def norm_col_token(val: Any) -> str:
    s = norm_py_text(val).lower().replace("آ", "ا").replace("أ", "ا").replace("إ", "ا").replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_persian_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    s = str(val).strip()
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬", "01234567890123456789.,")
    s = s.translate(trans).replace(",", "").strip()
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def unit_multiplier(source_unit: str = "hours", display_unit: str = "hours") -> float:
    src = UNIT_TO_HOURS.get((source_unit or "hours").strip().lower(), 1.0)
    dst = UNIT_TO_HOURS.get((display_unit or "hours").strip().lower(), 1.0)
    return src / max(dst, 1e-12)


def classify_status(
    val: Any,
    custom_finished: Optional[list[str]] = None,
    custom_in_progress: Optional[list[str]] = None,
    strict_contract: bool = False,
) -> tuple[str, bool]:
    """Returns (bucket, is_canonical) where bucket in {'finished', 'in_progress', 'unknown'}."""
    raw = norm_py_text(val).lower()
    if not raw:
        return "unknown", False

    fin_canon = tuple(norm_py_text(t).lower() for t in CANONICAL_FINISHED_TOKENS)
    inp_canon = tuple(norm_py_text(t).lower() for t in CANONICAL_IN_PROGRESS_TOKENS)
    if raw in fin_canon:
        return "finished", True
    if raw in inp_canon:
        return "in_progress", True

    if strict_contract:
        # Also allow explicit user custom lists even in strict mode if configured
        c_fin = [norm_py_text(t).lower() for t in (custom_finished or []) if str(t).strip()]
        c_inp = [norm_py_text(t).lower() for t in (custom_in_progress or []) if str(t).strip()]
        if raw in c_fin:
            return "finished", False
        if raw in c_inp:
            return "in_progress", False
        return "unknown", False

    c_fin = [norm_py_text(t).lower() for t in (custom_finished or []) if str(t).strip()]
    c_inp = [norm_py_text(t).lower() for t in (custom_in_progress or []) if str(t).strip()]
    if any(tok == raw or tok in raw for tok in c_fin):
        return "finished", False
    if any(tok == raw or tok in raw for tok in c_inp):
        return "in_progress", False
    if any(norm_py_text(tok).lower() in raw for tok in NEGATIVE_FINISHED_SUBSTRINGS):
        return "in_progress", False
    if any(norm_py_text(tok).lower() in raw for tok in COMPAT_FINISHED_SUBSTRINGS):
        return "finished", False
    if any(norm_py_text(tok).lower() in raw for tok in COMPAT_IN_PROGRESS_SUBSTRINGS):
        return "in_progress", False
    return "unknown", False


def bucket_to_canonical_fa(bucket: str) -> str:
    if bucket == "finished":
        return CANONICAL_FINISHED_FA
    if bucket == "in_progress":
        return CANONICAL_IN_PROGRESS_FA
    return CANONICAL_UNFINALIZED_FA


def determine_case_status_py(
    steps: list[dict[str, Any]],
    *,
    custom_finished: Optional[list[str]] = None,
    custom_in_progress: Optional[list[str]] = None,
    strict_contract: bool = False,
    terminal_steps: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Authoritative Python reference (Oracle) for computing ONE valid current status per independent process (`object_id`).

    Rules (default ordering by ascending `id`):
    1. Sort steps deterministically by:
       (id_num ASC NULLS LAST, id_str ASC NULLS LAST, entered_at ASC NULLS LAST,
        exited_at ASC NULLS LAST, status_tie_rank ASC, row_seq ASC)
       where status_tie_rank maps {'unknown': 0, 'finished': 1, 'in_progress': 2} so an active
       `درگردش` row wins on exact (id, timestamps) ties instead of silently getting overwritten.
    2. Never recalculate `wait` from entry/exit timestamps.
    3. Edge cases:
       - Missing/invalid statuses on all rows -> bucket='unknown' (unfinalized).
       - Trailing incomplete/invalid row after last valid step (with no exit & distinct id) ->
         if last valid was 'in_progress' => 'in_progress'; else => 'unknown' (unfinalized trailing step).
       - Backtracks / loops: handled naturally because ordering uses event `id` ASC, not static BPMN step rank.
       - Conditional branches: last executed branch by `id` ASC provides the final state.
       - Parallel open branches / tied max `id` with one active `درگردش` -> 'in_progress' (flagged).
       - Legacy stale prior step marked `درگردش` with strictly smaller `id` & earlier sequence followed
         by subsequent completed steps ending in `خاتمه یافته` -> 'finished' (flagged as stale_prior_open).
    """
    if not steps:
        return {
            "bucket": "unknown",
            "canonical_status": CANONICAL_UNFINALIZED_FA,
            "current_step": "",
            "latest_id": None,
            "has_duplicate_ids": False,
            "has_stale_open_prior_step": False,
            "has_parallel_open_branch": False,
            "has_trailing_incomplete_step": False,
            "reason": "empty_steps",
        }

    def _id_parts(raw_id: Any) -> tuple[float, str]:
        if raw_id is None or str(raw_id).strip() == "":
            return (float("inf"), "\uffff")
        num = parse_persian_float(raw_id)
        s = str(raw_id).strip()
        return (num if num is not None else float("inf"), s)

    def _ts_part(raw_ts: Any) -> str:
        if raw_ts is None or str(raw_ts).strip() == "":
            return "\uffff"
        return str(raw_ts).strip()

    status_rank_map = {"unknown": 0, "finished": 1, "in_progress": 2}
    enriched: list[dict[str, Any]] = []
    seen_ids: dict[tuple[float, str], int] = {}
    for idx, st in enumerate(steps):
        raw_id = st.get("id")
        id_num, id_str = _id_parts(raw_id)
        if id_str != "\uffff":
            seen_ids[(id_num, id_str)] = seen_ids.get((id_num, id_str), 0) + 1
        b, is_canon = classify_status(
            st.get("status"),
            custom_finished=custom_finished,
            custom_in_progress=custom_in_progress,
            strict_contract=strict_contract,
        )
        ent_raw = st.get("entered_at")
        ext_raw = st.get("exited_at")
        enriched.append(
            {
                **st,
                "_seq_orig": int(st.get("_seq", idx)),
                "_id_num": id_num,
                "_id_str": id_str,
                "_ent": _ts_part(ent_raw),
                "_ext": _ts_part(ext_raw),
                "_has_ext": ext_raw is not None and str(ext_raw).strip() != "",
                "_bucket": b,
                "_is_canon": is_canon,
                "_st_rank": status_rank_map.get(b, 0),
            }
        )

    enriched.sort(
        key=lambda r: (
            r["_id_num"],
            r["_id_str"],
            r["_ent"],
            r["_ext"],
            r["_st_rank"],
            r["_seq_orig"],
        )
    )
    has_dup_ids = any(cnt > 1 for cnt in seen_ids.values())
    last_raw = enriched[-1]
    valid_steps = [r for r in enriched if r["_bucket"] in ("finished", "in_progress")]

    if not valid_steps:
        return {
            "bucket": "unknown",
            "canonical_status": CANONICAL_UNFINALIZED_FA,
            "current_step": norm_py_text(last_raw.get("step_name") or ""),
            "latest_id": last_raw.get("id"),
            "has_duplicate_ids": has_dup_ids,
            "has_stale_open_prior_step": False,
            "has_parallel_open_branch": False,
            "has_trailing_incomplete_step": True,
            "reason": "no_valid_status",
        }

    last_valid = valid_steps[-1]
    trailing_incomplete = (
        last_raw["_bucket"] == "unknown"
        and (last_raw["_id_num"], last_raw["_id_str"]) != (last_valid["_id_num"], last_valid["_id_str"])
    )
    if trailing_incomplete:
        if last_valid["_bucket"] == "in_progress":
            return {
                "bucket": "in_progress",
                "canonical_status": CANONICAL_IN_PROGRESS_FA,
                "current_step": norm_py_text(last_raw.get("step_name") or last_valid.get("step_name") or ""),
                "latest_id": last_raw.get("id"),
                "has_duplicate_ids": has_dup_ids,
                "has_stale_open_prior_step": False,
                "has_parallel_open_branch": False,
                "has_trailing_incomplete_step": True,
                "reason": "trailing_unknown_after_in_progress",
            }
        return {
            "bucket": "unknown",
            "canonical_status": CANONICAL_UNFINALIZED_FA,
            "current_step": norm_py_text(last_raw.get("step_name") or last_valid.get("step_name") or ""),
            "latest_id": last_raw.get("id"),
            "has_duplicate_ids": has_dup_ids,
            "has_stale_open_prior_step": False,
            "has_parallel_open_branch": False,
            "has_trailing_incomplete_step": True,
            "reason": "trailing_invalid_unfinalized",
        }

    if last_valid["_bucket"] == "in_progress":
        return {
            "bucket": "in_progress",
            "canonical_status": CANONICAL_IN_PROGRESS_FA,
            "current_step": norm_py_text(last_valid.get("step_name") or ""),
            "latest_id": last_valid.get("id"),
            "has_duplicate_ids": has_dup_ids,
            "has_stale_open_prior_step": False,
            "has_parallel_open_branch": False,
            "has_trailing_incomplete_step": False,
            "reason": "latest_valid_in_progress",
        }

    # last_valid is 'finished' — distinguish tied/parallel open branch vs stale prior open row
    open_steps = [r for r in valid_steps if r["_bucket"] == "in_progress"]
    parallel_open = False
    stale_open = False
    lv_id = (last_valid["_id_num"], last_valid["_id_str"])
    for os_row in open_steps:
        os_id = (os_row["_id_num"], os_row["_id_str"])
        if os_id == lv_id:
            parallel_open = True
            break
        # Open branch initiated concurrently with or after the step preceding last_valid and still without exit
        if (not os_row["_has_ext"]) and last_valid["_ent"] != "\uffff" and os_row["_ent"] != "\uffff":
            if os_row["_ent"] >= last_valid["_ent"]:
                parallel_open = True
                break
        stale_open = True

    if parallel_open:
        return {
            "bucket": "in_progress",
            "canonical_status": CANONICAL_IN_PROGRESS_FA,
            "current_step": norm_py_text(last_valid.get("step_name") or ""),
            "latest_id": last_valid.get("id"),
            "has_duplicate_ids": has_dup_ids,
            "has_stale_open_prior_step": stale_open,
            "has_parallel_open_branch": True,
            "has_trailing_incomplete_step": False,
            "reason": "parallel_or_tied_open_branch",
        }

    term_norm = [norm_py_text(s) for s in (terminal_steps or []) if norm_py_text(s)]
    if term_norm and norm_py_text(last_valid.get("step_name") or "") not in term_norm:
        return {
            "bucket": "unknown",
            "canonical_status": CANONICAL_UNFINALIZED_FA,
            "current_step": norm_py_text(last_valid.get("step_name") or ""),
            "latest_id": last_valid.get("id"),
            "has_duplicate_ids": has_dup_ids,
            "has_stale_open_prior_step": stale_open,
            "has_parallel_open_branch": False,
            "has_trailing_incomplete_step": False,
            "reason": "non_terminal_final_step",
        }

    return {
        "bucket": "finished",
        "canonical_status": CANONICAL_FINISHED_FA,
        "current_step": norm_py_text(last_valid.get("step_name") or ""),
        "latest_id": last_valid.get("id"),
        "has_duplicate_ids": has_dup_ids,
        "has_stale_open_prior_step": stale_open,
        "has_parallel_open_branch": False,
        "has_trailing_incomplete_step": False,
        "reason": "latest_valid_finished",
    }


def sql_norm_str(col_expr: str) -> str:
    return (
        f"TRIM(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(COALESCE(CAST({col_expr} AS VARCHAR), ''), "
        f"'ي', 'ی'), 'ى', 'ی'), 'ك', 'ک'), CHR(8204), ' '), '  ', ' '))"
    )


def sql_norm_col(col_name: str) -> str:
    return sql_norm_str(f'"{col_name}"')


def _is_native_num_type(col_type: Optional[str]) -> bool:
    if not col_type:
        return False
    u = col_type.upper()
    return any(t in u for t in ("INT", "DOUBLE", "FLOAT", "REAL", "DECIMAL", "NUMERIC"))


def _is_native_ts_type(col_type: Optional[str]) -> bool:
    if not col_type:
        return False
    u = col_type.upper()
    return any(t in u for t in ("TIMESTAMP", "DATE"))


def sql_numeric_expr(col_name: str, col_type: Optional[str] = None) -> str:
    if _is_native_num_type(col_type):
        return f'CAST("{col_name}" AS DOUBLE)'
    digits = f"TRANSLATE(CAST(\"{col_name}\" AS VARCHAR), '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')"
    cleaned = f"REPLACE(REPLACE(REPLACE(TRIM({digits}), '٫', '.'), '٬', ''), ',', '')"
    return f"TRY_CAST(NULLIF({cleaned}, '') AS DOUBLE)"


def sql_timestamp_expr(col_name: str, col_type: Optional[str] = None, *, check_jalali: bool = True) -> str:
    """Parses Gregorian ISO/timezone timestamps AND Persian Jalali (1200..1600) strings into TIMESTAMPTZ without slow regex."""
    if _is_native_ts_type(col_type):
        return f'CAST("{col_name}" AS TIMESTAMPTZ)'
    norm_s = f"TRIM(TRANSLATE(CAST(\"{col_name}\" AS VARCHAR), '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))"
    if not check_jalali:
        return f'COALESCE(TRY_CAST("{col_name}" AS TIMESTAMPTZ), TRY_CAST(REPLACE({norm_s}, \'/\', \'-\') AS TIMESTAMPTZ))'

    # Vectorized STRING_SPLIT Jalali parser (zero PCRE regex overhead)
    norm_slash = f"REPLACE(REPLACE({norm_s}, 'T', ' '), '/', '-')"
    date_part = f"SPLIT_PART({norm_slash}, ' ', 1)"
    time_part = f"SPLIT_PART({norm_slash}, ' ', 2)"
    jy = f"TRY_CAST(SPLIT_PART({date_part}, '-', 1) AS INTEGER)"
    jm = f"TRY_CAST(SPLIT_PART({date_part}, '-', 2) AS INTEGER)"
    jd = f"TRY_CAST(SPLIT_PART({date_part}, '-', 3) AS INTEGER)"
    hh = f"COALESCE(TRY_CAST(NULLIF(SPLIT_PART({time_part}, ':', 1), '') AS INTEGER), 0)"
    mm = f"COALESCE(TRY_CAST(NULLIF(SPLIT_PART({time_part}, ':', 2), '') AS INTEGER), 0)"
    ss = f"COALESCE(TRY_CAST(NULLIF(SPLIT_PART(SPLIT_PART({time_part}, ':', 3), '.', 1), '') AS INTEGER), 0)"
    jy_adj = f"({jy} - 979)"
    jdn = (
        f"(365 * {jy_adj} + ({jy_adj} // 33) * 8 + ((({jy_adj} % 33) + 3) // 4) "
        f"+ CASE WHEN {jm} <= 6 THEN ({jm} - 1) * 31 ELSE 186 + ({jm} - 7) * 30 END + ({jd} - 1))"
    )
    valid_jalali = (
        f"({jy} BETWEEN 1200 AND 1600 AND {jm} BETWEEN 1 AND 12 "
        f"AND {jd} BETWEEN 1 AND (CASE WHEN {jm} <= 6 THEN 31 ELSE 30 END) "
        f"AND {hh} BETWEEN 0 AND 23 AND {mm} BETWEEN 0 AND 59 AND {ss} BETWEEN 0 AND 59)"
    )
    jalali_ts = (
        f"(CAST(DATE '1600-03-20' + INTERVAL ({jdn}) DAY AS TIMESTAMPTZ) "
        f"+ INTERVAL ({hh}) HOUR + INTERVAL ({mm}) MINUTE + INTERVAL ({ss}) SECOND)"
    )
    return (
        f"CASE "
        f"WHEN {jy} BETWEEN 1200 AND 1600 "
        f"THEN (CASE WHEN {valid_jalali} THEN {jalali_ts} ELSE NULL END) "
        f"ELSE COALESCE(TRY_CAST(\"{col_name}\" AS TIMESTAMPTZ), TRY_CAST(REPLACE({norm_s}, '/', '-') AS TIMESTAMPTZ)) "
        f"END"
    )


def sql_status_bucket_expr(
    status_col: Optional[str],
    custom_finished: Optional[list[str]] = None,
    custom_in_progress: Optional[list[str]] = None,
    strict_contract: bool = False,
) -> str:
    """3-way SQL classifier returning 'finished' | 'in_progress' | 'unknown'."""
    if not status_col:
        return "'in_progress'"
    s = f"LOWER({sql_norm_col(status_col)})"

    def _lit(tok: str) -> str:
        return "'" + norm_py_text(tok).lower().replace("'", "''") + "'"

    fin_canon_lits = ", ".join(_lit(t) for t in CANONICAL_FINISHED_TOKENS)
    inp_canon_lits = ", ".join(_lit(t) for t in CANONICAL_IN_PROGRESS_TOKENS)

    c_fin = [norm_py_text(t).lower() for t in (custom_finished or []) if str(t).strip()]
    c_inp = [norm_py_text(t).lower() for t in (custom_in_progress or []) if str(t).strip()]

    if strict_contract:
        fin_extra = f" OR {s} IN ({', '.join(_lit(t) for t in c_fin)})" if c_fin else ""
        inp_extra = f" OR {s} IN ({', '.join(_lit(t) for t in c_inp)})" if c_inp else ""
        return (
            f"CASE "
            f"WHEN {s} = '' THEN 'unknown' "
            f"WHEN {s} IN ({fin_canon_lits}){fin_extra} THEN 'finished' "
            f"WHEN {s} IN ({inp_canon_lits}){inp_extra} THEN 'in_progress' "
            f"ELSE 'unknown' END"
        )

    fin_likes = [
        f"{s} LIKE '%{norm_py_text(t).lower().replace(chr(39), chr(39)*2)}%'"
        for t in (*COMPAT_FINISHED_SUBSTRINGS, *c_fin)
    ]
    inp_likes = [
        f"{s} LIKE '%{norm_py_text(t).lower().replace(chr(39), chr(39)*2)}%'"
        for t in (*COMPAT_IN_PROGRESS_SUBSTRINGS, *c_inp)
    ]
    neg_likes = [
        f"{s} LIKE '%{norm_py_text(t).lower().replace(chr(39), chr(39)*2)}%'"
        for t in NEGATIVE_FINISHED_SUBSTRINGS
    ]
    c_fin_lits = ", ".join(_lit(t) for t in c_fin) if c_fin else ""
    c_inp_lits = ", ".join(_lit(t) for t in c_inp) if c_inp else ""
    c_fin_exact = f"WHEN {s} IN ({c_fin_lits}) THEN 'finished' " if c_fin_lits else ""
    c_inp_exact = f"WHEN {s} IN ({c_inp_lits}) THEN 'in_progress' " if c_inp_lits else ""
    return (
        f"CASE "
        f"WHEN {s} = '' THEN 'unknown' "
        f"WHEN {s} IN ({fin_canon_lits}) THEN 'finished' "
        f"WHEN {s} IN ({inp_canon_lits}) THEN 'in_progress' "
        f"{c_fin_exact}{c_inp_exact}"
        f"WHEN ({' OR '.join(neg_likes)}) THEN 'in_progress' "
        f"WHEN ({' OR '.join(fin_likes)}) THEN 'finished' "
        f"WHEN ({' OR '.join(inp_likes)}) THEN 'in_progress' "
        f"ELSE 'unknown' END"
    )


def sql_is_canonical_status_expr(status_col: Optional[str]) -> str:
    if not status_col:
        return "0"
    s = f"LOWER({sql_norm_col(status_col)})"
    fin_canon_lits = ", ".join("'" + norm_py_text(t).lower().replace("'", "''") + "'" for t in CANONICAL_FINISHED_TOKENS)
    inp_canon_lits = ", ".join("'" + norm_py_text(t).lower().replace("'", "''") + "'" for t in CANONICAL_IN_PROGRESS_TOKENS)
    return f"CASE WHEN {s} IN ({fin_canon_lits}, {inp_canon_lits}) THEN 1 ELSE 0 END"


def suggest_canonical_mapping(
    columns_info: list[dict[str, Any]],
    existing_mapping: Optional[dict[str, Any]] = None,
    user_confirmed: bool = False,
    denied_columns: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Produces explainable 13-field mapping with per-field confidence, candidates, and ambiguity warnings."""
    denied = denied_columns or set()
    entries: list[dict[str, str]] = []
    avail_set: set[str] = set()
    for c in columns_info:
        name = str(c.get("name") or c.get("column_name") or "").strip()
        if not name or name in denied or not is_safe_column_ident(name):
            continue
        label = str(c.get("label") or c.get("display_name") or name)
        avail_set.add(name)
        entries.append(
            {
                "name": name,
                "label": label,
                "n_name": norm_col_token(name),
                "n_label": norm_col_token(label),
            }
        )

    existing = dict(existing_mapping or {})
    # Bridge alias keys from process_intelligence naming to canonical widget keys
    compat_aliases = {
        "process_field": ("process_field", "process_name"),
        "step_field": ("step_field", "activity"),
        "request_id_field": ("request_id_field", "case_id", "object_id"),
        "row_id_field": ("row_id_field", "row_id", "id"),
        "entered_at_field": ("entered_at_field", "entered_at", "start_time", "timestamp"),
        "exited_at_field": ("exited_at_field", "exited_at", "end_time"),
        "wait_field": ("wait_field", "wait_hours", "wait_time"),
        "standard_time_field": ("standard_time_field", "sla_field", "sla_hours", "standard_time"),
        "status_field": ("status_field", "status"),
        "assignee_field": ("assignee_field", "actor", "assignee_name"),
        "org_post_field": ("org_post_field", "assignee_role_field", "org_post"),
        "office_field": ("office_field", "department_field", "department", "office_name"),
        "deputy_field": ("deputy_field", "deputy_name"),
        "request_title_field": ("request_title_field", "request_title"),
    }

    mapping: dict[str, Any] = {}
    candidates: dict[str, list[dict[str, Any]]] = {}
    used_cols: set[str] = set()
    warnings: list[str] = []

    for spec in CANONICAL_FIELD_SPECS:
        # 1. Explicit existing value takes priority if valid & safe
        explicit_val = None
        for ak in compat_aliases.get(spec.key, (spec.key,)):
            v = existing.get(ak)
            if isinstance(v, str) and v.strip() in avail_set:
                explicit_val = v.strip()
                break

        scored: list[dict[str, Any]] = []
        ex_toks = [norm_col_token(t) for t in spec.exclude_tokens if t]
        for ent in entries:
            best_conf = 0.0
            best_reason = ""
            hay = f"{ent['n_name']} {ent['n_label']}"
            for alias, weight in spec.aliases:
                pa = norm_col_token(alias)
                if not pa:
                    continue
                if any(et in hay and et not in pa for et in ex_toks):
                    continue
                if ent["n_name"] == pa or ent["n_label"] == pa:
                    if weight > best_conf:
                        best_conf = weight
                        best_reason = f"تطابق دقیق با «{alias}»"
                elif pa in ent["n_name"] or pa in ent["n_label"]:
                    c_score = round(weight * 0.86, 3)
                    if c_score > best_conf:
                        best_conf = c_score
                        best_reason = f"شامل عبارت «{alias}»"
            if best_conf > 0:
                scored.append(
                    {
                        "column": ent["name"],
                        "label": ent["label"],
                        "confidence": round(best_conf, 3),
                        "reason": best_reason,
                    }
                )
        scored.sort(key=lambda x: (-x["confidence"], x["column"]))
        candidates[spec.key] = scored[:4]

        if explicit_val:
            mapping[spec.key] = explicit_val
            if spec.key not in ("request_title_field",):
                used_cols.add(explicit_val)
        else:
            pick = next((c for c in scored if c["column"] not in used_cols), None)
            # Office <-> department compatibility: if office_field fell back to department and no explicit dept exists, both can share
            mapping[spec.key] = pick["column"] if pick else ""
            if pick and spec.key not in ("request_title_field",):
                used_cols.add(pick["column"])

        # Ambiguity check
        top_cands = candidates[spec.key]
        if not explicit_val and len(top_cands) >= 2 and abs(top_cands[0]["confidence"] - top_cands[1]["confidence"]) < 0.06:
            warnings.append(
                f"ابهام در نگاشت «{spec.label_fa}»: دو ستون «{top_cands[0]['column']}» و «{top_cands[1]['column']}» امتیاز نزدیک دارند."
            )

    # Preserve legacy synchronized aliases so existing UI/tests continue to work seamlessly
    if mapping.get("standard_time_field"):
        mapping["sla_field"] = mapping["standard_time_field"]
    else:
        mapping["sla_field"] = ""
    if mapping.get("org_post_field"):
        mapping["assignee_role_field"] = mapping["org_post_field"]
    else:
        mapping["assignee_role_field"] = ""
    if mapping.get("office_field"):
        mapping["department_field"] = mapping["office_field"]
    else:
        mapping["department_field"] = ""

    # Check missing core fields & confidence thresholds
    conflicts: list[str] = []
    for req_key, req_label in (
        ("step_field", "نام گام"),
        ("request_id_field", "شناسه درخواست / object_id"),
        ("wait_field", "زمان انتظار واقعی"),
    ):
        if not mapping.get(req_key):
            conflicts.append(f"ستون «{req_label}» شناسایی یا نگاشت نشده است.")

    low_conf_fields: list[str] = []
    for spec in CANONICAL_FIELD_SPECS:
        chosen = mapping.get(spec.key)
        if not chosen:
            continue
        top = next((c for c in candidates[spec.key] if c["column"] == chosen), None)
        if not user_confirmed and top and top["confidence"] < 0.88:
            low_conf_fields.append(spec.label_fa)

    if low_conf_fields:
        warnings.append(
            "ستون‌های نیازمند بررسی و تایید کاربر: " + "، ".join(low_conf_fields)
        )

    requires_confirmation = not bool(user_confirmed) or bool(conflicts) or bool(warnings)
    return {
        "version": DATA_DICTIONARY_VERSION,
        "mapping": mapping,
        "candidates": candidates,
        "conflicts": conflicts,
        "warnings": warnings,
        "is_confirmed": bool(user_confirmed),
        "requires_confirmation": requires_confirmation,
    }


def _partition_cols_sql(proc_col: Optional[str], req_col: Optional[str], active_process: Optional[str]) -> str:
    if not req_col:
        return "CAST('__SINGLE__' AS VARCHAR)"
    if proc_col and active_process is None:
        return f"({sql_norm_col(proc_col)} || '::' || COALESCE(NULLIF(TRIM(CAST(\"{req_col}\" AS VARCHAR)), ''), '__MISSING_OBJ__'))"
    return f"COALESCE(NULLIF(TRIM(CAST(\"{req_col}\" AS VARCHAR)), ''), '__MISSING_OBJ__')"


def _col_types_map(cols_meta: Optional[list[dict[str, Any]]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in (cols_meta or []):
        cn = str(m.get("column_name") or m.get("name") or "").strip()
        ct = str(m.get("column_type") or m.get("type") or "").strip()
        if cn and ct:
            out[cn] = ct
    return out


def _detect_col_types(base_ctes: str, base_params: list[Any], cols_meta: Optional[list[dict[str, Any]]] = None) -> dict[str, str]:
    ct = _col_types_map(cols_meta)
    if ct:
        return ct
    try:
        res = warehouse.execute_query(f"WITH {base_ctes} DESCRIBE SELECT * FROM _proc_base", base_params, limit=200)
    except Exception:
        try:
            # Fallback via DuckDB DESCRIBE subquery syntax
            res = warehouse.execute_query(f"DESCRIBE (WITH {base_ctes} SELECT * FROM _proc_base)", base_params, limit=200)
        except Exception:
            return {}
    for r in res.get("rows", []):
        cn = str(r.get("column_name") or "").strip()
        tp = str(r.get("column_type") or "").strip()
        if cn and tp:
            ct[cn] = tp
    return ct


def _detect_jalali_flags(
    base_ctes: str,
    base_params: list[Any],
    cols: list[Optional[str]],
    col_types: dict[str, str],
) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    check_cols = [c for c in cols if c and not _is_native_ts_type(col_types.get(c))]
    if not check_cols:
        return flags
    exprs = ", ".join(
        f"EXISTS(SELECT 1 FROM _proc_base WHERE SUBSTR(LTRIM(TRANSLATE(CAST(\"{c}\" AS VARCHAR), '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')), 1, 2) IN ('12','13','14','15')) AS \"j_{idx}\""
        for idx, c in enumerate(check_cols)
    )
    try:
        res = warehouse.execute_query(f"WITH {base_ctes} SELECT {exprs}", base_params, limit=1)
        row = res["rows"][0] if res["rows"] else {}
        for idx, c in enumerate(check_cols):
            flags[c] = bool(row.get(f"j_{idx}"))
    except Exception:
        for c in check_cols:
            flags[c] = True
    return flags


def _order_by_sql(
    row_id_col: Optional[str],
    entered_col: Optional[str],
    exited_col: Optional[str],
    mode: str = "id_asc",
    col_types: Optional[dict[str, str]] = None,
    jalali_flags: Optional[dict[str, bool]] = None,
    status_bucket_expr: Optional[str] = None,
) -> str:
    ct = col_types or {}
    jf = jalali_flags or {}
    parts: list[str] = []
    if mode == "id_asc" and row_id_col:
        if _is_native_num_type(ct.get(row_id_col)):
            parts.append(f'"{row_id_col}" ASC NULLS LAST')
        else:
            parts.append(f"{sql_numeric_expr(row_id_col, ct.get(row_id_col))} ASC NULLS LAST")
            parts.append(f'CAST("{row_id_col}" AS VARCHAR) ASC NULLS LAST')
        if entered_col:
            parts.append(f"{sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, True))} ASC NULLS LAST")
        if exited_col:
            parts.append(f"{sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, True))} ASC NULLS LAST")
    elif mode != "id_asc":
        if entered_col:
            parts.append(f"{sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, True))} ASC NULLS LAST")
        if exited_col:
            parts.append(f"{sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, True))} ASC NULLS LAST")
        if row_id_col:
            if _is_native_num_type(ct.get(row_id_col)):
                parts.append(f'"{row_id_col}" ASC NULLS LAST')
            else:
                parts.append(f"{sql_numeric_expr(row_id_col, ct.get(row_id_col))} ASC NULLS LAST")
                parts.append(f'CAST("{row_id_col}" AS VARCHAR) ASC NULLS LAST')
    elif entered_col:
        parts.append(f"{sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, True))} ASC NULLS LAST")
        if exited_col:
            parts.append(f"{sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, True))} ASC NULLS LAST")
    if status_bucket_expr:
        parts.append(
            f"(CASE ({status_bucket_expr}) WHEN 'in_progress' THEN 2 WHEN 'finished' THEN 1 ELSE 0 END) ASC"
        )
    if not parts:
        return "1 ASC"
    return ", ".join(parts)


def build_canonical_case_cte_sql(
    cfg: dict[str, Any],
    *,
    source_cte: str = "_proc_base",
    col_types: Optional[dict[str, str]] = None,
    jalali_flags: Optional[dict[str, bool]] = None,
    strict_status_contract: bool = False,
    wait_mult: float = 1.0,
    scope_by_process: bool = False,
) -> tuple[str, list[Any]]:
    """
    Generates canonical SQL CTEs (`_case_events`, `_case_summary`) matching `determine_case_status_py` 1:1.
    - Guarantees EXACTLY ONE current status ('finished' | 'in_progress' | 'unknown') per independent process (`object_id`).
    - Default ordering uses `id` ASC with deterministic tie-breakers (entered_at, exited_at, active status priority).
    - NEVER recalculates `wait` from entry/exit timestamps.
    """
    ct = col_types or {}
    jf = jalali_flags or {}
    proc_col = cfg.get("process_field")
    step_col = cfg.get("step_field")
    req_col = cfg.get("request_id_field")
    row_id_col = cfg.get("row_id_field")
    entered_col = cfg.get("entered_at_field")
    exited_col = cfg.get("exited_at_field")
    wait_col = cfg.get("wait_field")
    std_col = cfg.get("standard_time_field") or cfg.get("sla_field")
    status_col = cfg.get("status_field")
    assg_col = cfg.get("assignee_field")
    post_col = cfg.get("org_post_field") or cfg.get("assignee_role_field")
    office_col = cfg.get("office_field") or cfg.get("department_field")
    deputy_col = cfg.get("deputy_field")

    proc_expr = sql_norm_col(proc_col) if proc_col else "'فرایند اصلی'"
    step_expr = sql_norm_col(step_col) if step_col else "''"
    req_raw_expr = f'COALESCE(NULLIF(TRIM(CAST("{req_col}" AS VARCHAR)), \'\'), \'__MISSING_OBJ__\')' if req_col else "'__SINGLE__'"
    obj_key_expr = (
        f"({proc_expr} || '::' || {req_raw_expr})" if (scope_by_process and proc_col and req_col) else req_raw_expr
    )

    id_num_expr = (
        (f'CAST("{row_id_col}" AS DOUBLE)' if _is_native_num_type(ct.get(row_id_col)) else sql_numeric_expr(row_id_col, ct.get(row_id_col)))
        if row_id_col
        else "NULL::DOUBLE"
    )
    id_str_expr = (
        f'NULLIF(TRIM(CAST("{row_id_col}" AS VARCHAR)), \'\')'
        if row_id_col
        else "NULL::VARCHAR"
    )
    ent_ts = sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, True)) if entered_col else "NULL::TIMESTAMPTZ"
    ext_ts = sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, True)) if exited_col else "NULL::TIMESTAMPTZ"
    has_ext_expr = (
        (f'("{exited_col}" IS NOT NULL)' if _is_native_ts_type(ct.get(exited_col)) else f'(NULLIF(TRIM(CAST("{exited_col}" AS VARCHAR)), \'\') IS NOT NULL)')
        if exited_col
        else "FALSE"
    )
    wait_num = (
        f"(CASE WHEN ({sql_numeric_expr(wait_col, ct.get(wait_col))}) >= 0 THEN ({sql_numeric_expr(wait_col, ct.get(wait_col))}) * {wait_mult} ELSE NULL END)"
        if wait_col
        else "NULL::DOUBLE"
    )
    std_num = (
        f"(CASE WHEN ({sql_numeric_expr(std_col, ct.get(std_col))}) > 0 THEN ({sql_numeric_expr(std_col, ct.get(std_col))}) * {wait_mult} ELSE NULL END)"
        if std_col
        else "NULL::DOUBLE"
    )
    st_bucket_sql = sql_status_bucket_expr(
        status_col,
        custom_finished=cfg.get("finished_status_values"),
        custom_in_progress=cfg.get("pending_status_values"),
        strict_contract=strict_status_contract,
    )
    mode = "entered_at_then_id" if (cfg.get("order_strategy") == "timestamp_first" or not row_id_col) else "id_asc"
    ord_sql = _order_by_sql(
        row_id_col,
        entered_col,
        exited_col,
        mode=mode,
        col_types=ct,
        jalali_flags=jf,
        status_bucket_expr=st_bucket_sql,
    )

    terminal_steps = [norm_py_text(s) for s in (cfg.get("terminal_steps") or []) if norm_py_text(s)]
    params: list[Any] = []
    if terminal_steps:
        t_ph = ", ".join(["?"] * len(terminal_steps))
        term_cond_sql = f" AND last_valid_step IN ({t_ph})"
        params.extend(terminal_steps)
    else:
        term_cond_sql = ""

    cte_sql = (
        f"_case_events AS ("
        f"  SELECT "
        f"  {obj_key_expr} AS obj_k, "
        f"  {req_raw_expr} AS object_id_val, "
        f"  {proc_expr} AS proc_k, "
        f"  {step_expr} AS step_k, "
        f"  {id_num_expr} AS id_num, "
        f"  {id_str_expr} AS id_str, "
        f"  {ent_ts} AS ent_ts, "
        f"  {ext_ts} AS ext_ts, "
        f"  {has_ext_expr} AS has_ext, "
        f"  {wait_num} AS wait_v, "
        f"  {std_num} AS std_v, "
        f"  {st_bucket_sql} AS st_b, "
        + (f'CAST("{assg_col}" AS VARCHAR) AS assg_v, ' if assg_col else "'' AS assg_v, ")
        + (f'CAST("{post_col}" AS VARCHAR) AS post_v, ' if post_col else "'' AS post_v, ")
        + (f'CAST("{office_col}" AS VARCHAR) AS off_v, ' if office_col else "'' AS off_v, ")
        + (f'CAST("{deputy_col}" AS VARCHAR) AS dep_v, ' if deputy_col else "'' AS dep_v, ")
        + f"  ROW_NUMBER() OVER (PARTITION BY {obj_key_expr} ORDER BY {ord_sql}) AS seq_no "
        + f"  FROM {source_cte}"
        + (f" WHERE {req_raw_expr} != '__MISSING_OBJ__'" if req_col else "")
        + "), "
        f"_case_lv AS ("
        f"  SELECT *, "
        f"  MAX(CASE WHEN st_b IN ('finished', 'in_progress') THEN seq_no ELSE 0 END) OVER (PARTITION BY obj_k) AS max_valid_seq "
        f"  FROM _case_events"
        f"), "
        f"_case_agg_base AS ("
        f"  SELECT obj_k, "
        f"  ANY_VALUE(object_id_val) AS object_id, "
        f"  ARG_MAX(proc_k, seq_no) AS process_name, "
        f"  COUNT(*) AS step_count, "
        f"  COUNT(DISTINCT NULLIF(step_k, '')) AS distinct_steps_count, "
        f"  COUNT(*) FILTER (WHERE st_b = 'finished') AS finished_steps, "
        f"  COUNT(*) FILTER (WHERE st_b = 'in_progress') AS in_progress_steps, "
        f"  COUNT(*) FILTER (WHERE st_b IN ('finished', 'in_progress')) AS valid_steps_count, "
        f"  COUNT(id_str) - COUNT(DISTINCT id_str) AS dup_id_extra_count, "
        f"  COUNT(wait_v) AS valid_wait_count, "
        f"  COUNT(*) FILTER (WHERE wait_v IS NULL) AS invalid_wait_count, "
        f"  COALESCE(SUM(wait_v), 0.0) AS total_wait, "
        f"  CASE WHEN COUNT(wait_v) > 0 THEN SUM(wait_v) ELSE NULL END AS valid_total_wait, "
        f"  AVG(wait_v) AS avg_wait, "
        f"  MEDIAN(wait_v) AS median_wait, "
        f"  QUANTILE_CONT(wait_v, 0.90) AS p90_wait, "
        f"  MIN(wait_v) AS min_wait, "
        f"  MAX(wait_v) AS max_wait, "
        f"  MIN(ent_ts) AS first_entered_at, "
        f"  MAX(COALESCE(ext_ts, ent_ts)) AS last_exited_at, "
        f"  ARG_MAX(st_b, seq_no) AS last_raw_st, "
        f"  ARG_MAX(id_num, seq_no) AS last_raw_id_num, "
        f"  ARG_MAX(id_str, seq_no) AS last_raw_id_str, "
        f"  ARG_MAX(step_k, seq_no) AS last_raw_step, "
        f"  MAX(CASE WHEN seq_no = max_valid_seq THEN st_b ELSE NULL END) AS last_valid_st, "
        f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_num ELSE NULL END) AS last_valid_id_num, "
        f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_str ELSE NULL END) AS last_valid_id_str, "
        f"  MAX(CASE WHEN seq_no = max_valid_seq THEN ent_ts ELSE NULL END) AS last_valid_ent_ts, "
        f"  MAX(CASE WHEN seq_no = max_valid_seq THEN step_k ELSE NULL END) AS last_valid_step, "
        f"  ARG_MAX(assg_v, seq_no) AS latest_assignee, "
        f"  ARG_MAX(post_v, seq_no) AS latest_org_post, "
        f"  ARG_MAX(off_v, seq_no) AS latest_office, "
        f"  ARG_MAX(dep_v, seq_no) AS latest_deputy, "
        f"  STRING_AGG(NULLIF(step_k, ''), ' ← ' ORDER BY seq_no) AS steps_trail "
        f"  FROM _case_lv GROUP BY obj_k"
        f"), "
        f"_case_parallel_chk AS ("
        f"  SELECT b.obj_k, "
        f"  MAX(CASE WHEN e.st_b = 'in_progress' AND ("
        f"    (e.id_num IS NOT DISTINCT FROM b.last_valid_id_num AND e.id_str IS NOT DISTINCT FROM b.last_valid_id_str) "
        f"    OR (NOT e.has_ext AND b.last_valid_ent_ts IS NOT NULL AND e.ent_ts IS NOT NULL AND e.ent_ts >= b.last_valid_ent_ts)"
        f"  ) THEN 1 ELSE 0 END) AS has_parallel_open "
        f"  FROM _case_agg_base b INNER JOIN _case_events e ON b.obj_k = e.obj_k "
        f"  GROUP BY b.obj_k"
        f"), "
        f"_case_summary AS ("
        f"  SELECT b.*, "
        f"  COALESCE(p.has_parallel_open, 0) AS has_parallel_open, "
        f"  (b.last_raw_st = 'unknown' AND b.valid_steps_count > 0 AND (b.last_raw_id_num IS DISTINCT FROM b.last_valid_id_num OR b.last_raw_id_str IS DISTINCT FROM b.last_valid_id_str)) AS is_trailing_unknown, "
        f"  CASE "
        f"    WHEN b.valid_steps_count = 0 THEN 'unknown' "
        f"    WHEN (b.last_raw_st = 'unknown' AND b.valid_steps_count > 0 AND (b.last_raw_id_num IS DISTINCT FROM b.last_valid_id_num OR b.last_raw_id_str IS DISTINCT FROM b.last_valid_id_str)) AND b.last_valid_st = 'in_progress' THEN 'in_progress' "
        f"    WHEN (b.last_raw_st = 'unknown' AND b.valid_steps_count > 0 AND (b.last_raw_id_num IS DISTINCT FROM b.last_valid_id_num OR b.last_raw_id_str IS DISTINCT FROM b.last_valid_id_str)) THEN 'unknown' "
        f"    WHEN b.last_valid_st = 'in_progress' THEN 'in_progress' "
        f"    WHEN b.last_valid_st = 'finished' AND COALESCE(p.has_parallel_open, 0) = 1 THEN 'in_progress' "
        f"    WHEN b.last_valid_st = 'finished'{term_cond_sql} THEN 'finished' "
        f"    ELSE 'unknown' "
        f"  END AS current_status_bucket, "
        f"  CASE "
        f"    WHEN b.valid_steps_count = 0 THEN '{CANONICAL_UNFINALIZED_FA}' "
        f"    WHEN (b.last_raw_st = 'unknown' AND b.valid_steps_count > 0 AND (b.last_raw_id_num IS DISTINCT FROM b.last_valid_id_num OR b.last_raw_id_str IS DISTINCT FROM b.last_valid_id_str)) AND b.last_valid_st = 'in_progress' THEN '{CANONICAL_IN_PROGRESS_FA}' "
        f"    WHEN (b.last_raw_st = 'unknown' AND b.valid_steps_count > 0 AND (b.last_raw_id_num IS DISTINCT FROM b.last_valid_id_num OR b.last_raw_id_str IS DISTINCT FROM b.last_valid_id_str)) THEN '{CANONICAL_UNFINALIZED_FA}' "
        f"    WHEN b.last_valid_st = 'in_progress' THEN '{CANONICAL_IN_PROGRESS_FA}' "
        f"    WHEN b.last_valid_st = 'finished' AND COALESCE(p.has_parallel_open, 0) = 1 THEN '{CANONICAL_IN_PROGRESS_FA}' "
        f"    WHEN b.last_valid_st = 'finished'{term_cond_sql} THEN '{CANONICAL_FINISHED_FA}' "
        f"    ELSE '{CANONICAL_UNFINALIZED_FA}' "
        f"  END AS current_status, "
        f"  COALESCE(NULLIF(b.last_valid_step, ''), b.last_raw_step) AS current_step "
        f"  FROM _case_agg_base b LEFT JOIN _case_parallel_chk p ON b.obj_k = p.obj_k"
        f")"
    )
    return cte_sql, params


def validate_event_ordering(
    base_ctes: str,
    base_params: list[Any],
    cfg: dict[str, Any],
    active_process: Optional[str] = None,
    col_types: Optional[dict[str, str]] = None,
    jalali_flags: Optional[dict[str, bool]] = None,
) -> dict[str, Any]:
    """Validates ascending `row_id` vs `entered_at`/`exited_at` across 100% of rows."""
    ct = col_types if col_types is not None else _detect_col_types(base_ctes, base_params)
    proc_col = cfg.get("process_field")
    req_col = cfg.get("request_id_field")
    row_id_col = cfg.get("row_id_field")
    entered_col = cfg.get("entered_at_field")
    exited_col = cfg.get("exited_at_field")
    jf = jalali_flags if jalali_flags is not None else _detect_jalali_flags(base_ctes, base_params, [entered_col, exited_col], ct)

    if not req_col:
        return {
            "row_id_mapped": bool(row_id_col),
            "entered_at_mapped": bool(entered_col),
            "exited_at_mapped": bool(exited_col),
            "effective_order_by": "rowid_fallback",
            "authoritative_order_verified": False,
            "id_timestamp_inversions_count": 0,
            "inversion_rate_pct": 0.0,
            "exited_before_entered_count": 0,
            "note_fa": "ستون object_id نگاشت نشده است؛ ترتیب مسیرها قابل راستی‌آزمایی نیست.",
        }

    obj_key = _partition_cols_sql(proc_col, req_col, active_process)
    ts_ent = sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, False)) if entered_col else "NULL::TIMESTAMPTZ"
    ts_ext = sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, False)) if exited_col else "NULL::TIMESTAMPTZ"
    id_ord = (
        f'"{row_id_col}" ASC NULLS LAST'
        if (row_id_col and _is_native_num_type(ct.get(row_id_col)))
        else (f"{sql_numeric_expr(row_id_col, ct.get(row_id_col))} ASC NULLS LAST, CAST(\"{row_id_col}\" AS VARCHAR) ASC NULLS LAST" if row_id_col else "1 ASC")
    )

    rid_sel = (
        f'"{row_id_col}" AS _rid'
        if (row_id_col and _is_native_num_type(ct.get(row_id_col)))
        else (f"{sql_numeric_expr(row_id_col, ct.get(row_id_col))} AS _rid_n, CAST(\"{row_id_col}\" AS VARCHAR) AS _rid_s" if row_id_col else "1 AS _rid")
    )
    rid_ord = "_rid ASC NULLS LAST" if (not row_id_col or _is_native_num_type(ct.get(row_id_col))) else "_rid_n ASC NULLS LAST, _rid_s ASC NULLS LAST"

    if row_id_col and entered_col:
        sql = (
            f"WITH {base_ctes}, "
            f"_ts AS (SELECT {obj_key} AS obj_k, {ts_ent} AS ent_ts, {ts_ext} AS ext_ts, {rid_sel} FROM _proc_base), "
            f"_ord AS ("
            f"  SELECT ent_ts, ext_ts, "
            f"  LAG(ent_ts) OVER (PARTITION BY obj_k ORDER BY {rid_ord}) AS prev_ent_ts "
            f"  FROM _ts"
            f") "
            f"SELECT COUNT(*) AS total_rows, "
            f"COUNT(*) FILTER (WHERE ent_ts IS NOT NULL AND prev_ent_ts IS NOT NULL AND ent_ts < prev_ent_ts) AS inv_cnt, "
            f"COUNT(*) FILTER (WHERE ent_ts IS NOT NULL) AS valid_ent_cnt, "
            f"COUNT(*) FILTER (WHERE ent_ts IS NOT NULL AND ext_ts IS NOT NULL AND ext_ts < ent_ts) AS rev_ts_cnt "
            f"FROM _ord"
        )
        res = warehouse.execute_query(sql, base_params, limit=1)
        row = res["rows"][0] if res["rows"] else {}
        total = int(row.get("total_rows") or 0)
        inv_cnt = int(row.get("inv_cnt") or 0)
        valid_ent = int(row.get("valid_ent_cnt") or 0)
        rev_ts = int(row.get("rev_ts_cnt") or 0)
        inv_pct = round((inv_cnt / max(valid_ent, 1)) * 100.0, 3) if valid_ent > 0 else 0.0
        if inv_cnt == 0:
            eff_mode = "id_asc"
            verified = True
            note = "ترتیب صعودی شناسه ردیف (id) با زمان ورود در کارتابل ۱۰۰٪ هم‌راستا است."
        elif cfg.get("order_strategy") == "timestamp_first" and total > 0 and (valid_ent / total) >= 0.8:
            eff_mode = "entered_at_then_id"
            verified = False
            note = f"{inv_cnt} مورد وارونگی بین ترتیب صعودی id و زمان ورود شناسایی شد؛ ترتیب براساس زمان ورود و سپس id اعمال شد."
        else:
            eff_mode = "id_asc"
            verified = False
            note = f"ترتیب پیش‌فرض براساس id صعودی (با tie-breaker زمانی و وضعیت فعال) اعمال شد؛ {inv_cnt} مورد وارونگی id با زمان ورود برای بررسی کیفیت ثبت گردید."
    elif row_id_col:
        eff_mode = "id_asc"
        verified = False
        inv_cnt = 0
        inv_pct = 0.0
        rev_ts = 0
        note = "زمان ورود نگاشت نشده است؛ ترتیب براساس id صعودی اعمال شد بدون امکان راستی‌آزمایی زمانی."
    elif entered_col:
        eff_mode = "entered_at_then_id"
        verified = True
        inv_cnt = 0
        inv_pct = 0.0
        rev_ts = 0
        if exited_col:
            r2 = warehouse.execute_query(
                f"WITH {base_ctes} SELECT COUNT(*) FILTER (WHERE {ts_ent} IS NOT NULL AND {ts_ext} IS NOT NULL AND {ts_ext} < {ts_ent}) AS rev FROM _proc_base",
                base_params,
                limit=1,
            )
            rev_ts = int((r2["rows"][0] if r2["rows"] else {}).get("rev") or 0)
        note = "ستون id وجود ندارد؛ ترتیب براساس زمان ورود به کارتابل و زمان خروج محاسبه شد."
    else:
        eff_mode = "rowid_fallback"
        verified = False
        inv_cnt = 0
        inv_pct = 0.0
        rev_ts = 0
        note = "ستون‌های id و زمان ورود نگاشت نشده‌اند؛ ترتیب قطعی رویدادها قابل تضمین نیست."

    return {
        "row_id_mapped": bool(row_id_col),
        "entered_at_mapped": bool(entered_col),
        "exited_at_mapped": bool(exited_col),
        "effective_order_by": eff_mode,
        "authoritative_order_verified": verified,
        "id_timestamp_inversions_count": inv_cnt,
        "inversion_rate_pct": inv_pct,
        "exited_before_entered_count": rev_ts,
        "note_fa": note,
    }


def compute_data_quality_report(
    base_ctes: str,
    base_params: list[Any],
    cfg: dict[str, Any],
    *,
    active_process: Optional[str] = None,
    ordering_report: Optional[dict[str, Any]] = None,
    strict_status_contract: bool = False,
    designed_steps: Optional[list[str]] = None,
    col_types: Optional[dict[str, str]] = None,
    jalali_flags: Optional[dict[str, bool]] = None,
) -> dict[str, Any]:
    """Runs all 14 Data Quality checks in SQL pushdown WITHOUT silently deleting any record."""
    ct = col_types if col_types is not None else _detect_col_types(base_ctes, base_params)
    proc_col = cfg.get("process_field")
    step_col = cfg.get("step_field")
    req_col = cfg.get("request_id_field")
    row_id_col = cfg.get("row_id_field")
    entered_col = cfg.get("entered_at_field")
    exited_col = cfg.get("exited_at_field")
    wait_col = cfg.get("wait_field")
    std_col = cfg.get("standard_time_field") or cfg.get("sla_field")
    status_col = cfg.get("status_field")
    assg_col = cfg.get("assignee_field")
    post_col = cfg.get("org_post_field") or cfg.get("assignee_role_field")
    office_col = cfg.get("office_field") or cfg.get("department_field")
    deputy_col = cfg.get("deputy_field")
    jf = jalali_flags if jalali_flags is not None else _detect_jalali_flags(base_ctes, base_params, [entered_col, exited_col], ct)

    step_expr = f"{sql_norm_col(step_col)}" if step_col else "''"
    req_expr = f"TRIM(COALESCE(CAST(\"{req_col}\" AS VARCHAR), ''))" if req_col else "''"
    wait_num = sql_numeric_expr(wait_col, ct.get(wait_col)) if wait_col else "NULL::DOUBLE"
    wait_raw = (f'"{wait_col}" IS NULL' if _is_native_num_type(ct.get(wait_col)) else f"TRIM(COALESCE(CAST(\"{wait_col}\" AS VARCHAR), '')) = ''") if wait_col else "TRUE"
    std_num = sql_numeric_expr(std_col, ct.get(std_col)) if std_col else "NULL::DOUBLE"
    std_raw = (f'"{std_col}" IS NULL' if _is_native_num_type(ct.get(std_col)) else f"TRIM(COALESCE(CAST(\"{std_col}\" AS VARCHAR), '')) = ''") if std_col else "TRUE"
    ent_ts = sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, False)) if entered_col else "NULL::TIMESTAMPTZ"
    ent_raw = (f'"{entered_col}" IS NULL' if _is_native_ts_type(ct.get(entered_col)) else f"TRIM(COALESCE(CAST(\"{entered_col}\" AS VARCHAR), '')) = ''") if entered_col else "TRUE"
    ext_ts = sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, False)) if exited_col else "NULL::TIMESTAMPTZ"
    ext_raw = (f'"{exited_col}" IS NULL' if _is_native_ts_type(ct.get(exited_col)) else f"TRIM(COALESCE(CAST(\"{exited_col}\" AS VARCHAR), '')) = ''") if exited_col else "TRUE"

    status_bucket = sql_status_bucket_expr(
        status_col,
        custom_finished=cfg.get("finished_status_values"),
        custom_in_progress=cfg.get("pending_status_values"),
        strict_contract=strict_status_contract,
    )
    is_canon_status = sql_is_canonical_status_expr(status_col)

    # Compute parsed fields ONCE in _dq_proj to avoid repeating conversions in multiple FILTER clauses
    sql_main = (
        f"WITH {base_ctes}, "
        f"_dq_proj AS ("
        f"  SELECT "
        f"  ({step_expr} = '') AS _m_step, "
        f"  ({req_expr} = '') AS _m_req, "
        f"  ({wait_raw}) AS _m_wait, {wait_num} AS _wv, "
        f"  ({std_raw}) AS _m_std, {std_num} AS _sv, "
        f"  ({ent_raw}) AS _m_ent, {ent_ts} AS _et, "
        f"  ({ext_raw}) AS _m_ext, {ext_ts} AS _xt, "
        f"  {is_canon_status} AS _c_st, {status_bucket} AS _sb, "
        + (f"(TRIM(COALESCE(CAST(\"{assg_col}\" AS VARCHAR), '')) = '') AS _m_assg, " if assg_col else "TRUE AS _m_assg, ")
        + (f"(TRIM(COALESCE(CAST(\"{post_col}\" AS VARCHAR), '')) = '') AS _m_post, " if post_col else "TRUE AS _m_post, ")
        + (f"(TRIM(COALESCE(CAST(\"{office_col}\" AS VARCHAR), '')) = '') AS _m_off, " if office_col else "TRUE AS _m_off, ")
        + (f"(TRIM(COALESCE(CAST(\"{deputy_col}\" AS VARCHAR), '')) = '') AS _m_dep " if deputy_col else "TRUE AS _m_dep ")
        + f"  FROM _proc_base"
        f") "
        f"SELECT COUNT(*) AS total_rows, "
        f"COUNT(*) FILTER (WHERE _m_step) AS missing_step_count, "
        f"COUNT(*) FILTER (WHERE _m_req) AS missing_object_id_count, "
        f"COUNT(*) FILTER (WHERE _m_wait) AS missing_wait_count, "
        f"COUNT(*) FILTER (WHERE NOT _m_wait AND _wv IS NULL) AS non_numeric_wait_count, "
        f"COUNT(*) FILTER (WHERE _wv < 0) AS negative_wait_count, "
        f"COUNT(*) FILTER (WHERE _m_std) AS null_standard_count, "
        f"COUNT(*) FILTER (WHERE NOT _m_std AND _sv IS NULL) AS non_numeric_standard_count, "
        f"COUNT(*) FILTER (WHERE _sv IS NOT NULL AND _sv <= 0) AS zero_or_negative_standard_count, "
        f"COUNT(*) FILTER (WHERE _m_ent) AS missing_entered_at_count, "
        f"COUNT(*) FILTER (WHERE NOT _m_ent AND _et IS NULL) AS unparseable_entered_at_count, "
        f"COUNT(*) FILTER (WHERE _m_ext) AS missing_exited_at_count, "
        f"COUNT(*) FILTER (WHERE NOT _m_ext AND _xt IS NULL) AS unparseable_exited_at_count, "
        f"COUNT(*) FILTER (WHERE _et IS NOT NULL AND _xt IS NOT NULL AND _xt < _et) AS exited_before_entered_count, "
        f"COUNT(*) FILTER (WHERE _et IS NOT NULL AND _xt IS NOT NULL AND _xt >= _et AND _wv IS NOT NULL AND _wv > ((EPOCH(_xt) - EPOCH(_et)) / 3600.0) + 0.05) AS wait_exceeds_span_count, "
        f"COUNT(*) FILTER (WHERE _c_st = 0) AS non_canonical_status_count, "
        f"COUNT(*) FILTER (WHERE _sb = 'unknown') AS unknown_status_count, "
        f"COUNT(*) FILTER (WHERE _m_assg) AS missing_assignee_count, "
        f"COUNT(*) FILTER (WHERE _m_post) AS missing_org_post_count, "
        f"COUNT(*) FILTER (WHERE _m_off) AS missing_office_count, "
        f"COUNT(*) FILTER (WHERE _m_dep) AS missing_deputy_count "
        f"FROM _dq_proj"
    )
    m = warehouse.execute_query(sql_main, base_params, limit=1)["rows"][0]
    total_rows = int(m.get("total_rows") or 0)

    # Check #9b: top unexpected status values
    unexpected_statuses: list[dict[str, Any]] = []
    if status_col:
        st_sql = (
            f"WITH {base_ctes} "
            f"SELECT COALESCE(NULLIF({sql_norm_col(status_col)}, ''), '<خالی>') AS val, COUNT(*) AS cnt "
            f"FROM _proc_base WHERE {is_canon_status} = 0 GROUP BY 1 ORDER BY 2 DESC LIMIT 12"
        )
        for r in warehouse.execute_query(st_sql, base_params, limit=12)["rows"]:
            unexpected_statuses.append({"value": r["val"], "count": int(r["cnt"])})

    # Check #10 & #14: multi-active object_ids & cross-process object_id collisions
    multi_active_cnt = 0
    multi_active_samples: list[str] = []
    cross_proc_collisions = 0
    exact_duplicate_rows = 0
    if req_col:
        obj_k = _partition_cols_sql(proc_col, req_col, active_process)
        ma_sql = (
            f"WITH {base_ctes}, "
            f"_ma AS (SELECT {obj_k} AS ok, COUNT(*) FILTER (WHERE {status_bucket} = 'in_progress') AS ac FROM _proc_base WHERE {req_expr} != '' GROUP BY 1 HAVING ac > 1) "
            f"SELECT COUNT(*) AS cnt, LIST(ok)[:10] AS samples FROM _ma"
        )
        ma_r = warehouse.execute_query(ma_sql, base_params, limit=1)["rows"][0]
        multi_active_cnt = int(ma_r.get("cnt") or 0)
        multi_active_samples = [str(x) for x in (ma_r.get("samples") or [])]

        if proc_col and active_process is None:
            cp_sql = (
                f"WITH {base_ctes} "
                f"SELECT COUNT(*) AS cnt FROM (SELECT {req_expr} AS rk, COUNT(DISTINCT {sql_norm_col(proc_col)}) AS pc FROM _proc_base WHERE {req_expr} != '' GROUP BY 1 HAVING pc > 1)"
            )
            cross_proc_collisions = int(warehouse.execute_query(cp_sql, base_params, limit=1)["rows"][0]["cnt"] or 0)

    # Check #12: Exact duplicate rows (all mapped columns except row_id identical) using fast 64-bit HASH pre-filter + exact group verification
    dup_cols = [c for c in (proc_col, step_col, req_col, entered_col, exited_col, wait_col, std_col, status_col, assg_col) if c]
    if dup_cols:
        hash_args = ", ".join(f'COALESCE(CAST("{c}" AS VARCHAR), \'__NULL__\')' for c in dup_cols)
        grp_expr = ", ".join(f'COALESCE(CAST("{c}" AS VARCHAR), \'__NULL__\')' for c in dup_cols)
        dup_sql = (
            f"WITH {base_ctes}, "
            f"_h AS (SELECT HASH({hash_args}) AS _dh, * FROM _proc_base), "
            f"_cand AS (SELECT _dh FROM _h GROUP BY _dh HAVING COUNT(*) > 1) "
            f"SELECT COALESCE(SUM(cnt - 1), 0) AS dup_extra FROM ("
            f"  SELECT COUNT(*) AS cnt FROM _h WHERE _dh IN (SELECT _dh FROM _cand) GROUP BY {grp_expr} HAVING COUNT(*) > 1"
            f")"
        )
        exact_duplicate_rows = int(warehouse.execute_query(dup_sql, base_params, limit=1)["rows"][0]["dup_extra"] or 0)

    # Check #14b: unmapped / unexpected steps against designed BPMN if provided
    unmapped_steps: list[str] = []
    if designed_steps and step_col:
        ds_set = {norm_py_text(s).lower() for s in designed_steps if str(s).strip()}
        actual_steps_res = warehouse.execute_query(
            f"WITH {base_ctes} SELECT DISTINCT {sql_norm_col(step_col)} AS s FROM _proc_base WHERE {step_expr} != '' LIMIT 500",
            base_params,
            limit=500,
        )
        for r in actual_steps_res["rows"]:
            sv = str(r.get("s") or "")
            if sv and sv.lower() not in ds_set:
                unmapped_steps.append(sv)

    inv_cnt = int((ordering_report or {}).get("id_timestamp_inversions_count") or 0)
    # Build weighted quality score (0..100)
    if total_rows == 0:
        q_score = 0.0
    else:
        critical_issues = (
            int(m.get("missing_step_count") or 0)
            + int(m.get("missing_object_id_count") or 0)
            + int(m.get("negative_wait_count") or 0)
            + int(m.get("non_numeric_wait_count") or 0)
            + int(m.get("exited_before_entered_count") or 0)
        )
        warn_issues = (
            int(m.get("unknown_status_count") or 0)
            + int(m.get("unparseable_entered_at_count") or 0)
            + int(m.get("zero_or_negative_standard_count") or 0)
            + inv_cnt
            + exact_duplicate_rows
        )
        penalty = min(100.0, ((critical_issues * 1.5 + warn_issues * 0.5) / total_rows) * 100.0)
        q_score = round(max(0.0, 100.0 - penalty), 1)

    checks = [
        {"id": "DQ-01", "label_fa": "نام گام خالی/NULL", "count": int(m.get("missing_step_count") or 0), "severity": "error" if int(m.get("missing_step_count") or 0) > 0 else "ok"},
        {"id": "DQ-02", "label_fa": "شناسه درخواست (object_id) خالی/NULL", "count": int(m.get("missing_object_id_count") or 0) if req_col else total_rows, "severity": "error" if (not req_col or int(m.get("missing_object_id_count") or 0) > 0) else "ok"},
        {"id": "DQ-03", "label_fa": "زمان انتظار واقعی نامعتبر/خالی/منفی", "count": int(m.get("missing_wait_count") or 0) + int(m.get("non_numeric_wait_count") or 0) + int(m.get("negative_wait_count") or 0) if wait_col else total_rows, "severity": "warning" if (not wait_col or int(m.get("negative_wait_count") or 0) + int(m.get("non_numeric_wait_count") or 0) > 0) else "ok"},
        {"id": "DQ-04", "label_fa": "زمان استاندارد NULL، صفر، منفی یا غیرعددی", "count": int(m.get("null_standard_count") or 0) + int(m.get("non_numeric_standard_count") or 0) + int(m.get("zero_or_negative_standard_count") or 0) if std_col else total_rows, "severity": "warning" if (std_col and (int(m.get("zero_or_negative_standard_count") or 0) + int(m.get("non_numeric_standard_count") or 0) > 0)) else "info"},
        {"id": "DQ-05", "label_fa": "زمان ورود خالی یا غیرقابل پارس", "count": int(m.get("missing_entered_at_count") or 0) + int(m.get("unparseable_entered_at_count") or 0) if entered_col else total_rows, "severity": "warning" if (entered_col and int(m.get("unparseable_entered_at_count") or 0) > 0) else "ok"},
        {"id": "DQ-06", "label_fa": "زمان خروج خالی یا غیرقابل پارس", "count": int(m.get("missing_exited_at_count") or 0) + int(m.get("unparseable_exited_at_count") or 0) if exited_col else total_rows, "severity": "info"},
        {"id": "DQ-07", "label_fa": "زمان خروج پیش از زمان ورود", "count": int(m.get("exited_before_entered_count") or 0), "severity": "error" if int(m.get("exited_before_entered_count") or 0) > 0 else "ok"},
        {"id": "DQ-08", "label_fa": "اختلاف انتظار واقعی ثبت‌شده با بازه تقویمی ورود تا خروج", "count": int(m.get("wait_exceeds_span_count") or 0), "severity": "info"},
        {"id": "DQ-09", "label_fa": "وضعیت خارج از مقادیر کانونیک (خاتمه یافته / درگردش)", "count": int(m.get("non_canonical_status_count") or 0), "severity": "warning" if int(m.get("unknown_status_count") or 0) > 0 else ("info" if int(m.get("non_canonical_status_count") or 0) > 0 else "ok")},
        {"id": "DQ-10", "label_fa": "پرونده‌های دارای بیش از یک رویداد هم‌زمان «درگردش»", "count": multi_active_cnt, "severity": "warning" if multi_active_cnt > 0 else "ok"},
        {"id": "DQ-11", "label_fa": "وارونگی ترتیب صعودی id با زمان ورود", "count": inv_cnt, "severity": "warning" if inv_cnt > 0 else "ok"},
        {"id": "DQ-12", "label_fa": "ردیف‌های تکراری دقیق (متمایز از تکرار گام معتبر)", "count": exact_duplicate_rows, "severity": "warning" if exact_duplicate_rows > 0 else "ok"},
        {"id": "DQ-13", "label_fa": "نقص اطلاعات سازمانی (فرد/پست/دفتر/معاونت)", "count": int(m.get("missing_assignee_count") or 0) + int(m.get("missing_org_post_count") or 0), "severity": "info"},
        {"id": "DQ-14", "label_fa": "گام‌های نگاشت‌نشده BPMN یا برخورد object_id بین فرایندها", "count": len(unmapped_steps) + cross_proc_collisions, "severity": "warning" if (len(unmapped_steps) + cross_proc_collisions > 0) else "ok"},
    ]

    return {
        "total_rows": total_rows,
        "quality_score": q_score,
        "never_silently_dropped": True,
        "missing_step_count": int(m.get("missing_step_count") or 0),
        "missing_object_id_count": int(m.get("missing_object_id_count") or 0) if req_col else total_rows,
        "missing_wait_count": int(m.get("missing_wait_count") or 0) if wait_col else total_rows,
        "non_numeric_wait_count": int(m.get("non_numeric_wait_count") or 0),
        "negative_wait_count": int(m.get("negative_wait_count") or 0),
        "null_standard_count": int(m.get("null_standard_count") or 0) if std_col else total_rows,
        "non_numeric_standard_count": int(m.get("non_numeric_standard_count") or 0),
        "zero_or_negative_standard_count": int(m.get("zero_or_negative_standard_count") or 0),
        "missing_entered_at_count": int(m.get("missing_entered_at_count") or 0) if entered_col else total_rows,
        "unparseable_entered_at_count": int(m.get("unparseable_entered_at_count") or 0),
        "missing_exited_at_count": int(m.get("missing_exited_at_count") or 0) if exited_col else total_rows,
        "unparseable_exited_at_count": int(m.get("unparseable_exited_at_count") or 0),
        "exited_before_entered_count": int(m.get("exited_before_entered_count") or 0),
        "wait_exceeds_calendar_span_count": int(m.get("wait_exceeds_span_count") or 0),
        "non_canonical_status_count": int(m.get("non_canonical_status_count") or 0),
        "unknown_status_count": int(m.get("unknown_status_count") or 0),
        "unexpected_status_values": unexpected_statuses,
        "multi_active_object_ids_count": multi_active_cnt,
        "multi_active_object_id_samples": multi_active_samples,
        "id_timestamp_inversions_count": inv_cnt,
        "exact_duplicate_rows_count": exact_duplicate_rows,
        "missing_org_fields": {
            "assignee_name": int(m.get("missing_assignee_count") or 0),
            "org_post": int(m.get("missing_org_post_count") or 0),
            "office_name": int(m.get("missing_office_count") or 0),
            "deputy_name": int(m.get("missing_deputy_count") or 0),
        },
        "cross_process_object_id_collisions": cross_proc_collisions,
        "unmapped_steps_against_bpmn": unmapped_steps,
        "checks": checks,
    }


def _r(val: Optional[float], digits: int = 2) -> Optional[float]:
    if val is None:
        return None
    return round(float(val), digits)


def compute_event_object_trace_analytics(
    base_ctes: str,
    base_params: list[Any],
    cfg: dict[str, Any],
    *,
    active_process: Optional[str] = None,
    eff_ctx: Optional[DataSecurityContext] = None,
    wait_unit: str = "hours",
    standard_unit: str = "hours",
    display_unit: str = "hours",
    strict_status_contract: bool = False,
    designed_steps: Optional[list[str]] = None,
    designed_edges: Optional[set[tuple[str, str]]] = None,
    designed_rank: Optional[dict[str, int]] = None,
    step_limit: int = 120,
    cols_meta: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Full SQL pushdown computing Event-based & Object-based KPIs, Status, Transitions, Rework/FPY, Conditional Paths & Org/Peer Analytics."""
    ct = _detect_col_types(base_ctes, base_params, cols_meta)
    proc_col = cfg.get("process_field")
    step_col = cfg.get("step_field")
    req_col = cfg.get("request_id_field")
    row_id_col = cfg.get("row_id_field")
    entered_col = cfg.get("entered_at_field")
    exited_col = cfg.get("exited_at_field")
    wait_col = cfg.get("wait_field")
    std_col = cfg.get("standard_time_field") or cfg.get("sla_field")
    status_col = cfg.get("status_field")
    assg_col = cfg.get("assignee_field")
    post_col = cfg.get("org_post_field") or cfg.get("assignee_role_field")
    office_col = cfg.get("office_field") or cfg.get("department_field")
    deputy_col = cfg.get("deputy_field")

    denied = eff_ctx.hidden_columns if eff_ctx else set()
    if assg_col and assg_col in denied:
        assg_col = None
    if post_col and post_col in denied:
        post_col = None
    if office_col and office_col in denied:
        office_col = None
    if deputy_col and deputy_col in denied:
        deputy_col = None

    jf = _detect_jalali_flags(base_ctes, base_params, [entered_col, exited_col], ct)
    ordering_report = validate_event_ordering(base_ctes, base_params, cfg, active_process=active_process, col_types=ct, jalali_flags=jf)
    dq_report = compute_data_quality_report(
        base_ctes,
        base_params,
        cfg,
        active_process=active_process,
        ordering_report=ordering_report,
        strict_status_contract=strict_status_contract,
        designed_steps=designed_steps,
        col_types=ct,
        jalali_flags=jf,
    )

    if not step_col:
        return {
            "ordering_report": ordering_report,
            "data_quality": dq_report,
            "step_metrics": [],
            "overall_metrics": {},
            "transitions": [],
            "rework_intelligence": {},
            "conditional_paths": {"variants": [], "branch_comparisons": []},
            "organizational_analytics": {"assignees": [], "org_posts": [], "offices": [], "deputies": [], "semantic_disclaimer": SEMANTIC_ORG_DISCLAIMER_FA},
        }

    w_mult = unit_multiplier(wait_unit, display_unit)
    s_mult = unit_multiplier(standard_unit, display_unit)
    step_norm = sql_norm_col(step_col)
    obj_key = _partition_cols_sql(proc_col, req_col, active_process)
    status_bucket = sql_status_bucket_expr(
        status_col,
        custom_finished=cfg.get("finished_status_values"),
        custom_in_progress=cfg.get("pending_status_values"),
        strict_contract=strict_status_contract,
    )
    ord_sql = _order_by_sql(
        row_id_col,
        entered_col,
        exited_col,
        mode=ordering_report["effective_order_by"],
        col_types=ct,
        jalali_flags=jf,
        status_bucket_expr=status_bucket,
    )

    wait_num = (
        f"(CASE WHEN ({sql_numeric_expr(wait_col, ct.get(wait_col))}) >= 0 THEN ({sql_numeric_expr(wait_col, ct.get(wait_col))}) * {w_mult} ELSE NULL END)"
        if wait_col
        else "NULL::DOUBLE"
    )
    std_num = (
        f"(CASE WHEN ({sql_numeric_expr(std_col, ct.get(std_col))}) > 0 THEN ({sql_numeric_expr(std_col, ct.get(std_col))}) * {s_mult} ELSE NULL END)"
        if std_col
        else "NULL::DOUBLE"
    )
    ent_ts = sql_timestamp_expr(entered_col, ct.get(entered_col), check_jalali=jf.get(entered_col, False)) if entered_col else "NULL::TIMESTAMPTZ"
    ext_ts = sql_timestamp_expr(exited_col, ct.get(exited_col), check_jalali=jf.get(exited_col, False)) if exited_col else "NULL::TIMESTAMPTZ"
    id_num_expr = (
        (f'CAST("{row_id_col}" AS DOUBLE)' if _is_native_num_type(ct.get(row_id_col)) else sql_numeric_expr(row_id_col, ct.get(row_id_col)))
        if row_id_col
        else "NULL::DOUBLE"
    )
    id_str_expr = (
        f'NULLIF(TRIM(CAST("{row_id_col}" AS VARCHAR)), \'\')'
        if row_id_col
        else "NULL::VARCHAR"
    )
    has_ext_expr = (
        (f'("{exited_col}" IS NOT NULL)' if _is_native_ts_type(ct.get(exited_col)) else f'(NULLIF(TRIM(CAST("{exited_col}" AS VARCHAR)), \'\') IS NOT NULL)')
        if exited_col
        else "FALSE"
    )

    # Fast base event projection (avoid running window functions when not needed!)
    need_ord_ts = ordering_report["effective_order_by"] != "id"
    ev_base_cte = (
        f"_ev_base AS ("
        f"  SELECT "
        f"  {step_norm} AS step_k, "
        f"  {obj_key} AS obj_k, "
        f"  {id_num_expr} AS id_num, "
        f"  {id_str_expr} AS id_str, "
        f"  {has_ext_expr} AS has_ext, "
        f"  {wait_num} AS wait_v, "
        f"  {std_num} AS std_v, "
        f"  {status_bucket} AS st_b, "
        + (f"  {ent_ts} AS ent_ts, " if need_ord_ts else "")
        + (f"  {ext_ts} AS ext_ts, " if need_ord_ts else "")
        + (f'CAST("{assg_col}" AS VARCHAR) AS assg_v, ' if assg_col else "'' AS assg_v, ")
        + (f'CAST("{post_col}" AS VARCHAR) AS post_v, ' if post_col else "'' AS post_v, ")
        + (f'CAST("{office_col}" AS VARCHAR) AS off_v, ' if office_col else "'' AS off_v, ")
        + (f'CAST("{deputy_col}" AS VARCHAR) AS dep_v ' if deputy_col else "'' AS dep_v ")
        + (f", ROW_NUMBER() OVER (PARTITION BY {obj_key} ORDER BY {ord_sql}) AS seq_no" if req_col else ", 1 AS seq_no")
        + (f", ROW_NUMBER() OVER (PARTITION BY {obj_key}, {step_norm} ORDER BY {ord_sql}) AS visit_no" if req_col else ", 1 AS visit_no")
        + f"  FROM _proc_base WHERE {step_norm} != ''"
        + ")"
    )
    ev_base_ts_cte = (
        ev_base_cte
        if need_ord_ts
        else (
            f"_ev_base AS ("
            f"  SELECT "
            f"  {step_norm} AS step_k, "
            f"  {obj_key} AS obj_k, "
            f"  {id_num_expr} AS id_num, "
            f"  {id_str_expr} AS id_str, "
            f"  {has_ext_expr} AS has_ext, "
            f"  {wait_num} AS wait_v, "
            f"  {std_num} AS std_v, "
            f"  {status_bucket} AS st_b, "
            f"  {ent_ts} AS ent_ts, "
            f"  {ext_ts} AS ext_ts"
            + (f", ROW_NUMBER() OVER (PARTITION BY {obj_key} ORDER BY {ord_sql}) AS seq_no" if req_col else ", 1 AS seq_no")
            + (f", ROW_NUMBER() OVER (PARTITION BY {obj_key}, {step_norm} ORDER BY {ord_sql}) AS visit_no" if req_col else ", 1 AS visit_no")
            + f"  FROM _proc_base WHERE {step_norm} != ''"
            + ")"
        )
    )
    ev_simple_cte = (
        f"_ev_simple AS ("
        f"  SELECT "
        f"  {step_norm} AS step_k, "
        f"  {obj_key} AS obj_k, "
        f"  {wait_num} AS wait_v, "
        f"  {std_num} AS std_v, "
        f"  {status_bucket} AS st_b, "
        + (f'CAST("{assg_col}" AS VARCHAR) AS assg_v, ' if assg_col else "'' AS assg_v, ")
        + (f'CAST("{post_col}" AS VARCHAR) AS post_v, ' if post_col else "'' AS post_v, ")
        + (f'CAST("{office_col}" AS VARCHAR) AS off_v, ' if office_col else "'' AS off_v, ")
        + (f'CAST("{deputy_col}" AS VARCHAR) AS dep_v ' if deputy_col else "'' AS dep_v ")
        + f"  FROM _proc_base WHERE {step_norm} != ''"
        + ")"
    )
    ev_epi_cte = (
        f"_ev_simple AS ("
        f"  SELECT {step_norm} AS step_k, {wait_num} AS wait_v, {ent_ts} AS ent_ts "
        f"  FROM _proc_base WHERE {step_norm} != ''"
        f")"
    )

    # 1) Event-based per-step KPIs (zero window functions needed!)
    q_ev_step = (
        f"WITH {base_ctes}, {ev_simple_cte} "
        f"SELECT step_k, "
        f"COUNT(*) AS event_count, "
        f"COUNT(DISTINCT obj_k) AS distinct_objects, "
        f"COUNT(*) FILTER (WHERE st_b = 'finished') AS finished_events_count, "
        f"COUNT(*) FILTER (WHERE st_b = 'in_progress') AS in_progress_events_count, "
        f"COUNT(*) FILTER (WHERE st_b = 'unknown') AS unknown_status_events_count, "
        f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL) AS valid_wait_count, "
        f"AVG(wait_v) AS ev_avg_wait, "
        f"MEDIAN(wait_v) AS ev_median_wait, "
        f"QUANTILE_CONT(wait_v, 0.90) AS ev_p90_wait, "
        f"QUANTILE_CONT(wait_v, 0.95) AS ev_p95_wait, "
        f"MAX(wait_v) AS ev_max_wait, "
        f"MIN(wait_v) AS ev_min_wait, "
        f"SUM(wait_v) AS ev_sum_wait, "
        f"AVG(std_v) AS standard_avg, "
        f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS std_eval_count, "
        f"AVG(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL THEN wait_v - std_v END) AS ev_dev_avg, "
        f"AVG(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL THEN ((wait_v - std_v) / std_v) * 100.0 END) AS ev_dev_pct, "
        f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS ev_breach_count, "
        f"COUNT(DISTINCT assg_v) FILTER (WHERE TRIM(assg_v) != '') AS assignee_count "
        f"FROM _ev_simple GROUP BY step_k ORDER BY event_count DESC LIMIT {step_limit}"
    )
    ev_step_rows = warehouse.execute_query(q_ev_step, base_params, limit=step_limit)["rows"]

    # 2) Object-based per-step KPIs (aggregate within object_id + step first!)
    obj_step_map: dict[str, dict[str, Any]] = {}
    if req_col:
        q_obj_step = (
            f"WITH {base_ctes}, {ev_base_cte}, "
            f"_os AS ("
            f"  SELECT step_k, obj_k, "
            f"  COUNT(*) AS visits, "
            f"  SUM(wait_v) AS obj_wait_sum, "
            f"  AVG(std_v) AS obj_std_avg, "
            f"  ARG_MAX(st_b, seq_no) AS latest_st, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v THEN 1 ELSE 0 END) AS any_breach, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL THEN 1 ELSE 0 END) AS has_std, "
            f"  SUM(CASE WHEN visit_no > 1 THEN COALESCE(wait_v, 0.0) ELSE 0.0 END) AS extra_rework_wait "
            f"  FROM _ev_base GROUP BY step_k, obj_k"
            f") "
            f"SELECT step_k, "
            f"COUNT(*) AS object_count, "
            f"AVG(obj_wait_sum) AS obj_avg_wait, "
            f"MEDIAN(obj_wait_sum) AS obj_median_wait, "
            f"QUANTILE_CONT(obj_wait_sum, 0.90) AS obj_p90_wait, "
            f"QUANTILE_CONT(obj_wait_sum, 0.95) AS obj_p95_wait, "
            f"MAX(obj_wait_sum) AS obj_max_wait, "
            f"SUM(obj_wait_sum) AS obj_sum_wait, "
            f"AVG(obj_std_avg) AS obj_std_avg, "
            f"AVG(CASE WHEN obj_wait_sum IS NOT NULL AND obj_std_avg IS NOT NULL THEN obj_wait_sum - obj_std_avg END) AS obj_dev_avg, "
            f"COUNT(*) FILTER (WHERE has_std = 1) AS obj_std_eval_count, "
            f"COUNT(*) FILTER (WHERE any_breach = 1) AS obj_any_breach_count, "
            f"COUNT(*) FILTER (WHERE obj_wait_sum IS NOT NULL AND obj_std_avg IS NOT NULL AND obj_wait_sum > obj_std_avg) AS obj_sum_breach_count, "
            f"COUNT(*) FILTER (WHERE latest_st = 'finished') AS obj_finished_count, "
            f"COUNT(*) FILTER (WHERE latest_st = 'in_progress') AS obj_in_progress_count, "
            f"COUNT(*) FILTER (WHERE latest_st = 'unknown') AS obj_unknown_count, "
            f"COUNT(*) FILTER (WHERE visits > 1) AS revisit_objects_count, "
            f"SUM(CASE WHEN visits > 1 THEN visits - 1 ELSE 0 END) AS revisit_events_count, "
            f"SUM(extra_rework_wait) AS extra_rework_wait "
            f"FROM _os GROUP BY step_k"
        )
        for r in warehouse.execute_query(q_obj_step, base_params, limit=step_limit * 2)["rows"]:
            obj_step_map[str(r["step_k"])] = r

    # 3) Transitions (preserving self-loops!), Backtracks, Overall Object Lifecycle, FPY, Conditional Paths
    transitions: list[dict[str, Any]] = []
    overall_obj_row: dict[str, Any] = {}
    path_variants: list[dict[str, Any]] = []
    branch_comparisons: list[dict[str, Any]] = []
    rework_loops: list[dict[str, Any]] = []
    if req_col:
        trace_cte = (
            f"_with_first AS ("
            f"  SELECT *, MIN(seq_no) OVER (PARTITION BY obj_k, step_k) AS first_seen_seq "
            f"  FROM _ev_base"
            f"), "
            f"_lagged AS ("
            f"  SELECT *, "
            f"  LAG(step_k) OVER (PARTITION BY obj_k ORDER BY seq_no) AS prev_step, "
            f"  LAG(first_seen_seq) OVER (PARTITION BY obj_k ORDER BY seq_no) AS prev_first_seen_seq "
            f"  FROM _with_first"
            f")"
        )
        # 3a) Transitions (includes self-loops prev_step = step_k!)
        q_trans = (
            f"WITH {base_ctes}, {ev_base_cte}, {trace_cte} "
            f"SELECT prev_step AS from_step, step_k AS to_step, "
            f"COUNT(*) AS transition_count, "
            f"COUNT(DISTINCT obj_k) AS distinct_objects, "
            f"COUNT(*) FILTER (WHERE prev_step = step_k) AS self_loop_count, "
            f"COUNT(*) FILTER (WHERE prev_step != step_k AND first_seen_seq < prev_first_seen_seq) AS trace_backward_count, "
            f"COUNT(*) FILTER (WHERE visit_no > 1) AS revisit_transition_count, "
            f"AVG(wait_v) AS avg_target_wait, "
            f"SUM(wait_v) AS sum_target_wait "
            f"FROM _lagged WHERE prev_step IS NOT NULL "
            f"GROUP BY prev_step, step_k "
            f"ORDER BY transition_count DESC LIMIT 300"
        )
        t_rows = warehouse.execute_query(q_trans, base_params, limit=300)["rows"]
        tot_trans_cnt = sum(int(tr.get("transition_count") or 0) for tr in t_rows) or 1
        out_branch_cnts: dict[str, int] = {}
        for tr in t_rows:
            fs = str(tr["from_step"])
            out_branch_cnts[fs] = out_branch_cnts.get(fs, 0) + 1
        for tr in t_rows:
            fs = str(tr["from_step"])
            ts = str(tr["to_step"])
            cnt_val = int(tr.get("transition_count") or 0)
            is_self = fs == ts
            model_backward = False
            if designed_rank and fs in designed_rank and ts in designed_rank:
                model_backward = designed_rank[ts] < designed_rank[fs]
            is_designed = (fs, ts) in designed_edges if designed_edges else None
            is_backward = bool((model_backward or int(tr.get("trace_backward_count") or 0) > 0) and not is_self)
            rev_cnt = int(tr.get("revisit_transition_count") or 0)
            if is_self:
                t_type = "self_loop"
            elif is_backward:
                t_type = "backward"
            elif rev_cnt > 0:
                t_type = "revisit"
            elif out_branch_cnts.get(fs, 0) >= 2:
                t_type = "conditional"
            else:
                t_type = "normal"
            transitions.append(
                {
                    "from_step": fs,
                    "to_step": ts,
                    "count": cnt_val,
                    "distinct_objects": int(tr.get("distinct_objects") or 0),
                    "share_pct": round((cnt_val / tot_trans_cnt) * 100.0, 2),
                    "transition_type": t_type,
                    "is_self_loop": is_self,
                    "is_backward": is_backward,
                    "backward_count": int(tr.get("trace_backward_count") or 0),
                    "revisit_count": rev_cnt,
                    "is_designed_edge": is_designed,
                    "avg_wait_hours": _r(tr.get("avg_target_wait"), 2),
                    "avg_wait_raw": tr.get("avg_target_wait"),
                    "sum_wait_hours": _r(tr.get("sum_target_wait"), 2),
                }
            )
            if is_self or is_backward or int(tr.get("revisit_transition_count") or 0) > 0:
                rework_loops.append(
                    {
                        "from_step": fs,
                        "to_step": ts,
                        "kind": "self_loop" if is_self else ("backward_step" if is_backward else "revisit"),
                        "label_fa": "تکرار مستقیم گام" if is_self else ("برگشت به گام قبلی" if is_backward else "مراجعه مجدد"),
                        "count": int(tr.get("transition_count") or 0),
                        "distinct_objects": int(tr.get("distinct_objects") or 0),
                        "avg_wait_hours": _r(tr.get("avg_target_wait"), 2),
                        "extra_wait_sum": _r(tr.get("sum_target_wait"), 2),
                        "cause_recorded": False,
                        "cause_note_fa": "علت برگشت در داده‌های رویداد ثبت نشده است.",
                    }
                )

        # 3b) Per-object lifecycle summary (NO STRING_AGG here!) -> Overall Object KPIs + FPY
        terminal_steps = [norm_py_text(s) for s in (cfg.get("terminal_steps") or []) if norm_py_text(s)]
        completion_confirmed = bool(cfg.get("completion_rule_confirmed") or terminal_steps)
        extra_obj_params: list[Any] = []
        if terminal_steps:
            t_ph = ", ".join(["?"] * len(terminal_steps))
            term_cond_sql = f" AND last_valid_step IN ({t_ph})"
            extra_obj_params.extend(terminal_steps)
        else:
            term_cond_sql = ""

        obj_sum_fast_cte = (
            f"_obj_lv AS ("
            f"  SELECT *, "
            f"  MAX(CASE WHEN st_b IN ('finished', 'in_progress') THEN seq_no ELSE 0 END) OVER (PARTITION BY obj_k) AS max_valid_seq "
            f"  FROM _lagged"
            f"), "
            f"_obj_sum AS ("
            f"  SELECT obj_k, "
            f"  COUNT(*) AS ev_cnt, "
            f"  SUM(wait_v) AS total_wait, "
            f"  ARG_MAX(st_b, seq_no) AS latest_st, "
            f"  ARG_MAX(id_num, seq_no) AS latest_id_num, "
            f"  ARG_MAX(id_str, seq_no) AS latest_id_str, "
            f"  ARG_MAX(step_k, seq_no) AS latest_step, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN st_b ELSE NULL END) AS last_valid_st, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_num ELSE NULL END) AS last_valid_id_num, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_str ELSE NULL END) AS last_valid_id_str, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN ent_ts ELSE NULL END) AS last_valid_ent_ts, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN step_k ELSE NULL END) AS last_valid_step, "
            f"  COUNT(*) FILTER (WHERE st_b IN ('finished', 'in_progress')) AS valid_cnt, "
            f"  COUNT(*) FILTER (WHERE st_b = 'in_progress') AS active_cnt, "
            f"  COUNT(*) FILTER (WHERE st_b = 'unknown') AS unk_cnt, "
            f"  COUNT(*) FILTER (WHERE visit_no > 1) AS revisit_cnt, "
            f"  COUNT(*) FILTER (WHERE prev_step = step_k) AS self_loop_cnt, "
            f"  COUNT(*) FILTER (WHERE prev_step IS NOT NULL AND prev_step != step_k AND first_seen_seq < prev_first_seen_seq) AS backtrack_cnt, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v THEN 1 ELSE 0 END) AS any_breach, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL THEN 1 ELSE 0 END) AS has_std, "
            f"  MIN(ent_ts) AS first_ts, "
            f"  MAX(COALESCE(ext_ts, ent_ts)) AS last_ts "
            f"  FROM _obj_lv GROUP BY obj_k"
            f"), "
            f"_obj_par AS ("
            f"  SELECT s.obj_k, "
            f"  MAX(CASE WHEN e.st_b = 'in_progress' AND ("
            f"    (e.id_num IS NOT DISTINCT FROM s.last_valid_id_num AND e.id_str IS NOT DISTINCT FROM s.last_valid_id_str) "
            f"    OR (NOT e.has_ext AND s.last_valid_ent_ts IS NOT NULL AND e.ent_ts IS NOT NULL AND e.ent_ts >= s.last_valid_ent_ts)"
            f"  ) THEN 1 ELSE 0 END) AS has_parallel_open "
            f"  FROM _obj_sum s INNER JOIN _lagged e ON s.obj_k = e.obj_k GROUP BY s.obj_k"
            f"), "
            f"_obj_cls AS ("
            f"  SELECT s.*, COALESCE(p.has_parallel_open, 0) AS has_parallel_open, "
            f"  CASE "
            f"    WHEN s.valid_cnt = 0 THEN 'unknown' "
            f"    WHEN (s.latest_st = 'unknown' AND (s.latest_id_num IS DISTINCT FROM s.last_valid_id_num OR s.latest_id_str IS DISTINCT FROM s.last_valid_id_str)) AND s.last_valid_st = 'in_progress' THEN 'in_progress' "
            f"    WHEN (s.latest_st = 'unknown' AND (s.latest_id_num IS DISTINCT FROM s.last_valid_id_num OR s.latest_id_str IS DISTINCT FROM s.last_valid_id_str)) THEN 'unknown' "
            f"    WHEN s.last_valid_st = 'in_progress' THEN 'in_progress' "
            f"    WHEN s.last_valid_st = 'finished' AND COALESCE(p.has_parallel_open, 0) = 1 THEN 'in_progress' "
            f"    WHEN s.last_valid_st = 'finished'{term_cond_sql} THEN 'finished' "
            f"    ELSE 'unknown' "
            f"  END AS overall_st, "
            f"  CASE WHEN s.active_cnt > 1 THEN 1 ELSE 0 END AS is_multi_active, "
            f"  CASE WHEN s.first_ts IS NOT NULL AND s.last_ts IS NOT NULL AND s.last_ts >= s.first_ts THEN (EPOCH(s.last_ts) - EPOCH(s.first_ts)) / 3600.0 ELSE NULL END AS cal_cycle "
            f"  FROM _obj_sum s LEFT JOIN _obj_par p ON s.obj_k = p.obj_k"
            f")"
        )
        q_overall_obj = (
            f"WITH {base_ctes}, {ev_base_ts_cte}, {trace_cte}, {obj_sum_fast_cte} "
            f"SELECT COUNT(*) AS object_count, "
            f"COUNT(*) FILTER (WHERE overall_st = 'finished') AS finished_objects, "
            f"COUNT(*) FILTER (WHERE overall_st = 'in_progress') AS in_progress_objects, "
            f"COUNT(*) FILTER (WHERE overall_st = 'unknown') AS unknown_objects, "
            f"COUNT(*) FILTER (WHERE is_multi_active = 1) AS multi_active_objects, "
            f"AVG(total_wait) AS obj_avg_wait, "
            f"MEDIAN(total_wait) AS obj_median_wait, "
            f"QUANTILE_CONT(total_wait, 0.90) AS obj_p90_wait, "
            f"QUANTILE_CONT(total_wait, 0.95) AS obj_p95_wait, "
            f"MAX(total_wait) AS obj_max_wait, "
            f"SUM(total_wait) AS obj_sum_wait, "
            f"AVG(cal_cycle) AS avg_calendar_cycle_hours, "
            f"MEDIAN(cal_cycle) AS median_calendar_cycle_hours, "
            f"COUNT(*) FILTER (WHERE has_std = 1) AS std_eval_objects, "
            f"COUNT(*) FILTER (WHERE any_breach = 1) AS breach_objects, "
            f"COUNT(*) FILTER (WHERE revisit_cnt > 0 OR self_loop_cnt > 0 OR backtrack_cnt > 0) AS rework_objects, "
            f"COUNT(*) FILTER (WHERE overall_st = 'finished' AND is_multi_active = 0) AS fpy_denominator, "
            f"COUNT(*) FILTER (WHERE overall_st = 'finished' AND is_multi_active = 0 AND revisit_cnt = 0 AND self_loop_cnt = 0 AND backtrack_cnt = 0) AS fpy_numerator "
            f"FROM _obj_cls"
        )
        overall_obj_row = warehouse.execute_query(q_overall_obj, base_params + extra_obj_params, limit=1)["rows"][0]

        # Path variants (canonical case status + STRING_AGG once)
        q_variants = (
            f"WITH {base_ctes}, {ev_base_ts_cte}, {trace_cte}, "
            f"_obj_lv_v AS ("
            f"  SELECT *, "
            f"  MAX(CASE WHEN st_b IN ('finished', 'in_progress') THEN seq_no ELSE 0 END) OVER (PARTITION BY obj_k) AS max_valid_seq "
            f"  FROM _lagged"
            f"), "
            f"_obj_var_base AS ("
            f"  SELECT obj_k, "
            f"  SUM(wait_v) AS total_wait, "
            f"  ARG_MAX(st_b, seq_no) AS latest_st, "
            f"  ARG_MAX(id_num, seq_no) AS latest_id_num, "
            f"  ARG_MAX(id_str, seq_no) AS latest_id_str, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN st_b ELSE NULL END) AS last_valid_st, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_num ELSE NULL END) AS last_valid_id_num, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN id_str ELSE NULL END) AS last_valid_id_str, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN ent_ts ELSE NULL END) AS last_valid_ent_ts, "
            f"  MAX(CASE WHEN seq_no = max_valid_seq THEN step_k ELSE NULL END) AS last_valid_step, "
            f"  COUNT(*) FILTER (WHERE st_b IN ('finished', 'in_progress')) AS valid_cnt, "
            f"  COUNT(*) FILTER (WHERE visit_no > 1) AS revisit_cnt, "
            f"  COUNT(*) FILTER (WHERE prev_step = step_k) AS self_loop_cnt, "
            f"  COUNT(*) FILTER (WHERE prev_step IS NOT NULL AND prev_step != step_k AND first_seen_seq < prev_first_seen_seq) AS backtrack_cnt, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v THEN 1 ELSE 0 END) AS any_breach, "
            f"  MAX(CASE WHEN wait_v IS NOT NULL AND std_v IS NOT NULL THEN 1 ELSE 0 END) AS has_std, "
            f"  STRING_AGG(step_k, ' -> ' ORDER BY seq_no) AS path_sig "
            f"  FROM _obj_lv_v GROUP BY obj_k"
            f"), "
            f"_obj_var_par AS ("
            f"  SELECT s.obj_k, "
            f"  MAX(CASE WHEN e.st_b = 'in_progress' AND ("
            f"    (e.id_num IS NOT DISTINCT FROM s.last_valid_id_num AND e.id_str IS NOT DISTINCT FROM s.last_valid_id_str) "
            f"    OR (NOT e.has_ext AND s.last_valid_ent_ts IS NOT NULL AND e.ent_ts IS NOT NULL AND e.ent_ts >= s.last_valid_ent_ts)"
            f"  ) THEN 1 ELSE 0 END) AS has_parallel_open "
            f"  FROM _obj_var_base s INNER JOIN _lagged e ON s.obj_k = e.obj_k GROUP BY s.obj_k"
            f"), "
            f"_obj_var AS ("
            f"  SELECT b.*, "
            f"  CASE "
            f"    WHEN b.valid_cnt = 0 THEN 'unknown' "
            f"    WHEN (b.latest_st = 'unknown' AND (b.latest_id_num IS DISTINCT FROM b.last_valid_id_num OR b.latest_id_str IS DISTINCT FROM b.last_valid_id_str)) AND b.last_valid_st = 'in_progress' THEN 'in_progress' "
            f"    WHEN (b.latest_st = 'unknown' AND (b.latest_id_num IS DISTINCT FROM b.last_valid_id_num OR b.latest_id_str IS DISTINCT FROM b.last_valid_id_str)) THEN 'unknown' "
            f"    WHEN b.last_valid_st = 'in_progress' THEN 'in_progress' "
            f"    WHEN b.last_valid_st = 'finished' AND COALESCE(p.has_parallel_open, 0) = 1 THEN 'in_progress' "
            f"    WHEN b.last_valid_st = 'finished'{term_cond_sql} THEN 'finished' "
            f"    ELSE 'unknown' "
            f"  END AS overall_st "
            f"  FROM _obj_var_base b LEFT JOIN _obj_var_par p ON b.obj_k = p.obj_k"
            f") "
            f"SELECT path_sig, COUNT(*) AS obj_cnt, "
            f"AVG(total_wait) AS avg_wait, MEDIAN(total_wait) AS median_wait, QUANTILE_CONT(total_wait, 0.90) AS p90_wait, "
            f"COUNT(*) FILTER (WHERE overall_st = 'finished') AS fin_cnt, "
            f"COUNT(*) FILTER (WHERE revisit_cnt > 0 OR self_loop_cnt > 0 OR backtrack_cnt > 0) AS rework_cnt, "
            f"COUNT(*) FILTER (WHERE any_breach = 1) AS breach_cnt, "
            f"COUNT(*) FILTER (WHERE has_std = 1) AS std_cnt "
            f"FROM _obj_var GROUP BY path_sig ORDER BY obj_cnt DESC LIMIT 20"
        )
        tot_objs = max(1, int(overall_obj_row.get("object_count") or 0))
        for vr in warehouse.execute_query(q_variants, base_params + extra_obj_params, limit=20)["rows"]:
            oc = int(vr.get("obj_cnt") or 0)
            sc = int(vr.get("std_cnt") or 0)
            path_variants.append(
                {
                    "path": str(vr["path_sig"]),
                    "steps": [s.strip() for s in str(vr["path_sig"]).split(" -> ") if s.strip()],
                    "object_count": oc,
                    "share_pct": round((oc / tot_objs) * 100.0, 2),
                    "avg_wait": _r(vr.get("avg_wait"), 2),
                    "avg_wait_raw": vr.get("avg_wait"),
                    "median_wait": _r(vr.get("median_wait"), 2),
                    "p90_wait": _r(vr.get("p90_wait"), 2),
                    "completion_rate_pct": round((int(vr.get("fin_cnt") or 0) / max(oc, 1)) * 100.0, 1),
                    "rework_rate_pct": round((int(vr.get("rework_cnt") or 0) / max(oc, 1)) * 100.0, 1),
                    "out_of_standard_pct": round((int(vr.get("breach_cnt") or 0) / sc) * 100.0, 1) if sc > 0 else None,
                }
            )

        # 3c) Gateway divergence / conditional branch comparison using canonical case status
        q_branches = (
            f"WITH {base_ctes}, {ev_base_ts_cte}, {trace_cte}, {obj_sum_fast_cte}, "
            f"_div AS (SELECT prev_step FROM _lagged WHERE prev_step IS NOT NULL GROUP BY prev_step HAVING COUNT(DISTINCT step_k) >= 2), "
            f"_br AS ("
            f"  SELECT l.prev_step AS gateway_step, l.step_k AS branch_step, "
            f"  COUNT(DISTINCT l.obj_k) AS obj_cnt, "
            f"  AVG(oc.total_wait) AS avg_total_wait, "
            f"  MEDIAN(oc.total_wait) AS median_total_wait, "
            f"  QUANTILE_CONT(oc.total_wait, 0.90) AS p90_total_wait, "
            f"  COUNT(DISTINCT l.obj_k) FILTER (WHERE oc.overall_st = 'finished') AS fin_cnt, "
            f"  COUNT(DISTINCT l.obj_k) FILTER (WHERE oc.revisit_cnt > 0 OR oc.backtrack_cnt > 0) AS rework_cnt, "
            f"  COUNT(DISTINCT l.obj_k) FILTER (WHERE oc.any_breach = 1) AS breach_cnt, "
            f"  COUNT(DISTINCT l.obj_k) FILTER (WHERE oc.has_std = 1) AS std_cnt "
            f"  FROM _lagged l INNER JOIN _div d ON l.prev_step = d.prev_step "
            f"  INNER JOIN _obj_cls oc ON l.obj_k = oc.obj_k "
            f"  GROUP BY l.prev_step, l.step_k"
            f") "
            f"SELECT *, SUM(obj_cnt) OVER (PARTITION BY gateway_step) AS gateway_total FROM _br ORDER BY gateway_step ASC, obj_cnt DESC LIMIT 80"
        )
        for br in warehouse.execute_query(q_branches, base_params + extra_obj_params, limit=80)["rows"]:
            oc = int(br.get("obj_cnt") or 0)
            gt = max(1, int(br.get("gateway_total") or 0))
            sc = int(br.get("std_cnt") or 0)
            branch_comparisons.append(
                {
                    "gateway_step": str(br["gateway_step"]),
                    "branch_step": str(br["branch_step"]),
                    "object_count": oc,
                    "branch_share_pct": round((oc / gt) * 100.0, 1),
                    "avg_total_wait": _r(br.get("avg_total_wait"), 2),
                    "median_total_wait": _r(br.get("median_total_wait"), 2),
                    "p90_total_wait": _r(br.get("p90_total_wait"), 2),
                    "completion_rate_pct": round((int(br.get("fin_cnt") or 0) / max(oc, 1)) * 100.0, 1),
                    "rework_rate_pct": round((int(br.get("rework_cnt") or 0) / max(oc, 1)) * 100.0, 1),
                    "out_of_standard_pct": round((int(br.get("breach_cnt") or 0) / sc) * 100.0, 1) if sc > 0 else None,
                }
            )

    # 4) Episodic spike ratio per step (uses fast ev_simple_cte without window functions!)
    episodic_by_step: dict[str, dict[str, Any]] = {}
    if entered_col:
        try:
            if _is_native_ts_type(ct.get(entered_col)):
                q_epi = (
                    f"WITH {base_ctes}, {ev_epi_cte}, "
                    f"_bk AS ("
                    f"  SELECT step_k, DATE_TRUNC('week', ent_ts) AS bk, COUNT(*) AS bk_cnt, AVG(wait_v) AS bk_avg "
                    f"  FROM _ev_simple WHERE ent_ts IS NOT NULL AND wait_v IS NOT NULL GROUP BY 1, 2"
                    f"), "
                    f"_epi_base AS (SELECT step_k, AVG(bk_avg) AS base_avg, MAX(bk_avg) AS peak_avg, COUNT(*) AS buckets FROM _bk GROUP BY step_k) "
                    f"SELECT step_k, base_avg, peak_avg, buckets, CASE WHEN base_avg > 0 THEN peak_avg / base_avg ELSE 1.0 END AS spike_ratio FROM _epi_base"
                )
            else:
                d_ts = sql_timestamp_expr("d_raw", "VARCHAR", check_jalali=jf.get(entered_col, False))
                q_epi = (
                    f"WITH {base_ctes}, "
                    f"_epi_day AS ("
                    f"  SELECT {step_norm} AS step_k, "
                    f'  SPLIT_PART(REPLACE(LTRIM(CAST("{entered_col}" AS VARCHAR)), \'T\', \' \'), \' \', 1) AS d_raw, '
                    f"  COUNT(*) AS cnt, SUM({wait_num}) AS sum_w "
                    f"  FROM _proc_base WHERE {step_norm} != '' AND {wait_num} IS NOT NULL AND \"{entered_col}\" IS NOT NULL "
                    f"  GROUP BY 1, 2"
                    f"), "
                    f"_bk AS ("
                    f"  SELECT step_k, DATE_TRUNC('week', {d_ts}) AS bk, SUM(cnt) AS bk_cnt, SUM(sum_w) / NULLIF(SUM(cnt), 0) AS bk_avg "
                    f"  FROM _epi_day WHERE {d_ts} IS NOT NULL GROUP BY 1, 2"
                    f"), "
                    f"_epi_base AS (SELECT step_k, AVG(bk_avg) AS base_avg, MAX(bk_avg) AS peak_avg, COUNT(*) AS buckets FROM _bk GROUP BY step_k) "
                    f"SELECT step_k, base_avg, peak_avg, buckets, CASE WHEN base_avg > 0 THEN peak_avg / base_avg ELSE 1.0 END AS spike_ratio FROM _epi_base"
                )
            for er in warehouse.execute_query(q_epi, base_params, limit=step_limit)["rows"]:
                episodic_by_step[str(er["step_k"])] = {
                    "spike_ratio": round(float(er.get("spike_ratio") or 1.0), 2),
                    "peak_bucket_avg": _r(er.get("peak_avg"), 2),
                    "baseline_bucket_avg": _r(er.get("base_avg"), 2),
                    "buckets_count": int(er.get("buckets") or 0),
                }
        except Exception:
            episodic_by_step = {}

    # 5) Organizational & Peer Analytics (uses fast ev_simple_cte, zero window functions, respecting CLS!)
    org_assignees: list[dict[str, Any]] = []
    org_posts: list[dict[str, Any]] = []
    org_offices: list[dict[str, Any]] = []
    org_deputies: list[dict[str, Any]] = []
    org_conc_by_step: dict[str, dict[str, Any]] = {}

    if assg_col:
        q_assg = (
            f"WITH {base_ctes}, {ev_simple_cte} "
            f"SELECT COALESCE(NULLIF(TRIM(assg_v), ''), 'تخصیص‌نیافته') AS \"{assg_col}\", "
            + (f"COALESCE(NULLIF(TRIM(post_v), ''), 'نامشخص') AS \"{post_col}\", " if post_col else "'نامشخص' AS _post_v, ")
            + (f"COALESCE(NULLIF(TRIM(off_v), ''), 'نامشخص') AS \"{office_col}\", " if office_col else "'نامشخص' AS _off_v, ")
            + (f"COALESCE(NULLIF(TRIM(dep_v), ''), 'نامشخص') AS \"{deputy_col}\", " if deputy_col else "'نامشخص' AS _dep_v, ")
            + f"COUNT(*) AS event_count, COUNT(DISTINCT obj_k) AS object_count, "
            + f"COUNT(*) FILTER (WHERE st_b = 'in_progress') AS in_progress_count, "
            + f"COUNT(*) FILTER (WHERE st_b = 'finished') AS finished_count, "
            + f"AVG(wait_v) AS avg_wait, MEDIAN(wait_v) AS median_wait, QUANTILE_CONT(wait_v, 0.90) AS p90_wait, MAX(wait_v) AS max_wait, SUM(wait_v) AS sum_wait, "
            + f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS std_eval_count, "
            + f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS breach_count "
            + "FROM _ev_simple GROUP BY 1, 2, 3, 4 ORDER BY event_count DESC LIMIT 300"
        )
        raw_a = warehouse.execute_query(q_assg, base_params, limit=300)
        vis_c, masked_a = apply_cls_and_masking(raw_a["columns"], raw_a["rows"], eff_ctx) if eff_ctx else (raw_a["columns"], raw_a["rows"])
        post_pools: dict[str, list[float]] = {}
        temp_a: list[dict[str, Any]] = []
        for ar in masked_a:
            aname = str(ar.get(assg_col) or "تخصیص‌نیافته")
            pname = str(ar.get(post_col) if post_col and post_col in vis_c else (ar.get("_post_v") or "نامشخص"))
            oname = str(ar.get(office_col) if office_col and office_col in vis_c else (ar.get("_off_v") or "نامشخص"))
            dname = str(ar.get(deputy_col) if deputy_col and deputy_col in vis_c else (ar.get("_dep_v") or "نامشخص"))
            sc = int(ar.get("std_eval_count") or 0)
            avg_w = ar.get("avg_wait")
            if avg_w is not None and pname != "نامشخص":
                post_pools.setdefault(pname, []).append(float(avg_w))
            temp_a.append(
                {
                    "assignee_name": aname,
                    "org_post": pname,
                    "office_name": oname,
                    "deputy_name": dname,
                    "event_count": int(ar.get("event_count") or 0),
                    "object_count": int(ar.get("object_count") or 0),
                    "in_progress_count": int(ar.get("in_progress_count") or 0),
                    "finished_count": int(ar.get("finished_count") or 0),
                    "avg_wait": _r(avg_w, 2),
                    "avg_wait_raw": avg_w,
                    "median_wait": _r(ar.get("median_wait"), 2),
                    "p90_wait": _r(ar.get("p90_wait"), 2),
                    "max_wait": _r(ar.get("max_wait"), 2),
                    "sum_wait": _r(ar.get("sum_wait"), 2),
                    "out_of_standard_pct": round((int(ar.get("breach_count") or 0) / sc) * 100.0, 1) if sc > 0 else None,
                }
            )
        post_avg_map = {p: (sum(vs) / len(vs)) for p, vs in post_pools.items() if vs}
        post_sorted = {p: sorted(vs) for p, vs in post_pools.items()}
        for item in temp_a:
            p = item["org_post"]
            p_avg = post_avg_map.get(p)
            peers = post_sorted.get(p, [])
            item["peer_post_avg_wait"] = _r(p_avg, 2)
            item["peer_count_in_post"] = len(peers)
            item["peer_ratio_to_post_avg"] = round(float(item["avg_wait_raw"]) / p_avg, 2) if (p_avg and p_avg > 0 and item["avg_wait_raw"] is not None) else None
            org_assignees.append(item)

        # Concentration by step (max single assignee share per step for organizational bottleneck scoring)
        q_conc = (
            f"WITH {base_ctes}, {ev_simple_cte}, "
            f"_sa AS (SELECT step_k, COALESCE(NULLIF(TRIM(assg_v), ''), 'تخصیص‌نیافته') AS a, COUNT(*) AS cnt, AVG(wait_v) AS aw FROM _ev_simple GROUP BY 1, 2) "
            f"SELECT step_k, MAX(cnt) * 1.0 / SUM(cnt) AS top_share, COUNT(*) AS actors, MAX(aw) / NULLIF(AVG(aw), 0) AS dispersion "
            f"FROM _sa GROUP BY step_k"
        )
        for cr in warehouse.execute_query(q_conc, base_params, limit=step_limit)["rows"]:
            org_conc_by_step[str(cr["step_k"])] = {
                "top_assignee_share": round(float(cr.get("top_share") or 0.0), 3),
                "actors_count": int(cr.get("actors") or 0),
                "wait_dispersion": round(float(cr.get("dispersion") or 1.0), 2),
            }

    def _org_rollup(col_field: Optional[str], expr_name: str, target: list[dict[str, Any]], key_label: str) -> None:
        if not col_field:
            return
        qr = (
            f"WITH {base_ctes}, {ev_simple_cte} "
            f"SELECT COALESCE(NULLIF(TRIM({expr_name}), ''), 'نامشخص') AS \"{col_field}\", "
            f"COUNT(*) AS event_count, COUNT(DISTINCT obj_k) AS object_count, "
            f"COUNT(*) FILTER (WHERE st_b = 'in_progress') AS in_progress_count, "
            f"COUNT(*) FILTER (WHERE st_b = 'finished') AS finished_count, "
            f"COUNT(DISTINCT assg_v) FILTER (WHERE TRIM(assg_v) != '') AS staff_count, "
            f"AVG(wait_v) AS avg_wait, MEDIAN(wait_v) AS median_wait, QUANTILE_CONT(wait_v, 0.90) AS p90_wait, SUM(wait_v) AS sum_wait, "
            f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS std_eval_count, "
            f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS breach_count "
            f"FROM _ev_simple GROUP BY 1 ORDER BY event_count DESC LIMIT 120"
        )
        rr = warehouse.execute_query(qr, base_params, limit=120)
        vc, mrows = apply_cls_and_masking(rr["columns"], rr["rows"], eff_ctx) if eff_ctx else (rr["columns"], rr["rows"])
        if col_field not in vc:
            return
        for r in mrows:
            sc = int(r.get("std_eval_count") or 0)
            target.append(
                {
                    key_label: str(r.get(col_field) or "نامشخص"),
                    "event_count": int(r.get("event_count") or 0),
                    "object_count": int(r.get("object_count") or 0),
                    "in_progress_count": int(r.get("in_progress_count") or 0),
                    "finished_count": int(r.get("finished_count") or 0),
                    "staff_count": int(r.get("staff_count") or 0),
                    "avg_wait": _r(r.get("avg_wait"), 2),
                    "avg_wait_raw": r.get("avg_wait"),
                    "median_wait": _r(r.get("median_wait"), 2),
                    "p90_wait": _r(r.get("p90_wait"), 2),
                    "sum_wait": _r(r.get("sum_wait"), 2),
                    "out_of_standard_pct": round((int(r.get("breach_count") or 0) / sc) * 100.0, 1) if sc > 0 else None,
                }
            )

    _org_rollup(post_col, "post_v", org_posts, "org_post")
    _org_rollup(office_col, "off_v", org_offices, "office_name")
    _org_rollup(deputy_col, "dep_v", org_deputies, "deputy_name")

    # Assemble combined per-step metrics (Event-based + Object-based + Rework + Conditional + Org + Episodic)
    total_events = sum(int(r.get("event_count") or 0) for r in ev_step_rows)
    inflow_backtracks: dict[str, int] = {}
    outflow_backtracks: dict[str, int] = {}
    cond_branch_steps: dict[str, int] = {}
    for tr in transitions:
        if tr["is_backward"] or tr["is_self_loop"]:
            outflow_backtracks[tr["from_step"]] = outflow_backtracks.get(tr["from_step"], 0) + tr["count"]
            inflow_backtracks[tr["to_step"]] = inflow_backtracks.get(tr["to_step"], 0) + tr["count"]
    for br in branch_comparisons:
        cond_branch_steps[br["gateway_step"]] = max(cond_branch_steps.get(br["gateway_step"], 0), br["object_count"])

    step_metrics: list[dict[str, Any]] = []
    for er in ev_step_rows:
        sk = str(er["step_k"])
        os_r = obj_step_map.get(sk, {})
        ev_cnt = int(er.get("event_count") or 0)
        ev_std_eval = int(er.get("std_eval_count") or 0)
        ev_breach = int(er.get("ev_breach_count") or 0)
        obj_cnt = int(os_r.get("object_count") or er.get("distinct_objects") or 0)
        obj_std_eval = int(os_r.get("obj_std_eval_count") or 0)
        obj_any_br = int(os_r.get("obj_any_breach_count") or 0)
        obj_sum_br = int(os_r.get("obj_sum_breach_count") or 0)
        revisit_ev = int(os_r.get("revisit_events_count") or 0)
        revisit_obj = int(os_r.get("revisit_objects_count") or 0)
        epi = episodic_by_step.get(sk, {})
        conc = org_conc_by_step.get(sk, {})

        step_metrics.append(
            {
                "step_name": sk,
                "unit": display_unit,
                # Event-based
                "event_count": ev_cnt,
                "distinct_objects": int(er.get("distinct_objects") or 0),
                "finished_events_count": int(er.get("finished_events_count") or 0),
                "in_progress_events_count": int(er.get("in_progress_events_count") or 0),
                "unknown_status_events_count": int(er.get("unknown_status_events_count") or 0),
                "avg_wait": _r(er.get("ev_avg_wait"), 2),
                "median_wait": _r(er.get("ev_median_wait"), 2),
                "p90_wait": _r(er.get("ev_p90_wait"), 2),
                "p95_wait": _r(er.get("ev_p95_wait"), 2),
                "max_wait": _r(er.get("ev_max_wait"), 2),
                "min_wait": _r(er.get("ev_min_wait"), 2),
                "sum_wait": _r(er.get("ev_sum_wait"), 2),
                "standard_avg": _r(er.get("standard_avg"), 2),
                "deviation_from_standard": _r(er.get("ev_dev_avg"), 2),
                "deviation_pct": _r(er.get("ev_dev_pct"), 1),
                "out_of_standard_count": ev_breach,
                "out_of_standard_pct": round((ev_breach / ev_std_eval) * 100.0, 1) if ev_std_eval > 0 else None,
                "standard_eval_count": ev_std_eval,
                "flow_share_pct": round((ev_cnt / max(total_events, 1)) * 100.0, 1),
                "assignee_count": int(er.get("assignee_count") or 0),
                # Raw full-precision metrics
                "raw_metrics": {
                    "event_avg_wait": er.get("ev_avg_wait"),
                    "event_median_wait": er.get("ev_median_wait"),
                    "event_p90_wait": er.get("ev_p90_wait"),
                    "event_p95_wait": er.get("ev_p95_wait"),
                    "event_max_wait": er.get("ev_max_wait"),
                    "event_min_wait": er.get("ev_min_wait"),
                    "event_sum_wait": er.get("ev_sum_wait"),
                    "standard_avg": er.get("standard_avg"),
                    "event_deviation_avg": er.get("ev_dev_avg"),
                    "object_avg_wait": os_r.get("obj_avg_wait"),
                    "object_median_wait": os_r.get("obj_median_wait"),
                    "object_p90_wait": os_r.get("obj_p90_wait"),
                    "object_p95_wait": os_r.get("obj_p95_wait"),
                    "object_max_wait": os_r.get("obj_max_wait"),
                    "object_sum_wait": os_r.get("obj_sum_wait"),
                },
                # Object-based
                "object_metrics": {
                    "object_count": obj_cnt,
                    "avg_wait": _r(os_r.get("obj_avg_wait"), 2),
                    "median_wait": _r(os_r.get("obj_median_wait"), 2),
                    "p90_wait": _r(os_r.get("obj_p90_wait"), 2),
                    "p95_wait": _r(os_r.get("obj_p95_wait"), 2),
                    "max_wait": _r(os_r.get("obj_max_wait"), 2),
                    "sum_wait": _r(os_r.get("obj_sum_wait"), 2),
                    "standard_avg": _r(os_r.get("obj_std_avg"), 2),
                    "deviation_from_standard": _r(os_r.get("obj_dev_avg"), 2),
                    "out_of_standard_any_visit_count": obj_any_br,
                    "out_of_standard_any_visit_pct": round((obj_any_br / obj_std_eval) * 100.0, 1) if obj_std_eval > 0 else None,
                    "out_of_standard_total_wait_count": obj_sum_br,
                    "out_of_standard_total_wait_pct": round((obj_sum_br / obj_std_eval) * 100.0, 1) if obj_std_eval > 0 else None,
                    "finished_count": int(os_r.get("obj_finished_count") or 0),
                    "in_progress_count": int(os_r.get("obj_in_progress_count") or 0),
                    "unknown_status_count": int(os_r.get("obj_unknown_count") or 0),
                },
                # Rework, Episodic, Org, Conditional signals
                "rework_events_count": revisit_ev + inflow_backtracks.get(sk, 0),
                "revisit_objects_count": revisit_obj,
                "rework_rate_pct": round((revisit_obj / max(obj_cnt, 1)) * 100.0, 1) if req_col else round((revisit_ev / max(ev_cnt, 1)) * 100.0, 1),
                "extra_rework_wait": _r(os_r.get("extra_rework_wait"), 2),
                "backtrack_inflow_count": inflow_backtracks.get(sk, 0),
                "backtrack_outflow_count": outflow_backtracks.get(sk, 0),
                "conditional_gateway_volume": cond_branch_steps.get(sk, 0),
                "episodic_spike_ratio": epi.get("spike_ratio", 1.0),
                "top_assignee_share": conc.get("top_assignee_share", 0.0),
                "assignee_wait_dispersion": conc.get("wait_dispersion", 1.0),
            }
        )

    # Overall Event & Object Metrics + FPY
    ev_tot_q = (
        f"WITH {base_ctes}, {ev_simple_cte} "
        f"SELECT COUNT(*) AS total_events, "
        f"COUNT(*) FILTER (WHERE st_b = 'finished') AS finished_events, "
        f"COUNT(*) FILTER (WHERE st_b = 'in_progress') AS in_progress_events, "
        f"COUNT(*) FILTER (WHERE st_b = 'unknown') AS unknown_events, "
        f"AVG(wait_v) AS avg_wait, MEDIAN(wait_v) AS median_wait, QUANTILE_CONT(wait_v, 0.90) AS p90_wait, QUANTILE_CONT(wait_v, 0.95) AS p95_wait, MAX(wait_v) AS max_wait, SUM(wait_v) AS sum_wait, "
        f"AVG(std_v) AS standard_avg, "
        f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL) AS std_eval_events, "
        f"COUNT(*) FILTER (WHERE wait_v IS NOT NULL AND std_v IS NOT NULL AND wait_v > std_v) AS breach_events "
        f"FROM _ev_simple"
    )
    ev_tot = warehouse.execute_query(ev_tot_q, base_params, limit=1)["rows"][0]
    ev_se = int(ev_tot.get("std_eval_events") or 0)

    fpy_den = int(overall_obj_row.get("fpy_denominator") or 0)
    fpy_num = int(overall_obj_row.get("fpy_numerator") or 0)
    if not req_col:
        fpy_status = "unavailable"
        fpy_note = "ستون object_id نگاشت نشده است؛ محاسبه FPY امکان‌پذیر نیست."
    elif fpy_den == 0:
        fpy_status = "unavailable"
        fpy_note = "هیچ پرونده با وضعیت قطعی «خاتمه یافته» بدون تداخل چندفعاله یافت نشد."
    elif int(overall_obj_row.get("multi_active_objects") or 0) > 0 or int(overall_obj_row.get("unknown_objects") or 0) > 0:
        fpy_status = "partial"
        fpy_note = "FPY تنها روی پرونده‌های دارای خاتمه قطعی و بدون چندفعاله‌ای/وضعیت نامشخص محاسبه شده است."
    else:
        fpy_status = "reliable"
        fpy_note = "محاسبه‌شده صرفاً روی پرونده‌های خاتمه‌یافته قطعی و مسیر بدون برگشت/تکرار."

    obj_se = int(overall_obj_row.get("std_eval_objects") or 0)
    overall_metrics = {
        "kpi_formula_version": KPI_FORMULA_VERSION,
        "unit": display_unit,
        "event_based": {
            "total_events": int(ev_tot.get("total_events") or 0),
            "finished_events": int(ev_tot.get("finished_events") or 0),
            "in_progress_events": int(ev_tot.get("in_progress_events") or 0),
            "unknown_status_events": int(ev_tot.get("unknown_events") or 0),
            "avg_wait": _r(ev_tot.get("avg_wait"), 2),
            "avg_wait_raw": ev_tot.get("avg_wait"),
            "median_wait": _r(ev_tot.get("median_wait"), 2),
            "p90_wait": _r(ev_tot.get("p90_wait"), 2),
            "p95_wait": _r(ev_tot.get("p95_wait"), 2),
            "max_wait": _r(ev_tot.get("max_wait"), 2),
            "sum_wait": _r(ev_tot.get("sum_wait"), 2),
            "standard_avg": _r(ev_tot.get("standard_avg"), 2),
            "out_of_standard_count": int(ev_tot.get("breach_events") or 0),
            "out_of_standard_pct": round((int(ev_tot.get("breach_events") or 0) / ev_se) * 100.0, 1) if ev_se > 0 else None,
        },
        "object_based": {
            "total_objects": int(overall_obj_row.get("object_count") or 0),
            "finished_objects": int(overall_obj_row.get("finished_objects") or 0),
            "in_progress_objects": int(overall_obj_row.get("in_progress_objects") or 0),
            "unknown_status_objects": int(overall_obj_row.get("unknown_objects") or 0),
            "multi_active_conflict_objects": int(overall_obj_row.get("multi_active_objects") or 0),
            "avg_total_wait": _r(overall_obj_row.get("obj_avg_wait"), 2),
            "avg_total_wait_raw": overall_obj_row.get("obj_avg_wait"),
            "median_total_wait": _r(overall_obj_row.get("obj_median_wait"), 2),
            "p90_total_wait": _r(overall_obj_row.get("obj_p90_wait"), 2),
            "p95_total_wait": _r(overall_obj_row.get("obj_p95_wait"), 2),
            "max_total_wait": _r(overall_obj_row.get("obj_max_wait"), 2),
            "sum_total_wait": _r(overall_obj_row.get("obj_sum_wait"), 2),
            "avg_calendar_cycle_hours": _r(overall_obj_row.get("avg_calendar_cycle_hours"), 2),
            "median_calendar_cycle_hours": _r(overall_obj_row.get("median_calendar_cycle_hours"), 2),
            "out_of_standard_objects": int(overall_obj_row.get("breach_objects") or 0),
            "out_of_standard_objects_pct": round((int(overall_obj_row.get("breach_objects") or 0) / obj_se) * 100.0, 1) if obj_se > 0 else None,
            "rework_objects": int(overall_obj_row.get("rework_objects") or 0),
            "rework_rate_pct": round((int(overall_obj_row.get("rework_objects") or 0) / max(int(overall_obj_row.get("object_count") or 0), 1)) * 100.0, 1) if req_col else None,
        },
        "calendar_vs_wait_disclaimer_fa": SEMANTIC_CYCLE_DISCLAIMER_FA,
        "completion_rule": {
            "confirmed": bool(cfg.get("completion_rule_confirmed") or (cfg.get("terminal_steps") or [])),
            "certainty": "confirmed" if (cfg.get("completion_rule_confirmed") or (cfg.get("terminal_steps") or [])) else "estimated_from_last_event",
            "terminal_steps": list(cfg.get("terminal_steps") or []),
            "finished_objects_is_estimated": not bool(cfg.get("completion_rule_confirmed") or (cfg.get("terminal_steps") or [])),
            "note_fa": (
                "خاتمه نهایی فرایند بر اساس قاعده/گام پایانی تأییدشده محاسبه شده است."
                if (cfg.get("completion_rule_confirmed") or (cfg.get("terminal_steps") or []))
                else "خاتمه یک گام لزوماً به معنی پایان قطعی کل فرایند نیست (معیار خاتمه نهایی تأیید نشده و شمارش به‌عنوان تخمین آخرین رخداد علامت‌گذاری شده است)."
            ),
        },
        "fpy": {
            "fpy_pct": round((fpy_num / fpy_den) * 100.0, 2) if fpy_den > 0 else None,
            "numerator": fpy_num,
            "denominator": fpy_den,
            "reliability_status": fpy_status,
            "note_fa": fpy_note,
        },
    }

    rework_loops.sort(key=lambda x: -x["count"])
    rework_intelligence = {
        "rework_objects_count": int(overall_obj_row.get("rework_objects") or 0),
        "rework_rate_pct": overall_metrics["object_based"]["rework_rate_pct"],
        "fpy": overall_metrics["fpy"],
        "loops_and_backtracks": rework_loops[:30],
        "unrecorded_cause_disclaimer_fa": "در نبود ستون علت برگشت، علل دوباره‌کاری به‌صورت ساختگی استنتاج نمی‌شود.",
    }

    return {
        "ordering_report": ordering_report,
        "data_quality": dq_report,
        "step_metrics": step_metrics,
        "overall_metrics": overall_metrics,
        "transitions": transitions,
        "rework_intelligence": rework_intelligence,
        "conditional_paths": {
            "variants": path_variants,
            "branch_comparisons": branch_comparisons,
        },
        "organizational_analytics": {
            "assignees": org_assignees,
            "org_posts": org_posts,
            "offices": org_offices,
            "deputies": org_deputies,
            "semantic_disclaimer": SEMANTIC_ORG_DISCLAIMER_FA,
        },
    }
