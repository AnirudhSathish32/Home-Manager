# Plan reviews: eval-model-servers

## Pass 1 — 2026-12-14
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose`. Route `via=subagent`, `max_subs=0`,
recorded as `subagent-review-plan-1`. Verdict: **REVISE** (1 MAJOR, 6 MINOR, 4 INFO). The gate and the spec hash were
confirmed. The U-2 size table was recomputed and matches. U-1 – U-4 were taken as stated (no web check).

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-01 | MAJOR | Reasoning replay computes `sampling` once with an empty candidate (`evals/replay.py:363`), so a replay candidate's `temperature` is never sent. The replay `run.json` entry copies the baseline's keys (`:370-375`), so it would record the baseline's `roles`/`sampling`/`temperature`. | Fixed. P5 "Reasoning replay": sampling per candidate for both the request and `sampled`. The replay entry's `roles`, `sampling` and role keys come from the replay candidate, and the baseline's are dropped. SL-08 files updated. Verified `replay.py:359-376`, `:418-427`. |
| F-02 | MINOR | `Sampling.thinking = None` would be dumped as `null` in every index (`index.py:169`) and break `tests/test_stage_replay_capture.py:478`. | Fixed: an omit-when-None serializer, as `vision.Sampling` has (P5 "Stage index", SL-07). Verified. |
| F-03 | MINOR | `measures.py:188` `fidelity` is spans-only too; `:259` must stay spans-only. | Fixed: P6 names `:188`, `:211`, `:362` → `POSITIONED_FORMATS`; `photo_page` `:259` stays spans-only (`box_overlap` is `not_checked` for spotting); the planted fixtures' counts are written by hand. Verified. |
| F-04 | MINOR | The plain-layout regex counts `<|LOC_BEGIN|>`/`<|LOC_END|>` as location values. | Fixed: the markers are stripped; `LOC_VALUE` excludes them; step 2 uses `LOC_VALUE`; FX-SPOT gains a `begin-end` reply. |
| F-05 | MINOR | SC-04.8 and SC-07.5 test a documents-suite judge that doesn't exist; the "judge after every case" wording was wrong. | Fixed the wording. New test-contract amendment S-6 moves both checkpoints to the task suite, tested in SL-08. Verified `run.py:681-682`, `runner.py:191-193`. |
| F-06 | MINOR | The one-URL-one-provider check compared raw strings (`base_url` isn't normalised). | Fixed: compare `urlsplit(endpoint_url(u)).netloc` (P5 "Config"). |
| F-07 | MINOR | `VARIANT_FORMATS` in `models/vision.py` is not in FR-20's list. | Fixed: moved to `evals/run.py` (P1, SL-03). |
| F-08 | INFO | S-1's caller list missed `extraction.py:5341`, `:5895`. | Fixed: P4 lists every caller; the netloc skip covers them all. Verified by grep. |
| F-09 | INFO | Workers must read scope state under a short lock, never the scope RLock (deadlock). | Fixed: P4 states the two-lock rule explicitly. |
| F-10 | INFO | FR-06(b) defines the entry `sampling` as the run's plus temperature; folding in `@no-schema` deviates. | Fixed: run.json `sampling` follows FR-06(b) literally; `stages.json` keeps `candidate_sampling_of` (P5). |
| F-11 | INFO | S-3, S-4, S-5 and GR-5 are reasonable readings that need the human's acknowledgement. | Kept; listed under "Decisions for the human". |

Open for the human (not plan defects): S-1 (spec, blocks SL-04), S-2 and S-6 (test contract).

## Pass 2 — 2026-12-14
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose`. Route `via=subagent`, `max_subs=0`,
recorded as `subagent-review-plan-2`. Verdict: **PASS WITH MINORS** (0 BLOCKER, 0 MAJOR, 4 MINOR, 2 INFO). F-01 – F-11
were confirmed resolved; for F-05 and F-08, the leftovers became F-17 and F-16.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-12 | MINOR | `plain_servers` was passed as URLs but compared as netlocs, so the `/api/v0` skip would never fire. | Fixed: `eval_requests` converts the URLs to netlocs on entry (P4). |
| F-13 | MINOR | A reasoning replay's stage index wouldn't record `reasoning_thinking`. | Fixed: `sampled` = `candidate_sampling_of(candidate, config)`; SL-08 `sc20` checks it (P5 "Reasoning replay"). |
| F-14 | MINOR | `endpoint_url` on a malformed `decision_url` would make `load_config` raise in every runner. | Fixed: a `decision_url` that `endpoint_url` refuses is skipped by this check and left to the guard, like `base_url` (P5 "Config"). |
| F-15 | MINOR | `Sampling` is lax and coerces `"0"` and `true`, so it doesn't refuse them. | Fixed: an explicit number-not-bool check before the range check (P5 "Config"). |
| F-16 | INFO | The caller list was incomplete. | Fixed: P4 now says "every caller of `model_identity` inside an eval scope", with more examples. S-1's text follows it. |
| F-17 | INFO | A stale "judge runs after every case" line. | Fixed in "Verified repository integration points". |

