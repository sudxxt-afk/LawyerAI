"""RAG: stdlib TF-IDF / keyword search over knowledge chunks.

No paid embeddings. Chunks are loaded from backend/data/knowledge/*.json
and, when the DB is seeded, from the knowledge_chunks table.
"""
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
from collections import Counter

from . import config

logger = logging.getLogger(__name__)

try:
    # Фаза 2b: лемматизация на поддерживаемом форке pymorphy2.
    # pymorphy2 мёртв на Python 3.11+ (pkg_resources, getargspec),
    # pymorphy3 2.x ставится чисто и работает без шимов.
    import pymorphy3
except ImportError:  # pymorphy3 не установлен — молча работаем по-старому
    pymorphy3 = None  # type: ignore[assignment]

try:
    # Фаза 3: numpy нужен только эмбеддингам; без него — чистый TF-IDF.
    import numpy as np
except ImportError:  # pragma: no cover - numpy есть в requirements
    np = None  # type: ignore[assignment]

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "data", "knowledge")

_STOP = set("""и в на с по к от о у за для не что как при до из со об это то же
а но или если то есть быть был была было будут может можно должен должна
должны также между после до при этом этом эта эти этот того тому тех тем
его её их мы вы он она они я ты свой своя своё свои мне тебя тебе нас вас
них него неё который которая которое которые""".split())

_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


# --- Фаза 2b: лемматизация (pymorphy3) + словарь синонимов -----------
#
# Лемматизация сводит формы одного слова («уволили» → «уволить»,
# «статьи» → «статья»), но НЕ сводит разные слова с одним смыслом:
# «обжалование» и «жалоба» — разные леммы (провал №15: КоАП 30.3 —
# в тексте ч. 1 только «жалоба», в запросе «обжалования»). Такие пары
# чинит только словарь синонимов ниже.
#
# Словарь — по ЛЕММАМ (нормальным формам): формы слова («обжалования»,
# «жалобы», «обжаловать», «жаловаться») нормализуются лемматизатором
# к ключам/значениям словаря сами. Поэтому добавлять надо только леммы.
#
# Формат: каноническое слово (лемма) -> [синонимы (леммы)].
# Как добавить пару: дописать строку вида
#     "новое-слово": ["синоним-1", "синоним-2"],
# расширение работает в ОБЕ стороны автоматически: каждое слово группы
# при токенизации дополняется всеми остальными словами группы
# (см. _SYNONYM_MAP). Держать словарь маленьким и только для пар,
# которые лемматизация точно не сводит, — иначе растёт шум.
SYNONYMS = {
    # «обжалование» ↔ «жалоба»: провал №15 (КоАП 30.3 ч. 1).
    # Только СУЩЕСТВИТЕЛЬНЫЕ. Глагольные леммы «обжаловать» /
    # «жаловаться» в группу НЕ входят — проверено замером: с ними
    # контроль «Работодатель задерживает зарплату. Куда жаловаться?»
    # ломается (top-1 — КоАП 30.3 ч. 2 вместо ТК 136/142/236):
    # «жаловаться» там — жалоба работодателю/в инспекцию, а не
    # апелляционная жалоба по КоАП. Ном. формы «обжалования»/«жалобы»
    # покрываются лемматизацией автоматически.
    "обжалование": ["жалоба"],
}


def _build_synonym_map(synonyms):
    """Развернуть SYNONYMS в карту «лемма -> остальные слова группы».

    Группа симметрична: любой её член расширяется всеми остальными,
    поэтому «обжалование» находит «жалоба» и наоборот.
    """
    groups = {}
    for canon, syns in synonyms.items():
        members = {canon} | set(syns)
        for m in members:
            groups.setdefault(m, set()).update(members)
    return {k: sorted(v - {k}) for k, v in groups.items()}


_SYNONYM_MAP = _build_synonym_map(SYNONYMS)

# Кэш разбора морфологии: parse() дорог, уникальных слов в базе мало.
# Bounded (M-C4 LOW): an unbounded process-global dict grows with
# every unseen word from user queries; at the cap it is dropped whole
# (lemmas are recomputed on demand — a cache, not state).
_LEMMA_CACHE_MAX = 20_000
_lemma_cache = {}
_morph = None
_morph_tried = False


def _get_morph():
    """Ленивый MorphAnalyzer или None, если pymorphy3 недоступен.

    None — сигнал fallback-режима: токенизация без лемм, поиск
    с префиксом-4 (старое поведение). Инициализация — один раз.
    """
    global _morph, _morph_tried
    if _morph_tried:
        return _morph
    _morph_tried = True
    if pymorphy3 is None:
        return None
    try:
        _morph = pymorphy3.MorphAnalyzer()
    except Exception:
        _morph = None
    return _morph


def lemmatize(word: str) -> str:
    """Нормальная форма слова (первая лемма) или само слово без морфологии."""
    morph = _get_morph()
    if morph is None:
        return word
    lemma = _lemma_cache.get(word)
    if lemma is None:
        try:
            lemma = morph.parse(word)[0].normal_form
        except Exception:
            lemma = word
        if len(_lemma_cache) >= _LEMMA_CACHE_MAX:
            _lemma_cache.clear()
        _lemma_cache[word] = lemma
    return lemma


def tokenize(text: str) -> list:
    """Токены запроса/чанкa: леммы + синонимы как доп. токены весом 1.0.

    Применяется ОДИНАКОВО к чанкам (при построении индекса) и к запросу,
    поэтому «обжалования» в запросе и «жалоба» в чанке встречаются
    на общем токене «жалоба» (и наоборот). Без pymorphy3 — старые
    сырые формы без синонимов (fallback, см. _get_morph).
    """
    out = []
    for raw in _TOKEN_RE.findall(text or ""):
        w = raw.lower()
        if len(w) <= 1:
            continue
        lemma = lemmatize(w)
        if lemma in _STOP or len(lemma) <= 1:
            continue
        out.append(lemma)
        out.extend(_SYNONYM_MAP.get(lemma, ()))
    return out


def _load_chunks_from_files() -> list:
    chunks = []
    if not os.path.isdir(KNOWLEDGE_DIR):
        return chunks
    for name in sorted(os.listdir(KNOWLEDGE_DIR)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(KNOWLEDGE_DIR, name), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                chunks.extend(data)
        except (OSError, ValueError) as exc:
            # M-C4: a corrupt knowledge file used to drop its chunks
            # silently — log it, so a broken KB file is visible in the
            # logs instead of quietly shrinking the search base.
            logger.warning("rag: skipping corrupt knowledge file %s: %s",
                           name, exc)
            continue
    return chunks


# --- Фаза 3: гибрид эмбеддинги + TF-IDF -------------------------------
#
# Локальная модель intfloat/multilingual-e5-small (ONNX-экспорт Xenova,
# квантованная int8, 384-dim, ~118 МБ) через onnxruntime + tokenizers.
# torch/sentence-transformers НЕ используются: они тянут ~800 МБ
# зависимостей и заметно тяжелее на CPU этой VM.
#
# Файлы модели лежат в backend/data/embeddings/ (НЕ в git, см.
# .gitignore): model_quantized.onnx, tokenizer.json. Векторы чанков
# считаются один раз и кэшируются в chunk_embeddings_<hash16>.npy
# рядом с моделью; имя файла содержит хеш содержимого чанков, поэтому
# кэш чужого набора чанков чужой набор не затирает, а повторный старт
# ничего не пересчитывает, пока чанки не менялись.
#
# Поиск: TF-IDF top-20 + эмбеддинги top-20 -> reciprocal rank fusion
# (RRF, k=60) -> top-5. Бусты (+10 за номер статьи, +2 за кодекс)
# применяются ПОСЛЕ слияния к итоговым кандидатам, в масштабе
# BOOST_SCALE: RRF-скор лежит в ~0.01-0.03, а буст в единицах TF-IDF
# (10/norm ~ 0.3-2.0) без масштаба полностью перекрыл бы слияние.
#
# Если модель недоступна (нет файлов, нет onnxruntime/numpy, ошибка
# загрузки) — чистый TF-IDF, без падения, с записью в лог. То же —
# если чанки не совпали ни с одним кэшем и посчитать векторы не
# удалось. Поведение kb.search(query, top_k) снаружи не меняется.
EMBEDDINGS_DIR = os.path.join(BASE_DIR, "data", "embeddings")
EMBEDDING_MODEL = os.path.join(EMBEDDINGS_DIR, "model_quantized.onnx")
EMBEDDING_TOKENIZER = os.path.join(EMBEDDINGS_DIR, "tokenizer.json")
EMBEDDING_DIM = 384
EMBEDDING_BATCH = 32
TFIDF_FUSE_TOP = 20
EMBEDDING_FUSE_TOP = 20
RRF_K = 60
# Масштаб бустов после RRF (см. комментарий выше). Подобрано замером
# на rag_eval.jsonl: 0.05 — буст за номер статьи остаётся решающим,
# но не перекрывает слияние полностью.
BOOST_SCALE = 0.05


def rrf_fuse(ranked_lists, k=RRF_K):
    """Reciprocal rank fusion нескольких ранжированных списков индексов.

    Чистая функция, детерминирована, без модели: скор индекса —
    сумма 1/(k+ранг) по всем спискам, где он встретился. Возвращает
    список (индекс, скор), отсортированный по убыванию скора.
    """
    scores = {}
    for ranked in ranked_lists:
        for rank, idx in enumerate(ranked, start=1):
            scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])


