# -*- coding: utf-8 -*-
"""Recompute the five final_v2 metrics from saved data only; no model calls.

python src/evaluate.py --runs A=runs/A.jsonl,C=runs/C.jsonl     --retrieval page,para --split heldout --output-dir results/new_run

The output directory must already exist; existing outputs are never overwritten. Evidence spans are used only for retrieval position recall.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

METRICS = ("span_recall@gen_k", "claim_support_v2", "citation_completeness",
           "error_rate_v2", "coverage_v2")
EVIDENCE_V2_STATUSES = ("valid", "invalid", "failed", "skipped", "missing")
EVIDENCE_V2_CATEGORIES = ("supported", "partial", "should_abstain")
CLAIM_VERDICTS = ("entailed", "contradicted", "insufficient")
COVERAGE_REQUIRED_TYPES = ("answerable", "partially_answerable", "partial")
QUESTION_TYPES = (*COVERAGE_REQUIRED_TYPES, "unanswerable", "ambiguous")
NOTES = {
    "span_recall@gen_k": "For each question and each span, the character proportion covered by the union of "
                         "top-gen_k retrieval intervals from the same source and page, weighted by the "
                         "question's total span length, then macro-averaged over all split questions. "
                         "Zero-span questions count 0 and stay in the denominator; the denominator definition "
                         "including zero-span questions is fixed, and all values are recomputed from this round's inputs. "
                         "Spans are used only for retrieval position recall, not for answer decisions.",
    "claim_support_v2": "(answered questions - answered questions without a confirmed supported claim) / answered questions; "
                        "includes only decision.action=answer, excludes abstention and clarification, null when there are no answered questions. "
                        "For each question, at least one actually kept claim judged entailed by a valid independent judge counts 1; "
                        "answered with no claims or with all claims unsupported counts 0, without computing within-question support ratios. "
                        "Per-question values for failed, invalid, skipped or missing audits stay null, do not count toward supported questions "
                        "but remain in the answered denominator; unconfirmed support is not the same as judged-unsupported and must be read "
                        "together with audit coverage and answer coverage.",
    "citation_completeness": "Among claims actually kept in the final answer, the proportion whose citation list is non-empty "
                             "and all of whose numbers are valid retrieval numbers, macro-averaged over questions; questions with no kept claims "
                             "are excluded, and dropped claims or sentence splitting are not used. "
                             "This checks only the existence of numbers, not citation semantic correctness.",
    "error_rate_v2": "Only on questions with decision.action=answer and a strictly valid judge, "
                     "the proportion with answer_acceptable=false; failed, invalid, skipped and missing are not filled with 0.",
    "coverage_v2": "Answered questions among should-answer questions / should-answer questions. Based on the fixed bank type: "
                   "answerable and partially_answerable (partial compatible) are included; unanswerable and ambiguous are excluded. "
                   "All three arms use the same should-answer set of the split, and the denominator is not adjusted by each arm's "
                   "judge category, audit status or answer result; only decision.action=answer among should-answer questions enters the numerator, "
                   "and a partial answer also counts; non-should-answer questions have per-question value null, zero should-answer questions gives null, "
                   "and wrong answers do not increase coverage.",
    "judge": "category, answer_acceptable and per-claim verdicts come from the independent judge; "
             "records declared valid must still pass full consistency checks of types, enums, unique IDs and actually kept claims. "
             "Independence is checked against the actual models in the log; same model or missing identity is explicitly flagged, "
             "and untested is not treated as correct.",
}


def _ratio(numerator: int | float, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _questions_for_split(split: str) -> dict[str, dict]:
    if split not in ("all", "dev", "heldout"):
        raise ValueError(f"未知 split：{split}")
    bank = C.load_questions()
    questions = bank.get("questions") if isinstance(bank, dict) else bank
    if not isinstance(questions, list) or not questions:
        raise ValueError("题库 questions 必须是非空数组")
    by_id = {}
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("题库题目必须是对象")
        qid = question.get("id")
        if not isinstance(qid, str) or not qid or qid in by_id:
            raise ValueError(f"题库题号缺失或重复：{qid}")
        by_id[qid] = question
    if split == "all":
        return by_id
    ids = C.load_split().get("splits", {}).get(split)
    if (not isinstance(ids, list) or not ids
            or any(not isinstance(qid, str) or qid not in by_id for qid in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError(f"split={split} 题号为空、重复或不在题库中")
    return {qid: by_id[qid] for qid in ids}


def _load_run(path: Path, expected: set[str]) -> dict[str, dict]:
    """Restrict to the split first, then check duplicates and gaps; never silently shrink the denominator."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"缺少输入文件：{path}")
    records = {}
    for record in C.read_jsonl(path):
        if not isinstance(record, dict) or not isinstance(record.get("question_id"), str):
            raise ValueError(f"输入记录必须含字符串 question_id：{path}")
        qid = record["question_id"]
        if qid not in expected:
            continue
        if qid in records:
            raise ValueError(f"split 内重复题号：{qid}（{path}）")
        records[qid] = record
    missing = sorted(expected - records.keys())
    if missing:
        raise ValueError(f"split 内缺失题号：{', '.join(missing)}（{path}）")
    return records


