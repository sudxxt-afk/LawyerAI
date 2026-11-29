"""Contract review (plan 10): upload DOCX/PDF, extract text, split by
clauses, flag risks with cited norms, export report PDF.

Clause-diff (idea 11): the report also compares the upload against a
reference template and lists template clauses missing from the text —
see app/clause_diff.py. The reference template is either the explicit
``template_slug`` form field or the best auto-detected template; an
unknown slug falls back to auto-detection (never a 400) and the
fallback is recorded in the report.
"""
import json
import os
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..clause_diff import no_template_diff, resolve_clause_diff
from ..contracts import GENERATED_DIR, build_report_pdf
from ..db import get_db
from ..deps import get_current_user
from ..models import Review, Template, User
from ..tariffs import get_tariff
from ..uploads import MAX_PAGES

router = APIRouter(tags=["review"])

# Risk patterns: (regex, risk text, level, norm act, norm article, suggestion)
RISK_RULES = [
    (r"не\s+нес[её]т\s+ответственност", "Исполнитель полностью снимает с себя ответственность",
     "high", "Гражданский кодекс РФ", "401",
     "Ограничьте освобождение от ответственности случаями форс-мажора."),
    (r"односторонн\w*\s+измен", "Одностороннее изменение условий договора",
     "high", "Гражданский кодекс РФ", "310",
     "Односторонний отказ от исполнения обязательства не допускается, кроме случаев, предусмотренных законом или договором."),
    (r"неустойка\s+0[,.]?0?\s*%", "Нулевая или символическая неустойка",
     "medium", "Гражданский кодекс РФ", "330",
     "Установите неустойку, соразмерную последствиям нарушения."),
    (r"штраф\s+\d+\s*%", "Штраф в процентах без верхнего предела",
     "medium", "Гражданский кодекс РФ", "333",
     "Ограничьте неустойку предельной суммой; суд вправе снизить явно несоразмерную неустойку."),
    (r"без\s+права\s+на\s+возврат|возврат\w*\s+не\s+подлежит", "Запрет на возврат / расторжение",
     "high", "Закон РФ «О защите прав потребителей»", "32",
     "Потребитель вправе отказаться от исполнения договора в любое время при условии оплаты фактически понесённых расходов."),
    (r"расторжени\w*\s+в\s+одностороннем\s+порядке\s+без\s+уведомления",
     "Расторжение без уведомления второй стороны", "high",
     "Гражданский кодекс РФ", "450.1",
     "Предусмотрите письменное уведомление за разумный срок до расторжения."),
    (r"срок\s+действия\s+не\s+установлен|бессрочн", "Не определён срок действия договора",
     "low", "Гражданский кодекс РФ", "421",
     "Укажите срок действия договора и порядок его продления."),
    (r"оплата\s+в\s+течение\s+\d+\s+дн\w*\s+после", "Отсрочка оплаты без обеспечения",
     "low", "Гражданский кодекс РФ", "309",
     "Добавьте обеспечение исполнения (аванс, неустойка, поручительство)."),
    (r"подсудность.*(по\s+месту\s+нахождения\s+исполнителя|арбитражный\s+суд)",
     "Подсудность по месту нахождения исполнителя", "medium",
     "Гражданский процессуальный кодекс РФ", "29",
     "Проверьте, не лишает ли условие потребителя права на иск по месту жительства."),
    (r"испытательный\s+срок\s+\d+\s*мес", "Испытательный срок в договоре",
     "low", "Трудовой кодекс РФ", "70",
     "Испытание при приёме на работу устанавливается по соглашению сторон и не может превышать установленный законом срок."),
]


def extract_text(filename: str, data: bytes, ext: str | None = None) -> str:
    """Extract text by the VALIDATED type (magic bytes), not the
    extension: a PDF named .docx used to 500 (review LOW) because the
    magic-byte check said «pdf» while extraction trusted the name.
    `ext` is the value validate_upload() returned; without it the
    extension is used as before.
    """
    lower = filename.lower()
    kind = ext or ("docx" if lower.endswith(".docx")
                   else "pdf" if lower.endswith(".pdf")
                   else "txt" if lower.endswith(".txt") else None)
    if kind == "docx":
        from docx import Document as DocxDocument
        import io
        doc = DocxDocument(io.BytesIO(data))
        return "\n".join(p.text for p in doc.paragraphs)
    if kind == "pdf":
        from pypdf import PdfReader
        import io
        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > MAX_PAGES:
            raise HTTPException(
                400, f"Документ превышает лимит {MAX_PAGES} страниц")
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    if kind == "txt":
        return data.decode("utf-8", errors="ignore")
    raise HTTPException(400, "Поддерживаются только DOCX, PDF и TXT")


def split_clauses(text: str) -> list:
    parts = re.split(r"\n\s*(?=\d+[\.\)]\s)", text)
    clauses = [p.strip() for p in parts if len(p.strip()) > 20]
    return clauses or ([text] if text.strip() else [])


def analyze(text: str) -> tuple:
    clauses = split_clauses(text)
    risks = []
    for clause in clauses:
        for pattern, risk, level, act, article, suggestion in RISK_RULES:
            if re.search(pattern, clause, re.IGNORECASE):
                norm = {"act": act, "article": article}
                # only cite norms that exist in KB when possible
                risks.append({"clause": clause[:200], "risk": risk,
                              "level": level, "norm": norm,
                              "suggestion": suggestion})
                break
    score = max(0, 100 - sum({"high": 25, "medium": 12, "low": 5}[r["level"]]
                             for r in risks))
    return score, risks


