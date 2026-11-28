"""RAG: stdlib TF-IDF / keyword search over knowledge chunks.

No paid embeddings. Chunks are loaded from backend/data/knowledge/*.json
and, when the DB is seeded, from the knowledge_chunks table.
"""
import json
import math
import os
import re
from collections import Counter

try:
    # Фаза 2b: лемматизация на поддерживаемом форке pymorphy2.
    # pymorphy2 мёртв на Python 3.11+ (pkg_resources, getargspec),
    # pymorphy3 2.x ставится чисто и работает без шимов.
    import pymorphy3
except ImportError:  # pymorphy3 не установлен — молча работаем по-старому
    pymorphy3 = None  # type: ignore[assignment]

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "data", "knowledge")

_STOP = set("""и в на с по к от о у за для не что как при до из со об это то же
а но или если то есть быть был была было будут может можно должен должна
должны также между после до при этом этом эта эти этот того тому тех тем
его её их мы вы он она они я ты свой своя своё свои мне тебя тебе нас вас
них него неё который которая которое которые""".split())

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


# --- Фаза 2b: лемматизация (pymorphy3) + словарь синонимов -----------
#
# Лемматизация сводит формы одного слова («уволили» → «уволить»,
# «статьи» → «статья»), но НЕ сводит разные слова с одним смыслом:
# «обжалование» и «жалоба» — разные леммы (провал №15: КоАП 30.3 —
# в тексте ч. 1 только «жалоба», в запросе «обжалования»). Такие пары
# чинит только словарь синонимов ниже.
#
# Словарь — по ЛЕММАМ (нормальным формам): формы слова («обжалования»,
# «жалобы», «обжаловать», «жаловаться») нормализуются лемматизатором
# к ключам/значениям словаря сами. Поэтому добавлять надо только леммы.
#
# Формат: каноническое слово (лемма) -> [синонимы (леммы)].
# Как добавить пару: дописать строку вида
#     "новое-слово": ["синоним-1", "синоним-2"],
# расширение работает в ОБЕ стороны автоматически: каждое слово группы
# при токенизации дополняется всеми остальными словами группы
# (см. _SYNONYM_MAP). Держать словарь маленьким и только для пар,
# которые лемматизация точно не сводит, — иначе растёт шум.
SYNONYMS = {
    # «обжалование» ↔ «жалоба»: провал №15 (КоАП 30.3 ч. 1).
    # Только СУЩЕСТВИТЕЛЬНЫЕ. Глагольные леммы «обжаловать» /
    # «жаловаться» в группу НЕ входят — проверено замером: с ними
    # контроль «Работодатель задерживает зарплату. Куда жаловаться?»
    # ломается (top-1 — КоАП 30.3 ч. 2 вместо ТК 136/142/236):
    # «жаловаться» там — жалоба работодателю/в инспекцию, а не
    # апелляционная жалоба по КоАП. Ном. формы «обжалования»/«жалобы»
    # покрываются лемматизацией автоматически.
    "обжалование": ["жалоба"],
}


def _build_synonym_map(synonyms):
    """Развернуть SYNONYMS в карту «лемма -> остальные слова группы».

    Группа симметрична: любой её член расширяется всеми остальными,
    поэтому «обжалование» находит «жалоба» и наоборот.
    """
    groups = {}
    for canon, syns in synonyms.items():
        members = {canon} | set(syns)
        for m in members:
            groups.setdefault(m, set()).update(members)
    return {k: sorted(v - {k}) for k, v in groups.items()}


_SYNONYM_MAP = _build_synonym_map(SYNONYMS)

# Кэш разбора морфологии: parse() дорог, уникальных слов в базе мало.
_lemma_cache = {}
_morph = None
_morph_tried = False


def _get_morph():
    """Ленивый MorphAnalyzer или None, если pymorphy3 недоступен.

    None — сигнал fallback-режима: токенизация без лемм, поиск
    с префиксом-4 (старое поведение). Инициализация — один раз.
    """
    global _morph, _morph_tried
    if _morph_tried:
        return _morph
    _morph_tried = True
    if pymorphy3 is None:
        return None
    try:
        _morph = pymorphy3.MorphAnalyzer()
    except Exception:
        _morph = None
    return _morph


