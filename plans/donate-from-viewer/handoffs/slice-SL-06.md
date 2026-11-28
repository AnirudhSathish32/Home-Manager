```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 7133d7b
end_head: 5cae040a10a8d3b7328e5e3c1462230383482329   # the code commit; the handoff commit follows it
commit: 5cae040a10a8d3b7328e5e3c1462230383482329
changed_files:
  - src/home_manager/app/static/index.html
  - src/home_manager/app/static/app.js
  - src/home_manager/app/static/document_v2.js
  - src/home_manager/app/static/donate.js
  - src/home_manager/app/static/style.css
  - design-system/home-manager/pages/document.md
  - tests/donation_fixtures.py
  - tests/test_shell_browser.py
  - tests/test_family_browser.py
  - tests/test_donate_from_viewer_browser.py (new)
checks:
  - command: ".venv/bin/python -m pytest -q -p no:cacheprovider --browser tests/test_donate_from_viewer_browser.py tests/test_donate_browser.py tests/test_shell_browser.py tests/test_family_browser.py tests/test_document_v2_browser.py tests/test_settings_browser.py"
    exit_code: 0   # 17 passed (15 baseline + 2 new), no skips, 111 s
  - command: ".venv/bin/ruff check tests/test_donate_from_viewer_browser.py tests/donation_fixtures.py tests/test_shell_browser.py tests/test_family_browser.py"
    exit_code: 0
escalations: []
```

## What was done
- **`ui-ux-pro-max` first.** Ran the plan's three `--domain ux` searches (secondary action status inline, destructive action confirmation, progress feedback long operation) and read `design-system/home-manager/pages/document.md` and docs/ui.md "Screen rules". Results used: confirm before a destructive action (Remove asks, Cancel focused), loading then success/error on the action (button reads "Donating …", a failure shows an alert and the button becomes Try again).
- **Sidebar (FR-01).** `#nav-donate` (`data-route="donate"`, `data-icon="gift"`, href `#/donate`) in the System nav between Processing and Settings (the narrow sheet is the same markup). `app.js` `renderSession` sets `sharedSession` and hides it; the family-mode CSS allow-list already hides it and was not touched.
- **Document page region.** Static `#doc2-donate` between the sticky `#doc2-header` and the tabs, so Confirm and the Correct form's Save are untouched (outside `#doc2-decision`). `doc2Donation(state, force)` in `document_v2.js` asks `GET /api/donations/records/{type}/{id}` and `doc2DonateDraw` shows: **Donate** `#doc2-donate-button` (POST, then the returned state; failure → alert and Try again), **Check and donate** `#doc2-donate-check` (link to `#/donate?record=<type>:<id>`), **In your donation** `#doc2-donate-state` with **Open** `#doc2-donate-open`, **Remove** `#doc2-donate-remove` (confirm dialog, then DELETE and a fresh state), the stale reason, and "Not opened yet: open it to black out details before you save a donation file" while `opened_at` is null (OD-7), and **Open check** `#doc2-donate-open` for a check made by hand. It draws nothing for `action: null`, a statement, an earlier version, Trash, the family view or a shared session; refetches after every `doc2Ledger` draw (decisions, corrections) and, through `doc2Steps`, when Trash/Restore changes the page (OD-5). A newer request wins (`donateTurn`). Under 900px it is its own bordered row under the header (`order: -1`).
- **Landing (FR-05/SC-04).** `donate.js`: `#/donate?record=receipt:12` shows `#donate-start` (name, why, primary **Start checking** `#donate-start-button`, **Not now**), which posts the existing `POST /api/donations/checks` and opens the draft; nothing is created before that click. A record that already has a check goes straight to it (`location.replace`). `DONATE_TYPES.bill` added.
- **CSS:** tokens only (`--space-*`, `--border`, `--surface`, `--text-*`, `--warning`, `--radius-md`); no new hex values. `design-system/home-manager/pages/document.md` gains the region's component, states and layout.
- **Tests.**
  - `test_shell_browser.py`: dropped the "no `#nav-donate`" assertion; System list is Ask, Processing, Donate, Settings (also in the narrow sheet); the link has an icon and `data-route`; click → `#/donate` with `aria-current`.
  - `test_family_browser.py`: `#nav-donate` hidden in the family view and visible again in the personal profile.
  - `test_donate_from_viewer_browser.py` (new, 2 tests, `document_server` with a seed): SC-02 (confirmed receipt, total corrected 12.49 → 12.99, Donate → "In your donation"; SQL row `checked`, `built_from` review, total `fixed` 1299, `opened_at` null); OD-7 (Open → check view, `opened_at` set, back → no "Not opened yet"); SC-08 (Remove asks, Cancel keeps it, Remove → Donate again, one row); SC-04 (auto-verified receipt: Check and donate → landing, no row until Start checking, then a `draft` with `built_from` NULL; the link then goes straight to the check); SC-07 (hand-made draft: Open check, no Donate, row unchanged by looking at the page); OD-5 (Donate, Delete via the page menu, region gone and no row, Restore → Donate offered again, still no row); SC-13 (empty region on a statement, on the earlier version, on the latest version of that document, and on `unread_doc`); the earlier-version page still shows its record and banner; SC-01 (shared session through the page's settings: link hidden, no region); Confirm ends ≤ 768 at 1366×768 with the region shown (and the region sits below it); no horizontal scroll at 390/768/1440 across the region, landing and an In-donation state; no page errors.
  - `tests/donation_fixtures.py`: `record_receipt(..., rewritten=True)` (see the first deviation).

## Deviations from the plan
- **Earlier version made for real, but recorded in a different order.** A recorded document is filed out of the Inbox (`Manager.file_extraction` → `file_classified` runs on every extraction, whatever `organize_after_scan` says), so "read and recorded, then rewritten" would make a new document, not a second version (this is what SL-03 ran into). The fixture instead keeps the document in the Inbox (automatic filing off, as `tests/test_pdf.py:221`), **reads** it, rewrites the Inbox file and scans again (asserted: `version_count == 2`, new `current_hash`, folder `Inbox`), and only **then records** the version that was read. The record therefore belongs to the first version and its page at `?version=<first hash>` is an earlier-version page with the banner. No monkeypatching. Nothing in the app was changed for this.
- The landing's name is the server's `record_state.name`, which is the file name (for example `plain-cafe.png`), not the document's title.
- docs/ui.md and docs/evals.md are not changed (the plan puts them in SL-07, P13). Only the design-system page was edited here, as the slice names.
- The landing note has a third wording for a record whose action is `donate` (reached by a stale link), beyond the plan's two cases.

## Notes for the orchestrator / later slices
- **Pre-existing bug found, not fixed (out of scope):** opening a document page directly by URL and choosing ⋯ › Delete throws (`openLibraryAction` reads `libraryCatalog.stores`, which only `records_v2.js` sets when the Documents list has loaded). The OD-5 test visits `#/documents` first. Worth its own fix.
- A manual draft's `donation_checks` row changes when the check view opens it (`opened_at` is set, `donations.py:525`), so SC-07's "unchanged" is asserted for looking at the document page, before clicking Open check.
- SL-07 can reuse `#donate-start`, `DONATE_TYPES.bill` and `record_receipt(..., rewritten=...)`; `check.stale` text is shown as given.
- `plans/donate-from-viewer/progress.yaml` was already modified in the tree; left alone and not staged.
- Not run (per rules): the full suite, mypy.
