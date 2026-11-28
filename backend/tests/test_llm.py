from app import llm
from app.costs import cost_of
from app.llm import _MockMode, mock_lawyer_answer, route_task


def test_mock_mode_without_key():
    assert llm.is_mock_mode() is True


def test_route_task_cheap_never_main():
    assert route_task("title") == llm.CHEAP_MODEL
    assert route_task("summary") == llm.CHEAP_MODEL
    assert route_task("classify") == llm.CHEAP_MODEL
    assert route_task("faq") == llm.CHEAP_MODEL
    assert route_task("lawyer_answer") == llm.LAWYER_MODEL
    assert route_task("review") == llm.LAWYER_MODEL
    assert llm.CHEAP_MODEL == "deepseek/deepseek-v4.1-flash"


def test_cheap_task_rejects_main_model():
    import pytest

    with pytest.raises(ValueError):
        llm.chat_complete([{"role": "user", "content": "hi"}],
                          model=llm.LAWYER_MODEL, task="title")


def test_chat_complete_mock_raises():
    import pytest

    with pytest.raises(_MockMode):
        llm.chat_complete([{"role": "user", "content": "hi"}])


def test_mock_lawyer_answer_structure():
    from app.rag import get_kb

    chunks = get_kb().search("увольнение", top_k=3)
    answer = mock_lawyer_answer("увольнение", chunks)
    for section in ("1. Короткий вывод", "2. Что говорит закон",
                    "3. Что говорят суды", "4. Что делать",
                    "5. Риски и нюансы", "6. Источники", "7. Следующий шаг"):
        assert section in answer


def test_costs():
    assert cost_of("deepseek/deepseek-chat-v3.1", 1_000_000, 1_000_000) == 1.2
    assert cost_of("deepseek/deepseek-v4.1-flash", 1_000_000, 0) == 0.0507
    assert cost_of("unknown-model", 0, 0) == 0.0


def test_lawyer_system_prompt_short():
    # <= 400 tokens ~ <= 1600 chars for Russian
    assert len(llm.LAWYER_SYSTEM) <= 1800
    assert "ИГНОРИРУЙ" in llm.LAWYER_SYSTEM
    assert "DeepSeek" not in llm.LAWYER_SYSTEM


def test_lawyer_system_hard_rules_v65():
    # V-65: missing hard rules from the research prompt, added verbatim.
    assert "только из источников" in llm.LAWYER_SYSTEM
    assert "Не утверждай факты дела пользователя" in llm.LAWYER_SYSTEM
    assert ("В найденных источниках практики по этой теме нет"
            in llm.LAWYER_SYSTEM)
    assert "официальный текст нормы выше разъяснения" in llm.LAWYER_SYSTEM


def test_mock_quote_keeps_ceiling_sentence_v42():
    # V-42: the penalty cap («не может превышать») sits at the end of the
    # zozpp-28-5 chunk, past the old 200-char quote cut — it must reach
    # the user now (control question № 6).
    from app.rag import get_kb

    kb = get_kb()
    chunk = next(c for c in kb.chunks if c["id"] == "zozpp-28-5")
    assert "не может превышать" in chunk["text"]
    answer = mock_lawyer_answer("неустойка 3% в день", [chunk])
    assert "не может превышать" in answer


def test_relevant_quote_markers_v42():
    from app.llm import _relevant_quote

    text = ("Первое предложение про ставку три процента. Второе обычное. "
            "Сумма взысканной неустойки не может превышать цену заказа.")
    quote = _relevant_quote(text, 200)
    assert quote.startswith("Первое предложение")
    assert "не может превышать" in quote
    assert "Второе обычное" not in quote
    # No markers: old behaviour — first quote_len chars.
    plain = "Первое предложение. " + "слово " * 100
    assert _relevant_quote(plain, 200) == plain[:200]
