"""Native project picker. Only the node resolves opaque handles into directories or sessions."""

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from . import _protocol as rpc
from .events import new_id
from .project_registry import PROVIDERS
from .projects import UNAVAILABLE

PAGE = 80


def handle(*parts):
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def label(text):
    return " ".join((text or "").split())[:80]


def page(items, offset):
    return {"items": items[offset : offset + PAGE], "more": len(items) > offset + PAGE}


@dataclass
class Project:
    path: Path
    sessions: dict = field(default_factory=dict)
    updated: int = 0


def index(source, home, entries):
    projects = {}
    for entry in entries:
        try:
            raw = Path(entry.directory)
            if not raw.is_absolute():
                continue
            path = raw.resolve(strict=True)
            if not path.name or path.is_relative_to(home) or not path.is_dir():
                continue
        except (ValueError, OSError, RuntimeError, TypeError):
            continue
        project = projects.setdefault(handle(source, str(path)), Project(path))
        project.updated = max(project.updated, entry.updated)
        if entry.native:
            project.sessions[handle(source, str(path), entry.native)] = entry
    return projects


async def discover(source, home, grant):
    async with PROVIDERS[grant["provider"]](grant).connect() as adapter:
        entries = [entry async for entry in adapter.entries()]
    return await asyncio.to_thread(index, source, home, entries)


def session_list(project):
    return [
        {"id": key, "title": label(entry.title) or "未命名会话", "updatedAt": entry.updated}
        for key, entry in sorted(project.sessions.items(), key=lambda item: -item[1].updated)
    ]


async def bound_sessions(node, name, selected=None):
    """Resolve opaque handles only in the Agent's explicitly bound project."""
    from . import development

    agent = node.cfg.agents[name]
    runner = agent.runner
    kind = development.provider(agent)
    if (
        kind not in {"codex", "opencode"}
        or runner.executionMode != "trusted"
        or not runner.projectDirectory
    ):
        raise ValueError("bind a project to a trusted Codex or OpenCode runner first")
    home = node.home.resolve()
    executable = development.native_client(kind, runner)
    if not executable:
        raise ValueError("native client unavailable")
    source = handle(node.cfg.nodeId, name, kind)
    try:
        path = directory(Path(runner.projectDirectory), home)
        grant = {"provider": kind, "directory": str(path), "executable": executable, "native": None}
        projects = await asyncio.wait_for(discover(source, home, grant), 12)
    except UNAVAILABLE as exc:
        raise ValueError("native sessions unavailable") from exc
    if node.cfg.agents[name] is not agent or runner.projectDirectory != str(path):
        raise ValueError("project changed")
    project = projects.get(handle(source, str(path)))
    if selected is None:
        return session_list(project) if project else []
    entry = project.sessions.get(selected) if project else None
    if not entry:
        raise ValueError("unknown session in this project")
    try:
        async with PROVIDERS[kind](dict(grant, native=entry.native)).connect() as adapter:
            idle = await adapter.verify() == "idle" and not any(await adapter.pending_inputs())
    except UNAVAILABLE as exc:
        raise ValueError("native session unavailable") from exc
    if not idle:
        raise ValueError("native session has active or queued work")
    if node.cfg.agents[name] is not agent or runner.projectDirectory != str(path):
        raise ValueError("project changed")
    return entry.native


def project_list(projects):
    names = [p.path.name for p in projects.values()]
    result = []
    for key, project in projects.items():
        path = project.path
        title = path.name if names.count(path.name) == 1 else f"{path.parent.name}/{path.name}"
        result.append(
            {
                "id": key,
                "title": label(title) or "项目",
                "updatedAt": project.updated,
                "count": len(project.sessions),
            }
        )
    return sorted(result, key=lambda i: -i["updatedAt"])


def directory(path, home, root=None):
    # Re-resolve before every use. Reject replaced directories, symlinks and junctions.
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not path.is_dir()
        or path.is_relative_to(home)
    ):
        raise ValueError("invalid directory")
    if root is not None and not path.is_relative_to(root):
        raise ValueError("outside workspace")
    return path


def children(parent, home):
    result = []
    for path in parent.iterdir():
        if path.name.startswith(".") or not label(path.name):
            continue
        try:
            if not path.is_symlink() and path.is_dir():
                result.append(directory(path, home, parent))
        except (OSError, RuntimeError, ValueError):
            continue
    return sorted(result, key=lambda p: p.name.casefold())


def new_folder(name):
    if (
        name != name.strip()
        or not re.fullmatch(r"[\w-][\w .-]{0,79}", name)
        or name.endswith(".")
        or PureWindowsPath(name).is_reserved()
    ):
        raise ValueError("invalid folder name")
    return name


