"""Template ingest: the 169-item research catalogue -> backend/templates.

Covers the ingest done by research/ingest_templates.py: total count,
no stubs left, sources[] covering every legal_basis act (GK part-aware),
the 15 formerly held-out templates (13 ingested, 2 still held out),
category fixes and the specific legal-basis fixes.
File-based only (no DB/client) so it runs independently of other agents.
"""
import glob
import json
import os
import re

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "templates")

# 37 stubs from the validation report §2.1, all rebuilt with named fields.
STUB_SLUGS = {
    "dogovor-agentskiy", "dogovor-arendy-kvartiry-yurlico",
    "dogovor-arendy-oborudovaniya", "dogovor-bytovogo-podryada",
    "dogovor-dareniya", "dogovor-gph", "dogovor-khraneniya",
    "dogovor-komissii", "dogovor-kupli-prodazhi-tovara",
    "dogovor-kupli-prodazhi-zemli", "dogovor-lizinga",
    "dogovor-nayma-kvartiry", "dogovor-okazaniya-uslug",
    "dogovor-perevozki-gruza", "dogovor-podryada", "dogovor-porucheniya",
    "dogovor-postavki", "dogovor-prostogo-tovarishchestva",
    "dogovor-stroitelnogo-podryada", "dogovor-transportnoy-ekspeditsii",
    "dogovor-zaema-biznes", "dop-soglashenie-trudovoy",
    "doverennost-prostaya", "isk-vzyskanie-alimentov",
    "nasledstvennyy-dogovor", "otvet-na-pretenziyu",
    "pretenziya-dogovor-postavka", "pretenziya-tovar-nadlezhashchee",
    "pretenziya-usluga", "raspiska-dolg", "soglashenie-nda",
    "soglashenie-rastorzhenie-trudovoy", "trudovoy-dogovor",
    "trudovoy-dogovor-distantsionnyy", "trudovoy-dogovor-srochnyy",
    "zayavlenie-prinyatie-nasledstva", "zayavlenie-rabotodatelyu",
}

# 15 formerly held-out templates (bare pravo.gov.ru homepage as source).
# 13 ingested: 9 new files + 4 alias targets carrying their acts.
HELD_OUT_INGESTED_NEW = {
    "dogovor-dolevogo-uchastiya", "dogovor-ipoteki",
    "soglasie-obrabotka-pd", "dogovor-potrebitelskogo-kredita",
    "dogovor-mikrozayma", "pretenziya-aviabilet-vozvrat",
    "pretenziya-strakhovoy-kompanii-osago", "pretenziya-turoperator",
    "zayavlenie-materinskiy-kapital",
}
# alias research slug -> backend slug, with an act key that must be present
HELD_OUT_INGESTED_ALIAS = {
    "pretenziya-zastroyshchiku": ("claim-developer-ddu", "law-214-фз"),
    "isk-vzyskanie-neustoyki-ddu": ("lawsuit-ddu-penalty", "law-214-фз"),
    "zayavlenie-ispolnitelnoe-proizvodstvo": ("fssp-application",
                                              "law-229-фз"),
    "zhaloba-prokuratura": ("prosecutor-complaint", "law-2202-1"),
}
# Still held out: no verified direct official link for the act.
HELD_OUT_STILL = {
    "zayavlenie-zamena-pasporta",      # ПП РФ №828
    "zayavlenie-spravka-nesudimost",   # Приказ МВД №660
}

# Russian-slug twins of rich English templates: both slugs stay, both rich.
TWIN_SLUGS = {
    "dogovor-perevozki-gruza", "dogovor-komissii", "dogovor-khraneniya",
    "dogovor-porucheniya",
}

_CODE_NAMES = (
    ("гражданский кодекс", "gk"),
    ("трудовой кодекс", "tk"),
    ("семейный кодекс", "sk"),
    ("жилищный кодекс", "jk"),
    ("налоговый кодекс", "nk"),
    ("гражданский процессуальный", "gpk"),
    ("арбитражный процессуальный", "apk"),
    ("уголовно-процессуальный", "upk"),
    ("уголовный кодекс", "uk"),
    ("административных правонарушениях", "koap"),
    ("земельный кодекс", "zk"),
    ("воздушный кодекс", "vk"),
)


def act_key(label):
    """Canonical key for an act label.

    GK parts collapse to "gk" (part is checked separately); federal laws
    key on their number ("214-ФЗ", "2300-1", "59-ФЗ"); the 59-ФЗ label
    differs between legal_basis (no title) and sources (with title), so
    only the number is compared.
    """
    label = (label or "").lower()
    label = re.sub(r"\s*\(часть \d+\)\s*$", "", label)
    m = re.search(r"№\s*(\d+-[\w]+)", label)
    if m:
        return "law-" + m.group(1)
    for name, key in _CODE_NAMES:
        if name in label:
            return key
    return re.sub(r"\s+", " ", label).strip()


def load_all():
    out = {}
    for path in glob.glob(os.path.join(TEMPLATES_DIR, "*.json")):
        with open(path, encoding="utf-8") as f:
            tpl = json.load(f)
        out[tpl["slug"]] = tpl
    return out