def _load_template(db: Session, slug: str):
    """Full template dict for a slug, or None (unknown / unpublished)."""
    row = db.query(Template).filter_by(slug=slug, published=True).first()
    if not row:
        return None
    try:
        schema = json.loads(row.schema_json or "{}")
    except ValueError:
        return None
    if not isinstance(schema, dict):
        return None
    schema.setdefault("slug", row.slug)
    schema.setdefault("title", row.title)
    return schema


def _template_summaries(db: Session) -> list:
    """Light catalogue rows for auto-detection: slug/title/category only.

    The full schema of every template is never loaded here — only the
    top candidates from this cheap stage get their full text scored
    (see clause_diff.detect_template).
    """
    return [{"slug": t.slug, "title": t.title, "category": t.category}
            for t in db.query(Template).filter_by(published=True).all()]


def _clause_diff_for(db: Session, text: str, template_slug: str | None) -> dict:
    return resolve_clause_diff(
        text, template_slug,
        summaries=_template_summaries(db),
        load_template=lambda slug: _load_template(db, slug))


@router.post("/review/upload")
async def upload_review(request: Request, file: UploadFile = File(...),
                        template_slug: str | None = Form(None),
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    from ..uploads import MAX_PAGES, check_text_limits, validate_upload

    tariff = get_tariff(user.tariff, db)
    if not tariff.get("review"):
        raise HTTPException(402, "Проверка договора доступна на тарифе «Профи» и выше")
    max_bytes = tariff["max_file_mb"] * 1024 * 1024
    # H-NEW-1: never read the whole upload into memory before checking
    # its size. Reject by Content-Length first, then read in 1 MB chunks
    # with a running total and abort at 413 as soon as the limit is hit.
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(413, "Файл превышает лимит тарифа")
        except ValueError:
            pass
    chunks = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(413, "Файл превышает лимит тарифа")
        chunks.append(chunk)
    data = b"".join(chunks)
    # H-01: magic bytes, not the extension; size by tariff; the DOCX
    # decompression bound is enforced inside validate_upload (M-S5).
    # M-S5: the upload is parsed from memory only — the old code wrote
    # every file to backend/uploads/ and never read it back, leaking
    # one file per review (orphans on failed validations too).
    ext = validate_upload(file.filename, data, max_bytes)
    # Page limit before text extraction (M-S5): for PDFs the reader
    # counts pages before any text is pulled out; extract_text enforces
    # the same limit, so a >200-page file is rejected before parsing.
    pages = 0
    if ext == "pdf":
        from pypdf import PdfReader
        import io
        pages = len(PdfReader(io.BytesIO(data)).pages)
        if pages > MAX_PAGES:
            raise HTTPException(
                400, f"Документ превышает лимит {MAX_PAGES} страниц")
    text = extract_text(file.filename, data, ext=ext)
    check_text_limits(text, pages)
    if not text.strip():
        raise HTTPException(400, "Не удалось извлечь текст из файла")
    score, risks = analyze(text)
    clause_diff = _clause_diff_for(db, text, template_slug)
    review = Review(user_id=user.id, filename=os.path.basename(file.filename or "document"),
                    text=text[:20000],
                    score=score, risks_json=json.dumps(risks, ensure_ascii=False),
                    clause_diff_json=json.dumps(clause_diff, ensure_ascii=False),
                    template_slug=template_slug or "")
    db.add(review)
    db.commit()
    db.refresh(review)
    return {"id": review.id, "filename": review.filename, "score": score,
            "risks": risks, "clause_diff": clause_diff}


@router.get("/review/{review_id}")
def get_review(review_id: int, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    r = db.query(Review).filter_by(id=review_id, user_id=user.id).first()
    if not r:
        raise HTTPException(404, "Проверка не найдена")
    try:
        clause_diff = json.loads(r.clause_diff_json or "{}")
    except ValueError:
        clause_diff = {}
    if not clause_diff:
        # Review created before clause-diff: recompute from the stored
        # text so old reports get the section too. The ORIGINAL explicit
        # slug is reused (stored on upload), not dropped to auto-detect,
        # and the recomputed section is PERSISTED, so it is computed
        # once instead of on every GET (review LOW, 2026-11-29).
        try:
            clause_diff = _clause_diff_for(db, r.text or "",
                                           r.template_slug or None)
        except Exception:
            clause_diff = no_template_diff()
        try:
            r.clause_diff_json = json.dumps(clause_diff,
                                            ensure_ascii=False)
            db.commit()
        except Exception:
            db.rollback()
    return {"id": r.id, "filename": r.filename, "score": r.score,
            "risks": json.loads(r.risks_json or "[]"),
            "clause_diff": clause_diff,
            "created_at": r.created_at.isoformat() if r.created_at else None}


@router.get("/review/{review_id}/report")
def review_report(review_id: int, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    r = db.query(Review).filter_by(id=review_id, user_id=user.id).first()
    if not r:
        raise HTTPException(404, "Проверка не найдена")
    path = os.path.join(GENERATED_DIR, f"review_{r.id}.pdf")
    build_report_pdf(r.filename, r.score, json.loads(r.risks_json or "[]"), path)
    return FileResponse(path, media_type="application/pdf",
                        filename=f"review_{r.id}.pdf")