def _load_evidence_spans(expected: set[str]) -> dict[str, list[dict]]:
    path = C.D9 / "data" / "evidence_spans.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("questions"), dict):
        raise ValueError("evidence_spans.json 必须含 questions 对象")
    spans_by_id = {}
    for qid in expected:
        spans = data["questions"].get(qid, [])
        if not isinstance(spans, list):
            raise ValueError(f"{qid} 的证据跨度必须是数组")
        for span in spans:
            if (not isinstance(span, dict) or not isinstance(span.get("source_id"), str)
                    or not span["source_id"] or type(span.get("pdf_page")) is not int
                    or span["pdf_page"] <= 0 or type(span.get("start")) is not int
                    or type(span.get("end")) is not int
                    or not 0 <= span["start"] < span["end"]):
                raise ValueError(f"{qid} 的证据跨度来源、页码或半开区间非法")
        spans_by_id[qid] = spans
    return spans_by_id


def _union_len(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    intervals = sorted(intervals)
    start, end = intervals[0]
    total = 0
    for left, right in intervals[1:]:
        if left > end:
            total += end - start
            start, end = left, right
        else:
            end = max(end, right)
    return total + end - start


def span_recall(spans: list[dict], retrieved: list[dict], gen_k: int) -> dict:
    """Clip same-document, same-page intervals to each span first, then take the union so overlapping chunks are not counted twice."""
    if type(gen_k) is not int or gen_k <= 0:
        raise ValueError("gen_k 必须为正整数")
    if not isinstance(retrieved, list):
        raise ValueError("retrieved 必须是数组")
    by_page = defaultdict(list)
    for chunk in retrieved[:gen_k]:
        if (not isinstance(chunk, dict) or not isinstance(chunk.get("source_id"), str)
                or not chunk["source_id"] or type(chunk.get("pdf_page")) is not int
                or chunk["pdf_page"] <= 0 or type(chunk.get("start_char")) is not int
                or type(chunk.get("end_char")) is not int
                or not 0 <= chunk["start_char"] < chunk["end_char"]):
            raise ValueError("检索块来源、页码或半开区间非法")
        by_page[(chunk["source_id"], chunk["pdf_page"])].append(
            (chunk["start_char"], chunk["end_char"]))
    covered = total = 0
    for span in spans:
        total += span["end"] - span["start"]
        intervals = [(max(left, span["start"]), min(right, span["end"]))
                     for left, right in by_page[(span["source_id"], span["pdf_page"])]
                     if max(left, span["start"]) < min(right, span["end"])]
        covered += _union_len(intervals)
    return {"value": covered / total if total else 0.0,
            "numerator": covered, "denominator": total, "zero_spans": not spans}


def claims_in_answer(rec: dict) -> list[dict]:
    """Same norm substring rule as the judge; only the text actually kept in the final answer is considered."""
    answer = rec.get("answer")
    claims = rec.get("claims")
    if not isinstance(answer, str) or not isinstance(claims, list):
        raise ValueError("answer 必须是字符串且 claims 必须是数组")
    answer_norm = C.norm(answer)
    retained = []
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str):
            raise ValueError("claims 每项必须含字符串 text")
        text = C.norm(claim["text"])
        if text and text in answer_norm:
            retained.append(claim)
    return retained


def evidence_judgment_status(ej) -> str:
    if ej is None:
        return "missing"
    if not isinstance(ej, dict):
        return "invalid"
    status = ej.get("status")
    return status if status in EVIDENCE_V2_STATUSES else "invalid"


