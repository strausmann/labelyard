# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Fetching and validating an integration picture (ADR 0078, spec 7).

Everything that depends on the connection itself (which address it went to, the Host header,
the TLS server name, an environment proxy, how much was read) runs against a real loopback
server: ``respx`` replaces the transport and could not see any of it. Every refusal test
asserts ``exc.reason``, the layer that fired, never just "some error".
"""

from __future__ import annotations

import asyncio
import datetime
import gzip
import logging
import socket
import ssl
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from app.images import fetch as fetch_module
from app.images.errors import (
    ImageError,
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamStalled,
    ImageUpstreamUnreachable,
)
from app.images.fetch import (
    MAX_BYTES,
    FetchedImage,
    NotModified,
    build_url,
    fetch_image,
    read_capped,
)
from app.images.source import ImageTarget
from app.observability.client_log_quiet import install_client_log_quiet
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from PIL import Image

from tests.helpers.loopback_http import Handler, LoopbackHTTP, ServedRequest, ServedResponse
from tests.unit.images import _crafted, _samples

JPEG = _samples.jpeg()


def target(base_url: str) -> ImageTarget:
    return ImageTarget(
        base_url=base_url, base_key="k", auth_headers=lambda: {"X-Canary-Auth": "canary-token"}
    )


def image_response(body: bytes = JPEG, content_type: str = "image/jpeg") -> ServedResponse:
    return ServedResponse(headers={"Content-Type": content_type}, body=body)


def only_image(_: ServedRequest) -> ServedResponse:
    return image_response()


class FakeResolver:
    def __init__(self, *answers: Sequence[str]) -> None:
        self._answers = list(answers)
        self.calls = 0

    async def __call__(self, host: str) -> Sequence[str]:
        index = min(self.calls, len(self._answers) - 1)
        self.calls += 1
        return self._answers[index]


async def refused(coro: object) -> ImageRefused:
    with pytest.raises(ImageRefused) as caught:
        await coro  # type: ignore[misc]
    return caught.value


# ---------------------------------------------------------------- path


@pytest.mark.parametrize(
    "path",
    [
        "http://evil.example.invalid/x.jpg",
        "https://evil.example.invalid/x.jpg",
        "//evil.example.invalid/x.jpg",
        "javascript:alert(1)",
        "c:/windows/x.jpg",
    ],
)
async def test_absolute_url_path_refused(path: str) -> None:
    resolver = FakeResolver(["127.0.0.1"])
    exc = await refused(fetch_image(target("http://127.0.0.1:9"), path, resolver=resolver))
    assert exc.reason is ImageRefusedReason.BAD_PATH
    assert resolver.calls == 0  # refused before anything was resolved or contacted


@pytest.mark.parametrize(
    "path",
    [
        "../x.jpg",
        "a/../../x.jpg",
        "a/%2e%2e/x.jpg",
        "a/%252e%252e/x.jpg",
        "a/..%2fx.jpg",
        "a/%5c..%5cx.jpg",
        "/..",
    ],
)
async def test_dotdot_path_refused(path: str) -> None:
    exc = await refused(fetch_image(target("http://127.0.0.1:9"), path))
    assert exc.reason is ImageRefusedReason.BAD_PATH


@pytest.mark.parametrize(
    "path", ["a%00b.jpg", "a%0d%0ab.jpg", "a%250ab.jpg", "a%7fb.jpg", "a%2500b.jpg", "a%C2%85b.jpg"]
)
async def test_encoded_control_character_path_refused(path: str) -> None:
    exc = await refused(fetch_image(target("http://127.0.0.1:9"), path))
    assert exc.reason is ImageRefusedReason.BAD_PATH


@pytest.mark.parametrize("path", ["", "a.jpg#frag", "a\\b.jpg", "a\x00b.jpg", "a b.jpg", "a\nb"])
async def test_scheme_authority_fragment_refused(path: str) -> None:
    exc = await refused(fetch_image(target("http://127.0.0.1:9"), path))
    assert exc.reason is ImageRefusedReason.BAD_PATH


def test_path_is_joined_to_sealed_base() -> None:
    assert (
        build_url("https://snipe.example.invalid", "uploads/a.jpg")
        == "https://snipe.example.invalid/uploads/a.jpg"
    )
    assert (
        build_url("https://snipe.example.invalid/", "/uploads/a.jpg?w=1")
        == "https://snipe.example.invalid/uploads/a.jpg?w=1"
    )
    assert (
        build_url("https://h.example.invalid/snipe/", "uploads/a.jpg")
        == "https://h.example.invalid/snipe/uploads/a.jpg"
    )


async def test_request_goes_to_the_joined_path_with_hub_headers() -> None:
    async with LoopbackHTTP(only_image) as server:
        result = await fetch_image(target(f"http://127.0.0.1:{server.port}/app/"), "up/a.jpg")
    assert isinstance(result, FetchedImage)
    (request,) = server.requests
    assert request.target == "/app/up/a.jpg"
    assert request.headers["accept-encoding"] == "identity"
    assert request.headers["x-canary-auth"] == "canary-token"
    assert request.headers["host"] == f"127.0.0.1:{server.port}"


async def test_auth_callable_cannot_override_hub_headers() -> None:
    hostile = ImageTarget(
        base_url="http://127.0.0.1:1",
        base_key="k",
        auth_headers=lambda: {"Accept-Encoding": "gzip", "Host": "evil.example.invalid"},
    )
    async with LoopbackHTTP(only_image) as server:
        hostile = ImageTarget(
            base_url=f"http://127.0.0.1:{server.port}",
            base_key="k",
            auth_headers=hostile.auth_headers,
        )
        await fetch_image(hostile, "a.jpg")
    assert server.requests[0].headers["accept-encoding"] == "identity"
    assert server.requests[0].headers["host"] == f"127.0.0.1:{server.port}"


# ---------------------------------------------------------------- redirects


def _redirecting(routes: dict[str, str], seen: list[str]) -> Handler:
    def handler(request: ServedRequest) -> ServedResponse:
        seen.append(request.target)
        if request.target in routes:
            return ServedResponse(status=302, headers={"Location": routes[request.target]})
        return image_response()

    return handler


async def test_cross_host_redirect_refused() -> None:
    seen: list[str] = []
    async with LoopbackHTTP(
        _redirecting({"/a.jpg": "http://other.example.invalid/x.jpg"}, seen)
    ) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.FOREIGN_REDIRECT
    assert seen == ["/a.jpg"]  # the foreign host was never contacted


async def test_same_host_other_port_redirect_refused() -> None:
    seen: list[str] = []
    async with LoopbackHTTP(_redirecting({}, seen)) as other:
        routes = {"/a.jpg": f"http://127.0.0.1:{other.port}/x.jpg"}
        async with LoopbackHTTP(_redirecting(routes, [])) as s:
            exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.FOREIGN_REDIRECT
    assert seen == []


async def test_same_host_redirect_followed_up_to_two() -> None:
    seen: list[str] = []
    routes = {"/a.jpg": "/b.jpg", "/b.jpg": "/c.jpg"}
    async with LoopbackHTTP(_redirecting(routes, seen)) as s:
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert isinstance(result, FetchedImage)
    assert seen == ["/a.jpg", "/b.jpg", "/c.jpg"]


async def test_third_redirect_refused() -> None:
    seen: list[str] = []
    routes = {"/a.jpg": "/b.jpg", "/b.jpg": "/c.jpg", "/c.jpg": "/d.jpg"}
    async with LoopbackHTTP(_redirecting(routes, seen)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.TOO_MANY_REDIRECTS
    assert seen == ["/a.jpg", "/b.jpg", "/c.jpg"]  # the third redirect was not followed


@pytest.mark.parametrize(
    ("location", "reason"),
    [
        ("/app/a/%2e%2e/secret.jpg", ImageRefusedReason.BAD_PATH),
        ("/app/a%2f%2e%2e%2fsecret.jpg", ImageRefusedReason.BAD_PATH),
        ("/elsewhere/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),  # leaves the base path
        # Prefix siblings of the base path are other applications behind a path router.
        ("/application/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/app-other/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/appx", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/%61pp-other/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/%2561pp-other/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/other/../application/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        # A server or router that decodes once reads these outside /app: refused in the raw
        # view and by the rule against an encoded percent sign.
        ("/%61pp/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/%2561pp/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/%2561pp", ImageRefusedReason.FOREIGN_REDIRECT),
        ("/app/%2561/x.jpg", ImageRefusedReason.FOREIGN_REDIRECT),
    ],
)
async def test_redirect_hop_target_is_validated_like_the_first_request(
    location: str, reason: ImageRefusedReason
) -> None:
    seen: list[str] = []
    async with LoopbackHTTP(_redirecting({"/app/a.jpg": location}, seen)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}/app"), "a.jpg"))
    assert exc.reason is reason
    assert seen == ["/app/a.jpg"]  # the hop was never requested


@pytest.mark.parametrize(
    "location", ["/app/a%00b.jpg", "/app/a%0d%0ab.jpg", "/app/a%7fb.jpg", "/app/a%C2%85b.jpg"]
)
async def test_redirect_hop_with_encoded_control_character_refused(location: str) -> None:
    seen: list[str] = []
    async with LoopbackHTTP(_redirecting({"/app/a.jpg": location}, seen)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}/app"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.BAD_PATH
    assert seen == ["/app/a.jpg"]


@pytest.mark.parametrize("location", ["/app/sub/x.jpg", "/app", "/app/", "/app/a%20b.jpg"])
async def test_redirect_inside_the_base_path_is_followed(location: str) -> None:
    seen: list[str] = []
    async with LoopbackHTTP(_redirecting({"/app/a.jpg": location}, seen)) as s:
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}/app"), "a.jpg")
    assert isinstance(result, FetchedImage)
    assert len(seen) == 2


async def test_redirect_without_location_is_an_upstream_failure() -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=302)) as s:
        with pytest.raises(ImageUpstreamFailed):
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")


# ---------------------------------------------------------------- address policy


async def test_private_dns_answer_refused_when_base_is_public() -> None:
    async with LoopbackHTTP(only_image) as s:
        resolver = FakeResolver(["127.0.0.1"])
        exc = await refused(
            fetch_image(
                target(f"http://snipe.example.invalid:{s.port}"), "a.jpg", resolver=resolver
            )
        )
    assert exc.reason is ImageRefusedReason.PRIVATE_ADDRESS
    assert s.requests == []


async def test_ipv4_mapped_ipv6_loopback_refused() -> None:
    async with LoopbackHTTP(only_image) as s:
        resolver = FakeResolver(["::ffff:127.0.0.1"])
        exc = await refused(
            fetch_image(
                target(f"http://snipe.example.invalid:{s.port}"), "a.jpg", resolver=resolver
            )
        )
    assert exc.reason is ImageRefusedReason.PRIVATE_ADDRESS
    assert s.requests == []


async def test_loopback_allowed_when_base_is_loopback() -> None:
    async with LoopbackHTTP(only_image) as s:
        resolver = FakeResolver(["203.0.113.5"])  # never asked for an address literal
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg", resolver=resolver)
    assert isinstance(result, FetchedImage)
    assert resolver.calls == 0


async def test_rebinding_second_dns_answer_is_never_used() -> None:
    """The name resolves to one loopback address first and to another after; only the first is used.

    The base is a ``*.localhost`` name and both answers are loopback, so both pass the policy;
    what is proved is the connection target and the single resolution, redirect included.
    """
    seen: list[str] = []
    resolver = FakeResolver(["127.0.0.1"], ["::1"])
    async with LoopbackHTTP(_redirecting({"/a.jpg": "/b.jpg"}, seen)) as s:
        result = await fetch_image(
            target(f"http://snipe.localhost:{s.port}"), "a.jpg", resolver=resolver
        )
    assert isinstance(result, FetchedImage)
    assert seen == ["/a.jpg", "/b.jpg"]  # both hops reached the server on the first answer
    assert resolver.calls == 1


async def test_name_based_loopback_base_requires_every_answer_to_be_loopback() -> None:
    async with LoopbackHTTP(only_image) as s:
        resolver = FakeResolver(["127.0.0.1", "169.254.169.254"])
        exc = await refused(
            fetch_image(target(f"http://snipe.localhost:{s.port}"), "a.jpg", resolver=resolver)
        )
    assert exc.reason is ImageRefusedReason.PRIVATE_ADDRESS
    assert s.requests == []


def _self_signed(directory: Path, name: str) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / "cert.pem", directory / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


async def test_connection_keeps_host_header_and_tls_server_name(tmp_path: Path) -> None:
    """The socket goes to the validated address; the name stays in Host, SNI and the check.

    The certificate only names ``snipe.localhost``: if the client had verified against the
    pinned IP (or sent no SNI) the handshake would fail.
    """
    name = "snipe.localhost"
    cert_path, key_path = _self_signed(tmp_path, name)
    sni: list[str | None] = []
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert_path, key_path)
    server_ctx.sni_callback = lambda _sock, server_name, _ctx: sni.append(server_name)
    client_ctx = ssl.create_default_context(cafile=str(cert_path))
    resolver = FakeResolver(["127.0.0.1"])

    async with LoopbackHTTP(only_image, ssl_context=server_ctx) as s:
        result = await fetch_image(
            target(f"https://{name}:{s.port}"), "a.jpg", resolver=resolver, tls_context=client_ctx
        )

    assert isinstance(result, FetchedImage)
    assert sni == [name]
    assert s.requests[0].headers["host"] == f"{name}:{s.port}"
    assert resolver.calls == 1


async def test_environment_proxy_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=502)) as proxy:
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
            monkeypatch.setenv(var, f"http://127.0.0.1:{proxy.port}")
        for var in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(var, raising=False)
        async with LoopbackHTTP(only_image) as s:
            result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert isinstance(result, FetchedImage)
    assert len(s.requests) == 1
    assert proxy.requests == []


# ---------------------------------------------------------------- limits, one layer each


async def test_read_capped_stops_within_one_chunk_of_the_cap() -> None:
    pulled = 0
    chunk = 1000

    async def long_body() -> AsyncIterator[bytes]:
        nonlocal pulled
        for _ in range(50):  # finite, so a missing cap fails the test instead of hanging it
            pulled += 1
            yield b"x" * chunk

    with pytest.raises(ImageRefused) as caught:
        await read_capped(long_body(), 10_000)
    assert caught.value.reason is ImageRefusedReason.TOO_LARGE
    assert pulled * chunk < 10_000 + chunk + 1


async def test_size_cap_aborts_stream_early() -> None:
    total = 64 * 1024 * 1024

    async def endless() -> AsyncIterator[bytes]:
        sent = 0
        yield b"\xff\xd8\xff"
        while sent < total:
            sent += 65_536
            yield b"\x00" * 65_536

    async with LoopbackHTTP(
        lambda _: ServedResponse(headers={"Content-Type": "image/jpeg"}, chunks=endless())
    ) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
        sent = s.bytes_sent
    assert exc.reason is ImageRefusedReason.TOO_LARGE
    assert sent < total  # the stream was abandoned, not drained


async def test_declared_length_over_cap_refused_before_reading() -> None:
    async def never() -> AsyncIterator[bytes]:
        yield b""
        raise AssertionError("the body must not be read")

    async with LoopbackHTTP(
        lambda _: ServedResponse(
            headers={"Content-Type": "image/jpeg", "Content-Length": str(MAX_BYTES + 1)},
            chunks=never(),
        )
    ) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.TOO_LARGE


async def test_content_type_not_image_refused() -> None:
    async with LoopbackHTTP(lambda _: image_response(JPEG, "text/html")) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.BAD_CONTENT_TYPE  # the body is a valid JPEG


async def test_missing_content_type_refused() -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(body=JPEG)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.BAD_CONTENT_TYPE


async def test_magic_mismatch_refused() -> None:
    async with LoopbackHTTP(lambda _: image_response(JPEG, "image/png")) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.BAD_MAGIC


async def test_svg_refused() -> None:
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>"
    async with LoopbackHTTP(lambda _: image_response(svg, "image/svg+xml; charset=utf-8")) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.SVG


async def test_svg_body_under_image_png_type_refused_by_magic() -> None:
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>"
    async with LoopbackHTTP(lambda _: image_response(svg, "image/png")) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.BAD_MAGIC


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (_samples.jpeg(), "image/jpeg"),
        (_samples.png(), "image/png"),
        (_samples.webp(), "image/webp"),
    ],
)
async def test_all_three_allowed_types_pass(body: bytes, content_type: str) -> None:
    async with LoopbackHTTP(lambda _: image_response(body, content_type + "; q=1")) as s:
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert isinstance(result, FetchedImage)
    assert result.data == body
    assert result.content_type == content_type


async def test_pixel_cap_refused_before_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    over = _samples.png((40_001, 1000), mode="1")  # 40_001_000 px, a few KiB on the wire
    decoded: list[bool] = []
    monkeypatch.setattr(Image.Image, "load", lambda *_a, **_k: decoded.append(True))
    async with LoopbackHTTP(lambda _: image_response(over, "image/png")) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.TOO_MANY_PIXELS
    assert decoded == []


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (_crafted.png(*[_crafted.inflating_chunk(b"iCCP")] * 40), "image/png"),
        (_crafted.png(*[_crafted.inflating_chunk(b"zTXt")] * 40), "image/png"),
        (b"\xff\xd8" + _crafted.jpeg_segment(0xE3, b"") * 2000 + JPEG[2:], "image/jpeg"),
        (_crafted.webp_with_chunks(_samples.webp(), 10_000), "image/webp"),
    ],
    ids=["png-profiles", "png-texts", "jpeg-segments", "webp-chunks"],
)
async def test_a_fetched_picture_is_judged_without_pillow(
    data: bytes, content_type: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fetch runs on the event loop: Pillow, which inflates header chunks, never does."""
    opened: list[int] = []
    real = Image.open

    def counting(*args: object, **kwargs: object) -> object:
        opened.append(1)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Image, "open", counting)
    async with LoopbackHTTP(lambda _: image_response(data, content_type)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason.value == "crowded_header"
    assert opened == []


async def test_decode_failure_refused() -> None:
    broken = b"\xff\xd8\xff" + b"this is not a picture"
    async with LoopbackHTTP(lambda _: image_response(broken)) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.DECODE_FAILED


async def test_encoded_body_larger_than_cap_after_identity_refused() -> None:
    """A server that compresses whenever it is allowed to: with ``identity`` it cannot."""
    decoded_body = b"\xff\xd8\xff" + b"\x00" * (MAX_BYTES + 1024)

    def handler(request: ServedRequest) -> ServedResponse:
        if "gzip" in request.headers.get("accept-encoding", ""):
            return ServedResponse(
                headers={"Content-Type": "image/jpeg", "Content-Encoding": "gzip"},
                body=gzip.compress(decoded_body),
            )
        return image_response(decoded_body)

    async with LoopbackHTTP(handler) as s:
        exc = await refused(fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg"))
    assert exc.reason is ImageRefusedReason.TOO_LARGE


# ---------------------------------------------------------------- upstream


async def test_timeout_maps_to_image_upstream_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_module, "READ_TIMEOUT", 0.2)
    async with LoopbackHTTP(lambda _: ServedResponse(delay=2.0)) as s:
        with pytest.raises(ImageUpstreamFailed):
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")


async def test_total_deadline_maps_to_image_upstream_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fetch_module, "TOTAL_TIMEOUT", 0.2)

    async def trickle() -> AsyncIterator[bytes]:
        import asyncio

        yield b"\xff\xd8\xff"
        for _ in range(100):
            await asyncio.sleep(0.05)  # every read succeeds, the whole never finishes
            yield b"\x00"

    async with LoopbackHTTP(
        lambda _: ServedResponse(headers={"Content-Type": "image/jpeg"}, chunks=trickle())
    ) as s:
        with pytest.raises(ImageUpstreamFailed):
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")


