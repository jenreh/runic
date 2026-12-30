"""Construction of the chat models. No request is sent."""

from __future__ import annotations

from typing import Any

import pytest

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.llm import build_chat_model
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.usefixtures("clean_rag_env")


def _settings(**values: Any) -> RagSettings:
    return RagSettings(_env_file=None, **grouped(**values))


def test_anthropic_uses_its_own_model_class(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("anthropic")
    from pydantic_ai.models.anthropic import AnthropicModel

    settings = _settings(
        llm_provider="anthropic", llm_model="claude-haiku-5-5", anthropic_api_key="k"
    )
    model = build_chat_model(settings)
    assert isinstance(model, AnthropicModel)
    assert model.model_name == "claude-haiku-5-5"


def test_anthropic_uses_the_address_of_the_settings() -> None:
    pytest.importorskip("anthropic")
    llm = {
        "provider": "anthropic",
        "api_key": "k",
        "base_url": "https://gateway.example.com",
    }

    model = build_chat_model(RagSettings(llm=llm))

    assert model.base_url == "https://gateway.example.com"


def test_anthropic_has_a_model_of_its_own_as_default() -> None:
    assert _settings(llm_provider="anthropic").llm.model == "claude-haiku-5-5"
    assert _settings(llm_provider="openai").llm.model == "gpt-5.4-nano"
    named = _settings(llm_provider="anthropic", llm_model="claude-sonnet-5-6")
    assert named.llm.model == "claude-sonnet-5-6"


def test_a_missing_key_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        build_chat_model(_settings(llm_provider="anthropic"))


def test_the_key_is_never_shown() -> None:
    settings = _settings(llm_provider="anthropic", anthropic_api_key="very-secret")
    assert "very-secret" not in repr(settings)
