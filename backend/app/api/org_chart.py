from __future__ import annotations

from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import enforce_permission, get_client_ip, get_current_user
from app.core.audit import record_audit
from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.database import get_db
from app.engines.org_chart_engine import (
    build_org_tree_payload,
    fetch_org_source_rows,
    normalize_org_source_mode,
    preview_org_chart_sync,
    resolve_user_org_scope,
    suggest_org_chart_mapping,
    sync_org_chart_from_source,
    validate_org_chart_structure,
)
from app.models.identity import AuditLog, User
from app.models.org_chart import (
    OrgChartAssignment,
    OrgChartSource,
    OrgChartUnit,
)

router = APIRouter(prefix="/org-chart", tags=["Dynamic Organizational Chart & Mandatory Scoping"])


def _invalidate_org_scope_caches(db: Session, org_id: str) -> None:
    permission_resolver.bump_org_versions(db, org_id)
    cache_manager.invalidate_org(org_id)


class PreviewQueryBody(BaseModel):
    source_mode: str = "datasource_query"
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    sql_query: str = ""
    personnel_sql_query: str = ""
    source_table: str = ""
    limit: int = 50


class OrgChartSourceCreate(BaseModel):
    name: str
    source_mode: str = "datasource_query"
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    sql_query: str = ""
    personnel_sql_query: str = ""
    source_table: str = ""
    mapping_json: dict[str, Any] = {}
    enforce_mandatory_scope: bool = True
    is_active: bool = True


class OrgChartSourceUpdate(BaseModel):
    name: Optional[str] = None
    source_mode: Optional[str] = None
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    sql_query: Optional[str] = None
    personnel_sql_query: Optional[str] = None
    source_table: Optional[str] = None
    mapping_json: Optional[dict[str, Any]] = None
    enforce_mandatory_scope: Optional[bool] = None
    is_active: Optional[bool] = None


class ValidateTreeBody(BaseModel):
    units: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    expected_root_unit_id: Optional[str] = None
    allow_multi_assignment: bool = True


class PreviewSyncBody(BaseModel):
    source_id: Optional[str] = None
    source_mode: Optional[str] = None
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    sql_query: str = ""
    personnel_sql_query: str = ""
    source_table: str = ""
    mapping_json: dict[str, Any] = {}
    conflict_policy: str = "preserve_manual"


class OrgUnitCreate(BaseModel):
    external_unit_id: str
    parent_unit_id: Optional[str] = None
    unit_name: str
    unit_level: str = "unit"
    level_order: Optional[int] = None
    dataset_match_values: list[str] = []


class OrgUnitUpdate(BaseModel):
    parent_unit_id: Optional[str] = None
    unit_name: Optional[str] = None
    unit_level: Optional[str] = None
    level_order: Optional[int] = None
    dataset_match_values: Optional[list[str]] = None
    is_active: Optional[bool] = None


class OrgAssignmentCreate(BaseModel):
    unit_id: str
    user_id: Optional[str] = None
    external_person_id: Optional[str] = None
    person_name: str = ""
    username: Optional[str] = None
    position_title: str = ""
    position_role: str = "staff"
    scope_mode: str = "self_only"  # subtree | self_only
    dataset_match_values: list[str] = []
    is_primary: bool = True


class OrgAssignmentUpdate(BaseModel):
    unit_id: Optional[str] = None
    user_id: Optional[str] = None
    person_name: Optional[str] = None
    username: Optional[str] = None
    position_title: Optional[str] = None
    position_role: Optional[str] = None
    scope_mode: Optional[str] = None
    dataset_match_values: Optional[list[str]] = None
    is_primary: Optional[bool] = None
    is_active: Optional[bool] = None


