import re
from datetime import date, timedelta
from typing import Any, Optional
from app.core.rls_cls import DataSecurityContext, build_security_projection_and_where, is_safe_column_ident
from app.core.sql_guard import validate_filter_expression_ast
from app.engines.formula_engine import gregorian_to_jalali, jalali_to_gregorian, parse_jalali_or_gregorian_date
from app.engines.warehouse import warehouse

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _maybe_convert_jalali_bound(val: Any, calendar_hint: Optional[str] = None) -> Any:
    if not isinstance(val, str):
        return val
    txt = val.strip()
    if not txt:
        return val
    if calendar_hint == "jalali" or re.match(r"^(13|14|۱۳|۱۴)\d{2}[-/]", txt):
        parsed = parse_jalali_or_gregorian_date(txt)
        if parsed is not None:
            return parsed.isoformat()
    return val


def _compile_single_condition(
    f: dict[str, Any],
    available_columns: Optional[set[str]] = None,
) -> tuple[Optional[str], list[Any], Optional[dict[str, Any]]]:
    if f.get("is_active") is False or f.get("enabled") is False:
        return None, [], None

    field = str(f.get("field_name") or f.get("field") or "").strip()
    if not field or not is_safe_column_ident(field):
        return None, [], None
    if available_columns is not None and field not in available_columns:
        return None, [], None

    op = str(f.get("operator", "eq")).lower()
    val = f.get("value")
    if val is None and "default_value_json" in f and f["default_value_json"] is not None:
        dv = f["default_value_json"]
        val = dv.get("value") if isinstance(dv, dict) and "value" in dv else dv
    if val is None and "value_json" in f and f["value_json"] is not None:
        vj = f["value_json"]
        val = vj.get("value") if isinstance(vj, dict) and "value" in vj else vj

    col_sql = f'"{field}"'
    params: list[Any] = []

    if op in ("is_null", "is_empty"):
        return f"{col_sql} IS NULL", [], None
    if op in ("not_null", "not_empty"):
        return f"{col_sql} IS NOT NULL", [], None

    if val is None or val == "" or (isinstance(val, list) and len(val) == 0):
        return None, [], None

    if op in ("eq", "equals", "radio"):
        return f"{col_sql} = ?", [val], None
    if op in ("neq", "not_equals"):
        return f"{col_sql} != ?", [val], None
    if op in ("in", "include", "multi_select", "checkbox"):
        vals = val if isinstance(val, list) else [val]
        placeholders = ", ".join(["?"] * len(vals))
        return f"{col_sql} IN ({placeholders})", list(vals), None
    if op in ("not_in", "exclude"):
        vals = val if isinstance(val, list) else [val]
        placeholders = ", ".join(["?"] * len(vals))
        return f"{col_sql} NOT IN ({placeholders})", list(vals), None
    if op in ("gt", "greater_than"):
        return f"{col_sql} > ?", [val], None
    if op in ("gte", "greater_than_or_equal"):
        return f"{col_sql} >= ?", [val], None
    if op in ("lt", "less_than"):
        return f"{col_sql} < ?", [val], None
    if op in ("lte", "less_than_or_equal"):
        return f"{col_sql} <= ?", [val], None
    if op in ("between", "numeric_range", "date_range"):
        cal_hint = str(f.get("calendar") or "").lower() or None
        if isinstance(val, dict):
            low, high = val.get("min") or val.get("start"), val.get("max") or val.get("end")
        elif isinstance(val, (list, tuple)) and len(val) >= 2:
            low, high = val[0], val[1]
        else:
            return None, [], None
        parts: list[str] = []
        if low is not None and low != "":
            parts.append(f"{col_sql} >= ?")
            params.append(_maybe_convert_jalali_bound(low, cal_hint))
        if high is not None and high != "":
            parts.append(f"{col_sql} <= ?")
            params.append(_maybe_convert_jalali_bound(high, cal_hint))
        if not parts:
            return None, [], None
        return f"({' AND '.join(parts)})" if len(parts) > 1 else parts[0], params, None
    if op == "relative_date":
        today = date.today()
        mode = str(val).lower()
        start_d: Optional[date] = None
        if mode == "last_7_days":
            start_d = today - timedelta(days=7)
        elif mode == "last_30_days":
            start_d = today - timedelta(days=30)
        elif mode == "last_90_days":
            start_d = today - timedelta(days=90)
        elif mode == "last_365_days":
            start_d = today - timedelta(days=365)
        elif mode == "ytd":
            start_d = date(today.year, 1, 1)
        elif mode == "mtd":
            start_d = date(today.year, today.month, 1)
        elif mode == "jalali_ytd":
            jy, _, _ = gregorian_to_jalali(today.year, today.month, today.day)
            gy, gm, gd = jalali_to_gregorian(jy, 1, 1)
            start_d = date(gy, gm, gd)
        elif mode == "jalali_mtd":
            jy, jm, _ = gregorian_to_jalali(today.year, today.month, today.day)
            gy, gm, gd = jalali_to_gregorian(jy, jm, 1)
            start_d = date(gy, gm, gd)
        if start_d is not None:
            return f"CAST({col_sql} AS DATE) >= ?", [start_d.isoformat()], None
        return None, [], None
    if op in ("contains", "text_search"):
        return f"LOWER(CAST({col_sql} AS VARCHAR)) LIKE ?", [f"%{str(val).lower()}%"], None
    if op == "not_contains":
        return f"LOWER(CAST({col_sql} AS VARCHAR)) NOT LIKE ?", [f"%{str(val).lower()}%"], None
    if op == "starts_with":
        return f"LOWER(CAST({col_sql} AS VARCHAR)) LIKE ?", [f"{str(val).lower()}%"], None
    if op == "ends_with":
        return f"LOWER(CAST({col_sql} AS VARCHAR)) LIKE ?", [f"%{str(val).lower()}"], None
    if op in ("top_n", "bottom_n", "ranking"):
        n_val = int(val.get("n", 10) if isinstance(val, dict) else val)
        direction = "ASC" if op == "bottom_n" else "DESC"
        order_metric = val.get("by") if isinstance(val, dict) else None
        top_n = {
            "limit": max(1, min(n_val, 500)),
            "direction": direction,
            "field": order_metric or field,
        }
        return None, [], top_n
    if op == "custom_expression":
        expr = validate_filter_expression_ast(str(val), allowed_columns=available_columns)
        return f"({expr})", [], None

    return None, [], None


