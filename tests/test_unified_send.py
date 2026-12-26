import pytest

from link_node.__main__ import Node
from link_node.config import initialize
from link_node.events import Event


def node(tmp_path):
    home = tmp_path / "lab"
    initialize(home, "lab", ["bot"], human="owner")
    result = Node(home)
    result.cfg.agents["owner"].contacts = {"lab/bot": ["project"]}
    result.cfg.agents["bot"].contacts = {"lab/owner": ["project"]}
    return result


def test_send_uses_one_entry_for_message_and_work(tmp_path):
    current = node(tmp_path)
    try:
        message = current.operate(
            "owner",
            "send",
            {"to": "lab/bot", "text": "通知", "responsePolicy": "none"},
        )
        work = current.operate(
            "owner",
            "send",
            {
                "to": "lab/bot",
                "text": "检查构建",
                "work": {"capability": "project", "ttl": 60},
            },
        )
        history = current.store.history("lab/owner", "lab/bot", 10)["events"]
        assert [event["kind"] for event in history] == ["message", "request_task"]
        assert history[0]["responsePolicy"] == "none"
        assert history[1]["capability"] == "project"
        assert message["threadId"] == work["threadId"]
    finally:
        current.store.db.close()


def test_work_requires_a_required_response(tmp_path):
    current = node(tmp_path)
    try:
        with pytest.raises(ValueError, match="work responses"):
            current.operate(
                "owner",
                "send",
                {
                    "to": "lab/bot",
                    "text": "不等待结果",
                    "work": {"capability": "project"},
                    "responsePolicy": "none",
                },
            )
        event = Event(
            sender="lab/owner",
            to="lab/bot",
            kind="message",
            text="静默通知",
            responsePolicy="none",
        )
        assert event.responsePolicy == "none"
    finally:
        current.store.db.close()
