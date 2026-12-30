"""Turns an ontology file into a Python package for the graph and the ingestion.

``python -m runic.rag generate ontology.yaml my_graph`` writes the package
``my_graph``:

* ``models.py`` has a typed class for each thing and each relation,
* ``extraction.py`` has what the model reads and the format of its answer,
* ``pipeline.py`` builds the :class:`~runic.rag.facade.GraphRAG`,
* ``versions/`` has the migrations for the indexes,
* ``ontology.yaml`` is a copy of the ontology file,
* ``ontology.lock.json`` says from what the package was built, and
* ``custom.py`` belongs to the project.  It is written once and never changed.

All other files are written again in each run.  A run without a change of the
ontology changes nothing, so :func:`outdated` can check a package in a CI job.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from runic.ogm import Node
from runic.ogm.schema.index_manager import IndexSpec, extract_declared_specs
from runic.rag.core.exceptions import OntologyError
from runic.rag.ontology import templates
from runic.rag.ontology.file import OntologyFile, load_ontology
from runic.rag.ontology.ontology import Ontology

log = logging.getLogger(__name__)

__all__ = ["generate", "index_specs", "outdated"]

_LOCK = "ontology.lock.json"
_COPY = "ontology.yaml"
_CUSTOM = "custom.py"

# One entry for each index: kind, label, fields and, for words, the language.
type _Index = list[Any]


def generate(source: str | Path, target: str | Path) -> list[Path]:
    """Write the package for the ontology file *source* into the folder *target*.

    Returns the files that were written, which are none without a change.
    """
    folder = Path(target)
    files = _package(Path(source), folder)
    if not (folder / _CUSTOM).exists():
        files[_CUSTOM] = templates.CUSTOM
    changed = [name for name, text in files.items() if _read(folder / name) != text]
    for name in changed:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(files[name], encoding="utf-8")
    log.info("Generated %s from %s: %d files written", folder, source, len(changed))
    return [folder / name for name in changed]


def outdated(source: str | Path, target: str | Path) -> list[str]:
    """Return the files in *target* that do not fit the ontology file *source*."""
    folder = Path(target)
    files = _package(Path(source), folder)
    return sorted(name for name, text in files.items() if _read(folder / name) != text)


def index_specs(spec: OntologyFile) -> set[IndexSpec]:
    """Return the indexes that a graph for *spec* needs.

    The vector indexes are left out, because their size depends on the embedding
    model.  ``bootstrap_schema()`` creates them.
    """
    models = Ontology.from_spec(spec).schema_models()
    return {
        index
        for model in models
        if issubclass(model, Node)
        for index in extract_declared_specs(model)
        if index.index_type != "VECTOR"
    }


def _read(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def _package(source: Path, folder: Path) -> dict[str, str]:
    """Return the text of every generated file by its name in *folder*."""
    if not folder.name.isidentifier():
        raise OntologyError(
            f"{folder.name!r} is no name for a Python package; "
            "use letters, digits and underscores"
        )
    spec = load_ontology(source)
    files = {
        "__init__.py": templates.init_source(spec),
        "models.py": templates.models_source(spec),
        "extraction.py": templates.extraction_source(spec),
        "pipeline.py": templates.pipeline_source(spec),
        _COPY: source.read_text(encoding="utf-8"),
    }
    revision, indexes, migration = _next_migration(spec, folder)
    files |= migration
    lock = {
        "ontology": spec.id,
        "version": spec.version,
        "digest": spec.digest(),
        "revision": revision,
        "indexes": indexes,
    }
    files[_LOCK] = json.dumps(lock, indent=2) + "\n"
    for name, text in files.items():
        if name.endswith(".py"):
            ast.parse(text, name)
    return files


# ── Migrations ──────────────────────────────────────────────────────────────


def _indexes(spec: OntologyFile) -> list[_Index]:
    """Return the indexes for *spec* in a fixed order, one entry for each call."""
    entries: list[_Index] = []
    words: dict[str, list[str]] = {}
    for index in index_specs(spec):
        if index.index_type == "FULLTEXT":
            words.setdefault(index.label, []).append(index.property)
        else:
            entries.append([index.index_type.lower(), index.label, [index.property]])
    for label, fields in words.items():
        language = spec.word_language() if label == "Chunk" else None
        entries.append(["fulltext", label, sorted(fields), language])
    return sorted(entries, key=json.dumps)


def _next_migration(
    spec: OntologyFile, folder: Path
) -> tuple[str, list[_Index], dict[str, str]]:
    """Return the last revision, all indexes, and the new migration if one is needed.

    A graph may already have the indexes of the last migration.  A changed
    ontology therefore gets a migration of its own that follows the last one.
    """
    indexes = _indexes(spec)
    lock = json.loads(_read(folder / _LOCK) or "{}")
    known: list[_Index] = lock.get("indexes", [])
    last: str | None = lock.get("revision")
    if last is not None:
        if not list((folder / "versions").glob(f"{last}_*.py")):
            raise OntologyError(
                f"The migration {last} is missing in {folder / 'versions'}. "
                "Restore it, or delete the lock file to start again."
            )
        if known == indexes:
            return last, indexes, {}
    content = json.dumps([last, indexes])
    revision = hashlib.sha256(content.encode()).hexdigest()[:12]
    name = f"versions/{revision}_{spec.id.replace('-', '_')}.py"
    text = _migration_source(
        spec,
        revision,
        last,
        added=[index for index in indexes if index not in known],
        removed=[index for index in known if index not in indexes],
    )
    return revision, indexes, {name: text}


def _create(index: _Index) -> str:
    kind, label, fields, *language = index
    names = ", ".join(map(templates.quote, fields))
    label = templates.quote(label)
    if kind == "unique":
        return f'    op.create_constraint("UNIQUE", "NODE", {label}, [{names}])'
    if language and language[0]:
        names += f", language={templates.quote(language[0])}"
    return f"    op.create_{kind}_index({label}, {names})"


def _drop(index: _Index) -> str:
    kind, label, fields = index[:3]
    names = ", ".join(map(templates.quote, fields))
    label = templates.quote(label)
    if kind == "unique":
        return f'    op.drop_constraint("UNIQUE", "NODE", {label}, [{names}])'
    return f"    op.drop_{kind}_index({label}, {names})"


def _migration_source(
    spec: OntologyFile,
    revision: str,
    down_revision: str | None,
    *,
    added: list[_Index],
    removed: list[_Index],
) -> str:
    """Return a migration that creates *added* and drops *removed*."""
    title = f"indexes for {spec.id} {spec.version}"
    parent = templates.quote(down_revision) if down_revision else "None"
    # A word index is replaced as a whole, so the old one goes first.
    up = [*map(_drop, removed), *map(_create, added)] or ["    pass"]
    down = [*map(_drop, added), *map(_create, removed)] or ["    pass"]
    return "\n".join(
        [
            f'"""{title}',
            "",
            "Generated by runic. The vector indexes depend on the embedding model, so",
            "bootstrap_schema() creates them.",
            '"""',
            "",
            "from typing import Any",
            "",
            f"message = {templates.quote(title)}",
            f"revision = {templates.quote(revision)}",
            f"down_revision = {parent}",
            "branch_labels: list[str] = []",
            "depends_on: list[str] = []",
            "irreversible = False",
            "snapshot = False",
            "",
            "",
            "def upgrade(op: Any) -> None:",
            *up,
            "",
            "",
            "def downgrade(op: Any) -> None:",
            *down,
            "",
        ]
    )
