# Eval run <run>

Split **test**, 8 cases, repeated 1×. Code ae5e270, typed-extraction-v61-no-printed-grid, receipt-vision-v7-indent. Private: this report lists case IDs and error kinds; share summary.json instead.

Sampling: temperature 0.1, seed none, schema enforced.

## Leaderboard

| Candidate | Cases passed | Mean score | Fields wrong of checked | Rows found | First answers valid | Every repeat / any repeat | Score spread | Failed to process | Time p50 / p95 |
|---|---|---|---|---|---|---|---|---|---|
| synthetic@v7-lines | 0 of 8 | 0.0% | 0 of 0 | — | 0 of 8 | — | — | 8 of 8 | 0.4 s / 0.7 s |
| synthetic@spans | 0 of 8 | 0.0% | 0 of 0 | — | 0 of 8 | — | — | 8 of 8 | 0.4 s / 0.7 s |

Cases passed counts the first repeat. Mean score is the share of checked fields and expected rows that came out right, with unprocessed documents scoring 0. A valid answer is a document that was read and extracted.

## Decision

**Format comparison: no model is ranked.**

Each candidate ran once per reading format, as <candidate>@<format>. The formats are measured and compared, never ranked: the choice is made from the numbers below and recorded in the reading spec.

## Vision candidates at the reading boundary

Each variant read the same documents (synthetic@v7-lines: 1 reads, synthetic@spans: 1 reads); the tables hold the reader and the parser only, before any reasoning. No model is ranked.

### Reader (photo)

| Variant | Lines missing | Lines extra | Lines out of order | Rows split | Rows merged | Money off its row | Money wrong | Money missing | Characters wrong | Key lines wrong | Indent wrong | Cells wrong | Boxes unusable | Box overlap (median) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| synthetic@v7-lines | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 33 | 0 of 33 | 0 of 33 | 0 of 1056 | 0 of 14 | 0 of 51 | unsupported 4 cases | unsupported 4 cases | unsupported 4 cases |
| synthetic@spans | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 33 | 0 of 33 | 0 of 33 | 0 of 1056 | 0 of 14 | 0 of 51 | 0 of 51 | 0 of 51 | 36.5% of the drawn box |

### Reader (text-PDF extraction)

| Variant | Lines missing | Lines extra | Lines out of order | Rows split | Rows merged | Money off its row | Money wrong | Money missing | Characters wrong |
|---|---|---|---|---|---|---|---|---|---|
| synthetic@v7-lines | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 200 | 0 of 200 | 0 of 200 | 0 of 5704 |
| synthetic@spans | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 212 | 0 of 200 | 0 of 200 | 0 of 200 | 0 of 5704 |

### Parser fidelity

| Variant | Words missing from the parse | Words added by the parse | Order changed | Boxes unusable | Boxes transformed wrongly | Rows split | Rows merged |
|---|---|---|---|---|---|---|---|
| synthetic@v7-lines | 0 of 156 | 0 of 156 | 0 of 51 | unsupported 4 cases | unsupported 4 cases | 0 of 51 | 0 of 51 |
| synthetic@spans | 0 of 156 | 0 of 156 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 | 0 of 51 |

## Per-stage scorecard

One table per stage, a column per candidate. Each cell is the stage's own errors over the things it handled (`n of m`); the stage is measured against the synthetic truth where there is one, and the parser against the reply it was given. `not checked`, `unsupported` and `not applicable` count cases and are never wrong answers. Each stage is counted on its own; a count says nothing about why another stage differs.

### Reader (photo)

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Lines missing | 0 of 51 | 0 of 51 |
| Lines extra | 0 of 51 | 0 of 51 |
| Lines out of order | 0 of 51 | 0 of 51 |
| Rows split | 0 of 51 | 0 of 51 |
| Rows merged | 0 of 51 | 0 of 51 |
| Money off its row | 0 of 33 | 0 of 33 |
| Money wrong | 0 of 33 | 0 of 33 |
| Money missing | 0 of 33 | 0 of 33 |
| Characters wrong | 0 of 1056 | 0 of 1056 |
| Key lines wrong | 0 of 14 | 0 of 14 |
| Indent wrong | 0 of 51 | 0 of 51 |
| Cells wrong | unsupported 4 cases | 0 of 51 |
| Boxes unusable | unsupported 4 cases | 0 of 51 |
| Box overlap (median) | unsupported 4 cases | 36.5% of the drawn box |

