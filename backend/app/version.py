"""Centralized Semantic Versioning & Release Continuity Metadata for مدیریت داشبوردهای سازمان."""

APP_NAME = "مدیریت داشبوردهای سازمان"
APP_VERSION = "2.0.0"
PREVIOUS_VERSION = "1.5.0"
API_VERSION = "2.0.0"
RELEASE_DATE = "2026-11-16"
SCHEMA_HEAD_TARGET = "0013_enterprise_v2_comprehensive"

RELEASE_NOTES = [
    {
        "version": "2.0.0",
        "date": "2026-11-16",
        "title_fa": "ارتقای جامع نسخه ۲.۰: چارت سازمانی پویا و RLS سلسله‌مراتبی اجباری، نشست ۱۲۰ دقیقه‌ای قابل تنظیم، جدول سازمانی، فیلتر ترکیبی AND/OR، دریل‌داون واحد تحلیل و بازطراحی هویت «مدیریت داشبوردهای سازمان»",
        "title_en": "Enterprise v2.0 Upgrade: Dynamic Org-Chart & Mandatory Hierarchical RLS, Configurable 120-Min Session Policy, Enterprise Table Engine, Nested AND/OR Composite Filters, Row/Case Drill Grain, Label Overrides, Conditional Visibility & Org Rebrand",
        "breaking_changes": [],
        "migrations": ["0013_enterprise_v2_comprehensive (additive; preserves all existing v1.0–v1.5 data)"],
        "upgrade_notes_fa": "ارتقای کاملاً افزایشی و غیرمخرب از نسخه ۱.۵.۰؛ جداول چارت سازمانی پویا، سیاست امنیتی سازمان و ستون‌های پیکربندی ویجت بدون تغییر در داده‌های قبلی اضافه می‌شوند.",
        "rollback_notes_fa": "بازگشت امن با اجرای `alembic downgrade 0012_performance_evaluation_module` بدون دست‌زدن به داده‌های قبلی.",
        "highlights_fa": [
            "ساختار چارت سازمانی پویا از منبع داده/کوئری SQL با کشف خودکار ستون‌ها، تشخیص حلقه و درخت تعاملی + اعمال اجباری و Fail-Closed محدوده زیرمجموعه (Subtree/Self-Only) در Pre-SQL",
            "مدیریت متمرکز مهلت عدم فعالیت نشست با پیش‌فرض ۱۲۰ دقیقه، آستانه هشدار، و مجوز تمدید قابل تنظیم توسط مدیر سامانه",
            "قرارداد معنایی یکپارچه («خاتمه یافته» / «درگردش») و ترتیب رویداد `row_id` در BPMN، هوش فرآیندی و ارزیابی عملکرد",
            "جدول داده سازمانی با صفحه‌بندی، مرتب‌سازی، جستجو و جمع/میانگین کل در DuckDB + بهینه‌سازی ZoneMap برای دیتاست‌های حجیم (۲۵٬۰۰۰+ ردیف)",
            "فیلتر ترکیبی تو در تو (AND/OR)، تغییر واحد تحلیل در هر سطح Drill-down (سطر / پرونده) با همگام‌سازی خودکار بین‌ویجتی، نمایش شرطی با بازچیدمان هوشمند شبکه، ویرایشگر برچسب‌ها در نمودار و خروجی‌ها و هویت بصری «مدیریت داشبوردهای سازمان»",
        ],
    },
    {
        "version": "1.5.0",
        "date": "2026-11-16",
        "title_fa": "سخت‌سازی سراسری ۹ محور، مرکز متمرکز خطاها، نشست ۵ دقیقه‌ای، ایزوله‌سازی کامل بیننده، و نمایش غیرمخرب نمودارها",
        "title_en": "9-Axis Platform Hardening: Central Error Center, 5-Min Idle Session Expiry, Strict RBAC Route/UI Isolation, Full Data Source/ETL/AD/SOC Pipelines & Non-Destructive Chart Views",
        "breaking_changes": [],
        "migrations": ["0010_session_idle_and_error_logs (additive; preserves all existing v1.0–v1.4 data)"],
        "upgrade_notes_fa": "ارتقای کاملاً افزایشی از نسخه ۱.۴.۰؛ جدول مرکزی لاگ خطاهای سامانه و زمان آخرین فعالیت نشست کاربر بدون تغییر در داده‌های قبلی اضافه می‌شوند.",
        "rollback_notes_fa": "بازگشت امن با اجرای `alembic downgrade 0009_platform_v14_completion` بدون دست‌زدن به داده‌های قبلی.",
        "highlights_fa": [
            "رفع باگ‌های کاوش فرآیند و BPMN: پشتیبانی اعداد فارسی و تاریخ شمسی، نگاشت گام‌های معتبر روی خطاهای نامتقارن، و فیلترهای بازه زمانی، گام و گلوگاه",
            "کانکتورهای کامل منابع داده (MongoDB، REST/GraphQL با محافظ SSRF، نقل‌قول امن SQL) و تبدیل مستقیم جداول به دیتاست آماده مصرف در کل ۷ ماژول سامانه",
            "بازطراحی پردازش لاگ‌های امنیتی برای اکسل، CSV، JSON، Log، تاریخ شمسی، همگام‌سازی Replace، پیش‌نمایش و نگاشت ۱۴ فیلد و اجرای پس‌زمینه تا ۵۰ مگابایت",
            "مرکز متمرکز خطایابی سامانه با شناسه ردیابی یکتا (request_id و error_code) و گزارش خطاهای ۵۰۰ و ErrorBoundary",
            "ایزوله‌سازی دقیق نقش‌ها در منو، گارد صفحات و نوار ابزار داشبورد، دیباگ گام‌به‌گام Active Directory، پیوسته‌سازی ETL با ساخت خودکار دیتاست، فرمت تمیز 1K/1M/1B، ویرایش غیرمخرب داشبورد و مدیریت نشست ۵ دقیقه‌ای عدم فعالیت",
        ],
    },
    {
        "version": "1.4.0",
        "date": "2026-11-16",
        "title_fa": "تکمیل اتصال منابع داده امنیت (۱۴ فیلد)، حالت آنلاین external_db کاوش فرآیند، یکپارچه‌سازی BPMN، فرم‌ها و سخت‌سازی خطایابی",
        "title_en": "14-Field Security Data Source Mapping, Process Mining Online DB Mode, Full BPMN Validation & Studio, Form Lifecycle & Platform Hardening",
        "breaking_changes": [],
        "migrations": ["0009_platform_v14_completion (additive; preserves all existing v1.0–v1.3 data)"],
        "upgrade_notes_fa": "ارتقای کاملاً افزایشی از نسخه ۱.۳.۰؛ جدول اتصالات منابع داده امنیت، نوع بدافزار و تاریخچه ویرایش حاشیه‌نویسی‌های تحلیلی بدون هیچ تغییر مخربی اضافه می‌شوند.",
        "rollback_notes_fa": "بازگشت امن با اجرای `alembic downgrade 0008_enterprise_platform_v13` بدون دست‌زدن به داده‌های قبلی.",
        "highlights_fa": [
            "اتصال چندگانه منابع داده به هوش امنیت (دیتابیس آنلاین با پیش‌نمایش و اکسل/CSV آفلاین) با نگاشت هوشمند و دستی ۱۴ فیلد استاندارد، تفکیک شفاف آنلاین/آفلاین و حذف/بازیابی امن",
            "پیاده‌سازی کامل حالت آنلاین (external_db) در موتور کاوش فرآیند ۱۸ شاخص با استخراج مستقیم و امن SQL خواندنی بدون بازگشت جعلی به داده پیش‌فرض",
            "ارتقای ویرایشگر BPMN با Undo/Redo، ذخیره خودکار، پنل ویژگی‌ها، اعتبارسنجی ساختاری گراف (گره‌های دسترس‌ناپذیر، بن‌بست، گیت‌وی ناقص، حلقه بدون خروج و جریان تکراری) و انتقال مدل نمودار داشبورد به استودیو",
            "تکمیل چرخه فرم‌های پویا شامل حذف امن فرم، جابه‌جایی ترتیب فیلدها، ویرایش ثبت‌های موجود، Lookup مستقیم از دیتابیس آنلاین و جداسازی دسترسی ثبت‌کننده",
            "دامنه سه‌سطحی نمایش اعداد (سراسری کاربر / داشبورد / ویجت) با نمایش عدد دقیق در Tooltip، ErrorBoundary سراسری و هر ویجت و مدیریت صریح کدهای خطا و وضعیت بارگذاری",
        ],
    },
    {
        "version": "1.3.0",
        "date": "2026-11-16",
        "title_fa": "استودیو BPMN 2.0، تبدیل تصویر/PDF به فرآیند، ۱۸ شاخص کاوش، لایه تحلیلی غیرمخرب و فرم‌ساز پویا",
        "title_en": "BPMN 2.0 Designer, Image/PDF-to-BPMN Pipeline, 18-KPI Process Mining, Analytical Annotation Layers & Dynamic Form Builder",
        "breaking_changes": [],
        "migrations": ["0008_enterprise_platform_v13 (additive; preserves all existing data, dashboards, datasets, and users)"],
        "upgrade_notes_fa": "ارتقای کاملاً افزایشی و بدون حذف داده از نسخه ۱.۲.۰؛ ۳۰ جدول جدید BPMN، استخراج تصویر، لایه حاشیه‌نویسی غیرمخرب، فرم‌ساز پویا و تنظیمات کاربر اضافه شده و داده‌های قبلی بدون تغییر حفظ می‌شوند.",
        "rollback_notes_fa": "بازگشت امن با اجرای `alembic downgrade 0007_enterprise_platform_v12` بدون دست‌زدن به داده‌های ۱.۰/۱.۱/۱.۲.",
        "highlights_fa": [
            "طراح تعاملی BPMN 2.0 مبتنی بر bpmn-js با مدل‌های چندنسخه‌ای غیرقابل‌تغییر (Immutable)، مقایسه نسخه (Diff) و خروجی BPMN/SVG",
            "پایپ‌لاین تبدیل تصویر و PDF به BPMN 2.0 با پیش‌پردازش تصویر، OCR دوزبانه، ویرایشگر بازبینی تعاملی و پشتیبانی Vision AI اختیاری",
            "موتور کاوش فرآیند ۱۸ شاخص KPI، تحلیل انطباق با مدل BPMN، فرمول پویای AST گلوگاه، شفافیت شاخص‌های غیرقابل محاسبه و پیشنهادهای بهبود با تایید/رد مدیر",
            "لایه حاشیه‌نویسی و فرضیات تحلیلی غیرمخرب (Raw Data Immutability) با تفکیک همبستگی آماری از علیت تاییدشده و بازگشت تک‌کلیکی",
            "فرم‌ساز پویا با ۲۵ نوع فیلد (کد ملی ایران، تاریخ شمسی، محاسباتی AST و Lookup دیتاست)، قواعد شرطی، کنترل دسترسی مجزای ثبت/مشاهده، همگام‌سازی زنده به دیتاست BI و یکپارچه‌سازی اعتبارسنجی ۲۷+ فرم سامانه",
        ],
    },
    {
        "version": "1.2.0",
        "date": "2026-11-16",
        "title_fa": "ارتقای جامع پلتفرم به هوش تجاری، کاوش فرآیند BPMN، عملیات امنیت و مدیریت دسترسی پیشرفته",
        "title_en": "Enterprise Analytics, Customizable BPMN Bottleneck Studio, Tier 1/2 SOC, Shared Data Sources & Persian RBAC",
        "breaking_changes": [],
        "migrations": ["0007_enterprise_platform_v12 (additive; preserves all existing data, dashboards, datasets, and users)"],
        "upgrade_notes_fa": "ارتقای کاملاً سازگار با نسخه ۱.۱.۰؛ تنها جداول و ستون‌های افزایشی اضافه می‌شوند و داده‌ها، داشبوردها و مجوزهای قبلی بدون تغییر حفظ می‌گردند.",
        "rollback_notes_fa": "بازگشت امن با اجرای `alembic downgrade 0006_process_security_intelligence` بدون حذف جداول هسته‌ای ۱.۰/۱.۱.",
        "highlights_fa": [
            "نسخه‌گذاری یکپارچه، نمایش نسخه در رابط «درباره سامانه» و یادداشت انتشار رسمی",
            "فارسی‌سازی کامل مدیریت کاربران، نقش‌ها، گروه‌ها و ماتریس دسترسی همراه با محافظت از آخرین مدیر فعال، پیش‌نمایش تغییرات و ثبت دلیل در Audit Log",
            "پشتیبانی اکسل چندشیت، انتخاب ستون‌ها، گزارش شمارش معتبر/نامعتبر، تشخیص Outlier و همبستگی ستون‌ها در DuckDB SQL و کارهای ناهمزمان با درصد پیشرفت واقعی",
            "موتور فرمول گلوگاه BPMN با اعتبارسنجی AST، Tooltip تحلیلی ۱۱ شاخصی، Drill-down کامل با Timeline و خروجی اکسل، و تغییر ترتیب گام‌ها با Drag & Drop",
            "داشبورد عملیات امنیت Tier 1 و Tier 2، موتور NLP/Regex فارسی وضعیت لاگ، طبقه‌بندی ۱۵ تهدید، پایش CVE/CVSS و گردش‌کار ۷ مرحله‌ای Incident",
            "زیرساخت مشترک منابع داده با Join چندجدولی، بازطراحی فارسی ویرایشگر ویجت با Tooltip و Undo/Redo، KPIهای سفارشی و دستیار Q&A چنددامنه‌ای",
        ],
    },
    {
        "version": "1.1.0",
        "date": "2026-11-25",
        "title_fa": "موتور SQL-first برای فایل‌های ۴۰۰٬۰۰۰+ ردیفی BPMN، هوش فرآیندی و سخت‌سازی امنیتی Stages 2–4",
        "title_en": "100%-row SQL-first Multi-Process BPMN (400k+ scale), Stage 2–4 Security Hardening & Desktop Packaging",
        "breaking_changes": [],
        "migrations": ["0002_stage3_external_identity_scope .. 0006_process_security_intelligence"],
        "upgrade_notes_fa": "مهاجرت کامل به Alembic، ایزوله‌سازی چندمستأجره، محافظت SSRF/AST و موتور DuckDB سخت‌سازی‌شده.",
        "rollback_notes_fa": "بازگشت مرحله‌ای از طریق revisionهای ۰002 تا 0006 Alembic.",
        "highlights_fa": [
            "تحلیل ۱۰۰٪ ردیف‌های اکسل حجیم بدون برش ۲۵ هزار یا ۱۰۰۰ ردیفی",
            "کشف چندفرآیندی و دریل‌داون کارتابل گام‌های BPMN در DuckDB SQL",
            "سخت‌سازی امنیتی DuckDB، کنترل‌های CSRF/Cookie، ایزوله‌سازی Org و تست‌های E2E دسکتاپ",
        ],
    },
    {
        "version": "1.0.0",
        "date": "2026-11-16",
        "title_fa": "نسخه پایه پلتفرم هوش تجاری نکسوس BI",
        "title_en": "Initial Enterprise Intelligence BI Platform Baseline",
        "breaking_changes": [],
        "migrations": ["0001_initial_baseline"],
        "upgrade_notes_fa": "نسخه اولیه شامل DuckDB Warehouse، ۳۰ نوع نمودار، سازنده داشبورد، ETL و Active Directory.",
        "rollback_notes_fa": "نصب پایه بدون پیش‌نیاز قبلی.",
        "highlights_fa": [
            "انبار داده DuckDB و ۳۰ نوع نمودار تعاملی ECharts و BPMN",
            "مدیریت کاربران، Active Directory، RLS/CLS و خروجی گزارش",
        ],
    },
]
