# Validation of donate-raw-replies

**BLOCKED** at 0badaa3 on reorganize-packages. GPT-6.3 Astra (Codex), test sub-agent.

## Preflight

From the repo root, run `.venv/bin/python "$HOME/.agent-harness/environment.py" tests/environment.json`.
Expected the harness to confirm test storage isolation. Python exited 2 because
`/home/anirudh/.agent-harness/environment.py` was missing. See the [command output](validation-evidence/preflight.txt).

Step 2 of the requested validate-feature skill requires stopping when the file is missing.
The project manifest exists. No app, browser, model, CLI scenario or test suite ran.
No library or corpus was accessed. Persisted state and documentation remain unverified.
No feature defect was established. Restore the harness script and rerun preflight before validation.

## Scenario coverage

Every row is blocked by the same [preflight failure](validation-evidence/preflight.txt).

| Scenario | Scope | Result |
|---|---|---|
| SC-01 | an unredacted photo check carries its reply (journey) | Not exercised |
| SC-02 | redaction drops the reply, and removing the boxes brings it back | Not exercised |
| SC-03 | mixed PDF and text-only PDF | Not exercised |
| SC-04 | the rescue attempt is the one carried | Not exercised |
| SC-05 | all-or-nothing faults | Not exercised |
| SC-06 | zip-write failure leaves nothing behind | Not exercised |
| SC-07 | Donate page wording (browser) | Not exercised |
| SC-08 | consent form test (FR-08, FR-09) | Not exercised |
| SC-09 | pre-feature bundles and checks | Not exercised |
| SC-10 | intake refusals reject the whole bundle before writing | Not exercised |
| SC-11 | intake keeps replies with the case | Not exercised |
| SC-12 | withdrawal and drop | Not exercised |
| SC-13 | `--donated-readings` (journey) | Not exercised |
| SC-14 | forbidden combinations are refused before anything is written | Not exercised |
| SC-15 | shares, backups and family copies hold no reply bytes | Not exercised |
