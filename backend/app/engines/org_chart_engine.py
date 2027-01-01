"""Dynamic DB-Query Organizational Chart Engine, Tree Validator & Mandatory Backend Scope Enforcer.

Zero-hardcode architecture:
- Connects dynamically to any configured DataSource + SQL Query, Warehouse Dataset, or manual admin CRUD.
- Supports single combined Query (units + personnel) or split Queries (units Query + personnel Query).
- Validates tree integrity: duplicate IDs, invalid/orphan parent references, cycles (DFS 3-color), and incomplete records.
- Resolves recursive subtree / self-only organizational data security scope for Backend enforcement across all APIs.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.permissions import permission_resolver
from app.core.security import decrypt_secret
from app.core.session_policy import get_effective_session_policy
from app.core.sql_guard import validate_readonly_sql_ast
from app.engines.connectors import DataConnectorEngine
from app.engines.warehouse import warehouse
from app.models.data import DataSource, DataSourceCredential, Dataset
from app.models.identity import User
from app.models.intelligence import ProcessDatasetMapping
from app.models.org_chart import (
    OrgChartAssignment,
    OrgChartSource,
    OrgChartUnit,
    OrgSecuritySetting,
)


def norm_py_text(val: Any) -> str:
    s = str(val or "").strip()
    for a, b in (
        ("ي", "ی"),
        ("ى", "ی"),
        ("ك", "ک"),
        ("\u200c", " "),
        ("\u200f", ""),
    ):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def sql_norm_col(col_name: str) -> str:
    return (
        f'TRIM(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(COALESCE(CAST("{col_name}" AS VARCHAR), \'\'), '
        f"'ي', 'ی'), 'ى', 'ی'), 'ك', 'ک'), CHR(8204), ' '), '  ', ' '))"
    )

# Permissive safe column name check (supports ASCII & Persian Unicode identifiers safely quoted in DuckDB)
_SAFE_COL_RE = re.compile(r'^[^\x00-\x1f"`;\\]{1,128}$')


def _is_safe_ident(name: Optional[str]) -> bool:
    if not name or not isinstance(name, str):
        return False
    s = name.strip()
    if not s or s.startswith("--"):
        return False
    return bool(_SAFE_COL_RE.match(s))


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in ("none", "nan", "nat", "null"):
        return ""
    return norm_py_text(s)


def _norm_lower(val: Any) -> str:
    return _clean_str(val).lower()


def _normalize_role_to_scope(role_raw: Any, role_scope_rules: Optional[dict[str, str]] = None) -> tuple[str, str]:
    """Maps raw position/role text to canonical (position_role, scope_mode)."""
    s = _norm_lower(role_raw)
    if role_scope_rules and isinstance(role_scope_rules, dict):
        for k, v in role_scope_rules.items():
            if _norm_lower(k) == s and v in ("subtree", "self_only"):
                return (s or "custom"), v

    if any(t in s for t in ("ceo", "director", "head", "مدیرعامل", "مدیر کل", "مدیرکل", "رئیس سازمان", "رییس سازمان")):
        return "head", "subtree"
    if any(t in s for t in ("deputy", "vice", "معاون", "معاونت")):
        return "deputy", "subtree"
    if any(t in s for t in ("manager", "chief", "supervisor", "مدیر", "رئیس", "رییس", "سرپرست", "مسئول واحد", "مسئول دفتر")):
        return "manager", "subtree"
    return (s or "staff"), "self_only"


def _infer_level_order(level_raw: Any, level_order_map: Optional[dict[str, int]] = None, depth_fallback: int = 0) -> tuple[str, int]:
    s = _norm_lower(level_raw)
    if level_order_map and isinstance(level_order_map, dict):
        for k, v in level_order_map.items():
            if _norm_lower(k) == s:
                try:
                    return _clean_str(level_raw) or "unit", int(v)
                except Exception:
                    pass
    if any(t in s for t in ("ceo", "root", "org", "سازمان", "ریاست", "مدیرعامل", "ستاد")):
        return _clean_str(level_raw) or "organization", 0
    if any(t in s for t in ("deputy", "directorate", "vice", "معاونت")):
        return _clean_str(level_raw) or "deputy", 1
    if any(t in s for t in ("office", "department", "دفتر", "اداره کل", "مدیریت")):
        return _clean_str(level_raw) or "office", 2
    if any(t in s for t in ("unit", "section", "team", "group", "واحد", "اداره", "گروه", "بخش")):
        return _clean_str(level_raw) or "unit", 3
    if s.isdigit():
        return _clean_str(level_raw), int(s)
    return _clean_str(level_raw) or f"level_{depth_fallback}", depth_fallback


def normalize_org_source_mode(source_mode: Optional[str]) -> str:
    """
    Canonical source mode contract:
    - 'dataset' (also accepts legacy frontend alias 'dataset_query')
    - 'datasource_query' (also accepts 'datasource' / 'sql_query')
    - 'manual'
    """
    mode = (source_mode or "datasource_query").strip().lower()
    if mode in ("dataset", "dataset_query"):
        return "dataset"
    if mode in ("datasource_query", "datasource", "sql_query"):
        return "datasource_query"
    if mode == "manual":
        return "manual"
    return mode


def fetch_org_source_rows(
    db: Session,
    organization_id: str,
    *,
    source_mode: str,
    data_source_id: Optional[str] = None,
    dataset_id: Optional[str] = None,
    sql_query: Optional[str] = None,
    source_table: Optional[str] = None,
    limit: int = 5000,
) -> dict[str, Any]:
    """Executes read-only DataSource SQL Query or Warehouse Dataset query without hardcoding tables/columns."""
    bounded = max(1, min(int(limit or 5000), 25000))
    mode = normalize_org_source_mode(source_mode)

    if mode == "manual":
        return {"columns": [], "rows": [], "row_count": 0}

    if mode == "dataset":
        if not dataset_id:
            raise ValueError("برای منبع نوع Dataset انتخاب دیتاست الزامی است.")
        ds = (
            db.query(Dataset)
            .filter(Dataset.id == dataset_id, Dataset.organization_id == organization_id)
            .first()
        )
        if not ds:
            raise ValueError("دیتاست انتخاب‌شده یافت نشد.")
        q_text = (sql_query or "").strip()
        if q_text:
            validate_readonly_sql_ast(q_text, allowed_tables=[ds.warehouse_table], dialect="duckdb", require_table_allowlist=True)
            res = warehouse.execute_query(q_text, limit=bounded)
        else:
            res = warehouse.execute_query(f'SELECT * FROM "{ds.warehouse_table}" LIMIT {bounded}', limit=bounded)
        return {"columns": res.get("columns", []), "rows": res.get("rows", []), "row_count": len(res.get("rows", []))}

    if mode == "datasource_query":
        if not data_source_id:
            raise ValueError("برای منبع نوع DataSource Query انتخاب منبع داده الزامی است.")
        src = (
            db.query(DataSource)
            .filter(DataSource.id == data_source_id, DataSource.organization_id == organization_id)
            .first()
        )
        if not src:
            raise ValueError("منبع داده انتخاب‌شده یافت نشد.")
        q_text = (sql_query or "").strip()
        tbl = (source_table or "").strip()
        if not q_text and not tbl:
            raise ValueError("وارد کردن SQL Query خواندنی یا نام جدول الزامی است.")
        cred_row = db.query(DataSourceCredential).filter(DataSourceCredential.data_source_id == src.id).first()
        creds = json.loads(decrypt_secret(cred_row.encrypted_payload)) if cred_row else {}
        df = DataConnectorEngine.extract_dataframe(
            src.source_type,
            src.config_json,
            creds,
            query=q_text if q_text else None,
            table_name=tbl if not q_text else None,
            read_only=True,
            max_rows=bounded,
        )
        df_lim = df.head(bounded)
        rows = json.loads(df_lim.to_json(orient="records", date_format="iso"))
        return {"columns": list(df_lim.columns), "rows": rows, "row_count": len(rows)}

    raise ValueError(f"نوع منبع چارت سازمانی پشتیبانی نمی‌شود: {source_mode}")


def suggest_org_chart_mapping(
    columns: list[str],
    personnel_columns: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Non-binding heuristic column suggestions to speed up dynamic admin mapping."""
    def _pick(cols: list[str], patterns: tuple[str, ...]) -> str:
        normed = [(c, _norm_lower(c).replace("_", " ")) for c in cols]
        for pat in patterns:
            for orig, low in normed:
                if low == pat:
                    return orig
        for pat in patterns:
            for orig, low in normed:
                if pat in low:
                    return orig
        return ""

    p_cols = personnel_columns or columns
    return {
        "unit_id_col": _pick(columns, ("unit_id", "org_unit_id", "department_id", "node_id", "code", "کد واحد", "شناسه واحد", "id")),
        "parent_id_col": _pick(columns, ("parent_id", "parent_unit_id", "parent_code", "manager_unit_id", "شناسه والد", "کد والد", "والد", "parent")),
        "unit_name_col": _pick(columns, ("unit_name", "org_unit_name", "department_name", "office_name", "title", "نام واحد", "عنوان واحد", "واحد")),
        "unit_level_col": _pick(columns, ("unit_level", "level", "org_level", "node_type", "سطح واحد", "نوع واحد", "سطح")),
        "sort_order_col": _pick(columns, ("sort_order", "display_order", "order_no", "rank", "ترتیب", "اولویت")),
        "person_id_col": _pick(p_cols, ("person_id", "employee_id", "user_code", "personnel_code", "کد پرسنلی", "شناسه شخص")),
        "person_name_col": _pick(p_cols, ("person_name", "full_name", "employee_name", "assignee_name", "نام و نام خانوادگی", "نام فرد", "نام کارشناس")),
        "person_username_col": _pick(p_cols, ("username", "user_name", "login", "samaccountname", "نام کاربری", "ایمیل", "email")),
        "post_title_col": _pick(p_cols, ("position_title", "post_title", "org_post", "job_title", "عنوان سمت", "پست سازمانی", "سمت")),
        "role_in_unit_col": _pick(p_cols, ("role_in_unit", "position_role", "role", "is_manager", "جایگاه", "نقش در واحد")),
        "manager_id_col": _pick(p_cols, ("manager_id", "supervisor_id", "boss_id", "head_id", "شناسه مدیر", "کد مدیر", "مدیر مستقیم")),
        "is_active_col": _pick(p_cols, ("is_active", "active", "status_active", "enabled", "فعال", "وضعیت فعال")),
        "person_unit_id_col": _pick(p_cols, ("unit_id", "org_unit_id", "department_id", "کد واحد", "شناسه واحد")),
        "root_unit_id": "",
        "person_placement_level": "mapped_unit",
        "manager_link_mode": "subtree_manager",
        "allow_multi_assignment": True,
        "required_fields": ["unit_id_col", "unit_name_col"],
        "optional_fields": [
            "parent_id_col", "unit_level_col", "sort_order_col", "root_unit_id",
            "person_id_col", "person_name_col", "person_username_col",
            "post_title_col", "role_in_unit_col", "manager_id_col", "is_active_col",
        ],
        "dataset_unit_cols": [],
        "dataset_assignee_cols": [],
        "dataset_post_cols": [],
        "level_to_dataset_cols": {},
    }


