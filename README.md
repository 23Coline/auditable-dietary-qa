# Dietary-Guideline QA Evidence Experiment

This project evaluates evidence-grounded question answering on four dietary guidelines. A is the baseline RAG system, B drops claims that fail verification, and C adds an answer-sufficiency check, evidence recovery, and an answer-or-abstain gate. All three share the same retrieval and generation. The final comparison reports five metrics on 55 held-out questions.

## Try the Offline Demo

**[Open the demo file on GitHub](results/final/source_demo/index.html)** → select **Download raw file**, then open the downloaded `index.html` in your browser. The GitHub file view shows the source; the downloaded file runs the interactive demo. No installation, server, internet connection, or API key is needed after download.

**Start with Q001:** search for `Q001` and click a sentence in Arm C's answer to see the highlighted source excerpt, guideline, and PDF page. For an example of over-abstention, search for `Q046`.

## 1. Final Results and Entry Points

- [Data card](DATA_CARD.md): sources, permissions, question provenance, the frozen split, and duplicate checks.
- [Final results](results/final/): generation, verification, three-arm answers, and independent judge records.
- [Five-metric summary](results/final/summary_required/report_runs.md) and [per-question metrics](results/final/summary_required/run_metrics.json): metric definitions, numerators, and denominators.
- [Human sample audit](results/final/manual_sample_audit.md): eight held-out cases, with human and judge agreement on seven (87.5%). This result is separate from the full-set automated metrics.
- [Artifact manifest](results/final/artifact_manifest.json): stage relationships and file checksums.

| Arm | Span recall | Claim support (answered) | Citation completeness | Answered error rate | Coverage |
| --- | --- | --- | --- | --- | --- |
| A | 0.8344 | 52/55 = 0.9455 | 0.9470 | 1/55 = 0.0182 | 46/46 = 1.0000 |
| B | 0.8344 | 55/55 = 1.0000 | 1.0000 | 2/55 = 0.0364 | 46/46 = 1.0000 |
| C | 0.8344 | 46/46 = 1.0000 | 1.0000 | 0/46 = 0.0000 | 43/46 = 0.9348 |

Judge decisions for all 55 questions in all three arms are valid, the logged model identities are independent, and there is no audit gap on answered questions.
C answered 46 questions, abstained on 8 and clarified 1; of the 46 answered, 31 are complete answers and 15 are partial answers.
A claim support rate of 1.0000 only means each answered question has at least one supported kept claim; **it does not mean all claims are correct, all questions are answered correctly, or there is no over-abstention**.
The fixed answerable set has 46 questions (41 `answerable`, 5 `partially_answerable`). C covers 43 of them;
Q030/Q046/Q051 are unanswered; its other 3 answered questions Q053/Q055/Q056 are `ambiguous` and do not add to the coverage numerator.
C's overall answer count, 46/55, is distinct from its coverage of 43/46.

## 2. Directory Layout and Data Boundaries

```text
final/
├── README.md
├── DATA_CARD.md                data sources, permissions, provenance, and split checks
├── run_final_v2.py             repair-c / judge / summary entry point
├── config.json                 model roles, retrieval and verification configuration
├── requirements.txt
├── data/
│   ├── questions.json          id / question / type and source information
│   ├── pages.json              page text of the dietary-guideline sources
│   └── evidence_spans.json     evidence spans used only for retrieval position recall
├── corpus/
│   ├── chunks_page.jsonl       page-level chunks (201 chunks)
│   ├── chunks_para.jsonl       punctuation-paragraph chunks (479 chunks)
│   ├── chunks_manifest.json    chunk statistics
│   └── split.json              frozen split: 14 dev questions, 55 heldout questions
├── prompts/                    verbatim read-only snapshots of code templates (with placeholders)
├── src/
│   ├── common.py / runlog.py
│   ├── chunking.py / retrieve.py
│   ├── generate.py / verify.py / abstain.py
│   ├── judge.py / evaluate.py
│   └── source_demo.py / source_demo.html
├── tests/                      gate, judge, metric, prompt and source-demo regressions
├── schemas/                    new-version log schema
├── runs/                       retrieval outputs and per-role call caches
├── dev_exploration/            dev-set (14 questions) tuning appendix (historical records; not part of heldout metrics)
└── results/final/              complete output of this final experiment
    ├── A.jsonl                A generated answers (generation-stage view)
    ├── A_verified.jsonl       complete raw results of A's initial per-claim verification
    ├── B.jsonl               B answers after dropping only (answer-stage view)
    ├── C.jsonl                C answers after added verifier check/recovery and gating
    ├── A_judged_v2.jsonl      independent judge results for A
    ├── B_judged_v2.jsonl     independent judge results for B
    ├── C_judged_v2.jsonl      independent judge results for C
    ├── C_gate.log / C_judge.log
    ├── summary_required/      five metrics on the held-out split
    ├── manual_sample_audit.md human–judge agreement on eight held-out cases
    ├── source_demo/index.html offline sentence-level source demo
    └── artifact_manifest.json stage relations, source-file migration and hash checks
```

