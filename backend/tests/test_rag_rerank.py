"""Фаза 4: переранжирование cross-encoder'ом (app/rag.py).

- Порядок после реранжирования — детерминированно, без модели:
  мок-скорер задаёт скоры, итоговый порядок следует им, а не RRF.
- Бусты (номер статьи, кодекс) применяются ПОСЛЕ реранжирования
  маленькой добавкой: переставляют только близкие связки.
- Fallback: модели нет / kill-switch / use_reranker=False — поиск
  работает ровно как гибрид Фазы 3, без падения.
- Интеграция: с реальной моделью реранкер грузится, score()
  возвращает логиты, поиск находит КоАП 30.3 ч. 1, а явный запрос
  «статья 81» ставит ТК 81 на top-1.
  Интеграционные тесты пропускаются, если файлов модели нет в VM.
"""
import os

import numpy as np
import pytest

import app.rag as rag
from app.rag import KnowledgeBase, get_kb

MODEL_MISSING = not (
    os.path.exists(rag.RERANKER_MODEL)
    and os.path.exists(rag.RERANKER_TOKENIZER))
needs_model = pytest.mark.skipif(
    MODEL_MISSING, reason="no reranker model files in this VM")


@pytest.fixture()
def reset_reranker(monkeypatch):
    """Сбросить синглтон реранкера до и после теста, чтобы падение
    в одном тесте не отравляло остальные тесты процесса."""
    monkeypatch.setattr(rag, "_reranker", None)
    monkeypatch.setattr(rag, "_reranker_tried", False)
    yield
    rag._reranker = None
    rag._reranker_tried = False


class _FakeReranker:
    """Мок-скорер: score() возвращает заранее заданные логиты
    в порядке переданных текстов. available=True, как у настоящего."""

    def __init__(self, scores):
        self.available = True
        self._scores = list(scores)
        self.calls = []

    def score(self, query, texts):
        self.calls.append((query, list(texts)))
        assert len(texts) == len(self._scores), \
            f"fake reranker got {len(texts)} texts, want {len(self._scores)}"
        return np.array(self._scores, dtype=np.float32)


def _three_chunk_kb(monkeypatch):
    """KB из трёх чанков с зафиксированными TF-IDF- и
    эмбеддинг-рангами, чтобы RRF-порядок был известен заранее.

    TF-IDF: [A, B, C]; эмбеддинги: [C, A, B].
    RRF (k=60): A = 1/61+1/62, C = 1/63+1/61, B = 1/62+1/63,
    порядок слияния — [A, C, B].
    """
    chunks = [
        {"id": "a", "act": "Трудовой кодекс РФ", "article": "81",
         "part": "1", "text": "увольнение работника по инициативе "
         "работодателя основания расторжение договора", "tags": []},
        {"id": "b", "act": "Гражданский кодекс РФ", "article": "450",
         "part": "", "text": "изменение расторжение договора "
         "соглашение сторон", "tags": []},
        {"id": "c", "act": "Кодекс РФ об административных "
         "правонарушениях", "article": "30.3", "part": "1",
         "text": "жалоба постановление срок десять суток обжалование",
         "tags": []},
    ]
    kb = KnowledgeBase(chunks, use_embeddings=True)
    monkeypatch.setattr(
        kb, "_tfidf_ranked",
        lambda q: [(0.9, 0), (0.8, 1), (0.7, 2)])
    monkeypatch.setattr(kb, "_embedding_ranked", lambda q, n: [2, 0, 1])
    return kb


# --- Порядок после реранжирования: детерминированно, без модели -----

def test_rerank_order_follows_scorer_not_rrf(monkeypatch):
    # RRF даёт [A, C, B]; мок-скорер ставит C выше всех, B вторым:
    # итоговый порядок — [C, B, A], а не порядок слияния.
    kb = _three_chunk_kb(monkeypatch)
    fake = _FakeReranker([0.0, 5.0, 2.0])  # в порядке [A, C, B]
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=3)
    assert [r["id"] for r in results] == ["c", "b", "a"]
    assert len(fake.calls) == 1
    # реранкеру переданы ровно кандидаты слияния в порядке RRF [A, C, B]
    assert fake.calls[0][1] == [rag._chunk_embedding_text(kb.chunks[i])
                                for i in (0, 2, 1)]


def test_rerank_boost_after_rerank_flips_close_tie(monkeypatch):
    # Буст за номер статьи применяется ПОСЛЕ реранкера и решает
    # только близкую связку: разрыв в скорах реранкера — половина
    # буста, поэтому A (ст. 81, запрос «статья 81») обходит C.
    kb = _three_chunk_kb(monkeypatch)
    # Буст A: +10 за номер статьи и +2 за слово кодекса, оба делятся
    # на норму документа и умножаются на RERANK_BOOST_SCALE.
    boost_a = 12.0 / kb.doc_norms[0] * rag.RERANK_BOOST_SCALE
    fake = _FakeReranker([5.0 - boost_a / 2, 5.0, 0.0])  # [A, C, B]
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("статья 81 Трудовой кодекс", top_k=3)
    assert results[0]["id"] == "a"
    assert results[1]["id"] == "c"


