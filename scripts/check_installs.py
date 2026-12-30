"""Install the built distributions into empty environments and try each combination.

Run it after ``uv build --all-packages --out-dir dist``.  The tests of the repository
have everything installed, so only this shows what a combination is missing.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

DIST = Path(__file__).resolve().parents[1] / "dist"

# Runs in the new environment.  ``absent`` names libraries that must not come along.
_PROBE = """
import importlib.util, os, sys, tempfile
from pathlib import Path

addons, absent = sys.argv[1].split(), sys.argv[2].split()
os.environ |= {"OPENAI_API_KEY": "test", "ANTHROPIC_API_KEY": "test"}
found = [name for name in absent if importlib.util.find_spec(name)]
assert not found, f"installed without need: {found}"

import runic.ogm
if "rag" not in addons:
    assert importlib.util.find_spec("runic.rag") is None
    sys.exit()

from runic.rag import RagSettings
from runic.rag.core.exceptions import ConfigError, ReadingError
from runic.rag.core.llm import build_chat_model
from runic.rag.documents.parsing import read_document

folder = Path(tempfile.mkdtemp())
(folder / "a.txt").write_text("A pump.")
(folder / "a.md").write_text("# Pump")
assert read_document(folder / "a.txt").blocks

try:
    read_document(folder / "a.md")
    assert "docling" in addons
except ReadingError as error:
    assert "docling" not in addons and "RUNIC_RAG_READER" in str(error), error

from runic.rag import GraphRAG
for provider in ("openai", "sentence-transformers"):
    package = "local" if provider == "sentence-transformers" else provider
    embedding = {"provider": provider}
    try:
        GraphRAG._build_embedder(RagSettings(_env_file=None, embedding=embedding))
        assert package in addons
    except ConfigError as error:
        assert package not in addons and "not installed" in str(error), error

for name in ("openai", "anthropic"):
    llm = {"provider": name}
    try:
        build_chat_model(RagSettings(_env_file=None, llm=llm))
        assert name in addons
    except ConfigError as error:
        assert name not in addons and "not installed" in str(error), error
"""

# The distributions to install, and the libraries that none of them may pull in.
_COMBINATIONS = [
    ("", "docling torch openai anthropic pydantic_ai"),
    ("rag", "docling torch openai anthropic sentence_transformers"),
    ("rag openai", "docling torch anthropic"),
    ("rag anthropic", "docling torch openai"),
    ("rag docling", "anthropic"),
    ("rag local", "docling openai anthropic"),
    ("rag docling local openai anthropic", ""),
]


def _wheel(name: str) -> str:
    (wheel,) = DIST.glob(f"runic_{name}-*.whl")
    return str(wheel)


def _check(addons: str, absent: str) -> None:
    wheels = [_wheel(name) for name in ["py", *addons.split()]]
    with tempfile.TemporaryDirectory() as folder:
        python = str(Path(folder, "venv", "bin", "python"))
        subprocess.run(["uv", "venv", "-q", str(Path(folder, "venv"))], check=True)
        install = ["uv", "pip", "install", "-q", "--python", python, *wheels]
        subprocess.run(install, check=True)
        # -I and the folder keep the sources of the repository off the path.
        probe = [python, "-I", "-c", _PROBE, addons, absent]
        subprocess.run(probe, cwd=folder, check=True)


def main() -> int:
    failed = []
    for addons, absent in _COMBINATIONS:
        name = " ".join(["runic-py", *(f"runic-{a}" for a in addons.split())])
        try:
            _check(addons, absent)
        except subprocess.CalledProcessError:
            failed.append(name)
            print(f"FAILED  {name}", flush=True)
        else:
            print(f"ok      {name}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