async def test_network_error_maps_to_image_upstream_failed() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(ImageUpstreamFailed):
        await fetch_image(target(f"http://127.0.0.1:{port}"), "a.jpg")


async def test_failing_auth_callable_maps_to_image_upstream_failed() -> None:
    def boom() -> dict[str, str]:
        raise RuntimeError("canary-secret-in-error")

    broken = ImageTarget(base_url="http://127.0.0.1:9", base_key="k", auth_headers=boom)
    with pytest.raises(ImageUpstreamFailed) as caught:
        await fetch_image(broken, "a.jpg")
    assert "canary" not in repr(caught.value) + str(caught.value)
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("status", [404, 410])
async def test_upstream_404_maps_to_item_image_not_found(status: int) -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=status)) as s:
        with pytest.raises(ImageNotFound) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert (caught.value.code, caught.value.status) == ("item_image_not_found", 404)


@pytest.mark.parametrize("status", [401, 403, 429, 500, 502, 503])
async def test_upstream_error_status_maps_to_image_upstream_failed(status: int) -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=status, body=b"canary")) as s:
        with pytest.raises(ImageUpstreamFailed) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert (caught.value.code, caught.value.status) == ("image_upstream_failed", 502)


async def test_etag_304_returns_not_modified() -> None:
    def handler(request: ServedRequest) -> ServedResponse:
        if request.headers.get("if-none-match") == '"v1"':
            return ServedResponse(status=304)
        return image_response()

    async with LoopbackHTTP(handler) as s:
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg", etag='"v1"')
    assert isinstance(result, NotModified)


