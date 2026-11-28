"""RAG eval (Фаза 0): recall@3 / recall@5 / MRR локального kb.search.

Оценивается ТОЛЬКО локальный RAG (backend/app/rag.py, KnowledgeBase.search),
без веб-поиска. Набор — backend/tests/rag_eval.jsonl.

Совпадение = тот же акт (нормализованный канонический код: ГК/ТК/ГПК/КоАП/
ЖК/СК/НК/ЗоЗПП) + тот же номер статьи; часть (part) учитывается, только
если она указана в expected (пустая part = подходит любая часть статьи).

Usage (from backend/):
    python scripts/rag_eval.py [--file tests/rag_eval.jsonl] [--top-k 5]
"""

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.rag import KnowledgeBase  # noqa: E402

ACT_LABELS = {
    "тк": "ТК",
    "гк": "ГК",
    "гпк": "ГПК",
    "коап": "КоАП",
    "жк": "ЖК",
    "ск": "СК",
    "нк": "НК",
    "зозпп": "ЗоЗПП",
}


def canon_act(act: str) -> str:
    """Нормализовать название акта к каноническому коду.

    Порядок проверок важен: ГПК содержит «гражданск», как и ГК, поэтому
    «процессуальн» проверяется раньше; КоАП — по «административн».
    """
    a = (act or "").lower()
    if "трудов" in a:
        return "тк"
    if "процессуальн" in a:
        return "гпк"
    if "административн" in a:
        return "коап"
    if "жилищн" in a:
        return "жк"
    if "семейн" in a:
        return "ск"
    if "налогов" in a:
        return "нк"
    if "защит" in a and "потребител" in a:
        return "зозпп"
    if "гражданск" in a:
        return "гк"
    return a.strip() or "?"


def matches(chunk: dict, exp: dict) -> bool:
    if canon_act(chunk.get("act", "")) != canon_act(exp.get("act", "")):
        return False
    if str(chunk.get("article", "")).strip() != str(exp.get("article", "")).strip():
        return False
    part = str(exp.get("part") or "").strip()
    if part:
        return str(chunk.get("part", "")).strip() == part
    return True


def first_hit_rank(results: list, expected: list) -> int | None:
    """1-based rank первого результата, совпадающего с любым expected."""
    for i, ch in enumerate(results, start=1):
        if any(matches(ch, e) for e in expected):
            return i
    return None


def metrics(ranks: list) -> dict:
    n = len(ranks)
    if not n:
        return {"n": 0, "recall@3": 0.0, "recall@5": 0.0, "mrr": 0.0}
    r3 = sum(1 for r in ranks if r is not None and r <= 3) / n
    r5 = sum(1 for r in ranks if r is not None and r <= 5) / n
    mrr = sum((1.0 / r) if r is not None else 0.0 for r in ranks) / n
    return {"n": n, "recall@3": r3, "recall@5": r5, "mrr": mrr}


def fmt(m: dict) -> str:
    return (f"n={m['n']:3d}  recall@3={m['recall@3']:.3f}  "
            f"recall@5={m['recall@5']:.3f}  MRR={m['mrr']:.3f}")


def describe(chunk: dict) -> str:
    part = str(chunk.get("part", "")).strip()
    return (f"{ACT_LABELS.get(canon_act(chunk.get('act', '')), chunk.get('act', ''))} "
            f"ст. {chunk.get('article')}"
            + (f" ч. {part}" if part else "")
            + f" (score={chunk.get('score')})")


def main() -> int:
    ap = argparse.ArgumentParser(description="RAG eval: recall@3/5, MRR")
    ap.add_argument("--file", default=None,
                    help="путь к rag_eval.jsonl (по умолчанию tests/rag_eval.jsonl)")
    ap.add_argument("--top-k", type=int, default=5)
    args = ap.parse_args()

    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = args.file or os.path.join(base, "tests", "rag_eval.jsonl")
    rows = [json.loads(line) for line in open(path, encoding="utf-8")
            if line.strip()]
    kb = KnowledgeBase()

    per_q = []  # (row, rank, results)
    for row in rows:
        results = kb.search(row["question"], top_k=args.top_k)
        rank = first_hit_rank(results, row["expected"])
        per_q.append((row, rank, results))

    print(f"RAG eval: {len(rows)} вопросов, kb.search top_k={args.top_k}, "
          f"чанков в базе: {kb.n}")
    print()
    print("ОБЩЕЕ:            " + fmt(metrics([r for _, r, _ in per_q])))

    in_kb = [(row, rank) for row, rank, _ in per_q if row.get("in_kb", True)]
    out_kb = [(row, rank) for row, rank, _ in per_q if not row.get("in_kb", True)]
    print("В базе (n=%d):     " % len(in_kb) + fmt(metrics([r for _, r in in_kb])))
    print("Вне базы (n=%d):   " % len(out_kb) + fmt(metrics([r for _, r in out_kb])))
    ctrl = [(row, rank) for row, rank, _ in per_q if row.get("source") == "control"]
    print("Контрольные (n=%d):" % len(ctrl) + fmt(metrics([r for _, r in ctrl])))
    print()

    # таблица по актам (по первому expected)
    by_act = defaultdict(list)
    for row, rank, _ in per_q:
        by_act[canon_act(row["expected"][0]["act"])].append(rank)
    print("ПО АКТАМ (по первому expected):")
    print(f"  {'акт':6s} {'n':>3s}  {'recall@3':>8s}  {'recall@5':>8s}  {'MRR':>6s}")
    for code in ("тк", "гк", "зозпп", "гпк", "коап", "жк", "ск", "нк"):
        if code not in by_act:
            continue
        m = metrics(by_act[code])
        print(f"  {ACT_LABELS[code]:6s} {m['n']:3d}  {m['recall@3']:8.3f}  "
              f"{m['recall@5']:8.3f}  {m['mrr']:6.3f}")
    print()

    # провалы: recall@5 = 0
    fails = [(row, results) for row, rank, results in per_q if rank is None]
    print(f"ПРОВАЛЫ (recall@5=0): {len(fails)} из {len(rows)}")
    for i, (row, results) in enumerate(fails[:20], start=1):
        exp = "; ".join(
            f"{ACT_LABELS.get(canon_act(e['act']), e['act'])} ст. {e['article']}"
            + (f" ч. {e['part']}" if str(e.get('part') or '').strip() else "")
            for e in row["expected"])
        top1 = describe(results[0]) if results else "— ничего не найдено —"
        print(f"  {i:2d}. [{row['source']}] {row['question']}")
        print(f"      expected: {exp} | top-1: {top1}")
    if len(fails) > 20:
        print(f"      ... и ещё {len(fails) - 20} провалов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
