"""One generic setting for models, one for the database, built on appkit-commons."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from appkit_commons.configuration.base import BaseConfig
from appkit_commons.registry import service_registry

from runic.rag.core.config import (
    DatabaseSettings,
    EmbeddingSettings,
    LLMSettings,
    ModelSettings,
    RagSettings,
    load_settings,
    reveal_secret,
)
from runic.rag.core.exceptions import ConfigError

pytestmark = pytest.mark.usefixtures("clean_rag_env")


def test_the_models_and_the_database_are_generic() -> None:
    settings = RagSettings()

    assert isinstance(settings, BaseConfig)
    assert isinstance(settings.llm, ModelSettings)
    assert isinstance(settings.embedding, ModelSettings)
    assert isinstance(settings.database, DatabaseSettings)
    assert (settings.llm.model, settings.embedding.dim) == ("gpt-5.4-nano", 1536)


@pytest.mark.parametrize(
    ("variable", "value", "read"),
    [
        ("RUNIC_RAG_LLM__MODEL", "m", lambda s: s.llm.model),
        ("RUNIC_RAG_LLM__BASE_URL", "http://x", lambda s: s.llm.base_url),
        ("RUNIC_RAG_EMBEDDING__BATCH_SIZE", "7", lambda s: s.embedding.batch_size),
        ("RUNIC_RAG_DATABASE__GRAPH", "g", lambda s: s.database.graph),
        ("RUNIC_RAG_CHUNKING__SIZE", "9", lambda s: s.chunking.size),
        ("RUNIC_RAG_EXTRACTOR__ENABLED", "no", lambda s: s.extractor.enabled),
        ("RUNIC_RAG_FIGURES__DESCRIBE", "True", lambda s: s.figures.describe),
        ("RUNIC_RAG_RESOLUTION__THRESHOLD", "0.5", lambda s: s.resolution.threshold),
        ("RUNIC_RAG_LIMITS__MAX_TOKENS", "4", lambda s: s.limits.max_tokens),
        ("RUNIC_RAG_RETRIEVAL__TOP_K", "6", lambda s: s.retrieval.top_k),
        ("RUNIC_RAG_CACHE_DIR", "c", lambda s: s.cache_dir),
    ],
)
@pytest.mark.parametrize("in_file", [False, True])
def test_a_variable_reaches_its_field(  # noqa: PLR0917 - parametrized
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    value: str,
    read: Any,
    in_file: bool,
) -> None:
    if in_file:
        file = tmp_path / ".env"
        file.write_text(f"{variable}={value}\n", encoding="utf-8")
        settings = RagSettings(_env_file=file)
    else:
        monkeypatch.setenv(variable, value)
        settings = RagSettings()

    assert str(read(settings)) == {"no": "False"}.get(value, value)


@pytest.mark.parametrize(
    ("provider", "variable"),
    [("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY")],
)
def test_the_key_of_the_provider_is_the_default(
    monkeypatch: pytest.MonkeyPatch, provider: str, variable: str
) -> None:
    monkeypatch.setenv(variable, "from-provider")

    assert (
        reveal_secret(LLMSettings.model_validate({"provider": provider}).api_key)
        == "from-provider"
    )
    given = LLMSettings.model_validate({"provider": provider, "api_key": "given"})
    assert reveal_secret(given.api_key) == "given"


def test_ollama_reads_its_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:1/v1")

    assert EmbeddingSettings(provider="ollama").base_url == "http://ollama:1/v1"
    assert EmbeddingSettings().base_url is None


def test_a_given_value_is_merged_with_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RUNIC_RAG_DATABASE__HOST", "graph.internal")

    database = RagSettings(database={"graph": "mine"}).database

    assert (database.host, database.graph) == ("graph.internal", "mine")


def test_a_given_embedding_object_is_not_changed_for_claude() -> None:
    embedding = EmbeddingSettings()

    settings = RagSettings(llm={"provider": "anthropic"}, embedding=embedding)

    assert settings.embedding.provider == "sentence-transformers"
    assert embedding.provider == "openai"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("llm_provider", r"llm\.provider"),
        ("openai_api_key", r"llm\.api_key"),
        ("falkordb_graph", r"database\.graph"),
        ("backend", r"database\.backend"),
        ("top_k", r"retrieval\.top_k"),
    ],
)
def test_an_old_name_is_refused_with_its_new_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str
) -> None:
    changes: dict[str, Any] = {old: "x"}
    file = tmp_path / ".env"
    file.write_text(f"RUNIC_RAG_{old.upper()}=x\n", encoding="utf-8")

    with pytest.raises(ConfigError, match=new):
        RagSettings(**changes)
    with pytest.raises(ConfigError, match=new):
        RagSettings().model_copy(update=changes)
    with pytest.raises(ConfigError, match=new):
        RagSettings(_env_file=file)
    monkeypatch.setenv(f"RUNIC_RAG_{old.upper()}", "x")
    with pytest.raises(ConfigError, match=new):
        RagSettings()


def test_variables_of_other_programs_are_left_alone(tmp_path: Path) -> None:
    file = tmp_path / ".env"
    file.write_text("BACKEND=x\nNEO4J_URI=y\nTOP_K=1\n", encoding="utf-8")

    assert RagSettings(_env_file=file).database.backend == "falkordb"


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            {},
            {"host": "localhost", "port": 6379, "graph": "runic_rag"},
        ),
        (
            {"username": "u", "password": "pw"},
            {
                "host": "localhost",
                "port": 6379,
                "graph": "runic_rag",
                "username": "u",
                "password": "pw",
            },
        ),
        (
            {"backend": "neo4j", "uri": "bolt+s://db:7000", "password": "pw"},
            {
                "host": "db",
                "port": 7000,
                "database": "neo4j",
                "username": "",
                "password": "pw",
                "encrypted": True,
            },
        ),
        (
            {"backend": "age", "host": "pg", "database": "d", "graph": "g"},
            {
                "host": "pg",
                "port": 5432,
                "database": "d",
                "graph": "g",
                "username": "postgres",
                "password": "",
            },
        ),
        (
            {"backend": "neptune"},
            {"endpoint": "", "port": 8182, "use_iam_auth": True, "region": None},
        ),
        (
            {"backend": "neptune_analytics", "graph": "g-1", "region": "r"},
            {"graph_id": "g-1", "region": "r"},
        ),
    ],
)
def test_the_database_says_how_to_connect(
    given: dict[str, Any], expected: dict[str, Any]
) -> None:
    assert DatabaseSettings(**given).connection() == expected


@pytest.mark.parametrize(
    ("host", "encrypted"),
    [
        (None, False),
        ("localhost", False),
        ("LOCALHOST", False),
        ("127.0.0.1", False),
        ("::1", False),
        ("db.example.com", True),
    ],
)
def test_a_neo4j_host_on_another_computer_needs_tls(
    host: str | None, encrypted: bool
) -> None:
    connection = DatabaseSettings(backend="neo4j", host=host).connection()

    assert connection["encrypted"] is encrypted


@pytest.mark.parametrize(
    ("backend", "uri"),
    [
        ("arcadedb", "bolt+s://db.example.com:7687"),
        ("arcadedb", "NEO4J+SSC://db.example.com"),
        ("falkordb", "rediss://db.example.com:6379"),
        ("falkordb", "falkors://db.example.com:6379"),
        ("age", "postgresql://db.example.com/postgres?sslmode=require"),
    ],
)
def test_an_address_never_loses_its_tls_in_silence(backend: Any, uri: str) -> None:
    settings = DatabaseSettings(backend=backend, uri=uri, password="pw-1")
    with pytest.raises(ConfigError, match="TLS") as error:
        settings.connection()
    assert "pw-1" not in str(error.value)


@pytest.mark.parametrize(
    ("backend", "uri"),
    [
        ("arcadedb", "bolt://db"),
        ("falkordb", "redis://db"),
        ("falkordb", "db"),
        ("age", "postgresql://db/postgres"),
    ],
)
def test_an_address_without_tls_is_accepted(backend: Any, uri: str) -> None:
    connection = DatabaseSettings(backend=backend, uri=uri).connection()
    assert connection["host"] == "db"


def test_a_host_of_memgraph_connects_without_tls() -> None:
    connection = DatabaseSettings(backend="memgraph", host="db.internal").connection()

    assert connection["encrypted"] is False


@pytest.mark.parametrize(
    ("given", "port"),
    [
        ({"backend": "neptune", "uri": "bolt://n.example.com"}, 8182),
        ({"backend": "falkordb", "uri": "redis://db"}, 6379),
        ({"backend": "neo4j", "uri": "bolt://db"}, 7687),
        ({"backend": "neo4j", "uri": "bolt://db", "port": 7999}, 7999),
        ({"backend": "neo4j", "uri": "bolt://db:7000", "port": 7999}, 7000),
    ],
)
def test_an_address_without_a_port_takes_the_one_of_the_settings(
    given: dict[str, Any], port: int
) -> None:
    assert DatabaseSettings(**given).address()[1] == port


@pytest.mark.parametrize(
    "old", ["openai_api_key", "openai_base_url", "ollama_base_url"]
)
def test_an_old_name_of_both_models_is_refused_with_both_places(
    monkeypatch: pytest.MonkeyPatch, old: str
) -> None:
    field = old.partition("_")[2]
    monkeypatch.setenv(f"RUNIC_RAG_{old.upper()}", "x")

    with pytest.raises(ConfigError) as error:
        RagSettings()

    for group in ("llm", "embedding"):
        assert f"{group}.{field}" in str(error.value)
        assert f"RUNIC_RAG_{group.upper()}__{field.upper()}" in str(error.value)


def test_each_of_several_env_files_is_read_and_checked(tmp_path: Path) -> None:
    first, second = tmp_path / ".env", tmp_path / ".env.local"
    first.write_text("RUNIC_RAG_LLM__MODEL=a\n", encoding="utf-8")
    second.write_text("RUNIC_RAG_LLM__MODEL=b\n", encoding="utf-8")

    assert RagSettings(_env_file=(first, second)).llm.model == "b"

    second.write_text("RUNIC_RAG_TOP_K=3\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"retrieval\.top_k"):
        RagSettings(_env_file=(first, second))


def test_an_application_can_hold_the_settings_as_a_section() -> None:
    class AppConfig(BaseConfig):
        rag: RagSettings

    app = AppConfig(rag={"database": {"graph": "app"}})
    saved = service_registry().snapshot()
    service_registry().register(app.rag)
    try:
        assert load_settings() is app.rag
    finally:
        service_registry().restore(saved)