async def test_last_modified_304_returns_not_modified() -> None:
    seen: list[str | None] = []

    def handler(request: ServedRequest) -> ServedResponse:
        seen.append(request.headers.get("if-modified-since"))
        if request.headers.get("if-modified-since") == "Tue, 15 Dec 2026 08:00:00 GMT":
            return ServedResponse(status=304)
        return image_response()

    async with LoopbackHTTP(handler) as s:
        result = await fetch_image(
            target(f"http://127.0.0.1:{s.port}"),
            "a.jpg",
            last_modified="Tue, 15 Dec 2026 08:00:00 GMT",
        )
        plain = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert isinstance(result, NotModified)
    assert seen == ["Tue, 15 Dec 2026 08:00:00 GMT", None]  # sent only when we have one
    assert isinstance(plain, FetchedImage)


async def test_304_without_a_validator_we_sent_is_an_upstream_failure() -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=304)) as s:
        with pytest.raises(ImageUpstreamFailed):
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")


async def test_validators_of_the_answer_are_returned() -> None:
    async with LoopbackHTTP(
        lambda _: ServedResponse(
            headers={
                "Content-Type": "image/jpeg",
                "ETag": '"v7"',
                "Last-Modified": "Tue, 15 Dec 2026 08:00:00 GMT",
            },
            body=JPEG,
        )
    ) as s:
        result = await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert isinstance(result, FetchedImage)
    assert result.etag == '"v7"'
    assert result.last_modified == "Tue, 15 Dec 2026 08:00:00 GMT"


