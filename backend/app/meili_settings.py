"""Индекс и настройки Meilisearch для LawyerAI.

Гибрид (2026-11-28): Meilisearch обслуживает ТОЛЬКО каталог шаблонов —
один индекс ``{prefix}_templates`` (500 документов). База знаний,
``/lawyer/search`` и чат юриста — только RAG; индекс чанков БЗ
больше не создаётся.

Отличия от прежних маппингов (удалённый модуль маппингов старого
поиска, ``LAW_SYNONYMS`` оттуда же):

- **Нет nested-объектов.** ``legal_basis`` сплющивается в массив
  строк ``"Акт — ст. N"``; поле ``sources`` (с URL) в индекс не
  кладётся вообще — URL берутся из JSON-файла по slug при отдаче.
- **Нет русского стеммера.** Meilisearch для кириллицы делает только
  сегментацию + lowercase; падежные формы покрываются комбинацией
  prefix search + typo tolerance, глагольные пары и синонимы без
  общего корня — только ручными синонимами (см. ``LAW_SYNONYMS``).

Имя индекса и настройки живут только здесь, чтобы скрипт
индексации (``backend/scripts/index_to_meilisearch.py``) и поисковый
слой (``backend/app/meili_search.py``) не расходились в схеме.

Поправки к MEILI_DESIGN.md, выявленные при реализации:

- ``distinctAttribute: null`` из дизайна не задаётся явно: это
  значение по умолчанию, а SDK-модель сериализует ``None`` как
  отсутствие поля (``exclude_none=True``).
- Синоним ``постановка на учёт`` содержит стоп-слово ``на`` —
  дизайн (§3.4) предупреждал, что группа может молча сломаться.
  Живая проверка показала: ``update_settings`` с этой группой
  принимается нодой без ошибки, а поиск ``регистрация`` находит
  документы с ``постановка на учёт`` (см. бенчмарк в отчёте).
  Группа оставлена как есть.
"""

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
TEMPLATES_SEARCHABLE_ATTRIBUTES = ["title", "description", "text",
                                   "legal_basis"]
TEMPLATES_FILTERABLE_ATTRIBUTES = ["category", "subcategory",
                                   "legal_basis"]
TEMPLATES_SORTABLE_ATTRIBUTES = ["popularity"]

# rankingRules по умолчанию в Meilisearch 1.58:
# words, typo, proximity, attributeRank, sort, wordPosition,
# exactness. Шаблонам добавлен хвост popularity:desc как tiebreaker
# (популярные шаблоны выше при прочих равных).
TEMPLATES_RANKING_RULES = ["words", "typo", "proximity", "attributeRank",
                           "sort", "wordPosition", "exactness",
                           "popularity:desc"]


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


def templates_index(prefix: str = "lawyerai") -> str:
    """Имя индекса шаблонов для заданного префикса."""
    return f"{prefix}_templates"
