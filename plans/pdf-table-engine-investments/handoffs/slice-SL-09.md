```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 2f9126827314c766cda762a736cc1ddf9f246f3f
end_head: b941000   # the code + docs commit; the handoff commit follows it
commit: b941000
changed_files:
  - src/home_manager/core/answers.py     # investment_statement: DOCUMENT_TYPES, CRITICAL, ROWS, LABELS, Answers.document_type
  - evals/corpus.py                      # CaseInfo.document_type Literal gains investment_statement (not named in the SL-09 row; needed to write the case)
  - evals/synthetic.py                   # INVESTMENT_SEED, INVESTMENT_BASE/FILES, aligned_investment; 64 -> 68 documents
  - evals/run.py                         # investment_part, investment_table_readers, pipeline hook, `listed` and with_issues
  - evals/graders.py                     # INVESTMENT_GUESS_KINDS, ROW_ALIASES, investment_table_reader, guess_counts
  - evals/report.py                      # investment_tables counts, summary, allowlist, report table, guess kinds
  - evals/README.md
  - tests/test_evals.py                  # 64 -> 68 assertions (SC-184), BEFORE_INVESTMENTS pin, 7 new tests (SC-188)
  - docs/documents.md docs/planning.md docs/money.md docs/evals.md docs/open-work.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q"
    exit_code: 0   # 59 passed (52 before + 7 new investment tests)
  - command: '.venv/bin/python -m evals.synthetic "$(mktemp -d)"'
    exit_code: 0   # "Synthetic corpus with 68 cases"
  - command: ".venv/bin/python -m ruff check evals src/home_manager/core/answers.py tests/test_evals.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_donations.py tests/test_donation_answers.py tests/test_donate_from_review.py tests/test_add_missed_line.py -q"
    exit_code: 0   # 213 passed (core/answers.py changed)
  - command: "docs citation check: every docs/<doc>.md \"Heading\" in src, scripts, evals, tests resolved against the docs (script, /tmp)"
    exit_code: 0   # 559 citations; 19 unresolved, all also unresolved at HEAD (line-wrapped citations and three missing headings); none broken by this slice, no heading renamed
escalations: []
```

# SL-09 handoff: eval answers and cases, docs

## What changed
- **Answers (FR-199).** `core/answers.py`: `investment_statement` with critical fields institution, period_end, currency, ending_value_minor and rows `holdings` (description, quantity, value_minor); labels; format stays `/2`. `evals/graders.py ROW_ALIASES` reads an answer row's description from the holding's `name`. `donations.py` untouched (donation offers none).
- **Corpus.** Four files appended after the 64 (a test pins the first 64 by hash, taken at the START_HEAD tree): IN-BROK (index 0), IN-401K (plan, no symbols, balance by source), IN-BOND (two bonds per 100, accrued interest), IN-MULTI (two accounts, `stubs.json` with one answer per account). Fixed choices in `INVESTMENT_FILES`, seed `SEED + 5`, `native_pdf`, tag `aligned`; answers from the generator's inputs (printed rows plus cash printed apart); the footer prints `(USD)` as the other aligned files do.
- **Reader and counts.** `investment_table_readers` runs `read`, `account_parts`, `for_lines` per part with no model; counts as FR-199 lists. `investment_tables.value_of`, `row_kind` etc. are used from the engine. `with_issues` comes from the run's publication (`review_count`). `investment_statement` joins `listed` so IN-MULTI is graded per account (`grade_stubs`), and the guesses count the four kinds. `report.py`: `investment_tables` in `summary.json`, allowlist, a report table, suppressed below 3 files.
- **Tests (SC-188).** 64 -> 68 assertions edited (dry-run counts, `len(created)`, document-type counts, page total 80 -> 86, stubs.json and slice counts); `test_every_synthetic_answer_...` expects no arithmetic result for investments; seven new tests: pin and shape, answers format and donation closed, grading through `name`, reader counts (unit, incl. wrong split and failed), guess counts, the full run through `evals.run.run` with a scripted `local_model` from the generator's inputs (4 files exact, checks held 5 of 5, `products_held` equal to the generator's count, IN-MULTI split right, every guess right, allowlist and no-value leak checks, report text), and scans left out / a raising engine counted / suppression under 3 files.
- **Docs (FR-200).** `documents.md` "Investment holdings from the printed columns" (every word list, rules P3–P9, checks, notes, failure, post-ask guard, accounts, diagnose, generator, known limits) and the version bullet (v60); `planning.md` "Reading statements" and the tables note (`price_text`); `money.md` "Corrections" Holdings (held corrections, key moves); `evals.md` "The two table readers" and the answers format; `open-work.md` intro, the next-document-kinds bullet (FR-43 built; FR-44 needs confirmations and tax forms off `table_grid`, OD-11) and a new "Investment statements (phase 6...): what is left" bullet with: U1/U2, OD-6/U3, OD-3 activity, OD-11, no undo (G7), accuracy unmeasured, key flips (R4), notes only on the document page (R5), the headless price-left-of-quantity swap (R2/G1), a user's own split surviving an engine failure, the `unresolved_columns` waiver, the post-ask ending-value guard, the layouts the generator avoids (JPY flows under 1,000, headings under 15 pt, block column within 14 pt, and the rest of `AVOIDED`), and the pre-existing `holding_key` digit-collision defect (since `64f5b9e`, needs its own spec; key is `name:TARGET DATE FUND` for both example names).

## The user's `docs/open-work.md` hunk
The "Web search providers" bullet is unchanged in the working tree and not in the commit: `git diff --cached` before committing held 0 mentions, `git diff` held 1 (the hunk was left out by applying a patch of my hunks only). `progress.yaml` was not touched or staged.

## Decisions to check
1. `evals/corpus.py` was edited (CaseInfo's `document_type` Literal); the SL-09 row did not list it, but a case cannot be written without it.
2. `arithmetic()` returns None for `investment_statement` (no branch): accrued interest is no holding, so holdings alone need not equal the ending value; the sum with accrued interest is asserted in the new shape test from the generator's inputs instead.
3. `checks_held` adds the engine's accrued interest to the placed values; `products_held` counts exact holdings whose quantity, price and value hold the rounding range (the answers hold no price, so it is taken from the engine's cells; the test compares it with the generator's count).
4. The first-64 pin hash was computed on the START_HEAD generator output (identical before and after the change).
5. Never ran the full suite; the donation answers suites were run because `core/answers.py` changed.

## Open issues
- The 19 migration-085 split-test failures from earlier handoffs (R-B2 fix) were not touched.
- Citations unresolved at HEAD (19) are pre-existing; not touched.
