"""Фаза 5: HyDE — гипотетический документ перед поиском (app/rag.py).

- Mock-режим (нет ключа OpenRouter): HyDE молча выключен, поиск
  работает ровно как раньше, LLM не вызывается вообще.
- При доступном LLM: черновик генерируется дешёвой моделью
  (task='hyde' -> CHEAP_MODEL), его эмбеддинг ищется так же, как
  эмбеддинг вопроса, кандидаты сливаются RRF до реранкера.
- Слияние без дублей: каждый индекс встречается в слиянии один раз
  (дедупликация — в самом rrf_fuse).
- Флаг HYDE_ENABLED=false и kill-switch LAWYERAI_DISABLE_HYDE=1
  выключают HyDE; use_hyde=False — то же на уровне KnowledgeBase.
- Любая ошибка LLM (таймаут, ошибка API) — молчаливый откат на
  обычный поиск, без падения запроса.
- Без эмбеддингов (TF-IDF-fallback) черновик вообще не генерируется.

HyDE-on вживую замерить нельзя без ключа OpenRouter (его нет в VM):
здесь — моки LLM и зафиксированные ранги, как в test_rag_rerank.py.
"""
import numpy as np
import pytest

import app.llm as llm
import app.rag as rag
from app.rag import KnowledgeBase


class _FakeReranker:
    """Мок-скорер: равные логиты всем кандидатам, порядок слияния
    сохраняется; вызовы фиксируются, чтобы проверить вход реранкера."""

    def __init__(self):
        self.available = True
        self.calls = []

    def score(self, query, texts):
        self.calls.append((query, list(texts)))
        return np.zeros(len(texts), dtype=np.float32)


