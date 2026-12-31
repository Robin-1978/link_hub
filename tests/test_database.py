from link_node.database import open_database


def test_legacy_session_receipt_moves_out_of_project_receipts(tmp_path):
    path = tmp_path / "node.sqlite"
    db = open_database(path)
    db.execute(
        "INSERT INTO development_sources(id,device,agent,provider,executable,workspace) "
        "VALUES('source-1','device-1','agent','codex','codex',NULL)"
    )
    db.execute(
        "INSERT INTO development_sessions(id,source,title,directory,native,touched) "
        "VALUES('session-1','source-1','title','/tmp/work','native-1',0)"
    )
    db.execute(
        "INSERT INTO project_receipts(share,request,digest,state) "
        "VALUES('source-1','request-1','digest-1','session-1')"
    )
    db.commit()
    db.close()

    db = open_database(path)
    assert not db.execute("SELECT 1 FROM project_receipts").fetchone()
    row = db.execute(
        "SELECT source,request,digest,state,session FROM session_receipts"
    ).fetchone()
    assert tuple(row) == ("source-1", "request-1", "digest-1", "opened", "session-1")
    db.close()


def test_session_receipt_is_removed_with_session(tmp_path):
    db = open_database(tmp_path / "node.sqlite")
    db.execute(
        "INSERT INTO session_receipts(source,request,digest,state,session) "
        "VALUES('source-1','request-1','digest-1','opened','session-1')"
    )
    db.execute(
        "INSERT INTO development_sources(id,device,agent,provider,executable,workspace) "
        "VALUES('source-1','device-1','agent','codex','codex',NULL)"
    )
    db.execute(
        "INSERT INTO development_sessions(id,source,title,directory,native,touched) "
        "VALUES('session-1','source-1','title','/tmp/work','native-1',0)"
    )
    db.commit()
    db.execute("DELETE FROM development_sessions WHERE id='session-1'")
    assert not db.execute("SELECT 1 FROM session_receipts").fetchone()
    db.close()


def test_existing_acp_history_survives_the_display_choices_upgrade(tmp_path):
    import sqlite3

    path = tmp_path / "node.sqlite"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE development_sessions(
            id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
            directory TEXT NOT NULL, native TEXT NOT NULL, touched INTEGER NOT NULL,
            messages TEXT NOT NULL DEFAULT '[]', UNIQUE(source,native));
        INSERT INTO development_sessions VALUES(
            's','p','test','/project','original',1,'[{"role":"user","text":"first"}]');
    """)
    db.close()
    db = open_database(path)
    row = db.execute("SELECT native,messages,models FROM development_sessions").fetchone()
    assert tuple(row) == ("original", '[{"role":"user","text":"first"}]', "{}")
    db.close()
