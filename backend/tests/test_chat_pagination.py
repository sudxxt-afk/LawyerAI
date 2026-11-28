"""Chat history pagination + SSE resume (IDEAS.md #10).

Decisions under test (see API.md):
- GET /chats/{id}/messages returns {messages, has_more,
  next_before_id}; limit is CLAMPED to [1, 100], never 422.
- before_id of a message that does not exist in this chat is 404.
- GET /chats/{id}/messages/{mid}/stream re-streams a saved assistant
  message from `offset` CHARACTERS; offset >= len(content) yields only
  the done event; a non-assistant message or a foreign chat is 404.
- Every SSE event carries a sequential `id:` (0-based, per stream).
"""
import json
import time

import pytest
from conftest import make_chat


def _seed_messages(email, chat_id, n):
    """Insert n messages straight into the DB (fast: no LLM calls)."""
    from app.db import SessionLocal
    from app.models import Message, User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        for i in range(n):
            db.add(Message(chat_id=chat_id,
                           role="user" if i % 2 == 0 else "assistant",
                           content=f"seed message {i}"))
        db.commit()
        rows = (db.query(Message).filter_by(chat_id=chat_id)
                .order_by(Message.id).all())
        return [m.id for m in rows]
    finally:
        db.close()


@pytest.fixture()
def seeded_chat(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "general")
    ids = _seed_messages(email, chat_id, 200)
    return headers, chat_id, ids


def _other_user_headers(client):
    """Register a second, unrelated user (a fixture value cannot be
    called twice — it is the same tuple both times)."""
    import uuid

    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Other User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _parse_sse(text):
    """Parse SSE text into [(event_id, payload)] in stream order."""
    events = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        eid, data = None, None
        for line in block.split("\n"):
            if line.startswith("id:"):
                eid = int(line[3:].strip())
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        assert data is not None, f"event block without data: {block!r}"
        events.append((eid, data))
    return events


# --- pagination -------------------------------------------------------


