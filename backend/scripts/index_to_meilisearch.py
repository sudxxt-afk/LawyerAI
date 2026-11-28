"""Индексация шаблонов LawyerAI в Meilisearch.

Гибрид (2026-11-28): Meilisearch обслуживает ТОЛЬКО каталог шаблонов
(индекс ``{prefix}_templates``, 500 документов). База знаний в Meili
не индексируется — её ищет только RAG (см. ``backend/app/rag.py``);
чанки БЗ здесь больше не упоминаются.

Usage (из каталога backend/):
    python scripts/index_to_meilisearch.py --full
    python scripts/index_to_meilisearch.py --incremental
    python scripts/index_to_meilisearch.py --check-only
    python scripts/index_to_meilisearch.py --dry-run

Режимы:
    --full         удалить индекс (если есть), создать с настройками
                   из backend/app/meili_settings.py и загрузить всё.
    --incremental  обновить только документы из файлов, чей хеш
                   изменился с прошлого запуска (по умолчанию, если
                   не указан ни один режим). Хеши хранятся в
                   backend/data/meili_index_state.json.
    --check-only   только сверить количество документов в индексе
                   с файлами на диске, ничего не записывать.
    --dry-run      показать, что было бы сделано, без подключения
                   к ноде и без записи.

В конце --full/--incremental выполняется сверка: документов в индексе
должно быть столько же, сколько шаблонов (500) на диске.
Несовпадение — exit code 1. Недоступная нода — понятная ошибка
и exit code 2, без трейсбека.

Все операции в Meilisearch асинхронны: каждый вызов возвращает
задачу, документы появляются в поиске только после
``status: succeeded``. Поэтому после КАЖДОЙ операции делается
``wait_for_task`` — без этого --check-only сразу после --full
показал бы 0 документов (главная ловушка миграции с ES, где
был синхронный ``refresh()``).

Требует MEILISEARCH_URL (см. backend/.env.example). Аутентификация:
MEILISEARCH_API_KEY (ключ с правами search/documents/settings/
stats/tasks/indexes.create+delete; в локальной разработке допустим
master key).
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config as app_config  # noqa: E402
from app.meili_settings import (  # noqa: E402
    templates_index,
    templates_settings,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BACKEND_DIR / "templates"
STATE_FILE = BACKEND_DIR / "data" / "meili_index_state.json"

EXIT_MISMATCH = 1
EXIT_NODE_UNAVAILABLE = 2
_BATCH_SIZE = 100
_TASK_TIMEOUT_MS = 120_000


class NodeUnavailableError(Exception):
    """Нода Meilisearch недоступна или не отвечает."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_template_docs() -> tuple[list[dict], dict[str, list[str]]]:
    """Все шаблоны документов.

    Возвращает (документы, {файл: [slug из него]}). Поле ``text`` —
    сводный текст для полнотекстового поиска: заголовок + описание +
    тексты всех clauses. ``legal_basis`` сплющивается в массив строк
    ``"Акт — ст. N"`` (nested-объектов в Meilisearch нет); ``sources``
    в индекс не кладётся — URL берутся из JSON-файла по slug.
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
        legal_basis = []
        for b in tpl.get("legal_basis", []) or []:
            act = (b.get("act", "") or "").strip()
            article = str(b.get("article", "") or "").strip()
            if act and article:
                legal_basis.append(f"{act} — ст. {article}")
            elif act:
                legal_basis.append(act)
        docs.append({
            "slug": tpl["slug"],
            "title": tpl.get("title", ""),
            "category": tpl.get("category", ""),
            "subcategory": tpl.get("subcategory", "") or "",
            "description": tpl.get("description", ""),
            "legal_basis": legal_basis,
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


def save_state(tpl_hashes: dict[str, str],
               tpl_ids: dict[str, list[str]]) -> None:
    STATE_FILE.write_text(json.dumps({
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


async def _wait(client, task, label: str) -> None:
    """Дождаться задачи; неуспех — ошибка ноды (exit 2)."""
    try:
        result = await client.wait_for_task(
            task.task_uid, timeout_in_ms=_TASK_TIMEOUT_MS,
            raise_for_status=True)
    except Exception as exc:  # noqa: BLE001 — любой сбой задачи = exit 2
        raise NodeUnavailableError(
            f"Задача Meilisearch не завершена ({label}): {exc}.") from None
    if getattr(result, "status", "") != "succeeded":
        raise NodeUnavailableError(
            f"Задача Meilisearch завершилась со статусом "
            f"{getattr(result, 'status', '?')} ({label}).")


async def build_client():
    """Создать AsyncClient; при недоступной ноде — NodeUnavailableError."""
    from meilisearch_python_sdk import AsyncClient

    url = app_config.meilisearch_url()
    if not url:
        raise NodeUnavailableError(
            "MEILISEARCH_URL не задан. Укажите URL ноды в backend/.env "
            "(например MEILISEARCH_URL=http://127.0.0.1:7700) или "
            "переменной окружения."
        )
    api_key = app_config.meilisearch_api_key() or None
    client = AsyncClient(url, api_key=api_key)
    try:
        health = await client.health()
        status = getattr(health, "status", None)
        if status != "available":
            raise NodeUnavailableError(
                f"Нода Meilisearch недоступна: {url} вернула "
                f"health status {status!r}. Поднимите её "
                "(docker compose --profile search up -d) "
                "и проверьте MEILISEARCH_URL."
            )
    except NodeUnavailableError:
        await client.aclose()
        raise
    except Exception as exc:  # noqa: BLE001 — любой сбой сети = exit 2
        await client.aclose()
        raise NodeUnavailableError(
            f"Не удалось подключиться к Meilisearch ({url}): {exc}. "
            "Проверьте, что нода запущена и MEILISEARCH_URL верный."
        ) from None
    return client


async def _index_exists(client, uid: str) -> bool:
    try:
        await client.get_index(uid)
        return True
    except Exception:
        return False


async def ensure_index(client, uid: str, primary_key: str,
                       settings, recreate: bool) -> None:
    """Создать индекс, если его нет (или пересоздать при --full).

    Настройки применяются ДО загрузки документов. Ошибка создания —
    это ошибка ноды, а не падение с трейсбеком.
    """
    try:
        if recreate:
            await client.delete_index_if_exists(uid)
            print(f"  Индекс {uid} удалён (если был).")
            await client.create_index(uid, primary_key,
                                      settings=settings, wait=True)
            print(f"  Индекс {uid} создан с настройками.")
        elif not await _index_exists(client, uid):
            await client.create_index(uid, primary_key,
                                      settings=settings, wait=True)
            print(f"  Индекс {uid} создан с настройками.")
        else:
            task = await client.index(uid).update_settings(settings)
            await _wait(client, task, f"настройки {uid}")
            print(f"  Индекс {uid} уже существует, настройки обновлены.")
    except NodeUnavailableError:
        raise
    except Exception as exc:  # noqa: BLE001 — любая ошибка Meili = exit 2
        raise NodeUnavailableError(
            f"Не удалось создать индекс {uid}: {exc}. "
            "Проверьте настройки и права ключа Meilisearch."
        ) from None


async def add_documents(client, uid: str, docs: list[dict],
                        primary_key: str, label: str) -> int:
    """Загрузка батчами по 100 с wait_for_task после каждого батча."""
    index = client.index(uid)
    total = len(docs)
    done = 0
    for start in range(0, total, _BATCH_SIZE):
        batch = docs[start:start + _BATCH_SIZE]
        task = await index.add_documents(batch, primary_key)
        await _wait(client, task, f"загрузка {label}")
        done += len(batch)
        print(f"  {label}: {done}/{total}")
    return done


async def verify_counts(client, tpl_idx: str,
                        expected_tpl: int) -> bool:
    """Сверка количества документов в индексе с файлами на диске."""
    try:
        stats = await client.index(tpl_idx).get_stats()
        actual = stats.number_of_documents
        if stats.is_indexing:
            print(f"Сверка {tpl_idx}: индекс ещё индексируется — "
                  "счётчик может быть промежуточным.")
            return False
    except Exception as exc:  # noqa: BLE001
        print(f"Сверка {tpl_idx}: не удалось посчитать документы: {exc}")
        return False
    status = "OK" if actual == expected_tpl else "НЕ СОВПАДАЕТ"
    print(f"Сверка {tpl_idx}: в индексе {actual}, на диске "
          f"{expected_tpl} (шаблонов) — {status}")
    return actual == expected_tpl


async def cmd_full(client, prefix: str) -> int:
    tpl_docs, tpl_per_file = load_template_docs()
    tpl_idx = templates_index(prefix)
    print(f"Полная индексация: {len(tpl_docs)} шаблонов, 0 чанков БЗ "
          "(БЗ индексируется только RAG).")
    await ensure_index(client, tpl_idx, "slug", templates_settings(),
                       recreate=True)
    await add_documents(client, tpl_idx, tpl_docs, "slug", "Шаблоны")
    save_state(file_hashes(TEMPLATES_DIR), tpl_per_file)
    print(f"Состояние сохранено в {STATE_FILE}.")
    if not await verify_counts(client, tpl_idx, len(tpl_docs)):
        print("ОШИБКА: количество документов в индексе не совпадает "
              "с файлами на диске.")
        return EXIT_MISMATCH
    print("Готово: полная индексация завершена, сверка пройдена.")
    return 0


async def cmd_incremental(client, prefix: str) -> int:
    tpl_docs, tpl_per_file = load_template_docs()
    tpl_idx = templates_index(prefix)
    state = load_state()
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

    changed_tpl = changed(tpl_hashes, "templates")
    if not changed_tpl:
        print("Изменений нет: все файлы совпадают с сохранённым состоянием.")
        if not await verify_counts(client, tpl_idx, len(tpl_docs)):
            print("ОШИБКА: количество документов в индексе не совпадает "
                  "с файлами на диске.")
            return EXIT_MISMATCH
        print("Готово: сверка пройдена.")
        return 0

    print(f"Инкрементальная индексация: изменено файлов шаблонов: "
          f"{len(changed_tpl)}.")
    await ensure_index(client, tpl_idx, "slug", templates_settings(),
                       recreate=False)

    # Удаление документов из файлов, исчезнувших с диска.
    # add_documents — upsert по primary key, поэтому перезаписывать
    # изменённые документы перед загрузкой не нужно.
    for name in sorted(changed_tpl):
        if name not in tpl_hashes:
            ids = state.get("templates", {}).get(name, {}).get("ids", [])
            if ids:
                task = await client.index(tpl_idx).delete_documents(ids)
                await _wait(client, task, f"удаление {name}")
            print(f"  Шаблоны: удалены документы из исчезнувшего "
                  f"файла {name}.")

    tpl_to_index = [d for d in tpl_docs
                    if d["slug"] in {
                        i for name in changed_tpl & set(tpl_hashes)
                        for i in tpl_per_file[name]
                    }]
    if tpl_to_index:
        await add_documents(client, tpl_idx, tpl_to_index, "slug", "Шаблоны")
    save_state(tpl_hashes, tpl_per_file)
    print(f"Состояние сохранено в {STATE_FILE}.")
    if not await verify_counts(client, tpl_idx, len(tpl_docs)):
        print("ОШИБКА: количество документов в индексе не совпадает "
              "с файлами на диске.")
        return EXIT_MISMATCH
    print("Готово: инкрементальная индексация завершена, сверка пройдена.")
    return 0


async def cmd_check_only(client, prefix: str) -> int:
    tpl_docs, _ = load_template_docs()
    tpl_idx = templates_index(prefix)
    print(f"Сверка без загрузки: на диске {len(tpl_docs)} шаблонов.")
    if not await _index_exists(client, tpl_idx):
        print(f"ОШИБКА: индекс {tpl_idx} не существует — "
              "сначала выполните --full.")
        return EXIT_MISMATCH
    if not await verify_counts(client, tpl_idx, len(tpl_docs)):
        print("ОШИБКА: количество документов в индексе не совпадает "
              "с файлами на диске — выполните --full или --incremental.")
        return EXIT_MISMATCH
    print("Готово: сверка пройдена, индекс актуален.")
    return 0


def cmd_dry_run(prefix: str) -> int:
    """План без подключения к ноде и без записи."""
    tpl_docs, _ = load_template_docs()
    tpl_idx = templates_index(prefix)
    state = load_state()
    tpl_hashes = file_hashes(TEMPLATES_DIR)
    changed_tpl = {
        n for n, h in tpl_hashes.items()
        if state.get("templates", {}).get(n, {}).get("sha256") != h
    }
    print("DRY-RUN: ничего не записывается, к ноде не подключаемся.")
    print(f"  Индекс: {tpl_idx}")
    print(f"  На диске: {len(tpl_docs)} шаблонов.")
    print(f"  --full: пересоздать индекс и загрузить всё "
          f"({len(tpl_docs)} документов).")
    if state:
        print(f"  --incremental: изменилось файлов шаблонов: "
              f"{len(changed_tpl)}.")
        for name in sorted(changed_tpl):
            print(f"    Шаблон: {name}")
    else:
        print("  --incremental: сохранённого состояния нет "
              "(backend/data/meili_index_state.json отсутствует) — "
              "будет проиндексировано всё, как при --full.")
    print(f"  --check-only: сверить счётчик в {tpl_idx} "
          "с файлами на диске.")
    return 0


async def _run(args) -> int:
    prefix = args.prefix or app_config.meilisearch_index_prefix()
    if args.dry_run:
        return cmd_dry_run(prefix)
    client = await build_client()
    try:
        if args.full:
            return await cmd_full(client, prefix)
        if args.check_only:
            return await cmd_check_only(client, prefix)
        return await cmd_incremental(client, prefix)
    finally:
        await client.aclose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Индексация шаблонов LawyerAI в Meilisearch.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--full", action="store_true",
                       help="пересоздать индекс и загрузить всё")
    group.add_argument("--incremental", action="store_true",
                       help="обновить только изменённые файлы "
                            "(по умолчанию)")
    group.add_argument("--check-only", action="store_true",
                       help="только сверить счётчики, ничего не загружать")
    group.add_argument("--dry-run", action="store_true",
                       help="показать план без подключения к ноде")
    parser.add_argument("--prefix", default=None,
                        help="префикс индекса (по умолчанию — "
                             "MEILISEARCH_INDEX_PREFIX или 'lawyerai')")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except NodeUnavailableError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return EXIT_NODE_UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main())