def _validated_judgment(rec: dict, claims: list[dict]) -> tuple[str, str | None]:
    ej = rec.get("evidence_judgment")
    status = evidence_judgment_status(ej)
    if status != "valid":
        return status, None
    if type(ej.get("answer_acceptable")) is not bool:
        return "invalid", "answer_acceptable_not_boolean"
    if ej.get("category") not in EVIDENCE_V2_CATEGORIES:
        return "invalid", "invalid_category"
    ids = [claim.get("claim_id") for claim in claims]
    if (any(not isinstance(cid, str) or not cid for cid in ids)
            or len(set(ids)) != len(ids)):
        return "invalid", "retained_claim_ids_invalid_or_duplicate"
    verdicts = ej.get("claim_verdicts")
    if not isinstance(verdicts, list):
        return "invalid", "claim_verdicts_not_list"
    verdict_ids = []
    for verdict in verdicts:
        if (not isinstance(verdict, dict) or not isinstance(verdict.get("claim_id"), str)
                or not verdict["claim_id"] or verdict.get("verdict") not in CLAIM_VERDICTS):
            return "invalid", "invalid_claim_verdict"
        verdict_ids.append(verdict["claim_id"])
    if len(set(verdict_ids)) != len(verdict_ids) or set(verdict_ids) != set(ids):
        return "invalid", "claim_verdict_ids_do_not_match_retained_claims"
    return "valid", None


def _judge_identity(rec: dict) -> dict:
    models = rec.get("models") or {}
    models = models if isinstance(models, dict) else {}
    ej = rec.get("evidence_judgment") or {}
    ej = ej if isinstance(ej, dict) else {}
    actual = ej.get("judge")
    actual = actual[4:] if isinstance(actual, str) and actual.startswith("llm:") else None
    declared = models.get("judge_v2") or models.get("judge")
    judge = actual or declared
    generator, verifier = models.get("generator"), models.get("verifier")
    conflict = bool(actual and declared and actual != declared)
    same = [role for role, model in (("generator", generator), ("verifier", verifier))
            if judge and model and judge == model]
    known = all(isinstance(model, str) and model.strip() for model in (judge, generator, verifier))
    status = "non_independent" if same else ("identity_mismatch" if conflict else
                                           ("independent" if known else "unknown"))
    return {"status": status, "judge": judge, "generator": generator,
            "verifier": verifier, "same_as_roles": same, "identity_mismatch": conflict}


def _citation_counts(claims: list[dict], retrieved: list[dict]) -> tuple[int, int]:
    valid_ranks = set()
    for index, chunk in enumerate(retrieved, 1):
        if not isinstance(chunk, dict):
            raise ValueError("检索块必须是对象")
        rank = chunk.get("rank", index)
        if type(rank) is int and 1 <= rank <= len(retrieved):
            valid_ranks.add(rank)
    cited = 0
    for claim in claims:
        citations = claim.get("citations")
        cited += bool(isinstance(citations, list) and citations
                      and all(type(rank) is int and rank in valid_ranks for rank in citations))
    return cited, len(claims)


def evidence_v2_point_metrics(rec: dict, answered: bool) -> dict:
    claims = claims_in_answer(rec)
    status, invalid_reason = _validated_judgment(rec, claims)
    ej = rec.get("evidence_judgment") if status == "valid" else {}
    verdicts = ej["claim_verdicts"] if status == "valid" else []
    entailed = sum(verdict["verdict"] == "entailed" for verdict in verdicts)
    acceptable = ej.get("answer_acceptable")
    return {"v2_status": status, "v2_invalid_reason": invalid_reason,
            "v2_category": ej.get("category"), "v2_acceptable": acceptable,
            "v2_error": float(not acceptable) if answered and status == "valid" else None,
            "v2_claim_support": float(entailed > 0) if answered and status == "valid" else None,
            "v2_claim_entailed": entailed if status == "valid" else None,
            "v2_claim_total": len(verdicts) if status == "valid" else None}


def _metric_details(values: list[float | None], total: int) -> dict:
    measured = [value for value in values if value is not None]
    return {"numerator": sum(measured), "denominator": len(measured),
            "excluded_questions": total - len(measured)}


