"""Фаза 6: полнотекстовый поиск SQLite FTS5 (идея №9 из IDEAS.md).

- Индекс строится и находит чанк по запросу в другой словоформе
  (лемматизация pymorphy3 + префикс-4 — тот же поток токенов, что у
  TF-IDF; русский стемминг отдельно не нужен).
- Fallback: при недоступности FTS5 в сборке sqlite3 (мок connect)
  и при kill-switch LAWYERAI_DISABLE_FTS5=1 поиск молча идёт
  чистым TF-IDF, без падения и с теми же ответами.
- Релевантность на контрольном наборе (первые 80 in-KB вопросов +
  10 контрольных из backend/tests/rag_eval.jsonl) не хуже чистого
  TF-IDF на том же KB.
- Скорость: p95 лексической ступени (kb.search без эмбеддингов
  и реранкера — то, что меняет Фаза 6) по всем 322 вопросам
  < 100 мс, медиана < 50 мс; замер ~6 мс на 703 чанках.
  Полный поиск с моделями — сотни мс на любом CPU, и FTS5
  на него не влияет, поэтому он здесь не замеряется.
- API /lawyer/search возвращает те же поля, что и раньше.
"""
import importlib.util
import json
import sqlite3
import statistics
import time
from pathlib import Path

import pytest

import app.rag as rag
from app.rag import KnowledgeBase

_SMALL_CHUNKS = [
    {"id": "a", "act": "Трудовой кодекс РФ", "article": "81", "part": "1",
     "text": "увольнение работника по инициативе работодателя "
             "основания расторжение договора", "tags": []},
    {"id": "b", "act": "Гражданский кодекс РФ", "article": "450", "part": "",
     "text": "изменение расторжение договора соглашение сторон",
     "tags": []},
]


