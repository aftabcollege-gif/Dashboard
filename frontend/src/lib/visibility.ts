import type { DashboardWidget, WidgetVisibilityRules } from "@/types/bi";

export interface VisibilityEvalContext {
  activeFilters?: { field_name: string; operator?: string; value?: any; is_active?: boolean }[];
  crossFilters?: { field_name: string; operator?: string; value?: any; source_widget_id?: string }[];
  drillStates?: Record<string, { field: string; value: any }[]>;
  userRoles?: string[];
  widgetAnalysisUnits?: Record<string, string>;
}

export function evaluateWidgetVisibility(
  widget: DashboardWidget,
  ctx: VisibilityEvalContext
): { visible: boolean; hideMode: "collapse" | "placeholder"; placeholderText?: string } {
  const rules: WidgetVisibilityRules | undefined = widget.config?.visibility_rules;
  if (!rules || !rules.enabled) {
    return { visible: true, hideMode: "collapse" };
  }
  const conditions = Array.isArray(rules.conditions) ? rules.conditions : [];
  const hideMode: "collapse" | "placeholder" = rules.hide_mode === "placeholder" ? "placeholder" : "collapse";
  if (conditions.length === 0) {
    return { visible: true, hideMode, placeholderText: rules.placeholder_text };
  }

  const allFilters = [
    ...(ctx.activeFilters || []).filter((f) => f.is_active !== false),
    ...(ctx.crossFilters || []),
  ];
  const rolesSet = new Set((ctx.userRoles || []).map((r) => String(r).toLowerCase()));

  const checkOne = (cond: any): boolean => {
    const cType = String(cond?.type || "").toLowerCase();
    const op = String(cond?.operator || "eq").toLowerCase();
    const targetVal = cond?.value;

    if (cType === "drill_level") {
      const targetWid = cond?.widget_id || widget.id;
      const lvl = (ctx.drillStates?.[targetWid] || []).length;
      if (op === "in" && Array.isArray(targetVal)) return targetVal.map(Number).includes(lvl);
      const tNum = Number(targetVal ?? 0);
      if (op === "eq") return lvl === tNum;
      if (op === "neq") return lvl !== tNum;
      if (op === "gt") return lvl > tNum;
      if (op === "gte") return lvl >= tNum;
      if (op === "lt") return lvl < tNum;
      if (op === "lte") return lvl <= tNum;
      return true;
    }

    if (cType === "role") {
      if (op === "in" && Array.isArray(targetVal)) {
        return targetVal.some((r) => rolesSet.has(String(r).toLowerCase()));
      }
      const match = rolesSet.has(String(targetVal ?? "").toLowerCase());
      return op === "neq" ? !match : match;
    }

    if (cType === "analysis_unit") {
      const unit = String(
        ctx.widgetAnalysisUnits?.[widget.id] ||
          widget.drill_rule?.root_analysis_unit ||
          widget.query?.visual_spec?.analysis_unit ||
          "row"
      ).toLowerCase();
      if (op === "in" && Array.isArray(targetVal)) {
        return targetVal.map((x) => String(x).toLowerCase()).includes(unit);
      }
      const match = unit === String(targetVal ?? "").toLowerCase();
      return op === "neq" ? !match : match;
    }

    if (cType === "filter") {
      const fname = String(cond?.field || "").toLowerCase();
      const matched = allFilters.filter((f) => String(f.field_name || "").toLowerCase() === fname);
      const activeVals: any[] = [];
      for (const m of matched) {
        if (m.value !== undefined && m.value !== null && m.value !== "" && (!Array.isArray(m.value) || m.value.length > 0)) {
          if (Array.isArray(m.value)) activeVals.push(...m.value);
          else activeVals.push(m.value);
        }
      }
      if (op === "not_empty") return activeVals.length > 0;
      if (op === "empty") return activeVals.length === 0;
      if (op === "eq") return activeVals.some((v) => String(v) === String(targetVal));
      if (op === "neq") return activeVals.length > 0 && activeVals.every((v) => String(v) !== String(targetVal));
      if (op === "in" && Array.isArray(targetVal)) {
        const tset = new Set(targetVal.map((x) => String(x)));
        return activeVals.some((v) => tset.has(String(v)));
      }
    }

    return true;
  };

  const results = conditions.map(checkOne);
  const logic = String(rules.logic || "AND").toUpperCase();
  const visible = logic === "OR" ? results.some(Boolean) : results.every(Boolean);

  return {
    visible,
    hideMode,
    placeholderText: rules.placeholder_text,
  };
}
