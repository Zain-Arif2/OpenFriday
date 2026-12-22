# Known test issues from the Windows baseline comparison

The full non-live/non-cloud/non-hub suite was run on initial commit `6b870bf` and on `feature/openfriday` using Python 3.13 on Windows. To make the environments comparable, both runs used `uv sync --extra dev --extra server --extra speech` before pytest.

Command:

```powershell
uv run pytest tests/ -n auto -q -m "not live and not cloud and not hub"
```

The initial base sync without optional extras first produced 6 collection errors because FastAPI/Starlette were absent. Installing the documented extras above removed those collection errors. On the comparable runs, baseline had 137 failures, 9,894 passed, and 266 skipped; the branch had 137 failures, 9,963 passed, and 266 skipped. **136 failed test IDs were shared.** One baseline-only failure (`tests/learning/routing/test_complexity.py::TestScoreComplexity::test_repeated_opening_word_does_not_block_scoring[write]`) did not reproduce on the branch. One branch-only failure, the capability inventory test for the new `github_repos` and `task_tracker` tools, was fixed by adding their capability entries; verify with `uv run pytest tests/security/test_capabilities.py -q`.

## Shared failures grouped by likely cause

- **Native Rust extension not built (50 IDs):** storage, SQLite/memory, and Rust bridge dependent tests fail because the active environment has no built `openjarvis_rust`. The upstream test output explicitly reports this for memory storage. Building requires `rustc >= 1.88` and `uv run maturin develop -m rust/crates/openjarvis-python/Cargo.toml`.
- **Windows/POSIX behavior mismatch (60 IDs):** file permission mode-bit assertions, POSIX process-tree/signal tests, shell behavior, Windows ARM packaging assumptions, and related daemon identity checks are not compatible with this Windows run as written.
- **Other shared baseline failures needing individual diagnosis (26 IDs):** connector/calendar, deployment/package fixture, model conversion, and install cases also fail on both commits. The comparison proves they predate this fork work, but does not prove one common root cause.

## Shared failing test IDs

### Native Rust extension

