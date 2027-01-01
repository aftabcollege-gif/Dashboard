# ماتریس شکاف‌ها (Gap Matrix)، گزارش جامع راستی‌آزمایی، بنچمارک و راهنمای عملیاتی — ارتقای BPMN به Process Intelligence (فاز ۱ و ۲)

- **شاخه فعال:** `arena/590acc8b-dashboard` (مبتنی بر `main@57da551a0842cd74349dc35b14479ad94916f9a5`, sync با `origin` در `c0df28b` + تغییرات فاز ۱ و ۲)
- **نسخه قرارداد:** `data_dictionary_version = 2026.05.bpmn-pi.v2`, `kpi_formula_version = 2026.05.kpi.v2`
- **مرجع دیکشنری داده و فرمول‌ها:** `docs/14_bpmn_pi_data_dictionary_kpi_formulas.md`

---

## ۱. خلاصه معماری پیش و پس از ارتقا

### ۱.۱ پیش از ارتقا
- سه موتور مجزا (`bpmn_analytics.py`, `process_intelligence.py`, `process_mining_v13.py`) بدون قرارداد کانونیک یکسان محاسبات را انجام می‌دادند.
- وضعیت رسمی `"خاتمه یافته"` در برخی مسیرها به‌عنوان `درگردش` شمرده می‌شد؛ عدم وجود زمان استاندارد با `24.0` ساعت جعلی پر می‌شد؛ `self_loop` حذف می‌شد؛ پارتیشن `__ALL__` فاقد `process_field` بود؛ گراف بیش از ۱۰ گام یال‌های واقعی را از دست می‌داد؛ امتیاز گلوگاه شش‌بعدی و ۴ سطح تحلیل سازمانی (فرد با مقایسه هم‌رده پست، پست، دفتر، معاونت) و ۱۴ کنترل کیفیت داده و تراکنش اتمی `warehouse.merge` کامل نبودند؛ و باگ‌های CLS alias در `assignee_role` و فیلتر `search` / `view_raw_records` وجود داشت.

### ۱.۲ پس از ارتقا (وضعیت فعلی شاخه)
- **قرارداد واحد SQL Pushdown در DuckDB (`backend/app/engines/process_contract.py`):**
  - نگاشت ۱۴ ستون کانونیک فارسی/انگلیسی + پیشنهاد توضیح‌پذیر (`suggest_canonical_mapping` با `confidence`, `candidates`, `conflicts`, `is_confirmed`, `requires_confirmation`).
  - حفظ دقت خام (`*_raw`) و تبدیل واحد صریح؛ حذف کامل جایگزینی `24.0` (`sla_hours = None`, `sla_breach_pct = None`, `bottleneck_categories["sla_breach"] = None` در نبود زمان استاندارد مثبت معتبر و بازنرمال‌سازی وزن‌ها).
  - وضعیت سه‌گانه (`finished` / `in_progress` / `unknown`) + `multi_active` + تفکیک تکمیل گام از تکمیل کل پرونده (`completion_rule`, `terminal_steps`, `finished_objects_is_estimated`).
  - رصد هم‌زمان **Event-based** و **Object-based** (میانگین، میانه، P90، P95، کمینه، بیشینه، مجموع، انحراف از استاندارد، % خارج از استاندارد) برای ۱۰۰٪ رکوردها.
  - حفظ کامل `self_loop`، تشخیص `backward` و `revisit`، `share_pct` و `transition_type` روی تمام یال‌ها (از جمله fallback بدون `object_id`)، مقایسه شاخه شرطی (`conditional_paths.branch_comparisons`) و FPY سخت‌گیرانه.
  - بهینه‌سازی کارایی جلالی با lazy CTEs (`need_ord_ts`, `ev_base_ts_cte`, `ev_epi_cte`, `obj_sum_branch_cte`) و پیش‌تجمیع روزانه `_epi_day` در `q_epi` (کاهش زمان `q_epi` از `20,453.5ms` به `99.8ms` در ۳۰۰هزار ردیف).