@router.get("/my-scope")
def get_my_org_scope(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_org_scope(db, user)
    return {
        "enforced": scope.enforced,
        "unrestricted": scope.unrestricted,
        "deny_all": scope.deny_all,
        "has_subtree_scope": scope.has_subtree_scope,
        "has_self_only_scope": scope.has_self_only_scope,
        "allowed_unit_ids": sorted(scope.allowed_unit_ids),
        "allowed_unit_names": scope.unit_names_display,
        "allowed_assignee_values": sorted(scope.allowed_assignee_values),
        "scope_hash": scope.scope_hash,
    }


@router.get("/sources")
def list_org_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    rows = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.organization_id == user.organization_id)
        .order_by(OrgChartSource.updated_at.desc())
        .all()
    )
    return {
        "sources": [
            {
                "id": s.id,
                "name": s.name,
                "source_mode": s.source_mode,
                "data_source_id": s.data_source_id,
                "dataset_id": s.dataset_id,
                "sql_query": s.sql_query,
                "personnel_sql_query": s.personnel_sql_query,
                "source_table": s.source_table,
                "mapping_json": s.mapping_json or {},
                "enforce_mandatory_scope": s.enforce_mandatory_scope,
                "is_active": s.is_active,
                "last_synced_at": s.last_synced_at,
                "last_sync_summary": s.last_sync_summary_json or {},
                "last_validation": s.last_validation_json or {},
            }
            for s in rows
        ]
    }


@router.post("/sources/preview-query")
def preview_org_source_query(
    body: PreviewQueryBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    try:
        res = fetch_org_source_rows(
            db,
            user.organization_id,
            source_mode=body.source_mode,
            data_source_id=body.data_source_id,
            dataset_id=body.dataset_id,
            sql_query=body.sql_query,
            source_table=body.source_table,
            limit=max(1, min(int(body.limit or 50), 200)),
        )
        pers_cols: Optional[list[str]] = None
        pers_sample: list[dict[str, Any]] = []
        if body.personnel_sql_query and body.personnel_sql_query.strip():
            pres = fetch_org_source_rows(
                db,
                user.organization_id,
                source_mode=body.source_mode,
                data_source_id=body.data_source_id,
                dataset_id=body.dataset_id,
                sql_query=body.personnel_sql_query,
                limit=max(1, min(int(body.limit or 50), 200)),
            )
            pers_cols = pres.get("columns", [])
            pers_sample = pres.get("rows", [])[:15]
        suggested = suggest_org_chart_mapping(res.get("columns", []), personnel_columns=pers_cols)
        return {
            "columns": res.get("columns", []),
            "sample_rows": res.get("rows", [])[:25],
            "row_count": res.get("row_count", 0),
            "personnel_columns": pers_cols or [],
            "personnel_sample_rows": pers_sample,
            "suggested_mapping": suggested,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"پیش‌نمایش Query چارت سازمانی ناموفق بود: {exc}")


@router.post("/sources")
def create_org_source(
    body: OrgChartSourceCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "add", ip_address=ip)
    src = OrgChartSource(
        organization_id=user.organization_id,
        name=body.name.strip() or "چارت سازمانی اصلی",
        source_mode=normalize_org_source_mode(body.source_mode),
        data_source_id=body.data_source_id or None,
        dataset_id=body.dataset_id or None,
        sql_query=body.sql_query or "",
        personnel_sql_query=body.personnel_sql_query or "",
        source_table=body.source_table or "",
        mapping_json=body.mapping_json or {},
        enforce_mandatory_scope=bool(body.enforce_mandatory_scope),
        is_active=bool(body.is_active),
        created_by=user.id,
    )
    db.add(src)
    db.flush()
    record_audit(
        db,
        user.organization_id,
        "org_chart_source_created",
        "org_chart_source",
        resource_id=src.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        after_state={"name": src.name, "source_mode": src.source_mode},
        commit=False,
    )
    db.commit()
    return {"id": src.id, "name": src.name, "source_mode": src.source_mode}


@router.put("/sources/{source_id}")
def update_org_source(
    source_id: str,
    body: OrgChartSourceUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "edit", ip_address=ip)
    src = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.id == source_id, OrgChartSource.organization_id == user.organization_id)
        .first()
    )
    if not src:
        raise HTTPException(status_code=404, detail="Org chart source not found")
    if body.name is not None:
        src.name = body.name.strip()
    if body.source_mode is not None:
        src.source_mode = normalize_org_source_mode(body.source_mode)
    if body.data_source_id is not None:
        src.data_source_id = body.data_source_id or None
    if body.dataset_id is not None:
        src.dataset_id = body.dataset_id or None
    if body.sql_query is not None:
        src.sql_query = body.sql_query
    if body.personnel_sql_query is not None:
        src.personnel_sql_query = body.personnel_sql_query
    if body.source_table is not None:
        src.source_table = body.source_table
    if body.mapping_json is not None:
        src.mapping_json = body.mapping_json
    if body.enforce_mandatory_scope is not None:
        src.enforce_mandatory_scope = bool(body.enforce_mandatory_scope)
    if body.is_active is not None:
        src.is_active = bool(body.is_active)

    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_source_updated",
        "org_chart_source",
        resource_id=src.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        commit=False,
    )
    db.commit()
    return {"status": "updated", "id": src.id}


