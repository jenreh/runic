"""Rules for Cypher that every backend can read.

CI tests only FalkorDB, so these rules are checked in the code itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import runic.rag

_CODE = {
    path.name: path.read_text(encoding="utf-8")
    for path in Path(runic.rag.__file__).parent.rglob("*.py")
}


@pytest.mark.parametrize(
    "refused",
    [
        pytest.param(r"SET \w+ \+= (\$|\w+\.)", id="a map that is not a variable"),
        pytest.param(r"\{(\w+): \1\}\)", id="a variable with the name of the property"),
    ],
)
def test_apache_age_can_read_every_statement(refused: str) -> None:
    assert [name for name, text in _CODE.items() if re.search(refused, text)] == []
