"""Backend-correctness fixes (code review 2026-11-29, Worker B).

Covers the findings whose natural home is no single existing test
file: H7 (clause conditions on raw answers), H10 (rate reason),
M-S1 (message size cap), M-A3 (settings deep merge + validation),
M-A6 (no persist before success + idempotency), M-C4 (retrieval
degradation flag), M-C5 (quote splitter), M-C6 (RAG fail fast),
M-S5 (review upload), M-S9 (HyDE/title accounting), and the LOWs
(num2words negatives, validate_sum scientific notation, format_date_ru
slashed dates, lemma-cache bound, deadlines kind matching, review GET
recompute).
"""
import io
import json
import os
import zipfile

import pytest
from conftest import make_chat
from test_clause_diff import CONTRACT_NO_DEPOSIT, _subscribe_pro

from app.contracts import condition_met, format_date_ru, render_template
from app.db import SessionLocal
from app.llm import _relevant_quote
from app.models import Review
from app.num2words_ru import number_to_words, sum_to_words
from app.validation import validate_passport, validate_sum


# --- H7: conditions on RAW answers, rendering on DISPLAY answers --------


def _h7_template():
    return {
        "title": "Договор {regime}",
        "fields": [
            {"key": "regime", "type": "select",
             "options": [{"value": "separate",
                          "label": "раздельный режим собственности"},
                         {"value": "joint",
                          "label": "совместный режим собственности"}]},
            {"key": "has_car", "type": "checkbox", "label": "Есть авто"},
        ],
        "clauses": [
            {"id": "a", "title": "Всегда",
             "text": "Общий пункт. Режим: {regime}. Авто: {has_car}."},
            {"id": "b", "title": "Только раздельный",
             "text": "Пункт раздельного режима.",
             "condition": "regime==separate"},
            {"id": "c", "title": "Только совместный",
             "text": "Пункт совместного режима.",
             "condition": "regime==joint"},
            {"id": "d", "title": "Только с авто",
             "text": "Пункт про авто.", "condition": "has_car"},
            {"id": "e", "title": "Только без авто",
             "text": "Пункт без авто.", "condition": "has_car!=true"},
        ],
    }


def test_h7_select_condition_fires_on_raw_code():
    """H7: clause condition="regime==separate" with answers
    {"regime": "separate"} was OMITTED — the display mapping turned
    the code into its label before the condition ran."""
    out = render_template(_h7_template(), {"regime": "separate"})
    titles = [t for t, _ in out["body"]]
    assert "Только раздельный" in titles
    assert "Только совместный" not in titles
    # Rendering still uses the label, not the code.
    assert "раздельный режим собственности" in out["body"][0][1]
    assert "separate" not in out["body"][0][1]


def test_h7_checkbox_bare_condition_false_when_unchecked():
    """H7: clause condition="has_car" with {"has_car": False} — and
    with the string "false" — was INCLUDED in both cases, because
    bool("нет") is True after the display mapping."""
    for raw in (False, "false", "нет", "0", ""):
        out = render_template(_h7_template(),
                              {"regime": "joint", "has_car": raw})
        titles = [t for t, _ in out["body"]]
        assert "Только с авто" not in titles, raw
        assert "Только без авто" in titles, raw
    out = render_template(_h7_template(),
                          {"regime": "joint", "has_car": True})
    titles = [t for t, _ in out["body"]]
    assert "Только с авто" in titles
    assert "Только без авто" not in titles
    assert "Авто: да." in out["body"][0][1]


def test_h7_condition_met_bool_forms():
    assert condition_met("flag==да", {"flag": True}) is True
    assert condition_met("flag==да", {"flag": False}) is False
    assert condition_met("flag", {"flag": "false"}) is False
    assert condition_met("flag", {"flag": "да"}) is True


# --- LOW: format_date_ru slashed dates -----------------------------------


def test_format_date_ru_unambiguous_slash():
    # First component > 12 can only be a day: DD/MM.
    assert format_date_ru("25/11/2026") == "25 ноября 2026 г."


