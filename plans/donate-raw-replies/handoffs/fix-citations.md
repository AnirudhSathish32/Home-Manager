```yaml
slice: FIX-CITATIONS
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
worktree: /home/anirudh/.t3/worktrees/Home-Manager/t3-9d11f060
branch: t3/fix-stale-doc-citations
start_head: 7d4c96b
end_head: see `git log` (the handoff commit follows the code commit)
commit: 26cfda8   # "donate-raw-replies: FIX-CITATIONS stale doc citations retargeted"
checks:
  - command: "PYTHONPATH=src .venv(main)/bin/python -m pytest tests/test_donate_raw_replies_docs.py tests/test_reading_stages_static.py tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 51 passed
  - command: "PYTHONPATH=src ... pytest tests/test_backend_dependencies.py tests/test_paystub_forms.py tests/test_pdf_layout.py tests/test_tax_return.py tests/test_tax_tags.py tests/test_traces.py -q"
    exit_code: 1   # 128 passed, 3 failed, all in test_traces.py; the same 3 fail at 7d4c96b (environment, see below)
  - command: "PYTHONPATH=src ... ruff check <changed .py files>"
    exit_code: 0
escalations: []
```

## How the tests were run
No venv in the worktree. I used the main checkout's interpreter (`/home/anirudh/Documents/Projects/Home-Manager/.venv/bin/python`) from the worktree root with `PYTHONPATH=src`. Without it, `import home_manager` resolves to the main checkout's `src` (editable install), so it is needed. With it, it resolves to this worktree. The main checkout was not touched.

## Citations
| Source | Old target | New target | Why |
|---|---|---|---|
| `src/.../static/document_v2.js:349` | ui.md "Source viewer" | ui.md "Observability components" | The `sourceViewer(...)` row of that table describes the Tables tab (engine tables, then vision tables of pages no engine read). No "Source viewer" heading exists. |
| `src/.../static/trace.js:372` | ui.md "Source viewer" | ui.md "Observability components" | Same row: "a text page the engines read no table on says `No table was read…`". |
| `src/.../documents/pay_tables.py:271` | documents.md "Known limits" | documents.md "Pay stub rows from the printed columns" | "Known limits" is a bullet in several sections, never a heading. The section-title-with-a-leave-word limit is a bullet under the pay stub section. |
| `tests/test_pdf_layout.py:141` | documents.md "Native PDF layout" | documents.md "PDFs" | The heading was never in the history I checked. The packed columns / run-together headings paragraph is under `### PDFs`. |
| `tests/test_paystub_forms.py:554` | bugs.md "Gross pay and Net pay read as earnings lines" | bugs.md "#/documents/ID: Gross pay and Net pay read as earnings lines" | The finding's real heading carries the `#/documents/ID: ` prefix. |
| `tests/test_tax_return.py:32` | open-work.md "UI redesign" 1 | taxes.md "How the taxes were figured" | The "UI redesign" section left open-work.md in 64a170d (items 1-4 built). `tax_return.bracket_slices` is described under that heading. |
| `tests/test_tax_return.py:53` | open-work.md "UI redesign" 2 | ui.md "Number display" | "Percentages are server `*_percent` text. The browser doesn't convert basis points." |
| `tests/test_traces.py:1` | open-work.md "UI redesign" 4 | ui.md "What's built" | The doc's own item 4 said "built: ui.md 'Trace contract', 'What's built'". The line already cited "Trace contract", so it now reads `docs/ui.md "Trace contract"; docs/ui.md "What's built"`. |
| `tests/test_tax_tags.py:149` | open-work.md "UI redesign" 7 | taxes.md "Tax tags" | The `PUT /api/tax/businesses/{id}` API is listed under that heading. |
| `tests/test_backend_dependencies.py:290` | open-work.md "UI redesign" 7 | assistant.md "The independent reviewer" | `PUT /api/reviewer-settings` is described there. |

Nothing was removed, no heading was added or renamed, and docs/ is unchanged.

## Other changes
- `tests/test_donate_raw_replies_docs.py`: `STALE_BEFORE_THIS_FEATURE = set()`. Both CK-DOCS tests are unchanged and still work: a new broken citation fails the first, and any entry added later that resolves fails the second.
- `tests/test_reading_stages_static.py`: six `EDITED_TESTS` entries whose reason starts "donate-raw-replies FIX-CITATIONS", plus a `CITATION_ONLY` branch in `test_ck_static_5`. For those files the line count must be unchanged. Each changed line must hold a `docs/<doc>.md "Heading"` citation (with its optional trailing item number) before and after. Removing the citations from both lines must leave them identical. The new line must not start with `def/assert/with/for/import/from/return/class`.

## The rule bites
Each case was tried temporarily and the file restored; `git diff` afterwards showed only the intended edits.
- Code line changed in `tests/test_tax_tags.py` (`== {"tag": None}` to `{"tag": 1}`): `ck_static_5` fails with "a changed line must hold a doc citation before and after".
- Line added to `tests/test_traces.py`: fails with "no line added or removed".
- Wording changed on a citation line in `tests/test_tax_tags.py`: fails with "nothing but the citation changes".

## Open issues (not fixed, outside the brief)
- `test_tax_tags.py:149` and `test_backend_dependencies.py:290` still say "no screen yet". Both are comments, and the citation-only rule forbids rewording them. The screens now exist (ui.md "Settings" has the editable reviewer, and `taxes_v2.js` calls `/api/tax/businesses`). A later human edit could drop the phrase.
- `tests/test_traces.py` has 3 failures at both 7d4c96b and this branch: `test_the_return_and_tax_zen_trace_to_the_engines_lines_and_the_records`, `test_the_engines_own_steps_trace_down_to_the_return_inputs_and_the_law` and `test_family_figures_trace_to_each_members_own`. The cause is `/usr/bin/node: bad option: --allow-fs-read` (Engine 1 exit 9), so the installed node is too old. This is an environment issue, unrelated to this change.
