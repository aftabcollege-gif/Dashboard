from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from sqlalchemy.orm import Session
from app.config import settings
from app.models.org_chart import OrgSecuritySetting

DEFAULT_SESSION_IDLE_TIMEOUT_MINUTES = 120
DEFAULT_SESSION_WARNING_SECONDS = 300


@dataclass(frozen=True)
class EffectiveSessionPolicy:
    idle_timeout_minutes: int
    idle_timeout_seconds: int
    warning_before_seconds: int
    allow_session_extend: bool
    enforce_org_chart_rls: bool
    source: str  # "database" | "default"


def get_effective_session_policy(
    db: Optional[Session],
    organization_id: Optional[str] = None,
) -> EffectiveSessionPolicy:
    default_minutes = int(
        getattr(settings, "SESSION_IDLE_TIMEOUT_MINUTES", DEFAULT_SESSION_IDLE_TIMEOUT_MINUTES)
        or DEFAULT_SESSION_IDLE_TIMEOUT_MINUTES
    )
    default_minutes = max(1, min(10080, default_minutes))
    default_warning = int(
        getattr(settings, "SESSION_WARNING_SECONDS", DEFAULT_SESSION_WARNING_SECONDS)
        or DEFAULT_SESSION_WARNING_SECONDS
    )
    default_warning = max(15, min(3600, default_warning))

    row: Optional[OrgSecuritySetting] = None
    if db is not None and organization_id:
        try:
            row = (
                db.query(OrgSecuritySetting)
                .filter(OrgSecuritySetting.organization_id == organization_id)
                .first()
            )
        except Exception:
            row = None

    if row is not None:
        minutes = max(1, min(10080, int(row.session_idle_timeout_minutes or default_minutes)))
        idle_sec = minutes * 60
        raw_warn = max(15, min(3600, int(row.session_warning_seconds or default_warning)))
        eff_warn = min(raw_warn, max(15, idle_sec // 2)) if idle_sec <= raw_warn else raw_warn
        return EffectiveSessionPolicy(
            idle_timeout_minutes=minutes,
            idle_timeout_seconds=idle_sec,
            warning_before_seconds=eff_warn,
            allow_session_extend=bool(row.allow_session_extend),
            enforce_org_chart_rls=bool(row.enforce_org_chart_rls),
            source="database",
        )

    idle_sec = default_minutes * 60
    eff_warn = min(default_warning, max(15, idle_sec // 2)) if idle_sec <= default_warning else default_warning
    return EffectiveSessionPolicy(
        idle_timeout_minutes=default_minutes,
        idle_timeout_seconds=idle_sec,
        warning_before_seconds=eff_warn,
        allow_session_extend=True,
        enforce_org_chart_rls=False,
        source="default",
    )


def upsert_org_session_policy(
    db: Session,
    organization_id: str,
    *,
    idle_timeout_minutes: Optional[int] = None,
    warning_before_seconds: Optional[int] = None,
    allow_session_extend: Optional[bool] = None,
    enforce_org_chart_rls: Optional[bool] = None,
    updated_by: Optional[str] = None,
) -> OrgSecuritySetting:
    row = (
        db.query(OrgSecuritySetting)
        .filter(OrgSecuritySetting.organization_id == organization_id)
        .first()
    )
    if row is None:
        row = OrgSecuritySetting(
            organization_id=organization_id,
            session_idle_timeout_minutes=DEFAULT_SESSION_IDLE_TIMEOUT_MINUTES,
            session_warning_seconds=DEFAULT_SESSION_WARNING_SECONDS,
            allow_session_extend=True,
            enforce_org_chart_rls=False,
            updated_by=updated_by,
        )
        db.add(row)
        db.flush()

    if idle_timeout_minutes is not None:
        val = int(idle_timeout_minutes)
        if val < 1 or val > 10080:
            raise ValueError("مهلت عدم فعالیت نشست باید بین ۱ تا ۱۰۰۸۰ دقیقه باشد")
        row.session_idle_timeout_minutes = val
    if warning_before_seconds is not None:
        w = int(warning_before_seconds)
        if w < 15 or w > 3600:
            raise ValueError("زمان هشدار پیش از خروج باید بین ۱۵ تا ۳۶۰۰ ثانیه باشد")
        row.session_warning_seconds = w
    if allow_session_extend is not None:
        row.allow_session_extend = bool(allow_session_extend)
    if enforce_org_chart_rls is not None:
        row.enforce_org_chart_rls = bool(enforce_org_chart_rls)
    if updated_by is not None:
        row.updated_by = updated_by
    db.flush()
    return row
