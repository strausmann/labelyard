# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub's own reader of a picture's header: type and pixel size without Pillow, and the
refusal of files whose header area is crowded."""

from __future__ import annotations

import contextlib
import io
import random

import pytest
from app.images import encode as encode_module
from app.images.encode import check_dimensions, reencode
from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import (
    MAX_JPEG_HEADER_SEGMENTS,
    MAX_JPEG_RAW_SCAN_MARKS,
    MAX_PNG_CHUNKS,
    MAX_PNG_COMPRESSED_CHUNKS,
    MAX_PNG_HEADER_BYTES,
    MAX_PNG_HEADER_CHUNKS,
    MAX_WEBP_CHUNKS,
    PictureHeader,
    read_header,
)
from PIL import Image, ImageCms, PngImagePlugin

from tests.unit.images import _crafted, _samples


def save(image: Image.Image, fmt: str, **options: object) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **options)
    return out.getvalue()


def refused(data: bytes) -> ImageRefusedReason:
    with pytest.raises(ImageRefused) as caught:
        read_header(data)
    return caught.value.reason


def exif() -> bytes:
    tags = Image.Exif()
    tags[0x0112] = 6
    tags[0x010F] = "Invented camera " * 200
    return tags.tobytes()


ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
LARGE_ICC = bytes(300_000)  # written over several APP2 segments
XMP = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>" + b" " * 40_000 + b"</x:xmpmeta>"
RGB = Image.new("RGB", (321, 123), (10, 20, 30))
RGBA = Image.new("RGBA", (321, 123), (10, 20, 30, 40))


def camera_png() -> bytes:
    info = PngImagePlugin.PngInfo()
    for n in range(20):
        info.add_text(f"date:{n}", "2026-01-01")
    info.add_text("Raw profile type exif", "0" * 5000, zip=True)
    info.add_itxt("XML:com.adobe.xmp", XMP.decode(), zip=True)
    return save(RGB, "PNG", pnginfo=info, exif=exif(), icc_profile=ICC, dpi=(300, 300))


def jpeg_with_extended_xmp() -> bytes:
    """A depth-map photo keeps its extended XMP in many APP1 segments."""
    plain = save(RGB, "JPEG", exif=exif(), icc_profile=LARGE_ICC)
    extended = _crafted.jpeg_segment(
        0xE1, b"http://ns.adobe.com/xmp/extension/\x00" + bytes(65_000)
    )
    return plain[:2] + extended * 60 + plain[2:]


ORDINARY = {
    "jpeg": lambda: save(RGB, "JPEG", exif=exif(), icc_profile=ICC, xmp=XMP),
    "jpeg progressive": lambda: save(RGB, "JPEG", progressive=True, exif=exif()),
    "jpeg restart markers": lambda: save(RGB, "JPEG", restart_marker_blocks=1),
    "jpeg grey": lambda: save(RGB.convert("L"), "JPEG"),
    "jpeg cmyk": lambda: save(RGB.convert("CMYK"), "JPEG"),
    "jpeg extended xmp": jpeg_with_extended_xmp,
    "jpeg two pictures": lambda: save(RGB, "MPO", save_all=True, append_images=[RGB]),
    "jpeg video behind it": lambda: save(RGB, "JPEG") + b"\xff\xda" * 100,
    "png": camera_png,
    "png alpha": lambda: save(RGBA, "PNG", icc_profile=ICC),
    "png palette": lambda: save(RGB.convert("P"), "PNG", transparency=0),
    "png animated": lambda: save(RGBA, "PNG", save_all=True, append_images=[RGBA.rotate(180)]),
    "png large": lambda: save(Image.effect_noise((1200, 1000), 60), "PNG"),
    "webp": lambda: save(RGB, "WEBP", exif=exif(), icc_profile=ICC, xmp=XMP),
    "webp alpha": lambda: save(RGBA, "WEBP", exif=exif()),
    "webp lossless": lambda: save(RGBA, "WEBP", lossless=True),
    "webp animated": lambda: save(RGBA, "WEBP", save_all=True, append_images=[RGBA.rotate(180)]),
}


@pytest.mark.parametrize("name", sorted(ORDINARY))
def test_ordinary_pictures_pass_and_their_size_is_read(name: str) -> None:
    data = ORDINARY[name]()

    header = read_header(data)

    with Image.open(io.BytesIO(data)) as opened:
        assert (header.width, header.height) == opened.size
    assert header.kind == name.split()[0].upper()
    assert reencode(data, "thumb").data


CROWDED = {
    "png profiles before the picture": lambda: _crafted.png(
        *[_crafted.inflating_chunk(b"iCCP")] * (MAX_PNG_COMPRESSED_CHUNKS + 1)
    ),
    "png texts behind the picture": lambda: _crafted.png(
        after=(_crafted.inflating_chunk(b"zTXt"),) * (MAX_PNG_COMPRESSED_CHUNKS + 1)
    ),
    "png header chunks": lambda: _crafted.png(
        *[_crafted.png_chunk(b"tEXt", b"k\x00v")] * MAX_PNG_HEADER_CHUNKS
    ),
    "png header bytes": lambda: _crafted.png(
        _crafted.png_chunk(b"tEXt", bytes(MAX_PNG_HEADER_BYTES))
    ),
    "png chunks": lambda: _crafted.png(
        after=(_crafted.png_chunk(b"tEXt", b"k\x00v"),) * MAX_PNG_CHUNKS
    ),
    "jpeg segments": lambda: (
        b"\xff\xd8"
        + _crafted.jpeg_segment(0xE3, b"") * MAX_JPEG_HEADER_SEGMENTS
        + _samples.jpeg()[2:]
    ),
    "jpeg fill bytes": lambda: b"\xff\xd8" + b"\xff" * 5000 + _samples.jpeg()[2:],
    "webp chunks": lambda: _crafted.webp_with_chunks(_samples.webp(), MAX_WEBP_CHUNKS),
}


@pytest.mark.parametrize("name", sorted(CROWDED))
def test_a_crowded_header_is_refused_before_pillow_opens_the_file(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = CROWDED[name]()

    def opened(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Pillow opened a crowded file")

    monkeypatch.setattr(Image, "open", opened)

    with pytest.raises(ImageRefused) as caught:
        reencode(data, "thumb")
    assert caught.value.reason is ImageRefusedReason.CROWDED_HEADER


def test_the_size_is_the_one_pillow_would_use() -> None:
    """A second size in the same file could override the first one for the decoder."""
    ihdr = _crafted.png_chunk(b"IHDR", bytes.fromhex("0000ffff0000ffff0802000000"))
    assert refused(_crafted.png(ihdr)) is ImageRefusedReason.DECODE_FAILED
    sof = _crafted.jpeg_segment(0xC0, b"\x08\xff\xff\xff\xff\x01\x01\x11\x00")
    plain = _samples.jpeg()
    assert refused(plain[:2] + sof + plain[2:]) is ImageRefusedReason.DECODE_FAILED


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xff\xd8",
        b"\xff\xd8\xff\xe0\x00\x01",
        b"\xff\xd8\xff\xc0\x00\x08\x08\x00\x00\x00\x00\x01",
        b"\x89PNG\r\n\x1a\n",
        b"\x89PNG\r\n\x1a\n\xff\xff\xff\xffIHDR",
        b"RIFF\x04\x00\x00\x00WEBP",
        b"RIFF\xff\xff\xff\xffWEBPVP8 ",
        b"GIF89a",
    ],
)
def test_a_broken_header_is_refused(data: bytes) -> None:
    assert refused(data) is ImageRefusedReason.DECODE_FAILED


def test_damaged_files_are_only_read_or_refused() -> None:
    rng = random.Random(7)
    bases = [
        save(Image.new("RGB", (20, 10)), fmt, **options)
        for fmt, options in (("JPEG", {"progressive": True}), ("PNG", {}), ("WEBP", {}))
    ]
    for _ in range(3000):
        data = bytearray(rng.choice(bases))
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        if rng.random() < 0.3:
            del data[rng.randrange(len(data)) :]
        with contextlib.suppress(ImageRefused):
            read_header(bytes(data))


# --- progressive JPEGs of many scans ------------------------------------------------


def scan_refusal(data: bytes) -> str | None:
    """The reason ``reencode`` refuses ``data``, or ``None`` when it serves it."""
    try:
        reencode(data, "thumb")
    except ImageRefused as exc:
        return exc.reason.value
    return None


@pytest.mark.parametrize(
    ("scans", "outcome"),
    [(10, None), (100, None), (101, "too_many_scans"), (3000, "too_many_scans")],
)
def test_a_jpeg_holds_at_most_a_hundred_scans(scans: int, outcome: str | None) -> None:
    assert scan_refusal(_crafted.progressive_jpeg(64, 64, scans)) == outcome


@pytest.mark.parametrize(
    ("side", "allowed"),
    [(3800, 100), (5000, 60), (6320, 37)],
    ids=["14mp", "25mp", "40mp"],
)
def test_the_largest_jpegs_hold_fewer_scans(side: int, allowed: int) -> None:
    """A scan costs time in proportion to the pixels, so both are bounded together."""
    fits = _crafted.progressive_jpeg(side, side, allowed, data=False)
    assert (read_header(fits).width, read_header(fits).height) == (side, side)
    over = _crafted.progressive_jpeg(side, side, allowed + 1, data=False)
    assert refused(over) is ImageRefusedReason.TOO_MANY_SCANS


def test_only_scans_of_the_picture_itself_are_counted() -> None:
    """The scans of an EXIF thumbnail or of a picture behind the end are never decoded."""
    many = _crafted.progressive_jpeg(8, 8, 60)
    thumbnail = _crafted.jpeg_segment(0xE1, many[:60_000])
    data = many[:2] + thumbnail + many[2:] + many + b"\xff\xda" * 50
    assert scan_refusal(data) is None


# --- one allowlist: our reader and the decoder see the same file -----------------------


def with_marker(marker: int, *, after_first_scan: bool) -> bytes:
    """A small progressive JPEG with one extra, length-prefixed segment of ``marker``."""
    plain = _crafted.progressive_jpeg(64, 64, 3)
    segment = _crafted.jpeg_segment(marker, b"\x00\x00")
    if not after_first_scan:
        return plain[:2] + segment + plain[2:]
    end = len(plain) - 2
    return plain[:end] + segment + plain[end:]


@pytest.mark.parametrize("after_first_scan", [False, True], ids=["header", "scans"])
@pytest.mark.parametrize("marker", [0x01, 0x02, 0x4F, 0xBF, 0xC8, 0xD8, 0xDE, 0xDF, 0xF0, 0xFD])
def test_only_the_markers_of_a_jpeg_are_accepted(marker: int, after_first_scan: bool) -> None:
    data = with_marker(marker, after_first_scan=after_first_scan)
    assert refused(data) is ImageRefusedReason.DECODE_FAILED


@pytest.mark.parametrize("after_first_scan", [False, True], ids=["header", "scans"])
@pytest.mark.parametrize("marker", [0xC4, 0xDB, 0xDD, 0xE0, 0xE1, 0xEF, 0xFE])
def test_the_usual_segments_are_accepted_in_both_places(
    marker: int, after_first_scan: bool
) -> None:
    assert read_header(with_marker(marker, after_first_scan=after_first_scan)).width == 64


def test_a_restart_marker_has_no_place_before_the_first_scan() -> None:
    plain = _samples.jpeg()
    assert refused(plain[:2] + b"\xff\xd0" + plain[2:]) is ImageRefusedReason.DECODE_FAILED


def test_scans_hidden_in_a_reserved_segment_are_refused() -> None:
    """libjpeg resyncs past ``FF 02`` without skipping its length and decodes what is in it."""
    data = _crafted.hidden_scans_jpeg(64, 64, 200)  # below the raw bound, above the scan limit
    assert scan_refusal(data) == "decode_failed"


@pytest.mark.parametrize("marker", [0xC8, 0xF0, 0xFD])
def test_segments_hidden_from_the_count_never_reach_pillow(
    marker: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pillow does not skip these by their length: it walks the thousands of segments inside."""
    data = _crafted.hidden_segments_jpeg(_samples.jpeg(), marker)

    def opened(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Pillow opened it")

    monkeypatch.setattr(Image, "open", opened)
    assert scan_refusal(data) == "decode_failed"


def test_the_bytes_of_a_scan_header_are_bounded_in_the_whole_file() -> None:
    """A second line that needs no agreement with the decoder."""
    data = _samples.jpeg() + b"\xff\xda" * MAX_JPEG_RAW_SCAN_MARKS
    assert refused(data) is ImageRefusedReason.TOO_MANY_SCANS


def test_a_large_phone_photo_stays_far_below_every_bound() -> None:
    """An EXIF thumbnail, a second picture and 5 MiB of video behind the end."""
    thumbnail = save(RGB.resize((160, 120)), "JPEG", progressive=True)
    photo = save(RGB, "MPO", save_all=True, append_images=[RGB], progressive=True)
    photo = photo[:2] + _crafted.jpeg_segment(0xE1, b"Exif\x00\x00" + thumbnail) + photo[2:]
    video = random.Random(11).randbytes(5 * 1024 * 1024 - len(photo))
    data = photo + video

    assert data.count(b"\xff\xda") < MAX_JPEG_RAW_SCAN_MARKS * 2 // 3
    assert scan_refusal(data) is None


def test_the_size_pillow_reports_is_checked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Should our reader ever misread a size, the decoder is still held to the cap."""
    big = _samples.png((8001, 5000), mode="1")
    monkeypatch.setattr(encode_module, "read_header", lambda _data: PictureHeader("PNG", 8, 8))
    with pytest.raises(ImageRefused) as caught:
        reencode(big, "thumb")
    assert caught.value.reason is ImageRefusedReason.TOO_MANY_PIXELS


# --- the same file for both, PNG and WebP ----------------------------------------------


def riff(*chunks: tuple[bytes, bytes]) -> bytes:
    body = b"WEBP" + b"".join(
        kind + len(data).to_bytes(4, "little") + data + b"\x00" * (len(data) & 1)
        for kind, data in chunks
    )
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def vp8x(width: int, height: int) -> tuple[bytes, bytes]:
    size = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return b"VP8X", bytes(4) + size


def vp8l(width: int, height: int) -> tuple[bytes, bytes]:
    return b"VP8L", b"\x2f" + ((width - 1) | (height - 1) << 14).to_bytes(4, "little")


@pytest.mark.parametrize(
    "chunks",
    [
        (vp8x(8, 8), vp8l(9000, 9000)),
        (vp8x(9000, 9000), vp8l(8, 8)),
        (vp8x(8, 8), vp8x(9000, 9000), vp8l(8, 8)),
    ],
    ids=["large frame", "large canvas", "second canvas"],
)
def test_the_largest_size_a_webp_names_is_the_one_checked(
    chunks: tuple[tuple[bytes, bytes], ...],
) -> None:
    header = read_header(riff(*chunks))
    assert (header.width, header.height) == (9000, 9000)


def test_a_chunk_that_runs_past_the_riff_size_is_refused_and_what_follows_it_ignored() -> None:
    still = _samples.webp()
    assert read_header(still + b"trailing data").width == 64
    short = still[:4] + (len(still) - 20).to_bytes(4, "little") + still[8:]
    assert refused(short) is ImageRefusedReason.DECODE_FAILED


def test_a_png_ends_at_its_end_chunk() -> None:
    bomb = _crafted.inflating_chunk(b"iCCP") * (MAX_PNG_COMPRESSED_CHUNKS + 1)
    assert scan_refusal(_crafted.png() + bomb) is None


def test_a_png_with_a_wrong_checksum_is_refused() -> None:
    data = bytearray(_crafted.png())
    data[29] ^= 0xFF  # the checksum of IHDR
    assert scan_refusal(bytes(data)) == "decode_failed"


@pytest.mark.parametrize(("height", "outcome"), [(4000, None), (4001, "too_many_pixels")])
def test_a_webp_may_hold_fewer_pixels(height: int, outcome: str | None) -> None:
    """libwebp keeps two full canvases beside Pillow's copies: 16 bytes for every pixel."""
    data = riff(vp8x(6000, height), vp8l(6000, height))
    try:
        check_dimensions(data)
        refusal = None
    except ImageRefused as exc:
        refusal = exc.reason.value
    assert refusal == outcome
    assert check_dimensions(_samples.png((6000, 4001), mode="1")).height == 4001
