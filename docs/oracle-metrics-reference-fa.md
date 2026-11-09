# مرجع کوئری‌های سنجه‌های Oracle در OraPulse

> **وضعیت:** صرفاً بررسی و مستندسازی. این سند با مطالعه درخت کد منبع OraPulse (شاخه `main`، commit `392e9b2`) و مستندات Oracle Database 19c تهیه شده است. هنگام نگارش آن هیچ کد برنامه‌ای تغییر داده نشد، هیچ migrationای اجرا نشد و با هیچ هدف Oracle تحت نظارت ارتباط برقرار نشد. مواردی که نتوانسته‌ایم از کد منبع یا مستندات Oracle تأیید کنیم، صریحاً مشخص شده‌اند.

---

## 1. مقدمه

### 1.1 هدف

OraPulse یک برنامه فقط‌خواندنی برای پایش ناوگان Oracle است. تمام دانسته‌های آن درباره یک پایگاه‌داده تحت نظارت، از مجموعه‌ای کوچک و ثابت از دستورهای SQL حاصل می‌شود که فرایند مستقل collector در برابر هر هدف ثبت‌شده اجرا می‌کند و نتیجه را در schema مرکزی OraPulse ذخیره می‌کند. این دستورها مرز میان OraPulse و پایگاه‌داده تحت نظارت را تشکیل می‌دهند: آن‌ها تعیین می‌کنند OraPulse به چه پرسش‌های تشخیصی می‌تواند پاسخ دهد، چه مقدار بار به هدف اضافه می‌کند و به چه privilegeها و دسترس‌پذیری viewها وابسته است.

این سند مرجع معتبر این دستورهاست. برای هر دستور SQL که به یک هدف تحت نظارت می‌رسد، به این پرسش‌ها پاسخ می‌دهد:

- کجا تعریف و کجا اجرا می‌شود؛
- با چه ورودی‌هایی، چند وقت یک‌بار و با چه محدودیت‌هایی فراخوانی می‌شود؛
- هر ستون انتخاب‌شده در Oracle 19c چه معنایی و چه واحدی دارد و مقدار آن snapshot لحظه‌ای است، شمارنده‌ای تجمعی است یا نرخ؛
- OraPulse نتیجه را چگونه تبدیل و ذخیره می‌کند و از طریق API و frontend چگونه در دسترس قرار می‌دهد؛
- اعداد را چگونه می‌توان به‌درستی تفسیر کرد — و چگونه ممکن است گمراه‌کننده باشند؛
- چه چیزهایی جمع‌آوری **نمی‌شوند** و در نتیجه امروز به کدام پرسش‌های پایش نمی‌توان پاسخ داد.

مخاطبان: مهندسانی که با SQL و پایش عمومی پایگاه‌داده آشنایند، اما همه viewهای کارایی Oracle را از حفظ نمی‌دانند.

### 1.2 دامنه

در دامنه:

- تمام دستورهای SQL که collector یا مدیر اتصال سمت هدف در برابر یک **پایگاه‌داده Oracle تحت نظارت** اجرا می‌کند (`backend/src/orapulse/oracle/*.py`)؛
- پرس‌وجوهایی که لایه ماندگاری خود OraPulse در برابر **schema مرکزی OraPulse** اجرا می‌کند، فقط تا جایی که برای توضیح داده‌های ذخیره‌شده و نحوه خواندن دوباره آن‌ها لازم باشد (این‌ها پرس‌وجوهای هدف نیستند)؛
- تناوب scheduler، محدودیت تعداد ردیف‌ها، قواعد نرمال‌سازی، نرخ‌های مشتق‌شده، جدول‌های ذخیره‌سازی و قابلیت‌های API/frontend که از نتایج استفاده می‌کنند.

خارج از دامنه:

- قابلیت‌های Oracle که OraPulse استفاده نمی‌کند (AWR، ASH، `DBA_HIST_*`، SQL Monitor، Tuning/Diagnostics Pack). هیچ دستور مخزنی به آن‌ها ارجاع نمی‌دهد؛ این مورد با جست‌وجوی کل درخت کد backend برای شناسه‌های `V$`، `GV$`، `V_$`، `DBA_`، `ALL_`، `DBA_HIST`، `AWR` و `ASH` بررسی شده است.
- دستورهای SQLای که workloadهای خود پایگاه‌داده تحت نظارت اجرا می‌کنند. OraPulse آن‌ها را مشاهده می‌کند، اما هرگز نمی‌خواند یا دوباره اجرا نمی‌کند.
- هر چیزی که frontend OraPulse بتواند در مرورگر از سری‌های ذخیره‌شده استخراج کند (درون‌یابی نمودار، نشانگرهای شکاف)؛ مگر در مواردی که بر تفسیر اثر بگذارد.

### 1.3 نسخه‌های پشتیبانی‌شده و فرض‌های بیان‌شده

| فرض | جزئیات |
|---|---|
| نسخه هدف | Oracle Database 19c به‌عنوان هدف اعلام شده است (`docs/README.md`، اجرای زنده در 2026-11-03). SQL به Oracle 12c یا جدیدتر نیاز دارد، زیرا از `FETCH FIRST n ROWS ONLY` استفاده می‌کند. |
| توپولوژی | تک‌نمونه‌ای و غیر-RAC. OraPulse هیچ پرس‌وجوی `GV$`، انتخاب ستون `INST_ID` یا تجمیع بین‌نمونه‌ای ندارد. |
| مدل container | رفتار CDB/PDB در هیچ پرس‌وجویی **بررسی نمی‌شود**: هیچ دستوری `CON_ID` را فیلتر یا برمی‌گزیند و پرس‌وجوی هویت نیز تعلق به `CDB$ROOT`/PDB را گزارش نمی‌کند. رفتار هدفی که سرویس آن به یک PDB می‌رسد، در بخش 7.3 تأییدنشده ذکر شده است. |
| مدل privilege | به حساب هدف، دسترسی خواندن به اشیای مشخص `V_$` و `DBA_` که در `docs/oracle-privileges.md` آمده‌اند داده شده است. OraPulse هرگز در برابر هدف DDL، DML، grant یا `ALTER SESSION` اجرا نمی‌کند. |
| درایورها | SQLAlchemy 2.x روی python-oracledb؛ ایجاد اتصال محدودشده است (مهلت اتصال TCP برابر 5 s، مهلت هر فراخوانی برابر 10 s، مقدار `stmtcachesize=0` و `NullPool`). |
| تاریخچه | تاریخچه سمت Oracle (AWR/ASH) هرگز خوانده نمی‌شود. همه تحلیل‌های تاریخی در OraPulse از نمونه‌های ذخیره‌شده خود OraPulse محاسبه می‌شوند؛ این نمونه‌ها از شروع جمع‌آوری آغاز می‌شوند و بر اساس `ORAPULSE_METRICS_RETENTION_DAYS` (پیش‌فرض 90) نگه‌داری می‌شوند. |
| زمان | زمان نمونه‌ها به‌صورت UTC-naive برچسب‌گذاری و در ستون‌های ساده Oracle از نوع `TIMESTAMP` ذخیره می‌شود. |

---

## 2. معماری جمع‌آوری سنجه‌ها

### 2.1 فرایندها

OraPulse دو نقطه ورود مستقل دارد:

| فرایند | نقطه ورود | با هدف‌های تحت نظارت ارتباط دارد؟ |
|---|---|---|
| API | `orapulse-api` (FastAPI، SQLAlchemy همگام) | خیر. فقط وضعیت ذخیره‌شده را ارائه می‌کند. |
| Collector | `orapulse-collector` (worker مستقل) | بله — تنها فرایندی است که اتصال به هدف‌ها را باز می‌کند. |

API برای هر web worker یک collector راه‌اندازی نمی‌کند و اعتبارنامه‌های هدف فقط در مسیر collector/مدیر اتصال رمزگشایی می‌شوند. گذرواژه‌های هدف در حالت سکون با Fernet رمزگذاری شده‌اند و هرگز از API بازگردانده نمی‌شوند.

### 2.2 برقراری اتصال و اعمال دسترسی فقط‌خواندنی

1. `TargetConnection` (`oracle/connections.py`) میزبان، درگاه، نام سرویس، نام کاربری، گذرواژه رمزگذاری‌شده و یک `AuthenticationMode` را در خود دارد (`password` یا `sysdba` که به کاربر صریح `SYS` و `environment=development` محدود شده است).
2. `TargetConnectionManager._create_engine` یک موتور SQLAlchemy با `NullPool`، `pool_pre_ping=True`، `hide_parameters=True`، مهلت اتصال TCP برابر 5 s و `call_timeout` برابر 10 s روی اتصال خام python-oracledb می‌سازد. مقدار `stmtcachesize=0` حافظه نهان دستورها را غیرفعال می‌کند، چون هر دستور حداکثر چند بار در دقیقه اجرا می‌شود.
3. در هر رویداد `begin` مربوط به SQLAlchemy، مدیر اتصال با یک cursor خام DBAPI دستور `SET TRANSACTION READ ONLY` را اجرا می‌کند (AUX-001). هر تلاش برای نوشتن در آن تراکنش با `ORA-01456` شکست می‌خورد.
4. ظرفیت از سه جهت محدود است: حداکثر 64 موتور هدف ثبت‌شده، 1 جمع‌آوری هم‌زمان برای هر هدف (`_MAX_PER_TARGET`) و 16 اتصال هم‌زمان به هدف برای هر فرایند (`_MAX_GLOBAL`). گرفتن یک slot با مهلت اتصال 5 s محدود می‌شود؛ در صورت شکست، به‌جای انتظار نامحدود `TimeoutError` صادر می‌شود.
5. اگر پیکربندی یک هدف تغییر کند، موتور جدیدی ساخته می‌شود؛ موتور قدیمی فقط پس از رسیدن شمارنده leaseهای فعال آن به صفر dispose می‌شود.

### 2.3 زمان‌بندی

Collector یک lease مرکزی یکتا (`op_collector_lease`، با نام `main`) را در اختیار دارد تا در هر لحظه فقط یک فرایند collector روی ناوگان فعال باشد. این فرایند هر lease/3 ثانیه lease را تمدید می‌کند و برای یافتن کارهای سررسیدشده هر `ORAPULSE_COLLECTOR_POLL_INTERVAL_SECONDS` (پیش‌فرض 1 s) یک‌بار polling می‌کند.

- هدف‌های فعال به‌ترتیب ID شناسایی می‌شوند؛ در هر چرخه حداکثر 64 هدف.
- `op_collection_schedules` مقدار `next_attempt_at` را برای هر `(target, group)` نگه می‌دارد. گروه زمانی سررسید شده است که `next_attempt_at <= now` باشد.
- در هر polling حداکثر یک گروه برای هر هدف اعزام می‌شود (`_dispatch_due`)؛ نخستین گروه واجد شرایط بر اساس ترتیب تعریف `MetricGroup` انتخاب می‌شود — `identity`، `sessions`، `workload`، `waits`، `memory`، `storage`، `top_sql` — بنابراین کار هویت در اولویت است.
- برای پخش بار ناوگان، هنگام اعزام مقدار jitter برابر با `uniform(0, ORAPULSE_COLLECTOR_JITTER_SECONDS)` (پیش‌فرض 3 s) افزوده می‌شود.
- شکست‌ها `next_attempt_at` را به‌اندازه `min(backoff_max, backoff_base * 2 ** min(failures - 1, 12))` جلو می‌برند — مقدار پیش‌فرض از 15 s شروع می‌کند و تا 900 s دوبرابر می‌شود.
- `ThreadPoolExecutor(max_workers=ORAPULSE_COLLECTOR_CONCURRENCY)` (پیش‌فرض 12، حداکثر 16) گروه‌ها را اجرا می‌کند؛ `_active_targets` مانع اجرای هم‌زمان دوباره یک هدف می‌شود، حتی اگر چند گروه آن سررسید شده باشند.
- هشدارها درون collector دارنده lease، هر `ORAPULSE_COLLECTOR_ALERT_INTERVAL_SECONDS` (پیش‌فرض 30 s) و فقط با استفاده از وضعیت ذخیره‌شده ارزیابی می‌شوند.

تناوب پیش‌فرض، از `core/config.py`:

| گروه | تنظیم | پیش‌فرض | بازه مجاز |
|---|---|---|---|
| identity | `collector_identity_interval_seconds` | 30 s | 5–3600 |
| sessions | `collector_sessions_interval_seconds` | 15 s | 5–3600 |
| workload | `collector_workload_interval_seconds` | 20 s | 5–3600 |
| waits | `collector_waits_interval_seconds` | 45 s | 5–3600 |
| memory | `collector_memory_interval_seconds` | 60 s | 5–3600 |
| storage | `collector_storage_interval_seconds` | 300 s | 10–86400 |
| top_sql | `collector_top_sql_interval_seconds` | 60 s | 10–3600 |

سایر محدودیت‌های جمع‌آوری: `collector_max_rows` = 100 (1–200)، `collector_sql_max_rows` = 50 (1–100)، `collector_sql_text_enabled` = `false`، `collector_sql_text_max_chars` = 1000 (50–1000).

با تناوب پیش‌فرض، از هر هدف در هر ساعت 752 اجرای گروه و حدود 2,056 دستور SQL منفرد انجام می‌شود (پیش از اجرای هر گروه غیر از identity، دستور identity نیز اجرا می‌شود)، یعنی تقریباً 0.6 دستور در ثانیه برای هر هدف. بخش 7.5 سربار حاصل را بررسی می‌کند.

### 2.4 اجرای پرس‌وجو و محدودیت نتایج

تمام SQLها ثابت‌های زمان کامپایل در `GROUP_QUERY_PARTS` هستند. SQLای که کاربر فراهم کرده باشد، `EXECUTE IMMEDIATE` یا درون‌گذاری شناسه وجود ندارد.

`oracle/collector.py` برای یک گروه کارهای زیر را انجام می‌دهد:

1. دستور identity (METRIC-001) — همیشه و برای هر گروه اجرا می‌شود تا نمونه به پایگاه‌داده/نمونه/نسل راه‌اندازی مشخصی منتسب شود.
2. هر بخش از گروه، به‌ترتیب تعریف و هرکدام درون `try` جداگانه اجرا می‌شوند تا در دسترس نبودن یک view باعث شکست گروه نشود.
3. برای یک بخش محدودشده، پارامترها `{"row_limit": limit}` هستند که `limit` برای گروه `top_sql` برابر `collector_sql_max_rows` و برای همه گروه‌های دیگر برابر `collector_max_rows` است. محدودیت بخش یا با bind به نام `:row_limit` در بند `FETCH FIRST` اعمال می‌شود یا با یک ثابت مشخص (پرس‌وجوی waits از `FETCH FIRST 20 ROWS ONLY` استفاده می‌کند).
4. ردیف‌ها با `fetchmany(limit + 1)` خوانده می‌شوند. اگر بیش از `limit` ردیف برگردد، بخش با وضعیت `invalid_result` ثبت و ردیف‌هایش حذف می‌شوند. توجه کنید در یک دستور *محدودشده*، مقدار ارسالی به `fetchmany` همان مقداری است که به `FETCH FIRST` bind شده؛ بنابراین Oracle نمی‌تواند ردیف اضافه را برگرداند و این کنترل هرگز فعال نمی‌شود: نتیجه محدودشده به‌صورت بی‌صدا با bind بریده می‌شود. این کنترل فقط برای بخش‌های نامحدود مؤثر است که مجموعه نتایجشان ذاتاً کوچک (حداکثر چند ردیف) است. بخش 8.5 را ببینید.
5. نتیجه هر بخش به یک `CapabilityStatus` و در صورت شکست به یک `CollectionErrorCategory` ایمن (هرگز متن خام خطای Oracle) طبقه‌بندی می‌شود.
6. ردیف‌های بخش‌های `diagnostics`، `tablespaces`، `temporary` و `top_sql` نگه داشته می‌شوند تا به‌عنوان snapshot جزئیات ذخیره شوند؛ برای بقیه مقادیر سنجه تولید می‌شوند.
7. وقتی دست‌کم یک بخش غیر از identity در دسترس باشد، `success` برابر true است؛ اگر هر بخشی (از جمله identity) در دسترس نباشد، `partial` برابر true است. بنابراین یک اجرا می‌تواند `partial` باشد و همچنان نمونه‌های قابل استفاده تولید کند.

### 2.5 نرمال‌سازی و مقادیر مشتق‌شده

نرمال‌سازی در `oracle/metrics.py` انجام می‌شود:

| گروه | نرمال‌سازی |
|---|---|
| identity | فیلدهای متنی محدودشده + اثرانگشت SHA-256 روی `dbid\|database_name\|instance_name\|instance_number\|startup_time`. |
| sessions (`summary`) | مقداردهی اولیه `active`/`inactive`/`other` با صفر، جمع‌کردن شمارش‌های برگشتی و ابتدا تولید `sessions.total` به‌صورت مجموع. |
| sessions (`diagnostics`) | نرمال‌سازی نمی‌شود؛ ردیف‌ها به‌صورت snapshot ذخیره می‌شوند. |
| sessions (`resource_limits`) | `resource_name` به `sessions`/`processes` casefold می‌شود؛ `current_utilization` با نام `sessions.utilization` ذخیره می‌شود؛ `limit_value` اگر عددی و > 0 باشد با نام `sessions.limit` ذخیره می‌شود (`UNLIMITED` و مقادیر غیرعددی حذف می‌شوند). |
| workload (`counters`) | نگاشت ثابت نام→کلید (`session logical reads`، `physical reads`، `redo size`، `user commits`، `user rollbacks`)؛ مقادیر به‌صورت مقادیر خام شمارنده و همراه واحد مشتق‌شده ذخیره می‌شوند. |
| workload (`host_cpu`) | با قواعد workload نرمال می‌شود؛ `BUSY_TIME`/`IDLE_TIME` به `host.cpu_busy_time_cs`/`host.cpu_idle_time_cs` نگاشت می‌شوند. |
| waits | برای هر `wait_class` یک بُعد؛ `Idle` حذف می‌شود؛ `SUM(time_waited)` و `SUM(total_waits)` به شمارنده تبدیل می‌شوند. |
| memory | مقدار literalِ `sga_bytes` به‌علاوه دو نام `V$PGASTAT` به `memory.sga_bytes`، `memory.pga_allocated_bytes` و `memory.pga_inuse_bytes` نگاشت می‌شوند؛ همه gaugeها برحسب بایت‌اند. |
| storage (`tablespaces`) | برای هر tablespace یک بُعد؛ used/capacity برحسب بایت. |
| storage (`temporary`) | برای هر tablespace یک بُعد؛ `storage.temp_used_bytes` برحسب بایت؛ collector این مقادیر را مستقیماً می‌سازد (نه از طریق `normalize_rows`). |
| top_sql | `sql_id` باید با `[A-Za-z0-9_$]{1,13}` مطابقت داشته باشد؛ برای هر SQL ID چهار شمارنده با بُعد `SQL_ID` ثبت می‌شود. |

شمارنده‌ها با `value = NULL` ذخیره و `raw_value` مقداردهی می‌شود؛ نرخ بر ثانیه بعداً، پس از commit اجرا، تولید می‌شود:

- `derive_counter_rate` (`oracle/deltas.py`) مقدار خام فعلی را با مقدار قبلی برای همان `(key, dimension)` مقایسه می‌کند و یکی از این وضعیت‌ها را برمی‌گرداند: `baseline` (نمونه قبلی وجود ندارد)، `unavailable` (مقدار مفقود/منفی/غیرمتناهی)، `instance_unavailable` (اثر انگشت موجود نیست)، `instance_changed` (اثر انگشت متفاوت است)، `counter_reset` (مقدار فعلی < قبلی → نمونه یا دستور دوباره ایجاد شده است)، `invalid_interval` (زمان سپری‌شده ≤ 0، خط پایه قبلی حفظ می‌شود) یا `valid`.
- فقط وضعیت `valid` نرخ تولید می‌کند: **Rate = (Current − Previous) / ElapsedSeconds**.
- `host.cpu_percent` فقط وقتی محاسبه می‌شود که نرخ‌های هر دو `host.cpu_busy_time_cs` و `host.cpu_idle_time_cs` برابر `valid` و مجموعشان > 0 باشد: **CPU% = busy_rate / (busy_rate + idle_rate) × 100**. نتیجه به‌صورت `gauge` با `quality = "valid"` و `raw_value = NULL` ذخیره می‌شود.
- خط پایه فقط وقتی پذیرفته می‌شود که اجرای قبلی، اجرای بی‌درنگ پیش از اجرای فعلی برای همان گروه و همان هدف باشد و دقیقاً یک اثر انگشت نمونه داشته باشد؛ وجود فاصله در تاریخچه اجرا، سری را برای یک بازه به `baseline` برمی‌گرداند.

### 2.6 ماندگاری

تمام وضعیت‌ها در schema مرکزی OraPulse قرار دارند (`models/collection.py`):

| جدول | محتوا |
|---|---|
| `op_collector_lease` | یک lease برای collector. |
| `op_collection_runs` | یک ردیف برای هر (target, group, attempt): وضعیت `success`/`partial`/`failed`، زمان‌بندی‌ها، اثر انگشت نمونه و دسته خطای ایمن. |
| `op_collection_schedules` | `next_attempt_at` و شمار دفعات شکست برای هر (target, group). |
| `op_metric_samples` | سنجه‌های scalar: `key`، `dimension`، `value` از نوع `Numeric(38,6)`، `raw_value` از نوع `Numeric(38,0)`، `unit`، `raw_unit`، `source`، `quality`، `instance_fingerprint`، `sampled_at`. فقط کلیدهای موجود در `METRIC_CATALOG` نوشته می‌شوند. |
| `op_session_samples` | حداکثر 200 ردیف نشست در هر اجرا (`SID` ≥ 0، ثانیه‌های انتظار با حداقل 0 محدود می‌شوند). |
| `op_tablespace_samples` | حداکثر 200 ردیف tablespace در هر اجرا؛ میزان استفاده موقت بر اساس نام متصل می‌شود. |
| `op_top_sql_samples` | حداکثر 100 ردیف top-SQL در هر اجرا، شامل plan hash و متن SQL اختیاری. |
| `op_target_capabilities` | آخرین وضعیت قابلیت برای هر بخش و هر هدف. |
| `op_database_identities` | آخرین snapshot هویت، شامل اثر انگشت. |
| `op_target_alert_rules`، جدول‌های alert/alert-event | وضعیت هشدار مرحله 07 (پرس‌وجوی هدف نیستند). |

اجرای یک گروه، runs، قابلیت‌ها، هویت، نمونه‌ها و زمان‌بندی بعدی را در یک تراکنش ذخیره می‌کند. اگر هر مرحله‌ای شکست بخورد، تراکنش rollback و به‌جای آن یک اجرای ناموفق ثبت می‌شود — بنابراین اشکال در ماندگاری، نمونه‌های مجموعه‌ای را که Oracle با موفقیت پاسخ داده است دور می‌اندازد.

### 2.7 مصرف در API و frontend

- **تاریخچه سنجه‌ها** — `GET /api/v1/targets/{id}/metrics/history`: حداکثر بازه 30 روز، حداکثر 24 کلید در هر درخواست، صفحه‌های ≤ 2,000 ردیفی، صفحه‌بندی cursor بر `(sampled_at, id)`، کاهش نمونه اختیاری min/max فقط وقتی کل نتیجه در یک صفحه جا شود (در غیر این صورت `422`). سری‌ها بر اساس `(unit, dimension, kind)` گروه‌بندی می‌شوند؛ نمونه‌های مفقود شکاف‌اند، نه صفر.
- **نمای کلی** — `GET /api/v1/overview` (Admin): آستانه تازگی برای هر گروه `2 × interval + ceil(jitter) + 5 s`؛ کارت‌های سنجه از `host.cpu_percent`، `sessions.active`، `workload.logical_reads`، `memory.sga_bytes` استفاده می‌کنند.
- **Diagnostics** — خواندن snapshotهای session، tablespace، تاریخچه tablespace و top-SQL که به اجرا مقید است و فقط برای Admin در دسترس است. جفت‌های مسدودکننده و مسدودکننده ریشه فقط **درون یک snapshot** مشتق می‌شوند.
- **هشدارها** — شش قاعده ثابت که collector ارزیابی می‌کند (`target_unreachable`، `collection_stale`، `tablespace_usage`، `session_utilization`، `host_cpu`، `blocking_session`)؛ همراه با دوره سکون، پسماند، رفع وضعیت و تأیید Admin. آستانه‌ها: tablespace برابر 80/90 %، CPU میزبان برابر 75/90 %، استفاده از نشست برابر 80/90 %، مسدودسازی ≥ 300 s.
- **Frontend** — داشبورد پایگاه‌داده نمودارهای CPU میزبان، وضعیت نشست‌ها، حافظه، پنج شمارنده workload، زمان انتظار، used/capacity مربوط به tablespace، استفاده موقت و سنجه‌های top-SQL را نشان می‌دهد؛ پنل operational insights، snapshotهای ذخیره‌شده session/tablespace/top-SQL را نمایش می‌دهد. تازگی از تناوب پیکربندی‌شده محاسبه می‌شود و وضعیت‌های در دسترس‌نبودن به‌صورت unavailable نمایش داده می‌شوند.

---

## 3. سیاهه موجودی پرس‌وجوهای سنجه

دوازده دستور SQL برای جمع‌آوری سنجه به یک هدف تحت نظارت می‌رسند؛ دو دستور دیگر، دستورهای کمکی هدف‌اند (تنظیم تراکنش فقط‌خواندنی و آزمون اتصال هنگام درخواست)؛ دو دستور دیگر در کد وجود دارند اما پرس‌وجوی سنجه نیستند (اجرای دوباره capability probe و آمادگی مرکزی). همه آن‌ها در ادامه کنار هم آمده‌اند تا سیاهه جامع باشد و شناسه‌هایشان برای ارجاع متقابل به بخش 4 پایدار بماند.

### 3.1 دستورهای جمع‌آوری سنجه

