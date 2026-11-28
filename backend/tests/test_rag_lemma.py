"""Фаза 2b: лемматизация pymorphy3 + словарь синонимов (app/rag.py).

- Леммы: «уволили» -> «уволить», «статьи» -> «статья».
- Синонимы: запрос про обжалование находит чанк КоАП 30.3
  (в тексте ч. 1 только «жалоба», в запросе «обжалования»).
- Fallback: без pymorphy3 код молча работает по-старому
  (сырые формы + префикс-4), без падения.
"""
import pytest

import app.rag as rag
from app.rag import KnowledgeBase, get_kb, lemmatize, tokenize

pytest.importorskip("pymorphy3")


def test_lemma_uvolili():
    assert lemmatize("уволили") == "уволить"


def test_lemma_stati():
    assert lemmatize("статьи") == "статья"


def test_lemma_obzhalovaniya_ne_zhaloba():
    # Лемматизация НЕ сводит «обжалование» и «жалоба» — это честно
    # зафиксировано в отчёте Фазы 2; пару чинит словарь синонимов.
    assert lemmatize("обжалования") == "обжалование"
    assert lemmatize("жалобы") == "жалоба"
    assert lemmatize("обжалования") != lemmatize("жалобы")


def test_tokenize_expands_synonyms_both_ways():
    # «обжалование» <-> «жалоба» в обе стороны, формы — через леммы.
    assert "жалоба" in tokenize("срок обжалования штрафа")
    assert "обжалование" in tokenize("подать жалобу на постановление")


def test_synonym_finds_koap_30_3_part1():
    # Провал №15 Фазы 1 (контроль): в ч. 1 КоАП 30.3 есть только
    # «жалоба», в вопросе — «обжалования». Без синонимов ч. 1
    # вообще не попадала в top-5 (top-1 была ч. 3 той же статьи).
    results = get_kb().search(
        "Меня оштрафовали за нарушение, с которым я не согласен. "
        "Срок обжалования?", top_k=5)
    assert results
    assert any(r["article"] == "30.3" and str(r.get("part")) == "1"
               for r in results)


def test_synonym_zhaloba_question_top1_koap_30_3_part1():
    results = get_kb().search(
        "В какой срок можно подать жалобу на постановление по делу "
        "об административном правонарушении?", top_k=5)
    assert results
    top = results[0]
    assert top["article"] == "30.3" and str(top.get("part")) == "1"


def test_synonym_does_not_break_kuda_zhalovatsya():
    # «Жаловаться» (работодателю/в инспекцию) — НЕ апелляционная
    # жалоба по КоАП: глагол в словарь не входит, контрольный вопрос
    # должен по-прежнему находить ТК 136/142/236, а не КоАП 30.3.
    results = get_kb().search(
        "Работодатель задерживает зарплату на месяц. Куда жаловаться?",
        top_k=5)
    assert results
    assert any(r["article"] in ("136", "142", "236")
               and "Трудовой" in r["act"] for r in results)
    assert not any(r["article"] == "30.3" for r in results[:1])


@pytest.fixture()
def _no_pymorphy3(monkeypatch):
    """Симулировать отсутствие pymorphy3 (ImportError при импорте).

    Сбрасывает ленивый MorphAnalyzer и кэш лемм, после теста
    восстанавливает состояние модуля.
    """
    saved = (rag.pymorphy3, rag._morph, rag._morph_tried,
             dict(rag._lemma_cache))
    monkeypatch.setattr(rag, "pymorphy3", None)
    rag._morph = None
    rag._morph_tried = False
    rag._lemma_cache.clear()
    yield
    rag.pymorphy3, rag._morph, rag._morph_tried, cache = saved
    rag._lemma_cache.clear()
    rag._lemma_cache.update(cache)


def test_fallback_without_pymorphy3_lemmatize_is_identity(_no_pymorphy3):
    assert rag._get_morph() is None
    assert lemmatize("уволили") == "уволили"
    assert lemmatize("статьи") == "статьи"


def test_fallback_without_pymorphy3_search_still_works(_no_pymorphy3):
    # Старое поведение: сырые формы + префикс-4 («уволили» находит
    # чанк с «увольнение» через общий префикс «увол»).
    kb = KnowledgeBase([
        {"id": "t1", "act": "Трудовой кодекс РФ", "article": "81",
         "part": "1", "edition_date": "", "text":
         "Увольнение работника по инициативе работодателя.",
         "source_url": "", "tags": []},
        {"id": "t2", "act": "Гражданский кодекс РФ", "article": "450",
         "part": "", "edition_date": "", "text":
         "Изменение и расторжение договора по соглашению сторон.",
         "source_url": "", "tags": []},
    ])
    results = kb.search("меня уволили по инициативе работодателя",
                        top_k=2)
    assert results
    assert results[0]["article"] == "81"
    # токенизация без лемм: синонимы тоже не применяются
    assert "жалоба" not in tokenize("срок обжалования")
