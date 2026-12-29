from __future__ import annotations

import llm
import requests


class _Response:
    def __init__(self, error: requests.RequestException | None = None) -> None:
        self.error = error

    def raise_for_status(self) -> None:
        if self.error is not None:
            raise self.error


def test_preload_rejects_http_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        llm.requests,
        "post",
        lambda *args, **kwargs: _Response(requests.HTTPError("server error")),
    )

    assert llm.preload() is False


def test_preload_accepts_successful_response(monkeypatch) -> None:
    monkeypatch.setattr(llm.requests, "post", lambda *args, **kwargs: _Response())

    assert llm.preload() is True
