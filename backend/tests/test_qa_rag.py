"""RAG search + lawyer post-check (anti-hallucination).

Plan §7/§8/§12: lawyer answers are built ONLY from fragments that really
came back from the knowledge base / whitelist search; every cited article
must exist in the KB; invented requisites block the answer.

Two layers here:
1. RUNNABLE reference tests — prove the fixture KB in conftest.py answers
   the control queries with the right article on top (spec reference).
2. CONTRACT tests — same assertions against the builder's backend
   (backend/app/rag.py or search.py); SKIPPED until those modules exist.
"""
import pytest

from qa_reference import (
    KB_INDEX,
    KNOWLEDGE,
    WHITELIST_DOMAINS,
    check_citations,
    extract_citations,
    reference_search,
    require_backend_module,
)

CONTROL_QUERIES = [
    # (query, expected act, expected article, where it must rank)
    ("меня уволили, работодатель расторг договор по своей инициативе",
     "ТК РФ", "81", 1),
    ("увольнение по инициативе работодателя ст 81", "ТК РФ", "81", 1),
    ("вернуть товар в магазин через 10 дней, не подошёл по размеру",
     "ЗоЗПП", "25", 1),
    ("возврат товара 14 дней надлежащего качества", "ЗоЗПП", "25", 1),
    ("неустойка 3 процента за каждый день просрочки оказания услуги",
     "ЗоЗПП", "28", 1),
    ("договор аренды квартиры, права арендатора и нанимателя",
     "ГК РФ", "606", 1),
    ("куда подавать иск потребителю по месту жительства",
     "ЗоЗПП", "17", 2),  # ЗоЗПП 17 or ГПК 29 both acceptable in top-2
    ("односторонний отказ от договора оказания услуг",
     "ГК РФ", "782", 2),
]


class TestReferenceSearch:
    """Proves the KB fixture itself answers the control queries.

    If any of these fail, the fixture data (not the builder) is wrong —
    fix conftest.py KNOWLEDGE first.
    """

    @pytest.mark.parametrize("query,act,article,top", CONTROL_QUERIES)
    def test_control_query_ranks_expected_article(self, query, act, article, top):
        results = reference_search(query, top_n=5)
        assert results, f"no results for {query!r}"
        ranked = [(c["act"], c["article"]) for c, _ in results[:top]]
        if (act, article) == ("ЗоЗПП", "17"):
            assert ("ЗоЗПП", "17") in ranked or ("ГПК РФ", "29") in ranked, ranked
        elif (act, article) == ("ГК РФ", "782"):
            assert ("ГК РФ", "782") in ranked or ("ЗоЗПП", "32") in ranked, ranked
        elif (act, article) == ("ГК РФ", "606"):
            # "договор аренды квартиры": 606 (аренда) and 671 (наём жилого
            # помещения) are both defensible; either in top-2 is correct.
            assert ("ГК РФ", "606") in ranked or ("ГК РФ", "671") in ranked, ranked
        else:
            assert (act, article) in ranked, ranked

    def test_results_carry_citation_schema(self):
        for chunk, _ in reference_search("увольнение ст 81"):
            assert chunk["act"] and chunk["article"] and chunk["text"]
            assert chunk["source_url"].startswith("https://")
            assert chunk["edition_date"]

    def test_kb_covers_plan_seed_articles(self):
        required = {("ТК РФ", "81"), ("ТК РФ", "80"), ("ЗоЗПП", "25"),
                    ("ЗоЗПП", "28"), ("ЗоЗПП", "32"), ("ЗоЗПП", "17"),
                    ("ГК РФ", "309"), ("ГК РФ", "310"), ("ГК РФ", "782"),
                    ("ГПК РФ", "29")}
        assert required <= KB_INDEX, required - KB_INDEX

    def test_irrelevant_query_returns_nothing_relevant(self):
        # A query about nothing in the KB must not return a confident hit.
        results = reference_search("как приготовить борщ")
        assert not results or results[0][1] < 10


class TestCitationPostCheckReference:
    """REFERENCE post-check (conftest.check_citations): invented norms
    must be flagged; real citations must pass."""

    @pytest.mark.parametrize("text", [
        "По ст. 999 ТК РФ работодатель обязан...",
        "Согласно ст. 500 Закона о защите прав потребителей...",
        "Как указано в ст. 12345 ГК РФ, договор...",
    ])
    def test_invented_articles_flagged(self, text):
        assert check_citations(text), text

    @pytest.mark.parametrize("text", [
        "По ст. 81 ТК РФ увольнение возможно по инициативе работодателя.",
        "Согласно ст. 25 Закона о защите прав потребителей обмен возможен "
        "в течение 14 дней.",
        "Неустойка — 3% за день просрочки, ст. 28 Закона о защите прав потребителей.",
    ])
    def test_real_citations_pass(self, text):
        assert check_citations(text) == [], text

    def test_wrong_act_for_real_article_flagged(self):
        # ст. 81 exists in ТК, not in ГК — a citation to "ст. 81 ГК РФ"
        # for dismissal is a hallucination even though "81" is a real number.
        assert check_citations("По ст. 81 ГК РФ увольнение...")

    def test_extract_citations_shape(self):
        found = extract_citations("ст. 81 ТК РФ и ст. 25 ЗоЗПП")
        assert ("ТК РФ", "81") in found
        assert ("ЗоЗПП", "25") in found


