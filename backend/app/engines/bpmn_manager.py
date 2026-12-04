"""BPMN 2.0 XML Builder, Safe Parser, Structural Validator & Version Lifecycle Engine."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any, Optional
from defusedxml import ElementTree as SafeET
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.models.common import gen_uuid
from app.models.process_bpm import (
    ProcessActivity,
    ProcessDefinition,
    ProcessDiagram,
    ProcessFlow,
    ProcessLane,
    ProcessVersion,
)

BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"
BPMNDI_NS = "http://www.omg.org/spec/BPMN/20100524/DI"
DC_NS = "http://www.omg.org/spec/DD/20100524/DC"
DI_NS = "http://www.omg.org/spec/DD/20100524/DI"
NEXUS_NS = "https://nexusbi.local/schema/bpmn"

SUPPORTED_ACTIVITY_TAGS = {
    "startEvent",
    "endEvent",
    "intermediateThrowEvent",
    "intermediateCatchEvent",
    "task",
    "userTask",
    "serviceTask",
    "manualTask",
    "scriptTask",
    "businessRuleTask",
    "exclusiveGateway",
    "parallelGateway",
    "inclusiveGateway",
    "eventBasedGateway",
    "subProcess",
}


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _safe_xml_id(raw: str, prefix: str = "Node") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-]", "_", str(raw or "").strip())
    if not cleaned or not re.match(r"^[A-Za-z_]", cleaned):
        cleaned = f"{prefix}_{cleaned}"
    return cleaned[:64]


def build_bpmn_xml_from_graph(
    *,
    process_id: str,
    process_name: str,
    nodes: list[dict[str, Any]],
    flows: list[dict[str, Any]],
    lanes: Optional[list[dict[str, Any]]] = None,
) -> str:
    """Builds a standards-compliant BPMN 2.0 XML document with full BPMNDI shapes & edges for bpmn-js."""
    proc_xml_id = _safe_xml_id(f"Process_{process_id[:16]}", "Process")
    collab_xml_id = _safe_xml_id(f"Collaboration_{process_id[:12]}", "Collab")
    part_xml_id = _safe_xml_id(f"Participant_{process_id[:12]}", "Part")
    safe_proc_name = html.escape(process_name or "فرآیند سازمانی", quote=True)

    normalized_nodes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, n in enumerate(nodes):
        eid = _safe_xml_id(str(n.get("bpmn_element_id") or n.get("element_key") or n.get("id") or f"Elem_{idx + 1}"), "Elem")
        while eid in seen_ids:
            eid = f"{eid}_{idx}"
        seen_ids.add(eid)
        ntype = str(n.get("activity_type") or n.get("element_type") or n.get("type") or "userTask")
        if ntype not in SUPPORTED_ACTIVITY_TAGS:
            ntype = "userTask"
        x = float(n.get("x", 140 + idx * 190))
        y = float(n.get("y", 140))
        default_w, default_h = (36, 36) if "Event" in ntype else ((50, 50) if "Gateway" in ntype else (130, 74))
        w = float(n.get("width", default_w))
        h = float(n.get("height", default_h))
        stable_id = str(n.get("stable_step_id") or eid)
        normalized_nodes.append(
            {
                "id": eid,
                "type": ntype,
                "name": str(n.get("name") or n.get("label") or eid),
                "stable_step_id": stable_id,
                "lane_key": str(n.get("lane_key") or n.get("role_or_lane") or ""),
                "sla_hours": n.get("sla_hours"),
                "x": x,
                "y": y,
                "w": w,
                "h": h,
            }
        )

    node_map = {n["id"]: n for n in normalized_nodes}
    normalized_flows: list[dict[str, Any]] = []
    for idx, f in enumerate(flows):
        src = _safe_xml_id(str(f.get("source_element_id") or f.get("source_ref") or f.get("source") or ""), "Elem")
        tgt = _safe_xml_id(str(f.get("target_element_id") or f.get("target_ref") or f.get("target") or ""), "Elem")
        if src not in node_map or tgt not in node_map:
            continue
        fid = _safe_xml_id(str(f.get("bpmn_element_id") or f"Flow_{idx + 1}"), "Flow")
        while fid in seen_ids:
            fid = f"{fid}_{idx}"
        seen_ids.add(fid)
        normalized_flows.append(
            {
                "id": fid,
                "source": src,
                "target": tgt,
                "name": str(f.get("label") or ""),
                "condition": str(f.get("condition_expression") or ""),
            }
        )

    # Auto-connect sequentially if nodes were supplied without explicit edges
    if len(normalized_nodes) >= 2 and not normalized_flows:
        for i in range(len(normalized_nodes) - 1):
            normalized_flows.append(
                {
                    "id": f"Flow_Auto_{i + 1}",
                    "source": normalized_nodes[i]["id"],
                    "target": normalized_nodes[i + 1]["id"],
                    "name": "",
                    "condition": "",
                }
            )

    lane_list = list(lanes or [])
    has_lanes = len(lane_list) > 0
    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<bpmn:definitions xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        f'  xmlns:bpmn="{BPMN_NS}"',
        f'  xmlns:bpmndi="{BPMNDI_NS}"',
        f'  xmlns:dc="{DC_NS}"',
        f'  xmlns:di="{DI_NS}"',
        f'  xmlns:nexus="{NEXUS_NS}"',
        f'  id="Definitions_{_safe_xml_id(process_id[:16], "Def")}"',
        f'  targetNamespace="https://nexusbi.local/bpmn">',
    ]

    if has_lanes:
        lines.append(f'  <bpmn:collaboration id="{collab_xml_id}">')
        lines.append(f'    <bpmn:participant id="{part_xml_id}" name="{safe_proc_name}" processRef="{proc_xml_id}" />')
        lines.append("  </bpmn:collaboration>")

    lines.append(f'  <bpmn:process id="{proc_xml_id}" name="{safe_proc_name}" isExecutable="false">')
    if has_lanes:
        lines.append(f'    <bpmn:laneSet id="LaneSet_{proc_xml_id}">')
        for l_idx, ln in enumerate(lane_list):
            l_id = _safe_xml_id(str(ln.get("lane_key") or f"Lane_{l_idx + 1}"), "Lane")
            l_name = html.escape(str(ln.get("name") or l_id), quote=True)
            lines.append(f'      <bpmn:lane id="{l_id}" name="{l_name}">')
            for n in normalized_nodes:
                if n["lane_key"] == l_id or n["lane_key"] == ln.get("name"):
                    lines.append(f'        <bpmn:flowNodeRef>{n["id"]}</bpmn:flowNodeRef>')
            lines.append("      </bpmn:lane>")
        lines.append("    </bpmn:laneSet>")

    for n in normalized_nodes:
        nm = html.escape(n["name"], quote=True)
        extra = f' nexus:stableStepId="{html.escape(n["stable_step_id"], quote=True)}"'
        if n.get("sla_hours") is not None:
            extra += f' nexus:slaHours="{float(n["sla_hours"])}"'
        lines.append(f'    <bpmn:{n["type"]} id="{n["id"]}" name="{nm}"{extra}>')
        for fl in normalized_flows:
            if fl["target"] == n["id"]:
                lines.append(f'      <bpmn:incoming>{fl["id"]}</bpmn:incoming>')
        for fl in normalized_flows:
            if fl["source"] == n["id"]:
                lines.append(f'      <bpmn:outgoing>{fl["id"]}</bpmn:outgoing>')
        lines.append(f'    </bpmn:{n["type"]}>')

    for fl in normalized_flows:
        nm_attr = f' name="{html.escape(fl["name"], quote=True)}"' if fl["name"] else ""
        if fl["condition"]:
            lines.append(f'    <bpmn:sequenceFlow id="{fl["id"]}" sourceRef="{fl["source"]}" targetRef="{fl["target"]}"{nm_attr}>')
            lines.append(f'      <bpmn:conditionExpression xsi:type="bpmn:tFormalExpression">{html.escape(fl["condition"])}</bpmn:conditionExpression>')
            lines.append("    </bpmn:sequenceFlow>")
        else:
            lines.append(f'    <bpmn:sequenceFlow id="{fl["id"]}" sourceRef="{fl["source"]}" targetRef="{fl["target"]}"{nm_attr} />')

    lines.append("  </bpmn:process>")

    # BPMNDI graphical representation
    plane_ref = collab_xml_id if has_lanes else proc_xml_id
    lines.append(f'  <bpmndi:BPMNDiagram id="BPMNDiagram_{proc_xml_id}">')
    lines.append(f'    <bpmndi:BPMNPlane id="BPMNPlane_{proc_xml_id}" bpmnElement="{plane_ref}">')

    if has_lanes:
        max_x = max((n["x"] + n["w"] for n in normalized_nodes), default=900.0) + 120.0
        pool_h = max(260.0, len(lane_list) * 180.0)
        lines.append(f'      <bpmndi:BPMNShape id="Shape_{part_xml_id}" bpmnElement="{part_xml_id}" isHorizontal="true">')
        lines.append(f'        <dc:Bounds x="60" y="60" width="{round(max_x, 1)}" height="{round(pool_h, 1)}" />')
        lines.append("      </bpmndi:BPMNShape>")
        for l_idx, ln in enumerate(lane_list):
            l_id = _safe_xml_id(str(ln.get("lane_key") or f"Lane_{l_idx + 1}"), "Lane")
            ly = 60.0 + l_idx * (pool_h / max(1, len(lane_list)))
            lh = pool_h / max(1, len(lane_list))
            lines.append(f'      <bpmndi:BPMNShape id="Shape_{l_id}" bpmnElement="{l_id}" isHorizontal="true">')
            lines.append(f'        <dc:Bounds x="90" y="{round(ly, 1)}" width="{round(max_x - 30.0, 1)}" height="{round(lh, 1)}" />')
            lines.append("      </bpmndi:BPMNShape>")

    for n in normalized_nodes:
        lines.append(f'      <bpmndi:BPMNShape id="Shape_{n["id"]}" bpmnElement="{n["id"]}">')
        lines.append(f'        <dc:Bounds x="{round(n["x"], 1)}" y="{round(n["y"], 1)}" width="{round(n["w"], 1)}" height="{round(n["h"], 1)}" />')
        lines.append("      </bpmndi:BPMNShape>")

    for fl in normalized_flows:
        s = node_map[fl["source"]]
        t = node_map[fl["target"]]
        sx = round(s["x"] + s["w"], 1)
        sy = round(s["y"] + s["h"] / 2.0, 1)
        tx = round(t["x"], 1)
        ty = round(t["y"] + t["h"] / 2.0, 1)
        lines.append(f'      <bpmndi:BPMNEdge id="Edge_{fl["id"]}" bpmnElement="{fl["id"]}">')
        lines.append(f'        <di:waypoint x="{sx}" y="{sy}" />')
        if abs(sy - ty) > 4.0:
            mx = round((sx + tx) / 2.0, 1)
            lines.append(f'        <di:waypoint x="{mx}" y="{sy}" />')
            lines.append(f'        <di:waypoint x="{mx}" y="{ty}" />')
        lines.append(f'        <di:waypoint x="{tx}" y="{ty}" />')
        lines.append("      </bpmndi:BPMNEdge>")

    lines.append("    </bpmndi:BPMNPlane>")
    lines.append("  </bpmndi:BPMNDiagram>")
    lines.append("</bpmn:definitions>")
    return "\n".join(lines)


def parse_and_validate_bpmn_xml(bpmn_xml: str) -> dict[str, Any]:
    """Safely parses BPMN 2.0 XML via defusedxml and extracts lanes, activities, flows & validation diagnostics."""
    xml_text = (bpmn_xml or "").strip()
    if not xml_text:
        return {
            "valid": False,
            "errors": ["محتوای XML مدل BPMN خالی است."],
            "warnings": [],
            "lanes": [],
            "activities": [],
            "flows": [],
        }
    if len(xml_text) > 5_000_000:
        return {
            "valid": False,
            "errors": ["حجم XML مدل BPMN از ۵ مگابایت بیشتر است."],
            "warnings": [],
            "lanes": [],
            "activities": [],
            "flows": [],
        }
    upper_head = xml_text[:2048].upper()
    if "<!DOCTYPE" in upper_head or "<!ENTITY" in upper_head:
        return {
            "valid": False,
            "errors": ["اعلان DOCTYPE یا ENTITY در XML مجاز نیست."],
            "warnings": [],
            "lanes": [],
            "activities": [],
            "flows": [],
        }

    try:
        root = SafeET.fromstring(xml_text)
    except Exception as exc:
        return {
            "valid": False,
            "errors": [f"ساختار XML نامعتبر است: {exc}"],
            "warnings": [],
            "lanes": [],
            "activities": [],
            "flows": [],
        }

    lanes: list[dict[str, Any]] = []
    node_lane_map: dict[str, str] = {}
    activities: list[dict[str, Any]] = []
    flows: list[dict[str, Any]] = []

    # Collect lane definitions & flowNodeRefs
    for el in root.iter():
        tag = _strip_ns(el.tag)
        if tag == "lane":
            lid = el.attrib.get("id") or gen_uuid()[:12]
            lname = el.attrib.get("name") or lid
            lanes.append(
                {
                    "lane_key": lid[:96],
                    "name": lname[:200],
                    "lane_type": "lane",
                    "order_index": len(lanes),
                }
            )
            for child in el:
                if _strip_ns(child.tag) == "flowNodeRef" and child.text:
                    node_lane_map[child.text.strip()] = lid[:96]

    # Collect bounds if available
    bounds_map: dict[str, dict[str, float]] = {}
    for el in root.iter():
        if _strip_ns(el.tag) == "BPMNShape":
            be = el.attrib.get("bpmnElement")
            for child in el:
                if _strip_ns(child.tag) == "Bounds":
                    try:
                        bounds_map[be or ""] = {
                            "x": float(child.attrib.get("x", 0)),
                            "y": float(child.attrib.get("y", 0)),
                            "width": float(child.attrib.get("width", 100)),
                            "height": float(child.attrib.get("height", 80)),
                        }
                    except Exception:
                        pass

    # Collect activities, events, gateways, and sequence flows
    for el in root.iter():
        tag = _strip_ns(el.tag)
        if tag in SUPPORTED_ACTIVITY_TAGS:
            eid = (el.attrib.get("id") or f"{tag}_{len(activities) + 1}")[:96]
            stable_id = (
                el.attrib.get(f"{{{NEXUS_NS}}}stableStepId")
                or el.attrib.get("stableStepId")
                or eid
            )[:96]
            sla_raw = el.attrib.get(f"{{{NEXUS_NS}}}slaHours") or el.attrib.get("slaHours")
            sla_val: Optional[float] = None
            if sla_raw not in (None, ""):
                try:
                    sla_val = float(sla_raw)
                except Exception:
                    sla_val = None
            activities.append(
                {
                    "bpmn_element_id": eid,
                    "stable_step_id": stable_id,
                    "name": (el.attrib.get("name") or eid)[:240],
                    "activity_type": tag,
                    "lane_key": node_lane_map.get(eid),
                    "sla_hours": sla_val,
                    "order_index": len(activities),
                    "metadata_json": {"bounds": bounds_map.get(eid) or {}},
                }
            )
        elif tag in ("sequenceFlow", "messageFlow"):
            fid = (el.attrib.get("id") or f"{tag}_{len(flows) + 1}")[:96]
            src = (el.attrib.get("sourceRef") or "")[:96]
            tgt = (el.attrib.get("targetRef") or "")[:96]
            cond_text = ""
            for child in el:
                if _strip_ns(child.tag) == "conditionExpression" and child.text:
                    cond_text = child.text.strip()
            flows.append(
                {
                    "bpmn_element_id": fid,
                    "flow_type": tag,
                    "source_element_id": src,
                    "target_element_id": tgt,
                    "label": (el.attrib.get("name") or "")[:240],
                    "condition_expression": cond_text,
                    "order_index": len(flows),
                }
            )

    errors: list[str] = []
    structural_errors: list[str] = []
    warnings: list[str] = []
    issues: list[dict[str, Any]] = []
    act_map = {a["bpmn_element_id"]: a for a in activities}
    act_ids = set(act_map.keys())
    start_nodes = [a["bpmn_element_id"] for a in activities if a["activity_type"] == "startEvent"]
    end_nodes = [a["bpmn_element_id"] for a in activities if a["activity_type"] == "endEvent"]
    task_cnt = sum(1 for a in activities if "Task" in a["activity_type"] or a["activity_type"] == "task")

    def _add_issue(sev: str, code: str, elem_id: str, elem_name: str, msg_fa: str, *, blocking_publish: bool = False) -> None:
        issues.append(
            {
                "severity": sev,
                "code": code,
                "element_id": elem_id,
                "element_name": elem_name,
                "message_fa": msg_fa,
            }
        )
        if sev == "error":
            if blocking_publish:
                structural_errors.append(msg_fa)
            else:
                errors.append(msg_fa)
        else:
            warnings.append(msg_fa)

    if not activities:
        _add_issue("error", "empty_model", "", "", "مدل BPMN باید حداقل یک گره یا فعالیت داشته باشد.")

    if not start_nodes:
        _add_issue(
            "error",
            "missing_start_event",
            "",
            "",
            "رویداد شروع (Start Event) در مدل مشخص نشده است.",
            blocking_publish=True,
        )
    if not end_nodes:
        _add_issue(
            "error",
            "missing_end_event",
            "",
            "",
            "رویداد پایان (End Event) در مدل مشخص نشده است.",
            blocking_publish=True,
        )
    if task_cnt == 0:
        _add_issue("warning", "missing_task", "", "", "هیچ گام/فعالیتی (Task) در مدل تعریف نشده است.")

    connected_nodes: set[str] = set()
    adj: dict[str, list[str]] = {aid: [] for aid in act_ids}
    rev_adj: dict[str, list[str]] = {aid: [] for aid in act_ids}
    in_deg: dict[str, int] = {aid: 0 for aid in act_ids}
    out_deg: dict[str, int] = {aid: 0 for aid in act_ids}
    seen_flow_sigs: dict[tuple[str, str, str], str] = {}

    for fl in flows:
        src = fl["source_element_id"]
        tgt = fl["target_element_id"]
        fid = fl["bpmn_element_id"]
        if not src or src not in act_ids:
            _add_issue("error", "invalid_flow_source", fid, fl.get("label") or fid, f"مسیر «{fid}» مبدأ نامعتبر دارد.")
        if not tgt or tgt not in act_ids:
            _add_issue("error", "invalid_flow_target", fid, fl.get("label") or fid, f"مسیر «{fid}» مقصد نامعتبر دارد.")
        if src in act_ids and tgt in act_ids:
            connected_nodes.add(src)
            connected_nodes.add(tgt)
            adj[src].append(tgt)
            rev_adj[tgt].append(src)
            in_deg[tgt] += 1
            out_deg[src] += 1
            sig = (src, tgt, (fl.get("condition_expression") or "").strip())
            if sig in seen_flow_sigs:
                s_name = act_map[src]["name"] or src
                t_name = act_map[tgt]["name"] or tgt
                _add_issue(
                    "error",
                    "duplicate_flow",
                    fid,
                    fl.get("label") or fid,
                    f"مسیر تکراری از «{s_name}» به «{t_name}» شناسایی شد ({fid}).",
                    blocking_publish=True,
                )
            else:
                seen_flow_sigs[sig] = fid

    if len(activities) > 1:
        # Reachability from Start Events
        if start_nodes:
            reachable_from_start: set[str] = set()
            queue = list(start_nodes)
            while queue:
                cur = queue.pop(0)
                if cur in reachable_from_start:
                    continue
                reachable_from_start.add(cur)
                for nxt in adj.get(cur, []):
                    if nxt not in reachable_from_start:
                        queue.append(nxt)
            for aid in [a["bpmn_element_id"] for a in activities]:
                if aid not in reachable_from_start:
                    aname = act_map[aid]["name"] or aid
                    _add_issue(
                        "error",
                        "unreachable_node",
                        aid,
                        aname,
                        f"گره «{aname}» از هیچ رویداد شروعی قابل دسترسی نیست.",
                        blocking_publish=True,
                    )

        # Reverse reachability to End Events (catches dead-ends and infinite deadlock loops with no exit)
        if end_nodes:
            can_reach_end: set[str] = set()
            rqueue = list(end_nodes)
            while rqueue:
                cur = rqueue.pop(0)
                if cur in can_reach_end:
                    continue
                can_reach_end.add(cur)
                for prv in rev_adj.get(cur, []):
                    if prv not in can_reach_end:
                        rqueue.append(prv)
            for aid in [a["bpmn_element_id"] for a in activities]:
                if aid not in can_reach_end:
                    aname = act_map[aid]["name"] or aid
                    if out_deg.get(aid, 0) == 0 and act_map[aid]["activity_type"] != "endEvent":
                        msg = f"گره بن‌بست (Dead End): «{aname}» هیچ مسیر خروجی به پایان فرآیند ندارد."
                        code = "dead_end_node"
                    else:
                        msg = f"حلقه بدون خروج یا مسیر منقطع: «{aname}» به هیچ رویداد پایانی نمی‌رسد."
                        code = "deadlock_cycle"
                    _add_issue("error", code, aid, aname, msg, blocking_publish=True)

        # Isolated nodes warning when start/end absent
        if not start_nodes or not end_nodes:
            isolated = [a for a in activities if a["bpmn_element_id"] not in connected_nodes]
            for iso in isolated[:10]:
                aname = iso["name"] or iso["bpmn_element_id"]
                _add_issue(
                    "error",
                    "isolated_node",
                    iso["bpmn_element_id"],
                    aname,
                    f"گره ایزوله بدون اتصال: «{aname}».",
                    blocking_publish=True,
                )

    # Gateway structural completeness
    for a in activities:
        atype = a["activity_type"]
        aid = a["bpmn_element_id"]
        aname = a["name"] or aid
        if "Gateway" in atype:
            ind, outd = in_deg.get(aid, 0), out_deg.get(aid, 0)
            if ind == 0 or outd == 0:
                _add_issue(
                    "error",
                    "incomplete_gateway",
                    aid,
                    aname,
                    f"گیت‌وی ناقص «{aname}»: مسیر ورودی ({ind}) یا خروجی ({outd}) برقرار نیست.",
                    blocking_publish=True,
                )
            elif ind < 2 and outd < 2:
                _add_issue(
                    "error",
                    "incomplete_gateway",
                    aid,
                    aname,
                    f"گیت‌وی «{aname}» باید حداقل ۲ خروجی (انشعاب) یا ۲ ورودی (ادغام) داشته باشد.",
                    blocking_publish=True,
                )

    unnamed_tasks = [a for a in activities if ("Task" in a["activity_type"] or a["activity_type"] == "task") and (not a["name"] or a["name"] == a["bpmn_element_id"])]
    for ut in unnamed_tasks[:10]:
        _add_issue(
            "warning",
            "unnamed_task",
            ut["bpmn_element_id"],
            ut["bpmn_element_id"],
            f"فعالیت «{ut['bpmn_element_id']}» بدون عنوان فارسی/توصیفی ثبت شده است.",
        )

    return {
        "valid": len(errors) == 0,
        "publishable": len(errors) == 0 and len(structural_errors) == 0,
        "errors": errors,
        "structural_errors": structural_errors,
        "warnings": warnings,
        "issues": issues,
        "lanes": lanes,
        "activities": activities,
        "flows": flows,
    }


def sync_process_version_graph(
    db: Session,
    *,
    version: ProcessVersion,
    bpmn_xml: str,
    svg_preview: str = "",
    viewport_json: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Parses BPMN XML and syncs ProcessDiagram, ProcessLane, ProcessActivity (preserving stable_step_id) & ProcessFlow."""
    parsed = parse_and_validate_bpmn_xml(bpmn_xml)
    if not parsed["valid"]:
        raise ValueError("; ".join(parsed["errors"]))

    version.bpmn_xml = bpmn_xml

    diagram = db.query(ProcessDiagram).filter(ProcessDiagram.process_version_id == version.id).first()
    if not diagram:
        diagram = ProcessDiagram(
            organization_id=version.organization_id,
            process_version_id=version.id,
            bpmn_xml=bpmn_xml,
            svg_preview=svg_preview or "",
            viewport_json=viewport_json or {},
            metadata_json={"warnings": parsed["warnings"]},
        )
        db.add(diagram)
    else:
        diagram.bpmn_xml = bpmn_xml
        if svg_preview:
            diagram.svg_preview = svg_preview
        if viewport_json is not None:
            diagram.viewport_json = viewport_json
        diagram.metadata_json = {
            "warnings": parsed["warnings"],
            "structural_errors": parsed.get("structural_errors") or [],
            "issues": parsed.get("issues") or [],
        }

    # Preserve previously mapped stable_step_id if element_id existed on this version
    existing_acts = {
        a.bpmn_element_id: a.stable_step_id
        for a in db.query(ProcessActivity).filter(ProcessActivity.process_version_id == version.id).all()
    }

    db.query(ProcessLane).filter(ProcessLane.process_version_id == version.id).delete()
    db.query(ProcessActivity).filter(ProcessActivity.process_version_id == version.id).delete()
    db.query(ProcessFlow).filter(ProcessFlow.process_version_id == version.id).delete()
    db.flush()

    for ln in parsed["lanes"]:
        db.add(
            ProcessLane(
                organization_id=version.organization_id,
                process_version_id=version.id,
                lane_key=ln["lane_key"],
                name=ln["name"],
                lane_type=ln["lane_type"],
                order_index=ln["order_index"],
            )
        )

    for act in parsed["activities"]:
        eid = act["bpmn_element_id"]
        stable_id = existing_acts.get(eid) or act["stable_step_id"] or eid
        db.add(
            ProcessActivity(
                organization_id=version.organization_id,
                process_version_id=version.id,
                stable_step_id=stable_id,
                bpmn_element_id=eid,
                name=act["name"],
                activity_type=act["activity_type"],
                lane_key=act.get("lane_key"),
                sla_hours=act.get("sla_hours"),
                order_index=act["order_index"],
                metadata_json=act.get("metadata_json") or {},
            )
        )

    for fl in parsed["flows"]:
        db.add(
            ProcessFlow(
                organization_id=version.organization_id,
                process_version_id=version.id,
                bpmn_element_id=fl["bpmn_element_id"],
                flow_type=fl["flow_type"],
                source_element_id=fl["source_element_id"],
                target_element_id=fl["target_element_id"],
                label=fl["label"],
                condition_expression=fl["condition_expression"],
                order_index=fl["order_index"],
            )
        )

    db.commit()
    return parsed