- **انطباق مدل طراحی‌شده با واقعیت (`process_mining_v13.py` & `/api/v1/processes/*`):** `designed_vs_actual` بر پایه `stable_step_id` با گزارش `mapping_ambiguities` و پرچم `is_stale` روی اسنپ‌شات‌ها پس از ETL افزایشی.
- **قابلیت اطمینان انبار و ETL (`warehouse.py` & `etl_engine.py`):** تراکنش اتمی `BEGIN TRANSACTION` / `ROLLBACK` در `merge_table`، محاسبه typed `max_cursor`، حذف صفر ردیف تکراری روی اجرای مجدد idempotent، و ابطال خودکار `SmartCache`.
- **امنیت سخت‌گیرانه (RBAC/CLS/RLS/Tenant):** بستن explicit-deny `view_raw_records` (اجازه ویجت تجمعی ۲۰۰ و مسدودسازی `/cases`، `/bpmn-drill`، `/bpmn-drill/export` و سانسور `cases_preview` با `raw_records_redacted=True`)، حذف نشت search-oracle روی ستون‌های CLS-denied، ایزوله‌سازی کش بر اساس نقش/محدوده امنیتی کاربر، محدودسازی `limit <= 500`، ایمنی SQLi و ایزوله‌سازی کامل tenant (HTTP `404` بین سازمان‌ها).
- **رابط کاربری فاز ۲ (`frontend/`):** `BpmnProcessViewer.tsx` (هیت‌مپ ۷ معیار، تغییر متریک لبه/گره، Undo و نشانگر تغییرات ذخیره‌نشده، Trace روی `object_id`، Provenance، نگاشت ۱۴ ستونه و SLA قابل null)، `BpmnMining18Panel.tsx` (`is_stale` و `designed_vs_actual`) و `process-intelligence/page.tsx` (۱۴ نقش کانونیک، Event vs Object KPI، گلوگاه ۶بعدی، سازمانی ۴سطحی و شاخه‌های شرطی).

---

## ۲. ماتریس تکمیل شکاف‌ها (Gap Matrix)

| شناسه | حوزه | وضعیت پس از ارتقا | فایل‌های کلیدی پیاده‌سازی و آزمون |
|---|---|---|---|
| **G-01** | نگاشت ۱۴ ستون کانونیک و تایید صریح | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `BpmnProcessViewer.tsx`, `process-intelligence/page.tsx`, `ai_engine.py` |
| **G-02** | زمان واقعی، استاندارد قابل null و واحد/دقت خام | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `bpmn_analytics.py`, `bpmnParser.ts` |
| **G-03** | وضعیت سه‌گانه (`خاتمه یافته`/`درگردش`/`نامشخص`) و تکمیل کل | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `bpmn_analytics.py`, `process_intelligence.py`, `bpmnParser.ts` |
| **G-04** | ترتیب زمانی، جلالی، `id` صعودی و یکتایی در `__ALL__` | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `process_intelligence.py` |
| **G-05** | KPIهای Event-based و Object-based کامل (۱۰۰٪ ردیف‌ها) | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `bpmn_analytics.py`, `process_mining_v13.py` |
| **G-06** | حفظ `self_loop`/`backward`/`revisit`، `share_pct`، FPY، انطباق `designed_vs_actual` | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `bpmn_analytics.py`, `process_mining_v13.py`, `processes.py` |
| **G-07** | گلوگاه ۶بعدی قابل پیکربندی با وزن‌دهی مجدد بدون SLA و tie-break قطعی | **تکمیل و راستی‌آزمایی‌شده** | `bottleneck_rules.py`, `process_contract.py`, `bpmn_analytics.py` |
| **G-08** | تحلیل سازمانی ۴سطحی + مقایسه هم‌رده `پست سازمانی` + چرخه عمر `object_id` | **تکمیل و راستی‌آزمایی‌شده** | `process_contract.py`, `bpmn_analytics.py`, `process_intelligence.py` |
| **G-09** | ویجت BPMN تعاملی >۱۰ گام، هیت‌مپ ۷ معیار، Undo، Trace و Provenance | **تکمیل و راستی‌آزمایی‌شده** | `bi.ts`, `bpmnParser.ts`, `BpmnProcessViewer.tsx`, `BpmnMining18Panel.tsx`, `process-intelligence/page.tsx`, `vercelDemoApi.ts` |
| **G-10** | ۱۴ کنترل کیفیت داده، ETL افزایشی ایمن، تراکنش اتمی `warehouse.merge` و ابطال کش | **تکمیل و راستی‌آزمایی‌شده** | `warehouse.py`, `etl_engine.py`, `models/etl.py`, `api/etl.py`, `process_contract.py` |
| **G-11** | امنیت RBAC/RLS/CLS/Tenant/IDOR/SQLi و بنچمارک تا ۱M ردیف جلالی | **تکمیل و راستی‌آزمایی‌شده** | `api/process_intelligence.py`, `engines/process_intelligence.py`, `api/dashboards.py`, `test_bpmn_pi_semantic_contract.py` |

