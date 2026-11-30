"""FTS5 index over chat messages (IDEAS.md #23).

Idea #22 (`GET /api/chats/search`) finds chats by message text, but it
scans at most 2000 latest messages of the user in Python (casefold):
messages older than that are invisible to search, and every request
pays a full scan. This module replaces the scan with a persistent
SQLite FTS5 index over the `messages` table, reusing the exact FTS5
pattern of the RAG knowledge base (`rag._fts5_enabled`: availability
probe + `LAWYERAI_DISABLE_FTS5` kill-switch) instead of inventing a
new mechanism.

Design:

- `messages_fts` is an external-content virtual table
  (`content='messages', content_rowid='id'`, `tokenize='unicode61'`):
  the text lives in `messages`, the index only holds terms. unicode61
  folds case for Cyrillic too, so ``АЛИМЕНТЫ`` and ``алименты`` match
  the same rows at the index level — no Python casefold crutch.
- INSERT/UPDATE/DELETE triggers keep the index in sync with
  `messages`; `ensure_messages_fts()` also backfills rows that were
  inserted before the index existed. Idempotent, safe to run on every
  startup (called from `db.ensure_schema()` and lazily from the
  search path). SQLite only; on Postgres it is a no-op (returns
  False) and the caller falls back to the scan. Never raises.
- `build_fts5_query()` turns free text into a sanitized MATCH
  expression: every word becomes a prefix phrase term (``"алимент"*``),
  terms are OR-joined. FTS5 query syntax can never be injected: the
  input is tokenized first, so quotes, ``*``, ``(``, ``)``, ``:``,
  ``^`` and the barewords OR/AND/NOT/NEAR never reach MATCH, and an
  embedded quote inside a token is doubled (``""``). A query with no
  word tokens at all (e.g. ``"!!"``) returns None — the caller then
  uses the scan, which can still find such punctuation substrings.
- Semantics differ from the scan on purpose: FTS5 matches whole
  words by prefix (``алимент`` finds ``алименты``, ``алиментов``),
  while the scan matches any substring (``мент`` would find
  ``алименты``). When FTS5 is available and the query builds, FTS5
  results are authoritative — even an empty result is NOT re-scanned,
  so behaviour is deterministic. When FTS5 is unavailable, disabled,
  or the query cannot be built, the caller falls back to the
  casefold scan with identical response shape.
- Snippets reuse the same format as #22 (40 chars before, 80 after,
  ``…`` at cut edges): the earliest casefold position of any query
  term in the flattened message text.
"""

import logging
import re
import threading
from datetime import datetime

from sqlalchemy import bindparam, text

logger = logging.getLogger(__name__)

# Same limits as the #22 scan, so the response shape never changes.
SEARCH_SCAN_MESSAGES = 2000
SEARCH_SNIPPETS_PER_CHAT = 3
SEARCH_SNIPPET_BEFORE = 40
SEARCH_SNIPPET_AFTER = 80

# Word characters except underscore: Cyrillic + Latin + digits.
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

_ENSURE_LOCK = threading.Lock()
# Engine URLs whose index was already ensured successfully in this
# process (ensure is idempotent, but there is no point re-running the
# backfill SELECT on every search request).
_ENSURED_URLS: set[str] = set()


def fts5_available() -> bool:
    """Kill-switch + availability probe, shared with RAG.

    Single source of truth is `rag._fts5_enabled()`: env
    `LAWYERAI_DISABLE_FTS5` disables it, otherwise a cached
    in-memory probe checks that this sqlite3 build has FTS5.
    """
    from .rag import _fts5_enabled

    return _fts5_enabled()


def fts5_terms(query: str) -> list[str]:
    """Word tokens of a free-text query (order preserved, dupes kept)."""
    return _WORD_RE.findall(query or "")


def build_fts5_query(query: str) -> str | None:
    """Sanitized FTS5 MATCH expression, or None for no word tokens.

    ``алименты ст 81`` -> ``"алименты"* OR "ст"* OR "81"*``.
    """
    terms = fts5_terms(query)
    if not terms:
        return None
    return " OR ".join('"%s"*' % t.replace('"', '""') for t in terms)


def make_snippet(flat: str, pos: int, qlen: int) -> str:
    """Snippet around a match (same format as idea #22)."""
    start = max(0, pos - SEARCH_SNIPPET_BEFORE)
    end = min(len(flat), pos + qlen + SEARCH_SNIPPET_AFTER)
    out = flat[start:end]
    if start > 0:
        out = "…" + out.lstrip()
    if end < len(flat):
        out = out.rstrip() + "…"
    return out