def create_process_with_initial_version(
    db: Session,
    *,
    organization_id: str,
    user_id: str,
    name: str,
    code: Optional[str] = None,
    description: str = "",
    category: str = "عملیاتی",
    bpmn_xml: Optional[str] = None,
    source_type: str = "manual",
    source_image_id: Optional[str] = None,
    linked_dataset_id: Optional[str] = None,
) -> tuple[ProcessDefinition, ProcessVersion]:
    clean_code = _safe_xml_id(code or f"PROC_{gen_uuid()[:8]}", "PROC").lower()
    existing = (
        db.query(ProcessDefinition)
        .filter(ProcessDefinition.organization_id == organization_id, ProcessDefinition.code == clean_code)
        .first()
    )
    if existing:
        clean_code = f"{clean_code}_{gen_uuid()[:4]}"

    proc = ProcessDefinition(
        organization_id=organization_id,
        code=clean_code,
        name=name.strip(),
        description=description.strip(),
        category=category.strip() or "عملیاتی",
        status="draft",
        owner_id=user_id,
        linked_dataset_id=linked_dataset_id,
        created_by=user_id,
    )
    db.add(proc)
    db.flush()

    xml_to_use = (bpmn_xml or "").strip()
    if not xml_to_use:
        xml_to_use = build_bpmn_xml_from_graph(
            process_id=proc.id,
            process_name=proc.name,
            nodes=[
                {"bpmn_element_id": "Start_1", "activity_type": "startEvent", "name": "شروع فرآیند", "x": 140, "y": 152},
                {"bpmn_element_id": "Task_1", "activity_type": "userTask", "name": "ثبت درخواست", "x": 260, "y": 133, "sla_hours": 8},
                {"bpmn_element_id": "Task_2", "activity_type": "userTask", "name": "بررسی و تایید", "x": 460, "y": 133, "sla_hours": 16},
                {"bpmn_element_id": "End_1", "activity_type": "endEvent", "name": "پایان فرآیند", "x": 660, "y": 152},
            ],
            flows=[
                {"bpmn_element_id": "Flow_1", "source_element_id": "Start_1", "target_element_id": "Task_1"},
                {"bpmn_element_id": "Flow_2", "source_element_id": "Task_1", "target_element_id": "Task_2"},
                {"bpmn_element_id": "Flow_3", "source_element_id": "Task_2", "target_element_id": "End_1"},
            ],
        )

    ver = ProcessVersion(
        organization_id=organization_id,
        process_id=proc.id,
        version_number=1,
        status="draft",
        is_immutable=False,
        changelog="نسخه اولیه فرآیند",
        source_type=source_type,
        source_image_id=source_image_id,
        bpmn_xml=xml_to_use,
        created_by=user_id,
    )
    db.add(ver)
    db.flush()
    proc.active_version_id = ver.id
    sync_process_version_graph(db, version=ver, bpmn_xml=xml_to_use)
    db.refresh(proc)
    db.refresh(ver)
    return proc, ver


