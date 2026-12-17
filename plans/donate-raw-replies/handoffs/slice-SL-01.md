```yaml
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 614b821
end_head: 9cd74fd          # the slice commit; the handoff commit follows it (see git log)
commit: 9cd74fd
checks:
  - command: ".venv/bin/python -I -c \"import sys; sys.path.insert(0,'tests'); import donate_raw_replies_fixtures as f; f.capture_ch()\""
    exit_code: 0           # run once on 614b821; wrote the 7 CH files (see Notes: the exit code was seen through a grep pipe, so it is confirmed by the files and by an identical run into a temp dest, exit 0)
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -k ch -q"
    exit_code: 0           # 15 passed, 2 warnings (starlette/anyio deprecations), 12.27 s
  - command: "git diff --quiet 614b821 -- src evals"
    exit_code: 0
  - command: "git diff --quiet HEAD -- src evals   # the plan's literal form, run before the slice commit"
    exit_code: 0
  - command: ".venv/bin/python -m ruff check tests/donate_raw_replies_fixtures.py tests/test_donate_raw_replies_export.py"
    exit_code: 0
escalations: []
```

# SL-01 handoff: fixtures and the "before" snapshots (CH-1 – CH-7)

## What was done
No `src/` or `evals/` change. Three additions, all under `tests/`, committed as 9cd74fd:

- `tests/donate_raw_replies_fixtures.py`
  - FX-MARK: `marker(case, n)` is `ZQX-RAW-DON-<case>-<n>`. `marked_reply`, `marked_rescue` and `huge_reply` put it in a shadowed `"lines"` key (`rsf.shadow`).
  - FX-LIB: `library(root, model)` is a `Manager` on `root/control` + `root/managed` with the vision and reasoning stub set, closed on exit.
  - `record_marked(manager, model, form, case=, replies=, rotation=, pages=, chunked=)` records a receipt whose vision stub answers the given raw replies. It reuses `donation_fixtures.record_receipt` and replaces only its `_record_file` step (`mock.patch.object`), so the lines and the reasoning outputs are the existing ones. It returns `{doc_id, record_id, outputs, lines, parse_run_id, folder}`.
  - The named readings:
    - `fx_ph` keeps `raw-reply-page-1-main.txt`.
    - `fx_ph_rot` reads the sideways-drawn image with `clockwise_rotation` 90 and keeps `raw-reply-page-1-main.txt`.
    - `fx_rs` is R-BAD then a marked rescue, so it keeps `raw-reply-page-1-rescue.txt` only.
    - `fx_mx` is a mixed PDF (text page 1, scanned page 2) and keeps `raw-reply-page-2-main.txt` only.
    - `fx_sc2` is a two-page scanned PDF with markers `S1` and `S2`, and keeps both main replies.
    - `fx_txt` is a native PDF and keeps nothing.
    - `fx_huge` is a 1,048,577-byte reply through `chunked_model`; its record says `missing`/`too_large`.
  - `hand_check`, `built_check` and `export_zip`.
  - The shared checks:
    - C-ZIP: `read_zip` → `Bundle`, with `.manifest`, `.names`, `.case(i)` and `.files(i)`.
    - C-NOMARK: `leaks` and `tree_leaks`.
    - C-DB: `database_leaks`, reusing `test_reading_stages_retention.database_values`.
    - C-TREE: `tree`.
    - C-SAME: `same_as`, which returns the list of differences, empty when the case is exactly as without the feature.
  - FX-BUNDLE: `rewrite_bundle(src, dest, manifest=, change=, drop=, add=, rename=)`. FX-CORPUS: `make_corpus(root, [(zip, donor)], admit=True)`, with `AlwaysTest`.
  - CH capture and loaders: `capture_ch(dest=None)`, `ch_json`, `ch_path`, `panel_inventory`, `schema_of`, `masked_manifest` and `masked_members`.
  - `capture_ch` refuses to overwrite any CH file, and refuses when `src/` or `evals/` differs from HEAD.
  - The module puts `ROOT`, `ROOT/src` and `ROOT/tests` on `sys.path`, because under `python -I` `evals` is not importable otherwise.