def lemmatize(word: str) -> str:
    """Нормальная форма слова (первая лемма) или само слово без морфологии."""
    morph = _get_morph()
    if morph is None:
        return word
    lemma = _lemma_cache.get(word)
    if lemma is None:
        try:
            lemma = morph.parse(word)[0].normal_form
        except Exception:
            lemma = word
        _lemma_cache[word] = lemma
    return lemma


def tokenize(text: str) -> list:
    """Токены запроса/чанкa: леммы + синонимы как доп. токены весом 1.0.

    Применяется ОДИНАКОВО к чанкам (при построении индекса) и к запросу,
    поэтому «обжалования» в запросе и «жалоба» в чанке встречаются
    на общем токене «жалоба» (и наоборот). Без pymorphy3 — старые
    сырые формы без синонимов (fallback, см. _get_morph).
    """
    out = []
    for raw in _TOKEN_RE.findall(text or ""):
        w = raw.lower()
        if len(w) <= 1:
            continue
        lemma = lemmatize(w)
        if lemma in _STOP or len(lemma) <= 1:
            continue
        out.append(lemma)
        out.extend(_SYNONYM_MAP.get(lemma, ()))
    return out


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
        # Фаза 1: норма документа для косинусной нормализации скора.
        # Без неё длинные чанки-списки (ТК 81 ч. 1, НК 333.36 ч. 1,
        # КоАП 4.5 ч. 1) захватывают top-1 по любому запросу: их сырая
        # сумма TF-IDF растёт с длиной, а короткие точные чанки тонут.
        # После расширения базы до 480 чанков это обрушило recall@5
        # с 0.714 до 0.214; с нормализацией — 0.847.
        self.doc_norms = [
            math.sqrt(sum((c * self.idf.get(t, 1.0)) ** 2
                          for t, c in doc.items())) or 1.0
            for doc in self.doc_tokens
        ]
        # prefix index for word-form matching (Russian morphology):
        # "уволили" and "увольнение" share the prefix "увол".
        # Фаза 2b: префикс-4 ОСТАЛСЯ, хотя лемматизация работает, —
        # замер показал, что без него хуже (recall@5 0.847→0.837,
        # MRR 0.644→0.606): лемматизация не сводит пары с разными
        # леммами («увольнение»/«уволить», «задержка»/«задерживать»,
        # «пропуск»/«пропустить»), а префикс-4 их ловит. Префикс —
        # дополнение к леммам, а не замена; он же — fallback, когда
        # pymorphy3 недоступен (тогда лемм нет вовсе, см. search).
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
        # Фаза 2b: префикс-4 применяется ВСЕГДА (и с лемматизацией,
        # и без неё — fallback при недоступном pymorphy3). Без префикса
        # замер хуже: леммы не сводят «увольнение»/«уволить» и т.п.
        # (см. комментарий к prefix_index и отчёт Фазы 2b).
        q = self._expand_query(q)
        results = []
        for idx, doc in enumerate(self.doc_tokens):
            score = 0.0
            for term, qtf in q.items():
                if term in doc:
                    score += qtf * doc[term] * self.idf.get(term, 1.0)
            # косинусная нормализация по длине документа (Фаза 1):
            # без неё длинные чанки-списки — «магниты» top-1.
            # Бусты тоже приводятся к тем же единицам.
            norm = self.doc_norms[idx]
            score /= norm
            # exact article-number boost: "ст 81" / "статья 81"
            m = re.search(r"(?:ст\.?|статья)\s*(\d+)", query.lower())
            if m and str(self.chunks[idx].get("article", "")) == m.group(1):
                score += 10.0 / norm
            # act-name boost
            for act_word in ("трудов", "гражданск", "защит", "потребител",
                             "жилищн", "семейн", "налогов", "процессуальн"):
                if act_word in query.lower() and act_word in \
                        self.chunks[idx].get("act", "").lower():
                    score += 2.0 / norm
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

    def find_article(self, act: str, article: str, part=None):
        """Exact lookup: does this act+article (+part) exist in the KB?

        Act matching is EXACT, not substring (V-01–V-04): when the cited act
        names a part of a code — e.g. "Гражданский кодекс РФ (часть первая)" —
        only a chunk of exactly that act matches, so "ГК ч.1, ст. 1235" is
        correctly NOT found (1235 is part 4). A citation that names only the
        code ("Гражданский кодекс", "ГК РФ") matches any part of that code.
        When ``part`` is given, only a chunk with that exact part matches; a
        whole-article chunk (part == "") does NOT satisfy a specific part
        citation (V-09: "ТК ст. 81 ч. 6" must not pass on a part-less tk-81).
        """
        art = str(article).strip()
        q = _norm_act(act)
        for ch in self.chunks:
            if str(ch.get("article", "")).strip() != art:
                continue
            if not _act_matches(q, _norm_act(ch.get("act", ""))):
                continue
            if part is not None and str(ch.get("part", "")) != str(part):
                continue
            return ch
        return None

    def article_exists(self, act: str, article: str, part=None) -> bool:
        return self.find_article(act, article, part) is not None


