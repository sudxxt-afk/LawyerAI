"""Documents: create from template, versions, download DOCX/PDF, trash."""
import json
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..contracts import GENERATED_DIR, build_docx, build_pdf, render_template, _select_options
from ..db import get_db
from ..deps import check_and_bump, get_current_user
from ..document_search import search_documents, tokenize_query
from ..models import Document, DocumentVersion, Template, User
from ..version_diff import diff_answers, diff_clauses, extract_docx_text
from ..num2words_ru import sum_to_words
from ..validation import (validate_date, validate_email, validate_inn,
                          validate_passport, validate_phone, validate_snils,
                          validate_sum)

router = APIRouter(tags=["documents"])


class DocumentCreate(BaseModel):
    template_slug: str
    title: str = ""
    answers: dict = {}
    # IDEAS.md #30: create the document already inside a case (own
    # case only — a foreign case_id is 404).
    case_id: int | None = None


class DocumentPatch(BaseModel):
    answers: dict = {}
    title: str = None


def _load_template(db: Session, slug: str) -> dict:
    t = db.query(Template).filter_by(slug=slug, published=True).first()
    if not t:
        raise HTTPException(404, "Шаблон не найден")
    return json.loads(t.schema_json or "{}")


def _validate_answers(template: dict, answers: dict):
    """On-the-fly validation (plan 9): required, INN, dates, sums,
    passport, phone, e-mail, select options."""
    errors = {}
    for field in template.get("fields", []):
        key = field["key"]
        value = answers.get(key, "")
        if field.get("required") and (value is None or str(value).strip() == ""):
            errors[key] = "Обязательное поле"
            continue
        if value in (None, ""):
            continue
        validation = field.get("validation") or field.get("type", "")
        if validation == "inn" and not validate_inn(str(value)):
            errors[key] = "Некорректный ИНН"
        elif validation == "date" and not validate_date(str(value)):
            errors[key] = "Некорректная дата (ДД.ММ.ГГГГ)"
        elif validation == "sum" and not validate_sum(value):
            errors[key] = "Некорректная сумма"
        elif validation == "passport" and not validate_passport(str(value)):
            errors[key] = "Некорректный паспорт (серия 4 цифры + номер 6 цифр)"
        elif validation == "phone" and not validate_phone(str(value)):
            errors[key] = "Некорректный телефон (+7 XXX XXX-XX-XX)"
        elif validation == "email" and not validate_email(str(value)):
            errors[key] = "Некорректный e-mail"
        elif validation == "snils" and not validate_snils(str(value)):
            errors[key] = "Некорректный СНИЛС"
        elif field.get("type") == "select":
            options = _select_options(field)
            allowed = {v for v, _ in options} | {label for _, label in options}
            if options and str(value).strip() not in allowed:
                errors[key] = "Выберите значение из списка"
    if errors:
        raise HTTPException(422, {"errors": errors})


def _enrich_answers(template: dict, answers: dict) -> dict:
    """Auto-fill derived values: sum in words, date defaults.

    A sum that passed validation but still cannot be spelled out is a
    422, not a silently empty "{amount_words}" — a document must never
    leave the user without its amount in words. The city is never
    invented: no "г. Москва" default (city fields are required in the
    form when the template asks for one).
    """
    out = dict(answers)
    for field in template.get("fields", []):
        if (field.get("validation") == "sum" or field.get("type") == "sum") \
                and out.get(field["key"]):
            try:
                out[field["key"] + "_words"] = sum_to_words(out[field["key"]])
            except Exception:
                raise HTTPException(
                    422, {"errors": {field["key"]: "Некорректная сумма"}})
    if not out.get("date"):
        out["date"] = out.get("doc_date") or datetime.now().strftime("%d.%m.%Y")
    if not out.get("city"):
        out["city"] = out.get("doc_city") or ""
    return out


