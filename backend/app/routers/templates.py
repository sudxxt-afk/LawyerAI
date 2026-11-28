"""Templates catalogue: search / filter / sort / categories (update 2)."""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..es_search import ElasticsearchSearch, es_enabled
from ..models import Template, User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["templates"])

CATEGORIES = {
    "business": "Бизнес",
    "work": "Работа",
    "real_estate": "Недвижимость",
    "private": "Частные",
    "money": "Деньги",
    "family": "Семья",
    "inheritance": "Наследство",
    "claims": "Претензии",
    "applications": "Заявления",
    "lawsuits": "Иски",
    "finance": "Финансы",
    "taxes": "Налоги",
    "housing_utilities": "Жильё и ЖКХ",
    "traffic": "Авто и ПДД",
    "consumer_protection": "Защита потребителей",
    "government": "Госорганы и суды",
}

# finance is an alias of money for clients that expect it
CATEGORY_ALIASES = {"finance": "money"}

# Catalogue size cap for an ES template search: the catalogue is small,
# so one ES round-trip should be able to return every match.
_ES_TEMPLATES_TOP_K = 200


def _es_template_slugs(q, category):
    """Template slugs from Elasticsearch, in relevance order.

    Returns None when ES must not be used (no query, disabled, or any
    error/unavailability) — the caller then keeps the old in-memory
    filter. An EMPTY list is different: ES answered and nothing
    matched, so it is an honest empty result, not a fallback trigger.
    """
    if not q:
        return None
    try:
        if not es_enabled():
            return None
        es = ElasticsearchSearch()
        if not es.available:
            return None
        hits = es.search_templates(q, top_k=_ES_TEMPLATES_TOP_K,
                                   category=category)
        return [h.get("slug") for h in hits if h.get("slug")]
    except Exception:
        logger.warning("templates: elasticsearch failed, using DB filter",
                       exc_info=True)
        return None


def _public_out(t: Template) -> dict:
    """Light public payload (see list_templates_public)."""
    schema = _schema_of(t)
    return {
        "slug": t.slug, "title": t.title, "category": t.category,
        "category_name": CATEGORIES.get(t.category, t.category),
        "description": schema.get("description", ""),
        "popularity": schema.get("popularity", 0),
    }


def _sort_templates(out, sort, es_order=False, newest=False):
    """Apply the catalogue sort; ES relevance order is kept for the
    default sort when the list came from Elasticsearch."""
    if sort == "popular":
        out.sort(key=lambda t: -t.get("popularity", 0))
    elif sort == "newest" and newest:
        out.sort(key=lambda t: t.get("created_at", ""), reverse=True)
    elif not es_order:
        out.sort(key=lambda t: t["title"].lower())
    return out


def _tpl_out(t: Template) -> dict:
    try:
        schema = json.loads(t.schema_json or "{}")
    except ValueError:
        schema = {}
    return {
        "slug": t.slug, "title": t.title, "category": t.category,
        "category_name": CATEGORIES.get(t.category, t.category),
        "version": t.version, "published": t.published,
        "description": schema.get("description", ""),
        "legal_basis": schema.get("legal_basis", []),
        "fields": schema.get("fields", []),
        "clauses": schema.get("clauses", []),
        "variables": schema.get("variables", []),
        "popularity": schema.get("popularity", 0),
        "created_at": schema.get("created_at", ""),
    }


@router.get("/templates/categories")
def list_categories(db: Session = Depends(get_db)):
    rows = db.query(Template).filter_by(published=True).all()
    counts = {}
    for t in rows:
        counts[t.category] = counts.get(t.category, 0) + 1
    # finance alias mirrors money
    if counts.get("money"):
        counts["finance"] = counts["money"]
    return [{"id": k, "name": v, "count": counts.get(k, 0)}
            for k, v in CATEGORIES.items() if counts.get(k, 0) > 0]


@router.get("/templates")
def list_templates(q: str = None, category: str = None,
                   sort: str = "title",
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    rows = db.query(Template).filter_by(published=True).all()
    if category:
        category = CATEGORY_ALIASES.get(category, category)
    es_slugs = _es_template_slugs(q, category)
    if es_slugs is not None:
        # ES answered (possibly with zero hits): take the full payload
        # from the DB by slug, in ES relevance order; a slug missing
        # from the DB is skipped. No in-memory substring filter.
        by_slug = {t.slug: t for t in rows}
        out = [_tpl_out(by_slug[s]) for s in es_slugs if s in by_slug]
        return _sort_templates(out, sort, es_order=True, newest=True)
    out = [_tpl_out(t) for t in rows]
    if category:
        out = [t for t in out if t["category"] == category]
    if q:
        needle = q.lower()
        out = [t for t in out
               if needle in t["title"].lower()
               or needle in t.get("description", "").lower()]
    return _sort_templates(out, sort, newest=True)


def _schema_of(t: Template) -> dict:
    try:
        return json.loads(t.schema_json or "{}") or {}
    except ValueError:
        return {}


@router.get("/templates/public")
def list_templates_public(q: str = None, category: str = None,
                          sort: str = "title",
                          db: Session = Depends(get_db)):
    """Public catalogue for guests (landing page): no auth, light payload.

    Only slug/title/category/description — no fields/clauses/variables,
    which the constructor needs only after login.
    """
    rows = db.query(Template).filter_by(published=True).all()
    if category:
        category = CATEGORY_ALIASES.get(category, category)
    es_slugs = _es_template_slugs(q, category)
    if es_slugs is not None:
        # ES answered (possibly with zero hits): light payload from the
        # DB by slug, in ES relevance order; unknown slugs are skipped.
        by_slug = {t.slug: t for t in rows}
        out = [_public_out(by_slug[s]) for s in es_slugs if s in by_slug]
        return _sort_templates(out, sort, es_order=True)
    out = [_public_out(t) for t in rows]
    if category:
        out = [t for t in out if t["category"] == category]
    if q:
        needle = q.lower()
        out = [t for t in out
               if needle in t["title"].lower()
               or needle in t.get("description", "").lower()]
    return _sort_templates(out, sort)


@router.get("/templates/{slug}")
def get_template(slug: str, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    t = db.query(Template).filter_by(slug=slug, published=True).first()
    if not t:
        raise HTTPException(404, "Шаблон не найден")
    return _tpl_out(t)


@router.post("/templates/{slug}/preview")
def preview_template(slug: str, payload: dict = None,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """Render a template with the given answers without creating a document.

    Lets the constructor show the result before the user saves anything.
    Unknown variables stay visible as {var}; conditional clauses are
    applied the same way as in document generation.
    """
    from ..contracts import render_template

    t = db.query(Template).filter_by(slug=slug, published=True).first()
    if not t:
        raise HTTPException(404, "Шаблон не найден")
    try:
        schema = json.loads(t.schema_json or "{}")
    except ValueError:
        schema = {}
    answers = (payload or {}).get("answers") or {}
    if not isinstance(answers, dict):
        raise HTTPException(400, "answers должен быть объектом")
    rendered = render_template(schema, answers)
    return {"slug": t.slug, "title": rendered["title"],
            "body": [{"title": ct, "text": tx}
                     for ct, tx in rendered["body"]]}