| شناسه | دسته سنجه | پرس‌وجو / تابع | فایل منبع | هدف | تناوب جمع‌آوری |
|---|---|---|---|---|---|
| METRIC-001 | هویت | `GROUP_QUERY_PARTS[MetricGroup.IDENTITY]` بخش `identity` — `V$DATABASE CROSS JOIN V$INSTANCE` | `backend/src/orapulse/oracle/metrics.py` | تثبیت هویت پایگاه‌داده/نمونه، نسخه، نقش، حالت باز و زمان راه‌اندازی؛ تولید اثر انگشتی که خط پایه شمارنده را اعتبارسنجی می‌کند | گروه identity هر 30 s **و** به‌عنوان مقدمه پیش از هر اجرای هر گروه دیگر |
| METRIC-002 | نشست‌ها — خلاصه | `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]` بخش `summary` | `backend/src/orapulse/oracle/metrics.py` | شمارش نشست‌های کاربر بر اساس وضعیت (`active`/`inactive`/`other`) | گروه sessions هر 15 s |
| METRIC-003 | نشست‌ها — تشخیص | بخش `diagnostics` (محدودشده) | `backend/src/orapulse/oracle/metrics.py` | snapshot نشست‌های فعال و مسدودکننده کاربر برای پنل diagnostics | گروه sessions هر 15 s |
| METRIC-004 | نشست‌ها — محدودیت منابع | بخش `resource_limits` | `backend/src/orapulse/oracle/metrics.py` | میزان استفاده فعلی از sessions/processes و محدودیت‌های پیکربندی‌شده | گروه sessions هر 15 s |
| METRIC-005 | workload — شمارنده‌های نمونه | `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]` بخش `counters` | `backend/src/orapulse/oracle/metrics.py` | شمارنده‌های تجمعی خواندن منطقی/فیزیکی، redo، commit و rollback | گروه workload هر 20 s |
| METRIC-006 | workload — CPU میزبان | بخش `host_cpu` (`V$OSSTAT`) | `backend/src/orapulse/oracle/metrics.py` | tickهای تجمعی CPU مشغول/بیکار میزبان | گروه workload هر 20 s |
| METRIC-007 | waits — کلاس‌های انتظار | `GROUP_QUERY_PARTS[MetricGroup.WAITS]` بخش `classes` | `backend/src/orapulse/oracle/metrics.py` | زمان انتظار تجمعی و شمار انتظارها برای هر کلاس انتظار غیربیکار | گروه waits هر 45 s |
| METRIC-008 | حافظه — SGA/PGA | `GROUP_QUERY_PARTS[MetricGroup.MEMORY]` بخش `memory` | `backend/src/orapulse/oracle/metrics.py` | اندازه کل SGA و PGA تخصیص‌یافته/درحال‌استفاده | گروه memory هر 60 s |
| METRIC-009 | ذخیره‌سازی — tablespaceها | `GROUP_QUERY_PARTS[MetricGroup.STORAGE]` بخش `tablespaces` (محدودشده) | `backend/src/orapulse/oracle/metrics.py` | فضای استفاده‌شده و حداکثر فضای ممکن برای هر tablespace، برحسب بایت | گروه storage هر 300 s |
| METRIC-010 | ذخیره‌سازی — فضای موقت | بخش `temporary` (محدودشده) | `backend/src/orapulse/oracle/metrics.py` | استفاده از segment موقت برای هر tablespace موقت | گروه storage هر 300 s |
| METRIC-011 | SQL — دستورهای برتر | `GROUP_QUERY_PARTS[MetricGroup.TOP_SQL]` بخش `top_sql` (محدودشده) | `backend/src/orapulse/oracle/metrics.py` | شمارنده‌های تجمعی elapsed/CPU/buffer/execution برای SQL برتر بر اساس زمان elapsed | گروه top-SQL هر 60 s |
| METRIC-012 | SQL — دستورهای برتر همراه متن | `TOP_SQL_TEXT_QUERY` (محدودشده) | `backend/src/orapulse/oracle/metrics.py` | همان METRIC-011 به‌علاوه 1,000 نویسه نخست متن SQL | گروه top-SQL هر 60 s، **فقط** وقتی `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` باشد |

### 3.2 دستورهای کمکی هدف

| شناسه | دسته سنجه | پرس‌وجو / تابع | فایل منبع | هدف | تناوب جمع‌آوری |
|---|---|---|---|---|---|
| AUX-001 | ایمنی اتصال | `SET TRANSACTION READ ONLY` در رویداد `begin` مربوط به SQLAlchemy (`set_read_only_transaction`) | `backend/src/orapulse/oracle/connections.py` | اجباری‌کردن فقط‌خواندنی بودن هر تراکنش هدف | هر تراکنش هدف |
| AUX-002 | آزمون اتصال | `TargetConnectionManager.test_connection` — `SYS_CONTEXT('USERENV', …) FROM dual` | `backend/src/orapulse/oracle/connections.py` | بررسی درخواستی اعتبارنامه/اتصال با خروجی هویتی ایمن | فقط در `POST /api/v1/targets/{target_id}/test` |
| AUX-003 | بررسی قابلیت | `oracle/capabilities.py` — `probe_capabilities`، `update_capability_rows`، `health_query` | `backend/src/orapulse/oracle/capabilities.py` | اجرای دوباره هر دستور ثابت با `row_limit = 1`؛ بررسی سلامت `SELECT 1 FROM dual` | **هرگز در production اجرا نمی‌شود** — در backend هیچ محل فراخوانی وجود ندارد |
| AUX-004 | آمادگی API | `SELECT 1 FROM dual` در برابر **schema مرکزی OraPulse** | `backend/src/orapulse/api/health.py` | بررسی آمادگی؛ پرس‌وجوی هدف نیست | هر بررسی آمادگی |

### 3.3 کاتالوگ سنجه (26 کلید)

`METRIC_CATALOG` فهرست ثابت کلیدهای scalar است که collector اجازه دارد ذخیره کند. هیچ موردی بیرون از این جدول در `op_metric_samples` نوشته نمی‌شود، حتی اگر یک پرس‌وجو آن را برگردانده باشد.

| کلید | گروه | نوع | واحد (ذخیره‌شده) | واحد خام | view منبع | بُعدها |
|---|---|---|---|---|---|---|
| `sessions.total` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.active` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.inactive` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.other` | sessions | gauge | sessions | sessions | `V$SESSION` | — |
| `sessions.utilization` | sessions | gauge | sessions | sessions | `V$RESOURCE_LIMIT` | `sessions`، `processes` |
| `sessions.limit` | sessions | gauge | sessions | sessions | `V$RESOURCE_LIMIT` | `sessions`، `processes` |
| `workload.logical_reads` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.physical_reads` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.redo_bytes` | workload | counter | bytes_per_second | bytes | `V$SYSSTAT` | — |
| `workload.user_commits` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `workload.user_rollbacks` | workload | counter | count_per_second | count | `V$SYSSTAT` | — |
| `host.cpu_busy_time_cs` | workload | counter | centiseconds_per_second | centiseconds | `V$OSSTAT` | — |
| `host.cpu_idle_time_cs` | workload | counter | centiseconds_per_second | centiseconds | `V$OSSTAT` | — |
| `host.cpu_percent` | workload | gauge | percent | percent | `V$OSSTAT` | — |
| `waits.time_waited` | waits | counter | centiseconds_per_second | centiseconds | `V$SYSTEM_WAIT_CLASS` | wait class |
| `waits.total_waits` | waits | counter | count_per_second | count | `V$SYSTEM_WAIT_CLASS` | wait class |
| `memory.sga_bytes` | memory | gauge | bytes | bytes | `V$SGA` | — |
| `memory.pga_allocated_bytes` | memory | gauge | bytes | bytes | `V$PGASTAT` | — |
| `memory.pga_inuse_bytes` | memory | gauge | bytes | bytes | `V$PGASTAT` | — |
| `storage.tablespace_used_bytes` | storage | gauge | bytes | bytes | `DBA_TABLESPACE_USAGE_METRICS` | tablespace name |
| `storage.tablespace_capacity_bytes` | storage | gauge | bytes | bytes | `DBA_TABLESPACE_USAGE_METRICS` | tablespace name |
| `storage.temp_used_bytes` | storage | gauge | bytes | bytes | `V$TEMP_SPACE_HEADER` | tablespace name |
| `top_sql.elapsed_time_us` | top_sql | counter | microseconds_per_second | microseconds | `V$SQLSTATS` | SQL_ID |
| `top_sql.cpu_time_us` | top_sql | counter | microseconds_per_second | microseconds | `V$SQLSTATS` | SQL_ID |
| `top_sql.buffer_gets` | top_sql | counter | count_per_second | count | `V$SQLSTATS` | SQL_ID |
| `top_sql.executions` | top_sql | counter | count_per_second | count | `V$SQLSTATS` | SQL_ID |

توجه کنید `sessions.utilization` و `sessions.limit` حتی برای بُعد `processes` نیز با واحد `sessions` تعریف شده‌اند؛ این نام بُعد است که آن‌ها را از هم متمایز می‌کند.

---

## 4. مستندسازی تفصیلی پرس‌وجوها

هر مدخل از ساختار یکسانی پیروی می‌کند: **(A)** شناسه و بافت اجرا، **(B)** SQL اصلی دقیقاً همان‌طور که در کد منبع آمده است، **(C)** توضیح فنی دستور، **(D)** منابع داده Oracle، **(E)** داده‌های گردآوری‌شده به‌همراه واحدها، **(F)** نحوه استفاده OraPulse از داده‌ها، **(G)** تحلیل تاریخی و محاسبات، **(H)** محدودیت‌ها و ملاحظات.

SQL در این سند با بازکردن الحاق رشته‌های کد منبع و تبدیل آن‌ها به قالب‌بندی معمول بازنویسی شده است. بنابراین فاصله‌های خالی بایت‌به‌بایت با منبع یکسان نیستند، اما همه شناسه‌ها، aliasها، literalها، عملگرها، بندها و نام‌های bind عیناً حفظ شده‌اند.

### METRIC-001 — هویت پایگاه‌داده و نمونه

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `backend/src/orapulse/oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.IDENTITY][0]`، بخش `identity` |
| اجراکننده | `OracleMetricCollector.collect` (`oracle/collector.py:94`)، به‌عنوان مقدمه برای **هر** گروه و تنها دستور گروه `identity` |
| Binding | ندارد. محدود به تعداد ردیف نیست؛ دقیقاً انتظار می‌رود یک ردیف برگردد (`.mappings().one()`) |
| تناوب | گروه identity به‌طور پیش‌فرض هر 30 s؛ به‌علاوه یک بار در هر اجرای سایر گروه‌ها |
| قاعده | `identity_from_row` → `IdentitySnapshot` + اثرانگشت SHA-256 |

**B. SQL اصلی**

```sql
SELECT d.dbid,
       d.name AS database_name,
       d.database_role,
       d.open_mode,
       (SELECT MAX(banner)
          FROM v$version
         WHERE banner LIKE 'Oracle%') AS oracle_version,
       i.startup_time,
       i.instance_name,
       i.instance_number,
       i.host_name
  FROM v$database d
 CROSS JOIN v$instance i
```

**C. توضیح فنی**

- `V$DATABASE` حقایقی از فایل کنترل پایگاه‌داده فراهم می‌کند: `DBID` (شناسه عددی پایگاه‌داده که برای تشخیص پایگاه‌داده‌های تکراری به کار می‌رود)، `NAME` (`DB_NAME`)، `DATABASE_ROLE` و `OPEN_MODE`.
- `V$INSTANCE` اطلاعات نمونه *فعلی* را فراهم می‌کند: `STARTUP_TIME`، `INSTANCE_NAME`، `INSTANCE_NUMBER` و `HOST_NAME`.
- `CROSS JOIN` عمداً بند `ON` ندارد. هر دو view از نظر منطقی درون یک نمونه تک‌ردیفی هستند؛ پس حاصل ضرب دکارتی، join یک‌ردیفی‌ای است که از نوشتن شرط join میان viewهایی با کلید مشترک طبیعی جلوگیری می‌کند. این معادل SQL برای «ترکیب این دو واقعیت» است.
- زیرپرس‌وجوی scalar روی `V$VERSION` تنها جایی است که نسخه انتشار پایگاه‌داده از آن گرفته می‌شود. `banner LIKE 'Oracle%'` بنر سرور را انتخاب می‌کند (ردیف‌های دیگر `V$VERSION` با `TNS`، `NLSRTL`، `CORE` یا `Version` آغاز می‌شوند) و `MAX()` حتی اگر یک سکو بیش از یک بنر منطبق برگرداند، دقیقاً یک مقدار را تضمین می‌کند. بدون `MAX()`، ردیف منطبق دوم باعث شکست کل دستور هویت با `ORA-01427` می‌شد (زیرپرس‌وجوی تک‌ردیفی بیش از یک ردیف برمی‌گرداند).
- `DBID` بدون alias رها شده است، بنابراین کلید ردیف سمت کلاینت `dbid` است — مطابق با `identity_from_row`.
- مقدار `STARTUP_TIME` زمان شروع نمونه است. تنها فیلدی است که هنگام راه‌اندازی مجدد نمونه بدون تغییر هویت پایگاه‌داده عوض می‌شود؛ به همین دلیل در اثر انگشت شرکت دارد.
- `MAX(banner)` مقایسه رشته‌ای قطعی روی بنرهاست؛ نسخه «بالاتر» را انتخاب نمی‌کند.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$DATABASE` | نمای کارایی پویا (`V_$DATABASE`) | وضعیت فعلی، از فایل کنترل | از هر نمونه‌ای در دسترس است؛ یک ردیف دارد که پایگاه‌داده را از دید این نمونه توصیف می‌کند. در RAC میان نمونه‌ها ممکن است چند ردیف داشته باشد (بخش H را ببینید). |
| `V$INSTANCE` | نمای کارایی پویا | فقط نمونه فعلی | همواره نمونه‌ای را توصیف می‌کند که نشست به آن وصل است. `STARTUP_TIME` از نوع `DATE` است. |
| `V$VERSION` | نمای کارایی پویا | وضعیت فعلی | بنرهای نسخه مؤلفه‌ها. در 19c، ردیف بنر سرور `Oracle Database 19c Enterprise Edition Release 19.0.0.0.0 - Production` است. |

هیچ‌یک از این موارد تجمعی یا نمونه‌برداری‌شده نیست؛ همگی لحظه‌ای‌اند.

**E. داده‌های گردآوری‌شده**

| ستون پرس‌وجو | نوع Oracle | محل ذخیره | معنا / تفسیر |
|---|---|---|---|
| `DBID` | `NUMBER` | `IdentitySnapshot.dbid` به‌صورت متن، حداکثر 32 نویسه | شناسه پایگاه‌داده. در راه‌اندازی مجدد پایدار می‌ماند و فقط در صورت ایجاد مجدد پایگاه‌داده تغییر می‌کند. |
| `database_name` | `VARCHAR2` | `database_name`، حداکثر 128 نویسه | `DB_NAME` از فایل کنترل. نام سرویس نیست؛ یک پایگاه‌داده ممکن است سرویس‌های بسیاری ارائه کند. |
| `database_role` | `VARCHAR2` | `database_role`، حداکثر 32 نویسه | `PRIMARY`، `PHYSICAL STANDBY`، `LOGICAL STANDBY` یا `SNAPSHOT STANDBY`. فقط پایگاه‌داده `PRIMARY` نوشتن را می‌پذیرد. |
| `open_mode` | `VARCHAR2` | `open_mode`، حداکثر 32 نویسه | `READ WRITE`، `READ ONLY`، `READ ONLY WITH APPLY`، `MOUNTED`، `MOUNTED STANDBY`، `MIGRATE`. |
| `oracle_version` | `VARCHAR2` | `oracle_version`، حداکثر 32 نویسه — **بریده‌شده** | بنر کامل بیش از 32 نویسه است، بنابراین مقدار ذخیره‌شده مثلاً `Oracle Database 19c Enterprise E` خواهد بود. سطح patch را از آن تجزیه نکنید. |
| `startup_time` | `DATE` | `startup_time_reported` به‌صورت متن، حداکثر 32 نویسه | زمان شروع نمونه. پیش از hash به رشته تبدیل می‌شود. |
| `instance_name` | `VARCHAR2` | `instance_name`، حداکثر 128 نویسه | `INSTANCE_NAME`، مثلاً `ORCL`. |
| `instance_number` | `NUMBER` | `instance_number` به‌صورت عدد صحیح | شماره نمونه درون پایگاه‌داده. بدون بافت RAC معنای مستقلی ندارد؛ به‌عنوان جزء اثر انگشت مفید است. |
| `host_name` | `VARCHAR2` | `host_name`، حداکثر 253 نویسه | میزبان نمونه؛ در محیط مجازی‌سازی‌شده اثبات‌کننده مکان فیزیکی نیست. |
| `fingerprint` (مشتق‌شده) | — | hex از SHA-256، 64 نویسه | `sha256(dbid\|database_name\|instance_name\|instance_number\|startup_time)`. |

**F. نحوه استفاده OraPulse از داده‌ها**

- پس از ذخیره هویت در `op_database_identities`، سربرگ هدف را با («Oracle Database 19c …»، نقش و حالت باز) پر می‌کند.
- نمونه متوقف‌شده/راه‌اندازی‌مجددشده را از نمونه در دسترس تشخیص می‌دهد: اگر یک اجرا کاملاً شکست بخورد، collector اجرای ناموفق ثبت می‌کند و پس از تناوب پیکربندی‌شده هشدار `target_unreachable` می‌دهد؛ موفقیت هویت به‌تنهایی ثابت می‌کند listener، سرویس، اعتبارنامه‌ها و همه grantهای `V_$` کار می‌کنند.
- اثر انگشتی فراهم می‌کند که برای تعیین قابل‌مقایسه بودن دو نمونه شمارنده استفاده می‌شود. یک standby که فقط‌خواندنی باز شده همچنان شمارنده‌ها را معمولی گزارش می‌کند، اما این مقادیر نشان‌دهنده کار بازیابی و apply هستند، نه workload کاربر.
- `open_mode` سریع‌ترین راه برای توضیح این است که چرا «نمودار workload صاف است»: پایگاه‌داده mountشده نشست کاربری یا workload تازه‌ای برنمی‌گرداند.

**G. تحلیل تاریخی**

پرس‌وجوی هویت سری سنجه نیست؛ فراداده است. تنها نقش تاریخی آن اثر انگشت است: `derive_counter_rate` از محاسبه نرخ در صورت تغییر اثر انگشت خودداری می‌کند؛ بنابراین راه‌اندازی مجدد یک بازه `instance_changed` و سپس `baseline` نشان داده می‌شود، نه نرخی منفی یا بسیار بزرگ و کاذب. زمان راه‌اندازی همچنین به اپراتور کمک می‌کند نمودارها را با راه‌اندازی‌های مجدد هم‌تراز کند.

**H. محدودیت‌ها و ملاحظات**

- **RAC (احتمالی):** `V$INSTANCE` فقط نمونه فعلی را توصیف می‌کند. `V$DATABASE` ممکن است در پایگاه‌داده RAC به‌ازای هر نمونه یک ردیف برگرداند. اگر چنین کند، `CROSS JOIN` بیش از یک ردیف تولید می‌کند و `.one()` خطای `MultipleResultsFound` می‌دهد که طبقه‌بند آن را `connection_failed` عمومی گزارش می‌کند. OraPulse از RAC پشتیبانی نمی‌کند؛ این مورد به‌عنوان کاری برای آینده مستند شده، نه رفتاری آزموده‌شده.
- **رشته نسخه:** بریدن در 32 نویسه، جزئیات انتشار و ویرایش را از بین می‌برد. اگر اطلاعات دقیق patch لازم است، مستقیماً روی هدف از `V$VERSION` استفاده کنید.
- **Privilegeها:** نیازمند `SELECT` روی `V_$DATABASE`، `V_$INSTANCE` و `V_$VERSION` است (معمولاً از طریق `SELECT_CATALOG_ROLE`). grant مفقود `ORA-00942` → `view_unavailable` ایجاد می‌کند و کل مقدمه هویت unavailable علامت می‌خورد — بنابراین اجرای هر گروه `partial` به نظر می‌رسد.
- **CDB/PDB (تأییدنشده):** پرس‌وجو گزارش نمی‌کند که اتصال در root است یا PDB؛ در نتیجه دو PDB از یک CDB به شکل «پایگاه‌داده‌های» متفاوت با `DBID` یکسان و نام‌های متفاوت فقط در صورتی دیده می‌شوند که `V$DATABASE.NAME` متفاوت باشد — که برای PDBهای یک CDB چنین نیست. بخش 7.3 را ببینید.
- پایداری اثر انگشت به یکسان render شدن `STARTUP_TIME` در هر بار وابسته است. با python-oracledb مقدار به‌صورت Python `datetime` می‌رسد، پس render پایدار است؛ بااین‌حال تغییر درایور یا قالب‌بندی تاریخ نشست اثر انگشت را تغییر می‌دهد و هزینه یک بازه `baseline` را در پی دارد.

---

### METRIC-002 — شمار نشست‌های کاربر برحسب وضعیت

---

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`، بخش `summary` |
| اجراکننده | `OracleMetricCollector.collect`، گروه sessions |
| Binding | ندارد؛ نامحدود (تجمیع برای هر وضعیت حداکثر یک ردیف برمی‌گرداند) |
| تناوب | در هر اجرای sessions، پیش‌فرض 15 s |
| قاعده | `normalize_rows(MetricGroup.SESSIONS, …)` → `sessions.total/active/inactive/other` |

**B. SQL اصلی**

```sql
SELECT CASE WHEN status = 'ACTIVE'   THEN 'active'
            WHEN status = 'INACTIVE' THEN 'inactive'
            ELSE 'other'
       END AS state,
       COUNT(*) AS value
  FROM v$session
 WHERE type = 'USER'
 GROUP BY CASE WHEN status = 'ACTIVE'   THEN 'active'
               WHEN status = 'INACTIVE' THEN 'inactive'
               ELSE 'other'
          END
```

**C. توضیح فنی**

- `TYPE = 'USER'` شمارش را به نشست‌های کاربر محدود می‌کند؛ فرایندهای پس‌زمینه (`TYPE = 'BACKGROUND'`) کنار گذاشته می‌شوند. بنابراین عدد به «چند اتصال برنامه وجود دارد» نزدیک‌تر است تا «چند فرایند Oracle وجود دارد» (با METRIC-004 مقایسه کنید).
- مقدار `STATUS` در `V$SESSION` یکی از این‌هاست: `ACTIVE` (در حال اجرای فراخوانی)، `INACTIVE` (در انتظار درخواست بعدی) یا یکی از مقادیر گذار/پایانی `KILLED`، `CACHED`، `SNIPED`. `CASE` دو مورد اول را با نامشان دسته‌بندی می‌کند و همه موارد دیگر را در `other` می‌گذارد؛ بنابراین سه دسته همیشه با تعداد کل نشست‌های کاربر برابرند.
- عبارت `CASE` عمداً در `GROUP BY` تکرار شده است تا از گروه‌بندی با alias نمایشی جلوگیری شود؛ تکرار عبارت میان نسخه‌های Oracle قابل‌حمل است و با ستونی به نام `state` اشتباه نمی‌شود.
- حداکثر سه ردیف نتیجه می‌شود (یک ردیف برای هر دسته). اگر دسته‌ای نشست نداشته باشد، ردیفی برای آن برنمی‌گردد؛ به همین دلیل نرمال‌ساز پیش از جمع‌کردن مقدارها هر سه را با صفر مقداردهی اولیه می‌کند. این تنها جایی در collector است که ردیف مفقود به صفر واقعی تبدیل می‌شود. اینجا درست است: نبود ردیف در این تجمیع واقعاً یعنی «در آن دسته صفر نشست وجود دارد»، نه «داده در دسترس نیست».
- `COUNT(*)` دقیق است؛ `V$SESSION` برای هر نشست یک ردیف دارد، از جمله نشست خود collector.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SESSION` | نمای کارایی پویا | لحظه‌ای، یک ردیف به‌ازای هر نشست در این نمونه | پرس‌وجوی آن کم‌هزینه است؛ خواندنش در این نرخ‌ها latch مهمی نمی‌گیرد. |

این view محلی به نمونه است. در RAC، مگر آن‌که از `GV$SESSION` استفاده شود (که OraPulse نمی‌کند)، فقط نشست‌های نمونه متصل‌شده را نشان می‌دهد.

**E. داده‌های گردآوری‌شده**

| کلید سنجه | واحد | نوع | معنا |
|---|---|---|---|
| `sessions.active` | sessions | gauge | نشست‌های کاربری که هم‌اکنون در حال اجرای فراخوانی هستند. |
| `sessions.inactive` | sessions | gauge | نشست‌های کاربر متصل اما بیکار. بیشتر اتصال‌های poolشده اینجا قرار می‌گیرند. |
| `sessions.other` | sessions | gauge | نشست‌های کاربر در وضعیت `KILLED`، `CACHED` یا `SNIPED`. |
| `sessions.total` | sessions | gauge | مجموع سه مورد؛ OraPulse آن را محاسبه می‌کند، نه Oracle. |

همه gaugeهای لحظه‌ای‌اند؛ تعداد نشست‌ها (نه فرایندها) در سطح پایگاه‌داده و درون نمونه را نشان می‌دهند.

**F. نحوه استفاده OraPulse از داده‌ها**

- داشبورد active/inactive/other و مجموع را نمودار می‌کند. `sessions.active` یکی از چهار کارت سنجه نمای کلی است.
- مقدار غیرمنتظره بالای `sessions.inactive` در کنار شمار کم active می‌تواند به pool اتصال بیش‌ازحد بزرگ یا اتصال‌هایی که هرگز بازگردانده نمی‌شوند اشاره کند؛ این موارد بعدها از علت‌های رایج `ORA-00018` (حداکثر تعداد نشست‌ها بیشتر شده است) هستند.
- افزایش `sessions.other` نشان می‌دهد نشست‌هایی که کشته یا برای پاک‌سازی علامت‌گذاری شده‌اند هنوز از بین نرفته‌اند؛ این نشانه قوی اتصال گیرکرده کلاینت، قطعی شبکه یا نشست `KILLED`ای است که نمی‌تواند rollback کند.
- چون این یک gauge است، قاعده هشدار `session_utilization` از آن استفاده **نمی‌کند**؛ این قاعده از `sessions.utilization`/`sessions.limit` (METRIC-004) استفاده می‌کند، چون فقط آن‌ها حد را بیان می‌کنند.

**G. تحلیل تاریخی**

Gaugeها همان‌طور که مشاهده شده‌اند ذخیره می‌شوند؛ محاسبه نرخ کاربرد ندارد. اگر فاصله نمونه‌برداری منظم باشد، خطوط روند معنادارند (به‌جز jitter و backoff). تحلیل‌های مشتق‌شده معقول:

- میانگین زمانی تعداد نشست‌ها: `Σ samples / number of samples`؛
- بیشینه: `max(value)` در هر بازه — برای اندازه‌گذاری pool اتصال مفید است؛
- نسبت `active / total` در هر timestamp — شاخص ساده‌ای از «آیا برنامه مشغول است»؛
- شمار نمونه‌هایی که در آن‌ها `active = 0` و `total > 0` است — نشانه برنامه قطع‌شده است، نه پایگاه‌داده متوقف‌شده.

**H. محدودیت‌ها و ملاحظات**

- نشست هدف متعلق به collector از نوع نشست کاربر است و شمرده می‌شود (معمولاً بین دستورها `INACTIVE` و برای مدتی کوتاه هنگام اجرای آن‌ها `ACTIVE`). بنابراین شمار نشست‌های کل ناوگان به‌ازای هر هدف یک اتصال OraPulse را در بر می‌گیرد؛ با `NullPool` این اتصال فقط هنگام جمع‌آوری وجود دارد.
- تفکیکی بر اساس کاربر، برنامه، ماشین یا سرویس وجود ندارد. با این سنجه نمی‌توان پاسخ داد «چه کسی 400 نشست دارد؟»؛ snapshot تشخیصی فقط نشست‌های *فعال یا مسدودکننده* را فهرست می‌کند، بنابراین نشست‌های idle در هیچ ردیف جزئیات ذخیره‌شده‌ای قرار نمی‌گیرند.
- `sessions.total` مشتق‌شده است. اگر به علت مقدار وضعیتی خارج از سه نام، دسته‌ای در خروجی نباشد، آن نشست در `other` قرار می‌گیرد و مجموع سازگار می‌ماند؛ اگر Oracle ردیف تکراری برای همان دسته برگرداند، شمارش‌ها با هم جمع می‌شوند — هیچ‌یک نمی‌تواند بی‌سروصدا باعث شمارش کمتر شود.
- دسترسی لازم: `SELECT` روی `V_$SESSION` (یا `SELECT_CATALOG_ROLE`).
- شمار نشست‌ها محلی به نمونه است؛ در CDB به این بستگی دارد که view فقط container فعلی را نشان دهد یا نه (بخش 7.3 را ببینید).

