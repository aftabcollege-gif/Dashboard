# دیکشنری داده (Data Dictionary) و جدول فرمول‌های رسمی شاخص‌های Process Intelligence و BPMN

- **نسخه دیکشنری داده:** `v1.0.0`
- **نسخه فرمول‌های KPI و امتیاز گلوگاه:** `v1.0.0`
- **مبنای کد:** بازرسی کامل `bpmn_analytics.py`، `process_intelligence.py`، `process_mining_v13.py`، `bottleneck_rules.py`، `etl_engine.py`، `BpmnProcessViewer.tsx` و `process-intelligence/page.tsx` روی شاخه `arena/590acc8b-dashboard`

---

## ۱. قرارداد داده و نگاشت ۱۳ ستون کانونیک (Canonical Data Contract)

> **اصل حاکمیتی:** نگاشت خودکار ستون‌ها صرفاً به‌عنوان **پیشنهاد توضیح‌پذیر همراه با امتیاز اطمینان و تشخیص ابهام** تولید می‌شود و بدون تایید صریح کاربر (یا ثبت نگاشت تاییدشده در `ProcessDatasetMapping` / `ProcessDatasetLink` / `bpmn_config.mapping_confirmed`) به‌عنوان نگاشت نهایی تاییدشده تلقی نمی‌شود.

