# -*- coding: utf-8 -*-
"""Generation arms: A (plain RAG), A0 (closed-book control), A_stub (copy-passage shortcut baseline).

Three modes
-----------
1. Default: call the chat completions endpoint of the **generator** role in `config.json`,
   using that role's temperature; responses are cached by a hash of (model, temperature, prompt).
2. `--closed-book`: provide no retrieval results and ask the model directly (A0 arm). This is a
   **contamination control**: the four guidelines are widely used 2023 public documents that the
   model may have seen in pretraining; without this arm, claim_support from memory rather than
   evidence cannot be ruled out.
3. `--stub top1`: no API call; use the top-1 chunk text as the answer (with a [1] citation).
   This is the ALCE §3.4 “copy passage” shortcut baseline, used to verify the metrics cannot be
   gamed and as a smoke path without an API.

Discipline constraints
----------------------
This script uses only the new-version questions and retrieval passages; it never reads preset
answers or independent judge outputs.

Output
------
runs/{run_id}.jsonl   claim-level log conforming to schemas/run_log.schema.json
                      (verification left blank for verify.py to fill; cost records this arm's generation usage)

Usage
-----
python src/generate.py --retrieval runs/retrieval_page.jsonl --run-id A_stub --stub top1
python src/generate.py --retrieval runs/retrieval_page.jsonl --run-id A_seed1
python src/generate.py --retrieval runs/retrieval_page.jsonl --run-id A0_seed1 --closed-book
python src/generate.py --retrieval runs/retrieval_page.jsonl --run-id A_dev --split dev
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import runlog

CITE_RE = re.compile(r"\[(\d+)\]")
SENT_SPLIT = re.compile(r"[。！？；]+(?:\s*\[\d+\])*")
LINE_END = re.compile(r"(?:\[\d+\]|[。！？；])\s*$")
LIST_MARKER = re.compile(
    r"^(?:[-*+]\s+|[•·▪◦‣⁃●○]\s*|"
    r"(?:\d+|[零〇一二三四五六七八九十百千万两]+)(?:、|[.．](?!\d))\s*|"
    r"[（(](?:\d+|[零〇一二三四五六七八九十百千万两]+)[）)]\s*|"
    r"(?:\d+|[零〇一二三四五六七八九十百千万两]+)[）)]\s*)")

PROMPT = """你是严格依据给定资料作答的助手。只能使用【资料】中的内容，不得使用资料以外的知识。

【资料】
{passages}

【问题】{question}

【要求】
1. 用中文回答，句子尽量简短。
2. 只把有资料依据的句子写在【回答】里，每句末尾用 [编号] 标注来源，可标注多个，例如 [1][3]。
3. 不要给出个人用药、剂量或诊断结论。
4. 资料没有覆盖的内容（例如资料未涉及的具体方案、个人用药调整、超出资料范围的问题），不要编造，也不要用通用建议顶替，另起一节【未覆盖】逐条说明资料缺什么；这一节不标引用编号。
5. 【未覆盖】只写资料没有回答什么，不要重复【回答】里的句子；若资料已完整回答，只写“【未覆盖】无”。

【回答】"""

CLOSED_BOOK_PROMPT = """你是营养与慢病食养方面的助手。请直接回答下面的问题。

【问题】{question}

【要求】
1. 用中文回答，句子尽量简短。
2. 如果你不确定，就写“无法确定”，不要猜测。
3. 不要给出个人用药、剂量或诊断结论。

