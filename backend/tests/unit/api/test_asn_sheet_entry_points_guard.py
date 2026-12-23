# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""No path puts another label onto an ASN sheet, and a new path cannot slip in (ADR 0084).

Three guards, each with what it cannot see:

1. **Routes** (``test_every_route_taking_a_sheet_code_refuses_asn_sheets_or_is_allowlisted``): the
   OpenAPI document of the real app. It selects every operation with a path or query parameter
   named ``code`` or naming a sheet (``sheet``, ``sheets``, ``sheet_id``, ``sheet_code``,
   ``sheet_codes``, ``target_sheet`` and the like: ``SHEET_NAME``) and every operation whose request
   body (resolved through ``$ref``, ``anyOf``, nested objects, arrays and maps) has a property that
   names a sheet, a list of sheets included. Each must be covered by a refusal test of
   ``test_asn_sheets.py``, stay allowed on purpose with a test that shows it, or be on the allowlist
   below with its reason. **It cannot see** a route that takes the sheet some other way: a
   free-text field, a header, a name that does not say "sheet", or a sheet that is only reached
   through another object (``POST /api/v1/jobs/{job_id}/retry`` prints onto the sheet named in the
   stored job). The callers guard below is the second net for those.
2. **Callers** (``test_only_the_known_callers_reach_the_reservation``): the syntax tree of every
   module of ``app``. It resolves ``import`` and ``from ... import`` (aliases, relative imports,
   ``app.sheets.reservation.reserve`` written in full) and lists every file that names one of the
   functions that reserve cells or choose a sheet; a file that is not on the list fails with its
   name and line. **It cannot see** a call made through ``getattr``, ``importlib`` or a name built
   from strings, a function handed in as a parameter, or a caller's caller: it lists the entry
   functions' direct users.
3. **The flag** (``test_allow_asn_*``, ``test_asn_job_path_is_the_only_caller_with_allow_asn``): no
   request schema carries ``allow_asn`` or ``asn``, and in the syntax tree only ``asn/job.py`` gives
   ``allow_asn`` a value (keyword argument, dict literal, assignment) other than the pass-through of
   the sheet services; no declaration has a default other than ``False`` (a required parameter makes
   every caller say it, and the keyword scan sees them). The tag itself follows the same allowlist:
   an ``asn=`` keyword to a callee that makes a sheet (``TAGGERS``) or an assignment to ``.asn``
   must be ``False``, the pass-through of an existing value inside ``sheets/``, or sit in
   ``asn/job.py``.
   **It cannot see** a value that arrives through ``**kwargs`` built elsewhere, or a tagger under
   another name (add it to ``TAGGERS``).

There is no behaviour test that can enumerate callers: the reservation is reached from routes, a
deferred task and a retry, and the guard is the list. The scanners are plain functions of source
text, so the last section feeds them the evasions the first version (a line regex) missed.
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
#: A path or query parameter is the sheet when it is named like this, or says "sheet".
PARAMETER_NAMES = {"code"}
#: A name that says "sheet": ``sheet``, ``sheets``, ``sheet_id``, ``sheet_codes``, ``target_sheet``.
#: ``sheet_type`` names a type, not a sheet, and is not matched.
SHEET_NAME = re.compile(r"(^|_)sheets?(_ids?|_codes?)?$")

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

#: Routes that name a sheet, must keep working on an ASN sheet (ADR 0084 decision 5), and the test
#: that shows it: a later check in one of them would flip the behaviour silently.
STAYS_ALLOWED: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/sheets/{code}/cells/mark"): "test_hand_mark_on_an_asn_sheet_is_allowed",
    ("POST", "/api/v1/sheets/{code}/cells/unmark"): "test_hand_mark_on_an_asn_sheet_is_allowed",
    ("POST", "/api/v1/sheets/{code}/back-side"): (
        "test_back_side_and_margin_code_print_on_an_asn_sheet"
    ),
    ("POST", "/api/v1/sheets/{code}/margin-id"): (
        "test_back_side_and_margin_code_print_on_an_asn_sheet"
    ),
}