def _chunk_embedding_text(ch):
    """Тот же текст, что индексирует TF-IDF: акт + статья + теги + текст.

    Теги — ВПЕРЕДИ текста: у длинных чанков-списков (ТК 81 ч. 1,
    ~3200 знаков) хвост обрезается усечением энкодеров (эмбеддинги:
    512 токенов; реранкер: 192 токена), и теги в конце до моделей
    просто не доходят. Впереди они видны обеим моделям всегда.
    """
    return " ".join([ch.get("act", ""), ch.get("article", ""),
                     " ".join(ch.get("tags", [])), ch.get("text", "")])


def _chunks_hash(chunks):
    """SHA-256 по содержимому чанков (порядок важен) — ключ кэша векторов."""
    h = hashlib.sha256()
    for ch in chunks:
        h.update(_chunk_embedding_text(ch).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


class _Embedder:
    """ONNX-энкодер e5-small: mean pooling + L2-нормализация.

    Загружается лениво, один раз на процесс. Любая ошибка — available=False,
    поиск молча работает на чистом TF-IDF (см. KnowledgeBase.search).
    """

    def __init__(self):
        self.available = False
        self._sess = None
        self._tok = None
        if np is None:
            logger.warning("rag embeddings disabled: numpy not installed")
            return
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            logger.warning("rag embeddings disabled: %s", exc)
            return
        if not os.path.exists(EMBEDDING_MODEL) or \
                not os.path.exists(EMBEDDING_TOKENIZER):
            logger.warning(
                "rag embeddings disabled: model files not found in %s",
                EMBEDDINGS_DIR)
            return
        try:
            self._tok = Tokenizer.from_file(EMBEDDING_TOKENIZER)
            self._tok.enable_truncation(max_length=512)
            self._tok.enable_padding()
            self._sess = ort.InferenceSession(
                EMBEDDING_MODEL, providers=["CPUExecutionProvider"])
            self.available = True
        except Exception as exc:  # noqa: BLE001 — любая ошибка загрузки
            logger.warning("rag embeddings disabled: failed to load model: %s",
                           exc)

    def encode(self, texts, prefix=""):
        """Векторы (n, 384), L2-нормированные. e5 требует префиксы
        'query: ' / 'passage: ' — без них качество заметно ниже."""
        if not self.available:
            raise RuntimeError("embedder not available")
        prefixed = [prefix + (t or "") for t in texts]
        out = []
        for i in range(0, len(prefixed), EMBEDDING_BATCH):
            batch = prefixed[i:i + EMBEDDING_BATCH]
            enc = self._tok.encode_batch(batch)
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            hidden = self._sess.run(
                None, {"input_ids": ids, "attention_mask": mask,
                       "token_type_ids": np.zeros_like(ids)})[0]
            m = mask[..., None].astype(np.float32)
            emb = (hidden * m).sum(axis=1) / m.sum(axis=1)
            emb = emb / np.linalg.norm(emb, axis=1, keepdims=True)
            out.append(emb.astype(np.float32))
        return np.vstack(out) if out else np.zeros((0, EMBEDDING_DIM),
                                                   dtype=np.float32)


_embedder = None
_embedder_tried = False


def _get_embedder():
    """Синглтон _Embedder (ленивый) или None, если модель недоступна."""
    global _embedder, _embedder_tried
    if _embedder_tried:
        return _embedder
    _embedder_tried = True
    if os.environ.get("LAWYERAI_DISABLE_EMBEDDINGS"):
        logger.info("rag embeddings disabled by LAWYERAI_DISABLE_EMBEDDINGS")
        _embedder = None
        return None
    emb = _Embedder()
    _embedder = emb if emb.available else None
    return _embedder


# --- Фаза 4: переранжирование cross-encoder'ом ------------------------
#
# Модель — cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 (ONNX-экспорт
# optimum, квантованный int8 AVX512-VNNI, 12 слоёв, hidden 384,
# ~118 МБ): мультиязычный реранкер, обученный на mMARCO (13 языков,
# включая русский). Англоязычные ms-marco MiniLM от Xenova для
# русских запросов не подходят, а bge-reranker-base заметно тяжелее
# (~278M параметров). torch/sentence-transformers не используются —
# тот же подход, что и в Фазе 3: onnxruntime + tokenizers.
#
# Файлы модели лежат в backend/data/reranker/ (НЕ в git, см.
# .gitignore): model_quantized.onnx, tokenizer.json. Вход — пара
# (вопрос, текст чанка), выход — один логит релевантности
# (logits[:, 0]); модель принимает только input_ids и attention_mask
# (без token_type_ids — XLM-R-стиль, сегменты не используются).
#
# Поиск: TF-IDF top-20 + эмбеддинги top-20 -> RRF (k=60) ->
# cross-encoder по top-20 слияния -> сортировка по логиту ->
# бусты ПОСЛЕ реранжирования (масштаб RERANK_BOOST_SCALE, подобран
# замером — логиты на порядки больше RRF-скоров, поэтому масштаб
# BOOST_SCALE=0.05 здесь не годится) -> top-5.
#
# Если модель недоступна (нет файлов, нет onnxruntime/numpy, ошибка
# загрузки) — ровно поведение Фазы 3 (гибрид без реранкера), без
# падения, с записью в лог. Kill-switch для опсов — env
# LAWYERAI_DISABLE_RERANKER=1. Поведение kb.search(query, top_k)
# снаружи не меняется.
RERANKER_DIR = os.path.join(BASE_DIR, "data", "reranker")
RERANKER_MODEL = os.path.join(RERANKER_DIR, "model_quantized.onnx")
RERANKER_TOKENIZER = os.path.join(RERANKER_DIR, "tokenizer.json")
# Число кандидатов слияния, идущих на переранжирование. Замер на
# rag_eval.jsonl: top-10 ЛУЧШЕ top-20 (recall@5 0.969 против 0.939
# при maxlen=512; MRR 0.823 против 0.807) — реранкер на 11-20-м
# местах чаще продвигает шум, чем спасает правильные чанки, — и
# вдвое быстрее. См. отчёт Фазы 4.
RERANK_TOP_N = 10
RERANK_BATCH = 10
# Усечение пары (вопрос, чанк) в токенах. Замер: maxlen=192 даёт
# лучшие метрики при top-10 (recall@5=0.969, MRR=0.852, контрольные
# 1.000), а 512 — хуже (0.959 / 0.823 / 0.900): хвост длинных
# чанков-списков для реранкера шум, а не сигнал. 128 чуть выше по
# MRR (0.861), но ломает контрольный вопрос про залив квартиры.
RERANK_MAX_LEN = 192
# Масштаб бустов после реранжирования. Логиты реранкера лежат
# примерно в [-8, +8], разрывы между соседними кандидатами — порядка
# 0.5-3. Буст 12/norm*scale при типичной норме документа 5-15 даёт
# ~0.1-0.2 при scale=0.1: решает только близкие связки, реранкер
# не перекрывает. Замер на rag_eval.jsonl (top-10, maxlen=192):
# scale 0 / 0.05 / 0.1 / 0.2 дают одинаковые метрики (recall@5=0.980,
# MRR=0.858), scale=0.5 — MRR 0.863 (+0.005, в пределах шума одного
# вопроса). Оставлен 0.1: буст по заданию фазы должен быть маленькой
# добавкой, а не вторым реранкером; явные запросы «статья N» при
# scale=0.1 держат top-1 (см. test_reranked_article_boost_after_rerank).
RERANK_BOOST_SCALE = 0.1


class _Reranker:
    """ONNX cross-encoder: логит релевантности пары (вопрос, чанк).

    Загружается лениво, один раз на процесс. Любая ошибка —
    available=False, поиск молча работает как в Фазе 3
    (см. KnowledgeBase.search).
    """

    def __init__(self):
        self.available = False
        self._sess = None
        self._tok = None
        self._use_type_ids = False
        if np is None:
            logger.warning("rag reranker disabled: numpy not installed")
            return
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            logger.warning("rag reranker disabled: %s", exc)
            return
        if not os.path.exists(RERANKER_MODEL) or \
                not os.path.exists(RERANKER_TOKENIZER):
            logger.warning(
                "rag reranker disabled: model files not found in %s",
                RERANKER_DIR)
            return
        try:
            self._tok = Tokenizer.from_file(RERANKER_TOKENIZER)
            self._tok.enable_truncation(max_length=RERANK_MAX_LEN)
            self._tok.enable_padding()
            # intra_op=2: на этой VM 4 vCPU при 1.5 shared CPU дефолт
            # (4 потока) даёт contention — замер: 10 пар ~480 мс
            # против ~260 мс при 2 потоках (maxlen=192). inter_op=1:
            # параллелизма между операторами здесь нет.
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            self._sess = ort.InferenceSession(
                RERANKER_MODEL, opts, providers=["CPUExecutionProvider"])
            self._use_type_ids = any(
                i.name == "token_type_ids" for i in self._sess.get_inputs())
            self.available = True
        except Exception as exc:  # noqa: BLE001 — любая ошибка загрузки
            logger.warning("rag reranker disabled: failed to load model: %s",
                           exc)

    def score(self, query, texts):
        """Логиты релевантности (n,) для пар (query, текст).

        Батчами по RERANK_BATCH; пустой список текстов — пустой массив.
        """
        if not self.available:
            raise RuntimeError("reranker not available")
        if not texts:
            return np.zeros((0,), dtype=np.float32)
        pairs = [(query, t or "") for t in texts]
        out = []
        for i in range(0, len(pairs), RERANK_BATCH):
            batch = pairs[i:i + RERANK_BATCH]
            enc = self._tok.encode_batch(batch)
            feed = {
                "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array(
                    [e.attention_mask for e in enc], dtype=np.int64),
            }
            if self._use_type_ids:
                feed["token_type_ids"] = np.array(
                    [e.type_ids for e in enc], dtype=np.int64)
            logits = self._sess.run(None, feed)[0]
            out.append(logits[:, 0].astype(np.float32))
        return np.concatenate(out) if out else np.zeros((0,), dtype=np.float32)


