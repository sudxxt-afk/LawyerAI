"""Compare two versions of the same document (idea #35).

A document gets a new version on every PATCH with answers. The user
edits a sum, a date or a party name and later wants to see exactly what
changed between v1 and v2 — not re-read the whole contract.

Two levels, both deterministic, stdlib only (plus python-docx, already a
dependency, to read the generated files):

* answers — which template fields changed, were added or removed;
* clauses — the rendered contract text split into numbered clauses
  (same split as review.split_clauses) and aligned with
  difflib.SequenceMatcher: equal clauses are unchanged, a replace block
  pairs old/new clauses one-to-one as "changed", leftovers become
  added/removed.

No LLM call, no new dependency, no DB write.
"""
import difflib
import os
import re

_CLAUSE_SPLIT = re.compile(r"\n\s*(?=\d+[\.\)]\s)")


def extract_docx_text(path: str) -> str:
    """Text of a generated .docx, or \"\" when the file is gone.

    A missing file must not 500 the diff: the answers-level diff still
    works, and the caller reports text_diff_available=False.
    """
    if not path or not os.path.exists(path):
        return ""
    try:
        from docx import Document as DocxDocument

        doc = DocxDocument(path)
        return "\n".join(p.text for p in doc.paragraphs)
    except Exception:
        return ""


def split_clauses(text: str, titles: list | None = None) -> list:
    """Split rendered contract text into clauses.

    With `titles` (the template's clause titles, written as Heading-2
    paragraphs by build_docx) a clause starts at a line that equals a
    title — generated documents have no "1." numbering, so the numbered
    split below would return the whole document as one clause. Without
    titles (uploaded documents in review) fall back to the numbered
    split, same as routers/review.py: parts shorter than 20 chars are
    dropped, whole text as one clause otherwise.
    """
    text = text or ""
    if titles:
        wanted = {t.strip().lower() for t in titles if t and t.strip()}
        clauses, current = [], []
        for line in text.split("\n"):
            if line.strip().lower() in wanted and current:
                clauses.append("\n".join(current).strip())
                current = [line]
            else:
                current.append(line)
        if current:
            clauses.append("\n".join(current).strip())
        clauses = [c for c in clauses if len(c) > 20]
        return clauses or ([text.strip()] if text.strip() else [])
    parts = _CLAUSE_SPLIT.split(text)
    clauses = [p.strip() for p in parts if len(p.strip()) > 20]
    return clauses or ([text.strip()] if text.strip() else [])


def _norm(clause: str) -> str:
    return re.sub(r"\s+", " ", clause or "").strip().lower()


def diff_clauses(old_text: str, new_text: str,
                 titles: list | None = None) -> dict:
    """Align two rendered texts clause-by-clause.

    Returns {"added": [...], "removed": [...],
             "changed": [{"old": ..., "new": ...}], "unchanged": n}.
    """
    old = split_clauses(old_text, titles)
    new = split_clauses(new_text, titles)
    matcher = difflib.SequenceMatcher(a=[_norm(c) for c in old],
                                      b=[_norm(c) for c in new],
                                      autojunk=False)
    added, removed, changed = [], [], []
    unchanged = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
        elif tag == "delete":
            removed.extend(old[i1:i2])
        elif tag == "insert":
            added.extend(new[j1:j2])
        else:  # replace: pair clauses one-to-one as changed
            pairs = min(i2 - i1, j2 - j1)
            for k in range(pairs):
                changed.append({"old": old[i1 + k], "new": new[j1 + k]})
            removed.extend(old[i1 + pairs:i2])
            added.extend(new[j1 + pairs:j2])
    return {"added": added, "removed": removed, "changed": changed,
            "unchanged": unchanged}


def diff_answers(old: dict, new: dict) -> list:
    """Field-level diff of two answers dicts.

    Each item: {"field": key, "change": "added"|"removed"|"changed",
    "old": value-or-None, "new": value-or-None}. Values are compared
    as strings so 1000 and "1000" do not count as a change.
    """
    old = old or {}
    new = new or {}
    out = []
    for key in sorted(set(old) | set(new)):
        in_old, in_new = key in old, key in new
        if in_old and not in_new:
            out.append({"field": key, "change": "removed",
                        "old": old[key], "new": None})
        elif in_new and not in_old:
            out.append({"field": key, "change": "added",
                        "old": None, "new": new[key]})
        elif str(old[key]) != str(new[key]):
            out.append({"field": key, "change": "changed",
                        "old": old[key], "new": new[key]})
    return out
