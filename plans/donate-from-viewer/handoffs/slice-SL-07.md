```yaml
slice: SL-07
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: a24aea2
end_head: 76c88a257abf54fed37124a08455b4e5ca0f2588   # the code commit; the handoff commit follows it
commit: 76c88a257abf54fed37124a08455b4e5ca0f2588
changed_files:
  - src/home_manager/app/static/index.html
  - src/home_manager/app/static/donate.js
  - src/home_manager/app/static/style.css
  - src/home_manager/app/static/ui.js
  - tests/test_donate_browser.py
  - tests/test_donate_from_viewer_browser.py
  - docs/evals.md
  - docs/ui.md
  - docs/open-work.md
  - docs/documents.md
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_browser.py tests/test_settings_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0   # 7 passed (3 new), no skips, 55 s
  - command: "bash -c '! grep -n \"Donate has no sidebar link\" docs/ui.md && ! grep -n \"Count it\" docs/evals.md && grep -q \"Ideally the app works nothing out itself\" docs/open-work.md && ! git diff -U0 f5b43bb -- docs | grep -E \"^-#{1,4} \"'"
    exit_code: 0
  - command: ".venv/bin/ruff check tests/test_donate_browser.py tests/test_donate_from_viewer_browser.py"
    exit_code: 0
escalations: []
```

## What was done
- **`ui-ux-pro-max` first.** Ran `--domain ux` searches (bulk action progress status inline; table status badge unread mark; advice marker inline hint). Used: loading then success/error on actions (bulk status line, `role="status"`), a contextual badge text instead of a bare mark, a checkbox column with an action bar (bulk panel + selection line).
- **Donate page (`donate.js`, `index.html`, `style.css`, `ui.js`).**
  - List "Ready to donate" gains File type and From ("From your review" / "Checked here") columns, names from `checks()`. A finished check with `opened_at` null gets `[data-not-opened]` on its row and a **Not opened** badge (new `donation_not_opened` status in `ui.js`). `#donate-review-reminder` under Save donation file is counted ("N checks not opened yet…"), hidden when none.
  - Pre-ticking: only finished checks with no `exported_in`, at most 200 in list order; a check in a file shows "In donation-….zip" unticked. `#donate-selection` (`aria-live`) "N ticked · a file holds at most 200"; Save donation file refuses over 200 on the page with no request. The list reloads after a save.
  - Bulk panel `#donate-bulk` (one `#donate-bulk-<kind>` row with count and `#donate-bulk-add-<kind>`, `#donate-bulk-all` primary, `#donate-bulk-status`, skipped names, `#donate-bulk-unreviewed`). The loop posts to `/api/donations/from-review`, passing `next` back as `after` until `next` is null or `remaining` is 0.
  - Built check view: `#donate-built-note` (follows the record, rebuilt on open and export, stale reason), answers locked, Source / Black out / Remove areas usable, `#donate-save` ("Save") sends only `source_kind` and `redactions`, `#donate-finish` hidden, `#donate-edit-answers` (confirm, then reopen). `.donate-worked-out` marker beside Not checked for fields in `worked_out` (built wording; manual check gets the advice wording).
- **Tests (`tests/test_donate_browser.py`, 3 new, synthetic, `document_server`).**
  1. Built and manual checks listed with file type and From; Not opened marks/reminder (manual never marked); built view locked while a box is drawn and Source changed, Save keeps it "From your review" (SQL); worked-out marker on Tip and Subtotal of a built check, Not checked; Edit answers here (Cancel keeps, Accept → draft, fields Not checked, advice marker); a manual draft's advice marker; the downloaded zip carries `answers_from` per case, the box (centre pixel black, SC-11) and `source_kind` `phone_photo` (SC-16); list afterwards shows "In donation-" and unticked; a manual check whose document is in Trash (SQL) shows the refusal naming it and writes no file; no overflow at 390/768/1440; no page errors.
  2. SC-15 bulk: counts 3 photos / 2 PDFs / 1 not reviewed (plus the base seed's one automatic receipt), Add phone photos, Add all, Add all again → status "Added 3 / 2 / 0 documents"; every added check is Not opened and counted; opening each (waiting for the check request) removes its mark; reminder hidden at the end.
  3. 200 limit: 210 finished manual checks (SQL, distinct record ids): 200 ticked, ticking one more refuses on the page with no bundle request, saving 200 → "In donation-" on 200, unticked, other 10 ticked after reload.
  - `tests/test_donate_from_viewer_browser.py`: one assertion changed (`#donate-save` "Change answers" → `#donate-built-note` visible), because a built check's Save now reads "Save".
- **Docs.** docs/evals.md: new `### Donating from the document page` (the heading migration 082's comments cite; "Donating documents" kept), "Count it" → "Confirm", export section rewritten as built (`cases/<id>/original|answers|proposal`, manifest keys), family view added. docs/ui.md: Navigation (sidebar link, footer line), routes table link, document-page donation region, new "Donate documents" subsection. docs/open-work.md: "Donate statements from the document page", the "works nothing out itself" goal with the audit list and the three unmarked document-page values, and the pre-existing Delete-by-URL bug under UI (open-work.md is the list of everything "unbuilt or broken"; docs/README.md names no other bug list, and docs/bugs.md is the user's raw notes). docs/documents.md Trash: citation updated to the new heading anchor. docs/development.md 082 and evals/README.md `answers_from` were already done by SL-01/SL-04.

## Deviations from the plan
- Landing/list wording for a check built from corrections is also "From your review" (plan has two labels).
- The Donate page's bulk panel sits above "Ready to donate" and is always shown; Add buttons stay enabled at zero (Add all must be clickable to show the "then 0" report).
- A check whose document is in Trash shows its reason in the refusal toast at Save donation file; the list itself has no per-row reason (`checks()` carries no stale text).
- The worked-out tip and unprinted subtotal in the browser test are made by SQL (`tip_worked_out_json`, a mismatching `subtotal_minor`) on a synthetic receipt, not through a dining-receipt reading.

## Open issues
- Pre-existing, not fixed: Delete from a document page opened by URL throws (entered in docs/open-work.md).
- `progress.yaml` was already modified in the tree; left alone, not staged. Full suite and mypy not run (per rules).
