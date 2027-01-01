"""Image-to-BPMN & PDF-to-BPMN Extraction Engine (Local CV + OCR + Optional Vision AI)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Any, Callable, Optional

from defusedxml import ElementTree as SafeET
import numpy as np
from PIL import Image, ImageFilter, ImageOps
import pypdfium2 as pdfium
from sqlalchemy.orm import Session

from app.config import settings
from app.core.security import decrypt_secret
from app.engines.bpmn_manager import (
    build_bpmn_xml_from_graph,
    create_process_with_initial_version,
    sync_process_version_graph,
)
from app.engines.connectors import _ssrf_safe_http_request
from app.models.common import gen_uuid
from app.models.identity import Organization
from app.models.process_bpm import (
    ProcessDefinition,
    ProcessExtractionElement,
    ProcessExtractionJob,
    ProcessSourceImage,
    ProcessVersion,
)

Image.MAX_IMAGE_PIXELS = 25_000_000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".pdf", ".svg"}
ALLOWED_MIMES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/tiff",
    "application/pdf",
    "image/svg+xml",
}


def _storage_dir(organization_id: str) -> Path:
    base = Path(settings.DATA_DIR).resolve() / "process_images" / re.sub(r"[^A-Za-z0-9_\-]", "_", organization_id)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _detect_magic_mime(raw: bytes, ext: str) -> Optional[str]:
    if len(raw) < 8:
        return None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    if ext == ".pdf" and b"%PDF-" in raw[:1024]:
        return "application/pdf"
    if ext == ".svg":
        head = raw[:4096].lstrip().lower()
        if head.startswith(b"<?xml") or head.startswith(b"<svg"):
            return "image/svg+xml"
    return None


def _render_pdf_page_to_png(pdf_path: Path, page_number: int, out_png: Path) -> tuple[int, int, int]:
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        total_pages = len(doc)
        if total_pages <= 0:
            raise ValueError("فایل PDF فاقد صفحه است.")
        idx = max(0, min(total_pages - 1, int(page_number) - 1))
        page = doc[idx]
        bitmap = page.render(scale=2.2)
        pil_img = bitmap.to_pil().convert("RGB")
        pil_img.save(out_png, format="PNG")
        return total_pages, pil_img.width, pil_img.height
    finally:
        doc.close()


def _preprocess_diagram_image(
    src_path: Path,
    out_processed_path: Path,
    *,
    contrast_boost: bool = True,
    denoise: bool = True,
    binarize: bool = True,
) -> tuple[int, int, dict[str, Any]]:
    with Image.open(src_path) as im:
        rgb = im.convert("RGB")
        orig_w, orig_h = rgb.size
        gray = ImageOps.grayscale(rgb)
        if denoise:
            gray = gray.filter(ImageFilter.MedianFilter(size=3))
        if contrast_boost:
            gray = ImageOps.autocontrast(gray, cutoff=1)

        arr = np.asarray(gray, dtype=np.uint8)
        # Otsu threshold calculation via numpy histogram
        hist, _ = np.histogram(arr.ravel(), bins=256, range=(0, 256))
        total = arr.size or 1
        sum_total = float(np.dot(np.arange(256), hist))
        sum_b = 0.0
        w_b = 0
        var_max = 0.0
        thresh = 160
        for t in range(256):
            w_b += int(hist[t])
            if w_b == 0:
                continue
            w_f = total - w_b
            if w_f == 0:
                break
            sum_b += float(t * hist[t])
            m_b = sum_b / w_b
            m_f = (sum_total - sum_b) / w_f
            var_between = float(w_b) * float(w_f) * ((m_b - m_f) ** 2)
            if var_between > var_max:
                var_max = var_between
                thresh = t

        if binarize:
            bin_arr = np.where(arr <= max(60, min(215, thresh)), 0, 255).astype(np.uint8)
            proc_img = Image.fromarray(bin_arr, mode="L")
        else:
            proc_img = gray
        proc_img.save(out_processed_path, format="PNG")
        return orig_w, orig_h, {
            "otsu_threshold": int(thresh),
            "contrast_boost": contrast_boost,
            "denoise": denoise,
            "binarize": binarize,
        }


def save_uploaded_process_source(
    db: Session,
    *,
    organization_id: str,
    user_id: str,
    filename: str,
    raw_bytes: bytes,
    process_id: Optional[str] = None,
    selected_page: int = 1,
    preprocess_config: Optional[dict[str, Any]] = None,
) -> ProcessSourceImage:
    if not raw_bytes:
        raise ValueError("فایل آپلودشده خالی است.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("حجم فایل نباید بیشتر از ۲۵ مگابایت باشد.")

    ext = Path(filename or "diagram.png").suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError("تنها فرمت‌های تصویر PNG, JPG, WEBP, SVG, TIFF و سند PDF مجاز هستند.")

    mime = _detect_magic_mime(raw_bytes, ext)
    if not mime or mime not in ALLOWED_MIMES:
        raise ValueError("امضای باینری فایل با فرمت تصویر/PDF معتبر مطابقت ندارد.")

    if mime == "image/svg+xml":
        txt = raw_bytes.decode("utf-8", errors="ignore")
        if re.search(r"<\s*script\b|on\w+\s*=|javascript:", txt, re.IGNORECASE):
            raise ValueError("فایل SVG حاوی اسکریپت غیرمجاز است و مسدود شد.")
        try:
            SafeET.fromstring(txt)
        except Exception as exc:
            raise ValueError(f"ساختار فایل SVG معتبر نیست: {exc}") from exc

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    safe_stem = re.sub(r"[^A-Za-z0-9_\-]", "_", Path(filename).stem)[:64] or "diagram"
    store_dir = _storage_dir(organization_id)
    uid = gen_uuid()[:12]
    orig_path = store_dir / f"{uid}_{safe_stem}{ext}"
    orig_path.write_bytes(raw_bytes)

    proc_path = store_dir / f"{uid}_{safe_stem}_processed.png"
    cfg = dict(preprocess_config or {})

    page_count = 1
    if mime == "image/svg+xml":
        proc_path = orig_path
        w, h, meta = 1200, 800, {"svg": True}
    elif mime == "application/pdf":
        raster_png = store_dir / f"{uid}_{safe_stem}_page{selected_page}.png"
        page_count, _, _ = _render_pdf_page_to_png(orig_path, selected_page, raster_png)
        w, h, meta = _preprocess_diagram_image(
            raster_png,
            proc_path,
            contrast_boost=bool(cfg.get("contrast_boost", True)),
            denoise=bool(cfg.get("denoise", True)),
            binarize=bool(cfg.get("binarize", True)),
        )
    else:
        w, h, meta = _preprocess_diagram_image(
            orig_path,
            proc_path,
            contrast_boost=bool(cfg.get("contrast_boost", True)),
            denoise=bool(cfg.get("denoise", True)),
            binarize=bool(cfg.get("binarize", True)),
        )

    src = ProcessSourceImage(
        organization_id=organization_id,
        process_id=process_id,
        original_filename=filename[:255],
        mime_type=mime,
        file_size_bytes=len(raw_bytes),
        sha256_hash=sha256_hex,
        original_file_path=str(orig_path),
        processed_file_path=str(proc_path),
        page_count=page_count,
        selected_page=max(1, min(page_count, int(selected_page))),
        width_px=w,
        height_px=h,
        preprocess_config_json={**cfg, **meta},
        uploaded_by=user_id,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def _detect_shapes_local_cv(proc_img_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pure-NumPy connected-component shape & horizontal-lane detector on binarized process diagrams."""
    with Image.open(proc_img_path) as im:
        orig_w, orig_h = im.size
        scale = min(1.0, 900.0 / max(1, orig_w))
        tw = max(64, int(orig_w * scale))
        th = max(64, int(orig_h * scale))
        small = im.convert("L").resize((tw, th), Image.Resampling.NEAREST)
        arr = np.asarray(small, dtype=np.uint8)

    ink = arr < 140
    # Detect horizontal lane dividers spanning > 65% of image width
    row_density = ink.mean(axis=1)
    lane_rows = [int(r) for r in np.where(row_density > 0.65)[0]]
    lanes: list[dict[str, Any]] = []
    if lane_rows:
        clusters: list[int] = [lane_rows[0]]
        for r in lane_rows[1:]:
            if r - clusters[-1] > 18:
                clusters.append(r)
        if len(clusters) >= 2:
            for idx in range(len(clusters) - 1):
                lanes.append(
                    {
                        "lane_key": f"Lane_{idx + 1}",
                        "name": f"نقش / واحد {idx + 1}",
                        "y_min": round(clusters[idx] / scale, 1),
                        "y_max": round(clusters[idx + 1] / scale, 1),
                    }
                )

    # Break thin 1-4px connector bridges between shapes so connected flowchart nodes segment individually
    col_ink_counts = ink.sum(axis=0)
    row_ink_counts = ink.sum(axis=1)
    seg_ink = ink.copy()
    thin_cols = np.where((col_ink_counts > 0) & (col_ink_counts <= 6))[0]
    for cx in thin_cols:
        ys_c = np.where(seg_ink[:, cx])[0]
        if len(ys_c) <= 6:
            seg_ink[ys_c, cx] = False
    thin_rows = np.where((row_ink_counts > 0) & (row_ink_counts <= 6))[0]
    for ry in thin_rows:
        xs_r = np.where(seg_ink[ry, :])[0]
        if len(xs_r) <= 6:
            seg_ink[ry, xs_r] = False

    # 4-connected component clustering via fast BFS on downsampled grid
    visited = np.zeros_like(seg_ink, dtype=bool)
    shapes: list[dict[str, Any]] = []
    min_box = max(14, int(min(tw, th) * 0.025))
    max_box_area = tw * th * 0.45

    ys, xs = np.where(seg_ink)
    for start_y, start_x in zip(ys.tolist(), xs.tolist()):
        if visited[start_y, start_x]:
            continue
        q = deque([(start_y, start_x)])
        visited[start_y, start_x] = True
        min_x = max_x = start_x
        min_y = max_y = start_y
        count = 0
        while q:
            cy, cx = q.popleft()
            count += 1
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < th and 0 <= nx < tw and seg_ink[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))

        bw = max_x - min_x + 1
        bh = max_y - min_y + 1
        area = bw * bh
        if bw < min_box or bh < min_box or area > max_box_area:
            continue
        if bw > tw * 0.88 and bh < 16:
            continue

        aspect = bw / max(1, bh)
        patch = ink[min_y : max_y + 1, min_x : max_x + 1]
        border_ink = (
            float(patch[0, :].mean())
            + float(patch[-1, :].mean())
            + float(patch[:, 0].mean())
            + float(patch[:, -1].mean())
        ) / 4.0

        # Heuristic BPMN shape classification
        if 0.72 <= aspect <= 1.38 and bw <= tw * 0.14 and bh <= th * 0.14:
            # Distinguish circle (event) vs diamond (gateway) by corner emptiness
            c_sz = max(2, min(bw, bh) // 5)
            corners = (
                float(patch[:c_sz, :c_sz].mean())
                + float(patch[:c_sz, -c_sz:].mean())
                + float(patch[-c_sz:, :c_sz].mean())
                + float(patch[-c_sz:, -c_sz:].mean())
            ) / 4.0
            if border_ink < 0.28 and corners < 0.15:
                etype = "exclusiveGateway"
                conf = 0.76
            else:
                etype = "startEvent"
                conf = 0.74
        elif aspect >= 1.15 and bw >= 26:
            etype = "userTask"
            conf = 0.84 if border_ink > 0.35 else 0.70
        else:
            continue

        sx = round(min_x / scale, 1)
        sy = round(min_y / scale, 1)
        sw = round(bw / scale, 1)
        sh = round(bh / scale, 1)

        lane_name = ""
        cy_orig = sy + sh / 2.0
        for ln in lanes:
            if ln["y_min"] <= cy_orig <= ln["y_max"]:
                lane_name = ln["lane_key"]
                break

        shapes.append(
            {
                "element_type": etype,
                "bbox": {"x": sx, "y": sy, "width": sw, "height": sh},
                "confidence": conf,
                "lane_key": lane_name,
            }
        )

    # Deduplicate overlapping boxes & sort left-to-right (top-to-bottom per row)
    deduped: list[dict[str, Any]] = []
    for sh_obj in sorted(shapes, key=lambda s: s["bbox"]["width"] * s["bbox"]["height"], reverse=True):
        bx = sh_obj["bbox"]
        overlaps = False
        for ex in deduped:
            eb = ex["bbox"]
            if (
                bx["x"] >= eb["x"] - 8
                and bx["y"] >= eb["y"] - 8
                and bx["x"] + bx["width"] <= eb["x"] + eb["width"] + 8
                and bx["y"] + bx["height"] <= eb["y"] + eb["height"] + 8
            ):
                overlaps = True
                break
        if not overlaps:
            deduped.append(sh_obj)

    deduped.sort(key=lambda s: (round(s["bbox"]["y"] / 110.0), s["bbox"]["x"]))
    if len(deduped) >= 2:
        if deduped[0]["element_type"] == "startEvent":
            pass
        if deduped[-1]["element_type"] == "startEvent":
            deduped[-1]["element_type"] = "endEvent"

    return deduped[:60], lanes


def _ocr_crop_tesseract(img: Image.Image, bbox: dict[str, Any], lang: str) -> str:
    tess = shutil.which("tesseract")
    if not tess:
        return ""
    x = max(0, int(bbox["x"]))
    y = max(0, int(bbox["y"]))
    w = max(8, int(bbox["width"]))
    h = max(8, int(bbox["height"]))
    crop = img.crop((x, y, min(img.width, x + w), min(img.height, y + h)))
    tmp_path = settings.DATA_DIR / f"ocr_tmp_{gen_uuid()[:8]}.png"
    try:
        crop.save(tmp_path, format="PNG")
        res = subprocess.run(
            [tess, str(tmp_path), "stdout", "-l", lang.replace("fa", "fas").replace("en", "eng"), "--psm", "6"],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        return re.sub(r"\s+", " ", (res.stdout or "")).strip()
    except Exception:
        return ""
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass


def _extract_via_vision_ai(
    db: Session,
    organization_id: str,
    proc_img_path: Path,
    language_hint: str,
) -> Optional[dict[str, Any]]:
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    cfg = ((org.settings_json or {}).get("vision_ai") or {}) if org else {}
    if not cfg.get("is_enabled"):
        return None
    endpoint = str(cfg.get("endpoint_url") or "").strip()
    if not endpoint:
        return None
    api_key = decrypt_secret(str(cfg["api_key_encrypted"])) if cfg.get("api_key_encrypted") else ""
    img_b64 = base64.b64encode(proc_img_path.read_bytes()).decode("ascii")
    prompt = (
        f"Extract the business process flowchart from this image (language hint: {language_hint}). "
        "Return strict JSON only with keys: "
        '{"lanes": [{"lane_key": "...", "name": "..."}], '
        '"nodes": [{"element_key": "...", "element_type": "startEvent|userTask|serviceTask|exclusiveGateway|parallelGateway|endEvent", "label": "...", "role_or_lane": "...", "confidence": 0.9}], '
        '"flows": [{"source_ref": "...", "target_ref": "...", "label": "...", "condition_expression": "..."}], '
        '"warnings": []}. Never invent unreadable labels; mark low confidence instead.'
    )
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": str(cfg.get("model_name") or "gpt-4o-mini"),
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                ],
            }
        ],
        "temperature": 0.1,
    }
    url = endpoint.rstrip("/") + "/chat/completions"
    resp = _ssrf_safe_http_request("POST", url, headers=headers, json_body=payload, timeout=45.0)
    resp.raise_for_status()
    data = resp.json()
    raw_text = data["choices"][0]["message"]["content"]
    m = re.search(r"\{[\s\S]*\}", raw_text)
    if m:
        return json.loads(m.group(0))
    return None


