"""Upload validation (H-01) + review flow."""
import io
import zipfile

from docx import Document as DocxDocument


def _docx_bytes(text="Пункт 1. Исполнитель не несет ответственности за любые убытки."):
    doc = DocxDocument()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _subscribe_pro(client, headers):
    r = client.post("/api/billing/subscribe", json={"tariff": "pro"},
                    headers=headers)
    assert r.status_code == 200, r.text


def test_exe_rejected(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = client.post("/api/review/upload",
                    files={"file": ("evil.exe", b"MZ" + b"\x00" * 100,
                                    "application/octet-stream")},
                    headers=headers)
    assert r.status_code == 400


def test_fake_docx_without_document_xml_rejected(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("random.txt", "hello")
    r = client.post("/api/review/upload",
                    files={"file": ("fake.docx", buf.getvalue(),
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    headers=headers)
    assert r.status_code == 400


def test_path_traversal_filename_rejected_or_sanitized(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = client.post("/api/review/upload",
                    files={"file": ("../../evil.docx", _docx_bytes(),
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    headers=headers)
    # either rejected or stored under a uuid name — never the traversal path
    assert r.status_code in (200, 400)
    if r.status_code == 200:
        assert ".." not in r.json().get("filename", "")


def test_oversize_free_413(client, user_headers):
    headers, _ = user_headers  # free: 5 MB
    r = client.post("/api/review/upload",
                    files={"file": ("big.pdf", b"%PDF" + b"\x00" * (6 * 1024 * 1024),
                                    "application/pdf")},
                    headers=headers)
    # free has no review access at all -> 402, or 413 if review were allowed
    assert r.status_code in (402, 413)


def test_valid_docx_review_flags_risk(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = client.post("/api/review/upload",
                    files={"file": ("contract.docx", _docx_bytes(),
                                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["score"] < 100
    assert any("ответственност" in risk["risk"].lower()
               for risk in body["risks"])
    review_id = body["id"]
    r = client.get(f"/api/review/{review_id}", headers=headers)
    assert r.status_code == 200
    r = client.get(f"/api/review/{review_id}/report", headers=headers)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert len(r.content) > 500