_reranker = None
_reranker_tried = False


def _get_reranker():
    """Синглтон _Reranker (ленивый) или None, если модель недоступна."""
    global _reranker, _reranker_tried
    if _reranker_tried:
        return _reranker
    try:
        if os.environ.get("LAWYERAI_DISABLE_RERANKER"):
            logger.info("rag reranker disabled by LAWYERAI_DISABLE_RERANKER")
            _reranker = None
            return None
        rr = _Reranker()
        _reranker = rr if rr.available else None
        return _reranker
    finally:
        # V-44: помечать tried только после завершения загрузки, а не до:
        # иначе прерванный первый запрос навсегда оставляет реранкер None.
        _reranker_tried = True


# --- Фаза 5: HyDE (Hypothetical Document Embeddings) ------------------
#
# Перед поиском LLM пишет короткий гипотетический ответ на вопрос
# (2–4 предложения, «как если бы знал закон»), его эмбеддинг ищется
# по базе так же, как эмбеддинг вопроса, а кандидаты обоих поисков
# сливаются RRF ДО реранкера. Черновик похож на текст нормы
# (нормативная лексика, структура ответа), поэтому плотный поиск по
# нему находит чанки, которые вопрос-коротышка эмбеддингом не дотягивает.
#
# Механизм HyDE-поиска — ТОЛЬКО эмбеддинги, без TF-IDF. Обоснование:
# черновик — текст, похожий на пассаж, а не на запрос: плотная
# близость здесь и есть сигнал. TF-IDF по черновику опасен: модель
# может выдумать номер статьи или термин, а TF-IDF сопоставил бы
# выдумку буквально и поднял бы неверный чанк (вплоть до буста за
# номер статьи). Плюс один encode черновика — миллисекунды, а второй
# TF-IDF-проход по базе — лишний.
#
# Graceful degradation (обязательно):
# - флаг: HYDE_ENABLED (config, по умолчанию true) + kill-switch
#   LAWYERAI_DISABLE_HYDE=1 на каждый запрос;
# - по умолчанию HyDE включён ТОЛЬКО когда LLM реально доступен:
#   в mock-режиме (нет OPENROUTER_API_KEY) hyde_available() False,
#   и поиск работает ровно как раньше — ни одного вызова LLM;
# - любая ошибка генерации черновика (таймаут, ошибка API, mock)
#   — молчаливый откат на обычный поиск, без падения запроса;
# - без эмбеддингов HyDE тоже не работает: в TF-IDF-fallback ветке
#   поиска черновик вообще не генерируется (незачем тратить вызов
#   LLM, когда его результат некуда применить).
# Модели НЕ меняются: тот же e5-small, тот же реранкер.
HYDE_SYSTEM_PROMPT = (
    "Ты — юрист. Напиши краткий гипотетический ответ (2–4 предложения) "
    "на вопрос пользователя так, как если бы ты знал закон. "
    "Не придумывай номера статей, даты и названия актов: пиши только "
    "общий смысл нормы своими словами."
)
HYDE_MAX_TOKENS = 300
HYDE_TEMPERATURE = 0.3
# Таймаут генерации черновика: это шаг внутри поиска, а не ответ
# пользователю, — долгий висящий вызов хуже, чем его отсутствие.
HYDE_TIMEOUT = 15.0


def hyde_available() -> bool:
    """Включён ли HyDE для этого запроса.

    False, когда: выключен флагом HYDE_ENABLED=false, стоит kill-switch
    LAWYERAI_DISABLE_HYDE, или LLM недоступен (mock-режим без ключа
    OpenRouter — черновик сгенерировать нечем)."""
    if os.environ.get("LAWYERAI_DISABLE_HYDE"):
        return False
    if not config.HYDE_ENABLED:
        return False
    try:
        from .llm import is_mock_mode
    except Exception:  # noqa: BLE001 — без llm черновика нет
        return False
    return not is_mock_mode()


def _generate_hyde_draft(query: str):
    """Гипотетический ответ на вопрос (2–4 предложения) + usage, или
    (None, None).

    None при ЛЮБОЙ проблеме (нет ключа, таймаут, ошибка API) —
    вызывающий код молча откатывается на обычный поиск. Идёт через
    llm.chat_complete с task='hyde' (дешёвая модель, см. CHEAP_TASKS),
    поэтому персональные данные в запросе анонимизируются, как в
    любом исходящем вызове. Usage возвращается, чтобы вызов HyDE
    считался в токенах/стоимости ответа (M-S9), а не прятался за
    одним bump_counter.
    """
    try:
        from .llm import chat_complete
    except Exception as exc:  # noqa: BLE001 — без llm черновика нет
        logger.warning("hyde draft unavailable (llm import): %s", exc)
        return None, None
    try:
        text, usage = chat_complete(
            [{"role": "system", "content": HYDE_SYSTEM_PROMPT},
             {"role": "user", "content": query}],
            task="hyde", temperature=HYDE_TEMPERATURE,
            max_tokens=HYDE_MAX_TOKENS, timeout=HYDE_TIMEOUT)
        draft = (text or "").strip()
        return (draft or None), usage
    except Exception as exc:  # noqa: BLE001 — таймаут/API/mock: тихий откат
        logger.warning("hyde draft failed, plain search: %s", exc)
        return None, None


