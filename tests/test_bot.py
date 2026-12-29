from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from amoozesh_bot.bot import AmoozeshBot


class FakeApplication:
    def __init__(self, token: str, **kwargs: Any) -> None:
        self.token = token
        self.kwargs = kwargs
        self.poll_calls: list[dict[str, Any]] = []

    def run_polling(self, **kwargs: Any) -> None:
        self.poll_calls.append(kwargs)


def test_bot_uses_bale_polling_lifecycle(monkeypatch, settings) -> None:
    datastore_calls: list[Any] = []
    store = SimpleNamespace(professors=[], courses=None, log=[])
    applications: list[FakeApplication] = []

    def application_factory(token: str, **kwargs: Any) -> FakeApplication:
        app = FakeApplication(token, **kwargs)
        applications.append(app)
        return app

    monkeypatch.setattr("amoozesh_bot.bot.setup_logging", lambda **kwargs: None)
    monkeypatch.setattr("amoozesh_bot.bot.BaleApplication", application_factory)
    monkeypatch.setattr(
        "amoozesh_bot.bot.DataStore",
        lambda path: datastore_calls.append(path) or store,
    )

    bot = AmoozeshBot(settings)
    bot.run()
    bot.run()

    assert len(applications) == 1
    assert applications[0].token == settings.bale.token
    assert len(datastore_calls) == 1
    assert applications[0].poll_calls == [
        {"drop_pending_updates": False},
        {"drop_pending_updates": False},
    ]
    assert callable(applications[0].kwargs["handler"])
    assert callable(applications[0].kwargs["error_handler"])


def test_bot_restarts_unexpected_polling_exit(monkeypatch, settings) -> None:
    class RestartingApplication(FakeApplication):
        def __init__(self, token: str) -> None:
            super().__init__(token)
            self.stop_requested = False

        def run_polling(self, **kwargs: Any) -> None:
            super().run_polling(**kwargs)
            self.stop_requested = len(self.poll_calls) > 1

    monkeypatch.setattr("amoozesh_bot.bot.time.sleep", lambda _seconds: None)
    bot = AmoozeshBot(settings)
    app = RestartingApplication(settings.bale.token)
    bot.app = app

    bot.run()

    assert len(app.poll_calls) == 2
    assert app.stop_requested is True


def test_runtime_settings_are_applied_to_script(monkeypatch, settings) -> None:
    runtime = SimpleNamespace()
    monkeypatch.setattr("amoozesh_bot.bot.setup_logging", lambda **kwargs: None)
    monkeypatch.setattr("amoozesh_bot.bot.importlib.import_module", lambda _name: runtime)
    settings.runtime.run_duration_minutes = 2.5
    settings.runtime.model_summary = True
    settings.runtime.model_only = False
    settings.runtime.deep_enabled = False
    settings.runtime.pending_ttl = 123
    settings.runtime.pending_max = 45
    bot = AmoozeshBot(settings)
    store = SimpleNamespace()
    bot.store = store

    asyncio.run(bot._runtime())

    assert runtime.STORE is store
    assert runtime.RUN_DURATION_MINUTES == 2.5
    assert runtime.MODEL_SUMMARY is True
    assert runtime.MODEL_ONLY is False
    assert runtime.DEEP_ENABLED is False
    assert runtime.PENDING_TTL == 123
    assert runtime.PENDING_MAX == 45
