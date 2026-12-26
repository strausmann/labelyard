# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``GET /api/v1/lookup/{app}/{id}/image`` and ``DELETE /api/v1/lookup/{app}/image-cache``.

The route owns the mapping to fixed texts and the headers; the service and cache under it
are the real ones (fake plugin, fake ``fetch_image``), so a failure shows which layer fired.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.api.routes import lookup_image
from app.images import decode as decode_module
from app.images import service as service_module
from app.images.cache import ImageCache
from app.images.encode import EncodedImage
from app.images.errors import (
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
)
from app.images.fetch import FetchedImage
from app.images.service import ImageService
from app.images.source import Generated, ImageSource, ImageTarget, UpstreamImage
from app.models.api_key import ApiKey
from app.services import lookup_gate
from app.services import rate_limiter as rate_limiter_module
from httpx import AsyncClient
from sqlalchemy import select
from sqlmodel import col

from tests.unit.images import _samples

JPEG = _samples.jpeg()
CANARY_ADDRESS = "https://canary-app.example.invalid"
CANARY_TOKEN = "canary-token-0123"
CANARY_TEXT = "canary-upstream-answer"
Served = Callable[..., ImageService]
FIXED = {
    "item_image_not_found": (404, "The item has no image."),
    "image_refused": (502, "The image was refused."),
    "image_upstream_failed": (502, "The image could not be fetched."),
}


class Plugin:
    name = "snipeit"
    display_name = "Snipe-IT"

    def __init__(self, source: ImageSource | None = None) -> None:
        self.source = UpstreamImage("/pic/1.jpg") if source is None else source
        self.raises: Exception | None = None

    async def image(self, identifier: str) -> ImageSource | None:
        if self.raises is not None:
            raise self.raises
        return self.source

    def image_target(self) -> ImageTarget:
        return ImageTarget(CANARY_ADDRESS, "k1", lambda: {"Authorization": CANARY_TOKEN})


class Bare:
    name = "snipeit"
    display_name = "Snipe-IT"


async def insert_key(scopes: list[str], *, rate: int = 600) -> str:
    import app.db.engine as engine_module

    plaintext = f"lh_pat_{uuid4().hex}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    async with engine_module.async_session() as s:
        s.add(
            ApiKey(
                name=f"image-{uuid4().hex[:6]}",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=scopes,
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=rate,
            )
        )
        await s.commit()
    return plaintext


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Served:
    """Install an image service over ``plugin`` for the route; returns the installer."""

    def install(plugin: Any) -> ImageService:
        cache = ImageCache(tmp_path / "cache", budget_bytes=10**7, ttl=86_400, share_percent=100)
        service = ImageService(cache, get_plugin=lambda _name: plugin)
        monkeypatch.setattr(lookup_image, "_service", lambda _request: service)
        return service

    return install