# --- Фаза 6: полнотекстовый поиск SQLite FTS5 ---------------------------
#
# Лексический поиск (раньше — чистый TF-IDF по всем чанкам в памяти)
# переведён на двухступенчатую схему: FTS5 — кандидат-генерация,
# TF-IDF — ранжирование кандидатов. In-memory SQLite с виртуальной
# таблицей tokenize='unicode61', одна колонка content. Строка индекса —
# тот же поток токенов, что у TF-IDF (tokenize(): леммы pymorphy3 +
# синонимы), поэтому запрос и индекс говорят на одном языке, а
# морфология («уволили» → «уволить», «статьи» → «статья») работает
# без отдельного русского стеммера и без новых зависимостей —
# только stdlib sqlite3. rowid = индекс чанка.
#
# Почему НЕ чистый bm25: замер на rag_eval.jsonl (322 вопроса, 703
# чанка) показал, что ранжирование одним bm25 ХУЖЕ настроенного
# TF-IDF (recall@5 0.820 против 0.894, MRR 0.640 против 0.711):
# bm25 не знает скидки 0.5 для префикс-4-расширенных термов, и
# расширение («увол*» → десятки лемм) заливает запрос равноправными
# термами. Поэтому bm25 только отбирает кандидатов, а порядок
# задаёт TF-IDF — релевантность получается ровно как у чистого
# TF-IDF (множество кандидатов = все документы с ненулевым
# TF-IDF-скором: MATCH — OR тех же расширенных лемм по тому же
# потоку токенов, скоры те же), а выигрыш — в скорости и в
# масштабировании: вместо скана всех чанков при каждом запросе —
# обращение к инвертированному индексу.
#
# Почему in-memory, а не файл: схема хранения не меняется, индекс
# строится при загрузке базы (~703 чанка — миллисекунды) и всегда
# синхронен с чанками; отдельный файл потребовал бы инвалидации
# при каждом обновлении БЗ. При росте базы в разы пересмотреть:
# перейти на файл + перестройку по хешу чанков.
#
# Fallback: если в сборке sqlite3 нет FTS5 (проба при построении
# индекса) или стоит kill-switch LAWYERAI_DISABLE_FTS5=1 — индекс
# не строится, поиск молча работает на чистом TF-IDF, как раньше.
# Поведение kb.search() снаружи не меняется.
_FTS5_CHECKED = False
_FTS5_OK = False


def _sqlite_has_fts5() -> bool:
    """Есть ли FTS5 в этой сборке sqlite3 (кэшированная проба).

    Тесты сбрасывают _FTS5_CHECKED/_FTS5_OK, чтобы смоделировать
    сборку без FTS5 (см. tests/test_fts5_search.py)."""
    global _FTS5_CHECKED, _FTS5_OK
    if _FTS5_CHECKED:
        return _FTS5_OK
    _FTS5_CHECKED = True
    try:
        con = sqlite3.connect(":memory:")
        try:
            con.execute(
                "CREATE VIRTUAL TABLE _fts5_probe "
                "USING fts5(x, tokenize='unicode61')")
            con.execute("INSERT INTO _fts5_probe VALUES ('тест')")
            _FTS5_OK = bool(list(con.execute(
                "SELECT * FROM _fts5_probe "
                "WHERE _fts5_probe MATCH 'тест'")))
        finally:
            con.close()
    except Exception:  # noqa: BLE001 — нет FTS5: чистый TF-IDF
        _FTS5_OK = False
    return _FTS5_OK


def _fts5_enabled() -> bool:
    """Kill-switch для опсов + проба наличия FTS5."""
    if os.environ.get("LAWYERAI_DISABLE_FTS5"):
        return False
    return _sqlite_has_fts5()


# Кандидатов FTS5 НЕ ограничиваем SQL LIMIT: на rag_eval.jsonl
# (322 вопроса, 703 чанка) лимит 100 и его отсутствие различаются
# на ~0.001 MRR (один вопрос, одна позиция — шум), а тест
# релевантности требует строго «не хуже чистого TF-IDF». Без лимита
# множество кандидатов — это все совпадения FTS5, т.е. ровно чанки
# с ненулевым TF-IDF-скором, и лексический топ-20 совпадает с чистым
# TF-IDF. Плата — p95 лексической ступени 11.8 мс против 5.9 мс
# с лимитом 100; в худшем случае (запрос из частых слов) стоимость
# равна чистому TF-IDF — не хуже, чем до Фазы 6.


