"""One writer per node. All mutations run synchronously in short SQLite transactions."""

import asyncio
import json
import secrets
import time
from contextlib import nullcontext
from pathlib import Path

from .a2a import work_projection
from .attachment_store import AttachmentStore
from .config import Config
from .database import open_database
from .events import Event, new_id
from .sessions import prune_sessions
from .task_states import WORK_STATE_MAP, validate_transition

ON_REQUEST = 1
HANDOFF = 2
LOCAL_SUBMIT = "owner-submit"
CHAT_KINDS = {"message", "question", "proposal", "evidence"}


# The request, peer, thread and case must all match. Progress must never hide a result.
DIRECT_REQUESTS = """
    FROM events e LEFT JOIN events r ON e.state!='received' AND r.seq=(
        SELECT a.seq FROM events a WHERE a.owner=e.owner AND a.peer=e.peer AND a.thread=e.thread
        AND a.state='received' AND json_extract(a.body,'$.room') IS NULL
        AND json_extract(a.body,'$.caseId') IS json_extract(e.body,'$.caseId')
        AND json_extract(a.body,'$.replyTo')=json_extract(e.body,'$.eventId')
        AND json_extract(a.body,'$.kind') IN (
           'waiting_approval','ready','started','question','blocked','canceled','skipped',
           CASE json_extract(e.body,'$.kind') WHEN 'request_task' THEN 'result' ELSE 'message' END)
        ORDER BY json_extract(a.body,'$.kind') IN ('result','canceled') DESC, a.seq DESC LIMIT 1)
"""

# This expression serves both wait_reply and the paginated phone work list.
REPLY_STATE = """
    CASE
      WHEN json_extract(e.body,'$.responsePolicy')='none'
          THEN CASE e.state WHEN 'delivered' THEN 'notified' ELSE e.state END
      WHEN r.id IS NULL THEN e.state
      ELSE CASE json_extract(r.body,'$.kind')
        WHEN 'started' THEN 'running'
        WHEN 'message' THEN 'replied'
        WHEN 'result' THEN 'completed'
        WHEN 'blocked' THEN CASE json_extract(e.body,'$.kind')
            WHEN 'request_task' THEN 'blocked' ELSE 'failed' END
        WHEN 'question' THEN CASE WHEN EXISTS (
            SELECT 1 FROM events m WHERE m.owner=e.owner AND m.peer=e.peer AND m.thread=e.thread
              AND m.state IN ('queued','delivered') AND json_extract(m.body,'$.kind')='message'
              AND json_extract(m.body,'$.caseId') IS json_extract(e.body,'$.caseId')
              AND json_extract(m.body,'$.replyTo')=r.id
        ) THEN 'running' ELSE 'input_required' END
        ELSE json_extract(r.body,'$.kind')
      END
    END
"""

# Local pickup and manual recovery are distinct actions in the work picker.
PICKER_STATES = json.dumps(WORK_STATE_MAP | {"ready": "ready", "blocked": "blocked"})


class RequestConflict(ValueError):
    """A retry reused an existing identity key with different input."""


