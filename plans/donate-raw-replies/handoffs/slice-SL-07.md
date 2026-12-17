```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 86b0e3b
end_head: a9a3fc6          # the slice commit; the handoff commit follows it (see git log)
commit: a9a3fc6
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_intake.py -q"
    exit_code: 0           # 54 passed, ~5 s
  - command: ".venv/bin/python -m pytest tests/test_evals.py tests/test_stage_replay_privacy.py -q"
    exit_code: 0           # 158 passed, 2 warnings, 189.79 s
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0           # 20 passed (also 74 passed together with the intake tests after the last edit)
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -q -k ch_"
    exit_code: 0           # 19 passed (the CH tests, after the one-line edit below)
  - command: ".venv/bin/python -m ruff check evals/corpus.py evals/intake.py tests/test_donate_raw_replies_intake.py tests/test_donate_raw_replies_export.py"
    exit_code: 0
escalations:
  - "Not a requirement change. tests/test_donate_raw_replies_export.py::test_ch_5 (written in SL-01) asserted that today's intake writes a case.json equal to the saved CH-5 one. FR-10/G-3 and plan P5 step 2 require intake to add `raw_replies: {status: none, reason: null}` to a pre-feature case, so that one assertion line had to change (it now expects the CH-5 case plus that key). The file is outside the SL-07 row's edit list (it is a feature test, not one of the a445ff1 files, so test_ck_static_5 is unaffected). The orchestrator should accept or revert it."
```

# SL-07 handoff: eval intake validates, keeps and lists donated replies (P4, P5)

## What was done
Committed as a9a3fc6. No `src/`, `docs/`, spec, plan or approvals change.

- `evals/corpus.py` (P4): `DonatedReplyInfo`, `RawRepliesInfo` and the optional `CaseInfo.raw_replies` (default None, so an old `case.json` still loads and reads as none). `REPLY_FILE` (bare file name pattern) and `LEFT_OUT_REASONS` are module constants shared with intake. The `RawRepliesInfo` validator enforces the split: `included` needs a rotation, a non-empty reply list, unique (page, region) and no reason; `none` has no rotation and no replies, and the reason is one of the five or null. `DonatedReplyInfo.file` must match the bare-name pattern, so a hand-edited `case.json` cannot name another path. `Case.donated_replies()` returns `{(page, region): (attempt, text)}` for `included` cases and None otherwise; a listed file that is gone or not UTF-8 raises, because intake checked both. The module docstring now lists `raw-replies/`.
- `evals/intake.py` (P5): `add` checks, before anything is written and in the plan's order:
  1. (a) a redacted case that says `included` or holds any member under its `raw-replies/` is "redacted case with replies";
  2. (b) a malformed `raw_replies` is "malformed reply list". This includes an `included` entry with an empty list (G-5), a non-dict or unknown status, extra or missing keys, a `bool` for an int, a bad attempt, region 0, a bad prompt version or rotation, and a `left_out` with the wrong keys or an unknown reason (G-4);
  3. (c) a member with `raw-replies` in its path that does not fully match `cases/<16 hex>/raw-replies/page-N[-region-R]-main|rescue.txt` is "name";
  4. (d) per entry: the folder, then page range, bytes ≤ 1 MiB ("too large"), `file` equal to the name built from the entry ("name / entry mismatch"), a repeated (page, region) ("duplicate page"), member present ("listed file absent"), zip size ≤ 1 MiB and equal to `bytes` ("size mismatch"), read through `read_member`, valid UTF-8 ("not UTF-8");
  5. (e) any reply member that no `included` entry lists is "unlisted reply" (named with the case id from the path, V13).

  A refusal is `Case <id>: <rule>; the donation file was not taken in.` and never holds reply text or a file name. Then it writes `raw-replies/<name>` byte-identical and `case.json` with `raw_replies` (bare names, no text). A case without replies gets `{"status":"none","reason":<left_out reason>}`, and a bundle without the key gets `reason: null` (G-3, FR-10). `list` appends `  reading` after `  tuned` for `included` cases. `drop`, `withdraw` and `admit` are unchanged.
- `tests/test_donate_raw_replies_intake.py`: 54 tests. A module-scoped fixture exports a real library to a three-case bundle (FX-PH, FX-PH-ROT with rotation 90, an FX-PH with a box saved) and a mixed-PDF + text-PDF bundle, then makes each variant with `rewrite_bundle`.

## Coverage map
- SC-10: V1 (and V1b: the case flagged redacted), V2, V3, V4, V5, V6, V7 a–d (other attempt word, subfolder, another case's folder cross-listed from case A's entry, `page-x`), V8 a/b, V9 a/b, V10 (both replies listed), V11, V12, V13 (well-formed unknown 16-hex id), V14 (case A healthy, case B bad; nothing written), V15 (19 malformed shapes, including `included` with an empty list). Each one goes through `intake.add` and `intake.main(["add", …])` with `capsys`: `ValueError`/exit 1, message `Case <id>: <rule>;`, no marker in stdout or stderr, C-TREE of the corpus and `manifest()` unchanged, `bundle_id` not recorded; then the corrected bundle (same `bundle_id`) is taken in. Boundaries: a reply of exactly 1,048,576 bytes and a region reply `page-1-region-2-main.txt` with region 2 are taken in; a region the file name lacks is a mismatch. Also: a directory entry is not a reply; a stray `raw-replies/` member outside any case is refused; messages hold no reply text when the reply is the fault.
- SC-11: replies byte-equal; `case.json` validates, holds rotation and the list without text; the redacted case records `none`/`redacted`; `list` shows `reading` (tail of the line, rest unchanged) and not for the redacted case; same file again refused by `bundle_id` with the tree unchanged; the mixed PDF keeps page 2 only and the text PDF records `none`/`text_only`; `tuned` then `reading`.
- SC-09.3/.4 (CH-1, CH-5): a pre-feature bundle takes in with no `raw-replies/`, `raw_replies` none with a null reason, and the `list` line equals the saved CH-5 line. A `case.json` without the key loads, reads as none, lists as in CH-5, and saves as `"raw_replies": null`. A schema test of `CaseInfo`: `../` and sub-folder file names, empty or duplicate replies, a missing rotation, a `none` with a rotation, a reason on `included`, and extra keys are refused.
- SC-12.1: `drop` keeps `raw-replies/` byte-unchanged and the case's replies still read. An extra, early check of `withdraw` on two donors with the same replies (no stage capture; SL-08b owns the capture and SC-12.2 – .3): the donor's folder and replies go and the other donor's stay.

## Deviations and notes for the verifier
- **One edit outside the SL-07 row** (see the escalation): `tests/test_donate_raw_replies_export.py::test_ch_5`, one assertion line (and a one-line comment).
- A negative `bytes` is not "too large"; it falls through to "size mismatch" (it can never equal a size). Plan step 5 says "0..1 MiB, else too large".
- A zip directory entry (name ending `/`) under `raw-replies/` is skipped, not refused; no file can be in it.
- A member in a raw-replies folder with a bad name outside any valid case path is refused as "The bundle holds a reply file with a bad name…" (no case id to name).
- `Case.donated_replies()` raises (not None) if a listed file is missing; the plan's "returns None otherwise" covers only non-`included` cases.
- Not run: the full suite, the browser tests. `tests/test_evals.py` and `tests/test_stage_replay_privacy.py` still pass with `"raw_replies": null` now in the synthetic corpus's `case.json`.

## Open issues
None beyond the escalation. No existing failing test was found (the targeted runs are green; no baseline-failures entry was needed).
