"""Enterprise Process Management, Image-to-BPMN, 18-KPI Mining & Annotation API."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import enforce_permission, get_client_ip, get_current_user
from app.config import settings
from app.core.audit import record_audit
from app.core.tenant import get_data_source_for_org, get_dataset_for_org
from app.core.validation import validate_formula_ast_only
from app.database import db_session_scope, get_db
from app.engines.annotations import (
    approve_causation_layer,
    create_annotation_layer,
    revert_annotation_layer,
    update_annotation_layer,
)
from app.engines.bpmn_manager import (
    activate_process_version,
    bind_schematic_to_dataset_process,
    clone_version_to_draft,
    compare_process_versions,
    convert_generic_xml_to_bpmn_xml,
    create_process_with_initial_version,
    get_dataset_schematics_payload,
    import_process_from_graph_payload,
    parse_and_validate_bpmn_xml,
    publish_process_version,
    sync_process_version_graph,
    update_image_overlay_regions,
)
from app.engines.connectors import sql_dialect_for_source, validate_readonly_sql
from app.engines.image_to_bpmn import (
    apply_extraction_review_to_process,
    run_image_to_bpmn_extraction,
    save_uploaded_process_source,
)
from app.engines.job_runner import create_job, launch_background_job
from app.engines.process_mining_v13 import (
    BOTTLENECK_ALLOWED_VARS,
    inspect_external_db_for_process_mining,
    preview_bottleneck_formula,
    run_process_mining_v13,
    save_confirmed_step_mappings,
    suggest_step_mappings,
)
from app.models.data import Dataset
from app.models.identity import User
from app.models.process_bpm import (
    AnalyticalAnnotationLayer,
    ProcessActivity,
    ProcessAnalysisSnapshot,
    ProcessBottleneckResult,
    ProcessBottleneckRule,
    ProcessDatasetLink,
    ProcessDefinition,
    ProcessDeviation,
    ProcessDiagram,
    ProcessExtractionElement,
    ProcessExtractionJob,
    ProcessFlow,
    ProcessImprovementSuggestion,
    ProcessInstance,
    ProcessInstanceEvent,
    ProcessLane,
    ProcessSourceImage,
    ProcessVersion,
)

router = APIRouter(prefix="/processes", tags=["Process BPM & Mining v1.3"])


class CreateProcessRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=220)
    code: Optional[str] = Field(default=None, max_length=96)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="عملیاتی", max_length=96)
    bpmn_xml: Optional[str] = None
    linked_dataset_id: Optional[str] = None


class UpdateVersionXmlRequest(BaseModel):
    bpmn_xml: str = Field(..., min_length=20)
    svg_preview: str = Field(default="")
    viewport_json: Optional[dict[str, Any]] = None
    changelog: Optional[str] = Field(default=None, max_length=1000)


class PublishVersionRequest(BaseModel):
    changelog: str = Field(default="", max_length=1000)


class CloneVersionRequest(BaseModel):
    changelog: str = Field(default="", max_length=1000)


class ApplyExtractionRequest(BaseModel):
    process_name: str = Field(..., min_length=2, max_length=220)
    target_process_id: Optional[str] = None
    elements: Optional[list[dict[str, Any]]] = None


class DatasetLinkRequest(BaseModel):
    source_mode: str = Field(default="offline_dataset", pattern="^(offline_dataset|live_instances|external_db)$")
    dataset_id: Optional[str] = None
    data_source_id: Optional[str] = None
    process_version_id: Optional[str] = None
    table_or_query: str = Field(default="")
    column_mapping: dict[str, Any] = Field(default_factory=dict)


class ConfirmMappingItem(BaseModel):
    excel_step_name: str = Field(..., min_length=1, max_length=240)
    stable_step_id: Optional[str] = None
    bpmn_element_id: Optional[str] = None
    bpmn_step_label: Optional[str] = None
    match_type: str = Field(default="manual")


class BindSchematicRequest(BaseModel):
    dataset_id: str
    source_process_name: str = Field(..., min_length=1, max_length=240)
    process_name: Optional[str] = Field(default=None, max_length=220)
    schematic_mode: str = Field(default="bpmn_xml", pattern="^(bpmn_xml|xml_imported|image_overlay)$")
    bpmn_xml: Optional[str] = None
    source_image_id: Optional[str] = None
    image_regions: Optional[list[dict[str, Any]]] = None
    changelog: str = Field(default="", max_length=1000)


class ImageRegionItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=120)
    label: str = Field(default="", max_length=240)
    description: str = Field(default="", max_length=2000)
    step_name: str = Field(default="", max_length=240)
    stable_step_id: Optional[str] = Field(default=None, max_length=120)
    shape: str = Field(default="rect", pattern="^(rect|circle)$")
    x_pct: float = Field(default=10.0, ge=0.0, le=99.0)
    y_pct: float = Field(default=10.0, ge=0.0, le=99.0)
    w_pct: float = Field(default=14.0, ge=1.0, le=99.0)
    h_pct: float = Field(default=10.0, ge=1.0, le=99.0)
    badge_anchor: Optional[dict[str, float]] = None
    tooltip_anchor: Optional[dict[str, float]] = None


class UpdateImageRegionsRequest(BaseModel):
    regions: list[ImageRegionItem] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    relation_cardinality: str = Field(default="1:1")
    is_confirmed: bool = True
    notes: str = ""


class ConfirmMappingsRequest(BaseModel):
    link_id: str
    process_version_id: Optional[str] = None
    mappings: list[ConfirmMappingItem]
    review_notes: str = Field(default="", max_length=1000)


class AnalyzeProcessRequest(BaseModel):
    process_version_id: Optional[str] = None
    link_id: Optional[str] = None
    source_mode: Optional[str] = Field(default=None, pattern="^(offline_dataset|live_instances|external_db)$")
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    step_names: Optional[list[str]] = None
    only_bottlenecks: bool = False


class BottleneckRuleRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    formula_expression: str = Field(..., min_length=1, max_length=600)
    warning_threshold: float = Field(default=45.0, ge=1.0, le=100.0)
    critical_threshold: float = Field(default=78.0, ge=1.0, le=100.0)
    weights: dict[str, float] = Field(default_factory=dict)


class BottleneckPreviewRequest(BaseModel):
    formula_expression: str = Field(..., min_length=1, max_length=600)
    warning_threshold: float = Field(default=45.0, ge=1.0, le=100.0)
    critical_threshold: float = Field(default=78.0, ge=1.0, le=100.0)


class SuggestionDecisionRequest(BaseModel):
    status: str = Field(..., pattern="^(approved|rejected)$")
    decision_note: str = Field(default="", max_length=1000)


class AnnotationCreateRequest(BaseModel):
    domain: str = Field(default="process_intel", pattern="^(process_intel|security_log)$")
    target_ref_id: str = Field(..., min_length=1, max_length=120)
    layer_type: str = Field(..., min_length=2, max_length=48)
    title: str = Field(..., min_length=2, max_length=240)
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(..., min_length=3, max_length=1500)
    before: Optional[dict[str, Any]] = None
    impact_preview: Optional[dict[str, Any]] = None


class ApproveCausationRequest(BaseModel):
    approval_evidence: str = Field(..., min_length=5, max_length=2000)


class RevertAnnotationRequest(BaseModel):
    reason: str = Field(default="بازگشت به وضعیت قبلی", max_length=1000)


class AnnotationUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=240)
    layer_type: Optional[str] = Field(default=None, min_length=2, max_length=48)
    payload: Optional[dict[str, Any]] = None
    reason: str = Field(..., min_length=3, max_length=1500)
    impact_preview: Optional[dict[str, Any]] = None


class ImportGraphRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=220)
    category: str = Field(default="عملیاتی", max_length=96)
    description: str = Field(default="", max_length=2000)
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    flows: list[dict[str, Any]] = Field(default_factory=list)
    lanes: list[dict[str, Any]] = Field(default_factory=list)
    bpmn_xml: Optional[str] = None
    linked_dataset_id: Optional[str] = None
    column_mapping: dict[str, Any] = Field(default_factory=dict)


class ExternalDbInspectRequest(BaseModel):
    data_source_id: str
    table_or_query: str = ""
    preview_limit: int = Field(default=25, ge=1, le=100)


def _get_org_process(db: Session, org_id: str, process_id: str) -> ProcessDefinition:
    proc = (
        db.query(ProcessDefinition)
        .filter(
            ProcessDefinition.id == process_id,
            ProcessDefinition.organization_id == org_id,
            ProcessDefinition.is_deleted == False,
        )
        .first()
    )
    if not proc:
        raise HTTPException(status_code=404, detail="فرآیند یافت نشد.")
    return proc


@router.get("")
def list_processes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "process_intel", "*", "view")
    procs = (
        db.query(ProcessDefinition)
        .filter(
            ProcessDefinition.organization_id == user.organization_id,
            ProcessDefinition.is_deleted == False,
        )
        .order_by(ProcessDefinition.updated_at.desc())
        .all()
    )
    out = []
    for p in procs:
        ver = (
            db.query(ProcessVersion).filter(ProcessVersion.id == p.active_version_id).first()
            if p.active_version_id
            else None
        )
        act_count = (
            db.query(ProcessActivity).filter(ProcessActivity.process_version_id == ver.id).count()
            if ver
            else 0
        )
        snap = (
            db.query(ProcessAnalysisSnapshot)
            .filter(ProcessAnalysisSnapshot.process_id == p.id)
            .order_by(ProcessAnalysisSnapshot.created_at.desc())
            .first()
        )
        out.append(
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "source_process_name": p.source_process_name,
                "description": p.description,
                "category": p.category,
                "status": p.status,
                "active_version_id": p.active_version_id,
                "active_version_number": ver.version_number if ver else None,
                "schematic_mode": ver.schematic_mode if ver else "bpmn_xml",
                "source_image_id": ver.source_image_id if ver else None,
                "activity_count": act_count,
                "linked_dataset_id": p.linked_dataset_id,
                "last_conformance_rate": snap.conformance_rate if snap else None,
                "last_total_cases": snap.total_cases if snap else 0,
                "updated_at": p.updated_at,
            }
        )
    return out


@router.post("")
def create_process(
    body: CreateProcessRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    try:
        proc, ver = create_process_with_initial_version(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            name=body.name,
            code=body.code,
            description=body.description,
            category=body.category,
            bpmn_xml=body.bpmn_xml,
            linked_dataset_id=body.linked_dataset_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    record_audit(
        db,
        user.organization_id,
        "process_created",
        "process_definition",
        resource_id=proc.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"name": proc.name, "code": proc.code},
    )
    return {"process": {"id": proc.id, "name": proc.name, "code": proc.code, "status": proc.status}, "version": {"id": ver.id, "version_number": ver.version_number, "status": ver.status}}


@router.get("/images/{image_id}/preview")
def preview_process_image(
    image_id: str,
    processed: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    img = (
        db.query(ProcessSourceImage)
        .filter(
            ProcessSourceImage.id == image_id,
            ProcessSourceImage.organization_id == user.organization_id,
            ProcessSourceImage.is_deleted == False,
        )
        .first()
    )
    if not img:
        raise HTTPException(status_code=404, detail="تصویر فرآیند یافت نشد.")
    target = Path(img.processed_file_path if (processed and img.processed_file_path) else img.original_file_path).resolve()
    if not processed and img.mime_type == "application/pdf":
        # Prefer full-color rendered page PNG for browser <img> overlay over raw .pdf binary
        p_orig = Path(img.original_file_path)
        page_png = p_orig.with_name(f"{p_orig.stem}_page{img.selected_page}.png").resolve()
        if page_png.exists():
            target = page_png
    allowed_root = (Path(settings.DATA_DIR).resolve() / "process_images").resolve()
    if not str(target).startswith(str(allowed_root)) or not target.exists():
        raise HTTPException(status_code=404, detail="فایل تصویر در فضای امن یافت نشد.")
    media = "image/png" if target.suffix.lower() == ".png" else img.mime_type
    return FileResponse(str(target), media_type=media)


@router.get("/by-dataset/{dataset_id}")
def list_dataset_bound_schematics(
    dataset_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    get_dataset_for_org(db, dataset_id, user.organization_id)
    return {
        "dataset_id": dataset_id,
        "schematics": get_dataset_schematics_payload(
            db,
            organization_id=user.organization_id,
            dataset_id=dataset_id,
        ),
    }


@router.post("/bind-schematic")
def bind_process_schematic_to_dataset(
    body: BindSchematicRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    get_dataset_for_org(db, body.dataset_id, user.organization_id)
    try:
        proc, ver = bind_schematic_to_dataset_process(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            username=user.username,
            dataset_id=body.dataset_id,
            source_process_name=body.source_process_name,
            process_name=body.process_name,
            schematic_mode=body.schematic_mode,
            bpmn_xml=body.bpmn_xml,
            source_image_id=body.source_image_id,
            image_regions=body.image_regions,
            changelog=body.changelog,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    validation = parse_and_validate_bpmn_xml(ver.bpmn_xml) if ver.schematic_mode != "image_overlay" and ver.bpmn_xml else None
    return {
        "process": {
            "id": proc.id,
            "name": proc.name,
            "source_process_name": proc.source_process_name,
            "linked_dataset_id": proc.linked_dataset_id,
            "active_version_id": proc.active_version_id,
        },
        "version": {
            "id": ver.id,
            "version_number": ver.version_number,
            "status": ver.status,
            "schematic_mode": ver.schematic_mode,
            "bpmn_xml": ver.bpmn_xml,
            "source_image_id": ver.source_image_id,
            "image_regions": ver.image_regions_json,
        },
        "validation": validation,
    }


@router.post("/import-xml-file")
async def import_xml_or_bpmn_for_dataset_process(
    request: Request,
    file: UploadFile = File(...),
    dataset_id: str = Form(...),
    source_process_name: str = Form(...),
    process_name: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    get_dataset_for_org(db, dataset_id, user.organization_id)
    ext = Path(file.filename or "process.xml").suffix.lower()
    if ext not in {".xml", ".bpmn", ".bpmn2"}:
        raise HTTPException(status_code=422, detail="تنها فایل‌های با پسوند .xml، .bpmn یا .bpmn2 مجاز هستند.")
    raw_bytes = await file.read()
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            raw_text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            raw_text = raw_bytes.decode("latin-1", errors="replace")

    try:
        converted = convert_generic_xml_to_bpmn_xml(
            raw_text,
            fallback_process_name=(process_name or source_process_name or "فرآیند واردشده"),
        )
        mode = "bpmn_xml" if converted["source_format"].startswith("bpmn2") else "xml_imported"
        proc, ver = bind_schematic_to_dataset_process(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            username=user.username,
            dataset_id=dataset_id,
            source_process_name=source_process_name,
            process_name=process_name or source_process_name,
            schematic_mode=mode,
            bpmn_xml=converted["bpmn_xml"],
            source_type=f"upload_{converted['source_format']}",
            changelog=f"بارگذاری فایل {file.filename or 'XML'} ({converted['source_format']})",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return {
        "source_format": converted["source_format"],
        "process_id": proc.id,
        "process_name": proc.name,
        "source_process_name": proc.source_process_name,
        "version_id": ver.id,
        "version_number": ver.version_number,
        "schematic_mode": ver.schematic_mode,
        "bpmn_xml": ver.bpmn_xml,
        "validation": converted["validation"],
    }


@router.post("/bind-image-overlay")
async def bind_image_overlay_for_dataset_process(
    request: Request,
    file: UploadFile = File(...),
    dataset_id: str = Form(...),
    source_process_name: str = Form(...),
    process_name: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stores an original BPMN image as an interactive hotspot schematic overlay (WITHOUT converting to BPMN XML)."""
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    get_dataset_for_org(db, dataset_id, user.organization_id)
    raw = await file.read()
    try:
        src = save_uploaded_process_source(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            filename=file.filename or "bpmn_schematic.png",
            raw_bytes=raw,
        )
        proc, ver = bind_schematic_to_dataset_process(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            username=user.username,
            dataset_id=dataset_id,
            source_process_name=source_process_name,
            process_name=process_name or source_process_name,
            schematic_mode="image_overlay",
            source_image_id=src.id,
            image_regions=[],
            source_type="image_overlay",
            changelog=f"بارگذاری تصویر اصلی BPMN ({src.original_filename})",
        )
        src.process_id = proc.id
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return {
        "process_id": proc.id,
        "process_name": proc.name,
        "source_process_name": proc.source_process_name,
        "version_id": ver.id,
        "version_number": ver.version_number,
        "schematic_mode": "image_overlay",
        "source_image_id": src.id,
        "image_url": f"/api/v1/processes/images/{src.id}/preview?processed=false",
        "width_px": src.width_px,
        "height_px": src.height_px,
        "image_regions": ver.image_regions_json or [],
    }


