# -*- coding: utf-8 -*-
"""Pure-synthetic, model-free regression for the five final_v2 metrics."""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import common as C
import evaluate as E


def chunk(start=0, end=10, page=1, source="s", rank=1):
    return {"source_id": source, "pdf_page": page, "start_char": start,
            "end_char": end, "rank": rank}


def claim(cid, text, citations=None):
    return {"claim_id": cid, "text": text, "citations": citations or []}


def judgment(verdicts=(), *, acceptable=True, category="supported", status="valid"):
    return {"status": status, "category": category, "answer_acceptable": acceptable,
            "claim_verdicts": [{"claim_id": cid, "verdict": verdict} for cid, verdict in verdicts],
            "judge": "llm:j", "reason": "合成判定"}


def record(qid, claims=None, *, action="answer", audit=None, retrieved=None, answer=None):
    claims = claims or []
    row = {"question_id": qid, "claims": claims,
           "answer": answer if answer is not None else "".join(item["text"] for item in claims) or "资料不足。",
           "retrieved": retrieved if retrieved is not None else [chunk()],
           "decision": {"action": action}, "models": {"generator": "g", "verifier": "v", "judge_v2": "j"}}
    if audit is not None:
        row["evidence_judgment"] = audit
    return row


class SpanRecallTest(unittest.TestCase):
    def test_union_is_weighted_by_span_length_and_separates_pages_and_sources(self):
        spans = [{"source_id": "s", "pdf_page": 1, "start": 0, "end": 10},
                 {"source_id": "s", "pdf_page": 2, "start": 0, "end": 30}]
        retrieved = [chunk(0, 8), chunk(4, 8, rank=2), chunk(0, 15, page=2, rank=3),
                     chunk(0, 30, page=2, source="other", rank=4), chunk(0, 30, page=3, rank=5)]
        result = E.span_recall(spans, retrieved, 5)
        self.assertEqual(result["numerator"], 23)
        self.assertEqual(result["denominator"], 40)
        self.assertEqual(result["value"], 0.575)

    def test_top_k_and_half_open_intervals(self):
        spans = [{"source_id": "s", "pdf_page": 1, "start": 5, "end": 15}]
        retrieved = [chunk(0, 5), chunk(5, 15, rank=2)]
        self.assertEqual(E.span_recall(spans, retrieved, 1)["value"], 0)
        self.assertEqual(E.span_recall(spans, retrieved, 2)["value"], 1)

    def test_zero_spans_count_as_zero(self):
        self.assertEqual(E.span_recall([], [], 16),
                         {"value": 0.0, "numerator": 0, "denominator": 0, "zero_spans": True})

    def test_bad_k_and_chunk_are_rejected(self):
        for k in (0, -1, True, None):
            with self.subTest(k=k), self.assertRaises(ValueError):
                E.span_recall([], [], k)
        for bad in (None, [chunk(3, 3)], [chunk(page=True)], [chunk(start=-1)], ["chunk"]):
            with self.subTest(retrieved=bad), self.assertRaises(ValueError):
                E.span_recall([], bad, 1)