class Catalog:
    """Per-connection metadata only. Grants and creation receipts survive reconnects."""

    def __init__(self, node, device):
        self.node, self.device = node, device
        self.db = node.store.db
        self.home = node.home.resolve()
        self.indexes = {}
        self.folders = {}

    def source(self, ident, expected=None):
        row = self.db.execute(
            """SELECT s.* FROM development_sources s JOIN devices d ON s.device=d.id
               WHERE s.id=? AND d.id=? AND d.admin=1 AND d.writable=1""",
            (ident, self.device),
        ).fetchone()
        if not row or (expected is not None and dict(row) != expected):
            raise PermissionError()
        return dict(row)

    async def projects(self, source, refresh=False):
        key = source["id"]
        cached = self.indexes.get(key)
        if refresh or not cached or cached[0] < time.monotonic() or cached[2] != source:
            grant = dict(
                source,
                directory=str(Path.home()),
                native=None,
                _db=self.db,
            )
            projects = await discover(key, self.home, grant)
            self.source(key, source)
            self.indexes[key] = time.monotonic() + 90, projects, source
        return self.indexes[key][1]

    async def browse(self, source, query):
        if not source["workspace"]:
            raise PermissionError()
        root = Path(source["workspace"])
        folders = self.folders.setdefault(source["id"], {})
        parent = folders[query.parent] if query.parent else root
        directory(parent, self.home, root)
        paths = await asyncio.to_thread(children, parent, self.home)
        self.source(source["id"], source)

        def remember(path):
            ident = handle(source["id"], "folder", str(path))
            folders[ident] = path
            return ident

        result = page(
            [{"id": remember(p), "title": label(p.name), "updatedAt": 0} for p in paths], query.offset
        )
        return dict(result, parent=remember(parent), title=label(parent.name))

    async def dispatch(self, query):
        source = self.source(query.source)
        if isinstance(query, rpc.DevelopmentFolders):
            return await asyncio.wait_for(self.browse(source, query), 12)
        if isinstance(query, rpc.DevelopmentList):
            projects = await asyncio.wait_for(
                self.projects(source, query.refresh and not query.offset), 12
            )
            if not query.project:
                return page(project_list(projects), query.offset)
            return page(session_list(projects[query.project]), query.offset)
        return await self.select(source, query)

    def attach(self, grant):
        # Only watch recently opened sessions, never every item in the catalog.
        db = self.db
        existing = db.execute(
            "SELECT * FROM development_sessions WHERE source=:id AND native=:native",
            grant,
        ).fetchone()
        if existing:
            if existing["directory"] != grant["directory"]:
                raise ValueError("session moved")
            share = existing["id"]
        else:
            share = new_id()
            db.execute(
                """INSERT INTO development_sessions
                   (id,source,title,directory,native,touched)
                   VALUES(:share,:id,:title,:directory,:native,0)""",
                dict(grant, share=share),
            )
        db.execute("UPDATE development_sessions SET touched=? WHERE id=?", (time.time_ns(), share))
        return share

    async def select(self, source, query):
        create = isinstance(query, rpc.DevelopmentCreate)
        db, key = self.db, query.source
        if create:
            request = handle(key, query.clientRequestId)
            digest = handle(query.project, query.folder or "", query.text)
            found = db.execute(
                "SELECT digest,state,session FROM session_receipts WHERE source=? AND request=?",
                (key, request),
            ).fetchone()
            if found:
                if found["digest"] != digest:
                    raise ValueError("request id already used")
                if (
                    found["session"]
                    and db.execute(
                        "SELECT 1 FROM development_grants WHERE source=? AND id=?",
                        (key, found["session"]),
                    ).fetchone()
                ):
                    with db:
                        db.execute(
                            "UPDATE development_sessions SET touched=? WHERE id=?",
                            (time.time_ns(), found["session"]),
                        )
                    return {"state": "opened", "share": found["session"]}
                return {"state": "unknown"}
        folder = self.folders.get(key, {}).get(query.project) if create else None
        if folder:
            if not source["workspace"]:
                raise PermissionError()
            path = directory(folder, self.home, Path(source["workspace"]))
            if query.folder is not None:
                path /= new_folder(query.folder)
                if path.exists() or path.is_symlink():
                    raise ValueError("folder exists")
        else:
            if create and query.folder is not None:
                raise PermissionError()
            project = (await asyncio.wait_for(self.projects(source), 12))[query.project]
            path = directory(project.path, self.home)
        entry = None if create else project.sessions[query.session]
        grant = dict(
            source,
            directory=str(path),
            native=entry.native if entry else None,
            title=label(entry.title if entry else path.name) or "未命名会话",
            _requests=self.node.requests,
            _db=self.db,
        )

        def check():
            self.source(key, source)
            directory(path, self.home, Path(source["workspace"]) if folder else None)

        attempted = False

        async def select():
            nonlocal attempted
            self.source(key)
            if create:
                with db:
                    if not db.execute(
                        """INSERT OR IGNORE INTO session_receipts
                           (source,request,digest,state,session)
                           VALUES(?,?,?,'unknown',NULL)""",
                        (key, request, digest),
                    ).rowcount:
                        return {"state": "unknown"}
                if query.folder is not None:
                    path.mkdir(mode=0o700)
            check()
            async with PROVIDERS[source["provider"]](grant).connect() as adapter:
                if create:
                    check()
                    attempted = True
                    grant["native"] = await adapter.start(query.text, request, check)
                else:
                    await adapter.verify()
                check()
                with db:
                    share = self.attach(grant)
                    if create:
                        db.execute(
                            """UPDATE session_receipts SET state='opened',session=?
                               WHERE source=? AND request=?""",
                            (share, key, request),
                        )
                        self.indexes.pop(key, None)
                if create and hasattr(adapter, "persist_initial"):
                    await adapter.persist_initial(share)
            return {"state": "opened", "share": share}

        try:
            return await select()
        except PermissionError:
            raise
        except UNAVAILABLE:
            return {"state": "unknown" if attempted else "offline"}
