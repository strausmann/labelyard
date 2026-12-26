# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Structural guardrail: every route must carry a recognised auth dependency
— or be explicitly and deliberately allowlisted here.

Why this exists (2026-08-14 security audit)
---------------------------------------------
Two REST endpoints shipped with NO auth dependency at all, while every
sibling endpoint in the same router file required one:

- ``GET /api/v1/printers/{printer_id}`` (``printers.py::get_printer``) —
  ``list_printers``, ``get_printer_status``, ``get_printer_tape``,
  ``get_printer_queue``, ``pause_printer``, ``resume_printer`` and
  ``clear_printer_queue`` all required ``ReadAuthDep``/``PrintAuthDep``; the
  single-printer detail GET did not. It leaked full printer metadata
  (including the raw ``connection`` dict — host/port/SNMP config) to any
  caller that could reach the backend, with zero credentials.
- ``POST /api/v1/jobs/{job_id}/retry`` (``jobs.py::retry_job``) — clones a
  terminal job into a fresh ``QUEUED`` job that the worker actually
  dispatches to the physical printer. ``list_jobs``, ``get_job`` and
  ``cancel_job`` in the same file all required ``read``/``print`` scope;
  ``retry_job`` (and, less severely, the ``pause``/``resume`` 501 stubs)
  did not — an unauthenticated caller could trigger real prints.

Both gaps were silent omissions (no docstring claims either is intentionally
public), unlike ``GET /api/events`` which documents "Auth: none beyond the
Pangolin proxy SSO at the network layer" right in its own module docstring,
or the ``qr.py`` landing pages which document "These routes intentionally
live outside the ``/api/`` prefix ... printed as QR payloads on physical
labels". Deliberate public-by-design routes are allowlisted below with a
pointer to where that decision is documented; anything else must resolve a
``require_read``/``require_print``/``require_admin``/``require_webhook_key``
dependency.

