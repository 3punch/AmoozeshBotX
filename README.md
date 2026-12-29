# AmoozeshBotX

ربات فارسی **بله** برای انتخاب واحد و مرور تجربه‌های دانشجویان درباره‌ی استادها.
این پروژه نسخه‌ی Bale از ریپوی `Amoozesh-Bot` است؛ بازیابی داده، تحلیل مدل و
retryهای polling حفظ شده و لایه‌ی پیام‌رسان با `baleRobot` پیاده شده است.

## قابلیت‌ها

- پیش‌فرض هر پرسش عادی بلافاصله از داده‌ی ارزیابی‌ها پاسخ داده می‌شود (پاسخ سریع داده‌محور).
- زیر پاسخ‌های داده‌ای، دکمه‌ی «⚡ تحلیل با API» و دستور `/api <پرسش>` برای تحلیل
  انتخابی با سرویس ابری اختیاری است؛ بدون کلید، هیچ درخواستی به بیرون نمی‌رود.
- گزینه‌ی «تحلیل دقیق تر با مدل هوش مصنوعی» و دستور `/deep` حذف شده‌اند؛ متن قدیمیِ
  آن دکمه هم مثل یک پرسش عادی پاسخ داده می‌گیرد.
- واکنش ایموجی بله روی پرسش استادها، هم‌راستا با نظرهای آرشیو (فقط ایموجی‌های مجاز بله).
- پاسخ صوتی (ویس) اختیاری: دکمه‌ی «🔊 پاسخ صوتی» در منوی چت خصوصی روشن/خاموش می‌شود
  (edge-tts با صدای فارسی؛ با ffmpeg به OGG/Opus و بدون آن به MP3 فرستاده می‌شود).
- صفحه‌کلید پاسخ و دکمه‌های inline بله، شکستن پیام‌های بلند، retry در polling و
  پیام جایگزین در خطاها.
- داده‌ها و مجموعه‌ی طلایی ارزیابی در همان پروژه نگه‌داری می‌شوند.

## پیش‌نیازها

- Python 3.10 یا جدیدتر
- برای پاسخ صوتی: `edge-tts` (در requirements هست) و در صورت امکان `ffmpeg`
- توکن بازوی بله از `@BotFather` در بله

نصب وابستگی‌ها:

```bash
python -m pip install -r requirements.txt
# یا برای توسعه و ابزارهای کیفیت:
python -m pip install -e ".[dev]"
```

## تنظیم توکن بله

فایل نمونه را کپی کنید و مقدار واقعی را در آن قرار دهید:

```bash
cp .env.example .env
# .env -> BALE_BOT_TOKEN=توکن-بازوی-بله
```

برای اجرای محلی:

```bash
export BALE_BOT_TOKEN='توکن-بازوی-بله'
python EntekhabVahedBot.py
```

پاسخ‌ها از داده ساخته می‌شوند و ربات به Ollama نیازی ندارد. اگر `MODEL_SUMMARY=1`
کنید، یک جمع‌بندی کوتاه مدل هم ضمیمه می‌شود که Ollama و مدل محلی می‌خواهد؛ نبود
مدل polling را متوقف نمی‌کند و پاسخ داده‌ای همچنان می‌رسد.

`RUN_DURATION_MINUTES=0` پیش‌فرض است؛ یعنی polling تا توقف دستی ادامه دارد. در
Docker و اجرای محلی نیز process تا خاموش شدن عمدی روشن می‌ماند. GitHub Actions به‌دلیل
سقف زمانی runner، supervisor را برای rotation کنترل‌شده نگه می‌دارد.

### Secret گیت‌هاب

برای اجرای workflowهای گیت‌هاب، توکن را **در خود گیت‌هاب** ذخیره کنید (مقدار آن را در
چت یا فایل کامیت‌شده نگذارید):

1. به ریپوی `3punch/AmoozeshBotX` بروید.
2. **Settings → Secrets and variables → Actions** را باز کنید.
3. روی **New repository secret** بزنید.
4. نام را دقیقاً `BALE_BOT_TOKEN` و مقدار را توکن بازوی بله قرار دهید.
5. workflow `Run Bale Bot 24/7` از همین secret استفاده می‌کند.

## Docker Compose

```bash
cp .env.example .env
# توکن و در صورت نیاز تنظیمات مدل را در .env قرار دهید
docker compose up --build -d
```

سرویس `ollama` و ربات در `docker-compose.yml` تعریف شده‌اند. داده‌های مورد نیاز نیز
در ایمیج Docker کپی می‌شوند.

## تست و CI

```bash
make test                 # pytest با پوشش کد
python tests/test_offline.py  # قراردادهای آفلاین و مدل جعلی
python -m pytest tests/test_message_flow.py  # پاسخ پیش‌فرض، دکمه‌ی API و restart مداوم polling
python -m pytest tests/test_voice.py         # پاسخ صوتی (ویس)
make lint                 # Ruff
make type-check           # MyPy روی بسته
make sec                  # Bandit
python scripts/verify_imports.py
```

workflowهای `.github/workflows/` شامل CI روی Python 3.10/3.11/3.12، اجرای ربات بله،
بنچمارک مدل و بررسی کیفیت تحلیل هستند. مدل محلی هوش مصنوعی از طریق `MODEL_NAME` قابل تنظیم است.

## ساختار مهم

- `EntekhabVahedBot.py` — هندلرها، پاسخ داده‌محور، دکمه‌ی تحلیل API و polling ربات
- `src/amoozesh_bot/bale.py` — لایه‌ی `AsyncBaleClient`، ارسال ویس و واکنش‌های بله
- `src/amoozesh_bot/config.py` — تنظیمات `BALE_BOT_TOKEN` و سرویس‌ها
- `retrieval.py`، `fallback.py`، `deep.py`، `api_llm.py` — بازیابی و پاسخ/تحلیل
- `voice.py` — تبدیل پاسخ به ویس فارسی با edge-tts
- `reactions.py` — منطق واکنش
- `courses.xlsx`، `professors.txt`، `knowledge_base.txt`، `curriculum.pdf` — داده‌ها
- `tests/`، `eval/golden.json` — تست‌ها و مجموعه‌ی ارزیابی
