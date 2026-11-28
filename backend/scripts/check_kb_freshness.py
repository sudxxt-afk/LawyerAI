#!/usr/bin/env python3
"""Проверка свежести базы знаний RAG (Фаза 7).

Читает все чанки из ``backend/data/knowledge/*.json`` и печатает отчёт:

- чанки, чья ``edition_date`` старше 1 года от даты запуска
  (порог меняется флагом ``--stale-days``);
- чанки по статьям из WATCHLIST — статьям, менявшимся в 2025-2026
  (список зашит ниже с основанием для каждой статьи);
- чанки без ``edition_date`` / без ``source_url`` / с пустым текстом /
  с непарсящейся датой / с дублирующимися id;
- сводку: всего чанков, сколько устаревших, самая старая редакция,
  разбивка по кодексам.

Скрипт НЕ ходит в сеть и НЕ меняет файлы — только читает JSON
и печатает отчёт в stdout. Код возврата всегда 0 (это отчёт,
а не гейт CI).

Ограничение, зафиксированное честно: ``edition_date`` в чанках —
это дата редакции *кодекса в целом* (с шапки документа на
consultant.ru), а не дата последнего изменения конкретной статьи.
Поэтому скрипт не может доказать, что текст статьи актуален:
он лишь флажит чанки, чья редакция кодекса старше даты вступления
в силу меняющего закона, и чанки старше порога. Окончательная
сверка текста статьи — вручную по pravo.gov.ru / consultant.ru
(см. ``backend/data/knowledge/UPDATE_PROCESS.md``).

Запуск (из корня репозитория или откуда угодно)::

    python backend/scripts/check_kb_freshness.py
    python backend/scripts/check_kb_freshness.py --stale-days 180
    python backend/scripts/check_kb_freshness.py --today 2026-12-01

Только стандартная библиотека.
"""

