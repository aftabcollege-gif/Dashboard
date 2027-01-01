from typing import Any, Optional
from sqlalchemy.orm import Session
from app.core.permissions import permission_resolver
from app.models.identity import User
from app.models.dashboard import Widget, WidgetDrillRule

DEFAULT_HIERARCHIES: dict[str, list[str]] = {
    "time": ["year", "quarter", "month", "day"],
    "geography": ["country", "region", "province", "city"],
    "organization": ["organization", "division", "department", "unit"],
}


def normalize_analysis_unit(val: Any, *, preserve_canonical: bool = False) -> Optional[str]:
    """
    Normalizes analysis unit tokens across 3 canonical grains:
    - 'process_type' (Process Type / Name summary grain)
    - 'process_instance' (Canonical Case / Object grain — alias 'case')
    - 'process_step' (Step / Event / Row grain — alias 'row')
    """
    if not val:
        return None
    s = str(val).strip().lower()
    if s in ("process_type", "process", "type", "نوع فرایند", "فرایند"):
        return "process_type"
    if s in ("process_instance", "instance", "object", "request", "process_case", "پرونده", "درخواست", "اجرای مستقل"):
        return "process_instance" if preserve_canonical else "case"
    if s == "case":
        return "process_instance" if preserve_canonical else "case"
    if s in ("process_step", "step", "event", "record", "گام", "رویداد", "ردیف", "سطح گام"):
        return "process_step" if preserve_canonical else "row"
    if s == "row":
        return "process_step" if preserve_canonical else "row"
    return None


def _normalize_unit(val: Any) -> Optional[str]:
    return normalize_analysis_unit(val, preserve_canonical=False)


