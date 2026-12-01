"""Document content search (idea #31): find a contract by what is inside
it — counterparty, amount, address — not only by its title."""
import uuid

CLAIM_DEBT = "claim-debt"

# Distinctive values, one per document, so each search has a unique hit.
DOC_A = {
    "creditor_fio": "Сидоров Пётр Васильевич",
    "debtor_fio": "Кузнецов Андрей Сергеевич",
    "creditor_address": "г. Махачкала, ул. Гамидова, д. 12",
    "debtor_address": "г. Каспийск, ул. Ленина, д. 5",
    "loan_amount": "250000",
}
DOC_B = {
    "creditor_fio": "Алиева Зарема Магомедовна",
    "debtor_fio": "Гаджиев Руслан Ахмедович",
    "creditor_address": "г. Дербент, ул. Пушкина, д. 3",
    "debtor_address": "г. Махачкала, ул. Ярагского, д. 88",
    "loan_amount": "75000",
}


def _fill(client, headers, overrides):
    """Required answers for claim-debt, with distinctive overrides."""
    tpl = next(t for t in client.get("/api/templates",
                                     headers=headers).json()
               if t["slug"] == CLAIM_DEBT)
    answers = {}
    for f in tpl["fields"]:
        if not f["required"]:
            continue
        kind = f.get("validation") or f.get("type")
        if kind == "date":
            answers[f["key"]] = "27.11.2026"
        elif kind == "sum":
            answers[f["key"]] = "1000"
        elif kind == "inn":
            answers[f["key"]] = "7707083893"
        elif kind == "email":
            answers[f["key"]] = "test@example.com"
        elif kind == "phone":
            answers[f["key"]] = "+7 900 123-45-67"
        elif kind == "passport":
            answers[f["key"]] = "1234 567890"
        elif kind == "snils":
            answers[f["key"]] = "112-233-445 95"
        else:
            answers[f["key"]] = "Тест"
    answers.update(overrides)
    return answers


def _make_doc(client, headers, overrides, title=""):
    answers = _fill(client, headers, overrides)
    r = client.post("/api/documents",
                    json={"template_slug": CLAIM_DEBT, "answers": answers,
                          "title": title},
                    headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _pro(client, headers):
    assert client.post("/api/billing/subscribe",
                       json={"tariff": "pro"}, headers=headers).status_code == 200


def _search(client, headers, q, **params):
    return client.get("/api/documents/search",
                      params={"q": q, **params}, headers=headers)


def _new_user(client):
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": "StrongPass123",
                          "name": "Other User", "consent": True})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_finds_by_counterparty_in_answers(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    doc_a = _make_doc(client, headers, DOC_A)
    _make_doc(client, headers, DOC_B)
    r = _search(client, headers, "Сидоров")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 1
    assert body["results"][0]["id"] == doc_a
    assert body["tokens"] == ["сидоров"]
    # The snippet shows why it matched: the creditor field.
    assert body["results"][0]["matches"]
    assert any("Сидоров" in m["snippet"]
               for m in body["results"][0]["matches"])


def test_case_insensitive_and_title(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    doc_a = _make_doc(client, headers, DOC_A, title="Претензия Кузнецову")
    _make_doc(client, headers, DOC_B)
    r = _search(client, headers, "кузнецову")
    assert r.status_code == 200, r.text
    assert [d["id"] for d in r.json()["results"]] == [doc_a]
    # Lowercase query finds the uppercase value in the answers.
    r = _search(client, headers, "сидоров пётр")
    assert r.json()["count"] == 1


def test_and_semantics_across_fields(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    doc_a = _make_doc(client, headers, DOC_A)
    _make_doc(client, headers, DOC_B)
    # Both tokens in doc A (surname + city), only one in doc B.
    r = _search(client, headers, "Сидоров Махачкала")
    assert r.status_code == 200, r.text
    assert [d["id"] for d in r.json()["results"]] == [doc_a]
    # Two tokens that never co-occur in one document -> nothing.
    r = _search(client, headers, "Сидоров Дербент")
    assert r.json()["count"] == 0


def test_finds_by_amount_and_address(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    doc_b = _make_doc(client, headers, DOC_B)
    _make_doc(client, headers, DOC_A)
    r = _search(client, headers, "75000")
    assert [d["id"] for d in r.json()["results"]] == [doc_b]
    r = _search(client, headers, "Ярагского 88")
    assert [d["id"] for d in r.json()["results"]] == [doc_b]


def test_no_match_and_short_query(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    _make_doc(client, headers, DOC_A)
    r = _search(client, headers, "НесуществующийКонтрагент")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 0
    assert r.json()["results"] == []
    # One-letter / empty query is a 422, not an empty search.
    assert _search(client, headers, "в").status_code == 422
    assert _search(client, headers, "  ").status_code == 422
    assert _search(client, headers, "").status_code == 422


def test_other_users_documents_not_leaked(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    _make_doc(client, headers, DOC_A)
    other = _new_user(client)
    r = _search(client, other, "Сидоров")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 0


def test_trash_excluded_by_default(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    doc_a = _make_doc(client, headers, DOC_A)
    _make_doc(client, headers, DOC_B)
    assert client.delete(f"/api/documents/{doc_a}",
                         headers=headers).status_code == 200
    r = _search(client, headers, "Сидоров")
    assert r.json()["count"] == 0
    r = _search(client, headers, "Сидоров", status="trash")
    assert [d["id"] for d in r.json()["results"]] == [doc_a]
    assert _search(client, headers, "Сидоров",
                   status="bogus").status_code == 422


def test_auth_and_limit_validation(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    _make_doc(client, headers, DOC_A)
    # NB: login/register also set an httponly auth cookie that TestClient
    # keeps — a bare request would still authenticate via the cookie.
    # Clear it so this really is an unauthenticated request.
    client.cookies.clear()
    assert client.get("/api/documents/search",
                      params={"q": "Сидоров"}).status_code == 401
    assert _search(client, headers, "Сидоров", limit=0).status_code == 422
    assert _search(client, headers, "Сидоров", limit=101).status_code == 422
    r = _search(client, headers, "Сидоров", limit=1)
    assert r.status_code == 200 and r.json()["count"] == 1


def test_snippet_is_excerpt_not_whole_value(client, user_headers):
    headers, _ = user_headers
    _pro(client, headers)
    long_address = ("г. Махачкала, ул. Гамидова, д. 12, кв. 45, подъезд 3, "
                    "этаж 7, домофон 123, ориентир — магазин у дороги")
    overrides = dict(DOC_A, creditor_address=long_address)
    _make_doc(client, headers, overrides)
    r = _search(client, headers, "домофон")
    assert r.json()["count"] == 1
    snippet = r.json()["results"][0]["matches"][0]["snippet"]
    assert "домофон" in snippet
    assert len(snippet) < len(long_address)
    assert snippet.startswith("...")
