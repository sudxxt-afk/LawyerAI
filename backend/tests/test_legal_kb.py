"""Legal-KB fixes (branch feature/legal-kb-fixes, validation V-01–V-27).

Covers: fixed chunks, new control-set chunks, mock no-source behaviour,
bare/part citation checks, the 23-domain whitelist, the ConsultantPlus
schedule, paywall detection, P0-vs-P3 conflict priority, and the real
search provider (fetch is monkeypatched — no network in tests).
"""
from datetime import datetime, timezone, timedelta

from app.llm import LAWYER_SYSTEM, mock_lawyer_answer
from app.rag import KnowledgeBase, check_citations, get_kb, strip_invented_citations
from app.search import (
    WHITELIST, consultant_open_now, get_provider, is_blacklisted,
    is_whitelisted, looks_like_paywall, priority_of,
    requires_primary_verification, resolve_conflicts,
)

MSK = timezone(timedelta(hours=3))


def _kb():
    return get_kb()


def _by_id(kb, cid):
    for c in kb.chunks:
        if c.get("id") == cid:
            return c
    raise AssertionError(f"chunk {cid} missing")


# ---------------------------------------------------------------- V-01–V-13
def test_v01_gk196_not_gpk():
    kb = _kb()
    c = _by_id(kb, "gk-196")
    assert c["act"] == "Гражданский кодекс РФ (часть первая)"
    assert "исковой давности" in c["text"]
    assert "102073575" in c["source_url"]
    gpk = _by_id(kb, "gpk-196")
    assert gpk["act"] == "Гражданский процессуальный кодекс РФ"
    assert "оценивает доказательства" in gpk["text"]
    assert "исковой давности" not in gpk["text"]


def test_v02_gk1142_part3():
    kb = _kb()
    c = _by_id(kb, "gk-1142")
    assert c["act"] == "Гражданский кодекс РФ (часть третья)"
    assert "consultant.ru" in c["source_url"]
    assert "102058473" not in c["source_url"]  # old SK nd must be gone
    assert kb.find_article("Семейный кодекс РФ", "1142") is None
    # p.2 is the grandchildren sentence (verified live vs ConsultantPlus)
    c2 = _by_id(kb, "gk-1142-2")
    assert c2["part"] == "2"
    assert "по праву представления" in c2["text"]


def test_v03_v12_gk1235_part4_complete():
    kb = _kb()
    c = _by_id(kb, "gk-1235")
    assert c["act"] == "Гражданский кодекс РФ (часть четвёртая)"
    assert "102073575" not in c["source_url"]
    assert "только в пределах тех прав и теми способами" in c["text"]


def test_v04_nk_part2():
    kb = _kb()
    for cid in ("nk-333-19", "nk-333-36"):
        c = _by_id(kb, cid)
        assert c["act"] == "Налоговый кодекс РФ (часть вторая)"
        assert "102071208" not in c["source_url"]  # old NK pt.1 nd


def test_v05_jk155_fifteenth():
    c = _by_id(_kb(), "jk-155")
    assert "пятнадцатого числа" in c["text"]
    assert "десятого" not in c["text"]
    assert "договор управления" not in c["text"]


def test_v06_nk33319_full_scale():
    c = _by_id(_kb(), "nk-333-19")
    assert "4000 рублей" in c["text"]
    assert "900 000 рублей" in c["text"]
    assert "3000 рублей" in c["text"]  # non-property, individual
    assert "5000 рублей" in c["text"]  # divorce
    assert "20 000 рублей" in c["text"]  # non-property, organisation


def test_v07_nk33336_exemptions():
    # V-54 (legal-v3): ст. 333.36 разбита по пунктам — льготы живут в чанках
    # nk-333-36 (п. 1 + 1.1), nk-333-36-2 (п. 2), nk-333-36-3 (п. 3).
    kb = _kb()
    c1 = _by_id(kb, "nk-333-36")
    assert c1["part"] == "1"
    assert "специальной военной операции" in c1["text"]
    c2 = _by_id(kb, "nk-333-36-2")
    assert c2["part"] == "2"
    assert "по искам, связанным с нарушением прав потребителей" in c2["text"]
    c3 = _by_id(kb, "nk-333-36-3")
    assert c3["part"] == "3"
    assert "1 000 000 рублей" in c3["text"]  # p.3 threshold


def test_v08_zozpp28_5_cap():
    c = _by_id(_kb(), "zozpp-28-5")
    assert ("Сумма взысканной потребителем неустойки (пени) не может превышать "
            "цену отдельного вида выполнения работы (оказания услуги) "
            "или общую цену заказа") in c["text"]
    assert "более высокий размер неустойки (пени)" in c["text"]
    assert "вплоть до начала выполнения работы" in c["text"]


