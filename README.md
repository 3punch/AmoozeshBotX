# AmoozeshBotX

ربات فارسی **بله** برای انتخاب واحد و مرور تجربه‌های دانشجویان درباره‌ی استادها.
این پروژه نسخه‌ی Bale از ریپوی `Amoozesh-Bot` است؛ منطق بازیابی داده، پاسخ قطعی،
سهمیه، تحلیل مدل و تست‌ها حفظ شده و لایه‌ی پیام‌رسان با `baleRobot` پیاده شده است.

## قابلیت‌ها

- پاسخ سریع و داده‌محور از `courses.xlsx`، `professors.txt` و `knowledge_base.txt`،
  بدون نیاز به صدا زدن مدل.
- دستور `/deep <پرسش>` و دکمه‌ی تحلیل برای اجرای مدل محلی **Gemma 3** با Ollama.
- دستور `/api <پرسش>` و API ابری اختیاری؛ بدون کلید ابری، تمام تحلیل‌ها محلی می‌مانند.
- سهمیه‌ی روزانه: ۳ تحلیل محلی و ۱ تحلیل API برای هر کاربر، با ذخیره‌ی محلی و پشتیبان
  روی شاخه‌ی `bot-state` در GitHub.
- صفحه‌کلید پاسخ و دکمه‌های inline بله، شکستن پیام‌های بلند، retry در polling و
  پیام جایگزین در خطاها.
- داده‌ها و مجموعه‌ی طلایی ارزیابی در همان پروژه نگه‌داری می‌شوند.

## پیش‌نیازها

- Python 3.10 یا جدیدتر
- برای تحلیل مدل: [Ollama](https://ollama.com/) و مدل `gemma3:4b`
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
# فقط برای حالت تحلیل مدل:
ollama serve
ollama pull gemma3:4b
python EntekhabVahedBot.py
```

پاسخ سریع حتی بدون Ollama هم کار می‌کند؛ نبود مدل فقط دکمه‌ی تحلیل را غیرفعال می‌کند.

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
make lint                 # Ruff
make type-check           # MyPy روی بسته
make sec                  # Bandit
python scripts/verify_imports.py
```

workflowهای `.github/workflows/` شامل CI روی Python 3.10/3.11/3.12، اجرای ربات بله،
بنچمارک مدل و بررسی کیفیت تحلیل هستند. مدل پیش‌فرض در همه‌ی مسیرها `gemma3:4b` است.

## ساختار مهم

- `EntekhabVahedBot.py` — هندلرها، دکمه‌ها، سهمیه و polling ربات
- `src/amoozesh_bot/bale.py` — لایه‌ی `AsyncBaleClient` و تبدیل آپدیت‌های بله
- `src/amoozesh_bot/config.py` — تنظیمات `BALE_BOT_TOKEN` و مدل
- `retrieval.py`، `fallback.py`، `deep.py`، `llm.py` — بازیابی و پاسخ/تحلیل
- `quota.py`، `reactions.py` — سهمیه و منطق واکنش
- `courses.xlsx`، `professors.txt`، `knowledge_base.txt`، `curriculum.pdf` — داده‌ها
- `tests/`، `eval/golden.json` — تست‌ها و مجموعه‌ی ارزیابی