### Reader (text-PDF extraction)

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Lines missing | 0 of 212 | 0 of 212 |
| Lines extra | 0 of 212 | 0 of 212 |
| Lines out of order | 0 of 212 | 0 of 212 |
| Rows split | 0 of 212 | 0 of 212 |
| Rows merged | 0 of 212 | 0 of 212 |
| Money off its row | 0 of 200 | 0 of 200 |
| Money wrong | 0 of 200 | 0 of 200 |
| Money missing | 0 of 200 | 0 of 200 |
| Characters wrong | 0 of 5704 | 0 of 5704 |

### Parser fidelity

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Words missing from the parse | 0 of 156 | 0 of 156 |
| Words added by the parse | 0 of 156 | 0 of 156 |
| Order changed | 0 of 51 | 0 of 51 |
| Boxes unusable | unsupported 4 cases | 0 of 51 |
| Boxes transformed wrongly | unsupported 4 cases | 0 of 51 |
| Rows split | 0 of 51 | 0 of 51 |
| Rows merged | 0 of 51 | 0 of 51 |

### Shared page

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Documents by status | ran 8 | ran 8 |
| Lines omitted | 0 of 263 | 0 of 263 |
| Lines changed | 0 of 263 | 0 of 263 |
| Lines added | 0 of 263 | 0 of 263 |
| Indent changed | 0 of 51; unsupported 4 cases | 0 of 51; unsupported 4 cases |
| Cells changed | unsupported 8 cases | unsupported 8 cases |
| Size in characters | median 403, largest 2273 (8 documents) | median 403, largest 2273 (8 documents) |

### Engine

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Documents by status | ran 4; not run (no_positions) 4 | ran 8 |
| Amount lines with no engine row | 74 of 153; not applicable 4 cases | 74 of 153; not checked 4 cases |
| Amount lines placed with other amounts | 0 of 153; not applicable 4 cases | 0 of 153; not checked 4 cases |
| Answers' amounts no engine row holds | 64 of 112; not applicable 4 cases | 64 of 112; not checked 4 cases |
| Engine rows found | median 20.5, largest 38 (4 documents); not applicable 4 cases | median 20.5, largest 38 (4 documents); not checked 4 cases |

### Handoff

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Documents by status | ran 8 | ran 8 |
| Lines omitted | 0 of 263 | 0 of 263 |
| Lines changed | 0 of 263 | 0 of 263 |
| Lines added | 0 of 263 | 0 of 263 |
| Citations that resolve to no shared-page line | 0 of 263 | 0 of 263 |
| Size in characters | median 403, largest 2274 (8 documents) | median 403, largest 2274 (8 documents) |
| Size in prompt tokens | not checked 8 cases | not checked 8 cases |

### Shadow engine on positioned photo pages (the app does not use it)

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Shadow engine right | — | 0 of 21 |
| Shadow engine wrong | — | 0 of 21 |
| Answer rows the shadow engine did not place | — | 21 of 21 |
| Right in the engine only | — | not checked 4 cases |
| Right in the model only | — | not checked 4 cases |
| Right in both | — | not checked 4 cases |
| Wrong in both | — | not checked 4 cases |

### Amount lines of text PDFs, counted at each boundary

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Counted at the PDF extraction | 0 of 153 | 0 of 153 |
| Counted at the converter and shared page | 0 of 153 | 0 of 153 |
| Counted at the engine | 74 of 153 | 74 of 153 |
| Counted at the handoff and reasoning | 0 of 153 | 0 of 153 |

### Reasoning and final result

| Measure | synthetic@v7-lines | synthetic@spans |
|---|---|---|
| Reasoning documents by status | ran 8 | ran 8 |
| Final result documents by status | ran 8 | ran 8 |
| Checked fields wrong | not checked 8 cases | not checked 8 cases |
| Rows missing | not checked 8 cases | not checked 8 cases |
| Rows extra | not checked 8 cases | not checked 8 cases |
| Wrong money values | not checked 8 cases | not checked 8 cases |
| Money values from another field | not checked 8 cases | not checked 8 cases |
| Documents with a citation failure | 0 of 8 | 0 of 8 |
| Sent to review | not checked 8 cases | not checked 8 cases |
| Processing failures | 8 of 8 | 8 of 8 |
| Time per document | median 0.4 s, 95th percentile 0.7 s | median 0.4 s, 95th percentile 0.7 s |
| Documents that did not pass | 8 of 8 | 8 of 8 |