def resolve_drill_state(
    db: Session,
    user: Optional[User],
    widget: Widget,
    drill_rule: Optional[WidgetDrillRule],
    drill_stack: list[dict[str, Any]],
    requested_level: Optional[int] = None,
    widget_default_analysis_unit: Optional[str] = None,
    table_settings: Optional[dict[str, Any]] = None,
    public_mode: bool = False,
) -> dict[str, Any]:
    """
    Smart Drill-Down & Drill-Through Engine with strict Backend RBAC.
    - Enforces independent 'drill_down' and per-level RBAC when user is present.
    - Resolves active dimension field, per-level `analysis_unit`
      ('process_type' | 'case'/'process_instance' | 'row'/'process_step'),
      per-level `table_settings` override (`level_table_settings`),
      effective chart_type, cumulative synchronized drill filters, and breadcrumb trail.
    """
    level = requested_level if requested_level is not None else len(drill_stack)
    hierarchy = (drill_rule.hierarchy_json if drill_rule else []) or []
    level_rules = (drill_rule.level_rules_json if drill_rule else []) or []
    root_unit = _normalize_unit(getattr(drill_rule, "root_analysis_unit", None)) if drill_rule else None
    default_unit = _normalize_unit(widget_default_analysis_unit) or "row"
    base_ts = dict(table_settings or {})

    parent_chain = [("dashboard", widget.dashboard_id), ("dashboard_page", widget.page_id), ("widget", widget.id)]

    if level > 0 and not public_mode and user is not None:
        d_main = permission_resolver.resolve(
            db, user, "drill_down", widget.id, "drill_down", parent_chain=parent_chain
        )
        if not d_main.allowed:
            raise PermissionError("Drill-down permission denied for this widget")

        if level == 1:
            d_lvl = permission_resolver.resolve(db, user, "drill_down", widget.id, "drill_level_1", parent_chain)
            if not d_lvl.allowed:
                raise PermissionError("Drill level 1 permission denied")
        elif level == 2:
            d_lvl = permission_resolver.resolve(db, user, "drill_down", widget.id, "drill_level_2", parent_chain)
            if not d_lvl.allowed:
                raise PermissionError("Drill level 2 permission denied")
        elif level >= 3:
            d_lvl = permission_resolver.resolve(db, user, "drill_down", widget.id, "drill_level_3", parent_chain)
            if not d_lvl.allowed:
                raise PermissionError("Drill level 3 permission denied")

    effective_dimension: Optional[str] = None
    effective_chart_type: str = widget.chart_type
    effective_analysis_unit: str = (root_unit or default_unit) if level == 0 else default_unit
    effective_case_id_field: Optional[str] = None
    sync_filters: bool = True
    is_raw_level = False

    # Resolve level-specific table settings (from level_table_settings map or level_rule)
    level_ts_map = base_ts.get("level_table_settings") if isinstance(base_ts.get("level_table_settings"), dict) else {}
    effective_level_table_settings: dict[str, Any] = dict(base_ts)
    if str(level) in level_ts_map and isinstance(level_ts_map[str(level)], dict):
        effective_level_table_settings.update(level_ts_map[str(level)])

    if hierarchy and 0 <= level < len(hierarchy):
        step = hierarchy[level]
        if isinstance(step, dict):
            effective_dimension = step.get("field")
            step_unit = _normalize_unit(step.get("analysis_unit"))
            if step_unit:
                effective_analysis_unit = step_unit
            if step.get("chart_type"):
                effective_chart_type = str(step["chart_type"])
            if step.get("case_id_field"):
                effective_case_id_field = str(step["case_id_field"])
            if "sync_filters" in step:
                sync_filters = bool(step["sync_filters"])
            if isinstance(step.get("table_settings"), dict):
                effective_level_table_settings.update(step["table_settings"])
        else:
            effective_dimension = str(step)
    elif hierarchy and level >= len(hierarchy):
        if not public_mode and user is not None:
            d_raw = permission_resolver.resolve(db, user, "drill_down", widget.id, "view_raw_records", parent_chain)
            if not d_raw.allowed:
                raise PermissionError("Raw transaction record access denied")
        is_raw_level = True
        effective_chart_type = "table"

    for lr in level_rules:
        if isinstance(lr, dict) and int(lr.get("level", -1)) == level:
            if lr.get("chart_type"):
                effective_chart_type = str(lr["chart_type"])
            if lr.get("field"):
                effective_dimension = str(lr["field"])
            lr_unit = _normalize_unit(lr.get("analysis_unit"))
            if lr_unit:
                effective_analysis_unit = lr_unit
            if lr.get("case_id_field"):
                effective_case_id_field = str(lr["case_id_field"])
            if "sync_filters" in lr:
                sync_filters = bool(lr["sync_filters"])
            if isinstance(lr.get("table_settings"), dict):
                effective_level_table_settings.update(lr["table_settings"])

    # Honor explicit analysis_unit inside level_table_settings if specified for that level
    if str(level) in level_ts_map and isinstance(level_ts_map[str(level)], dict):
        lt_unit = _normalize_unit(level_ts_map[str(level)].get("analysis_unit"))
        if lt_unit:
            effective_analysis_unit = lt_unit

    # Convert drill_stack entries into cumulative synchronized context filters
    drill_filters: list[dict[str, Any]] = []
    breadcrumbs: list[dict[str, Any]] = [
        {
            "level": 0,
            "label": "همه",
            "field": None,
            "value": None,
            "analysis_unit": root_unit or default_unit,
            "canonical_analysis_unit": normalize_analysis_unit(root_unit or default_unit, preserve_canonical=True),
        }
    ]
    for idx, item in enumerate(drill_stack):
        f_name = item.get("field")
        f_val = item.get("value")
        item_unit = _normalize_unit(item.get("analysis_unit"))
        if f_name and f_val is not None:
            drill_filters.append(
                {
                    "field_name": f_name,
                    "operator": "eq",
                    "value": f_val,
                    "is_active": True,
                    "source": "drill",
                    "drill_level": idx + 1,
                }
            )
            breadcrumbs.append(
                {
                    "level": idx + 1,
                    "label": f"{f_name}: {f_val}",
                    "field": f_name,
                    "value": f_val,
                    "analysis_unit": item_unit,
                    "canonical_analysis_unit": normalize_analysis_unit(item_unit, preserve_canonical=True),
                }
            )

    can_drill = bool(level < len(hierarchy))
    if can_drill and not public_mode and user is not None:
        can_drill = permission_resolver.resolve(
            db, user, "drill_down", widget.id, "drill_down", parent_chain=parent_chain
        ).allowed

    return {
        "level": level,
        "hierarchy": hierarchy,
        "effective_dimension": effective_dimension,
        "effective_chart_type": effective_chart_type,
        "effective_analysis_unit": effective_analysis_unit,
        "canonical_analysis_unit": normalize_analysis_unit(effective_analysis_unit, preserve_canonical=True) or "process_step",
        "effective_case_id_field": effective_case_id_field,
        "effective_table_settings": effective_level_table_settings,
        "sync_filters": sync_filters,
        "is_raw_level": is_raw_level,
        "drill_filters": drill_filters,
        "breadcrumbs": breadcrumbs,
        "can_drill_down": can_drill,
        "drill_through_page_id": drill_rule.drill_through_page_id if drill_rule else None,
        "root_analysis_unit": root_unit or default_unit,
    }
