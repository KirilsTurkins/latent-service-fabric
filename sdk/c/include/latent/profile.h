#ifndef LATENT_CLIENT_PROFILE_H
#define LATENT_CLIENT_PROFILE_H

#include "types.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct latent_profile_counter {
    latent_string key;
    uint64_t value;
} latent_profile_counter;

typedef int32_t latent_profile_audit_ack_status;
#define LATENT_PROFILE_AUDIT_ACK_STATUS_UNSPECIFIED ((latent_profile_audit_ack_status)0)
#define LATENT_PROFILE_AUDIT_ACK_STATUS_DURABLE ((latent_profile_audit_ack_status)1)
#define LATENT_PROFILE_AUDIT_ACK_STATUS_OUTCOME_UNKNOWN ((latent_profile_audit_ack_status)2)
#define LATENT_PROFILE_AUDIT_ACK_STATUS_AUDIT_UNAVAILABLE ((latent_profile_audit_ack_status)3)
#define LATENT_PROFILE_AUDIT_ACK_STATUS_DISABLED ((latent_profile_audit_ack_status)4)

typedef int32_t latent_profile_cancel_disposition;
#define LATENT_PROFILE_CANCEL_DISPOSITION_UNSPECIFIED ((latent_profile_cancel_disposition)0)
#define LATENT_PROFILE_CANCEL_DISPOSITION_ACCEPTED ((latent_profile_cancel_disposition)1)
#define LATENT_PROFILE_CANCEL_DISPOSITION_ALREADY_TERMINAL ((latent_profile_cancel_disposition)2)
#define LATENT_PROFILE_CANCEL_DISPOSITION_NOT_FOUND ((latent_profile_cancel_disposition)3)

typedef int32_t latent_profile_capability_policy_record_kind;
#define LATENT_PROFILE_CAPABILITY_POLICY_RECORD_KIND_UNSPECIFIED ((latent_profile_capability_policy_record_kind)0)
#define LATENT_PROFILE_CAPABILITY_POLICY_RECORD_KIND_POLICY ((latent_profile_capability_policy_record_kind)1)
#define LATENT_PROFILE_CAPABILITY_POLICY_RECORD_KIND_PROVIDER_BINDING ((latent_profile_capability_policy_record_kind)2)

typedef int32_t latent_profile_diagnostic_stage;
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_UNSPECIFIED ((latent_profile_diagnostic_stage)0)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_ADMISSION ((latent_profile_diagnostic_stage)1)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_QUEUE ((latent_profile_diagnostic_stage)2)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_PREPARATION ((latent_profile_diagnostic_stage)3)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_BINDING ((latent_profile_diagnostic_stage)4)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_EXECUTION ((latent_profile_diagnostic_stage)5)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_PROVIDER ((latent_profile_diagnostic_stage)6)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_CLEANUP ((latent_profile_diagnostic_stage)7)
#define LATENT_PROFILE_DIAGNOSTIC_STAGE_OUTPUT_VALIDATION ((latent_profile_diagnostic_stage)8)

typedef int32_t latent_profile_diagnostic_reason;
#define LATENT_PROFILE_DIAGNOSTIC_REASON_UNSPECIFIED ((latent_profile_diagnostic_reason)0)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_SIGNATURE_ALLOCATION_LIMIT ((latent_profile_diagnostic_reason)1)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_VALUE_ALLOCATION_LIMIT ((latent_profile_diagnostic_reason)2)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_UNSUPPORTED_COMPONENT_SURFACE ((latent_profile_diagnostic_reason)3)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_UNSUPPORTED_ENGINE_PROFILE ((latent_profile_diagnostic_reason)4)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_PROVIDER_ABSENT ((latent_profile_diagnostic_reason)5)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_BINDING_ABSENT ((latent_profile_diagnostic_reason)6)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_ADMISSION_DENIED ((latent_profile_diagnostic_reason)7)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_GRANT_DENIED ((latent_profile_diagnostic_reason)8)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_QUEUE_PRESSURE ((latent_profile_diagnostic_reason)9)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_GUEST_MEMORY_EXHAUSTED ((latent_profile_diagnostic_reason)10)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_GUEST_FUEL_EXHAUSTED ((latent_profile_diagnostic_reason)11)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_GUEST_RESOURCE_EXHAUSTED ((latent_profile_diagnostic_reason)12)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_PROVIDER_TIMEOUT ((latent_profile_diagnostic_reason)13)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_DEADLINE_EXCEEDED ((latent_profile_diagnostic_reason)14)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_CANCELLED ((latent_profile_diagnostic_reason)15)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_HTTP_RESPONSE_REJECTED ((latent_profile_diagnostic_reason)16)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_TASK_LIMIT ((latent_profile_diagnostic_reason)17)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_QUEUE_LIMIT ((latent_profile_diagnostic_reason)18)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_TIMER_LIMIT ((latent_profile_diagnostic_reason)19)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_EXECUTOR_LIMIT ((latent_profile_diagnostic_reason)20)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_WAIT_LIMIT ((latent_profile_diagnostic_reason)21)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_RESULT_LIMIT ((latent_profile_diagnostic_reason)22)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_NATIVE_OWNER_LIMIT ((latent_profile_diagnostic_reason)23)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_NATIVE_THREAD_START_LIMIT ((latent_profile_diagnostic_reason)24)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_NATIVE_MEMORY_EXHAUSTED ((latent_profile_diagnostic_reason)25)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_GUEST_STACK_EXHAUSTED ((latent_profile_diagnostic_reason)26)
#define LATENT_PROFILE_DIAGNOSTIC_REASON_RUNTIME_OWNERS_OUTSTANDING ((latent_profile_diagnostic_reason)27)

