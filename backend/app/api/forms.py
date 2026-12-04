"""Dynamic Form Builder, Submissions, Per-Form ACL, Exports & BI Sync REST API."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import enforce_permission, get_client_ip, get_current_user
from app.config import settings
from app.core.permissions import permission_resolver
from app.core.validation import validate_form_submission_payload
from app.database import get_db
from app.engines.export_engine import export_to_csv_bytes, export_to_excel_bytes
from app.engines.forms_engine import (
    _sync_form_version_schema,
    _user_org_unit,
    check_form_acl,
    clone_form_version_to_draft,
    create_form_with_version,
    lookup_dataset_options,
    lookup_external_datasource_options,
    publish_form_version,
    record_form_audit,
    save_form_attachment,
    submit_form_entry,
    sync_form_to_bi_dataset,
)
from app.models.forms import (
    FormAuditLog,
    FormDefinition,
    FormField,
    FormPermission,
    FormSection,
    FormSubmission,
    FormSubmissionAttachment,
    FormSubmissionValue,
    FormVersion,
)
from app.models.identity import User

router = APIRouter(prefix="/forms", tags=["Dynamic Form Builder & Data Entry"])


class CreateFormRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=220)
    slug: Optional[str] = Field(default=None, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="عمومی", max_length=96)
    linked_process_id: Optional[str] = None
    linked_step_id: Optional[str] = None
    settings: dict[str, Any] = Field(default_factory=dict)
    sections: Optional[list[dict[str, Any]]] = None
    fields: Optional[list[dict[str, Any]]] = None


class UpdateFormDraftRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=220)
    description: Optional[str] = Field(default=None, max_length=2000)
    category: Optional[str] = Field(default=None, max_length=96)
    linked_process_id: Optional[str] = None
    linked_step_id: Optional[str] = None
    settings: Optional[dict[str, Any]] = None
    changelog: Optional[str] = Field(default=None, max_length=1000)
    sections: list[dict[str, Any]] = Field(default_factory=list)
    fields: list[dict[str, Any]] = Field(default_factory=list)


class PublishFormRequest(BaseModel):
    version_id: Optional[str] = None
    changelog: str = Field(default="", max_length=1000)


class FormPermissionRuleInput(BaseModel):
    subject_type: str = Field(..., pattern="^(user|role|group|org_unit)$")
    subject_id: str = Field(..., min_length=1, max_length=120)
    action: str = Field(..., pattern="^(view|edit|delete|publish|submit|view_submissions|edit_submission|delete_submission|export|manage_permissions)$")
    effect: str = Field(default="allow", pattern="^(allow|deny)$")
    row_scope: str = Field(default="own_only", pattern="^(own_only|org_unit|all)$")


class UpdateFormPermissionsRequest(BaseModel):
    rules: list[FormPermissionRuleInput]


class SubmitFormRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)
    is_draft: bool = False
    version_id: Optional[str] = None


class UpdateSubmissionRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


def _get_org_form(db: Session, org_id: str, form_id: str) -> FormDefinition:
    form = (
        db.query(FormDefinition)
        .filter(
            FormDefinition.id == form_id,
            FormDefinition.organization_id == org_id,
            FormDefinition.is_deleted == False,
        )
        .first()
    )
    if not form:
        raise HTTPException(status_code=404, detail="فرم یافت نشد.")
    return form


def _serialize_version_detail(db: Session, form: FormDefinition, ver: Optional[FormVersion]) -> dict[str, Any]:
    if not ver:
        return {"sections": [], "fields": [], "version": None}
    secs = (
        db.query(FormSection)
        .filter(FormSection.form_version_id == ver.id)
        .order_by(FormSection.order_index)
        .all()
    )
    sec_key_map = {s.id: s.section_key for s in secs}
    flds = (
        db.query(FormField)
        .filter(FormField.form_version_id == ver.id)
        .order_by(FormField.order_index)
        .all()
    )
    return {
        "version": {
            "id": ver.id,
            "version_number": ver.version_number,
            "status": ver.status,
            "is_immutable": ver.is_immutable,
            "changelog": ver.changelog,
            "published_at": ver.published_at,
        },
        "sections": [
            {
                "id": s.id,
                "section_key": s.section_key,
                "title": s.title,
                "description": s.description,
                "page_number": s.page_number,
                "order_index": s.order_index,
                "columns_count": s.columns_count,
                "visibility_rule": s.visibility_rule_json,
            }
            for s in secs
        ],
        "fields": [
            {
                "id": f.id,
                "section_id": f.section_id,
                "section_key": sec_key_map.get(f.section_id or "", ""),
                "field_key": f.field_key,
                "label": f.label,
                "field_type": f.field_type,
                "placeholder": f.placeholder,
                "help_text": f.help_text,
                "default_value": (f.default_value_json or {}).get("value"),
                "is_required": f.is_required,
                "is_readonly": f.is_readonly,
                "is_hidden": f.is_hidden,
                "is_unique": f.is_unique,
                "order_index": f.order_index,
                "width_cols": f.width_cols,
                "options": f.options_json,
                "validation_rules": f.validation_rules_json,
                "visibility_rule": f.visibility_rule_json,
                "required_rule": f.required_rule_json,
                "dependency_rule": f.dependency_rule_json,
                "formula_expression": f.formula_expression,
                "lookup_config": f.lookup_config_json,
            }
            for f in flds
        ],
    }


@router.get("")
def list_forms(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    can_any_global = any(
        permission_resolver.resolve(db, user, "form", "*", act).allowed
        for act in ("view", "submit", "create", "edit", "view_submissions")
    )
    forms = (
        db.query(FormDefinition)
        .filter(
            FormDefinition.organization_id == user.organization_id,
            FormDefinition.is_deleted == False,
        )
        .order_by(FormDefinition.updated_at.desc())
        .all()
    )
    out = []
    for fm in forms:
        can_view, _ = check_form_acl(db, user, fm, "view")
        can_submit, _ = check_form_acl(db, user, fm, "submit")
        if not can_view and not can_submit:
            continue
        can_view_subs, sub_scope = check_form_acl(db, user, fm, "view_submissions")
        can_edit, _ = check_form_acl(db, user, fm, "edit")
        can_delete, _ = check_form_acl(db, user, fm, "delete")
        can_publish, _ = check_form_acl(db, user, fm, "publish")
        can_edit_sub, _ = check_form_acl(db, user, fm, "edit_submission")
        can_del_sub, _ = check_form_acl(db, user, fm, "delete_submission")
        can_export, _ = check_form_acl(db, user, fm, "export")
        sub_count = (
            db.query(FormSubmission)
            .filter(FormSubmission.form_id == fm.id, FormSubmission.is_deleted == False, FormSubmission.status == "submitted")
            .count()
            if can_view_subs
            else 0
        )
        ver = db.query(FormVersion).filter(FormVersion.id == fm.active_version_id).first() if fm.active_version_id else None
        out.append(
            {
                "id": fm.id,
                "slug": fm.slug,
                "title": fm.title,
                "description": fm.description,
                "category": fm.category,
                "status": fm.status,
                "active_version_id": fm.active_version_id,
                "active_version_number": ver.version_number if ver else 1,
                "linked_process_id": fm.linked_process_id,
                "linked_step_id": fm.linked_step_id,
                "linked_dataset_id": fm.linked_dataset_id,
                "submissions_count": sub_count,
                "permissions": {
                    "can_submit": can_submit,
                    "can_view_submissions": can_view_subs,
                    "submission_scope": sub_scope,
                    "can_edit": can_edit,
                    "can_delete": can_delete,
                    "can_publish": can_publish,
                    "can_edit_submission": can_edit_sub,
                    "can_delete_submission": can_del_sub,
                    "can_export": can_export,
                },
                "updated_at": fm.updated_at,
            }
        )
    if not can_any_global and not out:
        enforce_permission(db, user, "form", "*", "view")
    return out


@router.post("")
def create_form(
    body: CreateFormRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "form", "*", "create", ip_address=get_client_ip(request))
    try:
        fm, ver = create_form_with_version(
            db,
            user=user,
            title=body.title,
            slug=body.slug,
            description=body.description,
            category=body.category,
            linked_process_id=body.linked_process_id,
            linked_step_id=body.linked_step_id,
            settings_json=body.settings,
            sections=body.sections,
            fields=body.fields,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_created",
        form_id=fm.id,
        user=user,
        after={"title": fm.title, "slug": fm.slug},
        ip_address=get_client_ip(request),
    )
    return {"form_id": fm.id, "slug": fm.slug, "version_id": ver.id, "version_number": ver.version_number}


@router.get("/{form_id}")
def get_form_detail(
    form_id: str,
    version_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    can_view, _ = check_form_acl(db, user, fm, "view")
    can_submit, _ = check_form_acl(db, user, fm, "submit")
    if not can_view and not can_submit:
        raise HTTPException(status_code=403, detail="دسترسی به این فرم مجاز نیست.")

    can_view_subs, sub_scope = check_form_acl(db, user, fm, "view_submissions")
    can_edit, _ = check_form_acl(db, user, fm, "edit")
    can_delete, _ = check_form_acl(db, user, fm, "delete")
    can_publish, _ = check_form_acl(db, user, fm, "publish")
    can_edit_sub, _ = check_form_acl(db, user, fm, "edit_submission")
    can_del_sub, _ = check_form_acl(db, user, fm, "delete_submission")
    can_export, _ = check_form_acl(db, user, fm, "export")
    can_manage_perms, _ = check_form_acl(db, user, fm, "manage_permissions")

    versions = (
        db.query(FormVersion)
        .filter(FormVersion.form_id == fm.id)
        .order_by(FormVersion.version_number.desc())
        .all()
    )
    target_ver = (
        next((v for v in versions if v.id == version_id), None)
        if version_id
        else (next((v for v in versions if v.id == fm.active_version_id), versions[0] if versions else None))
    )
    schema_detail = _serialize_version_detail(db, fm, target_ver)
    return {
        "form": {
            "id": fm.id,
            "slug": fm.slug,
            "title": fm.title,
            "description": fm.description,
            "category": fm.category,
            "status": fm.status,
            "active_version_id": fm.active_version_id,
            "linked_process_id": fm.linked_process_id,
            "linked_step_id": fm.linked_step_id,
            "linked_dataset_id": fm.linked_dataset_id,
            "settings": fm.settings_json,
        },
        "versions": [
            {
                "id": v.id,
                "version_number": v.version_number,
                "status": v.status,
                "is_immutable": v.is_immutable,
                "changelog": v.changelog,
                "published_at": v.published_at,
            }
            for v in versions
        ],
        "permissions": {
            "can_submit": can_submit,
            "can_view_submissions": can_view_subs,
            "submission_scope": sub_scope,
            "can_edit": can_edit,
            "can_delete": can_delete,
            "can_publish": can_publish,
            "can_edit_submission": can_edit_sub,
            "can_delete_submission": can_del_sub,
            "can_export": can_export,
            "can_manage_permissions": can_manage_perms,
        },
        **schema_detail,
    }


@router.delete("/{form_id}")
def delete_form(
    form_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "delete")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز حذف این فرم را ندارید.")
    fm.is_deleted = True
    fm.deleted_at = datetime.now(timezone.utc)
    db.commit()
    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_deleted",
        form_id=fm.id,
        user=user,
        before={"title": fm.title, "slug": fm.slug},
        ip_address=get_client_ip(request),
    )
    return {"deleted": True, "form_id": fm.id}


@router.put("/{form_id}/draft")
def update_form_draft(
    form_id: str,
    body: UpdateFormDraftRequest,
    request: Request,
    version_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "edit")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز ویرایش این فرم را ندارید.")

    ver = (
        db.query(FormVersion)
        .filter(
            FormVersion.id == (version_id or fm.active_version_id),
            FormVersion.form_id == fm.id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرم یافت نشد.")
    if ver.is_immutable:
        raise HTTPException(status_code=409, detail="نسخه منتشرشده غیرقابل‌تغییر است؛ ابتدا یک پیش‌نویس جدید ایجاد کنید.")

    if body.title is not None:
        fm.title = body.title.strip()
    if body.description is not None:
        fm.description = body.description.strip()
    if body.category is not None:
        fm.category = body.category.strip()
    if body.linked_process_id is not None:
        fm.linked_process_id = body.linked_process_id or None
    if body.linked_step_id is not None:
        fm.linked_step_id = body.linked_step_id or None
    if body.settings is not None:
        fm.settings_json = body.settings
    if body.changelog is not None:
        ver.changelog = body.changelog.strip()

    try:
        _sync_form_version_schema(db, version=ver, sections=body.sections, fields=body.fields)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_draft_updated",
        form_id=fm.id,
        user=user,
        details={"version_number": ver.version_number, "fields_count": len(body.fields)},
        ip_address=get_client_ip(request),
    )
    return {"form_id": fm.id, "version_id": ver.id, "fields_count": len(body.fields)}


@router.post("/{form_id}/publish")
def publish_form(
    form_id: str,
    body: PublishFormRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "publish")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز انتشار فرم را ندارید.")

    ver = (
        db.query(FormVersion)
        .filter(
            FormVersion.id == (body.version_id or fm.active_version_id),
            FormVersion.form_id == fm.id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرم یافت نشد.")
    try:
        pub = publish_form_version(db, form=fm, version=ver, user=user, changelog=body.changelog)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_version_published",
        form_id=fm.id,
        user=user,
        after={"version_number": pub.version_number, "status": "published"},
        ip_address=get_client_ip(request),
    )
    return {"form_id": fm.id, "version_id": pub.id, "version_number": pub.version_number, "status": pub.status}


@router.post("/{form_id}/clone-draft")
def clone_form_draft(
    form_id: str,
    request: Request,
    version_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "edit")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز ویرایش فرم را ندارید.")
    src = (
        db.query(FormVersion)
        .filter(FormVersion.id == (version_id or fm.active_version_id), FormVersion.form_id == fm.id)
        .first()
    )
    if not src:
        raise HTTPException(status_code=404, detail="نسخه مبدا یافت نشد.")
    draft = clone_form_version_to_draft(db, form=fm, source_version=src, user=user)
    fm.active_version_id = draft.id
    db.commit()
    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_draft_cloned",
        form_id=fm.id,
        user=user,
        details={"source_version": src.version_number, "new_version": draft.version_number},
        ip_address=get_client_ip(request),
    )
    return {"version_id": draft.id, "version_number": draft.version_number}


@router.get("/{form_id}/permissions")
def list_form_permissions(
    form_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "manage_permissions")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز مشاهده تنظیمات دسترسی فرم را ندارید.")
    rows = (
        db.query(FormPermission)
        .filter(FormPermission.form_id == fm.id, FormPermission.organization_id == user.organization_id)
        .all()
    )
    return [
        {
            "id": r.id,
            "subject_type": r.subject_type,
            "subject_id": r.subject_id,
            "action": r.action,
            "effect": r.effect,
            "row_scope": r.row_scope,
        }
        for r in rows
    ]


@router.put("/{form_id}/permissions")
def replace_form_permissions(
    form_id: str,
    body: UpdateFormPermissionsRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "manage_permissions")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز تغییر دسترسی‌های فرم را ندارید.")
    before = [
        {"subject_type": r.subject_type, "subject_id": r.subject_id, "action": r.action, "effect": r.effect, "row_scope": r.row_scope}
        for r in db.query(FormPermission).filter(FormPermission.form_id == fm.id).all()
    ]
    db.query(FormPermission).filter(FormPermission.form_id == fm.id).delete()
    db.flush()
    for r in body.rules:
        db.add(
            FormPermission(
                organization_id=user.organization_id,
                form_id=fm.id,
                subject_type=r.subject_type,
                subject_id=r.subject_id,
                action=r.action,
                effect=r.effect,
                row_scope=r.row_scope,
            )
        )
    db.commit()
    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_permissions_updated",
        form_id=fm.id,
        user=user,
        before={"rules": before},
        after={"rules": [x.model_dump() for x in body.rules]},
        ip_address=get_client_ip(request),
    )
    return {"updated_count": len(body.rules)}


@router.get("/{form_id}/lookup/{field_key}")
def lookup_form_field_options(
    form_id: str,
    field_key: str,
    q: str = "",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    can_view, _ = check_form_acl(db, user, fm, "view")
    can_submit, _ = check_form_acl(db, user, fm, "submit")
    if not can_view and not can_submit:
        raise HTTPException(status_code=403, detail="دسترسی مجاز نیست.")
    fld = (
        db.query(FormField)
        .filter(FormField.form_version_id == fm.active_version_id, FormField.field_key == field_key)
        .first()
    )
    if not fld or fld.field_type != "lookup_dataset":
        return []
    cfg = dict(fld.lookup_config_json or {})
    source_type = str(cfg.get("source_type") or ("data_source" if cfg.get("data_source_id") else "dataset"))
    label_col = str(cfg.get("label_column") or "")
    value_col = str(cfg.get("value_column") or label_col)
    if not label_col:
        return []
    if source_type == "data_source":
        ds_src_id = str(cfg.get("data_source_id") or "")
        if not ds_src_id:
            return []
        try:
            return lookup_external_datasource_options(
                db,
                user=user,
                data_source_id=ds_src_id,
                table_name=str(cfg.get("table_name") or ""),
                sql_query=str(cfg.get("sql_query") or ""),
                label_col=label_col,
                value_col=value_col,
                search=q,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"خطا در دریافت گزینه‌ها از پایگاه‌داده آنلاین: {exc}")

    ds_id = str(cfg.get("dataset_id") or "")
    if not ds_id:
        return []
    return lookup_dataset_options(
        db,
        user=user,
        dataset_id=ds_id,
        label_col=label_col,
        value_col=value_col,
        search=q,
    )


@router.post("/{form_id}/submit")
def submit_form(
    form_id: str,
    body: SubmitFormRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "submit")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز ثبت یا ارسال این فرم را ندارید.")
    if fm.status != "published" and not body.is_draft:
        can_edit, _ = check_form_acl(db, user, fm, "edit")
        if not can_edit:
            raise HTTPException(status_code=409, detail="این فرم هنوز منتشر نشده است.")

    ver = (
        db.query(FormVersion)
        .filter(FormVersion.id == (body.version_id or fm.active_version_id), FormVersion.form_id == fm.id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرم یافت نشد.")

    sub, errors = submit_form_entry(
        db,
        form=fm,
        version=ver,
        user=user,
        raw_data=body.data,
        is_draft=body.is_draft,
        ip_address=get_client_ip(request),
    )
    if errors or not sub:
        raise HTTPException(
            status_code=422,
            detail={
                "message": errors[0]["message"] if errors else "اعتبارسنجی فرم ناموفق بود.",
                "errors": errors,
            },
        )
    return {
        "submission_id": sub.id,
        "tracking_code": sub.tracking_code,
        "status": sub.status,
        "submitted_at": sub.submitted_at,
        "linked_process_instance_id": sub.linked_process_instance_id,
        "data": sub.data_json,
    }


def _query_authorized_submissions(
    db: Session,
    user: User,
    fm: FormDefinition,
    *,
    status_filter: Optional[str] = None,
    search: str = "",
    limit: int = 100,
) -> tuple[str, list[FormSubmission]]:
    ok, row_scope = check_form_acl(db, user, fm, "view_submissions")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز مشاهده ثبت‌های ارسالی این فرم را ندارید (فقط دسترسی ثبت فعال است).")
    q = db.query(FormSubmission).filter(
        FormSubmission.organization_id == user.organization_id,
        FormSubmission.form_id == fm.id,
        FormSubmission.is_deleted == False,
    )
    if row_scope == "own_only":
        q = q.filter(FormSubmission.submitted_by == user.id)
    elif row_scope == "org_unit":
        q = q.filter(FormSubmission.submitter_org_unit == _user_org_unit(user))
    if status_filter:
        q = q.filter(FormSubmission.status == status_filter)
    rows = q.order_by(FormSubmission.created_at.desc()).limit(max(1, min(int(limit), 500))).all()
    if search.strip():
        sl = search.strip().lower()
        rows = [
            r
            for r in rows
            if sl in r.tracking_code.lower()
            or any(sl in str(v).lower() for v in (r.data_json or {}).values())
        ]
    return row_scope, rows


@router.get("/{form_id}/submissions")
def list_form_submissions(
    form_id: str,
    status: Optional[str] = None,
    q: str = "",
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    row_scope, rows = _query_authorized_submissions(db, user, fm, status_filter=status, search=q, limit=limit)
    sub_ids = [r.id for r in rows]
    atts = (
        db.query(FormSubmissionAttachment)
        .filter(FormSubmissionAttachment.submission_id.in_(sub_ids), FormSubmissionAttachment.is_deleted == False)
        .all()
        if sub_ids
        else []
    )
    att_by_sub: dict[str, list[dict[str, Any]]] = {}
    for a in atts:
        att_by_sub.setdefault(a.submission_id, []).append(
            {
                "id": a.id,
                "field_key": a.field_key,
                "original_filename": a.original_filename,
                "mime_type": a.mime_type,
                "file_size_bytes": a.file_size_bytes,
            }
        )
    return {
        "row_scope": row_scope,
        "submissions": [
            {
                "id": r.id,
                "form_version_id": r.form_version_id,
                "tracking_code": r.tracking_code,
                "status": r.status,
                "submitted_by": r.submitted_by,
                "submitter_org_unit": r.submitter_org_unit,
                "submitted_at": r.submitted_at,
                "linked_process_instance_id": r.linked_process_instance_id,
                "data": r.data_json,
                "attachments": att_by_sub.get(r.id, []),
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.put("/{form_id}/submissions/{submission_id}")
def update_form_submission(
    form_id: str,
    submission_id: str,
    body: UpdateSubmissionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, row_scope = check_form_acl(db, user, fm, "edit_submission")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز ویرایش ثبت‌های فرم را ندارید.")
    sub = (
        db.query(FormSubmission)
        .filter(
            FormSubmission.id == submission_id,
            FormSubmission.form_id == fm.id,
            FormSubmission.is_deleted == False,
        )
        .first()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="ثبت مورد نظر یافت نشد.")
    if row_scope == "own_only" and sub.submitted_by != user.id:
        raise HTTPException(status_code=403, detail="تنها قادر به ویرایش ثبت‌های خود هستید.")

    fields_rows = db.query(FormField).filter(FormField.form_version_id == sub.form_version_id).all()
    field_dicts = [
        {
            "field_key": f.field_key,
            "label": f.label,
            "field_type": f.field_type,
            "is_required": f.is_required,
            "is_hidden": f.is_hidden,
            "order_index": f.order_index,
            "options_json": f.options_json,
            "validation_rules_json": f.validation_rules_json,
            "visibility_rule_json": f.visibility_rule_json,
            "required_rule_json": f.required_rule_json,
            "formula_expression": f.formula_expression,
        }
        for f in fields_rows
    ]
    normalized, errors = validate_form_submission_payload(field_dicts, body.data, is_draft=(sub.status == "draft"))
    if errors:
        raise HTTPException(status_code=422, detail={"message": errors[0]["message"], "errors": errors})

    before = dict(sub.data_json or {})
    sub.data_json = normalized
    db.query(FormSubmissionValue).filter(FormSubmissionValue.submission_id == sub.id).delete()
    db.flush()
    for f in fields_rows:
        v = normalized.get(f.field_key)
        db.add(
            FormSubmissionValue(
                organization_id=fm.organization_id,
                submission_id=sub.id,
                field_key=f.field_key,
                field_type=f.field_type,
                value_text=str(v) if v is not None else None,
                value_number=float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
            )
        )
    db.commit()
    record_form_audit(
        db,
        organization_id=fm.organization_id,
        action="form_submission_updated",
        form_id=fm.id,
        submission_id=sub.id,
        user=user,
        before=before,
        after=normalized,
        ip_address=get_client_ip(request),
    )
    return {"submission_id": sub.id, "tracking_code": sub.tracking_code, "data": sub.data_json}


@router.delete("/{form_id}/submissions/{submission_id}")
def delete_form_submission(
    form_id: str,
    submission_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, row_scope = check_form_acl(db, user, fm, "delete_submission")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز حذف ثبت‌های فرم را ندارید.")
    sub = (
        db.query(FormSubmission)
        .filter(
            FormSubmission.id == submission_id,
            FormSubmission.form_id == fm.id,
            FormSubmission.is_deleted == False,
        )
        .first()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="ثبت مورد نظر یافت نشد.")
    if row_scope == "own_only" and sub.submitted_by != user.id:
        raise HTTPException(status_code=403, detail="تنها قادر به حذف ثبت‌های خود هستید.")

    sub.is_deleted = True
    sub.deleted_at = datetime.now(timezone.utc)
    db.commit()
    record_form_audit(
        db,
        organization_id=fm.organization_id,
        action="form_submission_deleted",
        form_id=fm.id,
        submission_id=sub.id,
        user=user,
        before={"tracking_code": sub.tracking_code},
        ip_address=get_client_ip(request),
    )
    return {"deleted": True, "submission_id": sub.id}


@router.post("/{form_id}/attachments")
async def upload_form_attachment(
    form_id: str,
    submission_id: str = Form(...),
    field_key: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "submit")
    if not ok:
        raise HTTPException(status_code=403, detail="مجوز ارسال پیوست برای این فرم را ندارید.")
    sub = (
        db.query(FormSubmission)
        .filter(FormSubmission.id == submission_id, FormSubmission.form_id == fm.id, FormSubmission.is_deleted == False)
        .first()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="ثبت مورد نظر یافت نشد.")
    if sub.submitted_by != user.id:
        can_edit_sub, _ = check_form_acl(db, user, fm, "edit_submission")
        if not can_edit_sub:
            raise HTTPException(status_code=403, detail="تنها مالک ثبت یا ویرایشگر مجاز امکان بارگذاری پیوست دارد.")
    raw = await file.read()
    try:
        att = save_form_attachment(
            db,
            organization_id=user.organization_id,
            submission=sub,
            field_key=field_key,
            filename=file.filename or "attachment",
            mime_type=file.content_type or "application/octet-stream",
            raw_bytes=raw,
            user=user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"id": att.id, "original_filename": att.original_filename, "file_size_bytes": att.file_size_bytes}


@router.get("/{form_id}/attachments/{att_id}/download")
def download_form_attachment(
    form_id: str,
    att_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, row_scope = check_form_acl(db, user, fm, "view_submissions")
    att = (
        db.query(FormSubmissionAttachment)
        .filter(FormSubmissionAttachment.id == att_id, FormSubmissionAttachment.organization_id == user.organization_id, FormSubmissionAttachment.is_deleted == False)
        .first()
    )
    if not att:
        raise HTTPException(status_code=404, detail="پیوست یافت نشد.")
    sub = db.query(FormSubmission).filter(FormSubmission.id == att.submission_id, FormSubmission.form_id == fm.id).first()
    if not sub:
        raise HTTPException(status_code=404, detail="ثبت مرتبط یافت نشد.")
    if not ok:
        if sub.submitted_by != user.id:
            raise HTTPException(status_code=403, detail="دسترسی به پیوست مجاز نیست.")
    elif row_scope == "own_only" and sub.submitted_by != user.id:
        raise HTTPException(status_code=403, detail="دسترسی به پیوست مجاز نیست.")

    target = Path(att.storage_path).resolve()
    allowed_root = (Path(settings.DATA_DIR).resolve() / "form_attachments").resolve()
    if not str(target).startswith(str(allowed_root)) or not target.exists():
        raise HTTPException(status_code=404, detail="فایل پیوست در فضای ذخیره‌سازی یافت نشد.")
    return FileResponse(str(target), media_type=att.mime_type, filename=att.original_filename)


@router.get("/{form_id}/export")
def export_form_submissions(
    form_id: str,
    format: str = "xlsx",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok_exp, _ = check_form_acl(db, user, fm, "export")
    if not ok_exp:
        raise HTTPException(status_code=403, detail="مجوز خروجی گرفتن از فرم را ندارید.")
    _, rows = _query_authorized_submissions(db, user, fm, limit=500)
    fields = (
        db.query(FormField)
        .filter(FormField.form_version_id == fm.active_version_id)
        .order_by(FormField.order_index)
        .all()
    )
    cols = ["tracking_code", "status", "submitted_at"] + [f.field_key for f in fields]
    dicts = []
    for r in rows:
        d = {
            "tracking_code": r.tracking_code,
            "status": r.status,
            "submitted_at": r.submitted_at.isoformat() if r.submitted_at else "",
        }
        for f in fields:
            val = (r.data_json or {}).get(f.field_key)
            d[f.field_key] = ", ".join(str(x) for x in val) if isinstance(val, list) else ("" if val is None else str(val))
        dicts.append(d)

    if format.lower() == "csv":
        return Response(
            content=export_to_csv_bytes(cols, dicts),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fm.slug}_submissions.csv"'},
        )
    xlsx = export_to_excel_bytes(fm.title, [{"name": fm.slug[:28], "columns": cols, "rows": dicts}])
    return Response(
        content=xlsx,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fm.slug}_submissions.xlsx"'},
    )


@router.post("/{form_id}/sync-dataset")
def sync_form_dataset_endpoint(
    form_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "edit")
    if not ok:
        enforce_permission(db, user, "dataset", "*", "add", ip_address=get_client_ip(request))
    ds = sync_form_to_bi_dataset(db, form=fm, user=user)
    record_form_audit(
        db,
        organization_id=user.organization_id,
        action="form_synced_to_bi_dataset",
        form_id=fm.id,
        user=user,
        after={"dataset_id": ds.id, "warehouse_table": ds.warehouse_table, "row_count": ds.row_count},
        ip_address=get_client_ip(request),
    )
    return {"dataset_id": ds.id, "name": ds.name, "warehouse_table": ds.warehouse_table, "row_count": ds.row_count}


@router.get("/{form_id}/audit-logs")
def get_form_audit_logs(
    form_id: str,
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fm = _get_org_form(db, user.organization_id, form_id)
    ok, _ = check_form_acl(db, user, fm, "manage_permissions")
    if not ok:
        enforce_permission(db, user, "admin", "*", "view")
    rows = (
        db.query(FormAuditLog)
        .filter(FormAuditLog.organization_id == user.organization_id, FormAuditLog.form_id == fm.id)
        .order_by(FormAuditLog.created_at.desc())
        .limit(max(1, min(int(limit), 300)))
        .all()
    )
    return [
        {
            "id": r.id,
            "action": r.action,
            "username": r.username,
            "submission_id": r.submission_id,
            "before": r.before_json,
            "after": r.after_json,
            "details": r.details_json,
            "created_at": r.created_at,
        }
        for r in rows
    ]
