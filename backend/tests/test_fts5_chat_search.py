"""FTS5 index over chat messages (IDEAS.md #23).

GET /api/chats/search over the persistent `messages_fts` index:
finds messages older than the 2000-message scan cap of idea #22,
case-insensitive for Cyrillic at the index level (unicode61), with a
casefold-scan fallback when FTS5 is unavailable or disabled
(LAWYERAI_DISABLE_FTS5=1). Response shape is identical to #22.
"""
import os
import uuid

import pytest
from conftest import make_chat

from app.chat_fts import (build_fts5_query, ensure_messages_fts,
                          fts5_available, fts5_terms, make_snippet)


# --- Query builder: sanitizing ----------------------------------------

def test_build_fts5_query_single_term():
    assert build_fts5_query("алименты") == '"алименты"*'


def test_build_fts5_query_multi_word_or():
    assert (build_fts5_query("алименты ст 81")
            == '"алименты"* OR "ст"* OR "81"*')


def test_build_fts5_query_special_chars_never_reach_match():
    # Quotes, *, parens, colon, caret and barewords OR/AND/NOT/NEAR
    # are FTS5 syntax: tokenization must strip them, never pass them
    # through, and the result must still be a valid MATCH expression.
    q = build_fts5_query('алименты" OR 1=1 (ст.81)* NEAR:2')
    assert q is not None
    assert '" OR "' not in q  # bareword OR never appears unquoted
    assert q.count('"') % 2 == 0
    assert fts5_terms('алименты" OR 1=1 (ст.81)* NEAR:2') == [
        "алименты", "OR", "1", "1", "ст", "81", "NEAR", "2"]
    # The built expression executes without a syntax error.
    import sqlite3
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(x, "
                    "tokenize='unicode61')")
        con.execute("INSERT INTO t VALUES ('алименты ст 81')")
        assert list(con.execute(
            "SELECT rowid FROM t WHERE t MATCH ?", (q,)))
    finally:
        con.close()


def test_build_fts5_query_no_word_tokens():
    assert build_fts5_query("") is None
    assert build_fts5_query("!!") is None
    assert build_fts5_query("   ") is None


def test_make_snippet_edges():
    text = "x" * 100
    # Middle: 40 before, 3 matched, 80 after (clamped by the end).
    assert make_snippet(text, 50, 3) == "…" + "x" * 90
    assert make_snippet("короткий текст", 0, 3) == "короткий текст"
    assert make_snippet(text, 0, 1).endswith("…")
    assert make_snippet(text, 99, 1).startswith("…")


# --- ensure / backfill / triggers (throwaway engine) -------------------

@pytest.fixture()
def tmp_engine(tmp_path):
    """ throwaway SQLite engine with the real schema, no app state. """
    from sqlalchemy import create_engine

    from app.db import Base

    path = tmp_path / "fts_test.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


def _fts_rowids(engine):
    from sqlalchemy import text

    with engine.connect() as conn:
        return {r[0] for r in conn.execute(
            text("SELECT rowid FROM messages_fts"))}


def _seed_tmp_messages(engine, chat_id, contents):
    from sqlalchemy.orm import sessionmaker

    from app.models import Message

    s = sessionmaker(bind=engine)()
    try:
        for c in contents:
            s.add(Message(chat_id=chat_id, role="user", content=c))
        s.commit()
    finally:
        s.close()


def _mk_chat_tmp(engine, user_id=1):
    from sqlalchemy.orm import sessionmaker

    from app.models import Chat

    s = sessionmaker(bind=engine)()
    try:
        c = Chat(user_id=user_id, mode="lawyer", title="t")
        s.add(c)
        s.commit()
        return c.id
    finally:
        s.close()


def test_ensure_backfills_preexisting_messages(tmp_engine):
    if not fts5_available():
        pytest.skip("no FTS5 in this sqlite build")
    chat_id = _mk_chat_tmp(tmp_engine)
    _seed_tmp_messages(tmp_engine, chat_id,
                       ["Алименты на ребёнка", "Договор аренды"])
    assert ensure_messages_fts(tmp_engine) is True
    assert len(_fts_rowids(tmp_engine)) == 2


def test_ensure_idempotent(tmp_engine):
    if not fts5_available():
        pytest.skip("no FTS5 in this sqlite build")
    chat_id = _mk_chat_tmp(tmp_engine)
    _seed_tmp_messages(tmp_engine, chat_id, ["Алименты на ребёнка"])
    assert ensure_messages_fts(tmp_engine) is True
    assert ensure_messages_fts(tmp_engine) is True
    assert len(_fts_rowids(tmp_engine)) == 1


def test_triggers_keep_index_in_sync(tmp_engine):
    if not fts5_available():
        pytest.skip("no FTS5 in this sqlite build")
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from app.models import Message

    chat_id = _mk_chat_tmp(tmp_engine)
    assert ensure_messages_fts(tmp_engine) is True
    s = sessionmaker(bind=tmp_engine)()
    try:
        m = Message(chat_id=chat_id, role="user",
                    content="Алименты на ребёнка")
        s.add(m)
        s.commit()
        mid = m.id
        assert mid in _fts_rowids(tmp_engine)
        # UPDATE re-indexes: old term gone, new term present.
        m.content = "Расторжение брака"
        s.commit()
        with tmp_engine.connect() as conn:
            assert list(conn.execute(text(
                "SELECT rowid FROM messages_fts "
                "WHERE messages_fts MATCH '\"алимент\"*'"))) == []
            assert [r[0] for r in conn.execute(text(
                "SELECT rowid FROM messages_fts "
                "WHERE messages_fts MATCH '\"расторжени\"*'"))] == [mid]
        # DELETE removes the row from the index.
        s.delete(m)
        s.commit()
        assert mid not in _fts_rowids(tmp_engine)
    finally:
        s.close()


