#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""final_v2 entry point: run the revised C, the independent judge, and the five-metric summary."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ARMS = ("A", "B", "C")
DEFAULT_ARTIFACTS = "results/final"
A_B_ARTIFACTS = ("A.jsonl", "A_verified.jsonl", "B.jsonl",
                "A_judged_v2.jsonl", "B_judged_v2.jsonl")


def local_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def summarize(judged: Path, output: Path) -> None:
    for arm in ARMS:
        if not (judged / f"{arm}_judged_v2.jsonl").is_file():
            raise SystemExit(f"缺少新版 judge 结果：{arm}")
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        sys.executable, "-B", str(ROOT / "src/evaluate.py"), "--split", "heldout",
        "--retrieval", "page,para", "--output-dir", str(output), "--runs",
        ",".join(f"{arm}={judged / (arm + '_judged_v2.jsonl')}" for arm in ARMS),
    ], cwd=ROOT, check=True)
    print(f"五项指标报告：{output / 'report_runs.md'}", flush=True)


def require_keys(roles: tuple[str, ...]) -> None:
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    missing = [cfg["models"][role]["api_key_env"] for role in roles
               if not os.environ.get(cfg["models"][role]["api_key_env"])]
    if missing:
        raise SystemExit("当前终端未设置：" + ", ".join(missing) + "；未生成新结果。")


def require_heldout(path: Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(f"缺少阶段产物：{path}")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    split = json.loads((ROOT / "corpus/split.json").read_text(encoding="utf-8"))
    heldout = set(split["splits"]["heldout"])
    if len(rows) != len(heldout) or {r["question_id"] for r in rows} != heldout:
        raise SystemExit(f"阶段产物缺题、重复或不属于完整 held-out：{path}")
    return rows


def judge_one(source: Path, output: Path, arm: str, workers: int, timeout: int) -> None:
    with (output / f"{arm}_judge.log").open("x", encoding="utf-8") as log:
        subprocess.run([
            sys.executable, "-B", str(ROOT / "src/judge.py"), "--run", str(source),
            "--out", str(output / f"{arm}_judged_v2.jsonl"), "--workers", str(workers),
            "--request-timeout", str(timeout),
        ], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)


def repair_c(artifacts: Path, output: Path, workers: int, timeout: int) -> None:
    """Continue to C from the archived A generation/verification outputs and keep the full stage outputs of the experiment."""
    require_keys(("verifier", "judge"))
    for name in A_B_ARTIFACTS:
        require_heldout(artifacts / name)
    source = artifacts / "A_verified.jsonl"
    rows = require_heldout(source)
    if output.exists():
        raise SystemExit(f"输出已存在，禁止覆盖：{output}")
    output.mkdir(parents=True)
    for name in A_B_ARTIFACTS:
        shutil.copy2(artifacts / name, output / name)
    c_run = output / "C.jsonl"
    print(f"C 门控与证据复查：{len(rows)}题；输出：{output}", flush=True)
    with (output / "C_gate.log").open("x", encoding="utf-8") as log:
        subprocess.run([
            sys.executable, "-B", str(ROOT / "src/abstain.py"), "--run", str(source),
            "--run-id", output.name + "_C", "--out", str(c_run),
            "--request-timeout", str(timeout),
        ], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    fixed = require_heldout(c_run)
    failed = [r["question_id"] for r in fixed
              if r.get("decision", {}).get("rule") == "QA_invalid_answer_check"]
    if failed:
        raise SystemExit(f"C 门控或复查失败：{failed}；未运行 judge，请查看 C_gate.log。")
    print(f"C 已完成，启动 {workers} 并发独立 judge。", flush=True)
    judge_one(c_run, output, "C", workers, timeout)
    summarize(output, output / "summary")
    judged = require_heldout(output / "C_judged_v2.jsonl")
    invalid = [r["question_id"] for r in judged if r.get("evidence_judgment", {}).get("status") != "valid"]
    if invalid:
        raise SystemExit(f"judge 无效题：{invalid}；不能宣称复评完整。")
    print("新版 C 与 judge 已完成；报告仅含五项指标和必要诊断。", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("repair-c", "judge", "summary"))
    parser.add_argument("--artifacts", default=DEFAULT_ARTIFACTS,
                        help="完整实验的阶段产物目录（默认 %(default)s），不是外部数据输入")
    parser.add_argument("--judged", default="", help="summary 使用的新结果目录")
    parser.add_argument("--output", default="")
    parser.add_argument("--workers", type=int, default=4, help="judge 并发数；C 门控顺序执行")
    parser.add_argument("--request-timeout", type=int, default=300)
    args = parser.parse_args()
    if args.workers <= 0 or args.request_timeout <= 0:
        parser.error("workers 与 timeout 必须为正整数")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = local_path(args.output or f"results/{args.action}_{stamp}")
    if args.action == "summary":
        if not args.judged:
            parser.error("summary 需要 --judged 指定新版结果目录")
        summarize(local_path(args.judged), output)
    elif args.action == "repair-c":
        repair_c(local_path(args.artifacts), output, args.workers, args.request_timeout)
    else:
        require_keys(("judge",))
        artifacts = local_path(args.artifacts)
        for name in ("A.jsonl", "A_verified.jsonl", "B.jsonl", "C.jsonl"):
            require_heldout(artifacts / name)
        if output.exists():
            parser.error("输出目录已存在，禁止覆盖")
        output.mkdir(parents=True)
        for name in ("A.jsonl", "A_verified.jsonl", "B.jsonl", "C.jsonl"):
            shutil.copy2(artifacts / name, output / name)
        for arm in ARMS:
            judge_one(artifacts / f"{arm}.jsonl", output, arm, args.workers, args.request_timeout)
        summarize(output, output / "summary")


if __name__ == "__main__":
    main()