def test_v09_tk81_split_ch6_present():
    kb = _kb()
    c = _by_id(kb, "tk-81-6")
    assert c["article"] == "81" and c["part"] == "6"
    assert "временной нетрудоспособности" in c["text"]
    assert "в период пребывания в отпуске" in c["text"]
    assert kb.find_article("Трудовой кодекс РФ", "81", part="6") is not None
    assert kb.find_article("Трудовой кодекс РФ", "81", part="1") is not None


def test_v10_tk178_complete():
    # V-29 (legal-v3): ст. 178 приведена к действующей нумерации
    # (ФЗ-306 от 31.07.2025): ч. 1 — пособие, ч. 2 — второй месяц,
    # ч. 3 — третий месяц, ч. 4 — совместители, ч. 5 — 15 рабочих дней,
    # ч. 6 — единовременная компенсация, ч. 7 — до завершения ликвидации,
    # ч. 8 — двухнедельный заработок, ч. 9 — повышенные размеры.
    kb = _kb()
    ch1 = _by_id(kb, "tk-178")
    assert "выходное пособие в размере среднего месячного заработка" in ch1["text"]
    ch2 = _by_id(kb, "tk-178-2")
    assert "за второй месяц" in ch2["text"]
    ch3 = _by_id(kb, "tk-178-3")
    assert "за третий месяц" in ch3["text"]
    ch5 = _by_id(kb, "tk-178-5")
    assert "пятнадцати рабочих дней" in ch5["text"]
    ch6 = _by_id(kb, "tk-178-6")
    assert "двукратного среднего месячного заработка" in ch6["text"]
    ch8 = _by_id(kb, "tk-178-8")
    assert "двухнедельного среднего заработка" in ch8["text"]
    assert _by_id(kb, "tk-178-9")["part"] == "9"
    assert kb.find_article("Трудовой кодекс РФ", "178", part="4") is not None
    assert kb.find_article("Трудовой кодекс РФ", "178", part="7") is not None


def test_v11_gk401_complete():
    c = _by_id(_kb(), "gk-401")
    assert "Лицо признается невиновным" in c["text"]
    assert "приняло все меры для надлежащего исполнения обязательства" in c["text"]


def test_v13_partial_chunks_flagged():
    kb = _kb()
    for cid in ("zozpp-18", "zozpp-28"):
        c = _by_id(kb, cid)
        assert c.get("partial") is True
        assert c.get("partial_note")


# ------------------------------------------------------- new control-set chunks
def test_new_chunks_exist_exact():
    kb = _kb()
    assert kb.find_article("Трудовой кодекс РФ", "72") is not None
    assert kb.find_article("Трудовой кодекс РФ", "74", part="2") is not None
    assert kb.find_article("Трудовой кодекс РФ", "142", part="2") is not None
    assert kb.find_article("Трудовой кодекс РФ", "236") is not None
    assert kb.find_article("Трудовой кодекс РФ", "392", part="1") is not None
    assert kb.find_article("Гражданский кодекс РФ (часть вторая)", "1064",
                           part="1") is not None  # V-28: ст. 1064 — ГК ч. 2
    assert kb.find_article("Гражданский кодекс РФ (часть первая)", "210") is not None
    assert kb.find_article("Кодекс РФ об административных правонарушениях",
                           "30.3", part="1") is not None


def test_new_chunks_retrievable():
    kb = _kb()

    def top_has(query, article, part=None):
        res = kb.search(query, top_k=5)
        return any(r["article"] == article and
                   (part is None or r.get("part") == part) for r in res)

    assert top_has("уволили на больничном", "81", "6")
    assert top_has("задержка зарплаты приостановка работы", "142", "2")
    assert top_has("задержка зарплаты компенсация ключевая ставка", "236")
    assert top_has("изменение условий трудового договора", "72")
    assert top_has("срок обращения в суд увольнение один месяц", "392", "1")
    assert top_has("сосед залил квартиру возмещение вреда", "1064", "1")
    assert top_has("бремя содержания имущества собственник", "210")
    assert top_has("обжалование штрафа десять суток", "30.3", "1")


# ------------------------------------------------------------- llm mock (item 3)
def test_mock_no_sources_is_no_answer_only():
    answer = mock_lawyer_answer("любой вопрос", [])
    assert "В найденных источниках ответа на этот вопрос нет" in answer
    assert "общим положениям законодательства" not in answer
    # no invented sections 2-5, no generic advice
    assert "Что говорит закон" not in answer
    assert "Соберите документы" not in answer
    assert "Направьте письменное требование" not in answer


def test_lawyer_system_requires_edition_dates():
    assert "дату редакции фрагмента" in LAWYER_SYSTEM
    assert "действовавшую на дату события" in LAWYER_SYSTEM
    assert len(LAWYER_SYSTEM) <= 1800


