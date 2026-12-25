import pytest

from link_node.__main__ import Node
from link_node.config import initialize


def test_system_snapshot_is_bounded_and_cross_platform(tmp_path):
    home = tmp_path / "node"
    initialize(home, "east", ["agent"], human="owner")
    node = Node(home)
    try:
        snapshot = node.system_resources()
        assert snapshot["schema"] == "linkhub.system.v1"
        assert snapshot["cpuCount"] >= 1
        assert set(snapshot) >= {"capturedAt", "platform", "cpuCount", "load", "disk"}
        assert "path" not in snapshot and "environment" not in snapshot
    finally:
        node.store.db.close()


def test_only_admin_device_paths_can_read_snapshot(tmp_path):
    home = tmp_path / "node"
    initialize(home, "east", ["agent"], human="owner")
    node = Node(home)
    try:
        token = node.cfg.agents["agent"].token
        with pytest.raises(ValueError, match="unauthorized"):
            node.call(node.cfg.agents["owner"].token, "system_resources", {})
        with pytest.raises(ValueError, match="unknown operation"):
            node.call(token, "system_resources", {})
    finally:
        node.store.db.close()
