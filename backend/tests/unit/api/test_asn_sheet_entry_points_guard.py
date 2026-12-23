# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""No path puts another label onto an ASN sheet, and a new path cannot slip in (ADR 0084).

Three guards, each with what it cannot see:

1. **Routes** (``test_every_route_taking_a_sheet_code_refuses_asn_sheets_or_is_allowlisted``): the
   OpenAPI document of the real app. It selects every operation with a path or query parameter
   named ``code``, ``sheet_code`` or ``sheet`` and every operation whose request body (resolved
   through ``$ref``, nested objects and arrays included) has a property named ``sheet_code``,
   ``sheet`` or ``sheet_id``. Each must be covered by a refusal test of ``test_asn_sheets.py`` or
   be on the allowlist below with its reason. It cannot see a route that takes the sheet some
   other way (a free-text field, a header); the paths guard below is the second net.
2. **Callers** (``test_only_the_known_callers_reach_the_reservation``): a source-level list of
   the files that call the functions that reserve cells. It cannot tell a comment from a call and
   cannot follow a call through a third module, so it lists the entry functions, not their
   callers' callers; a file that is not on the list fails with its name and line.
3. **The flag** (``test_allow_asn_*``, ``test_asn_job_path_is_the_only_caller_with_allow_asn``):
   no request schema carries ``allow_asn`` or ``asn``, and ``allow_asn`` is only ever given a
   value by the ASN job's module.

There is no behaviour test that can enumerate callers: the reservation is reached from routes, a
deferred task and a retry, and the guard is the list.
"""

from __future__ import annotations

import ast
import base64
import re
import tempfile
from pathlib import Path
from typing import Any

import pytest

HTTP_METHODS = ("get", "post", "put", "patch", "delete")
PARAMETER_NAMES = {"code", "sheet_code", "sheet"}
BODY_NAMES = {"sheet_code", "sheet", "sheet_id"}

REFUSAL_TESTS = Path(__file__).parents[2] / "integration" / "api" / "test_asn_sheets.py"
APP = Path(__file__).parents[3] / "app"

#: Routes that print a label onto a sheet named in the request, and the refusal test of each.
COVERED: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/print/{printer_key}/sheet"): (
        "test_explicit_target_asn_sheet_refused_on_the_sheet_print_route"
    ),
    ("POST", "/api/v1/print/{printer_key}/sheet/preview"): (
        "test_explicit_target_asn_sheet_refused_on_the_sheet_print_route"
    ),
    ("POST", "/api/v1/inbox/sheet/print/{printer_key}"): (
        "test_explicit_target_asn_sheet_refused_on_the_inbox_sheet_route"
    ),
    ("POST", "/api/v1/inbox/sheet/preview/{printer_key}"): (
        "test_explicit_target_asn_sheet_refused_on_the_inbox_sheet_route"
    ),
}

#: Routes that name a sheet and put no label from another source onto a cell.
ALLOWLIST: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/sheets/{code}"): "read",
    ("GET", "/api/v1/sheets/{code}/cells/{n}"): "read",
    ("GET", "/api/v1/sheets/{code}/cells/{n}/preview.png"): "read",
    ("POST", "/api/v1/sheets/{code}/cells/mark"): (
        "a hand mark prints nothing (ADR 0084: hand marks on an ASN sheet stay allowed)"
    ),
    ("POST", "/api/v1/sheets/{code}/cells/unmark"): "frees a hand mark; prints nothing",
    ("POST", "/api/v1/sheets/{code}/cells/resolve"): "settles cells that already hold a label",
    ("POST", "/api/v1/sheets/{code}/cells/resolve-all"): "settles cells that already hold a label",
    ("POST", "/api/v1/sheets/{code}/discard"): "retires the sheet; prints nothing",
    ("POST", "/api/v1/sheets/{code}/back-side"): (
        "prints the sheet's own code on the back of the liner: no cell, no label of another source"
    ),
    ("POST", "/api/v1/sheets/{code}/back-side/confirm"): "sets a flag; prints nothing",
    ("POST", "/api/v1/sheets/{code}/margin-id"): (
        "prints the sheet's own code in the margin again: no cell, no label of another source"
    ),
}

#: The files that reach the reservation, and how each is covered. A new file fails the guard.
REACHING_THE_RESERVATION: dict[str, tuple[str, ...]] = {
    # the functions that reserve cells: only the sheet print service calls them. The pattern does
    # not match a method of another module (``once.reserve`` of the Kept deliveries reserves a
    # delivery, not a cell).
    r"(?<![\w.])reserve\(": ("sheets/print_service.py",),
    r"(?<![\w.])reserve_exact\(": ("sheets/print_service.py",),
    # the print and its retry: the sheet print route, the inbox, the filler and the jobs page
    r"\bprint_sheets\(": (
        "api/routes/sheet_print.py",
        "api/routes/inbox_sheet.py",
        "sheets/grocy_sheet.py",
    ),
    r"\bretry_sheet_page\(": ("api/routes/jobs.py",),
    r"\bprint_service\.preview\(": ("api/routes/sheet_print.py", "api/routes/inbox_sheet.py"),
    # choosing a sheet for a label: only the Grocy and Kept filler
    r"\bchoose_grocy_sheet\(": ("sheets/grocy_sheet.py",),
}


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    import os

    os.environ.setdefault("LABELYARD_SECRET_KEY", base64.urlsafe_b64encode(bytes(32)).decode())
    os.environ.setdefault("LABELYARD_PUBLIC_URL", "http://localhost:8000")
    os.environ.setdefault("LABELYARD_WEB_DIST_DIR", tempfile.gettempdir())
    os.environ.setdefault("LABELYARD_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    from app.main import create_app

    doc: dict[str, Any] = create_app()._app.openapi()
    return doc


def _properties(
    schema: dict[str, Any], doc: dict[str, Any], seen: tuple[str, ...] = ()
) -> set[str]:
    """Every property name reachable from ``schema`` (``$ref``, ``anyOf``, arrays, nesting)."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return set()
        return _properties(doc["components"]["schemas"][name], doc, (*seen, name))
    names: set[str] = set()
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key, []):
            names |= _properties(sub, doc, seen)
    for name, sub in (schema.get("properties") or {}).items():
        names.add(name)
        names |= _properties(sub, doc, seen)
    if "items" in schema:
        names |= _properties(schema["items"], doc, seen)
    if isinstance(schema.get("additionalProperties"), dict):
        names |= _properties(schema["additionalProperties"], doc, seen)
    return names