def validate_org_chart_structure(
    unit_records: list[dict[str, Any]],
    assignment_records: Optional[list[dict[str, Any]]] = None,
    *,
    expected_root_unit_id: Optional[str] = None,
    allow_multi_assignment: bool = True,
    max_roots: Optional[int] = None,
) -> dict[str, Any]:
    """
    Full graph/tree integrity check:
    1. Incomplete unit/assignment records (missing unit_id or unit_name).
    2. Duplicate unit_ids (reporting exact conflicting records).
    3. Invalid parent_id references (orphans whose parent does not exist in unit_ids).
    4. Cycles in parent->child links (including self-loops and multi-node cycles via 3-color DFS).
    5. Unauthorized rootless units (unexpected multiple roots or missing configured root_unit_id).
    6. Duplicate persons (same external_person_id/username with conflicting names or duplicate rows).
    7. Unauthorized multi-assignments (when allow_multi_assignment=False or multiple primary assignments).
    """
    incomplete_records: list[dict[str, Any]] = []
    duplicate_unit_ids: list[dict[str, Any]] = []
    invalid_parent_ids: list[dict[str, Any]] = []
    cycles: list[dict[str, Any]] = []
    unauthorized_rootless_units: list[dict[str, Any]] = []
    duplicate_persons: list[dict[str, Any]] = []
    unauthorized_multi_assignments: list[dict[str, Any]] = []
    warnings: list[str] = []

    seen_units: dict[str, list[dict[str, Any]]] = {}
    unique_units: dict[str, dict[str, Any]] = {}

    for idx, rec in enumerate(unit_records):
        uid = _clean_str(rec.get("external_unit_id") or rec.get("unit_id"))
        uname = _clean_str(rec.get("unit_name"))
        pid = _clean_str(rec.get("parent_external_id") or rec.get("parent_id"))
        if not uid or not uname:
            incomplete_records.append(
                {
                    "record_type": "unit",
                    "row_index": idx + 1,
                    "unit_id": uid,
                    "unit_name": uname,
                    "reason_fa": "شناسه واحد یا نام واحد خالی است.",
                }
            )
            continue
        norm_rec = {
            "external_unit_id": uid,
            "parent_external_id": pid or None,
            "unit_name": uname,
            "unit_level": _clean_str(rec.get("unit_level")) or "unit",
            "row_index": idx + 1,
        }
        seen_units.setdefault(uid, []).append(norm_rec)
        if uid not in unique_units:
            unique_units[uid] = norm_rec

    for uid, occs in seen_units.items():
        if len(occs) > 1:
            distinct_defs = {(o["unit_name"], o["parent_external_id"] or "") for o in occs}
            duplicate_unit_ids.append(
                {
                    "unit_id": uid,
                    "count": len(occs),
                    "conflicting": len(distinct_defs) > 1,
                    "rows": [o["row_index"] for o in occs],
                    "names": sorted({o["unit_name"] for o in occs}),
                }
            )

    # Check invalid parent_id (orphans)
    for uid, u in unique_units.items():
        pid = u["parent_external_id"]
        if pid and pid == uid:
            cycles.append({"cycle_path": [uid, uid], "type": "self_loop", "message_fa": f"واحد «{u['unit_name']}» ({uid}) والد خودش است."})
        elif pid and pid not in unique_units:
            invalid_parent_ids.append(
                {
                    "unit_id": uid,
                    "unit_name": u["unit_name"],
                    "invalid_parent_id": pid,
                    "message_fa": f"والد «{pid}» برای واحد «{u['unit_name']}» ({uid}) در ساختار وجود ندارد.",
                }
            )

    # Cycle detection walking parent pointers (3-color state: 0=unvisited, 1=visiting, 2=visited)
    state: dict[str, int] = {}
    recorded_cycle_sigs: set[tuple[str, ...]] = set()
    for uid in unique_units:
        if state.get(uid, 0) != 0:
            continue
        path: list[str] = []
        pos_in_path: dict[str, int] = {}
        curr: Optional[str] = uid
        while curr and curr in unique_units:
            st = state.get(curr, 0)
            if st == 2:
                break
            if st == 1:
                cyc_start = pos_in_path[curr]
                cyc_nodes = path[cyc_start:] + [curr]
                if len(cyc_nodes) >= 2:
                    canon = tuple(sorted(cyc_nodes[:-1]))
                    if canon not in recorded_cycle_sigs:
                        recorded_cycle_sigs.add(canon)
                        if not (len(cyc_nodes) == 2 and cyc_nodes[0] == cyc_nodes[1]):
                            cycles.append(
                                {
                                    "cycle_path": cyc_nodes,
                                    "type": "cycle",
                                    "message_fa": "حلقه در سلسله‌مراتب سازمانی: " + " ← ".join(cyc_nodes),
                                }
                            )
                break
            state[curr] = 1
            pos_in_path[curr] = len(path)
            path.append(curr)
            pid = unique_units[curr]["parent_external_id"]
            curr = pid if (pid and pid in unique_units) else None
        for node_id in path:
            state[node_id] = 2

    # Root validation (unauthorized rootless units)
    root_candidates = [
        uid for uid, urec in unique_units.items()
        if not urec["parent_external_id"] or urec["parent_external_id"] not in unique_units
    ]
    exp_root = _clean_str(expected_root_unit_id)
    if exp_root:
        if exp_root not in unique_units:
            unauthorized_rootless_units.append(
                {
                    "unit_id": exp_root,
                    "reason": "missing_expected_root",
                    "message_fa": f"گره ریشه تعیین‌شده «{exp_root}» در داده‌های چارت یافت نشد.",
                }
            )
        for rc in root_candidates:
            if rc != exp_root and not unique_units[rc]["parent_external_id"]:
                unauthorized_rootless_units.append(
                    {
                        "unit_id": rc,
                        "unit_name": unique_units[rc]["unit_name"],
                        "reason": "unauthorized_rootless_unit",
                        "message_fa": f"واحد «{unique_units[rc]['unit_name']}» ({rc}) بدون والد است در حالی که ریشه اصلی «{exp_root}» تعریف شده است.",
                    }
                )
    elif max_roots is not None and len(root_candidates) > max_roots:
        for rc in root_candidates[max_roots:]:
            unauthorized_rootless_units.append(
                {
                    "unit_id": rc,
                    "unit_name": unique_units[rc]["unit_name"],
                    "reason": "extra_rootless_unit",
                    "message_fa": f"واحد بدون والد غیرمجاز «{unique_units[rc]['unit_name']}» ({rc}) علاوه بر ریشه اصلی وجود دارد.",
                }
            )

    # Assignment validation (including duplicate persons & unauthorized multi-assignments)
    person_seen: dict[str, list[dict[str, Any]]] = {}
    person_units: dict[str, set[str]] = {}
    person_primary_count: dict[str, int] = {}

    for idx, asg in enumerate(assignment_records or []):
        auid = _clean_str(asg.get("external_unit_id") or asg.get("unit_id"))
        pname = _clean_str(asg.get("person_name"))
        uname = _clean_str(asg.get("username"))
        epid = _clean_str(asg.get("external_person_id") or asg.get("person_id"))
        uid_sys = _clean_str(asg.get("user_id"))
        if not auid:
            incomplete_records.append(
                {
                    "record_type": "assignment",
                    "row_index": idx + 1,
                    "person_name": pname,
                    "reason_fa": "شناسه واحد منتسب برای شخص خالی است.",
                }
            )
            continue
        if auid not in unique_units:
            invalid_parent_ids.append(
                {
                    "record_type": "assignment",
                    "unit_id": auid,
                    "person_name": pname or uname,
                    "invalid_parent_id": auid,
                    "message_fa": f"شخص «{pname or uname}» به واحد ناموجود «{auid}» منتسب شده است.",
                }
            )
        if not pname and not uname and not uid_sys:
            incomplete_records.append(
                {
                    "record_type": "assignment",
                    "row_index": idx + 1,
                    "unit_id": auid,
                    "reason_fa": "نام شخص، نام کاربری یا کاربر سیستم برای انتساب مشخص نشده است.",
                }
            )
            continue

        pkey = _norm_lower(epid or uname or uid_sys or pname)
        if pkey:
            person_seen.setdefault(pkey, []).append(
                {
                    "row_index": idx + 1,
                    "unit_id": auid,
                    "person_name": pname,
                    "username": uname,
                    "external_person_id": epid,
                    "position_title": _clean_str(asg.get("position_title")),
                }
            )
            person_units.setdefault(pkey, set()).add(auid)
            if asg.get("is_primary", True):
                person_primary_count[pkey] = person_primary_count.get(pkey, 0) + 1

    for pkey, entries in person_seen.items():
        if len(entries) > 1:
            unit_row_pairs: dict[str, int] = {}
            names = {e["person_name"] for e in entries if e["person_name"]}
            for e in entries:
                unit_row_pairs[e["unit_id"]] = unit_row_pairs.get(e["unit_id"], 0) + 1
            same_unit_dups = [u for u, cnt in unit_row_pairs.items() if cnt > 1]
            if same_unit_dups or len(names) > 1:
                duplicate_persons.append(
                    {
                        "person_key": pkey,
                        "occurrences": len(entries),
                        "names": sorted(names),
                        "units": sorted(person_units.get(pkey, set())),
                        "message_fa": f"شخص تکراری «{next(iter(names), pkey)}» با {len(entries)} رکورد در واحد(های) {', '.join(sorted(person_units.get(pkey, set())))} شناسایی شد.",
                    }
                )
        units_for_p = person_units.get(pkey, set())
        if len(units_for_p) > 1 and not allow_multi_assignment:
            unauthorized_multi_assignments.append(
                {
                    "person_key": pkey,
                    "person_name": entries[0].get("person_name") or pkey,
                    "unit_ids": sorted(units_for_p),
                    "reason": "multi_assignment_disabled",
                    "message_fa": f"چندانتساب غیرمجاز برای «{entries[0].get('person_name') or pkey}» در {len(units_for_p)} واحد ({', '.join(sorted(units_for_p))}) در حالی که چندانتسابی غیرفعال است.",
                }
            )

    conflicting_dups = [d for d in duplicate_unit_ids if d["conflicting"]]
    if duplicate_unit_ids and not conflicting_dups:
        warnings.append(
            f"{len(duplicate_unit_ids)} شناسه واحد در چند ردیف تکرار شده است (احتمالاً ناشی از وجود چند شخص در یک واحد در Query ترکیبی؛ ردیف‌های یکتا تجمیع شدند)."
        )
    if conflicting_dups:
        warnings.append(f"{len(conflicting_dups)} شناسه واحد تکراری با نام یا والد متناقض شناسایی شد.")
    if invalid_parent_ids:
        warnings.append(f"{len(invalid_parent_ids)} ارجاع والد نامعتبر / گره یتیم شناسایی شد.")
    if cycles:
        warnings.append(f"{len(cycles)} حلقه ساختاری در چارت سازمانی شناسایی شد.")
    if unauthorized_rootless_units:
        warnings.append(f"{len(unauthorized_rootless_units)} واحد بدون والد غیرمجاز یا ریشه نامعتبر شناسایی شد.")
    if duplicate_persons:
        warnings.append(f"{len(duplicate_persons)} رکورد تکراری پرسنل شناسایی شد.")
    if unauthorized_multi_assignments:
        warnings.append(f"{len(unauthorized_multi_assignments)} مورد چندانتساب غیرمجاز پرسنل شناسایی شد.")
    if incomplete_records:
        warnings.append(f"{len(incomplete_records)} رکورد ناقص در ورودی شناسایی شد.")

    has_blocking_errors = bool(conflicting_dups or cycles)
    is_fully_clean = not (
        conflicting_dups
        or invalid_parent_ids
        or cycles
        or incomplete_records
        or unauthorized_rootless_units
        or duplicate_persons
        or unauthorized_multi_assignments
    )
    return {
        "is_valid": not has_blocking_errors,
        "is_fully_clean": is_fully_clean,
        "can_sync": not has_blocking_errors,
        "total_unique_units": len(unique_units),
        "root_count": len(root_candidates),
        "duplicate_unit_ids": conflicting_dups,
        "non_conflicting_repeated_unit_ids": [d for d in duplicate_unit_ids if not d["conflicting"]],
        "invalid_parent_ids": invalid_parent_ids,
        "cycles": cycles,
        "unauthorized_rootless_units": unauthorized_rootless_units,
        "duplicate_persons": duplicate_persons,
        "unauthorized_multi_assignments": unauthorized_multi_assignments,
        "incomplete_records": incomplete_records,
        "warnings": warnings,
    }


