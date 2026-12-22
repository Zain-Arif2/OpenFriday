# Known test issues from the Windows baseline comparison

## Fresh `main` versus `feature/openfriday` run

Both worktrees used Python 3.13 on Windows and the same command, without pytest-xdist parallel workers:

```powershell
uv run pytest tests/ -q -m "not live and not cloud and not hub"
```

The detached baseline worktree was `main` at `6b870bf`; the branch was `feature/openfriday`. Optional `dev`, `server`, and `speech` dependencies were installed in both environments before running. The baseline result was **136 failed, 9,895 passed, 266 skipped, 33 deselected**. The branch result was **137 failed, 9,999 passed, 242 skipped, 33 deselected**. Neither comparable run had collection errors.

The saved failing-test sets contain **135 persistent shared failures** and **1 baseline-only failure**. The branch-only full-run failures passed when rerun with `uv run pytest --lf -q`: that rerun had 135 failures and 2 passes. Their IDs were not preserved separately in the captured output. The baseline-only ID is `tests/cli/test_daemon_cmd.py::test_subprocess_registers_actual_python_pid`.

An earlier run was reported as 148 failures and 6 collection errors before the optional server/dev dependencies were installed. That initial test-ID report is not available in this checkout, so those 148 IDs cannot be individually mapped to baseline. The fresh comparable runs above are the reproducible comparison; the 6 collection errors disappeared after installing the documented extras.

## Persistent shared failing test IDs

### `tests/agents/test_loop_guard.py`

- `tests/agents/test_loop_guard.py::TestLoopGuard::test_identical_calls_blocked`

### `tests/channels/test_channel_contract.py`

- `tests/channels/test_channel_contract.py::test_connect_no_credentials_no_crash[whatsapp_baileys]`

### `tests/cli/test_ask_context.py`

- `tests/cli/test_ask_context.py::test_get_memory_backend_returns_backend_even_when_empty`
- `tests/cli/test_ask_context.py::test_get_memory_backend_returns_backend_with_docs`

### `tests/cli/test_daemon_identity.py`