---

### METRIC-003 — نشست‌های فعال و مسدودکننده (snapshot تشخیصی)

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`، بخش `diagnostics` |
| اجراکننده | `OracleMetricCollector.collect`، گروه sessions |
| Binding | `:row_limit` — `ORAPULSE_COLLECTOR_MAX_ROWS`، پیش‌فرض 100 (1–200) |
| تناوب | در هر اجرای sessions، پیش‌فرض 15 s |
| قاعده | ندارد. ردیف‌ها به‌صورت snapshot در `op_session_samples` ذخیره می‌شوند (حد ذخیره‌سازی 200 است؛ بنابراین کران پرس‌وجو همان کران bind است) |

**B. SQL اصلی**

```sql
SELECT sid, username, status, program, machine, sql_id, event, wait_class,
       blocking_session, seconds_in_wait
  FROM v$session
 WHERE type = 'USER'
   AND (status = 'ACTIVE' OR blocking_session IS NOT NULL)
 ORDER BY CASE WHEN blocking_session IS NOT NULL THEN 0 ELSE 1 END,
          seconds_in_wait DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. توضیح فنی**

- فیلتر عمداً *هر* نشستی را که نشست دیگری را مسدود کرده (`BLOCKING_SESSION IS NOT NULL`) دربرمی‌گیرد، حتی اگر خودش در حال حاضر `INACTIVE` باشد. نشست بیکاری که قفل را نگه داشته دقیقاً همان موردی است که اپراتور باید ببیند؛ فیلترکردن فقط با `ACTIVE`، مسدودکننده را پنهان می‌کرد و تنها قربانیانش را نشان می‌داد.
- `ORDER BY` دو کلید دارد. `CASE` نشست‌های مسدودکننده دیگران را، صرف‌نظر از زمان انتظار، پیش از نشست‌های صرفاً فعال قرار می‌دهد (0 پیش از 1). کلید دوم، `seconds_in_wait DESC`، درون هر گروه نشست‌هایی را که بیشترین زمان منتظر بوده‌اند زودتر می‌آورد — همان‌هایی که به‌احتمال بیشتر علت ریشه‌ای هستند.
- `FETCH FIRST :row_limit ROWS ONLY` از پارامتر bind استفاده می‌کند. Oracle از bind در `FETCH FIRST` (نسخه 12c به بعد) پشتیبانی می‌کند؛ بنابراین یک دستور با هر محدودیت پیکربندی‌شده و بدون parse مجدد قابل استفاده است.
- این دستور با `bounded=True` تعریف شده است، بنابراین collector تعداد `row_limit + 1` ردیف درخواست می‌کند. اگر ردیف اضافه وجود داشته باشد، کل بخش با `invalid_result` علامت می‌خورد، ردیف‌هایش دور ریخته می‌شوند و snapshot نشست ذخیره نمی‌شود. snapshot تشخیصی ناقص نداریم.
- فقط `SID` انتخاب می‌شود؛ `SERIAL#` انتخاب نشده است. پس از پایان یک نشست، `SID` دوباره استفاده می‌شود؛ در نتیجه SID ذخیره‌شده یک جایگاه نشست را شناسایی می‌کند، نه لزوماً همان نشست را در طول زمان.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SESSION` | نمای کارایی پویا | لحظه‌ای | یک ردیف برای هر نشست. هنگام انتظار نشست بر قفل، `BLOCKING_SESSION`، SID مسدودکننده را در همان نمونه نگه می‌دارد؛ `BLOCKING_INSTANCE` (انتخاب نشده) نمونه را در RAC مشخص می‌کند. |

**E. داده‌های گردآوری‌شده**

| ستون | نوع Oracle | محل ذخیره | معنا |
|---|---|---|---|
| `SID` | `NUMBER` | `op_session_samples.sid` | شناسه نشست (جایگاه نشست). |
| `USERNAME` | `VARCHAR2(128)` | `username` | کاربر Oracle؛ برای بعضی نشست‌های داخلی `NULL`. |
| `STATUS` | `VARCHAR2(8)` | `status` | `ACTIVE`، `INACTIVE`، `KILLED`، `CACHED`، `SNIPED`. |
| `PROGRAM` | `VARCHAR2(48)` | `program` | نام برنامه کلاینت طبق گزارش کلاینت. Oracle آن را می‌بُرد؛ کلاینت می‌تواند آن را جعل کند. |
| `MACHINE` | `VARCHAR2(64)` | `machine` | نام میزبان کلاینت طبق گزارش کلاینت. این مقدار نیز از کلاینت می‌آید. |
| `SQL_ID` | `VARCHAR2(13)` | `sql_id` | SQL فعلی یا آخرین SQL؛ برای نشست‌هایی که SQL اجرا نکرده‌اند `NULL`. |
| `EVENT` | `VARCHAR2(64)` | `event` | رویداد انتظار فعلی یا آخرین رویداد انتظار. |
| `WAIT_CLASS` | `VARCHAR2(64)` | `wait_class` | کلاس انتظار `EVENT`. |
| `BLOCKING_SESSION` | `NUMBER` | `blocking_session` | در صورت مسدودشدن، SID نشست مسدودکننده. |
| `SECONDS_IN_WAIT` | `NUMBER` | `seconds_in_wait` (با حداقل 0 محدودشده) | مدت سپری‌شده برحسب ثانیه در انتظار فعلی. |

**F. نحوه استفاده OraPulse از داده‌ها**

- `services/diagnostics.py` جفت‌های مسدودکننده (`blocking_session` → `sid`) و مسدودکننده ریشه را با پیمایش جفت‌ها **درون snapshot یک اجرای واحد** استخراج می‌کند.
- جدول مسدودکننده نشان می‌دهد چه کسی قفل را نگه داشته و کدام نشست‌ها منتظر آن‌اند؛ این همان واقعیتی است که اپراتور برای رخدادهایی از جنس `ORA-00060` لازم دارد، بدون آن‌که privilege سمت هدف برای کشتن نشست‌ها داشته باشد (OraPulse هرگز نشست‌ها را نمی‌کشد).
- `EVENT`/`WAIT_CLASS` در نشست‌های فعال، نمای زنده نقاط داغ انتظار است و مکمل شمارنده‌های تجمیعی به‌ازای هر کلاس در METRIC-007 محسوب می‌شود.
- `SQL_ID` نشست فعال، نشانه را به دستور فعلی و نیز در صورت قرارگرفتن آن دستور در فهرست برتر به ردیف‌های top-SQL ذخیره‌شده پیوند می‌دهد.

**G. تحلیل تاریخی**

این داده snapshot است، نه سری: API مربوط به diagnostics ردیف‌ها را به یک اجرای مشخص مقید می‌کند، بنابراین اجراهای بعدی شواهد قبلی را بازنویسی نمی‌کنند. `SECONDS_IN_WAIT` یک gauge است؛ نباید آن را جمع کرد. تاریخچه مشتق‌شده مفید (که OraPulse اکنون محاسبه نمی‌کند):

- شمار snapshotهایی که یک جفت مسدودکننده مشخص در آن‌ها ظاهر شده است — معیاری برای تکرار؛
- بیشترین `SECONDS_IN_WAIT` مشاهده‌شده برای هر رویداد، به‌عنوان شاخص شدت رخداد؛
- مقادیر متمایز `SQL_ID` در میان مسدودکننده‌ها — برای شناسایی دستوری که قفل را می‌گیرد.

**H. محدودیت‌ها و ملاحظات**

- **کران ردیف‌ها بی‌صدا باعث بریدن نتیجه می‌شود.** یک مقدار هم به `FETCH FIRST` bind شده و هم به‌عنوان کران واکشی کلاینت استفاده می‌شود؛ بنابراین دقیقاً `collector_max_rows` ردیف برمی‌گردد و کنترل سرریز `limit + 1` در collector فعال نمی‌شود. در پایگاه‌داده‌ای با بیش از 100 نشست فعال یا مسدودکننده کاربر، snapshot به‌شکلی قطعی بریده می‌شود (ابتدا مسدودکننده‌ها، سپس انتظارهای طولانی‌تر)، بی‌آن‌که حذف ردیف‌ها مشخص شود. اگر این موضوع اهمیت دارد، `ORAPULSE_COLLECTOR_MAX_ROWS` را افزایش دهید (حداکثر 200؛ ذخیره‌سازی نیز به 200 محدود است).
- **بدون `SERIAL#`:** یک SID ذخیره‌شده ممکن است بعداً متعلق به نشست دیگری باشد. snapshotهای نشست را در اجراهای مختلف فقط با SID به هم join نکنید.
- **بدون `BLOCKING_INSTANCE` / `BLOCKING_SESSION_STATUS`:** مسدودکننده‌ای در نمونه RAC دیگر نادیدنی است و مقدار `BLOCKING_SESSION` بدون بررسی ستون وضعیت استفاده می‌شود. اگر `BLOCKING_SESSION_STATUS` برابر `UNKNOWN` باشد، SID می‌تواند منسوخ شده باشد؛ OraPulse همچنان پیکان رسم می‌کند. در عمل هدف تک‌نمونه‌ای تحت تأثیر نیست.
- **معنای `SECONDS_IN_WAIT`:** این ستون انتظار *فعلی* را توصیف می‌کند. برای نشستی که منتظر نیست، مقدار stale یا بی‌معناست، اما ممکن است چون نشست دیگری را مسدود می‌کند در ردیف ظاهر شود. Oracle 19c این ستون را نیز منسوخ‌شده اعلام کرده و `TIME_SINCE_LAST_WAIT_MICRO` را ترجیح می‌دهد؛ OraPulse همچنان از آن استفاده می‌کند چون هنوز مقداردهی می‌شود (مستند شده است، اما در این نشست روی هدف زنده 19c تأیید نشده است).
- **استخراج مسدودکننده ریشه به snapshot محدود است.** اگر خود یک مسدودکننده قربانی نشست سومی باشد که از کران ردیف‌ها بیرون مانده، زنجیره ناقص می‌شود. ادعایی درباره ریشه کلی فراتر از snapshot مطرح نمی‌شود.
- **فیلدهای گزارش‌شده توسط کلاینت:** `PROGRAM`/`MACHINE` خوداظهاری‌اند و ممکن است غایب یا گمراه‌کننده باشند.
- دسترسی لازم: `SELECT` روی `V_$SESSION`. بدون آن، بخش `view_unavailable` می‌شود و پنل باید «در دسترس نیست» را نمایش دهد، نه «نشست فعال وجود ندارد».

---

### METRIC-004 — محدودیت منابع نشست و فرایند

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.SESSIONS]`، بخش `resource_limits` |
| اجراکننده | `OracleMetricCollector.collect`؛ نرمال‌سازی با `normalize_resource_limits` (`max_rows = row_limit`) |
| Binding | ندارد. انتظار می‌رود دو ردیف باشد (حداکثر دو نام منطبق می‌شوند) |
| تناوب | در هر اجرای sessions، پیش‌فرض 15 s |

**B. SQL اصلی**

```sql
SELECT resource_name, current_utilization, limit_value
  FROM v$resource_limit
 WHERE resource_name IN ('sessions', 'processes')
```

**C. توضیح فنی**

- `V$RESOURCE_LIMIT` به‌ازای هر منبعی که نمونه دنبال می‌کند یک ردیف دارد. فیلتر دقیقاً دو منبع را نگه می‌دارد: `sessions` (حداکثر شمار نشست‌ها) و `processes` (حداکثر شمار فرایندها). نام هر دو در view با حروف کوچک است، پس مقایسه literal دقیقاً کار می‌کند؛ تبدیل `UPPER()` وجود ندارد و ناهماهنگی نام، بی‌سروصدا ردیف‌های کمتری برمی‌گرداند.
- `CURRENT_UTILIZATION` از نوع `NUMBER` است؛ تخصیص فعلی منبع، از جمله نشست‌ها/فرایندهای پس‌زمینه، را می‌شمارد.
- `LIMIT_VALUE` داده متنی است و هم literal `UNLIMITED` و هم یک عدد را می‌تواند در خود داشته باشد. نرمال‌ساز آن را با `Decimal` تبدیل می‌کند، فقط وقتی عدد مثبت باشد نگه می‌دارد و مقادیر غیرقابل‌تبدیل را حذف می‌کند. به همین دلیل ممکن است `sessions.limit` وجود نداشته باشد، اما `sessions.utilization` موجود باشد.
- `MAX_UTILIZATION` (بیشینه از زمان راه‌اندازی) عمداً انتخاب نشده است: OraPulse قله‌های خود را از نمونه‌های ذخیره‌شده محاسبه می‌کند، نه از بیشینه‌ای که برای هر راه‌اندازی نگه‌داری می‌شود.
- فیلتر `CON_ID` اعمال نمی‌شود. در non-CDB، view در سطح نمونه است؛ در CDB، محتوا به container نشست وابسته است (بخش 7.3 را ببینید).

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$RESOURCE_LIMIT` | نمای کارایی پویا | میزان استفاده لحظه‌ای + محدودیت پیکربندی‌شده | مقادیر هنگام راه‌اندازی از پارامترهای مقداردهی اولیه و محدودیت‌های سیستم‌عامل به‌دست می‌آیند؛ `CURRENT_UTILIZATION` زنده است. |

**E. داده‌های گردآوری‌شده**

| کلید سنجه | بُعد | واحد | معنا |
|---|---|---|---|
| `sessions.utilization` | `sessions` | sessions | جایگاه‌های نشست فعلیِ در حال استفاده، شامل نشست‌های پس‌زمینه. |
| `sessions.utilization` | `processes` | sessions | فرایندهای سیستم‌عامل فعلیِ در حال استفاده. |
| `sessions.limit` | `sessions` | sessions | حداکثر نشست پیکربندی‌شده؛ اگر `UNLIMITED` باشد غایب است. |
| `sessions.limit` | `processes` | sessions | حداکثر فرایند پیکربندی‌شده؛ اگر `UNLIMITED` باشد غایب است. |

هر چهار مورد gauge هستند. واحد حتی برای بُعد `processes`، `sessions` تعریف شده است؛ بُعد نقش تفکیک‌کننده را دارد.

**F. نحوه استفاده OraPulse از داده‌ها**

- هشدار `session_utilization` نسبت `sessions.utilization / sessions.limit × 100` را با 80 % (هشدار) و 90 % (بحرانی) مقایسه می‌کند و از پسماند و دوره سکون برخوردار است. این هشدار به اجرای تازه گروه sessions و یک حد عددی > 0 نیاز دارد.
- برنامه‌ریزی ظرفیت: همیشه روشن نیست کدام محدودیت زودتر مانع می‌شود. وقتی `processes` به حد خود نزدیک شود، اتصال‌های جدید با `ORA-00020` شکست می‌خورند، حتی اگر `sessions` هنوز ظرفیت داشته باشد؛ چون هر نشست کاربر یک فرایند سرور مصرف می‌کند.
- مقایسه میزان استفاده با `sessions.total` (METRIC-002) «نشست‌های کاربر» را از «هر چیزی که یک جایگاه مصرف می‌کند» جدا می‌کند — اختلاف تقریباً سربار پس‌زمینه/بازگشتی به‌علاوه نشست خود OraPulse است.

**G. تحلیل تاریخی**

Gauge؛ محاسبه نرخ نداریم. مقادیر مشتق‌شده معتبر:

- **درصد استفاده** = `utilization / limit × 100`، فقط وقتی `limit > 0` باشد.
- **بیشینه استفاده** در هر بازه = `max(utilization)`؛ با حد ثابت مقایسه شود، نه با `MAX_UTILIZATION` (که هنگام راه‌اندازی مجدد reset می‌شود).
- **زمان تا پرشدن:** با نرخ رشد مشاهده‌شده `(u₂ − u₁)/(t₂ − t₁)` و `limit > 0`، عبارت `(limit − u) / growth` برآورد ساعت‌های باقی‌مانده تا حد را می‌دهد؛ فقط وقتی رشد یکنواخت و workload تغییرنکرده باشد معنادار است.

**H. محدودیت‌ها و ملاحظات**

- `CURRENT_UTILIZATION` برای `sessions` **تمام** نشست‌ها، از جمله نشست‌های پس‌زمینه، را می‌شمارد؛ در حالی‌که `sessions.total` (METRIC-002) فقط `TYPE = 'USER'` را می‌شمارد. این دو عدد عمداً برابر نیستند؛ آن‌ها را به‌عنوان یک معیار واحد نمایش ندهید.
- محدودیت‌ها فقط هنگام راه‌اندازی مجدد یا `ALTER SYSTEM` تغییر می‌کنند؛ تغییر به‌صورت پله‌ای در `sessions.limit` دیده می‌شود، نه به‌عنوان ناهنجاری در میزان استفاده.
- محدودیت‌های منابع اعمال‌شده از طریق profileها (محدودیت اتصال به‌ازای کاربر، زمان idle، CPU) اصلاً در اینجا قابل مشاهده نیستند.
- اگر `LIMIT_VALUE = 'UNLIMITED'` باشد، سری میزان استفاده بدون مخرج باقی می‌ماند؛ در نتیجه قاعده هشدار فعال نمی‌شود که بهتر از تولید صفر کاذب است.
- در PDB، محدودیت‌های به‌ارث‌رسیده از root و محدودیت‌های سطح PDB ممکن است تفاوت داشته باشند؛ OraPulse هویت container را جمع‌آوری نمی‌کند، بنابراین ممکن است «حد» تفسیرشده حد مؤثر نباشد.
- دسترسی لازم: `SELECT` روی `V_$RESOURCE_LIMIT`.

---

### METRIC-005 — شمارنده‌های workload نمونه

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]`، بخش `counters` |
| اجراکننده | `OracleMetricCollector.collect`، گروه workload |
| Binding | ندارد؛ انتظار می‌رود پنج ردیف باشد |
| تناوب | گروه workload، پیش‌فرض 20 s |

**B. SQL اصلی**

```sql
SELECT name, value
  FROM v$sysstat
 WHERE name IN ('session logical reads', 'physical reads', 'redo size',
                'user commits', 'user rollbacks')
```

**C. توضیح فنی**

- `V$SYSSTAT` آمار تجمعی کل نمونه را به شکل جفت‌های `(NAME, VALUE)` ارائه می‌کند. نوشتار خود Oracle برای این پنج نام با حروف کوچک است، بنابراین فهرست `IN` بدون تبدیل حروف منطبق می‌شود.
- این پنج آمار چهار بُعد workload را که اپراتور در یک نگاه نیاز دارد پوشش می‌دهند: تقاضای buffer (`session logical reads`)، I/O فیزیکی (`physical reads`)، حجم نوشتن (`redo size`) و پایان/شکست تراکنش (`user commits`، `user rollbacks`).
- فیلتر `CLASS` به کار نرفته است؛ نام‌ها در view یکتا هستند، بنابراین برای هرکدام دقیقاً یک ردیف برمی‌گردد.
- `VALUE` یک `NUMBER` تجمعی است که از راه‌اندازی نمونه به‌طور یکنواخت افزایش می‌یابد — جز در حالت ویژه‌ای که با ایجاد مجدد نمونه، statistic reset می‌شود؛ منطق delta آن را با `counter_reset` تشخیص می‌دهد.
- این دستور بُعدی برنمی‌گرداند؛ هر statistic یک سری واحد در سطح کل نمونه است.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SYSSTAT` | نمای کارایی پویا | شمارنده‌های تجمعی از راه‌اندازی نمونه | محلی به نمونه (در RAC در سطح کل پایگاه‌داده نیست). `V$SESSTAT`/`V$SYSSTAT` از آمار زیربنایی یکسانی استفاده می‌کنند؛ گونه `V$SYSSTAT` در سطح کل سیستم است. |

تعریف پنج statistic (Oracle Database Reference، «Statistics Descriptions»):

- **session logical reads** — خواندن منطقی انجام‌شده توسط نشست‌ها؛ یعنی buffer-cache get به‌علاوه consistent get (از جمله خواندن undo برای سازگاری خواندن). شاخص استاندارد تقاضا برای buffer cache است، نه I/O دیسک.
- **physical reads** — بلوک‌هایی که از دیسک به buffer cache خوانده می‌شوند، شامل خواندن‌های مستقیم. نوشتن فیزیکی را دربرنمی‌گیرد.
- **redo size** — کل بایت‌های redo تولیدشده توسط نمونه.
- **user commits** — commitهایی که کاربر صادر کرده است (نه commitهای فرایندهای بازگشتی/SM**).
- **user rollbacks** — rollbackهایی که کاربر صادر کرده است.

**E. داده‌های گردآوری‌شده**

| کلید سنجه | واحد خام | واحد ذخیره‌شده | معنا |
|---|---|---|---|
| `workload.logical_reads` | count | count_per_second | خواندن buffer cache بر ثانیه پس از مشتق‌سازی. |
| `workload.physical_reads` | count | count_per_second | خواندن دیسک بر ثانیه. |
| `workload.redo_bytes` | bytes | bytes_per_second | نرخ تولید redo. |
| `workload.user_commits` | count | count_per_second | نرخ commit. |
| `workload.user_rollbacks` | count | count_per_second | نرخ rollback. |

نمونه‌های خام gaugeهای یک *شمارنده* هستند: `value = NULL`، `raw_value` = عدد تجمعی و `kind = counter`. نرخ بر ثانیه زمانی پر می‌شود که اجرای فعلی کامل و اجرای قبلی مشخص شده باشد.

**F. نحوه استفاده OraPulse از داده‌ها**

- نمودار workload به این پرسش پاسخ می‌دهد که «پایگاه‌داده هم‌اکنون چه می‌کند»: خواندن از cache در برابر دیسک، حجم redo و گذردهی تراکنش.
- **کارایی buffer cache** ≈ `1 − physical_reads_rate / logical_reads_rate`؛ فقط زمانی معتبر است که مخرج به‌اندازه کافی بزرگ باشد. نسبت پایین می‌تواند نشان دهد مجموعه کاری از buffer cache بزرگ‌تر است یا اسکن‌های direct-path غالب‌اند.
- **نسبت rollback** = `rollbacks / (commits + rollbacks)`. افزایش پایدار نشانه خطای برنامه یا کار دسته‌ای است که مکرراً لغو می‌شود.
- **نرخ redo** ورودی اصلی گفت‌وگو درباره ظرفیت redo log و هم‌بسته‌سازی تأخیر apply در recovery/standby است.
- `workload.logical_reads` یکی از چهار کارت سنجه نمای کلی است.

**G. تحلیل تاریخی**

- **نرخ** = `(current_raw − previous_raw) / elapsed_seconds`؛ فقط وقتی محاسبه می‌شود که دو نمونه متعلق به اجراهای متوالی یک گروه، دارای اثر انگشت نمونه یکسان باشند و `current_raw ≥ previous_raw`.
- **وضعیت‌های کیفیت** تفسیر را هدایت می‌کنند: `baseline` (نمونه نخست پس از شروع یا پس از شکاف)، `counter_reset` (راه‌اندازی مجدد)، `instance_changed`، `invalid_interval` (زمان سپری‌شده نامثبت)، `unavailable` (مفقود/منفی/غیرمتناهی). فقط در حالت باقیمانده نرخ `valid` است.
- پس از راه‌اندازی مجدد، یک بازه `counter_reset` و سپس یک `baseline` تازه انتظار می‌رود؛ هرگز نمودار را از روی این مرز پیوسته رسم نکنید.
- سنجه‌های افق طولانی‌تر: `sum(rate × interval)` ساعتی، کل خواندن‌های آن ساعت را تقریب می‌زند؛ قله نرخ روزانه معیاری برای ظرفیت است؛ مقایسه هفته‌به‌هفته در ساعت یکسان، رشد را از بار دوره‌ای کارهای دسته‌ای جدا می‌کند.

**H. محدودیت‌ها و ملاحظات**

- این شمارنده‌ها در سطح **نمونه** و **از راه‌اندازی نمونه به‌صورت تجمعی** هستند؛ تقسیم مقدار تجمعی بر uptime میانگین کل عمر را می‌دهد که برای تشخیص مشکل فعلی بی‌فایده است. همیشه از نرخ مشتق‌شده استفاده کنید.
- هیچ تمایزی میان خواندن foreground و background یا کار کاربر و کار بازگشتی وجود ندارد.
- خواندن فیزیکی به‌تنهایی تأخیر یا گذردهی I/O را نمی‌سنجد؛ نرخ خواندن بالا ممکن است هنگام گرم‌شدن cache بی‌ضرر باشد.
- نام statistic با املای اشتباه بی‌سروصدا ناپدید می‌شود: ردیف برنمی‌گردد، نرمال‌ساز چیزی برایش تولید نمی‌کند و فقط همان کلید غایب می‌ماند. نام‌های بالا statisticهای مستند Oracle هستند، اما هیچ assertای تغییر نام مختص نسخه را تشخیص نمی‌دهد.
- ایجاد مجدد نمونه (راه‌اندازی مجدد) هر پنج شمارنده را reset می‌کند. منطق delta این حالت را مدیریت می‌کند، اما histogram یا نمودار تجمعی در بازه راه‌اندازی مجدد باید بخش‌بندی شود.
- دسترسی لازم: `SELECT` روی `V_$SYSSTAT`.

---

### METRIC-006 — زمان CPU میزبان

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.WORKLOAD]`، بخش `host_cpu` |
| اجراکننده | `OracleMetricCollector.collect`؛ نرمال‌سازی با قواعد workload (`normalize_rows(MetricGroup.WORKLOAD, …)`) |
| Binding | ندارد؛ انتظار می‌رود دو ردیف باشد |
| تناوب | گروه workload، پیش‌فرض 20 s |
| مقدار مشتق‌شده | `host.cpu_percent`، پس از ماندگاری نرخ‌های خام در `worker/service.py` محاسبه می‌شود |

**B. SQL اصلی**

```sql
SELECT stat_name AS name, value
  FROM v$osstat
 WHERE stat_name IN ('BUSY_TIME', 'IDLE_TIME')
