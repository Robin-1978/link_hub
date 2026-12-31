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
        agent.project,
        cfg.agents[other].project if remote == node else cfg.peerProjects.get(peer),
        sorted(agent.contacts[peer]),
        peer in agent.chatFrom,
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


class NativeSession:
    def __init__(self, node, request):
        self.node = node
        self.owner, self.peer = request["to"], request["sender"]
        agent = node.cfg.agents[self.owner.split("/")[1]]
        capability = request.get("capability")
        # Direct turns can share native history only when the peer can chat
        # and the task does not mount a more privileged delegation server.
        access = agent.runner.linkMcp if agent.runner else None
        direct = (
            self.peer in agent.chatFrom
            and agent.chat_enabled
            and not request.get("origin")
            and not request.get("replyTo")
            and not (capability and access and access.allowed(request))
        )
        scope = [
            request["threadId"],
            None if direct else capability,
            request.get("origin"),
            bool(request.get("replyTo")),
        ]
        # Resolve the same local grant on either side of a discussion/work
        # transition. Crossing the approval boundary starts a fresh context.
        self.grant = None
        if direct:
            groups = node.store.collaborations
            pair = groups.group(self.peer), groups.group(self.owner)
            row = node.store.db.execute(
                "SELECT id FROM collaborations WHERE source=? AND target=? AND approved=1", pair
            ).fetchone()
            if row:
                self.grant = row["id"]
        elif request.get("kind") == "request_task":
            self.grant = node.store.task(self.owner, request["eventId"])["collaboration"]
        if self.grant:
            scope.append(self.grant)
        # A chat must never resume a project-bound execution context.
        self.directory = agent.runner.projectDirectory if capability == "project" else None
        if self.directory:
            scope.append(["project", self.directory])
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
        if (
            self.grant
            and not self.grant.startswith("same:")
            and not self.node.store.db.execute(
                "SELECT 1 FROM collaborations WHERE id=? AND approved=1", (self.grant,)
            ).fetchone()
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
