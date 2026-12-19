# Loop B verification

All six slices passed their independent checks. See progress.yaml for commands and counts.
The feature branch includes Loop A through SL-07 (ce87581a) via b5536e17.
Runs used isolated fixtures, Edge, and the Playwright distribution of Node 24.21.0 via HOME_MANAGER_NODE.
No private documents or evaluation corpus were used.

## Full runs

Both used `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q` and exited 1.

- b5536e17 — 8,492 passed, 85 failed, 23 errors, 125 skipped and one deselected.
  Reran the 101 distinct failing IDs against ce87581a. Of those, 53 also failed or errored there.
  After the migration fixture correction, all 48 others passed in an independent targeted run.
- 22e6d024 — 8,538 passed, 39 failed, 23 errors, 125 skipped and one deselected.
  The baseline subset reproduced 60 exact outcome and test ID pairs. Reran
  `RUN_BROWSER_TESTS=1 .venv/bin/python -m pytest -q tests/test_agent_instance_browser.py tests/test_search_v2_browser.py`
  on both trees. Each had seven passes, one failure and one teardown error. The offline screens
  teardown reproduced on both (SO_EXCLUSIVEADDRUSE). The Ask panel click timeout passed on both.
  These comparisons do not establish a green suite. No validation or release sign-off.

## Final failures and errors

The list below uses only test IDs and outcomes. A baseline match means the same outcome
was observed on ce87581a in a targeted run. No full baseline run was assumed.