| # | کلید کانونیک | نام فارسی مرجع | نامزدهای فارسی / انگلیسی پشتیبانی‌شده | نوع منطقی | الزامی برای | قواعد سخت‌گیرانه قرارداد داده |
|---|---|---|---|---|---|---|
| 1 | `process_name` | نام فرایند | `نام فرایند`, `نام فرآیند`, `process_name`, `workflow_name`, `process_title` | رشته متنی | تفکیک چندفرایند | اگر جدول تک‌فرایندی باشد اختیاری است؛ در حالت `__ALL__` در `PARTITION BY` همراه با `object_id` استفاده می‌شود تا `object_id`های هم‌نام بین دو فرایند تداخل نکنند. |
| 2 | `step_name` | نام گام | `نام گام`, `مرحله فرآیند`, `نام مرحله`, `گامهای هر فرایند`, `step_name`, `activity_name`, `stage_name`, `task_name` | رشته متنی | **الزامی** برای همه تحلیل‌ها | مقادیر خالی/NULL حذف نمی‌شوند؛ در کنترل کیفیت (`missing_step_count`) گزارش می‌شوند. |
| 3 | `entered_at` | زمان ورود به کارتابل | `زمان ورود به کارتابل`, `زمان ورود`, `تاریخ ورود`, `entered_at`, `entry_time`, `start_time`, `event_time` | Timestamp / جلالی | ردیابی زمانی، تقویمی چرخه، راستی‌آزمایی ترتیب `id` | منطقه زمانی و مقدار خام حفظ می‌شود؛ رشته‌های نامعتبر بدون حذف در DQ شمارش می‌شوند. |
| 4 | `exited_at` | زمان خروج از کارتابل | `زمان خروج از کارتابل`, `زمان خروج`, `تاریخ خروج`, `exited_at`, `exit_time`, `end_time`, `completed_at` | Timestamp / جلالی | چرخه تقویمی و همخوانی زمانی با `entered_at` | هرگز برای بازمحاسبه و جایگزینی `زمان انتظار واقعی` استفاده نمی‌شود. |
| 5 | `assignee_name` | نام فرد | `نام فرد`, `نام فرد در کارتابل`, `نام کارشناس`, `assignee_name`, `actor_name`, `assignee`, `actor` | رشته متنی | کارتابل و تحلیل فردی | در صورت اعمال CLS/Masking روی ستون، جستجو و گروه‌بندی هم باید مقید به CLS باشد. |
| 6 | `org_post` | پست سازمانی | `پست سازمانی`, `سمت`, `نقش`, `assignee_role`, `actor_role`, `org_post`, `position`, `role` | رشته متنی | مقایسه هم‌رده (Peer Comparison) و تحلیل پست | مبنای گروه‌بندی مقایسه هم‌رده‌های سازمانی است. |
| 7 | `office_name` | دفتر محل خدمت | `دفتر محل خدمت`, `دفتر`, `office_name`, `office`, `department`, `unit`, `واحد سازمانی` | رشته متنی | تحلیل سازمانی سطح دفتر | در صورت نبود ستون اختصاصی «دفتر محل خدمت» و وجود `department` با حفظ تمایز نگاشت می‌شود. |
| 8 | `deputy_name` | معاونت محل خدمت | `معاونت محل خدمت`, `معاونت`, `deputy_name`, `deputy`, `vice_presidency`, `directorate` | رشته متنی | تحلیل سازمانی سطح معاونت | مجزا از `office_name` برای تجمیع کلان صف و تاخیر معاونت‌ها. |
| 9 | `object_id` | شناسه درخواست / پرونده | `object_id`, `request_id`, `case_id`, `instance_id`, `request_code`, `شناسه درخواست`, `کد درخواست` | رشته/شناسه | **الزامی** برای KPI پرونده‌محور، مسیر، حلقه، FPY، چرخه عمر | یکتایی و تداخل بین منابع/فرایندها بررسی و در DQ گزارش می‌شود. |
| 10 | `row_id` | شناسه ردیف رویداد | `id`, `row_id`, `event_id`, `log_id`, `شناسه ردیف`, `ردیف` | عددی / ترتیبی | ترتیب رویدادها (پس از راستی‌آزمایی با زمان‌ها) | ترتیب صعودی `id` پیش از استفاده علیه `entered_at` راستی‌آزمایی می‌شود؛ تعداد وارونگی‌ها (`id_timestamp_inversions_count`) گزارش می‌شود. |
| 11 | `standard_time` | زمان استاندارد | `زمان استاندارد`, `سقف مجاز`, `standard_time`, `sla_hours`, `sla`, `target_hours` | عددی مثبت | محاسبه انحراف، درصد خارج از استاندارد و مقایسه با انتظار | **هرگز** با ۲۴ ساعت جایگزین نمی‌شود؛ NULL/صفر/منفی/غیرعددی در DQ ثبت و از مخرج انحراف استاندارد کنار گذاشته می‌شوند. با `زمان انتظار` و `زمان کار` یکسان نیست. |
| 12 | `wait_time` | زمان انتظار واقعی | `زمان انتظار واقعی`, `مدت انتظار`, `wait_hours`, `wait_time`, `actual_wait`, `duration_hours` | عددی غیرمنفی | **الزامی** برای کلیه شاخص‌های زمانی انتظار | **هرگز** از اختلاف `exited_at - entered_at` بازتولید نمی‌شود؛ ارقام فارسی/عربی (`۱۲٫۵`) پارس و مقادیر منفی/NULL/غیرعددی در DQ ثبت می‌شوند. |
| 13 | `status` | وضعیت | `وضعیت`, `وضعیت درخواست`, `status`, `state` | دسته‌ای ۳حالته | وضعیت گام، وضعیت کل پرونده، FPY، صف درگردش | مقادیر کانونیک مجاز: `خاتمه یافته` و `درگردش`؛ سایر مقادیر (و NULL) بدون حذف به `نامشخص` و گزارش `unexpected_status_values` می‌روند (با پشتیبانی اختیاری از معادل‌های سفارشی برای سازگاری عقب‌رو در گزارش DQ). |

---

## ۲. جدول فرمول‌های رسمی شاخص‌ها (`KPI Formula Table v1.0.0`)

