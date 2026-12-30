# AmoozeshBotX

ربات فارسی **بله** برای انتخاب واحد و مرور تجربه‌های دانشجویان درباره‌ی استادها.
این پروژه نسخه‌ی Bale از ریپوی `Amoozesh-Bot` است؛ بازیابی داده، تحلیل مدل و
retryهای polling حفظ شده و لایه‌ی پیام‌رسان با `baleRobot` پیاده شده است.

## قابلیت‌ها

- **هر پیام به‌طور خودکار با مدل هوش مصنوعی تحلیل می‌شود.** کاربر هیچ گزینه‌ای نمی‌بیند:
  نه دکمه‌ی «تحلیل دقیق تر»، نه «تحلیل با API»، نه `/deep` یا `/api` و نه «لغو».
- پاسخ نهایی = تحلیل مدل + داده‌ی قطعی (نتیجه‌ی محاسبه‌شده از ارزیابی‌ها) + جمع‌بندی عددی؛
  اگر مدل در دسترس نباشد، همان پاسخ داده‌محور می‌رسد تا کاربر بی‌پاسخ نماند.
- موتور تحلیل خودکار انتخاب می‌شود: اگر کلید API ابری تنظیم شده باشد از همان سرویس،
  وگرنه از Ollama محلی. هیچ کلیدی لازم نیست.
- واکنش ایموجی بله روی پرسش استادها، هم‌راستا با نظرهای آرشیو (فقط ایموجی‌های مجاز بله).
- پاسخ صوتی (ویس): دکمه‌ی «🔊 پاسخ صوتی» در منوی چت خصوصی (همراه هر پاسخ) یا دستور
  `/voice` روشن/خاموش می‌شود (edge-tts با صدای فارسی؛ با ffmpeg به OGG/Opus و بدون آن
  به MP3 فرستاده می‌شود).
- شکستن پیام‌های بلند، retry در polling و پیام جایگزین در خطاها.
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

تحلیل خودکار پیش‌فرض روشن است (`AI_ANALYSIS=1`). اگر `API_KEY` (و
`ENABLE_CLOUD_API=1`) تنظیم شود، تحلیل از سرویس ابری سازگار با OpenAI می‌رود؛
وگرنه ربات سراغ Ollama محلی می‌رود. نبود هیچ مدلی polling را متوقف نمی‌کند و پاسخ
داده‌محور همچنان می‌رسد. `AI_ANALYSIS=0` فقط برای عیب‌یابی است.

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

## به‌روزرسانی دیتا و تقطیر آفلاین

برای اضافه‌کردن اکسپورت تازه‌ی چت تلگرام به شناسنامه‌های استادها:

```bash
python update_data.py --export "C:/path/to/result.json" [--extra result1.json]
# سپس با یک مدل محلی قوی (پیش‌فرض qwen3.5:4b)، یک‌باره و خارج از مسیر کاربر:
OLLAMA_HOST=http://127.0.0.1:11434 MODEL_NAME=qwen3.5:4b python distill.py
```

`update_data.py` شناسنامه‌های فعلی را کامل حفظ می‌کند و فقط نظرهای تازه،
غیرتکراری و فیلترشده را اضافه می‌کند. خروجی `distilled_professors.json`
خلاصه‌ی ساختاریافته‌ی ۳۸ استاد است که به مدل‌های کوچک (مثلاً `gemma3:2b`)
اجازه می‌دهد بدون خواندن متن خام چندهزار کاراکتری، پاسخ دقیق بدهد.
فایل `professors_candidates.json` میانجی است و در `.gitignore` قرار دارد.

### LoRA اختیاری (تقویت قالب و وفاداری مدل کوچک)

اگر بخواهید مدل ۲B علاوه بر RAG، «شکل پاسخ» را هم یاد بگیرد:

```bash
python build_lora_dataset.py       # ۱۴۱ نمونهٔ مستند (فقط از دادهٔ تقطیرشده و جدول دروس)
python train_lora.py               # QLoRA/LoRA روی google/gemma-3-2b-it (HF_TOKEN لازم است)
```

همهٔ پاسخ‌ها از `deep.verify_analysis_text` عبور می‌کنند تا ساعت/سال/امتیاز
ساختگی وارد دیتاست نشود. LoRA **جایگزین RAG نیست**؛ حقایق هر ترم باید از
`distilled_professors.json` و جدول دروس بیایند. وزن adapterها در `.gitignore` است.

## تست و CI

```bash
make test                 # pytest با پوشش کد
python tests/test_offline.py  # قراردادهای آفلاین و مدل جعلی
python -m pytest tests/test_message_flow.py  # تحلیل خودکار، واکنش و restart مداوم polling
python -m pytest tests/test_voice.py         # پاسخ صوتی (ویس)
make lint                 # Ruff
make type-check           # MyPy روی بسته
make sec                  # Bandit
python scripts/verify_imports.py
```

workflowهای `.github/workflows/` شامل CI روی Python 3.10/3.11/3.12، اجرای ربات بله،
بنچمارک مدل و بررسی کیفیت تحلیل هستند. مدل محلی هوش مصنوعی از طریق `MODEL_NAME` قابل تنظیم است.

> نکته‌ی سرعت: تحلیل خودکار روی هر پیام اجرا می‌شود. با کلید ابری (`API_KEY` +
> `ENABLE_CLOUD_API=1`) پاسخ در چند ثانیه می‌آید؛ مدل محلی روی CPU می‌تواند خیلی
> کندتر باشد. اگر مدل پاسخ ندهد یا کند باشد، پاسخ داده‌محور همیشه می‌رسد.

## ساختار مهم

- `EntekhabVahedBot.py` — هندلرها، تحلیل خودکار مدل، منوی ویس و polling ربات
- `src/amoozesh_bot/bale.py` — لایه‌ی `AsyncBaleClient`، ارسال ویس و واکنش‌های بله
- `src/amoozesh_bot/config.py` — تنظیمات `BALE_BOT_TOKEN` و سرویس‌ها
- `retrieval.py`، `fallback.py`، `deep.py`، `api_llm.py` — بازیابی و پاسخ/تحلیل
- `voice.py` — تبدیل پاسخ به ویس فارسی با edge-tts
- `reactions.py` — منطق واکنش
- `courses.xlsx`، `professors.txt`، `knowledge_base.txt`، `curriculum.pdf` — داده‌ها
- `tests/`، `eval/golden.json` — تست‌ها و مجموعه‌ی ارزیابی
