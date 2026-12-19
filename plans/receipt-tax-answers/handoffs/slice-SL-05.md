---
slice: SL-05
result: ready_for_verification
provider: codex
model: gpt-6.3-astra
model_family: openai
helper_subagents: 0
start_head: cd7e3f107bc27904127f5fbf5c716dc769acc4d9
end_head: 6aafe856297949deb313a425c0cb15c4d46aeede
commit: 6aafe856297949deb313a425c0cb15c4d46aeede
changed_files:
  - evals/graders.py
  - evals/run.py
  - tests/test_tax_grading.py
checks:
  - command: ".venv/bin/python -m pytest -q tests/test_tax_grading.py"
    exit_code: 0
    passed: 9
  - command: ".venv/bin/python -m pytest -q tests/test_tax_grading.py tests/test_evals.py tests/test_stage_replay_measures.py"
    exit_code: 0
    passed: 158
  - command: "git diff --cached --check"
    exit_code: 0
escalations: []
open_issues: []
---
SL-05 keeps ordinary grades unchanged. Duplicate occurrences scored 0/2 marks and 1/2 rates.
For SL-06, details.receipt_tax has marks and components (code, rate_text, taxable_minor,
amount_minor) with right/checked pairs, coverage with checked/predicted/missing/right,
and lines with expected/predicted/missing/extra only for complete lists. Synthetic candidates
can supply record["tax_coverage"] mapping whole marks to zero-based candidate line indices.
No reader changes. Two dependency deprecation warnings. Full suite reserved for the orchestrator.