### ۲.۱ قرارداد تبدیل واحد و دقت محاسبه
- ضریب واحد پایه به واحد نمایش: `display_val = raw_val * unit_factor(source_unit, display_unit)` (پیش‌فرض: `hours -> hours = 1.0`, `minutes -> hours = 1/60`, `seconds -> hours = 1/3600`, `days -> hours = 24.0`).
- **حفظ دقت کامل:** تمام محاسبات تجمعی، صدک‌ها (`QUANTILE_CONT`) و مقایسه‌های آزمون Python vs SQL روی مقدار ممیز شناور خام (`*_raw`) انجام می‌شود و گردکردن صرفاً برای فیلدهای نمایشی انجام می‌گیرد.

### ۲.۲ شاخص‌های زمانی گام — رویدادمحور (`Event-based`) و پرونده‌محور (`Object-based`)
فرض: برای گام $s$ مجموعه رویدادهای دارای `wait_time` معتبر عددی غیرمنفی را $E_s^{(w)}$ و مجموعه شناسه‌های پرونده مجزای بازدیدکننده گام را $O_s$ می‌نامیم.

| شناسه KPI | سطح | فرمول دقیق | مخرج / شرط اعتبار | یادداشت معنایی |
|---|---|---|---|---|
| `event_count` | رویداد | $\|E_s\|$ | کل رویدادهای گام (شامل تکرارهای معتبر گام) | تکرار گام (`تکرار گام`) ردیف تکراری خطا نیست. |
| `event_avg_wait` | رویداد | $\frac{1}{\|E_s^{(w)}\|} \sum_{e \in E_s^{(w)}} w_e$ | $E_s^{(w)} \neq \emptyset$ | میانگین انتظار در سطح رخدادهای کارتابل |
| `event_median_wait` | رویداد | $\text{QUANTILE\_CONT}(w_e, 0.50)$ روی $E_s^{(w)}$ | $E_s^{(w)} \neq \emptyset$ | میانه رویدادمحور |
| `event_p90_wait` | رویداد | $\text{QUANTILE\_CONT}(w_e, 0.90)$ روی $E_s^{(w)}$ | $E_s^{(w)} \neq \emptyset$ | صدک ۹۰ رویدادمحور |
| `event_p95_wait` | رویداد | $\text{QUANTILE\_CONT}(w_e, 0.95)$ روی $E_s^{(w)}$ | $E_s^{(w)} \neq \emptyset$ | صدک ۹۵ رویدادمحور |
| `event_max_wait` | رویداد | $\max_{e \in E_s^{(w)}} w_e$ | $E_s^{(w)} \neq \emptyset$ | بیشینه انتظار رویداد در گام |
| `event_sum_wait` | رویداد | $\sum_{e \in E_s^{(w)}} w_e$ | $E_s^{(w)}$ | مجموع زمان انتظار ثبت‌شده رویدادها |
| `object_step_wait(o, s)` | پرونده×گام | $W_{o,s} = \sum_{e \in E_{o,s}^{(w)}} w_e$ | برای هر $(o, s)$ دارای حداقل یک انتظار معتبر | **تجمیع اولیه در سطح `object_id`** پیش از میانگین‌گیری بین پرونده‌ها |
| `object_count` | پرونده | $\|O_s\|$ | تعداد یکتای `object_id` در گام $s$ | تعداد پرونده‌های عبورکرده یا متوقف در گام |
| `object_avg_wait` | پرونده | $\frac{1}{\|O_s^{(w)}\|} \sum_{o \in O_s^{(w)}} W_{o,s}$ | $O_s^{(w)} \neq \emptyset$ | میانگین زمان انتظاری که هر پرونده در گام $s$ تجربه کرده (متفاوت از Event avg هنگام تکرار گام!) |
| `object_median_wait` | پرونده | $\text{QUANTILE\_CONT}(W_{o,s}, 0.50)$ | $O_s^{(w)} \neq \emptyset$ | میانه پرونده‌محور |
| `object_p90_wait` | پرونده | $\text{QUANTILE\_CONT}(W_{o,s}, 0.90)$ | $O_s^{(w)} \neq \emptyset$ | صدک ۹۰ پرونده‌محور |
| `object_p95_wait` | پرونده | $\text{QUANTILE\_CONT}(W_{o,s}, 0.95)$ | $O_s^{(w)} \neq \emptyset$ | صدک ۹۵ پرونده‌محور |
| `object_max_wait` | پرونده | $\max_{o \in O_s^{(w)}} W_{o,s}$ | $O_s^{(w)} \neq \emptyset$ | بیشترین مجموع انتظار یک پرونده در گام $s$ |
| `object_sum_wait` | پرونده | $\sum_{o \in O_s^{(w)}} W_{o,s}$ | برابر با `event_sum_wait` زمانی که همه `object_id`ها مقدار معتبر دارند | مجموع انتظار کل پرونده‌ها در گام |