def eval_retrieval(config: str, gen_k: int, split: str = "all") -> dict:
    if config not in ("page", "para"):
        raise ValueError("retrieval 配置只能是 page 或 para")
    questions = _questions_for_split(split)
    expected = set(questions)
    spans = _load_evidence_spans(expected)
    records = _load_run(C.RUNS / f"retrieval_{config}.jsonl", expected)
    per_question = {qid: span_recall(spans[qid], records[qid].get("retrieved"), gen_k)
                    for qid in questions}
    numerator = sum(row["value"] for row in per_question.values())
    return {"config": config, "split": split, "gen_k": gen_k, "questions": len(questions),
            "span_recall@gen_k": _ratio(numerator, len(questions)),
            "metric_details": {"span_recall@gen_k": {"numerator": numerator,
                               "denominator": len(questions), "excluded_questions": 0}},
            "zero_span_questions": sum(row["zero_spans"] for row in per_question.values()),
            "per_question": per_question, "note": NOTES["span_recall@gen_k"]}


def eval_runs(arms: dict[str, Path], cfg: dict, *, split: str = "all",
              baseline: str | None = None) -> dict:
    if not arms:
        raise ValueError("至少提供一个运行臂")
    gen_k = cfg.get("gen_k")
    if type(gen_k) is not int or gen_k <= 0:
        raise ValueError("config.json 的 gen_k 必须为正整数")
    questions = _questions_for_split(split)
    expected = set(questions)
    for qid, question in questions.items():
        if question.get("type") not in QUESTION_TYPES:
            raise ValueError(f"{qid} 的题库 type 缺失或非法，无法确定固定覆盖率分母")
    required_ids = {qid for qid, question in questions.items()
                    if question["type"] in COVERAGE_REQUIRED_TYPES}
    spans = _load_evidence_spans(expected)
    out = {"schema_version": "final_v2_five_metrics", "split": split, "gen_k": gen_k,
           "questions": len(questions), "arms": {}, "per_question": {}, "notes": dict(NOTES),
           "coverage_policy": {"basis": "question_type", "required_types": list(COVERAGE_REQUIRED_TYPES),
                               "required_question_ids": sorted(required_ids),
                               "required_questions": len(required_ids),
                               "excluded_questions": len(questions) - len(required_ids)}}
    if baseline is not None:
        out["notes"]["baseline"] = f"Compatible with --baseline={baseline}; this evaluation does not run bootstrap."
    for arm, path in arms.items():
        records = _load_run(path, expected)
        per_question = {}
        for qid, question in questions.items():
            record = records[qid]
            decision = record.get("decision")
            if not isinstance(decision, dict) or decision.get("action") not in ("answer", "abstain", "clarify"):
                raise ValueError(f"{arm}/{qid} 的 decision.action 缺失或非法")
            answered = decision["action"] == "answer"
            should_answer = qid in required_ids
            claims = claims_in_answer(record)
            retrieval = record.get("retrieved")
            recall = span_recall(spans[qid], retrieval, gen_k)
            cited, claim_count = _citation_counts(claims, retrieval)
            evidence = evidence_v2_point_metrics(record, answered)
            per_question[qid] = {
                "type": question["type"], "action": decision["action"], "should_answer": should_answer,
                "span_recall@gen_k": recall["value"],
                "claim_support_v2": evidence["v2_claim_support"],
                "citation_completeness": cited / claim_count if claim_count else None,
                "error_rate_v2": evidence["v2_error"],
                "coverage_v2": float(answered) if should_answer else None,
                "status": evidence["v2_status"], "invalid_reason": evidence["v2_invalid_reason"],
                "category": evidence["v2_category"], "answer_acceptable": evidence["v2_acceptable"],
                "retained_claim_ids": [claim.get("claim_id") for claim in claims],
                "judge_independence": _judge_identity(record),
                "claim_verdict_counts": {"entailed": evidence["v2_claim_entailed"],
                                         "total": evidence["v2_claim_total"]},
                "metric_details": {
                    "span_recall@gen_k": {"numerator": recall["numerator"], "denominator": recall["denominator"]},
                    "claim_support_v2": {"numerator": evidence["v2_claim_support"], "denominator": int(answered)},
                    "citation_completeness": {"numerator": cited, "denominator": claim_count},
                    "error_rate_v2": {"numerator": evidence["v2_error"],
                                      "denominator": int(evidence["v2_error"] is not None)},
                    "coverage_v2": {"numerator": int(answered) if should_answer else None,
                                    "denominator": int(should_answer)}},
                "zero_spans": recall["zero_spans"],
            }
        rows = list(per_question.values())
        details = {metric: _metric_details([row[metric] for row in rows], len(rows)) for metric in METRICS}
        answered_rows = [row for row in rows if row["action"] == "answer"]
        answered_count = len(answered_rows)
        supported_questions = sum(row["claim_support_v2"] == 1.0 for row in answered_rows)
        without_support_questions = answered_count - supported_questions
        measured_support = sum(row["status"] == "valid" and bool(row["retained_claim_ids"])
                               for row in answered_rows)
        details["claim_support_v2"] = {"numerator": answered_count - without_support_questions,
                                       "denominator": answered_count,
                                       "excluded_questions": len(rows) - answered_count}
        metrics = {metric: _ratio(detail["numerator"], detail["denominator"])
                   for metric, detail in details.items()}
        statuses = Counter(row["status"] for row in rows)
        categories = Counter(row["category"] for row in rows if row["status"] == "valid")
        valid_answered = sum(row["status"] == "valid" for row in answered_rows)
        independence = Counter(row["judge_independence"]["status"] for row in rows)
        acceptable_by_category = {}
        for category in EVIDENCE_V2_CATEGORIES:
            values = [int(row["answer_acceptable"]) for row in rows if row["category"] == category]
            acceptable_by_category[category] = {"numerator": sum(values), "denominator": len(values),
                                                "rate": _ratio(sum(values), len(values))}
        diagnostics = {
            "available": any(row["status"] != "missing" for row in rows),
            "status_counts": {status: statuses[status] for status in EVIDENCE_V2_STATUSES},
            "category_counts": {category: categories[category] for category in EVIDENCE_V2_CATEGORIES},
            "answer_acceptable_by_category": acceptable_by_category,
            "answer_acceptable_rate_by_category": {category: result["rate"]
                                                    for category, result in acceptable_by_category.items()},
            "answered_count": answered_count, "judged_answers": valid_answered,
            "unjudged_answers": answered_count - valid_answered,
            "judge_coverage_all": {"numerator": statuses["valid"], "denominator": len(rows),
                                   "rate": _ratio(statuses["valid"], len(rows))},
            "judge_coverage_among_answered": {"numerator": valid_answered, "denominator": answered_count,
                                              "rate": _ratio(valid_answered, answered_count)},
            "judge_v2_failure_rate": _ratio(len(rows) - statuses["valid"], len(rows)),
            "valid_without_claims": sum(row["status"] == "valid" and not row["retained_claim_ids"] for row in rows),
            "invalid_reason_counts": dict(Counter(row["invalid_reason"] for row in rows if row["invalid_reason"])),
            "judge_independence_counts": {status: independence[status] for status in
                                          ("independent", "non_independent", "identity_mismatch", "unknown")},
            "judge_independent": independence["independent"] == len(rows),
            "claim_support_v2": metrics["claim_support_v2"], "error_rate_v2": metrics["error_rate_v2"],
            "coverage_v2": metrics["coverage_v2"],
            "coverage_v2_required_questions": len(required_ids),
            "coverage_v2_answered_required_questions": int(details["coverage_v2"]["numerator"]),
            "coverage_v2_unanswered_required_question_ids": sorted(
                qid for qid in required_ids if per_question[qid]["action"] != "answer"),
            "coverage_v2_excluded_questions": len(rows) - len(required_ids),
            "coverage_v2_answered_excluded_question_ids": sorted(
                qid for qid in expected - required_ids if per_question[qid]["action"] == "answer"),
            # Keep only the new-caliber fields already in evidence_v2 to ease caller migration.
            "error_count_v2": int(details["error_rate_v2"]["numerator"]),
            "audited_answers_v2": valid_answered,
            "audit_coverage_among_answered_v2": _ratio(valid_answered, answered_count),
            "claim_support_v2_questions": details["claim_support_v2"]["denominator"],
            "claim_support_v2_supported_questions": supported_questions,
            "claim_support_v2_without_support_questions": without_support_questions,
            "claim_support_v2_valid_without_support_questions": sum(row["claim_support_v2"] == 0.0 for row in rows),
            "claim_support_v2_measured_questions": measured_support,
            "claim_support_v2_unjudged_questions": answered_count - valid_answered,
            "claim_support_v2_excluded_questions": len(rows) - answered_count,
        }
        out["arms"][arm] = {"records": len(rows), **metrics, "metric_details": details,
                            "zero_span_questions": sum(row["zero_spans"] for row in rows),
                            "evidence_v2": diagnostics}
        out["per_question"][arm] = per_question
    return out


