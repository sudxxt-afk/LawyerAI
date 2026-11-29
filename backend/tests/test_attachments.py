"""Chat attachments (stub-sweep): upload/list/download/delete + send with
files, retry keeps the files, deleting the chat removes the files."""
import os
import uuid

from conftest import make_chat

UNIQUE_TEXT = "УНИКАЛЬНЫЙ ТЕКСТ ДОГОВОРА 987654321"


def _upload(client, headers, chat_id, name="contract.txt",
            data=None):
    if data is None:
        data = ("Договор аренды квартиры.\n" + UNIQUE_TEXT + "\n").encode()
    return client.post(f"/api/chats/{chat_id}/attachments",
                       files={"file": (name, data, "text/plain")},
                       headers=headers)


def _send_with(client, headers, chat_id, ids):
    return client.post(f"/api/chats/{chat_id}/messages",
                       json={"content": "Разбери этот договор",
                             "stream": False, "attachment_ids": ids},
                       headers=headers)


def _new_user_headers(client):
    """A genuinely different user (the user_headers fixture, used twice
    in one test, returns the SAME user — pytest instantiates a fixture
    once per test)."""
    email = f"user2-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Second User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_upload_and_send_reads_file(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers, chat_id)
    assert r.status_code == 200, r.text
    att = r.json()
    assert att["filename"] == "contract.txt"
    assert att["size_bytes"] > 0
    # Send: the mock answer must contain the file's own text, labelled.
    r = _send_with(client, headers, chat_id, [att["id"]])
    assert r.status_code == 200, r.text
    assert UNIQUE_TEXT in r.json()["content"]
    assert "Прикреплённые файлы" in r.json()["content"]
    # The file rides with the user message in the history.
    msgs = client.get(f"/api/chats/{chat_id}/messages",
                      headers=headers).json()["messages"]
    user_msg = [m for m in msgs if m["role"] == "user"][0]
    assert len(user_msg["attachments"]) == 1
    assert user_msg["attachments"][0]["filename"] == "contract.txt"


def test_upload_validation(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    # Wrong type
    r = _upload(client, headers, chat_id, name="evil.exe",
                data=b"MZ\x90\x00\x03\x00\x00\x00")
    assert r.status_code == 400
    # Empty file
    r = _upload(client, headers, chat_id, data=b"")
    assert r.status_code == 400
    # Non-UTF-8 txt
    r = _upload(client, headers, chat_id, data=b"\xff\xfe\x00bad")
    assert r.status_code == 400
    # Over the free tariff cap (5 MB)
    r = _upload(client, headers, chat_id, data=b"x" * (6 * 1024 * 1024))
    assert r.status_code == 413


def test_attachment_ids_validated(client, user_headers):
    headers, _ = user_headers
    headers2 = _new_user_headers(client)  # a different user, not the fixture
    chat_id = make_chat(client, headers, "lawyer")
    other_chat = make_chat(client, headers2, "lawyer")
    # Unknown id
    r = _send_with(client, headers, chat_id, [999999])
    assert r.status_code == 400
    # Another user's attachment (uploaded to their chat)
    r = _upload(client, headers2, other_chat)
    assert r.status_code == 200, r.text
    foreign_id = r.json()["id"]
    r = _send_with(client, headers, chat_id, [foreign_id])
    assert r.status_code == 400
    # Already-sent id cannot be reused
    r = _upload(client, headers, chat_id)
    att_id = r.json()["id"]
    assert _send_with(client, headers, chat_id, [att_id]).status_code == 200
    r = _send_with(client, headers, chat_id, [att_id])
    assert r.status_code == 400
    # More than 5 files in one message
    ids = []
    for i in range(6):
        r = _upload(client, headers, chat_id, name=f"f{i}.txt")
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    r = _send_with(client, headers, chat_id, ids)
    assert r.status_code == 422


def test_download_and_delete_pending(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    data = b"hello file content"
    r = _upload(client, headers, chat_id, data=data)
    att_id = r.json()["id"]
    r = client.get(f"/api/chats/{chat_id}/attachments/{att_id}/download",
                   headers=headers)
    assert r.status_code == 200
    assert r.content == data
    r = client.delete(f"/api/chats/{chat_id}/attachments/{att_id}",
                      headers=headers)
    assert r.status_code == 200
    r = client.get(f"/api/chats/{chat_id}/attachments/{att_id}/download",
                   headers=headers)
    assert r.status_code == 404
    # Sent attachment cannot be deleted
    r = _upload(client, headers, chat_id)
    att_id = r.json()["id"]
    assert _send_with(client, headers, chat_id, [att_id]).status_code == 200
    r = client.delete(f"/api/chats/{chat_id}/attachments/{att_id}",
                      headers=headers)
    assert r.status_code == 400


def test_retry_keeps_attachments(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers, chat_id)
    att_id = r.json()["id"]
    r = _send_with(client, headers, chat_id, [att_id])
    assert r.status_code == 200, r.text
    assistant_id = r.json()["id"]
    r = client.post(f"/api/chats/{chat_id}/messages/{assistant_id}/retry",
                    headers=headers)
    assert r.status_code == 200, r.text
    assert UNIQUE_TEXT in r.json()["content"]


def test_delete_chat_removes_files(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers, chat_id)
    att_id = r.json()["id"]
    assert _send_with(client, headers, chat_id, [att_id]).status_code == 200
    from app.db import SessionLocal
    from app.models import ChatAttachment

    db = SessionLocal()
    path = db.query(ChatAttachment).filter_by(id=att_id).first().path
    db.close()
    assert os.path.exists(path)
    assert client.delete(f"/api/chats/{chat_id}",
                         headers=headers).status_code == 200
    assert not os.path.exists(path)
    db = SessionLocal()
    assert db.query(ChatAttachment).filter_by(id=att_id).first() is None
    db.close()


def test_upload_to_foreign_chat_404(client, user_headers):
    headers, _ = user_headers
    headers2 = _new_user_headers(client)
    chat_id = make_chat(client, headers, "lawyer")
    r = _upload(client, headers2, chat_id)
    assert r.status_code == 404


def test_general_chat_also_reads_file(client, user_headers):
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    r = _upload(client, headers, chat_id)
    att_id = r.json()["id"]
    r = _send_with(client, headers, chat_id, [att_id])
    assert r.status_code == 200, r.text
    assert UNIQUE_TEXT in r.json()["content"]
