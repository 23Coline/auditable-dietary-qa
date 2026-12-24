# -*- coding: utf-8 -*-
"""Chunker: page-level and punctuation-paragraph-level (para) chunking plus header injection.

Why no table-row chunking
-------------------------
Page text has all whitespace removed, so a table's header and data rows form one continuous
string with no separator between rows. Splitting rows on portion-unit characters
(个/碗/片/根/把…) cuts food names (面条, 面包1片, …); 15 of the 35 gold spans on table pages
cannot be fully covered by any single row. Hence:
  - row boundaries are not guessed;
  - a whole table becomes one chunk plus a recorded header, and retrieval prepends the header
    to the indexed text, preserving column semantics without breaking character offsets.

Output
------
corpus/chunks_{config}.jsonl   one chunk per line
corpus/chunks_manifest.json    per-configuration statistics (chunks, mean/max length, chunks with header)

Usage
-----
python src/chunking.py                 # build both configurations
python src/chunking.py --configs page
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

# Header: verified column-name span from the question bank evidence store, matching the actual layout
HEADER_PATTERNS = [
    r"类别主要食物每份质量（g）质量估算",
    r"食物分类食品名称GI分类",
    r"类别每份质量（g）钠含量（mg）盐含量（g）主要食物",
    r"食物类别宜选择的品种减少、限制的品种",
    r"类别主要食物每份重量（g）重量估算",
]
TABLE_TITLE = re.compile(r"表\d+\.\d+[^。；]{0,40}")
HEADER_RES = [re.compile(p) for p in HEADER_PATTERNS]


def find_header(text: str, start: int, end: int) -> str:
    """Prefer a header found inside the chunk; otherwise look back up to 160 characters for a table title (e.g. the caption “表2.1 谷、薯类食物等量交换表” in the source)."""
    seg = text[start:end]
    for rx in HEADER_RES:
        m = rx.search(seg)
        if m:
            return m.group(0)
    window = text[max(0, start - 160):end]
    m = TABLE_TITLE.search(window)
    return m.group(0) if m else ""


def page_chunks(pages: dict, cfg: dict) -> list[dict]:
    out = []
    for sid, plist in pages.items():
        for i, text in enumerate(plist, 1):
            if not text:
                continue
            out.append(_mk(sid, i, 0, len(text), text, cfg, "page"))
    return out


def para_chunks(pages: dict, cfg: dict) -> list[dict]:
    mx, mn = cfg["para_max_chars"], cfg["para_min_chars"]
    chunks = []
    for sid, plist in pages.items():
        for i, text in enumerate(plist, 1):
            if not text:
                continue
            pieces = []
            for s, e in C.sent_spans(text):
                pieces.extend(C.split_long(text, s, e, mx))
            # Merge sentences until the block does not exceed mx
            merged = []
            for s, e in pieces:
                if merged and (e - merged[-1][0]) <= mx:
                    merged[-1] = (merged[-1][0], e)
                else:
                    merged.append((s, e))
            # Merge too-short blocks into the previous block on the same page
            finals = []
            for s, e in merged:
                if finals and (e - s) < mn:
                    finals[-1] = (finals[-1][0], e)
                else:
                    finals.append((s, e))
            for s, e in finals:
                chunks.append(_mk(sid, i, s, e, text, cfg, "para"))
    return chunks


def _mk(sid: str, page: int, start: int, end: int, text: str, cfg: dict, cfg_name: str) -> dict:
    body = text[start:end]
    header = find_header(text, start, end)
    return {
        "chunk_id": f"{sid}_p{page:02d}_{cfg_name}_{start:05d}",
        "config": cfg_name,
        "source_id": sid,
        "document_version": None,  # Filled in from the question bank at build time (see fill_versions)
        "pdf_page": page,
        "printed_page": str(page - 2),
        "start_char": start,
        "end_char": end,
        "char_len": end - start,
        "is_table": bool(header),
        "header": header,
        "text": body,
        "search_text": (header + body) if header else body,
    }


def fill_versions(chunks: list[dict], bank: dict) -> list[dict]:
    src = {s["id"]: s for s in bank["sources"]}
    for ch in chunks:
        s = src.get(ch["source_id"], {})
        ch["document_version"] = s.get("version")
        ch["document_sha256"] = s.get("sha256")
    return chunks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default="page,para")
    args = ap.parse_args()

    cfg = C.load_config()
    pages = C.load_pages()
    bank = C.load_questions()
    wanted = [x.strip() for x in args.configs.split(",") if x.strip()]

    manifest = {}
    for name in wanted:
        chunks = page_chunks(pages, cfg) if name == "page" else para_chunks(pages, cfg)
        chunks = fill_versions(chunks, bank)
        # Check: a block's text must be byte-identical to the page-text slice
        for ch in chunks:
            page_text = pages[ch["source_id"]][ch["pdf_page"] - 1]
            assert page_text[ch["start_char"]:ch["end_char"]] == ch["text"], ch["chunk_id"]
        out = C.CORPUS / f"chunks_{name}.jsonl"
        C.write_jsonl(out, chunks)
        lens = sorted(c["char_len"] for c in chunks)
        manifest[name] = {
            "chunks": len(chunks),
            "avg_chars": round(sum(lens) / len(lens), 1),
            "min_chars": lens[0],
            "max_chars": lens[-1],
            "p50_chars": lens[len(lens) // 2],
            "header_chunks": sum(1 for c in chunks if c["is_table"]),
            "file": out.name,
        }
        print(f"[{name}] {out.name}: {manifest[name]}")

    (C.CORPUS / "chunks_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