import argparse
import glob
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# Список статей, менявшихся в 2025-2026 (watchlist).
#
# Основания проверены веб-поиском 2026-11-28, кроме двух помеченных
# "бриф фазы": ГК 1235 и КоАП 30.3 включены в список по брифу фазы
# (это статьи-провалы eval / ходовые статьи) — прямого меняющего их
# ФЗ 2025-2026 поиском не подтверждено, поэтому у них нет даты
# вступления в силу и скрипт помечает их "ПРОВЕРИТЬ ВРУЧНУЮ",
# а не "УСТАРЕЛ"/"OK". Не выдавайте их за подтверждённо изменённые.
# ---------------------------------------------------------------------------
# act — канонический код (ТК/ГК/ГПК/КоАП/ЖК/СК/НК/ЗоЗПП),
# article — номер статьи строкой, как в поле "article" чанка,
# law — меняющий закон, effective — дата вступления в силу (date)
#   или None, если дата/сам факт изменения не подтверждены.
WATCHLIST = [
    # --- из брифа фазы (подтверждены координатором / поиском) ---
    {"act": "ЖК", "article": "155",
     "law": "ФЗ от 24.06.2025 N 177-ФЗ (оплата ЖКУ — до 15-го числа)",
     "effective": date(2026, 3, 1)},
    {"act": "НК", "article": "333.19",
     "law": "ФЗ от 08.08.2024 N 259-ФЗ (шкала госпошлин переписана)",
     "effective": date(2024, 9, 9)},
    {"act": "ТК", "article": "81",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (п. 6 ч. 1) и ФЗ от 29.09.2025 N 364-ФЗ",
     "effective": date(2026, 9, 1)},
    {"act": "ГК", "article": "1235",
     "law": "Бриф фазы: статья-провал eval, ходовая; меняющий ФЗ 2025-2026 поиском не подтверждён",
     "effective": None},
    {"act": "КоАП", "article": "30.3",
     "law": "Бриф фазы: ходовая статья (срок обжалования 10 суток); меняющий ФЗ 2025-2026 поиском не подтверждён",
     "effective": None},
    # --- дополнительно, проверены веб-поиском 2026-11-28 ---
    {"act": "ЖК", "article": "171",
     "law": "ФЗ от 24.06.2025 N 177-ФЗ (тот же закон, что и ст. 155 ЖК)",
     "effective": date(2026, 3, 1)},
    {"act": "ТК", "article": "99",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (сверхурочная работа — до 240 ч/год)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "93",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (неполное рабочее время — срок ответа 5 раб. дней)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "59",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (срочный договор у МСП — порог 35 -> 70 работников)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "125",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (отзыв из отпуска работников с вредными условиями)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "152",
     "law": "ФЗ от 25.05.2026 N 144-ФЗ (оплата сверхурочной работы)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "179",
     "law": "ФЗ от 25.04.2026 N 108-ФЗ (преимущественное право при сокращении)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "70",
     "law": "ФЗ от 09.04.2026 N 91-ФЗ (запрет испытательного срока женщинам с детьми до 3 лет)",
     "effective": date(2026, 9, 1)},
    {"act": "ТК", "article": "351.7",
     "law": "ФЗ от 29.09.2025 N 364-ФЗ (приостановление договора на период военной службы)",
     "effective": date(2025, 9, 29)},
    {"act": "ГК", "article": "1301",
     "law": "ФЗ от 07.07.2025 N 214-ФЗ (компенсация за нарушение авторских прав — до 10 млн руб.)",
     "effective": date(2026, 1, 4)},
    {"act": "ГК", "article": "1311",
     "law": "ФЗ от 07.07.2025 N 214-ФЗ (компенсация за нарушение смежных прав — до 10 млн руб.)",
     "effective": date(2026, 1, 4)},
    {"act": "ГК", "article": "1515",
     "law": "ФЗ от 07.07.2025 N 214-ФЗ (компенсация за нарушение прав на товарный знак)",
     "effective": date(2026, 1, 4)},
    {"act": "ГК", "article": "1537",
     "law": "ФЗ от 07.07.2025 N 214-ФЗ (компенсация за нарушение прав на ГУ/НМПТ)",
     "effective": date(2026, 1, 4)},
    {"act": "ГК", "article": "1252.1",
     "law": "ФЗ от 07.07.2025 N 214-ФЗ (новая статья — общие правила взыскания компенсации)",
     "effective": date(2026, 1, 4)},
    {"act": "КоАП", "article": "30.13",
     "law": "ФЗ от 09.04.2026 N 80-ФЗ (кассационное обжалование постановлений мировых судей)",
     "effective": date(2026, 5, 10)},
]

DEFAULT_KB_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "knowledge",
)


def canon_act(act):
    """Нормализовать название акта к каноническому коду (как в rag_eval.py)."""
    a = (act or "").lower()
    if "трудов" in a:
        return "ТК"
    if "процессуальн" in a:
        return "ГПК"
    if "административн" in a:
        return "КоАП"
    if "жилищн" in a:
        return "ЖК"
    if "семейн" in a:
        return "СК"
    if "налогов" in a:
        return "НК"
    if "потребител" in a:
        return "ЗоЗПП"
    if "гражданск" in a:
        return "ГК"
    return (act or "?").strip() or "?"


def parse_date(value):
    """'ДД.ММ.ГГГГ' -> date, иначе None."""
    if not isinstance(value, str):
        return None
    parts = value.strip().split(".")
    if len(parts) != 3:
        return None
    try:
        d, m, y = (int(p) for p in parts)
        return date(y, m, d)
    except ValueError:
        return None


def fmt(d):
    return d.strftime("%d.%m.%Y") if d else "—"