def _is_truthy_active(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, bool):
        return val
    s = _norm_lower(val)
    if not s:
        return True
    return s not in ("0", "false", "no", "inactive", "disabled", "غیرفعال", "خیر", "off")


def _extract_mapped_records_from_source(
    db: Session,
    organization_id: str,
    source: OrgChartSource,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    mapping = dict(source.mapping_json or {})
    unit_res = fetch_org_source_rows(
        db,
        organization_id,
        source_mode=source.source_mode,
        data_source_id=source.data_source_id,
        dataset_id=source.dataset_id,
        sql_query=source.sql_query,
        source_table=source.source_table,
    )
    unit_rows_raw = unit_res.get("rows", [])

    has_second_query = bool((source.personnel_sql_query or "").strip())
    if has_second_query:
        pers_res = fetch_org_source_rows(
            db,
            organization_id,
            source_mode=source.source_mode,
            data_source_id=source.data_source_id,
            dataset_id=source.dataset_id,
            sql_query=source.personnel_sql_query,
        )
        pers_rows_raw = pers_res.get("rows", [])
    else:
        pers_rows_raw = unit_rows_raw

    uid_col = mapping.get("unit_id_col") or ""
    pid_col = mapping.get("parent_id_col") or ""
    uname_col = mapping.get("unit_name_col") or ""
    ulevel_col = mapping.get("unit_level_col") or ""
    sort_col = mapping.get("sort_order_col") or ""
    is_active_col = mapping.get("is_active_col") or ""
    level_order_map = mapping.get("level_order_map") or {}
    role_scope_rules = mapping.get("role_scope_rules") or {}

    unit_records: list[dict[str, Any]] = []
    for idx, r in enumerate(unit_rows_raw):
        if is_active_col and not _is_truthy_active(r.get(is_active_col)):
            continue
        uid = _clean_str(r.get(uid_col)) if uid_col else ""
        uname = _clean_str(r.get(uname_col)) if uname_col else ""
        pid = _clean_str(r.get(pid_col)) if pid_col else ""
        raw_lvl = r.get(ulevel_col) if ulevel_col else ""
        lvl_label, lvl_order = _infer_level_order(raw_lvl, level_order_map=level_order_map)
        sort_val = idx
        if sort_col and r.get(sort_col) is not None:
            try:
                sort_val = int(float(r.get(sort_col)))
            except Exception:
                sort_val = idx
        aliases_raw = r.get(mapping.get("unit_aliases_col") or "") if mapping.get("unit_aliases_col") else None
        aliases = [uname] if uname else []
        if uid and uid not in aliases:
            aliases.append(uid)
        if isinstance(aliases_raw, str) and aliases_raw.strip():
            for part in aliases_raw.split(","):
                cp = _clean_str(part)
                if cp and cp not in aliases:
                    aliases.append(cp)
        unit_records.append(
            {
                "external_unit_id": uid,
                "parent_external_id": pid or None,
                "unit_name": uname,
                "unit_level": lvl_label,
                "level_order": lvl_order,
                "sort_order": sort_val,
                "dataset_match_values": aliases,
                "metadata": {"raw_level": _clean_str(raw_lvl), "sort_order": sort_val},
            }
        )

    p_id_col = mapping.get("person_id_col") or ""
    p_name_col = mapping.get("person_name_col") or ""
    p_user_col = mapping.get("person_username_col") or mapping.get("username_col") or ""
    p_post_col = mapping.get("post_title_col") or mapping.get("position_title_col") or ""
    p_role_col = mapping.get("role_in_unit_col") or mapping.get("position_role_col") or ""
    p_mgr_col = mapping.get("manager_id_col") or ""
    p_unit_col = mapping.get("person_unit_id_col") or uid_col
    placement_level = str(mapping.get("person_placement_level") or "mapped_unit").strip().lower()
    manager_link_mode = str(mapping.get("manager_link_mode") or "subtree_manager").strip().lower()

    # Determine leaf units if person_placement_level == 'leaf_only'
    parent_set = {u["parent_external_id"] for u in unit_records if u.get("parent_external_id")}
    leaf_units = {u["external_unit_id"] for u in unit_records if u["external_unit_id"] and u["external_unit_id"] not in parent_set}

    # Collect manager_ids referenced by personnel rows so referenced managers get subtree scope
    referenced_manager_ids: set[str] = set()
    if p_mgr_col:
        for r in pers_rows_raw:
            mid = _clean_str(r.get(p_mgr_col))
            if mid:
                referenced_manager_ids.add(_norm_lower(mid))

    has_person_cols = bool(p_name_col or p_user_col or p_id_col)
    assignment_records: list[dict[str, Any]] = []
    if has_person_cols:
        for r in pers_rows_raw:
            if is_active_col and not _is_truthy_active(r.get(is_active_col)):
                continue
            auid = _clean_str(r.get(p_unit_col)) if p_unit_col else ""
            if placement_level == "leaf_only" and leaf_units and auid and auid not in leaf_units:
                continue
            pname = _clean_str(r.get(p_name_col)) if p_name_col else ""
            puname = _clean_str(r.get(p_user_col)) if p_user_col else ""
            epid = _clean_str(r.get(p_id_col)) if p_id_col else ""
            ptitle = _clean_str(r.get(p_post_col)) if p_post_col else ""
            prole_raw = _clean_str(r.get(p_role_col)) if p_role_col else ""
            pmgr = _clean_str(r.get(p_mgr_col)) if p_mgr_col else ""
            if not (pname or puname or epid):
                continue
            pos_role, scope_mode = _normalize_role_to_scope(prole_raw or ptitle, role_scope_rules=role_scope_rules)
            # If referenced as manager_id (or role explicitly manager/unit_head), elevate to subtree unless manager_link_mode says self_only
            is_referenced_mgr = any(_norm_lower(k) in referenced_manager_ids for k in (epid, puname, pname) if k)
            if is_referenced_mgr and manager_link_mode in ("subtree_manager", "unit_head"):
                if pos_role == "staff":
                    pos_role = "manager"
                scope_mode = "subtree"
            match_vals = [v for v in (pname, puname, epid) if v]
            assignment_records.append(
                {
                    "external_unit_id": auid,
                    "external_person_id": epid or None,
                    "person_name": pname or puname or epid,
                    "username": puname or None,
                    "position_title": ptitle or prole_raw,
                    "position_role": pos_role,
                    "scope_mode": scope_mode,
                    "manager_external_id": pmgr or None,
                    "dataset_match_values": list(dict.fromkeys(match_vals)),
                }
            )

    return unit_records, assignment_records


def preview_org_chart_sync(
    db: Session,
    organization_id: str,
    source: OrgChartSource,
    *,
    conflict_policy: str = "preserve_manual",
) -> dict[str, Any]:
    """Dry-run sync preview: executes live source query, validates tree, builds diff vs current DB & preview tree without mutating DB."""
    mapping = dict(source.mapping_json or {})
    unit_records, assignment_records = _extract_mapped_records_from_source(db, organization_id, source)
    val_report = validate_org_chart_structure(
        unit_records,
        assignment_records,
        expected_root_unit_id=mapping.get("root_unit_id"),
        allow_multi_assignment=bool(mapping.get("allow_multi_assignment", True)),
    )

    clean_units: dict[str, dict[str, Any]] = {}
    for ur in unit_records:
        uid = ur["external_unit_id"]
        if uid and ur["unit_name"] and uid not in clean_units:
            clean_units[uid] = ur

    existing_units = {
        u.external_unit_id: u
        for u in db.query(OrgChartUnit).filter(OrgChartUnit.organization_id == organization_id).all()
    }
    to_add_units: list[dict[str, Any]] = []
    to_update_units: list[dict[str, Any]] = []
    to_deactivate_units: list[dict[str, Any]] = []
    manual_conflicts: list[dict[str, Any]] = []

    for uid, ur in clean_units.items():
        if uid not in existing_units:
            to_add_units.append({"external_unit_id": uid, "unit_name": ur["unit_name"], "parent_external_id": ur.get("parent_external_id")})
        else:
            eu = existing_units[uid]
            is_manual = bool((eu.metadata_json or {}).get("manual_edited") or (eu.metadata_json or {}).get("manual_created"))
            changed = (
                eu.unit_name != ur["unit_name"]
                or (eu.parent_external_id or None) != (ur.get("parent_external_id") or None)
                or eu.unit_level != ur["unit_level"]
                or not eu.is_active
            )
            if is_manual and changed:
                manual_conflicts.append(
                    {
                        "entity": "unit",
                        "external_unit_id": uid,
                        "unit_name": eu.unit_name,
                        "incoming_name": ur["unit_name"],
                        "policy": conflict_policy,
                    }
                )
            elif changed:
                to_update_units.append({"external_unit_id": uid, "unit_name": ur["unit_name"], "parent_external_id": ur.get("parent_external_id")})

    for uid, eu in existing_units.items():
        if uid not in clean_units and eu.source_id == source.id and eu.is_active:
            is_manual = bool((eu.metadata_json or {}).get("manual_created"))
            if not is_manual:
                to_deactivate_units.append({"external_unit_id": uid, "unit_name": eu.unit_name})

    existing_asgs = (
        db.query(OrgChartAssignment)
        .filter(OrgChartAssignment.organization_id == organization_id, OrgChartAssignment.is_active == True)
        .all()
    )
    unit_id_to_ext = {u.id: u.external_unit_id for u in existing_units.values()}
    prev_keys = {
        (unit_id_to_ext.get(a.unit_id, ""), _norm_lower(a.external_person_id or a.username or a.person_name))
        for a in existing_asgs
    }
    to_add_asgs = 0
    to_update_asgs = 0
    seen_inc_keys: set[tuple[str, str]] = set()
    for ar in assignment_records:
        key = (ar["external_unit_id"], _norm_lower(ar.get("external_person_id") or ar.get("username") or ar["person_name"]))
        seen_inc_keys.add(key)
        if key in prev_keys:
            to_update_asgs += 1
        else:
            to_add_asgs += 1
    to_deactivate_asgs = sum(
        1 for a in existing_asgs
        if not (a.metadata_json or {}).get("manual_created")
        and (unit_id_to_ext.get(a.unit_id, ""), _norm_lower(a.external_person_id or a.username or a.person_name)) not in seen_inc_keys
    )

    # Build lightweight hierarchical preview tree
    asg_by_u: dict[str, list[dict[str, Any]]] = {}
    for ar in assignment_records:
        asg_by_u.setdefault(ar["external_unit_id"], []).append(
            {
                "person_name": ar["person_name"],
                "username": ar.get("username"),
                "position_title": ar.get("position_title"),
                "scope_mode": ar.get("scope_mode"),
            }
        )
    children_map: dict[Optional[str], list[dict[str, Any]]] = {}
    for uid, ur in clean_units.items():
        pid = ur.get("parent_external_id")
        eff_pid = pid if (pid and pid in clean_units and pid != uid) else None
        children_map.setdefault(eff_pid, []).append(ur)

    def _pnode(ur: dict[str, Any], visited: set[str]) -> dict[str, Any]:
        uid = ur["external_unit_id"]
        ch = []
        if uid not in visited:
            nv = visited | {uid}
            for c in sorted(children_map.get(uid, []), key=lambda x: (x.get("sort_order", 0), x["unit_name"])):
                ch.append(_pnode(c, nv))
        return {
            "external_unit_id": uid,
            "unit_name": ur["unit_name"],
            "unit_level": ur["unit_level"],
            "assignments": asg_by_u.get(uid, []),
            "children": ch,
        }

    preview_tree = [_pnode(u, set()) for u in sorted(children_map.get(None, []), key=lambda x: (x.get("sort_order", 0), x["unit_name"]))]

    return {
        "validation": val_report,
        "conflict_policy": conflict_policy,
        "diff": {
            "to_add_units": to_add_units[:200],
            "to_update_units": to_update_units[:200],
            "to_deactivate_units": to_deactivate_units[:200],
            "to_add_units_count": len(to_add_units),
            "to_update_units_count": len(to_update_units),
            "to_deactivate_units_count": len(to_deactivate_units),
            "to_add_assignments_count": to_add_asgs,
            "to_update_assignments_count": to_update_asgs,
            "to_deactivate_assignments_count": to_deactivate_asgs,
            "manual_conflicts": manual_conflicts,
        },
        "preview_tree": preview_tree,
    }


def sync_org_chart_from_source(
    db: Session,
    user: User,
    source: OrgChartSource,
    *,
    strict: bool = False,
    conflict_policy: str = "preserve_manual",
) -> dict[str, Any]:
    """Pulls live rows from DataSource Query / Dataset, validates tree integrity, and syncs OrgChartUnit & OrgChartAssignment."""
    mapping = dict(source.mapping_json or {})
    unit_records, assignment_records = _extract_mapped_records_from_source(db, user.organization_id, source)
    val_report = validate_org_chart_structure(
        unit_records,
        assignment_records,
        expected_root_unit_id=mapping.get("root_unit_id"),
        allow_multi_assignment=bool(mapping.get("allow_multi_assignment", True)),
    )
    source.last_validation_json = val_report

    if not val_report["can_sync"] or (strict and not val_report["is_fully_clean"]):
        db.commit()
        return {
            "synced": False,
            "validation": val_report,
            "summary": {"added_units": 0, "updated_units": 0, "deactivated_units": 0, "synced_assignments": 0, "preserved_manual": 0},
        }

    # Deduplicate units preserving first clean record per external_unit_id
    clean_units: dict[str, dict[str, Any]] = {}
    for ur in unit_records:
        uid = ur["external_unit_id"]
        if uid and ur["unit_name"] and uid not in clean_units:
            clean_units[uid] = ur

    # Compute topological depth to fill missing numeric level_order cleanly
    depth_cache: dict[str, int] = {}

    def _depth(u_id: str, seen: set[str]) -> int:
        if u_id in depth_cache:
            return depth_cache[u_id]
        if u_id in seen or u_id not in clean_units:
            return 0
        pid = clean_units[u_id].get("parent_external_id")
        if not pid or pid not in clean_units:
            depth_cache[u_id] = 0
            return 0
        d = 1 + _depth(pid, seen | {u_id})
        depth_cache[u_id] = d
        return d

    for uid in clean_units:
        _depth(uid, set())

    existing_units = {
        u.external_unit_id: u
        for u in db.query(OrgChartUnit).filter(OrgChartUnit.organization_id == user.organization_id).all()
    }
    added_u = 0
    updated_u = 0
    deactivated_u = 0
    preserved_manual = 0

    for uid, ur in clean_units.items():
        pid = ur.get("parent_external_id")
        eff_pid = pid if (pid and pid in clean_units and pid != uid) else None
        lvl_ord = depth_cache.get(uid, int(ur.get("level_order") or 0))
        if uid in existing_units:
            eu = existing_units[uid]
            is_manual_unit = bool((eu.metadata_json or {}).get("manual_edited") or (eu.metadata_json or {}).get("manual_created"))
            if is_manual_unit and conflict_policy == "preserve_manual":
                preserved_manual += 1
                continue
            eu.source_id = source.id
            eu.parent_external_id = eff_pid
            eu.unit_name = ur["unit_name"]
            eu.unit_level = ur["unit_level"]
            eu.level_order = lvl_ord
            eu.dataset_match_values_json = ur["dataset_match_values"]
            meta = {**(eu.metadata_json or {}), **(ur.get("metadata") or {})}
            if conflict_policy == "overwrite_from_source":
                meta.pop("manual_edited", None)
            eu.metadata_json = meta
            eu.is_active = True
            updated_u += 1
        else:
            eu = OrgChartUnit(
                organization_id=user.organization_id,
                source_id=source.id,
                external_unit_id=uid,
                parent_external_id=eff_pid,
                unit_name=ur["unit_name"],
                unit_level=ur["unit_level"],
                level_order=lvl_ord,
                dataset_match_values_json=ur["dataset_match_values"],
                metadata_json=ur.get("metadata") or {},
                is_active=True,
            )
            db.add(eu)
            existing_units[uid] = eu
            added_u += 1

    db.flush()
    # Wire parent_unit_id FK safely & deactivate units from this source no longer present
    for uid, eu in existing_units.items():
        if uid in clean_units:
            epid = eu.parent_external_id
            eu.parent_unit_id = existing_units[epid].id if (epid and epid in existing_units) else None
        elif eu.source_id == source.id and eu.is_active:
            is_manual_created = bool((eu.metadata_json or {}).get("manual_created"))
            if is_manual_created and conflict_policy == "preserve_manual":
                preserved_manual += 1
            else:
                eu.is_active = False
                deactivated_u += 1

    # Resolve org users by username/full_name for automatic user linking while preserving manual links
    org_users = db.query(User).filter(User.organization_id == user.organization_id).all()
    user_by_uname = {u.username.strip().lower(): u for u in org_users if u.username}
    user_by_email = {u.email.strip().lower(): u for u in org_users if u.email}

    synced_a = 0
    if assignment_records:
        # Preserve existing manual user_id links keyed by (unit_id, external_person_id / username / person_name)
        existing_asgs = (
            db.query(OrgChartAssignment)
            .filter(OrgChartAssignment.organization_id == user.organization_id)
            .all()
        )
        prev_by_key: dict[tuple[str, str], OrgChartAssignment] = {}
        for ea in existing_asgs:
            for k in (ea.external_person_id, ea.username, ea.person_name):
                if k:
                    prev_by_key[(ea.unit_id, _norm_lower(k))] = ea

        seen_asg_ids: set[str] = set()
        for ar in assignment_records:
            eu = existing_units.get(ar["external_unit_id"])
            if not eu or not eu.is_active:
                continue
            matched_user_id: Optional[str] = None
            un = _norm_lower(ar.get("username"))
            if un and un in user_by_uname:
                matched_user_id = user_by_uname[un].id
            elif un and un in user_by_email:
                matched_user_id = user_by_email[un].id

            prev_row = None
            for cand in (ar.get("external_person_id"), ar.get("username"), ar.get("person_name")):
                if cand and (eu.id, _norm_lower(cand)) in prev_by_key:
                    prev_row = prev_by_key[(eu.id, _norm_lower(cand))]
                    break

            if prev_row is not None:
                is_manual_a = bool((prev_row.metadata_json or {}).get("manual_edited") or (prev_row.metadata_json or {}).get("manual_created"))
                if is_manual_a and conflict_policy == "preserve_manual":
                    preserved_manual += 1
                    seen_asg_ids.add(prev_row.id)
                    continue
                prev_row.person_name = ar["person_name"]
                prev_row.username = ar.get("username")
                prev_row.external_person_id = ar.get("external_person_id")
                prev_row.position_title = ar.get("position_title") or ""
                prev_row.position_role = ar.get("position_role") or "staff"
                if not (prev_row.metadata_json or {}).get("manual_scope_override"):
                    prev_row.scope_mode = ar.get("scope_mode") or "self_only"
                if matched_user_id and not prev_row.user_id:
                    prev_row.user_id = matched_user_id
                prev_row.dataset_match_values_json = ar.get("dataset_match_values") or []
                prev_row.is_active = True
                seen_asg_ids.add(prev_row.id)
            else:
                new_a = OrgChartAssignment(
                    organization_id=user.organization_id,
                    unit_id=eu.id,
                    user_id=matched_user_id,
                    external_person_id=ar.get("external_person_id"),
                    person_name=ar["person_name"],
                    username=ar.get("username"),
                    position_title=ar.get("position_title") or "",
                    position_role=ar.get("position_role") or "staff",
                    scope_mode=ar.get("scope_mode") or "self_only",
                    dataset_match_values_json=ar.get("dataset_match_values") or [],
                    is_primary=True,
                    is_active=True,
                )
                db.add(new_a)
                db.flush()
                seen_asg_ids.add(new_a.id)
            synced_a += 1

        # Deactivate stale query-imported assignments no longer present (keep manual overrides untouched)
        for ea in existing_asgs:
            if ea.id not in seen_asg_ids and (
                conflict_policy == "overwrite_from_source" or not (ea.metadata_json or {}).get("manual_created")
            ):
                if ea.unit_id in {u.id for u in existing_units.values() if u.source_id == source.id}:
                    ea.is_active = False

    now = datetime.now(timezone.utc)
    summary = {
        "added_units": added_u,
        "updated_units": updated_u,
        "deactivated_units": deactivated_u,
        "synced_assignments": synced_a,
        "preserved_manual": preserved_manual,
        "conflict_policy": conflict_policy,
        "synced_at": now.isoformat(),
    }
    source.last_synced_at = now
    source.last_sync_summary_json = summary

    # Sync enforce_org_chart_rls on OrgSecuritySetting if source has enforce_mandatory_scope enabled
    if source.enforce_mandatory_scope:
        sec_row = db.query(OrgSecuritySetting).filter(OrgSecuritySetting.organization_id == user.organization_id).first()
        if sec_row is None:
            sec_row = OrgSecuritySetting(
                organization_id=user.organization_id,
                enforce_org_chart_rls=True,
                updated_by=user.id,
            )
            db.add(sec_row)
        else:
            sec_row.enforce_org_chart_rls = True

    db.commit()
    return {
        "synced": True,
        "validation": val_report,
        "summary": summary,
    }


def build_org_tree_payload(db: Session, organization_id: str) -> dict[str, Any]:
    units = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.organization_id == organization_id, OrgChartUnit.is_active == True)
        .order_by(OrgChartUnit.level_order.asc(), OrgChartUnit.unit_name.asc())
        .all()
    )
    asgs = (
        db.query(OrgChartAssignment)
        .filter(OrgChartAssignment.organization_id == organization_id, OrgChartAssignment.is_active == True)
        .order_by(OrgChartAssignment.person_name.asc())
        .all()
    )
    asgs_by_unit: dict[str, list[dict[str, Any]]] = {}
    for a in asgs:
        asgs_by_unit.setdefault(a.unit_id, []).append(
            {
                "id": a.id,
                "unit_id": a.unit_id,
                "user_id": a.user_id,
                "external_person_id": a.external_person_id,
                "person_name": a.person_name,
                "username": a.username,
                "position_title": a.position_title,
                "position_role": a.position_role,
                "scope_mode": a.scope_mode,
                "dataset_match_values": a.dataset_match_values_json or [],
                "is_primary": a.is_primary,
                "is_manual": bool((a.metadata_json or {}).get("manual_created")),
            }
        )

    unit_map = {u.id: u for u in units}
    children_map: dict[Optional[str], list[OrgChartUnit]] = {}
    for u in units:
        pid = u.parent_unit_id if (u.parent_unit_id and u.parent_unit_id in unit_map and u.parent_unit_id != u.id) else None
        children_map.setdefault(pid, []).append(u)

    def _unit_sort_key(u: OrgChartUnit) -> tuple[int, int, str]:
        so = (u.metadata_json or {}).get("sort_order")
        try:
            so_num = int(so) if so is not None else 999999
        except Exception:
            so_num = 999999
        return (so_num, int(u.level_order or 0), u.unit_name or "")

    def _serialize_node(u: OrgChartUnit, visited: set[str]) -> dict[str, Any]:
        node_children: list[dict[str, Any]] = []
        if u.id not in visited:
            next_vis = visited | {u.id}
            for ch in sorted(children_map.get(u.id, []), key=_unit_sort_key):
                node_children.append(_serialize_node(ch, next_vis))
        return {
            "id": u.id,
            "external_unit_id": u.external_unit_id,
            "parent_external_id": u.parent_external_id,
            "parent_unit_id": u.parent_unit_id,
            "unit_name": u.unit_name,
            "unit_level": u.unit_level,
            "level_order": u.level_order,
            "sort_order": (u.metadata_json or {}).get("sort_order"),
            "dataset_match_values": u.dataset_match_values_json or [],
            "assignments": asgs_by_unit.get(u.id, []),
            "children": node_children,
        }

    roots = [_serialize_node(u, set()) for u in sorted(children_map.get(None, []), key=_unit_sort_key)]
    active_sources = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.organization_id == organization_id, OrgChartSource.is_active == True)
        .all()
    )
    exp_root = next((s.mapping_json.get("root_unit_id") for s in active_sources if (s.mapping_json or {}).get("root_unit_id")), None)
    allow_multi = all(bool((s.mapping_json or {}).get("allow_multi_assignment", True)) for s in active_sources) if active_sources else True
    live_validation = validate_org_chart_structure(
        [
            {
                "external_unit_id": u.external_unit_id,
                "parent_external_id": u.parent_external_id,
                "unit_name": u.unit_name,
                "unit_level": u.unit_level,
            }
            for u in units
        ],
        [
            {
                "external_unit_id": unit_map[a.unit_id].external_unit_id if a.unit_id in unit_map else "",
                "external_person_id": a.external_person_id,
                "person_name": a.person_name,
                "username": a.username,
                "user_id": a.user_id,
                "is_primary": a.is_primary,
            }
            for a in asgs
        ],
        expected_root_unit_id=exp_root,
        allow_multi_assignment=allow_multi,
    )
    return {
        "tree": roots,
        "units": [
            {
                "id": u.id,
                "external_unit_id": u.external_unit_id,
                "parent_external_id": u.parent_external_id,
                "parent_unit_id": u.parent_unit_id,
                "unit_name": u.unit_name,
                "unit_level": u.unit_level,
                "level_order": u.level_order,
                "dataset_match_values": u.dataset_match_values_json or [],
                "assignments_count": len(asgs_by_unit.get(u.id, [])),
            }
            for u in units
        ],
        "assignments": [item for lst in asgs_by_unit.values() for item in lst],
        "validation": live_validation,
    }


