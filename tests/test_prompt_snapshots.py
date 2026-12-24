# -*- coding: utf-8 -*-
"""Offline consistency check of the actual prompt snapshots; parses only the AST and imports no runtime module."""
from __future__ import annotations

import ast
from pathlib import Path
from string import Formatter
import unittest

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = (
    ("generate.py", "PROMPT", "generator.txt", {"passages", "question"}),
    ("generate.py", "CLOSED_BOOK_PROMPT", "generator_closed_book.txt", {"question"}),
    ("verify.py", "PROMPT", "verifier.txt", {"passage", "hints", "claim"}),
    ("abstain.py", "ANSWER_CHECK_PROMPT", "answer_check.txt",
     {"question", "question_requests", "claims"}),
    ("abstain.py", "RECOVERY_PROMPT", "evidence_recovery.txt",
     {"question", "missing", "evidence"}),
    ("judge.py", "EVIDENCE_PROMPT", "judge.txt", {"question", "evidence", "answer", "claims"}),
)


def read_prompt_constant(source: str, name: str) -> str:
    path = ROOT / "src" / source
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    values = [ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == name
                      for target in node.targets)]
    if len(values) != 1 or not isinstance(values[0], str):
        raise AssertionError(f"{source}.{name} 必须恰有一个顶层字符串常量")
    return values[0]


class TestPromptSnapshots(unittest.TestCase):
    def test_snapshots_match_code_constants_exactly(self):
        for source, name, filename, _ in PROMPTS:
            with self.subTest(prompt=f"{source}.{name}", snapshot=filename):
                prompt = read_prompt_constant(source, name)
                self.assertEqual((ROOT / "prompts" / filename).read_bytes(), prompt.encode("utf-8"))

    def test_placeholder_sets(self):
        for source, name, filename, expected in PROMPTS:
            texts = (read_prompt_constant(source, name),
                     (ROOT / "prompts" / filename).read_text(encoding="utf-8"))
            for origin, text in zip(("code", "snapshot"), texts):
                with self.subTest(snapshot=filename, origin=origin):
                    fields = {field for _, field, _, _ in Formatter().parse(text) if field is not None}
                    self.assertEqual(fields, expected)

    def test_snapshots_format_with_only_declared_variables(self):
        for source, name, filename, fields in PROMPTS:
            with self.subTest(snapshot=filename):
                values = {field: f"合成输入_{field}" for field in fields}
                snapshot = (ROOT / "prompts" / filename).read_text(encoding="utf-8")
                rendered = snapshot.format(**values)
                self.assertEqual(rendered, read_prompt_constant(source, name).format(**values))
                for value in values.values():
                    self.assertIn(value, rendered)


if __name__ == "__main__":
    unittest.main()
