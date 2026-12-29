"""The package only says where its code went."""

import importlib

import pytest


def test_the_import_names_the_new_place() -> None:
    with pytest.raises(ImportError, match=r"runic-py\[graphrag\].*DoclingReader"):
        importlib.import_module("runic_rag_docling")
