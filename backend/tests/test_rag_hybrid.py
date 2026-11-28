"""Фаза 3: гибрид эмбеддинги (e5-small, ONNX) + TF-IDF (app/rag.py).

- Слияние RRF — чистая детерминированная функция, без модели.
- Fallback: модель недоступна -> поиск работает ровно как чистый
  TF-IDF (тот же порядок, те же статьи), без падения.
- Интеграция: с реальной моделью векторы чанков считаются, поиск
  находит КоАП 30.3 ч. 1 по вопросу про обжалование; кэш векторов
  переиспользуется при повторном старте (mtime файла не меняется).
  Интеграционные тесты пропускаются, если файлов модели нет в VM.
"""
import os

import pytest

import app.rag as rag
from app.rag import KnowledgeBase, get_kb, rrf_fuse

MODEL_MISSING = not (
    os.path.exists(rag.EMBEDDING_MODEL)
    and os.path.exists(rag.EMBEDDING_TOKENIZER))
needs_model = pytest.mark.skipif(
    MODEL_MISSING, reason="no embedding model files in this VM")


@pytest.fixture()
def reset_embedder(monkeypatch):
    """Сбросить синглтон эмбеддера до и после теста, чтобы падение
    в одном тесте не отравляло остальные тесты процесса."""
    monkeypatch.setattr(rag, "_embedder", None)
    monkeypatch.setattr(rag, "_embedder_tried", False)
    yield
    rag._embedder = None
    rag._embedder_tried = False


# --- RRF: детерминированно, без модели -------------------------------

def test_rrf_fuse_both_lists_win():
    # 20 — первый в TF-IDF и второй в эмбеддингах; 10 — первый только
    # в одном списке; 30 — второй только в одном списке.
    fused = rrf_fuse([[10, 20], [20, 30]])
    assert [idx for idx, _ in fused] == [20, 10, 30]
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)
    assert fused[1][1] == pytest.approx(1 / 61)
    assert fused[2][1] == pytest.approx(1 / 62)


def test_rrf_fuse_single_list_keeps_order():
    assert [idx for idx, _ in rrf_fuse([[5, 6, 7]])] == [5, 6, 7]


def test_rrf_fuse_rank1_in_both_beats_rank1_in_one():
    fused = rrf_fuse([[1, 2], [1, 3]])
    assert fused[0][0] == 1  # 1/61 + 1/61 > 1/61 + 1/62


def test_rrf_fuse_empty():
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []


def test_rrf_fuse_k_parameter():
    # k масштабирует скоры: ранг 1 при k=1 даёт 1/2, при k=60 — 1/61.
    assert rrf_fuse([[1]], k=1)[0][1] == pytest.approx(0.5)
    assert rrf_fuse([[1]], k=60)[0][1] == pytest.approx(1 / 61)


# --- Fallback без модели ----------------------------------------------

def test_fallback_without_model_matches_pure_tfidf(reset_embedder,
                                                   monkeypatch):
    # Модели нет: путь к файлу ведёт в никуда -> эмбеддер недоступен.
    monkeypatch.setattr(rag, "EMBEDDING_MODEL", "/nonexistent/model.onnx")
    hybrid = KnowledgeBase()
    hybrid.search("пробный запрос", top_k=1)  # триггер ленивой загрузки
    assert hybrid._ensure_embeddings() is None

    pure = KnowledgeBase(use_embeddings=False)
    for q in ("В какой срок можно обжаловать штраф?",
              "Работодатель задерживает зарплату. Куда жаловаться?",
              "статья 81 Трудовой кодекс"):
        got = [(c["act"], c["article"], str(c.get("part")))
               for c in hybrid.search(q, top_k=5)]
        want = [(c["act"], c["article"], str(c.get("part")))
                for c in pure.search(q, top_k=5)]
        assert got == want, q


