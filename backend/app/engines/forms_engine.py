"""Dynamic Form Builder, Submission Validation, Process Linkage & DuckDB BI Sync Engine."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from sqlalchemy.orm import Session

from app.config import settings
from app.core.permissions import PermissionResolver
from app.core.rls_cls import build_data_security_context, build_security_cte_sql, is_safe_column_ident
from app.core.security import decrypt_secret
from app.core.tenant import get_data_source_for_org
from app.core.validation import (
    FIELD_KEY_RE,
    SLUG_RE,
    parse_flexible_date,
    validate_form_submission_payload,
    validate_formula_ast_only,
)
from app.engines.connectors import DataConnectorEngine, validate_readonly_sql
from app.engines.warehouse import sanitize_identifier, warehouse
from app.models.common import gen_uuid
from app.models.data import DataSource, DataSourceCredential, Dataset, DatasetField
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
from app.models.identity import GroupMember, User, UserRole
from app.models.process_bpm import (
    ProcessActivity,
    ProcessDefinition,
    ProcessInstance,
    ProcessInstanceEvent,
)

SUPPORTED_FORM_FIELD_TYPES = {
    "short_text",
    "long_text",
    "number",
    "decimal",
    "currency",
    "percent",
    "date",
    "jalali_date",
    "time",
    "datetime",
    "select",
    "multiselect",
    "radio",
    "checkbox",
    "switch",
    "file",
    "signature",
    "email",
    "phone",
    "url",
    "national_id",
    "rating",
    "slider",
    "computed",
    "lookup_dataset",
}

MAX_FORM_ATTACHMENT_BYTES = 15 * 1024 * 1024
ALLOWED_ATT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx", ".txt"}


def record_form_audit(
    db: Session,
    *,
    organization_id: str,
    action: str,
    form_id: Optional[str] = None,
    submission_id: Optional[str] = None,
    user: Optional[User] = None,
    before: Optional[dict[str, Any]] = None,
    after: Optional[dict[str, Any]] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> None:
    db.add(
        FormAuditLog(
            organization_id=organization_id,
            form_id=form_id,
            submission_id=submission_id,
            user_id=user.id if user else None,
            username=user.username if user else None,
            action=action,
            status="success",
            before_json=before,
            after_json=after,
            details_json=details or {},
            ip_address=ip_address,
        )
    )
    db.commit()


def _user_org_unit(user: User) -> str:
    prof = getattr(user, "profile", None)
    return str((prof.department if prof and prof.department else (prof.org_unit if prof and prof.org_unit else "")) or "")


def _user_full_name(user: User) -> str:
    prof = getattr(user, "profile", None)
    return str((prof.full_name if prof and prof.full_name else user.username) or user.username)


def _user_subject_ids(db: Session, user: User) -> dict[str, set[str]]:
    role_ids = {r.role_id for r in db.query(UserRole).filter(UserRole.user_id == user.id).all()}
    group_ids = {g.group_id for g in db.query(GroupMember).filter(GroupMember.user_id == user.id).all()}
    org_unit = _user_org_unit(user)
    return {
        "user": {user.id},
        "role": role_ids,
        "group": group_ids,
        "org_unit": {org_unit} if org_unit else set(),
    }


def check_form_acl(
    db: Session,
    user: User,
    form: FormDefinition,
    action: str,
) -> tuple[bool, str]:
    """Evaluates per-form ACL + global RBAC; strictly separates submit vs view_submissions."""
    resolver = PermissionResolver()
    ctx = resolver._get_user_context(db, user)
    if ctx.get("is_super_admin"):
        return True, "all"

    # Global RBAC baseline
    global_dec = resolver.resolve(db, user, "form", form.id, action)
    perms = (
        db.query(FormPermission)
        .filter(
            FormPermission.organization_id == user.organization_id,
            FormPermission.form_id == form.id,
            FormPermission.action == action,
        )
        .all()
    )
    if not perms:
        if form.created_by == user.id:
            return True, "all"
        if not global_dec.allowed:
            return False, "none"
        # Default safe row scope for view_submissions if no per-form ACL overrides exist
        if action == "view_submissions":
            admin_dec = resolver.resolve(db, user, "form", form.id, "manage_permissions")
            return True, "all" if admin_dec.allowed else "own_only"
        return True, "own_only"

    subs = _user_subject_ids(db, user)
    matching = [p for p in perms if p.subject_id in subs.get(p.subject_type, set())]
    if any(p.effect == "deny" for p in matching):
        return False, "none"
    allows = [p for p in matching if p.effect == "allow"]
    if allows:
        scopes = [a.row_scope for a in allows]
        if "all" in scopes:
            return True, "all"
        if "org_unit" in scopes:
            return True, "org_unit"
        return True, "own_only"
    if form.created_by == user.id:
        return True, "all"
    return False, "none"


def _sync_form_version_schema(
    db: Session,
    *,
    version: FormVersion,
    sections: list[dict[str, Any]],
    fields: list[dict[str, Any]],
) -> None:
    if version.is_immutable:
        raise ValueError("نسخه منتشرشده فرم غیرقابل‌تغییر (Immutable) است.")

    db.query(FormField).filter(FormField.form_version_id == version.id).delete()
    db.query(FormSection).filter(FormSection.form_version_id == version.id).delete()
    db.flush()

    section_id_by_key: dict[str, str] = {}
    for idx, sec in enumerate(sections):
        skey = re.sub(r"[^A-Za-z0-9_\-]", "_", str(sec.get("section_key") or f"sec_{idx + 1}"))[:96]
        s_obj = FormSection(
            organization_id=version.organization_id,
            form_version_id=version.id,
            section_key=skey,
            title=str(sec.get("title") or f"بخش {idx + 1}")[:200],
            description=str(sec.get("description") or ""),
            page_number=max(1, int(sec.get("page_number") or 1)),
            order_index=int(sec.get("order_index", idx)),
            columns_count=max(1, min(4, int(sec.get("columns_count") or 2))),
            visibility_rule_json=sec.get("visibility_rule") or sec.get("visibility_rule_json") or {},
        )
        db.add(s_obj)
        db.flush()
        section_id_by_key[skey] = s_obj.id

    seen_keys: set[str] = set()
    numeric_keys: set[str] = set()
    for f in fields:
        fk = str(f.get("field_key") or "").strip()
        if not FIELD_KEY_RE.match(fk):
            raise ValueError(f"کلید فیلد «{fk}» باید با حرف انگلیسی شروع شود و فقط شامل حروف/اعداد/زیرخط باشد.")
        if fk in seen_keys:
            raise ValueError(f"کلید فیلد تکراری است: {fk}")
        seen_keys.add(fk)
        ftype = str(f.get("field_type") or "short_text")
        if ftype not in SUPPORTED_FORM_FIELD_TYPES:
            raise ValueError(f"نوع فیلد پشتیبانی نمی‌شود: {ftype}")
        if ftype in ("number", "decimal", "currency", "percent", "rating", "slider"):
            numeric_keys.add(fk)

    for idx, f in enumerate(fields):
        fk = str(f["field_key"]).strip()
        ftype = str(f.get("field_type") or "short_text")
        formula = str(f.get("formula_expression") or "").strip()
        if ftype == "computed" and formula:
            ok, err_msg, _ = validate_formula_ast_only(formula, allowed_vars=numeric_keys | seen_keys)
            if not ok:
                raise ValueError(f"فرمول فیلد «{fk}» نامعتبر است: {err_msg}")
        sec_key = str(f.get("section_key") or "")
        sec_id = f.get("section_id") or section_id_by_key.get(sec_key)
        db.add(
            FormField(
                organization_id=version.organization_id,
                form_version_id=version.id,
                section_id=sec_id,
                field_key=fk,
                label=str(f.get("label") or fk)[:220],
                field_type=ftype,
                placeholder=str(f.get("placeholder") or "")[:240],
                help_text=str(f.get("help_text") or ""),
                default_value_json={"value": f.get("default_value")} if "default_value" in f else (f.get("default_value_json") or {}),
                is_required=bool(f.get("is_required", False)),
                is_readonly=bool(f.get("is_readonly", False)),
                is_hidden=bool(f.get("is_hidden", False)),
                is_unique=bool(f.get("is_unique", False)),
                order_index=int(f.get("order_index", idx)),
                width_cols=max(1, min(4, int(f.get("width_cols") or 1))),
                options_json=list(f.get("options") or f.get("options_json") or []),
                validation_rules_json=dict(f.get("validation_rules") or f.get("validation_rules_json") or {}),
                visibility_rule_json=dict(f.get("visibility_rule") or f.get("visibility_rule_json") or {}),
                required_rule_json=dict(f.get("required_rule") or f.get("required_rule_json") or {}),
                dependency_rule_json=dict(f.get("dependency_rule") or f.get("dependency_rule_json") or {}),
                formula_expression=formula,
                lookup_config_json=dict(f.get("lookup_config") or f.get("lookup_config_json") or {}),
            )
        )

    version.schema_json = {"sections": sections, "fields": fields}
    db.commit()


def create_form_with_version(
    db: Session,
    *,
    user: User,
    title: str,
    slug: Optional[str] = None,
    description: str = "",
    category: str = "عمومی",
    linked_process_id: Optional[str] = None,
    linked_step_id: Optional[str] = None,
    settings_json: Optional[dict[str, Any]] = None,
    sections: Optional[list[dict[str, Any]]] = None,
    fields: Optional[list[dict[str, Any]]] = None,
) -> tuple[FormDefinition, FormVersion]:
    clean_slug = re.sub(r"[^a-z0-9_\-]", "-", (slug or f"form-{gen_uuid()[:8]}").lower()).strip("-")
    if not SLUG_RE.match(clean_slug):
        clean_slug = f"form-{gen_uuid()[:8]}"
    exists = (
        db.query(FormDefinition)
        .filter(FormDefinition.organization_id == user.organization_id, FormDefinition.slug == clean_slug)
        .first()
    )
    if exists:
        clean_slug = f"{clean_slug[:80]}-{gen_uuid()[:4]}"

    form = FormDefinition(
        organization_id=user.organization_id,
        slug=clean_slug,
        title=title.strip(),
        description=description.strip(),
        category=category.strip() or "عمومی",
        status="draft",
        linked_process_id=linked_process_id,
        linked_step_id=linked_step_id,
        settings_json=settings_json or {"prevent_duplicates": False, "allow_draft": True},
        created_by=user.id,
    )
    db.add(form)
    db.flush()

    ver = FormVersion(
        organization_id=user.organization_id,
        form_id=form.id,
        version_number=1,
        status="draft",
        is_immutable=False,
        changelog="نسخه اولیه فرم",
        created_by=user.id,
    )
    db.add(ver)
    db.flush()
    form.active_version_id = ver.id

    secs = sections if sections is not None else [{"section_key": "sec_main", "title": "اطلاعات پایه", "page_number": 1, "columns_count": 2}]
    flds = fields if fields is not None else [
        {"field_key": "requester_name", "label": "نام درخواست‌کننده", "field_type": "short_text", "section_key": "sec_main", "is_required": True, "order_index": 0},
        {"field_key": "request_date", "label": "تاریخ ثبت", "field_type": "jalali_date", "section_key": "sec_main", "is_required": True, "order_index": 1},
    ]
    _sync_form_version_schema(db, version=ver, sections=secs, fields=flds)
    db.refresh(form)
    db.refresh(ver)
    return form, ver


def publish_form_version(
    db: Session,
    *,
    form: FormDefinition,
    version: FormVersion,
    user: User,
    changelog: str = "",
) -> FormVersion:
    fields_cnt = db.query(FormField).filter(FormField.form_version_id == version.id).count()
    if fields_cnt == 0:
        raise ValueError("فرم پیش از انتشار باید حداقل یک فیلد داشته باشد.")

    prev = (
        db.query(FormVersion)
        .filter(FormVersion.form_id == form.id, FormVersion.status == "published", FormVersion.id != version.id)
        .all()
    )
    for pv in prev:
        pv.status = "archived"

    version.status = "published"
    version.is_immutable = True
    version.published_by = user.id
    version.published_at = datetime.now(timezone.utc)
    if changelog:
        version.changelog = changelog.strip()

    form.status = "published"
    form.active_version_id = version.id
    db.commit()
    db.refresh(version)
    return version


def clone_form_version_to_draft(
    db: Session,
    *,
    form: FormDefinition,
    source_version: FormVersion,
    user: User,
) -> FormVersion:
    max_v = (
        db.query(FormVersion)
        .filter(FormVersion.form_id == form.id)
        .order_by(FormVersion.version_number.desc())
        .first()
    )
    next_num = (max_v.version_number if max_v else 0) + 1
    draft = FormVersion(
        organization_id=form.organization_id,
        form_id=form.id,
        version_number=next_num,
        status="draft",
        is_immutable=False,
        changelog=f"نسخه پیش‌نویس مبتنی بر v{source_version.version_number}",
        created_by=user.id,
    )
    db.add(draft)
    db.flush()

    secs = [
        {
            "section_key": s.section_key,
            "title": s.title,
            "description": s.description,
            "page_number": s.page_number,
            "order_index": s.order_index,
            "columns_count": s.columns_count,
            "visibility_rule": s.visibility_rule_json,
        }
        for s in db.query(FormSection).filter(FormSection.form_version_id == source_version.id).order_by(FormSection.order_index).all()
    ]
    sec_key_by_id = {
        s.id: s.section_key
        for s in db.query(FormSection).filter(FormSection.form_version_id == source_version.id).all()
    }
    flds = [
        {
            "field_key": f.field_key,
            "label": f.label,
            "field_type": f.field_type,
            "section_key": sec_key_by_id.get(f.section_id or "", ""),
            "placeholder": f.placeholder,
            "help_text": f.help_text,
            "default_value_json": f.default_value_json,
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
        for f in db.query(FormField).filter(FormField.form_version_id == source_version.id).order_by(FormField.order_index).all()
    ]
    _sync_form_version_schema(db, version=draft, sections=secs, fields=flds)
    db.refresh(draft)
    return draft


def submit_form_entry(
    db: Session,
    *,
    form: FormDefinition,
    version: FormVersion,
    user: User,
    raw_data: dict[str, Any],
    is_draft: bool = False,
    ip_address: Optional[str] = None,
) -> tuple[Optional[FormSubmission], list[dict[str, str]]]:
    fields_rows = (
        db.query(FormField)
        .filter(FormField.form_version_id == version.id)
        .order_by(FormField.order_index)
        .all()
    )
    field_dicts = [
        {
            "field_key": f.field_key,
            "label": f.label,
            "field_type": f.field_type,
            "is_required": f.is_required,
            "is_hidden": f.is_hidden,
            "is_unique": f.is_unique,
            "order_index": f.order_index,
            "options_json": f.options_json,
            "validation_rules_json": f.validation_rules_json,
            "visibility_rule_json": f.visibility_rule_json,
            "required_rule_json": f.required_rule_json,
            "formula_expression": f.formula_expression,
        }
        for f in fields_rows
    ]

    normalized, errors = validate_form_submission_payload(field_dicts, raw_data, is_draft=is_draft)
    if errors:
        return None, errors

    # Check unique fields
    if not is_draft:
        for f in fields_rows:
            if f.is_unique and normalized.get(f.field_key) not in (None, ""):
                val_str = str(normalized[f.field_key])
                dup = (
                    db.query(FormSubmissionValue)
                    .join(FormSubmission, FormSubmission.id == FormSubmissionValue.submission_id)
                    .filter(
                        FormSubmission.form_id == form.id,
                        FormSubmission.is_deleted == False,
                        FormSubmission.status == "submitted",
                        FormSubmissionValue.field_key == f.field_key,
                        FormSubmissionValue.value_text == val_str,
                    )
                    .first()
                )
                if dup:
                    return None, [
                        {
                            "field": f.field_key,
                            "code": "duplicate_unique",
                            "message": f"مقدار واردشده برای «{f.label}» تکراری است و قبلاً ثبت شده است.",
                            "message_en": f"Duplicate value for unique field {f.label}.",
                        }
                    ]

    # Duplicate submission prevention by canonical payload signature
    import json

    sig = hashlib.sha256(
        json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    if not is_draft and (form.settings_json or {}).get("prevent_duplicates"):
        existing_dup = (
            db.query(FormSubmission)
            .filter(
                FormSubmission.form_id == form.id,
                FormSubmission.dedup_signature == sig,
                FormSubmission.status == "submitted",
                FormSubmission.is_deleted == False,
            )
            .first()
        )
        if existing_dup:
            return None, [
                {
                    "field": "__form__",
                    "code": "duplicate_submission",
                    "message": f"این فرم قبلاً با کد رهگیری {existing_dup.tracking_code} ثبت شده است.",
                    "message_en": f"Duplicate submission ({existing_dup.tracking_code}).",
                }
            ]

    now = datetime.now(timezone.utc)
    tracking = f"FRM-{now.strftime('%y%m')}-{gen_uuid()[:8].upper()}"
    org_unit = _user_org_unit(user)
    sub = FormSubmission(
        organization_id=form.organization_id,
        form_id=form.id,
        form_version_id=version.id,
        tracking_code=tracking,
        dedup_signature=sig,
        status="draft" if is_draft else "submitted",
        submitted_by=user.id,
        submitter_org_unit=org_unit,
        submitted_at=None if is_draft else now,
        data_json=normalized,
    )
    db.add(sub)
    db.flush()

    # Populate normalized EAV index
    for f in fields_rows:
        v = normalized.get(f.field_key)
        v_num: Optional[float] = None
        v_date: Optional[datetime] = None
        v_text: Optional[str] = None
        v_json: dict[str, Any] = {}
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v_num = float(v)
            v_text = str(v)
        elif f.field_type in ("date", "jalali_date", "datetime") and v:
            try:
                v_date = parse_flexible_date(v)
            except Exception:
                pass
            v_text = str(v)
        elif isinstance(v, (list, dict)):
            v_json = {"items": v} if isinstance(v, list) else v
            v_text = ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)
        elif v is not None:
            v_text = str(v)

        db.add(
            FormSubmissionValue(
                organization_id=form.organization_id,
                submission_id=sub.id,
                field_key=f.field_key,
                field_type=f.field_type,
                value_text=v_text,
                value_number=v_num,
                value_date=v_date,
                value_json=v_json,
            )
        )

    # Automatic Process Instance creation/advancement when linked to a BPMN process
    if not is_draft and form.linked_process_id:
        proc = (
            db.query(ProcessDefinition)
            .filter(
                ProcessDefinition.id == form.linked_process_id,
                ProcessDefinition.organization_id == form.organization_id,
                ProcessDefinition.is_deleted == False,
            )
            .first()
        )
        if proc:
            step_name = form.title
            sla_h: Optional[float] = None
            if form.linked_step_id and proc.active_version_id:
                act = (
                    db.query(ProcessActivity)
                    .filter(
                        ProcessActivity.process_version_id == proc.active_version_id,
                        ProcessActivity.stable_step_id == form.linked_step_id,
                    )
                    .first()
                )
                if act:
                    step_name = act.name
                    sla_h = act.sla_hours

            inst = ProcessInstance(
                organization_id=form.organization_id,
                process_id=proc.id,
                process_version_id=proc.active_version_id,
                case_code=tracking,
                source_type="form_submission",
                form_submission_id=sub.id,
                current_step_id=form.linked_step_id,
                status="active",
                started_at=now,
                owner_user_id=user.id,
                org_unit=org_unit,
                attributes_json={"form_id": form.id, "tracking_code": tracking},
            )
            db.add(inst)
            db.flush()
            sub.linked_process_instance_id = inst.id

            db.add(
                ProcessInstanceEvent(
                    organization_id=form.organization_id,
                    instance_id=inst.id,
                    stable_step_id=form.linked_step_id,
                    activity_name=step_name,
                    actor_name=_user_full_name(user),
                    org_unit=org_unit,
                    status="completed",
                    started_at=now,
                    ended_at=now,
                    wait_hours=0.0,
                    processing_hours=0.05,
                    sla_hours=sla_h,
                    source_ref=sub.id,
                    raw_payload_json=normalized,
                )
            )

    db.commit()
    db.refresh(sub)
    record_form_audit(
        db,
        organization_id=form.organization_id,
        action="form_draft_saved" if is_draft else "form_submitted",
        form_id=form.id,
        submission_id=sub.id,
        user=user,
        after={"tracking_code": sub.tracking_code, "status": sub.status},
        ip_address=ip_address,
    )
    return sub, []


def sync_form_to_bi_dataset(
    db: Session,
    *,
    form: FormDefinition,
    user: User,
) -> Dataset:
    """Materializes all non-deleted submitted entries of a form into a DuckDB Dataset for BI & Dashboards."""
    ver_id = form.active_version_id
    fields = (
        db.query(FormField)
        .filter(FormField.form_version_id == ver_id)
        .order_by(FormField.order_index)
        .all()
        if ver_id
        else []
    )
    subs = (
        db.query(FormSubmission)
        .filter(
            FormSubmission.form_id == form.id,
            FormSubmission.organization_id == form.organization_id,
            FormSubmission.status == "submitted",
            FormSubmission.is_deleted == False,
        )
        .order_by(FormSubmission.submitted_at.asc())
        .all()
    )

    records: list[dict[str, Any]] = []
    for s in subs:
        row: dict[str, Any] = {
            "tracking_code": s.tracking_code,
            "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            "submitter_org_unit": s.submitter_org_unit or "",
            "status": s.status,
        }
        data = dict(s.data_json or {})
        for f in fields:
            val = data.get(f.field_key)
            if isinstance(val, list):
                row[f.field_key] = ", ".join(str(x) for x in val)
            elif isinstance(val, dict):
                row[f.field_key] = str(val.get("original_filename") or val)
            else:
                row[f.field_key] = val
        records.append(row)

    if not records:
        empty_cols: dict[str, list[Any]] = {
            "tracking_code": [],
            "submitted_at": [],
            "submitter_org_unit": [],
            "status": [],
        }
        for f in fields:
            empty_cols[f.field_key] = []
        df = pd.DataFrame(empty_cols)
    else:
        df = pd.DataFrame(records)

    table_name = f"form_{re.sub(r'[^a-z0-9_]', '_', form.slug)}_{form.id[:8]}"
    load_res = warehouse.load_dataframe(table_name, df, mode="replace")

    ds = None
    if form.linked_dataset_id:
        ds = db.query(Dataset).filter(Dataset.id == form.linked_dataset_id).first()

    if not ds:
        ds = Dataset(
            organization_id=form.organization_id,
            name=f"Form: {form.title}",
            description=f"داده زنده فرم «{form.title}»",
            warehouse_table=table_name,
            row_count=int(load_res.get("row_count", len(df))),
            size_bytes=int(load_res.get("size_bytes", 0)),
            freshness_status="fresh",
            last_refreshed_at=datetime.now(timezone.utc),
            source_mode="form_submission",
            provenance_json={"form_id": form.id, "slug": form.slug, "synced_by": user.username},
        )
        db.add(ds)
        db.flush()
        form.linked_dataset_id = ds.id
    else:
        ds.warehouse_table = table_name
        ds.row_count = int(load_res.get("row_count", len(df)))
        ds.size_bytes = int(load_res.get("size_bytes", 0))
        ds.source_mode = "form_submission"
        ds.freshness_status = "fresh"
        ds.last_refreshed_at = datetime.now(timezone.utc)
        ds.data_version = int(ds.data_version or 1) + 1

    db.query(DatasetField).filter(DatasetField.dataset_id == ds.id).delete()
    db.flush()
    label_map = {f.field_key: f.label for f in fields}
    type_map = {f.field_key: f.field_type for f in fields}
    for col in df.columns:
        ftype = type_map.get(col, "short_text")
        dtype = "number" if ftype in ("number", "decimal", "currency", "percent", "rating", "slider") else (
            "datetime" if ftype in ("date", "jalali_date", "datetime") or col == "submitted_at" else "string"
        )
        db.add(
            DatasetField(
                dataset_id=ds.id,
                field_name=str(col),
                display_name=label_map.get(str(col), str(col)),
                data_type=dtype,
                semantic_role="measure" if dtype == "number" else "dimension",
                is_calculated=False,
                created_by=user.id,
            )
        )
    db.commit()
    db.refresh(ds)
    return ds


def save_form_attachment(
    db: Session,
    *,
    organization_id: str,
    submission: FormSubmission,
    field_key: str,
    filename: str,
    mime_type: str,
    raw_bytes: bytes,
    user: User,
) -> FormSubmissionAttachment:
    if not raw_bytes:
        raise ValueError("فایل پیوست خالی است.")
    if len(raw_bytes) > MAX_FORM_ATTACHMENT_BYTES:
        raise ValueError("حجم فایل پیوست نباید بیشتر از ۱۵ مگابایت باشد.")
    ext = Path(filename or "attachment.bin").suffix.lower()
    if ext not in ALLOWED_ATT_EXTS:
        raise ValueError("فرمت فایل پیوست مجاز نیست.")

    # Magic check for PDF/Images
    if ext == ".pdf" and not raw_bytes.startswith(b"%PDF-"):
        raise ValueError("محتوای PDF معتبر نیست.")
    if ext == ".png" and not raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("محتوای PNG معتبر نیست.")
    if ext in (".jpg", ".jpeg") and not raw_bytes.startswith(b"\xff\xd8\xff"):
        raise ValueError("محتوای JPEG معتبر نیست.")

    base = Path(settings.DATA_DIR).resolve() / "form_attachments" / re.sub(r"[^A-Za-z0-9_\-]", "_", organization_id)
    base.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9_\-]", "_", Path(filename).stem)[:48] or "file"
    dest = base / f"{gen_uuid()[:12]}_{safe_stem}{ext}"
    dest.write_bytes(raw_bytes)

    att = FormSubmissionAttachment(
        organization_id=organization_id,
        submission_id=submission.id,
        field_key=field_key,
        original_filename=filename[:255],
        mime_type=(mime_type or "application/octet-stream")[:120],
        file_size_bytes=len(raw_bytes),
        sha256_hash=hashlib.sha256(raw_bytes).hexdigest(),
        storage_path=str(dest),
        uploaded_by=user.id,
    )
    db.add(att)
    db.commit()
    db.refresh(att)
    return att


def lookup_dataset_options(
    db: Session,
    *,
    user: User,
    dataset_id: str,
    label_col: str,
    value_col: str,
    search: str = "",
) -> list[dict[str, str]]:
    if not is_safe_column_ident(label_col) or not is_safe_column_ident(value_col):
        return []
    ds = (
        db.query(Dataset)
        .filter(Dataset.id == dataset_id, Dataset.organization_id == user.organization_id)
        .first()
    )
    if not ds:
        return []
    cols_meta = warehouse.describe_table(ds.warehouse_table)
    sec_ctx = build_data_security_context(db, user, dataset_id=ds.id)
    cte_sql, params, visible_cols = build_security_cte_sql(ds.warehouse_table, cols_meta, sec_ctx)
    if label_col not in visible_cols or value_col not in visible_cols:
        return []
    where_sql = f'"{value_col}" IS NOT NULL'
    if search.strip():
        where_sql += f' AND LOWER(CAST("{label_col}" AS VARCHAR)) LIKE ?'
        params.append(f"%{search.strip().lower()}%")
    sql = (
        f"WITH {cte_sql} "
        f'SELECT DISTINCT CAST("{value_col}" AS VARCHAR) AS v, CAST("{label_col}" AS VARCHAR) AS l '
        f'FROM "{ds.warehouse_table}" WHERE {where_sql} LIMIT 100'
    )
    res = warehouse.execute_query(sql, params, limit=100)
    return [{"value": str(r["v"]), "label": str(r["l"] or r["v"])} for r in res["rows"]]


def lookup_external_datasource_options(
    db: Session,
    *,
    user: User,
    data_source_id: str,
    table_name: str = "",
    sql_query: str = "",
    label_col: str,
    value_col: str,
    search: str = "",
) -> list[dict[str, str]]:
    if not is_safe_column_ident(label_col) or not is_safe_column_ident(value_col):
        return []
    src = get_data_source_for_org(db, data_source_id, user.organization_id)
    cred_row = (
        db.query(DataSourceCredential)
        .filter(DataSourceCredential.data_source_id == src.id)
        .first()
    )
    creds: dict[str, Any] = {}
    if cred_row and cred_row.encrypted_payload:
        try:
            loaded = json.loads(decrypt_secret(cred_row.encrypted_payload))
            if isinstance(loaded, dict):
                creds = loaded
        except Exception:
            creds = {}

    clean_sql = (sql_query or "").strip()
    clean_tbl = (table_name or "").strip()
    if clean_sql:
        st = (src.source_type or "").lower()
        dialect = (
            "sqlite" if st == "sqlite"
            else "postgres" if st == "postgresql"
            else "mysql" if st in ("mysql", "mariadb")
            else "duckdb"
        )
        validate_readonly_sql(clean_sql, dialect=dialect)
        df = DataConnectorEngine.extract_dataframe(
            src.source_type, src.config_json or {}, creds, query=clean_sql, max_rows=500
        )
    elif clean_tbl:
        df = DataConnectorEngine.extract_dataframe(
            src.source_type, src.config_json or {}, creds, table_name=sanitize_identifier(clean_tbl), max_rows=500
        )
    else:
        return []

    if value_col not in df.columns or label_col not in df.columns:
        return []

    search_low = search.strip().lower()
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for row in df.to_dict(orient="records"):
        rv = row.get(value_col)
        rl = row.get(label_col)
        if rv is None or (isinstance(rv, float) and math.isnan(rv)):
            continue
        sv = str(rv).strip()
        sl = str(rl if rl is not None and not (isinstance(rl, float) and math.isnan(rl)) else sv).strip()
        if not sv or sv in seen:
            continue
        if search_low and search_low not in sl.lower() and search_low not in sv.lower():
            continue
        seen.add(sv)
        out.append({"value": sv, "label": sl or sv})
        if len(out) >= 100:
            break
    return out
