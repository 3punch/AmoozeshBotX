"""راه‌اندازی لایه‌ی بله با استفاده از ``baleRobot``."""

from __future__ import annotations

import importlib
import logging
import sys
import time
from typing import Any

from amoozesh_bot.bale import BaleApplication, BaleContext, UpdateWrapper
from amoozesh_bot.config import BotSettings, load_settings
from amoozesh_bot.logging_config import setup_logging
from amoozesh_bot.retrieval import DataStore

log = logging.getLogger("amoozeshbot")


class AmoozeshBot:
    """بارگذاری تنظیمات/داده و اجرای polling بله.

    منطق پاسخ‌دهی در اسکریپت اجرایی ``EntekhabVahedBot.py`` نگه داشته شده است.
    این کلاس یک facade برای کسانی است که از نقطه‌ی ورود بسته استفاده می‌کنند و
    همان هندلرها را به ``BaleApplication`` متصل می‌کند.
    """

    def __init__(self, settings: BotSettings | None = None) -> None:
        self.settings = settings or load_settings()
        setup_logging(level=self.settings.log_level, json_logs=False)
        self.store: DataStore | None = None
        self.app: BaleApplication | None = None

    def initialize(self) -> None:
        """داده‌ها و برنامه‌ی بله را یک‌بار آماده می‌کند."""
        if self.app is not None:
            return

        log.info("در حال بارگذاری پیکربندی و داده‌ها…")
        self.store = DataStore(str(self.settings.data_dir))
        for message in self.store.log:
            if message.startswith("هشدار:"):
                log.warning("%s", message)
            else:
                log.debug("%s", message)
        log.info(
            "داده‌ها بارگذاری شد: %d استاد، %d درس",
            len(self.store.professors),
            len(self.store.courses) if self.store.courses is not None else 0,
        )
        self.app = BaleApplication(
            self.settings.bale.token,
            handler=self._handle_update,
            error_handler=self._handle_error,
            on_startup=self._on_startup,
        )
        log.info("Application بله ساخته شد.")

    async def _runtime(self) -> Any:
        """وارد کردن هندلرهای اجرایی فقط هنگام اجرا (بدون چرخه‌ی import)."""
        runtime = importlib.import_module("EntekhabVahedBot")
        # تنظیمات package باید همان مسیر اجرایی اسکریپت را هم کنترل کند.
        runtime_values = {
            "STORE": self.store,
            "RUN_DURATION_MINUTES": self.settings.runtime.run_duration_minutes,
            "MODEL_SUMMARY": self.settings.runtime.model_summary,
            "MODEL_ONLY": self.settings.runtime.model_only,
            "DEEP_ENABLED": self.settings.runtime.deep_enabled,
            "PENDING_TTL": self.settings.runtime.pending_ttl,
            "PENDING_MAX": self.settings.runtime.pending_max,
        }
        for name, value in runtime_values.items():
            setattr(runtime, name, value)
        return runtime

    async def _handle_update(self, update: UpdateWrapper, context: BaleContext) -> None:
        runtime = await self._runtime()
        await runtime.dispatch_update(update, context)

    async def _handle_error(self, update: UpdateWrapper | None, context: BaleContext) -> None:
        runtime = await self._runtime()
        await runtime.on_error(update, context)

    async def _on_startup(self, app: BaleApplication) -> None:
        runtime = await self._runtime()
        await runtime.on_startup(app)

    def run(self) -> None:
        """اجرای polling بله؛ پیام‌های زمان خاموشی دور ریخته نمی‌شوند."""
        self.initialize()
        if self.app is None:  # دفاع در برابر تغییر lifecycle آینده
            raise RuntimeError("Application بله ساخته نشد")
        log.info("ربات بله در حال اجرا است (polling).")
        while True:
            try:
                self.app.run_polling(drop_pending_updates=False)
            except KeyboardInterrupt:
                raise
            except Exception:
                if getattr(self.app, "stop_requested", False):
                    log.info("ربات بله تمیز متوقف شد.")
                    return
                log.exception("polling بله قطع شد؛ دوباره تلاش می‌شود.")
                time.sleep(5)
                continue
            if getattr(self.app, "stop_requested", True):
                log.info("ربات بله تمیز متوقف شد.")
                return
            log.warning("polling بله بدون توقف عمدی تمام شد؛ دوباره راه‌اندازی می‌شود.")
            time.sleep(2)


def main() -> None:
    """نقطه‌ی ورود بسته؛ event loop توسط لایه‌ی بله مدیریت می‌شود."""
    bot = AmoozeshBot()
    try:
        bot.run()
    except KeyboardInterrupt:
        log.info("ربات بله به درخواست کاربر متوقف شد.")
    except Exception:
        log.exception("اجرای ربات بله با خطا متوقف شد.")
        sys.exit(1)


if __name__ == "__main__":
    main()
