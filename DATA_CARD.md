# Data Card: Dietary-Guideline Evidence QA

**Release:** `final_v2` · **Language:** Simplified Chinese

This dataset evaluates whether answers to dietary questions are supported by a fixed collection of four guidelines. This card documents the sources, question bank, evidence spans, and evaluation split used in the D9 experiments. The dataset is intended for research, teaching, and offline evidence inspection, not clinical use.

## Sources and permissions

The corpus contains four 2023 guideline PDFs from the [official release notice](https://www.nhc.gov.cn/wjw/c100378/202301/7faed9993c9b45aea158c5335346f282.shtml), dated 2023-01-12. Only the guideline PDFs are used, not the companion Q&A attachments. The four official downloads were checked against the local PDFs and the SHA-256 values in [`data/questions.json`](data/questions.json); all four matched byte for byte.

| Source ID | 2023 guideline and official PDF | Physical pages | Non-whitespace characters | Question–span records | SHA-256 prefix |
| --- | --- | ---: | ---: | ---: | --- |
| `hypertension_2023` | [Adult hypertension](https://www.nhc.gov.cn/wjw/c100378/202301/7faed9993c9b45aea158c5335346f282/files/1732844468193_68545.pdf) | 56 | 32,325 | 84 | `e6c5227d` |
| `lipids_2023` | [Adult hyperlipidemia](https://www.nhc.gov.cn/wjw/c100378/202301/7faed9993c9b45aea158c5335346f282/files/1732844468018_41219.pdf) | 45 | 23,315 | 48 | `595f0f33` |
| `diabetes_2023` | [Adult diabetes](https://www.nhc.gov.cn/wjw/c100378/202301/7faed9993c9b45aea158c5335346f282/files/1732844468278_20318.pdf) | 64 | 37,679 | 79 | `2e03cd9e` |
| `growth_2023` | [Growth retardation in children and adolescents](https://www.nhc.gov.cn/wjw/c100378/202301/7faed9993c9b45aea158c5335346f282/files/1732844467736_68919.pdf) | 36 | 18,643 | 61 | `74d67776` |
| **Total** | | **201** | **111,962** | **272** | |

- **Guideline PDFs:** The publisher provides all four PDFs as public reference documents. The release notice does not specify an open redistribution license. The `sources/` directory contains the exact PDFs used for fingerprint verification.
- **Source-derived material:** Page text, chunks, reference quotes, retrieval logs, and the offline demo contain text from the guidelines. No additional license is granted for that text.
- **Project artifacts:** The question bank, generated answers, verifier records, and judge outputs are project artifacts. This package does not assign them a standalone open license.

## Construction and per-question provenance

- The project team drafted the question bank from the four guidelines with AI assistance. One reviewer checked all 69 items; the questions did not undergo clinical expert review. Patient scenarios are synthetic and use no real patient records or user conversations.
- [`data/questions.json`](data/questions.json) stores each question's stable ID, Chinese text, and evaluation type, alongside document-level source metadata.
- [`data/pages.json`](data/pages.json) contains normalized per-page text. [`data/evidence_spans.json`](data/evidence_spans.json) links each question ID to zero or more reference passages using `source_id`, a 1-based physical PDF page, a half-open page-character interval `[start, end)`, and the quoted text. All **272 question–span records** matched the corresponding page slice. These are **150 distinct source/page/interval locations**; the same location may support multiple questions. Q052 is the only question with no reference span.
- [`corpus/chunks_page.jsonl`](corpus/chunks_page.jsonl) and [`corpus/chunks_para.jsonl`](corpus/chunks_para.jsonl) contain **201 page chunks and 479 paragraph chunks**, respectively. All 680 chunk texts matched their declared page slices. The final generation uses the top 16 page chunks; paragraph chunks are a separate retrieval diagnostic. The same source corpus is intentionally shared across both question splits.
- The formal JSONL traces join back to the bank by `question_id`. Retrieved chunks carry source ID, version, PDF page, offsets, and document fingerprint. The verifier records its decision and, where available, the exact quote and offsets within the cited chunk. The [offline source-inspection demo](results/final/source_demo/index.html) links retained C claims back to the source text. Exact quote recovery verifies location, not that the claim follows from the quote.

## Frozen split and overlap check

[`corpus/split.json`](corpus/split.json) records the split, its seed (`20261209`), and the SHA-256 of the question file. The 14 dev questions were used for [method exploration](dev_exploration/README.md). The [A/B/C results](results/final/summary_required/report_runs.md) use the 55 held-out questions. The team also examined held-out outputs for error analysis.

| Split | Questions | Answerable | Partially answerable | Ambiguous | Unanswerable | Span records |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Dev | 14 | 10 | 2 | 1 | 1 | 65 |
| Held-out | 55 | 41 | 5 | 4 | 5 | 207 |
| **Total** | **69** | **51** | **7** | **5** | **6** | **272** |

**Question overlap checks:**

| Check | Result |
| --- | --- |
| Duplicate question IDs in the bank or within either split | 0; the two splits together cover all 69 IDs |
| Shared question IDs across dev and held-out | 0 |
| Exact duplicate question texts | 0 within either split and 0 across splits |
| Duplicate texts after Unicode NFKC normalization, case folding, and removal of whitespace and Unicode punctuation | 0 within either split and 0 across splits |
| Rows removed | 0 |

The check covers exact and normalized text within the question bank. It does not assess paraphrase overlap, external benchmarks, or model pretraining exposure. No questions were imported from external benchmarks.

## Evaluation boundary and validation

- Generation and request-level gating use the question text and retrieved evidence. The independent judge evaluates each response against those inputs. Reference spans are used for span recall; question types are used for coverage and diagnostics.
- The five reported measures are span recall at the generation depth, question-level claim support (at least one retained claim judged supported among answered questions), citation completeness (citation presence and valid ranks, not semantic correctness), error rate among answered questions with valid judge decisions, and coverage among answerable or partially answerable questions. Coverage uses **46** held-out questions as its denominator; it is not the share of all 55 questions answered. See the [five-metric report](results/final/summary_required/report_runs.md) and the separate [human sample audit](results/final/manual_sample_audit.md).
- From the project root, run `python3 -B -m unittest discover -s tests` to check bank and split consistency, span read-back, source provenance, and the archived metrics. Run `python3 -B src/runlog.py validate results/final/C_judged_v2.jsonl` to check log structure and citeable spans; the same validator accepts the A and B log paths. See [README](README.md) for offline replay instructions. The checked-in page text, not the PDFs, is the runtime input for rebuilding the chunks.

To repeat the split-overlap check without model calls or writes, run from the project root:

```bash
python3 -B - <<'PY'
import hashlib, json, unicodedata
from pathlib import Path

bank = Path('data/questions.json').read_bytes()
rows = json.loads(bank)['questions']
split = json.loads(Path('corpus/split.json').read_text(encoding='utf-8'))
assert hashlib.sha256(bank).hexdigest() == split['questions_sha256']
by_id = {row['id']: row['question'] for row in rows}
dev, held = (split['splits'][key] for key in ('dev', 'heldout'))
assert len(rows) == len(by_id) == len(set(dev) | set(held)) == 69
assert len(dev) == len(set(dev)) == 14 and len(held) == len(set(held)) == 55
assert set(by_id) == set(dev) | set(held) and not set(dev) & set(held)

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('P'))

for label, transform in [('exact', lambda text: text), ('normalized', normalize)]:
    d = {transform(by_id[i]) for i in dev}
    h = {transform(by_id[i]) for i in held}
    assert len(d) == len(dev) and len(h) == len(held) and not d & h
    print(f'{label}: {len(d)} unique dev, {len(h)} unique held-out, {len(d & h)} shared')
PY
```
