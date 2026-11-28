"""Индексация базы знаний и шаблонов LawyerAI в Elasticsearch.

Usage (из каталога backend/):
    python scripts/index_to_elasticsearch.py --full
    python scripts/index_to_elasticsearch.py --incremental
    python scripts/index_to_elasticsearch.py --check-only
    python scripts/index_to_elasticsearch.py --dry-run

Режимы:
    --full         удалить индексы (если есть), создать с маппингами
                   из backend/app/es_mappings.py и загрузить всё bulk.
    --incremental  обновить только документы из файлов, чей хеш
                   изменился с прошлого запуска (по умолчанию, если
                   не указан ни один режим). Хеши хранятся в
                   backend/data/es_index_state.json.
    --check-only   только сверить количество документов в индексах
                   с файлами на диске, ничего не записывать.
    --dry-run      показать, что было бы сделано, без подключения
                   к ноде и без записи.

В конце --full/--incremental выполняется сверка: документов в индексе
должно быть столько же, сколько чанков (512) и шаблонов (203) на диске.
Несовпадение — exit code 1. Недоступная нода — понятная ошибка
и exit code 2, без трейсбека.

Требует ELASTICSEARCH_URL (см. backend/.env.example). Аутентификация:
ELASTICSEARCH_API_KEY либо ELASTICSEARCH_USERNAME/ELASTICSEARCH_PASSWORD.
"""

