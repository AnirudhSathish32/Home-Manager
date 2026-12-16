```yaml
slice: SL-05
result: ready_for_verification
provider: claudeAgent
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 47cfc9e
end_head: 76bd089   # code commit; the handoff commit follows it
commit: 76bd089
checks:
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_donate_browser.py -q"
    exit_code: 0   # 8 passed (4 existing + 4 new: 3 browser, 1 static that also runs without the opt-in)
  - command: ".venv/bin/python -m pytest tests/test_ui_parity.py tests/test_reading_stages_leaks.py -k \"sc16_4 or parity\" -q"
    exit_code: 0   # 3 passed, 9 skipped (browser tests opt-in), 8 deselected
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0   # 20 passed (E1 guard: no base line removed from tests/test_donate_browser.py)
  - command: "RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest tests/test_ui_parity.py tests/test_reading_stages_leaks.py -k \"sc16_4 or parity\" -q"
    exit_code: 1   # 11 passed, 1 failed: test_every_screen_reconciles[taxes] (timeout waiting for [data-figure-ref]); FAILS IDENTICALLY with src/ and tests/ changes stashed => pre-existing, unrelated (taxes page)
escalations: []
```

## What changed
- `src/home_manager/app/static/index.html` (text only): `:833` now holds the OD-3 list wording verbatim (second sentence replaced, after "Only checked documents can be donated."); `:861` hint has the OD-3 check-view sentence appended after one space inside the existing `p.muted.small`. No element, id, class, style or control added.
- `src/home_manager/app/static/donate.js:155`: notice appends ` ${bundle.with_reading} of them include the model's reading of the text.` when `bundle.with_reading >= 1`, else nothing (`with_reading` is already returned by SL-04's API). The contract's exact wording ("1 of them include", no singular form) is used.
- `tests/test_donate_browser.py`: additions only (one extra import line `from pathlib import Path`; the E1 guard passes).
  - `test_sc07_each_sentence_is_static_text_in_index_html_once_and_...` (non-browser): each sentence appears once in `index.html`; the hint is today's sentence + one space + the new one; `dr.panel_inventory(index.html)` equals CH-3 (ids and controls); no `style="`, inline `<script>` or `on*=` attribute (SC-07.5–.7).
  - `test_sc07_the_donate_page_says_...` (browser): list paragraph and check-view hint exact text; every CH-3 id is on the live page and the check view's buttons are CH-3 buttons; no `'unsafe-inline'` in the CSP header (SC-07.1–.4, .6, .7).
  - `test_sc01_8_the_notice_says_how_many_...` (browser): two carried checks → "2 documents … 2 of them include …" (SC-01.8); the redacted check alone → exact notice with nothing appended (SC-02.2).
  - `test_sc01_8_one_carried_document_...` (browser): 1 document → "1 of them include the model's reading of the text."
- Negative control: with the `src/` change reverted the 4 new tests fail; with it they pass.

## Notes
- Browser tests did run here (`/usr/bin/microsoft-edge` exists; tests use `channel="msedge"`).
- CLAUDE.md asks for `ui-ux-pro-max` before page edits; this is text-only with no visual decision, so (as plan P3 says) it was not loaded and nothing else was changed.
- Fixture quirk (not changed): in `dr.fx_ph` with several records in one library, every record's name/merchant on the Donate list reads "Read Shop 0" (reasoning stub outputs are reused), so the new test selects checks by `input[value=<check id>]`, not by merchant text.
- Plan said "UI selector snapshot otherwise unchanged": confirmed by the CH-3 comparison above.
- `progress.yaml` shows as modified in the working tree (orchestrator's); not staged by me.
