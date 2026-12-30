"""Construction of the chat models. No request is sent."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai import NativeOutput

from runic.rag.core.config import RagSettings
from runic.rag.core.exceptions import ConfigError
from runic.rag.core.llm import build_chat_model, output_form
from runic_anthropic import AnthropicSettings
from tests.runic.rag.settings_helpers import grouped

pytestmark = pytest.mark.usefixtures("clean_rag_env")


def _settings(**values: Any) -> RagSettings:
    return RagSettings(_env_file=None, **grouped(**values))


def test_anthropic_uses_its_own_model_class(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("anthropic")
    from pydantic_ai.models.anthropic import AnthropicModel

    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    settings = _settings(llm_provider="anthropic", llm_model="claude-haiku-5-5")
    model = build_chat_model(settings)
    assert isinstance(model, AnthropicModel)
    assert model.model_name == "claude-haiku-5-5"


def test_anthropic_uses_the_address_of_its_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("anthropic")
    monkeypatch.setenv("RUNIC_ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("RUNIC_ANTHROPIC_BASE_URL", "https://gateway.example.com")

    model = build_chat_model(_settings(llm_provider="anthropic"))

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


def test_the_key_is_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RUNIC_ANTHROPIC_API_KEY", "very-secret")
    assert "very-secret" not in repr(AnthropicSettings())


def test_ollama_needs_no_key_and_is_asked_for_a_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RUNIC_OLLAMA_BASE_URL", "http://box:1/v1")
    settings = RagSettings(llm={"provider": "ollama", "model": "qwen3"})

    model = build_chat_model(settings)

    assert (model.model_name, model.base_url) == ("qwen3", "http://box:1/v1/")
    assert isinstance(output_form(settings, dict), NativeOutput)
    assert output_form(settings, str) is str


def test_openai_without_a_key_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        build_chat_model(_settings(llm_provider="openai"))