This test enumerates every ``APIRoute`` the real app (``app.main.create_app``)
actually mounts and fails the moment a NEW route is added without a
recognised auth dependency and without a conscious addition to the
allowlist — the guardrail fires while developing, not hopefully during
review (see ``.claude/rules/api-response-dto-boundary.md`` for the sibling
rule this generalises: enforcement belongs in the suite, upfront).
"""

from __future__ import annotations

from typing import Any

import app.models  # noqa: F401 — registers all SQLModel tables with metadata

from tests.helpers.routes import iter_api_routes

# ---------------------------------------------------------------------------
# Allowlist: routes that are deliberately reachable without an app-level
# auth dependency, and WHY. Every entry here is a conscious decision, not a
# gap — add to this list only alongside a docstring/comment at the route
# itself explaining the reasoning (matching the events.py / qr.py pattern).
# ---------------------------------------------------------------------------

_PUBLIC_BY_DESIGN: dict[tuple[str, str], str] = {
    ("GET", "/healthz"): "liveness probe — zero deps, no PII, own docstring",
    # /openapi.json is a framework-added Starlette Route (not an APIRoute) and never
    # visited here. The interactive docs are our own routes (app/web/api_docs.py).
    ("GET", "/docs"): "interactive API reference shell (Scalar) — static HTML, no data; "
    "the spec it loads is as public as /openapi.json (api_docs.py module docstring)",
    ("GET", "/docs/scalar.js"): "the Scalar bundle served by the hub instead of a CDN — "
    "a static third-party file (api_docs.py)",
    # /readiness is intentionally NOT allowlisted: it declares its own
    # Depends(require_read) and is correctly picked up as authenticated.
    ("GET", "/loc/{entity_id}"): "QR landing path — serves only the static app shell, "
    "documented public-by-design (qr.py: 'printed as QR payloads on physical labels')",
    ("GET", "/asset/{entity_id}"): "QR landing page — see qr.py module docstring",
    ("GET", "/spool/{entity_id}"): "QR landing page — see qr.py module docstring",
    ("GET", "/product/{entity_id}"): "QR landing page — see qr.py module docstring",
    ("POST", "/api/v1/auth/session"): "the sign-in itself: exchanges an API key or the "
    "bootstrap key for a session (auth_session.py); rate limited per client IP",
    ("GET", "/api/v1/info"): "the web shell and sign-in screen need version, language and "
    "auth hints before sign-in (info.py); returns no secrets, only booleans and build info",
    ("GET", "/api/v1/auth/session"): "reports whether the caller is signed in and mints a "
    "session from trusted SSO headers (auth_session.py); returns no data without a session",
}

# Dependency callables that count as "this route is authenticated". Matched
# by qualname substring so both the named singletons (require_read etc.,
# scope_deps.py) and the webhook key dependency are recognised regardless of
# how they're wired (function param vs. router-level `dependencies=[...]`).
# ``require_print_token`` (token_auth.py, #281, ADR 0027) authenticates a print-scope API
# key from the header or the URL ``token`` and refuses read and admin keys.
# ``require_kept_signature`` (kept_signature.py, #489, ADR 0085) authenticates Kept's label
# webhook by its HMAC signature alone (there is no key).
_RECOGNISED_AUTH_MARKERS = (
    "require_scope",
    "require_webhook_key",
    "require_print_token",
    "require_kept_signature",
)


def _collect_dependency_qualnames(dependant: Any) -> set[str]:
    names: set[str] = set()
    for sub in dependant.dependencies:
        fn = sub.call
        names.add(getattr(fn, "__qualname__", str(fn)))
        names |= _collect_dependency_qualnames(sub)
    return names


def _collect_dependency_calls(dependant: Any) -> set[Any]:
    calls: set[Any] = set()
    for sub in dependant.dependencies:
        calls.add(sub.call)
        calls |= _collect_dependency_calls(sub)
    return calls


def _build_real_app() -> Any:
    """Return the actual FastAPI instance app.main mounts routes on.

    ``create_app()`` returns a ``_LifespanManager`` ASGI wrapper (so httpx's
    ASGITransport, which never sends a lifespan scope, still triggers
    startup) — the real ``FastAPI`` instance is its ``._app`` attribute.
    Building routes does not touch the DB or run the lifespan, so this is
    safe to call with no environment/DB setup beyond what module import
    already requires.
    """
    from app.main import create_app

    manager = create_app()
    return manager._app


def test_every_route_has_recognised_auth_or_is_explicitly_allowlisted() -> None:
    """Fail the build the moment a route ships with no recognised auth dependency.

    This is the guardrail: it re-discovers the exact class of bug this file's
    module docstring describes (GET /api/v1/printers/{id}, POST
    /api/v1/jobs/{id}/retry) and keeps rediscovering it for every future route.
    """
    app = _build_real_app()
    routes = iter_api_routes(app.routes)
    assert routes, "expected at least one APIRoute — route discovery is broken"

    unguarded: list[str] = []
    for route in routes:
        for method in sorted(route.methods or []):
            if method == "HEAD":
                continue  # HEAD mirrors GET's auth — no separate handler
            key = (method, route.path)
            if key in _PUBLIC_BY_DESIGN:
                continue
            dep_names = _collect_dependency_qualnames(route.dependant)
            if any(marker in name for name in dep_names for marker in _RECOGNISED_AUTH_MARKERS):
                continue
            unguarded.append(f"{method} {route.path}")

    assert not unguarded, (
        "Route(s) with NO recognised auth dependency and NOT in the "
        "_PUBLIC_BY_DESIGN allowlist:\n  "
        + "\n  ".join(unguarded)
        + "\n\nEither add Depends(require_read/require_print/require_admin) "
        "(or require_webhook_key) to the route, or — only if this route is "
        "genuinely meant to be reachable without credentials — add it to "
        "_PUBLIC_BY_DESIGN in this file together with a comment at the "
        "route itself explaining why (see events.py / qr.py for the "
        "pattern)."
    )


def test_allowlist_entries_still_exist_as_routes() -> None:
    """Catch stale allowlist entries (renamed/removed routes) going forward.

    A shrinking allowlist that silently drops entries is as dangerous as a
    growing one that silently gains them — this keeps the allowlist honest.
    """
    app = _build_real_app()
    routes = iter_api_routes(app.routes)
    live_keys = {(method, route.path) for route in routes for method in route.methods or []}

    stale = [key for key in _PUBLIC_BY_DESIGN if key not in live_keys]
    assert not stale, (
        f"Allowlist entries that no longer match any live route (stale — remove or fix): {stale}"
    )


def test_the_inbox_routes_exist_and_are_guarded_not_allowlisted() -> None:
    """The print inbox API (P3 Task 6) is covered: present, authenticated, never allowlisted."""
    routes = iter_api_routes(_build_real_app().routes)
    found = {
        (method, route.path)
        for route in routes
        if route.path.startswith("/api/v1/inbox")
        for method in route.methods or []
        if method != "HEAD"
    }
    assert {
        ("GET", "/api/v1/inbox"),
        ("GET", "/api/v1/inbox/items/{item_id}/image"),
        ("POST", "/api/v1/inbox/items"),
        ("PATCH", "/api/v1/inbox/items/{item_id}"),
        ("DELETE", "/api/v1/inbox/items/{item_id}"),
        ("POST", "/api/v1/inbox/remove"),
        ("DELETE", "/api/v1/inbox"),
        ("POST", "/api/v1/inbox/print/{printer_key}"),
    } <= found
    assert not [key for key in found if key in _PUBLIC_BY_DESIGN]
    for route in routes:
        if route.path.startswith("/api/v1/inbox"):
            names = _collect_dependency_qualnames(route.dependant)
            assert any("require_scope" in name for name in names), route.path


def test_the_print_rules_routes_exist_and_need_the_admin_scope() -> None:
    """The rules admin API (P3 Task 13) is covered: present, admin-gated, never allowlisted."""
    routes = iter_api_routes(_build_real_app().routes)
    found = {
        (method, route.path)
        for route in routes
        if route.path.startswith("/api/v1/print-rules")
        for method in route.methods or []
        if method != "HEAD"
    }
    assert {
        ("GET", "/api/v1/print-rules"),
        ("PUT", "/api/v1/print-rules/{integration}/default"),
        ("POST", "/api/v1/print-rules/{integration}/rules"),
        ("PATCH", "/api/v1/print-rules/{integration}/rules/{rule_id}"),
        ("DELETE", "/api/v1/print-rules/{integration}/rules/{rule_id}"),
        ("PUT", "/api/v1/print-rules/{integration}/order"),
        ("POST", "/api/v1/print-rules/test"),
    } <= found
    assert not [key for key in found if key in _PUBLIC_BY_DESIGN]
    for route in routes:
        if route.path.startswith("/api/v1/print-rules"):
            names = _collect_dependency_qualnames(route.dependant)
            assert any("require_scope" in name for name in names), route.path
            from app.auth.scope_deps import require_admin

            assert require_admin in _collect_dependency_calls(route.dependant), route.path


def test_the_webhook_call_routes_exist_and_need_the_admin_scope() -> None:
    """The webhook call log API (P3 Task 16b) is covered: present, admin-gated, not allowlisted."""
    routes = iter_api_routes(_build_real_app().routes)
    found = {
        (method, route.path)
        for route in routes
        if route.path.startswith("/api/v1/admin/webhook-calls")
        for method in route.methods or []
        if method != "HEAD"
    }
    assert {
        ("GET", "/api/v1/admin/webhook-calls"),
        ("GET", "/api/v1/admin/webhook-calls/{call_id}"),
        ("POST", "/api/v1/admin/webhook-calls/{call_id}/replay"),
    } <= found
    assert not [key for key in found if key in _PUBLIC_BY_DESIGN]
    for route in routes:
        if route.path.startswith("/api/v1/admin/webhook-calls"):
            from app.auth.scope_deps import require_admin

            assert require_admin in _collect_dependency_calls(route.dependant), route.path


def test_the_asn_connection_routes_exist_and_need_print_for_reads_and_admin_for_writes() -> None:
    """The Paperless connection and series API (1.9.0 P4, #151): never allowlisted. A token that
    is in practice a Paperless superuser token sits behind these writes, so every write and the
    probe need ``admin``; only the list of connections and the series list are for ``print``."""
    from app.auth.scope_deps import require_admin, require_print

    routes = iter_api_routes(_build_real_app().routes)
    base = "/api/v1/asn/connections"
    printable = {
        ("GET", base),
        ("GET", base + "/{connection}/series"),
        # The numbers API of Task 27 sits under the same path; its own test checks it.
        ("GET", base + "/{connection}/series/summary"),
        ("POST", base + "/{connection}/numbers/{number}/lost"),
        ("POST", base + "/{connection}/numbers/{number}/release"),
        # The prefix check of Task 29: the badge reads, the confirmation is a print-scope write.
        ("GET", base + "/{connection}/prefix-check"),
        ("POST", base + "/{connection}/prefix-confirmation"),
    }
    admin_only = {
        ("POST", base),
        ("GET", base + "/{connection}"),
        ("PATCH", base + "/{connection}"),
        ("DELETE", base + "/{connection}"),
        ("POST", base + "/{connection}/probe"),
        ("POST", base + "/{connection}/series"),
        ("PATCH", base + "/{connection}/series/{series_id}"),
        ("DELETE", base + "/{connection}/series/{series_id}"),
    }
    found = {
        (method, route.path)
        for route in routes
        if route.path.startswith(base)
        for method in route.methods or []
        if method != "HEAD"
    }
    assert found == printable | admin_only
    assert not [key for key in found if key in _PUBLIC_BY_DESIGN]
    for route in routes:
        if not route.path.startswith(base):
            continue
        for method in route.methods or []:
            if method == "HEAD":
                continue
            wanted = require_print if (method, route.path) in printable else require_admin
            assert wanted in _collect_dependency_calls(route.dependant), (method, route.path)


def test_the_asn_number_routes_need_the_print_scope_and_no_other() -> None:
    """The numbers API (1.9.0 P4, #151, Task 27): the free-number lists and the two actions on one
    number are for a key that can print (never ``read``, never ``inbox``), and none is allowlisted.
    The series summary and the two actions sit under ``/connections`` and are checked here too."""
    from app.auth.scope_deps import require_print

    routes = iter_api_routes(_build_real_app().routes)
    base = "/api/v1/asn/connections/{connection}"
    expected = {
        ("GET", "/api/v1/asn/numbers"),
        ("GET", base + "/series/summary"),
        ("POST", base + "/numbers/{number}/lost"),
        ("POST", base + "/numbers/{number}/release"),
    }
    found = {
        (method, route.path)
        for route in routes
        for method in route.methods or []
        if (method, route.path) in expected
    }
    assert found == expected
    assert not [key for key in found if key in _PUBLIC_BY_DESIGN]
    for route in routes:
        for method in route.methods or []:
            if (method, route.path) in expected:
                assert require_print in _collect_dependency_calls(route.dependant), (
                    method,
                    route.path,
                )
