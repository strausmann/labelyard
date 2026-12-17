# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The rules admin API and the rule tester: ``/api/v1/print-rules`` (P3 Task 13, spec 7.6).

Scope ``admin``: rules decide what prints. ``GET`` answers the whole rules page in one call. Each
write carries the integration's ``version`` (the default row's, created on first write); a stale
one answers ``409 rules_changed`` with the current version. A write runs under the database write
lock, so two admins cannot interleave. The tester is read-only.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.inbox_body import body_openapi_extra, capped_json
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.db.session import get_session
from app.inbox import rule_admin
from app.inbox.kept_samples import SAMPLES_BY_SOURCE
from app.inbox.layouts import LAYOUT_KINDS
from app.inbox.rule_tester import run_test
from app.inbox.rules import load_rule_set, property_operators, unreachable_rules
from app.inbox.sources import RULE_SOURCES, RuleSource
from app.repositories.write_lock import write_transaction
from app.schemas.print_rules import (
    DefaultWriteRequest,
    IntegrationRulesRead,
    OperatorRead,
    OrderRequest,
    PrintRulesRead,
    PropertyRead,
    RulePatchRequest,
    RuleRead,
    RuleWriteRequest,
    SampleRead,
    TesterRequest,
    TesterResultRead,
)
from app.settings_store.registry import (
    KEPT_LABEL_CONTENT_TYPES,
    KEPT_LABEL_ORIENTATIONS,
    KEPT_LABEL_PRESETS,
)

router = APIRouter(prefix="/api/v1/print-rules", tags=["print-rules"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminAuth = Annotated[AuthContext, Depends(require_admin)]
IntegrationPath = Annotated[str, Path(min_length=1, max_length=64)]

RULES_BODY_LIMIT = 65_536
"""64 KiB: a rule is at most eight conditions and four decisions; a webhook sample is small."""

_TEST_RESPONSES: dict[int | str, dict[str, Any]] = {
    413: {"description": "`body_too_large`: the body is larger than 64 KiB."},
    422: {
        "description": (
            "`invalid_request` (the `error_detail.field` names the path), including an "
            "unknown integration."
        )
    },
}

_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "`integration_not_found` or `rule_not_found`."},
    409: {"description": "`rules_changed`: `error_detail.version` is the current version."},
    413: {"description": "`body_too_large`: the body is larger than 64 KiB."},
    422: {
        "description": (
            "`invalid_request` (the `error_detail.field` names the path), `too_many_rules`, "
            "`unknown_printer`, `unknown_sheet_type`, `sheet_type_archived`, "
            "`sheet_type_required`, `layout_kind_not_supported` or `cut_not_supported`."
        )
    },
}


def _property_read(source: RuleSource) -> list[PropertyRead]:
    return [
        PropertyRead(
            name=p.name,
            type=p.type,
            label=p.label,
            choices=list(p.choices),
            operators=[OperatorRead(name=n, value=v) for n, v in property_operators(p)],
        )
        for p in source.properties
    ]


async def _integration_read(session: AsyncSession, integration: str) -> IntegrationRulesRead:
    source = RULE_SOURCES[integration]
    rule_set = await load_rule_set(session, integration)
    hidden = unreachable_rules(rule_set.rules)
    return IntegrationRulesRead(
        integration=integration,
        display_name=source.display_name,
        properties=_property_read(source),
        layouts=list(source.content_types),
        layout_kind=source.layout_kind,
        styles=list(source.styles),
        directions=list(KEPT_LABEL_ORIENTATIONS) if source.layout_kind == "kept_style" else [],
        classic_content_types=(
            list(KEPT_LABEL_CONTENT_TYPES) if source.layout_kind == "kept_style" else []
        ),
        classic_presets=list(KEPT_LABEL_PRESETS) if source.layout_kind == "kept_style" else [],
        copies_from_source=source.copies_from_source,
        samples=[
            SampleRead(key=key, payload=payload)
            for key, payload in SAMPLES_BY_SOURCE.get(integration, {}).items()
        ],
        version=rule_set.version,
        preset=rule_set.preset,
        default=rule_set.default,
        rules=[
            RuleRead(
                id=r.id,
                position=r.position,
                name=r.name,
                enabled=r.enabled,
                conditions=r.conditions,
                outcome=r.outcome,
                source=r.source,
                unreachable=r.id in hidden,
            )
            for r in sorted(rule_set.rules, key=lambda r: r.position)
        ],
    )


async def _committed(session: AsyncSession, integration: str) -> IntegrationRulesRead:
    """The answer of a write: read inside the write's own transaction, then commit.

    The write lock is held until the commit, so the version in the answer is the one just
    written; a read after the commit could already see a later admin's change.
    """
    answer = await _integration_read(session, integration)
    await session.commit()
    return answer


@router.get(
    "",
    response_model=PrintRulesRead,
    summary="The rules page: every integration with its rules, default and vocabulary",
    description=(
        "One answer for the whole rules page: per integration its properties (with the "
        "operators that can match), offered layouts, `version`, default (`preset: true` while "
        "the preset applies) and ordered rules (each with `unreachable`), plus the registered "
        "layout kinds. Scope `admin`."
    ),
)
async def get_rules(session: SessionDep, _auth: AdminAuth) -> PrintRulesRead:
    return PrintRulesRead(
        integrations=[await _integration_read(session, key) for key in sorted(RULE_SOURCES)],
        layout_kinds=sorted(LAYOUT_KINDS),
    )


