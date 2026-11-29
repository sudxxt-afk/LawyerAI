"""Quality queue moderation (stub-sweep): POST /admin/quality/{id}/action
marks an answer reviewed/dismissed, it leaves the queue, the action is
audit-logged. Support can act but never sees message content."""
import uuid

from conftest import make_chat


def _make_support_headers(client):
    from app.auth import hash_password
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    email = f"support-{uuid.uuid4().hex[:8]}@example.com"
    db.add(User(email=email, password_hash=hash_password("StrongPass123"),
                name="Support", role="support"))
    db.commit()
    db.close()
    r = client.post("/api/auth/login",
                    json={"email": email, "password": "StrongPass123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _downvoted_message(client, user_headers):
    """Send a lawyer message and downvote the answer; return (chat_id, mid)."""
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "вопрос про договор",
                          "stream": False}, headers=headers)
    assert r.status_code == 200, r.text
    mid = r.json()["id"]
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": -1, "reason": "неверная статья"},
                    headers=headers)
    assert r.status_code == 200, r.text
    return chat_id, mid


def test_action_reviewed_leaves_queue(client, user_headers, admin_headers):
    chat_id, mid = _downvoted_message(client, user_headers)
    queue = client.get("/api/admin/quality", headers=admin_headers).json()
    assert any(item["id"] == mid for item in queue)
    r = client.post(f"/api/admin/quality/{mid}/action",
                    json={"action": "reviewed", "note": "проверено, исправили"},
                    headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["quality_status"] == "reviewed"
    queue = client.get("/api/admin/quality", headers=admin_headers).json()
    assert not any(item["id"] == mid for item in queue)
    # The action is audit-logged.
    audit = client.get("/api/admin/audit", headers=admin_headers).json()
    assert any(a["action"] == "quality_action"
               and a["entity_id"] == str(mid) for a in audit)


def test_action_dismissed_by_support(client, user_headers, admin_headers):
    chat_id, mid = _downvoted_message(client, user_headers)
    support = _make_support_headers(client)
    # Support sees the queue without message text, and CAN act on it.
    queue = client.get("/api/admin/quality", headers=support).json()
    assert any(item["id"] == mid for item in queue)
    for item in queue:
        assert "content" not in item
    r = client.post(f"/api/admin/quality/{mid}/action",
                    json={"action": "dismissed", "note": "ложный дизлайк"},
                    headers=support)
    assert r.status_code == 200, r.text
    queue = client.get("/api/admin/quality", headers=admin_headers).json()
    assert not any(item["id"] == mid for item in queue)


def test_action_validation(client, user_headers, admin_headers):
    chat_id, mid = _downvoted_message(client, user_headers)
    # Bad action
    r = client.post(f"/api/admin/quality/{mid}/action",
                    json={"action": "fixed"}, headers=admin_headers)
    assert r.status_code == 400
    # Unknown message
    r = client.post("/api/admin/quality/999999/action",
                    json={"action": "reviewed"}, headers=admin_headers)
    assert r.status_code == 404
    # Regular user cannot moderate
    headers, _ = user_headers
    r = client.post(f"/api/admin/quality/{mid}/action",
                    json={"action": "reviewed"}, headers=headers)
    assert r.status_code == 403
    # A message that was never downvoted is not in the queue.
    chat_id2 = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id2}/messages",
                    json={"content": "другой вопрос", "stream": False},
                    headers=headers)
    other_mid = r.json()["id"]
    r = client.post(f"/api/admin/quality/{other_mid}/action",
                    json={"action": "reviewed"}, headers=admin_headers)
    assert r.status_code == 404
