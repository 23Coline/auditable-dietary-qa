# -*- coding: utf-8 -*-
"""Character-bigram BM25 retrieval baseline.

Why not jieba: the environment has no jieba/pyarrow and page text has whitespace removed;
character-bigram splitting needs no tokenizer and is stable enough for 200–500 character chunks.
The LegalBench-RAG experiments also show that chunking strategy matters more than the retrieval
model choice, so retrieval is fixed as a reproducible baseline and the variable is left to
chunking and verification.

Output
------
runs/retrieval_{config}.jsonl      one line per question with top-k chunks and scores
runs/retrieval_{config}_meta.json  corpus and parameter fingerprints (including bank/document hashes)

Usage
-----
python src/retrieve.py --config page --k 16
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.tf = [Counter(d) for d in docs]
        self.dl = [len(d) for d in docs]
        self.avgdl = (sum(self.dl) / self.n) if self.n else 0.0
        df = Counter()
        for d in docs:
            df.update(set(d))
        self.idf = {t: math.log(1 + (self.n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = [0.0] * self.n
        for term in set(query):
            idf = self.idf.get(term)
            if not idf:
                continue
            for i in range(self.n):
                f = self.tf[i].get(term)
                if not f:
                    continue
                denom = f + self.k1 * (1 - self.b + self.b * self.dl[i] / max(1e-9, self.avgdl))
                out[i] += idf * f * (self.k1 + 1) / denom
        return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="page")
    ap.add_argument("--k", type=int, default=16)
    ap.add_argument("--questions", default="", help="逗号分隔的题号；默认全部")
    args = ap.parse_args()

    cfg = C.load_config()
    bank = C.load_questions()
    chunks = C.read_jsonl(C.CORPUS / f"chunks_{args.config}.jsonl")
    if not chunks:
        raise SystemExit("缺少 chunk 文件，先运行 src/chunking.py")

    bm25 = BM25([C.char_bigrams(ch["search_text"]) for ch in chunks])
    keep = {q.strip() for q in args.questions.split(",") if q.strip()}

    rows = []
    for q in bank["questions"]:
        if keep and q["id"] not in keep:
            continue
        query = C.char_bigrams(q["question"])
        sc = bm25.scores(query)
        order = sorted(range(len(chunks)), key=lambda i: (-sc[i], chunks[i]["chunk_id"]))[: args.k]
        rows.append({
            "question_id": q["id"],
            "question": q["question"],
            "config": args.config,
            "retriever": "bm25-char2",
            "k": args.k,
            "retrieved": [
                {
                    "rank": r + 1,
                    "chunk_id": chunks[i]["chunk_id"],
                    "score": round(float(sc[i]), 4),
                    "source_id": chunks[i]["source_id"],
                    "document_version": chunks[i]["document_version"],
                    "document_sha256": chunks[i]["document_sha256"],
                    "pdf_page": chunks[i]["pdf_page"],
                    "printed_page": chunks[i]["printed_page"],
                    "start_char": chunks[i]["start_char"],
                    "end_char": chunks[i]["end_char"],
                    "char_len": chunks[i]["char_len"],
                    "header": chunks[i]["header"],
                }
                for r, i in enumerate(order)
            ],
        })

    out = C.RUNS / f"retrieval_{args.config}.jsonl"
    C.write_jsonl(out, rows)
    meta = {
        "config": args.config,
        "chunks": len(chunks),
        "avg_chars": round(sum(c["char_len"] for c in chunks) / len(chunks), 1),
        "k": args.k,
        "retriever": "bm25-char2",
        "questions": len(rows),
        **C.questions_meta(bank, cfg),
    }
    (C.RUNS / f"retrieval_{args.config}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"写入 {out.name}：{len(rows)} 题，top-{args.k}；chunks={len(chunks)}")


if __name__ == "__main__":
    main()
