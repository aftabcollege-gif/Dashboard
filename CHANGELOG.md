# Changelog & Release Notes — NexusBI Enterprise

All notable releases of `aftabcollege-gif/Dashboard` (`NexusBI Enterprise`) follow **Semantic Versioning (`MAJOR.MINOR.PATCH`)**.
Version numbers are synchronized across `backend/app/version.py`, `backend/app/main.py`, `frontend/package.json`, `frontend/src/lib/version.ts`, `winsetup/installer/NexusBI.iss`, `/api/v1/about`, and `/settings` (درباره سامانه).

---

## [1.5.0] - 2026-11-16

### Added & Upgraded (9-Axis Platform Audit & Hardening)
- **Axis 1 (Process Mining & BPMN):** Added Persian/Arabic numeral conversion, Jalali (`1405/...`) timestamp support, asymmetric-key-safe `suggest_step_mappings`, date range (`date_from`/`date_to`), `step_names`, and `only_bottlenecks` filters, plus stale result clearing on errors.
- **Axis 2 (Data Sources -> All 7 Consumers):** Added native SQL Server (`mssql`) connectivity (`pymssql` + `python-tds` with NTLM/named-instance/TLS support & schema-qualified T-SQL queries), identifier-safe quoting (`quote_safe_table_name`), full MongoDB/REST/GraphQL schema introspection, explicit `driver_capabilities` status indicators, and one-click `POST /data-sources/{id}/materialize-dataset`.
- **Axis 3 (Security Log Intelligence):** Added Jalali/Persian/Excel serial timestamps, `replace` sync mode, chunked streaming dedup hashes, `POST /security-intel/ingest/file/preview` + up-to-50 MB `.xlsx/.xls/.csv/.tsv/.json/.jsonl/.log` ingestion with optional background job execution and 14-field mapping UI.
- **Axis 4 (Central System Error Management):** Added `SystemErrorLog` persistence (`0010`), `X-Request-ID` propagation, structured JSON error envelopes (`error_code`, `request_id`, `detail`), `POST /monitoring/client-errors`, `/monitoring/errors` & `/resolve` endpoints, Next.js `error.tsx`/`global-error.tsx`, and the Central Error Log console in `/admin/monitoring`.
- **Axis 5 (RBAC & Viewer Isolation):** Added centralized `hasPermission`/`hasAnyPermission`, `<PermissionGuard>` across all feature routes, permission-filtered sidebar navigation, home workspace gating, and Viewer toolbar isolation in `DashboardWorkspace`.
- **Axis 6 (Active Directory):** Enforced connect/receive timeouts, safe `ldap3.Connection` paged searches, step-by-step AD connection diagnostics, and APScheduler `scheduled` AD sync policy.
- **Axis 7 (End-to-End ETL & Joins):** Added native MSSQL/large-table extraction (1M row limit, `SELECT TOP` composite queries, `DELETE /etl/pipelines/{id}`, incremental watermark fallback), DuckDB warehouse schema widening during merges, quoted incremental cursor columns (plus Jalali cursors), `auto_create` target dataset support in ETL pipelines, and live scheduler job synchronization.
- **Axis 8 (Clean Compact Formatting & Non-Destructive Chart Viewing):** Fixed `1K/1M/1B` formatting across backend/frontend/tables/charts, added View-Mode non-destructive personal overlays (`chart_type`, `abbreviate_mode`, `sort_order`, `top_n`) persisted per user in `/dashboards/{id}/state` with one-click Reset.
- **Axis 9 (5-Minute Idle Session Expiry UX):** Added server-enforced 300s idle timeout on `AuthSession.last_active_at` (with passive polling bypass via `X-Session-Check: passive`), `GET /auth/session-status`, `POST /auth/extend`, 60-second countdown modal, and graceful expiry handling.

### Database Migrations & Backward Compatibility
- **Migration:** `0010_session_idle_and_error_logs` (strictly additive).
- **Rollback Path:** `alembic downgrade 0009_platform_v14_completion`.

---

## [1.4.0] - 2026-11-16

### Added & Upgraded
- **Security Intelligence Multi-Source Data Connectors (`0009`):** Added `SecurityDataSourceConnection` + `SecurityEvent.malware_type`, live inspection of registered `DataSource` (PostgreSQL/MySQL/SQLite read-only) and DuckDB `Dataset` (with RLS/CLS enforcement), smart + manual 14-field mapper with confidence indicators, explicit Online vs Offline provenance, quarantine reporting, soft-delete + restore, and zero silent fallback when an online DB fails.
- **Process Mining Online (`external_db`) Mode:** Real read-only execution and column/step inspection directly against external registered databases in `process_mining_v13.py` and `/processes/external-db/inspect` with zero mock/fallback masking.
- **BPMN Studio & Graph Unification:** Added Undo/Redo, dirty/autosave tracking, element property inspector (`slaHours`, `conditionExpression`, `stableStepId`), structural BPMN graph diagnostics (unreachable nodes, dead ends, incomplete gateways, deadlocks, duplicate flows) enforced strictly on publish, and one-click `POST /processes/import-from-graph` from dashboard BPMN diagrams into `/process-studio`.
- **Dynamic Forms Completion:** Added `DELETE /forms/{id}`, field Up/Down reordering, existing submission editing UI, DataSource lookup options (`dataset` or `data_source`), dedicated rendering for all 25 field types, and submit-only role navigation (`فرم‌های ورود اطلاعات`).
- **Linked Analytical Annotations & Cross-Domain Integration:** Added `PUT /processes/annotations/{id}` creating immutable linked revision chains (`parent_annotation_id`) and integrated `AnnotationLayerPanel` into Process Intelligence and Security Correlation tabs.
- **Number Formatting Inheritance, Error Boundaries & Hardening:** Added 3-level number formatting (`User -> Dashboard -> Widget`) fixing hardcoded `progress`/`bullet`/`yAxisLabel` rounding, exact numbers in tooltips, global + per-widget React `ErrorBoundary`, explicit HTTP error taxonomy (`401/403/409/413/422/429/Timeout/Offline/5xx`), and unified form validation.

