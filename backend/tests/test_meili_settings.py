"""Tests for the Meilisearch settings (app/meili_settings.py).

Pins the index schema the indexer
(scripts/index_to_meilisearch.py) and the search layer
(app/meili_search.py) both rely on: Russian stop-words, the 20 legal
synonym groups carried over from the old mappings, correct
searchable/filterable/sortable attributes for every KB/template
document field, article-exact typo tolerance, and index names
derived from the configured prefix.
"""
import json

import pytest

from app.meili_settings import (
    KB_FILTERABLE_ATTRIBUTES,
    KB_RANKING_RULES,
    KB_SEARCHABLE_ATTRIBUTES,
    KB_SORTABLE_ATTRIBUTES,
    LAW_SYNONYMS,
    RUSSIAN_STOP_WORDS,
    TEMPLATES_FILTERABLE_ATTRIBUTES,
    TEMPLATES_RANKING_RULES,
    TEMPLATES_SEARCHABLE_ATTRIBUTES,
    TEMPLATES_SORTABLE_ATTRIBUTES,
    build_synonyms,
    from_iso_date,
    kb_index,
    kb_settings,
    templates_index,
    templates_settings,
    to_iso_date,
)


def _dump(settings):
    """Settings as the plain dict the API receives (camelCase keys)."""
    return settings.model_dump(by_alias=True, exclude_none=True)


def test_settings_are_json_serializable():
    for settings in (kb_settings(), templates_settings()):
        text = json.dumps(_dump(settings), ensure_ascii=False)
        assert json.loads(text) == _dump(settings)


# --- Index names ---------------------------------------------------------

@pytest.mark.parametrize("prefix,expected_kb,expected_tpl", [
    ("lawyerai", "lawyerai_kb", "lawyerai_templates"),
    ("custom", "custom_kb", "custom_templates"),
    ("lawyerai_test", "lawyerai_test_kb", "lawyerai_test_templates"),
])
def test_index_names_derive_from_prefix(prefix, expected_kb, expected_tpl):
    assert kb_index(prefix) == expected_kb
    assert templates_index(prefix) == expected_tpl


def test_index_names_default_prefix():
    assert kb_index() == "lawyerai_kb"
    assert templates_index() == "lawyerai_templates"


# --- Searchable / filterable / sortable ----------------------------------

def test_kb_searchable_attributes_article_first():
    # A match on the article number gets the max attributeRank.
    assert KB_SEARCHABLE_ATTRIBUTES[0] == "article"
    assert KB_SEARCHABLE_ATTRIBUTES == ["article", "act", "text", "tags"]
    assert _dump(kb_settings())["searchableAttributes"] == \
        KB_SEARCHABLE_ATTRIBUTES


def test_kb_filterable_and_sortable_attributes():
    assert KB_FILTERABLE_ATTRIBUTES == ["act", "article", "part", "tags",
                                        "edition_date"]
    assert KB_SORTABLE_ATTRIBUTES == ["edition_date"]
    dumped = _dump(kb_settings())
    assert dumped["filterableAttributes"] == KB_FILTERABLE_ATTRIBUTES
    assert dumped["sortableAttributes"] == KB_SORTABLE_ATTRIBUTES


def test_templates_searchable_attributes_title_first():
    assert TEMPLATES_SEARCHABLE_ATTRIBUTES == ["title", "description",
                                               "text", "legal_basis"]
    assert TEMPLATES_FILTERABLE_ATTRIBUTES == ["category", "subcategory",
                                               "legal_basis"]
    assert TEMPLATES_SORTABLE_ATTRIBUTES == ["popularity"]
    dumped = _dump(templates_settings())
    assert dumped["searchableAttributes"] == TEMPLATES_SEARCHABLE_ATTRIBUTES
    assert dumped["filterableAttributes"] == TEMPLATES_FILTERABLE_ATTRIBUTES
    assert dumped["sortableAttributes"] == TEMPLATES_SORTABLE_ATTRIBUTES


def test_templates_ranking_rules_end_with_popularity_desc():
    # Tiebreaker: popular templates rank higher when all else is equal.
    assert TEMPLATES_RANKING_RULES[-1] == "popularity:desc"
    assert TEMPLATES_RANKING_RULES[:-1] == KB_RANKING_RULES
    assert _dump(templates_settings())["rankingRules"] == \
        TEMPLATES_RANKING_RULES


def test_kb_ranking_rules_are_the_meilisearch_defaults():
    assert KB_RANKING_RULES == ["words", "typo", "proximity",
                                "attributeRank", "sort", "wordPosition",
                                "exactness"]


# --- Typo tolerance ------------------------------------------------------

def test_kb_typo_tolerance_is_exact_on_article_numbers():
    # '421' must not drift to '422'/'412': numbers and the article
    # attribute are excluded from typo tolerance.
    typo = _dump(kb_settings())["typoTolerance"]
    assert typo["enabled"] is True
    assert typo["minWordSizeForTypos"] == {"oneTypo": 5, "twoTypos": 9}
    assert typo["disableOnAttributes"] == ["article"]
    assert typo["disableOnNumbers"] is True