#: Routes that name a sheet and put no label from another source onto a cell.
ALLOWLIST: dict[tuple[str, str], str] = {
    # the ASN job's own routes (Task 28): they take a sheet id and use up an ASN sheet only; an
    # untagged, discarded or foreign-type sheet is ``asn_sheet_not_usable`` (``test_asn_job.py``)
    ("POST", "/api/v1/asn/jobs"): "the ASN job: ASN sheets only, anything else is refused",
    ("POST", "/api/v1/asn/preview"): "the ASN job's preview: ASN sheets only, writes nothing",
    ("GET", "/api/v1/sheets/{code}"): "read",
    ("GET", "/api/v1/sheets/{code}/cells/{n}"): "read",
    ("GET", "/api/v1/sheets/{code}/cells/{n}/preview.png"): "read",
    ("POST", "/api/v1/sheets/{code}/cells/resolve"): "settles cells that already hold a label",
    ("POST", "/api/v1/sheets/{code}/cells/resolve-all"): "settles cells that already hold a label",
    ("POST", "/api/v1/sheets/{code}/discard"): "retires the sheet; prints nothing",
    ("POST", "/api/v1/sheets/{code}/back-side/confirm"): "sets a flag; prints nothing",
    # ``check_sheet`` is a mode of the calibration page (a pass of a check print), not a sheet code
    ("GET", "/api/v1/printers/{printer_id}/calibration/{tray}/page/layout"): (
        "describes the calibration page; creates no sheet and reserves no cell"
    ),
    ("POST", "/api/v1/printers/{printer_id}/calibration/{tray}/page"): (
        "prints the calibration page on plain paper; creates no sheet and reserves no cell"
    ),
}

#: What counts as reaching the reservation or choosing a sheet: (module, function) -> the files
#: (relative to ``app``) that may name it, and why.
ENTRY_POINTS: dict[tuple[str, str], tuple[str, ...]] = {
    # the functions that reserve cells: only the sheet print service calls them. A method of
    # another module is another function (``once.reserve`` of the Kept deliveries reserves a
    # delivery, not a cell): the scanner follows the import, not the name.
    ("app.sheets.reservation", "reserve"): ("sheets/print_service.py",),
    ("app.sheets.reservation", "reserve_exact"): ("sheets/print_service.py",),
    # the print and its retry: the sheet print route, the inbox, the filler and the jobs page
    ("app.sheets.print_service", "print_sheets"): (
        "api/routes/sheet_print.py",
        "api/routes/inbox_sheet.py",
        "sheets/grocy_sheet.py",
        # the ASN job (Task 28): the one caller with ``allow_asn``, ``on_reserved`` and ``asn_page``
        "asn/job.py",
    ),
    ("app.sheets.print_service", "retry_sheet_page"): ("api/routes/jobs.py",),
    # the two halves of the retry (G4 of the review of 28a): ``retry_sheet_page`` is both in a
    # row; the ASN retry (``retry_asn_page``, Task 28b2) calls them one after the other with
    # Paperless between them, the deliberate edit of this table that the first import asked for.
    ("app.sheets.print_service", "check_retry_page"): (
        "sheets/print_service.py",
        "asn/job.py",
    ),
    ("app.sheets.print_service", "execute_retry_page"): (
        "sheets/print_service.py",
        "asn/job.py",
    ),
    ("app.sheets.print_service", "preview"): (
        "api/routes/sheet_print.py",
        "api/routes/inbox_sheet.py",
    ),
    # choosing a sheet for a label: only the Grocy and Kept filler
    ("app.sheets.grocy_sheet", "choose_grocy_sheet"): ("sheets/grocy_sheet.py",),
}
ENTRY_MODULES = {module for module, _name in ENTRY_POINTS}
ASN_JOB = "asn/job.py"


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
    """The operations that name a sheet, or a list of sheets, in a parameter or in the body."""
    out: set[tuple[str, str]] = set()
    for method, path, operation in _operations(doc):
        by_parameter = any(
            p["name"] in PARAMETER_NAMES or SHEET_NAME.search(p["name"])
            for p in operation.get("parameters", [])
        )
        body = _body_schema(operation)
        by_body = body is not None and any(SHEET_NAME.search(n) for n in _properties(body, doc))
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

    known = set(COVERED) | set(STAYS_ALLOWED) | set(ALLOWLIST)
    missing = sorted(selected - known)
    assert not missing, (
        f"routes that name a sheet and are neither covered by a refusal test nor allowlisted "
        f"(ADR 0084): {missing}"
    )
    stale = sorted(known - selected)
    assert not stale, f"covered or allowlisted routes that do not name a sheet any more: {stale}"
    groups = (set(COVERED), set(STAYS_ALLOWED), set(ALLOWLIST))
    assert sum(len(g) for g in groups) == len(known), "a route is in one group only"


def test_every_named_test_exists() -> None:
    defined = _defined_tests(REFUSAL_TESTS)
    named = {*COVERED.values(), *STAYS_ALLOWED.values()}
    absent = sorted(t for t in named if t not in defined)
    assert not absent, f"tests that do not exist in {REFUSAL_TESTS.name}: {absent}"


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


