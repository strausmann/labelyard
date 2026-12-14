# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The pure parts of ``app.inbox.grocy_execute``: tolerant rule choice and the answer's outcome."""

from __future__ import annotations

import logging
from uuid import uuid4

import pytest
from app.inbox.grocy_execute import choose, combine, decide
from app.inbox.rules import (
    Condition,
    Decision,
    PrintOutcome,
    Rule,
    RuleSet,
    SkipOutcome,
)

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
DEFAULT = Decision(target="inbox", layout=LAYOUT)


def _rule(position: int, conditions: list[Condition], outcome, *, enabled: bool = True) -> Rule:
    return Rule(
        id=uuid4(), position=position, enabled=enabled, conditions=conditions, outcome=outcome
    )


def _set(*rules: Rule) -> RuleSet:
    return RuleSet(integration="grocy", version=1, default=DEFAULT, rules=list(rules))


CHORE = [Condition(property="label_type", op="is", value="chore")]
PRINT = PrintOutcome(decisions=[Decision(target="print_now", printer="tape-1", layout=LAYOUT)])


def test_first_matching_enabled_rule_wins() -> None:
    off = _rule(0, [], SkipOutcome(), enabled=False)
    hit = _rule(1, CHORE, PRINT)
    assert choose(_set(off, hit), {"label_type": "chore"}) is hit
    assert choose(_set(off, hit), {"label_type": "product"}) is None


def test_a_rule_the_engine_cannot_evaluate_is_skipped_and_logged_without_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # ``contains`` is no operator of an enum property: the engine raises for a stored rule like it
    broken = _rule(0, [Condition(property="label_type", op="contains", value="SECRET")], PRINT)
    good = _rule(1, [], SkipOutcome())
    caplog.set_level(logging.WARNING)
    assert choose(_set(broken, good), {"label_type": "chore"}) is good
    assert str(broken.id) in caplog.text
    assert "SECRET" not in caplog.text


def test_default_applies_when_no_rule_matches() -> None:
    rule_id, decisions, skipped = decide(_set(_rule(0, CHORE, PRINT)), {"label_type": "product"})
    assert rule_id is None and not skipped
    assert [d.target for d in decisions] == ["inbox"]


def test_skip_resolves_to_nothing() -> None:
    skip = _rule(0, CHORE, SkipOutcome())
    rule_id, decisions, skipped = decide(_set(skip), {"label_type": "chore"})
    assert (rule_id, decisions, skipped) == (skip.id, [], True)


@pytest.mark.parametrize(
    ("printed", "parked", "duplicate", "expected"),
    [
        (True, True, False, "mixed"),
        (True, False, False, "printed"),
        (True, False, True, "printed"),  # the park part was a repeat; the print is new
        (False, True, False, "parked"),
        (False, False, True, "duplicate"),
        (False, False, False, "rejected"),
    ],
)
def test_combine(printed: bool, parked: bool, duplicate: bool, expected: str) -> None:
    assert combine(printed=printed, parked=parked, duplicate=duplicate) == expected