def _delete_document_files(db: Session, doc: Document):
    """Remove generated files of a document from disk (purge path)."""
    for version in db.query(DocumentVersion).filter_by(
            document_id=doc.id).all():
        for path in (version.docx_path, version.pdf_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


def purge_old_trash(db: Session, user: User, days: int = 30) -> int:
    """Hard-delete the user's trashed documents older than `days`.

    This is the trash_days setting made real: without a scheduler, the
    purge runs opportunistically on document listing. Files are removed
    from disk too, versions go with the document (cascade).
    """
    from datetime import timedelta

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    old = db.query(Document).filter_by(user_id=user.id, status="trash").filter(
        Document.updated_at < cutoff).all()
    for doc in old:
        _delete_document_files(db, doc)
        db.delete(doc)
    if old:
        db.commit()
    return len(old)


def _doc_out(d: Document, db: Session = None) -> dict:
    """Frontend contract (DocItem): name, type, version.

    type = title of the template the document was built from.
    """
    tpl_title = ""
    if db is not None:
        tpl = db.query(Template).filter_by(slug=d.template_slug).first()
        if tpl:
            tpl_title = tpl.title or ""
    return {"id": d.id, "template_slug": d.template_slug, "title": d.title,
            "name": d.title, "type": tpl_title or d.template_slug,
            "version": d.current_version,
            "status": d.status, "current_version": d.current_version,
            "favorite": d.favorite, "case_id": d.case_id,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None}


def _generate_files(template: dict, answers: dict, doc_id: int, version: int):
    base = f"doc_{doc_id}_v{version}"
    docx_path = os.path.join(GENERATED_DIR, base + ".docx")
    pdf_path = os.path.join(GENERATED_DIR, base + ".pdf")
    build_docx(template, answers, docx_path)
    build_pdf(template, answers, pdf_path)
    return docx_path, pdf_path


@router.get("/documents")
def list_documents(status: str = "active", q: str = None, case_id: int = None,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    # Trash retention (trash_days setting): trashed documents older than
    # the user's retention are hard-deleted on listing.
    try:
        from .settings import get_user_settings_dict
        trash_days = int(get_user_settings_dict(db, user.id)
                         .get("documents", {}).get("trash_days", 30))
    except Exception:
        trash_days = 30
    if trash_days > 0:
        purge_old_trash(db, user, trash_days)
    query = db.query(Document).filter_by(user_id=user.id)
    if status in ("active", "trash"):
        query = query.filter_by(status=status)
    if q:
        query = query.filter(Document.title.contains(q))
    if case_id is not None:
        # IDEAS.md #30: filter by case — a foreign case is 404.
        from .cases import get_owned_case
        get_owned_case(db, case_id, user)
        query = query.filter_by(case_id=case_id)
    return [_doc_out(d, db) for d in query.order_by(Document.updated_at.desc()).all()]


@router.get("/documents/search")
def search_documents_endpoint(q: str = "", status: str = "active",
                              limit: int = 50,
                              user: User = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    """Full-text search across the user's own documents (idea #31).

    Searches the title, the template title and the filled answers of the
    current version — so a contract is found by counterparty, amount or
    address, not only by its title. AND semantics: every token must
    occur somewhere in the document. Each hit carries up to 3 snippets
    (field label + excerpt) showing why it matched.

    Must stay above ``GET /documents/{doc_id}``: otherwise FastAPI
    would route \"search\" as a document id.
    """
    if not tokenize_query(q):
        raise HTTPException(
            422, "Запрос слишком короткий: укажите хотя бы одно слово "
                 "из двух и более букв")
    if status not in ("active", "trash"):
        raise HTTPException(422, "status должен быть active или trash")
    if limit < 1 or limit > 100:
        raise HTTPException(422, "limit должен быть от 1 до 100")
    hits = search_documents(db, user.id, q, status=status, limit=limit)
    return {"query": q.strip(), "tokens": tokenize_query(q),
            "count": len(hits),
            "results": [{**_doc_out(hit["document"], db),
                         "matches": hit["matches"]} for hit in hits]}


@router.post("/documents", status_code=201)
def create_document(data: DocumentCreate, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    template = _load_template(db, data.template_slug)
    _validate_answers(template, data.answers)
    if data.case_id is not None:
        from .cases import get_owned_case
        get_owned_case(db, data.case_id, user)
    # H6: atomic reserve (check + bump in one UPDATE) instead of the
    # old check-then-bump, so concurrent creates cannot all pass a
    # 1-doc/month limit.
    check_and_bump(db, user, "docs")
    answers = _enrich_answers(template, data.answers)
    doc = Document(user_id=user.id, template_slug=data.template_slug,
                   title=data.title or template.get("title", "Документ"),
                   case_id=data.case_id)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    docx_path, pdf_path = _generate_files(template, answers, doc.id, 1)
    db.add(DocumentVersion(document_id=doc.id, version=1,
                           answers_json=json.dumps(answers, ensure_ascii=False),
                           docx_path=docx_path, pdf_path=pdf_path))
    db.commit()
    return {**_doc_out(doc, db), "preview": render_template(template, answers)}


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    versions = db.query(DocumentVersion).filter_by(document_id=doc.id).order_by(
        DocumentVersion.version).all()
    out = _doc_out(doc, db)
    out["versions"] = [{"version": v.version,
                        "created_at": v.created_at.isoformat() if v.created_at else None,
                        "answers": json.loads(v.answers_json or "{}")}
                       for v in versions]
    if versions:
        out["answers"] = json.loads(versions[-1].answers_json or "{}")
    return out


@router.get("/documents/{doc_id}/versions/diff")
def diff_document_versions(doc_id: int, from_v: int, to_v: int,
                           user: User = Depends(get_current_user),
                           db: Session = Depends(get_db)):
    """Idea #35: what changed between two versions of one document.

    Answers-level diff always works (stored as JSON); clause-level diff
    of the rendered text needs both generated .docx files on disk — if
    one is gone the endpoint still answers, with
    text_diff_available=False. Someone else's document is 404 (IDOR,
    same as the other document endpoints).
    """
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    versions = {v.version: v for v in
                db.query(DocumentVersion).filter_by(document_id=doc.id).all()}
    if from_v not in versions or to_v not in versions:
        raise HTTPException(404, "Версия не найдена")
    old = json.loads(versions[from_v].answers_json or "{}")
    new = json.loads(versions[to_v].answers_json or "{}")
    answers = diff_answers(old, new)
    old_text = extract_docx_text(versions[from_v].docx_path)
    new_text = extract_docx_text(versions[to_v].docx_path)
    available = bool(old_text and new_text)
    # Clause titles come from the template: build_docx writes each
    # title as its own Heading-2 paragraph, so the rendered text has no
    # numbering to split on. Unknown template -> numbered fallback.
    titles = None
    template = _load_template(db, doc.template_slug)
    if template:
        titles = [c.get("title", "") for c in template.get("clauses", [])]
    clauses = (diff_clauses(old_text, new_text, titles)
               if available else None)
    return {"document_id": doc.id, "from_version": from_v,
            "to_version": to_v, "answers": answers,
            "clauses": clauses, "text_diff_available": available}


@router.patch("/documents/{doc_id}")
def patch_document(doc_id: int, data: DocumentPatch,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    # H4: title-only patch — PATCH with only {"title": "..."} renames
    # the document WITHOUT a new version and WITHOUT regenerating
    # files. (Before, answers defaulted to {} and _validate_answers
    # always 422'd on templates with required fields, so in-app Rename
    # was broken end-to-end.) A title-only patch does not consume the
    # monthly docs limit: no new document is produced.
    if not data.answers:
        if not data.title:
            raise HTTPException(
                400, "Нечего обновлять: укажите title или answers")
        doc.title = data.title
        doc.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        return _doc_out(doc, db)
    template = _load_template(db, doc.template_slug)
    _validate_answers(template, data.answers)
    # H3: a patch WITH answers mints a new version with freshly
    # generated files — it counts against the monthly docs limit.
    check_and_bump(db, user, "docs")
    answers = _enrich_answers(template, data.answers)
    doc.current_version += 1
    if data.title:
        doc.title = data.title
    doc.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    docx_path, pdf_path = _generate_files(template, answers, doc.id, doc.current_version)
    db.add(DocumentVersion(document_id=doc.id, version=doc.current_version,
                           answers_json=json.dumps(answers, ensure_ascii=False),
                           docx_path=docx_path, pdf_path=pdf_path))
    db.commit()
    return _doc_out(doc, db)


@router.post("/documents/{doc_id}/download-link")
def download_link(doc_id: int, format: str = "docx",
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    from ..deps import get_owned_document
    from ..downloads import signed_url

    doc = get_owned_document(db, doc_id, user)
    if format not in ("docx", "pdf"):
        raise HTTPException(400, "format должен быть docx или pdf")
    return {"url": signed_url(doc.id, user.id, format), "expires_in": 900}


@router.get("/documents/{doc_id}/download")
def download_document(doc_id: int, format: str = "docx", version: int = None,
                      exp: int = 0, sig: str = "",
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    from ..deps import get_owned_document
    from ..downloads import verify_download

    doc = get_owned_document(db, doc_id, user)
    if format not in ("docx", "pdf"):
        raise HTTPException(400, "format должен быть docx или pdf")
    # Signed link: signature + owner + TTL 15 min (C-07)
    verify_download(doc.id, user.id, format, exp, sig)
    v = version or doc.current_version
    ver = db.query(DocumentVersion).filter_by(document_id=doc.id, version=v).first()
    if not ver:
        raise HTTPException(404, "Версия не найдена")
    path = ver.docx_path if format == "docx" else ver.pdf_path
    if not path or not os.path.exists(path):
        raise HTTPException(404, "Файл не найден")
    media = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
             if format == "docx" else "application/pdf")
    # ASCII-only filename: Cyrillic in Content-Disposition breaks latin-1
    safe_name = f"document_{doc.id}_v{v}.{format}"
    return FileResponse(path, media_type=media, filename=safe_name,
                        headers={"Content-Disposition":
                                 f'attachment; filename="{safe_name}"',
                                 "X-Content-Type-Options": "nosniff"})


@router.delete("/documents/{doc_id}")
def trash_document(doc_id: int, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    doc.status = "trash"
    db.commit()
    return {"ok": True}


@router.post("/documents/{doc_id}/restore")
def restore_document(doc_id: int, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    doc.status = "active"
    db.commit()
    return _doc_out(doc, db)


@router.post("/documents/{doc_id}/duplicate")
def duplicate_document(doc_id: int, user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=doc_id, user_id=user.id).first()
    if not doc:
        raise HTTPException(404, "Документ не найден")
    # H3: a duplicate is a new Document row with freshly generated
    # files — it counts against the monthly docs limit.
    check_and_bump(db, user, "docs")
    template = _load_template(db, doc.template_slug)
    latest = db.query(DocumentVersion).filter_by(
        document_id=doc.id).order_by(DocumentVersion.version.desc()).first()
    answers = json.loads(latest.answers_json) if latest else {}
    new = Document(user_id=user.id, template_slug=doc.template_slug,
                   title=doc.title + " (копия)")
    db.add(new)
    db.commit()
    db.refresh(new)
    docx_path, pdf_path = _generate_files(template, answers, new.id, 1)
    db.add(DocumentVersion(document_id=new.id, version=1,
                           answers_json=json.dumps(answers, ensure_ascii=False),
                           docx_path=docx_path, pdf_path=pdf_path))
    db.commit()
    return _doc_out(new, db)