typedef int32_t latent_profile_diagnostic_profile;
#define LATENT_PROFILE_DIAGNOSTIC_PROFILE_UNSPECIFIED ((latent_profile_diagnostic_profile)0)
#define LATENT_PROFILE_DIAGNOSTIC_PROFILE_WASMTIME_SERVICE_VALUES_V1 ((latent_profile_diagnostic_profile)1)
#define LATENT_PROFILE_DIAGNOSTIC_PROFILE_WASMTIME_BUFFERED_WEB_VALUES_V1 ((latent_profile_diagnostic_profile)2)

typedef int32_t latent_profile_target_observation_state;
#define LATENT_PROFILE_TARGET_OBSERVATION_STATE_UNSPECIFIED ((latent_profile_target_observation_state)0)
#define LATENT_PROFILE_TARGET_OBSERVATION_STATE_COHERENT ((latent_profile_target_observation_state)1)
#define LATENT_PROFILE_TARGET_OBSERVATION_STATE_STALE ((latent_profile_target_observation_state)2)
#define LATENT_PROFILE_TARGET_OBSERVATION_STATE_UNAVAILABLE ((latent_profile_target_observation_state)3)

typedef int32_t latent_profile_target_reason;
#define LATENT_PROFILE_TARGET_REASON_UNSPECIFIED ((latent_profile_target_reason)0)
#define LATENT_PROFILE_TARGET_REASON_CURRENT ((latent_profile_target_reason)1)
#define LATENT_PROFILE_TARGET_REASON_EXPORT_ABSENT ((latent_profile_target_reason)2)
#define LATENT_PROFILE_TARGET_REASON_ZERO_ROUTING_WEIGHT ((latent_profile_target_reason)3)
#define LATENT_PROFILE_TARGET_REASON_PUBLICATION_UNAVAILABLE ((latent_profile_target_reason)4)
#define LATENT_PROFILE_TARGET_REASON_BINDING_PLAN_UNAVAILABLE ((latent_profile_target_reason)5)
#define LATENT_PROFILE_TARGET_REASON_POLICY_CHANGED ((latent_profile_target_reason)6)
#define LATENT_PROFILE_TARGET_REASON_PROVIDER_UNAVAILABLE ((latent_profile_target_reason)7)
#define LATENT_PROFILE_TARGET_REASON_INSPECTION_UNAVAILABLE ((latent_profile_target_reason)8)
#define LATENT_PROFILE_TARGET_REASON_UNMANAGED_PUBLICATION ((latent_profile_target_reason)9)
#define LATENT_PROFILE_TARGET_REASON_HTTP_INCOMPATIBLE ((latent_profile_target_reason)10)

typedef int32_t latent_profile_target_preparation_state;
#define LATENT_PROFILE_TARGET_PREPARATION_STATE_UNSPECIFIED ((latent_profile_target_preparation_state)0)
#define LATENT_PROFILE_TARGET_PREPARATION_STATE_READY ((latent_profile_target_preparation_state)1)
#define LATENT_PROFILE_TARGET_PREPARATION_STATE_REJECTED ((latent_profile_target_preparation_state)2)
#define LATENT_PROFILE_TARGET_PREPARATION_STATE_UNAVAILABLE ((latent_profile_target_preparation_state)3)
#define LATENT_PROFILE_TARGET_PREPARATION_STATE_NOT_REQUESTED ((latent_profile_target_preparation_state)4)

