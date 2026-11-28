from app.rag import KnowledgeBase, check_citations, get_kb, strip_invented_citations


def test_rag_uvolnenie_st81():
    from app.rag import get_kb

    results = get_kb().search("увольнение ст 81", top_k=3)
    assert results, "RAG returned nothing"
    top = results[0]
    assert top["article"] == "81" and "Трудовой" in top["act"]


def test_rag_vozvrat_tovara_14_dney():
    from app.rag import get_kb

    results = get_kb().search("возврат товара 14 дней", top_k=3)
    assert results
    acts = [(r["act"], r["article"]) for r in results]
    assert any("защите прав потребителей" in a and art == "25" for a, art in acts)


def test_postcheck_blocks_invented_article():
    from app.rag import get_kb

    kb = get_kb()
    text = ("По ЗоЗПП ст. 999 потребитель вправе требовать возврат. "
            "Также применима ст. 25 ЗоЗПП.")
    invented = check_citations(text, kb)
    assert any(c["article"] == "999" for c in invented)
    assert not any(c["article"] == "25" for c in invented)
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert "25" in cleaned


def test_strip_keeps_numbered_heading_after_bad_sentence():
    kb = get_kb()
    text = ("По ст. 999 ГК РФ требуйте неустойку. "
            "7. Следующий шаг: подайте претензию продавцу.")
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert "7. Следующий шаг" in cleaned


def test_strip_keeps_good_sentence_before_bad_numbered_item():
    kb = get_kb()
    text = ("По ЗоЗПП ст. 25 можно вернуть товар. "
            "7. По ст. 999 ГК РФ требуйте неустойку.")
    cleaned = strip_invented_citations(text, kb)
    assert cleaned == "По ЗоЗПП ст. 25 можно вернуть товар."


def test_strip_numbered_list_items_stay_attached():
    kb = get_kb()
    text = "Шаги: 1. Соберите документы. 2. По ст. 999 ГК РФ подайте иск."
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert "1. Соберите документы" in cleaned
    assert "2." not in cleaned


def test_strip_sentence_ending_with_article_still_splits():
    # "ст. 25." ends a real sentence — it must still split, so the
    # good sentence survives when the next one cites an invented article.
    kb = get_kb()
    text = "Срок — по ст. 25. По ст. 999 ГК РФ требуйте возврат."
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert cleaned == "Срок — по ст. 25."


def test_strip_no_split_after_st_abbreviation():
    # "ст. 999. Далее" must split after "999.", not after "ст.",
    # or the invented citation escapes detection.
    kb = get_kb()
    text = "По ГК РФ, ст. 999. Далее рассмотрим порядок действий."
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert "Далее рассмотрим порядок" in cleaned


def test_strip_two_digit_numbered_item():
    kb = get_kb()
    text = ("По ст. 999 ГК РФ требуйте неустойку. "
            "12. Следующий шаг: подайте претензию.")
    cleaned = strip_invented_citations(text, kb)
    assert "999" not in cleaned
    assert "12. Следующий шаг" in cleaned


def test_strip_numbered_item_without_bad_citation_unchanged():
    kb = get_kb()
    text = ("По ЗоЗПП ст. 25 можно вернуть товар. "
            "7. Следующий шаг: подайте претензию продавцу.")
    assert strip_invented_citations(text, kb) == text


def test_kb_chunk_cap_1200():
    kb = KnowledgeBase([{"id": "x", "act": "Тест", "article": "1", "part": "",
                         "edition_date": "", "text": "слово " * 500,
                         "source_url": "", "tags": []}])
    results = kb.search("слово", top_k=1)
    assert len(results[0]["text"]) <= 1200


def test_strip_bare_invented_article_is_removed_but_real_bare_survives():
    # Bare "ст. 999" (no such article in any act) must be stripped,
    # bare "ст. 25" (real: ЗоЗПП/ГК) must survive.
    kb = get_kb()
    assert strip_invented_citations("По ст. 999 требуйте возврат.", kb) == ""
    assert "999" not in strip_invented_citations(
        "Срок — по ст. 25. По ст. 999 ГК РФ требуйте возврат.", kb)
    assert strip_invented_citations(
        "Срок — по ст. 25. По ст. 999 ГК РФ требуйте возврат.",
        kb) == "Срок — по ст. 25."


