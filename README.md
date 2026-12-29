# AmoozeshBotX

ربات فارسی **بله** برای انتخاب واحد و مرور تجربه‌های دانشجویان درباره‌ی استادها.
این پروژه نسخه‌ی Bale از ریپوی `Amoozesh-Bot` است؛ بازیابی داده، تحلیل مدل و
retryهای polling حفظ شده و لایه‌ی پیام‌رسان با `baleRobot` پیاده شده است.

## قابلیت‌ها

- پیش‌فرض همه‌ی پرسش‌های عادی با «تحلیل دقیق تر با مدل هوش مصنوعی» و مدل محلی Ollama
  تحلیل می‌شوند؛ پاسخ سریع داده‌محور فقط در مسیر legacy با `MODEL_ONLY=0` فعال است.
- دستور `/deep <پرسش>` همان مسیر تحلیل مدل را به‌صورت صریح فراخوانی می‌کند.
- دستور `/api <پرسش>` برای API ابری اختیاری است؛ مسیر پیش‌فرض محلی می‌ماند.
- صفحه‌کلید پاسخ و دکمه‌های inline بله، شکستن پیام‌های بلند، retry در polling و
  پیام جایگزین در خطاها.
- داده‌ها و مجموعه‌ی طلایی ارزیابی در همان پروژه نگه‌داری می‌شوند.

## پیش‌نیازها

- Python 3.10 یا جدیدتر
- برای تحلیل مدل: [Ollama](https://ollama.com/) و یک مدل محلی هوش مصنوعی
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
# فقط برای حالت تحلیل مدل؛ مدل موردنظر را با Ollama نصب کنید:
ollama serve
# در صورت نیاز، نام مدل را با MODEL_NAME تنظیم کنید.
python EntekhabVahedBot.py
```

برای پاسخ‌های مدل‌محور، Ollama و مدل باید در دسترس باشند. نبود مدل polling را متوقف
نمی‌کند؛ ربات خطا را گزارش می‌دهد و برای اتصال دوباره تلاش می‌کند.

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
python -m pytest tests/test_model_only.py  # تحلیل پیش‌فرض و restart مداوم polling
make lint                 # Ruff
make type-check           # MyPy روی بسته
make sec                  # Bandit
python scripts/verify_imports.py
```

workflowهای `.github/workflows/` شامل CI روی Python 3.10/3.11/3.12، اجرای ربات بله،
بنچمارک مدل و بررسی کیفیت تحلیل هستند. مدل محلی هوش مصنوعی از طریق `MODEL_NAME` قابل تنظیم است.

## ساختار مهم

- `EntekhabVahedBot.py` — هندلرها، تحلیل مدل‌محور و polling ربات
- `src/amoozesh_bot/bale.py` — لایه‌ی `AsyncBaleClient` و تبدیل آپدیت‌های بله
- `src/amoozesh_bot/config.py` — تنظیمات `BALE_BOT_TOKEN` و مدل
- `retrieval.py`، `fallback.py`، `deep.py`، `llm.py` — بازیابی و پاسخ/تحلیل
- `reactions.py` — منطق واکنش
- `courses.xlsx`، `professors.txt`، `knowledge_base.txt`، `curriculum.pdf` — داده‌ها
- `tests/`، `eval/golden.json` — تست‌ها و مجموعه‌ی ارزیابی
