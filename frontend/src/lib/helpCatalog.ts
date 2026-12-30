export interface HelpGuideEntry {
  titleFa: string;
  titleEn: string;
  summaryFa: string;
  summaryEn: string;
  stepsFa?: string[];
  stepsEn?: string[];
  tipsFa?: string;
  tipsEn?: string;
}

export const KEYED_HELP_CATALOG: Record<string, HelpGuideEntry> = {
  help_toggle: {
    titleFa: "دکمه راهنمای تعاملی سامانه",
    titleEn: "Interactive Help Mode Toggle",
    summaryFa:
      "با فعال‌کردن این دکمه، سامانه وارد حالت آموزشی می‌شود: با ورود به هر صفحه توضیح کار با آن صفحه باز می‌شود و با کلیک روی هر دکمه، منو، فیلد فرم یا نمودار، توضیح همان بخش بدون اجرای عمل ناخواسته نمایش داده می‌شود.",
    summaryEn:
      "When enabled, entering any page or clicking any button, form field, menu item, or chart displays contextual guidance without accidentally triggering destructive actions.",
  },
  sidebar_collapse: {
    titleFa: "بستن / باز کردن منوی کناری در دسکتاپ",
    titleEn: "Collapse / Expand Desktop Sidebar",
    summaryFa:
      "با کلیک روی این دکمه، نوار منوی کناری بسته می‌شود تا فضای نمایش داشبورد، جدول‌ها و نمودارها به حداکثر برسد. هر زمان از دکمه منو در نوار بالا می‌توانید آن را دوباره باز کنید.",
    summaryEn:
      "Collapses the navigation sidebar to maximize dashboard canvas width. Reopen it anytime from the top bar menu button.",
  },
  sidebar_accordion_group: {
    titleFa: "منوی کرکره‌ای دسته‌بندی‌شده",
    titleEn: "Accordion Navigation Group",
    summaryFa:
      "روی عنوان هر دسته کلیک کنید تا منوهای زیرمجموعه آن به‌صورت کرکره‌ای باز یا بسته شوند. برای صرفه‌جویی در فضا فقط بخش‌های مجاز حساب کاربری شما نمایش داده می‌شوند.",
    summaryEn:
      "Click a category header to expand or collapse its navigation items. Only items authorized by your permissions are visible.",
  },
  nav_dashboards: {
    titleFa: "لیست داشبوردهای سازمانی مجاز",
    titleEn: "Authorized Dashboards List",
    summaryFa:
      "در این بخش فقط داشبوردهایی را می‌بینید که مجوز مشاهده آن‌ها به شما داده شده است. برای باز کردن هر داشبورد روی نام یا کارت آن کلیک کنید.",
    summaryEn:
      "Displays only dashboards you are permitted to view. Click any dashboard to inspect its interactive charts and filters.",
  },
  ds_upload_dropzone: {
    titleFa: "بارگذاری مستقیم فایل (اکسل، CSV، JSON، Log، XML)",
    titleEn: "Direct File Importer (Excel, CSV, JSON, Log, XML)",
    summaryFa:
      "فایل خود را بکشید و رها کنید یا انتخاب نمایید تا پس از پیش‌نمایش ستون‌ها، اصلاح نام و نوع داده‌ها، به‌عنوان یک منبع داده و دیتاست آماده تحلیل در انبار داده ذخیره شود.",
    summaryEn:
      "Drag & drop or choose a data file to preview columns, adjust types, and import into the analytical warehouse.",
    stepsFa: [
      "فایل اکسل یا CSV را انتخاب کنید.",
      "در پیش‌نمایش، شیت‌ها و ستون‌های موردنیاز را تیک بزنید یا تغییر نام دهید.",
      "دکمه ورود به انبار داده را بزنید تا دیتاست ساخته شود.",
    ],
  },
  ds_new_connection: {
    titleFa: "اتصال به پایگاه داده یا وب‌سرویس جدید",
    titleEn: "New Database / API Connection",
    summaryFa:
      "اطلاعات اتصال به PostgreSQL، SQL Server، MySQL، Oracle، SQLite، MongoDB یا API را با رمزنگاری امن ذخیره کنید تا جداول آن در فرم‌های کوئری و داشبوردسازی قابل استفاده شوند.",
    summaryEn:
      "Configure and securely store encrypted read-only credentials for external databases or REST/GraphQL endpoints.",
  },
  ds_test_btn: {
    titleFa: "آزمایش اتصال منبع داده",
    titleEn: "Test Data Source Connection",
    summaryFa:
      "سلامت و دسترسی‌پذیری شبکه و اعتبارسنجی منبع داده را بررسی و وضعیت سلامت آن را به‌روزرسانی می‌کند.",
    summaryEn: "Verifies network reachability and credentials for this data source.",
  },
  ds_schema_btn: {
    titleFa: "مرور اسکیما، اجرای کوئری مستقیم و تبدیل به دیتاست",
    titleEn: "Schema Explorer & Direct Query",
    summaryFa:
      "ساختار جداول و ستون‌های منبع داده را نمایش می‌دهد، امکان اجرای کوئری SQL مستقیم، تبدیل هر جدول به دیتاست آماده، یا ساخت دیتاست ترکیبی چندجدولی (Join) را فراهم می‌کند.",
    summaryEn:
      "Browse tables/columns, run direct SQL queries, materialize tables as datasets, or build joined composite datasets.",
  },
  ds_delete_dashboards_btn: {
    titleFa: "حذف داشبورد یا داشبوردهای مرتبط با این منبع",
    titleEn: "Delete Dashboard(s) Linked to Source",
    summaryFa:
      "فهرست تمام داشبوردهایی که از دیتاست‌های این منبع ساخته شده‌اند را نمایش می‌دهد تا بتوانید یکی یا همه داشبوردهای این منبع را بدون حذف خود منبع یا پیش از حذف آن پاک کنید.",
    summaryEn:
      "View and delete one or all dashboards whose widgets depend on datasets from this data source.",
  },
  ds_delete_source_btn: {
    titleFa: "حذف کامل منبع داده و پاکسازی اثر آن در تمام فرم‌ها",
    titleEn: "Purge Data Source & All Cross-Form Effects",
    summaryFa:
      "این منبع داده را به همراه تمام دیتاست‌هایش، جداول انبار داده، کوئری‌های ذخیره‌شده، پایپ‌لاین‌های ETL، نگاشت‌های فرآیندی، تنظیمات ارزیابی عملکرد، ارجاعات فرم‌ساز، چارت سازمانی مرتبط و (در صورت تایید) داشبوردهای وابسته به‌طور کامل پاک می‌کند تا هیچ اثر خرابی در فرم‌ها باقی نماند.",
    summaryEn:
      "Completely removes this data source, its datasets, warehouse tables, ETL jobs, process mappings, performance eval configs, form links, org-chart syncs, and dependent dashboards.",
  },
  perf_add_dataset: {
    titleFa: "افزودن دیتاست در بخش ارزیابی عملکرد",
    titleEn: "Add Dataset to Performance Evaluation",
    summaryFa:
      "می‌توانید همین‌جا فایل اکسل/CSV جدید آپلود کنید یا یکی از دیتاست‌های موجود سازمان را به بخش ارزیابی عملکرد متصل نمایید. نگاشت ستون‌ها به‌صورت خودکار تشخیص داده می‌شود و بلافاصله قابل تحلیل خواهد بود.",
    summaryEn:
      "Upload a new Excel/CSV file directly or attach an existing organization dataset to Performance Evaluation with automatic field mapping.",
    stepsFa: [
      "روی دکمه «+ افزودن دیتاست» کلیک کنید.",
      "در تب «آپلود فایل جدید» فایل را انتخاب و وارد کنید، یا در تب «دیتاست‌های موجود» دیتاست مورد نظر را متصل کنید.",
      "پس از ثبت، دیتاست فوراً در لیست انتخاب قرار می‌گیرد و شاخص‌ها محاسبه می‌شوند.",
    ],
  },
  perf_dataset_select: {
    titleFa: "انتخاب دیتاست فعال ارزیابی عملکرد",
    titleEn: "Select Active Performance Evaluation Dataset",
    summaryFa:
      "دیتاستی که شاخص‌های کارتابل، نرخ رعایت SLA، گلوگاه‌ها، مقایسه‌ها و گزارش مدیریتی بر اساس آن محاسبه می‌شوند را تغییر می‌دهد.",
    summaryEn: "Switch the active event-log dataset used across all performance evaluation views.",
  },
  perf_time_basis: {
    titleFa: "مبنای زمانی محاسبه شاخص‌ها",
    titleEn: "Time Basis Selector",
    summaryFa:
      "مشخص می‌کند فیلتر بازه تاریخ و روندها بر اساس «زمان ورود به کارتابل»، «زمان خروج»، «زمان ثبت رویداد» یا «زمان خاتمه پرونده» محاسبه شود.",
    summaryEn: "Controls which timestamp field drives date filtering and time-series metrics.",
  },
  dash_create_btn: {
    titleFa: "ایجاد داشبورد جدید یا ساخت با دستیار هوشمند",
    titleEn: "Create Dashboard / Smart Studio",
    summaryFa:
      "داشبورد جدیدی بسازید یا با دستیار هوش مصنوعی فارسی از روی یک دیتاست، نمودارها و کارت‌های KPI خودکار تولید کنید.",
    summaryEn: "Create a blank dashboard or generate KPIs & charts automatically from a dataset.",
  },
  dash_global_filters: {
    titleFa: "نوار فیلترهای سراسری و فیلتر ترکیبی AND / OR",
    titleEn: "Global Filters & Nested AND/OR Composite Filter Builder",
    summaryFa:
      "فیلترهای تعاملی بالای داشبورد که هم‌زمان روی ویجت‌ها اعمال می‌شوند. در حالت فیلتر ترکیبی می‌توانید گروه‌های شرطی تو در تو با عملگرهای «و (AND)» و «یا (OR)» بسازید.",
    summaryEn:
      "Apply cross-widget filters or build nested AND/OR logical condition groups across all charts.",
  },
  dash_properties_panel: {
    titleFa: "پنل تنظیمات ویجت (واحد تحلیل، برچسب‌ها، جدول سازمانی، نمایش شرطی)",
    titleEn: "Widget Properties Panel",
    summaryFa:
      "تمام تنظیمات ویجت انتخاب‌شده شامل نوع نمودار، فیلدهای محور، ترتیب صعودی/نزولی، تنظیمات جدول سازمانی (جمع کل و صفحه‌بندی)، واحد تحلیل دریل‌داون (سطر/پرونده)، تغییر برچسب‌ها و قوانین نمایش شرطی در این پنل قرار دارد.",
    summaryEn:
      "Configure chart type, axes, sort direction, enterprise table options, per-level drill analysis unit, label overrides, and conditional visibility rules.",
  },
  sec_org_chart_tab: {
    titleFa: "مدیریت چارت سازمانی پویا و سیاست نشست ۱۲۰ دقیقه‌ای",
    titleEn: "Dynamic Org-Chart & 120-Min Session Policy",
    summaryFa:
      "سلسله‌مراتب سازمانی را از پایگاه داده یا کوئری SQL همگام‌سازی کنید، کاربران را به واحدها متصل نمایید و مهلت عدم فعالیت نشست (پیش‌فرض ۱۲۰ دقیقه) و اجبار RLS سلسله‌مراتبی را مدیریت کنید.",
    summaryEn:
      "Sync dynamic org hierarchies from SQL/datasets, assign personnel to units, and configure idle session timeout (default 120m) and fail-closed hierarchical RLS.",
  },
};