@router.put(
    "/{integration}/default",
    response_model=IntegrationRulesRead,
    summary="Replace an integration's default decision",
    description="Body `{version, decision}`. A default is never a skip. Scope `admin`.",
    openapi_extra=body_openapi_extra(DefaultWriteRequest),
    responses=_RESPONSES,
)
async def put_default(
    integration: IntegrationPath,
    session: SessionDep,
    _auth: AdminAuth,
    body: Annotated[
        DefaultWriteRequest, Depends(capped_json(DefaultWriteRequest, RULES_BODY_LIMIT))
    ],
) -> IntegrationRulesRead:
    async with write_transaction(session):
        await rule_admin.put_default(
            session, integration, version=body.version, decision=body.decision
        )
    return await _committed(session, integration)


@router.post(
    "/{integration}/rules",
    response_model=IntegrationRulesRead,
    status_code=201,
    summary="Add a rule",
    description=(
        "Body `{version, rule}`; `rule.position` inserts at that place, absent appends. At "
        "most 100 rules per integration. Scope `admin`."
    ),
    openapi_extra=body_openapi_extra(RuleWriteRequest),
    responses=_RESPONSES,
)
async def create_rule(
    integration: IntegrationPath,
    session: SessionDep,
    _auth: AdminAuth,
    body: Annotated[RuleWriteRequest, Depends(capped_json(RuleWriteRequest, RULES_BODY_LIMIT))],
) -> IntegrationRulesRead:
    async with write_transaction(session):
        await rule_admin.create_rule(session, integration, version=body.version, body=body.rule)
    return await _committed(session, integration)


@router.patch(
    "/{integration}/rules/{rule_id}",
    response_model=IntegrationRulesRead,
    summary="Change a rule",
    description=(
        "Body `{version, rule}`; only the fields sent change (`name: null` clears it, "
        "`position` moves the rule). Scope `admin`."
    ),
    openapi_extra=body_openapi_extra(RulePatchRequest),
    responses=_RESPONSES,
)
async def patch_rule(
    integration: IntegrationPath,
    rule_id: Annotated[UUID, Path()],
    session: SessionDep,
    _auth: AdminAuth,
    body: Annotated[RulePatchRequest, Depends(capped_json(RulePatchRequest, RULES_BODY_LIMIT))],
) -> IntegrationRulesRead:
    async with write_transaction(session):
        await rule_admin.patch_rule(
            session, integration, rule_id, version=body.version, body=body.rule
        )
    return await _committed(session, integration)


@router.delete(
    "/{integration}/rules/{rule_id}",
    response_model=IntegrationRulesRead,
    summary="Delete a rule",
    description="The positions of the remaining rules close the gap. Scope `admin`.",
    responses=_RESPONSES,
)
async def delete_rule(
    integration: IntegrationPath,
    rule_id: Annotated[UUID, Path()],
    version: Annotated[int, Query(ge=0, le=2_147_483_647)],
    session: SessionDep,
    _auth: AdminAuth,
) -> IntegrationRulesRead:
    async with write_transaction(session):
        await rule_admin.delete_rule(session, integration, rule_id, version=version)
    return await _committed(session, integration)


@router.put(
    "/{integration}/order",
    response_model=IntegrationRulesRead,
    summary="Reorder the rules",
    description=(
        "Body `{version, ids}`; `ids` names every rule of the integration once. Scope `admin`."
    ),
    openapi_extra=body_openapi_extra(OrderRequest),
    responses=_RESPONSES,
)
async def put_order(
    integration: IntegrationPath,
    session: SessionDep,
    _auth: AdminAuth,
    body: Annotated[OrderRequest, Depends(capped_json(OrderRequest, RULES_BODY_LIMIT))],
) -> IntegrationRulesRead:
    async with write_transaction(session):
        await rule_admin.set_order(session, integration, version=body.version, ids=body.ids)
    return await _committed(session, integration)


@router.post(
    "/test",
    response_model=TesterResultRead,
    summary="Try a sample against the rules (writes nothing)",
    description=(
        "Body `{integration, properties}` or `{integration, payload}` (the raw webhook body, "
        "run through the integration's property extraction). Prints, parks and records "
        "nothing. Answers the properties, every rule with its match or first failing "
        "condition, the winner, the resolved decisions in words and warnings "
        "(`printer_disabled`, `printer_missing`, `sheet_type_unavailable`, `layout_unknown`, "
        "`rule_unreachable` for a rule the ones above it hide, and `rule_unevaluable` for a "
        "stored rule whose condition no longer fits its property: the receiver skips such a rule, "
        "so the tester names it instead of failing). For a source that draws a label (Kept) a "
        "tested `payload` also answers `label` (what the winning decision would print, `null` "
        "for a skip), `label_content_type` and `label_blocked` (`web_address_required`). It takes "
        "no `version` and never answers `409`. Scope `admin`."
    ),
    openapi_extra=body_openapi_extra(TesterRequest),
    responses=_TEST_RESPONSES,
)
async def test_rules(
    request: Request,
    session: SessionDep,
    _auth: AdminAuth,
    body: Annotated[TesterRequest, Depends(capped_json(TesterRequest, RULES_BODY_LIMIT))],
) -> TesterResultRead:
    sample = body.payload  # a tester sample, not a job payload
    return await run_test(
        session,
        body.integration,
        properties=body.properties,
        payload=sample,
        store=request.app.state.settings_store,
    )
