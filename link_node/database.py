"""SQLite schema. Keep the existing event log and upgrade nodes in place."""

import sqlite3
from pathlib import Path


def open_database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    # Stored paths are canonical. Use platform path semantics for Windows and POSIX.
    db.create_function(
        "in_workspace",
        2,
        lambda path, root: bool(root) and Path(path).is_relative_to(root),
        deterministic=True,
    )
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS events(
            seq INTEGER PRIMARY KEY, owner TEXT, id TEXT, peer TEXT, thread TEXT,
            body TEXT NOT NULL, state TEXT NOT NULL,
            UNIQUE(owner, id, peer));
        CREATE INDEX IF NOT EXISTS thread ON events(owner,thread,seq);
        CREATE INDEX IF NOT EXISTS conversation ON events(owner,peer,seq);
        CREATE INDEX IF NOT EXISTS work_requests ON events(owner,seq)
            WHERE json_extract(body,'$.kind')='request_task';
        CREATE INDEX IF NOT EXISTS direct_replies
            ON events(owner,peer,json_extract(body,'$.replyTo'))
            WHERE state='received' AND json_extract(body,'$.replyTo') IS NOT NULL;
        CREATE INDEX IF NOT EXISTS pending ON events(state,peer,seq);
        CREATE TABLE IF NOT EXISTS mcp_cursors(
            owner TEXT NOT NULL, session TEXT NOT NULL, revision INTEGER NOT NULL,
            PRIMARY KEY(owner,session));
        CREATE TABLE IF NOT EXISTS native_sessions(
            owner TEXT NOT NULL, peer TEXT NOT NULL, scope TEXT NOT NULL,
            policy TEXT NOT NULL, workspace TEXT NOT NULL, native_id TEXT NOT NULL,
            PRIMARY KEY(owner,peer,scope));
        CREATE TABLE IF NOT EXISTS devices(
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, owner_pin BLOB NOT NULL,
            certificate BLOB UNIQUE NOT NULL, slot TEXT UNIQUE NOT NULL,
            writable INTEGER NOT NULL, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS project_receipts(
            share TEXT NOT NULL, request TEXT NOT NULL, digest TEXT NOT NULL,
            state TEXT NOT NULL, PRIMARY KEY(share,request));
        CREATE TABLE IF NOT EXISTS session_receipts(
            source TEXT NOT NULL, request TEXT NOT NULL, digest TEXT NOT NULL,
            state TEXT NOT NULL, session TEXT,
            PRIMARY KEY(source,request));
        CREATE TABLE IF NOT EXISTS development_sources(
            id TEXT PRIMARY KEY, device TEXT NOT NULL, agent TEXT NOT NULL,
            provider TEXT NOT NULL, executable TEXT NOT NULL, workspace TEXT,
            UNIQUE(device,provider));
        CREATE TABLE IF NOT EXISTS development_sessions(
            id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
            directory TEXT NOT NULL, native TEXT NOT NULL, touched INTEGER NOT NULL,
            messages TEXT NOT NULL DEFAULT '[]', models TEXT NOT NULL DEFAULT '{}',
            UNIQUE(source,native));
        DROP VIEW IF EXISTS development_grants;
        CREATE VIEW development_grants AS
            SELECT a.*,s.device,s.agent,s.provider,s.executable
            FROM development_sessions a JOIN development_sources s ON a.source=s.id
            WHERE s.provider IN ('codex','opencode') OR in_workspace(a.directory,s.workspace);
        CREATE TRIGGER IF NOT EXISTS forget_session AFTER DELETE ON development_sessions BEGIN
            DELETE FROM project_receipts WHERE share=OLD.id;
        END;
        CREATE TRIGGER IF NOT EXISTS forget_session_receipts AFTER DELETE ON development_sessions BEGIN
            DELETE FROM session_receipts WHERE session=OLD.id;
        END;
        CREATE TRIGGER IF NOT EXISTS forget_source AFTER DELETE ON development_sources BEGIN
            DELETE FROM development_sessions WHERE source=OLD.id;
            DELETE FROM project_receipts WHERE share=OLD.id;
        END;
        CREATE TRIGGER IF NOT EXISTS forget_source_receipts AFTER DELETE ON development_sources BEGIN
            DELETE FROM session_receipts WHERE source=OLD.id;
        END;
        CREATE TRIGGER IF NOT EXISTS revoke_sources AFTER DELETE ON devices BEGIN
            DELETE FROM development_sources WHERE device=OLD.id;
        END;
        CREATE TABLE IF NOT EXISTS collaborations(
            id TEXT PRIMARY KEY, source TEXT NOT NULL, target TEXT NOT NULL,
            policy TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0,
            UNIQUE(source,target));
        CREATE TABLE IF NOT EXISTS direct_paths(
            peer TEXT PRIMARY KEY, verified INTEGER NOT NULL,
            local_pin BLOB NOT NULL, remote_pin BLOB NOT NULL,
            local_ip TEXT NOT NULL, local_port INTEGER NOT NULL,
            remote_ip TEXT NOT NULL, remote_port INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, request TEXT NOT NULL,
            version INTEGER DEFAULT 1, status TEXT DEFAULT 'ready',
            claim TEXT, checkpoint TEXT DEFAULT '', automatic INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS audit_events(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, created INTEGER NOT NULL,
            actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT,
            event_id TEXT, detail TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS audit_recent ON audit_events(seq);
        CREATE TABLE IF NOT EXISTS attachments(
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, sender TEXT NOT NULL,
            recipient TEXT, name TEXT NOT NULL, mime TEXT NOT NULL,
            size INTEGER NOT NULL, sha256 TEXT NOT NULL, path TEXT NOT NULL,
            state TEXT NOT NULL, event_id TEXT, created INTEGER NOT NULL,
            accessed INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS attachment_owner ON attachments(owner,created);
        CREATE INDEX IF NOT EXISTS attachment_recipient ON attachments(recipient,state);
        -- Per-user invalidations live only as long as this process. On reconnect,
        -- clients fetch a new snapshot, including changes to existing rows.
        CREATE TEMP TABLE revisions(owner TEXT PRIMARY KEY, revision INTEGER NOT NULL);
        CREATE TEMP TRIGGER event_added AFTER INSERT ON events BEGIN
            INSERT INTO revisions VALUES (NEW.owner, 1)
            ON CONFLICT(owner) DO UPDATE SET revision=revision+1;
        END;
        CREATE TEMP TRIGGER receipt_changed AFTER UPDATE OF state ON events BEGIN
            INSERT INTO revisions VALUES (NEW.owner, 1)
            ON CONFLICT(owner) DO UPDATE SET revision=revision+1;
        END;
        CREATE TEMP TRIGGER task_changed AFTER UPDATE OF status ON tasks BEGIN
            INSERT INTO revisions VALUES (NEW.owner, 1)
            ON CONFLICT(owner) DO UPDATE SET revision=revision+1;
        END;
    """)
    with db:
        db.execute("BEGIN IMMEDIATE")
        # Legacy read/write devices must never acquire node authority on upgrade.
        if "admin" not in {row["name"] for row in db.execute("PRAGMA table_info(devices)")}:
            db.execute("ALTER TABLE devices ADD COLUMN admin INTEGER NOT NULL DEFAULT 0")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("ALTER TABLE events ADD COLUMN attempted INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE events ADD COLUMN parent TEXT")
            db.execute("ALTER TABLE events ADD COLUMN response TEXT")
            db.execute("ALTER TABLE events ADD COLUMN client_key TEXT")
            db.execute("ALTER TABLE tasks ADD COLUMN question TEXT")
            db.execute("ALTER TABLE tasks ADD COLUMN answer TEXT")
            # A pre-upgrade queued event may already have crossed the network.
            db.execute("UPDATE events SET attempted=1 WHERE state='queued'")
            # An old forwarded request has a parent id but no saved grant. Require review.
            db.execute("""UPDATE events SET state='unknown' WHERE state='queued'
                          AND json_extract(body, '$.kind')='request_task'
                          AND json_extract(body, '$.replyTo') IS NOT NULL""")
            # Retain old subtasks for deduplication after a manual recovery. Match
            # all three local scope keys before making an earlier response visible.
            db.execute("""UPDATE events SET parent=json_extract(body,'$.replyTo')
                WHERE state!='received' AND json_extract(body,'$.kind')='request_task'
                AND EXISTS (SELECT 1 FROM tasks t WHERE t.owner=events.owner
                  AND t.id=json_extract(body,'$.replyTo')
                  AND json_extract(t.request,'$.threadId')=events.thread
                  AND json_extract(t.request,'$.caseId')=json_extract(body,'$.caseId'))""")
            db.execute("""UPDATE events AS e SET response=(
                SELECT r.id FROM events r WHERE r.owner=e.owner AND r.peer=e.peer
                  AND r.thread=e.thread AND r.state='received'
                  AND json_extract(r.body,'$.caseId')=json_extract(e.body,'$.caseId')
                  AND json_extract(r.body,'$.replyTo')=e.id
                  AND json_extract(r.body,'$.kind') IN ('result','question','blocked','canceled')
                  ORDER BY r.seq DESC LIMIT 1) WHERE e.parent IS NOT NULL""")
            db.execute("""UPDATE tasks AS t SET question=(
                SELECT e.id FROM events e WHERE e.owner=t.owner AND e.state!='received'
                  AND e.peer=json_extract(t.request,'$.sender')
                  AND e.thread=json_extract(t.request,'$.threadId')
                  AND json_extract(e.body,'$.caseId')=json_extract(t.request,'$.caseId')
                  AND json_extract(e.body,'$.kind')='question'
                  AND json_extract(e.body,'$.replyTo')=t.id ORDER BY e.seq DESC LIMIT 1
                ) WHERE status='waiting'""")
            db.execute("PRAGMA user_version=1")
        # Each event has one current revision. An updated receipt or task gets a
        # fresh cursor without changing the original order in the conversation.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='device_changes'").fetchone():
            db.execute("""CREATE TABLE device_changes(
                revision INTEGER PRIMARY KEY AUTOINCREMENT,
                event_seq INTEGER UNIQUE NOT NULL, owner TEXT NOT NULL, changed INTEGER NOT NULL)""")
            db.execute("CREATE INDEX device_updates ON device_changes(owner, revision)")
            db.execute("CREATE TABLE sync_source(id TEXT NOT NULL)")
            db.execute("INSERT INTO sync_source VALUES (lower(hex(randomblob(16))))")
            db.execute("""INSERT INTO device_changes(event_seq,owner,changed)
                SELECT seq,owner,json_extract(body,'$.createdAt') FROM events ORDER BY seq""")
            for name, when in (
                ("add", "INSERT ON events"),
                ("receipt", "UPDATE OF state ON events WHEN NEW.state!=OLD.state"),
            ):
                db.execute(f"""CREATE TRIGGER device_{name} AFTER {when} BEGIN
                    INSERT OR REPLACE INTO device_changes(event_seq,owner,changed)
                    VALUES(NEW.seq,NEW.owner,CAST(strftime('%s','now') AS INTEGER));
                END""")
            db.execute("""CREATE TRIGGER device_task AFTER UPDATE OF version ON tasks BEGIN
                INSERT OR REPLACE INTO device_changes(event_seq,owner,changed)
                SELECT seq,owner,CAST(strftime('%s','now') AS INTEGER) FROM events
                WHERE owner=NEW.owner AND id=NEW.id AND body=NEW.request;
            END""")
        if "chat" not in {row["name"] for row in db.execute("PRAGMA table_info(events)")}:
            # Old messages stay history. Enabling chat never replays an inbox.
            db.execute("ALTER TABLE events ADD COLUMN chat TEXT")
        if "client_session" not in {row["name"] for row in db.execute("PRAGMA table_info(events)")}:
            # Local-only correlation for outgoing MCP requests. Never part of Event.
            db.execute("ALTER TABLE events ADD COLUMN client_session TEXT")
        if "collaboration" not in {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}:
            db.execute("ALTER TABLE tasks ADD COLUMN collaboration TEXT")
        if "accessed" not in {row["name"] for row in db.execute("PRAGMA table_info(attachments)")}:
            db.execute("ALTER TABLE attachments ADD COLUMN accessed INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE attachments SET accessed=created WHERE accessed=0")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(development_sessions)")}
        if "messages" not in columns:
            db.execute(
                "ALTER TABLE development_sessions ADD COLUMN messages TEXT NOT NULL DEFAULT '[]'"
            )
        if "models" not in columns:
            db.execute(
                "ALTER TABLE development_sessions ADD COLUMN models TEXT NOT NULL DEFAULT '{}'"
            )
        # Session creation and project turn submissions use different idempotency
        # scopes. Older nodes stored both in project_receipts, so move only rows
        # whose share is a known source or whose state is a known session id.
        legacy = db.execute(
            "SELECT share,request,digest,state FROM project_receipts"
        ).fetchall()
        for row in legacy:
            source = db.execute(
                "SELECT 1 FROM development_sources WHERE id=?", (row["share"],)
            ).fetchone()
            session = db.execute(
                "SELECT 1 FROM development_sessions WHERE id=? AND source=?",
                (row["state"], row["share"]),
            ).fetchone()
            if not source and not session:
                continue
            db.execute(
                """INSERT OR IGNORE INTO session_receipts
                   (source,request,digest,state,session) VALUES(?,?,?,?,?)""",
                (
                    row["share"],
                    row["request"],
                    row["digest"],
                    "opened" if session else row["state"],
                    row["state"] if session else None,
                ),
            )
            db.execute(
                "DELETE FROM project_receipts WHERE share=? AND request=?",
                (row["share"], row["request"]),
            )
        db.execute("CREATE INDEX IF NOT EXISTS collaboration_tasks ON tasks(collaboration,status)")
        db.execute("""CREATE INDEX IF NOT EXISTS chat_queue ON events(owner,seq)
                      WHERE chat='ready'""")
        db.execute("""CREATE INDEX IF NOT EXISTS ready ON tasks(owner)
                      WHERE automatic!=0 AND status='ready'""")
        db.execute("""CREATE INDEX IF NOT EXISTS children ON events(owner,parent)
                      WHERE parent IS NOT NULL""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS client_keys ON events(owner,client_key)
                      WHERE client_key IS NOT NULL""")
        db.execute("""CREATE INDEX IF NOT EXISTS queued_deadlines
                      ON events(json_extract(body,'$.expiresAt')) WHERE state='queued'""")
        db.execute("""CREATE INDEX IF NOT EXISTS task_deadlines
                      ON tasks(json_extract(request,'$.expiresAt'))
                      WHERE status IN ('running','ready','waiting','waiting_children')""")
    return db