## Where to look

Private: this list holds case ids. Each document that did not pass, or was not graded and differs, is listed with every stage whose own measure differs from its input or from the truth or the answers, and the counts. Several stages can differ at once; the list counts each and does not rank them.

### synthetic@v7-lines

- `<case-1>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 61 of 73, Answers' amounts no engine row holds 59 of 71; Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 3 of 41; Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 8 of 8, Answers' amounts no engine row holds 5 of 5; Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 2 of 31; Final result: Processing failures 1 of 1.

### synthetic@spans

- `<case-1>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 61 of 73, Answers' amounts no engine row holds 59 of 71; Final result: Processing failures 1 of 1.
- `<case-2>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-3>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-4>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-5>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 3 of 41; Final result: Processing failures 1 of 1.
- `<case-6>` (repeat 1). Stages where this case differs: Final result: Processing failures 1 of 1.
- `<case-7>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 8 of 8, Answers' amounts no engine row holds 5 of 5; Final result: Processing failures 1 of 1.
- `<case-8>` (repeat 1). Stages where this case differs: Engine: Amount lines with no engine row 2 of 31; Final result: Processing failures 1 of 1.

## synthetic@v7-lines

Vision `synthetic-vision` (unknown), reasoning `synthetic-reasoning` (unknown).

Reading format: v7-lines (receipt-vision-v7-indent).

- Runs: 8 (8 extract_failed). Document type right in 0 of 8.
- Fully checked documents: 0; read perfectly: 0.
- First answers valid without a correction turn: 0 of 8. 20 model calls, 8 correction turns, 0 cut off at the token limit.
- Why documents failed: 8 schema_fail.

| Document | Field | Wrong of checked | Accuracy (95% interval) | Errors | Donor fixed: wrong of |
|---|---|---|---|---|---|

Text-PDF statements read by the old reader and by the table engine, side by side (2 statements, read from the saved reading with no model; more exact rows and more reconciled statements are better):

| Reader | Printed rows recorded exactly (date, amount, direction) | Statements that reconcile | Unplaced lines | Counted and left out | Reader failed |
|---|---|---|---|---|---|
| Old reader | 5 of 100 (5.0%) | 0 of 2 (0.0%) | n/a | 39 | 0 |
| Table engine | 29 of 100 (29.0%) | 1 of 2 (50.0%) | 59 | 71 | 0 |

Exact means the date and the signed amount both equal the printed row's. Reconciles means the recorded rows take the opening balance to the closing balance. Unplaced lines are printed lines the engine found no column for and listed for review; the old reader names none, and what it never took for a row is in no count. Counted and left out is what each reader itself counted as read but not recorded (rejected rows, undated rows and, for the engine, unplaced lines), so it is not comparable between the two.

Text-PDF pay stubs read by the pay engine (1 files, 3 stubs, read from the saved reading with no model; more exact values, more stubs whose checks hold and fewer sent to review are better):

| Reader | Pay values recorded exactly | Left out | Stubs whose checks hold | Stubs sent to review | Files split right | Unplaced lines | Reader failed |
|---|---|---|---|---|---|---|---|
| Pay engine | 46 of 46 (100.0%) | 0 | 3 of 3 | 0 of 3 | 1 of 1 | 0 | 0 |

Exact means the value in the this-period or year-to-date column equals the answer, matched to the answer's line by its label. Left out is an answer value the reader placed nowhere. Checks hold means every this-period value was placed and they add up to the answers' gross and net pay. Stubs sent to review are the stubs the engine's records put in To check. Split right means the engine made as many parts as the file has stubs, each holding its stub's net pay. Unplaced lines are printed lines the engine found no column for and listed.

Guesses the engine made: none. A guess is right when the values it chose equal the answers.

Text-PDF receipts and invoices read by the item engine (1 files, 5 lines, read from the saved reading with no model; more exact lines and more documents whose checks hold are better):

| Reader | Lines recorded exactly | Left out | Documents whose checks hold | Documents sent to review | Files split right | Files that split | Unplaced lines | Reader failed |
|---|---|---|---|---|---|---|---|---|
| Item engine | 0 of 5 (0.0%) | 5 | 0 of 1 | 0 | 0 of 0 | 0 | 0 | 0 |

