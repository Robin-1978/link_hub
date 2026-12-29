"""Logical Store boundaries.

The SQLite connection remains owned by ``Store``.  These small domain
facades keep task, event, sync and audit APIs separate without introducing a
second transaction manager or duplicating persistence rules.
"""


class TaskStore:
    def __init__(self, store):
        self.store = store

    def get(self, owner, task_id):
        return self.store._task_get(owner, task_id)

    def claim(self, owner, task_id, expected_version, takeover=False):
        return self.store._task_claim(owner, task_id, expected_version, takeover=takeover)

    def finish(self, owner, task_id, claim, text, status="completed", background=False):
        return self.store._task_finish(
            owner, task_id, claim, text, status=status, background=background
        )

    def cancel(self, owner, task_id, expected_version, *, notify_optional=False):
        return self.store._task_cancel(
            owner, task_id, expected_version, notify_optional=notify_optional
        )

    def answer(self, owner, request, answer_id):
        return self.store._task_answer(owner, request, answer_id)

    def evidence(self, request, cursor=0):
        return self.store._task_evidence(request, cursor)

    def recover(self, owner, task_id, expected_version):
        return self.store._task_recover(owner, task_id, expected_version)

    def next_auto(self, owner):
        return self.store._task_next_auto(owner)

    def suspend(self, job):
        return self.store._task_suspend(job)


class EventStore:
    def __init__(self, store):
        self.store = store

    def send(self, *args, **kwargs):
        return self.store._event_send(*args, **kwargs)

    def receive(self, event):
        return self.store._event_receive(event)

    def read(self, *args, **kwargs):
        return self.store.read(*args, **kwargs)

    def history(self, *args, **kwargs):
        return self.store.history(*args, **kwargs)


class SyncStore:
    def __init__(self, store):
        self.store = store

    def revision(self, owner):
        return self.store._device_revision(owner)

    def changed_peers(self, owner, after=0):
        return self.store._device_changed_peers(owner, after)

    def changes(self, owner, conversation, limit, after=None):
        return self.store._device_changes(owner, conversation, limit, after=after)


class AuditStore:
    def __init__(self, store):
        self.store = store

    def append(self, *args, **kwargs):
        return self.store._audit_append(*args, **kwargs)

    def read(self, *args, **kwargs):
        return self.store._audit_read(*args, **kwargs)
