# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Unit tests for scope fail-closed behavior — Phase 7c Fixes B and C.

Fix B: _scope_satisfies must raise ValueError for unknown scopes (not silently
       fall back to granting access).

Fix C: A key with scopes=[] must return 401 — not get implicit 'read' access
       from a defaulted effective_scope.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

# --------------------------------------------------------------------------
# Fix B: _scope_satisfies must be fail-closed for unknown scopes
# --------------------------------------------------------------------------


def test_scope_satisfies_raises_for_unknown_scope():
    """_scope_satisfies raises ValueError for an unknown key_scope (Fix B).

    Previously returned a fallback that could grant implicit access.
    Now it must raise ValueError so the caller gets a 403/401 response.
    """
    from app.auth.dependencies import _scope_satisfies

    with pytest.raises(ValueError, match="Unknown scope"):
        _scope_satisfies("unknown_scope_xyz", "read")


def test_scope_satisfies_raises_for_empty_string_scope():
    """Empty string is not a valid scope — must raise ValueError (Fix B)."""
    from app.auth.dependencies import _scope_satisfies

    with pytest.raises(ValueError, match="Unknown scope"):
        _scope_satisfies("", "read")


def test_scope_satisfies_known_scopes_still_work():
    """Known scope values continue to work correctly after Fix B."""
    from app.auth.dependencies import _scope_satisfies

    assert _scope_satisfies("admin", "read") is True
    assert _scope_satisfies("admin", "print") is True
    assert _scope_satisfies("admin", "admin") is True
    assert _scope_satisfies("print", "read") is True
    assert _scope_satisfies("print", "print") is True
    assert _scope_satisfies("print", "admin") is False
    assert _scope_satisfies("read", "read") is True
    assert _scope_satisfies("read", "print") is False
    assert _scope_satisfies("read", "admin") is False


# --------------------------------------------------------------------------
# Fix C: key with empty scopes list must return 401, not implicit read
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_key_with_empty_scopes_returns_401():
    """An API key with scopes=[] must be rejected with 401 (Fix C).

    Previously, effective_scope defaulted to 'read', granting implicit
    read access to keys that have no scopes assigned. Now it must 401.
    """
    import bcrypt
    from app.models.api_key import ApiKey
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlmodel import SQLModel

    plaintext = "lh_pat_empty_scopes_test_c_001aa"
    prefix = plaintext[:16]
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()

    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    factory = async_sessionmaker(eng, expire_on_commit=False)

    async with factory() as s:
        key = ApiKey(
            name="no-scopes",
            key_hash=hashed,
            key_prefix=prefix,
            scopes=[],  # explicitly empty — no access
            allowed_printer_ids=[],
            enabled=True,
        )
        s.add(key)
        await s.commit()

    from app.auth.dependencies import require_scope
    from app.config import Settings
    from app.db.session import get_session
    from fastapi import Depends, FastAPI

    settings = Settings(_env_file=None)
    app_t = FastAPI()

    @app_t.get("/test")
    async def ep(ctx=Depends(require_scope("read", settings=settings))):
        return {"scope": ctx.scope}

    async def _session():
        async with factory() as s:
            yield s

    app_t.dependency_overrides[get_session] = _session

    async with AsyncClient(transport=ASGITransport(app=app_t), base_url="http://t") as client:
        resp = await client.get("/test", headers={"X-Label-Hub-Key": plaintext})

    # Must be 401 (or 403) — NOT 200 with implicit read scope
    assert resp.status_code in (401, 403), (
        f"Expected 401/403 for key with empty scopes, got {resp.status_code}"
    )
    await eng.dispose()


# --------------------------------------------------------------------------
# Scope ``inbox``: the lowest scope, below ``read``
# --------------------------------------------------------------------------


def test_inbox_hierarchy():
    from app.auth.dependencies import _scope_satisfies

    for higher in ("read", "print", "admin"):
        assert _scope_satisfies(higher, "inbox") is True
    assert _scope_satisfies("inbox", "inbox") is True
    # The lowest scope grants nothing above itself.
    for required in ("read", "print", "admin"):
        assert _scope_satisfies("inbox", required) is False