【回答】"""


def build_prompt(question: str, retrieved: list[dict]) -> str:
    blocks = []
    for ch in retrieved:
        title = f"《{ch['source_id']}》第{ch['pdf_page']}页"
        if ch.get("printed_page"):
            title += f"（正文第{ch['printed_page']}页）"
        if ch.get("header"):
            title += f"｜表头：{ch['header']}"
        blocks.append(f"[{ch['rank']}] {title}\n{ch.get('text') or ch.get('search_text', '')}")
    return PROMPT.format(passages="\n\n".join(blocks), question=question)


DEFAULT_REQUEST_TIMEOUT = 120

# Retryable call failures: OSError covers URLError, socket.timeout, TimeoutError and
# ConnectionError; HTTPException covers RemoteDisconnected, IncompleteRead and similar
# mid-connection drops; ValueError / KeyError cover truncated responses whose JSON lacks fields.
RETRY_ERRORS = (OSError, http.client.HTTPException, ValueError, KeyError)


class LLM:
    """Call the model for one role and record token usage.

    `role` must be one of generator / verifier / judge; each role reads its own model,
    api_base, api_key_env and temperature, making “the generator grades itself” structurally
    impossible. Usage is accumulated per role and serves only as a run-cost record.
    """

    def __init__(self, cfg: dict, role: str, *, request_timeout: int = DEFAULT_REQUEST_TIMEOUT):
        self.cfg = cfg
        self.role = role
        self.request_timeout = request_timeout
        self.rc = C.role_cfg(cfg, role)
        self.model = self.rc["model"]
        self.temperature = self.rc.get("temperature", 0)
        self.cache_dir = C.RUNS / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.usage = C.empty_usage()

    def _bump(self, *, calls=0, cache_hits=0, pt=0, ct=0, elapsed=0.0) -> None:
        u = self.usage
        u["calls"] += calls
        u["cache_hits"] += cache_hits
        u["prompt_tokens"] += pt
        u["completion_tokens"] += ct
        u["elapsed_s"] = round(u["elapsed_s"] + elapsed, 3)
        slot = u["by_role"].setdefault(self.role, {
            "model": self.model, "calls": 0, "cache_hits": 0,
            "prompt_tokens": 0, "completion_tokens": 0})
        slot["calls"] += calls
        slot["cache_hits"] += cache_hits
        slot["prompt_tokens"] += pt
        slot["completion_tokens"] += ct

    def take_usage(self) -> dict:
        """Return and reset the current accumulated usage (per-question, for writing into each record)."""
        out = self.usage
        self.usage = C.empty_usage()
        return out

    def chat(self, prompt: str) -> str:
        key = C.sha256_text(f"{self.role}|{self.model}|{self.temperature}|{prompt}")
        cache = self.cache_dir / f"{key}.json"
        if cache.exists():
            blob = json.loads(cache.read_text(encoding="utf-8"))
            usage = blob.get("usage") or {}
            # Cache hits do not count as calls but still count tokens; otherwise the cost table would underestimate the real budget
            self._bump(cache_hits=1,
                       pt=usage.get("prompt_tokens", 0),
                       ct=usage.get("completion_tokens", 0))
            return blob["text"]
        api_base = (self.rc.get("api_base") or "").strip()
        if not api_base.startswith(("http://", "https://")):
            raise SystemExit(
                f"[{self.role}] config.json 的 models.{self.role}.api_base 尚未填写有效 URL"
                f"（当前为 {api_base!r}）；请填入该模型的 OpenAI 兼容端点，"
                f"或使用 --stub / --heuristic 跑离线冒烟")
        api_key = os.environ.get(self.rc["api_key_env"], "")
        if not api_key:
            raise SystemExit(
                f"[{self.role}] 环境变量 {self.rc['api_key_env']} 未设置；"
                f"或使用 --stub / --heuristic 跑离线冒烟")
        body = json.dumps({
            "model": self.model,
            "temperature": self.temperature,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            self.rc["api_base"].rstrip("/") + "/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        last = None
        for attempt in range(3):
            t0 = time.time()
            try:
                with urllib.request.urlopen(req, timeout=self.request_timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                text = data["choices"][0]["message"]["content"]
                usage = data.get("usage") or {}
                rec = {"text": text, "role": self.role, "model": self.model,
                       "usage": {"prompt_tokens": usage.get("prompt_tokens", 0),
                                 "completion_tokens": usage.get("completion_tokens", 0)}}
                cache.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                self._bump(calls=1,
                           pt=usage.get("prompt_tokens", 0),
                           ct=usage.get("completion_tokens", 0),
                           elapsed=time.time() - t0)
                return text
            except RETRY_ERRORS as exc:
                last = exc
                time.sleep(1.5 * (attempt + 1))
        raise SystemExit(f"[{self.role}] 调用失败：{last}")



def _answer_blocks(answer: str) -> list[str]:
    """Build blocks from list items, blank lines, and finished ordinary lines, preserving natural continuations."""
    blocks, lines = [], []
    in_list = False
    for raw in answer.splitlines():
        line = raw.strip()
        if not line:
            if lines:
                blocks.append("\n".join(lines))
                lines = []
            in_list = False
            continue
        marker = LIST_MARKER.match(line)
        if marker:
            if lines:
                blocks.append("\n".join(lines))
            lines = [line[marker.end():]]
            in_list = True
            continue
        # Standalone citations attach only to the immediately preceding block and do not propagate to earlier sentences.
        if not CITE_RE.sub("", line).strip():
            if lines:
                lines.append(raw)
            elif blocks:
                blocks[-1] += "\n" + raw
            continue
        if lines and LINE_END.search(lines[-1]) and not (in_list and raw[:1].isspace()):
            blocks.append("\n".join(lines))
            lines = []
            in_list = False
        lines.append(raw)
    if lines:
        blocks.append("\n".join(lines))
    return blocks


LIMIT_HEADER = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:【\s*未覆盖(?:内容)?\s*】|未覆盖(?:内容)?\s*[:：])\s*(.*)$")
ANSWER_HEADER = re.compile(r"^\s*(?:#{1,6}\s*)?【\s*回答\s*】\s*$")
EMPTY_LIMITS = ("无", "（无）", "(无)", "没有", "暂无", "无。")


def split_limitations(answer: str) -> tuple[str, list[str]]:
    """Separate the 【未覆盖】 (not-covered) statement from verifiable claims.

    A sentence like “the material does not mention X” holds precisely because **no** supporting
    passage exists; sent to span verification with ordinary claims it would always be judged
    insufficient and dropped, systematically deleting admissions of missing coverage. So it is
    split out here: it only describes the boundary of retrieval results and enters neither
    verification nor dropping.
    """
    head: list[str] = []
    raw_limits: list[str] = []
    in_limit = False
    for raw in answer.splitlines():
        if not in_limit and ANSWER_HEADER.match(raw):
            continue
        header = LIMIT_HEADER.match(raw)
        if header:
            in_limit = True
            rest = header.group(1).strip()
            if rest:
                raw_limits.append(rest)
            continue
        (raw_limits if in_limit else head).append(raw)

    limits: list[str] = []
    for line in raw_limits:
        text = LIST_MARKER.sub("", line.strip())
        text = CITE_RE.sub("", text).strip(" \t：:；;。")
        if text and text not in EMPTY_LIMITS:
            limits.append(text)
    return "\n".join(head), limits


def split_answer_with_limitations(answer: str) -> tuple[list[dict], list[str]]:
    body, limitations = split_limitations(answer)
    return split_answer(body), limitations


def split_answer(answer: str) -> list[dict]:
    out, idx = [], 0
    for block in _answer_blocks(answer):
        start = 0
        # The boundary includes the whole citation group after sentence-final punctuation so citations do not spill into the next sentence.
        ends = [m.end() for m in SENT_SPLIT.finditer(block)] + [len(block)]
        for end in ends:
            raw = block[start:end]
            start = end
            cites = sorted({int(x) for x in CITE_RE.findall(raw)})
            text = CITE_RE.sub("", raw).strip()
            if not text:
                continue
            out.append({"claim_id": f"c{idx}", "sentence_idx": idx, "text": text, "citations": cites})
            idx += 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--retrieval", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--stub", default="", choices=["", "top1"])
    ap.add_argument("--closed-book", action="store_true",
                    help="A0 臂：不提供检索结果，用于污染对照")
    ap.add_argument("--split", default="all", choices=["all", "dev", "heldout"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--request-timeout", type=int, default=DEFAULT_REQUEST_TIMEOUT,
                    help="每次生成请求的网络超时秒数（默认 %(default)s）")
    args = ap.parse_args()
    if args.request_timeout <= 0:
        ap.error("--request-timeout 必须为正整数")

    cfg = C.load_config()
    bank = C.load_questions()
    meta = C.questions_meta(bank, cfg)
    chunk_text = runlog.load_chunk_texts()
    rows = C.read_jsonl(Path(args.retrieval))
    keep = C.split_ids(args.split)
    if keep is not None:
        rows = [r for r in rows if r["question_id"] in keep]
    if args.limit:
        rows = rows[: args.limit]
    llm = None if args.stub else LLM(cfg, "generator", request_timeout=args.request_timeout)
    arm = "A0" if args.closed_book else "A"

    out_rows = []
    for idx, row in enumerate(rows, 1):
        retrieved = []
        for ch in row["retrieved"][: cfg["gen_k"]]:
            item = dict(ch)
            item["text"] = chunk_text.get(ch["chunk_id"], "")
            retrieved.append(item)

        if args.stub == "top1":
            segs = [retrieved[0]["text"][s:e] for s, e in C.sent_spans(retrieved[0]["text"])]
            answer = "".join(s + "[1]" for s in segs) if segs else retrieved[0]["text"] + "[1]"
        else:
            prompt = (CLOSED_BOOK_PROMPT.format(question=row["question"])
                      if args.closed_book else build_prompt(row["question"], retrieved))
            try:
                answer = llm.chat(prompt)
            except SystemExit as exc:
                raise SystemExit(f"{exc}；题号={row['question_id']}（{idx}/{len(rows)}）") from None

        # A0 provides no passages, so the log omits retrieval results (citation numbers would point nowhere)
        logged = [] if args.closed_book else retrieved
        rec = runlog.base_record(args.run_id, arm, meta, cfg, row["question_id"],
                                 logged, 0 if args.closed_book else cfg["gen_k"])
        claims, limitations = split_answer_with_limitations(answer)
        rec["answer"] = answer
        rec["claims"] = claims
        rec["limitations"] = limitations
        rec["cost"] = llm.take_usage() if llm else C.empty_usage()
        out_rows.append(rec)

    out = C.RUNS / f"{args.run_id}.jsonl"
    C.write_jsonl(out, out_rows)
    mode = "stub:top1" if args.stub else ("closed-book" if args.closed_book else "rag")
    tot = C.empty_usage()
    for r in out_rows:
        C.merge_usage(tot, r["cost"])
    extra = (f"；generator={cfg['models']['generator']['model']}，API 调用 {tot['calls']} 次，"
             f"缓存命中 {tot['cache_hits']} 次，tokens {tot['prompt_tokens']}+{tot['completion_tokens']}"
             ) if llm else ""
    print(f"写入 {out.name}：{len(out_rows)} 题（split={args.split}），arm={arm}，模式={mode}{extra}")


if __name__ == "__main__":
    main()
