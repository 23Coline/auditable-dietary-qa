# dev_exploration: dev-set (14 questions) exploration records

**These are not the final_v2 three-arm results.** The final_v2 A/B/C arms and independent judge ran only on the 55 held-out questions; dev was not re-run during directory reorganization,
and `abstain.finalized_on_dev` in `config.json` is still `false` (gate not finalized). This directory is kept as an appendix of the dev-set tuning process and **does not contribute to any reported metric**:
during dev tuning we observed that merely deleting unsupported sentences can make the outcome worse and can leave answers that are grounded but do not directly answer the question, which motivated the request-level sufficiency gate in C.

## Key differences from final_v2

- **Bank fingerprint**: these records use `bank_version=v2.0` and `bank_sha256=22e4aa45...`; final_v2 uses `final_v2` / `1f3b4119...`.
  However, the retrieval chunk sequences for all 14 questions match `runs/retrieval_page.jsonl` **14/14**, showing the question text is identical and the difference comes from other bank fields.
- **Models**: generator / verifier are the same (hy4-flash / deepseek-flash). Most `models.judge` fields declare `qwen3.8-max`,
  but **only three `*_judged` files actually made judge calls, and all of them used `qwen4-max`** (consistent with final_v2);
  the `models.judge` fields in the remaining files are unused declarations.
- **Fields**: includes fields removed from final_v2, such as `aligner`, `key_point_alignment`, `gold_audit`, and `limitations`.
- **Arms**: `B2_*` is an early B2 arm, **not** the final_v2 C arm.

## File list

| File | run_id | arm | questions | real calls | hits | prompt | completion | roles | retrieval match | extra fields |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `A_dev.jsonl` | A_dev | A | 14 | 11 | 3 | 79,135 | 59,956 | generator | 14/14 | key_point_alignment |
| `A_dev_endpoint_check.jsonl` | A_dev_endpoint_check | A | 1 | 0 | 1 | 4,956 | 4,519 | generator | 1/1 | key_point_alignment |
| `A_dev_endpoint_check_verified.jsonl` | A_dev_endpoint_check | A | 1 | 0 | 13 | 13,649 | 23,598 | generator,verifier | 1/1 | key_point_alignment,verification_mode |
| `A_dev_endpoint_check_verified_aligned.jsonl` | A_dev_endpoint_check | A | 1 | 4 | 13 | 15,092 | 39,805 | aligner,generator,verifier | 1/1 | aligner,key_point_alignment,verification_mode |
| `A_dev_endpoint_check_verified_aligned_judged.jsonl` | A_dev_endpoint_check | A | 1 | 5 | 13 | 15,573 | 40,544 | aligner,generator,judge,verifier | 1/1 | aligner,gold_audit,key_point_alignment,verification_mode |
| `A_dev_gate_eval_20261212_verified.jsonl` | A_dev_gate_eval_20261212_verified | A | 14 | 147 | 26 | 181,494 | 233,357 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `A_dev_probe.jsonl` | A_dev_probe | A | 1 | 0 | 1 | 4,956 | 4,519 | generator | 1/1 | key_point_alignment |
| `A_dev_probe_auto.jsonl` | A_dev_split_v2 | A | 1 | 12 | 1 | 13,649 | 23,598 | generator,verifier | 1/1 | key_point_alignment,verification_mode |
| `A_dev_probe_llm.jsonl` | A_dev_split_v2 | A | 1 | 9 | 4 | 12,168 | 23,672 | generator,verifier | 1/1 | key_point_alignment,verification_mode |
| `A_dev_split_v2.jsonl` | A_dev_split_v2 | A | 14 | 0 | 14 | 79,135 | 59,956 | generator | 14/14 | key_point_alignment |
| `A_dev_split_v2_verified.jsonl` | A_dev_split_v2 | A | 14 | 94 | 79 | 165,925 | 121,234 | generator,verifier | 14/14 | key_point_alignment |
| `A_dev_v2.jsonl` | A_dev_v2 | A | 14 | 14 | 0 | 80,297 | 79,837 | generator | 14/14 | key_point_alignment,limitations |
| `A_dev_verified.jsonl` | A_dev | A | 14 | 129 | 14 | 150,069 | 124,963 | generator,verifier | 14/14 | key_point_alignment |
| `A_dev_verified_auto.jsonl` | A_dev_split_v2 | A | 14 | 147 | 26 | 181,494 | 233,357 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `A_dev_verified_llm.jsonl` | A_dev_split_v2 | A | 14 | 93 | 80 | 174,988 | 227,485 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `A_dev_verify_probe.jsonl` | A_dev | A | 1 | 11 | 1 | 10,951 | 7,409 | generator,verifier | 1/1 | key_point_alignment |
| `B2_dev_gate_conditional_20261212_152841.jsonl` | B2_dev_gate_conditional_20261212_152841 | B2 | 14 | 160 | 26 | 202,153 | 295,391 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_C.jsonl` | B2_dev_gate_eval_20261212_C | B2 | 14 | 160 | 26 | 198,507 | 310,297 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_C_aligned.jsonl` | B2_dev_gate_eval_20261212_C | B2 | 14 | 185 | 29 | 205,440 | 341,424 | aligner,generator,verifier | 14/14 | aligner,key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_C_aligned_judged.jsonl` | B2_dev_gate_eval_20261212_C | B2 | 14 | 199 | 29 | 214,217 | 353,567 | aligner,generator,judge,verifier | 14/14 | aligner,gold_audit,key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_old.jsonl` | B2_dev_gate_eval_20261212_old | B2 | 14 | 147 | 26 | 181,494 | 233,357 | generator,verifier | 14/14 | key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_old_aligned.jsonl` | B2_dev_gate_eval_20261212_old | B2 | 14 | 168 | 46 | 193,758 | 284,523 | aligner,generator,verifier | 14/14 | aligner,key_point_alignment,verification_mode |
| `B2_dev_gate_eval_20261212_old_aligned_judged.jsonl` | B2_dev_gate_eval_20261212_old | B2 | 14 | 182 | 46 | 203,426 | 300,346 | aligner,generator,judge,verifier | 14/14 | aligner,gold_audit,key_point_alignment,verification_mode |
| `B2_dev_gate_recheck_20261212_144200.jsonl` | B2_dev_gate_recheck_20261212_144200 | B2 | 14 | 157 | 29 | 200,346 | 290,085 | generator,verifier | 14/14 | key_point_alignment,verification_mode |

Note: files with 1 question are endpoint/parameter probes (probe, endpoint_check, verify_probe), not full dev runs.
File fingerprints and origins are in `_provenance.json` (all originate from the d9 project's `runs/`).
