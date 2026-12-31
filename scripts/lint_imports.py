"""Run import-linter over all distributions of the repository.

``runic`` comes from the folders of two distributions, but import-linter reads a package
from one folder only.  So this copies all packages into a temporary folder and checks the
contracts of ``pyproject.toml`` there.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    with tempfile.TemporaryDirectory() as merged:
        shared = [ROOT / "runic", ROOT / "packages/runic-rag/runic"]
        for package in [*shared, *ROOT.glob("packages/*/src/*")]:
            shutil.copytree(
                package,
                Path(merged, package.name),
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        config = [str(ROOT / "pyproject.toml"), "--no-cache"]
        command = "from importlinter.cli import lint_imports_command as run; run()"
        return subprocess.run(
            [sys.executable, "-c", command, *config], cwd=merged, check=False
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