@router.post("/image-extract")
async def upload_and_extract_image_to_bpmn(
    request: Request,
    file: UploadFile = File(...),
    language_hint: str = Form("fa+en"),
    provider_mode: str = Form("local_cv_ocr"),
    selected_page: int = Form(1),
    target_process_id: Optional[str] = Form(None),
    contrast_boost: bool = Form(True),
    denoise: bool = Form(True),
    binarize: bool = Form(True),
    async_mode: bool = Form(False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "extract_image", ip_address=get_client_ip(request))
    raw = await file.read()
    try:
        src = save_uploaded_process_source(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            filename=file.filename or "process_diagram.png",
            raw_bytes=raw,
            process_id=target_process_id,
            selected_page=selected_page,
            preprocess_config={
                "contrast_boost": contrast_boost,
                "denoise": denoise,
                "binarize": binarize,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    ext_job = ProcessExtractionJob(
        organization_id=user.organization_id,
        source_image_id=src.id,
        target_process_id=target_process_id,
        status="queued",
        provider_mode=provider_mode if provider_mode in ("local_cv_ocr", "vision_ai") else "local_cv_ocr",
        language_hint=language_hint[:24],
    )
    ext_job.created_by = user.id
    db.add(ext_job)
    db.commit()
    db.refresh(ext_job)

    if async_mode:
        bg_job = create_job(
            db,
            organization_id=user.organization_id,
            job_type="image_to_bpmn",
            title=f"استخراج BPMN از {src.original_filename}",
            total_items=100,
            created_by=user.id,
            metadata={"extraction_job_id": ext_job.id},
        )
        ext_job.background_job_id = bg_job.id
        db.commit()

        def _worker(_jid: str, progress_cb):
            with db_session_scope() as sdb:
                ej = sdb.query(ProcessExtractionJob).filter(ProcessExtractionJob.id == ext_job.id).first()
                si = sdb.query(ProcessSourceImage).filter(ProcessSourceImage.id == src.id).first()
                return run_image_to_bpmn_extraction(sdb, job=ej, source_image=si, progress_cb=progress_cb)

        launch_background_job(bg_job.id, _worker)
        return {
            "async": True,
            "background_job_id": bg_job.id,
            "extraction_job_id": ext_job.id,
            "source_image_id": src.id,
            "page_count": src.page_count,
        }

    summary = run_image_to_bpmn_extraction(db, job=ext_job, source_image=src)
    elems = (
        db.query(ProcessExtractionElement)
        .filter(ProcessExtractionElement.extraction_job_id == ext_job.id)
        .all()
    )
    record_audit(
        db,
        user.organization_id,
        "process_image_extracted",
        "process_extraction_job",
        resource_id=ext_job.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"filename": src.original_filename, "nodes_count": summary.get("nodes_count")},
    )
    return {
        "async": False,
        "extraction_job": {
            "id": ext_job.id,
            "source_image_id": src.id,
            "page_count": src.page_count,
            "selected_page": src.selected_page,
            "width_px": src.width_px,
            "height_px": src.height_px,
            "status": ext_job.status,
            "provider_mode": ext_job.provider_mode,
            "overall_confidence": ext_job.overall_confidence,
            "warnings": ext_job.warnings_json,
            "extracted_bpmn_xml": ext_job.extracted_bpmn_xml,
            "summary": ext_job.summary_json,
        },
        "elements": [
            {
                "id": e.id,
                "element_key": e.element_key,
                "element_type": e.element_type,
                "label": e.label,
                "role_or_lane": e.role_or_lane,
                "source_ref": e.source_ref,
                "target_ref": e.target_ref,
                "condition_expression": e.condition_expression,
                "bbox_json": e.bbox_json,
                "confidence": e.confidence,
                "is_ambiguous": e.is_ambiguous,
                "warning_text": e.warning_text,
                "raw_ocr_text": e.raw_ocr_text,
            }
            for e in elems
        ],
    }


@router.get("/image-extract/{extraction_job_id}")
def get_extraction_job(
    extraction_job_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    ej = (
        db.query(ProcessExtractionJob)
        .filter(
            ProcessExtractionJob.id == extraction_job_id,
            ProcessExtractionJob.organization_id == user.organization_id,
        )
        .first()
    )
    if not ej:
        raise HTTPException(status_code=404, detail="نتیجه استخراج تصویر یافت نشد.")
    si = db.query(ProcessSourceImage).filter(ProcessSourceImage.id == ej.source_image_id).first()
    elems = (
        db.query(ProcessExtractionElement)
        .filter(ProcessExtractionElement.extraction_job_id == ej.id)
        .all()
    )
    return {
        "extraction_job": {
            "id": ej.id,
            "source_image_id": ej.source_image_id,
            "page_count": si.page_count if si else 1,
            "selected_page": si.selected_page if si else 1,
            "width_px": si.width_px if si else 0,
            "height_px": si.height_px if si else 0,
            "status": ej.status,
            "provider_mode": ej.provider_mode,
            "overall_confidence": ej.overall_confidence,
            "warnings": ej.warnings_json,
            "extracted_bpmn_xml": ej.extracted_bpmn_xml,
            "summary": ej.summary_json,
            "target_process_id": ej.target_process_id,
        },
        "elements": [
            {
                "id": e.id,
                "element_key": e.element_key,
                "element_type": e.element_type,
                "label": e.label,
                "role_or_lane": e.role_or_lane,
                "source_ref": e.source_ref,
                "target_ref": e.target_ref,
                "condition_expression": e.condition_expression,
                "bbox_json": e.bbox_json,
                "confidence": e.confidence,
                "is_ambiguous": e.is_ambiguous,
                "warning_text": e.warning_text,
                "raw_ocr_text": e.raw_ocr_text,
            }
            for e in elems
        ],
    }


@router.post("/image-extract/{extraction_job_id}/apply")
def apply_extraction_to_bpmn(
    extraction_job_id: str,
    body: ApplyExtractionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    ej = (
        db.query(ProcessExtractionJob)
        .filter(
            ProcessExtractionJob.id == extraction_job_id,
            ProcessExtractionJob.organization_id == user.organization_id,
        )
        .first()
    )
    if not ej:
        raise HTTPException(status_code=404, detail="وظیفه استخراج یافت نشد.")
    try:
        proc, ver = apply_extraction_review_to_process(
            db,
            job=ej,
            user_id=user.id,
            process_name=body.process_name,
            target_process_id=body.target_process_id,
            edited_elements=body.elements,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    record_audit(
        db,
        user.organization_id,
        "process_extraction_applied",
        "process_definition",
        resource_id=proc.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"extraction_job_id": ej.id, "version_id": ver.id},
    )
    return {
        "process_id": proc.id,
        "process_name": proc.name,
        "version_id": ver.id,
        "version_number": ver.version_number,
        "bpmn_xml": ver.bpmn_xml,
    }


@router.get("/annotations")
def list_annotations(
    domain: str = "process_intel",
    target_ref_id: Optional[str] = None,
    include_reverted: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = "security_log" if domain == "security_log" else "process_intel"
    enforce_permission(db, user, scope, "*", "view")
    q = db.query(AnalyticalAnnotationLayer).filter(
        AnalyticalAnnotationLayer.organization_id == user.organization_id,
        AnalyticalAnnotationLayer.domain == domain,
    )
    if target_ref_id:
        q = q.filter(AnalyticalAnnotationLayer.target_ref_id == target_ref_id)
    if not include_reverted:
        q = q.filter(AnalyticalAnnotationLayer.status == "active")
    rows = q.order_by(AnalyticalAnnotationLayer.created_at.desc()).limit(200).all()
    return [
        {
            "id": a.id,
            "domain": a.domain,
            "target_ref_id": a.target_ref_id,
            "layer_type": a.layer_type,
            "version_number": a.version_number,
            "status": a.status,
            "title": a.title,
            "payload": a.payload_json,
            "is_approved_causation": a.is_approved_causation,
            "approval_evidence": a.approval_evidence,
            "reason": a.reason,
            "before": a.before_json,
            "after": a.after_json,
            "impact_preview": a.impact_preview_json,
            "parent_annotation_id": a.parent_annotation_id,
            "created_at": a.created_at,
        }
        for a in rows
    ]


@router.post("/import-from-graph")
def import_process_from_graph(
    body: ImportGraphRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    if body.linked_dataset_id:
        get_dataset_for_org(db, body.linked_dataset_id, user.organization_id)
    try:
        proc, ver = import_process_from_graph_payload(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            name=body.name,
            nodes=body.nodes,
            flows=body.flows,
            lanes=body.lanes,
            bpmn_xml=body.bpmn_xml,
            category=body.category,
            description=body.description,
            linked_dataset_id=body.linked_dataset_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if body.linked_dataset_id and body.column_mapping:
        db.add(
            ProcessDatasetLink(
                organization_id=user.organization_id,
                process_id=proc.id,
                process_version_id=ver.id,
                source_mode="offline_dataset",
                dataset_id=body.linked_dataset_id,
                column_mapping_json=body.column_mapping,
                provenance_json={"imported_from": "dashboard_bpmn", "by": user.username},
            )
        )
        db.commit()

    record_audit(
        db,
        user.organization_id,
        "process_imported_from_graph",
        "process_definition",
        resource_id=proc.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"name": proc.name, "nodes_count": len(body.nodes), "flows_count": len(body.flows)},
    )
    return {
        "process": {"id": proc.id, "name": proc.name, "code": proc.code, "status": proc.status},
        "version": {"id": ver.id, "version_number": ver.version_number, "status": ver.status, "bpmn_xml": ver.bpmn_xml},
    }


@router.post("/external-db/inspect")
def inspect_process_external_db(
    body: ExternalDbInspectRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "manage_mapping")
    try:
        return inspect_external_db_for_process_mining(
            db,
            user=user,
            data_source_id=body.data_source_id,
            table_or_query=body.table_or_query,
            preview_limit=body.preview_limit,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"خطا در بازرسی پایگاه‌داده آنلاین: {exc}")


@router.post("/annotations")
def create_annotation(
    body: AnnotationCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = "security_log" if body.domain == "security_log" else "process_intel"
    enforce_permission(db, user, scope, "*", "edit_analytics", ip_address=get_client_ip(request))
    try:
        layer = create_annotation_layer(
            db,
            organization_id=user.organization_id,
            domain=body.domain,
            target_ref_id=body.target_ref_id,
            layer_type=body.layer_type,
            title=body.title,
            payload=body.payload,
            reason=body.reason,
            user_id=user.id,
            username=user.username,
            before_json=body.before,
            impact_preview_json=body.impact_preview,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"id": layer.id, "version_number": layer.version_number, "status": layer.status, "is_approved_causation": layer.is_approved_causation}


@router.post("/annotations/{annotation_id}/approve-causation")
def approve_annotation_causation(
    annotation_id: str,
    body: ApproveCausationRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    layer = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.id == annotation_id,
            AnalyticalAnnotationLayer.organization_id == user.organization_id,
        )
        .first()
    )
    if not layer:
        raise HTTPException(status_code=404, detail="لایه تحلیلی یافت نشد.")
    scope = "security_log" if layer.domain == "security_log" else "process_intel"
    enforce_permission(db, user, scope, "*", "edit_analytics", ip_address=get_client_ip(request))
    try:
        updated = approve_causation_layer(
            db,
            layer=layer,
            approval_evidence=body.approval_evidence,
            user_id=user.id,
            username=user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"id": updated.id, "is_approved_causation": updated.is_approved_causation, "approval_evidence": updated.approval_evidence}


@router.post("/annotations/{annotation_id}/revert")
def revert_annotation(
    annotation_id: str,
    body: RevertAnnotationRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    layer = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.id == annotation_id,
            AnalyticalAnnotationLayer.organization_id == user.organization_id,
        )
        .first()
    )
    if not layer:
        raise HTTPException(status_code=404, detail="لایه تحلیلی یافت نشد.")
    scope = "security_log" if layer.domain == "security_log" else "process_intel"
    enforce_permission(db, user, scope, "*", "edit_analytics", ip_address=get_client_ip(request))
    updated = revert_annotation_layer(
        db,
        layer=layer,
        user_id=user.id,
        username=user.username,
        revert_reason=body.reason,
    )
    return {"id": updated.id, "status": updated.status}


@router.put("/annotations/{annotation_id}")
def update_annotation(
    annotation_id: str,
    body: AnnotationUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    layer = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.id == annotation_id,
            AnalyticalAnnotationLayer.organization_id == user.organization_id,
        )
        .first()
    )
    if not layer:
        raise HTTPException(status_code=404, detail="لایه تحلیلی یافت نشد.")
    scope = "security_log" if layer.domain == "security_log" else "process_intel"
    enforce_permission(db, user, scope, "*", "edit_analytics", ip_address=get_client_ip(request))
    try:
        new_layer = update_annotation_layer(
            db,
            layer=layer,
            title=body.title,
            layer_type=body.layer_type,
            payload=body.payload,
            reason=body.reason,
            impact_preview_json=body.impact_preview,
            user_id=user.id,
            username=user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {
        "id": new_layer.id,
        "parent_annotation_id": new_layer.parent_annotation_id,
        "version_number": new_layer.version_number,
        "status": new_layer.status,
    }


@router.get("/{process_id}")
def get_process_detail(process_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "process_intel", "*", "view")
    proc = _get_org_process(db, user.organization_id, process_id)
    versions = (
        db.query(ProcessVersion)
        .filter(ProcessVersion.process_id == proc.id)
        .order_by(ProcessVersion.version_number.desc())
        .all()
    )
    active_ver = next((v for v in versions if v.id == proc.active_version_id), versions[0] if versions else None)
    acts = (
        db.query(ProcessActivity)
        .filter(ProcessActivity.process_version_id == active_ver.id)
        .order_by(ProcessActivity.order_index)
        .all()
        if active_ver
        else []
    )
    flows = (
        db.query(ProcessFlow)
        .filter(ProcessFlow.process_version_id == active_ver.id)
        .order_by(ProcessFlow.order_index)
        .all()
        if active_ver
        else []
    )
    lanes = (
        db.query(ProcessLane)
        .filter(ProcessLane.process_version_id == active_ver.id)
        .order_by(ProcessLane.order_index)
        .all()
        if active_ver
        else []
    )
    links = (
        db.query(ProcessDatasetLink)
        .filter(ProcessDatasetLink.process_id == proc.id)
        .order_by(ProcessDatasetLink.updated_at.desc())
        .all()
    )
    rules = (
        db.query(ProcessBottleneckRule)
        .filter(
            ProcessBottleneckRule.organization_id == user.organization_id,
            ProcessBottleneckRule.process_id == proc.id,
        )
        .order_by(ProcessBottleneckRule.version_number.desc())
        .all()
    )
    latest_snap = (
        db.query(ProcessAnalysisSnapshot)
        .filter(ProcessAnalysisSnapshot.process_id == proc.id)
        .order_by(ProcessAnalysisSnapshot.created_at.desc())
        .first()
    )
    suggestions = (
        db.query(ProcessImprovementSuggestion)
        .filter(ProcessImprovementSuggestion.process_id == proc.id)
        .order_by(ProcessImprovementSuggestion.created_at.desc())
        .limit(30)
        .all()
    )
    active_validation = (
        parse_and_validate_bpmn_xml(active_ver.bpmn_xml)
        if active_ver and active_ver.bpmn_xml
        else None
    )
    return {
        "process": {
            "id": proc.id,
            "code": proc.code,
            "name": proc.name,
            "source_process_name": proc.source_process_name,
            "description": proc.description,
            "category": proc.category,
            "status": proc.status,
            "active_version_id": proc.active_version_id,
            "linked_dataset_id": proc.linked_dataset_id,
        },
        "versions": [
            {
                "id": v.id,
                "version_number": v.version_number,
                "status": v.status,
                "is_immutable": v.is_immutable,
                "schematic_mode": v.schematic_mode,
                "source_image_id": v.source_image_id,
                "changelog": v.changelog,
                "source_type": v.source_type,
                "published_at": v.published_at,
                "created_at": v.created_at,
            }
            for v in versions
        ],
        "active_version": {
            "id": active_ver.id,
            "version_number": active_ver.version_number,
            "status": active_ver.status,
            "is_immutable": active_ver.is_immutable,
            "schematic_mode": active_ver.schematic_mode,
            "source_image_id": active_ver.source_image_id,
            "image_url": f"/api/v1/processes/images/{active_ver.source_image_id}/preview?processed=false"
            if active_ver.source_image_id
            else None,
            "image_regions": active_ver.image_regions_json or [],
            "bpmn_xml": active_ver.bpmn_xml,
            "validation": {
                "valid": active_validation["valid"],
                "publishable": active_validation.get("publishable", True),
                "errors": active_validation["errors"],
                "structural_errors": active_validation.get("structural_errors") or [],
                "warnings": active_validation["warnings"],
                "issues": active_validation.get("issues") or [],
            }
            if active_validation
            else None,
        }
        if active_ver
        else None,
        "lanes": [{"id": l.id, "lane_key": l.lane_key, "name": l.name} for l in lanes],
        "activities": [
            {
                "id": a.id,
                "stable_step_id": a.stable_step_id,
                "bpmn_element_id": a.bpmn_element_id,
                "name": a.name,
                "activity_type": a.activity_type,
                "lane_key": a.lane_key,
                "sla_hours": a.sla_hours,
                "description": (a.metadata_json or {}).get("description", ""),
            }
            for a in acts
        ],
        "flows": [
            {
                "id": f.id,
                "bpmn_element_id": f.bpmn_element_id,
                "flow_type": f.flow_type,
                "source_element_id": f.source_element_id,
                "target_element_id": f.target_element_id,
                "label": f.label,
                "condition_expression": f.condition_expression,
                "is_default": bool(f.is_default),
            }
            for f in flows
        ],
        "dataset_links": [
            {
                "id": lk.id,
                "source_mode": lk.source_mode,
                "dataset_id": lk.dataset_id,
                "data_source_id": lk.data_source_id,
                "table_or_query": lk.table_or_query,
                "column_mapping": lk.column_mapping_json,
                "is_confirmed": lk.is_confirmed,
                "confirmed_at": lk.confirmed_at,
            }
            for lk in links
        ],
        "bottleneck_rules": [
            {
                "id": r.id,
                "version_number": r.version_number,
                "name": r.name,
                "formula_expression": r.formula_expression,
                "warning_threshold": r.warning_threshold,
                "critical_threshold": r.critical_threshold,
                "is_active": r.is_active,
            }
            for r in rules
        ],
        "latest_snapshot_id": latest_snap.id if latest_snap else None,
        "suggestions": [
            {
                "id": s.id,
                "target_step_name": s.target_step_name,
                "category": s.category,
                "title": s.title,
                "rationale": s.rationale,
                "evidence": s.evidence_json,
                "expected_impact": s.expected_impact_json,
                "status": s.status,
                "decision_note": s.decision_note,
            }
            for s in suggestions
        ],
    }


@router.get("/{process_id}/versions/diff")
def diff_process_versions(
    process_id: str,
    version_a_id: str,
    version_b_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    _get_org_process(db, user.organization_id, process_id)
    va = db.query(ProcessVersion).filter(ProcessVersion.id == version_a_id, ProcessVersion.process_id == process_id).first()
    vb = db.query(ProcessVersion).filter(ProcessVersion.id == version_b_id, ProcessVersion.process_id == process_id).first()
    if not va or not vb:
        raise HTTPException(status_code=404, detail="نسخه‌های مورد نظر برای مقایسه یافت نشدند.")
    return compare_process_versions(db, va, vb)


@router.get("/{process_id}/versions/{version_id}")
def get_process_version_detail(
    process_id: str,
    version_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(
            ProcessVersion.id == version_id,
            ProcessVersion.process_id == process_id,
            ProcessVersion.organization_id == user.organization_id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرآیند یافت نشد.")
    parsed = (
        parse_and_validate_bpmn_xml(ver.bpmn_xml)
        if ver.schematic_mode != "image_overlay" and (ver.bpmn_xml or "").strip()
        else None
    )
    return {
        "id": ver.id,
        "version_number": ver.version_number,
        "status": ver.status,
        "is_immutable": ver.is_immutable,
        "schematic_mode": ver.schematic_mode,
        "source_image_id": ver.source_image_id,
        "image_url": f"/api/v1/processes/images/{ver.source_image_id}/preview?processed=false" if ver.source_image_id else None,
        "image_regions": ver.image_regions_json or [],
        "changelog": ver.changelog,
        "bpmn_xml": ver.bpmn_xml,
        "validation": {
            "valid": parsed["valid"],
            "publishable": parsed.get("publishable", True),
            "errors": parsed["errors"],
            "structural_errors": parsed.get("structural_errors") or [],
            "warnings": parsed["warnings"],
            "issues": parsed.get("issues") or [],
        }
        if parsed
        else None,
    }


@router.post("/{process_id}/versions/{version_id}/activate")
def activate_specific_process_version(
    process_id: str,
    version_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(
            ProcessVersion.id == version_id,
            ProcessVersion.process_id == proc.id,
            ProcessVersion.organization_id == user.organization_id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه مورد نظر یافت نشد.")
    activate_process_version(
        db,
        process=proc,
        version=ver,
        user_id=user.id,
        username=user.username,
    )
    return {
        "process_id": proc.id,
        "active_version_id": proc.active_version_id,
        "version_number": ver.version_number,
        "schematic_mode": ver.schematic_mode,
    }


@router.put("/{process_id}/versions/{version_id}/image-regions")
def save_version_image_overlay_regions(
    process_id: str,
    version_id: str,
    body: UpdateImageRegionsRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(
            ProcessVersion.id == version_id,
            ProcessVersion.process_id == proc.id,
            ProcessVersion.organization_id == user.organization_id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرآیند یافت نشد.")
    updated_ver = update_image_overlay_regions(
        db,
        process=proc,
        version=ver,
        regions=[r.model_dump() for r in body.regions],
        user_id=user.id,
    )
    record_audit(
        db,
        user.organization_id,
        "process_image_regions_updated",
        "process_version",
        resource_id=updated_ver.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"process_id": proc.id, "regions_count": len(updated_ver.image_regions_json or [])},
    )
    return {
        "process_id": proc.id,
        "version_id": updated_ver.id,
        "version_number": updated_ver.version_number,
        "schematic_mode": updated_ver.schematic_mode,
        "image_regions": updated_ver.image_regions_json or [],
    }


@router.put("/{process_id}/versions/{version_id}/xml")
def update_draft_version_xml(
    process_id: str,
    version_id: str,
    body: UpdateVersionXmlRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(
            ProcessVersion.id == version_id,
            ProcessVersion.process_id == proc.id,
            ProcessVersion.organization_id == user.organization_id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرآیند یافت نشد.")
    if ver.is_immutable:
        raise HTTPException(status_code=409, detail="نسخه منتشرشده غیرقابل‌تغییر (Immutable) است؛ لطفاً یک پیش‌نویس جدید از روی آن ایجاد کنید.")
    try:
        parsed = sync_process_version_graph(
            db,
            version=ver,
            bpmn_xml=body.bpmn_xml,
            svg_preview=body.svg_preview,
            viewport_json=body.viewport_json,
        )
        if body.changelog is not None:
            ver.changelog = body.changelog
            db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {
        "version_id": ver.id,
        "validation": {
            "valid": parsed["valid"],
            "publishable": parsed.get("publishable", True),
            "errors": parsed["errors"],
            "structural_errors": parsed.get("structural_errors") or [],
            "warnings": parsed["warnings"],
            "issues": parsed.get("issues") or [],
        },
        "activities_count": len(parsed["activities"]),
        "flows_count": len(parsed["flows"]),
    }


@router.post("/{process_id}/versions/{version_id}/publish")
def publish_version_endpoint(
    process_id: str,
    version_id: str,
    body: PublishVersionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "publish", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(ProcessVersion.id == version_id, ProcessVersion.process_id == proc.id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه فرآیند یافت نشد.")
    try:
        pub = publish_process_version(
            db,
            process=proc,
            version=ver,
            user_id=user.id,
            username=user.username,
            changelog=body.changelog,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"version_id": pub.id, "version_number": pub.version_number, "status": pub.status, "is_immutable": pub.is_immutable}


@router.post("/{process_id}/versions/{version_id}/clone-draft")
def clone_version_endpoint(
    process_id: str,
    version_id: str,
    body: CloneVersionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "design", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = (
        db.query(ProcessVersion)
        .filter(ProcessVersion.id == version_id, ProcessVersion.process_id == proc.id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه مبدا یافت نشد.")
    draft = clone_version_to_draft(
        db,
        process=proc,
        source_version=ver,
        user_id=user.id,
        changelog=body.changelog,
    )
    proc.active_version_id = draft.id
    db.commit()
    return {"version_id": draft.id, "version_number": draft.version_number, "status": draft.status, "bpmn_xml": draft.bpmn_xml}


@router.post("/{process_id}/dataset-link")
def create_or_update_dataset_link(
    process_id: str,
    body: DatasetLinkRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "manage_mapping", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    if body.source_mode == "external_db":
        if not body.data_source_id:
            raise HTTPException(status_code=422, detail="در حالت آنلاین انتخاب پایگاه‌داده ثبت‌شده الزامی است.")
        src = get_data_source_for_org(db, body.data_source_id, user.organization_id)
        enforce_permission(db, user, "data_source", src.id, "view")
        if not (body.table_or_query or "").strip():
            raise HTTPException(status_code=422, detail="نام جدول یا کوئری خواندنی (SELECT) الزامی است.")
        import re as _re
        if _re.match(r"^\s*(SELECT|WITH)\b", body.table_or_query.strip(), _re.I):
            dialect = sql_dialect_for_source(src.source_type)
            try:
                validate_readonly_sql(body.table_or_query.strip(), dialect=dialect)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"کوئری باید فقط خواندنی (SELECT) باشد: {exc}")
    elif body.source_mode == "offline_dataset" and body.dataset_id:
        ds = get_dataset_for_org(db, body.dataset_id, user.organization_id)
        enforce_permission(db, user, "dataset", ds.id, "view")

    link = ProcessDatasetLink(
        organization_id=user.organization_id,
        process_id=proc.id,
        process_version_id=body.process_version_id or proc.active_version_id,
        source_mode=body.source_mode,
        dataset_id=body.dataset_id,
        data_source_id=body.data_source_id,
        table_or_query=body.table_or_query,
        column_mapping_json=body.column_mapping,
        provenance_json={"linked_by": user.username, "source_mode": body.source_mode},
    )
    db.add(link)
    if body.dataset_id:
        proc.linked_dataset_id = body.dataset_id
    db.commit()
    db.refresh(link)
    return {
        "link_id": link.id,
        "source_mode": link.source_mode,
        "dataset_id": link.dataset_id,
        "data_source_id": link.data_source_id,
        "table_or_query": link.table_or_query,
    }


@router.get("/{process_id}/step-mappings/suggest")
def suggest_process_step_mappings(
    process_id: str,
    link_id: str,
    process_version_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    proc = _get_org_process(db, user.organization_id, process_id)
    link = (
        db.query(ProcessDatasetLink)
        .filter(ProcessDatasetLink.id == link_id, ProcessDatasetLink.process_id == proc.id)
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="اتصال منبع داده فرآیند یافت نشد.")
    ver = db.query(ProcessVersion).filter(ProcessVersion.id == (process_version_id or link.process_version_id or proc.active_version_id)).first()
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه مدل BPMN یافت نشد.")
    try:
        return suggest_step_mappings(db, user=user, process_version=ver, link=link)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))


@router.post("/{process_id}/step-mappings/confirm")
def confirm_process_step_mappings(
    process_id: str,
    body: ConfirmMappingsRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "manage_mapping", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    link = (
        db.query(ProcessDatasetLink)
        .filter(ProcessDatasetLink.id == body.link_id, ProcessDatasetLink.process_id == proc.id)
        .first()
    )
    if not link:
        raise HTTPException(status_code=404, detail="اتصال منبع داده فرآیند یافت نشد.")
    ver = db.query(ProcessVersion).filter(ProcessVersion.id == (body.process_version_id or link.process_version_id or proc.active_version_id)).first()
    if not ver:
        raise HTTPException(status_code=404, detail="نسخه مدل BPMN یافت نشد.")
    review = save_confirmed_step_mappings(
        db,
        user=user,
        link=link,
        process_version=ver,
        mappings=[m.model_dump() for m in body.mappings],
        review_notes=body.review_notes,
    )
    record_audit(
        db,
        user.organization_id,
        "process_step_mappings_confirmed",
        "process_mapping_review",
        resource_id=review.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"process_id": proc.id, "matched_count": review.matched_count},
    )
    return {"review_id": review.id, "matched_count": review.matched_count, "unmatched_bpmn_count": review.unmatched_bpmn_count}


@router.post("/{process_id}/analyze")
def analyze_process_endpoint(
    process_id: str,
    body: AnalyzeProcessRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ver = db.query(ProcessVersion).filter(ProcessVersion.id == body.process_version_id).first() if body.process_version_id else None
    link = db.query(ProcessDatasetLink).filter(ProcessDatasetLink.id == body.link_id).first() if body.link_id else None
    try:
        res = run_process_mining_v13(
            db,
            user=user,
            process=proc,
            version=ver,
            link=link,
            source_mode=body.source_mode,
            date_from=body.date_from,
            date_to=body.date_to,
            step_names=body.step_names,
            only_bottlenecks=body.only_bottlenecks,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return res


@router.get("/{process_id}/snapshots/latest")
def get_latest_process_snapshot(
    process_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    _get_org_process(db, user.organization_id, process_id)
    snap = (
        db.query(ProcessAnalysisSnapshot)
        .filter(
            ProcessAnalysisSnapshot.process_id == process_id,
            ProcessAnalysisSnapshot.organization_id == user.organization_id,
        )
        .order_by(ProcessAnalysisSnapshot.created_at.desc())
        .first()
    )
    if not snap:
        return {"snapshot": None}
    bn_rows = (
        db.query(ProcessBottleneckResult)
        .filter(ProcessBottleneckResult.snapshot_id == snap.id)
        .order_by(ProcessBottleneckResult.rank_order)
        .all()
    )
    devs = (
        db.query(ProcessDeviation)
        .filter(ProcessDeviation.snapshot_id == snap.id)
        .limit(100)
        .all()
    )
    suggs = (
        db.query(ProcessImprovementSuggestion)
        .filter(ProcessImprovementSuggestion.snapshot_id == snap.id)
        .all()
    )
    anns = (
        db.query(AnalyticalAnnotationLayer)
        .filter(
            AnalyticalAnnotationLayer.organization_id == user.organization_id,
            AnalyticalAnnotationLayer.domain == "process_intel",
            AnalyticalAnnotationLayer.target_ref_id == process_id,
            AnalyticalAnnotationLayer.status == "active",
        )
        .order_by(AnalyticalAnnotationLayer.created_at.desc())
        .all()
    )
    snap_summary = dict(snap.summary_json or {})
    snap_ds_ver = snap_summary.get("dataset_data_version")
    cur_ds_ver = None
    is_stale = False
    if snap.dataset_id:
        cur_ds = db.query(Dataset).filter(Dataset.id == snap.dataset_id).first()
        if cur_ds:
            cur_ds_ver = cur_ds.data_version
            if snap_ds_ver is not None and int(cur_ds.data_version) != int(snap_ds_ver):
                is_stale = True
    return {
        "snapshot_id": snap.id,
        "process_id": snap.process_id,
        "process_version_id": snap.process_version_id,
        "source_mode": snap.source_mode,
        "source_provenance": snap_summary.get("source_provenance"),
        "snapshot_dataset_data_version": snap_ds_ver,
        "current_dataset_data_version": cur_ds_ver,
        "is_stale": is_stale,
        "contract_version": snap_summary.get("contract_version"),
        "total_rows": snap.total_rows,
        "total_cases": snap.total_cases,
        "conformance_rate": snap.conformance_rate,
        "summary": {**snap_summary, "is_stale": is_stale, "current_dataset_data_version": cur_ds_ver},
        "process_kpis": snap.kpis_json,
        "overall_metrics": snap_summary.get("overall_metrics") or {},
        "ordering_report": snap_summary.get("ordering_report") or {},
        "data_quality": snap_summary.get("data_quality") or {},
        "rework_intelligence": snap_summary.get("rework_intelligence") or {},
        "organizational_analytics": snap_summary.get("organizational_analytics") or {},
        "designed_vs_actual": snap_summary.get("designed_vs_actual") or {},
        "uncomputable_metrics": snap.uncomputable_metrics_json,
        "steps": [
            {
                "stable_step_id": b.stable_step_id,
                "bpmn_element_id": b.bpmn_element_id,
                "step_name": b.step_name,
                "kpis": b.kpis_json,
                "bottleneck_score": b.bottleneck_score,
                "bottleneck_level": b.bottleneck_level,
                "bottleneck_categories": (b.kpis_json or {}).get("bottleneck_categories"),
                "dominant_category": (b.kpis_json or {}).get("dominant_category"),
                "dominant_category_fa": (b.kpis_json or {}).get("dominant_category_fa"),
                "rank_order": b.rank_order,
            }
            for b in bn_rows
        ],
        "variants": snap.variants_json,
        "transitions": snap.transitions_json,
        "deviations": [
            {
                "id": d.id,
                "deviation_type": d.deviation_type,
                "case_code": d.case_code,
                "from_step": d.from_step,
                "to_step": d.to_step,
                "expected_step": d.expected_step,
                "severity": d.severity,
                "frequency": d.frequency,
                "description": d.description,
            }
            for d in devs
        ],
        "suggestions": [
            {
                "id": s.id,
                "target_step_name": s.target_step_name,
                "category": s.category,
                "title": s.title,
                "rationale": s.rationale,
                "evidence": s.evidence_json,
                "expected_impact": s.expected_impact_json,
                "status": s.status,
            }
            for s in suggs
        ],
        "annotation_overlays": [
            {
                "id": a.id,
                "layer_type": a.layer_type,
                "version_number": a.version_number,
                "title": a.title,
                "payload": a.payload_json,
                "is_approved_causation": a.is_approved_causation,
                "approval_evidence": a.approval_evidence,
                "reason": a.reason,
                "created_at": a.created_at,
            }
            for a in anns
        ],
    }


@router.post("/{process_id}/bottleneck-rules/preview")
def preview_process_bottleneck_rule(
    process_id: str,
    body: BottleneckPreviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view")
    _get_org_process(db, user.organization_id, process_id)
    try:
        return preview_bottleneck_formula(
            db,
            organization_id=user.organization_id,
            process_id=process_id,
            formula_expression=body.formula_expression,
            warning_threshold=body.warning_threshold,
            critical_threshold=body.critical_threshold,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/{process_id}/bottleneck-rules")
def save_process_bottleneck_rule(
    process_id: str,
    body: BottleneckRuleRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "edit_analytics", ip_address=get_client_ip(request))
    proc = _get_org_process(db, user.organization_id, process_id)
    ok, err_msg, _ = validate_formula_ast_only(body.formula_expression, allowed_vars=BOTTLENECK_ALLOWED_VARS)
    if not ok:
        raise HTTPException(status_code=422, detail=err_msg or "فرمول نامعتبر است.")

    if body.critical_threshold <= body.warning_threshold:
        raise HTTPException(status_code=422, detail="آستانه بحرانی باید بزرگ‌تر از آستانه هشدار باشد.")

    prev_rules = (
        db.query(ProcessBottleneckRule)
        .filter(
            ProcessBottleneckRule.organization_id == user.organization_id,
            ProcessBottleneckRule.process_id == proc.id,
        )
        .all()
    )
    max_ver = max((r.version_number for r in prev_rules), default=0)
    for r in prev_rules:
        r.is_active = False

    rule = ProcessBottleneckRule(
        organization_id=user.organization_id,
        process_id=proc.id,
        version_number=max_ver + 1,
        name=body.name.strip(),
        formula_expression=body.formula_expression.strip(),
        weights_json=body.weights,
        warning_threshold=body.warning_threshold,
        critical_threshold=body.critical_threshold,
        validation_status="validated",
        is_active=True,
        created_by=user.id,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    record_audit(
        db,
        user.organization_id,
        "process_bottleneck_rule_saved",
        "process_bottleneck_rule",
        resource_id=rule.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"process_id": proc.id, "formula": rule.formula_expression},
    )
    return {"id": rule.id, "version_number": rule.version_number, "name": rule.name, "formula_expression": rule.formula_expression}


@router.post("/{process_id}/suggestions/{suggestion_id}/decide")
def decide_improvement_suggestion(
    process_id: str,
    suggestion_id: str,
    body: SuggestionDecisionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "approve_suggestions", ip_address=get_client_ip(request))
    _get_org_process(db, user.organization_id, process_id)
    sugg = (
        db.query(ProcessImprovementSuggestion)
        .filter(
            ProcessImprovementSuggestion.id == suggestion_id,
            ProcessImprovementSuggestion.process_id == process_id,
            ProcessImprovementSuggestion.organization_id == user.organization_id,
        )
        .first()
    )
    if not sugg:
        raise HTTPException(status_code=404, detail="پیشنهاد بهبود یافت نشد.")
    sugg.status = body.status
    sugg.approved_by = user.id
    sugg.approved_at = datetime.now(timezone.utc)
    sugg.decision_note = body.decision_note.strip()
    db.commit()
    record_audit(
        db,
        user.organization_id,
        f"process_suggestion_{body.status}",
        "process_improvement_suggestion",
        resource_id=sugg.id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"title": sugg.title, "note": sugg.decision_note},
    )
    return {"id": sugg.id, "status": sugg.status, "decision_note": sugg.decision_note}


@router.get("/{process_id}/instances")
def list_process_instances(
    process_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "process_intel", "*", "view_case_details")
    _get_org_process(db, user.organization_id, process_id)
    insts = (
        db.query(ProcessInstance)
        .filter(
            ProcessInstance.organization_id == user.organization_id,
            ProcessInstance.process_id == process_id,
        )
        .order_by(ProcessInstance.started_at.desc())
        .limit(100)
        .all()
    )
    out = []
    for inst in insts:
        evs = (
            db.query(ProcessInstanceEvent)
            .filter(ProcessInstanceEvent.instance_id == inst.id)
            .order_by(ProcessInstanceEvent.started_at)
            .all()
        )
        out.append(
            {
                "id": inst.id,
                "case_code": inst.case_code,
                "source_type": inst.source_type,
                "form_submission_id": inst.form_submission_id,
                "current_step_id": inst.current_step_id,
                "status": inst.status,
                "started_at": inst.started_at,
                "completed_at": inst.completed_at,
                "events": [
                    {
                        "id": e.id,
                        "activity_name": e.activity_name,
                        "stable_step_id": e.stable_step_id,
                        "actor_name": e.actor_name,
                        "status": e.status,
                        "wait_hours": e.wait_hours,
                        "processing_hours": e.processing_hours,
                        "sla_hours": e.sla_hours,
                        "started_at": e.started_at,
                        "ended_at": e.ended_at,
                    }
                    for e in evs
                ],
            }
        )
    return out
