```yaml
fix: E1
slice: SL-04
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 7bf592a
end_head: ab16214   # code commit; the handoff commit follows it
commit: ab16214
changed_files:
  - tests/test_reading_stages_static.py
  - tests/test_donations.py   # the one SL-04 line, reformatted to one physical line, meaning identical
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py tests/test_donations.py -q"
    exit_code: 0     # 27 passed (run twice: before the commit and again after it)
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_export.py tests/test_donation_api.py tests/test_donate_from_review.py tests/test_donate_bulk.py tests/test_donation_answers.py tests/test_reading_stages_leaks.py -q"
    exit_code: 0     # 178 passed, 2 warnings, 245 s
escalations: []
```

## What changed

`tests/test_reading_stages_static.py` (CK-STATIC.5 guard), nothing else in it:

- `EDITED_TESTS` gains `tests/test_donations.py` and `tests/test_donate_browser.py`; both reasons name "donate-raw-replies E1".
- New constant `REPLY_MEMBER` (the one thing the member set may gain).
- Two new branches in the loop, placed before the generic assert comparison:
  - `test_donations.py`: line count unchanged, exactly one line removed and one added, the removed line ends with `}`, and the added line equals the removed line with `, f"cases/{case['case_id']}/raw-replies/page-1-main.txt"` inserted before that `}`.
  - `test_donate_browser.py`: `removed == []` (additions only).

`tests/test_donations.py:72`: the SL-04 edit spanned two physical lines. I joined it into one line (same set, same members, same order), so the guard's rule is exact and simple. Diff against `a445ff1` is now one line removed and one added.

## Each rule bites

Each was a temporary change, restored afterwards (`git status` showed only the two intended files modified). Run: `pytest tests/test_reading_stages_static.py -k ck_static_5`.

| Forbidden change | Result |
|---|---|
| Extra member `"extra"` in the member set | failed: "E1: the member set may only gain the reply member" |
| Second changed line in `test_donations.py` | failed: "E1: only the member-set assertion changes" |
| One base line deleted from `test_donate_browser.py` | failed: "E1: browser tests are added, no base line is removed" |
| A new test function appended to `test_donate_browser.py` (SL-05's case) | passed |

With the file unchanged and the real SL-04 edit, the guard passes.

## Notes

- No helper subagents were used. Nothing under src/, evals/, docs/, specs/, the plan, progress.yaml or approvals/ was touched.
- The guard's test docstring still lists only the H1/H2/FR-20 entries. I did not edit it, because the plan says nothing else in the guard changes. The orchestrator may want a wording follow-up.
