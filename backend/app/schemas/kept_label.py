# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The body of Kept's label webhook: what the receiver reads (1.9.0 P5a, #489, spec section 8.1).

Kept POSTs one JSON object per label (event ``label.print``). Only the fields declared here are
read; everything else (``id``, ``url``, ``label_url``, ``own_codes``, ``serial``, ``lifecycle``,
``condition``, ``purchase``, ``quantity``, ``sent_at`` and the rest of ``details``) is ignored
on input and never stored. The payload's ``label_url`` is not read at all: the QR code is built
from the configured web address (spec 8.3, ADR 0033). Every text is cleaned of control and
invisible characters and bounded.
"""

from __future__ import annotations

import re
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
)

from app.sheets.text import sanitise_text

NAME_MAX: Final = 512
PATH_STEPS_MAX: Final = 20
STEP_MAX: Final = 200
TEXT_MAX: Final = 200
TAGS_MAX: Final = 20
TAG_MAX: Final = 100
PARAMS_MAX: Final = 20
#: Kept's own bound on a param name (apps/server/src/label-webhook/config.ts:161, "at most 64").
PARAM_NAME_MAX: Final = 64
PARAM_VALUE_MAX: Final = 200
#: What Kept can send (its print dialog); a delivery asks for at most this many copies.
COPIES_SENT_MAX: Final = 99
#: What one delivery may print (spec 6.1, B2).
COPIES_MAX: Final = 10

_PARAM_NAME: Final = re.compile(r"[A-Za-z0-9_.-]+")


class KeptCopiesError(ValueError):
    """A delivery asks for more copies than the receiver prints (``kept_copies_too_many``)."""


def _bounded(limit: int) -> AfterValidator:
    def clean(value: str) -> str:
        return sanitise_text(value, max_len=limit)

    return AfterValidator(clean)


Text = Annotated[str, _bounded(TEXT_MAX)]
Step = Annotated[str, _bounded(STEP_MAX)]
Tag = Annotated[str, _bounded(TAG_MAX)]


class KeptLabelLocation(BaseModel):
    """The location of the item: only its name is read."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    name: Text | None = None


class KeptLabelDetails(BaseModel):
    """The few ``details`` the label and the rules read; the rest is ignored and dropped."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    type: Text | None = None
    brand: Text | None = None
    model: Text | None = None
    place_kind: Text | None = None
    tags: list[Tag] = Field(default_factory=list, max_length=TAGS_MAX)


class KeptLabelPayload(BaseModel):
    """What the hub reads from one label delivery of Kept."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    event: Literal["label.print"]
    kind: Literal["thing", "container", "place"]
    short_code: str = Field(description="The six-character short ID, folded to upper case")
    name: str = Field(description="The item's name; the large first line of the label")
    path: list[Step] = Field(default_factory=list, max_length=PATH_STEPS_MAX)
    location: KeptLabelLocation | None = None
    copies: StrictInt = Field(default=1, ge=1, le=COPIES_SENT_MAX)
    details: KeptLabelDetails = Field(default_factory=KeptLabelDetails)
    params: dict[str, str] = Field(default_factory=dict)
    test: StrictBool = False

    @field_validator("short_code")
    @classmethod
    def _fold_code(cls, value: str) -> str:
        # Imported here: app.integrations.kept.label imports this module, and importing the
        # app.integrations package (plugin discovery) from the top of this one made the Kept
        # plugin fail to load when this module was imported first.
        from app.integrations.kept.codes import fold_short_code

        folded = fold_short_code(value)
        if folded is None:
            raise ValueError("not a short code")
        return folded

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return sanitise_text(value, max_len=NAME_MAX, required=True)

    @field_validator("params")
    @classmethod
    def _bound_params(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > PARAMS_MAX:
            raise ValueError(f"more than {PARAMS_MAX} params")
        for name in value:
            if len(name) > PARAM_NAME_MAX or _PARAM_NAME.fullmatch(name) is None:
                raise ValueError("invalid param name")
        return {n: sanitise_text(t, max_len=PARAM_VALUE_MAX) for n, t in value.items()}


def copies_for_line(payload: KeptLabelPayload) -> int:
    """The copies of the delivery's line: 1 to 10, else :class:`KeptCopiesError`."""
    if not 1 <= payload.copies <= COPIES_MAX:
        raise KeptCopiesError(f"copies above {COPIES_MAX}")
    return payload.copies


class KeptLabelAccepted(BaseModel):
    """The 202 answer of Kept's label webhook: what was decided and done, nothing of the body."""

    outcome: Literal["printed", "parked", "mixed", "skipped", "duplicate", "test"] = Field(
        description=(
            "printed: print jobs accepted. parked: lines in the print inbox. mixed: both. "
            "skipped: a rule said not to print. duplicate: the same delivery was handled already. "
            "test: a test delivery, nothing printed or parked"
        ),
    )
    item_ids: list[UUID] = Field(description="The inbox lines the label was parked in")
    job_ids: list[UUID] = Field(description="Every print job accepted, in order")