# ---------------------------------------------------------------- fixed texts


async def test_error_text_never_contains_address_path_or_answer(
    caplog: pytest.LogCaptureFixture, restore_client_log_levels: None
) -> None:
    install_client_log_quiet()  # what the app does at start; nothing else raises these levels
    path_canary = "canary-path-7f3a.jpg"
    answer_canary = "canary-answer-9c1d"
    caplog.set_level(logging.DEBUG)
    caught: list[ImageError] = []

    async def collect(coro: object) -> None:
        try:
            await coro  # type: ignore[misc]
        except ImageError as exc:
            caught.append(exc)

    async with LoopbackHTTP(
        lambda r: ServedResponse(
            status=500 if "five" in r.target else 200,
            headers={"Content-Type": f"text/{answer_canary}"},
            body=answer_canary.encode(),
        )
    ) as s:
        base = f"http://127.0.0.1:{s.port}"
        await collect(fetch_image(target(base), path_canary))  # bad content type
        await collect(fetch_image(target(base), f"five/{path_canary}"))  # upstream 500
        await collect(fetch_image(target(base), f"../{path_canary}"))  # bad path
        await collect(
            fetch_image(
                target(f"http://snipe.example.invalid:{s.port}"),
                path_canary,
                resolver=FakeResolver(["127.0.0.1"]),
            )
        )  # private address
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        dead = probe.getsockname()[1]
    await collect(fetch_image(target(f"http://127.0.0.1:{dead}"), path_canary))  # network

    assert len(caught) == 5
    forbidden = (
        path_canary,
        answer_canary,
        "127.0.0.1",
        "snipe.example.invalid",
        str(s.port),
        str(dead),
        "canary-token",
    )
    for exc in caught:
        text = f"{exc!s} {exc!r} {exc.args!r} {exc.__cause__!r} {exc.__context__!r}"
        assert not [bad for bad in forbidden if bad in text], text
        assert exc.__cause__ is None
        if isinstance(exc, ImageRefused):
            assert exc.reason.value not in str(exc)  # the reason stays internal
            assert exc.reason.value not in repr(exc)
            assert exc.reason.value not in exc.args.__repr__()
    assert not [bad for bad in forbidden if bad in caplog.text]


