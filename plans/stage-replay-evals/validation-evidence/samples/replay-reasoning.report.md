# Eval run <run>

Replay of run <run>, stage **reasoning**, 8 cases, repeated 2×. Code cfeb509. Private: this report lists case IDs and error kinds; share summary.json instead.

## Decision

**Reasoning replay: no model is ranked.**

Each captured variant of run <run> was replayed apart: its saved reading went through the app's own extraction with each reasoning candidate below, after the handoff recomputed from it was checked to equal the handoff in use. No vision model was configured or called. The candidates are measured on the same handoffs and compared by the counts below, never ranked.

Test cases inspected here count as tuning if you change code from them.

## Reasoning candidates on the saved readings

| Candidate | Reasoning model | Cases run | Scored | Not scored |
|---|---|---|---|---|
| synthetic+r-one | `test-reasoning` | 16 (16 extract_failed) | 16 of 16 | 0 of 16 |
| synthetic+r-two | `reasoner` | 16 (16 extract_failed) | 16 of 16 | 0 of 16 |

## Per-stage scorecard

One table per stage, a column per candidate. Each cell is the stage's own errors over the things it handled (`n of m`); the stage is measured against the synthetic truth where there is one, and the parser against the reply it was given. `not checked`, `unsupported` and `not applicable` count cases and are never wrong answers. Each stage is counted on its own; a count says nothing about why another stage differs.

### Shared page

| Measure | synthetic+r-one | synthetic+r-two |
|---|---|---|
| Documents by status | — | — |

### Engine

| Measure | synthetic+r-one | synthetic+r-two |
|---|---|---|
| Documents by status | — | — |

### Handoff

| Measure | synthetic+r-one | synthetic+r-two |
|---|---|---|
| Documents by status | — | — |

### Reasoning and final result

| Measure | synthetic+r-one | synthetic+r-two |
|---|---|---|
| Reasoning documents by status | ran 16 | ran 16 |
| Final result documents by status | ran 16 | ran 16 |
| Checked fields wrong | not checked 16 cases | not checked 16 cases |
| Rows missing | not checked 16 cases | not checked 16 cases |
| Rows extra | not checked 16 cases | not checked 16 cases |
| Wrong money values | not checked 16 cases | not checked 16 cases |
| Money values from another field | not checked 16 cases | not checked 16 cases |
| Documents with a citation failure | 0 of 16 | 0 of 16 |
| Sent to review | not checked 16 cases | not checked 16 cases |
| Processing failures | 16 of 16 | 16 of 16 |
| Time per document | median 0.3 s, 95th percentile 0.6 s | median 0.3 s, 95th percentile 0.6 s |
| Documents that did not pass | 16 of 16 | 16 of 16 |

## Where to look

Private: this list holds case ids. Each document that did not pass, or was not graded and differs, is listed with every stage whose own measure differs from its input or from the truth or the answers, and the counts. Several stages can differ at once; the list counts each and does not rank them.

### synthetic+r-one

- `<case-1>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-1>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.

### synthetic+r-two

- `<case-1>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-1>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 2). Stages where this case differs: Final result: Processing failures 1 of 1.

## synthetic+r-one

- Cases replayed: 16 (16 extract_failed).


**Stage capture** (docs/evals.md "Stage capture and replay"): what each stage of the reading pipeline produced, per document read.

| Stage | Ran | Not run (reason) | Missing (reason) |
|---|---|---|---|
| reasoning | 16 | — | — |
| final | 16 | — | — |

## synthetic+r-two

- Cases replayed: 16 (16 extract_failed).


**Stage capture** (docs/evals.md "Stage capture and replay"): what each stage of the reading pipeline produced, per document read.

| Stage | Ran | Not run (reason) | Missing (reason) |
|---|---|---|---|
| reasoning | 16 | — | — |
| final | 16 | — | — |
