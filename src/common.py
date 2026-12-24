# -*- coding: utf-8 -*-
"""final_v2 shared utilities: questions, source text, chunking, and basic measures.

Design constraints (dictated by the page text):
- `data/pages.json` has all whitespace removed (no newlines, no spaces), so sentence boundaries
  can only rely on punctuation and table row boundaries cannot be recovered (no separator
  between rows). See the top of `chunking.py` for the chunking strategy.
- All offsets index characters of that PDF's physical page text; `end` is exclusive.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

D9 = Path(__file__).resolve().parent.parent
PROJECT = D9
QUESTIONS_PATH = D9 / "data" / "questions.json"
PAGES_PATH = D9 / "data" / "pages.json"
CONFIG_PATH = D9 / "config.json"

CORPUS = D9 / "corpus"
RUNS = D9 / "runs"
RESULTS = D9 / "results"
for _p in (CORPUS, RUNS, RESULTS):
    _p.mkdir(parents=True, exist_ok=True)

WS = re.compile(r"\s+")
SENT_END = "。！？；!?;"
SENT_END_RE = re.compile(r"[。！？；!?;]")


def norm(s: str) -> str:
    return WS.sub("", s or "")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


ROLES = ("generator", "verifier", "judge")


def role_cfg(cfg: dict, role: str) -> dict:
    """Return the model configuration for one role.

    The course's evaluation discipline requires “never let the generator judge itself”, so
    generator / verifier / judge are configured independently and callers must name the role.
    """
    if role not in ROLES:
        raise ValueError(f"未知角色 {role}；可选 {ROLES}")
    models = cfg.get("models") or {}
    if role not in models:
        raise SystemExit(f"config.json 的 models 缺少角色 {role}")
    return models[role]


def model_roles(cfg: dict) -> dict:
    """Write into the run log which model each role used (log the model version and its role)."""
    models = cfg.get("models") or {}
    return {r: (models.get(r) or {}).get("model") for r in ROLES}


def judge_is_independent(cfg: dict) -> bool:
    """Whether the judge is independent of the generator and verifier.

    The course requires "never let the generator judge itself", but letting the verifier also
    judge is just as fatal: B drops sentences by the verifier's verdicts and then grades them
    with it, so the error is structurally driven to zero (the judge grades what it wrote).
    Hence the judge must differ from both the generator and the verifier.
    """
    m = model_roles(cfg)
    gen = m.get("generator")
    ver = m.get("verifier")
    jud = m.get("judge")
    return bool(gen) and bool(ver) and bool(jud) and ver != gen and jud != gen and jud != ver


def load_questions() -> dict:
    """New-version questions contain only the question text and document sources, with no preset answers or rubric."""
    return json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- dev / held-out
SPLIT_PATH = CORPUS / "split.json"


def load_split() -> dict:
    """Return {"dev": [qid...], "heldout": [qid...]}; raise if the split has not been generated."""
    if not SPLIT_PATH.exists():
        raise SystemExit(f"缺少冻结拆分文件 {SPLIT_PATH}")
    return json.loads(SPLIT_PATH.read_text(encoding="utf-8"))


def split_ids(name: str) -> set[str] | None:
    """name ∈ {dev, heldout, all}; all returns None meaning no filter."""
    if name == "all":
        return None
    sp = load_split()
    if name not in sp["splits"]:
        raise SystemExit(f"未知子集 {name}；可选 dev / heldout / all")
    return set(sp["splits"][name])


def load_pages() -> dict:
    return json.loads(PAGES_PATH.read_text(encoding="utf-8"))["pages"]


def questions_meta(questions: dict, cfg: dict) -> dict:
    """Record the data fingerprint of the new-version questions; never reference any old graded bank."""
    return {
        "bank_version": questions.get("version", "final_v2"),
        "bank_sha256": sha256_file(QUESTIONS_PATH),
        "bank_title": questions.get("title", ""),
    }


VERIFICATION_VERDICTS = ("entailed", "contradicted", "insufficient")


def verification_verdict(verification: dict | None) -> str | None:
    """Read the new-version three-way verification verdicts."""
    verdict = (verification or {}).get("verdict")
    return verdict if verdict in VERIFICATION_VERDICTS else None


def claim_is_supported(claim: dict) -> bool:
    verification = claim.get("verification") or {}
    verdict = verification_verdict(verification)
    return (verification.get("quote_exact_match") is True
            and verdict == "entailed" and verification.get("semantic_verdict") == "entailed")


def char_bigrams(s: str) -> list[str]:
    s = norm(s)
    if len(s) < 2:
        return [s] if s else []
    return [s[i:i + 2] for i in range(len(s) - 1)]


def sent_spans(text: str) -> list[tuple[int, int]]:
    """Split sentences on Chinese sentence-final punctuation; return a list of (start, end) covering the full text without gaps."""
    spans, start = [], 0
    for m in SENT_END_RE.finditer(text):
        end = m.end()
        if end - start >= 2:
            spans.append((start, end))
        start = end
    if len(text) - start >= 2:
        spans.append((start, len(text)))
    return spans


def split_long(text: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    """Hard-split overlong segments at commas, cutting semantics as little as possible."""
    if end - start <= max_chars:
        return [(start, end)]
    cuts, cur = [], start
    while end - cur > max_chars:
        window = text[cur:cur + max_chars]
        pos = max(window.rfind("，"), window.rfind("、"), window.rfind(","), window.rfind("："))
        cut = cur + (pos + 1 if pos >= max_chars // 2 else max_chars)
        cuts.append((cur, cut))
        cur = cut
    if end - cur >= 2:
        cuts.append((cur, end))
    return cuts


def overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def require_jsonl(path: Path, stage: str) -> list[dict]:
    """Load an upstream artifact that must be non-empty.

    An interrupted upstream stage leaves missing or zero-byte files; continuing with an empty
    list would silently write a “0 questions” result, later misread as “this arm has zero
    errors”. Hence this raises and exits.
    """
    rows = read_jsonl(path)
    if not rows:
        raise SystemExit(
            f"[{stage}] 输入为空或不存在：{path}；"
            f"上游很可能中断，请先重跑产出该文件的步骤，不要用空结果继续")
    return rows


def token_counter(texts: list[str]) -> Counter:
    c = Counter()
    for t in texts:
        c.update(char_bigrams(t))
    return c


# ---------------------------------------------------------------- costs
def empty_usage() -> dict:
    return {"calls": 0, "cache_hits": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "elapsed_s": 0.0, "by_role": {}}


def merge_usage(dst: dict, src: dict) -> dict:
    """Accumulate one call's usage into a record (the run log's cost field)."""
    for key in ("calls", "cache_hits", "prompt_tokens", "completion_tokens"):
        dst[key] = dst.get(key, 0) + src.get(key, 0)
    dst["elapsed_s"] = round(dst.get("elapsed_s", 0.0) + src.get("elapsed_s", 0.0), 3)
    for role, v in (src.get("by_role") or {}).items():
        cur = dst.setdefault("by_role", {}).setdefault(
            role, {"model": v.get("model"), "calls": 0, "cache_hits": 0,
                   "prompt_tokens": 0, "completion_tokens": 0})
        for key in ("calls", "cache_hits", "prompt_tokens", "completion_tokens"):
            cur[key] += v.get(key, 0)
    return dst


def usage_cost(usage: dict, cfg: dict) -> float | None:
    """Convert tokens to money using per-role prices in config; return None if any used role has no price."""
    total, priced = 0.0, True
    for role, v in (usage.get("by_role") or {}).items():
        rc = (cfg.get("models") or {}).get(role) or {}
        pp = rc.get("price_per_1m_prompt")
        pc = rc.get("price_per_1m_completion")
        if not pp and not pc:
            if v.get("calls"):
                priced = False
            continue
        total += v.get("prompt_tokens", 0) / 1e6 * (pp or 0.0)
        total += v.get("completion_tokens", 0) / 1e6 * (pc or 0.0)
    return round(total, 6) if priced else None
