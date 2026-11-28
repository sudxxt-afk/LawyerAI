"""Reference data + helpers for the merged QA suite (test_qa_*.py).

Moved here from ~/workspace/lawyerai-research/tests/conftest.py so the QA
tests run inside backend/tests/ next to the builder suite, without
overwriting the builder's conftest.py.

- Fixture data (KNOWLEDGE), the reference search / citation check and the
  spec constants (tariffs, settings tabs, whitelist) are the contract the
  product code must satisfy.
- `require_backend_module` imports the real backend modules.
- Fixtures `kb`, `valid_inn10`, `valid_inn12` live in backend/tests/conftest.py
  (pytest only collects fixtures from conftest files).
- RESEARCH_ROOT points at ~/workspace/lawyerai-research (read-only source
  of the template catalogue); override with LAWYERAI_RESEARCH_ROOT.
"""
import os
import re
import sys
import uuid
from pathlib import Path

import pytest


def unique_email(prefix: str = "qa") -> str:
    """A fresh address per test — the suite shares one DB per process,
    so re-registering the same address returns 409."""
    return f"{prefix}+{uuid.uuid4().hex[:10]}@example.com"

# Test isolation: never touch the builder's dev database. All API tests
# run against a fresh throwaway SQLite file in /tmp.
os.environ.setdefault(
    "DATABASE_URL", f"sqlite:////tmp/lawyerai_qa_{os.getpid()}.db")
os.environ.setdefault("JWT_SECRET", "qa-test-secret-not-for-prod-0123456789abcd")
# Rate limits are read by app.main at import time (module level).
# The suite registers many users from one TestClient IP, so raise the
# in-memory limits for tests only. The 5-fail lockout is a separate
# mechanism in routers/auth.py and is NOT affected by these knobs.
os.environ.setdefault("RATE_REGISTER_N", "100")
os.environ.setdefault("RATE_LOGIN_N", "100")
os.environ.setdefault("RATE_GLOBAL_N", "1000")

# Root is derived from this file's own location (backend/tests/), NOT
# hardcoded to ~/workspace/lawyerai: a hardcoded path made tests run
# from a worktree silently test the main repo instead of their own code.
LAWYERAI_ROOT = Path(os.environ.get(
    "LAWYERAI_ROOT", Path(__file__).resolve().parents[2]))
BACKEND_APP = LAWYERAI_ROOT / "backend" / "app"
RESEARCH_ROOT = Path(os.environ.get(
    "LAWYERAI_RESEARCH_ROOT", Path.home() / "workspace" / "lawyerai-research"))

if str(BACKEND_APP) not in sys.path:
    sys.path.insert(0, str(BACKEND_APP))
# The parent dir must ALSO be on sys.path so `import app.<module>`
# resolves the backend package (app/__init__.py exists).
BACKEND_DIR = LAWYERAI_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# ---------------------------------------------------------------------------
# Spec constants (from the plan PDF v1.0 + API.md) — the contract under test
# ---------------------------------------------------------------------------

WHITELIST_DOMAINS = [
    "pravo.gov.ru", "publication.pravo.gov.ru", "vsrf.ru", "ksrf.ru",
    "sudact.ru", "kad.arbitr.ru", "nalog.gov.ru", "rostrud.gov.ru",
    "rospotrebnadzor.ru", "cbr.ru", "mintrud.gov.ru", "duma.gov.ru",
    "government.ru",
    # Official sources added to the code whitelist by feature/legal-kb-fixes:
    # Minjust, Rossiyskaya Gazeta, Kremlin, Federation Council, GAS
    # Pravosudie, arbitration decisions, FSSP, Minfin.
    "minjust.gov.ru", "rg.ru", "kremlin.ru", "council.gov.ru",
    "sudrf.ru", "ras.arbitr.ru", "fssp.gov.ru", "minfin.gov.ru",
    # Plan §8: ConsultantPlus / Garant — OPEN sections only, and only
    # with lawful access. They are in the whitelist; paywalled
    # scraping is not.
    "consultant.ru", "garant.ru",
]
BLACKLIST_KINDS = ["forum", "blog", "news-retelling", "aggregator-no-source"]

TARIFFS = {
    # tariff: (lawyer_per_day, general_per_day, docs_per_month)
    "free": (10, 20, 1),
    "standard": (200, 500, 30),
    "pro": (1000, 2000, 10 ** 6),
    "team": (1000, 2000, 10 ** 6),
}

