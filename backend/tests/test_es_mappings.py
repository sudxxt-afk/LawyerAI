"""Tests for the Elasticsearch mappings (app/es_mappings.py).

Pins the index schema the indexer (scripts/index_to_elasticsearch.py)
and the search layer (app/es_search.py) both rely on: Russian
analysis with legal synonyms, edge n-gram suggest fields, correct
field types for every KB/template document field, and index names
derived from the configured prefix.
"""
import json

import pytest

from app.es_mappings import (
    KB_MAPPING,
    KB_SETTINGS,
    LAW_SYNONYMS,
    RU_DATE_FORMAT,
    SETTINGS,
    SUGGEST_FIELD,
    TEMPLATES_MAPPING,
    TEMPLATES_SETTINGS,
    kb_index,
    templates_index,
)


def test_mappings_are_json_serializable():
    for mapping in (KB_MAPPING, TEMPLATES_MAPPING):
        text = json.dumps(mapping, ensure_ascii=False)
        assert json.loads(text) == mapping


def test_both_indices_share_the_same_settings():
    assert KB_MAPPING["settings"] == SETTINGS
    assert TEMPLATES_MAPPING["settings"] == SETTINGS
    assert KB_SETTINGS == TEMPLATES_SETTINGS == SETTINGS


def test_russian_analyzer_present_in_both_indices():
    for mapping in (KB_MAPPING, TEMPLATES_MAPPING):
        analyzer = mapping["settings"]["analysis"]["analyzer"]["ru_law"]
        assert analyzer["type"] == "custom"
        assert analyzer["tokenizer"] == "standard"
        filters = analyzer["filter"]
        assert "lowercase" in filters
        assert "russian_stop" in filters
        assert "russian_stemmer" in filters
        assert "ru_law_synonym" in filters


def test_synonym_filter_is_configured_with_legal_groups():
    synonym = SETTINGS["analysis"]["filter"]["ru_law_synonym"]
    assert synonym["type"] == "synonym"
    assert synonym["synonyms"] == LAW_SYNONYMS
    assert len(LAW_SYNONYMS) >= 10
    for group in LAW_SYNONYMS:
        assert isinstance(group, str) and "," in group
    # Spot-check: the groups the search layer's tests rely on exist.
    joined = " ".join(LAW_SYNONYMS)
    assert "договор, контракт, соглашение" in joined
    assert "увольнение" in joined


def test_suggest_analyzer_uses_edge_ngram():
    ngram = SETTINGS["analysis"]["filter"]["ru_law_edge_ngram"]
    assert ngram["type"] == "edge_ngram"
    assert ngram["min_gram"] == 2
    assert ngram["max_gram"] == 20
    suggest = SETTINGS["analysis"]["analyzer"]["ru_law_suggest"]
    assert "ru_law_edge_ngram" in suggest["filter"]
    assert "lowercase" in suggest["filter"]


def test_kb_has_edge_ngram_suggest_field_on_text():
    text_field = KB_MAPPING["mappings"]["properties"]["text"]
    assert text_field["type"] == "text"
    assert text_field["analyzer"] == "ru_law"
    suggest = text_field["fields"]["suggest"]
    assert suggest == SUGGEST_FIELD
    assert suggest["analyzer"] == "ru_law_suggest"
    assert suggest["search_analyzer"] == "standard"


def test_templates_title_has_edge_ngram_suggest_field():
    title_field = TEMPLATES_MAPPING["mappings"]["properties"]["title"]
    assert title_field["type"] == "text"
    assert title_field["fields"]["suggest"] == SUGGEST_FIELD


# --- KB document fields -------------------------------------------------

KB_EXPECTED_TYPES = {
    "id": "keyword",
    "act": "text",
    "article": "keyword",
    "part": "keyword",
    "text": "text",
    "tags": "keyword",
    "edition_date": "date",
    "source_url": "keyword",
    "verified_at": "date",
}


def test_kb_doc_has_all_fields_with_correct_types():
    props = KB_MAPPING["mappings"]["properties"]
    assert set(props.keys()) == set(KB_EXPECTED_TYPES.keys())
    for field, expected_type in KB_EXPECTED_TYPES.items():
        assert props[field]["type"] == expected_type, field


def test_kb_act_has_keyword_subfield_for_term_filters():
    # es_search.py filters act with {"term": {"act.keyword": ...}}:
    # without this multi-field the filter would never match.
    act = KB_MAPPING["mappings"]["properties"]["act"]
    assert act["fields"]["keyword"]["type"] == "keyword"


def test_kb_date_fields_accept_dd_mm_yyyy():
    for field in ("edition_date", "verified_at"):
        fmt = KB_MAPPING["mappings"]["properties"][field]["format"]
        assert fmt == RU_DATE_FORMAT
        assert "dd.MM.yyyy" in fmt


# --- Templates document fields ------------------------------------------