def run_image_to_bpmn_extraction(
    db: Session,
    *,
    job: ProcessExtractionJob,
    source_image: ProcessSourceImage,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> dict[str, Any]:
    if progress_cb:
        progress_cb(10, 100, "preprocessing_image")

    proc_path = Path(source_image.processed_file_path or source_image.original_file_path)
    if not proc_path.exists():
        raise FileNotFoundError("فایل تصویر فرآیند در فضای ذخیره‌سازی یافت نشد.")

    warnings: list[str] = []
    elements_out: list[dict[str, Any]] = []
    flows_out: list[dict[str, Any]] = []
    lanes_out: list[dict[str, Any]] = []

    ai_result: Optional[dict[str, Any]] = None
    if job.provider_mode == "vision_ai":
        if progress_cb:
            progress_cb(30, 100, "vision_ai_extraction")
        try:
            ai_result = _extract_via_vision_ai(db, job.organization_id, proc_path, job.language_hint)
            if not ai_result:
                warnings.append("ارائه‌دهنده Vision AI فعال و پیکربندی شده یافت نشد؛ استخراج محلی انجام شد.")
        except Exception as exc:
            warnings.append(f"خطای Vision AI ({exc})؛ پردازش با موتور محلی ادامه یافت.")

    if ai_result and isinstance(ai_result.get("nodes"), list) and ai_result["nodes"]:
        lanes_out = list(ai_result.get("lanes") or [])
        for idx, n in enumerate(ai_result["nodes"]):
            elements_out.append(
                {
                    "element_key": str(n.get("element_key") or f"Node_{idx + 1}"),
                    "element_type": str(n.get("element_type") or "userTask"),
                    "label": str(n.get("label") or f"گام {idx + 1}"),
                    "role_or_lane": str(n.get("role_or_lane") or ""),
                    "bbox_json": n.get("bbox") or {"x": 140 + idx * 190, "y": 140, "width": 130, "height": 74},
                    "confidence": float(n.get("confidence") or 0.85),
                    "is_ambiguous": float(n.get("confidence") or 0.85) < 0.72,
                    "warning_text": "" if float(n.get("confidence") or 0.85) >= 0.72 else "اطمینان استخراج پایین؛ نیازمند بازبینی کاربر",
                    "raw_ocr_text": str(n.get("label") or ""),
                }
            )
        for idx, fl in enumerate(ai_result.get("flows") or []):
            flows_out.append(
                {
                    "element_key": f"Flow_{idx + 1}",
                    "source_ref": str(fl.get("source_ref") or ""),
                    "target_ref": str(fl.get("target_ref") or ""),
                    "label": str(fl.get("label") or ""),
                    "condition_expression": str(fl.get("condition_expression") or ""),
                }
            )
        warnings.extend([str(w) for w in (ai_result.get("warnings") or [])])
    else:
        if progress_cb:
            progress_cb(40, 100, "detecting_shapes_and_lanes")
        shapes, lanes_out = _detect_shapes_local_cv(proc_path)
        has_tesseract = bool(shutil.which("tesseract"))
        if not has_tesseract:
            warnings.append("موتور OCR محلی (Tesseract) روی سیستم نصب نیست؛ اشکال هندسی استخراج شدند اما برچسب گام‌ها نیازمند بازبینی و نام‌گذاری است.")

        if progress_cb:
            progress_cb(65, 100, "running_ocr_and_graph_reconstruction")

        with Image.open(proc_path) as ocr_im:
            if not shapes:
                warnings.append("شکل واضح BPMN در تصویر تشخیص داده نشد؛ یک پیش‌نویس استاندارد برای ویرایش دستی ایجاد شد.")
                shapes = [
                    {"element_type": "startEvent", "bbox": {"x": 120, "y": 152, "width": 36, "height": 36}, "confidence": 0.45, "lane_key": ""},
                    {"element_type": "userTask", "bbox": {"x": 240, "y": 133, "width": 140, "height": 74}, "confidence": 0.45, "lane_key": ""},
                    {"element_type": "endEvent", "bbox": {"x": 470, "y": 152, "width": 36, "height": 36}, "confidence": 0.45, "lane_key": ""},
                ]
            for idx, sh in enumerate(shapes):
                etype = sh["element_type"]
                raw_txt = _ocr_crop_tesseract(ocr_im, sh["bbox"], job.language_hint) if has_tesseract else ""
                default_lbl = (
                    "شروع فرآیند"
                    if etype == "startEvent"
                    else ("پایان فرآیند" if etype == "endEvent" else ("تصمیم‌گیری" if "Gateway" in etype else f"گام {idx + 1}"))
                )
                label = raw_txt if raw_txt else default_lbl
                conf = float(sh["confidence"]) if (raw_txt or etype in ("startEvent", "endEvent")) else min(0.58, float(sh["confidence"]))
                is_amb = (not raw_txt and "Task" in etype) or conf < 0.7
                elements_out.append(
                    {
                        "element_key": f"Elem_{idx + 1}",
                        "element_type": etype,
                        "label": label[:240],
                        "role_or_lane": str(sh.get("lane_key") or ""),
                        "bbox_json": sh["bbox"],
                        "confidence": round(conf, 2),
                        "is_ambiguous": is_amb,
                        "warning_text": "نیازمند بررسی برچسب" if is_amb else "",
                        "raw_ocr_text": raw_txt,
                    }
                )

        # Connect nodes sequentially by reading order, explicitly noting inferred transitions
        for i in range(len(elements_out) - 1):
            flows_out.append(
                {
                    "element_key": f"Flow_{i + 1}",
                    "source_ref": elements_out[i]["element_key"],
                    "target_ref": elements_out[i + 1]["element_key"],
                    "label": "",
                    "condition_expression": "",
                }
            )
        if len(elements_out) >= 2:
            warnings.append("ترتیب فلش‌ها بر اساس چیدمان مکانی استخراج شده است؛ لطفاً مسیرهای انشعابی را در ویرایشگر تأیید کنید.")

    if progress_cb:
        progress_cb(85, 100, "generating_bpmn_xml")

    bpmn_nodes = [
        {
            "bpmn_element_id": e["element_key"],
            "activity_type": e["element_type"],
            "name": e["label"],
            "lane_key": e["role_or_lane"],
            "x": e["bbox_json"].get("x", 140 + i * 190),
            "y": e["bbox_json"].get("y", 140),
            "width": e["bbox_json"].get("width", 120),
            "height": e["bbox_json"].get("height", 74),
        }
        for i, e in enumerate(elements_out)
    ]
    bpmn_flows = [
        {
            "bpmn_element_id": fl["element_key"],
            "source_element_id": fl["source_ref"],
            "target_element_id": fl["target_ref"],
            "label": fl.get("label", ""),
            "condition_expression": fl.get("condition_expression", ""),
        }
        for fl in flows_out
    ]
    bpmn_xml = build_bpmn_xml_from_graph(
        process_id=job.id,
        process_name=source_image.original_filename,
        nodes=bpmn_nodes,
        flows=bpmn_flows,
        lanes=lanes_out,
    )

    overall_conf = round(
        sum(float(e["confidence"]) for e in elements_out) / max(1, len(elements_out)),
        2,
    )

    db.query(ProcessExtractionElement).filter(ProcessExtractionElement.extraction_job_id == job.id).delete()
    db.flush()
    for e in elements_out:
        db.add(
            ProcessExtractionElement(
                organization_id=job.organization_id,
                extraction_job_id=job.id,
                element_key=e["element_key"],
                element_type=e["element_type"],
                label=e["label"],
                role_or_lane=e["role_or_lane"],
                bbox_json=e["bbox_json"],
                confidence=e["confidence"],
                is_ambiguous=e["is_ambiguous"],
                warning_text=e["warning_text"],
                raw_ocr_text=e["raw_ocr_text"],
            )
        )
    for fl in flows_out:
        db.add(
            ProcessExtractionElement(
                organization_id=job.organization_id,
                extraction_job_id=job.id,
                element_key=fl["element_key"],
                element_type="sequenceFlow",
                label=fl.get("label", ""),
                source_ref=fl["source_ref"],
                target_ref=fl["target_ref"],
                condition_expression=fl.get("condition_expression", ""),
                bbox_json={},
                confidence=0.72,
                is_ambiguous=True,
                warning_text="مسیر استنباط‌شده؛ در صورت انشعاب اصلاح شود",
            )
        )

    job.status = "needs_review" if any(e["is_ambiguous"] for e in elements_out) else "completed"
    job.overall_confidence = overall_conf
    job.warnings_json = warnings
    job.extracted_bpmn_xml = bpmn_xml
    job.summary_json = {
        "nodes_count": len(elements_out),
        "flows_count": len(flows_out),
        "lanes_count": len(lanes_out),
        "ambiguous_count": sum(1 for e in elements_out if e["is_ambiguous"]),
    }
    db.commit()
    db.refresh(job)
    return {
        "extraction_job_id": job.id,
        "status": job.status,
        "overall_confidence": job.overall_confidence,
        "nodes_count": len(elements_out),
        "flows_count": len(flows_out),
        "warnings": warnings,
    }


def apply_extraction_review_to_process(
    db: Session,
    *,
    job: ProcessExtractionJob,
    user_id: str,
    process_name: str,
    target_process_id: Optional[str] = None,
    edited_elements: Optional[list[dict[str, Any]]] = None,
) -> tuple[ProcessDefinition, ProcessVersion]:
    if edited_elements is not None:
        db.query(ProcessExtractionElement).filter(ProcessExtractionElement.extraction_job_id == job.id).delete()
        db.flush()
        for idx, item in enumerate(edited_elements):
            db.add(
                ProcessExtractionElement(
                    organization_id=job.organization_id,
                    extraction_job_id=job.id,
                    element_key=str(item.get("element_key") or f"Elem_{idx + 1}"),
                    element_type=str(item.get("element_type") or "userTask"),
                    label=str(item.get("label") or ""),
                    role_or_lane=str(item.get("role_or_lane") or ""),
                    source_ref=item.get("source_ref"),
                    target_ref=item.get("target_ref"),
                    condition_expression=str(item.get("condition_expression") or ""),
                    bbox_json=item.get("bbox_json") or {},
                    confidence=float(item.get("confidence") or 1.0),
                    is_ambiguous=bool(item.get("is_ambiguous", False)),
                    warning_text=str(item.get("warning_text") or ""),
                    raw_ocr_text=str(item.get("raw_ocr_text") or ""),
                    user_edited=True,
                )
            )
        db.flush()

    elems = (
        db.query(ProcessExtractionElement)
        .filter(ProcessExtractionElement.extraction_job_id == job.id)
        .all()
    )
    nodes = [
        {
            "bpmn_element_id": e.element_key,
            "activity_type": e.element_type,
            "name": e.label or e.element_key,
            "lane_key": e.role_or_lane,
            "x": (e.bbox_json or {}).get("x", 140 + i * 190),
            "y": (e.bbox_json or {}).get("y", 140),
            "width": (e.bbox_json or {}).get("width", 125),
            "height": (e.bbox_json or {}).get("height", 74),
        }
        for i, e in enumerate(elems)
        if e.element_type != "sequenceFlow"
    ]
    flows = [
        {
            "bpmn_element_id": e.element_key,
            "source_element_id": e.source_ref,
            "target_element_id": e.target_ref,
            "label": e.label,
            "condition_expression": e.condition_expression,
        }
        for e in elems
        if e.element_type == "sequenceFlow"
    ]
    lane_keys = sorted({n["lane_key"] for n in nodes if n.get("lane_key")})
    lanes = [{"lane_key": lk, "name": lk} for lk in lane_keys]

    bpmn_xml = build_bpmn_xml_from_graph(
        process_id=target_process_id or job.id,
        process_name=process_name or "فرآیند استخراج‌شده",
        nodes=nodes,
        flows=flows,
        lanes=lanes,
    )
    job.extracted_bpmn_xml = bpmn_xml
    job.status = "applied"

    if target_process_id:
        proc = (
            db.query(ProcessDefinition)
            .filter(
                ProcessDefinition.id == target_process_id,
                ProcessDefinition.organization_id == job.organization_id,
                ProcessDefinition.is_deleted == False,
            )
            .first()
        )
        if not proc:
            raise ValueError("فرآیند مقصد یافت نشد.")
        max_ver = (
            db.query(ProcessVersion)
            .filter(ProcessVersion.process_id == proc.id)
            .order_by(ProcessVersion.version_number.desc())
            .first()
        )
        ver = ProcessVersion(
            organization_id=job.organization_id,
            process_id=proc.id,
            version_number=(max_ver.version_number if max_ver else 0) + 1,
            status="draft",
            is_immutable=False,
            changelog="نسخه پیش‌نویس استخراج‌شده از تصویر/PDF",
            source_type="image_ocr" if job.provider_mode != "vision_ai" else "ai_vision",
            source_image_id=job.source_image_id,
            bpmn_xml=bpmn_xml,
            created_by=user_id,
        )
        db.add(ver)
        db.flush()
        sync_process_version_graph(db, version=ver, bpmn_xml=bpmn_xml)
        job.target_process_id = proc.id
        db.commit()
        return proc, ver

    proc, ver = create_process_with_initial_version(
        db,
        organization_id=job.organization_id,
        user_id=user_id,
        name=process_name or "فرآیند استخراج‌شده از تصویر",
        bpmn_xml=bpmn_xml,
        source_type="image_ocr" if job.provider_mode != "vision_ai" else "ai_vision",
        source_image_id=job.source_image_id,
    )
    job.target_process_id = proc.id
    db.commit()
    return proc, ver
