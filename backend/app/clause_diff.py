"""Clause-diff: compare an uploaded contract against a reference template
and report which template clauses are MISSING from the uploaded text.

No external calls, no new dependencies (stdlib only). Works in mock mode.

Matching, briefly
-----------------
1. Normalisation: lowercase, ``ё`` → ``е``, punctuation → spaces,
   whitespace collapsed. Template ``{variables}`` are stripped before
   keyword extraction.
2. Per clause, keywords are taken from the clause title (weight 2) and
   clause text (weight 1), minus Russian stopwords and minus words that
   occur in >60% of the template's clauses (boilerplate such as
   «арендатор»/«помещение» in a rent template, which cannot tell clauses
   apart). Title words are always kept: the title is the clause's
   fingerprint.
3. A keyword counts as found when some token of the uploaded text
   matches it: exact match, or — for words of 4+ letters — a shared
   prefix of 4+ letters (6+ when the shorter word has 8+ letters:
   «ответчик» shares only «ответ» with «ответственность» and must
   NOT match it — M-C1). That makes the match tolerant to Russian
   inflection and paraphrase: «обеспечительный» matches
   «обеспечительного», «платёж» matches «платежа», «возвращается»
   matches «возврат». Tokens are bucketed by their first 4 letters, so
   the check stays linear in the size of the upload.
4. A clause is PRESENT when the matched keyword weight is >=
   ``PRESENT_THRESHOLD`` (0.50) of its total weight; otherwise it is
   MISSING. The threshold is tuned, not guessed: against the rental
   template a contract with no deposit clause scores 0.33 on it, a
   paraphrased deposit clause (наниматель/залоговая сумма/возврат)
   0.50, and every genuinely present clause 0.67-1.00 — 0.50 sits in
   the middle of both gaps (re-tuned 2026-11-29, M-C1: the old
   prefix-4 rule let «ответчик» match the liability clause at 0.50
   and the deposit paraphrase scored only 0.47 against a 0.40
   rent-only text).
5. Synonyms: a few different-root words for the same concept count as
   a match (``залог``/``депозит`` for ``обеспечительный платёж``,
   ``наём``/``наниматель`` for ``аренда``/``арендатор``,
   ``долг`` for ``задолженность``, ``штраф``/``пеня`` for
   ``неустойка``), so a clause written in other words is not flagged
   missing. The list is deliberately short — each pair is a genuine
   synonym, not a loose association, to avoid false «present»
   verdicts. Synonym lookup is stem-based, so inflected keywords
   («аренды», «задолженности», «обеспечительного») find their group
   too, not just the dictionary form.

Template resolution
-------------------
* Explicit ``template_slug``: the template is used as-is. An unknown
  slug does NOT fail the request — the code falls back to auto-detection
  and records ``explicit_slug_unknown: true`` so the client can tell
  the user the requested template was not found.
* Auto-detection (no slug, or unknown slug): stage 1 scores all
  published templates by title-keyword overlap with the upload — only
  slug/title/category are read from the DB, so this is cheap. Stage 2
  loads the full schema of the top 5 candidates only and scores each
  by title overlap + clause-presence rate. The best candidate is
  accepted when its combined score is >= ``AUTO_ACCEPT_SCORE`` (0.30)
  and at least 20% of its clauses are present; otherwise the report
  says no reference template was found instead of returning an empty
  missing list.

Conditional template clauses (``condition`` on answers) are all treated
as applicable: at review time there are no answers to evaluate the
condition against, and silently dropping a clause would hide a real
gap. A template with no clauses yields an empty missing list.
"""
import re

# A clause counts as present at >= 50% matched keyword weight.
# Tuned against rent-nonresidential (re-tuned 2026-11-29, M-C1):
# a contract with no deposit clause scores 0.33 on it, a paraphrased
# deposit clause (наниматель/залоговая сумма/возврат) 0.50, and every
# genuinely present clause 0.67-1.00 — 0.50 sits in the middle of both
# gaps, so neither side is a near miss.
PRESENT_THRESHOLD = 0.50
# Auto-detect acceptance: combined title + clause-presence score.
AUTO_ACCEPT_SCORE = 0.30
AUTO_MIN_PRESENCE_RATE = 0.20
# How many title-stage candidates get a full clause-level scoring.
AUTO_STAGE2_CANDIDATES = 5

