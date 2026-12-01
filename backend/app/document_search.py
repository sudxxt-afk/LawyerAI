"""Full-text search across the user's own generated documents (idea #31).

The plain ``GET /api/documents?q=`` only matches the document *title*.
A user who accumulated dozens of contracts needs to find one by what is
*inside* it: the counterparty name, an amount, an address, a clause word.
This module searches the current version's filled answers plus the title
and the template title, and returns a short snippet per match so the user
sees *why* a document matched.

Scope notes (deliberate):
- Only the user's own documents, only the current version's answers.
  Older versions are history, not what the user is looking for.
- AND semantics: every query token must occur somewhere in the document
  (tokens may live in different fields). One-token queries match a single
  word; multi-word queries narrow the result, they do not widen it.
- Matching is case-insensitive substring search on casefolded text, no
  stemming: contract data (names, numbers, addresses) must match exactly,
  a stemmer would only add false positives here.
- Implemented in Python over the user's own documents, not FTS5: a user
  has tens of documents, not millions, and the answers JSON is schemaless
  (field keys differ per template), so a virtual table would need a
  separate indexed mirror. The SQL layer still filters by user + status.
"""
import json
import re

from .models import Document, DocumentVersion, Template

#: How much context around a hit goes into a snippet, in characters.
SNIPPET_RADIUS = 40
#: At most this many snippets per document (one per matched field).
MAX_SNIPPETS = 3
#: A token shorter than this is noise (\"в\", \"к\", \"1\") — dropped.
MIN_TOKEN_LEN = 2

_SPLIT_RE = re.compile(r"\s+")


def tokenize_query(query: str) -> list[str]:
    """Split a query into search tokens.

    Returns the casefolded tokens of length >= MIN_TOKEN_LEN, in order,
    deduplicated. An empty list means \"nothing searchable in the query\".
    """
    seen: list[str] = []
    for raw in _SPLIT_RE.split((query or "").strip()):
        token = raw.casefold()
        if len(token) >= MIN_TOKEN_LEN and token not in seen:
            seen.append(token)
    return seen


def find_snippet(text: str, tokens: list[str],
                 radius: int = SNIPPET_RADIUS) -> str:
    """Excerpt of ``text`` around the first occurrence of any token.

    The hit itself is kept intact; the excerpt is cut at ``radius``
    characters on each side and marked with \"...\" where it was cut.
    Returns \"\" when no token occurs in the text.
    """
    folded = text.casefold()
    first = None
    for token in tokens:
        pos = folded.find(token)
        if pos != -1 and (first is None or pos < first[0]):
            first = (pos, len(token))
    if first is None:
        return ""
    pos, length = first
    start = max(0, pos - radius)
    end = min(len(text), pos + length + radius)
    excerpt = text[start:end]
    if start > 0:
        excerpt = "..." + excerpt
    if end < len(text):
        excerpt = excerpt + "..."
    return excerpt


def _template_labels(db, template_slug: str) -> dict:
    """Field key -> human label for one template ({} when unknown)."""
    tpl = db.query(Template).filter_by(slug=template_slug).first()
    if not tpl:
        return {}
    try:
        schema = json.loads(tpl.schema_json or "{}")
    except (ValueError, TypeError):
        return {}
    labels = {}
    for field in schema.get("fields", []):
        key = field.get("key", "")
        if key:
            labels[key] = field.get("label") or key
    return labels


def _current_answers(db, doc: Document) -> dict:
    """Answers of the document's current version ({} when none)."""
    version = db.query(DocumentVersion).filter_by(
        document_id=doc.id, version=doc.current_version).first()
    if version is None:
        version = db.query(DocumentVersion).filter_by(
            document_id=doc.id).order_by(
                DocumentVersion.version.desc()).first()
    if version is None:
        return {}
    try:
        answers = json.loads(version.answers_json or "{}")
    except (ValueError, TypeError):
        return {}
    return answers if isinstance(answers, dict) else {}


def search_documents(db, user_id: int, query: str, status: str = "active",
                     limit: int = 50) -> list[dict]:
    """Search the user's documents by content.

    Returns a list of ``{\"document\": <doc row>, \"matches\": [...]}``
    ordered by document updated_at desc, where each match is
    ``{\"field\": <human label>, \"snippet\": <excerpt>}``. The caller
    turns the row into the public shape (see ``_doc_out``).
    """
    tokens = tokenize_query(query)
    if not tokens:
        return []
    docs = db.query(Document).filter_by(user_id=user_id)
    if status in ("active", "trash"):
        docs = docs.filter_by(status=status)
    docs = docs.order_by(Document.updated_at.desc()).all()
    results = []
    for doc in docs:
        labels = _template_labels(db, doc.template_slug)
        tpl_title = ""
        tpl = db.query(Template).filter_by(slug=doc.template_slug).first()
        if tpl:
            tpl_title = tpl.title or ""
        answers = _current_answers(db, doc)
        # (label, value) pairs actually searched: title, template title,
        # then every filled answer of the current version.
        fields: list[tuple[str, str]] = [
            ("Название", doc.title or ""),
            ("Шаблон", tpl_title),
        ]
        for key, value in answers.items():
            if value is None or str(value).strip() == "":
                continue
            fields.append((labels.get(key, key), str(value)))
        haystack = " ".join(value.casefold() for _, value in fields)
        if not all(token in haystack for token in tokens):
            continue
        matches = []
        for label, value in fields:
            if not value:
                continue
            snippet = find_snippet(value, tokens)
            if snippet:
                matches.append({"field": label, "snippet": snippet})
            if len(matches) >= MAX_SNIPPETS:
                break
        results.append({"document": doc, "matches": matches})
        if len(results) >= limit:
            break
    return results
