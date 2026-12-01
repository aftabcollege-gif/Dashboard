"""User Workspace Preferences Persistence API (v1.3)."""

from __future__ import annotations

from typing import Any, Optional
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database import get_db
from app.models.identity import User, UserProfile

router = APIRouter(prefix="/preferences", tags=["User Workspace Preferences"])

DEFAULT_PREFERENCES: dict[str, Any] = {
    "locale": "fa",
    "theme": "light",
    "density": "comfortable",
    "sidebar_collapsed": False,
    "default_landing_route": "/dashboards",
    "abbreviate_numbers": False,
    "saved_filters": {},
    "table_columns": {},
}


class PreferencesPatchRequest(BaseModel):
    locale: Optional[str] = Field(default=None, pattern="^(fa|en)$")
    theme: Optional[str] = Field(default=None, pattern="^(light|dark|system)$")
    density: Optional[str] = Field(default=None, pattern="^(comfortable|compact)$")
    sidebar_collapsed: Optional[bool] = None
    default_landing_route: Optional[str] = Field(default=None, max_length=120)
    abbreviate_numbers: Optional[bool] = None
    saved_filters: Optional[dict[str, Any]] = None
    table_columns: Optional[dict[str, Any]] = None


def _get_or_create_profile(db: Session, user: User) -> UserProfile:
    prof = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not prof:
        prof = UserProfile(user_id=user.id, full_name=user.username, locale="fa")
        db.add(prof)
        db.commit()
        db.refresh(prof)
    return prof


@router.get("")
def get_user_preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    prof = _get_or_create_profile(db, user)
    merged = {**DEFAULT_PREFERENCES, **(prof.preferences_json or {})}
    if prof.locale in ("fa", "en"):
        merged["locale"] = prof.locale
    return merged


@router.put("")
def update_user_preferences(
    body: PreferencesPatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prof = _get_or_create_profile(db, user)
    current = {**DEFAULT_PREFERENCES, **(prof.preferences_json or {})}
    patch = body.model_dump(exclude_none=True)
    for k, v in patch.items():
        current[k] = v
    if body.locale in ("fa", "en"):
        prof.locale = body.locale
    prof.preferences_json = current
    db.commit()
    db.refresh(prof)
    return current
