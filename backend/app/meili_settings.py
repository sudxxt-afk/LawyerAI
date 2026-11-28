"""Индексы и настройки Meilisearch для LawyerAI.

Два индекса (префикс берётся из MEILISEARCH_INDEX_PREFIX,
по умолчанию ``lawyerai``):

- ``{prefix}_kb`` — чанки базы знаний (512 документов);
- ``{prefix}_templates`` — шаблоны документов (500 документов).

Отличия от прежних маппингов (удалённый модуль маппингов старого
поиска, ``LAW_SYNONYMS`` оттуда же):

- **Нет nested-объектов.** ``legal_basis`` сплющивается в массив
  строк ``"Акт — ст. N"``; поле ``sources`` (с URL) в индекс не
  кладётся вообще — URL берутся из JSON-файла по slug при отдаче.
- **Нет русского стеммера.** Meilisearch для кириллицы делает только
  сегментацию + lowercase; падежные формы покрываются комбинацией
  prefix search + typo tolerance, глагольные пары и синонимы без
  общего корня — только ручными синонимами (см. ``LAW_SYNONYMS``).
- **Нет типа ``date``.** Даты хранятся ISO-строками ``YYYY-MM-DD``
  (конвертация из ``ДД.ММ.ГГГГ`` — ``to_iso_date``); пустые даты
  не отправляются. ISO-строки корректно сортируются
  лексикографически и фильтруются диапазонами.

Имена индексов и настройки живут только здесь, чтобы скрипт
индексации (``backend/scripts/index_to_meilisearch.py``) и поисковый
слой (``backend/app/meili_search.py``) не расходились в схеме.

Поправки к MEILI_DESIGN.md, выявленные при реализации:

- ``distinctAttribute: null`` из дизайна не задаётся явно: это
  значение по умолчанию, а SDK-модель сериализует ``None`` как
  отсутствие поля (``exclude_none=True``).
- В документ чанка включён ``verified_at`` (в примере документа
  в дизайне его нет): контракт chunk dicts требует этого ключа,
  как и в локальном RAG.
- Синоним ``постановка на учёт`` содержит стоп-слово ``на`` —
  дизайн (§3.4) предупреждал, что группа может молча сломаться.
  Живая проверка показала: ``update_settings`` с этой группой
  принимается нодой без ошибки, а поиск ``регистрация`` находит
  документы с ``постановка на учёт`` (см. бенчмарк в отчёте).
  Группа оставлена как есть.
"""

from datetime import datetime

# Юридические синонимы: те же 20 групп, что в прежнем
# модуле маппингов (формат: одна строка — одна группа,
# термины через запятую). Meilisearch принимает словарь
# ``{термин: [синонимы]}`` — группу разворачиваем попарно
# (``build_synonyms``): каждый термин → все остальные из группы.
# Все термы — 1–3 слова, лимиты Meilisearch (макс. 50 синонимов
# на терм, 1–3 слова на терм) соблюдены.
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

# Русские стоп-слова: стандартный список Lucene Russian (тот же,
# что использовал встроенный фильтр ``_russian_`` в ES).
# Meilisearch встроенного русского списка не имеет — задаётся вручную.
RUSSIAN_STOP_WORDS = [
    "а", "без", "более", "бы", "был", "была", "были", "было", "быть",
    "в", "вам", "вас", "весь", "во", "все", "всего", "всех", "вы",
    "где", "да", "даже", "для", "до", "его", "ее", "если", "есть",
    "ещё", "же", "за", "здесь", "и", "из", "или", "им", "их", "к",
    "как", "ко", "когда", "кто", "ли", "либо", "мне", "может", "мы",
    "на", "надо", "наш", "не", "него", "неё", "нет", "ни", "них",
    "но", "ну", "о", "об", "однако", "он", "она", "они", "оно", "от",
    "очень", "по", "под", "при", "с", "со", "так", "также", "такой",
    "там", "те", "тем", "то", "того", "тоже", "той", "только", "том",
    "ты", "у", "уже", "хотя", "чего", "чей", "чем", "что", "чтобы",
    "чьё", "чья", "эта", "эти", "это", "я",
]

# Слова, для которых опечатки запрещены явно (короткие аббревиатуры:
# typo tolerance на них и так почти не работает, но явный список
# надёжнее). В нижнем регистре — токенизатор приводит запрос
# к нижнему регистру до применения этого списка.
TYPO_DISABLED_WORDS = ["гк", "тк", "фнс", "инн", "огрн", "гибдд"]

# Порядок searchableAttributes = порядок важности (per-field boost
# в Meilisearch нет — вес поля задаётся только позицией в списке
# и правилом attributeRank).
KB_SEARCHABLE_ATTRIBUTES = ["article", "act", "text", "tags"]
KB_FILTERABLE_ATTRIBUTES = ["act", "article", "part", "tags",
                            "edition_date"]
KB_SORTABLE_ATTRIBUTES = ["edition_date"]

