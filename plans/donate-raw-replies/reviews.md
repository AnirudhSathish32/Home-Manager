# donate-raw-replies — plan reviews

## Pass 1
Reviewer: provider claudeAgent, model claude-opus-5-5, native subagent `general-purpose`, max_subs 0. The pass was
interrupted once by an API rate limit and resumed in the same subagent context. Recorded as `subagent-review-plan-1`.

**Verdict: REVISE.**

| # | Sev | Finding | Disposition |
|---|---|---|---|
| F-1 | MAJOR | P5's intake check order gives rule names other than the contract expects: SC-10-V2 would say "unlisted reply" and V7 "name / entry mismatch". | **Fixed.** P5 now has a fixed check order: (a) redacted case with replies, (b) name pattern, (c) unlisted reply, (d) entry checks including "name / entry mismatch". |
| F-2 | MAJOR | "No new summary key" is false: `allowed_keys()` includes every `NOT_RUN_REASONS` entry (`evals/report.py:594`), so FR-14's `no_donated_reading` becomes a `summary.json` key. That contradicts the spec's non-goal (`spec.md:60`). | **Escalated as HD-3, with a plan default.** The default accepts one fixed label key, and SL-08b's test pins it as the only addition against a new CH-7 snapshot of HEAD's allowlist. The alternative (keep the reason out of the summary) is listed. This is an internal spec tension that needs the human's confirmation at plan approval. |
| F-3 | MINOR | "As KnownGood does" could lead the worker to copy `stage_truth` calls. | **Fixed.** P6 step 4 says `DonatedReading` never calls `stage_truth`, and SL-08a tests that. |
| F-4 | MINOR | `from_library` runs in `pipeline`'s `finally` after a seed failure, so stray capture files are possible. | **Fixed.** `unscored` first removes the folder's earlier writes, and the tests assert that only the index remains. |
| F-5 | MINOR | `is_pdf` source is unstated, and the parse-run lookup sits outside the never-raise guard. | **Fixed.** `is_pdf = parser_version == PDF_VERSION`, and the lookup and parse are guarded so a failure gives `unreadable`. |
| F-6 | MINOR | `bool` passes as `int`, and `DonatedReplyInfo.file` is an unconstrained path piece. | **Fixed.** Integers are checked with `type(x) is int`, and `file` is held to the bare-name pattern. |
| F-7 | MINOR | SL-08 is too large for one worker slice. | **Fixed.** It is split into SL-08a (seeding and the stand-in, function level) and SL-08b (index, capture, run, report and run-level scenarios). |
| I-1 | INFO | HD-1 staleness is described correctly. A pre-feature `case.json` gets `"raw_replies": null` after `Case.save`, which is harmless. G-2, G-3 and G-9 are planned correctly. Reuse is appropriate. FR-09 timing holds. | Noted, no change. |

## Pass 2
Reviewer: provider claudeAgent, model claude-opus-5-5, a new native subagent `general-purpose`, max_subs 0. Recorded as
`subagent-review-plan-2`. Scope: the pass-1 dispositions and the sections they changed.

**Verdict: REVISE.** Pass 1's F-2/HD-3 and F-3 – F-7 were judged correctly fixed or stated. F-1 was partly fixed.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M-1 | MAJOR | SC-10-V7's "`page-1-main.txt` under another case's folder" can't produce the contract's rule "name" under the pass-1 order: it gives "unlisted reply", or "name / entry mismatch" if cross-listed. | **Fixed.** New order: (a) redacted, (b) shape, (c) member name, (d) entries, whose first check is that `file` lies in the case's own folder, else "name", (e) unlisted. The V7 test cross-lists a member of case B from case A's entry. |
| m-1 | MINOR | (c) read `file` values before the shape check, so a malformed `replies` would raise a `TypeError` traceback. | **Fixed.** The shape check is now (b), right after (a), and (a) tolerates a non-dict `raw_replies`. |
| m-2 | MINOR | P2 said "No new log line" and also added a `log_failure` call. | **Fixed.** The rule now names that one `log_failure`, which logs the class and traceback only. |
| m-3 | MINOR | `git diff 77c51d6 -- specs/donate-raw-replies` can't be empty once the spec is committed. | **Fixed.** Replaced by `gate.py check --stage spec` reporting APPROVED. |
| m-4 | MINOR | "`stage_truth` is never imported" is impossible, because `seed.py:27` imports it. | **Fixed.** The test now checks "never called", by monkeypatching `read_truth`, `truth_replies` and `substitute_text`. |
| m-5 | MINOR | SC-10-V9 with `page` 0 could hit the name rule first. | **Fixed.** V9 changes only the entry's `page`, and step 5 checks the page before comparing `file`. |
| i-1 | INFO | The "Open" line omitted HD-3, and the CH-7 coverage wasn't listed. | **Fixed.** |
| i-2 | INFO | R-c, HD-1, HD-2 and the coverage matrix were confirmed correct. | Noted. |

## Pass 3 (final)
Reviewer: provider claudeAgent, model claude-opus-5-5, a new native subagent `general-purpose`, max_subs 0. Recorded as
`subagent-review-plan-3`. Scope: the pass-2 dispositions, checked against the contract's SC-10 table one variant at a
time.

**Verdict: PASS WITH MINORS.** M-1 is fixed: all of SC-10 V1–V15 and both boundary cases reach the contract's rule
names. m-1 to m-5 and i-1 are verified.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| m-6 | MINOR | (b) says every entry is well-formed after the shape check, but the per-entry key and type checks sat in step 5 with no rule name. V15's "entry missing `bytes`" had no stated rule, and a non-dict item could raise a `TypeError` traceback. | **Fixed.** Step 3 now requires each item to be a dict with exactly the six keys and the stated types, else "malformed reply list". |
| i-3 | INFO | The `seed.py` import line was cited wrongly (it is :29), and P2 step 4's log wording didn't match `log_failure`. | **Fixed.** |
| i-4 | INFO | V10 and V13 depend on how the test bundles are built. | **Fixed.** SL-07's test notes say how V10, V13 and V7 are built. |

**Result:** no BLOCKER or MAJOR is open after 3 passes, so the plan is READY for human approval. HD-1, HD-2 and HD-3 are
decided at approval.
