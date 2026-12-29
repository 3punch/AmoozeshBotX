from __future__ import annotations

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
