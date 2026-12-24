# -*- coding: utf-8 -*-
"""Offline regression for the source demo's body layout, locator completeness and safety."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import common as C
import source_demo as D


class FormattingTest(unittest.TestCase):
    def test_references_and_line_breaks_are_not_displayed(self):
        self.assertEqual(D.format_answer("建议控盐[1][3]\n\n- 适量活动。[2]"), "建议控盐。适量活动。")

    def test_quantities_decimals_and_ranges_remain_intact(self):
        text = "每周5～7次，每次30分钟。[2]\n1.5g并非15g[3]"
        self.assertEqual(D.format_answer(text), "每周5～7次，每次30分钟。1.5g并非15g。")

    def test_questions_do_not_gain_extra_full_stops(self):
        self.assertEqual(D.format_answer("具体哪些指标偏高？"), "具体哪些指标偏高？")

    def test_original_multiple_sentences_keep_parent_claim(self):
        self.assertEqual(D.sentence_units("甲建议。乙建议。"), ["甲建议。", "乙建议。"])

    def test_inline_list_numbers_are_not_shown(self):
        self.assertEqual(D.format_answer("包括：1.控盐。2.运动。"), "包括：控盐。运动。")

    def test_combined_reference_list_is_removed(self):
        self.assertEqual(D.format_answer("建议[1, 2]；"), "建议。")


class SourceDemoTest(unittest.TestCase):
    def setUp(self):
        self.source = {"id": "s", "title": "合成资料", "file": "合成资料.pdf", "sha256": "sample", "version": "合成"}
        self.bank = {"sources": [self.source], "questions": [
            {"id": "Q001", "question": "合成问题？"}, {"id": "Q002", "question": "缺证据？"},
            {"id": "Q003", "question": "缺信息？"}]}
        self.pages = {"s": ["页前缀甲建议。乙建议。页后缀"]}
        self.chunk = {"chunk_id": "s_1", "rank": 1, "source_id": "s", "document_sha256": "sample",
                      "pdf_page": 1, "printed_page": "封面", "start_char": 3, "end_char": 11,
                      "text": "甲建议。乙建议。"}
        self.claim = {"claim_id": "c1", "text": "甲建议。乙建议。", "citations": [1], "verification": {
            "verdict": "entailed", "semantic_verdict": "entailed", "quote_exact_match": True,
            "chunk_id": "s_1", "quoted_span": "甲建议。乙建议。", "span_start": 0, "span_end": 8}}
        self.record = {"question_id": "Q001", "answer": "甲建议。乙建议。[1]关于其他部分，资料不足。",
                       "claims": [self.claim], "retrieved": [self.chunk], "decision": {"action": "answer"},
                       "models": {"generator": "g", "verifier": "v", "judge_v2": "j"},
                       "evidence_judgment": {"status": "valid", "judge": "llm:j", "category": "partial",
                                             "answer_acceptable": True,
                                             "claim_verdicts": [{"claim_id": "c1", "verdict": "entailed"}]}}

    def build(self, records=None):
        records = records or [self.record]
        a = [{"question_id": r["question_id"], "answer": "A建议[1]\n另一建议[2]"} for r in records]
        return D.build_data(records, a, self.bank, self.pages, "synthetic")

    def test_exact_page_quote_and_internal_identifiers_are_retained(self):
        data = self.build()
        row = data["questions"][0]
        self.assertEqual([s["text"] for s in row["sentences"]], ["甲建议。", "乙建议。"])
        self.assertEqual(row["boundary_text"], "关于其他部分，资料不足。")
        self.assertEqual(row["a_answer"], "A建议。另一建议。")
        evidence = row["sentences"][0]["evidence"]
        self.assertEqual(evidence["start"], 3)
        self.assertEqual(evidence["end"], 11)
        self.assertEqual(data["pages"]["s:1"]["text"][evidence["start"]:evidence["end"]], evidence["quote"])
        self.assertEqual(evidence["citation_ranks"], [1])
        self.assertEqual(data["metadata"]["claim_count"], 1)
        self.assertEqual(data["metadata"]["sentence_count"], 2)

    def test_refusal_and_clarification_have_text_but_no_evidence(self):
        refusal = {"question_id": "Q002", "answer": "资料不足[1]", "decision": {"action": "abstain"}}
        clarification = {"question_id": "Q003", "answer": "请补充具体指标？", "decision": {"action": "clarify"}}
        data = self.build([self.record, refusal, clarification])
        self.assertEqual(data["metadata"]["question_count"], 3)
        self.assertEqual(data["metadata"]["abstain_count"], 1)
        self.assertEqual(data["metadata"]["clarify_count"], 1)
        for row in data["questions"][1:]:
            self.assertEqual(row["sentences"], [])
            self.assertTrue(row["non_answer_text"])
            self.assertNotRegex(row["non_answer_text"], r"\[\d+\]")

    def test_source_mismatch_and_bad_offsets_are_rejected(self):
        for field, value in (("pdf_page", 2), ("document_sha256", "other"), ("start_char", 0)):
            with self.subTest(field=field):
                record = copy.deepcopy(self.record)
                record["retrieved"][0][field] = value
                with self.assertRaises(ValueError):
                    self.build([record])
        record = copy.deepcopy(self.record)
        record["claims"][0]["verification"]["span_start"] = 1
        with self.assertRaises(ValueError):
            self.build([record])

    def test_citation_rank_can_locate_quote_without_visible_reference(self):
        record = copy.deepcopy(self.record)
        record["claims"][0]["verification"].update(chunk_id="missing", span_start=None, span_end=None)
        evidence = self.build([record])["questions"][0]["sentences"][0]["evidence"]
        self.assertEqual(evidence["locator"], "citation_rank")
        self.assertEqual(evidence["quote"], "甲建议。乙建议。")

    def test_verifier_chunk_overrides_misaligned_citation(self):
        record = copy.deepcopy(self.record)
        record["claims"][0]["citations"] = [16]
        evidence = self.build([record])["questions"][0]["sentences"][0]["evidence"]
        self.assertEqual(evidence["rank"], 1)
        self.assertEqual(evidence["citation_ranks"], [16])
        self.assertEqual(evidence["locator"], "verifier_chunk")

    def test_non_independent_judge_and_invalid_judge_are_rejected(self):
        record = copy.deepcopy(self.record)
        record["models"]["verifier"] = "j"
        with self.assertRaises(ValueError):
            self.build([record])
        record = copy.deepcopy(self.record)
        record["evidence_judgment"]["claim_verdicts"] = []
        with self.assertRaises(ValueError):
            self.build([record])

    def test_duplicate_and_missing_a_record_are_rejected(self):
        with self.assertRaises(ValueError):
            self.build([self.record, self.record])
        with self.assertRaises(ValueError):
            D.build_data([self.record], [], self.bank, self.pages, "synthetic")

    def test_build_does_not_mutate_records(self):
        before = copy.deepcopy(self.record)
        self.build()
        self.assertEqual(before, self.record)

    def test_json_embedding_cannot_close_script_element(self):
        value = {"question": "</script><script>alert('x')</script>&"}
        template = '<script type="application/json">' + D.PLACEHOLDER + '</script>'
        html = D.render_html(value, template)
        self.assertEqual(html.count("</script>"), 1)
        self.assertEqual(json.loads(html.split(">", 1)[1].rsplit("</script>", 1)[0]), value)
        with self.assertRaises(ValueError):
            D.render_html(value, D.PLACEHOLDER + D.PLACEHOLDER)

    def test_template_is_self_contained_and_supports_refusals(self):
        template = D.TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(template.count(D.PLACEHOLDER), 1)
        self.assertNotRegex(template, r'<(?:script|link|img)[^>]+(?:src|href)=["\']https?://')
        self.assertNotIn("fetch(", template)
        self.assertNotIn("innerHTML", template)
        self.assertIn("question.non_answer_text", template)

    def test_real_55_questions_and_all_source_locations(self):
        run = ROOT / "results/final"
        c_records = C.read_jsonl(run / "C_judged_v2.jsonl")
        a_records = C.read_jsonl(run / "A_judged_v2.jsonl")
        pages = json.loads(C.PAGES_PATH.read_text(encoding="utf-8"))["pages"]
        data = D.build_data(c_records, a_records, C.load_questions(), pages, run.name)
        self.assertEqual(data["metadata"]["question_count"], 55)
        self.assertEqual(data["metadata"]["answer_count"], 46)
        self.assertEqual(data["metadata"]["abstain_count"], 8)
        self.assertEqual(data["metadata"]["clarify_count"], 1)
        self.assertEqual(data["metadata"]["claim_count"], 271)
        for row in data["questions"]:
            self.assertNotRegex(row["a_answer"], r"\[\d+\]")
            self.assertNotIn("\n", row["a_answer"])
            if row["action"] != "answer":
                self.assertEqual(row["sentences"], [])
                self.assertTrue(row["non_answer_text"])
                continue
            for sentence in row["sentences"]:
                self.assertNotRegex(sentence["text"], r"\[\d+\]")
                self.assertRegex(sentence["text"], r"[。！？!?][”’」』）》]*$")
                evidence = sentence["evidence"]
                page = data["pages"][evidence["page_key"]]
                self.assertEqual(page["text"][evidence["start"]:evidence["end"]], evidence["quote"])


if __name__ == "__main__":
    unittest.main()
