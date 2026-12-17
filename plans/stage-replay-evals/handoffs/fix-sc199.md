```yaml
slice: fix-sc199
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: e4a7c8a
end_head: see commit
commit: see git log (subject "stage-replay-evals: fix SC-199 ...")
checks:
  - command: ".venv/bin/python -m pytest tests/test_table_finder_sites.py -q"
    exit_code: 0   # 25 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py tests/test_stage_replay_capture.py -q"
    exit_code: 0   # 222 passed
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_replay.py tests/test_stage_replay_privacy.py tests/test_stage_replay_docs.py -q"
    exit_code: 0   # 161 passed
  - command: ".venv/bin/python -m ruff check evals/stages/measures.py"
    exit_code: 0
escalations: []
```

`grid_cells(page)` in `evals/stages/measures.py` now validates the saved page dict into `SharedPage` and takes its grids from
`shared_page.model_grids`, the sanctioned accessor, instead of comparing `origin` to `pdf_text` itself. The guard test and its
allowlist are untouched. Results are identical on the existing measure tests (same cell texts, same page order).
The only changed file is `evals/stages/measures.py`. `plans/stage-replay-evals/progress.yaml` was already modified in the working tree
by the orchestrator and is not part of this commit.