def _fields_named(
    schema: dict[str, Any], doc: dict[str, Any], names: set[str], seen: tuple[str, ...] = ()
) -> set[str]:
    """``Schema.field`` of every property called one of ``names``, reachable from ``schema``."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return set()
        target = doc["components"]["schemas"][name]
        found = {f"{name}.{p}" for p in (target.get("properties") or {}) if p in names}
        return found | _fields_named(target, doc, names, (*seen, name))
    found = set()
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key, []):
            found |= _fields_named(sub, doc, names, seen)
    for sub in (schema.get("properties") or {}).values():
        found |= _fields_named(sub, doc, names, seen)
    if "items" in schema:
        found |= _fields_named(schema["items"], doc, names, seen)
    if isinstance(schema.get("additionalProperties"), dict):
        found |= _fields_named(schema["additionalProperties"], doc, names, seen)
    return found


#: The request fields that name the source of a cell, and what keeps ``paperless-asn`` out of each.
#: ``SheetItem.source`` is the sheet print and preview routes (and, through ``source_app`` of an
#: inbox line, the inbox sheet routes: ``inbox/sheet_plan._source``); the webhooks, the jobs retry
#: and the single prints have no such field (a cell's source there is a constant or a stored value).
CELL_SOURCE_FIELDS: dict[str, str] = {
    "SheetItem.source": "test_asn_source_reserved.py: test_an_item_cannot_claim_a_reserved_source",
}


def test_every_request_field_that_names_a_cell_source_refuses_the_asn_source(
    document: dict[str, Any],
) -> None:
    """A new request field called ``source`` or ``source_app`` must be added here with the test
    that shows it cannot mint ``paperless-asn`` (Task 26 review B7)."""
    carrying: set[str] = set()
    for _method, _path, operation in _operations(document):
        body = _body_schema(operation)
        if body is not None:
            carrying |= _fields_named(body, document, {"source", "source_app"})
    assert carrying == set(CELL_SOURCE_FIELDS), (
        f"request fields that can name a cell source: {sorted(carrying)}; "
        f"covered: {sorted(CELL_SOURCE_FIELDS)}"
    )
    tests = _defined_tests(REFUSAL_TESTS.with_name("test_asn_source_reserved.py"))
    named = {entry.rsplit(": ", 1)[1] for entry in CELL_SOURCE_FIELDS.values()}
    assert named <= tests, sorted(named - tests)


def test_no_request_parameter_sets_the_flag(document: dict[str, Any]) -> None:
    """The listing's ``asn`` query narrows a read; no other operation takes it, and none takes
    ``allow_asn``."""
    taking: list[str] = []
    for method, path, operation in _operations(document):
        names = {p["name"] for p in operation.get("parameters", [])}
        if "allow_asn" in names or ("asn" in names and (method, path) != ("GET", "/api/v1/sheets")):
            taking.append(f"{method} {path}")
    assert not taking, f"operations whose parameters carry the ASN tag: {taking}"


#: The callees that make or change a sheet: a keyword ``asn=`` given to one of them is the tag
#: itself. Any other call with an ``asn`` keyword (a filter of a listing, a capability of an
#: integration, a field of an answer) reads or describes the flag and is not looked at.
TAGGERS = frozenset(
    {
        "Sheet",
        "create_sheet_locked",
        "add",
        "_new_view",
        "NewSheetIn",
        "_placement_request",
        "values",
    }
)


def _callee(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


def allow_asn_problems(source: str, file: str) -> list[str]:
    """Every place in ``source`` (a module at ``file`` below ``app``) that gives ``allow_asn`` a
    value it may not have, tags a sheet directly (``asn=`` to a callee of ``TAGGERS``, or an
    assignment to ``.asn``) with a value other than ``False`` or the pass-through of the sheet
    services, or declares either with a default it may not have. Comments and strings are not code
    and are never seen. The allowlist is the same for both: ``asn/job.py``, and the pass-through
    of an existing value inside ``sheets/``."""
    problems: list[str] = []

    def given(value: ast.expr) -> None:
        if file == ASN_JOB:
            return
        if isinstance(value, ast.Name) and value.id == "allow_asn" and file.startswith("sheets/"):
            return  # the pass-through inside the sheet services
        problems.append(f"{file}:{value.lineno}: allow_asn={ast.unparse(value)}")

    def tagged(value: ast.expr) -> None:
        if file == ASN_JOB or (isinstance(value, ast.Constant) and value.value is False):
            return
        passes_on = (isinstance(value, ast.Name) and value.id in {"asn", "allow_asn"}) or (
            isinstance(value, ast.Attribute) and value.attr == "asn"
        )
        if passes_on and file.startswith("sheets/"):
            return  # the sheet services hand an existing value on
        problems.append(f"{file}:{value.lineno}: asn={ast.unparse(value)} tags a sheet")

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "allow_asn":
                    given(kw.value)
                elif kw.arg == "asn" and _callee(node.func) in TAGGERS:
                    tagged(kw.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "allow_asn":
                    given(value)
        elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == "allow_asn" for t in targets):
                given(node.value)
            if any(isinstance(t, ast.Attribute) and t.attr == "asn" for t in targets):
                tagged(node.value)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            problems.extend(_declaration_problems(node, file))
    return problems


def _declaration_problems(node: ast.FunctionDef | ast.AsyncFunctionDef, file: str) -> list[str]:
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    without = [None] * (len(positional) - len(args.defaults))
    defaults: dict[str, ast.expr | None] = dict(
        zip((a.arg for a in positional), [*without, *args.defaults], strict=True)
    )
    defaults.update(zip((a.arg for a in args.kwonlyargs), args.kw_defaults, strict=True))
    tag_default = defaults.get("asn")
    if isinstance(tag_default, ast.Constant) and tag_default.value is True and file != ASN_JOB:
        return [f"{file}:{node.lineno}: asn defaults to True"]  # every sheet it makes is tagged
    if "allow_asn" not in defaults:
        return []
    default = defaults["allow_asn"]
    if default is None or (isinstance(default, ast.Constant) and default.value is False):
        return []  # a required parameter makes every caller say it: the keyword scan sees them
    return [f"{file}:{node.lineno}: allow_asn defaults to {ast.unparse(default)}"]


def _app_modules() -> list[tuple[str, str]]:
    return [
        (path.relative_to(APP).as_posix(), path.read_text(encoding="utf-8"))
        for path in sorted(APP.rglob("*.py"))
    ]


def test_asn_job_path_is_the_only_caller_with_allow_asn() -> None:
    """In the syntax tree: only ``asn/job.py`` gives ``allow_asn`` a value other than the bare
    parameter handed on inside ``app/sheets``, and every declaration defaults to ``False``. A
    failure names the file and line. Comments and strings are not code, and a value that arrives
    through ``**kwargs`` built elsewhere is not seen (the module docstring says so)."""
    problems = [p for file, source in _app_modules() for p in allow_asn_problems(source, file)]
    assert not problems, "allow_asn is the ASN job's alone (ADR 0084): " + "; ".join(problems)


def test_the_guard_reads_the_source_it_is_meant_to_read() -> None:
    """The scan would pass vacuously on an empty tree: the services it guards must show up."""
    declared: set[str] = set()
    handed_on: set[str] = set()
    for file, source in _app_modules():
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                names = {a.arg for a in [*node.args.args, *node.args.kwonlyargs]}
                if "allow_asn" in names:
                    declared.add(file)
            if isinstance(node, ast.Call) and any(k.arg == "allow_asn" for k in node.keywords):
                handed_on.add(file)
    assert {"sheets/reservation.py", "sheets/print_service.py"} <= declared
    assert "sheets/print_service.py" in handed_on


# ---------------------------------------------------------------------- the callback (Task 28a)


def on_reserved_problems(source: str, file: str, name: str = "on_reserved") -> list[str]:
    """Every place in ``source`` (a module at ``file`` below ``app``) that gives the keyword
    ``name`` a value it may not have: only ``asn/job.py`` hands one in, the sheet services only
    pass their own parameter on (``name=name``), and every declaration defaults to ``None`` (or
    has no default, so each caller says it). For ``on_reserved``: the callback writes the ASN
    reservations inside the transaction that reserves the cells (``reserve``, ``reserve_exact``);
    nothing else may put code there. For ``asn_page``: the connection and series the job stores
    in the page payload; a request must not mint them. Comments and strings are not code."""
    problems: list[str] = []

    def given(value: ast.expr) -> None:
        if file == ASN_JOB:
            return
        if isinstance(value, ast.Name) and value.id == name and file.startswith("sheets/"):
            return  # the pass-through inside the sheet services
        problems.append(f"{file}:{value.lineno}: {name}={ast.unparse(value)}")

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == name:
                    given(kw.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == name:
                    given(value)
        elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                given(node.value)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            without = [None] * (len(positional) - len(args.defaults))
            defaults = dict(
                zip((a.arg for a in positional), [*without, *args.defaults], strict=True)
            )
            defaults.update(zip((a.arg for a in args.kwonlyargs), args.kw_defaults, strict=True))
            if name in defaults:
                default = defaults[name]
                if default is not None and not (
                    isinstance(default, ast.Constant) and default.value is None
                ):
                    problems.append(
                        f"{file}:{node.lineno}: {name} defaults to {ast.unparse(default)}"
                    )
    return problems


def test_only_the_asn_job_passes_on_reserved() -> None:
    problems = [p for file, source in _app_modules() for p in on_reserved_problems(source, file)]
    assert not problems, (
        "on_reserved is the ASN job's alone (it runs inside the reservation's transaction): "
        + "; ".join(problems)
    )


def test_on_reserved_is_declared_and_forwarded_where_the_job_reaches_the_reservation() -> None:
    """The scan would pass vacuously if the keyword vanished from the layers: ``print_sheets``,
    ``retry_sheet_page`` and ``execute_retry_page`` must declare it and hand it on, like
    ``allow_asn``. ``retry_sheet_page`` only hands it to ``execute_retry_page``; the call of
    ``reserve_exact`` is in the latter (review 28a re-review, M3: deleting that forwarding left
    the unit guard green and only an integration test noticed)."""
    declared: set[str] = set()
    handed_on: set[tuple[str, str]] = set()
    for file, source in _app_modules():
        for fn in ast.walk(ast.parse(source)):
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                names = {a.arg for a in [*fn.args.args, *fn.args.kwonlyargs]}
                if "on_reserved" in names:
                    declared.add(f"{file}:{fn.name}")
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and any(
                        k.arg == "on_reserved" for k in node.keywords
                    ):
                        handed_on.add((file, fn.name))
    assert {
        "sheets/reservation.py:reserve",
        "sheets/reservation.py:reserve_exact",
        "sheets/print_service.py:print_sheets",
        "sheets/print_service.py:retry_sheet_page",
        "sheets/print_service.py:execute_retry_page",
    } <= declared
    assert {
        ("sheets/print_service.py", "print_sheets"),
        ("sheets/print_service.py", "retry_sheet_page"),
        ("sheets/print_service.py", "execute_retry_page"),
    } <= handed_on


def test_allow_asn_is_handed_down_the_retry_like_on_reserved() -> None:
    """The same for the tag flag: ``retry_sheet_page`` hands it to ``execute_retry_page``, which
    hands it to ``reserve_exact``. A forwarding that vanished would refuse the ASN retry's own
    page with ``sheet_reserved_for_asn``."""
    handed_on: set[str] = set()
    for file, source in _app_modules():
        for fn in ast.walk(ast.parse(source)):
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and any(
                        k.arg == "allow_asn" for k in node.keywords
                    ):
                        handed_on.add(f"{file}:{fn.name}")
    assert {
        "sheets/print_service.py:retry_sheet_page",
        "sheets/print_service.py:execute_retry_page",
    } <= handed_on


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("reserve(on_reserved=callback)", "api/routes/x.py"),
        ("reserve(on_reserved=cb)", "sheets/x.py"),  # a value of its own, not the pass-through
        ("f(a, b, on_reserved=lambda s, p: None)", "asn/service.py"),
        ("g = {'on_reserved': cb}", "api/routes/x.py"),
        ("on_reserved = cb", "api/routes/x.py"),
        ("def f(*, on_reserved=callback): ...", "sheets/x.py"),
        ("functools.partial(reserve, on_reserved=cb)", "sheets/x.py"),
        ("dict(on_reserved=cb)", "inbox/x.py"),
    ],
)
def test_the_on_reserved_scanner_catches_what_it_must(source: str, file: str) -> None:
    assert on_reserved_problems(source, file)


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("# reserve(on_reserved=cb)", "api/routes/x.py"),
        ('"""reserve(on_reserved=cb)"""', "api/routes/x.py"),
        ("reserve(on_reserved=on_reserved)", "sheets/print_service.py"),  # the pass-through
        ("def f(*, on_reserved: Cb | None = None): ...", "sheets/x.py"),
        ("def f(*, on_reserved: Cb): ...", "sheets/x.py"),  # required: every caller must say it
        ("reserve(on_reserved=cb)", "asn/job.py"),  # the one module that may
    ],
)
def test_the_on_reserved_scanner_stays_quiet_on_what_is_allowed(source: str, file: str) -> None:
    assert on_reserved_problems(source, file) == []


def test_a_pass_through_of_on_reserved_is_only_for_the_sheet_services() -> None:
    assert on_reserved_problems("f(on_reserved=on_reserved)", "api/routes/x.py")


# ------------------------------------------------- the page reference (Task 28, review 28a, G5)


def test_only_the_asn_job_passes_asn_page() -> None:
    """``asn_page`` (the connection and series of an ASN page) goes into the stored payload; the
    retry recognises its page by it. Only ``asn/job.py`` may give it a value."""
    problems = [
        p for file, source in _app_modules() for p in on_reserved_problems(source, file, "asn_page")
    ]
    assert not problems, "asn_page is the ASN job's alone: " + "; ".join(problems)


def test_asn_page_is_declared_and_forwarded_down_to_the_page_payload() -> None:
    """The scan would pass vacuously if the keyword vanished: it is declared by ``print_sheets``,
    ``_queue_pages`` and ``_page_payload`` and handed down by the first two."""
    declared: set[str] = set()
    handed_on: set[tuple[str, str]] = set()
    for file, source in _app_modules():
        for fn in ast.walk(ast.parse(source)):
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                if "asn_page" in {a.arg for a in [*fn.args.args, *fn.args.kwonlyargs]}:
                    declared.add(f"{file}:{fn.name}")
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and any(
                        k.arg == "asn_page" for k in node.keywords
                    ):
                        handed_on.add((file, fn.name))
    assert {
        "sheets/print_service.py:print_sheets",
        "sheets/print_service.py:_queue_pages",
        "sheets/print_service.py:_page_payload",
    } <= declared
    assert {
        ("sheets/print_service.py", "print_sheets"),
        ("sheets/print_service.py", "_queue_pages"),
    } <= handed_on


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("print_sheets(asn_page=ref)", "api/routes/x.py"),
        ("print_sheets(asn_page=ref)", "sheets/x.py"),  # a value of its own
        ("asn_page = ref", "inbox/x.py"),
        ("def f(*, asn_page=ref): ...", "sheets/x.py"),
    ],
)
def test_the_asn_page_scanner_catches_what_it_must(source: str, file: str) -> None:
    assert on_reserved_problems(source, file, "asn_page")


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("print_sheets(asn_page=asn_page)", "sheets/print_service.py"),  # the pass-through
        ("def f(*, asn_page: Ref | None = None): ...", "sheets/x.py"),
        ("print_sheets(asn_page=ref)", "asn/job.py"),  # the one module that may
        ("# print_sheets(asn_page=ref)", "api/routes/x.py"),
    ],
)
def test_the_asn_page_scanner_stays_quiet_on_what_is_allowed(source: str, file: str) -> None:
    assert on_reserved_problems(source, file, "asn_page") == []


def test_the_on_reserved_scanner_names_file_and_line() -> None:
    (problem,) = on_reserved_problems("x = 1\nf(on_reserved=cb)\n", "api/routes/x.py")
    assert problem.startswith("api/routes/x.py:2:")


# ---------------------------------------------------------------------------- the callers


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` for a chain of attributes ending in a name, else ``None``."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def entry_uses(source: str, file: str) -> list[tuple[int, tuple[str, str]]]:
    """Every use in ``source`` (a module at ``file`` below ``app``) of an entry point of
    ``ENTRY_POINTS``, as ``(line, (module, function))``. A use is an import of the function, a
    dotted name that resolves to it through the module's imports (aliases and relative imports
    included, or written out in full), or, inside the defining module, a call by its own name."""
    tree = ast.parse(source)
    here = ".".join(("app", *Path(file).with_suffix("").parts))
    package = here.rsplit(".", 1)[0].split(".")
    bindings: dict[str, str] = {}
    uses: set[tuple[int, tuple[str, str]]] = set()

    def note(line: int, dotted: str) -> None:
        module, _, name = dotted.rpartition(".")
        if (module, name) in ENTRY_POINTS:
            uses.add((line, (module, name)))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bindings[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = package[: len(package) - node.level + 1]
                base = ".".join([*up, base]) if base else ".".join(up)
            for alias in node.names:
                full = f"{base}.{alias.name}"
                bindings[alias.asname or alias.name] = full
                note(node.lineno, full)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute | ast.Name) and isinstance(node.ctx, ast.Load):
            dotted = _dotted(node)
            if dotted is None:
                continue
            head, _, rest = dotted.partition(".")
            if head in bindings:
                note(node.lineno, bindings[head] + ("." + rest if rest else ""))
            else:
                note(node.lineno, dotted)  # ``import a.b.c``, written out in full
    if here in ENTRY_MODULES:
        defined = {
            n.name for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in defined
                and (here, node.func.id) in ENTRY_POINTS
            ):
                uses.add((node.lineno, (here, node.func.id)))
    return sorted(uses)


def reaching_uses(source: str, file: str) -> list[tuple[int, str]]:
    """``entry_uses`` with the function name alone."""
    return [(line, name) for line, (_module, name) in entry_uses(source, file)]


def test_only_the_known_callers_reach_the_reservation() -> None:
    problems: set[str] = set()
    seen: set[tuple[str, str]] = set()
    for file, source in _app_modules():
        for line, target in entry_uses(source, file):
            seen.add(target)
            if file not in ENTRY_POINTS[target]:
                problems.add(f"{file}:{line}: {target[1]}")
    assert not problems, (
        "a file reaches the cell reservation and is not on the list of ADR 0084's entry points "
        "(cover it with the refusal, then list it): " + "; ".join(sorted(problems))
    )
    unmatched = set(ENTRY_POINTS) - seen
    assert not unmatched, f"an entry of the list matches nothing: {sorted(unmatched)}"


# ---------------------------------------------------------------------------- the guards' own tests
# A guard that is not tried on what it must catch passes vacuously. Each of these feeds the scanner
# a snippet that does what a later edit might do (the evasions the first version missed) and one
# that must stay quiet.


@pytest.mark.parametrize(
    "source",
    [
        "f(allow_asn=True)",
        "f(a, b, allow_asn=True)",  # the last argument, no trailing comma, no newline
        "f(\n    a,\n    allow_asn=flag\n)",
        "f(**{'allow_asn': True})",
        "g = {'allow_asn': True}",
        "functools.partial(f, allow_asn=True)",
        "dict(allow_asn=True)",
        "def f(*, allow_asn: bool = True): ...",
        "def f(*, allow_asn: bool | None = None): ...",
        "allow_asn = True",
        # the tag itself, written directly (decision 1 of ADR 0084: never by a request)
        "create_sheet_locked(session, type_key=k, asn=True)",
        "create_sheet_locked(session, type_key=k, asn=flag)",
        "Sheet(code='x', asn=True)",
        "sheet.asn = True",
        "update(Sheet).values(asn=True)",
        "NewSheetIn(type='t', asn=True)",
        "batch.add(placement, asn=True)",
        "def f(*, asn: bool = True): ...",
    ],
)
def test_the_flag_scanner_catches_what_the_old_regex_missed(source: str) -> None:
    assert allow_asn_problems(source, "api/routes/x.py")


@pytest.mark.parametrize(
    ("source", "file"),
    [
        ("# f(allow_asn=True) in a comment", "api/routes/x.py"),
        ('"""f(allow_asn=True) in a docstring"""', "api/routes/x.py"),
        ("def f(*, allow_asn: bool = False): ...", "sheets/x.py"),
        ("def f(*, allow_asn: bool): ...", "sheets/x.py"),  # required: every caller must say it
        ("f(allow_asn=allow_asn)", "sheets/x.py"),  # the pass-through of the sheet services
        ("f(allow_asn=True)", "asn/job.py"),  # the one module that may
        # the tag: the sheet services pass an existing value on, the ASN job sets it
        ("create_sheet_locked(session, asn=asn)", "sheets/x.py"),
        ("create_sheet_locked(session, asn=allow_asn)", "sheets/x.py"),
        ("NewSheetIn(type='t', asn=sheet.asn)", "sheets/x.py"),
        ("Sheet(code='x', asn=False)", "api/routes/x.py"),
        ("create_sheet_locked(session, asn=True)", "asn/job.py"),
        # a filter or a capability is not a tag: the callee is not one that makes a sheet
        ("repo.list_with_counts(session, asn=True)", "sheets/x.py"),
        ("Capabilities(lookup=True, asn=True)", "integrations/x.py"),
        ("def f(*, asn: bool | None = None): ...", "sheets/x.py"),
        ("def f(*, asn: bool = False): ...", "sheets/x.py"),
    ],
)
def test_the_flag_scanner_stays_quiet_on_what_is_allowed(source: str, file: str) -> None:
    assert allow_asn_problems(source, file) == []


def test_the_flag_scanner_names_file_and_line() -> None:
    (problem,) = allow_asn_problems("x = 1\nf(allow_asn=True)\n", "api/routes/x.py")
    assert problem.startswith("api/routes/x.py:2:")


def test_a_pass_through_is_only_for_the_sheet_services() -> None:
    assert allow_asn_problems("f(allow_asn=allow_asn)", "api/routes/x.py")
    assert allow_asn_problems("create_sheet_locked(session, asn=asn)", "api/routes/x.py")


def test_the_tag_scanner_names_file_and_line() -> None:
    (problem,) = allow_asn_problems("x = 1\nSheet(asn=True)\n", "repositories/x.py")
    assert problem.startswith("repositories/x.py:2:") and "tags a sheet" in problem


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("from app.sheets.print_service import preview\nawait preview(a)", "preview"),
        ("from app.sheets.print_service import preview as pv\nawait pv(a)", "preview"),
        ("from app.sheets import reservation\nawait reservation.reserve(a)", "reserve"),
        ("from app.sheets import reservation\nawait reservation.reserve_exact(a)", "reserve_exact"),
        ("import app.sheets.reservation as r\nawait r.reserve(a)", "reserve"),
        ("import app.sheets.reservation\nawait app.sheets.reservation.reserve(a)", "reserve"),
        ("from app import sheets\nawait sheets.print_service.print_sheets(a)", "print_sheets"),
        ("from app.sheets import print_service\nawait print_service.preview(a)", "preview"),
        ("from .print_service import retry_sheet_page", "retry_sheet_page"),
        ("from app.sheets.grocy_sheet import choose_grocy_sheet", "choose_grocy_sheet"),
    ],
)
def test_the_caller_scanner_sees_every_way_to_name_an_entry_point(source: str, target: str) -> None:
    uses = reaching_uses(source, "sheets/other.py")
    assert target in {name for _line, name in uses}, uses


@pytest.mark.parametrize(
    "source",
    [
        "from app.kept import once\nawait once.reserve(delivery)",  # reserves a delivery
        "def reserve(): ...\nreserve()",  # a function of the same name in another module
        "# await print_service.preview(a)",
        "x = 'reserve('",
    ],
)
def test_the_caller_scanner_stays_quiet_on_look_alikes(source: str) -> None:
    assert reaching_uses(source, "sheets/other.py") == []


def test_the_caller_scanner_sees_a_call_inside_the_defining_module() -> None:
    source = "async def print_sheets(): ...\nawait print_sheets()"
    uses = reaching_uses(source, "sheets/print_service.py")
    assert [name for _line, name in uses] == ["print_sheets"]


def _doc(parameters: list[dict[str, str]], body: dict[str, Any] | None = None) -> dict[str, Any]:
    operation: dict[str, Any] = {"parameters": parameters}
    if body is not None:
        operation["requestBody"] = {"content": {"application/json": {"schema": body}}}
    return {"paths": {"/x": {"post": operation}}, "components": {"schemas": {}}}


@pytest.mark.parametrize(
    "parameter", ["code", "sheet", "sheet_code", "sheet_id", "sheet_ids", "target_sheet"]
)
def test_the_route_selector_sees_a_sheet_in_a_parameter(parameter: str) -> None:
    assert selected_routes(_doc([{"name": parameter}])) == {("POST", "/x")}


@pytest.mark.parametrize(
    "field", ["sheet", "sheets", "sheet_code", "sheet_codes", "sheet_id", "target_sheet"]
)
def test_the_route_selector_sees_a_sheet_in_a_body_field_or_a_list_of_them(field: str) -> None:
    scalar = {"type": "object", "properties": {field: {"type": "string"}}}
    listed = {
        "type": "object",
        "properties": {field: {"type": "array", "items": {"type": "string"}}},
    }
    nested = {"type": "object", "properties": {"rows": {"type": "array", "items": scalar}}}
    for body in (scalar, listed, nested):
        assert selected_routes(_doc([], body)) == {("POST", "/x")}, body


@pytest.mark.parametrize("name", ["printer_key", "type", "sheet_type", "q", "limit"])
def test_the_route_selector_stays_quiet_on_other_names(name: str) -> None:
    body = {"type": "object", "properties": {name: {"type": "string"}}}
    assert selected_routes(_doc([{"name": name}], body)) == set()


@pytest.mark.parametrize("field", ["source", "source_app"])
def test_the_cell_source_selector_sees_a_field_behind_a_reference_a_list_and_a_map(
    field: str,
) -> None:
    inner = {"type": "object", "properties": {field: {"type": "string"}}}
    doc: dict[str, Any] = {"components": {"schemas": {"Inner": inner}}}
    ref = {"$ref": "#/components/schemas/Inner"}
    for body in (
        ref,
        {"type": "object", "properties": {"rows": {"type": "array", "items": ref}}},
        {"type": "object", "additionalProperties": ref},
        {"anyOf": [ref, {"type": "null"}]},
    ):
        assert _fields_named(body, doc, {"source", "source_app"}) == {f"Inner.{field}"}, body


def test_the_cell_source_selector_stays_quiet_on_other_names() -> None:
    body = {"type": "object", "properties": {"data_source": {"type": "string"}, "app": {}}}
    assert _fields_named(body, {"components": {"schemas": {}}}, {"source", "source_app"}) == set()
