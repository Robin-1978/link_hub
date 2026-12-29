"""One revision vocabulary for device sync and the local console.

Message history has its durable per-identity cursor in ``device_changes``.
Management, device bindings, membership and provider prompts have process
revision counters.  Callers use these helpers instead of inventing another
``db.total_changes`` based clock.
"""

from __future__ import annotations

import json


def identity_revision(node, address):
    """Return the revision tuple for one identity's device event stream."""

    return (
        node.store.device_revision(address),
        node.requests.revision,
        node.node_status(address.split("/", 1)[1])["agents"][address.split("/", 1)[1]][
            "state"
        ],
    )


def admin_revision(node, identity_revisions):
    """Return the admin sync tuple without a noisy SQLite write counter."""

    states = tuple(
        (name, node.node_status(name)["agents"][name]["state"])
        for name in node.cfg.agents
    )
    return (
        tuple(sorted(identity_revisions.items())),
        node.devices.revision,
        node.management.revision,
        node.membership.online,
        node.membership.number,
        states,
    )


def console_revision(node):
    """Return the local console invalidation key from the same sources."""

    pairing = json.dumps(node.management.pairing.state, sort_keys=True, default=str)
    paths = json.dumps(dict(node.paths), sort_keys=True, default=str)
    return (
        paths,
        pairing,
        json.dumps(node.membership.state, sort_keys=True, default=str),
        node.management.revision,
        node.devices.revision,
        node.requests.revision,
    )
