import time

from link_node.a2a import A2AArtifact, A2AMessage, A2APart, Work, event_to_message, work_projection
from link_node.events import Event


def event(kind="message", **changes):
    values = {
        "sender": "east/agent",
        "to": "west/agent",
        "kind": kind,
        "text": "inspect the service",
    }
    values.update(changes)
    return Event.model_validate(values)


def test_link_work_uses_a2a_aligned_message_and_state_models():
    current = event()
    message = event_to_message(current)
    assert isinstance(message, A2AMessage)
    assert message.contextId == current.threadId
    assert message.parts == [A2APart(kind="text", text=current.text)]

    work = Work.model_validate(work_projection(current, "delivered"))
    assert work.type == "message"
    assert work.state == "received"
    assert work.threadId == current.threadId


def test_task_and_artifact_states_are_projected_without_http_transport():
    current = event(
        "request_task",
        caseId="case-1",
        capability="review",
        expiresAt=int(time.time()) + 60,
    )
    work = Work.model_validate(work_projection(current, "queued", "ready"))
    assert work.type == "task"
    assert work.state == "queued"
    assert work.taskId == current.eventId != current.caseId

    artifact = A2AArtifact(
        artifactId="artifact-1",
        parts=[A2APart(kind="data", data={"eventId": current.eventId})],
    )
    assert artifact.parts[0].data["eventId"] == current.eventId