def _body_schema(operation: dict[str, Any]) -> dict[str, Any] | None:
    content = operation.get("requestBody", {}).get("content", {})
    for media in content.values():
        schema = media.get("schema")
        if schema is not None:
            return schema
    return None


def _operations(doc: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (method.upper(), path, operation)
        for path, item in doc["paths"].items()
        for method, operation in item.items()
        if method in HTTP_METHODS
    ]


def selected_routes(doc: dict[str, Any]) -> set[tuple[str, str]]:
    """The operations that name a sheet in a parameter or in the request body."""
    out: set[tuple[str, str]] = set()
    for method, path, operation in _operations(doc):
        by_parameter = any(p["name"] in PARAMETER_NAMES for p in operation.get("parameters", []))
        body = _body_schema(operation)
        by_body = body is not None and bool(_properties(body, doc) & BODY_NAMES)
        if by_parameter or by_body:
            out.add((method, path))
    return out


def _defined_tests(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
    }


# ---------------------------------------------------------------------------- the routes


def test_every_route_taking_a_sheet_code_refuses_asn_sheets_or_is_allowlisted(
    document: dict[str, Any],
) -> None:
    selected = selected_routes(document)
    # The walk must see the routes it is meant to guard, or it would pass vacuously.
    assert {
        ("POST", "/api/v1/print/{printer_key}/sheet"),
        ("GET", "/api/v1/sheets/{code}"),
    } <= selected

    known = set(COVERED) | set(ALLOWLIST)
    missing = sorted(selected - known)
    assert not missing, (
        f"routes that name a sheet and are neither covered by a refusal test nor allowlisted "
        f"(ADR 0084): {missing}"
    )
    stale = sorted(known - selected)
    assert not stale, f"covered or allowlisted routes that do not name a sheet any more: {stale}"
    assert not set(COVERED) & set(ALLOWLIST), "a route is either covered or allowlisted"