def test_format_date_ru_ambiguous_slash_returned_as_is():
    """LOW: «11/12/2026» was read as 11 December; it may be MM/DD.
    An ambiguous slashed date is returned as-is — never bake a
    guessed day/month into a contract."""
    assert format_date_ru("11/12/2026") == "11/12/2026"
    assert format_date_ru("12/11/2026") == "12/11/2026"


# --- LOW: num2words_ru negatives and >= 10^15 ----------------------------


def test_sum_to_words_negative():
    """LOW: -5.50 used to render «…девятьсот пятьдесят копеек» —
    kopecks −50 indexed _HUNDREDS from the end."""
    assert sum_to_words(-5.50) == "Минус пять рублей пятьдесят копеек"
    assert sum_to_words(-1.01) == "Минус один рубль одна копейка"
    assert sum_to_words("-0.50") == "Минус ноль рублей пятьдесят копеек"


def test_sum_to_words_huge_raises():
    """LOW: >= 10^15 used to crash (IndexError) or silently drop the
    top triad (10^15 rendered as «один триллион»)."""
    with pytest.raises(ValueError):
        sum_to_words(10 ** 15)
    with pytest.raises(ValueError):
        number_to_words(10 ** 15)
    with pytest.raises(ValueError):
        sum_to_words("999999999999999999.99")
    # Just under the cap still works (string, not float: the float
    # 999999999999999.99 rounds to exactly 10^15 and must be refused).
    assert sum_to_words("999999999999999.99").startswith(
        "Девятьсот девяносто девять триллионов")


def test_sum_to_words_non_finite_raises():
    with pytest.raises(ValueError):
        sum_to_words("NaN")


# --- LOW: validate_sum scientific notation; M-C7 passport ----------------


def test_validate_sum_rejects_scientific_notation():
    """LOW: validate_sum("1e3") was True — a sum in a contract must
    be written out plainly."""
    assert validate_sum("1e3") is False
    assert validate_sum("1E+3") is False
    assert validate_sum("1000") is True
    assert validate_sum("1000.50") is True
    assert validate_sum(1000) is True


def test_validate_passport_exactly_ten_digits():
    """M-C7: 13 digits used to pass (>= 10); exactly 10 is required."""
    assert validate_passport("1234 567890") is True
    assert validate_passport("1234567890") is True
    assert validate_passport("серия 1234 № 567890") is True
    assert validate_passport("1234 567890123") is False  # 13 digits
    assert validate_passport("1234 56789") is False  # 9 digits
    assert validate_passport("1234 567890 выдан ОВД") is True


# --- M-C5: _relevant_quote must not split after "ст." ---------------------


def test_relevant_quote_keeps_article_reference_whole():
    """M-C5: the old splitter cut after «ст.», dropping the middle
    sentence and leaving «Согласно ст. Размер выплаты…»."""
    text = ("Согласно ст. 81 ТК РФ трудовой договор может быть "
            "расторгнут работодателем. Размер выплаты не может "
            "превышать средний заработок.")
    quote = _relevant_quote(text, 200)
    assert "ст. 81" in quote
    assert "может быть расторгнут работодателем" in quote
    assert "не может превышать средний заработок" in quote


def test_relevant_quote_other_abbreviations():
    text = ("См. п. 5 ч. 2 договора. Сумма в 2026 г. составила "
            "100 руб. Далее следует обычный текст.")
    quote = _relevant_quote(text, 200)
    assert quote.startswith("См. п. 5 ч. 2 договора.")


# --- H10: rate endpoint ---------------------------------------------------


def _rated_message(client, headers):
    chat_id = make_chat(client, headers, "general")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    return chat_id, r.json()["id"]


def test_rate_null_reason_is_200_not_500(client, user_headers):
    """H10: {"rating": 1, "reason": null} used to 500 (None[:500]).
    Explicit null is the natural way to clear a reason when
    un-rating with rating: null."""
    headers, _ = user_headers
    chat_id, mid = _rated_message(client, headers)
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": 1, "reason": None}, headers=headers)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": None, "reason": None}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["rating"] is None