typedef int32_t latent_profile_failure_category;
#define LATENT_PROFILE_FAILURE_CATEGORY_UNSPECIFIED ((latent_profile_failure_category)0)
#define LATENT_PROFILE_FAILURE_CATEGORY_LOCAL_CANCELLED ((latent_profile_failure_category)1)
#define LATENT_PROFILE_FAILURE_CATEGORY_DEADLINE ((latent_profile_failure_category)2)
#define LATENT_PROFILE_FAILURE_CATEGORY_TRANSPORT ((latent_profile_failure_category)3)
#define LATENT_PROFILE_FAILURE_CATEGORY_RPC ((latent_profile_failure_category)4)
#define LATENT_PROFILE_FAILURE_CATEGORY_DECODE ((latent_profile_failure_category)5)
#define LATENT_PROFILE_FAILURE_CATEGORY_LIMIT ((latent_profile_failure_category)6)
#define LATENT_PROFILE_FAILURE_CATEGORY_INVALID_REQUEST ((latent_profile_failure_category)7)

typedef int32_t latent_profile_outcome_knowledge;
#define LATENT_PROFILE_OUTCOME_KNOWLEDGE_UNSPECIFIED ((latent_profile_outcome_knowledge)0)
#define LATENT_PROFILE_OUTCOME_KNOWLEDGE_NOT_DISPATCHED ((latent_profile_outcome_knowledge)1)
#define LATENT_PROFILE_OUTCOME_KNOWLEDGE_UNKNOWN ((latent_profile_outcome_knowledge)2)
#define LATENT_PROFILE_OUTCOME_KNOWLEDGE_OBSERVED ((latent_profile_outcome_knowledge)3)

typedef struct latent_profile_resource_budget {
    uint64_t cpu_fuel;
    uint64_t memory_bytes;
    uint32_t child_calls;
    uint32_t outbound_requests;
    uint64_t state_read_bytes;
    uint64_t state_write_bytes;
    uint64_t blob_read_bytes;
    uint64_t blob_write_bytes;
    uint64_t log_bytes;
    uint32_t effect_count;
    bool has_wall_time_limit_millis;
    uint64_t wall_time_limit_millis;
} latent_profile_resource_budget;

typedef struct latent_profile_error_detail {
    latent_string kind;
    const latent_key_value * fields;
    size_t fields_count;
} latent_profile_error_detail;

typedef struct latent_profile_platform_error {
    latent_string code;
    latent_string message;
    bool retryable;
    const latent_profile_error_detail * detail_items;
    size_t detail_items_count;
} latent_profile_platform_error;

typedef struct latent_profile_object_metadata {
    latent_string name;
    bool has_tenant;
    latent_string tenant;
    bool has_namespace;
    latent_string namespace;
    const latent_key_value * labels;
    size_t labels_count;
    const latent_key_value * annotations;
    size_t annotations_count;
} latent_profile_object_metadata;

typedef struct latent_profile_page_request {
    uint32_t page_size;
    bool has_page_token;
    latent_string page_token;
} latent_profile_page_request;

typedef struct latent_profile_page_response {
    bool has_next_page_token;
    latent_string next_page_token;
} latent_profile_page_response;

typedef struct latent_profile_audit_ack {
    latent_profile_audit_ack_status status;
    bool has_attempt_sequence;
    uint64_t attempt_sequence;
} latent_profile_audit_ack;

typedef struct latent_profile_invocation_target {
    latent_string tenant;
    latent_string service;
    latent_string contract;
    latent_string function;
    bool has_route;
    latent_string route;
} latent_profile_invocation_target;

typedef struct latent_profile_invoke_request {
    bool has_activation_id;
    latent_string activation_id;
    bool has_parent_activation_id;
    latent_string parent_activation_id;
    bool has_root_activation_id;
    latent_string root_activation_id;
    bool has_target;
    latent_profile_invocation_target target;
    latent_bytes payload;
    latent_string media_type;
    bool has_deadline_unix_millis;
    uint64_t deadline_unix_millis;
    uint32_t priority;
    bool has_idempotency_key;
    latent_string idempotency_key;
    bool has_budget;
    latent_profile_resource_budget budget;
    const latent_key_value * metadata;
    size_t metadata_count;
} latent_profile_invoke_request;

typedef struct latent_profile_budget_consumption {
    uint64_t cpu_fuel;
    uint64_t peak_memory_bytes;
    uint64_t wall_time_micros;
    uint32_t child_calls;
    uint32_t outbound_requests;
    uint64_t state_read_bytes;
    uint64_t state_write_bytes;
    uint64_t blob_read_bytes;
    uint64_t blob_write_bytes;
    uint64_t log_bytes;
    uint32_t effect_count;
} latent_profile_budget_consumption;

