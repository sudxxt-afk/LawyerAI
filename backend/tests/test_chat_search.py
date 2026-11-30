"""Chat history search (IDEAS.md #22).

GET /api/chats/search ищет по названиям диалогов И по тексту сообщений
(вопросы и ответы) с фрагментами-«сниппетами». Раньше GET /chats?q=
искал только по названиям, а список на странице чата фильтровался
только по названиям в памяти браузера.
"""
import json
import uuid

import pytest
from conftest import make_chat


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


def _make_titled_chat(client, headers, mode, title):
    r = client.post("/api/chats", json={"mode": mode, "title": title},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_search_finds_message_content(client, user_headers):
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


def test_search_case_insensitive_cyrillic(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("assistant", "Алименты на ребёнка — четверть дохода, ст. 81 СК РФ."),
    ])
    r = client.get("/api/chats/search", params={"q": "АЛИМЕНТЫ"},
                   headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["id"] == chat_id
    # И наоборот: запрос строчными находит текст с заглавной.
    r = client.get("/api/chats/search", params={"q": "алименты"},
                   headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1


def test_search_finds_title_without_message_match(client, user_headers):
    headers, email = user_headers
    chat_id = _make_titled_chat(client, headers, "lawyer",
                                "Увольнение во время отпуска")
    _seed_messages(email, chat_id, [("user", "Совсем другой вопрос.")])
    r = client.get("/api/chats/search", params={"q": "отпуска"},
                   headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1 and rows[0]["id"] == chat_id
    assert rows[0]["matches"][0]["role"] == "title"
    assert rows[0]["matches"][0]["message_id"] is None


def test_search_counts_multiple_matching_messages(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [
        ("user", "Какой срок давности по долгу?"),
        ("assistant", "Срок давности — три года, ст. 196 ГК РФ."),
        ("user", "А срок давности по расписке тоже три года?"),
        ("assistant", "Да, общий срок давности тот же."),
    ])
    r = client.get("/api/chats/search", params={"q": "срок давности"},
                   headers=headers)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["match_count"] == 4
    assert len(rows[0]["matches"]) <= 3


def test_search_hides_other_users_chats(client, user_headers):
    headers, email = user_headers
    other = _other_user_headers(client)
    other_chat = make_chat(client, other, "lawyer")
    # Другой пользователь пишет про то же самое — в выдаче его нет.
    from app.db import SessionLocal
    from app.models import Message
    db = SessionLocal()
    try:
        db.add(Message(chat_id=other_chat, role="assistant",
                       content="Увольнение во время отпуска запрещено."))
        db.commit()
    finally:
        db.close()
    mine = make_chat(client, headers, "lawyer")
    _seed_messages(email, mine, [("user", "Про отпуск и увольнение.")])
    r = client.get("/api/chats/search", params={"q": "увольнение"},
                   headers=headers)
    assert r.status_code == 200, r.text
    ids = [row["id"] for row in r.json()]
    assert mine in ids
    assert other_chat not in ids


def test_search_short_query_rejected(client, user_headers):
    headers, _ = user_headers
    for q in ("а", " ", "я"):
        r = client.get("/api/chats/search", params={"q": q}, headers=headers)
        assert r.status_code == 422, (q, r.text)
    r = client.get("/api/chats/search", headers=headers)
    assert r.status_code == 422


def test_search_mode_filter(client, user_headers):
    headers, email = user_headers
    lawyer_chat = make_chat(client, headers, "lawyer")
    general_chat = make_chat(client, headers, "general")
    _seed_messages(email, lawyer_chat,
                   [("user", "Вопрос про неустойку по договору.")])
    _seed_messages(email, general_chat,
                   [("user", "Вопрос про неустойку по договору.")])
    r = client.get("/api/chats/search",
                   params={"q": "неустойку", "mode": "general"},
                   headers=headers)
    assert r.status_code == 200, r.text
    ids = [row["id"] for row in r.json()]
    assert ids == [general_chat]


def test_search_limit(client, user_headers):
    headers, email = user_headers
    ids = []
    for _ in range(3):
        cid = make_chat(client, headers, "lawyer")
        _seed_messages(email, cid, [("user", "Про возврат товара.")])
        ids.append(cid)
    r = client.get("/api/chats/search",
                   params={"q": "возврат", "limit": 2}, headers=headers)
    assert r.status_code == 200, r.text
    assert len(r.json()) == 2


def test_search_no_matches_returns_empty(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    _seed_messages(email, chat_id, [("user", "Про отпуск.")])
    r = client.get("/api/chats/search", params={"q": "ипотека"},
                   headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == []


def test_search_requires_auth(client):
    r = client.get("/api/chats/search", params={"q": "отпуск"})
    assert r.status_code == 401


def test_search_snippet_is_trimmed_around_match(client, user_headers):
    headers, email = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    long_text = ("Вводное предложение без смысла. " * 20
                 + "Ключевое слово: алименты. "
                 + "Хвост без смысла. " * 20)
    _seed_messages(email, chat_id, [("assistant", long_text)])
    r = client.get("/api/chats/search", params={"q": "алименты"},
                   headers=headers)
    assert r.status_code == 200, r.text
    snippet = r.json()[0]["matches"][0]["snippet"]
    assert "алименты" in snippet.casefold()
    assert snippet.startswith("…")
    assert snippet.endswith("…")
    assert len(snippet) < len(long_text)


def test_search_newest_chat_first(client, user_headers):
    headers, email = user_headers
    old_chat = make_chat(client, headers, "lawyer")
    _seed_messages(email, old_chat, [("user", "Про налоговый вычет.")])
    new_chat = make_chat(client, headers, "lawyer")
    _seed_messages(email, new_chat, [("user", "Про налоговый вычет.")])
    r = client.get("/api/chats/search", params={"q": "налоговый"},
                   headers=headers)
    assert r.status_code == 200, r.text
    ids = [row["id"] for row in r.json()]
    assert ids == [new_chat, old_chat]
