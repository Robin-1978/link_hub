"""Canonical task lifecycle states and transitions.

The SQLite task row is the source of truth.  This module keeps the lifecycle
rules in one place so Store operations and the public Work projection cannot
silently grow different state machines.
"""

from __future__ import annotations

# A task may only move through a transition represented here.  The transition
# table deliberately describes business state changes.  Version and claim
# changes remain atomic predicates in Store's SQL statements.
TASK_TRANSITIONS = {
    "approval": frozenset({"canceled"}),  # Only for retiring outstanding pre-upgrade requests.
    "ready": frozenset({"running", "canceled", "expired"}),
    "running": frozenset(
        {"completed", "blocked", "waiting", "waiting_children", "ready", "canceled"}
    ),
    "waiting": frozenset({"ready", "canceled", "expired"}),
    "waiting_children": frozenset({"ready", "canceled", "expired"}),
    "blocked": frozenset({"ready", "canceled"}),
    "completed": frozenset(),
    "canceled": frozenset(),
    "expired": frozenset(),
}

# The compact timeline vocabulary is intentionally derived from the same
# canonical internal states.  A2A-shaped names stay at the projection edge.
WORK_STATE_MAP = {
    "approval": "waiting_approval",
    "ready": "queued",
    "running": "running",
    "completed": "completed",
    "canceled": "cancelled",
    "blocked": "waiting_input",
    "waiting": "waiting_input",
    "waiting_children": "running",
    "expired": "failed",
}

TASK_STATES = frozenset(TASK_TRANSITIONS)


def validate_task_state(state: str) -> str:
    """Return *state* when it is a known persisted task state."""

    if state not in TASK_STATES:
        raise ValueError(f"unknown task state: {state}")
    return state


def can_transition(current: str, target: str) -> bool:
    """Whether a task may move from *current* to *target*."""

    validate_task_state(current)
    validate_task_state(target)
    return current == target or target in TASK_TRANSITIONS[current]


def validate_transition(current: str, target: str) -> str:
    """Validate one lifecycle transition and return the target state."""

    if not can_transition(current, target):
        raise ValueError(f"invalid task transition: {current} -> {target}")
    return target
