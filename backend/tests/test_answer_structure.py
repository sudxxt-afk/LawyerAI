"""Idea #26: lawyer-answer structure post-check (7 sections).

The system prompt requires exactly 7 sections, but nothing verified
the model actually kept them. ``check_answer_structure`` finds which
sections are missing as headers; ``_lawyer_answer`` retries once with
a repair instruction in real mode (mock answers are already structured).
"""
import pytest

from app import llm
from app.llm import mock_lawyer_answer
from app.rag import LAWYER_SECTIONS, check_answer_structure, get_kb
from app.routers.chats import _lawyer_answer

GOOD = (
    "1. Короткий вывод\nИтог.\n\n"
    "2. Что говорит закон\nНормы.\n\n"
    "3. Что говорят суды\nПрактика.\n\n"
    "4. Что делать\nШаги.\n\n"
    "5. Риски и нюансы\nРиски.\n\n"
    "6. Источники\nСписок.\n\n"
    "7. Следующий шаг\nДействие."
)

# Same answer without sections 3 ("Что говорят суды") and 5 ("Риски и нюансы").
BAD = (
    "1. Короткий вывод\nИтог.\n\n"
    "2. Что говорит закон\nНормы.\n\n"
    "4. Что делать\nШаги.\n\n"
    "6. Источники\nСписок.\n\n"
    "7. Следующий шаг\nДействие."
)

_USAGE = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}


def test_all_sections_present():
    assert check_answer_structure(GOOD) == []


def test_markdown_and_bold_headers():
    text = (
        "## 1. Короткий вывод\nИтог.\n\n"
        "**2. Что говорит закон**\nНормы.\n\n"
        "3) Что говорят суды\nПрактика.\n\n"
        "4. Что делать (шаги)\nШаги.\n\n"
        "5. Риски и нюансы:\nРиски.\n\n"
        "6. Источники (дата обращения 30.11.2026)\nСписок.\n\n"
        "7. Следующий шаг\nДействие."
    )
    assert check_answer_structure(text) == []


def test_missing_sections_reported_in_order():
    assert check_answer_structure(BAD) == ["Что говорят суды", "Риски и нюансы"]


def test_empty_and_non_text_missing_all():
    assert check_answer_structure("") == list(LAWYER_SECTIONS)
    assert check_answer_structure("   \n  ") == list(LAWYER_SECTIONS)
    assert check_answer_structure(None) == list(LAWYER_SECTIONS)


def test_body_mention_is_not_a_header():
    # Every section title is mentioned in running text, none as a header.
    text = (
        "Короткий вывод такой: надо понять, что делать дальше.\n"
        "Что говорит закон — разберём ниже, а что говорят суды — неизвестно.\n"
        "Риски и нюансы обсудим позже, источники пока не собраны.\n"
        "Следующий шаг будет понятен после проверки фактов.\n"
    )
    assert check_answer_structure(text) == list(LAWYER_SECTIONS)


def test_case_insensitive():
    text = GOOD.replace("Короткий вывод", "короткий вывод").replace(
        "Что говорит закон", "ЧТО ГОВОРИТ ЗАКОН")
    assert check_answer_structure(text) == []


def test_mock_answer_passes_structure():
    chunks = get_kb().search("увольнение", top_k=3)
    for style in ("simple", "detailed"):
        assert check_answer_structure(
            mock_lawyer_answer("увольнение", chunks, style=style)) == []


def _fake_chat_complete_factory(answers, calls):
    def fake(messages, model=None, **kwargs):
        # With RAG models available, kb.search() runs a HyDE draft via
        # chat_complete(task="hyde") before the lawyer answer: the fake
        # must not count it or eat an answer from the sequence.
        if kwargs.get("task") == "hyde":
            return "гипотетический документ", dict(_USAGE)
        calls.append(messages)
        return answers.pop(0), dict(_USAGE)
    return fake


def test_lawyer_answer_repairs_structure_once(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "API_KEY", "test-key")
    monkeypatch.setattr(
        llm, "chat_complete",
        _fake_chat_complete_factory([BAD, GOOD], calls))
    answer, *_ = _lawyer_answer("увольнение", get_kb(), None, "quick")
    assert answer == GOOD
    assert len(calls) == 2
    # The repair instruction names the missing sections.
    assert "Что говорят суды" in calls[1][-1]["content"]
    assert "Риски и нюансы" in calls[1][-1]["content"]


def test_lawyer_answer_no_retry_when_structured(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "API_KEY", "test-key")
    monkeypatch.setattr(
        llm, "chat_complete",
        _fake_chat_complete_factory([GOOD], calls))
    answer, *_ = _lawyer_answer("увольнение", get_kb(), None, "quick")
    assert answer == GOOD
    assert len(calls) == 1


def test_lawyer_answer_keeps_first_when_repair_fails(monkeypatch):
    calls = []

    def fake(messages, model=None, **kwargs):
        # HyDE draft (see _fake_chat_complete_factory): not a lawyer
        # answer call, must not consume the sequence or count.
        if kwargs.get("task") == "hyde":
            return "гипотетический документ", dict(_USAGE)
        calls.append(messages)
        if len(calls) == 1:
            return BAD, dict(_USAGE)
        raise RuntimeError("openrouter down")

    monkeypatch.setattr(llm, "API_KEY", "test-key")
    monkeypatch.setattr(llm, "chat_complete", fake)
    answer, *_ = _lawyer_answer("увольнение", get_kb(), None, "quick")
    assert answer == BAD
    assert len(calls) == 2


def test_lawyer_answer_mock_mode_does_not_call_llm(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("chat_complete must not be called in mock mode")

    monkeypatch.setattr(llm, "API_KEY", "")
    monkeypatch.setattr(llm, "chat_complete", boom)
    answer, *_ = _lawyer_answer("увольнение", get_kb(), None, "quick")
    assert check_answer_structure(answer) == []
