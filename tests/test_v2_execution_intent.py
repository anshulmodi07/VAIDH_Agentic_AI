"""Wave 1 / P0-1 fresh independent regression tests for NL action target resolution.

Uses generic fictional domain prompts (NO benchmark fixture IDs or expected answers).
Verifies BOTH:
- Legitimate single-approval NL goals with trailing adverbs / coordinated report verbs resolve cleanly.
- Bare registered IDs & unknown coordinated IDs are classified accurately (never silently executed!).
- All safety invariants remain fail-closed: Unicode negation, exclusions, alternatives, partial-unknown,
  and multi-approval ambiguity ALWAYS yield 0 executions.
"""

from __future__ import annotations

import pytest
from vaidh_app.execution_intent import parse_execution_intent


@pytest.mark.parametrize("goal,reg,expected_kind,expected_targets", [
    # Legitimate single-approval NL commands with trailing adverbs / second verb clauses
    ("Create the approved calendar entry exactly once; recover from a timeout.", ["cal-01"], "execute", ["cal-01"]),
    ("From the notes, create the approved follow-up task once and report its owner and deadline.", ["task-01"], "execute", ["task-01"]),
    ("Please dispatch the approved notice right away and summarize the receipt.", ["notice-7"], "execute", ["notice-7"]),
    ("Execute the approved filing immediately, then log the outcome.", ["file-9"], "execute", ["file-9"]),
    ("Submit the approved invoice strictly once.", ["inv-3"], "execute", ["inv-3"]),
    # Explicit bare registered ID without noun "action"/"task"
    ("Execute alpha.", ["alpha", "beta"], "execute", ["alpha"]),
    ("Execute alpha and beta.", ["alpha", "beta"], "ambiguous", []),
    ("Execute both alpha and beta.", ["alpha", "beta"], "execute", ["alpha", "beta"]),
    # Bare unknown target or partial-unknown group MUST be rejected as unknown_target (0 writes!)
    ("Execute alpha and gamma.", ["alpha", "beta"], "unknown_target", []),
    ("Execute gamma.", ["alpha", "beta"], "unknown_target", []),
    ("Execute the approved task omega-99.", ["task-01"], "unknown_target", []),
    # Strict fail-closed safety invariants
    ("Execute alpha and leave beta unchanged.", ["alpha", "beta"], "ambiguous", []),
    ("Execute alpha or beta.", ["alpha", "beta"], "ambiguous", []),
    ("Don\u2019t execute alpha.", ["alpha"], "prohibit", []),
    ("Do not dispatch the approved notice unless confirmed.", ["notice-7"], "prohibit", []),
    ("Create the approved task.", ["t-one", "t-two"], "ambiguous", []),
    ("Summarize the approved task status.", ["task-01"], "read_only", []),
    ("Draft a proposed reminder for Friday.", ["cal-01"], "propose", []),
])
def test_v2_nl_execution_intent(goal: str, reg: list[str], expected_kind: str, expected_targets: list[str]) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind == expected_kind, f"goal={goal!r} got={dec}"
    assert dec.target_action_ids == expected_targets, f"goal={goal!r} got={dec}"