```

**C. توضیح فنی**

- `V$OSSTAT` آمار سیستم‌عامل را به‌صورت جفت‌های `(STAT_NAME, VALUE)` گزارش می‌کند. نام‌گذاری مجدد `STAT_NAME` به `name` به نرمال‌ساز مشترک workload اجازه می‌دهد برای این پرس‌وجو و `V$SYSSTAT` تنها یک ستون `name` بخواند؛ دیکشنری‌های نگاشت در سمت کلاینت case-fold می‌شوند، بنابراین `BUSY_TIME` و `busy_time` هر دو کار می‌کنند.
- `BUSY_TIME` و `IDLE_TIME` tickهای تجمعی CPU برحسب **صدم ثانیه** هستند که روی همه پردازنده‌های میزبان جمع شده‌اند. آن‌ها مقدار بر ثانیه یا مقدار به‌ازای هر پردازنده نیستند.
- این دو ردیف با هم کل میزبان را توصیف می‌کنند: `BUSY_TIME + IDLE_TIME` کل زمان CPU ثبت‌شده در همه CPUهاست. نسبت *نرخ‌های* آن‌ها، میزان استفاده CPU میزبان را نشان می‌دهد.
- چون مقدارها از راه‌اندازی نمونه تجمعی‌اند، مقداری که هنگام جمع‌آوری ذخیره می‌شود نیز شمارنده است (`value = NULL` و `raw_value` مقداردهی شده است).
- فقط این دو ردیف انتخاب می‌شوند؛ `NUM_CPUS`، `NUM_CPU_CORES`، `LOAD`، `PHYSICAL_MEMORY_BYTES` و ردیف‌های به‌ازای هر CPU در view موجودند، اما جمع‌آوری نمی‌شوند.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$OSSTAT` | نمای کارایی پویا | شمارنده‌های تجمعی سیستم‌عامل که Oracle از سیستم‌عامل نمونه‌برداری می‌کند | وابسته به سکو: ردیف‌های `STAT_NAME` موجود برحسب سیستم‌عامل و انتشار Oracle فرق می‌کنند. این تنها view در OraPulse است که *دسترس‌پذیری ردیف‌ها* (نه فقط خود view) برحسب سکو تغییر می‌کند. |

**E. داده‌های گردآوری‌شده**

| کلید سنجه | واحد خام | واحد ذخیره‌شده | معنا |
|---|---|---|---|
| `host.cpu_busy_time_cs` | centiseconds | centiseconds_per_second | نرخ زمان مشغول CPU میزبان، جمع‌شده روی همه پردازنده‌ها. |
| `host.cpu_idle_time_cs` | centiseconds | centiseconds_per_second | نرخ زمان بیکار CPU میزبان، جمع‌شده روی همه پردازنده‌ها. |
| `host.cpu_percent` | percent | percent | میزان استفاده مشتق‌شده CPU میزبان؛ gauge، کیفیت `valid` و `raw_value = NULL`. |

**F. نحوه استفاده OraPulse از داده‌ها**

- عدد اصلی «CPU» در داشبورد همان `host.cpu_percent` است: **busy_rate / (busy_rate + idle_rate) × 100**؛ فقط وقتی محاسبه می‌شود که هر دو نرخ `valid` و مجموعشان مثبت باشد.
- قاعده هشدار `host_cpu` در 75 % هشدار و در 90 % بحرانی می‌شود (قابل پیکربندی برای هر هدف)، همراه با پسماند و دوره سکون.
- مقایسه `host.cpu_percent` با شمارنده‌های workload پایگاه‌داده به نخستین پرسش عیب‌یابی هر رخداد کارایی پاسخ می‌دهد: آیا میزبان اشباع است و اگر بله، آیا پایگاه‌داده عامل کار است؟ CPU بالای میزبان همراه با خواندن منطقی ثابت، به عللی بیرون از پایگاه‌داده اشاره می‌کند؛ نرخ بالای خواندن منطقی همراه با CPU متوسط به فشار buffer cache یا SQL ناکارآمد اشاره دارد.
- چون مقدارها کل میزبان را پوشش می‌دهند، مبنای مناسبی برای این پرسش نیز هستند که «آیا روی این میزبان ظرفیت CPU برای یک نمونه دیگر وجود دارد؟»؛ عدد CPU مختص پایگاه‌داده به این پرسش پاسخ نمی‌داد.

**G. تحلیل تاریخی**

- نرخ‌ها: `Δcentiseconds / Δseconds`؛ یعنی صدم ثانیه CPU به‌ازای هر ثانیه. برای N پردازنده، بیشینه نظری `busy_rate + idle_rate` برابر `100 × N` است؛ فرمول درصد، N را خنثی می‌کند.
- برای یک ثانیه زمان دیواری روی میزبان 16-CPU، مقدار `busy_rate ≈ 1600` یعنی اشباع کامل.
- درصد نسبت دو نرخ مشتق‌شده است و هر دو پرچم کیفیت را به ارث می‌برد: اگر هرکدام از نرخ‌ها `valid` نباشد (baseline، reset، شکاف)، `host.cpu_percent` اصلاً تولید نمی‌شود — نقطه‌ای مفقود، نه صفر.
- میانگین زمانی و بیشینه استفاده در هر بازه ورودی‌های استاندارد برنامه‌ریزی ظرفیت هستند. چون tickهای خام تجمعی و مربوط به کل میزبان‌اند، جمع‌کردن نمونه‌های هدف‌های مختلف روی همان میزبان شمارش مضاعف ایجاد می‌کند؛ OraPulse تجمیع در سطح میزبان ندارد و چنین کاری نمی‌کند.

**H. محدودیت‌ها و ملاحظات**

- **وابستگی به سکو.** در سکوهایی که Oracle، `BUSY_TIME`/`IDLE_TIME` را منتشر نمی‌کند، view وجود دارد اما ردیف‌ها وجود ندارند: بخش `available` است و صفر ردیف دارد؛ بنابراین هیچ سنجه CPU تولید نمی‌شود و `host.cpu_percent` غایب است (در نتیجه قاعده هشدار فعال نمی‌شود). این با خطای privilege تفاوت دارد و به شکل `view_unavailable` دیده نمی‌شود.
- **در سطح میزبان، نه نمونه.** در سناریوی تجمیع، درصد همه فرایندهای میزبان را شامل می‌شود. OraPulse سنجه CPU به‌ازای هر نمونه ندارد و آمار CPU مصرف‌شده در `V$SYSSTAT` را جمع‌آوری نمی‌کند.
- **تعداد CPU موجود نیست.** `NUM_CPUS`/`NUM_CPU_CORES` جمع‌آوری نمی‌شوند؛ بنابراین نمی‌توان میزان استفاده را به‌ازای هر هسته بیان کرد و تغییر شمار CPU میزبان (تغییر اندازه VM) در نرخ‌های خام به‌صورت جابه‌جایی بی‌توضیح و با درصد ثابت دیده می‌شود.
- **شمارنده‌های تجمعی.** tickها از زمان راه‌اندازی نمونه انباشته می‌شوند؛ پس از uptime طولانی، تغییر یک‌ثانیه‌ای نسبت به مقدار خام بسیار کوچک است. نرخ مشتق‌شده متأثر نمی‌شود، اما نمودار تجمعی خوانا نیست.
- **مجازی‌سازی.** سرقت CPU و محدودسازی hypervisor نمایش داده نمی‌شوند؛ ممکن است مهمان زمانی را «مشغول» نشان دهد که عملاً CPU دریافت نکرده است.
- **نمونه‌های تازه‌راه‌اندازی‌شده.** بلافاصله پس از راه‌اندازی، وضوح صدم‌ثانیه‌ای می‌تواند در یک بازه نویز ایجاد کند؛ درصد فقط وقتی هر دو نرخ معتبر باشند محاسبه می‌شود، اما به مقدارهای اولیه باید اعتماد کمتری داشت.
- دسترسی لازم: `SELECT` روی `V_$OSSTAT`.

---

### METRIC-007 — زمان انتظار برحسب کلاس انتظار

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.WAITS]`، بخش `classes` |
| اجراکننده | `OracleMetricCollector.collect`، گروه waits |
| Binding | ندارد. درون پرس‌وجو با ثابت `FETCH FIRST 20 ROWS ONLY` محدود است؛ `bounded=False` است، پس `:row_limit` ارسال نمی‌شود، اما collector همچنان کنترل عمومی واکشی `row_limit + 1` را اعمال می‌کند (`collector_max_rows`، پیش‌فرض 100) |
| تناوب | گروه waits، پیش‌فرض 45 s |

**B. SQL اصلی**

```sql
SELECT wait_class,
       SUM(time_waited)  AS time_waited,
       SUM(total_waits)  AS total_waits
  FROM v$system_wait_class
 WHERE wait_class <> 'Idle'
 GROUP BY wait_class
 ORDER BY time_waited DESC
 FETCH FIRST 20 ROWS ONLY
```

**C. توضیح فنی**

- `V$SYSTEM_WAIT_CLASS` از پیش برای هر کلاس انتظار یک ردیف دارد. بنابراین `SUM … GROUP BY wait_class` در پایگاه‌داده تک‌نمونه‌ای عملاً عملیاتی همانی است؛ این کار باعث می‌شود دستور در برابر viewی که به‌ازای هر کلاس بیش از یک ردیف دارد (مثلاً خروجی جداشده بر اساس `CON_ID`) مقاوم بماند و بخش‌ها را جمع کند.
- `wait_class <> 'Idle'` کلاس idle را حذف می‌کند؛ در غیر این صورت زمان انتظار کل را با زمان انتظار کلاینتی غالب می‌کرد و شاخصی برای contention نبود.
- `ORDER BY time_waited DESC` به alias تجمیع‌شده اشاره دارد؛ Oracle اجازه مرتب‌سازی بر اساس alias انتخاب را می‌دهد. نتیجه کلاس‌هایی را فهرست می‌کند که از زمان راه‌اندازی بیشترین زمان انتظار را مصرف کرده‌اند.
- `FETCH FIRST 20 ROWS ONLY` ثابت زمان کامپایل است، نه bind. Oracle 19c چهارده کلاس انتظار دارد که سیزده تای آن‌ها غیربیکارند (Application، Administrative، Cluster، Commit، Concurrency، Configuration، Network، Other، Queueing، Recovery، Scheduler، System I/O، User I/O)، پس این سقف یک محدودیت ایمنی است، نه فیلتری فعال. اگر انتشار آینده بیش از 20 کلاس اضافه کند، دستور مجموعه را بی‌سروصدا می‌بُرد: کنترل عمومی واکشی collector با `collector_max_rows` (پیش‌فرض 100) مقایسه می‌کند، نه با 20؛ بنابراین نتیجه 21 ردیفی پذیرفته می‌شود.
- هر دو معیار انتخابی **شمارنده تجمعی برحسب صدم ثانیه** (یک‌صدم ثانیه) هستند: `TIME_WAITED` و `TOTAL_WAITS`. این view گونه‌های `_FG` (`TIME_WAITED_FG`، `TOTAL_WAITS_FG`) را نیز دارد که فقط انتظارهای foreground را دربرمی‌گیرند؛ OraPulse آن‌ها را انتخاب نمی‌کند، پس انتظارهای فرایندهای پس‌زمینه هم شامل می‌شوند.
- فیلتر `CON_ID` نداریم: از root در CDB، view مقدارهای کل نمونه (CON_ID 0) را گزارش می‌کند.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SYSTEM_WAIT_CLASS` | نمای کارایی پویا | تجمعی از زمان راه‌اندازی نمونه | در سطح نمونه و تجمیع‌شده روی تمام نشست‌ها. یک ردیف برای هر کلاس انتظار. وضوح صدم ثانیه. |

Viewهای مرتبطی که **استفاده نمی‌شوند**: `V$SYSTEM_EVENT` (به‌ازای هر رویداد)، `V$SESSION_WAIT` / `V$SESSION_EVENT` (به‌ازای هر نشست)، `V$ACTIVE_SESSION_HISTORY` (ASH، قابلیت دارای مجوز، استفاده نمی‌شود).

**E. داده‌های گردآوری‌شده**

| کلید سنجه | بُعد | واحد خام | واحد ذخیره‌شده | معنا |
|---|---|---|---|---|
| `waits.time_waited` | wait class | centiseconds | centiseconds_per_second | زمان انتظاری که هر کلاس در هر ثانیه و در مجموع روی همه نشست‌ها انباشته می‌کند. |
| `waits.total_waits` | wait class | count | count_per_second | رویدادهای انتظاری که در هر ثانیه در آن کلاس کامل می‌شوند. |

نمونه‌های خام مقدارهای تجمعی دارند؛ نرخ‌ها مشتق می‌شوند. کلاس انتظار بُعد سری است، بنابراین هر کلاس یک شمارنده مستقل دارد.

**F. نحوه استفاده OraPulse از داده‌ها**

- کلاس انتظار غالب سریع‌ترین نشانه از این است که وقتی پایگاه‌داده منتظر است، زمان *کجا* می‌رود:
  - **User I/O** — خواندن/نوشتن کندتر از نیاز نشست است (زیرسامانه I/O، تأخیر ذخیره‌سازی، اسکن‌های بزرگ).
  - **System I/O** — I/O پس‌زمینه (DBWR/LGWR/ARCn) با کار foreground رقابت می‌کند.
  - **Concurrency** — contention در enqueue/latch (بلوک‌های داغ، sequenceهای داغ، indexهای مفقود که تعداد زیادی consistent read از یک بلوک را باعث می‌شوند).
  - **Application** — قفل‌گذاری در سطح برنامه یا انتظار صریح (`enq: TX - row lock contention`، `library cache lock` ناشی از DDL برنامه).
  - **Commit** — تأخیر نوشتن redo هنگام commit؛ افزایش انتظار commit نشانه‌ای از log-writer/ذخیره‌سازی است.
  - **Network** — زمان انتقال سمت کلاینت؛ به مشکل مجموعه نتیجه یا شبکه اشاره دارد، نه ناکارآمدی SQL.
  - **Configuration**، **Administrative**، **Queueing**، **Recovery**، **Scheduler**، **Cluster**، **Other** — وضعیت‌های عملیاتی مشخص (تعویض فایل log، RMAN، Streams/AQ، recovery، زمان‌بندی job، global cache در RAC).
- دو نمای مشتق‌شده از همین داده مفیدند:
  - **سهم زمان انتظار** = `time_waited_rate(class) / Σ time_waited_rate(all classes)`؛
  - **میانگین انتظار به‌ازای رویداد** = `time_waited_rate / total_waits_rate` ثانیه برای هر انتظار.
- چون نرخ روی نشست‌ها جمع می‌شود، تقسیم مجموع همه کلاس‌ها بر 100، **میانگین تعداد نشست‌هایی را نشان می‌دهد که** روی رویدادهای غیربیکار منتظرند — عددی مفید برای «چه میزان هم‌روندی گیر کرده است» که هیچ نمای منفرد نشست نمی‌تواند ارائه کند.

**G. تحلیل تاریخی**

- مشتق‌سازی از مسیر استاندارد شمارنده پیروی می‌کند: `Rate = Δcentiseconds / Δseconds`.
- سری را بر اساس نسل نمونه (اثر انگشت) قطعه‌بندی کنید؛ راه‌اندازی مجدد همه کلاس‌ها را reset می‌کند.
- کلاسی که از زمان راه‌اندازی هیچ انتظاری نداشته، در کل از نتیجه حذف می‌شود — غیبت یعنی «انتظاری ثبت نشده»، نه «در دسترس نیست». کلاسی که در میانه سری ظاهر می‌شود، از نقطه `baseline` آغاز می‌شود.
- زمان انتظار تجمیع شده است؛ یک انتظار قفل 30 ثانیه‌ای شدید ممکن است ساعت‌ها بر نمودار غالب بماند. رسم هم نرخ و هم سهم تجمعی این اثر را آشکار می‌کند.
- مجموع صفر را مدیریت کنید: سهم انتظار به مخرج مثبت نیاز دارد؛ میانگین انتظار به‌ازای رویداد در بازه به `total_waits_rate > 0` نیاز دارد (ممکن است یک کلاس در بازه زمانی انتظار ثبت کند، اما رویدادی تکمیل نشود).

**H. محدودیت‌ها و ملاحظات**

- **انتظارهای foreground و background با هم مخلوط‌اند.** `TIME_WAITED` هر دو را دربرمی‌گیرد؛ ستون‌های `_FG` جمع‌آوری نمی‌شوند. بنابراین I/O پس‌زمینه حین checkpointing می‌تواند شبیه I/O برنامه دیده شود.
- **جزئیات به‌ازای رویداد یا نشست وجود ندارد.** «User I/O» مشخص نمی‌کند مشکل `db file sequential read` است یا `direct path read`؛ برای آن به `V$SYSTEM_EVENT` نیاز است (جمع‌آوری نمی‌شود، اما کم‌هزینه است و فعلاً غایب است — بخش 8 را ببینید).
- **وضوح صدم ثانیه.** در نمونه آرام، سهم یک رویداد ممکن است تا زمان انباشته‌شدن دیده نشود؛ انتظارهای کوتاه کمتر از واقع نشان داده می‌شوند.
- **محلی به نمونه.** در RAC هر نمونه شمارنده‌های خودش را دارد؛ OraPulse گونه `GV$` ندارد و نمی‌تواند نمایه انتظار در سطح کل پایگاه‌داده تولید کند.
- **انتساب در سطح PDB** در دسترس نیست: از root، view در سطح نمونه است؛ از PDB ممکن است فقط همان PDB را گزارش کند (تأییدنشده، بخش 7.3 را ببینید).
- **پایگاه‌داده‌ای که CPU آن محدودکننده است، انتظار کمی نشان می‌دهد**؛ نه «انتظارهای سالم». تحلیل انتظار باید همواره همراه CPU میزبان و نرخ workload خوانده شود؛ زمان انتظار کم همراه با CPU اشباع‌شده یعنی مشکل CPU.
- **سقف 20 ردیف با حد پیکربندی‌شده هم‌تراز نیست.** چون ثابت درون SQL است، اما کنترل سرریز با `collector_max_rows` (100) مقایسه می‌کند، نتیجه 21 تا 100 ردیفی بی‌سروصدا بریده می‌شود. با 13–14 کلاس در انتشارهای فعلی این وضعیت نظری است، اما جایی assert نشده است.
- `SUM()` از شکست‌هایی شبیه `ORA-01427` جلوگیری می‌کند، اما ردیف‌های تکراری را نیز به‌جای گزارش‌کردن، بی‌سروصدا با هم ترکیب می‌کند.
- دسترسی لازم: `SELECT` روی `V_$SYSTEM_WAIT_CLASS`.

---

### METRIC-008 — اندازه SGA و تخصیص PGA

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.MEMORY]`، بخش `memory` |
| اجراکننده | `OracleMetricCollector.collect`، گروه memory |
| Binding | ندارد؛ انتظار می‌رود سه ردیف باشد |
| تناوب | گروه memory، پیش‌فرض 60 s |

**B. SQL اصلی**

```sql
SELECT 'sga_bytes' AS name, SUM(value) AS value
  FROM v$sga
UNION ALL
SELECT name, value
  FROM v$pgastat
 WHERE name IN ('total PGA allocated', 'total PGA inuse')
```

**C. توضیح فنی**

- `V$SGA` به‌ازای هر مؤلفه SGA یک ردیف دارد (`Fixed Size`، `Variable Size`، `Database Buffers`، `Redo Buffers`) و `VALUE` هرکدام برحسب **بایت** است. `SUM(value)` مؤلفه‌ها را در یک مقدار کل SGA جمع می‌کند. literalِ `'sga_bytes'` به‌عنوان نام آماری ساختگی به‌کار رفته تا هر دو شاخه دو ستون یکسان تولید کنند و کلاینت بتواند ردیف‌ها را بر اساس نام کلیدگذاری کند.
- `UNION ALL` (نه `UNION`) از مرحله مرتب‌سازی/حذف تکراری جلوگیری می‌کند؛ شاخه‌ها با هم برخورد نمی‌کنند چون فیلتر `V$PGASTAT` فقط دو نام آماری PGA را می‌پذیرد و هیچ‌یک `sga_bytes` نیست.
- ردیف‌های `V$PGASTAT` به شکل `(NAME, VALUE, UNIT)` هستند. دو نام انتخاب‌شده در view با حروف کوچک‌اند. `VALUE` آن‌ها از پیش برحسب بایت است (`UNIT` می‌گوید `bytes`)؛ OraPulse ستون `UNIT` را انتخاب نمی‌کند، پس فرض بایت به‌جای خواندن از view در کد ثابت شده است.
- اگر `V$SGA` ردیفی برنگرداند، `SUM()` مقدار `NULL` می‌دهد؛ نرمال‌ساز مقدار غیرعددی را حذف می‌کند، بنابراین کلید غایب می‌ماند، نه صفر.
- نام و نوع ستون‌های شاخه اول، شکل نتیجه را تعیین می‌کند؛ literal از نوع `VARCHAR2` و `SUM` از نوع `NUMBER` است و با `NAME`/`VALUE` در `V$PGASTAT` مطابقت دارد.
- فیلتر `CON_ID` و پارامترهای مدیریت هدف/حافظه خوانده نمی‌شوند.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SGA` | نمای کارایی پویا | لحظه‌ای | اندازه مؤلفه‌های SGA فعلی، برحسب بایت. با تغییر اندازه مؤلفه‌ها در مدیریت خودکار/اشتراکی حافظه تغییر می‌کند. |
| `V$PGASTAT` | نمای کارایی پویا | لحظه‌ای، در سطح نمونه | آمار PGA، برحسب بایت. `total PGA allocated` می‌تواند به‌درستی از `pga_aggregate_target` بیشتر شود؛ `total PGA inuse` بخشی است که در حال حاضر استفاده می‌شود. |

**E. داده‌های گردآوری‌شده**

| کلید سنجه | واحد | نوع | معنا |
|---|---|---|---|
| `memory.sga_bytes` | bytes | gauge | کل SGA تخصیص‌یافته برای این نمونه. |
| `memory.pga_allocated_bytes` | bytes | gauge | حافظه PGA که نمونه در حال حاضر تخصیص داده است. |
| `memory.pga_inuse_bytes` | bytes | gauge | بخشی از حافظه PGA تخصیص‌یافته که در حال حاضر استفاده می‌شود. |

همه gaugeها برحسب **بایت** هستند (نه KB و نه MB). در نمایش باید تبدیل شوند؛ API بایت خام برمی‌گرداند و frontend آن را قالب‌بندی می‌کند.

**F. نحوه استفاده OraPulse از داده‌ها**

- `memory.sga_bytes` یکی از چهار کارت سنجه نمای کلی است و در داشبورد نمودار می‌شود.
- **سربار PGA هنگام بیکاری** = `pga_allocated_bytes − pga_inuse_bytes`. فاصله زیاد و پایدار یعنی نمونه PGA تخصیص‌یافته‌ای را نگه داشته که استفاده نمی‌کند — که معمولاً پس از تغییر اندازه کاری یا کاهش `pga_aggregate_target` رخ می‌دهد.
- روندهای SGA و PGA تغییر اندازه در مدیریت حافظه (AMM/ASMM)، اثر تغییر پارامتر و این‌که آیا افزایش حافظه واقعاً اعمال شده است را نشان می‌دهند.
- نه هدف SGA و نه هدف PGA جمع‌آوری نمی‌شوند؛ بنابراین OraPulse نمی‌تواند «درصد استفاده از حافظه» را محاسبه کند و قاعده هشدار حافظه‌ای ندارد. هر آستانه‌ای باید نسبی (مثلاً تغییر پله‌ای) یا مطلق (بایت) باشد، نه درصدی از یک هدف.

**G. تحلیل تاریخی**

Gauge؛ مشتق‌سازی نرخ نداریم. تحلیل‌های معتبر:

- تشخیص تغییر پله‌ای — تغییر SGA/PGA معمولاً پس از راه‌اندازی مجدد یا تغییر پارامتر رخ می‌دهد، پس آن را با `startup_time` و اثر انگشت نمونه هم‌بسته کنید؛
- بیشینه و کمینه در هر بازه — تخصیص PGA وابسته به workload است و ممکن است طی چند دقیقه بسیار تغییر کند؛ تناوب 60 s پوش این تغییرات را نمونه‌برداری می‌کند، نه هر گذرای کوتاه را؛
- نسبت `pga_inuse / pga_allocated` — نسبت کم در فعالیت کم طبیعی است و نشانه نشت نیست؛
- شیب بلندمدت `sga_bytes` — با ASMM کل SGA ثابت است، پس روند داشتن یعنی تغییر اندازه رخ داده است.

**H. محدودیت‌ها و ملاحظات**

- **هدف وجود ندارد، پس درصد هم نداریم.** `SGA_TARGET`، `SGA_MAX_SIZE`، `PGA_AGGREGATE_TARGET`، `PGA_AGGREGATE_LIMIT` و `MEMORY_TARGET` پرس‌وجو نمی‌شوند. با داده فعلی نمی‌توان هشدار حافظه را برحسب «درصد هدف» بیان کرد.
- رفتار مستندشده زیر فشار این است که `pga_allocated_bytes > pga_aggregate_target`؛ این خطا نیست، اما بدون مقدار هدف OraPulse حتی نمی‌تواند به آن اشاره کند.
- مجموع SGA چیزی است که نمونه در اختیار دارد، نه حافظه آزاد میزبان. آمار حافظه میزبان جمع‌آوری نمی‌شود.
- PGA در سطح نمونه است؛ تفکیک به‌ازای نشست یا مؤلفه وجود ندارد و تخصیص منفرد بزرگ (پرس‌وجوی موازی، sortهای بزرگ) فقط به‌صورت افزایش کل دیده می‌شود.
- مؤلفه‌های `V$SGA` بین انتشارها کمی تفاوت دارند (مثلاً وجود ردیف `Shared Pool` در برخی viewها)؛ جمع‌کردن در برابر این تغییر مقاوم است، اما مجموع را نمی‌توان با فهرستی که دستی از انتشار دیگری جمع شده مقایسه کرد.
- CDB/PDB: SGA متعلق به نمونه (root) است؛ PGA هم بخشی مشترک و هم بخشی منتسب به PDB دارد. چون `CON_ID` انتخاب نمی‌شود، نمای سطح PDB قابل ارائه نیست (تأییدنشده، بخش 7.3 را ببینید).
- دسترسی لازم: `SELECT` روی `V_$SGA` و `V_$PGASTAT`.

---

### METRIC-009 — استفاده از فضای tablespace دائمی، undo و موقت

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.STORAGE]`، بخش `tablespaces` |
| اجراکننده | `OracleMetricCollector.collect`، گروه storage |
| Binding | `:row_limit` — `collector_max_rows`، پیش‌فرض 100 (1–200) |
| تناوب | گروه storage، پیش‌فرض 300 s |
| ردیف‌های جزئیات | در `op_tablespace_samples` ذخیره می‌شوند (حد 200)، همراه با مقدار temp که بر اساس نام متصل شده است |

**B. SQL اصلی**

```sql
SELECT m.tablespace_name,
       m.used_space * t.block_size      AS used_bytes,
       m.tablespace_size * t.block_size AS capacity_bytes
  FROM dba_tablespace_usage_metrics m
  JOIN dba_tablespaces t
    ON t.tablespace_name = m.tablespace_name
 ORDER BY m.tablespace_name
 FETCH FIRST :row_limit ROWS ONLY