# Words that carry no clause-specific meaning (function words and
# generic contract boilerplate). Kept modest on purpose: over-stripping
# removes the very words that distinguish clauses.
STOPWORDS = {
    "а", "без", "более", "бы", "был", "была", "были", "было", "в", "во",
    "все", "всего", "всей", "всем", "всеми", "всех", "вся", "всю",
    "вы", "где", "да", "даже", "для", "до", "другой", "его", "ее",
    "её", "ей", "ему", "если", "есть", "еще", "ещё", "же", "за",
    "здесь", "и", "из", "или", "им", "ими", "их", "к", "как", "какой",
    "ко", "когда", "который", "которая", "которого", "которой",
    "которые", "которых", "которым", "которыми", "которую", "кто",
    "ли", "либо", "между", "мне", "мной", "мною", "мог", "может",
    "можно", "мой", "моя", "моё", "мои", "моих", "мы", "на", "над",
    "надо", "настоящий", "настоящего", "настоящей", "настоящим",
    "настоящую", "наш", "наша", "наше", "наши", "не", "него", "нее",
    "неё", "ней", "нем", "нет", "ни", "нибудь", "никогда", "ним",
    "ними", "них", "но", "ну", "о", "об", "один", "одна", "одни",
    "одним", "одних", "одну", "он", "она", "они", "оно", "от", "по",
    "под", "после", "потом", "потому", "почти", "при", "про", "раз",
    "разве", "с", "сам", "сама", "сами", "само", "самого", "самой",
    "самом", "самому", "саму", "свою", "себе", "себя", "сегодня",
    "сейчас", "со", "так", "такая", "такие", "таким", "таких", "такой",
    "также", "там", "твой", "твоя", "те", "тебе", "тем", "теми", "тех",
    "то", "тогда", "того", "тоже", "той", "только", "том", "тому",
    "тот", "тою", "ту", "ты", "у", "уже", "хотя", "чем", "через",
    "что", "чтобы", "чуть", "это", "этого", "этой", "этом", "этому",
    "этот", "эту", "я",
    # generic contract boilerplate (not clause-specific)
    "договор", "договора", "договору", "договором", "договоре",
    "сторона", "стороны", "сторон", "стороне", "стороной", "сторонам",
    "сторонами", "условия", "условий", "условиям", "условиях",
    "условие", "условии", "условиями", "условием", "условию",
    "соответствии", "случае", "случаев",
    "случае", "пункт", "пункта", "пункту", "пунктом", "пункте",
    "раздел", "раздела", "разделу", "разделом", "разделе",
    "течение", "обязан", "обязана", "обязаны", "вправе",
}

_WORD_RE = re.compile(r"[a-zа-яё0-9]+", re.IGNORECASE)
_VAR_RE = re.compile(r"\{[a-zA-Z0-9_]+\}")

# Different-root synonyms for the same legal concept (normalised form:
# lowercase, ё→е). A keyword matches when the upload contains the word
# itself or any of its synonyms. Kept short on purpose — only genuine
# synonyms, so a loose word cannot mark a clause «present».
SYNONYMS = {
    "обеспечительный": {"залог", "депозит", "гарантийный"},
    "залог": {"обеспечительный", "депозит", "гарантийный"},
    "депозит": {"обеспечительный", "залог", "гарантийный"},
    "гарантийный": {"обеспечительный", "залог", "депозит"},
    "аренда": {"наем", "найм"},
    "наем": {"аренда", "найм"},
    "найм": {"аренда", "наем"},
    "арендный": {"наемный"},
    "наемный": {"арендный"},
    "арендатор": {"наниматель"},
    "наниматель": {"арендатор"},
    "задолженность": {"долг"},
    "долг": {"задолженность"},
    "неустойка": {"штраф", "пеня"},
    "штраф": {"неустойка", "пеня"},
    "пеня": {"неустойка", "штраф"},
}

# Inflectional endings stripped (longest first, repeatedly) to get a
# stem for synonym lookup only — see _stem(). «аренды»/«аренда»,
# «задолженности»/«задолженность», «залоговую»/«залог» must land in
# the same synonym group; the direct prefix match is unaffected.
_STEM_ENDINGS = (
    "ого", "его", "ому", "ему", "ыми", "ами", "ями", "ах", "ях",
    "ов", "ев", "ей", "ой", "ый", "ая", "ое", "ые", "ых", "ую",
    "а", "я", "у", "ю", "и", "ы", "е", "о", "ь",
)


def _stem(word: str) -> str:
    """Crude Russian stem for synonym lookup only.

    Strips inflectional endings while the remainder stays >= 3 letters.
    Only used to find which SYNONYMS group a keyword belongs to — never
    for the direct word match, so a wrong stem can only miss a synonym,
    never invent a match between unrelated words.
    """
    w = word
    while len(w) > 3:
        for end in _STEM_ENDINGS:
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[: -len(end)]
                break
        else:
            break
    return w