@router.delete("/sources/{source_id}")
def delete_org_source(
    source_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "delete", ip_address=ip)
    src = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.id == source_id, OrgChartSource.organization_id == user.organization_id)
        .first()
    )
    if not src:
        raise HTTPException(status_code=404, detail="Org chart source not found")
    db.delete(src)
    _invalidate_org_scope_caches(db, user.organization_id)
    db.commit()
    return {"status": "deleted", "id": source_id}


@router.post("/preview-sync")
def preview_sync_inline(
    body: PreviewSyncBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    if body.source_id:
        src = (
            db.query(OrgChartSource)
            .filter(OrgChartSource.id == body.source_id, OrgChartSource.organization_id == user.organization_id)
            .first()
        )
        if not src:
            raise HTTPException(status_code=404, detail="Org chart source not found")
    else:
        src = OrgChartSource(
            organization_id=user.organization_id,
            name="پیش‌نمایش",
            source_mode=normalize_org_source_mode(body.source_mode or "datasource_query"),
            data_source_id=body.data_source_id or None,
            dataset_id=body.dataset_id or None,
            sql_query=body.sql_query or "",
            personnel_sql_query=body.personnel_sql_query or "",
            source_table=body.source_table or "",
            mapping_json=body.mapping_json or {},
        )
    try:
        return preview_org_chart_sync(
            db,
            user.organization_id,
            src,
            conflict_policy=body.conflict_policy or "preserve_manual",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"پیش‌نمایش همگام‌سازی ناموفق بود: {exc}")


@router.post("/sources/{source_id}/preview-sync")
def preview_sync_for_source(
    source_id: str,
    conflict_policy: str = "preserve_manual",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    src = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.id == source_id, OrgChartSource.organization_id == user.organization_id)
        .first()
    )
    if not src:
        raise HTTPException(status_code=404, detail="Org chart source not found")
    try:
        return preview_org_chart_sync(db, user.organization_id, src, conflict_policy=conflict_policy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"پیش‌نمایش همگام‌سازی ناموفق بود: {exc}")


@router.post("/sources/{source_id}/sync")
def sync_org_source(
    source_id: str,
    request: Request,
    strict: bool = False,
    conflict_policy: str = "preserve_manual",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "edit", ip_address=ip)
    src = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.id == source_id, OrgChartSource.organization_id == user.organization_id)
        .first()
    )
    if not src:
        raise HTTPException(status_code=404, detail="Org chart source not found")
    try:
        res = sync_org_chart_from_source(db, user, src, strict=strict, conflict_policy=conflict_policy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"همگام‌سازی چارت سازمانی ناموفق بود: {exc}")

    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_synced",
        "org_chart_source",
        resource_id=src.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        details=res.get("summary") or {},
    )
    return res


