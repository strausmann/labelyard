# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stripped file is rebuilt from whole parts and checked again before Pillow sees it
(ADR 0099): taking a part out must never make a new one out of what stood around it."""

from __future__ import annotations

import io
import random
import struct

import pytest
from app.images import strip
from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import read_header
from app.images.strip import strip_metadata
from PIL import Image

from tests.unit.images import _crafted

_APP = _crafted.jpeg_segment(0xE1, b"")
_COMMENT = _crafted.jpeg_segment(0xFE, b"")
_SCAN_HEADER_WITHOUT_FF = _crafted.jpeg_segment(0xDA, b"\x01\x01\x00\x01\x3f\x00")[1:]

_JOINS = {
    "fill, segment, scan header": b"\xff" + _APP + _SCAN_HEADER_WITHOUT_FF + b"\x00",
    "several segments in a row": b"\xff\xff" + _APP + _COMMENT + _APP + _SCAN_HEADER_WITHOUT_FF,
    "fill, segment, end of picture": b"\xff" + _APP + b"\xd9\x00",
    "fill between segments": b"\xff" + _APP + b"\xff\xff" + _COMMENT + _SCAN_HEADER_WITHOUT_FF,
}


def _scans(data: bytes) -> int:
    return data.count(b"\xff\xda")


def _places(data: bytes) -> dict[str, int]:
    first = data.index(b"\xff\xda")
    second = data.index(b"\xff\xda", first + 2)
    return {"start of scan data": first + 10, "between scans": second, "before end": len(data) - 2}


@pytest.mark.parametrize("place", ["start of scan data", "between scans", "before end"])
@pytest.mark.parametrize("join", sorted(_JOINS))
def test_taking_a_segment_out_makes_no_new_marker(join: str, place: str) -> None:
    plain = _crafted.progressive_jpeg(64, 64, 3)
    at = _places(plain)[place]
    source = plain[:at] + _JOINS[join] + plain[at:]

    rebuilt, _ = strip._rebuild(source, "JPEG")

    assert _scans(rebuilt) <= _scans(source)
    assert rebuilt.count(b"\xff\xd9") == 1 and rebuilt.endswith(b"\xff\xd9")
    assert read_header(rebuilt) == read_header(source)


def test_hundreds_of_hidden_scan_headers_stay_hidden() -> None:
    plain = _crafted.progressive_jpeg(64, 64, 2)
    source = plain[:-2] + _JOINS["fill, segment, scan header"] * 300 + plain[-2:]
    assert _scans(strip_metadata(source).data) == 2


@pytest.mark.parametrize(
    "stripped",
    [
        _crafted.progressive_jpeg(32, 64, 3),  # another size
        _crafted.png(),  # another type
        _crafted.progressive_jpeg(64, 64, 300),  # too many scans
        b"\xff\xd8 broken",
    ],
    ids=["size", "type", "scans", "broken"],
)
def test_what_pillow_would_get_is_checked(stripped: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(strip, "_rebuild", lambda data, kind: (stripped, 1))
    with pytest.raises(ImageRefused):
        strip_metadata(_crafted.progressive_jpeg(64, 64, 3))


def _riff(*chunks: tuple[bytes, bytes]) -> bytes:
    body = b"WEBP" + b"".join(
        kind + struct.pack("<I", len(data)) + data + b"\x00" * (len(data) & 1)
        for kind, data in chunks
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _animation() -> bytes:
    out = io.BytesIO()
    first, second = Image.new("RGB", (16, 8), "red"), Image.new("RGB", (16, 8), "blue")
    exif = Image.Exif()
    exif[0x010F] = "CanarySecretPlace"
    first.save(
        out, "WEBP", save_all=True, append_images=[second], lossless=True, exif=exif, duration=10
    )
    return out.getvalue()


def test_nothing_foreign_stays_inside_a_webp_frame() -> None:
    """libwebp reads an unknown chunk inside a frame as a chunk of the file."""
    source = _animation()
    at = source.index(b"ANMF")
    length = struct.unpack("<I", source[at + 4 : at + 8])[0]
    frame = source[at + 8 : at + 8 + length]
    nested = _riff((b"EXIF", b"CanaryInside"), (b"ANMF", frame), (b"ICCP", b"CanaryProfile"))[12:]
    grown = frame + nested
    body = source[8:at] + b"ANMF" + struct.pack("<I", len(grown)) + grown
    body += source[at + 8 + length :]
    source = b"RIFF" + struct.pack("<I", len(body)) + body
    assert read_header(source)

    stripped = strip_metadata(source)

    assert b"Canary" not in stripped.data
    assert stripped.data.count(b"ANMF") == 2
    with Image.open(io.BytesIO(stripped.data)) as picture:
        assert getattr(picture, "n_frames", 1) == 2
        assert not {"exif", "xmp", "icc_profile"} & set(picture.info)


def _bases() -> list[bytes]:
    picture = Image.effect_noise((40, 24), 60).convert("RGB")
    exif = Image.Exif()
    exif[0x0112] = 6

    def save(image: Image.Image, kind: str, **options: object) -> bytes:
        out = io.BytesIO()
        image.save(out, kind, **options)
        return out.getvalue()

    return [
        save(picture, "JPEG", exif=exif, comment=b"note"),
        save(picture, "JPEG", progressive=True, restart_marker_blocks=2),
        _crafted.progressive_jpeg(40, 24, 4),
        save(picture.convert("P"), "PNG", transparency=0, exif=exif),
        save(picture, "WEBP", lossless=True, exif=exif),
        _animation(),
    ]


_PIECES = (
    b"\xff",
    b"\xff\xff",
    _APP,
    _COMMENT,
    b"\xff" + _APP,
    _SCAN_HEADER_WITHOUT_FF,
    b"\xff\xd9",
    b"\xd9",
    b"\xda",
    b"\xff\xd0",
    b"\xff\x00",
    _crafted.jpeg_segment(0xDD, b"\x00\x01"),
    _crafted.png_chunk(b"tEXt", b"k\x00v"),
    b"EXIF\x02\x00\x00\x00ab",
)


def _mutated(rng: random.Random, data: bytes) -> bytes:
    out = bytearray(data)
    for _ in range(rng.randint(1, 5)):
        at = rng.randrange(len(out))
        step = rng.random()
        if step < 0.6:
            out[at:at] = rng.choice(_PIECES)
        elif step < 0.8:
            out[at] = rng.randrange(256)
        elif step < 0.9:
            del out[at : at + rng.randint(1, 8)]
        else:
            out[at:at] = out[rng.randrange(len(out)) :][: rng.randint(1, 40)]
        if not out:
            return bytes(data)
    return bytes(out)


def test_what_the_stripper_returns_passes_the_reader_and_stays_itself() -> None:
    rng = random.Random(2026)
    accepted = 0
    for base in _bases():
        for _ in range(4000):
            data = _mutated(rng, base)
            try:
                header = read_header(data)
            except ImageRefused:
                continue
            accepted += 1
            rebuilt, orientation = strip._rebuild(data, header.kind)
            assert read_header(rebuilt) == header, data.hex()
            assert _scans(rebuilt) <= _scans(data), data.hex()
            assert strip._rebuild(rebuilt, header.kind)[0] == rebuilt, data.hex()
            assert 1 <= orientation <= 8
    assert accepted > 5000  # the mutations reach the stripper


def test_a_refusal_of_the_second_reading_says_so() -> None:
    with pytest.raises(ImageRefused) as caught:
        strip_metadata(b"not a picture")
    assert caught.value.reason is ImageRefusedReason.DECODE_FAILED
