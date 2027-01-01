export interface ThemeTokens {
  primary: string;
  secondary: string;
  background: string;
  surface: string;
  card_bg: string;
  text: string;
  muted_text: string;
  border: string;
  radius: number;
  shadow: string;
  blur: number;
  font_family: string;
  chart_palette: string[];
}

export interface BiTheme {
  id: string;
  name: string;
  slug: string;
  is_builtin: boolean;
  mode: "light" | "dark";
  tokens: ThemeTokens;
}

export interface BpmnProcessSchematicRegion {
  id: string;
  label: string;
  step_name?: string;
  mapped_step_name?: string;
  shape?: "rect" | "circle";
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
  badge_anchor?: { x_pct: number; y_pct: number };
  tooltip_anchor?: { x_pct: number; y_pct: number };
}

export interface BpmnProcessSchematicSummary {
  process_id: string;
  name: string;
  source_process_name?: string | null;
  schematic_mode: "bpmn_xml" | "xml_imported" | "image_overlay";
  active_version_id?: string | null;
  active_version_number?: number | null;
  bpmn_xml?: string | null;
  image_url?: string | null;
  image_regions?: BpmnProcessSchematicRegion[];
  updated_at?: string | null;
}

export interface BpmnProcessSummary {
  process_name: string;
  total_count: number;
  pending_count: number;
  finished_count?: number;
  unknown_status_count?: number;
  object_count?: number;
  step_count: number;
  avg_wait_hours: number;
  max_wait_hours?: number;
  sla_breach_pct?: number | null;
  rework_rate_pct?: number;
  schematic?: BpmnProcessSchematicSummary | null;
  steps_preview?: BpmnServerStepSummary[];
}

export interface BpmnServerStepSummary {
  step_name: string;
  step_order: number;
  total_count: number;
  object_count?: number;
  pending_count: number;
  completed_count: number;
  unknown_status_count?: number;
  avg_wait_hours: number;
  median_wait_hours?: number | null;
  p90_wait_hours?: number | null;
  p95_wait_hours?: number | null;
  min_wait_hours?: number;
  max_wait_hours: number;
  sum_wait_hours?: number | null;
  standard_avg?: number | null;
  std_dev_pct?: number | null;
  sla_hours: number | null;
  overdue_count: number;
  sla_breach_pct?: number | null;
  rework_count?: number;
  rework_rate?: number;
  revisit_count?: number;
  backtrack_count?: number;
  self_loop_count?: number;
  assignee_count: number;
  bottleneck_score?: number;
  bottleneck_categories?: Record<string, number | null>;
  flow_share_pct?: number;
  is_bottleneck?: boolean;
  matched_rule?: string | null;
  severity?: string;
}

export interface BpmnServerTransition {
  source: string;
  target: string;
  flow_count: number;
  object_count?: number;
  share_pct?: number;
  transition_type?: "normal" | "conditional" | "revisit" | "backtrack" | "self_loop";
  avg_wait_hours?: number | null;
}

export interface BpmnServerAssignee {
  assigneeName: string;
  assigneeRole: string;
  officeName?: string;
  deputyName?: string;
  pendingCount: number;
  totalCount: number;
  avgWaitHours: number;
  maxWaitHours: number;
  overdueCount: number;
  peerPostAvgWaitHours?: number | null;
  peerPostDiffPct?: number | null;
}

export interface BpmnOverallMetrics {
  kpi_formula_version?: string;
  unit?: string;
  time_unit?: string;
  event_based?: {
    total_events: number;
    in_progress_events: number;
    finished_events: number;
    unknown_status_events: number;
    avg_wait: number | null;
    median_wait: number | null;
    p90_wait: number | null;
    p95_wait: number | null;
    max_wait: number | null;
    sum_wait: number | null;
    standard_avg?: number | null;
    out_of_standard_count?: number;
    out_of_standard_pct?: number | null;
  };
  object_based?: {
    total_objects: number;
    in_progress_objects: number;
    finished_objects: number;
    unknown_status_objects: number;
    multi_active_conflict_objects?: number;
    avg_total_wait?: number | null;
    median_total_wait?: number | null;
    p90_total_wait?: number | null;
    p95_total_wait?: number | null;
    max_total_wait?: number | null;
    sum_total_wait?: number | null;
    avg_calendar_cycle_hours?: number | null;
    median_calendar_cycle_hours?: number | null;
    out_of_standard_objects_pct?: number | null;
    rework_objects: number;
    rework_rate_pct: number | null;
  };
  calendar_vs_wait_disclaimer_fa?: string;
  completion_rule?: {
    confirmed?: boolean;
    certainty?: string;
    terminal_steps?: string[];
    finished_objects_is_estimated?: boolean;
    note_fa?: string;
  };
  fpy?: {
    fpy_pct: number | null;
    numerator: number;
    denominator: number;
    reliability_status: string;
    note_fa?: string;
  };
}