---

## ۳. نتایج واقعی راستی‌آزمایی و آزمون‌ها (Categories A–E + CI)

### دسته A — آزمون‌های صحت ریاضی و قرارداد معنایی (Python Ground Truth vs DuckDB SQL)
- **نتیجه:** **Pass (`3/3` تست جامع با >۱۰۰ گزاره دقیق در `backend/tests/test_bpmn_pi_semantic_contract.py`)**
- **جزئیات تاییدشده:**
  - برابری ۱۰۰٪ خروجی SQL DuckDB و مرجع مستقل پایتون در `overall_metrics`, هر ۴ گام × ۱۰ متریک، هر ۶ دسته `bottleneck_categories`، `data_quality`، `ordering_report`، یال‌های `backward`/`self_loop` و `transitions.share_pct`/`transition_type`.
  - تحلیل سازمانی ۴سطحی + یکسان‌سازی ی/ک عربی و فارسی (`علی رضايى` ≡ `علی رضایی`).
  - پارتیشن ترکیبی `process::object_id` در حالت `__ALL__` (شناسایی دقیق `7` پرونده یکتا حتی با شناسه تکراری بین فرایندها).
  - تطبیق `GET /api/v1/processes/{id}` و `designed_vs_actual` با کلید `stable_step_id` و `mapping_ambiguities`.
  - عدم وجود SLA: مقدار واقعی `None` برای `sla_breach_pct` و `bottleneck_categories["sla_breach"]` (هرگز `24.0` جعل نمی‌شود).

### دسته B — داده واقعی محرمانه سازمانی (۳۰۰+ هزار رکورد فارسی/جلالی)
- **وضعیت:** **`Not Verified / Blocked` در محیط Sandbox**
- **دلیل:** فایل داده واقعی محرمانه و اتصال پایگاه داده سازمانی در محیط Sandbox قرار ندارد و دسترسی برون‌مرزی صرفاً محدود به رجیستری‌های کد است. هیچ داده مصنوعی جایگزین داده واقعی گزارش نمی‌شود.
- **ابزار آماده اجرا در محیط مجاز مشتری (Zero-Leakage):**
  - اسکریپت `backend/scripts/verify_confidential_300k_process_log.py` روی فایل‌های محلی CSV / XLSX / Parquet بدون چاپ PII/نام‌های واقعی، `suggest_canonical_mapping` و `compute_event_object_trace_analytics` را در برابر محاسبه‌گر مرجع پایتون روی ۱۰ متریک اصلی راستی‌آزمایی می‌کند.

