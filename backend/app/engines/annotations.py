"""Layered Analytical Annotations & Non-Destructive Overrides Engine (Process & SOC)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.models.process_bpm import AnalyticalAnnotationLayer


VALID_LAYER_TYPES = {
    "path_override",
    "deviation_mark",
    "bottleneck_override",
    "hypothesis",
    "causation_claim",
    "soc_annotation",
    "false_positive_mark",
    "incident_link_hypothesis",
}


def create_annotation_layer(
    db: Session,
    *,
    organization_id: str,
    domain: str,
    target_ref_id: str,
    layer_type: str,
    title: str,
    payload: dict[str, Any],
    reason: str,
    user_id: str,
    username: str,
    before_json: Optional[dict[str, Any]] = None,
    impact_preview_json: Optional[dict[str, Any]] = None,
) -> AnalyticalAnnotationLayer:
    if domain not in ("process_intel", "security_log"):
        raise ValueError("دامنه لایه تحلیلی باید process_intel یا security_log باشد.")
    if layer_type not in VALID_LAYER_TYPES:
        raise ValueError(f"نوع لایه نامعتبر است: {layer_type}")
    if not (reason or "").strip():
        raise ValueError("ثبت دلیل تغییر تحلیلی (Reason) الزامی است.")

    max_ver = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.organization_id == organization_id,
            AnalyticalAnnotationLayer.domain == domain,
            AnalyticalAnnotationLayer.target_ref_id == target_ref_id,
        )
        .order_by(AnalyticalAnnotationLayer.version_number.desc())
        .first()
    )
    next_ver = (max_ver.version_number if max_ver else 0) + 1

    layer = AnalyticalAnnotationLayer(
        organization_id=organization_id,
        domain=domain,
        target_ref_id=target_ref_id,
        layer_type=layer_type,
        version_number=next_ver,
        status="active",
        title=title.strip(),
        payload_json=payload or {},
        is_approved_causation=False,
        approval_evidence="",
        reason=reason.strip(),
        before_json=before_json,
        after_json=payload or {},
        impact_preview_json=impact_preview_json or {},
        created_by=user_id,
    )
    db.add(layer)
    db.commit()
    db.refresh(layer)

    record_audit(
        db,
        organization_id,
        "analytical_annotation_created",
        "analytical_annotation_layer",
        resource_id=layer.id,
        user_id=user_id,
        username=username,
        before_state=before_json,
        after_state=payload,
        details={"domain": domain, "layer_type": layer_type, "reason": reason.strip()},
    )
    return layer


def approve_causation_layer(
    db: Session,
    *,
    layer: AnalyticalAnnotationLayer,
    approval_evidence: str,
    user_id: str,
    username: str,
) -> AnalyticalAnnotationLayer:
    if not (approval_evidence or "").strip():
        raise ValueError("برای تبدیل فرضیه آماری به علت تأییدشده (Approved Causation)، ثبت مستندات و شواهد الزامی است.")
    layer.is_approved_causation = True
    layer.approval_evidence = approval_evidence.strip()
    layer.approved_by = user_id
    layer.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(layer)

    record_audit(
        db,
        layer.organization_id,
        "analytical_causation_approved",
        "analytical_annotation_layer",
        resource_id=layer.id,
        user_id=user_id,
        username=username,
        details={"target_ref_id": layer.target_ref_id, "evidence": layer.approval_evidence[:250]},
    )
    return layer


def revert_annotation_layer(
    db: Session,
    *,
    layer: AnalyticalAnnotationLayer,
    user_id: str,
    username: str,
    revert_reason: str = "بازگشت به وضعیت خام قبلی",
) -> AnalyticalAnnotationLayer:
    if layer.status == "reverted":
        return layer
    layer.status = "reverted"
    db.commit()
    db.refresh(layer)

    record_audit(
        db,
        layer.organization_id,
        "analytical_annotation_reverted",
        "analytical_annotation_layer",
        resource_id=layer.id,
        user_id=user_id,
        username=username,
        before_state=layer.after_json,
        after_state=layer.before_json,
        details={"domain": layer.domain, "target_ref_id": layer.target_ref_id, "reason": revert_reason},
    )
    return layer