### Database Migrations & Backward Compatibility
- **Migration:** `0009_platform_v14_completion` (strictly additive).
- **Rollback Path:** `alembic downgrade 0008_enterprise_platform_v13`.

---

## [1.3.0] - 2026-11-16

### Added & Upgraded
- **BPMN 2.0 Designer, Image/PDF-to-BPMN Pipeline, 18-KPI Process Mining, Non-Destructive Analytical Annotation Layers & Dynamic Form Builder (`0008_enterprise_platform_v13`).**

---

## [1.2.0] - 2026-11-16

### Added & Upgraded
- **Versioning & Continuity (16.1):** Unified Semantic Versioning across backend, frontend, Windows installer (`NexusBI.iss`), `/api/v1/about`, and `/settings` About & Release Notes tab.
- **Persian User & Access Management (16.2–16.4):** Full RTL Persian UI in `/admin/security` with user/role/permission search & filters, effective-permission viewer, role editor with Persian descriptions, before/after diff confirmation modal with audit reason capture, audit history viewer, and backend protection preventing deactivation/deletion/demotion of the last active administrator.
- **Large Excel & Analytics (Section 2 & 10):** Multi-sheet inspection & batch import, explicit column selection, explicit row validity accounting (`total_rows`, `processed_rows`, `valid_rows`, `invalid_rows`, `rejected_reasons`), DuckDB SQL Outlier detection (IQR/Z-score), Pearson Correlation matrix, duplicate/incomplete profiling, period comparison, and real-progress asynchronous background jobs (`/api/v1/jobs`).
- **BPMN Engine & Process Intelligence (Sections 3 & 4):** Safe AST-validated Custom Bottleneck Formula Studio (13 metrics, arithmetic/AND/OR, warning/critical thresholds, diagnostic explanation), 11-metric analytical hover tooltips, dynamic 20+ field task drill-down with sorting/filtering/per-request Timeline/Excel export, Edit-mode Drag & Drop node reordering & layout persistence, customizable BPMN display/tooltip schema, congested cartables, imbalanced workload, delay/backlog forecasts with sample bounds, and draggable Process Intelligence cards.
- **Shared Data Source Layer (Section 5):** Cross-dashboard composite dataset builder directly from database connections (multi-table/view joins, column selection, scheduled refresh, health & error status).
- **Security Operations Tier 1 & Tier 2 (Section 6):** Configurable Persian/English/mixed-text NLP & regex status rules, 15 threat classifications + custom admin rules, asset/software version CVE & CVSS monitoring (SSRF-pinned NVD sync + local catalog + `needs_review` for missing versions), and 7-state Tier 1/Tier 2 Incident Workflow (`New → Assigned → Investigating → Escalated → Contained → Resolved → Closed`) with MTTA/MTTR and strictly advisory guardrails.
- **KPI Reliability & Widget Editor Redesign (Sections 7 & 8):** Explicit KPI formula/source/row-count/last-calculated/validity metadata & error states, Custom KPI Studio (target, thresholds, previous-period comparison, drill-down), Persian Widget Properties Editor with helper tooltips, topic grouping, collapsible Advanced, settings search, Reset to Defaults, named multi-layouts, widget show/hide, and full dashboard duplication.
- **Unified Recommendations, Smart Q&A & Action Management (Sections 9 & 13):** 9-field cross-domain recommendations separating data-grounded evidence from hypotheses, cross-domain Q&A assistant returning charts + source records, and unified action item tracking.

### Database Migrations & Backward Compatibility
- **Migration:** `0007_enterprise_platform_v12` (strictly additive; no destructive column drops or data deletion).
- **Upgrade Path from 1.1.0:** Run `alembic upgrade head`. All existing `1.0.0`/`1.1.0` dashboards, widgets, datasets, users, roles, and policies remain intact.
- **Rollback Path:** Run `alembic downgrade 0006_process_security_intel` cleanly without disturbing `1.1.0` tables.
- **Breaking Changes:** None.

---

## [1.1.0] - 2026-11-25
- 100%-row DuckDB SQL-first multi-process BPMN analytics & cartable drill-down (`400k+` row Excel scale).
- Stage 2–4 Security Hardening: AST SQL guards (`sqlglot`), pre-SQL RLS/CLS/masking, SSRF IP pinning, refresh token rotation, atomic rate limiting, Alembic migrations (`0001`–`0006`), and Windows Desktop Gateway E2E verification.
- Phase 1–4 Process Intelligence, Security Log Intelligence, and Cross-Domain Correlation engines.

## [1.0.0] - 2026-11-16
- Initial release: FastAPI + DuckDB Analytical Warehouse + PostgreSQL/SQLite metadata + Next.js + ECharts 30+ visualizations + RBAC & Active Directory sync.