### ۲.۳ شاخص‌های زمان استاندارد و انحراف از استاندارد
مجموعه رویدادهای دارای هر دو مقدار معتبر `wait_time >= 0` و `standard_time > 0` را $E_s^{(std)}$ می‌نامیم.

| شناسه KPI | فرمول دقیق | رفتار در نبود/NULL/صفر/منفی استاندارد |
|---|---|---|
| `standard_avg` | $\frac{1}{\|E_s^{(std>0)}\|} \sum_{e \in E_s^{(std>0)}} std_e$ | در نبود مقادیر معتبر `null` برگردانده می‌شود (هرگز `24` یا `0` جایگزین نمی‌شود). |
| `event_deviation_avg` | $\frac{1}{\|E_s^{(std)}\|} \sum_{e \in E_s^{(std)}} (w_e - std_e)$ | `null` اگر $\|E_s^{(std)}\| = 0$ |
| `event_deviation_pct` | $\frac{1}{\|E_s^{(std)}\|} \sum_{e \in E_s^{(std)}} \frac{w_e - std_e}{std_e} \times 100$ | `null` اگر $\|E_s^{(std)}\| = 0$ |
| `event_out_of_standard_count` | $\|\{e \in E_s^{(std)} : w_e > std_e\}\|$ | `0` اگر ستون نباشد، همراه با `standard_evaluated_count = 0` |
| `event_out_of_standard_pct` | $\frac{\text{event\_out\_of\_standard\_count}}{\|E_s^{(std)}\|} \times 100$ | `null` اگر $\|E_s^{(std)}\| = 0$ |
| `object_any_visit_breach_pct` | $\frac{\|\{o \in O_s^{(std)} : \exists e \in E_{o,s}^{(std)}, w_e > std_e\}\|}{\|O_s^{(std)}\|} \times 100$ | درصد پرونده‌هایی که حداقل در یک مراجعه به گام از استاندارد عبور کرده‌اند. |
| `object_total_wait_breach_pct` | $\frac{\|\{o \in O_s^{(std)} : W_{o,s} > \overline{std}_{o,s}\}\|}{\|O_s^{(std)}\|} \times 100$ | درصد پرونده‌هایی که مجموع انتظارشان در گام از سقف استاندارد بیشتر شده است. |

### ۲.۴ شاخص‌های وضعیت گام و وضعیت کل فرایند (`خاتمه یافته` / `درگردش` / `نامشخص`)
- **وضعیت گام (Event-level):**
  - `finished`: مقدار نرمال‌شده در `{"خاتمه یافته"}` (و در حالت غیرسخت‌گیرانه معادل‌های تاییدشده، همراه با گزارش تعداد غیرکانونیک در DQ)
  - `in_progress`: مقدار نرمال‌شده در `{"درگردش"}` (یا معادل‌های فعال)
  - `unknown`: هر مقدار دیگر یا `NULL`/خالی
