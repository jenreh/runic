"""The distributions of the repository and how they share the ``runic`` package."""

from __future__ import annotations

import importlib
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]


def _project(folder: Path) -> dict[str, Any]:
    return tomllib.loads((folder / "pyproject.toml").read_text())["project"]


@pytest.mark.parametrize(
    ("distribution", "module"),
    [
        ("runic-rag", "runic.rag"),
        ("runic-docling", "runic_docling"),
        ("runic-local", "runic_local"),
        ("runic-openai", "runic_openai"),
        ("runic-anthropic", "runic_anthropic"),
    ],
)
def test_the_module_comes_from_its_distribution(distribution: str, module: str) -> None:
    folder = _ROOT / "packages" / distribution
    imported = importlib.import_module(module)
    assert Path(imported.__file__ or "").is_relative_to(folder)


@pytest.mark.parametrize(
    "distribution",
    ["runic-rag", "runic-docling", "runic-local", "runic-openai", "runic-anthropic"],
)
def test_a_distribution_has_the_version_of_the_core(distribution: str) -> None:
    core = _project(_ROOT)["version"]
    project = _project(_ROOT / "packages" / distribution)

    assert project["version"] == core
    ours = [d for d in project["dependencies"] if d.startswith("runic-")]
    assert ours
    assert all(d.endswith(f"=={core}") for d in ours), ours


def test_the_core_holds_no_module_of_an_add_on() -> None:
    rag = importlib.import_module("runic.rag")
    assert list(rag.__path__) == [str(_ROOT / "packages/runic-rag/runic/rag")]


def test_one_bump_moves_every_distribution_and_its_pins(tmp_path: Path) -> None:
    names = ["pyproject.toml", "README.md"]
    names += [
        str(path.relative_to(_ROOT)) for path in _ROOT.glob("packages/*/pyproject.toml")
    ]
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(_ROOT / name, tmp_path / name)

    bump = [sys.executable, "-m", "bumpversion", "bump", "--new-version", "9.9.9"]
    subprocess.run([*bump, "--allow-dirty"], cwd=tmp_path, check=True)  # noqa: S603

    for folder in [tmp_path, *sorted((tmp_path / "packages").iterdir())]:
        project = _project(folder)
        ours = [d for d in project["dependencies"] if d.startswith("runic-")]
        assert project["version"] == "9.9.9", folder.name
        assert all(d.endswith("==9.9.9") for d in ours), ours