def test_rate_non_string_reason_is_200_or_422_not_500(client, user_headers):
    """H10: reason 123 / {} must never 500. Pydantic v2 does not coerce
    int -> str, so a non-string reason is a 422 — that is the
    validated-model behaviour H10 asked for, not a crash."""
    headers, _ = user_headers
    chat_id, mid = _rated_message(client, headers)
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": 1, "reason": 123}, headers=headers)
    assert r.status_code == 422, r.text
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": 1, "reason": {"a": 1}}, headers=headers)
    assert r.status_code == 422, r.text
    r = client.post(f"/api/chats/{chat_id}/messages/{mid}/rate",
                    json={"rating": 2, "reason": "x"}, headers=headers)
    assert r.status_code == 400, r.text


# --- M-S1: message size cap ----------------------------------------------


def test_message_too_long_is_422(client, user_headers):
    """M-S1: a multi-MB message used to sail through to RAG + HyDE +
    the LLM. 20000 chars is the cap."""
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "x" * 20001, "stream": False},
                    headers=headers)
    assert r.status_code == 422, r.text
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "x" * 20000, "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text


# --- M-A3: settings validation + deep merge ------------------------------


def test_put_settings_non_dict_section_is_422(client, user_headers):
    """M-A3: {"profile": "name"} used to 500 (TypeError)."""
    headers, _ = user_headers
    r = client.put("/api/settings", json={"profile": "name"},
                   headers=headers)
    assert r.status_code == 422, r.text
    r = client.put("/api/settings", json={"chats": "quick"},
                   headers=headers)
    assert r.status_code == 422, r.text


def test_put_settings_deep_merges_and_matches_get(client, user_headers):
    """M-A3: a partial section update used to REPLACE the whole
    section, while GET deep-merged defaults — GET and PUT disagreed
    about the effective settings. PUT now deep-merges and returns
    the same shape GET returns."""
    headers, _ = user_headers
    r = client.put("/api/settings",
                   json={"chats": {"search_depth": "quick"}},
                   headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chats"]["search_depth"] == "quick"
    # The rest of the chats section survived the partial update.
    assert body["chats"]["lawyer_style"] == "simple"
    assert body["chats"]["auto_title"] is True
    got = client.get("/api/settings", headers=headers).json()
    assert got == body


def test_put_admin_settings_deep_merges(client, admin_headers):
    """M-A3 (admin side): a partial system update must not wipe the
    other system keys."""
    r = client.put("/api/settings/admin",
                   json={"system": {"maintenance": False}},
                   headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["system"]["maintenance"] is False
    assert r.json()["system"]["registration_open"] is True


# --- M-A6: no persist before success + idempotency ------------------------


def test_llm_503_leaves_no_orphan_message(client, user_headers, monkeypatch):
    """M-A6: with a key configured and the upstream down, the old
    code committed the user message and then 503'd, leaving an
    orphan with no reply. Now nothing is persisted."""
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    monkeypatch.setattr("app.llm.API_KEY", "sk-test-key")
    monkeypatch.setattr(
        "app.llm.chat_complete",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "привет", "stream": False},
                    headers=headers)
    assert r.status_code == 503, r.text
    r = client.get(f"/api/chats/{chat_id}/messages", headers=headers)
    assert r.json()["messages"] == []


def test_idempotent_retry_replays_saved_reply(client, user_headers):
    """M-A6: a retry with the same client_msg_id (e.g. after a lost
    response) replays the saved assistant reply instead of posting
    a second copy of the user message."""
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "general")
    payload = {"content": "привет", "stream": False,
               "client_msg_id": "key-123"}
    r1 = client.post(f"/api/chats/{chat_id}/messages", json=payload,
                     headers=headers)
    assert r1.status_code == 200, r1.text
    r2 = client.post(f"/api/chats/{chat_id}/messages", json=payload,
                     headers=headers)
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == r1.json()["id"]
    assert r2.json()["content"] == r1.json()["content"]
    msgs = client.get(f"/api/chats/{chat_id}/messages",
                      headers=headers).json()["messages"]
    assert len(msgs) == 2  # one user + one assistant message
    assert sum(1 for m in msgs if m["role"] == "user") == 1


# --- M-C4: retrieval degradation flag -------------------------------------