class KnowledgeBase:
    """In-memory index over legal chunks (FTS5, TF-IDF fallback)."""

    def __init__(self, chunks=None, use_embeddings=True, use_reranker=True,
                 use_hyde=True):
        self.chunks = chunks if chunks is not None else _load_chunks_from_files()
        self.use_embeddings = use_embeddings
        self.use_reranker = use_reranker
        self.use_hyde = use_hyde
        # M-C4: how the last search() actually retrieved — the UI shows
        # a degraded mode instead of silently serving TF-IDF-only
        # answers. {"mode": "hybrid" | "hybrid_no_rerank" | "tfidf" |
        # "unavailable", "degraded": bool, "embeddings"/"reranker"/
        # "hyde": bool}. Set by search(); "unknown" before any search.
        self.last_retrieval = {"mode": "unknown", "degraded": True,
                               "embeddings": False, "reranker": False,
                               "hyde": False}
        # M-S9: usage of the last HyDE draft call (None when HyDE did
        # not run) — the chats router adds it to the answer's tokens
        # and cost instead of hiding a real model call.
        self.last_hyde_usage = None
        # Фаза 3: векторы чанков — при первом поиске (см.
        # _ensure_embeddings) или заранее через warmup() из lifespan
        # (V-44): get_kb() в lifespan греет TF-IDF-индекс и модели.
        self._embeddings = None
        self._embeddings_tried = False
        # Фаза 6: FTS5-индекс (см. _build_fts5_index); при его
        # недоступности поиск идёт чистым TF-IDF (fts_available=False).
        self._fts_conn = None
        self._fts_lock = threading.Lock()
        self.fts_available = False
        self._build_index()

    def reload(self):
        self.chunks = _load_chunks_from_files()
        self._embeddings = None
        self._embeddings_tried = False
        self._build_index()

    def _ensure_embeddings(self):
        """Матрица векторов чанков (n, 384) или None, если эмбеддинги
        недоступны. Кэш: chunk_embeddings_<hash16>.npy в EMBEDDINGS_DIR;
        повторный старт не пересчитывает векторы, пока чанки не менялись.
        Временный KB с другим набором чанков (веб-чанки в chats.py)
        свой кэш не затирает — имя файла содержит хеш чанков."""
        if self._embeddings_tried:
            return self._embeddings
        # V-44: _embeddings_tried ставится в finally — только ПОСЛЕ
        # завершения вычисления. Раньше флаг ставился до долгого encode
        # (~2 мин CPU на первом запросе): прерванный по таймауту запрос
        # оставлял флаг True, и все следующие запросы молча шли чистым
        # TF-IDF без эмбеддингов и реранкера.
        try:
            if not self.use_embeddings or not self.chunks or np is None:
                return None
            embedder = _get_embedder()
            if embedder is None:
                return None
            try:
                cache = os.path.join(
                    EMBEDDINGS_DIR,
                    f"chunk_embeddings_{_chunks_hash(self.chunks)[:16]}.npy")
                if os.path.exists(cache):
                    arr = np.load(cache)
                    if arr.shape == (len(self.chunks), EMBEDDING_DIM):
                        self._embeddings = arr
                        return arr
                    logger.warning("rag embeddings cache shape mismatch, "
                                   "recomputing: %s", cache)
                texts = [_chunk_embedding_text(c) for c in self.chunks]
                arr = embedder.encode(texts, prefix="passage: ")
                try:
                    os.makedirs(EMBEDDINGS_DIR, exist_ok=True)
                    np.save(cache, arr)
                    # Устаревшие кэши (другой хеш чанков) НЕ удаляем: каждый
                    # файл ~0.7 МБ, а удаление чужого кэша заставило бы
                    # пересчитывать векторы основной базы (~100 с CPU).
                except OSError as exc:
                    logger.warning("rag embeddings cache not saved: %s", exc)
                self._embeddings = arr
                return arr
            except Exception as exc:  # noqa: BLE001 — чистый TF-IDF вместо падения
                logger.warning("rag embeddings unavailable, TF-IDF only: %s", exc)
                return None
        finally:
            self._embeddings_tried = True

    def warmup(self):
        """Прогрев моделей при старте (V-44): эмбеддинги чанков и реранкер
        грузятся в lifespan, а не лениво при первом поиске, чтобы первый
        запрос не падал в тихий TF-IDF-fallback через 20 с. Не роняет
        старт, если моделей нет: тогда _ensure_embeddings вернёт None."""
        self._ensure_embeddings()
        if self.use_reranker:
            try:
                _get_reranker()
            except Exception as exc:  # noqa: BLE001 — без реранкера поиск жив
                logger.warning("rag reranker warmup failed: %s", exc)

    def _embedding_ranked(self, query, top_n):
        """Top-N индексов чанков по косинусной близости эмбеддингов
        (векторы уже L2-нормированы — близость = скалярное произведение).
        Пустой список, если эмбеддинги недоступны."""
        emb = self._ensure_embeddings()
        if emb is None:
            return []
        embedder = _get_embedder()
        if embedder is None:
            return []
        qvec = embedder.encode([query], prefix="query: ")[0]
        sims = emb @ qvec
        order = np.argsort(-sims)[:top_n]
        return [int(i) for i in order]

    def _hyde_ranked(self, query, top_n=EMBEDDING_FUSE_TOP):
        """Top-N по эмбеддингу HyDE-черновика (только эмбеддинги,
        без TF-IDF — см. комментарий к Фазе 5). Пустой список, когда
        HyDE выключен (флаг/kill-switch/use_hyde=False/mock-режим),
        черновик не сгенерировался или эмбеддинги недоступны."""
        if not self.use_hyde or not hyde_available():
            return []
        draft, usage = _generate_hyde_draft(query)
        if not draft:
            return []
        if usage:
            # M-S9: record the real HyDE call for token/cost accounting.
            from .costs import cost_of
            from .llm import CHEAP_MODEL

            self.last_hyde_usage = {
                "model": CHEAP_MODEL,
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "total_tokens": usage.get("total_tokens", 0),
                "cost_usd": cost_of(
                    CHEAP_MODEL, usage.get("prompt_tokens", 0),
                    usage.get("completion_tokens", 0)),
            }
        return self._embedding_ranked(draft, top_n)

    def _build_index(self):
        self.doc_tokens = []
        df = Counter()
        for ch in self.chunks:
            text = " ".join([ch.get("act", ""), ch.get("article", ""),
                             ch.get("text", ""), " ".join(ch.get("tags", []))])
            toks = tokenize(text)
            self.doc_tokens.append(Counter(toks))
            for t in set(toks):
                df[t] += 1
        n = max(len(self.chunks), 1)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        self.n = n
        # Фаза 1: норма документа для косинусной нормализации скора.
        # Без неё длинные чанки-списки (ТК 81 ч. 1, НК 333.36 ч. 1,
        # КоАП 4.5 ч. 1) захватывают top-1 по любому запросу: их сырая
        # сумма TF-IDF растёт с длиной, а короткие точные чанки тонут.
        # После расширения базы до 480 чанков это обрушило recall@5
        # с 0.714 до 0.214; с нормализацией — 0.847.
        self.doc_norms = [
            math.sqrt(sum((c * self.idf.get(t, 1.0)) ** 2
                          for t, c in doc.items())) or 1.0
            for doc in self.doc_tokens
        ]
        # prefix index for word-form matching (Russian morphology):
        # "уволили" and "увольнение" share the prefix "увол".
        # Фаза 2b: префикс-4 ОСТАЛСЯ, хотя лемматизация работает, —
        # замер показал, что без него хуже (recall@5 0.847→0.837,
        # MRR 0.644→0.606): лемматизация не сводит пары с разными
        # леммами («увольнение»/«уволить», «задержка»/«задерживать»,
        # «пропуск»/«пропустить»), а префикс-4 их ловит. Префикс —
        # дополнение к леммам, а не замена; он же — fallback, когда
        # pymorphy3 недоступен (тогда лемм нет вовсе, см. search).
        self.prefix_index = {}
        for t in df:
            if len(t) >= 4:
                self.prefix_index.setdefault(t[:4], set()).add(t)
        # Фаза 6: FTS5-индекс по тем же чанкам (см. _build_fts5_index).
        self._build_fts5_index()

    def _build_fts5_index(self):
        """In-memory FTS5-индекс по лемматизированному тексту чанков.

        Вызывается из _build_index (и, значит, из reload()): старый
        коннект закрывается, новый строится по текущим чанкам.
        Любая ошибка — fts_available=False, поиск идёт чистым TF-IDF.
        """
        old = getattr(self, "_fts_conn", None)
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001 — закрытие не роняет индекс
                pass
        self._fts_conn = None
        self.fts_available = False
        if not _fts5_enabled():
            return
        try:
            con = sqlite3.connect(":memory:", check_same_thread=False)
            con.execute(
                "CREATE VIRTUAL TABLE fts USING fts5(content, "
                "tokenize='unicode61')")
            rows = []
            for ch in self.chunks:
                text = " ".join([ch.get("act", ""), ch.get("article", ""),
                                 ch.get("text", ""),
                                 " ".join(ch.get("tags", []))])
                rows.append((" ".join(tokenize(text)),))
            con.executemany(
                "INSERT INTO fts(rowid, content) VALUES (?, ?)",
                [(i, t) for i, (t,) in enumerate(rows)])
            con.commit()
            self._fts_conn = con
            self.fts_available = True
        except Exception as exc:  # noqa: BLE001 — чистый TF-IDF вместо падения
            logger.warning("rag fts5 disabled: %s", exc)
            self._fts_conn = None
            self.fts_available = False

    def _fts5_candidates(self, q: dict) -> list | None:
        """Индексы чанков-кандидатов из FTS5 (в порядке bm25).

        None — FTS5 недоступен (индекс не построен или запрос к нему
        упал): вызывающий код падает на чистый TF-IDF по всем чанкам.
        Пустой список — FTS5 отработал, совпадений нет.
        MATCH — OR точных лемм из расширенного запроса (ключи q:
        леммы + префикс-4-расширение _expand_query). Порядок bm25
        здесь — только порядок кандидатов; итоговый порядок задаёт
        TF-IDF (см. _tfidf_ranked). LIMIT намеренно нет: возвращаются
        ВСЕ совпадения FTS5 — это ровно чанки с ненулевым TF-IDF-скором,
        поэтому лексический топ-20 совпадает с чистым TF-IDF (см.
        комментарий выше у KnowledgeBase). Соединение одно на KB; запросы
        сериализует лок, т.к. kb.search выполняется в потоках
        (asyncio.to_thread).
        """
        if not self.fts_available or self._fts_conn is None:
            return None
        terms = [t for t in q if t]
        if not terms:
            return None
        match = " OR ".join('"%s"' % t for t in terms)
        try:
            with self._fts_lock:
                rows = self._fts_conn.execute(
                    "SELECT rowid FROM fts WHERE fts MATCH ? "
                    "ORDER BY bm25(fts)",
                    (match,)).fetchall()
        except Exception as exc:  # noqa: BLE001 — TF-IDF вместо падения
            logger.warning("rag fts5 query failed, TF-IDF fallback: %s", exc)
            return None
        return [rowid for (rowid,) in rows]

    def _expand_query(self, q: Counter) -> dict:
        """Expand query tokens with same-prefix-4 document tokens
        (discounted weight 0.5) so word forms match each other."""
        expanded = dict(q)
        for term, w in list(q.items()):
            if len(term) < 4:
                continue
            for doc_term in self.prefix_index.get(term[:4], ()): 
                if doc_term != term:
                    expanded[doc_term] = max(expanded.get(doc_term, 0.0),
                                             w * 0.5)
        return expanded

    def _tfidf_ranked(self, q: Counter) -> list:
        """Лексический поиск: FTS5-кандидаты + TF-IDF (Фаза 6),
        иначе чистый TF-IDF по всем чанкам.

        Имя метода сохранено намеренно: это шов лексического поиска,
        который патчат тесты фаз 3–5 (mock _tfidf_ranked). Возвращает
        список (скор, индекс) по убыванию скора. Когда FTS5 доступен,
        TF-IDF считается только по кандидатам из _fts5_candidates
        (все совпадения FTS5): это ровно чанки с ненулевым TF-IDF-скором,
        поэтому топ-20 равен чистому TF-IDF. Когда FTS5 недоступен —
        _tfidf_ranked_pure по всем чанкам, включая нулевые скоры (их
        может поднять буст за номер статьи — см. search).
        Нулевые скоры в FTS5-ветке не возвращаются: чанк с нулевым
        TF-IDF-скором не попадает в кандидаты, а буст за номер
        статьи / кодекс применим только к чанкам, содержащим номер
        статьи / название акта, — а они в кандидатах есть всегда
        (номер статьи и акт индексируются в FTS5)."""
        candidates = self._fts5_candidates(q)
        if candidates is None:
            return self._tfidf_ranked_pure(q)
        ranked = [(self._tfidf_score(idx, q), idx) for idx in candidates]
        ranked.sort(key=lambda x: -x[0])
        return ranked

    def _tfidf_score(self, idx: int, q: Counter) -> float:
        """TF-IDF-скор одного чанка (с косинусной нормализацией)."""
        doc = self.doc_tokens[idx]
        score = 0.0
        for term, qtf in q.items():
            if term in doc:
                score += qtf * doc[term] * self.idf.get(term, 1.0)
        return score / self.doc_norms[idx]

    def _tfidf_ranked_pure(self, q: Counter) -> list:
        """Все чанки по убыванию сырого TF-IDF-скора (с косинусной
        нормализацией, БЕЗ бустов): список (скор, индекс). Включает
        нулевые скоры — буст за номер статьи может поднять и их
        (старое поведение search)."""
        ranked = [(self._tfidf_score(idx, q), idx)
                  for idx in range(len(self.doc_tokens))]
        ranked.sort(key=lambda x: -x[0])
        return ranked

    def _apply_boosts(self, query, scored, scale=1.0):
        """Бусты к списку (скор, индекс): +10 за точный номер статьи
        из запроса («ст 81» / «статья 81»), +2 за слово-название
        кодекса. Делятся на норму документа, как и TF-IDF-скор.
        scale=1.0 — старое поведение; в гибриде scale=BOOST_SCALE,
        потому что RRF-скор на порядки меньше TF-IDF-скора."""
        qlower = query.lower()
        m = re.search(r"(?:ст\.?|статья)\s*(\d+)", qlower)
        act_words = ("трудов", "гражданск", "защит", "потребител",
                     "жилищн", "семейн", "налогов", "процессуальн")
        out = []
        for score, idx in scored:
            norm = self.doc_norms[idx]
            if m and str(self.chunks[idx].get("article", "")) == m.group(1):
                score += 10.0 / norm * scale
            for act_word in act_words:
                if act_word in qlower and act_word in \
                        self.chunks[idx].get("act", "").lower():
                    score += 2.0 / norm * scale
            out.append((score, idx))
        return out

    def search(self, query: str, top_k: int = 5) -> list:
        """Return top_k chunks as dicts with a 'score' key.

        Фаза 3 (гибрид): TF-IDF top-20 + эмбеддинги top-20 -> RRF
        (k=60) -> бусты после слияния -> top_k. Фаза 4 добавляет
        переранжирование top-20 слияния cross-encoder'ом перед
        бустами (бусты — после реранкера, масштаб RERANK_BOOST_SCALE).
        Фаза 5 (HyDE): когда LLM доступен, к слиянию добавляется
        третий список — top-20 по эмбеддингу гипотетического ответа;
        дедупликация — в самом RRF (скор индекса суммируется по всем
        спискам, где он встретился, дублей нет), дальше пайплайн
        как раньше. В mock-режиме HyDE молча отключён.
        Фаза 6 (FTS5): лексическая нога слияния и чистый поиск без
        модели — двухступенчато: SQLite FTS5 отбирает кандидатов
        (in-memory индекс по леммам), TF-IDF их ранжирует; чистый
        bm25 замеренно хуже (см. комментарий к Фазе 6 вверху файла).
        При недоступности FTS5 — чистый TF-IDF (_tfidf_ranked_pure),
        без падения и без смены API.
        Если эмбеддинги недоступны — ровно старое поведение:
        лексический поиск + бусты.
        """
        q = Counter(tokenize(query))
        if not q or not self.chunks:
            self.last_hyde_usage = None
            self.last_retrieval = {
                "mode": "unavailable" if not self.chunks else "tfidf",
                "degraded": not self.chunks,
                "embeddings": False, "reranker": False, "hyde": False}
            return []
        self.last_hyde_usage = None
        # Фаза 2b: префикс-4 применяется ВСЕГДА (и с лемматизацией,
        # и без неё — fallback при недоступном pymorphy3). Без префикса
        # замер хуже: леммы не сводят «увольнение»/«уволить» и т.п.
        # (см. комментарий к prefix_index и отчёт Фазы 2b).
        q = self._expand_query(q)
        tfidf_ranked = self._tfidf_ranked(q)
        emb_ranked = self._embedding_ranked(query, EMBEDDING_FUSE_TOP)
        hyde_ranked = []
        if not emb_ranked:
            # Fallback без модели: старое поведение, без изменений.
            # M-C4: это деградация — поиск шёл только по TF-IDF.
            self.last_retrieval = {"mode": "tfidf", "degraded": True,
                                   "embeddings": False, "reranker": False,
                                   "hyde": False}
            results = [(s, i) for s, i in
                       self._apply_boosts(query, tfidf_ranked) if s > 0]
            results.sort(key=lambda x: -x[0])
        else:
            tfidf_top = [idx for score, idx in tfidf_ranked[:TFIDF_FUSE_TOP]
                         if score > 0]
            # Фаза 5: HyDE — третий список в RRF. Пустой, когда HyDE
            # выключен или черновик не сгенерировался: тогда слияние
            # ровно как в Фазе 3/4. Дедупликация — в rrf_fuse: каждый
            # индекс встречается в слиянии один раз, его скор —
            # сумма 1/(k+ранг) по спискам, где он есть.
            ranked_lists = [tfidf_top, emb_ranked]
            hyde_ranked = self._hyde_ranked(query)
            if hyde_ranked:
                ranked_lists.append(hyde_ranked)
            fused = rrf_fuse(ranked_lists)
            # Фаза 4: переранжирование top-20 слияния cross-encoder'ом.
            # Без реранкера (нет модели, kill-switch, use_reranker=False)
            # — ровно поведение Фазы 3: RRF + бусты масштаба BOOST_SCALE.
            reranker = _get_reranker() if self.use_reranker else None
            cand = fused[:RERANK_TOP_N]
            if reranker is not None and len(cand) > 1:
                texts = [_chunk_embedding_text(self.chunks[i])
                         for i, _ in cand]
                rscores = reranker.score(query, texts)
                reranked = sorted(
                    ((float(s), i) for s, (i, _) in zip(rscores, cand)),
                    key=lambda x: -x[0])
                results = self._apply_boosts(
                    query, reranked, scale=RERANK_BOOST_SCALE)
                self.last_retrieval = {
                    "mode": "hybrid", "degraded": False,
                    "embeddings": True, "reranker": True,
                    "hyde": bool(hyde_ranked)}
            else:
                # rrf_fuse возвращает (индекс, скор) — бустам нужен (скор, индекс)
                results = self._apply_boosts(
                    query, [(s, i) for i, s in fused], scale=BOOST_SCALE)
                self.last_retrieval = {
                    "mode": "hybrid_no_rerank", "degraded": False,
                    "embeddings": True, "reranker": False,
                    "hyde": bool(hyde_ranked)}
            results.sort(key=lambda x: -x[0])
        out = []
        for score, idx in results[:top_k]:
            ch = dict(self.chunks[idx])
            ch["score"] = round(score, 3)
            # P0: chunks are capped at 1200 chars to bound LLM input cost
            if len(ch.get("text", "")) > 1200:
                ch["text"] = ch["text"][:1200]
            out.append(ch)
        return out

    def find_article(self, act: str, article: str, part=None):
        """Exact lookup: does this act+article (+part) exist in the KB?

        Act matching is EXACT, not substring (V-01–V-04): when the cited act
        names a part of a code — e.g. "Гражданский кодекс РФ (часть первая)" —
        only a chunk of exactly that act matches, so "ГК ч.1, ст. 1235" is
        correctly NOT found (1235 is part 4). A citation that names only the
        code ("Гражданский кодекс", "ГК РФ") matches any part of that code.
        When ``part`` is given, only a chunk with that exact part matches; a
        whole-article chunk (part == "") does NOT satisfy a specific part
        citation (V-09: "ТК ст. 81 ч. 6" must not pass on a part-less tk-81).
        """
        art = str(article).strip()
        q = _norm_act(act)
        for ch in self.chunks:
            if str(ch.get("article", "")).strip() != art:
                continue
            if not _act_matches(q, _norm_act(ch.get("act", ""))):
                continue
            if part is not None and str(ch.get("part", "")) != str(part):
                continue
            return ch
        return None

    def article_exists(self, act: str, article: str, part=None) -> bool:
        return self.find_article(act, article, part) is not None


