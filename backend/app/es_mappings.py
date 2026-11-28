"""Индексы и маппинги Elasticsearch для LawyerAI.

Два индекса (префикс берётся из ELASTICSEARCH_INDEX_PREFIX,
по умолчанию ``lawyerai``):

- ``{prefix}_kb`` — чанки базы знаний (512 документов);
- ``{prefix}_templates`` — шаблоны документов (203 документа).

Оба индекса используют один кастомный русский анализатор ``ru_law``:
standard-токенизатор, lowercase, русские стоп-слова, русский стеммер
и фильтр юридических синонимов. Отдельный анализатор
``ru_law_suggest`` (edge n-gram, 2–20) обслуживает поля подсказок
(``*.suggest``) для автодополнения по заголовкам и текстам.

Имена индексов и маппинги живут только здесь, чтобы скрипт индексации
(backend/scripts/index_to_elasticsearch.py) и поисковый слой
(backend/app/es_search.py) не расходились в схеме.
"""

# Юридические синонимы: группы равнозначных формулировок, которые
# пользователи употребляют взаимозаменяемо. Формат фильтра synonym:
# одна строка — одна группа, термины через запятую.
LAW_SYNONYMS = [
    "договор, контракт, соглашение",
    "увольнение, расторжение трудового договора, прекращение трудового договора",
    "аренда, наём, найм, прокат",
    "наследство, наследование, наследник",
    "неустойка, пеня, штрафная санкция",
    "иск, исковое заявление, исковое производство",
    "зарплата, заработная плата, оплата труда",
    "отпуск, ежегодный отпуск, оплачиваемый отпуск",
    "развод, расторжение брака",
    "алименты, алиментные обязательства",
    "купля-продажа, покупка, продажа",
    "доверенность, доверение",
    "банкротство, несостоятельность",
    "потребитель, покупатель",
    "жалоба, претензия, обращение",
    "регистрация, постановка на учёт",
    "дарение, дарственная, договор дарения",
    "завещание, наследственное распоряжение",
    "собственность, право собственности, владение",
    "штраф, административный штраф, денежное взыскание",
]

# Даты в базе знаний хранятся как "ДД.ММ.ГГГГ" (например "01.09.2024"),
# поэтому date-поля принимают этот формат наряду со стандартным.
RU_DATE_FORMAT = "dd.MM.yyyy||date_optional_time"

SETTINGS = {
    "analysis": {
        "filter": {
            # Встроенных имён "russian_stop"/"russian_stemmer" у ES нет —
            # фильтры надо определять явно (иначе создание индекса падает
            # с "failed to find filter under name").
            "russian_stop": {
                "type": "stop",
                "stopwords": "_russian_",
            },
            "russian_stemmer": {
                "type": "stemmer",
                "language": "russian",
            },
            "ru_law_synonym": {
                "type": "synonym",
                "synonyms": LAW_SYNONYMS,
            },
            "ru_law_edge_ngram": {
                "type": "edge_ngram",
                "min_gram": 2,
                "max_gram": 20,
            },
        },
        "analyzer": {
            "ru_law": {
                "type": "custom",
                "tokenizer": "standard",
                # Порядок важен: синонимы ДО стоп-слов — иначе стоп-слово
                # внутри синонимической группы ("постановка НА учёт")
                # выбрасывается и правило становится невалидным
                # ("Invalid synonym rule ... position increment != 1").
                "filter": [
                    "lowercase",
                    "ru_law_synonym",
                    "russian_stop",
                    "russian_stemmer",
                ],
            },
            "ru_law_suggest": {
                "type": "custom",
                "tokenizer": "standard",
                "filter": [
                    "lowercase",
                    "ru_law_edge_ngram",
                ],
            },
        },
    },
}

# Алиасы: тот же settings-блок отдельно для каждого индекса.
KB_SETTINGS = SETTINGS
TEMPLATES_SETTINGS = SETTINGS

# Поле подсказок: edge n-gram для автодополнения, поиск — обычным
# standard-анализатором, чтобы запрос не дробился на n-граммы.
SUGGEST_FIELD = {
    "type": "text",
    "analyzer": "ru_law_suggest",
    "search_analyzer": "standard",
}


def _ru_law_text(with_suggest: bool = False) -> dict:
    field = {"type": "text", "analyzer": "ru_law"}
    if with_suggest:
        field["fields"] = {"suggest": SUGGEST_FIELD}
    return field


KB_MAPPING = {
    "settings": SETTINGS,
    "mappings": {
        "properties": {
            "id": {"type": "keyword"},
            "act": {
                "type": "text",
                "analyzer": "ru_law",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "article": {"type": "keyword"},
            "part": {"type": "keyword"},
            "text": _ru_law_text(with_suggest=True),
            "tags": {"type": "keyword"},
            "edition_date": {"type": "date", "format": RU_DATE_FORMAT},
            "source_url": {"type": "keyword"},
            "verified_at": {"type": "date", "format": RU_DATE_FORMAT},
        }
    },
}

TEMPLATES_MAPPING = {
    "settings": SETTINGS,
    "mappings": {
        "properties": {
            "slug": {"type": "keyword"},
            "title": _ru_law_text(with_suggest=True),
            "category": {"type": "keyword"},
            "subcategory": {"type": "keyword"},
            "description": _ru_law_text(),
            "legal_basis": {
                "type": "nested",
                "properties": {
                    "act": {
                        "type": "text",
                        "analyzer": "ru_law",
                        "fields": {"keyword": {"type": "keyword"}},
                    },
                    "article": {"type": "keyword"},
                },
            },
            "sources": {
                "type": "nested",
                "properties": {
                    "act": {"type": "keyword"},
                    "article": {"type": "keyword"},
                    "url": {"type": "keyword"},
                },
            },
            # Сводный текст для полнотекстового поиска по шаблону:
            # заголовок + описание + тексты всех clauses.
            "text": _ru_law_text(),
            "popularity": {"type": "integer"},
        }
    },
}


def kb_index(prefix: str = "lawyerai") -> str:
    """Имя индекса базы знаний для заданного префикса."""
    return f"{prefix}_kb"


def templates_index(prefix: str = "lawyerai") -> str:
    """Имя индекса шаблонов для заданного префикса."""
    return f"{prefix}_templates"