def test_template_count():
    tpl = load_all()
    assert len(tpl) >= 170, f"only {len(tpl)} templates, need >= 170"


def test_no_stub_files_left():
    tpl = load_all()
    for slug, t in tpl.items():
        keys = [f["key"] for f in t["fields"]]
        assert keys, slug
        for k in keys:
            assert not k.startswith(("req_", "opt_")), f"{slug}: {k}"
            assert k not in ("party_a", "party_b", "party_a_details",
                             "party_b_details", "first_party",
                             "second_party", "first_party_name",
                             "second_party_name"), f"{slug}: {k}"
            assert not k.endswith("_words"), \
                f"{slug}: manual _words field {k}"
    for slug in STUB_SLUGS:
        assert slug in tpl, f"rebuilt stub missing: {slug}"
        assert len(tpl[slug]["fields"]) >= 5, slug
    for slug in TWIN_SLUGS:
        assert slug in tpl, f"twin missing: {slug}"
        assert len(tpl[slug]["fields"]) >= 5, slug


def test_sources_cover_every_legal_basis_act():
    tpl = load_all()
    for slug, t in tpl.items():
        assert t.get("sources"), f"{slug}: no sources[]"
        basis_keys = {act_key(b.get("act")) for b in t["legal_basis"]}
        src_keys = {act_key(s.get("act")) for s in t["sources"]}
        assert basis_keys <= src_keys, \
            f"{slug}: sources[] missing acts {basis_keys - src_keys}"
        for s in t["sources"]:
            assert s.get("act") and s.get("url"), f"{slug}: bad source {s}"


def test_no_placeholder_legal_basis():
    tpl = load_all()
    for slug, t in tpl.items():
        for b in t["legal_basis"]:
            assert b.get("act") not in ("act", ""), f"{slug}: {b}"
            assert b.get("article") not in ("article", ""), f"{slug}: {b}"


def test_no_bare_homepage_source_url():
    tpl = load_all()
    for slug, t in tpl.items():
        url = (t.get("source_url") or "").strip()
        assert url, slug
        assert not re.match(
            r"^https?://(www\.)?(pravo\.gov\.ru|cbr\.ru)/?$", url), \
            f"{slug}: bare homepage as source_url"


def test_held_out_templates():
    tpl = load_all()
    for slug in HELD_OUT_INGESTED_NEW:
        assert slug in tpl, f"formerly held-out template missing: {slug}"
    for research_slug, (target, act) in HELD_OUT_INGESTED_ALIAS.items():
        assert target in tpl, f"alias target missing: {target}"
        keys = {act_key(b.get("act")) for b in tpl[target]["legal_basis"]}
        assert act in keys, \
            f"{target} (alias of {research_slug}): no {act} in legal_basis"
    for slug in HELD_OUT_STILL:
        assert slug not in tpl, f"still-held-out template present: {slug}"


def test_category_fixes():
    tpl = load_all()
    assert tpl["gift-car"]["category"] == "private"
    assert tpl["sale-car"]["category"] == "private"
    assert tpl["loan-individual-receipt"]["category"] == "money"


def test_pretenziya_postavka_has_apk():
    tpl = load_all()
    t = tpl["pretenziya-dogovor-postavka"]
    apk = [b for b in t["legal_basis"]
           if act_key(b.get("act")) == "apk"]
    assert apk, "no АПК РФ in legal_basis"
    assert any("4" in b["article"] for b in apk), \
        f"АПК ст. 4 ч. 5 missing: {apk}"


def test_loan_receipt_no_amount_words_field():
    tpl = load_all()
    keys = [f["key"] for f in tpl["loan-individual-receipt"]["fields"]]
    assert "loan_amount_words" not in keys
    assert "loan_amount" in keys


def test_gk_part_aware_sources():
    # Sources are per-article since templates-expand phase 1: part-awareness
    # is checked via the "article" field, not via URL substrings, because
    # precise links may come from providers other than consultant.ru
    # (e.g. actrf.ru), whose URLs do not encode the ГК part.
    # ГК ч.1 = ст. 1–453, ч.2 = ст. 454–1109, ч.3 = ст. 1110–1224.
    tpl = load_all()

    def gk_articles(slug):
        arts = []
        for s in tpl[slug]["sources"]:
            if "Гражданский кодекс" in s.get("act", "") and s.get("article"):
                try:
                    arts.append(int(str(s["article"]).split(",")[0].split(".")[0]))
                except ValueError:
                    pass
        return arts

    arts = gk_articles("dogovor-okazaniya-uslug")
    assert any(1 <= a <= 453 for a in arts), \
        f"no ГК ч.1 article in sources: {arts}"
    assert any(454 <= a <= 1109 for a in arts), \
        f"no ГК ч.2 article in sources: {arts}"
    arts = gk_articles("gift-car")
    assert arts and all(454 <= a <= 1109 for a in arts), \
        f"gift-car cites ГК ч.2 only but links other parts: {arts}"