def publish_process_version(
    db: Session,
    *,
    process: ProcessDefinition,
    version: ProcessVersion,
    user_id: str,
    username: str,
    changelog: str = "",
) -> ProcessVersion:
    if version.is_immutable and version.status == "published":
        return version
    parsed = parse_and_validate_bpmn_xml(version.bpmn_xml)
    if not parsed["valid"]:
        raise ValueError("; ".join(parsed["errors"]))
    if parsed.get("structural_errors"):
        raise ValueError("اعتبارسنجی ساختاری پیش از انتشار ناموفق بود: " + "؛ ".join(parsed["structural_errors"]))

    # Archive any previously published versions
    prev_published = (
        db.query(ProcessVersion)
        .filter(
            ProcessVersion.process_id == process.id,
            ProcessVersion.status == "published",
            ProcessVersion.id != version.id,
        )
        .all()
    )
    for pv in prev_published:
        pv.status = "archived"

    version.status = "published"
    version.is_immutable = True
    version.published_by = user_id
    version.published_at = datetime.now(timezone.utc)
    if changelog:
        version.changelog = changelog.strip()

    process.status = "published"
    process.active_version_id = version.id
    db.commit()
    db.refresh(version)

    record_audit(
        db,
        process.organization_id,
        "process_version_published",
        "process_version",
        resource_id=version.id,
        user_id=user_id,
        username=username,
        details={"process_id": process.id, "version_number": version.version_number},
    )
    return version


