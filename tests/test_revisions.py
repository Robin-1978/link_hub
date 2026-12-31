from types import SimpleNamespace
from typing import ClassVar

from link_node.revisions import admin_revision, console_revision


class _Store:
    def device_revision(self, owner):
        return {"lab/one": 7, "lab/two": 3}[owner]


class _Node:
    store = _Store()
    devices = SimpleNamespace(revision=2)
    management = SimpleNamespace(
        revision=4,
        pairing=SimpleNamespace(state={"code": "private", "paired": True}),
    )
    membership = SimpleNamespace(online=True, number=2, state={"online": True, "number": 2})
    requests = SimpleNamespace(revision=5)
    paths: ClassVar[dict] = {"west": "direct"}
    cfg = SimpleNamespace(agents={"one": object(), "two": object()})

    @staticmethod
    def node_status(name):
        return {"agents": {name: {"state": "ready"}}}


def test_admin_revision_uses_identity_and_runtime_sources():
    node = _Node()
    value = admin_revision(node, {"lab/one": 7, "lab/two": 3})
    assert value[0] == (("lab/one", 7), ("lab/two", 3))
    assert value[1:] == (2, 4, True, 2, (("one", "ready"), ("two", "ready")))


def test_console_revision_is_stable_and_excludes_sqlite_write_noise():
    node = _Node()
    first = console_revision(node)
    node.store.unrelated_write = True
    assert console_revision(node) == first