### دسته C — ETL افزایشی، پایداری کش و اتمی بودن انبار داده
- **نتیجه:** **Pass (تاییدشده در `test_bpmn_pi_semantic_contract.py`)**
- بارگذاری پایه `1000` ردیف + رشد افزایشی `+3000` ردیف روزانه، به‌روزرسانی دقیق typed cursor در `EtlCheckpoint.last_cursor_value`، **۰ ردیف تکراری** روی اجرای مجدد idempotent، ابطال کامل `SmartCache` و پرچم `is_stale=True` روی اسنپ‌شات فرآیند کاوش‌شده.
- تایید بازگشت کامل (`ROLLBACK`) تراکنش در `DuckDBWarehouse.merge_table` هنگام وقوع خطا بدون تغییر حالت جدول هدف.

### دسته D — Frontend Typecheck / Build / Live Full-Stack E2E / Desktop Gateway
- **وضعیت جزئی:** **HTTP Full-Stack & Desktop Gateway & Contract Builds = `Pass` | Visual Headless Chromium Pixel Rendering = `Blocked`**
- **موارد تاییدشده پس از آخرین ویرایش کد:**
  1. `npx --prefix frontend tsc --noEmit` + `npm --prefix frontend run lint` + `npm --prefix frontend run build` (Next.js `16.4.6` Turbopack، ۱۷ مسیر App Router): **Pass**.
  2. `NEXT_OUTPUT_MODE=standalone NEXT_DISABLE_BUILD_REWRITES=1 npm run build` + `backend/.venv/bin/python winsetup/tests/test_desktop_security_e2e.py`: **Pass (`exit 0`)** — شامل تایید `web_gateway.mjs` + FastAPI + داشبورد ۸-ویجتی BPMN و ایزوله‌سازی `BI_DATA_DIR` و سیاست‌های امنیت تولید.
  3. **آزمون زنده Full-Stack Next.js -> FastAPI -> DuckDB (پس از رفع خطای fallback `share_pct`/`transition_type` در `bpmn_analytics.py`):**
     - تمام مسیرهای UI (`/dashboards`, `/process-intelligence`, `/process-studio`, `/etl`) با HTTP `200` بدون خطای SSR سرو شدند.
     - اجرای زنده ویجت BPMN روی داده Seed (۶ گام، ۵ انتقال)، `POST /bpmn-drill`، ذخیره و بازنشانی `PUT /bpmn-layout`، `POST /process-intelligence/datasets/{id}/analyze` (`finished_objects_is_estimated=True`, `org_posts`) و `POST /processes/{id}/analyze` (`designed_vs_actual`) با موفقیت کامل عبور کردند.
  4. **آزمون قرارداد TypeScript برای `frontend/src/lib/bpmnParser.ts`:** تایید هر ۷ معیار هیت‌مپ (`avg_wait`, `p90_wait`, `max_wait`, `pending_count`, `rework_rate`, `sla_breach_pct`, `bottleneck_score`)، حفظ یال `self_loop` و عدم جعل SLA (`null`).
- **مورد مسدودشده (Blocked):** در Sandbox هیچ باینری مرورگر (`chromium`/`chrome`/`firefox`/`webkit`) یا بسته `playwright` نصب نیست و CDN دانلود Playwright خارج از فهرست مجاز دسترسی شبکه است؛ بنابراین رندر پیکسلی مرورگر واقعی به‌صورت صادقانه **`Blocked`** ثبت می‌شود.

### دسته E — امنیت (RBAC / RLS / CLS / Tenant IDOR / SQLi / Pagination) و رگرسیون کامل
- **رگرسیون کامل Backend پس از تمام بهینه‌سازی‌ها و اصلاح نهایی `bpmn_analytics.py`:** `backend/.venv/bin/pytest -q backend/tests/` -> **`86 passed`** (شامل `83` تست پایه + `3` تست قرارداد و امنیت فاز ۲).
- **گیت‌های CI و مهاجرت پایگاه داده (همگی `exit 0`):**
  - `alembic upgrade head` (`-> 0010_session_idle_and_error_logs`) و `alembic check` روی پایگاه داده تمیز `/tmp`: **Pass**.
  - `pip-audit -r backend/requirements.txt`: **`0` آسیب‌پذیری شناخته‌شده** (`No known vulnerabilities found`). *(یادداشت محیطی: ابزار `pip-audit` بدون `-r` صرفاً به `setuptools 66.1.1` پایه محیط virtualenv اشاره می‌کند که در `requirements.txt` نیست؛ گیت CI با `-r requirements.txt` کاملاً تمیز است.)*
  - `bandit -r backend/app -lll -q` و `bandit -r backend/app -ll -s B608 -q`: **`0` یافته** (`0 issues`).
  - `npm --prefix frontend audit --omit=dev`: **`0` آسیب‌پذیری**.
