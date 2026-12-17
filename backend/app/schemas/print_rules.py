# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Request and response models of the rules admin API and the rule tester (P3 Task 13).

Request models forbid extra fields and carry bounded lists; a validation error names field
paths only (the inbox envelope), so a rejected value is never repeated. The sample of the tester
is untrusted: ``properties`` is reduced to the source's declared properties before anything is
evaluated or echoed.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.inbox.rules import (
    MAX_CONDITIONS,
    MAX_RULES,
    MAX_SLUG,
    Condition,
    Decision,
    Outcome,
)
from app.schemas.print_request import RawLabelData

Version = Annotated[int, Field(ge=0, le=2_147_483_647)]
RuleName = Annotated[str, Field(max_length=80)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RuleBody(_Request):
    """A new rule; ``position`` None appends."""

    name: RuleName | None = None
    enabled: bool = True
    conditions: Annotated[list[Condition], Field(max_length=MAX_CONDITIONS)]
    outcome: Outcome
    position: Annotated[int, Field(ge=0, le=MAX_RULES)] | None = None


class RulePatchBody(_Request):
    """The fields of a rule to change; only the ones sent are touched."""

    name: RuleName | None = None
    enabled: bool | None = None
    conditions: Annotated[list[Condition], Field(max_length=MAX_CONDITIONS)] | None = None
    outcome: Outcome | None = None
    position: Annotated[int, Field(ge=0, le=MAX_RULES)] | None = None

    @model_validator(mode="after")
    def _no_null_for_required(self) -> RulePatchBody:
        # ``name`` may be sent as null (clears it); the others cannot be null.
        for field in ("enabled", "conditions", "outcome", "position"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class DefaultWriteRequest(_Request):
    version: Version
    decision: Decision


class RuleWriteRequest(_Request):
    version: Version
    rule: RuleBody


class RulePatchRequest(_Request):
    version: Version
    rule: RulePatchBody


class OrderRequest(_Request):
    version: Version
    ids: Annotated[list[UUID], Field(max_length=MAX_RULES + 1)]


class OperatorRead(BaseModel):
    name: str
    value: Literal["none", "one", "list"]
    """``none``: no value; ``one``: one value; ``list``: a list of values."""


class PropertyRead(BaseModel):
    name: str
    type: Literal["enum", "text", "number", "bool"]
    label: str
    choices: list[str]
    operators: list[OperatorRead]


class RuleRead(BaseModel):
    id: UUID
    position: int
    name: str | None
    enabled: bool
    conditions: list[Condition]
    outcome: Outcome
    source: Literal["user", "migration", "preset"]
    unreachable: bool
    """An earlier enabled rule without conditions always matches first."""


class SampleRead(BaseModel):
    key: str
    payload: dict[str, Any]
    """An invented sample body the tester can run."""


class IntegrationRulesRead(BaseModel):
    integration: str
    display_name: str
    properties: list[PropertyRead]
    layouts: list[str]
    """The generic content types the integration offers; none for Kept (it offers styles)."""
    layout_kind: str = "content_type"
    """The kind of layout the integration's decisions carry: ``content_type`` or ``kept_style``."""
    styles: list[str] = Field(default_factory=list)
    """The styles of a ``kept_style`` integration, in the order the select lists them."""
    directions: list[str] = Field(default_factory=list)
    """The print directions of a ``kept_style`` integration (``auto``, ``across``, ``along``)."""
    classic_content_types: list[str] = Field(default_factory=list)
    """The content types Classic may draw with (the Classic style of a ``kept_style`` source)."""
    classic_presets: list[str] = Field(default_factory=list)
    """The layout presets Classic may draw with."""
    copies_from_source: bool = False
    """The sender chooses the copies (Kept): a decision's own ``copies`` is not used."""
    samples: list[SampleRead] = Field(default_factory=list)
    version: int
    preset: bool
    default: Decision
    rules: list[RuleRead]


class PrintRulesRead(BaseModel):
    integrations: list[IntegrationRulesRead]
    layout_kinds: list[str]


class TesterRequest(_Request):
    """A sample for the tester: extracted ``properties`` or the raw webhook ``payload``."""

    integration: Annotated[str, Field(min_length=1, max_length=MAX_SLUG)]
    properties: dict[str, Any] | None = None
    payload: Any = None

    @model_validator(mode="after")
    def _exactly_one(self) -> TesterRequest:
        if (self.properties is None) == ("payload" not in self.model_fields_set):
            raise ValueError("send either properties or payload")
        return self


class FailingConditionRead(BaseModel):
    index: int
    property: str
    op: str


class TesterRuleRead(BaseModel):
    id: UUID
    position: int
    name: str | None
    enabled: bool
    matched: bool
    first_failing: FailingConditionRead | None
    unreachable: bool


class TesterWinnerRead(BaseModel):
    kind: Literal["rule", "default"]
    rule_id: UUID | None


class TesterDecisionRead(BaseModel):
    target: Literal["print_now", "inbox"]
    printer: str | None
    printer_name: str | None
    sheet_type: str | None
    layout: dict[str, Any] | None
    cut: str
    copies: int
    summary: str
    content_type: str | None = None
    """The content type this decision draws the tested label with (a source that previews)."""


class TesterWarningRead(BaseModel):
    code: Literal[
        "printer_disabled",
        "printer_missing",
        "sheet_type_unavailable",
        "layout_unknown",
        "rule_unreachable",
        "rule_unevaluable",
    ]
    decision_index: int | None = None
    rule_id: UUID | None = None


class TesterResultRead(BaseModel):
    integration: str
    properties: dict[str, Any]
    rules: list[TesterRuleRead]
    winner: TesterWinnerRead
    outcome: Literal["skip", "print"]
    decisions: list[TesterDecisionRead]
    warnings: list[TesterWarningRead]
    label: RawLabelData | None = None
    """The label the winning decision would print, for a tested payload of a source that can
    draw one; ``null`` for a skip, a properties sample or a body that cannot be read."""
    label_content_type: str | None = None
    """The content type that label is drawn with (the decision's layout, fitted to its lines)."""
    label_blocked: Literal["web_address_required"] | None = None
    """Set when a real delivery would be refused: the label has no QR code (no web address is
    set) and its content type draws one."""
