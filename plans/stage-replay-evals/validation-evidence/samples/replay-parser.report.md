# Eval run <run>

Replay of run <run>, stage **parser**, 8 cases, repeated 2×. Code cfeb509. Private: this report lists case IDs and error kinds; share summary.json instead.

## Decision

**One-stage replay: no model is ranked.**

This run recomputed the parser stage with the current code from run <run>, calling no model. The A/B below sets each measure of the replayed stage and the later stages against the baseline's; it measures a code change, never a model.

## One-stage A/B against <run>

Stage versions, baseline then replay: parser pdf-converter-1 then pdf-converter-1; shared_page 1 then 1; engine table-engines-1 then table-engines-1; handoff handoff-1 then handoff-1.

Test cases inspected here count as tuning if you change code from them.

`better` means fewer errors in that measure than the baseline. Every count is out of the measure checks made (a variant, case, repeat and measure each). `not comparable` gives its reason and is never counted as better, worse or the same. Measures that only describe size, and measures neither side could check, are left out.

### synthetic: test cases (16 case runs)

| Stage | Measure | Better | Worse | Same | Not comparable |
|---|---|---|---|---|---|
| parser | Rows split | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| parser | Rows merged | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| parser | Boxes unusable | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| parser | Words missing from the parse | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| parser | Words added by the parse | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| parser | Order changed | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| parser | Boxes transformed wrongly | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| shared_page | Lines omitted | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| shared_page | Lines changed | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| shared_page | Lines added | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| shared_page | Indent changed | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| shared_page | Cells changed | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| engine | Amount lines with no engine row | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| engine | Amount lines placed with other amounts | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| engine | Answers' amounts no engine row holds | 0 of 8 | 0 of 8 | 0 of 8 | 8 of 8 (not applicable 8) |
| handoff | Lines omitted | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| handoff | Lines changed | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| handoff | Lines added | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |
| handoff | Citations that resolve to no shared-page line | 0 of 16 | 0 of 16 | 8 of 16 | 8 of 16 (not applicable 8) |

Regressions (a measure got worse), by case id: none.

Breakdowns by document type, source kind and tag (a group of fewer than 3 cases is marked few):

| Group | Cases | Better | Worse | Same | Not comparable |
|---|---|---|---|---|---|
| document_type bank_statement (few) | 2 | 0 | 0 | 0 | 76 |
| document_type bill (few) | 1 | 0 | 0 | 26 | 0 |
| document_type credit_card_statement (few) | 1 | 0 | 0 | 26 | 0 |
| document_type paystub (few) | 1 | 0 | 0 | 0 | 38 |
| document_type receipt | 3 | 0 | 0 | 52 | 38 |
| source_kind native_pdf | 4 | 0 | 0 | 0 | 152 |
| source_kind scan | 4 | 0 | 0 | 104 | 0 |
| tag aligned (few) | 2 | 0 | 0 | 0 | 76 |
| tag date_format (few) | 1 | 0 | 0 | 26 | 0 |
| tag duplicates (few) | 1 | 0 | 0 | 26 | 0 |
| tag multi_page (few) | 1 | 0 | 0 | 0 | 38 |

Not scored in synthetic: not applicable 8.

## Per-stage scorecard

One table per stage, a column per candidate. Each cell is the stage's own errors over the things it handled (`n of m`); the stage is measured against the synthetic truth where there is one, and the parser against the reply it was given. `not checked`, `unsupported` and `not applicable` count cases and are never wrong answers. Each stage is counted on its own; a count says nothing about why another stage differs.

### Parser fidelity

| Measure | synthetic |
|---|---|
| Words missing from the parse | 0 of 312 |
| Words added by the parse | 0 of 312 |
| Order changed | 0 of 102 |
| Boxes unusable | unsupported 8 cases |
| Boxes transformed wrongly | unsupported 8 cases |
| Rows split | 0 of 102 |
| Rows merged | 0 of 102 |

### Shared page

| Measure | synthetic |
|---|---|
| Documents by status | ran 8; not run (not_applicable) 8 |
| Lines omitted | 0 of 102 |
| Lines changed | 0 of 102 |
| Lines added | 0 of 102 |
| Indent changed | 0 of 102 |
| Cells changed | unsupported 8 cases |
| Size in characters | median 243, largest 478 (8 documents) |

### Engine

| Measure | synthetic |
|---|---|
| Documents by status | not run (no_positions) 8; not run (not_applicable) 8 |
| Amount lines with no engine row | not applicable 8 cases |
| Amount lines placed with other amounts | not applicable 8 cases |
| Answers' amounts no engine row holds | not applicable 8 cases |
| Engine rows found | not applicable 8 cases |

### Handoff

| Measure | synthetic |
|---|---|
| Documents by status | ran 8; not run (not_applicable) 8 |
| Lines omitted | 0 of 102 |
| Lines changed | 0 of 102 |
| Lines added | 0 of 102 |
| Citations that resolve to no shared-page line | 0 of 102 |
| Size in characters | median 243, largest 478 (8 documents) |
| Size in prompt tokens | not checked 8 cases |

### Reasoning and final result

| Measure | synthetic |
|---|---|
| Reasoning documents by status | — |
| Final result documents by status | — |
| Checked fields wrong | — |
| Rows missing | — |
| Rows extra | — |
| Wrong money values | — |
| Money values from another field | — |
| Documents with a citation failure | — |
| Sent to review | — |
| Processing failures | — |
| Time per document | — |
| Documents that did not pass | — |

## synthetic

- Cases replayed: 16 (8 not_scored, 8 replayed).


**Stage capture** (docs/evals.md "Stage capture and replay"): what each stage of the reading pipeline produced, per document read.

| Stage | Ran | Not run (reason) | Missing (reason) |
|---|---|---|---|
| parser | 8 | not_applicable 8 | — |
| shared_page | 8 | not_applicable 8 | — |
| engine | 0 | no_positions 8, not_applicable 8 | — |
| handoff | 8 | not_applicable 8 | — |
