"""The generator: one ontology file in, a package for the graph and ingestion out."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from runic.migrate.adapters.falkordb import FalkorDBAdapter
from runic.migrate.context import Runic
from runic.ogm import Session, select
from runic.rag import cli
from runic.rag.core.config import RagSettings
from runic.rag.core.domain import (
    Answer,
    Block,
    ExtractedEntity,
    ExtractedRelation,
    Extraction,
    ParsedDocument,
    RetrievalContext,
)
from runic.rag.core.exceptions import OntologyError
from runic.rag.extraction.ontology_extractor import output_model
from runic.rag.ontology.file import load_ontology
from runic.rag.ontology.generate import generate, index_specs, outdated
from runic.rag.ontology.ontology import Ontology
from tests._backends import rag_connection
from tests.runic.rag.fakes import FakeEmbedder, FakeExtractor

FILE = Path(__file__).parent / "data" / "pump-station.ontology.yaml"


def _changed(tmp_path: Path, change: Any) -> Path:
    data = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "changed.ontology.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The generated package, imported under a name that no other test uses."""
    name = f"generated_{tmp_path.name.replace('-', '_')}"
    generate(FILE, tmp_path / name)
    monkeypatch.syspath_prepend(str(tmp_path))
    yield importlib.import_module(name)
    for module in [m for m in sys.modules if m.partition(".")[0] == name]:
        del sys.modules[module]


# ── Files ───────────────────────────────────────────────────────────────────