def _four_chunk_kb(monkeypatch):
    """KB из 4 чанков с зафиксированными TF-IDF- и эмбеддинг-рангами.

    TF-IDF: [A, B, C] (D — 0.0, вне top-20); эмбеддинги вопроса:
    [A, B, C]. Без HyDE слияние — [A, B, C].
    Эмбеддинги черновика: [D, C, A] — HyDE продвигает C выше B
    и втягивает D в кандидаты. RRF (k=60) с HyDE:
    A = 1/61+1/61+1/63, C = 1/63+1/63+1/62, B = 1/62+1/62,
    D = 1/61 -> порядок [A, C, B, D].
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
        {"id": "d", "act": "Трудовой кодекс РФ", "article": "142",
         "part": "", "text": "задержка выплата заработная плата "
         "работодатель ответственность", "tags": []},
    ]
    kb = KnowledgeBase(chunks, use_embeddings=True)
    monkeypatch.setattr(
        kb, "_tfidf_ranked",
        lambda q: [(0.9, 0), (0.8, 1), (0.7, 2), (0.0, 3)])
    monkeypatch.setattr(
        kb, "_embedding_ranked",
        lambda q, n: [0, 1, 2] if q == "тестовый запрос" else [3, 2, 0])
    return kb


@pytest.fixture()
def llm_available(monkeypatch):
    """Сделать llm.is_mock_mode() == False (ключ есть) без реальных
    вызовов: сам chat_complete мокается в каждом тесте отдельно."""
    monkeypatch.setattr(llm, "API_KEY", "sk-test-key")
    assert not llm.is_mock_mode()


@pytest.fixture()
def draft_spy(monkeypatch):
    """Мок _generate_hyde_draft: возвращает canned-черновик,
    фиксирует вызовы. Возвращает (calls,).

    NOTE (M-S9, 2026-11-29): _generate_hyde_draft now returns
    (draft, usage) — the HyDE call is a real model call whose tokens
    are counted — so the fake returns the same tuple shape.
    """
    calls = []

    def _fake(query):
        calls.append(query)
        return (("Гипотетический ответ: работник вправе требовать "
                 "выплату задержанной зарплаты и обжаловать действия "
                 "работодателя в установленный срок."),
                {"prompt_tokens": 10, "completion_tokens": 5,
                 "total_tokens": 15})

    monkeypatch.setattr(rag, "_generate_hyde_draft", _fake)
    return calls


# --- Mock-режим: HyDE выключен, LLM не вызывается --------------------

def test_hyde_disabled_in_mock_mode(monkeypatch):
    # В тестовом окружении ключа нет (conftest: OPENROUTER_API_KEY="").
    monkeypatch.setattr(llm, "API_KEY", "")
    assert llm.is_mock_mode()
    assert rag.hyde_available() is False
    # Любой вызов LLM здесь — ошибка теста, а не fallback.
    monkeypatch.setattr(llm, "chat_complete",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("LLM must not be called")))
    kb = _four_chunk_kb(monkeypatch)
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=4)
    # Ровно обычный поиск: [A, B, C], D не втянут, дублей нет.
    assert [r["id"] for r in results] == ["a", "b", "c"]
    assert len({r["id"] for r in results}) == len(results)
    assert len(fake.calls) == 1


def test_hyde_not_called_without_embeddings(monkeypatch, llm_available):
    # TF-IDF-fallback: эмбеддинги недоступны — черновик не нужен,
    # LLM не вызывается даже при доступном ключе.
    monkeypatch.setattr(llm, "chat_complete",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("LLM must not be called")))
    kb = KnowledgeBase([{"id": "only", "act": "Трудовой кодекс РФ",
                         "article": "81", "part": "1",
                         "text": "увольнение работника", "tags": []}],
                       use_embeddings=False)
    assert kb.search("увольнение работника", top_k=1)


# --- HyDE включён: слияние до реранкера, без дублей -------------------

def test_hyde_enabled_with_llm_mock(monkeypatch, llm_available, draft_spy):
    assert rag.hyde_available() is True
    kb = _four_chunk_kb(monkeypatch)
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=4)
    # Черновик сгенерирован ровно один раз, по исходному вопросу.
    assert draft_spy == ["тестовый запрос"]
    # Слияние [A, C, B, D]: C продвинут выше B, D втянут HyDE.
    assert [r["id"] for r in results] == ["a", "c", "b", "d"]
    assert len({r["id"] for r in results}) == len(results)
    # Реранкеру переданы ровно кандидаты слияния, в порядке RRF.
    assert len(fake.calls) == 1
    assert fake.calls[0][1] == [rag._chunk_embedding_text(kb.chunks[i])
                                for i in (0, 2, 1, 3)]


def test_hyde_draft_uses_cheap_model(monkeypatch, llm_available):
    # Черновик идёт через chat_complete с task='hyde' — дешёвая модель.
    seen = {}

    def _fake_chat(messages, **kwargs):
        seen.update(kwargs)
        seen["messages"] = messages
        return ("Краткий гипотетический ответ.", {})

    monkeypatch.setattr(llm, "chat_complete", _fake_chat)
    assert llm.route_task("hyde") == llm.CHEAP_MODEL
    # NOTE (M-S9, 2026-11-29): _generate_hyde_draft returns
    # (draft, usage) now — the usage is counted in the answer's tokens.
    draft, usage = rag._generate_hyde_draft("Меня уволили. Что делать?")
    assert draft == "Краткий гипотетический ответ."
    assert usage == {}
    assert seen.get("task") == "hyde"
    # Промпт — короткий ответ «как если бы знал закон», без требования
    # номеров статей: черновик не должен их выдумывать.
    assert "2–4 предложения" in seen["messages"][0]["content"]
    assert "Не придумывай номера статей" in seen["messages"][0]["content"]


# --- Флаги выключают HyDE ----------------------------------------------

def test_hyde_kill_switch_disables(monkeypatch, llm_available, draft_spy):
    monkeypatch.setenv("LAWYERAI_DISABLE_HYDE", "1")
    assert rag.hyde_available() is False
    kb = _four_chunk_kb(monkeypatch)
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=4)
    assert draft_spy == []  # черновик не генерировался
    assert [r["id"] for r in results] == ["a", "b", "c"]


def test_hyde_config_flag_disables(monkeypatch, llm_available, draft_spy):
    monkeypatch.setattr(rag.config, "HYDE_ENABLED", False)
    assert rag.hyde_available() is False
    kb = _four_chunk_kb(monkeypatch)
    # Мок-реранкер с равными скорами: порядок — чистый порядок RRF,
    # иначе настоящий реранкер (есть в VM) переупорядочит кандидатов.
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=4)
    assert draft_spy == []
    assert [r["id"] for r in results] == ["a", "b", "c"]


def test_hyde_use_hyde_false_disables(monkeypatch, llm_available, draft_spy):
    kb = _four_chunk_kb(monkeypatch)
    kb.use_hyde = False
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    results = kb.search("тестовый запрос", top_k=4)
    assert draft_spy == []
    assert [r["id"] for r in results] == ["a", "b", "c"]


# --- Ошибка LLM: молчаливый откат ---------------------------------------

def test_hyde_llm_error_falls_back(monkeypatch, llm_available):
    # chat_complete падает (таймаут / ошибка API) — поиск возвращает
    # ровно то же, что обычный поиск без HyDE, без исключения.
    def _boom(*args, **kwargs):
        raise RuntimeError("OpenRouter timeout")

    monkeypatch.setattr(llm, "chat_complete", _boom)
    kb = _four_chunk_kb(monkeypatch)
    plain = KnowledgeBase(kb.chunks, use_embeddings=True, use_hyde=False)
    monkeypatch.setattr(
        plain, "_tfidf_ranked",
        lambda q: [(0.9, 0), (0.8, 1), (0.7, 2), (0.0, 3)])
    monkeypatch.setattr(
        plain, "_embedding_ranked", lambda q, n: [0, 1, 2])
    # Мок-реранкер с равными скорами, чтобы порядок не зависел от
    # настоящего реранкера (есть в VM): проверяется эквивалентность
    # отката, а не качество реранжирования.
    fake = _FakeReranker()
    monkeypatch.setattr(rag, "_get_reranker", lambda: fake)
    got = [(r["id"], r["score"]) for r in kb.search("тестовый запрос",
                                                    top_k=4)]
    want = [(r["id"], r["score"]) for r in plain.search("тестовый запрос",
                                                        top_k=4)]
    assert got == want
    assert [r for r, _ in got] == ["a", "b", "c"]


def test_generate_hyde_draft_none_on_empty_and_error(monkeypatch,
                                                    llm_available):
    monkeypatch.setattr(llm, "chat_complete",
                        lambda *a, **k: ("   ", {}))
    # NOTE (M-S9, 2026-11-29): the failure value is (None, usage) now —
    # _generate_hyde_draft returns (draft, usage). An empty draft still
    # carries the (empty) usage dict; only an LLM error yields None usage.
    assert rag._generate_hyde_draft("вопрос") == (None, {})
    monkeypatch.setattr(llm, "chat_complete",
                        lambda *a, **k: (_ for _ in ()).throw(
                            ValueError("bad response")))
    assert rag._generate_hyde_draft("вопрос") == (None, None)