@dataclass
class UserOrgScope:
    enforced: bool = False
    unrestricted: bool = False
    deny_all: bool = False
    has_subtree_scope: bool = False
    has_self_only_scope: bool = False
    assigned_root_level_orders: set[int] = field(default_factory=set)
    allowed_units_by_level_order: dict[int, set[str]] = field(default_factory=dict)
    allowed_units_by_level_name: dict[str, set[str]] = field(default_factory=dict)
    allowed_all_subtree_unit_values: set[str] = field(default_factory=set)
    allowed_assignee_values: set[str] = field(default_factory=set)
    allowed_unit_ids: set[str] = field(default_factory=set)
    unit_names_display: list[str] = field(default_factory=list)
    scope_hash: str = "no_org_scope"


def resolve_user_org_scope(db: Session, user: Optional[User]) -> UserOrgScope:
    """Computes exact recursive organizational subtree & person values permitted for `user`."""
    if user is None:
        return UserOrgScope(enforced=False, unrestricted=True, scope_hash="anon")

    eff_perm = permission_resolver.get_effective_permissions_summary(db, user)
    is_super = bool(eff_perm.get("is_super_admin"))

    # Check if organization has active org chart or mandatory enforcement
    policy = get_effective_session_policy(db, user.organization_id)
    active_sources = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.organization_id == user.organization_id, OrgChartSource.is_active == True)
        .all()
    )
    active_units = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.organization_id == user.organization_id, OrgChartUnit.is_active == True)
        .all()
    )
    enforce_flag = bool(
        policy.enforce_org_chart_rls
        or any(s.enforce_mandatory_scope for s in active_sources)
        or len(active_units) > 0
    )

    if is_super:
        # Super admin sees full organization unless explicitly restricted (default unrestricted)
        return UserOrgScope(enforced=False, unrestricted=True, scope_hash="super_admin")

    if not enforce_flag or not active_units:
        return UserOrgScope(enforced=False, unrestricted=True, scope_hash="org_chart_inactive")

    # Find all active assignments for this user (by user_id OR case-insensitive username match)
    uname_low = (user.username or "").strip().lower()
    user_asgs = (
        db.query(OrgChartAssignment)
        .filter(
            OrgChartAssignment.organization_id == user.organization_id,
            OrgChartAssignment.is_active == True,
            (OrgChartAssignment.user_id == user.id)
            | (OrgChartAssignment.username == user.username),
        )
        .all()
    )
    if not user_asgs and uname_low:
        all_org_asgs = (
            db.query(OrgChartAssignment)
            .filter(OrgChartAssignment.organization_id == user.organization_id, OrgChartAssignment.is_active == True)
            .all()
        )
        user_asgs = [a for a in all_org_asgs if _norm_lower(a.username) == uname_low]

    if not user_asgs:
        # Fail-closed: active org chart is enforced and this non-admin user has no organizational position!
        return UserOrgScope(
            enforced=True,
            unrestricted=False,
            deny_all=True,
            scope_hash=f"deny_unassigned_{user.id}",
        )

    unit_by_id = {u.id: u for u in active_units}
    children_by_parent: dict[str, list[str]] = {}
    for u in active_units:
        if u.parent_unit_id and u.parent_unit_id in unit_by_id and u.parent_unit_id != u.id:
            children_by_parent.setdefault(u.parent_unit_id, []).append(u.id)

    all_active_asgs = (
        db.query(OrgChartAssignment)
        .filter(OrgChartAssignment.organization_id == user.organization_id, OrgChartAssignment.is_active == True)
        .all()
    )
    asgs_by_unit: dict[str, list[OrgChartAssignment]] = {}
    for a in all_active_asgs:
        asgs_by_unit.setdefault(a.unit_id, []).append(a)

    scope = UserOrgScope(enforced=True, unrestricted=False)
    # Include user's own full_name/username in allowed assignees
    own_full = _clean_str(user.profile.full_name) if getattr(user, "profile", None) else ""
    if own_full:
        scope.allowed_assignee_values.add(own_full)
    if user.username:
        scope.allowed_assignee_values.add(_clean_str(user.username))

    for asg in user_asgs:
        for mv in (asg.dataset_match_values_json or []):
            cmv = _clean_str(mv)
            if cmv:
                scope.allowed_assignee_values.add(cmv)
        if asg.person_name:
            scope.allowed_assignee_values.add(_clean_str(asg.person_name))
        if asg.username:
            scope.allowed_assignee_values.add(_clean_str(asg.username))
        if asg.external_person_id:
            scope.allowed_assignee_values.add(_clean_str(asg.external_person_id))
        if asg.user_id:
            scope.allowed_assignee_values.add(_clean_str(asg.user_id))

        if asg.scope_mode == "subtree" and asg.unit_id in unit_by_id:
            scope.has_subtree_scope = True
            root_u = unit_by_id[asg.unit_id]
            scope.assigned_root_level_orders.add(int(root_u.level_order or 0))
            # Safe BFS traversal with visited guard against cycles
            queue = [root_u.id]
            visited: set[str] = set()
            while queue:
                curr_id = queue.pop(0)
                if curr_id in visited or curr_id not in unit_by_id:
                    continue
                visited.add(curr_id)
                cu = unit_by_id[curr_id]
                scope.allowed_unit_ids.add(cu.id)
                if cu.unit_name not in scope.unit_names_display:
                    scope.unit_names_display.append(cu.unit_name)
                vals = {_clean_str(cu.unit_name)}
                if cu.external_unit_id:
                    vals.add(_clean_str(cu.external_unit_id))
                for mv in (cu.dataset_match_values_json or []):
                    cmv = _clean_str(mv)
                    if cmv:
                        vals.add(cmv)
                vals.discard("")
                lo = int(cu.level_order or 0)
                scope.allowed_units_by_level_order.setdefault(lo, set()).update(vals)
                lname = _norm_lower(cu.unit_level)
                if lname:
                    scope.allowed_units_by_level_name.setdefault(lname, set()).update(vals)
                scope.allowed_all_subtree_unit_values.update(vals)

                for ua in asgs_by_unit.get(cu.id, []):
                    if ua.person_name:
                        scope.allowed_assignee_values.add(_clean_str(ua.person_name))
                    if ua.username:
                        scope.allowed_assignee_values.add(_clean_str(ua.username))
                    if ua.external_person_id:
                        scope.allowed_assignee_values.add(_clean_str(ua.external_person_id))
                    if ua.user_id:
                        scope.allowed_assignee_values.add(_clean_str(ua.user_id))
                    for mv in (ua.dataset_match_values_json or []):
                        cmv = _clean_str(mv)
                        if cmv:
                            scope.allowed_assignee_values.add(cmv)

                for ch_id in children_by_parent.get(curr_id, []):
                    if ch_id not in visited:
                        queue.append(ch_id)
        else:
            scope.has_self_only_scope = True

    hash_src = json.dumps(
        {
            "enforced": scope.enforced,
            "deny": scope.deny_all,
            "sub": scope.has_subtree_scope,
            "self": scope.has_self_only_scope,
            "units": sorted(scope.allowed_unit_ids),
            "uvals": sorted(scope.allowed_all_subtree_unit_values),
            "avals": sorted(scope.allowed_assignee_values),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    scope.scope_hash = hashlib.sha256(hash_src.encode("utf-8")).hexdigest()[:16]
    return scope


def build_org_scope_sql_for_dataset(
    db: Session,
    user: Optional[User],
    dataset_id: Optional[str],
    cols_info: list[dict[str, Any]],
) -> tuple[list[str], list[Any], UserOrgScope]:
    """
    Produces unbypassable Pre-SQL WHERE clauses & bound params for `dataset_id` matching the user's org position.
    Respects dynamic mapping from OrgChartSource.mapping_json AND ProcessDatasetMapping for zero hardcode.
    """
    scope = resolve_user_org_scope(db, user)
    if not scope.enforced or scope.unrestricted:
        return [], [], scope
    if scope.deny_all:
        return ["1 = 0"], [], scope

    col_names = [str(c.get("column_name") or c.get("name") or "") for c in cols_info if (c.get("column_name") or c.get("name"))]
    col_set = set(col_names)
    col_low_map = {c.lower(): c for c in col_names}

    # Gather configured dataset column hints from OrgChartSource and ProcessDatasetMapping
    sources = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.organization_id == user.organization_id, OrgChartSource.is_active == True)
        .all()
    ) if user else []

    configured_unit_cols: list[str] = []
    configured_assignee_cols: list[str] = []
    level_to_ds_cols: dict[str, list[str]] = {}

    for src in sources:
        mj = src.mapping_json or {}
        for c in (mj.get("dataset_unit_cols") or []):
            if c in col_set and c not in configured_unit_cols:
                configured_unit_cols.append(c)
        for c in (mj.get("dataset_assignee_cols") or []):
            if c in col_set and c not in configured_assignee_cols:
                configured_assignee_cols.append(c)
        l2c = mj.get("level_to_dataset_cols") or {}
        if isinstance(l2c, dict):
            for lv, clist in l2c.items():
                if isinstance(clist, list):
                    for c in clist:
                        if c in col_set:
                            level_to_ds_cols.setdefault(_norm_lower(lv), []).append(c)

    proc_deputy_col: Optional[str] = None
    proc_office_col: Optional[str] = None
    proc_assignee_col: Optional[str] = None
    if dataset_id and user:
        pm = (
            db.query(ProcessDatasetMapping)
            .filter(
                ProcessDatasetMapping.organization_id == user.organization_id,
                ProcessDatasetMapping.dataset_id == dataset_id,
            )
            .first()
        )
        if pm and isinstance(pm.mapping_json, dict):
            mj = pm.mapping_json
            proc_deputy_col = mj.get("deputy_field") if mj.get("deputy_field") in col_set else None
            off_cand = mj.get("office_field") or mj.get("department_field")
            proc_office_col = off_cand if off_cand in col_set else None
            assg_cand = mj.get("assignee_field") or mj.get("actor")
            proc_assignee_col = assg_cand if assg_cand in col_set else None

    # Auto-resolve fallback column hints from actual dataset columns (non-hardcoded discovery)
    def _find_cols(candidates: tuple[str, ...]) -> list[str]:
        found: list[str] = []
        for cand in candidates:
            if cand in col_set and cand not in found:
                found.append(cand)
            elif cand.lower() in col_low_map and col_low_map[cand.lower()] not in found:
                found.append(col_low_map[cand.lower()])
        return found

    if not proc_deputy_col:
        cands = _find_cols(("deputy_name", "deputy", "deputy_id", "directorate", "معاونت", "معاونت محل خدمت", "کد معاونت"))
        proc_deputy_col = cands[0] if cands else None
    if not proc_office_col:
        cands = _find_cols(("office_name", "office", "office_id", "department", "department_id", "org_unit", "org_unit_id", "unit_name", "unit_id", "unit_code", "دفتر", "دفتر محل خدمت", "واحد سازمانی", "واحد", "کد واحد", "شناسه واحد"))
        proc_office_col = cands[0] if cands else None
    if not proc_assignee_col:
        cands = _find_cols(("assignee_name", "assignee", "actor_name", "actor", "employee_name", "person_name", "person_id", "external_person_id", "username", "owner", "staff_name", "نام فرد", "نام کارشناس", "کد پرسنلی", "شناسه کارشناس"))
        proc_assignee_col = cands[0] if cands else None

    all_assg_cols = list(dict.fromkeys([c for c in [*configured_assignee_cols, proc_assignee_col] if c and _is_safe_ident(c)]))

    # Check if this dataset even contains any org/person columns; if it's purely non-org lookup table without unit/assignee columns, do not break unrelated lookup tables unless strict
    all_possible_unit_cols = list(
        dict.fromkeys(
            [
                c
                for c in [
                    *configured_unit_cols,
                    *[cc for cl in level_to_ds_cols.values() for cc in cl],
                    proc_office_col,
                    proc_deputy_col,
                ]
                if c and _is_safe_ident(c)
            ]
        )
    )
    if not all_possible_unit_cols and not all_assg_cols:
        # Dataset has no organizational or assignee dimensions at all -> no row filter applies cleanly
        return [], [], scope

    or_clauses: list[str] = []
    params: list[Any] = []

    if scope.has_subtree_scope:
        # Build strict hierarchical matchers so a level-2 office manager ONLY matches their office/subunits, NOT sibling offices under the same deputy!
        min_root_order = min(scope.assigned_root_level_orders) if scope.assigned_root_level_orders else 99
        level_matched_any = False

        # 1) Explicit level_to_dataset_cols mapping if admin configured it
        for lvl_key, ds_cols in level_to_ds_cols.items():
            # Only apply columns at or below user's assigned level order
            allowed_vals_for_lvl: set[str] = set()
            if lvl_key.isdigit() and int(lvl_key) >= min_root_order:
                allowed_vals_for_lvl = scope.allowed_units_by_level_order.get(int(lvl_key), set())
            elif lvl_key in scope.allowed_units_by_level_name:
                allowed_vals_for_lvl = scope.allowed_units_by_level_name.get(lvl_key, set())
            if allowed_vals_for_lvl:
                ph = ", ".join(["?"] * len(allowed_vals_for_lvl))
                ordered_vals = sorted(allowed_vals_for_lvl)
                for dc in ds_cols:
                    or_clauses.append(f"{sql_norm_col(dc)} IN ({ph})")
                    params.extend(ordered_vals)
                    level_matched_any = True

        # 2) Configured generic dataset_unit_cols
        for uc in configured_unit_cols:
            if uc in [c for cl in level_to_ds_cols.values() for c in cl]:
                continue
            vals = sorted(scope.allowed_all_subtree_unit_values)
            if vals:
                ph = ", ".join(["?"] * len(vals))
                or_clauses.append(f"{sql_norm_col(uc)} IN ({ph})")
                params.extend(vals)
                level_matched_any = True

        # 3) Standard process hierarchy columns (deputy -> office/unit) respecting root level order
        if not level_matched_any:
            # If user is root/deputy level (order <= 1), check deputy_col for deputy-level values AND office_col for office-level values
            deputy_vals = scope.allowed_units_by_level_order.get(1, set()) | scope.allowed_units_by_level_name.get("deputy", set()) | scope.allowed_units_by_level_name.get("معاونت", set())
            if min_root_order <= 1 and proc_deputy_col and deputy_vals:
                dv = sorted(deputy_vals)
                ph = ", ".join(["?"] * len(dv))
                or_clauses.append(f"{sql_norm_col(proc_deputy_col)} IN ({ph})")
                params.extend(dv)

            # For office/unit column: check all unit values at order >= min(min_root_order, 2) (or all subtree values if user is office/unit level)
            office_vals: set[str] = set()
            for lo, vs in scope.allowed_units_by_level_order.items():
                if lo >= max(min_root_order, 2) or min_root_order >= 2:
                    office_vals.update(vs)
            if not office_vals:
                office_vals = set(scope.allowed_all_subtree_unit_values)
            if proc_office_col and office_vals:
                ov = sorted(office_vals)
                ph = ", ".join(["?"] * len(ov))
                or_clauses.append(f"{sql_norm_col(proc_office_col)} IN ({ph})")
                params.extend(ov)

        # 4) Also permit rows directly assigned to personnel within the user's allowed subtree (especially if unit column is empty or missing!)
        if all_assg_cols and scope.allowed_assignee_values:
            av = sorted(scope.allowed_assignee_values)
            ph = ", ".join(["?"] * len(av))
            for ac in all_assg_cols:
                if proc_office_col and ac != proc_office_col and min_root_order >= 2:
                    # Guard: when office_col is explicitly a DIFFERENT unauthorized unit, don't leak sibling unit's historic work unless office_col is empty or in allowed office_vals
                    ov = sorted(scope.allowed_all_subtree_unit_values)
                    if ov:
                        oph = ", ".join(["?"] * len(ov))
                        or_clauses.append(
                            f"({sql_norm_col(ac)} IN ({ph}) AND ({sql_norm_col(proc_office_col)} = '' OR {sql_norm_col(proc_office_col)} IN ({oph})))"
                        )
                        params.extend(av)
                        params.extend(ov)
                    else:
                        or_clauses.append(f"{sql_norm_col(ac)} IN ({ph})")
                        params.extend(av)
                else:
                    or_clauses.append(f"{sql_norm_col(ac)} IN ({ph})")
                    params.extend(av)

    elif scope.has_self_only_scope:
        # Staff / self-only scope: strictly match ONLY records belonging to the user themselves
        if all_assg_cols and scope.allowed_assignee_values:
            av = sorted(scope.allowed_assignee_values)
            ph = ", ".join(["?"] * len(av))
            for ac in all_assg_cols:
                or_clauses.append(f"{sql_norm_col(ac)} IN ({ph})")
                params.extend(av)
        else:
            # Dataset has unit columns but no assignee column to isolate self_only -> fail-closed
            return ["1 = 0"], [], scope

    if not or_clauses:
        return ["1 = 0"], [], scope

    return [f"({' OR '.join(or_clauses)})"], params, scope