typedef struct latent_profile_success {
    latent_bytes payload;
    latent_string media_type;
    bool has_committed_state_version;
    latent_string committed_state_version;
    const latent_string * effect_ids;
    size_t effect_ids_count;
    const latent_key_value * metadata;
    size_t metadata_count;
} latent_profile_success;

typedef struct latent_profile_declared_error {
    latent_string code;
    latent_string message;
    latent_bytes payload;
    latent_string media_type;
    const latent_key_value * metadata;
    size_t metadata_count;
} latent_profile_declared_error;

typedef struct latent_profile_invoke_response {
    latent_string activation_id;
    latent_string revision_id;
    latent_string release_digest;
    uint64_t route_generation;
    bool has_success;
    latent_profile_success success;
    bool has_declared_error;
    latent_profile_declared_error declared_error;
    bool has_platform_failure;
    latent_profile_platform_error platform_failure;
    bool has_consumption;
    latent_profile_budget_consumption consumption;
    bool has_publication_id;
    latent_string publication_id;
} latent_profile_invoke_response;

typedef struct latent_profile_cancel_request {
    latent_string activation_id;
    latent_string reason;
} latent_profile_cancel_request;

typedef struct latent_profile_cancel_response {
    latent_profile_cancel_disposition disposition;
    bool has_terminal_state;
    latent_string terminal_state;
} latent_profile_cancel_response;

typedef struct latent_profile_get_activation_request {
    latent_string activation_id;
} latent_profile_get_activation_request;

typedef struct latent_profile_activation_success_summary {
    bool has_committed_state_version;
    latent_string committed_state_version;
    const latent_string * effect_ids;
    size_t effect_ids_count;
    const latent_key_value * metadata;
    size_t metadata_count;
} latent_profile_activation_success_summary;

typedef struct latent_profile_activation_status {
    latent_string activation_id;
    latent_string phase;
    bool has_terminal_state;
    latent_string terminal_state;
    uint64_t last_updated_unix_millis;
    const latent_key_value * metadata;
    size_t metadata_count;
    bool has_succeeded;
    latent_profile_activation_success_summary succeeded;
    bool has_declared_error;
    latent_profile_declared_error declared_error;
    bool has_platform_failure;
    latent_profile_platform_error platform_failure;
    bool has_final_consumption;
    latent_profile_budget_consumption final_consumption;
    bool has_terminal_at_unix_millis;
    uint64_t terminal_at_unix_millis;
} latent_profile_activation_status;

typedef struct latent_profile_policy {
    latent_string id;
    bool has_metadata;
    latent_profile_object_metadata metadata;
    latent_string document;
    uint64_t generation;
    latent_string language;
    latent_profile_capability_policy_record_kind record_kind;
    latent_string content_digest;
    bool revoked;
} latent_profile_policy;

typedef struct latent_profile_apply_policy_request {
    bool has_policy;
    latent_profile_policy policy;
    bool has_expected_generation;
    uint64_t expected_generation;
    latent_string operation_id;
} latent_profile_apply_policy_request;

typedef struct latent_profile_capability_policy_operation {
    latent_string operation_id;
    latent_string tenant;
    latent_string id;
    latent_profile_capability_policy_record_kind record_kind;
    uint64_t generation;
    latent_string content_digest;
    bool revoked;
} latent_profile_capability_policy_operation;

typedef struct latent_profile_apply_policy_response {
    bool has_policy;
    latent_profile_policy policy;
    bool has_receipt;
    latent_profile_capability_policy_operation receipt;
} latent_profile_apply_policy_response;

typedef struct latent_profile_get_policy_request {
    latent_string id;
    latent_profile_capability_policy_record_kind record_kind;
} latent_profile_get_policy_request;

typedef struct latent_profile_get_policy_response {
    bool has_policy;
    latent_profile_policy policy;
} latent_profile_get_policy_response;

typedef struct latent_profile_get_policy_operation_request {
    latent_string operation_id;
} latent_profile_get_policy_operation_request;

typedef struct latent_profile_get_policy_operation_response {
    bool has_receipt;
    latent_profile_capability_policy_operation receipt;
} latent_profile_get_policy_operation_response;

typedef struct latent_profile_list_policies_request {
    latent_profile_capability_policy_record_kind record_kind;
    bool has_page;
    latent_profile_page_request page;
} latent_profile_list_policies_request;