TEMPLATES_SEARCHABLE_ATTRIBUTES = ["title", "description", "text",
                                   "legal_basis"]
TEMPLATES_FILTERABLE_ATTRIBUTES = ["category", "subcategory",
                                   "legal_basis"]
TEMPLATES_SORTABLE_ATTRIBUTES = ["popularity"]

# rankingRules по умолчанию в Meilisearch 1.58:
# words, typo, proximity, attributeRank, sort, wordPosition,
# exactness. Шаблонам добавлен хвост popularity:desc как tiebreaker
# (популярные шаблоны выше при прочих равных).
KB_RANKING_RULES = ["words", "typo", "proximity", "attributeRank",
                    "sort", "wordPosition", "exactness"]
TEMPLATES_RANKING_RULES = KB_RANKING_RULES + ["popularity:desc"]


def build_synonyms(groups=None):
    """Развернуть группы синонимов в словарь Meilisearch.

    ``{термин: [все остальные термины группы]}``. Каждый термин
    встречается ровно в одной группе, поэтому записи не пересекаются.
    """
    out = {}
    for group in (groups if groups is not None else LAW_SYNONYMS):
        terms = [t.strip() for t in group.split(",") if t.strip()]
        for term in terms:
            out[term] = [t for t in terms if t != term]
    return out


def to_iso_date(value):
    """'ДД.ММ.ГГГГ' -> 'YYYY-MM-DD'; пустое/битое -> '' (не отправлять).

    Даты в БЗ хранятся как 'ДД.ММ.ГГГГ' (например '01.09.2024');
    ISO-формат уже возвращается как есть.
    """
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) == 10 and value[4] == "-" and value[7] == "-":
        return value  # уже ISO
    try:
        return datetime.strptime(value, "%d.%m.%Y").strftime("%Y-%m-%d")
    except ValueError:
        return ""


def from_iso_date(value):
    """'YYYY-MM-DD' -> 'ДД.ММ.ГГГГ' (формат chunk dicts локального RAG)."""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return value  # не ISO — вернуть как есть, не терять данные


def _settings_model():
    """Ленивый импорт SDK-моделей (без meilisearch-python-sdk модуль
    всё равно импортируется — настройки нужны и скрипту индексации)."""
    from meilisearch_python_sdk.models.settings import (
        MeilisearchSettings,
        MinWordSizeForTypos,
        Pagination,
        TypoTolerance,
    )
    return MeilisearchSettings, MinWordSizeForTypos, Pagination, TypoTolerance


def kb_settings():
    """MeilisearchSettings для индекса чанков БЗ."""
    MeilisearchSettings, MinWordSizeForTypos, Pagination, TypoTolerance = (
        _settings_model())
    return MeilisearchSettings(
        searchable_attributes=KB_SEARCHABLE_ATTRIBUTES,
        filterable_attributes=KB_FILTERABLE_ATTRIBUTES,
        sortable_attributes=KB_SORTABLE_ATTRIBUTES,
        ranking_rules=KB_RANKING_RULES,
        typo_tolerance=TypoTolerance(
            enabled=True,
            min_word_size_for_typos=MinWordSizeForTypos(one_typo=5,
                                                        two_typos=9),
            disable_on_words=TYPO_DISABLED_WORDS,
            # Номер статьи должен совпадать точно: иначе '421'
            # с typo tolerance потянет '422', '412'.
            disable_on_attributes=["article"],
            disable_on_numbers=True,
        ),
        stop_words=RUSSIAN_STOP_WORDS,
        synonyms=build_synonyms(),
        prefix_search="indexingTime",
        pagination=Pagination(max_total_hits=1000),
        proximity_precision="byWord",
    )


def templates_settings():
    """MeilisearchSettings для индекса шаблонов."""
    MeilisearchSettings, MinWordSizeForTypos, Pagination, TypoTolerance = (
        _settings_model())
    return MeilisearchSettings(
        searchable_attributes=TEMPLATES_SEARCHABLE_ATTRIBUTES,
        filterable_attributes=TEMPLATES_FILTERABLE_ATTRIBUTES,
        sortable_attributes=TEMPLATES_SORTABLE_ATTRIBUTES,
        ranking_rules=TEMPLATES_RANKING_RULES,
        typo_tolerance=TypoTolerance(
            enabled=True,
            min_word_size_for_typos=MinWordSizeForTypos(one_typo=5,
                                                        two_typos=9),
            disable_on_words=TYPO_DISABLED_WORDS,
            disable_on_numbers=False,
        ),
        stop_words=RUSSIAN_STOP_WORDS,
        synonyms=build_synonyms(),
        prefix_search="indexingTime",
        pagination=Pagination(max_total_hits=1000),
        proximity_precision="byWord",
    )


def kb_index(prefix: str = "lawyerai") -> str:
    """Имя индекса базы знаний для заданного префикса."""
    return f"{prefix}_kb"


def templates_index(prefix: str = "lawyerai") -> str:
    """Имя индекса шаблонов для заданного префикса."""
    return f"{prefix}_templates"