- `tests/cli/test_ask_context.py::test_get_memory_backend_returns_backend_even_when_empty`
- `tests/cli/test_ask_context.py::test_get_memory_backend_returns_backend_with_docs`
- `tests/core/test_rust_bridge.py::TestGetRustModule::test_returns_rust_module`
- `tests/agents/test_loop_guard.py::TestLoopGuard::test_identical_calls_blocked`
- `tests/cli/test_memory_cmd.py::test_memory_index_file`
- `tests/cli/test_memory_cmd.py::test_memory_index_replaces_existing_source`
- `tests/cli/test_memory_cmd.py::test_memory_search_returns_results`
- `tests/cli/test_memory_cmd.py::test_memory_search_no_results`
- `tests/cli/test_memory_cmd.py::test_memory_stats_shows_count`
- `tests/integration/test_integration_extended.py::TestMemoryPipeline::test_sqlite_index_and_retrieve`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_exact_keyword_match[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_semantic_similarity[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_no_match_returns_empty_or_low[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_ranking_order[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_top_k_limiting[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_source_preserved[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_multiple_relevant_results[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_query_with_stopwords[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_fts5_keyword_matching`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_fts5_partial_match`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_score_nonzero_for_matches`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_empty_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_whitespace_only_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_single_word_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_retrieve_all_corpus_with_broad_query`
- `tests/memory/test_sqlite.py::test_creates_tables_on_init`
- `tests/memory/test_sqlite.py::test_store_returns_uuid`
- `tests/memory/test_sqlite.py::test_store_and_retrieve`
- `tests/memory/test_sqlite.py::test_retrieve_ranking_by_relevance`
- `tests/memory/test_sqlite.py::test_retrieve_top_k_limit`
- `tests/memory/test_sqlite.py::test_retrieve_no_results`
- `tests/memory/test_sqlite.py::test_retrieve_query_with_apostrophe`
- `tests/memory/test_sqlite.py::test_delete_existing`
- `tests/memory/test_sqlite.py::test_delete_nonexistent`
- `tests/memory/test_sqlite.py::test_clear`
- `tests/memory/test_sqlite.py::test_count`
- `tests/memory/test_sqlite.py::test_source_and_metadata_roundtrip`
- `tests/memory/test_sqlite.py::test_event_bus_integration_store`
- `tests/memory/test_sqlite.py::test_event_bus_integration_retrieve`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_and_retrieve[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_multiple_documents[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_retrieve_respects_top_k[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_delete_document[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_clear_all[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_metadata_roundtrip[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_empty_retrieve[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_returns_doc_id[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_duplicate_content[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_large_document[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteOptional::test_store_and_retrieve[hybrid]`

### Windows/POSIX behavior

- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[1]`
- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[1700000100.5]`
- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[2000000000]`
- `tests/cli/test_daemon_identity.py::test_recycled_pid_is_never_signaled`
- `tests/cli/test_daemon_identity.py::test_reboot_rejects_even_an_identical_pid_and_start_tick`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv0]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv1]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv2]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv3]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv4]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv5]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv6]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv7]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv8]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv9]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv10]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv0]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv1]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv2]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv3]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv4]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv5]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv6]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv7]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv8]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv9]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv10]`
- `tests/cli/test_daemon_identity.py::test_legacy_migration_rechecks_identity_after_reading_command`
- `tests/cli/test_daemon_identity.py::test_child_promotion_preserves_the_child_identity`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity0]`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity1]`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity2]`
- `tests/core/test_credentials.py::test_file_permissions`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_even_from_emulated_git_bash[True]`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_even_from_emulated_git_bash[False]`
- `tests/deployment/test_windows_arm64_desktop.py::test_rejects_arm64_archive_without_inference_runtime`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_without_unzip`
- `tests/deployment/test_windows_arm64_desktop.py::test_old_binary_only_cache_is_restaged`
- `tests/deployment/test_windows_arm64_desktop.py::test_explicit_x64_target_wins_over_arm_host`
- `tests/security/test_file_permissions.py::TestSecureMkdir::test_creates_directory_with_700`
- `tests/security/test_file_permissions.py::TestSecureMkdir::test_existing_directory_gets_permission_fix`
- `tests/security/test_file_permissions.py::TestSecureCreate::test_creates_file_with_600`
- `tests/security/test_file_permissions.py::TestSecureCreate::test_existing_file_gets_permission_fix`
- `tests/security/test_file_permissions.py::TestSecureCreate::test_creates_parent_directory_with_700`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_simple_echo`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_timeout_kills_process`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_working_dir`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_env_isolation`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_output_truncation`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_non_zero_exit_code`
- `tests/security/test_subprocess_sandbox.py::TestKillProcessTree::test_no_crash_on_nonexistent_pid`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_timeout_exceeded`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_timeout_stops_a_descendant_before_it_can_write`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_working_dir`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_env_clearing`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_env_passthrough`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_max_output_truncation`
- `tests/tools/test_shell_exec.py::TestSanitizedEnvWindowsKeys::test_windows_env_vars_reach_the_subprocess`
- `tests/tools/test_template_loader_security.py::test_shell_action_neutralizes_injection`
- `tests/tools/test_template_loader_security.py::test_shell_action_passes_values_as_single_argument`

### Other shared baseline failures

- `tests/channels/test_channel_contract.py::test_connect_no_credentials_no_crash[whatsapp_baileys]`
- `tests/connectors/test_apple_calendar.py::test_timezone_is_converted_before_display`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_outside_window_yields_distinct_occurrences`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_is_not_duplicated_by_same_start_occurrence`
- `tests/connectors/test_apple_calendar.py::test_recurring_occurrences_fall_back_to_occurrence_date_when_start_is_null`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_is_not_duplicated_when_occurrence_start_date_is_null`
- `tests/connectors/test_apple_calendar.py::test_recurring_occurrences_with_only_occurrence_date_column`
- `tests/connectors/test_apple_calendar.py::test_calendar_tools_are_registered_and_executable`
- `tests/deploy/test_render_blueprint.py::test_render_selects_cloud_engine_through_the_serve_cli`
- `tests/deploy/test_render_blueprint.py::test_docker_and_compose_command_overrides_remain_jarvis_subcommands`
- `tests/cli/test_model_convert.py::TestModelConvert::test_convert_gguf_shells_and_quantizes`
- `tests/cli/test_scan.py::TestRunQuick::test_run_quick_returns_subset`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[OK-0-Apple`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[Invalid`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[Invalid`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[required`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[temporary`
- `tests/deployment/test_desktop_release_publish.py::test_edge_without_certificate_only_schedules_macos_and_linux[refs/tags/v1.0.5.dev1471]`
- `tests/deployment/test_desktop_release_publish.py::test_edge_without_certificate_only_schedules_macos_and_linux[refs/heads/main]`
- `tests/deployment/test_desktop_release_publish.py::test_configured_releases_require_both_windows_targets[refs/tags/desktop-v1.0.6]`
- `tests/deployment/test_desktop_release_publish.py::test_configured_releases_require_both_windows_targets[refs/tags/v1.0.5.dev1471]`
- `tests/deployment/test_desktop_release_publish.py::test_stable_without_certificate_stops_before_cleanup`
- `tests/deployment/test_desktop_release_publish.py::test_download_aliases_copy_the_verified_versioned_files`
- `tests/deployment/test_packaging.py::test_quickstart_installs_web_search_dependencies`
- `tests/install/test_version_history.py::test_installer_clones_shallow_local_source_without_lazy_fetch_recursion[powershell-file-url]`
- `tests/deployment/test_packaging.py::test_sdist_omits_desktop_binaries_and_rebuilds_runtime_wheel`

