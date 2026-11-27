"""Tariff limits (C-08): enforced BEFORE the model call, 402 when exhausted."""
from conftest import make_chat


def _answers_for_template(client, headers):
    templates = client.get("/api/templates", headers=headers).json()
    tpl = templates[0]
    answers = {}
    for f in tpl["fields"]:
        if not f["required"]:
            continue
        t = f["type"]
        if t == "date":
            answers[f["key"]] = "27.11.2026"
        elif t == "sum":
            answers[f["key"]] = "1000"
        elif t == "inn":
            answers[f["key"]] = "7707083893"
        elif t == "email":
            answers[f["key"]] = "test@example.com"
        elif t == "phone":
            answers[f["key"]] = "+7 900 123-45-67"
        else:
            answers[f["key"]] = "Тест"
    return tpl["slug"], answers


def test_lawyer_limit_11th_402(client, user_headers):
    headers, _ = user_headers  # free tariff: 10 lawyer req/day
    chat_id = make_chat(client, headers, "lawyer")
    for i in range(10):
        r = client.post(f"/api/chats/{chat_id}/messages",
                        json={"content": f"вопрос {i}", "stream": False},
                        headers=headers)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "одиннадцатый", "stream": False},
                    headers=headers)
    assert r.status_code == 402
    assert r.json()["detail"]["tariff"] == "free"


def test_general_limit_21st_402(client, user_headers):
    headers, _ = user_headers  # free tariff: 20 general req/day
    chat_id = make_chat(client, headers, "general")
    for i in range(20):
        r = client.post(f"/api/chats/{chat_id}/messages",
                        json={"content": f"вопрос {i}", "stream": False},
                        headers=headers)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "двадцать первый", "stream": False},
                    headers=headers)
    assert r.status_code == 402


def test_docs_limit_2nd_402(client, user_headers):
    headers, _ = user_headers  # free tariff: 1 doc/month
    slug, answers = _answers_for_template(client, headers)
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": answers},
                    headers=headers)
    assert r.status_code == 201, r.text
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": answers},
                    headers=headers)
    assert r.status_code == 402


def test_pro_has_no_doc_limit(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/billing/subscribe",
                    json={"tariff": "pro"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["amount_kopecks"] == 299000
    slug, answers = _answers_for_template(client, headers)
    for _ in range(3):
        r = client.post("/api/documents",
                        json={"template_slug": slug, "answers": answers},
                        headers=headers)
        assert r.status_code == 201, r.text


def test_tariffs_come_from_server(client):
    r = client.get("/api/tariffs")
    assert r.status_code == 200
    by_id = {t["id"]: t for t in r.json()}
    assert by_id["free"]["lawyer_per_day"] == 10
    assert by_id["pro"]["price_kopecks"] == 299000
    assert by_id["pro"]["docs_per_month"] == -1
