from link_node.device_api import Session


def session_for_change_hint():
    session = object.__new__(Session)
    session.admin = True
    session.notified = {}
    return session


def version(meta, request_revision=0):
    return ((meta, request_revision), {"admin": {"identities": []}})


def test_admin_change_hint_detects_device_revision_change():
    session = session_for_change_hint()
    previous = version((10, 1, 4, True, "1234-5678", ("codex", "idle")))
    current = version((11, 2, 4, True, "1234-5678", ("codex", "idle")))

    assert session._change_params(current, previous)["admin"] is True


def test_admin_change_hint_ignores_database_and_message_revision_changes():
    session = session_for_change_hint()
    previous = version((10, 1, 4, True, "1234-5678", ("codex", "idle")), 2)
    current = version((11, 1, 4, True, "1234-5678", ("codex", "idle")), 3)

    assert session._change_params(current, previous)["admin"] is False