export interface BpmnAnalyticsPayload {
  mode: "raw_plus_sql" | "sql_aggregated";
  primary_display_level?: "processes_overview" | "process_map" | "overview" | "process_schematic";
  total_source_rows: number;
  active_source_rows: number;
  sampled_raw_rows: number;
  processes: BpmnProcessSummary[];
  active_process: string | null;
  mapping: Record<string, any>;
  available_columns: string[];
  available_columns_meta?: {
    field_name?: string;
    display_name?: string;
    data_type?: string;
    name?: string;
    label?: string;
    type?: string;
  }[];
  schematics?: BpmnProcessSchematicSummary[];
  step_summary: BpmnServerStepSummary[];
  transitions: BpmnServerTransition[];
  assignees_by_step: Record<string, BpmnServerAssignee[]>;
  overall_metrics?: BpmnOverallMetrics;
  data_quality?: Record<string, any>;
  ordering_report?: Record<string, any>;
  rework_intelligence?: Record<string, any>;
  organizational_analytics?: {
    assignees?: Record<string, any>[];
    org_posts?: Record<string, any>[];
    offices?: Record<string, any>[];
    deputies?: Record<string, any>[];
    semantic_disclaimer?: string;
  };
  conditional_paths?: {
    variants?: Record<string, any>[];
    branch_comparisons?: Record<string, any>[];
  };
  cache_stale?: boolean;
  saved_layout?: {
    id: string;
    node_positions: Record<string, { x: number; y: number }>;
    zoom: number;
    pan_x: number;
    pan_y: number;
  } | null;
  active_rule?: {
    id: string;
    name: string;
    formula_json: Record<string, any>;
    threshold_score: number;
    severity: string;
  } | null;
}

export interface CompositeFilterCondition {
  kind?: "condition";
  id?: string;
  field_name: string;
  operator: string;
  value?: any;
  is_active?: boolean;
}

export interface CompositeFilterGroup {
  kind?: "group";
  id?: string;
  logic: "AND" | "OR";
  children: Array<CompositeFilterCondition | CompositeFilterGroup>;
}

export interface VisibilityConditionRule {
  kind?: "rule";
  id?: string;
  type:
    | "filter"
    | "drill_level"
    | "role"
    | "analysis_unit"
    | "widget_selection"
    | "org_unit"
    | "process_type"
    | "execution_status";
  field?: string;
  field_name?: string;
  filter_id?: string;
  operator?: string;
  value?: any;
  widget_id?: string;
  source_widget_id?: string;
  enabled?: boolean;
}

export interface VisibilityConditionGroup {
  kind?: "group";
  id?: string;
  logic: "AND" | "OR";
  enabled?: boolean;
  rules?: Array<VisibilityConditionRule | VisibilityConditionGroup>;
  children?: Array<VisibilityConditionRule | VisibilityConditionGroup>;
}

export interface WidgetVisibilityRules {
  enabled?: boolean;
  logic?: "AND" | "OR";
  hide_mode?: "collapse" | "placeholder";
  placeholder_text?: string;
  conditions?: Array<VisibilityConditionRule | VisibilityConditionGroup>;
  rules?: Array<VisibilityConditionRule | VisibilityConditionGroup>;
  children?: Array<VisibilityConditionRule | VisibilityConditionGroup>;
}

export interface WidgetLabelOverrides {
  title?: string;
  subtitle?: string;
  x_axis?: string;
  y_axis?: string;
  series?: string;
  columns?: Record<string, string>;
  values?: Record<string, string>;
}

