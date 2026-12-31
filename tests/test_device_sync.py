from link_node.device_api import Session


def session_for_change_hint():
    session = object.__new__(Session)
    session.admin = True
    return session


def version(meta, request_revision=0):
    return ((meta, request_revision), {"admin": {"identities": []}})


def test_admin_change_hint_detects_device_revision_change():
    session = session_for_change_hint()
    previous = version((1, 4, True, "1234-5678", ("codex", "idle")))
    current = version((2, 4, True, "1234-5678", ("codex", "idle")))

    assert session._change_params(current, previous)["admin"] is True


def test_admin_change_hint_ignores_database_and_message_revision_changes():
    session = session_for_change_hint()
    previous = version((1, 4, True, "1234-5678", ("codex", "idle")), 2)
    current = version((1, 4, True, "1234-5678", ("codex", "idle")), 3)

    assert session._change_params(current, previous)["admin"] is False


def test_work_alerts_on_transitions_only_and_never_include_private_output():
    session = session_for_change_hint()

    def current(*shares, approvals=()):
        return (((),0), {"admin": {"identities": [],"development": shares, "collaborations": approvals}})

    running = {"id": "a", "state": "running", "title": "private name"}
    question = dict(running, state="waiting", pending="one")
    idle = dict(running,state="idle")
    assert "alerts" not in session._change_params(current(question), current(question))
    assert session._change_params(current(question), current(running))["alerts"] == [
        {"kind": "permission", "share": "a"}
    ]
    assert session._change_params(current(idle),current(running))["alerts"] == [
        {"kind":"finished","share":"a"}
    ]
    assert "alerts" not in session._change_params(current(),current(running))
    grant = {"id":"g","approved":False,"preview":"private message"}
    assert session._change_params(current(approvals=[grant]),current())["alerts"] == [{"kind":"approval"}]
    assert "alerts" not in session._change_params(current(approvals=[grant]),current(approvals=[grant]))