def _load_eval():
    """Метрики и матчинг ожидаемых статей — те же, что в скрипте
    backend/scripts/rag_eval.py (один источник истины для eval)."""
    path = Path(__file__).resolve().parent.parent / "scripts" / "rag_eval.py"
    spec = importlib.util.spec_from_file_location("rag_eval", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = [json.loads(line)
            for line in (Path(__file__).resolve().parent
                         / "rag_eval.jsonl").read_text(
                             encoding="utf-8").splitlines() if line.strip()]
    return mod, rows


@pytest.fixture(scope="module")
def real_kb():
    """Полная база (703 чанка) один раз на модуль."""
    kb = KnowledgeBase()
    assert kb.n == 703, f"unexpected KB size: {kb.n}"
    return kb


# --- Индекс и словоформы -------------------------------------------------

def test_fts5_index_builds_and_finds_other_word_form():
    kb = KnowledgeBase(_SMALL_CHUNKS)
    assert kb.fts_available is True
    # «уволили» — другая форма, чем «увольнение» в чанке: лемма
    # «уволить» + префикс-4 «увол» находят чанк через FTS5.
    results = kb.search("меня уволили", top_k=2)
    assert results and results[0]["id"] == "a"
    # Чанк без совпадений не всплывает первым.
    assert kb.search("соглашение сторон", top_k=1)[0]["id"] == "b"


def test_fts5_rebuild_on_second_build_index_does_not_crash():
    # reload()/_build_index() повторно: старый коннект закрывается,
    # новый строится по текущим чанкам.
    kb = KnowledgeBase(_SMALL_CHUNKS)
    kb._build_index()
    assert kb.fts_available is True
    assert kb.search("меня уволили", top_k=1)[0]["id"] == "a"


# --- Fallback ------------------------------------------------------------

def test_fts5_disabled_by_env_falls_back_to_tfidf(monkeypatch):
    kb_fts = KnowledgeBase(_SMALL_CHUNKS)
    assert kb_fts.fts_available is True
    monkeypatch.setenv("LAWYERAI_DISABLE_FTS5", "1")
    kb_plain = KnowledgeBase(_SMALL_CHUNKS)
    assert kb_plain.fts_available is False
    for q in ("меня уволили", "соглашение сторон",
              "расторжение договора"):
        got = [r["id"] for r in kb_plain.search(q, top_k=2)]
        want = [r["id"] for r in kb_fts.search(q, top_k=2)]
        assert got == want, q


def test_fts5_unavailable_falls_back_to_tfidf(monkeypatch):
    """Сборка sqlite3 без FTS5: connect падает — поиск живёт
    на чистом TF-IDF. Проба кэшируется в модуле, поэтому флаги
    сбрасываются вручную и возвращаются после теста."""
    old_checked, old_ok = rag._FTS5_CHECKED, rag._FTS5_OK
    rag._FTS5_CHECKED = False
    rag._FTS5_OK = False
    try:
        def _boom(*args, **kwargs):
            raise sqlite3.Error("no FTS5 in this build")

        monkeypatch.setattr(rag.sqlite3, "connect", _boom)
        kb = KnowledgeBase(_SMALL_CHUNKS)
        assert kb.fts_available is False
        results = kb.search("меня уволили", top_k=1)
        assert results and results[0]["id"] == "a"
    finally:
        rag._FTS5_CHECKED, rag._FTS5_OK = old_checked, old_ok


def test_fts5_query_failure_falls_back_to_tfidf(monkeypatch):
    """Упавший запрос к FTS5 (например, закрытый коннект) — тоже
    чистый TF-IDF, а не исключение из search()."""
    kb = KnowledgeBase(_SMALL_CHUNKS)
    assert kb.fts_available is True
    kb._fts_conn.close()
    results = kb.search("меня уволили", top_k=1)
    assert results and results[0]["id"] == "a"


# --- Релевантность и скорость на реальной базе ---------------------------

def test_fts5_relevance_not_worse_than_tfidf(real_kb, monkeypatch):
    ev, rows = _load_eval()
    subset = ([r for r in rows if r.get("in_kb", True)][:80]
              + [r for r in rows if r.get("source") == "control"])
    assert len(subset) == 90
    assert real_kb.fts_available is True

    def _metrics(kb):
        ranks = [ev.first_hit_rank(kb.search(r["question"], top_k=5),
                                   r["expected"]) for r in subset]
        return ev.metrics(ranks)

    fts = _metrics(real_kb)
    # Тот же KB, но с отключённым FTS5 — чистый TF-IDF:
    # _fts5_candidates -> None заставляет _tfidf_ranked идти в
    # _tfidf_ranked_pure (ровно production-fallback).
    monkeypatch.setattr(real_kb, "_fts5_candidates", lambda q: None)
    tfidf = _metrics(real_kb)
    assert fts["recall@3"] >= tfidf["recall@3"]
    assert fts["recall@5"] >= tfidf["recall@5"]
    assert fts["mrr"] >= tfidf["mrr"]


def test_fts5_search_p95_under_100ms():
    _, rows = _load_eval()
    # Лексическая ступень без моделей: полный kb.search с эмбеддингами
    # и реранкером — это сотни мс на любом CPU (медиана 657 мс на этой
    # VM), и FTS5 на него не влияет. Замеряется то, что меняет Фаза 6:
    # токенизация + FTS5 + TF-IDF + бусты.
    kb = KnowledgeBase(use_embeddings=False, use_reranker=False)
    assert kb.fts_available is True
    for row in rows[:5]:  # прогрев: леммы, FTS5-план, кэши
        kb.search(row["question"], top_k=5)
    times = []
    for row in rows:
        t0 = time.perf_counter()
        kb.search(row["question"], top_k=5)
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    p95 = times[min(len(times) - 1, int(0.95 * len(times)))]
    assert statistics.median(times) < 50, statistics.median(times)
    assert p95 < 100, p95


# --- API -----------------------------------------------------------------

def test_lawyer_search_api_fields_unchanged(client, user_headers):
    headers, _ = user_headers
    r = client.post("/api/lawyer/search",
                    json={"query": "увольнение ст 81"}, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"results", "whitelist", "provider", "web_search",
                         "search_backend", "p3"}
    assert body["search_backend"] == "rag"
    assert body["results"]
    kb_results = [x for x in body["results"]
                  if x.get("source") == "База знаний"]
    assert kb_results, body["results"][:2]
    first = kb_results[0]
    assert set(first) >= {"title", "act", "article", "snippet", "url",
                          "source", "date", "priority",
                          "needs_primary_verification"}
    assert first["article"] == "81" and "Трудовой" in first["act"]