export interface EnterpriseTableSortSpec {
  field: string;
  dir: "asc" | "desc";
}

export interface EnterpriseTableComputedColumn {
  id?: string;
  name: string;
  label?: string;
  expression: string;
  format?: string;
  decimals?: number;
  align?: "start" | "center" | "end";
}

export interface EnterpriseTableSettings {
  page_size?: number;
  density?: "comfortable" | "compact";
  analysis_unit?: "process_type" | "process_instance" | "process_step" | "case" | "row" | string;
  case_id_field?: string;
  process_type_field?: string;
  wait_stat_mode?: "step" | "case_total" | "both";
  visible_columns?: string[];
  column_order?: string[];
  pinned_columns?: string[];
  hidden_columns?: string[];
  column_labels?: Record<string, string>;
  column_formats?: Record<string, string>;
  column_alignments?: Record<string, "start" | "center" | "end" | "left" | "right">;
  column_widths?: Record<string, number>;
  computed_columns?: EnterpriseTableComputedColumn[];
  group_by?: string[];
  group_sort_by?: string;
  sort_specs?: EnterpriseTableSortSpec[];
  include_footer_percentiles?: boolean;
  show_summary_footer?: boolean;
  summary_columns?: string[];
  summary_mode?: "sum" | "avg" | "both";
}

export interface DrillLevelRule {
  level: number;
  chart_type?: string;
  field?: string;
  analysis_unit?: "process_type" | "process_instance" | "process_step" | "row" | "case" | string;
  case_id_field?: string | null;
  sync_filters?: boolean;
  table_settings?: EnterpriseTableSettings;
}

export interface EnterpriseTableResult {
  widget_id?: string;
  columns: string[];
  column_labels?: Record<string, string>;
  column_types?: Record<string, string>;
  column_formats?: Record<string, string>;
  column_alignments?: Record<string, string>;
  column_widths?: Record<string, number>;
  pinned_columns?: string[];
  computed_columns?: EnterpriseTableComputedColumn[];
  rows: Record<string, any>[];
  page: number;
  page_size: number;
  total_rows: number;
  total_pages: number;
  analysis_unit?: string;
  canonical_analysis_unit?: string;
  effective_case_id_field?: string | null;
  effective_process_type_field?: string | null;
  wait_stat_mode?: string;
  sort_specs?: EnterpriseTableSortSpec[];
  group_by?: string[];
  group_path?: { field: string; value: any }[];
  is_grouped?: boolean;
  group_summary?: Record<string, any>;
  summary_footer?: Record<
    string,
    { sum?: number; avg?: number; count?: number; min?: number; max?: number; median?: number; p90?: number }
  >;
  data_quality_summary?: Record<string, any>;
  execution_ms?: number;
}

export interface WidgetDataResult {
  widget_id: string;
  effective_chart_type: string;
  columns: string[];
  rows: Record<string, any>[];
  row_count: number;
  execution_ms: number;
  cache_hit: boolean;
  generated_sql?: string;
  bpmn_analytics?: BpmnAnalyticsPayload;
  error?: string;
  hidden?: boolean;
  hide_mode?: "collapse" | "placeholder";
  placeholder_text?: string;
  table_data?: EnterpriseTableResult;
  drill?: {
    level: number;
    breadcrumbs: { level: number; label: string; field: string | null; value: any }[];
    can_drill_down: boolean;
    effective_dimension: string | null;
    effective_analysis_unit?: string;
    effective_case_id_field?: string | null;
    sync_filters?: boolean;
    drill_filters?: { field_name: string; operator: string; value: any; is_active: boolean; source?: string; drill_level?: number }[];
    drill_through_page_id: string | null;
  };
  freshness?: {
    status: string;
    last_refreshed_at: string | null;
    data_version: number;
  };
}

