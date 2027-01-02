"""Bounded, content-addressed attachment storage owned by one Node."""

import hashlib
import os
import shutil
import time
from pathlib import Path

from .events import Attachment
from .local import private_directory

MAX_SIZE = 32 * 1024 * 1024
MAX_CHUNK = 64 * 1024
MAX_STORAGE = 512 * 1024 * 1024
MIN_FREE = 128 * 1024 * 1024


class AttachmentCapacityError(ValueError):
    """Existing deliveries must remain readable when an upload cannot fit."""


class AttachmentStore:
    def __init__(self, db, home: Path):
        self.db = db
        self.root = home / "attachments"
        private_directory(self.root)

    @staticmethod
    def metadata(value):
        return Attachment.model_validate(value)

    def _path(self, ident, temporary=False):
        return self.root / f"{ident}.part" if temporary else self.root / f"{ident}.blob"

    @staticmethod
    def _json(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "mime": row["mime"],
            "size": row["size"],
            "sha256": row["sha256"],
        }

    def stage(self, owner, metadata, offset, data, complete=False):
        # Upload calls arrive independently through the local socket. Commit each
        # chunk so a process restart cannot roll back all prior chunks. Callers
        # that already have a transaction remain safe because this method only
        # handles attachment-owned rows and files.
        with self.db:
            meta = self.metadata(metadata)
            if len(data) > MAX_CHUNK:
                raise ValueError("attachment chunk is too large")
            if type(offset) is not int or offset < 0 or offset > meta.size:
                raise ValueError("invalid attachment offset")
            row = self.db.execute("SELECT * FROM attachments WHERE id=?", (meta.id,)).fetchone()
            path = self._path(meta.id, temporary=True)
            if row:
                if row["owner"] != owner or row["state"] not in {"staged", "ready"}:
                    raise ValueError("attachment id is already in use")
                if self._json(row) != meta.model_dump():
                    raise ValueError("attachment metadata does not match")
                if row["state"] == "ready":
                    # A lost acknowledgement may replay the first chunk. The
                    # owner and full digest match, and the blob is immutable.
                    if data:
                        with self._path(meta.id).open("rb") as handle:
                            handle.seek(offset)
                            if handle.read(len(data)) != data:
                                raise ValueError("attachment chunk does not match")
                    elif offset != meta.size:
                        raise ValueError("attachment is already complete")
                    return {"attachment": meta.model_dump(), "nextOffset": meta.size, "complete": True}
            else:
                self._ensure_capacity(meta.size)
                self.db.execute(
                    """INSERT INTO attachments
                       (id,owner,sender,recipient,name,mime,size,sha256,path,state,event_id,created,accessed)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        meta.id,
                        owner,
                        owner,
                        None,
                        meta.name,
                        meta.mime,
                        meta.size,
                        meta.sha256,
                        str(path),
                        "staged",
                        None,
                        int(time.time()),
                        int(time.time()),
                    ),
                )
            current = path.stat().st_size if path.exists() else 0
            if data and offset + len(data) <= current and not complete:
                with path.open("rb") as handle:
                    handle.seek(offset)
                    if handle.read(len(data)) == data:
                        return {
                            "attachment": meta.model_dump(),
                            "nextOffset": offset + len(data),
                            "complete": False,
                        }
            if offset != current:
                raise ValueError(f"attachment offset mismatch, expected {current}")
            if current + len(data) > meta.size:
                raise ValueError("attachment exceeds declared size")
            with path.open("ab") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            next_offset = current + len(data)
            done = bool(complete)
            if done:
                if next_offset != meta.size:
                    raise ValueError("incomplete attachment")
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                digest = digest.hexdigest()
                if digest != meta.sha256:
                    path.unlink(missing_ok=True)
                    self.db.execute("DELETE FROM attachments WHERE id=?", (meta.id,))
                    raise ValueError("attachment SHA-256 does not match")
                os.replace(path, self._path(meta.id))
                self.db.execute(
                    "UPDATE attachments SET path=?,state='ready',accessed=? WHERE id=?",
                    (str(self._path(meta.id)), int(time.time()), meta.id),
                )
            return {"attachment": meta.model_dump(), "nextOffset": next_offset, "complete": done}

    def expire(self, age=86400):
        """Remove abandoned upload parts and their metadata after one day."""
        cutoff = int(time.time()) - age
        rows = self.db.execute(
            "SELECT id,path FROM attachments WHERE state='staged' AND created<?", (cutoff,)
        ).fetchall()
        for row in rows:
            Path(row["path"]).unlink(missing_ok=True)
            self.db.execute("DELETE FROM attachments WHERE id=?", (row["id"],))
        for path in self.root.glob("*.part"):
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        # A phone may upload a file before the user finishes composing a
        # message or development instruction. Keep ready blobs that are bound
        # to an event, and reclaim abandoned uploads after the same window.
        rows = self.db.execute(
            "SELECT id,path FROM attachments WHERE state='ready' AND event_id IS NULL AND created<?",
            (cutoff,),
        ).fetchall()
        if rows:
            with self.db:
                for row in rows:
                    Path(row["path"]).unlink(missing_ok=True)
                    self.db.execute("DELETE FROM attachments WHERE id=?", (row["id"],))

    def stats(self):
        row = self.db.execute(
            """SELECT COUNT(*) AS count,
                      COALESCE(SUM(CASE WHEN state IN ('ready','staged') THEN size ELSE 0 END),0) AS bytes,
                      COALESCE(SUM(CASE WHEN state='staged' THEN size ELSE 0 END),0) AS stagedBytes,
                      SUM(CASE WHEN state='remote' THEN 1 ELSE 0 END) AS remoteCount,
                      SUM(CASE WHEN state='evicted' THEN 1 ELSE 0 END) AS evictedCount
               FROM attachments"""
        ).fetchone()
        return {
            "count": row["count"],
            "bytes": row["bytes"],
            "stagedBytes": row["stagedBytes"],
            "remoteCount": row["remoteCount"] or 0,
            "evictedCount": row["evictedCount"] or 0,
            "quota": MAX_STORAGE,
        }

    def purge_local(self):
        """Delete locally retained blobs while keeping history metadata visible."""
        rows = self.db.execute(
            """SELECT id,path,size,state FROM attachments a WHERE state IN ('ready','staged')
               AND NOT EXISTS (SELECT 1 FROM events e WHERE e.owner=a.owner
                   AND e.id=a.event_id AND e.state IN ('queued','unknown'))"""
        ).fetchall()
        removed = 0
        bytes_removed = 0
        with self.db:
            now = int(time.time())
            for row in rows:
                Path(row["path"]).unlink(missing_ok=True)
                self.db.execute(
                    "UPDATE attachments SET state='evicted',path='',accessed=? WHERE id=?",
                    (now, row["id"]),
                )
                removed += 1
                bytes_removed += row["size"]
        return {"removed": removed, "bytes": bytes_removed}

    def _ensure_capacity(self, required, exclude=None):
        usage = self.db.execute(
            "SELECT COALESCE(SUM(size),0) FROM attachments WHERE state IN ('ready','staged')"
        ).fetchone()[0]
        if usage + required > MAX_STORAGE:
            rows = self.db.execute(
                """SELECT id,path,size FROM attachments a
                   WHERE state='ready' AND id IS NOT ?
                   AND NOT EXISTS (SELECT 1 FROM events e WHERE e.owner=a.owner
                       AND e.id=a.event_id AND e.state IN ('queued','unknown'))
                   ORDER BY accessed ASC,created ASC""",
                (exclude,),
            ).fetchall()
            if usage + required - sum(row["size"] for row in rows) > MAX_STORAGE:
                raise AttachmentCapacityError("attachment storage full, queued files are protected")
            for row in rows:
                Path(row["path"]).unlink(missing_ok=True)
                self.db.execute(
                    "UPDATE attachments SET state='evicted',path='',accessed=? WHERE id=?",
                    (int(time.time()), row["id"]),
                )
                usage -= row["size"]
                if usage + required <= MAX_STORAGE:
                    break
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            free = None
        if free is not None and free - required < MIN_FREE:
            raise AttachmentCapacityError("not enough disk space for attachment")

    def bind_outgoing(self, owner, recipient, attachments, event_id):
        for value in attachments or []:
            meta = self.metadata(value)
            row = self.db.execute("SELECT * FROM attachments WHERE id=?", (meta.id,)).fetchone()
            if not row or row["owner"] != owner or row["state"] != "ready":
                raise ValueError("attachment is not uploaded by this identity")
            if self._json(row) != meta.model_dump():
                raise ValueError("attachment metadata does not match")
            self.db.execute(
                "UPDATE attachments SET recipient=?,event_id=? WHERE id=?",
                (recipient, event_id, meta.id),
            )

    def register_remote(self, owner, sender, metadata, event_id):
        meta = self.metadata(metadata)
        row = self.db.execute("SELECT * FROM attachments WHERE id=?", (meta.id,)).fetchone()
        if row:
            if self._json(row) != meta.model_dump() or row["recipient"] != owner:
                raise ValueError("conflicting attachment id")
            return
        self.db.execute(
            """INSERT INTO attachments
               (id,owner,sender,recipient,name,mime,size,sha256,path,state,event_id,created)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                meta.id,
                owner,
                sender,
                owner,
                meta.name,
                meta.mime,
                meta.size,
                meta.sha256,
                "",
                "remote",
                event_id,
                int(time.time()),
            ),
        )

    def row(self, owner, ident):
        row = self.db.execute(
            "SELECT * FROM attachments WHERE owner=? AND id=?", (owner, ident)
        ).fetchone()
        # A message between two identities on the same Node has one physical
        # blob and one database row. The upload row keeps the sender as owner,
        # while recipient authorization is recorded in ``recipient``. Allow
        # the recipient to resolve that local row without creating a duplicate
        # content-addressed blob or weakening remote-peer checks.
        if row is None:
            row = self.db.execute(
                """SELECT * FROM attachments
                   WHERE id=? AND recipient=? AND state='ready'""",
                (ident, owner),
            ).fetchone()
        if not row:
            raise ValueError("unknown attachment")
        return row

    def read_local(self, owner, ident, offset=0, limit=49152):
        row = self.row(owner, ident)
        if row["state"] != "ready":
            raise ValueError("attachment is not available on this node")
        return self._read(row, offset, limit)

    def read_for_peer(self, peer, ident, offset=0, limit=49152):
        row = self.db.execute(
            "SELECT * FROM attachments WHERE id=? AND state='ready' AND recipient GLOB ?",
            (ident, peer + "/*"),
        ).fetchone()
        if not row:
            raise ValueError("attachment is not authorized for this node")
        return self._read(row, offset, limit)

    def _read(self, row, offset, limit):
        if type(offset) is not int or offset < 0 or offset > row["size"]:
            raise ValueError("invalid attachment offset")
        if type(limit) is not int or not 1 <= limit <= MAX_CHUNK:
            raise ValueError("invalid attachment limit")
        if not row["path"] or not Path(row["path"]).is_file():
            raise ValueError("attachment file is unavailable")
        if offset == row["size"]:
            data = b""
        else:
            with open(row["path"], "rb") as handle:
                handle.seek(offset)
                data = handle.read(limit)
        with self.db:
            self.db.execute(
                "UPDATE attachments SET accessed=? WHERE id=?", (int(time.time()), row["id"])
            )
        return {
            "attachment": self._json(row),
            "offset": offset,
            "nextOffset": offset + len(data),
            "complete": offset + len(data) >= row["size"],
            "data": data,
        }