class TestBackendRAG:
    """CONTRACT tests against the builder's real modules:
    app.rag.KnowledgeBase.search, app.rag.check_citations /
    strip_invented_citations, app.search.WHITELIST, app.llm.*.
    They run for real now that the backend exists."""

    def test_backend_search_control_queries(self):
        rag = require_backend_module("rag")
        kb = rag.KnowledgeBase(KNOWLEDGE)
        for query, act, article, _top in CONTROL_QUERIES:
            results = kb.search(query, top_k=5)
            ranked = [(r.get("act"), str(r.get("article"))) for r in results]
            if (act, article) == ("ЗоЗПП", "17"):
                assert ("ЗоЗПП", "17") in ranked[:2] or ("ГПК РФ", "29") in ranked[:2], (query, ranked)
            elif (act, article) == ("ГК РФ", "782"):
                assert ("ГК РФ", "782") in ranked[:2] or ("ЗоЗПП", "32") in ranked[:2], (query, ranked)
            else:
                assert (act, article) in ranked[:2], (query, ranked)

    def test_backend_search_returns_scored_dicts(self):
        rag = require_backend_module("rag")
        kb = rag.KnowledgeBase(KNOWLEDGE)
        results = kb.search("увольнение ст 81", top_k=3)
        # Фаза 4: score — логит реранкера (+бусты), может быть
        # отрицательным; инвариант — конечное число, порядок по убыванию.
        assert results
        assert all("score" in r for r in results)
        scores = [r["score"] for r in results]
        assert all(s == s and abs(s) != float("inf") for s in scores)
        assert scores == sorted(scores, reverse=True)
        assert results[0]["article"] == "81"

    def test_backend_kb_seed_covers_plan_articles(self):
        rag = require_backend_module("rag")
        kb = rag.get_kb()  # real seeded KB from backend/data/knowledge/*.json
        assert len(kb.chunks) >= 10, f"only {len(kb.chunks)} chunks seeded"
        for act, article in [("Трудовой кодекс", "81"), ("Трудовой кодекс", "80"),
                             ("О защите прав потребителей", "25"),
                             ("О защите прав потребителей", "28")]:
            assert kb.article_exists(act, article), (act, article)

    def test_backend_search_whitelist(self):
        search_mod = require_backend_module("search")
        for domain in search_mod.WHITELIST:
            assert any(domain == w or domain.endswith("." + w)
                       for w in WHITELIST_DOMAINS), domain
        assert search_mod.is_whitelisted("https://pravo.gov.ru/doc/1") is True
        assert search_mod.is_whitelisted("https://www.vsrf.ru/doc/1") is True
        assert search_mod.is_whitelisted("https://forum.example.com/x") is False
        assert search_mod.is_whitelisted("https://dzen.ru/x") is False

    def test_backend_postcheck_blocks_invented_article(self):
        rag = require_backend_module("rag")
        kb = rag.get_kb()
        assert rag.check_citations("По ст. 999 ТК РФ работодатель обязан...", kb)
        assert rag.check_citations("Согласно ст. 500 ЗоЗПП...", kb)
        assert rag.check_citations("По ст. 81 ТК РФ увольнение...", kb) == []
        assert rag.check_citations("По ст. 25 ЗоЗПП обмен...", kb) == []

    def test_backend_postcheck_bare_citation_gap(self):
        """DOCUMENTED GAP: a citation with no act ('ст. 999' alone) is
        skipped by the current post-check instead of flagged. The plan
        requires every cited article to exist in the KB; a bare number
        cannot be verified, so it must not pass silently."""
        rag = require_backend_module("rag")
        kb = rag.get_kb()
        assert rag.check_citations("По ст. 999 работодатель обязан...", kb), (
            "bare invented citation 'ст. 999' passed the post-check unchecked")

    def test_backend_strip_removes_invented_sentence(self):
        rag = require_backend_module("rag")
        kb = rag.get_kb()
        text = ("По ст. 81 ТК РФ увольнение возможно. "
                "По ст. 999 ТК РФ работодатель обязан всё. "
                "Срок обмена — 14 дней.")
        cleaned = rag.strip_invented_citations(text, kb)
        assert "999" not in cleaned
        assert "ст. 81 ТК РФ" in cleaned

    def test_backend_kb_has_no_impossible_articles(self):
        """Every (act, article) pair in the seeded KB must be able to
        exist in real law. Known violation found 2026-11-27: chunk
        'sk-1142' attributes ГК ст. 1142 (наследники первой очереди) to
        the Family Code, which has no ст. 1142 (max ~170)."""
        rag = require_backend_module("rag")
        kb = rag.get_kb()
        max_article = {
            "Семейный кодекс": 170,
            "О защите прав потребителей": 46,
            "Трудовой кодекс": 430,
            "Жилищный кодекс": 200,
        }
        for ch in kb.chunks:
            act = ch.get("act", "")
            article = str(ch.get("article", "")).split(".")[0]
            if not article.isdigit():
                continue
            for act_part, limit in max_article.items():
                if act_part in act:
                    assert int(article) <= limit, (
                        f"impossible article: {act} ст. {ch.get('article')} "
                        f"(chunk {ch.get('id')})")

    def test_lawyer_mock_answer_has_sources(self):
        rag = require_backend_module("rag")
        llm = require_backend_module("llm")
        kb = rag.get_kb()
        # V-36/V-37 (legal-v3): в базе появились новые чанки об увольнении
        # (ТК 74 ч. 5, ТК 80 ч. 4) — ст. 81 теперь на 4-м месте, поэтому
        # top_k=5 вместо 3; смысл проверки (ст. 81 среди источников) тот же.
        sources = kb.search("меня уволили без причины", top_k=5)
        answer = llm.mock_lawyer_answer("меня уволили без причины", sources)
        assert "Короткий вывод" in answer
        assert sources and any(s["article"] == "81" for s in sources)
        assert "81" in answer