- `tests/cli/test_daemon_identity.py::test_child_promotion_preserves_the_child_identity`
- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[1700000100.5]`
- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[1]`
- `tests/cli/test_daemon_identity.py::test_clock_adjustment_does_not_discard_registered_daemon[2000000000]`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity0]`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity1]`
- `tests/cli/test_daemon_identity.py::test_corrupt_identity_uses_legacy_verification[identity2]`
- `tests/cli/test_daemon_identity.py::test_legacy_migration_rechecks_identity_after_reading_command`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv0]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv10]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv1]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv2]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv3]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv4]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv5]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv6]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv7]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv8]`
- `tests/cli/test_daemon_identity.py::test_legacy_unrelated_process_is_not_adopted_or_signaled[argv9]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv0]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv10]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv1]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv2]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv3]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv4]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv5]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv6]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv7]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv8]`
- `tests/cli/test_daemon_identity.py::test_live_legacy_daemon_is_migrated_without_wall_clock[argv9]`
- `tests/cli/test_daemon_identity.py::test_reboot_rejects_even_an_identical_pid_and_start_tick`
- `tests/cli/test_daemon_identity.py::test_recycled_pid_is_never_signaled`

### `tests/cli/test_memory_cmd.py`

- `tests/cli/test_memory_cmd.py::test_memory_index_file`
- `tests/cli/test_memory_cmd.py::test_memory_index_replaces_existing_source`
- `tests/cli/test_memory_cmd.py::test_memory_search_no_results`
- `tests/cli/test_memory_cmd.py::test_memory_search_returns_results`
- `tests/cli/test_memory_cmd.py::test_memory_stats_shows_count`

### `tests/cli/test_scan.py`

- `tests/cli/test_scan.py::TestRunQuick::test_run_quick_returns_subset`

### `tests/connectors/test_apple_calendar.py`

- `tests/connectors/test_apple_calendar.py::test_calendar_tools_are_registered_and_executable`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_is_not_duplicated_by_same_start_occurrence`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_is_not_duplicated_when_occurrence_start_date_is_null`
- `tests/connectors/test_apple_calendar.py::test_recurring_master_outside_window_yields_distinct_occurrences`
- `tests/connectors/test_apple_calendar.py::test_recurring_occurrences_fall_back_to_occurrence_date_when_start_is_null`
- `tests/connectors/test_apple_calendar.py::test_recurring_occurrences_with_only_occurrence_date_column`
- `tests/connectors/test_apple_calendar.py::test_timezone_is_converted_before_display`

### `tests/core/test_credentials.py`

- `tests/core/test_credentials.py::test_file_permissions`

### `tests/core/test_rust_bridge.py`

- `tests/core/test_rust_bridge.py::TestGetRustModule::test_returns_rust_module`

### `tests/deploy/test_render_blueprint.py`

- `tests/deploy/test_render_blueprint.py::test_docker_and_compose_command_overrides_remain_jarvis_subcommands`
- `tests/deploy/test_render_blueprint.py::test_render_selects_cloud_engine_through_the_serve_cli`

### `tests/deployment/test_desktop_notarization_preflight.py`

- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[Invalid credentials (401)-1-invalid credentials (HTTP 401)]`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[Invalid or inaccessible developer team ID-1-APPLE_ID is not a member of team APPLE_TEAM_ID]`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[OK-0-Apple notarization preflight OK]`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[required agreement-1-the team has no in-effect agreement]`
- `tests/deployment/test_desktop_notarization_preflight.py::test_preflight_handles_notarytool_exit_status[temporary network failure-1-failed after 3 attempts]`

### `tests/deployment/test_desktop_release_publish.py`

- `tests/deployment/test_desktop_release_publish.py::test_configured_releases_require_both_windows_targets[refs/tags/desktop-v1.0.6]`
- `tests/deployment/test_desktop_release_publish.py::test_configured_releases_require_both_windows_targets[refs/tags/v1.0.5.dev1471]`
- `tests/deployment/test_desktop_release_publish.py::test_download_aliases_copy_the_verified_versioned_files`
- `tests/deployment/test_desktop_release_publish.py::test_edge_without_certificate_only_schedules_macos_and_linux[refs/heads/main]`
- `tests/deployment/test_desktop_release_publish.py::test_edge_without_certificate_only_schedules_macos_and_linux[refs/tags/v1.0.5.dev1471]`
- `tests/deployment/test_desktop_release_publish.py::test_stable_without_certificate_stops_before_cleanup`

### `tests/deployment/test_packaging.py`

- `tests/deployment/test_packaging.py::test_quickstart_installs_web_search_dependencies`
- `tests/deployment/test_packaging.py::test_sdist_omits_desktop_binaries_and_rebuilds_runtime_wheel`

### `tests/deployment/test_windows_arm64_desktop.py`

- `tests/deployment/test_windows_arm64_desktop.py::test_explicit_x64_target_wins_over_arm_host`
- `tests/deployment/test_windows_arm64_desktop.py::test_old_binary_only_cache_is_restaged`
- `tests/deployment/test_windows_arm64_desktop.py::test_rejects_arm64_archive_without_inference_runtime`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_even_from_emulated_git_bash[False]`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_even_from_emulated_git_bash[True]`
- `tests/deployment/test_windows_arm64_desktop.py::test_stages_arm64_runtime_without_unzip`

### `tests/install/test_version_history.py`

- `tests/install/test_version_history.py::test_installer_clones_shallow_local_source_without_lazy_fetch_recursion[powershell-file-url]`

### `tests/integration/test_integration_extended.py`

- `tests/integration/test_integration_extended.py::TestMemoryPipeline::test_sqlite_index_and_retrieve`

### `tests/memory/test_retrieval_quality.py`

- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_exact_keyword_match[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_multiple_relevant_results[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_no_match_returns_empty_or_low[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_query_with_stopwords[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_ranking_order[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_semantic_similarity[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_source_preserved[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestRetrievalQuality::test_top_k_limiting[sqlite]`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_empty_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_fts5_keyword_matching`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_fts5_partial_match`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_retrieve_all_corpus_with_broad_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_score_nonzero_for_matches`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_single_word_query`
- `tests/memory/test_retrieval_quality.py::TestSQLiteRetrievalSpecifics::test_whitespace_only_query`

