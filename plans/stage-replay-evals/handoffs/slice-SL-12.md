```yaml
slice: SL-12
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5337447
end_head: b599c45
commit: b599c45   # docs, test and this handoff in one commit
checks:
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_docs.py -q"
    exit_code: 0     # 17 passed
  - command: "grep -rhoE 'docs/[a-z-]+\\.md \"[^\"]+\"' evals | sort -u"
    exit_code: 0     # 7 citations; each heading exists exactly once (checked by grep and by test_ck_docs_3)
  - command: "git diff docs/open-work.md | grep -c '^@@'"
    exit_code: 0     # 1 hunk: item 2 only
  - command: ".venv/bin/python -m ruff check tests/test_stage_replay_docs.py"
    exit_code: 0
escalations: []
```

## What changed
- `docs/evals.md`: new `## Stage capture and replay` (before "The private corpus") with `### Capture`, `### Replay`, `### Per-stage scorecard`, `### Where to look`, `### Summary keys for stages`, `### The synthetic marker`, `### Private runs`, `### One run at a time per corpus`. Written from the code and the SL-01..SL-11 handoffs: folder layout and variant encoding, `stages.json`, statuses and reasons, limits (16 MiB, 1 MiB reply), `--capture-stages`, `--vision-only`, `--known-good`, the capture dry-run lines (printed only with `--capture-stages` or `--vision-only`), the replay stages and what each recomputes, refusals, `--private`, the A/B, the scorecard groups, the where-to-look list, the new summary keys, the FR-36 placement rule, withdrawal and the one-hour guard.
- `evals/README.md`: `## Capture and replay` (commands, with `.runtime\synthetic-corpus` examples), the three flags in the `Running` usage line, the FR-36 sentence under "Try it on synthetic documents first" (existing examples untouched), the new test files in "Tests". The disk-estimate note says it needs `--dry-run --capture-stages` (E2).
- `docs/open-work.md`: item 2 replaced by a short "built, with what is left" item (one hunk, 9 added / 35 removed lines; no other hunk, numbering kept). Kept as not built: no donated-corpus numbers yet (the user's own run), no replay of the image reader, no registry of alternative parsers or engines, no automatic pruning and no locking.
- `tests/test_stage_replay_docs.py` (new): CK-DOCS.1 (section and its subsection headings in order, each subsection's key terms, no causal wording, in-page links resolve), CK-DOCS.2 (README commands and flags, FR-36 sentence in both docs, estimate note), CK-DOCS.3 (every `docs/<doc>.md "Heading"` citation in `evals/` resolves; the new section is cited by `evals/run.py`), and the visible part of CK-DOCS.4 (old item 2 text gone, leftovers and items 3 and 4 present).

## Notes
- CH-1's "Time per document" line varies from run to run and is masked in comparisons (SL-04 note); not relevant to the docs, so not mentioned there.
- `docs/README.md` index needs no change (the evals row already covers the doc).
- `plans/stage-replay-evals/progress.yaml` has an uncommitted orchestrator change; not touched or staged.
- The "Three features remain" sentence above item 2 in `open-work.md` is outside item 2's hunk and was left as is; item 2 still appears there with its leftovers.
- CK-DOCS.4's full check (`git diff docs/open-work.md` reading) is for validation.