```

**C. توضیح فنی**

- `DBA_TABLESPACE_USAGE_METRICS`، `USED_SPACE` و `TABLESPACE_SIZE` را **برحسب بلوک** گزارش می‌کند، نه بایت. `DBA_TABLESPACES.BLOCK_SIZE` (تعداد بایت در هر بلوک آن tablespace) ضریب تبدیل است و دلیل اصلی وجود join همین است. اگر فرض می‌شد اندازه بلوک پایگاه‌داده در همه tablespaceها یکسان است، مقدار tablespaceای با اندازه بلوک غیرپیش‌فرض اشتباه محاسبه می‌شد؛ پس join ضروری است، نه تزئینی.
- `TABLESPACE_NAME` در `DBA_TABLESPACES` یکتا است؛ بنابراین join درونی یک‌به‌یک است و نمی‌تواند ردیف‌ها را تکثیر یا مقدار را افزایش دهد.
- در مستندات، `TABLESPACE_SIZE` **حداکثر اندازه ممکن** tablespace است، نه اندازه تخصیص‌یافته فعلی — در datafileهای خودگستر، مجموع `MAXBYTES` است. بنابراین `capacity_bytes` مشتق‌شده، سقف ظرفیت است.
- `USED_PERCENT` در `DBA_TABLESPACE_USAGE_METRICS` وجود دارد، اما انتخاب نشده است: OraPulse درصد را خودش مشتق می‌کند تا صورت و مخرج هر دو ذخیره و قابل ممیزی باشند.
- `ORDER BY tablespace_name` بریدن نتیجه را قطعی می‌کند — اما بر اساس ترتیب *الفبایی*، نه «پرترین ابتدا». اگر tablespaceها از `row_limit` بیشتر باشند، نام‌های بعدی حذف می‌شوند (بخش H را ببینید).
- فیلتر `CON_ID` و تصویرسازی در سطح datafile وجود ندارد.
- این view، tablespaceهای دائمی، موقت و undo را پوشش می‌دهد. یعنی tablespaceهای موقت هم اینجا و هم در METRIC-010 ظاهر می‌شوند، اما با معنای متفاوت (segmentهای تخصیص‌یافته در برابر استفاده واقعی temp).

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `DBA_TABLESPACE_USAGE_METRICS` | نمای data dictionary | استفاده تجمیعی لحظه‌ای از فضا | `USED_SPACE`، `TABLESPACE_SIZE` برحسب بلوک؛ `USED_PERCENT` نیز موجود است. tablespaceهای دائمی، موقت و undo را پوشش می‌دهد. |
| `DBA_TABLESPACES` | نمای data dictionary | فراداده tablespace | `BLOCK_SIZE` برحسب بایت؛ `CONTENTS`، `LOGGING`، `EXTENT_MANAGEMENT` و `SEGMENT_SPACE_MANAGEMENT` را نیز گزارش می‌کند که OraPulse جمع‌آوری نمی‌کند. |

**E. داده‌های گردآوری‌شده**

| کلید سنجه | بُعد | واحد | معنا |
|---|---|---|---|
| `storage.tablespace_used_bytes` | tablespace name | bytes | فضای در حال استفاده درون tablespace. |
| `storage.tablespace_capacity_bytes` | tablespace name | bytes | حداکثر اندازه ممکن tablespace. |

هر دو gauge هستند؛ بایت، نه بلوک و نه MB.

**F. نحوه استفاده OraPulse از داده‌ها**

- **درصد استفاده** = `used_bytes / capacity_bytes × 100`؛ فقط وقتی `capacity_bytes > 0` محاسبه می‌شود. هشدار `tablespace_usage` در 80 % (هشدار) و 90 % (بحرانی)، همراه با پسماند/دوره سکون، فعال می‌شود.
- داشبورد برای هر tablespace، used و capacity را به‌صورت دو سری نمودار می‌کند (خط ظرفیت فقط هنگام تغییر اندازه tablespace جابه‌جا می‌شود).
- **نرخ رشد** و **روزهای تا پرشدن**: `growth = Δused/Δt`؛ `days = (capacity − used)/growth` (برحسب روز). این کاربردی‌ترین محاسبه برنامه‌ریزی ظرفیت است که OraPulse با داده فعلی می‌تواند انجام دهد.
- مقایسه بایت‌های مصرف‌شده با ظرفیت، «نزدیک پرشدن به‌علت کوچک بودن tablespace» را از «نزدیک پرشدن به‌علت رشد واقعی» جدا می‌کند: خط صاف used همراه با درصد بالا تصمیم اندازه‌گذاری است، شیب تند نشانه مشکل رشد داده.
- tablespaceهای undo و temp در همان فضای نام سری‌ها قرار دارند، اما باید متفاوت تفسیر شوند: استفاده undo تابع نگه‌داری است و استفاده temp تابع نشست.

**G. تحلیل تاریخی**

Gauge؛ نرخ مشتق نمی‌شود، اما می‌توان سنجه‌های قطعی مشتق کرد:

- میزان استفاده در طول زمان — افزایش پله‌ای پس از بارگذاری حجیم مورد انتظار است؛ افزایش بدون deployment نشانه رشد داده است؛
- تغییر ظرفیت — جهش `capacity_bytes` یعنی تغییر اندازه (افزودن datafile / افزایش `MAXSIZE`)؛
- برآورد روزهای تا پرشدن (بالا)، با این ملاحظه که رشد خطی فرض شده است؛
- نرخ رشد روزانه/هفتگی از `(max(used) − min(used)) / period` که نسبت به تفاضل دو نقطه انتهایی در برابر نوسان درون‌روز مقاوم‌تر است.

**H. محدودیت‌ها و ملاحظات**

- **ظرفیت سقف است، نه فضای دیسک.** برای datafileهای خودگستر، `TABLESPACE_SIZE` حداکثری است که فایل‌ها می‌توانند به آن برسند. tablespaceای که 40 % از حداکثرش را مصرف کرده ممکن است از قبل بیشتر فضای فایل‌سیستم را گرفته باشد؛ برعکس، ممکن است به 100 % برسد، درحالی‌که فایل‌سیستم فضای آزاد دارد و `MAXSIZE` پر شده است. فضای آزاد میزبان/فایل‌سیستم جمع‌آوری نمی‌شود.
- **بریدن الفبایی.** نام‌هایی که پس از جایگاه `row_limit`ام در ترتیب الفبایی می‌آیند جمع‌آوری نمی‌شوند. bind و کران واکشی یکسان‌اند، پس کنترل سرریز نمی‌تواند این را تشخیص دهد و بخش همچنان `available` گزارش می‌شود. در پایگاه‌داده‌ای با بیش از 100 tablespace، بعضی موارد برای OraPulse نامرئی می‌مانند.
- **`used_bytes` برای tablespaceهای موقت با `storage.temp_used_bytes` یک معیار نیست.** اولی فضای تخصیص‌یافته به segmentهای temp را طبق view مصرف فضا گزارش می‌کند؛ دومی مجموع `BYTES_USED` در فایل‌های temp است. ممکن است این دو متفاوت باشند. آن‌ها را هرگز با هم جمع نکنید و مجموع یک سری را با ظرفیت سری دیگر مقایسه نکنید.
- «استفاده» از tablespace undo به نگه‌داری/تولید undo وابسته است و نوسان می‌کند؛ نشانه نشت ظرفیت نیست.
- رشد در سطح segment و شیء (کدام جدول رشد کرده؟) جمع‌آوری نمی‌شود؛ از `DBA_SEGMENTS` پرس‌وجو نمی‌شود.
- Viewهای `DBA_*` به `SELECT_CATALOG_ROLE` یا grantهای صریح نیاز دارند (`SELECT` روی viewها/اشیای زیربنایی data dictionary). grantهای `V_$` به‌تنهایی کافی نیستند.
- احتمال (در این نشست تأیید نشده): در پایگاه‌داده‌هایی با datafileهای بسیار زیاد، خواندن `DBA_TABLESPACE_USAGE_METRICS` ممکن است از محاسبه روی `V$TABLESPACE`/`DBA_DATA_FILES` پرهزینه‌تر باشد؛ تناوب 300 s در هر دو حالت سربار را ناچیز نگه می‌دارد.

---

### METRIC-010 — استفاده از segmentهای موقت در هر tablespace موقت

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.STORAGE]`، بخش `temporary` |
| اجراکننده | `OracleMetricCollector.collect`؛ ردیف‌ها **در collector** به `MetricValue`های `storage.temp_used_bytes` تبدیل می‌شوند (نه از طریق `normalize_rows`) و همچنین به‌صورت ردیف جزئیات نگه داشته می‌شوند |
| Binding | `:row_limit` — `collector_max_rows`، پیش‌فرض 100 |
| تناوب | گروه storage، پیش‌فرض 300 s |

**B. SQL اصلی**

```sql
SELECT tablespace_name, SUM(bytes_used) AS used_bytes
  FROM v$temp_space_header
 GROUP BY tablespace_name
 ORDER BY tablespace_name
 FETCH FIRST :row_limit ROWS ONLY
```

**C. توضیح فنی**

- `V$TEMP_SPACE_HEADER` برای هر فایل temp و هر tablespace موقت با مدیریت محلی، یک ردیف دارد (`TABLESPACE_NAME`، `FILE_ID`، `BYTES_USED`، `BYTES_FREE`). تجمیع، بایت‌های استفاده‌شده در همه فایل‌های آن را جمع می‌کند تا برای هر tablespace یک ردیف بسازد.
- `BYTES_USED` فضای فعلی اشغال‌شده توسط segmentهای temp در آن فایل است — استفاده واقعی، نه تخصیص datafile.
- aliasِ `used_bytes` همان چیزی است که collector می‌خواند (`row["used_bytes"]`)؛ تغییر نامش metric را بی‌سروصدا حذف می‌کند، چون collector کلیدهای ثابتی می‌خواند.
- tablespaceهای موقت با مدیریت data dictionary در این view بازنمایی نمی‌شوند؛ فقط tablespaceهای temp با مدیریت محلی ظاهر می‌شوند.
- هیچ ستون ظرفیت یا فضای آزاد انتخاب نمی‌شود؛ `BYTES_FREE` نیز انتخاب نشده است، پس دستور فقط پاسخ می‌دهد «چه مقدار فضای temp در حال استفاده است».
- مرتب‌سازی و bindِ `:row_limit` مانند METRIC-009 عمل می‌کنند (بریدن الفبایی و بی‌صدا).

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$TEMP_SPACE_HEADER` | نمای کارایی پویا | لحظه‌ای، به‌ازای هر فایل temp | فقط tablespaceهای موقت با مدیریت محلی. `BYTES_USED`، `BYTES_FREE` برحسب بایت‌اند. |

Viewهای مکملی که **پرس‌وجو نمی‌شوند**: `V$TEMPSEG_USAGE` (استفاده temp به‌ازای نشست)، `DBA_TEMP_FILES` (اندازه فایل‌های temp)، `V$TEMP_EXTENT_POOL` (وضعیت extent pool).

**E. داده‌های گردآوری‌شده**

| کلید سنجه | بُعد | واحد | معنا |
|---|---|---|---|
| `storage.temp_used_bytes` | tablespace name | bytes | بایت‌هایی که هم‌اکنون در آن tablespace موقت به segmentهای temp تخصیص یافته‌اند. |

Gauge، برحسب بایت.

**F. نحوه استفاده OraPulse از داده‌ها**

- افزایش استفاده temp نشان‌دهنده sortها، hash joinها یا global temporary tableهایی است که به دیسک سرریز کرده‌اند. این وضعیت با زمان انتظار **User I/O** (METRIC-007) و نرخ بالای خواندن منطقی (METRIC-005) در همان بازه هم‌بستگی زیادی دارد.
- مقایسه استفاده temp با *ظرفیت tablespace* از METRIC-009 (join بر اساس نام tablespace در UI یا تحلیل) نشانه قابل استفاده‌ای برای «آیا tablespace موقت نزدیک پرشدن است؟» فراهم می‌کند — اما درصد باید از دو سری متفاوت محاسبه شود و قاعده هشدار این کار را نمی‌کند.
- پنل operational insights، `storage.temp_used_bytes` را برای هر بُعد نمودار می‌کند.

**G. تحلیل تاریخی**

Gauge. موارد مفید:

- اوج فضای temp در هر بازه — عددی برای اندازه‌گذاری tablespace موقت؛
- مدت‌زمان بالاتر از یک آستانه — فشار پایدار temp در برابر یک کار دسته‌ای بزرگ؛
- شکل نمایه روزانه — گزارش شبانه‌ای که حجم زیادی را sort می‌کند، یک الگوی تکرارشونده می‌سازد؛ رشد در آن الگو نشانه افزایش حجم داده است.

مشتق‌سازی نرخ کاربرد ندارد؛ تفاضل دو مقدار gauge یعنی «بایت افزوده‌شده»، نه گذردهی، و مقدار منفی هم معتبر است (temp آزاد شده است).

**H. محدودیت‌ها و ملاحظات**

- **مخرج وجود ندارد.** ظرفیت/فضای آزاد جمع‌آوری نمی‌شود، بنابراین فقط از این پرس‌وجو نمی‌توان درصد تولید کرد. هشدار `tablespace_usage` استفاده واقعی temp را در نظر نمی‌گیرد.
- **هم‌پوشانی نام بُعد با METRIC-009.** هر دو سری `tablespace_name` را به‌عنوان بُعد دارند، اما کلیدهایشان متفاوت است؛ بنابراین برای یک tablespace موقت، هم یک مورد `tablespace_used_bytes` و هم یک مورد `temp_used_bytes` وجود دارد. جمع‌کردن دو کلید شمارش مضاعف است؛ نمایش آن‌ها روی یک محور، مگر با برچسب روشن، گمراه‌کننده است.
- فقط tablespaceهای موقت با مدیریت محلی؛ tablespace موقت با مدیریت data dictionary دیده نمی‌شود.
- محلی به نمونه و وابسته به container؛ استفاده temp در PDB ممکن است از طریق فایل‌های temp خود آن گزارش شود (تأییدنشده، بخش 7.3 را ببینید).
- اگر پایگاه‌داده tablespace موقت نداشته باشد (نادر اما ممکن در نمونه‌های کوچک)، بخش هیچ ردیفی برنمی‌گرداند و سری temp وجود نخواهد داشت — غیبت است، نه صفر.
- دسترسی لازم: `SELECT` روی `V_$TEMP_SPACE_HEADER`.

---

### METRIC-011 — SQL برتر بر اساس زمان تجمعی elapsed

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `GROUP_QUERY_PARTS[MetricGroup.TOP_SQL]`، بخش `top_sql` |
| اجراکننده | `OracleMetricCollector.collect`، گروه top-SQL |
| Binding | `:row_limit` — `collector_sql_max_rows`، پیش‌فرض 50 (1–100)، **مجزا** از `collector_max_rows` |
| تناوب | گروه top-SQL، پیش‌فرض 60 s |
| ردیف‌های جزئیات | در `op_top_sql_samples` (حد 100)، همراه با `plan_hash_value` ذخیره می‌شوند |

**B. SQL اصلی**

```sql
SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions
  FROM v$sqlstats
 WHERE executions > 0
 ORDER BY elapsed_time DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. توضیح فنی**

- `V$SQLSTATS` به‌ازای هر **`SQL_ID` یکتا** یک ردیف دارد و تمام cursorهای فرزند (همه planها، همه کاربران، همه moduleها) را که متن مشترکی دارند تجمیع می‌کند. این view به‌ازای هر cursor فرزند نیست — `V$SQL` نمای مخصوص هر فرزند است و استفاده نمی‌شود.
- `WHERE executions > 0` دستورهایی را که parse/explain شده‌اند اما هرگز اجرا نشده‌اند کنار می‌گذارد؛ در غیر این صورت ممکن بود بر اساس بعضی شمارنده‌ها رتبه بالایی بگیرند، بی‌آن‌که کاری انجام داده باشند.
- `ORDER BY elapsed_time DESC` بر اساس زمان elapsed **تجمعی** از بارگذاری نخست دستور رتبه‌بندی می‌کند. این رتبه‌بندی کلاسیک «SQL برتر بر اساس زمان کل» است: دستورهایی را پیدا می‌کند که در بازه آماری بیشترین زمان پایگاه‌داده را مصرف کرده‌اند، نه دستورهایی را که در حال حاضر در حال اجرا هستند.
- هر سه شمارنده زمان/حجم در مدت باقی‌ماندن آن ورودی، برای یک `SQL_ID` مشخص تجمعی و یکنواخت‌اند:
  - `ELAPSED_TIME` — میکروثانیه،
  - `CPU_TIME` — میکروثانیه،
  - `BUFFER_GETS` — خواندن بلوک‌های buffer cache،
  - `EXECUTIONS` — شمار تجمعی اجراها.
- `PLAN_HASH_VALUE` مقدار hash عددی plan است (اگر دستور plan نداشته باشد، مثلاً بعضی DDLها/ورودی‌های نامعتبرشده، برابر 0 است).
- `FETCH FIRST :row_limit` انتقال را محدود می‌کند؛ رتبه‌بندی درون Oracle محاسبه می‌شود، پس حتی حد کوچک هم N مورد واقعاً برترِ بازه آماری فعلی را برمی‌گرداند.
- این دستور `bounded=True` است و bind آن با کران واکشی کلاینت برابر است؛ بنابراین بریدن بر اساس رتبه‌بندی مورد انتظار است و به‌عنوان سرریز قابل تشخیص نیست.

**D. منابع داده Oracle**

| View | نوع | ماهیت | یادداشت‌ها |
|---|---|---|---|
| `V$SQLSTATS` | نمای کارایی پویا | تجمعی به‌ازای `SQL_ID` در shared pool / library cache | آمار را طولانی‌تر از `V$SQL` نگه می‌دارد (در مستندات به‌عنوان ابرمجموعه‌ای با نگه‌داری طولانی‌تر آمده)، اما ورودی‌ها زیر فشار shared pool همچنان aged out می‌شوند و با راه‌اندازی مجدد نمونه از دست می‌روند. زمان‌ها برحسب میکروثانیه‌اند. |

**E. داده‌های گردآوری‌شده**

| کلید سنجه | بُعد | واحد خام | واحد ذخیره‌شده | معنا |
|---|---|---|---|---|
| `top_sql.elapsed_time_us` | SQL_ID | microseconds | microseconds_per_second | زمان دیواری در دستور، بر ثانیه. |
| `top_sql.cpu_time_us` | SQL_ID | microseconds | microseconds_per_second | زمان CPU در دستور، بر ثانیه. |
| `top_sql.buffer_gets` | SQL_ID | count | count_per_second | تعداد buffer get بر ثانیه. |
| `top_sql.executions` | SQL_ID | count | count_per_second | اجرا بر ثانیه. |

ردیف‌های جزئیات علاوه بر این `plan_hash_value` و (فقط با METRIC-012) متن محدودشده SQL را ذخیره می‌کنند. elapsed و CPU برحسب **میکروثانیه** هستند، نه میلی‌ثانیه یا صدم ثانیه — اشتباه در واحد، هر گزارشی را سه مرتبه بزرگی خطا می‌اندازد.

**F. نحوه استفاده OraPulse از داده‌ها**

- **دستورهای پرهزینه.** زمان تجمعی elapsed بهترین شاخص منفرد برای تشخیص دستورهای اثرگذار بر زمان کل پایگاه‌داده است.
- **میانگین تأخیر به‌ازای هر اجرا** = `elapsed_time / executions` (میکروثانیه). این عدد برای مقایسه انتشارهای یک دستور مناسب است و وقتی شمار اجرا زیاد باشد معنادار است.
- **سهم CPU از elapsed** = `cpu_time / elapsed_time`. مقدار نزدیک 1 یعنی دستور CPU-bound است؛ مقداری بسیار کمتر یعنی زمان را در انتظار می‌گذراند (در این صورت I/O باید در METRIC-007 دیده شود).
- **خواندن منطقی به‌ازای هر اجرا** = `buffer_gets / executions` — شاخصی از کارایی؛ جهش معمولاً به تغییر plan یا توزیع داده اشاره می‌کند.
- **تشخیص پس‌رفت plan** = تغییر `plan_hash_value` برای همان `sql_id` میان دو نمونه متوالی. جدول جزئیات دقیقاً برای این مورد hash را نگه می‌دارد.
- deltaهای بر ثانیه (پس از مشتق‌سازی) سهم **فعلی** آن دستور از فعالیت را نشان می‌دهند؛ همین سنجه باید محرک بررسی «هم‌اکنون چه چیزی کند است» باشد؛ رتبه‌بندی تجمعی به این پرسش پاسخ نمی‌دهد.

**G. تحلیل تاریخی**

- مشتق‌سازی نرخ از مسیر شمارنده پیروی می‌کند، با یک حالت شکست اضافه: اگر `SQL_ID` میان اجراها ناپدید شود (aged out یا cursor آن حذف شود و دیگر اجرا نشود)، سری صرفاً متوقف می‌شود؛ اگر بعداً بازگردد، نمونه تازه مقدار تجمعی جدیدی است و به‌شکل delta مثبت بزرگ یا، اگر مقدار جدید کمتر باشد، `counter_reset` ظاهر می‌شود. هر دو تفسیر درباره رفتار shared pool درست‌اند، اما هیچ‌یک تغییر واقعی workload نیست.
- تاریخچه تأخیر به‌ازای اجرا: `elapsed_us / executions` را در هر نمونه دوباره محاسبه کنید، نه با تفاضل؛ تا وقتی `executions > 0` باشد نسبت حتی هنگام reset شمارنده پایدار است.
- مقایسه فهرست top-N بین دو بازه، دستورهایی را مشخص می‌کند که وارد رتبه‌بندی یا از آن خارج شده‌اند؛ این تفاضل مجموعه از رسم همه N سری، که با تغییر رتبه‌بندی هویتشان عوض می‌شود، آموزنده‌تر است.
- چون رتبه‌بندی تجمعی است، دستوری که ماه پیش بسیار پرهزینه بوده اما از آن زمان بیکار مانده، در فهرست برتر می‌ماند. تحلیل را به بازه‌ای محدود کنید که شمارنده‌هایش تغییر کرده‌اند.

**H. محدودیت‌ها و ملاحظات**

- **رتبه‌بندی تجمعی ≠ بار فعلی.** مهم‌ترین ملاحظه تفسیری این سند است. فهرست «SQL برتر» مرتب‌شده بر اساس elapsed تجمعی، تحت سلطه دستورهای قدیمی‌ای خواهد بود که دیگر مشکل‌ساز نیستند. فقط نرخ‌های مشتق‌شده بر ثانیه وضعیت فعلی را توصیف می‌کنند.
- **Aging و پاک‌کردن.** ورودی‌های `V$SQLSTATS` ممکن است aged out شوند؛ `ALTER SYSTEM FLUSH SHARED_POOL` آن‌ها را reset می‌کند. OraPulse پایان سری یا reset شمارنده را می‌بیند، نه علت زیربنایی را.
- **متن به‌طور پیش‌فرض جمع‌آوری نمی‌شود.** بدون متن، SQL IDها مبهم‌اند؛ METRIC-012 اختیاری است. bindها هرگز جمع‌آوری نمی‌شوند.
- **جزئیات هر فرزند وجود ندارد.** اجراهای موازی یا چند-plan در یک ردیف `SQL_ID` ادغام می‌شوند؛ `PLAN_HASH_VALUE` یکی از احتمالاً چند plan است.
- **توزیع زمان elapsed وجود ندارد.** میانگین تأخیر الگوی دوقله‌ای را پنهان می‌کند (معمولاً سریع، اما گاهی چند دقیقه)؛ histogramهای `*_TIME` در `V$SQL` و ASH جمع‌آوری نمی‌شوند.
- فقط دستورهای دارای `executions > 0` در نظر گرفته می‌شوند و فقط `collector_sql_max_rows` تای برتر (پیش‌فرض 50) انتقال می‌یابند — دستورهای بیرون از top-N اصلاً ردیابی نمی‌شوند؛ بنابراین دستوری که از خط پایه پایین کند می‌شود، ممکن است فقط پس از رشد مجموع تجمعی وارد فهرست شود.
- محلی به نمونه است (`V$SQLSTATS` نمای `GV$` نیست)؛ رتبه‌بندی در سطح RAC یا PDB وجود ندارد.
- دسترسی لازم: `SELECT` روی `V_$SQLSTATS`.

---

### METRIC-012 — SQL برتر همراه متن SQL محدودشده (اختیاری)

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/metrics.py`، `TOP_SQL_TEXT_QUERY` |
| اجراکننده | `OracleMetricCollector.collect`؛ وقتی `include_sql_text` درست باشد، tuple پرس‌وجوی گروه top-SQL با **همین** دستور جایگزین می‌شود، پس METRIC-011 هم‌زمان اجرا نمی‌شود |
| Binding | `:row_limit` — `collector_sql_max_rows`، پیش‌فرض 50 |
| تناوب | گروه top-SQL، پیش‌فرض 60 s؛ فقط وقتی `ORAPULSE_COLLECTOR_SQL_TEXT_ENABLED=true` باشد (پیش‌فرض `false`) |
| حد ذخیره‌سازی | متن به `ORAPULSE_COLLECTOR_SQL_TEXT_MAX_CHARS` بریده می‌شود، پیش‌فرض 1000 (50–1000) |

**B. SQL اصلی**

```sql
SELECT sql_id, plan_hash_value, elapsed_time, cpu_time, buffer_gets, executions,
       SUBSTR(sql_text, 1, 1000) AS sql_text
  FROM v$sqlstats
 WHERE executions > 0
 ORDER BY elapsed_time DESC
 FETCH FIRST :row_limit ROWS ONLY
