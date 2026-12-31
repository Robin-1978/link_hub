"""One revision vocabulary for device sync and the local console.

Message history has its durable per-identity cursor in ``device_changes``.
Management, device bindings, membership and provider prompts have process
revision counters. SQLite writes can invalidate an idle check but never
advance a public cursor by themselves.
"""

from __future__ import annotations

import json


def admin_revision(node, states):
    """Changes requiring a full phone sync, excluding ordinary message updates."""
    return (
        node.devices.revision,
        node.management.revision,
        node.membership.online,
        node.membership.number,
        tuple((name, state["state"]) for name, state in states.items()),
    )


def console_revision(node):
    """Return the local console invalidation key from the same sources."""

    pairing = json.dumps(node.management.pairing.state, sort_keys=True, default=str)
    paths = json.dumps(dict(node.paths), sort_keys=True, default=str)
    return (
        paths,
        frozenset(node.online),
        tuple(node.workers),
        pairing,
        json.dumps(node.membership.state, sort_keys=True, default=str),
        node.management.revision,
        node.devices.revision,
        node.requests.revision,
    )
