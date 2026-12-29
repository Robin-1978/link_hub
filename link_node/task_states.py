"""Canonical task lifecycle states and transitions.

The SQLite task row is the source of truth.  This module keeps the lifecycle
rules in one place so Store operations and the public Work projection cannot
silently grow different state machines.
"""

from __future__ import annotations


TASK_STATES = frozenset(
    {
        "approval",
        "ready",
        "running",
        "waiting",
        "waiting_children",
        "blocked",
        "completed",
        "canceled",
        "expired",
    }
)

TERMINAL_TASK_STATES = frozenset({"completed", "canceled", "expired"})

# A task may only move through a transition represented here.  The transition
# table deliberately describes business state changes.  Version and claim
# changes remain atomic predicates in Store's SQL statements.
TASK_TRANSITIONS = {
    "approval": frozenset({"ready", "canceled", "expired"}),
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

A2A_STATE_MAP = {
    "approval": "submitted",
    "ready": "submitted",
    "running": "working",
    "completed": "completed",
    "canceled": "canceled",
    "blocked": "input-required",
    "waiting": "input-required",
    "waiting_children": "working",
    "expired": "failed",
}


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


def work_state(state: str) -> str:
    """Map a persisted task state to the compact timeline state."""

    validate_task_state(state)
    return WORK_STATE_MAP[state]


def a2a_state(state: str) -> str:
    """Map a persisted task state to an A2A-shaped status value."""

    validate_task_state(state)
    return A2A_STATE_MAP[state]