@router.post("/validate")
def validate_org_tree(
    body: ValidateTreeBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    return validate_org_chart_structure(
        body.units,
        body.assignments,
        expected_root_unit_id=body.expected_root_unit_id,
        allow_multi_assignment=body.allow_multi_assignment,
    )


@router.get("/tree")
def get_org_tree(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    payload = build_org_tree_payload(db, user.organization_id)
    org_users = db.query(User).filter(User.organization_id == user.organization_id, User.is_active == True).all()
    payload["system_users"] = [
        {
            "id": u.id,
            "username": u.username,
            "full_name": u.profile.full_name if u.profile else u.username,
            "department": u.profile.department if u.profile else "",
        }
        for u in org_users
    ]
    return payload


def _would_create_cycle(db: Session, org_id: str, unit_id: str, new_parent_id: Optional[str]) -> bool:
    if not new_parent_id:
        return False
    if new_parent_id == unit_id:
        return True
    units = {
        u.id: u.parent_unit_id
        for u in db.query(OrgChartUnit).filter(OrgChartUnit.organization_id == org_id, OrgChartUnit.is_active == True).all()
    }
    curr: Optional[str] = new_parent_id
    visited: set[str] = set()
    while curr and curr in units:
        if curr == unit_id:
            return True
        if curr in visited:
            break
        visited.add(curr)
        curr = units.get(curr)
    return False


@router.post("/units")
def create_org_unit(
    body: OrgUnitCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "add", ip_address=ip)
    ext_id = body.external_unit_id.strip()
    uname = body.unit_name.strip()
    if not ext_id or not uname:
        raise HTTPException(status_code=400, detail="شناسه واحد و نام واحد الزامی هستند.")
    dup = (
        db.query(OrgChartUnit)
        .filter(
            OrgChartUnit.organization_id == user.organization_id,
            OrgChartUnit.external_unit_id == ext_id,
            OrgChartUnit.is_active == True,
        )
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail=f"شناسه واحد «{ext_id}» تکراری است.")

    parent_obj: Optional[OrgChartUnit] = None
    if body.parent_unit_id:
        parent_obj = (
            db.query(OrgChartUnit)
            .filter(OrgChartUnit.id == body.parent_unit_id, OrgChartUnit.organization_id == user.organization_id)
            .first()
        )
        if not parent_obj:
            raise HTTPException(status_code=400, detail="واحد والد انتخاب‌شده نامعتبر است.")

    lvl_order = body.level_order if body.level_order is not None else ((parent_obj.level_order + 1) if parent_obj else 0)
    match_vals = list(dict.fromkeys([v.strip() for v in [uname, ext_id, *(body.dataset_match_values or [])] if v and v.strip()]))

    # Re-activate soft-deleted matching external_unit_id if present
    soft_old = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.organization_id == user.organization_id, OrgChartUnit.external_unit_id == ext_id)
        .first()
    )
    if soft_old:
        soft_old.parent_unit_id = parent_obj.id if parent_obj else None
        soft_old.parent_external_id = parent_obj.external_unit_id if parent_obj else None
        soft_old.unit_name = uname
        soft_old.unit_level = body.unit_level.strip() or "unit"
        soft_old.level_order = lvl_order
        soft_old.dataset_match_values_json = match_vals
        soft_old.is_active = True
        unit = soft_old
    else:
        unit = OrgChartUnit(
            organization_id=user.organization_id,
            external_unit_id=ext_id,
            parent_unit_id=parent_obj.id if parent_obj else None,
            parent_external_id=parent_obj.external_unit_id if parent_obj else None,
            unit_name=uname,
            unit_level=body.unit_level.strip() or "unit",
            level_order=lvl_order,
            dataset_match_values_json=match_vals,
            metadata_json={"manual_created": True},
            is_active=True,
        )
        db.add(unit)
        db.flush()

    _invalidate_org_scope_caches(db, user.organization_id)
    db.commit()
    return {"id": unit.id, "external_unit_id": unit.external_unit_id, "unit_name": unit.unit_name}


