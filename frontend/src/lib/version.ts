export const APP_VERSION = "2.1.0";
export const PREVIOUS_VERSION = "2.0.0";
export const RELEASE_DATE = "2026-11-16";
export const SCHEMA_VERSION = "0013_enterprise_v2_comprehensive";

export interface ReleaseNoteEntry {
  version: string;
  date: string;
  titleFa: string;
  titleEn: string;
  migrations: string[];
  breakingChanges: string[];
  upgradeNotesFa: string;
  rollbackNotesFa: string;
  highlightsFa: string[];
}

export const RELEASE_NOTES: ReleaseNoteEntry[] = [
  {
    version: "2.1.0",
    date: "2026-11-16",
    titleFa: "نسخه ۲.۱: جدول سازمانی سه‌دانه و گروه‌بندی چندسطحی، پیش‌نمایش و سیاست تعارض چارت پویا، قوانین نمایش شرطی تو در تو و مقیاس ۱ میلیون ردیفی",
    titleEn: "v2.1 Release: 3-Grain Enterprise Data Table & Grouping, View-Parity XLSX Export, Org-Chart Dry-Run Diff & Conflict/Child Policies, Recursive 8-Type Visibility Rules & 1M-Row Verification",
    migrations: ["0013_enterprise_v2_comprehensive (ارتقای سازگار بدون تغییر مخرب روی نسخه ۲.۰.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای مستقیم و سازگار روی نسخه ۲.۰.۰ بدون حذف یا تغییر داده‌های قبلی داشبوردها، چارت و امنیت.",
    rollbackNotesFa:
      "در صورت نیاز، بازگشت به نسخه ۲.۰.۰ بدون نیاز به تغییر اسکیمای پایگاه داده امکان‌پذیر است.",
    highlightsFa: [
      "جدول داده سازمانی با تغییر لحظه‌ای ۳ واحد تحلیل (نوع فرایند / پرونده / مرحله)، مرتب‌سازی چندستونی، گروه‌بندی چندسطحی، فیلتر ستونی و خروجی اکسل دقیقاً هم‌تراز نمای فعال",
      "پیش‌نمایش Diff پیش از همگام‌سازی چارت سازمانی پویا، حفظ/بازنویسی ویرایش‌های دستی، جابجایی و حذف کنترل‌شده با child_policy و نمایش تاریخچه Audit چارت",
      "ویرایشگر بازگشتی قوانین نمایش شرطی AND/OR در ۸ نوع شرط با بازچیدمان نسبی ویجت‌ها و کنترل تعاملی چیپ‌های فیلتر متقابل AND/OR",
      "تضمین مهلت غیرفعال بودن مطلق `/auth/session-status` روی نشست ۱۲۰ دقیقه‌ای و راستی‌آزمایی تساوی عددی Oracle تا مقیاس ۱ میلیون ردیف",
    ],
  },
  {
    version: "2.0.0",
    date: "2026-11-16",
    titleFa: "نسخه ۲.۰: مدیریت داشبوردهای سازمان، چارت سازمانی پویا و RLS سلسله‌مراتبی، نشست ۱۲۰ دقیقه‌ای، جدول سازمانی، فیلتر AND/OR و نمایش شرطی",
    titleEn: "v2.0 Upgrade: Org Dashboard Management Rebrand, Dynamic Org-Chart & Hierarchical RLS, 120-Min Configurable Session, Enterprise Table, Nested AND/OR Filters, Row/Case Drill Grain & Conditional Visibility",
    migrations: ["0013_enterprise_v2_comprehensive (افزایشی بدون حذف داده و سازگار با نسخه ۱.۵.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای افزایشی مستقیم روی نسخه ۱.۵.۰؛ جداول چارت سازمانی پویا، سیاست متمرکز نشست و فیلدهای پیکربندی جدید ویجت بدون حذف یا تغییر داده‌های قبلی اضافه می‌شوند.",
    rollbackNotesFa:
      "در صورت نیاز به بازگشت، اجرای `alembic downgrade 0012_performance_evaluation_module` بدون دست‌زدن به داده‌های قبلی انجام می‌شود.",
    highlightsFa: [
      "بازطراحی کامل هویت سامانه به «مدیریت داشبوردهای سازمان» همراه با آیکون اختصاصی",
      "چارت سازمانی پویا از منبع داده/کوئری SQL، اعتبارسنجی ساختار درختی و اعمال Fail-Closed محدوده سازمانی در لایه Pre-SQL",
      "افزایش پیش‌فرض نشست کاربری به ۱۲۰ دقیقه با مدیریت پویا از پنل امنیت",
      "موتور جدول داده سازمانی (صفحه‌بندی و جمع/میانگین کل در DuckDB)، بهینه‌سازی ZoneMap و قرارداد یکسان وضعیت پرونده در BPMN و ارزیابی عملکرد",
      "گروه‌های فیلتر تو در توی AND/OR، تغییر واحد تحلیل (سطر/پرونده) در هر سطح Drill-down با همگام‌سازی بین‌ویجتی، ویرایش برچسب‌ها و قوانین نمایش شرطی ویجت با بازچیدمان خودکار",
    ],
  },
  {
    version: "1.5.0",
    date: "2026-11-16",
    titleFa: "ارتقای جامع ۹ محور: مرکز خطایابی، نشست ۵ دقیقه‌ای، ایزوله‌سازی کامل بیننده، ETL/AD/SOC کامل و نمایش غیرمخرب نمودار",
    titleEn: "9-Axis Enterprise Audit Hardening: Central Error Center, 5-Min Session Expiry, Strict RBAC Isolation, Non-Destructive Chart Views & Compact Formatting",
    migrations: ["0010_session_idle_and_error_logs (افزایشی بدون حذف داده و سازگار با نسخه ۱.۴.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای افزایشی مستقیم روی نسخه ۱.۴.۰؛ ستون زمان آخرین فعالیت نشست و جدول لاگ خطاهای مرکزی بدون هیچ تغییری در داده‌های قبلی اضافه می‌شوند.",
    rollbackNotesFa:
      "در صورت نیاز به بازگشت، اجرای `alembic downgrade 0009_platform_v14_completion` بدون دست‌زدن به داده‌های قبلی انجام می‌شود.",
    highlightsFa: [
      "پشتیبانی تاریخ شمسی و اعداد فارسی در کاوش فرآیند، فیلتر بازه زمانی/گام/گلوگاه و اعتبارسنجی دقیق نگاشت BPMN",
      "استخراج کامل اسکیما برای MongoDB، REST/GraphQL و دیتابیس‌های SQL با تبدیل یک‌کلیکی جدول به دیتاست مشترک",
      "آپلود فایل لاگ امنیتی تا ۵۰ مگابایت (Excel/CSV/JSON/Log) با پیش‌نمایش و نگاشت ۱۴ فیلد و تاریخ شمسی",
      "مرکز متمرکز خطاهای سامانه (/admin/monitoring) با کد خطا و Request ID و ثبت خطاهای کلاینت",
      "ایزوله‌سازی کامل بیننده، دیباگ گام‌به‌گام Active Directory، فرمت تمیز 1K/1M/1B، فیلتر و مرتب‌سازی شخصی غیرمخرب داشبورد و مهلت عدم فعالیت ۵ دقیقه‌ای با هشدار ۶۰ ثانیه‌ای",
    ],
  },
  {
    version: "1.4.0",
    date: "2026-11-16",
    titleFa: "اتصال ۱۴فیلدی منابع داده امنیت، حالت آنلاین external_db کاوش فرآیند، اعتبارسنجی ساختاری BPMN و سخت‌سازی خطایابی",
    titleEn: "14-Field Security Data Source Mapping, Process Mining Online DB Mode, Full BPMN Validation & Studio, Form Lifecycle & Hardening",
    migrations: ["0009_platform_v14_completion (افزایشی بدون حذف داده و سازگار با نسخه ۱.۳.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای افزایشی مستقیم روی نسخه ۱.۳.۰؛ جدول اتصالات منابع داده امنیت، فیلد نوع بدافزار و تاریخچه زنجیره‌ای حاشیه‌نویسی اضافه می‌شوند.",
    rollbackNotesFa:
      "در صورت نیاز به بازگشت، اجرای `alembic downgrade 0008_enterprise_platform_v13` بدون حذف داده‌های قبلی انجام می‌شود.",
    highlightsFa: [
      "اتصال همزمان چندین منبع داده آنلاین (PostgreSQL/MySQL/SQLite) و آفلاین (Excel/CSV) به هوش امنیت با نگاشت هوشمند+دستی ۱۴ فیلد استاندارد و بازبینی ردیف‌های قرنطینه",
      "پیاده‌سازی واقعی حالت آنلاین (external_db) در موتور کاوش فرآیند با کوئری خواندنی امن و عدم بازگشت خاموش به داده جعلی",
      "افزودن Undo/Redo، پنل ویژگی‌ها، Autosave، اعتبارسنجی دقیق گراف BPMN و دکمه انتقال به استودیو روی نمودارهای داشبورد",
      "تکمیل حذف فرم، جابه‌جایی فیلدها، ویرایش ثبت‌های فرم و Lookup مستقیم از دیتابیس آنلاین",
      "کنترل سه‌سطحی نمایش اعداد (کاربر / داشبورد / ویجت) با عدد دقیق در Tooltip و ErrorBoundary مقاوم در کل داشبورد و صفحات",
    ],
  },
  {
    version: "1.3.0",
    date: "2026-11-16",
    titleFa: "استودیو BPMN 2.0، تبدیل تصویر/PDF به فرآیند، ۱۸ شاخص کاوش، حاشیه‌نویسی غیرمخرب و فرم‌ساز پویا",
    titleEn: "BPMN 2.0 Designer, Image/PDF-to-BPMN, 18-KPI Mining, Analytical Annotation Layers & Dynamic Form Builder",
    migrations: ["0008_enterprise_platform_v13 (افزایشی بدون حذف داده و سازگار با نسخه ۱.۲.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای افزایشی مستقیم روی نسخه ۱.۲.۰؛ کلیه داشبوردها، دیتاست‌ها، فرآیندها و کاربران قبلی بدون تغییر حفظ می‌شوند.",
    rollbackNotesFa:
      "در صورت نیاز به بازگشت، اجرای `alembic downgrade 0007_enterprise_platform_v12` جداول نسخه ۱.۳.۰ را بدون دست‌زدن به داده‌های قبلی برمی‌گرداند.",
    highlightsFa: [
      "طراح تعاملی BPMN 2.0 (bpmn-js) با نسخه‌بندی غیرقابل‌تغییر (Immutable)، مقایسه نسخه و خروجی BPMN/SVG",
      "پایپ‌لاین تبدیل تصویر و PDF به BPMN 2.0 همراه با ویرایشگر بازبینی تعاملی",
      "موتور ۱۸ شاخص KPI، انطباق BPMN، فرمول پویای AST گلوگاه و پیشنهادهای بهبود با تایید/رد",
      "لایه تحلیلی غیرمخرب برای فرآیند و SOC با تایید علیت مبتنی بر شواهد و بازگشت تک‌کلیکی",
      "فرم‌ساز پویا با ۲۵ نوع فیلد، کد ملی و تاریخ شمسی، همگام‌سازی زنده به دیتاست BI و سخت‌سازی اعتبارسنجی کل سامانه",
    ],
  },
  {
    version: "1.2.0",
    date: "2026-11-16",
    titleFa: "ارتقای جامع پلتفرم به هوش تجاری، کاوش فرآیند BPMN، عملیات امنیت و مدیریت دسترسی پیشرفته",
    titleEn: "Enterprise Analytics, BPMN Bottleneck Studio, Tier 1/2 SOC, Shared Data Sources & Persian RBAC",
    migrations: ["0007_enterprise_platform_v12 (افزایشی بدون حذف داده و سازگار با نسخه ۱.۱.۰)"],
    breakingChanges: [],
    upgradeNotesFa:
      "ارتقای افزایشی مستقیم روی نسخه ۱.۱.۰؛ کلیه داشبوردها، ویجت‌ها، دیتاست‌ها، کاربران، نقش‌ها و سیاست‌های امنیتی قبلی حفظ می‌شوند.",
    rollbackNotesFa:
      "در صورت نیاز به بازگشت، اجرای دستور `alembic downgrade 0006_process_security_intelligence` جداول جدید را بدون دست‌زدن به داده‌های نسخه ۱.۱.۰ بازمی‌گرداند.",
    highlightsFa: [
      "نسخه‌گذاری Semantic Versioning، صفحه درباره سامانه و مستند یادداشت انتشار",
      "فارسی‌سازی جامع مدیریت کاربران و دسترسی‌ها + پیش‌نمایش تغییر و محافظت از آخرین مدیر فعال",
      "اکسل چندشیت، انتخاب ستون‌ها، گزارش شمارش معتبر/نامعتبر، تحلیل Outlier و همبستگی ستون‌ها و Job ناهمزمان",
      "موتور فرمول گلوگاه BPMN، Tooltip یازده‌شاخصی، Drill-down پویا با Timeline و خروجی اکسل، و Drag & Drop گام‌ها",
      "عملیات امنیت Tier 1/2، موتور NLP/Regex فارسی وضعیت، ۱۵ رده تهدید و پایش آسیب‌پذیری CVE/CVSS",
      "لایه مشترک منابع داده با Join چندجدولی، بازطراحی فارسی ویرایشگر ویجت، KPI سفارشی و دستیار Q&A",
    ],
  },
  {
    version: "1.1.0",
    date: "2026-11-25",
    titleFa: "موتور ۱۰۰٪ SQL برای فایل‌های ۴۰۰٬۰۰۰+ ردیفی BPMN و سخت‌سازی امنیتی Stages 2–4",
    titleEn: "100%-row SQL-first Multi-Process BPMN, Stage 2–4 Security & Desktop E2E",
    migrations: ["0002_stage3_external_identity_scope .. 0006_process_security_intelligence"],
    breakingChanges: [],
    upgradeNotesFa: "افزوده شدن Alembic، ایزوله‌سازی چندمستأجره، محافظت SSRF/AST و دریل‌داون SQL کارتابل BPMN.",
    rollbackNotesFa: "بازگشت مرحله‌ای بین revisionهای 0002 تا 0006.",
    highlightsFa: [
      "پشتیبانی ۴۰۰٬۰۰۰+ رکورد اکسل و ستون‌های فارسی در DuckDB SQL بدون برش خاموش",
      "پایش میان‌دامنه‌ای فرآیند و لاگ امنیت و بسته‌بندی ویندوز",
    ],
  },
  {
    version: "1.0.0",
    date: "2026-11-16",
    titleFa: "نسخه پایه نکسوس BI سازمانی",
    titleEn: "Initial NexusBI Enterprise Platform",
    migrations: ["0001_initial_baseline"],
    breakingChanges: [],
    upgradeNotesFa: "راه‌اندازی پایه FastAPI + DuckDB + Next.js + ECharts + RBAC.",
    rollbackNotesFa: "نسخه پایه.",
    highlightsFa: ["داشبوردساز پویا، ۳۰ نمودار، ETL، Active Directory و RLS/CLS"],
  },
];
