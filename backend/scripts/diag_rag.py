"""Stage-by-stage diagnosis for the 3 failing eval questions."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from collections import Counter
from app.rag import KnowledgeBase, rrf_fuse, _get_reranker, _chunk_embedding_text, RERANK_TOP_N

QUERIES = [
    ("gk-1235", "Хочу разрешить другому человеку использовать мою программу и товарный знак за плату. Какой договор для этого нужен?"),
    ("tk-81-1", "По каким основаниям работодатель может уволить меня по своей инициативе?"),
    ("koap-5-27", "Какая ответственность грозит работодателю за нарушение трудового законодательства?"),
]

def label(kb, idx):
    c = kb.chunks[idx]
    return f"{c['id']} ({c.get('article')} ч.{c.get('part')})"

def main():
    kb = KnowledgeBase()
    kb.warmup()
    idx_by_id = {c['id']: i for i, c in enumerate(kb.chunks)}
    for target, q in QUERIES:
        print("=" * 100)
        print(f"QUERY: {q}\nTARGET: {target} (idx {idx_by_id.get(target)})")
        qtok = Counter(__import__('app.rag', fromlist=['tokenize']).tokenize(q))
        qtok = kb._expand_query(qtok)
        print("query lemmas:", sorted(qtok))
        tfidf = kb._tfidf_ranked(qtok)
        print("\n-- TF-IDF top-10 --")
        for s, i in tfidf[:10]:
            print(f"  {s:.4f} {label(kb, i)}")
        trank = next((r + 1 for r, (s, i) in enumerate(tfidf) if kb.chunks[i]['id'] == target), None)
        print(f"  TARGET TF-IDF rank: {trank} score={next((s for s, i in tfidf if kb.chunks[i]['id']==target), None)}")
        emb = kb._embedding_ranked(q, 20)
        print("\n-- Embeddings top-20 --")
        for r, i in enumerate(emb, 1):
            print(f"  #{r} {label(kb, i)}")
        erank = next((r + 1 for r, i in enumerate(emb) if kb.chunks[i]['id'] == target), None)
        print(f"  TARGET emb rank: {erank}")
        tfidf_top = [idx for s, idx in tfidf[:20] if s > 0]
        fused = rrf_fuse([tfidf_top, emb])
        print("\n-- RRF fused top-12 --")
        for r, (i, s) in enumerate(fused[:12], 1):
            print(f"  #{r} {s:.5f} {label(kb, i)}")
        frank = next((r + 1 for r, (i, s) in enumerate(fused) if kb.chunks[i]['id'] == target), None)
        print(f"  TARGET RRF rank: {frank} (in rerank top-{RERANK_TOP_N}: {frank is not None and frank <= RERANK_TOP_N})")
        rr = _get_reranker()
        cand = fused[:RERANK_TOP_N]
        texts = [_chunk_embedding_text(kb.chunks[i]) for i, _ in cand]
        scores = rr.score(q, texts)
        order = sorted(range(len(cand)), key=lambda k: -scores[k])
        print("\n-- Reranker top-10 (logits) --")
        for r, k in enumerate(order, 1):
            i = cand[k][0]
            print(f"  #{r} {float(scores[k]):+.3f} {label(kb, i)}")
        print("\n-- final kb.search top-5 --")
        for ch in kb.search(q, top_k=5):
            print(f"  {ch['id']} score={ch.get('score')}")

if __name__ == "__main__":
    main()
