# -*- coding: utf-8 -*-
"""Offline regression for the new-only paths, run entry point, and directory constraints."""
from __future__ import annotations

from contextlib import redirect_stdout
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import common as C
import evaluate as E

spec = importlib.util.spec_from_file_location("final_v2_entry", ROOT / "run_final_v2.py")
ENTRY = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ENTRY)


class TestStandalone(unittest.TestCase):
    def test_data_paths_and_question_shape(self):
        for path in (C.QUESTIONS_PATH, C.PAGES_PATH, C.CONFIG_PATH):
            self.assertTrue(path.is_relative_to(ROOT))
            self.assertTrue(path.is_file())
        for question in C.load_questions()["questions"]:
            self.assertEqual(set(question), {"id", "question", "type"})
        ids = {q["id"] for q in C.load_questions()["questions"]}
        split = C.load_split()["splits"]
        self.assertEqual(ids, set(split["dev"]) | set(split["heldout"]))
        self.assertFalse(set(split["dev"]) & set(split["heldout"]))

    def test_project_does_not_contain_previous_directories(self):
        for name in ("审核版_v1", "审核版_v2", "audit", "demo"):
            self.assertFalse((ROOT / name).exists())
        for name in ("align.py", "evaluation_policy.py", "gold_index.py", "make_bundle.py"):
            self.assertFalse((ROOT / "src" / name).exists())

    def test_missing_keys_stops_before_result_creation(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "new"
            with patch.dict(ENTRY.os.environ, {}, clear=True), \
                    patch.object(ENTRY.subprocess, "run") as run, \
                    self.assertRaisesRegex(SystemExit, "DEEPSEEK_API_KEY"):
                ENTRY.repair_c(Path(tmp), output, 4, 300)
            self.assertFalse(output.exists())
            run.assert_not_called()

    def test_repair_runs_only_c_judge_and_new_summary(self):
        with TemporaryDirectory() as tmp:
            artifacts, output = Path(tmp) / "artifacts", Path(tmp) / "output"
            artifacts.mkdir()
            qids = C.load_split()["splits"]["heldout"]
            rows = [{"question_id": qid, "decision": {"action": "answer", "rule": "QA_answer"}} for qid in qids]
            for name in ENTRY.A_B_ARTIFACTS:
                C.write_jsonl(artifacts / name, rows)

            def invoke(args, **kwargs):
                script = Path(args[2]).name
                if script == "abstain.py":
                    C.write_jsonl(Path(args[args.index("--out") + 1]), rows)
                elif script == "judge.py":
                    C.write_jsonl(Path(args[args.index("--out") + 1]), [
                        {**r, "evidence_judgment": {"status": "valid"}} for r in rows])
                return Mock(returncode=0)

            with patch.dict(ENTRY.os.environ, {"DEEPSEEK_API_KEY": "mock", "DASHSCOPE_API_KEY": "mock"}), \
                    patch.object(ENTRY.subprocess, "run", side_effect=invoke) as run, redirect_stdout(io.StringIO()):
                ENTRY.repair_c(artifacts, output, 4, 300)
            self.assertEqual([Path(c.args[0][2]).name for c in run.call_args_list],
                             ["abstain.py", "judge.py", "evaluate.py"])
            for name in ENTRY.A_B_ARTIFACTS:
                self.assertEqual((output / name).read_bytes(), (artifacts / name).read_bytes())
            gate_args = run.call_args_list[0].args[0]
            self.assertEqual(Path(gate_args[gate_args.index("--run") + 1]), artifacts / "A_verified.jsonl")
            self.assertFalse((output / "C_old_judged_v2.jsonl").exists())
            for call in run.call_args_list:
                self.assertNotIn("--point-policy", call.args[0])

    def test_missing_and_duplicate_heldout_records_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.jsonl"
            C.write_jsonl(path, [{"question_id": "Q001"}])
            with self.assertRaises(SystemExit):
                ENTRY.require_heldout(path)

    def test_summary_uses_only_new_evaluator(self):
        with TemporaryDirectory() as tmp:
            judged = Path(tmp) / "judged"
            judged.mkdir()
            for arm in ENTRY.ARMS:
                (judged / f"{arm}_judged_v2.jsonl").write_text("{}\n")
            with patch.object(ENTRY.subprocess, "run") as run, redirect_stdout(io.StringIO()):
                ENTRY.summarize(judged, Path(tmp) / "summary")
            args = run.call_args.args[0]
            self.assertNotIn("--point-policy", args)
            self.assertNotIn("--baseline", args)
            self.assertEqual(run.call_args.kwargs["cwd"], ROOT)

    def test_complete_final_outputs_and_recorded_files_are_preserved(self):
        final = ROOT / ENTRY.DEFAULT_ARTIFACTS
        self.assertFalse((ROOT / "inputs").exists())
        manifest = json.loads((final / "artifact_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["model_calls_during_reorganization"], 0)
        self.assertEqual(manifest["schema_version"], "final_v2_complete_outputs")
        for name, stage in manifest["stages"].items():
            with self.subTest(stage=name):
                data = (final / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), stage["sha256"])
                self.assertEqual(len(ENTRY.require_heldout(final / name)), 55)
        for relocation in manifest["relocations"].values():
            with self.subTest(path=relocation["path"]):
                self.assertEqual(hashlib.sha256((final / relocation["path"]).read_bytes()).hexdigest(),
                                 relocation["sha256"])
        self.assertEqual(manifest["summary"], "summary_required/run_metrics.json")
        self.assertTrue((final / manifest["summary"]).is_file())
        self.assertTrue((final / "source_demo/index.html").is_file())

    def test_final_required_coverage_summary_matches_records_and_other_four_metrics(self):
        final = ROOT / ENTRY.DEFAULT_ARTIFACTS
        manifest = json.loads((final / "artifact_manifest.json").read_text(encoding="utf-8"))
        saved = json.loads((final / manifest["summary"]).read_text(encoding="utf-8"))
        recomputed = E.eval_runs({arm: final / f"{arm}_judged_v2.jsonl" for arm in ENTRY.ARMS},
                                 C.load_config(), split="heldout")
        recomputed["retrieval_at_genk"] = {name: E.eval_retrieval(name, 16, "heldout")
                                          for name in ("page", "para")}
        self.assertEqual(saved, recomputed)
        self.assertEqual((final / "summary_required/report_runs.md").read_text(encoding="utf-8"),
                         E.runs_report(recomputed))
        self.assertEqual(saved["coverage_policy"]["required_questions"], 46)
        for arm, numerator in (("A", 46), ("B", 46), ("C", 43)):
            with self.subTest(arm=arm):
                current = saved["arms"][arm]
                self.assertEqual(current["metric_details"]["coverage_v2"],
                                 {"numerator": numerator, "denominator": 46, "excluded_questions": 9})
                self.assertEqual(current["coverage_v2"], round(numerator / 46, 4))
        diagnostic = saved["arms"]["C"]["evidence_v2"]
        self.assertEqual(diagnostic["coverage_v2_unanswered_required_question_ids"], ["Q030", "Q046", "Q051"])
        self.assertEqual(diagnostic["coverage_v2_answered_excluded_question_ids"], ["Q053", "Q055", "Q056"])
        self.assertEqual(diagnostic["answered_count"], 46)

    def test_generation_and_b_stage_views_preserve_real_outputs(self):
        final = ROOT / ENTRY.DEFAULT_ARTIFACTS
        generated = C.read_jsonl(final / "A.jsonl")
        verified = C.read_jsonl(final / "A_verified.jsonl")
        a_judged = C.read_jsonl(final / "A_judged_v2.jsonl")
        b = C.read_jsonl(final / "B.jsonl")
        b_judged = C.read_jsonl(final / "B_judged_v2.jsonl")
        for a, av, aj, b, bj in zip(generated, verified, a_judged, b, b_judged):
            with self.subTest(question=av["question_id"]):
                expected_a = copy.deepcopy(av)
                expected_a.pop("verification_mode", None)
                for claim in expected_a["claims"]:
                    claim.pop("verification", None)
                self.assertEqual(a, expected_a)
                self.assertEqual(a["answer"], aj["answer"])
                self.assertEqual(av["claims"], aj["claims"])
                expected_b = copy.deepcopy(bj)
                expected_b.pop("evidence_judgment", None)
                expected_b["models"].pop("judge_v2", None)
                self.assertEqual(b, expected_b)
                self.assertEqual(b["claims"], [claim for claim in av["claims"]
                                              if C.claim_is_supported(claim)])

    def test_cli_uses_final_artifacts_not_external_inputs(self):
        with patch.object(sys, "argv", ["run_final_v2", "repair-c", "--output", "results/new_run"]), \
                patch.object(ENTRY, "repair_c") as repair:
            ENTRY.main()
        repair.assert_called_once_with(ROOT / "results/final", ROOT / "results/new_run", 4, 300)

    def test_repair_requires_all_stage_outputs_before_creation(self):
        with TemporaryDirectory() as tmp:
            artifacts, output = Path(tmp) / "artifacts", Path(tmp) / "output"
            artifacts.mkdir()
            rows = [{"question_id": qid} for qid in C.load_split()["splits"]["heldout"]]
            for name in ENTRY.A_B_ARTIFACTS:
                if name != "B.jsonl":
                    C.write_jsonl(artifacts / name, rows)
            with patch.object(ENTRY, "require_keys"), \
                    patch.object(ENTRY.subprocess, "run") as run, self.assertRaises(SystemExit):
                ENTRY.repair_c(artifacts, output, 4, 300)
            self.assertFalse(output.exists())
            run.assert_not_called()

    def test_judge_cli_preserves_stage_outputs_and_judges_all_arms(self):
        with TemporaryDirectory() as tmp:
            artifacts, output = Path(tmp) / "artifacts", Path(tmp) / "output"
            artifacts.mkdir()
            names = ("A.jsonl", "A_verified.jsonl", "B.jsonl", "C.jsonl")
            rows = [{"question_id": qid} for qid in C.load_split()["splits"]["heldout"]]
            for name in names:
                C.write_jsonl(artifacts / name, rows)
            with patch.object(sys, "argv", ["run_final_v2", "judge", "--artifacts", str(artifacts),
                                              "--output", str(output)]), \
                    patch.object(ENTRY, "require_keys") as keys, \
                    patch.object(ENTRY, "judge_one") as judge, patch.object(ENTRY, "summarize") as summary:
                ENTRY.main()
            keys.assert_called_once_with(("judge",))
            self.assertEqual([call.args[2] for call in judge.call_args_list], ["A", "B", "C"])
            for name in names:
                self.assertEqual((output / name).read_bytes(), (artifacts / name).read_bytes())
            summary.assert_called_once_with(output, output / "summary")

    def test_spans_match_original_page_text(self):
        spans = json.loads((ROOT / "data/evidence_spans.json").read_text())["questions"]
        pages = C.load_pages()
        for items in spans.values():
            for span in items:
                page = pages[span["source_id"]][span["pdf_page"] - 1]
                self.assertEqual(page[span["start"]:span["end"]], span["quote"])

    def test_chunks_have_source_provenance(self):
        for name in ("page", "para"):
            for chunk in C.read_jsonl(C.CORPUS / f"chunks_{name}.jsonl"):
                self.assertRegex(chunk["document_sha256"], r"^[0-9a-f]{64}$")
                self.assertTrue(chunk["document_version"])


if __name__ == "__main__":
    unittest.main()
