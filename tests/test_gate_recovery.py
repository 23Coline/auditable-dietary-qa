# -*- coding: utf-8 -*-
"""Synthetic regression for the C gate recovery; no online model calls and no reading of failure cases or gold labels."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import abstain as A
import common as C


def claim(cid, text, quote=None, chunk="p1"):
    return {"claim_id": cid, "text": text, "citations": [1], "verification": {
        "verdict": "entailed", "semantic_verdict": "entailed", "quote_exact_match": True,
        "quoted_span": quote or text, "chunk_id": chunk}}


def check(status, ids=None):
    return json.dumps({"parts": [{"request_id": "q1", "question": "有什么注意事项？",
                                 "status": status, "claim_ids": ids or []}], "clarifying_question": ""})


class TestGateRecovery(unittest.TestCase):
    def setUp(self):
        self.chunks = [{"chunk_id": "p1", "rank": 1, "source_id": "guide",
                        "text": "活动要规律。休息时间应保持充足。"}]
        self.kept = [claim("c0", "活动要规律。")]
        self.llm = Mock(model="verifier")
        self.missing = [{"question": "有什么注意事项？", "status": "no_evidence"}]

    def excerpts(self, text, chunk_id="p1"):
        return json.dumps({"excerpts": [{"chunk_id": chunk_id, "text": text}]})

    def test_recovery_requires_exact_source_and_semantic_verification(self):
        self.llm.chat.side_effect = [self.excerpts("休息时间应保持充足。"),
                                    json.dumps({"verdict": "entailed", "quoted_span": "休息时间应保持充足。"})]
        recovered, trace = A.recover_evidence("有什么注意事项？", self.missing, self.chunks, self.kept, self.llm)
        self.assertEqual(len(recovered), 1)
        self.assertTrue(C.claim_is_supported(recovered[0]))
        self.assertEqual(recovered[0]["citations"], [1])
        self.assertEqual(trace["verified"], ["recovered_0"])
        self.assertEqual(self.llm.chat.call_count, 2)

    def test_non_verbatim_or_unknown_source_never_reaches_verifier(self):
        for text, cid in (("凭空增加新建议。", "p1"), ("休息时间应保持充足。", "unknown")):
            with self.subTest(text=text):
                self.llm.reset_mock()
                self.llm.chat.return_value = self.excerpts(text, cid)
                recovered, trace = A.recover_evidence("有什么注意事项？", self.missing, self.chunks, [], self.llm)
                self.assertEqual(recovered, [])
                self.assertEqual(trace["rejected"], 1)
                self.assertEqual(self.llm.chat.call_count, 1)

    def test_exact_quote_without_semantic_support_is_rejected(self):
        self.llm.chat.side_effect = [self.excerpts("休息时间应保持充足。"),
                                    json.dumps({"verdict": "insufficient", "quoted_span": ""})]
        recovered, trace = A.recover_evidence("有什么注意事项？", self.missing, self.chunks, [], self.llm)
        self.assertEqual(recovered, [])
        self.assertEqual(trace["rejected"], 1)

    def test_missing_evidence_rechecked_once_then_selected(self):
        self.llm.chat.side_effect = [check("no_evidence"), self.excerpts("休息时间应保持充足。"),
                                    json.dumps({"verdict": "entailed", "quoted_span": "休息时间应保持充足。"}),
                                    check("answered", ["recovered_0"])]
        result, selected = A.check_with_recovery("有什么注意事项？", self.kept, self.chunks, self.llm)
        self.assertEqual([c["claim_id"] for c in selected], ["recovered_0"])
        self.assertTrue(result["evidence_recovery"]["checked"])
        self.assertEqual(self.llm.chat.call_count, 4)

    def test_true_gap_does_not_force_answer(self):
        self.llm.chat.side_effect = [check("no_evidence"), json.dumps({"excerpts": []})]
        result, selected = A.check_with_recovery("有什么注意事项？", self.kept, self.chunks, self.llm)
        self.assertEqual(selected, [])
        self.assertEqual(result["parts"][0]["status"], "no_evidence")
        self.assertEqual(self.llm.chat.call_count, 2)

    def test_personal_information_gap_does_not_trigger_recovery(self):
        self.llm.chat.return_value = check("needs_info")
        result, selected = A.check_with_recovery("有什么注意事项？", self.kept, self.chunks, self.llm)
        self.assertEqual(selected, [])
        self.assertFalse(result["evidence_recovery"]["checked"])
        self.assertEqual(self.llm.chat.call_count, 1)

    def test_zero_candidates_still_review_available_evidence(self):
        self.llm.chat.side_effect = [self.excerpts("休息时间应保持充足。"),
                                    json.dumps({"verdict": "entailed", "quoted_span": "休息时间应保持充足。"}),
                                    check("answered", ["recovered_0"])]
        result, selected = A.check_with_recovery("有什么注意事项？", [], self.chunks, self.llm)
        self.assertEqual(len(selected), 1)
        self.assertEqual(self.llm.chat.call_count, 3)

    def test_invalid_recovery_protocol_raises(self):
        self.llm.chat.return_value = '{"excerpts": [], "extra": true}'
        with self.assertRaises(ValueError):
            A.recover_evidence("有什么注意事项？", self.missing, self.chunks, [], self.llm)

    def test_context_preserves_verified_antecedent(self):
        first = claim("c0", "特定人群应先记录状态。", "对于特定人群应先记录状态")
        second = claim("c1", "这些人群可按情况调整。", "对于特定人群应先记录状态，再按情况调整。")
        selected, added = A.retain_context([first, second], ["c1"])
        self.assertEqual([c["claim_id"] for c in selected], ["c0", "c1"])
        self.assertEqual(added, ["c0"])

    def test_unrelated_or_other_source_not_added_as_context(self):
        first = claim("c0", "特定人群应先记录状态。", "对于特定人群应先记录状态", chunk="p2")
        second = claim("c1", "这些人群可按情况调整。", "对于特定人群应先记录状态，再按情况调整。")
        selected, added = A.retain_context([first, second], ["c1"])
        self.assertEqual([c["claim_id"] for c in selected], ["c1"])
        self.assertEqual(added, [])


if __name__ == "__main__":
    unittest.main()