# ------------------------------------------------------- citations (item 4, P1-4)
def test_bare_citation_blocked():
    kb = _kb()
    for text in ("По ст. 999 работник вправе требовать.",
                 "По ЗоЗПП ст. 999 потребитель вправе требовать возврат.",
                 "По ст. 999 ТК РФ работник вправе требовать."):
        invented = check_citations(text, kb)
        assert any(c["article"] == "999" for c in invented), text
    cleaned = strip_invented_citations(
        "По ст. 999 работник вправе требовать. Также применима ст. 25 ЗоЗПП.",
        kb)
    assert "999" not in cleaned
    assert "25" in cleaned


def test_part_check_blocks_missing_part():
    kb = KnowledgeBase([{"id": "x", "act": "Трудовой кодекс РФ",
                         "article": "81", "part": "1", "edition_date": "",
                         "text": "основания увольнения", "source_url": "",
                         "tags": []}])
    invented = check_citations("ТК РФ ст. 81 ч. 6.", kb)
    assert any(c["article"] == "81" and c.get("part") == "6"
               for c in invented)
    assert check_citations("ТК РФ ст. 81.", kb) == []
    # with the real KB, ч.6 exists now and must pass
    assert check_citations("ТК РФ ст. 81 ч. 6.", _kb()) == []


def test_find_article_exact_act_not_substring():
    kb = _kb()
    assert kb.find_article("Гражданский кодекс РФ (часть первая)",
                           "1235") is None
    assert kb.find_article("Гражданский кодекс РФ (часть четвёртая)",
                           "1235") is not None
    assert kb.find_article("Гражданский кодекс", "1235") is not None


# ------------------------------------------------------- whitelist (item 5, V-21)
def test_whitelist_23_domains():
    # Reconciled count: the task's enumerated list has 23 names, plus
    # garant.ru (research P3 source "base.garant.ru / garant.ru" covers two
    # domains; the pre-existing test_whitelist_includes_p3_sources requires
    # it) — 24 domains total.
    assert len(WHITELIST) == 24
    for d in ("pravo.gov.ru", "publication.pravo.gov.ru", "minjust.gov.ru",
              "rg.ru", "kremlin.ru", "government.ru", "duma.gov.ru",
              "council.gov.ru", "vsrf.ru", "ksrf.ru", "sudact.ru", "sudrf.ru",
              "kad.arbitr.ru", "ras.arbitr.ru", "nalog.gov.ru",
              "rostrud.gov.ru", "cbr.ru", "rospotrebnadzor.ru", "fssp.gov.ru",
              "mintrud.gov.ru", "minfin.gov.ru", "consultant.ru",
              "base.garant.ru", "garant.ru"):
        assert d in WHITELIST, d
    assert "судебныерешения.рф" not in WHITELIST
    assert is_blacklisted("https://судебныерешения.рф/x")
    assert is_whitelisted("https://pravo.gov.ru/x")
    assert not is_whitelisted("https://evil.example/x")


def test_priorities_and_sudact_verification():
    assert priority_of("https://pravo.gov.ru/x") == 0
    assert priority_of("https://vsrf.ru/x") == 1
    assert priority_of("https://sudact.ru/x") == 2
    assert priority_of("https://consultant.ru/x") == 3
    assert priority_of("https://pravo.gov.ru/x") < \
        priority_of("https://consultant.ru/x")
    assert requires_primary_verification("https://sudact.ru/act/1")
    assert not requires_primary_verification("https://pravo.gov.ru/x")


def test_p0_beats_p3_on_conflict():
    out = resolve_conflicts([
        {"act": "Трудовой кодекс РФ", "article": "81", "priority": 3,
         "url": "https://consultant.ru/x"},
        {"act": "Трудовой кодекс РФ", "article": "81", "priority": 0,
         "url": "https://pravo.gov.ru/x"},
        {"act": "Трудовой кодекс РФ", "article": "142", "priority": 0,
         "url": "https://pravo.gov.ru/y"},
    ])
    assert [r["article"] for r in out] == ["81", "142"]
    assert out[0]["url"].startswith("https://pravo.gov.ru")


# ------------------------------------------------- schedule + paywall (V-24)
def test_consultant_schedule():
    assert consultant_open_now(datetime(2026, 11, 27, 10, 0, tzinfo=MSK)) is False  # Fri
    assert consultant_open_now(datetime(2026, 11, 27, 21, 0, tzinfo=MSK)) is True
    assert consultant_open_now(datetime(2026, 11, 28, 10, 0, tzinfo=MSK)) is True  # Sat
    assert consultant_open_now(datetime(2026, 11, 29, 3, 0, tzinfo=MSK)) is True  # Sun