typedef struct latent_profile_list_policies_response {
    const latent_profile_policy * policies;
    size_t policies_count;
    uint64_t catalog_generation;
    bool has_page;
    latent_profile_page_response page;
} latent_profile_list_policies_response;

typedef struct latent_profile_capability_inspection_policy {
    latent_string id;
    uint64_t revision;
    latent_string digest;
} latent_profile_capability_inspection_policy;

typedef struct latent_profile_capability_binding_inspection {
    bool has_definition_digest;
    latent_string definition_digest;
    bool has_provider_binding;
    latent_profile_capability_inspection_policy provider_binding;
    const latent_profile_capability_inspection_policy * policies;
    size_t policies_count;
    latent_string provider_profile;
    latent_string provider_configuration_digest;
    uint64_t provider_configuration_epoch;
    latent_string state;
} latent_profile_capability_binding_inspection;

typedef struct latent_profile_capability_descriptor {
    latent_string id;
    latent_string contract;
    latent_string provider;
    const latent_string * operations;
    size_t operations_count;
    const latent_key_value * attributes;
    size_t attributes_count;
    bool has_inspection;
    latent_profile_capability_binding_inspection inspection;
} latent_profile_capability_descriptor;

typedef struct latent_profile_list_capabilities_request {
    bool has_contract_prefix;
    latent_string contract_prefix;
    bool has_provider;
    latent_string provider;
    bool has_page;
    latent_profile_page_request page;
    latent_string deployment_id;
    bool include_node_usage;
} latent_profile_list_capabilities_request;

typedef struct latent_profile_capability_inspection_revision {
    latent_string deployment_id;
    latent_string revision_id;
    latent_string component_digest;
    bool has_publication_id;
    latent_string publication_id;
    uint64_t route_generation;
    uint64_t catalog_transaction;
} latent_profile_capability_inspection_revision;

typedef struct latent_profile_capability_resource_usage {
    latent_string scope;
    const latent_profile_counter * counters;
    size_t counters_count;
    const latent_string * unavailable;
    size_t unavailable_count;
    bool has_stream_quarantined_connections;
    uint64_t stream_quarantined_connections;
    bool has_stream_waiting_reads;
    uint64_t stream_waiting_reads;
    bool has_stream_available_connection_slots;
    uint64_t stream_available_connection_slots;
} latent_profile_capability_resource_usage;

typedef struct latent_profile_list_capabilities_response {
    const latent_profile_capability_descriptor * capabilities;
    size_t capabilities_count;
    bool has_page;
    latent_profile_page_response page;
    bool has_revision;
    latent_profile_capability_inspection_revision revision;
    bool has_tenant_usage;
    latent_profile_capability_resource_usage tenant_usage;
    bool has_node_usage;
    latent_profile_capability_resource_usage node_usage;
    latent_string state;
} latent_profile_list_capabilities_response;

typedef struct latent_profile_capability_inspection_ceiling {
    uint32_t operations;
    uint64_t input_bytes;
    uint64_t output_bytes;
    uint64_t wall_time_millis;
} latent_profile_capability_inspection_ceiling;

typedef struct latent_profile_publication_ref {
    latent_string id;
    latent_string tenant;
} latent_profile_publication_ref;

typedef struct latent_profile_runtime_owner_counts {
    uint32_t tasks;
    uint32_t executors;
    uint32_t queued_work;
    uint32_t waits;
    uint32_t timers;
    uint32_t results;
    uint32_t native;
} latent_profile_runtime_owner_counts;

typedef struct latent_profile_activation_diagnostic {
    uint32_t schema_version;
    latent_profile_diagnostic_stage stage;
    latent_profile_diagnostic_reason reason;
    bool has_profile;
    latent_profile_diagnostic_profile profile;
    bool has_profile_digest;
    latent_string profile_digest;
    bool has_configured_bound;
    uint64_t configured_bound;
    bool has_calculated_requirement;
    uint64_t calculated_requirement;
    bool has_fixed_bytes;
    uint64_t fixed_bytes;
    bool has_lifting_fuel;
    uint64_t lifting_fuel;
    bool has_lift_multiplier;
    uint64_t lift_multiplier;
    bool has_outstanding_owners;
    latent_profile_runtime_owner_counts outstanding_owners;
} latent_profile_activation_diagnostic;

typedef struct latent_profile_transaction_staging_witness {
    uint32_t schema_version;
    uint64_t activation_serial;
    latent_string command_id;
    latent_string attempt_id;
    latent_string transaction_id;
    latent_string publication_id;
    uint32_t staged_mutations;
    uint32_t captured_intents;
    uint64_t state_write_bytes;
    uint64_t observed_at_unix_millis;
} latent_profile_transaction_staging_witness;