def test_every_covered_route_names_a_refusal_test_that_exists() -> None:
    defined = _defined_tests(REFUSAL_TESTS)
    absent = sorted({t for t in COVERED.values() if t not in defined})
    assert not absent, f"refusal tests that do not exist in {REFUSAL_TESTS.name}: {absent}"


def test_the_allowlist_gives_a_reason_for_every_route() -> None:
    assert all(reason.strip() for reason in ALLOWLIST.values())


# ---------------------------------------------------------------------------- the flag


def test_allow_asn_cannot_be_set_from_any_request_body(document: dict[str, Any]) -> None:
    carrying: list[str] = []
    for method, path, operation in _operations(document):
        body = _body_schema(operation)
        if body is not None and _properties(body, document) & {"allow_asn", "asn"}:
            carrying.append(f"{method} {path}")
    assert not carrying, f"request bodies that can set the ASN tag or its permission: {carrying}"


def test_no_request_parameter_sets_the_flag(document: dict[str, Any]) -> None:
    """The listing's ``asn`` query narrows a read; no other operation takes it, and none takes
    ``allow_asn``."""
    taking: list[str] = []
    for method, path, operation in _operations(document):
        names = {p["name"] for p in operation.get("parameters", [])}
        if "allow_asn" in names or ("asn" in names and (method, path) != ("GET", "/api/v1/sheets")):
            taking.append(f"{method} {path}")
    assert not taking, f"operations whose parameters carry the ASN tag: {taking}"


_KEYWORD = re.compile(r"\ballow_asn\s*=\s*([A-Za-z_][A-Za-z0-9_.]*|\([^)]*\)|\S+?)\s*(?=[,)\n])")
_DEFAULT = re.compile(r"\ballow_asn\s*:\s*bool\s*=\s*(\w+)")
ASN_JOB = "asn/job.py"


def _app_sources() -> list[tuple[str, int, str]]:
    return [
        (path.relative_to(APP).as_posix(), number, line)
        for path in sorted(APP.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
    ]


def test_asn_job_path_is_the_only_caller_with_allow_asn() -> None:
    """Source-level, with its limits: it cannot tell a comment from code, it only reads
    ``allow_asn=<value>`` written on one line, and no behaviour test can enumerate callers. A
    failure names the file and line. Only ``asn/job.py`` may give ``allow_asn`` a value other than
    the bare parameter ``allow_asn`` (the pass-through of ``app/sheets``), and every declaration
    defaults to ``False``."""
    problems: list[str] = []
    for file, number, line in _app_sources():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        for match in _KEYWORD.finditer(line):
            value = match.group(1)
            if file == ASN_JOB:
                continue
            if value == "allow_asn" and file.startswith("sheets/"):
                continue  # the pass-through inside the sheet services
            problems.append(f"{file}:{number}: allow_asn={value}")
        for match in _DEFAULT.finditer(line):
            if match.group(1) != "False":
                problems.append(f"{file}:{number}: allow_asn defaults to {match.group(1)}")
    assert not problems, "allow_asn is the ASN job's alone (ADR 0084): " + "; ".join(problems)


def test_the_guard_reads_the_source_it_is_meant_to_read() -> None:
    """The scan would pass vacuously on an empty tree: the services it guards must show up."""
    declared = [f for f, _n, line in _app_sources() if _DEFAULT.search(line)]
    assert {"sheets/reservation.py", "sheets/print_service.py"} <= set(declared)
    passed = [f for f, _n, line in _app_sources() if _KEYWORD.search(line)]
    assert "sheets/print_service.py" in passed


# ---------------------------------------------------------------------------- the callers


def test_only_the_known_callers_reach_the_reservation() -> None:
    problems: list[str] = []
    seen: set[str] = set()
    sources = _app_sources()
    for pattern, allowed in REACHING_THE_RESERVATION.items():
        regex = re.compile(pattern)
        for file, number, line in sources:
            if line.strip().startswith(("#", '"', "'")) or "def " in line:
                continue
            if regex.search(line):
                seen.add(pattern)
                if file not in allowed:
                    problems.append(f"{file}:{number}: {line.strip()}")
    assert not problems, (
        "a file reaches the cell reservation and is not on the list of ADR 0084's entry points "
        "(cover it with the refusal, then list it): " + "; ".join(problems)
    )
    assert seen == set(REACHING_THE_RESERVATION), "a pattern of the list matches nothing"