def test_consultant_schedule_transfer_days():
    # Тот же пробел, что в H1 для deadlines: перенесённые выходные дни
    # раньше не учитывались — consultant_open_now возвращал False днём
    # на 09.01.2026, хотя бесплатные тексты в праздник открыты круглые
    # сутки. Теперь расписание берётся из app.deadlines.is_non_working.
    # 09.01.2026 (пт) — выходной по переносу № 1466 (3 янв → 9 янв).
    assert consultant_open_now(datetime(2026, 1, 9, 10, 0, tzinfo=MSK)) is True
    # 31.12.2026 (чт) — выходной по переносу № 1466 (4 янв → 31 дек).
    assert consultant_open_now(datetime(2026, 12, 31, 10, 0, tzinfo=MSK)) is True
    # 05.11.2027 (пт) — выходной по переносу № 1187 (2 янв → 5 ноя).
    assert consultant_open_now(datetime(2027, 11, 5, 10, 0, tzinfo=MSK)) is True
    # 20.02.2027 (сб) — РАБОЧИЙ день по постановлению № 1187:
    # днём закрыто, вечером (20:00–24:00) открыто, как в будни.
    assert consultant_open_now(datetime(2027, 2, 20, 10, 0, tzinfo=MSK)) is False
    assert consultant_open_now(datetime(2027, 2, 20, 21, 0, tzinfo=MSK)) is True
    # 22.02.2027 (пн) — выходной по переносу № 1187 (20 фев → 22 фев).
    assert consultant_open_now(datetime(2027, 2, 22, 10, 0, tzinfo=MSK)) is True


def test_paywall_detection():
    assert looks_like_paywall("Полный текст недоступен. Оформите подписку.")
    assert looks_like_paywall("Для доступа требуется регистрация.")
    assert not looks_like_paywall(
        "Статья 81. Не допускается увольнение работника.")
    # site chrome alone must NOT count as a paywall (checked on the body)
    assert not looks_like_paywall("Вход в систему")


def test_fetcher_docstring_subdomains_and_toctou():
    import app.fetcher as fetcher
    doc = (fetcher.__doc__ or "").lower()
    assert "subdomain" in doc
    assert "toctou" in doc


# ------------------------------------------------------- real provider (V-22/27)
def test_real_provider_extracts_article(monkeypatch):
    import app.fetcher as fetcher

    toc = ('<a href="/document/cons_doc_LAW_28165/abcdef0123456789abcdef/">'
           'Статья 333.19. Размеры государственной пошлины</a>')
    article = ('<title>Статья 333.19. Размеры</title>'
               '<p>Статья 333.19. Размеры государственной пошлины '
               '(ред. от 04.08.2026)</p>'
               '<p>1. По делам, рассматриваемым судами, государственная пошлина '
               'уплачивается в следующих размерах: до 100 000 рублей — 4000 '
               'рублей; свыше 100 000 000 рублей — 314 000 рублей плюс 0,15 '
               'процента, но не более 900 000 рублей.</p>')

    def fake_fetch(url, timeout=10):
        if "cons_doc_LAW_28165/" in url and "abcdef" not in url:
            return toc
        if "abcdef" in url:
            return article
        raise ValueError("not mocked: " + url)

    monkeypatch.setattr(fetcher, "fetch_url", fake_fetch)
    monkeypatch.setattr("app.search.consultant_open_now", lambda now=None: True)
    provider = get_provider()  # default is the real provider
    assert provider.name == "real"
    results = provider.search("НК РФ ст. 333.19 размеры пошлины", limit=5)
    assert len(results) == 1
    r = results[0]
    assert r["article"] == "333.19"
    assert "Налоговый кодекс РФ (часть вторая)" in r["act"]
    assert "900 000 рублей" in r["snippet"]
    assert r["date"] == "04.08.2026"
    assert r["priority"] == 3


def test_real_provider_skips_consultant_outside_hours(monkeypatch):
    import app.fetcher as fetcher

    monkeypatch.setattr(fetcher, "fetch_url",
                        lambda url, timeout=10: (_ for _ in ()).throw(
                            AssertionError("must not fetch outside hours")))
    monkeypatch.setattr("app.search.consultant_open_now",
                        lambda now=None: False)
    provider = get_provider()
    # only ConsultantPlus hosts the NK pt.2 text; pravo hosts pt.1 which
    # has no 333.19 — with the fetcher raising, nothing may be returned
    results = provider.search("НК РФ ст. 333.19", limit=5)
    assert results == []


def test_mock_provider_still_available_for_tests():
    # The mock provider moved out of production code (app/search.py);
    # tests import it from tests/mock_search_provider.py.
    from tests.mock_search_provider import MockSearchProvider

    assert MockSearchProvider().name == "mock"
    with __import__("pytest").raises(RuntimeError):
        get_provider("mock")