export interface PageHelpEntry {
  match: (pathname: string) => boolean;
  titleFa: string;
  titleEn: string;
  purposeFa: string;
  purposeEn: string;
  howToUseFa: string[];
  howToUseEn: string[];
}

export const PAGE_HELP_CATALOG: PageHelpEntry[] = [
  {
    match: (p) => p === "/",
    titleFa: "صفحه خانه و نمای کلی سامانه",
    titleEn: "Platform Home & Overview",
    purposeFa:
      "نقطه شروع مدیران، طراحان و تحلیلگران برای دسترسی سریع به داشبوردها، دستیار ساخت داشبورد فارسی، اتصال داده و مشاهده شاخص‌های کلی سیستم.",
    purposeEn: "Overview of accessible dashboards, datasets, ETL status, and the Persian Dashboard Builder.",
    howToUseFa: [
      "برای ساخت سریع داشبورد با دستیار فارسی، داشبورد هدف را انتخاب کرده و دستور خود را بنویسید.",
      "از دکمه‌های بالا می‌توانید مستقیم به بخش اتصال داده یا فهرست داشبوردها بروید.",
      "با بستن منوی کناری (آیکون بالای سایدبار) فضای نمایش را بزرگ‌تر کنید.",
    ],
    howToUseEn: [
      "Use the Persian assistant to generate widgets or modify dashboards quickly.",
      "Jump directly to Data Sources or Dashboards from the header actions.",
    ],
  },
  {
    match: (p) => p === "/dashboards",
    titleFa: "فهرست داشبوردهای سازمانی",
    titleEn: "Organization Dashboards",
    purposeFa:
      "نمایش تمام داشبوردهایی که حساب کاربری شما مجوز مشاهده یا ویرایش آن‌ها را دارد. کاربران مشاهده‌گر صرف فقط همین لیست و داشبوردهای مجازشان را می‌بینند.",
    purposeEn: "Lists dashboards accessible to your account permissions. Dashboard-only viewers see only their authorized dashboards here.",
    howToUseFa: [
      "روی هر کارت داشبورد کلیک کنید تا داشبورد با نمودارها و فیلترهای تعاملی باز شود.",
      "در صورت داشتن مجوز طراحی، از دکمه «+ داشبورد جدید» یا دستیار هوشمند استفاده کنید.",
    ],
    howToUseEn: [
      "Click any dashboard card to open and interact with its charts.",
      "Designers can create new dashboards or launch the Smart Studio.",
    ],
  },
  {
    match: (p) => p.startsWith("/dashboards/"),
    titleFa: "محیط نمایش و طراحی داشبورد",
    titleEn: "Dashboard Workspace",
    purposeFa:
      "نمایش زنده نمودارها، کارت‌های KPI، جدول سازمانی، فیلترهای سراسری و ترکیبی (AND/OR)، دریل‌داون چندسطحی با انتخاب واحد تحلیل، و در صورت مجوز، ابزارهای ویرایش چیدمان و ویجت‌ها.",
    purposeEn: "Interactive dashboard canvas with global/composite filters, drill-down with selectable analysis unit, enterprise table, and designer controls.",
    howToUseFa: [
      "روی میله‌ها یا بخش‌های نمودار کلیک کنید تا Drill-down یا فیلتر متقابل اعمال شود.",
      "برای تمام‌صفحه کردن نمای داشبورد در رایانه، منوی کناری را ببندید.",
      "در حالت ویرایش با انتخاب هر ویجت، پنل تنظیمات سمت کنار صفحه (تغییر برچسب، واحد تحلیل، قوانین نمایش شرطی) باز می‌شود.",
    ],
    howToUseEn: [
      "Click chart elements to drill down or cross-filter widgets.",
      "Collapse the sidebar in desktop view to maximize canvas space.",
      "Select any widget in edit mode to customize labels, drill grain, or conditional visibility.",
    ],
  },
  {
    match: (p) => p.startsWith("/data-sources"),
    titleFa: "مدیریت منابع داده و بارگذاری فایل",
    titleEn: "Data Sources & File Ingestion",
    purposeFa:
      "اتصال به پایگاه‌های داده و فایل‌های اکسل/CSV/JSON، بررسی ساختار جداول، تبدیل جدول به دیتاست، مدیریت داشبوردهای متصل و حذف کامل منابع داده بدون باقی ماندن اثر در فرم‌ها.",
    purposeEn: "Connect databases, upload files, explore schemas, delete linked dashboards, and completely purge data sources across all forms.",
    howToUseFa: [
      "فایل اکسل/CSV را در کادر بالا بکشید یا اطلاعات اتصال پایگاه داده را در فرم سمت راست ثبت کنید.",
      "در کارت هر منبع، تعداد دیتاست‌ها و داشبوردهای وابسته به آن نمایش داده می‌شود.",
      "با دکمه «حذف داشبوردها» می‌توانید داشبوردهای متصل به همان منبع را پاک کنید، و با «حذف کامل منبع» تمامی دیتاست‌ها، فرم‌ها، کوئری‌ها و آثار مرتبط را کاملاً پاک نمایید.",
    ],
    howToUseEn: [
      "Upload Excel/CSV files or register encrypted database connections.",
      "Inspect datasets and dashboards linked to each source.",
      "Use Delete Dashboards or Purge Data Source to cleanly remove dependent artifacts across all forms.",
    ],
  },
  {
    match: (p) => p.startsWith("/performance-evaluation/settings"),
    titleFa: "تنظیمات ارزیابی عملکرد، نگاشت و افزودن دیتاست",
    titleEn: "Performance Evaluation Settings & Datasets",
    purposeFa:
      "افزودن یا اتصال دیتاست جدید به بخش ارزیابی عملکرد، تنظیم وزن مؤلفه‌های امتیازدهی، نگاشت ستون‌ها، قوانین هشدار، سوابق انتصاب سازمانی و بررسی اعتراضات.",
    purposeEn: "Attach/upload datasets, configure scoring weights, column mappings, alert rules, and organizational bindings.",
    howToUseFa: [
      "از دکمه «+ افزودن دیتاست» در بالای نوار فیلتر یا کارت افزودن دیتاست برای وارد کردن فایل اکسل جدید یا اتصال دیتاست موجود استفاده کنید.",
      "وزن‌های امتیازدهی و نگاشت ستون‌ها را ویرایش کرده و دکمه ذخیره نسخه جدید را بزنید.",
    ],
    howToUseEn: [
      "Use '+ Add Dataset' to upload a new file or attach an existing warehouse dataset.",
      "Adjust scoring weights, column mappings, alert rules, and save versioned configs.",
    ],
  },
  {
    match: (p) => p.startsWith("/performance-evaluation"),
    titleFa: "ماژول ارزیابی عملکرد سازمانی و فرآیندی",
    titleEn: "Performance Evaluation Analytics",
    purposeFa:
      "تحلیل چندسطحی عملکرد فردی، دفتر، معاونت، مقایسه، گلوگاه‌ها و گزارش مدیریتی بر اساس قرارداد یکپارچه «خاتمه یافته / درگردش» و با رعایت کامل محدوده دسترسی سازمانی.",
    purposeEn: "Multi-level performance dashboards (individual, office, deputy, compare, bottlenecks, executive) with org-scoped RLS.",
    howToUseFa: [
      "در نوار فیلتر بالا می‌توانید دیتاست فعال را انتخاب کرده یا با دکمه «+ افزودن دیتاست» منبع داده جدیدی اضافه کنید.",
      "مبنای زمانی، معاونت، دفتر، کارشناس و بازه تاریخ را انتخاب کنید تا همه نمودارها و جدول‌ها هماهنگ به‌روزرسانی شوند.",
      "برای دریافت خروجی اکسل، PDF یا CSV از دکمه‌های بالای نوار فیلتر استفاده کنید.",
    ],
    howToUseEn: [
      "Select an active dataset or click '+ Add Dataset' to upload/attach new data.",
      "Filter by time basis, deputy, office, process, or date range.",
      "Export tables and metrics to Excel, PDF, or CSV.",
    ],
  },
  {
    match: (p) => p.startsWith("/admin/security"),
    titleFa: "مدیریت امنیت، نقش‌ها، دسترسی‌ها و چارت سازمانی پویا",
    titleEn: "Security, RBAC, Dynamic Org-Chart & Session Policy",
    purposeFa:
      "مدیریت کاربران، نقش‌ها (از جمله نقش مشاهده‌گر صرف داشبورد)، ماتریس دسترسی‌ها، اتصال Active Directory، سیاست نشست ۱۲۰ دقیقه‌ای و درخت چارت سازمانی پویا با اعمال RLS سلسله‌مراتبی.",
    purposeEn: "Manage users, roles, permission matrix, AD sync, 120-min idle session policy, and dynamic org-chart RLS.",
    howToUseFa: [
      "برای تعریف مشاهده‌گر صرف داشبورد، نقش «مشاهده‌گر صرف داشبورد» را به کاربر تخصیص دهید و در ماتریس دسترسی، داشبوردهای مجاز را تعیین کنید.",
      "در تب «چارت سازمانی و نشست»، منبع داده یا کوئری SQL سلسله‌مراتب سازمان را همگام‌سازی کرده و مهلت نشست را تنظیم کنید.",
    ],
    howToUseEn: [
      "Assign 'Dashboard Only Viewer' and set per-dashboard permissions in the matrix.",
      "Configure dynamic org-chart SQL sources and idle session policy in the Org-Chart tab.",
    ],
  },
  {
    match: (p) => p.startsWith("/datasets"),
    titleFa: "مدیریت دیتاست‌ها و لایه معنایی",
    titleEn: "Datasets & Semantic Layer",
    purposeFa: "مشاهده دیتاست‌های انبار داده، ستون‌ها، کیفیت داده، روابط بین دیتاست‌ها و شاخص‌های معنایی.",
    purposeEn: "Inspect warehouse datasets, fields, data quality profiles, relationships, and semantic metrics.",
    howToUseFa: ["هر دیتاست را انتخاب کنید تا ستون‌ها، پروفایل کیفیت و روابط آن نمایش داده شود."],
    howToUseEn: ["Select any dataset to view columns, quality metrics, and relationships."],
  },
  {
    match: (p) => p.startsWith("/query-builder"),
    titleFa: "کوئری‌بیلدر SQL",
    titleEn: "SQL Query Builder",
    purposeFa: "نوشتن و اجرای مستقیم پرس‌وجوهای تحلیلی SQL روی جداول انبار داده با ذخیره کوئری و خروجی فوری.",
    purposeEn: "Author and execute safe read-only SQL queries against the analytical warehouse.",
    howToUseFa: ["دیتاست یا جدول را انتخاب کنید، کوئری SQL بنویسید و دکمه اجرا را بزنید."],
    howToUseEn: ["Pick a dataset, compose SQL, and run to inspect or save results."],
  },
  {
    match: (p) => p.startsWith("/etl"),
    titleFa: "پایپ‌لاین‌های انتقال داده (ETL)",
    titleEn: "ETL Pipelines",
    purposeFa: "زمان‌بندی و اجرای خودکار استخراج و بارگذاری داده از منابع متصل به انبار داده تحلیلی.",
    purposeEn: "Manage scheduled and incremental data pipelines from sources into the warehouse.",
    howToUseFa: ["پایپ‌لاین جدید تعریف کنید یا وضعیت اجراهای قبلی را پایش نمایید."],
    howToUseEn: ["Create pipelines, inspect run logs, and trigger manual or scheduled syncs."],
  },
  {
    match: (p) => p.startsWith("/forms"),
    titleFa: "فرم‌ساز پویا و ورود داده",
    titleEn: "Dynamic Form Builder & Data Entry",
    purposeFa: "طراحی فرم‌های ورود اطلاعات سازمانی، اتصال فرم به دیتاست یا فرآیند، ثبت ورودی و دریافت خروجی.",
    purposeEn: "Build dynamic forms, bind lookups to datasets, collect entries, and sync to datasets.",
    howToUseFa: ["در تب طراحی، فیلدها را بچینید و منتشر کنید؛ در تب ثبت، فرم‌ها را تکمیل نمایید."],
    howToUseEn: ["Design form fields and publish, or submit entries in published forms."],
  },
  {
    match: (p) => p.startsWith("/process-intelligence") || p.startsWith("/process-studio"),
    titleFa: "هوش فرآیندی و استودیو BPMN",
    titleEn: "Process Intelligence & BPMN Studio",
    purposeFa: "کشف، ترسیم و تحلیل فرآیندهای سازمانی بر اساس لاگ رویدادها با هیت‌مپ گلوگاه‌ها و بررسی انحرافات.",
    purposeEn: "Analyze and design BPMN process maps with heatmaps, rework loops, and conformance checks.",
    howToUseFa: ["دیتاست فرآیند و نام فرآیند را انتخاب کنید تا نقشه و شاخص‌ها نمایش داده شوند."],
    howToUseEn: ["Select a process dataset and model to inspect bottlenecks and transitions."],
  },
  {
    match: (p) => p.startsWith("/security-intel"),
    titleFa: "هوش امنیت و تحلیل لاگ‌ها",
    titleEn: "Security Intelligence",
    purposeFa: "تحلیل لاگ‌های امنیتی، همبستگی رویدادها، مدیریت هشدارها و بررسی رخدادهای امنیتی.",
    purposeEn: "Inspect security logs, correlations, alerts, and incidents.",
    howToUseFa: ["بازه زمانی و منبع لاگ را انتخاب کرده و رویدادها یا همبستگی‌ها را بررسی کنید."],
    howToUseEn: ["Filter time windows and collectors to inspect security events."],
  },
  {
    match: (p) => p.startsWith("/reports"),
    titleFa: "گزارش‌ها و خروجی‌های زمان‌بندی‌شده",
    titleEn: "Scheduled Reports & Exports",
    purposeFa: "مشاهده، زمان‌بندی ارسال خودکار و دریافت خروجی PDF / Excel از داشبوردها.",
    purposeEn: "Create scheduled report deliveries and export dashboards.",
    howToUseFa: ["گزارش زمان‌بندی‌شده جدید تعریف کنید یا فایل خروجی داشبورد را دانلود نمایید."],
    howToUseEn: ["Schedule recurring reports or download dashboard exports."],
  },
  {
    match: (p) => p.startsWith("/admin/monitoring"),
    titleFa: "پایش کارایی، خطاها و سلامت سامانه",
    titleEn: "System Monitoring & Health",
    purposeFa: "مشاهده لاگ کوئری‌ها، کارایی کش، وضعیت DuckDB، خطاهای ثبت‌شده و سلامت سرویس‌ها.",
    purposeEn: "Monitor query performance, cache hit ratios, background jobs, and error logs.",
    howToUseFa: ["تب‌های کارایی، کش و خطاها را برای عیب‌یابی سریع بررسی کنید."],
    howToUseEn: ["Switch tabs to inspect cache metrics, query latency, and system errors."],
  },
  {
    match: (p) => p.startsWith("/settings"),
    titleFa: "تنظیمات کاربری، تم و درباره سامانه",
    titleEn: "Workspace Settings & About",
    purposeFa: "تغییر تم رنگی، زبان و راست‌به‌چپ، تراکم نمایش، مسیر شروع پیش‌فرض و مشاهده یادداشت‌های انتشار نسخه ۲.۰.۰.",
    purposeEn: "Customize theme, language, UI density, and inspect v2.0.0 release notes.",
    howToUseFa: ["تنظیمات دلخواه خود را تغییر داده و ذخیره کنید تا در نشست‌های بعدی نیز حفظ شوند."],
    howToUseEn: ["Update theme, density, or preferences and view release notes."],
  },
];

