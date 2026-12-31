"""Directional grants belong to the receiving Node. Project names never come from task text."""

import hashlib
import json

from .events import Event, new_id
from .task_states import validate_transition


class Collaborations:
    def __init__(self, store, home):
        self.store, self.home = store, home
        self.db, self.cfg = store.db, store.cfg

    def group(self, address):
        node, name = address.split("/")
        if node == self.cfg.nodeId:
            project = self.cfg.agents[name].project
        else:
            project = self.cfg.peerProjects.get(address)
        # An unassigned identity has its own namespace, even if its name matches a project.
        return f"{node}/@{project}" if project else address

    def pair(self, req):
        if req.kind != "request_task":
            return None
        target = self.cfg.agents[req.to.split("/")[1]]
        node, name = req.sender.split("/")
        if target.human or (node == self.cfg.nodeId and self.cfg.agents[name].human):
            return None
        # Old unassigned integrations keep their named allowlists. New clients send
        # a single generic request. Assigning a project also gates legacy labels.
        if not target.project and req.capability != "project":
            return None
        return self.group(req.sender), self.group(req.to)

    def policy(self, source, target):
        links = []
        for name, agent in sorted(self.cfg.agents.items()):
            local = f"{self.cfg.nodeId}/{name}"
            if agent.human or self.group(local) != target:
                continue
            for peer in sorted(agent.contacts):
                if self.group(peer) != source:
                    continue
                node, remote = peer.split("/")
                if node == self.cfg.nodeId:
                    identity = self.cfg.agents[remote].token
                else:
                    pin = self.home / "peers" / (node + ".crt")
                    identity = pin.read_text() if pin.is_file() else None
                links.append(
                    (
                        local,
                        peer,
                        identity,
                        agent.token,
                        agent.origins,
                        agent.runner.model_dump() if agent.runner else None,
                    )
                )
        return hashlib.sha256(
            json.dumps([source, target, links], sort_keys=True).encode()
        ).hexdigest()

    def admit(self, req):
        pair = self.pair(req)
        if not pair:
            return None, True
        if pair[0] == pair[1]:
            return "same:" + self.policy(*pair), True
        row = self.db.execute(
            "SELECT * FROM collaborations WHERE source=? AND target=?", pair
        ).fetchone()
        if row:
            if row["policy"] != self.policy(*pair):
                raise ValueError("project membership changed")
            return row["id"], bool(row["approved"])
        if self.db.execute("SELECT count(*) FROM collaborations").fetchone()[0] >= 32:
            raise ValueError("too many project connections")
        key = new_id()
        self.db.execute(
            "INSERT INTO collaborations(id,source,target,policy) VALUES(?,?,?,?)",
            (key, *pair, self.policy(*pair)),
        )
        return key, False

    def check(self, req):
        pair = self.pair(req)
        job = self.store.task(req.to, req.eventId)
        grant = job["collaboration"]
        if not grant and not pair:
            return
        if grant and pair:
            policy = self.policy(*pair)
            if pair[0] == pair[1] and grant == "same:" + policy:
                return
            if self.db.execute(
                """SELECT 1 FROM collaborations
                WHERE id=? AND approved=1 AND source=? AND target=? AND policy=?""",
                (grant, *pair, policy),
            ).fetchone():
                return
        raise ValueError("project approval required")

    def automatic(self, req, runner):
        if not runner:
            return False
        if self.pair(req) and not req.replyTo and runner.kind in ("acp", "codex"):
            return True
        return req.capability in runner.auto

    def list(self):
        results = []
        for row in self.db.execute("SELECT * FROM collaborations ORDER BY approved,rowid"):
            item = {k: row[k] for k in ("id", "source", "target")}
            item["approved"] = bool(row["approved"])
            if not row["approved"]:
                first = self.db.execute(
                    """SELECT request FROM tasks
                    WHERE collaboration=? AND status='approval' ORDER BY rowid LIMIT 1""",
                    (row["id"],),
                ).fetchone()
                if not first:
                    continue
                req = Event.model_validate_json(first["request"])
                item.update(
                    sender=req.sender,
                    recipient=req.to,
                    preview=req.text[:256] + ("…" if len(req.text) > 256 else ""),
                )
            results.append(item)
        return results

    def prune(self):
        """Drop stale trust on a contact, certificate, group or runner change."""
        stopped = []
        with self.db:
            for row in self.db.execute("SELECT * FROM collaborations").fetchall():
                if self.policy(row["source"], row["target"]) != row["policy"]:
                    stopped.extend(self._remove(row["id"]))
            self.clear_empty()
        return stopped

    def clear_empty(self):
        self.db.execute("""DELETE FROM collaborations WHERE approved=0 AND NOT EXISTS
            (SELECT 1 FROM tasks WHERE collaboration=collaborations.id AND status='approval')""")

    def _remove(self, key):
        jobs = self.db.execute(
            """SELECT * FROM tasks WHERE collaboration=?
            AND status NOT IN ('expired','completed','canceled')""",
            (key,),
        ).fetchall()
        self.db.execute("DELETE FROM collaborations WHERE id=?", (key,))
        self.db.execute("DELETE FROM native_sessions WHERE json_extract(scope,'$[4]')=?", (key,))
        for job in jobs:
            self.store.cancel(job["owner"], job["id"], job["version"], notify_optional=True)
        return [job["id"] for job in jobs]

    def decide(self, key, action):
        self.store.expire()
        with self.db:
            row = self.db.execute("SELECT * FROM collaborations WHERE id=?", (key,)).fetchone()
            if not row or bool(row["approved"]) != (action == "revoke"):
                raise ValueError("项目授权已变化，请刷新")
            if action in ("reject", "revoke"):
                return self._remove(key)
            if action != "approve" or self.policy(row["source"], row["target"]) != row["policy"]:
                raise ValueError("项目成员已变化")
            self.db.execute("UPDATE collaborations SET approved=1 WHERE id=?", (key,))
            jobs = self.db.execute(
                "SELECT * FROM tasks WHERE collaboration=? AND status='approval'", (key,)
            ).fetchall()
            if not jobs:
                raise ValueError("申请已过期")
            for job in jobs:
                req = Event.model_validate_json(job["request"])
                agent = self.store.authorize(req, True)
                auto = self.automatic(req, agent.runner) and agent.runner.onRequest
                validate_transition(job["status"], "ready")
                self.db.execute(
                    """UPDATE tasks SET status='ready',automatic=?,version=version+1
                                  WHERE id=?""",
                    (auto, job["id"]),
                )
                if not req.replyTo:
                    self.store._report(req, "ready", "已批准，等待接手")
        return []