def test_lawyer_answer_carries_retrieval_flag(client, user_headers):
    """M-C4: the lawyer answer returns retrieval_mode/degraded so the
    UI can show when the answer came from TF-IDF only."""
    headers, _ = user_headers
    chat_id = make_chat(client, headers, "lawyer")
    r = client.post(f"/api/chats/{chat_id}/messages",
                    json={"content": "ЖК ст 155", "stream": False},
                    headers=headers)
    assert r.status_code == 200, r.text
    retrieval = r.json()["retrieval"]
    assert retrieval["mode"] in ("hybrid", "hybrid_no_rerank", "tfidf",
                                 "unavailable")
    assert isinstance(retrieval["degraded"], bool)
    assert retrieval["degraded"] is (retrieval["mode"] in
                                     ("tfidf", "unavailable"))
    assert set(retrieval) >= {"mode", "degraded", "embeddings",
                              "reranker", "hyde"}


def test_rag_tfidf_fallback_is_flagged_degraded(monkeypatch):
    """M-C4 (unit): with embeddings unavailable, search() reports
    mode tfidf / degraded True."""
    from app.rag import KnowledgeBase

    chunks = [{"id": "a", "act": "Трудовой кодекс РФ", "article": "81",
               "part": "", "text": "увольнение работника", "tags": []}]
    kb = KnowledgeBase(chunks, use_embeddings=False)
    assert kb.search("увольнение работника", top_k=1)
    assert kb.last_retrieval["mode"] == "tfidf"
    assert kb.last_retrieval["degraded"] is True