@router.put("/units/{unit_id}")
def update_org_unit(
    unit_id: str,
    body: OrgUnitUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "edit", ip_address=ip)
    unit = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.id == unit_id, OrgChartUnit.organization_id == user.organization_id)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=404, detail="Org chart unit not found")

    if body.parent_unit_id is not None:
        new_pid = body.parent_unit_id or None
        if new_pid:
            pobj = (
                db.query(OrgChartUnit)
                .filter(OrgChartUnit.id == new_pid, OrgChartUnit.organization_id == user.organization_id, OrgChartUnit.is_active == True)
                .first()
            )
            if not pobj:
                raise HTTPException(status_code=400, detail="واحد والد نامعتبر است.")
            if _would_create_cycle(db, user.organization_id, unit.id, pobj.id):
                raise HTTPException(status_code=400, detail="تغییر والد موجب ایجاد حلقه در درخت سازمانی می‌شود.")
            unit.parent_unit_id = pobj.id
            unit.parent_external_id = pobj.external_unit_id
        else:
            unit.parent_unit_id = None
            unit.parent_external_id = None

    if body.unit_name is not None:
        unit.unit_name = body.unit_name.strip()
    if body.unit_level is not None:
        unit.unit_level = body.unit_level.strip()
    if body.level_order is not None:
        unit.level_order = int(body.level_order)
    if body.dataset_match_values is not None:
        unit.dataset_match_values_json = [v.strip() for v in body.dataset_match_values if v and v.strip()]
    if body.is_active is not None:
        unit.is_active = bool(body.is_active)

    unit.metadata_json = {**(unit.metadata_json or {}), "manual_edited": True}
    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_unit_updated",
        "org_chart_unit",
        resource_id=unit.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        after_state={"unit_name": unit.unit_name, "parent_unit_id": unit.parent_unit_id, "unit_level": unit.unit_level},
        commit=False,
    )
    db.commit()
    return {"status": "updated", "id": unit.id}


@router.delete("/units/{unit_id}")
def delete_org_unit(
    unit_id: str,
    request: Request,
    child_policy: str = "reparent_to_parent",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "delete", ip_address=ip)
    unit = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.id == unit_id, OrgChartUnit.organization_id == user.organization_id)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=404, detail="Org chart unit not found")

    direct_children = (
        db.query(OrgChartUnit)
        .filter(
            OrgChartUnit.organization_id == user.organization_id,
            OrgChartUnit.parent_unit_id == unit.id,
            OrgChartUnit.is_active == True,
        )
        .all()
    )

    if child_policy == "block_if_children" and direct_children:
        raise HTTPException(
            status_code=400,
            detail=f"این واحد دارای {len(direct_children)} زیرمجموعه فعال است. ابتدا زیرمجموعه‌ها را منتقل کنید یا سیاست انتقال/حذف کل زیردرخت را انتخاب نمایید.",
        )

    deleted_subtree_ids: list[str] = [unit.id]
    if child_policy == "delete_subtree":
        # Collect entire subtree via safe BFS
        all_org_units = db.query(OrgChartUnit).filter(OrgChartUnit.organization_id == user.organization_id).all()
        by_parent: dict[str, list[OrgChartUnit]] = {}
        for ou in all_org_units:
            if ou.parent_unit_id:
                by_parent.setdefault(ou.parent_unit_id, []).append(ou)
        queue = [unit.id]
        visited: set[str] = set()
        while queue:
            cid = queue.pop(0)
            if cid in visited:
                continue
            visited.add(cid)
            for ch in by_parent.get(cid, []):
                if ch.id not in visited:
                    deleted_subtree_ids.append(ch.id)
                    queue.append(ch.id)
        db.query(OrgChartAssignment).filter(
            OrgChartAssignment.organization_id == user.organization_id,
            OrgChartAssignment.unit_id.in_(deleted_subtree_ids),
        ).delete(synchronize_session=False)
        for sid in reversed(deleted_subtree_ids):
            if sid != unit.id:
                db.query(OrgChartUnit).filter(OrgChartUnit.id == sid).delete(synchronize_session=False)
    else:
        # Promote direct children to this unit's parent to avoid accidental orphans
        db.query(OrgChartUnit).filter(
            OrgChartUnit.organization_id == user.organization_id,
            OrgChartUnit.parent_unit_id == unit.id,
        ).update(
            {"parent_unit_id": unit.parent_unit_id, "parent_external_id": unit.parent_external_id},
            synchronize_session=False,
        )
        if unit.parent_unit_id:
            db.query(OrgChartAssignment).filter(
                OrgChartAssignment.organization_id == user.organization_id,
                OrgChartAssignment.unit_id == unit.id,
            ).update({"unit_id": unit.parent_unit_id}, synchronize_session=False)

    uname_snap = unit.unit_name
    db.delete(unit)
    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_unit_deleted",
        "org_chart_unit",
        resource_id=unit_id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        before_state={"unit_name": uname_snap, "child_policy": child_policy, "affected_units": len(deleted_subtree_ids)},
        commit=False,
    )
    db.commit()
    return {"status": "deleted", "id": unit_id, "child_policy": child_policy, "affected_units": len(deleted_subtree_ids)}