# ------------------------------------------------------- V-30 (CODE-1):
# strip must remove invented DECIMAL articles (333.99, 30.99, 1235.1) —
# the old scanner took only the integer part, so they survived.
def test_strip_removes_invented_decimal_articles():
    kb = get_kb()
    for text in (
            "Согласно НК РФ ст. 333.99, пошлина составляет 100 рублей.",
            "Жалоба подаётся в срок, КоАП РФ ст. 30.99.",
            "Положения ГК РФ ст. 1235.1 не применяются."):
        assert strip_invented_citations(text, kb) == "", text
        assert check_citations(text, kb), text


def test_strip_keeps_real_decimal_articles():
    kb = get_kb()
    for text in ("Пошлина — НК РФ ст. 333.19.",
                 "Жалоба подаётся в срок, КоАП РФ ст. 30.3 ч. 1."):
        assert check_citations(text, kb) == [], text
        assert strip_invented_citations(text, kb) == text


# ------------------------------------------------------- V-31 (CODE-2):
# strip checks ALL article mentions in a sentence, not just the first.
def test_strip_second_mention_invented_is_removed():
    kb = get_kb()
    cleaned = strip_invented_citations(
        "Срок давности — ГК РФ ст. 196, а также ст. 888.", kb)
    assert "888" not in cleaned
    assert "196" in cleaned


def test_strip_first_mention_invented_keeps_good_one():
    kb = get_kb()
    cleaned = strip_invented_citations(
        "Согласно ст. 999 и ГК РФ ст. 196, срок составляет три года.", kb)
    assert "999" not in cleaned
    assert "196" in cleaned


def test_strip_mixed_sentence_keeps_good_part_only():
    # Same article, different parts: ч. 6 is real, ч. 9 is invented —
    # only the ч. 9 fragment goes, ч. 6 stays.
    kb = get_kb()
    cleaned = strip_invented_citations(
        "Увольнение запрещено, ТК РФ ст. 81 ч. 6, а ТК РФ ст. 81 ч. 9 "
        "не существует.", kb)
    assert "ч. 9" not in cleaned
    assert "81 ч. 6" in cleaned


# ------------------------------------------------------- V-41 (CODE-4):
# act names in oblique cases («Гражданскому кодексу») are recognised,
# so a wrong code part in an oblique case is caught; «ГК ст. 1235 ч. 1»
# must NOT be cut (part 1 of the article exists).
def test_check_citations_oblique_case_wrong_code_part():
    kb = get_kb()
    text = ("По Гражданскому кодексу РФ (часть первая) ст. 1235 "
            "лицензиат вправе использовать результат.")
    invented = check_citations(text, kb)
    assert invented, text
    assert invented[0]["act"] == "Гражданский кодекс РФ (часть первая)"
    assert strip_invented_citations(text, kb) == ""


def test_check_citations_oblique_case_right_code_part_passes():
    kb = get_kb()
    for text in (
            "По Гражданскому кодексу РФ (часть четвёртая) ст. 1235 "
            "лицензиат вправе использовать результат.",
            "По Трудовому кодексу РФ ст. 81 ч. 6 увольнение запрещено.",
            "По Гражданским кодексом РФ ст. 196 срок составляет три года.",
            "По ГК РФ ст. 1235 ч. 1 лицензиат вправе использовать результат."):
        assert check_citations(text, kb) == [], text
        assert strip_invented_citations(text, kb) == text


# ------------------------------------------------------- V-44: warmup must not crash
# without models and must leave the KB usable.
def test_warmup_without_models_does_not_crash():
    kb = KnowledgeBase([{"id": "x", "act": "Тест", "article": "1", "part": "",
                         "edition_date": "", "text": "слово",
                         "source_url": "", "tags": []}],
                       use_embeddings=False, use_reranker=False)
    kb.warmup()
    assert kb._embeddings is None
    assert kb._embeddings_tried is True
    assert kb.search("слово", top_k=1)