def test_rerank_boost_does_not_override_large_gap(monkeypatch):
    # Тот же буст НЕ перекрывает реранкер при большом разрыве:
    # C впереди A на 5 логитов, буст ~0.1-0.5 его не догоняет.
    kb = _three_chunk_kb(monkeypatch)
    fake = _FakeReranker([0.0, 5.0, 2.0])  # [A, C, B]
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("статья 81 Трудовой кодекс", top_k=3)
    assert results[0]["id"] == "c"


def test_rerank_single_candidate_skips_scorer(monkeypatch):
    # Один кандидат — реранжировать нечего, скорер не вызывается.
    kb = KnowledgeBase([
        {"id": "only", "act": "Трудовой кодекс РФ", "article": "81",
         "part": "1", "text": "увольнение работника", "tags": []},
    ], use_embeddings=True)
    monkeypatch.setattr(kb, "_tfidf_ranked", lambda q: [(0.9, 0)])
    monkeypatch.setattr(kb, "_embedding_ranked", lambda q, n: [0])
    fake = _FakeReranker([9.9])
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=1)
    assert [r["id"] for r in results] == ["only"]
    assert fake.calls == []


# --- Fallback без модели ----------------------------------------------

def test_fallback_without_model_matches_phase3(reset_reranker, monkeypatch):
    # Файлов модели нет: путь ведёт в никуда -> реранкер недоступен,
    # поиск возвращает ровно то же, что гибрид без реранкера.
    monkeypatch.setattr(rag, "RERANKER_MODEL", "/nonexistent/model.onnx")
    assert rag._get_reranker() is None
    hybrid = KnowledgeBase(use_reranker=False)
    reranked = KnowledgeBase()
    for q in ("В какой срок можно обжаловать штраф?",
              "Работодатель задерживает зарплату. Куда жаловаться?",
              "статья 81 Трудовой кодекс"):
        got = [(c["act"], c["article"], str(c.get("part")))
               for c in reranked.search(q, top_k=5)]
        want = [(c["act"], c["article"], str(c.get("part")))
                for c in hybrid.search(q, top_k=5)]
        assert got == want, q


def test_fallback_env_kill_switch(reset_reranker, monkeypatch):
    monkeypatch.setenv("LAWYERAI_DISABLE_RERANKER", "1")
    assert rag._get_reranker() is None
    kb = KnowledgeBase()
    assert kb.search("В какой срок можно обжаловать штраф?", top_k=3)


def test_fallback_use_reranker_false_keeps_phase3_scores(reset_reranker):
    # use_reranker=False — тот же гибрид Фазы 3: контрольный вопрос
    # про обжалование находит КоАП 30.3 ч. 1, как до Фазы 4.
    kb = KnowledgeBase(use_reranker=False)
    results = kb.search(
        "В какой срок можно подать жалобу на постановление по делу "
        "об административном правонарушении?", top_k=5)
    assert results
    assert any(r["article"] == "30.3" and str(r.get("part")) == "1"
               for r in results)


# --- Интеграция с реальной моделью ------------------------------------

@needs_model
def test_reranker_loads_and_scores():
    rr = rag._get_reranker()
    assert rr is not None and rr.available
    q = "В какой срок можно обжаловать штраф?"
    texts = [
        "Жалоба на постановление по делу об административном "
        "правонарушении может быть подана в течение десяти суток "
        "со дня вручения или получения копии постановления.",
        "Трудовой договор может быть расторгнут работодателем "
        "в случае ликвидации организации.",
    ]
    scores = rr.score(q, texts)
    assert scores.shape == (2,)
    assert np.isfinite(scores).all()
    # релевантный текст заметно выше нерелевантного
    assert scores[0] > scores[1] + 1.0


@needs_model
def test_reranker_score_empty_input():
    rr = rag._get_reranker()
    assert rr.score("запрос", []).shape == (0,)


@needs_model
def test_reranked_search_finds_koap_30_3_part1():
    results = get_kb().search(
        "Меня оштрафовали за нарушение, с которым я не согласен. "
        "Срок обжалования?", top_k=5)
    assert any(r["article"] == "30.3" and str(r.get("part")) == "1"
               for r in results)


@needs_model
def test_reranked_article_boost_after_rerank():
    # Явный запрос «статья 81» после реранжирования по-прежнему
    # ставит ТК 81 на top-1 (буст после реранкера сохранён).
    results = get_kb().search("статья 81 Трудовой кодекс", top_k=5)
    assert results
    assert results[0]["article"] == "81"
    assert "Трудовой" in results[0]["act"]