def load_chunks(kb_dir):
    """Все чанки из *.json в kb_dir. Возвращает (chunks, files, errors).

    chunk — dict с ключами: id, act, article, part, edition_date,
    source_url, tags, text + служебные _file, _date (date|None).
    """
    chunks, errors = [], []
    files = sorted(glob.glob(os.path.join(kb_dir, "*.json")))
    for path in files:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            errors.append((os.path.basename(path), str(exc)))
            continue
        items = data if isinstance(data, list) else data.get("chunks", [])
        for item in items:
            if not isinstance(item, dict):
                continue
            chunk = dict(item)
            chunk["_file"] = os.path.basename(path)
            chunk["_date"] = parse_date(chunk.get("edition_date"))
            chunks.append(chunk)
    return chunks, files, errors


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Отчёт о свежести базы знаний RAG (только чтение, без сети)."
    )
    parser.add_argument("--kb-dir", default=DEFAULT_KB_DIR,
                        help="каталог с *.json чанков (по умолчанию backend/data/knowledge)")
    parser.add_argument("--stale-days", type=int, default=365,
                        help="порог устаревания в днях (по умолчанию 365)")
    parser.add_argument("--today", default=None,
                        help="дата запуска ГГГГ-ММ-ДД (по умолчанию сегодня; для воспроизводимости)")
    args = parser.parse_args(argv)

    today = date.fromisoformat(args.today) if args.today else date.today()
    cutoff = today - timedelta(days=args.stale_days)

    chunks, files, errors = load_chunks(args.kb_dir)

    print("=" * 72)
    print("СВЕЖЕСТЬ БАЗЫ ЗНАНИЙ RAG — отчёт")
    print("=" * 72)
    print(f"Дата запуска:    {fmt(today)}")
    print(f"Каталог базы:    {args.kb_dir}")
    print(f"Файлов *.json:   {len(files)}")
    print(f"Порог устаревания: edition_date старше {args.stale_days} дн. "
          f"(раньше {fmt(cutoff)})")
    print("Сеть:            не используется (только чтение локальных JSON)")
    if errors:
        print("ОШИБКИ ЧТЕНИЯ:")
        for name, err in errors:
            print(f"  - {name}: {err}")
    print()

    # --- сводка ---------------------------------------------------------
    dated = [c for c in chunks if c["_date"] is not None]
    stale = [c for c in dated if c["_date"] < cutoff]
    oldest = min((c["_date"] for c in dated), default=None)
    newest = max((c["_date"] for c in dated), default=None)

    print("--- Сводка ---")
    print(f"Всего чанков:            {len(chunks)}")
    print(f"Устаревших (старше {args.stale_days} дн.): {len(stale)} "
          f"({len(stale) * 100 // len(chunks) if chunks else 0}%)")
    print(f"Самая старая редакция:  {fmt(oldest)}")
    print(f"Самая свежая редакция:  {fmt(newest)}")
    print(f"Без edition_date:        {sum(1 for c in chunks if not c.get('edition_date'))}")
    print(f"Без source_url:          {sum(1 for c in chunks if not c.get('source_url'))}")
    print(f"С пустым текстом:        {sum(1 for c in chunks if not (c.get('text') or '').strip())}")
    print(f"С непарсящейся датой:    {sum(1 for c in chunks if c.get('edition_date') and c['_date'] is None)}")
    print()

    # --- разбивка по кодексам -------------------------------------------
    print("--- Разбивка по кодексам ---")
    by_act = defaultdict(list)
    for c in chunks:
        by_act[canon_act(c.get("act"))].append(c)
    print(f"{'Кодекс':<8} {'Всего':>5} {'Устар.':>6} {'Самая старая':>13} {'Самая свежая':>13}")
    for act in sorted(by_act):
        group = by_act[act]
        dates = [c["_date"] for c in group if c["_date"] is not None]
        n_stale = sum(1 for d in dates if d < cutoff)
        print(f"{act:<8} {len(group):>5} {n_stale:>6} "
              f"{fmt(min(dates)) if dates else '—':>13} {fmt(max(dates)) if dates else '—':>13}")
    print()

    # --- устаревшие чанки (топ самых старых) ----------------------------
    print(f"--- Устаревшие чанки (edition_date < {fmt(cutoff)}): {len(stale)} ---")
    if stale:
        stale_sorted = sorted(stale, key=lambda c: (c["_date"], c.get("id", "")))
        print("Топ-15 самых старых:")
        for c in stale_sorted[:15]:
            print(f"  {fmt(c['_date'])}  {c.get('id', '?'):<14} "
                  f"{canon_act(c.get('act'))} ст. {c.get('article')} "
                  f"ч. {c.get('part') or '—'}  [{c['_file']}]")
        rest = Counter(fmt(c["_date"]) for c in stale_sorted)
        print("По датам редакций (устаревшие): "
              + ", ".join(f"{d}: {n}" for d, n in sorted(rest.items())))
        print("Полный список — запустите скрипт и отфильтруйте вывод; "
              "для точечной проверки конкретной статьи см. раздел watchlist.")
    else:
        print("Нет устаревших чанков.")
    print()

    # --- watchlist -------------------------------------------------------
    print("--- Статьи, менявшиеся в 2025-2026 (watchlist) ---")
    print("Статус чанка: OK — редакция кодекса не старше даты вступления")
    print("закона в силу; УСТАРЕЛ — редакция старше этой даты (текст статьи")
    print("надо сверить и обновить); ПРОВЕРИТЬ — факт/дата изменения не")
    print("подтверждены, сверять вручную; НЕТ В БАЗЕ — статьи нет в чанках.")
    print()
    n_outdated = n_missing = n_manual = 0
    for entry in WATCHLIST:
        hits = [c for c in chunks
                if canon_act(c.get("act")) == entry["act"]
                and str(c.get("article")) == entry["article"]]
        eff = entry["effective"]
        print(f"{entry['act']} ст. {entry['article']} — {entry['law']}")
        if eff is not None:
            print(f"  Вступил в силу: {fmt(eff)}")
        if not hits:
            n_missing += 1
            print("  -> НЕТ В БАЗЕ: статью стоит добавить (см. UPDATE_PROCESS.md)")
        for c in sorted(hits, key=lambda x: x.get("id", "")):
            if eff is None:
                n_manual += 1
                status = "ПРОВЕРИТЬ ВРУЧНУЮ"
            elif c["_date"] is None:
                n_manual += 1
                status = "ПРОВЕРИТЬ ВРУЧНУЮ (нет даты редакции)"
            elif c["_date"] < eff:
                n_outdated += 1
                status = "УСТАРЕЛ ОТНОСИТЕЛЬНО ЗАКОНА"
            else:
                status = "OK"
            print(f"  - {c.get('id', '?'):<14} ч. {c.get('part') or '—':<3} "
                  f"ред. {fmt(c['_date'])}: {status}")
    print()
    print(f"Итог watchlist: записей {len(WATCHLIST)}, "
          f"устаревших чанков {n_outdated}, "
          f"статей нет в базе {n_missing}, "
          f"требуют ручной проверки {n_manual}")
    print()

    # --- недостающие поля -------------------------------------------------
    print("--- Чанки с недостающими полями ---")
    no_date = [c for c in chunks if not c.get("edition_date")]
    no_url = [c for c in chunks if not c.get("source_url")]
    no_text = [c for c in chunks if not (c.get("text") or "").strip()]
    bad_date = [c for c in chunks if c.get("edition_date") and c["_date"] is None]
    ids = Counter(c.get("id") for c in chunks if c.get("id"))
    dup_ids = {i: n for i, n in ids.items() if n > 1}
    for label, group in (("без edition_date", no_date),
                         ("без source_url", no_url),
                         ("с пустым текстом", no_text),
                         ("с непарсящейся edition_date", bad_date)):
        if group:
            print(f"{label}: {len(group)}")
            for c in group[:20]:
                print(f"  - {c.get('id', '?')} [{c['_file']}]")
        else:
            print(f"{label}: 0")
    print(f"дублирующиеся id: {len(dup_ids)}" +
          (f" ({', '.join(sorted(dup_ids))})" if dup_ids else ""))
    print()
    print("=" * 72)
    print("Ограничение: edition_date — дата редакции кодекса в целом,")
    print("а не конкретной статьи. Скрипт флажит риски по датам, но не")
    print("доказывает актуальность текста статьи — сверяйте текст вручную")
    print("по pravo.gov.ru / consultant.ru (см. UPDATE_PROCESS.md).")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