def _fmt(value) -> str:
    return "—" if value is None else f"{value:.4f}"


def runs_report(res: dict) -> str:
    lines = ["# final_v2 Five-Metric Report\n\n",
             f"split={res['split']}; questions={res['questions']}; gen_k={res['gen_k']}.\n\n",
             "| Arm | " + " | ".join(METRICS) + " |\n",
             "| --- | " + " | ".join("---" for _ in METRICS) + " |\n"]
    for arm, metrics in res["arms"].items():
        lines.append(f"| {arm} | " + " | ".join(_fmt(metrics[metric]) for metric in METRICS) + " |\n")
    lines.append("\n## Numerators, Denominators and Independent Judge Coverage Diagnostics\n\n"
                 "claim_support_v2 = (answered questions − answered questions without a confirmed supported claim) / answered questions; "
                 "the denominator is each arm's actual count of decision.action=answer, with abstention and clarification excluded, "
                 "and null when there are zero answered. For each answered question, at least one kept claim judged entailed by a valid judge counts 1; "
                 "no claims or all claims unsupported counts 0, without averaging within-question support ratios. "
                 "Answered questions without a valid audit do not count toward supported questions but remain in the answered denominator; "
                 "their per-question value stays null with failure diagnostics and is not the same as judged-unsupported. "
                 "Per-question character/claim counts are in the JSON.\n")
    lines.append("\ncoverage_v2 = answered questions among should-answer questions / should-answer questions. "
                 "The common answerable set is defined by the fixed bank type=answerable or partially_answerable (with partial as compatibility), "
                 "and the denominator is not changed by each arm's judge category or audit status; only action=answer within this set enters the numerator, "
                 "unanswerable/ambiguous are excluded, and zero should-answer questions gives null. "
                 "Answers on non-should-answer questions do not increase coverage; the overall answered count is listed separately as a diagnostic "
                 "and is not this coverage.\n")
    for arm, metrics in res["arms"].items():
        diagnostic = metrics["evidence_v2"]
        lines.append(f"\n### {arm}\n\n| Metric | Numerator | Denominator | Excluded questions |\n| --- | --- | --- | --- |\n")
        for metric in METRICS:
            detail = metrics["metric_details"][metric]
            lines.append(f"| {metric} | {detail['numerator']:.4f} | {detail['denominator']} | "
                         f"{detail['excluded_questions']} |\n")
        lines.append(f"\nZero-span questions: {metrics['zero_span_questions']} (counted as 0 and included in the recall denominator).\n\n")
        lines.append(f"- judge status: {json.dumps(diagnostic['status_counts'], ensure_ascii=False)}\n")
        lines.append(f"- category: {json.dumps(diagnostic['category_counts'], ensure_ascii=False)}\n")
        for label, key in (("Judge coverage over all questions", "judge_coverage_all"),
                           ("Judge coverage over answered questions", "judge_coverage_among_answered")):
            value = diagnostic[key]
            lines.append(f"- {label}: {value['numerator']}/{value['denominator']} ({_fmt(value['rate'])}).\n")
        lines.append(f"- Overall answered count: {diagnostic['answered_count']} (action=answer across the whole split); "
                     f"should-answer questions: {diagnostic['coverage_v2_required_questions']}; "
                     f"should-answer questions answered: {diagnostic['coverage_v2_answered_required_questions']}; "
                     f"non-should-answer questions excluded: {diagnostic['coverage_v2_excluded_questions']}.\n")
        lines.append(f"- Should-answer but unanswered: {json.dumps(diagnostic['coverage_v2_unanswered_required_question_ids'], ensure_ascii=False)}; "
                     f"non-should-answer but answered: {json.dumps(diagnostic['coverage_v2_answered_excluded_question_ids'], ensure_ascii=False)}"
                     " (not counted in the coverage numerator; question type alone does not decide the answer is wrong).\n")
        lines.append(f"- Valid but claim-less questions: {diagnostic['valid_without_claims']}; "
                     f"answered questions without a valid audit: {diagnostic['unjudged_answers']}.\n")
        lines.append(f"- Answered questions with a supported claim: {diagnostic['claim_support_v2_supported_questions']}; "
                     f"answered questions without a confirmed supported claim: {diagnostic['claim_support_v2_without_support_questions']}; "
                     f"answered denominator: {diagnostic['claim_support_v2_questions']}; "
                     f"abstention/clarification excluded: {diagnostic['claim_support_v2_excluded_questions']}.\n")
        lines.append(f"- Answered questions valid and with claims: {diagnostic['claim_support_v2_measured_questions']}; "
                     f"answered questions without a valid audit: {diagnostic['claim_support_v2_unjudged_questions']}"
                     " (the audit gap among unconfirmed-support questions is not judged-unsupported).\n")
        lines.append(f"- Model independence: {json.dumps(diagnostic['judge_independence_counts'], ensure_ascii=False)}.\n")
        if not diagnostic["judge_independent"]:
            lines.append("- Warning: this arm has same-model, mismatched-model-identity or missing-model cases, so full independence of judgments cannot be claimed.\n")
        lines.append("\n| category | Acceptable answers | Valid decisions | Acceptability rate |\n| --- | --- | --- | --- |\n")
        for category, value in diagnostic["answer_acceptable_by_category"].items():
            lines.append(f"| {category} | {value['numerator']} | {value['denominator']} | {_fmt(value['rate'])} |\n")
    if res.get("retrieval_at_genk"):
        lines.append("\n## Retrieval Configuration Recall Diagnostics\n\n| Config | span_recall@gen_k | Questions | Zero-span questions |\n"
                     "| --- | --- | --- | --- |\n")
        for config, result in res["retrieval_at_genk"].items():
            lines.append(f"| {config} | {_fmt(result['span_recall@gen_k'])} | {result['questions']} | "
                         f"{result['zero_span_questions']} |\n")
    lines.append("\n## Definitions\n\n")
    for name, note in res["notes"].items():
        lines.append(f"- {name}: {note}\n")
    return "".join(lines)