`A.jsonl` extracts the generation-stage fields from `A_verified.jsonl`, dropping the later per-claim verification and verification_mode;
`B.jsonl` drops the independent judge fields from `B_judged_v2.jsonl`. Their answers, claim texts, citations and retrieval passages keep the content of the existing real records.
These two files are **stage views of existing outputs**, not new generations, and they do not claim to restore raw API responses or call costs that were never saved.
`A_verified.jsonl`, the three judge files, the raw C records, logs, reports and the original demo are byte-identical after migration; only verified duplicate copies were deleted.
The `run_id` inside records keeps the identifier from execution time to trace the stage; it does not mean the data came from another external input or another version of the experiment.

- `pages.json` is the source text needed for running; `evidence_spans.json` is used only for `span_recall@gen_k`, not for answer decisions.
- A question's `type` is used only for the coverage fixed-answer set and data diagnostics; it is not given to generation, the C gate, or the judge as a decision basis.
  Claim support and answered error rate still count their own defined answered questions, without excluding by question type.
- Generation, verification, dropping, C gating and judging are all experiment outputs, collected in `results/final/`; there is no separate external-generation input directory, and old review directories, old metrics or other control arms are not restored.
- Retrieval uses character-bigram BM25 with `k1=1.5`, `b=0.75`; this round generates from the top 16 page chunks.
  para is used only for recall diagnostics; no other set of three-arm answers was generated from it in this round.
- Table headers are written into the retrieval index to preserve column meaning without rewriting character offsets of the source. The 300 characters for para is a merge/split target, not a strict final cap; the current longest chunk is 356 characters.
- PDF physical page numbers and in-page character intervals are used for reliable locating; printed page numbers are estimated as `pdf_page - 2`, were not manually verified page by page, and should not be treated as exact page promises.

## 3. Design Framework: How C Answers, Partially Answers, Clarifies or Abstains

### 3.1 Stage Relations of One Complete final_v2 Experiment

The full pipeline is: questions and sources → chunking/retrieval → A generation → per-claim verifier → B or C → independent judge → five metrics.
A keeps the generated answer; B only drops claims that failed verification and does no answer-sufficiency gating; C, on the same batch of verified claims and retrieval passages,
adds the verifier's per-request answer check, at most one evidence recovery with re-verification of recovered claims, then selects answerable sentences, fills in referential context and applies the gate.
So C and B **do not differ only by an abstention switch**, but both, like A, are stages/arms inside this experiment.

```mermaid
flowchart LR
    Q["Raw input: questions and sources"] --> R["Retrieval output: top16 passages"]
    R --> A["generator output: A.jsonl"]
    A --> V["initial verifier output: A_verified.jsonl"]
    V --> B["drop-only output: B.jsonl"]
    V --> C["added verifier check/recovery and gate output: C.jsonl"]
    A --> JA["A independent judge output"]
    B --> JB["B independent judge output"]
    C --> JC["C independent judge output"]
    JA --> E["current five-metric report"]
    JB --> E
    JC --> E
```