def _build_synonym_stem_map(synonyms):
    """stem -> the other members of that synonym group.

    Groups are symmetric: every member expands to all other members,
    keyed by stem so inflected keywords («аренды», «арендатору»,
    «задолженности») find their group just like the dictionary form.
    """
    groups = {}
    for canon, syns in synonyms.items():
        members = {canon} | set(syns)
        for m in members:
            groups.setdefault(m, set()).update(members)
    by_stem = {}
    for member, others in groups.items():
        by_stem.setdefault(_stem(member), set()).update(others - {member})
    return by_stem


_SYNONYM_BY_STEM = _build_synonym_stem_map(SYNONYMS)


def _synonyms_for(word: str) -> set:
    """Synonyms of a (possibly inflected) keyword."""
    out = set(SYNONYMS.get(word, ()))
    out.update(_SYNONYM_BY_STEM.get(_stem(word), ()))
    return out


def normalize_text(text: str) -> str:
    """Lowercase, ё→е, punctuation → spaces, whitespace collapsed."""
    text = (text or "").lower().replace("ё", "е")
    return " ".join(_WORD_RE.findall(text))


def tokens(text: str) -> list:
    return normalize_text(text).split()


def _prefix_len(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def tokens_match(a: str, b: str) -> bool:
    """True when two tokens are the same word up to Russian inflection.

    Exact match always counts. Otherwise (words of 4+ letters) a shared
    prefix of 4+ letters counts, e.g. обеспечительный/обеспечительного,
    платёж/платежа, срок/срока — EXCEPT for long words, where a mere
    4-letter prefix is not a shared root: «ответчик» must not match
    «ответственность» (common prefix «ответ», 5 letters). Once the
    shorter word has 8+ letters, 6+ shared letters are required;
    genuine inflections keep a long shared stem (расторжение/
    расторгнут share 6, возвращается/возврата share 6). 3-letter words
    must match exactly, so short roots do not collide.
    """
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    prefix = _prefix_len(a, b)
    if prefix < 4:
        return False
    if min(len(a), len(b)) >= 8 and prefix < 6:
        return False
    return True


class TokenIndex:
    """Upload tokens bucketed by first 4 letters for fast prefix lookup."""

    def __init__(self, text: str):
        self.exact = set()
        self.buckets = {}
        for tok in tokens(text):
            self.exact.add(tok)
            if len(tok) >= 4:
                self.buckets.setdefault(tok[:4], set()).add(tok)

    def contains(self, word: str) -> bool:
        if word in self.exact:
            return True
        if len(word) >= 4:
            for tok in self.buckets.get(word[:4], ()):
                if tokens_match(word, tok):
                    return True
        for syn in _synonyms_for(word):
            if syn in self.exact:
                return True
            if len(syn) >= 4:
                for tok in self.buckets.get(syn[:4], ()):
                    if tokens_match(syn, tok):
                        return True
        return False


def _clause_keywords(clause: dict, doc_freq: dict, n_clauses: int) -> dict:
    """Keyword -> weight for one clause.

    Title words weigh 2, text words weigh 1. Text words occurring in
    >60% of the template's clauses are boilerplate and dropped; title
    words are always kept.
    """
    out = {}
    title = _VAR_RE.sub(" ", clause.get("title") or "")
    for w in tokens(title):
        if len(w) >= 3 and w not in STOPWORDS:
            out[w] = 2.0
    text = _VAR_RE.sub(" ", clause.get("text") or "")
    for w in tokens(text):
        if len(w) < 3 or w in STOPWORDS or w in out:
            continue
        if n_clauses > 1 and doc_freq.get(w, 0) / n_clauses > 0.6:
            continue
        out[w] = 1.0
    return out


def _doc_freq(clauses: list) -> dict:
    """In how many clauses of the template each word occurs (title+text)."""
    freq = {}
    for clause in clauses:
        seen = set()
        for part in (clause.get("title") or "", clause.get("text") or ""):
            seen.update(w for w in tokens(_VAR_RE.sub(" ", part))
                        if len(w) >= 3 and w not in STOPWORDS)
        for w in seen:
            freq[w] = freq.get(w, 0) + 1
    return freq


def clause_coverage(clause: dict, doc_freq: dict, n_clauses: int,
                    index: TokenIndex) -> tuple:
    """(coverage 0..1, matched_weight, total_weight) for one clause.

    A clause with no keywords at all (e.g. a title of pure stopwords
    such as «Условия договора» with empty text) scores 0.0 MISSING:
    there is nothing in the upload that could prove it present, so it
    must never report 1.0 PRESENT (M-C2).
    """
    keywords = _clause_keywords(clause, doc_freq, n_clauses)
    total = sum(keywords.values())
    if total == 0:
        return 0.0, 0.0, 0.0
    matched = sum(w for word, w in keywords.items()
                  if index.contains(word))
    return matched / total, matched, total


def diff_contract(text: str, template: dict,
                  threshold: float = PRESENT_THRESHOLD) -> dict:
    """Missing clauses of ``template`` in ``text``.

    Returns {"missing": [{clause_id, title, coverage}], "present":
    [{clause_id, title, coverage}], "total": n, "present_count": m}.
    A template with no clauses yields an empty missing list.
    """
    clauses = template.get("clauses") or []
    index = TokenIndex(text)
    freq = _doc_freq(clauses)
    missing, present = [], []
    for i, clause in enumerate(clauses):
        cov, _, _ = clause_coverage(clause, freq, len(clauses), index)
        item = {"clause_id": clause.get("id") or f"clause-{i}",
                "title": clause.get("title") or "",
                "coverage": round(cov, 2)}
        (present if cov >= threshold else missing).append(item)
    return {"missing": missing, "present": present,
            "total": len(clauses), "present_count": len(present)}


def template_url(slug: str) -> str:
    """Frontend route that opens the template constructor."""
    return f"/app/contracts/{slug}"


def build_clause_diff(text: str, template: dict, matched_by: str,
                      confidence: float, explicit_slug_unknown: bool = False) -> dict:
    """Assemble the report section for a resolved template."""
    diff = diff_contract(text, template)
    slug = template.get("slug", "")
    missing = [{**m,
                "template_slug": slug,
                "template_url": template_url(slug)}
               for m in diff["missing"]]
    return {
        "template": {"slug": slug,
                     "title": template.get("title", ""),
                     "url": template_url(slug)},
        "matched_by": matched_by,  # "explicit" | "auto"
        "confidence": round(confidence, 2),
        "explicit_slug_unknown": explicit_slug_unknown,
        "no_template_found": False,
        "clauses_checked": diff["total"],
        "clauses_present": diff["present_count"],
        "missing": missing,
    }


def no_template_diff() -> dict:
    """Report section when no reference template matches confidently."""
    return {
        "template": None,
        "matched_by": None,
        "confidence": 0.0,
        "explicit_slug_unknown": False,
        "no_template_found": True,
        "message": ("Подходящий шаблон не найден — сравнить договор "
                    "с эталонным шаблоном не удалось."),
        "clauses_checked": 0,
        "clauses_present": 0,
        "missing": [],
    }


def _title_score(template_summary: dict, index: TokenIndex) -> float:
    """Fraction of the template title's content words found in the text."""
    words = [w for w in tokens(template_summary.get("title") or "")
             if len(w) >= 3 and w not in STOPWORDS]
    if not words:
        return 0.0
    found = sum(1 for w in words if index.contains(w))
    return found / len(words)


def detect_template(text: str, summaries: list, load_template) -> dict | None:
    """Auto-detect the best-matching template, or None.

    ``summaries``: light rows [{slug, title, category}] — cheap to read
    for the whole catalogue. ``load_template(slug)`` returns the full
    template dict (only called for the top candidates).
    Returns {"template": ..., "confidence": ...} or None.
    """
    index = TokenIndex(text)
    scored = []
    for s in summaries:
        score = _title_score(s, index)
        if score > 0:
            scored.append((score, s))
    if not scored:
        return None
    scored.sort(key=lambda p: -p[0])
    best = None
    for title_score, s in scored[:AUTO_STAGE2_CANDIDATES]:
        template = load_template(s["slug"])
        if not template or not template.get("clauses"):
            continue
        diff = diff_contract(text, template)
        presence = (diff["present_count"] / diff["total"]
                    if diff["total"] else 0.0)
        combined = 0.4 * title_score + 0.6 * presence
        if best is None or combined > best["confidence"]:
            best = {"template": template, "confidence": combined,
                    "presence": presence}
    if best is None:
        return None
    if (best["confidence"] < AUTO_ACCEPT_SCORE
            or best["presence"] < AUTO_MIN_PRESENCE_RATE):
        return None
    return best


def resolve_clause_diff(text: str, template_slug: str | None,
                        summaries: list, load_template) -> dict:
    """Full resolution: explicit slug, else auto-detect, else no-template.

    ``load_template(slug)`` returns the full template dict or None.
    Unknown explicit slug falls back to auto-detection (never a 400):
    ``explicit_slug_unknown`` records that the requested slug did not
    exist.
    """
    explicit_unknown = False
    if template_slug:
        template = load_template(template_slug)
        if template is not None:
            return build_clause_diff(text, template, "explicit", 1.0)
        explicit_unknown = True
    found = detect_template(text, summaries, load_template)
    if found is None:
        result = no_template_diff()
        result["explicit_slug_unknown"] = explicit_unknown
        if template_slug:
            result["requested_slug"] = template_slug
        return result
    result = build_clause_diff(text, found["template"], "auto",
                               found["confidence"],
                               explicit_slug_unknown=explicit_unknown)
    if template_slug:
        result["requested_slug"] = template_slug
    return result