SETTINGS_TABS = {
    # plan §13.1 — every tab the UI must expose, with required fields
    "profile": ["name", "user_type", "company", "inn", "phone", "region", "timezone"],
    "chats": ["lawyer_style", "search_depth", "show_sources", "auto_title", "save_history"],
    "documents": ["default_format", "default_requisites", "doc_numbering", "trash_retention_days"],
    "notifications": ["email_checks", "email_tariff_end", "push_enabled"],
    "security": ["password_change", "two_factor", "sessions"],
    "data": ["export_all", "delete_chats", "delete_documents", "delete_account"],
    "appearance": ["theme", "chat_font_size"],
}

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
REQUIRED_ENV_VARS = [
    "OPENROUTER_API_KEY", "OPENROUTER_API_BASE", "OPENROUTER_MODEL",
    "OPENROUTER_LAWYER_MODEL", "OPENROUTER_CHEAP_MODEL", "DATABASE_URL", "JWT_SECRET",
]

# ---------------------------------------------------------------------------
# Reference knowledge base (accurate short texts, for RAG contract tests)
# Each chunk: id, act, article, part, edition_date, text, source_url, tags.
# Texts are short faithful summaries of the norm, not the full article.
# ---------------------------------------------------------------------------

KNOWLEDGE = [
    {"id": "tk-81", "act": "ТК РФ", "article": "81", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Расторжение трудового договора по инициативе работодателя. "
             "Основания: ликвидация организации, сокращение численности или штата, "
             "несоответствие работника занимаемой должности, неоднократное неисполнение "
             "трудовых обязанностей, прогул, появление на работе в состоянии опьянения, "
             "разглашение охраняемой законом тайны, совершение хищения по месту работы.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102080569",
     "tags": ["увольнение", "уволили", "работодатель", "инициатива", "прогул",
            "сокращение", "расторжение", "трудовой договор"]},
    {"id": "tk-80", "act": "ТК РФ", "article": "80", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Расторжение трудового договора по инициативе работника. "
             "Работник имеет право расторгнуть трудовой договор, предупредив об этом "
             "работодателя в письменной форме не позднее чем за две недели.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102080569",
     "tags": ["увольнение", "собственное желание", "две недели", "отработка",
            "работник", "заявление"]},
    {"id": "tk-178", "act": "ТК РФ", "article": "178", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Выходные пособия. При расторжении трудового договора в связи с ликвидацией "
             "организации либо сокращением численности или штата работнику выплачивается "
             "выходное пособие в размере среднего месячного заработка.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102080569",
     "tags": ["выходное пособие", "сокращение", "ликвидация", "средний заработок"]},
    {"id": "zpp-25", "act": "ЗоЗПП", "article": "25", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Право потребителя на обмен товара надлежащего качества. Потребитель вправе "
             "обменять непродовольственный товар надлежащего качества на аналогичный товар "
             "у продавца, если указанный товар не подошёл по форме, габаритам, фасону, "
             "расцветке, размеру или комплектации. Срок — четырнадцать дней, не считая дня покупки.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102077444",
     "tags": ["возврат", "обмен", "товар", "14 дней", "четырнадцать дней", "размер",
            "не подошёл", "магазин", "покупка", "надлежащее качество"]},
    {"id": "zpp-28", "act": "ЗоЗПП", "article": "28", "part": "5",
     "edition_date": "2024-01-01",
     "text": "Последствия нарушения исполнителем сроков выполнения работ. В случае нарушения "
             "установленных сроков выполнения работы исполнитель уплачивает потребителю за "
             "каждый день просрочки неустойку в размере трёх процентов цены выполнения работы.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102077444",
     "tags": ["неустойка", "3%", "три процента", "просрочка", "сроки", "работа",
            "исполнитель", "день"]},
    {"id": "zpp-32", "act": "ЗоЗПП", "article": "32", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Право потребителя на отказ от исполнения договора о выполнении работ. "
             "Потребитель вправе отказаться от исполнения договора о выполнении работ в "
             "любое время при условии оплаты исполнителю фактически понесённых им расходов.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102077444",
     "tags": ["отказ", "возврат", "аванс", "фактические расходы", "работа", "исполнитель"]},
    {"id": "zpp-17", "act": "ЗоЗПП", "article": "17", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Судебная защита прав потребителей. Защита прав потребителей осуществляется судом. "
             "Иски о защите прав потребителей могут быть предъявлены по месту жительства "
             "или пребывания истца. Потребители освобождаются от уплаты государственной пошлины.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102077444",
     "tags": ["суд", "иск", "подсудность", "место жительства", "госпошлина",
            "защита прав"]},
    {"id": "gk-309", "act": "ГК РФ", "article": "309", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Обязательства должны исполняться надлежащим образом в соответствии с условиями "
             "обязательства и требованиями закона.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["обязательства", "исполнение", "надлежащим образом"]},
    {"id": "gk-310", "act": "ГК РФ", "article": "310", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Недопустимость одностороннего отказа от исполнения обязательства. "
             "Односторонний отказ от исполнения обязательства не допускается, за исключением "
             "случаев, предусмотренных законом или договором.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["односторонний отказ", "исполнение", "обязательство"]},
    {"id": "gk-421", "act": "ГК РФ", "article": "421", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Свобода договора. Граждане и юридические лица свободны в заключении договора. "
             "Условия договора определяются по усмотрению сторон.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["свобода договора", "заключение", "условия"]},
    {"id": "gk-450-1", "act": "ГК РФ", "article": "450.1", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Отказ от договора. Право на односторонний отказ от договора может быть "
             "предусмотрено законом или договором. При осуществлении права на односторонний "
             "отказ договор считается расторгнутым.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["отказ от договора", "расторжение", "односторонний"]},
    {"id": "gk-606", "act": "ГК РФ", "article": "606", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Договор аренды. По договору аренды арендодатель обязуется предоставить "
             "арендатору имущество за плату во временное владение и пользование.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["аренда", "арендодатель", "арендатор", "имущество", "плата"]},
    {"id": "gk-671", "act": "ГК РФ", "article": "671", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Договор найма жилого помещения. По договору найма жилого помещения собственник "
             "предоставляет нанимателю жилое помещение за плату во временное владение и "
             "пользование для проживания в нём.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["аренда", "наём", "квартира", "жилое помещение", "наниматель",
            "проживание"]},
    {"id": "gk-779", "act": "ГК РФ", "article": "779", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Договор возмездного оказания услуг. Исполнитель обязуется по заданию заказчика "
             "оказать услуги, а заказчик обязуется оплатить эти услуги.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["услуги", "оказание услуг", "исполнитель", "заказчик", "оплата"]},
    {"id": "gk-782", "act": "ГК РФ", "article": "782", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Односторонний отказ от исполнения договора возмездного оказания услуг. "
             "Заказчик вправе отказаться от исполнения договора при условии оплаты "
             "исполнителю фактически понесённых им расходов.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["отказ", "услуги", "фактические расходы", "заказчик"]},
    {"id": "gpk-29", "act": "ГПК РФ", "article": "29", "part": "7",
     "edition_date": "2024-01-01",
     "text": "Подсудность по выбору истца. Иски о защите прав потребителей могут быть "
             "предъявлены также в суд по месту жительства или месту пребывания истца.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["подсудность", "иск", "потребитель", "место жительства", "суд"]},
    {"id": "koap-5-27", "act": "КоАП РФ", "article": "5.27", "part": "1",
     "edition_date": "2024-01-01",
     "text": "Нарушение трудового законодательства. Нарушение трудового законодательства "
             "влечёт предупреждение или наложение административного штрафа на должностных лиц.",
     "source_url": "https://pravo.gov.ru/proxy/ips/?docbody=&nd=102073458",
     "tags": ["штраф", "трудовое законодательство", "нарушение", "административный"]},
]

KB_INDEX = {(c["act"], c["article"]) for c in KNOWLEDGE}

# ---------------------------------------------------------------------------
# Reference implementations of the SPEC (not product code).
# Used to prove the fixture data + queries are answerable, and as the
# reference the builder's implementation must match. Labelled as such.
# ---------------------------------------------------------------------------

_STOPWORDS = {"по", "в", "на", "и", "с", "за", "из", "к", "о", "об", "от", "до",
              "при", "для", "как", "что", "это", "не", "если", "или", "а", "но",
              "же", "ли", "бы", "меня", "мне", "мой", "моя", "моё", "через",
              "без", "под", "над", "у", "я", "он", "она", "они", "мы", "вы"}
_ACT_ALIASES = {"тк": "ТК РФ", "трудовой кодекс": "ТК РФ", "гк": "ГК РФ",
                "гражданский кодекс": "ГК РФ", "гпк": "ГПК РФ", "коап": "КоАП РФ",
                "зозпп": "ЗоЗПП", "защите прав потребителей": "ЗоЗПП",
                "закон о защите прав потребителей": "ЗоЗПП"}


def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[а-яёa-z0-9]+", text.lower())
            if t not in _STOPWORDS and len(t) > 1}


def _stem_match(q_tok: str, hay: set) -> bool:
    """Light Russian stemming: match on first 5 chars either way."""
    stem = q_tok[:5]
    return any(h.startswith(stem) or stem.startswith(h[:5]) for h in hay)


def reference_search(query: str, chunks=None, top_n: int = 5):
    """Keyword/TF-IDF-style reference search over the fixture KB.

    Returns [(chunk, score), ...] ranked. Proves the KB fixture answers
    the control queries; the builder's RAG must rank the same articles top.
    """
    chunks = chunks if chunks is not None else KNOWLEDGE
    q_tokens = _tokens(query)
    q_numbers = set(re.findall(r"\d+(?:\.\d+)?", query))
    q_low = query.lower()
    scored = []
    for chunk in chunks:
        hay_text = _tokens(chunk["text"] + " " + " ".join(chunk["tags"]))
        score = sum(2 for t in q_tokens if _stem_match(t, hay_text))
        if chunk["article"] in q_numbers:
            score += 20
        # Act aliases match on WHOLE words only: a substring match would
        # misfire ("отказа" contains "тк", "услуг" contains "гк" is false
        # but "тк" inside other words is a real trap).
        for alias, act in _ACT_ALIASES.items():
            alias_words = alias.split()
            if all(any(_stem_match(w, q_tokens) for w in [aw]) or aw in q_tokens
                   for aw in alias_words) and act == chunk["act"]:
                score += 8
        if score > 0:
            scored.append((chunk, score))
    scored.sort(key=lambda x: -x[1])
    return scored[:top_n]


_ARTICLE_RE = re.compile(r"ст\.\s*(\d+(?:\.\d+)?)")
_ACT_WORDS = ["ТК РФ", "ГК РФ", "ГПК РФ", "КоАП РФ", "ЗоЗПП", "НК РФ", "ЖК РФ", "СК РФ"]


def extract_citations(text: str):
    """Extract (act, article) pairs cited as 'ст. N <ACT>' from an answer.

    The act is looked for AFTER the article number first (the usual
    'ст. 81 ТК РФ' order); only if absent there, before it. Searching
    'before' first misattributes when two citations share a sentence.
    """
    found = []
    for m in _ARTICLE_RE.finditer(text):
        after = text[m.end():m.end() + 40]
        before = text[max(0, m.start() - 80):m.start()]
        act = None
        for window in (after, before):
            for candidate in _ACT_WORDS:
                if candidate in window:
                    act = candidate
                    break
            if act:
                break
        if act is None and "защите прав потребителей" in (after + before).lower():
            act = "ЗоЗПП"
        found.append((act, m.group(1)))
    return found


def check_citations(text: str, kb_index=None):
    """REFERENCE post-check: return citations whose (act, article) is NOT
    in the knowledge base. Empty list = no invented norms detected."""
    kb_index = kb_index if kb_index is not None else KB_INDEX
    unknown = []
    for act, article in extract_citations(text):
        if act is None or (act, article) not in kb_index:
            unknown.append((act, article))
    return unknown


def spec_daily_limit(tariff: str, kind: str, used_today: int) -> bool:
    """REFERENCE tariff arithmetic from API.md. kind: 'lawyer' | 'general'."""
    lawyer, general, _docs = TARIFFS[tariff]
    limit = lawyer if kind == "lawyer" else general
    return used_today < limit


def make_valid_inn12() -> str:
    """Generate a checksum-valid 12-digit INN (individual)."""
    base = [5, 0, 0, 1, 0, 0, 7, 3, 2, 2]
    w1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    c1 = sum(d * w for d, w in zip(base, w1)) % 11 % 10
    w2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
    c2 = sum(d * w for d, w in zip(base + [c1], w2)) % 11 % 10
    return "".join(map(str, base + [c1, c2]))


def make_valid_snils() -> str:
    base = [1, 1, 2, 3, 4, 5, 6, 7, 8]
    total = sum(d * (9 - i) for i, d in enumerate(base))
    check = total % 101
    if check == 100:
        check = 0
    return "".join(map(str, base)) + f"{check:02d}"


def require_backend_module(name: str):
    """Import backend.app.<name> or skip the test with an explicit reason."""
    import importlib
    try:
        return importlib.import_module(f"app.{name}")
    except ModuleNotFoundError as e:
        pytest.skip(f"backend module app.{name} not implemented yet ({e})")