def test_corrupt_kb_file_is_logged_not_silent(monkeypatch, tmp_path, caplog):
    """M-C4: a corrupt data/knowledge/*.json used to drop its chunks
    with no log call at all."""
    import logging

    import app.rag as rag

    good = tmp_path / "good.json"
    good.write_text(json.dumps([{"id": "a", "act": "ТК", "article": "1",
                                 "text": "текст", "tags": []}]),
                    encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", str(tmp_path))
    with caplog.at_level(logging.WARNING, logger="app.rag"):
        chunks = rag._load_chunks_from_files()
    assert len(chunks) == 1
    assert any("bad.json" in rec.message
               for rec in caplog.records), caplog.text


# --- M-C6: RAG retry is bounded -------------------------------------------


def test_lawyer_answer_does_not_rerun_failed_rag(monkeypatch, user_headers):
    """M-C6: when kb.search raises (or times out), the old code ran
    it AGAIN synchronously with no bound. Now it is called exactly
    once and the answer is built without local sources, flagged
    degraded."""
    from app.rag import KnowledgeBase
    from app.routers import chats as chats_mod

    calls = []

    def _boom(query, top_k=5):
        calls.append(query)
        raise RuntimeError("search exploded")

    kb = KnowledgeBase(chunks=[
        {"id": "a", "act": "Трудовой кодекс РФ", "article": "81",
         "part": "", "text": "увольнение работника", "tags": []}],
        use_embeddings=False)
    monkeypatch.setattr(kb, "search", _boom)
    headers, email = user_headers
    # A bare user object is enough: _lawyer_answer only reads the
    # tariff and the settings dict (via db=None-safe paths).
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        answer, _sources, _usage, _cost, _meta, retrieval = (
            chats_mod._lawyer_answer("увольнение", kb, user, "quick",
                                     db=db))
    finally:
        db.close()
    assert len(calls) == 1
    assert retrieval["mode"] == "unavailable"
    assert retrieval["degraded"] is True
    assert "поиск по базе знаний временно недоступен" in answer


# --- M-S9: HyDE + title calls are counted ---------------------------------


def test_hyde_usage_is_recorded_on_kb(monkeypatch):
    """M-S9: a HyDE draft is a real cheap-model call — its usage must
    be visible on the KB for the chats router to add it to the
    answer's tokens/cost."""
    import app.rag as rag
    from app.rag import KnowledgeBase

    usage = {"prompt_tokens": 40, "completion_tokens": 60,
             "total_tokens": 100}
    monkeypatch.setattr(rag, "hyde_available", lambda: True)
    monkeypatch.setattr(rag, "_generate_hyde_draft",
                        lambda q: ("Гипотетический ответ.", usage))
    kb = KnowledgeBase(chunks=[
        {"id": "a", "act": "ТК", "article": "1", "text": "текст",
         "tags": []}], use_embeddings=True)
    monkeypatch.setattr(kb, "_embedding_ranked", lambda q, n: [0])
    assert kb._hyde_ranked("вопрос") == [0]
    assert kb.last_hyde_usage is not None
    assert kb.last_hyde_usage["total_tokens"] == 100
    assert kb.last_hyde_usage["cost_usd"] > 0


def test_auto_title_returns_usage_and_cost(monkeypatch):
    """M-S9: _auto_title is a real cheap-model call — it returns its
    usage and cost now instead of hiding behind one bump."""
    import app.llm as llm
    from app.routers.chats import _auto_title

    monkeypatch.setattr(llm, "API_KEY", "sk-test-key")
    monkeypatch.setattr(
        llm, "chat_complete",
        lambda *a, **k: ("Заголовок диалога",
                         {"prompt_tokens": 10, "completion_tokens": 5,
                          "total_tokens": 15}))
    title, usage, cost = _auto_title(
        None, None, "Что делать при задержке зарплаты?",
        {"chats": {"auto_title": True}}, "Новый диалог")
    assert title == "Заголовок диалога"
    assert usage["total_tokens"] == 15
    assert cost > 0


# --- LOW: lemma cache bound ------------------------------------------------


def test_lemma_cache_is_bounded(monkeypatch):
    """LOW: _lemma_cache was an unbounded process-global dict. At the
    cap it is dropped whole (lemmas recompute on demand)."""
    import app.rag as rag

    monkeypatch.setattr(rag, "_LEMMA_CACHE_MAX", 3)
    rag._lemma_cache.clear()
    try:
        rag._lemma_cache.update({"a": "a", "b": "b", "c": "c"})
        rag.lemmatize("невиданноеслово")
        assert len(rag._lemma_cache) <= 3
    finally:
        rag._lemma_cache.clear()


# --- LOW: deadlines kind matching ------------------------------------------


def test_deadlines_kind_case_insensitive_and_stripped(client):
    """LOW: "APPEAL-CIVIL" used to 422 while " appeal-civil " worked."""
    for kind in ("APPEAL-CIVIL", " appeal-civil ", "Appeal-Civil"):
        r = client.post("/api/deadlines/calculate", json={
            "kind": kind, "event_date": "2026-01-15"})
        assert r.status_code == 200, (kind, r.text)
        assert r.json()["kind"] == "appeal-civil"


# --- M-S5: review upload ---------------------------------------------------


def _uploads_snapshot():
    from app.uploads import UPLOAD_DIR

    return set(os.listdir(UPLOAD_DIR)) if os.path.isdir(UPLOAD_DIR) else set()


def test_review_upload_writes_no_file_to_disk(client, user_headers):
    """M-S5: the upload used to be written to backend/uploads/ and
    never read again — one leaked file per review, orphans on failed
    validations too. Now it is parsed from memory only."""
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    before = _uploads_snapshot()
    files = {"file": ("contract.txt",
                      "Договор аренды помещения.".encode("utf-8"),
                      "text/plain")}
    r = client.post("/api/review/upload", files=files, headers=headers)
    assert r.status_code == 200, r.text
    assert _uploads_snapshot() == before


def test_review_pdf_named_docx_parses_by_magic_bytes(client, user_headers):
    """LOW: a PDF named .docx used to 500 — the magic-byte check said
    «pdf» while extraction trusted the extension. Extraction now uses
    the validated type."""
    from pypdf import PdfWriter

    headers, _ = user_headers
    _subscribe_pro(client, headers)
    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.write(buf)
    files = {"file": ("contract.docx", buf.getvalue(),
                      "application/octet-stream")}
    r = client.post("/api/review/upload", files=files, headers=headers)
    assert r.status_code == 400, r.text  # no extractable text, not a 500
    assert "Не удалось извлечь текст" in r.text


def test_review_rejects_over_page_limit_before_parsing(client, user_headers):
    """M-S5: the page limit was checked only after the whole PDF was
    parsed into memory. A 201-page file is rejected up front."""
    from pypdf import PdfWriter

    headers, _ = user_headers
    _subscribe_pro(client, headers)
    buf = io.BytesIO()
    w = PdfWriter()
    for _ in range(201):
        w.add_blank_page(200, 200)
    w.write(buf)
    files = {"file": ("big.pdf", buf.getvalue(), "application/pdf")}
    r = client.post("/api/review/upload", files=files, headers=headers)
    assert r.status_code == 400, r.text
    assert "200 страниц" in r.text


def test_review_rejects_docx_zip_bomb(client, user_headers):
    """M-S5: DOCX decompression is bounded — a tiny zip expanding to
    >50 MB of XML is rejected before python-docx parses it."""
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml",
                   "<w:document>" + "x" * 100 + "</w:document>")
        z.writestr("word/huge.xml", "x" * 60_000_000)
    files = {"file": ("bomb.docx", buf.getvalue(),
                      "application/octet-stream")}
    r = client.post("/api/review/upload", files=files, headers=headers)
    assert r.status_code == 400, r.text
    assert "лимит распаковки" in r.text