def _compile_filter_node(
    node: dict[str, Any],
    available_columns: Optional[set[str]] = None,
    *,
    depth: int = 0,
) -> tuple[Optional[str], list[Any], Optional[dict[str, Any]]]:
    if not isinstance(node, dict) or depth > 12:
        return None, [], None
    if node.get("is_active") is False or node.get("enabled") is False:
        return None, [], None

    is_group = node.get("kind") == "group" or isinstance(node.get("children"), list) or isinstance(node.get("conditions"), list)
    if not is_group:
        return _compile_single_condition(node, available_columns=available_columns)

    logic = "OR" if str(node.get("logic") or "AND").strip().upper() == "OR" else "AND"
    children = node.get("children") if isinstance(node.get("children"), list) else (node.get("conditions") or [])
    sub_clauses: list[str] = []
    sub_params: list[Any] = []
    top_n_spec: Optional[dict[str, Any]] = None

    for ch in children:
        if not isinstance(ch, dict):
            continue
        cl, cp, tn = _compile_filter_node(ch, available_columns=available_columns, depth=depth + 1)
        if cl:
            sub_clauses.append(cl)
            sub_params.extend(cp)
        if tn:
            top_n_spec = tn

    if not sub_clauses:
        return None, [], top_n_spec
    if len(sub_clauses) == 1:
        return sub_clauses[0], sub_params, top_n_spec
    return f"({f' {logic} '.join(sub_clauses)})", sub_params, top_n_spec