def test_fallback_use_embeddings_false_matches_old_scores(reset_embedder):
    # use_embeddings=False — тот же TF-IDF + бусты, что и до Фазы 3:
    # контрольный вопрос про обжалование находит КоАП 30.3 ч. 1.
    kb = KnowledgeBase(use_embeddings=False)
    results = kb.search(
        "В какой срок можно подать жалобу на постановление по делу "
        "об административном правонарушении?", top_k=5)
    assert results
    assert results[0]["article"] == "30.3"
    assert str(results[0].get("part")) == "1"


def test_fallback_env_kill_switch(reset_embedder, monkeypatch):
    monkeypatch.setenv("LAWYERAI_DISABLE_EMBEDDINGS", "1")
    assert rag._get_embedder() is None
    kb = KnowledgeBase()
    assert kb._ensure_embeddings() is None
    assert kb.search("В какой срок можно обжаловать штраф?",
                     top_k=3)


# --- Интеграция с реальной моделью ------------------------------------

@needs_model
def test_embeddings_shape_and_norm():
    kb = get_kb()
    emb = kb._ensure_embeddings()
    assert emb is not None
    assert emb.shape == (len(kb.chunks), rag.EMBEDDING_DIM)
    import numpy as np
    norms = np.linalg.norm(emb, axis=1)
    assert ((norms > 0.99) & (norms < 1.01)).all()


@needs_model
def test_hybrid_finds_koap_30_3_part1():
    # Провал №15 Фазы 1 / контроль Фазы 2b: в ч. 1 только «жалоба»,
    # в вопросе — «обжалования». Гибрид держит ч. 1 в top-5.
    results = get_kb().search(
        "Меня оштрафовали за нарушение, с которым я не согласен. "
        "Срок обжалования?", top_k=5)
    assert any(r["article"] == "30.3" and str(r.get("part")) == "1"
               for r in results)


@needs_model
def test_hybrid_article_boost_after_fusion():
    # Буст за номер статьи применяется после RRF: явный запрос
    # «статья 81» ставит ТК 81 на top-1.
    results = get_kb().search("статья 81 Трудовой кодекс", top_k=5)
    assert results
    assert results[0]["article"] == "81"
    assert "Трудовой" in results[0]["act"]


@needs_model
def test_embeddings_cache_reused_on_restart():
    # Кэш: файл chunk_embeddings_<hash16>.npy; второй экземпляр KB
    # с теми же чанками не пересчитывает векторы (mtime не меняется).
    kb1 = KnowledgeBase()
    assert kb1._ensure_embeddings() is not None
    cache = os.path.join(
        rag.EMBEDDINGS_DIR,
        f"chunk_embeddings_{rag._chunks_hash(kb1.chunks)[:16]}.npy")
    assert os.path.exists(cache)
    mtime = os.path.getmtime(cache)
    kb2 = KnowledgeBase()
    assert kb2._ensure_embeddings() is not None
    assert os.path.getmtime(cache) == mtime


@needs_model
def test_hybrid_tiny_kb():
    # Гибрид работает и на маленьком наборе чанков (свой хеш кэша,
    # кэш основной базы не затирается — имя файла содержит хеш).
    kb = KnowledgeBase([
        {"id": "a", "act": "Трудовой кодекс РФ", "article": "81",
         "part": "1",
         "text": "Расторжение трудового договора по инициативе работодателя",
         "tags": []},
        {"id": "b", "act": "Гражданский кодекс РФ", "article": "450",
         "part": "",
         "text": "Изменение и расторжение договора по соглашению сторон",
         "tags": []},
    ])
    results = kb.search("увольнение по инициативе работодателя", top_k=2)
    assert results
    assert results[0]["article"] == "81"
    # Фаза 4: score — логит реранкера, может быть отрицательным;
    # инвариант — конечное число, порядок по убыванию.
    assert all("score" in r for r in results)
    scores = [r["score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    # Кэш основной базы на месте — маленький KB его не затёр.
    main_cache = os.path.join(
        rag.EMBEDDINGS_DIR,
        f"chunk_embeddings_{rag._chunks_hash(get_kb().chunks)[:16]}.npy")
    assert os.path.exists(main_cache)
