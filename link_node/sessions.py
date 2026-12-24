"""Only the executing node knows how a Link thread maps to a runner session."""

import hashlib
import json
import os

from .events import new_id


def _policy(cfg, home, owner, peer):
    node, name = owner.split("/")
    agent = cfg.agents.get(name)
    if node != cfg.nodeId or not agent or peer not in agent.contacts:
        return None
    runner = agent.runner
    if not runner or runner.kind == "json":
        return None
    remote, other = peer.split("/")
    if remote == node:
        identity = cfg.agents[other].token
    else:
        pin = home / "peers" / f"{remote}.crt"
        identity = hashlib.sha256(pin.read_bytes()).hexdigest() if pin.exists() else None
    # Changing an adapter, project command, login environment or grant starts
    # a fresh context. Never persist the underlying credentials here.
    policy = [
        str(home.resolve()),
        agent.token,
        identity,
        sorted(agent.contacts[peer]),
        agent.origins,
        runner.model_dump(),
        {key: os.getenv(key) for key in runner.passEnv},
    ]
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


def prune_sessions(db, cfg, home):
    """Forget old bindings even if the same grant is restored later."""
    with db:
        rows = db.execute("SELECT DISTINCT owner,peer,policy FROM native_sessions").fetchall()
        for owner, peer, policy in rows:
            if _policy(cfg, home, owner, peer) != policy:
                db.execute("DELETE FROM native_sessions WHERE owner=? AND peer=?", (owner, peer))
            elif peer not in cfg.agents[owner.split("/")[1]].chatFrom:
                db.execute(
                    """DELETE FROM native_sessions WHERE owner=? AND peer=?
                              AND json_extract(scope,'$[1]') IS NULL""",
                    (owner, peer),
                )


class NativeSession:
    def __init__(self, node, request):
        self.node = node
        self.owner, self.peer = request["to"], request["sender"]
        # Distinguish direct work from delegation, even with an identical thread ID.
        scope = [
            request["threadId"],
            request.get("capability"),
            request.get("origin"),
            bool(request.get("replyTo")),
        ]
        # Old chat and integration bindings survive upgrades. Re-approval always
        # gets a fresh execution context, even on the same Link thread.
        if request.get("kind") == "request_task":
            grant = node.store.task(self.owner, request["eventId"])["collaboration"]
            if grant:
                scope.append(grant)
        self.scope = json.dumps(scope)
        self.policy = _policy(node.cfg, node.home, self.owner, self.peer)
        row = node.store.db.execute(
            """SELECT workspace,native_id FROM native_sessions
               WHERE owner=? AND peer=? AND scope=? AND policy=?""",
            (self.owner, self.peer, self.scope, self.policy),
        ).fetchone()
        self.workspace, self.id = row if row else (new_id(), None)
        self.work = node.home / "work" / self.owner.split("/")[1] / "sessions" / self.workspace

    def remember(self, native_id):
        if not isinstance(native_id, str) or not native_id.strip() or len(native_id) > 512:
            raise ValueError("invalid native session")
        if self.id is not None and self.id != native_id:
            raise ValueError("unexpected native session")
        self.id = native_id

    def save(self):
        if not self.policy or self.policy != _policy(
            self.node.cfg, self.node.home, self.owner, self.peer
        ):
            return
        with self.node.store.db as db:
            key = (self.owner, self.peer, self.scope)
            if self.id is None:
                db.execute("DELETE FROM native_sessions WHERE owner=? AND peer=? AND scope=?", key)
            else:
                db.execute(
                    """INSERT OR REPLACE INTO native_sessions
                       (owner,peer,scope,policy,workspace,native_id) VALUES (?,?,?,?,?,?)""",
                    (*key, self.policy, self.workspace, self.id),
                )
