import type {
  DashboardWidget,
  VisibilityConditionGroup,
  VisibilityConditionRule,
  WidgetVisibilityRules,
} from "@/types/bi";

export interface VisibilityEvalContext {
  activeFilters?: { filter_id?: string; field_name: string; operator?: string; value?: any; is_active?: boolean }[];
  crossFilters?: { field_name: string; operator?: string; value?: any; source_widget_id?: string; is_active?: boolean }[];
  drillStates?: Record<string, { field: string; value: any }[]>;
  userRoles?: string[];
  userOrgUnits?: string[];
  selectedProcesses?: Record<string, string>;
  widgetAnalysisUnits?: Record<string, string>;
}

function normUnitToken(u: any): string {
  const s = String(u || "row").trim().toLowerCase();
  if (["case", "process_instance", "object", "request"].includes(s)) return "process_instance";
  if (["row", "process_step", "step", "event", "record"].includes(s)) return "process_step";
  return s;
}

function extractValuesForField(
  filters: { filter_id?: string; field_name: string; value?: any }[],
  fieldName?: string,
  filterId?: string
): string[] {
  const fname = String(fieldName || "").trim().toLowerCase();
  const fid = String(filterId || "").trim();
  const vals: string[] = [];
  for (const f of filters) {
    const fField = String(f.field_name || "").trim().toLowerCase();
    const match = (fid && String(f.filter_id || "") === fid) || (fname && fField === fname);
    if (!match) continue;
    const v = f.value;
    if (Array.isArray(v)) {
      for (const item of v) {
        if (item !== undefined && item !== null && String(item).trim() !== "") vals.push(String(item).trim());
      }
    } else if (v !== undefined && v !== null && String(v).trim() !== "") {
      vals.push(String(v).trim());
    }
  }
  return Array.from(new Set(vals));
}

function matchStringList(curVals: string[], op: string, targetVal: any): boolean {
  if (op === "is_empty" || op === "is_null" || op === "empty") return curVals.length === 0;
  if (op === "not_empty" || op === "is_not_empty" || op === "not_null") return curVals.length > 0;
  if (op === "eq") return curVals.includes(String(targetVal ?? "").trim());
  if (op === "neq") return curVals.length === 0 || !curVals.includes(String(targetVal ?? "").trim());
  if (op === "in") {
    const tList = new Set((Array.isArray(targetVal) ? targetVal : [targetVal]).map((x) => String(x).trim()));
    return curVals.some((c) => tList.has(c));
  }
  if (op === "not_in") {
    const tList = new Set((Array.isArray(targetVal) ? targetVal : [targetVal]).map((x) => String(x).trim()));
    return curVals.every((c) => !tList.has(c));
  }
  if (op === "contains") {
    const t = String(targetVal ?? "").trim().toLowerCase();
    return curVals.some((c) => c.toLowerCase().includes(t));
  }
  if (op === "not_contains") {
    const t = String(targetVal ?? "").trim().toLowerCase();
    return curVals.every((c) => !c.toLowerCase().includes(t));
  }
  if (["gt", "gte", "lt", "lte"].includes(op)) {
    const tNum = Number(targetVal);
    if (Number.isNaN(tNum)) return false;
    const nums = curVals.map(Number).filter((n) => !Number.isNaN(n));
    if (nums.length === 0) return false;
    if (op === "gt") return nums.some((n) => n > tNum);
    if (op === "gte") return nums.some((n) => n >= tNum);
    if (op === "lt") return nums.some((n) => n < tNum);
    return nums.some((n) => n <= tNum);
  }
  return true;
}

