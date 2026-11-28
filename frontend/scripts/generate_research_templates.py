#!/usr/bin/env python3
"""Regenerate frontend/src/researchTemplates.ts from the research catalogue.

Source: ~/workspace/lawyerai-research/templates.json (169 verified templates).
Run from the repo root:  python3 frontend/scripts/generate_research_templates.py

The output format must stay byte-stable for the existing entries: the QA
suite (backend/tests/test_qa_templates.py) parses RESEARCH_TEMPLATES with a
regex over consecutive `slug:` / `title:` / `category:` lines, and checks
that the frontend catalogue mirrors templates.json slug-for-slug.

Rules:
- category: English id from templates.json -> Russian name (see CATEGORIES).
- `popular: true` only for the 10 flagship slugs (kept from the first
  generation); other entries omit the field.
- description = notes, fields = 4 base fields + req_*/opt_* from
  required_fields/optional_fields, clauses = 5 generic clauses whose
  subject clause cites the template's legal_basis.
- The RESEARCH_CATEGORIES / SLUG_ALIASES footer is copied verbatim from
  the current file so manual edits there survive regeneration.
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RESEARCH = Path.home() / "workspace" / "lawyerai-research" / "templates.json"
OUT = REPO / "frontend" / "src" / "researchTemplates.ts"

CATEGORIES = {
    "business": "Бизнес",
    "work": "Работа",
    "real_estate": "Недвижимость",
    "private": "Частные",
    "money": "Финансы",
    "family": "Семья",
    "inheritance": "Наследство",
    "claims": "Претензии",
    "lawsuits": "Иски",
    "applications": "Заявления",
}

POPULAR = {
    "dogovor-okazaniya-uslug", "dogovor-podryada", "trudovoy-dogovor",
    "dogovor-nayma-kvartiry", "dogovor-kupli-prodazhi-kvartiry",
    "dogovor-zaema-fizlica", "brachniy-dogovor", "zaveshchanie",
    "pretenziya-tovar-nekachestvennyy", "isk-vzyskanie-dolga",
}

BASE_FIELDS = [
    "{ key: 'party_a', label: 'Сторона 1', type: 'text', required: true, placeholder: 'ФИО или название' }",
    "{ key: 'party_b', label: 'Сторона 2', type: 'text', required: true, placeholder: 'ФИО или название' }",
    "{ key: 'date', label: 'Дата документа', type: 'date', required: true }",
    "{ key: 'city', label: 'Город', type: 'text', required: true, placeholder: 'Москва' }",
]

CLAUSE_TAIL = [
    ("terms", "2. Условия",
     "Условия, указанные в анкете, являются существенными для данного документа. Стороны обязуются исполнять их надлежащим образом."),
    ("liability", "3. Ответственность сторон",
     "За неисполнение или ненадлежащее исполнение обязательств стороны несут ответственность в соответствии с законодательством Российской Федерации."),
    ("term", "4. Срок действия и расторжение",
     "Документ вступает в силу с даты его подписания и действует до полного исполнения обязательств."),
    ("disputes", "5. Разрешение споров",
     "Споры разрешаются путём переговоров, а при недостижении согласия — в суде в порядке, предусмотренном законом."),
]


def q(s: str) -> str:
    """Single-quote a TS string literal (catalogue strings contain none,
    but escape defensively)."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def render(t: dict) -> str:
    fields = list(BASE_FIELDS)
    fields += [
        "{ key: 'req_%d', label: %s, type: 'textarea', required: true }"
        % (i, q(label))
        for i, label in enumerate(t["required_fields"])
    ]
    fields += [
        "{ key: 'opt_%d', label: %s, type: 'textarea', required: false }"
        % (i, q(label))
        for i, label in enumerate(t.get("optional_fields") or [])
    ]
    clauses = [
        "{ id: 'subject', title: '1. Предмет', text: %s }"
        % q("Предмет документа определяется сторонами в соответствии с "
            "правовыми основаниями: " + t["legal_basis"] + ".")
    ]
    clauses += [
        "{ id: '%s', title: '%s', text: %s }" % (cid, title, q(text))
        for cid, title, text in CLAUSE_TAIL
    ]
    lines = [
        "  {",
        "    slug: %s," % q(t["slug"]),
        "    title: %s," % q(t["title"]),
        "    category: %s," % q(CATEGORIES[t["category"]]),
        "    version: '1.0',",
        "    updated_at: '2026-11-27',",
    ]
    if t["slug"] in POPULAR:
        lines.append("    popular: true,")
    lines += [
        "    description: %s," % q(t["notes"]),
        "    fields: [%s]," % ", ".join(fields),
        "    clauses: [%s]," % ", ".join(clauses),
        "  },",
    ]
    return "\n".join(lines)


def main() -> int:
    data = json.loads(RESEARCH.read_text(encoding="utf-8"))
    templates = data["templates"]
    assert data["count"] == len(templates), "templates.json count mismatch"
    assert len({t["slug"] for t in templates}) == len(templates), "dup slugs"
    for t in templates:
        assert t["category"] in CATEGORIES, t["slug"]
        assert t["title"] and t["subcategory"] and t["legal_basis"]
        assert t["required_fields"] and t["notes"]

    current = OUT.read_text(encoding="utf-8")
    marker = "\n]\n\nexport const RESEARCH_CATEGORIES"
    tail = current[current.index(marker) + len("\n]\n"):]
    # tail now starts with "\nexport const RESEARCH_CATEGORIES..."

    header = (
        "// Сгенерировано из ~/workspace/lawyerai-research/templates.json "
        "(%d проверенных шаблонов, 10 категорий).\n"
        "// Используется как встроенный каталог, пока backend недоступен; "
        "при запущенном backend\n"
        "// каталог подгружается с GET /api/templates. "
        "Правки — только через перегенерацию.\n"
        "import type { Template } from './api'\n"
        "\n"
        "export const RESEARCH_TEMPLATES: Template[] = [\n"
        % len(templates)
    )
    body = "\n".join(render(t) for t in templates)
    OUT.write_text(header + body + "\n]" + tail, encoding="utf-8")
    print(f"wrote {OUT} ({len(templates)} templates)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