```

**C. توضیح فنی**

- مانند METRIC-011 است، به‌علاوه یک ستون برگزیده. `SUBSTR(sql_text, 1, 1000)` متن را در **هدف** محدود می‌کند؛ پس کلاینت هرگز بیش از 1,000 نویسه در هر ردیف منتقل نمی‌کند، حتی اگر ستون طولانی‌تر باشد.
- طبق مستندات Oracle 19c، `V$SQLSTATS.SQL_TEXT` از نوع `VARCHAR2(1000)` است — متن کامل در `SQL_FULLTEXT` قرار دارد که `CLOB` است و انتخاب نشده. توضیح کد منبع در `metrics.py` می‌گوید `SUBSTR`، «CLOB» را کوتاه می‌کند؛ این عبارت درباره این ستون دقیق نیست، اما بی‌ضرر است: محدودیت در هر صورت درست است و مقدار حداکثر 1,000 نویسه دارد.
- نرمال‌ساز (برای چهار شمارنده استفاده می‌شود) `sql_text` را نادیده می‌گیرد؛ collector ردیف جزئیات را ذخیره می‌کند و `worker/service.py` پیش از ماندگاری، آن را دوباره به `collector_sql_text_max_chars` می‌بُرد. حدگذاری دوباره دفاعی است: 1,000 از هدف، و ≤ 1,000 (و ≥ 50) از پیکربندی.
- باقی موارد — معنای تجمعی، binding و رتبه‌بندی — دقیقاً مانند METRIC-011 هستند.

**D. منابع داده Oracle**

مانند METRIC-011: `V$SQLSTATS`، به‌ازای هر `SQL_ID`، تجمعی، برحسب میکروثانیه.

**E. داده‌های گردآوری‌شده**

چهار شمارنده و `plan_hash_value` مانند METRIC-011، به‌علاوه `op_top_sql_samples.sql_text` (`VARCHAR2`/`TEXT`، nullable) که `min(1000, collector_sql_text_max_chars)` نویسه نخست متن دستور را در خود دارد.

**F. نحوه استفاده OraPulse از داده‌ها**

- اپراتور می‌تواند دستور پشت `SQL_ID` را بدون اتصال به هدف بخواند — قابلیتی که جدول top-SQL را از یک رتبه‌بندی به چیزی کاربردی تبدیل می‌کند.
- متن با escaping متنی React نمایش داده می‌شود؛ هرگز به‌صورت HTML render یا تفسیر نمی‌شود.
- متن برای هیچ محاسبه تحلیلی استفاده نمی‌شود؛ مدرک است، نه داده.

**G. تحلیل تاریخی**

متن به‌طور ضمنی بر اساس `SQL_ID` نسخه‌بندی می‌شود: یک `SQL_ID` همیشه همان متن نرمال‌شده را hash می‌کند، پس تغییر *معنا* با همان ID ممکن نیست؛ تغییر literalها (مگر آن‌که cursor sharing آن‌ها را نرمال کند) `SQL_ID` متفاوتی می‌سازد. مقایسه متن ذخیره‌شده بین نمونه‌ها فقط برای تأیید ثبت‌شدن متن مفید است.

**H. محدودیت‌ها و ملاحظات**

- **به‌طور پیش‌فرض غیرفعال است،** چون متن SQL می‌تواند literalهای حساس داشته باشد (شماره حساب، نام، literalهای پرس‌وجوی موردی). فعال‌سازی تصمیمی صریح با پیامدهای مدیریت داده است: متن در schema مرکزی ذخیره و تا دوره نگه‌داری سنجه حفظ می‌شود.
- فقط 1,000 نویسه نخست؛ دستورهای بلند ممکن است میان token بریده شوند.
- `SQL_TEXT` همان 1,000 نویسه *نخست* دستور ذخیره‌شده است و در دستورهای بلند ممکن است بند اطلاع‌رسان‌تر را دربرنگیرد.
- bindها هرگز جمع‌آوری نمی‌شوند؛ بنابراین مقدارهای ردیفی‌ای که باعث plan بد شده‌اند قابل مشاهده نیستند.
- ملاحظات aging/پاک‌کردن مانند METRIC-011 هستند.
- چون فعال‌کردن این گزینه، پرس‌وجوی گروه را جایگزین می‌کند، راهی برای جمع‌آوری هم‌زمان همان شمارنده‌ها با متن و بدون متن وجود ندارد؛ شمارنده‌ها در هر دو حالت یکسان‌اند.
- دسترسی لازم: مانند METRIC-011 (`V_$SQLSTATS`).

---

### AUX-001 — اعمال تراکنش فقط‌خواندنی

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/connections.py`، `set_read_only_transaction` (رویداد `begin` در SQLAlchemy) |
| اجراکننده | هر اتصال هدف، در آغاز هر تراکنش |
| Binding | ندارد |

**B. SQL اصلی**

```sql
SET TRANSACTION READ ONLY
```

**C. توضیح فنی**

- این دستور روی cursor خام python-oracledb متصل به اتصال SQLAlchemy اجرا می‌شود، چون `SET TRANSACTION` از نوع پرس‌وجوی قابل بیان با SQLAlchemy نیست و باید نخستین دستور تراکنش باشد.
- تراکنش‌های فقط‌خواندنی در Oracle سازگاری خواندن در سطح دستور و تراکنش را تضمین و اجرای DML/DDL/DCL در تراکنش را ممنوع می‌کنند؛ تلاش برای نوشتن با `ORA-01456` شکست می‌خورد. این همتای اعمال‌شده توسط پایگاه‌داده برای قاعده سطح برنامه است که OraPulse هرگز روی هدف نمی‌نویسد.
- این تراکنش نیز مانند هر پرس‌وجوی معمولی برای سازگاری خواندن از undo استفاده می‌کند و هنگام commit/rollback و بسته‌شدن اتصال آزاد می‌شود (`NullPool`).
- `ALTER SESSION` پس از آن همچنان مجاز است (Oracle اجازه می‌دهد)، اما OraPulse چنین دستوری صادر نمی‌کند.

**D. منابع داده Oracle**

هیچ‌کدام؛ دستور کنترل تراکنش است.

**E. داده‌های گردآوری‌شده**

هیچ‌کدام. دستور ردیفی برنمی‌گرداند و نمونه‌ای تولید نمی‌کند؛ تنها نتیجه قابل مشاهده این است که آیا تراکنش اصلاً آغاز می‌شود یا نه.

**F. کاربرد**

این داده نیست، بلکه تضمینی معماری است: هر دستور سنجه‌ای که در بالا آمده درون تراکنش فقط‌خواندنی اجرا می‌شود؛ بنابراین نقصی که تلاش به نوشتن در هدف کند، در پایگاه‌داده شکست می‌خورد و متکی به بازبینی کد نمی‌ماند.

**G. تاریخچه**

وجود ندارد؛ سری‌ای شکل نمی‌گیرد. اثر آن فقط غیرمستقیم دیده می‌شود: شکست در برقراری تراکنش فقط‌خواندنی برای هر بخش همان اجرا خطا ایجاد می‌کند.

**H. محدودیت‌ها**

- تراکنش‌های فقط‌خواندنی جلوی عوارض جانبی ناشی از تابع‌های PL/SQL فراخوانی‌شده از یک پرس‌وجو را نمی‌گیرند؛ SQLهای OraPulse هیچ تابع تعریف‌شده توسط کاربر، PL/SQL یا sequenceای فراخوانی نمی‌کنند.
- این ویژگی به هر تراکنش محدود است، پس باید در هر `BEGIN` اجرا شود؛ listener رویداد این کار را تضمین می‌کند و با هر تراکنش تازه روی همان اتصال دوباره صادر می‌شود.
- privilege اضافه لازم ندارد.

---

### AUX-002 — آزمون اتصال هنگام درخواست

**A. شناسه و بافت اجرا**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/connections.py`، `TargetConnectionManager.test_connection` |
| اجراکننده | `POST /api/v1/targets/{target_id}/test` (Admin) از طریق `api/targets.py` |
| Binding | ندارد؛ یک ردیف |

**B. SQL اصلی**

```sql
SELECT SYS_CONTEXT('USERENV', 'DB_NAME'),
       SYS_CONTEXT('USERENV', 'SERVICE_NAME'),
       SYS_CONTEXT('USERENV', 'INSTANCE_NAME')
  FROM dual
