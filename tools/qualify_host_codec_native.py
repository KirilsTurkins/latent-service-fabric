"""One source-bound ordinary native host codec programme; no guest engine build."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import tomllib
if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_observation import build_environment
from tools.build_process import BuildProcessError
from tools import host_codec_wasmtime as codec_wasmtime
from tools import result_owner_bytes as result_bytes
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity, inventory, source_identity
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, fresh, write_json

CONTROLS = (('original-host-memory',
  'latent-core',
  'host_memory',
  ('budget::descendants::tests::host_memory_resize_confirms_parent_peak_and_retains_terminal_child_capacity',
   'budget::host_memory::tests::actual_native_owner_keeps_capacity_after_terminal_report_and_settles_once',
   'budget::host_memory::tests::failed_pending_replacement_refunds_only_unallocated_capacity',
   'budget::host_memory::tests::growing_overlap_competes_before_allocation_and_shrink_keeps_peak',
   'budget::host_memory::tests::native_and_linear_memory_compete_before_allocation_and_failed_preparations_roll_back',
   'budget::host_memory::tests::native_envelope_refuses_unobserved_retirement_before_mutating_original_ledger',
   'budget::host_memory::tests::original_native_envelope_reuses_only_retired_storage_without_refunding_capacity',
   'budget::host_memory::tests::partial_confirmation_keeps_pending_capacity_without_inventing_allocated_peak',
   'budget::host_memory::tests::retired_memory_waits_for_the_last_physical_owner',
   'budget::host_memory::tests::session_memory_keeps_pending_confirmed_and_reserved_bytes_distinct',
   'budget::host_memory::tests::tenant_ledgers_follow_late_native_owners_and_recover_after_overflow')),
 ('result-owner',
  'latent-core',
  'result_payload',
  ('result_payload::tests::a_foreign_reservation_cannot_certify_the_original_budget',
   'result_payload::tests::accounted_payload_clone_and_transport_hold_the_same_bytes_and_charge',
   'result_payload::tests::legacy_constructor_preserves_capacity_and_comparison',
   'result_payload::tests::owner_allocation_refusal_releases_original_storage_and_charge')),
 ('result-wire',
  'latent-rpc',
  'result_messages',
  ('result_messages::tests::external_sliced_wire_backing_is_copied_before_capacity_validation',
   'result_messages::tests::original_generated_results_cross_encode_defaults_and_all_fields',
   'result_messages::tests::original_generated_results_repeated_singular_unknown_and_malformed_fields',
   'result_messages::tests::result_message_local_clones_capacity_clear_and_transport_keep_original_owner')),
 ('result-capacity',
  'latent-rpc',
  'result_payload_capacity',
  ('phase4::bounds::result_capacity_tests::result_payload_capacity_is_checked_without_trusting_only_length',)),
 ('actual-host-codec',
  'latent-wasmtime',
  'values::tests::host_memory::',
  ('values::tests::host_memory::byte_list_books_exact_memory_before_growing_and_refunds_on_refusal',
   'values::tests::host_memory::byte_lists_preserve_limits_across_partial_chunks_and_reject_bad_elements',
   'values::tests::host_memory::byte_replies_preserve_decimal_spelling_and_exact_limits',
   'values::tests::host_memory::byte_reply_rejects_mismatched_values_after_growth',
   'values::tests::host_memory::host_codec_actual_malformed_string_lift_keeps_the_original_envelope',
   'values::tests::host_memory::host_codec_actual_pending_call_cancellation_keeps_envelope_until_native_drop',
   'values::tests::host_memory::host_codec_encoder_refuses_original_memory_without_losing_live_values',
   'values::tests::host_memory::host_codec_failed_and_abandoned_lifts_keep_conservative_capacity_attribution',
   'values::tests::host_memory::host_codec_input_uses_original_memory_and_drops_values_before_refund',
   'values::tests::host_memory::host_codec_original_refusal_cannot_retry_the_legacy_allocator',
   'values::tests::host_memory::host_codec_rejection_oracle_preserves_original_typed_error_precedence',
   'values::tests::host_memory::host_codec_scalar_and_numeric_stack_formatting_keep_original_bytes_and_small_peak',
   'values::tests::host_memory::host_codec_tiny_dynamic_string_and_declared_result_preserve_normal_64mib_profile')),
 ('actual-dynamic-allocation-hook',
  'latent-wasmtime',
  'values::tests::dynamic_memory::',
  ('values::tests::dynamic_memory::actual_dynamic_declared_tiny_result_fits_original_one_mib_without_maximum_escrow',
   'values::tests::dynamic_memory::actual_lift_refusal_retains_original_memory_bytes_error_and_does_not_allocate_string',
   'values::tests::dynamic_memory::actual_nested_names_flags_and_variant_box_hold_original_memory_until_values_die',
   'values::tests::dynamic_memory::actual_parameter_copy_refunds_and_cancelled_post_return_cannot_credit_a_new_result',
   'values::tests::dynamic_memory::actual_partial_failed_lift_reports_only_allocated_tree_and_retires_after_native_unwind',
   'values::tests::dynamic_memory::actual_utf8_utf16_latin1_prepass_preserves_exact_original_fuel_and_capacity',
   'values::tests::dynamic_memory::byte_list_refuses_exhausted_fuel_or_memory_and_refunds_the_parameter_copy',
   'values::tests::dynamic_memory::dynamic_byte_lists_match_ordinary_lift_fuel_and_release_all_charges')),
 ('raw-input-lifetime',
  'latent-wasmtime',
  'backend::input::tests::',
  ('backend::input::tests::actual_owned_field_is_destroyed_before_its_raw_guard_refunds',
   'backend::input::tests::completion_abandonment_and_poll_unwind_retire_after_actual_future_destruction',
   'backend::input::tests::error_before_guest_dispatch_releases_input_without_inventing_guest_start',
   'backend::input::tests::raw_input_admits_actual_spare_capacity_until_storage_destruction_and_refunds_refusal')),
 ('result-lifetime',
  'latent-wasmtime',
  'backend::result_lifetime_tests::',
  ('backend::result_lifetime_tests::native_errors_release_while_the_actual_cleanup_helper_still_owns_runtime_and_permit',
   'backend::result_lifetime_tests::successful_classification_and_unwind_keep_the_same_final_drop_order')),
 ('original-accounting',
  'latent-wasmtime',
  'host::accounting::tests::',
  ('host::accounting::tests::deadlines::legacy_precise_token_is_validated_without_extending_its_unix_projection',
   'host::accounting::tests::deadlines::relative_ceiling_after_a_wall_jump_preserves_the_managers_grant_projection',
   'host::accounting::tests::deadlines::shared_ledger_keeps_submillisecond_deadline_without_a_second_deadline_token',
   'host::accounting::tests::deadlines::token_only_deadline_survives_a_forward_wall_jump',
   'host::accounting::tests::diagnostic::execution_hook_records_the_precise_deadline_and_the_actual_expiry_check_sample',
   'host::accounting::tests::failed_growth_does_not_charge_a_provisional_memory_peak',
   'host::accounting::tests::fallback_is_one_local_ledger_per_invocation_and_uses_one_sample',
   'host::accounting::tests::invalid_owners_grants_and_runtime_counter_increases_fail_closed',
   'host::accounting::tests::legacy_deadline_token_is_used_without_renewing_its_relative_grant',
   'host::accounting::tests::log_reservations_refund_and_terminal_reports_cannot_overwrite_host_charges',
   'host::accounting::tests::original_clock_sample_and_tighter_request_deadline_survive_wall_adjustment',
   'host::accounting::tests::phase3_managed_execution_keeps_original_ledger_and_rejects_unmanaged_opt_in',
   'host::accounting::tests::runtime_observation::competing_fuel_charge_cannot_publish_the_failed_observations_memory_peak',
   'host::accounting::tests::runtime_observation::concurrent_child_admission_requires_native_fuel_reconciliation_before_next_host_call',
   'host::accounting::tests::runtime_observation::finalized_ledger_cannot_advance_either_local_watermark_even_for_zero_fuel',
   'host::accounting::tests::runtime_observation::invalid_native_observations_leave_both_watermarks_and_ledger_unchanged',
   'host::accounting::tests::runtime_observation::native_fuel_adjustments_do_not_double_charge_child_work_or_refunds',
   'host::accounting::tests::runtime_observation::repeated_lower_memory_observations_keep_the_confirmed_peak_and_log_reservation',
   'host::accounting::tests::shares_the_original_ledger_and_charges_only_new_fuel_deltas',
   'host::accounting::tests::stricter_cancellation_monotonic_deadline_is_retained_with_a_supplied_ledger')),
 ('child-capacity',
  'latent-node',
  'result_transfer_counts_unused_capacity_and_bounds_metadata_traversal',
  ('activation_manager::local_service::result::tests::result_transfer_counts_unused_capacity_and_bounds_metadata_traversal',)),
 ('c-public-async-type',
  'latent-component-threading',
  'c_public_lift_requires_declared_async_type_with_original_sync_core_abi',
  ('component::c::tests::c_public_lift_requires_declared_async_type_with_original_sync_core_abi',)),
 ('c-public-sync-abi',
  'latent-component-threading',
  'c_declared_async_effect_does_not_enable_callback_or_async_core_abi',
  ('component::c::tests::c_declared_async_effect_does_not_enable_callback_or_async_core_abi',)),
 ('journal-result-retirement',
  'latent-node',
  'bounded_journal_copy_preserves_declared_error_and_retires_child_only_after_last_source_drop',
  ('journal::tests::accounted_declared_result::bounded_journal_copy_preserves_declared_error_and_retires_child_only_after_last_source_drop',)),
 ('ordinary-backend',
  'latent-wasmtime',
  'ordinary_backend_codec_reports_original_peak_and_result_outlives_store_cleanup',
  ('backend::readiness::tests::invocation::ordinary_backend_codec_reports_original_peak_and_result_outlives_store_cleanup',)),
 ('actual-native-table-owner',
  'latent-wasmtime',
  'host::native_table_tests::',
  ('host::native_table_tests::actual_typescript_fixed_tables_debit_original_memory_and_outlive_limiter_destruction',
   'host::native_table_tests::actual_table_refusal_keeps_exact_original_memory_error_and_no_retained_owner',
   'host::native_table_tests::actual_dynamic_table_growth_pays_exact_old_new_overlap_and_keeps_function_cells',
   'host::native_table_tests::actual_dynamic_table_refused_replacement_keeps_original_cells_capacity_and_owner',
   'host::native_table_tests::actual_tiny_and_zero_tables_do_not_reserve_declared_maximum_capacity',
   'host::native_table_tests::actual_preceding_linear_allocation_is_confirmed_before_table_memory_admission',
   'host::native_table_tests::actual_original_element_and_table_count_caps_still_refuse_without_extra_owners',
   'host::native_table_tests::actual_pooled_table_slot_keeps_owner_through_user_data_then_real_flush',
   'host::native_table_tests::actual_batched_pool_table_keeps_original_owner_until_decommit_queue_destruction')),
 ('actual-native-store-owner',
 'latent-wasmtime',
 'host::native_store_tests::',
 ('host::native_store_tests::actual_store_box_refusal_preserves_original_error_and_exactly_once_data_drop',
  'host::native_store_tests::actual_dummy_instance_refusal_rolls_back_box_map_factory_and_user_data',
  'host::native_store_tests::actual_store_core_and_component_owners_outlive_user_data_until_physical_cleanup',
  'host::native_store_tests::actual_into_data_frees_inner_and_factory_before_returning_once_owned_data',
  'host::native_store_tests::actual_user_data_unwind_cannot_refund_the_still_allocated_store',
  'host::native_store_tests::actual_instance_map_overlap_refusal_preserves_prior_instance_and_fresh_reuse',
  'host::native_store_tests::actual_passive_segment_backing_remains_owned_until_guest_elem_drop',
  'host::native_store_tests::actual_tiny_component_still_fits_original_one_mib_and_one_billion_fuel',
  'host::native_store_tests::actual_cancelled_lift_preserves_store_owners_and_cannot_credit_another_live_store',
  'host::native_store_tests::actual_factory_arc_layout_includes_overalignment_and_both_pinned_counters')),
 ('closed-guest-trap-diagnostics',
 'latent-wasmtime',
 'containment::tests::backend_trap_labels_match_the_public_closed_classification',
 ('containment::tests::backend_trap_labels_match_the_public_closed_classification',)) ,
 ('actual-native-registry-owner',
 'latent-wasmtime',
 'host::native_registry_tests::',
 ('host::native_registry_tests::actual_registry_all_four_preparation_refusals_preserve_prior_modules_and_fresh_retry',
  'host::native_registry_tests::actual_registry_duplicate_module_has_no_new_registry_backing',
  'host::native_registry_tests::actual_registry_foreign_engine_refusal_precedes_all_registry_admission',
  'host::native_registry_tests::actual_registry_component_sparse_module_indices_preserve_both_original_results')),
 ('actual-native-funcrefs-owner',
 'latent-wasmtime',
 'host::native_func_refs_tests::',
 ('host::native_func_refs_tests::actual_funcrefs_growth_preserves_old_guest_calls_at_original_memory_and_fuel_limits',
  'host::native_func_refs_tests::actual_funcrefs_all_four_staged_refusals_preserve_roots_fill_and_original_error',
  'host::native_func_refs_tests::actual_funcrefs_shared_linker_root_survives_linker_drop_until_store_destruction',
  'host::native_func_refs_tests::actual_funcrefs_instance_pre_pair_refusal_preserves_prior_instance_and_retry',
  'host::native_func_refs_tests::actual_funcrefs_default_lookup_preserves_original_admission_error')),
 ('c-ready-handoff',
 'latent-component-threading',
 'c_ready_handoff_',
 ('component::c::tests::c_ready_handoff_canonical_requires_ready_aware_promote',
  'component::c::tests::c_ready_handoff_final_graph_refuses_resume_or_mismatched_target')),
 ('resource-substitutions',
  'latent-wasmtime',
  'host::native_resource_types_tests::',
  ('host::native_resource_types_tests::actual_resource_types_pre_and_function_metadata_outlive_store_and_factory', 'host::native_resource_types_tests::actual_resource_types_both_admission_refusals_preserve_prior_instance_and_retry', 'host::native_resource_types_tests::actual_resource_types_independent_stores_cannot_refund_live_foreign_metadata', 'host::native_resource_types_tests::actual_resource_types_concurrent_metadata_clones_release_original_owner_once', 'host::native_resource_types_tests::actual_resource_types_zero_resource_tiny_call_keeps_original_one_mib_and_billion_fuel')),
 ('actual-linear-allocation-notifications',
 'latent-wasmtime',
 'host::native_linear_memory_tests::',
 ('host::native_linear_memory_tests::actual_linear_memory_is_confirmed_before_subsequent_native_instance_allocations',
  'host::native_linear_memory_tests::actual_linear_creator_failure_rolls_back_without_confirming_unallocated_pages',
  'host::native_linear_memory_tests::actual_linear_growth_confirms_success_and_failed_growth_preserves_prior_peak')),
 ('native-thread-audit-codec',
 'latent-audit',
 'native_thread_audit_',
 ('durable::tests::capability::native_thread_audit_encodes_exact_grant_and_host_completion_without_changing_default_abi',
  'durable::tests::capability::native_thread_audit_refuses_other_versions_operations_and_resource_classes',
  'durable::tests::capability::native_thread_audit_retains_identity_outcome_and_redaction_boundaries')),
 ('retained-activation-context',
 'latent-wasmtime',
 'host::owned_context::tests::',
 ('host::owned_context::tests::web_asset_identity_comes_from_the_prepared_revision_not_caller_metadata',
  'host::owned_context::tests::unselected_or_mismatched_execution_cannot_spoof_the_reserved_web_identity',
  'host::owned_context::tests::web_identity_map_entry_is_charged_before_context_ownership_transfer',
  'host::owned_context::tests::validated_context_moves_every_field_and_ordinary_backing_buffer',
  'host::owned_context::tests::capacity_threshold_is_inclusive_and_excess_has_a_hard_postcondition',
  'host::owned_context::tests::spare_capacity_does_not_change_the_existing_logical_admission_boundary',
  'host::owned_context::tests::excessive_values_keep_map_nodes_and_ordinary_keys_in_place',
  'host::owned_context::tests::excessive_keys_rebuild_only_their_map_and_preserve_values_and_order',
  'host::owned_context::tests::retained_context_uses_original_memory_until_drop_and_rolls_back_refused_admission',
  'host::owned_context::tests::retained_context_bound_excludes_discarded_scaffolding_and_caller_web_identity',
  'host::owned_context::tests::retained_context_keeps_legacy_profile_unaccounted_and_arithmetic_checked')),
 ('actual-host-future-owner',
 'latent-wasmtime',
 'host::native_host_future_tests::',
 ('host::native_host_future_tests::actual_host_future_typed_and_dynamic_boxes_retain_original_memory_while_pending',
  'host::native_host_future_tests::actual_host_future_refusal_preserves_original_error_and_fresh_budget_reuse',
  'host::native_host_future_tests::actual_host_future_cancellation_cannot_credit_another_live_store',
  'host::native_host_future_tests::actual_host_future_callback_error_is_unchanged_and_its_box_retires',
  'host::native_host_future_tests::actual_host_future_legacy_unaccounted_embedding_keeps_original_scalar_result',
  'host::native_host_future_tests::actual_accessor_spawn_outer_box_refuses_before_run_and_retires_after_pending',
  'host::native_host_future_tests::actual_inline_host_future_refuses_on_original_budget_before_dispatch_and_reuses_it',
  'host::native_host_future_tests::actual_sync_lower_result_box_refuses_before_poll_and_fresh_budget_reuses')),
 ('c-canonical-wait-routes',
 'latent-component-threading',
 'c_wait_',
 ('component::c::tests::c_wait_canonical_functions_keep_suspend_and_deferred_resume_distinct',
  'component::c::tests::c_wait_final_graph_requires_the_exact_canonical_wake_target')),
 ('actual-owned-context-reply',
 'latent-wasmtime',
 'host::native_context_reply_tests::',
 ('host::native_context_reply_tests::actual_context_reply_six_shapes_and_scalars_fit_original_one_mib_and_billion_fuel',
  'host::native_context_reply_tests::actual_context_reply_original_refusal_keeps_exact_error_and_fresh_same_grant',
  'host::native_context_reply_tests::actual_context_reply_pending_lower_cancellation_cannot_credit_another_store',
  'host::native_context_reply_tests::actual_context_reply_guest_realloc_error_is_unchanged_and_owner_retires',
  'host::native_context_reply_tests::actual_context_reply_empty_selection_and_phase1_keep_lazy_legacy_behavior')),
 ('cli-native-thread-audit-projection',
 'latent',
 'native_thread_audit_projection_',
 ('management::phase2::projection::audit::capability::tests::native_thread_audit_projection_preserves_exact_v6_facts_without_default_authority',
  'management::phase2::projection::audit::capability::tests::native_thread_audit_projection_refuses_foreign_versions_classes_operations_and_outcomes')),
 ('actual-retained-capability-directory',
 'latent-wasmtime',
 'host::capabilities::retained::tests::',
 ('host::capabilities::retained::tests::retained_capability_directory_growth_pays_exact_old_new_overlap_and_unused_capacity',
  'host::capabilities::retained::tests::retained_capability_directory_refusal_keeps_original_error_contents_and_fresh_grant',
  'host::capabilities::retained::tests::retained_capability_directory_elements_die_before_refund_even_during_unwind',
  'host::capabilities::retained::tests::retained_capability_all_three_real_directories_bind_original_budget_across_replacement',
  'host::capabilities::retained::tests::retained_capability_empty_zst_and_phase1_paths_preserve_lazy_behavior')),
 ('actual-streaming-table-shared-owner',
 'latent-wasmtime',
 'host::streaming_http::table::',
 ('host::streaming_http::table::tests::foreign_wrong_kind_stale_and_busy_handles_fail_closed',
  'host::streaming_http::table::tests::finite_table_drops_actual_resources_even_with_busy_entries',
  'host::streaming_http::table::tests::late_guard_cannot_erase_a_published_borrowed_or_reused_slot',
  'host::streaming_http::table::tests::cancelled_opening_upload_reaps_actual_transport_then_reuses_reserved_slot',
  'host::streaming_http::table::tests::cancelled_pending_read_reaps_actual_transport_then_reuses_unreturned_chunk_slot',
  'host::streaming_http::table::tests::native_streaming_http_pending_reservation_outlives_table_without_cross_budget_credit',
  'host::streaming_http::table::tests::abort_upload_busy_and_missing_rows_keep_original_semantics',
  'host::streaming_http::table::tests::abort_upload_drops_original_after_store_access',
  'host::streaming_http::table::tests::finish_completion_refusals_drop_body_after_store_access',
  'host::streaming_http::table::tests::open_completion_checkpoint_refusal_drops_upload_after_store_access',
  'host::streaming_http::table::tests::upload_take_clock_panic_drops_original_after_store_access',
  'host::streaming_http::table::tests::write_completion_checkpoint_refusal_drops_upload_after_store_access',
  'host::streaming_http::table::tests::write_completion_stale_row_drops_upload_after_store_access',
  'host::streaming_http::table::shared::tests::native_streaming_shared_arc_clones_hold_original_backing_and_phase1_stays_unbound',
  'host::streaming_http::table::shared::tests::native_streaming_shared_arc_refusal_preserves_exact_budget_and_fresh_same_grant',
  'host::streaming_http::table::shared::tests::native_streaming_shared_arc_concurrent_last_clones_drop_payload_once_before_refund',
  'host::streaming_http::table::shared::tests::native_streaming_shared_arc_payload_unwind_still_retires_its_original_owner')),
 ('actual-blob-table-owner',
 'latent-wasmtime',
 'blob_table_native_backing_',
 ('host::blob::table::tests::blob_table_native_backing_retains_unused_slots_and_actual_values_until_drop',)),
 ('original-session-table-native-owner',
 'latent-capabilities',
 'resource_table_native_backing_',
 ('broker::tests::resource_table_memory::resource_table_native_backing_original_ledger_and_phase1_are_distinct_from_metadata',
  'broker::tests::resource_table_memory::resource_table_native_backing_refusal_preserves_live_owners_and_closed_session_fence')),
 ('actual-runtime-timer-strong-weak-owner',
 'latent-core',
 'activation_runtime::',
 ('activation_runtime::owner_refusal::tests::disabled_zero_and_invalid_counts_do_not_consume_refusal_allowance',
  'activation_runtime::owner_refusal::tests::exact_closed_bucket_records_are_bounded_and_process_capped',
  'activation_runtime::owner_refusal::tests::failed_witness_write_does_not_escape_or_change_original_counts',
  'activation_runtime::shared::tests::concurrent_last_strong_and_last_weak_refund_exactly_once',
  'activation_runtime::shared::tests::concurrent_last_strong_and_weak_drop_keep_both_headers_paid',
  'activation_runtime::shared::tests::payload_unwind_still_retires_both_headers_before_refund',
  'activation_runtime::shared::tests::preparation_prepays_both_padded_headers_and_rolls_back_without_observation',
  'activation_runtime::tests::actual_native_reservation_refusal_keeps_original_budget_and_does_not_guess_other_dimensions',
  'activation_runtime::tests::actual_owner_refusals_name_only_the_original_bucket_without_refunding_live_owners',
  'activation_runtime::tests::cancelled_tentative_child_admission_rolls_back_only_its_own_slot',
  'activation_runtime::tests::close_allows_bounded_live_continuations_and_rejects_independent_work',
  'activation_runtime::tests::continuations_require_live_original_generation_before_any_admission',
  'activation_runtime::tests::foreign_store_token_and_opaque_sleeping_work_cannot_establish_quiescence',
  'activation_runtime::tests::lazy_path_allocates_no_records_and_accepted_owners_share_finite_limits',
  'activation_runtime::tests::nested_first_use_honors_the_lazy_root_and_only_funds_reachable_records',
  'activation_runtime::tests::nested_owners_share_every_bucket_until_physical_settlement',
  'activation_runtime::tests::readiness_weak_headers_remain_paid_without_retaining_runtime_payload',
  'activation_runtime::tests::recurring_timer_coalesces_storms_and_cancelled_waits_keep_physical_ownership',
  'activation_runtime::tests::runtime_header_refusal_precedes_generation_and_keeps_original_ledger',
  'activation_runtime::tests::task_support_admission_checks_original_kind_and_liveness_under_the_same_lock',
  'activation_runtime::tests::timer_header_refusal_precedes_admission_and_waiter_retains_actual_backing',
  'activation_runtime::tests::simultaneous_descendant_admissions_cannot_both_claim_the_last_slot',
  'activation_runtime::tests::waking_a_parked_thread_leaves_runnable_sibling_and_fences_reused_slots',
  'activation_runtime::tests::accepted_work_may_park_and_wake_during_closing_and_draining',
  'activation_runtime::tests::immediate_ready_wake_on_running_task_preserves_sibling_and_runtime_phase',
  'activation_runtime::tests::immediate_ready_wake_refuses_ancestor_stop_after_its_live_check',
  'activation_runtime::tests::immediate_ready_wake_refuses_cancellation_at_tentative_publication',
  'activation_runtime::tests::immediate_ready_wake_refuses_deadline_after_initial_live_check',
  'activation_runtime::tests::immediate_wait_settlement_alone_is_not_a_terminal_readiness_fence',
  'activation_runtime::tests::ancestor_accounting_lock_does_not_block_prepaid_owner_publication',
  'activation_runtime::tests::ancestor_closure_after_owner_commit_keeps_original_capacity',
  'activation_runtime::tests::ancestor_closure_before_owner_park_wake_commit_refuses_publication',
  'activation_runtime::tests::ancestor_stop_after_the_live_check_fences_admission_park_and_wake',
  'activation_runtime::tests::ancestor_terminal_wakes_child_waiters_without_a_new_child_callback',
  'activation_runtime::tests::commit_authority_probe_does_not_lock_runtime_or_budget_again',
  'activation_runtime::tests::commit_ledger_probe_does_not_call_a_locked_external_probe',
  'activation_runtime::tests::deadline_expiring_after_the_live_check_does_not_admit_owners',
  'activation_runtime::tests::deadline_expiring_after_the_live_check_fences_park_and_wake',
  'activation_runtime::tests::external_probe_cancellation_is_not_a_ledger_terminal_signal',
  'activation_runtime::tests::elapsed_plain_timer_requires_a_live_timer_owner_and_preserves_drain',
  'activation_runtime::tests::elapsed_plain_timer_orders_original_and_ancestor_cancellation_with_commit',
  'activation_runtime::tests::elapsed_plain_timer_finalization_orders_before_or_after_commit',
  'activation_runtime::tests::finalization_during_admission_refuses_without_releasing_allocated_slab',
  'activation_runtime::tests::original_cancellation_after_the_live_check_does_not_admit_owners',
  'activation_runtime::tests::park_phase_accounts_for_tasks_and_non_task_owners',
  'activation_runtime::tests::park_refuses_when_cancel_wins_after_the_live_check',
  'activation_runtime::tests::record_backing_and_bookkeeping_are_reserved_before_owner_admission',
  'activation_runtime::tests::same_ledger_cancellation_after_owner_commit_keeps_owner_charged',
  'activation_runtime::tests::same_ledger_cancellation_after_park_and_wake_commit_keeps_owner',
  'activation_runtime::tests::same_ledger_cancellation_before_owner_write_refuses_publication',
  'activation_runtime::tests::same_ledger_cancellation_restores_hidden_park_and_wake',
  'activation_runtime::tests::same_ledger_cancellation_rolls_back_hidden_owner_write',
  'activation_runtime::tests::same_ledger_closure_after_readiness_check_refuses_park_and_wake',
  'activation_runtime::tests::same_ledger_finalization_before_owner_commit_refuses_publication',
  'activation_runtime::tests::same_ledger_finalization_waits_for_owner_publication',
  'activation_runtime::tests::same_ledger_finalization_waits_for_tentative_park_and_wake',
  'activation_runtime::tests::snapshots_count_distinct_parked_tasks_and_managed_workers_through_settlement',
  'activation_runtime::tests::stale_continuation_keeps_its_error_when_original_budget_is_cancelled_after_check',
  'activation_runtime::tests::stale_wake_is_still_counted_when_owner_settles_before_cancellation',
  'activation_runtime::tests::timer_next_refusal_then_cancellation_preserves_original_wait_custody',
  'activation_runtime::tests::timer_next_refuses_when_the_original_c_wait_uses_the_last_wait_slot',
  'activation_runtime::tests::wake_refuses_when_cancel_wins_after_the_live_check',
  'activation_runtime::timer::tests::admitted_timer_can_complete_while_closing_and_draining',
  'activation_runtime::timer::tests::ancestor_closure_before_timer_commit_refuses_readiness',
  'activation_runtime::timer::tests::ancestor_stop_after_the_live_check_refuses_timer_readiness',
  'activation_runtime::timer::tests::cancelled_runtime_does_not_complete_or_advance_an_admitted_timer',
  'activation_runtime::timer::tests::close_notifies_only_the_current_wait_without_releasing_owners',
  'activation_runtime::timer::tests::closed_timer_keeps_its_error_when_original_budget_is_cancelled_after_check',
  'activation_runtime::timer::tests::closed_timer_retains_its_existing_error_when_close_and_cancel_win',
  'activation_runtime::timer::tests::deadline_after_the_last_probe_can_precede_timer_publication',
  'activation_runtime::timer::tests::deadline_expiring_after_the_live_check_does_not_commit_timer_readiness',
  'activation_runtime::timer::tests::finalized_budget_after_the_live_check_refuses_timer_readiness',
  'activation_runtime::timer::tests::original_cancellation_after_the_live_check_does_not_commit_timer_readiness',
  'activation_runtime::timer::tests::same_ledger_cancellation_after_timer_commit_keeps_readiness_charged',
  'activation_runtime::timer::tests::same_ledger_cancellation_before_timer_write_refuses_readiness',
  'activation_runtime::timer::tests::same_ledger_cancellation_rolls_back_hidden_timer_write',
  'activation_runtime::timer::tests::same_ledger_finalization_before_timer_publication_refuses_readiness',
  'activation_runtime::timer::tests::same_ledger_finalization_waits_for_timer_publication')),
 ('original-session-native-owner',
  'latent-capabilities',
  'broker::tests::session_native_memory::',
  ('broker::tests::session_native_memory::original_session_native_owned_payloads_and_both_headers_share_exact_profile_budget',
   'broker::tests::session_native_memory::original_session_native_refusal_rolls_back_unallocated_preparations_and_admission',
   'broker::tests::session_native_memory::original_session_native_observer_and_reused_registry_never_credit_a_fresh_budget',
   'broker::tests::session_native_memory::original_session_native_real_provider_call_keeps_closed_session_backing_until_drop',
   'broker::tests::session_native_memory::original_session_native_real_provider_result_keeps_original_owner_after_scope_close',
   'broker::tests::session_native_memory::original_session_native_concurrent_final_core_drops_retire_the_real_registry_weak_graph',
   'broker::tests::session_native_memory::dispatched_authority_remains_current_during_an_unrelated_handle_lookup_and_stops_on_close',
   'broker::tests::session_native_memory::registration_contention_precedes_session_allocation_and_only_one_session_can_open',
   'broker::tests::session_native_memory::post_store_registry_retirement_releases_original_child_capacity_without_a_new_session')),
 ('original-session-optional-shared-owner',
  'latent-capabilities',
  'broker::session::shared::tests::',
  ('broker::session::shared::tests::original_session_native_optional_billing_and_unwind_keep_actual_weak_storage_paid',)),
 ('c-canonical-private-system-stack',
  'latent-component-threading',
  'c_abi::tests::c_system_stack_',
  ('c_abi::tests::c_system_stack_disjoint_reservation_and_zero_context_realloc_scope',
   'c_abi::tests::c_system_stack_rejects_aliases_and_live_realloc_tls')),
 ('actual-native-only-cumulative-retirement',
  'latent-core',
  'budget::descendants::native_retirement_tests::',
  ('budget::descendants::native_retirement_tests::native_only_owner_settles_actual_work_without_refunding_physical_child_capacity',
   'budget::descendants::native_retirement_tests::ordinary_retained_accounting_owner_still_holds_the_whole_accepted_grant',
   'budget::descendants::native_retirement_tests::missing_or_invalid_completion_remains_conservative_with_native_only_owners',
   'budget::descendants::native_retirement_tests::transitive_native_ancestry_never_pins_an_ordinary_ancestor_cumulative_grant',
   'budget::descendants::native_retirement_tests::concurrent_last_ordinary_and_physical_owners_settle_each_original_counter_once')),
 ('original-handle-owned-text',
  'latent-capabilities',
  'broker::session::native_handle::tests::',
  ('broker::session::native_handle::tests::original_handle_native_all_shipping_owned_text_shapes_include_nested_copies',)),
 ('original-handle-native-owner',
  'latent-capabilities',
  'broker::tests::handle_native_memory::',
  ('broker::tests::handle_native_memory::original_handle_native_backing_is_distinct_from_logical_metadata_and_legacy',
   'broker::tests::handle_native_memory::original_handle_native_refusal_precedes_allocation_and_preserves_admission',
   'broker::tests::handle_native_memory::original_handle_last_shared_drops_keep_text_headers_and_stats_paid_after_session_close')),
 ('original-pending-clock-handle-native-owner',
  'latent-capabilities',
  'original_pending_clock_handle_native_',
  ('broker::tests::clocks::original_pending_clock_handle_native_row_is_one_paid_owner_before_publication',
   'broker::tests::clocks::original_pending_clock_handle_native_refusal_does_not_publish_or_count_a_row')),
 ('original-call-native-buffer-owner',
  'latent-capabilities',
  'broker::tests::buffer_native_memory::',
  ('broker::tests::buffer_native_memory::original_call_native_buffer_capacity_empty_legacy_and_budget_identity_are_closed',
   'broker::tests::buffer_native_memory::original_call_native_input_refusal_precedes_dispatch_and_preserves_each_counter',
   'broker::tests::buffer_native_memory::original_call_native_reply_refusal_requires_simultaneous_live_input_capacity',
   'broker::tests::buffer_native_memory::original_call_native_reply_stays_on_original_budget_after_close_and_cross_thread_drop',
   'broker::tests::buffer_native_memory::original_call_native_buffer_unwind_returns_only_its_original_physical_charge')),
 ('rust-original-catalogue',
  'latent-component-threading',
  'rust_objects::tests::',
  ('rust_objects::tests::rust_original_catalogue_checks_complete_bodies_and_every_real_global_import_referent',
   'rust_objects::tests::rust_original_derivation_closes_private_owner_dispatch_result_area_and_system_failure')),
 ('rust-normal-component',
  'latent-component-threading',
  'rust_component::tests::',
  ('rust_component::tests::rust_normal_component_recomputes_original_graph_and_rejects_envelope_or_main_changes',
   'rust_component::tests::rust_normal_preimage_never_authorizes_forged_or_duplicate_original_material')),
 ('rust-private-dispatch-engine',
  'latent-wasmtime',
  'rust_sync_private_dispatch_executes_production_helper_and_preserves_source_fallback',
  ('component_threading::tests::rust_sync_private_dispatch_executes_production_helper_and_preserves_source_fallback',)))

CONTROL_COUNT = 278
NATIVE_COHORT = 'wasmtime-48.0.8-latent-value-table-store-registry-funcrefs-resource-types-linear-notification-retained-context-host-future-owned-reply-retained-capability-directories-blob-streaming-shared-tables-runtime-timer-strong-weak-session-core-stats-c-canonical-system-stack-native-only-cumulative-retirement-physical-result-owner-box-handle-owned-text-call-buffers-rust-context40-authenticated-original-memory-v16'

PRODUCTS = ('latent', 'latentd', 'examples/package', 'examples/capsule_contracts', 'examples/capsule_authoring')
RECIPE = ('.github/workflows/host-codec-memory.yml', '.cargo/managed-guest.toml',
    'tools/qualify_host_codec_native.py', 'tools/tests/test_host_codec_native.py',
    'tools/toolchain.toml', 'tools/rust_capsule_build.py', 'tools/build_observation.py',
    'tools/build_process.py', 'tools/build_process_linux.py', 'tools/build_process_signals.py',
    'tools/phase2_operator_process.py', 'tools/phase3_resource_identity.py',
    'tools/phase3_resource_profile.py', 'tools/rust_capsule_project.py', 'tools/build_snapshot.py',
    'tools/host_codec_wasmtime.py',
    'tools/result_owner_bytes.py', 'tools/security_common.py',
    'crates/vendor/wasmtime/UPSTREAM.latent.json', 'crates/vendor/wasmtime/latent-dynamic-memory.patch',
    'crates/vendor/wasmtime/README.latent.md',
    'examples/echo-contract/capsule.json', 'examples/package-format/capsule/manifest.json',
    'examples/package-format/capsule/config.json')

def exact_list(raw: bytes, expected: tuple[str, ...]) -> None:
    names = re.findall(rb'^([^\r\n]+): test$', raw, re.M)
    actual = [name.decode('utf-8') for name in names]
    require(bool(expected) and len(set(expected)) == len(expected)
            and len(actual) == len(expected) and set(actual) == set(expected), 'host-codec-test-list-mismatch')

def exact_result(raw: bytes, expected: tuple[str, ...]) -> None:
    names = re.findall(rb'^test ([^\r\n]+) \.\.\. ok$', raw, re.M)
    actual = [name.decode('utf-8') for name in names]
    summary = f'test result: ok. {len(expected)} passed; 0 failed; 0 ignored;'.encode()
    require(len(actual) == len(expected) and set(actual) == set(expected)
            and raw.count(summary) == 1 and b'... ignored' not in raw, 'host-codec-test-result-mismatch')

# Inspected fixed reasons in the pinned, source-bound Linux runner. Never emit
# exception text or suggest discarded timeout/overflow captures were retained.
BUILD_REASONS = frozenset(('command-invalid', 'command-context-invalid',
    'command-environment-invalid', 'command-timeout-invalid', 'command-output-limit-invalid',
    'python-version-unsupported', 'process-main-thread-required', 'process-platform-unsupported',
    'command-deadline', 'command-output-limit', 'command-exit', 'process-cleanup',
    'command-failed', 'child-reaper-unsupported', 'process-ownership'))

class Stages:
    """Pre-record argv; retain real streams only when the runner returns them."""
    def __init__(self, commands, output: Path):
        self.commands, self.output, self.records = commands, output, []
        self.current = None
    def snapshot(self, name: str, value) -> None:
        # write_json uses exclusive creation. Replace only our prior snapshot
        # inside the new private output directory; no shared runner is changed.
        pending = self.output/(name+'.next')
        write_json(pending, value)
        pending.replace(self.output/name)
    def run(self, stage: str, *argv) -> bytes:
        ordinal = len(self.commands.records)
        self.current = {'ordinal':ordinal, 'stage':stage, 'argv':[str(v) for v in argv],
                        'status':'running', 'streamsRetained':False}
        self.snapshot('current-stage.json', self.current)
        try:
            return self.commands.run(stage, *argv)
        except BuildProcessError as error:
            reason = error.reason if error.reason in BUILD_REASONS else 'unclassified-build-process-error'
            self.current.update(status='failed', reason=reason)
            self.snapshot('current-stage.json', self.current)
            raise
        finally:
            if len(self.commands.records) > ordinal:
                row = dict(self.commands.records[ordinal])
                row['argv'] = [str(value) for value in argv]
                row['logs'] = {stream: {'path': f'logs/{ordinal:02d}-{stage}.{stream}.txt',
                    **file_identity(self.output/'logs'/f'{ordinal:02d}-{stage}.{stream}.txt', 4*1024**2)}
                    for stream in ('stdout', 'stderr')}
                self.records.append(row)
                self.current.update(status='passed' if row['exitCode']==0 else 'failed',
                                    streamsRetained=True, exitCode=row['exitCode'])
                self.snapshot('commands.json', self.records)
                self.snapshot('current-stage.json', self.current)

def materials(root: Path) -> dict:
    result = {name: file_identity(root/name) for name in RECIPE}
    for directory, maximum_files, maximum_bytes in (
        ('wit',2048,8*1024**2),('schemas',256,4*1024**2),
        ('examples/echo-contract/wit',128,1024**2),('api/proto',128,1024**2)):
        observed = inventory(root/directory, maximum_files=maximum_files,
            maximum_bytes=maximum_bytes, deadline=time.monotonic()+30)
        for row in observed['files']:
            name = directory+'/'+row['path']
            require(name not in result, 'host-codec-material-duplicate')
            result[name] = {'sha256':row['sha256'], 'bytes':row['bytes']}
    return dict(sorted(result.items()))

def qualify(output: Path, revision: str) -> dict:
    require(re.fullmatch('[0-9a-f]{40}', revision) is not None, 'host-codec-source-revision')
    require(sys.platform == 'linux', 'host-codec-linux-owner-required')
    names = [name for _,_,_,cases in CONTROLS for name in cases]
    require(len(CONTROLS) == 44 and len({row[0] for row in CONTROLS}) == 44
            and len(names) == len(set(names)) == CONTROL_COUNT, 'host-codec-control-inventory')
    output = fresh(output)
    codec_wasmtime.verify(ROOT)
    result_bytes.verify(ROOT)
    before, inputs = source_identity(ROOT), materials(ROOT)
    write_json(output/'source-inputs.json', {'native':before, 'materials':inputs})
    require(tomllib.loads((ROOT/'rust-toolchain.toml').read_text())['toolchain']['channel'] == '1.97.1', 'host-codec-rust-pin')
    environment = build_environment(output)
    target = Path(os.environ.get('CARGO_TARGET_DIR', ROOT/'target')).resolve()
    environment.update(CARGO_TARGET_DIR=str(target), RUSTUP_TOOLCHAIN='1.97.1',
        CARGO_BUILD_JOBS='2', CARGO_INCREMENTAL='0', CARGO_PROFILE_DEV_DEBUG='0', CARGO_PROFILE_TEST_DEBUG='0',
        CARGO_PROFILE_DEV_DEBUG_ASSERTIONS='true', CARGO_PROFILE_TEST_DEBUG_ASSERTIONS='true',
        CARGO_PROFILE_DEV_OVERFLOW_CHECKS='true', CARGO_PROFILE_TEST_OVERFLOW_CHECKS='true')
    stages = Stages(Commands(ROOT,output,environment,deadline_seconds=1320,command_seconds=1200), output)
    try:
        observed_revision = stages.run('source-revision','git','rev-parse','HEAD').decode().strip()
        require(observed_revision == revision, 'host-codec-source-revision-mismatch')
        compiler = stages.run('rust-version','rustc','--version').decode().strip()
        require(compiler.startswith('rustc 1.97.1 ('), 'host-codec-rust-version')
        cargo = ('cargo','--config',ROOT/'.cargo/managed-guest.toml')
        stages.run('normal-host-build',*cargo,'build','--locked','-p','latent','-p','latentd','--bins',
            '-p','latent-packaging','--example','package','--example','capsule_contracts',
            '-p','latent-policy','--example','capsule_authoring')
        for stage, package, needle, expected in CONTROLS:
            args = (*cargo,'test','--locked','-p',package,'--lib',needle,'--')
            exact_list(stages.run(stage+'-list',*args,'--list'), expected)
            exact_result(stages.run(stage+'-run',*args,'--test-threads=1'), expected)
        require(before == source_identity(ROOT) and inputs == materials(ROOT), 'host-codec-source-changed')
        products, owned = {}, output/'native-binaries'
        owned.mkdir(mode=0o700)
        for name in PRODUCTS:
            source = target/'debug'/name
            identity = file_identity(source,512*1024**2)
            destination = owned/name.replace('/','-')
            shutil.copyfile(source,destination); destination.chmod(0o700)
            require(file_identity(source,512*1024**2) == identity == file_identity(destination,512*1024**2), 'host-codec-product-capture-changed')
            products[name] = identity
        record = {'schemaVersion':'latent.host-codec.native-products.v1','status':'passed',
            'sourceRevision':revision,'source':before,'materials':inputs,'compiler':compiler,
            'products':products,'commands':stages.records,'controlCount':len(names),'nativeCohort':NATIVE_COHORT,
            'wasmtimeAllocationCohort':codec_wasmtime.COHORT,
            'controls':{stage:list(names) for stage,_,_,names in CONTROLS},
            'profile':'normal-managed-guest-default-features','signedQualification':False,
            'guestJavaScriptEngineCompiled':False,'guestSourceCompiled':False,
            'historicalReceiptRewritten':False,
            'scope':'original-copied-Work-input-and-OwnedCapabilityResponse-byte-buffers-and-original-HandleEntry-row-and-every-owned-resource-text-copy-and-pending-clock-row-followed-by-ordinary-physical-native-only-accounting-retention-separate-from-last-ordinary-owner-cumulative-child-retirement-and-original-sealed-session-Core-and-Stats-strong-and-weak-Arc-backing-including-both-private-billing-Arcs-owned-identity-text-and-fixed-handle-slots-and-selected-C-canonical-realloc-private-System-stack-routing-and-ordinary-runtime-and-timer-strong-and-weak-Arc-backing-including-private-billing-Arc-and-ordinary-host-blob-fixed-Vec-and-streaming-HTTP-fixed-Vec-and-two-private-Shared-Arc-storage-shapes-and-three-retained-capability-directory-backings-and-six-closed-context-reply-buffers-and-concrete-callback-future-box-and-retained-activation-context-and-linear-allocation-notifications-codec-table-and-selected-Store-instance-buffer-registry-FuncRefs-container-resource-substitutions-original-memory-and-selected-c-public-async-type-sync-core-admission-and-authenticated-c-ready-handoff-and-closed-guest-trap-diagnostics-and-exact-native-thread-audit-codec-and-CLI-projection-and-source-bound-Rust40-original-object-callback-canonical-result-async-public-sync-core-normal-component-authentication-and-paid-profile-admission-and-real-private-dispatch-helper-execution; direct-Core-HostFunc-construction, shared-preparation-closures, concurrent-task, other-hostcall-values-custom-Lower-shared-interior-error-owned-copies-and-opaque-accessor-scheduler-frames, request ingress and discarded scaffolding and other hostcall copies, shared broker and compiled-plan preparation and transitive provider payload/transport/queue graphs, legacy framing and serialized controller frames excluded'}
        write_json(output/'native-products.json',record)
        return record
    except Exception as error:
        write_json(output/'failure.json',{'schemaVersion':'latent.host-codec.failure.v1','status':'failed',
            'sourceRevision':revision,'errorType':type(error).__name__,
            'currentStage':stages.current,'commands':stages.records})
        raise

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-commit', required=True)
    args = parser.parse_args()
    print(json.dumps(qualify(args.output.resolve(),args.source_commit),sort_keys=True))
if __name__ == '__main__':
    main()
