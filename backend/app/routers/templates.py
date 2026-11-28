"""Templates catalogue: search / filter / sort / categories (update 2)."""
import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Template, User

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
}

# finance is an alias of money for clients that expect it
CATEGORY_ALIASES = {"finance": "money"}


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
    out = [_tpl_out(t) for t in rows]
    if category:
        category = CATEGORY_ALIASES.get(category, category)
        out = [t for t in out if t["category"] == category]
    if q:
        needle = q.lower()
        out = [t for t in out
               if needle in t["title"].lower()
               or needle in t.get("description", "").lower()]
    if sort == "popular":
        out.sort(key=lambda t: -t.get("popularity", 0))
    elif sort == "newest":
        out.sort(key=lambda t: t.get("created_at", ""), reverse=True)
    else:
        out.sort(key=lambda t: t["title"].lower())
    return out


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
    out = []
    for t in rows:
        schema = _schema_of(t)
        out.append({
            "slug": t.slug, "title": t.title, "category": t.category,
            "category_name": CATEGORIES.get(t.category, t.category),
            "description": schema.get("description", ""),
            "popularity": schema.get("popularity", 0),
        })
    if category:
        category = CATEGORY_ALIASES.get(category, category)
        out = [t for t in out if t["category"] == category]
    if q:
        needle = q.lower()
        out = [t for t in out
               if needle in t["title"].lower()
               or needle in t.get("description", "").lower()]
    if sort == "popular":
        out.sort(key=lambda t: -t.get("popularity", 0))
    else:
        out.sort(key=lambda t: t["title"].lower())
    return out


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
