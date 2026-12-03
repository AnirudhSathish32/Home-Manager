```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 1fee786c37f8a6d37c6415335ff61ae6bd8e4d03
end_head: 8d15b52   # the code commit; the handoff commit follows it
commit: 8d15b52
changed_files:
  - src/home_manager/documents/extraction.py
  - src/home_manager/finance/investments.py        # the carried finding only
  - tests/test_investment_engine_record.py
  - tests/test_investment_corrections.py           # the carried finding's test only
checks:
  - command: '.venv/bin/python -m pytest tests/test_investment_engine_record.py -k "sc182 or sc180_b or sc186_multi or multi_retry or multi_duplicate or multi_restart or multi_concurrent or split_then_one or split_correction" -q'
    exit_code: 0   # 21 passed
  - command: ".venv/bin/python -m pytest tests/test_investment_corrections.py tests/test_investment_engine_record.py -q"
    exit_code: 0   # 96 passed (21 + 75)
  - command: ".venv/bin/python -m pytest tests/test_document_split.py tests/test_bill_split.py tests/test_paystub_split.py tests/test_receipt_segments.py tests/test_invoice_engine.py -q"
    exit_code: 1   # 19 failed, 203 passed. The SAME 19 fail at START_HEAD (checked in a throwaway worktree of 1fee786): migration step 085 raises "duplicate column name: price_text" when those files re-run the later steps on a rewound library. Not caused by this slice; see Open issues.
  - command: ".venv/bin/python -m pytest tests/test_investments.py tests/test_statement_assets.py tests/test_investment_confirmations.py tests/test_provenance.py tests/test_extraction.py tests/test_tax_lots.py -q"
    exit_code: 0   # 86 passed
  - command: ".venv/bin/python -m pytest tests/test_receipt_engine_record.py tests/test_bill_engine_record.py tests/test_paystub_engine_record.py tests/test_layout_consumers.py -q"
    exit_code: 0   # 205 passed
  - command: ".venv/bin/python -m ruff check src tests/test_investment_engine_record.py tests/test_investment_corrections.py"
    exit_code: 0
  - command: "mutation probes (not committed; extraction.py restored from a copy and diff-checked): no printed-key account, household flag zeroed, uncertain reason dropped, part read on the whole file's lines"
    exit_code: 1   # each made the matching tests fail (sc182 step 1 key test; sc182 step 1 + sc186_multi; sc182 step 2 / step 4; sc182 step 1 x3 + sc186_multi)
escalations: []
```

# SL-06 handoff: several accounts in one file

## What changed
`documents/extraction.py` (no migration, no docs):
- **`investment_parts(run, parse, lines, split_notes, holdings)`** (P9): no text page (`holdings` None) → one part as before; the user's split (`user_split`) wins and raises no issue (a stale one adds today's "How you split this file no longer matches…" note); an engine failure (`HOLDINGS_FAILED`) is never split by the rule; else `investment_tables.account_parts`: a certain split gives its parts (index ranges, checked to cover the file in order, else logged and one part), an uncertain one gives one part and its reason, which `run` appends to that reading's `notes` (a review issue). **No per-part `Classification`** for this kind: `run` repeats the file's classification per part (C-model-calls: one Classification, then a summary and a rows request per part).
- **A split part's account is its own first printed key** (D-P2): `read(..., split=True)` replaces the summary's `account_reference` with the last four of the part's first key line (`holding_part.reading.keys[0]`, which only holds the part's own lines), citing that line (`with_printed_account`). The model's reference is not used (tested with the reference left out).
- `record(..., parts=n)`: the receipt `SPLIT_NOTE` is no longer added to an investment statement; the record note `INVESTMENT_SPLIT_NOTE` ("This file holds N accounts, so each was read as its own statement.") is, only for a split the user didn't make or confirm.
- **Household cross-check** (FR-193): for a split part, `household_matches(whole-file holdings, the part's last four, its printed ending value)` goes into `holding_flags["household"]`; `summary_checks` adds it to `cross_checks` (IN-MULTI: 5 and 3, as EXP_MULTI).
- `split()`: the segments of a file whose latest succeeded run is an `investment_statement` are labelled `kind: "investment_statement"` with an empty `display` and no record join.

`finance/investments.py` (the carried SL-05 finding, one line): `write_holdings` holds a value correction for every holding the reading did not give a **value** (`not in valued`, was `not in written`), with the same "wasn't applied" issue; the correction row stays and applies again (`reapply_holding`) when a later reading prints a value. `test_open_question_…` in `tests/test_investment_corrections.py` is flipped (now `…_is_held_with_the_issue_and_applies_again_when_a_later_reading_prints_a_value`); every other correction test passes unchanged.

