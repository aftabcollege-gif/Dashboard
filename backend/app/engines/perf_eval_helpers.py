"""Pure analytical helpers, Metric Dictionary metadata, working-hours calculator,
0-100 Scoring Engine, Comparability Guard, and Deterministic Smart Signals Engine.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app.core.validation import gregorian_to_jalali, jalali_to_gregorian

# ---------------------------------------------------------------------------
# Metric Dictionary Metadata (exposed to UI tooltips & documentation parity)
# ---------------------------------------------------------------------------
METRIC_CATALOG: dict[str, dict[str, str]] = {
    "total_activities": {
        "title_fa": "تعداد کل فعالیت‌ها",
        "formula_fa": "COUNT(*) رکوردهای رویداد کارتابل در بازه و فیلتر انتخابی",
        "unit": "فعالیت",
        "grain": "سطر رویداد کارتابل",
        "limitation_fa": "این شاخص تعداد ورود به مراحل را می‌شمارد نه تعداد پرونده‌های یکتا (یک پرونده چندگام می‌تواند چند فعالیت داشته باشد).",
    },
    "unique_cases": {
        "title_fa": "تعداد پرونده‌های یکتا",
        "formula_fa": "COUNT(DISTINCT (process_name, object_id))",
        "unit": "پرونده",
        "grain": "پرونده در فرایند",
        "limitation_fa": "در سطوح دفتر و معاونت، اگر پرونده‌ای از چند دفتر عبور کند در هر دفتر یک‌بار شمارش می‌شود؛ بنابراین جمع پرونده‌های دفاتر ممکن است بیشتر از کل سازمان باشد.",
    },
    "finished_cases": {
        "title_fa": "پرونده‌های خاتمه‌یافته",
        "formula_fa": "تعداد پرونده‌های یکتا که وضعیت کل پرونده در تاریخچه کامل «خاتمه یافته» است",
        "unit": "پرونده",
        "grain": "پرونده یکتا",
        "limitation_fa": "در نبود ستون exited_at یا قاعده خاتمه تاییدشده، وضعیت خاتمه از آخرین رخداد ثبت‌شده برآورد می‌شود.",
    },
    "in_progress_cases": {
        "title_fa": "پرونده‌های درگردش",
        "formula_fa": "تعداد پرونده‌های یکتا که هنوز حداقل یک گام فعال/درگردش دارند",
        "unit": "پرونده",
        "grain": "پرونده یکتا",
        "limitation_fa": "شامل پرونده‌های باز در لحظه اسنپ‌شات داده است.",
    },
    "avg_wait_hours": {
        "title_fa": "میانگین زمان انتظار واقعی",
        "formula_fa": "AVG(wait_hours) روی رکوردهای دارای زمان انتظار معتبر (>= 0)",
        "unit": "ساعت",
        "grain": "فعالیت",
        "limitation_fa": "به مقادیر بسیار بزرگ (پرت) حساس است؛ حتماً در کنار «میانه» تفسیر شود. نشان‌دهنده توقف در کارتابل است نه زمان کار مفید.",
    },
    "median_wait_hours": {
        "title_fa": "میانه زمان انتظار واقعی",
        "formula_fa": "PERCENTILE_CONT(0.50) روی wait_hours معتبر",
        "unit": "ساعت",
        "grain": "فعالیت",
        "limitation_fa": "مقاوم در برابر مقادیر پرت و مناسب‌تر برای ارزیابی عملکرد متداول.",
    },
    "p90_wait_hours": {
        "title_fa": "صدک ۹۰ زمان انتظار",
        "formula_fa": "PERCENTILE_CONT(0.90) روی wait_hours معتبر",
        "unit": "ساعت",
        "grain": "فعالیت",
        "limitation_fa": "بیانگر سقف انتظار ۹۰٪ فعالیت‌هاست؛ ۱۰٪ کندترین موارد از این مقدار فراتر رفته‌اند.",
    },
    "sla_compliance_pct": {
        "title_fa": "درصد رعایت زمان استاندارد",
        "formula_fa": "COUNT(wait_hours <= sla_hours) * 100 / COUNT(wait_hours IS NOT NULL AND sla_hours > 0)",
        "unit": "%",
        "grain": "فعالیت دارای SLA معتبر",
        "limitation_fa": "ردیف‌های فاقد زمان استاندارد یا با SLA <= 0 در مخرج قرار نمی‌گیرند و در بخش کیفیت داده گزارش می‌شوند.",
    },
    "sla_breach_pct": {
        "title_fa": "درصد عبور از استاندارد",
        "formula_fa": "COUNT(wait_hours > sla_hours) * 100 / COUNT(wait_hours IS NOT NULL AND sla_hours > 0)",
        "unit": "%",
        "grain": "فعالیت دارای SLA معتبر",
        "limitation_fa": "فقط روی رکوردهای دارای SLA > 0 معتبر محاسبه می‌شود.",
    },
    "overdue_active_count": {
        "title_fa": "تعداد معوق جاری",
        "formula_fa": "تعداد فعالیت‌های «درگردش» که میزان توقف/انتظار آن از SLA معتبر عبور کرده است",
        "unit": "مورد",
        "grain": "فعالیت درگردش",
        "limitation_fa": "موارد درگردش فاقد SLA معتبر در سطل مجزای «فاقد استاندارد معتبر» تفکیک می‌شوند.",
    },
    "rework_rate_pct": {
        "title_fa": "نرخ برگشت / تکرار گام",
        "formula_fa": "تعداد رخدادهای تکرار گام در یک پرونده * 100 / کل فعالیت‌ها",
        "unit": "%",
        "grain": "فعالیت در پرونده",
        "limitation_fa": "نشان‌دهنده مراجعه مجدد در مسیر فرایند است؛ در نبود ستون علت برگشت، الزاماً به معنای خطای فرد نیست.",
    },
    "perf_score": {
        "title_fa": "امتیاز کل عملکرد (۰ تا ۱۰۰)",
        "formula_fa": "جمع وزن‌دار ۵ مؤلفه: رعایت استاندارد، بهره‌وری هم‌رده، کنترل معوق، کاهش تکرار و بهبود دوره‌ای",
        "unit": "امتیاز ۰-۱۰۰",
        "grain": "واحد ارزیابی (با آستانه حداقل نمونه)",
        "limitation_fa": "صرفاً پشتیبان تصمیم مدیریتی است. اگر حجم نمونه از حد نصاب کمتر باشد یا پوشش استاندارد ناکافی باشد، امتیاز اعلام نمی‌شود.",
    },
    "workload_imbalance_ratio": {
        "title_fa": "شاخص عدم تعادل بار کاری",
        "formula_fa": "حداکثر بار کاری نفرات / میانه بار کاری نفرات دفتر (همراه ضریب جینی)",
        "unit": "نسبت",
        "grain": "دفتر",
        "limitation_fa": "عدد نزدیک ۱ نشان‌دهنده توزیع متعادل‌تر است؛ پیچیدگی پرونده‌ها در آن لحاظ نشده است.",
    },
    "completion_rate_pct": {
        "title_fa": "نرخ خاتمه پرونده‌ها",
        "formula_fa": "تعداد پرونده‌های خاتمه‌یافته * 100 / کل پرونده‌های یکتا",
        "unit": "%",
        "grain": "پرونده یکتا",
        "limitation_fa": "در بازه‌های کوتاه، پرونده‌های تازه‌وارد ممکن است هنوز خاتمه نیافته باشند.",
    },
}


def compute_working_hours_between(
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
    calendar_cfg: Optional[dict[str, Any]] = None,
) -> Optional[float]:
    """O(days) + holiday-aware working hours calculation between two timestamps using Jalali holidays."""
    if start_dt is None or end_dt is None:
        return None
    if start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=timezone.utc)
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)
    if end_dt <= start_dt:
        return 0.0

    cfg = calendar_cfg or {}
    tz_name = str(cfg.get("timezone") or "Asia/Tehran")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    local_start = start_dt.astimezone(tz)
    local_end = end_dt.astimezone(tz)

    if not cfg.get("enabled", True):
        return round((local_end - local_start).total_seconds() / 3600.0, 2)

    work_weekdays = set(int(w) for w in (cfg.get("work_weekdays") or cfg.get("work_days") or [5, 6, 0, 1, 2]))  # Sat..Wed
    start_hour = float(cfg.get("start_hour", cfg.get("shift_start_hour", 8)))
    end_hour = float(cfg.get("end_hour", cfg.get("shift_end_hour", 16)))
    if end_hour <= start_hour:
        return round((local_end - local_start).total_seconds() / 3600.0, 2)

    holiday_dates: set[date] = set()
    for h in list(cfg.get("holidays_jalali") or []) + list(cfg.get("holidays") or []):
        s_h = str(h).strip()
        if not s_h:
            continue
        parts = s_h.replace("-", "/").split("/")
        if len(parts) == 3:
            try:
                yr, mo, dy = int(parts[0]), int(parts[1]), int(parts[2])
                if 1200 <= yr <= 1600:
                    holiday_dates.add(jalali_to_gregorian(yr, mo, dy))
                else:
                    holiday_dates.add(date(yr, mo, dy))
            except Exception:
                continue

    d_start = local_start.date()
    d_end = local_end.date()
    total_days = (d_end - d_start).days
    daily_capacity = end_hour - start_hour

    # Fast O(1) handling for multi-year spans > 400 days to stay ultra-fast while keeping exact partial endpoints
    if total_days > 400:
        full_weeks, rem_days = divmod(total_days - 1, 7)
        work_days_est = full_weeks * len(work_weekdays)
        for offset in range(1, rem_days + 1):
            d = d_start + timedelta(days=offset)
            if d.weekday() in work_weekdays:
                work_days_est += 1
        holiday_hits = sum(
            1 for hd in holiday_dates if d_start < hd < d_end and hd.weekday() in work_weekdays
        )
        middle_hours = max(0, work_days_est - holiday_hits) * daily_capacity
        first_hours = _day_overlap_hours(local_start, d_start, start_hour, end_hour, work_weekdays, holiday_dates, tz, is_start=True)
        last_hours = _day_overlap_hours(local_end, d_end, start_hour, end_hour, work_weekdays, holiday_dates, tz, is_start=False)
        return round(middle_hours + first_hours + last_hours, 2)

    total_sec = 0.0
    cur = d_start
    sh_i = int(start_hour)
    sm_i = int(round((start_hour - sh_i) * 60))
    eh_i = int(end_hour)
    em_i = int(round((end_hour - eh_i) * 60))

    while cur <= d_end:
        if cur.weekday() in work_weekdays and cur not in holiday_dates:
            win_start = datetime.combine(cur, time(sh_i, sm_i), tzinfo=tz)
            win_end = datetime.combine(cur, time(eh_i, em_i), tzinfo=tz)
            ov_start = max(local_start, win_start)
            ov_end = min(local_end, win_end)
            if ov_end > ov_start:
                total_sec += (ov_end - ov_start).total_seconds()
        cur += timedelta(days=1)

    return round(total_sec / 3600.0, 2)


def _day_overlap_hours(
    bound_dt: datetime,
    d: date,
    start_hour: float,
    end_hour: float,
    work_weekdays: set[int],
    holiday_dates: set[date],
    tz: Any,
    *,
    is_start: bool,
) -> float:
    if d.weekday() not in work_weekdays or d in holiday_dates:
        return 0.0
    win_start = datetime.combine(d, time(int(start_hour), 0), tzinfo=tz)
    win_end = datetime.combine(d, time(int(end_hour), 0), tzinfo=tz)
    if is_start:
        ov_start = max(bound_dt, win_start)
        return max(0.0, (win_end - ov_start).total_seconds() / 3600.0)
    ov_end = min(bound_dt, win_end)
    return max(0.0, (ov_end - win_start).total_seconds() / 3600.0)


def build_jalali_lookup_rows(dates_greg: list[date]) -> list[tuple[str, str, str]]:
    """Returns [(greg_iso, jalali_ym, jalali_date), ...] using leap-accurate 33-year validation logic."""
    rows: list[tuple[str, str, str]] = []
    for gd in dates_greg:
        jy, jm, jd = gregorian_to_jalali(gd.year, gd.month, gd.day)
        rows.append((gd.isoformat(), f"{jy:04d}/{jm:02d}", f"{jy:04d}/{jm:02d}/{jd:02d}"))
    return rows


# ---------------------------------------------------------------------------
# 0-100 Fair & Explainable Scoring Engine
# ---------------------------------------------------------------------------
DEFAULT_WEIGHTS = {
    "sla_compliance": 35.0,
    "throughput": 25.0,
    "overdue_control": 20.0,
    "quality_rework": 10.0,
    "period_improvement": 10.0,
}

DEFAULT_THRESHOLDS = {
    "min_sample_events": 10,
    "min_sample_cases": 5,
    "k_anonymity_min": 3,
    "near_sla_ratio": 0.80,
    "severe_sla_ratio": 2.00,
    "missing_component_policy": "renormalize_active",
    "min_coverage_pct": 50.0,
    "overdue_dwell_policy": "max_wait_or_dwell",
    "outlier_mode": "raw_plus_median",
}


def compute_composite_score(
    *,
    event_count: int,
    unique_cases: int,
    sla_eval_count: int,
    sla_compliance_pct: Optional[float],
    throughput_value: Optional[float],
    peer_median_throughput: Optional[float],
    completion_rate_pct: Optional[float],
    overdue_active_count: int,
    overdue_eligible_count: int,
    rework_rate_pct: Optional[float],
    has_object_id: bool,
    prev_sla_compliance_pct: Optional[float],
    prev_median_wait: Optional[float],
    curr_median_wait: Optional[float],
    prev_sample_ok: bool,
    weights: Optional[dict[str, float]] = None,
    thresholds: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Computes explainable 0..100 performance score with non-punitive missing data handling."""
    w_cfg = {**DEFAULT_WEIGHTS, **(weights or {})}
    t_cfg = {**DEFAULT_THRESHOLDS, **(thresholds or {})}

    min_ev = max(1, int(t_cfg.get("min_sample_events", 10)))
    min_cs = max(1, int(t_cfg.get("min_sample_cases", 5)))
    min_cov = float(t_cfg.get("min_coverage_pct", 50.0))
    policy = str(t_cfg.get("missing_component_policy", "renormalize_active"))

    sample_ok = event_count >= min_ev or unique_cases >= min_cs
    sla_cov_pct = round((sla_eval_count / max(event_count, 1)) * 100.0, 1) if event_count > 0 else 0.0

    # 1. SLA Compliance (0..100)
    c1_val: Optional[float] = None
    c1_reason = "معتبر"
    if sla_compliance_pct is not None and sla_eval_count > 0:
        c1_val = max(0.0, min(100.0, float(sla_compliance_pct)))
    else:
        c1_reason = "فقدان رکورد دارای زمان استاندارد (SLA > 0) و زمان انتظار معتبر"

    # 2. Comparable Throughput / Completion (0..100)
    c2_val: Optional[float] = None
    c2_reason = "معتبر"
    if throughput_value is not None and peer_median_throughput is not None and peer_median_throughput > 0:
        rel = (float(throughput_value) - float(peer_median_throughput)) / float(peer_median_throughput)
        c2_val = max(0.0, min(100.0, 50.0 + rel * 40.0))
        c2_reason = "محاسبه‌شده نسبت به میانه هم‌رده‌ها"
    elif completion_rate_pct is not None and unique_cases > 0:
        c2_val = max(0.0, min(100.0, float(completion_rate_pct)))
        c2_reason = "مبتنی بر نرخ خاتمه پرونده (گروه هم‌رده کافی در دسترس نیست)"
    else:
        c2_reason = "داده کافی برای سنجش بهره‌وری یا نرخ خاتمه موجود نیست"

    # 3. Overdue Control (0..100)
    c3_val: Optional[float] = None
    c3_reason = "معتبر"
    if overdue_eligible_count > 0:
        overdue_ratio = (float(overdue_active_count) / float(overdue_eligible_count)) * 100.0
        c3_val = max(0.0, min(100.0, 100.0 - overdue_ratio))
    elif sla_eval_count > 0:
        c3_val = 100.0
        c3_reason = "بدون پرونده درگردشِ دارای تاخیر در بازه"
    else:
        c3_reason = "امکان سنجش معوق بدون SLA معتبر وجود ندارد"

    # 4. Quality / Low Rework (0..100)
    c4_val: Optional[float] = None
    c4_reason = "معتبر"
    if has_object_id and rework_rate_pct is not None and event_count > 0:
        c4_val = max(0.0, min(100.0, 100.0 - min(100.0, float(rework_rate_pct) * 2.0)))
        c4_reason = "بر اساس نرخ تکرار/برگشت گام (بدون ستون کیفیت محتوایی)"
    else:
        c4_reason = "ستون object_id نگاشت نشده یا نرخ تکرار قابل محاسبه نیست"

    # 5. Period Improvement (0..100)
    c5_val: Optional[float] = None
    c5_reason = "معتبر"
    if prev_sample_ok and prev_sla_compliance_pct is not None and sla_compliance_pct is not None:
        sla_delta = float(sla_compliance_pct) - float(prev_sla_compliance_pct)
        wait_bonus = 0.0
        if prev_median_wait and prev_median_wait > 0 and curr_median_wait is not None:
            wait_bonus = ((float(prev_median_wait) - float(curr_median_wait)) / float(prev_median_wait)) * 30.0
        c5_val = max(0.0, min(100.0, 50.0 + sla_delta * 1.2 + wait_bonus))
        c5_reason = "مقایسه مستقیم با دوره هم‌سنگ قبلی"
    else:
        c5_reason = "دوره قبلی هم‌سنگ یا نمونه کافی در دوره قبل موجود نیست"

    raw_components = [
        ("sla_compliance", "رعایت زمان استاندارد", c1_val, float(w_cfg.get("sla_compliance", 0)), c1_reason),
        ("throughput", "خروجی و بهره‌وری قابل مقایسه", c2_val, float(w_cfg.get("throughput", 0)), c2_reason),
        ("overdue_control", "کنترل پرونده معوق", c3_val, float(w_cfg.get("overdue_control", 0)), c3_reason),
        ("quality_rework", "کاهش برگشت و تکرار", c4_val, float(w_cfg.get("quality_rework", 0)), c4_reason),
        ("period_improvement", "بهبود نسبت به دوره قبل", c5_val, float(w_cfg.get("period_improvement", 0)), c5_reason),
    ]

    total_configured_w = sum(max(0.0, w) for _, _, _, w, _ in raw_components)
    active_weight_sum = sum(max(0.0, w) for _, _, val, w, _ in raw_components if val is not None and w > 0)
    active_weight_coverage = round((active_weight_sum / total_configured_w) * 100.0, 1) if total_configured_w > 0 else 0.0

    # Determine confidence level
    if not sample_ok or active_weight_sum <= 0:
        confidence = "insufficient"
        confidence_fa = "داده ناکافی"
    elif policy == "insufficient_if_missing_core" and (c1_val is None or sla_cov_pct < min_cov):
        confidence = "insufficient"
        confidence_fa = "پوشش ناکافی SLA"
    elif event_count >= max(30, min_ev * 3) and sla_cov_pct >= 85.0 and active_weight_coverage >= 80.0:
        confidence = "high"
        confidence_fa = "اطمینان بالا"
    elif event_count >= min_ev and sla_cov_pct >= 60.0 and active_weight_coverage >= 55.0:
        confidence = "medium"
        confidence_fa = "اطمینان متوسط"
    else:
        confidence = "low"
        confidence_fa = "اطمینان پایین (تفسیر محتاطانه)"

    final_score: Optional[float] = None
    breakdown: list[dict[str, Any]] = []
    if confidence != "insufficient":
        acc = 0.0
        for key, label_fa, val, w, reason in raw_components:
            eff_w = round((w / active_weight_sum) * 100.0, 2) if (val is not None and w > 0 and active_weight_sum > 0) else 0.0
            contrib = round((val * eff_w) / 100.0, 2) if val is not None and eff_w > 0 else None
            if contrib is not None:
                acc += contrib
            breakdown.append({
                "key": key,
                "label_fa": label_fa,
                "configured_weight_pct": round(w, 1),
                "effective_weight_pct": round(eff_w, 1),
                "component_score": round(val, 1) if val is not None else None,
                "weighted_contribution": contrib,
                "available": val is not None and w > 0,
                "note_fa": reason,
            })
        final_score = round(max(0.0, min(100.0, acc)), 1)
    else:
        for key, label_fa, val, w, reason in raw_components:
            breakdown.append({
                "key": key,
                "label_fa": label_fa,
                "configured_weight_pct": round(w, 1),
                "effective_weight_pct": 0.0,
                "component_score": round(val, 1) if val is not None else None,
                "weighted_contribution": None,
                "available": False,
                "note_fa": reason,
            })

    limitations: list[str] = []
    if not sample_ok:
        limitations.append(f"حجم نمونه ({event_count} فعالیت / {unique_cases} پرونده) کمتر از آستانه حداقل ({min_ev} فعالیت یا {min_cs} پرونده) است.")
    if sla_cov_pct < min_cov:
        limitations.append(f"پوشش زمان استاندارد معتبر ({sla_cov_pct}٪) زیر آستانه اطمینان ({min_cov}٪) است.")
    if not prev_sample_ok:
        limitations.append("مؤلفه بهبود دوره‌ای به‌دلیل نبود دوره هم‌سنگ قبلی از وزن‌دهی مستثنا شد.")

    return {
        "score": final_score,
        "confidence": confidence,
        "confidence_fa": confidence_fa,
        "sample_events": event_count,
        "sample_cases": unique_cases,
        "sla_coverage_pct": sla_cov_pct,
        "active_weight_coverage_pct": active_weight_coverage,
        "breakdown": breakdown,
        "limitations_fa": limitations,
        "decision_support_notice_fa": "این امتیاز صرفاً ابزار پشتیبان تصمیم مدیریتی است و کیفیت تخصصی یا پیچیدگی پرونده را به‌تنهایی نمی‌سنجد.",
    }