import argparse
import hashlib
import json
import os
import ssl
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config as app_config  # noqa: E402
from app.es_mappings import (  # noqa: E402
    KB_MAPPING,
    TEMPLATES_MAPPING,
    kb_index,
    templates_index,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
KB_DIR = BACKEND_DIR / "data" / "knowledge"
TEMPLATES_DIR = BACKEND_DIR / "templates"
STATE_FILE = BACKEND_DIR / "data" / "es_index_state.json"

EXIT_MISMATCH = 1
EXIT_NODE_UNAVAILABLE = 2


class NodeUnavailableError(Exception):
    """Нода Elasticsearch недоступна или не отвечает."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_kb_docs() -> tuple[list[dict], dict[str, list[str]]]:
    """Все чанки базы знаний.

    Возвращает (документы, {файл: [id чанков из него]}).
    """
    docs: list[dict] = []
    per_file: dict[str, list[str]] = {}
    for path in sorted(KB_DIR.glob("*.json")):
        chunks = json.loads(path.read_text(encoding="utf-8"))
        ids: list[str] = []
        for chunk in chunks:
            # Пустые даты не отправляем вовсе: ES-поле date reject'ит
            # пустые строки (347 чанков без verified_at), а отсутствие
            # поля — валидно.
            doc = {
                "id": chunk["id"],
                "act": chunk.get("act", ""),
                "article": str(chunk.get("article", "")),
                "part": str(chunk.get("part", "") or ""),
                "text": chunk.get("text", ""),
                "tags": chunk.get("tags", []),
                "edition_date": chunk.get("edition_date", ""),
                "source_url": chunk.get("source_url", ""),
                "verified_at": chunk.get("verified_at", ""),
            }
            for date_field in ("edition_date", "verified_at"):
                if not doc[date_field]:
                    del doc[date_field]
            docs.append(doc)
            ids.append(chunk["id"])
        per_file[path.name] = ids
    return docs, per_file


def load_template_docs() -> tuple[list[dict], dict[str, list[str]]]:
    """Все шаблоны документов.

    Возвращает (документы, {файл: [slug из него]}). Поле ``text`` —
    сводный текст для полнотекстового поиска: заголовок + описание +
    тексты всех clauses.
    """
    docs: list[dict] = []
    per_file: dict[str, list[str]] = {}
    for path in sorted(TEMPLATES_DIR.glob("*.json")):
        tpl = json.loads(path.read_text(encoding="utf-8"))
        clauses = tpl.get("clauses", []) or []
        text_parts = [tpl.get("title", ""), tpl.get("description", "")]
        text_parts += [
            f"{c.get('title', '')} {c.get('text', '')}" for c in clauses
        ]
        docs.append({
            "slug": tpl["slug"],
            "title": tpl.get("title", ""),
            "category": tpl.get("category", ""),
            "subcategory": tpl.get("subcategory", "") or "",
            "description": tpl.get("description", ""),
            "legal_basis": [
                {"act": b.get("act", ""), "article": str(b.get("article", ""))}
                for b in tpl.get("legal_basis", []) or []
            ],
            "sources": [
                {
                    "act": s.get("act", ""),
                    "article": str(s.get("article", "")),
                    "url": s.get("url", ""),
                }
                for s in tpl.get("sources", []) or []
            ],
            "text": " ".join(p for p in text_parts if p),
            "popularity": int(tpl.get("popularity", 0) or 0),
        })
        per_file[path.name] = [tpl["slug"]]
    return docs, per_file


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_state(kb_hashes: dict[str, str], tpl_hashes: dict[str, str],
               kb_ids: dict[str, list[str]],
               tpl_ids: dict[str, list[str]]) -> None:
    STATE_FILE.write_text(json.dumps({
        "kb": {
            name: {"sha256": kb_hashes[name], "ids": kb_ids[name]}
            for name in kb_hashes
        },
        "templates": {
            name: {"sha256": tpl_hashes[name], "ids": tpl_ids[name]}
            for name in tpl_hashes
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def file_hashes(directory: Path) -> dict[str, str]:
    return {
        path.name: _sha256(path)
        for path in sorted(directory.glob("*.json"))
    }


def build_client():
    """Ленивое создание клиента; при недоступной ноде — NodeUnavailableError."""
    from elasticsearch import Elasticsearch

    url = app_config.elasticsearch_url()
    if not url:
        raise NodeUnavailableError(
            "ELASTICSEARCH_URL не задан. Укажите URL ноды в backend/.env "
            "(например ELASTICSEARCH_URL=http://localhost:9200) или "
            "переменной окружения."
        )
    kwargs: dict = {"hosts": [url], "request_timeout": 30}
    api_key = app_config.elasticsearch_api_key()
    username = app_config.elasticsearch_username()
    password = app_config.elasticsearch_password()
    if api_key:
        kwargs["api_key"] = api_key
    elif username:
        kwargs["basic_auth"] = (username, password)
    # Локальная нода из docker-compose работает по http; если задан
    # https на localhost — это, как правило, самоподписанный сертификат
    # авто-конфигурации ES, проверку которого отключаем только для
    # локального адреса (в проде — https + валидный CA).
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname in (
            "localhost", "127.0.0.1", "::1"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl_context"] = ctx
        print("Предупреждение: https на localhost — проверка TLS-сертификата "
              "отключена (самоподписанный сертификат локальной ноды).")
    client = Elasticsearch(**kwargs)
    try:
        if not client.ping():
            raise NodeUnavailableError(
                f"Нода Elasticsearch недоступна: {url} не отвечает на ping. "
                "Поднимите её (docker compose --profile search up -d) "
                "и проверьте ELASTICSEARCH_URL."
            )
    except NodeUnavailableError:
        raise
    except Exception as exc:  # noqa: BLE001 — любой сбой сети = exit 2
        raise NodeUnavailableError(
            f"Не удалось подключиться к Elasticsearch ({url}): {exc}. "
            "Проверьте, что нода запущена и ELASTICSEARCH_URL верный."
        ) from None
    return client


def bulk_index(client, index: str, docs: list[dict], id_field: str,
               label: str) -> int:
    """Bulk-загрузка с прогрессом каждые 50 документов."""
    from elasticsearch import helpers

    total = len(docs)
    done = 0

    def actions():
        nonlocal done
        for doc in docs:
            yield {
                "_index": index,
                "_id": doc[id_field],
                "_source": doc,
            }
            done += 1
            if done % 50 == 0 or done == total:
                print(f"  {label}: {done}/{total}")

    success, errors = helpers.bulk(client, actions(), chunk_size=100,
                                   raise_on_error=False)
    if errors:
        print(f"  {label}: ошибок при загрузке: {len(errors)}")
        for err in errors[:5]:
            print(f"    {err}")
    return success


def ensure_index(client, index: str, mapping: dict, recreate: bool) -> None:
    """Создать индекс, если его нет (или пересоздать при --full).

    Ошибка создания (например, невалидный маппинг) — это ошибка ноды,
    а не падение с трейсбеком: пробрасываем NodeUnavailableError,
    которую main() печатает чисто с exit code 2.
    """
    try:
        if recreate and client.indices.exists(index=index):
            client.indices.delete(index=index)
            print(f"  Индекс {index} удалён.")
        if not client.indices.exists(index=index):
            client.indices.create(index=index, body=mapping)
            print(f"  Индекс {index} создан.")
        else:
            print(f"  Индекс {index} уже существует.")
    except Exception as exc:  # noqa: BLE001 — любая ошибка ES = exit 2
        raise NodeUnavailableError(
            f"Не удалось создать индекс {index}: {exc}. "
            "Проверьте маппинг и права пользователя Elasticsearch."
        ) from None


def verify_counts(client, kb_idx: str, tpl_idx: str,
                  expected_kb: int, expected_tpl: int) -> bool:
    """Сверка количества документов в индексах с файлами на диске."""
    ok = True
    for index, expected, label in (
            (kb_idx, expected_kb, "чанков БЗ"),
            (tpl_idx, expected_tpl, "шаблонов")):
        try:
            actual = client.count(index=index)["count"]
        except Exception as exc:  # noqa: BLE001
            print(f"Сверка {index}: не удалось посчитать документы: {exc}")
            return False
        status = "OK" if actual == expected else "НЕ СОВПАДАЕТ"
        print(f"Сверка {index}: в индексе {actual}, на диске {expected} "
              f"({label}) — {status}")
        if actual != expected:
            ok = False
    return ok


def cmd_full(client, prefix: str) -> int:
    kb_docs, kb_per_file = load_kb_docs()
    tpl_docs, tpl_per_file = load_template_docs()
    kb_idx, tpl_idx = kb_index(prefix), templates_index(prefix)
    print(f"Полная индексация: {len(kb_docs)} чанков, "
          f"{len(tpl_docs)} шаблонов.")
    ensure_index(client, kb_idx, KB_MAPPING, recreate=True)
    ensure_index(client, tpl_idx, TEMPLATES_MAPPING, recreate=True)
    bulk_index(client, kb_idx, kb_docs, "id", "БЗ")
    bulk_index(client, tpl_idx, tpl_docs, "slug", "Шаблоны")
    client.indices.refresh(index=[kb_idx, tpl_idx])
    save_state(file_hashes(KB_DIR), file_hashes(TEMPLATES_DIR),
               kb_per_file, tpl_per_file)
    print(f"Состояние сохранено в {STATE_FILE}.")
    if not verify_counts(client, kb_idx, tpl_idx,
                         len(kb_docs), len(tpl_docs)):
        print("ОШИБКА: количество документов в индексах не совпадает "
              "с файлами на диске.")
        return EXIT_MISMATCH
    print("Готово: полная индексация завершена, сверка пройдена.")
    return 0


def cmd_incremental(client, prefix: str) -> int:
    kb_docs, kb_per_file = load_kb_docs()
    tpl_docs, tpl_per_file = load_template_docs()
    kb_idx, tpl_idx = kb_index(prefix), templates_index(prefix)
    state = load_state()
    kb_hashes = file_hashes(KB_DIR)
    tpl_hashes = file_hashes(TEMPLATES_DIR)

    def changed(hashes: dict[str, str], section: str) -> set[str]:
        prev = state.get(section, {})
        return {
            name for name, h in hashes.items()
            if prev.get(name, {}).get("sha256") != h
        } | {
            # Файлы, удалённые с диска: их документы тоже надо убрать.
            name for name in prev if name not in hashes
        }

    changed_kb = changed(kb_hashes, "kb")
    changed_tpl = changed(tpl_hashes, "templates")
    if not changed_kb and not changed_tpl:
        print("Изменений нет: все файлы совпадают с сохранённым состоянием.")
        if not verify_counts(client, kb_idx, tpl_idx,
                             len(kb_docs), len(tpl_docs)):
            print("ОШИБКА: количество документов в индексах не совпадает "
                  "с файлами на диске.")
            return EXIT_MISMATCH
        print("Готово: сверка пройдена.")
        return 0

    print(f"Инкрементальная индексация: изменено файлов БЗ: "
          f"{len(changed_kb)}, шаблонов: {len(changed_tpl)}.")
    ensure_index(client, kb_idx, KB_MAPPING, recreate=False)
    ensure_index(client, tpl_idx, TEMPLATES_MAPPING, recreate=False)

    # Удаление документов из файлов, исчезнувших с диска.
    for name in sorted(changed_kb):
        if name not in kb_hashes:
            for doc_id in state.get("kb", {}).get(name, {}).get("ids", []):
                client.delete(index=kb_idx, id=doc_id, ignore=[404])
            print(f"  БЗ: удалены документы из исчезнувшего файла {name}.")
    for name in sorted(changed_tpl):
        if name not in tpl_hashes:
            for doc_id in state.get("templates", {}).get(name, {}).get("ids", []):
                client.delete(index=tpl_idx, id=doc_id, ignore=[404])
            print(f"  Шаблоны: удалены документы из исчезнувшего файла {name}.")

    kb_to_index = [d for d in kb_docs
                   if d["id"] in {
                       i for name in changed_kb & set(kb_hashes)
                       for i in kb_per_file[name]
                   }]
    tpl_to_index = [d for d in tpl_docs
                    if d["slug"] in {
                        i for name in changed_tpl & set(tpl_hashes)
                        for i in tpl_per_file[name]
                    }]
    if kb_to_index:
        bulk_index(client, kb_idx, kb_to_index, "id", "БЗ")
    if tpl_to_index:
        bulk_index(client, tpl_idx, tpl_to_index, "slug", "Шаблоны")
    client.indices.refresh(index=[kb_idx, tpl_idx])
    save_state(kb_hashes, tpl_hashes, kb_per_file, tpl_per_file)
    print(f"Состояние сохранено в {STATE_FILE}.")
    if not verify_counts(client, kb_idx, tpl_idx,
                         len(kb_docs), len(tpl_docs)):
        print("ОШИБКА: количество документов в индексах не совпадает "
              "с файлами на диске.")
        return EXIT_MISMATCH
    print("Готово: инкрементальная индексация завершена, сверка пройдена.")
    return 0


def cmd_check_only(client, prefix: str) -> int:
    kb_docs, _ = load_kb_docs()
    tpl_docs, _ = load_template_docs()
    kb_idx, tpl_idx = kb_index(prefix), templates_index(prefix)
    print(f"Сверка без загрузки: на диске {len(kb_docs)} чанков "
          f"и {len(tpl_docs)} шаблонов.")
    if not client.indices.exists(index=kb_idx):
        print(f"ОШИБКА: индекс {kb_idx} не существует — "
              "сначала выполните --full.")
        return EXIT_MISMATCH
    if not client.indices.exists(index=tpl_idx):
        print(f"ОШИБКА: индекс {tpl_idx} не существует — "
              "сначала выполните --full.")
        return EXIT_MISMATCH
    if not verify_counts(client, kb_idx, tpl_idx,
                         len(kb_docs), len(tpl_docs)):
        print("ОШИБКА: количество документов в индексах не совпадает "
              "с файлами на диске — выполните --full или --incremental.")
        return EXIT_MISMATCH
    print("Готово: сверка пройдена, индексы актуальны.")
    return 0


def cmd_dry_run(prefix: str) -> int:
    """План без подключения к ноде и без записи."""
    kb_docs, _ = load_kb_docs()
    tpl_docs, _ = load_template_docs()
    kb_idx, tpl_idx = kb_index(prefix), templates_index(prefix)
    state = load_state()
    kb_hashes = file_hashes(KB_DIR)
    tpl_hashes = file_hashes(TEMPLATES_DIR)
    changed_kb = {
        n for n, h in kb_hashes.items()
        if state.get("kb", {}).get(n, {}).get("sha256") != h
    }
    changed_tpl = {
        n for n, h in tpl_hashes.items()
        if state.get("templates", {}).get(n, {}).get("sha256") != h
    }
    print("DRY-RUN: ничего не записывается, к ноде не подключаемся.")
    print(f"  Индексы: {kb_idx}, {tpl_idx}")
    print(f"  На диске: {len(kb_docs)} чанков БЗ "
          f"({len(list(KB_DIR.glob('*.json')))} файлов), "
          f"{len(tpl_docs)} шаблонов.")
    print(f"  --full: пересоздать оба индекса и загрузить всё "
          f"({len(kb_docs) + len(tpl_docs)} документов).")
    if state:
        print(f"  --incremental: изменилось файлов БЗ: {len(changed_kb)}, "
              f"шаблонов: {len(changed_tpl)}.")
        for name in sorted(changed_kb):
            print(f"    БЗ: {name}")
        for name in sorted(changed_tpl):
            print(f"    Шаблон: {name}")
    else:
        print("  --incremental: сохранённого состояния нет "
              "(backend/data/es_index_state.json отсутствует) — "
              "будет проиндексировано всё, как при --full.")
    print(f"  --check-only: сверить счётчики в {kb_idx} и {tpl_idx} "
          "с файлами на диске.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Индексация базы знаний и шаблонов LawyerAI "
                    "в Elasticsearch.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--full", action="store_true",
                       help="пересоздать индексы и загрузить всё")
    group.add_argument("--incremental", action="store_true",
                       help="обновить только изменённые файлы "
                            "(по умолчанию)")
    group.add_argument("--check-only", action="store_true",
                       help="только сверить счётчики, ничего не загружать")
    group.add_argument("--dry-run", action="store_true",
                       help="показать план без подключения к ноде")
    parser.add_argument("--prefix", default=None,
                        help="префикс индексов (по умолчанию — "
                             "ELASTICSEARCH_INDEX_PREFIX или 'lawyerai')")
    args = parser.parse_args(argv)
    prefix = args.prefix or app_config.elasticsearch_index_prefix()

    try:
        if args.dry_run:
            return cmd_dry_run(prefix)
        client = build_client()
        if args.full:
            return cmd_full(client, prefix)
        if args.check_only:
            return cmd_check_only(client, prefix)
        return cmd_incremental(client, prefix)
    except NodeUnavailableError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return EXIT_NODE_UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main())