def _norm_act(act: str) -> str:
    s = " ".join((act or "").strip().lower().split())
    # V-41: косвенные падежи названий актов -> именительный падеж, чтобы
    # «По Гражданскому кодексу РФ (часть первая) ст. 1235» проверялась как
    # «Гражданский кодекс РФ (часть первая)», а не как голая цитата.
    # Порядок важен: «гражданский процессуальный» — раньше «гражданский».
    for pat, repl in _OBLIQUE_ACTS:
        s = re.sub(pat, repl, s)
    return s


# (stem, nominative) — см. _norm_act (V-41).
_OBLIQUE_ACTS = [
    (r"гражданск\w+ процессуальн\w+ кодекс\w*",
     "гражданский процессуальный кодекс"),
    (r"гражданск\w+ кодекс\w*", "гражданский кодекс"),
    (r"трудов\w+ кодекс\w*", "трудовой кодекс"),
    (r"жилищн\w+ кодекс\w*", "жилищный кодекс"),
    (r"семейн\w+ кодекс\w*", "семейный кодекс"),
    (r"налогов\w+ кодекс\w*", "налоговый кодекс"),
    (r"уголовно-процессуальн\w+ кодекс\w*",
     "уголовно-процессуальный кодекс"),
    (r"арбитражн\w+ процессуальн\w+ кодекс\w*",
     "арбитражный процессуальный кодекс"),
    (r"кодекс\w* (?:рф|российской федерации) об административных "
     r"правонарушениях", "кодекс рф об административных правонарушениях"),
    (r"закон\w* (?:рф|российской федерации) «о защите прав потребителей»",
     "о защите прав потребителей"),
    (r"закон\w* (?:рф|российской федерации) о защите прав потребителей",
     "о защите прав потребителей"),
]