def test_it_writes_a_package_that_compiles(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    written = generate(FILE, target)
    names = {path.relative_to(target).as_posix() for path in written}
    (migration,) = (target / "versions").glob("*.py")
    assert names == {
        "__init__.py",
        "custom.py",
        "extraction.py",
        "models.py",
        "ontology.lock.json",
        "ontology.yaml",
        "pipeline.py",
        f"versions/{migration.name}",
    }
    for path in target.rglob("*.py"):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_a_second_run_changes_nothing(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    generate(FILE, target)
    assert outdated(FILE, target) == []
    assert generate(FILE, target) == []


def test_the_code_of_the_project_is_never_overwritten(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    generate(FILE, target)
    (target / "custom.py").write_text("# mine\n", encoding="utf-8")
    generate(FILE, target)
    assert (target / "custom.py").read_text(encoding="utf-8") == "# mine\n"
    assert outdated(FILE, target) == []


def test_a_change_by_hand_is_reported(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    generate(FILE, target)
    with (target / "models.py").open("a", encoding="utf-8") as file:
        file.write("# by hand\n")
    assert outdated(FILE, target) == ["models.py"]


def test_the_target_must_be_a_package_name(tmp_path: Path) -> None:
    with pytest.raises(OntologyError, match="pump-station"):
        generate(FILE, tmp_path / "pump-station")


def test_text_of_the_file_never_becomes_code(tmp_path: Path) -> None:
    bad = '"""\nimport os\nos.abort()\n"""\\'

    def change(data: dict[str, Any]) -> None:
        for item in [*data["types"], *data["relations"]]:
            item["definition"] = bad
        data["types"][0]["attributes"][2]["unit"] = "bar\nimport os"
        data["types"][0]["examples"] = [bad]

    target = tmp_path / "pumps"
    generate(_changed(tmp_path, change), target)
    code = "import pumps.models, pumps.extraction, pumps.pipeline"
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True)  # noqa: S603


# ── Migrations ──────────────────────────────────────────────────────────────


def _scripts(target: Path) -> list[Path]:
    return sorted((target / "versions").glob("*.py"))


def test_another_definition_needs_no_new_migration(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    generate(FILE, target)
    before = _scripts(target)
    changed = _changed(tmp_path, lambda d: d["types"][0].update(definition="New."))
    assert "models.py" in outdated(changed, target)
    generate(changed, target)
    assert _scripts(target) == before
    assert outdated(changed, target) == []


def test_a_new_index_gets_a_migration_after_the_last_one(tmp_path: Path) -> None:
    target = tmp_path / "pumps"
    generate(FILE, target)
    first = json.loads((target / "ontology.lock.json").read_text(encoding="utf-8"))
    changed = _changed(
        tmp_path,
        lambda d: d["metadata"].append(
            {"name": "site", "type": "text", "applies_to": ["document"]}
        ),
    )
    generate(changed, target)
    second = json.loads((target / "ontology.lock.json").read_text(encoding="utf-8"))
    (script,) = (target / "versions").glob(f"{second['revision']}_*.py")
    text = script.read_text(encoding="utf-8")
    assert f'down_revision = "{first["revision"]}"' in text
    assert text.count("op.create_range_index") == 1
    assert 'op.create_range_index("ContentDocument", "site")' in text
    assert len(_scripts(target)) == 2
    assert outdated(changed, target) == []


@pytest.mark.integration
def test_the_migrations_create_and_drop_the_indexes(
    tmp_path: Path, falkordb_graph: Any
) -> None:
    db, graph = falkordb_graph
    target = tmp_path / "pumps"
    generate(FILE, target)
    adapter = FalkorDBAdapter(db, graph)
    runic = Runic(adapter, target)
    runic.upgrade("head")
    spec = load_ontology(FILE)
    assert index_specs(spec) <= adapter.get_existing_specs()
    runic.downgrade("base")
    assert not index_specs(spec) & adapter.get_existing_specs()


# ── The generated code ──────────────────────────────────────────────────────


def test_the_model_gets_the_same_format_and_text_as_without_the_package(
    package: Any,
) -> None:
    spec = load_ontology(FILE)
    extraction = importlib.import_module(f"{package.__name__}.extraction")
    generated = extraction.Found.model_json_schema()
    assert generated == output_model(spec).model_json_schema()
    assert spec.card() == extraction.CARD


def test_the_classes_declare_the_same_indexes_as_without_the_package(
    package: Any,
) -> None:
    from runic.ogm.schema.index_manager import extract_declared_specs

    def specs(ontology: Ontology) -> set[Any]:
        return {s for m in ontology.schema_models() for s in extract_declared_specs(m)}

    assert specs(package.ONTOLOGY) == specs(Ontology.from_file(FILE))
    assert package.ONTOLOGY.entity_types() == Ontology.from_file(FILE).entity_types()


class _Echo:
    def synthesize(self, query: str, context: RetrievalContext) -> Answer:
        return Answer(text=query, context=context)


def _create(package: Any, driver: Any, tmp_path: Path) -> Any:
    def read(chunk: Any) -> Extraction:
        if "GB-7" not in chunk.text:
            return Extraction()
        return Extraction(
            entities=[
                ExtractedEntity(
                    name="GB-7",
                    type="Equipment",
                    quote="GB-7",
                    attributes={"max_pressure": "16 bar"},
                ),
                ExtractedEntity(name="shaft", type="Component", quote="shaft"),
            ],
            relations=[
                ExtractedRelation(
                    source="shaft",
                    target="GB-7",
                    rel_type="PART_OF",
                    quote="shaft",
                    attributes={"quantity": "2"},
                )
            ],
        )

    settings = RagSettings(
        embedding={"dim": 16, "api_key": "sk-test"},
        llm={"api_key": "sk-test"},
        cache_dir=str(tmp_path / "cache"),
        **rag_connection(driver),
    )
    rag = package.create(
        driver,
        settings=settings,
        embedder=FakeEmbedder(16),
        extractor=FakeExtractor(read),
        synthesizer=_Echo(),
    )
    rag.bootstrap_schema()
    rag.ingest_parsed(
        ParsedDocument(
            source="gb7.pdf",
            title="GB-7",
            metadata={"customer": "Acme"},
            blocks=[
                Block(text="GB-7 has a shaft.", page=1, headings=("1 Setup",)),
                Block(text="The oil is new.", page=2, headings=("2 Oil",)),
            ],
        )
    )
    return rag


@pytest.mark.integration
def test_the_package_ingests_and_answers(
    package: Any, graph_driver: Any, tmp_path: Path
) -> None:
    rag = _create(package, graph_driver, tmp_path)
    context = rag.query(
        "Is the oil new?", mode="chunks", only={"customer": "Acme"}
    ).context
    assert "The oil is new." in {chunk.text for chunk in context.chunks}


@pytest.mark.integration
@pytest.mark.requires_multi_label
def test_a_thing_leads_over_typed_classes_to_its_text(
    package: Any, graph_driver: Any, tmp_path: Path
) -> None:
    models = importlib.import_module(f"{package.__name__}.models")
    _create(package, graph_driver, tmp_path)
    with Session(graph_driver) as session:
        (shaft,) = session.scalars(select(models.Component))
        assert isinstance(shaft, models.Component)
        (machine,) = shaft.part_of
        assert isinstance(machine, models.Equipment)
        assert machine.max_pressure == 16.0
        (chunk,) = machine.chunks
        assert isinstance(chunk, models.Chunk)
        assert (chunk.customer, chunk.page) == ("Acme", 1)
        assert chunk.following.text == "The oil is new."
        (document,) = session.scalars(select(models.ContentDocument))
        section = min(document.sections, key=lambda s: s.seq)
        (element,) = section.elements
        assert isinstance(element, models.ContentElement)
        assert [c.id for c in element.chunks] == [chunk.id]
        assert isinstance(section.following.elements[0].chunks[0], models.Chunk)
        ((_, edge, _),) = session.all_with_edges(
            select(models.Component)
            .traverse(models.Component.part_of, to="m", edge="r")
            .return_nodes("n", "m")
            .return_edge("r")
        )
        assert isinstance(edge, models.PartOfEdge)
        assert (edge.quantity, edge.documents) == (2.0, ["gb7.pdf"])


@pytest.mark.integration
def test_the_project_names_what_a_document_is_about(
    package: Any, graph_driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from runic.rag.core.domain import Subject

    custom = importlib.import_module(f"{package.__name__}.custom")
    monkeypatch.setattr(custom, "subject_of", lambda document: Subject(name="GB-99"))
    _create(package, graph_driver, tmp_path)
    rows = graph_driver.execute("MATCH (c:Chunk) RETURN DISTINCT c.title", {}).rows
    assert [list(row) for row in rows] == [["GB-99"]]


# ── Command line ────────────────────────────────────────────────────────────


def test_the_command_writes_and_checks(tmp_path: Path) -> None:
    runner = CliRunner()
    arguments = ["generate", str(FILE), str(tmp_path / "pumps")]
    assert runner.invoke(cli.app, [*arguments, "--check"]).exit_code == 1
    assert runner.invoke(cli.app, arguments).exit_code == 0
    assert runner.invoke(cli.app, [*arguments, "--check"]).exit_code == 0


def test_the_command_shows_what_is_wrong_with_the_file(tmp_path: Path) -> None:
    path = _changed(tmp_path, lambda d: d.update(main="Submarine"))
    result = CliRunner().invoke(cli.app, ["generate", str(path), str(tmp_path / "x")])
    assert result.exit_code == 2
    assert "Submarine" in result.output