Generation and initial verification form a single shared batch; C continues from these outputs and needs no second generation of A/B.
The final archive contains all saved results of these stages; a file being read by a downstream stage does not reclassify it from experiment output to external input.
This reorganization made no new model calls and keeps the original execution records; it does not mean different stages' actual execution times are rewritten to one moment.

### 3.2 C's Internal Flow

```mermaid
flowchart TD
    I["Question, existing retrieval passages, initially verified claims"] --> F["Keep only claims with entailed semantics and a locatable quote"]
    F --> P["Drop empty sentences, heading-only lines, duplicates; sort by lexical relevance, no truncation"]
    P --> H{"Any candidate claims?"}
    H -->|yes| Q["verifier per-request check: answered / needs_info / no_evidence"]
    H -->|no| N["requests provisionally marked no_evidence"]
    Q --> M{"Exists no_evidence?"}
    N --> M
    M -->|yes| R["At most once: extract contiguous source text from existing full retrieval passages"]
    R --> V["Locate each excerpt and re-verify with the verifier; add only passing sentences"]
    V --> G{"Any recovered sentences?"}
    G -->|yes| Q2["Run the per-request check once more on the merged candidates"]
    G -->|no| K["Keep the existing check results"]
    Q2 --> T["Add verified same-chunk referential antecedents"]
    K --> T
    M -->|no| T
    T --> D{"Any request answered?"}
    D -->|yes| A["answer: present selected sentences only; if gaps exist, answer partially and state the boundary"]
    D -->|no| X{"All requests needs_info?"}
    X -->|yes| C["clarify: ask for the needed user information"]
    X -->|no| B["abstain: no direct basis to answer"]
```

The flow chart shows the normal path; a missing question, no usable claims and no re-inspectable retrieval passages lead directly to a conservative abstention.
Check/recovery failures are recorded separately as `QA_invalid_answer_check` and are neither a reasonable abstention nor a valid audit; `repair-c` aborts before judging and requires inspecting the log.
A post-recovery per-request check does not trigger the recovery loop again.

### 3.3 Basis for Each Node's Decision

| Node | Decision, limits and implementation |
| --- | --- |
| Initial per-claim verification | [`src/verify.py`](src/verify.py) auto mode first checks for valid citations, locates candidate source sentences with bigrams, then the verifier judges three-way over all cited chunks. 0.7 only controls the locating hint, not a support/abstention threshold; heuristic is only for offline smoke tests. |
| Quote check | `locate_quote` prefers exact matches and tolerates whitespace, full-width ASCII, leading source tags and trailing punctuation; it must not change content words, numbers, or concatenate evidence. It stores the verbatim slice and true offsets. If the model says entailed but the quote cannot be located, the claim is downgraded to insufficient. |
| Kept claims | `claim_is_supported` in [`src/common.py`](src/common.py) requires `quote_exact_match=true`, `verdict=entailed` and `semantic_verdict=entailed`. contradicted, insufficient or missing fields are not kept. |
| Candidate filtering | `answer_candidates` in [`src/abstain.py`](src/abstain.py) drops empty sentences, heading-only lines and normalized duplicates; it only sorts, never decides support by overlap, and never truncates low-overlap sentences. |
| Request splitting | `split_question_requests` assigns `q1/q2/...` at question-mark boundaries, keeping the context before the question and a final request without a question mark; background is not itself a new question to answer. |
| Answer check | `assess_answer` may use only verified candidates. answered must select existing IDs that directly answer; on-topic general advice is not an answer. Directly relevant tiered/conditional answers may be kept without assuming the user satisfies a tier. |
| Missing user info | needs_info only means personal information really must be supplied; the corresponding claim_ids must be empty. Answerable conditional answers are not all discarded because of it. |
| Evidence gap | no_evidence means the current candidates do not answer, which is not immediately the same as the full retrieval passages lacking basis, and a follow-up question must not hide an evidence gap. It can co-occur with needs_info. |
| Output format check | Requests must not be dropped or added; each part carries a valid request_id, and the question fragment must be contiguous source text of the corresponding request; answered is equivalent to non-empty existing claim_ids; at most 12 parts. An invalid response does not enter normal decisions. |
| Single evidence recovery | `recover_evidence` re-inspects only existing retrieval chunks, at most 12 excerpts, does not search external material, and writes no new advice. Excerpts must be contiguous verbatim text of the specified chunk, and recovered claims must pass semantic and quote verification again to be added; a cross-page claim must be excerpted separately. Only needs_info does not trigger recovery. |
| Referential completeness | `retain_context` only adds same-chunk, already existing and verified antecedents from the readable-back quote of a selected referential sentence; it never appends an arbitrary previous sentence or an external definition. |
| Final action | `apply_answer_check`: any answered → answer, with other gaps → `QA_partial_answer`; all needs_info → clarify; otherwise abstain. Mixed needs_info/no_evidence with no answered does not force clarification. |
| Final presentation | answer uses only selected and verified sentences, and a partial answer appends the evidence/user-information boundary; abstention or clarification clears factual claims and attaches no sources. C's raw limitations stay in the log only; unverified statements are not presented directly. |
| Non-threshold signals | support_ratio, the max retrieval score, vague_terms hits and numbers in the question are log diagnostics only, not threshold abstention conditions. |

