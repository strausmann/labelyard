# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The frozen reference of the 1.9.0-rc.2 Kept label (Classic style, spec M11).

A copy of the rc.2 line mapping (``git show 7feb23f5:backend/app/integrations/kept/lines.py``)
and of the helpers it used, so the reference stays frozen even if P5b changes them. It imports
nothing from ``app.integrations.kept.lines``, ``app.services.kept_label`` or
``app.integrations.kept.label``: the Classic style is compared against this, never against
itself.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.services.layout_engine import LayoutEngine
from PIL import Image

LINE_MAX: Final = 60
TEXT_MAX: Final = 200
PATH_SEPARATOR: Final = " › "  # noqa: RUF001
PATH_MAX: Final = 12
ELLIPSIS: Final = "…"

_LEADING_BOX: Final = re.compile(r"^box\s+(?=\S)", re.IGNORECASE)
_NUM: Final = r"\d+(?:[.,]\d+)?"
_DIMENSION_SUFFIX: Final = re.compile(
    rf"\s*\(\s*{_NUM}(?:\s*[x\xd7]\s*{_NUM}){{1,2}}\s*(?:mm|cm|m)?\s*\)\s*$",
    re.IGNORECASE,
)


def printed_code(code: str) -> str:
    """3 + 3 around an ASCII hyphen (``7KQ-4MZ``)."""
    return f"{code[:3]}-{code[3:]}" if len(code) == 6 else code


def _bounded(text: str | None) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= LINE_MAX else clean[: LINE_MAX - 1].rstrip() + ELLIPSIS


def join_path(steps: Sequence[str]) -> str:
    names = [name for step in steps[:PATH_MAX] if (name := " ".join(step.split()))]
    return PATH_SEPARATOR.join(names)[:TEXT_MAX]


def _steps(path: str | Sequence[str] | None) -> list[str]:
    if path is None:
        return []
    if isinstance(path, str):
        return [part for part in path.split(PATH_SEPARATOR) if part]
    return [part for part in path if part]


def _joined(path: str | Sequence[str] | None) -> str:
    if isinstance(path, str):
        return path
    return join_path(path or ())


def clean_name_line(name: str) -> str:
    text = " ".join(name.split())
    without_size = _DIMENSION_SUFFIX.sub("", text)
    if without_size:
        text = without_size
    without_box = _LEADING_BOX.sub("", text)
    return without_box or text


def _code_line(code: str | None) -> str:
    return f"Kept {printed_code(code)}" if code else ""


def container_lines(
    name: str, brand: str | None, model: str | None, code: str | None
) -> tuple[str, str, str]:
    cleaned_model = clean_name_line(model) if model else ""
    brand_model = clean_name_line(" ".join(part for part in (brand, cleaned_model) if part))
    return _bounded(name), _bounded(brand_model), _code_line(code)


def place_lines(
    name: str, path: str | Sequence[str] | None, code: str | None
) -> tuple[str, str, str]:
    return _bounded(name), _bounded(_joined(path)), _code_line(code)


def thing_lines(
    name: str,
    brand_model: str | None,
    place_path: str | Sequence[str] | None,
    code: str | None,
) -> tuple[str, str, str]:
    """rc.2: name, ``In <last step>``, ``Kept <code>``."""
    del brand_model
    steps = _steps(place_path)
    where = f"In {steps[-1]}" if steps else ""
    return _bounded(name), _bounded(where), _code_line(code)


def _present(lines: tuple[str, str, str]) -> list[str]:
    return [line for line in lines if line]


def content_type_for(lines: tuple[str, str, str]) -> str:
    count = len(_present(lines))
    return {3: "qr_three_lines", 2: "qr_two_lines"}.get(count, "qr_one_line")


@dataclass(frozen=True)
class LineMap:
    line_1: str = "primary_id"
    line_2: str = "title"
    line_3: str = "secondary"

    def apply(self, lines: tuple[str, str, str]) -> dict[str, Any]:
        present = _present(lines)
        return {
            self.line_1: present[0] if present else None,
            self.line_2: present[1] if len(present) > 1 else None,
            self.line_3: (present[2],) if len(present) > 2 else (),
        }


LINES_OF: Final = {"qr_only": 0, "qr_one_line": 1, "qr_two_lines": 2, "qr_three_lines": 3}


def fit_content_type(wanted: str, lines: tuple[str, str, str]) -> str:
    fitting = content_type_for(lines)
    return fitting if LINES_OF.get(wanted, 3) >= LINES_OF[fitting] else wanted


def rc2_lines(
    kind: str,
    *,
    name: str,
    brand: str | None,
    model: str | None,
    place_path: Sequence[str],
    code: str,
) -> tuple[str, str, str]:
    if kind == "place":
        return place_lines(name, place_path, code)
    if kind == "container":
        return container_lines(name, brand, model, code)
    brand_model = " ".join(part for part in (brand, model) if part)
    return thing_lines(name, brand_model, place_path, code)


def rc2_label(
    tape_mm: int,
    kind: str,
    *,
    name: str,
    brand: str | None = None,
    model: str | None = None,
    place_path: Sequence[str] = (),
    code: str,
    qr: str,
    wanted: str = "qr_three_lines",
    preset: QlLayoutPreset | None = None,
    orientation: LabelOrientation | None = None,
) -> Image.Image:
    """The rc.2 label: the lines through the generic ``qr_*`` layout, nothing else."""
    lines = rc2_lines(kind, name=name, brand=brand, model=model, place_path=place_path, code=code)
    fields = LineMap().apply(lines)
    data = LabelData(source_app="kept", qr_payload=qr, **fields)
    content_type = ContentType(fit_content_type(wanted, lines))
    return LayoutEngine().render(
        tape_mm, content_type, data, orientation=orientation, preset=preset
    )