def _canon_act_display(act: str) -> str:
    """Нормализованное имя акта в именительном падеже для вывода
    (V-41): «Гражданскому кодексу РФ (часть первая)» ->
    «Гражданский кодекс РФ (часть первая)»."""
    s = _norm_act(act)
    if not s:
        return s
    s = s[0].upper() + s[1:]
    return re.sub(r"\bрф\b", "РФ", s)


def _act_matches(query_act: str, chunk_act: str) -> bool:
    """Does a cited act name match a KB chunk's act?

    - Citation names a code part ("... (часть первая)") -> exact equality
      (ignoring a missing "РФ": "Гражданский кодекс (часть первая)" is the
      same act as "Гражданский кодекс РФ (часть первая)").
    - Otherwise the citation names a code/law as a whole -> the chunk act
      must equal it or contain it as its head ("Гражданский кодекс" matches
      "Гражданский кодекс РФ (часть первая)"; "Гражданский кодекс" does NOT
      match "Гражданский процессуальный кодекс РФ").
    """
    if not query_act or not chunk_act:
        return False
    if "(часть" in query_act:
        strip = lambda s: s.replace(" рф", "")
        return strip(query_act) == strip(chunk_act)
    if query_act == chunk_act:
        return True
    return chunk_act.startswith(query_act + " ") or query_act in chunk_act


# module-level singleton, lazily loaded
_kb = None


def get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


def check_citations(text: str, kb: KnowledgeBase = None):
    """Post-check (plan 12): find cited (act, article, part) triples in text
    and report which ones do NOT exist in the KB. Returns list of invented
    citations as dicts {'act':..., 'article':..., 'part':..., 'code':...,
    'bare': bool}.

    A bare "ст. N" with no act at all is UNVERIFIED and reported as invented
    (V-01/P1-4): it is stripped by strip_invented_citations. The part/point
    (часть/пункт) is checked against the KB, not just the article number, and
    the act must match exactly (see KnowledgeBase.find_article).
    """
    kb = kb or get_kb()
    act_aliases = {
        "гк": "Гражданский кодекс", "тк": "Трудовой кодекс",
        "зозпп": "О защите прав потребителей", "гпк": "Гражданский процессуальный",
        "коап": "об административных правонарушениях",
        "жк": "Жилищный кодекс", "ск": "Семейный кодекс",
        "нк": "Налоговый кодекс", "упк": "Уголовно-процессуальный",
        "апк": "Арбитражный процессуальный",
    }
    _code = r"(ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК)"
    # V-41: полные названия актов — и в именительном, и в косвенных
    # падежах («Гражданскому кодексу», «Трудовым кодексом», ...), иначе
    # неверная часть кодекса в косвенном падеже неотличима от голой цитаты.
    _full = (r"(Трудов\w+\s+кодекс\w*|Гражданск\w+\s+процессуальн\w+\s+кодекс\w*|"
             r"Гражданск\w+\s+кодекс\w*|Жилищн\w+\s+кодекс\w*|Семейн\w+\s+кодекс\w*|"
             r"Налогов\w+\s+кодекс\w*|Кодекс\w*\s+РФ\s+об\s+административных\s+правонарушениях|"
             r"Кодекс\w*\s+Российской\s+Федерации\s+об\s+административных\s+правонарушениях|"
             r"Закон\w*\s+РФ\s+«О защите прав потребителей»|"
             r"О защите прав потребителей)"
             r"(?:\s+РФ)?(?:\s*\(часть\s+(?P<partword>первая|вторая|третья|четвёртая)\))?")
    _art = r"(?:ст\.?|статья)\s*(?P<article>\d+(?:\.\d+)?)"
    _part = r"(?:[,\s]*(?:ч\.|п\.)\s*(?P<part>\d+))?"

    def _act_from(m, code_group, full_group):
        code = m.group(code_group)
        if code:
            return act_aliases.get(code.lower(), ""), code
        full = m.group(full_group)
        if full:
            # the `full` group already contains an optional " РФ" and
            # "(часть ...)" suffix when present in the text; V-41: привести
            # косвенный падеж к именительному для проверки и вывода
            act = _canon_act_display(full)
            if "РФ" not in act and "РФ" in m.group(0):
                act = act + " РФ"
            return act, full
        return "", None

    occurrences = []  # (start, end, act_query, article, part, bare, code)

    def _collect(pattern, code_g, full_g, art_g="article",
                 part_key="part", order="code_first"):
        for m in re.finditer(pattern, text, re.IGNORECASE):
            if order == "point_first":
                article = m.group(art_g)
                part = m.group(part_key)
            else:
                article = m.group(art_g)
                part = m.group(part_key) if part_key in m.groupdict() else None
            act, code = _act_from(m, code_g, full_g)
            occurrences.append((m.start(), m.end(), act, article, part,
                                not act, code))

    # code/full act BEFORE the article: "ЗоЗПП ст. 999", "ТК РФ, ст. 81, ч. 6",
    # "Гражданский кодекс РФ (часть первая) ст. 1235"
    _collect(rf"(?:(?P<code>{_code})|(?P<full>{_full}))\s*(?:РФ)?[,\s]+{_art}{_part}",
             "code", "full")
    # article first: "ст. 999 ТК РФ", "ст. 81 ч. 6 ТК РФ",
    # "Трудовой кодекс РФ ст. 81, ч. 6", bare "ст. 999"
    _collect(rf"{_art}{_part}\s*(?:(?P<code2>{_code})|(?P<full2>{_full}))?",
             "code2", "full2")
    # point first: "п. 5 ст. 28 ЗоЗПП"
    _collect(rf"(?:п\.|ч\.)\s*(?P<ppart>\d+)\s+{_art}"
             rf"\s*(?:(?P<code3>{_code})|(?P<full3>{_full}))?",
             "code3", "full3", art_g="article", part_key="ppart",
             order="point_first")

    # merge overlapping occurrences: prefer the act-bearing one
    occurrences.sort(key=lambda o: (o[0], o[1]))
    merged = []
    for occ in occurrences:
        if merged and occ[0] < merged[-1][1]:
            prev = merged[-1]
            if not prev[5] and occ[5]:
                continue  # keep act-bearing, drop overlapping bare one
            if prev[5] and not occ[5]:
                merged[-1] = occ
            continue
        merged.append(occ)

    invented = []
    seen = set()
    for _s, _e, act, article, part, bare, code in merged:
        key = (article, part, act)
        if key in seen:
            continue
        seen.add(key)
        # a bare citation is dropped if the same article+part is cited with
        # an act elsewhere in the text (same article, established context)
        if bare and any(a == article and p == part and not b
                        for _s2, _e2, _a2, a, p, b, _c in merged):
            continue
        if bare or not kb.article_exists(act, article, part):
            invented.append({"act": act, "article": article,
                             "part": part, "code": code, "bare": bare})
    return invented