def clone_version_to_draft(
    db: Session,
    *,
    process: ProcessDefinition,
    source_version: ProcessVersion,
    user_id: str,
    changelog: str = "",
) -> ProcessVersion:
    max_num = (
        db.query(ProcessVersion)
        .filter(ProcessVersion.process_id == process.id)
        .order_by(ProcessVersion.version_number.desc())
        .first()
    )
    next_num = (max_num.version_number if max_num else 0) + 1
    draft = ProcessVersion(
        organization_id=process.organization_id,
        process_id=process.id,
        version_number=next_num,
        status="draft",
        is_immutable=False,
        changelog=changelog or f"نسخه پیش‌نویس مبتنی بر v{source_version.version_number}",
        source_type=source_version.source_type,
        source_image_id=source_version.source_image_id,
        bpmn_xml=source_version.bpmn_xml,
        created_by=user_id,
    )
    db.add(draft)
    db.flush()
    sync_process_version_graph(db, version=draft, bpmn_xml=source_version.bpmn_xml)
    db.refresh(draft)
    return draft


def compare_process_versions(db: Session, ver_a: ProcessVersion, ver_b: ProcessVersion) -> dict[str, Any]:
    acts_a = {
        a.stable_step_id: a
        for a in db.query(ProcessActivity).filter(ProcessActivity.process_version_id == ver_a.id).all()
    }
    acts_b = {
        a.stable_step_id: a
        for a in db.query(ProcessActivity).filter(ProcessActivity.process_version_id == ver_b.id).all()
    }
    keys_a, keys_b = set(acts_a.keys()), set(acts_b.keys())
    added = [{"stable_step_id": k, "name": acts_b[k].name, "type": acts_b[k].activity_type} for k in sorted(keys_b - keys_a)]
    removed = [{"stable_step_id": k, "name": acts_a[k].name, "type": acts_a[k].activity_type} for k in sorted(keys_a - keys_b)]
    modified = []
    for k in sorted(keys_a & keys_b):
        aa, ab = acts_a[k], acts_b[k]
        if aa.name != ab.name or aa.activity_type != ab.activity_type or aa.lane_key != ab.lane_key or aa.sla_hours != ab.sla_hours:
            modified.append(
                {
                    "stable_step_id": k,
                    "before": {"name": aa.name, "type": aa.activity_type, "lane": aa.lane_key, "sla_hours": aa.sla_hours},
                    "after": {"name": ab.name, "type": ab.activity_type, "lane": ab.lane_key, "sla_hours": ab.sla_hours},
                }
            )
    flows_a = {(f.source_element_id, f.target_element_id) for f in db.query(ProcessFlow).filter(ProcessFlow.process_version_id == ver_a.id).all()}
    flows_b = {(f.source_element_id, f.target_element_id) for f in db.query(ProcessFlow).filter(ProcessFlow.process_version_id == ver_b.id).all()}
    return {
        "version_a": {"id": ver_a.id, "version_number": ver_a.version_number, "status": ver_a.status},
        "version_b": {"id": ver_b.id, "version_number": ver_b.version_number, "status": ver_b.status},
        "added_activities": added,
        "removed_activities": removed,
        "modified_activities": modified,
        "added_flows": [{"source": s, "target": t} for s, t in sorted(flows_b - flows_a)],
        "removed_flows": [{"source": s, "target": t} for s, t in sorted(flows_a - flows_b)],
    }