### `tests/memory/test_sqlite.py`

- `tests/memory/test_sqlite.py::test_clear`
- `tests/memory/test_sqlite.py::test_count`
- `tests/memory/test_sqlite.py::test_creates_tables_on_init`
- `tests/memory/test_sqlite.py::test_delete_existing`
- `tests/memory/test_sqlite.py::test_delete_nonexistent`
- `tests/memory/test_sqlite.py::test_event_bus_integration_retrieve`
- `tests/memory/test_sqlite.py::test_event_bus_integration_store`
- `tests/memory/test_sqlite.py::test_retrieve_no_results`
- `tests/memory/test_sqlite.py::test_retrieve_query_with_apostrophe`
- `tests/memory/test_sqlite.py::test_retrieve_ranking_by_relevance`
- `tests/memory/test_sqlite.py::test_retrieve_top_k_limit`
- `tests/memory/test_sqlite.py::test_source_and_metadata_roundtrip`
- `tests/memory/test_sqlite.py::test_store_and_retrieve`
- `tests/memory/test_sqlite.py::test_store_returns_uuid`

### `tests/memory/test_storage_suite.py`

- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_clear_all[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_delete_document[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_duplicate_content[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_empty_retrieve[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_large_document[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_metadata_roundtrip[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_retrieve_respects_top_k[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_and_retrieve[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_multiple_documents[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteCore::test_store_returns_doc_id[sqlite]`
- `tests/memory/test_storage_suite.py::TestStorageSuiteOptional::test_store_and_retrieve[hybrid]`

### `tests/security/test_file_permissions.py`

- `tests/security/test_file_permissions.py::TestSecureCreate::test_creates_file_with_600`
- `tests/security/test_file_permissions.py::TestSecureCreate::test_creates_parent_directory_with_700`
- `tests/security/test_file_permissions.py::TestSecureCreate::test_existing_file_gets_permission_fix`
- `tests/security/test_file_permissions.py::TestSecureMkdir::test_creates_directory_with_700`
- `tests/security/test_file_permissions.py::TestSecureMkdir::test_existing_directory_gets_permission_fix`

### `tests/security/test_subprocess_sandbox.py`

- `tests/security/test_subprocess_sandbox.py::TestKillProcessTree::test_no_crash_on_nonexistent_pid`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_env_isolation`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_non_zero_exit_code`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_output_truncation`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_simple_echo`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_timeout_kills_process`
- `tests/security/test_subprocess_sandbox.py::TestRunSandboxed::test_working_dir`

### `tests/tools/test_shell_exec.py`

- `tests/tools/test_shell_exec.py::TestSanitizedEnvWindowsKeys::test_windows_env_vars_reach_the_subprocess`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_env_clearing`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_env_passthrough`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_max_output_truncation`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_timeout_exceeded`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_timeout_stops_a_descendant_before_it_can_write`
- `tests/tools/test_shell_exec.py::TestShellExecTool::test_working_dir`

### `tests/tools/test_template_loader_security.py`

- `tests/tools/test_template_loader_security.py::test_shell_action_neutralizes_injection`
- `tests/tools/test_template_loader_security.py::test_shell_action_passes_values_as_single_argument`

## Main causes

- Native Rust extension-dependent memory and loop-guard tests fail in both worktrees because `openjarvis_rust` is not built in this Windows environment.
- POSIX permission-bit and process/shell behavior tests fail on Windows in both worktrees.
- Other shared failures cover connectors, packaging/deployment fixtures, model conversion, and install behavior. These are confirmed on both commits, but may have separate causes.
- Do not treat a baseline failure as proof that its behavior is correct; this comparison only shows it predates the OpenFriday changes.