Exact means the line's amount equals the answer's line total (a receipt's signed, an invoice's by magnitude), matched to the answer's line by amount. Left out is an answer line the engine placed nowhere. Checks hold means every line was placed and a receipt's item rows add up to its answers' subtotal (an invoice's lines to its total). Documents sent to review are the receipts and invoices the engine's records put in To check. Files that split are files that hold several invoices or that the split rule cut into several; split right means the rule made as many parts as the file has invoices, each holding its invoice's total. Unplaced lines are printed lines the engine found no column for and listed.

Receipt items on their printed row (3 receipts with checked items, counted from the reading's lines with no model): 12 of 12 items (100.0%) read with their price on the same line; 0 split from their price (the price on a line of its own, within two lines of the name); 0 whose price was read but whose name was found nowhere near it; 0 whose price was read on no line. 3 of 3 receipts kept every item whole.

**Stage capture** (docs/evals.md "Stage capture and replay"): what each stage of the reading pipeline produced, per document read.

| Stage | Ran | Not run (reason) | Missing (reason) |
|---|---|---|---|
| reader | 8 | — | — |
| parser | 8 | — | — |
| shared_page | 8 | — | — |
| engine | 4 | no_positions 4 | — |
| handoff | 8 | — | — |
| reasoning | 8 | — | — |
| final | 8 | — | — |

| Stratum | Value | Cases passed | Fields wrong of checked |
|---|---|---|---|
| document_type | bank_statement | 0 of 2 | 0 of 0 |
| document_type | bill | 0 of 1 | 0 of 0 |
| document_type | credit_card_statement | 0 of 1 | 0 of 0 |
| document_type | paystub | 0 of 1 | 0 of 0 |
| document_type | receipt | 0 of 3 | 0 of 0 |
| source_kind | native_pdf | 0 of 4 | 0 of 0 |
| source_kind | scan | 0 of 4 | 0 of 0 |
| pages | 1 | 0 of 5 | 0 of 0 |
| pages | 2-3 | 0 of 3 | 0 of 0 |
| tag | aligned | 0 of 2 | 0 of 0 |
| tag | date_format | 0 of 1 | 0 of 0 |
| tag | duplicates | 0 of 1 | 0 of 0 |
| tag | multi_page | 0 of 1 | 0 of 0 |

Time per document: median 0.4 s, 95th percentile 0.7 s (whole pipeline). 20 model calls, 0 prompt and 0 completion tokens.

Compared with <run>: newly failing none; newly passing none.

Cases that did not pass (first repeat): <case-1>, <case-2>, <case-3>, <case-4>, <case-5>, <case-6>, <case-7>, <case-8>.

## synthetic@spans

Vision `synthetic-vision` (unknown), reasoning `synthetic-reasoning` (unknown).

Reading format: spans (receipt-vision-spans-1).

- Runs: 8 (8 extract_failed). Document type right in 0 of 8.
- Fully checked documents: 0; read perfectly: 0.
- First answers valid without a correction turn: 0 of 8. 20 model calls, 8 correction turns, 0 cut off at the token limit.
- Why documents failed: 8 schema_fail.

| Document | Field | Wrong of checked | Accuracy (95% interval) | Errors | Donor fixed: wrong of |
|---|---|---|---|---|---|

Text-PDF statements read by the old reader and by the table engine, side by side (2 statements, read from the saved reading with no model; more exact rows and more reconciled statements are better):

| Reader | Printed rows recorded exactly (date, amount, direction) | Statements that reconcile | Unplaced lines | Counted and left out | Reader failed |
|---|---|---|---|---|---|
| Old reader | 5 of 100 (5.0%) | 0 of 2 (0.0%) | n/a | 39 | 0 |
| Table engine | 29 of 100 (29.0%) | 1 of 2 (50.0%) | 59 | 71 | 0 |

Exact means the date and the signed amount both equal the printed row's. Reconciles means the recorded rows take the opening balance to the closing balance. Unplaced lines are printed lines the engine found no column for and listed for review; the old reader names none, and what it never took for a row is in no count. Counted and left out is what each reader itself counted as read but not recorded (rejected rows, undated rows and, for the engine, unplaced lines), so it is not comparable between the two.

Text-PDF pay stubs read by the pay engine (1 files, 3 stubs, read from the saved reading with no model; more exact values, more stubs whose checks hold and fewer sent to review are better):

| Reader | Pay values recorded exactly | Left out | Stubs whose checks hold | Stubs sent to review | Files split right | Unplaced lines | Reader failed |
|---|---|---|---|---|---|---|---|
| Pay engine | 46 of 46 (100.0%) | 0 | 3 of 3 | 0 of 3 | 1 of 1 | 0 | 0 |

Exact means the value in the this-period or year-to-date column equals the answer, matched to the answer's line by its label. Left out is an answer value the reader placed nowhere. Checks hold means every this-period value was placed and they add up to the answers' gross and net pay. Stubs sent to review are the stubs the engine's records put in To check. Split right means the engine made as many parts as the file has stubs, each holding its stub's net pay. Unplaced lines are printed lines the engine found no column for and listed.

Guesses the engine made: none. A guess is right when the values it chose equal the answers.

Text-PDF receipts and invoices read by the item engine (1 files, 5 lines, read from the saved reading with no model; more exact lines and more documents whose checks hold are better):

| Reader | Lines recorded exactly | Left out | Documents whose checks hold | Documents sent to review | Files split right | Files that split | Unplaced lines | Reader failed |
|---|---|---|---|---|---|---|---|---|
| Item engine | 0 of 5 (0.0%) | 5 | 0 of 1 | 0 | 0 of 0 | 0 | 0 | 0 |

Exact means the line's amount equals the answer's line total (a receipt's signed, an invoice's by magnitude), matched to the answer's line by amount. Left out is an answer line the engine placed nowhere. Checks hold means every line was placed and a receipt's item rows add up to its answers' subtotal (an invoice's lines to its total). Documents sent to review are the receipts and invoices the engine's records put in To check. Files that split are files that hold several invoices or that the split rule cut into several; split right means the rule made as many parts as the file has invoices, each holding its invoice's total. Unplaced lines are printed lines the engine found no column for and listed.