```

**C. توضیح فنی**

- `SYS_CONTEXT('USERENV', …)` فضای نام داخلی `USERENV` را می‌خواند؛ privilege شیء یا دسترسی `V$` لازم ندارد. نام پایگاه‌داده، سرویسی که نشست از طریق آن وصل شده و نام نمونه فعلی را گزارش می‌کند.
- این آزمون چهار مورد را یک‌جا اثبات می‌کند: مسیر شبکه و listener در دسترس‌اند، سرویس resolve می‌شود، اعتبارنامه‌ها احراز هویت می‌شوند و حساب می‌تواند یک پرس‌وجوی ساده اجرا کند.
- `FROM dual` منبع متداول تک‌ردیفی است؛ `USERENV` به‌ازای هر نشست ارزیابی می‌شود.
- نتیجه **ذخیره نمی‌شود**؛ به‌صورت latency و سه رشته هویت محدودشده یا یک دسته خطای ایمن به فراخواننده بازگردانده می‌شود.

**D. منابع داده Oracle**

application contextِ `USERENV` که هنگام logon پر می‌شود؛ `DUAL` جدولی با یک ردیف و یک ستون است.

**E. داده‌های گردآوری‌شده**

`success`، `latency_ms`، `database_name`، `service_name`، `instance_name` (هرکدام قابل چاپ و ≤ 128 نویسه)، `error_category`. ذخیره نمی‌شود.

**F. کاربرد**

به مدیر اجازه می‌دهد اعتبارنامه و وضوح DNS/سرویس را پیش از ایجاد یا به‌روزرسانی هدف، بدون انتظار برای چرخه جمع‌آوری و بی‌آن‌که جزئیات تشخیصی Oracle افشا شوند، اعتبارسنجی کند. grant مفقود `V$` باعث شکست این آزمون نمی‌شود؛ بنابراین موفقیت آزمون، کارکرد جمع‌آوری را ثابت نمی‌کند.

**G. تاریخچه**

وجود ندارد؛ آزمون، probeای در یک لحظه مشخص است و چیزی را بازنویسی نمی‌کند.

**H. محدودیت‌ها**

- privilegeهای `V$`/`DBA_` یا پشتیبانی `FETCH FIRST` را نمی‌آزماید؛ جمع‌آوری همچنان می‌تواند شکست بخورد.
- `SERVICE_NAME` ممکن است پسوند PDB را داشته باشد (`pdb.example.com`) و نام پایگاه‌داده نیست؛ این دو فیلد به دو پرسش متفاوت پاسخ می‌دهند.
- طبقه‌بند خطای اینجا محلی است (`_error_category`) و رشته‌های دسته‌بندی‌ای استفاده می‌کند که در `CollectionErrorCategory` وجود ندارند (`service_resolution`، `service_unavailable`، `listener_unavailable`)؛ مصرف‌کنندگان API نباید فرض کنند این دو واژگان یکسان‌اند.

---

### AUX-003 — بررسی قابلیت (در کد وجود دارد، اجرا نمی‌شود)

**A. شناسه**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `oracle/capabilities.py` — `probe_capabilities`، `update_capability_rows`، `health_query` |
| اجراکننده | **هیچ‌چیز.** جست‌وجوی کل مخزن محل فراخوانی‌ای پیدا نمی‌کند، حتی در آزمون‌ها |

**B. SQL اصلی**

هر دستور ثابت با `{"row_limit": 1}` دوباره اجرا می‌شود (یعنی `FETCH FIRST 1 ROWS ONLY`)، به‌علاوه:

```sql
SELECT 1 FROM dual
```

**C. توضیح فنی**

- هدف طراحی آن است که هر دستور ثابت یک بار برای هر هدف آزمایش و وضعیت قابلیت هر بخش ذخیره شود تا پیش از نخستین جمع‌آوری بتوان «پایگاه‌داده بیکار است» را از «مجوز این view داده نشده است» جدا کرد.
- در حال حاضر، وضعیت قابلیت به‌عنوان اثر جانبی جمع‌آوری معمولی ثبت می‌شود (`op_target_capabilities` که `persist_collection` آن را می‌نویسد) و همین نیاز را بدون دستورهای اضافه پوشش می‌دهد.
- `health_query` بررسی اتصال ساده‌ای است و آن هم استفاده نمی‌شود.

**D. منابع داده Oracle**

همان viewهایی که دستورهای دوباره‌اجراشده می‌خوانند (بخش 7.4)، به‌علاوه `DUAL` برای `health_query`. اجرای دوباره دستور، view آن را می‌خواند، پس probe بدون نیاز به privilege نیست: دقیقاً در همان جاهایی که جمع‌آوری شکست می‌خورد، آن هم شکست می‌خورد.

**E. داده‌های گردآوری‌شده**

مقدار سنجه‌ای تولید نمی‌شود. خروجی مورد نظر وضعیت قابلیت به‌ازای هر بخش ثابت است؛ امروز آن وضعیت را جمع‌آوری عادی تولید می‌کند و در `op_target_capabilities` ذخیره می‌کند.

**F. کاربرد**

هدف آن جداسازی «پایگاه‌داده بیکار است» از «مجوز این view داده نشده است» پیش از نخستین جمع‌آوری است. پیاده‌سازی فعلی همان پوشش را به‌عنوان اثر جانبی جمع‌آوری فراهم می‌کند.

**G. تاریخچه**

وجود ندارد؛ ماژول فراخوانی نمی‌شود، پس نتیجه تاریخی probeای وجود ندارد.

**H. محدودیت‌ها**

- کد مرده و بدون محل فراخوانی، حتی در آزمون‌ها. خواننده نباید فرض کند پیش از جمع‌آوری probe اجرا می‌شود.
- در صورت فعال‌شدن، تا 13 دستور اضافه برای هر هدف اجرا می‌کرد و هر view بخش 3 را یک بار لمس می‌کرد، از جمله viewهای بالقوه پرهزینه، بی‌آن‌که داده‌ای تولید کند.
- `health_query` یک بررسی اتصال است که همان چیزی را تکرار می‌کند که گروه identity از قبل اثبات می‌کند.

---

### AUX-004 — بررسی آمادگی API (فقط schema مرکزی)

**A. شناسه**

| ویژگی | مقدار |
|---|---|
| فایل / نماد | `backend/src/orapulse/api/health.py` |
| اجراکننده | `GET /health/ready` |
| هدف؟ | **خیر** — این دستور در برابر schema مرکزی OraPulse اجرا می‌شود |

**B. SQL اصلی**

```sql
SELECT 1 FROM dual
```

**C. توضیح فنی**

بررسی زنده‌بودن pool اتصال Oracle مرکزی است. به هدف‌های تحت نظارت ارتباطی ندارد و فقط برای جلوگیری از اشتباه‌گرفتن آن با پرس‌وجوی هدف هنگام ممیزی اجراهای SQL فهرست شده است. شکست آن API را not-ready می‌کند؛ درباره هیچ هدفی چیزی نمی‌گوید.

**D. منابع داده Oracle**

`DUAL` در schema مرکزی OraPulse. هیچ view هدفی درگیر نیست.

**E. داده‌های گردآوری‌شده**

هیچ‌کدام؛ پاسخ، وضعیت سلامت است نه سنجه.

**F. کاربرد**

دروازه‌گذاری آمادگی: نمونه APIای که نمی‌تواند به schema خودش برسد، قادر به ارائه سنجه‌های ذخیره‌شده نیست؛ پس not-ready گزارش می‌دهد و نباید ترافیک دریافت کند.

**G. تاریخچه**

هیچ‌کدام.

**H. محدودیت‌ها**

- فقط دسترس‌پذیری schema مرکزی را اثبات می‌کند. درباره فرایند collector (که نقطه ورود جداگانه‌ای است) یا هیچ هدف تحت نظارتی چیزی نمی‌گوید.

---

## 5. روابط میان سنجه‌ها

یک سری به‌تنهایی به‌ندرت برای تشخیص کافی است. ارزش کاتالوگ OraPulse در این است که گروه‌های آن جنبه‌های متعامد یک نمونه را تقریباً در یک زمان مشاهده می‌کنند. این بخش ترکیب‌هایی را شرح می‌دهد که واقعاً مفیدند، هر ترکیب *چه چیزی را محتمل می‌سازد* و چگونه باید نمایش داده شود. **هم‌بستگی به‌معنای علیت نیست:** هر ترکیب زیر شاخصی است که دامنه جست‌وجو را محدود می‌کند، نه اثبات علت ریشه‌ای. تناوب‌های متفاوت (15 s تا 300 s) نیز یعنی سری‌ها هم‌زمان نمونه‌برداری نمی‌شوند؛ آن‌ها را بر اساس نزدیک‌ترین timestamp هم‌تراز کنید و پیش از نتیجه‌گیری میان گروه‌ها، آستانه تازگی `2 × interval + ceil(jitter) + 5 s` را رعایت کنید.

### 5.1 کدام منبع واقعاً کمیاب است؟

**CPU میزبان (`host.cpu_percent`) + نرخ workload (`workload.logical_reads`) + کلاس‌های انتظار (سهم `waits.time_waited`).**

| الگو | برداشت محتمل | آنچه نتیجه نمی‌شود |
|---|---|---|
| CPU زیاد، زمان انتظار کم، خواندن زیاد | نمونه CPU-bound است یا میزبان با کارهای دیگری مشترک است؛ پایگاه‌داده منتظر نمی‌ماند. | ناکارآمد بودن SQL — خواندن زیاد ممکن است کار ضروری باشد. |
| CPU زیاد، غلبه **User I/O** | خواندن‌ها دیسک را تحت فشار گذاشته و هم‌زمان CPU نیز صرف پردازش می‌شود. | این‌که کدام مورد گلوگاه واقعی است. |
| CPU متوسط، غلبه **User I/O**، خواندن فیزیکی زیاد | محدودیت I/O: مجموعه کاری بزرگ‌تر از buffer cache است یا اسکن‌ها آن را دور می‌زنند. | کند بودن ذخیره‌سازی — ممکن است فقط خواندن‌های بیشتری انجام شود. |
| CPU کم، انتظار کم، خواندن کم | نمونه بیکار است، یا مشکل سمت کلاینت/شبکه و بیرون از پایگاه‌داده وجود دارد. | سالم بودن پایگاه‌داده — ممکن است از برنامه قابل دسترسی نباشد. |

نحوه نمایش: یک نمودار با درصد CPU در محور چپ، نرخ خواندن در محور راست و ناحیه پشته‌ای سهم کلاس‌های انتظار در پایین، با محور زمان مشترک. این سریع‌ترین نمای عیب‌یابی است که OraPulse از داده‌های موجود می‌تواند بسازد.

### 5.2 آیا buffer cache کارآمد است؟

**`workload.logical_reads` + `workload.physical_reads`** و برای انتساب، **`top_sql.buffer_gets` / `top_sql.executions`**.

- نسبت شبه-hit: `1 − physical_rate / logical_rate`. مخرج را کنترل کنید: در فعالیت کم، این نسبت به‌شدت نوسان می‌کند و بی‌معناست.
- کاهش نسبت همراه با افزایش نرخ خواندن منطقی به مجموعه کاری‌ای اشاره می‌کند که از cache بزرگ‌تر شده یا به اسکن direct-path؛ کاهش نسبت همراه با نرخ خواندن *ثابت* به کوچک‌شدن cache اشاره می‌کند.
- `buffer_gets / executions` برای هر SQL ID (از METRIC-011) «خواندن زیاد به دلیل دفعات اجرای زیاد» را از «خواندن زیاد در هر اجرا» جدا می‌کند — حالت دوم را می‌توان با تغییر index یا plan اصلاح کرد.
- نسبت را نمی‌توان با تفکیک `db block gets`/`consistent gets` در `V$SYSSTAT` اعتبارسنجی کرد، چون آن آمار جمع‌آوری نمی‌شود؛ `session logical reads` مجموع هر دو است.

### 5.3 چه میزان هم‌روندی منتظر است و منتظر چه چیزی؟

**نرخ `waits.time_waited` به‌ازای کلاس + `sessions.active` + نرخ معیار `top_sql.elapsed_time_us`.**

- نرخ‌های کلاس انتظار را برحسب **ثانیه بر ثانیه** جمع کنید (centiseconds/s ÷ 100). مجموع، میانگین تعداد نشست‌های منتظر رویدادهای غیربیکار است. آن را با `sessions.active` مقایسه کنید: سهم زیاد یعنی بیشتر نشست‌های فعال به‌جای کارکردن گیر کرده‌اند.
- کلاس غالب، نوع مانع را مشخص می‌کند (METRIC-007 را ببینید). آن را به‌صورت ناحیه پشته‌ای سهم کلاس‌های انتظار با خط نشست‌های فعال روی آن نمایش دهید.
- توجه کنید `sessions.active` نشست‌هایی را می‌شمارد که در حال اجرای یک فراخوانی‌اند، از جمله موارد منتظر؛ این معیار مصرف CPU نیست.

### 5.4 آیا نمونه به سقف اتصال نزدیک است؟

**`sessions.total` (نشست‌های کاربر) + `sessions.utilization`/`sessions.limit` برای بُعدهای `sessions` و `processes`.**

- `sessions.total` جمعیت قابل مشاهده برای برنامه را توصیف می‌کند؛ `sessions.utilization` نشست‌های پس‌زمینه و اتصال‌های بازگشتی را هم شامل می‌شود.
- اختلاف `sessions.total` با `sessions.utilization(sessions)` تقریباً شمار نشست‌های پس‌زمینه به‌علاوه نشست خود OraPulse است؛ افزایش فاصله، انباشته‌شدن فرایندهای پس‌زمینه یا نشست‌های بازگشتی را محتمل می‌کند. این تفاضل **شمار دقیق** نیست.
- اگر میزان استفاده از `processes` به حد `processes` نزدیک شود، درحالی‌که `sessions` هنوز ظرفیت دارد، اتصال‌های تازه ابتدا با `ORA-00020` شکست می‌خورند. درصد استفاده هر دو را کنار هم نمایش دهید؛ مقدار بالاتر محدودیت مقیدکننده است.
- اگر `sessions.limit` غایب است (`UNLIMITED`)، فقط میزان استفاده را نمایش دهید و درصدی ندهید — هرگز نسبت به صفر درصد محاسبه نکنید.

### 5.5 زمان کل پایگاه‌داده کجا صرف می‌شود؟

**نرخ `top_sql.elapsed_time_us` + نرخ کل انتظار غیربیکار + `host.cpu_percent`.**

- زمان elapsed در top SQL از قبل زمان انتظار را دربرمی‌گیرد؛ بنابراین نرخ top-SQL، سهم زمان پایگاه‌داده منتسب به آن دستورها را تقریب می‌زند — با سقف top-N و حذف دستورهای دارای `executions = 0`.
- `cpu_time / elapsed_time` را به‌ازای هر SQL ID محاسبه کنید تا زمان خود دستور را به CPU و غیـر-CPU تفکیک کنید. با ترکیب کلاس‌ها مقایسه کنید: زمان غیـر-CPU زیاد یک دستور باید با کلاس انتظار غالب هم‌خوانی داشته باشد.
- باقی‌مانده (نرخ کل انتظار منهای انتظار منتسب به top-N جمع‌آوری‌شده) قابل محاسبه نیست؛ OraPulse انتساب انتظار به‌ازای نشست یا SQL ندارد. این مقایسه را بررسی سازگاری بدانید، نه تطبیق کامل.

### 5.6 آیا فشار فضای موقت واقعی است؟

**استفاده temp (`storage.temp_used_bytes`) + ظرفیت tablespace (همان بُعد) + کلاس انتظار User I/O + PGA در حال استفاده.**

- افزایش استفاده temp همراه با جهش User I/O با سرریز sort/hash join به دیسک سازگار است.
- استفاده temp نزدیک ظرفیت tablespace یک خطر واقعی ظرفیت است؛ درصد باید با join دو سری ذخیره‌سازی بر اساس نام tablespace محاسبه شود، چون هیچ سنجه واحدی آن را بیان نمی‌کند.
- PGA در حال استفاده و استفاده temp مرتبط‌اند، اما قابل جایگزینی با هم نیستند: hash join بزرگ حتی با PGA فراوان می‌تواند سرریز کند و `pga_aggregate_target` کوچک (که جمع‌آوری نمی‌شود) احتمال آن را افزایش می‌دهد.
- دو سری ذخیره‌سازی با بُعد یکسان **قابل جمع نیستند** (بخش H از METRIC-009 و METRIC-010 را ببینید).

### 5.7 سلامت مسیر نوشتن

**نرخ redo (`workload.redo_bytes`) + کلاس انتظار Commit + نرخ commit (`workload.user_commits`).**

- افزایش نرخ redo همراه با انتظار بیشتر Commit به تأخیر log-writer یا نوشتن ذخیره‌سازی به‌عنوان محدودکننده گذردهی commit اشاره می‌کند.
- افزایش نرخ commit همراه با انتظار ثابت Commit نشان‌دهنده مسیر نوشتن سالم است.
- `redo_bytes / commits` ≈ میانگین redo به‌ازای هر تراکنش — شاخصی مفید از دامنه نوشتن هر تراکنش؛ نسبت دو نرخ است و کیفیت هر دو را به ارث می‌برد.
- نرخ `user_rollbacks` در قیاس با commitها برنامه‌ای را نشان می‌دهد که کار را لغو می‌کند؛ rollbackهای پایدار و زیاد، undo و redo را نیز بدون تولید نتیجه پایدار افزایش می‌دهند.

### 5.8 قفل‌گذاری و مسدودسازی

**Snapshot مسدودسازی (`blocking_session`، `sid`) + کلاس‌های انتظار Concurrency/Application + شمار نشست‌های فعال.**

- وجود مسدودکننده در snapshot تشخیصی همراه با سهم بالای Concurrency با contention در enqueue سازگار است؛ انتظارهای Application (`enq: TX - row lock contention`) تشخیص را از «contention داخلی» به «طراحی تراکنش برنامه» سوق می‌دهند.
- snapshot یک زنجیره را نشان می‌دهد، نه روند را: دو snapshot با فاصله 15 s ممکن است نشست‌های کاملاً متفاوتی داشته باشند. مسدودکننده‌ای که در چند snapshot متوالی ادامه یابد نشانه قوی‌تری است.
- `sql_id` مسدودکننده را با `top_sql` تطبیق دهید تا دستور قفل‌گیرنده را پیدا کنید — فقط اگر SQL ID در فهرست top-N باشد ممکن است.

### 5.9 حافظه و شکل workload

**`memory.sga_bytes` + `memory.pga_allocated_bytes` + `workload.logical_reads` + `memory.pga_inuse_bytes`.**

- تغییر پله‌ای SGA با workload ثابت معمولاً پس از تغییر پارامتر یا راه‌اندازی مجدد رخ می‌دهد؛ با `startup_time` هم‌تراز کنید.
- افزایش PGA تخصیص‌یافته در حالی که مقدار درحال‌استفاده ثابت می‌ماند، تخصیص بدون تقاضا (پس‌ماند اندازه کاری) را محتمل می‌کند؛ افزایش PGA درحال‌استفاده همراه با استفاده temp به فشار سرریز اشاره دارد.
- بدون هدف‌های حافظه، نتیجه‌گیری «آیا این مقدار باید بیشتر باشد؟» ممکن نیست.

### 5.10 ظرفیت و رشد

**`storage.tablespace_used_bytes` در طول زمان + پله‌های `storage.tablespace_capacity_bytes` + `workload.redo_bytes` (حجم نوشتن).**

- رشد پیوسته مقدار used در کنار خط ظرفیت ثابت، رشد داده است: شیب را محاسبه و روزهای تا پرشدن را برآورد کنید.
- افزایش ظرفیت بلافاصله پس از نزدیک‌شدن used به آن، تغییر اندازه در پاسخ به فشار است — تکرار این الگو مشکل مدیریت ظرفیت است.
- redo زیاد همراه با استفاده ثابت tablespace به به‌روزرسانی زیاد ردیف‌های موجود، نه رشد خالص، اشاره دارد.

### 5.11 قواعد نمایشی مشترک برای همه ترکیب‌ها

- برای شمارنده همیشه نرخ و برای gauge مقدار خام را رسم کنید؛ هرگز سری تجمعی را با نرخ روی یک نمودار نیندازید، مگر آن‌که محور هرکدام مشخص باشد.
- نقاط `baseline`، `counter_reset`، `instance_changed` و `invalid_interval` را علامت بزنید؛ از روی آن‌ها خط پیوسته نکشید. API تاریخچه OraPulse دقیقاً به همین دلیل `quality` را با هر نمونه برمی‌گرداند.
- نمونه‌های مفقود شکاف‌اند. شکاف در لبه راست نمودار کهنه‌شدن داده است، نه صفر.
- هنگام مقایسه سری‌ها با تناوب متفاوت، مشخص کنید هر سری متعلق به کدام گروه است؛ هموارسازی سری 15 s در پنجره 300 s همان statistic سری 300 s نیست.
- اگر درصد مشتق‌شده (میزان استفاده، نسبت hit، سهم CPU) نمایش می‌دهید، صورت و مخرج یا شرط محافظ آن را نیز نشان دهید: درصد بدون مخرج مثبت، عدد نیست.

---

## 6. فرصت‌های پایش و تحلیل

در سراسر این بخش از دو دسته استفاده می‌شود: **موجود** (در کد فعلی پیاده‌سازی و در بخش‌های 2 و 4 شرح داده شده است) و **پیشنهادی** (با داده‌های موجود قابل دستیابی است یا به پرس‌وجوهای جدید نیاز دارد؛ پیاده‌سازی نشده است). در هر مورد پیشنهادی، داده مورد نیاز و ذخیره‌شدن یا نشدن آن مشخص شده است.

### 6.1 سلامت بلادرنگ

| قابلیت | وضعیت | داده / پرس‌وجوها | محاسبه | نمایش |
|---|---|---|---|---|
| دسترس‌پذیری و هویت نمونه | موجود | METRIC-001، وضعیت run | آخرین وضعیت اجرا + تازگی | سربرگ هدف، وضعیت نمای کلی |
| تازگی جمع‌آوری به‌ازای هر گروه | موجود | `op_collection_runs`، زمان‌بندی‌ها | stale اگر `now − last_success > 2·interval + ceil(jitter) + 5` | نشانگر وضعیت هر گروه |
| کارت CPU میزبان | موجود | METRIC-006 → `host.cpu_percent` | gauge مشتق‌شده | کارت نمای کلی، خط داشبورد |
| جمعیت نشست | موجود | METRIC-002 | gaugeها | ناحیه پشته‌ای active/inactive/other |
| کارت حجم خواندن workload | موجود | METRIC-005 → `workload.logical_reads` | نرخ مشتق‌شده | کارت نمای کلی، خط داشبورد |
| کارت حافظه | موجود | METRIC-008 | gauge | کارت نمای کلی |
| نمایه DB-time («میزان مشغول‌بودن») | پیشنهادی | METRIC-002 + METRIC-007 | نشست‌های منتظر = Σ نرخ انتظار ÷ 100؛ مقایسه با `sessions.active` | gauge کنار CPU |
| SQL برتر تازه بر اساس هزینه *فعلی* | پیشنهادی | METRIC-011 از قبل جمع‌آوری می‌شود | هنگام خواندن بر اساس نرخ elapsed بر ثانیه رتبه‌بندی شود، نه مقدار تجمعی | جدول «SQL داغ در حال حاضر» |

ردیف آخر صرفاً نحوه نمایش داده‌های موجود است: API هم‌اکنون نرخ بر ثانیه `top_sql.elapsed_time_us` را برمی‌گرداند، پس رتبه‌بندی «فعلی» به پرس‌وجوی جدیدی نیاز ندارد.

### 6.2 تحلیل کارایی

| قابلیت | وضعیت | داده لازم | محاسبه / روش | یادداشت‌ها |
|---|---|---|---|---|
| جهت گلوگاه (CPU در برابر I/O، قفل، commit، شبکه) | موجود (دستی) / پیشنهادی (سیستماتیک) | METRIC-006، METRIC-005، METRIC-007 | سهم نرخ‌های انتظار + CPU% | داده‌ها جمع‌آوری می‌شوند؛ اکنون UI این سه مورد را برای تشخیص رتبه‌بندی‌شده با هم ترکیب نمی‌کند. |
| کارایی cache | پیشنهادی | METRIC-005 | `1 − phys/logical` با کنترل مخرج | وضعیت صریح «اطمینان کم» زیر یک کف نرخ خواندن اضافه شود. |
| SQL پرهزینه با پس‌رفت plan | موجود (داده) / پیشنهادی (تشخیص‌دهنده) | METRIC-011، `plan_hash_value` | مقایسه `plan_hash_value`های متوالی به‌ازای `sql_id` | جدول جزئیات از قبل hash را ذخیره می‌کند؛ هشداری وجود ندارد. |
| روند تأخیر به‌ازای اجرا برای هر SQL | پیشنهادی | METRIC-011 | `elapsed/executions` برای هر نمونه | وقتی `executions > 0` باشد، در برابر reset شمارنده مقاوم است. |
| زنجیره مسدودسازی و مسدودکننده ریشه | موجود | METRIC-003 | جفت‌ها درون یک snapshot | محدود به snapshot؛ روند بین اجراها وجود ندارد. |
| تکرار مسدودسازی | پیشنهادی | تاریخچه METRIC-003 | شمار snapshotها برای هر جفت / SQL مسدودکننده | به SID+`sql_id` نیاز دارد که هر دو جمع‌آوری می‌شوند؛ استفاده مجدد SID شکننده‌اش می‌کند. |

### 6.3 تحلیل تاریخی

| قابلیت | وضعیت | داده لازم | محاسبه | ملاحظات |
|---|---|---|---|---|
| تاریخچه سنجه با کاهش نمونه | موجود | `op_metric_samples` | min/max محلی صفحه، فقط اگر نتیجه در یک صفحه جا شود | بازه 30 روز، 2,000 نقطه برای هر سری. |
| بخش‌بندی راه‌اندازی مجدد | موجود | `instance_fingerprint`، `quality` | جداکردن سری با تغییر اثر انگشت | هنگام راه‌اندازی مجدد `counter_reset` مورد انتظار است. |
| مقایسه هفته‌به‌هفته / ساعت یکسان | پیشنهادی | نرخ‌های ذخیره‌شده | هم‌ترازی پنجره‌ها بر اساس زمان دیواری | به تاریخچه یک هفته کامل نیاز دارد؛ پیش‌فرض نگه‌داری 90 روز کافی است. |
| رشد workload | پیشنهادی | نرخ‌های METRIC-005 | مجموع / قله‌های روزانه | پنجره‌های دارای راه‌اندازی مجدد را کنار بگذارید. |
| تشخیص ناهنجاری / خط پایه | پیشنهادی | هر نرخ شمارنده یا gauge | میانه متحرک + MAD به‌ازای ساعتِ هفته | اکنون مدلی وجود ندارد؛ باید راهنما باشد و هرگز به‌تنهایی هشدار ندهد. |
| خط زمانی رخداد | پیشنهادی | اجراها + نمونه‌ها + هشدارها | ادغام اجراها، وضعیت‌های کیفیت و هشدارها روی یک محور | اجراها از قبل دسته‌های شکست را دارند. |

### 6.4 برنامه‌ریزی ظرفیت

| قابلیت | وضعیت | داده لازم | محاسبه | داده اضافی مورد نیاز |
|---|---|---|---|---|
| رشد tablespace و روزهای تا پرشدن | پیشنهادی | تاریخچه METRIC-009 | شیب خطی + `(capacity − used)/growth` | هیچ‌کدام؛ همراه با ملاحظه اطمینان نمایش داده شود |
| اوج تقاضای نشست | پیشنهادی | METRIC-002 | `max(total)` برای هر بازه | هیچ‌کدام |
| فضای خالی تا حد نشست | موجود (هشدار) / پیشنهادی (روند) | METRIC-004 | درصد استفاده در گذر زمان | هیچ‌کدام |
| ظرفیت خالی CPU میزبان | پیشنهادی | METRIC-006 | درصد اوج در هر بازه، به‌ازای هر هدف | برای اندازه‌گذاری به‌ازای هسته به شمار CPU نیاز است (`V$OSSTAT.NUM_CPUS`، جمع‌آوری نمی‌شود) |
| اندازه‌گذاری temp | پیشنهادی | METRIC-010 + METRIC-009 | اوج temp در برابر ظرفیت tablespace موقت | سنجه ظرفیت temp این محاسبه را دقیق می‌کند |
| اندازه‌گذاری حافظه | **ممکن نیست** | فقط METRIC-008 | مقدارهای مطلق و تغییر پله‌ای | هدف‌های SGA/PGA (`V$PARAMETER`/ردیف هدف `V$PGASTAT`)، حافظه آزاد میزبان |
| ظرفیت redo/log | پیشنهادی | METRIC-005 | بایت redo در روز | اندازه redo log و بسامد تعویض (`V$LOG`، `V$LOG_HISTORY`) |

### 6.5 هشداردهی

| قاعده | وضعیت | منبع | آستانه |
|---|---|---|---|
| هدف در دسترس نیست | موجود | وضعیت اجرا | دوره سکون قابل تنظیم؛ هر اجرای ناموفق گروه identity |
| جمع‌آوری کهنه | موجود | زمان‌بندی‌ها/اجراها | `2·interval + ceil(jitter) + 5 s` |
| استفاده از tablespace | موجود | METRIC-009 | 80 % / 90 % از `capacity_bytes` |
| استفاده از نشست | موجود | METRIC-004 | 80 % / 90 % از `numeric limit` |
| CPU میزبان | موجود | METRIC-006 | 75 % / 90 % |
| نشست مسدودکننده | موجود | METRIC-003 | مسدودسازی ≥ 300 s |
| درصد استفاده temp | پیشنهادی | METRIC-010 + METRIC-009 | ظرفیت هر tablespace موقت لازم است |
| پس‌رفت plan | پیشنهادی | جزئیات METRIC-011 | تغییر `plan_hash_value` همراه با افزایش نرخ elapsed |
| طوفان reset شمارنده | پیشنهادی | تاریخچه اجرا | `counter_reset` تکراری با چرخه عمر ثابت نمونه |
| ازدست‌رفتن قابلیت | پیشنهادی | `op_target_capabilities` | بخشی که قبلاً available بود به `view_unavailable` تبدیل شود (فعلاً فقط در وضعیت دیده می‌شود) |
| تغییر کلاس انتظار | پیشنهادی | METRIC-007 | تغییر کلاس غالب همراه با پسماند |
| PGA تخصیص‌یافته در برابر حد | پیشنهادی | METRIC-008 + پرس‌وجوی جدید | `PGA_AGGREGATE_LIMIT` لازم است |

### 6.6 تشخیص

| قابلیت | وضعیت | داده | یادداشت‌ها |
|---|---|---|---|
| Snapshot نشست/مسدودسازی | موجود | `op_session_samples` | مقید به اجرا؛ فقط Admin؛ آگاه از قابلیت‌ها. |
| Snapshot tablespace + تاریخچه | موجود | `op_tablespace_samples` | مقدار temp بر اساس نام متصل است. |
| جزئیات top-SQL با plan hash و متن اختیاری | موجود | `op_top_sql_samples` | متن فقط با فعال‌سازی صریح. |
| «این SID چه SQLای اجرا می‌کند و آیا SQL پرهزینه شناخته‌شده‌ای است؟» | پیشنهادی (join) | `sql_id` از METRIC-003 + METRIC-011 | join در UI؛ چون هر دو مجموعه به اجرا مقیدند، هم‌ترازی تقریبی است. |
| تفکیک انتظار به‌ازای نشست | **ممکن نیست** | — | به `V$SESSION_WAIT`/`V$SESSION_EVENT` نیاز دارد؛ جمع‌آوری نمی‌شود. |
| انتظارهای سیستمی به‌ازای رویداد | **ممکن نیست** | — | به `V$SYSTEM_EVENT` نیاز دارد؛ جمع‌آوری نمی‌شود. |
| تأخیر I/O به‌ازای فایل | **ممکن نیست** | — | به `V$FILESTAT`/`V$IOSTAT_*` نیاز دارد؛ جمع‌آوری نمی‌شود. |
| رشد در سطح segment | **ممکن نیست** | — | به snapshotهای `DBA_SEGMENTS` نیاز دارد؛ جمع‌آوری نمی‌شود. |

ردیف‌های پیشنهادی بالا عمداً محافظه‌کارانه‌اند: هرکدام یا از داده ذخیره‌شده استفاده می‌کنند یا پرس‌وجوی جدید مشخصی را نام می‌برند. هیچ موردی در این جدول نباید به‌عنوان ادعای وجود قابلیت در حال حاضر خوانده شود.

---

## 7. ملاحظات مهم Oracle

### 7.1 سازگاری نسخه

- **`FETCH FIRST n ROWS ONLY`** (در METRIC-003، 009، 010، 011، 012 استفاده می‌شود) به Oracle 12c یا جدیدتر نیاز دارد. در هدف 11g همه دستورهای محدودشده با خطای نحوی شکست می‌خورند که `classify_oracle_error` آن را از `ORA-00933`/`ORA-00936`/`ORA-00905` به `unsupported_version` نگاشت می‌کند. دستورهای نامحدود همچنان کار می‌کنند؛ بنابراین هدف 11g هویت، خلاصه نشست‌ها، محدودیت منابع، workload، waits و حافظه را تولید می‌کند، اما diagnostics، storage یا top SQL ندارد.
- **`V$SQLSTATS`** از 10g وجود دارد؛ نوع ستون `SQL_TEXT` و وجود `SQL_FULLTEXT` بسته به انتشار کمی تفاوت دارد. در 19c، `SQL_TEXT` از نوع `VARCHAR2(1000)` و `SQL_FULLTEXT` از نوع `CLOB` است.
- **`V$RESOURCE_LIMIT`** چندین انتشار است که وجود دارد؛ `LIMIT_VALUE` داده نویسه‌ای است و می‌تواند `UNLIMITED` باشد.
- نام‌های **`V$OSSTAT`** به سکو و انتشار وابسته‌اند؛ بخش 7.5 را ببینید.
- هیچ دستوری از قابلیتی مختص 19c فراتر از آنچه 12c فراهم می‌کند استفاده نمی‌کند، پس حداقل نسخه مؤثر 12c است.
- هدف پشتیبانی‌شده پروژه 19c است؛ سازگاری با انتشارهای دیگر بر پایه دسترس‌پذیری مستندشده قابلیت‌ها در اینجا بیان شده، نه بر اساس آزمایش با پایگاه‌داده زنده.

### 7.2 RAC و استقرارهای چندنمونه‌ای

OraPulse تک‌نمونه‌ای بودن را فرض می‌گیرد:

- تمام viewهای پویای استفاده‌شده گونه `V$` هستند. `V$SESSION`، `V$SYSSTAT`، `V$SYSTEM_WAIT_CLASS`، `V$OSSTAT`، `V$SQLSTATS`، `V$TEMP_SPACE_HEADER`، `V$SGA` و `V$PGASTAT`، **نمونه‌ای را توصیف می‌کنند که نشست به آن متصل شده است**. گونه `GV$` یا projectionِ `INST_ID` وجود ندارد؛ پس پایگاه‌داده RAC که از طریق یک سرویس نمونه‌برداری شود فقط نمونه‌ای را گزارش می‌کند که اتصال به آن رسیده است — و به‌دلیل `NullPool` برای هر مجموعه‌گیری اتصال جدیدی ایجاد می‌شود، بنابراین نمونه میان گروه‌ها ممکن است عوض شود.
- `V$INSTANCE` فقط نمونه فعلی را توصیف می‌کند. `V$DATABASE` ممکن است به‌ازای هر نمونه یک ردیف برگرداند؛ ترکیب آن با `CROSS JOIN` می‌تواند باعث بازگشت چند ردیف از دستور هویت شود و در آن صورت `.one()` شکست می‌خورد (با `connection_failed` عمومی گزارش می‌شود). **احتمالی** است و آزمایش نشده.
- `BLOCKING_SESSION`، SID محلی به نمونه است؛ `BLOCKING_INSTANCE` انتخاب نمی‌شود، پس مسدودکننده‌ای در نمونه دیگر قابل نمایش نیست. `blocking_pairs` ناقص یا نادرست می‌شود.
- `host.cpu_percent`، CPU **میزبان** است. در یک گره RAC، CPU همان گره را توصیف می‌کند، نه خوشه را؛ روی میزبان تجمیعی همه نمونه‌ها را شامل می‌شود.
- موضع مستند OraPulse این است که تا پیاده‌سازی و آزموده‌شدن، RAC پشتیبانی نمی‌شود. این بخش سازوکار شکست را توضیح می‌دهد، نه راه‌حل جایگزین را.

### 7.3 CDB و PDB

هیچ دستوری `CON_ID` را فیلتر یا انتخاب نمی‌کند و پرس‌وجوی هویت گزارش نمی‌دهد که نشست در root است یا در یک PDB. پیامدهای زیر همگی به‌دلیل نبود آزمون زنده CDB در این نشست **تأییدنشده‌اند**:

- **هویت.** همه PDBهای یک CDB، `DBID` و در `V$DATABASE` نام پایگاه‌داده container را (هنگام پرس‌وجو از root) مشترک دارند. سرویسی که هدف را به یک PDB می‌رساند با `SERVICE_NAME` و `INSTANCE_NAME` شناسایی می‌شود، نه با هویت پایگاه‌داده‌ای جداگانه. بنابراین دو PDB که به‌عنوان دو هدف OraPulse ثبت شده‌اند می‌توانند اجزای اثر انگشت مشترک داشته باشند؛ اثر انگشت `database_name` و `instance_name` را نیز شامل می‌شود، پس معمولاً همچنان متفاوت‌اند — اما تغییر نام شبیه یک «پایگاه‌داده» جدید به نظر می‌رسد.
- **Viewهای پویا.** بیشتر viewهای `V$`، داده سطح نمونه را از root گزارش می‌کنند (مثلاً `V$SYSTEM_WAIT_CLASS` با CON_ID 0) و هنگام پرس‌وجو از PDB، داده مخصوص container را نشان می‌دهند. OraPulse هرچه container متصل‌شده آشکار کند نمایش می‌دهد، بدون آن‌که بگوید کدام container بوده است.
- **Viewهای `DBA_`.** `DBA_TABLESPACE_USAGE_METRICS` و `DBA_TABLESPACES` از container آگاه‌اند و معمولاً tablespaceهای container فعلی را نشان می‌دهند.
- **`V$RESOURCE_LIMIT`** در PDB محدودیت‌های سطح PDB را گزارش می‌کند که ممکن است با محدودیت‌های root که بر نشست نیز اثر می‌گذارند فرق داشته باشند.
- **پیامد عملی:** OraPulse می‌تواند یک PDB را از طریق سرویس خودش پایش کند، اما نمی‌تواند به اپراتور بگوید این کار را می‌کند، یک CDB را تجمیع کند یا آمار CPU و انتظار سطح PDB را از سطح نمونه تشخیص دهد. بخش 8 پرس‌وجوهایی را فهرست می‌کند که این شکاف را برطرف می‌کنند.

### 7.4 مجوزها

| قابلیت | اشیا |
|---|---|
| هویت | `V_$DATABASE`، `V_$INSTANCE`، `V_$VERSION` |
| نشست‌ها | `V_$SESSION`، `V_$RESOURCE_LIMIT` |
| workload | `V_$SYSSTAT`، `V_$OSSTAT` |
| waits | `V_$SYSTEM_WAIT_CLASS` |
| حافظه | `V_$SGA`، `V_$PGASTAT` |
| ذخیره‌سازی | `DBA_TABLESPACE_USAGE_METRICS`، `DBA_TABLESPACES`، `V_$TEMP_SPACE_HEADER` |
| top SQL | `V_$SQLSTATS` |

- `V$` در SQL مترادف view زیرین `V_$` است؛ grantها روی شیء `V_$` (یا از طریق `SELECT_CATALOG_ROLE` که viewهای کارایی پویا و بیشتر viewهای کاتالوگ `DBA_` را پوشش می‌دهد) داده می‌شوند. رویه پروژه، grantهای صریح با حداقل privilege است که در `docs/oracle-privileges.md` مستند شده‌اند؛ OraPulse هیچ grantای صادر نمی‌کند.
- grant مفقود به `ORA-00942` یا `ORA-01031` می‌انجامد و به `view_unavailable` یا `insufficient_privileges` طبقه‌بندی می‌شود. چون هر بخش جداگانه اجرا می‌شود، فقط همان قابلیت تنزل می‌یابد؛ سایر بخش‌های گروه همچنان نمونه تولید می‌کنند و اجرا `partial` علامت می‌خورد.
- احتمال مفقودبودن اشیای `DBA_` برای حساب پایش با حداقل privilege بیشتر است و معمولاً بیش از همه به بازبینی صریح DBA نیاز دارند.
- دسترسی `SYSDBA` فقط برای توسعه محلی در کد وجود دارد، به کاربر `SYS` محدود است و باید صریحاً فعال شود؛ هیچ دستور بالا به آن نیاز ندارد.
- هیچ دستوری به قابلیت `V_$ACTIVE_SESSION_HISTORY`، `DBA_HIST_*` یا Diagnostics/Tuning Pack نیاز ندارد.

### 7.5 نمونه‌برداری، شمارنده‌های تجمعی و سربار جمع‌آوری

- **شمارنده در برابر gauge.** پنج گروه gauge تولید می‌کنند (نشست‌ها، محدودیت منابع، حافظه و ذخیره‌سازی)؛ سه گروه شمارنده تولید می‌کنند (آمار workload، tickهای CPU میزبان، زمان/شمار انتظار و top SQL). Gaugeها مقدارهای قابل‌مقایسه در یک لحظه‌اند؛ باید شمارنده‌ها را تفاضل گرفت. OraPulse شمارنده‌های خام را با `value = NULL` ذخیره و پس از commit اجرا، نرخ مشتق‌شده را در `value` ثبت می‌کند.
- **منظم‌بودن شمارنده.** نرخ‌ها فرض می‌گیرند فاصله زمانی میان دو اجرای *متوالی* یک گروه را می‌دانند. هر backlog (backoff، از دست‌رفتن lease، راه‌اندازی مجدد، اشباع هم‌روندی) این توالی را می‌شکند؛ سرویس در این صورت نمونه را baseline می‌گیرد، نه این‌که برای شکافی نامعلوم نرخ بسازد. این کار درست است، اما یعنی ناوگانی که زیر فشار زمان‌بندی سنگین است نسبت به تعداد نمونه‌ها نرخ‌های کمتری تولید می‌کند.
- **راه‌اندازی مجدد.** همه شمارنده‌های تجمعی reset می‌شوند. اثر انگشت هویت تغییر می‌کند و منطق delta، `instance_changed`/`counter_reset` تولید می‌کند، نه نرخ منفی.
- **وضوح.** `V$SYSTEM_WAIT_CLASS` و `V$OSSTAT` برحسب صدم ثانیه، زمان‌های top-SQL برحسب میکروثانیه و gaugeها برحسب بایت یا شمارش‌اند. واحد در هر نمونه (`unit`، `raw_unit`) ذخیره و از API بازگردانده می‌شود؛ مخلوط‌کردن آن‌ها در یک سری خطاست و سرویس تاریخچه برای جلوگیری از آن، سری‌ها را دقیقاً بر اساس `(unit, dimension, kind)` گروه‌بندی می‌کند.
- **سربار جمع‌آوری.** با تنظیم‌های پیش‌فرض از یک هدف حدود 2,056 دستور در ساعت اجرا می‌شود. بیشترشان خواندن ارزان data dictionary هستند. هزینه‌های اصلی:
  - **اجرای دستور هویت در هر اجرای گروه** (752 اجرای اضافه در ساعت) — ارزان است، اما کار خود گروه identity را بی‌دلیل تکرار می‌کند؛
  - `ORDER BY elapsed_time DESC` روی `V$SQLSTATS` که باید هر ورودی view را بررسی کند — در پایگاه‌داده‌ای با تعداد بسیار زیاد ورودی SQL، پرهزینه‌ترین دستور این مجموعه است (**احتمالی**، اندازه‌گیری نشده)؛
  - `DBA_TABLESPACE_USAGE_METRICS` هر 300 s — با این تناوب ارزان است، اما در پایگاه‌داده‌هایی با datafileهای بسیار زیاد ممکن است کمتر ارزان باشد (**احتمالی**).
- `stmtcachesize=0` از نگه‌داری cursorها روی هدف جلوگیری می‌کند، اما یعنی هر دستور در هر اجرا parse می‌شود؛ در این نرخ‌ها هزینه parse در مقایسه با دسترسی به view ناچیز است.
- هر جمع‌آوری، درون تراکنش فقط‌خواندنی از اتصال تازه (`NullPool`) استفاده می‌کند. نشست متعلق به collector در `V$SESSION` دیده می‌شود و هنگام جمع‌آوری یک جایگاه نشست می‌گیرد.

### 7.6 دام‌های زمان و واحد

- timestampهای OraPulse در ذخیره‌سازی UTC-naive هستند؛ تفسیر نباید زمان محلی را فرض کند. `STARTUP_TIME` خود هدف، `DATE`ای در منطقه زمانی پایگاه‌داده است و OraPulse آن را تبدیل نمی‌کند — فقط به‌عنوان جزء اثر انگشت به کار می‌رود.
- `DATE` وضوح یک‌ثانیه‌ای دارد؛ `TIMESTAMP` (که برای `sampled_at` به کار می‌رود) دقیق‌تر است. مقایسه زمان نمونه با `DATE` سمت هدف، کسری از ثانیه اختلاف دارد که فقط برای هم‌بستگی‌های زیرثانیه‌ای اهمیت دارد.
- `time_waited` برحسب **صدم ثانیه** است، نه ثانیه یا میلی‌ثانیه؛ `elapsed_time`/`cpu_time` برحسب **میکروثانیه** هستند؛ مقدارهای SGA/PGA/tablespace برحسب **بایت** هستند. این سه قرارداد میان پرس‌وجوها تفاوت دارند و رایج‌ترین منبع تفسیر اشتباه در گزارش‌های OraPulse هستند.
- `TOTAL_WAITS` شمار رویدادهای انتظار تکمیل‌شده است، نه شمار نشست‌ها یا دستورها.
- نرخ‌های `host.cpu_*` روی همه CPUها خلاصه می‌شوند؛ تقسیم آن‌ها بر شمار CPU مقدار به‌ازای هر CPU را می‌دهد، اما این شمار جمع‌آوری نمی‌شود.

---

## 8. شکاف‌ها و بهبودهای بالقوه

این بخش سه نوع دستور را از هم جدا می‌کند: **داده مفقود** (چیزی که OraPulse نمی‌تواند پاسخ دهد چون پرس‌وجویی آن را جمع‌آوری نمی‌کند)، **تحلیل مفقود** (داده ذخیره می‌شود، اما اکنون چیزی نتیجه را محاسبه نمی‌کند) و **مشاهدات درباره پیاده‌سازی فعلی** (در کد منبع بررسی شده، بدون قضاوت درباره مطلوب‌بودن تغییر آن‌ها).

### 8.1 سنجه‌های مفقود

| قابلیت مفقود | دلیل اهمیت | نیاز است | یادداشت‌ها |
|---|---|---|---|
| انتظارهای سیستمی به‌ازای رویداد | «User I/O» مشخص نمی‌کند `db file sequential read` است یا `direct path read` | `V$SYSTEM_EVENT` (`EVENT`، `TOTAL_WAITS`، `TIME_WAITED`، `WAIT_CLASS`) | view کم‌هزینه با معنای تجمعی یکسان؛ حدود 200 ردیف بدون فیلتر دارد، پس فیلتر `WAIT_CLASS <> 'Idle'` و مرتب‌سازی top-N لازم است. |
| تفکیک انتظار به‌ازای نشست | کدام نشست و برای چه چیزی زمان مصرف می‌کند | `V$SESSION_EVENT` یا نمونه‌برداری مکرر از `V$SESSION_WAIT` | مبتنی بر نمونه‌برداری است؛ شمارنده‌ای نیست که بتوان برای هر نشست با اطمینان تفاضل گرفت. |
| CPU نمونه/فرایند | CPU میزبان، نمونه‌های دیگر روی همان میزبان را پنهان می‌کند | آمار CPU-consumed در `V$SYSSTAT` (مثلاً `CPU used by this session`، `CPU used by this call`) که در سطح نمونه تجمیع شده باشد | صورت DB-time لازم برای محاسبه DB time بر ثانیه را نیز فراهم می‌کند. |
| شمار CPU | نرمال‌سازی CPU به‌ازای هر هسته و اندازه‌گذاری میزبان | `V$OSSTAT.NUM_CPUS`، `NUM_CPU_CORES` یا `V$PARAMETER cpu_count` | دو ردیف در viewای که هم‌اکنون پرس‌وجو می‌شود. |
| هدف‌های حافظه | هرگونه «درصد استفاده حافظه» | `V$PARAMETER` (`sga_target`، `pga_aggregate_target`، `memory_target`، `pga_aggregate_limit`) یا ردیف هدف در `V$PGASTAT` | بدون آن، مقدارهای حافظه مخرج ندارند. |
| ظرفیت temp | درصد استفاده temp و هشداردهی | `DBA_TEMP_FILES` (`bytes`، `maxbytes`، `autoextensible`) | `V$TEMP_SPACE_HEADER` فقط استفاده را می‌دهد. |
| تأخیر و گذردهی I/O | تفکیک «I/O بیشتر» از «I/O کند» | سنجه‌های I/O از `V$FILESTAT`، `V$IOSTAT_FILE` یا `V$SYSMETRIC` | به سکو/نسخه وابسته است؛ `V$IOSTAT_*` به سکوی سازگار با I/O نیاز دارد. |
| پیکربندی redo log و تعویض‌ها | علت انتظار Commit و فشار redo را توضیح می‌دهد | `V$LOG`، `V$LOG_HISTORY`، `V$SYSSTAT` `redo synch time` | Viewهای کوچک و کم‌هزینه. |
| استفاده و نگه‌داری undo | جداسازی رشد undo از رشد داده | `V$UNDOSTAT`، `DBA_UNDO_EXTENTS` | `DBA_TABLESPACE_USAGE_METRICS` از قبل اندازه undo را پوشش می‌دهد، اما رفتار نگه‌داری آن را نه. |
| رشد segment/شیء | «کدام جدول رشد کرده است؟» | snapshotهای `DBA_SEGMENTS` یا `DBA_HIST_SEG_STAT` (مجاز نیست: AWR) | به مقایسه تفاضلی snapshotها در سمت OraPulse نیاز دارد، نه یک پرس‌وجو. |
| جزئیات مسدودسازی | مسدودکننده بین نمونه‌ها، هویت نشست | `SERIAL#`، `BLOCKING_INSTANCE`، `BLOCKING_SESSION_STATUS`، `LOGON_TIME` از `V$SESSION` | ستون‌ها در viewای هستند که از قبل پرس‌وجو می‌شود؛ افزودن آن‌ها تغییر schema/API است. |
| هویت container/نمونه | درستی CDB/PDB و RAC | `CON_ID`/`CON_NAME`، در صورت کاربرد `INST_ID` | ابتدا باید موضع محصول مشخص شود. |
| تاریخچه اجرای SQL | دستورهای بیرون از top-N | ردیف‌های `V$SQL` به‌ازای فرزند یا مجموعه `SQL_ID`های hashشده که در طول زمان ذخیره شوند | OraPulse در هر اجرا فقط top-N تجمعی را ذخیره می‌کند. |