def test_first_page_returns_20_latest(client, seeded_chat):
    headers, chat_id, ids = seeded_chat
    r = client.get(f"/api/chats/{chat_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"messages", "has_more", "next_before_id"}
    assert len(body["messages"]) == 20
    got = [m["id"] for m in body["messages"]]
    assert got == ids[-20:]  # the 20 latest, chronological order
    assert body["has_more"] is True
    assert body["next_before_id"] == ids[-20]


def test_full_cursor_walk_no_dups_no_gaps(client, seeded_chat):
    headers, chat_id, ids = seeded_chat
    seen = []
    before_id = None
    pages = 0
    while True:
        url = f"/api/chats/{chat_id}/messages?limit=20"
        if before_id is not None:
            url += f"&before_id={before_id}"
        r = client.get(url, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        pages += 1
        assert len(body["messages"]) <= 20
        seen.extend(m["id"] for m in body["messages"])
        if not body["has_more"]:
            assert body["next_before_id"] is None
            break
        assert body["next_before_id"] is not None
        before_id = body["next_before_id"]
        assert pages < 50  # guard against an endless cursor loop
    assert pages == 10
    # Walk order is newest page first; the SET of ids must be exactly
    # the 200 seeded messages, each exactly once.
    assert len(seen) == 200
    assert len(set(seen)) == 200
    assert sorted(seen) == ids
    # Pages are consecutive blocks: each page's ids follow the previous
    # page's next_before_id downwards without gaps.
    assert seen[:20] == ids[-20:]
    assert seen[-20:] == ids[:20]


def test_limit_clamped_not_rejected(client, seeded_chat):
    headers, chat_id, ids = seeded_chat
    r = client.get(f"/api/chats/{chat_id}/messages?limit=0", headers=headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["messages"]) == 1  # clamped to 1
    r = client.get(f"/api/chats/{chat_id}/messages?limit=-5", headers=headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["messages"]) == 1
    r = client.get(f"/api/chats/{chat_id}/messages?limit=500", headers=headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["messages"]) == 100  # clamped to 100
    assert r.json()["has_more"] is True
    r = client.get(f"/api/chats/{chat_id}/messages?limit=5", headers=headers)
    assert len(r.json()["messages"]) == 5
    assert r.json()["messages"][0]["id"] == ids[-5]


def test_before_id_unknown_is_404(client, seeded_chat):
    headers, chat_id, _ids = seeded_chat
    r = client.get(f"/api/chats/{chat_id}/messages?before_id=999999",
                   headers=headers)
    assert r.status_code == 404, r.text


def test_list_messages_foreign_chat_404(client, seeded_chat):
    _headers, chat_id, _ids = seeded_chat
    r = client.get(f"/api/chats/{chat_id}/messages",
                   headers=_other_user_headers(client))
    assert r.status_code == 404, r.text


def test_first_page_fast_enough(client, seeded_chat):
    """IDEAS.md #10 criterion: 200-message chat, first page < 200 ms."""
    headers, chat_id, _ids = seeded_chat
    start = time.monotonic()
    r = client.get(f"/api/chats/{chat_id}/messages", headers=headers)
    elapsed = time.monotonic() - start
    assert r.status_code == 200, r.text
    assert elapsed < 0.2, f"first page took {elapsed:.3f}s"


# --- SSE resume -------------------------------------------------------


def _send_assistant_message(client, headers, chat_id):
    """One real (mock-mode) exchange; returns the assistant message."""
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "Что делать при задержке зарплаты?",
                          "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    msg = r.json()
    assert msg["role"] == "assistant"
    assert msg["content"]
    return msg


def test_resume_full_replay(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    msg = _send_assistant_message(client, headers, chat_id)
    r = client.get(
        f"/api/chats/{chat_id}/messages/{msg['id']}/stream", headers=headers)
    assert r.status_code == 200, r.text
    assert "text/event-stream" in r.headers["content-type"]
    events = _parse_sse(r.text)
    assert [eid for eid, _ in events] == list(range(len(events)))
    deltas = [p["delta"] for _, p in events if "delta" in p]
    dones = [p for _, p in events if p.get("done")]
    assert len(dones) == 1
    assert dones[0]["message"]["content"] == msg["content"]
    assert dones[0]["message"]["id"] == msg["id"]
    # Word-chunk replay reassembles the saved text (modulo the
    # trailing space the live stream appends after the last word).
    assert "".join(deltas).strip() == msg["content"].strip()
    assert "".join(deltas) == msg["content"] or \
        "".join(deltas) == msg["content"] + " "


def test_resume_from_middle_continues(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    msg = _send_assistant_message(client, headers, chat_id)
    content = msg["content"]
    offset = len(content) // 2
    r = client.get(
        f"/api/chats/{chat_id}/messages/{msg['id']}/stream"
        f"?offset={offset}",
        headers=headers)
    assert r.status_code == 200, r.text
    events = _parse_sse(r.text)
    assert [eid for eid, _ in events] == list(range(len(events)))
    deltas = [p["delta"] for _, p in events if "delta" in p]
    dones = [p for _, p in events if p.get("done")]
    assert len(dones) == 1
    assert dones[0]["message"]["content"] == content
    assert "".join(deltas).strip() == content[offset:].strip()
    assert "".join(deltas) == content[offset:] or \
        "".join(deltas) == content[offset:] + " "


def test_resume_offset_past_end_only_done(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    msg = _send_assistant_message(client, headers, chat_id)
    r = client.get(
        f"/api/chats/{chat_id}/messages/{msg['id']}/stream"
        f"?offset={len(msg['content']) + 100}",
        headers=headers)
    assert r.status_code == 200, r.text
    events = _parse_sse(r.text)
    assert len(events) == 1
    assert events[0][1].get("done") is True
    assert events[0][1]["message"]["id"] == msg["id"]


def test_resume_negative_offset_422(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    msg = _send_assistant_message(client, headers, chat_id)
    r = client.get(
        f"/api/chats/{chat_id}/messages/{msg['id']}/stream?offset=-1",
        headers=headers)
    assert r.status_code == 422, r.text


def test_resume_user_message_404(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    # The user message is the one before the assistant reply.
    from app.db import SessionLocal
    from app.models import Message

    db = SessionLocal()
    try:
        user_msg = (db.query(Message).filter_by(chat_id=chat_id, role="user")
                    .order_by(Message.id).first())
        user_msg_id = user_msg.id
    finally:
        db.close()
    r = client.get(
        f"/api/chats/{chat_id}/messages/{user_msg_id}/stream",
        headers=headers)
    assert r.status_code == 404, r.text


def test_resume_foreign_chat_404(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    msg = _send_assistant_message(client, headers, chat_id)
    r = client.get(
        f"/api/chats/{chat_id}/messages/{msg['id']}/stream",
        headers=_other_user_headers(client))
    assert r.status_code == 404, r.text


def test_live_stream_carries_event_ids(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": True},
                    headers=headers)
    assert r.status_code == 200, r.text
    events = _parse_sse(r.text)
    assert len(events) >= 2
    assert [eid for eid, _ in events] == list(range(len(events)))
    assert events[-1][1].get("done") is True
    assert events[-1][1]["message"]["role"] == "assistant"