def compile_filters_to_sql(
    filters: list[dict[str, Any]],
    available_columns: Optional[set[str]] = None,
    composite_filter: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Composite AST & Flat Filtering Engine Compiler (Part 6).
    Compiles Global, Dashboard, Widget, Cross, and Multi-Widget AST Composite filters (AND/OR + nested groups)
    into parameterized DuckDB SQL. Mandatory org/RLS filters remain strictly enforced OUTSIDE this compiler.
    """
    where_clauses: list[str] = []
    params: list[Any] = []
    top_n_spec: Optional[dict[str, Any]] = None

    for f in (filters or []):
        cl, cp, tn = _compile_filter_node(f, available_columns=available_columns)
        if cl:
            where_clauses.append(cl)
            params.extend(cp)
        if tn:
            top_n_spec = tn

    if composite_filter and isinstance(composite_filter, dict):
        cl, cp, tn = _compile_filter_node(composite_filter, available_columns=available_columns)
        if cl:
            where_clauses.append(cl)
            params.extend(cp)
        if tn:
            top_n_spec = tn

    return {"where_clauses": where_clauses, "params": params, "top_n": top_n_spec}


def _extract_condition_values_from_filters(active_filters: list[dict[str, Any]], field_name: str, filter_id: Optional[str] = None) -> list[Any]:
    out: list[Any] = []
    for f in (active_filters or []):
        if not isinstance(f, dict) or f.get("is_active") is False or f.get("enabled") is False:
            continue
        if isinstance(f.get("children"), list):
            out.extend(_extract_condition_values_from_filters(f["children"], field_name, filter_id=filter_id))
            continue
        fid_match = bool(filter_id and f.get("filter_id") == filter_id)
        fname_match = bool(field_name and str(f.get("field_name") or f.get("field") or "") == field_name)
        if fid_match or fname_match:
            val = f.get("value")
            if isinstance(val, list):
                out.extend(val)
            elif val is not None and val != "":
                out.append(val)
    return out


def evaluate_visibility_rules(
    visibility_rules: Optional[dict[str, Any]],
    active_filters: list[dict[str, Any]],
    *,
    drill_depth: int = 0,
    user_role: Optional[str] = None,
    user_roles: Optional[list[str]] = None,
    analysis_unit: str = "row",
    drill_states: Optional[dict[str, list[dict[str, Any]]]] = None,
    cross_filters: Optional[list[dict[str, Any]]] = None,
    widget_id: Optional[str] = None,
    user_org_units: Optional[list[str]] = None,
    selected_processes: Optional[dict[str, str]] = None,
) -> bool:
    """Server-side mirror of Frontend conditional widget visibility engine used in Exports."""
    if not visibility_rules or not isinstance(visibility_rules, dict):
        return True
    if visibility_rules.get("enabled") is False:
        return True
    children = (
        visibility_rules.get("rules")
        or visibility_rules.get("conditions")
        or visibility_rules.get("children")
        or []
    )
    if not children:
        return True

    role_set = {str(r).strip().lower() for r in (user_roles or []) if r}
    if user_role:
        role_set.add(str(user_role).strip().lower())

    def _norm_unit_tok(u: Any) -> str:
        s = str(u or "row").strip().lower()
        if s in ("case", "process_instance", "object", "request"):
            return "process_instance"
        if s in ("row", "process_step", "step", "event", "record"):
            return "process_step"
        return s

    def _match_str_values(cur_str: list[str], op: str, target: Any) -> bool:
        if op in ("is_empty", "is_null", "empty"):
            return len(cur_str) == 0
        if op in ("not_empty", "is_not_empty", "not_null"):
            return len(cur_str) > 0
        if op == "eq":
            return str(target).strip() in cur_str
        if op == "neq":
            return len(cur_str) == 0 or str(target).strip() not in cur_str
        if op == "in":
            t_list = {str(x).strip() for x in (target if isinstance(target, list) else [target])}
            return any(c in t_list for c in cur_str)
        if op == "not_in":
            t_list = {str(x).strip() for x in (target if isinstance(target, list) else [target])}
            return all(c not in t_list for c in cur_str)
        if op == "contains":
            t = str(target).strip().lower()
            return any(t in c.lower() for c in cur_str)
        if op == "not_contains":
            t = str(target).strip().lower()
            return all(t not in c.lower() for c in cur_str)
        if op in ("gt", "gte", "lt", "lte"):
            try:
                t_num = float(target)
                nums = [float(c) for c in cur_str]
                if not nums:
                    return False
                if op == "gt":
                    return any(n > t_num for n in nums)
                if op == "gte":
                    return any(n >= t_num for n in nums)
                if op == "lt":
                    return any(n < t_num for n in nums)
                return any(n <= t_num for n in nums)
            except Exception:
                return False
        return True

    def _eval_node(node: dict[str, Any]) -> bool:
        if not isinstance(node, dict) or node.get("enabled") is False:
            return True
        sub = node.get("rules") or node.get("children") or node.get("conditions")
        if isinstance(sub, list):
            logic = str(node.get("logic") or "AND").upper()
            active_subs = [c for c in sub if isinstance(c, dict) and c.get("enabled") is not False]
            if not active_subs:
                return True
            if logic == "OR":
                return any(_eval_node(c) for c in active_subs)
            return all(_eval_node(c) for c in active_subs)

        rule_type = str(node.get("type") or "filter").lower()
        op = str(node.get("operator") or "eq").lower()
        target = node.get("value")

        if rule_type == "drill_level":
            target_wid = node.get("source_widget_id") or node.get("widget_id") or widget_id
            if drill_states is not None and target_wid and target_wid in drill_states:
                eff_depth = len(drill_states.get(target_wid) or [])
            else:
                eff_depth = drill_depth
            try:
                lvl = int(target or 0)
            except Exception:
                return True
            if op == "in" and isinstance(target, list):
                return eff_depth in [int(x) for x in target]
            if op == "eq":
                return eff_depth == lvl
            if op == "neq":
                return eff_depth != lvl
            if op == "gt":
                return eff_depth > lvl
            if op == "gte":
                return eff_depth >= lvl
            if op == "lt":
                return eff_depth < lvl
            if op == "lte":
                return eff_depth <= lvl
            return True

        if rule_type == "role":
            t_roles = {str(x).strip().lower() for x in (target if isinstance(target, list) else [target]) if x is not None and str(x).strip()}
            if not t_roles:
                return True
            if op in ("eq", "in"):
                return bool(role_set & t_roles)
            if op in ("neq", "not_in"):
                return not bool(role_set & t_roles)
            return True

        if rule_type == "analysis_unit":
            cur_u = _norm_unit_tok(analysis_unit)
            if op == "in" and isinstance(target, list):
                return cur_u in [_norm_unit_tok(x) for x in target]
            t_u = _norm_unit_tok(target)
            if op == "neq":
                return cur_u != t_u
            return cur_u == t_u

        if rule_type == "widget_selection":
            src_wid = str(node.get("source_widget_id") or node.get("widget_id") or "").strip()
            field_name = str(node.get("field_name") or node.get("field") or "").strip()
            pool = [
                f for f in (cross_filters or active_filters or [])
                if isinstance(f, dict)
                and f.get("is_active") is not False
                and (not src_wid or str(f.get("source_widget_id") or "") == src_wid)
                and (not field_name or str(f.get("field_name") or f.get("field") or "") == field_name)
            ]
            cur_vals: list[Any] = []
            for p in pool:
                v = p.get("value")
                if isinstance(v, list):
                    cur_vals.extend(v)
                elif v is not None and v != "":
                    cur_vals.append(v)
            cur_str = [str(v).strip() for v in cur_vals if v is not None and str(v).strip() != ""]
            return _match_str_values(cur_str, op, target)

        if rule_type == "org_unit":
            f_hint = str(node.get("field_name") or node.get("field") or "").strip()
            cand_fields = [f_hint] if f_hint else ["office_name", "office", "deputy_name", "deputy", "unit_name", "org_unit", "دفتر محل خدمت", "معاونت محل خدمت", "واحد سازمانی"]
            vals: list[str] = [str(u).strip() for u in (user_org_units or []) if str(u).strip()]
            for cf in cand_fields:
                for v in _extract_condition_values_from_filters(active_filters, cf):
                    if str(v).strip():
                        vals.append(str(v).strip())
            return _match_str_values(list(dict.fromkeys(vals)), op, target)

        if rule_type == "process_type":
            f_hint = str(node.get("field_name") or node.get("field") or "").strip()
            cand_fields = [f_hint] if f_hint else ["process_name", "process_type", "workflow_name", "نام فرایند", "نوع فرایند"]
            vals: list[str] = []
            if selected_processes:
                src_wid = str(node.get("source_widget_id") or "").strip()
                if src_wid and selected_processes.get(src_wid):
                    vals.append(str(selected_processes[src_wid]).strip())
                elif not src_wid:
                    vals.extend(str(v).strip() for v in selected_processes.values() if v)
            for cf in cand_fields:
                for v in _extract_condition_values_from_filters(active_filters, cf):
                    if str(v).strip():
                        vals.append(str(v).strip())
            return _match_str_values(list(dict.fromkeys(vals)), op, target)

        if rule_type == "execution_status":
            f_hint = str(node.get("field_name") or node.get("field") or "").strip()
            cand_fields = [f_hint] if f_hint else ["current_status", "status", "execution_status", "وضعیت", "وضعیت فعلی"]
            vals: list[str] = []
            for cf in cand_fields:
                for v in _extract_condition_values_from_filters(active_filters, cf):
                    if str(v).strip():
                        vals.append(str(v).strip())
            return _match_str_values(list(dict.fromkeys(vals)), op, target)

        field_name = str(node.get("field_name") or node.get("field") or "")
        filter_id = node.get("filter_id")
        cur_vals = _extract_condition_values_from_filters(active_filters, field_name, filter_id=filter_id)
        cur_str = [str(v).strip() for v in cur_vals if v is not None and str(v).strip() != ""]
        return _match_str_values(cur_str, op, target)

    return _eval_node(visibility_rules)


def get_cascading_filter_options(
    warehouse_table: str,
    field_name: str,
    parent_filters: list[dict[str, Any]],
    rls_clauses: list[str],
    rls_params: list[Any],
    search: Optional[str] = None,
    limit: int = 200,
    sec_ctx: Optional[DataSecurityContext] = None,
    composite_filter: Optional[dict[str, Any]] = None,
) -> list[Any]:
    if not IDENT_RE.match(warehouse_table) or not is_safe_column_ident(field_name):
        raise ValueError("Invalid table or field identifier")

    bounded_limit = max(1, min(int(limit), 1000))
    cols_meta = warehouse.describe_table(warehouse_table)
    eff_ctx = sec_ctx or DataSecurityContext(
        user_id="filter_opts",
        rls_where_clauses=list(rls_clauses or []),
        rls_params=list(rls_params or []),
        hidden_columns=set(),
        masked_columns={},
        context_hash="filter_opts",
    )

    if field_name in eff_ctx.hidden_columns:
        return []

    for pf in parent_filters or []:
        if pf.get("is_active") is False:
            continue
        pfield = str(pf.get("field_name") or pf.get("field") or "").strip()
        if pfield and pfield in eff_ctx.hidden_columns:
            raise PermissionError(f"Access denied to hidden column '{pfield}' in filter")

    sub_sql, sub_params, visible_cols = build_security_projection_and_where(
        warehouse_table, cols_meta, eff_ctx, source_schema="main"
    )
    avail = set(visible_cols)
    if field_name not in avail:
        raise ValueError("Field not found or restricted in dataset")

    compiled = compile_filters_to_sql(parent_filters, available_columns=avail, composite_filter=composite_filter)
    where_parts = list(compiled["where_clauses"])
    params = list(sub_params) + list(compiled["params"])

    if search:
        where_parts.append(f'LOWER(CAST("{field_name}" AS VARCHAR)) LIKE ?')
        params.append(f"%{search.lower()}%")

    where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    sql = (
        f'SELECT DISTINCT "{field_name}" AS val FROM ({sub_sql}) AS _fopt '
        f"{where_sql} ORDER BY 1 ASC LIMIT {bounded_limit}"
    )
    res = warehouse.execute_query(sql, params, limit=bounded_limit)
    return [r["val"] for r in res["rows"] if r["val"] is not None]