def _norm_act(act: str) -> str:
    return " ".join((act or "").strip().lower().split())


def _act_matches(query_act: str, chunk_act: str) -> bool:
    """Does a cited act name match a KB chunk's act?

    - Citation names a code part ("... (часть первая)") -> exact equality
      (ignoring a missing "РФ": "Гражданский кодекс (часть первая)" is the
      same act as "Гражданский кодекс РФ (часть первая)").
    - Otherwise the citation names a code/law as a whole -> the chunk act
      must equal it or contain it as its head ("Гражданский кодекс" matches
      "Гражданский кодекс РФ (часть первая)"; "Гражданский кодекс" does NOT
      match "Гражданский процессуальный кодекс РФ").
    """
    if not query_act or not chunk_act:
        return False
    if "(часть" in query_act:
        strip = lambda s: s.replace(" рф", "")
        return strip(query_act) == strip(chunk_act)
    if query_act == chunk_act:
        return True
    return chunk_act.startswith(query_act + " ") or query_act in chunk_act


# module-level singleton, lazily loaded
_kb = None


def get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


def check_citations(text: str, kb: KnowledgeBase = None):
    """Post-check (plan 12): find cited (act, article, part) triples in text
    and report which ones do NOT exist in the KB. Returns list of invented
    citations as dicts {'act':..., 'article':..., 'part':..., 'code':...,
    'bare': bool}.

    A bare "ст. N" with no act at all is UNVERIFIED and reported as invented
    (V-01/P1-4): it is stripped by strip_invented_citations. The part/point
    (часть/пункт) is checked against the KB, not just the article number, and
    the act must match exactly (see KnowledgeBase.find_article).
    """
    kb = kb or get_kb()
    act_aliases = {
        "гк": "Гражданский кодекс", "тк": "Трудовой кодекс",
        "зозпп": "О защите прав потребителей", "гпк": "Гражданский процессуальный",
        "коап": "об административных правонарушениях",
        "жк": "Жилищный кодекс", "ск": "Семейный кодекс",
        "нк": "Налоговый кодекс", "упк": "Уголовно-процессуальный",
        "апк": "Арбитражный процессуальный",
    }
    _code = r"(ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК)"
    _full = (r"(Трудовой кодекс|Гражданский процессуальный кодекс|"
             r"Гражданский кодекс|Жилищный кодекс|Семейный кодекс|"
             r"Налоговый кодекс|Кодекс РФ об административных правонарушениях|"
             r"Закон РФ «О защите прав потребителей»|"
             r"О защите прав потребителей)"
             r"(?:\s+РФ)?(?:\s*\(часть\s+(?P<partword>первая|вторая|третья|четвёртая)\))?")
    _art = r"(?:ст\.?|статья)\s*(?P<article>\d+(?:\.\d+)?)"
    _part = r"(?:[,\s]*(?:ч\.|п\.)\s*(?P<part>\d+))?"

    def _act_from(m, code_group, full_group, part_group):
        code = m.group(code_group)
        if code:
            return act_aliases.get(code.lower(), ""), code
        full = m.group(full_group)
        if full:
            # the `full` group already contains an optional " РФ" and
            # "(часть ...)" suffix when present in the text
            act = full
            if "РФ" not in act and "РФ" in m.group(0):
                act = act + " РФ"
            return act, full
        return "", None

    occurrences = []  # (start, end, act_query, article, part, bare, code)

    def _collect(pattern, code_g, full_g, part_g, art_g="article",
                 part_key="part", order="code_first"):
        for m in re.finditer(pattern, text, re.IGNORECASE):
            if order == "point_first":
                article = m.group(art_g)
                part = m.group(part_key)
            else:
                article = m.group(art_g)
                part = m.group(part_key) if part_key in m.groupdict() else None
            act, code = _act_from(m, code_g, full_g, part_g)
            occurrences.append((m.start(), m.end(), act, article, part,
                                not act, code))

    # code/full act BEFORE the article: "ЗоЗПП ст. 999", "ТК РФ, ст. 81, ч. 6",
    # "Гражданский кодекс РФ (часть первая) ст. 1235"
    _collect(rf"(?:(?P<code>{_code})|(?P<full>{_full}))\s*(?:РФ)?[,\s]+{_art}{_part}",
             "code", "full", "partword")
    # article first: "ст. 999 ТК РФ", "ст. 81 ч. 6 ТК РФ",
    # "Трудовой кодекс РФ ст. 81, ч. 6", bare "ст. 999"
    _collect(rf"{_art}{_part}\s*(?:(?P<code2>{_code})|(?P<full2>{_full}))?",
             "code2", "full2", "partword")
    # point first: "п. 5 ст. 28 ЗоЗПП"
    _collect(rf"(?:п\.|ч\.)\s*(?P<ppart>\d+)\s+{_art}"
             rf"\s*(?:(?P<code3>{_code})|(?P<full3>{_full}))?",
             "code3", "full3", "partword", art_g="article", part_key="ppart",
             order="point_first")

    # merge overlapping occurrences: prefer the act-bearing one
    occurrences.sort(key=lambda o: (o[0], o[1]))
    merged = []
    for occ in occurrences:
        if merged and occ[0] < merged[-1][1]:
            prev = merged[-1]
            if not prev[5] and occ[5]:
                continue  # keep act-bearing, drop overlapping bare one
            if prev[5] and not occ[5]:
                merged[-1] = occ
            continue
        merged.append(occ)

    invented = []
    seen = set()
    for _s, _e, act, article, part, bare, code in merged:
        key = (article, part, act)
        if key in seen:
            continue
        seen.add(key)
        # a bare citation is dropped if the same article+part is cited with
        # an act elsewhere in the text (same article, established context)
        if bare and any(a == article and p == part and not b
                        for _s2, _e2, _a2, a, p, b, _c in merged):
            continue
        if bare or not kb.article_exists(act, article, part):
            invented.append({"act": act, "article": article,
                             "part": part, "code": code, "bare": bare})
    return invented


def strip_invented_citations(text: str, kb: KnowledgeBase = None) -> str:
    """Remove sentences that contain invented citations (incl. bare ones)."""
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
    kb = kb or get_kb()
    known_articles = {str(ch.get("article", "")).strip() for ch in kb.chunks}
    for s in sentences:
        m = re.search(r"(?:ст\.?|статья)\s*(\d+)", s, re.IGNORECASE)
        if m and m.group(1) in bad_articles:
            # check_citations flags every bare "ст. N" as unverified, but
            # stripping must not eat real references: a bare citation is
            # only dropped when its article number exists in NO act of
            # the KB ("ст. 999"), while a real one ("ст. 25" — ЗоЗПП/ГК)
            # survives even without an act named next to it.
            bad = [c for c in invented if c["article"] == m.group(1)]
            if all(c.get("bare") for c in bad) and m.group(1) in known_articles:
                kept.append(s)
                continue
            continue
        kept.append(s)
    return " ".join(kept)
