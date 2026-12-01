"""Idea #33: follow-up question suggestions after an answer.

Suggestions are derived deterministically from the answer's own cited
sources — no extra model call, same in mock and real mode. They are
stored on the assistant message and returned by POST /messages, by
GET /messages (history re-read) and by retry.
"""
from conftest import make_chat

from app.suggestions import follow_up_suggestions

SRC_TK = {"act": "Трудовой кодекс РФ", "article": "81"}
SRC_GK = {"act": "Гражданский кодекс РФ", "article": "196"}


def test_no_sources_lawyer_generics():
    out = follow_up_suggestions([], "lawyer")
    assert out == [
        "Какие документы нужны для следующего шага?",
        "Какие риски, если ничего не делать?",
        "В какие сроки нужно действовать?",
    ]


def test_no_sources_general_generics():
    out = follow_up_suggestions(None, "general")
    assert out == [
        "Что ещё стоит уточнить по этому вопросу?",
        "Есть ли исключения из этого правила?",
        "Где можно проверить эту информацию?",
    ]


def test_one_source_detail_practice_generic():
    out = follow_up_suggestions([SRC_TK], "lawyer")
    assert out == [
        "Расскажите подробнее про Трудовой кодекс РФ — ст. 81",
        "Как на практике применяется Трудовой кодекс РФ — ст. 81?",
        "Какие документы нужны для следующего шага?",
    ]


def test_two_sources_two_details_and_generic():
    out = follow_up_suggestions([SRC_TK, SRC_GK], "lawyer")
    assert out == [
        "Расскажите подробнее про Трудовой кодекс РФ — ст. 81",
        "Расскажите подробнее про Гражданский кодекс РФ — ст. 196",
        "Какие документы нужны для следующего шага?",
    ]


def test_duplicate_sources_count_once():
    out = follow_up_suggestions([SRC_TK, dict(SRC_TK), SRC_TK], "lawyer")
    assert out[0] == "Расскажите подробнее про Трудовой кодекс РФ — ст. 81"
    assert len(out) == 3


def test_broken_sources_ignored():
    out = follow_up_suggestions(
        [{"act": "Трудовой кодекс РФ"}, {"article": "81"}, "мусор", None],
        "lawyer")
    assert out == [
        "Какие документы нужны для следующего шага?",
        "Какие риски, если ничего не делать?",
        "В какие сроки нужно действовать?",
    ]


def test_unknown_mode_falls_back_to_general():
    assert follow_up_suggestions([], "weird") == follow_up_suggestions(
        [], "general")


def test_long_act_name_truncated():
    long_act = "Очень длинный акт " + "очень " * 60
    out = follow_up_suggestions([{"act": long_act, "article": "1"}],
                                "lawyer")
    assert all(len(s) <= 200 for s in out)
    assert out[0].endswith("…")


def _send(client, headers, mode, content="вопрос про увольнение"):
    chat_id = make_chat(client, headers, mode)
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": content, "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    return chat_id, r.json()


def test_lawyer_answer_carries_suggestions(client, user_headers):
    headers, _ = user_headers
    _, msg = _send(client, headers, "lawyer")
    suggestions = msg["suggestions"]
    assert isinstance(suggestions, list) and len(suggestions) == 3
    assert all(isinstance(s, str) and s for s in suggestions)
    # Grounded: a source-derived suggestion names a cited article.
    cited = {f"ст. {s['article']}" for s in msg["sources"]
             if s.get("article")}
    assert any(any(a in s for a in cited) for s in suggestions)


def test_general_answer_carries_generic_suggestions(client, user_headers):
    headers, _ = user_headers
    _, msg = _send(client, headers, "general", "расскажи про договор")
    assert msg["suggestions"] == [
        "Что ещё стоит уточнить по этому вопросу?",
        "Есть ли исключения из этого правила?",
        "Где можно проверить эту информацию?",
    ]


def test_suggestions_persist_in_history(client, user_headers):
    headers, _ = user_headers
    chat_id, msg = _send(client, headers, "lawyer")
    r = client.get(f"/api/chats/{chat_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    found = [m for m in r.json()["messages"] if m["id"] == msg["id"]]
    assert len(found) == 1
    assert found[0]["suggestions"] == msg["suggestions"]


def test_retry_refreshes_suggestions(client, user_headers):
    headers, _ = user_headers
    chat_id, msg = _send(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages/{msg['id']}/retry",
                    headers=headers)
    assert r.status_code == 200, r.text
    assert isinstance(r.json()["suggestions"], list)
    assert len(r.json()["suggestions"]) == 3