def dataset_requires_org_rls(db: Session, organization_id: str, dataset: Any) -> bool:
    """Returns True if org-chart RLS is active for the org AND the dataset has org/person scope columns."""
    if not dataset or not organization_id:
        return False
    policy = get_effective_session_policy(db, organization_id)
    if not policy.enforce_org_chart_rls:
        return False
    has_active_source = (
        db.query(OrgChartSource)
        .filter(
            OrgChartSource.organization_id == organization_id,
            OrgChartSource.is_active == True,
            OrgChartSource.enforce_mandatory_scope == True,
        )
        .first()
        is not None
    )
    has_units = (
        db.query(OrgChartUnit)
        .filter(OrgChartUnit.organization_id == organization_id, OrgChartUnit.is_active == True)
        .first()
        is not None
    )
    if not has_active_source and not has_units:
        return False

    from app.models.data import DatasetField

    fields = db.query(DatasetField).filter(DatasetField.dataset_id == dataset.id).all()
    col_names = {str(f.field_name or "") for f in fields if f.field_name}
    col_low = {c.lower() for c in col_names}

    sources = (
        db.query(OrgChartSource)
        .filter(OrgChartSource.organization_id == organization_id, OrgChartSource.is_active == True)
        .all()
    )
    for src in sources:
        mj = src.mapping_json or {}
        for c in (mj.get("dataset_unit_cols") or []) + (mj.get("dataset_assignee_cols") or []):
            if c in col_names:
                return True
        l2c = mj.get("level_to_dataset_cols") or {}
        if isinstance(l2c, dict):
            for cl in l2c.values():
                if isinstance(cl, list) and any(c in col_names for c in cl):
                    return True

    pm = (
        db.query(ProcessDatasetMapping)
        .filter(
            ProcessDatasetMapping.organization_id == organization_id,
            ProcessDatasetMapping.dataset_id == dataset.id,
        )
        .first()
    )
    if pm and isinstance(pm.mapping_json, dict):
        mj = pm.mapping_json
        for k in ("deputy_field", "office_field", "department_field", "assignee_field", "actor"):
            if mj.get(k) in col_names:
                return True

    org_hints = {
        "deputy_name", "deputy", "deputy_id", "directorate", "معاونت", "معاونت محل خدمت", "کد معاونت",
        "office_name", "office", "office_id", "department", "department_id", "org_unit", "org_unit_id", "unit_name", "unit_id", "unit_code",
        "دفتر", "دفتر محل خدمت", "واحد سازمانی", "واحد", "کد واحد", "شناسه واحد",
        "assignee_name", "assignee", "actor_name", "actor",
        "employee_name", "person_name", "person_id", "external_person_id", "username", "owner", "staff_name",
        "نام فرد", "نام کارشناس", "کد پرسنلی", "شناسه کارشناس",
    }
    return any(h.lower() in col_low for h in org_hints)