# -------------------------------------------------- unreachable vs. answered with an error


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_a_refused_connection_is_unreachable() -> None:
    port = _free_port()
    with pytest.raises(ImageUpstreamUnreachable) as caught:
        await fetch_image(target(f"http://127.0.0.1:{port}"), "a.jpg")
    assert (caught.value.code, caught.value.status) == ("image_upstream_failed", 502)
    assert caught.value.message == ImageUpstreamFailed.message


async def test_an_unresolvable_name_is_unreachable() -> None:
    async def nothing(_host: str) -> list[str]:
        return []

    with pytest.raises(ImageUpstreamUnreachable):
        await fetch_image(target("http://gone.example.invalid"), "a.jpg", resolver=nothing)


async def test_an_error_status_is_a_plain_failure_not_unreachable() -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=500)) as s:
        with pytest.raises(ImageUpstreamFailed) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)


async def test_an_error_status_is_not_a_stall() -> None:
    async with LoopbackHTTP(lambda _: ServedResponse(status=500)) as s:
        with pytest.raises(ImageUpstreamFailed) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamStalled)


async def test_a_total_timeout_before_the_headers_is_a_stall_not_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Connected, then the app is slow with this one answer: says nothing about the app.
    monkeypatch.setattr(fetch_module, "TOTAL_TIMEOUT", 0.2)

    async def slow(_request: ServedRequest) -> ServedResponse:
        await asyncio.sleep(5)
        return ServedResponse()

    async with LoopbackHTTP(slow) as s:
        with pytest.raises(ImageUpstreamStalled) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)
    assert (caught.value.code, caught.value.message) == (
        "image_upstream_failed",
        ImageUpstreamFailed.message,
    )