@router.post("/assignments")
def create_org_assignment(
    body: OrgAssignmentCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "add", ip_address=ip)
    unit = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.id == body.unit_id, OrgChartUnit.organization_id == user.organization_id, OrgChartUnit.is_active == True)
        .first()
    )
    if not unit:
        raise HTTPException(status_code=400, detail="واحد سازمانی معتبر یافت نشد.")
    target_user: Optional[User] = None
    if body.user_id:
        target_user = (
            db.query(User)
            .filter(User.id == body.user_id, User.organization_id == user.organization_id)
            .first()
        )
        if not target_user:
            raise HTTPException(status_code=400, detail="کاربر سیستم انتخاب‌شده یافت نشد.")

    pname = body.person_name.strip() or (target_user.profile.full_name if (target_user and target_user.profile) else (target_user.username if target_user else ""))
    puname = (body.username or "").strip() or (target_user.username if target_user else None)
    if not pname and not puname:
        raise HTTPException(status_code=400, detail="نام شخص یا انتخاب کاربر سیستم الزامی است.")

    scope_mode = body.scope_mode if body.scope_mode in ("subtree", "self_only") else "self_only"
    match_vals = list(dict.fromkeys([v.strip() for v in [pname, puname or "", *(body.dataset_match_values or [])] if v and v.strip()]))

    asg = OrgChartAssignment(
        organization_id=user.organization_id,
        unit_id=unit.id,
        user_id=target_user.id if target_user else None,
        external_person_id=body.external_person_id or None,
        person_name=pname,
        username=puname,
        position_title=body.position_title.strip(),
        position_role=body.position_role.strip() or "staff",
        scope_mode=scope_mode,
        dataset_match_values_json=match_vals,
        is_primary=bool(body.is_primary),
        is_active=True,
        metadata_json={"manual_created": True, "manual_scope_override": True},
    )
    db.add(asg)
    db.flush()
    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_assignment_created",
        "org_chart_assignment",
        resource_id=asg.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        after_state={"unit_name": unit.unit_name, "person_name": asg.person_name, "scope_mode": asg.scope_mode},
        commit=False,
    )
    db.commit()
    return {"id": asg.id, "unit_id": asg.unit_id, "user_id": asg.user_id, "scope_mode": asg.scope_mode}


