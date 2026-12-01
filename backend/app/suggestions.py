"""Idea #33: follow-up question suggestions after a lawyer/general answer.

After the assistant answers, the user often does not know what to ask
next. The suggestions are derived deterministically from the answer's
own cited sources — no extra model call, no cost, no latency, and the
same result in mock and real mode:

* 0 cited sources -> three generic next-step questions for the mode;
* 1 cited source  -> a detail question, a practice question, a generic;
* 2+ cited sources -> a detail question per source, then a generic.

Nothing is invented: a suggestion never mentions an act or article the
answer did not cite. Suggestions are stored on the message
(``Message.suggestions_json``) so a re-read of the history shows them.
"""

MAX_SUGGESTIONS = 3
MAX_SUGGESTION_LEN = 200

_GENERIC = {
    "lawyer": (
        "Какие документы нужны для следующего шага?",
        "Какие риски, если ничего не делать?",
        "В какие сроки нужно действовать?",
    ),
    "general": (
        "Что ещё стоит уточнить по этому вопросу?",
        "Есть ли исключения из этого правила?",
        "Где можно проверить эту информацию?",
    ),
}


def _clean(text) -> str:
    """One line, no newlines, capped at MAX_SUGGESTION_LEN chars."""
    if not isinstance(text, str):
        return ""
    out = " ".join(text.split())
    if len(out) > MAX_SUGGESTION_LEN:
        out = out[: MAX_SUGGESTION_LEN - 1].rstrip() + "…"
    return out


def _distinct_sources(sources) -> list:
    """Distinct (act, article) pairs, in citation order."""
    seen: set = set()
    out: list = []
    for s in sources or []:
        if not isinstance(s, dict):
            continue
        act = _clean(s.get("act"))
        article = _clean(s.get("article"))
        if not act or not article:
            continue
        key = (act, article)
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def follow_up_suggestions(sources, mode: str = "lawyer") -> list:
    """Build up to MAX_SUGGESTIONS follow-up questions for an answer.

    ``sources`` is the answer's ``_sources_for`` list (dicts with ``act``
    and ``article``); ``mode`` is ``"lawyer"`` or ``"general"``.
    """
    generics = list(_GENERIC.get(mode, _GENERIC["general"]))
    distinct = _distinct_sources(sources)[:2]
    out: list = []
    for act, article in distinct:
        out.append(_clean(f"Расскажите подробнее про {act} — ст. {article}"))
    if len(distinct) == 1:
        act, article = distinct[0]
        out.append(_clean(
            f"Как на практике применяется {act} — ст. {article}?"))
    for g in generics:
        if len(out) >= MAX_SUGGESTIONS:
            break
        out.append(g)
    # Dedupe defensively (a generic could theoretically repeat a
    # source-derived question) while keeping the order.
    seen: set = set()
    deduped: list = []
    for s in out:
        if s and s not in seen:
            seen.add(s)
            deduped.append(s)
    return deduped[:MAX_SUGGESTIONS]