def good_fetch(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    async def fetch(*_a: Any, **_k: Any) -> FetchedImage:
        calls.append(1)
        return FetchedImage(JPEG, "image/jpeg", "u1", None)

    monkeypatch.setattr(service_module, "fetch_image", fetch)
    return calls


def failing_fetch(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    async def fetch(*_a: Any, **_k: Any) -> FetchedImage:
        raise error

    monkeypatch.setattr(service_module, "fetch_image", fetch)


# --- scopes -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_image_requires_read_scope(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = good_fetch(monkeypatch)
    served(Plugin())
    assert (await api_client_with_seed.get("/api/v1/lookup/snipeit/1/image")).status_code == 401
    assert calls == []
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 200, resp.text
    assert resp.content


@pytest.mark.asyncio
async def test_inbox_scope_key_refused(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = good_fetch(monkeypatch)
    served(Plugin())
    key = await insert_key(["inbox"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 403
    assert calls == []  # nothing was fetched for a caller that may not read


@pytest.mark.asyncio
async def test_purge_requires_admin(api_client_with_seed: AsyncClient, served: Served) -> None:
    service = served(Plugin())
    service.cache.put("snipeit", "1", "thumb", b"x", "image/webp", None, "k1")
    url = "/api/v1/lookup/snipeit/image-cache"
    assert (await api_client_with_seed.delete(url)).status_code == 401
    read = await insert_key(["read"])
    assert (
        await api_client_with_seed.delete(url, headers={"X-Label-Hub-Key": read})
    ).status_code == 403
    assert service.cache.get("snipeit", "1", "thumb", "k1") is not None  # not purged
    admin = await insert_key(["admin"])
    resp = await api_client_with_seed.delete(url, headers={"X-Label-Hub-Key": admin})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"removed": 2, "failed": 0}
    assert service.cache.get("snipeit", "1", "thumb", "k1") is None


@pytest.mark.asyncio
async def test_purge_disk_error_is_a_fixed_500(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = served(Plugin())
    service.cache.put("snipeit", "1", "thumb", b"x", "image/webp", None, "k1")
    real_unlink = Path.unlink

    def failing(self: Path, *a: Any, **k: Any) -> None:
        if self.suffix == ".webp":
            raise OSError("canary disk text")
        real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", failing)
    admin = await insert_key(["admin"])
    resp = await api_client_with_seed.delete(
        "/api/v1/lookup/snipeit/image-cache", headers={"X-Label-Hub-Key": admin}
    )
    assert resp.status_code == 500
    assert resp.json()["detail"] == {
        "error_code": "image_cache_purge_failed",
        "error_message": "Part of the image cache could not be removed.",
    }
    assert "canary" not in resp.text


# --- the answer ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_headers(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_fetch(monkeypatch)
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image?size=detail", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 200
    # Asked anew on every use, so the browser cannot show it after signing out.
    assert resp.headers["cache-control"] == "private, no-cache"
    assert resp.headers["etag"].startswith('"') and resp.headers["etag"].endswith('"')
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-security-policy"] == "default-src 'none'"
    assert resp.headers["content-disposition"] == "inline"
    assert resp.headers["content-type"] == "image/webp"


@pytest.mark.asyncio
async def test_if_none_match_gives_304(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_fetch(monkeypatch)
    served(Plugin())
    key = await insert_key(["read"])
    headers = {"X-Label-Hub-Key": key}
    first = await api_client_with_seed.get("/api/v1/lookup/snipeit/1/image", headers=headers)
    again = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image",
        headers={**headers, "If-None-Match": first.headers["etag"]},
    )
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == first.headers["etag"]
    assert again.headers["cache-control"] == "private, no-cache"
    other = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={**headers, "If-None-Match": '"nope"'}
    )
    assert other.status_code == 200


@pytest.mark.asyncio
async def test_generated_image_is_served_as_png(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def must_not_fetch(*_a: Any, **_k: Any) -> Any:
        pytest.fail("a generated image is not fetched")

    monkeypatch.setattr(service_module, "fetch_image", must_not_fetch)
    served(Plugin(Generated(b"\x89PNG\r\n\x1a\nbytes")))
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content == b"\x89PNG\r\n\x1a\nbytes"


@pytest.mark.asyncio
async def test_generated_image_is_served_per_size(
    api_client_with_seed: AsyncClient, served: Served
) -> None:
    served(Plugin(Generated(b"thumb-bytes", detail_png=b"detail-bytes")))
    key = await insert_key(["read"])
    headers = {"X-Label-Hub-Key": key}
    thumb = await api_client_with_seed.get("/api/v1/lookup/snipeit/1/image", headers=headers)
    detail = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image?size=detail", headers=headers
    )
    assert (thumb.content, detail.content) == (b"thumb-bytes", b"detail-bytes")


@pytest.mark.asyncio
async def test_missing_image_is_404_item_image_not_found(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing_fetch(monkeypatch, ImageNotFound())
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == {
        "error_code": "item_image_not_found",
        "error_message": FIXED["item_image_not_found"][1],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", list(ImageRefusedReason))
async def test_refused_image_is_a_fixed_text_not_the_reason(
    api_client_with_seed: AsyncClient,
    served: Served,
    monkeypatch: pytest.MonkeyPatch,
    reason: ImageRefusedReason,
) -> None:
    failing_fetch(monkeypatch, ImageRefused(reason))
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 502
    assert resp.json()["detail"] == {
        "error_code": "image_refused",
        "error_message": FIXED["image_refused"][1],
    }
    assert reason.value not in resp.text


@pytest.mark.asyncio
async def test_upstream_error_is_502_fixed_text(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing_fetch(monkeypatch, ImageUpstreamFailed())
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 502
    assert resp.json()["detail"] == {
        "error_code": "image_upstream_failed",
        "error_message": FIXED["image_upstream_failed"][1],
    }


@pytest.mark.asyncio
async def test_a_plugin_error_is_a_fixed_502_too(
    api_client_with_seed: AsyncClient, served: Served
) -> None:
    plugin = Plugin()
    plugin.raises = RuntimeError(f"{CANARY_ADDRESS}/api {CANARY_TEXT} {CANARY_TOKEN}")
    served(plugin)
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 502
    assert resp.json()["detail"]["error_code"] == "image_upstream_failed"


@pytest.mark.asyncio
async def test_no_token_address_or_upstream_text_in_response_or_logs(
    api_client_with_seed: AsyncClient,
    served: Served,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    plugin = Plugin()
    served(plugin)
    key = await insert_key(["read"])
    leaky = f"{CANARY_ADDRESS}/pic/1.jpg {CANARY_TEXT} {CANARY_TOKEN}"
    bodies: list[str] = []
    with caplog.at_level(logging.DEBUG):
        for error in (ImageRefused(ImageRefusedReason.SVG), ImageUpstreamFailed(), ImageNotFound()):
            failing_fetch(monkeypatch, error)
            service = lookup_image._service(None)  # type: ignore[arg-type]
            service.cache._negative.clear()
            resp = await api_client_with_seed.get(
                "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
            )
            bodies.append(resp.text)
        plugin.raises = RuntimeError(leaky)
        resp = await api_client_with_seed.get(
            "/api/v1/lookup/snipeit/2/image", headers={"X-Label-Hub-Key": key}
        )
        bodies.append(resp.text)
    for text in (*bodies, caplog.text):
        for canary in (CANARY_ADDRESS, CANARY_TOKEN, CANARY_TEXT, "/pic/1.jpg", "canary-app"):
            assert canary not in text, canary


@pytest.mark.asyncio
async def test_unknown_size_is_422(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = good_fetch(monkeypatch)
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image?size=huge", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 422
    assert calls == []


@pytest.mark.asyncio
async def test_unknown_app_is_422(api_client_with_seed: AsyncClient, served: Served) -> None:
    served(Plugin())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/nosuchapp/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_plugin_without_image_is_404(
    api_client_with_seed: AsyncClient, served: Served
) -> None:
    served(Bare())
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "item_image_not_found"


@pytest.mark.asyncio
async def test_image_counts_as_one_request_of_its_caller(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_fetch(monkeypatch)
    served(Plugin())
    key = await insert_key(["read"], rate=1)  # ten pictures a minute
    headers = {"X-Label-Hub-Key": key}
    statuses = [
        (
            await api_client_with_seed.get(f"/api/v1/lookup/snipeit/{n}/image", headers=headers)
        ).status_code
        for n in range(1, 12)
    ]
    assert statuses == [200] * 10 + [429]  # one token each, not one per upstream call


# --- work bounds (ADR 0069) -----------------------------------------------------------


@pytest.mark.asyncio
async def test_image_route_work_bounds_deadline_and_gate(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    served(Plugin())
    key = await insert_key(["read"])
    headers = {"X-Label-Hub-Key": key}
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.3)

    # (1) a hanging upstream ends at the deadline as the fixed upstream failure
    async def hanging(*_a: Any, **_k: Any) -> FetchedImage:
        await asyncio.sleep(30)
        raise AssertionError("unreachable")

    monkeypatch.setattr(service_module, "fetch_image", hanging)
    resp = await asyncio.wait_for(
        api_client_with_seed.get("/api/v1/lookup/snipeit/1/image", headers=headers), timeout=5
    )
    assert resp.status_code == 502
    assert resp.json()["detail"]["error_code"] == "image_upstream_failed"

    # (2) with every lookup_gate slot taken the request waits for one and runs out of time
    calls = good_fetch(monkeypatch)
    gate = lookup_gate.lookup_gate()
    for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
        await gate.acquire()
    try:
        resp = await asyncio.wait_for(
            api_client_with_seed.get("/api/v1/lookup/snipeit/9/image", headers=headers), timeout=5
        )
    finally:
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            gate.release()
    assert resp.status_code == 502
    assert calls == []  # it never got to fetch


@pytest.mark.asyncio
async def test_unconfigured_integration_is_503_fixed_text(
    api_client_with_seed: AsyncClient, served: Served
) -> None:
    from app.services.errors import IntegrationNotConfiguredError

    plugin = Plugin()
    plugin.raises = IntegrationNotConfiguredError("Snipe-IT is not configured at canary-app")
    served(plugin)
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 503
    assert resp.json()["detail"] == {
        "error_code": "integration_not_configured",
        "error_message": "The integration is not set up.",
    }
    assert "canary" not in resp.text


@pytest.mark.asyncio
async def test_unregistered_app_is_404_not_a_crash(
    api_client_with_seed: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from app.integrations.registry import IntegrationNotFoundError

    def unknown(_name: str) -> Any:
        raise IntegrationNotFoundError("x")

    cache = ImageCache(tmp_path / "c", budget_bytes=10**6, ttl=86_400, share_percent=100)
    service = ImageService(cache, get_plugin=unknown)
    monkeypatch.setattr(lookup_image, "_service", lambda _request: service)
    key = await insert_key(["read"])
    resp = await api_client_with_seed.get(
        "/api/v1/lookup/snipeit/1/image", headers={"X-Label-Hub-Key": key}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "item_image_not_found"


@pytest.mark.asyncio
async def test_a_full_decode_queue_is_429_with_retry_after(
    api_client_with_seed: AsyncClient, served: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_fetch(monkeypatch)
    release = threading.Event()
    started = threading.Event()

    def held(data: bytes, size: str) -> EncodedImage:
        started.set()
        release.wait(10)
        return EncodedImage(b"done", "image/webp")

    monkeypatch.setattr(service_module, "reencode", held)
    monkeypatch.setattr(decode_module, "MAX_WAITING_DECODES", 0)
    served(Plugin())
    key = {"X-Label-Hub-Key": await insert_key(["read"])}
    url = "/api/v1/lookup/snipeit/{}/image"
    first = asyncio.ensure_future(api_client_with_seed.get(url.format(1), headers=key))
    try:
        async with asyncio.timeout(5):
            while not started.is_set():
                await asyncio.sleep(0.005)
        busy = await api_client_with_seed.get(url.format(2), headers=key)
    finally:
        release.set()
    assert (await first).status_code == 200
    assert busy.status_code == 429, busy.text
    assert busy.headers["retry-after"] == "5"
    assert busy.json()["detail"] == {
        "error_code": "rate_limit_exceeded",
        "error_message": "Too many pictures at once; try again shortly.",
        "retry_after_seconds": 5,
    }


def test_openapi_documents_503_and_304() -> None:
    from app.main import create_app

    schema = create_app()._app.openapi()
    op = schema["paths"]["/api/v1/lookup/{app}/{entity_id}/image"]["get"]
    assert {"304", "404", "422", "502", "503"} <= set(op["responses"])


# --- the picture bucket of a key ----------------------------------------------------

IMAGE_URL = "/api/v1/lookup/snipeit/1/image"
NORMAL_URL = "/api/v1/printers"


@pytest.fixture
def frozen_buckets(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Empty buckets on a clock that stands still: what is taken does not come back."""
    monkeypatch.setattr(rate_limiter_module, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    rate_limiter_module._rate_limiter.clear()
    # The sign-in bucket reads the same clock: a time from before the freeze must not stay.
    rate_limiter_module._sign_in_rate_limiter.clear()
    yield rate_limiter_module._rate_limiter
    rate_limiter_module._rate_limiter.clear()
    rate_limiter_module._sign_in_rate_limiter.clear()


@pytest.fixture
def pictures(served: Served, monkeypatch: pytest.MonkeyPatch) -> None:
    good_fetch(monkeypatch)
    served(Plugin())


async def _key_headers(client: AsyncClient, caller: str, *, rate: int) -> dict[str, str]:
    """The headers of a key caller, or none after signing the client in with that key."""
    # Signing in needs a ``print`` key.
    key = await insert_key(["read" if caller == "header" else "print"], rate=rate)
    if caller == "header":
        return {"X-Label-Hub-Key": key}
    assert (await client.post("/api/v1/auth/session", json={"key": key})).status_code == 204
    rate_limiter_module._rate_limiter.clear()  # the sign-in is not what is counted here
    return {}


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", ["header", "session"])
async def test_pictures_leave_the_keys_request_bucket_full(
    api_client_with_seed: AsyncClient, pictures: None, frozen_buckets: Any, caller: str
) -> None:
    headers = await _key_headers(api_client_with_seed, caller, rate=60)
    for _ in range(60):
        assert (await api_client_with_seed.get(IMAGE_URL, headers=headers)).status_code == 200

    normal = [
        (await api_client_with_seed.get(NORMAL_URL, headers=headers)).status_code for _ in range(61)
    ]

    assert normal == [200] * 60 + [429]


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", ["header", "session"])
async def test_the_picture_bucket_holds_ten_times_the_keys_limit(
    api_client_with_seed: AsyncClient, pictures: None, frozen_buckets: Any, caller: str
) -> None:
    headers = await _key_headers(api_client_with_seed, caller, rate=60)
    for _ in range(600):
        assert (await api_client_with_seed.get(IMAGE_URL, headers=headers)).status_code == 200

    refused = await api_client_with_seed.get(IMAGE_URL, headers=headers)

    assert refused.status_code == 429, refused.text
    detail = refused.json()["detail"]
    assert detail["error_code"] == "rate_limit_exceeded"
    assert "600 pictures/minute" in detail["error_message"]
    assert "prints" not in detail["error_message"]
    assert int(refused.headers["retry-after"]) >= 1
    # Requests of every other route are still counted apart.
    assert (await api_client_with_seed.get(NORMAL_URL, headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_revoking_a_key_drops_both_of_its_buckets(
    api_client_with_seed: AsyncClient, pictures: None, frozen_buckets: Any
) -> None:
    import app.db.engine as engine_module

    headers = await _key_headers(api_client_with_seed, "header", rate=60)
    admin = {"X-Label-Hub-Key": await insert_key(["admin"])}
    assert (await api_client_with_seed.get(IMAGE_URL, headers=headers)).status_code == 200
    assert (await api_client_with_seed.get(NORMAL_URL, headers=headers)).status_code == 200
    async with engine_module.async_session() as s:
        prefix = headers["X-Label-Hub-Key"][:16]
        found = await s.execute(select(col(ApiKey.id)).where(col(ApiKey.key_prefix) == prefix))
        key_id = found.scalar_one()

    def held() -> list[object]:
        return [name for name in frozen_buckets._buckets if str(key_id) in str(name)]

    assert len(held()) == 2
    revoked = await api_client_with_seed.delete(f"/api/v1/admin/api-keys/{key_id}", headers=admin)
    assert revoked.status_code == 204, revoked.text
    assert held() == []
