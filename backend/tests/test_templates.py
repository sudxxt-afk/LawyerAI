"""Template catalogue: conversion quality, search/filter/sort, categories."""
import glob
import json
import os

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "templates")


def test_template_files_valid():
    files = glob.glob(os.path.join(TEMPLATES_DIR, "*.json"))
    assert len(files) >= 80, f"only {len(files)} templates, need >= 80"
    slugs = set()
    for path in files:
        with open(path, encoding="utf-8") as f:
            tpl = json.load(f)
        assert tpl["slug"] and tpl["slug"] not in slugs, tpl["slug"]
        slugs.add(tpl["slug"])
        assert tpl["title"] and tpl["category"]
        assert isinstance(tpl["version"], int)
        assert tpl.get("legal_basis"), tpl["slug"]
        for b in tpl["legal_basis"]:
            assert b.get("act") and b.get("article"), tpl["slug"]
        assert tpl.get("source_url"), tpl["slug"]
        assert tpl["fields"] and tpl["clauses"], tpl["slug"]
        keys = {f["key"] for f in tpl["fields"]}
        assert len(keys) == len(tpl["fields"]), tpl["slug"]
        for f in tpl["fields"]:
            assert all(k in f for k in ("key", "label", "type", "required"))
            assert f["type"] in ("text", "date", "sum", "inn", "email",
                                 "phone", "textarea", "select", "checkbox",
                                 "passport")
        for c in tpl["clauses"]:
            assert all(k in c for k in ("id", "title", "text"))
            assert len(c["text"]) > 20, tpl["slug"]
        # every {variable} in clauses must be a declared field
        import re
        for c in tpl["clauses"]:
            for var in re.findall(r"\{([a-zA-Z0-9_]+)\}", c["text"]):
                ok = (var in keys or var in ("amount_words", "city", "date")
                      or (var.endswith("_words") and var[:-6] in keys))
                assert ok, f"{tpl['slug']}: unknown var {{{var}}}"


def test_templates_api_list(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/templates", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) >= 80


def test_templates_search_filter_sort(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/templates?q=квартир", headers=headers)
    assert r.status_code == 200
    assert r.json()
    assert all("квартир" in (t["title"] + t.get("description", "")).lower()
               for t in r.json())
    r = client.get("/api/templates?category=real_estate", headers=headers)
    assert r.status_code == 200
    assert r.json()
    assert all(t["category"] == "real_estate" for t in r.json())
    r = client.get("/api/templates?category=finance", headers=headers)
    assert r.status_code == 200
    assert all(t["category"] == "money" for t in r.json())
    r = client.get("/api/templates?sort=popular", headers=headers)
    pops = [t["popularity"] for t in r.json()]
    assert pops == sorted(pops, reverse=True)
    r = client.get("/api/templates?sort=title", headers=headers)
    titles = [t["title"] for t in r.json()]
    assert titles == sorted(titles, key=str.lower)


def test_templates_categories(client, user_headers):
    headers, _ = user_headers
    r = client.get("/api/templates/categories", headers=headers)
    assert r.status_code == 200
    cats = {c["id"]: c["count"] for c in r.json()}
    assert cats.get("business", 0) > 0
    assert cats.get("real_estate", 0) > 0
    assert sum(cats.values()) >= 80


def test_template_rendering():
    from app.contracts import render_template

    with open(os.path.join(TEMPLATES_DIR, "sale-flat.json"),
              encoding="utf-8") as f:
        tpl = json.load(f)
    answers = {"city": "Москва", "date": "27.11.2026",
               "seller_fio": "Иванов И.И.", "buyer_fio": "Петров П.П."}
    rendered = render_template(tpl, answers)
    assert rendered["body"]
    assert all(text for _, text in rendered["body"])


def test_template_preview_renders_without_saving(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/templates/sale-flat/preview",
                    json={"answers": {"flat_address": "г. Махачкала, ул. Тестовая, 1",
                                     "price": "5000000"}},
                    headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["slug"] == "sale-flat"
    assert body["body"]
    text = " ".join(c["text"] for c in body["body"])
    assert "Махачкала" in text
    assert "5000000" in text
    # no document was created by a preview
    assert client.get("/api/documents", headers=headers).json() == []


def test_template_preview_unknown_slug_404(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/templates/no-such-template/preview",
                    json={"answers": {}}, headers=headers)
    assert r.status_code == 404


def test_template_preview_requires_auth(client):
    r = client.post("/api/templates/sale-flat/preview",
                    json={"answers": {}})
    assert r.status_code == 401


def test_render_text_unknown_optional_vars_become_empty():
    from app.contracts import render_text

    text = "Сумма {amount} рублей ({amount_words}). Срок: {term}. Неизвестно: {foo}."
    rendered = render_text(text, {"amount": "50000", "amount_words": "Пятьдесят тысяч рублей ноль копеек"})
    assert "{foo}" not in rendered
    assert "{term}" not in rendered
    assert "Пятьдесят тысяч рублей ноль копеек" in rendered
    # empty-field leftovers are cleaned: "Срок: ." -> "Срок."
    assert rendered == ("Сумма 50000 рублей (Пятьдесят тысяч рублей ноль копеек). "
                        "Срок. Неизвестно.")


def test_render_text_known_vars_unchanged():
    from app.contracts import render_text

    assert render_text("г. {city}, {date}", {"city": "Москва", "date": "28.11.2026"}) == "г. Москва, 28.11.2026"