def _parse_arms(text: str) -> dict[str, Path]:
    arms = {}
    for entry in text.split(","):
        name, separator, path = entry.partition("=")
        name, path = name.strip(), path.strip()
        if not separator or not name or not path or name in arms:
            raise ValueError("--runs 必须是唯一臂名=路径，以逗号分隔，如 A=path,C=path")
        if any(char in name for char in "|\n\r"):
            raise ValueError("运行臂名不得含表格分隔符或换行")
        arms[name] = Path(path)
    return arms


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", default="", help="A=path,C=path，以逗号分隔")
    ap.add_argument("--retrieval", default="", help="page,para，以逗号分隔")
    ap.add_argument("--split", default="all", choices=("all", "dev", "heldout"))
    ap.add_argument("--baseline", default=None, help="仅兼容记录基线名称，不执行 bootstrap")
    ap.add_argument("--output-dir", type=Path, default=C.D9 / "results", help="已存在的新输出目录，拒绝覆盖")
    args = ap.parse_args()
    if not args.runs and not args.retrieval:
        ap.error("必须提供 --runs 或 --retrieval")
    if not args.output_dir.is_dir():
        ap.error("--output-dir 必须是已存在的目录")
    targets = (["run_metrics.json", "report_runs.md"] if args.runs else [])
    if args.retrieval:
        targets.append("retrieval_metrics.json")
    if any((args.output_dir / name).exists() for name in targets):
        ap.error("输出文件已存在；请使用新的 --output-dir，避免覆盖已有结果")
    try:
        cfg = C.load_config()
        retrieval = {}
        if args.retrieval:
            configs = [config.strip() for config in args.retrieval.split(",")]
            if len(set(configs)) != len(configs):
                raise ValueError("--retrieval 不得重复配置")
            retrieval = {config: eval_retrieval(config, cfg.get("gen_k"), args.split) for config in configs}
        result = eval_runs(_parse_arms(args.runs), cfg, split=args.split, baseline=args.baseline) if args.runs else None
        # Only link retrieval computations of this run and the same split; never read other statistics files in the directory.
        if result is not None and retrieval:
            result["retrieval_at_genk"] = retrieval
        payloads = {}
        if retrieval:
            payloads["retrieval_metrics.json"] = json.dumps(retrieval, ensure_ascii=False, indent=2) + "\n"
        if result is not None:
            payloads["run_metrics.json"] = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
            payloads["report_runs.md"] = runs_report(result)
        for name, content in payloads.items():
            with (args.output_dir / name).open("x", encoding="utf-8") as output:
                output.write(content)
    except (ValueError, OSError, TypeError) as exc:
        ap.error(str(exc))
    print(f"已写入 {args.output_dir}：{', '.join(payloads)}")


if __name__ == "__main__":
    main()
