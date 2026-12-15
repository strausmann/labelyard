# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The image target type and the optional image protocols (ADR 0077, ADR 0078)."""

from __future__ import annotations

import pytest
from app.images.source import Generated, ImageSource, ImageTarget, UpstreamImage, make_base_key
from app.integrations.base import ImagePlugin, ImageTargetPlugin
from app.integrations.spoolman.plugin import SpoolmanPlugin

CANARY = "canary-token-0123456789"


def _target(base: str = "https://snipe.example.invalid") -> ImageTarget:
    return ImageTarget(
        base_url=base,
        base_key=make_base_key(base, "snipeit.api_key#1"),
        auth_headers=lambda: {"Authorization": f"Bearer {CANARY}"},
    )


def test_image_target_repr_and_str_never_contain_secrets() -> None:
    target = _target()
    for text in (repr(target), str(target), f"{target}", f"{target!r}"):
        assert "snipe.example.invalid" in text
        assert CANARY not in text
        assert target.base_key not in text
        assert "Authorization" not in text


def test_image_target_calls_headers_per_request() -> None:
    calls: list[int] = []

    def headers() -> dict[str, str]:
        calls.append(1)
        return {"X-Key": str(len(calls))}

    target = ImageTarget(base_url="https://a.example.invalid", base_key="k", auth_headers=headers)
    assert target.auth_headers() == {"X-Key": "1"}
    assert target.auth_headers() == {"X-Key": "2"}


def test_base_key_changes_with_address_and_with_credential_identity() -> None:
    base = make_base_key("https://a.example.invalid", "cred-1")
    assert base == make_base_key("https://a.example.invalid", "cred-1")
    assert base != make_base_key("https://b.example.invalid", "cred-1")
    assert base != make_base_key("https://a.example.invalid", "cred-2")
    # The separator keeps the two inputs apart.
    assert make_base_key("ab", "c") != make_base_key("a", "bc")


def test_base_key_is_not_reversible_to_the_credential() -> None:
    key = make_base_key("https://a.example.invalid", CANARY)
    assert CANARY not in key
    assert "a.example.invalid" not in key
    assert len(key) == 64
    int(key, 16)  # a hex digest


def test_spoolman_plugin_has_no_image_target() -> None:
    plugin = SpoolmanPlugin()
    assert getattr(plugin, "image_target", None) is None
    assert not isinstance(plugin, ImageTargetPlugin)


class _FakeWithTarget:
    async def image(self, identifier: str) -> ImageSource | None:
        return UpstreamImage(path=f"/uploads/{identifier}.jpg")

    def image_target(self) -> ImageTarget | None:
        return _target()


class _FakeWithoutTarget:
    async def image(self, identifier: str) -> ImageSource | None:
        return Generated(png=b"\x89PNG")


def test_fake_plugin_with_target_satisfies_the_protocol() -> None:
    with_target, without = _FakeWithTarget(), _FakeWithoutTarget()
    assert isinstance(with_target, ImagePlugin)
    assert isinstance(with_target, ImageTargetPlugin)
    assert isinstance(without, ImagePlugin)
    assert not isinstance(without, ImageTargetPlugin)


def test_image_sources_are_frozen() -> None:
    with pytest.raises(AttributeError):
        UpstreamImage(path="/a").path = "/b"  # type: ignore[misc]