- **کنترل‌های منفی تاییدشده در `test_bpmn_pi_semantic_contract.py`:**
  - `403` برای `report_viewer` در تغییر نگاشت، قواعد گلوگاه، چیدمان BPMN، `/bpmn-drill` و `/bpmn-drill/export`.
  - ماسک CLS (`assignee_name` مخفی برای viewer و نمایش `"علی رضایی"` برای admin) + کش مجزا بر اساس نقش (`use_cache=True`).
  - عدم نمایش ستون مخفی `office_name` در CLS و نبود نشت search-oracle (`search="علی رضایی"` -> `0` نتیجه در برابر `6` نتیجه فیلترنشده).
  - اعمال explicit-deny `view_raw_records`: اجازه ویجت تجمعی (`200`) و مسدودسازی `/cases` (`403`) و سانسور `cases_preview` (`raw_records_redacted=True`) برای `data_analyst`.
  - محدودیت `limit=999999 -> <=500`، مصونیت SQLi در `bpmn_field_overrides` و پاسخ `404` در دسترسی بین سازمانی (Org B IDOR).

---

## ۴. نتایج بنچمارک چندمقیاسی با تاریخ جلالی و حلقه بازگشت (`compute_event_object_trace_analytics`)

آزمون روی DuckDB با رشته‌های تاریخ جلالی کامل و ۸٪ حلقه بازگشت و حافظه RSS فرآیند:

| مقیاس ردیف | تعداد `object_id` یکتا | زمان بارگذاری (`load_ms`) | زمان تحلیل پیش از بهینه‌سازی (`ms`) | زمان تحلیل پس از بهینه‌سازی `_epi_day` و `obj_sum_branch_cte` (`ms`) | بهبود کارایی | اوج مصرف حافظه (`peak_rss_mb`) |
|---:|---:|---:|---:|---:|---:|---:|
| **300,000** | 75,000 | 318.3 ms | 30,023.2 ms | **9,631.7 ms** (`9.63s`) | **~3.1x سریع‌تر** | 702.5 MB |
| **400,000** | 100,000 | 418.1 ms | 39,974.8 ms | **12,567.6 ms** (`12.57s`) | **~3.2x سریع‌تر** | 1,029.6 MB |
| **1,000,000** | 250,000 | 967.5 ms | 89,323.7 ms | **29,988.5 ms** (`29.99s`) | **~3.0x سریع‌تر** | 1,823.3 MB |

---

## ۵. راهنمای عملیاتی: استقرار، بازگشت‌پذیری (Rollback)، تایید نگاشت ستون‌ها و کاربری

### ۵.۱ گام‌های استقرار (Rollout)
1. اجرای `python -m app.db_migrate` (یا `alembic upgrade head` && `alembic check` تا `0010_session_idle_and_error_logs`).
2. راه‌اندازی سرویس Backend (`uvicorn app.main:app` یا `winsetup`) و Frontend (`npm run build && npm run start`).
3. برای دیتاست‌های ۳۰+ هزار تا ۱+ میلیون ردیف، اطمینان از فعال بودن `ETL incremental` یا `cdc_hash` روی ستون زمان یا `id` و ثبت `EtlCheckpoint`.
4. (در محیط واقعی مشتری) اجرای اسکریپت راستی‌آزمایی محلی دسته B بدون نشت داده:
   ```bash
   backend/.venv/bin/python backend/scripts/verify_confidential_300k_process_log.py /path/to/real_log.parquet
   ```

