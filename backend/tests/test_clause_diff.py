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
