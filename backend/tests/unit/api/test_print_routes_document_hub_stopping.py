# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every route that can start a print documents the 503 ``hub_stopping`` (1.9.0 P4, #151).

From the stop signal on every way into the print queue refuses with ``HubStoppingError``. A route
that can reach one of those ways must say so in its OpenAPI entry (a 503 whose text names
``hub_stopping``), or a client that reads the document never learns that the answer exists. The
list of such routes is **derived, not kept by hand**:

1. the *gates* are the functions of ``app`` that raise ``HubStoppingError`` or call one of the two
   refusing methods of the queue and the print service (found in the syntax tree);
2. a call graph over ``app`` says which functions reach a gate. A call is followed by its name
   (a function of the same module, a name imported from another module, ``module.function`` with
   the module imported, ``self.method``) and, for a method called on some object, by the method's
   name when exactly one class of ``app`` has a method of that name;
3. a route that writes (``POST``, ``PUT``, ``PATCH``, ``DELETE``) is a print starter when its
   endpoint reaches a gate.

**What it cannot see:** a call through ``getattr`` with a string, a function handed in as a
parameter and called under another name, and a method that several classes share (``send``,
``start``): which one is meant is not in the name, so it is not followed. All three would hide a
route. The test pins a floor of routes it must find and a list it must not, so that a scanner that
sees nothing, or everything, cannot pass.
"""

from __future__ import annotations

import ast
import base64
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from tests.helpers.routes import iter_api_routes

APP = Path(__file__).parents[3] / "app"

#: What a gate is called: raised or asked for. ``require_accepting`` is the public ask of the queue,
#: ``_require_accepting`` and ``_refuse_while_draining`` the private ones of the services.
GATE_CALLS = frozenset({"require_accepting", "_require_accepting", "_refuse_while_draining"})
GATE_RAISE = "HubStoppingError"

#: Routes the scan must find (a floor: the scanner must not pass on an empty graph).
MUST_FIND = {
    ("POST", "/api/v1/print"),
    ("POST", "/api/v1/print/{printer_key}/sheet"),
    ("POST", "/api/v1/asn/jobs"),
    ("POST", "/api/v1/jobs/{job_id}/retry"),
    ("POST", "/api/v1/batches/{batch_id}/continue"),
}
#: Routes that touch the queue and start nothing: the scan must not list them.
MUST_NOT_FIND = {
    ("POST", "/api/v1/printers/{printer_id}/pause"),
    ("POST", "/api/v1/printers/{printer_id}/resume"),
    ("GET", "/api/v1/printers"),
}

#: A read starts no print.
WRITING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

Node = tuple[str, str]  # (module, qualified name)


class _Module:
    def __init__(self, name: str, tree: ast.Module) -> None:
        self.name = name
        self.tree = tree
        self.functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self.imported_names: dict[str, Node] = {}  # local name -> (module, name)
        self.imported_modules: dict[str, str] = {}  # local name -> module
        self._read()

    def _read(self) -> None:
        package = self.name.rsplit(".", 1)[0].split(".")
        for node in self.tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                self.functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        self.functions[f"{node.name}.{item.name}"] = item
        for stmt in ast.walk(self.tree):
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.asname:
                        self.imported_modules[alias.asname] = alias.name
            elif isinstance(stmt, ast.ImportFrom):
                base = stmt.module or ""
                if stmt.level:
                    up = package[: len(package) - stmt.level + 1]
                    base = ".".join([*up, base]) if base else ".".join(up)
                for alias in stmt.names:
                    local = alias.asname or alias.name
                    self.imported_names[local] = (base, alias.name)
                    self.imported_modules[local] = f"{base}.{alias.name}"


def _modules() -> dict[str, _Module]:
    out: dict[str, _Module] = {}
    for path in sorted(APP.rglob("*.py")):
        name = ".".join(("app", *path.relative_to(APP).with_suffix("").parts))
        name = name.removesuffix(".__init__")
        out[name] = _Module(name, ast.parse(path.read_text(encoding="utf-8")))
    return out


class CallGraph:
    """Which functions of ``app`` reach a gate (see the module text)."""

    def __init__(self, modules: dict[str, _Module]) -> None:
        self.modules = modules
        self.by_method: dict[str, list[Node]] = {}
        for module in modules.values():
            for qualified, fn in module.functions.items():
                if "." in qualified and not self._is_stub(fn):
                    self.by_method.setdefault(qualified.rsplit(".", 1)[1], []).append(
                        (module.name, qualified)
                    )
        self.edges: dict[Node, set[Node]] = {}
        self.gates: set[Node] = set()
        for module in modules.values():
            for qualified, fn in module.functions.items():
                node = (module.name, qualified)
                self.edges[node] = self._calls(module, qualified, fn)
                if self._is_gate(fn):
                    self.gates.add(node)
        self.reaching = self._reaching()

    @staticmethod
    def _is_stub(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """``def f(...): ...`` (a protocol): it stands for whatever the object really is."""
        return len(fn.body) == 1 and (
            isinstance(fn.body[0], ast.Expr)
            and isinstance(fn.body[0].value, ast.Constant)
            and fn.body[0].value.value is Ellipsis
        )

    @staticmethod
    def _is_gate(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Raise) and sub.exc is not None:
                target = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                if isinstance(target, ast.Name) and target.id == GATE_RAISE:
                    return True
            if isinstance(sub, ast.Call):
                func = sub.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                if name in GATE_CALLS:
                    return True
        return False

    def _calls(
        self, module: _Module, qualified: str, fn: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> set[Node]:
        owner = qualified.rsplit(".", 1)[0] if "." in qualified else None
        found: set[Node] = set()
        for sub in ast.walk(fn):
            if not isinstance(sub, ast.Call):
                continue
            func = sub.func
            if isinstance(func, ast.Name):
                if func.id in module.functions:
                    found.add((module.name, func.id))
                elif func.id in module.imported_names:
                    found.add(module.imported_names[func.id])
            elif isinstance(func, ast.Attribute):
                base = func.value
                if isinstance(base, ast.Name) and base.id in module.imported_modules:
                    found.add((module.imported_modules[base.id], func.attr))
                    continue
                if isinstance(base, ast.Name) and base.id in {"self", "cls"} and owner:
                    own = f"{owner}.{func.attr}"
                    if own in module.functions:
                        found.add((module.name, own))
                        continue
                # A method on some object: followed only when one class of ``app`` has it. A name
                # many classes share (``send``, ``start``, ``search``) says nothing of which one
                # is meant, and following all of them lists every route that reads a plugin.
                candidates = self.by_method.get(func.attr, ())
                if len(candidates) == 1:
                    found.add(candidates[0])
        return found

    def explain(self, start: Node) -> str:
        """The shortest chain of calls from ``start`` to a gate (for the failure message)."""
        queue: list[list[Node]] = [[start]]
        seen = {start}
        while queue:
            chain = queue.pop(0)
            if chain[-1] in self.gates:
                return " -> ".join(f"{m.removeprefix('app.')}:{q}" for m, q in chain)
            for nxt in sorted(self.edges.get(chain[-1], ())):
                if nxt not in seen and nxt in self.reaching:
                    seen.add(nxt)
                    queue.append([*chain, nxt])
        return "(no chain)"

    def _reaching(self) -> set[Node]:
        reaching = set(self.gates)
        changed = True
        while changed:
            changed = False
            for node, callees in self.edges.items():
                if node not in reaching and callees & reaching:
                    reaching.add(node)
                    changed = True
        return reaching


@pytest.fixture(scope="module")
def app_and_graph() -> tuple[Any, CallGraph]:
    import os

    os.environ.setdefault("LABELYARD_SECRET_KEY", base64.urlsafe_b64encode(bytes(32)).decode())
    os.environ.setdefault("LABELYARD_PUBLIC_URL", "http://localhost:8000")
    os.environ.setdefault("LABELYARD_WEB_DIST_DIR", tempfile.gettempdir())
    os.environ.setdefault("LABELYARD_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    from app.main import create_app

    return create_app()._app, CallGraph(_modules())


def _print_starters(app: Any, graph: CallGraph) -> dict[tuple[str, str], APIRoute]:
    out: dict[tuple[str, str], APIRoute] = {}
    for route in iter_api_routes(app.routes):
        node = (route.endpoint.__module__, route.endpoint.__qualname__)
        if node not in graph.reaching:
            continue
        for method in sorted((route.methods or set()) & WRITING_METHODS):
            out[(method, route.path)] = route
    return out


def test_the_scan_finds_the_routes_it_must_and_none_that_only_touch_the_queue(
    app_and_graph: tuple[Any, CallGraph],
) -> None:
    app, graph = app_and_graph
    assert graph.gates, "no gate found: the scan reads nothing"

    found = set(_print_starters(app, graph))

    assert found >= MUST_FIND, f"routes the scan should find: {sorted(MUST_FIND - found)}"
    assert not (MUST_NOT_FIND & found), (
        f"routes listed that start no print: {MUST_NOT_FIND & found}"
    )


def test_every_route_that_can_start_a_print_documents_the_503_hub_stopping(
    app_and_graph: tuple[Any, CallGraph],
) -> None:
    app, graph = app_and_graph
    document = app.openapi()
    undocumented: list[str] = []
    for (method, path), route in sorted(_print_starters(app, graph).items()):
        operation = document["paths"][path][method.lower()]
        text = operation["responses"].get("503", {}).get("description", "")
        if "hub_stopping" not in text and "hub-stopping" not in text:
            node = (route.endpoint.__module__, route.endpoint.__qualname__)
            undocumented.append(f"{method} {path} [{graph.explain(node)}]")
    assert not undocumented, (
        "routes that can start a print and do not document the 503 `hub_stopping`:\n"
        + "\n".join(undocumented)
    )


def test_the_503_of_a_print_route_names_the_retry_after_header(
    app_and_graph: tuple[Any, CallGraph],
) -> None:
    """The text says "ask again": the header carries how long (the answer has ``Retry-After``)."""
    app, graph = app_and_graph
    document = app.openapi()
    for (method, path), _route in sorted(_print_starters(app, graph).items()):
        response = document["paths"][path][method.lower()]["responses"].get("503", {})
        assert "Retry-After" in response.get("headers", {}), f"{method} {path}"