def test_ensure_noop_without_fts5(tmp_engine, monkeypatch):
    monkeypatch.setenv("LAWYERAI_DISABLE_FTS5", "1")
    assert ensure_messages_fts(tmp_engine) is False


# --- Endpoint: FTS5 path ----------------------------------------------

def _seed_messages(email, chat_id, rows):
    """Insert Message rows straight into the DB (no LLM calls)."""
    from app.db import SessionLocal
    from app.models import Message, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        for role, content in rows:
            db.add(Message(chat_id=chat_id, role=role, content=content))
        db.commit()
    finally:
        db.close()


def _other_user_headers(client):
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Other User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_search_fts_finds_message_content(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("user", "Могут ли меня уволить во время отпуска?"),
        ("assistant", "Увольнение во время отпуска по инициативе "
                      "работодателя запрещено, ст. 81 ТК РФ."),
    ])
    r = client.get("/api/chats/search", params={"q": "уволить"},
                   headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["id"] == chat_id
    assert rows[0]["match_count"] >= 1
    assert any("уволить" in m["snippet"].casefold()
               for m in rows[0]["matches"])


def test_search_fts_case_insensitive_cyrillic(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Алименты на ребёнка — четверть дохода, ст. 81 СК РФ."),
    ])
    for q in ("АЛИМЕНТЫ", "алименты", "Алименты"):
        r = client.get("/api/chats/search", params={"q": q},
                       headers=headers)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) == 1 and rows[0]["id"] == chat_id


def test_search_fts_short_query_422(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/chats/search", params={"q": "а"}, headers=headers)
    assert r.status_code == 422


def test_search_fts_no_auth_401(client):
    r = client.get("/api/chats/search", params={"q": "алименты"})
    assert r.status_code == 401


def test_search_fts_other_user_chat_not_returned(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Алименты на ребёнка — четверть дохода."),
    ])
    r = client.get("/api/chats/search", params={"q": "алименты"},
                   headers=_other_user_headers(client))
    assert r.status_code == 200
    assert all(row["id"] != chat_id for row in r.json())


def test_search_fts_mode_filter(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Алименты на ребёнка — четверть дохода."),
    ])
    r = client.get("/api/chats/search",
                   params={"q": "алименты", "mode": "general"},
                   headers=headers)
    assert r.status_code == 200
    assert all(row["id"] != chat_id for row in r.json())
    r = client.get("/api/chats/search",
                   params={"q": "алименты", "mode": "lawyer"},
                   headers=headers)
    assert r.status_code == 200
    assert any(row["id"] == chat_id for row in r.json())


def test_search_fts_parity_with_scan(client, user_headers, monkeypatch):
    """Same word query via FTS and via the scan: same chat sets."""
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Алименты на ребёнка — четверть дохода, ст. 81 СК РФ."),
        ("user", "Договор аренды квартиры на год."),
    ])
    for q in ("алименты", "АЛИМЕНТЫ", "договор", "ДОГОВОР"):
        r = client.get("/api/chats/search", params={"q": q},
                       headers=headers)
        assert r.status_code == 200, r.text
        fts_ids = {row["id"] for row in r.json()}
        assert chat_id in fts_ids
        monkeypatch.setenv("LAWYERAI_DISABLE_FTS5", "1")
        try:
            r = client.get("/api/chats/search", params={"q": q},
                           headers=headers)
        finally:
            monkeypatch.delenv("LAWYERAI_DISABLE_FTS5")
        assert r.status_code == 200, r.text
        scan_ids = {row["id"] for row in r.json()}
        assert scan_ids == fts_ids


def test_search_fts_fallback_env_same_results(client, user_headers,
                                              monkeypatch):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Меня хотят уволить во время отпуска."),
    ])
    monkeypatch.setenv("LAWYERAI_DISABLE_FTS5", "1")
    r = client.get("/api/chats/search", params={"q": "уволить"},
                   headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["id"] == chat_id


def test_search_fts_finds_old_message_beyond_scan_cap(client, user_headers):
    """A message older than the 2000-message scan cap: FTS finds it,
    the scan does not."""
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    # Oldest message first, then 2001 fillers push it past the cap.
    _seed_messages(email, chat_id, [
        ("assistant", "Зебра полосатая пасётся в саванне."),
    ])
    from app.db import SessionLocal
    from app.models import Message, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        db.add_all([Message(chat_id=chat_id, role="user",
                            content=f"заполнитель номер {i}")
                    for i in range(2001)])
        db.commit()
    finally:
        db.close()
    r = client.get("/api/chats/search", params={"q": "зебра"},
                   headers=headers)
    assert r.status_code == 200, r.text
    assert any(row["id"] == chat_id for row in r.json())


def test_search_scan_misses_old_message_beyond_cap(client, user_headers,
                                                   monkeypatch):
    """Same setup with FTS disabled: the scan misses the old message."""
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Зебра полосатая пасётся в саванне."),
    ])
    from app.db import SessionLocal
    from app.models import Message, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        db.add_all([Message(chat_id=chat_id, role="user",
                            content=f"заполнитель номер {i}")
                    for i in range(2001)])
        db.commit()
    finally:
        db.close()
    monkeypatch.setenv("LAWYERAI_DISABLE_FTS5", "1")
    r = client.get("/api/chats/search", params={"q": "зебра"},
                   headers=headers)
    assert r.status_code == 200, r.text
    assert all(row["id"] != chat_id for row in r.json())