@router.put("/assignments/{assignment_id}")
def update_org_assignment(
    assignment_id: str,
    body: OrgAssignmentUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "edit", ip_address=ip)
    asg = (
        db.query(OrgChartAssignment)
        .filter(OrgChartAssignment.id == assignment_id, OrgChartAssignment.organization_id == user.organization_id)
        .first()
    )
    if not asg:
        raise HTTPException(status_code=404, detail="Org chart assignment not found")

    if body.unit_id is not None:
        u = (
            db.query(OrgChartUnit)
            .filter(OrgChartUnit.id == body.unit_id, OrgChartUnit.organization_id == user.organization_id, OrgChartUnit.is_active == True)
            .first()
        )
        if not u:
            raise HTTPException(status_code=400, detail="واحد سازمانی نامعتبر است.")
        asg.unit_id = u.id
    if body.user_id is not None:
        if body.user_id:
            tu = db.query(User).filter(User.id == body.user_id, User.organization_id == user.organization_id).first()
            if not tu:
                raise HTTPException(status_code=400, detail="کاربر سیستم نامعتبر است.")
            asg.user_id = tu.id
            if not body.username and not asg.username:
                asg.username = tu.username
        else:
            asg.user_id = None
    if body.person_name is not None:
        asg.person_name = body.person_name.strip()
    if body.username is not None:
        asg.username = body.username.strip() or None
    if body.position_title is not None:
        asg.position_title = body.position_title.strip()
    if body.position_role is not None:
        asg.position_role = body.position_role.strip()
    if body.scope_mode is not None:
        if body.scope_mode not in ("subtree", "self_only"):
            raise HTTPException(status_code=400, detail="scope_mode must be subtree or self_only")
        asg.scope_mode = body.scope_mode
        asg.metadata_json = {**(asg.metadata_json or {}), "manual_scope_override": True}
    if body.dataset_match_values is not None:
        asg.dataset_match_values_json = [v.strip() for v in body.dataset_match_values if v and v.strip()]
    if body.is_primary is not None:
        asg.is_primary = bool(body.is_primary)
    if body.is_active is not None:
        asg.is_active = bool(body.is_active)

    asg.metadata_json = {**(asg.metadata_json or {}), "manual_edited": True}
    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_assignment_updated",
        "org_chart_assignment",
        resource_id=asg.id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        after_state={"unit_id": asg.unit_id, "person_name": asg.person_name, "scope_mode": asg.scope_mode},
        commit=False,
    )
    db.commit()
    return {"status": "updated", "id": asg.id}


@router.delete("/assignments/{assignment_id}")
def delete_org_assignment(
    assignment_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_permission(db, user, "admin", "*", "delete", ip_address=ip)
    asg = (
        db.query(OrgChartAssignment)
        .filter(OrgChartAssignment.id == assignment_id, OrgChartAssignment.organization_id == user.organization_id)
        .first()
    )
    if not asg:
        raise HTTPException(status_code=404, detail="Org chart assignment not found")
    pname = asg.person_name
    db.delete(asg)
    _invalidate_org_scope_caches(db, user.organization_id)
    record_audit(
        db,
        user.organization_id,
        "org_chart_assignment_deleted",
        "org_chart_assignment",
        resource_id=assignment_id,
        user_id=user.id,
        username=user.username,
        ip_address=ip,
        before_state={"person_name": pname},
        commit=False,
    )
    db.commit()
    return {"status": "deleted", "id": assignment_id}


@router.get("/audit-history")
def get_org_chart_audit_history(
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    bounded = max(1, min(int(limit or 100), 300))
    rows = (
        db.query(AuditLog)
        .filter(
            AuditLog.organization_id == user.organization_id,
            AuditLog.resource_type.in_(["org_chart_source", "org_chart_unit", "org_chart_assignment", "session_security_policy"]),
        )
        .order_by(AuditLog.created_at.desc())
        .limit(bounded)
        .all()
    )
    return {
        "logs": [
            {
                "id": r.id,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "username": r.username,
                "status": r.status,
                "ip_address": r.ip_address,
                "before": r.before_json,
                "after": r.after_json,
                "details": r.details_json,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }
