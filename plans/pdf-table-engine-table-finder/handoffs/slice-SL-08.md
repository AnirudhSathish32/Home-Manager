---
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 1ae05ceccd761411066e6a8b7a5ff855bdc0df37
end_head: "the handoff-only commit that follows the SL-08 docs commit (see git log)"
commit: "4803c8863be7f5c09764dc141d35cd99156c975b"
checks:
  - command: "python3 -I /tmp/cites.py   # every docs/<doc>.md \"Heading\" citation in src/ (grep -rhoE 'docs/[a-z-]+\\.md \"[^\"]+\"' src | sort -u, 83 distinct), each looked up as a heading in the working tree"
    exit_code: 0   # 81 resolve as headings; 2 do not, both also at START_HEAD (identical output with docs read at 1ae05ce)
  - command: "python3 -I /tmp/cites.py 1ae05ce   # the same, docs read at START_HEAD"
    exit_code: 0
  - command: "git diff --stat 1ae05ce -- docs   # before the commit"
    exit_code: 0   # docs/documents.md, docs/open-work.md, docs/ui.md only
escalations: []
changed_files:
  - docs/documents.md
  - docs/ui.md
  - docs/open-work.md
src_changes: none
---

# SL-08: docs

No STOP. No heading was added, renamed or removed; no citation that resolved at START_HEAD stopped resolving.

## Citation check
83 distinct citations in `src/`. Two are not a heading in either revision (identical at START_HEAD and now), so unchanged:
- `docs/documents.md "Known limits"`: text only, not a heading (pre-existing).
- `docs/ui.md "Source viewer"`: names the `sourceViewer` component-table row (the plan says so), not a heading.

## What changed
- `docs/documents.md` "PDFs": code copies amounts only from the engines' tables (the five kinds); the reader's printed tables (`table_grid`) decide no value, are in no prompt, and are kept for citations, the old statement reader and PDF import's "not a transactions table" entries; confirmations' trades and tax forms' boxes are read from their lines, checked against the cited line (and quantity × price ± fees), and always wait. The **Tables** paragraph says the tab shows the engines' tables, captions, roles, guesses, the no-table message, and the Read-again case; Find on printed-table ids still resolves through the saved layout.
- `docs/ui.md` `sourceViewer` row (only that row; SL-06's confirmation entries untouched): "Tables tab for pay stubs" became "Tables tab, for every engine kind" (`pay_tables` then `engine_tables`, captions, `.sv-role` labels as `ROLE_LABELS` in `trace.js`, `data-role`, the empty-tab messages).
- `docs/open-work.md` "PDF table engine" only: FR-44 added to the built list with links; "Remove the old statement path" now also takes `table_grid` and the reader's line shaping, FR-209's identity uses, the `native_values` shims (and the `anchoring` fixture in `tests/test_investment_engine_record.py`, and `tests/test_layout_consumers.py`, which also imports them), and the sites test's allowlist; the FR-44 bullet is replaced by U1, OD-1's alternative, R1, R2, and the two review findings (two tax forms sharing a box number answer from the first saved one; no `receipt_item` provenance type); the investment statements' "Purchase confirmations and tax forms are not on the engine" bullet now says they read from their lines. Nothing for H6. The PaddleOCR and other sections are untouched.

## Notes
- The `native_values` shims are also imported by `tests/test_layout_consumers.py:22`, which the plan's row did not mention; I listed it with the fixture.
- I tied a new `PDF_VERSION` + **Read again** to the `table_grid` removal (spec OD-2's alternative A) in the open-work text; this is spec text, not a new decision.
- `/tmp/cites.py` is scratch, not committed.