export function resolvePageHelp(pathname: string | null | undefined): PageHelpEntry {
  const path = pathname || "/";
  return (
    PAGE_HELP_CATALOG.find((p) => p.match(path)) || {
      match: () => true,
      titleFa: "راهنمای صفحه جاری",
      titleEn: "Current Page Guide",
      purposeFa: "در این صفحه می‌توانید با داده‌ها، فرم‌ها و ابزارهای تحلیلی مجاز خود کار کنید. روی هر دکمه یا فیلد کلیک کنید تا توضیح همان بخش نمایش داده شود.",
      purposeEn: "Use this workspace page to interact with your authorized tools. Click any button or field while Help Mode is active for specific guidance.",
      howToUseFa: ["روی هر دکمه، منو یا ورودی فرم کلیک کنید تا توضیح کاربرد دقیق آن ظاهر شود."],
      howToUseEn: ["Click any button, menu, or form control to inspect its purpose."],
    }
  );
}

const KEYWORD_RULES: Array<{
  pattern: RegExp;
  entry: HelpGuideEntry;
}> = [
  {
    pattern: /حذف داشبورد|delete dashboard/i,
    entry: KEYED_HELP_CATALOG.ds_delete_dashboards_btn,
  },
  {
    pattern: /حذف کامل|حذف منبع|delete source|purge/i,
    entry: KEYED_HELP_CATALOG.ds_delete_source_btn,
  },
  {
    pattern: /افزودن دیتاست|add dataset/i,
    entry: KEYED_HELP_CATALOG.perf_add_dataset,
  },
  {
    pattern: /فیلتر|filter/i,
    entry: {
      titleFa: "ابزار فیلتر و محدودسازی داده",
      titleEn: "Data Filter Control",
      summaryFa:
        "با انتخاب مقادیر در این بخش، داده‌های نمودارها، جداول و شاخص‌ها بر اساس شرایط انتخاب‌شده به‌صورت لحظه‌ای محدود و به‌روزرسانی می‌شوند.",
      summaryEn: "Filters charts, tables, and KPIs across the view according to your selected criteria.",
    },
  },
  {
    pattern: /خروجی|اکسل|pdf|csv|export|چاپ|print/i,
    entry: {
      titleFa: "دریافت خروجی و چاپ گزارش",
      titleEn: "Export & Print Report",
      summaryFa:
        "داده‌ها، جداول و نمودارهای صفحه فعلی را با رعایت سطح دسترسی و برچسب‌های فارسی به فرمت Excel، PDF یا CSV خروجی می‌گیرد یا برای چاپ آماده می‌کند.",
      summaryEn: "Exports visible tables/metrics respecting permissions and label overrides into Excel, PDF, or CSV.",
    },
  },
  {
    pattern: /ذخیره|ثبت|save|submit|اعمال|apply/i,
    entry: {
      titleFa: "دکمه ثبت و ذخیره تغییرات",
      titleEn: "Save / Submit Action",
      summaryFa:
        "اطلاعات واردشده یا تنظیمات انتخاب‌شده در این فرم را پس از اعتبارسنجی در پایگاه داده ثبت و ذخیره می‌کند.",
      summaryEn: "Validates and saves the current form inputs or configuration changes.",
    },
  },
  {
    pattern: /حذف|delete|remove|پاک/i,
    entry: {
      titleFa: "دکمه حذف مورد انتخاب‌شده",
      titleEn: "Delete Item Action",
      summaryFa:
        "مورد انتخاب‌شده را پس از بررسی مجوز حذف می‌کند. در موارد حساس ابتدا پیام تایید برای جلوگیری از حذف ناخواسته نمایش داده می‌شود.",
      summaryEn: "Deletes the selected record after verifying permissions.",
    },
  },
  {
    pattern: /جدید|ایجاد|افزودن|new|create|add|\+/i,
    entry: {
      titleFa: "ایجاد یا افزودن مورد جدید",
      titleEn: "Create / Add New Item",
      summaryFa:
        "فرم یا پنجره افزودن رکورد، ویجت، منبع یا قانون جدید را در همین بخش باز می‌کند.",
      summaryEn: "Opens the creation dialog or adds a new item in the current section.",
    },
  },
  {
    pattern: /تست|آزمایش|test/i,
    entry: KEYED_HELP_CATALOG.ds_test_btn,
  },
  {
    pattern: /اسکیما|schema|کوئری مستقیم|direct query/i,
    entry: KEYED_HELP_CATALOG.ds_schema_btn,
  },
  {
    pattern: /جستجو|search/i,
    entry: {
      titleFa: "فیلد جستجوی سریع",
      titleEn: "Quick Search Input",
      summaryFa:
        "عبارت مورد نظر خود را تایپ کنید تا ردیف‌ها، گزینه‌ها یا رکوردهای جدول به‌سرعت جستجو و فیلتر شوند.",
      summaryEn: "Type keywords to filter rows or items dynamically.",
    },
  },
  {
    pattern: /خروج|logout|sign out/i,
    entry: {
      titleFa: "خروج امن از حساب کاربری",
      titleEn: "Secure Sign Out",
      summaryFa: "نشست فعلی را به‌صورت امن می‌بندد و به صفحه ورود بازمی‌گرداند.",
      summaryEn: "Terminates the active session and returns to the sign-in screen.",
    },
  },
  {
    pattern: /فارسی|english|زبان|language/i,
    entry: {
      titleFa: "تغییر زبان و جهت نمایش (فارسی RTL / انگلیسی LTR)",
      titleEn: "Switch Language & Layout Direction",
      summaryFa: "زبان رابط کاربری و جهت چیدمان صفحات را بین فارسی (راست‌به‌چپ) و انگلیسی (چپ‌به‌چپ) تغییر می‌دهد.",
      summaryEn: "Toggles UI language and RTL/LTR direction between Persian and English.",
    },
  },
];

