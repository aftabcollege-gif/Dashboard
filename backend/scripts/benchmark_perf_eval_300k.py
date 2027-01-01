from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))


def main() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="perf_bench_300k_"))
    db_path = tmp_dir / "bench_app.db"
    duck_path = tmp_dir / "bench_wh.duckdb"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    os.environ["WAREHOUSE_PATH"] = str(duck_path)

    from app.config import settings
    settings.DATABASE_URL = os.environ["DATABASE_URL"]
    settings.WAREHOUSE_PATH = os.environ["WAREHOUSE_PATH"]

    from app.database import Base, SessionLocal, engine
    from app.engines.performance_evaluation import (
        _ensure_perf_summary_table,
        get_active_perf_config,
        get_bottlenecks_and_overdue,
        get_comparison_analytics,
        get_deputy_dashboard,
        get_drill_records,
        get_executive_report,
        get_individual_dashboard,
        get_office_dashboard,
    )
    from app.engines.warehouse import warehouse
    from app.models.data import DataSource, Dataset, DatasetField
    from app.models.identity import Organization, User
    from app.seed.bootstrap import seed_database

    Base.metadata.create_all(bind=engine)
    warehouse.reopen(str(duck_path))

    with SessionLocal() as db:
        seed_database(db)
        org = db.query(Organization).first()
        admin = db.query(User).filter(User.username == "admin").first()

        # Generate 300,000 realistic synthetic BPMN rows directly inside DuckDB in ~1s
        t0 = time.perf_counter()
        warehouse.execute_raw("DROP TABLE IF EXISTS wh_perf_eval_300k")
        warehouse.execute_raw(
            """
            CREATE TABLE wh_perf_eval_300k AS
            WITH seq AS (SELECT range AS i FROM range(300000))
            SELECT
                'EV-' || CAST(i AS VARCHAR) AS event_id,
                'REQ-' || CAST((i // 3) AS VARCHAR) AS request_code,
                CASE (i % 3)
                    WHEN 0 THEN 'فرایند صدور مجوز'
                    WHEN 1 THEN 'فرایند تامین و خرید'
                    ELSE 'فرایند رسیدگی مالی'
                END AS process_name,
                CASE (i % 4)
                    WHEN 0 THEN 'ثبت و پذیرش'
                    WHEN 1 THEN 'بررسی تخصصی'
                    WHEN 2 THEN 'تایید مدیر'
                    ELSE 'ابلاغ و بایگانی'
                END AS step_name,
                CASE (i % 3) WHEN 0 THEN 'بررسی' WHEN 1 THEN 'تایید' ELSE 'اقدام' END AS activity_type,
                'کارشناس ' || LPAD(CAST((i % 30) + 1 AS VARCHAR), 2, '0') AS assignee_name,
                CASE (i % 3) WHEN 0 THEN 'کارشناس ارشد' WHEN 1 THEN 'کارشناس بررسی' ELSE 'ناظر' END AS assignee_role,
                'دفتر ' || CAST((i % 9) + 1 AS VARCHAR) AS office_name,
                CASE (i % 3)
                    WHEN 0 THEN 'معاونت اول'
                    WHEN 1 THEN 'معاونت دوم'
                    ELSE 'معاونت سوم'
                END AS deputy_name,
                ROUND(2.0 + ((i * 17) % 420) / 10.0, 2) AS wait_hours,
                CASE (i % 4) WHEN 0 THEN 8.0 WHEN 1 THEN 24.0 WHEN 2 THEN 16.0 ELSE 12.0 END AS sla_hours,
                CASE WHEN (i % 25) = 0 THEN 'درگردش' ELSE 'خاتمه یافته' END AS status,
                TIMESTAMPTZ '2026-03-21 08:00:00+03:30' + (i % 180) * INTERVAL '1 day' + (i % 8) * INTERVAL '1 hour' AS entered_at,
                CASE WHEN (i % 25) = 0 THEN NULL
                     ELSE TIMESTAMPTZ '2026-03-21 08:00:00+03:30' + (i % 180) * INTERVAL '1 day' + ((i % 8) + 4) * INTERVAL '1 hour'
                END AS exited_at
            FROM seq
            """
        )
        gen_ms = (time.perf_counter() - t0) * 1000.0

        # Register Dataset metadata
        src = db.query(DataSource).filter(DataSource.organization_id == org.id).first()
        ds = Dataset(
            organization_id=org.id,
            data_source_id=src.id,
            name="دیتاست بنچمارک ۳۰۰ هزار رویداد",
            warehouse_table="wh_perf_eval_300k",
            row_count=300000,
        )
        db.add(ds)
        db.flush()
        for col in warehouse.describe_table("wh_perf_eval_300k"):
            db.add(DatasetField(dataset_id=ds.id, field_name=col["column_name"], display_name=col["column_name"], data_type="text"))
        db.commit()

        # 1. Measure raw un-indexed baseline scan + multi-group rollup directly on raw table
        t_raw = time.perf_counter()
        raw_res = warehouse.execute_query(
            """
            SELECT
                deputy_name, office_name, assignee_name,
                COUNT(*) AS cnt,
                COUNT(DISTINCT process_name || '||' || request_code) AS uniq_c,
                AVG(wait_hours) AS avg_w,
                MEDIAN(wait_hours) AS med_w,
                QUANTILE_CONT(wait_hours, 0.90) AS p90_w
            FROM wh_perf_eval_300k
            GROUP BY 1, 2, 3
            """,
            limit=1000,
        )
        raw_ms = (time.perf_counter() - t_raw) * 1000.0

        # 2. Measure _ensure_perf_summary_table build time
        cfg = get_active_perf_config(db, org.id, ds.id)
        t_mv = time.perf_counter()
        _ensure_perf_summary_table(db, admin, ds, cfg)
        mv_build_ms = (time.perf_counter() - t_mv) * 1000.0

        # 3. Measure all 7 views (Cold MV queries, first hit populates SmartCache)
        timings = {}
        for name, fn in [
            ("individual", lambda: get_individual_dashboard(db, admin, dataset_id=ds.id, filters={"person": "کارشناس 01"})),
            ("office", lambda: get_office_dashboard(db, admin, dataset_id=ds.id, filters={"office": "دفتر 1"})),
            ("deputy", lambda: get_deputy_dashboard(db, admin, dataset_id=ds.id, filters={"deputy": "معاونت اول"})),
            ("compare", lambda: get_comparison_analytics(db, admin, dataset_id=ds.id, scenario="deputies")),
            ("bottlenecks", lambda: get_bottlenecks_and_overdue(db, admin, dataset_id=ds.id, page=1, page_size=25)),
            ("executive_report", lambda: get_executive_report(db, admin, dataset_id=ds.id)),
            ("drill_records", lambda: get_drill_records(db, admin, dataset_id=ds.id, page=1, page_size=25)),
        ]:
            t_s = time.perf_counter()
            out = fn()
            timings[name] = round((time.perf_counter() - t_s) * 1000.0, 2)
            if name == "individual":
                assert out["kpis"]["total_activities"] == 10000
            if name == "deputy":
                assert out["kpis"]["total_activities"] == 100000

        # 4. Warm cache hit check
        t_warm = time.perf_counter()
        get_individual_dashboard(db, admin, dataset_id=ds.id, filters={"person": "کارشناس 01"})
        warm_ind_ms = round((time.perf_counter() - t_warm) * 1000.0, 3)

        t_warm_off = time.perf_counter()
        get_office_dashboard(db, admin, dataset_id=ds.id, filters={"office": "دفتر 1"})
        warm_off_ms = round((time.perf_counter() - t_warm_off) * 1000.0, 3)

        print("=== 300,000-Row Performance Evaluation Benchmark ===")
        print(f"Generate 300k synthetic rows : {gen_ms:.1f} ms")
        print(f"Baseline raw multi-dim scan  : {raw_ms:.1f} ms ({len(raw_res['rows'])} groups)")
        print(f"Build perf_mv_* summary      : {mv_build_ms:.1f} ms")
        print(f"Cold MV dashboard timings    : {timings}")
        print(f"Warm cache (individual/off)  : {warm_ind_ms} ms / {warm_off_ms} ms")

    warehouse.close()


if __name__ == "__main__":
    main()
