# ماتریس جامع وضعیت نهایی و بررسی شکاف‌ها (Gap Matrix) — ماژول ارزیابی عملکرد

این سند تک‌تک بندها و زیربندهای هر دو پرامپت را به صورت **ردیف مجزا** با وضعیت نهایی پس از پیاده‌سازی، تست‌های تطابق، امنیت، بنچمارک ۳۰۰٬۰۰۰ ردیفی و بررسی سرور زنده ثبت می‌کند.

**کلید وضعیت‌ها:** `پیاده‌سازی و آزموده‌شده` | `پیاده‌سازی‌شده با شاهد ناکافی` | `ناقص` | `خراب` | `وجود ندارد` | `مسدود` | `نامرتبط با دلیل`

---

## بخش الف — نیازمندی‌های پرامپت اصلی (§۱ تا §۱۸)

| ردیف | مرجع بند | عنوان نیازمندی | وضعیت نهایی | شواهد واقعی (فایل / DB / تست) |
|---|---|---|---|---|
| 1 | §1 | جایگاه ماژول و منوی «ارزیابی عملکرد» در سایدبار RTL با زیرمنوهای نقش‌محور | `پیاده‌سازی و آزموده‌شده` | `frontend/src/components/layout/AppShell.tsx`, `frontend/src/lib/i18n.ts`؛ تست زنده ۸ مسیر از روی پروکسی Next.js `200 OK` |
| 2 | §1.1 | زیرمنوی ۱: «عملکرد فرد» (`/performance-evaluation/individual`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/individual/page.tsx`, `POST /api/v1/performance-evaluation/individual` |
| 3 | §1.2 | زیرمنوی ۲: «عملکرد دفتر» (`/performance-evaluation/office`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/office/page.tsx`, `POST /api/v1/performance-evaluation/office` |
| 4 | §1.3 | زیرمنوی ۳: «عملکرد معاونت» (`/performance-evaluation/deputy`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/deputy/page.tsx`, `POST /api/v1/performance-evaluation/deputy`، دیتاست ۳-معاونتی `wh_perf_eval_events` |
| 5 | §1.4 | زیرمنوی ۴: «مقایسه عملکرد» (`/performance-evaluation/compare`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/compare/page.tsx`, `POST /api/v1/performance-evaluation/compare` |
| 6 | §1.5 | زیرمنوی ۵: «گلوگاه‌ها و پرونده‌های معوق» (`/performance-evaluation/bottlenecks`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/bottlenecks/page.tsx`, `POST /api/v1/performance-evaluation/bottlenecks` |
| 7 | §1.6 | زیرمنوی ۶: «گزارش هوشمند مدیریتی» (`/performance-evaluation/executive`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/executive/page.tsx`, `POST /api/v1/performance-evaluation/executive-report` |
| 8 | §1.7 | زیرمنوی ۷: «تنظیمات و بازنگری» (`/performance-evaluation/settings`) | `پیاده‌سازی و آزموده‌شده` | `frontend/src/app/performance-evaluation/settings/page.tsx`, مدل `PerfEvalConfigVersion`، `GET/PUT /settings` |
| 9 | §2 | قرارداد ۱۳+۱ فیلد داده (Canonical Mapping + نگاشت کاربر) | `پیاده‌سازی و آزموده‌شده` | `resolve_perf_field_mapping` + `suggest_canonical_mapping` + تب «نگاشت ۱۴ ستون متعارف» در `settings/page.tsx` |
| 10 | §3 | قواعد پاک‌سازی و صحت محاسبه (کاراکتر فارسی، صفر/منفی SLA، پارس جلالی، یکتایی `object_id` در هر فرایند، حفظ NULL) | `پیاده‌سازی و آزموده‌شده` | `process_contract.py`, تایمزون `Asia/Tehran` + `build_jalali_lookup_rows`؛ تست مرزی نیمه‌شب تهران در `test_time_basis_modes_tehran_boundary_and_missing_exited_at` |
| 11 | §4.1 | نوار فیلتر یکپارچه و آبشاری ۸ سطحی | `پیاده‌سازی و آزموده‌شده` | `frontend/src/components/perf-eval/PerfFilterBar.tsx`, `POST /filter-options`، بازنشانی و قفل نقش |
| 12 | §4.2 | قابلیت انتخاب نوع تاریخ مبنا (`time_basis` ۴ حالته) | `پیاده‌سازی و آزموده‌شده` | ۴ حالت `entered_at`, `exited_at`, `event_time`, `case_closed_at` + خطای `400` شفاف در نبود `exited_at` روی `wh_process_bpmn_events` |
| 13 | §4.3 | ذخیره تنظیمات و چیدمان شخصی + Preset فیلترها | `پیاده‌سازی و آزموده‌شده` | مدل `PerfEvalSavedPreset`, اندپوینت‌های `/presets`، تست `test_exports_appeals_presets_and_audit_trail` |
| 14 | §5 | داشبورد عملکرد فرد (۱۲ کارت + ۱۰ نمودار + جدول ۱۰ ستونی + ردیابی به پرونده) | `پیاده‌سازی و آزموده‌شده` | `get_individual_dashboard`, تست تطابق مستقیم با پایتون خالص در `test_independent_python_parity_individual_office_deputy` |
| 15 | §6 | داشبورد عملکرد دفتر (۱۰ کارت + ۱۰ نمودار + ماتریس کارکنان + شاخص تعادل بار Gini) | `پیاده‌سازی و آزموده‌شده` | `get_office_dashboard`, `compute_gini_and_imbalance`, تست تطابق پایتون خالص و تجمیع وزن‌دار حجم |
| 16 | §7 | داشبورد عملکرد معاونت (۱۰ کارت + ۱۰ نمودار + سهم تاخیر + جدول دفاتر) | `پیاده‌سازی و آزموده‌شده` | `get_deputy_dashboard`, تست جمع سهم تاخیر = ۱۰۰٪، کلیک به داشبورد دفتر |
| 17 | §8 | ماژول مقایسه عملکرد (۷ سناریو، ۷ معیار، نمودار راداری، قانون سازگاری) | `پیاده‌سازی و آزموده‌شده` | `get_comparison_analytics`, `evaluate_comparability`، تست سناریوهای هم‌سنخ/ناهم‌سنخ |
| 18 | §9 | موتور امتیازدهی ۰ تا ۱۰۰ (۵ مؤلفه قابل تنظیم، بازنرمال‌سازی، کنترل حجم نمونه، تجمیع حجمی، نسخه مدل) | `پیاده‌سازی و آزموده‌شده` | `compute_composite_score`, `PerfEvalConfigVersion` (نسخه v1 در DB و v2+ با AuditLog) |
| 19 | §10 | تحلیل هوشمند و تولید گزارش مدیریتی (قواعد قطعی ۴گانه، استناد عددی، عدم توهم) | `پیاده‌سازی و آزموده‌شده` | `generate_smart_executive_signals`, `PerfEvalAlertRule`, `PerfEvalAlertState` |
| 20 | §11 | بخش پرونده‌های معوق و گلوگاه‌ها (۴+۱ سطل، کلیک‌پذیری، زمان سپری‌شده تقویمی/کاری) | `پیاده‌سازی و آزموده‌شده` | `get_bottlenecks_and_overdue`, `compute_working_hours_between` (تست تعطیلات نوروز و پنجشنبه/جمعه در `test_working_calendar_shift_and_holiday_exclusion`) |
| 21 | §12 | کنترل کیفیت داده و گزارش محدودیت‌ها (نوار شفافیت + تاریخچه انتساب) | `پیاده‌سازی و آزموده‌شده` | `compute_perf_data_quality`, بنر کیفیت داده و محدودیت انتساب در `PerfFilterBar.tsx` |
| 22 | §13 | الزامات UI/UX RTL، فونت Vazirmatn، جدول حرفه‌ای، تبدیل آنی نمودار، ۶ وضعیت ویجت، Tooltip فرمول | `پیاده‌سازی و آزموده‌شده` | `PerfWidgetCard.tsx` (۶ وضعیت + Chart Switcher + Formula Popover), `PerfKpiCard.tsx`, `PerfEChart.tsx` |
| 23 | §14 | خروجی Excel (چندشیت + فرمول/اعداد واقعی + RTL)، PDF فارسی و نسخه چاپی + ثبت فیلترها | `پیاده‌سازی و آزموده‌شده` | `backend/app/core/persian_pdf.py` (`BiPersianSans` + Reshaper/RTL), `export_engine.py`, `@media print`, تست بازگشایی `openpyxl` و `%PDF-` |
| 24 | §15 | دسترسی ۵ نقش، کنترل سرور، IDOR، کلید کش ایزوله، `no-store`، Audit Log، و `k-anonymity` | `پیاده‌سازی و آزموده‌شده` | `resolve_user_perf_scope`, `_apply_scope_where`, `test_rbac_idor_cache_isolation_and_no_store_headers`, `test_k_anonymity_comparability_and_org_attribution_history` |
| 25 | §16 | ردیابی و ممیزی محاسبات (ردیابی عددی هر کارت تا ردیف خام و Audit Trail) | `پیاده‌سازی و آزموده‌شده` | `get_drill_records`, `PerfDrillDrawer.tsx`, ثبت کامل `perf_eval_*` در `AuditLog` |
| 26 | §17 | کارایی در مقیاس ۳۰۰٬۰۰۰+ ردیف (جدول خلاصه `perf_mv_*`، کش، پیجینیشن) | `پیاده‌سازی و آزموده‌شده (داده مصنوعی 300k)` / `مسدود (داده خصوصی کارفرما)` | `scripts/benchmark_perf_eval_300k.py`: ساخت ۳۰۰٬۰۰۰ ردیف + `perf_mv_*` (`2.28s`), پاسخ Cold `154ms` (فرد) / `256ms` (دفتر) / `34ms` (Drill)، کش گرم `23-28ms`. دیتاست واقعی کارفرما در مخزن نیست (`مسدود`). |

---

## بخش ب — الزامات پرامپت تکمیلی (اولویت‌های ۱ تا ۱۶)

| ردیف | اولویت | عنوان الزام تکمیلی | وضعیت نهایی | شواهد |
|---|---|---|---|---|
| 27 | ۱ | اسناد ابهامات، Data Dictionary، قرارداد انتساب، Metric Dictionary و RBAC پیش از کد | `پیاده‌سازی و آزموده‌شده` | `docs/16`، `17`، `18` و `19` |
| 28 | ۲ | تعریف دقیق «محدودیت انتساب تاریخی» بدون ادعای جعلی + جدول تاریخچه انتساب | `پیاده‌سازی و آزموده‌شده` | `PerfEvalOrgAssignment` + `GET/POST/DELETE /org-assignments` + تست تغییر دفتر در بازه تاریخی |
| 29 | ۳ | تفکیک دقیق فعالیت / پرونده یکتا / خاتمه‌یافته / درگردش در سطوح و چنددوره‌ای | `پیاده‌سازی و آزموده‌شده` | `process_case_key` در کل تاریخچه و تایید Parity در `test_independent_python_parity_individual_office_deputy` |
| 30 | ۴ | انتساب زمانی واقعی با `time_basis` واحد در کل صفحه + رفتار نبود `exited_at` | `پیاده‌سازی و آزموده‌شده` | سوئیچ ۴ حالته + تست `400` روی `wh_process_bpmn_events` |
| 31 | ۵ | تفکیک «زمان انتظار واقعی» از کار مفید و ساعات کاری/تقویمی | `پیاده‌سازی و آزموده‌شده` | جدول معوق دارای هر دو ستون «توقف تقویمی» و «توقف کاری شیفت ایران» |
| 32 | ۶ | بازنگری انسانی (`PerfEvalAppeal`)، سطح اطمینان و `Comparability Guard` | `پیاده‌سازی و آزموده‌شده` | `PerfEvalAppeal` CRUD + داوری مدیران + `AuditLog` |
| 33 | ۷ | کنترل هم‌گروهی `k-anonymity`، سرکوب گروه‌های کوچک، امنیت خروجی و کش ایزوله | `پیاده‌سازی و آزموده‌شده` | `k_anonymity_min >= 3`, تست بالا بردن آستانه به ۲۰ و تایید سرکوب |
| 34 | ۸–۹ | جدول خلاصه DuckDB برای ۳۰۰k+ ردیف، پیجینیشن، بنچمارک | `پیاده‌سازی و آزموده‌شده` | `perf_mv_*` با ابطال بر پایه نسخه دیتاست/تنظیمات/انتساب + بنچمارک `300k` |
| 35 | ۱۰ | تحلیل ریشه‌ای، اولویت‌بندی معوق، جلوگیری از تکرار توصیه و شفافیت شواهد | `پیاده‌سازی و آزموده‌شده` | `generate_smart_executive_signals` + `PerfEvalAlertState` |
| 36 | ۱۱ | راهنمای متریک درون‌برنامه‌ای (Hover/Modal فرمول و محدودیت) + تعامل فیلتر | `پیاده‌سازی و آزموده‌شده` | `METRIC_CATALOG` در API + دکمه‌های `(؟)` در `PerfKpiCard` و `PerfWidgetCard` |
| 37 | ۱۲–۱۶ | PDF فارسی واقعی، Excel چندشیت، تست مرجع، تست امنیت، E2E زنده و گزارش شفاف | `پیاده‌سازی و آزموده‌شده` | ۹۶/۹۶ تست Pytest سبز، ۲۵/۲۵ مسیر بیلد Next.js بدون خطا، ۸/۸ مسیر و پروکسی زنده `200 OK` |

---

## موارد مسدود / تاییدنشده (صادقانه)
- **فایل واقعی ۳۰۰٬۰۰۰ ردیفی کارفرما:** در مخزن و دیتاست‌های محیط آزمایش موجود نیست؛ بنابراین رفتار و سرعت روی فایل واقعی کارفرما `مسدود / تاییدنشده` اعلام می‌شود و به جای آن با دیتاست نمونه چندمعاونتی ۳۳۸-رویدادی و دیتاست مصنوعی ۳۰۰٬۰۰۰-رویدادی (`scripts/benchmark_perf_eval_300k.py`) کامل راستی‌آزمایی شده است.
- **حذف یا نبود `exited_at` و `deputy` در دیتاست‌های غیرکامل:** روی دیتاست قدیمی `wh_process_bpmn_events` به‌صورت شفاف و با ردِ امن `time_basis=exited_at` و اعلان محدودیت در نوار کیفیت داده راستی‌آزمایی شد.