def compute_gini_and_imbalance(values: list[float]) -> dict[str, Optional[float]]:
    clean = sorted(float(v) for v in values if v is not None and v >= 0)
    n = len(clean)
    if n == 0:
        return {"gini": None, "max_to_median_ratio": None}
    total = sum(clean)
    med = clean[n // 2] if n % 2 == 1 else (clean[n // 2 - 1] + clean[n // 2]) / 2.0
    ratio = round(clean[-1] / med, 2) if med > 0 else None
    if total <= 0 or n < 2:
        return {"gini": 0.0, "max_to_median_ratio": ratio}
    weighted_sum = sum((i + 1) * x for i, x in enumerate(clean))
    gini = (2.0 * weighted_sum) / (n * total) - (n + 1.0) / n
    return {"gini": round(max(0.0, min(1.0, gini)), 3), "max_to_median_ratio": ratio}


# ---------------------------------------------------------------------------
# Comparability Guard
# ---------------------------------------------------------------------------
def evaluate_comparability(entities: list[dict[str, Any]]) -> dict[str, Any]:
    """Checks process overlap, post overlap, SLA coverage & sample size across compared entities."""
    if len(entities) < 2:
        return {"status": "comparable", "label_fa": "تک‌مورد", "overlap_pct": 100.0, "warnings_fa": []}

    proc_sets = [set(e.get("processes") or []) for e in entities]
    union_p = set().union(*proc_sets) if proc_sets else set()
    inter_p = set.intersection(*proc_sets) if proc_sets and all(proc_sets) else set()
    overlap_pct = round((len(inter_p) / max(len(union_p), 1)) * 100.0, 1) if union_p else 0.0

    warnings: list[str] = []
    min_n = min(int(e.get("event_count") or 0) for e in entities)
    min_sla_cov = min(float(e.get("sla_coverage_pct") or 0.0) for e in entities)

    if overlap_pct == 0 and len(union_p) > 1:
        warnings.append("طرفین مقایسه در فرایندهای کاملاً متفاوت فعالیت دارند؛ مقایسه مستقیم مستعد خطای ناهمگونی است.")
    elif overlap_pct < 50.0 and len(union_p) > 1:
        warnings.append(f"هم‌پوشانی سبد فرایندهای طرفین مقایسه تنها {overlap_pct}٪ است؛ تفاوت ماهیت کار لحاظ شود.")

    posts = {str(e.get("org_post") or "") for e in entities if e.get("org_post")}
    if len(posts) > 1:
        warnings.append(f"پست‌های سازمانی طرفین مقایسه متفاوت هستند ({'، '.join(sorted(posts)[:4])}).")

    if min_n < 10:
        warnings.append(f"حداقل یکی از طرفین دارای نمونه کوچک ({min_n} فعالیت) است.")
    if min_sla_cov < 50.0:
        warnings.append(f"پوشش SLA معتبر در یکی از طرفین پایین ({min_sla_cov}٪) است.")

    if overlap_pct == 0 and len(union_p) > 1:
        status = "non_comparable"
        label_fa = "غیرهم‌سنخ — هشدار جدی ناهمگونی"
    elif warnings:
        status = "partially_comparable"
        label_fa = "هم‌سنجی با هشدار ناهمگونی"
    else:
        status = "comparable"
        label_fa = "هم‌سنخ و قابل مقایسه"

    return {
        "status": status,
        "label_fa": label_fa,
        "process_overlap_pct": overlap_pct,
        "shared_processes": sorted(inter_p),
        "warnings_fa": warnings,
    }


# ---------------------------------------------------------------------------
# Deterministic Smart Executive Rules Engine (Zero Hallucination)
# ---------------------------------------------------------------------------
def generate_smart_executive_signals(
    *,
    overall: dict[str, Any],
    offices: list[dict[str, Any]],
    steps: list[dict[str, Any]],
    dq: dict[str, Any],
    alert_rules: list[dict[str, Any]],
    resolved_fingerprints: dict[str, dict[str, Any]],
    historical_attribution_limited: bool,
) -> list[dict[str, Any]]:
    """Generates strictly evidence-backed, rule-driven managerial insights across 4 categories."""
    signals: list[dict[str, Any]] = []

    def _add(
        code: str,
        category: str,
        severity: str,
        scope_label: str,
        title_fa: str,
        evidence_fa: str,
        root_causes_fa: list[str],
        actions_fa: list[str],
        numbers: dict[str, Any],
    ) -> None:
        fp = f"{code}:{scope_label}"
        st = resolved_fingerprints.get(fp)
        signals.append({
            "fingerprint": fp,
            "rule_code": code,
            "category": category,
            "severity": severity,
            "scope_label": scope_label,
            "title_fa": title_fa,
            "evidence_summary_fa": evidence_fa,
            "root_causes_fa": root_causes_fa,
            "recommended_actions_fa": actions_fa,
            "evidence_numbers": numbers,
            "review_state": st or {"status": "active", "note": ""},
        })

    # Category 1: Bottleneck & Overdue Alerts
    top_bottleneck_steps = sorted(
        [s for s in steps if (s.get("sla_breach_pct") or 0) > 0 or (s.get("overdue_active_count") or 0) > 0],
        key=lambda x: (float(x.get("sla_breach_pct") or 0) * 0.6 + float(x.get("overdue_active_count") or 0) * 5.0),
        reverse=True,
    )
    if top_bottleneck_steps:
        bs = top_bottleneck_steps[0]
        _add(
            "STEP_BOTTLENECK_SPIKE",
            "bottleneck_overdue",
            "critical" if (bs.get("sla_breach_pct") or 0) >= 35 else "warning",
            f"گام: {bs.get('step_name')}",
            f"گلوگاه اصلی در گام «{bs.get('step_name')}» شناسایی شد",
            f"در این گام از {bs.get('activity_count', 0)} فعالیت ثبت‌شده، نرخ عبور از استاندارد {bs.get('sla_breach_pct', 0)}٪، میانه انتظار {bs.get('median_wait_hours', 0)} ساعت (استاندارد: {bs.get('avg_sla_hours', 0)} ساعت) و تعداد معوق جاری {bs.get('overdue_active_count', 0)} مورد است.",
            [
                "انباشت پرونده‌های ارجاعی هم‌زمان یا کمبود ظرفیت تاییدکننده",
                "ابهام در کامل بودن مدارک در گام ماقبل یا برگشت‌های مکرر",
            ],
            [
                "بررسی صف معوق‌های شدید همین گام و توزیع متعادل بین کارشناسان هم‌پست",
                "بازبینی واقع‌بینانه زمان استاندارد گام در صورت تایید پیچیدگی ذاتی",
            ],
            {
                "activity_count": bs.get("activity_count"),
                "sla_breach_pct": bs.get("sla_breach_pct"),
                "median_wait_hours": bs.get("median_wait_hours"),
                "avg_sla_hours": bs.get("avg_sla_hours"),
                "overdue_active_count": bs.get("overdue_active_count"),
            },
        )

    total_overdue = int(overall.get("overdue_active_count") or 0)
    severe_overdue = int(overall.get("severe_overdue_count") or 0)
    if total_overdue > 0:
        _add(
            "CRITICAL_OVERDUE_CLUSTER",
            "bottleneck_overdue",
            "critical" if severe_overdue >= 3 else "warning",
            "کل محدوده فعال",
            f"وجود {total_overdue} پرونده/فعالیت معوق در گردش ({severe_overdue} مورد تأخیر شدید)",
            f"در کل محدوده مجاز فعلی، {total_overdue} مورد در وضعیت «درگردش» از سقف استاندارد خود عبور کرده‌اند که {severe_overdue} مورد بیش از ۲ برابر استاندارد تأخیر دارند.",
            ["تمرکز پرونده‌ها در گام‌های پایانی تصویب یا انتظار استعلام"],
            ["اولویت‌بندی رسیدگی از سطل «تأخیر شدید» و تعیین تکلیف پرونده‌های راکد"],
            {"overdue_active_count": total_overdue, "severe_overdue_count": severe_overdue},
        )

    # Category 2: Period Performance Change & Configurable Rule Thresholds
    sla_breach_pct = overall.get("sla_breach_pct")
    sla_cov_pct = overall.get("sla_coverage_pct") or 0.0
    prev_delta = overall.get("sla_compliance_delta_pct")
    if prev_delta is not None:
        if prev_delta <= -5.0:
            _add(
                "SLA_DROP_ALERT",
                "period_trend",
                "warning",
                "تغییر دوره‌ای",
                f"افت {abs(prev_delta)} درصدی رعایت زمان استاندارد نسبت به دوره قبل",
                f"نرخ رعایت زمان استاندارد از {overall.get('prev_sla_compliance_pct')}٪ در دوره هم‌سنگ قبلی به {overall.get('sla_compliance_pct')}٪ کاهش یافته است.",
                ["افزایش ورودی بدون افزایش متناسب ظرفیت خروجی یا ایجاد گلوگاه جدید"],
                ["مقایسه دودوره‌ای در صفحه «مقایسه عملکرد» برای تفکیک اثر حجم ورودی از سرعت اقدام"],
                {"prev_sla_compliance_pct": overall.get("prev_sla_compliance_pct"), "curr_sla_compliance_pct": overall.get("sla_compliance_pct"), "delta_pct": prev_delta},
            )
        elif prev_delta >= 5.0:
            _add(
                "WAIT_TIME_IMPROVEMENT",
                "period_trend",
                "info",
                "تغییر دوره‌ای",
                f"بهبود {prev_delta} درصدی رعایت استاندارد نسبت به دوره قبل",
                f"نرخ رعایت استاندارد به {overall.get('sla_compliance_pct')}٪ افزایش یافت (دوره قبل: {overall.get('prev_sla_compliance_pct')}٪).",
                ["تسریع تخلیه صف و کاهش زمان توقف میانه"],
                ["تثبیت رویه موفق در دفاتر مشابه"],
                {"delta_pct": prev_delta, "sla_compliance_pct": overall.get("sla_compliance_pct")},
            )

    # Evaluate user-configured alert rules
    metrics_ctx = {
        "sla_breach_pct": sla_breach_pct,
        "overdue_active_count": total_overdue,
        "sla_coverage_pct": sla_cov_pct,
        "avg_wait_hours": overall.get("avg_wait_hours"),
        "rework_rate_pct": overall.get("rework_rate_pct"),
    }
    for rule in alert_rules:
        if not rule.get("is_enabled", True):
            continue
        m_val = metrics_ctx.get(rule.get("metric_key"))
        if m_val is None:
            continue
        thr = float(rule.get("threshold_value", 0))
        op = rule.get("operator", "gt")
        hit = (
            (op == "gt" and m_val > thr)
            or (op == "gte" and m_val >= thr)
            or (op == "lt" and m_val < thr)
            or (op == "lte" and m_val <= thr)
        )
        if hit:
            _add(
                f"RULE_{rule.get('code')}",
                "period_trend",
                str(rule.get("severity") or "warning"),
                f"قانون: {rule.get('code')}",
                str(rule.get("title_fa") or rule.get("code")),
                f"مقدار فعلی شاخص ({round(float(m_val), 2)}) شرط قانون تنظیمی ({op} {thr}) را فعال کرد.",
                ["عبور از آستانه تعریف‌شده توسط مدیر سامانه"],
                ["بررسی جزئیات رکوردها در همین محدوده یا تعدیل آستانه قانون در تنظیمات"],
                {"metric_key": rule.get("metric_key"), "value": m_val, "threshold": thr},
            )

    # Category 3: Workload Imbalance across Offices
    imbalanced = [o for o in offices if (o.get("workload_imbalance_ratio") or 0) >= 2.0]
    if imbalanced:
        top_o = sorted(imbalanced, key=lambda x: float(x.get("workload_imbalance_ratio") or 0), reverse=True)[0]
        _add(
            "WORKLOAD_IMBALANCE",
            "workload_balance",
            "warning",
            f"دفتر: {top_o.get('office_name')}",
            f"عدم تعادل توزیع بار کاری در «{top_o.get('office_name')}»",
            f"نسبت حداکثر به میانه بار کاری بین کارشناسان این دفتر برابر {top_o.get('workload_imbalance_ratio')} (ضریب جینی: {top_o.get('workload_gini')}) است.",
            ["تخصیص نامتوازن ارجاع‌ها یا تخصص انحصاری برخی کارشناسان روی گام‌های پرتکرار"],
            ["بازتوزیع ارجاعات جاری بین کارشناسان هم‌سمت دفتر"],
            {"office_name": top_o.get("office_name"), "imbalance_ratio": top_o.get("workload_imbalance_ratio"), "gini": top_o.get("workload_gini")},
        )

    # Category 4: Data Quality & Governance Limitations
    if historical_attribution_limited or not dq.get("has_exited_at") or not dq.get("has_deputy") or sla_cov_pct < 70.0:
        notes = []
        if historical_attribution_limited:
            notes.append("سابقه زمانی انتقال پرسنل (org_history) در دوره کامل نیست")
        if not dq.get("has_exited_at"):
            notes.append("ستون زمان خروج از کارتابل در دیتاست موجود نیست")
        if not dq.get("has_deputy"):
            notes.append("ستون معاونت در دیتاست موجود نیست")
        if sla_cov_pct < 70.0:
            notes.append(f"پوشش SLA معتبر تنها {sla_cov_pct}٪ است")
        _add(
            "DATA_GOVERNANCE_LIMITATION",
            "data_quality",
            "info",
            "کیفیت و حاکمیت داده",
            "محدودیت‌های داده مؤثر بر تفسیر شاخص‌ها",
            "؛ ".join(notes) + ".",
            ["نقص متادیتای سازمانی یا ستون‌های زمانی/استاندارد در منبع ورودی"],
            ["تکمیل نگاشت فیلدها یا ثبت تاریخچه انتقال سازمانی در صفحه «تنظیمات شاخص‌ها»"],
            {
                "sla_coverage_pct": sla_cov_pct,
                "has_exited_at": bool(dq.get("has_exited_at")),
                "has_deputy": bool(dq.get("has_deputy")),
                "historical_attribution_limited": historical_attribution_limited,
            },
        )

    return signals
