"""RAG: stdlib TF-IDF / keyword search over knowledge chunks.

No paid embeddings. Chunks are loaded from backend/data/knowledge/*.json
and, when the DB is seeded, from the knowledge_chunks table.
"""
import json
import math
import os
import re
from collections import Counter

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "data", "knowledge")

_STOP = set("""и в на с по к от о у за для не что как при до из со об это то же
а но или если то есть быть был была было будут может можно должен должна
должны также между после до при этом этом эта эти этот того тому тех тем
его её их мы вы он она они я ты свой своя своё свои мне тебя тебе нас вас
них него неё который которая которое которые""".split())

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


def tokenize(text: str) -> list:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")
            if t.lower() not in _STOP and len(t) > 1]


def _load_chunks_from_files() -> list:
    chunks = []
    if not os.path.isdir(KNOWLEDGE_DIR):
        return chunks
    for name in sorted(os.listdir(KNOWLEDGE_DIR)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(KNOWLEDGE_DIR, name), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                chunks.extend(data)
        except (OSError, ValueError):
            continue
    return chunks


class KnowledgeBase:
    """In-memory TF-IDF index over legal chunks."""

    def __init__(self, chunks=None):
        self.chunks = chunks if chunks is not None else _load_chunks_from_files()
        self._build_index()

    def reload(self):
        self.chunks = _load_chunks_from_files()
        self._build_index()

    def _build_index(self):
        self.doc_tokens = []
        df = Counter()
        for ch in self.chunks:
            text = " ".join([ch.get("act", ""), ch.get("article", ""),
                             ch.get("text", ""), " ".join(ch.get("tags", []))])
            toks = tokenize(text)
            self.doc_tokens.append(Counter(toks))
            for t in set(toks):
                df[t] += 1
        n = max(len(self.chunks), 1)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        self.n = n
        # prefix index for word-form matching (Russian morphology):
        # "уволили" and "увольнение" share the prefix "увол".
        self.prefix_index = {}
        for t in df:
            if len(t) >= 4:
                self.prefix_index.setdefault(t[:4], set()).add(t)

    def _expand_query(self, q: Counter) -> dict:
        """Expand query tokens with same-prefix-4 document tokens
        (discounted weight 0.5) so word forms match each other."""
        expanded = dict(q)
        for term, w in list(q.items()):
            if len(term) < 4:
                continue
            for doc_term in self.prefix_index.get(term[:4], ()): 
                if doc_term != term:
                    expanded[doc_term] = max(expanded.get(doc_term, 0.0),
                                             w * 0.5)
        return expanded

    def search(self, query: str, top_k: int = 5) -> list:
        """Return top_k chunks as dicts with a 'score' key."""
        q = Counter(tokenize(query))
        if not q or not self.chunks:
            return []
        q = self._expand_query(q)
        results = []
        for idx, doc in enumerate(self.doc_tokens):
            score = 0.0
            for term, qtf in q.items():
                if term in doc:
                    score += qtf * doc[term] * self.idf.get(term, 1.0)
            # exact article-number boost: "ст 81" / "статья 81"
            m = re.search(r"(?:ст\.?|статья)\s*(\d+)", query.lower())
            if m and str(self.chunks[idx].get("article", "")) == m.group(1):
                score += 10.0
            # act-name boost
            for act_word in ("трудов", "гражданск", "защит", "потребител",
                             "жилищн", "семейн", "налогов", "процессуальн"):
                if act_word in query.lower() and act_word in \
                        self.chunks[idx].get("act", "").lower():
                    score += 2.0
            if score > 0:
                results.append((score, idx))
        results.sort(key=lambda x: -x[0])
        out = []
        for score, idx in results[:top_k]:
            ch = dict(self.chunks[idx])
            ch["score"] = round(score, 3)
            # P0: chunks are capped at 1200 chars to bound LLM input cost
            if len(ch.get("text", "")) > 1200:
                ch["text"] = ch["text"][:1200]
            out.append(ch)
        return out

    def find_article(self, act: str, article: str):
        """Exact lookup: does this act+article exist in the KB?"""
        art = str(article).strip()
        for ch in self.chunks:
            if str(ch.get("article", "")).strip() == art and \
                    act.lower() in ch.get("act", "").lower():
                return ch
        return None

    def article_exists(self, act: str, article: str) -> bool:
        return self.find_article(act, article) is not None


# module-level singleton, lazily loaded
_kb = None


def get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


def check_citations(text: str, kb: KnowledgeBase = None):
    """Post-check (plan 12): find cited (act, article) pairs in text and
    report which ones do NOT exist in the KB. Returns list of invented
    citations as dicts {'act':..., 'article':...}."""
    kb = kb or get_kb()
    invented = []
    # patterns like "ст. 999 ЗоЗПП", "статья 81 ТК РФ", "ГК РФ, ст. 309"
    act_aliases = {
        "гк": "Гражданский кодекс", "тк": "Трудовой кодекс",
        "зозпп": "О защите прав потребителей", "гпк": "Гражданский процессуальный",
        "коап": "об административных правонарушениях",
        "жк": "Жилищный кодекс", "ск": "Семейный кодекс",
        "нк": "Налоговый кодекс", "упк": "Уголовно-процессуальный",
        "апк": "Арбитражный процессуальный",
    }
    for m in re.finditer(
            r"(?:ст\.?|статья)\s*(\d+)\s*(?:ч\.\s*\d+)?\s*"
            r"(ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК)?", text, re.IGNORECASE):
        article, code = m.group(1), (m.group(2) or "").lower()
        if not code:
            continue
        act = act_aliases.get(code, "")
        if act and not kb.article_exists(act, article):
            invented.append({"act": act, "article": article,
                             "code": m.group(2)})
    # code BEFORE the article: "ЗоЗПП, ст. 999", "ТК РФ ст. 81"
    for m in re.finditer(
            r"(ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК)\s*(?:РФ)?[,\s]+"
            r"(?:ст\.?|статья)\s*(\d+)", text, re.IGNORECASE):
        code, article = m.group(1).lower(), m.group(2)
        act = act_aliases.get(code, "")
        if act and not kb.article_exists(act, article):
            invented.append({"act": act, "article": article,
                             "code": m.group(1)})
    return invented


def strip_invented_citations(text: str, kb: KnowledgeBase = None) -> str:
    """Remove sentences that contain invented citations."""
    invented = check_citations(text, kb)
    if not invented:
        return text
    bad_articles = {c["article"] for c in invented}
    # Split into sentences, but not after abbreviations ("ст. 999",
    # "ч. 2", "п. 5"): a real sentence starts with a capital letter
    # (or quote) after the period — never with a digit.
    # Numbered items ("7. Следующий шаг") are sentences of their own:
    # otherwise a bad sentence swallows the following numbered heading
    # (and the "7." itself is eaten by the split after it), and a good
    # sentence glued to a bad numbered item is dropped with it.
    # Two guards keep the splitter from cutting inside a reference:
    #  - the period of "ст."/"п."/"ч." (etc.) must not split: "ст. 999.
    #    Далее" splits after "999.", not after "ст.", or the invented
    #    citation would escape detection;
    #  - the period of a numbered item ("7.") must not split either,
    #    or a dangling "7." survives when its item is dropped. But a
    #    sentence genuinely ending with an article reference ("ст. 25.")
    #    still splits — the digits there belong to the reference.
    abbrev = r"(?:ст|статья|п|ч|гл|разд|раздел|пункт)"
    boundary = re.compile(
        r"(?<=[.!?])\s+(?=[А-ЯA-Z«\"']|\d+\.\s+[А-ЯA-Z])")
    sentences = []
    last = 0
    for m in boundary.finditer(text):
        before = text[:m.start()]
        if text[m.end()].isdigit():
            # numbered-item boundary: skip if the period belongs to
            # a legal abbreviation ("ст."/"п."/"ч."/...)
            if re.search(r"(?:^|\s)" + abbrev + r"\.$",
                         before, re.IGNORECASE):
                continue
        elif re.search(r"(?:^|\s)\d{1,2}\.$", before) and not \
                re.search(r"(?:^|\s)" + abbrev + r"\.?\s*\d{1,2}\.$",
                          before, re.IGNORECASE):
            # capital-letter boundary, but the period belongs to a
            # numbered item ("7. По..."): keep "7." with its item
            continue
        sentences.append(text[last:m.start()])
        last = m.end()
    sentences.append(text[last:])
    kept = []
    for s in sentences:
        m = re.search(r"(?:ст\.?|статья)\s*(\d+)", s, re.IGNORECASE)
        if m and m.group(1) in bad_articles:
            continue
        kept.append(s)
    return " ".join(kept)
