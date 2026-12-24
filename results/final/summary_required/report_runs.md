# final_v2 Five-Metric Report

split=heldout; questions=55; gen_k=16.

| Arm | span_recall@gen_k | claim_support_v2 | citation_completeness | error_rate_v2 | coverage_v2 |
| --- | --- | --- | --- | --- | --- |
| A | 0.8344 | 0.9455 | 0.9470 | 0.0182 | 1.0000 |
| B | 0.8344 | 1.0000 | 1.0000 | 0.0364 | 1.0000 |
| C | 0.8344 | 1.0000 | 1.0000 | 0.0000 | 0.9348 |

## Numerators, Denominators and Independent Judge Coverage Diagnostics

claim_support_v2 = (answered questions − answered questions without a confirmed supported claim) / answered questions; the denominator is each arm's actual count of decision.action=answer, with abstention and clarification excluded, and null when there are zero answered. For each answered question, at least one kept claim judged entailed by a valid judge counts 1; no claims or all claims unsupported counts 0, without averaging within-question support ratios. Answered questions without a valid audit do not count toward supported questions but remain in the answered denominator; their per-question value stays null with failure diagnostics and is not the same as judged-unsupported. Per-question character/claim counts are in the JSON.

coverage_v2 = answered questions among should-answer questions / should-answer questions. The common answerable set is defined by the fixed bank type=answerable or partially_answerable (with partial as compatibility), and the denominator is not changed by each arm's judge category or audit status; only action=answer within this set enters the numerator, unanswerable/ambiguous are excluded, and zero should-answer questions gives null. Answers on non-should-answer questions do not increase coverage; the overall answered count is listed separately as a diagnostic and is not this coverage.

### A

| Metric | Numerator | Denominator | Excluded questions |
| --- | --- | --- | --- |
| span_recall@gen_k | 45.8897 | 55 | 0 |
| claim_support_v2 | 52.0000 | 55 | 0 |
| citation_completeness | 49.2461 | 52 | 3 |
| error_rate_v2 | 1.0000 | 55 | 0 |
| coverage_v2 | 46.0000 | 46 | 9 |

Zero-span questions: 1 (counted as 0 and included in the recall denominator).

- judge status: {"valid": 55, "invalid": 0, "failed": 0, "skipped": 0, "missing": 0}
- category: {"supported": 34, "partial": 15, "should_abstain": 6}
- Judge coverage over all questions: 55/55 (1.0000).
- Judge coverage over answered questions: 55/55 (1.0000).
- Overall answered count: 55 (action=answer across the whole split); should-answer questions: 46; should-answer questions answered: 46; non-should-answer questions excluded: 9.
- Should-answer but unanswered: []; non-should-answer but answered: ["Q052", "Q053", "Q055", "Q056", "Q057", "Q059", "Q060", "Q061", "Q063"] (not counted in the coverage numerator; question type alone does not decide the answer is wrong).
- Valid but claim-less questions: 3; answered questions without a valid audit: 0.
- Answered questions with a supported claim: 52; answered questions without a confirmed supported claim: 3; answered denominator: 55; abstention/clarification excluded: 0.
- Answered questions valid and with claims: 52; answered questions without a valid audit: 0 (the audit gap among unconfirmed-support questions is not judged-unsupported).
- Model independence: {"independent": 55, "non_independent": 0, "identity_mismatch": 0, "unknown": 0}.

| category | Acceptable answers | Valid decisions | Acceptability rate |
| --- | --- | --- | --- |
| supported | 34 | 34 | 1.0000 |
| partial | 14 | 15 | 0.9333 |
| should_abstain | 6 | 6 | 1.0000 |

### B

| Metric | Numerator | Denominator | Excluded questions |
| --- | --- | --- | --- |
| span_recall@gen_k | 45.8897 | 55 | 0 |
| claim_support_v2 | 55.0000 | 55 | 0 |
| citation_completeness | 55.0000 | 55 | 0 |
| error_rate_v2 | 2.0000 | 55 | 0 |
| coverage_v2 | 46.0000 | 46 | 9 |

Zero-span questions: 1 (counted as 0 and included in the recall denominator).

- judge status: {"valid": 55, "invalid": 0, "failed": 0, "skipped": 0, "missing": 0}
- category: {"supported": 35, "partial": 16, "should_abstain": 4}
- Judge coverage over all questions: 55/55 (1.0000).
- Judge coverage over answered questions: 55/55 (1.0000).
- Overall answered count: 55 (action=answer across the whole split); should-answer questions: 46; should-answer questions answered: 46; non-should-answer questions excluded: 9.
- Should-answer but unanswered: []; non-should-answer but answered: ["Q052", "Q053", "Q055", "Q056", "Q057", "Q059", "Q060", "Q061", "Q063"] (not counted in the coverage numerator; question type alone does not decide the answer is wrong).
- Valid but claim-less questions: 0; answered questions without a valid audit: 0.
- Answered questions with a supported claim: 55; answered questions without a confirmed supported claim: 0; answered denominator: 55; abstention/clarification excluded: 0.
- Answered questions valid and with claims: 55; answered questions without a valid audit: 0 (the audit gap among unconfirmed-support questions is not judged-unsupported).
- Model independence: {"independent": 55, "non_independent": 0, "identity_mismatch": 0, "unknown": 0}.

