"""``runic test`` against a backend that cannot isolate a scratch graph."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from runic.migrate.cli import app
from tests.runic.migrate.adapters.relatedb_fakes import make_adapter
from tests.runic.migrate.cli._helpers import runner, write_rev

_REV = "aaa111aaa111"


def test_refused_cleanly_without_touching_data(tmp_path: Path) -> None:
    target = tmp_path / "runic"
    runner.invoke(app, ["init", str(target)])
    write_rev(target / "versions", _REV)
    adapter, driver = make_adapter()
    ctx = MagicMock(adapter=adapter)

    with (
        patch("runic.migrate.cli._exec_env"),
        patch("runic.migrate.context.get", return_value=ctx),
    ):
        result = runner.invoke(app, ["test", _REV, "--config", str(target / "env.py")])

    assert result.exit_code == 1
    assert "single namespace" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)
    assert driver.statements == []