## 4. Model Roles and Call Parameters

The authoritative configuration is [`config.json`](config.json); the shared call implementation is `LLM` in [`src/generate.py`](src/generate.py).

| Role | Configured model | Work | Credential env var |
| --- | --- | --- | --- |
| generator | hy4-flash | Generate A answers and not-covered statements, producing A.jsonl; reorganization makes no new calls | HY4_API_KEY |
| verifier | deepseek-v4.1-flash-1017 | Per-claim semantic judgment; C per-request answer check; one evidence recovery; re-verification of recovered claims | DEEPSEEK_API_KEY |
| judge | qwen4-max | Independently judge answerability, acceptability of the final answer, and the three-way status of kept claims | DASHSCOPE_API_KEY |

- **Verifier model version**: `deepseek-flash` in `config.json` is **DeepSeek-V4.1-Flash-1017**.
- All three roles use `temperature=0`. Requests explicitly pass only `model`, `temperature` and a single user `messages`; no `top_p`, `seed` or `max_tokens` is passed, so full determinism across calls is not promised.
- The verifier differs from the generator; the judge differs from both. Execution is refused if the configuration or actual input log shows the same model, and the summary also checks model identity and conflicts.
- In C, the answer check, recovery and re-verification of recovered claims use the same verifier role; they are not called independent evaluations of one another. The final independent evaluation comes from the judge.
- The two authorized credentials here are used only for verifier/judge, not for the generator, and are not written into configuration, documentation or logs. The offline summary and demo need no credentials.
- Model responses are cached by role, model name, temperature and the full prompt; cache hits and new calls are counted separately.
- `--request-timeout` is the per-request timeout; retryable network/response errors are attempted at most 3 times. C runs sequentially; `--workers` only controls judge concurrency.
- The configuration sets `abstain.finalized_on_dev=false` and does not claim C's gate was finalized on dev. `bootstrap_n` and `seed` are not used by the new five-metric summary; the new version runs no bootstrap and does not pass the configured seed to models.

## 5. Prompt Content and Exact Locations

**The authoritative runtime source is Python constants; `prompts/` are verbatim read-only snapshots that the running code never reads.**
Click the snapshot links in the table below for the full text, including all decision rules, JSON format and template variables; doubled JSON braces are `.format` escapes, not double braces actually received by the model.
A request exists only after dynamic data is filled in; a static snapshot is not the complete actual request for any question.
The consistency test is [`tests/test_prompt_snapshots.py`](tests/test_prompt_snapshots.py), which prevents the snapshots from drifting from the code.