def test_templates_typo_tolerance_allows_numbers():
    typo = _dump(templates_settings())["typoTolerance"]
    assert typo["enabled"] is True
    assert typo["disableOnNumbers"] is False
    assert typo.get("disableOnAttributes") in (None, [])


def test_typo_disabled_words_are_short_abbreviations():
    for dumped in (_dump(kb_settings()), _dump(templates_settings())):
        disabled = dumped["typoTolerance"]["disableOnWords"]
        assert "гк" in disabled and "инн" in disabled
        assert all(w == w.lower() for w in disabled)


# --- Synonyms ------------------------------------------------------------

def test_synonym_groups_are_the_20_carried_over_from_es():
    assert len(LAW_SYNONYMS) == 20
    for group in LAW_SYNONYMS:
        assert isinstance(group, str) and "," in group
    joined = " ".join(LAW_SYNONYMS)
    assert "договор, контракт, соглашение" in joined
    assert "увольнение" in joined


def test_build_synonyms_expands_groups_pairwise():
    synonyms = build_synonyms()
    assert synonyms["договор"] == ["контракт", "соглашение"]
    assert synonyms["контракт"] == ["договор", "соглашение"]
    assert synonyms["соглашение"] == ["договор", "контракт"]
    assert synonyms["развод"] == ["расторжение брака"]
    assert synonyms["расторжение брака"] == ["развод"]
    # Every term maps to the rest of its group, nothing else.
    for group in LAW_SYNONYMS:
        terms = [t.strip() for t in group.split(",")]
        for term in terms:
            assert synonyms[term] == [t for t in terms if t != term]


def test_synonym_terms_are_within_meilisearch_limits():
    # 1–3 words per term, max 50 synonyms per term (docs, §3.2).
    synonyms = build_synonyms()
    assert len(synonyms) == 54  # total terms across the 20 groups
    for term, syns in synonyms.items():
        assert 1 <= len(term.split()) <= 3, term
        assert len(syns) <= 50
        for syn in syns:
            assert 1 <= len(syn.split()) <= 3, syn


def test_both_indices_share_the_same_synonyms():
    assert _dump(kb_settings())["synonyms"] == \
        _dump(templates_settings())["synonyms"] == build_synonyms()


# --- Stop words ----------------------------------------------------------

def test_russian_stop_words_present_in_both_indices():
    assert len(RUSSIAN_STOP_WORDS) >= 80
    for word in ("и", "в", "на", "что", "как", "не"):
        assert word in RUSSIAN_STOP_WORDS
    for dumped in (_dump(kb_settings()), _dump(templates_settings())):
        assert dumped["stopWords"] == RUSSIAN_STOP_WORDS


def test_stop_word_inside_synonym_group_is_kept():
    # 'постановка на учёт' contains the stop-word 'на'; the design
    # warned the group could silently break. The live node accepts
    # these settings, so the group stays — this test pins that the
    # group is still in the payload sent to the node.
    synonyms = build_synonyms()
    assert synonyms["регистрация"] == ["постановка на учёт"]
    assert synonyms["постановка на учёт"] == ["регистрация"]


# --- Prefix search / pagination ------------------------------------------

def test_prefix_search_and_pagination():
    for dumped in (_dump(kb_settings()), _dump(templates_settings())):
        assert dumped["prefixSearch"] == "indexingTime"
        assert dumped["pagination"] == {"maxTotalHits": 1000}
        assert dumped["proximityPrecision"] == "byWord"


# --- Dates ---------------------------------------------------------------

def test_to_iso_date_converts_dd_mm_yyyy():
    assert to_iso_date("01.09.2024") == "2024-09-01"
    assert to_iso_date("28.11.2026") == "2026-11-28"
    assert to_iso_date("2024-09-01") == "2024-09-01"  # already ISO
    assert to_iso_date("") == ""
    assert to_iso_date("not-a-date") == ""


def test_from_iso_date_converts_back_for_rag_compat():
    assert from_iso_date("2024-09-01") == "01.09.2024"
    assert from_iso_date("") == ""
    assert from_iso_date("01.09.2024") == "01.09.2024"  # not ISO: kept


def test_indexer_docs_have_no_empty_date_strings():
    import os
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                    "scripts"))
    from index_to_meilisearch import load_kb_docs, load_template_docs

    docs, _ = load_kb_docs()
    assert len(docs) == 703  # KB grew 512 -> 703 in the rag-buffs merge
    bad = [d["id"] for d in docs
           if d.get("verified_at") == "" or d.get("edition_date") == ""]
    assert not bad, f"{len(bad)} docs with empty date strings, e.g. {bad[:3]}"
    for doc in docs:
        for field in ("edition_date", "verified_at"):
            if field in doc:
                assert len(doc[field]) == 10 and doc[field][4] == "-", \
                    f"{doc['id']} {field}={doc[field]!r} is not ISO"
    tpl_docs, _ = load_template_docs()
    assert len(tpl_docs) == 500
    # legal_basis is flat strings now, never nested objects.
    for doc in tpl_docs:
        assert isinstance(doc["legal_basis"], list)
        assert all(isinstance(b, str) for b in doc["legal_basis"])
        assert "sources" not in doc
