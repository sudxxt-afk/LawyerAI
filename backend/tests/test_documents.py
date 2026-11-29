"""Documents: DOCX+PDF generation, versions, trash/restore/duplicate."""
import io

from docx import Document as DocxDocument
from pypdf import PdfReader


def _fill(client, headers):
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


def test_create_and_download_docx_pdf(client, user_headers):
    headers, _ = user_headers
    slug, answers = _fill(client, headers)
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": answers},
                    headers=headers)
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    assert r.json()["preview"]["body"]

    for fmt, magic in (("docx", b"PK"), ("pdf", b"%PDF")):
        link = client.post(f"/api/documents/{doc_id}/download-link?format={fmt}",
                           headers=headers).json()["url"]
        r = client.get(link, headers=headers)
        assert r.status_code == 200, r.text
        assert len(r.content) > 200
        assert r.content[:len(magic)] == magic
        if fmt == "docx":
            doc = DocxDocument(io.BytesIO(r.content))
            assert any(p.text.strip() for p in doc.paragraphs)
        else:
            reader = PdfReader(io.BytesIO(r.content))
            assert len(reader.pages) >= 1
            assert reader.pages[0].extract_text()


def test_patch_creates_new_version(client, user_headers):
    headers, _ = user_headers
    # H3: a patch WITH answers mints a new version and counts against
    # the monthly docs limit, so a free user (1 doc/month) cannot patch
    # after creating one document. Upgrade to pro for this flow.
    assert client.post("/api/billing/subscribe",
                       json={"tariff": "pro"}, headers=headers).status_code == 200
    slug, answers = _fill(client, headers)
    doc_id = client.post("/api/documents",
                         json={"template_slug": slug, "answers": answers},
                         headers=headers).json()["id"]
    answers2 = dict(answers)
    r = client.patch(f"/api/documents/{doc_id}",
                     json={"answers": answers2}, headers=headers)
    assert r.status_code == 200
    assert r.json()["current_version"] == 2
    r = client.get(f"/api/documents/{doc_id}", headers=headers)
    assert len(r.json()["versions"]) == 2


def test_validation_errors(client, user_headers):
    headers, _ = user_headers
    slug, answers = _fill(client, headers)
    # empty required answers -> 422
    r = client.post("/api/documents",
                    json={"template_slug": slug, "answers": {}},
                    headers=headers)
    assert r.status_code == 422
    # bad INN in a template that has an inn field
    templates = client.get("/api/templates", headers=headers).json()
    inn_tpl = next((t for t in templates
                    if any(f.get("validation") == "inn" for f in t["fields"])),
                   None)
    if inn_tpl:
        bad = {}
        for f in inn_tpl["fields"]:
            if f.get("validation") == "inn":
                bad[f["key"]] = "123"
            elif f["required"]:
                bad[f["key"]] = "27.11.2026" if f["type"] == "date" else "Тест"
        r = client.post("/api/documents",
                        json={"template_slug": inn_tpl["slug"], "answers": bad},
                        headers=headers)
        assert r.status_code == 422


def test_trash_restore_duplicate(client, user_headers):
    headers, _ = user_headers
    # H3: a duplicate is a new document and counts against the monthly
    # docs limit — a free user (1 doc/month) gets 402 after creating
    # one document. Upgrade to pro for this flow.
    assert client.post("/api/billing/subscribe",
                       json={"tariff": "pro"}, headers=headers).status_code == 200
    slug, answers = _fill(client, headers)
    doc_id = client.post("/api/documents",
                         json={"template_slug": slug, "answers": answers},
                         headers=headers).json()["id"]
    assert client.delete(f"/api/documents/{doc_id}", headers=headers).status_code == 200
    trash = client.get("/api/documents?status=trash", headers=headers).json()
    assert any(d["id"] == doc_id for d in trash)
    assert client.post(f"/api/documents/{doc_id}/restore",
                       headers=headers).status_code == 200
    r = client.post(f"/api/documents/{doc_id}/duplicate", headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] != doc_id