- **وضعیت کل فرایند برای هر `object_id` (Object-level Lifecycle):**
  - با ترتیب قطعی رویدادهای `object_id`:
    - `active_count = count(status == in_progress)`
    - `unknown_count = count(status == unknown)`
    - اگر `active_count > 1`: ثبت تداخل `multi_active_object_id` در DQ بدون حذف؛ وضعیت کل `درگردش` با پرچم `has_multi_active_conflict = true`.
    - اگر `active_count == 1`: وضعیت کل = **`درگردش`** (حتی اگر گام‌های قبلی `خاتمه یافته` باشند!).
    - اگر `active_count == 0 AND unknown_count == 0 AND latest_event_status == finished`: وضعیت کل = **`خاتمه یافته`** (در صورت اتصال مدل BPMN و تعریف گام پایانی، انطباق با پایانی نیز در `model_end_reached` گزارش می‌شود).
    - در غیر این صورت: وضعیت کل = **`نامشخص`**.

### ۲.۵ شاخص‌های مسیر، برگشت، تکرار گام، FPY و چرخه تقویمی vs مجموع انتظار
- **چرخه تقویمی (`calendar_cycle_hours`):** $\frac{\text{last\_ts}(o) - \text{first\_ts}(o)}{3600}$ فقط برای `object_id`های دارای Timestamp معتبر؛ **هرگز** با `object_total_wait_hours` ($=\sum_e w_e$) یکسان فرض نمی‌شود.
- **تکرار گام (`revisit`):** رویداد $k$-ام گام $s$ برای همان `object_id` که $k > 1$.
- **حلقه مستقیم (`self_loop`):** $step_{i} == step_{i-1}$.
- **برگشت به گام قبلی (`backward_step`):** انتقال $(s_{i-1} \to s_i)$ که $s_i$ پیش‌تر در ردپای همان `object_id` دیده شده ($\text{first\_seen\_seq}(s_i) < \text{first\_seen\_seq}(s_{i-1})$) یا رتبه توپولوژیک آن در مدل BPMN عقب‌تر از $s_{i-1}$ است.
- **First Pass Yield (`FPY`):**
  $$\text{FPY\%} = \frac{\|\{o : \text{overall\_status}(o)=\text{finished} \land \text{revisit\_count}(o)=0 \land \text{self\_loop\_count}(o)=0 \land \text{backtrack\_count}(o)=0 \land \neg\text{multi\_active}(o)\}\|}{\|\{o : \text{overall\_status}(o)=\text{finished} \land \neg\text{multi\_active}(o)\}\|} \times 100$$
  - فقط روی پرونده‌های با خاتمه قطعی و مسیر بدون برگشت/تکرار محاسبه می‌شود؛ همراه با `fpy_numerator`، `fpy_denominator` و `fpy_reliability_status`.

### ۲.۶ شاخص‌های امتیاز گلوگاه چندبعدی (`Multi-Category Bottleneck v1.0.0`)
- امتیاز هر گام از ترکیب وزن‌دار ۶ دسته (با وزن‌های قابل پیکربندی در `ProcessBottleneckRule` / `BpmnBottleneckRule` و tie-break قطعی `(score DESC, out_of_standard_pct DESC, object_avg_wait DESC, step_name ASC)`):
  1. `time_score` (زمان): نرمال‌سازی از `object_avg_wait`، `p90_wait` و `out_of_standard_pct`
  2. `volume_score` (ترافیک/صف): نرمال‌سازی از `in_progress_count`، `flow_share_pct` و نسبت صف به کل
  3. `conditional_score` (شرطی/انشعاب): میزان تمرکز و تاخیر اضافی روی شاخه انشعابی منتهی/خارج‌شده از گام
  4. `rework_score` (برگشت/حلقه تکرار): نرخ بازگشت، حلقه مستقیم و زمان انتظار اضافه ناشی از تکرار
  5. `organizational_score` (سازمانی/فردی): تمرکز بار روی تعداد کم افراد و پراکندگی نسبت به هم‌رده‌های `پست سازمانی`
  6. `episodic_score` (مقطعی/جهشی): جهش بازه زمانی ($\ge 1.75\times$ خط پایه) یا نسبت دنباله سنگین $P95 / \text{Median}$