Receipt items on their printed row (3 receipts with checked items, counted from the reading's lines with no model): 12 of 12 items (100.0%) read with their price on the same line; 0 split from their price (the price on a line of its own, within two lines of the name); 0 whose price was read but whose name was found nowhere near it; 0 whose price was read on no line. 3 of 3 receipts kept every item whole.

**Stage capture** (docs/evals.md "Stage capture and replay"): what each stage of the reading pipeline produced, per document read.

| Stage | Ran | Not run (reason) | Missing (reason) |
|---|---|---|---|
| reader | 8 | — | — |
| parser | 8 | — | — |
| shared_page | 8 | — | — |
| engine | 8 | — | — |
| handoff | 8 | — | — |
| reasoning | 8 | — | — |
| final | 8 | — | — |

| Stratum | Value | Cases passed | Fields wrong of checked |
|---|---|---|---|
| document_type | bank_statement | 0 of 2 | 0 of 0 |
| document_type | bill | 0 of 1 | 0 of 0 |
| document_type | credit_card_statement | 0 of 1 | 0 of 0 |
| document_type | paystub | 0 of 1 | 0 of 0 |
| document_type | receipt | 0 of 3 | 0 of 0 |
| source_kind | native_pdf | 0 of 4 | 0 of 0 |
| source_kind | scan | 0 of 4 | 0 of 0 |
| pages | 1 | 0 of 5 | 0 of 0 |
| pages | 2-3 | 0 of 3 | 0 of 0 |
| tag | aligned | 0 of 2 | 0 of 0 |
| tag | date_format | 0 of 1 | 0 of 0 |
| tag | duplicates | 0 of 1 | 0 of 0 |
| tag | multi_page | 0 of 1 | 0 of 0 |

Time per document: median 0.4 s, 95th percentile 0.7 s (whole pipeline). 20 model calls, 0 prompt and 0 completion tokens.

Compared with <run>: newly failing none; newly passing none.

Cases that did not pass (first repeat): <case-1>, <case-2>, <case-3>, <case-4>, <case-5>, <case-6>, <case-7>, <case-8>.

Accuracy counts only documents that were read and extracted; the others are counted by status above. A pass means every checked field is right and, where the row list was confirmed complete, every row is found once. Few or no errors in a small sample does not show that errors are rare. Results from different people's documents are different workloads, not a controlled comparison: compare models on the same run.