TEMPLATES_EXPECTED_TYPES = {
    "slug": "keyword",
    "title": "text",
    "category": "keyword",
    "subcategory": "keyword",
    "description": "text",
    "legal_basis": "nested",
    "sources": "nested",
    "text": "text",
    "popularity": "integer",
}


def test_templates_doc_has_all_fields_with_correct_types():
    props = TEMPLATES_MAPPING["mappings"]["properties"]
    assert set(props.keys()) == set(TEMPLATES_EXPECTED_TYPES.keys())
    for field, expected_type in TEMPLATES_EXPECTED_TYPES.items():
        assert props[field]["type"] == expected_type, field


def test_templates_nested_objects_have_expected_subfields():
    props = TEMPLATES_MAPPING["mappings"]["properties"]
    assert set(props["legal_basis"]["properties"].keys()) == {"act", "article"}
    assert set(props["sources"]["properties"].keys()) == {
        "act", "article", "url"}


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


# --- Live-verification regressions --------------------------------------
# Found 2026-11-28 against a REAL Elasticsearch 9.5.1 single node
# (mocked unit tests cannot see these: the client mock accepts any
# mapping). Each test is xfail(strict=True) until the mapping/indexer
# fix lands — then the marker must be removed (XPASS would fail).
# The fixes are NOT applied here: es_mappings.py and
# scripts/index_to_elasticsearch.py are owned by the ES workers.

# Built-in ES token filters (a filter name NOT defined in
# settings.analysis.filter must be one of these, otherwise index
# creation fails with "failed to find filter under name [...]").
BUILTIN_FILTERS = {
    "lowercase", "uppercase", "standard", "stop", "stemmer", "snowball",
    "porter_stem", "asciifolding", "trim", "unique", "keyword", "length",
    "shingle", "word_delimiter", "word_delimiter_graph", "ngram",
    "edge_ngram", "truncate", "pattern_replace", "synonym",
    "synonym_graph", "apostrophe", "cjk_bigram", "cjk_width",
    "decimal_digit", "elision", "hunspell", "keep", "keep_types",
    "limit", "min_hash", "multiplexer", "remove_duplicates",
    "stemmer_override", "word_delimiter_graph",
}


@pytest.mark.xfail(strict=True, reason=(
    "LIVE 9.5.1: index creation fails — 'failed to find filter under "
    "name [russian_stop]' and '[russian_stemmer]'; both must be defined "
    "in settings.analysis.filter (stop/_russian_, stemmer/russian)"))
def test_all_referenced_filters_are_defined_or_builtin():
    defined = set(SETTINGS["analysis"]["filter"].keys())
    for mapping in (KB_MAPPING, TEMPLATES_MAPPING):
        analyzers = mapping["settings"]["analysis"]["analyzer"]
        for name, analyzer in analyzers.items():
            for filt in analyzer.get("filter", []):
                assert filt in defined or filt in BUILTIN_FILTERS, \
                    f"analyzer {name} references undefined filter {filt!r}"


@pytest.mark.xfail(strict=True, reason=(
    "LIVE 9.5.1: synonym parsing fails — 'Invalid synonym rule at line "
    "16 ... постановка на учёт ... position increment != 1': the "
    "synonym filter runs AFTER russian_stop, which drops 'на' while "
    "parsing the rule; ru_law_synonym must precede russian_stop"))
def test_synonym_filter_precedes_stop_filter():
    filters = SETTINGS["analysis"]["analyzer"]["ru_law"]["filter"]
    assert filters.index("ru_law_synonym") < filters.index("russian_stop")


@pytest.mark.xfail(strict=True, reason=(
    "LIVE 9.5.1: KB index creation fails — 'Invalid format: "
    "[date_optional]: Unknown pattern letter: t'; the built-in format "
    "is date_optional_time, not date_optional"))
def test_date_format_uses_valid_es_format():
    for field in ("edition_date", "verified_at"):
        fmt = KB_MAPPING["mappings"]["properties"][field]["format"]
        parts = fmt.split("||")
        assert "date_optional" not in parts
        assert "date_optional_time" in parts


@pytest.mark.xfail(strict=True, reason=(
    "LIVE 9.5.1: bulk index fails for 347/512 KB docs — 'failed to "
    "parse field [verified_at] of type [date] ... cannot parse empty "
    "datetime'; the indexer sends '' for missing dates, ES date fields "
    "reject empty strings (omit the field or send null instead)"))
def test_indexer_docs_have_no_empty_date_strings():
    import os
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
                                    "scripts"))
    from index_to_elasticsearch import load_kb_docs

    docs, _ = load_kb_docs()
    bad = [d["id"] for d in docs
           if d.get("verified_at") == "" or d.get("edition_date") == ""]
    assert not bad, f"{len(bad)} docs with empty date strings, e.g. {bad[:3]}"
