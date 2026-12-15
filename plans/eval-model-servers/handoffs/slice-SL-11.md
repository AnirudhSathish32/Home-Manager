---
slice: SL-11
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 517c35e78f440f1ec444f61760bdd5e13568a069
end_head: 751c7989da3fe2b7e8b12a5e989848f437530f87
commit: 751c7989da3fe2b7e8b12a5e989848f437530f87
checks:
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_docs.py -q   # 25 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_eval_model_servers_config.py -q   # 85 passed (models.toml still loads)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_evals.py -q -k example_config   # 1 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_docs.py -q   # 18 passed (after rewording the open-work intro, see Decisions)"
    exit_code: 0
  - command: "grep -rn 'docs/evals.md \"' evals src tests | grep -o 'docs/evals.md \"[^\"]*\"' | sort -u   # every heading resolves (the one {SECTION} is a template in tests/test_stage_replay_docs.py)"
    exit_code: 0
  - command: ".venv/bin/ruff check tests/test_eval_model_servers_docs.py"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py tests/test_backend_dependencies.py tests/test_sampling.py -q   # 42 passed, 1 failed: test_ck_static_5 (pre-existing, see Open issues)"
    exit_code: 1
escalations: []
---

# SL-11 handoff: docs for model servers, spotting and the order to run it

Commit `751c798` (docs, `evals/models.toml`, one new test file). `plans/eval-model-servers/progress.yaml` still shows as modified (the orchestrator's); I did not touch or stage it. Spec, test contract, plan, `approvals/` and the SL-01 CH captures are untouched. No existing test was edited. No helper subagent was used. No code in `evals/` or `src/` changed, and no doc describes behaviour the code lacks (each statement was checked against `evals/servers.py`, `evals/run.py`, `models/residency.py`, `models/model_client.py`, `evals/report.py` and the SL-04 – SL-10 handoffs). Nothing under `P:\Finances`, `%LOCALAPPDATA%\HomeManager` or `P:\EvalCorpus` was read or run.

## Changed files
- `docs/evals.md`
  - New `### Model servers` under "Architecture" (before "The two table readers"): the candidate keys (`vision_url`, `vision_provider`, `reasoning_url`, `reasoning_provider`, `vision_thinking`, `reasoning_thinking`, `temperature`, `reading_format`), the two providers, one URL one provider, the per-server guard, "LM Studio is emptied before another server is called", LM Studio must run at `[server] base_url` for any run with an `openai` role or every such case is `load_fail` (documents, task and reasoning replay), `llama-server` keeps its model until stopped (OD-4), the `llama-server` command (`--model`, `--mmproj`, `--alias paddle-ocr-vl`, `--ctx-size 16384`, `--special`, `--host 127.0.0.1 --port 8081`) with `PaddlePaddle/PaddleOCR-VL-1.8-GGUF` (BF16, 936 MB and 882 MB), why `--special` (U-3), the `mmproj` `clip.vision.image_max_pixels` 1,003,520 → 1,605,632, both U-1 reply layouts and what fails to parse, the context-size (R-2), thinking-on-LM-Studio (R-5) and timing (OD-7, saying the mixed candidate's documents report carries the reload sentence) notes, identity, the report notes, a complete example config (`baseline`, `paddle-spotting`, `paddle`) and "The order to run it" (three steps; the commands in a `powershell` block).
  - "Reading formats": the `spotting` row, the paragraph saying it is set per candidate and never by `--formats`, the text-instances note moved from open work.
  - The three "LM Studio only" sentences: "One model at a time" (Architecture), the `--formats` "Refusals" bullet (Reading formats), and "Local-only guard" (The private corpus) now say any loopback model server but the relay and link to "Model servers".
- `evals/models.toml`: the new keys and a PaddleOCR-VL spotting candidate, all commented out; `load_config` of the file is unchanged.
- `docs/open-work.md`: item 3 replaced by what is left (no corpus numbers and no TeleOCR or general-model comparison; `load_fail` counted as "Scored" in the reasoning replay report; CH-4 image hashes depend on the platform font; a spotting reply that fails to parse leaves no captured stage artifact; the donated-corpus run is for your own terminal). Item 4 `donate-raw-replies` and the "Later" items (app support) are as they were.
- `docs/README.md`: the index line for `evals` mentions the new content.
- `tests/test_eval_model_servers_docs.py` (new, 25 tests): `sc22_1` (section placement; every key; providers equal `servers.SERVER_KEYS`/`PROVIDERS`; emptying and `load_fail`; `llama-server` residency; the setup items and the exact command; both reply layouts), `sc22_2` (the three notes), `sc22_3` (the `spotting` row, "set per candidate", no remaining "LM Studio on this computer only"/"loopback LM Studio server", the guard sentence and the "One model" sentence link the section), `sc22_4` (every key in a comment and none set; `load_config` of `evals/models.toml` equals CH-1's `models_toml`), `sc22_5` (citation scan, below), `sc22_6` (the doc's commands: the order has exactly the tasks, synthetic and run commands, all but the user-only third step; the doc's example config written to `tmp_path` with its two URLs pointed at doubles A and B, then `evals.tasks`, `evals.synthetic` and `evals.run` run through their real `main` as dry runs: exit 0, the example candidate lines and the emptying line appear, `paddle@v7-lines`/`paddle@spans` are expanded and `paddle-spotting` runs once, no POST reached any server, no run folder).

## Decisions the plan did not settle
- **The citation scan covers `evals/`, plus every `src/` file changed since `6605121`, plus any citation of `docs/evals.md` anywhere in those.** A scan of all of `src` finds one citation that does not resolve and is not this feature's: `src/home_manager/documents/pay_tables.py:271` cites `docs/documents.md "Known limits"`, which is a bold bullet in four places and not a heading. I left it (outside my permissions).
- **The open-work intro keeps its old wording shape.** `tests/test_stage_replay_docs.py::test_sl14_r1_11…` pins the substrings "Items 3 and 4" and "item 2 is built" in that paragraph, so I wrote "Items 3 and 4 were planned as features to build … Item 3 is built and item 4 is not; item 2 is built and lists only what it left, as item 3 does". I did not edit that test.
- **Where the dry-run commands point.** The doc uses relative names (`my-models.toml`, `synthetic`) so a reader can copy the lines; the test swaps in `tmp_path` paths and the doubles' URLs. The network guard (a process-wide audit hook) is patched out in the test, as in SL-06 – SL-10.
- **`gguf_set_metadata.py` is named without a path** (the plan cites the card's command); it is `gguf-py` of llama.cpp. I did not run it.

## Open issues
- **`tests/test_reading_stages_static.py::test_ck_static_5_existing_tests_differ_from_the_base_only_where_the_plan_lists_them` fails** because `tests/test_reading_formats.py` differs from its (older) base; that is SL-03's planned additive edit, not this slice (I touched no existing test). The orchestrator should check it against SC-21.8's allowlist (`test_sc21_8_test_diff`) when it runs the final verification.
- **Carried from SL-09 and SL-10 (recorded in open work, not fixed):** the `load_fail` count in the reasoning replay's "Scored" column (the plan's `evals/report.py:1042` is now `:1049`, the `sent = …` line in `reasoning_markdown`; I cited the function, not a line); the spotting no-loc artifact (SC-16-V1's "`reader` is saved" clause contradicts the code); `receipt_layout` alone gives no weighted accuracy (SC-08.4/.5, SC-25.3). These contract-versus-code points are still for the orchestrator to settle.
- The order's step 3 (the donated corpus) is documented only; no test runs it or points at the corpus.
- Not run: the full suite and the final verification of the plan (the orchestrator's).