def strip_invented_citations(text: str, kb: KnowledgeBase = None) -> str:
    """Remove sentences that contain invented citations (incl. bare ones)."""
    invented = check_citations(text, kb)
    if not invented:
        return text
    # Split into sentences, but not after abbreviations ("ст. 999",
    # "ч. 2", "п. 5"): a real sentence starts with a capital letter
    # (or quote) after the period — never with a digit.
    # Numbered items ("7. Следующий шаг") are sentences of their own:
    # otherwise a bad sentence swallows the following numbered heading
    # (and the "7." itself is eaten by the split after it), and a good
    # sentence glued to a bad numbered item is dropped with it.
    # Two guards keep the splitter from cutting inside a reference:
    #  - the period of "ст."/"п."/"ч." (etc.) must not split: "ст. 999.
    #    Далее" splits after "999.", not after "ст.", or the invented
    #    citation would escape detection;
    #  - the period of a numbered item ("7.") must not split either,
    #    or a dangling "7." survives when its item is dropped. But a
    #    sentence genuinely ending with an article reference ("ст. 25.")
    #    still splits — the digits there belong to the reference.
    abbrev = r"(?:ст|статья|п|ч|гл|разд|раздел|пункт)"
    boundary = re.compile(
        r"(?<=[.!?])\s+(?=[А-ЯA-Z«\"']|\d+\.\s+[А-ЯA-Z])")
    sentences = []
    last = 0
    for m in boundary.finditer(text):
        before = text[:m.start()]
        if text[m.end()].isdigit():
            # numbered-item boundary: skip if the period belongs to
            # a legal abbreviation ("ст."/"п."/"ч."/...)
            if re.search(r"(?:^|\s)" + abbrev + r"\.$",
                         before, re.IGNORECASE):
                continue
        elif re.search(r"(?:^|\s)\d{1,2}\.$", before) and not \
                re.search(r"(?:^|\s)" + abbrev + r"\.?\s*\d{1,2}\.$",
                          before, re.IGNORECASE):
            # capital-letter boundary, but the period belongs to a
            # numbered item ("7. По..."): keep "7." with its item
            continue
        sentences.append(text[last:m.start()])
        last = m.end()
    sentences.append(text[last:])
    kept = []
    kb = kb or get_kb()
    known_articles = {str(ch.get("article", "")).strip() for ch in kb.chunks}
    for s in sentences:
        mentions = list(_MENTION_RE.finditer(s))
        bad_spans = []
        has_good = False
        for m in mentions:
            if _mention_is_bad(m, invented, known_articles):
                bad_spans.append((m.start(), m.end()))
            else:
                has_good = True
        if not bad_spans:
            kept.append(s)
            continue
        if not has_good:
            # Все упоминания в предложении выдуманные — удалить целиком.
            continue
        # V-31: есть и верное, и выдуманное — удалить только фрагменты
        # с выдуманными цитатами, а не всё предложение.
        cleaned = _remove_mention_spans(s, bad_spans)
        if cleaned.strip():
            kept.append(cleaned)
    return " ".join(kept)


# Lawyer-answer structure (idea #26): the 7 sections the system prompt
# requires. The post-check verifies each section opens a line with its
# number and title; tolerant to markdown ("##", "**...**", "1)").
LAWYER_SECTIONS = (
    "Короткий вывод",
    "Что говорит закон",
    "Что говорят суды",
    "Что делать",
    "Риски и нюансы",
    "Источники",
    "Следующий шаг",
)


def _section_header(line: str):
    """Return the section title if the line is a lawyer-answer header.

    Accepts "1. Короткий вывод", "**Короткий вывод**", "## 2. Что говорит
    закон", "4) Что делать (шаги)", "6. Источники (дата обращения ...)".
    A mere mention inside body text ("что делать дальше: ...") is not
    a header: after the title only a parenthetical suffix is allowed.
    """
    s = line.strip().strip("*").strip()
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^\d+[.)]\s*", "", s)
    s = s.strip("*").strip().rstrip(":.").strip()
    low = s.lower()
    for title in LAWYER_SECTIONS:
        t = title.lower()
        if low == t or low.startswith(t + " ("):
            return title
    return None


def check_answer_structure(text: str) -> list:
    """Post-check (idea #26): which of the 7 lawyer-answer sections are
    missing as headers. Returns the missing titles, in order; [] means
    the answer has the full structure."""
    if not isinstance(text, str) or not text.strip():
        return list(LAWYER_SECTIONS)
    found = set()
    for line in text.splitlines():
        title = _section_header(line)
        if title:
            found.add(title)
    return [t for t in LAWYER_SECTIONS if t not in found]


# Код -> полное имя акта (для сопоставления упоминаний в strip, V-31).
_CODE_TO_ACT = {
    "гк": "Гражданский кодекс", "тк": "Трудовой кодекс",
    "зозпп": "О защите прав потребителей",
    "гпк": "Гражданский процессуальный кодекс",
    "коап": "Кодекс РФ об административных правонарушениях",
    "жк": "Жилищный кодекс", "ск": "Семейный кодекс",
    "нк": "Налоговый кодекс", "упк": "Уголовно-процессуальный кодекс",
    "апк": "Арбитражный процессуальный кодекс",
}

# Одно упоминание статьи в предложении: необязательный акт до/после,
# необязательный «п. N» до, «ст. N» (полный номер, V-30: N.N) и
# необязательные «ч./п. N» после.
_MENTION_RE = re.compile(
    r"(?:(?P<act_before>ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК)\s*(?:РФ)?[,\s]*"
    r"|(?P<full_before>Трудов\w+\s+кодекс\w*|Гражданск\w+\s+процессуальн\w+\s+кодекс\w*|"
    r"Гражданск\w+\s+кодекс\w*|Жилищн\w+\s+кодекс\w*|Семейн\w+\s+кодекс\w*|"
    r"Налогов\w+\s+кодекс\w*|Кодекс\w*\s+(?:РФ|Российской Федерации)\s+об\s+административных\s+правонарушениях)"
    r"(?:\s+РФ)?(?:\s*\(часть\s+(?P<partword>первая|вторая|третья|четвёртая)\))?[,\s]*)?"
    r"(?:п\.\s*(?P<prepart>\d+)\s+)?"
    r"(?:ст\.?|статья)\s*(?P<article>\d+(?:\.\d+)?)"
    r"(?:\s*[, ]*(?:ч\.|п\.)\s*(?P<part>\d+))?"
    r"(?:\s*(?P<act_after>ГК|ТК|ЗоЗПП|ГПК|КоАП|ЖК|СК|НК|УПК|АПК))?",
    re.IGNORECASE)


def _mention_act(m) -> str:
    """Нормализованное имя акта упоминания ('' — голое «ст. N»)."""
    code = m.group("act_before") or m.group("act_after")
    if code:
        return _norm_act(_CODE_TO_ACT.get(code.lower(), ""))
    full = m.group("full_before")
    if full:
        act = full
        if m.group("partword"):
            act = f"{act} (часть {m.group('partword')})"
        return _norm_act(act)
    return ""


def _mention_is_bad(m, invented, known_articles) -> bool:
    """Выдуманное ли это конкретное упоминание (V-30/V-31).

    Сравнивается полный номер статьи (``333.99`` != ``333``), часть/пункт
    и акт: упоминание «ТК ст. 81 ч. 6» не считается выдуманным из-за
    выдуманного «ТК ст. 81 ч. 9», а голое «ст. 25» — из-за выдуманного
    «ст. 25» с другим актом. Голые цитаты реальных статей сохраняются
    (bare-guard), как раньше.
    """
    article = m.group("article")
    part = m.group("prepart") or m.group("part")
    act = _mention_act(m)
    matching = []
    for c in invented:
        if c["article"] != article:
            continue
        cpart = c.get("part")
        if cpart is not None and part is None:
            continue  # ссылка без части — не та, что с неверной частью
        if cpart is not None and part is not None and str(cpart) != str(part):
            continue
        cact = _norm_act(c.get("act") or "")
        if act and cact and act != cact and not (
                _act_matches(act, cact) or _act_matches(cact, act)):
            continue
        matching.append(c)
    if not matching:
        return False
    if all(c.get("bare") for c in matching) and article in known_articles:
        return False
    return True


def _remove_mention_spans(s: str, spans) -> str:
    """Удалить фрагменты с выдуманными цитатами и подчистить связки
    («…, а также ст. 888.» -> «… .», «ст. 999 и ГК…» -> «ГК…»)."""
    out = s
    for start, end in sorted(spans, reverse=True):
        before, after = out[:start], out[end:]
        m_before = re.search(r",?\s*(?:а также|а|и)\s*$", before)
        m_after = re.match(r"\s*,?\s*(?:а также|и)\b", after)
        if m_before:
            start = m_before.start()
            # «…, а также X» в конце: запятая перед связкой не нужна
            before = out[:start]
            if before.endswith(","):
                before = before[:-1]
            out = before + after
        elif m_after:
            out = before + after[m_after.end():]
        else:
            out = before + after
    out = re.sub(r"\s+,", ",", out)
    out = re.sub(r",\s*([.!?])", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([.!?])", r"\1", out)
    return out.strip()
