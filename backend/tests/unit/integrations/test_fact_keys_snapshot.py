# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The fact keys the integrations send against the list the web UI translates the labels of.

The item page shows the label of a fact in the viewer's language from the fact's stable ``key``
(``fact.label`` is the app's own English word and only the fallback). A key without a translation
would show English in the German UI, so a new key has to be added to
``frontend/src/test-fixtures/fact-keys.json`` (and translated there) in the same change.

The keys are read from the plugins' source: the first argument of ``RawField(...)``, the ``key=`` of
``Fact(...)`` and the first element of each tuple handed to Kept's ``_count_rows``. The snapshot
lives in ``frontend/``, so this module reads outside ``backend/`` and carries the ``repo_guard``
marker (#510).

Limit: the scan finds only literal keys. A key built from a variable or a constant escapes it, so a
fact key is always written as a string literal.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

ROOT = Path(__file__).resolve().parents[4]
SNAPSHOT = ROOT / "frontend" / "src" / "test-fixtures" / "fact-keys.json"
INTEGRATIONS = Path(__file__).resolve().parents[3] / "app" / "integrations"


def _name(node: ast.expr) -> str | None:
    return node.id if isinstance(node, ast.Name) else None


def _first_string(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def fact_keys_in(source: str) -> set[str]:
    """The literal fact keys a module builds."""
    keys: set[str] = set()
    for call in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)):
        func = _name(call.func)
        if func == "RawField" and call.args and (key := _first_string(call.args[0])):
            keys.add(key)
        elif func == "Fact":
            keys |= {
                k for kw in call.keywords if kw.arg == "key" and (k := _first_string(kw.value))
            }
        elif func == "_count_rows":
            for arg in call.args:
                if isinstance(arg, ast.Tuple) and arg.elts and (key := _first_string(arg.elts[0])):
                    keys.add(key)
    return keys


def test_the_scanner_finds_each_way_a_key_is_written() -> None:
    found = fact_keys_in(
        'RawField("a", "A", v, "text")\n'
        'Fact(key="b", label="B", value=v, kind="text")\n'
        '_count_rows(("c", "C", n), ("d", "D", m))\n'
        'Other("e")\n'
    )
    assert found == {"a", "b", "c", "d"}


def test_every_fact_key_of_the_integrations_is_in_the_translated_list() -> None:
    sent = set().union(*(fact_keys_in(p.read_text("utf-8")) for p in INTEGRATIONS.rglob("*.py")))
    assert sent, "the scanner found no fact key at all: it no longer reads the plugins"
    listed = set(json.loads(SNAPSHOT.read_text(encoding="utf-8")))
    assert sent == listed, (
        "the fact keys changed: update frontend/src/test-fixtures/fact-keys.json and translate the "
        f"labels in frontend/src/features/lookup/factLabels.ts "
        f"(only sent: {sorted(sent - listed)}, "
        f"only listed: {sorted(listed - sent)})"
    )
