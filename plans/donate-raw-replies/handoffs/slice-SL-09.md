```yaml
slice: SL-09
result: ready_for_verification
provider: claudeAgent
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 70be640
end_head: b59a532          # the slice commit; the handoff commit follows it (see git log)
commit: b59a532
changed_files:
  - docs/evals.md
  - docs/documents.md
  - docs/open-work.md
  - evals/README.md
  - specs/reading-stages/spec.md          # HD-1: three amendment notes only
  - tests/test_stage_replay_docs.py       # line 168 only: presence -> absence
  - tests/test_donate_raw_replies_docs.py # CK-DOCS and SC-08.5 added
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_docs.py tests/test_stage_replay_docs.py -q"
    exit_code: 0     # 31 passed
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0     # 20 passed (test_ck_static_5 included: test_stage_replay_docs.py is new since b98b017, so it is not in the "modified since base" set)
  - command: "python3 ~/.agent-harness/gate.py check --feature donate-raw-replies --stage spec"
    exit_code: 0     # APPROVED spec: 4aa2b626ef55 (the spec bundle is unchanged)
  - command: ".venv/bin/python -m ruff check tests/test_donate_raw_replies_docs.py tests/test_stage_replay_docs.py"
    exit_code: 0
escalations: []
```

# SL-09 handoff: docs, open-work item 4, the reading-stages notes, CK-DOCS

## What was done
Committed as b59a532. No `src/`, `evals/*.py`, spec (donate-raw-replies), plan, `progress.yaml` or `approvals/` change. No heading renamed.

- `docs/evals.md`
  - "Donating documents": the export lists `raw-replies/` (file naming, `rescue`, none for a text PDF); the manifest line gains `raw_replies` and its two shapes (`included` with `clockwise_rotation` and the reply entries `file`, `page`, `region`, `attempt`, `prompt_version`, `bytes`; or `left_out` with a reason) and `with_reading`. A new paragraph "The model's reading in a donation" gives the rule (only when nothing is blacked out, "left out when redacted"), the reasons in precedence order (`redacted`, `text_only`, `no_record`, `unreadable`, `incomplete`), that a bad reply leaves only that document out and never stops the save, that a check by hand keeps the reading it started from while a built check is refused as stale, that nothing new is stored, that replies are never in logs or responses besides the download, the Donate page notice and the consent line. The consent bullet on retention now states two years.
  - "Stage capture and replay": a `--donated-readings` bullet after `--known-good`: no vision model (dry run "vision none (donated reading)", 0 vision calls), variant `<candidate>@donated-reading`, never ranked, not a previous run, out of regression diffs, text PDFs run normally, `not_scored` with `no_donated_reading` or `incompatible`, `not_scored` left out of counts, the one new `summary.json` key, the refusals, the tuning rule, parser replay needs no model.
  - "The private corpus": the layout line names `raw_replies` and `raw-replies/`; the intake bullet lists what makes intake refuse the whole bundle, that nothing is written and `bundle_id` isn't recorded, what `case.json` records, the `reading` mark in `list`, and that `drop` keeps and `withdraw` deletes the replies.
- `docs/documents.md` "Reading documents", "Never copied": replies leave the run folder only in an unredacted donation file (and its download); the reader function `donation_replies`; still never in backups, `.hmshare`, family copies or the database.
- `evals/README.md`: `[--donated-readings]` in the usage line, one example line, one bullet (needs `--capture-stages` and a non-synthetic corpus, the refusals, `not_scored`, `reading` in `list`).
- `docs/open-work.md`: item 4 removed; the intro says "Items 3 and 4 are built" (the phrases the existing test reads, "item 2 is built" and "Items 3 and 4", stay); one new "Later" bullet, "Donated readings: what is left": no numbers from the donated corpus yet (yours to run), region replies tested only on hand-built synthetic bundles (G-8; split receipts can't be donated, already listed under Ingestion), and a reading made before the stage record has no reply until read again. ("Donation consent" was dropped in SL-02.)
- `specs/reading-stages/spec.md` (HD-1, decided yes): exactly three amendment notes, nothing else changed (3 insertions, 2 changed lines: the FR-18 row and the Invariants bullet gain text in place):
  1. after D5 (`:26-27`): `  *Amended by \`specs/donate-raw-replies/spec.md\`: the donation file and its download are the one allowed carrier of raw replies.*`
  2. FR-18 row (`:218`): after "any API response or page, or any model request." insert ` *(Amended by \`specs/donate-raw-replies/spec.md\`: the donation file and its download are the one allowed carrier of raw replies.)*`
  3. Invariants bullet (`:231`): "never in donations (feature 4 decides that; *amended by `specs/donate-raw-replies/spec.md`: the donation file and its download are the one allowed carrier of raw replies*), never in logs".
- `tests/test_stage_replay_docs.py:168`: `assert "4. **`donate-raw-replies`.**" in body` became `not in body`. Only edit.
- `tests/test_donate_raw_replies_docs.py` (+9 tests, the six SC-08 ones untouched):
  - the four parts (evals.md "Donating documents", evals.md "Stage capture and replay", the documents.md "Never copied" bullet) each hold `raw-replies/`, `raw_replies`, `--donated-readings` and "left out when redacted" (whitespace joined); the README holds `--donated-readings` in its `evals.run` usage line and an example;
  - a negative: a part missing a term is reported once per term;
  - every `docs/<doc>.md "Heading"` in `src/`, `evals/`, `tests/` resolves; no heading of evals.md, documents.md, open-work.md or donation-consent.md at `790743e` is gone;
  - SC-08.5: no "Donation consent" item and no item 4 in open-work, and the intro says "Items 3 and 4 are built".

## Notes and open issues
- **Ten citations in `src/` and `tests/` were already broken before this feature** (a heading the doc never had at `790743e`, e.g. `docs/ui.md "Source viewer"` in `trace.js`/`document_v2.js`, `docs/documents.md "Known limits"` in `pay_tables.py`, `"Native PDF layout"` in `test_pdf_layout.py`, `docs/open-work.md "UI redesign"` in four tests, `docs/bugs.md` in `test_paystub_forms.py`). I could not fix them (out of the SL-09 row, and some are in `src/`), so the test holds them in `STALE_BEFORE_THIS_FEATURE`: a new broken citation fails, and one that starts to resolve must leave the list. FR-16's wording "every citation resolves" is therefore met for everything this feature touches, not for those ten. The orchestrator may want them fixed separately.
- The CK-DOCS tests use no `pytest.mark`, `skip` or parametrize, because the SC-08.4 test scans this file for them. In a checkout without `790743e` the heading check compares against nothing and passes.
- `test_stage_replay_docs.py` was new after `b98b017`, so `test_ck_static_5` never listed it; nothing was added to `EDITED_TESTS`.
- Re-approving `specs/reading-stages/spec.md` is not done and not mine: its hash changed, so `gate.py check --feature reading-stages --stage spec` (and its plan and implementation approvals) will report stale until the human runs `gate.py approve --feature reading-stages --stage spec`. `approvals/` untouched. I did not run that check.
- Not run: the full suite, the browser tests (targeted only).
