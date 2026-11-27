from app.rag import KnowledgeBase, check_citations, strip_invented_citations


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


def test_kb_chunk_cap_1200():
    kb = KnowledgeBase([{"id": "x", "act": "Тест", "article": "1", "part": "",
                         "edition_date": "", "text": "слово " * 500,
                         "source_url": "", "tags": []}])
    results = kb.search("слово", top_k=1)
    assert len(results[0]["text"]) <= 1200