export interface DashboardWidget {
  id: string;
  dashboard_id: string;
  page_id: string;
  title: string;
  description: string;
  chart_type: string;
  dataset_id: string | null;
  dataset_freshness?: {
    status: string;
    last_refreshed_at: string | null;
    row_count: number;
    data_version: number;
  };
  layout: { x: number; y: number; w: number; h: number };
  config: {
    style: Record<string, any>;
    visualization: Record<string, any>;
    interactions: Record<string, any>;
    advanced: Record<string, any>;
    visibility_rules?: WidgetVisibilityRules;
    label_overrides?: WidgetLabelOverrides;
    table_settings?: EnterpriseTableSettings;
  };
  query: {
    query_mode: string;
    sql_text: string | null;
    visual_spec: Record<string, any>;
    parameters: Record<string, any>;
  };
  drill_rule: {
    hierarchy: { field: string }[];
    level_rules: DrillLevelRule[];
    root_analysis_unit?: "row" | "case" | string;
    drill_through_page_id: string | null;
  };
  widget_filters: {
    id: string;
    field_name: string;
    filter_type: string;
    operator: string;
    value: any;
    is_active: boolean;
  }[];
  permissions: {
    view: boolean;
    edit: boolean;
    delete: boolean;
    drill_down: boolean;
  };
}

export interface DashboardFilterDef {
  id: string;
  page_id: string | null;
  scope: "global" | "dashboard";
  name: string;
  field_name: string;
  dataset_id: string | null;
  filter_type: string;
  operator: string;
  default_value: any;
  target_widget_ids: string[];
  excluded_widget_ids: string[];
  parent_filter_id: string | null;
  is_locked: boolean;
}

export interface DashboardDetail {
  id: string;
  workspace_id: string;
  title: string;
  description: string;
  theme_id: string | null;
  theme: BiTheme | null;
  settings?: Record<string, any>;
  is_public: boolean;
  is_template: boolean;
  embed_token: string | null;
  refresh_interval_sec: number;
  pages: {
    id: string;
    title: string;
    page_order: number;
    is_drill_through: boolean;
    layout_settings: {
      columns_count: number;
      row_height: number;
      gap_px: number;
      grid_enabled: boolean;
    };
  }[];
  widgets: DashboardWidget[];
  filters: DashboardFilterDef[];
  permissions: {
    view: boolean;
    edit: boolean;
    delete: boolean;
    add_widget: boolean;
    change_theme: boolean;
    export: boolean;
  };
  updated_at: string;
}

export interface DatasetInfo {
  id: string;
  name: string;
  description: string;
  data_source_id: string | null;
  warehouse_table: string;
  schema_type: string;
  refresh_policy: string;
  data_version: number;
  row_count: number;
  last_refreshed_at: string | null;
  freshness_status: string;
  fields: {
    id: string;
    field_name: string;
    display_name: string;
    data_type: string;
    semantic_role: string;
    is_primary_key: boolean;
    is_calculated: boolean;
    expression: string | null;
  }[];
}

export type KpiComputabilityStatus =
  | "computable"
  | "computable_with_warning"
  | "needs_data"
  | "uncomputable";

export interface KpiDefinition {
  id: string;
  slug?: string;
  name: string;
  description?: string;
  is_standard?: boolean;
  category?: string;
  formula: string;
  compiled_sql?: string;
  base_fields?: string[];
  required_fields?: string[];
  missing_fields?: string[];
  missing_fields_fa?: string[];
  source_datasets?: string[];
  source?: string;
  format_type?: string;
  display_format?: string;
  unit?: string;
  priority?: number;
  comparison_mode?: "none" | "previous_period" | "target" | string;
  target_value?: number | null;
  value?: number | null;
  formatted_value?: string;
  previous_value?: number | null;
  computability_status?: KpiComputabilityStatus;
  computability_status_fa?: string;
  warnings_fa?: string[];
  errors_fa?: string[];
  rejection_reason_fa?: string;
  eligible_definition_fa?: string;
  delayed_definition_fa?: string;
  comparison_basis?: string;
  score?: number;
  confidence?: number;
  is_favorite?: boolean;
  limitations?: string[];
  multi_source_agg?: Record<string, any> | null;
  pre_agg_grain?: Record<string, any> | null;
  time_field?: string | null;
}

export interface WidgetDrillDetailsResponse {
  widget_id: string;
  title: string;
  formula?: string | null;
  drill_through_page_id?: string | null;
  available_dimensions: string[];
  breakdown_dimension: string | null;
  breakdown_columns: string[];
  breakdown_rows: Record<string, any>[];
  columns: string[];
  rows: Record<string, any>[];
  row_count: number;
}