typedef struct latent_profile_activation_tree_node {
    latent_string activation_id;
    bool has_parent_activation_id;
    latent_string parent_activation_id;
    latent_string root_activation_id;
    latent_string phase;
    bool has_terminal_state;
    latent_string terminal_state;
    uint64_t last_updated_unix_millis;
    bool has_diagnostic;
    latent_profile_activation_diagnostic diagnostic;
    latent_string principal_kind;
    bool has_caller_service;
    latent_string caller_service;
    bool has_granted_budget;
    latent_profile_resource_budget granted_budget;
    bool has_effective_deadline_unix_millis;
    uint64_t effective_deadline_unix_millis;
    bool diagnostic_is_terminal;
    latent_string target_service;
    uint64_t received_at_unix_millis;
    bool has_transaction_staging;
    latent_profile_transaction_staging_witness transaction_staging;
} latent_profile_activation_tree_node;

typedef struct latent_profile_inspect_activation_tree_request {
    latent_string activation_id;
    bool has_page;
    latent_profile_page_request page;
    bool has_service;
    latent_string service;
    bool has_from_unix_millis;
    uint64_t from_unix_millis;
} latent_profile_inspect_activation_tree_request;

typedef struct latent_profile_inspect_activation_tree_response {
    uint32_t schema_version;
    const latent_profile_activation_tree_node * nodes;
    size_t nodes_count;
    bool has_page;
    latent_profile_page_response page;
    bool history_available;
    bool cursor_expired;
    bool retained_history_only;
} latent_profile_inspect_activation_tree_response;

typedef struct latent_profile_inspect_http_target_request {
    latent_string service;
    latent_string contract;
    latent_string function;
    bool has_route;
    latent_string route;
    bool has_revision_id;
    latent_string revision_id;
    bool has_publication;
    latent_profile_publication_ref publication;
    bool has_routing_key;
    latent_string routing_key;
    bool include_preparation;
    uint64_t maximum_wait_millis;
} latent_profile_inspect_http_target_request;

typedef struct latent_profile_target_dependency_revision {
    latent_string id;
    latent_string digest;
    uint64_t revision;
} latent_profile_target_dependency_revision;

typedef struct latent_profile_target_dependency {
    latent_string capability;
    latent_string state;
    latent_string policy_identity_digest;
    uint64_t provider_configuration_epoch;
    bool has_binding;
    latent_profile_target_dependency_revision binding;
    const latent_profile_target_dependency_revision * policies;
    size_t policies_count;
    latent_string provider_profile;
    latent_string configuration_digest;
} latent_profile_target_dependency;

typedef struct latent_profile_prepared_target_export {
    latent_string contract;
    latent_string function;
} latent_profile_prepared_target_export;

typedef struct latent_profile_target_preparation {
    latent_profile_target_preparation_state state;
    bool has_diagnostic;
    latent_profile_activation_diagnostic diagnostic;
    bool has_profile;
    latent_profile_diagnostic_profile profile;
    bool has_engine_version;
    latent_string engine_version;
    bool has_engine_configuration_digest;
    latent_string engine_configuration_digest;
    bool has_target_triple;
    latent_string target_triple;
    bool has_cpu_feature_set;
    latent_string cpu_feature_set;
    bool has_sealed_metadata_fingerprint;
    latent_string sealed_metadata_fingerprint;
    bool has_import_count;
    uint64_t import_count;
    bool has_function_count;
    uint64_t function_count;
    bool has_hostcall_fuel;
    uint64_t hostcall_fuel;
    bool has_maximum_lifted_bytes;
    uint64_t maximum_lifted_bytes;
    bool has_maximum_type_nodes;
    uint64_t maximum_type_nodes;
    bool has_declared_budget;
    latent_profile_resource_budget declared_budget;
    const latent_string * imports;
    size_t imports_count;
    const latent_profile_prepared_target_export * exports;
    size_t exports_count;
    const latent_string * type_imports;
    size_t type_imports_count;
} latent_profile_target_preparation;

typedef struct latent_profile_inspected_http_binding {
    latent_string id;
    uint64_t generation;
    uint64_t selected_deployment_generation;
    latent_string state;
} latent_profile_inspected_http_binding;