# --- LOW: review GET recompute ----------------------------------------------


def test_review_get_recomputes_and_persists_with_explicit_slug(
        client, user_headers):
    """LOW: pre-clause-diff reviews recomputed clause-diff on EVERY
    GET with template_slug=None, dropping the original explicit slug
    and never persisting the result. Now the stored slug is reused
    and the recomputed section is persisted."""
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    files = {"file": ("contract.txt", CONTRACT_NO_DEPOSIT.encode("utf-8"),
                      "text/plain")}
    r = client.post("/api/review/upload", files=files,
                    data={"template_slug": "rent-nonresidential"},
                    headers=headers)
    assert r.status_code == 200, r.text
    review_id = r.json()["id"]
    # Simulate a pre-clause-diff review: wipe the section, keep the slug.
    db = SessionLocal()
    try:
        row = db.get(Review, review_id)
        row.clause_diff_json = "{}"
        db.commit()
        assert row.template_slug == "rent-nonresidential"
    finally:
        db.close()
    r = client.get(f"/api/review/{review_id}", headers=headers)
    assert r.status_code == 200, r.text
    section = r.json()["clause_diff"]
    assert section["matched_by"] == "explicit"  # slug preserved, not auto
    assert section["template"]["slug"] == "rent-nonresidential"
    assert any(m["clause_id"] == "deposit" for m in section["missing"])
    # Persisted: the row now carries the section, and a second GET
    # returns the same without recomputing.
    db = SessionLocal()
    try:
        row = db.get(Review, review_id)
        assert json.loads(row.clause_diff_json)["template"]["slug"] == \
            "rent-nonresidential"
    finally:
        db.close()
    r2 = client.get(f"/api/review/{review_id}", headers=headers)
    assert r2.json()["clause_diff"] == section


# --- Coordinator follow-up: gosposhlina kind case-insensitive + raw NaN ---

def test_gosposhlina_kind_case_insensitive_and_stripped(client):
    # " DIVORCE " must behave exactly like "divorce" (same as deadlines).
    for raw in ("divorce", "DIVORCE", " Divorce ", "dIvOrCe"):
        r = client.post("/api/gosposhlina/calculate", json={"kind": raw})
        assert r.status_code == 200, (raw, r.text)
        assert r.json()["fee"] == 5000


def test_raw_nan_literal_in_json_body_is_422_not_500(client):
    # A literal NaN in the JSON body used to 500: Pydantic's
    # finite_number error carries Decimal('NaN') in ctx, which
    # Starlette's default encoder cannot serialize. The main.py
    # RequestValidationError handler must sanitize it to a clean 422.
    r = client.post(
        "/api/interest-395/calculate",
        content='{"amount": NaN, "start_date": "2026-01-01", '
                '"end_date": "2026-01-31"}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422, r.text
    assert "amount" in r.text
