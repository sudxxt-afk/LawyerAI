"""Idea #35: compare two versions of one document."""
import uuid

from app.version_diff import diff_answers, diff_clauses, split_clauses

OLD = """1. Предмет договора. Исполнитель обязуется оказать услуги по уборке помещения площадью 100 кв. м.
2. Стоимость услуг составляет 10000 рублей в месяц, оплата до 5 числа.
3. Срок действия договора — 12 месяцев с даты подписания сторонами."""

NEW = """1. Предмет договора. Исполнитель обязуется оказать услуги по уборке помещения площадью 150 кв. м.
2. Стоимость услуг составляет 10000 рублей в месяц, оплата до 5 числа.
3. Срок действия договора — 12 месяцев с даты подписания сторонами.
4. Заказчик вправе расторгнуть договор, предупредив за 30 дней."""


def test_split_clauses_numbered():
    assert len(split_clauses(OLD)) == 3
    assert split_clauses("") == []


def test_diff_identical_text():
    d = diff_clauses(OLD, OLD)
    assert d == {"added": [], "removed": [], "changed": [],
                 "unchanged": 3}


def test_diff_changed_clause_paired():
    d = diff_clauses(OLD, NEW)
    assert d["unchanged"] == 2
    assert len(d["changed"]) == 1
    assert "100 кв. м" in d["changed"][0]["old"]
    assert "150 кв. м" in d["changed"][0]["new"]
    assert len(d["added"]) == 1
    assert "расторгнуть договор" in d["added"][0]
    assert d["removed"] == []


def test_diff_removed_clause():
    d = diff_clauses(NEW, OLD)
    assert len(d["removed"]) == 1
    assert d["added"] == []
    assert len(d["changed"]) == 1


def test_diff_answers_changed_added_removed():
    old = {"sum": "1000", "name": "Тест", "gone": "x"}
    new = {"sum": "2000", "name": "Тест", "extra": "y"}
    d = diff_answers(old, new)
    by_field = {i["field"]: i for i in d}
    assert by_field["sum"]["change"] == "changed"
    assert by_field["sum"]["old"] == "1000"
    assert by_field["sum"]["new"] == "2000"
    assert by_field["extra"]["change"] == "added"
    assert by_field["gone"]["change"] == "removed"
    assert "name" not in by_field


def test_diff_answers_numeric_string_equal():
    assert diff_answers({"sum": 1000}, {"sum": "1000"}) == []


def _user(client):
    email = f"vdiff-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "consent": True})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _fill(client, headers):
    tpl = client.get("/api/templates", headers=headers).json()[0]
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


def _make_two_versions(client, headers):
    assert client.post("/api/billing/subscribe",
                       json={"tariff": "pro"}, headers=headers).status_code == 200
    slug, answers = _fill(client, headers)
    doc_id = client.post("/api/documents",
                         json={"template_slug": slug, "answers": answers},
                         headers=headers).json()["id"]
    answers2 = dict(answers)
    sum_key = next(k for k, v in answers2.items() if v == "1000")
    answers2[sum_key] = "2000"
    r = client.patch(f"/api/documents/{doc_id}",
                     json={"answers": answers2}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["current_version"] == 2
    return doc_id, sum_key


def test_api_diff_between_versions(client, user_headers):
    headers, _ = user_headers
    doc_id, sum_key = _make_two_versions(client, headers)
    r = client.get(f"/api/documents/{doc_id}/versions/diff"
                   f"?from_v=1&to_v=2", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_id"] == doc_id
    assert body["from_version"] == 1 and body["to_version"] == 2
    assert body["text_diff_available"] is True
    changed = [a for a in body["answers"] if a["field"] == sum_key]
    assert len(changed) == 1
    assert changed[0]["change"] == "changed"
    assert str(changed[0]["old"]) == "1000"
    assert str(changed[0]["new"]) == "2000"
    clauses = body["clauses"]
    assert clauses["unchanged"] >= 1
    assert clauses["changed"] or clauses["added"] or clauses["removed"]
    # The changed clause is one clause, not the whole document: the
    # changed sum lives in it, an untouched clause does not.
    assert len(clauses["changed"]) == 1
    assert "1000" in clauses["changed"][0]["old"]
    assert "2000" in clauses["changed"][0]["new"]
    assert "Ответственность сторон" not in clauses["changed"][0]["old"]


def test_api_diff_same_version_empty(client, user_headers):
    headers, _ = user_headers
    doc_id, _ = _make_two_versions(client, headers)
    r = client.get(f"/api/documents/{doc_id}/versions/diff"
                   f"?from_v=2&to_v=2", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answers"] == []
    assert body["clauses"]["changed"] == []
    assert body["clauses"]["added"] == []
    assert body["clauses"]["removed"] == []


def test_api_diff_unknown_version_404(client, user_headers):
    headers, _ = user_headers
    doc_id, _ = _make_two_versions(client, headers)
    r = client.get(f"/api/documents/{doc_id}/versions/diff"
                   f"?from_v=1&to_v=9", headers=headers)
    assert r.status_code == 404


def test_api_diff_other_user_404_and_no_auth_401(client, user_headers):
    headers, _ = user_headers
    doc_id, _ = _make_two_versions(client, headers)
    other = _user(client)
    r = client.get(f"/api/documents/{doc_id}/versions/diff"
                   f"?from_v=1&to_v=2", headers=other)
    assert r.status_code == 404
    # Auth also falls back to a cookie set at register, and TestClient
    # keeps cookies — clear them so this really is an anonymous call.
    client.cookies.clear()
    r = client.get(f"/api/documents/{doc_id}/versions/diff"
                   f"?from_v=1&to_v=2")
    assert r.status_code == 401
