"""Clause-diff (idea 11): missing template clauses in the review report.

Reference template: rent-nonresidential (Договор аренды нежилого
помещения) — it has a deposit clause («Обеспечительный платёж», id
``deposit``) that the test contracts either omit or paraphrase.
"""
import json
import os

import pytest

from app.clause_diff import (TokenIndex, build_clause_diff, diff_contract,
                             no_template_diff, normalize_text,
                             resolve_clause_diff, tokens_match)

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "templates")

# Rental contract covering every rent-nonresidential clause EXCEPT the
# deposit clause (subject, term, rent, lessor/lessee duties,
# termination, return).
CONTRACT_NO_DEPOSIT = """
Договор аренды нежилого помещения
г. Махачкала, 28 ноября 2026 г.
Арендодатель передаёт, а Арендатор принимает во временное владение и
пользование нежилое помещение, расположенное по адресу: г. Махачкала,
ул. Ярагского, 10, общей площадью 120 кв. м, для использования под офис.
Помещение передаётся по акту приёма-передачи.
Срок аренды устанавливается с 1 декабря 2026 года по 30 ноября 2027 года.
Если договор аренды заключён на срок один год и более, он подлежит
государственной регистрации.
Арендная плата составляет 50000 рублей в месяц и вносится Арендатором
не позднее 5-го числа каждого месяца путём перечисления на расчётный
счёт Арендодателя. Коммунальные платежи оплачиваются отдельно.
Арендодатель обязан передать помещение в состоянии, соответствующем
условиям договора и его назначению, производить капитальный ремонт
помещения за свой счёт и не препятствовать пользованию помещением.
Арендатор обязан своевременно вносить арендную плату, использовать
помещение в соответствии с его назначением, поддерживать помещение
в исправном состоянии и производить текущий ремонт за свой счёт.
Договор может быть расторгнут досрочно по соглашению сторон, а также
по требованию Арендодателя в судебном порядке при существенном нарушении
Арендатором условий договора, в том числе при невнесении арендной платы
более двух раз подряд.
При прекращении договора Арендатор обязан вернуть помещение
Арендодателю по акту приёма-передачи в том состоянии, в котором он его
получил, с учётом нормального износа.
"""

# Same contract + the deposit clause worded differently (no
# «обеспечительный платёж» phrasing at all).
CONTRACT_DEPOSIT_PARAPHRASE = CONTRACT_NO_DEPOSIT + """
Кроме того, Арендатор передаёт Арендодателю обеспечительную сумму в
размере одного месяца арендной платы. Эта сумма возвращается Арендатору
после окончания срока аренды и освобождения помещения, за вычетом
задолженности по арендной плате и возмещению ущерба, если таковые имеются.
"""

# Same contract + the deposit clause as «залог» — a different root word.
CONTRACT_DEPOSIT_ZALOG = CONTRACT_NO_DEPOSIT + """
Арендатор вносит залог в размере 50000 рублей. Залог возвращается
Арендатору после окончания аренды и выезда из помещения, за вычетом
задолженности по арендной плате и возмещению ущерба.
"""

GIBBERISH = ("zxqv blorp flibberty gibberish asdf qwerty 12345 nonsense "
             "text about nothing at all, cats and rainbows")