export interface ResolvedElementHelp {
  entry: HelpGuideEntry;
  elementLabel: string;
  targetHref?: string;
  tagHint: string;
}

export function resolveElementHelp(
  el: HTMLElement | null,
  pathname: string | null | undefined,
  locale: "fa" | "en"
): ResolvedElementHelp {
  if (!el) {
    const ph = resolvePageHelp(pathname);
    return {
      entry: {
        titleFa: ph.titleFa,
        titleEn: ph.titleEn,
        summaryFa: ph.purposeFa,
        summaryEn: ph.purposeEn,
        stepsFa: ph.howToUseFa,
        stepsEn: ph.howToUseEn,
      },
      elementLabel: locale === "fa" ? ph.titleFa : ph.titleEn,
      tagHint: "page",
    };
  }

  // 1) Explicit data-help-key
  const keyed = el.closest("[data-help-key]") as HTMLElement | null;
  if (keyed) {
    const key = keyed.getAttribute("data-help-key") || "";
    const customText = keyed.getAttribute("data-help-text") || "";
    const label =
      keyed.getAttribute("data-help-title") ||
      keyed.getAttribute("aria-label") ||
      keyed.getAttribute("title") ||
      (keyed.textContent || "").trim().slice(0, 80);
    const hrefAttr = keyed.tagName === "A" ? keyed.getAttribute("href") || undefined : undefined;
    if (customText) {
      return {
        entry: {
          titleFa: label || "توضیح بخش انتخاب‌شده",
          titleEn: label || "Selected Element Guide",
          summaryFa: customText,
          summaryEn: customText,
        },
        elementLabel: label,
        targetHref: hrefAttr,
        tagHint: keyed.tagName.toLowerCase(),
      };
    }
    if (key && KEYED_HELP_CATALOG[key]) {
      return {
        entry: KEYED_HELP_CATALOG[key],
        elementLabel: label || (locale === "fa" ? KEYED_HELP_CATALOG[key].titleFa : KEYED_HELP_CATALOG[key].titleEn),
        targetHref: hrefAttr,
        tagHint: keyed.tagName.toLowerCase(),
      };
    }
  }

  // 2) Inspect interactive element nearest to click
  const interactive =
    (el.closest("button, a, input, select, textarea, [role='button'], [role='tab'], th, table, form, .bi-card") as HTMLElement | null) ||
    el;

  const tag = interactive.tagName.toLowerCase();
  const href = tag === "a" ? interactive.getAttribute("href") || undefined : undefined;
  const rawLabel = (
    interactive.getAttribute("aria-label") ||
    interactive.getAttribute("title") ||
    interactive.getAttribute("placeholder") ||
    (tag === "select"
      ? interactive.closest("label")?.textContent || interactive.parentElement?.querySelector("label,span")?.textContent
      : interactive.textContent) ||
    ""
  )
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 90);

  // If link points to an internal page, pull that page's dedicated help!
  if (href && href.startsWith("/")) {
    const targetPage = resolvePageHelp(href);
    return {
      entry: {
        titleFa: rawLabel ? `بخش «${rawLabel}»` : targetPage.titleFa,
        titleEn: rawLabel ? `Section: ${rawLabel}` : targetPage.titleEn,
        summaryFa: targetPage.purposeFa,
        summaryEn: targetPage.purposeEn,
        stepsFa: targetPage.howToUseFa,
        stepsEn: targetPage.howToUseEn,
      },
      elementLabel: rawLabel || (locale === "fa" ? targetPage.titleFa : targetPage.titleEn),
      targetHref: href,
      tagHint: "nav",
    };
  }

  // 3) Keyword match on label / button text
  for (const rule of KEYWORD_RULES) {
    if (rule.pattern.test(rawLabel)) {
      return {
        entry: {
          ...rule.entry,
          titleFa: rawLabel ? `${rule.entry.titleFa} («${rawLabel}»)` : rule.entry.titleFa,
        },
        elementLabel: rawLabel || rule.entry.titleFa,
        targetHref: href,
        tagHint: tag,
      };
    }
  }

  // 4) Smart fallback based on HTML element role & current page context
  const pageHelp = resolvePageHelp(pathname);
  if (tag === "input" || tag === "textarea") {
    const inputType = (interactive as HTMLInputElement).type || "text";
    const fieldName = rawLabel || (interactive as HTMLInputElement).name || (locale === "fa" ? "فیلد ورودی" : "Input Field");
    return {
      entry: {
        titleFa: `فیلد ورودی: ${fieldName}`,
        titleEn: `Input Field: ${fieldName}`,
        summaryFa:
          inputType === "file"
            ? "از این بخش فایل موردنظر خود (مانند اکسل یا CSV) را از رایانه انتخاب و بارگذاری کنید."
            : inputType === "checkbox"
            ? `با تیک‌زدن یا برداشتن تیک گزینه «${fieldName}»، این ویژگی در فرم فعال یا غیرفعال می‌شود.`
            : `مقدار متنی یا عددی مربوط به «${fieldName}» را در این کادر وارد کنید تا در عملیات این فرم استفاده شود.`,
        summaryEn: `Enter or toggle the value for "${fieldName}" inside this form (${pageHelp.titleEn}).`,
      },
      elementLabel: fieldName,
      tagHint: "input",
    };
  }

  if (tag === "select") {
    const selLabel = rawLabel || (locale === "fa" ? "فهرست انتخابی" : "Dropdown Selector");
    return {
      entry: {
        titleFa: `منوی انتخابی: ${selLabel}`,
        titleEn: `Selector: ${selLabel}`,
        summaryFa: `با باز کردن این فهرست، گزینه موردنظر برای «${selLabel}» را انتخاب کنید تا داده‌ها و تنظیمات صفحه بر اساس آن به‌روز شوند.`,
        summaryEn: `Choose an option from this dropdown to update data or settings in ${pageHelp.titleEn}.`,
      },
      elementLabel: selLabel,
      tagHint: "select",
    };
  }

  if (tag === "table" || tag === "th") {
    return {
      entry: {
        titleFa: rawLabel ? `جدول / ستون «${rawLabel}»` : "جدول نمایش داده‌ها",
        titleEn: rawLabel ? `Table / Column: ${rawLabel}` : "Data Table",
        summaryFa:
          "ردیف‌های داده را نمایش می‌دهد. در جداول سازمانی می‌توانید روی سرستون‌ها برای مرتب‌سازی کلیک کنید، در جدول جستجو نمایید، به صفحات بعدی بروید و ردیف جمع کل را ببینید.",
        summaryEn:
          "Displays structured rows. Click column headers to sort, search across rows, paginate, or inspect summary totals.",
      },
      elementLabel: rawLabel || "Table",
      tagHint: "table",
    };
  }

  if (tag === "button" || interactive.getAttribute("role") === "button") {
    return {
      entry: {
        titleFa: rawLabel ? `دکمه «${rawLabel}»` : "دکمه عملیاتی",
        titleEn: rawLabel ? `Button: ${rawLabel}` : "Action Button",
        summaryFa: `این دکمه عملیات مربوط به «${rawLabel || "بخش جاری"}» را در صفحه «${pageHelp.titleFa}» اجرا می‌کند.`,
        summaryEn: `Triggers the "${rawLabel || "current"}" action inside ${pageHelp.titleEn}.`,
      },
      elementLabel: rawLabel || "Button",
      tagHint: "button",
    };
  }

  // Card / Form / Container fallback
  return {
    entry: {
      titleFa: pageHelp.titleFa,
      titleEn: pageHelp.titleEn,
      summaryFa: pageHelp.purposeFa,
      summaryEn: pageHelp.purposeEn,
      stepsFa: pageHelp.howToUseFa,
      stepsEn: pageHelp.howToUseEn,
    },
    elementLabel: rawLabel || (locale === "fa" ? pageHelp.titleFa : pageHelp.titleEn),
    tagHint: "container",
  };
}