No BLOCKER or MAJOR remains, so the loop exits after pass 2 (plan-feature "Internal plan review loop" step 4). The
human still has to decide S-1 (spec, blocks SL-04) and S-2/S-6 (test contract).

## Pass 3 — 2026-12-15 (delta: spec bundle round 3, `7b7e316f…`)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose`. Route `via=subagent`, `max_subs=0`.
An earlier attempt at this pass was cut off by a rate limit before it returned anything and is not counted. Verdict:
**REVISE** (1 MAJOR, 1 MINOR, 2 INFO). The spec hash matches the plan's line. The U-2 table was recomputed and matches
SC-12.2. The S-1 skip covers every `/api/v0` request in the eval paths (`model_client.py:151` is the only sender). The
SC-23.9 replay gate (`stage_run`, `evals/report.py:246-248`; `replay_of` set at `evals/replay.py:380`) and the SC-14.12
parser rules hold. Every new or reworded scenario maps to a slice that can pass it.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-18 | MAJOR | SC-04.8 and SC-07.5 judge task runs with no rubric task (`transcription,receipt_layout`; `transcription`). `judge_run` raises "This run has no task with a rubric to judge." (`evals/judge.py:103-105`), so both checks fail as written. | Verified (`judge.py:103-105`; no `RUBRIC` in either task; `runner.py:191-193`). The contract can't be fixed from the plan, so this is new test-contract amendment **S-7**: add `describe` (1 case) to both judged runs. SL-08 is written for it, and its tests assert that at least one judge request was made. **Open until S-7 is applied.** |
| F-19 | MINOR | CH-5's identity fingerprints hash `base_url` (`model_client.py:155`), but the doubles use random ports (`tests/model_server.py:44-46`), so `sc21_9`/`sc21_10` would never match CH-5. | Fixed: SL-01 runs CH-5's A and B on fixed ports (`CH5_PORTS`), following the dining-receipt baseline. SL-04's tests reuse them and compare exactly. |
| F-20 | INFO | SC-21.2 is tested at SL-04 before `case_scope` exists. | Taken: SL-07 adds `sc21_2_case_scope`, which repeats SC-21.2 with two real `case_scope`s. |
| F-21 | INFO | U-4 is applied in P5, which "Decisions for the human" didn't list. | Fixed. |

One MAJOR stays open, and it needs a change to the test contract, not to the plan (plan-feature "Internal plan review
loop" step 5). It goes back to the spec writer and the human as S-7. The plan is **NOT READY** until S-7 is applied.
After that, a pass 4 needs to check only S-7 against SL-08.

## Pass 4 — 2026-12-15 (delta: S-7, spec bundle round 4, `9c94e7b5…`)
Reviewer: provider claude, model claude-opus-5-5, native subagent `general-purpose`. Route `via=subagent`, `max_subs=0`,
recorded as `subagent-review-plan-4`. Run at the orchestrator's request beyond plan-feature's three-pass limit, scoped to
F-18 / S-7, SL-08 and the round-4 contract edit. Verdict: **PASS** (0 BLOCKER, 0 MAJOR, 0 MINOR, 3 INFO). The spec hash
matches the plan's line. F-18 is resolved: both judged runs include `describe` (`RUBRIC`, `evals/tasks/describe.py:14`),
so `judge.py:103-105` isn't reached; the judge writes one line per `ok` rubric line (`judge.py:110-124`), gets the
run-wide sampling (`runner.py:194`) on `[server] base_url` = A; the doubles record `("chat", model)` and script replies by
schema (`tests/model_server.py:110`, `:122-125`), so SL-08's "at least one `synthetic-judge` chat" assertion is testable.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-18 | MAJOR (pass 3) | Judged runs had no rubric task. | Resolved: contract round 4 (S-7); plan S-7 settled; SL-08 aligned. Confirmed by this pass. |
| F-22 | INFO | `gate.py check --stage spec` reports a stale spec approval, since the bundle changed. | Expected: the human re-approves bundle `9c94e7b5…` with the plan. No document change. |
| F-23 | INFO | Contract "Conventions" names only `receipt_layout` and `transcription` as built-in task cases; `describe` is now used too (also built-in, synthetic). | Taken, not applied: wording only, no privacy effect; editing would change the bundle hash again. Left for the human's bundle review. |
| F-24 | INFO | SC-04-V1 says "vision, reasoning and reviewer tasks" though its list has no reviewer task (predates round 4). | Taken, not applied: wording only, no effect on the plan. Left for the human's bundle review. |

No BLOCKER or MAJOR remains; the loop exits after pass 4. The plan is READY for the human's approval of the spec bundle
and the plan.