async def _trickle() -> AsyncIterator[bytes]:
    yield JPEG[:16]
    while True:
        await asyncio.sleep(0.05)
        yield b"\x00"


async def test_a_total_timeout_after_the_headers_is_a_stall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fetch_module, "TOTAL_TIMEOUT", 0.3)
    handler = lambda _r: ServedResponse(  # noqa: E731
        headers={"Content-Type": "image/jpeg"}, chunks=_trickle()
    )
    async with LoopbackHTTP(handler) as s:
        with pytest.raises(ImageUpstreamStalled) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)


async def _then_silence() -> AsyncIterator[bytes]:
    yield JPEG[:16]
    await asyncio.sleep(30)
    yield b""


async def test_a_read_timeout_in_the_body_is_a_stall(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_module, "READ_TIMEOUT", 0.2)
    handler = lambda _r: ServedResponse(  # noqa: E731
        headers={"Content-Type": "image/jpeg"}, chunks=_then_silence()
    )
    async with LoopbackHTTP(handler) as s:
        with pytest.raises(ImageUpstreamStalled) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)


async def test_a_read_timeout_before_the_headers_is_a_stall(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fetch_module, "READ_TIMEOUT", 0.2)
    handler = lambda _r: ServedResponse(delay=5)  # noqa: E731
    async with LoopbackHTTP(handler) as s:
        with pytest.raises(ImageUpstreamStalled) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)


async def _broken_off() -> AsyncIterator[bytes]:
    yield JPEG[:16]


async def test_a_connection_broken_off_in_the_body_is_a_stall() -> None:
    handler = lambda _r: ServedResponse(  # noqa: E731
        headers={"Content-Type": "image/jpeg", "Content-Length": "100000"}, chunks=_broken_off()
    )
    async with LoopbackHTTP(handler) as s:
        with pytest.raises(ImageUpstreamStalled) as caught:
            await fetch_image(target(f"http://127.0.0.1:{s.port}"), "a.jpg")
    assert not isinstance(caught.value, ImageUpstreamUnreachable)


async def test_a_name_lookup_that_hangs_is_a_stall_not_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The system resolver runs on the shared thread pool: a lookup that never returns can be
    # the hub's own queue as well as the network, so it is counted, never decisive alone.
    monkeypatch.setattr(fetch_module, "TOTAL_TIMEOUT", 0.2)

    async def hanging(_host: str) -> list[str]:
        await asyncio.sleep(30)
        return []

    with pytest.raises(ImageUpstreamStalled) as caught:
        await fetch_image(target("http://slow.example.invalid"), "a.jpg", resolver=hanging)
    assert not isinstance(caught.value, ImageUpstreamUnreachable)
