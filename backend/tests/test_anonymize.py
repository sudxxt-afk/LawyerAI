from app.anonymize import anonymize, anonymize_for_llm, contains_personal_data

TEXT = ("Иванов Иван Иванович, паспорт 12 34 567890, ИНН 500100732259, "
        "СНИЛС 112-233-445 95, телефон +7 900 123-45-67, "
        "email ivan@example.com, юрлицо ИНН 7707083893")


def test_anonymize_masks_everything():
    out = anonymize(TEXT)
    for secret in ("12 34 567890", "500100732259", "112-233-445 95",
                   "+7 900 123-45-67", "ivan@example.com", "7707083893"):
        assert secret not in out, secret
    assert "[ПАСПОРТ]" in out
    assert "[ИНН]" in out
    assert "[СНИЛС]" in out
    assert "[ТЕЛЕФОН]" in out
    assert "[EMAIL]" in out


def test_contains_personal_data():
    assert contains_personal_data(TEXT) is True
    assert contains_personal_data("Обычный текст без данных") is False


def test_anonymize_for_llm_masks_user_fields():
    class U:
        name = "Иванов Иван Иванович"
        phone = "+7 900 123-45-67"
        email = "ivan@example.com"
        inn = "500100732259"

    out = anonymize_for_llm("Меня зовут Иванов Иван Иванович", U())
    assert "Иванов Иван Иванович" not in out


def test_llm_never_sends_raw_personal_data():
    # outbound messages are anonymized inside chat_complete path
    from app.llm import _anonymize_messages

    msgs = [{"role": "system", "content": "sys"},
            {"role": "user", "content": TEXT}]
    out = _anonymize_messages(msgs)
    assert out[0]["content"] == "sys"
    assert "500100732259" not in out[1]["content"]
    assert "ivan@example.com" not in out[1]["content"]