### 8.2 تاریخچه و انتساب مفقود

- **تاریخچه سمت Oracle وجود ندارد.** چیزی `DBA_HIST_*`، ASH یا AWR را نمی‌خواند؛ این محدودیت آگاهانه محصول است (بدون وابستگی به Diagnostics/Tuning Pack). تمام تاریخچه با آغاز جمع‌آوری OraPulse شروع می‌شود، پس نمی‌توان هدفی را که امروز ثبت شده برای ماه گذشته تحلیل کرد.
- **انتساب میان‌گروهی.** نمونه‌های گروه‌های مختلف timestampهای متفاوت دارند و در API شناسه اجرای مجموعه‌گیری مشترکی ندارند. مقایسه «جهش انتظار در 10:07:15» با «CPU در 10:07:20» نیازمند join بر نزدیک‌ترین زمان در کلاینت است، با ملاحظات بخش 5.
- **یکسانی نگه‌داری جزئیات.** سنجه‌های scalar و جدول‌های جزئیات نشست/tablespace/top-SQL همگی با cutoff یکسان `metrics_retention_days` پاک‌سازی می‌شوند و ردیف اجرا فقط وقتی حذف می‌شود که هیچ نمونه‌ای به آن ارجاع ندهد. بنابراین نمی‌توان تاریخچه طولانی برای سنجه‌های ظرفیت و تاریخچه کوتاه برای جزئیات پرحجم نگه داشت.
- **سری مشتق‌شده ذخیره نمی‌شود.** درصدها و نسبت‌ها (درصد tablespace، CPU، نسبت hit، تأخیر به‌ازای اجرا) هنگام خواندن محاسبه می‌شوند. این کار ذخیره‌سازی را کوچک نگه می‌دارد و مانع تناقض داده مشتق‌شده با نمونه خام می‌شود؛ اما هر مصرف‌کننده باید همان کنترل‌ها را پیاده‌سازی کند (مخرج مثبت، کیفیت معتبر) — و اشکال در یک مصرف‌کننده برای بقیه نامرئی می‌ماند.

### 8.3 محاسبات مفقود (داده از قبل موجود است)

1. **رتبه‌بندی top SQL بر مبنای هزینه فعلی.** API نرخ‌های `top_sql.*` را از قبل برمی‌گرداند؛ رتبه‌بندی بر اساس نرخ به‌جای مقدار تجمعی، پاسخ «اکنون چه چیزی پرهزینه است؟» را می‌دهد. پرس‌وجوی جدید لازم نیست.
2. **رتبه‌بندی سهم انتظار.** Σ نرخ‌های `waits.time_waited` در کلاس‌ها، هم سهم هر کلاس و هم میانگین تعداد نشست‌های منتظر را می‌دهد؛ اکنون چیزی این را محاسبه نمی‌کند.
3. **نسبت کارایی cache** همراه با کف فعالیت، از `workload.logical_reads` و `workload.physical_reads`.
4. **روزهای تا پرشدن** به‌ازای هر tablespace، از تاریخچه `storage.tablespace_used_bytes`.
5. **تشخیص پس‌رفت plan** از تغییرهای `plan_hash_value` در `op_top_sql_samples`.
6. **تکرار مسدودسازی** در snapshotهای نشست (شکننده است چون `SERIAL#` جمع‌آوری نمی‌شود، اما در سطح `(blocking_session, sql_id)` ممکن است).
7. **بخش‌بندی آگاه از راه‌اندازی مجدد** همه سری‌های شمارنده در UI — فیلد `quality` از قبل پشتیبانی می‌کند؛ مدیریت شکاف نمودارها استنباطی است و بر کیفیت تکیه ندارد.
8. **هشدار وضعیت پایدار** (مثلاً «temp به‌مدت 15 دقیقه > X») — موتور هشدار فقط آخرین اجرا را ارزیابی می‌کند؛ هیچ قاعده‌ای از پنجره زمانی استفاده نمی‌کند، جز مسدودسازی (`alert_blocking_seconds`).

### 8.4 مشاهدات درباره پیاده‌سازی فعلی (در کد منبع بررسی شده)

| # | مشاهده | محل | اثر |
|---|---|---|---|
| 1 | کنترل سرریز برای دستورهای محدودشده فعال نمی‌شود: مقدار یکسان هم به `FETCH FIRST` bind و هم به `fetchmany(limit + 1)` داده می‌شود. | `oracle/collector.py:129-134` | بریدن نتیجه با bind برای تشخیص نشست، tablespaceها، temp و top SQL بی‌صداست. کنترل فقط از بخش‌های نامحدود محافظت می‌کند. |
| 2 | دستور identity پیش از هر گروه، علاوه بر گروه مستقل خودش، اجرا می‌شود. | `oracle/collector.py:90-94` | با مقادیر پیش‌فرض، 752 اجرای اضافه در ساعت برای هر هدف؛ همچنین grant مفقود identity حتی در صورت موفقیت بخش‌های خود گروه، همه گروه‌ها را `partial` می‌کند. |
| 3 | دستور waits دارای `FETCH FIRST 20` داخلی است، درحالی‌که کنترل کلاینت از `collector_max_rows` (100) استفاده می‌کند. | `oracle/metrics.py:355` | دو حد به هم متصل نیستند؛ نتیجه 21 ردیفی بی‌سروصدا بریده می‌شود، درحالی‌که بخش `available` گزارش می‌شود. اکنون نظری است (13–14 کلاس). |
| 4 | اجراها، قابلیت‌ها، هویت، نمونه‌ها و ردیف‌های جزئیات یک گروه در تراکنش واحد commit می‌شوند؛ هر استثنا rollback و اجرای ناموفق ثبت می‌کند. | `worker/service.py` (`collect_target_group`) | اشکال ذخیره جزئیات، نمونه‌هایی را که Oracle با موفقیت پاسخ داده است دور می‌اندازد؛ اجرای ناموفق نیز خط پایه شمارنده برای بازه بعد را reset می‌کند. |
| 5 | `op_database_identities` ستون‌های `host_cpu_percent` و `host_cpu_source` را تعریف کرده که هیچ کدی آن‌ها را نمی‌نویسد. | `models/collection.py` | سطح schema بلااستفاده؛ CPU مشتق‌شده فقط در `op_metric_samples` قرار می‌گیرد. |
| 6 | `_MAX_GLOBAL = 16` است، اما پیام اعتبارسنجی می‌گوید «بین 1 و 8». | `oracle/connections.py:162,181` | برای اپراتوری که هم‌روندی را پیکربندی می‌کند، پیام خطا گمراه‌کننده است. |
| 7 | خطاهای کاردینالیتی `.one()` (`NoResultFound`، `MultipleResultsFound`) در `connection_failed` طبقه‌بندی می‌شوند. | `oracle/errors.py` | هویت RAC یا view خراب به‌عنوان مشکل اتصال گزارش می‌شود و عیب‌یابی را به مسیر اشتباه می‌برد. |
| 8 | `test_connection` خطاها را با واژگان خصوصی (`service_resolution`، `service_unavailable`، `listener_unavailable`) طبقه‌بندی می‌کند که در `CollectionErrorCategory` نیستند. | `oracle/connections.py:426-439` | مصرف‌کنندگان API نباید فرض کنند همه endpointها از enum واحدی استفاده می‌کنند. |
| 9 | `sessions.utilization`/`sessions.limit` برای بُعد `processes` از واحد `sessions` استفاده می‌کنند. | `oracle/metrics.py:547,562` | مصرف‌کننده‌ای که بر اساس واحد تجمیع کند، شمار نشست و فرایند را مخلوط می‌کند. |
| 10 | توضیح بالای `TOP_SQL_TEXT_QUERY` می‌گوید `SUBSTR`، «CLOB» را می‌بُرد؛ `V$SQLSTATS.SQL_TEXT` در 19c از نوع `VARCHAR2(1000)` است (`SQL_FULLTEXT` از نوع CLOB است). | `oracle/metrics.py:404-406` | نادقتی صرفاً مستنداتی؛ کران درست است. |
| 11 | `oracle/capabilities.py` (`probe_capabilities`، `update_capability_rows`، `health_query`) محل فراخوانی ندارد. | کل ماژول | بررسی قابلیت فقط به‌عنوان اثر جانبی جمع‌آوری وجود دارد. |
| 12 | هیچ دستوری `CON_ID` یا `INST_ID` را انتخاب نمی‌کند و هیچ‌کدام بر اساس آن‌ها فیلتر نمی‌شوند. | همه دستورهای سنجه | رفتار CDB/PDB و RAC ذاتاً تعریف‌نشده است (بخش‌های 7.2–7.3). |
| 13 | تشخیص نشست، `SERIAL#`، `BLOCKING_INSTANCE`، `BLOCKING_SESSION_STATUS` و `LOGON_TIME` را حذف می‌کند. | `oracle/metrics.py:315-319` | استفاده مجدد SID و مسدودسازی بین نمونه‌ها قابل مدیریت نیست؛ تحلیل زنجیره فقط به snapshot محدود است. |

هیچ‌یک از این موارد دستور تغییر کد نیست؛ آن‌ها ثبت شده‌اند تا هنگام تغییر آینده، موازنه‌ها روشن باشند.

### 8.5 فرصت‌های کارایی

- هویت را یک بار در هر چرخه جمع‌آوری cache یا مشتق کنید و میان گروه‌های سررسیدشده آن چرخه دوباره به کار ببرید (موارد 1–2 جدول قبل را یک‌جا حذف می‌کند).
- ثابت داخلی waits را با bind استاندارد `:row_limit` جایگزین کنید تا همه دستورهای محدودشده به ردیف یک سازوکار و یک کنترل مشترک داشته باشند.
- ردیف‌های جزئیات را در تراکنش (یا savepoint) جدا از نمونه‌های scalar ذخیره کنید تا شکست نوشتن جزئیات نتواند سنجه‌ها را دور بیندازد.
- اگر view روی هدف‌های production بزرگ است، `V$SQLSTATS` را پیش از مرتب‌سازی با predicate ارزان‌تری رتبه‌بندی/فیلتر کنید (مثلاً `elapsed_time > :floor`) (**احتمالی**؛ ابتدا اندازه‌گیری کنید).
- انتخاب `NUM_CPUS` را در کنار دو ردیف CPU در نظر بگیرید — یک ردیف بیشتر از viewای که از قبل خوانده می‌شود، نرمال‌سازی به‌ازای هر هسته را ممکن می‌کند.

### 8.6 فاصله مستندات از کد (در برابر کد منبع بررسی شده)

| موضوع | وضعیت اعلام‌شده در `docs/metrics.md` / `docs/target-collection-queries.sql` | کد منبع (`core/config.py`، `oracle/*.py`) |
|---|---|---|
| حد اتصال کلی به هدف | 8 | `_MAX_GLOBAL = 16` |
| `collector_concurrency` | 4 (بازه 1–8) | 12 (بازه 1–16) |
| `collector_max_rows` | 50 | 100 (1–200) |
| `collector_sql_max_rows` | 20 | 50 (1–100) |
| `collector_sql_text_max_chars` | 200 | 1000 (50–1000) |
| نوع `CURRENT_UTILIZATION` | «متن عددی» توصیف شده | `NUMBER`؛ ستون نویسه‌ای `LIMIT_VALUE` است (`UNLIMITED` ممکن است) |
| معنای ظرفیت tablespace | بیان نشده | `TABLESPACE_SIZE` حداکثر اندازه ممکن است؛ view tablespaceهای دائمی، موقت و undo را پوشش می‌دهد |
| حفاظت در برابر سرریز حد ردیف | وانمود می‌شود بریدن را تشخیص می‌دهد | برای دستورهای محدودشده فعال نمی‌شود (8.4 مورد 1) |

مقادیر کد منبع معتبرند؛ این جدول آمده تا مستندات نثرین را بتوان آگاهانه اصلاح کرد. هنگام نگارش، چند مقدار بالا از تغییرات commitنشده در working tree می‌آیند که پیش‌فرض‌های commitشده را افزایش داده‌اند (هم‌روندی 6 → 12 و محدوده 1–8 → 1–16، `max_rows` از 50 → 100، `sql_max_rows` از 20 → 50، `sql_text_max_chars` از 200 → 1000، `_MAX_GLOBAL` از 8 → 16). بنابراین ممکن است بخشی از اختلاف با commitشدن آن تغییر و به‌روزرسانی مستندات برای تطبیق با آن، خودبه‌خود برطرف شود.

---

## 9. ارجاع به کد منبع

مسیرها نسبت به ریشه مخزن هستند. شمار خط‌ها از revisionای است که این سند توصیف می‌کند؛ آن‌ها را راهنما بدانید، نه لنگرهای پایدار.

### 9.1 رابط Oracle (پرس‌وجوها)

| فایل | محتوای مرتبط با این سند |
|---|---|
| `backend/src/orapulse/oracle/metrics.py` | `MetricGroup`؛ `MetricDefinition` / `METRIC_CATALOG` (26 کلید)؛ `MetricQuery` / `GROUP_QUERY_PARTS` (هر دوازده دستور سنجه)؛ `TOP_SQL_TEXT_QUERY`؛ `GROUP_QUERIES` / `CAPABILITY_QUERIES`؛ `IdentitySnapshot` / `identity_from_row`؛ `normalize_rows`؛ `normalize_resource_limits`؛ `MetricValue`. |
| `backend/src/orapulse/oracle/collector.py` | `OracleMetricCollector.collect` — مقدمه identity، ایزوله‌سازی هر بخش، محدودیت ردیف، کنترل سرریز، رسیدگی ویژه به `diagnostics`/`host_cpu`/`temporary`/`resource_limits`، ردیف‌های جزئیات نگه‌داری‌شده، محاسبه `success`/`partial`؛ `CollectedPart`، `TargetCollection`. |
| `backend/src/orapulse/oracle/deltas.py` | `derive_counter_rate` و ماشین حالت کیفیت. |
| `backend/src/orapulse/oracle/errors.py` | `CapabilityStatus`، `CollectionErrorCategory`، `classify_oracle_error`. |
| `backend/src/orapulse/oracle/connections.py` | `TargetConnection`، `build_oracle_url`، `build_connect_args`، `TargetConnectionManager` (محدودیت‌ها، رویداد `begin` فقط‌خواندنی، `collect_read_only`، `test_connection`، `_error_category`). |
| `backend/src/orapulse/oracle/capabilities.py` | `probe_capabilities`، `update_capability_rows`، `health_query` — موجود اما استفاده‌نشده. |

### 9.2 Workerِ collector (زمان‌بندی و ماندگاری)

| فایل | محتوا |
|---|---|
| `backend/src/orapulse/worker/service.py` | `collect_target_group`؛ `_counter_baselines`، `_counter_predecessor`، `apply_counter_baselines`؛ `_derive_host_cpu_percent`؛ `_persist_session_rows`، `_persist_tablespace_rows`، `_persist_top_sql_rows`. |
| `backend/src/orapulse/worker/repository.py` | `active_targets`، `due_groups`، `persist_collection` (وضعیت، upsert قابلیت، upsert هویت، نمونه‌های فیلترشده با کاتالوگ، زمان‌بندی backoff). |
| `backend/src/orapulse/worker/scheduler.py` | حلقه lease، polling، `_dispatch_due`، کنارگذاشتن هم‌زمان هدف، jitter، تناوب هشدار. |
| `backend/src/orapulse/worker/alerts.py` | `evaluate_once` (نقطه ورود هشدار در سمت collector). |
| `backend/src/orapulse/models/collection.py` | تعریف جدول‌های lease، اجراها، زمان‌بندی‌ها، نمونه‌های سنجه، نمونه‌های نشست/tablespace/top-SQL، قابلیت‌ها و هویت‌ها. |
| `backend/src/orapulse/core/config.py` | همه تنظیم‌های `collector_*`، `metrics_retention_*`، `alert_*` و بازه‌های اعتبارسنجی‌شده آن‌ها. |
| `backend/src/orapulse/core/freshness.py` | `stale_after(interval, jitter)`. |

### 9.3 مسیرهای خواندن و مصرف‌کنندگان

| فایل | محتوا |
|---|---|
| `backend/src/orapulse/services/metrics.py` | `read_metric_history` (اعتبارسنجی بازه/کلید/صفحه، قواعد کاهش نمونه، گروه‌بندی سری‌ها)، `cleanup_expired_storage`. |
| `backend/src/orapulse/repositories/metrics.py` | فیلترهای محدودشده تاریخچه و حذف‌های مرتب‌شده برای نگه‌داری. |
| `backend/src/orapulse/schemas/metrics.py` | محدودیت‌های تاریخچه: 30 روز، 24 کلید، 2,000 ردیف/صفحه. |
| `backend/src/orapulse/api/metrics.py` | مسیر تاریخچه (احراز هویت‌شده، دامنه Admin/Viewer). |
| `backend/src/orapulse/api/health.py` | `/health/live`، `/health/ready` (`SELECT 1 FROM dual` مرکزی). |
| `backend/src/orapulse/api/targets.py` | ثبت هدف و `POST /{target_id}/test` (AUX-002). |
| `backend/src/orapulse/services/overview.py`، `repositories/overview.py`، `schemas/overview.py`، `api/overview.py` | نمای کلی ناوگان، طبقه‌بندی تازگی، کلیدهای کارت سنجه (`host.cpu_percent`، `sessions.active`، `workload.logical_reads`، `memory.sga_bytes`)، مجموعه 64 هدفی. |
| `backend/src/orapulse/services/diagnostics.py`، `repositories/diagnostics.py`، `schemas/diagnostics.py`، `api/diagnostics.py` | snapshotهای session/tablespace/top-SQL مقید به اجرا، جفت‌های مسدودکننده، مسدودکننده ریشه، token مرتب‌سازی، انتقال قابلیت. |
| `backend/src/orapulse/services/alerts.py`، `repositories/alerts.py`، `api/alerts.py` | شش قاعده ثابت، چرخه عمر، دوره سکون/پسماند، تأیید، فهرست‌کردن محدودشده. |

### 9.4 Frontend

| فایل | محتوا |
|---|---|
| `frontend/src/features/metrics/DatabaseDashboardPage.tsx` | کلیدهای داشبورد، انتخاب بازه، تازگی مشتق‌شده از تناوب. |
| `frontend/src/features/metrics/OperationalInsights.tsx` | زمان انتظار، used/capacity tablespace، استفاده temp، نمودارها و جدول‌های جزئیات top-SQL. |
| `frontend/src/features/metrics/metricHistory.ts`، `useMetricHistory.ts` | ادغام cursor، سقف صفحه/نمونه، رنگ‌آمیزی سری‌ها. |
| `frontend/src/features/metrics/chartOptions.ts` | پالت، قالب‌بندی واحد، محورهای زمان. |
| `frontend/src/features/overview/*`، `frontend/src/features/alerts/*` | جدول‌ها/کارت‌های نمای کلی و UI چرخه عمر هشدار. |

### 9.5 مستندات پروژه که برای راستی‌آزمایی استفاده شد

| فایل | کاربرد |
|---|---|
| `docs/metrics.md` | معنای سنجه‌ها، تناوب‌ها، واحدها، قواعد هشدار و رفتار قابلیت‌ها (همراه با اختلاف ذکرشده در 8.6). |
| `docs/oracle-privileges.md` | viewهای منبع ثابت به‌ازای قابلیت؛ سیاست grant. |
| `docs/target-collection-queries.sql` | فهرست دستورها و بررسی grant برای اپراتور. |
| `docs/data-model.md` | مدل ذخیره‌سازی و indexها. |
| `docs/README.md`، `ai-docs/README.md` | وضعیت فعلی، ناورداها، نقشه‌های نگه‌دارنده. |
| `docs/architecture-decisions.md`، `docs/implementation-plan.md` | تصمیم‌ها (ADRها) و بررسی‌های تأییدشده. |

---

## 10. منابع

### 10.1 مستندات Oracle Database 19c

همه منابع در `https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/` بررسی شده‌اند. رفتار نقل‌شده در این سند از این صفحه‌هاست؛ هر چیزی که نتوان به آن‌ها ارجاع داد، تأییدنشده یا احتمالی علامت‌گذاری شده است.

- Oracle Database Reference، 19c — فهرست مطالب: `index.html`
- `V$DATABASE`: `V-DATABASE.html`
- `V$INSTANCE`: `V-INSTANCE.html`
- `V$VERSION`: `V-VERSION.html`
- `V$SESSION`: `V-SESSION.html`
- `V$RESOURCE_LIMIT`: `V-RESOURCE_LIMIT.html`
- `V$SYSSTAT`: `V-SYSSTAT.html`
- `V$OSSTAT`: `V-OSSTAT.html`
- `V$SYSTEM_WAIT_CLASS`: `V-SYSTEM_WAIT_CLASS.html`
- `V$SGA`: `V-SGA.html`
- `V$PGASTAT`: `V-PGASTAT.html`
- `V$SQLSTATS`: `V-SQLSTATS.html`
- `V$TEMP_SPACE_HEADER`: `V-TEMP_SPACE_HEADER.html`
- `DBA_TABLESPACES`: `DBA_TABLESPACES.html`
- `DBA_TABLESPACE_USAGE_METRICS`: `DBA_TABLESPACE_USAGE_METRICS.html`
- شرح statisticها (تعریف پنج نام `V$SYSSTAT`):
  `statistics-descriptions-2.html`

### 10.2 منابع کلاینت و پروژه

- مستندات python-oracledb — اتصال `call_timeout`، `tcp_connect_timeout`، حالت thin در برابر thick، `AUTH_MODE_SYSDBA`.
- مستندات SQLAlchemy 2.x — `create_engine`، `NullPool`، رویدادهای اتصال (`begin`).
- پروژه: `docs/metrics.md`، `docs/oracle-privileges.md`، `docs/target-collection-queries.sql`، `docs/data-model.md`، `docs/architecture-decisions.md`، `docs/implementation-plan.md`.

### 10.3 وضعیت راستی‌آزمایی

| مورد | وضعیت |
|---|---|
| تمام دستورهای SQL اجراشده در برابر یک هدف تحت نظارت مستند شده‌اند | با جست‌وجوی کل مخزن برای شناسه‌های `V$`/`V_$`/`GV$`/`DBA_`/`ALL_`/`DBA_HIST`/`AWR`/`ASH` و همه محل‌های فراخوانی `execute(...)` تأیید شده است |
| متن SQL با کد منبع تطبیق دارد | سطر به سطر در برابر `oracle/metrics.py` بررسی شده است (فقط قالب‌بندی تغییر کرده) |
| معنای ستون‌ها، واحدها و semanticsِ view | در موارد ارجاع‌شده با صفحه‌های بالا در Oracle 19c تطبیق داده شده است |
| رفتار زمان اجرا روی هدف زنده | **در این نشست تأیید نشده است**؛ با هیچ هدفی ارتباط برقرار نشده است |
| رفتار RAC و CDB/PDB | **تأیید نشده است**؛ به‌عنوان احتمالی/تعریف‌نشده مستند شده است |
| اختلاف مستندات (8.6) | در برابر `core/config.py` و مستندات نثرین مخزن تأیید شده است |

---