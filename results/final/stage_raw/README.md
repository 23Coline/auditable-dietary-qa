# stage_raw: raw records of the generation and initial verification stages (with real cost)

`results/final/A.jsonl`, `A_verified.jsonl`, and `B.jsonl` are stage views whose `cost` has been zeroed (see `stage_views_note` in `artifact_manifest.json`).
This directory supplements the raw records from **the same run**, preserving real token and call counts for cost reconciliation; it changes no answer, verdict, or metric.

| File | Stage | Questions | Consistency with final_v2 |
| --- | --- | --- | --- |
| `A_seed1.jsonl` | A generation (hy4-flash) | 55 | answers match 55/55, claims match 55/55 (vs `results/final/A.jsonl`) |
| `A_seed1_verified.jsonl` | A generation + initial verification (deepseek-flash) | 55 | answers match 55/55, claim text matches 55/55, verdicts match 55/55 (vs `results/final/A_verified.jsonl`) |

Source: d9 project `runs/A_seed1.jsonl` and `runs/A_seed1_verified.jsonl`; `run_id=A_seed1`, `bank_version=final_v2`, `bank_sha256=1f3b4119...`, `retriever=bm25-char2`, `k=16`, `temperature=0`.
B has no separate raw record: it is the sentence-removed view of `A_verified` and makes no additional model calls.

## Accounting note (recomputed, not a record conflict)

The `cost` of `A_seed1_verified.jsonl` in this directory, broken down by role:

| Scope | Real calls | Cache hits | Logical calls | prompt | completion |
| --- | --- | --- | --- | --- | --- |
| File total (generator + verifier) | 663 | 45 | 708 | 737,524 | 862,046 |
| generator only | 28 | 27 | 55 | 310,168 | 262,023 |
| verifier only | 635 | 18 | 653 | 427,356 | 600,023 |

The generator (28+27) and verifier (635+18) figures in the d9 archive `results/final_v2_20261212_225612/A_judged_v2.jsonl`
match the table above **item by item**, and token counts agree exactly, so there is **no record conflict**.
The earlier "verifier call count differs by 55" compared the **file total** (708) with **verifier only** (653);
the difference of 55 equals the generator's 28+27, so it was a scope mix-up, not a data inconsistency.

The archive also has roles not included in this package: aligner (39+137, prompt 72,831 / completion 104,384) and
judge (55 calls, prompt 358,185 / completion 64,688); the `cost` of `A_judged_v2.jsonl` in this package has been zeroed.

## Notes

- Tokens are logical usage; cache-hit calls are still counted.
- Prices for the three models in `config.json` are 0 (unconfigured), so costs cannot be converted.
- File fingerprints are in `_provenance.json`.
