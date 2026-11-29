"""Admin contract: the fields the admin UI reads (stats/quality/users).

Regression test for the 2026-11-29 findings: the frontend read
chats_today / reviews / question / answer / rating / is_admin while
the backend sent chats / messages / content / role — the stats cards
rendered '—', the admin showed as 'Пользователь', and the quality
card was empty. The backend now sends the UI's fields and the
frontend reads the backend's fields.
"""

from app.db import SessionLocal
from app.models import Chat, Message, Review, User


def _seed_quality(db, user_id):
    chat = Chat(user_id=user_id, mode="lawyer", title="Test")
    db.add(chat)
    db.flush()
    db.add(Message(chat_id=chat.id, role="user",
                   content="Могут ли меня уволить во время отпуска?"))
    db.flush()
    db.add(Message(chat_id=chat.id, role="assistant",
                   content="Короткий ответ: нет.",
                   model="deepseek/deepseek-chat-v3.1",
                   rating=-1, rating_reason="нет ссылок на статьи"))
    db.flush()
    return chat.id


def test_admin_stats_has_chats_today_and_reviews(client, admin_headers,
                                                 user_headers):
    _headers, email = user_headers
    db = SessionLocal()
    user = db.query(User).filter_by(email=email).first()
    db.add(Review(user_id=user.id, filename="t.docx", text="x", score=1))
    db.commit()
    db.close()
    r = client.get("/api/admin/stats", headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body["chats_today"], int)
    assert isinstance(body["reviews"], int)
    assert body["reviews"] >= 1
    assert body["users"] >= 2  # admin + demo + this user


def test_admin_quality_shape(client, admin_headers, user_headers):
    _headers, email = user_headers
    db = SessionLocal()
    user = db.query(User).filter_by(email=email).first()
    _seed_quality(db, user.id)
    db.commit()
    db.close()
    r = client.get("/api/admin/quality", headers=admin_headers)
    assert r.status_code == 200, r.text
    items = [i for i in r.json()
             if i.get("question") == "Могут ли меня уволить во время отпуска?"]
    assert items, r.json()
    item = items[0]
    assert item["content"] == "Короткий ответ: нет."
    assert item["rating"] == -1
    assert item["model"] == "deepseek/deepseek-chat-v3.1"
    assert item["reason"] == "нет ссылок на статьи"


def test_admin_users_send_role(client, admin_headers):
    r = client.get("/api/admin/users", headers=admin_headers)
    assert r.status_code == 200, r.text
    by_email = {u["email"]: u for u in r.json()}
    assert by_email["admin@lawyerai.ru"]["role"] == "admin"
