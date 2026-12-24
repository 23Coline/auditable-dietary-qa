# final_v2 token and call usage summary (55 held-out questions)

Sources: `results/final/stage_raw/` (raw records of A generation and initial verification) and `results/final/C.jsonl`, `C_judged_v2.jsonl`.
`A.jsonl` / `A_verified.jsonl` / `B.jsonl` are stage views whose `cost` has been zeroed, so generation and initial-verification usage is supplemented from stage_raw.

| Stage | Model | Real calls | Cache hits | Logical calls | prompt | completion | total | mean per question | median per question |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A generation | hy4-flash | 28 | 27 | 55 | 310,168 | 262,023 | 572,191 | 10,404 | 10,463 |
| A initial verification (667 claims) | deepseek-flash | 635 | 18 | 653 | 427,356 | 600,023 | 1,027,379 | 18,680 | 16,860 |
| C gate (answer_check + 1x recovery) | deepseek-flash | 121 | 13 | 134 | 322,659 | 397,783 | 720,442 | 13,099 | 9,030 |
| C independent judge | qwen4-max | 55 | 0 | 55 | 347,489 | 42,983 | 390,472 | 7,100 | 6,934 |
| B | — | 0 | 0 | 0 | 0 | 0 | 0 | — | — |
| A / B independent judge | qwen4-max | 0 | 0 | 0 | 0 | 0 | 0 | — | — |

- **B has no additional cost**: it is the sentence-removed view of `A_verified` (`src/abstain.py --no-abstain`) and makes no model calls.
- **A / B judge tokens are 0 in this directory's records** (zeroed in the stage views). The d9 archive `results/final_v2_20261212_225612/`
  has real values in `A_judged_v2.jsonl` / `B_judged_v2.jsonl` (A judge prompt 358,185 / completion 64,688; B judge 352,702 / 59,897);
  their answers, claims, and `evidence_judgment` match this package 55/55, but they use `bank_version=v2.0` and include an aligner role, so they are not included here.
- **C gate 134 logical calls** = 55 initial answer_check + 22 recovery proposals + 43 per-claim recovery verifications + 14 post-recovery re-checks.
- Tokens are **logical usage**; cache-hit calls are still counted. All prices in `config.json` are 0 (unconfigured), so costs cannot be converted.
- Per-question details are in `stages.*.per_question` of `token_usage.json`.