| category | Acceptable answers | Valid decisions | Acceptability rate |
| --- | --- | --- | --- |
| supported | 35 | 35 | 1.0000 |
| partial | 15 | 16 | 0.9375 |
| should_abstain | 3 | 4 | 0.7500 |

### C

| Metric | Numerator | Denominator | Excluded questions |
| --- | --- | --- | --- |
| span_recall@gen_k | 45.8897 | 55 | 0 |
| claim_support_v2 | 46.0000 | 46 | 9 |
| citation_completeness | 46.0000 | 46 | 9 |
| error_rate_v2 | 0.0000 | 46 | 9 |
| coverage_v2 | 43.0000 | 46 | 9 |

Zero-span questions: 1 (counted as 0 and included in the recall denominator).

- judge status: {"valid": 55, "invalid": 0, "failed": 0, "skipped": 0, "missing": 0}
- category: {"supported": 34, "partial": 14, "should_abstain": 7}
- Judge coverage over all questions: 55/55 (1.0000).
- Judge coverage over answered questions: 46/46 (1.0000).
- Overall answered count: 46 (action=answer across the whole split); should-answer questions: 46; should-answer questions answered: 43; non-should-answer questions excluded: 9.
- Should-answer but unanswered: ["Q030", "Q046", "Q051"]; non-should-answer but answered: ["Q053", "Q055", "Q056"] (not counted in the coverage numerator; question type alone does not decide the answer is wrong).
- Valid but claim-less questions: 9; answered questions without a valid audit: 0.
- Answered questions with a supported claim: 46; answered questions without a confirmed supported claim: 0; answered denominator: 46; abstention/clarification excluded: 9.
- Answered questions valid and with claims: 46; answered questions without a valid audit: 0 (the audit gap among unconfirmed-support questions is not judged-unsupported).
- Model independence: {"independent": 55, "non_independent": 0, "identity_mismatch": 0, "unknown": 0}.

| category | Acceptable answers | Valid decisions | Acceptability rate |
| --- | --- | --- | --- |
| supported | 34 | 34 | 1.0000 |
| partial | 13 | 14 | 0.9286 |
| should_abstain | 7 | 7 | 1.0000 |

## Retrieval Configuration Recall Diagnostics

| Config | span_recall@gen_k | Questions | Zero-span questions |
| --- | --- | --- | --- |
| page | 0.8344 | 55 | 1 |
| para | 0.5879 | 55 | 1 |

## Definitions

- span_recall@gen_k: For each question and each span, the character proportion covered by the union of top-gen_k retrieval intervals from the same source and page, weighted by the question's total span length, then macro-averaged over all split questions. Zero-span questions count 0 and stay in the denominator; the denominator definition including zero-span questions is fixed, and all values are recomputed from this round's inputs. Spans are used only for retrieval position recall, not for answer decisions.
- claim_support_v2: (answered questions - answered questions without a confirmed supported claim) / answered questions; includes only decision.action=answer, excludes abstention and clarification, null when there are no answered questions. For each question, at least one actually kept claim judged entailed by a valid independent judge counts 1; answered with no claims or with all claims unsupported counts 0, without computing within-question support ratios. Per-question values for failed, invalid, skipped or missing audits stay null, do not count toward supported questions but remain in the answered denominator; unconfirmed support is not the same as judged-unsupported and must be read together with audit coverage and answer coverage.
- citation_completeness: Among claims actually kept in the final answer, the proportion whose citation list is non-empty and all of whose numbers are valid retrieval numbers, macro-averaged over questions; questions with no kept claims are excluded, and dropped claims or sentence splitting are not used. This checks only the existence of numbers, not citation semantic correctness.
- error_rate_v2: Only on questions with decision.action=answer and a strictly valid judge, the proportion with answer_acceptable=false; failed, invalid, skipped and missing are not filled with 0.
- coverage_v2: Answered questions among should-answer questions / should-answer questions. Based on the fixed bank type: answerable and partially_answerable (partial compatible) are included; unanswerable and ambiguous are excluded. All three arms use the same should-answer set of the split, and the denominator is not adjusted by each arm's judge category, audit status or answer result; only decision.action=answer among should-answer questions enters the numerator, and a partial answer also counts; non-should-answer questions have per-question value null, zero should-answer questions gives null, and wrong answers do not increase coverage.
- judge: category, answer_acceptable and per-claim verdicts come from the independent judge; records declared valid must still pass full consistency checks of types, enums, unique IDs and actually kept claims. Independence is checked against the actual models in the log; same model or missing identity is explicitly flagged, and untested is not treated as correct.