### ۵.۲ برنامه بازگشت‌پذیری (Non-Destructive Rollback)
- تغییرات فاز ۲ روی مدل داده DuckDB و منطق تحلیلی بدون تخریب جداول عملیاتی اعمال شده است و **نیاز به حذف داده یا اسکیما ندارد**.
- در صورت نیاز به بازگشت فوری:
  1. بازگشت کد به تگ/کامیت پایه `c0df28b` (`git checkout c0df28b` روی محیط استقرار).
  2. ابطال کش‌های تحلیلی درون‌حافظه یا ریستارت سرویس FastAPI (تمامی قراردادها backward-compatible هستند).
  3. مهاجرت‌های SQLite/PostgreSQL در `0010` بدون تغییر ماندند و نیاز به `alembic downgrade` نیست.

### ۵.۳ راهنمای تایید نگاشت ستون‌ها (Column Mapping Confirmation)
1. در صفحه **Process Intelligence** یا مودال **تنظیمات نگاشت** ویجت **BPMN داشبورد**:
   - سیستم با `suggest_canonical_mapping` ۱۴ نقش کانونیک را با امتیاز اطمینان (`confidence`) و فهرست کاندیداها و تعارض‌ها (`conflicts`) پیشنهاد می‌دهد.
   - برای داده‌های فارسی با ستون‌های ترکیبی یا غیررسمی، نقش‌های کلیدی (`object_id`, `step_name`, `entered_at`, `exited_at`, `wait_duration`, `standard_duration`, `status`, `assignee`, `org_post`, `office`, `deputy`, `process_name`) را بررسی و در صورت لزوم اصلاح کرده و دکمه **«تایید نگاشت»** (`POST /api/v1/process-intelligence/datasets/{id}/mapping`) را بزنید تا `is_confirmed = true` ذخیره شود.
   - اگر ستون زمان استاندارد موجود نیست، آن را **خالی** بگذارید؛ سیستم مقدار عددی `null` نگه می‌دارد و وزن SLA را بین ابعاد دیگر گلوگاه توزیع می‌کند.

### ۵.۴ راهنمای سریع کاربری (Persian Operator Quick Guide)
- **داشبوردهای BPMN:**
  - روی نوار بالای ویجت، نوع معیار رنگ هیت‌مپ را بین **۷ شاخص** (`میانگین انتظار`, `P90 انتظار`, `حداکثر انتظار`, `درگردش`, `نرخ بازگشت`, `نقض استاندارد`, `امتیاز گلوگاه`) جابه‌جا کنید؛ برای ردیابی یک پرونده خاص مقدار `object_id` را در کادر Trace وارد کنید؛ گره‌ها را بکشید و در صورت جابه‌جایی از **Undo** یا **ذخیره چیدمان** استفاده کنید؛ و روی گره یا یال (عادی / بازگشت / خودحلقه) برای Drill-Down کلیک کنید.
- **صفحه Process Intelligence (`/process-intelligence`):**
  - به تفکیک **رویدادمحور (Event-based)** و **پرونده‌محور (Object-based)**، **FPY سخت‌گیرانه**، **۶ دسته گلوگاه**، **۴ سطح سازمانی** (فرد در مقایسه با میانگین هم‌رده‌های پست سازمانی، پست، دفتر و معاونت)، **شاخه‌های شرطی** و **۱۴ شاخص کیفیت داده** تحلیل را مشاهده و فایل خروجی ایمن تهیه کنید.
- **طراحی و کاوش نسخه فرآیند (`/process-studio` / ۱۸ KPI):**
  - در پنل کاوش ۱۸ شاخص، مقایسه **مدل طراحی‌شده در برابر اجرای واقعی** (`designed_vs_actual`) را ببینید؛ در صورت بارگذاری ETL جدید، بنر **`is_stale`** به شما اطلاع می‌دهد تا بازتحلیل را اجرا کنید.