def test_cli_scopes_start_with_inbox():
    from app import cli
    from app.auth.dependencies import _SCOPE_ORDER

    assert _SCOPE_ORDER[0] == "inbox"
    assert cli._SCOPES[0] == "inbox"


async def _key_request(scopes: list[str], required: str, dependency=None):
    """Send one request with a fresh key holding ``scopes`` to a route needing ``required``.

    ``dependency`` replaces the freshly built ``require_scope(required)`` (used to run the
    real named singletons).
    """
    import bcrypt
    from app.auth.dependencies import require_scope
    from app.config import Settings
    from app.db.session import get_session
    from app.models.api_key import ApiKey
    from fastapi import Depends, FastAPI
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlmodel import SQLModel

    plaintext = "lh_pat_inbox_scope_test_0001aa"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    factory = async_sessionmaker(eng, expire_on_commit=False)
    async with factory() as s:
        s.add(
            ApiKey(
                name="inbox-scope",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=scopes,
                allowed_printer_ids=[],
                enabled=True,
            )
        )
        await s.commit()

    settings = Settings(_env_file=None)
    app_t = FastAPI()

    @app_t.get("/test")
    async def ep(ctx=Depends(dependency or require_scope(required, settings=settings))):  # type: ignore[arg-type]
        return {"scope": ctx.scope}

    async def _session():
        async with factory() as s:
            yield s

    app_t.dependency_overrides[get_session] = _session
    async with AsyncClient(transport=ASGITransport(app=app_t), base_url="http://t") as client:
        resp = await client.get("/test", headers={"X-Label-Hub-Key": plaintext})
    await eng.dispose()
    return resp


@pytest.mark.asyncio
async def test_inbox_only_key_gets_scope_inbox():
    resp = await _key_request(["inbox"], "inbox")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"scope": "inbox"}


@pytest.mark.asyncio
async def test_inbox_plus_read_key_gets_scope_read():
    resp = await _key_request(["inbox", "read"], "inbox")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"scope": "read"}


@pytest.mark.asyncio
async def test_inbox_key_is_refused_on_read_route():
    resp = await _key_request(["inbox"], "read")
    assert resp.status_code == 403
    assert resp.json()["detail"]["error_code"] == "insufficient_scope"


@pytest.mark.asyncio
async def test_unknown_scopes_are_still_key_no_scopes():
    resp = await _key_request(["bogus"], "inbox")
    assert resp.status_code == 401
    assert resp.json()["detail"]["error_code"] == "key_no_scopes"


@pytest.mark.asyncio
async def test_require_inbox_singleton_admits_an_inbox_key_and_refuses_a_keyless_scope():
    """The real ``require_inbox`` (the one the inbox routes use) behaves as the lowest scope."""
    from app.auth.scope_deps import require_inbox

    resp = await _key_request(["inbox"], "inbox", dependency=require_inbox)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"scope": "inbox"}
    resp = await _key_request([], "inbox", dependency=require_inbox)
    assert resp.status_code == 401


def test_scope_levels_are_defined_in_one_place():
    """``Scope``, the hierarchy and the effective scope all follow ``_SCOPE_ORDER``.

    A new level added to one copy and forgotten in another breaks this test, not a key at runtime.
    """
    from typing import get_args

    from app.auth.dependencies import _SCOPE_HIERARCHY, _SCOPE_ORDER, Scope, effective_scope

    assert get_args(Scope) == tuple(_SCOPE_ORDER)
    assert set(_SCOPE_HIERARCHY) == set(_SCOPE_ORDER)
    for i, level in enumerate(_SCOPE_ORDER):
        assert _SCOPE_HIERARCHY[level] == list(reversed(_SCOPE_ORDER[: i + 1]))
        assert effective_scope([level]) == level
    assert effective_scope(list(_SCOPE_ORDER)) == _SCOPE_ORDER[-1]
    assert effective_scope(["bogus"]) is None