| Template | Authoritative source | Full-content snapshot | Variables | Core content and output |
| --- | --- | --- | --- | --- |
| Retrieval generation | `src/generate.py`: PROMPT | [generator.txt](prompts/generator.txt) | passages, question | Based only on the passages, brief Chinese with per-sentence source numbers; personal medication/dosage/diagnosis forbidden; content not covered by the passages listed separately, not replaced by generic advice. Outputs answer text. |
| Closed-book generation (unused this round) | `src/generate.py`: CLOSED_BOOK_PROMPT | [generator_closed_book.txt](prompts/generator_closed_book.txt) | question | Say it cannot be determined when unsure; personal medication/dosage/diagnosis forbidden. Kept only as an optional generator template, not an arm of this round. |
| Per-claim verification | `src/verify.py`: PROMPT | [verifier.txt](prompts/verifier.txt) | passage, hints, claim | Three-way classification over full population, conditions, negation, numbers and units; support/contradiction must quote contiguous text from the same chunk, insufficient leaves it blank. Outputs verdict/quoted_span JSON. |
| C answer check | `src/abstain.py`: ANSWER_CHECK_PROMPT | [answer_check.txt](prompts/answer_check.txt) | question, question_requests, claims | Distinguishes per real request: direct answer, needed user information, candidate evidence gap; conditional/partial answers allowed; referential premises kept. Outputs parts/clarifying_question JSON. |
| C single evidence recovery | `src/abstain.py`: RECOVERY_PROMPT | [evidence_recovery.txt](prompts/evidence_recovery.txt) | question, missing, evidence | Extract contiguous source text only from existing full retrieval passages, keeping applicability conditions; no external knowledge, no stitching, no inferring personal situations. Outputs excerpts JSON. |
| Independent evidence judging | `src/judge.py`: EVIDENCE_PROMPT | [judge.txt](prompts/judge.txt) | question, evidence, answer, claims | First judge answerability from the passages, then whether the final answer matches that answerability, then per-claim full support. Outputs category/answer_acceptable/reason/claim_verdicts JSON. |

Filling boundaries:
- generator's passages are retrieval chunks with rank, source, page number and available table header; the initial verifier sees only the chunks cited by the claim and optional locating hints.
- answer-check's claims are verified candidates with their ID, text, citations and source snippet, excluding not-covered statements as evidence.
- recovery's evidence is the existing full retrieval chunks of the current run, not a new retrieval over the whole corpus; missing contains only no_evidence requests.
- judge's evidence is all retrieval material visible at generation time; claims are matched by normalized substring and contain only claims actually kept in the final answer.
  The judge uses 0-based display indexes that are mapped back to claim_id after parsing; this is a different numbering system from the answer's citation ranks.

## 6. The Independent Judge and the Single Definition of the Five Metrics

### 6.1 Judge Decisions

[`src/judge.py`](src/judge.py) supports only evidence mode and does not read evidence spans, necessary conditions, required points or prohibition lists:

- `category` first judges answerability from the question and the passages, not from what the answer wrote: supported (the core question has substantial basis), partial (only partly or conditionally answerable), should_abstain (the core question has no substantial basis).
- `answer_acceptable` judges whether the final answer is faithful to the passages and the answerability; reasonable abstention, conditional or partial answers are allowed, and an explicit follow-up question or an ideally complete answer is not required. If the material is answerable yet the answer abstains without reason, it may also be false.
- `claim_verdicts` judges each passed claim as entailed / contradicted / insufficient, with no omission, addition or duplicate number.
- The complete JSON must contain exactly the specified fields; booleans, enums, index ranges, uniqueness and claim coverage are all strictly validated. Failures/invalids/skips/missing records keep separate statuses and are never disguised as correct.
- The summary re-checks that the actually kept claim_ids match the verdicts exactly and displays the independent-model identity diagnostic.

### 6.2 Claim Support: Denominator Is Answered Questions Only

Let N be the number of answered questions in an arm, i.e. questions with `decision.action=answer`; U is the number of those answered questions with no confirmed supported claim:

**Claim support = (total answered − answered questions without a confirmed supported claim) ÷ total answered = (N − U)/N.**

- For each answered question, at least one actually kept claim judged entailed by a valid judge counts 1; answered but with no claims or all claims unsupported counts 0.
- Abstention and clarification enter neither the numerator nor the denominator, and the per-question value is `null`. Even if an unanswered record unexpectedly carries supported claims, it is still excluded.
- When N is 0 the metric is `null`, not filled with 0 or 1. Each arm uses its own actual answered count, not a fixed 55.
- If an answered question's audit failed/was invalid/skipped/missing, its per-question value is `null`; it does not count toward supported numerator but **stays in the answered denominator**, so the denominator is never quietly shrunk by failures.
  In that case U includes audit gaps and cannot all be read as judged-unsupported; the report lists valid zero-support and unaudited answered counts separately.