class Store:
    def __init__(self, path: Path, cfg: Config):
        self.cfg = cfg
        self.db = open_database(path)
        self.changed = asyncio.Event()
        self.attachments = AttachmentStore(self.db, path.parent)
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='collaborations'").fetchone():
            with self.db:
                # Removing the approval step must not execute old unapproved commands.
                for row in self.db.execute(
                    "SELECT owner,id,version FROM tasks WHERE status='approval'"
                ).fetchall():
                    self.cancel(*row, notify_optional=True)
                # Keep the native thread and directory. Only the grant ID is obsolete.
                for key, raw in self.db.execute(
                    "SELECT rowid,scope FROM native_sessions WHERE json_type(scope,'$[4]')='text'"
                ).fetchall():
                    scope = json.loads(raw)
                    scope.pop(4)
                    self.db.execute(
                        "UPDATE OR REPLACE native_sessions SET scope=? WHERE rowid=?",
                        (json.dumps(scope), key),
                    )
                self.db.execute("DROP INDEX IF EXISTS collaboration_tasks")
                self.db.execute("DROP TABLE collaborations")
        prune_sessions(self.db, cfg, path.parent)
        self.prune_paths()
        self.interrupt_work()
        with self.db:
            # Recheck even peers that have been removed from the connection list.
            for row in self.db.execute("SELECT * FROM events WHERE state='queued'").fetchall():
                self._eligible(row)
        self.expire()

    def interrupt_work(self, owner=None):
        """Recover the whole Node at startup or just one failed automatic worker."""
        with self.db:
            chats = self.db.execute(
                "SELECT seq FROM events WHERE chat='running' AND (? IS NULL OR owner=?)",
                (owner, owner),
            )
            for row in chats.fetchall():
                self.finish_chat(row["seq"], "回复已中断，请先核对执行结果。", failed=True)
            # A worker never owns manual claims. Do not replay uncertain external effects.
            tasks = self.db.execute(
                """SELECT id,version,status,request FROM tasks WHERE status='running'
                   AND (? IS NULL OR (owner=? AND automatic!=0))""",
                (owner, owner),
            )
            for row in tasks.fetchall():
                req = Event.model_validate_json(row["request"])
                reason = "Runner stopped" if owner else "Node restarted"
                self._notify_blocked(req, f"{reason}. Local review required.")
                self._release(row, "blocked")

    def prune_paths(self):
        allowed = sorted(self.cfg.direct_peers)
        with self.db:
            self.db.execute(
                "DELETE FROM direct_paths WHERE peer NOT IN (SELECT value FROM json_each(?))",
                (json.dumps(allowed),),
            )

    def _notify_blocked(self, req, text):
        try:
            self._report(req, "blocked", text)
        except ValueError:
            pass  # The contact may have been removed.

    def direct_work(self, event):
        """Friendship covers direct Agent work, never forwarded or named requests."""
        if event.capability != "project" or event.replyTo:
            return False
        node, sender = event.sender.split("/")
        target = self.cfg.agents[event.to.split("/")[1]]
        if target.human:
            return False
        if node != self.cfg.nodeId or not self.cfg.agents[sender].human:
            return True
        # Local owner submissions are authenticated at the private socket.
        # The originating ledger row is never supplied by the receiving peer.
        return self.is_submission(event.sender, event.eventId, event.to)

    def is_submission(self, owner, event_id, peer=None):
        node, sender = owner.split("/")
        if node != self.cfg.nodeId or not self.cfg.agents[sender].human:
            return False
        row = self.db.execute(
            """SELECT peer FROM events WHERE owner=? AND id=?
               AND state='delivered' AND client_session=?""",
            (owner, event_id, LOCAL_SUBMIT),
        ).fetchone()
        return row is not None and (peer is None or row["peer"] == peer)

    def automatic(self, req, runner):
        return bool(
            runner
            and (
                (self.direct_work(req) and runner.kind in ("acp", "codex"))
                or req.capability in runner.auto
            )
        )

    def authorize(self, e: Event, incoming: bool):
        local, remote = (e.to, e.sender) if incoming else (e.sender, e.to)
        node, name = local.split("/")
        agent = self.cfg.agents.get(name)
        if node != self.cfg.nodeId or not agent or remote not in agent.contacts:
            raise ValueError("contact not allowed")
        if e.room and not {local, remote}.issubset(self.cfg.rooms.get(e.room, [])):
            raise ValueError("room not allowed")
        if (
            incoming and e.capability and not self.direct_work(e)
            and e.capability not in agent.contacts[remote]
        ):
            raise ValueError("capability not allowed")
        if (
            incoming and e.capability and e.replyTo and agent.origins is not None
            and e.capability not in agent.origins.get(e.origin, [])
        ):
            raise ValueError("delegation origin not allowed")
        if e.expiresAt and (e.expiresAt <= time.time() or e.createdAt > time.time() + 300):
            raise ValueError("request expired or clock out of sync")
        return agent

    def audit(self, actor, action, target=None, event_id=None, detail=None):
        """Append a bounded, non-content audit record.

        Audit rows intentionally keep identifiers and state transitions only.
        Message text, credentials and provider output never enter this table.
        """
        if not isinstance(actor, str) or not actor or len(actor) > 127:
            raise ValueError("invalid audit actor")
        if not isinstance(action, str) or not action or len(action) > 80:
            raise ValueError("invalid audit action")
        if target is not None and (not isinstance(target, str) or len(target) > 127):
            raise ValueError("invalid audit target")
        if event_id is not None and (not isinstance(event_id, str) or len(event_id) > 96):
            raise ValueError("invalid audit event")
        if detail is None:
            detail = {}
        if not isinstance(detail, dict):
            raise TypeError("audit detail must be an object")
        encoded = json.dumps(detail, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode()) > 4096:
            raise ValueError("audit detail is too large")
        self.db.execute(
            "INSERT INTO audit_events(created,actor,action,target,event_id,detail) VALUES(?,?,?,?,?,?)",
            (int(time.time()), actor, action, target, event_id, encoded),
        )

    def audit_log(self, *, after=0, limit=50, actor=None):
        """Read a bounded audit page using a monotonic cursor."""
        if type(after) is not int or after < 0:
            raise ValueError("invalid audit cursor")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("invalid audit limit")
        if actor is not None and (not isinstance(actor, str) or len(actor) > 127):
            raise ValueError("invalid audit actor")
        rows = self.db.execute(
            """SELECT seq,created,actor,action,target,event_id,detail
               FROM audit_events
               WHERE seq>? AND (? IS NULL OR actor=?)
               ORDER BY seq LIMIT ?""",
            (after, actor, actor, limit),
        ).fetchall()
        entries = []
        for row in rows:
            try:
                detail = json.loads(row["detail"])
            except (TypeError, ValueError):
                detail = {}
            entries.append(
                {
                    "seq": row["seq"],
                    "created": row["created"],
                    "actor": row["actor"],
                    "action": row["action"],
                    "target": row["target"],
                    "eventId": row["event_id"],
                    "detail": detail,
                }
            )
        return {
            "entries": entries,
            "nextCursor": rows[-1]["seq"] if rows else after,
            "more": len(rows) == limit,
        }

    def _insert(self, owner, peer, e, state, parent=None, client_key=None, client_session=None):
        result = self.db.execute(
            """INSERT INTO events(owner,id,peer,thread,body,state,parent,client_key,client_session)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                owner,
                e.eventId,
                peer,
                e.threadId,
                e.model_dump_json(),
                state,
                parent,
                client_key,
                client_session,
            ),
        )
        self.changed.set()
        self.audit(
            e.sender,
            "event.appended",
            e.to,
            e.eventId,
            {"kind": e.kind, "state": state, "threadId": e.threadId, "caseId": e.caseId},
        )
        return result

    def _receive(self, e: Event):
        prior = self.db.execute(
            "SELECT body FROM events WHERE owner=? AND id=? AND peer=?", (e.to, e.eventId, e.sender)
        ).fetchone()
        if prior:
            if Event.model_validate_json(prior["body"]) != e:
                raise ValueError("conflicting event id")
            return
        agent = self.authorize(e, True)
        if e.replyTo and e.kind != "request_task":
            original = self.db.execute(
                """SELECT seq,body,parent FROM events WHERE owner=? AND peer=? AND id=?
                   AND state!='received' AND thread=? AND json_extract(body,'$.caseId') IS ?
                   AND json_extract(body,'$.room') IS NULL""",
                (e.to, e.sender, e.replyTo, e.threadId, e.caseId),
            ).fetchone()
            req = Event.model_validate_json(original["body"]) if original and not e.room else None
            task = req and req.kind == "request_task"
            if e.kind not in CHAT_KINDS:
                if task:
                    valid = e.kind in {"waiting_approval", "ready", "started", "result", "blocked", "canceled"}
                elif req and req.kind in CHAT_KINDS and req.responsePolicy != "none":
                    valid = e.kind in {"started", "blocked"} or (
                        e.kind == "skipped" and req.responsePolicy == "optional"
                    )
                else:
                    valid = False
                if not valid:
                    raise ValueError("task mismatch")
            if req:
                # A correlated reply proves delivery even if the receipt was lost.
                self.db.execute(
                    "UPDATE events SET state='delivered' WHERE seq=? AND state!='delivered'",
                    (original["seq"],),
                )
                if (
                    task
                    and original["parent"]
                    and e.kind in {"question", "result", "blocked", "canceled"}
                ):
                    self.db.execute(
                        "UPDATE events SET response=? WHERE seq=?", (e.eventId, original["seq"])
                    )
                    self._wake_parent(e.to, original["parent"])
        if e.kind == "request_task":
            runner = agent.runner
            auto = bool(runner and runner.onRequest and self.automatic(e, runner))
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO tasks(id,owner,request,automatic) VALUES (?,?,?,?)",
                (e.eventId, e.to, e.model_dump_json(), auto),
            )
            if not inserted.rowcount:
                raise ValueError("conflicting task id")
        inserted = self._insert(e.to, e.sender, e, "received")
        for attachment in e.attachments or []:
            self.attachments.register_remote(e.to, e.sender, attachment.model_dump(), e.eventId)
        if e.kind == "request_task" and self.direct_work(e):
            self._report(e, "ready", "等待接手")
        if self.can_chat(e):
            self.db.execute("UPDATE events SET chat='ready' WHERE seq=?", (inserted.lastrowid,))
        # A reply wakes only the matching task from the same requester and context.
        if e.replyTo and e.kind == "message" and not e.room:
            # A direct answer is the only operation that wakes a waiting task.
            # Keep this transition aligned with the task lifecycle table.
            validate_transition("waiting", "ready")
            self.db.execute(
                """UPDATE tasks SET status='ready',version=version+1,answer=?
                WHERE owner=? AND status='waiting'
                AND question=?
                AND json_extract(request,'$.sender')=? AND json_extract(request,'$.threadId')=?
                AND json_extract(request,'$.caseId') IS ?
                AND json_extract(request,'$.expiresAt')>?""",
                (
                    e.eventId,
                    e.to,
                    e.replyTo,
                    e.sender,
                    e.threadId,
                    e.caseId,
                    time.time(),
                ),
            )

    def can_chat(self, event):
        if (
            event.kind not in CHAT_KINDS
            or event.responsePolicy == "none"
            or event.replyTo
            or event.room
            or event.caseId
            or event.to.split("/")[0] != self.cfg.nodeId
        ):
            return False
        agent = self.cfg.agents.get(event.to.split("/")[1])
        return bool(
            agent
            and event.sender in agent.contacts
            and event.sender in agent.chatFrom
            and agent.chat_enabled
        )

    def next_chat(self, owner):
        row = self.db.execute(
            "SELECT seq,body FROM events WHERE owner=? AND chat='ready' ORDER BY seq LIMIT 1",
            (owner,),
        ).fetchone()
        if not row:
            return None
        event = Event.model_validate_json(row["body"])
        with self.db:
            if not self.can_chat(event):
                self.db.execute("UPDATE events SET chat=NULL WHERE seq=?", (row["seq"],))
                return None
            self.db.execute("UPDATE events SET chat='running' WHERE seq=?", (row["seq"],))
            self._report(event, "started", "Agent 已接手")
        return row["seq"], event

    def finish_chat(self, seq, text, *, failed=False):
        # Commit the reply and consumption together. A reply always carries
        # replyTo so even two auto-replying peers cannot trigger one another.
        row = self.db.execute(
            "SELECT body FROM events WHERE seq=? AND chat='running'", (seq,)
        ).fetchone()
        if not row:
            return False
        event = Event.model_validate_json(row["body"])
        permitted = self.can_chat(event)
        if permitted and text is not None:
            self._report(event, "blocked" if failed else "message", text)
        elif permitted and event.responsePolicy == "optional":
            self._report(event, "skipped", "Agent 已结束处理，未提供回复。")
        self.db.execute("UPDATE events SET chat=NULL WHERE seq=?", (seq,))
        return permitted

    def receive(self, event: Event):
        with self.db:
            self._receive(event)

    def _send(self, e: Event, parent=None, client_key=None, client_session=None):
        self.authorize(e, False)
        local = e.to.split("/")[0] == self.cfg.nodeId
        self.attachments.bind_outgoing(e.sender, e.to, e.attachments, e.eventId)
        if local and e.kind != "request_task":
            self.authorize(e, True)
        self._insert(
            e.sender,
            e.to,
            e,
            "delivered" if local else "queued",
            parent,
            client_key,
            client_session,
        )
        if parent and e.kind == "message" and e.replyTo:
            self.db.execute(
                """UPDATE events SET response=NULL WHERE owner=? AND parent=? AND peer=?
                   AND response=? AND response IN
                   (SELECT id FROM events WHERE owner=? AND peer=? AND state='received'
                    AND json_extract(body,'$.kind')='question')""",
                (e.sender, parent, e.to, e.replyTo, e.sender, e.to),
            )
        if local:
            # _receive authorizes work after its sender row is visible, in
            # the same transaction. Rejection rolls back both rows.
            self._receive(e)

    def send(
        self,
        sender: str,
        to: str,
        text: str,
        kind: str,
        threadId=None,
        caseId=None,
        replyTo=None,
        capability=None,
        ttl: int = 3600,
        deadline=None,
        clientRequestId=None,
        parent=None,
        origin=None,
        newThread=False,
        attachments=None,
        responsePolicy="required",
        clientSession=None,
    ):
        if not isinstance(to, str):
            raise TypeError("invalid recipient")
        if type(newThread) is not bool or (newThread and (threadId or caseId or replyTo)):
            raise ValueError("a new thread cannot be a reply or reuse an existing case")
        room = to[1:] if to.startswith("#") else None
        targets = [to]
        if room is not None:
            if attachments:
                raise ValueError("attachments cannot be sent to a room")
            members = self.cfg.rooms.get(room, [])
            if sender not in members:
                raise ValueError("unknown room")
            targets = [m for m in members if m != sender]
        if clientRequestId is not None:
            if not isinstance(clientRequestId, str) or not 1 <= len(clientRequestId) <= 96:
                raise ValueError("invalid client request id")
            prior = self.db.execute(
                "SELECT body,client_session FROM events WHERE owner=? AND client_key=?",
                (sender, clientRequestId),
            ).fetchone()
            if prior:
                prev = Event.model_validate_json(prior["body"])
                # A one-shot CLI call has an empty host ID. It can recover the
                # same Agent's receipt without borrowing a different IDE session.
                prior_session = prior["client_session"]
                cli_retry = "" in (clientSession, prior_session) and None not in (
                    clientSession, prior_session
                )
                if (
                    to != ("#" + prev.room if prev.room else prev.to)
                    or (clientSession != prior_session and not cli_retry)
                    or kind != prev.kind
                    or text != prev.text
                    or capability != prev.capability
                    or (attachments or []) != [a.model_dump() for a in (prev.attachments or [])]
                    or replyTo != prev.replyTo
                    or responsePolicy != prev.responsePolicy
                    or threadId not in (None, prev.threadId)
                    or caseId not in (None, prev.caseId)
                    or (prev.expiresAt is not None and ttl != prev.expiresAt - prev.createdAt)
                ):
                    raise RequestConflict("conflicting client request id")
                recipients = self.db.execute(
                    "SELECT peer FROM events WHERE owner=? AND id=? AND state!='received' ORDER BY seq",
                    (sender, prev.eventId),
                )
                return {
                    "eventId": prev.eventId,
                    "threadId": prev.threadId,
                    "caseId": prev.caseId,
                    "recipients": [row["peer"] for row in recipients],
                }
        if clientSession is not None and not room and replyTo:
            original = self.db.execute(
                """SELECT thread,json_extract(body,'$.caseId') AS case_id FROM events
                   WHERE owner=? AND peer=? AND id=? AND state='received'
                     AND json_extract(body,'$.room') IS NULL""",
                (sender, to, replyTo),
            ).fetchone()
            if (
                not original
                or threadId not in (None, original["thread"])
                or caseId not in (None, original["case_id"])
            ):
                raise ValueError("replyTo must match an incoming event, peer, thread and case")
            threadId, caseId = original
        if not room and not newThread and threadId is None:
            sql = """SELECT thread,body FROM events WHERE owner=? AND peer=?
                     AND json_extract(body,'$.room') IS NULL"""
            args = [sender, to]
            if replyTo:
                sql += " AND id=?"
                args.append(replyTo)
            if caseId:
                sql += " AND json_extract(body,'$.caseId')=?"
                args.append(caseId)
            elif clientSession:
                sql += " AND client_session=?"
                args.append(clientSession)
            if clientSession == "" and not caseId:
                # A shared MCP server without host metadata cannot choose between topics.
                choices = self.db.execute(sql + " GROUP BY thread LIMIT 2", args).fetchall()
                if len(choices) > 1:
                    raise ValueError("choose threadId with list_threads or set newThread=true")
                previous = choices[0] if choices else None
            else:
                previous = self.db.execute(sql + " ORDER BY seq DESC LIMIT 1", args).fetchone()
            if previous:
                threadId = previous["thread"]
                if replyTo and not caseId:
                    caseId = json.loads(previous["body"]).get("caseId")
        if kind == "request_task":
            caseId = caseId or new_id()
        ident, thread = new_id(), threadId or new_id()
        created = int(time.time())
        expires = created + ttl if capability else None
        if expires and deadline is not None:
            expires = min(deadline, expires)
        with self.db:
            for index, target in enumerate(targets):
                e = Event(
                    eventId=ident,
                    threadId=thread,
                    caseId=caseId,
                    sender=sender,
                    to=target,
                    kind=kind,
                    text=text,
                    responsePolicy=responsePolicy,
                    replyTo=replyTo,
                    origin=origin,
                    createdAt=created,
                    capability=capability,
                    room=room,
                    expiresAt=expires,
                    attachments=attachments,
                )
                # A room fan-out has one logical request and one row per recipient.
                self._send(e, parent, clientRequestId if index == 0 else None, clientSession)
        return {"eventId": ident, "threadId": thread, "caseId": caseId, "recipients": targets}

    def _eligible(self, row):
        event = Event.model_validate_json(row["body"])
        try:
            agent = self.authorize(event, False)
            if row["parent"]:
                task = self.task(event.sender, row["parent"])
                if task["status"] in {"canceled", "expired"}:
                    raise ValueError("parent no longer active")
                req = Event.model_validate_json(task["request"])
                self.authorize(req, True)
                runner = agent.runner
                if not self.automatic(req, runner) or not runner.linkMcp:
                    raise ValueError("background access removed")
                allowed = runner.linkMcp.allowed(req.model_dump())
                if event.to not in allowed or (
                    event.capability and event.capability not in allowed[event.to]
                ):
                    raise ValueError("delegation revoked")
        except ValueError:
            if row["attempted"] and (event.capability or row["parent"]):
                state = "unknown"
            elif event.expiresAt and event.expiresAt <= time.time():
                state = "expired"
            elif event.capability or row["parent"]:
                state = "revoked"
            else:
                state = "rejected"
            self._delivery(row, state)
            return None
        return event

    def _delivery(self, row, state):
        self.db.execute("UPDATE events SET state=? WHERE seq=?", (state, row["seq"]))
        self.changed.set()
        if row["parent"] and state != "delivered":
            self._wake_parent(row["owner"], row["parent"])

    def pending(self, node):
        with self.db:
            for row in self.db.execute(
                "SELECT * FROM events WHERE state='queued' AND peer GLOB ? ORDER BY seq",
                (node + "/*",),
            ):
                event = self._eligible(row)
                if event:
                    if not row["attempted"]:
                        self.db.execute("UPDATE events SET attempted=1 WHERE seq=?", (row["seq"],))
                    return row["seq"], event

    def ack(self, seq, ok):
        with self.db:
            row = self.db.execute("SELECT * FROM events WHERE seq=?", (seq,)).fetchone()
            if row and row["state"] in {"queued", "unknown"}:
                self._delivery(row, "delivered" if ok else "rejected")

    def expire(self):
        """Enforce deadlines even while the peer and all clients are offline."""
        now = time.time()
        with self.db:
            self.attachments.expire()
            for row in self.db.execute(
                """SELECT * FROM events WHERE state='queued'
                   AND json_extract(body,'$.expiresAt')<=?""",
                (now,),
            ).fetchall():
                self._eligible(row)
            for row in self.db.execute(
                """SELECT id,version,status,request FROM tasks
                   WHERE status IN ('running','ready','waiting','waiting_children')
                   AND json_extract(request,'$.expiresAt')<=?""",
                (now,),
            ).fetchall():
                self._release(row, "blocked" if row["status"] == "running" else "expired")
                req = Event.model_validate_json(row["request"])
                self._notify_blocked(req, "Task expired. Check effects before resubmitting.")

    def read(self, owner, cursor=0, threadId=None, caseId=None, limit=25):
        self.expire()
        return self._events(owner, cursor, threadId, caseId, limit)

    def inbox(
        self, owner, cursor=None, threadId=None, caseId=None, peer=None, limit=25, clientSession=""
    ):
        """MCP cursors track committed changes, including updates to old events."""
        auto = bool(clientSession and cursor is None and not (threadId or caseId or peer))
        if auto:
            row = self.db.execute(
                "SELECT revision FROM mcp_cursors WHERE owner=? AND session=?",
                (owner, clientSession),
            ).fetchone()
            cursor = row[0] if row else 0
        if cursor is None:
            cursor = 0
        if type(cursor) is not int or not 0 <= cursor < 2**63:
            raise ValueError("invalid inbox cursor")
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("inbox limit must be between 1 and 50")
        if any(
            value is not None and (not isinstance(value, str) or not value)
            for value in (threadId, caseId, peer)
        ):
            raise ValueError("invalid inbox filter")
        if peer and peer not in self.cfg.agents[owner.split("/")[1]].contacts:
            raise ValueError("unknown contact")
        page = self._events(owner, 0, threadId, caseId, limit, peer, sync=True, after=cursor)
        if auto and page["cursor"] > cursor:
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO mcp_cursors VALUES (?,?,?)",
                    (owner, clientSession, page["cursor"]),
                )
        return {
            "events": [entry["event"] for entry in page["entries"]],
            "autoCursor": auto,
            "nextCursor": max(cursor, page["cursor"]),
            "more": page["more"],
        }

    def work_items(self, owner, limit=1, offset=0, *, case_id=None):
        """Rank visible work in SQLite and load text only for the requested page."""
        contacts = self.cfg.agents[owner.split("/")[1]].contacts
        rows = self.db.execute(
            f"""WITH visible AS (
                   SELECT e.seq, coalesce(rd.revision,d.revision) AS revision,
                          coalesce(rd.changed,d.changed) AS updated,
                          CASE WHEN e.state='received'
                               THEN coalesce(json_extract(:states, '$.' || t.status),'unknown')
                               ELSE {REPLY_STATE} END AS state
                   {DIRECT_REQUESTS}
                   JOIN device_changes d ON d.event_seq=e.seq
                   LEFT JOIN device_changes rd ON rd.event_seq=r.seq
                   LEFT JOIN tasks t ON t.owner=e.owner AND t.id=e.id AND t.request=e.body
                   WHERE e.owner=:owner AND json_extract(e.body,'$.kind')='request_task'
                     AND (:case_id IS NULL OR json_extract(e.body,'$.caseId')=:case_id)
                     AND e.peer IN (SELECT value FROM json_each(:contacts))
               ), page AS (
                   SELECT *, count(*) OVER () AS total,
                       CASE
                       WHEN state IN ('input_required','waiting_input','waiting_approval',
                                      'blocked','unknown') THEN 0
                       WHEN state='running' THEN 1
                       WHEN state IN ('ready','queued','delivered') THEN 2
                       ELSE 3 END AS priority
                   FROM visible ORDER BY priority, revision DESC
                   LIMIT :limit OFFSET :offset
               )
               SELECT e.id,e.peer,e.state='received' AS incoming,p.state,p.updated,p.total,
                      json_extract(e.body,'$.caseId') AS case_id,
                      p.state='completed' AND EXISTS (
                          SELECT 1 FROM events v WHERE v.owner=e.owner AND v.peer=e.peer
                            AND v.thread=e.thread AND (v.state='received') != (e.state='received')
                            AND json_extract(v.body,'$.kind')='result'
                            AND json_extract(v.body,'$.caseId')=json_extract(e.body,'$.caseId')
                            AND json_extract(v.body,'$.replyTo')=e.id
                            AND json_extract(v.body,'$.verification') IS NOT NULL
                      ) AS verified,
                      substr(json_extract(e.body,'$.text'),1,80) AS title
               FROM page p JOIN events e ON e.seq=p.seq
               ORDER BY p.priority, p.revision DESC""",
            {
                "owner": owner,
                "states": PICKER_STATES,
                "case_id": case_id,
                "contacts": json.dumps(list(contacts)),
                "limit": limit,
                "offset": offset,
            },
        ).fetchall()
        items = [
            {
                "eventId": row["id"],
                "caseId": row["case_id"],
                "peer": row["peer"],
                "state": row["state"],
                "incoming": bool(row["incoming"]),
                **({"verified": True} if row["verified"] else {}),
                "updatedAt": row["updated"],
                "title": " ".join(row["title"].split()),
            }
            for row in rows
        ]
        return items, rows[0]["total"] if rows else 0

    def reply_status(self, owner, eventId):
        """A snapshot of one outgoing direct request. No read/consume side effects."""
        row = self.db.execute(
            f"""SELECT e.id,e.peer,e.thread,e.state,json_extract(e.body,'$.caseId') AS case_id,
                       r.id AS reply_id,r.body AS reply,{REPLY_STATE} AS response_state
               {DIRECT_REQUESTS}
               WHERE e.owner=? AND e.id=? AND e.state!='received'
                 AND json_extract(e.body,'$.room') IS NULL""",
            (owner, eventId),
        ).fetchone()
        if not row or row["peer"] not in self.cfg.agents[owner.split("/")[1]].contacts:
            raise ValueError("unknown direct send for this identity")
        state = row["response_state"]
        result = {
            "eventId": eventId,
            "threadId": row["thread"],
            "caseId": row["case_id"],
            "delivery": row["state"],
            "state": state,
        }
        if row["reply_id"] and state not in {"running", "waiting_approval", "ready", "notified"}:
            result["reply"] = {k: v for k, v in json.loads(row["reply"]).items() if v is not None}
            if state == "completed":
                result["outcome"] = "verified" if result["reply"].get("verification") else "reported"
        return result

    def recent(self, owner, conversation, limit=50):
        """The console requests the latest window including sent messages and receipts."""
        return self.history(owner, conversation, limit)["events"]

    def threads(self, owner, peer, limit=25, before=None, *, clientSession=None):
        """Group the existing direct event log, including pre-upgrade messages."""
        if peer not in self.cfg.agents[owner.split("/")[1]].contacts:
            raise ValueError("unknown contact")
        if (
            type(limit) is not int
            or not 1 <= limit <= 50
            or (clientSession is not None and not isinstance(clientSession, str))
            or (before is not None and (type(before) is not int or not 0 < before < 2**63))
        ):
            raise ValueError("invalid thread page")
        rows = self.db.execute(
            """WITH grouped AS (
                   SELECT thread,MIN(seq) first,MAX(seq) last,COUNT(*) n FROM events
                   WHERE owner=? AND peer=? AND json_extract(body,'$.room') IS NULL
                     AND (? IS NULL OR client_session=?)
                   GROUP BY thread HAVING (? IS NULL OR MAX(seq) < ?)
                   ORDER BY last DESC LIMIT ?
               )
               SELECT g.thread,g.last,g.n,substr(json_extract(f.body,'$.text'),1,80) title,
                      json_extract(l.body,'$.createdAt') updated
               FROM grouped g JOIN events f ON f.seq=g.first JOIN events l ON l.seq=g.last
               ORDER BY g.last DESC""",
            (owner, peer, clientSession, clientSession, before, before, limit + 1),
        ).fetchall()
        return {
            "threads": [
                {
                    "threadId": r["thread"],
                    "title": r["title"],
                    "count": r["n"],
                    "updatedAt": r["updated"],
                }
                for r in rows[:limit]
            ],
            "nextBefore": rows[limit - 1]["last"] if len(rows) > limit else None,
        }

    def clear_thread(self, owner, peer, thread_id):
        """Delete one Link thread for a local identity.

        Native sessions and the other participant's copy remain independent.
        Active tasks are protected so visual cleanup cannot invalidate work.
        """
        name = owner.split("/", 1)[1]
        if not isinstance(peer, str) or peer not in self.cfg.agents[name].contacts:
            raise ValueError("unknown contact")
        if not isinstance(thread_id, str) or not thread_id:
            raise ValueError("invalid thread")
        rows = self.db.execute(
            "SELECT id,body FROM events WHERE owner=? AND peer=? AND thread=?",
            (owner, peer, thread_id),
        ).fetchall()
        if not rows:
            return {"removed": 0, "threadId": thread_id}
        event_ids = [row["id"] for row in rows]
        marks = ",".join("?" for _ in event_ids)
        active = self.db.execute(
            f"""SELECT status FROM tasks WHERE owner IN (?,?) AND id IN ({marks})
                AND status IN ('ready','running','waiting','waiting_children')""",
            [owner, peer, *event_ids],
        ).fetchone()
        if active:
            raise ValueError("活动任务不能删除")

        attachment_ids = set()
        for row in rows:
            try:
                event = Event.model_validate_json(row["body"])
            except ValueError:
                continue
            attachment_ids.update(a.id for a in event.attachments or [])
        with self.db:
            self.db.execute(
                f"DELETE FROM tasks WHERE owner=? AND id IN ({marks})",
                [owner, *event_ids],
            )
            self.db.execute(
                "DELETE FROM events WHERE owner=? AND peer=? AND thread=?",
                (owner, peer, thread_id),
            )
            # Devices receive a new sync scope and rebuild their cache instead
            # of retaining deleted rows behind an incremental cursor.
            self.db.execute("UPDATE sync_source SET id=lower(hex(randomblob(16)))")

        remaining_attachments = set()
        for row in self.db.execute("SELECT body FROM events").fetchall():
            try:
                event = Event.model_validate_json(row["body"])
            except ValueError:
                continue
            remaining_attachments.update(a.id for a in event.attachments or [])
        for ident in attachment_ids:
            if ident in remaining_attachments:
                continue
            row = self.db.execute(
                "SELECT path FROM attachments WHERE id=?", (ident,)
            ).fetchone()
            if row:
                if row["path"]:
                    Path(row["path"]).unlink(missing_ok=True)
                with self.db:
                    self.db.execute("DELETE FROM attachments WHERE id=?", (ident,))
        self.changed.set()
        return {"removed": len(rows), "threadId": thread_id}

    def history(self, owner, conversation, limit, before=None, threadId=None):
        page = self._events(owner, 0, threadId, None, limit, conversation, before)
        return {"events": page["events"][::-1], "nextBefore": page["nextCursor"] or None}

    def device_revision(self, owner):
        return self.db.execute(
            "SELECT coalesce(max(revision),0) FROM device_changes WHERE owner=?", (owner,)
        ).fetchone()[0]

    def device_changed_peers(self, owner, after=0, *, alerts=None):
        """Return conversations touched after a device cursor.

        The device notification stream uses this small projection so clients
        can refresh only affected conversations. The event body remains the
        source of truth and no message text is included in the notification.
        """
        rows = self.db.execute(
            """SELECT e.body FROM device_changes d JOIN events e ON e.seq=d.event_seq
               WHERE d.owner=? AND d.revision>? ORDER BY d.revision""",
            (owner, after),
        ).fetchall()
        peers = set()
        for row in rows:
            event = Event.model_validate_json(row["body"])
            peer = event.sender if owner == event.to else event.to
            if peer not in self.cfg.agents[owner.split("/", 1)[1]].contacts:
                continue
            peers.add(peer)
            if alerts is None or event.to != owner or event.room:
                continue
            if event.caseId and event.kind in ("result", "blocked", "question"):
                alerts[(owner, peer, event.caseId)] = {
                    "kind": event.kind, "agent": owner.split("/")[1],
                    "peer": peer, "caseId": event.caseId,
                }
            elif (event.kind == "message" and event.responsePolicy == "none"
                  and not event.replyTo and not event.caseId
                  and self.cfg.agents[owner.split("/")[1]].human):
                alerts[(owner, peer, event.eventId)] = {
                    "kind": "message", "agent": owner.split("/")[1],
                    "peer": peer, "eventId": event.eventId,
                }
        return sorted(peers)

    def device_changes(self, owner, conversation, limit, after=None):
        return self._events(owner, 0, None, None, limit, conversation, sync=True, after=after)

    def _events(
        self,
        owner,
        cursor,
        threadId,
        caseId,
        limit,
        conversation=None,
        before=None,
        *,
        sync=False,
        after=None,
    ):
        sql = """SELECT seq,body,state,t.status,t.version,t.checkpoint FROM events e
                 LEFT JOIN tasks t ON e.owner=t.owner AND e.id=t.id AND e.body=t.request
                 WHERE e.owner=? AND seq>?"""
        params = [owner, cursor]
        if sync:
            sql = """SELECT e.seq,e.body,e.state,t.status,t.version,t.checkpoint,d.revision,d.changed
                     FROM device_changes d JOIN events e ON e.seq=d.event_seq
                     LEFT JOIN tasks t ON e.owner=t.owner AND e.id=t.id AND e.body=t.request
                     WHERE d.owner=? AND d.revision>?"""
            params = [owner, after or 0]
        if threadId:
            sql += " AND thread=?"
            params.append(threadId)
        if caseId:
            sql += " AND json_extract(body,'$.caseId')=?"
            params.append(caseId)
        if conversation is not None:
            if before is not None:
                sql += " AND seq<?"
                params.append(before)
            if conversation.startswith("#"):
                # Room sends have one copy per recipient. Show one outgoing bubble.
                sql += """ AND json_extract(body,'$.room')=?
                           AND (state='received' OR seq=(
                             SELECT MIN(sent.seq) FROM events sent
                             WHERE sent.owner=e.owner AND sent.id=e.id AND sent.state!='received'
                           ))"""
                params.append(conversation[1:])
            else:
                sql += " AND peer=? AND json_extract(body,'$.room') IS NULL"
                params.append(conversation)
        elif not threadId and not caseId:
            sql += " AND state='received'"
        items = []
        delta = sync and after is not None
        order = "d.revision" if delta else "seq DESC" if conversation else "seq"
        limit = min(50, max(1, limit))
        rows = self.db.execute(
            sql + f" ORDER BY {order} LIMIT ?", (*params, limit + int(sync))
        ).fetchall()
        more = sync and len(rows) > limit
        for row in rows[:limit]:
            e = Event.model_validate_json(row["body"])
            peer = e.sender if owner == e.to else e.to
            cursor = row["seq"]
            if peer not in self.cfg.agents[owner.split("/")[1]].contacts:
                continue
            if e.room and not {owner, peer}.issubset(self.cfg.rooms.get(e.room, [])):
                continue
            item = e.model_dump(exclude_none=True) | {"delivery": row["state"]}
            if row["status"]:
                item["task"] = {
                    "taskId": e.eventId,
                    "version": row["version"],
                    "status": row["status"],
                    "checkpoint": row["checkpoint"],
                }
                item["work"] = work_projection(e, row["state"], row["status"])
            else:
                item["work"] = work_projection(e, row["state"])
            if sync:
                item = {"seq": cursor, "changedAt": row["changed"], "event": item}
            items.append(item)
        if sync:
            # Advance even when the page only contains invisible room members.
            return {
                "entries": items if delta else items[::-1],
                "cursor": rows[limit - 1]["revision"]
                if delta and more
                else self.device_revision(owner),
                "more": bool(delta and more),
                "nextBefore": cursor if not delta and more else None,
            }
        return {"events": items, "nextCursor": cursor}

    def task(self, owner, taskId):
        row = self.db.execute(
            "SELECT * FROM tasks WHERE owner=? AND id=?", (owner, taskId)
        ).fetchone()
        if not row:
            raise ValueError("unknown task")
        return row

    def replies(self, owner, request, sent, cursor):
        """Only direct replies to IDs created by this turn, from the expected contact."""
        if type(cursor) is not int or not 0 <= cursor < 2**63:
            raise ValueError("invalid cursor")
        rows = self.db.execute(
            """SELECT d.revision,body,state FROM events
               JOIN device_changes d ON d.event_seq=events.seq
               JOIN json_each(?) AS target
               ON target.value=peer AND
                  ((state='received' AND target.key=json_extract(body,'$.replyTo'))
                     OR (state IN ('rejected','expired','unknown','revoked') AND target.key=events.id))
               WHERE d.owner=? AND thread=? AND d.revision>?
               AND json_extract(body,'$.caseId')=? AND json_extract(body,'$.room') IS NULL
               ORDER BY d.revision LIMIT 26""",
            (json.dumps(sent), owner, request["threadId"], cursor, request["caseId"]),
        ).fetchall()
        events = []
        for row in rows[:25]:
            cursor = row["revision"]
            parsed = Event.model_validate_json(row["body"])
            event = parsed.model_dump(exclude_none=True)
            events.append(
                event
                | {
                    "delivery": row["state"],
                    "work": work_projection(parsed, row["state"]),
                }
            )
        return {"events": events, "nextCursor": cursor, "more": len(rows) > 25}

    def sent_count(self, owner, parent):
        return self.db.execute(
            "SELECT count(*) FROM events WHERE owner=? AND parent=?", (owner, parent)
        ).fetchone()[0]

    def children(self, owner, parent):
        """Scope is the parent task, never the whole conversation."""
        return self.db.execute(
            """SELECT e.id,e.peer,e.state,e.body,r.body AS reply FROM events e
               LEFT JOIN events r ON r.owner=e.owner AND r.peer=e.peer AND r.id=e.response
               WHERE e.owner=? AND e.parent=? AND json_extract(e.body,'$.kind')='request_task'
               ORDER BY e.seq""",
            (owner, parent),
        ).fetchall()

    def _waiting(self, owner, parent):
        return (
            self.db.execute(
                """SELECT 1 FROM events WHERE owner=? AND parent=? AND response IS NULL
               AND state IN ('queued','delivered') AND json_extract(body,'$.kind')='request_task'
               LIMIT 1""",
                (owner, parent),
            ).fetchone()
            is not None
        )

    def suspend(self, job):
        """Release the worker without losing the scoped subtask references."""
        owner = job["request"]["to"]
        with self.db:
            if not self._waiting(owner, job["taskId"]):
                return False
            validate_transition("running", "waiting_children")
            return (
                self.db.execute(
                    """UPDATE tasks SET status='waiting_children',version=version+1,claim=NULL
                   WHERE owner=? AND id=? AND version=? AND claim=? AND status='running'""",
                    (owner, job["taskId"], job["version"], job["claim"]),
                ).rowcount
                == 1
            )

    def _wake_parent(self, owner, parent):
        if not self._waiting(owner, parent):
            validate_transition("waiting_children", "ready")
            self.db.execute(
                """UPDATE tasks SET status='ready',version=version+1
                   WHERE owner=? AND id=? AND status='waiting_children'""",
                (owner, parent),
            )

    def _report(self, req, kind, text, verification=None):
        event = Event(
            threadId=req.threadId,
            caseId=req.caseId,
            sender=req.to,
            to=req.sender,
            kind=kind,
            text=text,
            replyTo=req.eventId,
            verification=verification,
        )
        self._send(event)
        return event.eventId

    def _release(self, row, status, automatic=False):
        """Change an unclaimed or interrupted task within the caller's transaction."""
        validate_transition(row["status"], status)
        updated = self.db.execute(
            """UPDATE tasks SET status=?,automatic=?,claim=NULL,version=version+1
               WHERE id=? AND status=? AND version=?""",
            (status, automatic, row["id"], row["status"], row["version"]),
        )
        if not updated.rowcount:
            raise ValueError("stale task")

    def claim(self, owner, taskId, expectedVersion, takeover=False, *, worker=False):
        key = secrets.token_urlsafe(24)
        with self.db:
            row = self.task(owner, taskId)
            req = Event.model_validate_json(row["request"])
            self.authorize(req, True)
            if takeover is not False and takeover is not True:
                raise ValueError("invalid takeover")
            validate_transition(row["status"], "running")
            changed = self.db.execute(
                """UPDATE tasks SET status='running',claim=?,version=version+1,automatic=?
                   WHERE owner=? AND id=? AND version=? AND
                     ((?=0 AND status='ready') OR (?=1 AND status='running' AND automatic=0))""",
                (
                    key,
                    row["automatic"] if worker else 0,
                    owner,
                    taskId,
                    expectedVersion,
                    takeover,
                    takeover,
                ),
            )
            if not changed.rowcount:
                raise ValueError("task is already claimed or stale")
            self._report(req, "started", "Task accepted")
            self.audit(
                owner,
                "task.claimed",
                req.sender,
                taskId,
                {"version": expectedVersion + 1, "takeover": takeover},
            )
        return {
            "taskId": taskId,
            "version": expectedVersion + 1,
            "claim": key,
            "request": req.model_dump(exclude_none=True),
            "checkpoint": row["checkpoint"],
            "answerId": row["answer"],
        }

    def finish(self, owner, taskId, claim, text, status="completed", background=False, *, verification=None):
        if verification is not None and status != "completed":
            raise ValueError("only finished results carry verification")
        if not (0 < len(text) <= 8192 and text.strip()):
            raise ValueError("empty or oversized result")
        with self.db:
            row = self.task(owner, taskId)
            if row["status"] != "running" or not secrets.compare_digest(row["claim"], claim):
                raise ValueError("stale or invalid claim")
            validate_transition(row["status"], status)
            req = Event.model_validate_json(row["request"])
            if status != "blocked":
                agent = self.authorize(req, True)
                if background and not self.automatic(req, agent.runner):
                    raise ValueError("no authorized background runner")
            question = None
            if status == "waiting":
                question = self._report(req, "question", text)
            elif status != "ready":
                self._report(req, "result" if status == "completed" else "blocked", text, verification)
            self.db.execute(
                """UPDATE tasks SET status=?,version=version+1,checkpoint=?,
                    automatic=?,claim=NULL,question=?,
                    answer=CASE WHEN ? THEN NULL ELSE answer END WHERE id=?""",
                (
                    status,
                    row["checkpoint"] if status == "blocked" else text,
                    (row["automatic"] or HANDOFF) if background else 0,
                    question,
                    bool(question),
                    taskId,
                ),
            )
            self.audit(
                owner,
                "task.finished",
                req.sender,
                taskId,
                {"status": status, "version": row["version"] + 1},
            )
        return {"taskId": taskId, "status": status, "version": row["version"] + 1}

    def cancel(self, owner, taskId, expectedVersion, *, notify_optional=False):
        with nullcontext() if self.db.in_transaction else self.db:
            row = self.task(owner, taskId)
            if row["version"] != expectedVersion:
                raise ValueError("task already finished or stale")
            self._release(row, "canceled")
            self.db.execute(
                """UPDATE events SET state=CASE WHEN attempted THEN 'unknown'
                               ELSE 'revoked' END
                               WHERE owner=? AND parent=? AND state='queued'""",
                (owner, taskId),
            )
            try:
                self._report(
                    Event.model_validate_json(row["request"]), "canceled", "Task canceled locally"
                )
            except ValueError:
                if not notify_optional:
                    raise
            req = Event.model_validate_json(row["request"])
            self.audit(
                owner,
                "task.canceled",
                req.sender,
                taskId,
                {"version": row["version"] + 1},
            )
        return {"status": "canceled", "taskId": taskId}

    def answer(self, owner, req, answer_id):
        """The exact incoming answer that woke a waiting task, independent of log size."""
        row = self.db.execute(
            """SELECT body FROM events WHERE owner=? AND peer=? AND thread=? AND id=?
               AND state='received' AND json_extract(body,'$.caseId')=?
               AND json_extract(body,'$.room') IS NULL""",
            (owner, req["sender"], req["threadId"], answer_id, req["caseId"]),
        ).fetchone()
        if not row:
            raise ValueError("missing task answer")
        return Event.model_validate_json(row["body"]).model_dump(exclude_none=True)

    def evidence(self, req, cursor=0):
        """Only evidence explicitly shared by this requester in this task's case."""
        if type(cursor) is not int or not 0 <= cursor < 2**63:
            raise ValueError("invalid cursor")
        rows = self.db.execute(
            """SELECT d.revision,body FROM events JOIN device_changes d ON d.event_seq=events.seq
               WHERE d.owner=? AND peer=? AND thread=? AND d.revision>?
               AND state='received' AND json_extract(body,'$.caseId')=?
               AND json_extract(body,'$.room') IS NULL
               AND json_extract(body,'$.kind') IN ('evidence','proposal')
               ORDER BY d.revision LIMIT 11""",
            (req["to"], req["sender"], req["threadId"], cursor, req["caseId"]),
        ).fetchall()
        events = []
        for row in rows[:10]:
            cursor = row["revision"]
            parsed = Event.model_validate_json(row["body"])
            events.append(
                parsed.model_dump(exclude_none=True)
                | {"delivery": "received", "work": work_projection(parsed, "received")}
            )
        return {
            "events": events,
            "nextCursor": cursor,
            "more": len(rows) > 10,
        }

    def recover(self, owner, taskId, expectedVersion):
        # Manual reconciliation only. Never retry a possibly completed run at startup.
        with self.db:
            row = self.task(owner, taskId)
            if row["status"] != "blocked" or row["version"] != expectedVersion:
                raise ValueError("task is not blocked or stale")
            self.authorize(Event.model_validate_json(row["request"]), True)
            self._release(row, "ready")
        return {"taskId": taskId, "version": expectedVersion + 1, "status": "ready"}

    def next_auto(self, owner):
        row = self.db.execute(
            """SELECT t.id,t.version,t.automatic FROM tasks t
               JOIN events e ON e.owner=t.owner AND e.id=t.id AND e.body=t.request
               WHERE t.automatic!=0 AND t.status='ready' AND t.owner=?
               AND NOT EXISTS (SELECT 1 FROM events c WHERE c.owner=e.owner AND c.peer=e.peer
                               AND c.thread=e.thread AND c.seq<e.seq AND c.chat='ready')
               ORDER BY e.seq LIMIT 1""",
            (owner,),
        ).fetchone()
        if not row:
            return None
        try:
            req = Event.model_validate_json(self.task(owner, row["id"])["request"])
            runner = self.cfg.agents[owner.split("/")[1]].runner
            if (
                not runner
                or not self.automatic(req, runner)
                or (row["automatic"] == ON_REQUEST and not runner.onRequest)
            ):
                raise ValueError("background policy changed")
            return self.claim(owner, row["id"], row["version"], worker=True)
        except ValueError:
            with self.db:
                self.db.execute("UPDATE tasks SET automatic=0 WHERE id=?", (row["id"],))