class JudgeValidationTest(unittest.TestCase):
    def setUp(self):
        self.row = record("Q001", [claim("c1", "甲建议。", [1]), claim("c2", "乙建议。")],
                          audit=judgment([("c1", "entailed"), ("c2", "insufficient")]))

    def test_only_norm_substrings_in_final_answer_are_retained(self):
        self.row["claims"].append(claim("deleted", "删除的建议。", [1]))
        self.row["answer"] = "甲 建议。\n乙建议。"
        self.assertEqual([item["claim_id"] for item in E.claims_in_answer(self.row)], ["c1", "c2"])
        metric = E.evidence_v2_point_metrics(self.row, True)
        self.assertEqual(metric["v2_status"], "valid")
        self.assertEqual(metric["v2_claim_support"], 1.0)

    def test_valid_requires_exact_boolean_category_list_and_claim_ids(self):
        cases = [
            ("answer_acceptable", 0), ("answer_acceptable", 1), ("answer_acceptable", "false"),
            ("category", "unknown"), ("category", None), ("category", []),
            ("claim_verdicts", None), ("claim_verdicts", {}), ("claim_verdicts", []),
            ("claim_verdicts", [{"claim_id": "c1", "verdict": "entailed"}]),
            ("claim_verdicts", [{"claim_id": "c1", "verdict": "entailed"}] * 2),
            ("claim_verdicts", [{"claim_id": "unknown", "verdict": "entailed"},
                                {"claim_id": "c2", "verdict": "entailed"}]),
            ("claim_verdicts", [{"claim_id": "c1", "verdict": "supported"},
                                {"claim_id": "c2", "verdict": "entailed"}]),
            ("claim_verdicts", ["invalid"]),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                row = copy.deepcopy(self.row)
                row["evidence_judgment"][field] = value
                metric = E.evidence_v2_point_metrics(row, True)
                self.assertEqual(metric["v2_status"], "invalid")
                self.assertIsNone(metric["v2_error"])
                self.assertIsNone(metric["v2_claim_support"])
                self.assertIsNone(metric["v2_category"])

    def test_removed_claim_verdict_makes_judgment_invalid(self):
        self.row["answer"] = "甲建议。"
        self.assertEqual(E.evidence_v2_point_metrics(self.row, True)["v2_status"], "invalid")

    def test_bad_actual_claim_ids_make_judgment_invalid(self):
        for bad_id in (None, "", [], True, "c1"):
            with self.subTest(bad_id=bad_id):
                row = copy.deepcopy(self.row)
                row["claims"][1]["claim_id"] = bad_id
                self.assertEqual(E.evidence_v2_point_metrics(row, True)["v2_status"], "invalid")

    def test_verdict_order_is_not_claim_order_requirement(self):
        self.row["evidence_judgment"]["claim_verdicts"].reverse()
        self.assertEqual(E.evidence_v2_point_metrics(self.row, True)["v2_status"], "valid")

    def test_non_valid_status_never_becomes_zero_error(self):
        for status in ("failed", "invalid", "skipped", "missing", "unknown", True):
            with self.subTest(status=status):
                row = copy.deepcopy(self.row)
                row["evidence_judgment"]["status"] = status
                metric = E.evidence_v2_point_metrics(row, True)
                self.assertIsNone(metric["v2_error"])
                self.assertIsNone(metric["v2_claim_support"])
        for value in (None, [], "bad"):
            row = copy.deepcopy(self.row)
            row["evidence_judgment"] = value
            self.assertIsNone(E.evidence_v2_point_metrics(row, True)["v2_error"])

    def test_unanswered_without_claims_is_excluded_from_claim_support(self):
        row = record("Q001", action="abstain", audit=judgment(category="should_abstain"))
        metric = E.evidence_v2_point_metrics(row, False)
        self.assertEqual(metric["v2_status"], "valid")
        self.assertIsNone(metric["v2_claim_support"])
        self.assertIsNone(metric["v2_error"])
        self.assertEqual(metric["v2_claim_total"], 0)

    def test_answered_without_claims_has_zero_claim_support(self):
        row = record("Q001", audit=judgment(category="should_abstain"))
        metric = E.evidence_v2_point_metrics(row, True)
        self.assertEqual(metric["v2_status"], "valid")
        self.assertEqual(metric["v2_claim_support"], 0.0)
        self.assertEqual(metric["v2_claim_total"], 0)

    def test_unanswered_with_supported_claims_is_still_excluded(self):
        for action in ("abstain", "clarify"):
            with self.subTest(action=action):
                row = copy.deepcopy(self.row)
                row["decision"]["action"] = action
                metric = E.evidence_v2_point_metrics(row, False)
                self.assertEqual(metric["v2_status"], "valid")
                self.assertIsNone(metric["v2_claim_support"])

    def test_error_only_for_answer_action_and_valid_judge(self):
        self.row["evidence_judgment"]["answer_acceptable"] = False
        self.assertEqual(E.evidence_v2_point_metrics(self.row, True)["v2_error"], 1)
        self.assertIsNone(E.evidence_v2_point_metrics(self.row, False)["v2_error"])

    def test_citations_need_nonempty_all_valid_integer_numbers(self):
        values = [[], [1], [0], [2], [True], ["1"], [1, 99], None, "1"]
        claims = [{"citations": values} for values in values]
        self.assertEqual(E._citation_counts(claims, [chunk()]), (1, len(claims)))
        self.assertEqual(E._citation_counts([{"citations": [1]}], []), (0, 1))

    def test_logged_actual_model_is_checked_and_conflicts_are_flagged(self):
        self.assertEqual(E._judge_identity(self.row)["status"], "independent")
        same = copy.deepcopy(self.row)
        same["evidence_judgment"]["judge"] = "llm:v"
        self.assertEqual(E._judge_identity(same)["status"], "non_independent")
        self.assertEqual(E._judge_identity(same)["same_as_roles"], ["verifier"])
        conflict = copy.deepcopy(self.row)
        conflict["evidence_judgment"]["judge"] = "llm:other_judge"
        self.assertEqual(E._judge_identity(conflict)["status"], "identity_mismatch")
        missing = copy.deepcopy(self.row)
        missing["models"] = {}
        self.assertEqual(E._judge_identity(missing)["status"], "unknown")


class FiveMetricsIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.runs = self.root / "runs"
        self.output = self.root / "results"
        for directory in (self.data, self.runs, self.output):
            directory.mkdir()
        self.bank = {"questions": [{"id": f"Q{i:03}", "question": "合成问题", "type": kind}
                                   for i, kind in enumerate(("answerable", "partial", "unanswerable",
                                                             "unanswerable", "ambiguous", "answerable"), 1)],
                     "sources": [{"source_id": "s"}]}
        self.split = {"splits": {"dev": ["Q001", "Q002", "Q003"], "heldout": ["Q004", "Q005", "Q006"]}}
        self.spans = {"questions": {
            "Q001": [{"source_id": "s", "pdf_page": 1, "start": 0, "end": 10},
                     {"source_id": "s", "pdf_page": 2, "start": 0, "end": 30}],
            "Q002": [{"source_id": "s", "pdf_page": 1, "start": 0, "end": 10}],
            "Q003": [], "Q004": [{"source_id": "s", "pdf_page": 2, "start": 0, "end": 10}],
            "Q005": [], "Q006": [{"source_id": "s", "pdf_page": 1, "start": 0, "end": 10}]}}
        (self.data / "evidence_spans.json").write_text(json.dumps(self.spans), encoding="utf-8")
        self.rows = [
            record("Q001", [claim("c1", "甲建议。", [1]), claim("c2", "乙建议。")],
                   audit=judgment([("c1", "entailed"), ("c2", "contradicted")], acceptable=False),
                   retrieved=[chunk(0, 8), chunk(4, 8, rank=2), chunk(0, 15, page=2, rank=3)]),
            record("Q002", [claim("c1", "丙建议。", [1]), claim("c2", "丁建议。", [1]),
                            claim("c3", "戊建议。", [1])],
                   audit=judgment([("c1", "entailed"), ("c2", "entailed"), ("c3", "entailed")])),
            record("Q003", action="abstain", audit=judgment(category="should_abstain")),
            record("Q004", [claim("c1", "己建议。", [1])], audit=judgment(status="failed")),
            record("Q005", action="clarify"),
            record("Q006", [claim("c1", "庚建议。", [1, 99])],
                   audit=judgment([("c1", "entailed")], acceptable=0), retrieved=[chunk(0, 5)]),
        ]
        self.rows[0]["claims"].append(claim("deleted", "已删除论断。", [1]))
        self.run = self.runs / "A.jsonl"
        self.write_rows(self.run, self.rows)
        for config in ("page", "para"):
            self.write_rows(self.runs / f"retrieval_{config}.jsonl", self.rows)
        patches = [patch.object(C, "D9", self.root), patch.object(C, "RUNS", self.runs),
                   patch.object(C, "load_questions", return_value=self.bank, create=True),
                   patch.object(C, "load_split", return_value=self.split),
                   patch.object(C, "load_config", return_value={"gen_k": 16})]
        for context in patches:
            context.start()
            self.addCleanup(context.stop)

    @staticmethod
    def write_rows(path, rows):
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    def evaluate(self, split="all"):
        return E.eval_runs({"A": self.run}, {"gen_k": 16}, split=split)

    def cli(self, *args):
        argv = ["evaluate", "--output-dir", str(self.output), *args]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            E.main()

    def test_exact_five_metrics_and_answered_count_denominator(self):
        result = self.evaluate()
        arm = result["arms"]["A"]
        self.assertEqual({key for key in arm if key in E.METRICS}, set(E.METRICS))
        self.assertEqual(arm["span_recall@gen_k"], 0.3458)
        self.assertEqual(arm["claim_support_v2"], 0.5)
        self.assertEqual(arm["citation_completeness"], 0.625)
        self.assertEqual(arm["error_rate_v2"], 0.5)
        self.assertEqual(arm["coverage_v2"], 1.0)
        self.assertEqual(arm["metric_details"]["claim_support_v2"],
                         {"numerator": 2, "denominator": 4, "excluded_questions": 2})
        self.assertEqual(arm["metric_details"]["error_rate_v2"]["denominator"], 2)
        self.assertEqual(arm["metric_details"]["coverage_v2"],
                         {"numerator": 3.0, "denominator": 3, "excluded_questions": 3})
        self.assertEqual(result["coverage_policy"]["required_question_ids"], ["Q001", "Q002", "Q006"])
        self.assertEqual(result["coverage_policy"]["required_questions"], 3)
        row = result["per_question"]["A"]["Q001"]
        self.assertEqual(row["retained_claim_ids"], ["c1", "c2"])
        self.assertEqual(row["claim_support_v2"], 1.0)
        self.assertEqual(row["metric_details"]["claim_support_v2"], {"numerator": 1.0, "denominator": 1})
        self.assertEqual(row["claim_verdict_counts"], {"entailed": 1, "total": 2})
        self.assertEqual(arm["evidence_v2"]["claim_support_v2_without_support_questions"], 2)
        for qid in ("Q003", "Q005"):
            self.assertIsNone(result["per_question"]["A"][qid]["claim_support_v2"])
            self.assertEqual(result["per_question"]["A"][qid]["metric_details"]["claim_support_v2"],
                             {"numerator": None, "denominator": 0})

    def test_judge_coverage_status_category_and_acceptability_diagnostics(self):
        diagnostic = self.evaluate()["arms"]["A"]["evidence_v2"]
        self.assertEqual(diagnostic["status_counts"],
                         {"valid": 3, "invalid": 1, "failed": 1, "skipped": 0, "missing": 1})
        self.assertEqual(diagnostic["judge_coverage_all"], {"numerator": 3, "denominator": 6, "rate": 0.5})
        self.assertEqual(diagnostic["judge_coverage_among_answered"],
                         {"numerator": 2, "denominator": 4, "rate": 0.5})
        self.assertEqual(diagnostic["valid_without_claims"], 1)
        self.assertEqual(diagnostic["error_count_v2"], 1)
        self.assertEqual(diagnostic["audited_answers_v2"], 2)
        self.assertEqual(diagnostic["audit_coverage_among_answered_v2"], 0.5)
        self.assertEqual(diagnostic["claim_support_v2_questions"], 4)
        self.assertEqual(diagnostic["claim_support_v2_measured_questions"], 2)
        self.assertEqual(diagnostic["claim_support_v2_unjudged_questions"], 2)
        self.assertEqual(diagnostic["claim_support_v2_excluded_questions"], 2)
        self.assertEqual(diagnostic["category_counts"], {"supported": 2, "partial": 0, "should_abstain": 1})
        self.assertEqual(diagnostic["answer_acceptable_by_category"]["supported"],
                         {"numerator": 1, "denominator": 2, "rate": 0.5})

    def test_split_denominators_include_zero_span_questions(self):
        result = self.evaluate("dev")["arms"]["A"]
        self.assertEqual(result["span_recall@gen_k"], 0.525)
        self.assertEqual(result["zero_span_questions"], 1)
        self.assertEqual(result["coverage_v2"], 1.0)
        self.assertEqual(result["metric_details"]["coverage_v2"],
                         {"numerator": 2.0, "denominator": 2, "excluded_questions": 1})
        retrieval = E.eval_retrieval("page", 16, "dev")
        self.assertEqual(retrieval["span_recall@gen_k"], 0.525)
        self.assertEqual(retrieval["metric_details"]["span_recall@gen_k"]["denominator"], 3)
        self.assertIn("Zero-span questions", retrieval["note"])
        self.assertNotIn("0.8344", retrieval["note"])
        heldout = self.evaluate("heldout")["arms"]["A"]
        self.assertIsNone(heldout["error_rate_v2"])
        self.assertEqual(heldout["claim_support_v2"], 0.0)
        self.assertEqual(heldout["metric_details"]["claim_support_v2"],
                         {"numerator": 0, "denominator": 2, "excluded_questions": 1})
        self.assertEqual(heldout["evidence_v2"]["claim_support_v2_unjudged_questions"], 2)
        self.assertEqual(heldout["coverage_v2"], 1.0)
        self.assertEqual(heldout["metric_details"]["coverage_v2"],
                         {"numerator": 1.0, "denominator": 1, "excluded_questions": 2})

    def test_all_three_arms_use_their_actual_answered_denominator(self):
        ids = [f"Q{i:03}" for i in range(1, 56)]
        self.bank["questions"] = [{"id": qid, "question": "合成问题", "type": "answerable"}
                                  for qid in ids]
        self.split["splits"]["heldout"] = ids
        rows = [record(qid, action="abstain", audit=judgment(category="should_abstain"))
                for qid in ids]
        rows[0] = record(ids[0], [claim("c1", "甲建议。", [1]), claim("c2", "乙建议。", [1]),
                                 claim("c3", "丙建议。", [1])],
                         audit=judgment([("c1", "entailed"), ("c2", "contradicted"), ("c3", "insufficient")]))
        rows[1] = record(ids[1], [claim("c1", "乙建议。", [1])],
                         audit=judgment(status="failed"))
        rows[2] = record(ids[2], action="clarify")
        rows[-1] = record(ids[-1], [claim("c1", "无支持建议。", [1])],
                          audit=judgment([("c1", "insufficient")], acceptable=False))
        paths = {}
        for arm, offset in (("A", 0), ("B", 3), ("C", 6)):
            arm_rows = copy.deepcopy(rows)
            for index in range(3, 3 + offset):
                arm_rows[index] = record(ids[index], [claim("c1", "支持建议。", [1])],
                                         audit=judgment([("c1", "entailed")]))
            paths[arm] = self.runs / f"{arm}.jsonl"
            self.write_rows(paths[arm], arm_rows)
        result = E.eval_runs(paths, {"gen_k": 16}, split="heldout")
        for arm, numerator in (("A", 1), ("B", 4), ("C", 7)):
            with self.subTest(arm=arm):
                metric = result["arms"][arm]
                answered = numerator + 2
                self.assertEqual(metric["metric_details"]["claim_support_v2"],
                                 {"numerator": numerator, "denominator": answered,
                                  "excluded_questions": 55 - answered})
                self.assertEqual(metric["claim_support_v2"], round(numerator / answered, 4))
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_questions"], answered)
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_supported_questions"], numerator)
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_without_support_questions"], 2)
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_valid_without_support_questions"], 1)
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_measured_questions"], numerator + 1)
                self.assertEqual(metric["evidence_v2"]["claim_support_v2_unjudged_questions"], 1)
                self.assertEqual(result["per_question"][arm][ids[0]]["claim_support_v2"], 1.0)
                self.assertEqual(result["per_question"][arm][ids[-1]]["claim_support_v2"], 0.0)
                self.assertIsNone(result["per_question"][arm][ids[1]]["claim_support_v2"])
                self.assertIsNone(result["per_question"][arm][ids[1]]["error_rate_v2"])
                self.assertEqual(metric["metric_details"]["error_rate_v2"]["denominator"], numerator + 1)
        self.assertIn("the denominator is each arm's actual count of decision.action=answer", E.runs_report(result))
        self.assertIn("(answered questions − answered questions without a confirmed supported claim)", E.runs_report(result))

    def test_zero_answered_questions_return_null_support(self):
        for row in self.rows:
            row["decision"]["action"] = "abstain"
        self.write_rows(self.run, self.rows)
        result = self.evaluate()
        arm = result["arms"]["A"]
        self.assertIsNone(arm["claim_support_v2"])
        self.assertEqual(arm["metric_details"]["claim_support_v2"],
                         {"numerator": 0, "denominator": 0, "excluded_questions": 6})
        self.assertEqual(arm["evidence_v2"]["claim_support_v2_without_support_questions"], 0)
        self.assertEqual(arm["evidence_v2"]["claim_support_v2_unjudged_questions"], 0)
        self.assertEqual(arm["coverage_v2"], 0)
        self.assertTrue(all(row["claim_support_v2"] is None
                            for row in result["per_question"]["A"].values()))

    def test_supported_claims_in_unanswered_questions_never_enter_numerator(self):
        self.rows[0]["decision"]["action"] = "abstain"
        self.rows[1]["decision"]["action"] = "clarify"
        self.write_rows(self.run, self.rows)
        arm = self.evaluate()["arms"]["A"]
        self.assertEqual(arm["claim_support_v2"], 0)
        self.assertEqual(arm["metric_details"]["claim_support_v2"],
                         {"numerator": 0, "denominator": 2, "excluded_questions": 4})
        self.assertEqual(arm["evidence_v2"]["claim_support_v2_unjudged_questions"], 2)

    def test_coverage_counts_only_answers_to_required_questions(self):
        self.rows[0]["decision"]["action"] = "abstain"
        self.rows[1]["decision"]["action"] = "clarify"
        self.rows[2]["decision"]["action"] = "answer"
        self.rows[4]["decision"]["action"] = "answer"
        self.write_rows(self.run, self.rows)
        result = self.evaluate()
        arm = result["arms"]["A"]
        self.assertEqual(arm["coverage_v2"], 0.3333)
        self.assertEqual(arm["metric_details"]["coverage_v2"],
                         {"numerator": 1.0, "denominator": 3, "excluded_questions": 3})
        diagnostic = arm["evidence_v2"]
        self.assertEqual(diagnostic["answered_count"], 4)
        self.assertEqual(diagnostic["coverage_v2_required_questions"], 3)
        self.assertEqual(diagnostic["coverage_v2_answered_required_questions"], 1)
        self.assertEqual(diagnostic["coverage_v2_unanswered_required_question_ids"], ["Q001", "Q002"])
        self.assertEqual(diagnostic["coverage_v2_answered_excluded_question_ids"], ["Q003", "Q004", "Q005"])
        for qid in ("Q001", "Q002"):
            row = result["per_question"]["A"][qid]
            self.assertTrue(row["should_answer"])
            self.assertEqual(row["coverage_v2"], 0.0)
            self.assertEqual(row["metric_details"]["coverage_v2"], {"numerator": 0, "denominator": 1})
        for qid in ("Q003", "Q004", "Q005"):
            row = result["per_question"]["A"][qid]
            self.assertFalse(row["should_answer"])
            self.assertIsNone(row["coverage_v2"])
            self.assertEqual(row["metric_details"]["coverage_v2"], {"numerator": None, "denominator": 0})
        self.assertIn("answered questions among should-answer questions / should-answer questions", E.runs_report(result))

    def test_partially_answerable_and_partial_alias_are_both_required(self):
        self.bank["questions"][1]["type"] = "partially_answerable"
        self.bank["questions"][5]["type"] = "partial"
        result = self.evaluate()
        self.assertEqual(result["coverage_policy"]["required_question_ids"], ["Q001", "Q002", "Q006"])
        self.assertEqual(result["arms"]["A"]["coverage_v2"], 1.0)

    def test_zero_required_questions_return_null_even_if_all_answered(self):
        for question in self.bank["questions"]:
            question["type"] = "unanswerable"
        for row in self.rows:
            row["decision"]["action"] = "answer"
        self.write_rows(self.run, self.rows)
        result = self.evaluate()
        arm = result["arms"]["A"]
        self.assertIsNone(arm["coverage_v2"])
        self.assertEqual(arm["metric_details"]["coverage_v2"],
                         {"numerator": 0, "denominator": 0, "excluded_questions": 6})
        self.assertEqual(arm["evidence_v2"]["answered_count"], 6)
        self.assertEqual(result["coverage_policy"]["required_question_ids"], [])
        self.assertTrue(all(row["coverage_v2"] is None
                            for row in result["per_question"]["A"].values()))

    def test_coverage_does_not_depend_on_judge_status_or_category(self):
        before = self.evaluate()
        for row in self.rows:
            row["evidence_judgment"] = judgment(status="failed", category="should_abstain")
        self.write_rows(self.run, self.rows)
        after = self.evaluate()
        self.assertEqual(before["coverage_policy"], after["coverage_policy"])
        self.assertEqual(before["arms"]["A"]["metric_details"]["coverage_v2"],
                         after["arms"]["A"]["metric_details"]["coverage_v2"])
        self.assertEqual(after["arms"]["A"]["coverage_v2"], 1.0)
        self.assertEqual(after["arms"]["A"]["evidence_v2"]["status_counts"]["failed"], 6)

    def test_three_arms_share_required_set_despite_different_answers_and_judges(self):
        paths = {}
        for arm, required_answers in (("A", 3), ("B", 2), ("C", 1)):
            rows = copy.deepcopy(self.rows)
            for row in rows:
                row["decision"]["action"] = "answer"
                row["evidence_judgment"] = judgment(status="failed")
            for index in (0, 1, 5)[required_answers:]:
                rows[index]["decision"]["action"] = "abstain"
            paths[arm] = self.runs / f"coverage_{arm}.jsonl"
            self.write_rows(paths[arm], rows)
        result = E.eval_runs(paths, {"gen_k": 16})
        for arm, numerator in (("A", 3), ("B", 2), ("C", 1)):
            with self.subTest(arm=arm):
                metrics = result["arms"][arm]
                self.assertEqual(metrics["metric_details"]["coverage_v2"],
                                 {"numerator": numerator, "denominator": 3, "excluded_questions": 3})
                self.assertEqual(metrics["coverage_v2"], round(numerator / 3, 4))

    def test_missing_or_unknown_type_cannot_silently_shrink_coverage_denominator(self):
        for value in (None, "unknown", [], True):
            with self.subTest(value=value):
                self.bank["questions"][0]["type"] = value
                with self.assertRaisesRegex(ValueError, "题库 type 缺失或非法"):
                    self.evaluate()
        self.bank["questions"][0].pop("type")
        with self.assertRaisesRegex(ValueError, "题库 type 缺失或非法"):
            self.evaluate()

    def test_duplicate_and_missing_questions_fail_within_selected_split(self):
        for rows in (self.rows + [self.rows[0]], self.rows[1:]):
            with self.subTest(rows=len(rows)):
                self.write_rows(self.run, rows)
                with self.assertRaises(ValueError):
                    self.evaluate("dev")
        self.write_rows(self.runs / "retrieval_page.jsonl", self.rows[1:])
        with self.assertRaises(ValueError):
            E.eval_retrieval("page", 16, "dev")

    def test_outside_split_duplicates_are_ignored_not_missing_in_split(self):
        self.write_rows(self.run, self.rows[:3] + [self.rows[3], self.rows[3]])
        self.assertEqual(self.evaluate("dev")["arms"]["A"]["records"], 3)

    def test_missing_or_empty_input_is_not_zero_error(self):
        self.run.unlink()
        with self.assertRaises(ValueError):
            self.evaluate()
        self.write_rows(self.run, [])
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_missing_action_is_not_assumed_answer(self):
        self.rows[0].pop("decision")
        self.write_rows(self.run, self.rows)
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_bad_evidence_span_fails_and_missing_span_entry_is_zero(self):
        self.spans["questions"]["Q001"][0]["end"] = 0
        (self.data / "evidence_spans.json").write_text(json.dumps(self.spans), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.evaluate()
        self.spans["questions"].pop("Q001")
        (self.data / "evidence_spans.json").write_text(json.dumps(self.spans), encoding="utf-8")
        result = self.evaluate()["per_question"]["A"]["Q001"]
        self.assertEqual(result["span_recall@gen_k"], 0)
        self.assertTrue(result["zero_spans"])

    def test_only_new_schema_and_report_are_written(self):
        self.cli("--runs", f"A={self.run},C={self.run}", "--retrieval", "page,para", "--split", "dev",
                 "--baseline", "A")
        self.assertEqual({path.name for path in self.output.iterdir()},
                         {"run_metrics.json", "report_runs.md", "retrieval_metrics.json"})
        result = json.loads((self.output / "run_metrics.json").read_text(encoding="utf-8"))
        text = (self.output / "report_runs.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# final_v2 Five-Metric Report"))
        for metric in E.METRICS:
            self.assertIn(metric, text)
        for forbidden in ("legacy", "gold", "point-policy", "必答点", "key_point_coverage",
                          "audit_pass_rate", "error_rate_among_answered", "bootstrap\":"):
            self.assertNotIn(forbidden, text + json.dumps(result, ensure_ascii=False))
        self.assertIn("does not run bootstrap", result["notes"]["baseline"])
        self.assertEqual(set(result["retrieval_at_genk"]), {"page", "para"})

    def test_does_not_read_or_emit_unrelated_record_fields(self):
        self.rows[0].update(gold_audit={"error": False}, key_point_alignment=["sentinel"],
                            evaluation_policy={"version": "sentinel"}, annotation={"secret": "sentinel"})
        self.write_rows(self.run, self.rows)
        self.assertNotIn("sentinel", json.dumps(self.evaluate(), ensure_ascii=False))

    def test_existing_outputs_are_preserved_before_any_write(self):
        for name in ("run_metrics.json", "report_runs.md", "retrieval_metrics.json"):
            with self.subTest(name=name):
                sentinel = self.output / name
                sentinel.write_text("preserve", encoding="utf-8")
                with self.assertRaises(SystemExit):
                    self.cli("--runs", f"A={self.run}", "--retrieval", "page")
                self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve")
                self.assertEqual(len(list(self.output.iterdir())), 1)
                sentinel.unlink()

    def test_runs_do_not_reuse_other_split_retrieval_file(self):
        sentinel = self.output / "retrieval_metrics.json"
        sentinel.write_text('{"page":{"split":"heldout","span_recall@gen_k":0.99}}', encoding="utf-8")
        self.cli("--runs", f"A={self.run}", "--split", "dev")
        result = json.loads((self.output / "run_metrics.json").read_text(encoding="utf-8"))
        self.assertNotIn("retrieval_at_genk", result)
        self.assertEqual(sentinel.read_text(encoding="utf-8"),
                         '{"page":{"split":"heldout","span_recall@gen_k":0.99}}')

    def test_invalid_run_or_retrieval_does_not_write_partial_reports(self):
        self.write_rows(self.run, self.rows[1:])
        with self.assertRaises(SystemExit):
            self.cli("--runs", f"A={self.run}", "--retrieval", "page")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_cli_rejects_duplicate_arms_invalid_retrieval_and_no_work(self):
        for args in (("--runs", f"A={self.run},A={self.run}"),
                     ("--runs", "A="), ("--runs", f"bad|arm={self.run}"),
                     ("--retrieval", "page,page"), ("--retrieval", "other"), (),
                     ("--runs", f"A={self.run}", "--point-policy", "unused")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.cli(*args)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_same_model_diagnostic_is_visible_in_report(self):
        self.rows[0]["models"]["verifier"] = "j"
        self.write_rows(self.run, self.rows)
        result = self.evaluate()
        self.assertFalse(result["arms"]["A"]["evidence_v2"]["judge_independent"])
        self.assertEqual(result["arms"]["A"]["evidence_v2"]["judge_independence_counts"]["non_independent"], 1)
        self.assertIn("full independence of judgments cannot be claimed", E.runs_report(result))


if __name__ == "__main__":
    unittest.main()