- `tests/donate_raw_replies_data/`, written by `capture_ch` on 614b821 (140 KB): `pre-feature.zip`, `pre-feature.json`, `ch2-schema.json`, `ch3-donate-panel.json`, `ch4-check-folder.json`, `ch5-case.json`, `ch7-allowed-keys.json`.
- `tests/test_donate_raw_replies_export.py`: 15 `test_ch_*` tests.
  - Files load.
  - The masked CH-1 member list is today's four members (CH-6: the ten case keys).
  - The CH-2 schema equals a fresh library's.
  - The CH-3 inventory equals `index.html`'s.
  - The CH-4 folder lists.
  - The CH-5 case matches its zip and re-loads through today's `intake.add`.
  - CH-7 is sorted and ⊆ `allowed_keys()`.
  - `capture_ch` never overwrites.
  - The marker is in the run folder's reply and in no DB value.
  - The shared checks work.
  - The named readings (PH, ROT, RS, MX, SC2, TXT and HUGE) are recorded as above.
  - A built check, a check by hand and a boxed check export today's four members.
  - FX-BUNDLE and FX-CORPUS are smoke-tested.

## Notes for the verifier and later slices
- **Capture exit code.** I piped the one real run through `grep -v` to hide deprecation noise, so `$?` was grep's. The run's own success is shown by the seven files and the clean `premise_unchanged` check. A rerun of the same command into `/tmp/.../ch_c` without the pipe gave exit 0. A rerun on the committed folder correctly raises `FileExistsError` (asserted in `test_ch_capture_never_overwrites_a_file`).
- **Capture determinism.** I ran `capture_ch` into two temp folders. These files were byte-identical: `pre-feature.json`, `ch2-schema.json`, `ch3-donate-panel.json`, `ch4-check-folder.json` and `ch7-allowed-keys.json`. `ch5-case.json` and `pre-feature.zip` differ on every run, because each run exports a new bundle with random `bundle_id` and `case_id`. This is expected and not masked: the committed pair is consistent, and `test_ch_5…` asserts the saved `case_id` and `bundle_id` equal the committed zip's. The committed files are from one run, so treat the zip's ids as the oracle.
- **CH-5 `list_line`** keeps the case id and the trailing padding of today's fixed-width line. `split` is masked in `case.json` as the contract says. The line shows `test` because `AlwaysTest` was the rng.
- **`reasoning_by`.** Record's replies are given by schema name (`Classification`, `ReceiptSummary`, …, plus `{"starts": []}` for `ReceiptStarts`), not in call order. A PDF reading or a reading made apart from the capture (FX-PH-ROT) makes extra reasoning requests (`ReceiptStarts`), and call order shifted every reply. Vision requests have no `by_schema` entry, so they still take `raw_outputs`. `chunked_model` has no `by_schema`, so `fx_huge` (`chunked=True`) uses call order, which is stable for a one-page photo.
- **FX-PH-ROT** draws the receipt lying on its side (rotated counter-clockwise by the rotation) and reads it with `clockwise_rotation` 90. Reading an upright image rotated 90° made the app split it into two regions (replies `page-1-region-1/2`). This way it is read whole, as FX-PH is: one `page-1-main` reply, rotation 90 in `options_json`. The document stays in the Inbox, as `donation_fixtures._record_rewritten` leaves it.
- **FX-MX and FX-SC2 are receipts in PDFs**, not statements. The contract allows "another document kind the plan picks that is donatable by hand". Receipts reuse `record_receipt`'s citations: layout-line ids for the text page, `page-1-line-N` for a scanned page. `fx_sc2`'s page 2 reply is an uncited note line. `fx_mx` calls the PDF form `native_pdf` for citation, but its source kind comes out as the app computes it for a mixed PDF.
- **`leaks`** matches by pattern (`ZQX-RAW-DON-…`) unless explicit markers are passed. With explicit markers it reports only those. The JSON-escaped form of a marker equals its plain form, since a marker is ASCII letters, digits and hyphens.
- **`test_ch_3_…`** will stay green through SL-05, which changes text only. `test_ch_7_…` deliberately asserts `⊆ allowed_keys()`, not equality, so SL-08b's one new key (HD-3) does not break it. The exact "only `no_donated_reading` added" assertion belongs to SL-08b.
- The baseline suite was not run (targeted tests only, per instructions). Existing files were not edited: `test_donations.py:72` and the other pre-authorised edits belong to later slices.

## Open issues
None. No escalation: the plan and contract matched the code, and no `src/` or `evals/` change was needed.