export function evaluateWidgetVisibility(
  widget: DashboardWidget,
  ctx: VisibilityEvalContext
): { visible: boolean; hideMode: "collapse" | "placeholder"; placeholderText?: string } {
  const rules: WidgetVisibilityRules | undefined = widget.config?.visibility_rules;
  if (!rules || !rules.enabled) {
    return { visible: true, hideMode: "collapse" };
  }
  const rootChildren = rules.rules || rules.conditions || rules.children || [];
  const hideMode: "collapse" | "placeholder" = rules.hide_mode === "placeholder" ? "placeholder" : "collapse";
  if (!Array.isArray(rootChildren) || rootChildren.length === 0) {
    return { visible: true, hideMode, placeholderText: rules.placeholder_text };
  }

  const activeOnlyCross = (ctx.crossFilters || []).filter((cf) => cf.is_active !== false);
  const allFilters = [
    ...(ctx.activeFilters || []).filter((f) => f.is_active !== false),
    ...activeOnlyCross,
  ];
  const rolesSet = new Set((ctx.userRoles || []).map((r) => String(r).trim().toLowerCase()));

  const evalNode = (node: VisibilityConditionRule | VisibilityConditionGroup | any): boolean => {
    if (!node || typeof node !== "object" || node.enabled === false) return true;

    const subNodes = node.rules || node.children || node.conditions;
    if (Array.isArray(subNodes)) {
      const activeSubs = subNodes.filter((s: any) => s && s.enabled !== false);
      if (activeSubs.length === 0) return true;
      const logic = String(node.logic || "AND").toUpperCase();
      return logic === "OR" ? activeSubs.some(evalNode) : activeSubs.every(evalNode);
    }

    const cType = String(node.type || "filter").toLowerCase();
    const op = String(node.operator || "eq").toLowerCase();
    const targetVal = node.value;

    if (cType === "drill_level") {
      const targetWid = node.source_widget_id || node.widget_id || widget.id;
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
      const tRoles = (Array.isArray(targetVal) ? targetVal : [targetVal])
        .map((r) => String(r ?? "").trim().toLowerCase())
        .filter(Boolean);
      if (tRoles.length === 0) return true;
      const matched = tRoles.some((r) => rolesSet.has(r));
      return op === "neq" || op === "not_in" ? !matched : matched;
    }

    if (cType === "analysis_unit") {
      const curUnit = normUnitToken(
        ctx.widgetAnalysisUnits?.[widget.id] ||
          widget.config?.table_settings?.analysis_unit ||
          widget.drill_rule?.root_analysis_unit ||
          widget.query?.visual_spec?.analysis_unit ||
          "row"
      );
      if (op === "in" && Array.isArray(targetVal)) {
        return targetVal.map(normUnitToken).includes(curUnit);
      }
      const match = curUnit === normUnitToken(targetVal);
      return op === "neq" ? !match : match;
    }

    if (cType === "widget_selection") {
      const srcWid = String(node.source_widget_id || node.widget_id || "").trim();
      const fname = String(node.field_name || node.field || "").trim();
      const pool = (activeOnlyCross.length > 0 ? activeOnlyCross : allFilters).filter(
        (cf: any) =>
          (!srcWid || String(cf.source_widget_id || "") === srcWid) &&
          (!fname || String(cf.field_name || "") === fname)
      );
      const vals: string[] = [];
      for (const p of pool) {
        if (Array.isArray(p.value)) vals.push(...p.value.map((x: any) => String(x).trim()).filter(Boolean));
        else if (p.value !== undefined && p.value !== null && String(p.value).trim() !== "") vals.push(String(p.value).trim());
      }
      return matchStringList(Array.from(new Set(vals)), op, targetVal);
    }

    if (cType === "org_unit") {
      const fHint = String(node.field_name || node.field || "").trim();
      const candFields = fHint
        ? [fHint]
        : ["office_name", "office", "deputy_name", "deputy", "unit_name", "org_unit", "دفتر محل خدمت", "معاونت محل خدمت", "واحد سازمانی"];
      const vals = [...(ctx.userOrgUnits || []).map((u) => String(u).trim()).filter(Boolean)];
      for (const cf of candFields) {
        vals.push(...extractValuesForField(allFilters, cf));
      }
      return matchStringList(Array.from(new Set(vals)), op, targetVal);
    }

    if (cType === "process_type") {
      const fHint = String(node.field_name || node.field || "").trim();
      const candFields = fHint
        ? [fHint]
        : ["process_name", "process_type", "workflow_name", "نام فرایند", "نوع فرایند"];
      const vals: string[] = [];
      if (ctx.selectedProcesses) {
        const srcWid = String(node.source_widget_id || "").trim();
        if (srcWid && ctx.selectedProcesses[srcWid]) vals.push(String(ctx.selectedProcesses[srcWid]).trim());
        else if (!srcWid) vals.push(...Object.values(ctx.selectedProcesses).map((v) => String(v).trim()).filter(Boolean));
      }
      for (const cf of candFields) {
        vals.push(...extractValuesForField(allFilters, cf));
      }
      return matchStringList(Array.from(new Set(vals)), op, targetVal);
    }

    if (cType === "execution_status") {
      const fHint = String(node.field_name || node.field || "").trim();
      const candFields = fHint
        ? [fHint]
        : ["current_status", "status", "execution_status", "وضعیت", "وضعیت فعلی"];
      const vals: string[] = [];
      for (const cf of candFields) {
        vals.push(...extractValuesForField(allFilters, cf));
      }
      return matchStringList(Array.from(new Set(vals)), op, targetVal);
    }

    // Default: filter condition
    const vals = extractValuesForField(allFilters, node.field_name || node.field, node.filter_id);
    return matchStringList(vals, op, targetVal);
  };

  const activeRoots = rootChildren.filter((c: any) => c && c.enabled !== false);
  const logic = String(rules.logic || "AND").toUpperCase();
  const visible =
    activeRoots.length === 0
      ? true
      : logic === "OR"
      ? activeRoots.some(evalNode)
      : activeRoots.every(evalNode);

  return {
    visible,
    hideMode,
    placeholderText: rules.placeholder_text,
  };
}