typedef struct latent_profile_target_candidate {
    latent_string deployment_id;
    uint64_t deployment_generation;
    latent_string revision_id;
    latent_string component_digest;
    bool has_publication;
    latent_profile_publication_ref publication;
    bool has_requested_publication;
    latent_profile_publication_ref requested_publication;
    bool has_package_digest;
    latent_string package_digest;
    bool has_publication_generation;
    uint64_t publication_generation;
    uint32_t routing_weight;
    bool export_compatible;
    bool http_compatible;
    bool eligible;
    const latent_profile_target_reason * reasons;
    size_t reasons_count;
    const latent_profile_target_dependency * dependencies;
    size_t dependencies_count;
    bool has_preparation;
    latent_profile_target_preparation preparation;
    bool has_publication_kind;
    latent_string publication_kind;
    const latent_profile_inspected_http_binding * http_bindings;
    size_t http_bindings_count;
} latent_profile_target_candidate;

typedef struct latent_profile_inspect_http_target_response {
    uint32_t schema_version;
    latent_string tenant;
    latent_string service;
    latent_string contract;
    latent_string function;
    latent_string route;
    latent_profile_target_observation_state state;
    uint64_t catalog_transaction;
    uint64_t route_generation;
    uint64_t binding_generation;
    bool has_policy_store_generation;
    uint64_t policy_store_generation;
    const latent_profile_target_candidate * candidates;
    size_t candidates_count;
    bool has_selected_revision_id;
    latent_string selected_revision_id;
    bool live_grants_checked;
} latent_profile_inspect_http_target_response;

typedef struct latent_profile_publication_identity {
    latent_profile_publication_ref publication;
    latent_string component_digest;
    latent_string package_digest;
} latent_profile_publication_identity;

typedef struct latent_profile_call_options {
    bool has_timeout_millis;
    uint64_t timeout_millis;
} latent_profile_call_options;

typedef struct latent_profile_request_identity {
    bool has_activation_id;
    latent_string activation_id;
    bool has_operation_id;
    latent_string operation_id;
} latent_profile_request_identity;

typedef struct latent_profile_unsupported_wire_value {
    latent_string field;
    latent_string value;
} latent_profile_unsupported_wire_value;

typedef struct latent_profile_response_metadata {
    latent_profile_request_identity identity;
    latent_profile_outcome_knowledge outcome;
    bool has_audit_ack;
    latent_profile_audit_ack audit_ack;
    bool has_audit_status;
    latent_string audit_status;
    bool has_audit_attempt_sequence;
    uint64_t audit_attempt_sequence;
} latent_profile_response_metadata;

typedef struct latent_profile_client_failure {
    latent_profile_failure_category category;
    latent_string message;
    bool has_grpc_status;
    int32_t grpc_status;
    bool has_platform_error;
    latent_profile_platform_error platform_error;
    bool dispatched;
    latent_profile_outcome_knowledge outcome;
    latent_profile_request_identity identity;
    bool has_audit_ack;
    latent_profile_audit_ack audit_ack;
    bool has_audit_status;
    latent_string audit_status;
    bool has_unsupported_wire_value;
    latent_profile_unsupported_wire_value unsupported_wire_value;
    bool has_audit_attempt_sequence;
    uint64_t audit_attempt_sequence;
} latent_profile_client_failure;

typedef struct latent_profile_client latent_profile_client;
typedef struct latent_profile_call latent_profile_call;

typedef struct latent_profile_invoke_result {
    latent_profile_invoke_response value;
    latent_profile_response_metadata metadata;
} latent_profile_invoke_result;

