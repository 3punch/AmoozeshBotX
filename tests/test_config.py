"""تست‌های واحد ماژول تنظیمات (config)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from amoozesh_bot.config import BotSettings, load_settings


def test_default_settings_load(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    settings = load_settings()
    assert isinstance(settings, BotSettings)
    assert settings.bale.token == "123:abc"
    assert settings.retrieval.max_context_chars == 4000
    assert settings.runtime.model_only is True


def test_missing_token_raises(monkeypatch):
    monkeypatch.delenv("BALE_BOT_TOKEN", raising=False)
    with pytest.raises(ValidationError):
        load_settings()


def test_default_model_is_fast_local(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("MODEL_NAME", raising=False)

    assert load_settings().llm.model_name == "gemma3:4b"


def test_llm_host_trailing_slash_stripped(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434/")
    settings = load_settings()
    assert settings.llm.ollama_host == "http://127.0.0.1:11434"


def test_blank_token_is_rejected(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "   ")
    with pytest.raises(ValidationError):
        load_settings()


def test_runtime_tuning_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("BALE_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("MAX_PROF_BLOCK_CHARS", "700")
    monkeypatch.setenv("PENDING_TTL", "120")
    monkeypatch.setenv("PENDING_MAX", "50")
    monkeypatch.setenv("MODEL_ONLY", "0")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = load_settings()

    assert settings.retrieval.max_prof_block_chars == 700
    assert settings.runtime.pending_ttl == 120
    assert settings.runtime.pending_max == 50
    assert settings.runtime.model_only is False
    assert settings.log_level == "DEBUG"