Tests (`tests/test_investment_engine_record.py`, a new SL-06 section, 21 tests): SC-182 step 1 (engine level: parts on pages 2/3, page 1 the household's other table, each part's rows/anchors/keys on its own pages; record level: EXP_MULTI for both accounts, model calls, segments 0/1 not confirmed, the segments view labels, each part cites only its own pages and part 1's ending is never 18,000.00; account from the printed key), step 2 (IN-MULTI-UNSURE: one statement, exactly one issue, five holdings, one account, no segment), step 3 (your split wins, no issue, Extract again keeps it), step 4 ((i) and (ii) read as one with the issue; same on re-read), step 5 (key words), SC-180 (b) (failed engine: one statement, note, no split, one `log_failure` with no document text; the rule's `account_parts` is not asked; **a split you made survives a failure and each part gets the failure note**), SC-186 IN-MULTI (rows ids included, notes, issues, guesses, evidence, segments, same model calls), and the variants: retry (summary for part 1 fails, nothing published, Extract again = step 1's end state), duplicate capture, restart, concurrent (one run), split-then-read-as-one (account 2222's rows byte-identical, two accounts, two values), and `test_split_correction_…` (a correction on 2222's SYSP stays on that holding across Extract again, a re-split to one part and back to two; never reaches 1111; no "Your change" issue on 1111).

## Decisions and deviations to check
1. **Split-note wording vs the fixtures' facts.** The plan's `INVESTMENT_SPLIT_NOTE` has no word "split", but `fx.SPLIT_NOTE_FACTS = ("split", "2 accounts")` (SL-01) asks for it as a substring. I kept the plan's text (it is quoted in P9) and the test asserts the facts as "2 accounts" and "each was read as its own statement". If the orchestrator wants the literal word, change the constant to e.g. "This file holds N accounts, so it was split and each was read as its own statement." (one string, no other change). `tests/investment_engine_fixtures.py` was not edited (not in the slice's file list).
2. **A user's split with a failed engine.** The plan says "`HOLDINGS_FAILED` → one part", but `save_segments` deletes every segment row (the user's included) when the run has one part, so a user's split would be lost on an engine fault. I let the user's split win (their parts are read like scans with the failure note); the rule never splits on failure. Tested.
3. **No text page** (`holdings` None) keeps one part even if the user saved a split (as today: FR-195).
4. **The household check** applies only to a split part (certain split or the user's), not to a file read as one.
5. **Uncertain issue** is appended to part 0's `notes` only when the file is one part and the split isn't the user's/confirmed (as the bill reasons).
6. A failed rule (exception, or parts that don't tile the file) logs `account split` (no text) and reads one statement with no issue.

## Open issues (not this slice)
- **19 tests of the SL-06 "unchanged" regression command fail, at START_HEAD too**: `tests/test_document_split.py` (17) and `tests/test_paystub_split.py` (2: `test_sc75_…`). They replay migrations on hand-built old libraries and now stop at **step 085** (`MigrationError: … stopped at step 085` from `sqlite3.OperationalError: duplicate column name: price_text`: these tests build a current library, lower `user_version` to simulate an old one and run the later steps again, and 085's plain `ALTER TABLE … ADD COLUMN` is not repeatable the way the earlier steps are). They are not in `baseline-failures.txt` (taken before SL-03 added 085), so they come from SL-03's migration and the plan's "unchanged" claim for these files is wrong. Needs a decision by the orchestrator (a fixture edit the contract's SC-184 list doesn't name, or the migration made tolerant). I did not touch it.
- SC-182 step 3 and the split-then-one variant use `ExtractionService.set_split` (what `PUT …/segments` calls through the manager), not HTTP, as SL-05 did for corrections.
- Provenance and Find for a split file's parts, `Investments.valuation(id)["notes"]` and the page are SL-07; docs (`docs/documents.md` etc.) are SL-09.
- `docs/open-work.md` and `progress.yaml` were modified before this slice and are left unstaged and untouched.

## Narrative
Wired the account split into Run as bills do, reusing SL-02's `account_parts` unchanged: certain splits give per-part readings through `for_lines` (so each part's tables, anchors and values come from its own lines only), an uncertain one reads the file as one statement with the issue, an engine failure reads everything like a scan with no split, and the user's split wins. The main risks the earlier phases hit (whole-file anchors crossing parts, a correction leaving its account, silent merges) are each asserted, and a mutation that reads every part on the whole file's lines fails four tests. The carried finding is fixed by one condition in `write_holdings`. No escalations, no helper subagents.
