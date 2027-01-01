import pytest

from link_node import _protocol as rpc
from link_node.task_states import (
    TASK_STATES,
    TASK_TRANSITIONS,
    WORK_STATE_MAP,
    can_transition,
    validate_task_state,
    validate_transition,
)


def test_task_state_maps_cover_every_persisted_state():
    assert set(WORK_STATE_MAP) == TASK_STATES
    assert set(rpc.TASK_STATES) == TASK_STATES
    assert all(choices <= TASK_STATES for choices in TASK_TRANSITIONS.values())


@pytest.mark.parametrize(
    "current,target",
    [
        ("approval", "canceled"),
        ("ready", "running"),
        ("running", "waiting"),
        ("running", "completed"),
        ("waiting", "ready"),
        ("waiting_children", "ready"),
        ("blocked", "ready"),
        ("ready", "canceled"),
    ],
)
def test_allowed_task_transitions(current, target):
    assert can_transition(current, target)
    assert validate_transition(current, target) == target


@pytest.mark.parametrize(
    "current,target",
    [
        ("completed", "ready"),
        ("canceled", "running"),
        ("expired", "ready"),
        ("approval", "running"),
        ("approval", "ready"),
        ("waiting", "completed"),
    ],
)
def test_terminal_and_skip_transitions_are_rejected(current, target):
    assert not can_transition(current, target)
    with pytest.raises(ValueError, match="invalid task transition"):
        validate_transition(current, target)


def test_unknown_state_is_rejected():
    with pytest.raises(ValueError, match="unknown task state"):
        validate_task_state("unknown")