def ensure_messages_fts(engine) -> bool:
    """Create `messages_fts` + sync triggers + backfill (idempotent).

    SQLite only; never raises. True when the index exists and is
    usable. Triggers cover INSERT / UPDATE OF content / DELETE; the
    backfill indexes rows inserted before the index existed.
    """
    if engine is None:
        return False
    try:
        if engine.dialect.name != "sqlite":
            return False
    except Exception:  # noqa: BLE001 — non-SQLite: no FTS5 index
        return False
    if not fts5_available():
        return False
    with _ENSURE_LOCK:
        try:
            with engine.begin() as conn:
                conn.execute(text(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts "
                    "USING fts5(content, content='messages', "
                    "content_rowid='id', tokenize='unicode61')"))
                conn.execute(text(
                    "CREATE TRIGGER IF NOT EXISTS messages_fts_ai "
                    "AFTER INSERT ON messages BEGIN "
                    "INSERT INTO messages_fts(rowid, content) "
                    "VALUES (new.id, new.content); END"))
                conn.execute(text(
                    "CREATE TRIGGER IF NOT EXISTS messages_fts_ad "
                    "AFTER DELETE ON messages BEGIN "
                    "INSERT INTO messages_fts(messages_fts, rowid, content) "
                    "VALUES ('delete', old.id, old.content); END"))
                conn.execute(text(
                    "CREATE TRIGGER IF NOT EXISTS messages_fts_au "
                    "AFTER UPDATE OF content ON messages BEGIN "
                    "INSERT INTO messages_fts(messages_fts, rowid, content) "
                    "VALUES ('delete', old.id, old.content); "
                    "INSERT INTO messages_fts(rowid, content) "
                    "VALUES (new.id, new.content); END"))
                conn.execute(text(
                    "INSERT INTO messages_fts(rowid, content) "
                    "SELECT id, content FROM messages WHERE id NOT IN "
                    "(SELECT rowid FROM messages_fts)"))
            return True
        except Exception as exc:  # noqa: BLE001 — no index, scan fallback
            logger.warning("chat fts5 ensure failed: %s", exc)
            return False


def _ensure_once(engine) -> bool:
    """Ensure the index once per engine URL (successes are cached)."""
    try:
        url = str(engine.url)
    except Exception:  # noqa: BLE001 — no URL: try every time
        return ensure_messages_fts(engine)
    if url in _ENSURED_URLS:
        return True
    ok = ensure_messages_fts(engine)
    if ok:
        _ENSURED_URLS.add(url)
    return ok


def _snippet_pos(flat_folded: str, terms: list[str]):
    """Earliest casefold position of any query term, or None."""
    best = None
    best_len = 0
    for term in terms:
        pos = flat_folded.find(term.casefold())
        if pos >= 0 and (best is None or pos < best):
            best, best_len = pos, len(term)
    return best, best_len


def search_chats_fts(db, chat_ids: list[int], needle: str):
    """Message hits from the FTS5 index, grouped per chat.

    `chat_ids` are the caller's own chats (already mode-filtered).
    Returns ``{chat_id: {"matches": [...], "count": int,
    "last": datetime}}`` in the same shape as the casefold scan, or
    None when FTS5 is not usable — the caller then falls back to the
    scan. Matches inside a chat are ordered by bm25 (most relevant
    first); chats are ordered by the caller by freshest match.
    """
    if not chat_ids:
        return {}
    match = build_fts5_query(needle)
    if match is None:
        return None
    if not fts5_available():
        return None
    engine = db.get_bind()
    if not _ensure_once(engine):
        return None
    terms = fts5_terms(needle)
    try:
        stmt = text(
            "SELECT m.id, m.chat_id, m.role, m.content, "
            "m.created_at, bm25(messages_fts) AS rank "
            "FROM messages_fts "
            "JOIN messages m ON m.id = messages_fts.rowid "
            "WHERE m.chat_id IN :ids "
            "AND messages_fts MATCH :match "
            "ORDER BY rank, m.created_at DESC").bindparams(
                bindparam("ids", expanding=True))
        rows = db.execute(
            stmt, {"ids": list(chat_ids), "match": match}).fetchall()
    except Exception as exc:  # noqa: BLE001 — FTS failed: scan fallback
        logger.warning("chat fts5 query failed, scan fallback: %s", exc)
        return None
    hits: dict[int, dict] = {}
    for mid, chat_id, role, content, created_at, _rank in rows:
        # Raw SQL returns SQLite datetimes as strings; the caller
        # (and the scan path) work with datetimes.
        if isinstance(created_at, str):
            try:
                created_at = datetime.fromisoformat(created_at)
            except ValueError:
                created_at = None
        flat = " ".join((content or "").split())
        folded = flat.casefold()
        pos, qlen = _snippet_pos(folded, terms)
        if pos is None:
            pos, qlen = 0, len(needle)
        h = hits.setdefault(chat_id, {"matches": [], "count": 0,
                                      "last": created_at})
        h["count"] += 1
        if len(h["matches"]) < SEARCH_SNIPPETS_PER_CHAT:
            h["matches"].append({
                "message_id": mid, "role": role,
                "snippet": make_snippet(flat, pos, qlen)})
        if created_at and (h["last"] is None or created_at > h["last"]):
            h["last"] = created_at
    return hits


def search_chats_scan(db, chat_ids: list[int], needle: str):
    """Casefold scan over the latest messages (idea #22, unchanged).

    Fallback when FTS5 is unavailable or disabled. Limited to
    `SEARCH_SCAN_MESSAGES` latest messages of the given chats.
    """
    from .models import Message

    if not chat_ids:
        return {}
    folded = needle.casefold()
    msgs = (db.query(Message).filter(Message.chat_id.in_(chat_ids))
            .order_by(Message.id.desc())
            .limit(SEARCH_SCAN_MESSAGES).all())
    hits: dict[int, dict] = {}
    for m in msgs:
        flat = " ".join((m.content or "").split())
        pos = flat.casefold().find(folded)
        if pos < 0:
            continue
        h = hits.setdefault(m.chat_id, {"matches": [], "count": 0,
                                        "last": m.created_at})
        h["count"] += 1
        if len(h["matches"]) < SEARCH_SNIPPETS_PER_CHAT:
            h["matches"].append({
                "message_id": m.id, "role": m.role,
                "snippet": make_snippet(flat, pos, len(needle))})
        if m.created_at and (h["last"] is None or m.created_at > h["last"]):
            h["last"] = m.created_at
    return hits
