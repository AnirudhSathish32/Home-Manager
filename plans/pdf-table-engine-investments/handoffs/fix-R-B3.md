```yaml
slice: R-B3
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 90129b915083e95b63aab41be64166bf284e2e4c
end_head: 114da481635b7a4621b05ec672dd27a0ec5232ec   # the fix commit; the handoff commit follows it
commit: 114da481635b7a4621b05ec672dd27a0ec5232ec
changed_files:
  - tests/test_statement_accounts.py
checks:
  - command: ".venv/bin/python -m pytest tests/test_statement_accounts.py -q"
    exit_code: 0   # 27 passed
escalations: []
```

`Old.take_back` in `tests/test_statement_accounts.py` now also drops `investment_valuations.price_text` (the only thing 085 added), with a one-line comment in the style of the 081/083 ones, before `PRAGMA user_version=72`. Two lines added; no assertion changed. The test passes, so no other failure was hiding behind it. `docs/open-work.md` (an unrelated user change) was left unstaged.
