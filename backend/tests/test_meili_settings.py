"""Tests for the Meilisearch settings (app/meili_settings.py).

Hybrid (2026-11-28): Meilisearch serves ONLY the template catalogue —
one index, ``{prefix}_templates``. The KB chunk index is gone (the
knowledge base is RAG-only), so there are no KB settings, no KB index
name and no date helpers here any more.

Pins the index schema the indexer
(scripts/index_to_meilisearch.py) and the search layer
(app/meili_search.py) both rely on: Russian stop-words, the 20 legal
synonym groups carried over from the old mappings, correct
searchable/filterable/sortable attributes for every template
document field, and index names derived from the configured prefix.
"""
import json

from app.meili_settings import (
    LAW_SYNONYMS,
    RUSSIAN_STOP_WORDS,
    TEMPLATES_FILTERABLE_ATTRIBUTES,
    TEMPLATES_RANKING_RULES,
    TEMPLATES_SEARCHABLE_ATTRIBUTES,
    TEMPLATES_SORTABLE_ATTRIBUTES,
    build_synonyms,
    templates_index,
    templates_settings,
)


def _dump(settings):
    """Settings as the plain dict the API receives (camelCase keys)."""
    return settings.model_dump(by_alias=True, exclude_none=True)


def test_settings_are_json_serializable():
    text = json.dumps(_dump(templates_settings()), ensure_ascii=False)
    assert json.loads(text) == _dump(templates_settings())


# --- Index names ---------------------------------------------------------

def test_index_names_derive_from_prefix():
    assert templates_index("lawyerai") == "lawyerai_templates"
    assert templates_index("custom") == "custom_templates"
    assert templates_index("lawyerai_test") == "lawyerai_test_templates"


def test_index_names_default_prefix():
    assert templates_index() == "lawyerai_templates"


# --- Searchable / filterable / sortable ----------------------------------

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
    assert TEMPLATES_RANKING_RULES[:-1] == [
        "words", "typo", "proximity", "attributeRank", "sort",
        "wordPosition", "exactness"]
    assert _dump(templates_settings())["rankingRules"] == \
        TEMPLATES_RANKING_RULES


# --- Typo tolerance ------------------------------------------------------

def test_templates_typo_tolerance_allows_numbers():
    typo = _dump(templates_settings())["typoTolerance"]
    assert typo["enabled"] is True
    assert typo["disableOnNumbers"] is False
    assert typo.get("disableOnAttributes") in (None, [])


def test_typo_disabled_words_are_short_abbreviations():
    disabled = _dump(templates_settings())["typoTolerance"]["disableOnWords"]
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


def test_templates_settings_carry_the_synonyms():
    assert _dump(templates_settings())["synonyms"] == build_synonyms()


# --- Stop words ----------------------------------------------------------

def test_russian_stop_words_present():
    assert len(RUSSIAN_STOP_WORDS) >= 80
    for word in ("и", "в", "на", "что", "как", "не"):
        assert word in RUSSIAN_STOP_WORDS
    assert _dump(templates_settings())["stopWords"] == RUSSIAN_STOP_WORDS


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
    dumped = _dump(templates_settings())
    assert dumped["prefixSearch"] == "indexingTime"
    assert dumped["pagination"] == {"maxTotalHits": 1000}
    assert dumped["proximityPrecision"] == "byWord"


# --- Indexer documents ---------------------------------------------------

def test_indexer_template_docs_are_well_formed():
    import os
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                    "scripts"))
    from index_to_meilisearch import load_template_docs

    tpl_docs, _ = load_template_docs()
    assert len(tpl_docs) == 500
    # legal_basis is flat strings now, never nested objects.
    for doc in tpl_docs:
        assert isinstance(doc["legal_basis"], list)
        assert all(isinstance(b, str) for b in doc["legal_basis"])
        assert "sources" not in doc
