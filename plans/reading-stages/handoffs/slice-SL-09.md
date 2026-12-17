```yaml
slice: SL-09
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 61ee288
end_head: c475434   # the docs commit; this handoff was corrected in a follow-up commit
commit: c475434
changed_files:
  - docs/documents.md                                   # committed: what is built (see below)
  - docs/open-work.md                                   # EDITED, NOT COMMITTED: every SL-09 hunk overlaps a user hunk
  - plans/reading-stages/handoffs/slice-SL-09.md
checks:
  - command: "grep -rhoE 'docs/[a-z-]+\\.md \"[^\"]+\"' src tests | sort -u   (each heading looked up in its file)"
    exit_code: 0   # 5 distinct citations do not resolve (4 headings after correcting for bugs.md's prefix); all are absent at a445ff1 and HEAD too (not caused by this slice, see open issues)
  - command: "git diff a445ff1 -- docs/documents.md | grep '^[-+]#'"
    exit_code: 1   # grep found nothing: empty, as required
  - command: "git diff docs/open-work.md  (compared with /tmp/open-work-user-before.diff and /tmp/open-work-before-sl09.md)"
    exit_code: 0   # still 4 hunks; every user line is present except 37 lines of the feature-1 block / chain bullets that SL-09 was told to drop
escalations:
  - "docs/open-work.md left uncommitted: the feature-1 removal, the chain bullets, and the new follow-up bullets all lie inside the user's first uncommitted hunk (lines 81-209), so no patch of only my hunks applies to HEAD."
```

## Result

`docs/documents.md` now describes the built feature, with no heading added, removed or renamed.

- **"Reading documents"** gained a "Reading stages" block (after the evidence list) and a "Raw replies and the stage record" block:
  the two stage chains and "not run: no_positions" on photos; the shared page (`SHARED_PAGE_VERSION` 1, verdicts, grid origins, not `PDFLayout`);
  the converters (`pdf-converter-1`, `saved-image-converter-1`, `ConversionError`, the refusal text of `GET /api/receipt-runs/{id}` and extraction);
  the format parsers (`v7-lines-parser-1` for the app, `spans-`, `v6-text-`, `layout-text-parser-1` for the evals only); the shadow engine
  (called by nothing in the app); the handoff projection (`handoff-1`) and that `trace.js` still reads `PDFLayout`;
  raw replies (file names, written before `result.json`, successful attempts only, 1 MiB limit, `too_large`, `write_failed`, `missing`);
  the stage record (`stage-record.json`, no reply text, absent for old readings, failure never fails the reading);
  removal by a failed/cancelled/timed-out run's own handler (`ReceiptService.discard`); the set of runs active in this process;
  the library-open `sweep` after `recover()` (failed/cancelled/interrupted only, skips active runs, retried at next open); `recover()` removes nothing;
  never in backups, `.hmshare`, family copies, donations or the database (Trash keeps the folder until emptied); never shown or returned by any API
  (`record` / `raw_replies` only); never in logs, errors, reprs or prompts.
- **"Images (vision transcription)", "PDFs", "Several receipts in one file", "Several images as one document"** each gained one short bullet
  pointing at that block and naming what is specific (per-page / per-region reply names, the photo chain for scanned pages, old PDF readings with no positions).
- Every claim was checked against `reading_stages.py`, `shared_page.py`, `page_converters.py`, `format_parsers.py`, `shadow_engine.py`,
  `receipt_service.py` (`run`, `discard`, `view`, `get`), `app/manager.py:1147` and the SL-08 handoff.

`docs/open-work.md` (edited with `Edit`-style replacements on the working file, three places in the "Reading stages ..." item):
1. Dropped feature 1 (the whole `reading-stages (app)` block) and replaced the "Four features" lead with "the first feature is built, see Reading documents; three remain", keeping features 2, 3 and 4 with their numbers (other items cite "feature 2", "feature 3").
2. Replaced the two chain bullets with a pointer to Reading documents.
3. Under "Later, not part of these three": "Engine amounts on photos, live" now says only the evals call `shadow_engine.py`; added "Move the browser's source viewer to the shared page" (`trace.js`, `GET /api/receipt-runs/{id}`) and "Re-deriving saved readings from their raw replies".

## Proof the user's hunks are intact
- Saved before editing: `/tmp/open-work-user-before.diff` (290 lines, 4 hunks) and `/tmp/open-work-before-sl09.md`.
- After: `git diff docs/open-work.md` still has 4 hunks. Of the 133 lines the user's diff added, 96 are still present unchanged; the other 37 are the lines of the feature-1 block and the two chain bullets that the SL-09 row and P13 say to drop (checked line by line: 0 unexplained). The user's other three hunks and the rest of the first hunk (features 2 – 4, later items) are byte-identical. No `git checkout`, `restore` or `stash` was run.

## Open issues
- **Needs the human:** commit `docs/open-work.md` yourself (e.g. `git add -p docs/open-work.md`); all of this slice's hunks sit inside your first hunk, so I could not stage them alone.
- Pre-existing stale citations (absent at a445ff1 and HEAD, not touched): `docs/documents.md "Known limits"` (`pay_tables.py:271`), `docs/documents.md "Native PDF layout"` (`tests/test_pdf_layout.py:141`), `docs/ui.md "Source viewer"` (`trace.js:372`, `document_v2.js:349`), `docs/open-work.md "UI redesign"` (`tests/test_tax_return.py`, `test_traces.py`, `test_tax_tags.py`, `test_backend_dependencies.py`). (`docs/bugs.md "Gross pay and Net pay read as earnings lines"` is a real heading with a `#/documents/ID:` prefix, so it is not stale.)
- `docs/evals.md "Reading formats"` was not changed (not in this slice's file list); `documents.md` links to it for the eval-only formats.
- No tests run: docs only.