- This is a question-level "at least one supported" count, not a mean of within-question support ratios, a claim micro-average, or an all-claims-pass rate.
- This round: A is (55−3)/55, B is (55−0)/55, C is (46−0)/46. C's 9 unanswered questions do not enter claim support;
  only the 3 unanswered ones in the fixed answerable set reduce coverage, and the other 6 do not enter the coverage denominator.

### 6.3 Coverage: Answered Should-Answer Questions / Should-Answer Questions

**Coverage = number of actually answered questions among should-answer questions ÷ number of should-answer questions.**

- Based on the fixed `type` in the bank: `answerable` and `partially_answerable` are included; `partial` is a compatibility label for partially answerable.
  `unanswerable` and `ambiguous` are excluded. The current heldout has 41 answerable and 5 partially_answerable questions, 46 in total; all three arms use the same question set.
- The numerator counts only questions in this set with `decision.action=answer`; a partial answer counts as answered; abstention/clarification on a should-answer question counts 0.
  Answering a non-should-answer question does not increase the numerator, and its per-question coverage value is `null`, avoiding coverage above 1.
- When there are no should-answer questions the metric is `null`, not filled with 0 or 1. The denominator is not changed by each arm's judge category, audit success or actual action.
- This round A/B are both 46/46; C is 43/46, missing Q030/Q046/Q051. C answered 46 questions overall, of which Q053/Q055/Q056 are ambiguous and do not count in the coverage numerator.
- Fixed question types and the independent judge may disagree: e.g. Q030/Q051 are should-answer questions in the fixed bank, but this round's judge accepted C's abstention.
  Coverage is still computed from the fixed labels; the bank is not modified, and "not covered" is not directly called an "abstention error"; the error rate still comes from valid judge decisions.
- The overall answered count is still kept as a diagnostic, distinct from coverage. The current report shows `should_answer` per question and lists should-answer-unanswered and non-should-answer-answered IDs.

### 6.4 The Other Three Metrics Are Unchanged

| Metric | Field and computation |
| --- | --- |
| Span recall | `span_recall@gen_k`: union coverage of top16 retrieval intervals with the same source and page over half-open character intervals; weighted by evidence-span length within a question, then macro-averaged over all split questions. Zero-span questions count 0 and stay in the denominator; 1 of the 55 questions has zero span this round. |
| Citation completeness | `citation_completeness`: among claims actually kept in the final answer, the fraction whose citation list is non-empty and all of whose numbers are valid integer ranks, then macro-averaged over questions; questions with no kept claims are excluded. Only checks citation existence, not citation correctness. |
| Answered error rate | `error_rate_v2`: computed only on questions with action=answer and a strictly valid judge, the fraction with answer_acceptable=false; audit failures are not filled with 0; the denominator differs from claim support, so answered-audit coverage must be reported alongside. |

Only these five metrics are reported; judge coverage, category distribution, acceptability rate, claim-less questions, audit gaps, numerators/denominators and independence are diagnostics, not additional primary metrics.
Implementation and report generation are centered in [`src/evaluate.py`](src/evaluate.py); data are rounded to 4 decimals.

## 7. Tests and Running

Run the following from this project directory:

```bash
python3 -m pip install -r requirements.txt
python3 -B -m unittest discover -s tests
```

### 7.1 Offline Re-Summarizing (No Model Credentials Needed)

The completed report is in section 1. To save another copy, choose a new output directory:

```bash
python3 -B run_final_v2.py summary \
  --judged results/final \
  --output results/summary_answered_new
```

It outputs `report_runs.md`, `run_metrics.json`, `retrieval_metrics.json`, and refuses to overwrite existing files.
Omitting `--output` automatically uses a new timestamped directory; do not write again into an existing new report directory.

### 7.2 Rerun C, Then the Independent Judge

Run only in a terminal with `DEEPSEEK_API_KEY` and `DASHSCOPE_API_KEY` set; keys are not written to files:

```bash
python3 -B run_final_v2.py repair-c \
  --artifacts results/final --workers 4 --request-timeout 300
```

This command validates the archived complete 55-question A generation, A initial verification, B and A/B judge outputs, first keeps those stage files,
then continues from `A_verified.jsonl` to run C's added verification and gate, the independent judge and the summary; it does not treat A/B as external data inputs.
The new result directory includes `A.jsonl`, `A_verified.jsonl`, `B.jsonl`, `C.jsonl`, the three-arm judges, C logs and `summary/`.
C's gate runs sequentially; this command only redoes the later C flow, does not re-call the generator, does not overwrite the existing final archive, and does not claim completeness if it fails.

If the three arms really must be re-judged, run:

```bash
python3 -B run_final_v2.py judge \
  --artifacts results/final --workers 4 --request-timeout 300
```

`--artifacts` names the complete stage-artifact directory, default `results/final`; re-judging requires the complete heldout
`A.jsonl`, `A_verified.jsonl`, `B.jsonl`, `C.jsonl`, and these stage files are also kept in the new output.
It makes new judge calls and is not an offline summary; reorganization itself does not run this command.

### 7.3 From-Scratch Generation (Requires Separate Generator Authorization)

The full entry point is kept; the two currently authorized credentials are not used for the generator. After obtaining separate generator authorization and configuring `HY4_API_KEY`, use a new unused run-id:

```bash
python3 -B src/generate.py --retrieval runs/retrieval_page.jsonl --run-id A_new --split heldout
python3 -B src/verify.py --run runs/A_new.jsonl --mode auto
python3 -B src/abstain.py --run runs/A_new_verified.jsonl --run-id B_new --no-abstain
python3 -B src/abstain.py --run runs/A_new_verified.jsonl --run-id C_new
```

If another from-scratch run is launched, collect generation, initial verification and three-arm answers into the same new experiment output directory,
named `A.jsonl`, `A_verified.jsonl`, `B.jsonl`, `C.jsonl` respectively, then run the independent judge with `--artifacts` pointing at that stage-artifact directory.
These are also outputs of the new experiment, not external generated inputs; do not overwrite the existing `results/final/`.
To rebuild retrieval, run `python3 -B src/chunking.py` and `python3 -B src/retrieve.py --config page --k 16` (or para);
these rebuild commands write chunking/retrieval artifacts, and the frozen data are already built in, so they usually need not be run.

## 8. Offline Sentence-Level Source Demo

Existing demo: [`results/final/source_demo/index.html`](results/final/source_demo/index.html); double-click to view offline, with no server, network or model credentials.
It includes all 55 questions: 46 answered, 8 abstained, 1 clarified; it is not only successful questions.

- C's answer body is laid out as running text; click a sentence to see the guideline, PDF physical page, estimated printed page and the highlighted real source snippet.
- The A answer comparison is collapsed by default; when shown, citation markers are removed and periods tidied, without changing the original evaluation records.
- Citation numbers and claim IDs are used only in the embedded data and the downloadable source-locator JSON, not shown in the answer body; abstention/clarification attaches no sources.
- The builder checks guideline fingerprints, retrieval chunks against page text, verified snippets and character offsets, and raises on any missing or misaligned item rather than faking a location.
- A multi-sentence claim may split into display sentences sharing the original verified snippet; this does not mean new per-sentence model decisions; partial-answer boundaries are not disguised as sourced factual sentences.
- The current 271 C claims split into 309 display sentences, linking 41 physical pages across the 4 guidelines. This is a source-inspection demo, not live QA or medical advice.

Template: [`src/source_demo.html`](src/source_demo.html); builder: [`src/source_demo.py`](src/source_demo.py).
To rebuild, choose a new file to avoid overwriting the existing demo:

```bash
python3 -B src/source_demo.py \
  --judged results/final \
  --output results/final/source_demo/index_new.html
```

## 9. Findings and Experimental Limitations

1. **The statistical definition was corrected; this is not a new model-performance gain.** C's claim support is 46/46, fixed-answerable coverage is 43/46, and overall answered count is 46/55.
   The three have different numerator/denominator meanings and cannot be mixed; the actual answers and judge decisions are unchanged.
