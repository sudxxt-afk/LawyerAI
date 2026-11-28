"""Catalogue tests added by templates-expand (2026-11-28).

Phase 1 made sources[] per-article; Phase 2 grew the catalogue 177 -> 203;
Phase 3 reverted all actrf.ru links (non-whitelist) and fixed coverage to
1:1 legal_basis <-> sources. These tests lock that state in.
"""
import glob
import json
import os
import re

from app.search import WHITELIST, is_whitelisted
from test_template_ingest import TEMPLATES_DIR, act_key, load_all

# Pre-existing non-whitelist hosts (all from the original 177 catalogue,
# none introduced by templates-expand). The test is a ratchet: no NEW
# non-whitelist host may appear, and this set may only shrink.
KNOWN_NON_WHITELIST_HOSTS = {
    "www.mos.ru",            # 214-ФЗ (mos.ru blocks datacentre IPs, 403)
    "deminform.ru",          # 353-ФЗ (dogovor-potrebitelskogo-kredita)
    "favt.gov.ru",           # air-ticket claim PDF
    "tatarstan.tpprf.ru",    # 218-ФЗ PDF (dead, 404 — see validation report)
    "kryaradm.ru",           # 256-ФЗ PDF
    "fguz-sm.ru",            # ЦБ 3854-У PDF
    # gosuslugi.ru mirrors (59-ФЗ, 98-ФЗ PDFs)
    "co30tula-r71.gosuslugi.ru",
    "ds109-gorlovka-r897.gosweb.gosuslugi.ru",
    "sh31-enakievo-r897.gosweb.gosuslugi.ru",
    "sh-erzinskaya-r93.gosweb.gosuslugi.ru",
    "sh2-ustilimsk-r138.gosweb.gosuslugi.ru",
    "ds8-zaterechnyj-r07.gosweb.gosuslugi.ru",
    "ds16-krasnoyarsk-r04.gosweb.gosuslugi.ru",
}


def _host(url):
    return re.sub(r"^https?://", "", url or "").split("/")[0].lower()


def _article_num(article):
    """Leading article number: '671 п.2' -> 671, '4, ч. 5' -> 4, 'п. 1' -> None."""
    m = re.match(r"\s*(\d+)", str(article or ""))
    return int(m.group(1)) if m else None


def _articles_match(a, b):
    na, nb = _article_num(a), _article_num(b)
    if na is not None and nb is not None:
        return na == nb
    return str(a).strip() == str(b).strip()


def test_catalogue_count_grew():
    tpl = load_all()
    assert len(tpl) >= 203, f"only {len(tpl)} templates, need >= 203"


def test_no_duplicate_slugs():
    files = glob.glob(os.path.join(TEMPLATES_DIR, "*.json"))
    slugs = [json.load(open(p, encoding="utf-8"))["slug"] for p in files]
    assert len(slugs) == len(set(slugs)), "duplicate slugs in catalogue"
    assert len(slugs) == len(load_all()), "load_all dropped templates"


def test_every_source_has_article():
    tpl = load_all()
    bad = [(slug, s) for slug, t in tpl.items()
           for s in t.get("sources", []) if not s.get("article")]
    assert not bad, f"sources[] without article: {bad[:5]}"


def test_sources_cover_every_legal_basis_article():
    """1:1 coverage: every (act, article) in legal_basis has a sources entry."""
    tpl = load_all()
    missing = []
    for slug, t in tpl.items():
        src = [(act_key(s.get("act")), s.get("article"))
               for s in t.get("sources", [])]
        for b in t.get("legal_basis", []):
            key = act_key(b.get("act"))
            if not any(k == key and _articles_match(a, b.get("article"))
                       for k, a in src):
                missing.append((slug, b.get("act"), b.get("article")))
    assert not missing, f"legal_basis articles without source: {missing[:10]}"


def test_no_actrf_links():
    """Regression: Phase 1 used actrf.ru (pattern-built URLs, not in the
    product whitelist); Phase 3 reverted all 314. Must never come back."""
    tpl = load_all()
    bad = [(slug, s["url"]) for slug, t in tpl.items()
           for s in t.get("sources", []) if "actrf.ru" in s.get("url", "")]
    assert not bad, f"actrf.ru links present: {bad[:5]}"


def test_sources_whitelisted_or_known_exception():
    """Every sources[] URL must be http(s) and on the product whitelist,
    except the documented pre-existing hosts above. New hosts fail."""
    tpl = load_all()
    bad = []
    for slug, t in tpl.items():
        for s in t.get("sources", []):
            url = s.get("url", "")
            assert url.startswith(("http://", "https://")), \
                f"{slug}: bad URL {url!r}"
            host = _host(url)
            if not is_whitelisted(url) and host not in KNOWN_NON_WHITELIST_HOSTS:
                bad.append((slug, url))
    assert not bad, f"non-whitelist sources outside known set: {bad[:10]}"
    assert WHITELIST, "product WHITELIST is empty?!"


def test_known_non_whitelist_set_only_shrinks():
    """Ratchet: the exception set documents pre-existing hosts; it may only
    shrink as they get replaced with whitelisted sources."""
    tpl = load_all()
    seen = {_host(s.get("url", "")) for t in tpl.values()
            for s in t.get("sources", [])
            if not is_whitelisted(s.get("url", ""))}
    assert seen <= KNOWN_NON_WHITELIST_HOSTS, \
        f"new non-whitelist hosts: {seen - KNOWN_NON_WHITELIST_HOSTS}"
