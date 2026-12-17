slice: fix-E3
result: ready_for_verification
provider: claudeAgent
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5f60109
end_head: 170d903   # the code commit; the handoff commit follows it
commit: 170d903
changed_files:
  - tests/test_spotting_stages.py   # one line (429)
checks:
  - command: ".venv/bin/python -m pytest tests/test_spotting_stages.py tests/test_reading_stages_static.py -q"
    exit_code: 0
    result: "43 passed, 2 warnings"
escalations: []
---

# Fix E3: spotting allowlist pin allows exactly `no_donated_reading`

**Change.** `tests/test_spotting_stages.py:429` (`test_sc18_2_...`) now asserts
`set(eval_report.allowed_keys()) == {*ch6["allowed_keys"], "no_donated_reading"}`, still strict, with the original comment kept and
"; donate-raw-replies HD-3/E3: plus exactly this one" appended. Nothing else changed.

**Guard.** `git cat-file -e b98b017:tests/test_spotting_stages.py` exits 128 (the file is not in that commit), so the reading-stages guard does not apply.

**Grep.** `grep -rnE "allowed_keys\(\)|ch7-allowed" tests/*.py` filtered for `==|!=|sorted|set(`, plus `grep -rniE "ALLOWED_KEYS|allowed-keys|check_summary" tests/`. Findings:
- Exact pin, changed: `tests/test_spotting_stages.py:429`.
- Exact pin, already fixed by E2: `tests/test_eval_model_servers_report.py:261`.
- Strict by design (HD-3), unchanged: `tests/test_donate_raw_replies_eval.py:532` (`allowed_keys() - head == {"no_donated_reading"}`).
- Subset checks, which tolerate the new key: `tests/test_donate_raw_replies_export.py:117` (`<=`), `tests/test_stage_replay_privacy.py:702` (`>=`).
- Generators or presence checks, not pins: `tests/eval_model_servers_baseline.py:352` (writes ch6.json), `tests/donate_raw_replies_fixtures.py:538` (writes ch7), `tests/test_eval_model_servers_ch.py:111` (`"format" in ...`).
- No other test pins a saved allowlist file (`ch6.json`, `ch7-allowed-keys.json`) by equality.

**Open issues.** None. The full suite was not run (orchestrator's job).