typedef void (*latent_profile_invoke_callback)(
    const latent_profile_invoke_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_cancel_result {
    latent_profile_cancel_response value;
    latent_profile_response_metadata metadata;
} latent_profile_cancel_result;

typedef void (*latent_profile_cancel_callback)(
    const latent_profile_cancel_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_get_activation_result {
    latent_profile_activation_status value;
    latent_profile_response_metadata metadata;
} latent_profile_get_activation_result;

typedef void (*latent_profile_get_activation_callback)(
    const latent_profile_get_activation_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_inspect_activation_tree_result {
    latent_profile_inspect_activation_tree_response value;
    latent_profile_response_metadata metadata;
} latent_profile_inspect_activation_tree_result;

typedef void (*latent_profile_inspect_activation_tree_callback)(
    const latent_profile_inspect_activation_tree_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_get_policy_result {
    latent_profile_get_policy_response value;
    latent_profile_response_metadata metadata;
} latent_profile_get_policy_result;

typedef void (*latent_profile_get_policy_callback)(
    const latent_profile_get_policy_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_list_policies_result {
    latent_profile_list_policies_response value;
    latent_profile_response_metadata metadata;
} latent_profile_list_policies_result;

typedef void (*latent_profile_list_policies_callback)(
    const latent_profile_list_policies_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_list_capabilities_result {
    latent_profile_list_capabilities_response value;
    latent_profile_response_metadata metadata;
} latent_profile_list_capabilities_result;

typedef void (*latent_profile_list_capabilities_callback)(
    const latent_profile_list_capabilities_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_apply_policy_result {
    latent_profile_apply_policy_response value;
    latent_profile_response_metadata metadata;
} latent_profile_apply_policy_result;

typedef void (*latent_profile_apply_policy_callback)(
    const latent_profile_apply_policy_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_get_policy_operation_result {
    latent_profile_get_policy_operation_response value;
    latent_profile_response_metadata metadata;
} latent_profile_get_policy_operation_result;

typedef void (*latent_profile_get_policy_operation_callback)(
    const latent_profile_get_policy_operation_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_inspect_http_target_result {
    latent_profile_inspect_http_target_response value;
    latent_profile_response_metadata metadata;
} latent_profile_inspect_http_target_result;

typedef void (*latent_profile_inspect_http_target_callback)(
    const latent_profile_inspect_http_target_result *response,
    const latent_profile_client_failure *failure,
    void *user_data);

typedef struct latent_profile_client_vtable {
    latent_profile_call *(*invoke)(
        latent_profile_client *client,
        const latent_profile_invoke_request *request,
        const latent_profile_call_options *options,
        latent_profile_invoke_callback callback,
        void *user_data);

    latent_profile_call *(*cancel)(
        latent_profile_client *client,
        const latent_profile_cancel_request *request,
        const latent_profile_call_options *options,
        latent_profile_cancel_callback callback,
        void *user_data);

    latent_profile_call *(*get_activation)(
        latent_profile_client *client,
        const latent_profile_get_activation_request *request,
        const latent_profile_call_options *options,
        latent_profile_get_activation_callback callback,
        void *user_data);

    latent_profile_call *(*inspect_activation_tree)(
        latent_profile_client *client,
        const latent_profile_inspect_activation_tree_request *request,
        const latent_profile_call_options *options,
        latent_profile_inspect_activation_tree_callback callback,
        void *user_data);

    latent_profile_call *(*get_policy)(
        latent_profile_client *client,
        const latent_profile_get_policy_request *request,
        const latent_profile_call_options *options,
        latent_profile_get_policy_callback callback,
        void *user_data);

    latent_profile_call *(*list_policies)(
        latent_profile_client *client,
        const latent_profile_list_policies_request *request,
        const latent_profile_call_options *options,
        latent_profile_list_policies_callback callback,
        void *user_data);

    latent_profile_call *(*list_capabilities)(
        latent_profile_client *client,
        const latent_profile_list_capabilities_request *request,
        const latent_profile_call_options *options,
        latent_profile_list_capabilities_callback callback,
        void *user_data);

    latent_profile_call *(*apply_policy)(
        latent_profile_client *client,
        const latent_profile_apply_policy_request *request,
        const latent_profile_call_options *options,
        latent_profile_apply_policy_callback callback,
        void *user_data);

    latent_profile_call *(*get_policy_operation)(
        latent_profile_client *client,
        const latent_profile_get_policy_operation_request *request,
        const latent_profile_call_options *options,
        latent_profile_get_policy_operation_callback callback,
        void *user_data);

    latent_profile_call *(*inspect_http_target)(
        latent_profile_client *client,
        const latent_profile_inspect_http_target_request *request,
        const latent_profile_call_options *options,
        latent_profile_inspect_http_target_callback callback,
        void *user_data);

    void (*cancel_local)(latent_profile_call *call);
    void (*release_call)(latent_profile_call *call);
    void (*destroy)(latent_profile_client *client);
} latent_profile_client_vtable;

static inline bool latent_profile_parse_u64(latent_string value, uint64_t *output) {
    uint64_t parsed = 0;
    if (output == NULL || value.data == NULL || value.length == 0 || value.length > 20
        || (value.length > 1 && value.data[0] == '0')) return false;
    for (size_t position = 0; position < value.length; ++position) {
        unsigned char digit = (unsigned char)value.data[position];
        if (digit < '0' || digit > '9') return false;
        uint64_t amount = (uint64_t)(digit - '0');
        if (parsed > (UINT64_MAX - amount) / 10) return false;
        parsed = parsed * 10 + amount;
    }
    *output = parsed;
    return true;
}

#ifdef __cplusplus
}
#endif

#endif
