# -*- coding: utf-8 -*-
"""Pure synthetic offline regression for the evidence judge; reads no actual results and makes no online model calls."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import common as C
import judge as J

QUESTION = {"id": "Q001", "question": "资料说明了哪些记录方法？", "type": "supported"}


def response(**updates) -> str:
    obj = {"category": "partial", "answer_acceptable": True, "reason": "资料只支持部分论断",
           "claim_verdicts": [{"index": 0, "verdict": "entailed"}]}
    obj.update(updates)
    return json.dumps(obj, ensure_ascii=False)


def model(raw=None) -> Mock:
    llm = Mock()
    llm.model = "synthetic-judge"
    llm.chat.return_value = response() if raw is None else raw
    llm.take_usage.side_effect = lambda: {
        **C.empty_usage(), "calls": 1, "prompt_tokens": 9, "completion_tokens": 4,
        "by_role": {"judge": {"model": llm.model, "calls": 1, "cache_hits": 0,
                              "prompt_tokens": 9, "completion_tokens": 4}},
    }
    return llm


def record(**updates) -> dict:
    rec = {"question_id": "Q001", "answer": "记录每日餐次与饮水。",
           "claims": [{"claim_id": "c1", "text": "记录每日餐次与饮水。"},
                      {"claim_id": "c2", "text": "这条论断不在最终答案里。"}],
           "retrieved": [{"source_id": "guide", "pdf_page": 3, "printed_page": "1",
                          "text": "记录每日餐次与饮水。"}],
           "models": {"generator": "synthetic-generator", "verifier": "synthetic-verifier",
                      "judge_v2": "stale-judge"}, "cost": C.empty_usage()}
    rec.update(updates)
    return rec


class TestClaimsAndFormatting(unittest.TestCase):
    def test_prompt_is_byte_identical_to_frozen_evidence_prompt(self):
        self.assertEqual(hashlib.sha256(J.EVIDENCE_PROMPT.encode("utf-8")).hexdigest(),
                         "c971cf4b74ba9f09bb0807a026c9b765dba3c3a415182976731b7906d95ab474")

    def test_only_final_answer_matching_claims_are_kept_regardless_of_internal_fields(self):
        rec = record()
        rec["claims"][0]["verification"] = {"verdict": "contradicted"}
        rec["removed_claim_ids"] = ["c1"]
        self.assertEqual([c["claim_id"] for c in J.claims_in_answer(rec)], ["c1"])
        rec["answer"] = "记录 每日餐次\n与饮水。"
        self.assertEqual([c["claim_id"] for c in J.claims_in_answer(rec)], ["c1"])

    def test_empty_answer_or_claims_yield_empty_list(self):
        for rec in (record(answer=""), record(answer="  "), record(claims=[])):
            with self.subTest(rec=rec):
                self.assertEqual(J.claims_in_answer(rec), [])

    def test_all_retrieved_passages_and_page_fallback_are_formatted(self):
        self.assertEqual(J._format_evidence([
            {"source_id": "a", "printed_page": "2", "pdf_page": 4, "text": "资料甲"},
            {"source_id": "b", "pdf_page": 5, "text": "资料乙"}]),
            "0. 来源 a（第2页）：资料甲\n1. 来源 b（第5页）：资料乙")
        self.assertEqual(J._format_evidence([]), "（无检索结果，闭卷或未检索）")
        self.assertEqual(J._format_claims([]), "（无）")
        self.assertEqual(J._format_claims([{"text": "甲"}, {"text": "乙"}]), "0. 甲\n1. 乙")


class TestParseEvidenceAudit(unittest.TestCase):
    def test_valid_categories_acceptability_and_verdicts(self):
        for category in J.EVIDENCE_CATEGORIES:
            for acceptable in (True, False):
                for verdict in C.VERIFICATION_VERDICTS:
                    with self.subTest(category=category, acceptable=acceptable, verdict=verdict):
                        parsed = J.parse_evidence_audit(response(
                            category=category, answer_acceptable=acceptable,
                            claim_verdicts=[{"index": 0, "verdict": verdict}]), 1)
                        self.assertEqual(parsed["category"], category)
                        self.assertIs(parsed["answer_acceptable"], acceptable)
                        self.assertEqual(parsed["claim_verdicts"][0]["verdict"], verdict)

    def test_zero_claims_and_reordered_complete_verdicts_are_valid(self):
        self.assertEqual(J.parse_evidence_audit(response(claim_verdicts=[]), 0)["claim_verdicts"], [])
        verdicts = [{"index": 1, "verdict": "insufficient"}, {"index": 0, "verdict": "entailed"}]
        self.assertEqual(J.parse_evidence_audit(response(claim_verdicts=verdicts), 2)
                         ["claim_verdicts"], verdicts)

    def test_exact_json_only_rejects_non_objects_and_surrounding_text(self):
        for raw in ("", "not JSON", "[]", "null", "true", "4", '"text"', "{}",
                    "prefix " + response(), response() + " suffix", response() + response(),
                    "```json\n" + response() + "\n```", None, {}, 7):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                J.parse_evidence_audit(raw, 1)
        self.assertEqual(J.parse_evidence_audit(" \n" + response() + "\t", 1), json.loads(response()))

    def test_missing_extra_and_duplicate_fields_are_rejected(self):
        for field in J.EVIDENCE_FIELDS:
            obj = json.loads(response())
            obj.pop(field)
            with self.subTest(field=field), self.assertRaises(ValueError):
                J.parse_evidence_audit(json.dumps(obj), 1)
        with self.assertRaises(ValueError):
            J.parse_evidence_audit(response(extra="x"), 1)
        for raw in (response()[:-1] + ', "category": "supported"}',
                    response().replace('"index": 0', '"index": 0, "index": 0'),
                    response().replace('"verdict": "entailed"',
                                       '"verdict": "entailed", "verdict": "entailed"')):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "重复字段"):
                J.parse_evidence_audit(raw, 1)

    def test_invalid_category_acceptable_and_reason(self):
        cases = {
            "category": (None, "", "unknown", "Supported", "partial ", 1, True, [], {}),
            "answer_acceptable": (None, "true", 1, 0, "yes", [], {}),
            "reason": (None, "", "  ", [], {}, 1, False),
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    J.parse_evidence_audit(response(**{field: value}), 1)

    def test_invalid_verdict_container_item_and_enum(self):
        for verdicts in (None, {}, "0", 0, [None], [True], ["entailed"], [[]],
                         [{"index": 0}], [{"verdict": "entailed"}],
                         [{"index": 0, "verdict": "entailed", "extra": 1}]):
            with self.subTest(verdicts=verdicts), self.assertRaises(ValueError):
                J.parse_evidence_audit(response(claim_verdicts=verdicts), 1)
        for verdict in (None, "unsupported", "supported", "", "entailed ", True, 1, [], {}):
            with self.subTest(verdict=verdict), self.assertRaises(ValueError):
                J.parse_evidence_audit(response(claim_verdicts=[{"index": 0, "verdict": verdict}]), 1)

    def test_claim_indices_reject_types_duplicates_bounds_and_omissions(self):
        for idx in (True, False, 0.0, "0", None, [], {}, -1, 1):
            with self.subTest(index=idx), self.assertRaises(ValueError):
                J.parse_evidence_audit(response(claim_verdicts=[{"index": idx, "verdict": "entailed"}]), 1)
        for verdicts, count in (([], 1), ([{"index": 0, "verdict": "entailed"}], 2),
                                ([{"index": 0, "verdict": "entailed"}], 0),
                                ([{"index": 0, "verdict": "entailed"}] * 2, 2)):
            with self.subTest(verdicts=verdicts, count=count), self.assertRaises(ValueError):
                J.parse_evidence_audit(response(claim_verdicts=verdicts), count)


class TestAuditRecordEvidence(unittest.TestCase):
    def test_prompt_contains_question_all_evidence_and_only_kept_claims(self):
        llm, rec = model(), record()
        rec["retrieved"].append({"source_id": "extra", "pdf_page": 8, "text": "额外资料"})
        audit = J.audit_record_evidence(rec, QUESTION, llm)
        self.assertEqual(llm.chat.call_args.args[0], J.EVIDENCE_PROMPT.format(
            question=QUESTION["question"], answer=rec["answer"],
            evidence=J._format_evidence(rec["retrieved"]), claims="0. 记录每日餐次与饮水。"))
        self.assertEqual(audit["status"], "valid")
        self.assertEqual(audit["category"], "partial")
        self.assertIs(audit["answer_acceptable"], True)
        self.assertEqual(audit["claim_verdicts"], [{"claim_id": "c1", "verdict": "entailed"}])
        self.assertEqual(rec["models"]["judge_v2"], llm.model)
        self.assertEqual(rec["models"]["generator"], "synthetic-generator")
        self.assertEqual(rec["cost"]["by_role"]["judge"]["prompt_tokens"], 9)
        llm.take_usage.assert_called_once_with()

    def test_predefined_answers_and_internal_verdicts_cannot_influence_prompt(self):
        class QuestionOnly(dict):
            def get(self, key, *args):
                if key != "question":
                    raise AssertionError("不得访问预设答案字段")
                return super().get(key, *args)

        q = QuestionOnly({**QUESTION, "annotation": "forbidden-gold",
                          "answer_key_points": "forbidden-points", "type": "should_abstain"})
        rec = record()
        rec["claims"][0]["verification"] = {"verdict": "contradicted", "reason": "forbidden-internal"}
        rec["answer_key_points"] = "forbidden-record-points"
        baseline, actual = model(), model()
        J.audit_record_evidence(record(), QUESTION, baseline)
        audit = J.audit_record_evidence(rec, q, actual)
        self.assertEqual(actual.chat.call_args, baseline.chat.call_args)
        self.assertEqual(audit["category"], "partial")

    def test_no_kept_claims_and_no_retrieval_still_judge_category(self):
        rec, llm = record(answer="资料不足以判断。", retrieved=[]), model(response(
            category="should_abstain", claim_verdicts=[]))
        audit = J.audit_record_evidence(rec, QUESTION, llm)
        self.assertEqual(audit["status"], "valid")
        self.assertEqual(audit["category"], "should_abstain")
        self.assertEqual(audit["claim_verdicts"], [])
        self.assertIn("（无检索结果，闭卷或未检索）", llm.chat.call_args.args[0])

    def test_model_category_and_acceptability_are_not_overridden(self):
        for category in J.EVIDENCE_CATEGORIES:
            audit = J.audit_record_evidence(record(), QUESTION, model(response(
                category=category, answer_acceptable=False)))
            self.assertEqual(audit["category"], category)
            self.assertIs(audit["answer_acceptable"], False)

    def test_reordered_indices_map_to_claim_ids_in_input_order(self):
        rec = record(answer="甲。乙。", claims=[{"claim_id": "a", "text": "甲。"},
                                              {"claim_id": "b", "text": "乙。"}])
        audit = J.audit_record_evidence(rec, QUESTION, model(response(claim_verdicts=[
            {"index": 1, "verdict": "insufficient"}, {"index": 0, "verdict": "contradicted"}])))
        self.assertEqual(audit["claim_verdicts"], [{"claim_id": "a", "verdict": "contradicted"},
                                                {"claim_id": "b", "verdict": "insufficient"}])

    def test_invalid_response_never_becomes_clean_and_usage_is_merged(self):
        for raw in ("[]", response(claim_verdicts=[]), response(category="x"), response(extra=True),
                    response(answer_acceptable=1), response(reason="")):
            with self.subTest(raw=raw):
                rec, llm = record(), model(raw)
                audit = J.audit_record_evidence(rec, QUESTION, llm)
                self.assertEqual(audit["status"], "invalid")
                self.assertIsNone(audit["category"])
                self.assertIsNone(audit["answer_acceptable"])
                self.assertEqual(audit["claim_verdicts"], [])
                self.assertEqual(rec["cost"]["calls"], 1)
                llm.take_usage.assert_called_once_with()

    def test_model_errors_are_failed_redacted_and_cost_is_preserved(self):
        for exc in (TimeoutError("mock-secret-token"), RuntimeError("mock-secret-token"),
                    SystemExit("mock-secret-token")):
            with self.subTest(exc=type(exc).__name__):
                rec, llm = record(), model()
                llm.chat.side_effect = exc
                audit = J.audit_record_evidence(rec, QUESTION, llm)
                self.assertEqual(audit["status"], "failed")
                self.assertIsNone(audit["category"])
                self.assertIsNone(audit["answer_acceptable"])
                self.assertNotIn("mock-secret-token", json.dumps(audit))
                self.assertIn(type(exc).__name__, audit["reason"])
                self.assertEqual(rec["cost"]["calls"], 1)
                llm.take_usage.assert_called_once_with()

    def test_skips_and_invalid_answers_clear_stale_judge_without_model_call(self):
        cases = [(record(), None, "skipped", "missing_question"),
                 (record(), {**QUESTION, "question": "  "}, "skipped", "missing_question"),
                 (record(answer="  \n"), QUESTION, "skipped", "empty_answer")]
        cases.extend((record(answer=a), QUESTION, "invalid", None) for a in (None, [], {}, 7, True))
        for rec, q, status, reason in cases:
            with self.subTest(status=status, answer=rec["answer"]):
                llm = model()
                audit = J.audit_record_evidence(rec, q, llm)
                self.assertEqual(audit["status"], status)
                if reason:
                    self.assertEqual(audit["skip_reason"], reason)
                self.assertIsNone(audit["category"])
                self.assertIsNone(audit["answer_acceptable"])
                self.assertIsNone(rec["models"]["judge_v2"])
                llm.chat.assert_not_called()
                llm.take_usage.assert_not_called()

    def test_missing_judge_is_failed(self):
        audit = J.audit_record_evidence(record(), QUESTION)
        self.assertEqual(audit["status"], "failed")
        self.assertIsNone(audit["category"])
        self.assertIsNone(audit["answer_acceptable"])

    def test_usage_accumulates_existing_generator_cost(self):
        cost = {**C.empty_usage(), "calls": 2, "prompt_tokens": 20,
                "by_role": {"generator": {"model": "synthetic-generator", "calls": 2,
                                          "cache_hits": 0, "prompt_tokens": 20, "completion_tokens": 0}}}
        rec = record(cost=cost)
        J.audit_record_evidence(rec, QUESTION, model())
        self.assertEqual(rec["cost"]["calls"], 3)
        self.assertEqual(rec["cost"]["prompt_tokens"], 29)
        self.assertEqual(rec["cost"]["by_role"]["generator"]["calls"], 2)


class CLIFixture:
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name) / "synthetic.jsonl"
        self.out = Path(tmp.name) / "separate.jsonl"
        C.write_jsonl(self.run, [record()])
        self.original = self.run.read_bytes()
        self.cfg = {"models": {role: {"model": "synthetic-" + role} for role in C.ROLES}}
        self.llm = model()
        self.factory = self.start_patch(patch.object(J.G, "LLM", return_value=self.llm))
        self.start_patch(patch.object(C, "load_config", return_value=self.cfg))
        self.questions = self.start_patch(patch.object(C, "load_questions", return_value={
            "questions": [QUESTION], "sources": {"guide": {"title": "合成资料"}}}))
        self.start_patch(patch.object(J.G.urllib.request, "urlopen",
                                     side_effect=AssertionError("online call forbidden")))

    def start_patch(self, patcher):
        obj = patcher.start()
        self.addCleanup(patcher.stop)
        return obj

    def cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["judge.py", "--run", str(self.run), *args]), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            J.main()
        return stdout.getvalue()


class TestJudgeCLI(CLIFixture, unittest.TestCase):
    def test_default_mode_is_evidence_and_uses_only_questions_loader(self):
        output = self.cli()
        rec = C.read_jsonl(self.run.with_name("synthetic_judged.jsonl"))[0]
        self.assertEqual(rec["evidence_judgment"]["status"], "valid")
        self.assertNotIn("gold_audit", rec)
        self.assertEqual(rec["models"]["judge_v2"], self.llm.model)
        self.assertIn("模式=evidence", output)
        self.questions.assert_called_once_with()
        self.assertEqual(self.run.read_bytes(), self.original)

    def test_explicit_mode_timeout_and_output_are_preserved(self):
        output = self.cli("--mode", "evidence", "--out", str(self.out), "--request-timeout", "300")
        self.factory.assert_called_once_with(self.cfg, "judge", request_timeout=300)
        self.assertIn("有效判定 1 题，可接受 1 题", output)
        self.assertIn("workers=1", output)
        self.assertEqual(self.run.read_bytes(), self.original)

    def test_unsupported_modes_and_heuristic_are_rejected_before_model(self):
        for args in (("--mode", "legacy"), ("--heuristic",), ("--mode", "heuristic")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.cli(*args)
        self.factory.assert_not_called()

    def test_existing_output_is_not_overwritten_or_resumed(self):
        self.out.write_text("historical-output\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.cli("--out", str(self.out))
        self.assertEqual(self.out.read_text(encoding="utf-8"), "historical-output\n")
        self.factory.assert_not_called()

    def test_input_or_symlink_to_input_cannot_be_output(self):
        self.out.symlink_to(self.run)
        for out in (self.run, self.out):
            with self.subTest(out=out), self.assertRaises(SystemExit):
                self.cli("--out", str(out))
        self.assertEqual(self.run.read_bytes(), self.original)
        self.factory.assert_not_called()

    def test_exclusive_create_protects_output_appearing_after_precheck(self):
        def factory(*args, **kwargs):
            self.out.write_text("concurrent-output\n", encoding="utf-8")
            return self.llm

        self.factory.side_effect = factory
        with self.assertRaises(SystemExit):
            self.cli("--out", str(self.out))
        self.assertEqual(self.out.read_text(encoding="utf-8"), "concurrent-output\n")
        self.llm.chat.assert_not_called()

    def test_non_positive_timeout_workers_or_missing_parent_rejected_before_model(self):
        for flag in ("--request-timeout", "--workers"):
            for value in ("0", "-1"):
                with self.subTest(flag=flag, value=value), self.assertRaises(SystemExit):
                    self.cli(flag, value)
        with self.assertRaises(SystemExit):
            self.cli("--out", str(self.out.parent / "missing" / "out.jsonl"))
        self.factory.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_empty_or_missing_input_fails_before_model_or_output(self):
        self.run.write_text("", encoding="utf-8")
        for missing in (False, True):
            if missing:
                self.run.unlink()
            with self.subTest(missing=missing), self.assertRaisesRegex(SystemExit, r"\[judge\] 输入为空或不存在"):
                self.cli("--out", str(self.out))
        self.factory.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_configured_same_model_is_rejected_for_both_roles_before_model(self):
        for role in ("generator", "verifier"):
            cfg = copy.deepcopy(self.cfg)
            cfg["models"]["judge"]["model"] = cfg["models"][role]["model"]
            with self.subTest(role=role), patch.object(C, "load_config", return_value=cfg), \
                    self.assertRaises(SystemExit):
                self.cli("--out", str(self.out))
        self.factory.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_actual_judge_same_as_configured_generator_or_verifier_is_rejected(self):
        for role in ("generator", "verifier"):
            self.llm.model = self.cfg["models"][role]["model"]
            with self.subTest(role=role), self.assertRaises(SystemExit):
                self.cli("--out", str(self.out))
        self.llm.chat.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_input_model_collision_is_rejected_even_with_independent_config(self):
        for role in ("generator", "verifier"):
            models = {"generator": "historical-generator", "verifier": "historical-verifier"}
            models[role] = self.llm.model
            C.write_jsonl(self.run, [record(models=models)])
            with self.subTest(role=role), self.assertRaises(SystemExit):
                self.cli("--out", str(self.out), "--workers", "3")
        self.llm.chat.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_failed_invalid_skipped_are_written_then_processing_continues(self):
        C.write_jsonl(self.run, [record(), record(), record(question_id="missing"),
                                record(answer=""), record(answer=9), record(), record()])
        self.llm.chat.side_effect = [SystemExit("mock-secret-token"), response(claim_verdicts=[]),
                                     response(answer_acceptable=False), response()]
        output = self.cli("--out", str(self.out))
        rows = C.read_jsonl(self.out)
        audits = [r["evidence_judgment"] for r in rows]
        self.assertEqual([a["status"] for a in audits],
                         ["failed", "invalid", "skipped", "skipped", "invalid", "valid", "valid"])
        self.assertEqual([a["answer_acceptable"] for a in audits], [None] * 5 + [False, True])
        self.assertEqual([r["cost"]["calls"] for r in rows], [1, 1, 0, 0, 0, 1, 1])
        self.assertEqual(self.llm.take_usage.call_count, 4)
        self.assertIn("有效判定 2 题，可接受 1 题", output)
        self.assertNotIn("mock-secret-token", self.out.read_text(encoding="utf-8"))

    def test_flush_before_next_call_and_interrupt_preserve_prefix(self):
        C.write_jsonl(self.run, [record(), record()])
        calls = []

        def chat(prompt):
            calls.append(prompt)
            if len(calls) == 2:
                self.assertEqual(len(C.read_jsonl(self.out)), 1)
                raise KeyboardInterrupt()
            return response()

        self.llm.chat.side_effect = chat
        with self.assertRaises(KeyboardInterrupt):
            self.cli("--out", str(self.out))
        self.assertEqual(len(C.read_jsonl(self.out)), 1)
        self.assertEqual(self.llm.take_usage.call_count, 2)
        with self.assertRaises(SystemExit):
            self.cli("--out", str(self.out))
        self.assertEqual(len(C.read_jsonl(self.out)), 1)


class TestJudgeConcurrency(CLIFixture, unittest.TestCase):
    def test_concurrent_results_and_cost_match_sequential_despite_completion_order(self):
        records = []
        for i in range(9):
            text = f"记录每日餐次与饮水。TOKEN{i}"
            records.append(record(answer=text, claims=[{"claim_id": f"c{i}", "text": text}], cost={
                **C.empty_usage(), "calls": 2, "prompt_tokens": 1000,
                "by_role": {"generator": {"model": "synthetic-generator", "calls": 2,
                                          "cache_hits": 0, "prompt_tokens": 1000, "completion_tokens": 0}}}))
        C.write_jsonl(self.run, records)
        instances, completions = [], []
        lock = threading.Lock()
        barrier = threading.Barrier(3)
        second_finished = threading.Event()
        concurrent = False

        class IsolatedLLM:
            model = "synthetic-judge"

            def __init__(self):
                self.thread = None
                self.usage = C.empty_usage()
                with lock:
                    instances.append(self)

            def chat(self, prompt):
                thread = threading.get_ident()
                first_call = self.thread is None
                if first_call:
                    self.thread = thread
                if self.thread != thread:
                    raise AssertionError("LLM 在多个线程共享")
                idx = int(re.search(r"TOKEN(\d+)", prompt).group(1))
                if concurrent and first_call:
                    barrier.wait(timeout=5)
                if concurrent and idx == 0 and not second_finished.wait(timeout=5):
                    raise AssertionError("缺少并发交错")
                self.usage = {**C.empty_usage(), "calls": 1, "cache_hits": idx % 2,
                              "prompt_tokens": idx + 11, "completion_tokens": idx + 5,
                              "by_role": {"judge": {"model": self.model, "calls": 1, "cache_hits": idx % 2,
                                                    "prompt_tokens": idx + 11, "completion_tokens": idx + 5}}}
                with lock:
                    completions.append(idx)
                if concurrent and idx == 1:
                    second_finished.set()
                return response(category=J.EVIDENCE_CATEGORIES[idx % 3], answer_acceptable=idx % 2 == 0,
                                reason=f"TOKEN{idx}", claim_verdicts=[
                                    {"index": 0, "verdict": C.VERIFICATION_VERDICTS[idx % 3]}])

            def take_usage(self):
                if self.thread != threading.get_ident():
                    raise AssertionError("用量被别的线程读取")
                usage = self.usage
                self.usage = C.empty_usage()
                return usage

        def make_llm(cfg, role, *, request_timeout):
            self.assertEqual(role, "judge")
            self.assertEqual(request_timeout, 321)
            return IsolatedLLM()

        with patch.object(J.G, "LLM", side_effect=make_llm):
            self.cli("--out", str(self.out), "--request-timeout", "321")
            seq = C.read_jsonl(self.out)
            self.assertEqual(len(instances), 1)
            self.assertEqual(completions, list(range(9)))
            instances.clear()
            completions.clear()
            concurrent = True
            parallel_out = self.out.with_name("parallel.jsonl")
            output = self.cli("--out", str(parallel_out), "--workers", "3", "--request-timeout", "321")
            par = C.read_jsonl(parallel_out)

        self.assertIn("workers=3", output)
        self.assertEqual(par, seq)
        self.assertLess(completions.index(1), completions.index(0))
        used_instances = [llm for llm in instances if llm.thread is not None]
        self.assertEqual(len(used_instances), 3)
        self.assertEqual(len({llm.thread for llm in used_instances}), 3)
        self.assertEqual(len(instances), 4)  # The main thread only builds the mock; it shares nothing with workers.
        for i, rec in enumerate(par):
            with self.subTest(row=i):
                self.assertEqual(rec["answer"], records[i]["answer"])
                self.assertEqual(rec["evidence_judgment"]["reason"], f"TOKEN{i}")
                self.assertEqual(rec["evidence_judgment"]["claim_verdicts"], [
                    {"claim_id": f"c{i}", "verdict": C.VERIFICATION_VERDICTS[i % 3]}])
                self.assertEqual(rec["cost"]["calls"], 3)
                self.assertEqual(rec["cost"]["prompt_tokens"], 1000 + i + 11)
                self.assertEqual(rec["cost"]["completion_tokens"], i + 5)
                self.assertEqual(rec["cost"]["cache_hits"], i % 2)
                self.assertEqual(rec["cost"]["by_role"]["judge"]["prompt_tokens"], i + 11)
                self.assertEqual(rec["cost"]["by_role"]["generator"]["calls"], 2)


if __name__ == "__main__":
    unittest.main()