- ERROR `tests/test_agent_instance.py::test_changes_from_one_test_are_gone_in_the_next` — baseline match
- ERROR `tests/test_agent_instance.py::test_pid_is_the_server` — baseline match
- ERROR `tests/test_agent_instance.py::test_reset_keeps_evidence` — baseline match
- ERROR `tests/test_agent_instance.py::test_reset_models` — baseline match
- ERROR `tests/test_agent_instance.py::test_reset_refuses_foreign_port` — baseline match
- ERROR `tests/test_agent_instance.py::test_reset_settles_before_manifest` — baseline match
- ERROR `tests/test_agent_instance.py::test_restored_instance_is_independent` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc01_reset_start_verify` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc06d_upload_read_by_the_lmstudio_double` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc07_lmstudio_down` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc10_stop_reset_start_returns_to_the_seed` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc12_and_start_warn_on_8765` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc13_broken_seed_step` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc17_port_in_use` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc18_restart_keeps_changes` — baseline match
- ERROR `tests/test_agent_instance.py::test_sc19_reset_while_running` — baseline match
- ERROR `tests/test_agent_instance.py::test_stale_pid_is_not_signalled` — baseline match
- ERROR `tests/test_agent_instance.py::test_start_reports_failed_serve` — baseline match
- ERROR `tests/test_agent_instance.py::test_stop_from_another_console` — baseline match
- ERROR `tests/test_agent_instance.py::test_verify_after_agent_change` — baseline match
- ERROR `tests/test_agent_instance.py::test_verify_fails_without_guards` — baseline match
- ERROR `tests/test_agent_instance.py::test_verify_incomplete_seed` — baseline match
- ERROR `tests/test_agent_instance_browser.py::test_sc05_offline_screens` — baseline match
- FAILED `tests/test_agent_findings.py::test_comment_in_field_escaped` — baseline match
- FAILED `tests/test_agent_findings.py::test_concurrent_findings` — baseline match
- FAILED `tests/test_agent_findings.py::test_finding_cli_smoke` — baseline match
- FAILED `tests/test_agent_findings.py::test_heading_in_field_escaped` — baseline match
- FAILED `tests/test_agent_findings.py::test_marker_outside_section_ignored` — baseline match
- FAILED `tests/test_agent_findings.py::test_sc09_recorded_once_and_seen_again` — baseline match
- FAILED `tests/test_agent_findings.py::test_seen_again_lands_in_its_entry` — baseline match
- FAILED `tests/test_agent_findings.py::test_seen_again_message` — baseline match
- FAILED `tests/test_agent_findings.py::test_text_after_section_kept` — baseline match
- FAILED `tests/test_agent_guards.py::test_hook_allows_passive_bind_lookup` — baseline match
- FAILED `tests/test_agent_guards.py::test_sc03_protected_paths_refused_at_every_input` — baseline match
- FAILED `tests/test_agent_guards.py::test_sc14_profile_and_restore_folders_refused` — baseline match
- FAILED `tests/test_agent_instance.py::test_pid_is_the_server` — baseline match
- FAILED `tests/test_agent_instance.py::test_reset_models` — baseline match
- FAILED `tests/test_agent_instance.py::test_sc10_stop_reset_start_returns_to_the_seed` — baseline match
- FAILED `tests/test_agent_instance.py::test_sc12_and_start_warn_on_8765` — baseline match
- FAILED `tests/test_agent_instance.py::test_start_reports_failed_serve` — baseline match
- FAILED `tests/test_agent_instance.py::test_stop_from_another_console` — baseline match
- FAILED `tests/test_agent_instance.py::test_verify_fails_without_guards` — baseline match
- FAILED `tests/test_agent_instance_browser.py::test_sc14_profile_and_restore_folders_refused_on_screen` — baseline match
- FAILED `tests/test_bill_engine_record.py::test_sc121_no_migration_is_added_by_this_feature` — baseline match
- FAILED `tests/test_bill_kinds_browser.py::test_sc48_a_rent_bills_page_its_lines_and_its_kind` — baseline match
- FAILED `tests/test_bills_ledger.py::test_bills_and_pay_stubs_on_transactions_and_the_document_page` — baseline match
- FAILED `tests/test_browser.py::test_real_browser_configures_scans_and_inspects_versions` — baseline match
- FAILED `tests/test_investment_engine_record.py::test_sc185_step3_the_one_new_migration_only_adds_one_nullable_column_and_every_existing_row_keeps_it_null` — baseline match
- FAILED `tests/test_planned_bugfixes_browser.py::test_idle_badge_read_filter_and_record_selected` — baseline match
- FAILED `tests/test_planned_bugfixes_browser.py::test_receipt_money_item_price_undo_and_pay_period` — baseline match
- FAILED `tests/test_reading_stages.py::test_sc02_a_photo_read_on_the_first_try_keeps_its_reply_and_a_record` — baseline match
- FAILED `tests/test_reading_stages.py::test_sc15_a_record_that_cannot_be_written_leaves_the_photo_reading_succeeded` — baseline match
- FAILED `tests/test_reading_stages.py::test_the_reading_stage_files_are_not_in_a_migration` — baseline match
- FAILED `tests/test_reading_stages_saved.py::test_sc09_7_no_migration_was_added` — baseline match
- FAILED `tests/test_reading_stages_static.py::test_ck_static_5_existing_tests_differ_from_the_base_only_where_the_plan_lists_them` — baseline match
- FAILED `tests/test_reading_stages_unchanged.py::test_pdf_record_of_the_sampled_generator_cases_equals_the_characterization[bill]` — baseline match
- FAILED `tests/test_reading_stages_unchanged.py::test_pdf_record_of_the_sampled_generator_cases_equals_the_characterization[receipt]` — baseline match
- FAILED `tests/test_records_v2_browser.py::test_records_v2_filters_strip_read_all_and_trash` — baseline match
- FAILED `tests/test_search_v2_browser.py::test_ask_is_a_column_beside_the_page` — passed on both reruns
- FAILED `tests/test_tax_family.py::test_the_family_computes_a_couples_joint_return` — baseline match
- FAILED `tests/test_taxes_v2_browser.py::test_taxes_v2_answers_explains_and_edits_the_year` — baseline match
- FAILED `tests/test_transactions_v2_browser.py::test_transactions_v2_filters_categorises_adds_and_imports` — baseline match
