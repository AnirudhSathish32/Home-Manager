---
slice: SL-02
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 9600ad4
end_head: ec56bf9
commit: ec56bf9
checks:
  - command: ".venv/bin/python -m pytest tests/test_spotting.py -q -k \"sc14 or sc15_parser\"   # 51 passed"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_shared_page.py tests/test_reading_stages_shadow.py tests/test_stage_replay_measures.py tests/test_reading_stages_unchanged.py tests/test_eval_model_servers_ch.py -v   # 268 passed, 2 warnings, 457 s"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_stage_replay_measures.py -q -k sc09   # 34 passed (fidelity fixtures, written by hand, run once the parser existed)"
    exit_code: 0
escalations:
  - "Plan P2 step 4 lets whitespace sit between the tokens of one run; SC-14.6 (blank-piece) needs a gap to end a run. Resolved in the contract's favour; see Decisions."
---

# SL-02 handoff: the `spotting` parser

Commit `ec56bf9` (`eval-model-servers: SL-02 spotting parser`). The checkout's `plans/eval-model-servers/progress.yaml` was already modified when I started; I did not touch or stage it.
No change to the spec, test contract, plan, `approvals/` or SL-01's CH captures. No helper subagent was used.

## Changed files
- `src/home_manager/documents/format_parsers.py`: `SPOTTING_NO_LOCATION`; `spotting_pieces(text)`; `_spotting_reply`; `READERS["spotting"]`; `FORMAT_PARSERS["spotting"]` (`spotting-parser`, `spotting-parser-1`);
  `POSITIONED_FORMATS = ("spans", "spotting")`; `positions(parsed, lines, prefix, frame, unit=1.0)`; `FormatParser.__call__` passes `SPOTTING_NO_LOCATION` through as it does `BLANK_RESPONSE`;
  `FormatParser.page` computes positions for `POSITIONED_FORMATS`, with `unit=(frame.width / 1000, frame.height / 1000)` for `spotting`. With the default `unit` the code for `spans` is unchanged.
- `evals/stages/measures.py`: imports `POSITIONED_FORMATS` and `spotting_pieces`; `reply_rows("spotting", reply)` returns `([], [(text, box)])` without `json.loads` (its `ValueError`s are the parser's fixed ones);
  `fidelity` and `parser_measures` use `POSITIONED_FORMATS` where they said `spans`; `photo_page` is untouched (`rows_known` stays spans-only).
- `tests/eval_model_servers_data/spotting/*.txt`: 13 FX-SPOT replies, written as bytes from `spotting_answer` and `TWO_ROWS` (`two-rows`, `seven-tokens`, `bad-tokens`, `zero-area`, `blank-piece`, `only-blank`, `crlf`, `tilted`, `no-loc`, `blank`,
  `annotated`, `markers`, `begin-end`). `.gitattributes` (SL-01) already marks the folder `-text`, so CR and LF survive.
- `tests/reading_stages_fixtures.py`: `PIN_SPOTTING` (the `PIN_SPANS` pieces as a spotting reply), `PIN_REPLIES` spotting main and rescue, `parser_pin_cases` passes the frame for `("spans", "spotting")`. Additive.
- `tests/reading_stages_data/pins/spotting-parser/{main,rescue}.json`: new goldens (made with `write_pins` into a temp folder, then only the two new files copied in, so no other golden moved).
- `tests/stage_replay_data/fidelity/spotting/`: `good`, `good_scale_and_offset`, `planted_wrong_scale`, `planted_unusable_box`, `planted_parse_loses_a_piece`, `planted_split_row`. The counts were derived by hand from each planted defect; they matched on the first run.
- `tests/test_shared_page.py`: `:584` `name not in ("spans", "spotting")` and `:626-628` the `spotting` entry. Nothing else changed; every other existing test is untouched.
- `tests/test_spotting.py` (new): `sc14_*` (SC-14.1 – .12, SC-13.4 and SC-13.1 – .3 at parser level) and `sc15_parser_*` (SC-15.1 – .2, .4, .6 – .8, and also .3 and .5, which are cheap here).

## Decisions the plan or contract left open
- **Whitespace ends a run of tokens.** P2 step 4 says to split on "maximal runs of location tokens … with only whitespace between the tokens". With that, FX-SPOT `blank-piece` ("two-rows plus a piece whose text is `"  "`")
  placed after the last row merges its eight tokens with the row's into one run of sixteen, so the last `2.50` would be unusable and SC-14.6 ("page equals `two-rows`' page") would fail. `LOC_RUN` therefore takes
  only tokens that touch (`(?:LOC_VALUE)+`), as a model writes them and as `tokens()` does; any gap, even blank, ends the run. Nine, seven and `1001` still make one unusable piece. If the orchestrator wants the plan's
  literal rule, the alternative is to place `blank-piece`'s blank piece first in the reply; I did not do that.
- **`POSITIONED_FORMATS` lives in `format_parsers.py`**, not in `capture.py` as P6 says, because `measures.py` needs it now and cannot import `capture`. SL-09 can import it from there.
- **`blank-piece` is appended after the four pieces; `bad-tokens` is `two-rows` plus three pieces** (nine tokens, `1001`, `<|LOC_x|>`), so that a usable majority exists and "each kept on a row of its own" is visible in the rows.
  `seven-tokens` has `Tip` between the two rows, as the contract says.
- **The sent size in `test_spotting.py`** comes from a small `sent_size()` helper that writes the U-2 rule again (checked against the contract's table for five inputs), because `spotting_size` is SL-03's. The tests build the frame by hand
  as P3 says: `ImageFrame(Ws, Hs, (Wp/Ws, 0, 0, Hp/Hs, ox, oy))`. The receipt is `receipt_layouts.make("grocery", "clean", 0)` (760×1158, sent 1008×1540 after doubling).
- **Mutation check:** swapping the two axes of `unit` makes three `sc15_parser` tests fail; I restored it.

## Not done, by the plan's own split
- `HANDWRITING_FORMATS` and `layout_grading` edits (P6) belong to SL-09. `photo_page` keeps spans-only `rows_known`, so a spotting photo page reads `box_overlap` as not checked.
- SC-14.1's `READING_FORMATS["spotting"]` half is SL-03's (`vision.py` is not in this slice); the test accepts the entry's absence and asserts the value once it exists.
- `docs/evals.md` is SL-11's.

## Open issues
- The regression run takes about 8 minutes (`tests/test_reading_stages_unchanged.py`, `tests/test_stage_replay_measures.py`); it is not a hang.
- Pin goldens hold float products such as `40.199999999999996` (box × `frame.width / 1000`). They are IEEE-deterministic, so they are the same on every platform that runs CPython.
