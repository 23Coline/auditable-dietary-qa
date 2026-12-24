# -*- coding: utf-8 -*-
"""Assembly and validation of run logs (without the jsonschema package).

Validation has two layers:
1. Structural: required fields, types, enums, question IDs and hash formats (against schemas/run_log.schema.json).
2. Semantic: citation numbers must fall within retrieved; if `quote_exact_match` is true,
   the `quoted_span` must be a byte-for-byte substring of the cited chunk text—the hard
   constraint of D9's “exact supporting span”.

Usage
-----
python src/runlog.py validate runs/A_seed1.jsonl
python src/runlog.py summary runs/A_seed1.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

HEX64 = re.compile(r"^[0-9a-f]{64}$")


ARMS = ("A0", "A", "B", "C")


def base_record(run_id: str, arm: str, meta: dict, cfg: dict, qid: str,
                retrieved: list[dict], k: int) -> dict:
    return {
        "run_id": run_id,
        "arm": arm,
        # Course requirement: log the model version and its role in every experiment
        "models": C.model_roles(cfg),
        "model": (cfg.get("models", {}).get("generator") or {}).get("model"),
        "temperature": (cfg.get("models", {}).get("generator") or {}).get("temperature"),
        "retriever": "bm25-char2",
        "k": k,
        "question_id": qid,
        "bank_version": meta["bank_version"],
        "bank_sha256": meta["bank_sha256"],
        "retrieved": retrieved,
        "answer": "",
        "claims": [],
        "limitations": [],
        "decision": {"action": "answer", "reason": ""},
        "cost": C.empty_usage(),
    }


def structural_errors(rec: dict) -> list[str]:
    errs = []
    for key in ("run_id", "arm", "models", "temperature", "retriever", "k", "question_id",
                "bank_version", "bank_sha256", "retrieved", "answer", "claims", "decision",
                "cost"):
        if key not in rec:
            errs.append(f"缺少字段 {key}")
    if errs:
        return errs
    if rec["arm"] not in ARMS:
        errs.append(f"arm 非法：{rec['arm']}（可选 {ARMS}）")
    if not isinstance(rec["models"], dict) or not rec["models"].get("generator"):
        errs.append("models.generator 缺失")
    if not re.match(r"^Q[0-9]{3}$", rec["question_id"]):
        errs.append(f"题号格式异常：{rec['question_id']}")
    if not HEX64.match(rec["bank_sha256"]):
        errs.append("bank_sha256 不是 64 位十六进制")
    for ch in rec["retrieved"]:
        if not HEX64.match(str(ch.get("document_sha256", ""))):
            errs.append(f"chunk {ch.get('chunk_id')} 的 document_sha256 缺失或格式错误")
            break
    if rec["decision"].get("action") not in ("answer", "abstain", "clarify"):
        errs.append(f"decision.action 非法：{rec['decision'].get('action')}")
    return errs


def audit_quote_pass(claim: dict, cited_chunks: dict[int, dict]) -> bool:
    """Checks only source, version, page number and exact offsets; being readable back is not equated with semantic correctness."""
    v = claim.get("verification") or {}
    quote, start, end = v.get("quoted_span"), v.get("span_start"), v.get("span_end")
    if (v.get("quote_exact_match") is not True or not isinstance(quote, str) or not quote
            or type(start) is not int or type(end) is not int or not 0 <= start < end):
        return False
    for rank in claim.get("citations", []):
        ch = cited_chunks.get(rank) or {}
        if not v.get("chunk_id") or ch.get("chunk_id") != v["chunk_id"]:
            continue
        text = ch.get("text", "")
        page = ch.get("pdf_page")
        base, limit = ch.get("start_char"), ch.get("end_char")
        if (ch.get("source_id") and ch.get("document_version")
                and HEX64.fullmatch(str(ch.get("document_sha256", "")))
                and type(page) is int and page > 0 and type(base) is int and type(limit) is int
                and 0 <= base < limit and end <= min(len(text), limit - base)
                and text[start:end] == quote):
            return True
    return False


def semantic_errors(rec: dict, chunk_text: dict[str, str]) -> list[str]:
    errs = []
    retrieved = rec.get("retrieved", [])
    n = len(retrieved)
    by_rank = {ch.get("rank"): ch for ch in retrieved}
    for cl in rec.get("claims", []):
        for c in cl.get("citations", []):
            if not (1 <= c <= n):
                errs.append(f"{cl.get('claim_id')} 引用编号越界：{c}")
        v = cl.get("verification") or {}
        verdict = v.get("verdict")
        if verdict in C.VERIFICATION_VERDICTS or "semantic_verdict" in v or rec.get("verification_mode"):
            if verdict not in C.VERIFICATION_VERDICTS:
                errs.append(f"{cl.get('claim_id')} 的核验标签非法：{verdict}")
            if v.get("semantic_verdict") not in (*C.VERIFICATION_VERDICTS, None):
                errs.append(f"{cl.get('claim_id')} 的原始语义标签非法")
            if verdict in ("entailed", "contradicted") and (v.get("semantic_verdict") != verdict
                                                            or v.get("quote_exact_match") is not True):
                errs.append(f"{cl.get('claim_id')} 的支持/矛盾结论缺少一致的语义判定或精确引文")
            if v.get("quote_exact_match") is True and not audit_quote_pass(cl, by_rank):
                errs.append(f"{cl.get('claim_id')} 的引文来源或精确偏移不可回读")
        if v.get("quote_exact_match"):
            text = chunk_text.get(v.get("chunk_id", ""))
            if text is None:
                errs.append(f"{cl.get('claim_id')} 的 quoted_span 指向未知 chunk")
            elif not v.get("quoted_span") or v["quoted_span"] not in text:
                errs.append(f"{cl.get('claim_id')} 声称引文精确匹配，但并非 chunk 子串")
    return errs


def load_chunk_texts() -> dict[str, str]:
    out = {}
    for path in C.CORPUS.glob("chunks_*.jsonl"):
        for ch in C.read_jsonl(path):
            out.setdefault(ch["chunk_id"], ch["text"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["validate", "summary"])
    ap.add_argument("path")
    args = ap.parse_args()

    rows = C.read_jsonl(Path(args.path))
    if not rows:
        raise SystemExit(f"没有记录：{args.path}")

    if args.cmd == "summary":
        tot = C.empty_usage()
        for r in rows:
            C.merge_usage(tot, r.get("cost") or {})
        print(json.dumps({
            "records": len(rows),
            "arm": Counter(r.get("arm") for r in rows),
            "actions": Counter(r.get("decision", {}).get("action") for r in rows),
            "claims": sum(len(r.get("claims", [])) for r in rows),
            "exact_match_rate": round(
                sum(1 for r in rows for c in r.get("claims", [])
                    if (c.get("verification") or {}).get("quote_exact_match"))
                / max(1, sum(len(r.get("claims", [])) for r in rows)), 4),
            "bank_versions": sorted({r.get("bank_version") for r in rows}),
            "models": rows[0].get("models"),
            "cost": tot,
        }, ensure_ascii=False, indent=2))
        return

    chunk_text = load_chunk_texts()
    bad = []
    for r in rows:
        e = structural_errors(r) + semantic_errors(r, chunk_text)
        if e:
            bad.append({"question_id": r.get("question_id"), "errors": e})
    print(json.dumps({"records": len(rows), "invalid": len(bad), "details": bad[:10]},
                     ensure_ascii=False, indent=2))
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