2. **Q046 still over-abstains.** Under this round's independent judge, of C's nine unanswered questions Q030/Q051/Q057/Q059/Q060/Q061/Q063 are reasonable abstentions and Q052 is a reasonable clarification; Q046 is judged partial with answer_acceptable=false.
   The fixed bank however lists Q030/Q046/Q051 in the answerable set, so all three count as coverage gaps; this is not the same definition as the judge's answer acceptability.
   Q046 has claims that passed verification and recovery, but the answer-check still finds no direct basis to answer and does not select the answerable part. This is a residual judgment issue, not code that completely forbids partial answers.
   Q046 is unanswered and thus does not enter the answered error rate; 0/46 cannot be equated with zero errors for the whole system. This round did not adjust prompts or this question's action to raise scores.
3. **Cost records have gaps and cannot support a strict equal-budget comparison.** C's added processing records 121 verifier calls with 13 cache hits; C's independent judge records 55 calls with 0 cache hits.
   A generation, initial verification and B are all outputs of this final experiment, but their saved records have cost zeroed, so these stages cannot be assumed to be zero-cost.
   Zero configured prices mean not configured, not that the real cost was 0; token logs also include logical usage for cache hits.
4. **This is not a new blind test or a dev finalization.** This heldout batch has already been used for defect analysis, so the final results are an exploratory corrective experiment; dev was not rerun during reorganization, and the configuration still does not mark finalization.
   This is a stage archive of one complete experiment, not a demotion of A/B to another version of input; but the archive itself cannot fill budget gaps, nor does it rewrite the actual execution times of stages.
5. **The independent judge is not human gold.** When the three arms are called separately, category may differ even with the same material; temperature=0 does not guarantee full repetition.
   Actual decisions and manual case review should be kept; the five-metric summary alone cannot assert across-the-board superiority over other arms.
6. **Metric semantics are limited.** "At least one support" may hide other errors within a question; citation completeness is not semantic correctness; a missing audit cannot be treated as correct; estimated printed pages cannot replace reliable physical-page location.

These issues are explicitly kept in the documentation and reports. The final directory is organized as one complete final_v2 experiment; file reorganization changes no real answers, model decisions or metrics.

## 10. Supplementary Materials Shipped with the Package (Not Part of Report Metrics)

The following four items were added after reorganization; none changes any answer, decision or metric:

1. **`sources/`**: the 4 NHC 2023 guideline PDFs. The `sources[].sha256` in `data/questions.json` matches the 4 files one by one.
   `src/chunking.py` needs only `data/pages.json` and reads no PDF; the PDFs serve only for document-fingerprint verification.
2. **`results/final/stage_raw/`**: raw records of the A generation and initial verification stages (with real `cost`).
   `A.jsonl` / `A_verified.jsonl` / `B.jsonl` are stage views with `cost` zeroed; stage_raw adds the raw records of the same run,
   whose answers, claims and verdicts match the corresponding stage views 55/55.
   Definition note: in that directory, `A_seed1_verified.jsonl` totals 663+45 (generator 28+27, verifier 635+18),
   identical role by role and token for token to the two roles in the d9 archive `A_judged_v2.jsonl`; there is no record conflict. See that directory's README.
3. **`results/final/token_usage.md` / `token_usage.json`**: per-stage token and call totals for the three arms.
   C's gate and C's judge come from this directory's records; A generation and initial verification come from stage_raw; A/B judge tokens are 0 in this directory's records, and the raw records of the same run are not shipped.
4. **`dev_exploration/`**: historical exploration records on the 14 dev questions, kept as an appendix for the dev-set tuning process. During dev tuning we observed that merely deleting unsupported sentences can make the outcome worse and can leave answers that are grounded but do not directly answer the question; this motivated the request-level sufficiency gate in C. These records use the earlier `bank_version=v2.0` and exploratory fields (`aligner`, `gold_audit`, `B2_*`); they are **not** the heldout three-arm results and **do not contribute to any reported metric**. See `dev_exploration/README.md`.
