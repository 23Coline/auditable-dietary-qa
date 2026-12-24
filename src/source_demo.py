# -*- coding: utf-8 -*-
"""Build a single-file offline source-inspection demo from final_v2 saved records; no model calls."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

import common as C
import evaluate as E

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).with_suffix(".html")
PLACEHOLDER = "__SOURCE_DEMO_DATA__"
REFERENCES = re.compile(r"\[\s*\d+(?:\s*[,，]\s*\d+)*\s*\]")
ORDINALS = re.compile(r"(?<![\dA-Za-z])\d{1,2}[.、](?=[\u4e00-\u9fff])")
SENTENCES = re.compile(r".+?(?:[。！？!?]+[”’」』）》]*|$)", re.S)


def without_references(value: str) -> str:
    return REFERENCES.sub("", value)


def sentence_units(value: str) -> list[str]:
    """Only tidies citations, lists and punctuation; never generates, summarizes or alters answer facts."""
    lines = []
    for line in without_references(value).splitlines():
        line = re.sub(r"^\s*(?:[-*•]\s+|\d+[.、]\s+)", "", line).strip()
        if not line:
            continue
        line = ORDINALS.sub("", line)
        for match in SENTENCES.finditer(line):
            part = match.group().strip()
            if not part:
                continue
            if not re.search(r"[。！？!?][”’」』）》]*$", part):
                part = part.rstrip(".,，;；:：") + "。"
            lines.append(part)
    return lines


def format_answer(value: str) -> str:
    return "".join(sentence_units(value))


def _index_records(records: list[dict]) -> dict[str, dict]:
    result = {}
    for record in records:
        qid = record.get("question_id")
        if not isinstance(qid, str) or not qid or qid in result:
            raise ValueError(f"题号缺失或重复：{qid}")
        result[qid] = record
    return result


def locate_evidence(claim: dict, retrieved: list[dict], sources: dict, pages: dict) -> tuple[dict, dict]:
    verification = claim.get("verification") or {}
    if not C.claim_is_supported(claim):
        raise ValueError(f"论断未经核验支持：{claim.get('claim_id')}")
    quote = verification.get("quoted_span")
    if not isinstance(quote, str) or not quote:
        raise ValueError(f"缺少原文片段：{claim.get('claim_id')}")
    by_id = {chunk["chunk_id"]: chunk for chunk in retrieved}
    if len(by_id) != len(retrieved):
        raise ValueError("检索块 ID 重复")
    chunk = by_id.get(verification.get("chunk_id"))
    locator = "verifier_chunk"
    if chunk is None:
        matches = [ch for index, ch in enumerate(retrieved, 1)
                   if ch.get("rank", index) in (claim.get("citations") or [])
                   and quote in ch.get("text", "")]
        if len(matches) != 1:
            raise ValueError("引用标号不能唯一定位原文片段")
        chunk, locator = matches[0], "citation_rank"
    source_id, pdf_page = chunk.get("source_id"), chunk.get("pdf_page")
    source = sources.get(source_id)
    if (source is None or type(pdf_page) is not int or pdf_page <= 0
            or source_id not in pages or pdf_page > len(pages[source_id])):
        raise ValueError("指南或 PDF 页码缺失、非法")
    if chunk.get("document_sha256") != source.get("sha256"):
        raise ValueError("指南指纹不一致")
    page_text = pages[source_id][pdf_page - 1]
    chunk_text = chunk.get("text")
    chunk_start, chunk_end = chunk.get("start_char"), chunk.get("end_char")
    if (type(chunk_start) is not int or type(chunk_end) is not int
            or not 0 <= chunk_start < chunk_end <= len(page_text)
            or page_text[chunk_start:chunk_end] != chunk_text):
        raise ValueError("检索块与页原文不一致")
    start, end = verification.get("span_start"), verification.get("span_end")
    if (type(start) is not int or type(end) is not int
            or not 0 <= start < end <= len(chunk_text) or chunk_text[start:end] != quote):
        if locator != "citation_rank" or chunk_text.count(quote) != 1:
            raise ValueError("核验片段与字符偏移不一致")
        start = chunk_text.index(quote)
        end = start + len(quote)
    page_start, page_end = chunk_start + start, chunk_start + end
    if page_text[page_start:page_end] != quote:
        raise ValueError("原文片段不能在 PDF 页中精确定位")
    key = f"{source_id}:{pdf_page}"
    evidence = {
        "page_key": key, "source_id": source_id, "title": source["title"],
        "pdf_page": pdf_page, "printed_page": chunk.get("printed_page"),
        "quote": quote, "start": page_start, "end": page_end,
        "context_before": page_text[max(0, page_start - 85):page_start],
        "context_after": page_text[page_end:page_end + 85],
        "chunk_id": chunk["chunk_id"], "rank": chunk.get("rank", retrieved.index(chunk) + 1),
        "claim_id": claim["claim_id"], "citation_ranks": claim.get("citations") or [],
        "document_sha256": source["sha256"], "locator": locator,
    }
    page = {"source_id": source_id, "pdf_page": pdf_page,
            "printed_page": chunk.get("printed_page"), "title": source["title"], "text": page_text}
    return evidence, page


def build_data(c_records: list[dict], a_records: list[dict], bank: dict, pages: dict,
               run_id: str) -> dict:
    c_by_id, a_by_id = _index_records(c_records), _index_records(a_records)
    if set(c_by_id) != set(a_by_id):
        raise ValueError("A/C 题号集合不一致")
    questions = {question["id"]: question["question"] for question in bank["questions"]}
    sources = {source["id"]: source for source in bank["sources"]}
    result = {"schema_version": "final_v2_offline_source_demo", "run_id": run_id,
              "generated_at": datetime.now(timezone.utc).isoformat(),
              "sources": list(sources.values()), "pages": {}, "questions": []}
    counts = Counter()
    claim_count = 0
    for qid, record in c_by_id.items():
        if qid not in questions:
            raise ValueError(f"题号不在题库中：{qid}")
        action = (record.get("decision") or {}).get("action")
        if action not in ("answer", "abstain", "clarify"):
            raise ValueError(f"无合法作答状态：{qid}")
        counts[action] += 1
        row = {"id": qid, "question": questions[qid], "action": action,
               "sentences": [], "boundary_text": "", "non_answer_text": "",
               "a_answer": format_answer(a_by_id[qid]["answer"])}
        if action != "answer":
            row["non_answer_text"] = format_answer(record["answer"])
            result["questions"].append(row)
            continue
        claims = E.claims_in_answer(record)
        metrics = E.evidence_v2_point_metrics(record, True)
        if metrics["v2_status"] != "valid" or not claims:
            raise ValueError(f"作答题缺少有效 judge 或保留论断：{qid}")
        if E._judge_identity(record)["status"] != "independent":
            raise ValueError(f"judge 独立性未确认：{qid}")
        remainder = without_references(record["answer"])
        for claim in claims:
            evidence, page = locate_evidence(claim, record["retrieved"], sources, pages)
            result["pages"][evidence["page_key"]] = page
            claim_count += 1
            if claim["text"] not in remainder:
                raise ValueError(f"论断不能在原始回答中定位：{qid}/{claim['claim_id']}")
            remainder = remainder.replace(claim["text"], "", 1)
            for index, sentence in enumerate(sentence_units(claim["text"]), 1):
                row["sentences"].append({"id": f"{qid}:{claim['claim_id']}:{index}",
                                         "text": sentence, "claim_id": claim["claim_id"],
                                         "evidence": evidence})
        row["boundary_text"] = format_answer(remainder)
        result["questions"].append(row)
    result["metadata"] = {"question_count": len(result["questions"]),
                          "claim_count": claim_count,
                          "sentence_count": sum(len(row["sentences"]) for row in result["questions"]),
                          "source_count": len(sources), "page_count": len(result["pages"]),
                          "answer_count": counts["answer"], "abstain_count": counts["abstain"],
                          "clarify_count": counts["clarify"], "excluded_count": 0}
    return result


def render_html(data: dict, template: str) -> str:
    if template.count(PLACEHOLDER) != 1:
        raise ValueError("模板数据占位符必须唯一")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return template.replace(PLACEHOLDER, payload)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judged", required=True, help="完整 A/C_judged_v2.jsonl 的新版结果目录")
    parser.add_argument("--output", default="results/final/source_demo/index.html")
    args = parser.parse_args()
    judged, output = Path(args.judged), Path(args.output)
    judged = judged if judged.is_absolute() else ROOT / judged
    output = output if output.is_absolute() else ROOT / output
    if output.exists():
        parser.error("输出已存在，请选择新文件；不会覆盖实验或演示结果")
    try:
        expected = set(C.load_split()["splits"]["heldout"])
        c_records = list(E._load_run(judged / "C_judged_v2.jsonl", expected).values())
        a_records = list(E._load_run(judged / "A_judged_v2.jsonl", expected).values())
        if len(expected) != 55:
            raise ValueError("本演示要求完整55题 heldout")
        pages = json.loads(C.PAGES_PATH.read_text(encoding="utf-8"))["pages"]
        data = build_data(c_records, a_records, C.load_questions(), pages, judged.name)
        html = render_html(data, TEMPLATE.read_text(encoding="utf-8"))
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as handle:
            handle.write(html)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(f"离线来源演示：{output}")
    print(json.dumps(data["metadata"], ensure_ascii=False))


if __name__ == "__main__":
    main()