@pytest.fixture(scope="module")
def rent_template():
    with open(os.path.join(TEMPLATES_DIR,
                           "rent-nonresidential.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def all_summaries():
    out = []
    for name in sorted(os.listdir(TEMPLATES_DIR)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(TEMPLATES_DIR, name), encoding="utf-8") as f:
            tpl = json.load(f)
        out.append({"slug": tpl["slug"], "title": tpl["title"],
                    "category": tpl.get("category", "")})
    return out


def _load_from_disk(slug):
    path = os.path.join(TEMPLATES_DIR, f"{slug}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _missing_ids(diff):
    return {m["clause_id"] for m in diff["missing"]}


# --- normalisation / token matching -------------------------------------


def test_normalize_folds_case_punctuation_and_yo():
    assert normalize_text("Обеспечительный Платёж! (срок: 10 дней).") == \
        "обеспечительный платеж срок 10 дней"


def test_tokens_match_inflection():
    assert tokens_match("обеспечительный", "обеспечительного")
    assert tokens_match("платеж", "платежа")
    assert tokens_match("срок", "срока")
    assert tokens_match("аренда", "аренды")
    assert not tokens_match("срок", "сторона")
    assert not tokens_match("плата", "пламя")  # shared prefix < 4


def test_token_index_synonym_zalog_matches_obespechitelny():
    index = TokenIndex("Арендатор вносит залог в размере 50000 рублей.")
    assert index.contains("обеспечительный")
    assert index.contains("залог")
    assert not index.contains("неустойка")


# --- diff_contract ------------------------------------------------------


def test_missing_deposit_clause_detected(rent_template):
    diff = diff_contract(CONTRACT_NO_DEPOSIT, rent_template)
    assert "deposit" in _missing_ids(diff)
    # Only the deposit clause is missing — the rest is really present.
    assert _missing_ids(diff) == {"deposit"}
    assert diff["present_count"] == diff["total"] - 1 == 7


def test_paraphrased_deposit_clause_not_flagged(rent_template):
    diff = diff_contract(CONTRACT_DEPOSIT_PARAPHRASE, rent_template)
    assert "deposit" not in _missing_ids(diff)
    assert diff["missing"] == []


def test_zalog_wording_not_flagged_as_missing(rent_template):
    diff = diff_contract(CONTRACT_DEPOSIT_ZALOG, rent_template)
    assert "deposit" not in _missing_ids(diff)
    assert diff["missing"] == []


def test_template_without_clauses_has_empty_missing():
    diff = diff_contract(CONTRACT_NO_DEPOSIT,
                         {"slug": "empty", "title": "Пустой", "clauses": []})
    assert diff["missing"] == []
    assert diff["total"] == 0


def test_build_clause_diff_shape(rent_template):
    section = build_clause_diff(CONTRACT_NO_DEPOSIT, rent_template,
                                "explicit", 1.0)
    assert section["template"] == {
        "slug": "rent-nonresidential",
        "title": "Договор аренды нежилого помещения",
        "url": "/app/contracts/rent-nonresidential"}
    assert section["matched_by"] == "explicit"
    assert section["confidence"] == 1.0
    assert section["no_template_found"] is False
    assert section["clauses_checked"] == 8
    assert section["clauses_present"] == 7
    assert len(section["missing"]) == 1
    item = section["missing"][0]
    assert item["clause_id"] == "deposit"
    assert item["title"] == "Обеспечительный платёж"
    assert item["template_slug"] == "rent-nonresidential"
    assert item["template_url"] == "/app/contracts/rent-nonresidential"


def test_no_template_diff_shape():
    section = no_template_diff()
    assert section["template"] is None
    assert section["no_template_found"] is True
    assert section["missing"] == []
    assert section["message"]


# --- template resolution --------------------------------------------------


def test_resolve_explicit_slug(rent_template, all_summaries):
    section = resolve_clause_diff(
        CONTRACT_NO_DEPOSIT, "rent-nonresidential", all_summaries,
        _load_from_disk)
    assert section["matched_by"] == "explicit"
    assert section["template"]["slug"] == "rent-nonresidential"
    assert "deposit" in _missing_ids(section)


def test_resolve_auto_detect(rent_template, all_summaries):
    section = resolve_clause_diff(
        CONTRACT_NO_DEPOSIT, None, all_summaries, _load_from_disk)
    assert section["matched_by"] == "auto"
    assert section["template"]["slug"] == "rent-nonresidential"
    assert section["confidence"] >= 0.30
    assert "deposit" in _missing_ids(section)


def test_resolve_unknown_slug_falls_back_to_auto_detect(all_summaries):
    section = resolve_clause_diff(
        CONTRACT_NO_DEPOSIT, "no-such-template", all_summaries,
        _load_from_disk)
    # Unknown slug is NOT an error: auto-detection takes over, and the
    # fallback is recorded so the client can show it.
    assert section["explicit_slug_unknown"] is True
    assert section["requested_slug"] == "no-such-template"
    assert section["matched_by"] == "auto"
    assert section["template"]["slug"] == "rent-nonresidential"


def test_resolve_gibberish_has_no_template(all_summaries):
    section = resolve_clause_diff(
        GIBBERISH, None, all_summaries, _load_from_disk)
    assert section["no_template_found"] is True
    assert section["template"] is None
    assert section["missing"] == []


def test_resolve_gibberish_with_unknown_slug(all_summaries):
    section = resolve_clause_diff(
        GIBBERISH, "no-such-template", all_summaries, _load_from_disk)
    assert section["no_template_found"] is True
    assert section["explicit_slug_unknown"] is True


# --- end-to-end through the review API ------------------------------------


def _subscribe_pro(client, headers):
    r = client.post("/api/billing/subscribe", json={"tariff": "pro"},
                    headers=headers)
    assert r.status_code == 200, r.text


def _upload(client, headers, text, slug=None):
    files = {"file": ("contract.txt", text.encode("utf-8"), "text/plain")}
    data = {"template_slug": slug} if slug else {}
    return client.post("/api/review/upload", files=files, data=data,
                       headers=headers)


def test_e2e_upload_with_explicit_slug_reports_missing_deposit(
        client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = _upload(client, headers, CONTRACT_NO_DEPOSIT,
                slug="rent-nonresidential")
    assert r.status_code == 200, r.text
    body = r.json()
    section = body["clause_diff"]
    assert section["matched_by"] == "explicit"
    assert section["template"]["slug"] == "rent-nonresidential"
    assert section["template"]["title"] == "Договор аренды нежилого помещения"
    missing = {m["clause_id"]: m for m in section["missing"]}
    assert "deposit" in missing
    assert missing["deposit"]["title"] == "Обеспечительный платёж"
    assert missing["deposit"]["template_slug"] == "rent-nonresidential"
    assert missing["deposit"]["template_url"] == \
        "/app/contracts/rent-nonresidential"
    # GET returns the same persisted section.
    r = client.get(f"/api/review/{body['id']}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["clause_diff"] == section


def test_e2e_upload_auto_detects_template(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = _upload(client, headers, CONTRACT_NO_DEPOSIT)
    assert r.status_code == 200, r.text
    section = r.json()["clause_diff"]
    assert section["matched_by"] == "auto"
    assert section["template"]["slug"] == "rent-nonresidential"
    assert any(m["clause_id"] == "deposit" for m in section["missing"])


def test_e2e_upload_unknown_slug_falls_back(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = _upload(client, headers, CONTRACT_NO_DEPOSIT,
                slug="no-such-template")
    assert r.status_code == 200, r.text
    section = r.json()["clause_diff"]
    assert section["explicit_slug_unknown"] is True
    assert section["matched_by"] == "auto"
    assert section["template"]["slug"] == "rent-nonresidential"


def test_e2e_upload_paraphrased_deposit_not_missing(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = _upload(client, headers, CONTRACT_DEPOSIT_PARAPHRASE,
                slug="rent-nonresidential")
    assert r.status_code == 200, r.text
    assert r.json()["clause_diff"]["missing"] == []


def test_e2e_upload_gibberish_has_no_template(client, user_headers):
    headers, _ = user_headers
    _subscribe_pro(client, headers)
    r = _upload(client, headers, GIBBERISH)
    assert r.status_code == 200, r.text
    section = r.json()["clause_diff"]
    assert section["no_template_found"] is True
    assert section["template"] is None
    assert section["missing"] == []


# --- M-C1: threshold retune (2026-11-29) ---------------------------------
# The old prefix-4 rule let «ответчик» match the liability clause
# («ответственность», shared prefix «ответ») at 0.50 → PRESENT, and
# the deposit paraphrase scored 0.47 against a 0.40 rent-only text.

# Deposit clause worded with synonyms only (наниматель / залоговая
# сумма / возврат / долг — no «обеспечительный платёж» at all).
CONTRACT_DEPOSIT_SYNONYMS = """
Наниматель передает собственнику залоговую сумму в размере месячной
платы. Сумма подлежит возврату по завершении найма, если долгов нет.
"""

RENT_ONLY_TEXT = """
Арендатор платит арендную плату 50000 рублей в месяц. Срок аренды
один год. Помещение передается по акту.
"""


def test_liability_clause_not_matched_by_otvetchik(rent_template):
    """M-C1 false positive: «Ответчик не явился в суд.» must not mark
    a liability clause present — «ответчик» and «ответственность»
    share only the 5-letter prefix «ответ»."""
    from app.clause_diff import clause_coverage, _doc_freq

    clause = {"id": "liab", "title": "Ответственность сторон",
              "text": "Сторона несет ответственность за неисполнение "
                      "обязательств по договору."}
    tpl = {"clauses": [clause,
                       {"id": "x", "title": "Предмет",
                        "text": "Аренда помещения офиса."}]}
    freq = _doc_freq(tpl["clauses"])
    cov, _, _ = clause_coverage(clause, freq, 2,
                                TokenIndex("Ответчик не явился в суд."))
    assert cov == 0.0
    diff = diff_contract("Ответчик не явился в суд.", tpl)
    assert diff["missing"][0]["clause_id"] == "liab"


def test_tokens_match_long_words_need_six_letter_prefix():
    """M-C1: the long-word prefix rule — genuine inflections keep a
    6+ letter stem, different roots sharing 4-5 letters do not."""
    assert not tokens_match("ответчик", "ответственность")
    assert not tokens_match("ответственность", "ответчик")
    assert tokens_match("расторжение", "расторгнут")  # shared stem: 6
    assert tokens_match("возвращается", "возврата")  # shared stem: 6
    assert tokens_match("обеспечительный", "обеспечительного")
    assert tokens_match("платеж", "платежа")


def test_deposit_paraphrase_with_synonyms_not_missing(rent_template):
    """M-C1 false negative: the review's paraphrase (наниматель /
    залоговая сумма / возврат / долг) must score >= 0.50 PRESENT,
    while a rent-only text with no deposit clause stays MISSING."""
    diff = diff_contract(CONTRACT_DEPOSIT_SYNONYMS, rent_template)
    assert "deposit" not in _missing_ids(diff)
    deposit = next(c for c in diff["present"]
                   if c["clause_id"] == "deposit")
    assert deposit["coverage"] >= 0.50
    diff_only = diff_contract(RENT_ONLY_TEXT, rent_template)
    assert "deposit" in _missing_ids(diff_only)
    rent_cov = next(c["coverage"] for c in diff_only["missing"]
                    if c["clause_id"] == "deposit")
    assert rent_cov < 0.50
    assert deposit["coverage"] - rent_cov >= 0.15  # the gap holds


# --- M-C2: zero-keyword clause -------------------------------------------


def test_zero_keyword_clause_is_missing_not_present():
    """M-C2: a clause whose title+text are pure stopwords
    («Условия договора», empty text) has no keywords — it scores 0.0
    MISSING, never 1.0 PRESENT."""
    from app.clause_diff import clause_coverage, _doc_freq

    clause = {"id": "z", "title": "Условия договора", "text": ""}
    cov, matched, total = clause_coverage(
        clause, _doc_freq([clause]), 1, TokenIndex("любой текст"))
    assert (cov, matched, total) == (0.0, 0.0, 0.0)
    diff = diff_contract("любой текст",
                         {"clauses": [clause]})
    assert diff["present"] == []
    assert diff["missing"][0]["coverage"] == 0.0


def test_usloviyami_is_a_stopword():
    """M-C2: the stopword list missed the instrumental «условиями» —
    it must not count as a clause keyword."""
    from app.clause_diff import STOPWORDS

    for form in ("условиями", "условием", "условию"):
        assert form in STOPWORDS
    clause = {"id": "u", "title": "Условия",
              "text": "Стороны действуют в соответствии с условиями."}
    from app.clause_diff import _clause_keywords, _doc_freq

    keywords = _clause_keywords(clause, _doc_freq([clause]), 1)
    assert "условиями" not in keywords
    assert "действуют" in keywords  # a real keyword still survives


# --- M-T5: synonyms / conditional clauses / boundaries -------------------


def test_synonym_deposit_wording_not_missing(rent_template):
    """M-T5: the «депозит» synonym for «обеспечительный платёж»."""
    text = CONTRACT_NO_DEPOSIT + """
    Арендатор вносит депозит в размере 50000 рублей. Депозит
    возвращается Арендатору после окончания аренды, за вычетом
    задолженности по арендной плате.
    """
    diff = diff_contract(text, rent_template)
    assert "deposit" not in _missing_ids(diff)


def test_synonym_garantiyny_wording_not_missing(rent_template):
    """M-T5: the «гарантийный» synonym for «обеспечительный»."""
    text = CONTRACT_NO_DEPOSIT + """
    Арендатор вносит гарантийный платёж в размере 50000 рублей.
    Гарантийный платёж возвращается Арендатору после окончания
    срока аренды и освобождения помещения.
    """
    diff = diff_contract(text, rent_template)
    assert "deposit" not in _missing_ids(diff)


def test_synonym_nayom_wording_matches_rent(rent_template):
    """M-T5: «наём»/«наниматель» are synonyms of «аренда»/
    «арендатор» — a text written with наём-words still matches the
    rent clauses that use аренда-words («Срок найма» matches the
    «Срок аренды» clause only through the synonym)."""
    text = ("Арендодатель передаёт, а Наниматель принимает во временное "
            "владение и пользование нежилое помещение, расположенное "
            "по адресу: г. Махачкала, ул. Ярагского, 10, общей площадью "
            "120 кв. м, для использования под офис. "
            "Срок найма устанавливается с 1 декабря 2026 года по "
            "30 ноября 2027 года. Если договор найма заключён на срок "
            "один год и более, он подлежит государственной регистрации. "
            "Наниматель вносит плату за наём 50000 рублей в месяц.")
    diff = diff_contract(text, rent_template)
    assert "subject" not in _missing_ids(diff)
    assert "term" not in _missing_ids(diff)


def test_synonym_penalty_words_match_neustoyka():
    """M-T5: «штраф»/«пеня» are synonyms of «неустойка»."""
    clause = {"id": "pen", "title": "Неустойка",
              "text": "За просрочку платежа начисляется неустойка."}
    tpl = {"clauses": [clause]}
    for wording in ("Штраф составляет 0,1% за каждый день просрочки.",
                    "Пеня начисляется за каждый день просрочки платежа."):
        diff = diff_contract(wording, tpl)
        assert diff["missing"] == [], wording


def test_conditional_clauses_treated_as_applicable():
    """M-T5: at review time there are no answers, so a clause with a
    ``condition`` is still checked by its text — never silently
    dropped (the docstring's claim, now locked by a test)."""
    tpl = {"clauses": [
        {"id": "a", "title": "Особое условие",
         "text": "Стороны договорились о раздельном режиме собственности.",
         "condition": "regime==separate"},
        {"id": "b", "title": "Другое условие",
         "text": "Стороны договорились о совместной собственности.",
         "condition": "has_car"},
    ]}
    text = "Стороны договорились о раздельном режиме собственности."
    diff = diff_contract(text, tpl)
    assert "a" not in _missing_ids(diff)  # present by text
    assert "b" in _missing_ids(diff)  # absent by text, condition ignored


def _boundary_template(n_clauses):
    """Template for the acceptance-boundary tests: an 8-content-word
    title and N clauses that differ ONLY by one title word each
    (альфа/бета/…), so presence is exactly k/N and the title score is
    exactly m/8. Clause texts are pure stopwords, so each clause's
    keywords are just its title word (weight 2)."""
    words = ["альфа", "бета", "гамма", "дельта", "эпсилон", "дзета"]
    clauses = [{"id": f"c{i}", "title": f"Условие {words[i]}",
                "text": "Текст договора стороны."}
               for i in range(n_clauses)]
    return {"slug": "t", "title": "Договор аренды нежилого помещения "
                                  "офиса склада магазина здания земли",
            "clauses": clauses}


def test_detect_template_acceptance_boundaries():
    """M-T5: AUTO_ACCEPT_SCORE (0.30) and AUTO_MIN_PRESENCE_RATE (0.20)
    are inclusive gates: exactly at the boundary is accepted, just
    below is rejected."""
    from app.clause_diff import (AUTO_ACCEPT_SCORE,
                                 AUTO_MIN_PRESENCE_RATE, detect_template)

    tpl = _boundary_template(4)
    summaries = [{"slug": "t", "title": tpl["title"], "category": ""}]
    load = lambda slug: tpl
    # 3/8 title words (0.375) + 1/4 clauses present (0.25):
    # combined = 0.4*0.375 + 0.6*0.25 = 0.30 exactly -> accepted.
    found = detect_template(
        "Договор аренды помещения офиса. Альфа.", summaries, load)
    assert found is not None
    assert found["confidence"] >= AUTO_ACCEPT_SCORE
    assert found["presence"] >= AUTO_MIN_PRESENCE_RATE
    # Presence just below 0.20 (1/6) with a perfect title score:
    # combined 0.5, but the presence gate rejects it.
    tpl6 = _boundary_template(6)
    summaries6 = [{"slug": "t", "title": tpl6["title"], "category": ""}]
    found6 = detect_template(
        "Договор аренды нежилого помещения офиса склада магазина "
        "здания земли. Альфа.", summaries6, lambda slug: tpl6)
    assert found6 is None
    # Combined just below 0.30 (title 2/8, presence 1/4 -> 0.25).
    found_low = detect_template(
        "Договор аренды помещения. Альфа.", summaries, load)
    assert found_low is None
    # Presence exactly 0.20 (1/5) with a full title score -> accepted.
    tpl5 = _boundary_template(5)
    summaries5 = [{"slug": "t", "title": tpl5["title"], "category": ""}]
    found5 = detect_template(
        "Договор аренды нежилого помещения офиса склада магазина "
        "здания земли. Альфа.", summaries5, lambda slug: tpl5)
    assert found5 is not None
    assert found5["presence"] == AUTO_MIN_PRESENCE_RATE


def test_detect_template_all_candidates_unloadable():
    """M-T5: when every stage-2 candidate's load_template returns
    None (e.g. templates deleted after the title stage), detection
    returns None instead of crashing."""
    from app.clause_diff import detect_template

    found = detect_template(
        "Договор аренды нежилого помещения",
        [{"slug": "gone", "title": "Договор аренды помещения",
          "category": ""}],
        lambda slug: None)
    assert found is None