def import_process_from_graph_payload(
    db: Session,
    *,
    organization_id: str,
    user_id: str,
    name: str,
    nodes: list[dict[str, Any]],
    flows: list[dict[str, Any]],
    lanes: Optional[list[dict[str, Any]]] = None,
    bpmn_xml: Optional[str] = None,
    category: str = "عملیاتی",
    description: str = "",
    linked_dataset_id: Optional[str] = None,
    source_type: str = "dashboard_bpmn",
) -> tuple[ProcessDefinition, ProcessVersion]:
    """Convert any Dashboard/Excel/Legacy BPMN node-edge graph into an editable BPMN 2.0 ProcessDefinition."""
    temp_proc_id = gen_uuid()
    xml_text = (bpmn_xml or "").strip()
    if not xml_text:
        xml_text = build_bpmn_xml_from_graph(
            process_id=temp_proc_id,
            process_name=name,
            nodes=nodes,
            flows=flows,
            lanes=lanes,
        )
    return create_process_with_initial_version(
        db,
        organization_id=organization_id,
        user_id=user_id,
        name=name,
        description=description or "تبدیل‌شده از نمودار BPMN داشبورد به استودیوی استاندارد BPMN 2.0",
        category=category,
        bpmn_xml=xml_text,
        source_type=source_type,
        linked_dataset_id=linked_dataset_id,
    )
